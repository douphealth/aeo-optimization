"""The engine's own clock (aeo-tick.yml + aeo.wake) and the morning's cross-day catch-up (cli.catch_up)."""
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import yaml

from aeo import cli, store, wake
from aeo.config import load

ROOT = Path(__file__).resolve().parents[1]
CFG = load(ROOT / "sites.yaml")
FRI = date(2026, 12, 4)


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path, raising=False)
    monkeypatch.setattr(store, "data", lambda *p: tmp_path.joinpath("data", *p))
    return tmp_path


def _run(home, name, steps=()):
    p = home / "data" / "runs" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"steps": {s: {} for s in steps}}), encoding="utf-8")


def test_fresh_home_catches_nothing_up(home):
    assert cli.catch_up(FRI) == ([], False)
    assert "gsc" not in cli.due(FRI, "morning", CFG)


def test_missed_monday_and_afternoon_are_caught_up_once(home):
    _run(home, "2026-11-27-morning.json", ["pull"])          # the engine was running before
    _run(home, "2026-12-01-morning.json", ["pull", "hunt"])  # Tuesday ran; Monday 11-30 and Wed/Thu never did
    missed, afternoon = cli.catch_up(FRI)
    assert {"gsc", "weekly", "panel", "compare", "entity"} <= set(missed)
    assert "hunt" not in missed and afternoon is True
    steps = cli.due(FRI, "morning", CFG)
    assert steps.index("coord") < steps.index("publish-index") < steps.index("doctor")
    assert steps.index("gsc") < steps.index("refresh") < steps.index("panel") and steps.count("gsc") == 1
    # a step that a later run did list counts as done
    _run(home, "2026-12-02-gsc.json", ["gsc", "opportunities"])
    _run(home, "2026-12-03-afternoon.json", ["publish-index"])
    missed, afternoon = cli.catch_up(FRI)
    assert "gsc" not in missed and "opportunities" not in missed and "weekly" in missed and afternoon is False


def test_nothing_older_than_the_engine_or_a_week(home):
    _run(home, "2026-12-03-morning.json", ["pull"])
    assert cli.catch_up(FRI) == ([], False)          # Mon-Wed predate the first record; Thursday ran
    _run(home, "2026-11-20-morning.json", ["pull"])
    missed, _ = cli.catch_up(FRI)
    assert "gsc" in missed and "generate" not in missed   # last Friday (11-27) is outside the six-day window


def test_wake_matches_resolve_slot(home):
    (home / "sites.yaml").write_text("timezone: Europe/Athens   # comment\n", encoding="utf-8")
    at = lambda h: datetime(2026, 12, 4, h - 2, 30, tzinfo=timezone.utc)   # Athens is UTC+2 in December
    assert wake.due_now(home, at(4)) == (None, "2026-12-04")
    assert wake.due_now(home, at(6)) == ("morning", "2026-12-04") == (cli.resolve_slot(FRI, 6), "2026-12-04")
    _run(home, "2026-12-04-morning.json")
    assert wake.due_now(home, at(9))[0] is None and wake.due_now(home, at(16))[0] == "afternoon"
    (home / "data/runs/attempts").mkdir(parents=True)
    (home / "data/runs/attempts/2026-12-04-afternoon.json").write_text('{"n": 2}', encoding="utf-8")
    assert wake.due_now(home, at(16))[0] is None == cli.resolve_slot(FRI, 16)


def test_wake_runs_without_the_engine_installed():
    src = (ROOT / "aeo/wake.py").read_text(encoding="utf-8")
    imports = {l.split()[1].split(".")[0] for l in src.splitlines() if l.startswith(("import ", "from "))}
    assert imports <= {"__future__", "json", "os", "re", "sys", "datetime", "pathlib", "zoneinfo"}
    assert (ROOT / "aeo/__init__.py").read_text(encoding="utf-8").count("import") == 0


def test_tick_chain_is_single_cheap_and_self_limiting():
    wf = yaml.safe_load((ROOT / ".github/workflows/aeo-tick.yml").read_text(encoding="utf-8"))
    assert wf["concurrency"] == {"group": "aeo-tick", "cancel-in-progress": True}
    job = wf["jobs"]["tick"]
    assert job["environment"] == "aeo-tick" and job["timeout-minutes"] <= 10
    steps = job["steps"]
    assert steps[0]["id"] == "guard"                     # the guard runs first and gates both dispatches
    for st in steps:
        if "gh workflow run" in st.get("run", ""):
            assert "steps.guard.outputs.ok == 'true'" in st["if"]
    assert "|| prev=" in steps[0]["run"]                  # a failed API call never ends the chain
    sparse = next(st for st in steps if "with" in st)["with"]["sparse-checkout"]
    assert "aeo/wake.py" in sparse and "data/runs" in sparse
    run = "\n".join(s.get("run", "") for s in job["steps"])
    assert "python3 -m aeo.wake" in run and "-f wake=true" in run and "-lt 2400" in run
    ap = yaml.safe_load((ROOT / ".github/workflows/aeo-autopilot.yml").read_text(encoding="utf-8"))["jobs"]
    assert ap["rearm"]["needs"] == ["gate", "run"] and "needs.gate.outputs.go != 'false'" in ap["rearm"]["if"]
    assert "aeo-tick.yml" in ap["rearm"]["steps"][0]["run"]


def test_site_limited_runs_never_stand_in_for_the_portfolio(home):
    _run(home, "2026-11-27-morning.json", ["pull"])
    p = home / "data" / "runs" / "2026-12-01-fix.json"          # an owner run with --site
    p.write_text(json.dumps({"steps": {"gsc": {}, "hunt": {}}, "sites": ["a.com"]}), encoding="utf-8")
    _run(home, "2026-12-02-morning-site-a.com.json", ["entity"])
    missed, _ = cli.catch_up(FRI)
    assert "hunt" in missed and "entity" in missed


def test_every_missed_afternoon_is_caught_up_even_on_consecutive_days(home):
    _run(home, "2026-11-27-morning.json", ["pull"])
    for d in ("2026-12-01", "2026-12-02", "2026-12-03"):          # mornings ran (each catching up yesterday), afternoons never
        _run(home, f"{d}-morning.json", ["pull", "publish-index"])
    assert cli.catch_up(FRI)[1] is True
    _run(home, "2026-12-03-afternoon.json", ["publish-index"])
    assert cli.catch_up(FRI)[1] is False
