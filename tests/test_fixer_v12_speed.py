"""Engine v12: the fix step's time. Raw-only WordPress reads and parallel listing pages, planning on this run's corpus
copy (the save still reads the post again), parallel prefetch, held posts and the per-run cap deciding which final
pages are fetched, deadlines for read-only checks, a retry budget for the live check, no pause after the last save,
and a per-site time budget that defers (never drops) what is left. No network: every request is faked."""
from __future__ import annotations

import gzip
import json
import threading
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import requests

from aeo import corpus as wpcorpus
from aeo import http, store
from aeo.config import Config, Site, exact_key, norm_url
from aeo.http import Fetched
from aeo.modules import fixer
from aeo.wp import NoAccess, WordPress

DAY = date(2026, 12, 9)
NOW = datetime(2026, 12, 9, 3, 0, tzinfo=timezone.utc)
SITE = Site(domain="example.com", name="Example", wordpress=True)
AMZ = "https://www.amazon.com/dp/B01?tag=ex-20"


class Clock:
    """Stands in for the time module inside the fixer: sleeping (or a fake request) moves the clock."""

    def __init__(self):
        self.now, self.slept = 1000.0, []
        self.lock = threading.Lock()

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.slept.append(s)
        self.advance(s)

    def advance(self, s):
        with self.lock:
            self.now += s


class FakeWP:
    def __init__(self, posts, features=frozenset(), save_takes=0.0, clock=None):
        self.posts, self.features, self.saved, self.gets = posts, frozenset(features), [], []
        self.save_takes, self.clock = save_takes, clock
        self.last_modified = None

    def helper_features(self):
        return self.features

    def all_posts(self):
        yield from (dict(p) for p in self.posts)

    def find(self, url):
        return next((dict(p) for p in self.posts if norm_url(p["link"]) == norm_url(url)), None)

    def get(self, kind, post_id):
        self.gets.append(post_id)
        return next((dict(p) for p in self.posts if p["id"] == post_id and p["kind"] == kind), None)

    def save(self, kind, post_id, content, keep_modified=False):
        self.saved.append(post_id)
        if self.clock:
            self.clock.advance(self.save_takes)
        for p in self.posts:
            if p["id"] == post_id and p["kind"] == kind:
                p["raw"] = content
        self.last_modified = "2026-12-09T03:00:00"
        return content


def _post(i, path, raw, modified="2026-07-01T10:00:00"):
    return {"kind": "posts", "id": i, "link": f"https://example.com/{path}/", "modified": modified, "modified_gmt": modified,
            "title": f"Post {i}", "raw": raw}


def _ctx(auto_fix=(), cap=50, site=SITE):
    return SimpleNamespace(cfg=Config(sites=[site], auto_fix=list(auto_fix), non_substantive_daily_cap=cap), day=DAY,
                           log=lambda *a: None, owner="owner")


# ---------------- http: deadlines, retry budget, context ----------------

def test_pmap_starts_nothing_after_until_keeps_order_and_carries_the_retry_budget():
    t = {"now": 0.0}
    seen = []

    def fn(i):
        seen.append(http._retry_end.get() is not None)
        t["now"] += 10
        return i * 2
    with http.retry_budget(60):
        out = http.pmap(fn, [1, 2, 3, 4, 5], workers=1, until=25, clock=lambda: t["now"], missing="later")
    assert out == [2, 4, 6, "later", "later"] and seen == [True, True, True]    # started at 0, 10, 20; 30 is too late
    assert http.pmap(lambda i: i + 1, [1, 2, 3], workers=3) == [2, 3, 4]         # no deadline: as before
    assert http._retry_end.get() is None


class _Session:
    def __init__(self, error=None, status=200):
        self.calls, self.error, self.status = 0, error, status

    def get(self, url, timeout=None, headers=None, allow_redirects=True):
        self.calls += 1
        if self.error:
            raise self.error("slow")
        return SimpleNamespace(status_code=self.status, headers={"content-type": "text/html; charset=utf-8"}, url=url,
                               content=b"x", text="x", history=[])

    head = get


def test_fetch_makes_no_retry_past_the_retry_budget(monkeypatch):
    slept = []
    monkeypatch.setattr(http.time, "sleep", slept.append)
    sess = _Session(error=requests.ReadTimeout)
    monkeypatch.setattr(http, "_session", lambda ua: sess)
    got = http.fetch("https://example.com/a/")
    assert got.error == "ReadTimeout" and sess.calls == 3 and slept == [1.5, 3]      # no budget: three tries
    sess.calls, slept[:] = 0, []
    with http.retry_budget(1.0):                                                      # the first backoff (1.5 s) would end past it
        got = http.fetch("https://example.com/a/")
    assert got.error == "ReadTimeout" and sess.calls == 1 and slept == []
    sess503 = _Session(status=503)
    monkeypatch.setattr(http, "_session", lambda ua: sess503)
    with http.retry_budget(0):
        got = http.fetch("https://example.com/b/")
    assert got.status == 503 and sess503.calls == 1                                  # the answer it has, no retry


# ---------------- wp: raw fields only, listing pages at once ----------------

class _WPSession:
    """A REST listing: `n[kind]` published items, X-WP-TotalPages; records (kind, page) and the fields asked."""

    def __init__(self, n):
        self.n, self.asked, self.fields, self.headers, self.auth = n, [], set(), {}, None
        self.lock = threading.Lock()

    def get(self, url, timeout=None, params=None):
        kind = url.rsplit("/", 1)[-1]
        per, page = params["per_page"], params["page"]
        with self.lock:
            self.asked.append((kind, page))
            self.fields.add(params.get("_fields"))
        total = max(1, -(-self.n[kind] // per))
        ids = range((page - 1) * per, min(page * per, self.n[kind]))
        items = [{"id": i, "link": f"https://example.com/{kind}/{i}/", "modified": "2026-12-01T00:00:00", "status": "publish",
                  "title": {"raw": f"T{i}"}, "content": {"raw": f"<p>{kind} {i}</p>"}} for i in ids]
        return SimpleNamespace(status_code=200 if page <= total else 400, headers={"X-WP-TotalPages": str(total)},
                               json=lambda: items, url=url, raise_for_status=lambda: None)


def test_reads_ask_for_raw_content_only_and_a_full_read_takes_its_pages_at_once():
    assert "content.raw" in WordPress.FIELDS.split(",") and "content" not in WordPress.FIELDS.split(",")
    assert "title.raw" in WordPress.FIELDS.split(",")      # WordPress then skips the_content (every block and filter)
    one = WordPress("example.com", session=_WPSession({"posts": 250, "pages": 30}))
    seq = list(one.all_posts())
    many = WordPress("example.com", session=_WPSession({"posts": 250, "pages": 30}))
    many.read_workers = 4
    par = list(many.all_posts())
    assert [(p["kind"], p["id"]) for p in par] == [(p["kind"], p["id"]) for p in seq] and len(par) == 280
    assert sorted(many.session.asked) == [("pages", 1), ("posts", 1), ("posts", 2), ("posts", 3)]   # each page once
    assert many.session.fields == {WordPress.FIELDS} and par[0]["raw"] == "<p>posts 0</p>" and par[0]["title"] == "T0"


# ---------------- corpus: remembered link answers survive a format change ----------------

def test_a_cache_format_change_reads_posts_again_but_keeps_the_link_answers(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    path = wpcorpus.cache_path("example.com")
    path.parent.mkdir(parents=True)
    k = exact_key("https://example.com/old/")
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump({"version": wpcorpus.VERSION - 1, "domain": "example.com", "full_sync": "2026-12-08T03:00:00+00:00",
                   "posts": {}, "checked": {k: {"day": "2026-12-08", "status": 301, "location": "https://example.com/new/"}}}, f)
    assert wpcorpus.load("example.com") is None                      # other readers still see no cache
    wp = FakeWP([_post(1, "a", "<p>A</p>")])
    c = wpcorpus.sync(wp, "example.com", fixer.post_summary, now=NOW)
    assert c.stats["mode"] == "full" and c.known(k) == {"status": 301, "location": "https://example.com/new/"}
    assert wpcorpus.load("example.com")["checked"][k]["status"] == 301


# ---------------- planning on the corpus copy, prefetch ----------------

def test_planning_uses_this_runs_corpus_copy_and_the_save_still_reads_the_post_again(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    p = _post(7, "a", f'<p>Pick <a href="{AMZ}">this</a>.</p>')
    wp = FakeWP([p])
    b = fixer.Batcher(_ctx(), SITE, wp, True, True, None, [])
    copy = {k: p[k] for k in ("kind", "id", "link", "modified", "title", "raw")}
    post = b.read(p["link"], "posts", 7, copy=copy)
    assert post["raw"] == p["raw"] and wp.gets == [] and b.reads == 0             # no planning read
    apply_fn, check_fn = fixer.affiliate_change()
    rec = {"date": str(DAY), "url": p["link"], "fix": "affiliate_rel", "result": "planned", "detail": ""}
    assert b.add(post, "affiliate_rel", rec, apply_fn, check_fn)
    wp.posts[0]["raw"] = p["raw"] + "<p>Edited by hand meanwhile.</p>"            # changed after the corpus read
    fixer.save_batch(_ctx(), SITE, wp, b.ordered()[0], True)
    assert wp.gets == [7] and rec["result"] == "saved"                             # the fresh copy, read just before the save
    assert "Edited by hand meanwhile." in wp.posts[0]["raw"] and 'rel="sponsored' in wp.posts[0]["raw"].replace("'", '"')
    # without raw (the corpus did not read it this run) the post is read, once
    b2 = fixer.Batcher(_ctx(), SITE, wp, True, True, None, [])
    b2.read(p["link"], "posts", 7, copy={k: copy[k] for k in ("kind", "id", "link")})
    b2.read(p["link"], "posts", 7, copy={k: copy[k] for k in ("kind", "id", "link")})
    assert wp.gets == [7, 7] and b2.reads == 1


def test_prefetch_reads_at_site_concurrency_and_read_uses_the_answer_once(monkeypatch):
    posts = [_post(i, f"p{i}", "<p>x</p>") for i in range(1, 6)]
    wp = FakeWP(posts)
    seen = {}

    def pmap(fn, items, workers=6, **kw):
        seen["workers"] = workers
        return [fn(i) for i in items]
    monkeypatch.setattr(fixer, "pmap", pmap)
    b = fixer.Batcher(_ctx(), SITE, wp, True, True, None, [])
    refs = [{k: p[k] for k in ("kind", "id", "link")} for p in posts] + [dict(posts[0])]   # the last one has raw: skipped
    assert b.prefetch(refs, workers=3) == 5 and seen["workers"] == 3 and wp.gets == [1, 2, 3, 4, 5]
    for p in posts:
        assert b.read(p["link"], "posts", p["id"], copy={"kind": "posts", "id": p["id"], "link": p["link"]})["id"] == p["id"]
    assert wp.gets == [1, 2, 3, 4, 5] and b.reads == 5


# ---------------- link pass: holds, lazy final pages, deadline ----------------

def _redirect_site(fetches, clock=None, step=0.0):
    """fetch_as stand-in: /old-N/ answers 301 to /new-N/ (a published, self-canonical post); records GETs that follow."""
    def fetch(url, ua, head=False, follow=True, **kw):
        if clock:
            clock.advance(step)
        u = url.split("?aeo_nc=")[0]
        if "/old-" in u:
            new = u.replace("/old-", "/new-")
            if not follow:
                return Fetched(url=u, status=301, headers={"location": new})
            fetches.append(u)
            return Fetched(url=u, status=200, final_url=new + "?aeo_nc=x", redirects=1,
                           text=f'<link rel="canonical" href="{new}">', headers={"content-type": "text/html"})
        return Fetched(url=u, status=200, headers={"content-type": "text/html"})
    return fetch


def _links(*n):
    return "<p>" + " ".join(f'Read <a href="https://example.com/old-{i}/">more {i}</a> here.' for i in n) + "</p>"


def _corpus_with_redirects():
    posts = [_post(1, "a", _links(1, 2, 3)), _post(2, "b", _links(4, 5)), _post(3, "c", _links(6))]
    posts += [_post(10 + i, f"new-{i}", "<p>New.</p>") for i in range(1, 7)]
    return posts


def test_final_pages_are_fetched_only_as_far_as_the_cap_needs_and_give_the_same_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    wp = FakeWP(_corpus_with_redirects())
    corpus = fixer.site_posts(wp)
    full_site = Site(domain="example.com", name="Example", wordpress=True, concurrency=1, max_fixes_per_run=25)
    one_site = Site(domain="example.com", name="Example", wordpress=True, concurrency=1, max_fixes_per_run=1)
    fetched = []
    monkeypatch.setattr(fixer, "fetch_as", _redirect_site(fetched))
    jobs_all, _, stats_all = fixer.link_pass(_ctx(("internal_redirect",), site=full_site), full_site, corpus, None,
                                             ("internal_redirect",), [], sitemap=None)
    assert len(fetched) == 6 and [j["url"] for j in jobs_all] == ["https://example.com/a/", "https://example.com/b/",
                                                                   "https://example.com/c/"]
    fetched.clear()
    jobs, _, stats = fixer.link_pass(_ctx(("internal_redirect",), site=one_site), one_site, corpus, None,
                                     ("internal_redirect",), [], sitemap=None)
    assert len(fetched) == 3 and stats["finals_fetched"] == 3 and stats["finals_left"] == 3   # post a fixes 3: b, c cannot beat it
    assert [j["url"] for j in jobs] == ["https://example.com/a/"] and jobs[0]["mapping"] == jobs_all[0]["mapping"]


def test_a_held_post_takes_no_job_and_its_final_pages_are_not_fetched(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    wp = FakeWP(_corpus_with_redirects())
    corpus = fixer.site_posts(wp)
    site = Site(domain="example.com", name="Example", wordpress=True, concurrency=1)
    fetched = []
    monkeypatch.setattr(fixer, "fetch_as", _redirect_site(fetched))
    edits = [{"date": str(DAY - timedelta(days=1)), "fix": "internal_404", "url": "https://example.com/a/", "post_id": 1}]
    jobs, _, stats = fixer.link_pass(_ctx(("internal_redirect",), site=site), site, corpus, None, ("internal_redirect",), [],
                                     sitemap=None, hold=lambda url, pid=None: fixer._own_hold(edits, url, pid))
    assert [j["url"] for j in jobs] == ["https://example.com/b/", "https://example.com/c/"] and stats["held_posts"] == 1
    assert sorted(fetched) == [f"https://example.com/old-{i}/" for i in (4, 5, 6)]


def test_link_checks_stop_at_their_deadline_and_leave_the_rest_for_the_next_run(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    clock = Clock()
    monkeypatch.setattr(fixer, "time", clock)
    wp = FakeWP(_corpus_with_redirects())
    corpus = fixer.site_posts(wp)
    cache = wpcorpus.Cache("example.com", None, NOW)
    cache.posts = {f"posts:{p['id']}": {"link": p["link"]} for p in wp.posts}
    site = Site(domain="example.com", name="Example", wordpress=True, concurrency=1)
    fetched = []
    monkeypatch.setattr(fixer, "fetch_as", _redirect_site(fetched, clock, step=10.0))
    jobs, _, stats = fixer.link_pass(_ctx(("internal_redirect",), site=site), site, corpus, cache, ("internal_redirect",), [],
                                     sitemap=None, until=clock.now + 35)
    assert stats["resolved"] == 4 and stats["left"] == 2 and len(cache.doc["checked"]) == 4    # 4 started before the deadline
    assert fetched == [] and jobs == []          # no time left for a final page: no job on a half-checked post


def test_a_final_page_that_cannot_take_links_is_remembered_with_its_redirect_and_only_a_fix_is_fetched_again(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    posts = _corpus_with_redirects()
    posts[1]["raw"] = _links(4, 5).replace("old-5", "old-x5")         # /old-x5/ ends at a page with no canonical
    wp = FakeWP(posts)
    corpus = fixer.site_posts(wp)
    cache = wpcorpus.Cache("example.com", None, NOW)
    cache.posts = {f"posts:{p['id']}": {"link": p["link"]} for p in wp.posts}
    site = Site(domain="example.com", name="Example", wordpress=True, concurrency=1)
    fetched = []
    base = _redirect_site(fetched)

    def fetch(url, ua, head=False, follow=True, **kw):
        got = base(url, ua, head=head, follow=follow)
        return Fetched(**{**got.__dict__, "text": "<p>no canonical</p>"}) if "/old-x5/" in url and follow else got
    monkeypatch.setattr(fixer, "fetch_as", fetch)
    ctx = _ctx(("internal_redirect",), site=site)
    jobs, _, stats = fixer.link_pass(ctx, site, corpus, cache, ("internal_redirect",), [], sitemap=None)
    x5 = exact_key("https://example.com/old-x5/")
    assert len(fetched) == 6 and cache.final_kept(x5) == ""         # one run's answer is only noted
    assert cache.final_kept(exact_key("https://example.com/old-4/")) == ""          # a fix is never remembered

    def next_run():           # a new run reads the cache file again: a new Cache on the same document
        c = wpcorpus.Cache("example.com", cache.doc, NOW)
        c.posts = cache.posts
        return c
    cache = next_run()
    fetched.clear()
    fixer.link_pass(ctx, site, corpus, cache, ("internal_redirect",), [], sitemap=None)
    assert len(fetched) == 6 and cache.final_kept(x5).startswith("the final page's canonical is not itself")
    cache = next_run()
    fetched.clear()
    jobs2, _, stats2 = fixer.link_pass(ctx, site, corpus, cache, ("internal_redirect",), [], sitemap=None)
    assert len(fetched) == 5 and stats2["finals_remembered"] == 1 and stats2["finals_fetched"] == 5
    assert [j["mapping"] for j in jobs2] == [j["mapping"] for j in jobs]
    cache.remember(x5, {"status": 301, "location": "https://example.com/new-x5/"})     # resolved again: forgotten
    assert cache.final_kept(x5) == ""


def test_ties_at_the_cap_keep_the_earlier_post_without_fetching_the_later_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    posts = [_post(1, "a", _links(1, 2)), _post(2, "b", _links(3, 4)), _post(3, "c", _links(5, 6))]
    posts += [_post(10 + i, f"new-{i}", "<p>New.</p>") for i in range(1, 7)]
    wp = FakeWP(posts)
    corpus = fixer.site_posts(wp)
    site = Site(domain="example.com", name="Example", wordpress=True, concurrency=1, max_fixes_per_run=1)
    fetched = []
    monkeypatch.setattr(fixer, "fetch_as", _redirect_site(fetched))
    jobs, _, _ = fixer.link_pass(_ctx(("internal_redirect",), site=site), site, corpus, None, ("internal_redirect",), [],
                                 sitemap=None)
    assert [j["url"] for j in jobs] == ["https://example.com/a/"] and len(fetched) == 2      # b and c can only tie


# ---------------- run: pace, budget, live check ----------------

def _setup_run(tmp_path, monkeypatch, wp, clock, n):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(fixer, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(fixer, "validate_plan", lambda actions: {"status": "ready"})
    monkeypatch.setattr(fixer, "time", clock)
    monkeypatch.setattr(fixer, "WordPress", lambda domain: wp)
    budgets = []

    def live(url, ua):
        budgets.append(http._retry_end.get())
        return Fetched(url=url, status=200, text=next(p["raw"] for p in wp.posts if norm_url(p["link"]) == norm_url(url)))
    monkeypatch.setattr(fixer, "fetch_as", live)
    rows = [{"url": f"https://example.com/p{i}/", "demand": i, "issues": [], "affiliate_unsponsored": 1, "checked": str(DAY)}
            for i in range(1, n + 1)]
    store.write_json(store.data("audit", "example.com.json"), {norm_url(r["url"]): r for r in rows})
    return budgets


def test_saves_past_the_time_budget_wait_for_the_next_run_and_every_save_made_is_checked(tmp_path, monkeypatch):
    clock = Clock()
    posts = [_post(i, f"p{i}", f'<p>Pick <a href="{AMZ}&amp;n={i}">this</a>.</p>') for i in (1, 2, 3)]
    wp = FakeWP(posts, features={"keep_modified"}, save_takes=200.0, clock=clock)
    budgets = _setup_run(tmp_path, monkeypatch, wp, clock, 3)
    ctx = _ctx(("affiliate_rel",))
    out = fixer.run(ctx, SITE, apply=True)
    assert wp.saved == [3, 2] and [r["result"] for r in out["log"]] == ["live", "live", "deferred"]
    assert out["log"][2]["detail"].startswith("time budget") and out["budget_deferred"] == 1
    assert clock.slept == [2.0]                                   # one pause between the two saves, none after the last
    assert len(budgets) == 2 and all(b is not None for b in budgets)    # the live check ran under the retry budget
    history = store.read_json(store.data("fixes", "example.com.json"))
    assert [h["result"] for h in history] == ["live", "live"]            # the deferred job is not recorded...
    assert [j["url"] for j in fixer.plan(ctx, SITE, ["affiliate_rel"])] == ["https://example.com/p1/"]   # ...so it comes back
    assert set(out["timing"]) >= {"plan", "saves", "recheck", "stored", "plan_reads"}


def test_recheck_stored_leaves_records_it_had_no_time_for(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    clock = Clock()
    monkeypatch.setattr(fixer, "time", clock)
    target = "https://example.com/t/"
    recs = [{"date": "2026-12-08", "url": f"https://example.com/p{i}/", "fix": "internal_links", "target": target,
             "result": "saved", "detail": "d"} for i in range(3)]
    store.write_json(store.data("fixes", "example.com.json"), recs)

    def fetch(url, ua):
        clock.advance(10)
        return Fetched(url=url, status=200, text=f'<a href="{target}">t</a>')
    monkeypatch.setattr(fixer, "fetch_as", fetch)
    assert fixer.recheck_stored(SITE, DAY, until=clock.now) == {"rechecked": 0, "live": 0}
    got = fixer.recheck_stored(SITE, DAY, workers=1, until=clock.now + 15)
    history = store.read_json(store.data("fixes", "example.com.json"))
    assert got == {"rechecked": 2, "live": 2} and [h.get("rechecked") for h in history] == [None, str(DAY), str(DAY)]
    # today's saves: an earlier run's "unverified" (no answer) is looked at again once 2 hours old; a younger one, one
    # without its save time and a "saved" one wait
    now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    store.write_json(store.data("fixes", "example.com.json"), [
        dict(recs[0], date=str(DAY), result="unverified", at="2026-12-09T09:30:00Z"),
        dict(recs[1], date=str(DAY), result="unverified", at="2026-12-09T11:00:00Z"),
        dict(recs[2], date=str(DAY), result="unverified"),
        dict(recs[2], date=str(DAY), result="saved", at="2026-12-09T03:00:00Z")])
    assert fixer.recheck_stored(SITE, DAY, now=now) == {"rechecked": 1, "live": 1}
    history = store.read_json(store.data("fixes", "example.com.json"))
    assert [h.get("rechecked") for h in history] == [str(DAY), None, None, None]


# ---------------- review of 72b4d96 ----------------

def _slow_start(wp, clock, seconds):
    """The step has already used `seconds` when planning starts (corpus, link checks...)."""
    orig = wp.helper_features

    def hf():
        clock.advance(seconds)
        return orig()
    wp.helper_features = hf


def test_past_the_save_cutoff_planning_reads_nothing_and_every_job_waits(tmp_path, monkeypatch):
    clock = Clock()
    posts = [_post(i, f"p{i}", f'<p>Pick <a href="{AMZ}&amp;n={i}">this</a>.</p>') for i in (1, 2, 3)]
    wp = FakeWP(posts, features={"keep_modified"}, clock=clock)
    finds = []
    orig_find = wp.find
    wp.find = lambda url: (finds.append(url), clock.advance(30), orig_find(url))[2]
    _slow_start(wp, clock, 400)
    _setup_run(tmp_path, monkeypatch, wp, clock, 3)
    out = fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)
    assert wp.saved == [] and finds == [] and wp.gets == []
    assert [r["result"] for r in out["log"]] == ["deferred"] * 3 and out["budget_deferred"] == 3
    assert all(r["detail"].startswith("time budget") for r in out["log"])
    assert store.read_json(store.data("fixes", "example.com.json")) == []        # deferred jobs are not recorded


def test_earlier_saves_are_still_checked_again_on_a_site_past_its_budget(tmp_path, monkeypatch):
    clock = Clock()
    posts = [_post(1, "p1", f'<p>Pick <a href="{AMZ}">this</a>.</p>')]
    wp = FakeWP(posts, features={"keep_modified"}, clock=clock)
    _slow_start(wp, clock, 600)                                   # past the whole budget
    _setup_run(tmp_path, monkeypatch, wp, clock, 1)
    target = "https://example.com/t/"
    store.write_json(store.data("fixes", "example.com.json"),
                     [{"date": "2026-12-08", "url": "https://example.com/old/", "fix": "internal_links", "target": target,
                       "result": "saved", "detail": "d"}])
    fetched = []
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua: (fetched.append(url), Fetched(url=url, status=200,
                                                                                         text=f'<a href="{target}">t</a>'))[1])
    out = fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)
    assert out["log"][0]["result"] == "deferred" and len(fetched) == 1          # STORED_FLOOR: it still got its look
    history = store.read_json(store.data("fixes", "example.com.json"))
    assert history[0]["result"] == "live" and history[0]["rechecked"] == str(DAY)


def test_a_save_that_raised_is_still_followed_by_the_pause(tmp_path, monkeypatch):
    clock = Clock()
    posts = [_post(i, f"p{i}", f'<p>Pick <a href="{AMZ}&amp;n={i}">this</a>.</p>') for i in (1, 2)]
    wp = FakeWP(posts, features={"keep_modified"}, clock=clock)
    orig_get = wp.get

    def get(kind, post_id):       # the fresh read before post 2's save times out
        if post_id == 2:
            raise requests.Timeout("read timed out")
        return orig_get(kind, post_id)
    wp.get = get
    _setup_run(tmp_path, monkeypatch, wp, clock, 2)
    out = fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)
    assert [r["result"] for r in out["log"]] == ["error", "live"] and wp.saved == [1]
    # the pause still came before the next save (then RECHECK_AFTER before the live check)
    assert clock.slept == [2.0, fixer.RECHECK_AFTER]


def test_not_a_published_post_is_never_remembered(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    posts = _corpus_with_redirects()
    wp = FakeWP(posts)
    corpus = fixer.site_posts(wp)
    site = Site(domain="example.com", name="Example", wordpress=True, concurrency=1)
    monkeypatch.setattr(fixer, "fetch_as", _redirect_site([]))
    ctx = _ctx(("internal_redirect",), site=site)
    k4 = exact_key("https://example.com/old-4/")
    doc = None
    for _ in range(3):        # three runs in which new-4 is missing from the post list
        cache = wpcorpus.Cache("example.com", doc, NOW)
        cache.posts = {f"posts:{p['id']}": {"link": p["link"]} for p in wp.posts if p["id"] != 14}
        fixer.link_pass(ctx, site, corpus, cache, ("internal_redirect",), [], sitemap=None)
        doc = cache.doc
        assert cache.final_kept(k4) == ""
    cache = wpcorpus.Cache("example.com", doc, NOW)
    cache.posts = {f"posts:{p['id']}": {"link": p["link"]} for p in wp.posts}            # back: fixed at once
    jobs, _, _ = fixer.link_pass(ctx, site, corpus, cache, ("internal_redirect",), [], sitemap=None)
    assert any(k4 in j["mapping"] for j in jobs)


def test_a_final_page_answer_two_runs_disagree_on_is_not_remembered():
    cache = wpcorpus.Cache("example.com", None, NOW)
    k = exact_key("https://example.com/old/")
    cache.remember(k, {"status": 301, "location": "https://example.com/new/"})
    cache.remember_final(k, "the final page's canonical is not itself (x)")
    cache.remember_final(k, "the final page's canonical is not itself (x)")      # the same run again: still one run
    assert cache.final_kept(k) == ""
    run2 = wpcorpus.Cache("example.com", cache.doc, NOW)
    run2.remember_final(k, "redirects off the site's https address (http://example.com/new/)")
    assert run2.final_kept(k) == ""
    run3 = wpcorpus.Cache("example.com", run2.doc, NOW)
    run3.forget_final(k)                                          # a run found the page can take the links
    run4 = wpcorpus.Cache("example.com", run3.doc, NOW)
    run4.remember_final(k, "redirects off the site's https address (http://example.com/new/)")
    assert run4.final_kept(k) == ""


class _FlakySession(_WPSession):
    """_WPSession whose listed (kind, page) answers fail `fail[(kind, page)]` times first; records the threads used."""

    def __init__(self, n, fail):
        super().__init__(n)
        self.fail, self.threads = dict(fail), set()

    def get(self, url, timeout=None, params=None):
        key = (url.rsplit("/", 1)[-1], params["page"])
        with self.lock:
            self.threads.add(threading.get_ident())
            left = self.fail.get(key, 0)
            self.fail[key] = left - 1
        if left > 0:
            with self.lock:
                self.asked.append(key)
            if key[1] == 2:
                raise requests.Timeout("listing page timed out")
            return SimpleNamespace(status_code=503, headers={}, json=lambda: [], url=url,
                                   raise_for_status=lambda: (_ for _ in ()).throw(requests.HTTPError("503")))
        return super().get(url, timeout=timeout, params=params)


def test_a_full_read_asks_a_failing_page_once_more_and_a_slow_site_is_read_one_page_at_a_time():
    s = _FlakySession({"posts": 250, "pages": 30}, {("posts", 2): 1, ("pages", 1): 1})
    wp = WordPress("example.com", session=s)
    wp.read_workers = 2                                           # site.concurrency 2: one page after another
    got = list(wp.all_posts())
    assert len(got) == 280 and s.threads == {threading.get_ident()}
    assert s.asked.count(("posts", 2)) == 2 and s.asked.count(("pages", 1)) == 2
    s4 = _FlakySession({"posts": 250, "pages": 30}, {("posts", 3): 1})
    wp4 = WordPress("example.com", session=s4)
    wp4.read_workers = 4
    assert len(list(wp4.all_posts())) == 280 and s4.asked.count(("posts", 3)) == 2
    bad = WordPress("example.com", session=_FlakySession({"posts": 250, "pages": 30}, {("posts", 2): 2}))
    with pytest.raises(requests.Timeout):                          # a second failure still fails the full read
        list(bad.all_posts())
    with pytest.raises(NoAccess):                                  # a refusal is never asked again
        WordPress("example.com", session=SimpleNamespace(
            headers={}, auth=None, get=lambda url, timeout=None, params=None: SimpleNamespace(
                status_code=401, url=url, headers={}, json=lambda: []))).post_index().__next__()


def test_reads_in_other_threads_use_a_session_of_their_own():
    wp = WordPress("example.com", session=requests.Session())
    wp.session.auth = ("u", "p")
    wp.session.cookies.set("c", "1")
    assert wp._http() is wp.session
    got = []
    t = [threading.Thread(target=lambda: got.append((wp._http(), wp._http()))) for _ in range(2)]
    for x in t:
        x.start()
    for x in t:
        x.join()
    (a1, a2), (b1, _) = got
    assert a1 is a2 and a1 is not wp.session and b1 is not a1                       # one per thread, reused in it
    assert a1.auth == ("u", "p") and a1.headers["User-Agent"] == wp.session.headers["User-Agent"]
    assert a1.cookies.get("c") == "1"
