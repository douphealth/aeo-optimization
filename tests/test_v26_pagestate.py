"""v26 (C37.E): page-state evidence carries the day each page was fetched; trust probes skip pages the crawl just saw
clean, probe one spelling of a page once, run in parallel and know a trust page named after the site.

2026-12-18 (first C36.D run): 118 trust probes one after another (crawl +128 site-seconds); 57 of the pages had a clean
crawl row within 7 days; micegoneguide.com's 20-probe cap went half to /about-us and /about-us/; its noindexed
/editorial-policy-micegoneguide/ and /safety-disclaimer-micegoneguide/ were missing from the trust row."""
from __future__ import annotations

import threading
import time
from datetime import date, timedelta
from types import SimpleNamespace

from aeo import pagestate, store
from aeo.config import Site
from aeo.http import Fetched
from aeo.modules import fixer

DAY = date(2026, 12, 18)
D = "example.com"


def _crawl(rows: dict, last_checked: dict, updated=DAY):
    # the crawler sets verified_clean on the day its own Googlebot fetch saw a clean 200 (v26 review: the day a plain
    # 200 row stands for)
    store.write_json(store.data("crawl", f"{D}.json"), {"updated": str(updated), "last_checked": last_checked,
                                                       "verified_clean": last_checked,
                                                       "sitemap_urls": list(last_checked)})
    store.write_json(store.data("crawl", f"{D}-rows.json"), rows)


def test_a_crawl_row_is_dated_with_its_pages_fetch_day_so_an_old_one_gets_a_look_before_a_save(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    url = f"https://{D}/post/"
    _crawl({f"{url}|Googlebot": {"status": 200, "final_url": url, "robots": ""}},
           {f"{D}/post": str(DAY - timedelta(days=5))})
    assert pagestate.state_of(D, url, DAY)["day"] == str(DAY - timedelta(days=5))
    asked = []
    monkeypatch.setattr(fixer, "fetch_as", lambda u, ua, **kw: asked.append(kw.get("follow")) or
                        Fetched(url=u, status=200, final_url=u, text="<p>ok</p>"))
    assert pagestate.check_before_save(D, url, DAY) == "" and asked == [False]   # origin/main: no look (dated today)
    # fetched today: today's own look decides, no probe
    pagestate.reset_run()
    _crawl({f"{url}|Googlebot": {"status": 200, "final_url": url, "robots": ""}}, {f"{D}/post": str(DAY)})
    asked.clear()
    assert pagestate.check_before_save(D, url, DAY) == "" and asked == []
    # older than PROBE_DAYS: no evidence at all (the probe above recorded its own look: forget it)
    pagestate.path(D).unlink()
    _crawl({f"{url}|Googlebot": {"status": 200, "final_url": url, "robots": "noindex"}},
           {f"{D}/post": str(DAY - timedelta(days=pagestate.PROBE_DAYS + 1))})
    pagestate.reset_run()
    assert pagestate.state_of(D, url, DAY) is None


def test_trust_probes_skip_clean_crawl_rows_probe_one_spelling_once_and_overlap(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    pages = [f"https://{D}/about-us/", f"https://{D}/about-us", f"https://{D}/contact/", f"https://{D}/privacy-policy/",
             f"https://{D}/terms/"]
    store.write_json(store.data("audit", f"{D}.json"), {u: {"url": u, "issues": []} for u in pages})
    _crawl({f"https://{D}/contact/|Googlebot": {"status": 200, "final_url": f"https://{D}/contact/", "robots": "",
                                                "noindex_by": ""}},
           {f"{D}/contact": str(DAY - timedelta(days=2))})
    seen, active, peak = [], [0], [0]
    lock = threading.Lock()

    def live(url, ua, **kw):
        with lock:
            seen.append(url.split("?")[0])
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return Fetched(url=url, status=200, final_url=url, text="<p>ok</p>")
    monkeypatch.setattr(fixer, "fetch_as", live)
    got = pagestate.trust_check(SimpleNamespace(day=DAY, owner="owner"), Site(domain=D, name="E", wordpress=True))
    assert sorted(seen) == [f"https://{D}/about-us/", f"https://{D}/privacy-policy/", f"https://{D}/terms/"]
    assert got["probed"] == 3 and peak[0] > 1


def test_a_trust_slug_with_the_sites_name_is_a_trust_page_and_an_article_still_is_not():
    host = "https://micegoneguide.com"
    for p in ("/editorial-policy-micegoneguide/", "/safety-disclaimer-micegoneguide/", "/about-micegoneguide/"):
        assert pagestate.is_trust(host + p), p
    for p in ("/mice-micegoneguide/", "/food-safety-tips/", "/micegoneguide/", "/best-traps-micegoneguide-review/"):
        assert not pagestate.is_trust(host + p), p


def test_a_plain_200_row_stands_in_only_with_its_verified_clean_day_and_never_for_a_lang_copy(tmp_path, monkeypatch):
    """v26 review (C37.E): last_checked is set before the fetch and keyed without the query. A page whose fetch was
    skipped or unverifiable today keeps an older row dated today, and a ?lang= copy took its base page's day; both
    stood in for a look before a save."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    url, lang = f"https://{D}/post/", f"https://{D}/post/?lang=fr"
    row = {"status": 200, "final_url": url, "robots": "", "noindex_by": ""}
    store.write_json(store.data("crawl", f"{D}.json"), {"updated": str(DAY), "last_checked": {f"{D}/post": str(DAY)},
                                                       "verified_clean": {}, "sitemap_urls": [f"{D}/post"]})
    store.write_json(store.data("crawl", f"{D}-rows.json"), {f"{url}|Googlebot": row,
                                                             f"{lang}|Googlebot": {**row, "final_url": lang}})
    assert pagestate._crawl_rows(D, DAY) == {}          # no verified clean fetch: no stand-in; the copy never
    store.write_json(store.data("crawl", f"{D}.json"), {"updated": str(DAY), "last_checked": {f"{D}/post": str(DAY)},
                                                       "verified_clean": {f"{D}/post": str(DAY)},
                                                       "sitemap_urls": [f"{D}/post"]})
    got = pagestate._crawl_rows(D, DAY)
    assert list(got) == [pagestate._key(url)] and got[pagestate._key(url)]["state"] == "ok"
