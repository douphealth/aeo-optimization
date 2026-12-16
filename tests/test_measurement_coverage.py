"""Measurement provenance and unknown values across the offline reporting path."""
from datetime import date, timedelta
from pathlib import Path

from aeo import outcomes, searchdata, store

DAY = date(2026, 12, 16)
HOST = "outdoormisting.com"
OTHER = "test.example"


def isolated(tmp_path, monkeypatch, config=None):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    if config is not None:
        store.path("sites.yaml").write_text(config, encoding="utf-8")


def put(domain, file, content):
    p = searchdata.folder(domain) / file
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


def test_outdoormisting_current_config_has_no_ga4_even_with_legacy_rows(tmp_path, monkeypatch):
    cfg = (Path(__file__).resolve().parents[1] / "sites.yaml").read_text(encoding="utf-8")
    isolated(tmp_path, monkeypatch, cfg)
    put(HOST, "ai_referrals.csv", "date,source,sessions\n2026-12-15,chatgpt.com,123\n")
    result = outcomes.site(HOST, [], DAY)
    m = result["measurement_coverage"]
    assert m["ga4_ai_referrals"]["status"] == "unconfigured"
    assert m["ga4_ai_referrals"]["value"] is None
    assert "missing" in result["trends"]["ai_referrals"]["7"]
    assert m["bing_ai_citations"]["status"] == "unmeasured"
    assert m["bing_ai_citations"]["value"] is None


def test_restricted_configured_ga4_does_not_count_stale_cached_sessions(tmp_path, monkeypatch):
    isolated(tmp_path, monkeypatch, "sites:\n  - domain: test.example\n    ga4_properties: [123]\n")
    put(OTHER, "ai_referrals.csv", "date,source,sessions\n2026-12-15,chatgpt.com,12\n")
    store.write_json(searchdata.folder(OTHER) / "meta.json",
                     {"ga4_properties": {"123": {"status": "no_access", "checked": "2026-12-16"}},
                      "ga4": {"source": "api", "property": "123", "start": "2026-12-01", "end": "2026-12-15"}})
    result = outcomes.site(OTHER, [], DAY)
    r = result["measurement_coverage"]["ga4_ai_referrals"]
    assert r["status"] == "restricted" and r["value"] is None and r["checked"] == str(DAY)
    assert "missing" in result["trends"]["ai_referrals"]["7"]


def test_missing_separate_ga4_stream_is_partial_not_zero(tmp_path, monkeypatch):
    isolated(tmp_path, monkeypatch, "sites:\n  - domain: test.example\n    ga4_properties: [123, 456]\n    ga4_streams: separate\n")
    put(OTHER, "ai_referrals.csv", "date,property,source,sessions\n2026-12-15,123,chatgpt.com,0\n")
    store.write_json(searchdata.folder(OTHER) / "meta.json",
                     {"ga4": {"source": "api", "property": "123", "start": "2026-12-01", "end": "2026-12-15"}})
    r = outcomes.site(OTHER, [], DAY)
    assert r["measurement_coverage"]["ga4_ai_referrals"]["status"] == "incomplete"
    assert "missing" in r["trends"]["ai_referrals"]["7"]


def test_distinct_units_and_zero_requires_dated_evidence(tmp_path, monkeypatch):
    isolated(tmp_path, monkeypatch, "sites:\n  - domain: test.example\n    ga4_properties: [123]\n")
    put(OTHER, "gsc_daily.csv", "date,clicks,impressions\n2026-12-15,0,50\n")
    put(OTHER, "ai_referrals.csv", "date,property,source,sessions\n")
    store.write_json(searchdata.folder(OTHER) / "meta.json",
                     {"ga4": {"source": "api", "property": "123", "start": "2026-12-01", "end": "2026-12-15"}})
    store.write_json(store.data("indexation", "history", f"{OTHER}.json"), [
        {"inspected": "2026-12-15", "indexed": 2, "total": 70}])
    store.write_json(store.data("geo", f"{OTHER}.json"), {"ai_visibility": {"bing_ai": {
        "status": "measured", "period": {"start": "2026-12-01", "end": "2026-12-15"}, "citations": 0}}})
    m = outcomes.site(OTHER, [], DAY)["measurement_coverage"]
    assert m["search_console"]["value"] == 0
    assert m["url_inspection"]["value"] == 2 and m["url_inspection"]["inventory"] == 70
    assert m["ga4_ai_referrals"]["value"] == 0 and "not citations" in m["ga4_ai_referrals"]["unit"]
    assert m["bing_ai_citations"]["value"] == 0 and "not visits" in m["bing_ai_citations"]["unit"]


def test_missing_daily_rows_and_changed_index_inventory_are_not_trends(tmp_path, monkeypatch):
    isolated(tmp_path, monkeypatch)
    put(OTHER, "gsc_daily.csv", "date,clicks,impressions\n" + "".join(
        f"{DAY-timedelta(days=i)},2,16\n" for i in range(1, 16) if i != 4))
    store.write_json(store.data("indexation", "history", f"{OTHER}.json"), [
        {"inspected": "2026-12-01", "indexed": 40, "total": 100},
        {"inspected": "2026-12-15", "indexed": 60, "total": 200}])
    t = outcomes.trends(OTHER, DAY)
    assert "missing" in t["google_clicks"]["7"] and "last" not in t["google_clicks"]["7"]
    assert "comparable" in t["indexed"]["7"]["missing"]


def test_stale_observation_can_be_dated_but_not_presented_as_current(tmp_path, monkeypatch):
    isolated(tmp_path, monkeypatch)
    put(OTHER, "gsc_daily.csv", "date,clicks,impressions\n2026-11-15,3,50\n")
    r = outcomes.site(OTHER, [], DAY)["measurement_coverage"]["search_console"]
    assert r["status"] == "stale" and r["end"] == "2026-11-15" and r["value"] is None


def test_measurement_provenance_is_visible_in_dashboard(tmp_path, monkeypatch):
    from test_dashboard_v4 import _render, _build
    isolated(tmp_path, monkeypatch, "sites:\n  - domain: outdoormisting.com\n")
    route = "website/outdoormisting.com?tab=results"
    out = _render(_build(tmp_path), DAY.isoformat()+"T09:00:00Z", route)["views"][route]["main"]
    assert "AI-referred sessions, not citations" in out and "unconfigured" in out
    assert "Bing AI Performance export" in out and "unmeasured" in out

def test_thresholded_later_ga4_page_cannot_certify_zero(tmp_path, monkeypatch):
    from aeo.config import Site
    isolated(tmp_path, monkeypatch, "sites:\n  - domain: test.example\n    ga4_properties: [123]\n")

    class FixtureGA4:
        def post(self, url, *, json, timeout):
            assert url.endswith("/properties/123:runReport")
            class Response:
                def raise_for_status(self):
                    pass

                def json(self):
                    return {"rowCount": 2, "rows": [{}], "metadata": {
                        "subjectToThresholding": json["offset"] == 1}}
            return Response()

    assert not searchdata.pull_ga4(Site(domain=OTHER, ga4_properties=["123"]), FixtureGA4(), DAY, log=lambda _: None)
    assert not (searchdata.folder(OTHER) / searchdata.AI_HISTORY).exists()
    r = outcomes.site(OTHER, [], DAY)["measurement_coverage"]["ga4_ai_referrals"]
    assert r["status"] == "incomplete" and r["value"] is None and r["checked"] == str(DAY)
