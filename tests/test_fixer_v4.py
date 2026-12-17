"""Engine v4 fixer stream: cache-bypassing re-checks (and the one-off upgrade of older saves), no post listing when the
daily cap leaves nothing to save, duplicate permalinks, meta_trim, internal_redirect, owner-typed SEO meta
(decision seo_meta) and backup pruning. No network: WordPress and every fetch are faked."""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from aeo import control, store
from aeo.config import Config, Site, norm_url
from aeo.http import Fetched
from aeo.modules import fixer, seo_meta, updates

DAY = date(2026, 12, 4)
SITE = Site(domain="example.com", name="Example", wordpress=True)
LONG = ("Learn how often to water a snake plant in winter and summer. Signs of overwatering, the soil to use, "
        "and when to repot, from five years of growing them indoors at home.")


class Clock:
    def __init__(self):
        self.now, self.slept = 1000.0, []

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.slept.append(s)
        self.now += s


class FakeWP:
    """Posts by id; SEO fields per post id; records every save and listing."""

    def __init__(self, posts, features=("keep_modified", "seo_meta"), meta=None):
        self.posts, self.features, self.meta = posts, frozenset(features), meta or {}
        self.saved, self.meta_saved, self.listed = [], [], 0
        self.last_modified = None

    def helper_features(self):
        return self.features

    def all_posts(self):
        self.listed += 1
        yield from (dict(p) for p in self.posts)

    def find(self, url):
        return next((dict(p) for p in self.posts if norm_url(p["link"]) == norm_url(url)), None)

    def get(self, kind, post_id):
        return next((dict(p) for p in self.posts if p["id"] == post_id and p["kind"] == kind), None)

    def save(self, kind, post_id, content, keep_modified=False):
        self.saved.append((post_id, keep_modified))
        for p in self.posts:
            if p["id"] == post_id:
                p["raw"] = content
        self.last_modified = "2026-07-01T10:00:00" if keep_modified and "keep_modified" in self.features else "2026-12-04T09:00:00"
        return content

    def get_seo_meta(self, kind, post_id):
        return dict(self.meta[post_id]) if post_id in self.meta and "seo_meta" in self.features else None

    def set_seo_meta(self, kind, post_id, title=None, description=None, keep_modified=True):
        if "seo_meta" not in self.features:
            return False
        self.meta_saved.append((post_id, title, description, keep_modified))
        cur = self.meta.setdefault(post_id, {"title": "", "description": ""})
        if title is not None:
            cur["title"] = title
        if description is not None:
            cur["description"] = description
        self.last_modified = "2026-07-01T10:00:00" if keep_modified and "keep_modified" in self.features else "2026-12-04T09:00:00"
        return True


def _post(i, path, raw):
    return {"kind": "posts", "id": i, "link": f"https://example.com/{path}/", "modified": "2026-07-01T10:00:00", "raw": raw}


def _ctx(cap=5, auto_fix=("meta_trim",)):
    return SimpleNamespace(cfg=Config(sites=[SITE], auto_fix=list(auto_fix), non_substantive_daily_cap=cap),
                           day=DAY, log=lambda *a: None, owner="owner")


def _setup(tmp_path, monkeypatch, wp, live):
    """live: url (without the cache-busting parameter) -> Fetched or text. Returns the list of fetched URLs."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(fixer, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(fixer, "validate_plan", lambda actions: {"status": "ready"})
    monkeypatch.setattr(fixer, "time", Clock())
    monkeypatch.setattr(fixer, "WordPress", lambda domain: wp)
    seen = []

    def fetch(url, ua, follow=True, **kw):
        seen.append(url)
        got = live(url.split("?aeo_nc=")[0].split("&aeo_nc=")[0])
        got = got if isinstance(got, Fetched) else Fetched(url=url, status=200, final_url=url, text=got)
        if not follow and got.redirects:      # the first hop only, as http.fetch(follow=False) answers it
            seen.pop()
            return Fetched(url=url, status=301, final_url=url, headers={"location": got.final_url})
        return got
    monkeypatch.setattr(fixer, "fetch_as", fetch)
    monkeypatch.setattr(seo_meta, "fetch_as", fetch)
    monkeypatch.setattr("aeo.searchdata.load", lambda d: SimpleNamespace(index={}, page_value=lambda u: 0.0))
    return seen


def page(title="", desc="", body=""):
    return (f'<html><head><title>{title}</title><meta name="description" content="{desc}">'
            f'</head><body><main>{body}</main></body></html>')


# ---------------- 1. re-checks past page caches ----------------

def test_busted_adds_a_one_off_parameter_and_keeps_an_existing_query():
    a, b = fixer.busted("https://example.com/p/#x"), fixer.busted("https://example.com/p/?a=1")
    assert a.startswith("https://example.com/p/?aeo_nc=") and "#" not in a
    assert b.startswith("https://example.com/p/?a=1&aeo_nc=") and a != fixer.busted("https://example.com/p/")


def test_recheck_fetches_past_page_caches_without_a_long_wait(tmp_path, monkeypatch):
    wp = FakeWP([_post(1, "p1", '<p><a href="https://amzn.to/1">x</a></p>')])
    seen = _setup(tmp_path, monkeypatch, wp, lambda u: wp.posts[0]["raw"])
    store.write_json(store.data("audit", "example.com.json"), {"example.com/p1": {"url": "https://example.com/p1/", "demand": 1,
                                                                                  "issues": [], "affiliate_unsponsored": 1, "checked": str(DAY)}})
    out = fixer.run(_ctx(auto_fix=("affiliate_rel",)), SITE, apply=True)
    rec = out["log"][0]
    assert rec["result"] == "live" and "confirmed on a cache-bypassing fetch" in rec["detail"]
    assert all(parse_qs(urlsplit(u).query).get("aeo_nc") for u in seen)
    assert sum(fixer.time.slept) <= 5 + 2.0


def test_older_saves_are_checked_again_once_at_most_30_per_site(tmp_path, monkeypatch):
    target = "https://example.com/target/"
    linked = page(body=f'<p>See <a href="{target}">it</a>.</p>')
    seen = _setup(tmp_path, monkeypatch, FakeWP([]), lambda u: linked if "/new-" in u else page(body="<p>old</p>"))
    rows = [{"date": "2026-12-02", "url": f"https://example.com/new-{i}/", "target": target, "fix": "internal_links",
             "result": "saved", "detail": "d"} for i in range(35)]
    rows += [{"date": "2026-12-02", "url": "https://example.com/gone/", "target": target, "fix": "internal_links", "result": "saved", "detail": "d"},
             {"date": str(DAY), "url": "https://example.com/new-today/", "target": target, "fix": "internal_links", "result": "saved", "detail": "d"},
             {"date": "2026-12-02", "url": "https://example.com/new-u/", "fix": "refresh", "result": "saved", "detail": "d"}]
    store.write_json(store.data("fixes", "example.com.json"), rows)
    got = fixer.recheck_stored(SITE, DAY)
    assert got == {"rechecked": 30, "live": 29} and len(seen) == 30        # newest first: "gone" is among them, unchanged
    hist = store.read_json(store.data("fixes", "example.com.json"))
    gone = next(r for r in hist if r["url"] == "https://example.com/gone/")
    assert gone["result"] == "saved" and "not confirmed on a cache-bypassing fetch" in gone["detail"]
    assert next(r for r in hist if r["url"].endswith("/new-today/"))["result"] == "saved"     # today's: the run's own check
    assert next(r for r in hist if r["fix"] == "refresh")["result"] == "saved"
    seen.clear()
    assert fixer.recheck_stored(SITE, DAY) == {"rechecked": 6, "live": 6} and len(seen) == 6
    assert fixer.recheck_stored(SITE, DAY) == {"rechecked": 0, "live": 0}                 # one look per record a day
    # v14 (C24.K): the next day the ones still saved are looked at again, for 14 days after the save
    seen.clear()
    assert fixer.recheck_stored(SITE, DAY + timedelta(days=1))["rechecked"] == 2 and len(seen) == 2   # "gone", yesterday's save
    assert fixer.recheck_stored(SITE, date(2026, 12, 17))["rechecked"] == 0     # 15 days after the save: no more


# ---------------- 2. no post listing when nothing can be saved ----------------

def test_the_post_listing_is_skipped_when_the_daily_cap_leaves_no_save(tmp_path, monkeypatch):
    wp = FakeWP([_post(1, "a", "<p>Snake plant care.</p>"), _post(2, "b", "<p>b</p>")], features=())
    _setup(tmp_path, monkeypatch, wp, lambda u: "")
    store.write_json(store.data("links", "example.com.json"), {"suggestions": [
        {"target": "https://example.com/b/", "anchors": ["snake plant care"], "sources": [{"url": "https://example.com/a/"}]}]})
    store.write_json(store.data("fixes", "example.com.json"), [
        {"date": str(DAY), "url": "https://example.com/x/", "fix": "faq_schema", "result": "live"}])
    out = fixer.run(_ctx(cap=1, auto_fix=("internal_links",)), SITE, apply=True)
    assert wp.listed == 0 and out["listing"] == "skipped: daily cap reached"
    assert [r["result"] for r in out["log"]] == ["deferred"] and wp.saved == []
    out = fixer.run(_ctx(cap=2, auto_fix=("internal_links",)), SITE, apply=True)
    # v25 (C36.E): without the helper a new link would move a date: it waits, nothing is listed or saved
    assert wp.listed == 0 and wp.saved == [] and "no AEO helper" in out["log"][0]["detail"]
    wp.features = frozenset({"keep_modified"})
    out = fixer.run(_ctx(cap=2, auto_fix=("internal_links",)), SITE, apply=True)      # with the helper: the listing runs
    assert wp.listed == 1 and wp.saved == [(1, True)]


# ---------------- 3. duplicate permalinks ----------------

def test_duplicate_permalinks_are_recorded_and_the_owner_is_asked_to_trash_the_unserved_copy(tmp_path, monkeypatch):
    dup = "https://example.com/same/"
    posts = [_post(7, "same", "<p>new copy</p>"), _post(5, "same", "<p>old copy</p>"), _post(9, "c", "<p>Snake plant care.</p>"),
             _post(3, "target", "<p>t</p>")]

    class WP(FakeWP):
        def find(self, url):
            return dict(posts[0]) if norm_url(url) == norm_url(dup) else super().find(url)
    wp = WP(posts)
    _setup(tmp_path, monkeypatch, wp, lambda u: page(body=wp.find(u)["raw"] if wp.find(u) else ""))
    store.write_json(store.data("links", "example.com.json"), {"suggestions": [
        {"target": "https://example.com/target/", "anchors": ["snake plant care"], "sources": [{"url": "https://example.com/c/"}]}]})
    fixer.run(_ctx(auto_fix=("internal_links",)), SITE, apply=True)
    rec = store.read_json(store.data("fixes", "example.com-duplicates.json"))
    assert rec == {"checked": str(DAY), "duplicates": [{"url": dup, "post_ids": [7, 5], "kinds": {"7": "posts", "5": "posts"}, "served_id": 7}]}
    acts = [a for a in store.open_actions("example.com") if a["key"] == "duplicate-permalinks-example.com"]
    assert len(acts) == 1 and "move the unserved copy to trash (post 5)" in acts[0]["action"] and acts[0]["owner"] == "owner"
    assert isinstance(store.read_json(store.data("fixes", "example.com.json")), list)        # the fix log keeps its shape
    posts.pop(1)                                                                             # the owner trashed post 5
    fixer.duplicates_found(_ctx(), SITE, [])
    assert not [a for a in store.open_actions("example.com") if a["key"] == "duplicate-permalinks-example.com"]


# ---------------- 4. meta_trim ----------------

SHORT = "Learn how often to water a snake plant in winter and summer. Signs of overwatering, the soil to use, and when to repot."


def test_trim_cuts_at_the_last_sentence_or_clause_end_and_adds_no_words():
    assert fixer.trim_description(LONG) == SHORT                       # the clause end at 116 beats the sentence end at 60
    lst = ("Snake plant watering explained for beginners and experts alike, with the soil, the pot, the light, the season, "
           "the temperature and the humidity that keep it growing for years")
    assert fixer.trim_description(lst) is None                        # list commas are no clause ends
    cactus = ("Learn what people usually mean by spider cactus plant, how to identify this cactus more accurately, and what "
              "light, watering, and soil keep it healthy indoors through the year.")
    assert fixer.trim_description(cactus) is None                      # never "…and what light, watering." (seen live)
    dry = ("Learn how to water a snake plant in winter when the light is low and the air is dry, and how to spot root rot "
           "before it spreads through the pot and kills the plant for good")
    assert fixer.trim_description(dry) == "Learn how to water a snake plant in winter when the light is low and the air is dry."
    colon = "Snake plant care for beginners in small apartments, dorm rooms and dark offices: " + "water rarely and give it light " * 4
    assert fixer.trim_description(colon) == "Snake plant care for beginners in small apartments, dorm rooms and dark offices."
    about = ("Learn who runs Mice Gone Guide, how our guides are reviewed against CDC and university IPM standards, when to call "
             "a professional, and how affiliate links are disclosed.")
    assert fixer.trim_description(about) is None                       # a list of wh-items is not cut (seen live)
    abbr = ("A guide for winter care of snake plants that covers watering and light in every room of the house all year round "
            "with tips e.g. from growers who know them well and more")
    assert fixer.trim_description(abbr) is None                       # "e.g." is no sentence end; no clause end in range
    assert fixer.trim_description("Short one.") is None                 # not over 160 characters
    early = "Snake plants. " + "x" * 200                                 # the only end keeps fewer than 70 characters
    assert fixer.trim_description(early) is None
    for text in (LONG, dry, colon):
        got = fixer.trim_description(text)
        assert 70 <= len(got) <= 155 and (text.startswith(got) or text.startswith(got[:-1]))   # a cut, at most a full stop added


def test_meta_trim_saves_a_hand_set_description_through_the_helper(tmp_path, monkeypatch):
    wp = FakeWP([_post(4, "snake", "<p>x</p>")], meta={4: {"title": "", "description": LONG}})
    _setup(tmp_path, monkeypatch, wp, lambda u: page(desc=wp.meta[4]["description"]))
    store.write_json(store.data("audit", "example.com.json"), {"example.com/snake": {"url": "https://example.com/snake/", "demand": 3,
                                                                                     "issues": [], "meta_description": LONG}})
    out = fixer.run(_ctx(), SITE, apply=True)
    rec = out["log"][0]
    short = SHORT
    assert rec["fix"] == "meta_trim" and rec["result"] == "live" and rec["kept_modified"] is True
    assert wp.meta_saved == [(4, None, short, True)] and wp.saved == []                 # no post content saved
    assert rec["before"] == {"description": LONG} and rec["after"] == {"description": short}
    backup = json.loads(store.path(rec["backup"]).read_text(encoding="utf-8"))
    assert backup["seo_meta"]["description"] == LONG
    assert fixer.plan(_ctx(), SITE, ["meta_trim"]) == []                                 # never trimmed twice


def test_meta_trim_leaves_template_output_and_counts_against_the_cap_without_the_helper(tmp_path, monkeypatch):
    wp = FakeWP([_post(4, "snake", "<p>x</p>")], meta={4: {"title": "", "description": LONG}})
    _setup(tmp_path, monkeypatch, wp, lambda u: page(desc=LONG + " Extra words from a template."))
    row = {"example.com/snake": {"url": "https://example.com/snake/", "demand": 3, "issues": [], "meta_description": LONG}}
    store.write_json(store.data("audit", "example.com.json"), row)
    rec = fixer.run(_ctx(), SITE, apply=True)["log"][0]
    assert rec["result"] == "skipped" and "another description" in rec["detail"] and wp.meta_saved == []
    # no helper (seo_meta only, no keep_modified): the save moves the date and counts against the cap
    store.write_json(store.data("fixes", "example.com.json"), [])
    wp2 = FakeWP([_post(4, "snake", "<p>x</p>")], features=("seo_meta",), meta={4: {"title": "", "description": LONG}})
    _setup(tmp_path, monkeypatch, wp2, lambda u: page(desc=wp2.meta[4]["description"]))
    rec = fixer.run(_ctx(cap=1), SITE, apply=True)["log"][0]
    assert rec["result"] == "live" and rec["kept_modified"] is False and fixer.moved_today(SITE, DAY) == 1


# ---------------- 5. internal_redirect ----------------

OLD, NEW = "https://example.com/old-slug/", "https://example.com/new-slug/"


def _redirects(links):
    store.write_json(store.data("crawl", "example.com-redirects.json"), {"checked": "2026-12-03", "links": links})


def test_rewrite_changes_only_links_in_running_text_and_keeps_the_anchor():
    raw = (f'<p>Read <a href="/old-slug/#care" title="t">our care guide</a> first.</p>'
           f'<blockquote><p><a href="{OLD}">quoted</a></p></blockquote>'
           f'<table><tr><td><p><a href="{OLD}">cell</a></p></td></tr></table>'
           f'<div class="callout"><p><a href="{OLD}">callout</a></p></div>'
           f'<div class="aawp product-box"><p><a href="{OLD}">box</a></p></div>'
           f'<h2>Sources</h2><p><a href="{OLD}">reference</a></p>')
    new, n, counts = fixer.rewrite_redirects(raw, "https://example.com/post/", {fixer.exact_key(OLD): NEW})
    assert n == 1 and new.startswith(f'<p>Read <a href="{NEW}#care" title="t">our care guide</a> first.</p>')
    assert new.count(f'href="{OLD}"') == 5 and counts == {NEW: 1}


def test_redirect_findings_need_a_permanent_same_site_redirect_to_a_self_canonical_200(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    assert fixer.redirect_findings(SITE) == ({}, [], "")                    # the crawler has not written the file yet
    src = "https://example.com/a/"
    _redirects([{"source": src, "href": "/old-slug/", "status": 301, "location": NEW, "final_status": 200, "final_canonical_self": True},
                {"source": src, "href": "/temp/", "status": 302, "location": NEW, "final_status": 200, "final_canonical_self": True},
                {"source": src, "href": "/off/", "status": 301, "location": "https://other.com/x/", "final_status": 200, "final_canonical_self": True},
                {"source": src, "href": "/canon/", "status": 308, "location": NEW, "final_status": 200, "final_canonical_self": False},
                {"source": src, "href": "/dead/", "status": 404, "location": None, "final_status": None, "final_canonical_self": None}])
    eligible, broken, checked = fixer.redirect_findings(SITE)
    assert list(eligible) == [fixer.exact_key(OLD)] and eligible[fixer.exact_key(OLD)]["sources"] == [src]
    assert broken == [{"source": src, "href": "https://example.com/dead/", "status": 404}] and checked == "2026-12-03"


def test_internal_redirect_run_verifies_live_backs_up_and_finds_other_posts(tmp_path, monkeypatch):
    a = _post(1, "a", f'<p>See <a href="{OLD}">the new guide</a>.</p><p><a href="https://example.com/dead/">dead</a></p>')
    b = _post(2, "b", f'<p>Also <a href="/old-slug/">this</a>.</p>')
    c = _post(3, "new-slug", "<p>final</p>")
    wp = FakeWP([a, b, c])

    def live(u):
        if norm_url(u) == norm_url(OLD):
            return Fetched(url=u, status=200, final_url=NEW, redirects=1, text=f'<link rel="canonical" href="{NEW}">')
        p = wp.find(u)
        return page(body=p["raw"]) if p else Fetched(url=u, status=404)
    seen = _setup(tmp_path, monkeypatch, wp, live)
    _redirects([{"source": a["link"], "href": OLD, "status": 301, "location": NEW, "final_status": 200, "final_canonical_self": True},
                {"source": a["link"], "href": "https://example.com/dead/", "status": 404, "location": None, "final_status": None,
                 "final_canonical_self": None}])
    out = fixer.run(_ctx(auto_fix=("internal_redirect",)), SITE, apply=True)
    assert [(r["url"], r["result"]) for r in out["log"]] == [(a["link"], "live"), (b["link"], "live")]
    assert wp.posts[0]["raw"] == f'<p>See <a href="{NEW}">the new guide</a>.</p><p><a href="https://example.com/dead/">dead</a></p>'
    assert wp.posts[1]["raw"] == f'<p>Also <a href="{NEW}">this</a>.</p>' and wp.saved == [(1, True), (2, True)]
    assert fixer.read_backup(store.path("backups", "example.com", f"1-{DAY}-internal_redirect.html.gz")) == \
        f'<p>See <a href="{OLD}">the new guide</a>.</p><p><a href="https://example.com/dead/">dead</a></p>'
    assert out["broken_links"] == 1 and sum(1 for u in seen if norm_url(u) == norm_url(OLD)) == 1    # one live check per address
    assert fixer.plan(_ctx(auto_fix=("internal_redirect",)), SITE, ["internal_redirect"]) == []     # done until the next crawl


def test_a_redirect_that_no_longer_holds_live_is_not_followed(tmp_path, monkeypatch):
    a = _post(1, "a", f'<p>See <a href="{OLD}">guide</a>.</p>')
    wp = FakeWP([a])
    _setup(tmp_path, monkeypatch, wp, lambda u: Fetched(url=u, status=200, final_url=NEW, redirects=1,
                                                        text='<link rel="canonical" href="https://example.com/other/">'))
    _redirects([{"source": a["link"], "href": OLD, "status": 301, "location": NEW, "final_status": 200, "final_canonical_self": True}])
    out = fixer.run(_ctx(auto_fix=("internal_redirect",)), SITE, apply=True)
    assert out["log"] == [] and wp.saved == []         # no job: the pass names why in its stats
    assert "canonical is not itself" in out["links_checked"]["not_fixed"][OLD]


# ---------------- 6. owner-typed SEO meta ----------------

URL = "https://example.com/snake/"


def _seo_setup(tmp_path, monkeypatch, meta=None, shown=None):
    wp = FakeWP([_post(4, "snake", "<p>x</p>")], meta={4: dict(meta or {"title": "Old title", "description": "Old description."})})
    _setup(tmp_path, monkeypatch, wp, lambda u: page(title=shown[0], desc=shown[1]) if shown else
           page(title=wp.meta[4]["title"], desc=wp.meta[4]["description"]))
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, domain=None, skip=None: (False, ""))
    return wp, SimpleNamespace(cfg=Config(sites=[SITE]), day=DAY, log=lambda *a: None, owner="owner", deliver=False)


def test_seo_meta_limits_and_cli_parsing():
    assert seo_meta.check("x" * 61, None) == "title is 61 characters; the limit is 60"
    assert seo_meta.check(None, "y" * 156) == "description is 156 characters; the limit is 155"
    assert seo_meta.check(None, None) and seo_meta.check("a <b>", None) and seo_meta.check("x" * 60, "y" * 155) is None
    kind, target, decision, note = control.parse_cli(["seo_meta", URL, "title=Snake", "plant", "care", "description=How", "often."])
    assert (kind, target, decision) == ("seo_meta", URL, "set") and json.loads(note) == {"title": "Snake plant care", "description": "How often."}
    assert control.parse_cli(["seo_meta_revert", URL]) == ("seo_meta", URL, "revert", "")
    assert control.parse_cli(["refresh", "r-1", "approve"], "n") == ("refresh", "r-1", "approve", "n")
    with pytest.raises(ValueError, match="limit is 60"):
        control.parse_cli(["seo_meta", URL, "title=" + "x" * 61])
    with pytest.raises(ValueError):
        control.parse_cli(["seo_meta", URL, "junk", "title=x"])
    assert control.validate("seo_meta", "not a url", "set") and control.validate("seo_meta", URL, "set") is None


def test_seo_meta_writes_checks_live_records_and_closes_the_ctr_action(tmp_path, monkeypatch):
    wp, ctx = _seo_setup(tmp_path, monkeypatch)
    store.add_action("example.com", "Rewrite the title for 'snake plant'", "gsc:ctr_opportunity", "agent", link=URL, when=DAY, key="gsc ctr")
    store.add_action("example.com", "Other page", "gsc:ctr_opportunity", "agent", link="https://example.com/other/", when=DAY, key="gsc ctr2")
    d = control.record("seo_meta", URL, "set", note=json.dumps({"title": " Snake  plant care ", "description": "Water it every 2 weeks."}))
    assert json.loads(d["note"]) == {"title": "Snake plant care", "description": "Water it every 2 weeks."}
    rows = control.apply(ctx, ctx.cfg, log=lambda *a: None)
    assert rows[0]["result"].startswith("live:")
    assert wp.meta_saved == [(4, "Snake plant care", "Water it every 2 weeks.", True)] and wp.saved == []
    rec = store.read_json(store.data("fixes", "example.com.json"))[-1]
    assert rec["fix"] == "seo_meta" and rec["before"] == {"title": "Old title", "description": "Old description."}
    assert rec["after"] == {"title": "Snake plant care", "description": "Water it every 2 weeks."} and rec["kept_modified"] is True
    assert "confirmed on a cache-bypassing fetch" in rec["detail"] and store.path(rec["backup"]).exists()
    assert [a["link"] for a in store.open_actions("example.com")] == ["https://example.com/other/"]
    # revert restores the stored values, only the fields written
    control.record("seo_meta", URL, "revert")
    rows = control.apply(ctx, ctx.cfg, log=lambda *a: None)
    assert rows[0]["result"].startswith("live:") and wp.meta[4] == {"title": "Old title", "description": "Old description."}
    hist = store.read_json(store.data("fixes", "example.com.json"))
    assert hist[-1]["fix"] == "seo_meta_revert" and hist[-2]["reverted"] == str(DAY)
    assert seo_meta.revert(ctx, SITE, URL)["detail"] == "no seo_meta write on record for this URL to revert"


def test_seo_meta_waits_during_an_update_and_refuses_long_text(tmp_path, monkeypatch):
    wp, ctx = _seo_setup(tmp_path, monkeypatch)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, domain=None, skip=None: (True, "core update rolling out"))
    control.record("seo_meta", URL, "set", note=json.dumps({"title": "Snake plant care"}))
    assert control.apply(ctx, ctx.cfg, log=lambda *a: None) == [] and wp.meta_saved == [] and len(control.pending()) == 1
    with pytest.raises(ValueError, match="limit is 155"):
        control.record("seo_meta", URL, "set", note=json.dumps({"description": "y" * 156}))
    # a decision file written by hand with a long title is refused when applied, and nothing is written
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, domain=None, skip=None: (False, ""))
    store.write_json(store.path("control", "decisions", "d-hand.json"), {"id": "d-hand", "at": "2026-12-04T10:00:00Z", "by": "owner",
                     "kind": "seo_meta", "target": URL, "decision": "set", "note": json.dumps({"title": "x" * 70})})
    rows = {r["id"]: r for r in control.apply(ctx, ctx.cfg, log=lambda *a: None)}
    assert "limit is 60" in rows["d-hand"]["result"] and wp.meta_saved == [(4, "Snake plant care", None, True)]


def test_seo_meta_not_shown_live_is_saved_not_live(tmp_path, monkeypatch):
    wp, ctx = _seo_setup(tmp_path, monkeypatch, shown=("Old title", "Old description."))
    rec = seo_meta.set_meta(ctx, SITE, URL, "Snake plant care", None)
    assert rec["result"] == "saved" and "not visible on the live page yet" in rec["detail"]
    assert store.open_actions("example.com") == []


# ---------------- 7. backup pruning ----------------

def test_old_backups_are_pruned_unless_a_recent_record_names_them(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    old = str(DAY - timedelta(days=120))
    for name in (f"1-{old}-internal_links.html", f"2-{old}-unlink.html", f"3-{old}.html", f"4-{DAY}-faq_schema.html",
                 f"5-{old}-refresh.html", "notes.txt", f"6-{old}-seo_meta.json"):
        store.write_text(store.path("backups", "example.com", name), "x")
    store.write_json(store.data("fixes", "example.com.json"), [
        {"date": str(DAY - timedelta(days=10)), "fix": "unlink", "backup": f"backups/example.com/2-{old}-unlink.html"},
        {"date": old, "fix": "unlink", "backup": f"backups/example.com/1-{old}-internal_links.html"}])
    store.write_json(store.data("refresh", "example.com.json"), {"items": [
        {"id": "r-5", "result": {"date": old, "backup": f"backups/example.com/5-{old}-refresh.html"}, "events": [{"day": str(DAY - timedelta(days=3))}]}]})
    assert fixer.prune_backups("example.com", DAY) == 3
    left = sorted(p.name for p in store.path("backups", "example.com").iterdir())
    assert left == sorted([f"2-{old}-unlink.html", f"4-{DAY}-faq_schema.html", f"5-{old}-refresh.html", "notes.txt"])
    store.write_text(store.data("fixes", "example.com.json"), "{broken")
    store.write_text(store.path("backups", "example.com", f"7-{old}-x.html"), "x")
    assert fixer.prune_backups("example.com", DAY) == 0                 # an unreadable log: nothing is pruned


def test_trim_never_cuts_after_an_abbreviation_a_number_range_or_inside_brackets():
    base = "Pick the right size for your yard"
    assert fixer.trim_description(base + " with approx. 3 ft of hose and a timer. " + "x " * 60) is None or         not fixer.trim_description(base + " with approx. 3 ft of hose and a timer. " + "x " * 60).endswith("approx.")
    t = fixer.trim_description("Best misting fans (models from 2024 - 2026: tested on patios, decks and pergolas in hot "
                               "dry climates; we compare noise, coverage and water use for every budget and size of yard)")
    assert t is None or (t.count("(") == t.count(")"))
    t = fixer.trim_description("Water every 7 - 10 days in summer and less in winter when growth slows down for the "
                               "plant, which keeps roots healthy, avoids rot and saves you from the most common problem")
    assert t is None or not t.endswith("7.")


def test_a_redirect_to_the_homepage_or_a_non_post_is_never_hard_coded(tmp_path, monkeypatch):
    a = _post(1, "a", f'<p>See <a href="{OLD}">guide</a>.</p>')
    wp = FakeWP([a])
    home = "https://example.com/"
    _setup(tmp_path, monkeypatch, wp, lambda u: Fetched(url=u, status=200, final_url=home, redirects=1,
                                                        text=f'<link rel="canonical" href="{home}">'))
    _redirects([{"source": a["link"], "href": OLD, "status": 301, "location": home, "final_status": 200, "final_canonical_self": True}])
    out = fixer.run(_ctx(auto_fix=("internal_redirect",)), SITE, apply=True)
    assert out["log"] == [] and wp.saved == [] and "homepage" in out["links_checked"]["not_fixed"][OLD]


def test_seo_meta_write_that_raised_but_landed_is_recorded_not_lost(tmp_path, monkeypatch):
    class WP:
        meta = {"title": "Old", "description": "Old d."}
        def set_seo_meta(self, kind, pid, keep_modified=True, **v):
            self.meta.update(v)
            raise TimeoutError("read timed out")
        def get_seo_meta(self, kind, pid):
            return dict(self.meta)
        def helper_features(self):
            return frozenset({"keep_modified"})
    rec = {"url": "https://example.com/x/", "fix": "seo_meta", "after": {"title": "New"}}
    monkeypatch.setattr(seo_meta.fixer, "_kept", lambda keep, mod, wp: True)
    monkeypatch.setattr(seo_meta, "fetch_as", lambda u, ua: Fetched(url=u, status=200, final_url=u,
                                                                  text=page(title="New", desc="Old d.")))
    seo_meta._write(_ctx(), SITE, WP(), {"id": 4, "kind": "posts", "modified": "x"}, rec, {"title": "New"})
    assert rec["result"] != "error" and rec["post_id"] == 4
