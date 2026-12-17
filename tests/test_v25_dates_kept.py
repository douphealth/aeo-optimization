"""v25 (C36.E): Link Whisper keyword links are never rewritten (the plugin re-adds them and moves the date). No network."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from aeo import outcomes, pagestate, searchdata, store
from aeo.config import Config, Site, exact_key, norm_url
from aeo.http import Fetched
from aeo.modules import fixer
from test_fixer_v6 import DAY, NEW, OLD, FakeWP, _ctx, _post, _setup, _site_fetch
from test_links_corpus import FakeWP as LinkWP, POSTS, SITE as LSITE


def test_a_link_whisper_keyword_link_is_never_rewritten_and_is_reported_once(tmp_path, monkeypatch):
    a = _post(1, "a", f'<p>See <a class="wpil_keyword_link" title="guide" href="{OLD}">the guide</a>.</p>')
    wp = FakeWP([a, _post(3, "new-slug", "<p>final</p>")])
    calls = []
    _setup(tmp_path, monkeypatch, wp, _site_fetch(wp, calls))
    out = fixer.run(_ctx(("internal_redirect",)), Site(domain="example.com", name="Example", wordpress=True), apply=True)
    assert wp.saved == []                              # origin/main rewrites it; the plugin re-adds it and moves the date
    info = out["info"]
    assert len(info) == 1 and "Link Whisper keyword link (keyword \"guide\")" in info[0]["detail"]
