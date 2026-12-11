"""v20 (C29.E): autonomy numbers with their full denominator. The conditional autonomous rate is labelled and shown
beside its attribution coverage; every closer records which module closed a row and on what evidence; expiry is
never completed work."""
from datetime import date

import pytest

from aeo import outcomes, store

DAY = date(2026, 12, 11)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


def _rows():
    return [
        {"id": 1, "site": "a.com", "source": "fix:x", "status": "done", "added": "2026-12-01", "done": "2026-12-05",
         "evidence": "done: written by the engine on 2026-12-05", "execution": "AUTO_EXECUTE"},
        {"id": 2, "site": "a.com", "source": "gsc", "status": "done", "added": "2026-12-01", "done": "2026-12-05",
         "evidence": "done: not re-detected on 2026-12-05"},
        {"id": 3, "site": "a.com", "source": "gsc", "status": "done", "added": "2026-12-01", "done": "2026-12-05",
         "evidence": "done: expired: not raised for 7 days"},
        {"id": 4, "site": "a.com", "source": "gsc", "status": "done", "added": "2026-12-01", "done": "2026-12-06",
         "evidence": "done: closed by hand via dashboard"},
        {"id": 5, "site": "a.com", "source": "crawler", "status": "open", "added": "2026-12-02", "execution": "MONITOR"},
        {"id": 6, "site": "a.com", "source": "crawler", "status": "open", "added": "2026-12-02", "execution": "BLOCKED_DEPENDENCY"},
        {"id": 7, "site": "a.com", "source": "gsc", "status": "open", "added": "2026-12-02", "execution": "HUMAN_APPROVAL_REQUIRED"},
    ]


def test_the_conditional_rate_is_labelled_and_shown_with_its_coverage():
    c = outcomes.closures(_rows())
    assert c["autonomous_rate"] == 0.5 and "attributed closes only" in c["autonomous_rate_label"]
    assert c["attributed"] == 2 and c["unknown"] == 1 and c["attribution_coverage"] == round(2 / 3, 3)
    assert c["housekeeping"] == 1, "expiry is housekeeping, never completed work"


def test_the_funnel_counts_every_row_once_in_its_place(home):
    store.write_json(store.data("runs", "2026-12-06-morning.json"), {"attempt": 3})
    store.write_json(store.data("runs", "2026-12-07-morning.json"), {"attempt": 1})
    f = outcomes.funnel(_rows(), date(2026, 12, 1))
    assert f == {"discovered": 7, "eligible": 1, "verified_autonomous": 1, "manual": 1, "unknown": 1, "expired": 1,
                 "housekeeping": 0, "monitored": 1, "blocked": 1, "human_open": 1, "retries": 2}


def test_the_weekly_line_says_how_much_is_attributed(home):
    store.save_actions(_rows())
    line = outcomes.weekly_line("a.com", store.actions(), DAY)
    assert "of attributed closes" in line and "no known closer (attribution 67%)" in line


def test_every_closer_records_its_module_and_evidence(home):
    store.write_json(store.data(store.ACTIONS), [  # the tracker as v19 left it
                        {"id": 1, "site": "a.com", "source": "gsc:declining_page", "status": "open", "added": "2026-12-01",
                         "key": "k1", "action": "a"},
                        {"id": 2, "site": "a.com", "source": "crawler", "status": "open", "added": "2026-12-01", "action": "b"},
                        {"id": 3, "site": "a.com", "source": "crawler", "status": "open", "added": "2026-12-01", "action": "c"},
                        {"id": 9, "site": "a.com", "source": "old", "status": "done", "added": "2026-11-01", "done": "2026-11-02"}])
    store.sweep({("gsc", "a.com"): {"other"}}, "2026-12-05")
    store.close_action(2, date(2026, 12, 5), "the engine checked the page: fixed")
    rows = store.actions()
    rows[2]["status"], rows[2]["done"] = "done", "2026-12-05"      # a module that closes a row itself
    store.save_actions(rows)
    by = {r["id"]: r.get("closed_by") for r in store.actions()}
    assert by[1]["how"] == "sweep" and by[1]["module"] == "gsc" and "who fixed it is not known" in by[1]["evidence"]
    assert by[2]["module"] == __name__ and by[2]["evidence"] == "the engine checked the page: fixed"
    assert by[3]["module"] == __name__
    assert by[9] is None, "a row closed before v20 is never re-attributed"
    c = outcomes.closures(store.actions())
    assert c["recorded_closer"] == 3 and c["unknown_by_module"]["gsc"] == 1
