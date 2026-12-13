"""v22 (C32.F): more.json per site. A site's deferred rows come in dist/sites/<domain>.json: a single-site view loads
more.json and that site's file, a portfolio view every site's, the today view none. Joined, the sites give back the
whole key exactly (order included). Rendered with tests/dashboard_harness.cjs (no network, no browser)."""
import json

from aeo import site
from tests.test_dashboard_v4 import TODAY, _build, _render, home  # noqa: F401  (home is a fixture)

DOMS = ["a.com", "b.com"]


def _payload():
    queue = [{"site": "b.com", "url": "https://b.com/1", "code": "x"}, {"site": "a.com", "url": "https://a.com/1", "code": "y"},
             {"site": "portfolio", "url": "", "code": "z"}, {"site": "a.com", "url": "https://a.com/2", "code": "y"}]
    data = {"generated": "g", "today": "t", "lazy": {"more": {"file": "more.json", "keys": ["queue", "plans", "reports"],
                                                             "slices": {"actions": {}}}}}
    more = {"generated": "g", "today": "t", "queue": queue, "plans": {"b.com": {"n": 2}, "a.com": {"n": 1}},
            "reports": [], "actions": [{"site": "a.com"}], "outcomes": {"day": "t"}}
    return data, more


def _join(shared, per, k, sites):
    m = shared["split"][k]
    if m["type"] == "list":
        out = [None] * m["n"]
        for part in [m["rest"]] + [per[d][k] for d in sites if k in per[d]]:
            for i, r in zip(part["i"], part["rows"]):
                out[i] = r
        return [r for r in out if r is not None]
    return {x: (m["rest"][x] if x in m["rest"] else per[x][k]["v"]) for x in m["order"] if x in m["rest"] or x in sites}


def test_split_sites_keeps_the_whole_key_and_leaves_slices_and_shared_keys_whole():
    data, more = _payload()
    whole = json.loads(json.dumps(more))
    shared, per = site.split_sites(more, data, DOMS)
    assert sorted(shared["split"]) == ["plans", "queue"] and data["lazy"]["more"]["split"] == ["plans", "queue"]
    assert data["lazy"]["more"]["sites"] == {"a.com": "sites/a.com.json", "b.com": "sites/b.com.json"}
    assert "queue" not in shared and "plans" not in shared
    assert shared["actions"] == whole["actions"] and shared["outcomes"] == whole["outcomes"] and shared["reports"] == []
    assert _join(shared, per, "queue", DOMS) == whole["queue"] and _join(shared, per, "plans", DOMS) == whole["plans"]
    assert list(_join(shared, per, "plans", DOMS)) == ["b.com", "a.com"]                 # the whole key's order
    # one site: its rows plus the rows of no site, in the whole order
    assert [r["url"] for r in _join(shared, per, "queue", ["a.com"])] == ["https://a.com/1", "", "https://a.com/2"]
    assert per["b.com"]["site"] == "b.com" and per["b.com"]["generated"] == "g"


def test_the_build_writes_per_site_files_and_views_load_only_their_scope(home):  # noqa: F811
    data_json = _build(home)
    dist = data_json.parent
    data = json.loads(data_json.read_text(encoding="utf-8"))
    sites = data["lazy"]["more"]["sites"]
    assert sites and all((dist / f).exists() for f in sites.values())
    assert "/sites/*\n  Cache-Control: no-cache" in (dist / "_headers").read_text(encoding="utf-8")
    assert data["lazy"]["more"]["split"] == ["missions"]          # the fixture's per-site deferred key
    today = _render(data_json, "2026-12-04T09:00:00Z", "today", "wait:50")
    assert today["files"] == []                                    # Today needs only its first-paint slice
    one = _render(data_json, "2026-12-04T09:00:00Z", "site/a.com", "wait:50", "growth", "wait:50")
    assert one["files"] == ["more.json", "sites/a.com.json"]
    every = _render(data_json, "2026-12-04T09:00:00Z", "growth", "wait:50")
    assert every["files"][0] == "more.json" and sorted(every["files"][1:]) == sorted(sites.values())
    assert "could not" not in every["views"]["growth"]["main"].lower()
