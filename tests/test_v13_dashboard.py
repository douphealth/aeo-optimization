"""Engine v13 dashboard: the "Next 5" card on Today, and refresh badges that never call a save "published" unless the
live re-check saw it. Rendered with tests/dashboard_harness.cjs against a built data.json (no network, no browser)."""
from __future__ import annotations

import json

from test_dashboard_v4 import _build, _render, _write, home  # noqa: F401  (home is a fixture)

ROWS = [
    {"id": 11, "site": "a.com", "action": "ROW-P3-UNVALUED owner check", "owner": "owner", "status": "open", "added": "2026-11-20",
     "priority": "P3", "value": None, "unit": None, "basis": "constant", "confidence": "low", "executor": "owner"},
    {"id": 12, "site": "a.com", "action": "ROW-HELD hold me", "owner": "owner", "status": "open", "added": "2026-11-20",
     "priority": "P1", "value": 400, "unit": "clicks/28d", "basis": "GSC", "confidence": "high", "executor": "owner",
     "held": "held for the December 2026 core update"},
    {"id": 13, "site": "a.com", "action": "ROW-WATCH watch only", "owner": "owner", "status": "open", "added": "2026-11-20",
     "priority": "P1", "value": 900, "unit": "clicks/28d", "basis": "GSC", "confidence": "high", "executor": "info"},
    {"id": 14, "site": "b.com", "action": "ROW-P2-ENGINE fix titles", "owner": "agent", "status": "open", "added": "2026-11-21",
     "priority": "P2", "value": 20, "unit": "clicks/28d", "basis": "GSC 28d", "confidence": "medium", "executor": "auto",
     "evidence": "12 pages with titles over 60 characters"},
    {"id": 15, "site": "a.com", "action": "ROW-P1-OWNER restore the page", "owner": "owner", "status": "open", "added": "2026-11-22",
     "priority": "P1", "value": 80, "unit": "clicks/28d", "basis": "GSC 28d: 80 clicks on the URL", "confidence": "high", "executor": "owner"},
    {"id": 16, "site": "a.com", "action": "ROW-P4-VALUED small gain", "owner": "owner", "status": "open", "added": "2026-11-23",
     "priority": "P4", "value": 3, "unit": "clicks/28d", "basis": "plan", "confidence": "low", "executor": "owner"},
    {"id": 17, "site": "a.com", "action": "ROW-DONE closed", "owner": "owner", "status": "done", "added": "2026-11-20",
     "priority": "P1", "value": 500, "unit": "clicks/28d", "basis": "GSC", "confidence": "high", "executor": "owner"},
    {"id": 18, "site": "b.com", "action": "ROW-P3-PAGES links", "owner": "agent", "status": "open", "added": "2026-11-24",
     "priority": "P3", "value": 12, "unit": "pages", "basis": "link plan", "confidence": "high", "executor": "auto"},
    {"id": 19, "site": "b.com", "action": "ROW-P2-UNVALUED owner fix", "owner": "owner", "status": "open", "added": "2026-11-25",
     "priority": "P2", "value": None, "unit": None, "basis": "constant", "confidence": "low", "executor": "owner"},
]


def _next5(out) -> str:
    main = out["views"]["today"]["main"]
    return main[main.index("Next 5"):main.index("Inbox")]


def test_next_five_lists_the_top_doable_actions_with_evidence_value_who_and_state(home):
    _write(home / "data" / "actions.json", ROWS)
    card = _next5(_render(_build(home), "2026-12-04T08:00:00Z", "today"))
    order = ["ROW-P1-OWNER", "ROW-P2-ENGINE", "ROW-P2-UNVALUED", "ROW-P4-VALUED", "ROW-P3-PAGES"]
    pos = [card.index(r) for r in order]
    assert pos == sorted(pos)                                          # P1/P2 and valued first, then priority order
    for gone in ("ROW-HELD", "ROW-WATCH", "ROW-DONE", "ROW-P3-UNVALUED"):   # held, info, done; the sixth row is cut
        assert gone not in card
    assert "Evidence: 12 pages with titles over 60 characters" in card and "Evidence: GSC 28d: 80 clicks on the URL" in card
    assert "Value: est. 80 clicks/28d, high confidence" in card and "Value: unvalued" in card
    assert "Who: Engine (automatic fix)" in card and "Who: You" in card and "State: open since" in card


def test_next_five_follows_the_site_filter_and_says_when_nothing_is_doable(home):
    _write(home / "data" / "actions.json", [r for r in ROWS if r["id"] in (12, 13, 17)])
    assert "No open action can be done now." in _next5(_render(_build(home), "2026-12-04T08:00:00Z", "today"))


def test_a_refresh_saved_but_not_seen_live_is_labelled_saved(home):
    items = [{"id": "r-1-20261201", "url": "https://a.com/p/", "status": "published", "created": "2026-12-01", "ops": [],
              "result": {"date": "2026-12-02", "status": "saved", "detail": "saved; 1 of 2 edits not visible yet (cache?)"}},
             {"id": "r-2-20261201", "url": "https://a.com/q/", "status": "published", "created": "2026-12-01", "ops": [],
              "result": {"date": "2026-12-02", "status": "live"}}]
    _write(home / "data" / "refresh" / "a.com.json", json.dumps({"items": items}))
    out = _render(_build(home), "2026-12-04T08:00:00Z", "refresh/r-1-20261201", "refresh/r-2-20261201", "today")
    saved, live = out["views"]["refresh/r-1-20261201"]["main"], out["views"]["refresh/r-2-20261201"]["main"]
    assert "saved, not seen live" in saved and "Saved to WordPress on" in saved and "Published on" not in saved
    assert "published" in live and "seen on the live page" in live
    assert "Refreshes live" in out["views"]["today"]["main"]
