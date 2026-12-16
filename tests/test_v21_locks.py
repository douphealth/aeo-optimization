"""v21 (C30.C): enforce readiness from what observe mode saw (a report, never a switch), and one URL identity for
coordination, ownership and the shared lock."""
import os

import pytest
from datetime import date

from aeo import config, journal, ownership, sharedlocks as sl, store, wp as wpmod
from aeo.modules import doctor

from test_v20_locks import URL, FakeWP, store_dir  # noqa: F401  (fixture)


def _sent():
    return [r for r in journal.entries("gearuptofit.com") if r["phase"] == "sent"]


def test_a_peer_hold_is_not_a_lock_infrastructure_failure(store_dir):
    theirs = sl.Locker(sl.FileCAS(store_dir), engine="index-engine", sleep=lambda s: None)
    assert theirs.acquire(URL, list(sl.CONTENT)).ok
    c = wpmod.WordPress("gearuptofit.com", session=FakeWP(store_dir))
    c.get("posts", 5)
    with pytest.raises(wpmod.LockRefused, match="locked by index-engine"):
        c.save("posts", 5, "new body")
    assert not _sent()
    r = sl.readiness(journal.entries(), store_dir.as_uri(), "")
    assert r["conflicts"] == 1 and r["would_block"] == 0, "another engine's page is what enforce is for"


def test_a_store_that_cannot_be_reached_counts_against_readiness(store_dir, monkeypatch):
    def down(self, key):
        raise OSError("store down")
    monkeypatch.setattr(sl.FileCAS, "read", down)
    c = wpmod.WordPress("gearuptofit.com", session=FakeWP(None))
    c.get("posts", 5)
    with pytest.raises(wpmod.LockRefused, match="lock store unreachable"):
        c.save("posts", 5, "new body")
    assert not _sent()
    r = sl.readiness(journal.entries(), store_dir.as_uri(), "")
    assert r["would_block"] == 1 and not r["ready"] and "1 refusals" in sl.readiness_line(r)


def test_ready_needs_the_store_configured_enough_locked_writes_and_no_blocking_refusal():
    rows = [{"phase": "sent", "token": i + 1} for i in range(sl.READY_MIN_WRITES)]
    assert sl.readiness(rows, "github://o/locks@locks", "tok", current="observe")["ready"] is True
    assert sl.readiness(rows, "github://o/locks@locks", "", current="observe")["gaps"] == [
        "AEO_LOCKS_TOKEN is not set (a github:// store needs it)"]
    assert "AEO_LOCKS_URL is not set" in sl.readiness(rows, "", "", current="observe")["gaps"]
    few = sl.readiness(rows[:3], "file:///x", "", current="observe")
    assert not few["ready"] and few["gaps"] == [f"3 of {sl.READY_MIN_WRITES} writes took a lock token from the store in 14 days"]


def test_doctor_reports_readiness_and_never_turns_enforce_on(monkeypatch, tmp_path):
    monkeypatch.setenv("AEO_SHARED_LOCKS", "observe")
    for i in range(sl.READY_MIN_WRITES):
        journal.record("save", "gearuptofit.com", "sent", post_id=i, token=i + 1)
    monkeypatch.setenv("AEO_LOCKS_URL", (tmp_path / "locks").as_uri())
    lines = []
    cfg = config.load(store.path("sites.yaml"))
    monkeypatch.setattr(store, "ROOT", tmp_path)                  # doctor writes connections.json: never the repo's
    doctor.run(cfg, cfg.select(["gearuptofit.com"]), date(2026, 12, 12), log=lines.append)
    assert any(l.startswith("doctor: Shared write lock: observe; enforce ready (report only)") for l in lines), lines
    assert os.environ["AEO_SHARED_LOCKS"] == "observe" and sl.mode() == "observe"
    assert store.read_json(store.data("connections.json"))["shared_locks"]["ready"] is True


def test_one_url_identity_for_coordination_ownership_and_the_lock():
    variants = ["https://www.gearuptofit.com/fitness/keto-guide/", "https://gearuptofit.com/fitness/keto-guide",
                "http://gearuptofit.com/fitness/keto-guide/?utm_source=x", "https://GEARUPTOFIT.com/fitness/keto-guide/#a"]
    assert len({config.norm_url(v) for v in variants}) == 1
    assert {sl.norm_url(v) for v in variants} == {config.norm_url(v) for v in variants}
    assert len({sl.key_for(v) for v in variants}) == 1
    assert ownership.norm_url is config.norm_url
    # exact_key keeps the variants apart where a redirecting address must not stand for its target
    assert len({config.exact_key(v) for v in variants[:2]}) == 2
