"""v21 (C30.D): GA4 key events per channel, and actual / estimate / attribution confidence / missing kept apart."""
from datetime import date

from aeo import searchdata, store
from aeo.config import Site
from aeo.modules import revenue

from test_revenue import DAY, FakeGoogle, Resp, _names, _rec, _setup, _site

ORG = "Organic Search"


def _ch(name, sessions, total, key_events=None):
    return {"channel": name, "sessions": sessions, "total_revenue": total, "purchase_revenue": 0.0, "ad_revenue": total,
            "ad_impressions": None, "key_events": key_events}


def test_the_revenue_pull_asks_for_key_events_and_keeps_them_per_channel(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)

    def handler(url, body):
        mets = _names(body, "metrics")
        if _names(body, "dimensions") == ["sessionDefaultChannelGroup"]:
            vals = {"sessions": 800, "totalRevenue": 4, "purchaseRevenue": 0, "totalAdRevenue": 4,
                    "publisherAdImpressions": 900, "keyEvents": 37}
            row = {"dimensionValues": [{"value": ORG}], "metricValues": [{"value": str(vals[m])} for m in mets]}
            return Resp({"rows": [row], "rowCount": 1, "metadata": {"currencyCode": "EUR"}})
        return Resp({"rows": [], "rowCount": 0})
    rec = searchdata.pull_ga4_revenue(_site(), FakeGoogle(handler), "123", DAY, log=lambda *a: None)
    assert rec["channels"][0]["key_events"] == 37 and "keyEvents" in rec["metrics"]


def test_a_property_that_refuses_an_optional_metric_still_gives_revenue(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)

    def handler(url, body):
        mets = _names(body, "metrics")
        if _names(body, "dimensions") == ["sessionDefaultChannelGroup"]:
            if "keyEvents" in mets:
                return Resp({"error": {"code": 400}}, status=400)
            row = {"dimensionValues": [{"value": ORG}], "metricValues": [{"value": "5"} for _ in mets]}
            return Resp({"rows": [row], "rowCount": 1, "metadata": {"currencyCode": "EUR"}})
        return Resp({"rows": [], "rowCount": 0})
    rec = searchdata.pull_ga4_revenue(_site(), FakeGoogle(handler), "123", DAY, log=lambda *a: None)
    assert rec["channels"][0]["key_events"] is None and rec["channels"][0]["total_revenue"] == 5.0


def test_measured_revenue_is_split_into_actual_confidence_and_missing():
    site = Site(domain="example.com", name="E", brand_names=["E"], ga4_properties=["123"])
    res = revenue.assess(site, _rec([_ch(ORG, 1000, 25.0, 12), _ch("Direct", 10, 1.0, 1)]), ("2026-11-03", "2026-11-30"),
                         {"affiliate_pages": 0, "ad_pages": 3})
    sp = res["split"]
    assert sp["actual"] == {"organic_revenue": 25.0, "organic_sessions": 1000, "organic_key_events": 12, "currency": "USD",
                            "source": "GA4"}
    assert sp["estimate"] is None and sp["attribution_confidence"] == "medium"
    assert any("Stripe" in m and "blocked" in m for m in sp["missing"])
    assert res["all_channels"]["key_events"] == 13


def test_unmeasured_revenue_is_missing_never_zero_and_an_owner_value_is_only_an_estimate():
    site = Site(domain="example.com", name="E", brand_names=["E"], ga4_properties=["123"], value_per_visit=0.02)
    res = revenue.assess(site, _rec([_ch(ORG, 1000, 0.0), _ch("Direct", 10, 0.0)]), ("2026-11-03", "2026-11-30"),
                         {"affiliate_pages": 40, "ad_pages": 0})
    sp = res["split"]
    assert sp["actual"]["organic_revenue"] is None and sp["attribution_confidence"] is None
    assert sp["estimate"] == {"value_per_visit": 0.02, "source": "owner input, not measured"}
    assert any(m.startswith("affiliate commissions") for m in sp["missing"])
    assert any(m.startswith("GA4 key events") for m in sp["missing"])


def test_a_property_without_ad_impressions_keeps_its_key_events(tmp_path, monkeypatch):
    """v21 review: the 400 retry drops one optional metric at a time, not both."""
    _setup(tmp_path, monkeypatch)

    def handler(url, body):
        mets = _names(body, "metrics")
        if _names(body, "dimensions") == ["sessionDefaultChannelGroup"]:
            if "publisherAdImpressions" in mets:
                return Resp({"error": {"code": 400}}, status=400)
            vals = {"sessions": 800, "totalRevenue": 4, "purchaseRevenue": 0, "totalAdRevenue": 4, "keyEvents": 37}
            row = {"dimensionValues": [{"value": ORG}], "metricValues": [{"value": str(vals[m])} for m in mets]}
            return Resp({"rows": [row], "rowCount": 1, "metadata": {"currencyCode": "EUR"}})
        return Resp({"rows": [], "rowCount": 0})
    rec = searchdata.pull_ga4_revenue(_site(), FakeGoogle(handler), "123", DAY, log=lambda *a: None)
    assert rec["channels"][0]["key_events"] == 37 and rec["ad_impressions_available"] is False
