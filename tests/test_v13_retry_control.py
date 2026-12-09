"""Engine v13: a slot is done only when no step in its record failed; a retry re-runs only the failed steps and sites
(merged into the same record, with a per-step checkpoint for runs a timeout stops); the last attempt ends the slot and
the run log names what stayed failed. Control fails closed: when the owner's decisions or control/settings.json cannot
be applied, every live-site write is skipped for the run. A retried fix step cannot save the same post twice.
No network."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from aeo import cli, control, notify, store, wake
from aeo.config import norm_url
from aeo.modules import fixer

YAML = """timezone: Europe/Athens
owner: owner
auto_fix: [affiliate_rel]
submit_to_index: false
sites:
  - {domain: a.com, name: A, wordpress: true}
  - {domain: b.com, name: B, wordpress: true}
"""
DAY = "2026-12-03"     # a Thursday


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setitem(notify.DISABLED, "value", notify.DISABLED.get("value", False))
    (tmp_path / "sites.yaml").write_text(YAML, encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "gh-output"))
    monkeypatch.setenv("AEO_NOW", f"{DAY}T07:03")
    return tmp_path


class Killed(BaseException):
    """Stands in for the job timeout: nothing after it runs, not even the run record."""


def _fake_steps(monkeypatch, fail=None, kill=None):
    """run_step stand-in: records (slot, step, domains); `fail` {step: domains or "all"} fails them; `kill` stops the
    process at that step. `control` runs for real."""
    calls, real = [], cli.run_step

    def run_step(step, ctx, sites, args, current=None):
        if step == "control":
            calls.append((args.slot, step, ()))
            return real(step, ctx, sites, args, current)
        calls.append((args.slot, step, tuple(s.domain for s in sites)))
        if kill == step:
            raise Killed()
        bad = (fail or {}).get(step)
        if bad == "all":
            return {"error": "RuntimeError: boom", "failed": True}
        return {s.domain: ({"error": "RuntimeError: boom", "failed": True} if bad and s.domain in bad else {"ok": 1})
                for s in sites}
    monkeypatch.setattr(cli, "run_step", run_step)
    return calls


def _record(slot="morning"):
    return store.read_json(store.data("runs", f"{DAY}-{slot}.json"))


def _wake(home, hour):
    return wake.due_now(home, datetime(2026, 12, 3, hour - 2, 30, tzinfo=timezone.utc))[0]   # Athens = UTC+2


# ---------------- 1. completion and retry ----------------

def test_a_record_with_a_failed_step_is_not_done_until_its_attempts_are_used(home):
    runs = home / "data" / "runs"
    runs.mkdir(parents=True)
    (runs / f"{DAY}-morning.json").write_text(json.dumps(
        {"steps": {"crawl": {"a.com": {"failed": True, "error": "x"}}}, "errors": [{"step": "crawl", "site": "a.com", "error": "x"}]}))
    (runs / "attempts").mkdir()
    (runs / "attempts" / f"{DAY}-morning.json").write_text('{"n": 1}')
    assert _wake(home, 9) == "morning" == cli.resolve_slot(datetime(2026, 12, 3).date(), 9)
    assert _wake(home, 16) == "morning"                     # the afternoon waits for the morning's retry
    (runs / "attempts" / f"{DAY}-morning.json").write_text('{"n": 2}')
    assert _wake(home, 9) is None and _wake(home, 16) == "afternoon"     # no endless retries
    # a record from before "errors" existed: its failures are read from the steps
    (runs / "attempts" / f"{DAY}-morning.json").write_text('{"n": 1}')
    (runs / f"{DAY}-morning.json").write_text(json.dumps({"steps": {"doctor": {"failed": True}}}))
    assert _wake(home, 9) == "morning"
    (runs / f"{DAY}-morning.json").write_text(json.dumps({"steps": {"doctor": {}}}))
    assert _wake(home, 9) is None


def test_a_retry_runs_only_the_failed_steps_and_sites_and_merges_the_record(home, monkeypatch):
    calls = _fake_steps(monkeypatch, fail={"crawl": ["a.com"], "fix": "all"})
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 1
    first = _record()
    assert {(e["step"], e["site"]) for e in first["errors"]} == {("crawl", "a.com"), ("fix", "")}
    steps_first = list(first["steps"])
    assert not store.data("runs", "checkpoints", f"{DAY}-morning.json").exists()   # the record replaced it
    log = store.read_jsonl(store.data("runlog.jsonl"))
    assert "the next wake-up re-runs only these: crawl (a.com); fix" in log[-1]["summary"]

    calls.clear()
    monkeypatch.setenv("AEO_NOW", f"{DAY}T08:17")
    _fake_steps(monkeypatch)            # the cause went away
    calls = _fake_steps(monkeypatch)
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0
    assert calls == [("morning", "control", ()), ("morning", "crawl", ("a.com",)), ("morning", "fix", ("a.com", "b.com"))]
    rec = _record()
    assert rec["errors"] == [] and rec["attempt"] == 2 and list(rec["steps"]) == steps_first
    assert rec["steps"]["crawl"] == {"a.com": {"ok": 1}, "b.com": {"ok": 1}}      # b.com's first result kept, a.com's new
    assert rec["retried"] == [{"step": "control", "sites": []}, {"step": "crawl", "sites": ["a.com"]},
                              {"step": "fix", "sites": []}]
    assert set(rec["retry_step_seconds"]) == {"control", "crawl", "fix"} and set(rec["step_seconds"]) == set(steps_first)

    calls.clear()
    monkeypatch.setenv("AEO_NOW", f"{DAY}T09:17")
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0 and calls == []     # done: nothing runs again


def test_after_the_last_attempt_the_slot_is_over_and_the_run_log_names_what_stayed_failed(home, monkeypatch):
    _fake_steps(monkeypatch, fail={"standup": ["b.com"]})
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 1
    monkeypatch.setenv("AEO_NOW", f"{DAY}T08:17")
    calls = _fake_steps(monkeypatch, fail={"standup": ["b.com"]})
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 1
    assert calls == [("morning", "control", ()), ("morning", "standup", ("b.com",))]
    rec = _record()
    assert rec["stayed_failed"] == [{"step": "standup", "site": "b.com", "error": "RuntimeError: boom"}]
    last = store.read_jsonl(store.data("runlog.jsonl"))[-1]
    assert last["module"] == "autopilot" and "still failed after attempt 2 of 2" in last["summary"] and "standup (b.com)" in last["summary"]
    calls.clear()
    monkeypatch.setenv("AEO_NOW", f"{DAY}T09:17")
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0 and calls == []
    assert _wake(home, 9) is None


def test_a_run_the_timeout_stops_is_continued_from_its_checkpoint(home, monkeypatch):
    calls = _fake_steps(monkeypatch, kill="standup")
    with pytest.raises(Killed):
        cli.main(["autopilot", "--slot", "auto", "--no-post"])
    assert not store.data("runs", f"{DAY}-morning.json").exists()
    cp = store.read_json(store.data("runs", "checkpoints", f"{DAY}-morning.json"))
    done_before = [s for _, s, _ in calls if s != "standup"]
    assert list(cp["steps"]) == done_before
    assert _wake(home, 9) == "morning"                   # no record: attempt 2 of 2 is due
    monkeypatch.setenv("AEO_NOW", f"{DAY}T08:17")
    calls = _fake_steps(monkeypatch)
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0
    ran = [s for _, s, _ in calls]
    assert ran[0] == "control" and "fix" not in ran and "crawl" not in ran and ran[1] == "standup"
    rec = _record()
    assert rec["resumed_from"] == "checkpoint" and rec["errors"] == [] and "fix" in rec["steps"]


# ---------------- 2. control fails closed ----------------

def _writes_skipped(rec):
    return {k for k, v in rec["steps"].items() if isinstance(v, dict) and str(v.get("error", "")).startswith(cli.CONTROL_FAILED)}


def test_a_control_failure_skips_every_live_write_and_read_only_steps_still_run(home, monkeypatch):
    def broken(*a, **k):
        raise ValueError("decision file unreadable")
    monkeypatch.setattr(control, "apply", broken)
    calls = _fake_steps(monkeypatch)
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 1
    ran = {s for _, s, _ in calls}
    rec = _record()
    writes = {s for s in rec["steps"] if s in cli.LIVE_WRITES}
    assert writes >= {"fix", "refresh", "demand"}                 # Thursday's chain with a fix switched on
    skipped = writes - set(cli.READ_ONLY_WHEN_FAILED)
    assert not skipped & ran and _writes_skipped(rec) == writes   # every write is skipped or ran read-only, all marked
    assert writes & set(cli.READ_ONLY_WHEN_FAILED) <= ran         # demand and refresh ran their read-only part
    assert {"pull", "crawl", "standup", "doctor"} <= ran          # read-only steps ran
    assert rec["steps"]["control"]["failed"] is True
    assert {e["step"] for e in rec["errors"]} == writes | {"control"}
    # the retry: control applies now, so the skipped writes (and only they) run
    monkeypatch.undo()
    monkeypatch.setattr(store, "ROOT", home)
    monkeypatch.setenv("AEO_NOW", f"{DAY}T08:17")
    calls = _fake_steps(monkeypatch)
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0
    assert {s for _, s, _ in calls} == writes | {"control"}


def test_unreadable_settings_fail_closed_in_the_control_step_and_at_start(home, monkeypatch):
    (home / "control").mkdir()
    (home / "control" / "settings.json").write_text('{"paused": ["a.com"', encoding="utf-8")   # cut off mid-write
    with pytest.raises(control.SettingsUnreadable):
        control.settings()
    calls = _fake_steps(monkeypatch)
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 1
    rec = _record()
    assert "control/settings.json is unreadable, repair it in git" in rec["steps"]["control"]["error"]
    assert not {s for _, s, _ in calls} & (set(cli.LIVE_WRITES) - set(cli.READ_ONLY_WHEN_FAILED))
    assert _writes_skipped(rec) == {s for s in rec["steps"] if s in cli.LIVE_WRITES}
    assert all("repair it in git" in rec["steps"][s]["error"] for s in _writes_skipped(rec))
    # a single write command (no control step in it): skipped from the start-up read of the settings
    calls.clear()
    assert cli.main(["fix", "--no-post"]) == 1
    assert calls == [] and store.read_json(store.data("runs", f"{DAY}-fix.json"))["steps"]["fix"]["error"].startswith(cli.CONTROL_FAILED)
    # a decision cannot write the file over and lose the pauses in it
    with pytest.raises(control.SettingsUnreadable):
        control._switch({"kind": "site", "target": "b.com", "decision": "pause"})
    assert (home / "control" / "settings.json").read_text(encoding="utf-8") == '{"paused": ["a.com"'


def test_impact_measures_but_records_no_switch_off_when_control_failed(home, monkeypatch):
    seen = []
    monkeypatch.setattr(cli.impact, "run", lambda ctx, site, write=True, **k: seen.append(write) or {})
    args = type("A", (), {"no_fix": False, "control_failed": "settings: boom"})()
    ctx = type("C", (), {"cfg": type("G", (), {"ai_off": False})(), "log": lambda *a: None})()
    cli.run_step("impact", ctx, [type("S", (), {"domain": "a.com"})()], args)
    assert seen == [False]


# ---------------- 1. a retried write step never saves a post twice ----------------

def test_a_fix_step_that_failed_after_a_save_cannot_save_the_post_again_on_retry(tmp_path, monkeypatch):
    from test_fixer_v12_speed import AMZ, SITE, Clock, FakeWP, _ctx, _post, _setup_run
    clock = Clock()
    wp = FakeWP([_post(1, "p1", f'<p>Pick <a href="{AMZ}">this</a>.</p>')], features={"keep_modified"}, clock=clock)
    wp.save = lambda kind, pid, content, keep_modified=False: (wp.saved.append(pid), content)[1]   # the page keeps its old copy
    _setup_run(tmp_path, monkeypatch, wp, clock, 1)
    real = fixer.recheck

    def lost(*a, **k):                    # the step raises after its save (the live check's connection dies)
        raise ConnectionError("reset")
    monkeypatch.setattr(fixer, "recheck", lost)
    with pytest.raises(ConnectionError):
        fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)
    assert wp.saved == [1]
    history = store.read_json(store.data("fixes", "example.com.json"))
    assert [(h["post_id"], h["result"]) for h in history] == [(1, "saved")]     # the save is on file at once
    monkeypatch.setattr(fixer, "recheck", real)
    out = fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)                 # the retry
    assert wp.saved == [1]
    # the record on file keeps the post out of the plan (and the own-edit hold would defer it if it came back)
    assert not any(r["result"] in fixer.COUNTED for r in out["log"])
    assert fixer._own_hold(fixer.own_edits(SITE, _ctx().day), "https://example.com/p1/", 1).startswith("held")
    # a run that completes keeps one record per save: its journal copy is replaced, not doubled
    wp2 = FakeWP([_post(2, "p2", f'<p>Pick <a href="{AMZ}&amp;n=2">this</a>.</p>')], features={"keep_modified"}, clock=clock)
    tmp2 = tmp_path / "second"
    _setup_run(tmp2, monkeypatch, wp2, clock, 0)
    row = {"url": "https://example.com/p2/", "demand": 1, "issues": [], "affiliate_unsponsored": 1, "checked": "2026-12-09"}
    store.write_json(store.data("audit", "example.com.json"), {norm_url(row["url"]): row})
    fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)
    history = store.read_json(store.data("fixes", "example.com.json"))
    assert len(history) == 1 and history[0]["result"] == "live" and "journal" not in history[0]
