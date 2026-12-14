"""Tests for v17.1 bottleneck fixes:
- group:noindex preserves member `prepared` path across regroup + execution.classify; group:helper links helper status
- execute.research_noindex reads the registered WordPress REST robots fields (Yoast / Rank Math)
- execute.prepare_seo_title quotes title=... safely for shell copy-paste
- site.collect() surfaces helper_status and prepared_items cleanly for the dashboard
"""
from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from aeo import execution, routing, site as site_mod, store
from aeo.modules import execute, prune
from tests.test_v17 import D, P, SITE, ctx, home, page  # noqa: F401


def test_group_rows_preserve_prepared_and_link_helper_status(home):
    day = date(2026, 12, 10)
    rows = [
        {"id": 1, "site": D, "action": "lift noindex on 3 posts", "source": "triage:noindex", "status": "open",
         "executor": "owner", "owner": "owner", "prepared": f"data/prepared/{D}/noindex-lift.json",
         "priority": "P3", "value": 10, "unit": "clicks/28d", "confidence": "medium"},
        {"id": 2, "site": D, "action": "noindex on live posts", "source": "index:noindex_live", "status": "open",
         "executor": "owner", "owner": "owner", "prepared": f"data/prepared/{D}/noindex-lift.json",
         "priority": "P3", "value": 5, "unit": "clicks/28d", "confidence": "medium"},
    ]
    routing.regroup(rows, "owner", day)
    lead = next(r for r in rows if r.get("source") == "group:noindex")
    assert lead["prepared"] == f"data/prepared/{D}/noindex-lift.json"
    sx = SimpleNamespace(site=SITE, day=day)
    fields = execution.classify(lead, sx, "owner", lead["route"], {}, {})
    assert fields["prepared"] == f"data/prepared/{D}/noindex-lift.json"

    # group:helper links data/helper/<domain>-status.json when present
    store.write_json(store.data("helper", f"{D}-status.json"), {
        "domain": D, "updated": str(day), "helper_answers": False, "root_cause": "safe mode on",
    })
    hrow = {"id": 9, "site": D, "action": "Blocked", "source": "group:helper", "status": "open", "executor": "owner"}
    hf = execution.classify(hrow, sx, "owner", "helper: blocked", {}, {})
    assert hf["execution"] == execution.BLOCKED
    assert hf["prepared"] == f"data/helper/{D}-status.json"


@pytest.mark.parametrize("plugin,meta,expected", [
    ("rankmath", {"rank_math_robots": ["noindex", "follow"]}, "noindex"),
    ("rankmath", {"rank_math_robots": ["index", "follow"]}, "index"),
    ("rankmath", {"rank_math_robots": "noindex"}, "not readable"),
    ("rankmath", {"rank_math_robots": ["index", "noindex"]}, "not readable"),
    ("rankmath", {"rank_math_robots": ["noindex", "unknown"]}, "not readable"),
    ("rankmath", {}, "not readable"),
    ("yoast", {"_yoast_wpseo_meta-robots-noindex": "1"}, "noindex"),
    ("yoast", {"_yoast_wpseo_meta-robots-noindex": "2"}, "index"),
    ("yoast", {"_yoast_wpseo_meta-robots-noindex": None}, "not readable"),
])
def test_research_noindex_uses_registered_rest_robots_field(home, monkeypatch, plugin, meta, expected):
    store.write_json(store.data("triage", f"{D}.json"), {
        "noindex_review": {"groups": {"lift_noindex": {"urls": [{"url": f"{P}/rm-post/", "noindex": True, "inlinks": 3}]}}}
    })
    noindex_html = '<html><head><meta name="robots" content="noindex"></head><body>hi</body></html>'
    monkeypatch.setattr(execute, "fetch", lambda url, *a, **k: page(200, noindex_html)(url))
    monkeypatch.setattr(execute, "_public_post", lambda site, u, fields: {"id": 55, "status": "publish", "_kind": "posts"})
    wp = MagicMock()
    wp.base = f"{P}/wp-json/wp/v2"
    wp.helper_features.return_value = frozenset({"robots"})
    wp.helper.return_value = {"version": prune.HELPER_MIN_VERSION, "seo_plugin": plugin}
    wp.seo_plugin.return_value = plugin
    response = wp.session.get.return_value
    response.status_code = 200
    response.json.return_value = {"id": 55, "status": "publish", "link": f"{P}/rm-post/", "meta": meta}
    monkeypatch.setattr(execute, "_wp", lambda site: wp)

    out = execute.research_noindex(ctx(), SITE, [{"id": 10}])
    assert out[0][1] == "done"
    p = store.read_json(store.data("prepared", D, "noindex-lift.json"), {})["proposals"][0]
    assert p["seo_plugin_field"] == expected
    assert p["noindex_served"] is True
    assert wp.session.get.call_count == 1
    assert wp.session.get.call_args.kwargs["params"]["context"] == "edit"
    if expected == "noindex":
        assert plugin in p["set_by"]
    elif expected == "not readable":
        assert "origin unknown" in p["set_by"]


def test_prepare_seo_title_quotes_shell_command(home, monkeypatch):
    html = (
        "<html><head><title>Strength &amp; Cardio: Complete Guide | Brand</title></head>"
        "<body><h1>Strength &amp; Cardio</h1><p>Strength &amp; Cardio complete guide for beginners.</p></body></html>"
    )
    monkeypatch.setattr(execute, "fetch", lambda url, *a, **k: page(200, html)(url))
    monkeypatch.setattr(execute, "title_proposal", lambda *a, **k: ('Strength & Cardio "Guide"', "mock"))
    r = {"id": 21, "site": D, "action": "shorten the title", "link": f"{P}/strength/"}
    out = execute.prepare_seo_title(ctx(), SITE, [r])
    assert out[0][1] == "done"
    doc = store.read_json(store.data("prepared", D, "seo-title-21.json"), {})
    cmd = doc["proposals"][0]["command"]
    assert '"title=Strength & Cardio \\"Guide\\""' in cmd


def test_site_collect_exports_helper_status_and_prepared_items(home):
    (home / "sites.yaml").write_text(f"sites:\n  - name: Demo\n    domain: {D}\n", encoding="utf-8")
    store.write_json(store.data("helper", f"{D}-status.json"), {
        "domain": D, "updated": "2026-12-10", "helper_answers": False, "ping": 404,
        "snippets": {"active": 53, "total": 167},
        "plugins_flagged": [{"name": "AAA Hermes STRICT"}],
        "site_snippets_not_running": ["canonical redirects"],
        "root_cause": "CODE_SNIPPETS_SAFE_MODE active",
    })
    store.write_json(store.data("prepared", D, "seo-title-7.json"), {
        "updated": "2026-12-10", "row": 7,
        "proposals": [{"url": f"{P}/a/", "current": "Long", "title": "Short", "decision": {"kind": "seo_meta"}}],
    })
    store.write_json(store.data("research", D, "sitemap-drops.json"), {
        "updated": "2026-12-10", "causes": {"HTTP 404": 2},
        "urls": [{"url": f"{P}/gone/", "http": 404, "cause": "HTTP 404"}],
    })
    payload = site_mod.collect(date(2026, 12, 10))
    assert payload["helper_status"][D]["helper_answers"] is False
    assert "CODE_SNIPPETS_SAFE_MODE" in payload["helper_status"][D]["root_cause"]
    assert payload["helper_status"][D]["plugins_flagged"] == ["AAA Hermes STRICT"]
    kinds = {x["kind"] for x in payload["prepared_items"]}
    assert {"seo-title", "sitemap-drops"} <= kinds


def test_helper_on_honors_fresh_helper_answers_status(home):
    runs = {("fix", D): [("2026-12-10", {"keep_modified": False})]}
    assert routing.helper_on(runs, D) is False
    store.write_json(store.data("helper", f"{D}-status.json"), {
        "domain": D, "updated": "2026-12-10", "helper_answers": True,
    })
    assert routing.helper_on(runs, D) is True
