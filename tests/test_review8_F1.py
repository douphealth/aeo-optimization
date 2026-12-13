"""Review 8, group F1: the autopilot's gate job (a wake-up never replaces a waiting dispatch), control first in every
slot and before other writing commands, applied decision ids kept for good, and '/' lines inside a comment approval.
No network: the gate script runs against a stand-in `gh`."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from aeo import cli, comment_control, control, notify, store

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/aeo-autopilot.yml"
YAML = """timezone: Europe/Athens
owner: owner
auto_fix: []
submit_to_index: false
sites:
  - {domain: a.com, name: A}
  - {domain: b.com, name: B}
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setitem(notify.DISABLED, "value", notify.DISABLED.get("value", False))   # --no-post sets it globally
    (tmp_path / "sites.yaml").write_text(YAML, encoding="utf-8")
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "GITHUB_OUTPUT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AEO_NOW", "2026-12-01T15:30")       # a Tuesday afternoon, Athens
    return tmp_path


def _decision(home: Path, did: str, kind: str, target: str, decision: str, note: str = "") -> None:
    store.write_json(home / "control" / "decisions" / f"{did}.json",
                     {"id": did, "at": f"2026-12-01T12:{len(did):02d}:00Z", "by": "owner", "kind": kind, "target": target,
                      "decision": decision, "note": note})


def _morning_done() -> None:
    store.write_json(store.data("runs", "2026-12-01-morning.json"), {"day": "2026-12-01", "slot": "morning"})


# ---------------- item 1: the gate job ----------------

def _wf() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_the_concurrency_group_is_the_run_jobs_and_a_gate_without_one_decides_first():
    wf = _wf()
    assert "concurrency" not in wf                                       # the gate must not join (or wait in) the group
    gate, run = wf["jobs"]["gate"], wf["jobs"]["run"]
    assert "concurrency" not in gate and gate["permissions"] == {"actions": "read"}
    assert gate["outputs"]["go"] == "${{ steps.check.outputs.go }}"
    assert run["needs"] == "gate" and run["concurrency"] == {"group": "aeo-engine", "cancel-in-progress": False, "queue": "max"}
    assert "needs.gate.outputs.go == 'true'" in run["if"] and "!cancelled()" in run["if"]
    assert "github.ref == 'refs/heads/main'" in run["if"]
    assert "inputs.wake" in run["if"]
    env = gate["steps"][0]["env"]
    assert env["GH_TOKEN"] == "${{ github.token }}" and env["EVENT"] == "${{ github.event_name }}"
    assert env["RUN_ID"] == "${{ github.run_id }}" and env["GH_REPO"] == "${{ github.repository }}"


def _gate_script() -> str:
    return next(s for s in _wf()["jobs"]["gate"]["steps"] if s.get("id") == "check")["run"]


@pytest.mark.skipif(not shutil.which("bash") or not shutil.which("jq"), reason="needs bash and jq (as on the runner)")
@pytest.mark.parametrize("event, runs, fail, go", [
    ("workflow_dispatch", [{"databaseId": 5, "status": "in_progress", "event": "schedule"}], False, "true"),  # dispatches always go
    ("schedule", [{"databaseId": 10, "status": "in_progress", "event": "schedule"}], False, "true"),          # only itself
    ("schedule", [{"databaseId": 10, "status": "in_progress", "event": "schedule"},
                  {"databaseId": 7, "status": "in_progress", "event": "schedule"}], False, "false"),       # a run in progress
    ("schedule", [{"databaseId": 12, "status": "in_progress", "event": "workflow_dispatch"},
                  {"databaseId": 10, "status": "in_progress", "event": "schedule"}], False, "false"),      # a newer dispatch waits
    ("schedule", [{"databaseId": 11, "status": "queued", "event": "workflow_dispatch"},
                  {"databaseId": 10, "status": "in_progress", "event": "schedule"}], False, "false"),
    ("schedule", [{"databaseId": 13, "status": "in_progress", "event": "schedule"},
                  {"databaseId": 10, "status": "in_progress", "event": "schedule"}], False, "true"),       # of two wake-ups, the older goes
    ("schedule", [{"databaseId": 10, "status": "in_progress", "event": "schedule"},
                  {"databaseId": 8, "status": "completed", "event": "workflow_dispatch"}], False, "true"),  # finished runs do not count
    ("schedule", [], True, "false"),                                                                        # fail closed: defer to next wake-up
])
def test_the_gate_lets_a_wake_up_go_only_when_no_other_run_is_active(tmp_path, event, runs, fail, go):
    out, listing, calls = tmp_path / "out", tmp_path / "runs.json", tmp_path / "calls"
    listing.write_text(json.dumps(runs), encoding="utf-8")
    stub = (f'gh() {{ echo "$*" >> "{calls.as_posix()}"; '
            + ('echo "HTTP 403" >&2; return 1; }\n' if fail else f'cat "{listing.as_posix()}"; }}\n')
            # jq on Windows may end its line with CR; the runner's does not
            + 'jq() { command jq "$@" | tr -d "\\r"; }\n')
    script = tmp_path / "gate.sh"
    script.write_text(stub + _gate_script(), encoding="utf-8", newline="\n")
    env = {**os.environ, "EVENT": event, "RUN_ID": "10", "GITHUB_OUTPUT": out.as_posix()}
    res = subprocess.run([shutil.which("bash"), "-e", script.as_posix()], env=env, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    assert out.read_text(encoding="utf-8").strip() == f"go={go}"
    asked = calls.read_text(encoding="utf-8") if calls.exists() else ""
    assert ("run list --workflow aeo-autopilot.yml" in asked) == (event == "schedule")


# ---------------- items 6, 17: control first in every slot and before other writing commands ----------------

def _publish_index_sites(monkeypatch) -> list[str]:
    seen: list[str] = []
    monkeypatch.setitem(cli.PER_SITE, "publish-index", lambda ctx, site: seen.append(site.domain) or {})
    return seen


def test_a_pause_saved_as_a_decision_holds_in_the_afternoon_slot(home, monkeypatch):
    _morning_done()
    _decision(home, "d-pause", "site", "b.com", "pause")       # the comment workflow commits the decision file only
    assert not (home / "control" / "settings.json").exists()
    seen = _publish_index_sites(monkeypatch)
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0
    assert seen == ["a.com"]                                     # before: publish-index ran for the paused b.com
    assert control.pending() == [] and control.settings()["paused"] == ["b.com"]
    summary = store.read_json(store.data("runs", "2026-12-01-afternoon.json"), {})
    assert list(summary["steps"]) == ["control", "publish-index"]


def test_every_slot_starts_with_control_even_with_nothing_pending(home, monkeypatch):
    _morning_done()
    _publish_index_sites(monkeypatch)
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0
    assert list(store.read_json(store.data("runs", "2026-12-01-afternoon.json"), {})["steps"]) == ["control", "publish-index"]


@pytest.mark.parametrize("cmd", ["publish-index", "publish"])
def test_another_writing_command_applies_pending_decisions_first(home, monkeypatch, cmd):
    _decision(home, "d-pause", "site", "b.com", "pause")
    seen = _publish_index_sites(monkeypatch)
    assert cli.main([cmd, "--no-post"]) == 0
    assert seen == ["a.com"] and control.pending() == []
    assert list(store.read_json(store.data("runs", f"2026-12-01-{cmd}.json"), {})["steps"]) == ["control", "publish-index"]


def test_a_read_only_command_leaves_decisions_for_a_control_run(home, monkeypatch):
    _decision(home, "d-pause", "site", "b.com", "pause")
    seen = []
    monkeypatch.setitem(cli.PER_SITE, "crawl", lambda ctx, site: seen.append(site.domain) or {})
    assert cli.main(["crawl", "--no-post"]) == 0
    assert seen == ["a.com", "b.com"] and [d["id"] for d in control.pending()] == ["d-pause"]


def test_a_refresh_approval_waits_for_a_run_that_publishes_it(home, monkeypatch):
    """The afternoon slot has no refresh step: an approval applied there would wait for tomorrow's refresh step, so
    it stays pending and the next wake-up (control + refresh) applies and publishes it, as before."""
    _morning_done()
    _decision(home, "d-pause", "site", "b.com", "pause")
    _decision(home, "d-approve", "refresh", "r-a-1-20261201", "approve", '{"fact_checked": true}')
    _publish_index_sites(monkeypatch)
    decided = []
    from aeo.modules import refresh
    monkeypatch.setattr(refresh, "decide", lambda rid, decision, day, by, via, note: decided.append(rid) or f"{rid} approved")
    refreshed = []
    monkeypatch.setattr(cli.refresh, "run", lambda ctx, site, apply, draft_new: refreshed.append((site.domain, apply, draft_new)) or {})
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0
    assert decided == [] and [d["id"] for d in control.pending()] == ["d-approve"]     # the pause holds, the approval waits
    assert control.settings()["paused"] == ["b.com"]

    monkeypatch.setenv("AEO_NOW", "2026-12-01T16:30")                                  # the next wake-up: nothing due
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0
    assert decided == ["r-a-1-20261201"] and control.pending() == []
    assert refreshed == [("a.com", True, False)]                                        # published right after, never drafted


# ---------------- item 19: applied ids are never forgotten ----------------

def test_applied_ids_outlive_the_detail_window(home):
    for i in range(1001):
        store.write_json(home / "control" / "decisions" / f"d-{i:04d}.json",
                         {"id": f"d-{i:04d}", "at": f"2026-01-01T00:00:00.{i:04d}Z", "kind": "action", "target": "1",
                          "decision": "done"})
    rows = [{"id": f"d-{i:04d}", "applied": "2026-01-01", "result": "no open action 1"} for i in range(1000)]
    store.write_json(store.data("control", "applied.json"), {"applied": rows})       # written before this fix
    assert [d["id"] for d in control.pending()] == ["d-1000"]

    from datetime import date
    from aeo.modules import Ctx
    ctx = Ctx(cfg=None, day=date(2026, 12, 1), drafter=None, deliver=False)
    assert [r["id"] for r in control.apply(ctx, type("Cfg", (), {"sites": []})(), log=lambda *_: None)] == ["d-1000"]
    assert control.pending() == []                                                      # before: d-0000 came back
    kept = store.read_json(store.data("control", "applied.json"), {})["applied"]
    assert len(kept) == 1001 and kept[0] == {"id": "d-0000"} and kept[-1]["id"] == "d-1000"
    assert all("result" in r for r in kept[1:])                                         # the newest 1000 keep their detail
    from aeo import site
    assert site._decisions()["pending"] == []                                           # the dashboard agrees


# ---------------- items 11, 18: a '/' line inside a comment approval ----------------

def test_a_slash_line_in_evidence_is_text_and_nothing_after_it_is_lost():
    body = ("/approve r-x\nfact-checked\nwaive: no photo\ne1: ZZ plant 1.5 m from the vent since May.\n"
            "/r/houseplants people said the same.\ne2: 38% RH in July")
    cmds, stray = comment_control.read(body)
    assert stray == [] and cmds[0]["unread"] == []
    assert cmds[0]["evidence"] == {"e1": "ZZ plant 1.5 m from the vent since May. /r/houseplants people said the same.",
                                   "e2": "38% RH in July"}
    body = ("/approve r-x\nfact-checked\ne1: I grew this plant for three years.\n"
            "/repot/ every spring was what worked: I moved it to a 6 inch pot\nand it doubled in size by June.")
    cmds, stray = comment_control.read(body)
    assert stray == [] and cmds[0]["evidence"]["e1"] == ("I grew this plant for three years. /repot/ every spring was what "
                                                         "worked: I moved it to a 6 inch pot and it doubled in size by June.")


@pytest.mark.parametrize("line", ["/aprove r-y", "/Approve r-y", "/approve", "/pasue b.com"])
def test_an_unknown_command_inside_an_approval_refuses_it(monkeypatch, line):
    recorded = []
    monkeypatch.setattr(comment_control.control, "record", lambda *a, **k: recorded.append(a) or {"id": "d-1"})
    body = f"/approve r-x\nfact-checked\ne1: my words\n{line}\ne2: more words"
    cmds, stray = comment_control.read(body)
    assert cmds[0]["unread"] == [line] and stray == [] and cmds[0]["evidence"] == {"e1": "my words", "e2": "more words"}
    reply = comment_control.run(body, by="owner", cfg=None)
    assert recorded == [] and "not recorded" in reply and line in reply                # never published as evidence


def test_a_slash_line_with_no_text_open_is_not_understood_and_known_commands_still_end_the_approval():
    cmds, stray = comment_control.read("/approve r-x\nfact-checked\n/r/houseplants\ne1: words\n/done 4\n/r/x")
    assert cmds[0]["unread"] == ["/r/houseplants"] and cmds[0]["evidence"] == {"e1": "words"}
    assert cmds[1] == {"kind": "action", "target": "4", "decision": "done"} and stray == ["/r/x"]


def test_a_recorded_approval_carries_the_whole_evidence(monkeypatch):
    notes = []
    monkeypatch.setattr(comment_control.refresh, "approve_check", lambda rid, note: (
        {"status": "drafted", "evidence_needed": [{"id": "e1", "anchor": "A"}, {"id": "e2", "anchor": "B"}]}, ""))
    monkeypatch.setattr(comment_control.control, "record",
                        lambda kind, target, decision, by, note, cfg: notes.append(json.loads(note)) or {"id": "d-1"})
    body = ("/approve r-x\nfact-checked\ne1: ZZ plant 1.5 m from the vent since May.\n"
            "/r/houseplants people said the same.\ne2: 38% RH in July")
    reply = comment_control.run(body, by="owner", cfg=None)
    assert "recorded `d-1`" in reply and "Not understood" not in reply
    assert notes[0]["evidence"]["e2"] == "38% RH in July" and "/r/houseplants" in notes[0]["evidence"]["e1"]
