"""HTTP fetching as search and AI crawlers: one thread-local session per user agent, bounded
concurrency, backoff on 429/5xx, at most 3 redirects, and a hard timeout.

The crawler User-Agent strings are the ones the AEO crawler-visibility skill specifies.
"""
from __future__ import annotations

import contextvars
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from requests.utils import DEFAULT_CA_BUNDLE_PATH
from urllib3.util.ssl_ import create_urllib3_context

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
ROBOTS_TOKENS = ("GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User", "anthropic-ai",
                 "PerplexityBot", "Perplexity-User", "Google-Extended", "CCBot", "Bingbot", "Googlebot", "Applebot-Extended")
AI_TOKENS = ("GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User", "anthropic-ai",
             "PerplexityBot", "Perplexity-User", "Google-Extended", "CCBot", "Applebot-Extended")
# Crawlers that fetch pages to answer a user's question right now (blocking them removes citations).
# The other AI tokens (GPTBot, ClaudeBot, anthropic-ai, CCBot, Google-Extended, Applebot-Extended) govern
# training and are a policy choice, reported but not scored.
RETRIEVAL_TOKENS = ("OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot", "Claude-User", "PerplexityBot", "Perplexity-User",
                    "Googlebot", "Bingbot")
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
    public_request: bool = False  # authenticated, cookie-bearing or bypass requests cannot supply transferable evidence

    @property
    def ok(self) -> bool:
        return self.status == 200

    @property
    def is_html(self) -> bool:
        return "html" in self.headers.get("content-type", "").lower()


_tls = None
_tls_lock = threading.Lock()


def _tls_context():
    """One TLS context for the process, with the CA bundle requests uses loaded once. Thread-safe to share."""
    global _tls
    with _tls_lock:
        if _tls is None:
            ctx = create_urllib3_context()          # CERT_REQUIRED and hostname checks, as urllib3's default
            ctx.load_verify_locations(DEFAULT_CA_BUNDLE_PATH)
            _tls = ctx
    return _tls


class SharedTLSAdapter(HTTPAdapter):
    """Verifies certificates exactly like requests' default adapter, against a CA store loaded once: the default
    reloads the whole CA bundle for every new connection (~0.25 s of CPU each; 53 connections, 13 s, in one site's
    crawl measured on 2026-12-04)."""

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = _tls_context()
        super().init_poolmanager(*args, **kwargs)

    def cert_verify(self, conn, url, verify, cert):
        super().cert_verify(conn, url, verify, cert)
        if verify is True and url.lower().startswith("https"):
            conn.ca_certs = None     # the shared context holds the same default bundle; cert_reqs stays CERT_REQUIRED


def _session(ua: str) -> requests.Session:
    sessions = getattr(_local, "sessions", None)
    if sessions is None:
        sessions = _local.sessions = {}
    if ua not in sessions:
        s = requests.Session()
        s.mount("https://", SharedTLSAdapter())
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


def fetch(url: str, ua: str = BROWSER, timeout: float = 20, tries: int = 3, head: bool = False, headers: dict | None = None,
          follow: bool = True) -> Fetched:
    """GET (or HEAD) with backoff. Never raises: failures come back with `error` set.
    `headers` adds request headers. `follow=False` returns the first answer as it is: a redirect comes back with its
    3xx status and its Location header (headers["location"]), and no body."""
    memo_key = (url, ua) if head and not headers and follow else None
    if memo_key:
        with _memo_lock:
            hit = _head_memo.get(memo_key)
        if hit is not None:
            return replace(hit, headers=dict(hit.headers))
    got = _fetch(url, ua, timeout, tries, head, headers, follow)
    if memo_key and got.status:
        with _memo_lock:
            _head_memo[memo_key] = got
    return got


# The monotonic time after which fetch starts no new attempt (no backoff wait, no retry): set for a block with
# retry_budget, and carried into the pmap workers that block starts. A request in flight keeps its own timeout.
_retry_end: contextvars.ContextVar[float | None] = contextvars.ContextVar("aeo_retry_end", default=None)


@contextmanager
def retry_budget(seconds: float):
    """Within this block (and the pmap workers started in it), fetch makes its first attempt as always but no retry
    whose backoff would end more than `seconds` from now: a check that cannot finish in time comes back with its error
    instead of waiting through 3 timeouts (64.5 s for one page, seen on a slow server on 2026-12-09)."""
    token = _retry_end.set(time.monotonic() + max(0.0, float(seconds)))
    try:
        yield
    finally:
        _retry_end.reset(token)


def _may_retry(wait: float) -> bool:
    end = _retry_end.get()
    return end is None or time.monotonic() + wait < end


def _fetch(url: str, ua: str, timeout: float, tries: int, head: bool, headers: dict | None, follow: bool = True) -> Fetched:
    started = time.monotonic()
    last_error = ""
    extra = {**(headers or {}), **_extra_headers(url)}
    for attempt in range(tries):
        try:
            sess = _session(ua)
            if head:
                r = sess.head(url, timeout=timeout, allow_redirects=follow, headers=extra)
            elif follow:
                r = sess.get(url, timeout=timeout, headers=extra)
            else:
                r = sess.get(url, timeout=timeout, headers=extra, allow_redirects=False)
            if r.status_code in RETRY and attempt < tries - 1 and _may_retry(min(2 ** attempt * 1.5, 8)):
                time.sleep(min(2 ** attempt * 1.5, 8))
                continue
            if not head and "charset" not in r.headers.get("content-type", "").lower():
                m = re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', r.content[:4000], re.I)
                r.encoding = m.group(1).decode() if m else "utf-8"
            body = "" if head or (not follow and 300 <= r.status_code < 400) else r.text
            sent = getattr(getattr(r, "request", None), "headers", None)
            public = bool(sent is not None and not head and not extra and not r.history and not any(
                k.lower() in {"authorization", "cookie", "proxy-authorization", BYPASS_HEADER.lower()} for k in sent))
            return Fetched(
                url=url, status=r.status_code, final_url=r.url, text=body,
                headers={k.lower(): v for k, v in r.headers.items()},
                bytes=len(r.content) if not head else int(r.headers.get("content-length", 0) or 0),
                elapsed_ms=int((time.monotonic() - started) * 1000), redirects=len(r.history), public_request=public,
            )
        except requests.TooManyRedirects:
            return Fetched(url=url, error="too many redirects", elapsed_ms=int((time.monotonic() - started) * 1000))
        except requests.RequestException as exc:
            last_error = type(exc).__name__
            if attempt < tries - 1:
                if not _may_retry(min(2 ** attempt * 1.5, 8)):
                    break
                time.sleep(min(2 ** attempt * 1.5, 8))
    return Fetched(url=url, error=last_error or "fetch failed", elapsed_ms=int((time.monotonic() - started) * 1000))


def fetch_as(url: str, crawler: str, **kw) -> Fetched:
    return fetch(url, CRAWLERS[crawler], **kw)


def pmap(fn, items, workers: int = 6, until: float | None = None, clock=None, missing=None):
    """Ordered parallel map with bounded concurrency. Each call runs in a copy of the caller's context (retry_budget
    carries over). With `until` (a time on `clock`, default time.monotonic) no item is started after it: those items
    come back as `missing`, so the caller can leave them for a later run; items already started finish."""
    items = list(items)
    if not items:
        return []
    parent = contextvars.copy_context()
    n = max(1, min(workers, len(items)))
    if until is None:
        with ThreadPoolExecutor(max_workers=n) as pool:
            return list(pool.map(lambda i: parent.copy().run(fn, i), items))
    clock = clock or time.monotonic
    out = [missing] * len(items)
    order = iter(range(len(items)))
    lock = threading.Lock()

    def worker():
        while clock() < until:
            with lock:
                i = next(order, None)
            if i is None:
                return
            out[i] = parent.copy().run(fn, items[i])
    with ThreadPoolExecutor(max_workers=n) as pool:
        for f in [pool.submit(worker) for _ in range(n)]:
            f.result()
    return out


# ---------------- request counts (v21, C30.G): every requests call, per host, for the run record ----------------

_REQ_LOCK = threading.Lock()
REQUESTS: dict[str, int] = {}
_counting = [False]


def count_requests() -> None:
    """Count every request sent through `requests` (any session), per host. Installed once by the CLI; a measurement
    only: the request itself is unchanged. urllib calls (the wake script, the lock store's file mode) are not counted."""
    if _counting[0]:
        return
    _counting[0] = True
    send = HTTPAdapter.send

    def counted(self, request, *a, **k):
        host = (urlsplit(getattr(request, "url", "") or "").hostname or "?").lower().removeprefix("www.")
        with _REQ_LOCK:
            REQUESTS[host] = REQUESTS.get(host, 0) + 1
        return send(self, request, *a, **k)
    HTTPAdapter.send = counted


def requests_since(before: dict[str, int], top: int = 8) -> dict:
    """{"total": n, "by_host": {host: n}} of the requests sent since the `before` snapshot (dict(REQUESTS))."""
    with _REQ_LOCK:
        now = dict(REQUESTS)
    diff = {h: n - before.get(h, 0) for h, n in now.items() if n - before.get(h, 0) > 0}
    hosts = dict(sorted(diff.items(), key=lambda kv: (-kv[1], kv[0]))[:top])
    return {"total": sum(diff.values()), "by_host": hosts}
