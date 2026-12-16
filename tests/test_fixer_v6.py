"""Fixer v6: the WordPress corpus cache, one pass over every post's links (internal_redirect, internal_404), one save per
post per run, anchor matching by word form, two-word names and TF-IDF relevance with a Related fallback, holds for
sibling engines and this engine's own recent saves, and gzip backups. No network: WordPress and every fetch are faked."""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from aeo import control, coord, store
from aeo import corpus as wpcorpus
from aeo.config import Config, Site, exact_key, norm_url
from aeo.http import Fetched
from aeo.modules import fixer
from aeo.modules.links import bigrams, stem

DAY = date(2026, 12, 8)
SITE = Site(domain="example.com", name="Example", wordpress=True)
NOW = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self):
        self.now, self.slept = 1000.0, []

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.slept.append(s)
        self.now += s


class FakeWP:
    """Posts by (kind, id), with the cheap listing and the incremental reads; records every call that reads content."""

    def __init__(self, posts, features=("keep_modified",), listing=True):
        self.posts, self.features = posts, frozenset(features)
        self.saved, self.calls = [], []
        self.last_modified = None
        self.on_get = None          # hook: change a post just before the save's re-read
        if not listing:
            self.post_index = None

    def helper_features(self):
        return self.features

    def all_posts(self):
        self.calls.append("all_posts")
        yield from (dict(p) for p in self.posts)

    def post_index(self):
        self.calls.append("post_index")
        for p in self.posts:
            yield {k: p[k] for k in ("kind", "id", "link", "modified", "modified_gmt")}

    def posts_modified_after(self, after):
        self.calls.append(("modified_after", after))
        yield from (dict(p) for p in self.posts if p["modified"] > after)

    def posts_by_ids(self, kind, ids):
        self.calls.append(("by_ids", kind, sorted(ids)))
        yield from (dict(p) for p in self.posts if p["kind"] == kind and p["id"] in ids)

    def find(self, url):
        return next((dict(p) for p in self.posts if norm_url(p["link"]) == norm_url(url)), None)

    def get(self, kind, post_id):
        self.calls.append(("get", post_id))
        if self.on_get:
            self.on_get(kind, post_id)
        return next((dict(p) for p in self.posts if p["id"] == post_id and p["kind"] == kind), None)

    def save(self, kind, post_id, content, keep_modified=False):
        self.saved.append((post_id, keep_modified))
        for p in self.posts:
            if p["id"] == post_id and p["kind"] == kind:
                p["raw"] = content
        self.last_modified = None
        return content


def _post(i, path, raw, modified="2026-07-01T10:00:00", title=""):
    return {"kind": "posts", "id": i, "link": f"https://example.com/{path}/", "modified": modified, "modified_gmt": modified,
            "title": title, "raw": raw}


def _ctx(auto_fix, cap=5):
    return SimpleNamespace(cfg=Config(sites=[SITE], auto_fix=list(auto_fix), non_substantive_daily_cap=cap), day=DAY,
                           log=lambda *a: None, owner="owner")


def _setup(tmp_path, monkeypatch, wp, fetch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(fixer, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(fixer, "validate_plan", lambda actions: {"status": "ready"})
    monkeypatch.setattr(fixer, "time", Clock())
    monkeypatch.setattr(fixer, "WordPress", lambda domain: wp)
    monkeypatch.setattr(fixer, "fetch_as", fetch)
    monkeypatch.setattr("aeo.searchdata.load", lambda d: SimpleNamespace(index={}, page_value=lambda u: 0.0))


def _summary(raw, link):
    return fixer.post_summary(raw, link)


# ---------------- 1. corpus cache ----------------

def test_corpus_cache_full_then_incremental_with_deletions_and_late_publishes(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    p1 = _post(1, "a", "<p>Alpha text about monstera care.</p>", "2026-12-01T10:00:00")
    p2 = _post(2, "b", '<p>Beta <a href="/old/">old</a>.</p>', "2026-12-02T10:00:00")
    wp = FakeWP([p1, p2])
    c = wpcorpus.sync(wp, "example.com", _summary, now=NOW)
    assert c.stats["mode"] == "full" and wp.calls == ["all_posts"] and set(c.posts) == {"posts:1", "posts:2"}
    path = tmp_path / ".cache" / "wp" / "example.com.json.gz"
    with gzip.open(path, "rt", encoding="utf-8") as f:
        doc = json.load(f)
    assert "raw" not in doc["posts"]["posts:1"] and doc["posts"]["posts:2"]["links"] == [
        {"href": "https://example.com/old/", "prose": True}] and doc["max_modified"] == "2026-12-02T10:00:00"
    assert doc["posts"]["posts:1"]["paras"] == ["Alpha text about monstera care."]
    # next run: p1 deleted, p2 edited, p3 published late with an old date
    wp.posts = [dict(p2, raw="<p>Beta edited.</p>", modified="2026-12-07T09:00:00", modified_gmt="2026-12-07T09:00:00"),
                _post(3, "c", "<p>Gamma.</p>", "2026-11-01T10:00:00")]
    wp.calls.clear()
    c = wpcorpus.sync(wp, "example.com", _summary, now=NOW + timedelta(days=1))
    assert c.stats["mode"] == "incremental" and "all_posts" not in wp.calls
    # v19 (C28.J): the changed and new posts are read by id, nothing else (no modified_after window)
    assert wp.calls == ["post_index", ("by_ids", "posts", [2, 3])]
    assert set(c.posts) == {"posts:2", "posts:3"} and c.posts["posts:2"]["hash"] == wpcorpus.content_hash("<p>Beta edited.</p>")
    assert c.stats["gone"] == 1 and c.raw["posts:2"] == "<p>Beta edited.</p>"


def test_corpus_cache_is_rebuilt_when_a_week_old_or_unreadable_and_rereads_saves_that_kept_dates(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    p1 = _post(1, "a", "<p>Alpha.</p>", "2026-12-01T10:00:00")
    wp = FakeWP([p1, _post(2, "b", "<p>Beta.</p>", "2026-12-05T10:00:00")])
    wpcorpus.sync(wp, "example.com", _summary, now=NOW)
    wp.posts[0] = dict(p1, raw="<p>Alpha with a sibling's box.</p>")         # saved, modified date kept
    wp.calls.clear()
    c = wpcorpus.sync(wp, "example.com", _summary, now=NOW, also=lambda since: {"1"})
    assert c.stats["mode"] == "incremental" and ("by_ids", "posts", [1]) in wp.calls and c.stats["read"] == 1
    assert c.posts["posts:1"]["paras"] == ["Alpha with a sibling's box."]
    wp.calls.clear()
    assert wpcorpus.sync(wp, "example.com", _summary, now=NOW + timedelta(days=8)).stats["mode"] == "full"
    wpcorpus.cache_path("example.com").write_bytes(b"not gzip")
    assert wpcorpus.sync(wp, "example.com", _summary, now=NOW).stats["mode"] == "full"
    assert wpcorpus.sync(FakeWP([p1], listing=False), "example.com", _summary, now=NOW).stats["mode"] == "full"


def test_wordpress_client_reads_incrementally_through_rest(monkeypatch):
    from aeo.wp import WordPress
    seen = []

    class Resp:
        def __init__(self, items):
            self.status_code, self._items, self.headers, self.url = 200, items, {"X-WP-TotalPages": "1"}, "u"

        def json(self):
            return self._items

        def raise_for_status(self):
            pass

    class S:
        headers: dict = {}

        def get(self, url, params=None, timeout=None):
            seen.append((url.rsplit("/", 1)[-1], params))
            return Resp([{"id": 5, "link": "https://example.com/x/", "modified": "m", "modified_gmt": "g", "status": "publish",
                          "title": {"raw": "T"}, "content": {"raw": "<p>x</p>"}}])
    wp = WordPress("example.com", session=S())
    assert list(wp.post_index())[0] == {"kind": "posts", "id": 5, "link": "https://example.com/x/", "modified": "m", "modified_gmt": "g"}
    assert "content" not in seen[0][1]["_fields"]
    assert next(wp.posts_modified_after("2026-12-01T00:00:00"))["title"] == "T"
    assert any(p.get("modified_after") == "2026-12-01T00:00:00" and p["orderby"] == "modified" for _, p in seen)
    list(wp.posts_by_ids("pages", [9, 3]))
    assert seen[-1] == ("pages", {**seen[-1][1], "include": "3,9"})


# ---------------- 2. one pass over every post's links ----------------

OLD, NEW = "https://example.com/old-slug/", "https://example.com/new-slug/"
GONE, MOVED_HOME = "https://example.com/gone-one/", "https://example.com/2025/gone-one/"
NOWHERE = "https://example.com/nowhere/"


def _site_fetch(wp, calls, dead=(GONE, NOWHERE), head_refused=(OLD,)):
    def fetch(url, ua, head=False, follow=True, **kw):
        u = url.split("?aeo_nc=")[0]
        calls.append((u, head, follow))
        if norm_url(u) == norm_url(OLD):
            if head and u in head_refused:
                return Fetched(url=u, status=405)
            if not follow:
                return Fetched(url=u, status=301, headers={"location": NEW})
            return Fetched(url=u, status=200, final_url=NEW, redirects=1, text=f'<link rel="canonical" href="{NEW}">',
                           headers={"content-type": "text/html"})
        if u in dead:
            return Fetched(url=u, status=404, text="nope")
        if u == "https://example.com/":
            return Fetched(url=u, status=200)
        p = wp.find(u)
        return Fetched(url=u, status=200, final_url=u, text=f'<link rel="canonical" href="{u}">' + (p["raw"] if p else ""))
    return fetch


def test_one_pass_fixes_every_redirecting_and_dead_link_in_one_save_per_post(tmp_path, monkeypatch):
    a = _post(1, "a", f'<p>See <a href="{OLD}">the guide</a> and <a href="/gone-one/">this one</a> and '
                      f'<a class="x" href="{NOWHERE}"><strong>that</strong></a>.</p>'
                      f'<blockquote><p><a href="{OLD}">quoted</a></p></blockquote>'
                      f'<table><tr><td><a href="{NOWHERE}">cell</a></td></tr></table>')
    b = _post(2, "b", f'<p>Also <a href="/old-slug/">this</a>.</p>')
    original = a["raw"]
    wp = FakeWP([a, b, _post(3, "new-slug", "<p>final</p>"),
                 {**_post(4, "x", "<p>moved</p>"), "link": MOVED_HOME}])
    calls = []
    _setup(tmp_path, monkeypatch, wp, _site_fetch(wp, calls))
    store.write_json(store.data("crawl", "example.com.json"), {"sitemap_urls": [norm_url(MOVED_HOME)], "sitemap_complete": True})
    out = fixer.run(_ctx(("internal_redirect", "internal_404")), SITE, apply=True)
    log = {(r["url"], r["fix"]): r for r in out["log"]}
    ra, ra4 = log[(a["link"], "internal_redirect")], log[(a["link"], "internal_404")]
    assert ra["result"] == ra4["result"] == "live" and log[(b["link"], "internal_redirect")]["result"] == "live"
    assert wp.saved == [(1, True), (2, True)]                                      # one save per post
    assert wp.posts[0]["raw"] == (f'<p>See <a href="{NEW}">the guide</a> and <a href="{MOVED_HOME}">this one</a> and '
                                  f'<strong>that</strong>.</p><blockquote><p><a href="{OLD}">quoted</a></p></blockquote>'
                                  f'<table><tr><td><a href="{NOWHERE}">cell</a></td></tr></table>')
    assert ra["backup"] == ra4["backup"] == f"backups/example.com/1-{DAY}-internal_redirect+internal_404.html.gz"
    assert ra["batch"] == ["internal_redirect", "internal_404"] and ra4["unlinked"] == 1
    assert ra["changed"] == [exact_key(OLD)] and set(ra4["changed"]) == {exact_key(GONE), exact_key(NOWHERE)}
    assert fixer.read_backup(store.path(ra["backup"])) == original
    # each address resolved once (a refused HEAD falls back to a GET), a 404 confirmed by a GET, one live check per post
    assert [c for c in calls if norm_url(c[0]) == norm_url(OLD)] == [(OLD, True, False), (OLD, False, False), (OLD, False, True)]
    assert [c for c in calls if c[0] == GONE] == [(GONE, True, False), (GONE, False, True)]
    assert sum(1 for c in calls if c[0] == a["link"]) == 1 and sum(1 for c in calls if c[0] == b["link"]) == 1
    assert out["links_checked"]["dead"] == 2 and out["links_checked"]["fixable_redirects"] == 1
    # the cache follows the saves: the next run finds nothing to change
    wp.saved.clear()
    out = fixer.run(_ctx(("internal_redirect", "internal_404")), SITE, apply=True)
    assert wp.saved == [] and [r for r in out["log"] if r["result"] != "deferred"] == []


def test_links_are_resolved_four_at_a_time_or_fewer_on_a_slow_site(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(fixer, "pmap", lambda fn, items, workers=6: seen.append(workers) or [fn(i) for i in items])
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua, **kw: Fetched(url=url, status=200))
    assert fixer.resolve(["https://example.com/a/", "https://example.com/b/"]) == {
        exact_key("https://example.com/a/"): {"status": 200, "location": None},
        exact_key("https://example.com/b/"): {"status": 200, "location": None}}
    assert seen == [4]
    assert fixer.link_workers(SITE) == 4 and fixer.link_workers(Site(domain="s.com", name="S", concurrency=2)) == 2
    assert fixer.link_workers(Site(domain="s.com", name="S", concurrency=8)) == 4
    # mysticaldigits runs at concurrency 2: resolve and the redirect follow-ups both stay at 2
    monkeypatch.setattr(store, "ROOT", tmp_path)
    slow = Site(domain="example.com", name="Example", wordpress=True, concurrency=2)
    src = _post(1, "a", f'<p>See <a href="{OLD}">the guide</a>.</p>')
    wp = FakeWP([src, _post(3, "new-slug", "<p>final</p>")])
    monkeypatch.setattr(fixer, "fetch_as", _site_fetch(wp, []))
    seen.clear()
    jobs, _, _ = fixer.link_pass(_ctx(("internal_redirect",)), slow, fixer.site_posts(wp), None, ("internal_redirect",), [])
    assert jobs and seen == [2, 2]


def test_a_link_that_came_back_is_left_alone_and_reported_once(tmp_path, monkeypatch):
    kw = f'<a class="wpil_keyword_link" href="{OLD}" title="Numerology Guide" data-wpil-keyword-link="linked">numerology</a>'
    a = _post(1, "a", f"<p>Learn {kw} basics.</p>")
    wp = FakeWP([a, _post(3, "new-slug", "<p>final</p>")])
    calls = []
    _setup(tmp_path, monkeypatch, wp, _site_fetch(wp, calls))
    store.write_json(store.data("fixes", "example.com.json"), [
        {"date": "2026-12-01", "url": a["link"], "fix": "internal_redirect", "result": "live", "post_id": 1, "redirects": {OLD: NEW}}])
    out = fixer.run(_ctx(("internal_redirect",)), SITE, apply=True)
    assert wp.saved == [] and len(out["info"]) == 1
    info = out["info"][0]
    assert info["result"] == "info" and info["href"] == OLD and 'Link Whisper keyword link (keyword "Numerology Guide")' in info["detail"]
    acts = [x for x in store.open_actions("example.com") if x["key"] == "links-came-back-example.com"]
    assert len(acts) == 1 and acts[0]["owner"] == "owner"
    out = fixer.run(_ctx(("internal_redirect",)), SITE, apply=True)
    assert "info" not in out and wp.saved == []


def test_a_wave_of_404s_with_a_failing_homepage_unlinks_nothing(tmp_path, monkeypatch):
    dead = tuple(f"https://example.com/d{i}/" for i in range(12))
    a = _post(1, "a", "<p>" + " ".join(f'<a href="{d}">x{i}</a>' for i, d in enumerate(dead)) + "</p>")
    wp = FakeWP([a])
    calls = []
    fetch = _site_fetch(wp, calls, dead=dead)

    def down(url, ua, head=False, follow=True, **kw):
        return Fetched(url=url, status=503, text="down") if url == "https://example.com/" else fetch(url, ua, head=head, follow=follow, **kw)
    _setup(tmp_path, monkeypatch, wp, down)
    out = fixer.run(_ctx(("internal_404",)), SITE, apply=True)
    assert wp.saved == [] and out["links_checked"]["dead_untrusted"] is True


# ---------------- 3. one save per post ----------------

AMZ = "https://www.amazon.com/dp/B0TEST?tag=site-20"


def test_the_save_replays_every_change_on_the_copy_read_just_before_it(tmp_path, monkeypatch):
    src = _post(3, "rare", f'<p>The Philodendron Silver Sword turns silver.</p><p><a href="{AMZ}">Buy</a></p>')
    wp = FakeWP([src, _post(4, "silver-sword", "<p>Care.</p>")])
    _setup(tmp_path, monkeypatch, wp, lambda url, ua, **kw: Fetched(url=url, status=200, text=wp.find(url.split("?")[0])["raw"]))
    store.write_json(store.data("audit", "example.com.json"), {"example.com/rare": {"url": src["link"], "demand": 1, "issues": [],
                                                                                    "affiliate_unsponsored": 1, "checked": str(DAY)}})
    store.write_json(store.data("links", "example.com.json"), {"suggestions": [
        {"target": "https://example.com/silver-sword/", "anchors": ["Philodendron Silver Sword"], "sources": [{"url": src["link"]}]}]})
    reads = []

    def editor(kind, pid):          # the owner edits the post between the run's read and its save
        reads.append(pid)
        if pid == 3 and reads.count(3) == 1:      # the run read it through find(); this get is the save's re-read
            wp.posts[0]["raw"] += "<p>Added by the editor.</p>"
    wp.on_get = editor
    out = fixer.run(_ctx(("affiliate_rel", "internal_links")), SITE, apply=True)
    assert [(r["fix"], r["result"]) for r in out["log"]] == [("affiliate_rel", "live"), ("internal_links", "live")]
    assert wp.saved == [(3, True)] and "Added by the editor" in wp.posts[0]["raw"] and 'rel="sponsored"' in wp.posts[0]["raw"]
    assert fixer.read_backup(store.path(out["log"][0]["backup"])).endswith("<p>Added by the editor.</p>")


def test_a_change_that_no_longer_applies_is_skipped_and_a_save_that_raised_is_judged_as_a_whole(tmp_path, monkeypatch):
    src = _post(3, "rare", f'<p>The Philodendron Silver Sword turns silver.</p><p><a href="{AMZ}">Buy</a></p>')
    wp = FakeWP([dict(src), _post(4, "silver-sword", "<p>Care.</p>")])
    _setup(tmp_path, monkeypatch, wp, lambda url, ua, **kw: Fetched(url=url, status=200, text=""))
    b = fixer.Batcher(_ctx(()), SITE, wp, True, True, None, [])
    post = b.read(src["link"], "posts", 3)
    apply_fn, check_fn = fixer.affiliate_change()
    rec1 = {"fix": "affiliate_rel", "url": src["link"]}
    assert b.add(post, "affiliate_rel", rec1, apply_fn, check_fn)
    la, lc = fixer.link_change("https://example.com/silver-sword/", ["Philodendron Silver Sword"], None, (), None, "exact", "")
    rec2 = {"fix": "internal_links", "url": src["link"]}
    assert b.add(post, "internal_links", rec2, la, lc)
    wp.posts[0]["raw"] = f'<p>Rewritten by the owner.</p><p><a href="{AMZ}">Buy</a></p>'      # the anchor is gone
    fixer.save_batch(_ctx(()), SITE, wp, b.ordered()[0], True)
    assert rec1["result"] == "saved" and rec2["result"] == "skipped" and "changed since it was read" in rec2["detail"]
    assert rec1["backup"].endswith("-affiliate_rel.html.gz")

    class Raises(FakeWP):
        def save(self, kind, post_id, content, keep_modified=False):
            super().save(kind, post_id, content, keep_modified)
            raise TimeoutError("read timed out")
    for landed in (True, False):
        wp2 = Raises([dict(src)])
        if not landed:
            wp2.save = lambda *a, **k: (_ for _ in ()).throw(TimeoutError("refused"))
        b = fixer.Batcher(_ctx(()), SITE, wp2, True, True, None, [])
        post = b.read(src["link"], "posts", 3)
        r1, r2 = {"fix": "affiliate_rel"}, {"fix": "internal_links"}
        b.add(post, "affiliate_rel", r1, *fixer.affiliate_change())
        b.add(post, "internal_links", r2, la, lc)
        fixer.save_batch(_ctx(()), SITE, wp2, b.ordered()[0], True)
        assert {r1["result"], r2["result"]} == ({"saved"} if landed else {"error"})


# ---------------- 4. anchors: word forms, two-word names, relevance, Related ----------------

def test_word_forms_and_two_word_names_link_only_in_running_text():
    target = "https://example.com/t/"
    raw = ('<blockquote><p>Watering monstera plants is easy.</p></blockquote>'
           '<div class="callout"><p>Watering monstera plants daily.</p></div>'
           '<p>Most growers <a href="/x/">watering monstera plants</a> agree.</p>'
           '<p>Start by watering monstera plants once a week.</p>')
    new, text, tier = fixer.link_in(raw, target, ["water monstera plant"])
    assert tier == "stem" and text == "watering monstera plants"
    assert new.endswith(f'<p>Start by <a class="aeo-link" href="{target}">watering monstera plants</a> once a week.</p>')
    assert fixer.link_in(raw, target, ["water monstera plant"], stemmed=False) is None     # insert_link's exact tier only
    table = "<table><tr><td><p>The pink princesses grow.</p></td></tr></table><p>The Pink Princess 2 is rare.</p>"
    assert fixer.link_in(table, target, ["none"], pairs=["pink princess"]) is None       # a table, and a model code after
    assert stem("princesses") == stem("princess") and stem("watering") == stem("water")
    got = bigrams(["Philodendron Pink Princess Care"], "Philodendron Pink Princess Care", ["Philodendron Pink Congo"])
    assert "pink princess" in got and "princess care" in got and "philodendron pink" not in got   # another title holds it
    assert "pink princess" not in bigrams(["Pink Princess Care"], "Pink Princess Care", ["Pink Princess Guide"])
    assert bigrams(["Pink Princess"], "", []) == []                                              # no title: no pairs


def test_the_most_relevant_paragraph_gets_the_link():
    raw = "<p>Silver sword aside, we talk about pots.</p><p>The silver sword philodendron needs bright light and a moss pole.</p>"
    score = lambda text: 1.0 if "moss pole" in text else 0.1                    # noqa: E731
    new, text, tier = fixer.link_in(raw, "https://example.com/t/", ["silver sword"], score=score)
    assert tier == "exact" and new.startswith("<p>Silver sword aside") and '<a class="aeo-link" href="https://example.com/t/">silver sword</a> philodendron' in new


def test_related_line_goes_after_a_top_level_paragraph_only_once():
    t = "https://example.com/t/"
    long_p = "<p>This paragraph has more than eight words about snake plant watering.</p>"
    g = (f'<!-- wp:paragraph -->\n{long_p}\n<!-- /wp:paragraph -->\n\n'
         '<!-- wp:group --><div class="wp-block-group"><!-- wp:paragraph -->\n<p>Inside a group with plenty of words in it here.</p>\n'
         '<!-- /wp:paragraph --></div><!-- /wp:group -->')
    new, title = fixer.related_line(g, t, "Snake Plant &amp; <b>Care</b>")
    assert title == "Snake Plant & Care"
    assert new.startswith(f'<!-- wp:paragraph -->\n{long_p}\n<!-- /wp:paragraph -->\n\n<!-- wp:paragraph {{"className":"aeo-related"}} -->\n'
                          f'<p class="aeo-related">Related: <a class="aeo-link" href="{t}">Snake Plant &amp; Care</a></p>\n<!-- /wp:paragraph -->')
    assert fixer.related_line(new, "https://example.com/other/", "Other") is None        # one Related line per post, ever
    assert fixer.related_line('<div class="callout">' + long_p + "</div>", t, "T") is None
    assert fixer.related_line("<p>Here are the steps to follow for watering your snake plant:</p>", t, "T") is None
    classic = long_p + "<p>Short.</p>"
    assert fixer.related_line(classic, t, "T")[0] == long_p + f'\n\n<p class="aeo-related">Related: <a class="aeo-link" href="{t}">T</a></p><p>Short.</p>'


def _corpus_posts():
    words = "snake plant watering schedule soil drainage pot sunlight indoor care tips root rot".split()
    body = lambda i: "<p>" + " ".join(words) + f" number {i} with extra words here.</p>"   # noqa: E731
    return [_post(i, f"p{i}", body(i), title=f"Post {i}") for i in range(1, 6)] + [
        _post(9, "target", "<p>Snake plant watering schedule soil drainage pot sunlight.</p>", title="Sansevieria Hydration Calendar")]


def test_related_fallback_one_per_post_ever_and_three_a_day(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(fixer, "RELATED_MIN", 0.0)
    wp = FakeWP(_corpus_posts())
    corpus = fixer.site_posts(wp)
    ctx = _ctx(())
    b = fixer.Batcher(ctx, SITE, wp, False, True, None, [])
    rel = fixer.Relevance(corpus)
    related = {"left": 3, "used": {norm_url(wp.posts[0]["link"])}}         # post 1 had a Related line before
    got = []
    for n in range(4):
        job = {"target": wp.posts[-1]["link"], "anchors": [f"zebra quokka {n}"], "sources": [], "title": ""}
        rec = fixer.link_job(ctx, SITE, job, corpus, lambda k: 0.0, b, rel, related)
        got.append((rec["result"], rec.get("how"), rec["url"]))
    assert [g[0] for g in got] == ["planned", "planned", "planned", "deferred"]   # 3 a day; the 4th waits for tomorrow
    assert len({g[2] for g in got[:3]}) == 3 and wp.posts[0]["link"] not in {g[2] for g in got}
    assert all(g[1] == "related" for g in got[:3])


def test_a_post_takes_one_new_engine_link_per_run_even_in_a_batch():
    src = _post(1, "src", "<p>Read about snake plant care and about pothos propagation in this long running paragraph.</p>")
    t1, t2 = _post(2, "snake", "<p>Snake.</p>", title="Snake"), _post(3, "pothos", "<p>Pothos.</p>", title="Pothos")
    wp = FakeWP([src, t1, t2])
    corpus = fixer.site_posts(wp)
    ctx = _ctx(())
    b = fixer.Batcher(ctx, SITE, wp, False, True, None, [])
    r1 = fixer.link_job(ctx, SITE, {"target": t1["link"], "anchors": ["snake plant care"], "sources": [src["link"]]},
                        corpus, None, b)
    r2 = fixer.link_job(ctx, SITE, {"target": t2["link"], "anchors": ["pothos propagation"], "sources": [src["link"]]},
                        corpus, None, b)
    assert r1["result"] == "planned" and r1["url"] == src["link"]
    assert r2["result"] == "deferred" and r2["url"] == "" and "already takes an engine link" in r2["detail"]
    assert [len(x.changes) for x in b.ordered()] == [1]


# ---------------- 5. coordination ----------------

def test_a_post_a_sibling_saved_is_held_for_sibling_by_post_id(tmp_path, monkeypatch):
    a = _post(7, "a", f'<p><a href="{AMZ}">Buy</a></p>')
    wp = FakeWP([a])
    _setup(tmp_path, monkeypatch, wp, lambda url, ua, **kw: Fetched(url=url, status=200, text=a["raw"]))
    csv_text = f"date,site,url,post_id,change\n{DAY - timedelta(days=1)},example.com,,7,box_added\n"
    coord.reset(fetch=lambda url: (200, csv_text) if url.endswith("edits.csv") else (404, ""), today=DAY,
                sources={coord.AMAZON: (("data/edits.csv", "edits"),)})
    store.write_json(store.data("audit", "example.com.json"), {"example.com/a": {"url": a["link"], "demand": 1, "issues": [],
                                                                                 "affiliate_unsponsored": 1, "checked": str(DAY)}})
    rec = fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)["log"][0]
    assert rec["result"] == "deferred" and rec["detail"].startswith("held for sibling: amazon-optimization saved this post")
    assert wp.saved == []


# "saved" and "saving" hold too since 2026-12-08 (no same-day double save between the fixer and Tier A)
@pytest.mark.parametrize("last, days_ago, held", [("live", 2, True), ("unverified", 3, True), ("saved", 1, True),
                                                  ("saving", 0, True), ("error", 1, False), ("live", 4, False)])
def test_this_engine_edits_a_post_once_in_three_days_unless_the_last_edit_failed_its_live_check(tmp_path, monkeypatch, last, days_ago, held):
    a = _post(7, "a", f'<p><a href="{AMZ}">Buy</a></p>')
    wp = FakeWP([a])
    _setup(tmp_path, monkeypatch, wp, lambda url, ua, **kw: Fetched(url=url, status=200, text=wp.posts[0]["raw"]))
    store.write_json(store.data("audit", "example.com.json"), {"example.com/a": {"url": a["link"], "demand": 1, "issues": [],
                                                                                 "affiliate_unsponsored": 1, "checked": str(DAY)}})
    store.write_json(store.data("fixes", "example.com.json"), [
        {"date": str(DAY - timedelta(days=days_ago)), "url": "https://example.com/elsewhere/", "post_id": 7, "fix": "faq_schema",
         "result": last}])
    rec = fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)["log"][0]
    assert (rec["result"] == "deferred" and "held: this engine saved this post" in rec["detail"]) == held
    assert (wp.saved == []) == held


# ---------------- 6. backups ----------------

def test_backups_are_gzip_and_every_reader_takes_both_forms(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    rel = fixer.write_backup(SITE, 5, DAY, ["internal_redirect", "internal_links"], "<p>é old</p>")
    assert rel == f"backups/example.com/5-{DAY}-internal_redirect+internal_links.html.gz"
    assert fixer.read_backup(store.path(rel)) == "<p>é old</p>" and fixer.read_backup(rel) == "<p>é old</p>"
    assert fixer.write_backup(SITE, 5, DAY, ["internal_redirect", "internal_links"], "<p>newer</p>") == rel   # the first copy stays
    assert fixer.read_backup(rel) == "<p>é old</p>"
    store.write_text(store.path("backups", "example.com", f"6-{DAY}-faq_schema.html"), "<p>plain</p>")
    assert fixer.write_backup(SITE, 6, DAY, ["faq_schema"], "x").endswith("6-2026-12-08-faq_schema.html")    # an old .html stays
    assert fixer.read_backup(f"backups/example.com/6-{DAY}-faq_schema.html.gz") == "<p>plain</p>"
    assert fixer.read_backup("backups/example.com/none.html") is None
    old = str(DAY - timedelta(days=120))
    for name in (f"1-{old}-internal_redirect+internal_404.html.gz", f"2-{old}-faq_schema.html"):
        store.write_text(store.path("backups", "example.com", name), "x")
    assert fixer.prune_backups("example.com", DAY) == 2


# ---------------- 7. the internal_404 switch ----------------

def test_internal_404_is_a_fix_switch_everywhere():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    assert "internal_404" in control.FIXES
    assert '"internal_404"' in (root / "functions" / "api" / "[[path]].js").read_text(encoding="utf-8").split("const FIXES")[1].split(";")[0]
    app = (root / "aeo" / "dashboard" / "app.js").read_text(encoding="utf-8")
    assert '"internal_404"' in app.split("const FIXES")[1].split(";")[0] and "internal_404:" in app.split("const FIX_LABEL")[1].split("};")[0]
    cfg = (root / "sites.yaml").read_text(encoding="utf-8")
    assert all("internal_404" in line for line in cfg.splitlines() if "internal_redirect" in line and "auto_fix" in line)
    assert fixer.PLAN_TYPES["internal_404"] == "internal-link" and "internal_404" in fixer.NON_SUBSTANTIVE


# ---------------- review of f24c289 ----------------

def _recorder(answers, calls):
    """fetch_as stand-in: answers[url without the cache-busting parameter] -> Fetched kwargs (by HEAD or GET)."""
    def fetch(url, ua, head=False, follow=True, **kw):
        calls.append((url, head, follow))
        u = url.split("?aeo_nc=")[0].split("&aeo_nc=")[0]
        a = answers.get(u) or {"status": 200}
        a = a(head, follow) if callable(a) else a
        return Fetched(url=u, **a)
    return fetch


def test_resolution_rotates_by_last_check_and_remembers_every_answer(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(fixer, "MAX_RESOLVE", 2)
    t = [f"https://example.com/t{i}/" for i in range(4)]
    wp = FakeWP([_post(1, "a", "<p>" + " ".join(f'<a href="{u}">t</a>' for u in t) + "</p>")])
    corpus = fixer.site_posts(wp)
    cache = wpcorpus.Cache("example.com", {"checked": {
        exact_key(t[0]): {"day": "2026-11-30", "status": 200},     # a 200 older than 7 days: asked again
        exact_key(t[2]): {"day": "2026-12-07", "status": 301},     # yesterday's redirect: remembered 3 days
        exact_key(t[3]): {"day": "2026-12-08", "status": 404}}}, NOW)    # today's 404: remembered
    calls = []
    monkeypatch.setattr(fixer, "fetch_as", _recorder({t[1]: {"status": 404}}, calls))
    _, _, stats = fixer.link_pass(_ctx(()), SITE, corpus, cache, (), [])
    asked = list(dict.fromkeys(c[0].split("?")[0] for c in calls))
    assert asked == [t[1], t[0]]                      # never checked first, then the longest ago; t2 and t3 known
    assert stats["resolved"] == 2 and stats["known"] == 2 and stats["left"] == 0
    assert cache.known(exact_key(t[1])) == {"status": 404, "location": None}      # a non-200 is remembered (today)
    assert [c for c in calls if not c[1] and c[0].startswith(t[1])][0][0].startswith(t[1] + "?aeo_nc=")   # 404 confirmed past caches
    calls.clear()
    fixer.link_pass(_ctx(()), SITE, corpus, cache, (), [])
    assert list(dict.fromkeys(c[0].split("?")[0] for c in calls)) == []      # nothing left: t2's redirect is remembered
    later = wpcorpus.Cache("example.com", cache.doc, NOW + timedelta(days=1))
    # v24: a confirmed 404 spares the resolution for corpus.DEAD_DAYS (a job asks it again before using it)
    assert later.known(exact_key(t[1])) == {"status": 404, "location": None}
    assert later.known(exact_key(t[0])) == {"status": 200, "location": None}
    gone = wpcorpus.Cache("example.com", cache.doc, NOW + timedelta(days=wpcorpus.DEAD_DAYS + 1))
    assert gone.known(exact_key(t[1])) is None
    old = wpcorpus.Cache("example.com", {"resolved": {exact_key(t[0]): "2026-12-07"}}, NOW)    # the first cache format
    assert old.known(exact_key(t[0])) == {"status": 200, "location": None}


def test_the_final_address_of_a_redirect_is_read_past_page_caches(monkeypatch):
    calls = []
    page = f'<link rel="canonical" href="{NEW}">'
    monkeypatch.setattr(fixer, "fetch_as", _recorder({OLD: {"status": 200, "final_url": NEW + "?aeo_nc=ab12", "redirects": 1,
                                                            "text": page, "headers": {"content-type": "text/html"}}}, calls))
    assert fixer.check_final(SITE, OLD, {exact_key(NEW)}) == (NEW, "")
    assert calls[0][0].startswith(OLD + "?aeo_nc=")


def test_a_dead_related_line_goes_whole_in_internal_404_and_unlink():
    t, base = "https://example.com/t/", "https://example.com/a/"
    body = "<p>This paragraph has more than eight words about snake plant watering.</p>"
    for raw in (f"<!-- wp:paragraph -->\n{body}\n<!-- /wp:paragraph -->\n\n<!-- wp:heading -->\n<h2>Next</h2>\n<!-- /wp:heading -->",
                body + "<h2>Next</h2>"):
        new, _ = fixer.related_line(raw, t, "Target Title", base)
        assert "Related:" in new
        got, moved, _, cut, changed = fixer.rewrite_links(new, base, {}, {exact_key(t)})
        assert (got, moved, cut, changed) == (raw, 0, 1, [exact_key(t)])          # no bare "Related:" left behind
        assert fixer.remove_engine_link(new, t, base) == (raw, 1)
    edited = f'{body}<p class="aeo-related">Related: <a class="aeo-link" href="{t}">Target</a> and our own notes.</p>'
    assert fixer.rewrite_links(edited, base, {}, {exact_key(t)})[0] == \
        f'{body}<p class="aeo-related">Related: Target and our own notes.</p>'      # an edited line loses only its link


def test_no_related_line_inside_a_list():
    long_p = "<p>This paragraph has more than eight words about snake plant watering.</p>"
    for raw in (f"<ul><li>{long_p}</li></ul>", f"<ol><li>{long_p}</li></ol>",
                f"<!-- wp:list --><ul><li>{long_p}</li></ul><!-- /wp:list -->"):
        assert fixer.related_line(raw, "https://example.com/t/", "T") is None
    assert fixer.related_line(f"<ul><li>One</li></ul>{long_p}", "https://example.com/t/", "T") is not None


@pytest.mark.parametrize("sitemap, rejected, want", [
    ({"in"}, False, "rewrite"), (None, False, "held"), (set(), False, "unlink"), ({"in"}, True, "unlink")])
def test_a_404_points_at_the_same_slug_only_when_that_page_is_in_the_sitemap_and_linkable(tmp_path, monkeypatch, sitemap, rejected, want):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    dead, same = "https://example.com/2024/moved-page/", "https://example.com/moved-page/"
    wp = FakeWP([_post(1, "a", f'<p>See <a href="{dead}">this</a>.</p>'), _post(2, "moved-page", "<p>Here.</p>")])
    cache = wpcorpus.sync(wp, "example.com", _summary, now=NOW)
    corpus = fixer.site_posts(wp, exclude={norm_url(same)} if rejected else set(), cache=cache)
    monkeypatch.setattr(fixer, "fetch_as", _recorder({dead: {"status": 404}}, []))
    sm = None if sitemap is None else {norm_url(same) for _ in sitemap}
    jobs, _, stats = fixer.link_pass(_ctx(("internal_404",)), SITE, corpus, cache, ("internal_404",), [], sitemap=sm)
    if want == "held":
        assert jobs == [] and stats["dead_held"] == 1
    else:
        (job,) = jobs
        assert (job["mapping"], job["unlink"]) == (({exact_key(dead): same}, []) if want == "rewrite" else ({}, [exact_key(dead)]))


def test_batches_are_kept_apart_by_post_not_by_address():
    en = _post(1, "p", "<p>English text with a phrase.</p>")
    fr = {**_post(2, "p", "<p>Texte français avec une phrase.</p>"), "link": "https://example.com/p/?lang=fr"}
    wp = FakeWP([en, fr])
    b = fixer.Batcher(_ctx(()), SITE, wp, False, True, None, [])
    mark = lambda tag: (lambda raw, base: (raw + tag, {}))      # noqa: E731
    assert b.add(b.read(en["link"], "posts", 1), "faq_schema", {}, mark("<!--en-->"), None)
    assert b.add(b.read(fr["link"], "posts", 2), "faq_schema", {}, mark("<!--fr-->"), None)
    assert [x.post["id"] for x in b.ordered()] == [1, 2]
    assert b.working(fr).endswith("<!--fr-->") and "<!--en-->" not in b.working(fr)
    assert b.has(fr["link"], "faq_schema") and b.read(fr["link"], "posts", 2)["id"] == 2
