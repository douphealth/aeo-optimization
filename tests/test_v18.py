"""Engine v18 (docs/engine-contracts.md C27). Each test fails on 7e842d4."""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import store

# ---------------- C27.F seo_auto reads a walled page as a browser (plantastichaven 9 candidates, 0 written) ----------------

from tests.test_seo_auto import FakeWP, _ctx                         # noqa: E402
from tests.test_seo_auto import _live as seo_live                    # noqa: E402
from tests.test_seo_auto import home as seo_home                     # noqa: E402,F401  (fixture)
from aeo.modules import seo_auto as S                                # noqa: E402

WALL = SimpleNamespace(status=403, headers={}, text="Forbidden", error="")


def test_seo_auto_reads_a_page_walled_for_googlebot_as_a_browser_and_writes(seo_home, monkeypatch):
    # 2026-12-11 morning: plantastichaven had 9 candidates and wrote 0, every one "did not answer 200 (HTTP 403)":
    # its Cloudflare answers 403 to a Googlebot user agent from the runner, while a browser's user agent gets 200
    monkeypatch.setattr(S, "_live", lambda url: WALL)
    monkeypatch.setattr(S, "_browser", seo_live)
    out = S.run(_ctx(seo_home), seo_home.site, apply=True)
    assert len(FakeWP.writes) == 2, out
    recs = store.read_json(store.data("fixes", "ex.com.json"), [])
    assert {r["result"] for r in recs} == {"live"}


def test_seo_auto_still_skips_a_page_walled_for_both_user_agents(seo_home, monkeypatch):
    monkeypatch.setattr(S, "_live", lambda url: WALL)
    monkeypatch.setattr(S, "_browser", lambda url: WALL)
    S.run(_ctx(seo_home), seo_home.site, apply=True)
    assert FakeWP.writes == []
    plan = store.read_json(store.data("seo_auto", "ex.com.json"), {})
    assert plan["skipped"] and all("HTTP 403" in s["reason"] for s in plan["skipped"])


def test_gearuptofit_and_efficientgptprompts_have_the_seo_fields_switched_on():
    # 2026-12-11 morning: "seo_title / seo_description not switched on" on both, with helper v4 live since 12-10
    from pathlib import Path
    from aeo.config import load
    cfg = load(Path(__file__).resolve().parents[1] / "sites.yaml")
    by = {s.domain: s for s in cfg.sites}
    for d in ("gearuptofit.com", "efficientgptprompts.com"):
        assert {"seo_title", "seo_description"} <= set(cfg.fixes_for(by[d])), d


# ---------------- C27.A coordination: leases, fail-closed saves, overlaps after the v17 gates ----------------

from aeo import coord                                                # noqa: E402
from tests.test_coord import RAWP, Fake, edits_csv                   # noqa: E402

CD = "example.com"
CT = date(2026, 12, 11)


@pytest.fixture
def chome(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(coord, "_RUN", None)
    return tmp_path


def _coord_doc(leases=(), claims=()):
    return json.dumps({"schema": coord.SCHEMA, "repo": coord.INDEX_ENGINE, "domain": CD, "covers": ["edit", "inspect"],
                       "claims": list(claims), "leases": list(leases)})


def test_a_sibling_lease_holds_the_action_until_it_expires(chome):
    from datetime import datetime, timezone
    now = datetime(2026, 12, 11, 6, 0, tzinfo=timezone.utc)
    leases = [{"kind": "edit", "post_id": "42", "url": f"https://{CD}/a/", "expires": "2026-12-11T09:00:00+00:00"},
              {"kind": "inspect", "url": f"https://{CD}/b/", "expires": "2026-12-11T05:00:00+00:00"}]     # expired
    fake = Fake({(coord.INDEX_ENGINE, f"data/coord/{CD}.json"): _coord_doc(leases)})
    c = coord.Coord(fetch=fake, today=CT, log=lambda m: None)
    c.clock = lambda: now
    d = c.post_recently_edited(CD, "42", days=3)
    assert not d.go and "index-engine holds a lease" in d.reason
    assert not c.post_recently_edited(CD, f"https://{CD}/a/", days=3).go
    assert c.should_inspect(CD, f"https://{CD}/b/").go                       # an expired lease is not honoured


def test_own_lease_is_published_before_the_action_and_dropped_when_recorded(chome):
    c = coord.Coord(fetch=Fake(), today=CT, log=lambda m: None)
    c.lease(CD, "inspect", [f"https://{CD}/x/", f"https://{CD}/y/"])
    doc = json.loads(coord.own_path(CD).read_text(encoding="utf-8"))
    assert {l["url"] for l in doc["leases"]} == {f"https://{CD}/x/", f"https://{CD}/y/"}
    assert all(l["engine"] == coord.THIS_REPO and l["expires"] for l in doc["leases"])
    c.record(CD, "inspect", [f"https://{CD}/x/"])
    doc = json.loads(coord.own_path(CD).read_text(encoding="utf-8"))
    assert [l["url"] for l in doc["leases"]] == [f"https://{CD}/y/"]
    assert not list(coord.own_path(CD).parent.glob("*.tmp"))                # written atomically


def test_an_unreadable_sibling_save_record_holds_the_save_fail_closed(chome):
    c = coord.Coord(fetch=Fake(fail={coord.AMAZON}), today=CT, log=lambda m: None)
    d = c.post_recently_edited(CD, f"https://{CD}/a/", days=3)
    assert not d.go and "fail closed" in d.reason and "amazon-optimization" in d.reason
    assert c.should_inspect(CD, f"https://{CD}/a/").go                       # quota spends still go ahead, named unknown


def test_a_sibling_that_publishes_nothing_does_not_hold_saves(chome):
    c = coord.Coord(fetch=Fake(), today=CT, log=lambda m: None)              # every file 404: nothing published
    assert c.post_recently_edited(CD, f"https://{CD}/a/", days=3).go


def test_report_counts_overlaps_after_the_v17_gates_apart(chome):
    files = {(coord.AMAZON, "data/edits.csv"): edits_csv([("2026-12-11", CD, f"https://{CD}/new/", "7", "seo_copy"),
                                                           ("2026-12-01", CD, f"https://{CD}/old/", "8", "seo_copy")])}
    store.write_json(store.data("fixes", f"{CD}.json"), [
        {"date": "2026-12-11", "url": f"https://{CD}/new/", "post_id": 7, "fix": "internal_links", "result": "live"},
        {"date": "2026-12-02", "url": f"https://{CD}/old/", "post_id": 8, "fix": "internal_links", "result": "live"}])
    c = coord.Coord(fetch=Fake(files), today=CT, log=lambda m: None)
    o = c.report(CD, CT)["overlaps"]
    assert o["posts_edited_by_both_3d"] == 2
    assert o["after_gates"]["since"] == coord.GATES_SINCE
    assert o["after_gates"]["posts_edited_by_both_3d"] == {"we_duplicated_them": 0, "they_duplicated_us": 0, "same_day": 1}


def test_coord_run_names_the_file_it_would_read_for_an_unknown_engine(chome):
    from aeo.config import Config, Site
    site = Site(domain=CD, name="E", brand_names=["E"])
    coord.reset(fetch=Fake(), today=CT, log=lambda m: None)
    ctx = SimpleNamespace(day=CT, log=lambda m: None, cfg=Config(sites=[site]))
    out = coord.run(ctx, site)
    assert "index-engine" in out["unknown"]
    assert out["would_read"][coord.INDEX_ENGINE] == f"{coord.INDEX_ENGINE} data/coord/{CD}.json (schema {coord.SCHEMA})"


def test_the_fixer_leases_a_post_before_its_save(chome):
    from aeo.config import Site
    from aeo.modules import fixer
    c = coord.reset(fetch=Fake(), today=CT, log=lambda m: None)
    site = Site(domain=CD, name="E", brand_names=["E"])
    assert fixer._sibling_hold(site, f"https://{CD}/a/", CT, 5) == ""
    doc = json.loads(coord.own_path(CD).read_text(encoding="utf-8"))
    assert doc["leases"][0]["kind"] == "edit" and doc["leases"][0]["post_id"] == "5"
    assert c.post_recently_edited(CD, "5", days=0, include_self=False).go    # own lease never holds this engine
    assert coord.end_run() == 1                                              # cli.entry drops the run's leases at the end
    assert json.loads(coord.own_path(CD).read_text(encoding="utf-8"))["leases"] == []


# ---------------- C27.G indexation first; C27.J low-value group; C27.I revenue ----------------

from aeo import priority, routing                                    # noqa: E402
from aeo.config import Config, Site                                  # noqa: E402

RD = "a.com"
RSITE = Site(domain=RD, name="A", brand_names=["A"])
RDAY = date(2026, 12, 11)


@pytest.fixture
def rhome(tmp_path, monkeypatch):
    from aeo.modules import updates
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (False, ""))
    monkeypatch.delenv("WP_AUTH_A_COM", raising=False)
    return tmp_path


def _rcfg():
    return Config(sites=[RSITE], owner="owner", auto_fix=["internal_links"])


def _radd(action, source, **kw):
    return store.add_action(RD, action, source, "owner", when=date(2026, 12, 1), **kw)[0]


def test_content_asks_on_a_site_google_barely_indexes_are_watched_until_indexation_is_done(rhome):
    store.write_json(store.data("indexation", f"{RD}.json"), {"updated": "2026-12-07", "total": 530, "indexed": 1})
    q = _radd("answer the question 'how to x' on https://a.com/x/ with first-hand evidence", "seo:questions")
    priority.apply(_rcfg(), RDAY)
    r = {x["id"]: x for x in store.actions()}[q["id"]]
    assert r["executor"] == "info" and r["route"].startswith("indexation first: Google indexes 1 of 530")
    store.write_json(store.data("indexation", f"{RD}.json"), {"updated": "2026-12-07", "total": 100, "indexed": 60})
    priority.apply(_rcfg(), RDAY)
    assert {x["id"]: x for x in store.actions()}[q["id"]]["executor"] == "owner"


def test_rows_with_search_history_or_inlinks_lead_their_priority_on_an_indexation_first_site(rhome):
    import csv as _csv
    store.write_json(store.data("indexation", f"{RD}.json"), {"updated": "2026-12-07", "total": 530, "indexed": 1})
    p = store.data("search", RD, "gsc_page_weekly_16m.csv")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = _csv.DictWriter(f, fieldnames=["page", "week_start", "clicks", "impressions", "position"])
        w.writeheader()
        w.writerow({"page": "https://a.com/hist/", "week_start": "2025-09-01", "clicks": 0, "impressions": 12, "position": 30})
    cold = _radd("check https://a.com/cold/ for a canonical problem", "entity audit")
    hist = _radd("check https://a.com/hist/ for a canonical problem", "entity audit")
    priority.apply(_rcfg(), RDAY)
    rows = {x["id"]: x for x in store.actions()}
    assert rows[hist["id"]].get("index_evidence") == 1 and "index_evidence" not in rows[cold["id"]]
    assert rows[hist["id"]]["priority"] == rows[cold["id"]]["priority"]
    assert priority.sort_key(rows[hist["id"]]) < priority.sort_key(rows[cold["id"]])


def test_unvalued_p3_p4_owner_rows_go_into_one_low_value_group_per_site(rhome):
    ids = [_radd(f"look at the brand wording on https://a.com/p{i}/", "entity audit")["id"] for i in range(3)]
    priority.apply(_rcfg(), RDAY)
    rows = store.actions()
    lead = next(r for r in rows if r.get("source") == "group:low-value")
    assert sorted(lead["members"]) == sorted(ids) and lead["executor"] == "owner" and lead["status"] == "open"
    assert all(r.get("grouped_into") == lead["id"] and r["status"] == "open" for r in rows if r["id"] in ids)


def test_revenue_reports_affiliate_clicks_as_a_proxy_never_as_revenue_and_raises_one_setup_row(rhome):
    from aeo.modules import revenue
    site = Site(domain=RD, name="A", brand_names=["A"], ga4_properties=["1"])
    rec = {"property": "1", "start": "2026-11-11", "end": "2026-12-08", "currency": "USD",
           "channels": [{"channel": "Organic Search", "sessions": 100, "total_revenue": 0, "purchase_revenue": 0, "ad_revenue": 0}]}
    aff = {"start": "2026-11-13", "end": "2026-12-10", "outbound_clicks": 79, "affiliate_clicks": 77, "property": "1"}
    res = revenue.assess(site, rec, ("2026-11-11", "2026-12-08"), {"affiliate_pages": 5}, affiliate_meta=aff)
    assert res["status"] == "not_tracked" and res["value_per_visit"] is None and res["revenue_per_organic_visit"] is None
    a = res["affiliate_clicks"]
    assert a["clicks"] == 77 and a["kind"] == "proxy" and a["label"].startswith("affiliate clicks, not revenue")
    assert revenue.raise_setup_row(site, res, "owner", RDAY) == "open"
    row = next(r for r in store.open_actions(RD) if r["source"] == "revenue")
    assert routing.group_of({**row, "executor": "owner"}) == "revenue-tracking"
    assert revenue.raise_setup_row(site, {**res, "ga4_status": "no_data"}, "owner", RDAY) == ""      # says nothing: stays
    measured = {**res, "ga4_status": "measured", "reason": "GA4 revenue", "all_channels": {"revenue": {"total": 12.5}}}
    assert revenue.raise_setup_row(site, measured, "owner", RDAY) == "closed"
    assert not [r for r in store.open_actions(RD) if r["source"] == "revenue"]


# ---------------- C27.E a write step reads no stale source ----------------

@pytest.mark.parametrize("end,held", [("2026-12-08", False), ("2026-12-01", True), (None, True)])
def test_seo_auto_refresh_and_demand_do_not_write_from_stale_search_console_data(rhome, monkeypatch, end, held):
    from aeo import cli
    from aeo.modules import demand, refresh
    store.write_json(store.data("connections.json"), {"freshness": {RD: {"gsc": {"end": end, "max_age_days": 5}}}})
    seen = {}
    monkeypatch.setattr(S, "run", lambda ctx, site, apply=False, stale="": seen.setdefault("seo-auto", stale) and {} or {})
    monkeypatch.setattr(refresh, "run", lambda ctx, site, apply=False, draft_new=False, **k:
                        seen.setdefault("refresh", draft_new) and {} or {})
    monkeypatch.setattr(demand, "run", lambda ctx, site, apply=False: seen.setdefault("demand", apply) and {} or {})
    ctx = SimpleNamespace(day=RDAY, log=lambda m: None, cfg=_rcfg())
    args = SimpleNamespace(autopilot=True, apply=False, no_fix=False, control_failed="", slot="morning", command="autopilot")
    for step in ("seo-auto", "refresh", "demand"):
        out = cli.run_step(step, ctx, [RSITE], args)
        if step == "seo-auto":          # held like an update hold: only missing / cut-off fields are written
            assert bool(seen[step]) is held
        else:                           # refresh drafts nothing new; demand writes no WordPress draft
            assert seen[step] is (not held), step
        assert ("stale_hold" in out[RD]) is held


# ---------------- C27.H AI measurement: sampled citation / referral / proxy ----------------

from aeo import aimeasure                                            # noqa: E402


def test_with_provider_none_direct_citation_measurement_is_unavailable_and_proxies_are_labelled():
    cfg = Config(sites=[RSITE], ai_provider="none", raw={"ai": {"provider": "none"}})
    assert aimeasure.direct_status(cfg) == "direct AI citation measurement: unavailable (owner decision 2026-12-09)"
    assert aimeasure.kind_of("bing_ai.citations") == aimeasure.PROXY
    assert aimeasure.kind_of("aivis.citation_evidence") == aimeasure.REFERRAL
    assert aimeasure.kind_of("something new") == aimeasure.PROXY                   # never assumed a citation
    assert aimeasure.section(cfg)["direct_citations"] == aimeasure.DIRECT_OFF


def test_weekly_labels_bing_ai_citations_as_a_proxy_and_says_direct_measurement_is_off(rhome):
    from aeo.modules import weekly
    store.write_json(store.data("geo", f"{RD}.json"), {
        "ai_visibility": {"status": "measured", "sessions": 40, "prior_sessions": 30, "period": {"end": "2026-12-10"},
                          "bing_ai": {"status": "measured", "citations": 7}},
        "measurement": {"direct_citations": aimeasure.DIRECT_OFF}})
    lines, _ = weekly.ai_visibility_lines(RD)
    assert lines[0].startswith("AI visibility (referral: GA4")
    assert "Bing AI citations: 7 (proxy: Bing's AI Performance export)" in lines
    assert "Direct AI citation measurement: unavailable (owner decision 2026-12-09)" in lines


def test_opt_in_sampling_stays_off_and_the_benchmark_is_a_dry_run(monkeypatch):
    import requests
    monkeypatch.setattr(requests, "request", lambda *a, **k: pytest.fail("network"))
    spec = {"enabled": True, "monthly_cost_cap_usd": 5, "sample_size": 3, "prompts": ["best x", "x vs y"],
            "locale": "en-GB", "schedule": "weekly"}
    off = Config(sites=[RSITE], ai_provider="none", raw={"ai": {"provider": "none", "sampling": spec}})
    plan = aimeasure.benchmark_plan(off, RDAY)
    assert plan["would_run"] is False and "owner decision" in plan["why_not"] and plan["network"] is False
    assert (plan["calls_per_month"], plan["locale"], plan["prompts"]) == (24, "en-GB", ["best x", "x vs y"])
    on = Config(sites=[RSITE], ai_provider="anthropic", raw={"ai": {"provider": "anthropic", "sampling": spec}})
    assert aimeasure.benchmark_plan(on, RDAY)["would_run"] is True
    capped = Config(sites=[RSITE], ai_provider="anthropic",
                    raw={"ai": {"provider": "anthropic", "sampling": {**spec, "monthly_cost_cap_usd": 0.1}}})
    assert aimeasure.benchmark_plan(capped, RDAY)["why_not"] == "over the monthly cost cap"
    default = Config(sites=[RSITE], ai_provider="anthropic", raw={"ai": {"provider": "anthropic"}})
    assert aimeasure.sampling(default)["active"] is False                       # off unless opted in


# ---------------- C27.C outcome states and rollback per write ----------------

def test_outcomes_name_the_rollback_of_each_write_and_count_measured_changes_apart(rhome):
    from aeo import outcomes
    store.write_json(store.data("fixes", f"{RD}.json"), [
        {"fix": "content_tier_a", "id": "ta-1", "url": "https://a.com/x/", "result": "live", "date": "2026-12-10",
         "backup": "backups/a.com/1-2026-12-10-content_tier_a.html"},
        {"fix": "seo_description", "url": "https://a.com/y/", "result": "saved", "date": "2026-12-10"}])
    store.write_json(store.data("impact", f"{RD}.json"), {"changes": [
        {"status": "measuring: first full window after the change ends about 2027-01-07"},
        {"status": "helped: +12 clicks"}]})
    v = outcomes.verification(RD)
    assert v["with_backup"] == {"content_tier_a": 1, "seo_description": 0}
    recs = store.read_json(store.data("fixes", f"{RD}.json"), [])
    assert outcomes.rollback(recs[0], RD) == {"backup": "backups/a.com/1-2026-12-10-content_tier_a.html",
                                              "command": "python -m aeo revert-content ta-1 --site a.com"}
    assert outcomes.rollback(recs[1], RD)["command"] == "python -m aeo decide seo_meta_revert https://a.com/y/"
    assert outcomes.measured(RD) == {"measured": 1, "measuring": 1, "not_judged": 0}


# ---------------- C27.D the public dashboard is a summary; the detail is private ----------------

def test_dashboard_build_publishes_a_summary_and_keeps_the_detail_private(rhome, tmp_path):
    from aeo import site
    (rhome / "sites.yaml").write_text("repository: o/r\ndashboard: {public: summary}\nsites:\n  - domain: example.com\n"
                                      "    name: Example\n", encoding="utf-8")
    store.write_json(store.data("actions.json"), [
        {"id": 1, "site": "example.com", "action": "restore https://example.com/secret/ from backups/x.json", "source": "fix",
         "owner": "owner", "status": "open", "added": "2026-12-10"}])
    out = site.build(tmp_path / "dist", mirror=[str(tmp_path / "public")], today=RDAY)
    pub = (out / "data.json").read_text(encoding="utf-8")
    doc = json.loads(pub)
    assert doc["public_summary"] is True and doc["open_actions"] == 1 and doc["sites"] == 1
    assert "example.com/secret" not in pub and "backups/" not in pub and "decisions" not in doc
    assert not (out / "pages.json").exists() and not (out / "index.json").exists()
    full = json.loads((out / "private" / "data.json").read_text(encoding="utf-8"))
    assert any("example.com/secret" in a["action"] for a in full["actions"])
    assert (out / "private" / "pages.json").exists() and (tmp_path / "public" / "private" / "data.json").exists()


def test_without_the_setting_the_build_is_unchanged(rhome, tmp_path):
    from aeo import site
    (rhome / "sites.yaml").write_text("sites:\n  - domain: example.com\n    name: Example\n", encoding="utf-8")
    out = site.build(tmp_path / "dist", today=RDAY)
    assert "public_summary" not in json.loads((out / "data.json").read_text(encoding="utf-8"))
    assert (out / "pages.json").exists() and not (out / "private/data.json").exists()
    assert {p.name for p in (out / "private").iterdir()} == {"operations.json", "growth-example.com.json", "growth-batch.json"}
    assert not (out / "growth-example.com.json").exists()
    assert not (out / "growth-batch.json").exists()


def test_the_portfolio_keeps_the_split_off_until_cloudflare_access_exists_and_says_so(rhome, tmp_path):
    from pathlib import Path
    from aeo import site
    from aeo.config import load
    assert not site.split_public(load(Path(__file__).resolve().parents[1] / "sites.yaml"))
    (rhome / "sites.yaml").write_text("sites:\n  - domain: example.com\n    name: Example\n", encoding="utf-8")
    out = site.build(tmp_path / "dist", today=RDAY)
    assert json.loads((out / "data.json").read_text(encoding="utf-8"))["privacy"]["note"] == site.OPEN_NOTE
