"""Skill: AEO Crawler Visibility Monitor (daily, first in the sequence) + the page audit.

Fetches the page set as GPTBot and Googlebot (the full crawler set on critical and most-cited
pages), compares with the saved baseline and posts only regressions, with a Monday all-clear.
The same fetches feed the AEO page audit (aeo/score.py), so each page is downloaded once a day.
When max_pages cannot hold the sitemap, the rest rotates least recently checked first (never checked before all), so
every sitemap URL is checked within 7 runs however far apart the runs are; the result reports the coverage. robots.txt
rules that keep search or AI crawlers off sitemap URLs become owner actions (read-only: never edited from here). They
close (C6 sweep) only after a run that read robots.txt and the whole sitemap; an AI-training opt-out the owner closed is
not raised again until robots.txt blocks another training token, or blocks one again after lifting it.
"""
from __future__ import annotations

import hashlib
import html as htmllib
import math
import re
from collections import Counter
from dataclasses import asdict
from urllib.parse import urlsplit

from datetime import date, timedelta

from .. import quality, store
from ..config import Site, norm_url
from ..discover import read_llms, read_robots, read_sitemaps
from ..http import AI_CRAWLERS, BYPASS_HEADER, CRAWLERS, RETRIEVAL_TOKENS, Fetched, fetch, fetch_as, is_challenge, pmap
from ..page import is_shell, parse
from ..score import SCORE_VERSION, PageContext, audit
from ..searchdata import load as load_search
from . import Ctx, owner_dm, publish
from .answers import load_answers

RECENT_DAYS = 14        # a URL first seen in the sitemap this recently is crawled every day
PROBES = 3              # fetches per crawler before deciding the host challenges that crawler from this runner
# robots.txt tokens checked against every sitemap URL. The first five fetch pages to rank or answer: a Disallow takes
# the pages out of that engine. The other four govern AI model training (Google-Extended also Gemini grounding), not
# search inclusion or ranking: keeping them out is the owner's policy choice.
SEARCH_BOTS = ("Googlebot", "Bingbot", "OAI-SearchBot", "ChatGPT-User", "PerplexityBot")
POLICY_BOTS = ("GPTBot", "ClaudeBot", "Google-Extended", "Applebot-Extended")
ROBOTS_SOURCE = "crawler monitor:robots"   # its own source: the robots actions are recomputed on every complete run (C6)

COMPARISON = re.compile(r"(^|[/-])(vs|versus|alternatives?|compare|comparison|best)([/-]|$)", re.I)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_H1 = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
_META = re.compile(r"<meta\b[^>]*>", re.I)
_LINK = re.compile(r"<link\b[^>]*>", re.I)
_ATTR = re.compile(r'([a-zA-Z:-]+)\s*=\s*("([^"]*)"|\'([^\']*)\')')
_LD = re.compile(r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.I | re.S)
_TYPES = re.compile(r'"@type"\s*:\s*(\[[^\]]*\]|"[^"]*")')
_NOISE = re.compile(r"<(script|style|noscript|template|svg)\b.*?</\1\s*>", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")


def _attrs(tag: str) -> dict:
    return {m.group(1).lower(): (m.group(3) if m.group(3) is not None else m.group(4)) for m in _ATTR.finditer(tag)}


def _strip(fragment: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(_TAG.sub(" ", fragment))).strip()


def coarse(n: int) -> int:
    """Two significant figures: the regression rules compare ratios, and exact byte counts
    (nonces, timestamps in the HTML) would rewrite every baseline row every day."""
    return int(float(f"{n:.2g}")) if n else 0


BLOCK_STATUS = (401, 403, 429, 503)


def blocked(facts: dict) -> bool:
    """Refused or challenged, as opposed to served (a timeout is not a block)."""
    return bool(facts.get("challenge")) or facts.get("status") in BLOCK_STATUS


def quick_facts(f) -> dict:
    """The per-fetch fields the baseline stores (cheap regex parse, same for every crawler)."""
    if f.error or not f.status:
        return {"status": 0, "error": f.error, "bytes": 0, "text": 0, "shell": False}
    html = f.text if f.is_html else ""
    robots, canonical = [], ""
    for tag in _META.findall(html[:200000]):
        a = _attrs(tag)
        if a.get("name", "").lower() in ("robots", "googlebot", "gptbot"):
            robots.append(a.get("content", "").lower())
    for tag in _LINK.findall(html[:200000]):
        a = _attrs(tag)
        if "canonical" in a.get("rel", "").lower().split():
            canonical = a.get("href", "")
    flags = ",".join(robots) + "," + f.headers.get("x-robots-tag", "").lower()
    ld = _LD.findall(html)
    types = sorted({t.strip().strip('"') for block in ld for m in _TYPES.findall(block) for t in m.strip("[]").split(",") if t.strip()})
    text = len(_strip(_NOISE.sub(" ", html.split("<body", 1)[-1]))) if html else 0
    title = _TITLE.search(html)
    h1 = _H1.search(html)
    facts = {
        "status": f.status, "final_url": f.final_url, "redirects": f.redirects, "bytes": coarse(f.bytes),
        "title": _strip(title.group(1))[:200] if title else "", "h1": _strip(h1.group(1))[:200] if h1 else "",
        "robots": ",".join(x for x in ("noindex", "nofollow", "noarchive") if x in flags),
        "canonical": canonical, "jsonld": len(ld), "types": types,
        "faq": "FAQPage" in types, "article": any(t in types for t in ("Article", "BlogPosting", "NewsArticle")),
        "org": "Organization" in types, "app": "SoftwareApplication" in types,
        "text": coarse(text), "shell": f.status == 200 and is_shell(text, html),
    }
    if is_challenge(f.status, f.headers, f.text):
        facts["challenge"] = True
    elif f.status == 200:   # validators for tomorrow's conditional GET, where the site sends them
        for header, key in (("etag", "etag"), ("last-modified", "last_modified")):
            if f.headers.get(header):
                facts[key] = f.headers[header][:200]
    return facts


def _hash(s: str) -> int:
    return int(hashlib.sha1(s.encode()).hexdigest()[:8], 16)


def build_page_set(site: Site, sitemap: dict, demand: dict[str, float], cited: Counter, day,
                   first_seen: dict[str, str] | None = None,
                   last_checked: dict[str, str] | None = None) -> tuple[list[str], set[str]]:
    """The URLs to check today, and the ones that get the full crawler set.

    "Recent" means first seen in the sitemap within RECENT_DAYS, not a recent lastmod: the fixer's own saves move
    lastmod, which put 98-99% of two sites in the always-crawl set and defeated the weekly rotation. The always set
    is capped at max_pages; what it cannot hold rotates with the rest, so every URL is still checked weekly.
    With `last_checked` ({norm url: day}) the rest is taken least recently checked first, never checked before all,
    instead of by weekday: every URL within 7 runs even when runs skip days, at the same number of URLs per run."""
    urls = [u for u in sitemap if in_scope(site, u)]
    critical = {site.abs(p) for p in site.critical_pages} | {site.home}
    comparisons = {u for u in urls if COMPARISON.search(urlsplit(u).path)}
    since = str(day - timedelta(days=RECENT_DAYS))
    recent = {u for u in urls if (first_seen or {}).get(norm_url(u), "") >= since}
    top_demand = {u for u, _ in sorted(((u, demand.get(norm_url(u), 0)) for u in urls), key=lambda x: -x[1])[:20] if _ > 0}
    by_norm = {norm_url(u): u for u in urls}
    top_cited = {by_norm[k] for k, _ in cited.most_common(40) if k in by_norm}
    top_cited = set(list(top_cited)[:20])
    full_set = critical | top_cited
    if len(urls) + len(critical) <= site.max_pages:
        return list(dict.fromkeys([*critical, *urls])), full_set
    always = list(dict.fromkeys([*critical, *sorted(recent), *sorted(top_cited), *sorted(top_demand), *sorted(comparisons)]))
    always = always[:max(site.max_pages, len(critical))]
    rest = sorted((u for u in urls if u not in set(always)), key=_hash)
    chunk = math.ceil(len(rest) / 7)
    allowance = max(site.max_pages - len(always), chunk)  # never lose weekly coverage
    if last_checked is not None:
        rest.sort(key=lambda u: last_checked.get(norm_url(u), ""))   # stable: the hash order breaks ties
        return always + rest[:allowance], full_set
    start = (day.toordinal() % 7) * chunk
    return always + rest[start:start + allowance], full_set


def in_scope(site: Site, u: str) -> bool:
    """A sitemap URL the crawler covers: on the site, and in its page_sections when it has any."""
    path = urlsplit(u).path or "/"
    return site.owns(u) and (not site.page_sections or path == "/" or any(path.startswith(p) for p in site.page_sections))


def checked_dates(base: dict | None, audit_rows: dict) -> dict[str, str]:
    """{norm url: last day the crawler checked it}. Until the baseline holds a URL's day, its page audit day stands
    in (a 304 keeps an older one, which only moves the URL forward in the rotation)."""
    out = {k: str(v["checked"])[:10] for k, v in (audit_rows or {}).items() if isinstance(v, dict) and v.get("checked")}
    out.update({k: str(v)[:10] for k, v in ((base or {}).get("last_checked") or {}).items() if v})
    return out


def sitemap_coverage(site: Site, sitemap: dict, last_checked: dict[str, str], day) -> dict:
    """How much of the sitemap the crawler has checked: ever, in the last 7 days, never, and the oldest check."""
    scope = {norm_url(u) for u in sitemap if in_scope(site, u)}
    days = [last_checked[k] for k in scope if k in last_checked]
    week = str(day - timedelta(days=7))
    oldest = min(days) if days else None
    return {"sitemap_urls": len(scope), "checked": len(days), "never_checked": len(scope) - len(days),
            "checked_share": round(len(days) / len(scope), 3) if scope else None,
            "checked_7d": sum(1 for d in days if d > week),
            "oldest_check": oldest, "oldest_days": (day - date.fromisoformat(oldest)).days if oldest else None}


def _robots_path(u: str) -> str:
    """The part of a URL robots.txt rules match: path and query."""
    parts = urlsplit(u)
    return (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


def robots_blocks(robots, paths: list[str]) -> dict[str, dict]:
    """{token: {"urls": n, "example": path}} for every SEARCH_BOTS and POLICY_BOTS token robots.txt keeps off any of
    `paths` (Google's longest-match rules; a token without its own group follows `*`)."""
    out = {}
    for token in (*SEARCH_BOTS, *POLICY_BOTS):
        hit = [p for p in paths if not robots.allowed(token, p)]
        if hit:
            out[token] = {"urls": len(hit), "example": hit[0]}
    return out


def policy_accepted(domain: str, key: str, state: dict, blocked: set[str], complete: bool) -> dict:
    """{"accepted": AI-training tokens whose opt-out the owner accepted, "decided": the id of the owner's close they
    came from}. The tokens the last policy action named (its text is what the owner saw) join once, when the owner
    closed it, done or dismissed (the sweep's close means robots.txt lifted them: no decision). A complete run forgets
    accepted tokens robots.txt no longer blocks, so blocking one again asks again."""
    from .refresh import OWNER_CLOSE        # lazy: refresh pulls in the WordPress client
    accepted, decided = set(state.get("accepted") or []), state.get("decided")
    rows = [r for r in store.actions() if r.get("site") == domain and r.get("key") == key]
    if rows and all(r.get("status") == "done" for r in rows):
        last = max(rows, key=lambda r: r.get("id") or 0)
        if last.get("id") != decided and OWNER_CLOSE.search(str(last.get("evidence") or "")):
            text = str(last.get("action") or "")
            accepted |= {t for t in POLICY_BOTS if re.search(rf"(?<![\w-]){re.escape(t)} \(\d+ of \d+ sitemap paths\)", text)}
            decided = last.get("id")
    return {"accepted": sorted(accepted & blocked if complete else accepted), "decided": decided}


def robots_actions(site: Site, blocks: dict[str, dict], total: int, day, policy: dict | None = None,
                   complete: bool = True) -> tuple[list[str], dict]:
    """One owner action per kind of robots.txt block (search and answer crawlers; AI training tokens). Returns the
    action keys of every current block, for the sweep that closes the ones robots.txt no longer has, and the policy
    state to keep (policy_accepted): AI-training tokens the owner accepted are left out, so a dismissed opt-out is not
    raised again every day."""
    keys = []
    policy = dict(policy or {})
    for kind, tokens, impact in (("search", SEARCH_BOTS, 300.0), ("policy", POLICY_BOTS, 20.0)):
        hit = {t: b for t, b in blocks.items() if t in tokens}
        key = f"robots {kind} {site.domain}"
        if kind == "policy":
            policy = policy_accepted(site.domain, key, policy, set(hit), complete)
            hit = {t: b for t, b in hit.items() if t not in policy["accepted"]}
        if not hit:
            continue
        which = ", ".join(f"{t} ({b['urls']} of {total} sitemap paths)" for t, b in hit.items())
        if kind == "search":
            text = (f"robots.txt on {site.domain} disallows {which}: remove those Disallow rules for content paths, or "
                    f"these engines cannot fetch, rank or cite the pages (the engine never edits robots.txt)")
        else:
            text = (f"robots.txt on {site.domain} opts {which} out: these tokens govern AI model training (Google-Extended "
                    f"also Gemini grounding), not search inclusion or ranking; keep them if that is your policy, else "
                    f"remove the Disallow (the engine never edits robots.txt)")
        example = next(iter(hit.values()))["example"]
        store.add_action(site.domain, text, ROBOTS_SOURCE, "Owner", link=f"https://{site.domain}/robots.txt",
                         evidence=f"{day}: e.g. {example}", impact=impact, when=day, key=key)
        keys += store.action_keys(text, key)
    return keys, policy


def update_first_seen(base: dict | None, sitemap_norms: set[str], day) -> dict[str, str]:
    """{norm url: day first seen in the sitemap} for URLs that appeared since tracking began, kept 30 days.
    URLs already listed when tracking began are not recent. A run after an incomplete or failed sitemap read, or a
    jump of more than half the sitemap, marks nothing new: that is a read glitch, not publishing."""
    base = base or {}
    first_seen = dict(base.get("first_seen") or {})
    prev = set(base.get("sitemap_urls") or [])
    if prev and base.get("sitemap_complete", True) and sitemap_norms:
        new = [k for k in sitemap_norms if k not in prev and k not in first_seen]
        if len(new) <= max(50, len(prev) // 2):
            first_seen.update({k: str(day) for k in new})
    if not sitemap_norms:
        return first_seen
    keep = str(day - timedelta(days=30))
    return {k: v for k, v in sorted(first_seen.items()) if v >= keep and k in sitemap_norms}


def conditional_jobs(jobs: list[tuple[str, str]], rows: dict, full_set: set[str], audit_rows: dict, day) -> set[tuple[str, str]]:
    """Fetches that may be conditional GETs (If-None-Match / If-Modified-Since) because yesterday's row holds
    validators. Never for full-crawler-set URLs, and each URL gets one full GET a week on its own weekday, since a
    cache's 304 could hide a change. Googlebot's fetch feeds the audit, so it is conditional only when the audit
    row was made by this score version."""
    out = set()
    for u, ua in jobs:
        row = rows.get(f"{u}|{ua}") or {}
        if row.get("status") != 200 or row.get("challenge") or not (row.get("etag") or row.get("last_modified")):
            continue
        if u in full_set or (day.toordinal() + _hash(u)) % 7 == 0:
            continue
        if ua == "Googlebot" and (audit_rows.get(norm_url(u)) or {}).get("v") != SCORE_VERSION:
            continue
        out.add((u, ua))
    return out


def fetch_jobs(jobs: list[tuple[str, str]], rows: dict, conditional: set, workers: int) -> tuple[dict, set[str]]:
    """Fetch (url, crawler) jobs. PROBES URLs per crawler go first: a crawler whose probes all get a bot challenge
    is not asked again on this host this run (its other fetches come back as skipped challenges, so the vantage
    check marks them unverifiable without ~300 wasted GETs a day). Returns ({job: Fetched}, walled crawlers)."""
    def get(job):
        u, ua = job
        row = rows.get(f"{u}|{ua}") or {}
        headers = {}
        if job in conditional:
            if row.get("etag"):
                headers["If-None-Match"] = row["etag"]
            if row.get("last_modified"):
                headers["If-Modified-Since"] = row["last_modified"]
        return fetch_as(u, ua, timeout=20, headers=headers or None)

    by_ua: dict[str, list[tuple[str, str]]] = {}
    for j in jobs:
        by_ua.setdefault(j[1], []).append(j)
    probes = [j for ua_jobs in by_ua.values() for j in ua_jobs[:PROBES]]
    fetched = dict(zip(probes, pmap(get, probes, workers=workers)))
    walled = {ua for ua, ua_jobs in by_ua.items()
              if all(is_challenge(fetched[j].status, fetched[j].headers, fetched[j].text) for j in ua_jobs[:PROBES])}
    rest = [j for j in jobs if j not in fetched and j[1] not in walled]
    fetched.update(zip(rest, pmap(get, rest, workers=workers)))
    for j in jobs:
        fetched.setdefault(j, Fetched(url=j[0], error="skipped: bot challenge on every probe"))
    return fetched, walled


def job_facts(job: tuple[str, str], f: Fetched, rows: dict, walled: set[str]) -> dict:
    """The baseline facts for one fetch: a 304 keeps yesterday's row, a skipped fetch is a challenge."""
    old = rows.get(f"{job[0]}|{job[1]}")
    if f.status == 304 and old:
        return dict(old)
    if job[1] in walled and not f.status:
        return {"status": 0, "error": f.error, "challenge": True}
    return quick_facts(f)


def _cited_counts(domain: str, day) -> Counter:
    """Citations per page in the last 30 days of fresh answers (a reused copy is not a citation)."""
    c = Counter()
    for a in load_answers(domain, day - timedelta(days=29), day, fresh_only=True):
        for cit in a.get("citations", []):
            c[norm_url(cit["url"])] += 1
    return c


# ---------------- regression rules ----------------

def compare_fetch(url: str, ua: str, old: dict | None, new: dict, google_now: dict | None, critical: bool) -> tuple[list[dict], list[dict]]:
    regs, fixes = [], []

    def reg(code, text):
        regs.append({"code": code, "url": url, "ua": ua, "text": text})

    def fix(code, text):
        fixes.append({"code": code, "url": url, "ua": ua, "text": text})

    if old is None:
        return regs, fixes
    if old.get("status") == 200 and new.get("status") != 200:
        reg("status", f"status 200 → {new.get('status') or new.get('error')}")
    elif old.get("status") != 200 and new.get("status") == 200:
        fix("status", f"status {old.get('status')} → 200")
    if new.get("redirects", 0) > 1 and old.get("redirects", 0) <= 1:
        reg("redirect_chain", f"{new['redirects']}-hop redirect chain")
    if new.get("status") != 200:
        return regs, fixes
    added = [f for f in ("noindex", "nofollow", "noarchive") if f in new.get("robots", "") and f not in old.get("robots", "")]
    if added:
        reg("robots_meta", f"now serves {', '.join(added)}")
    removed = [f for f in ("noindex",) if f in old.get("robots", "") and f not in new.get("robots", "")]
    if removed:
        fix("robots_meta", "noindex removed")
    if old.get("bytes") and new.get("bytes", 0) < old["bytes"] * 0.4:
        reg("bytes_drop", f"{old['bytes']:,} → {new['bytes']:,} bytes")
    if ua in AI_CRAWLERS and google_now:
        if new.get("shell") and not google_now.get("shell") and not old.get("shell"):
            reg("app_shell", f"empty app shell for {ua} ({new['text']:,} chars) while Googlebot gets {google_now['text']:,}")
        if google_now.get("status") == 200 and new.get("bytes", 0) < google_now.get("bytes", 0) * 0.5 and old.get("bytes", 0) >= google_now.get("bytes", 0) * 0.5:
            reg("ua_mismatch", f"{ua} gets {new['bytes']:,} bytes vs Googlebot {google_now['bytes']:,}")
    if old.get("shell") and not new.get("shell"):
        fix("app_shell", f"full page again ({new['text']:,} chars)")
    if old.get("canonical") and new.get("canonical") and norm_url(old["canonical"]) != norm_url(new["canonical"]):
        reg("canonical", f"canonical {old['canonical']} → {new['canonical']}")
    if old.get("jsonld", 0) > 0 and new.get("jsonld", 0) == 0:
        reg("jsonld_removed", f"JSON-LD blocks {old['jsonld']} → 0")
    elif old.get("jsonld", 0) == 0 and new.get("jsonld", 0) > 0:
        fix("jsonld_added", f"JSON-LD added ({', '.join(new.get('types', [])[:3])})")
    if critical and old.get("org") and not new.get("org"):
        reg("org_removed", "Organization schema gone")
    if old.get("title") and not new.get("title"):
        reg("title_missing", "title missing")
    if old.get("h1") and not new.get("h1"):
        reg("h1_missing", "H1 missing")
    return regs, fixes


def _group(items: list[dict]) -> list[str]:
    """Group identical regressions: one line with the count and 3 example URLs."""
    by: dict[tuple, list[dict]] = {}
    for r in items:
        by.setdefault((r["code"], r.get("ua", "")), []).append(r)
    out = []
    for (code, ua), rows in sorted(by.items(), key=lambda kv: -len(kv[1])):
        urls = list(dict.fromkeys(r["url"] for r in rows))
        ex = ", ".join(urls[:3])
        who = f" ({ua})" if ua else ""
        out.append(f"{len(urls)} pages{who}: {rows[0]['text']} — e.g. {ex}" if len(urls) > 1 else f"{urls[0]}{who}: {rows[0]['text']}")
    return out


FIX_TEXT = {
    "status": "restore HTTP 200", "redirect_chain": "collapse the redirect chain to one hop",
    "robots_meta": "remove the robots noindex/nofollow/noarchive", "bytes_drop": "restore the full HTML",
    "app_shell": "serve the server-rendered page to AI crawlers", "ua_mismatch": "serve AI crawlers the same HTML as Googlebot",
    "canonical": "point the canonical back at the page itself", "jsonld_removed": "restore the JSON-LD blocks",
    "org_removed": "restore Organization schema",
    "title_missing": "restore the <title>", "h1_missing": "restore the H1", "robots_txt": "remove the Disallow for AI crawlers in robots.txt",
    "robots_training": "confirm the AI-training opt-out in robots.txt is your policy, else remove the Disallow",
    "sitemap_drop": "put the URLs back in the sitemap", "llms_drop": "put the URLs back in llms.txt", "llms_404": "fix or remove dead llms.txt links",
}
FIX_OWNER = {"robots_training": "Owner"}     # whose call the fix is; every other regression is Eng's
ROBOTS_CODES = ("robots_txt", "robots_training")


def robots_regression(code: str, domain: str, tokens: list[str]) -> dict:
    """A robots.txt regression: AI tokens newly disallowed at "/", answer crawlers ("robots_txt") or AI-training
    tokens ("robots_training")."""
    text = (f"robots.txt now disallows {', '.join(tokens)}" if code == "robots_txt"
            else f"robots.txt now opts {', '.join(tokens)} out of AI training")
    return {"code": code, "url": f"https://{domain}/robots.txt", "ua": "", "tokens": list(tokens), "text": text}


def run(ctx: Ctx, site: Site) -> dict:
    day, log = ctx.day, ctx.log
    log(f"[{site.domain}] crawler monitor")
    robots = read_robots(site)
    sitemap_failures: list[str] = []
    sitemap = read_sitemaps(site, robots, failures=sitemap_failures)
    llms = read_llms(site)
    llms_main = next((l for l in llms if l.url.endswith("llms.txt") and l.status == 200), None)
    llms_urls = set().union(*(l.urls for l in llms if l.status == 200)) if llms else set()
    sd = load_search(site.domain)
    demand = {k: sd.page_value(v["url"]) for k, v in sd.pages.items()}
    for k, v in sd.bing_pages.items():
        demand[k] = demand.get(k, 0) + v.get("clicks", 0)
    cited = _cited_counts(site.domain, day)
    bpath = store.data("crawl", f"{site.domain}.json")
    rpath = store.data("crawl", f"{site.domain}-rows.json")
    base = store.read_json(bpath)
    if base is not None and "rows" not in base:
        base["rows"] = store.read_json(rpath, {}) or {}
    old_rows = (base or {}).get("rows", {})
    first_seen = update_first_seen(base, {norm_url(u) for u in sitemap}, day)
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    last_checked = checked_dates(base, audit_rows)
    urls, full_set = build_page_set(site, sitemap, demand, cited, day, first_seen, last_checked)
    log(f"[{site.domain}] {len(sitemap)} sitemap URLs, checking {len(urls)} today ({len(full_set)} with every crawler)")
    last_checked.update({norm_url(u): str(day) for u in urls})
    if sitemap:
        live_norms = {norm_url(u) for u in sitemap}
        last_checked = {k: v for k, v in last_checked.items() if k in live_norms}
    coverage = sitemap_coverage(site, sitemap, last_checked, day)

    jobs = [(u, ua) for u in urls for ua in (CRAWLERS if u in full_set else ("Googlebot", "GPTBot"))]
    conditional = conditional_jobs(jobs, old_rows, full_set, audit_rows, day)
    fetched, walled = fetch_jobs(jobs, old_rows, conditional, site.concurrency)
    all_facts = {f"{u}|{ua}": job_facts((u, ua), f, old_rows, walled) for (u, ua), f in fetched.items()}
    revalidated = sum(1 for f in fetched.values() if f.status == 304)
    if conditional:
        log(f"[{site.domain}] {len(conditional)} conditional GETs, {revalidated} unchanged (304)")
    host_walled = bool(walled) and walled >= {ua for _, ua in jobs}
    if walled:
        log(f"[{site.domain}] bot challenge on every probe for {', '.join(sorted(walled))}: their other fetches skipped this run")
    facts = all_facts
    unverifiable, vantage_why = vantage_check(site, facts, log)
    if unverifiable:
        jobs = [j for j in jobs if j[0] not in unverifiable]
        facts = {k: v for k, v in facts.items() if k.split("|")[0] not in unverifiable}

    # ---------- baseline ----------
    robots_known = robots.status != 0 and robots.status not in BLOCK_STATUS and robots.status < 500
    if not robots_known and base:  # refused or down: yesterday's rules still stand, nothing to compare
        robots_state = {k: base.get(k) for k in ("robots_status", "robots_text", "blocked_ai")}
    else:
        robots_state = {"robots_status": robots.status, "robots_text": robots.text[:20000], "blocked_ai": robots.blocked_ai("/")}
    now_state = {
        **robots_state,
        "sitemap_urls": sorted(norm_url(u) for u in sitemap), "sitemap_complete": not sitemap_failures,
        "sitemap_failures": sitemap_failures[:20], "llms_urls": sorted(llms_urls),
        "llms_status": llms_main.status if llms_main else 0, "first_seen": first_seen,
        "last_checked": dict(sorted(last_checked.items())),
    }
    # robots.txt against every content path (sitemap URLs, the home page): only when today's robots.txt was read. Only
    # a complete sitemap read gives every path, so only then do the robots actions report current_keys (C6: what they
    # no longer find closes). A failed or partial read still raises the blocks it proves and keeps the last complete
    # read's counts.
    robots_keys = None
    robots_tracked: set[str] = set()   # tokens a robots owner action covers today: raised, kept open or accepted
    prev_blocked = (base or {}).get("robots_blocked") or {}
    now_state["robots_policy"] = (base or {}).get("robots_policy") or {}
    if robots_known:
        complete = bool(sitemap) and not sitemap_failures
        paths = sorted({_robots_path(u) for u in sitemap if site.owns(u)} | {"/"})
        found = robots_blocks(robots, paths)
        robots_tracked = set(found)
        now_state["robots_blocked"] = found if complete else {**found, **prev_blocked}
        keys, now_state["robots_policy"] = robots_actions(site, found, len(paths), day, now_state["robots_policy"], complete)
        if complete:
            robots_keys = keys
    else:
        now_state["robots_blocked"] = prev_blocked
    regs, fixes = [], []
    if base:
        for (u, ua) in jobs:
            new = facts[f"{u}|{ua}"]
            g = facts.get(f"{u}|Googlebot")
            r, fx = compare_fetch(u, ua, old_rows.get(f"{u}|{ua}"), new, g, u in full_set)
            regs += r
            fixes += fx
        newly_blocked = sorted(set(now_state["blocked_ai"] or []) - set(base.get("blocked_ai") or [])) if robots_known else []
        unblocked = sorted(set(base.get("blocked_ai") or []) - set(now_state["blocked_ai"] or [])) if robots_known else []
        # answer crawlers lose citations (remove the Disallow); AI-training tokens are the owner's policy (confirm it)
        answer = [t for t in newly_blocked if t in RETRIEVAL_TOKENS]
        training = [t for t in newly_blocked if t not in RETRIEVAL_TOKENS]
        regs += [robots_regression(c, site.domain, ts) for c, ts in (("robots_txt", answer), ("robots_training", training)) if ts]
        if unblocked:
            fixes.append({"code": "robots_txt", "url": f"https://{site.domain}/robots.txt", "ua": "", "text": f"robots.txt allows {', '.join(unblocked)} again"})
        if sitemap:  # an unreachable sitemap is not evidence that URLs were dropped
            dropped = sorted(set(base.get("sitemap_urls", [])) - set(now_state["sitemap_urls"]))
            if 0 < len(dropped) <= max(50, len(base.get("sitemap_urls", [])) // 2):
                regs += [{"code": "sitemap_drop", "url": "https://" + d, "ua": "", "text": "dropped from the sitemap"} for d in dropped]
        if llms_main and llms_main.status == 200 and base.get("llms_urls"):
            gone = sorted(set(base["llms_urls"]) - llms_urls)
            regs += [{"code": "llms_drop", "url": "https://" + d, "ua": "", "text": "dropped from llms.txt"} for d in gone[:200]]
        elif base.get("llms_status") == 200 and (not llms_main or llms_main.status != 200):
            regs.append({"code": "llms_drop", "url": f"https://{site.domain}/llms.txt", "ua": "", "text": f"llms.txt now returns {llms_main.status if llms_main else 'nothing'}"})
    # llms.txt links that do not resolve (rotating sample of 120 a day)
    llms_links = sorted({u for l in llms if l.status == 200 for _, u in l.links if site.owns(u)})
    if llms_links:
        start = (day.toordinal() * 120) % len(llms_links)
        sample = (llms_links + llms_links)[start:start + min(120, len(llms_links))]
        heads = pmap(lambda u: fetch(u, head=True, tries=2, timeout=15), sample, workers=site.concurrency)
        dead = [h.url for h in heads if h.status in (404, 410)]
        prev_dead = set((base or {}).get("llms_dead", []))
        regs += [{"code": "llms_404", "url": u, "ua": "", "text": "llms.txt link returns 404"} for u in dead if u not in prev_dead]
        now_state["llms_dead"] = sorted(set(dead) | (prev_dead - set(sample)))

    rows = dict((base or {}).get("rows", {}))
    rows.update(facts)
    live = {norm_url(u) for u in sitemap} | {norm_url(site.abs(p)) for p in site.critical_pages}
    rows = {k: v for k, v in rows.items() if norm_url(k.split("|")[0]) in live} if sitemap else rows
    first_run = base is None
    store.write_json(bpath, {"site": site.domain, "created": (base or {}).get("created", str(day)), "updated": str(day), **now_state})
    store.write_rows(rpath, dict(sorted(rows.items())))

    # ---------- page audit (Googlebot fetch) ----------
    # A page unverifiable only because an AI crawler was challenged is still audited from Googlebot's own fetch.
    auditable = [u for u in urls if u not in unverifiable or (all_facts.get(f"{u}|Googlebot") or {}).get("status") == 200
                 and not blocked(all_facts.get(f"{u}|Googlebot") or {})]
    site_links: set[str] = set()
    audits = _audit_pages(ctx, site, fetched, facts, auditable, sitemap, robots, sd, site_links)
    quality_result = quality.run(ctx, site, sitemap, site_links, sd)

    # ---------- change history ----------
    if regs or fixes:
        lines = [f"- {day} · {len(regs)} regressions · {len(fixes)} fixes"] + [f"  - REGRESSION {r['url']} · {r.get('ua', '')} · {r['text']}" for r in regs[:300]] + \
                [f"  - FIX {f['url']} · {f.get('ua', '')} · {f['text']}" for f in fixes[:100]]
        store.prepend_section(site.domain, "Crawler change history", lines, keep=1500)

    in_sitemap_share = 100.0
    llms_share = (100.0 * sum(1 for u in urls if norm_url(u) in llms_urls) / len(urls)) if (llms_urls and urls) else 0.0
    if unverifiable:
        if host_walled:
            text = (f"Add a WAF rule on {site.domain} that skips bot challenges when header {BYPASS_HEADER} equals the AEO_BYPASS_TOKEN "
                    f"secret: every crawler check from the autopilot was challenged ({PROBES} probes per crawler), so {len(unverifiable)} "
                    f"page(s) were skipped")
        else:
            text = (f"Bot protection stops the autopilot's crawler checks on {len(unverifiable)} page(s), so they were "
                    f"skipped: add a WAF rule that skips challenges when header {BYPASS_HEADER} equals the AEO_BYPASS_TOKEN secret")
        store.add_action(site.domain, text, "crawler monitor", "Owner", link=sorted(unverifiable)[0],
                         evidence=vantage_why, impact=150.0, when=day, key=f"crawler vantage {site.domain}")
    result = {"checked": len(urls) - len(unverifiable), "unverifiable": len(unverifiable),
              "fetches": sum(1 for f in fetched.values() if f.status or not f.error.startswith("skipped")),
              "revalidated": revalidated, "walled": sorted(walled),
              "regressions": len(regs), "fixes": len(fixes), "first_run": first_run,
              "audited": len(audits), "llms_share": round(llms_share), "blocked_ai": now_state["blocked_ai"], "sitemap_urls": len(sitemap),
              "quality": quality_result, "sitemap_coverage": coverage,
              "robots_blocked": {t: b["urls"] for t, b in (now_state["robots_blocked"] or {}).items()}}
    if robots_keys is not None:   # robots.txt read today: every current robots action, so the sweep closes lifted ones
        result["current_keys"] = {ROBOTS_SOURCE: robots_keys}
    if coverage["never_checked"] or (coverage["oldest_days"] or 0) > 7:
        log(f"[{site.domain}] sitemap coverage: {coverage['checked']} of {coverage['sitemap_urls']} URLs checked, "
            f"{coverage['never_checked']} never, oldest check {coverage['oldest_check']}")

    # ---------- post / DM / silence ----------
    details = ctx.master_link(site, "Crawler change history")
    if first_run:
        store.log_run("crawler", site.domain, f"baseline created: {len(urls) - len(unverifiable)} pages × crawlers"
                      + (f" ({len(unverifiable)} unverifiable from this runner)" if unverifiable else ""), day)
        result["post"] = None
        return result
    weekday = day.weekday()
    if regs:
        pages = len({r["url"] for r in regs})
        lines = [f"*AEO crawler check — {store.fmt_day(day)}* · {len(regs)} regressions on {pages} pages · {len(fixes)} fixed", "*Do next*"]
        grouped: dict[str, list[dict]] = {}
        for r in regs:
            grouped.setdefault(r["code"], []).append(r)
        for i, (code, rows_) in enumerate(sorted(grouped.items(), key=lambda kv: -len(kv[1]))[:3], 1):
            ex = rows_[0]
            target = ex["url"] if len(rows_) == 1 else f"{len({r['url'] for r in rows_})} pages, e.g. {', '.join(list(dict.fromkeys(r['url'] for r in rows_))[:2])}"
            ua = ex.get("ua") or "Googlebot"
            repro = f'curl -A "{CRAWLERS.get(ua, CRAWLERS["Googlebot"])}" {ex["url"]}' if ex["url"].startswith("http") else ""
            lines.append(f"{i}. {FIX_OWNER.get(code, 'Eng')}: {FIX_TEXT.get(code, 'fix')} on {target} — {ex['text']} — repro: {repro}")
        why = _group(regs)[3:7] + ([f"fixed: {f}" for f in _group(fixes)[:1]] if fixes else [])
        lines += ["*Why*"] + [f"• {w}" for w in why[:5]] + [f"Details → {details}"]
        result["post"] = publish(ctx, "crawler", site, lines)
        for code, rows_ in grouped.items():
            urls_ = list(dict.fromkeys(r["url"] for r in rows_))
            evidence = rows_[0]["text"]
            if code in ROBOTS_CODES:
                # a token a robots owner action covers (raised, open or accepted) gets no second row with other advice
                left = [t for r in rows_ for t in r.get("tokens", []) if t not in robots_tracked]
                if not left:
                    continue
                evidence = robots_regression(code, site.domain, left)["text"]
            store.add_action(site.domain, f"{FIX_TEXT.get(code, 'fix')} on {len(urls_)} page(s), e.g. {urls_[0]}", "crawler monitor",
                             FIX_OWNER.get(code, "Eng"), link=urls_[0], evidence=evidence, impact=300.0, when=day, key=f"crawler {code} {day}")
        blocking = [r for r in regs if r["code"] in ("robots_meta", "app_shell", *ROBOTS_CODES, "status") and
                    (r["code"] in ROBOTS_CODES or norm_url(r["url"]) in {norm_url(site.abs(p)) for p in site.critical_pages} | {norm_url(site.home)}
                     or r.get("ua") in AI_CRAWLERS)]
        crit = [r for r in blocking if r["code"] in ROBOTS_CODES or norm_url(r["url"]) in {norm_url(site.abs(p)) for p in site.critical_pages} | {norm_url(site.home)}]
        if crit or len({r["url"] for r in blocking if r["code"] in ("robots_meta", "app_shell")}) >= 3:
            r = (crit or blocking)[0]
            result["dm"] = owner_dm(ctx, "crawler", site, [
                f"{r['text']} on {len({x['url'] for x in blocking})} pages ({site.domain})",
                f"Post → reports/{day}/crawler.md",
                f"{FIX_OWNER.get(r['code'], 'Eng')}: {FIX_TEXT.get(r['code'], 'fix')} — {r['url']}",
                f'curl -A "{CRAWLERS.get(r.get("ua") or "GPTBot", CRAWLERS["GPTBot"])}" {r["url"]}'])
    elif weekday == 0:
        last = _days_since_last_regression(site.domain, day)
        lines = [f"*AEO crawler check — {store.fmt_day(day)}* · {len(urls) - len(unverifiable)} pages × {len(CRAWLERS)} crawlers checked · 0 regressions",
                 "Do next: nothing." if not unverifiable else
                 f"Do next: Owner: let the autopilot runner past bot protection ({len(unverifiable)} pages unverifiable, see the action queue).",
                 f"sitemap coverage {in_sitemap_share:.0f}% · {coverage['checked_7d']} of {coverage['sitemap_urls']} sitemap URLs "
                 f"checked in 7 days · llms.txt coverage {llms_share:.0f}% · {last}"]
        result["post"] = publish(ctx, "crawler", site, lines)
    else:
        store.log_run("crawler", site.domain, f"no regressions on {len(urls) - len(unverifiable)} pages"
                      + (f"; {len(unverifiable)} unverifiable from this runner" if unverifiable else ""), day)
        result["post"] = None
    return result


def vantage_check(site: Site, facts: dict, log=print) -> tuple[set[str], str]:
    """URLs whose crawler fetches say more about this runner than about the page, and why.

    A crawler check sends a crawler's User-Agent from somewhere that is not the crawler's network.
    Two kinds of refusal therefore prove nothing about what the real crawler gets:
    - a challenge interstitial ("Just a moment..."): Cloudflare and similar verify crawlers by IP
      and let real ones skip it, while a crawler name from any other network looks like a fake bot;
    - a hard refusal that a normal browser fetch from the same runner gets too: the runner's IP is
      what is blocked.
    A hard refusal that a browser does not get is reported as a regression. Unverifiable pages keep
    yesterday's baseline row."""
    suspect = sorted({k.split("|")[0] for k, v in facts.items() if blocked(v)})
    if not suspect:
        return set(), ""
    challenged = {k.split("|")[0] for k, v in facts.items() if v.get("challenge")}
    hard = [u for u in suspect if u not in challenged]
    out, why = set(challenged), []
    if challenged:
        why.append(f"{len(challenged)} pages answer crawler User-Agents from this runner with a bot challenge")
    if hard:
        probe = hard[:3]
        control = dict(zip(probe, (quick_facts(f) for f in pmap(lambda u: fetch(u, tries=2, timeout=20), probe, workers=3))))
        if not all(blocked(c) for c in control.values()):
            rest = hard[3:]
            control.update(zip(rest, (quick_facts(f) for f in pmap(lambda u: fetch(u, tries=2, timeout=20), rest, workers=site.concurrency))))
        else:
            control.update({u: {"status": 403} for u in hard[3:]})  # the runner is refused: no need to ask again
        refused = {u for u, c in control.items() if blocked(c)}
        if refused:
            why.append(f"{len(refused)} pages refuse a normal browser from this runner too")
        out |= refused
    if out:
        log(f"[{site.domain}] {len(out)} pages unverifiable today: {'; '.join(why)}")
    return out, "; ".join(why)


def _days_since_last_regression(domain: str, day) -> str:
    for line in store.get_section(domain, "Crawler change history").splitlines():
        m = re.match(r"- (\d{4}-\d{2}-\d{2}) · (\d+) regressions", line)
        if m and int(m.group(2)) > 0:
            from datetime import date
            return f"{(day - date.fromisoformat(m.group(1))).days} days since the last regression"
    return "no regression recorded yet"


def _audit_pages(ctx: Ctx, site: Site, fetched: dict, facts: dict, urls: list[str], sitemap: dict,
                 robots, sd, links_out: set | None = None) -> dict:
    """Score every page fetched as Googlebot today and merge into data/audit/<domain>.json. A 304 keeps the
    page's row as it is (the page did not change). `links_out` collects the site's own links seen on the pages
    (nav and footer included) for the site-level quality signals."""
    apath = store.data("audit", f"{site.domain}.json")
    known = store.read_json(apath, {}) or {}
    sitemap_norms = {norm_url(u) for u in sitemap}
    parsed = {}
    for u in urls:
        f = fetched.get((u, "Googlebot"))
        if f is None or f.status == 304:
            continue
        if f.status == 200 and f.is_html:
            p = parse(u, f.text, f.status, f.headers)
        else:
            from ..page import PageFacts
            p = PageFacts(url=u, error=f.error)
        p.status, p.final_url, p.bytes, p.elapsed_ms, p.redirects = f.status, f.final_url, f.bytes, f.elapsed_ms, f.redirects
        parsed[u] = p
    # internal link graph across the merged audit (today's pages refresh their own out-links)
    links = {k: v.get("links", []) for k, v in known.items()}
    for u, p in parsed.items():
        if links_out is not None:
            links_out.update(p.internal_links)
            links_out.update([p.author_url] if p.author_url else [])
        links[norm_url(u)] = sorted({norm_url(x) for x in p.internal_links if norm_url(x) in sitemap_norms and norm_url(x) != norm_url(u)})
    inlinks = Counter(t for outs in links.values() for t in outs)
    complete = len(links) >= 0.8 * max(len(sitemap_norms), 1)
    for u, p in parsed.items():
        k = norm_url(u)
        gpt = facts.get(f"{u}|GPTBot", {})
        g = facts.get(f"{u}|Googlebot", {})
        pctx = PageContext(site=site, in_sitemap=k in sitemap_norms or not sitemap_norms,
                           inlinks=inlinks.get(k, 0) if complete else None,
                           ai_blocked=robots.blocked_retrieval(urlsplit(u).path or "/"),
                           question=sd.top_query(u), today=ctx.day,
                           ai_shell=bool(gpt.get("shell") and not g.get("shell")), demand=sd.page_value(u))
        a = audit(p, pctx)
        known[k] = {
            "url": u, "checked": str(ctx.day), "kind": a.kind, "score": a.score, "parts": a.parts, "question": a.question,
            "issues": [asdict(i) for i in a.issues], "demand": round(sd.page_value(u), 1),
            "clicks": sd.pages.get(k, {}).get("clicks", 0) + sd.bing_pages.get(k, {}).get("clicks", 0),
            "impressions": sd.pages.get(k, {}).get("impressions", 0) + sd.bing_pages.get(k, {}).get("impressions", 0),
            "position": sd.pages.get(k, {}).get("position", 0),
            "title": p.title, "h1": p.h1, "meta_description": p.meta_description, "words": p.word_count, "faq": len(p.faq),
            "types": p.jsonld_types, "published": p.published, "modified": p.modified, "author": p.author,
            "stats": p.stats, "tables": p.tables, "lists": p.lists, "authority_links": p.authority_links,
            "affiliate_links": p.affiliate_links, "affiliate_hosts": sorted(p.affiliate_hosts)[:20], "affiliate_unsponsored": p.affiliate_unsponsored, "ads": p.ads,
            "disclosure": p.disclosure, "email_capture": p.email_capture, "intro": p.intro[:600],
            "faq_pairs": [{"q": x.question, "a": x.answer} for x in p.faq[:8]],
            "status": p.status, "final_url": p.final_url or u, "redirects": p.redirects, "canonical": p.canonical,
            "inlinks": inlinks.get(k, 0), "links": links.get(k, []),
            "gptbot_status": gpt.get("status"), "gptbot_text": gpt.get("text"),
            # experience and trust signals (score version 2): the quality file's exposed list reads these
            "v": SCORE_VERSION, "intent": p.intent, "first_hand": p.first_hand, "images_own": p.images_own,
            "images_camera": p.images_camera, "images_stock": p.images_stock, "methodology": p.methodology,
            "author_url": p.author_url, "citations": len(p.citation_domains),
        }
    if sitemap_norms:
        known = {k: v for k, v in known.items() if k in sitemap_norms or k == norm_url(site.home)}
    store.write_rows(apath, known)
    return {norm_url(u): known.get(norm_url(u)) for u in parsed}
