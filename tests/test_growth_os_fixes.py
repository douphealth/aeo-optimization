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
