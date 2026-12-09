"""Unit tests for the rules every module depends on. No network: HTTP is never called."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from aeo import store
from aeo.config import Engine, Site, clean_url, load, norm_url
from aeo.discover import parse_llms, parse_robots, parse_sitemap
from aeo.page import parse
from aeo.score import PageContext, answers_first, audit

SITE = Site(domain="plantastichaven.com", name="PlantasticHaven", brand_names=["PlantasticHaven", "Plantastic Haven"],
            brand_exclusions=["Plantastic Havens Nursery"], topics=["houseplant care"], competitors=["thespruce.com"])

ARTICLE = """<!doctype html><html lang="en"><head><title>How Cold Can Philodendron Tolerate? | PlantasticHaven</title>
<meta name="description" content="Philodendrons tolerate temperatures down to about 55°F (13°C); below 50°F leaves get damaged. Here is how to protect them.">
<link rel="canonical" href="https://plantastichaven.com/how-cold-can-philodendron-tolerate/">
<meta property="og:image" content="https://plantastichaven.com/img.jpg">
<meta property="article:published_time" content="2026-01-10T10:00:00+00:00">
<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"BlogPosting","headline":"x","author":{"@type":"Person","name":"Ana"},"datePublished":"2026-01-10"},{"@type":"BreadcrumbList"}]}</script>
<script>var x = "lots of javascript";</script></head><body><nav><a href="/">Home</a></nav>
<article><div class="entry-content"><h1>How Cold Can Philodendron Tolerate?</h1>
<p>Philodendrons tolerate temperatures down to about 55°F (13°C). Below 50°F the leaves are damaged, and frost kills the plant within hours.</p>
<div class="ez-toc-container"><p>Table of contents lorem</p></div>
<h2>What temperature is too cold for a philodendron?</h2><p>Anything below 50°F (10°C) for more than a few hours is too cold for most philodendron varieties and causes leaf damage.</p>
<h2>How do I protect a philodendron in winter?</h2><p>Move it away from drafty windows, keep it above 60°F and water less often because growth slows down in winter months.</p>
<ul><li>Keep above 60°F</li><li>Avoid drafts</li></ul>
<h2>Frequently asked questions</h2>
<h3>Can a philodendron survive frost?</h3><p>No. Frost damages the leaf cells within hours and usually kills the plant outright.</p>
<h3>Should I mist my philodendron in winter?</h3><p>Misting adds little humidity; a pebble tray or humidifier works better in heated rooms.</p>
<p>Sources: <a href="https://extension.umn.edu/houseplants/philodendron">University of Minnesota Extension</a> and
<a href="https://www.amazon.com/dp/B000?tag=papalex-ph-20">this thermometer</a>.</p>
</div></article><footer>As an Amazon Associate we earn from qualifying purchases.</footer></body></html>"""


def test_parse_article_facts():
    p = parse("https://plantastichaven.com/how-cold-can-philodendron-tolerate/", ARTICLE)
    assert p.title.startswith("How Cold Can Philodendron")
    assert p.h1s == ["How Cold Can Philodendron Tolerate?"]
    assert {"BlogPosting", "BreadcrumbList"} <= set(p.jsonld_types)
    assert p.author == "Ana" and p.published == "2026-01-10"
    assert p.intro.startswith("Philodendrons tolerate temperatures")
    assert "Table of contents" not in p.main_text  # TOC is chrome, not copy
    assert [q.question for q in p.faq] == ["Can a philodendron survive frost?", "Should I mist my philodendron in winter?"]
    assert p.faq[0].answer.startswith("No. Frost")
    assert p.affiliate_links == 1 and p.affiliate_unsponsored == 1 and p.disclosure
    assert p.authority_links == 1
    assert p.question_headings == 4 and p.lists == 1
    assert not p.app_shell  # short, but real copy
    from aeo.page import is_shell
    assert is_shell(17, "<html><body><div id=\"root\"></div></body></html>") and is_shell(900, '<div id="__next"></div>')
    assert not is_shell(1225, "<p>Contact us</p>")


def test_answers_first():
    ok, _ = answers_first("Philodendrons tolerate temperatures down to about 55°F before leaves are damaged.", "how cold can philodendron tolerate")
    assert ok
    bad, why = answers_first("In this article we will explore everything about plants and more.", "how cold can philodendron tolerate")
    assert not bad and "filler" in why
    off, why = answers_first("Plants are wonderful companions that brighten every home and office space.", "how cold can philodendron tolerate")
    assert not off and "terms" in why


def test_audit_no_longer_scores_faq_markup_and_flags_noindex():
    p = parse("https://plantastichaven.com/how-cold-can-philodendron-tolerate/", ARTICLE.replace("Anything below", "Anything below " + "word " * 700))
    a = audit(p, PageContext(site=SITE, question="how cold can philodendron tolerate", today=date(2026, 11, 28)))
    codes = a.codes()
    assert "faq_schema_missing" not in codes and not any(i.auto == "faq_schema" for i in a.issues)   # FAQ rich results ended 2026-05-07
    assert "no_direct_answer" not in codes
    assert a.kind == "article" and 0 < a.score < 100
    p2 = parse("https://plantastichaven.com/x/", ARTICLE.replace("<head>", '<head><meta name="robots" content="noindex,follow">'))
    assert audit(p2, PageContext(site=SITE)).score == 0


def test_robots_longest_match_and_groups():
    r = parse_robots("User-agent: *\nDisallow: /wp-admin/\nAllow: /wp-admin/admin-ajax.php\n\nUser-agent: GPTBot\nUser-agent: CCBot\nDisallow: /\n\nSitemap: https://x.com/sitemap_index.xml")
    assert not r.allowed("GPTBot", "/post/") and not r.allowed("CCBot", "/")
    assert r.allowed("ClaudeBot", "/post/") and not r.allowed("ClaudeBot", "/wp-admin/x")
    assert r.allowed("Googlebot", "/wp-admin/admin-ajax.php")
    assert "GPTBot" in r.blocked_ai() and "ClaudeBot" not in r.blocked_ai()
    assert r.blocked_retrieval() == []  # GPTBot/CCBot are training crawlers: a policy choice, not scored
    assert parse_robots("User-agent: OAI-SearchBot\nDisallow: /").blocked_retrieval() == ["OAI-SearchBot"]
    assert r.sitemaps == ["https://x.com/sitemap_index.xml"]


def test_sitemap_and_llms_parsing():
    idx = '<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>https://x.com/post-sitemap.xml</loc></sitemap></sitemapindex>'
    assert parse_sitemap(idx)[0] == ["https://x.com/post-sitemap.xml"]
    urlset = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://x.com/a/</loc><lastmod>2026-11-20T10:00:00+00:00</lastmod></url></urlset>'
    pages = parse_sitemap(urlset)[1]
    assert pages[0].url == "https://x.com/a/" and pages[0].lastmod.startswith("2026-11-20")
    l = parse_llms("# X\n\n> Summary line\n\n## Guides\n- [A](https://x.com/a/): about a\n")
    assert l.title == "X" and l.summary == "Summary line" and "x.com/a" in l.urls


def test_url_normalisation():
    assert norm_url("https://www.X.com/a/?utm_source=z") == "x.com/a"
    assert clean_url("https://www.x.com/a/?utm_source=z&id=3") == "x.com/a?id=3"
    assert SITE.owns("https://www.plantastichaven.com/x") and not SITE.owns("thespruce.com")


# ---------------- crawler monitor rules ----------------

def test_crawler_regression_rules():
    from aeo.modules.crawler import compare_fetch
    old = {"status": 200, "bytes": 41200, "text": 9000, "shell": False, "robots": "", "canonical": "https://x.com/a/", "jsonld": 2,
           "types": ["Article", "FAQPage"], "faq": True, "org": True, "title": "A", "h1": "A", "redirects": 0}
    new = dict(old, bytes=3195, text=17, shell=True, robots="noindex,nofollow,noarchive", jsonld=0, faq=False, org=False, types=[])
    google = dict(old)
    regs, fixes = compare_fetch("https://x.com/a/", "GPTBot", old, new, google, critical=True)
    codes = {r["code"] for r in regs}
    assert {"robots_meta", "bytes_drop", "app_shell", "ua_mismatch", "jsonld_removed", "org_removed"} <= codes
    assert "faq_removed" not in codes   # no Google FAQ rich results since 2026-05-07
    regs, fixes = compare_fetch("https://x.com/a/", "GPTBot", new, old, google, critical=True)
    assert {"app_shell", "jsonld_added"} <= {f["code"] for f in fixes}
    regs, _ = compare_fetch("https://x.com/a/", "Googlebot", old, {"status": 503, "error": ""}, None, critical=False)
    assert regs[0]["code"] == "status"
    assert compare_fetch("u", "GPTBot", None, new, google, False) == ([], [])


def test_page_set_rotation_covers_every_url_weekly():
    from aeo.discover import SitemapEntry
    from aeo.modules.crawler import build_page_set
    site = Site(domain="x.com", max_pages=40)
    sitemap = {f"https://x.com/p{i}/": SitemapEntry(f"https://x.com/p{i}/", "2025-01-01") for i in range(300)}
    seen = set()
    for d in range(7):
        urls, full = build_page_set(site, sitemap, {}, __import__("collections").Counter(), date(2026, 11, 23) + timedelta(days=d))
        seen |= set(urls)
        assert "https://x.com/" in urls and "https://x.com/" in full
    assert set(sitemap) <= seen


# ---------------- answers and the lost-citation alert ----------------

def _ans(qid, engine, day, named=False, cited=False, text="", cites=()):
    return {"qid": qid, "engine": engine, "question": f"question {qid}", "monitor": "buyer", "created": f"{day}T07:00:00+00:00",
            "named": named, "cited": cited, "text": text, "citations": [{"url": u, "title": ""} for u in cites]}


def test_brand_detection():
    from aeo.modules.answers import named
    assert named("Try Plantastic Haven's guide", SITE)
    assert named("plantastichaven.com explains it", SITE)
    assert named("see plantastic-haven for tips", SITE)
    assert not named("Plantastic Havens Nursery sells plants", SITE)
    assert not named("Fantastic haven for plants", SITE)


def test_lost_citation_rules():
    from aeo.modules.lost_citation import detect
    y = date(2026, 11, 28)
    reg = {"questions": [{"id": "q1", "text": "question q1", "monitor": "brand", "added": "2026-10-01"},
                         {"id": "q2", "text": "question q2", "monitor": "buyer", "added": "2026-10-01"},
                         {"id": "q3", "text": "question q3", "monitor": "buyer", "added": "2026-11-26"}]}
    b = [_ans("q1", "chatgpt", y - timedelta(days=d), named=True, cited=True, cites=["https://plantastichaven.com/a/"]) for d in (2, 3, 4)]
    b += [_ans("q2", "gemini", y - timedelta(days=d)) for d in (2, 3)]
    b += [_ans("q3", "claude", y - timedelta(days=1), named=True)]
    yrows = [_ans("q1", "chatgpt", y, text="The Spruce says", cites=["https://thespruce.com/x", "https://newsite.com/1"]),
             _ans("q2", "gemini", y, named=True, cites=["https://plantastichaven.com/b/", "https://newsite.com/2"]),
             _ans("q3", "claude", y, cites=["https://newsite.com/3"])]
    flags = detect(SITE, yrows, b, reg, ["thespruce.com"], y)
    types = sorted(f["type"] for f in flags)
    assert types == ["LOST CITE", "LOST NAME", "NEW SOURCE", "TAKEOVER", "WIN"]
    assert next(f for f in flags if f["type"] == "TAKEOVER")["competitor"] == "thespruce.com"
    assert not any(f["qid"] == "q3" for f in flags)  # new question, insufficient baseline


# ---------------- citation hunt rubric ----------------

def test_citation_score_and_classes():
    from aeo.modules.citation_hunt import classify, priority, score
    s = score(cites=8, engines=3, fit=3, feasibility="High")  # 12 + 4.5 + 9 + 6
    assert s == 31.5 and priority("High", s) == "P1"
    assert priority("Medium", score(2, 2, 3, "Medium")) == "P2"   # 4+3+9+3 = 19
    assert priority("Low", score(1, 1, 1, "Low")) == "P3"
    assert classify("https://www.reddit.com/r/houseplants/comments/abc/x/", "x", SITE, [], True, False) == ("Reddit thread", "High")
    assert classify("https://extension.umn.edu/x", "x", SITE, [], True, False)[1] == "Not possible"
    assert classify("https://garden.org/best-houseplants", "10 Best Houseplants for Beginners", SITE, [], True, False) == ("Listicle/review", "High")
    assert classify("https://www.thespruce.com/best-x", "Best X", SITE, ["thespruce.com"], True, False) == ("Competitor listicle", "Low odds")
    assert classify("https://github.com/acme/sdk", "sdk", SITE, [], True, False)[1] == "Not possible"


# ---------------- SEO opportunities ----------------

def test_opportunities():
    from aeo.modules.opportunities import expected_ctr, find
    from aeo.searchdata import SearchData
    sd = SearchData(domain="x.com", queries=[
        {"page": "https://x.com/a/", "query": "how cold can philodendron tolerate", "clicks": 2, "impressions": 400, "position": 7.2},
        {"page": "https://x.com/b/", "query": "spider plant look alike", "clicks": 1, "impressions": 300, "position": 2.1},
        {"page": "https://x.com/c/", "query": "how often to water a snake plant in winter", "clicks": 0, "impressions": 120, "position": 34.0}])
    audit_rows = {"x.com/a": {"url": "https://x.com/a/", "title": "Philodendron cold", "kind": "article"},
                  "x.com/c": {"url": "https://x.com/c/", "title": "Monstera care", "kind": "article"}}
    items = find(SITE, sd, audit_rows, {"x.com/a": 40})
    kinds = {i["type"] for i in items}
    assert {"striking", "gap", "decay"} <= kinds and "ctr" not in kinds   # CTR fixes come from search-console-seo
    covered = find(SITE, sd, audit_rows, {}, covered={("x.com/a", "how cold can philodendron tolerate")})
    assert not any(i["query"] == "how cold can philodendron tolerate" for i in covered)
    assert expected_ctr(1) > expected_ctr(5) > expected_ctr(15)


# ---------------- scheduler ----------------

def test_autopilot_cadence(tmp_path):
    from aeo.cli import due
    cfg = load("sites.yaml")
    monday, first_tue, third_tue = date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 15)
    assert {"weekly", "opportunities", "monetize", "reddit", "crawl", "alert", "standup"} <= set(due(monday, "morning", cfg))
    assert "answerability" in due(first_tue, "morning", cfg) and "hunt" in due(first_tue, "morning", cfg)
    assert "answerability" not in due(third_tue, "morning", cfg)
    assert "reddit" not in due(date(2026, 12, 5), "morning", cfg)  # Saturday
    assert due(monday, "afternoon", cfg) == ["control", "publish-index"]   # every slot applies pending decisions first
    steps = due(monday, "morning", cfg)
    assert steps.index("crawl") < steps.index("alert") < steps.index("standup")


# ---------------- fixer output ----------------

def test_fixer_blocks_are_safe():
    from aeo.modules.fixer import answer_block, faq_block
    blk = faq_block("https://x.com/a/", [{"q": "Is it </script> safe?", "a": "Yes."}, {"q": "Q2?", "a": "A2"}], gutenberg=True)
    assert "<!-- wp:html -->" in blk and '"FAQPage"' in blk and "</script> safe" not in blk
    data = json.loads(blk.split('ld+json">', 1)[1].split("</script>")[0].replace("<\\/", "</"))
    assert data["mainEntity"][0]["acceptedAnswer"]["text"] == "Yes."
    ab = answer_block("Water <b>weekly</b>.", gutenberg=False)
    assert "&lt;b&gt;" in ab and "aeo-quick-answer" in ab


def test_numbers_grounded():
    from aeo.modules.answerability import numbers_grounded
    assert numbers_grounded("Keep it above 55°F.", "philodendrons like 55 degrees")
    assert not numbers_grounded("Keep it above 45°F.", "philodendrons like 55 degrees")


# ---------------- engines (no network) ----------------

def test_openai_and_gemini_parsing(monkeypatch):
    from aeo import engines
    openai_out = {"output": [{"type": "web_search_call", "action": {"sources": [{"type": "url", "url": "https://a.com/x"}]}},
                             {"type": "message", "content": [{"type": "output_text", "text": "Answer [a](https://a.com/x)",
                                                              "annotations": [{"type": "url_citation", "url": "https://a.com/x", "title": "A"}]}]}]}
    gemini_out = {"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}, {"text": "Final answer"}]},
                                  "groundingMetadata": {"groundingChunks": [{"web": {"uri": "https://b.com/y", "title": "b.com"}}],
                                                        "groundingSupports": [{"groundingChunkIndices": [0]}]}}]}
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(engines, "_post", lambda url, h, b: openai_out if "openai" in url else gemini_out)
    a = engines.ask(Engine("chatgpt", "openai", "gpt-6-luna"), "q?", "x.com", "q1", "buyer")
    assert a.text.startswith("Answer") and a.citations[0]["url"] == "https://a.com/x" and not a.error
    g = engines.ask(Engine("gemini", "gemini", "gemini-3.8-flash"), "q?")
    assert g.text == "Final answer" and g.citations[0]["url"] == "https://b.com/y"
    monkeypatch.setattr(engines, "_post", lambda *a: (_ for _ in ()).throw(RuntimeError("HTTP 500: boom")))
    assert "boom" in engines.ask(Engine("chatgpt", "openai", "m"), "q?").error  # never raises


# ---------------- records and the master doc ----------------

def test_actions_dedupe_and_master_doc(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    row, created = store.add_action("plantastichaven.com", "add FAQPage schema to https://plantastichaven.com/a/", "test", "Eng")
    _, again = store.add_action("plantastichaven.com", "Add FAQPage schema to https://plantastichaven.com/a/ ", "test", "Eng")
    assert created and not again and len(store.open_actions()) == 1
    store.add_alerts("plantastichaven.com", [{"date": "2026-11-28", "type": "WIN", "engine": "gemini", "question": "q", "detail": "d", "fix": "keep"}])
    from aeo import masterdoc
    cfg = load("sites.yaml")
    masterdoc.render_all(cfg, [cfg.site("plantastichaven.com")], date(2026, 11, 28))
    doc = (tmp_path / "master" / "plantastichaven.com.md").read_text(encoding="utf-8")
    assert "## Action tracker" in doc and "add FAQPage schema" in doc and "## Alert log" in doc and "WIN" in doc
    assert store.close_action(row["id"]) and not store.open_actions()


def test_standup_verifies_done_from_audit():
    from aeo.modules.standup import verify_done
    row = {"action": "add FAQPage schema to https://x.com/a/", "added": "2026-11-20", "link": "", "evidence": ""}
    audit_rows = {"x.com/a": {"url": "https://x.com/a/", "checked": "2026-11-27", "kind": "article", "words": 900, "issues": []}}
    assert "FAQ rich results" in verify_done(row, audit_rows, [], "2026-11-20")   # FAQ asks are retired
    row = {"action": "add a comparison table to https://x.com/a/", "added": "2026-11-20", "link": "", "evidence": "", "source": "docs pass"}
    audit_rows["x.com/a"]["issues"] = [{"code": "no_lists_tables"}]
    assert verify_done(row, audit_rows, [], "2026-11-20") == ""
    audit_rows["x.com/a"]["issues"] = []
    assert "no_lists_tables resolved" in verify_done(row, audit_rows, [], "2026-11-20")


def test_llms_txt_generation():
    from aeo.modules.generate import llms_txt
    rows = [{"url": "https://x.com/", "kind": "home", "status": 200, "score": 80, "meta_description": "Plant care guides.", "issues": []},
            {"url": "https://x.com/a/", "kind": "article", "status": 200, "score": 70, "title": "Guide [A]", "meta_description": "About A", "demand": 9, "issues": []},
            {"url": "https://x.com/n/", "kind": "article", "status": 200, "score": 0, "title": "Hidden", "issues": [{"code": "noindex"}]}]
    txt = llms_txt(SITE, rows)
    assert txt.startswith("# PlantasticHaven") and "> Plant care guides." in txt
    assert "- [Guide (A)](https://x.com/a/): About A" in txt and "Hidden" not in txt


def test_answer_rotation_prefers_unasked_and_respects_budget(tmp_path, monkeypatch):
    from aeo.modules.answers import plan
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    cfg = load("sites.yaml")
    cfg.ai_provider = "auto"    # the rotation itself; the repo's sites.yaml says none (owner decision 2026-12-09)
    site = cfg.site("plantastichaven.com")
    reg = {"questions": [{"id": f"q{i}", "text": f"question {i}", "monitor": "brand" if i == 3 else "buyer"} for i in range(1, 5)]}
    day = date(2026, 11, 28)
    store.append_jsonl(store.data("answers", site.domain, "2026-11-27.jsonl"),
                       [{"qid": "q1", "engine": "chatgpt", "created": "2026-11-27T07:00:00+00:00", "error": ""}])
    jobs = plan(cfg, site, reg, day, budget=5)
    assert len(jobs) == 5
    assert ("q1", "chatgpt") not in {(q["id"], e.name) for q, e in jobs}   # asked yesterday: goes last
    assert jobs[0][0]["id"] == "q3"                                        # brand questions break ties
    assert {e.name for _, e in jobs} == {"chatgpt", "gemini"}              # only engines with keys


def test_title_template_and_bare_llms_links():
    from aeo.modules.opportunities import title_template
    rows = {str(i): {"title": f"A fairly long article title number {i} about running shoes | GearUpToFit",
                     "issues": [{"code": "title_length"}]} for i in range(12)}
    t = title_template(rows)
    assert t and '"| GearUpToFit"' in t["action"] and "12 titles" in t["action"]
    assert title_template({"1": {"title": "x" * 70, "issues": [{"code": "title_length"}]}}) is None
    l = parse_llms("# X\n- How to get rid of mice (Safe Plan): https://micegoneguide.com/how-to-get-rid-of-mice/\nSitemap: https://x.com/sitemap.xml.")
    assert ("How to get rid of mice (Safe Plan)", "https://micegoneguide.com/how-to-get-rid-of-mice/") in l.links
    assert "x.com/sitemap.xml" in l.urls


def test_challenge_detection_and_vantage_check(monkeypatch):
    from aeo import http
    from aeo.http import Fetched, is_challenge
    from aeo.modules import crawler

    cf = "<!DOCTYPE html><html><head><title>Just a moment...</title></head><body>challenge-platform</body></html>"
    assert is_challenge(403, {}, cf)
    assert is_challenge(200, {"cf-mitigated": "challenge"}, "")
    assert not is_challenge(403, {}, "<html><title>Forbidden</title></html>")
    assert not is_challenge(200, {}, ARTICLE)
    assert crawler.coarse(212267) == 210000 and crawler.coarse(0) == 0
    page = Fetched(url="u", status=200, final_url="u", text=ARTICLE, headers={"content-type": "text/html"}, bytes=len(ARTICLE))
    assert "ms" not in crawler.quick_facts(page)
    wall = Fetched(url="u", status=403, final_url="u", text=cf, headers={"content-type": "text/html"}, bytes=len(cf))
    assert crawler.quick_facts(wall).get("challenge") and crawler.blocked(crawler.quick_facts(wall))

    forbidden = Fetched(url="u", status=403, final_url="u", text="<html><title>Forbidden</title></html>",
                        headers={"content-type": "text/html"}, bytes=40)
    urls = [f"https://plantastichaven.com/p{i}/" for i in range(5)]

    def run_with(crawler_gets, browser_gets):
        facts = {f"{u}|{ua}": crawler.quick_facts(crawler_gets) for u in urls for ua in ("Googlebot", "GPTBot")}
        facts[f"{urls[0]}|Googlebot"] = crawler.quick_facts(page)
        monkeypatch.setattr(crawler, "fetch", lambda u, **kw: browser_gets)
        monkeypatch.setattr(crawler, "pmap", lambda fn, items, workers=1: [fn(i) for i in items])
        return crawler.vantage_check(SITE, facts, log=lambda *_: None)[0]

    # a bot challenge to a crawler name from a non-crawler network proves nothing, even when a browser gets through
    assert run_with(wall, page) == set(urls)
    # a plain 403 that a browser from the same runner gets too: the runner is blocked
    assert run_with(forbidden, forbidden) == set(urls)
    # a plain 403 that a browser does not get: the crawler block is real and stays a regression
    assert run_with(forbidden, page) == set()

    monkeypatch.setenv("AEO_BYPASS_TOKEN", "t0k")
    monkeypatch.setattr(http, "OWNED_HOSTS", {"plantastichaven.com"})
    assert http._extra_headers("https://www.plantastichaven.com/x") == {"X-AEO-Engine": "t0k"}
    assert http._extra_headers("https://example.com/") == {}


def test_cloudflare_bypass_script(monkeypatch, capsys):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("cfb", Path(__file__).resolve().parents[1] / "infra" / "cloudflare_bypass.py")
    cfb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cfb)
    calls, state = [], {"rules": [{"id": "r0", "description": "block bad bots", "expression": "x"}]}

    def fake(self, method, path, body=None):
        calls.append((method, path, body))
        if path.startswith("/zones?name="):
            name = path.split("=", 1)[1]
            return 200, {"result": [{"id": "z-" + name, "name": name, "plan": {"legacy_id": "free", "name": "Free Website"}}]}
        if path.endswith("/bot_management"):
            return 200, {"result": {"fight_mode": False}}
        if path.endswith("/entrypoint"):
            return 200, {"result": {"id": "rs1", "rules": state["rules"]}}
        if method == "POST":
            return 200, {"result": {}}
        return 404, {}

    monkeypatch.setattr(cfb.CF, "call", fake)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "cf")
    monkeypatch.setenv("AEO_BYPASS_TOKEN", "t0k")
    assert cfb.main(["--site", "plantastichaven.com"]) == 0  # dry run: reads only
    assert all(m == "GET" for m, _, _ in calls) and "would add the rule first" in capsys.readouterr().out
    calls.clear()
    assert cfb.main(["--apply", "--site", "plantastichaven.com"]) == 0
    post = [c for c in calls if c[0] == "POST"]
    assert len(post) == 1 and post[0][2]["position"] == {"before": ""}
    body = post[0][2]
    assert body["action"] == "skip" and body["expression"] == '(http.request.headers["x-aeo-engine"][0] eq "t0k")'
    assert "http_request_sbfm" not in body["action_parameters"]["phases"]  # Free plan has no Super Bot Fight Mode
    assert "t0k" not in capsys.readouterr().out  # the token is never printed


def test_setup_secrets_flow(monkeypatch, capsys):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("setup_secrets", Path(__file__).resolve().parents[1] / "infra" / "setup_secrets.py")
    ss = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(__import__("sys").modules, "setup_secrets", ss)  # dataclasses look the module up
    spec.loader.exec_module(ss)

    class Resp:
        def __init__(self, code, body=None):
            self.status_code, self._body, self.text = code, body or {}, json.dumps(body or {})

        def json(self):
            return self._body

    sets = []

    def fake_gh(*args, value=None):
        if args[:2] == ("secret", "list"):
            return type("R", (), {"returncode": 0, "stdout": "AEO_BYPASS_TOKEN\t2026-11-28\n", "stderr": ""})()
        sets.append((args, value))
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    keys = iter(["sk-good", "sk-bad"])
    monkeypatch.setattr(ss, "gh", fake_gh)
    monkeypatch.setattr(ss.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(ss.getpass, "getpass", lambda prompt="": next(keys))
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    monkeypatch.setattr(ss.requests, "get", lambda url, **kw: Resp(200 if kw["headers"]["Authorization"].endswith("good") else 401))

    assert ss.main(["--only", "OPENAI_API_KEY"]) == 0          # good key: checked, then saved
    assert sets == [(("secret", "set", "OPENAI_API_KEY", "--repo", ss.REPO), "sk-good")]
    assert ss.main(["--only", "OPENAI_API_KEY", "--all"]) == 0  # rejected key, "save anyway?" -> n
    assert len(sets) == 1
    out = capsys.readouterr().out
    assert "sk-good" not in out and "sk-bad" not in out and "rejected (401)" in out

    # WordPress: an author account cannot run the fixer
    monkeypatch.setattr(ss.requests, "get", lambda url, **kw: Resp(200, {"name": "Ana", "roles": ["author"], "capabilities": {"edit_posts": True}}))
    ok, msg = ss.check_wp("frenchyfab.com")({"WP_AUTH_FRENCHYFAB_COM": "ana:abcd efgh"})
    assert ok is False and "Editor or Administrator" in msg


def test_setup_secrets_reads_wordpress_logins_from_a_file(tmp_path, monkeypatch, capsys):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("setup_secrets", Path(__file__).resolve().parents[1] / "infra" / "setup_secrets.py")
    ss = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(__import__("sys").modules, "setup_secrets", ss)
    spec.loader.exec_module(ss)

    app1, app2 = "Abcd 1234 Efgh 5678 Ijkl 9012", "Zzzz Yyyy Xxxx Wwww Vvvv Uuuu"
    login = "Adm!nL0gin#Secret"
    f = tmp_path / "creds.txt"
    f.write_text("Website\tUsername\tRest API\twp-admin\n"
                 f"https://frenchyfab.com\tAlex\t{app1}\t{login}\n"
                 f"https://www.plantastichaven.com/\tAdmin\t{app2}\t{login}\n"
                 f"https://notmine.example\tx\t{app1}\t{login}\n"
                 f"https://gearuptofit.com\tadmin\t{login}\t{login}\n", encoding="utf-8")
    domains = ["frenchyfab.com", "plantastichaven.com", "gearuptofit.com", "micegoneguide.com"]
    vals, notes = ss.read_wp_file(f'"{f}"', domains)
    assert vals == {"WP_AUTH_FRENCHYFAB_COM": f"Alex:{app1}", "WP_AUTH_PLANTASTICHAVEN_COM": f"Admin:{app2}"}
    assert login not in json.dumps(vals) and login not in " ".join(notes)       # the wp-admin column is never used
    assert any("gearuptofit.com" in n and "format" in n for n in notes)          # a login password in the API column is refused
    assert any("notmine.example" in n for n in notes) and "micegoneguide.com: not in the file" in notes

    # no application-password column at all: nothing is read
    g = tmp_path / "bad.csv"
    g.write_text("Site,User,Password\nfrenchyfab.com,Alex,whatever\n", encoding="utf-8")
    assert ss.read_wp_file(g, domains)[0] == {}

    # end to end: values go to `gh secret set` only, never to the screen
    sets = []

    def fake_gh(*args, value=None):
        if args[:2] == ("secret", "list"):
            return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
        sets.append((args[2], value))
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    class Resp:
        status_code, text = 200, "{}"

        def json(self):
            return {"name": "Owner", "roles": ["administrator"]}

    monkeypatch.setattr(ss, "gh", fake_gh)
    monkeypatch.setattr(ss.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(ss.requests, "get", lambda url, **kw: Resp())
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    monkeypatch.setattr(ss.getpass, "getpass", lambda prompt="": (_ for _ in ()).throw(AssertionError("asked for a password")))
    assert ss.main(["--wordpress-file", str(f)]) == 0
    assert ("WP_AUTH_FRENCHYFAB_COM", f"Alex:{app1}") in sets and ("WP_AUTH_PLANTASTICHAVEN_COM", f"Admin:{app2}") in sets
    out = capsys.readouterr().out
    assert app1 not in out and app2 not in out and login not in out
