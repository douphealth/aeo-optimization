"""v25 (C36.F): writes the engine can measure: one kind per page for 28 days, a baseline before every write, a stable
holdout per kind used as the control, and Bing's weekly page data read while Google is held. No network."""
from __future__ import annotations

import csv
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import allocation, experiment, recovery, store
from aeo.config import Site
from aeo.modules import impact

DAY = date(2026, 12, 17)
D = "example.com"


@pytest.fixture(autouse=True)
def _holdout_on(monkeypatch):
    monkeypatch.setattr(experiment, "HOLDOUT_SHARE", 0.20)


def _u(i) -> str:
    return f"https://example.com/p{i}/"


def test_the_holdout_is_stable_about_a_fifth_and_independent_per_kind():
    urls = [_u(i) for i in range(2000)]
    held = [u for u in urls if experiment.held_out(D, "internal_links", u)]
    assert 0.17 < len(held) / len(urls) < 0.23
    assert held == [u for u in urls if experiment.held_out(D, "internal_links", u.rstrip("/"))]   # same page, same answer
    assert set(held) != {u for u in urls if experiment.held_out(D, "content_tier_a", u)}
    assert not any(experiment.held_out(D, "internal_404", u) for u in urls)        # hygiene: never held out
    assert "holdout" in experiment.guard(D, "internal_links", "https://example.com/src/", DAY, target=held[0])


def test_one_kind_per_page_for_28_days_except_broken_paths_and_owner_decisions(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    experiment.forget(sources=True)
    page = next(_u(i) for i in range(100) if not experiment.held_out(D, "content_tier_a", _u(i)))
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-12-10", "at": "2026-12-10T03:00:00Z", "url": page, "fix": "internal_redirect", "result": "live",
         "post_id": 7}])
    why = experiment.guard(D, "content_tier_a", page, DAY)
    assert "internal_redirect on 2026-12-10" in why and "until 2027-01-08" in why
    assert experiment.guard(D, "internal_404", page, DAY) == ""            # a broken path is fixed at once
    assert experiment.guard(D, "content_refresh", page, DAY) == ""         # the owner's approved text
    assert experiment.other_kind(D, page, "internal_redirect", DAY) == ""  # the same kind does not mix
    assert experiment.other_kind(D, page, "content_tier_a", date(2027, 1, 8)) == ""


def _gsc_index(folder, rows):
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "gsc_index.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["url", "verdict", "coverage", "indexing_state", "last_crawl", "inspected"])
        w.writeheader()
        for r in rows:
            w.writerow(r)


def test_every_write_keeps_a_baseline_from_stored_data_and_missing_stays_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    experiment.forget(sources=True)
    folder = store.data("search", D)
    _gsc_index(folder, [{"url": _u(1), "verdict": "NEUTRAL", "coverage": "Crawled - currently not indexed",
                         "indexing_state": "INDEXING_ALLOWED", "last_crawl": "2026-12-01", "inspected": "2026-12-05"}])
    with (folder / "bing_page_weekly.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["week_start", "page", "clicks", "impressions"])
        w.writeheader()
        w.writerow({"week_start": "2026-12-01", "page": _u(1), "clicks": 3, "impressions": 40})
    allocation.spend(D, "content_tier_a", DAY, url=_u(1))       # no allocation today: the baseline is kept anyway
    snap = experiment.baseline_before(D, _u(1), DAY)
    assert snap["kind"] == "content_tier_a" and snap["bing"] == {"week": "2026-12-07", "clicks": 3.0, "impressions": 40.0}
    assert snap["google"] is None                                  # no Google page data stored: missing, not 0
    assert snap["inspection"]["coverage"] == "Crawled - currently not indexed"


def test_recovery_reads_the_pre_write_snapshot_when_the_log_has_no_earlier_inspection():
    snap = {"inspection": {"verdict": "NEUTRAL", "coverage": "Crawled - currently not indexed",
                           "inspected": "2026-12-05"}}
    after = [{"inspected": "2026-12-20", "verdict": "PASS"}]
    base, checks, _ = recovery._measure(date(2026, 12, 10), after, date(2026, 12, 30), snap)
    assert base == {"state": "Crawled - currently not indexed", "inspected": "2026-12-05", "source": "pre-write snapshot"}
    assert checks["7"]["direction"] == "improved"
    # a snapshot inspected after the write began is no baseline
    late = {"inspection": {"verdict": "PASS", "inspected": "2026-12-10"}}
    assert recovery._measure(date(2026, 12, 10), after, date(2026, 12, 30), late)[0]["state"] is None


def test_units_in_a_google_update_are_read_on_bing_against_holdout_controls(monkeypatch):
    site = Site(domain=D, name="Ex")
    kind = "internal_links"
    start = date(2026, 9, 7)
    treated = [_u(i) for i in range(400) if not experiment.held_out(D, kind, _u(i))][:24]
    controls = [_u(i) for i in range(400) if experiment.held_out(D, kind, _u(i))][:30]
    units = [{"kind": kind, "url": u, "key": u, "date": start + timedelta(days=7 * (n % 4))} for n, u in enumerate(treated)]
    weeks = {start + timedelta(days=7 * k) for k in range(-12, 16)}
    series = {u: {w: [10.0, 100.0] for w in weeks} for u in controls}
    for n, u in enumerate(treated):           # clicks double from the unit's first post week
        series[u] = {w: [20.0 if w >= impact._windows(units[n]["date"])["post"][0] else 10.0, 100.0] for w in weeks}
    monkeypatch.setattr(impact, "sibling_edits", lambda d: {})
    monkeypatch.setattr(impact, "kind_units", lambda m, s, sib=None: (units, {}))
    monkeypatch.setattr(impact, "search_weeks", lambda d: ({}, set()))
    monkeypatch.setattr(impact, "bing_weeks", lambda d: (series, weeks))
    monkeypatch.setattr(impact, "ai_weeks", lambda s: {})
    monkeypatch.setattr(impact.updates, "overlaps", lambda a, b: [{"name": "core"}])
    monkeypatch.setattr(impact.updates, "evaluation_hold", lambda day, domain=None, skip=None: (True, "December core update"))
    row = impact.what_works(SimpleNamespace(day=DAY), site, [])[kind]
    # origin/main: every unit "confounded", nothing read. Now: read on Bing while the hold lasts, for information only
    assert row["confounded"] == 24 and row["bing_only"] == 24 and row["holdout_controls"] >= 24
    assert row["bing_clicks"]["n"] == 0 and row["verdict"] not in ("helps", "hurts")    # never a verdict input
    assert "helps on Bing (information only" in row["bing_read"]
