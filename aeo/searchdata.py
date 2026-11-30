"""Search and analytics data: Google Search Console, Bing Webmaster and GA4 (AI referrals).

Sources, first that works wins:
 1. The official APIs, with the same secrets as the portfolio's other engines:
    GSC_SERVICE_ACCOUNT_JSON (Search Console + GA4, read-only) and BING_API_KEY.
 2. `search_data_repo` in sites.yaml: a repository that already publishes these CSVs
    (data/gsc|bing|ga4/<domain>/...), e.g. douphealth/amazon-optimization. Read-only, no secret.

Everything lands in data/search/<domain>/ as CSV plus meta.json saying where it came from.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import requests

from . import store
from .config import Config, Site, norm_url

AI_SOURCES = re.compile(r"(chatgpt\.com|chat\.openai\.com|openai|perplexity|claude\.ai|anthropic|gemini\.google|bard\.google|copilot\.microsoft|bing\.com/chat|you\.com|phind|mistral|grok|deepseek|meta\.ai)", re.I)
GA4_AI_REGEX = r"chatgpt\.com|chat\.openai\.com|perplexity|claude\.ai|gemini\.google\.com|copilot\.microsoft\.com|you\.com|phind\.com|mistral\.ai|grok\.com|deepseek|meta\.ai"
SC = "https://www.googleapis.com/auth/webmasters.readonly"
GA = "https://www.googleapis.com/auth/analytics.readonly"
LAG = 3


def folder(domain: str) -> Path:
    return store.data("search", domain)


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
    r = sess.get("https://www.googleapis.com/webmasters/v3/sites", timeout=60)
    r.raise_for_status()
    have = [e["siteUrl"] for e in r.json().get("siteEntry", []) if e.get("permissionLevel") != "siteUnverifiedUser"]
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
    return True


# ---------------- URL Inspection (index status per URL) ----------------

INDEX_FIELDS = ["url", "inspected", "verdict", "coverage", "indexing_state", "robots_txt", "page_fetch",
                "google_canonical", "user_canonical", "last_crawl", "crawled_as"]


def inspect_urls(sess, prop: str, urls: list[str], today: date, log=print) -> list[dict]:
    """Search Console URL Inspection API (read-only; quota 2,000 URLs a day per property)."""
    out = []
    for url in urls:
        try:
            r = sess.post("https://searchconsole.googleapis.com/v1/urlInspection/index:inspect",
                          json={"inspectionUrl": url, "siteUrl": prop}, timeout=60)
            if r.status_code == 429:
                log(f"URL Inspection quota reached after {len(out)} URLs")
                break
            r.raise_for_status()
        except requests.RequestException as exc:
            log(f"URL Inspection {url}: {exc}")
            continue
        s = (r.json().get("inspectionResult") or {}).get("indexStatusResult") or {}
        out.append({"url": url, "inspected": str(today), "verdict": s.get("verdict", ""), "coverage": s.get("coverageState", ""),
                    "indexing_state": s.get("indexingState", ""), "robots_txt": s.get("robotsTxtState", ""),
                    "page_fetch": s.get("pageFetchState", ""), "google_canonical": s.get("googleCanonical", ""),
                    "user_canonical": s.get("userCanonical", ""), "last_crawl": (s.get("lastCrawlTime") or "")[:10],
                    "crawled_as": s.get("crawledAs", "")})
    return out


def refresh_index(site: Site, sess, today: date, limit: int = 300, log=print) -> int:
    """Re-inspect the URLs whose index status matters most: never inspected, not indexed, then the oldest checks."""
    prop = gsc_property(sess, site)
    if not prop:
        return 0
    f = folder(site.domain)
    known = {norm_url(r["url"]): r for r in _read_csv(f / "gsc_index.csv")}
    # exact URLs: the crawler's audit rows, then earlier inspections (sitemap keys are normalized, not exact)
    exact = {norm_url(r["url"]): r["url"] for r in known.values()}
    exact.update({k: r["url"] for k, r in (store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}).items() if r.get("url")})
    live = set((store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}).get("sitemap_urls", [])) or set(exact)
    wanted = [exact[k] for k in live if k in exact]

    def rank(u: str) -> tuple:
        r = known.get(norm_url(u))
        if r is None:
            return (0, "")
        indexed = r.get("verdict") == "PASS"
        return (2 if indexed else 1, r.get("inspected", ""))
    cutoff = str(today - timedelta(days=6))
    todo = [u for u in sorted(wanted, key=rank) if (known.get(norm_url(u)) or {}).get("inspected", "") < cutoff][:limit]
    rows = inspect_urls(sess, prop, todo, today, log=log)
    for r in rows:
        known[norm_url(r["url"])] = r
    _write_csv(f / "gsc_index.csv", INDEX_FIELDS, sorted(known.values(), key=lambda r: r["url"]))
    if rows:
        _meta(site.domain, "index", {"source": "api", "property": prop, "inspected": str(today), "count": len(known)})
        log(f"[{site.domain}] URL Inspection: {len(rows)} URLs re-checked ({len(known)} known)")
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

def pull_ga4(site: Site, sess, today: date, log=print) -> bool:
    if not site.ga4_properties:
        return False
    start, end = today - timedelta(days=35), today - timedelta(days=1)
    for prop in site.ga4_properties:
        body = {
            "dateRanges": [{"startDate": str(start), "endDate": str(end)}],
            "dimensions": [{"name": "date"}, {"name": "sessionSource"}, {"name": "landingPage"}],
            "metrics": [{"name": "sessions"}, {"name": "newUsers"}, {"name": "keyEvents"}],
            "dimensionFilter": {"filter": {"fieldName": "sessionSource", "stringFilter": {"matchType": "PARTIAL_REGEXP", "value": GA4_AI_REGEX, "caseSensitive": False}}},
            "limit": 100000,
        }
        try:
            r = sess.post(f"https://analyticsdata.googleapis.com/v1beta/properties/{prop}:runReport", json=body, timeout=120)
            r.raise_for_status()
        except Exception as exc:
            log(f"[{site.domain}] GA4 {prop}: {exc}")
            continue
        rows = []
        for row in r.json().get("rows", []) or []:
            d, src, landing = (v["value"] for v in row["dimensionValues"])
            sessions, new_users, key_events = (float(v["value"]) for v in row["metricValues"])
            rows.append({"date": f"{d[:4]}-{d[4:6]}-{d[6:]}", "source": src, "landing": landing,
                         "sessions": int(sessions), "new_users": int(new_users), "key_events": int(key_events)})
        _write_csv(folder(site.domain) / "ai_referrals.csv", ["date", "source", "landing", "sessions", "new_users", "key_events"], rows)
        _meta(site.domain, "ga4", {"source": "api", "property": str(prop), "start": str(start), "end": str(end)})
        log(f"[{site.domain}] GA4: {sum(x['sessions'] for x in rows)} AI-referral sessions in 35 days ({prop})")
        return True
    return False


# ---------------- Bing Webmaster ----------------

def pull_bing(site: Site, client, user_sites: list[str], today: date, log=print) -> bool:
    """Every Bing file for one site through the API (aeo/bingapi.py). False when the site is not verified."""
    from . import bingapi
    site_url = bingapi.resolve_site(site, user_sites)
    if not site_url:
        log(f"[{site.domain}] Bing: not a verified site in this Bing Webmaster account")
        return False
    meta = bingapi.pull_site(client, site, site_url, folder(site.domain), today, log=log)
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


def pull(cfg: Config, sites: list[Site], today: date, log=print) -> dict[str, str]:
    """Refresh search data for `sites`. Returns {domain: what was used}."""
    status = {}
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
    for site in sites:
        used = []
        try:
            if sess_sc and pull_gsc(site, sess_sc, today, log=log):
                used.append("gsc-api")
            if sess_ga and pull_ga4(site, sess_ga, today, log=log):
                used.append("ga4-api")
            if bing_client and pull_bing(site, bing_client, bing_sites, today, log=log):
                used.append("bing-api")
        except Exception as exc:  # one site failing must not stop the rest
            log(f"[{site.domain}] API pull failed: {exc}")
        if cfg.search_data_repo:
            api = frozenset(u.split("-")[0] for u in used if u.endswith("-api"))
            if pull_sibling(site, cfg.search_data_repo, log=log, skip=api):
                used.append(f"repo:{cfg.search_data_repo}")
        if sess_sc:
            try:
                if refresh_index(site, sess_sc, today, limit=site.inspect_per_day, log=log):
                    used.append("url-inspection")
            except Exception as exc:
                log(f"[{site.domain}] URL Inspection failed: {exc}")
        archive_window(site.domain)
        status[site.domain] = ", ".join(used) or "none"
    return status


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
    ai_referrals: list[dict] = field(default_factory=list)     # daily rows when GA4 API pulled
    ga4_sources: list[dict] = field(default_factory=list)      # window totals per source (fallback)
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
        return sum(int(_num(r.get("sessions"))) for r in self.ga4_sources if AI_SOURCES.search(r.get("source", "")))


def load(domain: str) -> SearchData:
    f = folder(domain)
    sd = SearchData(domain=domain, meta=store.read_json(f / "meta.json", {}) or {})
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
    sd.ai_referrals = _read_csv(f / "ai_referrals.csv")
    sd.ga4_sources = _read_csv(f / "ga4_sources.csv")
    sd.index = {norm_url(r["url"]): r for r in _read_csv(f / "gsc_index.csv") if r.get("url")}
    sd.sitemaps = _read_csv(f / "gsc_sitemaps.csv")
    return sd


def csv_rows(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))
