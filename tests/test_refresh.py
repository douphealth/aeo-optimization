"""Content refreshes: the op engine on Gutenberg and classic posts, its guards, the queue and decisions. No network."""
from __future__ import annotations

from datetime import date

import pytest

from aeo import store
from aeo.modules import refresh as R
from aeo.wp import post_ids

SITE_URLS = {"plantastichaven.com/plant-light-requirements", "plantastichaven.com/philodendron-care"}
LIGHT = "https://plantastichaven.com/plant-light-requirements/"

GUTENBERG = """<!-- wp:paragraph -->
<p>If your philodendron is stretching, leaning or fading, light is the first thing to check. See our <a href="https://plantastichaven.com/philodendron-care/">care guide</a>.</p>
<!-- /wp:paragraph -->

<!-- wp:html -->
<div class="quick-picks"><p>Helpful picks</p><a href="https://amzn.to/abc123">Check price on Amazon</a></div>
<!-- /wp:html -->

<!-- wp:heading -->
<h2 class="wp-block-heading">Why light matters so much for philodendrons</h2>
<!-- /wp:heading -->

<!-- wp:paragraph -->
<p>Light drives photosynthesis, and a philodendron in a dim corner grows slowly and leggy.</p>
<!-- /wp:paragraph -->

<!-- wp:image {"id":12} -->
<figure class="wp-block-image"><img src="https://plantastichaven.com/wp-content/uploads/philo.jpg" alt=""/></figure>
<!-- /wp:image -->

<!-- wp:heading -->
<h2 class="wp-block-heading">Final takeaway</h2>
<!-- /wp:heading -->

<!-- wp:paragraph -->
<p>Most philodendrons do best in bright indirect light, and getting that one variable right solves most problems.</p>
<!-- /wp:paragraph -->

<!-- wp:html -->
<h2>Clear takeaway: philodendrons prefer bright indirect light</h2>
<p>Short answer: most philodendrons grow best in bright, indirect light.</p>
<h2>How to use this guide</h2>
<p>Use filtered light near an east window when possible.</p>
<script type="application/ld+json">{"@context":"https://schema.org","@type":"FAQPage","@id":"https://plantastichaven.com/philodendron-light-requirements/#hermes-faq","mainEntity":[]}</script>
<!-- /wp:html -->"""

CLASSIC = """<p class="kicker">PlantasticHaven care guide</p>
Plant images illustrate placement and care; they aren&#8217;t evidence of an AC tolerance experiment.

<h2>Why air conditioning stresses houseplants</h2>
Air conditioners pull moisture out of the air, so leaf tips dry out faster in a cooled room.

Keep pots at least a few feet from the vent.
<h2>Sources and editorial guardrails</h2>
<ul><li>University of New Hampshire Extension: humidity and houseplants</li></ul>
<h2>Explore related plant care guides</h2>
See <a href="https://plantastichaven.com/plant-light-requirements/">light needs</a>."""


def op(kind, match, html="", required=True, **kw):
    return {"op": kind, "match": match, "html": html, "required": required, **kw}


def test_visible_text_ignores_markup_entities_and_typography():
    raw = '<p>They aren&#8217;t <a href="x">really</a> &#8220;tough&#8221; &#8211; <!-- c -->plants</p>'
    assert R.visible(raw)[0].strip() == 'They aren\'t really "tough" - plants'
    assert R.find_text(raw, "aren’t really “tough” — plants")          # typographic input matches too
    assert not R.find_text(raw, "c plants")                            # comments are not text


def test_gutenberg_refresh_end_to_end():
    spec = {"ops": [
        op("replace_paragraph", "light is the first thing to check",
           '<p>Most philodendrons need bright, indirect light: a few feet from an east window is ideal. See our '
           '<a href="https://plantastichaven.com/philodendron-care/">care guide</a>.</p><p>Second paragraph.</p>'),
        op("insert_after_heading", "Why light matters so much for philodendrons",
           f'<p>Compare with <a href="{LIGHT}">plant light needs</a>.</p><ul><li>East: gentle morning sun</li></ul>'),
        op("insert_before_heading", "Final takeaway", "<h2>How far from a window?</h2><p>Within 3 to 6 feet of a bright window.</p>"),
        op("remove_section", "Clear takeaway: philodendrons prefer bright indirect light"),
        op("remove_section", "How to use this guide", required=False),
        op("remove_jsonld", "#hermes-faq"),
    ]}
    res = R.apply_refresh(GUTENBERG, spec, SITE_URLS)
    out = res.raw
    assert sorted(res.applied) == [0, 1, 2, 3, 4, 5] and not res.skipped
    assert "<!-- wp:paragraph -->\n<p>Most philodendrons need bright" in out
    assert "<!-- wp:paragraph -->\n<p>Second paragraph.</p>\n<!-- /wp:paragraph -->" in out
    assert '<!-- wp:heading -->\n<h2 class="wp-block-heading">How far from a window?</h2>' in out
    assert "<!-- wp:html -->\n<ul><li>East: gentle morning sun</li></ul>\n<!-- /wp:html -->" in out
    assert "hermes-faq" not in out and "Clear takeaway" not in out and "How to use this guide" not in out
    assert out.count("<!-- wp:html -->") == out.count("<!-- /wp:html -->") == 2   # the emptied HTML block is gone
    assert "https://amzn.to/abc123" in out and "philo.jpg" in out                 # monetization and images kept
    assert "How far from a window?" in res.added_headings and "How to use this guide" in res.removed_headings
    assert "light is the first thing" not in out


def test_classic_refresh_with_entities_and_autop_paragraphs():
    spec = {"ops": [
        op("replace_paragraph", "aren't evidence of an AC tolerance experiment",
           "<p>The photos show typical placements: a few feet from the vent, out of the cold airflow, near bright light.</p>"),
        op("replace_paragraph", "Air conditioners pull moisture out of the air",
           "<p>Air conditioners pull moisture out of the air, often down to 30 to 40% relative humidity.</p>"),
        op("replace_heading", "Sources and editorial guardrails", "<h2>Sources</h2>"),
    ]}
    res = R.apply_refresh(CLASSIC, spec, SITE_URLS)
    assert "<p>The photos show typical placements: a few feet" in res.raw and "evidence" not in res.raw
    assert "30 to 40% relative humidity" in res.raw and "<!-- wp:" not in res.raw
    assert "<h2>Sources</h2>" in res.raw and "Keep pots at least a few feet from the vent." in res.raw


@pytest.mark.parametrize("bad, why", [
    (op("replace_paragraph", "Helpful picks", "<p>x y z</p>"), "product box"),
    (op("insert_after_paragraph", "Helpful picks", "<p>x y z</p>"), "product box"),
    (op("replace_paragraph", "Light drives photosynthesis", '<p>See <a href="https://example.org/">this</a>.</p>'), "live URLs"),
    (op("replace_paragraph", "Light drives photosynthesis", '<p class="x">styled</p>'), "attribute class"),
    (op("replace_paragraph", "Light drives photosynthesis", "<p>ok</p><script>x</script>"), "not allowed"),
    (op("replace_paragraph", "light", "<p>too vague</p>"), "paragraphs contain"),
    (op("replace_paragraph", "light is the first thing to check", "<p>drops the care guide link</p>"), "drops links"),
    (op("remove_section", "Why light matters so much for philodendrons"), "image"),
])
def test_unsafe_ops_are_refused(bad, why):
    with pytest.raises(R.RefreshError, match=why):
        R.apply_refresh(GUTENBERG, {"ops": [bad]}, SITE_URLS)


def test_optional_ops_are_skipped_and_stale_anchors_reported():
    spec = {"ops": [op("insert_after_paragraph", "Light drives photosynthesis", "<p>Rotate the pot every week or two.</p>"),
                    op("remove_paragraph", "this text is not on the page at all", required=False)]}
    res = R.apply_refresh(GUTENBERG, spec, SITE_URLS)
    assert res.applied == [0] and res.skipped[0]["op"] == 2       # 1-based, like the dashboard's "Edit N"
    with pytest.raises(R.Stale):
        R.apply_refresh(GUTENBERG, {"ops": [op("replace_heading", "A heading that was renamed", "<h2>x</h2>")]}, SITE_URLS)


def test_the_post_may_not_shrink():
    spec = {"ops": [op("remove_jsonld", "#hermes-faq"), op("remove_section", "Final takeaway", allow_drop=[]),
                    op("remove_section", "Clear takeaway: philodendrons prefer bright indirect light"),
                    op("remove_section", "How to use this guide")]}
    with pytest.raises(R.RefreshError, match="shrink"):
        R.apply_refresh(GUTENBERG.replace("Light drives photosynthesis, and a philodendron in a dim corner grows slowly and leggy.", "Light."),
                        spec, SITE_URLS)


def test_post_ids_from_custom_permalink_page():
    html = ('<html><head><link rel="shortlink" href="https://plantastichaven.com/?p=3442" /></head>'
            '<body class="post-template-default single single-post postid-3442 ast-page-builder">')
    assert post_ids(html) == [("posts", 3442), ("pages", 3442)]
    assert post_ids('<body class="page-template page page-id-8">') == [("pages", 8)]


def test_queue_add_decide_and_waiting_for_wordpress(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    day = date(2026, 11, 30)
    spec = {"url": "https://plantastichaven.com/philodendron-light-requirements/", "post_id": 3426, "why": "w",
            "target_queries": ["q"], "seo_title": "T", "meta_description": "D", "seo_current": {"title": "Old"},
            "ops": [op("insert_after_paragraph", "Light drives photosynthesis", "<p>More.</p>")], "sources": []}
    rec = R.add("plantastichaven.com", spec, day, "engine draft")
    assert rec["status"] == "drafted" and rec["id"] == "r-plantastichaven-3426-20261130"
    assert rec["manual"] == ["Yoast SEO title → T", "Yoast meta description → D"]
    assert R.decide(rec["id"], "approve", day, by="me", via="dashboard").startswith("r-plantastichaven-3426-20261130 awaiting: blocked")
    assert R.decide(rec["id"], "approve", day, by="me", via="dashboard", note='{"fact_checked": true}') == "r-plantastichaven-3426-20261130 approved"
    assert R.decide(rec["id"], "approve", day) == "r-plantastichaven-3426-20261130 is approved"
    again = R.add("plantastichaven.com", spec, day, "owner request")          # same page: updates, no duplicate
    assert again["id"] == rec["id"] and len(R.load("plantastichaven.com")) == 1
    assert [h["event"] for h in R.load("plantastichaven.com")[0]["history"]] == ["drafted", "approval blocked", "approved", "updated"]
    assert R.decide(rec["id"], "reject", day) == "r-plantastichaven-3426-20261130 rejected"
    assert R.decide("r-nope", "approve", day).startswith("no single refresh r-nope")


def test_decisions_apply_once_and_switches_override_sites_yaml(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from aeo import control
    from aeo.config import Config, Site
    monkeypatch.setattr(store, "ROOT", tmp_path)
    day = date(2026, 11, 30)
    rec = R.add("plantastichaven.com", {"url": "https://plantastichaven.com/a/", "post_id": 7, "ops": []}, day, "engine draft")
    store.write_json(store.data("actions.json"), [{"id": 4, "site": "plantastichaven.com", "action": "x", "status": "open"}])
    cfg = Config(sites=[Site(domain="plantastichaven.com", name="P"), Site(domain="frenchyfab.com", name="F")], auto_fix=["faq_schema"])
    ctx = SimpleNamespace(day=day, cfg=cfg)
    control.record("refresh", rec["id"], "approve", by="me@x.com", note='{"fact_checked": true}')   # C3: the fact check is required
    control.record("action", "4", "done")
    control.record("site", "frenchyfab.com", "pause")
    control.record("fix", "plantastichaven.com:refresh", "enable", cfg=cfg)
    with pytest.raises(ValueError):
        control.record("refresh", rec["id"], "publish")
    assert len(control.pending()) == 4
    out = control.apply(ctx, cfg, log=lambda *_: None)
    assert sorted(r["result"] for r in out) == sorted([f"{rec['id']} approved", "action 4 closed", "frenchyfab.com paused",
                                                      "plantastichaven.com:refresh enabled"])
    assert len(list(store.path("control", "decisions").glob("*.json"))) == 4        # one file per decision
    assert control.pending() == [] and control.apply(ctx, cfg, log=lambda *_: None) == []      # applied once
    assert R.load("plantastichaven.com")[0]["approved"]["by"] == "me@x.com"
    assert control.apply_settings(cfg) == {"frenchyfab.com"}
    assert cfg.fixes_for(cfg.sites[0]) == ["faq_schema", "refresh"] and cfg.fixes_for(cfg.sites[1]) == ["faq_schema"]
    control.record("site", "frenchyfab.com", "resume")
    assert control.settings()["paused"] == []


@pytest.mark.parametrize("has_key", [False, True])
def test_monday_drafting_runs_with_the_real_drafter(tmp_path, monkeypatch, has_key):
    """The Monday branch (draft_new) must run with the real Drafter, key or no key: a TypeError here once
    stopped the refresh step on every site after the publishing part."""
    from types import SimpleNamespace
    from aeo import llm
    from aeo.config import Site
    from aeo.modules import Ctx

    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(llm, "has_credentials", lambda: has_key)
    cfg = SimpleNamespace(fixes_for=lambda site: [], owner="owner")
    ctx = Ctx(cfg=cfg, day=date(2026, 11, 30), drafter=llm.Drafter(), log=lambda *a: None)
    out = R.run(ctx, Site(domain="example.com", name="E", wordpress=False), apply=True, draft_new=True)
    assert out == {"previewed": 0, "published": 0, "drafted": 0, "waiting": 0, "errors": 0}
