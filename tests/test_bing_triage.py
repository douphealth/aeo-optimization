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
    assert exact_key("https://example.com/a/") == exact_key("https://EXAMPLE.com/a")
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
    crawl = [{"date": f"2026-11-{d:02d}", "crawled_pages": 100, "in_index": 400, "code_5xx": 3 if d > 19 else 0} for d in range(1, 27)]
    crawl[0]["in_index"] = 400
    issues = [
        {"url": "http://example.com/about/", "http_code": "301", "issues": "redirect_301"},       # variant: not the sitemap URL
        {"url": "https://example.com/about/", "http_code": "500", "issues": "5xx"},              # failed once, 200 now
        {"url": "https://example.com/gone/", "http_code": "404", "issues": "4xx"},               # still failing
        {"url": "https://example.com/tag/x/", "http_code": "301", "issues": "redirect_301"},
    ]
    sd = _sd(bing_crawl=crawl, bing_issues=issues, bing_daily=[{"date": "2026-11-25", "clicks": "7", "impressions": "70"}],
             meta={"bing": {"source": "api", "pulled": "2026-11-27"}})
    res = bing.analyze(SITE, sd, {"sitemap_urls": sitemap}, audit, DAY)
    keys = {f["key"] for f in res["findings"]}
    assert "bing_bloat" in keys and "bing_5xx" in keys                    # 400 vs 52 sitemap URLs; 21 5xx in 700 crawled (3%)
    assert "bing_sitemap_redirects" not in keys                            # the http:// variant redirecting is normal
    assert res["sitemap_errors"][0]["url"].endswith("/gone/") and len(res["sitemap_errors"]) == 1
    assert res["sitemap_recovered"] == ["https://example.com/about/"]
    assert res["traffic"]["clicks"] == 7 and res["source"] == "api"
    bloat = next(f for f in res["findings"] if f["key"] == "bing_bloat")
    assert "http:// variants (1)" in bloat["evidence"] and "/tag/ archives (1)" in bloat["evidence"]


def test_bing_analysis_needs_data_and_stays_quiet_when_healthy():
    from aeo.modules import bing
    assert bing.analyze(SITE, _sd(), {"sitemap_urls": []}, {}, DAY) is None
    crawl = [{"date": "2026-11-25", "crawled_pages": 100, "in_index": 60, "code_5xx": 0}]
    res = bing.analyze(SITE, _sd(bing_crawl=crawl), {"sitemap_urls": [f"example.com/p{i}" for i in range(50)]}, {}, DAY)
    assert res["findings"] == []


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


def test_changed_pages_are_resubmitted(tmp_path, monkeypatch):
    from aeo.modules import bing
    monkeypatch.setattr(store, "ROOT", tmp_path)
    rows = {"example.com/a": _audit("https://example.com/a/", modified="2026-11-29")}
    sub = {exact_key("https://example.com/a/"): {"url": "https://example.com/a/", "submitted": "2026-11-10"}}
    assert bing.candidates(SITE, rows, {"sitemap_urls": ["example.com/a"]}, _sd(), sub, DAY) == ["https://example.com/a/"]
    sub[exact_key("https://example.com/a/")]["submitted"] = "2026-11-29"
    assert bing.candidates(SITE, rows, {"sitemap_urls": ["example.com/a"]}, _sd(), sub, DAY) == []


# ---------------- URL triage ----------------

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


def test_triage_keeps_variants_apart_and_rechecks_bing_codes_live():
    from aeo.modules import triage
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
    assert res["confirmed_5xx"] == []                                                     # a stale 5xx is never "confirmed"


def test_triage_does_not_requeue_what_indexation_owns():
    from aeo.modules import triage
    audit = {"example.com/b": _audit("https://example.com/b/", issues=[("noindex", "robots says noindex")])}
    res = triage.analyze(SITE, _triage_sd(), audit, technical={"example.com/b"}, day=DAY, checker=None)
    assert all(r["url"] != "https://example.com/b/" for r in triage.queue(res))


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
    fresh = Site(domain="fresh.com", name="Fresh")
    out = doctor.run(Config(sites=[SITE, fresh]), [SITE, fresh], DAY, log=lambda *a: None)
    rep = store.read_json(store.data("connections.json"))
    assert rep["sites"]["example.com"]["gsc"] == {**rep["sites"]["example.com"]["gsc"], "status": "stale", "age_days": 20, "source": "copy from o/r"}
    assert rep["sites"]["example.com"]["bing"]["status"] == "missing" and rep["sites"]["fresh.com"]["gsc"]["status"] == "ok"
    assert out["problems"] == 2 and "setup_secrets.py --search" in rep["problems"][0]["text"]
    line = doctor.freshness_line("example.com")
    assert line.startswith("⚠ Data: Search Console to Nov 10 (20d old), Bing missing")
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
    monkeypatch.setattr(fixer, "plan", lambda ctx, site, allowed: [{"url": "https://example.com/a/", "fix": "noindex", "row": {}}])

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
