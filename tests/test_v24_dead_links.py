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


def _spread_posts(n_dead):
    """n_dead posts with one dead link each, and one post with 20 links that answer."""
    posts = [_post(i, f"s{i}", f'<p>See <a href="https://example.com/gone-{i}/">gone</a> now.</p>') for i in range(n_dead)]
    ok = " ".join(f'See <a href="https://example.com/fine-{i}/">fine {i}</a> now.' for i in range(20))
    return posts + [_post(99, "b", f"<p>{ok}</p>")]


def test_trusted_dead_addresses_are_not_asked_again_the_next_day_except_for_the_jobs_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = Site(domain="example.com", name="Example", wordpress=True, concurrency=1, max_fixes_per_run=1)
    wp = FakeWP(_spread_posts(6))          # 6 of 26 dead: trusted
    corpus = fixer.site_posts(wp)
    cache = wpcorpus.Cache("example.com", None, NOW)
    cache.posts = {f"posts:{p['id']}": {"link": p["link"]} for p in wp.posts}
    calls = []
    monkeypatch.setattr(fixer, "fetch_as", _fetcher(calls))
    run = lambda c: fixer.link_pass(_ctx(("internal_404",), site=site), site, corpus, c, ("internal_404",), [],
                                    sitemap=None)
    jobs, _, stats = run(cache)
    assert stats["dead"] == 6 and not stats.get("dead_untrusted") and len(jobs) == 1
    calls.clear()
    jobs, _, stats = run(_next(cache, NOW + timedelta(days=1)))
    assert stats["dead_remembered"] == 6 and len(jobs) == 1
    assert sum(1 for u in calls if "/gone-" in u) == 2, calls     # only the kept job's address (HEAD + GET); origin: 12


def test_untrusted_404s_are_kept_for_the_same_day_only(tmp_path, monkeypatch):
    """v24 review: a 404 from a run whose 404s failed the mass-404 check is not remembered for DEAD_DAYS."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    wp = FakeWP(_site_posts(30))           # 30 of 50 addresses dead: more than half, not trusted (nothing unlinked)
    corpus = fixer.site_posts(wp)
    cache = wpcorpus.Cache("example.com", None, NOW)
    cache.posts = {f"posts:{p['id']}": {"link": p["link"]} for p in wp.posts}
    calls = []
    jobs, _, stats = _run(monkeypatch, cache, corpus, calls)
    assert stats["dead"] == 30 and stats.get("dead_untrusted") and jobs == []
    calls.clear()
    _, _, stats = _run(monkeypatch, _next(cache, NOW + timedelta(days=1)), corpus, calls)
    assert sum(1 for u in calls if "/gone-" in u) == 60 and stats["dead_remembered"] == 0


def test_an_emptied_job_is_replaced_by_the_next_one(tmp_path, monkeypatch):
    """v24 review: remembered 404s are asked again before the max_fixes_per_run cut."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = Site(domain="example.com", name="Example", wordpress=True, concurrency=1, max_fixes_per_run=1)
    wp = FakeWP(_spread_posts(4))
    corpus = fixer.site_posts(wp)
    cache = wpcorpus.Cache("example.com", None, NOW)
    cache.posts = {f"posts:{p['id']}": {"link": p["link"]} for p in wp.posts}
    run = lambda c, alive=frozenset(): (monkeypatch.setattr(fixer, "fetch_as", _fetcher([], alive)),
                                        fixer.link_pass(_ctx(("internal_404",), site=site), site, corpus, c,
                                                        ("internal_404",), [], sitemap=None))[1]
    first, _, _ = run(cache)
    back = first[0]["dead"][0]             # the first job's address answers again the next day
    jobs, _, stats = run(_next(cache, NOW + timedelta(days=1)), {back})
    assert len(jobs) == 1 and jobs[0]["dead"] != [back] and stats["dead_not_confirmed"] == 1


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
