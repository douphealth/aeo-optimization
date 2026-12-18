"""v26 (C37.A): URL Inspection asks again only when it can tell something new.

2026-12-18: 263 inspections (66 the day before); about 80% returned the same last crawl as the inspection before, and
the 46 canaries of gearuptofit.com were asked again one day after the last time, unchanged since 12-09."""
from __future__ import annotations

from datetime import date, timedelta

from aeo import searchdata, store
from aeo.config import Site, norm_url
from aeo.modules import indexation

DOM = "st.com"
DAY = date(2026, 12, 18)
SITE = Site(domain=DOM)


def _u(p: str) -> str:
    return f"https://{DOM}/{p}/"


def _setup(tmp_path, monkeypatch, rows: list[dict], log: dict):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("crawl", f"{DOM}.json"), {"sitemap_urls": [norm_url(r["url"]) for r in rows]})
    searchdata._write_csv(store.data("search", DOM, "gsc_index.csv"), searchdata.INDEX_FIELDS, rows)
    store.write_json(store.data("impact", "inspections", f"{DOM}.json"), log)
    monkeypatch.setattr(searchdata, "gsc_property", lambda sess, site: f"sc-domain:{DOM}")
    asked: list[str] = []

    def inspect(sess, prop, todo, today, log=print):
        asked.extend(todo)
        return []
    monkeypatch.setattr(searchdata, "inspect_urls", inspect)
    return asked


def _row(p, inspected, crawl="2026-11-20", verdict="NEUTRAL", cov="Crawled - currently not indexed"):
    return {"url": _u(p), "inspected": str(inspected), "verdict": verdict, "coverage": cov, "last_crawl": crawl}


def test_an_unchanged_state_waits_as_long_as_it_held_and_a_written_page_keeps_the_schedule(tmp_path, monkeypatch):
    last = DAY - timedelta(days=13)                    # due on the 6-12 day schedule for every URL
    rows = [_row("stable", last), _row("changed", last, crawl="2026-12-04"), _row("written", last), _row("new", last)]
    held = str(DAY - timedelta(days=40))
    log = {norm_url(_u("stable")): [[held, str(last), "crawled", "2026-11-20"]],
           # the log's newest state differs from the row: Google crawled it again since
           norm_url(_u("changed")): [[held, str(last - timedelta(days=7)), "crawled", "2026-11-20"]],
           norm_url(_u("written")): [[held, str(last), "crawled", "2026-11-20"]]}
    asked = _setup(tmp_path, monkeypatch, rows, log)
    store.write_json(store.data("baselines", f"{DOM}.json"),
                     {norm_url(_u("written")): [{"day": str(DAY - timedelta(days=10)), "kind": "internal_links"}]})
    searchdata.refresh_index(SITE, object(), DAY, log=lambda *a: None)
    assert sorted(asked) == sorted([_u("changed"), _u("written"), _u("new")])
    # held 27 days at its last look: asked again once 27 days have passed since then (STABLE_MAX_DAYS caps the wait)
    assert searchdata.stable_days(DOM, {norm_url(r["url"]): r for r in rows})[norm_url(_u("stable"))] == 27
    asked.clear()
    searchdata.refresh_index(SITE, object(), last + timedelta(days=28), log=lambda *a: None)
    assert _u("stable") in asked


def test_a_long_unchanged_canary_inspected_yesterday_rests_a_day(tmp_path, monkeypatch):
    rows = [_row("c1", DAY - timedelta(days=1), crawl="", cov="URL is unknown to Google"),
            _row("c2", DAY - timedelta(days=1), crawl="", cov="URL is unknown to Google"),
            _row("c3", DAY - timedelta(days=2), crawl="", cov="URL is unknown to Google")]
    since = str(DAY - timedelta(days=20))
    log = {norm_url(_u("c1")): [[since, str(DAY - timedelta(days=1)), "unknown", ""]],
           norm_url(_u("c2")): [[str(DAY - timedelta(days=5)), str(DAY - timedelta(days=1)), "unknown", ""]],
           norm_url(_u("c3")): [[since, str(DAY - timedelta(days=2)), "unknown", ""]]}
    asked = _setup(tmp_path, monkeypatch, rows, log)
    monkeypatch.setattr(indexation, "canary_urls", lambda domain, day=None: [_u("c1"), _u("c2"), _u("c3")])
    searchdata.refresh_index(SITE, object(), DAY, log=lambda *a: None)
    # c1: unchanged 19 days and asked yesterday -> rests; c2: unchanged only 4 days; c3: asked two days ago
    assert asked[:2] == [_u("c2"), _u("c3")] and _u("c1") not in asked
