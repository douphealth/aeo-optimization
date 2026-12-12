"""Growth OS contracts. No network, credentials or live writes."""
from datetime import date
from concurrent.futures import ThreadPoolExecutor

import pytest

from aeo import control, execution, growth, journal, limits, priority, store
from aeo.modules import impact
from aeo.wp import WriteConflict
from test_dashboard_v4 import _build, _render, home  # noqa: F401
from test_v21_recovery import D, S, site_files  # noqa: F401

DAY = date(2026, 12, 12)


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)


def test_api_cost_bands_and_index_precedence():
    base = dict(priority="P2", value=10, unit="clicks/28d", confidence="medium", risk="low")
    items = [{**base, "id":1}, {**base, "id":2, "index_evidence":1},
             {**base, "id":3, "blocker":True, "value":None}, {**base, "id":4, "cost_seconds":2},
             {**base, "id":5, "cost_seconds":1}, {**base, "id":6, "cost_seconds":2, "risk":"high"}]
    assert [r["id"] for r in sorted(items,key=priority.sort_key)] == [3,2,5,4,1,6]     # cost breaks ties only; risk discounts the value
    m = execution.mission({**items[2], "site":D, "action":"check", "depends_on":[2]})
    assert m["state"]=="blocked" and m["expected_benefit"] is None
    assert m["operation_id"] != execution.mission({**items[2],"site":D,"action":"changed"})["operation_id"]


def test_cap_concurrent_ambiguous_sends_and_exclusions(isolated):
    limits.apply("*",'{"limit":3,"exclude":["/hold/"]}',{})
    def reserve(i):
        try:
            limits.reserve("save",D,"https://fit.example/u",False,req=str(i))
            return True
        except WriteConflict:
            return False
    with pytest.raises(WriteConflict):
        limits.reserve("save",D,"https://fit.example/%68old/p",False)
    with ThreadPoolExecutor(max_workers=5) as pool:
        assert sum(pool.map(reserve,range(12)))==3
    assert len(journal.unfinished(D))==3
    limits.reserve("restore",D,"https://fit.example/hold/p",True,restore=True)
    limits.path().write_text("{")
    assert not reserve(13)


def test_bounded_recovery_no_write_and_no_same_day_replay(site_files):
    store.write_json(store.data("indexation",D+".json"), {"rate":.01})
    seen=[]
    def check(urls):
        seen.extend(urls)
        return {}
    assert growth.investigate(S,DAY,limit=1,checker=check)=={"checked":1,"unknown":1}
    growth.investigate(S,DAY,limit=1,checker=check)
    assert len(set(seen))==len(seen)
    doc=growth.cohort(S,DAY)
    assert all(r["mission"]["url"]==r["url"] for r in doc["rows"])
    assert not store.data("fixes").exists()
    assert not store.data("recovery",D+".json").exists()
    assert store.read_json(growth.checks_path(D))[seen[0]]["state"]=="unknown"
    growth.investigate(S,DAY,limit=1,checker=lambda us:{u:200 for u in us})      # C31.A: an HTTP 200 is not a verification
    assert {c["state"] for c in store.read_json(growth.checks_path(D)).values()}=={"unknown","reachable"}


def test_recovery_movement_requires_aligned_observations(monkeypatch):
    rows={}
    monkeypatch.setattr(impact,"inspection_log",lambda *a,**k:rows)
    assert growth.movement(D,DAY)["gains"] is None
    rows["u"]=[["2026-11-02","2026-11-06","crawled",""],["2026-12-01","2026-12-01","indexed",""]]
    rows["v"]=[["2026-12-02","2026-12-02","indexed",""]]
    rows["w"]=[["2026-09-10","2026-12-01","indexed",""]]
    x=growth.movement(D,DAY)
    assert (x["compared"],x["gains"],x["losses"])==(1,1,0)


def test_receipts_require_exact_ids(isolated,monkeypatch):
    monkeypatch.setenv("GITHUB_RUN_ID","42")
    rows=[{"date":str(DAY),"url":"https://fit.example/a","fix":"meta_trim","result":"live"}]
    growth.stamp(D,rows)
    store.write_json(store.data("fixes",D+".json"),rows+[{"result":"live"}])
    assert growth.receipts([D])=={"42":{"verified":1}}
    store.write_json(store.data("impact",D+".json"),{"changes":[{**rows[0],"status":"measured"}]})
    assert growth.receipts([D])["42"]["measured"]==1


def test_refresh_revision_drift_is_refused(isolated):
    draft={"id":"r-a","status":"drafted","ops":[{"after":"first"}]}
    path=store.data("refresh",D+".json")
    store.write_json(path,{"items":[draft]})
    fp=growth.fingerprint(draft)
    assert control.matches_refresh("r-a",fp)
    draft["ops"][0]["after"]="second"
    store.write_json(path,{"items":[draft]})
    assert not control.matches_refresh("r-a",fp)


def test_portfolio_resume_preserves_owner_pauses(isolated):
    from types import SimpleNamespace
    cfg=SimpleNamespace(sites=[S,SimpleNamespace(domain="b.example")])
    store.write_json(store.path("control","settings.json"),{"paused":[D],"fixes":{}})
    for decision,expected in [("pause",[D,"b.example"]),("resume",[D])]:
        control.record("portfolio","*",decision,cfg=cfg)
        control.apply(SimpleNamespace(day=DAY),cfg)
        assert sorted(control.settings()["paused"])==sorted(expected)

def test_workspaces_and_first_paint(home):
    import json
    from aeo import site
    import re
    # Keep stripping full-line comments safe. The legacy file uses a literal backtick in one regex.
    source = (site.ASSETS / "app.js").read_text(encoding="utf-8")
    for line in source.splitlines():
        if not line.lstrip().startswith("//"):
            assert re.sub(r"\\`", "", line.replace("[^\\w`]", "")).count("`") % 2 == 0
            assert not line.endswith("\\")
    data = _build(home)
    now = "2026-12-04T08:00:00Z"
    out = _render(data, now, "command","websites","growth","review","results","website/a.com","growth/2?site=a.com")
    assert len(out["nav"]) == 5
    assert "Next missions" in out["views"]["command"]["main"]
    assert "OWNER-ROW-A" in out["views"]["growth/2?site=a.com"]["main"]
    assert "OWNER-ROW-B" not in out["views"]["growth/2?site=a.com"]["main"]
    d = json.loads(data.read_text(encoding="utf-8"))
    d["actions"].append({"status":"done","site":"a.com"})
    data.write_text(json.dumps(d),encoding="utf-8")
    (data.parent / "more.json").unlink()
    cold = _render(data, now, "command", "websites")
    assert "Next missions" in cold["views"]["command"]["main"]
    assert "Portfolio" in cold["views"]["websites"]["main"]


def test_observed_handler_cost_only_for_matching_successful_work(monkeypatch, isolated):
    from types import SimpleNamespace
    monkeypatch.setattr(execution, "target", lambda *a: (execution.AUTO_RESEARCH, "validate.refetch"))
    args = ({"id": 8}, SimpleNamespace(site=S, day=DAY), "auto", "")
    rec = dict(day=str(DAY), status="done", handler="validate.refetch", batch_seconds=5, batch_rows=2)
    assert execution.classify(*args, docs={"8": rec})["cost_seconds"] == 2.5
    for changes in ({"handler":"other"}, {"status":"failed"}, {"batch_rows":0}):
        assert "cost_seconds" not in execution.classify(*args, docs={"8": {**rec, **changes}})


def test_preview_is_private_and_reuses_fixer_plan(home, monkeypatch):
    import json
    from aeo.modules import fixer
    calls=[]
    def plan(ctx, site, enabled):
        assert set(enabled) <= {"internal_links", "meta_trim"}
        assert not ctx.deliver
        calls.append(site.domain)
        return [{"fix":"internal_links", "target":"https://a.com/target", "anchors":["preview-only-anchor"], "sources":[]}]
    monkeypatch.setattr(fixer,"plan",plan)
    from aeo.config import Config
    monkeypatch.setattr(Config,"fixes_for",lambda self, site: ["meta_trim","internal_links","duplicate_draft"])
    data=_build(home)
    batch=json.loads((data.parent/"private"/"growth-batch.json").read_text(encoding="utf-8"))
    assert calls and "preview-only-anchor" in json.dumps(batch)
    assert all("preview-only-anchor" not in p.read_text(encoding="utf-8") for p in data.parent.glob("*.json"))
