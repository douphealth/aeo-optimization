"""Reviewed dashboard defects of the Growth OS release (docs/engine-contracts.md C31.F): a click before more.json is in,
the index change column, removed claims on Website → Changes, the panel's own words. No network."""
import json

import pytest

from aeo import store

from test_dashboard_v4 import _build, _render, home  # noqa: F401  (fixture)

NOW = "2026-12-04T08:00:00Z"
PARA = "Plants are nice. I made $5,000 in a week from one plant. <b>They need light.</b>"
DRAFT = {"id": "r-a", "url": "https://a.com/plants/", "post_id": 7, "status": "drafted", "created": "2026-12-03", "source": "engine draft",
         "ops": [{"op": "replace_paragraph", "match": "Old words", "html": "<p>New words</p>", "required": True}],
         "evidence_needed": [{"id": "e1", "kind": "photo", "anchor": "Light", "ask": "Describe your own plant"}],
         "preview": {"ok": True, "date": "2026-12-03"}}


@pytest.fixture
def built(home):  # noqa: F811
    store.write_json(store.data("refresh", "a.com.json"), {"items": [DRAFT]})
    store.write_json(store.data("fixes", "a.com.json"), [{
        "id": "ta-a-7-20261203", "fix": "content_tier_a", "date": "2026-12-03", "url": "https://a.com/plants/", "post_id": 7, "result": "live",
        "detail": "every change confirmed", "edits": [{"type": "claim_removed", "sentences": ["I made $5,000 in a week from one plant."],
                                                       "paragraph_before": PARA, "paragraph_after": "Plants are nice. <b>They need light.</b>",
                                                       "paragraph_removed": False}]}])
    return _build(home)


def _history(data_json, rows):
    for name in ("data.json", "more.json"):
        p = data_json.parent / name
        doc = json.loads(p.read_text(encoding="utf-8"))
        for s in doc.get("sites") or []:
            s["index_history"] = rows
        p.write_text(json.dumps(doc), encoding="utf-8")


def test_a_click_before_more_json_is_in_waits_and_then_acts(built, monkeypatch):
    monkeypatch.setenv("HARNESS_SESSION", "access-off")
    monkeypatch.setenv("HARNESS_MORE_MS", "400")
    early = _render(built, NOW, "review", "click:Approve")
    assert early["panel"] == "" and early["toast"].startswith("Loading the rest of the data")
    out = _render(built, NOW, "review", "click:Approve", "wait:600")
    assert "publishes 1 edit to a.com" in out["panel"] and "Describe your own plant" in out["panel"]   # with the whole row


def test_more_json_is_fetched_right_after_the_first_paint(built, monkeypatch):
    monkeypatch.setenv("HARNESS_SESSION", "access-off")
    out = _render(built, NOW, "review", "click:Approve")                  # nothing on screen asked for it before
    assert "Describe your own plant" in out["panel"]


@pytest.mark.parametrize("how,why", [("gone", "no network in tests"), ("other", "another build")])
def test_a_click_names_the_real_reason_when_more_json_cannot_be_used(built, monkeypatch, how, why):
    monkeypatch.setenv("HARNESS_SESSION", "access-off")
    p = built.parent / "more.json"
    if how == "gone":
        p.unlink()
    else:
        p.write_text(json.dumps({**json.loads(p.read_text(encoding="utf-8")), "generated": "2099-01-01T00:00:00Z"}), encoding="utf-8")
    out = _render(built, NOW, "review", "click:Approve")
    assert why in out["toast"] and "reload the page" in out["toast"] and "Still loading" not in out["toast"]


@pytest.mark.parametrize("rows,want", [
    ([["2026-11-30", 47, 474], ["2026-12-02", 44, 384], ["2026-12-04", 41, 134]], "—"),      # the share rose, the pages did not
    ([["2026-11-30", 47, 474], ["2026-12-02", 44, 470], ["2026-12-04", 41, 468]], "-6 since"),
    ([["2026-11-30", 90, 900], ["2026-12-02", 27, 46], ["2026-12-04", 30, 46]], "+3 since"),   # only the comparable snapshots
    ([["2026-12-04", 41, 134]], "—")])
def test_the_index_column_shows_indexed_urls_between_comparable_inventories(built, rows, want):
    _history(built, rows)
    main = _render(built, NOW, "websites")["views"]["websites"]["main"]
    assert "Indexed URLs, change" in main and "pp" not in main.split("Portfolio")[1][:600]
    cells = main.split("a.com")[0] if main.startswith("a.com") else main
    assert want in cells.replace("−", "-")


def test_website_changes_shows_what_a_claim_removal_removed(built):
    main = _render(built, NOW, "website/a.com?tab=changes")["views"]["website/a.com?tab=changes"]["main"]
    assert "Removed: “I made $5,000 in a week from one plant.”" in main and "— →" not in main.split("Interventions")[0]
    assert PARA in main and "Plants are nice. <b>They need light.</b>" in main          # text, never markup


def test_a_workflow_panel_does_not_promise_an_issue(built, monkeypatch):
    monkeypatch.setenv("HARNESS_SESSION", "access-off")
    out = _render(built, NOW, "results", "click:Run safe batch")
    assert "Run workflow" in out["panel"] and "opens a new issue" not in out["panel"] and "no issue is opened" in out["panel"]


def test_the_served_scripts_lose_only_comments_and_indentation(built):
    """site.build strips whole-line comments and indentation: safe while no template literal spans lines."""
    from aeo import site
    for name in ("app.js", "growth.js"):
        src = (site.ASSETS / name).read_text(encoding="utf-8")
        served = (built.parent / name).read_text(encoding="utf-8")
        assert [ln.strip() if not ln.strip().startswith("//") else "" for ln in src.split("\n")] == [ln.strip() for ln in served.split("\n")]
        for n, ln in enumerate(src.split("\n"), 1):
            code = ln.replace(r"[^\w`]", "")                                 # a regular expression naming the character
            assert ln.strip().startswith("//") or code.count("`") % 2 == 0, f"{name}:{n}: a template literal over several lines"
