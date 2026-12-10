"""Engine v17 safety fixes to v16 (docs/engine-contracts.md C26.F), reproduced on fd8f064: the bloat analyzer's
/wp-content/ 410 and substring query rules, 301 rows counted as bloat, the apply path, the dead cache purge, C13.A and
the autonomy split. Imports nothing v17 added, so it runs against the old code too. No network."""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from aeo import site as site_mod, store

D = "a.com"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


# ---------------- C26.F: v16 safety fixes ----------------

GUF_ROWS = ("url,http_code,issues,in_links\n"
            "https://gearuptofit.com/wp-content/uploads/2020/01/Starve-Mode.jpg,404,4xx,0\n"
            "https://gearuptofit.com/wp-content/uploads/2020/01/Civil-Engineering.jpg,404,4xx,0\n"
            "https://gearuptofit.com/wp-content/uploads/2020/03/Belt.jpg,404,4xx,0\n"
            "https://gearuptofit.com/tag/fitness-in,301,redirect_301,0\n"
            "https://gearuptofit.com/tag/fitness-plan,301,redirect_301,0\n"
            "https://gearuptofit.com/tag/fitness-trainer,301,redirect_301,0\n"
            "https://gearuptofit.com/shop/?add-to-cart=12,404,4xx,0\n"
            "https://gearuptofit.com/shop/?add-to-cart=13,404,4xx,0\n"
            "https://gearuptofit.com/x/?xadd-to-cart=1,404,4xx,0\n")


def _bloat_home(home):
    d = "gearuptofit.com"
    store.write_json(store.data("crawl", f"{d}.json"), {"sitemap_urls": ["gearuptofit.com/fitness/a", "gearuptofit.com/shop"]})
    p = store.data("search", d, "bing_crawl_issues.csv")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(GUF_ROWS, encoding="utf-8")
    return d


def test_bloat_never_offers_wp_content_counts_only_404_410_and_matches_exact_query_names(home):
    """Real GearUpToFit rows: v16 marked path:/wp-content/ SAFE-410 (starts_with: every image, CSS and JS) and counted
    301 tag redirects as bloat; its query rule matched a substring of the query string."""
    d = _bloat_home(home)
    rep = site_mod._bloat_patterns(d)
    pats = {p["pattern"]: p for p in rep["patterns"]}
    assert not any("wp-content" in k for k in pats)
    assert "path:/tag/" not in pats                     # 301 rows are redirects doing their job, never bloat
    q = pats["query:add-to-cart"]
    assert q["count"] == 2 and "contains" not in q["expression"]
    assert q["expression"] == 'any(http.request.uri.args.names[*] == "add-to-cart")'
    assert not any(p.get("safe_to_410") for p in rep["patterns"])


def test_bloat_report_has_no_apply_path():
    src = (ROOT / "infra" / "cloudflare_bloat.py").read_text(encoding="utf-8")
    assert "--apply" not in src and "api.cloudflare.com" not in src and "requests" not in src
    js = (ROOT / "aeo" / "dashboard" / "app.js").read_text(encoding="utf-8")
    assert "cloudflare_bloat.py --site" not in js and "report only" in js.lower()


def test_wp_purge_code_is_gone():
    wp = (ROOT / "aeo" / "wp.py").read_text(encoding="utf-8")
    assert "purge_cache" not in wp and "api.cloudflare.com" not in wp


def test_contract_c13a_lists_every_parallel_step():
    from aeo import cli
    doc = (ROOT / "docs" / "engine-contracts.md").read_text(encoding="utf-8")
    line = re.search(r"`cli\.PARALLEL_STEPS = \{([^}]*)\}`", doc)
    assert line and {x.strip() for x in line.group(1).split(",")} == cli.PARALLEL_STEPS


def test_autonomy_stats_read_the_executor_routing_writes():
    """Rows as v14 writes them (owner "watch", executor "info"): v16 read `execution`/owner=="info" and reported 0
    watched and every unrouted row as the owner's."""
    rows = [{"id": 1, "site": D, "executor": "info", "owner": "watch"},
            {"id": 2, "site": D, "executor": "auto", "owner": "agent"},
            {"id": 3, "site": D, "executor": "owner", "owner": "owner"},
            {"id": 4, "site": D, "executor": "owner", "owner": "grouped", "grouped_into": 9},
            {"id": 5, "site": D, "owner": "owner"}]
    t = site_mod._autonomy_stats(rows, [{"domain": D}])["portfolio"]
    assert (t["engine"], t["watched"], t["owner"], t["grouped"]) == (1, 1, 1, 1)
    assert t.get("unrouted") == 1
