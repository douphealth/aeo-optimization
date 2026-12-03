"""The hourly Cloudflare wake-up reaches the workflow as a dispatch that the gate treats like a scheduled run."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WF = (ROOT / ".github/workflows/aeo-autopilot.yml").read_text(encoding="utf-8")


def test_wake_input_and_title():
    wf = yaml.safe_load(WF)
    inputs = wf[True]["workflow_dispatch"]["inputs"]
    assert inputs["wake"] == {"description": inputs["wake"]["description"], "type": "boolean", "default": False}
    assert "'AEO autopilot wake-up'" in wf["run-name"]


def test_gate_yields_for_wake_ups_like_scheduled_runs():
    gate = yaml.safe_load(WF)["jobs"]["gate"]["steps"][0]
    assert "inputs.wake" in gate["env"]["WAKE"]
    script = gate["run"]
    assert '[ "$EVENT" = "schedule" ] || [ "$WAKE" = "true" ]' in script
    assert "displayTitle" in script and '.displayTitle != "AEO autopilot wake-up"' in script


def test_worker_sends_the_inputs_the_workflow_declares():
    js = (ROOT / "infra/wake-worker.js").read_text(encoding="utf-8")
    inputs = yaml.safe_load(WF)[True]["workflow_dispatch"]["inputs"]
    for name in ("command", "slot", "wake"):
        assert f"{name}:" in js and name in inputs
    assert "auto" in inputs["slot"]["options"]


def test_wake_ups_commit_only_when_something_was_due_and_are_labelled():
    commit = next(s for s in yaml.safe_load(WF)["jobs"]["run"]["steps"] if s.get("name") == "Commit results")
    assert "(github.event_name == 'workflow_dispatch' && !inputs.wake)" in commit["if"]
    assert "inputs.wake && 'wake'" in commit["run"]
