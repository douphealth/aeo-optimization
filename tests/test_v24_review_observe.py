"""v24 review, observe mode (dropped together with 0269c6b if the owner keeps observe read-only): a rollback never goes
over a page another engine holds, in any mode; with a reachable store, observe reserves the shared site quota too."""
from datetime import datetime, timedelta, timezone

import pytest

from aeo import limits, sharedlocks as sl, store, wp as wpmod


def test_policy_observe_with_a_configured_store_keeps_the_shared_site_quota(tmp_path, monkeypatch):
    from test_v20_locks import FakeWP
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setenv("AEO_SHARED_LOCKS", "observe")
    sl._locker[:] = [None, None]
    assert sl.mode() == "observe" and sl.active() and sl.locker() is not None
    domain = "gearuptofit.com"
    now = datetime.now(timezone.utc).replace(microsecond=0)
    qs = sl.locker().store
    _, ver = qs.read(limits.quota_path(domain))
    qs.write(limits.quota_path(domain), {"schema": limits.QUOTA_SCHEMA, "reservations": [
        {"id": f"{i:012x}", "at": (now - timedelta(hours=1)).isoformat()} for i in range(3)]}, ver)
    fake = FakeWP(None)
    c = wpmod.WordPress(domain, session=fake)
    c.get("posts", 5)
    with pytest.raises(wpmod.SafetyHold) as held:
        c.save("posts", 5, "a fourth write for the site in 24 hours across workers")
    assert held.value.code == "site_24h" and fake.posts == []


def test_observe_rollback_never_overwrites_a_page_another_engine_holds(tmp_path, monkeypatch):
    from test_v20_locks import FakeWP, URL
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setenv("AEO_SHARED_LOCKS", "observe")
    sl._locker[:] = [None, None]
    fake = FakeWP(None)
    c = wpmod.WordPress("gearuptofit.com", session=fake)
    c.get("posts", 5)
    c.save("posts", 5, "engine edit")
    ace = sl.Locker(sl.locker().store, engine="ace")
    assert ace.acquire(URL, list(sl.CONTENT)).ok                  # ACE now holds the page
    c.get("posts", 5)
    with sl.restoring(), pytest.raises(wpmod.LockRefused):
        c.save("posts", 5, "old")
    assert fake.raw == "engine edit" and any(e["kind"] == "restore_blocked" for e in sl.EVENTS)


def test_observe_rollback_goes_ahead_when_the_store_is_unset_or_unreachable(tmp_path, monkeypatch):
    from test_v20_locks import FakeWP
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setenv("AEO_SHARED_LOCKS", "observe")
    sl._locker[:] = [None, None]
    fake = FakeWP(None)
    c = wpmod.WordPress("gearuptofit.com", session=fake)
    c.get("posts", 5)
    c.save("posts", 5, "engine edit")

    def down(self, key):
        raise OSError("lock store unreachable")
    monkeypatch.setattr(sl.FileCAS, "read", down)
    c.get("posts", 5)
    with sl.restoring():
        assert c.save("posts", 5, "old") == "old"
