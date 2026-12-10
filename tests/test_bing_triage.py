"""Bing (API client, pull, analysis, submission), URL triage, the connection doctor and the fixer's
action-plan gate. No network."""
from __future__ import annotations

import csv
import hashlib
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from aeo import bingapi, store
from aeo.config import Config, Site, exact_key, norm_url
from aeo.searchdata import SearchData

ROOT = Path(__file__).resolve().parents[1]
SITE = Site(domain="example.com", name="Example", brand_names=["Example"])
DAY = date(2026, 11, 30)


def ms(d: str) -> str:
    from datetime import datetime, timezone
    return f"/Date({int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp() * 1000)})/"


class FakeBing:
    """Answers Bing Webmaster API methods from a dict; records POSTs."""
    key = "k"

    def __init__(self, answers: dict, quota: int = 10):
        self.answers, self.posts, self.quota_left = answers, [], quota

    def get(self, method, patient=True, **params):
        if method == "GetUrlSubmissionQuota":
            return {"DailyQuota": self.quota_left, "MonthlyQuota": 300}
        return self.answers.get(method)

    def post(self, method, body, patient=True):
        self.posts.append((method, body))
        self.quota_left -= len(body["urlList"])


# ---------------- vendored skill scripts ----------------

def test_portfolio_scripts_are_vendored_byte_for_byte():
    manifest = json.loads((ROOT / "aeo/vendor/MANIFEST.json").read_text(encoding="utf-8"))
    for name in ("classify_url_inventory.py", "validate_action_plan.py"):
        data = (ROOT / "aeo/vendor/portfolio_growth" / name).read_bytes()
        want = manifest["files"][f"portfolio_growth/{name}"]
        assert len(data) == want["bytes"] and hashlib.sha256(data).hexdigest() == want["sha256"]
        assert data == (ROOT / ".claude/skills/portfolio-growth-command-center/scripts" / name).read_bytes()


def test_exact_key_keeps_scheme_and_www_variants_apart():
    assert exact_key("https://example.com/a/") == exact_key("https://EXAMPLE.com/a/")
    assert exact_key("https://example.com/a/") != exact_key("https://example.com/a")      # WordPress redirects /a to /a/
    assert exact_key("https://example.com") == exact_key("https://example.com/")
    assert exact_key("http://example.com/a") != exact_key("https://example.com/a")
    assert exact_key("https://www.example.com/a") != exact_key("https://example.com/a")
    assert norm_url("http://www.example.com/a/") == norm_url("https://example.com/a")   # the loose key still joins them


# ---------------- Bing API client and pull ----------------

def test_bing_date_and_weighted_aggregate():
    assert bingapi.bing_date("/Date(1763596800000)/") == date(2025, 11, 20)
    assert bingapi.bing_date("/Date(1763596800000-0800)/") == date(2025, 11, 20)
    rows = [{"Date": ms("2026-11-20"), "Query": "a", "Clicks": 2, "Impressions": 100, "AvgImpressionPosition": 4},
            {"Date": ms("2026-11-20"), "Query": "a", "Clicks": 1, "Impressions": 300, "AvgImpressionPosition": 8},
            {"Date": ms("2026-10-01"), "Query": "a", "Clicks": 50, "Impressions": 50, "AvgImpressionPosition": 1}]
    out = bingapi.aggregate(rows, "Query", {date(2026, 11, 20)})
    assert out["a"] == {"clicks": 3, "impressions": 400, "position": 7.0}      # weighted by impressions; old bucket left out
    assert bingapi.decode_issues(1 | 8) == ["redirect_301", "5xx"]


def test_client_retries_throttling_then_raises_without_leaking_the_key():
    calls = []

    class Resp:
        ok, status_code, text = False, 400, "ThrottleUser"

    class Sess:
        def get(self, url, params, timeout):
            calls.append(params)
            return Resp()
    c = bingapi.Client(key="SECRETKEY", session=Sess(), pause=0, waits=(0, 0), sleep=lambda s: None)
    with pytest.raises(bingapi.Throttled) as e:
        c.get("GetQueryStats", siteUrl="https://example.com/")
    assert len(calls) == 3 and "SECRETKEY" not in str(e.value)


def test_pull_site_writes_every_file_with_the_sibling_columns(tmp_path):
    week = [ms("2026-11-20"), ms("2026-11-13")]
    fake = FakeBing({
        "GetRankAndTrafficStats": [{"Date": ms("2026-11-18"), "Clicks": 5, "Impressions": 50}],
        "GetPageStats": [{"Date": d, "Query": "https://example.com/a/", "Clicks": 1, "Impressions": 10, "AvgImpressionPosition": 3} for d in week],
        "GetQueryStats": [{"Date": week[0], "Query": "blue plants", "Clicks": 1, "Impressions": 10, "AvgImpressionPosition": 3}],
        "GetPageQueryStats": [{"Date": week[0], "Query": "blue plants", "Clicks": 1, "Impressions": 10, "AvgImpressionPosition": 3}],
        "GetCrawlStats": [{"Date": ms("2026-11-25"), "CrawledPages": 9, "InIndex": 120, "Code5xx": 1}],
        "GetCrawlIssues": [{"Url": "https://example.com/old", "HttpCode": 404, "Issues": 4, "InLinks": 2}],
    })
    meta = bingapi.pull_site(fake, SITE, "https://example.com/", tmp_path, DAY, log=lambda *a: None)
    assert meta["start"] == "2026-11-06" and meta["end"] == "2026-11-19" and meta["crawl_end"] == "2026-11-25"
    with (tmp_path / "bing_crawl.csv").open(encoding="utf-8") as f:
        crawl = list(csv.DictReader(f))
    assert crawl[0]["in_index"] == "120" and list(crawl[0]) == bingapi.CRAWL_FIELDS
    with (tmp_path / "bing_crawl_issues.csv").open(encoding="utf-8") as f:
        assert next(csv.DictReader(f))["issues"] == "4xx"
    with (tmp_path / "bing_pages.csv").open(encoding="utf-8") as f:
        assert next(csv.DictReader(f))["clicks"] == "2"
    assert (tmp_path / "bing_page_queries.csv").exists() and (tmp_path / "bing_daily.csv").exists()


def test_resolve_site_matches_www_and_prefers_configured():
    assert bingapi.resolve_site(SITE, ["https://www.example.com/", "https://other.com/"]) == "https://www.example.com/"
    assert bingapi.resolve_site(Site(domain="example.com", name="E", bing_site="https://example.com/x/"), []) == "https://example.com/x/"
    assert bingapi.resolve_site(SITE, ["https://notexample.com/"]) is None


# ---------------- Bing analysis ----------------

def _audit(url: str, status=200, issues=(), modified="2026-11-01") -> dict:
    return {"url": url, "status": status, "issues": [{"code": c, "message": m} for c, m in issues], "modified": modified}


def _sd(**kw) -> SearchData:
    return SearchData(domain="example.com", **kw)


def test_bing_analysis_bloat_5xx_sitemap_and_exact_addresses():
    from aeo.modules import bing
    sitemap = [f"example.com/p{i}" for i in range(50)] + ["example.com/about", "example.com/gone"]
    audit = {k: _audit("https://" + k + "/") for k in sitemap}
    audit["example.com/gone"] = _audit("https://example.com/gone/", status=404)
    # code_5xx is Bing's running count of URLs in 5xx: 4 for weeks, then 20 in the last few days
    crawl = [{"date": f"2026-11-{d:02d}", "crawled_pages": 100, "in_index": 400, "code_5xx": 20 if d > 22 else 4} for d in range(1, 27)]
    issues = [
        {"url": "http://example.com/about/", "http_code": "301", "issues": "redirect_301"},       # variant: not the sitemap URL
        {"url": "https://example.com/about", "http_code": "301", "issues": "redirect_301"},       # slashless variant: normal too
        {"url": "https://example.com/about/", "http_code": "500", "issues": "5xx"},              # failed once, 200 now
        {"url": "https://example.com/gone/", "http_code": "404", "issues": "4xx"},               # still failing
        {"url": "https://example.com/tag/x/", "http_code": "301", "issues": "redirect_301"},
    ]
    sd = _sd(bing_crawl=crawl, bing_issues=issues, bing_daily=[{"date": "2026-11-25", "clicks": "7", "impressions": "70"}],
             meta={"bing": {"source": "api", "pulled": "2026-11-27"}})
    res = bing.analyze(SITE, sd, {"sitemap_urls": sitemap}, audit, DAY)
    keys = {f["key"] for f in res["findings"]}
    assert "bing_bloat" in keys and "bing_5xx" in keys                    # 400 vs 52 sitemap URLs; 5xx URLs 4 -> 20
    assert res["code_5xx"] == 20 and res["code_5xx_7d_ago"] == 4          # levels, never a 7-day sum
    assert "now records 20 URLs answering 5xx (a week ago: 4)" in next(f["action"] for f in res["findings"] if f["key"] == "bing_5xx")
    assert "bing_sitemap_redirects" not in keys                            # http:// and slashless variants redirecting is normal
    assert res["sitemap_errors"][0]["url"].endswith("/gone/") and len(res["sitemap_errors"]) == 1
    assert res["sitemap_recovered"] == ["https://example.com/about/"]
    assert res["traffic"]["clicks"] == 7 and res["source"] == "api"
    bloat = next(f for f in res["findings"] if f["key"] == "bing_bloat")
    assert "http:// variants (1)" in bloat["evidence"] and "/tag/ archives (1)" in bloat["evidence"]


def test_bing_analysis_needs_data_and_stays_quiet_when_healthy():
    from aeo.modules import bing
    assert bing.analyze(SITE, _sd(), {"sitemap_urls": []}, {}, DAY) is None
    # a steady count of 8 URLs in 5xx (frenchyfab's real shape) is not 56 "server errors in 7 days"
    crawl = [{"date": f"2026-11-{d:02d}", "crawled_pages": 600, "in_index": 60, "code_5xx": 8} for d in range(1, 27)]
    res = bing.analyze(SITE, _sd(bing_crawl=crawl), {"sitemap_urls": [f"example.com/p{i}" for i in range(50)]}, {}, DAY)
    assert res["findings"] == [] and res["code_5xx"] == 8


def test_no_sitemap_means_no_outside_sitemap_finding():
    from aeo.modules import bing
    pages = {f"example.com/p{i}": {"url": f"https://example.com/p{i}/", "clicks": 5.0, "impressions": 50.0} for i in range(12)}
    res = bing.analyze(SITE, _sd(bing_pages=pages, bing_daily=[{"date": "2026-11-25", "clicks": "1", "impressions": "1"}]),
                       {"sitemap_urls": []}, {}, DAY)
    assert not any(f["key"] == "bing_outside_sitemap" for f in res["findings"])


def test_a_sitemap_url_the_crawl_saw_redirect_is_reported_not_submitted():
    from aeo.modules import bing
    old = _audit("https://example.com/old-slug/") | {"final_url": "https://example.com/new-slug/", "redirects": 1}
    rows = {"example.com/old-slug": old, "example.com/fine": _audit("https://example.com/fine/") | {"final_url": "https://example.com/fine/", "redirects": 0}}
    state = {"sitemap_urls": list(rows)}
    issues = [{"url": "https://example.com/old-slug/", "http_code": "404", "issues": "4xx"}]
    assert bing.candidates(SITE, rows, state, _sd(bing_issues=issues), {}, DAY) == ["https://example.com/fine/"]
    res = bing.analyze(SITE, _sd(bing_issues=issues, bing_daily=[{"date": "2026-11-25", "clicks": "1", "impressions": "1"}]), state, rows, DAY)
    assert res["sitemap_recovered"] == [] and res["sitemap_errors"] == []          # reported once, as what it is
    assert "https://example.com/old-slug/" in res["sitemap_redirects"]
    # an http:// sitemap entry that answers 200 but names the https address as canonical is not submitted
    var = _audit("http://example.com/v/") | {"canonical": "https://example.com/v/"}
    assert bing.candidates(SITE, {"example.com/v": var}, {"sitemap_urls": ["example.com/v"]}, _sd(), {}, DAY) == []


def test_a_partial_sitemap_read_makes_no_outside_sitemap_finding():
    from aeo.modules import bing
    pages = {f"example.com/p{i}": {"url": f"https://example.com/p{i}/", "clicks": 5.0, "impressions": 50.0} for i in range(12)}
    sd = _sd(bing_pages=pages, bing_daily=[{"date": "2026-11-25", "clicks": "1", "impressions": "1"}])
    partial = {"sitemap_urls": ["example.com/other"], "sitemap_complete": False}
    assert not any(f["key"] == "bing_outside_sitemap" for f in bing.analyze(SITE, sd, partial, {}, DAY)["findings"])
    assert any(f["key"] == "bing_outside_sitemap" for f in bing.analyze(SITE, sd, partial | {"sitemap_complete": True}, {}, DAY)["findings"])


# ---------------- Bing submission ----------------

def test_submission_order_filters_quota_and_no_resubmission(tmp_path, monkeypatch):
    from aeo.modules import bing
    monkeypatch.setattr(store, "ROOT", tmp_path)
    bing._SITES.clear()
    rows = {
        "example.com/new": _audit("https://example.com/new/", modified="2026-11-20"),
        "example.com/older": _audit("https://example.com/older/", modified="2026-10-01"),
        "example.com/failed": _audit("https://example.com/failed/", modified="2026-09-01"),
        "example.com/noidx": _audit("https://example.com/noidx/", issues=[("noindex", "robots says noindex")]),
        "example.com/canon": _audit("https://example.com/canon/", issues=[("canonical_elsewhere", "canonical points to https://example.com/new/")]),
        "example.com/dead": _audit("https://example.com/dead/", status=404),
        "example.com/notsitemap": _audit("https://example.com/notsitemap/"),
    }
    store.write_json(store.data("audit", "example.com.json"), rows)
    store.write_json(store.data("crawl", "example.com.json"), {"sitemap_urls": [k for k in rows if k != "example.com/notsitemap"]})
    f = store.data("search", "example.com")
    f.mkdir(parents=True)
    (f / "bing_crawl_issues.csv").write_text("url,http_code,issues,in_links\nhttps://example.com/failed/,500,5xx,0\n", encoding="utf-8")
    cfg = Config(sites=[SITE], submit_to_index=True)
    ctx = SimpleNamespace(cfg=cfg, day=DAY, log=lambda *a: None)
    fake = FakeBing({"GetUserSites": [{"Url": "https://example.com/", "IsVerified": True}]}, quota=2)
    out = bing.submit_run(ctx, SITE, client=fake)
    assert out == {"submitted": 2, "waiting": 1}
    assert fake.posts[0][1]["urlList"] == ["https://example.com/failed/", "https://example.com/new/"]   # recrawl first, then newest
    fake.quota_left = 10
    assert bing.submit_run(ctx, SITE, client=fake)["submitted"] == 1                                    # only /older/ was left
    assert bing.submit_run(ctx, SITE, client=fake) == {"submitted": 0, "reason": "nothing new or changed"}
    off = SimpleNamespace(cfg=Config(sites=[SITE], submit_to_index=False), day=DAY, log=print)
    assert bing.submit_run(off, SITE, client=fake)["skipped"].startswith("submit_to_index")


def test_daily_cap_holds_across_reruns(tmp_path, monkeypatch):
    from aeo.modules import bing
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(bing, "MAX_SUBMIT_PER_DAY", 2)
    bing._SITES.clear()
    rows = {f"example.com/p{i}": _audit(f"https://example.com/p{i}/") for i in range(5)}
    store.write_json(store.data("audit", "example.com.json"), rows)
    store.write_json(store.data("crawl", "example.com.json"), {"sitemap_urls": list(rows)})
    ctx = SimpleNamespace(cfg=Config(sites=[SITE], submit_to_index=True), day=DAY, log=lambda *a: None)
    fake = FakeBing({"GetUserSites": [{"Url": "https://example.com/", "IsVerified": True}]}, quota=50)
    assert bing.submit_run(ctx, SITE, client=fake)["submitted"] == 2
    assert bing.submit_run(ctx, SITE, client=fake) == {"submitted": 0, "reason": "today's quota is used up", "waiting": 3}


def test_a_failed_user_sites_call_skips_every_site_at_once(monkeypatch):
    from aeo.modules import bing
    bing._SITES.clear()

    class Down(FakeBing):
        calls = 0

        def get(self, method, patient=True, **params):
            Down.calls += 1
            raise bingapi.Throttled("Bing GetUserSites failed: ThrottleUser")
    ctx = SimpleNamespace(cfg=Config(sites=[SITE], submit_to_index=True), day=DAY, log=lambda *a: None)
    c = Down({})
    assert bing.submit_run(ctx, SITE, client=c)["skipped"].startswith("Bing did not answer")
    assert bing.submit_run(ctx, Site(domain="other.com", name="O"), client=c)["skipped"].startswith("Bing did not answer")
    assert Down.calls == 1


def test_changed_pages_are_resubmitted(tmp_path, monkeypatch):
    from aeo.modules import bing
    monkeypatch.setattr(store, "ROOT", tmp_path)
    rows = {"example.com/a": _audit("https://example.com/a/", modified="2026-11-29")}
    sub = {exact_key("https://example.com/a/"): {"url": "https://example.com/a/", "submitted": "2026-11-10"}}
    assert bing.candidates(SITE, rows, {"sitemap_urls": ["example.com/a"]}, _sd(), sub, DAY) == ["https://example.com/a/"]
    sub[exact_key("https://example.com/a/")]["submitted"] = "2026-11-29"
    assert bing.candidates(SITE, rows, {"sitemap_urls": ["example.com/a"]}, _sd(), sub, DAY) == []


# ---------------- URL triage ----------------

def _triage_files(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    f = store.data("search", "example.com")
    f.mkdir(parents=True, exist_ok=True)
    (f / "gsc_pages.csv").write_text("page,clicks,impressions,position\nhttps://example.com/b/,4,90,8\nhttps://example.com/a/,2,30,5\n",
                                     encoding="utf-8")
    (f / "bing_pages.csv").write_text("page,clicks,impressions,position\nhttps://example.com/old/,3,20,4\n", encoding="utf-8")


def _triage_sd():
    return _sd(
        bing_issues=[{"url": "http://example.com/a/", "http_code": "301", "issues": "redirect_301"},
                     {"url": "https://example.com/old/", "http_code": "500", "issues": "5xx"},
                     {"url": "https://example.com/older/", "http_code": "500", "issues": "5xx"}],
        index={"example.com/b": {"url": "https://example.com/b/", "verdict": "NEUTRAL", "coverage": "Excluded by 'noindex' tag",
                                 "page_fetch": "SUCCESSFUL", "inspected": "2026-11-27"}},
        pages={"example.com/b": {"url": "https://example.com/b/", "clicks": 4.0, "impressions": 90.0, "position": 8.0},
               "example.com/a": {"url": "https://example.com/a/", "clicks": 2.0, "impressions": 30.0, "position": 5.0}},
        bing_pages={"example.com/old": {"url": "https://example.com/old/", "clicks": 3.0, "impressions": 20.0, "position": 4.0}})


def test_triage_keeps_variants_apart_and_rechecks_bing_codes_live(tmp_path, monkeypatch):
    from aeo.modules import triage
    _triage_files(tmp_path, monkeypatch)
    audit = {"example.com/a": _audit("https://example.com/a/"),
             "example.com/b": _audit("https://example.com/b/", issues=[("noindex", "robots says noindex")])}
    res = triage.analyze(SITE, _triage_sd(), audit, technical=set(), day=DAY,
                         checker=lambda urls: {"https://example.com/old/": 404})      # /older/ could not be fetched
    rows = {r["url"]: r for r in triage.classify(triage.finish(triage.inventory(SITE, _triage_sd(), audit), lambda u: {}))}
    assert rows["http://example.com/a/"]["triage_classification"] == "redirect"           # the variant, not the page
    assert rows["https://example.com/a/"]["triage_classification"] == "index-unknown"     # 200, never inspected
    by = {r["url"]: r for r in res["review"]}
    assert by["https://example.com/old/"]["class"] == "historical-missing" and by["https://example.com/old/"]["status_source"] == "live"
    assert by["https://example.com/older/"]["status_source"] == "bing-last-crawl"         # Bing's code, labelled as such
    assert by["https://example.com/b/"]["class"] == "suppressed-historical"
    queued = {r["url"] for r in triage.queue(res)}
    assert queued == {"https://example.com/b/", "https://example.com/old/"}               # history + a current status
    assert res["confirmed_5xx"] == [] and res["confirmed_5xx_count"] == 0               # a stale 5xx is never "confirmed"


def test_triage_lets_todays_crawl_overrule_old_google_flags(tmp_path, monkeypatch):
    from aeo.modules import triage
    _triage_files(tmp_path, monkeypatch)
    sd = _triage_sd()
    sd.index["example.com/a"] = {"url": "https://example.com/a/", "verdict": "PASS", "coverage": "Submitted and indexed",
                                 "page_fetch": "SUCCESSFUL", "user_canonical": "https://example.com/other/", "inspected": "2026-04-16"}
    audit = {"example.com/a": _audit("https://example.com/a/"),                   # today: indexable, self-canonical
             "example.com/b": _audit("https://example.com/b/")}                   # today: noindex is gone
    rows = {r["url"]: r for r in triage.classify(triage.finish(triage.inventory(SITE, sd, audit), None))}
    assert rows["https://example.com/a/"]["triage_classification"] == "healthy-indexed"
    assert rows["https://example.com/b/"]["noindex"] == "" and rows["https://example.com/b/"]["triage_classification"] != "suppressed-historical"


def test_triage_keeps_newer_google_flags_and_ignores_failed_fetches(tmp_path, monkeypatch):
    from aeo.modules import triage
    _triage_files(tmp_path, monkeypatch)
    sd = _triage_sd()                                  # Google: /b/ noindex
    sd.index["example.com/b"]["last_crawl"] = "2026-11-29"
    newer_google = {"example.com/b": _audit("https://example.com/b/") | {"checked": "2026-11-28"}}
    timed_out = {"example.com/b": _audit("https://example.com/b/", status=0) | {"checked": "2026-11-30"}}
    for audit in (newer_google, timed_out):
        rows = {r["url"]: r for r in triage.classify(triage.finish(triage.inventory(SITE, sd, audit), None))}
        assert rows["https://example.com/b/"]["triage_classification"] == "suppressed-historical"


def test_triage_a_redirect_to_a_broken_page_stays_broken(tmp_path, monkeypatch):
    from aeo.modules import triage
    _triage_files(tmp_path, monkeypatch)
    audit = {"example.com/b": _audit("https://example.com/b/", status=404) | {"final_url": "https://example.com/gone/", "redirects": 1}}
    rows = {r["url"]: r for r in triage.classify(triage.finish(triage.inventory(SITE, _triage_sd(), audit), None))}
    assert rows["https://example.com/b/"]["triage_classification"] == "historical-missing"


def test_triage_counts_a_redirected_crawl_as_a_redirect(tmp_path, monkeypatch):
    from aeo.modules import triage
    _triage_files(tmp_path, monkeypatch)
    audit = {"example.com/b": _audit("https://example.com/b/", issues=[("noindex", "robots says noindex")])
             | {"final_url": "https://example.com/new-b/", "redirects": 1}}
    rows = {r["url"]: r for r in triage.classify(triage.finish(triage.inventory(SITE, _triage_sd(), audit), None))}
    assert rows["https://example.com/b/"]["http_status"] == "301" and rows["https://example.com/b/"]["triage_classification"] == "redirect"


def test_triage_does_not_requeue_what_indexation_owns(tmp_path, monkeypatch):
    from aeo.modules import triage
    _triage_files(tmp_path, monkeypatch)
    audit = {"example.com/b": _audit("https://example.com/b/", issues=[("noindex", "robots says noindex")])}
    res = triage.analyze(SITE, _triage_sd(), audit, technical={"example.com/b"}, day=DAY, checker=None)
    assert all(r["url"] != "https://example.com/b/" for r in triage.queue(res))


# ---------------- indexation: outdated Google verdicts ----------------

def test_an_outdated_noindex_verdict_becomes_a_recrawl_and_closes_the_owner_ask(tmp_path, monkeypatch):
    from aeo.modules import indexation
    monkeypatch.setattr(store, "ROOT", tmp_path)
    row = {"url": "https://example.com/p/", "verdict": "NEUTRAL", "coverage": "Excluded by 'noindex' tag", "last_crawl": "2026-08-01",
           "inspected": "2026-11-27"}
    fixed = _audit("https://example.com/p/") | {"checked": "2026-11-29", "words": 900, "score": 80}
    still = _audit("https://example.com/p/", issues=[("noindex", "robots says noindex")]) | {"checked": "2026-11-29"}
    assert indexation.stale_verdict(row, fixed) and not indexation.stale_verdict(row, still)
    assert not indexation.stale_verdict(row | {"last_crawl": "2026-11-30"}, fixed)          # Google saw it after our crawl
    assert not indexation.stale_verdict(row, fixed | {"redirects": 1})                       # a redirect is not "fixed"
    assert not indexation.stale_verdict(row | {"coverage": "Soft 404"}, fixed)                # a soft 404 IS a 200 page
    store.add_action("example.com", "decide on 1 noindexed URLs", "index:noindex_in_sitemap", "owner", key="index-noindex_in_sitemap", when=DAY)
    sd = _sd(index={"example.com/p": row})
    res = indexation.analyze(SITE, sd, {"example.com/p": fixed}, {"sitemap_urls": ["example.com/p"]}, DAY)
    assert res["counts"].get("stale") == 1 and res["counts"].get("technical") == 0
    assert [f["key"] for f in res["findings"]] == ["stale_verdicts"] and res["pages"][0]["owner"] == "agent"
    monkeypatch.setattr(indexation, "load_search", lambda d: sd)
    monkeypatch.setattr(indexation, "publish", lambda ctx, module, site, lines: {"lines": lines})
    store.write_json(store.data("audit", "example.com.json"), {"example.com/p": fixed})
    store.write_json(store.data("crawl", "example.com.json"), {"sitemap_urls": ["example.com/p"]})
    indexation.run(SimpleNamespace(day=DAY, cfg=Config(sites=[SITE]), link=lambda p: p), SITE)
    done = {a["key"]: a["status"] for a in store.actions()}
    assert done["index-noindex_in_sitemap"] == "done" and done["index-stale_verdicts"] == "open"


def test_indexation_never_closes_asks_after_a_partial_sitemap_read(tmp_path, monkeypatch):
    from aeo.modules import indexation
    monkeypatch.setattr(store, "ROOT", tmp_path)
    row = {"url": "https://example.com/p/", "verdict": "NEUTRAL", "coverage": "Discovered - currently not indexed", "inspected": "2026-11-27"}
    sd = _sd(index={"example.com/p": row})
    monkeypatch.setattr(indexation, "load_search", lambda d: sd)
    monkeypatch.setattr(indexation, "publish", lambda ctx, module, site, lines: {"lines": lines})
    store.write_json(store.data("audit", "example.com.json"), {"example.com/p": _audit("https://example.com/p/")})
    store.write_json(store.data("crawl", "example.com.json"), {"sitemap_urls": ["example.com/p"], "sitemap_complete": False})
    store.add_action("example.com", "fix 3 sitemaps", "index:sitemap_bloat", "Eng", key="index-sitemap_bloat", when=DAY)
    indexation.run(SimpleNamespace(day=DAY, cfg=Config(sites=[SITE]), link=lambda p: p), SITE)
    assert {a["key"]: a["status"] for a in store.actions()}["index-sitemap_bloat"] == "open"


# ---------------- connection doctor ----------------

def test_doctor_reports_stale_and_missing_sources(tmp_path, monkeypatch):
    from aeo.modules import doctor
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.delenv("GSC_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("BING_API_KEY", raising=False)
    store.write_json(store.data("search", "example.com", "meta.json"),
                     {"gsc": {"source": "github:o/r", "start": "2026-10-28", "end": "2026-11-10"}})
    store.write_json(store.data("search", "fresh.com", "meta.json"),
                     {"gsc": {"source": "api", "end": "2026-11-27"}, "bing": {"source": "api", "end": "2026-11-26"}})
    (store.data("search", "fresh.com") / "gsc_index.csv").write_text(
        "url,inspected,verdict,coverage\nhttps://fresh.com/,2026-11-29,PASS,Submitted and indexed\n", encoding="utf-8")
    fresh = Site(domain="fresh.com", name="Fresh")
    out = doctor.run(Config(sites=[SITE, fresh]), [SITE, fresh], DAY, log=lambda *a: None)
    rep = store.read_json(store.data("connections.json"))
    assert rep["sites"]["example.com"]["gsc"] == {**rep["sites"]["example.com"]["gsc"], "status": "stale", "age_days": 20, "source": "copy from o/r"}
    assert rep["sites"]["example.com"]["bing"]["status"] == "missing" and rep["sites"]["fresh.com"]["gsc"]["status"] == "ok"
    texts = {p["kind"]: p["text"] for p in rep["problems"]}
    assert set(texts) == {"gsc", "bing", "url_inspection"} and out["problems"] == 3
    assert texts["gsc"].startswith("Search Console: 1 site(s) on data up to 20 days old") and "setup_secrets.py --search" in texts["gsc"]
    assert texts["bing"].startswith("Bing Webmaster: 1 site(s) on data up to 4 days old, 1 with no data") or \
        texts["bing"].startswith("Bing Webmaster: 1 with no data")
    assert "0 days old" not in texts["url_inspection"]
    # a run for one site keeps the other site's last check
    doctor.run(Config(sites=[SITE, fresh]), [fresh], DAY, log=lambda *a: None)
    assert set(store.read_json(store.data("connections.json"))["sites"]) == {"example.com", "fresh.com"}
    # with the key set, the advice changes
    monkeypatch.setenv("GSC_SERVICE_ACCOUNT_JSON", "{}")
    monkeypatch.setenv("BING_API_KEY", "x")
    doctor.run(Config(sites=[SITE, fresh]), [SITE, fresh], DAY, log=lambda *a: None)
    assert doctor.freshness_line("example.com").endswith("keys are set: check the pull step's log")
    monkeypatch.delenv("GSC_SERVICE_ACCOUNT_JSON")
    monkeypatch.delenv("BING_API_KEY")
    doctor.run(Config(sites=[SITE, fresh]), [SITE, fresh], DAY, log=lambda *a: None)
    line = doctor.freshness_line("example.com")
    assert line.startswith("⚠ Data: Search Console to Nov 10 (20d old), URL Inspection missing, Bing missing")
    assert doctor.freshness_line("fresh.com") == ""


# ---------------- fixer: the action-plan gate ----------------

def test_fixer_action_plan_passes_the_skill_validator():
    from aeo.modules import fixer
    ctx = SimpleNamespace(day=DAY)
    jobs = [{"url": "https://example.com/a/", "fix": "faq_schema"}, {"url": "https://example.com/b/", "fix": "internal_links"}]
    check = fixer.validate_plan(fixer.action_plan(ctx, SITE, jobs))
    assert check["status"] == "ready" and check["errors"] == [] and check["warnings"] == []


def test_fixer_blocks_a_destructive_plan_before_any_write(tmp_path, monkeypatch):
    from aeo.modules import fixer
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(fixer, "auth_for", lambda domain: ("u", "p"))
    monkeypatch.setattr(fixer, "plan", lambda ctx, site, allowed, *a: [{"url": "https://example.com/a/", "fix": "noindex", "row": {}}])

    def no_wp(*a, **k):
        raise AssertionError("WordPress must not be touched")
    monkeypatch.setattr(fixer, "WordPress", no_wp)
    ctx = SimpleNamespace(cfg=Config(sites=[SITE], auto_fix=["noindex"]), day=DAY, log=lambda *a: None)
    out = fixer.run(ctx, Site(domain="example.com", name="E", wordpress=True), apply=True)
    assert out["applied"] == 0 and "safety check" in out["reason"]
    saved = store.read_json(store.data("fixes", "plans", f"example.com-{DAY}.json"))
    assert saved["validation"]["status"] == "blocked"


def test_fixer_gate_fails_closed_when_the_validator_cannot_run(monkeypatch):
    from aeo.modules import fixer
    monkeypatch.setattr(fixer, "VALIDATOR", Path("does-not-exist.py"))
    assert fixer.validate_plan([{"target": "x"}])["status"] == "blocked"


# ---------------- sibling repository fallback and setup ----------------

def test_sibling_bing_crawl_files_are_skipped_when_the_api_pulled_bing(tmp_path, monkeypatch):
    from aeo import searchdata
    monkeypatch.setattr(store, "ROOT", tmp_path)
    fetched = []

    class R:
        def __init__(self, url):
            self.url, self.status_code = url, 200
            self.text = json.dumps({"pulled": "2026-11-27", "start": "2026-10-23", "end": "2026-11-19"}) if url.endswith("meta.json") else "date,x\n2026-11-25,1\n"

        def json(self):
            return json.loads(self.text)
    monkeypatch.setattr(searchdata.requests, "get", lambda url, timeout: fetched.append(url) or R(url))
    searchdata.pull_sibling(SITE, "o/r", log=lambda *a: None, skip=frozenset({"bing"}))
    assert not any("/bing/" in u for u in fetched)
    fetched.clear()
    searchdata.pull_sibling(SITE, "o/r", log=lambda *a: None)
    assert any(u.endswith("bing/example.com/crawl.csv") for u in fetched)
    meta = store.read_json(store.data("search", "example.com", "meta.json"))
    assert meta["bingcrawl"]["pulled"] == "2026-11-27" and (store.data("search", "example.com") / "bing_crawl.csv").exists()


def test_sibling_copy_never_overwrites_newer_local_bing_data(tmp_path, monkeypatch):
    from aeo import searchdata
    monkeypatch.setattr(store, "ROOT", tmp_path)
    f = store.data("search", "example.com")
    f.mkdir(parents=True)
    (f / "bing_crawl.csv").write_text("date,in_index\n2026-11-29,9\n", encoding="utf-8")
    store.write_json(f / "meta.json", {"bing": {"source": "api", "pulled": "2026-11-29", "end": "2026-11-26"},
                                       "bingcrawl": {"source": "api", "pulled": "2026-11-29"}})

    class R:
        def __init__(self, url):
            self.status_code = 200
            self.text = json.dumps({"pulled": "2026-11-27", "start": "2026-10-23", "end": "2026-11-19"}) if url.endswith("meta.json") else "date,x\n2026-11-25,1\n"

        def json(self):
            return json.loads(self.text)
    monkeypatch.setattr(searchdata.requests, "get", lambda url, timeout: R(url))
    searchdata.pull_sibling(SITE, "o/r", log=lambda *a: None)
    meta = store.read_json(f / "meta.json")
    assert meta["bing"]["source"] == "api" and meta["bing"]["end"] == "2026-11-26"
    assert (f / "bing_crawl.csv").read_text(encoding="utf-8").startswith("date,in_index")


def test_a_failed_crawl_call_keeps_the_traffic_files(tmp_path):
    week = ms("2026-11-20")

    class Half(FakeBing):
        def get(self, method, patient=True, **params):
            if method == "GetCrawlIssues":
                raise RuntimeError("Bing GetCrawlIssues failed: HTTP 500")
            return super().get(method, patient, **params)
    fake = Half({"GetRankAndTrafficStats": [{"Date": ms("2026-11-18"), "Clicks": 5, "Impressions": 50}],
                 "GetPageStats": [{"Date": week, "Query": "https://example.com/a/", "Clicks": 1, "Impressions": 10}],
                 "GetQueryStats": [], "GetCrawlStats": [{"Date": ms("2026-11-25"), "InIndex": 1}]})
    meta = bingapi.pull_site(fake, SITE, "https://example.com/", tmp_path, DAY, log=lambda *a: None)
    assert meta["crawl_ok"] is False and (tmp_path / "bing_daily.csv").exists() and not (tmp_path / "bing_crawl.csv").exists()


def test_bing_client_treats_html_200_as_failure_and_trips_after_throttling():
    class Html:
        ok, status_code, text = True, 200, "<html>maintenance</html>"

        def json(self):
            raise ValueError("not json")

    class Sess:
        def get(self, url, params, timeout):
            return Html()
    c = bingapi.Client(key="k", session=Sess(), pause=0, waits=(), sleep=lambda s: None)
    with pytest.raises(RuntimeError, match="without JSON"):
        c.get("GetCrawlIssues", siteUrl="x")

    class Throttle:
        ok, status_code, text = False, 400, "ThrottleHost"
    calls = []

    class Sess2:
        def get(self, url, params, timeout):
            calls.append(1)
            return Throttle()
    c2 = bingapi.Client(key="k", session=Sess2(), pause=0, waits=(0,), sleep=lambda s: None)
    with pytest.raises(bingapi.Throttled):
        c2.get("GetQueryStats", siteUrl="x")
    n = len(calls)
    with pytest.raises(bingapi.Throttled, match="throttled earlier"):
        c2.get("GetPageStats", siteUrl="x")
    assert len(calls) == n                                                    # no further calls, no further waits


def _setup_module():
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location("setup_secrets", ROOT / "infra" / "setup_secrets.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["setup_secrets"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_setup_reads_the_service_account_key_in_every_common_wrapping():
    mod = _setup_module()
    key = {"type": "service_account", "client_email": "x@p.iam.gserviceaccount.com",
           "private_key": "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n", "project_id": "p"}
    plain = json.dumps(key, indent=2)
    cases = {
        "as is": plain,
        "bom": "\ufeff" + plain,
        "doubled": 'GSC service account "' + plain.replace('"', '""') + '"',          # spreadsheet / CSV export
        "escaped": "GSC_SERVICE_ACCOUNT_JSON=\"" + json.dumps(key).replace('"', '\\"') + "\"",   # quoted .env line
        "in a note": "Bing key: abc123\n\nGoogle:\n" + plain + "\n\nother notes {not json}",
    }
    for name, text in cases.items():
        info, how = mod.extract_service_account(text)
        assert info == key, name
    assert mod.extract_service_account("Bing key: abc123")[0] is None
    assert mod.extract_service_account('{"client_email": "x", "private_key": "not a key"}')[0] is None
    assert "abc" not in mod.extract_service_account(cases["doubled"])[1]                       # the note never echoes values


def test_setup_offers_only_read_only_data_keys_to_sibling_repos(monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("setup_secrets", ROOT / "infra" / "setup_secrets.py")
    mod = importlib.util.module_from_spec(spec)
    import sys
    sys.modules["setup_secrets"] = mod
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "readers", lambda repo: {"GSC_SERVICE_ACCOUNT_JSON", "WP_AUTH_EXAMPLE_COM", "INDEXNOW_KEY"} if repo == "o/a" else set())
    cache: dict = {}
    assert mod.sibling_targets("GSC_SERVICE_ACCOUNT_JSON", ("o/a", "o/b"), cache) == ["o/a"]
    assert mod.sibling_targets("WP_AUTH_EXAMPLE_COM", ("o/a",), cache) == []     # write access is never shared
    assert mod.sibling_targets("INDEXNOW_KEY", ("o/a",), cache) == []


def test_fixer_reports_faq_markup_the_live_page_never_shows(tmp_path, monkeypatch):
    """A post that holds FAQPage while its live page shows none is reported (one owner action per site),
    never given a second copy."""
    from aeo.http import Fetched
    from aeo.modules import fixer
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(fixer, "auth_for", lambda domain: ("u", "p"))
    monkeypatch.setattr(fixer, "validate_plan", lambda actions: {"status": "ready"})
    jobs = [{"url": f"https://example.com/{p}/", "fix": "faq_schema", "row": {"faq_pairs": [["Q1?", "A1"], ["Q2?", "A2"]]}}
            for p in ("hidden", "shown")]
    monkeypatch.setattr(fixer, "plan", lambda ctx, site, allowed, *a: jobs)
    raw = '<p>Text</p><script type="application/ld+json">{"@type":"FAQPage"}</script>'

    class WP:
        def __init__(self, *a):
            pass

        def find(self, url):
            return {"id": 7, "kind": "posts", "raw": raw}

        def save(self, *a):
            raise AssertionError("must not save")
    monkeypatch.setattr(fixer, "WordPress", WP)
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua: Fetched(url=url, status=200,
                        text="<html>no markup</html>" if "hidden" in url else '<script>{"@type":"FAQPage"}</script>'))
    ctx = SimpleNamespace(cfg=Config(sites=[SITE], auto_fix=["faq_schema"]), day=DAY, log=lambda *a: None, owner="owner")
    out = fixer.run(ctx, Site(domain="example.com", name="E", wordpress=True), apply=True)
    assert out["applied"] == 0
    assert [r["detail"] for r in out["log"]] == [fixer.HIDDEN_FAQ, "FAQPage already in the post"]
    acts = [a for a in store.actions() if a["site"] == "example.com"]
    assert len(acts) == 1 and acts[0]["action"].startswith("1 post has FAQPage markup") and acts[0]["link"] == "https://example.com/hidden/"
