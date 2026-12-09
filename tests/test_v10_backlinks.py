"""v10: Bing's inbound-link report (GetLinkCounts) as backlink evidence for prune and consolidate. Unknown backlinks
block, never count as 0. No network: the Bing client is a fake."""
from __future__ import annotations

import csv
from datetime import date, timedelta

import pytest

from aeo import bingapi, searchdata, store
from aeo.config import Site
from aeo.modules import consolidate as C
from aeo.modules import prune

import test_consolidate as TC
import test_v6_ops as T6

PULL_DAY = date(2026, 12, 8)


class FakeBing:
    """Answers the daily traffic calls with nothing and GetLinkCounts from `pages` (a list of answers by page number,
    or an exception)."""
    key = "k"

    def __init__(self, pages=None, error: Exception | None = None):
        self.pages, self.error, self.calls = pages or [], error, []

    def get(self, method, patient=True, **params):
        self.calls.append((method, params))
        if method == "GetLinkCounts":
            if self.error:
                raise self.error
            n = params["page"]
            return self.pages[n] if n < len(self.pages) else {"Links": [], "TotalPages": len(self.pages)}
        return []


def _links(fake: FakeBing) -> list[int]:
    return [p["page"] for m, p in fake.calls if m == "GetLinkCounts"]


def _read(path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _pull(fake, folder, day):
    meta = bingapi.pull_site(fake, Site(domain="x.com"), "https://x.com/", folder, day, log=lambda *a: None)
    store.write_json(folder / "meta.json", {"bing": meta})   # as searchdata.pull_bing stores it
    return meta


# ---------------- the pull ----------------

def test_link_counts_read_every_page_and_write_the_file(tmp_path):
    pages = [{"Links": [{"Url": "https://x.com/a/", "Count": 3}, {"Url": "https://x.com/b/", "Count": 1}], "TotalPages": 3},
             {"Links": [{"Url": "http://www.x.com/c", "Count": 2}], "TotalPages": 3},
             {"Links": [], "TotalPages": 3}]
    fake = FakeBing(pages)
    meta = _pull(fake, tmp_path, PULL_DAY)
    assert _links(fake) == [0, 1, 2]
    assert meta["links_complete"] is True and meta["links_pages"] == 3 and meta["links_day"] == str(PULL_DAY)
    assert "links_error" not in meta
    assert _read(tmp_path / "bing_links.csv") == [{"url": "http://www.x.com/c", "count": "2"},
                                                  {"url": "https://x.com/a/", "count": "3"},
                                                  {"url": "https://x.com/b/", "count": "1"}]


def test_a_site_without_links_is_a_complete_empty_report(tmp_path):
    meta = _pull(FakeBing([{"Links": [], "TotalPages": 0}]), tmp_path, PULL_DAY)
    assert meta["links_complete"] is True and _read(tmp_path / "bing_links.csv") == []


def test_the_page_cap_leaves_the_report_incomplete():
    pages = [{"Links": [{"Url": f"https://x.com/{i}/", "Count": 1}], "TotalPages": 80} for i in range(80)]
    fake = FakeBing(pages)
    rows, meta = bingapi.pull_links(fake, "https://x.com/", PULL_DAY, max_pages=5)
    assert _links(fake) == [0, 1, 2, 3, 4] and meta["links_complete"] is False
    assert "5-page cap of 80" in meta["links_error"] and meta["links_total_pages"] == 80 and len(rows) == 5


@pytest.mark.parametrize("fake", [
    FakeBing(error=RuntimeError("Bing GetLinkCounts failed: HTTP 500")),
    FakeBing(error=bingapi.Throttled("Bing GetLinkCounts failed: ThrottleUser")),
    FakeBing([None]),                                          # "d" missing: never read as "no links"
    FakeBing([{"Links": "nope", "TotalPages": 1}]),
    FakeBing([{"Links": [{"Url": "https://x.com/a/", "Count": "many"}], "TotalPages": 1}]),
])
def test_an_error_records_an_incomplete_report_and_never_writes_a_file(tmp_path, fake):
    meta = _pull(fake, tmp_path, PULL_DAY)
    assert meta["links_complete"] is False and meta["links_error"] and meta["links_day"] == str(PULL_DAY)
    assert not (tmp_path / "bing_links.csv").exists()


def test_a_failed_read_keeps_the_old_file_but_marks_the_report_incomplete(tmp_path):
    _pull(FakeBing([{"Links": [{"Url": "https://x.com/a/", "Count": 3}], "TotalPages": 1}]), tmp_path, PULL_DAY)
    before = (tmp_path / "bing_links.csv").read_text(encoding="utf-8")
    meta = _pull(FakeBing(error=RuntimeError("HTTP 500")), tmp_path, PULL_DAY + timedelta(days=7))
    assert (tmp_path / "bing_links.csv").read_text(encoding="utf-8") == before
    assert meta["links_complete"] is False and meta["links_day"] == str(PULL_DAY + timedelta(days=7))


def test_the_report_is_read_weekly_and_again_after_an_incomplete_read(tmp_path):
    ok = [{"Links": [{"Url": "https://x.com/a/", "Count": 3}], "TotalPages": 1}]
    first = FakeBing(ok)
    _pull(first, tmp_path, PULL_DAY)
    assert _links(first) == [0]
    for d in (1, 3, 6):   # within the week: no GetLinkCounts call, the meta carried over
        f = FakeBing(ok)
        meta = _pull(f, tmp_path, PULL_DAY + timedelta(days=d))
        assert _links(f) == [] and meta["links_day"] == str(PULL_DAY) and meta["links_complete"] is True
    bad = FakeBing(error=RuntimeError("HTTP 503"))
    _pull(bad, tmp_path, PULL_DAY + timedelta(days=7))
    assert _links(bad) == [0]
    retry = FakeBing(ok)
    meta = _pull(retry, tmp_path, PULL_DAY + timedelta(days=8))   # incomplete: asked again the next day
    assert _links(retry) == [0] and meta["links_complete"] is True and meta["links_day"] == str(PULL_DAY + timedelta(days=8))
    (tmp_path / "bing_links.csv").unlink()
    gone = FakeBing(ok)
    _pull(gone, tmp_path, PULL_DAY + timedelta(days=9))            # the file is missing: read again
    assert _links(gone) == [0]


def test_another_bing_site_reads_the_report_again(tmp_path):
    _pull(FakeBing([{"Links": [], "TotalPages": 0}]), tmp_path, PULL_DAY)
    f = FakeBing([{"Links": [], "TotalPages": 0}])
    bingapi.pull_site(f, Site(domain="x.com"), "https://www.x.com/", tmp_path, PULL_DAY + timedelta(days=1), log=lambda *a: None)
    assert _links(f) == [0]


# ---------------- prune ----------------

def _bing_meta(**kw):
    p = searchdata.folder(T6.DOM) / "meta.json"
    meta = store.read_json(p, {})
    meta["bing"].update(kw)
    for k in [k for k, v in kw.items() if v is None]:
        meta["bing"].pop(k)
    store.write_json(p, meta)


@pytest.mark.parametrize("change, blocker", [
    ({"links_complete": None, "links_day": None, "links_pages": None}, "no Bing inbound-link report"),
    ({"links_complete": False, "links_error": "Bing GetLinkCounts failed: HTTP 500"}, "incomplete: Bing GetLinkCounts failed"),
    ({"links_day": str(T6.DAY - timedelta(days=15))}, "older than 14 days"),
    ({"links_day": "garbage"}, "older than 14 days"),
    ({"file": False}, "no Bing inbound-link report"),
])
def test_prune_blocks_the_site_without_a_complete_fresh_link_report(tmp_path, monkeypatch, change, blocker):
    T6._home(tmp_path, monkeypatch, [T6._row("dead")])
    assert T6._picked(T6._plan()) == {"dead"}
    if change.pop("file", True) is False:
        (searchdata.folder(T6.DOM) / "bing_links.csv").unlink()
    _bing_meta(**change)
    p = T6._plan()
    assert p["picks"] == [] and any(blocker in b for b in p["blockers"]), p["blockers"]
    assert any("backlinks unknown" in b or "inbound-link" in b for b in p["blockers"])


def test_a_link_report_14_days_old_still_counts(tmp_path, monkeypatch):
    T6._home(tmp_path, monkeypatch, [T6._row("dead")])
    _bing_meta(links_day=str(T6.DAY - timedelta(days=14)))
    p = T6._plan()
    assert T6._picked(p) == {"dead"}
    assert p["picks"][0]["evidence"]["backlinks"] == f"0 (Bing inbound links, {T6.DAY - timedelta(days=14)})"


def test_a_page_bing_knows_a_link_to_is_never_pruned_whatever_the_address_variant(tmp_path, monkeypatch):
    rows = [T6._row(s) for s in ("dead", "linked-https", "linked-http-www", "linked-noslash", "linked-old", "renamed")]
    links = [{"url": "https://x.com/linked-https/", "count": 1},
             {"url": "http://www.x.com/linked-http-www/", "count": 2},
             {"url": "https://www.x.com/linked-noslash", "count": 1},
             {"url": "x.com/linked-old/?ref=feed", "count": 4},              # no scheme, a query: still the page
             {"url": "https://x.com/old-name/", "count": 5},                 # redirects to /renamed/
             {"url": "https://x.com/dead/sub/", "count": 9}]                 # another page: not /dead/
    T6._home(tmp_path, monkeypatch, rows, links=links)
    store.write_json(store.data("crawl", f"{T6.DOM}-redirects.json"),
                     {"links": [{"href": "https://x.com/old-name/", "status": 301, "location": "https://x.com/renamed/"}]})
    p = T6._plan()
    assert T6._picked(p) == {"dead"} and p["skipped"]["inbound links (Bing)"] == 5
    assert p["picks"][0]["evidence"]["inbound_links"] == 0
    assert p["picks"][0]["evidence"]["windows"]["backlinks"].startswith("Bing inbound links 2026-12-06 (partial")


def test_without_link_data_select_never_reads_backlinks_as_zero():
    ev = {"g16": {}, "grecent": {}, "g90": None, "bing": {}, "ga4": {}, "ai": {}, "links": None, "links_day": None, "coverage": {}}
    e = prune.page_evidence("https://x.com/a/", ev)
    assert e["inbound_links"] is None and e["backlinks"].startswith("not known")


def test_the_noindex_record_carries_the_count_and_the_report_date(tmp_path, monkeypatch):
    T6._writer(tmp_path, monkeypatch)
    out = prune.run(T6._ctx(), Site(domain=T6.DOM, auto_fix=[prune.KIND]), apply=True)
    assert out["applied"] == 1
    rec = prune.records(T6.DOM)[-1]
    assert rec["backlinks"] == "0 (Bing inbound links, 2026-12-06)" and rec["evidence"]["inbound_links"] == 0


# ---------------- consolidate ----------------

def test_link_direction_rule():
    assert C.link_direction({"inbound_links": 0}, {"inbound_links": 0}) == ""
    assert C.link_direction({"inbound_links": 2}, {"inbound_links": 2}) == ""      # equal: the 301 keeps them
    assert C.link_direction({"inbound_links": 3}, {"inbound_links": 1}).startswith("more inbound links than the keeper (3 vs 1")
    assert C.link_direction({"inbound_links": None}, {"inbound_links": 5}) == "backlinks not known"
    assert C.link_direction({"inbound_links": 0}, {"inbound_links": None}) == "backlinks not known"


def _pair(tmp_path, monkeypatch, links, weekly=()):
    posts = [TC._post(1, "monstera-care", "Monstera care guide", ["Watering"]),
             TC._post(2, "monstera-care-tips", "Monstera care tips", ["Repotting"])]
    TC._home(tmp_path, monkeypatch, posts, weekly=list(weekly), links=links)
    return C.plan(Site(domain=TC.DOM), TC.DAY, nav_html="<html><body><nav></nav></body></html>")


def test_a_weak_page_with_links_merges_into_a_keeper_with_at_least_as_many(tmp_path, monkeypatch):
    p = _pair(tmp_path, monkeypatch, [{"url": TC._u("monstera-care-tips"), "count": 2},
                                      {"url": TC._u("monstera-care"), "count": 7}], weekly=[TC._clicks("monstera-care", 60)])
    assert not p["blockers"] and [m["weak"] for m in p["merges"]] == [TC._u("monstera-care-tips")]
    ev = p["merges"][0]["evidence"]
    assert ev["weak"]["inbound_links"] == 2 and ev["keeper"]["inbound_links"] == 7
    assert ev["weak"]["backlinks"] == "2 (Bing inbound links, 2026-12-06)"


def test_inbound_links_rank_right_after_clicks_so_the_linked_page_keeps(tmp_path, monkeypatch):
    # no clicks on either: the page with more links becomes the keeper (before it would have been GA4 / indexed / words)
    p = _pair(tmp_path, monkeypatch, [{"url": TC._u("monstera-care-tips"), "count": 4}])
    assert p["clusters"][0]["keeper"] == TC._u("monstera-care-tips")
    assert [m["weak"] for m in p["merges"]] == [TC._u("monstera-care")]
    # clicks still come first: the clicked page keeps, and the weak page with more links than it is left
    p = _pair(tmp_path, monkeypatch, [{"url": TC._u("monstera-care-tips"), "count": 4}], weekly=[TC._clicks("monstera-care", 60)])
    assert p["clusters"][0]["keeper"] == TC._u("monstera-care") and p["merges"] == []
    assert TC._by(p, TC._u("monstera-care-tips"))["why"].startswith("more inbound links than the keeper (4 vs 0")


def test_consolidate_is_blocked_without_the_link_report(tmp_path, monkeypatch):
    posts = [TC._post(1, "monstera-care", "Monstera care guide", ["Watering"]),
             TC._post(2, "monstera-care-tips", "Monstera care tips", ["Repotting"])]
    TC._home(tmp_path, monkeypatch, posts, weekly=[TC._clicks("monstera-care", 60)])
    p = searchdata.folder(TC.DOM) / "meta.json"
    meta = store.read_json(p, {})
    meta["bing"]["links_day"] = str(TC.DAY - timedelta(days=20))
    store.write_json(p, meta)
    plan = C.plan(Site(domain=TC.DOM), TC.DAY, nav_html="<nav></nav>")
    assert any("inbound-link report" in b and "older than 14 days" in b for b in plan["blockers"])
    assert TC._by(plan, TC._u("monstera-care-tips"))["why"] == "backlinks not known" and plan["merges"] == []
