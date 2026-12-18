"""v26 (C37.D): the crawler asks an off-sitemap href again only after LINK_RECHECK_DAYS; the fixer's link pass keeps
reusing the crawler's 301/308 answers while aeo.corpus remembers redirects (REDIRECT_DAYS).

2026-12-18: plantastichaven 38 hrefs (+30 redirect finals), outdoormisting 24 (+24), gearuptogrow 38, efficientgptprompts
28, frenchyfab 20, micegoneguide 11, every one asked the day before with the same answer, one a second."""
from __future__ import annotations

from datetime import date, timedelta

from aeo import store
from aeo.config import Site, exact_key
from aeo.modules import crawler, fixer

DAY = date(2026, 12, 18)


def test_a_small_sites_hrefs_are_asked_again_only_after_link_recheck_days(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = Site(domain="example.com")
    known = {"example.com": {"url": "https://example.com/", "offsite_links": [f"/old-{i}/" for i in range(12)], "issues": []}}
    asked: list = []
    monkeypatch.setattr(crawler, "check_links", lambda site, hrefs, workers=3: asked.append(list(hrefs)) or
                        {exact_key(h): {"status": 301, "location": "https://example.com/new/", "final_status": 200,
                                        "final_canonical_self": True} for h in hrefs})
    checked, stats = crawler.internal_links(site, DAY, known, {}, {})
    assert len(asked[0]) == 12 and stats["redirects"] == 12
    checked, stats = crawler.internal_links(site, DAY + timedelta(days=1), known, {}, checked)
    assert len(asked) == 1 and stats["redirects"] == 12          # origin/main asks all 12 again; the finds are kept
    checked, _ = crawler.internal_links(site, DAY + timedelta(days=crawler.LINK_RECHECK_DAYS), known, {}, checked)
    assert len(asked) == 2 and len(asked[1]) == 12


def test_the_link_pass_reuses_a_crawler_redirect_answer_while_corpus_remembers_redirects(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    old, new, dead = "https://example.com/old/", "https://example.com/new/", "https://example.com/gone/"
    store.write_json(store.data("crawl", "example.com-redirects.json"), {"checked": str(DAY), "links": [
        {"source": "https://example.com/a/", "href": old, "status": 301, "location": new, "checked": str(DAY)},
        {"source": "https://example.com/a/", "href": dead, "status": 404, "location": None, "checked": str(DAY)}]})
    site = Site(domain="example.com", name="E")
    assert set(fixer.crawler_answers(site, DAY)) == {exact_key(old), exact_key(dead)}
    later = fixer.crawler_answers(site, DAY + timedelta(days=2))
    assert later == {exact_key(old): {"status": 301, "location": new}}      # a 404 counts on its own day only
    assert fixer.crawler_answers(site, DAY + timedelta(days=4)) == {}
    assert fixer.crawler_answers(site, DAY - timedelta(days=1)) == {}       # a check after the day never counts


def test_an_llms_link_that_answered_200_is_not_asked_again_for_llms_ok_days(tmp_path, monkeypatch):
    from aeo.discover import LlmsTxt
    from test_engine_v4_eng import DAY as D4, _ctx, _pages, _u, _wire
    pages = _pages(2)
    extra = ["https://example.com/wp-content/uploads/a.pdf", "https://example.com/wp-content/uploads/b.pdf"]
    calls = []
    links = [(u, u) for u in pages] + [(u, u) for u in extra]
    fetch_as = _wire(monkeypatch, tmp_path, pages, calls=calls,
                     llms={"now": [LlmsTxt(url="https://example.com/llms.txt", status=200, links=links)]})
    from aeo.http import Fetched

    def fetch(url, head=False, **kw):       # the uploads answer 200 (off the sitemap, never crawled)
        if url in extra:
            calls.append((url, "browser", True))
            return Fetched(url=url, status=200, final_url=url, text="", headers={"content-type": "application/pdf"})
        return fetch_as(url, "browser")
    monkeypatch.setattr(crawler, "fetch", fetch)
    site = Site(domain="example.com", name="Ex", brand_names=["Ex"])
    heads = lambda: sorted(u for u, ua, _ in calls if ua == "browser" and "llms.txt" not in u)   # noqa: E731
    crawler.run(_ctx(D4), site)
    first = heads()
    assert set(extra) <= set(first)
    calls.clear()
    crawler.run(_ctx(D4 + timedelta(days=1)), site)
    assert not set(extra) & set(heads())                   # origin/main asks them again every day
    calls.clear()
    crawler.run(_ctx(D4 + timedelta(days=crawler.LLMS_OK_DAYS)), site)
    assert set(extra) <= set(heads())
