"""Merging (consolidate), review of 1cac3b7: thin pages only, title rules (general/specific, comparisons, templates,
YMYL, model years and codes), undo by merge id after later edits, no false restore_failed, no self-links, pruning
leaves keepers, holds count from the latest keeper save, path length, retry cap, a post the owner published again,
and the helper's redirect rules. No network: the fake site of test_consolidate."""
from __future__ import annotations

from datetime import timedelta

from aeo import coord, store
from aeo.config import Config, Site, exact_key, norm_url
from aeo.modules import Ctx, fixer, prune
from aeo.modules import consolidate as C

import test_consolidate as T
from test_consolidate import DAY, DOM, KEEPER_RAW, LOREM, WEAK_RAW, WEAK_RAW_PLAIN, _post, _home, _rec, _run, _u, _wsite, gb, gb_h2, gb_p


def ss(a, b):
    return C.same_subject({"title": a}, {"title": b})


# ---------------- which posts may be one topic ----------------

def test_model_years_and_codes_are_items():
    assert not ss("Adidas UltraBoost 19 Review: Energy Return & 2026 Performance Guide",
                  "Adidas Ultraboost 2020 Review: Performance in 2026?")
    assert C.different_items("Samsung Galaxy S23 Review", "Samsung Galaxy S24 Review")
    assert C.different_items("Life Path 1 & 11 Compatibility", "Life Path 1 and 5 Compatibility")
    assert not C.different_items("Numerology & Feng Shui 2026: Guide", "Feng Shui Numerology Guide (2025)")   # recent years date
    assert C.identifiers("Master Numbers 11, 22 and 33") == {"11", "22", "33"}


def test_a_general_page_and_a_page_on_one_item_are_never_merged():
    assert not ss("The Numerology Of Angel Numbers What Do Angel Numbers Mean", "Angel Number 1212: Spiritual Meaning & 2026 Guide")
    assert not ss("Numerology & Feng Shui 2026: Life Path Guide", "House Number 8 Numerology: Feng Shui Meanings for Abundance")
    assert not ss("Numerology Number 29: Spiritual Insights", "Numerology: A Complete Guide to Life Path Numbers")
    assert not ss("Numerology Number 29: Spiritual Insights", "Numerology Number 20: Meaning, Traits")


def test_a_comparison_goes_only_into_a_keeper_naming_every_side():
    w = "DASH vs Mediterranean Diet: 2025 Weight Loss Comparison"
    assert C.subject_problem(w, "2026 DASH Diet Guide: Heart Health & Weight Loss Plan")
    assert not ss(w, "2026 DASH Diet Guide: Heart Health & Weight Loss Plan")
    assert "every side" in C.subject_problem("Kinsta vs WPX Hosting: Speed Test", "Kinsta Hosting Review")
    assert "every side" not in C.subject_problem("Kinsta vs WPX Hosting", "Kinsta vs WPX Hosting: Which Is Faster in 2026")


def test_a_ymyl_page_needs_a_keeper_title_covering_all_its_words():
    assert "YMYL" in C.subject_problem("Best Food for Belly Fat Loss", "Belly Fat Workouts at Home")
    assert C.subject_problem("Keto Diet Breakfast Ideas", "Keto Diet Breakfast Ideas: 30 Easy Recipes") == ""


def test_shared_title_templates_make_no_topic():
    titles = [f"Numerology and {x}: What the Comparison Means and Where It Stops"
              for x in ("biohacking", "neurofeedback", "quantum computing", "quantum healing", "astrology")]
    tmpl = C.template_stems([C._title_seq(t) for t in titles])
    assert {"comparison", "stop"} <= tmpl
    para = "numerology compared with a science field, the claims, the evidence, the limits, what to read next " * 3
    posts = {norm_url(_u(f"p{i}")): {"title": t, "heads": [], "paras": [para]} for i, t in enumerate(titles)}
    assert C.similar_pairs(posts, {}) == {}                    # identical template prose, no shared topic words


def test_without_shared_queries_the_prose_must_agree():
    a = {"title": "Monstera repotting guide", "heads": ["Repotting"], "paras": ["monstera repotting chunky mix pot roots drainage " * 4]}
    b = {"title": "Monstera repotting tips", "heads": ["Repotting"], "paras": ["monstera repotting chunky mix pot roots drainage " * 4]}
    c = {"title": "Monstera repotting basics", "heads": ["Repotting"],
         "paras": ["monstera repotting chunky mix pot roots drainage " + "orchid bark sphagnum perlite charcoal humidity " * 2]}
    got = C.similar_pairs({"a": a, "b": b, "c": c}, {})
    assert ("a", "b") in got and got[("a", "b")]["prose"] >= C.PROSE_MIN
    assert ("a", "c") not in got and ("b", "c") not in got     # text and titles close, the prose itself not
    got = C.similar_pairs({"a": a, "c": c}, {"a": {"q1", "q2"}, "c": {"q1", "q2"}})     # shared queries carry it
    assert ("a", "c") in got and got[("a", "c")]["prose"] < C.PROSE_MIN


TURKEY = ("7 Healthy Ground Turkey Recipes for Weight Loss (2026)", "10 Healthy Ground Turkey Recipes for Weight Loss (2026)")
TIME = ("Time Travel Adventure Ideas", "Time Travel YA Writing Ideas")
_A = "ground turkey lean protein skillet garlic onion spinach ground turkey "
_T = "time travel paradox machine future past timeline "
PROSE = {TURKEY: (_A + "taco lettuce wraps zucchini noodles chili beans tomato peppers",
                  _A + "oven baked meatballs sheet pan breakfast hash stuffed squash curry coconut"),
         TIME: (_T + "pirates treasure jungle expedition map", _T + "teen school diary friendship crush prom")}
FILLER = [("Snake plant propagation", "snake plant propagation cuttings water rooting"),
          ("Budget smartwatch battery test", "budget smartwatch battery gps heart rate strap"),
          ("Angel number meaning", "angel number spiritual meaning numerology")]


def test_listicle_counts_are_not_items():
    assert not C.different_items(*TURKEY) and C.subject_problem(TURKEY[1], TURKEY[0]) == ""
    assert not C.different_items("Epic Quests: 25 Adventure Writing Prompts", "Fantasy Quest Prompts: 30 Epic Journey Ideas")


def _quiet_site(tmp_path, monkeypatch, titles, weekly=(), ga4=()):
    posts = [_post(1, "keeper", titles[0]), _post(2, "weak", titles[1])] + \
        [_post(3 + i, f"f{i}", t) for i, (t, _) in enumerate(FILLER)]
    posts[0]["paras"], posts[1]["paras"] = [PROSE[titles][0]], [PROSE[titles][1]]
    for i, (_, para) in enumerate(FILLER):
        posts[2 + i]["paras"] = [para * 3]
    _home(tmp_path, monkeypatch, posts, weekly=list(weekly), ga4=list(ga4))
    return C.plan(Site(domain=DOM), DAY, nav_html="<nav></nav>")


def test_no_traffic_near_duplicates_merge_on_weaker_prose(tmp_path, monkeypatch):
    for i, titles in enumerate((TURKEY, TIME)):
        p = _quiet_site(tmp_path / str(i), monkeypatch, titles, weekly=[T._clicks("keeper", 30)])
        assert [m["weak"] for m in p["merges"]] == [_u("weak")], p["clusters"]
        sim = p["merges"][0]["similarity"]
        assert sim["relaxed"] and C.PROSE_QUIET <= sim["prose"] < C.PROSE_MIN and sim["title"] >= C.TITLE_QUIET


def test_the_weaker_prose_rule_needs_a_weak_page_without_traffic(tmp_path, monkeypatch):
    p = _quiet_site(tmp_path, monkeypatch, TURKEY, weekly=[T._clicks("keeper", 60), T._clicks("weak", 1)])
    assert p["merges"] == [] and p["clusters"] == []            # both pages have clicks: the prose must reach 0.55
    # neither page quiet: no pair at all
    posts = {k: {"title": t, "heads": [], "paras": [PROSE[TURKEY][i]]} for i, (k, t) in enumerate(zip("ab", TURKEY))}
    posts.update({f"f{i}": {"title": t, "heads": [], "paras": [x * 3]} for i, (t, x) in enumerate(FILLER)})
    assert C.similar_pairs(posts, {}) == {} and ("a", "b") in C.similar_pairs(posts, {}, {"b"})


def test_the_weaker_prose_rule_lets_no_wrong_pair_through():
    quiet = lambda posts: set(posts)          # every page without traffic: the most permissive case
    for a, b in (("Angel Number 1212: Spiritual Meaning & 2026 Guide", "The Numerology Of Angel Numbers What Do Angel Numbers Mean"),
                 ("2026 DASH Diet Guide: Heart Health & Weight Loss Plan", "DASH vs Mediterranean Diet: 2025 Weight Loss Comparison")):
        para = "the same words on both pages about the topic and its meaning " * 3
        posts = {"a": {"title": a, "heads": [], "paras": [para]}, "b": {"title": b, "heads": [], "paras": [para]}}
        assert C.similar_pairs(posts, {}, quiet(posts)) == {}
    titles = [f"Numerology and {x}: What the Comparison Means and Where It Stops"
              for x in ("biohacking", "neurofeedback", "quantum computing", "quantum healing", "astrology")]
    para = "numerology compared with a science field, the claims, the evidence, the limits, what to read next " * 3
    posts = {norm_url(_u(f"p{i}")): {"title": t, "heads": [], "paras": [para]} for i, t in enumerate(titles)}
    assert C.similar_pairs(posts, {}, quiet(posts)) == {}


# ---------------- only thin pages ----------------

def test_a_long_weak_page_is_left_in_the_plan_and_at_the_write(tmp_path, monkeypatch):
    posts = [_post(1, "monstera-care", "Monstera care guide", ["Watering"]),
             _post(2, "monstera-care-tips", "Monstera care tips", ["Repotting"])]
    _home(tmp_path, monkeypatch, posts, weekly=[T._clicks("monstera-care", 60)],
          audit_extra={"monstera-care-tips": {"words": 3400}})
    p = C.plan(Site(domain=DOM), DAY, nav_html="<nav></nav>")
    assert p["merges"] == [] and "not thin (3400 words)" in T._by(p, _u("monstera-care-tips"))["why"]
    # the plan saw a thin page, the post itself is long and little of it would move: nothing is written
    long = WEAK_RAW_PLAIN.replace(gb_p(LOREM), gb(*([gb_p(LOREM)] * 30)), 1)
    site = _wsite(tmp_path / "w", monkeypatch, weak_raw=long)
    out = _run()
    assert [(r["result"], "not thin" in r["detail"]) for r in out["results"]] == [("skipped", True)] and site.calls == []


# ---------------- undo by merge id ----------------

def test_unmerge_after_a_later_edit_inside_a_moved_paragraph_takes_the_sections_out(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    _run()
    rec = _rec()
    assert rec["result"] == "merged" and f"{C.MARK_ID}{rec['merge_id']}" in site.posts[1]["raw"]
    site.posts[1]["raw"] = site.posts[1]["raw"].replace("fresh chunky mix", 'fresh <a href="https://x.com/soil/">chunky mix</a>', 1)
    out = C.unmerge(T._ctx(), Site(domain=DOM), _u("monstera-care-tips"))
    assert out["result"] == "unmerged", out
    assert site.posts[1]["raw"] == KEEPER_RAW and site.posts[2]["status"] == "publish" and site.map == {}


def test_an_unclean_keeper_leaves_the_post_drafted_and_the_redirect_in_place(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    _run()
    rec = _rec()
    # someone stripped the merge's classes: the moved heading is there without its mark
    site.posts[1]["raw"] = site.posts[1]["raw"].replace(f" {C.MARK_ID}{rec['merge_id']}", "")
    out = C.unmerge(T._ctx(), Site(domain=DOM), _u("monstera-care-tips"))
    assert out["result"] == "unmerge_partial" and "without this merge's mark" in out["detail"]["keeper"]
    assert site.posts[2]["status"] == "draft" and site.map == {"/monstera-care-tips": 1}     # nothing on two pages


def test_a_save_that_never_landed_on_a_keeper_with_an_earlier_merge_is_reverted_cleanly(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    site.posts[1]["raw"] = KEEPER_RAW.replace("<p>Bright indirect", '<p class="aeo-merged aeo-merge-0badc0de">Bright indirect')

    def timeout(kind, pid, content, keep_modified=False):
        raise RuntimeError("ReadTimeout")
    site.save = timeout
    _run()
    rec = _rec()
    assert rec["result"] == "reverted" and rec["undo"]["keeper"] == "nothing to do", rec["undo"]
    assert site.posts[2]["status"] == "publish" and site.map == {}
    assert not [a for a in store.open_actions(DOM) if "consolidate-restore" in (a.get("key") or "")]


def test_strip_takes_out_only_this_merges_elements_in_classic_content():
    classic = "<p>Intro.</p>\n<h2>Watering</h2>\n<p>Water.</p>\n<h2>Conclusion</h2>\n<p>Done.</p>"
    prep = C.prepare(classic, WEAK_RAW, _u("a"), _u("b"), mid="abcd1234")
    other = prep["content"].replace("<p>Water.</p>", '<p class="aeo-merged aeo-merge-99999999">Earlier merge.</p>')
    edited = other.replace("lift the plant out", "lift the <em>whole</em> plant out")    # an edit inside a moved paragraph
    new, n = C.strip_merge(edited, "abcd1234")
    assert n == len(prep["inserted"].split("\n\n")) - 1 and "aeo-merge-abcd1234" not in new
    assert new == classic.replace("<p>Water.</p>", '<p class="aeo-merged aeo-merge-99999999">Earlier merge.</p>')
    assert C.strip_merge(new, "abcd1234") == (new, 0)


def test_merged_paragraphs_are_not_prose_for_the_link_passes():
    raw = gb(gb_p("Plain running text about monstera care."),
             '<!-- wp:paragraph {"className":"aeo-merged aeo-merge-1"} -->\n<p class="aeo-merged aeo-merge-1">Moved text.</p>\n<!-- /wp:paragraph -->')
    paras = [raw[pm.start():pm.end()] for pm, _ in fixer.prose_paragraphs(raw)]
    assert len(paras) == 1 and "Plain running" in paras[0]


# ---------------- self-links ----------------

def test_the_keepers_links_to_the_weak_post_are_unwrapped_and_put_back(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    keeper = KEEPER_RAW.replace("Monstera care starts with light and water.",
                                f'Monstera care starts with light and water; see our <a href="{_u("monstera-care-tips")}">care tips</a>.')
    site.posts[1]["raw"] = keeper
    _run()
    rec = _rec()
    assert rec["result"] == "merged" and len(rec["unlinked"]) == 1
    assert _u("monstera-care-tips") not in site.posts[1]["raw"] and "see our care tips." in site.posts[1]["raw"]
    assert C.unmerge(T._ctx(), Site(domain=DOM), _u("monstera-care-tips"))["result"] == "unmerged"
    assert site.posts[1]["raw"] == keeper


def test_internal_redirect_never_points_a_post_at_itself():
    keeper = _u("monstera-care")
    raw = gb(gb_p(f'See our <a href="{_u("monstera-care-tips")}">care tips</a> too.'))
    new, moved, *_ = fixer.rewrite_links(raw, keeper, {exact_key(_u("monstera-care-tips")): keeper})
    assert moved == 0 and new == raw


# ---------------- pruning and the holds ----------------

def test_prune_leaves_a_keeper_and_reads_its_saves(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    _run()
    assert _rec()["result"] == "merged"
    assert prune.engine_saves(DOM)[0].get(norm_url(_u("monstera-care")))
    ev = {"g16": {}, "grecent": {}, "bing": {}, "ga4": {}, "ai": {}}
    rows = {norm_url(_u("monstera-care")): {"url": _u("monstera-care"), "status": 200, "words": 300, "affiliate_links": 0,
                                            "published": "2024-01-10", "modified": "2024-06-01"}}
    picked, why = prune.select(Site(domain=DOM), DAY, rows, {}, ev, set(), set())
    assert picked == [] and why["keeper of a merge"] == 1


def test_the_holds_count_from_the_latest_keeper_save(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    _run()
    later = DAY + timedelta(days=10)
    ctx = Ctx(cfg=Config(sites=[Site(domain=DOM, auto_fix=[C.KIND])]), day=later, drafter=None, log=lambda *a: None, deliver=False)
    assert C.unmerge(ctx, Site(domain=DOM), _u("monstera-care-tips"))["result"] == "unmerged"
    own = [e for e in fixer.own_edits(Site(domain=DOM), later) if e["fix"] == "consolidate"]
    assert own and own[0]["date"] == str(later)
    days = {c["day"] for c in coord._derived(DOM) if c["detail"] == "consolidate"}
    assert days == {str(DAY), str(later)}
    assert _rec()["keeper_saves"][-1]["moved"] is False          # the unmerge kept the date (helper keep_modified)


# ---------------- nits ----------------

def test_a_path_over_300_characters_is_never_written(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    m = {"keeper": _u("monstera-care"), "weak": _u("x" * 320), "rule": "no traffic", "similarity": {}, "evidence": {}}
    rec = C.merge_one(T._ctx(), Site(domain=DOM), site, C.Redirects(site), m)
    assert "300 characters" in rec["detail"] and site.calls == []


def test_a_pair_undone_twice_is_left_to_the_owner(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    old = str(DAY - timedelta(days=30))
    store.write_json(store.data("consolidate", f"{DOM}.json"),
                     [{"id": f"r{i}", "date": old, "url": _u("monstera-care-tips"), "result": "reverted"} for i in range(C.MAX_REVERTS)])
    out = _run()
    assert out.get("applied", 0) == 0 and site.calls == []
    assert any((a.get("key") or "").startswith(f"consolidate-gaveup-{DOM}") for a in store.open_actions(DOM))


def test_a_weak_post_published_again_by_hand_is_never_touched(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    _run()
    site.posts[2]["status"] = "publish"         # the owner, in wp-admin
    calls = len(site.calls)
    out = _run()
    rec = _rec()
    assert out["owner_restored"] == 1 and rec["result"] == "owner_restored" and site.calls[calls:] == []
    assert any((a.get("key") or "") == f"consolidate-owner-{DOM}-2" for a in store.open_actions(DOM))
    assert norm_url(_u("monstera-care")) in C.active_keepers(DOM)      # its keeper still holds the words
    _run()
    assert _rec()["result"] == "owner_restored" and site.calls[calls:] == []
    # the owner can still take the sections out; the post itself is left as it is
    assert C.unmerge(T._ctx(), Site(domain=DOM), _u("monstera-care-tips"))["result"] == "unmerged"
    assert site.posts[1]["raw"] == KEEPER_RAW and ("status", 2, "publish") not in site.calls[calls:]
