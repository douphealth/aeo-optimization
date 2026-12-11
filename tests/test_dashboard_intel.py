"""The dashboard's Growth intelligence payload (data.json `intel`) and the view that renders it.

Built from fixture files in a temporary AEO_HOME: a missing source is reported missing (never 0), currencies
are never added together, stale flags follow each source's cadence, and lists stay capped."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest

from aeo import coord, site, store

TODAY = date(2026, 12, 3)
SITES_YAML = """
repository: example/aeo
timezone: UTC
owner: sam
sites:
  - domain: usd.com
    value_per_visit: 0.02
  - domain: eur.org
  - domain: late.net
  - domain: bare.io
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "sites.yaml").write_text(SITES_YAML, encoding="utf-8")
    return tmp_path


def _write(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")


def _fixtures(home: Path) -> None:
    d = home / "data"
    _write(d / "revenue" / "usd.com.json", {
        "status": "measured", "currency": "usd", "period": {"start": "2026-11-05", "end": "2026-12-02"},
        "attribution": "GA4 last click", "organic_sessions": 1000, "organic_revenue": {"affiliate": 30, "ads": 12.5},
        "tracking_gaps": ["Ad revenue is a site-wide RPM, not per page", {"text": "GA4 recorded 0 outbound link clicks", "key": "affiliate_events_missing"}],
        "unknown_key": {"ignored": True}})
    _write(d / "revenue" / "eur.org.json", {"status": "measured", "currency": "EUR", "organic_sessions": 400, "organic_revenue": 20,
                                           "revenue_per_organic_visit": 0.05})
    _write(d / "revenue" / "late.net.json", {"status": "measured", "currency": "USD", "organic_revenue": 9})   # sessions missing
    _write(d / "revenue" / "bare.io.json", "{not json")                                                      # broken = missing
    _write(d / "search" / "usd.com" / "ga4_sources.csv",
           "source,medium,channel,sessions,engaged_sessions\n(direct),(none),Direct,500,20\ngoogle,organic,Organic Search,300,200\n"
           "chatgpt.com,ai-assistant,AI Assistant,40,20\nperplexity.ai,referral,Referral,6,3\nbing,organic,Organic Search,20,10\n")
    _write(d / "search" / "usd.com" / "meta.json", {"ga4": {"start": "2026-10-29", "end": "2026-12-02"},
                                                     "ga4_affiliate": {"start": "2026-11-05", "end": "2026-12-02", "outbound_clicks": 0}})
    _write(d / "search" / "usd.com" / "ga4_affiliate.csv", "page,link_domain,clicks,sessions\n/a/,,0,300\n/b/,,0,90\n/a/,,0,300\n")
    _write(d / "monetize" / "usd.com.json", {"affiliate_clicks": {"tracked": False, "sessions": 900, "start": "2026-11-05", "end": "2026-12-02",
                                                                  "redirect_unmeasured_count": 2}})
    _write(d / "connections.json", {"sites": {
        "usd.com": {"gsc": {"status": "ok", "end": "2026-11-30", "age_days": 1}, "ga4": {"status": "ok", "end": "2026-12-02"},
                    "bing": {"status": "ok", "end": "2026-11-26"}, "url_inspection": {"status": "ok", "end": "2026-11-20"}},
        "eur.org": {"gsc": {"status": "ok", "end": "2026-11-30"}}}})
    _write(d / "publish" / "usd.com.json", {"last_run": "2026-12-01T06:00:07+00:00"})
    _write(d / "crawl" / "usd.com.json", {"updated": "2026-12-03"})
    _write(d / "answers" / "usd.com" / "2026-12-02.jsonl", "")
    _write(d / "geo" / "usd.com.json", {
        "updated": "2026-12-02",
        "citation_evidence": [{"url": f"https://usd.com/p{i}/", "sessions": i, "sources": ["chatgpt.com", {"source": "perplexity"}]} for i in range(15)],
        "actions": [{"title": f"Add first-hand test photos to page {i}", "evidence": "0 first-hand signals", "est_impact": 4, "impact_unit": "AI sessions/mo",
                     "confidence": 0.5, "effort_weeks": 1, "owner": "sam"} for i in range(15)],
        "counts": {"fan_out_gaps": [], "entity_conflicts": 3}})
    _write(d / "coord" / "report" / "usd.com.json", COORD_REPORT)
    _write(d / "coord" / "report" / "eur.org.json", "{not json")                                            # broken = missing


AMZ, IDX, BCC = "douphealth/amazon-optimization", "douphealth/index-engine", "douphealth/backlink-command-center"
COORD_REPORT = {   # the shape aeo/coord.py report() writes to data/coord/report/<domain>.json
    "domain": "usd.com", "day": "2026-12-03",
    "siblings": {AMZ: {"state": "ok", "claims": 2405, "covers": ["edit", "indexnow", "inspect"], "acts": ["edit", "indexnow", "inspect"], "note": ""},
                 IDX: {"state": "none", "claims": 0, "covers": [], "acts": ["bing", "edit", "indexnow", "inspect"], "note": "state in a SQLite file " + "x" * 300},
                 BCC: {"state": "unknown", "claims": 0, "covers": [], "acts": ["bing", "inspect"], "note": "HTTP 503"}},
    "overlaps": {"window_days": 30, "submitted_by_both": 546, "inspected_by_both_7d": 0, "posts_edited_by_both": 125, "posts_edited_by_both_3d": 122,
                 "by_repo": {AMZ: {"submitted_by_both": 546, "inspected_by_both_7d": 0, "posts_edited_by_both": 125, "posts_edited_by_both_3d": 122}}},
    "inspect_today": {"left": 1620, "used": {AMZ: 30, "douphealth/aeo-optimization": 300}, "unknown": [IDX, BCC]},
    "unknown": {"bing": [IDX, BCC], "indexnow": [IDX], "inspect": [IDX, BCC], "edit": [IDX]}}


def _intel(home: Path) -> dict:
    return site.collect(TODAY)["intel"]


def test_no_data_at_all_is_missing_never_zero(home):
    intel = _intel(home)
    assert intel["priorities"]["status"] == "missing"
    assert intel["revenue"]["rollup"] == []
    for d in ("usd.com", "eur.org", "late.net", "bare.io"):
        rev = intel["revenue"]["sites"][d]
        assert rev["status"] == "missing" and "organic_revenue" not in rev and "organic_sessions" not in rev
        ch = intel["channels"][d]
        assert ch["ga4"] == {"status": "missing"}
        assert all(v == {"status": "missing"} for v in ch["sources"].values())
        assert set(ch["sources"]) == {"gsc", "ga4", "bing", "url_inspection", "answers"}
        fresh = intel["freshness"][d]
        assert set(fresh) == {"gsc", "ga4", "bing", "url_inspection", "publish_index", "crawl"}
        assert all(v["status"] == "missing" and v["stale"] is None and "age_days" not in v for v in fresh.values())
        assert intel["geo"][d] == {"status": "missing"}
        assert intel["coord"][d] == {"status": "missing"}
        assert [g["source"] for g in intel["tracking_gaps"][d]] == ["ga4"]       # no GA4 data: one actionable gap
    assert intel["revenue"]["sites"]["usd.com"]["owner_value_per_visit"] == 0.02   # sites.yaml, kept apart from measured


def test_revenue_by_currency_never_summed_across(home):
    _fixtures(home)
    rev = _intel(home)["revenue"]
    usd = rev["sites"]["usd.com"]
    assert usd["status"] == "measured" and usd["currency"] == "USD"
    assert usd["organic_revenue"] == 42.5 and usd["revenue_by_type"] == {"affiliate": 30, "ads": 12.5}
    assert usd["revenue_per_organic_visit"] == 0.0425 and usd["rpv_computed"] is True
    assert usd["period"] == {"start": "2026-11-05", "end": "2026-12-02"} and usd["attribution"] == "GA4 last click"
    assert "unknown_key" not in usd
    late = rev["sites"]["late.net"]
    assert late["organic_sessions"] is None and late["revenue_per_organic_visit"] is None     # missing, not 0
    assert rev["sites"]["bare.io"] == {"status": "missing"}
    by = {g["currency"]: g for g in rev["rollup"]}
    assert set(by) == {"EUR", "USD"}
    assert by["USD"]["sites"] == ["usd.com"] and by["USD"]["left_out"] == ["late.net"]
    assert by["USD"]["organic_revenue"] == 42.5 and by["USD"]["organic_sessions"] == 1000
    assert by["EUR"]["organic_revenue"] == 20 and by["EUR"]["revenue_per_organic_visit"] == 0.05
    assert all(g["organic_revenue"] != 62.5 for g in rev["rollup"])            # 42.5 USD + 20 EUR is never a number


def test_channels_freshness_and_stale_flags(home):
    _fixtures(home)
    intel = _intel(home)
    ch = intel["channels"]["usd.com"]
    assert ch["ga4"]["by_channel"] == {"Direct": 500, "Organic Search": 320, "AI Assistant": 40, "Referral": 6}
    assert ch["ga4"]["ai_sessions"] == 46                                   # AI Assistant channel + a known AI referrer
    assert ch["ga4"]["ai_sources"][0] == {"source": "chatgpt.com", "sessions": 40}
    assert ch["ga4"]["start"] == "2026-10-29" and ch["ga4"]["end"] == "2026-12-02"
    assert ch["sources"]["answers"] == {"status": "ok", "end": "2026-12-02", "age_days": 1}
    assert intel["channels"]["eur.org"]["ga4"] == {"status": "missing"}
    f = intel["freshness"]["usd.com"]
    assert f["gsc"] == {"status": "ok", "end": "2026-11-30", "age_days": 3, "cadence_days": 5, "stale": False}   # age to the build day
    assert f["bing"]["age_days"] == 7 and f["bing"]["stale"] is True                       # 7 days > 3
    assert f["url_inspection"]["stale"] is True and f["ga4"]["stale"] is False
    assert f["publish_index"]["end"] == "2026-12-01" and f["publish_index"]["stale"] is True
    assert f["crawl"]["age_days"] == 0 and f["crawl"]["stale"] is False
    assert intel["freshness"]["eur.org"]["ga4"] == {"status": "missing", "cadence_days": 3, "stale": None}
    assert intel["cadence_days"] == {"gsc": 5, "ga4": 3, "bing": 3, "url_inspection": 7, "publish_index": 1, "crawl": 1}


def test_doctor_freshness_is_preferred(home):
    _fixtures(home)
    conn = json.loads((home / "data" / "connections.json").read_text())
    conn["sites"]["usd.com"]["freshness"] = {"gsc": {"end": "2026-11-30", "cadence_days": 9, "stale": True, "status": "stale"},
                                             "publish-index": {"end": "2026-12-03", "age_days": 0}}
    _write(home / "data" / "connections.json", conn)
    f = _intel(home)["freshness"]["usd.com"]
    assert f["gsc"]["stale"] is True and f["gsc"]["cadence_days"] == 9 and f["gsc"]["basis"] == "doctor"
    assert f["publish_index"]["stale"] is False and f["publish_index"]["cadence_days"] == 1


def test_tracking_gaps_merged_once(home):
    _fixtures(home)
    gaps = _intel(home)["tracking_gaps"]
    usd = gaps["usd.com"]
    texts = [g["text"] for g in usd]
    assert texts[0] == "Ad revenue is a site-wide RPM, not per page"
    # the revenue module, monetize and the GA4 export all report the missing click event: listed once
    assert sum("0 outbound link clicks" in t for t in texts) == 1
    assert any("same-site redirects" in t for t in texts)
    assert all(g.get("source") in ("revenue", "ga4", "monetize", "ga4_affiliate") for g in usd)
    assert len(usd) <= site.INTEL_CAP
    assert [g["source"] for g in gaps["eur.org"]] == ["ga4"]


def test_geo_is_capped_and_counts_stay_honest(home):
    _fixtures(home)
    geo = _intel(home)["geo"]
    g = geo["usd.com"]
    assert len(g["citation_pages"]) == 10 and len(g["actions"]) == 10
    assert g["citation_pages"][1] == {"url": "https://usd.com/p1/", "sessions": 1, "sources": ["chatgpt.com", "perplexity"]}
    a = g["actions"][0]
    assert a["est_impact"] == 4 and a["confidence"] == 0.5 and a["effort"] == "1 week" and a["owner"] == "sam"
    assert g["fan_out_gaps"] == 0 and g["entity_conflicts"] == 3 and g["first_hand_missing"] is None   # absent stays None
    assert geo["eur.org"] == {"status": "missing"}


def test_coord_report_is_compact_and_missing_stays_missing(home):
    _fixtures(home)
    c = _intel(home)["coord"]
    u = c["usd.com"]
    assert u["status"] == "ok" and u["day"] == "2026-12-03"
    assert u["overlaps"] == {"submitted_by_both": 546, "inspected_by_both_7d": 0, "posts_edited_by_both": 125,
                             "posts_edited_by_both_3d": 122, "window_days": 30}                       # by_repo left out
    assert u["siblings"][AMZ] == {"state": "ok", "claims": 2405, "covers": ["indexnow", "inspect", "edit"],
                                  "acts": ["indexnow", "inspect", "edit"], "note": ""}
    assert u["siblings"][BCC]["state"] == "unknown" and u["siblings"][BCC]["note"] == "HTTP 503"
    assert len(u["siblings"][IDX]["note"]) == 200
    assert u["inspect_today"] == {"left": 1620, "used": {AMZ: 30, "douphealth/aeo-optimization": 300}, "unknown": [IDX, BCC]}
    assert u["unknown"] == {"bing": [IDX, BCC], "indexnow": [IDX], "inspect": [IDX, BCC], "edit": [IDX]}
    assert c["eur.org"] == c["late.net"] == {"status": "missing"}                                   # broken or absent file
    assert len(json.dumps(c)) < 2_500


def test_coord_counts_the_report_lacks_stay_none(home):
    _write(home / "data" / "coord" / "report" / "usd.com.json",
           {"siblings": {AMZ: {"state": "odd", "claims": "many"}}, "overlaps": {"submitted_by_both": 3}, "inspect_today": {"used": {AMZ: None}}})
    u = _intel(home)["coord"]["usd.com"]
    assert u["siblings"][AMZ] == {"state": "unknown", "claims": None, "covers": [], "acts": [], "note": ""}
    assert u["overlaps"]["submitted_by_both"] == 3 and u["overlaps"]["posts_edited_by_both"] is None
    assert u["inspect_today"] == {"left": None, "used": {}, "unknown": []} and u["day"] is None
    _write(home / "data" / "coord" / "report" / "usd.com.json", {"day": "2026-12-03"})                   # no siblings: not a report
    assert _intel(home)["coord"]["usd.com"] == {"status": "missing"}


def test_coord_reads_what_the_coord_step_writes(home):
    """The dashboard reads the report aeo/coord.py writes (no network: every sibling file answers 404 here)."""
    c = coord.Coord(fetch=lambda url: (404, ""), today=TODAY, log=lambda m: None)
    store.write_json(store.data("coord", "report", "usd.com.json"), c.report("usd.com"))
    u = _intel(home)["coord"]["usd.com"]
    assert set(u["siblings"]) == {AMZ, IDX, BCC} and all(s["state"] == "none" for s in u["siblings"].values())
    assert u["overlaps"]["window_days"] == 30 and u["overlaps"]["submitted_by_both"] == 0
    # v20 (C29.B): three engines inspect and none publishes its spend: 100 held back for each
    assert u["inspect_today"]["left"] == 1650 and IDX in u["unknown"]["inspect"]


def test_priorities_reuse_plan_revenue_top(home, monkeypatch):
    rows = [{"site": "usd.com", "title": "a", "value_per_visit": 0.02, "adjusted_monthly_value": 3.0, "revenue_score": 36, "adjusted_monthly_clicks": 150},
            {"site": "eur.org", "title": "b", "value_per_visit": 0.5, "revenue_score": 9},
            {"site": "usd.com", "title": "c", "value_basis": "measured", "revenue_score": 1}]
    _write(home / "data" / "plan" / "portfolio.json", {"updated": "2026-11-30", "top": [], "revenue_top": rows, "value_sites": ["usd.com"]})
    reads = []
    real = site._json
    monkeypatch.setattr(site, "_json", lambda p, default=None: (reads.append(Path(p).name), real(p, default))[1])
    payload = site.collect(TODAY)
    assert reads.count("portfolio.json") == 1                                # read once for plan_top, revenue_top and intel
    p = payload["intel"]["priorities"]
    assert p == {"status": "ok", "key": "plan_revenue_top", "updated": "2026-11-30", "rows": 3, "value_sites": ["usd.com"]}
    assert [r["value_basis"] for r in payload["plan_revenue_top"]] == ["owner_set", "unknown", "measured"]


def test_data_json_carries_intel(home, tmp_path):
    _fixtures(home)
    out = site.build(tmp_path / "dist", today=TODAY)
    data = json.loads((out / "data.json").read_text(encoding="utf-8"))
    data["intel"] = json.loads((out / "more.json").read_text(encoding="utf-8"))["intel"]   # v21 (C30.F): data.json has its slice
    assert set(data["intel"]) == {"priorities", "revenue", "channels", "freshness", "tracking_gaps", "geo", "coord", "cadence_days"}
    assert len(json.dumps(data["intel"])) < 60_000


def _keys(intel: dict) -> set[str]:
    """Every field name in the intel payload, skipping map levels keyed by data (domains, channels, revenue types)."""
    out: set[str] = set()

    def walk(v, maps=()):
        if isinstance(v, list):
            for x in v:
                walk(x, maps)
        elif isinstance(v, dict):
            for k, x in v.items():
                if k in maps and isinstance(x, dict):
                    for y in x.values():
                        walk(y, maps)
                    out.add(k)
                elif k in ("by_channel", "revenue_by_type"):
                    out.add(k)
                else:
                    out.add(k)
                    walk(x, maps)

    for k, v in intel.items():
        out.add(k)
        if k in ("channels", "freshness", "tracking_gaps", "geo"):
            for per in v.values():
                walk(per)
        elif k == "coord":
            for per in v.values():
                walk(per, maps=("siblings", "used"))              # keyed by repository
        elif k == "revenue":
            walk(v, maps=("sites",))
        else:
            walk(v)
    return out


def test_app_renders_every_intel_key(home):
    _fixtures(home)
    js = (site.ASSETS / "app.js").read_text(encoding="utf-8")
    keys = _keys(_intel(home))
    not_rendered = {"key", "rows", "basis"}      # bookkeeping: the app reads the rows from plan_revenue_top itself
    missing = sorted(k for k in keys - not_rendered if not re.search(rf"\b{re.escape(k)}\b", js))
    assert not missing, missing
    for k in ("plan_revenue_top", "value_basis", "DATA.intel", "intel: intelView", '["intel", "Growth intelligence"',
              "intelSummaryCard(one)", "intelSiteSection(domain)", "intelCoord(),", 'coord: { cmd: "python -m aeo coord" }',
              '"t-intel-coord"', '["osort", "odir", "opage"]'):
        assert k in js, k
    assert "stack: true" in js and "data-label" in js
    css = (site.ASSETS / "app.css").read_text(encoding="utf-8")
    assert ".table-wrap.stack td::before" in css and "attr(data-label)" in css


def test_ga4_connected_but_empty_is_one_gap(home):
    """A header-only GA4 export with GA4 connected is "no sessions recorded" (one gap), not missing data."""
    d = home / "data"
    _write(d / "connections.json", {"sites": {"eur.org": {"ga4": {"status": "ok", "end": "2026-12-02"}}}})
    _write(d / "search" / "eur.org" / "ga4_sources.csv", "source,medium,channel,sessions,engaged_sessions\n")
    _write(d / "search" / "eur.org" / "meta.json", {"ga4": {"start": "2026-10-29", "end": "2026-12-02"},
                                                     "ga4_affiliate": {"start": "2026-11-05", "end": "2026-12-02", "outbound_clicks": 0}})
    intel = _intel(home)
    assert intel["channels"]["eur.org"]["ga4"] == {"status": "empty", "start": "2026-10-29", "end": "2026-12-02", "sessions": 0}
    assert [g["source"] for g in intel["tracking_gaps"]["eur.org"]] == ["ga4"]
    assert "recorded no sessions" in intel["tracking_gaps"]["eur.org"][0]["text"]


def test_geo_module_shape_reaches_the_dashboard():
    """data/geo/<domain>.json as aeo/modules/geo.py writes it: sections are objects, sources a {name: sessions} map."""
    from aeo.site import _intel_geo
    doc = {"updated": "2026-12-03",
           "citation_evidence": {"status": "measured", "sessions": 14, "pages": [
               {"url": "https://a.example/x/", "sessions": 11, "sources": {"perplexity.ai": 3, "chatgpt.com": 11}}]},
           "query_fanout": {"pages": [{"not_seen_total": 2, "unknown_total": 5}, {"not_seen_total": 1}]},
           "entity_consistency": {"conflicts": 1}, "original_evidence": {"checked": 39, "listed": 12},
           "actions": [{"action": "answer the question in the first 40-60 words", "page": "https://a.example/x/",
                        "est": "est. 1,172 impressions at stake", "metric": "impressions", "confidence": "low",
                        "effort": "S", "owner": "agent", "evidence": "lead: partly"}]}
    g = _intel_geo(doc)
    assert g["citation_pages"] == [{"url": "https://a.example/x/", "sessions": 11, "sources": ["chatgpt.com", "perplexity.ai"]}]
    assert (g["fan_out_gaps"], g["entity_conflicts"], g["first_hand_missing"]) == (3, 1, 12)   # unknown coverage not counted
    a = g["actions"][0]
    assert a["url"] == "https://a.example/x/" and a["est_impact"].startswith("est.") and a["impact_unit"] == "impressions"
    assert _intel_geo({"updated": "2026-12-03"})["fan_out_gaps"] is None                   # absent stays missing, not 0


def test_one_affiliate_click_gap_per_site_with_the_measured_text(home):
    """revenue.py's key for the missing click event is no_affiliate_click_events: it is the same finding as the GA4
    export's, so the site lists it once, with the export's counts and dates."""
    _fixtures(home)
    _write(home / "data" / "revenue" / "usd.com.json", {
        "status": "missing", "tracking_gaps": [
            {"key": "no_affiliate_click_events", "gap": "Affiliate clicks are not measured", "fix": "Turn on outbound clicks"},
            {"key": "affiliate_commissions_not_measured", "gap": "Affiliate commissions are not in GA4"}]})
    usd = _intel(home)["tracking_gaps"]["usd.com"]
    clicks = [g for g in usd if "click" in g["text"].lower() and "redirect" not in g["text"].lower()]
    assert len(clicks) == 1 and clicks[0]["source"] != "revenue" and "0 outbound link clicks" in clicks[0]["text"]
    assert any("commissions" in g["text"] for g in usd)
