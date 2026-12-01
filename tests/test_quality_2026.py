"""Quality signals aligned with Google's 2026 guidance (contract C4) and crawl efficiency. No network: every
fetch is faked."""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import http, quality, store
from aeo.config import Site, norm_url
from aeo.discover import Robots, SitemapEntry
from aeo.http import Fetched
from aeo.modules import Ctx, crawler, publish_index
from aeo.page import page_intent, parse, robots_directives, title_years
from aeo.score import BUDGET, CATEGORIES, HELPFUL, ISSUES, SCORE_VERSION, PageContext, audit
from aeo.searchdata import SearchData

SITE = Site(domain="example.com", name="ExampleGear", brand_names=["ExampleGear"])
DAY = date(2026, 12, 1)
FILLER = "".join(f"<p>The midsole keeps its shape over long runs and the heel counter stays firm on loose gravel paths. "
                 f"Grip on wet rock is the main difference between the pairs in section {i}.</p>" for i in range(40))
CF = "<!DOCTYPE html><html><head><title>Just a moment...</title></head><body>challenge-platform</body></html>"


def html(body: str = "", head: str = "", title: str = "Best Trail Running Shoes for Flat Feet | ExampleGear") -> str:
    return f"""<!doctype html><html lang="en"><head><title>{title}</title>
<meta name="description" content="The trail running shoes that kept flat feet stable over six weeks of runs, with the measurements that decided each pick.">
<meta property="og:image" content="https://example.com/wp-content/uploads/2026/11/trail-shoes.jpg">{head}</head><body>
<header><nav><a href="/">Home</a> <a href="/about/">About</a> <a href="/contact/">Contact</a></nav></header>
<article><div class="entry-content"><h1>Best Trail Running Shoes for Flat Feet</h1>{body}</div></article>
<footer>ExampleGear</footer></body></html>"""


def ctx_for(day: date = DAY) -> PageContext:
    return PageContext(site=SITE, question="best trail running shoes for flat feet", today=day)


BAD = html(FILLER + """
<img src="/wp-content/uploads/2026/11/pexels-photo-1234.jpeg" alt="shoes">
<img src="https://m.media-amazon.com/images/I/81abc.jpg" alt="shoe">
<p>Buy the <a href="https://www.amazon.com/dp/B01?tag=x-20">Trail Shoe X</a> or the <a href="https://amzn.to/abc">Trail Shoe Y</a>.</p>""",
           head='<script type="application/ld+json">{"@type":"BlogPosting","datePublished":"2026-10-01"}</script>')
GOOD = html("""<p class="byline">By <a href="/author/ana-lima/" rel="author">Ana Lima</a></p>
<p>We earn a commission if you buy through these links.</p>
<p>We tested 14 pairs over 6 weeks on 120 km of trails; the Trail Shoe X kept a 10 mm drop and weighed 250 g.</p>
<img src="/wp-content/uploads/2026/11/IMG_2041.jpg" alt="Trail Shoe X after 120 km">""" + FILLER + """
<h2>How we tested</h2><p>Each pair ran the same 20 km loop twice a week; we measured wear with calipers.</p>
<p>Arch support guidance from the <a href="https://www.nih.gov/flat-feet">NIH</a>.</p>
<p>Buy the <a href="https://www.amazon.com/dp/B01?tag=x-20" rel="sponsored nofollow">Trail Shoe X</a>.</p>""",
            head='<script type="application/ld+json">{"@type":"BlogPosting","datePublished":"2026-10-01",'
                 '"author":{"@type":"Person","name":"Ana Lima","url":"https://example.com/author/ana-lima/"}}</script>')
EXPERIENCE_TRUST = {"no_first_hand", "no_original_images", "no_methodology", "no_author", "no_author_page",
                    "no_affiliate_disclosure", "affiliate_unsponsored", "no_citations"}


# ---------------- page checks and the score ----------------

def test_best_page_without_experience_loses_points_a_tested_one_keeps():
    bad = audit(parse("https://example.com/best-trail-shoes-flat-feet/", BAD), ctx_for())
    good = audit(parse("https://example.com/best-trail-shoes-flat-feet/", GOOD), ctx_for())
    assert EXPERIENCE_TRUST - {"no_author_page"} <= set(bad.codes())   # no author at all: no_author, not no_author_page
    assert not EXPERIENCE_TRUST & set(good.codes())
    assert good.score > bad.score + 30
    no_fh = next(i for i in bad.issues if i.code == "no_first_hand")
    assert no_fh.points == 12 and no_fh.owner == "owner" and "write-high-quality-reviews" in no_fh.fix
    unsponsored = next(i for i in bad.issues if i.code == "affiliate_unsponsored")
    assert unsponsored.message.startswith("2 of 2 affiliate links")
    for a in (bad, good):   # every code is registered, FAQ markup and llms.txt are never scored
        assert all(i.code in ISSUES and i.category == ISSUES[i.code]["category"] for i in a.issues)
        assert not {"faq_schema_missing", "no_faq", "no_question_headings", "not_in_llms"} & set(a.codes())
        assert set(a.parts) == set(CATEGORIES)


def test_removed_codes_and_budgets():
    assert not {"faq_schema_missing", "no_faq", "no_question_headings", "not_in_llms"} & set(ISSUES)
    assert not any(v.get("auto") in ("faq_schema", "llms_txt") for v in ISSUES.values())
    assert set(BUDGET) == set(CATEGORIES) and BUDGET["crawl"] == 100 and SCORE_VERSION >= 2
    assert all(v["owner"] in ("agent", "Eng", "owner") and v["fix"] for v in ISSUES.values())
    # Google rules carry Google's own doc URL; no fix asks to move a date without a change
    assert "developers.google.com" in ISSUES["stale"]["fix"] and "dateModified" not in ISSUES["stale"]["fix"]
    assert "developers.google.com" in ISSUES["back_button_hijack"]["fix"]


def test_disclaimers_are_not_experience_and_image_kinds():
    body = FILLER + """<p>Inclusion is editorial; we do not claim hands-on testing. This article makes no claims about lab testing
or hands-on experience.</p>
<img src="data:image/svg+xml,%3Csvg%3E" data-lzl-src="https://example.com/wp-content/uploads/a/trail-shoe.webp" alt="a">
<img src="https://example.com/wp-content/uploads/a/shutterstock_123.jpg" alt="b">
<img src="https://example.com/wp-content/uploads/a/DSC_0042.jpg" alt="c">
<img src="https://i0.wp.com/example.com/wp-content/uploads/a/box.jpg" alt="d">
<img src="https://images-na.ssl-images-amazon.com/images/I/x.jpg" alt="e">
<img src="https://example.com/wp-content/uploads/a/site-logo.png" alt="f">"""
    p = parse("https://example.com/best-trail-shoes/", html(body))
    assert p.first_hand == 0
    assert (p.images_own, p.images_camera, p.images_stock, p.images_merchant) == (3, 1, 1, 1)
    q = parse("https://example.com/x/", html(FILLER + "<p>In my experience the Trail Shoe X lasts 600 km.</p>"))
    assert q.first_hand == 1 and q.first_hand_examples == ["In my experience"]


def test_title_years_intent_and_past_year_check():
    assert title_years("Best Running Shoes in 2025 | GearUpToFit") == [2025]
    assert title_years("CrossFit vs Gym in 2025") == [2025]
    assert title_years("2025 Guide to Repotting") == [2025]
    assert title_years("Kinsta Review (2026)") == [2026]
    assert title_years("How Houseplants Changed Since 2010") == []
    assert title_years("Prices From 2019 to 2024: What Changed") == []
    assert page_intent("https://x.com/fitness/crossfit-vs-weightlifting/", "", "") == "vs"
    assert page_intent("https://x.com/notion-alternatives/", "", "") == "alternatives"
    assert page_intent("https://x.com/10-best-houseplants-for-air-conditioned-rooms-2025/", "", "") == "best"
    assert page_intent("https://x.com/review/adidas-adizero-evo-sl-exo/", "", "") == "review"
    assert page_intent("https://x.com/house-plants-with-purple-leaves/", "15 Houseplants With Purple Leaves", "") == "list"
    assert page_intent("https://x.com/what-zodiac-sign-has-the-best-attitude/", "What Zodiac Sign Has the Best Attitude?", "") == ""
    assert page_intent("https://x.com/productivity/weekly-review-checklist/", "Weekly Review Checklist", "") == ""
    old = parse("https://example.com/best-trail-shoes/", html(FILLER, title="Best Trail Shoes in 2025 | ExampleGear"))
    a = audit(old, ctx_for())
    issue = next(i for i in a.issues if i.code == "past_year_title")
    assert "2025" in issue.message and "never change only the year" in issue.fix
    assert "past_year_title" not in audit(old, ctx_for(date(2025, 12, 1))).codes()


def test_snippet_controls_bing_grounding_and_back_button():
    assert robots_directives("googlebot: nosnippet, otherbot: noindex") == [("googlebot", "nosnippet"), ("otherbot", "noindex")]
    assert robots_directives("Bingbot: ai-grounding:disallow") == [("bingbot", "ai-grounding:disallow")]
    assert robots_directives("max-snippet: 0, max-image-preview:large") == [("*", "max-snippet:0"), ("*", "max-image-preview:large")]
    url = "https://example.com/best-trail-shoes/"
    capped = parse(url, html(FILLER, head='<meta name="robots" content="index, follow, max-snippet:0">'))
    assert "snippet_blocked" in audit(capped, ctx_for()).codes() and not capped.noindex
    large = parse(url, html(FILLER, head='<meta name="robots" content="max-snippet:-1, max-image-preview:large">'))
    assert "snippet_blocked" not in audit(large, ctx_for()).codes()
    bing = parse(url, html(FILLER), headers={"x-robots-tag": "Bingbot: ai-grounding:disallow"})
    codes = audit(bing, ctx_for()).codes()
    assert "bing_grounding_blocked" in codes and "snippet_blocked" not in codes and "noindex" not in codes
    hidden = parse(url, html(f'<div data-nosnippet>{FILLER}</div>'))
    assert hidden.nosnippet_share >= 0.9 and "nosnippet_main" in audit(hidden, ctx_for()).codes()
    hijack = '<script>history.pushState(null, "", location.href); window.addEventListener("popstate", function () { location.href = "/offer/"; });</script>'
    assert "back_button_hijack" in audit(parse(url, html(FILLER, head=hijack)), ctx_for()).codes()
    pager = '<script>history.replaceState(null, "", "/page/2/");</script>'   # no popstate handler: not flagged
    assert "back_button_hijack" not in audit(parse(url, html(FILLER, head=pager)), ctx_for()).codes()


def test_review_markup_rules():
    graph = {"@context": "https://schema.org", "@graph": [
        {"@type": "BlogPosting", "datePublished": "2026-10-01", "author": {"@type": "Person", "name": "Ana"}},
        {"@type": "Review", "itemReviewed": {"@type": "ItemList", "numberOfItems": 5}, "author": {"@type": "Organization", "name": "ExampleGear"}},
        {"@type": "Organization", "name": "ExampleGear", "aggregateRating": {"@type": "AggregateRating", "ratingValue": 4.9, "ratingCount": 1200}}]}
    p = parse("https://example.com/best-trail-shoes/", html(FILLER, head=f'<script type="application/ld+json">{json.dumps(graph)}</script>'))
    a = audit(p, ctx_for())
    invalid = next(i for i in a.issues if i.code == "review_markup_invalid")
    assert "covers 5 items" in invalid.message and "1,200 ratings" in invalid.message
    assert "author" not in invalid.message   # Google takes a Person or an Organization as a review's author
    assert "review_self_serving" in a.codes() and "review-snippet" in ISSUES["review_self_serving"]["fix"]
    product = {"@type": "Product", "name": "Trail Shoe X", "review": {"@type": "Review", "author": {"@type": "Person", "name": "Ana"},
                                                                       "reviewRating": {"@type": "Rating", "ratingValue": 4}}}
    q = parse("https://example.com/trail-shoe-x-review/", html(FILLER + '<p><a href="https://www.amazon.com/dp/B01?tag=x-20" rel="sponsored">Buy</a></p>',
                                                                 head=f'<script type="application/ld+json">{json.dumps(product)}</script>'))
    assert q.reviews == [{"item_count": 1, "item_types": ["Product"], "item_names": ["Trail Shoe X"], "item_urls": [],
                          "author_type": "Person", "author_name": "Ana"}]
    codes = audit(q, ctx_for()).codes()
    assert "review_undisclosed" in codes and "review_markup_invalid" not in codes and "review_self_serving" not in codes


def test_og_image_logo_and_yoast_author_reference():
    graph = {"@graph": [
        {"@type": "Article", "datePublished": "2026-10-01", "author": {"name": "Ana Lima", "@id": "https://example.com/#/schema/person/1"}},
        {"@type": "Person", "@id": "https://example.com/#/schema/person/1", "name": "Ana Lima", "url": "https://example.com/author/ana-lima/"},
        {"@type": "Organization", "name": "ExampleGear", "logo": {"@type": "ImageObject", "url": "https://example.com/wp-content/uploads/brand.png"}}]}
    head = f'<script type="application/ld+json">{json.dumps(graph)}</script>'
    page = html(FILLER, head=head).replace("2026/11/trail-shoes.jpg", "brand.png")
    p = parse("https://example.com/best-trail-shoes/", page)
    assert (p.author, p.author_url, p.author_type) == ("Ana Lima", "https://example.com/author/ana-lima/", "Person")
    assert p.og_image_logo and "og_image_logo" in audit(p, ctx_for()).codes()
    assert not parse("https://example.com/best-trail-shoes/", html(FILLER)).og_image_logo


# ---------------- data/quality/<domain>.json ----------------

def _sitemap(n: int, lastmods: dict[int, str], sm: str = "https://example.com/post-sitemap.xml") -> dict:
    out = {}
    for i in range(n):
        u = f"https://example.com/post-{i}/"
        out[u] = SitemapEntry(u, lastmods.get(i, "2026-06-01T10:00:00+00:00"), sm)
    out["https://example.com/about/"] = SitemapEntry("https://example.com/about/", "2026-01-01", "https://example.com/page-sitemap.xml")
    return out


def test_site_signals():
    s = quality.site_signals(["https://example.com/about/", "https://example.com/author/ana/", "https://example.com/contact-us/"])
    assert s == {"about": True, "editorial_policy": False, "author_pages": True, "contact": True}
    assert quality.site_signals([]) == {"about": None, "editorial_policy": None, "author_pages": None, "contact": None}


def test_edit_velocity_counts_posts_keeps_earlier_counts_and_names_engine_saves(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    moved = {i: "2026-11-30T20:10:00+00:00" for i in range(5)} | {9: "2026-11-26T08:00:00+00:00"}
    store.write_json(store.data("fixes", "example.com.json"),
                     [{"date": "2026-11-30", "url": "https://example.com/post-0/", "fix": "faq_schema", "result": "saved"},
                      {"date": "2026-11-30", "url": "https://example.com/post-1/", "fix": "faq_schema", "result": "live"},
                      {"date": "2026-11-30", "url": "https://example.com/post-2/", "fix": "faq_schema", "result": "skipped"}])
    previous = {"days": [{"date": "2026-11-21", "modified": 8, "share": 0.4, "engine": 0}, {"date": "2026-10-01", "modified": 20}]}
    v = quality.edit_velocity(SITE, _sitemap(20, moved), DAY, previous)
    assert v["posts"] == 20   # the page sitemap is not a post
    by_day = {d["date"]: d for d in v["days"]}
    assert by_day["2026-11-30"] == {"date": "2026-11-30", "modified": 5, "share": 0.25, "engine": 2}
    assert by_day["2026-11-26"]["modified"] == 1 and by_day["2026-11-21"]["modified"] == 8   # seen earlier, now hidden by later edits
    assert "2026-10-01" not in by_day and v["max_share"] == 0.4 and v["alert"]
    assert quality.edit_velocity(SITE, {}, DAY, v) == v   # no sitemap today: nothing new is known


def test_quality_run_writes_contract_file_exposed_by_clicks_and_one_action(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    row = {"intent": "best", "affiliate_links": 9, "first_hand": 0, "images_camera": 0, "images_own": 2, "author": "Ana",
           "methodology": False, "disclosure": True, "citations": 0, "v": SCORE_VERSION}
    store.write_rows(store.data("audit", "example.com.json"), {
        "example.com/best-a": {**row, "url": "https://example.com/best-a/", "title": "Best A"},
        "example.com/best-b": {**row, "url": "https://example.com/best-b/", "title": "Best B", "affiliate_links": 3},
        "example.com/best-c": {**row, "url": "https://example.com/best-c/", "first_hand": 2, "methodology": True},   # has all three
        "example.com/how-to": {**row, "url": "https://example.com/how-to/", "intent": ""},
        "example.com/old-row": {"url": "https://example.com/old-row/", "affiliate_links": 4}})                  # audited before v2
    sd = SearchData("example.com", pages={"example.com/best-b": {"clicks": 14}})
    ctx = SimpleNamespace(day=DAY, log=lambda *a: None)
    moved = {i: "2026-12-01T05:00:00+00:00" for i in range(4)}
    out = quality.run(ctx, SITE, _sitemap(20, moved), {"https://example.com/contact/", "https://other.com/about/"}, sd)
    data = store.read_json(store.data("quality", "example.com.json"))
    assert set(data) == {"day", "site_signals", "edit_velocity", "exposed"} and data["day"] == "2026-12-01"
    assert data["site_signals"] == {"about": True, "editorial_policy": False, "author_pages": False, "contact": True}
    assert [e["url"] for e in data["exposed"]] == ["https://example.com/best-b/", "https://example.com/best-a/"]
    assert data["exposed"][0] == {"url": "https://example.com/best-b/", "title": "Best B", "intent": "best",
                                  "missing": ["first_hand", "methodology", "citations"], "affiliate_links": 3, "clicks_28d": 14}
    assert data["edit_velocity"]["alert"] and out["alert"]
    acts = [a for a in store.actions() if a["source"] == "quality"]
    assert len(acts) == 1 and acts[0]["action"].startswith("Stop bulk date changes: 4 of 20 posts (20%)") and HELPFUL in acts[0]["action"]
    quality.run(ctx, SITE, _sitemap(20, moved), set(), sd)
    assert len([a for a in store.actions() if a["source"] == "quality"]) == 1
    assert quality.exposed(store.read_json(store.data("audit", "example.com.json")), None)[0]["clicks_28d"] is None


# ---------------- crawl efficiency ----------------

def test_rotation_uses_first_seen_not_the_lastmod_the_fixer_bumps():
    site = Site(domain="x.com", max_pages=40)
    bumped = {f"https://x.com/p{i}/": SitemapEntry(f"https://x.com/p{i}/", "2026-11-30T20:00:00+00:00") for i in range(300)}
    fresh = {"x.com/p1": "2026-11-28", "x.com/p2": "2026-11-10"}
    seen = set()
    for d in range(7):
        urls, _ = crawler.build_page_set(site, bumped, {}, __import__("collections").Counter(), DAY + timedelta(days=d), fresh)
        assert len(urls) <= 45 and "https://x.com/p1/" in urls
        seen |= set(urls)
    assert set(bumped) <= seen
    best = {f"https://x.com/best-{i}/": SitemapEntry(f"https://x.com/best-{i}/") for i in range(100)}
    urls, _ = crawler.build_page_set(site, best, {}, __import__("collections").Counter(), DAY)
    assert len(urls) <= 40 + 15   # comparison pages beyond max_pages rotate instead of all crawling daily


def test_first_seen_guards():
    prev = {"sitemap_urls": ["x.com/a", "x.com/b"], "sitemap_complete": True, "first_seen": {"x.com/old": "2026-10-01", "x.com/b": "2026-11-25"}}
    assert crawler.update_first_seen(None, {"x.com/a"}, DAY) == {}
    assert crawler.update_first_seen(prev, {"x.com/a", "x.com/b", "x.com/c"}, DAY) == {"x.com/b": "2026-11-25", "x.com/c": "2026-12-01"}
    assert crawler.update_first_seen({**prev, "sitemap_complete": False}, {"x.com/a", "x.com/c"}, DAY) == {}
    assert crawler.update_first_seen({**prev, "sitemap_urls": []}, {"x.com/c"}, DAY) == {}
    many = {f"x.com/n{i}" for i in range(60)} | {"x.com/a", "x.com/b"}
    assert "x.com/n1" not in crawler.update_first_seen(prev, many, DAY)   # a jump this big is a read glitch


def test_conditional_jobs_rules():
    u, v = "https://x.com/a/", "https://x.com/b/"
    rows = {f"{u}|GPTBot": {"status": 200, "last_modified": "Mon, 30 Nov 2026 10:00:00 GMT"},
            f"{u}|Googlebot": {"status": 200, "etag": '"abc"'}, f"{v}|GPTBot": {"status": 200}}
    day = next(DAY + timedelta(days=d) for d in range(7) if (DAY.toordinal() + d + crawler._hash(u)) % 7)
    jobs = [(u, "GPTBot"), (u, "Googlebot"), (v, "GPTBot")]
    assert crawler.conditional_jobs(jobs, rows, set(), {}, day) == {(u, "GPTBot")}   # Googlebot needs a current audit row
    assert crawler.conditional_jobs(jobs, rows, set(), {"x.com/a": {"v": SCORE_VERSION}}, day) == {(u, "GPTBot"), (u, "Googlebot")}
    assert crawler.conditional_jobs(jobs, rows, {u}, {}, day) == set()                # full-crawler-set pages: always a full GET
    weekly = next(DAY + timedelta(days=d) for d in range(7) if (DAY.toordinal() + d + crawler._hash(u)) % 7 == 0)
    assert crawler.conditional_jobs(jobs, rows, set(), {}, weekly) == set()


def _server(walled: set[str] = frozenset(), calls: list | None = None):
    """A fake site: HTML with Last-Modified; 304 for a matching If-Modified-Since; a challenge for walled crawlers."""
    pages = {
        "https://example.com/": html("<p>" + "Trail shoes tested on real trails. " * 40 + "</p>", title="ExampleGear: Trail Shoes Tested on Real Trails"),
        "https://example.com/best-trail-shoes/": BAD.replace("pexels-photo-1234", "trail"),
        "https://example.com/about/": html("<p>" + "We run trails and write about shoes. " * 40 + "</p>", title="About ExampleGear and Its Writers"),
        "https://example.com/contact/": html("<p>" + "Write to us about shoes and trails. " * 40 + "</p>", title="Contact ExampleGear Writers Today"),
        "https://example.com/trail-shoe-care/": GOOD.replace("Best Trail Running Shoes", "Trail Shoe Care"),
    }
    lm = "Mon, 30 Nov 2026 10:00:00 GMT"

    def fetch_as(url, ua, timeout=20, headers=None, **kw):
        if calls is not None:
            calls.append((url, ua, dict(headers or {})))
        if ua in walled:
            return Fetched(url=url, status=403, final_url=url, text=CF, headers={"content-type": "text/html"}, bytes=len(CF))
        if (headers or {}).get("If-Modified-Since") == lm:
            return Fetched(url=url, status=304, final_url=url, headers={"last-modified": lm})
        body = pages[url]
        return Fetched(url=url, status=200, final_url=url, text=body, headers={"content-type": "text/html; charset=utf-8", "last-modified": lm},
                       bytes=len(body))
    return pages, fetch_as


def _wire(monkeypatch, tmp_path, fetch_as, pages):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(crawler, "read_robots", lambda site: Robots(text="User-agent: *\nAllow: /", status=200))
    monkeypatch.setattr(crawler, "read_sitemaps", lambda site, robots, failures=None: {u: SitemapEntry(u, "2026-11-30T20:00:00+00:00") for u in pages})
    monkeypatch.setattr(crawler, "read_llms", lambda site: [])
    monkeypatch.setattr(crawler, "load_search", lambda domain: SearchData(domain))
    monkeypatch.setattr(crawler, "fetch_as", fetch_as)
    monkeypatch.setattr(crawler, "fetch", lambda url, **kw: pytest.fail("no browser fetch expected"))
    monkeypatch.setattr(crawler, "pmap", lambda fn, items, workers=1: [fn(i) for i in items])
    monkeypatch.setattr(crawler, "publish", lambda ctx, module, site, lines: {"lines": lines})
    monkeypatch.setattr(crawler, "owner_dm", lambda ctx, module, site, lines: {"lines": lines})


def _ctx(day):
    return Ctx(cfg=SimpleNamespace(owner="owner", repository="", submit_for=lambda s: False), day=day, drafter=None,
               log=lambda *a: None, deliver=False)


def test_crawler_revalidates_unchanged_pages_and_writes_quality(tmp_path, monkeypatch):
    calls: list = []
    pages, fetch_as = _server(calls=calls)
    _wire(monkeypatch, tmp_path, fetch_as, pages)
    site = Site(domain="example.com", name="ExampleGear", brand_names=["ExampleGear"])
    first = crawler.run(_ctx(DAY), site)
    assert first["first_run"] and first["audited"] == 5 and first["revalidated"] == 0
    rows = store.read_json(store.data("crawl", "example.com-rows.json"))
    assert rows["https://example.com/about/|GPTBot"]["last_modified"] == "Mon, 30 Nov 2026 10:00:00 GMT"
    audit_rows = store.read_json(store.data("audit", "example.com.json"))
    assert audit_rows["example.com/best-trail-shoes"]["v"] == SCORE_VERSION and audit_rows["example.com/best-trail-shoes"]["intent"] == "best"
    q = store.read_json(store.data("quality", "example.com.json"))
    # about and contact from the nav, the author page from a byline link; no editorial policy anywhere
    assert q["site_signals"] == {"about": True, "editorial_policy": False, "author_pages": True, "contact": True}
    assert [e["url"] for e in q["exposed"]] == ["https://example.com/best-trail-shoes/"]

    # the next day: unchanged pages answer 304 and keep yesterday's facts; the homepage (critical) is fetched in full
    day2 = next(DAY + timedelta(days=d) for d in range(1, 8)
                if any((DAY.toordinal() + d + crawler._hash(u)) % 7 for u in pages if u != "https://example.com/"))
    calls.clear()
    second = crawler.run(_ctx(day2), site)
    expected = {(u, ua) for u in pages if u != "https://example.com/" and (day2.toordinal() + crawler._hash(u)) % 7
                for ua in ("Googlebot", "GPTBot")}
    assert {(u, ua) for u, ua, h in calls if "If-Modified-Since" in h} == expected and second["revalidated"] == len(expected)
    assert all(not h for u, ua, h in calls if u == "https://example.com/")
    assert second["regressions"] == 0 and second["fixes"] == 0
    after = store.read_json(store.data("audit", "example.com.json"))
    for u in {u for u, _ in expected}:
        assert after[norm_url(u)]["checked"] == str(DAY)   # 304: the row stands as audited


def test_challenged_host_is_probed_then_skipped(tmp_path, monkeypatch):
    calls: list = []
    pages, fetch_as = _server(walled=set(http.CRAWLERS), calls=calls)
    _wire(monkeypatch, tmp_path, fetch_as, pages)
    res = crawler.run(_ctx(DAY), Site(domain="example.com", name="ExampleGear"))
    # 5 URLs: Googlebot and GPTBot on each, the other 4 crawlers on the homepage only -> 3 + 3 + 4 probes, nothing else
    assert len(calls) == 10 and res["walled"] == sorted(http.CRAWLERS)
    assert res["unverifiable"] == 5 and res["audited"] == 0
    act = next(a for a in store.actions() if a["key"] == "crawler vantage example.com")
    assert act["action"].startswith("Add a WAF rule on example.com") and http.BYPASS_HEADER in act["action"]


def test_head_memo_and_conditional_headers(monkeypatch):
    class Resp:
        def __init__(self, status, headers, body, url):
            self.status_code, self.headers, self.content, self.url, self.history, self.encoding = status, headers, body, url, [], "utf-8"

        @property
        def text(self):
            return self.content.decode()

    class Sess:
        def __init__(self):
            self.calls = []

        def head(self, url, timeout, allow_redirects, headers):
            self.calls.append(("HEAD", url, headers))
            return Resp(404 if url.endswith("gone/") else 200, {"content-length": "0"}, b"", url)

        def get(self, url, timeout, headers):
            self.calls.append(("GET", url, headers))
            if headers.get("If-None-Match") == '"v1"':
                return Resp(304, {"etag": '"v1"'}, b"", url)
            return Resp(200, {"content-type": "text/html; charset=utf-8", "etag": '"v1"'}, b"<html></html>", url)

    sess = Sess()
    monkeypatch.setattr(http, "_session", lambda ua: sess)
    http.clear_memo()
    try:
        a = http.fetch("https://x.com/gone/", head=True)
        b = http.fetch("https://x.com/gone/", head=True)
        assert a.status == b.status == 404 and len(sess.calls) == 1
        http.fetch("https://x.com/gone/", "OtherBot/1.0", head=True)
        assert len(sess.calls) == 2   # keyed per user agent
        full = http.fetch("https://x.com/a/")
        same = http.fetch("https://x.com/a/", headers={"If-None-Match": full.headers["etag"]})
        assert full.status == 200 and same.status == 304 and same.text == ""
        assert sess.calls[-1] == ("GET", "https://x.com/a/", {"If-None-Match": '"v1"'})
        http.fetch("https://x.com/a/")
        assert len([c for c in sess.calls if c[0] == "GET"]) == 3   # GETs are never memoised
    finally:
        http.clear_memo()


# ---------------- publish-to-index ----------------

def test_engine_saved_matching():
    recs = [{"date": "2026-11-30", "fix": "faq_schema", "result": "saved"}]
    assert publish_index.engine_saved("2026-11-30", recs)                         # no time in lastmod: the same day
    assert not publish_index.engine_saved("2026-12-01", recs)
    assert not publish_index.engine_saved("2026-11-30T20:14:00+00:00", recs)      # a time, and the save has none
    assert not publish_index.engine_saved("2026-11-27T10:00:00+00:00", recs)
    assert not publish_index.engine_saved("", recs)
    timed = [{"date": "2026-11-30", "at": "2026-11-30T19:00:00Z"}]
    assert publish_index.engine_saved("2026-11-30T19:05:00+00:00", timed)
    assert publish_index.engine_saved("2026-11-30T21:05:00+02:00", timed)         # the same instant in another zone
    assert not publish_index.engine_saved("2026-11-30T21:00:00+00:00", timed)    # edited after the engine's save


def test_publish_index_skips_engine_saves_challenges_and_same_day_inspection(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    a, b, c = "https://example.com/a/", "https://example.com/b/", "https://example.com/c/"
    store.write_json(store.data("publish", "example.com.json"),
                     {"last_run": "2026-11-30T15:00:00+00:00", "known": {"example.com/a": "2026-11-20T10:00:00+00:00",
                                                                          "example.com/b": "2026-11-20T10:00:00+00:00"}})
    store.write_json(store.data("fixes", "example.com.json"), [{"date": "2026-12-01", "url": a, "fix": "faq_schema", "result": "saved",
                                                                 "at": "2026-12-01T09:00:40Z"}])
    faq = FILLER + "<h2>Frequently asked questions</h2><h3>Do trail shoes need a break-in?</h3><p>Most need 20-30 km before the upper softens.</p>" \
                   "<h3>Can I run trails in road shoes?</h3><p>On dry, packed trails yes; on mud the outsole has too little grip.</p>"
    page_b = html(faq, head=f'<link rel="canonical" href="{b}">').replace("Best Trail Running Shoes", "Trail Shoe Care")
    sitemap = {a: SitemapEntry(a, "2026-12-01T09:00:00+00:00"), b: SitemapEntry(b, "2026-12-01T09:30:00+00:00"),
               c: SitemapEntry(c, "2026-12-01T08:00:00+00:00")}
    seen, inspected = [], []

    def fetch_as(url, ua, **kw):
        seen.append(url)
        if url == c:
            return Fetched(url=url, status=403, final_url=url, text=CF, headers={"content-type": "text/html"})
        return Fetched(url=url, status=200, final_url=url, text=page_b, headers={"content-type": "text/html"})

    monkeypatch.setattr(publish_index, "read_robots", lambda site: Robots(status=200))
    monkeypatch.setattr(publish_index, "read_sitemaps", lambda site, robots: sitemap)
    monkeypatch.setattr(publish_index, "fetch_as", fetch_as)
    monkeypatch.setattr(publish_index, "fetch", lambda url, **kw: Fetched(url=url, status=200, final_url=url, headers={"content-type": "text/html"}))
    monkeypatch.setattr(publish_index, "pmap", lambda fn, items, workers=1: [fn(i) for i in items])
    monkeypatch.setattr(publish_index, "inspect", lambda site, urls, log=print: inspected.extend(urls) or {})
    monkeypatch.setattr(publish_index, "publish", lambda ctx, module, site, lines: {"lines": lines})
    res = publish_index.run(_ctx(DAY), SITE)
    assert a not in seen and res["engine_saves_skipped"] == 1   # the engine's own FAQ save is not a publication
    assert res["urls"] == 2 and res["unverifiable"] == 1 and inspected == [] and res["inspected"] == 0
    changelog = store.get_section("example.com", "Changelog")
    assert "FAQPage" not in changelog and "llms" not in changelog and "restore HTTP 200" not in changelog
    assert f"published {c}; unverifiable from this runner: bot challenge (HTTP 403)" in changelog
    assert "GSC inspection queued for 2026-12-03" in changelog
    act = next(x for x in store.actions() if x["key"] == "crawler vantage example.com")
    assert act["owner"] == "Owner" and act["link"] == c
    assert not any("restore HTTP" in x["action"] for x in store.actions())
