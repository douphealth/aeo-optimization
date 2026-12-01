"""Scheduler slots, failure reporting and comment-driven decisions (December 2026 upgrade)."""
import json
from datetime import date
from pathlib import Path

import pytest
import yaml

from aeo import cli, comment_control, store

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 1)


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path, raising=False)
    monkeypatch.setattr(store, "data", lambda *p: tmp_path.joinpath("data", *p))
    return tmp_path


def _mark(home, name, obj=None):
    p = home / "data" / "runs" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj or {}), encoding="utf-8")


def test_morning_due_from_five_and_only_once(home):
    assert cli.resolve_slot(DAY, 4) is None
    assert cli.resolve_slot(DAY, 5) == "morning"
    assert cli.resolve_slot(DAY, 23) == "morning"        # a trigger that arrives late still runs the morning chain
    _mark(home, f"{DAY}-morning.json")
    assert cli.resolve_slot(DAY, 9) is None
    assert cli.resolve_slot(DAY, 15) == "afternoon"
    _mark(home, f"{DAY}-afternoon.json")
    assert cli.resolve_slot(DAY, 20) is None


def test_afternoon_waits_for_the_morning_but_not_forever(home):
    assert cli.resolve_slot(DAY, 16) == "morning"
    _mark(home, f"attempts/{DAY}-morning.json", {"n": 1})
    assert cli.resolve_slot(DAY, 16) == "morning"        # one more try after a timed-out run
    _mark(home, f"attempts/{DAY}-morning.json", {"n": 2})
    assert cli.resolve_slot(DAY, 16) == "afternoon"      # two failed mornings: move on
    _mark(home, f"attempts/{DAY}-afternoon.json", {"n": 2})
    assert cli.resolve_slot(DAY, 18) is None


def test_attempts_are_counted_outside_the_run_summaries(home):
    cli._attempt(DAY, "morning")
    cli._attempt(DAY, "morning")
    assert json.loads((home / "data" / "runs" / "attempts" / f"{DAY}-morning.json").read_text())["n"] == 2
    assert not list((home / "data" / "runs").glob("*.json"))     # site._run_files reads data/runs/*.json as runs


def test_failures_only_counts_raised_steps():
    steps = {"crawl": {"a.com": {"error": "TypeError: x", "failed": True, "seconds": 1}, "b.com": {"error": "no access"}},
             "updates": {"error": "ConnectionError", "failed": True}, "standup": {"a.com": {"posted": 1}}}
    got = cli.failures(steps)
    assert {(e["step"], e["site"]) for e in got} == {("crawl", "a.com"), ("updates", "")}


def test_gh_output(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    cli._gh_output("due", "none")
    assert out.read_text() == "due=none\n"


def test_comment_parse_approval_note_and_simple_commands():
    body = """/approve r-3426-20261130
I fact-checked this
e1: My philodendron sits 2 m from an east window, about 4 hours of direct sun.
E2: Leaves yellowed within a week in the south window.
/done 45
/pause plantastichaven.com
just chatting
/unknown thing"""
    rows = comment_control.parse(body)
    assert [(k, t, d) for k, t, d, _ in rows] == [("refresh", "r-3426-20261130", "approve"), ("action", "45", "done"),
                                                  ("site", "plantastichaven.com", "pause")]
    note = json.loads(rows[0][3])
    assert note["fact_checked"] is True
    assert set(note["evidence"]) == {"e1", "e2"} and "east window" in note["evidence"]["e1"]
    assert "waived" not in note


def test_comment_without_fact_check_stays_false():
    rows = comment_control.parse("/approve r-1\nwaive: no photo yet")
    note = json.loads(rows[0][3])
    assert note == {"fact_checked": False, "waived": "no photo yet"}


def test_comment_run_records_through_control(monkeypatch):
    seen = []
    monkeypatch.setattr(comment_control.control, "record",
                        lambda kind, target, decision, by, note, cfg: seen.append((kind, target, decision, by)) or
                        {"id": "d-1", "kind": kind, "target": target, "decision": decision})
    reply = comment_control.run("/reject r-9\n/dismiss 3", by="owner-login", cfg=None)
    assert seen == [("refresh", "r-9", "reject", "owner-login"), ("action", "3", "dismiss", "owner-login")]
    assert reply.count("recorded") == 2
    assert "No command" in comment_control.run("hello", by="x", cfg=None)


def test_workflows_wake_hourly_and_skip_empty_commits():
    wf = yaml.safe_load((ROOT / ".github/workflows/aeo-autopilot.yml").read_text(encoding="utf-8"))
    assert wf[True]["schedule"] == [{"cron": "17 * * * *"}]
    job = wf["jobs"]["run"]
    assert job["env"]["PYTHONUNBUFFERED"] == "1"
    commit = next(s for s in job["steps"] if s.get("name") == "Commit results")
    assert "steps.run.outputs.due != 'none'" in commit["if"]
    run = next(s for s in job["steps"] if s.get("name") == "Run")
    assert "'auto'" in run["env"]["SLOT"]


def test_comment_workflow_is_owner_only_and_never_interpolates_the_body():
    text = (ROOT / ".github/workflows/aeo-comment-control.yml").read_text(encoding="utf-8")
    wf = yaml.safe_load(text)
    job = wf["jobs"]["decide"]
    assert "author_association == 'OWNER'" in job["if"]
    for step in job["steps"]:
        assert "github.event.comment.body" not in step.get("run", "")   # only ever via env
    assert wf["concurrency"]["group"] != "aeo-engine"
