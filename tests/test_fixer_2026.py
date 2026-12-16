"""December 2026 fixer package: the WordPress helper (C5), keep_modified saves, the affiliate_rel fix, the daily cap
for date-moving saves, the single live re-check pass, the new config keys and the helper installer. No network."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from aeo import store
from aeo.config import Config, Site, load, norm_url
from aeo.http import Fetched
from aeo.modules import fixer
from aeo.page import parse
from aeo.wp import WordPress

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 1)
SITE = Site(domain="example.com", name="Example", wordpress=True)
AMZ = "https://www.amazon.com/dp/B01?tag=ex-20"


# ---------------- aeo/wp.py: helper_features, save(keep_modified), set_seo_meta ----------------

class Resp:
    def __init__(self, status=200, data=None, text=None, url="https://example.com/wp-json/x"):
        self.status_code, self._data, self.url, self.headers = status, data, url, {}
        self.text = text if text is not None else ""

    def json(self):
        if self._data is None:
            raise ValueError("not JSON")
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class Session:
    """Answers the helper ping with `ping` (a Resp) and echoes saves the way WordPress does."""

    def __init__(self, ping: Resp, modified="2026-07-01T10:00:00", meta_echo=None, post_status=200):
        self.ping, self.modified, self.meta_echo, self.post_status = ping, modified, meta_echo, post_status
        self.headers, self.auth, self.gets, self.posts = {}, None, [], []

    def get(self, url, params=None, timeout=None):
        self.gets.append(url)
        if url.endswith("/aeo/v1/ping"):
            return self.ping
        tail = url.rsplit("/", 1)[-1]
        if not tail.isdigit():
            return Resp(404, {"code": "rest_no_route"})
        origin = url.split("/wp-json/", 1)[0]
        return Resp(200, {"id": int(tail), "status": "publish", "link": origin + "/sample-" + tail + "/",
                          "modified": self.modified, "title": {"raw": "Sample"}, "content": {"raw": "<p>before</p>"},
                          "meta": {}})

    def post(self, url, params=None, json=None, timeout=None):
        self.posts.append((url, json))
        if self.post_status != 200:
            return Resp(self.post_status, {"code": "rest_forbidden"})
        meta = self.meta_echo if self.meta_echo is not None else (json or {}).get("meta")
        return Resp(200, {"id": 7, "content": {"raw": (json or {}).get("content", "")}, "modified": self.modified, "meta": meta})


def helper(features=("keep_modified", "seo_meta"), seo="yoast"):
    return Resp(200, {"version": 1, "features": list(features), "seo_plugin": seo})


def test_helper_features_are_read_once_and_empty_without_the_helper():
    s = Session(helper(features=("keep_modified", "seo_meta", "made_up")))
    wp = WordPress("example.com", session=s)
    assert wp.helper_features() == frozenset({"keep_modified", "seo_meta"}) and wp.seo_plugin() == "yoast"
    wp.helper_features()
    assert s.gets == ["https://example.com/wp-json/aeo/v1/ping"]      # cached per instance
    for status in (401, 403, 404, 500):
        assert WordPress("example.com", session=Session(Resp(status, {"code": "x"}))).helper_features() == frozenset()
    assert WordPress("example.com", session=Session(Resp(200, None, text="<html>cached page</html>"))).helper_features() == frozenset()
    odd = WordPress("example.com", session=Session(Resp(200, {"version": 1, "features": ["seo_meta"], "seo_plugin": "aioseo"})))
    assert odd.seo_plugin() == "none"


def test_save_sends_keep_modified_only_when_the_helper_offers_it():
    with_helper = Session(helper())
    wp = WordPress("example.com", session=with_helper)
    assert wp.save("posts", 7, "<p>x</p>", keep_modified=True, expect="<p>before</p>") == "<p>x</p>"
    assert with_helper.posts[-1][1] == {"content": "<p>x</p>", "aeo_keep_modified": True}
    assert wp.last_modified == "2026-07-01T10:00:00"
    wp.save("posts", 8, "<p>y</p>", expect="<p>before</p>")  # a different post, and its date may move
    assert "aeo_keep_modified" not in with_helper.posts[-1][1]
    without = Session(Resp(404, {"code": "rest_no_route"}))
    WordPress("example.com", session=without).save("posts", 9, "<p>x</p>", keep_modified=True, expect="<p>before</p>")
    assert without.posts[-1][1] == {"content": "<p>x</p>"}


@pytest.mark.parametrize("seo,keys", [("yoast", ("_yoast_wpseo_title", "_yoast_wpseo_metadesc")),
                                      ("rankmath", ("rank_math_title", "rank_math_description"))])
def test_set_seo_meta_writes_the_seo_plugins_own_fields(seo, keys):
    s = Session(helper(seo=seo))
    wp = WordPress("example.com", session=s)
    assert wp.set_seo_meta("posts", 7, title="Philodendron care  guide", description="How much light it needs.") is True
    url, body = s.posts[-1]
    assert url.endswith("/wp/v2/posts/7") and body["aeo_keep_modified"] is True
    assert body["meta"] == {keys[0]: "Philodendron care  guide", keys[1]: "How much light it needs."}
    assert wp.set_seo_meta("pages", 3, title="Only a title") is True and s.posts[-1][1]["meta"] == {keys[0]: "Only a title"}


def test_set_seo_meta_is_false_when_it_cannot_write_or_confirm():
    none = Session(Resp(404, {"code": "rest_no_route"}))
    assert WordPress("example.com", session=none).set_seo_meta("posts", 7, title="T") is False and none.posts == []
    assert WordPress("example.com", session=Session(helper(seo="none"))).set_seo_meta("posts", 7, title="T") is False
    assert WordPress("example.com", session=Session(helper())).set_seo_meta("posts", 7) is False
    assert WordPress("example.com", session=Session(helper(), post_status=403)).set_seo_meta("posts", 7, title="T") is False
    stripped = Session(helper(), meta_echo={"_yoast_wpseo_title": "T"})          # WordPress kept something else
    assert WordPress("example.com", session=stripped).set_seo_meta("posts", 7, title="T x") is False


# ---------------- affiliate_rel: the edit itself ----------------

def test_sponsored_is_added_and_existing_rel_words_are_kept():
    raw = (f'<p>Buy <a href="{AMZ}">this</a>, or <a rel="noopener" href="https://amzn.to/x">that</a>, '
           f"<a href='https://www.shareasale.com/r.cfm?b=1' rel='noopener noreferrer'>one</a>, "
           f'<a href=https://geni.us/abc rel=external>two</a> and <a href="/go/widget/">ours</a>.</p>')
    new, n, hrefs, boxed = fixer.sponsor_links(raw, "https://example.com/post/")
    assert n == 5 and boxed == 0
    assert f'<a rel="sponsored" href="{AMZ}">' in new
    assert 'rel="noopener sponsored"' in new and "rel='noopener noreferrer sponsored'" in new and 'rel="external sponsored"' in new
    assert hrefs == [AMZ, "https://amzn.to/x", "https://www.shareasale.com/r.cfm?b=1", "https://geni.us/abc", "https://example.com/go/widget/"]
    assert fixer.sponsor_links(new, "https://example.com/post/")[1] == 0        # idempotent
    # the audit's own count (aeo.page) agrees: nothing left unsponsored
    page = parse("https://example.com/post/", f"<html><body><main>{new}</main></body></html>")
    assert page.affiliate_links == 5 and page.affiliate_unsponsored == 0


def test_links_that_need_nothing_or_are_not_affiliate_are_left_alone():
    raw = (f'<p><a rel="NoFollow" href="{AMZ}">a</a> <a rel="sponsored noopener" href="https://amzn.to/y">b</a> '
           '<a href="https://example.com/care/">internal</a> <a href="https://other.com/go/x">their /go/</a> '
           '<a href="https://wikipedia.org/wiki/Philodendron">source</a> <abbr title="x">abbr</abbr> '
           # Amazon sites that are not the store are citations (seen live: 13 such links on an Associates guide)
           '<a href="https://affiliate-program.amazon.com/help/operating/policies">policy</a> '
           '<a href="https://docs.aws.amazon.com/s3/">AWS</a> <a href="https://sellercentral.amazon.co.uk/">SC</a></p>')
    new, n, _, _ = fixer.sponsor_links(raw, "https://example.com/post/")
    assert n == 0 and new == raw
    stores = '<a href="https://smile.amazon.com/dp/B1">s</a> <a href="https://www.amazon.co.uk/dp/B2?tag=x-21">uk</a>'
    assert fixer.sponsor_links(stores, "https://example.com/")[1] == 2


def test_never_inside_comments_scripts_attribute_values_or_plugin_blocks():
    raw = (f'<!-- old: <a href="{AMZ}">x</a> -->'
           f'<script>var s = \'<a href="{AMZ}">x</a>\';</script>'
           f'<p data-tip=\'<a href="{AMZ}">x</a>\'>tip</p>'
           f'<!-- wp:acme/product-box {{"html":"<a href=\\"{AMZ}\\">x</a>"}} --><div class="box"><a href="{AMZ}">Box</a></div><!-- /wp:acme/product-box -->'
           f'<!-- wp:paragraph --><p><a href="{AMZ}">core</a></p><!-- /wp:paragraph -->'
           f'<!-- wp:buttons --><div class="wp-block-buttons"><!-- wp:button --><div class="wp-block-button">'
           f'<a class="wp-block-button__link" href="https://amzn.to/b">Check price</a></div><!-- /wp:button --></div><!-- /wp:buttons -->')
    new, n, hrefs, boxed = fixer.sponsor_links(raw, "https://example.com/post/")
    assert n == 2 and boxed == 1 and hrefs == [AMZ, "https://amzn.to/b"]
    assert new.count('rel="sponsored"') == 2
    assert f'<p><a rel="sponsored" href="{AMZ}">core</a></p>' in new
    assert f'<div class="box"><a href="{AMZ}">Box</a></div>' in new          # the plugin block keeps its HTML
    assert new.startswith(f'<!-- old: <a href="{AMZ}">x</a> --><script>var s = \'<a href="{AMZ}">x</a>\';</script>')


def test_an_empty_or_valueless_rel_becomes_sponsored():
    new, n, _, _ = fixer.sponsor_links(f'<a rel="" href="{AMZ}">a</a> <a rel href="https://amzn.to/z">b</a>', "https://example.com/")
    assert n == 2 and new == f'<a rel="sponsored" href="{AMZ}">a</a> <a rel="sponsored" href="https://amzn.to/z">b</a>'


def test_live_check_needs_every_changed_link_sponsored_and_ignores_widget_copies():
    rec = {"fix": "affiliate_rel", "url": "https://example.com/post/", "hrefs": {AMZ: 1}}
    saved = f'<p><a rel="sponsored" href="{AMZ}">x</a></p>'
    widget = f'<aside><a href="{AMZ}">sidebar copy</a></aside>'
    assert fixer.visible(rec, f"<html><body>{saved}{widget}</body></html>")
    assert not fixer.visible(rec, f"<html><body><p><a href=\"{AMZ}\">x</a></p>{widget}</body></html>")   # old cached copy
    assert not fixer.visible({**rec, "hrefs": {}}, saved)


# ---------------- the fixer run: plan, keep_modified, daily cap, re-check, one edit per post ----------------

class Clock:
    """Stands in for the time module inside the fixer: sleeping moves the clock, nothing waits."""

    def __init__(self):
        self.now, self.slept = 1000.0, []

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.slept.append(s)
        self.now += s


class FakeWP:
    def __init__(self, posts, features=frozenset(), moved=False):
        self.posts, self.features, self.moved, self.saved = posts, frozenset(features), moved, []
        self.last_modified = None

    def helper_features(self):
        return self.features

    def all_posts(self):
        yield from self.posts

    def find(self, url):
        return next((dict(p) for p in self.posts if norm_url(p["link"]) == norm_url(url)), None)

    def get(self, kind, post_id):
        return next((dict(p) for p in self.posts if p["id"] == post_id and p["kind"] == kind), None)

    def save(self, kind, post_id, content, keep_modified=False):
        self.saved.append((post_id, keep_modified))
        for p in self.posts:
            if p["id"] == post_id and p["kind"] == kind:
                p["raw"] = content
                kept = keep_modified and "keep_modified" in self.features and not self.moved
                self.last_modified = p["modified"] if kept else "2026-12-01T09:00:00"
        return content


def _post(i, path, raw):
    return {"kind": "posts", "id": i, "link": f"https://example.com/{path}/", "modified": "2026-07-01T10:00:00", "raw": raw}


def _setup(tmp_path, monkeypatch, wp, rows, cap=5, live=None):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(fixer, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(fixer, "validate_plan", lambda actions: {"status": "ready"})
    clock = Clock()
    monkeypatch.setattr(fixer, "time", clock)
    monkeypatch.setattr(fixer, "WordPress", lambda domain: wp)
    pages = {norm_url(p["link"]): p for p in wp.posts}
    monkeypatch.setattr(fixer, "fetch_as", live or (lambda url, ua: Fetched(url=url, status=200, text=pages[norm_url(url)]["raw"])))
    store.write_json(store.data("audit", "example.com.json"), {norm_url(r["url"]): r for r in rows})
    ctx = SimpleNamespace(cfg=Config(sites=[SITE], auto_fix=["internal_links", "affiliate_rel"], non_substantive_daily_cap=cap),
                          day=DAY, log=lambda *a: None, owner="owner")
    return ctx, clock


def _row(path, unsponsored=1, demand=1.0, checked=str(DAY)):
    return {"url": f"https://example.com/{path}/", "demand": demand, "issues": [], "affiliate_unsponsored": unsponsored, "checked": checked}


def test_with_the_helper_fixes_keep_dates_are_not_capped_and_are_checked_once_after_the_batch(tmp_path, monkeypatch):
    posts = [_post(i, f"p{i}", f'<p>Pick <a href="{AMZ}&amp;n={i}">this</a>.</p>') for i in (1, 2, 3)]
    wp = FakeWP(posts, features={"keep_modified", "seo_meta"})
    ctx, clock = _setup(tmp_path, monkeypatch, wp, [_row(f"p{i}", demand=i) for i in (1, 2, 3)], cap=1)
    out = fixer.run(ctx, SITE, apply=True)
    assert [r["result"] for r in out["log"]] == ["live", "live", "live"] and out["applied"] == 3 and out["keep_modified"] is True
    assert wp.saved == [(3, True), (2, True), (1, True)]                      # busiest first, all with keep_modified
    assert all(r["kept_modified"] is True and r["live_status"] == 200 for r in out["log"])
    assert fixer.read_backup(store.path("backups", "example.com", f"3-{DAY}-affiliate_rel.html.gz")) == \
        f'<p>Pick <a href="{AMZ}&amp;n=3">this</a>.</p>'
    # the politeness pause (fix_pause 2.0) between two saves, none after the last (engine v12); the re-check bypasses
    # page caches and only waits out the rest of RECHECK_AFTER (5 s) after the first save
    assert clock.slept == [2.0, 2.0, 1.0]
    history = store.read_json(store.data("fixes", "example.com.json"))
    assert [h["result"] for h in history] == ["live", "live", "live"] and history[0]["hrefs"] == {f"{AMZ}&n=3": 1}


def test_without_the_helper_date_moving_saves_stop_at_the_daily_cap(tmp_path, monkeypatch):
    posts = [_post(i, f"p{i}", f'<p><a href="https://amzn.to/{i}">x</a></p>') for i in (1, 2, 3)]
    wp = FakeWP(posts)                                         # no helper
    ctx, _ = _setup(tmp_path, monkeypatch, wp, [_row(f"p{i}", demand=i) for i in (1, 2, 3)], cap=3)
    store.write_json(store.data("fixes", "example.com.json"), [
        {"date": str(DAY), "url": "https://example.com/old/", "fix": "faq_schema", "result": "live"},        # moved a date
        {"date": str(DAY), "url": "https://example.com/kept/", "fix": "internal_links", "result": "saved", "kept_modified": True},
        {"date": "2026-11-30", "url": "https://example.com/yday/", "fix": "faq_schema", "result": "live"}])
    assert fixer.moved_today(SITE, DAY) == 1
    out = fixer.run(ctx, SITE, apply=True)
    assert [r["result"] for r in out["log"]] == ["live", "live", "deferred"]
    assert wp.saved == [(3, False), (2, False)] and out["keep_modified"] is False
    assert "modified date moved (AEO helper not installed)" in out["log"][0]["detail"]
    assert "non_substantive_daily_cap" in out["log"][2]["detail"]
    history = store.read_json(store.data("fixes", "example.com.json"))
    assert len(history) == 5 and all(h["result"] != "deferred" for h in history)   # the deferred page is tried next run
    assert [j["url"] for j in fixer.plan(ctx, SITE, ["affiliate_rel"])] == ["https://example.com/p1/"]


def test_a_date_the_helper_did_not_keep_counts_against_the_cap(tmp_path, monkeypatch):
    posts = [_post(i, f"p{i}", f'<p><a href="https://amzn.to/{i}">x</a></p>') for i in (1, 2)]
    wp = FakeWP(posts, features={"keep_modified"}, moved=True)        # helper answers, but the date still moved
    ctx, _ = _setup(tmp_path, monkeypatch, wp, [_row("p1"), _row("p2")], cap=0)
    out = fixer.run(ctx, SITE, apply=True)
    assert [r["kept_modified"] for r in out["log"]] == [False, False]   # with the helper the cap does not apply...
    assert "although the helper was asked to keep it" in out["log"][0]["detail"]
    assert fixer.moved_today(SITE, DAY) == 2                            # ...but the moved dates are counted


@pytest.mark.parametrize("live,result,detail", [
    (Fetched(url="u", status=403, headers={"cf-mitigated": "challenge"}, text="<title>Just a moment...</title>"), "unverified",
     "bot challenge (HTTP 403)"),
    (Fetched(url="u", status=503, text="maintenance"), "unverified", "HTTP 503, not checked"),
    (Fetched(url="u", error="ConnectTimeout"), "unverified", "not fetched (ConnectTimeout)"),
    (Fetched(url="u", status=200, text=f'<p><a href="https://amzn.to/1">x</a></p>'), "saved", "not visible on the live page yet"),
])
def test_the_live_check_records_live_saved_or_unverified_with_the_status(tmp_path, monkeypatch, live, result, detail):
    wp = FakeWP([_post(1, "p1", '<p><a href="https://amzn.to/1">x</a></p>')], features={"keep_modified"})
    ctx, _ = _setup(tmp_path, monkeypatch, wp, [_row("p1")], live=lambda url, ua: live)
    rec = fixer.run(ctx, SITE, apply=True)["log"][0]
    assert rec["result"] == result and detail in rec["detail"] and rec["live_status"] == live.status
    assert fixer.run(ctx, SITE, apply=False)["log"] == []        # a save the check could not see is still a save: not planned again


def test_recheck_waits_for_the_first_save_and_uses_two_workers(monkeypatch):
    clock, seen = Clock(), {}
    monkeypatch.setattr(fixer, "time", clock)

    def pmap(fn, items, workers):
        seen["workers"] = workers
        return [fn(i) for i in items]
    monkeypatch.setattr(fixer, "pmap", pmap)
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua: Fetched(url=url, status=200, text="FAQPage"))
    recs = [{"fix": "faq_schema", "url": "https://example.com/a/", "detail": "d"}]
    fixer.recheck(recs, first_save=clock.now - 1)
    assert clock.slept == [4] and seen["workers"] == 2 and recs[0]["result"] == "live"     # at most 5 s after the first save
    assert "confirmed on a cache-bypassing fetch" in recs[0]["detail"]
    clock.slept.clear()
    fixer.recheck(recs, first_save=clock.now - 90)
    assert clock.slept == []                                     # already past 5 s: no wait


def test_one_edit_per_post_per_run_across_affiliate_and_link_fixes(tmp_path, monkeypatch):
    source = _post(3, "rare-varieties", f'<p>The Philodendron Silver Sword turns silver.</p><p><a href="{AMZ}">Buy</a></p>')
    wp = FakeWP([source, _post(4, "silver-sword", "<p>Care.</p>")], features={"keep_modified"})
    ctx, _ = _setup(tmp_path, monkeypatch, wp, [_row("rare-varieties")])
    monkeypatch.setattr("aeo.searchdata.load", lambda d: SimpleNamespace(index={}, page_value=lambda u: 0.0))
    store.write_json(store.data("links", "example.com.json"), {"suggestions": [
        {"target": "https://example.com/silver-sword/", "anchors": ["Philodendron Silver Sword"], "sources": [{"url": source["link"]}]}]})
    out = fixer.run(ctx, SITE, apply=True)
    # merged: one fresh copy, one save, one backup naming both fixes, one live check covering both
    assert [(r["fix"], r["result"]) for r in out["log"]] == [("affiliate_rel", "live"), ("internal_links", "live")]
    assert wp.saved == [(3, True)] and 'rel="sponsored"' in wp.posts[0]["raw"] and "aeo-link" in wp.posts[0]["raw"]
    assert {r["backup"] for r in out["log"]} == {f"backups/example.com/3-{DAY}-affiliate_rel+internal_links.html.gz"}


def test_plan_waits_for_a_new_audit_after_a_fix_and_a_week_after_a_skip(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    ctx = SimpleNamespace(day=DAY)
    rows = [_row("fixed-today"), _row("fixed-before-audit"), _row("skipped"), _row("clean", unsponsored=0), _row("new", demand=9)]
    store.write_json(store.data("audit", "example.com.json"), {norm_url(r["url"]): r for r in rows})
    store.write_json(store.data("fixes", "example.com.json"), [
        {"date": str(DAY), "url": "https://example.com/fixed-today/", "fix": "affiliate_rel", "result": "unverified"},
        {"date": "2026-11-20", "url": "https://example.com/fixed-before-audit/", "fix": "affiliate_rel", "result": "live"},
        {"date": "2026-11-28", "url": "https://example.com/skipped/", "fix": "affiliate_rel", "result": "skipped"}])
    jobs = fixer.plan(ctx, SITE, ["affiliate_rel"])
    assert [j["url"] for j in jobs] == ["https://example.com/new/", "https://example.com/fixed-before-audit/"]
    assert fixer.plan(ctx, SITE, ["internal_links"]) == []      # affiliate_rel is opt-in by name like every fix


def test_dry_run_plans_without_saving_and_says_how_many_links(tmp_path, monkeypatch):
    wp = FakeWP([_post(1, "p1", f'<p><a href="{AMZ}">a</a> <a href="https://amzn.to/q">b</a></p>')])
    ctx, clock = _setup(tmp_path, monkeypatch, wp, [_row("p1")])
    out = fixer.run(ctx, SITE, apply=False)
    assert [r["result"] for r in out["log"]] == ["planned"] and wp.saved == [] and clock.slept == []
    assert out["log"][0]["detail"] == 'would add rel="sponsored" to 2 affiliate links in post 1'
    assert not store.path("data", "fixes", "example.com.json").exists()


def test_nothing_to_change_in_the_post_is_a_skip_with_the_reason(tmp_path, monkeypatch):
    wp = FakeWP([_post(1, "p1", f'<p><a rel="sponsored" href="{AMZ}">a</a></p>')])
    ctx, _ = _setup(tmp_path, monkeypatch, wp, [_row("p1")])
    rec = fixer.run(ctx, SITE, apply=True)["log"][0]
    assert rec["result"] == "skipped" and "the theme, a widget or a plugin" in rec["detail"] and wp.saved == []


def test_faq_schema_keeps_the_date_but_answer_box_never_asks():
    wp = FakeWP([_post(1, "p1", "<p>x</p>")], features={"keep_modified"})
    assert fixer._save(wp, wp.posts[0], "<p>y</p>", keep=True) is True and wp.saved[-1] == (1, True)
    assert fixer._save(wp, wp.posts[0], "<p>z</p>", keep=False) is False and wp.saved[-1] == (1, False)

    class Plain:                                    # a client without keep_modified gets the plain three-argument call
        def save(self, kind, post_id, content):
            self.called = (kind, post_id, content)
    plain = Plain()
    assert fixer._save(plain, {"kind": "posts", "id": 2}, "c", keep=False) is False and plain.called == ("posts", 2, "c")
    assert fixer.NON_SUBSTANTIVE == ("faq_schema", "internal_links", "affiliate_rel", "meta_trim", "internal_redirect",
                                     "internal_404", "duplicate_draft", "content_tier_a", "content_revert",
                                     "seo_title", "seo_description")
    assert "answer_box" not in fixer.NON_SUBSTANTIVE


def test_affiliate_rel_passes_the_action_plan_validator():
    jobs = [{"url": "https://example.com/a/", "fix": "affiliate_rel"}]
    actions = fixer.action_plan(SimpleNamespace(day=DAY), SITE, jobs)
    assert actions[0]["action_type"] == "affiliate-link-change" and "spam-policies#link-spam" in actions[0]["evidence"]
    assert fixer.validate_plan(actions)["status"] == "ready"


# ---------------- config ----------------

def test_portfolio_defaults_in_sites_yaml():
    cfg = load(ROOT / "sites.yaml")
    # content_tier_a: no-new-fact content edits, owner decision 2026-12-08 (WordPress sites only: tier_a.enabled)
    assert cfg.auto_fix == ["internal_links", "affiliate_rel", "content_tier_a", "demand_draft"] and "faq_schema" not in cfg.auto_fix
    assert cfg.non_substantive_daily_cap == 5
    assert all(s.comparisons_used == [] and cfg.daily_cap_for(s) == 5 for s in cfg.sites)


def test_new_keys_are_validated(tmp_path):
    assert Config(sites=[]).daily_cap_for(Site(domain="a.com", non_substantive_daily_cap=0)) == 0
    assert Site(domain="a.com", comparisons_used=[" Monstera soil ", "Grow light X"]).comparisons_used == ["Monstera soil", "Grow light X"]
    assert Site(domain="a.com", comparisons_used=None).comparisons_used == []
    for bad in (-1, "5", True, 2.5):
        with pytest.raises(ValueError, match="non_substantive_daily_cap"):
            Site(domain="a.com", non_substantive_daily_cap=bad)
    for bad in ("Monstera", [""], [3]):
        with pytest.raises(ValueError, match="comparisons_used"):
            Site(domain="a.com", comparisons_used=bad)
    f = tmp_path / "sites.yaml"
    f.write_text("non_substantive_daily_cap: -2\nsites:\n  - domain: a.com\n", encoding="utf-8")
    with pytest.raises(ValueError, match="non_substantive_daily_cap"):
        load(f)
    f.write_text("sites:\n  - domain: a.com\n    non_substantive_daily_cap: 2\n    comparisons_used: [Tool A]\n", encoding="utf-8")
    cfg = load(f)
    assert cfg.non_substantive_daily_cap == 5 and cfg.daily_cap_for(cfg.sites[0]) == 2 and cfg.sites[0].comparisons_used == ["Tool A"]


# ---------------- the mu-plugin ----------------

def _php_code_only(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", "''", text)


def test_the_helper_plugin_does_what_the_contract_says_and_nothing_else():
    php = (ROOT / "infra" / "wordpress" / "aeo-engine-helper.php").read_text(encoding="utf-8")
    assert php.startswith("<?php") and "defined('ABSPATH') || exit;" in php
    assert "register_rest_route('aeo/v1', '/ping'" in php and "current_user_can('edit_posts')" in php
    assert "'features'   => array('keep_modified', 'seo_meta', 'robots', 'redirects')" in php and "'yoast'" in php and "'rankmath'" in php
    assert "rest_pre_insert_{$aeo_engine_type}" in php and "get_param('aeo_keep_modified')" in php
    assert "current_user_can('edit_post', $prepared->ID)" in php and "add_filter('wp_insert_post_data'" in php
    assert "post_modified_gmt" in php
    for key in ("_yoast_wpseo_title", "_yoast_wpseo_metadesc", "rank_math_title", "rank_math_description",
                "_yoast_wpseo_meta-robots-noindex", "rank_math_robots"):
        assert f"'{key}'" in php
    # the SEO plugin's own sanitizer stays in charge; otherwise one that keeps %%template%% variables (no octet step)
    uncommented = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", php, flags=re.S))
    assert "sanitize_text_field" not in uncommented and "has_filter(\"sanitize_post_meta_{$key}\")" in php
    assert "current_user_can('edit_post', $post_id)" in php
    code = _php_code_only(php)
    for o, c in ("{}", "()", "[]"):
        assert code.count(o) == code.count(c), f"unbalanced {o}{c}"
    # nothing else: one option (the redirect map, version 4), no tables, cron, remote calls, output or file writes
    assert uncommented.count("update_option(") == 2 and uncommented.count("update_option('aeo_engine_redirects', $map, false)") == 2
    for forbidden in ("add_option", "delete_option", "$wpdb", "wp_schedule", "wp_remote_", "echo ", "file_put_contents", "eval("):
        assert forbidden not in code


# ---------------- infra/install_helper.py ----------------

def _installer():
    spec = importlib.util.spec_from_file_location("install_helper", ROOT / "infra" / "install_helper.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HELPER_V = int(re.search(r"define\('AEO_ENGINE_HELPER_VERSION',\s*(\d+)\)",
                         (ROOT / "infra" / "wordpress" / "aeo-engine-helper.php").read_text(encoding="utf-8")).group(1))


class SiteSession:
    """A WordPress site with (or without) Code Snippets: snippets activate, and an active helper answers the ping.
    Like Code Snippets 4.1, /activate and /deactivate answer 200 with an empty body ({})."""

    def __init__(self, snippets_status=200, snippets=None, ping_after=200, present=False, version=HELPER_V):
        self.snippets_status, self.snippets, self.ping_after, self.present = snippets_status, snippets or [], ping_after, present
        self.version, self.posts, self.auth = version, [], None

    def _active(self):
        return self.present or any(s.get("active") for s in self.snippets)

    def get(self, url, params=None, timeout=None):
        if url.endswith("/aeo/v1/ping"):
            if self._active():
                if self.ping_after != 200:
                    return Resp(self.ping_after, {"code": "internal_server_error"})
                return Resp(200, {"version": self.version, "features": ["keep_modified", "seo_meta", "robots", "redirects"],
                                  "seo_plugin": "yoast"})
            return Resp(404, {"code": "rest_no_route"})
        if url.endswith("/code-snippets/v1/snippets"):
            return Resp(self.snippets_status, self.snippets if self.snippets_status == 200 else {"code": "rest_forbidden"})
        return Resp(404, {"code": "rest_no_route"})

    def post(self, url, json=None, timeout=None):
        self.posts.append((url.split("/wp-json/")[1], json))
        m = re.search(r"/snippets(?:/(\d+))?(?:/(activate|deactivate))?$", url)
        sid, verb = m.group(1), m.group(2)
        if sid is None:
            self.snippets.append({"id": 11, **json})
            return Resp(200, self.snippets[-1])
        snip = next(s for s in self.snippets if str(s["id"]) == sid)
        if verb:
            snip["active"] = verb == "activate"
            return Resp(200, {})          # rest_ensure_response() of a Snippet object, which does not serialize
        snip.update(json)
        return Resp(200, snip)


def test_installer_creates_activates_and_verifies_a_snippet():
    ih = _installer()
    code = ih.snippet_code()
    assert not code.lstrip().startswith("<?php") and "AEO_ENGINE_HELPER_VERSION" in code
    s, said = SiteSession(), []
    assert ih.install_site("example.com", s, code, say=said.append) == "installed"
    assert [p[0] for p in s.posts] == ["code-snippets/v1/snippets", "code-snippets/v1/snippets/11/activate"]
    created = s.posts[0][1]
    assert created["name"] == "AEO engine helper" and created["scope"] == "global" and created["active"] is False and created["code"] == code
    assert "installed as Code Snippets snippet 11" in said[-1]


def test_installer_leaves_a_working_helper_alone_and_dry_runs_change_nothing():
    ih = _installer()
    present = SiteSession(present=True)
    assert ih.install_site("example.com", present, "code", say=lambda m: None) == "present" and present.posts == []
    dry, said = SiteSession(), []
    assert ih.install_site("example.com", dry, "code", dry_run=True, say=said.append) == "would install" and dry.posts == []
    assert "would create and activate" in said[0]


@pytest.mark.parametrize("status,why", [(404, "not installed"), (403, "Administrators only"), (401, "rejected")])
def test_installer_prints_the_manual_steps_without_code_snippets(status, why):
    ih = _installer()
    s, said = SiteSession(snippets_status=status), []
    assert ih.install_site("example.com", s, "code", say=said.append) == "manual" and s.posts == []
    assert why in said[0] and "wp-content/mu-plugins/" in said[1] and "infra/wordpress/aeo-engine-helper.php" in said[1]


def test_installer_switches_the_snippet_off_when_the_site_errors_after_activation():
    ih = _installer()
    s, said = SiteSession(ping_after=500), []
    assert ih.install_site("example.com", s, "code", say=said.append) == "failed"
    assert s.posts[-1][0] == "code-snippets/v1/snippets/11/deactivate" and not s.snippets[0]["active"]
    assert "switched off again" in said[0]


def test_installer_updates_an_old_snippet_switched_off_first():
    ih = _installer()
    old = {"id": 5, "name": "AEO engine helper", "code": "old code", "active": True, "scope": "global"}
    s = SiteSession(snippets=[old], ping_after=200)
    s.present = False
    s.ping_after = 200

    # the old code is active but answers nothing: the ping only works once the new code is in
    def get(url, params=None, timeout=None, _get=s.get):
        if url.endswith("/aeo/v1/ping") and old["code"] == "old code":
            return Resp(404, {"code": "rest_no_route"})
        return _get(url, timeout=timeout)
    s.get = get
    assert ih.install_site("example.com", s, "new code", say=lambda m: None) == "installed"
    assert [p[0] for p in s.posts] == ["code-snippets/v1/snippets/5/deactivate", "code-snippets/v1/snippets/5",
                                       "code-snippets/v1/snippets/5/activate"]
    assert old["code"] == "new code" and old["active"] is True


def test_installer_main_reads_the_logins_file_and_never_prints_a_secret(tmp_path, monkeypatch, capsys):
    ih = _installer()
    for k in [k for k in __import__("os").environ if k.startswith("WP_AUTH_")]:
        monkeypatch.delenv(k)
    f = tmp_path / "logins.tsv"
    f.write_text("Website\tUsername\twp-admin password\tRest API\n"
                 "https://frenchyfab.com\towner\tADMINSECRET99\tabcd efgh ijkl mnop qrst uvwx\n", encoding="utf-8")
    sessions = {}

    def session_for(auth):
        sessions["auth"] = auth
        return SiteSession(snippets_status=404)
    monkeypatch.setattr(ih, "session_for", session_for)
    assert ih.main(["--wordpress-file", str(f), "--site", "frenchyfab.com"]) == 1      # manual steps needed
    out = capsys.readouterr().out
    assert sessions["auth"] == ("owner", "abcd efgh ijkl mnop qrst uvwx")
    assert "ADMINSECRET99" not in out and "abcd efgh" not in out and "frenchyfab.com" in out and "mu-plugins" in out
    assert ih.main(["--site", "frenchyfab.com", "--dry-run"]) == 1                     # no file, no variable: no login
    assert "no login" in capsys.readouterr().out
    assert ih.main(["--site", "not-ours.com"]) == 2


def test_every_helper_ping_uses_a_new_url():
    """LiteSpeed Cache served a stored guest 404 for the bare ping URL to logged-in requests (gearuptogrow.com,
    2026-12-01); a one-off query parameter always reaches WordPress."""
    from aeo import wp as wpmod
    ih = _installer()
    seen = []

    class S:
        def get(self, url, params=None, timeout=None):
            seen.append(params)
            return Resp(401, {"code": "rest_forbidden"})
    ih.ping(S(), "example.com")
    ih.ping(S(), "example.com")
    w = wpmod.WordPress.__new__(wpmod.WordPress)
    w.session, w.root, w._helper = S(), "https://example.com/wp-json", None
    w.helper()
    assert len(seen) == 3 and all(p and p.get("aeo_nc") for p in seen) and len({p["aeo_nc"] for p in seen}) == 3


class InspectSession:
    """A site whose helper snippet is active but whose aeo/v1 route never loads."""

    def __init__(self):
        self.gets, self.posts = [], []

    def get(self, url, params=None, timeout=None):
        self.gets.append(url)
        if url.endswith("/aeo/v1/ping"):
            return Resp(404, {"code": "rest_no_route"})
        if url.endswith("/wp-json/"):
            return Resp(200, {"namespaces": ["wp/v2", "code-snippets/v1", "other/v1"]})
        if url.endswith("/wp/v2/plugins"):
            return Resp(200, [{"name": "Code Snippets", "version": "4.1.0"}, {"name": "Some REST Restrictor", "version": "9.9"},
                              {"name": "Gallery"}])
        if url.endswith("/code-snippets/v1/snippets"):
            return Resp(200, [
                {"id": 5, "name": "Other", "active": True, "scope": "global", "priority": 10,
                 "code": "add_action('rest_api_init', function () { register_rest_route('other/v1', '/x', []); });"},
                {"id": 565, "name": "AEO engine helper", "active": True, "scope": "global", "priority": 10,
                 "code": "register_rest_route('aeo/v1', '/ping', array());"},
                {"id": 7, "name": "Off", "active": False, "code": "secret"}])
        return Resp(404, {"code": "rest_no_route"})

    def post(self, *a, **k):
        raise AssertionError("inspect must never write")


def test_inspect_reports_routes_plugins_and_snippets_without_code_or_versions():
    ih = _installer()
    said = []
    assert ih.inspect_site("example.com", InspectSession(), say=said.append) == "inspected"
    text = "\n".join(said)
    assert "ping HTTP 404" in text and "aeo/v1 missing" in text
    assert "Some REST Restrictor" in text and "Gallery" not in text and "4.1.0" not in text and "9.9" not in text
    assert "565 'AEO engine helper'" in text and "routes: aeo/v1 missing" in text and "routes: other/v1 loads" in text
    assert "register_rest_route" not in text and "secret" not in text and "'Off'" not in text


class FrontSession:
    """Two front-end snippets print an HTML id; only one of them shows on the public pages."""

    def get(self, url, params=None, timeout=None):
        if url.endswith("/wp/v2/posts"):
            return Resp(200, [{"link": "https://example.com/post/"}])
        if url in ("https://example.com/", "https://example.com/post/"):
            return Resp(200, text='<html><style id="shown-snippet-css">x</style></html>')
        return Resp(404, {"code": "rest_no_route"})


def test_front_end_check_counts_snippets_that_show_and_never_prints_their_ids():
    ih = _installer()
    snips = [{"id": 1, "scope": "front-end", "code": "echo '<style id=\"shown-snippet-css\">';"},
             {"id": 2, "scope": "global", "code": "echo '<div id=\"never-on-the-page\">';"},
             {"id": 3, "scope": "admin", "code": "echo '<p id=\"admin-only-thing\">';"}]
    line = ih.front_end_markers(FrontSession(), "example.com", snips)
    assert line.endswith("1 of 2 snippets that print an HTML id show on the home page or newest post")
    assert "shown-snippet-css" not in line and "never-on-the-page" not in line


class PluginSession:
    """WordPress's plugins endpoint: Code Snippets missing (or inactive); the REST API breaks after activation if asked."""

    def __init__(self, state="missing", breaks=False):
        self.state, self.breaks, self.posts = state, breaks, []

    def get(self, url, params=None, timeout=None):
        if url.endswith("/plugins/code-snippets/code-snippets"):
            return Resp(404, {"code": "rest_plugin_not_found"}) if self.state == "missing" else Resp(200, {"status": self.state})
        if self.breaks and self.state == "active":
            return Resp(500, {"code": "fatal"})
        return Resp(200, [])

    def post(self, url, json=None, timeout=None):
        self.posts.append((url.rsplit("/wp-json/", 1)[1], json))
        self.state = json.get("status", self.state)
        return Resp(201, {"status": self.state})


def test_code_snippets_is_installed_from_wordpress_org_and_activated():
    ih = _installer()
    s, said = PluginSession(), []
    assert ih.ensure_code_snippets("example.com", s, say=said.append) is True
    assert s.posts == [("wp/v2/plugins", {"slug": "code-snippets", "status": "active"})]
    assert any("installed and activated" in m for m in said) and "no other snippet is active" in said[-1]


def test_an_inactive_code_snippets_is_switched_on_and_an_active_one_left_alone():
    ih = _installer()
    s = PluginSession("inactive")
    assert ih.ensure_code_snippets("example.com", s, say=lambda m: None) is True
    assert s.posts == [("wp/v2/plugins/code-snippets/code-snippets", {"status": "active"})]
    on = PluginSession("active")
    assert ih.ensure_code_snippets("example.com", on, say=lambda m: None) is True and on.posts == []


def test_code_snippets_is_switched_off_again_when_the_rest_api_breaks():
    ih = _installer()
    s, said = PluginSession(breaks=True), []
    assert ih.ensure_code_snippets("example.com", s, say=said.append) is False
    assert s.posts[-1] == ("wp/v2/plugins/code-snippets/code-snippets", {"status": "inactive"})
    assert "switched it off again" in said[-1]


class ProbeSession:
    """Code Snippets' REST API; `runs` decides whether a request runs (and so switches off) a single-use snippet."""

    def __init__(self, runs):
        self.runs, self.snips, self.deleted = runs, {1: {"id": 1, "name": "Other", "active": True}}, []

    def get(self, url, params=None, timeout=None):
        if url.endswith("/aeo/v1/ping"):
            return Resp(404, {"code": "rest_no_route"})
        if url.endswith("/code-snippets/v1/snippets"):
            return Resp(200, list(self.snips.values()))
        if "/code-snippets/v1/snippets/" in url:
            return Resp(200, self.snips[int(url.rsplit("/", 1)[1])])
        if url.endswith("/wp-json/") and self.runs:
            for sn in self.snips.values():
                if sn.get("scope") == "single-use" and sn["active"]:
                    sn["active"] = False
        return Resp(200, {})

    def post(self, url, json=None, timeout=None):
        if url.endswith("/activate"):
            self.snips[int(url.split("/")[-2])]["active"] = True
            return Resp(200, {})
        sid = max(self.snips) + 1
        self.snips[sid] = {"id": sid, **json}
        return Resp(201, self.snips[sid])

    def delete(self, url, timeout=None):
        self.deleted.append(int(url.rsplit("/", 1)[1]))
        self.snips.pop(self.deleted[-1], None)
        return Resp(200, {})


@pytest.mark.parametrize("runs", [True, False])
def test_probe_tells_whether_code_snippets_runs_anything_and_always_removes_itself(runs):
    ih = _installer()
    s, said = ProbeSession(runs), []
    assert ih.probe_site("example.com", s, say=said.append) == "probed"
    assert s.deleted == [2] and list(s.snips) == [1]          # the probe is gone, the owner's snippet untouched
    assert ("runs snippets (the empty one-time probe ran)" in said[-1]) is runs
    assert ("runs no snippets here" in said[-1] and "none of the 1 active snippets run") if not runs else True


def test_isolate_switches_off_every_other_active_snippet_after_listing_them(tmp_path, monkeypatch):
    ih = _installer()
    monkeypatch.setattr(ih, "record_path", lambda d: tmp_path / f"{d}.json")
    s = SiteSession(snippets=[{"id": 1, "name": "Old title layer", "active": True, "scope": "global", "priority": 1},
                              {"id": 2, "name": "Already off", "active": False},
                              {"id": 165, "name": "AEO engine helper", "active": True}])
    said = []
    assert ih.isolate_helper("example.com", s, "2026-12-01", say=said.append) == "isolated"
    assert [p[0] for p in s.posts] == ["code-snippets/v1/snippets/1/deactivate"]
    rec = json.loads((tmp_path / "example.com.json").read_text(encoding="utf-8"))
    assert [(x["id"], x["name"], x["switched_off"]) for x in rec["snippets"]] == [(1, "Old title layer", "2026-12-01")]
    assert s.snippets[2]["active"] is True and "switched off 1 of 1" in said[-1] and "helper answers" in said[-1]
    monkeypatch.setattr(ih, "rest_ok", lambda sess, d: True)
    assert ih.reactivate("example.com", s, ["1"], say=said.append) == "reactivated" and s.snippets[0]["active"] is True


def test_isolate_and_reactivate_need_exactly_one_site():
    ih = _installer()
    assert ih.main(["--isolate"]) == 2
    assert ih.main(["--reactivate", "1", "--site", "a.com", "--site", "b.com"]) == 2


class DormantSession(PluginSession):
    """Code Snippets was switched off with snippets still flagged active: activating the plugin starts them."""

    def __init__(self, stuck=False):
        super().__init__("inactive")
        self.stuck = stuck
        self.snips = [{"id": 5, "name": "Old title layer", "active": True}, {"id": 6, "name": "Off", "active": False}]

    def get(self, url, params=None, timeout=None):
        if url.endswith("/code-snippets/v1/snippets"):
            return Resp(200, [dict(x) for x in self.snips])
        return super().get(url, params, timeout)

    def post(self, url, json=None, timeout=None):
        if url.endswith("/deactivate"):
            self.posts.append((url.rsplit("/wp-json/", 1)[1], None))
            if not self.stuck:
                next(x for x in self.snips if url.endswith(f"/{x['id']}/deactivate"))["active"] = False
            return Resp(200, {})
        return super().post(url, json, timeout)


def test_activating_code_snippets_switches_off_snippets_stored_as_active(tmp_path, monkeypatch):
    ih = _installer()
    monkeypatch.setattr(ih, "record_path", lambda d: tmp_path / f"{d}.json")
    s, said = DormantSession(), []
    assert ih.ensure_code_snippets("example.com", s, say=said.append) is True
    assert ("code-snippets/v1/snippets/5/deactivate", None) in s.posts and s.state == "active"
    assert "switched off 1 of 1" in said[-1]
    assert [x["id"] for x in json.loads((tmp_path / "example.com.json").read_text(encoding="utf-8"))["snippets"]] == [5]
    stuck = DormantSession(stuck=True)
    assert ih.ensure_code_snippets("example.com", stuck, say=said.append) is False
    assert stuck.state == "inactive" and "Code Snippets switched off again" in said[-1]
