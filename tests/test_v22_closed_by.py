"""v22 (C32.E): every closure records closed_by with its module and evidence, and ranking stays within one unit with
freshness as a factor. The close-path scan fails when a new code path closes a row without a closing note."""
import re
from datetime import date
from pathlib import Path

from aeo import priority, store

ROOT = Path(__file__).resolve().parents[1] / "aeo"
CLOSE = re.compile(r'\["status"\],\s*\w+\["done"\]\s*=\s*"done"')
NOTE = re.compile(r"done: |closed \{day\}: |closed \{day_s\}: |closed_by")


def test_every_close_path_writes_a_closing_note():
    missing = []
    for p in ROOT.rglob("*.py"):
        lines = p.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if CLOSE.search(line):
                window = "\n".join(lines[i:i + 8])
                if p.name == "store.py" and ("if evidence:" in window or "if note:" in window):
                    continue        # close_action / close_group: the caller's evidence (scanned below)
                if not NOTE.search(window):
                    missing.append(f"{p.relative_to(ROOT.parent)}:{i + 1}")
    assert not missing, f"close paths without a closing note: {missing}"


def test_every_store_close_call_passes_evidence():
    import ast
    bare = []
    for p in ROOT.rglob("*.py"):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("close_action", "close_group") \
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "store":
                ev = node.args[2] if len(node.args) >= 3 else next((k.value for k in node.keywords if k.arg == "evidence"), None)
                if ev is None or (isinstance(ev, ast.Constant) and not ev.value):
                    bare.append(f"{p.relative_to(ROOT.parent)}:{node.lineno}")
    assert not bare, f"store.close_action/close_group without evidence: {bare}"


def test_closed_by_reads_closed_day_notes_and_marks_missing_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    a, _ = store.add_action("a.com", "Answer the question first", "docs pass", when=date(2026, 12, 1))
    b, _ = store.add_action("a.com", "Another ask", "docs pass", when=date(2026, 12, 1))
    rows = store.actions()
    for r in rows:
        r["status"], r["done"] = "done", "2026-12-13"
        if r["id"] == a["id"]:
            r["evidence"] = "x · closed 2026-12-13: the page answers it now"
    store.save_actions(rows)
    got = {r["id"]: r["closed_by"] for r in store.actions()}
    assert got[a["id"]]["evidence"] == "the page answers it now" and "evidence_missing" not in got[a["id"]]
    assert got[b["id"]]["evidence_missing"] is True and got[b["id"]]["module"]


def test_units_never_mix_and_fresher_evidence_ranks_first_within_a_unit():
    day = date(2026, 12, 13)
    clicks = {"priority": "P2", "unit": priority.CLICKS, "value": 5, "confidence": "high", "risk": "low", "id": 1}
    ai = {"priority": "P2", "unit": priority.AI, "value": 500, "confidence": "high", "risk": "low", "id": 2}
    assert sorted([ai, clicks], key=priority.sort_key)[0]["id"] == 1, "a unit is never outranked by another unit's number"
    fresh = {**clicks, "id": 3, "value": 10, "last_seen": "2026-12-12"}
    stale = {**clicks, "id": 4, "value": 12, "last_seen": "2026-10-01"}
    for r in (fresh, stale):
        r["freshness"] = priority.freshness(r, day)
    assert (fresh["freshness"], stale["freshness"]) == (1.0, 0.4)
    assert [r["id"] for r in sorted([stale, fresh], key=priority.sort_key)] == [3, 4]
    assert priority.freshness({}, day) == priority.UNKNOWN_FRESH


def test_counts_name_rows_the_engine_prepared_for_the_owner():
    from aeo import execution
    rows = [{"status": "open", "execution": execution.HUMAN, "handler": "prepare.og_image", "executor": "owner",
             "route": "engine prepare.og_image 2026-12-10: og:image proposed"},
            {"status": "open", "execution": execution.HUMAN, "handler": "", "executor": "owner"}]
    c = execution.counts(rows)
    assert c["engine_prepared"] == 1 and c["owner_visible"] == 2 and c["auto_rows"] == 0
