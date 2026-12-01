"""Review 7, group B: run summaries, the hourly schedule view and the dashboard's approval, chart and page panels.

The JavaScript tests run the dashboard's own functions, cut out of aeo/dashboard/app.js, in node with a minimal
DOM; they are skipped where node is missing. The PowerShell test runs the dashboard's local approve command in
Windows PowerShell 5.1 and PowerShell 7 where present, against a stand-in `aeo.cli` that only records its argv."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from aeo import cli, control, score, site, store

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "aeo" / "dashboard" / "app.js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="node is not installed")

SITES_YAML = "repository: example/aeo\ntimezone: Europe/Athens\nowner: sam\nsites:\n  - domain: example.com\n  - domain: other.org\n"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


def _write(p: Path, doc) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")


def _summary(home: Path, day: str, slot: str, steps: dict, errors: list, finished: str) -> None:
    _write(home / f"data/runs/{day}-{slot}.json", {"day": day, "slot": slot, "steps": steps, "errors": errors, "finished": finished})


# ---------------- finding 29: attempt records are not run summaries ----------------

def test_attempt_records_are_not_runs_and_a_crashed_slot_shows(home):
    _write(home / "sites.yaml", SITES_YAML)
    _summary(home, "2026-11-30", "morning", {"gsc": {"example.com": {"failed": True}}},
             [{"step": "gsc", "site": "example.com", "error": "HTTPError 500"}], "2026-11-30T04:00:00+00:00")
    _write(home / "data/runs/2026-11-30-morning.attempts.json", {"n": 1, "at": "2026-11-30T03:17:00+00:00"})
    # the next morning crashed twice: attempt records (both layouts), no summary
    _write(home / "data/runs/2026-12-01-morning.attempts.json", {"n": 1, "at": "2026-12-01T03:17:00+00:00"})
    _write(home / "data/runs/attempts/2026-12-01-morning.json", {"n": 2, "at": "2026-12-01T04:17:00+00:00"})
    _write(home / "data/runs/notes.json", {"day": "2026-12-02", "text": "not a run"})     # no steps dict: not a run

    data = site.collect(date(2026, 12, 1))
    assert [r["name"] for r in data["run_history"]] == ["2026-11-30-morning"]
    ls = data["last_summary"]
    assert ls["name"] == "2026-11-30-morning" and ls["error_count"] == 1 and ls["errors"][0]["step"] == "gsc"
    assert ls["unfinished"] == [{"name": "2026-12-01-morning", "day": "2026-12-01", "slot": "morning", "attempts": 2,
                                 "at": "2026-12-01T04:17:00+00:00"}]


def test_attempts_alone_still_build_a_banner(home):
    _write(home / "data/runs/2026-12-01-morning.attempts.json", {"n": 2, "at": "2026-12-01T04:17:00+00:00"})
    ls = site.collect(date(2026, 12, 1))["last_summary"]
    assert ls["name"] is None and ls["errors"] == [] and [u["slot"] for u in ls["unfinished"]] == ["morning"]
    assert site.collect(date(2026, 12, 1))["run_history"] == []


def test_unfinished_only_while_no_summary_covers_the_attempt(home):
    # attempt 1 crashed, attempt 2 wrote the summary: finished after the last attempt started
    _summary(home, "2026-11-30", "morning", {"crawl": {}}, [], "2026-11-30T05:40:00+00:00")
    _write(home / "data/runs/2026-11-30-morning.attempts.json", {"n": 2, "at": "2026-11-30T04:17:00+00:00"})
    assert site.collect(date(2026, 11, 30))["last_summary"]["unfinished"] == []
    # a later manual run of the slot crashed after that summary
    _write(home / "data/runs/2026-11-30-morning.attempts.json", {"n": 3, "at": "2026-11-30T09:00:00+00:00"})
    assert [u["name"] for u in site.collect(date(2026, 11, 30))["last_summary"]["unfinished"]] == ["2026-11-30-morning"]
    # an afternoon that never finished, then a later day's afternoon that did: superseded
    _write(home / "data/runs/2026-11-29-afternoon.attempts.json", {"n": 2, "at": "2026-11-29T14:17:00+00:00"})
    _summary(home, "2026-11-30", "afternoon", {"publish-index": {}}, [], "2026-11-30T13:30:00+00:00")
    assert [u["name"] for u in site.collect(date(2026, 11, 30))["last_summary"]["unfinished"]] == ["2026-11-30-morning"]


# ---------------- finding 48: a later clean run never hides earlier errors ----------------

def test_open_errors_stay_until_that_step_runs_cleanly(home):
    _write(home / "sites.yaml", SITES_YAML)
    _summary(home, "2026-11-30", "morning",
             {"gsc": {"example.com": {"failed": True}, "other.org": {}}, "control": {"error": "x", "failed": True}},
             [{"step": "gsc", "site": "example.com", "error": "HTTPError 500"}, {"step": "control", "site": "", "error": "x"}],
             "2026-11-30T04:00:00+00:00")
    _summary(home, "2026-11-30", "afternoon", {"publish-index": {"example.com": {}}}, [], "2026-11-30T13:30:00+00:00")
    ls = site.collect(date(2026, 11, 30))["last_summary"]
    assert ls["name"] == "2026-11-30-afternoon"                                    # still the newest summary
    assert {(e["step"], e["site"], e["run"]) for e in ls["errors"]} == {("gsc", "example.com", "2026-11-30-morning"),
                                                                        ("control", "", "2026-11-30-morning")}
    assert ls["error_count"] == 2 and ls["runs"] == 1

    # a control run applied decisions cleanly; gsc ran again for other.org only
    _summary(home, "2026-11-30", "control", {"control": {"applied": []}, "refresh": {"example.com": {}}}, [], "2026-11-30T15:00:00+00:00")
    _summary(home, "2026-12-01", "gsc", {"gsc": {"other.org": {}}}, [], "2026-12-01T08:00:00+00:00")
    ls = site.collect(date(2026, 12, 1))["last_summary"]
    assert [(e["step"], e["site"]) for e in ls["errors"]] == [("gsc", "example.com")]

    # gsc failed again on example.com: one open error, from its newest run
    _summary(home, "2026-12-02", "gsc", {"gsc": {"example.com": {"failed": True}}},
             [{"step": "gsc", "site": "example.com", "error": "HTTPError 503"}], "2026-12-02T08:00:00+00:00")
    ls = site.collect(date(2026, 12, 2))["last_summary"]
    assert [(e["error"], e["run"]) for e in ls["errors"]] == [("HTTPError 503", "2026-12-02-gsc")]

    # and ran cleanly on example.com: nothing open
    _summary(home, "2026-12-03", "gsc", {"gsc": {"example.com": {}}}, [], "2026-12-03T08:00:00+00:00")
    ls = site.collect(date(2026, 12, 3))["last_summary"]
    assert ls["errors"] == [] and ls["error_count"] == 0 and ls["runs"] == 0


def test_open_errors_look_back_one_monthly_cycle(home):
    _summary(home, "2026-10-01", "morning", {"answerability": {"example.com": {"failed": True}}},
             [{"step": "answerability", "site": "example.com", "error": "old"}], "2026-10-01T04:00:00+00:00")
    _summary(home, "2026-10-20", "morning", {"answerability": {"example.com": {"failed": True}}},
             [{"step": "hunt", "site": "example.com", "error": "kept"}], "2026-10-20T04:00:00+00:00")
    _summary(home, "2026-11-20", "morning", {"crawl": {}}, [], "2026-11-20T04:00:00+00:00")
    ls = site.collect(date(2026, 11, 20))["last_summary"]
    assert [e["error"] for e in ls["errors"]] == ["kept"]                       # 31 days back: kept; 50 days: dropped


# ---------------- finding 30: the hourly self-deciding scheduler ----------------

def _real_workflow(home: Path) -> None:
    _write(home / "sites.yaml", SITES_YAML)
    _write(home / ".github/workflows/aeo-autopilot.yml", (ROOT / ".github/workflows/aeo-autopilot.yml").read_text(encoding="utf-8"))


def test_schedule_models_the_hourly_scheduler(home):
    _real_workflow(home)
    sched = site.collect(date(2026, 12, 1))["schedule"]          # Athens is UTC+2 in December
    assert sched["mode"] == "auto" and sched["wake"] == "17 * * * *"
    assert [(s["slot"], s["local"], s["utc"]) for s in sched["slots"]] == [("morning", "05:17", "03:17"), ("afternoon", "15:17", "13:17")]
    nxt = sched["next"]
    assert len(nxt) == 28 and [r["slot"] for r in nxt[:4]] == ["morning", "afternoon", "morning", "afternoon"]
    assert {r["local"][11:] for r in nxt} == {"05:17", "15:17"}                   # never every hour
    assert all(r["steps"] == ["control", "publish-index"] for r in nxt if r["slot"] == "afternoon")
    assert nxt[0]["at"] == "2026-12-01T03:17:00+00:00" and "standup" in nxt[0]["steps"]
    monday = next(w for w in sched["week"] if w["day"] == "Monday")
    assert "gsc" in monday["morning"] and monday["afternoon"] == ["control", "publish-index"]
    assert 'const auto = sc.mode === "auto";' in APP.read_text(encoding="utf-8")   # the view says it wakes hourly


def test_legacy_named_crons_keep_their_slots(home):
    _write(home / ".github/workflows/aeo-autopilot.yml",
           "on:\n  schedule:\n    - cron: \"10 4 * * *\"\n    - cron: \"30 15 * * *\"\n"
           "env:\n  SLOT: ${{ github.event.schedule == '30 15 * * *' && 'afternoon' || 'morning' }}\n")
    sched = site.collect(date(2026, 12, 1))["schedule"]
    assert sched["mode"] == "cron" and [s["slot"] for s in sched["slots"]] == ["morning", "afternoon"]


def test_schedule_follows_summer_time(home):
    _real_workflow(home)
    sched = site.collect(date(2026, 7, 1))["schedule"]           # UTC+3
    assert [(s["slot"], s["local"], s["utc"]) for s in sched["slots"]] == [("morning", "05:17", "02:17"), ("afternoon", "15:17", "12:17")]


def test_auto_slots_match_resolve_slot(home):
    """site.AUTO_SLOTS mirrors cli.resolve_slot: the hour each slot first becomes due."""
    day = date(2026, 12, 1)
    first = {}
    for hour in range(24):
        slot = cli.resolve_slot(day, hour)
        if slot and slot not in first:
            first[slot] = hour
            _write(home / f"data/runs/{day}-{slot}.json", {"day": str(day), "slot": slot, "steps": {}})
    assert first == dict(site.AUTO_SLOTS)


# ---------------- the dashboard's own functions, in node ----------------

FAKE_DOM = r"""
class Node {}
class Text extends Node { constructor(t) { super(); this.textContent = String(t); } }
class El extends Node {
  constructor(tag) { super(); this.tag = tag; this.children = []; this.attrs = {}; this.style = {}; this.className = ""; }
  setAttribute(k, v) { this.attrs[k] = v; }
  appendChild(c) { this.children.push(c); return c; }
  append(...c) { for (const x of c) this.children.push(x instanceof Node ? x : new Text(x)); }
  replaceChildren(...c) { this.children = []; this.append(...c); }
  addEventListener() {}
  getBoundingClientRect() { return { width: 600, left: 0 }; }
  get textContent() { return this.children.map((c) => c.textContent).join(""); }
  set textContent(v) { this.children = [new Text(v)]; }
}
const document = { createElement: (t) => new El(t), createElementNS: (ns, t) => new El(t), createTextNode: (t) => new Text(t) };
const SVGNS = "http://www.w3.org/2000/svg";
"""


def _grab(src: str, name: str) -> str:
    """One top-level declaration of app.js: a function up to its closing "  }", or a const up to its ";"."""
    lines = src.split("\n")
    for i, line in enumerate(lines):
        if line.startswith(f"  function {name}("):
            end = next(j for j in range(i + 1, len(lines)) if lines[j] == "  }")
            return "\n".join(lines[i:end + 1])
        if line.startswith(f"  const {name} = "):
            depth, out = 0, []
            for j in range(i, len(lines)):
                out.append(lines[j])
                depth += sum(lines[j].count(c) for c in "([{") - sum(lines[j].count(c) for c in ")]}")
                if depth == 0 and lines[j].rstrip().endswith(";"):
                    return "\n".join(out)
    raise AssertionError(f"{name} not found in app.js")


def _node(tmp_path: Path, names: list[str], body: str, prelude: str = "") -> dict:
    src = APP.read_text(encoding="utf-8")
    script = "\n".join([FAKE_DOM, prelude, *(_grab(src, n) for n in names), body])
    f = tmp_path / "harness.js"
    f.write_text(script, encoding="utf-8")
    r = subprocess.run([NODE, str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_approval_note_is_measured_as_sent(tmp_path):
    """Finding 28: "Ready to approve" must mean the note fits as every route sends it."""
    words = " ".join(f"word{i % 10}" for i in range(450))                 # ~2,700 characters, 449 spaces
    tricky = "it's “quoted” ‘single’ ‚low‛ \\ path\\ 50% | & $HOME `tick` \"dq\"\nnew line ΕΛ"
    out = _node(tmp_path, ["noteText", "psQuote", "decideCommand"], f"""
      const notes = [{{ fact_checked: true, evidence: {{ e1: {json.dumps(words)} }} }},
                     {{ fact_checked: true, evidence: {{ e1: {json.dumps(tricky)} }}, waived: "n/a" }}];
      console.log(JSON.stringify(notes.map((n) => ({{ text: noteText(n), plain: JSON.stringify(n).length,
                                                      cmd: decideCommand("r-3426-20261130", noteText(n)) }}))));""")
    long, odd = out
    assert len(long["text"]) == long["plain"] < 4000                       # nothing escaped that did not need it
    assert control.check_note(long["text"]) is None and json.loads(long["text"])["evidence"]["e1"] == words
    assert json.loads(odd["text"])["evidence"]["e1"] == tricky
    assert not re.search(r"['\u2018-\u201b]", odd["text"])                    # nothing that ends a PowerShell '…' string
    assert odd["cmd"].startswith("$env:AEO_NOTE = '" + odd["text"] + "'; python -c ")
    js = APP.read_text(encoding="utf-8")
    assert "noteWord" not in js and "const text = noteText(note);" in js
    assert "const args = `refresh ${r.id} approve`;" in js                  # the note goes in the workflow's note field
    wf = (ROOT / ".github/workflows/aeo-autopilot.yml").read_text(encoding="utf-8")
    assert 'args+=(--note "$NOTE")' in wf                                    # ... which reaches python as one argument


def _shells() -> list[str]:
    return [s for s in ("powershell.exe", "pwsh") if shutil.which(s)]


@needs_node
@pytest.mark.skipif(not _shells() or not shutil.which("python"), reason="no PowerShell or python on PATH")
@pytest.mark.parametrize("shell", _shells())
def test_local_approve_command_runs_in_powershell(tmp_path, shell):
    """Finding 49: Windows PowerShell 5.1 stripped the JSON's double quotes; the env-var route survives 5.1 and 7."""
    note = {"fact_checked": True, "evidence": {"e1": "I grew it 3 years; it's “fine” ‘ok’ at 50% | & $HOME `x` \"q\" C:\\dir\\"},
            "waived": "Ελληνικά — ok"}
    [cmd] = _node(tmp_path, ["noteText", "psQuote", "decideCommand"],
                  f"console.log(JSON.stringify([decideCommand('r-3426-20261130', noteText({json.dumps(note)}))]));")
    work = tmp_path / "work"
    _write(work / "aeo/__init__.py", "")
    _write(work / "aeo/cli.py", "import json\nfrom pathlib import Path\n\ndef main(argv):\n"
                                "    Path('argv.json').write_text(json.dumps(argv), encoding='utf-8')\n    return 0\n")
    (work / "run.ps1").write_text(cmd + "\n", encoding="utf-8-sig")          # pasted text: Unicode, like the console
    r = subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(work / "run.ps1")],
                       cwd=work, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    argv = json.loads((work / "argv.json").read_text(encoding="utf-8"))
    assert argv[:5] == ["decide", "refresh", "r-3426-20261130", "approve", "--note"]
    assert json.loads(argv[5]) == note and control.check_note(argv[5]) is None


@needs_node
def test_band_note_names_only_the_windows_drawn(tmp_path):
    """Finding 50: an update starting after the last day of search data is not shaded, so it is not named."""
    out = _node(tmp_path, ["h", "fill", "sv", "isNum", "num", "MON", "fmtDay", "chart", "bandNote"], """
      const pts = []; for (let i = 0; i < 30; i++) pts.push([new Date(Date.UTC(2026, 10, 1 + i)).toISOString().slice(0, 10), i < 5 ? null : i]);
      const bands = [{ start: "2026-11-01", end: "2026-11-03", label: "before the data" },
                     { start: "2026-11-10", end: "2026-11-24", label: "November core" },
                     { start: "2026-12-01", end: "2026-12-03", label: "December core (still rolling out)" }];
      const first = pts.find((p) => p[1] !== null)[0];
      const c = chart([{ name: "Google", cls: "s1", points: pts }], { interactive: true, bands });
      const note = bandNote(c.bands, first);
      const quiet = chart([{ name: "Google", cls: "s1", points: pts }], { bands: [bands[2]] });
      console.log(JSON.stringify({ drawn: c.bands.map((b) => b.label), note: note ? note.textContent : null,
                                   quiet: bandNote(quiet.bands, first) }));""",
                prelude="let DATA = { today: '2026-12-03' };")
    assert out["drawn"] == ["before the data", "November core"]                # December starts after the last day
    assert "November core" in out["note"] and "December core" not in out["note"] and "before the data" not in out["note"]
    assert out["quiet"] is None


@needs_node
def test_page_panel_shows_the_parts_a_row_has(tmp_path):
    """Finding 51: rows audited by the older scorer keep their parts; new rows follow score.CATEGORIES."""
    old = {"answer": 80, "authority": 60, "crawl": 100, "discover": 70, "structure": 90}
    new = {c: 50 for c in score.CATEGORIES}
    out = _node(tmp_path, ["isNum", "PART_ORDER", "partKeys"],
                f"console.log(JSON.stringify([partKeys({json.dumps(old)}), partKeys({json.dumps(new)}), partKeys({{crawl: 1, x: 2, y: 'n'}}), PART_ORDER]));")
    old_keys, new_keys, odd, order = out
    assert old_keys == ["crawl", "answer", "structure", "discover", "authority"]
    assert new_keys == list(score.CATEGORIES) and order[:len(score.CATEGORIES)] == list(score.CATEGORIES)
    assert odd == ["crawl", "x"]                                              # only values that exist; never a dash
    assert '["crawl", "experience", "trust", "accuracy"].map' not in APP.read_text(encoding="utf-8")


@needs_node
def test_failure_banner_reads_open_errors_and_unfinished_runs(tmp_path):
    stubs = """
      let DATA = {};
      const STEP = { gsc: "Search Console analysis", refresh: "Content refreshes" };
      const icon = () => null, link = () => null, actionsUrl = () => "", runNowButton = () => null, siteName = (d) => d;"""
    body = """
      const run = (ls) => { DATA = { last_summary: ls }; const b = failureBanner(); return b ? b.textContent : null; };
      console.log(JSON.stringify([
        run({ name: "2026-11-30-afternoon", day: "2026-11-30", slot: "afternoon", error_count: 2, unfinished: [], errors: [
          { step: "gsc", site: "a.com", error: "HTTP 500", run: "2026-11-30-morning", day: "2026-11-30", slot: "morning" },
          { step: "refresh", site: "b.com", error: "TypeError", run: "2026-11-29-morning", day: "2026-11-29", slot: "morning" }] }),
        run({ name: "2026-11-30-morning", day: "2026-11-30", slot: "morning", error_count: 0, errors: [],
              unfinished: [{ name: "2026-12-01-morning", day: "2026-12-01", slot: "morning", attempts: 2 }] }),
        run({ name: "x", day: "2026-11-30", slot: "morning", error_count: 0, errors: [], unfinished: [] }),
        run(null)]));"""
    many, stuck, clean, none = _node(tmp_path, ["h", "MON", "fmtDay", "runTrouble", "failureBanner"], body, prelude=stubs)
    assert many.startswith("2 open errors from 2 runs") and "(morning run of Nov 29)" in many
    assert stuck.startswith("1 run with no summary") and "morning run of Dec 1 (started 2 times): it started but" in stuck
    assert clean is None and none is None
