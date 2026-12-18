"""v26 (C37.C): prune and consolidate read WordPress revisions only for pages they could act on today.

2026-12-18: prune spent 42.1 s and 18 requests on affiliatemarketingforsuccess.com reading the revisions of two pages
with GA4 visits (16 and 18 in 90 days), which the GA4 gate leaves anyway, on a day the site had no free write slot
(site_7d until 12-23)."""
from __future__ import annotations

from aeo import limits
from aeo.config import Site, norm_url
from aeo.modules import prune

from test_v6_ops import DOM, EDIT_DAY, _ctx, _home, _plan, _row, _u, _writer
from test_v8_gates import PROSE, T2, T_OLD, ReviewWP


def test_edit_review_leaves_out_pages_with_ga4_visits(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, [_row("dead0", modified=str(EDIT_DAY)), _row("dead1", modified=str(EDIT_DAY))],
          ga4_rows=[{"page": "/dead0/", "sessions": 5, "views": 9}])
    assert _plan()["edit_review"] == [_u("dead1")]


def test_edit_review_keeps_ga4_pages_while_only_ga4_data_is_missing(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, [_row("dead0", modified=str(EDIT_DAY))], ga4=False)
    p = _plan()
    assert p["blockers"] and all(b.startswith(("no GA4", "GA4")) for b in p["blockers"])
    assert p["edit_review"] == [_u("dead0")]


def test_prune_reads_no_revisions_when_no_write_slot_is_free(tmp_path, monkeypatch):
    box = PROSE + '<div class="aawp"><p>Our pick: the ceramic pot</p></div>'
    wp = ReviewWP([(T_OLD, PROSE), (T2, box)])
    _writer(tmp_path, monkeypatch, wp=wp, rows=[_row("dead0", modified=str(EDIT_DAY))])
    monkeypatch.setattr(limits, "free_slots", lambda domain, *a, **k: {"free": 0, "code": "site_7d",
                                                                      "frees_on": "2026-12-23", "frees_at": ""})
    out = prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert wp.reads == 0 and "revision_review" not in out and out["applied"] == 0
    assert "site_7d" in out["revision_review_wait"] or "2026-12-23" in out["revision_review_wait"]
    assert norm_url(_u("dead0")) not in prune.reviews(DOM)          # nothing judged, nothing stored


def test_similar_pairs_scores_text_only_for_titles_that_could_pass(monkeypatch):
    """consolidate.similar_pairs took 19.1 s of CPU on gearuptofit.com's 468 posts (2026-12-18): the two TF-IDF cosines
    ran for nearly every candidate pair before the title overlap, without which no pair can pass."""
    from aeo.modules import consolidate as C
    from aeo.modules.links import TfIdf
    words = ["kettlebell", "rowing", "sourdough", "orchid", "telescope", "kayak", "violin", "espresso", "falcon",
             "glacier", "harbor", "lantern", "meadow", "nebula", "origami", "pepper", "quartz", "saffron", "tundra", "walnut"]
    body = "strength training plan weekly sets rest progression warm up mobility recovery " * 6
    other = ["anchor", "bramble", "cobalt", "dune", "ember", "fjord", "garnet", "heron", "indigo", "juniper", "kelp",
             "lichen", "marble", "nutmeg", "onyx", "pumice", "quill", "russet", "sorrel", "thistle"]
    posts = {f"p{i:02d}": {"title": f"{words[i]} {other[i]}", "heads": ["Plan"], "paras": [body]} for i in range(20)}
    calls = []
    real = TfIdf.cosine
    monkeypatch.setattr(TfIdf, "cosine", staticmethod(lambda a, b: calls.append(1) or real(a, b)))
    assert C.similar_pairs(posts, {}) == {}
    assert calls == []           # origin/main: 2 cosines for each of the 190 pairs
    # a pair whose titles agree is still scored and passes by the same gates
    posts["p00"]["title"], posts["p01"]["title"] = "Kettlebell rowing plan for beginners", "Kettlebell rowing plan for starters"
    got = C.similar_pairs(posts, {})
    assert ("p00", "p01") in got and calls
