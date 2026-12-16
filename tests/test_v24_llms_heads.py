"""v24: the rotating llms.txt check never asks again (HEAD) an address this run's own crawl already fetched; on
2026-12-16 245 of 769 llms.txt HEADs did (plantastichaven 110 of 120)."""
from aeo.config import Site
from aeo.discover import LlmsTxt
from aeo import store
from aeo.modules import crawler
from test_engine_v4_eng import DAY, _ctx, _pages, _u, _wire


def test_llms_links_fetched_this_run_are_not_asked_again_and_dead_ones_still_count(tmp_path, monkeypatch):
    pages = _pages(3)
    pages.pop(_u("p2"))                       # gone from the site (and the sitemap): asked with a HEAD
    calls = []
    links = [(u, u) for u in pages] + [("gone", _u("p2"))]
    _wire(monkeypatch, tmp_path, pages, calls=calls,
          llms={"now": [LlmsTxt(url="https://example.com/llms.txt", status=200, links=links)]})
    site = Site(domain="example.com", name="Ex", brand_names=["Ex"])
    res = crawler.run(_ctx(DAY), site)
    heads = [u for u, ua, _ in calls if ua == "browser" and "llms.txt" not in u]
    assert heads == [_u("p2")]                 # origin/main: every sitemap page is asked again
    assert res.get("llms_heads_spared") == len(pages)
    base = store.read_json(store.data("crawl", "example.com.json"))
    assert base["llms_dead"] == [_u("p2")]


def test_a_link_the_crawl_found_dead_is_judged_from_that_fetch():
    facts = {"https://example.com/a/|Googlebot": {"status": 404}, "https://example.com/b/|Googlebot": {"status": 200},
             "https://example.com/c/|Googlebot": {"status": 403, "challenge": True}}
    known = crawler.llms_known(["https://example.com/a/", "https://example.com/b/", "https://example.com/c/",
                                "https://example.com/d/", "https://example.com/e/"], facts,
                               fresh={"example.com/d", "example.com/e"},
                               sitemap=["https://example.com/d/", "https://example.com/e/"],
                               rows={"https://example.com/d/|Googlebot": {"status": 200}})
    # e is fresh by norm_url but has no clean stored row of its own: asked
    assert known == {"https://example.com/a/": 404, "https://example.com/b/": 200, "https://example.com/d/": 200}
