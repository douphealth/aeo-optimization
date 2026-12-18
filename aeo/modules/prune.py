"""Pruning executor (auto_fix kind `prune_noindex`): noindex the pages that never earned anything, on sites Google keeps
mostly out of its index, so its crawl and quality signals go to the pages that do.

Google's helpful-content guidance asks site owners to look at content that does not help people and improve, merge
or remove it (docs/google-2026.md, "Pruning"). This step removes from the index only, reversibly: the page stays
published and linked, its SEO plugin's noindex field (Yoast `_yoast_wpseo_meta-robots-noindex` = "1", Rank Math
`rank_math_robots` with "noindex") is set through the AEO helper (version 3, `robots`), the old value is kept in a JSON
backup and in data/prune/<domain>.json, and `python -m aeo unprune <url> --site <domain>` puts it back.

A page is picked only on a site whose Google index share (data/indexation/<domain>.json `rate`) is under 50%, and
only when ALL of these hold, each from stored data (a source that is missing blocks the site; nothing is assumed 0):
  - published more than 180 days ago, and not edited by the owner in the last 90 days (WordPress's own dates, re-read
    before the write). In planning a modified date within 90 days counts as the owner's unless an engine save explains
    it (engine_saves): one of this engine's automatic fixes (data/fixes) or date-moving prune writes, or a sibling's
    save read through the run's coordination (aeo/coord.py), within EXPLAIN_DAYS of it; or a stored revision review of
    that date found no owner edit (reviews, data/prune/revisions/<domain>.json). Refreshes and seo_meta writes are the
    owner's words and never explain an edit; a sibling whose saves cannot be read per post explains nothing.
    Before the write the post's WordPress revisions of the last 90 days are judged by what they did (judge, with
    aeo/revisions.py): every revision is matched one to one with the engine saves near it, the smallest change first;
    a revision that changed words (anything a reader sees but product boxes, call-to-action lines, shortcodes, links,
    markup and written dates) is explained only by a save that writes words or one stamped at its time, and the words
    the unmatched ones change add up: PROSE_MIN_WORDS of them is an owner edit. Revisions that cannot be read, none
    kept, too many to read, history trimmed inside the window, a change that cannot be measured, or a modified date
    with no revision whose text differs from the newest one: an owner edit (the post is left). With a WP_AUTH login the run reads
    the revisions of the pages only this rule leaves (review_posts, REVIEW_CAP a run) and stores the verdicts;
  - 0 Google clicks over the full stored Search Console history: the 16-month weekly page file
    (gsc_page_weekly_16m.csv) plus the daily page rows after it (gsc_page_daily.csv, which must reach back to the
    16-month file's end and forward to within GSC_MAX_AGE_DAYS) and the 28-day windows, so a page that had clicks
    before the 2026 suppression is never picked; and under 20 impressions in the last IMPRESSION_DAYS days of the
    daily rows (2026-12-09: impressions Google stopped giving a page months ago no longer shield it; when the daily
    rows do not reach back IMPRESSION_DAYS, the whole stored history counts, as before). The engine stores web search only (no image, Discover or News
    rows): the evidence says so;
  - 0 Bing clicks in every weekly bucket Bing's GetPageStats answers (bing_pages_all.csv, about 6 months, from an
    API pull at most BING_MAX_AGE_DAYS old; the window is in the evidence);
  - 0 GA4 sessions and page views in 90 days (ga4_pages_90d.csv: every configured property read, none thresholded);
  - 0 AI referrals in the stored AI-referral history (ai_referrals_history.csv: from 63 days before each GA4
    property's first pull, at most 400 days; the window is in the evidence);
  - 0 inbound links in Bing's link report (bing_links.csv, GetLinkCounts through the Bing API pull: complete, at most
    LINKS_MAX_AGE_DAYS old; an older address that redirects to the page and http/https/www variants count as the
    page). Bing's link graph is partial evidence (it sees only the links Bing crawled; no other backlink source is
    read): a page Bing knows a link to is never pruned, and a site without complete, fresh Bing link data is blocked
    (unknown backlinks are never read as 0). The count and the report's date are in the evidence;
  - under 600 words, or triage class thin / missing-no-known-value;
  - not the homepage, not linked from the homepage's navigation, header, footer or sidebar, no open refresh or
    pending owner decision, linked from at most 5 internal pages.
Every record says "backlinks: <count> (Bing inbound links, <report date>)".

The same safety applies to the open index:utility_in_sitemap asks: a URL there that is a WordPress page of a utility
type (thank-you, cart, checkout, account, login, search results) is noindexed the same way. Legal, contact and archive
URLs are never touched.

Writes: only with `prune_noindex` in the site's auto_fix, a WP_AUTH_<DOMAIN> secret, the helper answering version 3
or later with the robots field exposed, the site not paused, no Google update evaluation hold, the portfolio-growth
action-plan validator passing; at most CAP_PER_DAY writes per site per day (reverted and unpruned ones count), one at
a time, each with a backup, a live re-check that the page now serves a noindex robots meta, and a revert when it does
not. A run stopped between the save and the check (a cancelled job) leaves its record "saving"; the next run settles
it first from the live field and page (noindexed, or put back), and writes nothing new until every one is settled.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests

from .. import control, store
from ..journal import JournalError
from ..sharedlocks import restoring, undo as _lock_undo
from ..config import Site, norm_url
from ..revisions import PROSE_MIN_WORDS   # changed prose words that make unexplained revisions an owner edit
from ..wp import WriteConflict
from . import Ctx, publish

KIND = "prune_noindex"
SHARE_MAX = 0.5               # sites whose indexed share of the sitemap is below this
MIN_AGE_DAYS = 180            # published at least this long ago
EDIT_DAYS = 90                # not edited within this many days
MAX_IMPRESSIONS = 20          # fewer Google impressions than this in the last IMPRESSION_DAYS days
IMPRESSION_DAYS = 90          # the impressions window (clicks still count over the whole stored history)
MAX_WORDS = 600               # fewer words than this, or a thin triage class
THIN_CLASSES = frozenset({"thin", "missing-no-known-value"})
MAX_INLINKS = 5               # linked from at most this many internal pages
HISTORY_MIN_DAYS = 365        # the 16-month page history must reach back at least this far
GA4_MAX_AGE_DAYS = 10         # the 90-day page file must end at most this many days ago
GSC_MAX_AGE_DAYS = 10         # the daily page rows must end at most this many days ago
BING_MAX_AGE_DAYS = 10        # the Bing API pull must be at most this old
LINKS_MAX_AGE_DAYS = 14       # Bing's inbound-link report (read weekly) must be at most this old
LINKS_SOURCE = "Bing inbound links"
GOOGLE_TYPES = "web search only (the engine stores no image, Discover or News rows)"
CAP_PER_DAY = 10              # noindex writes per site per day, reverted ones included
HELPER_MIN_VERSION = 3        # the helper version that exposes the robots fields
YOAST_KEY = "_yoast_wpseo_meta-robots-noindex"
RANKMATH_KEY = "rank_math_robots"
ROBOTS_KEYS = {"yoast": YOAST_KEY, "rankmath": RANKMATH_KEY}
YOAST_DEFAULT = ("", "0")      # Yoast deletes a value equal to its default "0": unset and "0" are the same setting
# the directives the helper's Rank Math sanitizer keeps ($known in infra/wordpress/aeo-engine-helper.php): a field with
# any other directive is left alone, so a save or a revert can never drop one
RANKMATH_KNOWN = frozenset({"index", "noindex", "follow", "nofollow", "noarchive", "noimageindex", "nosnippet"})
# utility pages that have no business in an index (narrower than indexation.UTILITY: legal, contact and archives stay)
# pages that tell readers and Google who runs the site: never pruned, whatever their traffic
TRUST = re.compile(r"/(about|about-us|about-me|our-story|team|editorial|editorial-policy|editorial-guidelines|author|authors|"
                   r"contact|contact-us|privacy|privacy-policy|terms|terms-of-service|terms-of-use|terms-and-conditions|"
                   r"disclaimer|disclosure|affiliate-disclosure|cookie|cookie-policy|accessibility|fact-check|sitemap)(/|$)", re.I)
UTILITY_TYPES = re.compile(r"/(thank-?you|thanks|order-received|order-confirmation|cart|basket|checkout|my-account|account|"
                           r"login|log-in|sign-in|signin|register|search|search-results)(/|$)", re.I)
WRITTEN = ("noindexed", "reverted", "revert_failed", "saving", "interrupted")
COUNTED = WRITTEN + ("unpruned",)   # today's cap: an owner's unprune of today's write never frees a slot
VALIDATOR = Path(__file__).resolve().parents[1] / "vendor" / "portfolio_growth" / "validate_action_plan.py"
BACKLINKS_UNKNOWN = "not known (no complete, fresh Bing inbound-link report)"
RECHECK_WAIT_S = 5
RETRY_DAYS = 7                # a reverted page waits this long before another try
# An engine save explains a modified date this many days either side of it, when either side is only a day: the
# crawled date is the site's local day (article:modified_time), this engine's records date the run in sites.yaml's
# time zone, a sibling's in its own, WordPress's revisions and modified_gmt are UTC.
EXPLAIN_DAYS = 1
SAVE_WINDOW = timedelta(minutes=15)   # a save stamped with its time ("at", UTC) and the date it set (as publish_index)
# this engine's automatic fixes: markup and links, never the owner's words. A refresh (owner-approved and
# fact-checked) and seo_meta (the owner's title or description) are owner edits; duplicate_draft changes another copy
ENGINE_FIXES = frozenset({"faq_schema", "internal_links", "affiliate_rel", "meta_trim", "internal_redirect",
                          "internal_404", "unlink",
                          "content_tier_a", "content_revert"})   # Tier A: the engine's own no-new-fact edits and their undo
# the fixes among them that write the post's words: only these (and an exact-time save, judge) explain a revision
# that changed the text; the others change links and markup only
CONTENT_FIXES = frozenset({"content_tier_a", "content_revert"})
# amazon-optimization's data/edits.csv `change` values that write a post's words (the others: boxes, links, fields)
SIBLING_CONTENT = frozenset({"claims_rewritten", "content_refreshed", "restored", "disclosure_added"})
FIELD_ONLY_FIXES = frozenset({"meta_trim"})   # write a field through the helper, not the post: WordPress keeps no revision
SAVED_RESULTS = ("saved", "live", "unverified", "unconfirmed")   # fixer results whose save may have landed
REVISIONS_PER_PAGE = 100
REVIEW_CAP = 25              # posts whose revisions the review pass reads per site and run (each: a find, the
                              # state, the listing and a few revision texts, ~6 requests): verdicts are kept
_sleep = __import__("time").sleep


# ---------------- evidence ----------------

def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _day(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def path_key(url: str) -> str:
    """A page's path for GA4 and AI-referral rows: lower case, no trailing slash, no query. Merging variants can only
    add visits to a page, never hide one."""
    p = (urlsplit(url).path if "//" in url else url.split("?")[0]) or "/"
    return p.lower().rstrip("/") or "/"


def _csv(domain: str, name: str) -> list[dict]:
    from ..searchdata import _read_csv, folder
    return _read_csv(folder(domain) / name)


def index_share(domain: str) -> float | None:
    rec = store.read_json(store.data("indexation", f"{domain}.json"), {}) or {}
    rate = rec.get("rate")
    return float(rate) if isinstance(rate, (int, float)) and rec.get("total") else None


def redirect_aliases(domain: str) -> dict[str, str]:
    """Older addresses the crawl saw redirect (3xx) to a page, followed to the end: {old norm_url: final norm_url}. A
    page's Google and Bing numbers include those of its older addresses, so a renamed page keeps its history."""
    hops: dict[str, str] = {}
    for r in (store.read_json(store.data("crawl", f"{domain}-redirects.json"), {}) or {}).get("links") or []:
        if isinstance(r, dict) and str(r.get("status", ""))[:1] == "3" and r.get("href") and r.get("location"):
            a, b = norm_url(r["href"]), norm_url(r["location"])
            if a != b:
                hops[a] = b
    for k, r in (store.read_json(store.data("audit", f"{domain}.json"), {}) or {}).items():
        if isinstance(r, dict) and r.get("final_url") and norm_url(r["final_url"]) != norm_url(r.get("url") or ""):
            hops[norm_url(r["url"])] = norm_url(r["final_url"])
    out = {}
    for a in hops:
        b, seen = hops[a], {a}
        while b in hops and b not in seen and len(seen) < 10:
            seen.add(b)
            b = hops[b]
        out[a] = b
    return out


def link_url(url: str, domain: str) -> str:
    """An address from Bing's link report as a full URL (Bing answers full URLs; a bare host or path is read on the
    site), so norm_url joins its http/https/www variants with the page."""
    u = str(url or "").strip()
    if "//" in u:
        return u
    return f"https://{domain}/{u.lstrip('/')}" if u.startswith("/") or not u else f"https://{u}"


def backlinks_text(n: int | None, links_day) -> str:
    return BACKLINKS_UNKNOWN if n is None else f"{n} ({LINKS_SOURCE}, {links_day})"


def load_evidence(domain: str, day: date) -> tuple[dict, list[str]]:
    """Per page: Google clicks and impressions (16-month history and the newer files), Bing clicks, GA4 visits in 90
    days, AI referrals, Bing inbound links; an older address that redirects to the page counts as the page. Returns (evidence, blockers):
    a blocker is a source that is missing or too short, which stops every pick on the site (missing data is never
    read as 0)."""
    from ..searchdata import folder, read_meta
    alias = redirect_aliases(domain)

    def key(page: str) -> str:
        k = norm_url(page)
        return alias.get(k, k)
    meta = read_meta(domain)      # GA4 entries of properties sites.yaml no longer configures are left out
    blockers: list[str] = []
    ev = {"g16": {}, "grecent": {}, "g90": None, "bing": {}, "ga4": {}, "ai": {}, "links": None, "links_day": None,
          "coverage": {}}
    h16 = meta.get("history_16m") or {}
    pd = meta.get("page_daily") or {}
    start16, end16 = _day(h16.get("start")), _day(h16.get("end"))
    pd_start, pd_end = _day(pd.get("start")), _day(pd.get("end"))
    if not h16.get("page_weeks"):
        blockers.append("no 16-month Search Console page history (gsc_page_weekly_16m.csv)")
    elif not start16 or not end16 or (day - start16).days < HISTORY_MIN_DAYS:
        blockers.append(f"Search Console page history starts {h16.get('start')}: under {HISTORY_MIN_DAYS} days")
    elif not pd_start or not pd_end or (day - pd_end).days > GSC_MAX_AGE_DAYS:
        blockers.append(f"Search Console daily page rows end {pd.get('end')}: older than {GSC_MAX_AGE_DAYS} days")
    elif pd_start > end16 + timedelta(days=1):
        blockers.append(f"gap in the Search Console page history: 16-month file ends {end16}, daily rows start {pd_start}")
    else:
        for r in _csv(domain, "gsc_page_weekly_16m.csv"):
            c = ev["g16"].setdefault(key(r.get("page", "")), [0.0, 0.0])
            c[0] += _num(r.get("clicks"))
            c[1] += _num(r.get("impressions"))
        for r in _csv(domain, "gsc_page_daily.csv"):   # the days after the 16-month file: added, so nothing falls between
            if str(r.get("date", "")) > str(end16):
                c = ev["g16"].setdefault(key(r.get("page", "")), [0.0, 0.0])
                c[0] += _num(r.get("clicks"))
                c[1] += _num(r.get("impressions"))
        ev["coverage"]["google"] = f"{h16.get('start')}..{max(pd_end, end16)} {GOOGLE_TYPES}"
        since = day - timedelta(days=IMPRESSION_DAYS)
        if pd_start <= since:   # the daily rows cover the impressions window: impressions count only inside it
            g90: dict[str, float] = {}
            for r in _csv(domain, "gsc_page_daily.csv"):
                if str(r.get("date", "")) >= str(since):
                    k = key(r.get("page", ""))
                    g90[k] = g90.get(k, 0.0) + _num(r.get("impressions"))
            ev["g90"] = g90
            ev["coverage"]["google_impressions"] = f"{since}..{pd_end}"
    # newer files: each one's own total, the largest counts (they overlap in time; any click anywhere excludes)
    recent: dict[str, list[float]] = {}

    def take(rows: list[dict]) -> None:
        tot: dict[str, list[float]] = {}
        for r in rows:
            c = tot.setdefault(key(r.get("page", "")), [0.0, 0.0])
            c[0] += _num(r.get("clicks"))
            c[1] += _num(r.get("impressions"))
        for k, (cl, im) in tot.items():
            cur = recent.setdefault(k, [0.0, 0.0])
            cur[0], cur[1] = max(cur[0], cl), max(cur[1], im)
    for name in ("gsc_page_daily.csv", "gsc_pages.csv", "gsc_pages_prior.csv"):
        take(_csv(domain, name))
    wdir = folder(domain) / "windows"
    for p in sorted(wdir.glob("*.csv")) if wdir.exists() else []:
        take(_csv(domain, f"windows/{p.name}"))
    ev["grecent"] = recent
    bm = meta.get("bing") or {}
    if not bm:
        blockers.append("no Bing pull (Bing clicks cannot be ruled out)")
    elif bm.get("source") != "api" or not bm.get("pages_all_end") or not (folder(domain) / "bing_pages_all.csv").exists():
        blockers.append("no Bing page history from the API (bing_pages_all.csv: needs the Bing API pull)")
    elif not _day(bm.get("pulled")) or (day - _day(bm.get("pulled"))).days > BING_MAX_AGE_DAYS:
        blockers.append(f"Bing pull of {bm.get('pulled')}: older than {BING_MAX_AGE_DAYS} days")
    else:
        for r in _csv(domain, "bing_pages_all.csv"):
            k = key(r.get("page", ""))
            ev["bing"][k] = ev["bing"].get(k, 0.0) + _num(r.get("clicks"))
        ev["coverage"]["bing"] = f"{bm.get('pages_all_start')}..{bm.get('pages_all_end')} ({bm.get('pages_all_weeks')} weekly buckets)"
    # backlinks: Bing's inbound-link report. Unknown (missing, incomplete, stale) blocks the site, never counts as 0
    links_day = _day(bm.get("links_day"))
    have_file = (folder(domain) / "bing_links.csv").exists()
    if bm.get("source") != "api" or "links_complete" not in bm or (bm.get("links_complete") is True and not have_file):
        blockers.append("no Bing inbound-link report (bing_links.csv: needs the Bing API pull); backlinks unknown")
    elif bm.get("links_complete") is not True:
        blockers.append(f"Bing inbound-link report of {bm.get('links_day')} incomplete: {bm.get('links_error') or '?'}")
    elif not links_day or (day - links_day).days > LINKS_MAX_AGE_DAYS:
        blockers.append(f"Bing inbound-link report of {bm.get('links_day')}: older than {LINKS_MAX_AGE_DAYS} days")
    else:
        links: dict[str, int] = {}
        for r in _csv(domain, "bing_links.csv"):
            k = key(link_url(r.get("url", ""), domain))
            links[k] = links.get(k, 0) + int(_num(r.get("count")))
        ev["links"], ev["links_day"] = links, str(links_day)
        ev["coverage"]["backlinks"] = f"{LINKS_SOURCE} {links_day} (partial: only the links Bing found)"
    g = meta.get("ga4_pages_90d") or {}
    end = _day(g.get("end"))
    if not g:
        blockers.append("no GA4 90-day page visits yet (ga4_pages_90d.csv: needs the GA4 API pull)")
    elif not g.get("complete"):
        why = [f"{p} answers HTTP 403 (the engine's login cannot read it: grant access or remove it from ga4_properties)"
               for p in g.get("forbidden") or []]
        why += [f"{p} thresholded (GA4 withholds small counts)" for p in g.get("thresholded") or []]
        why += [f"{p} not asked yet (in sites.yaml since the last pull)" for p in g.get("not_asked") or []]
        why += [p for p in g.get("failed") or [] if p not in (g.get("forbidden") or []) + (g.get("thresholded") or [])
                + (g.get("not_asked") or [])]
        blockers.append(f"GA4 90-day page visits incomplete: {'; '.join(why) or '?'}")
    elif not end or (day - end).days > GA4_MAX_AGE_DAYS:
        blockers.append(f"GA4 90-day page visits end {g.get('end')}: older than {GA4_MAX_AGE_DAYS} days")
    else:
        for r in _csv(domain, "ga4_pages_90d.csv"):
            k = path_key(r.get("page", ""))
            ev["ga4"][k] = ev["ga4"].get(k, 0.0) + _num(r.get("sessions")) + _num(r.get("views"))
        ev["coverage"]["ga4"] = f"{g.get('start')}..{g.get('end')} ({'+'.join(g.get('properties') or [])})"
    props = meta.get("ga4_properties") if isinstance(meta.get("ga4_properties"), dict) else {}
    hist = [h for h in ((p or {}).get("history") for p in props.values() if isinstance(p, dict)) if h]
    if not hist:
        blockers.append("AI referrals not measured (no readable GA4 property)")
    else:
        for name in ("ai_referrals_history.csv", "ai_referrals.csv"):   # overlapping files: the larger total counts
            tot: dict[str, float] = {}
            for r in _csv(domain, name):
                k = path_key(r.get("landing", ""))
                tot[k] = tot.get(k, 0.0) + _num(r.get("sessions"))
            for k, v in tot.items():
                ev["ai"][k] = max(ev["ai"].get(k, 0.0), v)
        ev["coverage"]["ai"] = f"since {min(h['start'] for h in hist)}"
    return ev, blockers


def page_evidence(url: str, ev: dict) -> dict:
    """One page's numbers. inbound_links is None when Bing's link report is not usable (the site is then blocked)."""
    k, pk = norm_url(url), path_key(url)
    n_links = int(ev["links"].get(k, 0)) if ev.get("links") is not None else None
    c16, i16 = ev["g16"].get(k, [0.0, 0.0])
    cr, ir = ev["grecent"].get(k, [0.0, 0.0])
    return {"google_clicks": int(max(c16, cr)),
            "google_clicks_16m": int(c16), "google_impressions": int(max(i16, ir)), "google_impressions_16m": int(i16),
            "google_impressions_window": (int(ev["g90"].get(k, 0)) if ev.get("g90") is not None
                                          else int(max(i16, ir))),
            "bing_clicks": int(ev["bing"].get(k, 0)), "ga4_visits_90d": int(ev["ga4"].get(pk, 0)),
            "ai_referrals": int(ev["ai"].get(pk, 0)), "google_search_types": "web only",
            "inbound_links": n_links, "backlinks": backlinks_text(n_links, ev.get("links_day")),
            "windows": dict(ev.get("coverage") or {})}


def blocked_urls(domain: str) -> set[str]:
    """Pages with work in flight: a refresh in any state but rejected, a pending owner decision naming the page, an
    open refresh or SEO-meta ask."""
    out = set()
    for r in (store.read_json(store.data("refresh", f"{domain}.json"), {}) or {}).get("items") or []:
        if isinstance(r, dict) and r.get("url") and r.get("status") != "rejected":
            out.add(norm_url(r["url"]))
    for d in control.pending():
        t = str(d.get("target") or "")
        if t.startswith("http"):
            out.add(norm_url(t))
    for a in store.open_actions(domain):
        if a.get("link") and str(a.get("source", "")).startswith(("refresh", "seo_meta", "docs pass")):
            out.add(norm_url(a["link"]))
    return out


def inlinks(audit_rows: dict) -> Counter:
    """Internal pages linking to each page, from the crawl's per-page out-links (audit `links`)."""
    c: Counter = Counter()
    for k, r in audit_rows.items():
        for t in set((r or {}).get("links") or []):
            if t != k:
                c[t] += 1
    return c


def nav_urls(site: Site, html: str | None = None) -> set[str] | None:
    """Pages the homepage links to from its navigation, header, footer, sidebar or a menu; None when the homepage did
    not answer (then nothing is picked: being in the navigation cannot be ruled out)."""
    from bs4 import BeautifulSoup
    from ..page import _is_chrome
    if html is None:
        from ..http import fetch, is_challenge
        f = fetch(site.home, tries=2, timeout=30)
        if f.status != 200 or is_challenge(f.status, f.headers, f.text) or not f.text:
            return None
        html = f.text
    soup = BeautifulSoup(html, "html.parser")
    out = set()
    for a in soup.find_all("a", href=True):
        if any(_is_chrome(p) for p in a.parents if getattr(p, "name", None) not in (None, "[document]", "html", "body")):
            href = a["href"]
            href = href if href.startswith("http") else site.abs(href) if href.startswith("/") else ""
            if href and site.owns(href):
                out.add(norm_url(href))
    return out


# ---------------- engine saves: which edits are not the owner's ----------------

@dataclass(frozen=True)
class Save:
    """One engine save of a post. `at`: its UTC time when the record has one; `moves`: it may have moved the modified
    date (a save that kept it cannot explain one); `revision`: it saved the post itself, so WordPress kept a revision;
    `content`: it writes words, so it may explain a revision that changed the text (judge)."""
    day: date
    who: str
    what: str
    at: datetime | None = None
    moves: bool = True
    revision: bool = True
    content: bool = False   # it writes the post's words (CONTENT_FIXES, a merge, a sibling's content kinds)

    def label(self) -> str:
        return f"{self.who} {self.what} {self.at.isoformat(timespec='minutes') if self.at else self.day}".replace("+00:00", "Z")


def _utc(v) -> datetime | None:
    """An ISO date-time as UTC: a trailing Z or offset is honoured, none means UTC (WordPress's *_gmt fields)."""
    s = str(v or "")
    if s[10:11] != "T":
        return None
    try:
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.astimezone(timezone.utc) if t.tzinfo else t.replace(tzinfo=timezone.utc)


def engine_saves(domain: str) -> tuple[dict[str, set[Save]], list[str]]:
    """Every engine save on record for the site, by norm URL and by "post:<id>", and notes on the saves that could
    not be read (those edits keep counting as the owner's). Read: this engine's automatic fixes (data/fixes, results
    whose save may have landed), its prune writes that moved the date, and the siblings' saves through this run's
    coordination (coord.active(); none outside a run). A sibling's rows are one save per post and day: two changes
    it logs for one save must never explain two revisions."""
    from .. import coord
    out: dict[str, set[Save]] = defaultdict(set)

    def add(url: str, pid, s: Save) -> None:
        if url:
            out[norm_url(url)].add(s)
        if str(pid or "").strip():
            out[f"post:{str(pid).strip()}"].add(s)

    for r in store.read_json(store.data("fixes", f"{domain}.json"), []) or []:
        d = _day(r.get("date")) if isinstance(r, dict) else None
        if d and r.get("fix") in ENGINE_FIXES and r.get("result") in SAVED_RESULTS and (r.get("url") or r.get("post_id")):
            # a save that kept the date set nothing, and the revision WordPress made of it carries the kept (older)
            # date, a copy of an earlier revision's: it explains neither the modified date nor a revision
            moves = r.get("kept_modified") is not True
            add(r.get("url") or "", r.get("post_id"), Save(d, "this engine", str(r["fix"]), _utc(r.get("at")), moves=moves,
                                                           revision=moves and r["fix"] not in FIELD_ONLY_FIXES,
                                                           content=r["fix"] in CONTENT_FIXES))
    for r in records(domain):
        d = _day(r.get("date"))
        if d and r.get("date_moved") and (r.get("url") or r.get("post_id")):
            add(r.get("url") or "", r.get("post_id"), Save(d, "this engine", KIND, _utc(r.get("modified_after")), revision=False))
    from .consolidate import own_saves        # merges saved keepers (aeo/modules/consolidate.py)
    for k, v in own_saves(domain).items():
        out[k] |= v
    notes: list[str] = []
    co = coord.active()
    if co is None:
        notes.append("sibling engines' saves not read (no run coordination): their edits count as the owner's")
        return out, notes
    try:
        rows: dict[tuple, set[str]] = defaultdict(set)
        for c in co.siblings(domain):
            d = _day(c.day)
            if c.kind == "edit" and c.repo != co.repo and c.exact and d and (c.url or c.post_id):
                rows[(c.repo, c.post_id or "", norm_url(c.url) if c.url else "", d)].add(c.detail or "save")
        for (repo, pid, url, d), what in rows.items():
            # an SEO-copy change may write only a field (no revision): on its own it explains no revision
            add(url, pid, Save(d, repo.rsplit("/", 1)[-1], "+".join(sorted(what)),
                               revision=any(not w.lower().startswith("seo") for w in what),
                               content=any(w.strip().lower() in SIBLING_CONTENT for w in what)))
        for repo in co.unknown(domain, {"edit"}):
            notes.append(f"{repo.rsplit('/', 1)[-1]} saves posts but publishes no per-post record this run "
                         f"({co.status(domain).get(repo, {}).get('note') or 'unreadable'}): its edits count as the owner's")
    except Exception as exc:   # coordination never stops a run: unread saves explain nothing
        notes.append(f"sibling saves unreadable ({type(exc).__name__}): their edits count as the owner's")
    return out, notes


def page_saves(saves: dict[str, set[Save]], url: str, post_id=None) -> set[Save]:
    got = set(saves.get(norm_url(url), ()))
    if post_id:
        got |= saves.get(f"post:{post_id}", set())
    return got


def _near(s: Save, d: date | None = None, t: datetime | None = None) -> bool:
    """Could save `s` have set this date? With both times known, within SAVE_WINDOW; else within EXPLAIN_DAYS days."""
    if t is not None and s.at is not None:
        return abs(t - s.at) <= SAVE_WINDOW
    d = d or (t.date() if t else None)
    return d is not None and abs((s.day - d).days) <= EXPLAIN_DAYS


def explained_by(saves, d: date | None = None, t: datetime | None = None) -> Save | None:
    """The engine save, among those that may have moved the date, nearest to the modified date `d` (a day) or `t` (UTC)."""
    best = [s for s in saves if s.moves and _near(s, d, t)]
    ref = t.date() if t else d
    return min(best, key=lambda s: (abs((s.day - ref).days), s.label())) if best else None


def _exact(s: Save, t: datetime) -> bool:
    return s.at is not None and abs(t - s.at) <= SAVE_WINDOW


def judge(wp, kind: str, pid: int, state: dict, saves: set[Save], day: date):
    """What the post's recent revisions did (aeo/revisions.py Verdict). A revision within EDIT_DAYS counts as an edit
    by the owner when it changes the post's words (revisions.prose_change: every visible word but product boxes,
    call-to-action lines, shortcodes, markup, links and written dates) and no engine save explains it.

    Saves and revisions are matched one to one, every revision of the window included, the smallest change first:
    a revision that changed no words takes a save near it before one that did (a links-only save, preferably), so a
    save that could explain either is spent on the quiet one and the change stays counted. A revision that changed
    words is explained only by a save that writes words (Save.content: Tier A, its undo, a merge, a sibling's content
    kinds) or by a save stamped within SAVE_WINDOW of it (the revision is that save's own). The changes of every
    unexplained revision add up, and PROSE_MIN_WORDS of them is an owner edit.

    Fail closed: no readable revision list, none kept, too many to read, an oldest kept revision inside the window
    (the ones before it trimmed), a revision whose change cannot be measured, or a modified date with no revision at
    its time that no field-only engine save explains and whose current text is not the newest revision's."""
    from .. import revisions as rv
    v = rv.Verdict()
    mod = _utc(state.get("modified_gmt"))
    if mod is None:
        v.owner = f"WordPress says edited {str(state.get('modified_gmt'))[:10] or '(no date)'}"
        return v
    if (day - mod.date()).days > EDIT_DAYS:
        return v
    by = explained_by(saves, t=mod)
    who = f" by {by.label()}" if by else ""
    revs = rv.listing(wp, kind, pid)
    if revs is None:
        v.owner = f"edited {mod.date()}{who}, but WordPress's revisions could not be read: an owner edit is not ruled out"
        return v
    if not revs:
        v.owner = f"edited {mod.date()}{who}, but WordPress keeps no revisions of this post: an owner edit is not ruled out"
        return v
    if len(revs) >= REVISIONS_PER_PAGE and all((day - r.at.date()).days <= EDIT_DAYS for r in revs):
        v.owner = f"{len(revs)}+ WordPress revisions within {EDIT_DAYS} days: not all checked"
        return v
    # a save that kept the modified date leaves a revision dated like the one before it: one change per time, read
    # from the newest revision of that time
    groups: list[list] = []
    for r in revs:
        if groups and groups[-1][-1].at == r.at:
            groups[-1].append(r)
        else:
            groups.append([r])
    recent = [i for i, g in enumerate(groups) if (day - g[0].at.date()).days <= EDIT_DAYS]
    v.revisions = len(recent)
    if recent and recent[0] == 0:
        v.owner = (f"the oldest WordPress revision kept ({groups[0][0].at:%Y-%m-%d}) is within {EDIT_DAYS} days: the "
                   f"revisions before it are not kept (trimmed), so an owner edit is not ruled out")
        return v
    if len(recent) > rv.MAX_TEXT_READS:
        v.owner = f"{len(recent)} WordPress revisions within {EDIT_DAYS} days: more than {rv.MAX_TEXT_READS} to read"
        return v
    # a modified date with no revision at its time: a save of a field WordPress keeps no revision of, or a text save
    # with revisions off. Only a field-only engine save, or the current text being the newest revision's, rules out
    # the second
    if not (by is not None and not by.revision) and not any(abs((g[0].at - mod).total_seconds()) <= rv.SAME_TIME_S for g in groups) \
            and not rv.same_as_newest(wp, kind, pid, groups[-1][-1]):
        v.owner = (f"edited {mod:%Y-%m-%d %H:%M} UTC with no WordPress revision at that time{who}, and the current text "
                   f"is not the newest revision's (or cannot be compared): edited by the owner?")
        return v
    change: dict[int, int | None] = {}
    for i in recent:
        new = rv.read_text(wp, kind, pid, groups[i][-1])
        old = rv.read_text(wp, kind, pid, groups[i - 1][-1])
        change[i] = rv.prose_change(old, new) if old is not None and new is not None else None
    pool, used, left = [s for s in saves if s.revision], [], []
    for i in sorted(recent, key=lambda i: (change[i] is None, change[i] or 0, -groups[i][0].at.timestamp())):
        t, words = groups[i][0].at, change[i] != 0
        cands = [s for s in pool if _near(s, t=t) and (not words or s.content or _exact(s, t))]
        if not cands:
            if words:
                left.append(i)
            continue
        m = min(cands, key=lambda s: (s.content and not words, s.at is None,
                                      abs((t - s.at).total_seconds()) if s.at else abs((s.day - t.date()).days), s.label()))
        pool.remove(m)
        used.append(m)
    v.explained = list(dict.fromkeys(([by.label()] if by else []) + [s.label() for s in used]))
    v.quiet = sum(1 for i in recent if change[i] == 0) + sum(1 for i in left if change[i] is not None)
    unknown = [i for i in left if change[i] is None]
    if unknown:
        t = groups[unknown[-1]][0].at
        v.owner = (f"a WordPress revision of {t:%Y-%m-%d %H:%M} UTC that no engine save explains, and its change to the "
                   f"text cannot be measured (its text could not be read): edited by the owner?")
        v.words = None
        return v
    v.words = sum(change[i] for i in left)
    if v.words >= PROSE_MIN_WORDS:
        when = ", ".join(f"{groups[i][0].at:%Y-%m-%d %H:%M}" for i in sorted(left))
        v.owner = (f"WordPress revisions ({when} UTC) that no engine save explains change {v.words} words of the "
                   f"post's prose ({PROSE_MIN_WORDS}+ is an edit): edited by the owner?")
    return v


def owner_edit(wp, kind: str, pid: int, state: dict, saves: set[Save], day: date) -> tuple[str, str]:
    """(why the post counts as edited by the owner within EDIT_DAYS or '', what explains its recent revisions:
    engine saves, and revisions that changed no prose). judge() decides."""
    v = judge(wp, kind, pid, state, saves, day)
    if v.owner:
        return v.owner, ""
    notes = list(v.explained)
    if v.quiet:
        notes.append(f"{v.quiet} revision{'s' if v.quiet != 1 else ''} without a prose edit"
                     + (f" ({v.words} prose words, under {PROSE_MIN_WORDS})" if v.words else ""))
    return "", "; ".join(notes)


# ---------------- stored revision reviews: what planning may know of a post's revisions ----------------

def _reviews_path(domain: str) -> Path:
    return store.data("prune", "revisions", f"{domain}.json")


def reviews(domain: str) -> dict:
    """data/prune/revisions/<domain>.json: {norm url: {"post_id", "kind", "modified_gmt", "checked", "owner_edit"
    (why, or ''), "explained", "revisions", "words"}}, the last revision judgement of each post (write-time checks and
    the review pass). Planning reads it; every write judges the post again from WordPress first."""
    got = store.read_json(_reviews_path(domain), {}) or {}
    return got if isinstance(got, dict) else {}


def record_review(domain: str, url: str, kind: str, pid, state: dict, why: str, explained: str, day: date) -> None:
    with store.LOCK:
        doc = reviews(domain)
        doc[norm_url(url)] = {"url": url, "post_id": pid, "kind": kind, "modified_gmt": str(state.get("modified_gmt") or ""),
                              "checked": str(day), "owner_edit": why, "explained": explained}
        store.write_json(_reviews_path(domain), doc)


def review_clears(rev: dict, url: str, d: date | None = None, t: datetime | None = None) -> Save | None:
    """The stored review that lets a recent modified date past planning: one of this post, of the same modified date
    (the exact UTC time when known, else the same day: never a neighbouring day's, which may be another save), that
    found no owner edit."""
    e = rev.get(norm_url(url)) if rev else None
    if not isinstance(e, dict) or e.get("owner_edit"):
        return None
    m = _utc(e.get("modified_gmt"))
    if m is None:
        return None
    if t is not None:
        if m != t:
            return None
    elif d is None or m.date() != d:
        return None
    return Save(m.date(), "revision check", f"no owner edit {e.get('checked')}", m)


def review_posts(site: Site, wp, urls: list[str], day: date, log=print, cap: int | None = None) -> dict:
    """Judge the revisions of these pages (each blocked only by the edit rule) and store the verdicts, at most `cap`
    (REVIEW_CAP) pages looked up per run (each a find and a state read; a page whose stored verdict is for its current
    modified date is not judged again, but counts). Read-only. Returns {"read", "cleared", "owner", "kept", "failed"}."""
    cap = REVIEW_CAP if cap is None else cap
    saves, _ = engine_saves(site.domain)
    have = reviews(site.domain)
    out = {"read": 0, "cleared": 0, "owner": 0, "kept": 0, "failed": 0}
    for url in sorted(urls, key=lambda u: norm_url(u) in have):     # pages never judged first
        if out["read"] + out["kept"] + out["failed"] >= cap:
            break
        try:
            post = wp.find(url)
            if not post:
                out["failed"] += 1
                continue
            state = _read_state(wp, post["kind"], post["id"])
            if not state:
                out["failed"] += 1
                continue
            old = have.get(norm_url(url)) or {}
            if old.get("modified_gmt") == str(state.get("modified_gmt") or "") and old.get("checked"):
                out["kept"] += 1
                continue
            out["read"] += 1
            why, explained = owner_edit(wp, post["kind"], post["id"], state, page_saves(saves, url, post["id"]), day)
        except Exception as exc:   # one page failing never stops the pass
            log(f"[{site.domain}] revision check {url}: {type(exc).__name__}: {str(exc)[:120]}")
            out["failed"] += 1
            continue
        record_review(site.domain, url, post["kind"], post["id"], state, why, explained, day)
        out["owner" if why else "cleared"] += 1
    return out


def _tally(c: Counter, key: str) -> bool:
    c[key] += 1
    return False


def protection(domain: str, day: date) -> tuple[dict[str, str], list[str], list[str]]:
    """v20 (C29.C): pages prune and consolidate never pick, from the siblings: ({norm_url: reason}, blockers, notes).
    The Index Engine's recovery work (its Bing / IndexNow submissions, edits and leases of the last 28 days,
    contracts/ownership.yaml) and ACE's commercial pages (data/evidence/urls.csv: a product box, Amazon clicks,
    estimated Amazon clicks or an ACE lease). Inside a run (coordination active) a source that cannot be read
    blocks the site: nobody could say which pages are safe. Without run coordination (tests, local views) they are
    a note; the engine's own crawl (affiliate links) is checked in select() either way.

    v23 review, either way: a page the owner un-noindexed through an approved prepared repair (any noindex-lift
    receipt but not_sent) is never picked, and an unreadable prepared receipt or a damaged write journal blocks the
    site (which keepers or lifts they hold is not known)."""
    from .. import coord, journal, ownership, prepared
    co = coord.active()
    lifted, bad = prepared.lift_held(domain)
    out: dict[str, str] = {u: "the owner lifted noindex here (approved prepared repair)" for u in lifted}
    blockers = [f"prepared repair receipt unreadable: {b}" for b in bad]
    if (damaged := journal.damage()):
        blockers.append(f"write journal damaged ({damaged}): merge keepers and earlier writes not known")
    if co is None:
        return out, blockers, ["sibling evidence not read (no run coordination): the Index Engine's recovery work and ACE's "
                               "commercial pages are not checked"]
    rec, why = ownership.recovering(domain, co, day)
    if rec is None:
        blockers.append(f"Index Engine recovery work not known: {why}")
    else:
        out.update({u: "Index Engine recovery work (its claims)" for u in rec})
    com, why = ownership.ace_commercial(domain, co)
    if com is None:
        blockers.append(f"affiliate value not known: {why}")
    else:
        out.update({u: "affiliate value (ACE evidence)" for u in com if u not in out})
    return out, blockers, []


def select(site: Site, day: date, audit_rows: dict, triage: dict, ev: dict, blocked: set, nav: set | None,
           ga4: bool = True, saves: dict | None = None, explained: Counter | None = None, rev: dict | None = None,
           edit_rule: bool = True, protect: dict | None = None) -> tuple[list[dict], Counter]:
    """The pages that meet every criterion, weakest first, and a count of why the others were left. `nav` None means
    the navigation was not read: every page is then left. `ga4` False leaves the GA4 check out (only to report how
    many pages wait for that data; never used for a write). `saves` (engine_saves) explain modified dates that are
    not the owner's; without it every edit counts. `rev` (reviews) clears a recent modified date whose post's
    revisions were judged to hold no owner edit at that date. `explained` counts, by engine (or "revision check"),
    the pages whose recent modified date a save or a review explained. `edit_rule` False leaves the edit check out
    (only to find the pages a revision review could clear; never used for a write)."""
    from .consolidate import active_keepers
    links_in = inlinks(audit_rows)
    picked, why = [], Counter()
    saves = saves or {}
    keepers = active_keepers(site.domain)     # a merge's keeper holds the merged posts' words: never noindexed
    for k, r in audit_rows.items():
        url = (r or {}).get("url") or ""
        if not url:
            continue
        nk = norm_url(url)
        e = page_evidence(url, ev)
        t = triage.get(nk) or {}
        words = r.get("words") if isinstance(r.get("words"), int) else None
        cls = t.get("triage_classification", "")
        pub, mod = _day(r.get("published")), _day(r.get("modified"))
        inl = max(int(r.get("inlinks") or 0), links_in.get(nk, 0))
        by = None
        if mod is not None and (day - mod).days <= EDIT_DAYS:
            by = explained_by(page_saves(saves, url, r.get("post_id")), d=mod) or review_clears(rev or {}, url, d=mod)
        if r.get("status") != 200:
            why["not answering 200"] += 1
        elif r.get("final_url") and norm_url(r["final_url"]) != nk:
            why["redirects elsewhere"] += 1
        elif r.get("kind") == "home" or path_key(url) == "/":
            why["homepage"] += 1
        elif TRUST.search(urlsplit(url).path or "/") or UTILITY_TYPES.search(urlsplit(url).path or "/"):
            why["trust or utility page"] += 1
        elif nk in keepers:
            why["keeper of a merge"] += 1
        elif nk in (protect or {}):            # v20 (C29.C): a sibling's recovery work or commercial page
            why[protect[nk]] += 1
        elif not isinstance(r.get("affiliate_links"), int):
            why["affiliate links not known (crawl)"] += 1
        elif r["affiliate_links"] > 0:
            why["affiliate links (commercial value)"] += 1
        elif str(t.get("noindex", "")).lower() in ("yes", "true", "1"):
            why["already noindex"] += 1
        elif pub is None:
            why["published date unknown"] += 1
        elif (day - pub).days <= MIN_AGE_DAYS:
            why[f"published within {MIN_AGE_DAYS} days"] += 1
        elif edit_rule and mod is not None and (day - mod).days <= EDIT_DAYS and by is None:
            why[f"edited within {EDIT_DAYS} days"] += 1
        elif by is not None and explained is not None and _tally(explained, by.who):
            pass   # never taken: counts the pages an engine save let past the edit check
        elif e["google_clicks"] > 0 or e["google_clicks_16m"] > 0:
            why["Google clicks in the stored history"] += 1
        elif e.get("google_impressions_window", e["google_impressions"]) >= MAX_IMPRESSIONS:
            why[f"{MAX_IMPRESSIONS}+ Google impressions"] += 1
        elif e["bing_clicks"] > 0:
            why["Bing clicks"] += 1
        elif ga4 and e["ga4_visits_90d"] > 0:
            why["GA4 visits in 90 days"] += 1
        elif e["ai_referrals"] > 0:
            why["AI referrals"] += 1
        elif e.get("inbound_links") is None:
            why["backlinks not known"] += 1
        elif e["inbound_links"] > 0:
            why["inbound links (Bing)"] += 1
        elif not ((words is not None and 0 < words < MAX_WORDS) or cls in THIN_CLASSES):
            why["not thin"] += 1
        elif inl > MAX_INLINKS:
            why[f"linked from {MAX_INLINKS}+ internal pages"] += 1
        elif nk in blocked:
            why["open refresh or decision"] += 1
        elif nav is None:
            why["navigation not read"] += 1
        elif nk in nav:
            why["in the navigation"] += 1
        else:
            if not ga4:
                e["ga4_visits_90d"] = "not available"
            picked.append({"url": url, "evidence": {**e, "words": words, "triage_class": cls or "", "published": str(pub),
                                                    "modified": str(mod) if mod else "",
                                                    "modified_by": by.label() if by else "", "internal_inlinks": inl}})
    picked.sort(key=lambda p: (p["evidence"]["google_impressions"], p["evidence"]["internal_inlinks"],
                               p["evidence"]["words"] or 0, p["url"]))
    return picked, why


def utility_pages(domain: str) -> list[str]:
    """URLs of the open index:utility_in_sitemap ask that are of a noindexable utility type."""
    if not any(a.get("key") == "index-utility_in_sitemap" for a in store.open_actions(domain)):
        return []
    rec = store.read_json(store.data("indexation", f"{domain}.json"), {}) or {}
    return [p["url"] for p in rec.get("pages") or [] if p.get("bucket") == "utility" and UTILITY_TYPES.search(urlsplit(p["url"]).path or "/")]


def triage_rows(domain: str) -> dict:
    import csv
    p = store.data("triage", f"{domain}.csv")
    if not p.exists():
        return {}
    with p.open(newline="", encoding="utf-8") as f:
        return {norm_url(r.get("url", "")): r for r in csv.DictReader(f)}


def plan(site: Site, day: date, nav_html: str | None = None, read_nav: bool = True) -> dict:
    """What prune would do on this site today, without writing: {"share", "blockers", "picks", "skipped", "utility",
    "engine_edits" ({"explained": {engine: pages whose recent modified date its save explained}, "not_read": [engines
    whose saves could not be read, so their edits counted as the owner's]}), "edit_review" (pages left only by the
    edit rule, every other check passed, the navigation included, and GA4 too unless only GA4 data is missing (v26: a page
    with GA4 visits could never be pruned, so its revisions are not read): a revision review may clear them, review_posts),
    and "waiting_for_ga4" (pages meeting every criterion but the GA4 one, when only GA4 data is missing)}."""
    share = index_share(site.domain)
    out = {"share": share, "blockers": [], "picks": [], "skipped": {}, "utility": utility_pages(site.domain)}
    if share is None:
        out["blockers"].append("no index share (data/indexation)")
        return out
    if share >= SHARE_MAX:
        out["blockers"].append(f"index share {share:.0%} is {SHARE_MAX:.0%} or more")
        return out
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    ev, blockers = load_evidence(site.domain, day)
    protect, more, notes_p = protection(site.domain, day)
    blockers = list(blockers) + more
    if notes_p:
        out["notes"] = notes_p
    tri, blocked = triage_rows(site.domain), blocked_urls(site.domain)
    saves, notes = engine_saves(site.domain)
    rev = reviews(site.domain)
    out["engine_edits"] = {"explained": {}, "not_read": notes}
    ga4_only = bool(blockers) and all(b.startswith(("no GA4", "GA4")) for b in blockers)
    # the homepage is read only when a page is left after every other check (and the data allows a pick or a report)
    loose, why = select(site, day, audit_rows, tri, ev, blocked, nav=set(), ga4=False, saves=saves,
                        explained=(explained := Counter()), rev=rev, protect=protect)
    out["engine_edits"]["explained"] = dict(explained)
    unruled, _ = select(site, day, audit_rows, tri, ev, blocked, nav=set(), ga4=not ga4_only, saves=saves, rev=rev,
                        edit_rule=False, protect=protect)
    nav: set | None = set()
    if (loose or unruled) and (not blockers or ga4_only):
        nav = nav_urls(site, nav_html) if read_nav else None
        if nav is None:
            blockers.append("homepage did not answer: navigation links not read")
            ga4_only = False
        else:
            loose, why = select(site, day, audit_rows, tri, ev, blocked, nav=nav, ga4=False, saves=saves, rev=rev, protect=protect)
            unruled, _ = select(site, day, audit_rows, tri, ev, blocked, nav=nav, ga4=not ga4_only, saves=saves, rev=rev,
                                edit_rule=False, protect=protect)
    # pages only the edit rule leaves, the navigation checked too: none when the navigation was not read or the site
    # is blocked for another reason than GA4 (nothing could be pruned there)
    have = {norm_url(p["url"]) for p in loose}
    out["edit_review"] = [p["url"] for p in unruled if norm_url(p["url"]) not in have] \
        if nav is not None and (not blockers or ga4_only) else []
    out["blockers"] = blockers
    if ga4_only:
        out["waiting_for_ga4"] = loose
    if blockers:   # why each page would be left, every check but GA4 (for the report; nothing is picked)
        out["skipped"] = {"site blocked": len(audit_rows), **{f"without GA4: {k}": v for k, v in why.items()}}
        return out
    out["picks"], why = select(site, day, audit_rows, tri, ev, blocked, nav=nav, saves=saves, rev=rev, protect=protect)
    out["skipped"] = dict(why)
    return out


# ---------------- writing ----------------

def _records_path(domain: str) -> Path:
    return store.data("prune", f"{domain}.json")


def records(domain: str) -> list[dict]:
    return store.read_json(_records_path(domain), []) or []


def _save_record(domain: str, rec: dict) -> None:
    with store.LOCK:
        rows = records(domain)
        for i, r in enumerate(rows):
            if r.get("id") == rec["id"]:
                rows[i] = rec
                break
        else:
            rows.append(rec)
        store.write_json(_records_path(domain), rows)


def written_today(domain: str, day: date) -> int:
    return sum(1 for r in records(domain) if r.get("date") == str(day) and r.get("result") in COUNTED)


def action_plan(site: Site, day: date, items: list[dict]) -> list[dict]:
    """The writes in the portfolio-growth-command-center action-plan format: noindex is destructive there, so each
    carries the owner's standing approval (the per-site auto_fix switch), P4, backup, rollback and the history review."""
    return [{"title": f"{KIND} on {i['url']}", "target": i["url"], "action_type": "noindex",
             "evidence": json.dumps(i["evidence"], sort_keys=True), "historical_review": True,
             "approval_required": True, "approval": f"owner: auto_fix {KIND} switched on for {site.domain}",
             "permission_level": "P4", "risk": "medium",
             "validation": "the live page serves a noindex robots meta after the save; otherwise the old value is put back",
             "backup": f"backups/{site.domain}/<post id>-{day}-{KIND}.json (the SEO plugin's robots field before the save)",
             "rollback": f"python -m aeo unprune {i['url']} --site {site.domain} (restores the backup's value)",
             "success_metric": "the site's indexed share and clicks per indexed page (indexation, impact)",
             "observation_window": "28 days"} for i in items]


def validate(actions: list[dict]) -> dict:
    """The skill's validator; anything but a clean answer blocks the writes (fail closed)."""
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "plan.json"
        f.write_text(json.dumps({"actions": actions}), encoding="utf-8")
        try:
            r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(VALIDATOR), str(f), "--json"],
                               capture_output=True, text=True, encoding="utf-8", timeout=120)
            return json.loads(r.stdout)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return {"status": "blocked", "errors": [f"validator did not run: {type(exc).__name__}"], "warnings": []}


def _noindex_value(plugin: str, prior):
    if plugin == "yoast":
        return "1", str(prior or "") == "1"
    cur = [str(x) for x in (prior or [])] if isinstance(prior, list) else []
    return [d for d in cur if d not in ("index", "noindex")] + ["noindex"], "noindex" in cur


def _norm(plugin: str, v):
    if plugin == "yoast":
        s = str(v if v is not None else "")
        return "" if s in YOAST_DEFAULT else s
    return sorted(str(x) for x in (v or [])) if isinstance(v, list) or not v else [str(v)]


def _same(plugin: str, got, want) -> bool:
    """Equal settings: Yoast's unset and "0" are one (it deletes a value equal to its default); Rank Math's lists in
    any order."""
    return _norm(plugin, got) == _norm(plugin, want)


def _unknown_directives(plugin: str, v) -> list[str]:
    """Rank Math directives the helper's sanitizer would drop on a save (and so on a revert): such a field is left alone."""
    if plugin != "rankmath":
        return []
    return [x for x in _norm(plugin, v) if x not in RANKMATH_KNOWN]


def _engine_origin(domain: str, url: str, plugin: str) -> dict | None:
    """The latest engine record for this address whose `before` is not itself a noindex: when the field says noindex
    today because of the engine's own earlier save (a run stopped mid-way, a failed revert), that `before` is the
    owner's value to carry forward."""
    for r in reversed(records(domain)):
        if norm_url(r.get("url", "")) == norm_url(url) and "before" in r and r.get("seo_plugin") == plugin \
                and r.get("result") in ("saving", "interrupted", "noindexed", "revert_failed", "already") \
                and not _noindex_value(plugin, r.get("before"))[1]:
            return r
        if norm_url(r.get("url", "")) == norm_url(url) and r.get("result") in ("reverted", "unpruned"):
            return None   # put back since: a noindex now is not the engine's
    return None


def _robots_helper(wp) -> tuple[str, str]:
    """(seo plugin, "") when the helper can write the robots field here, else ("", why)."""
    h = wp.helper() if hasattr(wp, "helper") else {}
    if not h:
        return "", "needs helper (not installed or not answering)"
    if int(h.get("version") or 0) < HELPER_MIN_VERSION:
        return "", f"needs helper version {HELPER_MIN_VERSION} (answers {h.get('version')}): run `aeo helper`"
    plugin = h.get("seo_plugin")
    if plugin not in ROBOTS_KEYS:
        return "", "needs Yoast or Rank Math (the helper reports none)"
    return plugin, ""


def _read_state(wp, kind: str, pid: int) -> dict | None:
    resp = wp.session.get(f"{wp.base}/{kind}/{pid}", params={"context": "edit", "_fields": "id,date_gmt,modified_gmt,status,link,meta"},
                          timeout=40)
    if resp.status_code in (401, 403, 404):
        return None
    resp.raise_for_status()
    return resp.json() or None


def _write_meta(wp, kind: str, pid: int, key: str, value, url: str | None = None, expect_before: dict | None = None) -> dict:
    """The robots field through the helper, under the page's shared write lock (scope indexing) and the write journal
    (aeo/wp.py mutate, C29.A); enforce mode refuses with wp.LockRefused and nothing is written."""
    from ..wp import answered, mutate, status_of
    from ..sharedlocks import ROBOTS

    def send():
        return answered(wp.session.post(f"{wp.base}/{kind}/{pid}", params={"context": "edit", "_fields": "id,meta,modified_gmt"},
                                        json={"meta": {key: value}, "aeo_keep_modified": True}, timeout=60)).json() or {}

    def reconcile():      # the answer was lost: does the field hold the value now?
        now = _read_state(wp, kind, pid) or {}
        meta = now.get("meta") if isinstance(now.get("meta"), dict) else {}
        plugin = next((p for p, k in ROBOTS_KEYS.items() if k == key), "")
        return ("done", now) if key in meta and _same(plugin, meta[key], value) else ("unknown", None)
    def pre():
        from ..wp import WriteConflict
        meta = (_read_state(wp, kind, pid) or {}).get("meta") or {}
        plugin = next((p for p, k in ROBOTS_KEYS.items() if k == key), "")
        if key not in meta or not _same(plugin, meta[key], expect_before["value"]):
            raise WriteConflict("Robots field changed since approval")
        return None

    try:
        from .. import journal
        return mutate(wp, "robots", kind, pid, ROBOTS, send, url=url, reconcile=reconcile,
                      **({"pre": pre} if expect_before is not None else {}),
                      what={key: str(value)},
                      check={"settle_by": "meta", "expect_keys": [key], "expect": journal.expect_hash({key: value})})      # noindex and its undo are two changes: two op ids (v21 review)
    except requests.HTTPError as exc:
        if status_of(exc) in (400, 401, 403, 404):
            return {"error": f"HTTP {status_of(exc)}"}
        raise


def _live(url: str) -> tuple[bool | None, str]:
    """live_noindex that never raises: an error is "could not be read", which reverts."""
    try:
        return live_noindex(url)
    except Exception as exc:
        return None, f"re-check failed: {type(exc).__name__}"


def live_noindex(url: str) -> tuple[bool | None, str]:
    """Does the live page serve a noindex robots meta (or X-Robots-Tag)? None when it could not be read."""
    import secrets
    from ..http import fetch, is_challenge
    from ..page import parse
    sep = "&" if "?" in url else "?"
    f = fetch(f"{url}{sep}aeo_nc={secrets.token_hex(6)}", tries=2, timeout=30)
    if f.status != 200 or is_challenge(f.status, f.headers, f.text):
        return None, f"HTTP {f.status or f.error}"
    return parse(url, f.text, f.status, f.headers).noindex, "HTTP 200"


def _when_old(v, days: int, day: date) -> bool:
    d = _day((v or "")[:10])
    return d is not None and (day - d).days > days


def noindex_one(ctx: Ctx, site: Site, wp, plugin: str, item: dict, why: str) -> dict:
    """Set noindex on one page: re-read WordPress's dates and field, back up, write, re-check live, revert on failure."""
    url, day = item["url"], ctx.day
    rec = {"id": f"{KIND}-{norm_url(url)}-{day}", "date": str(day), "url": url, "why": why, "fix": KIND,
           "evidence": item.get("evidence") or {}, "backlinks": (item.get("evidence") or {}).get("backlinks") or BACKLINKS_UNKNOWN,
           "result": "planned"}
    from .. import prepared
    lifted, bad = prepared.lift_held(site.domain)
    if norm_url(url) in lifted:     # v23 review: the owner's approved lift is never undone by prune
        return {**rec, "result": "skipped", "detail": "the owner lifted noindex here through an approved prepared repair"}
    if bad:
        return {**rec, "result": "skipped", "detail": f"a prepared repair receipt cannot be read: {bad[0]}"}
    post = wp.find(url)
    if not post:
        return {**rec, "result": "skipped", "detail": "no published post or page at this address"}
    kind, pid = post["kind"], post["id"]
    if why == "utility" and kind != "pages":
        return {**rec, "result": "skipped", "detail": "not a WordPress page"}
    state = _read_state(wp, kind, pid)
    key = ROBOTS_KEYS[plugin]
    if not state or state.get("status") != "publish":
        return {**rec, "result": "skipped", "detail": "not published, or not readable with this login"}
    if norm_url(state.get("link") or "") != norm_url(url):
        return {**rec, "result": "skipped", "detail": f"WordPress serves this post at {state.get('link')}"}
    if why == "prune" and not _when_old(state.get("date_gmt"), MIN_AGE_DAYS, day):
        return {**rec, "result": "skipped", "detail": f"WordPress says published {str(state.get('date_gmt'))[:10]}"}
    if why == "prune":
        saves, _ = engine_saves(site.domain)
        edited, engine = owner_edit(wp, kind, pid, state, page_saves(saves, url, pid), day)
        record_review(site.domain, url, kind, pid, state, edited, engine, day)
        if edited:
            return {**rec, "result": "skipped", "detail": edited}
        if engine:
            rec["edits_by_engines"] = engine
    meta = state.get("meta")
    if not isinstance(meta, dict) or key not in meta:
        return {**rec, "result": "skipped", "detail": f"the helper does not expose {key} here (needs helper)"}
    prior = meta.get(key)
    new, already = _noindex_value(plugin, prior)
    rec.update(post_id=pid, kind=kind, seo_plugin=plugin, key=key, before=prior, after=new,
               published=str(state.get("date_gmt"))[:10], modified_before=state.get("modified_gmt"))
    if already:
        origin = _engine_origin(site.domain, url, plugin)
        if origin is not None and _same(plugin, prior, origin.get("after")):
            # the noindex is the engine's own earlier save: keep the owner's value from before it, so unprune restores that
            rec.update(before=origin.get("before"), engine_noindex=True, backup=origin.get("backup"),
                       detail=f"the field says noindex from the engine's save of {origin.get('date')} (before: {origin.get('before')!r})")
        else:
            rec["detail"] = "the field already says noindex"
        rec["result"] = "already"
        _save_record(site.domain, rec)
        return rec
    unknown = _unknown_directives(plugin, prior)
    if unknown:
        return {**rec, "result": "skipped", "detail": f"the robots field holds {unknown}: the helper would drop them; left alone"}
    backup = store.path("backups", site.domain, f"{pid}-{day}-{KIND}.json")
    if not backup.exists():
        store.write_json(backup, {"post_id": pid, "kind": kind, "url": url, "key": key, "value": prior, "seo_plugin": plugin})
    rec["backup"] = str(backup.relative_to(store.path())).replace("\\", "/")
    rec["result"] = "saving"
    _save_record(site.domain, rec)          # on file before the write: a crash still counts against the cap
    try:
        try:
            got = _write_meta(wp, kind, pid, key, new, url=url)
        except (WriteConflict, JournalError) as exc:   # v20 (C29.A): the shared lock, the owner's limits or a journal
            # line that could not be stored: nothing was sent, nothing to undo
            rec.update(result="skipped", detail=f"not written: {str(exc)[:200]}")
            return rec
        except Exception as exc:
            got = {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
        ok_write = not got.get("error") and _same(plugin, (got.get("meta") or {}).get(key), new)
        rec["modified_after"] = got.get("modified_gmt")
        if ok_write and rec["modified_after"] and rec["modified_before"] and rec["modified_after"] != rec["modified_before"]:
            rec["date_moved"] = True
        live, how = _live(url) if ok_write else (None, got.get("error") or "the answer did not show the value")
        if ok_write and not live:   # a page cache may still hold the old copy for a moment: one more look
            _sleep(RECHECK_WAIT_S)
            live, how = _live(url)
        rec["recheck"] = how
        if ok_write and live:
            rec["result"] = "noindexed"
            return rec
        # anything but a confirmed noindex: put the old value back
        rec["revert"] = _revert(wp, plugin, kind, pid, key, prior)
        rec["result"] = "reverted" if rec["revert"] == "restored" else "revert_failed"
        rec["detail"] = "the live page did not serve noindex after the save" if ok_write else f"the save failed ({how})"
    finally:
        if rec["result"] == "saving":   # stopped between the save and its check (a cancelled job): the next run settles it
            rec["detail"] = "stopped between the save and the live check: the next run checks the field and the page"
        _save_record(site.domain, rec)
    if rec["result"] == "revert_failed":
        _revert_failed_action(site, url, prior, rec, day)
    return rec


def _revert_failed_action(site: Site, url: str, prior, rec: dict, day: date) -> None:
    store.add_action(site.domain, f"put the robots field of {urlsplit(url).path} back to {prior!r}: the engine's revert failed",
                     f"fix:{KIND}", "owner", link=url, evidence=f"backup {rec.get('backup')}", when=day)


def _revert(wp, plugin: str, kind: str, pid: int, key: str, prior) -> str:
    empty = _same(plugin, prior, None)
    try:
        with restoring():
            got = _write_meta(wp, kind, pid, key, None if empty else prior)
    except Exception as exc:
        return f"failed: {type(exc).__name__}"
    if got.get("error"):
        return f"failed: {got['error']}"
    now = (got.get("meta") or {}).get(key)
    return "restored" if _same(plugin, now, prior) else f"failed: field now {now!r}"


def _prior_value(domain: str, rec: dict):
    """The value before the engine's save: the record's, else its backup's (KeyError when neither holds it)."""
    if "before" in rec:
        return rec["before"]
    b = store.read_json(store.path(*str(rec.get("backup") or "").split("/")), None) if rec.get("backup") else None
    if isinstance(b, dict) and "value" in b:
        return b["value"]
    raise KeyError("no prior value on record or in a backup")


def reconcile(ctx: Ctx, site: Site, wp, apply: bool = True) -> dict:
    """Settle every record a stopped run left "saving": read the live field; the engine's value with a live noindex
    is "noindexed", the engine's value without one is put back, the old value means the save never landed
    ("interrupted"), anything else was changed by someone else and is left alone ("interrupted", owner action).
    Returns {"settled": n, "open": n}: open ones (field or page unreadable) stop new writes this run."""
    out = {"settled": 0, "open": 0}
    for rec in [r for r in records(site.domain) if r.get("result") == "saving"]:
        url, plugin, key = rec["url"], rec.get("seo_plugin"), rec.get("key")
        try:
            state = _read_state(wp, rec["kind"], rec["post_id"])
            prior = _prior_value(site.domain, rec)
        except Exception as exc:
            ctx.log(f"[{site.domain}] prune: could not settle {url}: {type(exc).__name__}")
            out["open"] += 1
            continue
        field = (state or {}).get("meta") if state else None
        if not isinstance(field, dict) or key not in field:
            out["open"] += 1
            continue
        now = field.get(key)
        rec = {**rec, "settled": str(ctx.day)}
        if _same(plugin, now, rec.get("after")):
            live, how = _live(url)
            if live:
                rec.update(result="noindexed", recheck=f"{how} (settled after a stopped run)")
            elif not apply:
                out["open"] += 1
                continue
            else:
                rec["recheck"] = how
                rec["revert"] = _revert(wp, plugin, rec["kind"], rec["post_id"], key, prior)
                rec["result"] = "reverted" if rec["revert"] == "restored" else "revert_failed"
                rec["detail"] = "after a stopped run the live page did not serve noindex: put back"
                if rec["result"] == "revert_failed":
                    _revert_failed_action(site, url, prior, rec, ctx.day)
        elif _same(plugin, now, prior):
            rec.update(result="interrupted", detail="the run stopped before the save landed: nothing changed")
        else:
            rec.update(result="interrupted", detail=f"after a stopped run the field holds {now!r}, neither the old nor the "
                                                    f"engine's value: left alone")
            store.add_action(site.domain, f"check the robots field of {urlsplit(url).path}: it holds {now!r} after a stopped "
                             f"prune run (before: {prior!r})", f"fix:{KIND}", "owner", link=url,
                             evidence=f"backup {rec.get('backup')}", when=ctx.day)
        _save_record(site.domain, rec)
        out["settled"] += 1
    return out


def run(ctx: Ctx, site: Site, apply: bool = False) -> dict:
    day = ctx.day
    enabled = KIND in ctx.cfg.fixes_for(site)
    if not site.wordpress:
        return {"planned": 0, "reason": "not WordPress"}
    from ..wp import auth_for, WordPress
    wp = None
    settle = {"settled": 0, "open": 0}
    if apply and any(r.get("result") == "saving" for r in records(site.domain)):
        # a stopped run's save first, before anything new (and whether or not the switch is still on)
        if auth_for(site.domain):
            wp = WordPress(site.domain)
            settle = reconcile(ctx, site, wp, apply=site.domain not in control.settings()["paused"])
        else:
            settle["open"] = sum(1 for r in records(site.domain) if r.get("result") == "saving")
    p = plan(site, day, read_nav=True)
    from .. import allocation
    # a report-only site (prune_noindex off) writes nothing, so its revisions are not read: two WordPress reads a page
    # (efficientgptprompts' 12 pages took 64 s of the 2026-12-09 morning) would only refine a count. v26 (C37.C): nor
    # on a day no write slot is free for prune (C36.A): the pages stay left by the edit rule (fail closed)
    review_wait = (allocation.gate(site.domain, KIND, day)
                   if enabled and p.get("edit_review") and auth_for(site.domain) else "")
    if review_wait:
        p["revision_review_wait"] = review_wait
    elif enabled and p.get("edit_review") and auth_for(site.domain) and site.domain not in control.settings()["paused"]:
        # read-only: the revisions of the pages only the edit rule leaves; a cleared one is planned again
        wp = wp or WordPress(site.domain)
        rv_out = review_posts(site, wp, p["edit_review"], day, log=ctx.log)
        if rv_out["cleared"]:
            p = plan(site, day, read_nav=True)
        p["revision_review"] = rv_out
    picks = p["picks"]
    out = {"share": p["share"], "planned": len(picks), "utility": len(p["utility"]), "applied": 0,
           "blockers": p["blockers"], "skipped": p["skipped"]}
    if settle["settled"] or settle["open"]:
        out["settled"], out["unsettled"] = settle["settled"], settle["open"]
    if p.get("waiting_for_ga4"):
        out["waiting_for_ga4"] = len(p["waiting_for_ga4"])
    if p.get("edit_review"):
        out["edit_review"] = len(p["edit_review"])
    if p.get("revision_review"):
        out["revision_review"] = p["revision_review"]
    if p.get("revision_review_wait"):
        out["revision_review_wait"] = p["revision_review_wait"]
    store.write_json(store.data("prune", "plans", f"{site.domain}.json"),
                     {"date": str(day), **{k: v for k, v in p.items() if k != "picks"}, "picks": picks})
    items = [dict(i, why="prune") for i in picks] + [{"url": u, "why": "utility", "evidence": {"utility_page": True}}
                                                    for u in p["utility"]]
    if not items:
        return out
    reason = ""
    if settle["open"]:
        reason = f"{settle['open']} save(s) of a stopped run not settled yet (field or page unreadable): no new writes"
    elif not enabled:
        reason = f"{KIND} is not switched on for this site (report only)"
    elif not apply:
        reason = "dry run"
    elif not auth_for(site.domain):
        reason = f"no WP_AUTH_{re.sub(r'[^A-Za-z0-9]', '_', site.domain).upper()} secret"
    elif site.domain in control.settings()["paused"]:
        reason = "site paused"
    else:
        from . import updates
        held, why = updates.evaluation_hold(day, site.domain)
        if held:
            reason = f"Google update hold: {why}"
    if reason:
        out["reason"] = reason
        return out
    recs = records(site.domain)
    done_before = {norm_url(r["url"]) for r in recs if r.get("result") in ("noindexed", "already", "unpruned")}
    # a page written today, reverted in the last RETRY_DAYS, or put back by the owner is not tried again
    recent = {norm_url(r["url"]) for r in recs if r.get("result") in WRITTEN
              and str(r.get("date", "")) >= str(day - timedelta(days=RETRY_DAYS))}
    items = [i for i in items if norm_url(i["url"]) not in done_before | recent]
    left = CAP_PER_DAY - written_today(site.domain, day)
    if left <= 0:
        out["reason"] = f"daily cap of {CAP_PER_DAY} reached"
        return out
    wp = wp or WordPress(site.domain)
    plugin, why = _robots_helper(wp)
    if not plugin:
        out["reason"] = why
        ctx.log(f"[{site.domain}] prune: {len(items)} pages qualify; {why}")
        return out
    check = validate(action_plan(site, day, items))
    if check.get("status") == "blocked":
        out["reason"] = "blocked by the action-plan safety check: " + "; ".join(check.get("errors", []))[:300]
        return out
    results = []
    from .. import allocation
    for item in items:
        if left <= 0:
            break
        if site.domain in control.settings()["paused"]:
            break
        if wait := allocation.gate(site.domain, KIND, day):     # v25 (C36.A/B): budget and slots before the write
            out["reason"] = wait
            break
        try:
            rec = noindex_one(ctx, site, wp, plugin, item, item["why"])
        except Exception as exc:   # one page failing never stops the rest; a write that may have landed counts
            rec = {"url": item["url"], "result": "failed", "detail": f"{type(exc).__name__}: {str(exc)[:160]}"}
            ctx.log(f"[{site.domain}] prune {item['url']}: {rec['detail']}")
        results.append(rec)
        if rec.get("result") in WRITTEN or rec.get("result") == "failed":
            left -= 1
            allocation.spend(site.domain, KIND, day, url=item["url"])
        if rec.get("date_moved"):
            ctx.log(f"[{site.domain}] prune: the save moved {item['url']}'s modified date; no more prune writes this run")
            break
    out["applied"] = sum(1 for r in results if r.get("result") == "noindexed")
    out["reverted"] = sum(1 for r in results if r.get("result") in ("reverted", "revert_failed"))
    out["results"] = [{k: r.get(k) for k in ("url", "result", "detail")} for r in results]
    _resolve_utility(site, day, p["utility"])
    lines = ["*Do next*", f"1. owner: glance at the {out['applied']} noindexed pages in data/prune/{site.domain}.json; "
             f"`python -m aeo unprune <url> --site {site.domain}` puts one back" if out["applied"] else
             "1. nothing to do", f"*Prune — {store.fmt_short(day)}* · index share {p['share']:.0%} · "
             f"{out['applied']} noindexed, {out['reverted']} reverted, {len(picks)} qualified"]
    lines += [f"{r['result']}: {urlsplit(r['url']).path}" for r in results[:8]]
    publish(ctx, "prune", site, lines)
    store.log_run("prune", site.domain, f"{out['applied']} noindexed, {out['reverted']} reverted of {len(items)}", day)
    return out


def _resolve_utility(site: Site, day: date, urls: list[str]) -> None:
    """The utility ask: note what the engine noindexed; close it once every utility URL it lists is handled."""
    if not urls:
        return
    done = {norm_url(r["url"]) for r in records(site.domain) if r.get("why") == "utility" and r.get("result") in ("noindexed", "already")}
    handled = [u for u in urls if norm_url(u) in done]
    rec = store.read_json(store.data("indexation", f"{site.domain}.json"), {}) or {}
    rest = [p["url"] for p in rec.get("pages") or [] if p.get("bucket") == "utility" and norm_url(p["url"]) not in done]
    for a in store.open_actions(site.domain):
        if a.get("key") != "index-utility_in_sitemap" or not handled:
            continue
        note = f"prune noindexed {len(handled)} utility pages ({', '.join(urlsplit(u).path for u in handled[:4])})"
        if not rest:
            store.close_action(a["id"], day, note)
            continue
        head = str(a.get("evidence", "")).split(" · prune noindexed")[0]
        text = f"{head} · {note}; left for the owner: {', '.join(urlsplit(u).path for u in rest[:4])}".strip(" ·")
        if text != a.get("evidence"):
            store.update_action(a["id"], evidence=text)


@_lock_undo   # v20 review: an owner undo goes ahead without a reachable lock store (never over another engine's lock)
def revert_page(ctx: Ctx, site: Site, url: str, apply: bool = True) -> dict:
    """Put the robots field of a pruned page back to the value its record holds (owner-dispatched: `aeo unprune`)."""
    from ..wp import WordPress
    rec = next((r for r in reversed(records(site.domain)) if norm_url(r.get("url", "")) == norm_url(url)
                and (r.get("result") in ("noindexed", "revert_failed", "saving")
                     or (r.get("result") == "already" and r.get("engine_noindex")))), None)
    if rec is None:
        return {"url": url, "result": "absent", "detail": "no noindex by the engine on record for this address"}
    try:
        prior = _prior_value(site.domain, rec)
    except KeyError as exc:
        return {"url": url, "result": "refused", "detail": str(exc)}
    if not apply:
        return {"url": url, "result": "planned", "before": prior}
    wp = WordPress(site.domain)
    plugin, key = rec["seo_plugin"], rec["key"]
    try:
        state = _read_state(wp, rec["kind"], rec["post_id"])
    except Exception as exc:
        return {"url": url, "result": "refused", "detail": f"the field could not be read ({type(exc).__name__}): nothing changed"}
    field = (state or {}).get("meta")
    if not isinstance(field, dict) or key not in field:
        return {"url": url, "result": "refused", "detail": f"{key} could not be read for post {rec['post_id']}: nothing changed"}
    now = field.get(key)
    if _same(plugin, now, prior):
        res = "restored"   # the save never landed, or it was put back already: nothing to write
    elif not _same(plugin, now, rec.get("after")):
        return {"url": url, "result": "refused",
                "detail": f"the field now holds {now!r}, not the engine's {rec.get('after')!r}: changed by someone else, left as is"}
    else:
        res = _revert(wp, plugin, rec["kind"], rec["post_id"], key, prior)
    # same record and date: the cap count of the day of the save stays as it was (COUNTED includes "unpruned")
    rec = {**rec, "result": "unpruned" if res == "restored" else "revert_failed", "unpruned": str(ctx.day), "revert": res}
    _save_record(site.domain, rec)
    return {"url": url, "result": rec["result"], "detail": res}
