"""v22 (C32.D): the crawl skips a URL whose sitemap lastmod has not moved since a clean check within FRESH_DAYS;
the always-checked pages stay daily, every URL still gets its weekly turn, and a URL without a lastmod is never
skipped (no evidence it is unchanged)."""
from collections import Counter
from datetime import date

from aeo.config import Site, norm_url
from aeo.discover import SitemapEntry
from aeo.modules import crawler

DAY = date(2026, 12, 13)
U = lambda p: f"https://ex.com/{p}/"  # noqa: E731


def _sm(n, lastmod="2026-11-01"):
    return {U(f"p{i}"): SitemapEntry(U(f"p{i}"), lastmod) for i in range(n)}


def _rows(sm, status=200):
    return {f"{u}|Googlebot": {"status": status} for u in sm}


def test_fresh_needs_same_lastmod_a_recent_clean_check_and_a_lastmod():
    sm = _sm(4)
    sm[U("p3")] = SitemapEntry(U("p3"), "")
    checked = {norm_url(U("p0")): "2026-12-12", norm_url(U("p1")): "2026-12-01", norm_url(U("p2")): "2026-12-12",
               norm_url(U("p3")): "2026-12-12"}
    lastmods = {norm_url(U("p0")): "2026-11-01", norm_url(U("p1")): "2026-11-01", norm_url(U("p2")): "2026-10-01",
                norm_url(U("p3")): ""}
    fresh = crawler.fresh_urls(sm, checked, lastmods, _rows(sm), DAY)
    assert fresh == {norm_url(U("p0"))}, "p1 is due weekly, p2's lastmod moved, p3 has no lastmod"
    assert crawler.fresh_urls(sm, checked, lastmods, _rows(sm, 403), DAY) == set(), "a blocked last fetch is re-tested"


def test_the_page_set_skips_fresh_urls_but_keeps_the_always_set():
    site = Site(domain="ex.com", max_pages=250)
    sm = _sm(40)
    fresh = {norm_url(u) for u in sm}
    urls, full = crawler.build_page_set(site, sm, {norm_url(U("p5")): 9.0}, Counter(), DAY, {}, {}, fresh)
    assert set(urls) == {site.home, U("p5")}, "home (critical) and the top-demand page stay daily"
    before, _ = crawler.build_page_set(site, sm, {norm_url(U("p5")): 9.0}, Counter(), DAY, {}, {})
    assert len(before) == 41 and len(urls) == 2
