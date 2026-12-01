"""HTTP fetching as search and AI crawlers: one thread-local session per user agent, bounded
concurrency, backoff on 429/5xx, at most 3 redirects, and a hard timeout.

The crawler User-Agent strings are the ones the AEO crawler-visibility skill specifies.
"""
from __future__ import annotations

import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit

import requests

CRAWLERS: dict[str, str] = {
    "GPTBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; GPTBot/1.2; +https://openai.com/gptbot",
    "OAI-SearchBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; OAI-SearchBot/1.0; +https://openai.com/searchbot",
    "ClaudeBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0; +claudebot@anthropic.com)",
    "PerplexityBot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)",
    "Googlebot": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "Bingbot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm) Chrome/116.0.1938.76 Safari/537.36",
}
AI_CRAWLERS = ("GPTBot", "OAI-SearchBot", "ClaudeBot", "PerplexityBot")
# robots.txt tokens checked for disallow rules (AI + search).
ROBOTS_TOKENS = ("GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "anthropic-ai",
                 "PerplexityBot", "Google-Extended", "CCBot", "Bingbot", "Googlebot", "Applebot-Extended")
AI_TOKENS = ("GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "anthropic-ai",
             "PerplexityBot", "Google-Extended", "CCBot", "Applebot-Extended")
# Crawlers that fetch pages to answer a user's question right now (blocking them removes citations).
# The other AI tokens (GPTBot, ClaudeBot, anthropic-ai, CCBot, Google-Extended, Applebot-Extended) govern
# training and are a policy choice, reported but not scored.
RETRIEVAL_TOKENS = ("OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot", "PerplexityBot", "Googlebot", "Bingbot")
BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

_local = threading.local()
RETRY = (429, 500, 502, 503, 504)


@dataclass
class Fetched:
    url: str
    status: int = 0
    final_url: str = ""
    text: str = ""
    headers: dict = field(default_factory=dict)
    bytes: int = 0
    elapsed_ms: int = 0
    redirects: int = 0
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.status == 200

    @property
    def is_html(self) -> bool:
        return "html" in self.headers.get("content-type", "").lower()


def _session(ua: str) -> requests.Session:
    sessions = getattr(_local, "sessions", None)
    if sessions is None:
        sessions = _local.sessions = {}
    if ua not in sessions:
        s = requests.Session()
        s.max_redirects = 3
        s.headers.update({"User-Agent": ua, "Accept-Language": "en-US,en;q=0.9",
                          "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"})
        sessions[ua] = s
    return sessions[ua]


# Hosts of the portfolio (set by the CLI). Only these ever receive the bypass header.
OWNED_HOSTS: set[str] = set()
BYPASS_HEADER = "X-AEO-Engine"


def _extra_headers(url: str) -> dict:
    """AEO_BYPASS_TOKEN lets a Cloudflare WAF rule skip bot challenges for this engine's requests to
    the portfolio's own sites (crawler checks spoof crawler User-Agents from datacenter IPs, which
    bot protection challenges). Never sent to any other host."""
    token = os.environ.get("AEO_BYPASS_TOKEN", "").strip()
    if not token:
        return {}
    host = urlsplit(url).netloc.lower().split(":")[0].removeprefix("www.")
    return {BYPASS_HEADER: token} if host in OWNED_HOSTS else {}


def is_challenge(status: int, headers: dict, text: str) -> bool:
    """A bot-protection interstitial (Cloudflare and similar), not the page."""
    if headers.get("cf-mitigated", "").lower() == "challenge":
        return True
    if status in (403, 429, 503):
        head = text[:4000].lower()
        return any(m in head for m in ("<title>just a moment", "attention required! | cloudflare", "challenge-platform",
                                       "cf-browser-verification", "ddos-guard", "checking your browser", "sucuri website firewall"))
    return False


# Run-scoped memo of HEAD answers: publish-index, the crawler and the fixer HEAD the same nav links, og:images
# and llms.txt targets many times a run (92% repeats measured on 2026-12-01). A process is one run, so it never
# outlives the run; network failures are not kept, so they are asked again.
_head_memo: dict[tuple[str, str], Fetched] = {}
_memo_lock = threading.Lock()


def clear_memo() -> None:
    with _memo_lock:
        _head_memo.clear()


def fetch(url: str, ua: str = BROWSER, timeout: float = 20, tries: int = 3, head: bool = False, headers: dict | None = None) -> Fetched:
    """GET (or HEAD) with backoff. Never raises: failures come back with `error` set.
    `headers` adds request headers (conditional GETs send If-None-Match / If-Modified-Since); a 304 comes back
    as status 304 with no body."""
    memo_key = (url, ua) if head and not headers else None
    if memo_key:
        with _memo_lock:
            hit = _head_memo.get(memo_key)
        if hit is not None:
            return replace(hit, headers=dict(hit.headers))
    got = _fetch(url, ua, timeout, tries, head, headers)
    if memo_key and got.status:
        with _memo_lock:
            _head_memo[memo_key] = got
    return got


def _fetch(url: str, ua: str, timeout: float, tries: int, head: bool, headers: dict | None) -> Fetched:
    started = time.monotonic()
    last_error = ""
    extra = {**(headers or {}), **_extra_headers(url)}
    for attempt in range(tries):
        try:
            sess = _session(ua)
            r = sess.head(url, timeout=timeout, allow_redirects=True, headers=extra) if head else sess.get(url, timeout=timeout, headers=extra)
            if r.status_code in RETRY and attempt < tries - 1:
                time.sleep(min(2 ** attempt * 1.5, 8))
                continue
            if not head and "charset" not in r.headers.get("content-type", "").lower():
                m = re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', r.content[:4000], re.I)
                r.encoding = m.group(1).decode() if m else "utf-8"
            body = "" if head else r.text
            return Fetched(
                url=url, status=r.status_code, final_url=r.url, text=body,
                headers={k.lower(): v for k, v in r.headers.items()},
                bytes=len(r.content) if not head else int(r.headers.get("content-length", 0) or 0),
                elapsed_ms=int((time.monotonic() - started) * 1000), redirects=len(r.history),
            )
        except requests.TooManyRedirects:
            return Fetched(url=url, error="too many redirects", elapsed_ms=int((time.monotonic() - started) * 1000))
        except requests.RequestException as exc:
            last_error = type(exc).__name__
            if attempt < tries - 1:
                time.sleep(min(2 ** attempt * 1.5, 8))
    return Fetched(url=url, error=last_error or "fetch failed", elapsed_ms=int((time.monotonic() - started) * 1000))


def fetch_as(url: str, crawler: str, **kw) -> Fetched:
    return fetch(url, CRAWLERS[crawler], **kw)


def pmap(fn, items, workers: int = 6):
    """Ordered parallel map with bounded concurrency."""
    items = list(items)
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(items)))) as pool:
        return list(pool.map(fn, items))
