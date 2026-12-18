"""v27 C38.B: closes say who did the work from stored evidence only (no network)."""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

from aeo import corpus, journal, outcomes, store
from aeo.config import Site

TODAY = date.today()
ADDED, CLOSED = TODAY - timedelta(days=9), TODAY - timedelta(days=2)
SITE = Site(domain="example.com", name="E", wordpress=True)
PAGE = "https://example.com/life-path-numbers/"


def _row(i, source="monetization", how="sweep", done=CLOSED, note="not re-detected", **kw):
    return {"id": i, "site": "example.com", "source": source, "action": f"add products on {PAGE}", "link": PAGE,
            "status": "done", "added": str(ADDED), "done": str(done),
            "evidence": f"x · done: {note} on {done}", "closed_by": {"module": source, "how": how, "day": str(done)}, **kw}


def _lastmod(when: date, url="example.com/life-path-numbers"):
    store.write_json(store.data("crawl", "example.com.json"), {"lastmod_checked": {url: f"{when}T10:00:00+00:00"}})
    # the page's own modified date in the corpus cache (v27 review: only then is the lastmod the page's own)
    corpus.save("example.com", {"version": corpus.VERSION, "domain": "example.com",
                                "posts": {"posts:1": {"link": PAGE, "modified_gmt": f"{when}T10:00:00"}}})


def _run(rows, day=TODAY):
    store.save_actions(rows)
    n = outcomes.attribute_sweeps(SimpleNamespace(sites=[SITE]), day)
    return n, {r["id"]: r["closed_by"] for r in store.actions()}


def test_a_page_modified_in_the_window_by_no_engine_save_is_another_writer(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    _lastmod(ADDED + timedelta(days=3))
    n, got = _run([_row(1)])
    assert n == 1 and got[1]["attributed"] == "other_writer" and "sitemap lastmod" in got[1]["by"]
    assert outcomes.closures(store.actions())["attribution_coverage"] == 1.0


def test_an_engine_save_near_the_modified_date_never_makes_it_anothers(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    when = ADDED + timedelta(days=3)
    _lastmod(when)
    p = journal.path(str(when))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"at": f"{when}T09:58:00Z", "op": "save", "domain": "example.com", "phase": "sent",
                             "url": PAGE, "run": "r"}) + "\n", encoding="utf-8")
    n, got = _run([_row(1)])
    assert n == 0 and "attributed" not in got[1]


def test_a_lastmod_outside_the_window_says_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    for when in (ADDED, CLOSED, CLOSED + timedelta(days=1)):      # raised that day, closed that day, or hidden by later
        _lastmod(when)
        n, got = _run([_row(1)])
        assert n == 0 and "attributed" not in got[1]


def test_closer_closes_and_site_level_rows_from_verified_prune_records(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("indexation", "history", "example.com.json"), [     # the write accounts for the rise
        {"date": str(ADDED), "total": 109, "indexed": 38}, {"date": str(CLOSED), "total": 108, "indexed": 38}])
    store.write_json(store.data("prune", "example.com.json"), [
        {"date": str(ADDED + timedelta(days=2)), "url": "https://example.com/thin/", "why": "thin", "result": "noindexed"},
        {"date": str(ADDED + timedelta(days=2)), "url": "https://example.com/cart/", "why": "utility", "result": "reverted"}])
    rows = [dict(_row(1, source="index:concentrate", how="closer", note="no longer found by the indexation check"),
                 action="concentrate: Google indexes 38 of 109 URLs (35%). Merge or noindex the weakest 1", link=""),
            dict(_row(2, source="index:utility_in_sitemap", how="closer", note="no longer found by the indexation check"),
                 action="drop 3 utility URLs (search, archive, legal, contact) from the sitemap", link="")]
    n, got = _run(rows)
    assert n == 1 and got[1]["attributed"] == "engine" and "prune noindex of https://example.com/thin/" in got[1]["by"]
    assert "attributed" not in got[2]           # the only utility write was reverted: not verified, stays unknown


def test_recent_unattributed_closes_are_looked_at_again_within_the_window(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    _lastmod(ADDED + timedelta(days=3))
    old = TODAY - timedelta(days=outcomes.ATTRIBUTE_DAYS + 1)
    n, got = _run([_row(1), _row(2, done=old, added=str(old - timedelta(days=9)))])
    assert n == 1 and got[1]["attributed"] == "other_writer" and "attributed" not in got[2]


def test_an_engine_closer_or_owner_close_is_never_reattributed(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    _lastmod(ADDED + timedelta(days=3))
    rows = [_row(1, how="closer", note="re-tested 2026-12-12: fixed live"),
            _row(2, how="closer", note="owner decision dismiss")]
    n, got = _run(rows)
    assert n == 0 and not any("attributed" in cb for cb in got.values())
