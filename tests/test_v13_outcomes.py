"""Engine v13: write outcomes. A refresh saved to WordPress counts as published only when the live re-check saw it,
that re-check asks past page caches, and the dashboard's activity tile and refresh badges say "saved" otherwise.
No network."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from aeo import site as dash
from aeo import store
from aeo.http import Fetched
from aeo.modules import impact, refresh as R

DAY = date(2026, 12, 9)


def test_the_refresh_live_check_asks_past_page_caches(monkeypatch):
    asked = []
    monkeypatch.setattr(R, "fetch_as", lambda url, ua: (asked.append(url), Fetched(url=url, status=200, text="x"))[1])
    R.recheck("https://ex.com/a/")
    assert asked and "aeo_nc=" in asked[0] and asked[0].startswith("https://ex.com/a/?")


def _refreshes():
    return [{"id": "r-1", "status": "published", "url": "https://ex.com/a/", "result": {"date": "2026-12-08", "status": "live"}},
            {"id": "r-2", "status": "published", "url": "https://ex.com/b/", "result": {"date": "2026-12-08", "status": "saved"}},
            {"id": "r-3", "status": "published", "url": "https://ex.com/c/", "result": {"date": "2026-12-08", "status": "unverified"}},
            {"id": "r-4", "status": "published", "url": "https://ex.com/d/",
             "result": {"date": "2026-12-08", "status": "live", "saved": False}}]     # already in the post: nothing saved


def test_the_activity_tile_counts_only_live_refreshes_as_published(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.data("refresh").mkdir(parents=True)
    act = dash._activity([], [], _refreshes(), DAY)
    assert act["refreshes_published"] == 1 and act["refreshes_saved"] == 2


def test_a_refresh_already_in_the_post_is_no_change_to_measure(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("refresh", "ex.com.json"), {"items": _refreshes()})
    site = type("S", (), {"domain": "ex.com", "owns": lambda self, u: True})()
    monkeypatch.setattr(impact.priority, "history", lambda d: [])
    assert sorted(c["to"] for c in impact.other_changes(site)) == ["refresh r-1", "refresh r-2", "refresh r-3"]


def test_the_dashboard_labels_a_saved_refresh_as_saved_not_published():
    js = (Path(__file__).resolve().parents[1] / "aeo/dashboard/app.js").read_text(encoding="utf-8")
    assert '"Refreshes live"' in js and "a.refreshes_published" in js and "saved, not seen live)" in js
    assert 'saved: "saved, not seen live"' in js and 'unverified: "saved, unverified"' in js
    assert 'res.status === "live" ? "good" : res.status === "saved"' in js       # a save not seen live is never green
