"""December 2026 search-data additions (contract C2 in docs/engine-contracts.md): date x page and branded
Search Console files, GA4's AI Assistant channel and affiliate clicks, the monetization signals built on them,
and the pull's efficiency changes (Bing probe, spread URL Inspection, Search Console coverage check).
Every API is a fake: nothing here touches the network."""
from __future__ import annotations

import csv
import threading
import time
from datetime import date, datetime, timedelta, timezone

import pytest
import requests

from aeo import bingapi, searchdata, store
from aeo.config import Config, Site, norm_url

SITE = Site(domain="example.com", name="Example", brand_names=["Example"])
DAY = date(2026, 12, 1)
PROP = "sc-domain:example.com"


def _rows(path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _days(a: str, b: str) -> list[str]:
    x, y = date.fromisoformat(a), date.fromisoformat(b)
    return [str(x + timedelta(days=i)) for i in range((y - x).days + 1)]


class Resp:
    def __init__(self, payload=None, status: int = 200, text: str = ""):
        self.payload, self.status_code, self.text = payload or {}, status, text

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error", response=self)


class FakeGoogle:
    """Answers Search Analytics, URL Inspection and GA4 runReport POSTs through `handler(url, body)`; records them."""

    def __init__(self, handler):
        self.handler, self.calls, self.lock = handler, [], threading.Lock()

    def post(self, url, json=None, timeout=None):
        with self.lock:
            self.calls.append((url, json))
        return self.handler(url, json)


# ---------------- Search Console: date x page ----------------

def _page_daily_handler(pages=("https://example.com/a/", "https://example.com/b/")):
    def handler(url, body):
        assert body["dimensions"] == ["date", "page"] and body["type"] == "web"
        rows = [{"keys": [d, p], "clicks": 1, "impressions": 10, "position": 4.123}
                for d in _days(body["startDate"], body["endDate"]) for p in pages]
        return Resp({"rows": rows[body["startRow"]:body["startRow"] + body["rowLimit"]]})
    return handler


def test_page_daily_fetches_the_window_once_then_only_new_and_settling_days(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    sess = FakeGoogle(_page_daily_handler())
    end = DAY - timedelta(days=searchdata.LAG)
    assert searchdata.pull_page_daily(sess, PROP, "example.com", end, DAY, log=lambda *a: None) == 120
    assert [(b["startDate"], b["endDate"]) for _, b in sess.calls] == [(str(end - timedelta(days=119)), str(end))]
    path = searchdata.folder("example.com") / "gsc_page_daily.csv"
    rows = _rows(path)
    assert len(rows) == 240 and list(rows[0]) == searchdata.PAGE_DAILY_FIELDS and rows[0]["position"] == "4.12"

    # the next day: only the new day and the newest days still settling are asked for; the oldest day drops out
    sess.calls.clear()
    nxt = end + timedelta(days=1)
    assert searchdata.pull_page_daily(sess, PROP, "example.com", nxt, DAY + timedelta(days=1), log=lambda *a: None) == 3
    assert [(b["startDate"], b["endDate"]) for _, b in sess.calls] == [(str(nxt - timedelta(days=2)), str(nxt))]
    rows = _rows(path)
    assert {r["date"] for r in rows} == set(_days(str(nxt - timedelta(days=119)), str(nxt))) and len(rows) == 240
    meta = store.read_json(searchdata.folder("example.com") / "meta.json")["page_daily"]
    assert meta["start"] == str(nxt - timedelta(days=119)) and meta["end"] == str(nxt) and meta["property"] == PROP

    # another property means other numbers: everything is fetched again
    sess.calls.clear()
    searchdata.pull_page_daily(sess, "https://example.com/", "example.com", nxt, DAY + timedelta(days=1), log=lambda *a: None)
    assert [(b["startDate"], b["endDate"]) for _, b in sess.calls] == [(str(nxt - timedelta(days=119)), str(nxt))]


def test_search_analytics_pages_through_25000_row_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    many = [f"https://example.com/p{i}/" for i in range(25003)]
    sess = FakeGoogle(_page_daily_handler(many))
    end = date(2026, 11, 28)
    rows = searchdata._gsc_query(sess, PROP, {"startDate": str(end), "endDate": str(end), "type": "web", "dimensions": ["date", "page"]})
    assert len(rows) == 25003 and [b["startRow"] for _, b in sess.calls] == [0, 25000]
    assert all(b["rowLimit"] == 25000 for _, b in sess.calls)


def test_page_daily_ranges_group_consecutive_days():
    d = lambda s: date.fromisoformat(s)
    assert searchdata._ranges([d("2026-11-03"), d("2026-11-01"), d("2026-11-02"), d("2026-11-09")]) == \
        [(d("2026-11-01"), d("2026-11-03")), (d("2026-11-09"), d("2026-11-09"))]


# ---------------- Search Console: branded split ----------------

def test_brand_daily_pivots_branded_and_non_branded_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)

    def handler(url, body):
        assert body["dimensions"] == ["date", "brandedClassification"] and body["startDate"] >= "2026-02-21"
        return Resp({"rows": [{"keys": ["2026-11-27", "BRANDED"], "clicks": 4, "impressions": 40, "position": 1.2},
                              {"keys": ["2026-11-27", "NON_BRANDED"], "clicks": 9, "impressions": 300, "position": 8.0},
                              {"keys": ["2026-11-28", "NON_BRANDED"], "clicks": 2, "impressions": 50, "position": 9.0}]})
    end = date(2026, 11, 28)
    assert searchdata.pull_brand_daily(FakeGoogle(handler), PROP, "example.com", end, DAY, log=lambda *a: None) == "supported"
    rows = _rows(searchdata.folder("example.com") / "gsc_brand_daily.csv")
    assert list(rows[0]) == searchdata.BRAND_FIELDS
    assert rows[0] == {"date": "2026-11-27", "branded_clicks": "4", "branded_impressions": "40",
                       "nonbranded_clicks": "9", "nonbranded_impressions": "300"}
    assert rows[1]["branded_clicks"] == "0" and rows[1]["nonbranded_impressions"] == "50"
    assert searchdata.brand_daily("example.com")[0]["nonbranded_clicks"] == 9.0
    assert store.read_json(searchdata.folder("example.com") / "meta.json")["brand"]["status"] == "supported"


@pytest.mark.parametrize("answer", [Resp(status=400, text="dimension brandedClassification is not supported"), Resp({"rows": []})])
def test_brand_daily_unsupported_is_remembered_and_retried_weekly(tmp_path, monkeypatch, answer):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    f = searchdata.folder("example.com")
    f.mkdir(parents=True)
    (f / "gsc_brand_daily.csv").write_text("date,branded_clicks\n2026-10-01,1\n", encoding="utf-8")
    sess = FakeGoogle(lambda url, body: answer)
    end = date(2026, 11, 28)
    assert searchdata.pull_brand_daily(sess, PROP, "example.com", end, DAY, log=lambda *a: None) == "unsupported"
    meta = store.read_json(f / "meta.json")["brand"]
    assert meta["status"] == "unsupported" and meta["checked"] == str(DAY) and meta["reason"]
    assert not (f / "gsc_brand_daily.csv").exists()          # absent, never an old copy that reads as current
    for later in range(1, 7):                                   # not asked again within the week
        assert searchdata.pull_brand_daily(sess, PROP, "example.com", end, DAY + timedelta(days=later), log=lambda *a: None) == "waiting"
    assert len(sess.calls) == 1
    searchdata.pull_brand_daily(sess, PROP, "example.com", end, DAY + timedelta(days=7), log=lambda *a: None)
    assert len(sess.calls) == 2
    # another property is a new question: asked at once
    searchdata.pull_brand_daily(sess, "https://example.com/", "example.com", end, DAY + timedelta(days=8), log=lambda *a: None)
    assert len(sess.calls) == 3


def test_brand_daily_outage_is_an_error_not_unsupported(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    with pytest.raises(requests.HTTPError):
        searchdata.pull_brand_daily(FakeGoogle(lambda u, b: Resp(status=503)), PROP, "example.com", date(2026, 11, 28), DAY, log=lambda *a: None)
    assert "brand" not in (store.read_json(searchdata.folder("example.com") / "meta.json", {}) or {})


def test_pull_gsc_writes_the_extras_and_survives_their_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(searchdata, "gsc_property", lambda sess, site: PROP)

    def handler(url, body):
        if "brandedClassification" in body["dimensions"]:
            return Resp(status=500)
        return Resp({"rows": []})
    logs = []
    assert searchdata.pull_gsc(SITE, FakeGoogle(handler), DAY, log=logs.append)
    f = searchdata.folder("example.com")
    assert (f / "gsc_pages.csv").exists() and (f / "gsc_page_daily.csv").exists() and not (f / "gsc_brand_daily.csv").exists()
    assert any("branded split skipped" in line for line in logs)


# ---------------- GA4: AI Assistant channel and affiliate clicks ----------------

def _ga4_row(dims, metrics):
    return {"dimensionValues": [{"value": v} for v in dims], "metricValues": [{"value": str(v)} for v in metrics]}


def test_ga4_counts_the_ai_assistant_channel_next_to_the_source_regex(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = Site(domain="example.com", ga4_properties=["123"])

    def handler(url, body):
        names = [d["name"] for d in body["dimensions"]]
        if names == ["date", "sessionSource", "landingPage", "sessionDefaultChannelGroup"]:
            exprs = body["dimensionFilter"]["orGroup"]["expressions"]
            assert {"fieldName": "sessionDefaultChannelGroup", "stringFilter": {"matchType": "EXACT", "value": "AI Assistant"}} in \
                [e["filter"] for e in exprs]
            return Resp({"rows": [_ga4_row(["20261120", "chatgpt.com", "/a/", "AI Assistant"], [3, 2, 0]),
                                  _ga4_row(["20261121", "newassistant.example", "/b/", "AI Assistant"], [2, 2, 1])], "rowCount": 2})
        return Resp({"rows": [], "rowCount": 0})          # the affiliate reports: nothing clicked
    assert searchdata.pull_ga4(site, FakeGoogle(handler), DAY, log=lambda *a: None)
    rows = _rows(searchdata.folder("example.com") / "ai_referrals.csv")
    assert list(rows[0]) == searchdata.AI_REFERRAL_FIELDS and rows[1]["channel"] == "AI Assistant"
    sd = searchdata.load("example.com")
    assert sd.ai_sessions() == 5                              # the source the regex does not know is counted too


def test_fallback_sources_count_the_ai_assistant_channel_once():
    sd = searchdata.SearchData(domain="example.com", ga4_sources=[
        {"source": "chatgpt.com", "medium": "referral", "channel": "AI Assistant", "sessions": "7"},
        {"source": "newassistant.example", "medium": "ai-assistant", "channel": "AI Assistant", "sessions": "2"},
        {"source": "perplexity", "medium": "referral", "channel": "Referral", "sessions": "1"},
        {"source": "google", "medium": "organic", "channel": "Organic Search", "sessions": "90"}])
    assert sd.ai_sessions() == 10
    assert not searchdata.is_ai_row({"source": "google", "channel": "Organic Search"})


def test_ga4_affiliate_keeps_affiliate_hosts_with_page_sessions(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    clicks = [_ga4_row(["/a/", "amazon.com", "https://www.amazon.com/dp/B01"], [5]),
              _ga4_row(["/a/", "www.amazon.com", "https://www.amazon.com/dp/B02"], [1]),
              _ga4_row(["/a/", "youtube.com", "https://youtube.com/watch"], [7]),
              _ga4_row(["/b/", "example.com", "https://example.com/go/widget"], [2]),
              _ga4_row(["(not set)", "amazon.com", ""], [9])]
    sessions = [_ga4_row(["/a/"], [100]), _ga4_row(["/b/"], [40]), _ga4_row(["/c/"], [80]), _ga4_row(["/d/"], [5])]

    def handler(url, body):
        names = [d["name"] for d in body["dimensions"]]
        if "linkDomain" in names:
            assert body["dimensionFilter"]["filter"] == {"fieldName": "eventName", "stringFilter": {"matchType": "EXACT", "value": "click"}}
            return Resp({"rows": clicks, "rowCount": len(clicks)})
        # two pages of sessions: the report is read until rowCount
        page = sessions[body["offset"]:body["offset"] + 2]
        return Resp({"rows": page, "rowCount": len(sessions)})
    sess = FakeGoogle(handler)
    monkeypatch.setattr(searchdata, "GA4_PAGE", 2)
    assert searchdata.pull_ga4_affiliate(SITE, sess, "123", DAY, log=lambda *a: None) == 6
    rows = _rows(searchdata.folder("example.com") / "ga4_affiliate.csv")
    assert list(rows[0]) == searchdata.AFFILIATE_FIELDS
    # a same-host /go/ link is not an outbound click: GA4 records none for it, so it is never counted (review7 #40)
    assert [(r["page"], r["link_domain"], r["clicks"], r["sessions"]) for r in rows] == [
        ("/a/", "amazon.com", "6", "100"), ("/c/", "", "0", "80"), ("/b/", "", "0", "40")]
    meta = store.read_json(searchdata.folder("example.com") / "meta.json")["ga4_affiliate"]
    assert meta["outbound_clicks"] == 24 and meta["affiliate_clicks"] == 6 and meta["start"] == "2026-11-03"
    assert [b.get("offset") for u, b in sess.calls if "linkDomain" not in str(b["dimensions"])] == [0, 2]


# ---------------- monetize: affiliate click-through and Amazonbot ----------------

def _monetize_setup(tmp_path, monkeypatch, outbound=30, robots="User-agent: Amazonbot\nDisallow: /\n"):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    from aeo.modules import monetize
    # v14: the engine's own read-only checks would fetch; tests never touch the network
    monkeypatch.setattr(monetize, "link_liveness", lambda site, url, day=None: {"url": url, "checked": 0, "live": 0, "dead": [],
                                                                                "unknown": 0, "error": "not fetched in tests"})
    monkeypatch.setattr(monetize, "outbound_clicks_setting", lambda site: {"enabled": None, "why": "not read in tests"})
    audit = {}
    for path, links, title in (("/a/", 3, "Best widgets"), ("/c/", 2, "Widget guide"), ("/e/", 0, "About widgets"),
                               ("/f/", 4, "Widget care")):
        url = f"https://example.com{path}"
        audit[norm_url(url)] = {"url": url, "status": 200, "kind": "article", "title": title, "affiliate_links": links,
                                "disclosure": True, "ads": False, "demand": 0}
    store.write_json(store.data("audit", "example.com.json"), audit)
    f = searchdata.folder("example.com")
    searchdata._write_csv(f / "ga4_affiliate.csv", searchdata.AFFILIATE_FIELDS, [
        {"page": "/a/", "link_domain": "amazon.com", "clicks": 12, "sessions": 300},
        {"page": "/a/", "link_domain": "shareasale.com", "clicks": 3, "sessions": 300},
        {"page": "/c/", "link_domain": "", "clicks": 0, "sessions": 120},
        {"page": "/e/", "link_domain": "", "clicks": 0, "sessions": 90},
        {"page": "/f/", "link_domain": "", "clicks": 0, "sessions": 20}])
    store.write_json(f / "meta.json", {"ga4_affiliate": {"source": "api", "start": "2026-11-03", "end": "2026-11-30",
                                                        "outbound_clicks": outbound, "affiliate_clicks": 15}})
    store.write_json(store.data("crawl", "example.com.json"), {"robots_status": 200, "robots_text": robots})
    store.write_json(store.data("monetize", "example.com.json"), {"link_targets": ["kept"], "items": []})


def _ctx():
    from aeo import llm
    from aeo.modules import Ctx
    return Ctx(cfg=Config(sites=[SITE]), day=DAY, drafter=llm.Drafter(), log=lambda *a: None, deliver=False)


def test_monetize_measures_affiliate_click_through_and_keeps_other_keys(tmp_path, monkeypatch):
    from aeo.modules import monetize
    _monetize_setup(tmp_path, monkeypatch)
    out = monetize.run(_ctx(), SITE)
    rep = store.read_json(store.data("monetize", "example.com.json"))
    assert rep["link_targets"] == ["kept"] and out["affiliate_clicks"] == 15
    aff = rep["affiliate_clicks"]
    assert aff["tracked"] and aff["amazon_clicks"] == 12
    assert aff["top"][0] == {"url": "https://example.com/a/", "clicks": 15, "sessions": 300, "ctr": 0.05,
                             "affiliate_links": 3, "link_domains": {"amazon.com": 12, "shareasale.com": 3}}
    # /c/: 120 sessions, affiliate links, no click. /e/ has no affiliate links, /f/ too few sessions
    assert [z["url"] for z in aff["zero_click"]] == ["https://example.com/c/"]
    issues = [i["issue"] for i in rep["items"] if i["url"] == "https://example.com/c/"]
    assert "120 sessions, 2 affiliate links, 0 affiliate clicks in 28 days" in issues
    lines = out["post"]["lines"]
    assert lines[0] == "*Do next*" and len(lines) <= 12
    assert any(line.startswith("Affiliate clicks (GA4, 2026-11-03 to 2026-11-30): 15 on 1 pages") for line in lines)


def test_monetize_raises_one_informational_amazon_content_partners_action(tmp_path, monkeypatch):
    from aeo.modules import monetize
    _monetize_setup(tmp_path, monkeypatch)
    monetize.run(_ctx(), SITE)
    monetize.run(_ctx(), SITE)                       # weekly reruns never duplicate it
    asks = [a for a in store.open_actions("example.com") if a["key"] == "monetize-amazon-content-partners"]
    assert len(asks) == 1
    text = asks[0]["action"]
    assert text.startswith("check eligibility for Amazon Content Partners") and "may be eligible" in text
    assert "robots.txt blocks Amazonbot" in text and asks[0]["link"] == monetize.AMAZONBOT_DOC
    assert store.read_json(store.data("monetize", "example.com.json"))["amazonbot"]["robots"] == "blocked"


def test_amazonbot_access_reads_the_stored_robots_txt():
    from aeo.modules.monetize import amazonbot_access
    assert amazonbot_access({"robots_status": 200, "robots_text": "User-agent: *\nAllow: /\n"}) == "allowed"
    assert amazonbot_access({"robots_status": 200, "robots_text": "User-agent: *\nDisallow: /\n"}) == "blocked"
    assert amazonbot_access({"robots_status": 404}) == "allowed"
    assert amazonbot_access({}) == "unknown"


def test_monetize_without_outbound_tracking_flags_tracking_not_pages(tmp_path, monkeypatch):
    from aeo.modules import monetize
    _monetize_setup(tmp_path, monkeypatch, outbound=0)
    f = searchdata.folder("example.com")
    searchdata._write_csv(f / "ga4_affiliate.csv", searchdata.AFFILIATE_FIELDS, [
        {"page": "/c/", "link_domain": "", "clicks": 0, "sessions": 700}])
    monetize.run(_ctx(), SITE)
    rep = store.read_json(store.data("monetize", "example.com.json"))
    assert rep["affiliate_clicks"]["zero_click"] == [] and not rep["affiliate_clicks"]["tracked"]
    assert any("Outbound clicks" in i["action"] for i in rep["items"])
    # no Amazon clicks measured and no Amazon hosts in the audit: no Amazon action
    assert not [a for a in store.open_actions("example.com") if a["key"] == "monetize-amazon-content-partners"]


def test_monetize_without_ga4_affiliate_data_is_unchanged(tmp_path, monkeypatch):
    from aeo.modules import monetize
    _monetize_setup(tmp_path, monkeypatch)
    (searchdata.folder("example.com") / "ga4_affiliate.csv").unlink()
    out = monetize.run(_ctx(), SITE)
    rep = store.read_json(store.data("monetize", "example.com.json"))
    assert "affiliate_clicks" not in rep and out["affiliate_clicks"] is None


# ---------------- Bing: the weekly-bucket probe ----------------

def ms(d: str) -> str:
    return f"/Date({int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp() * 1000)})/"


class CountingBing:
    key = "k"

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def get(self, method, patient=True, **params):
        self.calls.append(method)
        a = self.answers.get(method)
        if isinstance(a, Exception):
            raise a
        return a


def _bing_answers(last_bucket="2026-11-20"):
    week = [ms(last_bucket), ms("2026-11-13")]
    return {
        "GetRankAndTrafficStats": [{"Date": ms("2026-11-18"), "Clicks": 5, "Impressions": 50}],
        "GetPageStats": [{"Date": d, "Query": f"https://example.com/{p}/", "Clicks": 1, "Impressions": 10, "AvgImpressionPosition": 3}
                         for d in week for p in ("a", "b")],
        "GetQueryStats": [{"Date": week[0], "Query": "blue plants", "Clicks": 1, "Impressions": 10, "AvgImpressionPosition": 3}],
        "GetPageQueryStats": [{"Date": week[0], "Query": "blue plants", "Clicks": 1, "Impressions": 10, "AvgImpressionPosition": 3}],
        "GetCrawlStats": [{"Date": ms("2026-11-25"), "CrawledPages": 9, "InIndex": 120}],
        "GetCrawlIssues": [],
    }


def _pull(fake, folder, day, **kw):
    meta = bingapi.pull_site(fake, SITE, "https://example.com/", folder, day, log=lambda *a: None, **kw)
    store.write_json(folder / "meta.json", {"bing": meta})   # what searchdata.pull_bing does
    return meta


def test_bing_skips_per_page_queries_until_a_new_weekly_bucket(tmp_path):
    fake = CountingBing(_bing_answers())
    first = _pull(fake, tmp_path, date(2026, 11, 30))
    assert fake.calls.count("GetPageQueryStats") == 2 and first["page_queries_complete"]
    before = (tmp_path / "bing_page_queries.csv").read_text(encoding="utf-8")

    fake.calls.clear()
    second = _pull(fake, tmp_path, date(2026, 12, 1))
    assert "GetPageQueryStats" not in fake.calls
    assert {"GetCrawlStats", "GetCrawlIssues", "GetRankAndTrafficStats", "GetPageStats", "GetQueryStats"} <= set(fake.calls)
    assert (tmp_path / "bing_page_queries.csv").read_text(encoding="utf-8") == before
    assert second["page_queries_pulled"] == "2026-11-30" and second["pulled"] == "2026-12-01"

    fake.calls.clear()                                      # --full forces it
    _pull(fake, tmp_path, date(2026, 12, 1), full=True)
    assert fake.calls.count("GetPageQueryStats") == 2

    fake.calls.clear()                                      # a new bucket brings them back
    fake.answers = _bing_answers("2026-11-27")
    third = _pull(fake, tmp_path, date(2026, 12, 2))
    assert fake.calls.count("GetPageQueryStats") == 2 and third["end"] == "2026-11-26"


def test_bing_a_throttled_page_query_pass_is_finished_next_run(tmp_path):
    answers = _bing_answers()
    answers["GetPageQueryStats"] = bingapi.Throttled("ThrottleUser")
    fake = CountingBing(answers)
    assert not _pull(fake, tmp_path, date(2026, 11, 30))["page_queries_complete"]
    fake.answers = _bing_answers()
    fake.calls.clear()
    assert _pull(fake, tmp_path, date(2026, 12, 1))["page_queries_complete"]
    assert fake.calls.count("GetPageQueryStats") == 2


def test_bing_pause_is_short_because_throttling_is_retried():
    assert bingapi.PAUSE <= 0.3 and bingapi.THROTTLE_WAITS[0] >= 30


# ---------------- URL Inspection: spread, workers, budget ----------------

def test_inspection_due_dates_are_spread_per_url():
    urls = [f"https://example.com/p{i}/" for i in range(700)]
    days = [searchdata.inspect_due_days(u) for u in urls]
    assert set(days) == set(range(6, 13))
    assert max(days.count(d) for d in set(days)) < 0.25 * len(urls)    # no day takes most of them
    assert searchdata.inspect_due_days(urls[0]) == searchdata.inspect_due_days(urls[0].rstrip("/"))


def _index_setup(tmp_path, monkeypatch, urls, inspected):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    f = searchdata.folder("example.com")
    f.mkdir(parents=True, exist_ok=True)
    searchdata._write_csv(f / "gsc_index.csv", searchdata.INDEX_FIELDS,
                          [{"url": u, "inspected": inspected(u), "verdict": "PASS", "coverage": "Submitted and indexed"} for u in urls])
    store.write_json(store.data("audit", "example.com.json"), {norm_url(u): {"url": u} for u in urls})
    monkeypatch.setattr(searchdata, "gsc_property", lambda sess, site: PROP)


def test_a_batch_inspected_on_one_day_falls_due_over_a_week(tmp_path, monkeypatch):
    urls = [f"https://example.com/p{i}/" for i in range(140)]
    _index_setup(tmp_path, monkeypatch, urls, lambda u: "2026-11-27")
    due_by_day = {}
    for offset in range(5, 14):
        asked = []
        monkeypatch.setattr(searchdata, "inspect_urls", lambda sess, prop, todo, today, log=print: asked.extend(todo) or [])
        searchdata.refresh_index(SITE, object(), date(2026, 11, 27) + timedelta(days=offset), limit=1000, log=lambda *a: None)
        due_by_day[offset] = len(asked)
    assert due_by_day[5] == due_by_day[6] == 0                  # nothing is due before 7 days
    assert 0 < due_by_day[7] < len(urls) and due_by_day[13] == len(urls)
    assert sorted(due_by_day.values()) == list(due_by_day.values())


def test_a_url_the_sibling_repository_inspected_recently_is_not_asked_again(tmp_path, monkeypatch):
    urls = ["https://example.com/a/", "https://example.com/b/"]
    _index_setup(tmp_path, monkeypatch, urls, lambda u: "2026-11-01")
    sib = [{"url": urls[0], "inspected": "2026-11-30", "verdict": "PASS", "coverage": "Submitted and indexed"}]
    f = searchdata.folder("example.com")
    searchdata._write_csv(f / "gsc_index.csv", searchdata.INDEX_FIELDS,
                          searchdata.merge_index(searchdata._read_csv(f / "gsc_index.csv"), sib))
    asked = []
    monkeypatch.setattr(searchdata, "inspect_urls", lambda sess, prop, todo, today, log=print: asked.extend(todo) or [])
    searchdata.refresh_index(SITE, object(), DAY, log=lambda *a: None)
    assert asked == [urls[1]]


def _inspect_handler(delay=0.0, quota_after=None, seen=None):
    count = {"n": 0}
    lock = threading.Lock()

    def handler(url, body):
        with lock:
            count["n"] += 1
            n = count["n"]
        if seen is not None:
            seen.add(threading.get_ident())
        if delay:
            time.sleep(delay)
        if quota_after is not None and n > quota_after:
            return Resp(status=429)
        return Resp({"inspectionResult": {"indexStatusResult": {"verdict": "PASS", "coverageState": "Submitted and indexed",
                                                                 "lastCrawlTime": "2026-11-29T10:00:00Z"}}})
    return handler


def test_inspect_urls_runs_four_at_a_time_and_keeps_every_row():
    seen = set()
    urls = [f"https://example.com/p{i}/" for i in range(12)]
    rows = searchdata.inspect_urls(FakeGoogle(_inspect_handler(delay=0.02, seen=seen)), PROP, urls, DAY, log=lambda *a: None)
    assert [r["url"] for r in rows] == urls and rows[0]["last_crawl"] == "2026-11-29" and rows[0]["inspected"] == str(DAY)
    assert 1 < len(seen) <= searchdata.INSPECT_WORKERS


def test_inspect_urls_stops_at_the_quota_and_at_the_time_budget():
    urls = [f"https://example.com/p{i}/" for i in range(20)]
    logs = []
    rows = searchdata.inspect_urls(FakeGoogle(_inspect_handler(quota_after=3)), PROP, urls, DAY, log=logs.append, workers=1)
    assert len(rows) == 3 and any("quota reached after 3 URLs; 17 carried over" in line for line in logs)
    sess = FakeGoogle(_inspect_handler())
    logs.clear()
    assert searchdata.inspect_urls(sess, PROP, urls, DAY, log=logs.append, deadline=time.monotonic() - 1) == []
    assert sess.calls == [] and any("20 carried over to the next run" in line for line in logs)


def test_pull_shares_the_inspection_budget_across_sites(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(searchdata, "google_info", lambda: {"type": "service_account"})
    monkeypatch.setattr(searchdata, "google_session", lambda *scopes: object())
    monkeypatch.setattr(searchdata, "pull_gsc", lambda *a, **k: False)
    monkeypatch.setattr(searchdata, "pull_ga4", lambda *a, **k: False)
    monkeypatch.delenv("BING_API_KEY", raising=False)
    shares = []

    def fake_refresh(site, sess, today, limit=300, log=print, deadline=None):
        shares.append(deadline - time.monotonic())
        return 0
    monkeypatch.setattr(searchdata, "refresh_index", fake_refresh)
    sites = [Site(domain=f"s{i}.com") for i in range(4)]
    searchdata.pull(Config(sites=sites), sites, DAY, log=lambda *a: None, inspect_budget_s=400)
    assert len(shares) == 4 and 95 < shares[0] <= 100 and all(s <= 400 for s in shares)
    assert shares[-1] > shares[0]                               # time the first sites did not use goes to the last


# ---------------- doctor: Search Console coverage ----------------

def _doctor_site(domain, pages, sitemap, end="2026-11-28", prop=None):
    store.write_json(store.data("search", domain, "meta.json"),
                     {"gsc": {"source": "api", "end": end, "property": prop or f"https://{domain}/"}})
    searchdata._write_csv(store.data("search", domain, "gsc_pages.csv"), ["page", "clicks", "impressions", "position"],
                          [{"page": f"https://{domain}/p{i}/", "clicks": 1, "impressions": 5, "position": 3} for i in range(pages)])
    store.write_json(store.data("crawl", f"{domain}.json"), {"sitemap_urls": [f"{domain}/p{i}" for i in range(sitemap)]})


def test_doctor_flags_search_console_seeing_almost_none_of_the_sitemap(tmp_path, monkeypatch):
    from aeo.modules import doctor
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setenv("GSC_SERVICE_ACCOUNT_JSON", "{}")
    _doctor_site("blind.com", 1, 530)
    _doctor_site("fine.com", 30, 100)
    _doctor_site("tiny.com", 0, 10)
    for d in ("blind.com", "fine.com"):     # every other source fresh, so the coverage line stands alone
        meta = store.read_json(store.data("search", d, "meta.json"))
        store.write_json(store.data("search", d, "meta.json"), {**meta, "bing": {"source": "api", "end": "2026-11-26"}})
        searchdata._write_csv(store.data("search", d, "gsc_index.csv"), searchdata.INDEX_FIELDS,
                              [{"url": f"https://{d}/p0/", "inspected": "2026-11-29", "verdict": "PASS"}])
    sites = [Site(domain=d) for d in ("blind.com", "fine.com", "tiny.com")]
    doctor.run(Config(sites=sites), sites, DAY, log=lambda *a: None)
    rep = store.read_json(store.data("connections.json"))
    probs = [p for p in rep["problems"] if p["kind"] == "gsc_coverage"]
    assert len(probs) == 1 and probs[0]["sites"] == ["blind.com"]
    text = probs[0]["text"]
    assert text.startswith("Search Console: check the property type and the service account's access")
    assert "blind.com 1 of 530 sitemap URLs (0.2%, property https://blind.com/)" in text
    assert "sc-domain:" in text and "service account" in text and doctor.PROPERTY_DOC in text and "index drop" in text
    assert rep["sites"]["blind.com"]["gsc"]["status"] == "ok"      # fresh data: a coverage problem, not a freshness one
    line = doctor.freshness_line("blind.com")
    assert line.startswith("⚠ Data: Search Console sees 1 of 530 sitemap URLs")
    assert doctor.freshness_line("fine.com") == ""


def test_doctor_leaves_coverage_to_the_missing_check_when_there_is_no_data(tmp_path, monkeypatch):
    from aeo.modules import doctor
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("crawl", "none.com.json"), {"sitemap_urls": [f"none.com/p{i}" for i in range(100)]})
    site = Site(domain="none.com")
    doctor.run(Config(sites=[site]), [site], DAY, log=lambda *a: None)
    kinds = {p["kind"] for p in store.read_json(store.data("connections.json"))["problems"]}
    assert "gsc" in kinds and "gsc_coverage" not in kinds


def test_channel_summary_reconciles_unique_pages():
    from aeo.modules.monetize import channel_summary
    rows = [
        {"status": 200, "kind": "article", "affiliate_links": 1, "ads": True, "email_capture": True},
        {"status": 200, "kind": "page", "email_capture": True},
        {"status": 200, "kind": "home"},
        {"status": 404, "kind": "page", "email_capture": True},
    ]
    s = channel_summary(rows)
    assert s["pages"] == 3 and s["monetized"] == 2 and s["no_channel_pages"] == 1
    assert s["affiliate_pages"] == 1 and s["ad_pages"] == 1 and s["email_capture_pages"] == 2
    assert s["email_only_pages"] == 1 and s["multi_channel_pages"] == 1


def test_mixed_redirect_links_are_attribution_gaps_not_zero_clicks():
    from aeo.modules.monetize import affiliate_clicks, clicks_items
    url = "https://example.com/mixed/"
    audit = {norm_url(url): {"url": url, "affiliate_links": 2, "affiliate_hosts": ["example.com", "amazon.com"]}}
    aff = affiliate_clicks(SITE, [{"page": "/mixed/", "clicks": 0, "sessions": 120}], audit, {"outbound_clicks": 5})
    assert aff["zero_click"] == [] and aff["redirect_unmeasured_count"] == 1
    assert aff["redirect_unmeasured"][0]["url"] == url
    assert any("affiliate_click event" in x["action"] for x in clicks_items(SITE, aff))
