"""v8 gates: the owner-edit rule judges what a revision did (aeo/revisions.py, prune.judge), stale GA4 properties never
block pruning (searchdata.current_meta), and the owner queue stays short (expiry of event-style asks, duplicates,
cross-site templates, the default P1/P2-or-valued view). No network: WordPress is a fake."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from aeo import revisions, store
from aeo.config import Site, norm_url
from aeo.modules import prune

from test_v6_ops import (DAY, DOM, EDIT_DAY, Resp, _ctx, _fixes, _home, _picked, _plan, _row, _siblings, _u, _writer,
                         _edit_row)

PROSE = ("<p>Monstera plants grow slowly in the colder winter months, so the plant care routine changes. Water only when "
         "the top inch of soil is dry, and keep the pot away from cold drafts near doors. Updated December 2025.</p>"
         "<p>Light matters more than fertilizer at this time of year. A bright window facing east gives enough sun "
         "without scorching the leaves, and a quarter turn each week keeps the stems straight.</p>")
REWRITE = "<p>" + "My own notes from three winters show the leaves yellow when the soil stays wet for a week. " * 4 + "</p>"


# ---------------- 1. what a revision did to the prose ----------------

@pytest.mark.parametrize("new,most", [
    (PROSE.replace("plant care", '<a href="https://x.com/care/">plant care</a>', 1), 0),                 # link only
    (PROSE.replace("monstera", '<a href="https://amzn.to/x" rel="sponsored">monstera</a>', 1), 0),       # affiliate link on a word
    (PROSE + '<div class="aawp"><p>Best pot for monstera, great value, check price today</p></div>', 0),  # product box
    (PROSE + '<p><a href="https://amzn.to/x" rel="sponsored">Check the price of this pot on Amazon</a></p>', 0),  # CTA line
    (PROSE + '[aawp box="B0X"]', 0),                                                                     # shortcode
    (PROSE.replace("<p>", '<!-- wp:paragraph {"className":"x"} --><p class="x">').replace("</p>", "</p><!-- /wp:paragraph -->"), 0),
    (PROSE.replace("December 2025", "January 2026", 1), 0),                                              # date only
    (PROSE.replace(". ", ".\n\n   "), 0),                                                                # whitespace
    (PROSE.replace("</p>", " I water it every second week with rain water from the barrel.</p>", 1), 24),  # one sentence
])
def test_prose_change_ignores_markup_links_boxes_dates_and_counts_sentences(new, most):
    assert revisions.prose_change(PROSE, new) <= most
    if most:
        assert revisions.prose_change(PROSE, new) > 0


def test_an_apostrophe_spelled_as_an_entity_or_typed_is_the_same_word():
    a = PROSE.replace("the plant care", "the plant&#8217;s care", 1)
    assert revisions.prose_change(a, PROSE.replace("the plant care", "the plant’s care", 1)) == 0
    assert revisions.prose_change(a, PROSE.replace("the plant care", "the plant's care", 1)) == 0


def test_a_rewritten_paragraph_is_a_prose_edit_and_text_without_paragraphs_counts_every_word():
    assert revisions.prose_change(PROSE, PROSE + REWRITE) >= revisions.PROSE_MIN_WORDS
    assert revisions.prose_change(PROSE, REWRITE) >= revisions.PROSE_MIN_WORDS
    assert revisions.prose_change("plain words " * 10, "other words " * 10) == 10     # nothing tells prose apart: all count


# what the owner writes counts wherever it stands (review 2026-12-09): callouts, styled groups, <details>, tables,
# quotes, "Notes" sections, roundup items, classic text without <p>, numbers and prices, CJK text
_CALLOUT = ('<div class="wp-block-group has-background" style="background-color:#eef"><h3>Key takeaways from my test</h3><p>'
            + "After testing nine pots over two winters I keep coming back to glazed ceramic for drainage. " * 3 + "</p></div>")
_LI = lambda d: "<ul>" + f'<li><a href="https://amzn.to/x" rel="sponsored">Acme Glazed Ceramic Pot Large Size</a> {d}</li>' * 6 + "</ul>"


@pytest.mark.parametrize("old,new", [
    (PROSE, PROSE + _CALLOUT),
    (PROSE, PROSE + "<details><summary>How often?</summary><p>" + "Every ten days in winter unless the top stays damp. " * 3 + "</p></details>"),
    (PROSE, PROSE + "<table><tr><td>" + "</td><td>".join(["glazed ceramic drains well and resists cracking"] * 6) + "</td></tr></table>"),
    (PROSE, PROSE + "<blockquote><p>" + "A grower at the nursery told me to stop misting entirely and water less. " * 3 + "</p></blockquote>"),
    (PROSE + "<h2>Notes on watering</h2><p>short</p>", PROSE + "<h2>Notes on watering</h2><p>" + "I water from below for twenty minutes. " * 4 + "</p>"),
    (PROSE + '<div class="has-multiple-items"><p>short</p></div>',
     PROSE + '<div class="has-multiple-items"><p>' + "I repotted mine in spring and the roots filled the pot. " * 3 + "</p></div>"),
    ("<h2>Watering</h2>\n\nWater when dry.", "<h2>Watering</h2>\n\n" + "I now water from below and let the pot drain fully. " * 3),
    (PROSE + _LI("good"), PROSE + _LI("drains well, my pick for winter")),
    ("<p>" + "龟背竹冬天生长缓慢，所以护理方法要改变。" * 3 + "</p>", "<p>" + "我三年的笔记显示，土壤潮湿一周叶子就会变黄。" * 3 + "</p>"),
])
def test_owner_words_count_wherever_they_stand(old, new):
    assert revisions.prose_change(old, new) >= revisions.PROSE_MIN_WORDS


def test_a_date_is_one_token_but_may_and_march_are_words_and_prices_count():
    assert revisions.prose_change("<p>Updated Dec 5, 2025 by me</p>", "<p>Updated January 12, 2026 by me</p>") == 0
    assert revisions.prose_change("<p>you may water it</p>", "<p>you should water it</p>") == 1
    assert revisions.prose_change("<p>it costs $29 today</p>", "<p>it costs $49 today</p>") == revisions.NUMBER_WEIGHT == 3
    facts = "The pump runs {} hours on {} batteries and weighs {} pounds at ${}. "
    old, new = "<p>" + facts.format(12, 2, 3, 40) * 3 + "</p>", "<p>" + facts.format(4, 6, 9, 90) * 3 + "</p>"
    assert revisions.prose_change(old, new) == 36                    # 12 changed numbers x 3: a fact rewrite is an edit
    assert "no engine save explains" in _judge([(T_OLD, old), (T2, new)])[0]
    box = '<div class="aawp"><p>' + facts.format(12, 2, 3, 40) * 3 + "</p></div>"
    assert revisions.prose_change(PROSE + box, PROSE + box.replace("12 hours", "4 hours")) == 0   # a box's numbers never count


# ---------------- judging a post's revisions ----------------

class RevWP:
    """WordPress revisions: [(date_gmt, html or None)] oldest first; html None = the revision's text cannot be read.
    `listing` False: the revision list itself cannot be read."""

    def __init__(self, revs, listing=True, current=None):
        self.revs, self.listing, self.base, self.reads = revs, listing, "https://x.com/wp-json/wp/v2", 0
        self.current = current          # the post's own content.raw; None: not readable
        from types import SimpleNamespace
        self.session = SimpleNamespace(get=self.get)

    def get(self, url, params=None, timeout=None):
        if url.endswith("/revisions"):
            if not self.listing:
                return Resp(403, {"code": "rest_forbidden"})
            return Resp(200, [{"id": i + 1, "date_gmt": t, "author": 1} for i, (t, _) in enumerate(self.revs)][::-1])
        if "/revisions/" not in url:
            return Resp(200, {"id": 1, "content": {"raw": self.current}}) if self.current is not None else Resp(404, {})
        rid = int(url.rsplit("/", 1)[1])
        self.reads += 1
        text = self.revs[rid - 1][1]
        return Resp(200, {"id": rid, "content": {"rendered": text, "raw": text}}) if text is not None else Resp(500, {})


T_OLD = "2025-05-01T10:00:00"
T1 = f"{EDIT_DAY}T08:00:00"
T2 = f"{EDIT_DAY}T15:00:00"


def _judge(revs, mod=T2, saves=(), listing=True, current=None):
    return prune.owner_edit(RevWP(revs, listing, current), "posts", 1, {"modified_gmt": mod}, set(saves), DAY)


def test_an_unexplained_revision_that_only_added_a_box_or_links_is_no_owner_edit():
    box = PROSE + '<div class="product-box"><p>Our pick: the ceramic pot, check price</p></div>'
    why, note = _judge([(T_OLD, PROSE), (T1, box), (T2, box.replace("plant care", '<a href="/c/">plant care</a>'))])
    assert why == "" and "2 revisions without a prose edit" in note


def test_an_unexplained_prose_rewrite_is_an_owner_edit_and_small_ones_add_up():
    why, _ = _judge([(T_OLD, PROSE), (T2, PROSE + REWRITE)])
    assert "no engine save explains" in why and "words of the post's prose" in why
    one = PROSE.replace("</p>", " I water it every second week with rain water.</p>", 1)
    two = one.replace("</p>", " The pot drains through three holes at the base of it.</p>", 1)
    why, _ = _judge([(T_OLD, PROSE), (T1, one), (T2, two)])
    assert why == ""                                           # 9 + 11 words: under the line
    three = two.replace("</p>", " In summer it moves outside to the shaded porch for the warm months.</p>", 1)
    why, _ = _judge([(T_OLD, PROSE), (T1, one), (T2, two), (f"{EDIT_DAY}T18:00:00", three)], mod=f"{EDIT_DAY}T18:00:00")
    assert "change" in why and "words" in why                  # three small edits together pass the line


@pytest.mark.parametrize("revs,listing,detail", [
    ([(T_OLD, PROSE), (T2, None)], True, "cannot be measured"),                 # the revision's text unreadable
    ([(T2, PROSE)], True, "revisions before it are not kept"),                 # no predecessor kept
    ([(T1, PROSE), (T2, PROSE + "<p>x</p>")], True, "not kept"),               # history trimmed inside the window
    ([(T_OLD, PROSE), (T2, PROSE)], False, "could not be read"),               # the listing unreadable
    ([], True, "keeps no revisions"),
])
def test_unreadable_or_unmeasurable_revisions_fail_closed(revs, listing, detail):
    why, _ = _judge(revs, listing=listing)
    assert detail in why


def test_a_modified_date_without_a_revision_is_an_owner_edit_unless_the_text_is_the_newest_revisions():
    why, note = _judge([(T_OLD, PROSE)], mod=T2, current=PROSE)                # a field save: the text is unchanged
    assert why == "" and note == ""
    why, _ = _judge([(T_OLD, PROSE)], mod=T2, current=PROSE + REWRITE)         # revisions off, text rewritten
    assert "no WordPress revision at that time" in why
    why, _ = _judge([(T_OLD, PROSE)], mod=T2)                                  # the current text unreadable
    assert "no WordPress revision at that time" in why
    meta = prune.Save(EDIT_DAY, "this engine", "meta_trim", revision=False)    # a field-only engine save sets the date
    assert _judge([(T_OLD, PROSE)], mod=T2, saves=[meta])[0] == ""


def test_a_save_that_writes_no_words_never_explains_a_rewrite_and_quiet_revisions_spend_saves_first():
    sib = prune.Save(EDIT_DAY, "amazon-optimization", "box_added")       # one save that day, no time
    small = PROSE.replace("</p>", " See the pot below.</p>", 1)
    why, _ = _judge([(T_OLD, PROSE), (T1, small), (T2, small + REWRITE)], saves=[sib])
    assert "no engine save explains" in why and T2[:10] in why
    # the box revision takes the box save; the rewrite earlier that day stays the owner's (it was A in the review)
    box = [(T_OLD, PROSE), (T1, PROSE + REWRITE), (T2, PROSE + REWRITE + '<div class="aawp">box</div>')]
    assert "no engine save explains" in _judge(box, saves=[sib])[0]
    fix = prune.Save(EDIT_DAY, "this engine", "internal_links")          # a fixes record without "at"
    assert "no engine save explains" in _judge(box, saves=[fix])[0]
    # a save that writes words explains one rewrite, but not when a quiet revision near it could be its own
    claims = prune.Save(EDIT_DAY, "amazon-optimization", "claims_rewritten", content=True)
    assert _judge([(T_OLD, PROSE), (T2, PROSE + REWRITE)], saves=[claims]) == ("", f"amazon-optimization claims_rewritten {EDIT_DAY}")
    assert "no engine save explains" in _judge(box, saves=[claims])[0]
    assert _judge(box, saves=[claims, sib])[0] == ""
    # a save stamped at the revision's time is that revision's own, whatever it writes
    at = prune.Save(EDIT_DAY, "this engine", "internal_links", at=prune._utc(T2))
    assert _judge([(T_OLD, PROSE), (T2, PROSE + REWRITE)], saves=[at])[0] == ""


def test_too_many_revisions_in_the_window_are_not_all_checked():
    revs = [(T_OLD, PROSE)] + [(f"{EDIT_DAY}T{h:02d}:{m:02d}:00", PROSE) for h in range(4) for m in range(0, 60, 7)][:revisions.MAX_TEXT_READS + 1]
    why, _ = _judge(revs, mod=revs[-1][0])
    assert "more than" in why


# ---------------- planning with stored reviews, the review pass, the write ----------------

def test_a_stored_review_of_the_same_date_lets_planning_past_the_edit_rule(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, [_row("dead0", modified=str(EDIT_DAY))])
    p = _plan()
    assert _picked(p) == set() and p["edit_review"] == [_u("dead0")]
    prune.record_review(DOM, _u("dead0"), "posts", 1, {"modified_gmt": T2}, "", "1 revision without a prose edit", DAY)
    p = _plan()
    assert _picked(p) == {"dead0"} and p["picks"][0]["evidence"]["modified_by"].startswith("revision check")
    assert p["engine_edits"]["explained"] == {"revision check": 1} and p["edit_review"] == []
    # a review that found an owner edit, or one of another date, clears nothing
    prune.record_review(DOM, _u("dead0"), "posts", 1, {"modified_gmt": T2}, "WordPress revisions ... edited by the owner?", "", DAY)
    assert _picked(_plan()) == set()
    prune.record_review(DOM, _u("dead0"), "posts", 1, {"modified_gmt": "2026-08-01T00:00:00"}, "", "", DAY)
    assert _picked(_plan()) == set()


def test_a_stored_review_clears_only_its_own_day_and_the_review_pass_caps_lookups(tmp_path, monkeypatch):
    rev = {norm_url(_u("dead0")): {"modified_gmt": T2, "owner_edit": "", "checked": str(DAY)}}
    assert prune.review_clears(rev, _u("dead0"), d=EDIT_DAY) is not None
    assert prune.review_clears(rev, _u("dead0"), d=EDIT_DAY + timedelta(days=1)) is None      # a neighbouring day's save
    looked = []

    class Finder:
        def find(self, url):
            looked.append(url)
            return None
    _home(tmp_path, monkeypatch, [_row("dead0")])
    out = prune.review_posts(Site(domain=DOM), Finder(), [_u(f"p{i}") for i in range(9)], DAY, log=lambda *a: None, cap=4)
    assert len(looked) == 4 and out["failed"] == 4                               # failed lookups count against the cap


class ReviewWP(RevWP):
    """A FakeWP-like WordPress for prune.run: one post, its state, revisions and the robots field."""

    def __init__(self, revs, modified=T2):
        super().__init__(revs)
        self.modified, self.writes, self.robots = modified, [], ""
        from types import SimpleNamespace
        self.session = SimpleNamespace(get=self.get, post=self.post)

    def helper(self):
        return {"version": 3, "features": frozenset({"keep_modified", "seo_meta", "robots"}), "seo_plugin": "yoast"}

    def find(self, url):
        return {"kind": "posts", "id": 1, "link": _u("dead0"), "modified": self.modified, "raw": ""} if "dead0" in url else None

    def get(self, url, params=None, timeout=None):
        if "/revisions" in url:
            return super().get(url, params, timeout)
        return Resp(200, {"id": 1, "status": "publish", "link": _u("dead0"), "date_gmt": "2025-01-10T00:00:00",
                          "modified_gmt": self.modified, "meta": {prune.YOAST_KEY: self.robots}})

    def post(self, url, params=None, json=None, timeout=None):
        self.writes.append(json)
        self.robots = json["meta"][prune.YOAST_KEY]
        return Resp(200, {"id": 1, "meta": {prune.YOAST_KEY: self.robots}, "modified_gmt": self.modified})


def test_the_run_reviews_pages_only_the_edit_rule_leaves_and_prunes_a_box_only_edit(tmp_path, monkeypatch):
    box = PROSE + '<div class="aawp"><p>Our pick: the ceramic pot</p></div>'
    wp = ReviewWP([(T_OLD, PROSE), (T2, box)])
    _writer(tmp_path, monkeypatch, wp=wp, rows=[_row("dead0", modified=str(EDIT_DAY))])
    out = prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert out["revision_review"]["cleared"] == 1 and out["applied"] == 1
    assert prune.reviews(DOM)[norm_url(_u("dead0"))]["owner_edit"] == ""
    assert "without a prose edit" in prune.records(DOM)[0]["edits_by_engines"]
    # the next run keeps the verdict for the same modified date: no second read
    reads = wp.reads
    prune.review_posts(Site(domain=DOM), wp, [_u("dead0")], DAY)
    assert wp.reads == reads


def test_the_run_never_prunes_a_prose_rewrite_and_records_why(tmp_path, monkeypatch):
    wp = ReviewWP([(T_OLD, PROSE), (T2, PROSE + REWRITE)])
    _writer(tmp_path, monkeypatch, wp=wp, rows=[_row("dead0", modified=str(EDIT_DAY))])
    out = prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert out["revision_review"]["owner"] == 1 and out["applied"] == 0 and wp.writes == []
    assert "edited by the owner" in prune.reviews(DOM)[norm_url(_u("dead0"))]["owner_edit"]


def test_consolidate_reads_the_same_stored_reviews():
    from aeo.modules import consolidate
    p = {"url": _u("dead0"), "post_id": 1, "modified_gmt": T2}
    assert consolidate._owner_edited(p, DAY, {}) .startswith("edited")
    rev = {norm_url(_u("dead0")): {"modified_gmt": T2, "owner_edit": "", "checked": str(DAY)}}
    assert consolidate._owner_edited(p, DAY, {}, rev) == ""
    assert consolidate._owner_edited(dict(p, modified_gmt=T1), DAY, {}, rev).startswith("edited")   # another date


# ---------------- 2. GA4 properties no longer in sites.yaml ----------------

STALE_META = {   # gearuptofit.com's meta.json on 2026-12-08: 375653719 was taken out of sites.yaml that day
    "ga4": {"source": "api", "property": "1", "properties": ["1"], "start": "2026-11-03", "end": "2026-12-07"},
    "ga4_properties": {"1": {"status": "ok", "http": 200, "history": {"start": "2026-10-03", "end": "2026-12-07"}, "role": "stream"},
                       "9": {"status": "no_access", "http": 403, "error": "HTTPError: 403", "checked": "2026-12-08", "role": "unreadable"}},
    "ga4_stream": {"mode": "primary", "properties": ["1"]},
    "ga4_pages_90d": {"source": "api", "properties": ["1"], "failed": ["9"], "forbidden": ["9"], "thresholded": [],
                      "start": str(DAY - timedelta(days=90)), "end": str(DAY - timedelta(days=1)), "pulled": str(DAY), "complete": False},
}


def _sites_yaml(props):
    store.path("sites.yaml").write_text(f"sites:\n  - domain: {DOM}\n    ga4_properties: {props}\n", encoding="utf-8")


def test_current_meta_keeps_only_configured_properties_and_judges_completeness_on_them():
    from aeo.searchdata import current_meta
    m = current_meta(DOM, STALE_META, ["1"])
    assert list(m["ga4_properties"]) == ["1"] and m["ga4_pages_90d"]["complete"] is True
    assert m["ga4_pages_90d"]["failed"] == [] and m["ga4_pages_90d"]["forbidden"] == []
    assert STALE_META["ga4_pages_90d"]["failed"] == ["9"]                      # the input is not changed
    m = current_meta(DOM, STALE_META, ["1", "5"])                              # 5 added since the last pull
    assert m["ga4_pages_90d"]["not_asked"] == ["5"] and not m["ga4_pages_90d"]["complete"]
    m = current_meta(DOM, STALE_META, ["5"])                                   # the stream property itself removed
    assert "ga4" not in m and "ga4_stream" not in m and "ga4_properties" not in m
    m = current_meta(DOM, STALE_META, [])
    assert not any(k.startswith("ga4") for k in m)
    sib = dict(STALE_META, ga4={"source": "github:douphealth/x", "property": "77"})
    assert current_meta(DOM, sib, ["1"])["ga4"] == sib["ga4"]                  # a sibling's copy is not ours to judge
    assert current_meta(DOM, STALE_META, None) is STALE_META or current_meta(DOM, STALE_META, None) == STALE_META


def test_prune_is_not_blocked_by_a_property_removed_from_sites_yaml(tmp_path, monkeypatch):
    from aeo import searchdata
    _home(tmp_path, monkeypatch, [_row("dead0")])
    store.write_json(searchdata.folder(DOM) / "meta.json",
                     {**store.read_json(searchdata.folder(DOM) / "meta.json"), **STALE_META})
    p = _plan()
    assert any("GA4 90-day page visits incomplete: 9 answers HTTP 403" in b for b in p["blockers"])   # no sites.yaml: as stored
    _sites_yaml("[1]")
    p = _plan()
    assert not any("GA4" in b for b in p["blockers"]) and _picked(p) == {"dead0"}
    _sites_yaml("[1, 5]")
    assert any("5 not asked yet" in b for b in _plan()["blockers"])


def test_the_pull_drops_stale_entries_and_asks_a_new_property_at_once(tmp_path, monkeypatch):
    from aeo import searchdata
    from test_v6_ops import _GA4
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(searchdata.folder(DOM) / "meta.json", STALE_META)
    assert searchdata.drop_stale_ga4(DOM, ["1"]) == ["9"]
    m = store.read_json(searchdata.folder(DOM) / "meta.json")
    assert "9" not in m["ga4_properties"] and m["ga4_pages_90d"]["complete"] and m["ga4_pages_90d"]["failed"] == []
    assert searchdata.drop_stale_ga4(DOM, ["1"]) == []                        # nothing left to drop
    (searchdata.folder(DOM) / searchdata.PAGES_90D).write_text("page,sessions,views" + chr(10), encoding="utf-8")
    g = _GA4({"1": {"/a/": (1, 1)}, "5": {"/b/": (2, 2)}})
    assert searchdata.pull_ga4_pages_90d(Site(domain=DOM), g, ["1"], DAY + timedelta(days=1)) == "fresh"
    assert searchdata.pull_ga4_pages_90d(Site(domain=DOM), g, ["1", "5"], DAY + timedelta(days=1), log=lambda *a: None) == "ok"
    assert {p for p, _ in g.bodies} == {"1", "5"}


def test_doctor_revenue_and_the_ai_stream_see_only_configured_properties(tmp_path, monkeypatch):
    from aeo import searchdata
    from aeo.modules import doctor
    monkeypatch.setattr(store, "ROOT", tmp_path)
    _sites_yaml("[1]")
    store.write_json(searchdata.folder(DOM) / "meta.json", dict(STALE_META, ga4_revenue={"source": "api", "property": "9"}))
    st = doctor.site_status(DOM, DAY, wordpress=False)
    assert list(st["ga4"]["properties"]) == ["1"]                              # no "give access to 9" ask
    assert "ga4_revenue" not in searchdata.read_meta(DOM)
    (searchdata.folder(DOM) / "ai_referrals.csv").write_text(
        "date,source,landing,sessions,new_users,key_events,channel,property\n2026-12-01,chatgpt.com,/a/,3,1,0,AI Assistant,1\n"
        "2026-12-01,chatgpt.com,/b/,5,1,0,AI Assistant,9\n", encoding="utf-8")
    assert [r["landing"] for r in searchdata.load(DOM).ai_referrals] == ["/a/"]


# ---------------- 3. the owner queue: duplicates, cross-site templates, expiry, the default view ----------------

from aeo import control, priority                                                   # noqa: E402
from aeo.modules import standup                                                    # noqa: E402

QDAY = date(2026, 12, 8)


@pytest.fixture
def qhome(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


AMZ = "https://developer.amazon.com/amazonbot"       # a third party's page: the same ask on every site


def _ask(site, action, source, key=None, when=QDAY, link="", **fields):
    row = store.add_action(site, action, source, "owner", when=when, key=key, link=link)[0]
    if fields:
        row = store.update_action(row["id"], **fields)
    return row


def _runs(step, site, days, failed=(), res=None):
    for d in days:
        res_d = {"failed": True} if d in failed else (res or {"checked": 3, "unchecked": 0})
        store.write_json(store.data("runs", f"{d}-morning.json"), {"day": str(d), "steps": {step: {site: res_d}}})


def test_same_words_new_key_is_one_row_and_carries_the_latest_key(qhome):
    a = _ask("a.com", "Check Amazon content partners", "monetization", key="k1", when=QDAY - timedelta(days=3))
    b = _ask("a.com", "Check Amazon content partners", "monetization", key="k2")
    assert a["id"] == b["id"] and len(store.open_actions("a.com")) == 1
    row = store.open_actions("a.com")[0]
    assert row["key"] == "k2" and row["last_seen"] == str(QDAY)                    # the sweep (C6) sees this run's key
    _ask("a.com", "Check Amazon content partners", "entity audit", key="k3")      # another source: its own row
    assert len(store.open_actions("a.com")) == 2


def test_merge_duplicates_keeps_the_oldest_and_its_latest_sighting(qhome):
    rows = [{"id": i, "site": "a.com", "action": "Fix the sitemap", "source": "publish-to-index", "owner": "owner",
             "status": "open", "added": "2026-12-01", "last_seen": seen, "key": f"k{i}"} for i, seen in ((1, "2026-12-02"), (2, "2026-12-07"))]
    rows.append({**rows[0], "id": 3, "site": "b.com"})                              # another site: not a duplicate
    store.save_actions(rows)
    assert priority.merge_duplicates("a.com", QDAY) == 1
    by = {r["id"]: r for r in store.actions()}
    assert by[1]["status"] == "open" and by[1]["last_seen"] == "2026-12-07" and by[1]["key"] == "k2"   # the key its source reports now
    assert by[2]["status"] == "done" and "duplicate of #1" in by[2]["evidence"]
    assert by[3]["status"] == "open"


def test_cross_site_template_is_one_group_and_one_decision_closes_it_everywhere(qhome):
    ids = [_ask(d, "Check Amazon content partners", "monetization", link=AMZ)["id"] for d in ("b.com", "a.com", "c.com")]
    _ask("a.com", "Something only a.com needs", "monetization")
    for d in ("a.com", "b.com"):                         # same words, each site's own data (no shared third-party link)
        _ask(d, "drop 3 utility URLs from the sitemap", "index:utility_in_sitemap")
        _ask(d, "fix the page", "monetization", link=f"https://{d}/page/")
    rows = store.actions()
    assert priority.mark_groups(rows, ["a.com", "b.com", "c.com"]) == 1
    store.save_actions(rows)
    grouped = [r for r in store.actions() if r.get("group")]
    assert {r["id"] for r in grouped} == set(ids) and all(r["group_sites"] == ["a.com", "b.com", "c.com"] for r in grouped)
    assert store.close_group(ids[1], QDAY, "done by owner via dashboard") == 3
    done = {r["id"]: r for r in store.actions() if r["status"] == "done"}
    assert set(done) == set(ids) and done[ids[0]]["closed_with"] == ids[1] and "closed_with" not in done[ids[1]]
    assert done[ids[0]]["evidence"].endswith(f"done: closed with #{ids[1]} on a.com (done by owner via dashboard)")
    from aeo.modules import impact                       # a change measured only where the owner decided
    assert not impact.CHANGE_CLOSE.search(done[ids[0]]["evidence"]) and impact.CHANGE_CLOSE.search(done[ids[1]]["evidence"])
    assert priority._keep_forever(done[ids[0]])          # an owner decision, kept like one
    assert sorted(r["action"] for r in store.open_actions()) == ["Something only a.com needs", "drop 3 utility URLs from the sitemap",
                                                                "drop 3 utility URLs from the sitemap", "fix the page", "fix the page"]
    util = [r["id"] for r in store.open_actions() if r["source"] == "index:utility_in_sitemap"]
    assert store.close_group(util[0], QDAY, "done by owner via dashboard") == 1       # the other site's sitemap is its own
    rows = store.actions()
    assert priority.mark_groups(rows, ["a.com"]) == 0 and not any(r.get("group") for r in rows)
    assert store.close_group(ids[0], QDAY) == 0                                    # already closed


def test_a_dashboard_decision_on_a_template_closes_every_site(qhome, monkeypatch):
    ids = [_ask(d, "Check Amazon content partners", "monetization", link=AMZ)["id"] for d in ("a.com", "b.com")]
    n = store.close_group(ids[0], QDAY, "dismissed by owner via dashboard")
    assert n == 2 and not store.open_actions()
    src = (control.__file__ and open(control.__file__, encoding="utf-8").read())
    assert "store.close_group(int(target)" in src                                  # the control API path uses it


@pytest.mark.parametrize("fields,source,runs,failed,closed", [
    ({}, "publish-to-index", 3, (), False),                                        # v14: judged by its own pages, never by clean runs
    ({}, "publish-to-index", 2, (), False),                                        # too few runs
    ({}, "publish-to-index", 3, (1,), False),                                      # a failed run is not "gone"
    ({"priority": "P2"}, "publish-to-index", 5, (), False),                        # never a P1/P2 ask
    ({"priority": "P3", "value": 4, "unit": "clicks/28d"}, "publish-to-index", 5, (), False),   # never a valued ask
    ({"executor": "auto"}, "publish-to-index", 5, (), False),                      # the engine's, not the owner's
    ({}, "monetization", 5, (), False),                                            # a C6 source: only store.sweep closes it
    ({}, "refresh", 5, (), False),                                                 # the owner's own obligations (C3)
    ({}, "entity audit", 3, (), True),
    ({"res": {"conflicts": 1}}, "entity audit", 3, (), False),                    # profiles read? not said: not clean
    ({"res": {"conflicts": 1, "unchecked": 2}}, "entity audit", 3, (), False),    # profiles blocked or down
    ({"res": {"urls": 4, "unverifiable": 2}}, "publish-to-index", 5, (), False),  # bot wall: pages not checked
    ({"res": {"urls": 4, "pending_checks": 9}}, "publish-to-index", 5, (), False),  # its cap left pages queued
    ({"res": {"urls": 4, "unverifiable": 0, "pending_checks": 0}}, "publish-to-index", 3, (), False),   # v14: see above
    ({"action": "restore HTTP 200 on the page"}, "publish-to-index", 5, (), False),  # a blocker never expires
    ({"action": "remove the noindex"}, "publish-to-index", 5, (), False),
    ({"res": {"flags": 0, "skipped": "no engines"}}, "lost-citation alert", 5, (), False),   # answer engines not asked
    ({"res": {"flags": 0, "skipped": "no engines", "ai_losses": 0}, "key": "ai landing loss a.com/x 2026-11-21"},
     "lost-citation alert", 3, (), True),                                          # the GA4 landing-page check ran
])
def test_event_style_asks_expire_only_after_clean_runs_and_days(qhome, fields, source, runs, failed, closed):
    step = priority.EXPIRE_SOURCES.get(source, "publish-index")
    seen = QDAY - timedelta(days=priority.EXPIRE_DAYS + 3)
    fields = dict(fields)
    res, action, key = fields.pop("res", None), fields.pop("action", "Add the new page to the sitemap"), fields.pop("key", None)
    row = _ask("a.com", action, source, key=key, when=seen, **{"priority": "P3", "executor": "owner", **fields})
    days = [seen + timedelta(days=i + 1) for i in range(runs)]
    _runs(step, "a.com", days, failed=[days[i] for i in failed], res=res)
    assert priority.expire_events("a.com", QDAY) == int(closed)
    r = next(x for x in store.actions() if x["id"] == row["id"])
    assert (r["status"] == "done") is closed
    if closed:
        assert r["evidence"].split("done: ")[-1].startswith("expired:") and str(seen) in r["evidence"]


def test_a_recent_sighting_never_expires(qhome):
    seen = QDAY - timedelta(days=priority.EXPIRE_DAYS - 1)
    _ask("a.com", "Add the new page to the sitemap", "publish-to-index", when=seen, priority="P3", executor="owner")
    _runs("publish-index", "a.com", [seen + timedelta(days=i) for i in range(1, 6) if seen + timedelta(days=i) <= QDAY])
    assert priority.expire_events("a.com", QDAY) == 0


@pytest.mark.parametrize("row,focus", [
    ({"priority": "P1"}, True), ({"priority": "P2", "value": None}, True),
    ({"priority": "P3", "value": 1, "unit": "clicks/28d"}, True), ({"priority": "P4", "value": 2.5, "unit": "ai_sessions/28d"}, True),
    ({"priority": "P3", "value": 0.4, "unit": "clicks/28d"}, False),               # under one: nothing at this precision
    ({"priority": "P3", "value": 40, "unit": "pages"}, False),                     # a page count sizes the work, not its worth
    ({"priority": "P3", "value": None}, False),
    ({"priority": "P1", "executor": "info"}, False), ({"priority": "P1", "held": "core update"}, False),
])
def test_in_focus_is_p1_p2_or_valued(row, focus):
    assert priority.in_focus({"status": "open", "executor": "owner", **row}) is focus


def test_the_monday_post_lists_only_focus_rows_and_a_template_once(qhome):
    a, b = Site(domain="a.com", name="A", brand_names=["A"]), Site(domain="b.com", name="B", brand_names=["B"])
    _ask("a.com", "P1 ROW", "crawler monitor", priority="P1", executor="owner")
    _ask("a.com", "LOW ROW", "publish-to-index", priority="P3", executor="owner", value=None)
    _ask("a.com", "VALUED ROW", "gsc:striking", priority="P3", executor="owner", value=3, unit="clicks/28d")
    for d in ("a.com", "b.com"):
        _ask(d, "TEMPLATE ROW", "monetization", priority="P2", executor="owner", link=AMZ)
    rows = store.actions()
    priority.mark_groups(rows, ["a.com", "b.com"])
    store.save_actions(rows)
    week, rest = standup._week_focus(a, 6)
    assert [r["action"] for r in week] == ["P1 ROW", "TEMPLATE ROW", "VALUED ROW"] and rest == 1
    assert "same ask on 1 more site (b.com)" in standup._focus_line(2, week[1])
    week_b, rest_b = standup._week_focus(b, 6)
    assert week_b == [] and rest_b == 0                                            # named in a.com's post, not again


def test_a_template_is_led_by_its_best_row_so_a_p1_on_another_site_reaches_a_post(qhome):
    a, b = Site(domain="a.com", name="A", brand_names=["A"]), Site(domain="b.com", name="B", brand_names=["B"])
    _ask("a.com", "TEMPLATE ROW", "monetization", link=AMZ, priority="P3", executor="owner", value=None)
    _ask("b.com", "TEMPLATE ROW", "monetization", link=AMZ, priority="P1", executor="owner")
    rows = store.actions()
    priority.mark_groups(rows, ["a.com", "b.com"])
    store.save_actions(rows)
    assert standup._week_focus(a, 6)[0] == []
    assert [r["site"] for r in standup._week_focus(b, 6)[0]] == ["b.com"]


def test_dashboard_default_owner_view_shows_focus_rows_and_one_template_row(tmp_path, monkeypatch):
    import test_dashboard_v4 as dv
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "sites.yaml").write_text(dv.SITES_YAML, encoding="utf-8")
    tpl = {"owner": "owner", "status": "open", "added": "2026-11-30", "impact": 1, "priority": "P2", "value": None, "unit": None,
           "basis": "constant", "confidence": "low", "executor": "owner", "source": "monetization",
           "action": "TEMPLATE-ROW check content partners", "group": "monetization|tpl", "group_sites": ["a.com", "b.com"]}
    rows = dv.ACTIONS + [
        {**tpl, "id": 10, "site": "a.com"}, {**tpl, "id": 11, "site": "b.com"},
        {**tpl, "id": 12, "site": "a.com", "action": "LOW-ROW unvalued", "priority": "P3", "group": None, "group_sites": None},
        {**tpl, "id": 13, "site": "a.com", "action": "SMALL-VALUE-ROW", "priority": "P4", "value": 3, "unit": "clicks/28d",
         "group": None, "group_sites": None}]
    dv._write(tmp_path / "data" / "actions.json", rows)
    dv._write(tmp_path / "data" / "connections.json", {"checked": "2026-12-04", "secrets_in_this_run": {}})
    dv._write(tmp_path / ".github" / "workflows" / "aeo-tick.yml", dv.TICK)
    out = dv._render(dv._build(tmp_path), "2026-12-04T08:00:00Z", "decisions")
    dec = out["views"]["decisions"]["main"]
    assert "LOW-ROW" not in dec and "SMALL-VALUE-ROW" in dec and 'Show all (1 more)' in dec
    assert dec.count("TEMPLATE-ROW") == 1 and "2 sites" in dec
