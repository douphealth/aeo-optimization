"""Revenue per organic visit from GA4 (aeo/searchdata.pull_ga4_revenue + aeo/modules/revenue.py).

The pull covers exactly the Search Console window and records the property's currency; the module reports
measured / not_tracked / owner_set / no_ga4 / missing and never turns missing revenue into 0. Every API is a fake:
nothing here touches the network."""
from __future__ import annotations

from datetime import date

import pytest
import requests

from aeo import searchdata, store
from aeo.config import Config, Site
from aeo.llm import Drafter
from aeo.modules import Ctx, revenue

DAY = date(2026, 12, 3)
GSC = {"source": "api", "property": "sc-domain:example.com", "start": "2026-11-03", "end": "2026-11-30"}


class Resp:
    def __init__(self, payload=None, status: int = 200):
        self.payload, self.status_code = payload or {}, status

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error", response=self)


class FakeGoogle:
    def __init__(self, handler):
        self.handler, self.calls = handler, []

    def post(self, url, json=None, timeout=None):
        self.calls.append((url, json))
        return self.handler(url, json)


def _row(dims, metrics):
    return {"dimensionValues": [{"value": v} for v in dims], "metricValues": [{"value": str(v)} for v in metrics]}


def _names(body, key):
    return [x["name"] for x in body.get(key, [])]


def _site(domain="example.com", ga4=("123",), **kw):
    return Site(domain=domain, ga4_properties=list(ga4), **kw)


def _channel(name, sessions, total=0.0, purchase=0.0, ad=0.0, impressions=None):
    return {"channel": name, "sessions": sessions, "total_revenue": total, "purchase_revenue": purchase,
            "ad_revenue": ad, "ad_impressions": impressions}


def _rec(channels, currency="USD", start="2026-11-03", end="2026-11-30", events=()):
    return {"property": "123", "start": start, "end": end, "aligned_with": "gsc", "pulled": str(DAY), "currency": currency,
            "time_zone": "America/New_York", "attribution": searchdata.GA4_REVENUE_ATTRIBUTION, "channels": list(channels),
            "events": None if events is None else list(events)}


def _setup(tmp_path, monkeypatch, domain="example.com", rec=None, gsc=GSC, monetize=None):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    meta = {"gsc": gsc} if gsc else {}
    if rec is not None:
        store.write_json(searchdata.folder(domain) / "ga4_revenue.json", rec)
        meta["ga4_revenue"] = {"source": "api", "start": rec["start"], "end": rec["end"], "currency": rec["currency"]}
    store.write_json(searchdata.folder(domain) / "meta.json", meta)
    if monetize is not None:
        store.write_json(store.data("monetize", f"{domain}.json"), {"summary": monetize})


def _ctx(*sites):
    return Ctx(cfg=Config(sites=list(sites)), day=DAY, drafter=Drafter(), log=lambda *a: None, deliver=False)


# ---------------- the pull ----------------

def _revenue_handler(channel_rows, currency="USD", ad_400=False, events=(), events_fail=False):
    def handler(url, body):
        dims, mets = _names(body, "dimensions"), _names(body, "metrics")
        if dims == ["sessionDefaultChannelGroup"]:
            if ad_400 and "publisherAdImpressions" in mets:
                return Resp({"error": {"code": 400}}, status=400)
            rows = [r if "publisherAdImpressions" in mets else {**r, "metricValues": r["metricValues"][:4]} for r in channel_rows]
            return Resp({"rows": rows, "rowCount": len(rows), "metadata": {"currencyCode": currency, "timeZone": "Europe/Athens"}})
        if dims == ["eventName", "sessionDefaultChannelGroup", "linkDomain"]:
            if events_fail:
                return Resp(status=500)
            return Resp({"rows": list(events), "rowCount": len(events)})
        return Resp({"rows": [], "rowCount": 0})     # the AI-referral and affiliate reports
    return handler


def test_pull_covers_the_search_console_window_and_records_currency(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    site = _site()
    channels = [_row(["Organic Search"], [1000, 25.5, 5.5, 20, 4000]), _row(["Direct"], [300, 2, 0, 2, 900])]
    events = [_row(["click", "Organic Search", "amazon.com"], [40]), _row(["click", "Organic Search", "www.example.com"], [3]),
              _row(["affiliate_click", "Organic Search", "(not set)"], [7]), _row(["purchase", "Direct", "(not set)"], [1])]
    sess = FakeGoogle(_revenue_handler(channels, events=events))
    rec = searchdata.pull_ga4_revenue(site, sess, "123", DAY, log=lambda *a: None)
    bodies = [b for _, b in sess.calls]
    assert all(b["dateRanges"] == [{"startDate": "2026-11-03", "endDate": "2026-11-30"}] for b in bodies)
    assert _names(bodies[0], "metrics") == ["sessions", "totalRevenue", "purchaseRevenue", "totalAdRevenue", "publisherAdImpressions",
                                             "keyEvents"]
    saved = store.read_json(searchdata.folder("example.com") / "ga4_revenue.json")
    assert saved == rec and saved["currency"] == "USD" and saved["aligned_with"] == "gsc"
    assert saved["attribution"] == "GA4 session default channel group, property reporting attribution model"
    assert saved["channels"][0] == {"channel": "Organic Search", "sessions": 1000, "total_revenue": 25.5,
                                    "purchase_revenue": 5.5, "ad_revenue": 20.0, "ad_impressions": 4000,
                                    "key_events": None}   # the fake answers no keyEvents column: not pulled, never 0
    kinds = {(e["kind"], e["event"], e["channel"]): e["count"] for e in saved["events"]}
    assert kinds == {("outbound_click", "click", "Organic Search"): 40, ("other_click", "click", "Organic Search"): 3,
                     ("affiliate_event", "affiliate_click", "Organic Search"): 7, ("purchase", "purchase", "Direct"): 1}
    meta = store.read_json(searchdata.folder("example.com") / "meta.json")
    assert meta["ga4_revenue"]["start"] == "2026-11-03" and meta["ga4_revenue"]["currency"] == "USD"
    assert meta["gsc"] == GSC                                         # the Search Console entry is untouched


def test_pull_without_a_search_console_window_uses_the_same_28_day_rule(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, gsc=None)
    sess = FakeGoogle(_revenue_handler([_row(["Organic Search"], [10, 0, 0, 0, 0])]))
    rec = searchdata.pull_ga4_revenue(_site(), sess, "123", DAY, log=lambda *a: None)
    assert (rec["start"], rec["end"], rec["aligned_with"]) == ("2026-11-03", "2026-11-30", "computed")


def test_pull_drops_only_the_ad_impressions_metric_on_a_400(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    sess = FakeGoogle(_revenue_handler([_row(["Organic Search"], [500, 3, 0, 3, 0])], ad_400=True))
    rec = searchdata.pull_ga4_revenue(_site(), sess, "123", DAY, log=lambda *a: None)
    assert rec["ad_impressions_available"] is False and rec["channels"][0]["ad_impressions"] is None
    assert rec["channels"][0]["total_revenue"] == 3.0
    assert len([1 for _, b in sess.calls if _names(b, "dimensions") == ["sessionDefaultChannelGroup"]]) == 2


def test_pull_never_replaces_a_newer_window(tmp_path, monkeypatch):
    newer = _rec([_channel("Organic Search", 9, 1.0)], start="2026-11-04", end="2026-12-01")
    _setup(tmp_path, monkeypatch, rec=newer)
    sess = FakeGoogle(_revenue_handler([_row(["Organic Search"], [1, 0, 0, 0, 0])]))
    assert searchdata.pull_ga4_revenue(_site(), sess, "123", DAY, log=lambda *a: None) is None
    assert sess.calls == []
    assert store.read_json(searchdata.folder("example.com") / "ga4_revenue.json") == newer


def test_events_failure_keeps_revenue_and_marks_events_not_pulled(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    sess = FakeGoogle(_revenue_handler([_row(["Organic Search"], [100, 1, 0, 1, 50])], events_fail=True))
    rec = searchdata.pull_ga4_revenue(_site(), sess, "123", DAY, log=lambda *a: None)
    assert rec["events"] is None and "500" in rec["events_error"] and rec["channels"][0]["sessions"] == 100


def test_a_failing_revenue_pull_never_breaks_the_ga4_pull(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)

    def handler(url, body):
        if _names(body, "dimensions") == ["sessionDefaultChannelGroup"]:
            return Resp(status=503)
        if "landingPage" in _names(body, "dimensions"):
            return Resp({"rows": [_row(["20261120", "chatgpt.com", "/a/", "AI Assistant"], [3, 2, 0])], "rowCount": 1})
        return Resp({"rows": [], "rowCount": 0})
    logs = []
    assert searchdata.pull_ga4(_site(), FakeGoogle(handler), DAY, log=logs.append)
    assert searchdata.load("example.com").ai_sessions() == 3
    assert not (searchdata.folder("example.com") / "ga4_revenue.json").exists()
    assert any("GA4 revenue skipped" in l for l in logs)


# ---------------- the module ----------------

def test_measured_revenue_per_organic_visit(tmp_path, monkeypatch):
    rec = _rec([_channel("Organic Search", 1000, 25.0, 5.0, 20.0, 4000), _channel("Direct", 400, 4.0, 0, 4.0, 1000)],
               events=[{"kind": "outbound_click", "event": "click", "channel": "Organic Search", "count": 12}])
    _setup(tmp_path, monkeypatch, rec=rec, monetize={"affiliate_pages": 0, "ad_pages": 30})
    site = _site()
    res = revenue.run(_ctx(site), site)
    assert res["status"] == "measured" and res["revenue_per_organic_visit"] == 0.025 and res["currency"] == "USD"
    saved = store.read_json(store.data("revenue", "example.com.json"))
    assert saved["period"] == {"start": "2026-11-03", "end": "2026-11-30", "aligned_with": "gsc", "days": 28}
    assert saved["attribution"] == "GA4 session default channel group, property reporting attribution model"
    assert saved["organic"]["revenue"] == {"total": 25.0, "purchase": 5.0, "ad": 20.0, "subscription_net_of_refunds": 0.0}
    assert saved["lower_bound"] is False and saved["tracking_gaps"] == []
    vpv = revenue.value_per_visit(site)
    assert vpv["value"] == 0.025 and vpv["source"] == "measured" and vpv["currency"] == "USD"
    assert vpv["period"]["start"] == "2026-11-03" and vpv["label"].startswith("measured")
    assert res["post"]["lines"][0] == "*Do next*" and len(res["post"]["lines"]) <= 12


def test_zero_organic_revenue_on_a_tracking_property_is_a_measured_zero(tmp_path, monkeypatch):
    rec = _rec([_channel("Organic Search", 800), _channel("Direct", 200, 12.5, 12.5, 0)])
    _setup(tmp_path, monkeypatch, rec=rec)
    site = _site()
    res = revenue.run(_ctx(site), site)
    assert res["status"] == "measured" and res["revenue_per_organic_visit"] == 0.0
    assert revenue.value_per_visit(site)["value"] == 0.0


def test_not_tracked_is_missing_never_zero(tmp_path, monkeypatch):
    rec = _rec([_channel("Organic Search", 800, impressions=0), _channel("Direct", 200, impressions=0)])
    _setup(tmp_path, monkeypatch, rec=rec, monetize={"affiliate_pages": 0, "ad_pages": 0})
    site = _site()
    res = revenue.run(_ctx(site), site)
    saved = store.read_json(store.data("revenue", "example.com.json"))
    assert res["status"] == "not_tracked" and res["revenue_per_organic_visit"] is None
    assert saved["organic"]["sessions"] == 800 and saved["organic"]["revenue"] is None   # sessions measured, revenue missing
    assert saved["all_channels"]["revenue"] is None and saved["value_per_visit"] is None
    assert [g["key"] for g in saved["tracking_gaps"]] == ["no_revenue_tracking"]
    assert revenue.value_per_visit(site) is None


def test_ad_impressions_without_ad_revenue_are_not_a_revenue_measurement(tmp_path, monkeypatch):
    rec = _rec([_channel("Organic Search", 800, impressions=5000)])
    _setup(tmp_path, monkeypatch, rec=rec, monetize={"affiliate_pages": 0, "ad_pages": 40})
    res = revenue.assess(_site(), rec, ("2026-11-03", "2026-11-30"), {"affiliate_pages": 0, "ad_pages": 40})
    assert res["status"] == "not_tracked" and res["revenue_per_organic_visit"] is None
    gap = next(g for g in res["tracking_gaps"] if g["key"] == "no_ad_revenue_link")
    assert "40 pages carry ad code" in gap["evidence"] and "5000 ad impressions" in gap["evidence"]


def test_affiliate_sites_are_a_labelled_lower_bound_and_unmeasured_clicks_are_a_gap(tmp_path, monkeypatch):
    rec = _rec([_channel("Organic Search", 1000, 10.0, 0, 10.0, 3000)], events=[])
    _setup(tmp_path, monkeypatch, rec=rec, monetize={"affiliate_pages": 120, "ad_pages": 300})
    site = _site()
    revenue.run(_ctx(site), site)
    saved = store.read_json(store.data("revenue", "example.com.json"))
    assert saved["status"] == "measured" and saved["revenue_per_organic_visit"] == 0.01
    assert saved["lower_bound"] is True and saved["excludes"] == ["affiliate commissions"]
    keys = [g["key"] for g in saved["tracking_gaps"]]
    assert keys == ["no_affiliate_click_events", "affiliate_commissions_not_measured"]
    vpv = revenue.value_per_visit(site)
    assert vpv["lower_bound"] is True and "lower bound" in vpv["label"]


def test_misaligned_window_is_refused(tmp_path, monkeypatch):
    rec = _rec([_channel("Organic Search", 1000, 25.0, 0, 25.0)], start="2026-11-02", end="2026-11-29")
    _setup(tmp_path, monkeypatch, rec=rec)
    site = _site()
    res = revenue.run(_ctx(site), site)
    saved = store.read_json(store.data("revenue", "example.com.json"))
    assert res["status"] == "missing" and res["revenue_per_organic_visit"] is None and saved["organic"] is None
    assert "window mismatch" in saved["reason"] and saved["tracking_gaps"][0]["key"] == "window_mismatch"
    assert revenue.value_per_visit(site) is None


def test_a_measured_record_is_not_reused_once_search_console_moves_on(tmp_path, monkeypatch):
    rec = _rec([_channel("Organic Search", 1000, 25.0, 0, 25.0)])
    _setup(tmp_path, monkeypatch, rec=rec)
    site = _site()
    revenue.run(_ctx(site), site)
    assert revenue.value_per_visit(site)["value"] == 0.025
    store.write_json(searchdata.folder("example.com") / "meta.json", {"gsc": {**GSC, "start": "2026-11-04", "end": "2026-12-01"}})
    assert revenue.value_per_visit(site) is None


def test_no_ga4(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, domain="nog.example", monetize={"affiliate_pages": 1, "ad_pages": 0})
    site = _site("nog.example", ga4=())
    res = revenue.run(_ctx(site), site)
    saved = store.read_json(store.data("revenue", "nog.example.json"))
    assert res["status"] == "no_ga4" and saved["revenue_per_organic_visit"] is None and saved["organic"] is None
    assert [g["key"] for g in saved["tracking_gaps"]] == ["no_ga4", "affiliate_commissions_not_measured"]


def test_ga4_configured_but_not_pulled_is_missing_and_uses_the_affiliate_report(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, monetize={"affiliate_pages": 45, "ad_pages": 1})
    meta = store.read_json(searchdata.folder("example.com") / "meta.json")
    meta["ga4_affiliate"] = {"start": "2026-11-05", "end": "2026-12-02", "outbound_clicks": 0, "affiliate_clicks": 0}
    store.write_json(searchdata.folder("example.com") / "meta.json", meta)
    site = _site()
    res = revenue.run(_ctx(site), site)
    saved = store.read_json(store.data("revenue", "example.com.json"))
    assert res["status"] == "missing" and "not pulled" in saved["reason"]
    gap = next(g for g in saved["tracking_gaps"] if g["key"] == "no_affiliate_click_events")
    assert "2026-11-05..2026-12-02 (ga4_affiliate)" in gap["evidence"]


def test_owner_set_wins_and_is_labelled(tmp_path, monkeypatch):
    rec = _rec([_channel("Organic Search", 1000, 25.0, 0, 25.0)])
    _setup(tmp_path, monkeypatch, rec=rec)
    site = _site(value_per_visit=0.04)
    res = revenue.run(_ctx(site), site)
    saved = store.read_json(store.data("revenue", "example.com.json"))
    assert res["status"] == "owner_set" and saved["ga4_status"] == "measured"
    assert saved["revenue_per_organic_visit"] == 0.025                     # the measurement is kept next to it
    assert "owner input" in saved["reason"] and saved["value_per_visit"]["source"] == "owner_set"
    vpv = revenue.value_per_visit(site)
    assert vpv["value"] == 0.04 and vpv["source"] == "owner_set" and "not measured" in vpv["label"] and vpv["currency"] is None


def test_mixed_currencies_are_never_added_together(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    a, b, c = _site("a.example"), _site("b.example"), _site("c.example")
    for s, cur, sess, total in ((a, "USD", 1000, 20.0), (b, "EUR", 500, 10.0), (c, "USD", 1000, 10.0)):
        rec = _rec([_channel("Organic Search", sess, total, 0, total)], currency=cur)
        store.write_json(searchdata.folder(s.domain) / "ga4_revenue.json", rec)
        store.write_json(searchdata.folder(s.domain) / "meta.json",
                         {"gsc": GSC, "ga4_revenue": {"start": rec["start"], "end": rec["end"], "currency": cur}})
    ctx = _ctx(a, b, c)
    for s in (a, b, c):
        revenue.run(ctx, s)
    eur = store.read_json(store.data("revenue", "b.example.json"))
    gap = next(g for g in eur["tracking_gaps"] if g["key"] == "currency_mismatch")
    assert "reports EUR" in gap["gap"] and "USD" in gap["gap"] and "2 sites differ" in gap["evidence"]
    usd = store.read_json(store.data("revenue", "a.example.json"))
    assert any(g["key"] == "currency_mismatch" for g in usd["tracking_gaps"])
    out = revenue.portfolio(ctx.cfg, DAY)
    assert out["currency_mismatch"] is True and out["currencies"] == ["EUR", "USD"]
    groups = {g["currency"]: g for g in out["groups"]}
    assert groups["USD"]["sites"] == ["a.example", "c.example"] and groups["USD"]["organic_revenue"]["total"] == 30.0
    assert groups["USD"]["revenue_per_organic_visit"] == 0.015
    assert groups["EUR"]["organic_revenue"]["total"] == 10.0 and groups["EUR"]["organic_sessions"] == 500
    assert "total" not in out and store.read_json(store.data("revenue", "portfolio.json")) == out


def test_portfolio_keeps_periods_apart_and_owner_inputs_out_of_sums(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    a, b, c = _site("a.example"), _site("b.example"), _site("c.example", value_per_visit=0.5)
    measured = lambda start, end: {"status": "measured", "ga4_status": "measured", "currency": "USD",
                                   "period": {"start": start, "end": end},
                                   "organic": {"sessions": 100, "revenue": {"total": 1.0, "purchase": 0.0, "ad": 1.0}}}
    store.write_json(store.data("revenue", "a.example.json"), measured("2026-11-03", "2026-11-30"))
    store.write_json(store.data("revenue", "b.example.json"), measured("2026-10-27", "2026-11-23"))
    store.write_json(store.data("revenue", "c.example.json"), {
        "status": "owner_set", "ga4_status": "not_tracked", "currency": "USD", "value_per_visit": {"value": 0.5},
        "period": {"start": "2026-11-03", "end": "2026-11-30"}, "organic": {"sessions": 100, "revenue": None}})
    out = revenue.portfolio(Config(sites=[a, b, c]), DAY)
    assert [(g["start"], g["sites"], g["organic_sessions"]) for g in out["groups"]] == [
        ("2026-10-27", ["b.example"], 100), ("2026-11-03", ["a.example"], 100)]   # same currency, two periods: never summed
    assert out["owner_set"] == [{"site": "c.example", "value_per_visit": 0.5, "label": "owner input, not measured"}]
    assert out["status"]["measured"] == ["a.example", "b.example"] and out["status"]["owner_set"] == ["c.example"]
    assert out["currency_mismatch"] is False


def test_portfolio_never_sums_records_without_a_currency(tmp_path, monkeypatch):
    # two measured properties without metadata.currencyCode (really one EUR, one USD) must not be added together
    monkeypatch.setattr(store, "ROOT", tmp_path)
    a, b, c = _site("a.example"), _site("b.example"), _site("c.example")
    rec = lambda cur, sessions, total, lower=False: {
        "status": "measured", "ga4_status": "measured", "currency": cur, "lower_bound": lower,
        "period": {"start": "2026-11-03", "end": "2026-11-30"}, "revenue_per_organic_visit": round(total / sessions, 6),
        "organic": {"sessions": sessions, "revenue": {"total": total, "purchase": 0.0, "ad": total}}}
    store.write_json(store.data("revenue", "a.example.json"), rec(None, 1000, 20.0))
    store.write_json(store.data("revenue", "b.example.json"), rec("", 500, 10.0, lower=True))
    store.write_json(store.data("revenue", "c.example.json"), rec("USD", 200, 4.0))
    out = revenue.portfolio(Config(sites=[a, b, c]), DAY)
    assert [(g["currency"], g["sites"]) for g in out["groups"]] == [("USD", ["c.example"])]
    assert out["currencies"] == ["USD"] and out["currency_mismatch"] is False
    unknown = {u["site"]: u for u in out["currency_unknown"]}
    assert set(unknown) == {"a.example", "b.example"}                      # listed one by one, never as one group
    assert unknown["a.example"]["organic_sessions"] == 1000 and unknown["a.example"]["organic_revenue"]["total"] == 20.0
    assert unknown["a.example"]["revenue_per_organic_visit"] == 0.02 and unknown["b.example"]["lower_bound"] is True
    assert (unknown["b.example"]["start"], unknown["b.example"]["end"]) == ("2026-11-03", "2026-11-30")
    assert all(g["organic_sessions"] == 200 for g in out["groups"])        # nothing unknown leaks into a sum
    assert store.read_json(store.data("revenue", "portfolio.json")) == out


def test_an_empty_ga4_revenue_report_is_missing_not_untracked(tmp_path, monkeypatch):
    # GA4 returned no channel rows: 0 sessions in the window says the tag or property is wrong, not that revenue is untracked
    rec = _rec([], events=[])
    _setup(tmp_path, monkeypatch, rec=rec, monetize={"affiliate_pages": 30, "ad_pages": 40})
    site = _site()
    res = revenue.run(_ctx(site), site)
    saved = store.read_json(store.data("revenue", "example.com.json"))
    assert res["status"] == "missing" and saved["ga4_status"] == "missing"
    assert saved["reason"] == "GA4 recorded no sessions in 2026-11-03..2026-11-30"
    assert saved["revenue_per_organic_visit"] is None and saved["value_per_visit"] is None
    assert saved["organic"] is None and saved["all_channels"] is None       # no sessions is missing, never a measured 0
    keys = [g["key"] for g in saved["tracking_gaps"]]
    assert "no_revenue_tracking" not in keys and "no_ad_revenue_link" not in keys and "no_affiliate_click_events" not in keys
    gap = next(g for g in saved["tracking_gaps"] if g["key"] == "ga4_no_sessions")
    assert "property 123" in gap["evidence"] and "2026-11-03..2026-11-30" in gap["evidence"]
    assert "tag" in gap["fix"] and "ga4_properties" in gap["fix"]
    assert revenue.value_per_visit(site) is None


def test_channel_rows_with_zero_sessions_are_also_missing(tmp_path, monkeypatch):
    rec = _rec([_channel("Organic Search", 0), _channel("Direct", 0)], events=None)
    res = revenue.assess(_site(), rec, ("2026-11-03", "2026-11-30"), {"affiliate_pages": 5, "ad_pages": 0},
                         affiliate_meta={"start": "2026-11-03", "end": "2026-11-30", "outbound_clicks": 0})
    assert res["status"] == "missing" and res["reason"].startswith("GA4 recorded no sessions in ")
    assert [g["key"] for g in res["tracking_gaps"]] == ["ga4_no_sessions", "affiliate_commissions_not_measured"]
