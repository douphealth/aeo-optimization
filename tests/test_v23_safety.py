"""C33 regressions: never age away an unresolved write or manufacture a recovery result."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from aeo import journal, lockscheck, recovery, sharedlocks, store


def _old_file(days, rows):
    day = (datetime.now(timezone.utc).date() - timedelta(days=days)).isoformat()
    p = journal._dir() / f"{day}-old.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return p


def test_unresolved_request_survives_retention_and_still_blocks(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    sent = {"phase": "sent", "req": "old", "domain": "example.com", "post_id": 1, "run": "old-run", "op": "save"}
    p = _old_file(45, [sent])
    closed = _old_file(46, [{"phase": "sent", "req": "settled"}, {"phase": "done", "req": "settled"}])
    assert journal.prune() == 1
    assert p.exists() and not closed.exists()
    assert journal.pending("example.com", 1) == [sent]
    assert journal.unfinished(days=None) == [sent]
    assert journal.owner_settle("old") == 1
    assert journal.pending("example.com", 1) == []
    assert journal.prune() == 1 and not p.exists()


def test_corrupt_journal_never_reads_as_empty_or_prunes(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    p = _old_file(45, [])
    p.write_text('{"phase":"sent"\n', encoding="utf-8")
    with pytest.raises(journal.JournalError):
        journal.pending("example.com")
    assert journal.prune() == 0 and p.exists()


def test_one_unresolved_send_blocks_ready_verdict(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setenv("AEO_LOCKS_URL", (tmp_path / "locks").as_uri())
    monkeypatch.setenv("AEO_SHARED_LOCKS", "observe")
    (tmp_path / "locks").mkdir()
    fs = sharedlocks.store_from((tmp_path / "locks").as_uri())
    rows = [{"phase": "sent", "token": i+1, "domain": "example.com", "at": "2026-12-13T00:00:00Z"} for i in range(25)]
    assert lockscheck.check(lock_store=fs, rows=rows)["verdict"] == "ready for enforce (the owner's switch)"
    _old_file(45, [{"phase": "sent", "req": "old", "domain": "example.com", "op": "save"}])
    rep = lockscheck.check(lock_store=fs, rows=rows)
    assert rep["verdict"] == "not ready" and rep["open_outcomes"] == 1


def test_recovery_checkpoints_never_reuse_early_or_future_inspections():
    start = date(2026, 11, 20)
    rows = [
        {"inspected": "2026-11-19", "verdict": "NEUTRAL", "coverage": "not indexed"},
        {"inspected": "2026-11-20", "verdict": "PASS"},
        {"inspected": "2026-11-28", "verdict": "PASS"},
        {"inspected": "2026-12-04", "verdict": "NEUTRAL", "coverage": "not indexed"},
        {"inspected": "2026-12-19", "verdict": "PASS"},
    ]
    baseline, checks, _ = recovery._measure(start, rows, date(2026, 12, 5))
    assert baseline["inspected"] == "2026-11-19"
    assert checks["7"]["direction"] == "improved"
    assert checks["14"]["direction"] == "unchanged"
    assert checks["28"]["state"] is None
    _, late, _ = recovery._measure(start, rows[:3], date(2026, 12, 20))
    assert late["14"]["state"] is None and late["28"]["state"] is None


def test_repair_identity_never_guesses_same_day_journal_write():
    f = {"url": "https://example.com/source", "post_id": 7, "at": "2026-12-13T01:00:00Z"}
    legacy = recovery._repair_identity(f, "example.com/target")
    assert legacy["attribution"] == "legacy_fix_record" and "request_id" not in legacy
    a = recovery._repair_identity({**f, "request_id": "r1", "op_id": "same"}, "example.com/target")
    b = recovery._repair_identity({**f, "request_id": "r2", "op_id": "same"}, "example.com/target")
    assert a["request_id"] != b["request_id"] and a["attribution"] == "exact_request"

def test_same_run_pending_write_is_never_bypassed(monkeypatch, tmp_path):
    from aeo import wp as wpmod
    from test_v20_locks import FakeWP
    monkeypatch.setattr(store, "ROOT", tmp_path)
    fake = FakeWP(None)
    client = wpmod.WordPress("gearuptofit.com", session=fake)
    client.get("posts", 5)
    journal.record("save", "gearuptofit.com", "sent", req="same-run", op_id="first", post_id=5, kind="posts")
    with pytest.raises(wpmod.JournalPending):
        client.save("posts", 5, "new content")
    assert not fake.posts


def test_recovery_tracks_verified_content_and_distinct_kinds_in_same_request(monkeypatch, tmp_path):
    from aeo.config import Site, norm_url
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = Site(domain="example.com")
    url = "https://example.com/page/"
    k = norm_url(url)
    store.write_json(store.data("recovery", "example.com.json"), {"domain": "example.com", "updated": "2026-12-13",
                     "rows": [{"url": url, "cause": {"class": "crawled_not_indexed"}}]})
    common = {"url": url, "date": "2026-12-11", "request_id": "shared", "op_id": "operation"}
    store.write_json(store.data("fixes", "example.com.json"), [
        {**common, "fix": "refresh", "result": "live"},
        {**common, "fix": "answer_box", "result": "live"},
        {**common, "fix": "content_tier_a", "result": "saved"},
        {**common, "fix": "seo_title", "result": "unverified"},
        {**common, "url": "https://other.example/page", "fix": "refresh", "result": "live"},
    ])
    out = recovery.track(site, date(2026, 12, 13))
    assert out["tracked"] == 1
    repairs = recovery.load(site.domain)["tracking"][k]["repairs"]
    assert {r["kind"] for r in repairs} == {"refresh", "answer_box"}
    assert all(r["request_id"] == "shared" for r in repairs)
    recovery.track(site, date(2026, 12, 13))
    assert len(recovery.load(site.domain)["tracking"][k]["repairs"]) == 2
