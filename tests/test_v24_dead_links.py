"""v24: a 404/410 the link pass confirmed (HEAD, then a GET past page caches) is remembered for corpus.DEAD_DAYS for
the resolution only; gearuptofit re-confirmed some 300 dead addresses (about 600 requests) on every run 2026-12-13..16,
then discarded them (dead_untrusted). Before an internal_404 job changes a link for a remembered 404, the address is
asked again, and a link whose address answers again is left alone."""
from datetime import datetime, timedelta, timezone

from aeo import corpus as wpcorpus, store
from aeo.config import Site, exact_key
from aeo.http import Fetched
from aeo.modules import fixer
from test_fixer_v12_speed import FakeWP, _ctx, _post

NOW = datetime(2026, 12, 9, 3, 0, tzinfo=timezone.utc)
SITE = Site(domain="example.com", name="Example", wordpress=True, concurrency=1, max_fixes_per_run=10)


def _site_posts(n_dead):
    links = " ".join(f'See <a href="https://example.com/gone-{i}/">gone {i}</a> now.' for i in range(n_dead))
    ok = " ".join(f'See <a href="https://example.com/fine-{i}/">fine {i}</a> now.' for i in range(20))
    return [_post(1, "a", f"<p>{links}</p>"), _post(2, "b", f"<p>{ok}</p>")]


def _fetcher(calls, alive=frozenset()):
    def fetch(url, ua, head=False, follow=True, **kw):
        u = url.split("?aeo_nc=")[0]
        calls.append(u)
        if "/gone-" in u and u not in alive:
            return Fetched(url=u, status=404, headers={"content-type": "text/html"})
        return Fetched(url=u, status=200, headers={"content-type": "text/html"})
    return fetch


def _run(monkeypatch, cache, corpus, calls, alive=frozenset()):
    monkeypatch.setattr(fixer, "fetch_as", _fetcher(calls, alive))
    return fixer.link_pass(_ctx(("internal_404",), site=SITE), SITE, corpus, cache, ("internal_404",), [], sitemap=None)


def _next(cache, now):
    c = wpcorpus.Cache("example.com", cache.doc, now)
    c.posts = cache.posts
    return c


def test_confirmed_dead_addresses_are_not_asked_again_the_next_day(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    wp = FakeWP(_site_posts(30))           # 30 of 50 addresses dead: more than half, not trusted (nothing unlinked)
    corpus = fixer.site_posts(wp)
    cache = wpcorpus.Cache("example.com", None, NOW)
    cache.posts = {f"posts:{p['id']}": {"link": p["link"]} for p in wp.posts}
    calls = []
    jobs, _, stats = _run(monkeypatch, cache, corpus, calls)
    assert stats["dead"] == 30 and stats.get("dead_untrusted") and jobs == []
    gone_first = sum(1 for u in calls if "/gone-" in u)
    assert gone_first == 60                                          # HEAD + cache-bypassing GET each
    calls.clear()
    jobs, _, stats = _run(monkeypatch, _next(cache, NOW + timedelta(days=1)), corpus, calls)
    assert sum(1 for u in calls if "/gone-" in u) == 0, "remembered 404s asked again"   # origin/main: 60
    assert stats["dead"] == 30 and stats["dead_remembered"] == 30 and stats.get("dead_untrusted") and jobs == []
    calls.clear()
    _run(monkeypatch, _next(cache, NOW + timedelta(days=wpcorpus.DEAD_DAYS + 1)), corpus, calls)
    assert sum(1 for u in calls if "/gone-" in u) == 60              # past DEAD_DAYS: confirmed again


def test_a_remembered_404_is_asked_again_before_a_job_unlinks_it(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    wp = FakeWP(_site_posts(3))            # 3 of 23 dead: trusted
    corpus = fixer.site_posts(wp)
    cache = wpcorpus.Cache("example.com", None, NOW)
    cache.posts = {f"posts:{p['id']}": {"link": p["link"]} for p in wp.posts}
    calls = []
    jobs, _, stats = _run(monkeypatch, cache, corpus, calls)
    assert [len(j["unlink"]) for j in jobs] == [3] and "dead_reconfirmed" not in stats   # fresh answers: no second ask
    calls.clear()
    back = "https://example.com/gone-1/"   # restored by the owner since the last run
    jobs, _, stats = _run(monkeypatch, _next(cache, NOW + timedelta(days=1)), corpus, calls, alive={back})
    assert stats["dead_reconfirmed"] == 3 and stats["dead_not_confirmed"] == 1
    assert [sorted(j["unlink"]) for j in jobs] == [sorted(exact_key(f"https://example.com/gone-{i}/") for i in (0, 2))]
    assert jobs[0]["dead"] == ["https://example.com/gone-0/", "https://example.com/gone-2/"]
    assert sum(1 for u in calls if "/gone-" in u) == 5               # 2 confirmed (HEAD + GET), 1 HEAD answered 200
