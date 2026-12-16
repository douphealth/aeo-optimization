"""v24: the read-only corpus read and link checks never take the save window. On 2026-12-16 gearuptofit's corpus read
(193 s) and link checks (164 s) used the whole 360 s before the save cutoff: 45 of 46 planned fixes waited."""
from types import SimpleNamespace

from aeo.config import norm_url
from aeo.http import Fetched
from aeo.modules import fixer
from test_fixer_v12_speed import AMZ, SITE, Clock, FakeWP, _ctx, _post, _setup_run


def test_a_slow_corpus_read_and_link_checks_leave_the_saves_their_window(tmp_path, monkeypatch):
    clock = Clock()
    dead = " ".join(f'See <a href="https://example.com/gone-{i}/">gone {i}</a> now.' for i in range(300))
    posts = [_post(i, f"p{i}", f'<p>Pick <a href="{AMZ}&amp;n={i}">this</a>.</p>') for i in (1, 2, 3)]
    posts.append(_post(9, "hub", f"<p>{dead}</p>"))
    wp = FakeWP(posts, features={"keep_modified"}, clock=clock)
    orig = wp.all_posts

    def slow_listing():
        clock.advance(250.0)              # a slow full read of the corpus
        yield from orig()
    wp.all_posts = slow_listing
    _setup_run(tmp_path, monkeypatch, wp, clock, 3)
    monkeypatch.setattr("aeo.searchdata.load", lambda d: SimpleNamespace(index={}, page_value=lambda u: 0.0))

    def fetch(url, ua, head=False, follow=True, **kw):
        clock.advance(1.0)                # every request takes a second
        u = url.split("?aeo_nc=")[0]
        if "/gone-" in u:
            return Fetched(url=u, status=404, headers={"content-type": "text/html"})
        page = next((p["raw"] for p in wp.posts if norm_url(p["link"]) == norm_url(u)), "")
        return Fetched(url=u, status=200, text=page, headers={"content-type": "text/html"})
    monkeypatch.setattr(fixer, "fetch_as", fetch)
    out = fixer.run(_ctx(("affiliate_rel", "internal_404")), SITE, apply=True)
    assert sorted(wp.saved) == [1, 2, 3], out.get("log")      # origin/main: nothing saved, every job deferred
    assert not out.get("budget_deferred")
    assert out["links_checked"]["left"] > 0                     # the link checks wait for the next run instead
