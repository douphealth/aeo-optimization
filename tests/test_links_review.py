"""Regression tests for the internal-link review: each pins a defect found before the fixer went live."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from aeo import store
from aeo.config import Config, Site, norm_url
from aeo.modules import fixer
from tests.test_links_corpus import DAY, FakeWP, SITE, _anchors

TARGET = "https://example.com/silver-sword/"


class LiveWP(FakeWP):
    """A save changes what every later read returns, as on a real site."""

    def save(self, kind, post_id, content, **kw):
        super().save(kind, post_id, content)
        for p in self.posts:
            if p["id"] == post_id and p["kind"] == kind:
                p["raw"] = content
        return content


def test_a_link_never_writes_over_a_fix_saved_earlier_in_the_run(tmp_path, monkeypatch):
    from aeo.http import Fetched
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(fixer, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(fixer, "validate_plan", lambda actions: {"status": "ready"})
    monkeypatch.setattr(fixer.time, "sleep", lambda s: None)
    post = {"kind": "posts", "id": 3, "link": "https://example.com/rare-varieties/", "modified": "",
            "raw": "<p>The Philodendron Silver Sword turns silver.</p><h2>FAQ</h2><p>Q?</p>"}
    wp = LiveWP([post])
    wp.features = frozenset({"keep_modified"})    # v25 (C36.E): without the helper a new link waits
    monkeypatch.setattr(fixer, "WordPress", lambda domain: wp)
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua: Fetched(url=url, status=200, text=wp.posts[0]["raw"]))
    store.write_json(store.data("audit", "example.com.json"), {norm_url(post["link"]): {
        "url": post["link"], "demand": 5, "issues": [{"auto": "faq_schema"}],
        "faq_pairs": [{"q": "Does it climb?", "a": "Yes."}, {"q": "Light?", "a": "Bright."}]}})
    store.write_json(store.data("links", "example.com.json"), {"suggestions": [
        {"target": TARGET, "anchors": ["Philodendron Silver Sword"], "sources": [{"url": post["link"]}]}]})
    ctx = SimpleNamespace(cfg=Config(sites=[SITE], auto_fix=["faq_schema", "internal_links"]), day=DAY, log=lambda *a: None, owner="owner")
    out = fixer.run(ctx, SITE, apply=True)
    # both changes go into one save of the fresh copy: one backup naming both, one record each
    assert [(r["fix"], r["result"]) for r in out["log"]] == [("faq_schema", "live"), ("internal_links", "live")]
    assert "FAQPage" in wp.posts[0]["raw"] and "aeo-link" in wp.posts[0]["raw"] and len(wp.saved) == 1
    assert fixer.read_backup(store.path("backups", "example.com", f"3-{DAY}-faq_schema+internal_links.html.gz")) ==         "<p>The Philodendron Silver Sword turns silver.</p><h2>FAQ</h2><p>Q?</p>"
    assert all(r["batch"] == ["faq_schema", "internal_links"] for r in out["log"])


def test_the_link_is_made_in_a_fresh_copy_of_the_post(tmp_path, monkeypatch):
    """The run's opening read only says where to look: the edit is made in the post as it is now."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    post = {"kind": "posts", "id": 3, "link": "https://example.com/rare-varieties/", "modified": "",
            "raw": "<p>The Philodendron Silver Sword turns silver.</p>"}
    wp = LiveWP([dict(post)])
    corpus = fixer.site_posts(wp)
    wp.posts[0]["raw"] += "<p>Added by the editor after the run began.</p>"
    job = {"target": TARGET, "anchors": ["Philodendron Silver Sword"], "sources": []}
    monkeypatch.setattr(fixer.time, "sleep", lambda s: None)
    from aeo.http import Fetched
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua: Fetched(url=url, status=200, text=""))
    rec = fixer.link_one(SimpleNamespace(day=DAY), SITE, wp, job, True, set(), corpus, rank=lambda k: 0.0)
    assert rec["result"] == "saved" and "Added by the editor" in wp.posts[0]["raw"] and "aeo-link" in wp.posts[0]["raw"]


ACE_BOX = ('<div class="ace-quick-picks" data-asins="B01,B02"><p style="font-weight:700">Helpful picks for French Bulldog '
           'Behavior Problems</p><ul><li><a rel="sponsored nofollow" href="https://www.amazon.com/dp/B01?tag=x-20">Harness</a></li></ul></div>')


@pytest.mark.parametrize("before, why", [
    (ACE_BOX, "Amazon picks box"),
    ('<aside class="tip"><p>French Bulldog Behavior Problems start young.</p></aside>', "callout"),
    ('<blockquote><p>French Bulldog Behavior Problems are common, the vet said.</p></blockquote>', "quote"),
    ('<p class="muted">Sources: AKC, French Bulldog Behavior Problems (2024).</p>', "reference class"),
    ('<p>[3] Smith, French Bulldog Behavior Problems (Vet Press, 2024).</p>', "numbered reference"),
    ('<h2>References</h2><p>French Bulldog Behavior Problems, a survey.</p><h2>More</h2>', "under a References heading"),
    ('<p>See French Bulldog Behavior Problems <a rel="sponsored" href="https://amzn.to/x">on Amazon</a>.</p>', "paragraph with an affiliate link"),
])
def test_links_go_only_into_the_articles_own_running_text(before, why):
    raw = before + "<p>Most French Bulldog Behavior Problems come from boredom.</p>"
    new, _ = fixer.insert_link(raw, "https://example.com/behavior/", ["French Bulldog Behavior Problems"])
    assert new.startswith(before), why
    assert '<p>Most <a class="aeo-link" href="https://example.com/behavior/">French Bulldog Behavior Problems</a> come' in new


def test_a_wrapper_around_the_whole_article_is_not_a_product_box():
    raw = ('<div class="post-wrap"><p>Most French Bulldog Behavior Problems come from boredom and a lot of other things.</p>'
           + "<p>Filler text about daily routines and walks.</p>" * 6
           + '<p>A harness <a rel="sponsored" href="https://www.amazon.com/dp/B01?tag=x-20">here</a>.</p></div>')
    assert fixer.insert_link(raw, "https://example.com/behavior/", ["French Bulldog Behavior Problems"])


def test_a_shorter_name_needs_the_words_it_dropped_in_the_same_paragraph():
    ctx = {}
    a = _anchors_ctx("Philodendron Pink Princess Care", ctx, others=["Philodendron Light Requirements"], common={"philodendron", "care"})
    assert "Pink Princess" in a and ctx["Pink Princess"] == ["Philodendron"]
    raw = "<p>The Pink Princess sold out.</p><p>My philodendron collection grew; the Pink Princess leads it.</p>"
    new, _ = fixer.insert_link(raw, "https://example.com/pp/", ["Pink Princess"], context=ctx)
    assert new.startswith("<p>The Pink Princess sold out.</p>") and 'the <a class="aeo-link" href="https://example.com/pp/">Pink Princess</a> leads' in new
    # "Content marketing success" never becomes a link to "Affiliate Marketing Success"
    ctx2 = {}
    a2 = _anchors_ctx("Affiliate Marketing Success", ctx2, others=["Affiliate Programs"], common={"affiliate", "marketing"})
    assert "Marketing Success" not in a2 or ctx2.get("Marketing Success") == ["Affiliate"]
    assert fixer.insert_link("<p>Content marketing success needs a plan.</p>", "https://example.com/ams/", a2, context=ctx2) is None


def _anchors_ctx(title, ctx, **kw):
    from aeo.modules.links import anchors_for
    from aeo.score import key_terms
    other_terms = [set(key_terms(t)) for t in kw.get("others", ())]
    common = kw.get("common", set())
    return anchors_for({"title": title, "h1": ""}, [], [], distinctive=lambda t: t not in common,
                       unique=lambda ph: not any(set(key_terms(ph)) <= ts for ts in other_terms), context=ctx)


def test_a_shorter_name_never_stops_inside_the_name():
    a = _anchors("Blue House Plants", others=["Yellow House Plants"], common={"house", "plant"})
    assert "Blue House" not in a
    a = _anchors("String of Pearls Plant Care", others=["Spider Plant Care"], common={"plant", "care"})
    assert "String of Pearls" in a
    a = _anchors("World War II Writing Prompts", others=["Victorian Era Writing Prompts"], common={"writing", "prompt"})
    assert "World War II" in a and "World War" not in a


def test_a_title_head_must_not_name_another_pages_topic():
    a = _anchors("Strength Training for Runners: Risks for Beginners", others=["Cross-Training & Strength Training for Runners"],
                 common={"runner", "training"})
    assert "Strength Training for Runners" not in a


@pytest.mark.parametrize("path, source", [
    ("/review-methodology/", False), ("/review-methodology/testing-log/", False), ("/corrections-policy/", False),
    ("/medical-disclaimer/", False), ("/safety-disclaimer-micegoneguide/", False), ("/ai-assisted-content-policy/", False),
    ("/refund-policy/", False), ("/about-the-editor/", False), ("/editorial-standards/", False), ("/prompt-testing-methodology/", False),
    ("/nutrition/everything-you-need-to-know-about-leptin-and-weight-loss/", True), ("/the-truth-about-zodiac-signs/", True),
])
def test_pages_about_the_site_are_never_link_sources(path, source):
    assert (fixer.NOT_A_LINK_SOURCE.search(path) is None) == source


def test_pages_google_rejected_are_not_sources():
    wp = FakeWP([{"kind": "posts", "id": 1, "link": "https://example.com/old/", "modified": "", "raw": "<p>x</p>"},
                 {"kind": "posts", "id": 2, "link": "https://example.com/new/", "modified": "", "raw": "<p>y</p>"}])
    assert set(fixer.site_posts(wp, exclude={norm_url("https://example.com/old/")})) == {norm_url("https://example.com/new/")}


def test_a_failed_post_listing_never_parks_a_target(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(fixer, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(fixer, "validate_plan", lambda actions: {"status": "ready"})

    class Broken(FakeWP):
        def all_posts(self):
            raise RuntimeError("HTTP 502 on page 3")
            yield
    monkeypatch.setattr(fixer, "WordPress", lambda domain: Broken([]))
    store.write_json(store.data("links", "example.com.json"), {"suggestions": [{"target": TARGET, "anchors": ["Silver Sword"], "sources": []}]})
    ctx = SimpleNamespace(cfg=Config(sites=[SITE], auto_fix=["internal_links"]), day=DAY, log=lambda *a: None, owner="owner")
    out = fixer.run(ctx, SITE, apply=True)
    assert [r["result"] for r in out["log"]] == ["deferred"]
    assert [j["target"] for j in fixer.plan(ctx, SITE, ["internal_links"])] == [TARGET]   # tried again next run
