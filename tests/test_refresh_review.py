"""Regressions from the 2026-11-30 review of content refreshes and owner decisions. No network."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from aeo import store
from aeo.modules import refresh as R
from tests.test_refresh import GUTENBERG, SITE_URLS, op

CLASSIC_SECTIONS = """<article class="ph-post">
<section><h2>Why air conditioning stresses houseplants</h2>
<p>Cold, dry air pulls moisture from thin leaves faster than roots can replace it.</p></section>
<section><h2>Humidity and maintenance tips</h2>
<p>Group plants together and check a hygrometer once a week in summer.</p></section>
<section aria-label="Relevant Amazon product picks" class="ph-clean"><p><strong>Affiliate disclosure:</strong> As an Amazon Associate we earn from qualifying purchases.</p>
<p>A small hygrometer helps. <a href="https://www.amazon.com/dp/B01H1R0K68?tag=papalex-ph-20">Check price on Amazon</a></p></section>
<section><h2>FAQ</h2><p>Plants near vents need the most care, because the airflow never stops.</p></section>
</article>"""


def test_a_classic_section_never_leaves_its_container():
    out = R.apply_op(CLASSIC_SECTIONS, op("remove_section", "Humidity and maintenance tips"), None)
    assert "Group plants together" not in out and "Affiliate disclosure" in out and "Check price on Amazon" in out
    assert out.count("<section") == out.count("</section>") == 4


def test_a_freeform_section_stops_at_the_next_block():
    raw = ("<h2>Repotting</h2>\n<p>Repot in spring when roots circle the pot.</p>\n\n"
           '<!-- wp:group {"layout":{"type":"constrained"}} -->\n<div class="wp-block-group"><!-- wp:paragraph -->\n'
           "<p>Grouped tips stay where they are.</p>\n<!-- /wp:paragraph --></div>\n<!-- /wp:group -->")
    out = R.apply_op(raw, op("remove_section", "Repotting"), None)
    assert out.lstrip().startswith("<!-- wp:group") and out.count("<!-- wp:group") == out.count("<!-- /wp:group -->") == 1


def test_classic_paragraphs_split_on_crlf_and_whitespace_lines():
    raw = "First paragraph about light levels here.\r\n \r\nSecond paragraph about watering in winter.\r\n\r\nThird paragraph stays."
    out = R.apply_op(raw, op("replace_paragraph", "Second paragraph about watering", "<p>Water less in winter.</p>"), None)
    assert "First paragraph about light levels here." in out and "Third paragraph stays." in out and "Water less in winter." in out


@pytest.mark.parametrize("raw", [
    "<ul><li>Bright indirect light keeps leaves compact and green</li></ul>",
    "<ul><li><p>Bright indirect light keeps leaves compact and green</p></li></ul>",
    "<table><tr><td>Bright indirect light keeps leaves compact and green</td></tr></table>",
])
def test_no_edits_inside_list_items_or_table_cells(raw):
    with pytest.raises(R.RefreshError, match="inside"):
        R.apply_op(raw, op("insert_after_paragraph", "Bright indirect light keeps leaves", "<p>New text here.</p>"), None)


@pytest.mark.parametrize("html, why", [
    ("Loose text <p>and a paragraph</p>", "outside a block"),
    ("<strong>bold at the top</strong>", "top level"),
    ("<p>ok</p><!-- wp:paragraph --><p>x</p><!-- /wp:paragraph -->", "comments"),
    ("<p>Buy now [aawp asin=B01]</p>", "shortcodes"),
])
def test_new_html_must_be_plain_blocks(html, why):
    assert any(why in p for p in R.check_html(html, None))


def test_remove_jsonld_keeps_other_scripts_in_the_same_block():
    raw = ('<!-- wp:html -->\n<script type="application/ld+json">{"@id":"#hermes-faq"}</script>\n'
           '<script type="application/ld+json">{"@type":"HowTo"}</script>\n<!-- /wp:html -->')
    out = R.apply_op(raw, op("remove_jsonld", "#hermes-faq"), None)
    assert "hermes" not in out and "HowTo" in out and "<!-- wp:html -->" in out


def test_a_product_box_is_small_but_a_whole_article_wrapper_is_not():
    filler = " ".join(["Philodendrons like bright indirect light near a window."] * 80)
    wrapped = (f'<article class="post"><p>{filler}</p><p>Move the pot gradually over a week.</p>'
               '<div class="picks"><p>Our pick for low light.</p><a href="https://amzn.to/x">Check price</a></div></article>')
    out = R.apply_op(wrapped, op("insert_after_paragraph", "Move the pot gradually over a week", "<p>Rotate it too.</p>"), None)
    assert "Rotate it too." in out
    with pytest.raises(R.RefreshError, match="product box"):
        R.apply_op(wrapped, op("insert_after_paragraph", "Our pick for low light", "<p>x y</p>"), None)


def test_a_published_refresh_is_recognised_and_never_applied_twice():
    spec = {"ops": [op("insert_after_paragraph", "Light drives photosynthesis",
                       "<p>Rotate the pot a quarter turn every week so every side gets light.</p>")]}
    once = R.apply_refresh(GUTENBERG, spec, SITE_URLS).raw
    assert not R.already_in(GUTENBERG, spec) and R.already_in(once, spec)


def test_new_content_for_an_approved_page_needs_approval_again(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    day = date(2026, 11, 30)
    spec = {"url": "https://plantastichaven.com/a/", "post_id": 7, "ops": [op("insert_after_paragraph", "x y z", "<p>a</p>")]}
    rec = R.add("plantastichaven.com", spec, day, "owner request", approved={"by": "owner", "on": "2026-11-30", "via": "chat"})
    assert rec["status"] == "approved"
    assert R.add("plantastichaven.com", spec, day, "owner request")["status"] == "approved"   # same content keeps it
    changed = R.add("plantastichaven.com", {**spec, "ops": [op("insert_after_paragraph", "x y z", "<p>b</p>")]}, day, "engine draft")
    assert changed["id"] == rec["id"] and changed["status"] == "drafted" and changed["approved"] is None


def test_refresh_ids_are_unique_per_site_and_ambiguous_ids_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    day = date(2026, 11, 30)
    a = R.add("plantastichaven.com", {"url": "https://plantastichaven.com/a/", "post_id": 7, "ops": []}, day, "x")
    b = R.add("frenchyfab.com", {"url": "https://frenchyfab.com/a/", "post_id": 7, "ops": []}, day, "x")
    assert a["id"] != b["id"] and a["id"].startswith("r-plantastichaven-7-") and b["id"].startswith("r-frenchyfab-7-")
    store.write_json(R._path("micegoneguide.com"), {"items": [{**a, "site": "micegoneguide.com", "url": "https://micegoneguide.com/a/"}]})
    assert R.find(a["id"]) is None                                            # the same id on two sites
    assert R.find(f"plantastichaven.com:{a['id']}")[0] == "plantastichaven.com"


def test_a_pause_decision_stops_writes_in_the_same_run(tmp_path, monkeypatch):
    from aeo import cli, control
    from aeo.config import Config, Site
    monkeypatch.setattr(store, "ROOT", tmp_path)
    cfg = Config(sites=[Site(domain="plantastichaven.com", name="P"), Site(domain="frenchyfab.com", name="F")], auto_fix=["faq_schema"])
    control.apply_settings(cfg)
    control.record("site", "frenchyfab.com", "pause", cfg=cfg)
    control.record("fix", "plantastichaven.com:faq_schema", "disable", cfg=cfg)
    store.write_json(store.path("control", "settings.json"), {"paused": [], "fixes": {}})   # as checked out before they applied
    sites = list(cfg.sites)
    ctx = SimpleNamespace(cfg=cfg, day=date(2026, 11, 30), log=lambda *_: None, deliver=False)
    res = cli.run_step("control", ctx, sites, SimpleNamespace())
    assert [s.domain for s in sites] == ["plantastichaven.com"] and res["paused"] == ["frenchyfab.com"]
    assert cfg.fixes_for(cfg.sites[0]) == []


def test_a_weekly_approval_waits_for_a_run_that_delivers(tmp_path, monkeypatch):
    from aeo import control
    from aeo.config import Config, Site
    monkeypatch.setattr(store, "ROOT", tmp_path)
    cfg = Config(sites=[Site(domain="plantastichaven.com", name="P")])
    control.record("weekly", "plantastichaven.com", "approve")
    ctx = SimpleNamespace(cfg=cfg, day=date(2026, 11, 30), deliver=False)
    assert control.apply(ctx, cfg, log=lambda *_: None) == [] and len(control.pending()) == 1
