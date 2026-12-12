"""Reviewed defects of the Growth OS release (docs/engine-contracts.md C31). No network."""
import itertools
from datetime import date

import pytest

from aeo import growth, priority, store

DAY = date(2026, 12, 12)


# ---------------- ranking (C31.E) ----------------

def _row(i, value, **kw):
    return {"id": i, "priority": "P2", "unit": "clicks/28d", "confidence": "medium", "risk": "low", "value": value, **kw}


def test_a_measured_cost_never_beats_value():
    rows = [_row(1, 1, cost_seconds=0.5), _row(2, 1000), _row(3, 1000, cost_seconds=9), _row(4, 1000, cost_seconds=2),
            _row(5, None, cost_seconds=0.1), _row(6, 1500, risk="high")]
    assert [r["id"] for r in sorted(rows, key=priority.sort_key)] == [4, 3, 2, 6, 1, 5]
    first = sorted(rows, key=priority.sort_key)
    for p in itertools.permutations(rows):                       # one order, whatever the order in
        assert sorted(p, key=priority.sort_key) == first


def test_only_open_rows_that_report_a_problem_are_critical():
    good = {"source": "index:site_suppression", "priority": "P4", "executor": "info", "execution": "MONITOR",
            "action": "No manual action or security issue (checked 2026-12-04)"}
    assert not priority.critical(good)
    assert not priority.critical({**good, "blocker": True})
    assert not priority.critical({"source": "triage:server_error", "status": "done", "executor": "owner"})
    assert priority.critical({"source": "index:site_suppression", "executor": "owner", "blocker": True})
    assert priority.critical({"source": "regression:noindex", "executor": "auto"})


# ---------------- a panel approval is a list of numbers into the proposals shown (C31.B) ----------------

def test_a_panel_approval_of_an_older_proposal_list_is_blocked(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from aeo import control
    from aeo.modules import panel
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = SimpleNamespace(domain="a.com", auto_fix=None)
    items = [{"n": 1, "kind": "ADD", "new": "Q1?", "monitor": "buyer", "source": "gsc"},
             {"n": 2, "kind": "ADD", "new": "Q2?", "monitor": "buyer", "source": "gsc"}]
    panel.save_registry(site, {"questions": [], "proposals": [{"date": "2026-12-09", "items": items}]})
    shown = growth.panel_fingerprint(site)
    cfg, ctx = SimpleNamespace(sites=[site]), SimpleNamespace(day=DAY, deliver=True)

    def ask(i, picks):
        store.write_json(store.path("control", "decisions", f"d-{i}.json"),
                         {"id": f"d-{i}", "at": f"2026-12-12T00:00:0{i}Z", "by": "owner", "kind": "panel",
                          "target": f"a.com:{picks}", "decision": "approve", "note": "", "fingerprint": shown})
        return control.apply(ctx, cfg, log=lambda *_: None)[0]["result"]
    assert ask(1, "1") == "ADD: Q1?"
    assert ask(2, "2") == "ADD: Q2?"                              # a second approval from the same list still counts
    reg = panel.load_registry(site)
    reg["proposals"].insert(0, {"date": "2026-12-16", "items": [{**items[0], "new": "Never shown?"}]})
    panel.save_registry(site, reg)
    assert ask(3, "1").startswith("blocked")
    assert all(q["text"] != "Never shown?" for q in panel.load_registry(site)["questions"])


# ---------------- refresh in two lanes while AI is off (C13.A) ----------------

def _refresh_run(root, monkeypatch, lanes: bool):
    """The real refresh step (approved refreshes without a WordPress login, Tier A on) for six sites; every file it
    left under `root`, and the peak of sites at work at once."""
    import argparse
    import json
    import threading
    import time
    from types import SimpleNamespace

    from aeo import cli
    from aeo.config import Config, Site
    from aeo.modules import Ctx, doctor, refresh, tier_a
    monkeypatch.setattr(store, "ROOT", root)
    monkeypatch.setattr(doctor, "stale_for", lambda *a: "")
    sites = [Site(domain=f"s{i}.com", wordpress=True, auto_fix=[tier_a.KIND]) for i in range(6)]
    for s in sites:
        monkeypatch.delenv("WP_AUTH_" + s.domain.upper().replace(".", "_"), raising=False)
        url = f"https://{s.domain}/a/"
        store.write_json(store.data("audit", f"{s.domain}.json"), {url: {"url": url, "status": 200}})
        store.write_json(store.data("refresh", f"{s.domain}.json"), {"items": [
            {"id": f"r-{s.domain}-{n}", "url": url, "post_id": n, "status": "approved", "approved": {"fact_checked": True},
             "ops": [{"op": "replace_text", "find": "old text", "replace": "new text", "required": True}]} for n in (1, 2)]})
    live, peak, lock = set(), [0], threading.Lock()

    def rendered(url, pid):
        with lock:
            live.add(url)
            peak[0] = max(peak[0], len(live))
        time.sleep(0.02)
        with lock:
            live.discard(url)
        return f"<p>old text of {url}</p>", "2026-01-01"
    monkeypatch.setattr(refresh, "rendered", rendered)
    cfg = Config(sites=sites, ai_provider="none" if lanes else "auto")
    assert cfg.ai_off is lanes
    ctx = Ctx(cfg=cfg, day=DAY, drafter=SimpleNamespace(available=False), log=lambda *a: None, deliver=False)
    args = argparse.Namespace(apply=True, autopilot=False, no_fix=False, command="refresh", control_failed="", draft=False, slot="")
    out = cli.run_step("refresh", ctx, sites, args)
    assert list(out) == [s.domain for s in sites] and all(r["previewed"] == 2 and "error" not in r for r in out.values()), out
    files = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.name not in ("actions.json", "runlog.jsonl"):
            doc = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                doc.pop("timing", None)
            files[str(p.relative_to(root))] = doc
    rows = sorted((r["site"], r["action"]) for r in store.actions())
    ids = [r["id"] for r in store.actions()]
    assert len(set(ids)) == len(ids) == 6
    return files, rows, sorted(r["site"] for r in store.read_jsonl(store.data("runlog.jsonl"))), peak[0]


def test_two_refresh_lanes_with_ai_off_leave_exactly_what_one_lane_leaves(tmp_path, monkeypatch):
    one = _refresh_run(tmp_path / "one", monkeypatch, lanes=False)
    two = _refresh_run(tmp_path / "two", monkeypatch, lanes=True)
    assert one[3] == 1 and two[3] == 2
    assert one[:3] == two[:3] and any("tier_a" in f for f in one[0])


def test_a_rollback_in_one_lane_is_no_rollback_in_the_other(tmp_path, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from aeo import limits, sharedlocks
    from aeo.wp import WriteConflict
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(limits.path(), {"*": {"limit": 0, "exclude": []}})
    meet = threading.Barrier(2, timeout=10)

    def undo():
        with sharedlocks.restoring():
            meet.wait()
            limits.reserve("save", "a.com", "https://a.com/x", sharedlocks.restoring_now(), restore=True)
            meet.wait()

    def new():
        meet.wait()
        with pytest.raises(WriteConflict):
            limits.reserve("save", "b.com", "https://b.com/x", sharedlocks.restoring_now())
        meet.wait()
    with ThreadPoolExecutor(2) as pool:
        for f in [pool.submit(undo), pool.submit(new)]:
            f.result()

