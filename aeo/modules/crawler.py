"""Skill: AEO Crawler Visibility Monitor (daily, first in the sequence) + the page audit.

Fetches the page set as Googlebot (the full crawler set on critical and most-cited pages; without tracked answers,
the AI-referral landing pages and top search pages stand in), and as GPTBot on a rotating sample that widens to every
page when a sampled pair differs. Compares with the saved baseline and posts only regressions, with a Monday all-clear.
Each regression code has one tracker row per site, re-tested every run and closed with evidence once it is gone.
The same fetches feed the AEO page audit (aeo/score.py), so each page is downloaded once a day; the audit's
off-sitemap internal links are checked (a rotating 50 a run) into data/crawl/<domain>-redirects.json.
When max_pages cannot hold the sitemap, the rest rotates least recently checked first (never checked before all), so
every sitemap URL is checked within 7 runs however far apart the runs are; the result reports the coverage. robots.txt
rules that keep search or AI crawlers off sitemap URLs become owner actions (read-only: never edited from here). They
close (C6 sweep) only after a run that read robots.txt and the whole sitemap; an AI-training opt-out the owner closed is
not raised again until robots.txt blocks another training token, or blocks one again after lifting it.
Pages the runner cannot see as Googlebot (a bot challenge, or the runner itself refused) are classified from Google's
own fetch instead (pages where only AI crawlers are challenged stay unverifiable): a URL Inspection row with page fetch SUCCESSFUL and indexing allowed makes the page "verified by Google's fetch
on <last_crawl>" (baseline `google_fetch`, `vantage`). That is never a live check: those pages raise and close no
regression. When it covers FALLBACK_COVERS of them, no owner bypass step is asked (the vantage action closes).
"""
from __future__ import annotations

import hashlib
import html as htmllib
import math
import re
import threading
import time
from collections import Counter
from dataclasses import asdict
from urllib.parse import urljoin, urlsplit

from datetime import date, timedelta

from .. import quality, store
from ..config import Site, exact_key, norm_url
from ..discover import read_llms, read_robots, read_sitemaps
from ..http import AI_CRAWLERS, BYPASS_HEADER, CRAWLERS, RETRIEVAL_TOKENS, Fetched, fetch, fetch_as, is_challenge, pmap
from ..page import is_shell, parse
from ..score import SCORE_VERSION, PageContext, audit
from ..searchdata import load as load_search
from . import Ctx, owner_dm, publish
from .answers import load_answers

RECENT_DAYS = 14        # a URL first seen in the sitemap this recently is crawled every day
PROBES = 3              # fetches per crawler before deciding the host challenges that crawler from this runner
# Google's own fetch (URL Inspection) stands in for pages the runner cannot see; the site counts as covered (no owner
# bypass step, site.py _unlock) when it classifies at least this share of them
FALLBACK_COVERS = 0.9
GOOGLE_FETCH_MAX_DAYS = 120   # an older last crawl says too little about the page today: that page stays unverifiable
# Owner-recorded fetches from an outside address (not a GitHub runner), per site: what AI crawler user agents got. Used
# only to word the AI-crawler line of a runner-walled site as information; never a live check, never an action.
OUTSIDE_CHECKS = "outside-checks.json"      # data/crawl/outside-checks.json
OUTSIDE_MAX_DAYS = 90
# robots.txt tokens checked against every sitemap URL. The first five fetch pages to rank or answer: a Disallow takes
# the pages out of that engine. The other four govern AI model training (Google-Extended also Gemini grounding), not
# search inclusion or ranking: keeping them out is the owner's policy choice.
SEARCH_BOTS = ("Googlebot", "Bingbot", "OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot", "PerplexityBot")
POLICY_BOTS = ("GPTBot", "ClaudeBot", "Google-Extended", "Applebot-Extended")
ROBOTS_SOURCE = "crawler monitor:robots"   # its own source: the robots actions are recomputed on every complete run (C6)
GPT_SAMPLE = 30         # URLs outside the full crawler set also fetched as GPTBot per run, least recently compared first
LINK_CHECKS = 50        # off-sitemap internal hrefs checked per site per run (data/crawl/<domain>-redirects.json)
LINK_INTERVAL = 1.0     # seconds between those requests to one host
LINK_RECHECK_DAYS = 3   # v26 (C37.D): an href asked this many days ago or more is asked again (aeo.corpus REDIRECT_DAYS)
LLMS_OK_DAYS = 7        # v26 (C37.D): an llms.txt link that answered 200 to a HEAD is not asked again for this long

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


def _noindex_from(headers, html: str) -> str:
    from ..pagestate import noindex_from
    return noindex_from(dict(headers or {}), html)[0]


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
        # v26 (C37.E): the trust probe's own robots reading (robots `none` included, Googlebot and every crawler only),
        # so a clean row may stand in for a trust probe
        "noindex_by": _noindex_from(f.headers, html),
    }
    if is_challenge(f.status, f.headers, f.text):
        facts["challenge"] = True
    return facts


STALE_ROW_KEYS = ("etag", "last_modified")   # conditional-GET validators rows held until 2026-12 (never a 304 in 2,686 GETs)


def steady(old: dict | None, new: dict) -> dict:
    """`new` with yesterday's coarse byte and text counts kept while they move less than 10%: a count near a rounding
    edge would otherwise flip every day and rewrite the row in git. The regression rules compare at 0.4x and 0.5x."""
    if not old or old.get("status") != 200 or new.get("status") != 200:
        return new
    out = dict(new)
    for f in ("bytes", "text"):
        o, n = old.get(f), new.get(f)
        if isinstance(o, (int, float)) and isinstance(n, (int, float)) and o and abs(n - o) <= 0.1 * o:
            out[f] = o
    return out


FRESH_DAYS = 7          # v22 (C32.D): a URL checked this recently, clean, whose sitemap lastmod has not moved is skipped


SAVE_OPS = ("save", "seo_meta", "status", "robots", "redirect_add")   # journal ops that change what a page serves


def recent_saves(domain: str, day) -> dict[str, str] | None:
    """v22 review (C32.D): norm url -> the last day a post save touched it within FRESH_DAYS: the engine's own writes
    (the write journal, every "sent" line: it may have landed; the fixer, refresh and merge records) and, inside a real
    run, the siblings' published edit claims (coord). Small engine edits keep the modified date (keep_modified), so the
    sitemap lastmod does not show them. None when the journal cannot be read: no evidence that nothing was saved."""
    from .. import coord, journal
    try:
        if not journal._dir().exists():
            return None
        lines = journal.entries(domain, journal.KEEP_DAYS)
    except Exception:  # noqa: BLE001 - unreadable: unknown
        return None
    since = str(day - timedelta(days=FRESH_DAYS))
    out: dict[str, str] = {}

    def note(url, d) -> None:
        k, d = norm_url(str(url or "")), str(d or "")[:10]
        if k and d >= since and d > out.get(k, ""):
            out[k] = d
    for r in lines:
        if r.get("phase") == "sent" and r.get("op") in SAVE_OPS:
            note(r.get("url"), r.get("at"))
    try:
        for r in coord._derived(domain):
            if r.get("kind") == "edit":
                note(r.get("url"), r.get("day"))
        run = coord.active()
        for k, seen in (run.sibling_edits(domain) if run is not None else {}).items():
            for d, _repo in seen:
                note(k, d)
    except Exception:  # noqa: BLE001 - the journal alone still counts; a sibling that publishes nothing never blocks
        pass
    return out


def fresh_urls(sitemap: dict, verified: dict[str, str], lastmods: dict[str, str], rows: dict, day,
               saved: dict[str, str] | None = None) -> set[str]:
    """v22 (C32.D): norm URLs the crawl may skip today: verified clean within FRESH_DAYS (`verified`: the last day this
    runner's own Googlebot fetch of the URL was a clean 200, crawler.run's `verified_clean`; a walled, unverifiable or
    failed fetch removes it, so such a page is never fresh: C25.7), the sitemap's lastmod known and equal to the one
    seen at that verification, the stored Googlebot row a clean 200, and no save since (v22 review: `saved`,
    recent_saves; small engine edits keep the modified date, so lastmod does not move for them). A URL without a
    lastmod is never fresh, and with no readable save record nothing is: no evidence it is unchanged."""
    if saved is None:
        host = next((urlsplit(u).hostname or "" for u in sitemap), "")
        saved = recent_saves(host[4:] if host.startswith("www.") else host, day) if host else None
        if saved is None:
            return set()
    since = str(day - timedelta(days=FRESH_DAYS - 1))
    out = set()
    for u, e in sitemap.items():
        k = norm_url(u)
        now = str(getattr(e, "lastmod", "") or "")
        row = rows.get(f"{u}|Googlebot") or {}
        checked = verified.get(k, "")
        if (now and lastmods.get(k) == now and checked >= since and saved.get(k, "") < checked
                and row.get("status") == 200 and not row.get("challenge") and not row.get("shell")):
            out.add(k)
    return out


def _hash(s: str) -> int:
    return int(hashlib.sha1(s.encode()).hexdigest()[:8], 16)


def build_page_set(site: Site, sitemap: dict, demand: dict[str, float], cited: Counter, day,
                   first_seen: dict[str, str] | None = None,
                   last_checked: dict[str, str] | None = None,
                   fresh: set[str] | None = None) -> tuple[list[str], set[str]]:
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
    top_cited = set(list(dict.fromkeys(by_norm[k] for k, _ in cited.most_common() if k in by_norm))[:20])
    full_set = critical | top_cited
    if fresh:
        # v22 (C32.D): the always-checked pages stay daily; any other URL fresh (fresh_urls) waits for its weekly turn
        keep = critical | top_cited | top_demand | comparisons | recent
        urls = [u for u in urls if u in keep or norm_url(u) not in fresh]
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
    """{norm url: last day the crawler checked it}. Until the baseline holds a URL's day, its page audit day stands in."""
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


def fetch_jobs(jobs: list[tuple[str, str]], workers: int) -> tuple[dict, set[str]]:
    """Fetch (url, crawler) jobs. PROBES URLs per crawler go first: a crawler whose probes all get a bot challenge
    is not asked again on this host this run (its other fetches come back as skipped challenges, so the vantage
    check marks them unverifiable without ~300 wasted GETs a day). Returns ({job: Fetched}, walled crawlers)."""
    def get(job):
        return fetch_as(job[0], job[1], timeout=20)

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
    """The baseline facts for one fetch: a skipped fetch is a challenge; counts that barely moved keep yesterday's."""
    if job[1] in walled and not f.status:
        return {"status": 0, "error": f.error, "challenge": True}
    return steady(rows.get(f"{job[0]}|{job[1]}"), quick_facts(f))


def llms_known(links, facts: dict, fresh=frozenset(), sitemap=(), rows: dict | None = None) -> dict[str, int]:
    """v24: {llms.txt link: status} the rotating llms.txt check need not ask again with a HEAD: the status of this run's
    own Googlebot GET of the same exact address (a challenge or block is no answer), else, for a sitemap address with
    no query string that is fresh under C32.D (a clean 200 within FRESH_DAYS, lastmod unchanged, no save since), a 200
    when its own stored Googlebot row (`rows`, exact address) is a clean 200. `fresh` is keyed by norm_url, which drops
    the query: a ?lang= copy is another page and is never answered from its base page (v24 review). On 2026-12-16 245
    of the 769 llms HEADs asked an address the same run had just fetched (plantastichaven 110 of 120)."""
    today = {exact_key(k[:-len("|Googlebot")]): v.get("status") for k, v in facts.items()
             if k.endswith("|Googlebot") and v.get("status") and not blocked(v)}
    clean = {exact_key(k[:-len("|Googlebot")]) for k, v in (rows or {}).items()
             if k.endswith("|Googlebot") and v.get("status") == 200 and not blocked(v)}
    fresh_exact = {exact_key(u) for u in sitemap if norm_url(u) in fresh and not urlsplit(u).query
                   and exact_key(u) in clean}
    return {u: today[exact_key(u)] if exact_key(u) in today else 200
            for u in links if exact_key(u) in today or exact_key(u) in fresh_exact}


def llms_ok_kept(remembered: dict, links, facts: dict, day) -> dict[str, str]:
    """v26 (C37.D): {llms.txt link: day} of the HEADs that answered 200 within LLMS_OK_DAYS, for links still in
    llms.txt; a link this run's own Googlebot GET saw answer anything but 200 loses its remembered 200 (v26 review)."""
    cut = str(day - timedelta(days=LLMS_OK_DAYS))
    have = set(links)
    ok = {u: str(d) for u, d in (remembered or {}).items() if u in have and str(d) > cut}
    own = llms_known(list(ok), facts)      # this run's own Googlebot GETs only
    return {u: d for u, d in ok.items() if own.get(u) in (None, 200)}


def gpt_sample(urls: list[str], full_set: set[str], checked: dict[str, str], n: int = GPT_SAMPLE) -> list[str]:
    """The URLs fetched as GPTBot this run: the full crawler set, then `n` others whose GPTBot fetch is oldest
    (never first; the hash order breaks ties). 2,116 Googlebot/GPTBot pairs on 2026-12-03 showed no difference, so a
    sample watches for one, and pair_differs() widens the run to every URL when it finds one."""
    rest = sorted((u for u in urls if u not in full_set), key=lambda u: (checked.get(norm_url(u), ""), _hash(u)))
    return [u for u in urls if u in full_set] + rest[:n]


def pair_differs(google: dict | None, gpt: dict | None) -> bool:
    """GPTBot got something else than Googlebot: status, a challenge, under half the bytes, or an app shell."""
    if not google or not gpt:
        return False
    if google.get("status") != gpt.get("status") or bool(google.get("challenge")) != bool(gpt.get("challenge")):
        return True
    if google.get("status") == 200 and google.get("bytes") and (gpt.get("bytes") or 0) < 0.5 * google["bytes"]:
        return True
    return bool(gpt.get("shell")) != bool(google.get("shell"))


def _cited_counts(domain: str, day) -> Counter:
    """Citations per page in the last 30 days of fresh answers (a reused copy is not a citation)."""
    c = Counter()
    for a in load_answers(domain, day - timedelta(days=29), day, fresh_only=True):
        for cit in a.get("citations", []):
            c[norm_url(cit["url"])] += 1
    return c


def seed_cited(site: Site, sd, day) -> Counter:
    """Stand-in for citations when the answer tracker has none: the landing pages of GA4 AI-assistant sessions in the
    last 30 days (ai_referrals.csv, by sessions), then the top 20 pages by search demand. Only an ordering for the
    full crawler set: never reported as citations."""
    c = Counter()
    since, until = str(day - timedelta(days=29)), str(day)
    for r in sd.ai_referrals:
        land = str(r.get("landing") or "").strip()
        if not land or land.startswith("(") or not since <= str(r.get("date") or "") <= until:
            continue
        try:
            sessions = max(1, int(float(r.get("sessions") or 0)))
        except ValueError:
            sessions = 1
        c[norm_url(site.abs(land))] += 1000 * sessions
    ranked = sorted(((k, sd.page_value(v.get("url") or k)) for k, v in sd.pages.items()), key=lambda kv: -kv[1])
    for i, (k, value) in enumerate([kv for kv in ranked if kv[1] > 0][:20]):
        c[k] += 20 - i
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


# ---------------- regression actions: one row per code and site, re-tested until the regression is gone ----------------

CRAWLER_SOURCE = "crawler monitor"
CLICK_CODES = ("status", "robots_meta", "app_shell")     # valued by the Google clicks of the pages they hit
LLMS_CODES = ("llms_drop", "llms_404")                   # llms.txt is no Google signal: at most 10
CODE_IMPACT = {"robots_txt": 300.0, "robots_training": 20.0}
DEFAULT_IMPACT = 50.0
PAGE_CODES = ("status", "redirect_chain", "robots_meta", "bytes_drop", "app_shell", "ua_mismatch", "canonical",
              "jsonld_removed", "org_removed", "title_missing", "h1_missing")
_DAY_KEY = re.compile(r"crawler (\w+) (\d{4}-\d{2}-\d{2})")
_BAD_URL_CHARS = re.compile(r"[\s\\\"'<>`\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f\u00ab\u00bb]")


def regression_key(code: str, domain: str) -> str:
    return f"crawler {code} {domain}"


def well_formed(url: str) -> bool:
    """An address a crawler could request: http(s), a host, and none of the characters that only a text artefact
    leaves in a URL (whitespace, a literal backslash-n, straight or typographic quotes, angle brackets)."""
    if not isinstance(url, str) or _BAD_URL_CHARS.search(url):
        return False
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc)


def code_impact(code: str, urls: list[str], sd) -> tuple[float, str]:
    """(impact, basis) of one regression code. status, robots_meta and app_shell: the Google clicks (28 days) of the
    affected pages, the clicks at risk; llms.txt codes at most 10; robots.txt codes as the robots owner actions."""
    if code in CLICK_CODES:
        if not getattr(sd, "has_gsc", False):
            return DEFAULT_IMPACT, "clicks at risk unknown (no Search Console page data)"
        clicks = sum(float((sd.pages.get(norm_url(u)) or {}).get("clicks") or 0) for u in dict.fromkeys(urls))
        return round(clicks, 2), f"{clicks:,.0f} Google clicks (28 days) on the affected pages"
    if code in LLMS_CODES:
        return float(min(10, max(1, len(urls)))), "llms.txt (no Google signal)"
    return CODE_IMPACT.get(code, DEFAULT_IMPACT), ""


def raise_regression(site: Site, day, code: str, items: list[dict], evidence: str, sd, tokens: list[str] | None = None) -> dict:
    """Open (or refresh) the one tracker row of `code` on this site. A recurrence updates the open row's text,
    evidence, impact, examples and last_seen; it never opens a twin."""
    urls = list(dict.fromkeys(r["url"] for r in items))
    impact, basis = code_impact(code, urls, sd)
    examples = []
    for r in items:
        if r["url"] in {e["url"] for e in examples}:
            continue
        ex = {"url": r["url"], "ua": r.get("ua", "")}
        if r.get("ref") is not None:
            ex["ref"] = r["ref"]
        if tokens:
            ex["tokens"] = list(tokens)
        examples.append(ex)
        if len(examples) == 3:
            break
    text = f"{FIX_TEXT.get(code, 'fix')} on {len(urls)} page(s), e.g. {urls[0]}"
    ev = f"{day}: {evidence}" + (f" · {basis}" if basis else "")
    row, created = store.add_action(site.domain, text, CRAWLER_SOURCE, FIX_OWNER.get(code, "Eng"), link=urls[0], evidence=ev,
                                    impact=impact, when=day, key=regression_key(code, site.domain))
    fields = {"examples": examples}
    if not created:
        fields.update(action=text, link=urls[0], evidence=ev, impact=round(impact, 2))
    return store.update_action(row["id"], **fields) or row


def migrate_day_keys(domain: str, day, sd=None) -> int:
    """One-time: crawler regression rows were keyed by day ("crawler llms_drop 2026-11-30"), so each recurrence opened
    a new row and none could close. Per code, the newest open row is kept under the stable key and the others close
    as superseded. Idempotent (nothing left to do once no day key is open). Returns how many rows closed."""
    with store.LOCK:
        rows = store.actions()
        groups: dict[str, list[dict]] = {}
        for r in rows:
            m = _DAY_KEY.fullmatch(str(r.get("key") or ""))
            if m and r.get("site") == domain and r.get("source") == CRAWLER_SOURCE and r.get("status") != "done":
                groups.setdefault(m.group(1), []).append(r)
        if not groups:
            return 0
        closed = 0
        for code, rs in groups.items():
            rs.sort(key=lambda r: (str(r.get("added") or ""), r.get("id") or 0))
            stable = next((r for r in rows if r.get("key") == regression_key(code, domain) and r.get("site") == domain
                           and r.get("status") != "done"), None)
            keep = stable or rs[-1]
            for r in rs:
                if r is keep:
                    continue
                r["status"], r["done"] = "done", str(day)
                r["evidence"] = (str(r.get("evidence") or "") + f" · done: superseded by #{keep['id']} (one row per code and site)").strip(" ·")
                closed += 1
            keep["key"] = regression_key(code, domain)
            if code in LLMS_CODES or code in CODE_IMPACT:
                keep["impact"] = code_impact(code, [keep.get("link") or ""], sd)[0]
            elif code in CLICK_CODES and sd is not None and keep.get("link"):
                keep["impact"] = code_impact(code, [keep["link"]], sd)[0]
        store.save_actions(rows)
    return closed


def regression_gone(code: str, ex: dict, now: dict | None, google: dict | None = None) -> bool | None:
    """Whether a page regression is gone on a fresh 200 fetch of its example. None: not evaluated (no 200, a
    challenge, or nothing to compare with), so the row stays open."""
    if not now or now.get("status") != 200 or now.get("challenge"):
        return None
    if code == "status":
        return True
    if code == "redirect_chain":
        return (now.get("redirects") or 0) <= 1
    if code == "robots_meta":
        return not now.get("robots")
    if code == "bytes_drop":
        return (now.get("bytes") or 0) >= 0.4 * ex["ref"] if ex.get("ref") else None
    if code == "app_shell":
        return not now.get("shell")
    if code == "ua_mismatch":
        if not google or google.get("status") != 200 or not google.get("bytes"):
            return None
        return (now.get("bytes") or 0) >= 0.5 * google["bytes"]
    if code == "canonical":
        if not now.get("canonical"):
            return None
        target = ex.get("ref") or now.get("final_url") or ex["url"]
        return norm_url(urljoin(ex["url"], now["canonical"])) == norm_url(target)
    if code == "jsonld_removed":
        return (now.get("jsonld") or 0) > 0
    if code == "org_removed":
        return bool(now.get("org"))
    if code == "title_missing":
        return bool(now.get("title"))
    if code == "h1_missing":
        return bool(now.get("h1"))
    return None


def engine_dropped(domain: str) -> dict[str, str]:
    """norm_url -> what the engine did to a page that takes it out of the sitemap on purpose: noindexed by prune
    (data/prune) or merged into another post by consolidate (data/consolidate)."""
    out: dict[str, str] = {}
    for r in store.read_json(store.data("prune", f"{domain}.json"), []) or []:
        if isinstance(r, dict) and r.get("url") and r.get("result") in ("noindexed", "already", "saving"):
            out[norm_url(r["url"])] = "noindexed by the engine (prune)"
    for r in store.read_json(store.data("consolidate", f"{domain}.json"), []) or []:
        if isinstance(r, dict) and r.get("url") and r.get("result") in ("merged", "saving"):
            out[norm_url(r["url"])] = "merged into another post by the engine (consolidate)"
    return out


def drop_desired(url: str, done: dict[str, str] | None = None, row: dict | None = None) -> str:
    """Why a URL out of the sitemap is there on purpose (v14, C24.F), or "": a trust or utility page (Google does not
    index them; index:utility_in_sitemap asks for exactly this drop), or a page the engine itself noindexed or merged
    (`done`, engine_dropped: prune and consolidate records; a merge is the engine's own 301). A page answering
    404/410, a redirect nobody on record made, or noindex is no proof of intent: an SEO plugin drops a post from the
    sitemap the moment it is trashed or noindexed by mistake, which is what the row exists to catch (`row` is
    accepted for old callers and never makes a drop desired; drop_state names it)."""
    from .prune import TRUST, UTILITY_TYPES
    path = urlsplit(url).path or "/"
    if TRUST.search(path) or UTILITY_TYPES.search(path):
        return "a trust or utility page: out of the sitemap on purpose"
    if done and norm_url(url) in done:
        return done[norm_url(url)]
    return ""


def drop_state(row: dict | None, url: str = "") -> str:
    """What a crawl of a dropped page showed, when it explains the drop without proving intent: "unpublished (HTTP
    404)", "redirects", "noindexed", or ""."""
    if not row or not row.get("status"):
        return ""
    st = row.get("status")
    if st in (404, 410):
        return f"unpublished (HTTP {st})"
    if st in (301, 302, 303, 307, 308) or (url and row.get("final_url") and norm_url(row["final_url"]) != norm_url(url)):
        return "redirects"
    if st == 200 and "noindex" in str(row.get("robots") or "").lower():
        return "noindexed"
    return ""


DROP_CAUSES_MAX = 100     # research findings kept on a sitemap_drop row (drop_causes), most demand first as researched


def close_desired_drops(site: Site, day) -> int:
    """Without fetching (C24.F, run by every standup): close an open sitemap_drop row once every stored example is
    back in the last crawl's sitemap or out of it on purpose (drop_desired). A row whose examples a stored crawl saw
    unpublished, redirected or noindexed stays open, reworded "unpublished or noindexed: confirm". Returns how many
    closed."""
    state = store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}
    rows = store.read_json(store.data("crawl", f"{site.domain}-rows.json"), {}) or {}
    in_map = {norm_url("https://" + u) for u in state.get("sitemap_urls") or []} if state.get("sitemap_complete", True) else set()
    done = engine_dropped(site.domain)
    # what execute's research.sitemap_drops saw on each page (v17): a cause, never proof of intent. v19 (C28.K): dated
    # per URL, only while the research result is fresh (execution.RESULT_TTL_DAYS), and a stored crawl row of the page
    # wins over it (the newer evidence); a cause "researched <day>" says how old it is
    from ..execution import RESULT_TTL_DAYS
    crawl_day = str(state.get("updated") or "")[:10]
    res = store.read_json(store.data("research", site.domain, "sitemap-drops.json"), {}) or {}
    fresh_since = str((day if hasattr(day, "isoformat") else date.fromisoformat(str(day))) - timedelta(days=RESULT_TTL_DAYS))
    # a URL past the run's fetch cap ("not checked yet", no day) is no finding (v19 review)
    found = [x for x in res.get("urls") or [] if isinstance(x, dict) and x.get("url") and x.get("day")
             and not str(x.get("cause") or "").startswith("not checked yet") and str(x["day"]) >= fresh_since]
    researched = {norm_url(x["url"]): (str(x.get("cause") or ""), str(x["day"]))
                  for x in found if x.get("http") is not None and not str(x.get("cause", "")).startswith("200 and")}
    n = 0
    for r in store.open_actions(site.domain):
        if r.get("source") != CRAWLER_SOURCE or str(r.get("key") or "") != f"crawler sitemap_drop {site.domain}":
            continue
        examples = r.get("examples") or ([{"url": r["link"]}] if r.get("link") else [])
        notes, gone, open_ = [], [], False
        for ex in examples:
            u = str(ex.get("url") or "")
            if norm_url(u) in in_map:
                notes.append(f"{u}: back in the sitemap")
                continue
            why = drop_desired(u, done)
            if why:
                notes.append(f"{u}: {why}")
                continue
            open_ = True
            row = (rows.get(f"{u}|Googlebot") or rows.get(f"{u.rstrip('/')}/|Googlebot")) if isinstance(rows, dict) else None
            row = row if isinstance(row, dict) and row.get("status") else None
            cause, when = researched.get(norm_url(u), ("", ""))
            # the newer evidence wins: the stored crawl (its day) over research of an earlier day, else the research
            if row is not None and (not cause or crawl_day >= when):
                st = drop_state(row, u)
            else:
                st = f"{cause}, researched {when}" if cause else ""
            if st:
                gone.append(f"{u} ({st})")
        if not open_:
            if notes:
                n += store.close_action(r["id"], day, f"re-tested {day} from the stored crawl: " + "; ".join(notes)[:600])
            continue
        # v19 (C28.K): every fresh research finding goes on the row it explains, one cause per URL (the row's own
        # examples are 2-3 of the site's drops; gearuptofit's research covered 63), never a page back in the sitemap
        # or out of it on purpose
        causes = [{"url": str(x["url"]), "cause": str(x.get("cause") or ""), "day": str(x["day"])}
                  for x in found if norm_url(str(x["url"])) not in in_map and not drop_desired(str(x["url"]), done)][:DROP_CAUSES_MAX]
        if gone or causes or r.get("drop_causes"):
            with store.LOCK:
                allr = store.actions()
                row_ = next((x for x in allr if x.get("id") == r["id"]), None)
                changed = False
                if row_ is not None and gone:
                    text = (f"unpublished or noindexed: confirm the {len(gone)} page(s) that left the sitemap are meant to be "
                            f"gone, e.g. {gone[0]}")
                    tally = Counter(re.sub(r" to /.*", "", c["cause"]) for c in causes)
                    seen = (f"; research of {len(causes)} dropped page(s): " + ", ".join(f"{k} {v}" for k, v in tally.most_common(4))
                            if causes else "")
                    changed = store.refresh_row(row_, str(day), action=text,
                                                evidence=(f"{day}: " + "; ".join(gone))[:500] + seen[:300])
                if row_ is not None and causes and row_.get("drop_causes") != causes:
                    row_["drop_causes"] = causes
                    changed = True
                elif row_ is not None and not causes and row_.get("drop_causes"):
                    # the research went stale (C28.K: used only while fresh): its causes and words leave the row
                    row_.pop("drop_causes", None)
                    if ", researched " in str(row_.get("action") or ""):
                        store.refresh_row(row_, str(day), action=re.sub(r" \([^()]*, researched \d{4}-\d{2}-\d{2}\)", "",
                                                                         str(row_["action"])))
                    changed = True
                if changed:
                    store.save_actions(allr)
    return n


def retest_open(site: Site, day, facts: dict, state: dict, log=print) -> int:
    """Re-test the stored examples of this site's open crawler regression rows and close a row (with evidence) once
    every example is evaluated and the regression is gone. Pages are judged only on a 200 response that parsed;
    llms.txt and sitemap codes only on a llms.txt or sitemap read that succeeded today. A row raised or seen today is
    current and stays. `state`: sitemap_norms, sitemap_complete, llms_ok, llms_urls, llms_links, robots_known,
    blocked_ai. Returns how many rows closed."""
    cache: dict[tuple[str, str], dict | None] = {}
    done = engine_dropped(site.domain)

    def page(url: str, ua: str) -> dict | None:
        if (url, ua) not in cache:
            f = facts.get(f"{url}|{ua}")
            if not f or not f.get("status"):
                got = fetch_as(url, ua, timeout=20, tries=2)
                f = quick_facts(got) if got.status != 200 or got.is_html else None
            cache[(url, ua)] = f
        return cache[(url, ua)]

    def judge(code: str, ex: dict) -> tuple[bool | None, str]:
        url = str(ex.get("url") or "")
        if code == "llms_drop" and site.owns(url) and urlsplit(url).path.endswith("llms.txt"):
            return (True, "llms.txt answers 200 again") if state["llms_ok"] else (None, "")
        if code in LLMS_CODES:
            if not state["llms_ok"]:
                return None, ""
            if not well_formed(url) or not site.owns(url):
                return True, (f"{url[:80]} is not an address on {site.domain}"
                              + ("" if well_formed(url) else " (a text artefact of llms.txt)"))
            if code == "llms_drop":
                if norm_url(url) in state["llms_urls"]:
                    return True, "back in llms.txt"
                if state["sitemap_complete"] and norm_url(url) not in state["sitemap_norms"]:
                    return True, "no longer in the sitemap"
                return False, ""
            if url not in state["llms_links"]:
                return True, "no longer linked from llms.txt"
            h = fetch(url, head=True, tries=2, timeout=15)
            return (True, "answers 200") if h.status == 200 else ((False, "") if h.status in (404, 410) else (None, ""))
        if code == "sitemap_drop":
            if not state["sitemap_complete"]:
                return None, ""
            if norm_url(url) in state["sitemap_norms"]:
                return True, "back in the sitemap"
            why = drop_desired(url, done)
            if why:
                return True, f"{url}: {why}"
            return False, ""      # unpublished, redirected or noindexed is no proof of intent: the owner confirms
        if code in ROBOTS_CODES:
            tokens = ex.get("tokens") or []
            if not state["robots_known"] or not tokens:
                return None, ""
            return (False, "") if set(tokens) & set(state["blocked_ai"] or []) else (True, f"robots.txt allows {', '.join(tokens)}")
        if code in PAGE_CODES and site.owns(url) and well_formed(url):
            ua = ex.get("ua") or ("GPTBot" if code in ("app_shell", "ua_mismatch") else "Googlebot")
            now = page(url, ua)
            google = page(url, "Googlebot") if code == "ua_mismatch" else None
            gone = regression_gone(code, ex, now, google)
            return gone, (f"{url} as {ua}: HTTP 200, regression gone" if gone else "")
        return None, ""

    closed = 0
    for r in store.open_actions(site.domain):
        parts = str(r.get("key") or "").split(" ")
        if r.get("source") != CRAWLER_SOURCE or len(parts) != 3 or parts[0] != "crawler" or parts[2] != site.domain or parts[1] == "vantage":
            continue
        if str(day) in (str(r.get("added") or ""), str(r.get("last_seen") or "")):
            continue
        code = parts[1]
        examples = r.get("examples") or ([{"url": r["link"], "ua": ""}] if r.get("link") else [])
        verdicts = [judge(code, ex) for ex in examples]
        if verdicts and all(v is True for v, _ in verdicts):
            notes = "; ".join(dict.fromkeys(n for _, n in verdicts if n))
            if store.close_action(r["id"], day, evidence=f"re-tested on {day}: {notes}"):
                closed += 1
                log(f"[{site.domain}] crawler: closed #{r['id']} ({code}): {notes}")
    return closed


# ---------------- internal links outside the sitemap ----------------

_HREF = re.compile(r"<a\b[^>]*?\bhref\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", re.I)
_LINK_SKIP = re.compile(r"^/(wp-content|wp-admin|wp-includes|wp-json|cdn-cgi)/|^/(wp-login|xmlrpc)\.php|/feed/?$|"
                        r"\.(jpe?g|png|gif|webp|avif|svg|ico|pdf|zip|mp3|mp4|webm|xml|txt|css|js)$", re.I)
REDIRECT_CODES = (301, 302, 303, 307, 308)
DEAD_CODES = (404, 410)


def raw_hrefs(page_url: str, html: str) -> dict[str, str]:
    """{resolved address without fragment: the href as written} for the links in a page's body."""
    out: dict[str, str] = {}
    for m in _HREF.finditer(html.split("<body", 1)[-1]):
        raw = htmllib.unescape(m.group(1) if m.group(1) is not None else m.group(2)).strip()
        if raw and not raw.startswith("#"):
            out.setdefault(urljoin(page_url, raw).split("#")[0], raw)
    return out


def offsite_hrefs(site: Site, page_url: str, internal: list[str], sitemap_exact: set[str], raw: dict[str, str]) -> list[str]:
    """The page's internal hrefs (as written) whose exact address is not a sitemap URL: http, www or slash variants,
    old slugs and dead pages. Query strings, files, feeds and WordPress system paths are left out."""
    out = set()
    for x in internal:
        if not site.owns(x) or not well_formed(x):
            continue
        k = exact_key(x)
        parts = urlsplit(x)
        if k in sitemap_exact or k == exact_key(page_url) or parts.query or _LINK_SKIP.search(parts.path or "/"):
            continue
        out.add(raw.get(x, x))
    return sorted(out)[:100]


class _Pace:
    """At most one request start per `interval` seconds, across threads."""

    def __init__(self, interval: float):
        self.interval, self.lock, self.next = interval, threading.Lock(), 0.0

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            at = max(now, self.next)
            self.next = at + self.interval
        if at > now:
            time.sleep(at - now)


def check_links(site: Site, hrefs: list[str], workers: int = 3, *, evidence=None,
                answered: dict[str, dict] | None = None) -> dict[str, dict]:
    """{exact_key: {"status", "location", "final_status", "final_canonical_self"}} for each href, fetched as Googlebot
    without following redirects, at most one request a second to the host. A redirect's Location (on the site only)
    is fetched once, following redirects, for its final status and whether its canonical is itself. A challenge or a
    network failure leaves the href out (unknown, never reported). v27 (C38.C): a Location in `answered` (exact_key ->
    {"final_status", "final_canonical_self"}: this run's own Googlebot GET of that exact address, or a fresh sitemap
    page's clean stored row, crawler.link_answers) is not asked again."""
    pace = _Pace(LINK_INTERVAL)

    def first(u):
        pace.wait()
        return u, fetch_as(u, "Googlebot", timeout=15, tries=2, follow=False)

    out: dict[str, dict] = {}
    for u, f in pmap(first, hrefs, workers=workers):
        if evidence is not None:
            evidence.remember(site.domain, u, "Googlebot", f)
        if not f.status or is_challenge(f.status, f.headers, f.text):
            continue
        loc = urljoin(u, f.headers.get("location", "")) if f.status in REDIRECT_CODES and f.headers.get("location") else None
        out[exact_key(u)] = {"status": f.status, "location": loc, "final_status": None, "final_canonical_self": None}
    locations = sorted({v["location"] for v in out.values() if v["location"] and site.owns(v["location"]) and well_formed(v["location"])})
    finals = {u: dict(answered[exact_key(u)]) for u in locations if answered and exact_key(u) in answered}
    locations = [u for u in locations if u not in finals]

    def final(u):
        pace.wait()
        return u, fetch_as(u, "Googlebot", timeout=15, tries=2)

    for u, g in pmap(final, locations, workers=workers):
        if not g.status or is_challenge(g.status, g.headers, g.text):
            continue
        canonical = quick_facts(g).get("canonical") if g.status == 200 and g.is_html else ""
        finals[u] = {"final_status": g.status,
                     "final_canonical_self": (exact_key(urljoin(g.final_url or u, canonical)) == exact_key(g.final_url or u)) if canonical else None}
    for v in out.values():
        v.update(finals.get(v["location"] or "", {}))
    return out


def _canonical_self(url: str, canonical: str):
    return (exact_key(urljoin(url, canonical)) == exact_key(url)) if canonical else None


def link_answers(urls, sitemap: dict, fetched: dict, facts: dict, rows: dict, fresh=frozenset(),
                 unverifiable=frozenset()) -> dict[str, dict]:
    """v27 (C38.C): exact_key -> {"final_status", "final_canonical_self"} that check_links need not ask for a
    redirect's Location again: this run's own Googlebot GET of that exact address (a clean 200 served there with no
    redirect, not walled or unverifiable), else a sitemap address without a query that is fresh under C32.D with a
    clean stored Googlebot row (as llms_known). The same GET as Googlebot was asked again for 27 of the 73 Locations
    of 2026-12-18 (replay of data/crawl/*-redirects.json)."""
    out: dict[str, dict] = {}
    for u in sitemap:
        row = rows.get(f"{u}|Googlebot") or {}
        if (norm_url(u) in fresh and not urlsplit(u).query and row.get("status") == 200 and not blocked(row)
                and not row.get("redirects") and exact_key(row.get("final_url") or u) == exact_key(u)):
            out[exact_key(u)] = {"final_status": 200, "final_canonical_self": _canonical_self(u, row.get("canonical") or "")}
    for u in urls:
        f, g = fetched.get((u, "Googlebot")), facts.get(f"{u}|Googlebot") or {}
        if f is None:
            continue
        if (u in unverifiable or f.status != 200 or not f.is_html or f.redirects or g.get("status") != 200
                or blocked(g) or exact_key(f.final_url or u) != exact_key(u)):
            out.pop(exact_key(u), None)       # today's own answer was something else: asked again, never the stored one
            continue
        out[exact_key(u)] = {"final_status": 200, "final_canonical_self": _canonical_self(u, g.get("canonical") or "")}
    return out


def link_issues(row: dict, results: dict[str, dict]) -> list[dict]:
    """The internal_404 and internal_redirect audit issues of one audit row, from its off-sitemap hrefs' results."""
    dead, moved = [], []
    for raw in row.get("offsite_links") or []:
        res = results.get(exact_key(urljoin(row.get("url") or "", raw)))
        if not res:
            continue
        if res["status"] in DEAD_CODES:
            dead.append(raw)
        elif res["status"] in REDIRECT_CODES:
            moved.append((raw, res.get("location")))
    out = []
    if dead:
        out.append({"code": "internal_404", "category": "discover", "points": 0, "owner": "owner", "auto": "",
                    "message": f"{len(dead)} internal link(s) go to a page that returns 404/410, e.g. {dead[0]}",
                    "fix": "point each link at the page that replaced it, or remove it (redirect the old address if it had visitors)"})
    if moved:
        out.append({"code": "internal_redirect", "category": "discover", "points": 0, "owner": "Eng", "auto": "",
                    "message": f"{len(moved)} internal link(s) go through a redirect, e.g. {moved[0][0]} → {moved[0][1] or '?'}",
                    "fix": "link straight to the final address"})
    return out


def internal_links(site: Site, day, known: dict, sitemap: dict, checked: dict[str, str], log=print, *,
                   evidence=None, answered: dict[str, dict] | None = None) -> tuple[dict[str, str], dict]:
    """Check up to LINK_CHECKS off-sitemap internal hrefs (never checked first, then the oldest check; v26: only those
    asked LINK_RECHECK_DAYS ago or more, so a small site's few hrefs are not asked every day), write
    data/crawl/<domain>-redirects.json (contract C: every source page of every href whose last check answered a
    redirect or 404/410) and put the internal_404 / internal_redirect issues on the audit rows in `known`.
    Returns (the hrefs' check days to keep, stats)."""
    sources: dict[str, list[tuple[str, str]]] = {}
    address: dict[str, str] = {}
    for row in known.values():
        src = row.get("url") or ""
        for raw in row.get("offsite_links") or []:
            u = urljoin(src, raw).split("#")[0]
            k = exact_key(u)
            sources.setdefault(k, []).append((src, raw))
            address.setdefault(k, u)
    checked = {k: v for k, v in (checked or {}).items() if k in sources}
    again = str(date.fromisoformat(str(day)[:10]) - timedelta(days=LINK_RECHECK_DAYS))
    picks = sorted((k for k in sources if checked.get(k, "") <= again), key=lambda k: (checked.get(k, ""), k))[:LINK_CHECKS]
    rpath = store.data("crawl", f"{site.domain}-redirects.json")
    prev = store.read_json(rpath, {}) or {}
    results: dict[str, dict] = {}
    for link in prev.get("links") or []:
        if isinstance(link, dict) and link.get("source") and link.get("href") and link.get("status"):
            results[exact_key(urljoin(link["source"], link["href"]))] = {f: link.get(f) for f in ("status", "location", "final_status", "final_canonical_self")}
    kwargs = {"evidence": evidence} if evidence is not None else {}
    if answered:
        kwargs["answered"] = answered
    fresh = check_links(site, [address[k] for k in picks], workers=min(3, site.concurrency), **kwargs) if picks else {}
    for k in picks:
        if k in fresh:            # answered today: today's answer replaces the last one (a 200 is no finding)
            checked[k] = str(day)
            results.pop(k, None)
            if fresh[k]["status"] in REDIRECT_CODES + DEAD_CODES:
                results[k] = fresh[k]
    # v25 (C36.H): the day each href was last asked, so the fixer's link pass reuses only today's answers
    links = [{"source": src, "href": raw, **results[k], **({"checked": checked[k]} if checked.get(k) else {})}
             for k in sorted(results) if k in sources for src, raw in sources[k]]
    links.sort(key=lambda l: (l["source"], l["href"]))
    store.write_json(rpath, {"checked": str(day), "links": links[:2000]})
    for row in known.values():
        issues = [i for i in row.get("issues") or [] if not (isinstance(i, dict) and i.get("code") in ("internal_404", "internal_redirect"))]
        row["issues"] = issues + link_issues(row, results)
    stats = {"offsite_hrefs": len(sources), "checked": len(fresh), "redirects": sum(1 for k in results if k in sources and results[k]["status"] in REDIRECT_CODES),
             "dead": sum(1 for k in results if k in sources and results[k]["status"] in DEAD_CODES)}
    if picks:
        log(f"[{site.domain}] internal links: {stats['checked']} of {len(sources)} off-sitemap hrefs checked; "
            f"{stats['redirects']} redirect, {stats['dead']} dead")
    return checked, stats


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
    if not cited:     # no tracked answers: AI-referral landing pages and the top search pages get every crawler
        cited = seed_cited(site, sd, day)
    migrated = migrate_day_keys(site.domain, day, sd)
    if migrated:
        log(f"[{site.domain}] crawler: {migrated} day-keyed duplicate regression row(s) closed as superseded")
    bpath = store.data("crawl", f"{site.domain}.json")
    rpath = store.data("crawl", f"{site.domain}-rows.json")
    base = store.read_json(bpath)
    if base is not None and "rows" not in base:
        base["rows"] = store.read_json(rpath, {}) or {}
    old_rows = {k: {f: x for f, x in v.items() if f not in STALE_ROW_KEYS} if isinstance(v, dict) else v
                for k, v in ((base or {}).get("rows") or {}).items()}
    first_seen = update_first_seen(base, {norm_url(u) for u in sitemap}, day)
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    last_checked = checked_dates(base, audit_rows)
    lastmods = dict((base or {}).get("lastmod_checked") or {})
    # v22 review 2: the last day each URL was verified clean by this runner's own Googlebot fetch (not "checked": a
    # walled or unverifiable page keeps yesterday's row, and is never fresh)
    verified = {k: str(v) for k, v in ((base or {}).get("verified_clean") or {}).items() if v}
    saved = recent_saves(site.domain, day)
    fresh = fresh_urls(sitemap, verified, lastmods, old_rows, day, saved) if saved is not None else set()
    urls, full_set = build_page_set(site, sitemap, demand, cited, day, first_seen, last_checked, fresh)
    # v22 review: the GPTBot sample rotates over every URL, the fresh ones too: a fresh URL whose GPTBot comparison
    # is FRESH_DAYS old or more joins the pool (fetched as Googlebot and GPTBot today, so the pair is one day's)
    gpt_checked = {k: v for k, v in ((base or {}).get("gpt_checked") or {}).items() if v}
    if fresh:
        have, due = set(urls), str(day - timedelta(days=FRESH_DAYS))
        pool = urls + [u for u in sitemap if norm_url(u) in fresh and u not in have and in_scope(site, u)
                       and gpt_checked.get(norm_url(u), "") <= due]
        urls += [u for u in gpt_sample(pool, full_set, gpt_checked) if u not in have]
    log(f"[{site.domain}] {len(sitemap)} sitemap URLs, checking {len(urls)} today ({len(full_set)} with every crawler, "
        f"{len(fresh)} fresh: unchanged lastmod, clean within {FRESH_DAYS} days)")
    last_checked.update({norm_url(u): str(day) for u in urls})
    if sitemap:
        live_norms = {norm_url(u) for u in sitemap}
        last_checked = {k: v for k, v in last_checked.items() if k in live_norms}
    coverage = sitemap_coverage(site, sitemap, last_checked, day)

    gpt_urls = set(gpt_sample(urls, full_set, gpt_checked))
    jobs = [(u, ua) for u in urls for ua in (CRAWLERS if u in full_set else ("Googlebot", "GPTBot") if u in gpt_urls else ("Googlebot",))]
    fetched, walled = fetch_jobs(jobs, site.concurrency)
    all_facts = {f"{u}|{ua}": job_facts((u, ua), f, old_rows, walled) for (u, ua), f in fetched.items()}
    differ = [u for u in urls if u in gpt_urls and pair_differs(all_facts.get(f"{u}|Googlebot"), all_facts.get(f"{u}|GPTBot"))]
    escalated = bool(differ) and "GPTBot" not in walled and len(gpt_urls) < len(urls)
    if escalated:     # GPTBot gets something else somewhere: compare every page this run
        log(f"[{site.domain}] GPTBot differs from Googlebot on {len(differ)} sampled page(s), e.g. {differ[0]}: fetching every page as GPTBot")
        extra = [(u, "GPTBot") for u in urls if u not in gpt_urls]
        more, _ = fetch_jobs(extra, site.concurrency)
        fetched.update(more)
        all_facts.update({f"{u}|{ua}": job_facts((u, ua), f, old_rows, walled) for (u, ua), f in more.items()})
        jobs += extra
        gpt_urls |= {u for u, _ in extra}
    gpt_checked.update({norm_url(u): str(day) for u in gpt_urls if fetched[(u, "GPTBot")].status})
    host_walled = bool(walled) and walled >= {ua for _, ua in jobs}
    if walled:
        log(f"[{site.domain}] bot challenge on every probe for {', '.join(sorted(walled))}: their other fetches skipped this run")
    facts = all_facts
    unverifiable, vantage_why = vantage_check(site, facts, log)
    if unverifiable:
        jobs = [j for j in jobs if j[0] not in unverifiable]
        facts = {k: v for k, v in facts.items() if k.split("|")[0] not in unverifiable}
    # Pages this runner cannot see are classified from Google's own fetch instead (URL Inspection rows). Never a live
    # check: they stay out of `jobs` and `facts`, so they neither raise nor close a regression. Only pages whose own
    # Googlebot fetch the runner could not see qualify: when Googlebot gets through and only AI crawlers are
    # challenged, Google's fetch says nothing about the challenge (it may be the site's own AI-bot rule), so those
    # pages stay unverifiable and the site is not covered.
    google_blind = {u for u in unverifiable if blocked(all_facts.get(f"{u}|Googlebot") or {})}
    by_google = google_fetch(sd, google_blind, day)
    still = sorted(u for u in unverifiable if u not in by_google)
    covered = bool(unverifiable) and len(by_google) >= FALLBACK_COVERS * len(unverifiable)
    if by_google:
        crawls = sorted(v["last_crawl"] for v in by_google.values())
        log(f"[{site.domain}] {len(by_google)} of {len(unverifiable)} pages the runner cannot see verified by Google's fetch "
            f"(URL Inspection, last crawl {crawls[0]} to {crawls[-1]}, oldest used {crawls[0]}, none older than "
            f"{GOOGLE_FETCH_MAX_DAYS} days; not a live check); {len(still)} stay unverifiable")
    # v22 review 2: verified clean today only from today's own Googlebot fetch of the page (a clean 200, not walled,
    # not unverifiable); anything else removes the URL's verified day, so it is fetched again on the next run
    for u in urls:
        k, f = norm_url(u), fetched.get((u, "Googlebot"))
        g = facts.get(f"{u}|Googlebot") or {}
        if (u not in unverifiable and f is not None and f.status == 200 and g.get("status") == 200
                and not blocked(g) and not g.get("shell")):
            verified[k] = str(day)
            if u in sitemap:
                lastmods[k] = str(getattr(sitemap.get(u), "lastmod", "") or "")
        else:
            verified.pop(k, None)
    # AI crawlers the runner is walled from: an owner-recorded fetch from an outside address is cited as information
    ai_walled = sorted(set(walled) & set(AI_CRAWLERS))
    ai_seen = outside_reach(site.domain, day) if ai_walled else None
    ai_note = (f"AI crawlers: not verifiable from GitHub's runners; reachable from an outside address on {ai_seen['checked']} "
               f"({', '.join(ai_seen['agents'])})" if ai_seen else "")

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
        # v22 (C32.D): the sitemap lastmod each URL had when it was last fetched (fresh_urls)
        "lastmod_checked": dict(sorted((k, v) for k, v in lastmods.items() if v and (not sitemap or k in live_norms))),
        "gpt_checked": dict(sorted((k, v) for k, v in gpt_checked.items() if not sitemap or k in live_norms)),
        "verified_clean": dict(sorted((k, v) for k, v in verified.items() if not sitemap or k in live_norms)),
        "links_checked": (base or {}).get("links_checked") or {},
        # what this run could not see live, and what Google's own fetch says about it (site.py _unlock reads `covered`)
        "vantage": {"day": str(day), "unverifiable_live": len(unverifiable), "google_verified": len(by_google),
                    "unverifiable": len(still), "covered": covered, "host_walled": host_walled,
                    "oldest_crawl": min((v["last_crawl"] for v in by_google.values()), default=None),
                    **({"ai_outside": ai_seen["checked"]} if ai_seen else {})},
        "google_fetch": {norm_url(u): v for u, v in sorted(by_google.items())},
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
            old = old_rows.get(f"{u}|{ua}")
            r, fx = compare_fetch(u, ua, old, new, g, u in full_set)
            for x in r:        # what the re-test compares with once the regression row is open
                if x["code"] == "bytes_drop":
                    x["ref"] = old.get("bytes")
                elif x["code"] == "canonical":
                    x["ref"] = old.get("canonical")
            regs += r
            fixes += fx
        # only a changed robots.txt can newly block a token (a token added to the engine's list is not a regression)
        text_changed = robots_known and robots.text[:20000] != (base.get("robots_text") or "")
        newly_blocked = sorted(set(now_state["blocked_ai"] or []) - set(base.get("blocked_ai") or [])) if text_changed else []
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
                # a trust or utility page, or one the engine noindexed or merged, leaves the sitemap on purpose (C24.F)
                done = engine_dropped(site.domain)
                regs += [{"code": "sitemap_drop", "url": "https://" + d, "ua": "", "text": "dropped from the sitemap"} for d in dropped
                         if not drop_desired("https://" + d, done)]
                # the whole list (the row keeps 3 examples): execute's research.sitemap_drops fetches each (v17, C26.B)
                from .execute import record_drops
                record_drops(site.domain, ctx.day, ["https://" + d for d in dropped if not drop_desired("https://" + d, done)])
        if llms_main and llms_main.status == 200 and base.get("llms_urls"):
            # only the site's own pages that are still in the sitemap and answer 200: a product image, a third-party
            # link or a text artefact leaving llms.txt is no regression
            sitemap_norms = {norm_url(u) for u in sitemap}
            gone = [d for d in sorted(set(base["llms_urls"]) - llms_urls)
                    if well_formed("https://" + d) and site.owns("https://" + d) and d in sitemap_norms][:200]
            status = {norm_url(k.split("|")[0]): v.get("status") for k, v in {**old_rows, **facts}.items() if k.endswith("|Googlebot")}
            unknown = [d for d in gone if d not in status][:20]
            status.update(zip(unknown, (h.status for h in pmap(lambda d: fetch("https://" + d, head=True, tries=2, timeout=15), unknown,
                                                               workers=site.concurrency))))
            regs += [{"code": "llms_drop", "url": "https://" + d, "ua": "", "text": "dropped from llms.txt"} for d in gone if status.get(d) == 200]
        elif base.get("llms_status") == 200 and (not llms_main or llms_main.status != 200):
            regs.append({"code": "llms_drop", "url": f"https://{site.domain}/llms.txt", "ua": "", "text": f"llms.txt now returns {llms_main.status if llms_main else 'nothing'}"})
    # llms.txt links that do not resolve (rotating sample of 120 a day)
    llms_links = sorted({u for l in llms if l.status == 200 for _, u in l.links if well_formed(u) and site.owns(u)})
    llms_spared = 0
    if llms_links:
        start = (day.toordinal() * 120) % len(llms_links)
        sample = (llms_links + llms_links)[start:start + min(120, len(llms_links))]
        known = llms_known(sample, facts, fresh, sitemap, old_rows)
        # v26 (C37.D): a link whose HEAD answered 200 within LLMS_OK_DAYS is not asked again (it was 1 in 2 days on
        # gearuptogrow: 209 links, 120 a day)
        ok_seen = llms_ok_kept((base or {}).get("llms_ok") or {}, llms_links, facts, day)
        ask = [u for u in sample if u not in known and u not in ok_seen]
        heads = pmap(lambda u: fetch(u, head=True, tries=2, timeout=15), ask, workers=site.concurrency)
        ok_seen.update({u: str(day) for u, h in zip(ask, heads) if h.status == 200})
        now_state["llms_ok"] = dict(sorted(ok_seen.items()))
        dead = [h.url for h in heads if h.status in (404, 410)] + [u for u, st in known.items() if st in (404, 410)]
        llms_spared = len(sample) - len(ask)
        prev_dead = set((base or {}).get("llms_dead", []))
        regs += [{"code": "llms_404", "url": u, "ua": "", "text": "llms.txt link returns 404"} for u in dead if u not in prev_dead]
        now_state["llms_dead"] = sorted(set(dead) | (prev_dead - set(sample)))

    rows = dict(old_rows)
    rows.update(facts)
    live = {norm_url(u) for u in sitemap} | {norm_url(site.abs(p)) for p in site.critical_pages}
    rows = {k: v for k, v in rows.items() if norm_url(k.split("|")[0]) in live} if sitemap else rows
    first_run = base is None
    baseline = {"site": site.domain, "created": (base or {}).get("created", str(day)), "updated": str(day), **now_state}
    store.write_json(bpath, baseline)
    store.write_rows(rpath, dict(sorted(rows.items())))

    # ---------- page audit (Googlebot fetch) ----------
    # A page unverifiable only because an AI crawler was challenged is still audited from Googlebot's own fetch.
    auditable = [u for u in urls if u not in unverifiable or (all_facts.get(f"{u}|Googlebot") or {}).get("status") == 200
                 and not blocked(all_facts.get(f"{u}|Googlebot") or {})]
    site_links: set[str] = set()
    links_state = {"checked": dict(now_state["links_checked"]),
                   "answered": link_answers(urls, sitemap, fetched, facts, old_rows, fresh, unverifiable)}
    audits = _audit_pages(ctx, site, fetched, facts, auditable, sitemap, robots, sd, site_links, prev_rows=old_rows, links_state=links_state)
    if links_state["checked"] != now_state["links_checked"]:
        store.write_json(bpath, {**baseline, "links_checked": dict(sorted(links_state["checked"].items()))})
    quality_result = quality.run(ctx, site, sitemap, site_links, sd)

    # ---------- change history ----------
    if regs or fixes:
        lines = [f"- {day} · {len(regs)} regressions · {len(fixes)} fixes"] + [f"  - REGRESSION {r['url']} · {r.get('ua', '')} · {r['text']}" for r in regs[:300]] + \
                [f"  - FIX {f['url']} · {f.get('ua', '')} · {f['text']}" for f in fixes[:100]]
        store.prepend_section(site.domain, "Crawler change history", lines, keep=1500)

    in_sitemap_share = 100.0
    llms_share = (100.0 * sum(1 for u in urls if norm_url(u) in llms_urls) / len(urls)) if (llms_urls and urls) else 0.0
    vantage_key = f"crawler vantage {site.domain}"
    if covered:
        # Google's own fetch stands in for the runner: nothing for the owner to set up; the rest wait for Google's crawl
        for a in store.open_actions(site.domain):
            if a.get("key") == vantage_key:
                store.close_action(a["id"], day, f"{len(by_google)} of {len(unverifiable)} pages the runner cannot see are "
                                                 "verified by Google's own fetch (URL Inspection), not live; "
                                                 f"{len(still)} wait for Google's crawl")
    elif unverifiable:
        n = len(still)
        if host_walled:
            text = (f"Add a WAF rule on {site.domain} that skips bot challenges when header {BYPASS_HEADER} equals the AEO_BYPASS_TOKEN "
                    f"secret: every crawler check from the autopilot was challenged ({PROBES} probes per crawler), so {n} "
                    f"page(s) were skipped")
        else:
            text = (f"Bot protection stops the autopilot's crawler checks on {n} page(s), so they were "
                    f"skipped: add a WAF rule that skips challenges when header {BYPASS_HEADER} equals the AEO_BYPASS_TOKEN secret")
        store.add_action(site.domain, text, "crawler monitor", "Owner", link=(still or sorted(unverifiable))[0],
                         evidence=vantage_why + (f"; {len(by_google)} verified by Google's fetch instead (URL Inspection)" if by_google else ""),
                         impact=150.0, when=day, key=vantage_key)
    result = {"checked": len(urls) - len(unverifiable), "unverifiable": len(still), "google_verified": len(by_google),
              "fetches": sum(1 for f in fetched.values() if f.status or not f.error.startswith("skipped")),
              "ai_note": ai_note, "oldest_crawl": now_state["vantage"]["oldest_crawl"],
              "gptbot_fetches": sum(1 for u, ua in fetched if ua == "GPTBot"), "llms_heads_spared": llms_spared, "gptbot_all": escalated, "walled": sorted(walled),
              "internal_links": links_state.get("stats"),
              "regressions": len(regs), "fixes": len(fixes), "first_run": first_run,
              "audited": len(audits), "llms_share": round(llms_share), "blocked_ai": now_state["blocked_ai"], "sitemap_urls": len(sitemap),
              "quality": quality_result, "sitemap_coverage": coverage,
              "robots_blocked": {t: b["urls"] for t, b in (now_state["robots_blocked"] or {}).items()}}
    if robots_keys is not None:   # robots.txt read today: every current robots action, so the sweep closes lifted ones
        result["current_keys"] = {ROBOTS_SOURCE: robots_keys}
    try:   # v25 (C36.D): trust pages noindexed by anyone: one owner row per site, read-only
        from .. import pagestate
        result["trust_pages"] = pagestate.trust_check(ctx, site)
    except Exception as exc:  # noqa: BLE001 - a failed look never fails the crawl
        log(f"[{site.domain}] trust-page check skipped: {type(exc).__name__}: {str(exc)[:120]}")
    if coverage["never_checked"] or (coverage["oldest_days"] or 0) > 7:
        log(f"[{site.domain}] sitemap coverage: {coverage['checked']} of {coverage['sitemap_urls']} URLs checked, "
            f"{coverage['never_checked']} never, oldest check {coverage['oldest_check']}")

    # ---------- post / DM / silence ----------
    details = ctx.master_link(site, "Crawler change history")
    seen_note = "; ".join(x for x in (vantage_note(by_google, still), ai_note) if x)
    if first_run:
        store.log_run("crawler", site.domain, f"baseline created: {len(urls) - len(unverifiable)} pages × crawlers"
                      + (f" ({seen_note})" if seen_note else ""), day)
        result["post"] = None
    elif regs:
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
            evidence = rows_[0]["text"]
            if code in ROBOTS_CODES:
                # a token a robots owner action covers (raised, open or accepted) gets no second row with other advice
                left = [t for r in rows_ for t in r.get("tokens", []) if t not in robots_tracked]
                if not left:
                    continue
                evidence = robots_regression(code, site.domain, left)["text"]
            raise_regression(site, day, code, rows_, evidence, sd, tokens=left if code in ROBOTS_CODES else None)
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
    elif day.weekday() == 0:
        last = _days_since_last_regression(site.domain, day)
        lines = [f"*AEO crawler check — {store.fmt_day(day)}* · {len(urls) - len(unverifiable)} pages × {len(CRAWLERS)} crawlers checked · 0 regressions",
                 "Do next: nothing." if covered or not unverifiable else
                 f"Do next: Owner: let the autopilot runner past bot protection ({len(still)} pages unverifiable, see the action queue).",
                 *([vantage_note(by_google, still)[0].upper() + vantage_note(by_google, still)[1:]] if by_google else []),
                 *([ai_note] if ai_note else []),
                 f"sitemap coverage {in_sitemap_share:.0f}% · {coverage['checked_7d']} of {coverage['sitemap_urls']} sitemap URLs "
                 f"checked in 7 days · llms.txt coverage {llms_share:.0f}% · {last}"]
        result["post"] = publish(ctx, "crawler", site, lines)
    else:
        store.log_run("crawler", site.domain, f"no regressions on {len(urls) - len(unverifiable)} pages checked live"
                      + (f"; {seen_note}" if seen_note else ""), day)
        result["post"] = None
    # ---------- open regression rows: re-test their examples, close the ones that are gone ----------
    result["regressions_closed"] = retest_open(site, day, facts, {
        "sitemap_norms": {norm_url(u) for u in sitemap}, "sitemap_complete": bool(sitemap) and not sitemap_failures,
        "llms_ok": bool(llms_main), "llms_urls": llms_urls, "llms_links": set(llms_links),
        "robots_known": robots_known, "blocked_ai": now_state["blocked_ai"]}, log)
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


def outside_reach(domain: str, today) -> dict | None:
    """The owner's recorded fetch of `domain` from an outside address (data/crawl/outside-checks.json) within
    OUTSIDE_MAX_DAYS: {"checked", "agents"} for the AI crawler user agents that got the real page with no challenge;
    None without such a record. Information only: it never stands in for a live check and never closes anything."""
    doc = store.read_json(store.data("crawl", OUTSIDE_CHECKS), {}) or {}
    e = (doc.get("sites") or {}).get(domain) if isinstance(doc, dict) and isinstance(doc.get("sites"), dict) else None
    if not isinstance(e, dict):
        return None
    try:
        when = date.fromisoformat(str(e.get("checked") or "")[:10])
    except ValueError:
        return None
    if when > today or (today - when).days > OUTSIDE_MAX_DAYS:
        return None
    agents = [a for a, r in (e.get("agents") or {}).items()
              if isinstance(r, dict) and r.get("real_page") is True and r.get("challenge") is False]
    return {"checked": str(when), "agents": agents} if agents else None


def google_fetch(sd, urls, today=None) -> dict[str, dict]:
    """{url: {"last_crawl", "verdict", "coverage"}} for the pages Google's own last fetch classifies: a URL Inspection
    row (data/search/<domain>/gsc_index.csv) whose page fetch was SUCCESSFUL, with indexing allowed and a last crawl
    date. This is the fallback for pages the runner cannot see (a bot challenge or a refused runner): it says what
    Googlebot got on `last_crawl`, never what any crawler gets today, and nothing about AI crawlers. Pages without
    such a row are left out (they stay unverifiable), and so are rows whose last crawl is in `today`'s future or more
    than GOOGLE_FETCH_MAX_DAYS before it."""
    out = {}
    index = getattr(sd, "index", None) or {}
    for u in sorted(urls):
        r = index.get(norm_url(u))
        if not isinstance(r, dict):
            continue
        crawl = str(r.get("last_crawl") or "")[:10]
        if (r.get("page_fetch") == "SUCCESSFUL" and r.get("indexing_state") == "INDEXING_ALLOWED"
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}", crawl)):
            if today is not None:
                try:
                    age = (today - date.fromisoformat(crawl)).days
                except ValueError:
                    continue
                if age < 0 or age > GOOGLE_FETCH_MAX_DAYS:
                    continue
            out[u] = {"last_crawl": crawl, "verdict": r.get("verdict") or "", "coverage": r.get("coverage") or ""}
    return out


def vantage_note(by_google: dict, still: list[str]) -> str:
    """What the run could not see live, said as what it is: "verified by Google's fetch on <last_crawl>"."""
    if not by_google and not still:
        return ""
    parts = []
    if by_google:
        crawls = sorted(v["last_crawl"] for v in by_google.values())
        when = crawls[0] if crawls[0] == crawls[-1] else f"{crawls[0]} to {crawls[-1]}"
        parts.append(f"{len(by_google)} verified by Google's fetch on {when} (URL Inspection, not a live check)")
    if still:
        parts.append(f"{len(still)} unverifiable from this runner")
    return "; ".join(parts)


def _days_since_last_regression(domain: str, day) -> str:
    for line in store.get_section(domain, "Crawler change history").splitlines():
        m = re.match(r"- (\d{4}-\d{2}-\d{2}) · (\d+) regressions", line)
        if m and int(m.group(2)) > 0:
            from datetime import date
            return f"{(day - date.fromisoformat(m.group(1))).days} days since the last regression"
    return "no regression recorded yet"


def _audit_pages(ctx: Ctx, site: Site, fetched: dict, facts: dict, urls: list[str], sitemap: dict,
                 robots, sd, links_out: set | None = None, prev_rows: dict | None = None, links_state: dict | None = None) -> dict:
    """Score every page fetched as Googlebot today and merge into data/audit/<domain>.json. `links_out` collects the
    site's own links seen on the pages (nav and footer included) for the site-level quality signals. A page not
    fetched as GPTBot today keeps its last GPTBot facts (`prev_rows`, the crawl baseline). Each row keeps the page's
    internal hrefs outside the sitemap ("offsite_links", as written); with `links_state` ({"checked": {href: day}})
    some of them are checked (internal_links) and the rows get their internal_404 / internal_redirect issues."""
    apath = store.data("audit", f"{site.domain}.json")
    known = store.read_json(apath, {}) or {}
    sitemap_norms = {norm_url(u) for u in sitemap}
    sitemap_exact = {exact_key(u) for u in sitemap}
    parsed, offsite = {}, {}
    for u in urls:
        f = fetched.get((u, "Googlebot"))
        if f is None:
            continue
        if f.status == 200 and f.is_html:
            p = parse(u, f.text, f.status, f.headers)
            offsite[u] = offsite_hrefs(site, u, p.internal_links, sitemap_exact, raw_hrefs(u, f.text))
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
        gpt = facts.get(f"{u}|GPTBot") or (prev_rows or {}).get(f"{u}|GPTBot") or {}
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
            # review R5: links in related-posts boxes, for display only (never inlinks, links or a reason to close a row)
            "related_links": sorted({norm_url(x) for x in p.related_links if norm_url(x) in sitemap_norms and norm_url(x) != norm_url(u)})[:20],
            "gptbot_status": gpt.get("status"), "gptbot_text": gpt.get("text"),
            # experience and trust signals (score version 2): the quality file's exposed list reads these
            "v": SCORE_VERSION, "intent": p.intent, "first_hand": p.first_hand, "images_own": p.images_own,
            "images_camera": p.images_camera, "images_stock": p.images_stock, "methodology": p.methodology,
            "author_url": p.author_url, "citations": len(p.citation_domains), "offsite_links": offsite.get(u, []),
        }
    if sitemap_norms:
        known = {k: v for k, v in known.items() if k in sitemap_norms or k == norm_url(site.home)}
    if links_state is not None:
        links_state["checked"], links_state["stats"] = internal_links(site, ctx.day, known, sitemap,
                                                                      links_state.get("checked") or {}, ctx.log,
                                                                      evidence=getattr(ctx, "link_evidence", None),
                                                                      answered=links_state.get("answered"))
    store.write_rows(apath, known)
    return {norm_url(u): known.get(norm_url(u)) for u in parsed}
