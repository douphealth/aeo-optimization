"""v27 C38.C: a redirect's Location that this run already fetched as Googlebot (or a fresh page's clean stored row)
is not GET again by the internal-link check. Replay of 2026-12-18: 27 of 73 Locations were the same GET again."""
from __future__ import annotations

from aeo.config import Site, exact_key
from aeo.http import Fetched
from aeo.modules import crawler
from test_engine_v4_eng import DAY, PAGE, _ctx, _u, _wire


def _site_with_old_link(monkeypatch, tmp_path, calls, target_status=200):
    target = _u("new")
    pages = {"https://example.com/": PAGE.format(url="https://example.com/", links='<a href="/old/">old</a>'),
             target: PAGE.format(url=target, links="")}
    fetch_as = _wire(monkeypatch, tmp_path, pages, calls=calls)

    def site_fetch_as(url, ua, timeout=20, headers=None, follow=True, **kw):
        if url == "https://example.com/old/":
            calls.append((url, ua, follow))
            return Fetched(url=url, status=301, final_url=url, text="", headers={"location": target})
        if url == target and target_status != 200:
            calls.append((url, ua, follow))
            return Fetched(url=url, status=target_status, final_url=url, text="<html>x</html>",
                           headers={"content-type": "text/html"})
        return fetch_as(url, ua, timeout=timeout, headers=headers, follow=follow, **kw)
    monkeypatch.setattr(crawler, "fetch_as", site_fetch_as)
    return target


def test_a_location_fetched_today_as_googlebot_is_not_fetched_again(tmp_path, monkeypatch):
    calls: list = []
    target = _site_with_old_link(monkeypatch, tmp_path, calls)
    crawler.run(_ctx(DAY), Site(domain="example.com", name="Ex", brand_names=["Ex"]))
    gets = [c for c in calls if c[0] == target and c[1] == "Googlebot"]
    assert len(gets) == 1                          # origin/main: 2 (the crawl's GET and the redirect's final GET)
    from aeo import store
    links = store.read_json(store.data("crawl", "example.com-redirects.json"))["links"]
    assert links == [{"source": "https://example.com/", "href": "/old/", "status": 301, "location": target,
                      "final_status": 200, "final_canonical_self": True, "checked": str(DAY)}]


def test_a_location_that_failed_today_is_asked_again_never_answered_from_a_stored_row():
    u = _u("new")
    ok = Fetched(url=u, status=200, final_url=u, text="<html></html>", headers={"content-type": "text/html"})
    bad = Fetched(url=u, status=500, final_url=u, text="", headers={"content-type": "text/html"})
    rows = {f"{u}|Googlebot": {"status": 200, "canonical": u, "redirects": 0, "final_url": u}}
    fresh = {"example.com/new"}
    assert crawler.link_answers([u], {u: None}, {(u, "Googlebot"): ok}, {f"{u}|Googlebot": {"status": 200, "canonical": u}},
                                rows, fresh)[exact_key(u)] == {"final_status": 200, "final_canonical_self": True}
    assert crawler.link_answers([], {u: None}, {}, {}, rows, fresh)[exact_key(u)]["final_status"] == 200   # fresh row
    assert exact_key(u) not in crawler.link_answers([u], {u: None}, {(u, "Googlebot"): bad},
                                                    {f"{u}|Googlebot": {"status": 500}}, rows, fresh)
    assert exact_key(u) not in crawler.link_answers([], {u: None}, {}, {}, rows, set())          # not fresh: asked
    walled = {f"{u}|Googlebot": {"status": 200, "challenge": True, "canonical": u}}
    assert exact_key(u) not in crawler.link_answers([u], {u: None}, {(u, "Googlebot"): ok}, walled, rows, set())
    assert exact_key(u) not in crawler.link_answers([u], {u: None}, {(u, "Googlebot"): ok},
                                                    {f"{u}|Googlebot": {"status": 200}}, rows, set(), {u})


def test_check_links_asks_only_the_locations_nobody_answered(monkeypatch):
    asked = []

    def fetch_as(url, ua, timeout=15, tries=2, follow=True, **kw):
        asked.append((url, follow))
        if not follow:
            return Fetched(url=url, status=301, final_url=url, headers={"location": url.replace("old", "new")})
        return Fetched(url=url, status=200, final_url=url, text="<html></html>", headers={"content-type": "text/html"})
    monkeypatch.setattr(crawler, "fetch_as", fetch_as)
    monkeypatch.setattr(crawler, "LINK_INTERVAL", 0)
    site = Site(domain="example.com")
    a, b = "https://example.com/old-a/", "https://example.com/old-b/"
    got = crawler.check_links(site, [a, b], workers=1,
                              answered={exact_key("https://example.com/new-a/"): {"final_status": 200, "final_canonical_self": True}})
    assert [u for u, follow in asked if follow] == ["https://example.com/new-b/"]
    assert got[exact_key(a)]["final_status"] == 200 and got[exact_key(a)]["final_canonical_self"] is True
