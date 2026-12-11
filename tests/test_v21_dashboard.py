"""v21 (C30.F): data.json carries what the first view and the menu read; more.json holds the rest, fetched right after
the first paint. Every view still draws the same; a view that needs more.json before it arrives says so."""
import json
from pathlib import Path

from aeo import site

from test_dashboard_v4 import _build, _render, home  # noqa: F401  (fixture)

VIEWS = ("today", "actions", "plan", "opportunities", "monetization", "reports", "autopilot", "indexation", "refresh",
         "decisions", "outcomes", "settings", "google", "quality", "intel", "ai", "site/a.com")
NOW = "2026-12-04T08:00:00Z"


def test_deferred_keys_leave_data_json_for_more_json(home):  # noqa: F811
    data_json = _build(home)
    data = json.loads(data_json.read_text(encoding="utf-8"))
    more = json.loads((data_json.parent / "more.json").read_text(encoding="utf-8"))
    keys = data["lazy"]["more"]["keys"]
    assert keys and set(keys) <= set(site.DEFER) and not set(keys) & set(data)
    assert set(keys) <= set(more) and more["generated"] == data["generated"]
    assert "/more.json\n  Cache-Control: no-cache" in (data_json.parent / "_headers").read_text(encoding="utf-8")


def test_every_view_draws_the_same_as_one_data_json(home, tmp_path):  # noqa: F811
    data_json = _build(home)
    data = json.loads(data_json.read_text(encoding="utf-8"))
    more = json.loads((data_json.parent / "more.json").read_text(encoding="utf-8"))
    whole = {**data, **{k: more[k] for k in data["lazy"]["more"]["keys"]}}
    whole["lazy"] = {k: v for k, v in data["lazy"].items() if k != "more"}      # a v20 build: one file
    one = tmp_path / "one" / "data.json"
    one.parent.mkdir()
    one.write_text(json.dumps(whole), encoding="utf-8")
    split, single = _render(data_json, NOW, *VIEWS), _render(one, NOW, *VIEWS)
    assert split["views"] == single["views"] and split["nav"] == single["nav"]


def test_a_view_that_needs_more_json_before_it_arrives_says_so_and_today_does_not(home):  # noqa: F811
    data_json = _build(home)
    (data_json.parent / "more.json").unlink()                     # the second file never arrives
    out = _render(data_json, NOW, "today", "actions")
    assert "more.json" not in out["views"]["today"]["main"]
    assert "Could not load more.json" in out["views"]["actions"]["main"]


def test_the_private_detail_serves_more_json_too():
    api = (Path(__file__).resolve().parents[1] / "functions" / "api" / "[[path]].js").read_text(encoding="utf-8")
    assert '"more.json"' in api and "more.json" in site.DATA_FILES
