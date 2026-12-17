"""v25 (C36.G): sweep closes say who changed the page. No network."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from aeo import outcomes, pagestate, searchdata, store
from aeo.config import Config, Site, exact_key, norm_url
from aeo.http import Fetched
from aeo.modules import fixer
from test_fixer_v6 import DAY, NEW, OLD, FakeWP, _ctx, _post, _setup, _site_fetch
from test_links_corpus import FakeWP as LinkWP, POSTS, SITE as LSITE


def test_sweep_closes_say_who_changed_the_page(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = Site(domain="example.com", name="E", wordpress=True)
    target = "https://example.com/silver-sword/"
    rows = [{"id": 1, "site": "example.com", "source": "links", "action": f"Link to {target}", "link": target,
             "status": "done", "added": "2026-12-01", "done": "2026-12-17",
             "closed_by": {"module": "links", "how": "sweep", "day": "2026-12-17"}},
            {"id": 2, "site": "example.com", "source": "monetize", "action": "Add disclosure to https://example.com/b/",
             "link": "https://example.com/b/", "status": "done", "added": "2026-12-01", "done": "2026-12-17",
             "closed_by": {"module": "monetize", "how": "sweep", "day": "2026-12-17"}}]
    store.save_actions(rows)
    store.write_json(store.data("fixes", "example.com.json"), [
        {"date": "2026-12-09", "url": "https://example.com/rare/", "target": target, "fix": "internal_links",
         "result": "live", "post_id": 3}])
    n = outcomes.attribute_sweeps(SimpleNamespace(sites=[site]), date(2026, 12, 17))
    got = {r["id"]: r["closed_by"] for r in store.actions()}
    assert n == 1 and got[1]["attributed"] == "engine" and "internal_links on 2026-12-09" in got[1]["by"]
    assert "attributed" not in got[2]                       # no save on record: stays unknown, never guessed
    c = outcomes.closures(store.actions())
    assert c["engine"] == 1 and c["attributed"] == 1
