"""Owner actions (docs/engine-contracts.md C6): stable keys, last_seen, and the sweep that closes what a source no
longer finds."""
from __future__ import annotations

from datetime import date

import pytest

from aeo import store

D1, D2, D3 = date(2026, 11, 29), date(2026, 11, 30), date(2026, 12, 1)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


def test_every_call_stamps_last_seen(home):
    row, created = store.add_action("a.com", "fix 3 titles", "gsc:ctr", "agent", when=D1)
    assert created and row["last_seen"] == "2026-11-29" and row["added"] == "2026-11-29"
    again, created = store.add_action("a.com", "Fix 3 titles ", "gsc:ctr", "agent", when=D2)
    assert not created and again["id"] == row["id"]
    assert store.actions()[0]["last_seen"] == "2026-11-30"                       # saved, not only returned
    store.add_action("a.com", "fix 3 titles", "gsc:ctr", "agent", when=D1)        # a replayed older day
    assert store.actions()[0]["last_seen"] == "2026-11-30"                       # never moves back


def test_an_explicit_key_wins_over_the_text(home):
    row, _ = store.add_action("a.com", "shorten 3 meta descriptions", "publish-to-index", "Eng", key="publish-meta", when=D1)
    same, created = store.add_action("a.com", "shorten 5 meta descriptions", "publish-to-index", "Eng", key="publish-meta", when=D2)
    assert not created and same["id"] == row["id"] and same["action"] == "shorten 5 meta descriptions"   # v14: current words
    assert same["history"] == [{"day": row["added"], "action": "shorten 3 meta descriptions"}]
    other, created = store.add_action("b.com", "shorten 5 meta descriptions", "publish-to-index", "Eng", key="publish-meta", when=D2)
    assert created                                                                 # keys are per site


def test_a_text_keyed_row_is_adopted_by_its_new_stable_key(home):
    old, _ = store.add_action("a.com", "add internal links to 4 pages", "links", "agent", when=D1)
    row, created = store.add_action("a.com", "add internal links to 4 pages", "links", "agent", key="links-plan", when=D2)
    assert not created and row["id"] == old["id"] and store.actions()[0]["key"] == "links-plan"
    assert len(store.actions()) == 1


def test_sweep_closes_only_what_a_source_that_ran_did_not_raise(home):
    keep, _ = store.add_action("a.com", "fix A", "crawler monitor", "Eng", when=D1)
    gone, _ = store.add_action("a.com", "fix B", "crawler monitor", "Eng", when=D1)
    idle, _ = store.add_action("a.com", "fix C", "entity audit", "owner", when=D1)
    mine, _ = store.add_action("a.com", "call the host", "owner request", "owner", when=D1)
    store.add_action("a.com", "fix A", "crawler monitor", "Eng", when=D2)         # the crawler ran today and raised A again
    assert store.sweep({"crawler monitor"}, D2) == 1
    rows = {r["id"]: r for r in store.actions()}
    assert rows[gone["id"]]["status"] == "done" and rows[gone["id"]]["done"] == "2026-11-30"
    assert rows[gone["id"]]["evidence"].endswith("not re-detected on 2026-11-30")
    assert rows[keep["id"]]["status"] == "open"
    assert rows[idle["id"]]["status"] == "open" and rows[mine["id"]]["status"] == "open"   # their sources did not run
    assert store.sweep({"crawler monitor"}, D2) == 0                              # nothing left to close


def test_sweep_leaves_rows_raised_today_and_old_rows_without_last_seen(home):
    store.save_actions([
        {"id": 1, "site": "a.com", "action": "legacy", "source": "links", "owner": "agent", "status": "open", "added": "2026-11-28", "key": "legacy"},
        {"id": 2, "site": "a.com", "action": "new today", "source": "links", "owner": "agent", "status": "open", "added": "2026-12-01", "key": "n"},
        {"id": 3, "site": "a.com", "action": "closed", "source": "links", "owner": "agent", "status": "done", "added": "2026-11-01", "done": "2026-11-02"}])
    assert store.sweep(["links"], D3) == 1                                         # the legacy row was not raised today
    rows = {r["id"]: r for r in store.actions()}
    assert rows[1]["status"] == "done" and rows[2]["status"] == "open" and rows[3]["done"] == "2026-11-02"


def test_sweep_by_site(home):
    a, _ = store.add_action("a.com", "fix X", "gsc:ctr", "agent", when=D1)
    b, _ = store.add_action("b.com", "fix X", "gsc:ctr", "agent", when=D1)
    assert store.sweep([("gsc:ctr", "a.com")], D2) == 1                          # a run limited to a.com
    rows = {r["id"]: r for r in store.actions()}
    assert rows[a["id"]]["status"] == "done" and rows[b["id"]]["status"] == "open"
    assert store.sweep(["gsc:ctr"], D2, sites=["c.com"]) == 0
    assert store.sweep([], D2) == 0 and store.sweep(None, D2) == 0
