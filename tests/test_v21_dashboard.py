"""v21 (C30.F): data.json carries what the first view and the menu read; more.json holds the rest, fetched right after
the first paint. Every view still draws the same; a view that needs more.json before it arrives says so."""
import json
from pathlib import Path

import shutil

from aeo import firstpaint, site

from test_dashboard_v4 import _build, _render, home  # noqa: F401  (fixture)

VIEWS = ("today", "actions", "plan", "opportunities", "monetization", "reports", "autopilot", "indexation", "refresh",
         "decisions", "outcomes", "settings", "google", "quality", "intel", "ai", "site/a.com")
NOW = "2026-12-04T08:00:00Z"


def test_deferred_keys_leave_data_json_for_more_json(home):  # noqa: F811
    data_json = _build(home)
    data = json.loads(data_json.read_text(encoding="utf-8"))
    more = site.read_more(data_json.parent)          # v22 (C32.F): with the per-site files joined
    keys = data["lazy"]["more"]["keys"]
    assert keys and set(keys) <= set(site.DEFER) and not set(keys) & set(data)
    assert set(keys) <= set(more) and more["generated"] == data["generated"]
    assert "/more.json\n  Cache-Control: no-cache" in (data_json.parent / "_headers").read_text(encoding="utf-8")


def test_every_view_draws_the_same_as_one_data_json(home, tmp_path):  # noqa: F811
    data_json = _build(home)
    data = json.loads(data_json.read_text(encoding="utf-8"))
    more = site.read_more(data_json.parent)          # v22 (C32.F): with the per-site files joined
    m = data["lazy"]["more"]
    whole = {**data, **{k: more[k] for k in [*m["keys"], *m.get("slices", {})]}}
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
    api = (Path(__file__).resolve().parents[1] / "functions" / "lib" / "private_publication.js").read_text(encoding="utf-8")
    assert '"more.json"' in api and "more.json" in site.DATA_FILES


# ---------------- v21 (C30.F): first-paint slices ----------------

def test_heavy_keys_carry_only_the_first_paint_fields_and_more_json_the_whole_rows(home):  # noqa: F811
    data_json = _build(home)
    data = json.loads(data_json.read_text(encoding="utf-8"))
    more = json.loads((data_json.parent / "more.json").read_text(encoding="utf-8"))
    slices = data["lazy"]["more"]["slices"]
    assert "actions" in slices and "sites" in slices
    spec = firstpaint.spec()
    for k in slices:
        assert slices[k] == spec[k] and data[k] == firstpaint.prune(more[k], spec[k])
    assert spec["actions"]["[]when"]["done"] == {"added": 1, "done": 1, "site": 1, "status": 1}  # a closed row: 4 fields
    assert len(json.dumps(data["actions"])) < len(json.dumps(more["actions"]))
    assert all(set(r) <= set(firstpaint.element_spec(spec["actions"], r)) for r in data["actions"])


def test_today_draws_from_data_json_alone_as_from_the_whole_build(home, tmp_path):  # noqa: F811
    data_json = _build(home)
    full = _render(data_json, NOW, "today")
    first = tmp_path / "first"
    shutil.copytree(data_json.parent, first)
    (first / "more.json").unlink()                                 # the first paint: data.json only
    alone = _render(first / "data.json", NOW, "today")
    assert alone["views"]["today"] == full["views"]["today"] and alone["nav"] == full["nav"]


def test_a_read_the_slice_lacks_draws_the_loading_line_never_part_of_a_row(home):  # noqa: F811
    data_json = _build(home)
    (data_json.parent / "more.json").unlink()
    data = json.loads(data_json.read_text(encoding="utf-8"))
    sp = data["lazy"]["more"]["slices"]["actions"]
    for k in ("[]", *(sp.get("[]when") or {})):                    # a stale spec: the row text is not listed
        (sp["[]when"][k] if k != "[]" else sp["[]"]).pop("action", None)
    data_json.write_text(json.dumps(data), encoding="utf-8")
    out = _render(data_json, NOW, "today")
    assert "more.json" in out["views"]["today"]["main"]


def test_prune_keeps_listed_fields_and_takes_each_rows_status_spec():
    sp = {"[]": {"a": 1}, "[]by": "status", "[]when": {"done": {"status": 1}, "open": {"a": 1, "status": 1}}}
    rows = [{"status": "done", "a": 1, "b": 2}, {"status": "open", "a": {"x": 1}, "b": 2}, {"a": 3, "b": 4}]
    assert firstpaint.prune(rows, sp) == [{"status": "done"}, {"status": "open", "a": {"x": 1}}, {"a": 3}]
    assert firstpaint.prune({"d.com": {"x": 1, "y": 2}}, {"*": {"x": 1}}) == {"d.com": {"x": 1}}
    assert firstpaint.merge({"[]by": "status", "[]": {"a": 1}}, {"[]by": "status", "[]": {"b": 1}}) == \
        {"[]by": "status", "[]": {"a": 1, "b": 1}}


def test_a_more_json_of_another_build_is_never_mixed_in(home):  # noqa: F811
    """v21 review: a deploy between the two downloads leaves data.json of one build and more.json of the next."""
    data_json = _build(home)
    p = data_json.parent / "more.json"
    more = json.loads(p.read_text(encoding="utf-8"))
    more["generated"] = "2099-01-01T00:00:00Z"
    p.write_text(json.dumps(more), encoding="utf-8")
    out = _render(data_json, NOW, "today", "actions")
    assert "is from another build" in out["views"]["actions"]["main"] and "reload the page" in out["views"]["actions"]["main"]
