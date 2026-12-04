"""Engine v4 dashboard: run freshness against the due slots, AI visibility without answer-engine keys (contract B),
action priorities (contract A) and the autopilot freshness row (contract D).

Payload tests build data.json from fixture files in a temporary AEO_HOME. Render tests run aeo/dashboard/app.js in
Node against that data.json with a minimal fake DOM (tests/dashboard_harness.cjs); no network, no browser."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from aeo import site, store

TODAY = date(2026, 12, 4)
HARNESS = Path(__file__).with_name("dashboard_harness.cjs")
NODE = shutil.which("node")
SITES_YAML = """
repository: example/aeo
timezone: Europe/Athens
owner: sam
sites:
  - domain: a.com
  - domain: b.com
"""
FULL_AI = {   # contract B at its richest, plus values the build must cap or drop
    "status": "too_few", "period": {"start": "2026-11-05", "end": "2026-12-02"}, "prior": {"start": "2026-10-08", "end": "2026-11-04"},
    "sessions": 4, "prior_sessions": 3,
    "by_source": [{"source": f"s{i}.ai", "sessions": i, "prior": None} for i in range(14)],
    "pages": [{"url": f"https://a.com/p{i}/", "sessions": 1, "sources": ["chatgpt.com"], "google_index": "indexed" if i else "weird",
               "google_verdict": "Submitted and indexed", "bing_ai_citations": None, "answer_first": True, "crawlers_ok": "yes"} for i in range(25)],
    "eligible": {"checked": 8, "eligible": 3},
    "bing_ai": {"status": "missing", "period": None, "citations": None, "pages": [], "queries": [], "hint": "Drop the CSV in data/bing-ai/a.com.csv"},
    "losses": [{"url": "https://a.com/lost/", "prior": 12, "recent": 2, "note": "fell"}],
    "updated": "2026-12-03",
}
ACTIONS = [
    {"id": 1, "site": "a.com", "action": "OWNER-ROW-B do the second thing", "owner": "owner", "status": "open", "added": "2026-11-30", "impact": 90,
     "key": "owner row b", "link": "", "priority": "P2", "value": 50, "unit": "clicks/28d", "basis": "GSC 28d: 1,676 impr at pos 6.4",
     "confidence": "medium", "executor": "owner"},
    {"id": 2, "site": "a.com", "action": "OWNER-ROW-A do the first thing", "owner": "owner", "status": "open", "added": "2026-11-30", "impact": 1,
     "key": "owner row a", "priority": "P1", "value": None, "unit": None, "basis": "constant (no data)", "confidence": "low", "executor": "owner"},
    {"id": 3, "site": "a.com", "action": "WATCH-ONLY-ROW keep an eye on it", "owner": "owner", "status": "open", "added": "2026-11-30", "impact": 500,
     "key": "watch", "priority": "P1", "value": 9999, "unit": "clicks/28d", "basis": "GSC", "confidence": "high", "executor": "info"},
    {"id": 4, "site": "b.com", "action": "ENGINE-ROW add internal links", "owner": "agent", "status": "open", "added": "2026-11-30", "impact": 5,
     "key": "engine", "priority": "P3", "value": 12, "unit": "pages", "basis": "link plan", "confidence": "high", "executor": "auto"},
]
TICK = 'name: AEO tick\non:\n  schedule:\n    - cron: "41 */6 * * *"\n  workflow_dispatch:\n'


def _write(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "sites.yaml").write_text(SITES_YAML, encoding="utf-8")
    d = tmp_path / "data"
    _write(d / "actions.json", ACTIONS)
    _write(d / "geo" / "a.com.json", {"updated": "2026-12-03", "ai_visibility": FULL_AI})
    _write(d / "last-run.json", {"run_number": 46, "url": "https://github.com/example/aeo/actions/runs/1", "event": "workflow_dispatch",
                                 "finished": "2026-12-03T21:07:41Z", "outcome": "success"})
    _write(d / "connections.json", {"checked": "2026-12-04", "secrets_in_this_run": {"OPENAI_API_KEY": False, "ANTHROPIC_API_KEY": False},
                                    "freshness": {"autopilot": {"status": "ok", "end": "2026-12-03", "age_days": 1, "cadence_days": 1, "stale": False,
                                                                "last_morning": "2026-12-03", "last_afternoon": "2026-12-02"}}})
    _write(tmp_path / ".github" / "workflows" / "aeo-tick.yml", TICK)
    return tmp_path


def _build(home: Path) -> Path:
    out = site.build(home / "dist", today=TODAY)
    return out / "data.json"


def _render(data_json: Path, now: str, *views: str) -> dict:
    if not NODE:
        pytest.skip("node is not installed")
    r = subprocess.run([NODE, str(HARNESS), str(site.ASSETS / "app.js"), str(data_json), now, *views],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    assert "could not be drawn" not in r.stdout, r.stdout[:2000]
    return json.loads(r.stdout)


# ---------------- payload ----------------

def test_ai_visibility_is_checked_and_capped():
    assert site._ai_visibility(None) == {"status": "missing"}
    assert site._ai_visibility({"updated": "2026-12-03"}) == {"status": "missing"}
    assert site._ai_visibility({"ai_visibility": {"status": "great"}})["status"] == "missing"
    v = site._ai_visibility({"ai_visibility": FULL_AI})
    assert v["status"] == "too_few" and v["sessions"] == 4 and v["prior_sessions"] == 3
    assert len(v["by_source"]) == 10 and v["by_source"][0]["prior"] is None           # null prior stays null, never 0
    assert len(v["pages"]) == 20
    assert v["pages"][0]["google_index"] == "unknown" and v["pages"][1]["google_index"] == "indexed"
    assert v["pages"][0]["crawlers_ok"] is None and v["pages"][0]["answer_first"] is True and v["pages"][0]["bing_ai_citations"] is None
    assert v["eligible"] == {"checked": 8, "eligible": 3}
    assert v["bing_ai"]["status"] == "missing" and v["bing_ai"]["citations"] is None and v["bing_ai"]["hint"].startswith("Drop the CSV")
    assert v["losses"] == [{"url": "https://a.com/lost/", "prior": 12, "recent": 2, "note": "fell"}]
    assert site._ai_visibility({"ai_visibility": {"status": "measured"}})["eligible"] is None


def test_payload_carries_ai_visibility_priorities_and_the_clock(home):
    data = json.loads(_build(home).read_text(encoding="utf-8"))
    assert data["ai_visibility"]["a.com"]["status"] == "too_few"
    assert data["ai_visibility"]["b.com"] == {"status": "missing"}                    # no geo file: missing, not 0
    acts = {a["id"]: a for a in data["actions"]}
    assert all("key" not in a for a in acts.values()) and "link" not in acts[1]        # the tracker's dedupe key stays out
    assert acts[2]["value"] is None and acts[2]["priority"] == "P1" and acts[3]["executor"] == "info"
    assert {k: acts[1][k] for k in ("priority", "value", "unit", "basis", "confidence", "executor")} == {
        "priority": "P2", "value": 50, "unit": "clicks/28d", "basis": "GSC 28d: 1,676 impr at pos 6.4", "confidence": "medium", "executor": "owner"}
    sc = data["schedule"]
    assert sc["due"] == [{"slot": "morning", "hour": 5}, {"slot": "afternoon", "hour": 15}]
    assert sc["tick"] == {"workflow": ".github/workflows/aeo-tick.yml", "url": "https://github.com/example/aeo/actions/workflows/aeo-tick.yml",
                          "rearm": "41 */6 * * *"}
    assert data["connections"]["freshness"]["autopilot"]["last_morning"] == "2026-12-03"
    # the Claude key stays in "Unlock next" (the owner asked for it there)
    assert data["unlock"][0]["key"] == "anthropic" and "ANTHROPIC_API_KEY" in data["unlock"][0]["title"]


def _walk_keys(v, out: set[str]) -> set[str]:
    if isinstance(v, dict):
        for k, x in v.items():
            out.add(k)
            _walk_keys(x, out)
    elif isinstance(v, list):
        for x in v:
            _walk_keys(x, out)
    return out


def test_app_references_every_new_payload_key():
    js = (site.ASSETS / "app.js").read_text(encoding="utf-8")
    keys = _walk_keys(site._ai_visibility({"ai_visibility": FULL_AI}), set())
    keys |= {"priority", "value", "unit", "basis", "confidence", "executor"}                       # contract A
    keys |= {"autopilot", "status", "end", "age_days", "cadence_days", "stale", "last_morning", "last_afternoon"}   # contract D
    keys |= {"ai_visibility", "due", "hour", "tick", "rearm"}
    missing = sorted(k for k in keys if not re.search(rf"\b{re.escape(k)}\b", js))
    assert not missing, missing
    for k in ("DATA.ai_visibility", "ai: aiView", '["ai", "AI visibility"', "freshness || {}).autopilot", "(DATA.schedule || {}).tick"):
        assert k in js, k


def test_no_answer_engine_key_nag_outside_the_unlock_card():
    js = (site.ASSETS / "app.js").read_text(encoding="utf-8")
    src = (Path(site.__file__)).read_text(encoding="utf-8")
    assert not re.search(r"answer[- ]engine key", js, re.I)
    assert not re.search(r"answer[- ]engine key", src, re.I)
    for k in ("OPENAI_API_KEY", "PERPLEXITY_API_KEY", "GEMINI_API_KEY", "Add an answer", "It needs AI answers", "needs AI answers"):
        assert k not in js, k
    assert any(k == "anthropic" and "ANTHROPIC_API_KEY" in cmd[0] for k, _, _, cmd in site.UNLOCKS)


# ---------------- rendered (Node + fake DOM) ----------------

def test_today_lists_by_priority_and_never_shows_info_rows(home):
    out = _render(_build(home), "2026-12-04T08:00:00Z", "today", "decisions", "site/a.com", "actions")
    today = out["views"]["today"]["main"]
    assert "WATCH-ONLY-ROW" not in today                                             # info: never in Today, whatever its priority
    assert today.index("OWNER-ROW-A") < today.index("OWNER-ROW-B")                  # P1 before P2 (value does not outrank priority)
    assert "est. 50 clicks/28d" in today and "medium confidence" in today and "Basis: GSC 28d: 1,676 impr at pos 6.4" in today
    assert "unvalued" in today                                                       # a null value is unvalued, never 0
    assert "The engine will do 1 action on its own" in today and "1 action watched" in today
    dec = out["views"]["decisions"]["main"]
    assert dec.index("You decide or do") < dec.index("OWNER-ROW-A") < dec.index("Engine will do") < dec.index("ENGINE-ROW")
    assert dec.index("Watching (1)") < dec.index("WATCH-ONLY-ROW")
    page = out["views"]["site/a.com"]["main"]
    assert "OWNER-ROW-A" in page and page.index("Watching (1)") < page.index("WATCH-ONLY-ROW")
    assert "est. 9,999 clicks/28d" in out["views"]["actions"]["main"]


def test_ai_kpi_shows_too_few_honestly_and_hides_answer_views(home):
    out = _render(_build(home), "2026-12-04T08:00:00Z", "today", "ai", "answers", "citations", "brand", "settings")
    today = out["views"]["today"]["main"]
    k = today[today.index("AI-assistant sessions · 28d vs prior"):][:400]
    assert "too few to judge: 4 sessions, under 10" in k and "prior 28 days: 3 · not compared" in k
    assert "▲" not in k and "▼" not in k and "%" not in k                          # never a % change on under 10 sessions
    assert "AI-eligible important pages | 3 of 8" in today
    assert "AI answer visibility" not in today                                       # no answers: no answer-rate card at all
    ai = out["views"]["ai"]["main"]
    assert "too few (under 10)" in ai and "Drop the CSV in data/bing-ai/a.com.csv" in ai   # the GEO step's hint, when it gives one
    assert "12 → 2 sessions" in ai and "/p0/" in ai
    # no answer data: the answer views are not in the menu, a direct link lands on AI visibility, no competitor section
    assert not any(x.startswith(("AI answers", "Citation targets")) for x in out["nav"]) and any(x.startswith("AI visibility") for x in out["nav"])
    assert out["views"]["answers"]["title"] == "AI visibility" and out["views"]["citations"]["title"] == "AI visibility"
    assert out["views"]["brand"]["title"] == "Brand consistency" and "Competitors in AI answers" not in out["views"]["brand"]["main"]
    for view in out["views"].values():
        assert not re.search(r"answer[- ]engine key", view["main"], re.I)
    settings = out["views"]["settings"]["main"]
    assert "Claude API key (ANTHROPIC_API_KEY)" in settings                          # still in Unlock next
    assert "optional, not used" in settings


@pytest.mark.parametrize("now, badge, tone_text", [
    ("2026-12-04T08:00:00Z", "missed the 05:00 slot", "The morning slot was due at 05:00 Athens"),   # 10:00 Athens: 5 h past the slot
    ("2026-12-04T23:30:00Z", "no run for 26 h", "over 26 h"),                                       # 01:30 Athens next day
    ("2026-12-04T00:00:00Z", None, None),                                                         # 02:00 Athens: the 15:00 slot ran
    ("2026-12-04T04:30:00Z", None, None),                                                         # 06:30 Athens: due 1.5 h ago, not yet 3
])
def test_run_freshness_against_the_due_slots(home, now, badge, tone_text):
    out = _render(_build(home), now, "today", "autopilot")
    header, today = out["header"], out["views"]["today"]["main"]
    if badge:
        assert badge in header and tone_text in today
    else:
        assert "missed" not in header and "no run for" not in header and "Succeeded" in today
    assert "Run #46" in today and "Next slot" in today
    assert "engine record: ok" in today and "last morning Dec 3 · last afternoon Dec 2" in today      # contract D row
    assert "Own clock: the AEO tick workflow" in today and "see it on GitHub" in today
    assert "due from 05:00 (morning) and 15:00 (afternoon) Athens" in out["views"]["autopilot"]["main"]
