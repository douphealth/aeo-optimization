"""Search and analytics data: Google Search Console, Bing Webmaster and GA4 (AI referrals).

Sources, first that works wins:
 1. The official APIs, with the same secrets as the portfolio's other engines:
    GSC_SERVICE_ACCOUNT_JSON (Search Console + GA4, read-only) and BING_API_KEY.
 2. `search_data_repo` in sites.yaml: a repository that already publishes these CSVs
    (data/gsc|bing|ga4/<domain>/...), e.g. douphealth/amazon-optimization. Read-only, no secret.

Everything lands in data/search/<domain>/ as CSV plus meta.json saying where it came from. The API also
writes (docs/engine-contracts.md, C2): gsc_page_daily.csv (date x page, 120 days, fetched incrementally),
gsc_brand_daily.csv (Google's branded/non-branded split, eligible properties only), ga4_affiliate.csv
(affiliate link clicks per page, 28 days) and ga4_revenue.json (sessions and revenue per default channel group,
plus click/purchase/ad events, for exactly the Search Console window; aeo/modules/revenue.py reads it).
AI referrals count GA4's AI Assistant channel as well as known sources.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import inspect as inspect_mod
import threading
import time
import zlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import requests

from . import coord, store
from .page import is_affiliate
from .config import Config, Site, norm_url

AI_SOURCES = re.compile(r"(chatgpt\.com|chat\.openai\.com|openai|perplexity|claude\.ai|anthropic|gemini\.google|bard\.google|copilot\.microsoft|bing\.com/chat|you\.com|phind|mistral|grok|deepseek|meta\.ai)", re.I)
GA4_AI_REGEX = r"chatgpt\.com|chat\.openai\.com|perplexity|claude\.ai|gemini\.google\.com|copilot\.microsoft\.com|you\.com|phind\.com|mistral\.ai|grok\.com|deepseek|meta\.ai"
# GA4's default channel for ChatGPT, Gemini, Copilot, Grok and similar referrers; it leaves Google's AI Overviews and
# AI Mode in Organic Search (https://support.google.com/analytics/answer/9756891). Counted next to the source regex.
GA4_AI_CHANNEL = "AI Assistant"
SC = "https://www.googleapis.com/auth/webmasters.readonly"
GA = "https://www.googleapis.com/auth/analytics.readonly"
LAG = 3
CANARY_SIBLING_DAYS = 7      # a canary or sitemap leaver a sibling inspected this recently is not inspected again (v17)
PAGE_DAILY_DAYS = 120        # date x page rows kept (gsc_page_daily.csv)
REFETCH_DAYS = 3             # the newest days are re-fetched until Google's numbers for them settle
BRAND_FROM = date(2026, 2, 21)   # first day of Google's branded/non-branded classification
BRAND_DAYS = 480             # Search Console keeps 16 months
BRAND_RETRY_DAYS = 7         # a property Google does not classify is asked again after a week, not daily
GA4_PAGE = 100000


def is_ai_row(row: dict) -> bool:
    """A GA4 row from an AI assistant: GA4's own AI Assistant channel, or a known AI source."""
    return (row.get("channel") or "").strip() == GA4_AI_CHANNEL or bool(AI_SOURCES.search(row.get("source") or ""))


def folder(domain: str) -> Path:
    return store.data("search", domain)


# ---------------- GA4 entries of properties sites.yaml still configures ----------------

GA4_API_KEYS = ("ga4", "ga4_affiliate", "ga4_revenue")   # single-property entries an API pull writes
_CONFIGURED: dict = {}


def configured_ga4(domain: str) -> list[str] | None:
    """The GA4 property ids sites.yaml configures for the site now, as strings; None when sites.yaml cannot be read
    or does not list the site (nothing is filtered then). Parsed once per change of the file's contents (the
    contents, not the modified time: two writes within the clock's resolution share a time)."""
    p = store.path("sites.yaml")
    try:
        key = (str(p.resolve()), p.read_bytes())
    except OSError:
        return None
    if _CONFIGURED.get("key") != key:
        try:
            from .config import load
            definitions = load(p).sites
            sites = {s.domain: [str(x) for x in s.ga4_properties] for s in definitions}
            modes = {s.domain: s.ga4_streams for s in definitions}
        except Exception:
            sites, modes = None, {}
        _CONFIGURED.clear()
        _CONFIGURED.update(key=key, sites=sites, modes=modes)
    sites = _CONFIGURED.get("sites")
    return None if sites is None else sites.get(domain)


def configured_ga4_mode(domain: str) -> str | None:
    """The configured stream policy, not the policy of an older measurement."""
    return (_CONFIGURED.get("modes") or {}).get(domain) if configured_ga4(domain) is not None else None


def current_meta(domain: str, meta: dict, props: list[str] | None = None) -> dict:
    """meta.json as the properties configured now see it (`props`, default configured_ga4): a property removed from
    sites.yaml leaves no trace a reader acts on. `ga4_properties` keeps only configured ids; `ga4_stream` its
    configured ones (dropped when none is left); an API entry of `ga4`, `ga4_affiliate` or `ga4_revenue` read from a
    property no longer configured is dropped (the next pull writes it again from a configured one); `ga4_pages_90d`
    keeps the configured ids in `properties`, `failed`, `forbidden` and `thresholded`, lists a configured property no
    pull asked yet in `not_asked` (and in `failed`), and is `complete` only when every configured property was read
    and none failed; with no property configured it is dropped. A sibling's copy (source github:...) is left as is.
    Returns a new dict; the input is not changed."""
    props = configured_ga4(domain) if props is None else props
    if props is None or not isinstance(meta, dict):
        return meta
    keep = [str(p) for p in props]
    out = dict(meta)
    pm = out.get("ga4_properties")
    if isinstance(pm, dict):
        out["ga4_properties"] = {k: v for k, v in pm.items() if str(k) in keep}
        if not out["ga4_properties"]:
            out.pop("ga4_properties")
    st = out.get("ga4_stream")
    if isinstance(st, dict):
        ps = [p for p in st.get("properties") or [] if str(p) in keep]
        if ps:
            out["ga4_stream"] = {**st, "properties": ps}
        else:
            out.pop("ga4_stream")
    for k in GA4_API_KEYS:
        e = out.get(k)
        if isinstance(e, dict) and e.get("source") == "api":
            if str(e.get("property") or "") not in keep:
                out.pop(k)
            elif isinstance(e.get("properties"), list):
                out[k] = {**e, "properties": [p for p in e["properties"] if str(p) in keep]}
    g = out.get("ga4_pages_90d")
    if isinstance(g, dict) and str(g.get("source", "api")) == "api":
        if not keep:
            out.pop("ga4_pages_90d")
        else:
            pick = lambda name: [str(p) for p in g.get(name) or [] if str(p) in keep]
            read, failed = pick("properties"), pick("failed")
            not_asked = [p for p in keep if p not in read and p not in failed]
            out["ga4_pages_90d"] = {**g, "properties": read, "failed": failed + not_asked, "forbidden": pick("forbidden"),
                                    "thresholded": pick("thresholded"), "not_asked": not_asked,
                                    "complete": bool(read) and not failed and not not_asked}
    return out


def read_meta(domain: str) -> dict:
    """data/search/<domain>/meta.json for readers: current_meta of the stored file."""
    return current_meta(domain, store.read_json(folder(domain) / "meta.json", {}) or {})


def _ga4_ids(meta: dict) -> set[str]:
    g = meta.get("ga4_pages_90d") if isinstance(meta.get("ga4_pages_90d"), dict) else {}
    ids = {str(k) for k in (meta.get("ga4_properties") or {})} | {str(x) for x in (g.get("properties") or []) + (g.get("failed") or [])}
    ids |= {str((meta.get(k) or {}).get("property") or "") for k in GA4_API_KEYS if (meta.get(k) or {}).get("source") == "api"}
    return ids - {""}


def drop_stale_ga4(domain: str, props: list[str]) -> list[str]:
    """Rewrite meta.json without the GA4 entries of properties sites.yaml no longer configures (current_meta), at
    the start of every GA4 pull. Returns the dropped property ids."""
    p = folder(domain) / "meta.json"
    with store.LOCK:
        meta = store.read_json(p, {}) or {}
        new = current_meta(domain, meta, props)
        if new == meta:
            return []
        store.write_json(p, new)
    return sorted(_ga4_ids(meta) - {str(x) for x in props})


def _write_csv(p: Path, fields: list[str], rows: list[dict]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def _read_csv(p: Path) -> list[dict]:
    if not p.exists():
        return []
    with p.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------- Google auth ----------------

def google_info() -> dict | None:
    raw = os.environ.get("GSC_SERVICE_ACCOUNT_JSON", "").strip()
    if raw:
        return json.loads(raw)
    p = os.environ.get("GSC_SERVICE_ACCOUNT_FILE", "").strip()
    return json.loads(Path(p).read_text()) if p and Path(p).exists() else None


def google_session(*scopes: str):
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account
    creds = service_account.Credentials.from_service_account_info(google_info(), scopes=list(scopes))
    return AuthorizedSession(creds)


# ---------------- Search Console ----------------

def _gsc_query(sess, prop: str, body: dict) -> list[dict]:
    url = f"https://www.googleapis.com/webmasters/v3/sites/{quote(prop, safe='')}/searchAnalytics/query"
    rows, start = [], 0
    while True:
        r = sess.post(url, json={**body, "rowLimit": 25000, "startRow": start}, timeout=120)
        r.raise_for_status()
        batch = r.json().get("rows", [])
        rows += batch
        if len(batch) < 25000:
            return rows
        start += 25000


def gsc_property(sess, site: Site) -> str | None:
    """The site's Search Console property among those the account can read. v22 (C32.D): the list is read once per
    session (kept on the session object), not once per site and step: a pull asked it three times per site."""
    have = getattr(sess, "_aeo_properties", None)
    if have is None:
        r = sess.get("https://www.googleapis.com/webmasters/v3/sites", timeout=60)
        r.raise_for_status()
        have = [e["siteUrl"] for e in r.json().get("siteEntry", []) if e.get("permissionLevel") != "siteUnverifiedUser"]
        try:
            sess._aeo_properties = have
        except AttributeError:      # a session that takes no attributes reads the list each time, as before
            pass
    for c in (site.gsc_property, f"sc-domain:{site.domain}", f"https://{site.domain}/", f"https://www.{site.domain}/"):
        if c and c in have:
            return c
    return None


def _pq_rows(sess, prop: str, start: date, end: date) -> list[dict]:
    body = {"startDate": str(start), "endDate": str(end), "type": "web", "dataState": "final", "dimensions": ["page", "query"]}
    return [{"page": r["keys"][0], "query": r["keys"][1], "clicks": int(r["clicks"]), "impressions": int(r["impressions"]),
             "position": round(r["position"], 2)} for r in _gsc_query(sess, prop, body)]


def _page_rows(sess, prop: str, start: date, end: date) -> list[dict]:
    body = {"startDate": str(start), "endDate": str(end), "type": "web", "dataState": "final", "dimensions": ["page"]}
    return [{"page": r["keys"][0], "clicks": int(r["clicks"]), "impressions": int(r["impressions"]),
             "position": round(r["position"], 2)} for r in _gsc_query(sess, prop, body)]


def pull_gsc(site: Site, sess, today: date, days: int = 28, log=print) -> bool:
    prop = gsc_property(sess, site)
    if not prop:
        log(f"[{site.domain}] Search Console: no property this service account can read")
        return False
    end = today - timedelta(days=LAG)
    start = end - timedelta(days=days - 1)
    prior_end = start - timedelta(days=1)
    prior_start = prior_end - timedelta(days=days - 1)
    rng = {"startDate": str(start), "endDate": str(end), "type": "web"}
    pages = _page_rows(sess, prop, start, end)
    pq = _pq_rows(sess, prop, start, end)
    # the search-console-seo analysis: the prior window, plus query x device and query x country (current window).
    # Page totals for both windows too: query x page rows leave out anonymized queries (often most of a page's
    # clicks), so only page totals show how much each page really lost.
    prior = _pq_rows(sess, prop, prior_start, prior_end)
    pages_prior = _page_rows(sess, prop, prior_start, prior_end)
    splits = {}
    for dim, fname in (("device", "gsc_devices.csv"), ("country", "gsc_countries.csv")):
        body = {**rng, "dataState": "final", "dimensions": ["query", dim]}
        splits[(dim, fname)] = [{"query": r["keys"][0], dim: r["keys"][1], "clicks": int(r["clicks"]), "impressions": int(r["impressions"]),
                                 "position": round(r["position"], 2)} for r in _gsc_query(sess, prop, body)]
    daily = [{"date": r["keys"][0], "clicks": r["clicks"], "impressions": r["impressions"], "position": round(r["position"], 2)}
             for r in _gsc_query(sess, prop, {"startDate": str(end - timedelta(days=89)), "endDate": str(end), "type": "web", "dimensions": ["date"]})]
    # query x date for the weekly report (country-filtered later if configured)
    qd = [{"date": r["keys"][0], "query": r["keys"][1], "country": r["keys"][2], "clicks": r["clicks"], "impressions": r["impressions"]}
          for r in _gsc_query(sess, prop, {"startDate": str(end - timedelta(days=20)), "endDate": str(end), "type": "web", "dimensions": ["date", "query", "country"]})]
    # every call succeeded: write the set together, then the meta that describes it
    f = folder(site.domain)
    _write_csv(f / "gsc_queries_prior.csv", ["page", "query", "clicks", "impressions", "position"], prior)
    _write_csv(f / "gsc_pages_prior.csv", ["page", "clicks", "impressions", "position"], pages_prior)
    for (dim, fname), rows in splits.items():
        _write_csv(f / fname, ["query", dim, "clicks", "impressions", "position"], rows)
    _write_csv(f / "gsc_pages.csv", ["page", "clicks", "impressions", "position"], pages)
    _write_csv(f / "gsc_queries.csv", ["page", "query", "clicks", "impressions", "position"], pq)
    _write_csv(f / "gsc_daily.csv", ["date", "clicks", "impressions", "position"], daily)
    _write_csv(f / "gsc_query_daily.csv", ["date", "query", "country", "clicks", "impressions"], qd)
    _meta(site.domain, "gsc", {"source": "api", "property": prop, "start": str(start), "end": str(end),
                               "prior_start": str(prior_start), "prior_end": str(prior_end), "pages_prior": True})
    log(f"[{site.domain}] Search Console: {len(pages)} pages, {len(pq)} page-queries from {prop} (+ prior window, devices, countries)")
    # the long-range files are extras: one failing never undoes the set above
    for name, pull_extra in (("date x page", pull_page_daily), ("branded split", pull_brand_daily)):
        try:
            pull_extra(sess, prop, site.domain, end, today, log=log)
        except Exception as exc:
            log(f"[{site.domain}] Search Console {name} skipped: {type(exc).__name__}: {exc}")
    return True


def _ranges(days: list[date]) -> list[tuple[date, date]]:
    """Consecutive days as (first, last) ranges: one API query per gap instead of one per day."""
    out: list[tuple[date, date]] = []
    for d in sorted(days):
        if out and d == out[-1][1] + timedelta(days=1):
            out[-1] = (out[-1][0], d)
        else:
            out.append((d, d))
    return out


PAGE_DAILY_FIELDS = ["date", "page", "clicks", "impressions", "position"]


def pull_page_daily(sess, prop: str, domain: str, end: date, today: date, log=print) -> int:
    """gsc_page_daily.csv: date x page for the last PAGE_DAILY_DAYS days, fetched incrementally.

    Days already stored are kept; missing days and every day not yet settled are asked for. A day is settled once
    it was fetched at least LAG + REFETCH_DAYS - 1 days after it (meta page_daily.settled_through); with daily runs
    that is the newest REFETCH_DAYS, and after missed runs every day the gap left unsettled. A stored day without
    rows had no impressions, so it is not asked for again, unless gsc_daily.csv shows impressions for it (it was
    fetched before Google's final data). A different property means different numbers: everything is fetched
    again. Returns the number of days fetched."""
    f = folder(domain)
    path = f / "gsc_page_daily.csv"
    start = end - timedelta(days=PAGE_DAILY_DAYS - 1)
    meta = (store.read_json(f / "meta.json", {}) or {}).get("page_daily") or {}
    covered: set[date] = set()
    old = []
    settled_through = None
    if path.exists() and meta.get("property") == prop and meta.get("start") and meta.get("end"):
        a, b = date.fromisoformat(meta["start"]), date.fromisoformat(meta["end"])
        covered = {a + timedelta(days=i) for i in range((b - a).days + 1)}
        old = _read_csv(path)
        # files written before settled_through was recorded: the old rule settled all but the newest REFETCH_DAYS
        settled_through = date.fromisoformat(meta.get("settled_through") or str(b - timedelta(days=REFETCH_DAYS - 1)))
    settling = end - timedelta(days=REFETCH_DAYS - 1)
    stored = {r.get("date", "") for r in old}
    # days Search Console reports impressions for, though no page rows are stored for them
    empty = {r["date"] for r in _read_csv(f / "gsc_daily.csv") if r.get("date") and _num(r.get("impressions")) > 0} - stored
    window = [start + timedelta(days=i) for i in range(PAGE_DAILY_DAYS)]
    need = [d for d in window if d not in covered or d >= settling or (settled_through is not None and d > settled_through)
            or str(d) in empty]
    new = []
    for a, b in _ranges(need):
        body = {"startDate": str(a), "endDate": str(b), "type": "web", "dataState": "final", "dimensions": ["date", "page"]}
        new += [{"date": r["keys"][0], "page": r["keys"][1], "clicks": int(r["clicks"]), "impressions": int(r["impressions"]),
                 "position": round(r["position"], 2)} for r in _gsc_query(sess, prop, body)]
    fetched = {str(d) for d in need}
    keep = [r for r in old if str(start) <= r.get("date", "") <= str(end) and r["date"] not in fetched]
    rows = sorted(keep + new, key=lambda r: (r["date"], r["page"]))
    _write_csv(path, PAGE_DAILY_FIELDS, rows)
    # every day up to here was fetched (now or before) at least LAG + REFETCH_DAYS - 1 days after it
    settled = min(settling, today - timedelta(days=LAG + REFETCH_DAYS - 1))
    _meta(domain, "page_daily", {"source": "api", "property": prop, "start": str(start), "end": str(end),
                                 "pulled": str(today), "settled_through": str(settled), "days_fetched": len(need),
                                 "rows": len(rows)})
    log(f"[{domain}] Search Console date x page: {len(need)} days fetched, {len(rows)} rows over {PAGE_DAILY_DAYS} days")
    return len(need)


BRAND_FIELDS = ["date", "branded_clicks", "branded_impressions", "nonbranded_clicks", "nonbranded_impressions"]


def pull_brand_daily(sess, prop: str, domain: str, end: date, today: date, log=print) -> str:
    """gsc_brand_daily.csv from the Search Analytics API's brandedClassification (added 2026-11-16, data from
    2026-02-21, only for eligible properties: https://developers.google.com/search/blog/2026/11/search-analytics-api-update).

    Google answers an ineligible property with no rows, and may reject the field outright (HTTP 400); both are
    remembered as "unsupported" and asked again after BRAND_RETRY_DAYS. Returns "supported", "unsupported" or "waiting"."""
    f = folder(domain)
    path = f / "gsc_brand_daily.csv"
    meta = (store.read_json(f / "meta.json", {}) or {}).get("brand") or {}
    checked = meta.get("checked")
    if meta.get("status") == "unsupported" and meta.get("property") == prop and checked \
            and today < date.fromisoformat(checked) + timedelta(days=BRAND_RETRY_DAYS):
        return "waiting"
    start = max(BRAND_FROM, end - timedelta(days=BRAND_DAYS - 1))
    if start > end:
        return "waiting"
    body = {"startDate": str(start), "endDate": str(end), "type": "web", "dataState": "final",
            "dimensions": ["date", "brandedClassification"]}
    reason = ""
    try:
        got = _gsc_query(sess, prop, body)
    except requests.HTTPError as exc:
        if exc.response is None or exc.response.status_code != 400:
            raise   # an outage or a permission problem says nothing about eligibility
        got, reason = [], f"rejected by the API (HTTP 400): {exc.response.text[:160]}"
    days: dict[str, dict] = {}
    for r in got:
        d, kind = r["keys"][0], (r["keys"][1] or "").upper()
        prefix = {"BRANDED": "branded", "NON_BRANDED": "nonbranded"}.get(kind)
        if prefix:
            row = days.setdefault(d, {k: 0 for k in BRAND_FIELDS[1:]} | {"date": d})
            row[f"{prefix}_clicks"] += int(r["clicks"])
            row[f"{prefix}_impressions"] += int(r["impressions"])
    if not days:
        # "absent otherwise": an old file would read as current data
        path.unlink(missing_ok=True)
        _meta(domain, "brand", {"status": "unsupported", "property": prop, "checked": str(today),
                                "reason": reason or "no rows: Google returns none for properties it does not classify"})
        log(f"[{domain}] Search Console branded split: not available for {prop}; asking again in {BRAND_RETRY_DAYS} days")
        return "unsupported"
    _write_csv(path, BRAND_FIELDS, [days[d] for d in sorted(days)])
    _meta(domain, "brand", {"status": "supported", "source": "api", "property": prop, "start": str(start), "end": str(end),
                            "pulled": str(today), "checked": str(today)})
    log(f"[{domain}] Search Console branded split: {len(days)} days")
    return "supported"


# ---------------- URL Inspection (index status per URL) ----------------

INDEX_FIELDS = ["url", "inspected", "verdict", "coverage", "indexing_state", "robots_txt", "page_fetch",
                "google_canonical", "user_canonical", "last_crawl", "crawled_as"]


INSPECT_EVERY = 6            # days before a URL is due again ...
INSPECT_SPREAD = 7           # ... plus 0-6 more by URL, so URLs inspected on one day do not all fall due on one day
INSPECT_WORKERS = 4          # Google allows 600 inspections a minute and 2,000 a day per property
                             # (https://developers.google.com/webmaster-tools/limits)
INSPECT_BUDGET_S = 20 * 60   # per pull, shared by the sites; URLs left over stay due for the next run
STABLE_MAX_DAYS = 28         # v26 (C37.A): an unchanged state (same bucket and last crawl) waits as long as it has
                             # held, up to this; a page this engine wrote within it keeps the 6-12 day schedule
CANARY_STABLE_DAYS = 14      # v26: a canary unchanged this long and inspected yesterday rests today (every other day)


def inspect_due_days(url: str) -> int:
    """Days between two inspections of this URL: 6-12, fixed per URL (crc32, not Python's per-process hash)."""
    return INSPECT_EVERY + zlib.crc32(norm_url(url).encode("utf-8")) % INSPECT_SPREAD


def stable_days(domain: str, known: dict[str, dict], log: dict | None = None) -> dict[str, int]:
    """v26 (C37.A): norm url -> days its URL Inspection state (indexation.bucket and last_crawl) has held unchanged, from
    impact's inspection log (first and last inspection of each state) and the newest row in gsc_index.csv (a
    sibling's copy merged after the log was written counts too). A state the log has not seen yet holds 0 days."""
    from .modules.indexation import bucket
    if log is None:
        log = store.read_json(store.data("impact", "inspections", f"{domain}.json"), {}) or {}
    out: dict[str, int] = {}
    for k, r in known.items():
        rows = log.get(k) if isinstance(log, dict) else None
        if not rows or not isinstance(rows[-1], list) or len(rows[-1]) < 4:
            continue
        first, last, b, lc = (str(x) for x in rows[-1][:4])
        if bucket(r) != b or str(r.get("last_crawl") or "")[:10] != lc[:10]:
            continue
        try:
            seen = max(last[:10], str(r.get("inspected") or "")[:10])
            out[k] = max(0, (date.fromisoformat(seen) - date.fromisoformat(first[:10])).days)
        except ValueError:
            continue
    return out


def _written_lately(domain: str, today: date) -> set[str]:
    """norm urls this engine wrote within STABLE_MAX_DAYS: their index state is measured on the normal schedule.
    Read from the pre-write baselines (C36.F), every fixer record (data/fixes: the saved post `url` and a link's
    `target`; seo_meta, duplicate_draft and link saves included, whatever their result) and every merge record
    (data/consolidate: keeper and weak post) and prune record dated in the window (v26 review)."""
    cut = str(today - timedelta(days=STABLE_MAX_DAYS))
    doc = store.read_json(store.data("baselines", f"{domain}.json"), {}) or {}
    out = {norm_url(k) for k, v in (doc.items() if isinstance(doc, dict) else [])
           if isinstance(v, list) and any(isinstance(e, dict) and str(e.get("day") or "") >= cut for e in v)}

    def days(r: dict) -> list[str]:
        d = [str(r.get(k) or "")[:10] for k in ("date", "day")]
        d += [str((e.get("day") if isinstance(e, dict) else e) or "")[:10] for e in r.get("keeper_saves") or []]
        return d
    for name in ("fixes", "consolidate", "prune"):
        recs = store.read_json(store.data(name, f"{domain}.json"), []) or []
        for r in recs if isinstance(recs, list) else []:
            if not isinstance(r, dict) or not any(d >= cut for d in days(r)):
                continue
            for u in (r.get("url"), r.get("target"), (r.get("keeper") or {}).get("url") if isinstance(r.get("keeper"), dict) else "",
                      (r.get("weak") or {}).get("url") if isinstance(r.get("weak"), dict) else ""):
                if u and isinstance(u, str):
                    out.add(norm_url(u))
    return out


def interval_for(domain: str, today: date, known: dict[str, dict] | None = None, log=print):
    """v26 (C37.A): (url -> days between two inspections of it, norm url -> days its state has held). The 6-12 day
    schedule (`inspect_due_days`), stretched to as long as the page's state has held unchanged (STABLE_MAX_DAYS at
    most), except for pages this engine wrote within STABLE_MAX_DAYS."""
    if known is None:
        known = {norm_url(r["url"]): r for r in _read_csv(folder(domain) / "gsc_index.csv") if r.get("url")}
    try:
        held, wrote = stable_days(domain, known), _written_lately(domain, today)
    except Exception as exc:  # noqa: BLE001 - unreadable log or baselines: the normal schedule
        held, wrote = {}, set()
        log(f"[{domain}] URL Inspection: inspection log unreadable ({type(exc).__name__}); normal schedule")

    def days(u: str) -> int:
        k = norm_url(u)
        base = inspect_due_days(u)
        return base if k in wrote else max(base, min(STABLE_MAX_DAYS, held.get(k, 0)))
    days.wrote = wrote      # type: ignore[attr-defined] - rests() exempts canaries the engine wrote lately
    return days, held


def _inspection_row(url: str, today: date, data: dict) -> dict:
    s = (data.get("inspectionResult") or {}).get("indexStatusResult") or {}
    return {"url": url, "inspected": str(today), "verdict": s.get("verdict", ""), "coverage": s.get("coverageState", ""),
            "indexing_state": s.get("indexingState", ""), "robots_txt": s.get("robotsTxtState", ""),
            "page_fetch": s.get("pageFetchState", ""), "google_canonical": s.get("googleCanonical", ""),
            "user_canonical": s.get("userCanonical", ""), "last_crawl": (s.get("lastCrawlTime") or "")[:10],
            "crawled_as": s.get("crawledAs", "")}


def inspect_urls(sess, prop: str, urls: list[str], today: date, log=print, workers: int = INSPECT_WORKERS,
                 deadline: float | None = None, stats: dict | None = None) -> list[dict]:
    """Search Console URL Inspection API (read-only), `workers` at a time. Stops asking at the daily quota (429)
    or at `deadline` (time.monotonic()); the URLs not asked keep their old row and stay due. `stats["attempts"]`:
    requests sent, failed ones included (v20: what the shared quota is charged)."""
    stop = threading.Event()
    counted = threading.Lock()
    if stats is not None:
        stats["attempts"] = 0

    def one(url: str):
        if stop.is_set() or (deadline is not None and time.monotonic() > deadline):
            return "skipped"
        if stats is not None:
            with counted:
                stats["attempts"] += 1
        try:
            r = sess.post("https://searchconsole.googleapis.com/v1/urlInspection/index:inspect",
                          json={"inspectionUrl": url, "siteUrl": prop}, timeout=60)
            if r.status_code == 429:
                stop.set()
                return "quota"
            r.raise_for_status()
            return _inspection_row(url, today, r.json())
        except (requests.RequestException, ValueError) as exc:
            log(f"URL Inspection {url}: {exc}")
            return "failed"

    if not urls:
        return []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        results = list(pool.map(one, urls))
    out = [r for r in results if isinstance(r, dict)]
    left = sum(1 for r in results if r in ("skipped", "quota"))
    if "quota" in results:
        log(f"URL Inspection quota reached after {len(out)} URLs; {left} carried over")
    elif left:
        log(f"URL Inspection time budget used after {len(out)} URLs; {left} carried over to the next run")
    return out


def refresh_index(site: Site, sess, today: date, limit: int = 300, log=print, deadline: float | None = None) -> int:
    """Re-inspect the URLs whose index status matters most: never inspected, not indexed, then the oldest checks.

    A URL is due `inspect_due_days(url)` days after its last inspection, by this engine or by the portfolio
    repository (pull merges that copy into gsc_index.csv before this runs, newest row winning), so a URL the
    sibling engine inspected recently is not asked again.

    While the site is suppressed (indexation.canary_urls), its canaries go first on every run, due or not: the
    unknown URLs the homepage links to and ~20 fixed URLs, so Google resuming crawl shows within days. URLs that left
    the sitemap are inspected once more, after everything else, then labelled stale (index_stale.json). Every refresh
    that inspected something appends a row to the indexation history. The 16-month Search Console backfill is not
    here: pull() runs it after this, outside the time budget URL Inspection gets (backfill_history)."""
    prop = gsc_property(sess, site)
    if not prop:
        return 0
    f = folder(site.domain)
    known = {norm_url(r["url"]): r for r in _read_csv(f / "gsc_index.csv")}
    # exact URLs: the crawler's audit rows, then earlier inspections (sitemap keys are normalized, not exact)
    exact = {norm_url(r["url"]): r["url"] for r in known.values()}
    exact.update({k: r["url"] for k, r in (store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}).items() if r.get("url")})
    crawl = store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}
    sitemap = set(crawl.get("sitemap_urls", []))
    live = sitemap or set(exact)
    wanted = [exact[k] for k in live if k in exact]
    leavers, stale_doc = index_leavers(site.domain, known, sitemap, today,
                                       complete=bool(sitemap) and crawl.get("sitemap_complete", True) is not False)
    try:
        from .modules.indexation import canary_urls
        canary = canary_urls(site.domain, today)
    except Exception as exc:
        canary = []
        log(f"[{site.domain}] URL Inspection canaries skipped: {type(exc).__name__}: {exc}")

    def rank(u: str) -> tuple:
        r = known.get(norm_url(u))
        if r is None:
            return (0, "")
        indexed = r.get("verdict") == "PASS"
        return (2 if indexed else 1, r.get("inspected", ""))

    # v26 (C37.A): a page whose state has not changed waits as long as it has held (up to STABLE_MAX_DAYS): an
    # inspection that only repeats Google's last crawl tells nothing new. Repairs keep their 7/14/28-day re-inspections
    # (the recovery slice below) and pages this engine wrote lately the normal schedule.
    due_days, held = interval_for(site.domain, today, known, log=log)

    def due(u: str) -> bool:
        return (known.get(norm_url(u)) or {}).get("inspected", "") < str(today - timedelta(days=due_days(u)))

    wrote = getattr(due_days, "wrote", set())

    def rests(u: str) -> bool:
        """A canary unchanged for CANARY_STABLE_DAYS that was inspected yesterday waits a day (v26), unless this engine
        wrote it within STABLE_MAX_DAYS."""
        k = norm_url(u)
        return ((known.get(k) or {}).get("inspected", "") == str(today - timedelta(days=1))
                and held.get(k, 0) >= CANARY_STABLE_DAYS and k not in wrote)
    co = coord.active()
    if co is not None:
        room = co.inspect_room(site.domain, today)
        if room.left < limit:
            log(f"[{site.domain}] URL Inspection: {room.left} calls left today after the sibling engines' {sum(room.used.values())}"
                + (f" and {room.held} held back for {len(room.unknown)} engine(s) whose spend is unknown" if room.held else ""))
        limit = min(limit, room.left)
        # v20 review (C29.B): no site-wide hand-off; a URL a sibling (the Index Engine) inspected within its window is
        # skipped here one by one, every other URL stays this engine's
        due_own = due
        due = lambda u: due_own(u) and co.should_inspect(site.domain, u, days=due_days(u), today=today, include_self=False).go  # noqa: E731
    # canaries: every run, unless this engine asked about them today or a sibling within CANARY_SIBLING_DAYS (v17)
    first = [u for u in dict.fromkeys(canary) if (known.get(norm_url(u)) or {}).get("inspected", "") < str(today)
             and not rests(u) and (co is None or co.should_inspect(site.domain, u, days=CANARY_SIBLING_DAYS, today=today, include_self=False).go)]
    taken = {norm_url(u) for u in first}
    # Reserve a bounded slice after canaries for verified recovery pages. Never bypass
    # ownership, due dates or quota. Keep uninspected URLs first within each slice.
    checks = store.read_json(store.data("recovery", f"{site.domain}-checks.json"), {}) or {}
    pending = [u for u in sorted(wanted, key=rank) if due(u) and norm_url(u) not in taken]
    # v22 (C32.C): a URL whose recovery repair went live gets a fresh inspection (after the repair, then at 7/14/28 days)
    # in the same bounded slice, inside the quota (limit) and only where no sibling inspected it lately
    try:
        from .recovery import reinspect_urls
        after = [u for u in reinspect_urls(site.domain) if norm_url(u) not in taken and
                 (known.get(norm_url(u)) or {}).get("inspected", "") < str(today)
                 and (co is None or co.should_inspect(site.domain, u, days=CANARY_SIBLING_DAYS, today=today, include_self=False).go)]
    except Exception as exc:  # noqa: BLE001 - a missing queue only loses the extra slice
        after = []
        log(f"[{site.domain}] recovery re-inspections skipped: {type(exc).__name__}")
    # v26 review (C37.A): verified recovery pages keep the normal 6-12 day schedule, not the stretched one
    def due_normal(u: str) -> bool:
        if (known.get(norm_url(u)) or {}).get("inspected", "") >= str(today - timedelta(days=inspect_due_days(u))):
            return False
        return co is None or co.should_inspect(site.domain, u, days=inspect_due_days(u), today=today, include_self=False).go
    verified = [u for u in sorted(wanted, key=rank) if (checks.get(u) or {}).get("http") == 200 and u not in after
                and norm_url(u) not in taken and due_normal(u)]
    follow = (after + verified)[:min(12, limit//4)]
    taken.update(norm_url(u) for u in follow)
    todo = first + follow + [u for u in pending if norm_url(u) not in taken]
    taken |= {norm_url(u) for u in todo}
    # sitemap leavers too wait for a sibling's inspection of the last 7 days (v17, C26.G)
    todo = (todo + [u for u in leavers if norm_url(u) not in taken
                    and (co is None or co.should_inspect(site.domain, u, days=CANARY_SIBLING_DAYS, today=today, include_self=False).go)])
    # v25 (C36.C): a page this runner's own live look saw noindexed, or whose address redirects, is not inspected.
    # Google's own verdict never skips one (an inspection is how it is refreshed); canaries and the recovery
    # re-inspections (the verification of a repair, C32.C) always stay
    try:
        from . import pagestate
        keep_keys = {norm_url(u) for u in first + after}
        kept = [u for u in todo if norm_url(u) in keep_keys or not pagestate.blocked(site.domain, u, today, live_only=True)]
        if len(kept) < len(todo):
            log(f"[{site.domain}] URL Inspection: {len(todo) - len(kept)} noindexed or redirecting pages left out (C36.C)")
        todo = kept
    except Exception as exc:  # noqa: BLE001 - unreadable evidence leaves the queue as it was
        log(f"[{site.domain}] URL Inspection: page-state check skipped ({type(exc).__name__})")
    todo = todo[:limit]
    res = None
    if co is not None and todo:
        co.lease(site.domain, "inspect", todo)              # v18 (C27.A): claimed before the calls
        res = co.reserve(site.domain, "inspect", len(todo), today)   # v20 (C29.B): counted before any attempt
    # the budget is passed only when there is one, so simple stand-ins for inspect_urls keep working
    extra = {"deadline": deadline} if deadline is not None else {}
    stats: dict = {}
    if "stats" in inspect_mod.signature(inspect_urls).parameters:
        extra["stats"] = stats
    rows = inspect_urls(sess, prop, todo, today, log=log, **extra)
    if res is not None:     # calls never attempted go back; every attempt (failed, 429) stays counted
        co.settle(site.domain, res, stats.get("attempts", len(todo)))
    for r in rows:
        known[norm_url(r["url"])] = r
    if co is not None and rows:
        co.record(site.domain, "inspect", [{"url": r["url"], "detail": r.get("verdict", "")} for r in rows], today,
                  usage=res is None)
    _write_csv(f / "gsc_index.csv", INDEX_FIELDS, sorted(known.values(), key=lambda r: r["url"]))
    mark_stale(site.domain, stale_doc, known, today)
    if rows:
        _meta(site.domain, "index", {"source": "api", "property": prop, "inspected": str(today), "count": len(known)})
        log(f"[{site.domain}] URL Inspection: {len(rows)} URLs re-checked ({len(known)} known"
            + (f"; {len([u for u in first if norm_url(u) in {norm_url(r['url']) for r in rows}])} canaries" if first else "") + ")")
        try:
            from .modules.indexation import record_history
            record_history(site.domain, today, log=log)
        except Exception as exc:
            log(f"[{site.domain}] indexation history row skipped: {type(exc).__name__}: {exc}")
    return len(rows)


# ---------------- window archive (period-over-period without the API) ----------------

ARCHIVE_EVERY_DAYS = 3      # never wider than gsc.find_prior's 4-day slot, so a daily-moving window always leaves a prior
ARCHIVE_KEEP_DAYS = 150     # long enough for a prior window (28-32 days back) and impact's before window (~45 days)


def archive_window(domain: str) -> str:
    """Keep 28-day query x page windows, named by their dates, so later runs can compare against them.

    A new window is stored when it ends at least ARCHIVE_EVERY_DAYS after the newest stored one (every window
    when the source moves weekly, one in three when the API moves it daily); windows are deleted by age
    (ARCHIVE_KEEP_DAYS before the newest end), never by count."""
    f = folder(domain)
    meta = (store.read_json(f / "meta.json", {}) or {}).get("gsc", {})
    src = f / "gsc_queries.csv"
    if not (meta.get("start") and meta.get("end") and src.exists() and src.stat().st_size > 60):
        return ""
    arch = f / "windows"
    arch.mkdir(parents=True, exist_ok=True)
    end = date.fromisoformat(meta["end"])
    have = windows_archived(domain)
    name = f"{meta['start']}_{meta['end']}.csv"
    newest = max((b for _, b, _ in have), default=None)
    if not (arch / name).exists() and (newest is None or end >= newest + timedelta(days=ARCHIVE_EVERY_DAYS) or end < newest):
        (arch / name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    latest = max([end] + [b for _, b, _ in have])
    for _, b, path in have:
        if b < latest - timedelta(days=ARCHIVE_KEEP_DAYS):
            path.unlink()
    return name


def windows_archived(domain: str) -> list[tuple[date, date, Path]]:
    arch = folder(domain) / "windows"
    out = []
    for p in sorted(arch.glob("*_*.csv")) if arch.exists() else []:
        try:
            a, b = p.stem.split("_")
            out.append((date.fromisoformat(a), date.fromisoformat(b), p))
        except ValueError:
            continue
    return out


# ---------------- GA4 AI referrals ----------------

def _ga4_report(sess, prop: str, body: dict) -> list[dict]:
    """GA4 Data API runReport, every page of it (offset/limit until rowCount)."""
    return _ga4_report_meta(sess, prop, body)[0]


def _ga4_report_meta(sess, prop: str, body: dict) -> tuple[list[dict], dict]:
    """Rows plus first-page context and completeness flags accumulated across every page."""
    url = f"https://analyticsdata.googleapis.com/v1beta/properties/{prop}:runReport"
    rows, offset, meta = [], 0, None
    while True:
        r = sess.post(url, json={**body, "limit": GA4_PAGE, "offset": offset}, timeout=120)
        r.raise_for_status()
        data = r.json() or {}
        page_meta = data.get("metadata") or {}
        if meta is None:
            meta = dict(page_meta)
        for key in ("subjectToThresholding", "dataLossFromOtherRow", "samplingMetadatas", "dataTruncationReasons"):
            if page_meta.get(key):
                meta[key] = page_meta[key]
        batch = data.get("rows") or []
        rows += batch
        offset += len(batch)
        total = int(data.get("rowCount") or 0)
        if not batch and offset < total:
            meta["incompletePagination"] = True
        if not batch or offset >= total:
            return rows, meta


AI_REFERRAL_FIELDS = ["date", "source", "landing", "sessions", "new_users", "key_events", "channel", "property"]
# ai_referrals_history.csv: every AI-referral row ever pulled, per property, so a period can be compared with the one
# before it. Each pull re-fetches a property's last REFETCH_DAYS covered days (GA4 still adds late hits to them) and
# replaces exactly those rows; a property's first pull goes AI_BOOTSTRAP_DAYS back.
AI_HISTORY = "ai_referrals_history.csv"
AI_HISTORY_FIELDS = ["date", "property", "source", "landing", "channel", "sessions", "new_users", "key_events"]
AI_WINDOW_DAYS = 35          # ai_referrals.csv keeps the window its readers have always had
AI_BOOTSTRAP_DAYS = 63       # 28 days, the 28 before them, and a week to spare
AI_HISTORY_KEEP_DAYS = 400


def _ga4_ai_body(start: date, end: date) -> dict:
    return {
        "dateRanges": [{"startDate": str(start), "endDate": str(end)}],
        "dimensions": [{"name": "date"}, {"name": "sessionSource"}, {"name": "landingPage"}, {"name": "sessionDefaultChannelGroup"}],
        "metrics": [{"name": "sessions"}, {"name": "newUsers"}, {"name": "keyEvents"}],
        # a known AI source, or a session GA4 itself files under the AI Assistant channel
        "dimensionFilter": {"orGroup": {"expressions": [
            {"filter": {"fieldName": "sessionSource", "stringFilter": {"matchType": "PARTIAL_REGEXP", "value": GA4_AI_REGEX, "caseSensitive": False}}},
            {"filter": {"fieldName": "sessionDefaultChannelGroup", "stringFilter": {"matchType": "EXACT", "value": GA4_AI_CHANNEL}}},
        ]}},
    }


def _http_status(exc: Exception) -> int | None:
    code = getattr(getattr(exc, "response", None), "status_code", None)
    return code if isinstance(code, int) else None


def _day(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def pull_ga4(site: Site, sess, today: date, log=print) -> bool:
    """AI referrals from every configured GA4 property into ai_referrals_history.csv (rows tagged by property), each
    property's status in meta.json `ga4_properties` (a 403 is "no_access", for the doctor), and ai_referrals.csv: the
    last AI_WINDOW_DAYS of the stream readers use. Two properties of one site are never added together unless
    sites.yaml says they measure separate streams (`ga4_streams: separate`); by default the first readable property is
    the stream and the others are reported. True when at least one property was read."""
    gone = drop_stale_ga4(site.domain, [str(p) for p in site.ga4_properties])
    if gone:
        log(f"[{site.domain}] GA4: {', '.join(gone)} no longer in sites.yaml: dropped from meta.json")
    if not site.ga4_properties:
        return False
    f = folder(site.domain)
    meta = store.read_json(f / "meta.json", {}) or {}
    old = meta.get("ga4_properties") if isinstance(meta.get("ga4_properties"), dict) else {}
    history = _read_csv(f / AI_HISTORY)
    end = today - timedelta(days=1)
    props = list(dict.fromkeys(str(p) for p in site.ga4_properties))
    status: dict[str, dict] = {}
    read: list[str] = []
    for prop in props:
        before = old.get(prop) if isinstance(old.get(prop), dict) else {}
        cov = before.get("history") if isinstance(before.get("history"), dict) else {}
        c_start, c_end = _day(cov.get("start")), _day(cov.get("end"))
        start = min(c_end - timedelta(days=REFETCH_DAYS - 1), end) if c_start and c_end else end - timedelta(days=AI_BOOTSTRAP_DAYS - 1)
        try:
            got, response_meta = _ga4_report_meta(sess, prop, _ga4_ai_body(start, end))
        except Exception as exc:
            code = _http_status(exc)
            state = "no_access" if code in (401, 403) else "error"
            status[prop] = {**{k: v for k, v in before.items() if k == "history"}, "status": state, "http": code,
                            "error": f"{type(exc).__name__}: {str(exc)[:160]}", "checked": str(today)}
            log(f"[{site.domain}] GA4 {prop}: " + ("403, no access for the service account" if code == 403 else f"{exc}"))
            continue
        if any(response_meta.get(key) for key in ("subjectToThresholding", "dataLossFromOtherRow", "samplingMetadatas",
                                                  "dataTruncationReasons", "incompletePagination")):
            # GA4 explicitly reported information loss: preserve the last verified history unchanged.
            status[prop] = {**({"history": cov} if cov else {}), "status": "incomplete", "http": 200,
                            "checked": str(today)}
            log(f"[{site.domain}] GA4 {prop}: incomplete AI referral report; verified coverage not extended")
            continue
        rows = []
        for row in got:
            d, src, landing, channel = (v["value"] for v in row["dimensionValues"])
            sessions, new_users, key_events = (float(v["value"]) for v in row["metricValues"])
            rows.append({"date": f"{d[:4]}-{d[4:6]}-{d[6:]}", "property": prop, "source": src, "landing": landing, "channel": channel,
                         "sessions": int(sessions), "new_users": int(new_users), "key_events": int(key_events)})
        history = [r for r in history if not (r.get("property") == prop and str(r.get("date")) >= str(start))] + rows
        status[prop] = {"status": "ok", "http": 200, "checked": str(today),
                        "history": {"start": str(min(c_start, start) if c_start else start), "end": str(end)},
                        "fetched": {"start": str(start), "end": str(end)}, "sessions_fetched": sum(r["sessions"] for r in rows)}
        read.append(prop)
        log(f"[{site.domain}] GA4 {prop}: {sum(r['sessions'] for r in rows)} AI-referral sessions {start}..{end}")
    keep_from = str(end - timedelta(days=AI_HISTORY_KEEP_DAYS))
    history = sorted((r for r in history if str(r.get("date")) >= keep_from),
                     key=lambda r: (r["date"], r.get("property", ""), r.get("source", ""), r.get("landing", "")))
    for s in status.values():
        h = s.get("history")
        if h and h["start"] < keep_from:
            h["start"] = keep_from
    covered = [p for p in props if (status.get(p) or {}).get("history")]
    stream = covered if site.ga4_streams == "separate" else covered[:1]
    for p in props:
        status[p]["role"] = "stream" if p in stream else ("reported" if p in covered else "unreadable")
    _meta(site.domain, "ga4_properties", status)
    if not read:
        return False
    _write_csv(f / AI_HISTORY, AI_HISTORY_FIELDS, history)
    _meta(site.domain, "ga4_stream", {"mode": site.ga4_streams, "properties": stream, "updated": str(today)})
    covs = [status[p]["history"] for p in stream]
    s_start = max(_day(c["start"]) for c in covs)
    s_end = min(_day(c["end"]) for c in covs)
    w_start = max(s_start, s_end - timedelta(days=AI_WINDOW_DAYS - 1))
    window = [r for r in history if r.get("property") in stream and str(w_start) <= str(r["date"]) <= str(s_end)]
    _write_csv(f / "ai_referrals.csv", AI_REFERRAL_FIELDS, window)
    _meta(site.domain, "ga4", {"source": "api", "property": stream[0], "properties": stream, "streams": site.ga4_streams,
                               "start": str(w_start), "end": str(s_end), "channels": [GA4_AI_CHANNEL, "source regex"],
                               "history": AI_HISTORY})
    assistant = sum(int(_num(x["sessions"])) for x in window if x["channel"] == GA4_AI_CHANNEL)
    others = [p for p in covered if p not in stream]
    log(f"[{site.domain}] GA4: {sum(int(_num(x['sessions'])) for x in window)} AI-referral sessions {w_start}..{s_end} "
        f"({assistant} in GA4's AI Assistant channel; {'+'.join(stream)})"
        + (f"; also readable, reported only: {', '.join(others)}" if others else ""))
    primary = stream[0]
    if primary in read:
        try:
            pull_ga4_affiliate(site, sess, primary, today, log=log)
        except Exception as exc:   # the AI-referral file above stands on its own
            log(f"[{site.domain}] GA4 affiliate clicks skipped: {type(exc).__name__}: {exc}")
        try:
            pull_ga4_revenue(site, sess, primary, today, log=log)
        except Exception as exc:   # optional: never undoes the files above
            log(f"[{site.domain}] GA4 revenue skipped: {type(exc).__name__}: {exc}")
    try:   # every configured property: one that cannot be read leaves the 90-day file incomplete (prune then waits)
        pull_ga4_pages_90d(site, sess, props, today, log=log)
    except Exception as exc:   # optional: never undoes the files above
        log(f"[{site.domain}] GA4 90-day page sessions skipped: {type(exc).__name__}: {exc}")
    return True


def ai_stream(domain: str) -> tuple[list[dict], dict]:
    """(AI-referral rows, coverage) of the stream readers compare: the history's rows of the stream properties, covered
    from the latest first day to the earliest last day among them; else ai_referrals.csv alone (a sibling copy or a
    pull from before the history existed), covered by the pull's own window, or by its first and last row's dates.
    Coverage `basis` says which. No file: ([], {"source": None, ...})."""
    f = folder(domain)
    meta = read_meta(domain)
    stream = meta.get("ga4_stream") if isinstance(meta.get("ga4_stream"), dict) else {}
    pmeta = meta.get("ga4_properties") if isinstance(meta.get("ga4_properties"), dict) else {}
    props = [str(p) for p in stream.get("properties") or []]
    covs = [(pmeta.get(p) or {}).get("history") for p in props]
    if props and all(isinstance(c, dict) and c.get("start") and c.get("end") for c in covs) and (f / AI_HISTORY).exists():
        rows = [r for r in _read_csv(f / AI_HISTORY) if r.get("property") in props]
        return rows, {"source": AI_HISTORY, "properties": props, "start": max(c["start"] for c in covs),
                      "end": min(c["end"] for c in covs), "basis": "the GA4 pulls' covered days"}
    path = f / "ai_referrals.csv"
    if not path.exists():
        return [], {"source": None, "properties": [], "start": None, "end": None, "basis": None}
    rows = _read_csv(path)
    configured = configured_ga4(domain)
    if configured is not None:   # rows tagged with a property sites.yaml no longer configures are not this site's stream
        rows = [r for r in rows if not r.get("property") or str(r["property"]) in configured]
    ga4 = meta.get("ga4") if isinstance(meta.get("ga4"), dict) else {}
    if ga4.get("source") == "api" and ga4.get("start") and ga4.get("end"):   # a sibling's dates describe its source totals
        start, end, basis = str(ga4["start"]), str(ga4["end"]), "the GA4 pull's window"
    else:
        dates = sorted(str(r.get("date")) for r in rows if r.get("date"))
        start, end = (dates[0], dates[-1]) if dates else (None, None)
        basis = "first and last day with an AI-referral row (the pull's window is not recorded)"
    props = sorted({str(r["property"]) for r in rows if r.get("property")}) or ([str(ga4["property"])] if ga4.get("property") else [])
    return rows, {"source": "ai_referrals.csv", "properties": props, "start": start, "end": end, "basis": basis}


# ---------------- GA4 revenue per channel (the Search Console window) ----------------

GA4_REVENUE_ATTRIBUTION = "GA4 session default channel group, property reporting attribution model"
REVENUE_METRICS = ["sessions", "totalRevenue", "purchaseRevenue", "totalAdRevenue"]
AD_IMPRESSIONS = "publisherAdImpressions"     # asked for when the property allows it (a 400 drops it, nothing else)
KEY_EVENTS = "keyEvents"                       # v21 (C30.D): the property's key events (conversions) per channel; optional too
REVENUE_EVENTS = ["click", "purchase", "ad_impression"]
AFFILIATE_EVENT = "affiliate|outbound"         # custom events some sites send for affiliate or outbound links
WINDOW_MAX_DAYS = 93


def revenue_window(domain: str, today: date) -> tuple[date, date, str]:
    """The window the GA4 revenue report must cover: exactly the Search Console window in meta.json (pull_gsc runs
    first in the same pull), so revenue per visit pairs with the clicks it is multiplied by. Without one, the window
    pull_gsc would use (28 days ending LAG days ago), marked "computed"."""
    g = (store.read_json(folder(domain) / "meta.json", {}) or {}).get("gsc") or {}
    try:
        start, end = date.fromisoformat(str(g["start"])), date.fromisoformat(str(g["end"]))
        if start <= end and (end - start).days < WINDOW_MAX_DAYS:
            return start, end, "gsc"
    except (KeyError, TypeError, ValueError):
        pass
    end = today - timedelta(days=LAG)
    return end - timedelta(days=27), end, "computed"


def _event_kind(name: str, host: str, site: Site) -> str:
    if name == "click":
        return "outbound_click" if host and host != "(not set)" and not site.owns(host) else "other_click"
    return name if name in ("purchase", "ad_impression") else "affiliate_event"


def pull_ga4_revenue(site: Site, sess, prop: str, today: date, log=print) -> dict | None:
    """ga4_revenue.json: sessions, totalRevenue, purchaseRevenue, totalAdRevenue (and publisherAdImpressions when the
    property allows it) per session default channel group, in the property's currency (response metadata), plus
    click / purchase / ad_impression / custom affiliate event counts per channel, for the Search Console window.

    Never replaces a file that covers a newer window. The events report is optional: its failure leaves `events`
    None (not pulled), never an empty list (pulled, none recorded)."""
    f = folder(site.domain)
    start, end, aligned = revenue_window(site.domain, today)
    old = store.read_json(f / "ga4_revenue.json", {}) or {}
    if str(old.get("end") or "") > str(end):
        log(f"[{site.domain}] GA4 revenue: kept the newer file ({old.get('start')}..{old.get('end')}), not {start}..{end}")
        return None
    rng = [{"startDate": str(start), "endDate": str(end)}]
    metrics = REVENUE_METRICS + [AD_IMPRESSIONS, KEY_EVENTS]
    body = lambda ms: {"dateRanges": rng, "dimensions": [{"name": "sessionDefaultChannelGroup"}], "metrics": [{"name": m} for m in ms]}
    # an optional metric this property does not offer answers 400: drop one optional metric at a time (v21 review: a
    # property without ad impressions keeps its key events), then both
    tries = [metrics, REVENUE_METRICS + [KEY_EVENTS], REVENUE_METRICS + [AD_IMPRESSIONS], list(REVENUE_METRICS)]
    for i, ms in enumerate(tries):
        try:
            got, md = _ga4_report_meta(sess, prop, body(ms))
            metrics = ms
            break
        except requests.HTTPError as exc:
            if getattr(exc.response, "status_code", None) != 400 or i == len(tries) - 1:
                raise
    channels = []
    for row in got:
        vals = dict(zip(metrics, (_num(v.get("value")) for v in row["metricValues"])))
        channels.append({"channel": row["dimensionValues"][0]["value"], "sessions": int(vals["sessions"]),
                         "total_revenue": round(vals["totalRevenue"], 2), "purchase_revenue": round(vals["purchaseRevenue"], 2),
                         "ad_revenue": round(vals["totalAdRevenue"], 2),
                         "ad_impressions": int(vals[AD_IMPRESSIONS]) if AD_IMPRESSIONS in vals else None,
                         "key_events": round(vals[KEY_EVENTS], 2) if KEY_EVENTS in vals else None})
    channels.sort(key=lambda c: (-c["sessions"], c["channel"]))
    events, events_error = None, ""
    try:
        ev = _ga4_report(sess, prop, {
            "dateRanges": rng, "dimensions": [{"name": "eventName"}, {"name": "sessionDefaultChannelGroup"}, {"name": "linkDomain"}],
            "metrics": [{"name": "eventCount"}],
            "dimensionFilter": {"orGroup": {"expressions": [
                {"filter": {"fieldName": "eventName", "inListFilter": {"values": REVENUE_EVENTS}}},
                {"filter": {"fieldName": "eventName", "stringFilter": {"matchType": "PARTIAL_REGEXP", "value": AFFILIATE_EVENT, "caseSensitive": False}}},
            ]}}})
        agg: dict[tuple[str, str, str], int] = defaultdict(int)
        for row in ev:
            name, channel, host = (v["value"] for v in row["dimensionValues"])
            host = (host or "").lower().removeprefix("www.")
            agg[(_event_kind(name, host, site), name, channel)] += int(_num(row["metricValues"][0]["value"]))
        events = [{"kind": k, "event": n, "channel": c, "count": v} for (k, n, c), v in sorted(agg.items())]
    except Exception as exc:
        events_error = f"{type(exc).__name__}: {exc}"[:300]
        log(f"[{site.domain}] GA4 revenue events skipped: {events_error}")
    rec = {"property": prop, "start": str(start), "end": str(end), "aligned_with": aligned, "pulled": str(today),
           "currency": md.get("currencyCode") or None, "time_zone": md.get("timeZone") or None,
           "attribution": GA4_REVENUE_ATTRIBUTION, "metrics": metrics, "ad_impressions_available": AD_IMPRESSIONS in metrics,
           "channels": channels, "events": events}
    if events_error:
        rec["events_error"] = events_error
    store.write_json(f / "ga4_revenue.json", rec)
    _meta(site.domain, "ga4_revenue", {"source": "api", "property": prop, "start": str(start), "end": str(end),
                                       "pulled": str(today), "currency": rec["currency"], "aligned_with": aligned})
    total = sum(c["total_revenue"] for c in channels)
    log(f"[{site.domain}] GA4 revenue: {len(channels)} channels, {sum(c['sessions'] for c in channels)} sessions, "
        f"{total:.2f} {rec['currency'] or '(no currency)'} total revenue, {start}..{end} ({aligned})")
    return rec


AFFILIATE_FIELDS = ["page", "link_domain", "clicks", "sessions"]
AFFILIATE_DAYS = 28
ZERO_CLICK_MIN_SESSIONS = 10   # pages without an affiliate click are listed from this many sessions (keeps the file small)


def pull_ga4_affiliate(site: Site, sess, prop: str, today: date, log=print) -> int:
    """ga4_affiliate.csv: affiliate link clicks per page and link domain, with the page's sessions, last 28 days.

    Clicks are GA4 enhanced-measurement outbound `click` events (dimensions linkDomain, linkUrl), kept when the
    link goes to an affiliate host (aeo.page.AFFILIATE_HOST). GA4 fires that event only for links that leave the
    site, so a /go/-style link on the site itself (aeo.page.AFFILIATE_PATH, cloaked by a redirect plugin) is never
    counted: a page whose affiliate links are all such links has 0 clicks here whether or not readers click them.
    `sessions` is per page and repeats on each of a page's rows: never sum it across rows.
    Pages with sessions and no affiliate click get one row with an empty link_domain and 0 clicks.
    meta ga4_affiliate.outbound_clicks counts every outbound click, so 0 there means the clicks are not measured
    (Enhanced measurement > Outbound clicks off), not that nobody clicked."""
    from .page import AFFILIATE_HOST
    start, end = today - timedelta(days=AFFILIATE_DAYS), today - timedelta(days=1)
    rng = [{"startDate": str(start), "endDate": str(end)}]
    clicks = _ga4_report(sess, prop, {
        "dateRanges": rng, "dimensions": [{"name": "pagePath"}, {"name": "linkDomain"}, {"name": "linkUrl"}],
        "metrics": [{"name": "eventCount"}],
        "dimensionFilter": {"filter": {"fieldName": "eventName", "stringFilter": {"matchType": "EXACT", "value": "click"}}},
    })
    sessions = _ga4_report(sess, prop, {"dateRanges": rng, "dimensions": [{"name": "pagePath"}], "metrics": [{"name": "sessions"}]})
    per_page = {}
    for row in sessions:
        page = row["dimensionValues"][0]["value"]
        if page and page != "(not set)":
            per_page[page] = per_page.get(page, 0) + int(float(row["metricValues"][0]["value"]))
    agg: dict[tuple[str, str], int] = defaultdict(int)
    outbound = 0
    for row in clicks:
        page, domain, _link = (v["value"] for v in row["dimensionValues"])
        n = int(float(row["metricValues"][0]["value"]))
        outbound += n
        host = (domain or "").lower().removeprefix("www.")
        if not page or page == "(not set)" or not host or host == "(not set)":
            continue
        if site.owns(host):   # GA4 outbound clicks never cover same-site links (/go/ cloaking is not measurable)
            continue
        link = (_link or "").strip()
        # the shared definition: tracking hosts and tracking paths only, never a network's homepage or blog
        if is_affiliate(link if link.startswith("http") else f"https://{host}/", site.domain):
            agg[(page, host)] += n
    rows = [{"page": p, "link_domain": d, "clicks": n, "sessions": per_page.get(p, 0)} for (p, d), n in agg.items()]
    clicked = {p for p, _ in agg}
    rows += [{"page": p, "link_domain": "", "clicks": 0, "sessions": s} for p, s in per_page.items()
             if p not in clicked and s >= ZERO_CLICK_MIN_SESSIONS]
    rows.sort(key=lambda r: (-r["clicks"], -r["sessions"], r["page"], r["link_domain"]))
    _write_csv(folder(site.domain) / "ga4_affiliate.csv", AFFILIATE_FIELDS, rows)
    total = sum(agg.values())
    _meta(site.domain, "ga4_affiliate", {"source": "api", "property": prop, "start": str(start), "end": str(end),
                                         "pulled": str(today), "outbound_clicks": outbound, "affiliate_clicks": total})
    log(f"[{site.domain}] GA4: {total} affiliate clicks on {len(clicked)} pages in {AFFILIATE_DAYS} days ({outbound} outbound clicks)")
    return total


PAGES_90D = "ga4_pages_90d.csv"
PAGES_90D_FIELDS = ["page", "sessions", "views"]
PAGES_90D_DAYS = 90
PAGES_90D_EVERY = 7          # re-read weekly: the pruning step (aeo/modules/prune.py) is its only reader


def pull_ga4_pages_90d(site: Site, sess, props: list[str], today: date, log=print, force: bool = False) -> str:
    """ga4_pages_90d.csv: sessions and page views per page path over the last 90 days, summed over every readable
    GA4 property of the site (the pruning step asks "did anybody visit this page at all", so a second property can
    only add visits, never hide one). meta ga4_pages_90d records the window and which properties answered; a
    property that fails leaves the file's coverage `complete: false`, which the pruning step treats as no data; so does
    a thresholded answer (metadata.subjectToThresholding: GA4 withheld small counts, and a page's few visits may be
    among them). A property that answers HTTP 403 (the engine's login has no access) or a thresholded one is asked
    again weekly, not daily: neither changes without the owner. Returns "fresh" (younger than PAGES_90D_EVERY days,
    or only refused/thresholded properties missing), "ok" or "partial"."""
    f = folder(site.domain)
    meta = (store.read_json(f / "meta.json", {}) or {}).get("ga4_pages_90d") or {}
    recent = str(meta.get("pulled") or "") > str(today - timedelta(days=PAGES_90D_EVERY))
    settled = set(meta.get("failed") or []) <= set(meta.get("forbidden") or []) | set(meta.get("thresholded") or [])
    # a property added to sites.yaml since the last pull is asked at once, not after the weekly wait
    asked = {str(p) for p in (meta.get("properties") or []) + (meta.get("failed") or [])} == {str(p) for p in props}
    if not force and recent and settled and asked and ((f / PAGES_90D).exists() or not meta.get("properties")):
        return "fresh"
    end = today - timedelta(days=1)
    start = end - timedelta(days=PAGES_90D_DAYS - 1)
    body = {"dateRanges": [{"startDate": str(start), "endDate": str(end)}], "dimensions": [{"name": "pagePath"}],
            "metrics": [{"name": "sessions"}, {"name": "screenPageViews"}]}
    per: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    read, failed, forbidden, thresholded = [], [], [], []
    for prop in props:
        try:
            rows, rmeta = _ga4_report_meta(sess, prop, body)
        except Exception as exc:
            failed.append(prop)
            if getattr(getattr(exc, "response", None), "status_code", None) == 403:
                forbidden.append(prop)
                log(f"[{site.domain}] GA4 {prop}: HTTP 403, the engine's login cannot read this property: 90-day page "
                    f"visits incomplete (pruning waits); asked again in {PAGES_90D_EVERY} days")
            else:
                log(f"[{site.domain}] GA4 {prop}: 90-day page sessions failed: {type(exc).__name__}: {str(exc)[:120]}")
            continue
        for row in rows:
            page = row["dimensionValues"][0]["value"]
            if page and page != "(not set)":
                s, v = (int(float(m["value"])) for m in row["metricValues"])
                per[page][0] += s
                per[page][1] += v
        if (rmeta or {}).get("subjectToThresholding"):
            failed.append(prop)
            thresholded.append(prop)
            log(f"[{site.domain}] GA4 {prop}: 90-day page visits thresholded (small counts withheld): incomplete")
        else:
            read.append(prop)
    if read or thresholded:
        _write_csv(f / PAGES_90D, PAGES_90D_FIELDS,
                   [{"page": p, "sessions": s, "views": v} for p, (s, v) in sorted(per.items())])
    _meta(site.domain, "ga4_pages_90d", {"source": "api", "properties": read, "failed": failed, "forbidden": forbidden,
                                         "thresholded": thresholded, "start": str(start), "end": str(end),
                                         "pulled": str(today), "complete": bool(read) and not failed})
    log(f"[{site.domain}] GA4: {len(per)} pages with visits in {PAGES_90D_DAYS} days ({'+'.join(read) or 'no property read'})")
    return "partial" if failed or not read else "ok"


# ---------------- Bing Webmaster ----------------

def pull_bing(site: Site, client, user_sites: list[str], today: date, log=print, full: bool = False) -> bool:
    """Every Bing file for one site through the API (aeo/bingapi.py). False when the site is not verified.
    `full` re-pulls the per-page queries even when Bing has no newer weekly bucket."""
    from . import bingapi
    site_url = bingapi.resolve_site(site, user_sites)
    if not site_url:
        log(f"[{site.domain}] Bing: not a verified site in this Bing Webmaster account")
        return False
    meta = bingapi.pull_site(client, site, site_url, folder(site.domain), today, log=log, full=full)
    _meta(site.domain, "bing", meta)
    if meta.get("crawl_ok"):
        _meta(site.domain, "bingcrawl", {"source": "api", "pulled": str(today), "crawl_end": meta.get("crawl_end")})
    return True


# ---------------- fallback: a repository that already publishes the data ----------------

# remote path -> (local file, kind). Kinds the API already pulled this run are skipped; index rows are merged.
SIBLING_FILES = {
    "gsc/{d}/pages.csv": ("gsc_pages.csv", "gsc"),
    "gsc/{d}/queries.csv": ("gsc_queries.csv", "gsc"),
    "gsc/{d}/daily.csv": ("gsc_daily.csv", "gsc"),
    "gsc/{d}/index.csv": ("gsc_index.csv", "index"),
    "gsc/{d}/sitemaps.csv": ("gsc_sitemaps.csv", "sitemaps"),
    "bing/{d}/queries.csv": ("bing_queries.csv", "bing"),
    "bing/{d}/pages.csv": ("bing_pages.csv", "bing"),
    "bing/{d}/page_queries.csv": ("bing_page_queries.csv", "bing"),
    "bing/{d}/daily.csv": ("bing_daily.csv", "bingcrawl"),
    "bing/{d}/crawl.csv": ("bing_crawl.csv", "bingcrawl"),
    "bing/{d}/crawl_issues.csv": ("bing_crawl_issues.csv", "bingcrawl"),
    "ga4/{d}/sources.csv": ("ga4_sources.csv", "ga4"),
    "ga4/{d}/sessions.csv": ("ga4_sessions.csv", "ga4"),
}


def merge_index(old: list[dict], new: list[dict]) -> list[dict]:
    """URL Inspection rows from two sources: per URL, the most recent inspection wins."""
    rows = {norm_url(r["url"]): r for r in old if r.get("url")}
    for r in new:
        if r.get("url"):
            k = norm_url(r["url"])
            if k not in rows or (r.get("inspected") or "") >= (rows[k].get("inspected") or ""):
                rows[k] = {f: r.get(f, "") for f in INDEX_FIELDS}
    return sorted(rows.values(), key=lambda r: r["url"])


def pull_sibling(site: Site, repo: str, log=print, skip: frozenset = frozenset()) -> int:
    got = 0
    meta = {}
    for kind in [k for k in ("gsc", "ga4", "bing") if k not in skip]:
        try:
            m = requests.get(f"https://raw.githubusercontent.com/{repo}/main/data/{kind}/{site.domain}/meta.json", timeout=30)
            if m.status_code == 200:
                meta[kind] = {"source": f"github:{repo}", **{k: v for k, v in m.json().items() if k in ("property", "start", "end", "pulled", "site_url")}}
        except (requests.RequestException, ValueError):
            pass
    # never replace newer local data (an earlier API pull) with the repository's older copy
    local = store.read_json(folder(site.domain) / "meta.json", {}) or {}
    skip = set(skip)
    for kind in list(meta):
        mine, theirs = local.get(kind) or {}, meta[kind]
        if mine.get("end") and theirs.get("end") and str(mine["end"]) > str(theirs["end"]):
            skip.add(kind)
            meta.pop(kind)
    if str((local.get("bingcrawl") or {}).get("pulled") or "") > str((meta.get("bing") or {}).get("pulled") or ""):
        skip.add("bingcrawl")
    for remote, (local_name, kind) in SIBLING_FILES.items():
        # files of a dated kind without readable meta would sit under the old meta's dates: leave the old pair alone
        if kind in skip or (kind == "bingcrawl" and ("bing" in skip or "bing" not in meta)) or                 (kind in ("gsc", "ga4", "bing") and kind not in meta):
            continue
        url = f"https://raw.githubusercontent.com/{repo}/main/data/{remote.format(d=site.domain)}"
        try:
            r = requests.get(url, timeout=30)
        except requests.RequestException:
            continue
        if r.status_code == 200 and r.text.strip():
            p = folder(site.domain) / local_name
            p.parent.mkdir(parents=True, exist_ok=True)
            if kind == "index":
                _write_csv(p, INDEX_FIELDS, merge_index(_read_csv(p), csv_rows(r.text)))
            else:
                p.write_text(r.text, encoding="utf-8")
                if kind in ("sitemaps", "bingcrawl"):
                    # these files carry their own dates; record where and when they came from
                    pulled = (meta["bing"].get("pulled") or str(date.today())) if kind == "bingcrawl" else str(date.today())
                    meta[kind] = {"source": f"github:{repo}", "pulled": pulled}
            got += 1
    if got:
        for kind, value in meta.items():
            _meta(site.domain, kind, value)
        log(f"[{site.domain}] search data: {got} files from {repo}")
    return got


def _meta(domain: str, kind: str, value: dict) -> None:
    p = folder(domain) / "meta.json"
    meta = store.read_json(p, {}) or {}
    meta[kind] = value
    store.write_json(p, meta)


class _InspectBudget:
    """URL Inspection time shared by the sites of one pull, safe to use from several threads: a site starting its
    inspections takes an equal part of what is left for the sites that have not started, and gives back what it
    did not use (or owes what it overran), so time a small site does not use goes to the ones after it."""

    def __init__(self, total: float, sites: int):
        self.left, self.waiting = float(total), max(1, sites)
        self._lock = threading.Lock()

    def take(self) -> float:
        with self._lock:
            share = max(0.0, self.left) / max(1, self.waiting)
            self.waiting -= 1
            self.left -= share
            return share

    def settle(self, share: float, used: float) -> None:
        with self._lock:
            self.left += share - used


# Bing's API throttles per key: the sites' Bing pulls stay one at a time even when the rest of pull runs in parallel,
# so the key sees the same request pace as a serial run.
_BING_LOCK = threading.Lock()
# URL Inspection's 2,000 calls a day are per Search Console property: two sites on one property never inspect at once,
# so each sees the other's calls in the coordination ledger before it spends the quota.
_PROPERTY_LOCKS: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)


def pull(cfg: Config, sites: list[Site], today: date, log=print, full: bool = False,
         inspect_budget_s: float = INSPECT_BUDGET_S, workers: int = 1) -> dict[str, str]:
    """Refresh search data for `sites`. Returns {domain: what was used}, in the order of `sites`.

    URL Inspection shares `inspect_budget_s` of inspecting time across the sites: each site gets an equal part
    of what is left when its turn comes, so time a small site does not use goes to the next ones.

    `workers` > 1 pulls that many sites at once. Each site writes only its own data/search/<domain>/ files and asks
    only its own Search Console / GA4 properties; the shared pieces are guarded: the inspection time budget
    (_InspectBudget), the Bing key (_BING_LOCK), the coordination ledger (coord's own lock) and actions/runlog
    (store.LOCK). The URL Inspection quota (2,000/day) is per property, so per site."""
    budget = _InspectBudget(inspect_budget_s, len(sites))
    sess_sc = sess_ga = None
    if google_info():
        try:
            sess_sc, sess_ga = google_session(SC), google_session(GA)
        except Exception as exc:
            log(f"Google auth failed: {exc}")
    bing_client, bing_sites = None, []
    if os.environ.get("BING_API_KEY", "").strip():
        from . import bingapi
        try:
            bing_client = bingapi.shared_client()
            bing_sites = bingapi.verified_sites(bing_client)
            log(f"Bing Webmaster: {len(bing_sites)} verified sites on this key")
        except Exception as exc:
            log(f"Bing auth failed: {exc}")
            bing_client = None
    def one(site: Site) -> str:
        used = []
        try:
            if sess_sc and pull_gsc(site, sess_sc, today, log=log):
                used.append("gsc-api")
            if sess_ga and pull_ga4(site, sess_ga, today, log=log):
                used.append("ga4-api")
            if bing_client:
                with _BING_LOCK:
                    if pull_bing(site, bing_client, bing_sites, today, log=log, full=full):
                        used.append("bing-api")
        except Exception as exc:  # one site failing must not stop the rest
            log(f"[{site.domain}] API pull failed: {exc}")
        if cfg.search_data_repo:
            api = frozenset(u.split("-")[0] for u in used if u.endswith("-api"))
            if pull_sibling(site, cfg.search_data_repo, log=log, skip=api):
                used.append(f"repo:{cfg.search_data_repo}")
        if sess_sc:
            with _PROPERTY_LOCKS[site.gsc_property or site.domain]:
                share = budget.take()
                began = time.monotonic()
                try:
                    if refresh_index(site, sess_sc, today, limit=site.inspect_per_day, log=log, deadline=began + share):
                        used.append("url-inspection")
                except Exception as exc:
                    log(f"[{site.domain}] URL Inspection failed: {exc}")
                budget.settle(share, time.monotonic() - began)
            backfill_history(site, sess_sc, today, log=log)   # after inspection, outside its timed window
        archive_window(site.domain)
        try:   # every day: gsc_index.csv keeps only the newest inspection per URL, impact's log keeps the states seen
            from .modules.impact import inspection_log
            inspection_log(site.domain)
        except Exception as exc:
            log(f"[{site.domain}] inspection log not updated: {type(exc).__name__}: {exc}")
        return ", ".join(used) or "none"

    if workers > 1 and len(sites) > 1:
        def guarded(site: Site):
            try:
                return one(site), None
            except Exception as exc:   # re-raised below, after every other site finished its own pull
                return None, exc
        with ThreadPoolExecutor(max_workers=workers) as pool:
            done = list(pool.map(guarded, sites))
        for _, exc in done:
            if exc is not None:
                raise exc
        return {site.domain: used for site, (used, _) in zip(sites, done)}
    return {site.domain: one(site) for site in sites}


# ---------------- reading ----------------

def _num(v) -> float:
    try:
        return float(v or 0)
    except ValueError:
        return 0.0


@dataclass
class SearchData:
    domain: str
    pages: dict[str, dict] = field(default_factory=dict)        # norm url -> {url, clicks, impressions, position}
    queries: list[dict] = field(default_factory=list)          # GSC page x query
    bing_pages: dict[str, dict] = field(default_factory=dict)
    bing_queries: list[dict] = field(default_factory=list)
    bing_page_queries: list[dict] = field(default_factory=list)
    bing_daily: list[dict] = field(default_factory=list)       # complete daily site totals
    bing_crawl: list[dict] = field(default_factory=list)       # per day: pages crawled; in_index and code_* are running counts
    bing_issues: list[dict] = field(default_factory=list)      # URLs Bing had trouble crawling
    daily: list[dict] = field(default_factory=list)
    query_daily: list[dict] = field(default_factory=list)
    ai_referrals: list[dict] = field(default_factory=list)     # daily rows when GA4 API pulled (all AI: filtered at the pull)
    ga4_sources: list[dict] = field(default_factory=list)      # window totals per source (fallback; filter with is_ai_row)
    ga4_affiliate: list[dict] = field(default_factory=list)    # page, link_domain, clicks, sessions (28 days)
    index: dict[str, dict] = field(default_factory=dict)       # norm url -> URL Inspection row
    sitemaps: list[dict] = field(default_factory=list)         # Search Console sitemap report
    meta: dict = field(default_factory=dict)

    @property
    def has_gsc(self) -> bool:
        return bool(self.pages or self.queries)

    def page_value(self, url: str) -> float:
        """Demand for a page: clicks plus a share of impressions, Google and Bing together."""
        k = norm_url(url)
        g, b = self.pages.get(k, {}), self.bing_pages.get(k, {})
        return _num(g.get("clicks")) + _num(b.get("clicks")) + (_num(g.get("impressions")) + _num(b.get("impressions"))) / 40

    def top_query(self, url: str) -> str:
        k = norm_url(url)
        rows = [q for q in self.queries if norm_url(q["page"]) == k]
        rows.sort(key=lambda q: (-_num(q["impressions"]), -_num(q["clicks"])))
        return rows[0]["query"] if rows else ""

    def queries_for(self, url: str) -> list[dict]:
        k = norm_url(url)
        return [q for q in self.queries if norm_url(q["page"]) == k]

    def ai_sessions(self, start: date | None = None, end: date | None = None) -> int:
        if self.ai_referrals:
            return sum(int(_num(r["sessions"])) for r in self.ai_referrals
                       if (start is None or r["date"] >= str(start)) and (end is None or r["date"] <= str(end)))
        return sum(int(_num(r.get("sessions"))) for r in self.ga4_sources if is_ai_row(r))


def page_daily(domain: str) -> list[dict]:
    """gsc_page_daily.csv rows (date, page, clicks, impressions, position), oldest first. Read on demand: it is
    the biggest search file, so load() leaves it out."""
    return [{**r, "clicks": _num(r["clicks"]), "impressions": _num(r["impressions"]), "position": _num(r["position"])}
            for r in _read_csv(folder(domain) / "gsc_page_daily.csv")]


def brand_daily(domain: str) -> list[dict]:
    """gsc_brand_daily.csv rows, oldest first; empty when the property is not classified by Google."""
    return [{k: (v if k == "date" else _num(v)) for k, v in r.items()} for r in _read_csv(folder(domain) / "gsc_brand_daily.csv")]


def load(domain: str) -> SearchData:
    f = folder(domain)
    raw = store.read_json(f / "meta.json", {}) or {}
    sd = SearchData(domain=domain, meta=current_meta(domain, raw))
    for r in _read_csv(f / "gsc_pages.csv"):
        sd.pages[norm_url(r["page"])] = {"url": r["page"], "clicks": _num(r["clicks"]), "impressions": _num(r["impressions"]), "position": _num(r["position"])}
    sd.queries = [{**r, "clicks": _num(r["clicks"]), "impressions": _num(r["impressions"]), "position": _num(r["position"])} for r in _read_csv(f / "gsc_queries.csv")]
    for r in _read_csv(f / "bing_pages.csv"):
        if r.get("page"):
            sd.bing_pages[norm_url(r["page"])] = {"url": r["page"], "clicks": _num(r.get("clicks")), "impressions": _num(r.get("impressions")), "position": _num(r.get("position"))}
    sd.bing_queries = [{**r, "clicks": _num(r.get("clicks")), "impressions": _num(r.get("impressions")), "position": _num(r.get("position"))} for r in _read_csv(f / "bing_queries.csv")]
    sd.bing_page_queries = _read_csv(f / "bing_page_queries.csv")
    sd.bing_daily = sorted(_read_csv(f / "bing_daily.csv"), key=lambda r: r.get("date", ""))
    sd.bing_crawl = sorted(_read_csv(f / "bing_crawl.csv"), key=lambda r: r.get("date", ""))
    sd.bing_issues = _read_csv(f / "bing_crawl_issues.csv")
    sd.daily = _read_csv(f / "gsc_daily.csv")
    sd.query_daily = _read_csv(f / "gsc_query_daily.csv")
    configured = configured_ga4(domain)
    sd.ai_referrals = [r for r in _read_csv(f / "ai_referrals.csv")
                       if configured is None or not r.get("property") or str(r["property"]) in configured]
    sd.ga4_sources = _read_csv(f / "ga4_sources.csv")
    # an API pull's affiliate file from a property no longer configured: its meta entry is gone, the file is not read
    stale_aff = isinstance(raw.get("ga4_affiliate"), dict) and "ga4_affiliate" not in sd.meta
    sd.ga4_affiliate = [] if stale_aff else _read_csv(f / "ga4_affiliate.csv")
    sd.index = {norm_url(r["url"]): r for r in _read_csv(f / "gsc_index.csv") if r.get("url")}
    sd.sitemaps = _read_csv(f / "gsc_sitemaps.csv")
    return sd


def csv_rows(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


# ---------------- index stewardship (engine v4): stale rows, 16-month history ----------------

STALE_INDEX_FILE = "index_stale.json"   # {"updated", "urls": {norm url: {"url", "left", "stale_since"}}}


def index_leavers(domain: str, known: dict, sitemap: set, today: date, complete: bool) -> tuple[list[str], dict]:
    """URLs with an inspection row that are no longer in the sitemap: (those still owed their one re-inspection,
    the stale-label document). Only a complete sitemap read moves anything: a partial read would make every
    unread URL look gone. A URL back in the sitemap loses its label."""
    doc = store.read_json(folder(domain) / STALE_INDEX_FILE, {}) or {}
    urls = doc.get("urls") if isinstance(doc.get("urls"), dict) else {}
    doc = {"updated": doc.get("updated", ""), "urls": urls}
    if not complete:
        return [], doc
    for k in [k for k in urls if k in sitemap or k not in known]:
        urls.pop(k)
    for k, r in known.items():
        if k not in sitemap and r.get("url"):
            urls.setdefault(k, {"url": r["url"], "left": str(today), "stale_since": ""})
    todo = [e["url"] for k, e in sorted(urls.items()) if not e.get("stale_since")
            and (known.get(k) or {}).get("inspected", "") < e["left"]]
    return todo, doc


def mark_stale(domain: str, doc: dict, known: dict, today: date) -> int:
    """Label every leaver inspected since it left the sitemap as stale (from today). Returns how many are stale."""
    urls = doc.get("urls") or {}
    if not urls and not (folder(domain) / STALE_INDEX_FILE).exists():
        return 0
    for k, e in urls.items():
        if not e.get("stale_since") and (known.get(k) or {}).get("inspected", "") >= e["left"]:
            e["stale_since"] = str(today)
    store.write_json(folder(domain) / STALE_INDEX_FILE, {"updated": str(today), "urls": urls})
    return sum(1 for e in urls.values() if e.get("stale_since"))


def stale_index_keys(domain: str) -> set[str]:
    """Normalized URLs whose inspection row is stale: out of the sitemap and inspected once since. Triage, the
    link plan and the doctor leave these rows out."""
    doc = store.read_json(folder(domain) / STALE_INDEX_FILE, {}) or {}
    urls = doc.get("urls") if isinstance(doc.get("urls"), dict) else {}
    return {k for k, e in urls.items() if isinstance(e, dict) and e.get("stale_since")}


HISTORY_16M_DAYS = 486          # Search Console keeps 16 months
HISTORY_16M_EVERY = 30          # re-read monthly (the newest days also arrive daily in gsc_daily.csv)
HISTORY_16M_MAX_ROWS = 200_000  # date x page rows read for the weekly page totals; past this they are skipped
DAILY_16M_FIELDS = ["date", "clicks", "impressions", "position"]
PAGE_WEEKLY_16M_FIELDS = ["page", "week_start", "clicks", "impressions", "position"]


def _week_start(d: str) -> str:
    x = date.fromisoformat(d)
    return str(x - timedelta(days=x.weekday()))


def backfill_history(site: Site, sess, today: date, log=print) -> str:
    """The monthly 16-month Search Console backfill for one site, run by pull() after URL Inspection and its history row,
    so its requests never eat the inspection deadline. An extra: a failure is logged, never raised."""
    try:
        prop = gsc_property(sess, site)
        return pull_history_16m(sess, prop, site.domain, today, log=log) if prop else ""
    except Exception as exc:
        log(f"[{site.domain}] Search Console 16-month history skipped: {type(exc).__name__}: {exc}")
        return ""


def pull_history_16m(sess, prop: str, domain: str, today: date, log=print, force: bool = False) -> str:
    """gsc_daily_16m.csv (site totals per day, the gsc_daily.csv layout) and gsc_page_weekly_16m.csv (page totals
    per Monday-starting week) for the 16 months Search Console keeps. Read-only; once, then every
    HISTORY_16M_EVERY days or when the property changes. The weekly page file is written only when the date x page
    rows stay under HISTORY_16M_MAX_ROWS. Returns "fresh" (nothing asked), "daily" or "daily+pages"."""
    f = folder(domain)
    meta = (store.read_json(f / "meta.json", {}) or {}).get("history_16m") or {}
    if not force and meta.get("property") == prop and (f / "gsc_daily_16m.csv").exists() and \
            str(meta.get("pulled") or "") > str(today - timedelta(days=HISTORY_16M_EVERY)):
        return "fresh"
    end = today - timedelta(days=LAG)
    start = end - timedelta(days=HISTORY_16M_DAYS - 1)
    daily = [{"date": r["keys"][0], "clicks": int(r["clicks"]), "impressions": int(r["impressions"]),
              "position": round(r["position"], 2)}
             for r in _gsc_query(sess, prop, {"startDate": str(start), "endDate": str(end), "type": "web", "dataState": "final",
                                              "dimensions": ["date"]})]
    _write_csv(f / "gsc_daily_16m.csv", DAILY_16M_FIELDS, sorted(daily, key=lambda r: r["date"]))
    # weekly page totals from date x page rows, paged by hand so a large site stops at the cap instead of reading on
    url = f"https://www.googleapis.com/webmasters/v3/sites/{quote(prop, safe='')}/searchAnalytics/query"
    body = {"startDate": str(start), "endDate": str(end), "type": "web", "dataState": "final", "dimensions": ["date", "page"]}
    weeks: dict[tuple[str, str], list[float]] = {}
    got, complete = 0, True
    while True:
        r = sess.post(url, json={**body, "rowLimit": 25000, "startRow": got}, timeout=120)
        r.raise_for_status()
        batch = r.json().get("rows", [])
        for x in batch:
            w = weeks.setdefault((x["keys"][1], _week_start(x["keys"][0])), [0.0, 0.0, 0.0])
            w[0] += x["clicks"]
            w[1] += x["impressions"]
            w[2] += x["position"] * x["impressions"]
        got += len(batch)
        if len(batch) < 25000:
            break
        if got >= HISTORY_16M_MAX_ROWS:
            complete = False
            break
    if complete:
        _write_csv(f / "gsc_page_weekly_16m.csv", PAGE_WEEKLY_16M_FIELDS,
                   [{"page": p, "week_start": w, "clicks": int(c), "impressions": int(i), "position": round(pos / i, 2) if i else 0}
                    for (p, w), (c, i, pos) in sorted(weeks.items(), key=lambda kv: (kv[0][1], kv[0][0]))])
    _meta(domain, "history_16m", {"source": "api", "property": prop, "start": str(start), "end": str(end), "pulled": str(today),
                                  "days": len(daily), "page_weeks": complete})
    log(f"[{domain}] Search Console 16-month history: {len(daily)} days" + (f", {len(weeks)} page-weeks" if complete else
                                                                            f"; page totals skipped ({got}+ rows)"))
    return "daily+pages" if complete else "daily"


def daily_16m(domain: str) -> tuple[list[dict], dict]:
    """(gsc_daily_16m.csv rows oldest first, its meta). Days inside [start, end] with no row had no impressions."""
    f = folder(domain)
    meta = (store.read_json(f / "meta.json", {}) or {}).get("history_16m") or {}
    rows = [{"date": r["date"], "clicks": _num(r.get("clicks")), "impressions": _num(r.get("impressions"))}
            for r in _read_csv(f / "gsc_daily_16m.csv") if r.get("date")]
    return sorted(rows, key=lambda r: r["date"]), meta
