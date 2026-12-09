"""Bing Webmaster Tools API: search data, crawl and index data, and URL submission for owned sites.

Bing's index feeds Bing, Yahoo, DuckDuckGo, Ecosia, Microsoft Copilot and ChatGPT search, so a page
Bing has not indexed cannot be found or cited there. Key: Bing Webmaster Tools > Settings > API
access, in BING_API_KEY. One key covers every site verified in that Bing account.

The reading half is ported from douphealth/amazon-optimization `ace/bing.py`, which was checked
against all nine sites (weekly bucket offset, throttling). Files land in data/search/<domain>/ with
the same columns the sibling repository publishes, so both sources read the same way:

  bing_daily.csv          date, clicks, impressions          complete daily site totals
  bing_pages.csv          page, clicks, impressions, position the last WEEKS weekly buckets
  bing_pages_all.csv      page, clicks, impressions           every weekly bucket GetPageStats answers (~6 months)
  bing_page_weekly.csv    page, week_start, clicks, impressions   the same buckets one by one (week_start = bucket date
                          - 7: a bucket dated D covers D-7..D-1); rows with a click or an impression only (impact.py)
  bing_queries.csv        query, clicks, impressions, position
  bing_page_queries.csv   page, query, clicks, impressions, position   top queries of the busiest pages
  bing_crawl.csv          date, crawled_pages (that day), in_index and code_* (Bing's running counts of URLs)
  bing_crawl_issues.csv   url, http_code, issues, in_links  URLs Bing had trouble with
  bing_links.csv          url, count                     inbound links Bing knows per page of the site (GetLinkCounts,
                          every page of the paged answer); refreshed at most every LINKS_REFRESH_DAYS, written only
                          when every page answered (meta links_day, links_complete, links_pages, links_error)
"""
from __future__ import annotations

import csv
import json
import os
import re
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

from .config import norm_url

API = "https://ssl.bing.com/webmaster/api.svc/json/"
WEEKS = 4
QUERIES_PER_PAGE = 10
MAX_PAGE_QUERY_CALLS = 40
PAUSE = 0.3                  # a short gap between calls; the throttle retry below is what protects the key
THROTTLE_WAITS = (30, 60, 120, 240)   # waits before retrying a call Bing refused as too frequent ("ThrottleHost"/"ThrottleUser")
LINKS_REFRESH_DAYS = 7       # the inbound-link report is read again after this many days (or when missing / incomplete)
LINKS_MAX_PAGES = 50         # GetLinkCounts pages read per pull; a longer report is recorded incomplete
LINKS_FILE = "bing_links.csv"

CRAWL_ISSUES = {
    1: "redirect_301", 2: "redirect_302", 4: "4xx", 8: "5xx", 16: "blocked_by_robots", 32: "malware",
    64: "important_url_blocked_by_robots", 128: "dns_error", 256: "timeout",
}
# a page Bing could not read, as opposed to a redirect it followed
CRAWL_ERRORS = {"4xx", "5xx", "blocked_by_robots", "important_url_blocked_by_robots", "dns_error", "timeout", "malware"}
CRAWL_FIELDS = ["date", "crawled_pages", "in_index", "code_2xx", "code_301", "code_302", "code_4xx", "code_5xx",
                "crawl_errors", "blocked_by_robots", "in_links"]


def api_key() -> str:
    return os.environ.get("BING_API_KEY", "").strip()


class Throttled(RuntimeError):
    """Bing kept refusing calls for being too frequent."""


class Client:
    def __init__(self, key: str | None = None, session: requests.Session | None = None, pause: float = PAUSE,
                 waits: tuple = THROTTLE_WAITS, sleep=time.sleep):
        self.key = key or api_key()
        if not self.key:
            raise RuntimeError("BING_API_KEY is not set")
        self.session = session or requests.Session()
        self.pause, self.waits, self.sleep = pause, waits, sleep
        self.tripped = False

    def _call(self, method: str, patient: bool, send):
        if self.tripped:   # Bing kept throttling this key earlier in the run: fail fast for the rest of it
            raise Throttled(f"Bing {method} skipped: the key was throttled earlier in this run")
        last, throttled = None, False
        waits = list(self.waits if patient else ())
        for attempt in range(len(waits) + 2):
            try:
                resp = send()
            except requests.RequestException as exc:
                last, throttled = str(exc), False
            else:
                if self.pause:
                    self.sleep(self.pause)
                if resp.ok:
                    try:
                        return (resp.json() or {}).get("d")
                    except ValueError:   # an HTML error page with 200: a failure, never "no data"
                        last, throttled = f"HTTP 200 without JSON: {resp.text[:120]}", False
                        break
                last = f"HTTP {resp.status_code}: {resp.text[:200]}"
                throttled = "Throttle" in resp.text or resp.status_code == 429
                if not throttled and resp.status_code < 500:
                    break
            if throttled and waits:
                self.sleep(waits.pop(0))
            elif throttled:
                break
            elif attempt < 2:
                self.sleep(3 * (attempt + 1))
            else:
                break
        message = f"Bing {method} failed: {(last or '').replace(self.key, '<key>')}"
        if throttled and patient:
            self.tripped = True
        raise Throttled(message) if throttled else RuntimeError(message)

    def get(self, method: str, patient: bool = True, **params):
        return self._call(method, patient, lambda: self.session.get(API + method, params={"apikey": self.key, **params}, timeout=90))

    def post(self, method: str, body: dict, patient: bool = True):
        return self._call(method, patient, lambda: self.session.post(API + method, params={"apikey": self.key}, json=body, timeout=90))


_SHARED: dict[str, Client] = {}


def shared_client() -> Client:
    """One client per key for the whole run, so pull and submission share the throttle state."""
    key = api_key()
    if key not in _SHARED:
        _SHARED[key] = Client(key)
    return _SHARED[key]


def bing_date(value: str) -> date:
    """Bing's "/Date(1763596800000)/" (milliseconds since 1970, UTC) as a date."""
    ms = int(re.search(r"-?\d+", value).group())
    return datetime.fromtimestamp(ms / 1000, timezone.utc).date()


def verified_sites(client: Client) -> list[str]:
    return [s["Url"] for s in client.get("GetUserSites") or [] if s.get("IsVerified")]


def resolve_site(site, user_sites: list[str]) -> str | None:
    """The Bing site URL for a site: the configured one, or the verified site with the same host."""
    if getattr(site, "bing_site", ""):
        return site.bing_site
    host = site.domain.lower().removeprefix("www.")
    for url in user_sites:
        if norm_url(url).split("/")[0].removeprefix("www.") == host:
            return url
    return None


def aggregate(rows: list[dict], key: str, buckets: set[date]) -> dict[str, dict]:
    """Sum weekly rows per `key` over the chosen buckets; position is impression-weighted."""
    out: dict[str, dict] = defaultdict(lambda: {"clicks": 0, "impressions": 0, "_pos": 0.0})
    for r in rows:
        if bing_date(r["Date"]) not in buckets:
            continue
        e = out[r[key]]
        e["clicks"] += r.get("Clicks", 0)
        e["impressions"] += r.get("Impressions", 0)
        pos = r.get("AvgImpressionPosition", -1)
        if pos and pos > 0:
            e["_pos"] += pos * r.get("Impressions", 0)
    for e in out.values():
        e["position"] = round(e.pop("_pos") / e["impressions"], 1) if e["impressions"] else ""
    return dict(out)


def decode_issues(flags: int) -> list[str]:
    return [name for bit, name in CRAWL_ISSUES.items() if flags & bit]


def _write(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def _stored_meta(folder: Path) -> dict:
    try:
        return (json.loads((folder / "meta.json").read_text(encoding="utf-8")) or {}).get("bing") or {}
    except (FileNotFoundError, ValueError, AttributeError):
        return {}


def page_queries_current(prev: dict, site_url: str, end: str | None, folder: Path) -> bool:
    """The stored per-page queries already cover Bing's newest weekly bucket: an API pull of the same site,
    for the same window end, that finished every page, with its file still on disk."""
    path = folder / "bing_page_queries.csv"
    return bool(end and prev.get("source") == "api" and prev.get("site_url") == site_url and prev.get("end") == end
                and prev.get("page_queries_complete") and path.exists() and path.stat().st_size > 0)


def pull_site(client: Client, site, site_url: str, folder: Path, today: date, weeks: int = WEEKS, log=print,
              full: bool = False) -> dict:
    """Every Bing file for one site. Returns the meta for the "bing" key (window, totals).

    Bing's page and query stats come in weekly buckets, so most days nothing new arrives: GetPageStats and
    GetQueryStats are the probe, and the up to MAX_PAGE_QUERY_CALLS GetPageQueryStats calls run only when they show
    a bucket newer than the stored window end (or `full`). Daily totals, crawl stats and crawl issues are read
    every day."""
    prev = _stored_meta(folder)
    daily = sorted(({"date": bing_date(r["Date"]).isoformat(), "clicks": r["Clicks"], "impressions": r["Impressions"]}
                    for r in client.get("GetRankAndTrafficStats", siteUrl=site_url) or []), key=lambda r: r["date"])
    page_rows = client.get("GetPageStats", siteUrl=site_url) or []
    query_rows = client.get("GetQueryStats", siteUrl=site_url) or []
    buckets = sorted({bing_date(r["Date"]) for r in page_rows + query_rows})
    window = set(buckets[-weeks:])
    pages = aggregate(page_rows, "Query", window)
    queries = aggregate(query_rows, "Query", window)
    page_list = sorted(({"page": k, **v} for k, v in pages.items()), key=lambda r: (-r["clicks"], -r["impressions"]))
    # every weekly bucket GetPageStats answers (about 6 months): the pruning step asks "any Bing click at all"
    all_buckets = {bing_date(r["Date"]) for r in page_rows}
    pages_all = sorted(({"page": k, "clicks": v["clicks"], "impressions": v["impressions"]}
                        for k, v in aggregate(page_rows, "Query", all_buckets).items()), key=lambda r: r["page"])
    weekly = sorted(({"page": r["Query"], "week_start": str(bing_date(r["Date"]) - timedelta(days=7)),
                      "clicks": r.get("Clicks", 0), "impressions": r.get("Impressions", 0)}
                     for r in page_rows if r.get("Query") and (r.get("Clicks") or r.get("Impressions"))),
                    key=lambda r: (r["page"], r["week_start"]))
    # a weekly bucket dated D covers D-7..D-1 (checked by the sibling engine against daily totals on all nine sites)
    first, last = (min(window) - timedelta(days=7), max(window) - timedelta(days=1)) if window else (None, None)

    pq, done, failed, cut_short = [], 0, 0, False
    targets = [p["page"] for p in page_list if p["impressions"]][:MAX_PAGE_QUERY_CALLS]
    reuse = not full and page_queries_current(prev, site_url, str(last) if last else None, folder)
    if reuse:
        targets = []
        log(f"[{site.domain}] Bing: no weekly bucket after {last}; per-page queries kept from {prev.get('page_queries_pulled') or 'the last pull'}")
    for url in targets:
        try:
            rows = client.get("GetPageQueryStats", patient=False, siteUrl=site_url, page=url) or []
        except Throttled:
            log(f"[{site.domain}] Bing throttled per-page queries after {done} pages; the rest next run")
            cut_short = True   # not complete: the next run asks again even without a new bucket
            break
        except RuntimeError as exc:   # 5xx after its tries, a timeout, a 4xx: this page is missing from the file
            log(f"[{site.domain}] {exc}")
            failed += 1
            continue
        done += 1
        agg = aggregate(rows, "Query", window)
        pq += sorted(({"page": url, "query": q, **v} for q, v in agg.items() if v["impressions"]),
                     key=lambda r: (-r["clicks"], -r["impressions"]))[:QUERIES_PER_PAGE]

    try:
        crawl, issues = _crawl_set(client, site_url)
    except RuntimeError as exc:
        log(f"[{site.domain}] Bing crawl data skipped this run: {exc}")
        crawl = issues = None

    links_meta = {k: v for k, v in prev.items() if k.startswith("links_")}
    if links_due(prev, folder, today, site_url):
        rows, links_meta = pull_links(client, site_url, today)
        if links_meta["links_complete"]:
            _write(folder / LINKS_FILE, ["url", "count"], rows)
            log(f"[{site.domain}] Bing inbound links: {len(rows)} pages with links ({links_meta['links_pages']} report pages)")
        else:   # the old file (if any) stays on disk, but the meta says the newest read is not complete: readers block
            log(f"[{site.domain}] Bing inbound links incomplete: {links_meta.get('links_error')}")

    # every traffic call succeeded: write that set together (and the crawl set when it succeeded too)
    _write(folder / "bing_daily.csv", ["date", "clicks", "impressions"], daily)
    _write(folder / "bing_pages.csv", ["page", "clicks", "impressions", "position"], page_list)
    _write(folder / "bing_pages_all.csv", ["page", "clicks", "impressions"], pages_all)
    _write(folder / "bing_page_weekly.csv", ["page", "week_start", "clicks", "impressions"], weekly)
    _write(folder / "bing_queries.csv", ["query", "clicks", "impressions", "position"],
           sorted(({"query": k, **v} for k, v in queries.items()), key=lambda r: (-r["clicks"], -r["impressions"])))
    if not reuse:
        _write(folder / "bing_page_queries.csv", ["page", "query", "clicks", "impressions", "position"], pq)
    if crawl is not None:
        _write(folder / "bing_crawl.csv", CRAWL_FIELDS, crawl)
        _write(folder / "bing_crawl_issues.csv", ["url", "http_code", "issues", "in_links"], issues)

    site_clicks = sum(d["clicks"] for d in daily if first and str(first) <= d["date"] <= str(last))
    page_clicks = sum(p["clicks"] for p in page_list)
    meta = {"source": "api", "site_url": site_url, "pulled": str(today), "weeks": len(window),
            "start": str(first) if first else None, "end": str(last) if last else None,
            "pages_all_start": str(min(all_buckets) - timedelta(days=7)) if all_buckets else None,
            "pages_all_end": str(max(all_buckets) - timedelta(days=1)) if all_buckets else None,
            "pages_all_weeks": len(all_buckets),
            "daily_end": daily[-1]["date"] if daily else None, "crawl_end": crawl[-1]["date"] if crawl else None,
            "crawl_ok": crawl is not None, "site_clicks_in_window": site_clicks, "page_clicks_in_window": page_clicks,
            "page_queries_pulled": prev.get("page_queries_pulled") if reuse else str(today),
            # complete only when every page answered: a throttled or failed page means the next run asks again,
            # without waiting for a newer weekly bucket
            "page_queries_complete": True if reuse else not cut_short and not failed, **links_meta}
    errors = sum(1 for i in issues or [] if set(i["issues"].split()) & CRAWL_ERRORS)
    pq_note = "page queries kept" if reuse else f"{len(pq)} page queries" + (f" ({failed} pages failed: asked again next run)" if failed else "")
    log(f"[{site.domain}] Bing: {len(page_list)} pages, {pq_note}, {len(crawl or [])} crawl days, "
        f"{len(issues or [])} crawl-issue URLs ({errors} errors)")
    return meta


def _crawl_set(client: Client, site_url: str) -> tuple[list[dict], list[dict]]:
    """Bing's crawl stats per day and its crawl-issue URLs. The code_* columns are Bing's running counts of URLs
    in each state on that day (code_2xx exceeds the pages crawled that day), not responses that day."""
    crawl = sorted(({
        "date": bing_date(r["Date"]).isoformat(), "crawled_pages": r.get("CrawledPages", 0), "in_index": r.get("InIndex", 0),
        "code_2xx": r.get("Code2xx", 0), "code_301": r.get("Code301", 0), "code_302": r.get("Code302", 0), "code_4xx": r.get("Code4xx", 0),
        "code_5xx": r.get("Code5xx", 0), "crawl_errors": r.get("CrawlErrors", 0), "blocked_by_robots": r.get("BlockedByRobotsTxt", 0),
        "in_links": r.get("InLinks", 0),
    } for r in client.get("GetCrawlStats", siteUrl=site_url) or []), key=lambda r: r["date"])
    issues = [{"url": r["Url"], "http_code": r.get("HttpCode", ""), "issues": " ".join(decode_issues(r.get("Issues", 0) or 0)),
               "in_links": r.get("InLinks", 0)} for r in client.get("GetCrawlIssues", siteUrl=site_url) or []]
    return crawl, issues


def links_due(prev: dict, folder: Path, today: date, site_url: str | None = None) -> bool:
    """The inbound-link report needs reading: never read, the last read incomplete, the file gone, another Bing site,
    or the last complete read LINKS_REFRESH_DAYS or more ago (links move slowly; the daily pull does not spend quota
    on them)."""
    if site_url is not None and prev.get("site_url") != site_url:
        return True
    try:
        last = date.fromisoformat(str(prev.get("links_day"))[:10])
    except ValueError:
        return True
    return not (prev.get("links_complete") is True and (folder / LINKS_FILE).exists()
                and 0 <= (today - last).days < LINKS_REFRESH_DAYS)


def pull_links(client: Client, site_url: str, today: date, max_pages: int = LINKS_MAX_PAGES) -> tuple[list[dict], dict]:
    """Bing's inbound-link counts per page of the site (GetLinkCounts, paged from 0 to TotalPages - 1).
    Returns (rows [{url, count}], meta {links_day, links_complete, links_pages[, links_total_pages, links_error]}).
    Complete only when every page answered: a failed or throttled call, an answer without a Links list, or a report
    longer than `max_pages` leaves it incomplete with the reason (readers then treat the counts as unknown)."""
    counts: dict[str, int] = {}
    page, total, error = 0, None, None
    while True:
        if page >= max_pages:
            error = f"stopped at the {max_pages}-page cap of {total} report pages"
            break
        try:   # not patient: a throttled weekly read is asked again tomorrow rather than tripping the key for the run
            got = client.get("GetLinkCounts", patient=False, siteUrl=site_url, page=page)
        except RuntimeError as exc:
            error = str(exc)[:300]
            break
        if not isinstance(got, dict) or not isinstance(got.get("Links"), list):
            error = f"GetLinkCounts page {page}: unexpected answer {str(got)[:120]}"
            break
        try:
            for link in got["Links"]:
                url = str((link or {}).get("Url") or "").strip()
                if url:
                    counts[url] = max(counts.get(url, 0), int((link or {}).get("Count") or 0))
        except (AttributeError, TypeError, ValueError) as exc:
            error = f"GetLinkCounts page {page}: unreadable row ({type(exc).__name__}: {str(exc)[:80]})"
            break
        total = int(got.get("TotalPages") or 0)
        page += 1
        if page >= total:
            break
    meta = {"links_day": str(today), "links_complete": error is None, "links_pages": page}
    if total is not None:
        meta["links_total_pages"] = total
    if error:
        meta["links_error"] = error
    return sorted(({"url": u, "count": c} for u, c in counts.items()), key=lambda r: r["url"]), meta


# ---------------- URL submission (owned sites only, within Bing's quota) ----------------

def quota(client: Client, site_url: str) -> int:
    """URLs Bing will still accept today for this site (DailyQuota, which Bing lowers as you submit)."""
    q = client.get("GetUrlSubmissionQuota", siteUrl=site_url) or {}
    return int(q.get("DailyQuota") or 0)


def submit(client: Client, site_url: str, urls: list[str], batch: int = 100) -> int:
    """Submit URLs in batches; returns how many Bing accepted (a failed batch stops the rest)."""
    sent = 0
    for i in range(0, len(urls), batch):
        chunk = urls[i:i + batch]
        client.post("SubmitUrlBatch", {"siteUrl": site_url, "urlList": chunk})
        sent += len(chunk)
    return sent
