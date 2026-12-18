"""v25 (C36.H): the link pass reuses the crawler's same-day redirect and dead answers. No network."""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

from aeo import outcomes, pagestate, searchdata, store
from aeo.config import Config, Site, exact_key, norm_url
from aeo.http import Fetched
from aeo.modules import fixer
from test_fixer_v6 import DAY, NEW, OLD, FakeWP, _ctx, _post, _setup, _site_fetch
from test_links_corpus import FakeWP as LinkWP, POSTS, SITE as LSITE


def test_the_link_pass_reuses_the_crawlers_same_day_redirect_answer(tmp_path, monkeypatch):
    a = _post(1, "a", f'<p>See <a href="{OLD}">the guide</a>.</p>')
    wp = FakeWP([a, _post(3, "new-slug", "<p>final</p>")])
    calls = []
    _setup(tmp_path, monkeypatch, wp, _site_fetch(wp, calls))
    store.write_json(store.data("crawl", "example.com-redirects.json"), {"checked": str(DAY), "links": [
        {"source": a["link"], "href": OLD, "status": 301, "location": NEW, "final_status": 200,
         "final_canonical_self": True, "checked": str(DAY)}]})
    got = fixer.crawler_answers(Site(domain="example.com", name="E"), DAY)
    assert got == {exact_key(OLD): {"status": 301, "location": NEW}}
    # v26 (C37.D): a 301/308 counts while aeo.corpus remembers redirects (REDIRECT_DAYS), never before its check
    assert fixer.crawler_answers(Site(domain="example.com", name="E"), DAY + timedelta(days=4)) == {}
    assert fixer.crawler_answers(Site(domain="example.com", name="E"), DAY - timedelta(days=1)) == {}
    out = fixer.run(_ctx(("internal_redirect",)), Site(domain="example.com", name="Example", wordpress=True), apply=True)
    assert out["links_checked"]["crawl_reused"] == 1
    assert (OLD, True, False) not in calls             # origin/main resolves the address again (a HEAD)
    assert [r["result"] for r in out["log"] if r["fix"] == "internal_redirect"] == ["live"]
