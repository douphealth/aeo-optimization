"""v25 (C36.C): no new link to a noindexed page and no URL Inspection of one. No network."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from aeo import outcomes, pagestate, searchdata, store
from aeo.config import Config, Site, exact_key, norm_url
from aeo.http import Fetched
from aeo.modules import fixer
from test_fixer_v6 import DAY, NEW, OLD, FakeWP, _ctx, _post, _setup, _site_fetch
from test_links_corpus import FakeWP as LinkWP, POSTS, SITE as LSITE


def test_no_new_link_goes_to_a_page_another_writer_noindexed(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(fixer, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(fixer, "validate_plan", lambda actions: {"status": "ready"})
    monkeypatch.setattr(fixer.time, "sleep", lambda s: None)
    pagestate.reset_run()
    wp = LinkWP([dict(p) for p in POSTS])
    wp.features = frozenset({"keep_modified"})
    monkeypatch.setattr(fixer, "WordPress", lambda domain: wp)
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua, **k: Fetched(url=url, status=200, text=""))
    store.write_json(store.data("links", "example.com.json"), {"suggestions": [
        {"target": "https://example.com/silver-sword/", "anchors": ["Philodendron Silver Sword"], "sources": []}]})
    pagestate.record("example.com", "https://example.com/silver-sword/",
                     {"day": "2026-12-16", "state": "noindex", "by": "header"})
    ctx = SimpleNamespace(cfg=Config(sites=[LSITE], auto_fix=["internal_links"]), day=date(2026, 12, 17),
                          log=lambda *a: None, owner="owner")
    out = fixer.run(ctx, LSITE, apply=True)
    assert wp.saved == [] and out["applied"] == 0           # origin/main links to it (test_links_corpus saves post 3)
    assert out["log"][0]["detail"].startswith("target not linked: the page is noindexed (header")


def test_a_noindexed_page_is_not_sent_to_url_inspection(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    urls = ["https://example.com/a/", "https://example.com/author/alex/"]
    f = searchdata.folder("example.com")
    f.mkdir(parents=True, exist_ok=True)
    searchdata._write_csv(f / "gsc_index.csv", searchdata.INDEX_FIELDS,
                          [{"url": u, "inspected": "2026-11-01", "verdict": "PASS", "coverage": "Submitted and indexed"}
                           for u in urls])
    store.write_json(store.data("audit", "example.com.json"), {norm_url(u): {"url": u} for u in urls})
    monkeypatch.setattr(searchdata, "gsc_property", lambda sess, site: "sc-domain:example.com")
    pagestate.record("example.com", urls[1], {"day": "2026-12-16", "state": "noindex", "by": "header"})
    asked = []
    monkeypatch.setattr(searchdata, "inspect_urls", lambda sess, prop, todo, today, log=print: asked.extend(todo) or [])
    searchdata.refresh_index(Site(domain="example.com", name="E"), object(), date(2026, 12, 17), log=lambda *a: None)
    assert asked == [urls[0]]
