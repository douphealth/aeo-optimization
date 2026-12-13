"""v22 (C32.B): `aeo locks-check` reports what makes observe -> enforce verifiable, read-only, with a clear verdict,
into data/connections.json. No network: the store is a file:// store or a fake."""
import json
from datetime import datetime, timedelta, timezone

from aeo import journal, lockscheck, sharedlocks, store


class Down:
    def read(self, key):
        raise ConnectionError("no route")


def _sent(n, token=True):
    return [{"phase": "sent", "token": 7 if token else None, "domain": "a.com", "at": "2026-12-12T00:00:00Z"}] * n


def test_not_configured_without_a_store(monkeypatch):
    monkeypatch.delenv("AEO_LOCKS_URL", raising=False)
    monkeypatch.delenv("ACE_LOCKS_URL", raising=False)
    rep = lockscheck.check(rows=[])
    assert rep["verdict"] == "not configured" and "AEO_LOCKS_URL is not set" in rep["why"]


def test_unreachable_store_is_its_own_verdict(monkeypatch, tmp_path):
    monkeypatch.setenv("AEO_LOCKS_URL", tmp_path.as_uri())
    rep = lockscheck.check(lock_store=Down(), rows=_sent(30))
    assert rep["verdict"] == "store unreachable" and rep["reachable"] is False


def test_ready_only_with_evidence_and_no_own_leftover_lock(monkeypatch, tmp_path):
    monkeypatch.setenv("AEO_LOCKS_URL", tmp_path.as_uri())
    monkeypatch.setenv("AEO_SHARED_LOCKS", "observe")
    fs = sharedlocks.store_from(tmp_path.as_uri())
    assert lockscheck.check(lock_store=fs, rows=_sent(5))["verdict"] == "not ready"
    assert lockscheck.check(lock_store=fs, rows=_sent(25))["verdict"] == "ready for enforce (the owner's switch)"
    later = (datetime.now(timezone.utc) + timedelta(minutes=20)).isoformat()
    (tmp_path / "a.com").mkdir()
    (tmp_path / "a.com" / "x.json").write_text(json.dumps(
        {"url": "a.com/p", "fence": 3, "holders": [{"engine": "aeo", "expires": later, "token": 3, "scopes": ["content"]}]}))
    rep = lockscheck.check(lock_store=fs, rows=_sent(25))
    assert rep["verdict"] == "not ready" and rep["own_stale"]["live"][0]["token"] == 3


def test_enforce_and_off_are_reported_never_changed(monkeypatch, tmp_path):
    monkeypatch.setenv("AEO_LOCKS_URL", tmp_path.as_uri())
    fs = sharedlocks.store_from(tmp_path.as_uri())
    monkeypatch.setenv("AEO_SHARED_LOCKS", "enforce")
    assert lockscheck.check(lock_store=fs, rows=[])["verdict"] == "enforcing"
    monkeypatch.setenv("AEO_SHARED_LOCKS", "off")
    assert lockscheck.check(lock_store=fs, rows=[])["verdict"] == "off"


def test_cli_writes_connections_and_keeps_the_rest(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.delenv("AEO_LOCKS_URL", raising=False)
    monkeypatch.delenv("ACE_LOCKS_URL", raising=False)
    store.write_json(store.data("connections.json"), {"checked": "2026-12-13"})
    from aeo.cli import main
    assert main(["locks-check", "--no-probe"]) == 0
    doc = store.read_json(store.data("connections.json"), {})
    assert doc["checked"] == "2026-12-13" and doc["locks_check"]["verdict"] == "not configured"
    assert doc["locks_check"]["siblings"]["publishes_nothing"]["growthpilot"]["publishes"] == "nothing"
