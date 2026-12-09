"""Review 7, group C: regressions for findings 6, 7, 8/23, 24, 31, 32, 41, 42, 43 and 53 (WordPress helper and
installer, affiliate links, engine saves, publish-to-index, review markup, site signals). No network."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import requests

from aeo import quality, store
from aeo.config import norm_url
from aeo.discover import Robots, SitemapEntry
from aeo.http import Fetched
from aeo.modules import fixer, publish_index
from aeo.page import AFFILIATE_HOST, is_affiliate, parse
from aeo.score import ISSUES, audit, review_author_problems
from aeo.searchdata import SearchData
from aeo.wp import WordPress, sanitizer_changes
from tests.test_fixer_2026 import AMZ, HELPER_V, ROOT, FakeWP, Resp, Session, SiteSession, _installer, _post, _row, _setup
from tests.test_fixer_2026 import SITE as WP_SITE
from tests.test_quality_2026 import DAY, FILLER, SITE, _ctx, ctx_for, html

PHP = (ROOT / "infra" / "wordpress" / "aeo-engine-helper.php").read_text(encoding="utf-8")


# ---------------- 8 / 23: a network's company site is a citation, only tracking endpoints are affiliate links ----------------

CITATIONS = ["https://impact.com/", "https://impact.com/case-studies/", "https://impact.com/partnerships/types-of-affiliate-publishers/",
             "https://partnerstack.com/", "https://www.partnerstack.com/blog/", "https://www.shareasale.com/",
             "https://blog.shareasale.com/2025/tips/", "https://www.shareasale.com/info/", "https://www.avantlink.com/",
             "https://www.linksynergy.com/", "https://cli.linksynergy.com/cli/publisher/home.php", "https://aws.amazon.com/s3/",
             "https://affiliate-program.amazon.com/help/", "https://sellercentral.amazon.co.uk/"]
TRACKING = ["https://www.amazon.com/dp/B01", AMZ, "https://smile.amazon.com/dp/B2", "https://amzn.to/x",
            "https://acme.sjv.io/c/1/2/3", "https://impact.pxf.io/c/1/2/3", "https://acme.7eer.net/c/1/2/3",
            "https://www.shareasale.com/r.cfm?b=1&u=2&m=3", "https://shareasale.com/m-pr.cfm?merchantID=1",
            "https://www.avantlink.com/click.php?tt=cl&mi=1", "https://click.linksynergy.com/deeplink?id=x&mid=1",
            "https://geni.us/abc", "https://go.skimresources.com/?id=1", "https://acme.partnerlinks.io/abc",
            "https://www.anrdoezrs.net/click-1-2", "https://prf.hn/click/camref:1"]


def test_network_company_sites_are_citations_and_tracking_endpoints_affiliate_links():
    for u in CITATIONS:
        assert not is_affiliate(u, "example.com"), u
    for u in TRACKING:
        assert is_affiliate(u, "example.com"), u
    assert is_affiliate("https://www.example.com/go/widget/", "example.com") and not is_affiliate("https://other.com/go/x", "example.com")
    # the fixer decides with the audit's own definition, link for link
    for u in CITATIONS + TRACKING:
        assert (fixer.affiliate_href(u, "https://example.com/post/") is not None) == is_affiliate(u, "example.com"), u
    # host-only callers (a refresh never removes a possible affiliate link) still see the networks' shared hosts
    assert AFFILIATE_HOST.search("shareasale.com") and AFFILIATE_HOST.search("avantlink.com")
    assert not any(AFFILIATE_HOST.search(h) for h in ("impact.com", "partnerstack.com", "linksynergy.com"))


def test_the_impact_review_page_keeps_its_citations_unlabelled():
    url = "https://example.com/review/impact-affiliate-network-review/"
    body = ('<p><a href="https://impact.com/">Explore impact.com</a> or read <a href="https://impact.com/case-studies/">impact.com '
            'case studies</a> and <a href="https://impact.com/">impact.com — official platform</a>.</p>'
            '<p>Join through <a href="https://impact.pxf.io/c/123/456/789">our partner link</a>.</p>')
    new, n, hrefs, _ = fixer.sponsor_links(body, url)
    assert n == 1 and hrefs == ["https://impact.pxf.io/c/123/456/789"]
    assert new.count('rel="sponsored"') == 1 and '<a href="https://impact.com/">Explore impact.com</a>' in new
    p = parse(url, html(FILLER + body))
    assert (p.affiliate_links, p.affiliate_unsponsored, p.affiliate_hosts) == (1, 1, ["impact.pxf.io"])
    assert "impact.com" in p.citation_domains
    citations_only = parse(url, html(FILLER + body.split("<p>Join")[0]))
    assert citations_only.affiliate_links == 0 and "affiliate_unsponsored" not in audit(citations_only, ctx_for()).codes()


# ---------------- 43: related-post thumbnails are other posts' images ----------------

def test_related_post_thumbnails_are_not_the_pages_own_photos():
    url = "https://example.com/review/katteb-review/"
    thumb = '<a href="https://example.com/review/other/"><img src="https://example.com/wp-content/uploads/2026/10/other-150x150.jpg" width="150" height="150" alt="x"></a>'
    blocks = [f'<div class="relpost-thumb-wrapper"><div class="relpost-thumb-container"><div class="relpost-block-single">{thumb}</div></div></div>',
              f'<div id="jp-relatedposts" class="jp-relatedposts">{thumb}</div>',
              f'<div class="yarpp yarpp-related">{thumb}</div>', f'<div class="crp_related">{thumb}</div>',
              f'<section class="rp4wp-related-posts">{thumb}</section>']
    for block in blocks:
        p = parse(url, html(FILLER + block))
        assert p.images_own == 0 and p.images == 0, block
    own = parse(url, html(FILLER + '<img src="https://example.com/wp-content/uploads/2026/10/our-test-rig.jpg" alt="rig">' + blocks[0]))
    assert own.images_own == 1 and own.word_count > 500   # the copy itself is untouched


# ---------------- 41: Google takes a Person or an Organization as a review's author ----------------

def test_review_author_may_be_an_organization_with_a_real_name():
    assert review_author_problems("Organization", "Editorial Team") == []
    assert review_author_problems("Person", "Ana Lima") == review_author_problems("NewsMediaOrganization", "Daily Gear") == []
    assert review_author_problems("", "") == ["a Review has no author"]
    assert "no name" in review_author_problems("Person", "")[0]
    assert "120 characters" in review_author_problems("Organization", "A" * 120)[0]
    assert "reads like an offer" in review_author_problems("Organization", "50% off until Saturday")[0]
    assert "not a Person or Organization" in review_author_problems("WebSite", "Example")[0]
    assert "Person author" not in ISSUES["review_markup_invalid"]["fix"] and "Person or Organization" in ISSUES["review_markup_invalid"]["fix"]
    url = "https://example.com/review/copy-ai-vs-katteb/"

    def page(author):
        product = {"@context": "https://schema.org", "@type": "Product", "name": "Copy.ai",
                   "review": {"@type": "Review", "author": author, "reviewRating": {"@type": "Rating", "ratingValue": 4}}}
        return parse(url, html(FILLER, head=f'<script type="application/ld+json">{json.dumps(product)}</script>'))

    assert "review_markup_invalid" not in audit(page({"@type": "Organization", "name": "Editorial Team"}), ctx_for()).codes()
    long = audit(page({"@type": "Person", "name": "Ana " * 30}), ctx_for())
    assert any(i.code == "review_markup_invalid" and "characters" in i.message for i in long.issues)


# ---------------- 42: author bio pages and a day without fetched pages ----------------

def test_a_byline_bio_page_counts_and_link_only_signals_survive_a_day_without_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    bio = "https://example.com/about-ana-lima-lead-editor/"
    store.write_rows(store.data("audit", "example.com.json"), {"example.com/post": {"url": "https://example.com/post/", "author_url": bio}})
    sitemap = {u: SitemapEntry(u, "2026-11-01") for u in ("https://example.com/post/", "https://example.com/about/")}
    sd = SearchData("example.com")
    quality.run(SimpleNamespace(day=DAY, log=lambda *a: None), SITE, sitemap, {bio, "https://example.com/contact/"}, sd)
    first = store.read_json(store.data("quality", "example.com.json"))["site_signals"]
    assert first == {"about": True, "editorial_policy": False, "author_pages": True, "contact": True}
    # next day the host walled every fetch: only the sitemap was read, which lists neither the contact page nor bylines
    quality.run(SimpleNamespace(day=DAY + timedelta(days=1), log=lambda *a: None), SITE, sitemap, set(), sd)
    assert store.read_json(store.data("quality", "example.com.json"))["site_signals"] == first
    # an outside profile or the home page is no author page on the site; a fresh crawl still reads a missing page as missing
    store.write_rows(store.data("audit", "example.com.json"), {
        "example.com/a": {"url": "https://example.com/a/", "author_url": "https://www.linkedin.com/in/ana"},
        "example.com/b": {"url": "https://example.com/b/", "author_url": "https://example.com/"}})
    signals = quality.site_trust(SITE, sitemap, {"https://example.com/b/"}, store.read_json(store.data("audit", "example.com.json")), first)
    assert signals["author_pages"] is False and signals["contact"] is False


# ---------------- 31 / 24: which engine saves can explain a moved lastmod ----------------

def test_engine_saves_count_unverified_saves_and_leave_out_kept_dates(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    recs = [("a", "affiliate_rel", "unverified", None), ("b", "internal_links", "live", True), ("c", "internal_links", "live", None),
            ("d", "faq_schema", "unconfirmed", False), ("e", "refresh", "live", None), ("f", "affiliate_rel", "skipped", None)]
    store.write_json(store.data("fixes", "example.com.json"),
                     [{"date": "2026-11-30", "url": f"https://example.com/post-{k}/", "fix": f, "result": r, "kept_modified": kept}
                      for k, f, r, kept in recs])
    assert set(quality.SAVED) == set(fixer.COUNTED)
    assert set(quality.engine_saves("example.com", "2026-11-01")) == {"example.com/post-a", "example.com/post-c", "example.com/post-d"}
    sitemap = {f"https://example.com/post-{k}/": SitemapEntry(f"https://example.com/post-{k}/", "2026-11-30T12:00:00+00:00",
                                                             "https://example.com/post-sitemap.xml") for k in "abcdef"}
    day = next(d for d in quality.edit_velocity(SITE, sitemap, DAY)["days"] if d["date"] == "2026-11-30")
    assert day["modified"] == 6 and day["engine"] == 3     # a (walled re-check), c, d; never the kept date (b)


def _publish_env(monkeypatch, tmp_path, sitemap: dict, answers: dict | None = None):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    page = html(FILLER)
    seen, inspected = [], []

    def inspect(site, urls, log=print):
        inspected.append(list(urls))
        return {u: (answers or {}).get(u, "indexed") for u in urls}

    monkeypatch.setattr(publish_index, "read_robots", lambda site: Robots(status=200))
    monkeypatch.setattr(publish_index, "read_sitemaps", lambda site, robots: sitemap)
    monkeypatch.setattr(publish_index, "fetch_as", lambda url, ua, **kw: seen.append(url) or Fetched(
        url=url, status=200, final_url=url, text=page.replace("<head>", f'<head><link rel="canonical" href="{url}">'), headers={"content-type": "text/html"}))
    monkeypatch.setattr(publish_index, "fetch", lambda url, **kw: Fetched(url=url, status=200, final_url=url, headers={"content-type": "text/html"}))
    monkeypatch.setattr(publish_index, "pmap", lambda fn, items, workers=1: [fn(i) for i in items])
    monkeypatch.setattr(publish_index, "inspect", inspect)
    monkeypatch.setattr(publish_index, "publish", lambda ctx, module, site, lines: {"lines": lines})
    return seen, inspected


def test_a_real_edit_after_an_engine_save_is_a_publication(tmp_path, monkeypatch):
    old, other, fresh = "https://example.com/old-post/", "https://example.com/other/", "https://example.com/fresh/"
    sitemap = {old: SitemapEntry(old, "2026-12-01T11:00:00+00:00"), other: SitemapEntry(other, "2026-12-01T10:00:20+00:00"),
               fresh: SitemapEntry(fresh, "2026-12-01T14:00:00+00:00")}
    seen, _ = _publish_env(monkeypatch, tmp_path, sitemap)
    store.write_json(store.data("publish", "example.com.json"), {"last_run": "2026-11-30T15:00:00+00:00",
                                                                 "known": {norm_url(u): "2026-11-20T10:00:00+00:00" for u in sitemap}})
    store.write_json(store.data("fixes", "example.com.json"), [
        # the day before, a link through the helper: the date stayed, so it cannot explain today's lastmod
        {"date": "2026-11-30", "url": old, "fix": "internal_links", "result": "live", "kept_modified": True, "at": "2026-11-30T10:00:00Z"},
        # a save that moved the date: its own lastmod is the engine's, a later edit the same day is not
        {"date": "2026-12-01", "url": other, "fix": "affiliate_rel", "result": "unverified", "kept_modified": False, "at": "2026-12-01T10:00:30Z"},
        {"date": "2026-12-01", "url": fresh, "fix": "affiliate_rel", "result": "live", "kept_modified": False, "at": "2026-12-01T09:00:00Z"}])
    res = publish_index.run(_ctx(DAY), SITE)
    assert res["engine_saves_skipped"] == 1 and other not in seen
    assert {old, fresh} <= set(seen) and res["urls"] == 2
    # legacy records without a time never hide a timed lastmod; a date-only lastmod matches the same day only
    legacy = [{"date": "2026-12-01", "result": "saved"}]
    assert not publish_index.engine_saved("2026-12-01T11:00:00+00:00", legacy)
    assert publish_index.engine_saved("2026-12-01", legacy) and not publish_index.engine_saved("2026-12-02", legacy)


def test_fixer_saves_carry_the_time_they_went_out(tmp_path, monkeypatch):
    posts = [_post(1, "p1", f'<p><a href="{AMZ}">x</a></p>'), _post(2, "p2", f'<p><a href="{AMZ}">y</a></p>')]
    ctx, _ = _setup(tmp_path, monkeypatch, FakeWP(posts, features={"keep_modified"}), [_row("p1", demand=2), _row("p2")])
    assert all("at" not in r for r in fixer.run(ctx, WP_SITE, apply=False)["log"])     # a dry run sends nothing
    before = datetime.now(timezone.utc)
    fixer.run(ctx, WP_SITE, apply=True)
    history = store.read_json(store.data("fixes", "example.com.json"))
    assert [h["result"] for h in history] == ["live", "live"] and all(h["kept_modified"] is True for h in history)
    for h in history:
        at = datetime.fromisoformat(h["at"].replace("Z", "+00:00"))
        assert h["at"].endswith("Z") and before - timedelta(seconds=2) <= at <= datetime.now(timezone.utc)
    assert quality.engine_saves("example.com", "2026-11-01") == {}       # dates kept: no lastmod to explain


# ---------------- 53: a changed page is inspected once Google can have recrawled it ----------------

def test_changed_pages_are_queued_and_inspected_two_days_after_their_lastmod(tmp_path, monkeypatch):
    new, edited = "https://example.com/new-post/", "https://example.com/edited/"
    sitemap = {new: SitemapEntry(new, "2026-12-01T09:00:00+00:00"), edited: SitemapEntry(edited, "2026-12-01T10:00:00+00:00")}
    _, inspected = _publish_env(monkeypatch, tmp_path, sitemap, answers={edited: "quota"})
    store.write_json(store.data("publish", "example.com.json"), {"last_run": "2026-11-30T15:00:00+00:00",
                                                                 "known": {norm_url(edited): "2026-11-20T10:00:00+00:00"}})
    first = publish_index.run(_ctx(DAY), SITE)
    assert first["urls"] == 2 and first["inspected"] == 0 and inspected == []
    state = store.read_json(store.data("publish", "example.com.json"))
    assert state["inspect"] == {new: "2026-12-03", edited: "2026-12-03"}
    assert "GSC inspection queued for 2026-12-03" in store.get_section("example.com", "Changelog")
    assert publish_index.run(_ctx(DAY + timedelta(days=1)), SITE)["inspected"] == 0 and inspected == []
    third = publish_index.run(_ctx(DAY + timedelta(days=2)), SITE)          # nothing changed, two inspections due
    assert inspected == [[edited, new]] and third == {"urls": 0, "engine_saves_skipped": 0, "inspected": 2, "indexed": 1}
    assert f"GSC inspection of {new}: indexed" in store.get_section("example.com", "Changelog")
    # answered pages leave the queue; one out of quota is asked again on the next run, then dropped once stale
    assert store.read_json(store.data("publish", "example.com.json"))["inspect"] == {edited: "2026-12-03"}
    publish_index.run(_ctx(DAY + timedelta(days=3)), SITE)
    assert inspected[-1] == [edited]
    publish_index.run(_ctx(DAY + timedelta(days=11)), SITE)
    assert inspected[-1] == [edited] and len(inspected) == 2 and store.read_json(store.data("publish", "example.com.json"))["inspect"] == {}


# ---------------- 6: the helper keeps the SEO plugins' own sanitizers ----------------

def test_the_helper_never_replaces_the_seo_plugins_sanitizer():
    code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", PHP, flags=re.S))
    assert "sanitize_text_field" not in code          # core's octet stripping eats %%date%% and %category%
    assert "if (!has_filter(\"sanitize_post_meta_{$key}\"))" in code and "$args['sanitize_callback'] = $aeo_engine_seo_text;" in code
    sanitizer = code[code.index("$aeo_engine_seo_text = function"):code.index("};", code.index("$aeo_engine_seo_text = function"))]
    assert "wp_strip_all_tags" in sanitizer and "%" not in sanitizer.replace("'/[\\r\\n\\t ]+/'", "")
    assert "}, 99);" in code                         # after the SEO plugins registered theirs
    assert "define('AEO_ENGINE_HELPER_VERSION', 4)" in code and HELPER_V == _installer().HELPER_VERSION == 4


# ---------------- 7: Code Snippets answers an activation with {} ----------------

def test_an_empty_activation_answer_is_an_activation_and_the_ping_decides():
    ih = _installer()
    s, said = SiteSession(), []
    assert ih.install_site("example.com", s, ih.snippet_code(), say=said.append) == "installed"
    assert s.posts[-1][0] == "code-snippets/v1/snippets/11/activate" and not any("did not activate" in m for m in said)
    broken, said = SiteSession(ping_after=500), []
    assert ih.install_site("example.com", broken, "code", say=said.append) == "failed"
    assert broken.posts[-1][0] == "code-snippets/v1/snippets/11/deactivate" and "switched off again" in said[0]


def test_an_activation_without_an_answer_is_still_checked_and_switched_off():
    ih = _installer()
    s, said = SiteSession(ping_after=500), []
    post = s.post

    def timeout_after_activating(url, json=None, timeout=None):
        post(url, json, timeout)
        if url.endswith("/activate"):
            raise requests.ReadTimeout("no answer")
        return Resp(200, {}) if url.endswith("/deactivate") else Resp(200, s.snippets[-1])
    s.post = timeout_after_activating
    assert ih.install_site("example.com", s, "code", say=said.append) == "failed"
    assert s.posts[-1][0] == "code-snippets/v1/snippets/11/deactivate" and not s.snippets[0]["active"]


def test_a_refused_activation_is_reported_off():
    ih = _installer()
    s, said = SiteSession(), []
    post = s.post

    def refuse(url, json=None, timeout=None):
        if url.endswith("/activate"):
            s.posts.append((url.split("/wp-json/")[1], json))
            return Resp(500, {"code": "code_snippets_could_not_activate"})
        return post(url, json, timeout)
    s.post = refuse
    assert ih.install_site("example.com", s, "code", say=said.append) == "failed"
    assert "did not activate snippet 11 (HTTP 500, code_snippets_could_not_activate); it stays off" in said[0]


def test_an_older_helper_is_upgraded_or_named_for_replacement():
    ih = _installer()
    old = {"id": 5, "name": "AEO engine helper", "code": "old code", "active": True, "scope": "global"}
    s = SiteSession(snippets=[old])
    ping = s.get
    s.get = lambda url, params=None, timeout=None: (Resp(200, {"version": 1, "features": ["keep_modified", "seo_meta"], "seo_plugin": "yoast"})
                                       if url.endswith("/aeo/v1/ping") and old["code"] == "old code" else ping(url, timeout=timeout))
    assert ih.install_site("example.com", s, "new code", say=lambda m: None) == "installed" and old["code"] == "new code"
    mu, said = SiteSession(present=True, version=1), []                  # an old mu-plugin copy loads before any snippet
    assert ih.install_site("example.com", mu, "new code", say=said.append) == "manual" and mu.posts == []
    assert "version 1, older than this file's 4" in said[0] and "mu-plugins" in said[0]


# ---------------- 32: never write an SEO field WordPress would store differently ----------------

def test_set_seo_meta_sends_nothing_the_sanitizer_would_change():
    def wp_for(seo="yoast", version=2):
        s = Session(Resp(200, {"version": version, "features": ["keep_modified", "seo_meta"], "seo_plugin": seo}))
        return WordPress("example.com", session=s), s

    wp, s = wp_for()
    assert wp.set_seo_meta("posts", 7, title="Best grow lights <$100") is False and s.posts == []
    assert wp.set_seo_meta("posts", 7, title="OK", description="Save %e2 on lights") is False and s.posts == []
    assert wp.set_seo_meta("posts", 7, title="%%title%% (updated %%date%%) %%sep%% %%sitename%%") is True and len(s.posts) == 1
    assert wp.set_seo_meta("posts", 7, title="100% organic soil, 50 % less water") is True
    rm, _ = wp_for("rankmath")
    assert rm.set_seo_meta("posts", 7, title="%title% %sep% %date% %customfield(price)%") is True
    v1, s1 = wp_for(version=1)                     # version 1 sanitized with core: %%date%% would lose "%da"
    assert v1.set_seo_meta("posts", 7, title="Updated %%date%%") is False and s1.posts == []
    assert sanitizer_changes("Updated %%date%%", "yoast", keeps_vars=False) and not sanitizer_changes("Updated %%date%%", "yoast")


# ---------------- durable publish-index queue and honest activity counts ----------------

def test_publish_index_drains_backlog_without_losing_or_repeating_urls(tmp_path, monkeypatch):
    urls = [f"https://example.com/post-{i:03d}/" for i in range(85)]
    foreign = "https://other.example.net/foreign/"
    sitemap = {u: SitemapEntry(u, "2026-12-01T10:00:00+00:00") for u in urls + [foreign]}
    seen, _ = _publish_env(monkeypatch, tmp_path, sitemap)
    monkeypatch.setattr(publish_index, "RECHECK_PER_RUN", 0)   # v14 re-checks of open rows' pages are tested on their own
    path = store.data("publish", "example.com.json")
    store.write_json(path, {"last_run": "2026-11-30T15:00:00+00:00",
                            "known": {norm_url(u): "2026-11-20T10:00:00+00:00" for u in urls}})
    first = publish_index.run(_ctx(DAY), SITE)
    state = store.read_json(path)
    assert first["urls"] == 40 and first["pending_checks"] == 45
    assert state["pending"] == urls[40:]
    assert set(state["inspect"]) == set(urls)
    assert norm_url(foreign) not in state["known"]
    assert set(seen) == set(urls[:40])
    second = publish_index.run(_ctx(DAY + timedelta(days=1)), SITE)
    assert second["urls"] == 40 and second["pending_checks"] == 5
    assert store.read_json(path)["pending"] == urls[80:]
    third = publish_index.run(_ctx(DAY + timedelta(days=2)), SITE)
    assert third["urls"] == 5 and third["pending_checks"] == 0
    assert store.read_json(path)["pending"] == []
    assert set(seen) == set(urls)
    before = len(seen)
    assert publish_index.run(_ctx(DAY + timedelta(days=3)), SITE)["urls"] == 0
    assert len(seen) == before


def test_publish_index_interruption_keeps_pending_work(tmp_path, monkeypatch):
    import pytest
    url = "https://example.com/pending/"
    sitemap = {url: SitemapEntry(url, "2026-12-01T10:00:00+00:00")}
    seen, _ = _publish_env(monkeypatch, tmp_path, sitemap)
    path = store.data("publish", "example.com.json")
    store.write_json(path, {"last_run": "2026-11-30T15:00:00+00:00",
                            "known": {norm_url(url): "2026-11-20T10:00:00+00:00"}})

    def interrupted(*args, **kwargs):
        raise RuntimeError("interrupted check")

    monkeypatch.setattr(publish_index, "pmap", interrupted)
    with pytest.raises(RuntimeError, match="interrupted check"):
        publish_index.run(_ctx(DAY), SITE)
    assert store.read_json(path)["pending"] == [url]
    monkeypatch.setattr(publish_index, "pmap", lambda fn, items, workers=1: [fn(i) for i in items])
    assert publish_index.run(_ctx(DAY + timedelta(days=1)), SITE)["urls"] == 1
    assert set(seen) == {url}
    assert store.read_json(path)["pending"] == []


def test_standup_does_not_count_inspections_as_published_pages(tmp_path, monkeypatch):
    from aeo.modules import standup
    monkeypatch.setattr(store, "ROOT", tmp_path)
    url = "https://example.com/edited/"
    store.prepend_section("example.com", "Changelog", [
        f"- {DAY} published {url}; indexing: IndexNow report-only, GSC not inspected",
        f"- {DAY} published {url}; indexing: IndexNow report-only, GSC not inspected",
        f"- {DAY} GSC inspection of {url}: indexed",
        f"- {DAY} GSC inspection of https://example.com/other/: indexed",
        f"- {DAY} another non-publication event",
    ])
    lines = standup._yesterday_lines(SITE, DAY, DAY, [], "owner")
    assert any("shipped: 1 distinct publication/update checks" in line for line in lines)
    assert any("inspected: 2 separate Google URL Inspection" in line for line in lines)
