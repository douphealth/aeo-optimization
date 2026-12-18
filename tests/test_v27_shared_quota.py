"""v27 C38.A: shared-quota compare-and-swap under guard contention resolves to the true answer, fail closed."""
from datetime import datetime, timedelta, timezone

import pytest

from aeo import limits, sharedlocks as sl, wp as wpmod

DOMAIN = "gearuptofit.com"
REAL_READ = sl.FileCAS.read


@pytest.fixture(autouse=True)
def _real_store(monkeypatch):
    monkeypatch.setattr(sl.FileCAS, "read", REAL_READ)   # conftest provisions quota records; these tests seed their own


class Contended:
    """A FileCAS whose write loses (guard held) for the first `lose` calls; the winner's reservation lands during
    the second lost call, stamped later than this caller's start (a descheduled winner)."""

    def __init__(self, root, lose, winner_at):
        self.real, self.lose, self.calls, self.winner_at = sl.FileCAS(root), lose, 0, winner_at

    def read(self, key):
        return self.real.read(key)

    def write(self, key, record, version):
        self.calls += 1
        if self.calls == 2:
            doc, ver = self.real.read(key)
            doc["reservations"].append({"id": "e" * 12, "at": self.winner_at().isoformat()})
            assert self.real.write(key, doc, ver)
        if self.calls <= self.lose:
            return False
        return self.real.write(key, record, version)


def seed(root, n):
    key = limits.quota_path(DOMAIN)
    at = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    assert sl.FileCAS(root).write(key, {"schema": limits.QUOTA_SCHEMA,
                                        "reservations": [{"id": c * 12, "at": at} for c in "ab"[:n]]}, None)
    return key


def clock(monkeypatch):
    t = [datetime.now(timezone.utc)]

    def tick():
        t[0] += timedelta(seconds=1)
        return t[0]
    monkeypatch.setattr(limits, "_now", tick)
    return tick


def test_contended_last_slot_holds_as_site_24h_not_unknown(tmp_path, monkeypatch):
    """Old code: 5 tries in ~0.3 s and a clock read before the loop gave shared_budget_unknown here."""
    tick = clock(monkeypatch)
    key = seed(tmp_path, 2)
    store = Contended(tmp_path, lose=8, winner_at=tick)
    with pytest.raises(wpmod.SafetyHold) as held:
        limits.reserve_shared(store, DOMAIN, "c" * 12, sleep=lambda s: None)
    assert held.value.code == "site_24h"
    assert [r["id"] for r in sl.FileCAS(tmp_path).read(key)[0]["reservations"]] == ["a" * 12, "b" * 12, "e" * 12]


def test_contended_free_slot_is_reserved_after_guard_clears(tmp_path, monkeypatch):
    tick = clock(monkeypatch)
    key = seed(tmp_path, 1)
    store = Contended(tmp_path, lose=8, winner_at=tick)
    limits.reserve_shared(store, DOMAIN, "c" * 12, sleep=lambda s: None)
    assert [r["id"] for r in sl.FileCAS(tmp_path).read(key)[0]["reservations"]] == ["a" * 12, "e" * 12, "c" * 12]


def test_unconfirmed_cas_still_fails_closed_after_the_budget(tmp_path, monkeypatch):
    seed(tmp_path, 1)
    store = Contended(tmp_path, lose=10 ** 6, winner_at=lambda: datetime.now(timezone.utc) - timedelta(minutes=1))
    monkeypatch.setattr(sl, "CAS_BUDGET_SECONDS", 0.05)
    with pytest.raises(wpmod.SafetyHold) as held:
        limits.reserve_shared(store, DOMAIN, "c" * 12, sleep=lambda s: None)
    assert held.value.code == "shared_budget_unknown"
    assert sl.CAS_TRIES <= store.calls <= sl.CAS_MAX_TRIES


def test_missing_record_is_never_bootstrapped_under_contention(tmp_path):
    with pytest.raises(wpmod.SafetyHold) as held:
        limits.reserve_shared(sl.FileCAS(tmp_path), DOMAIN, "c" * 12, sleep=lambda s: None)
    assert held.value.code == "shared_budget_unknown"
    assert sl.FileCAS(tmp_path).read(limits.quota_path(DOMAIN)) == (None, None)


def test_cas_attempts_is_time_bounded_with_jittered_exponential_backoff():
    now, slept = [0.0], []

    def sleep(s):
        slept.append(s)
        now[0] += s
    tries = list(sl.cas_attempts(sleep=sleep, clock=lambda: now[0], rand=lambda: 1.0, budget=3.0))
    assert len(tries) > sl.CAS_TRIES and now[0] >= 3.0 and now[0] < 3.0 + 0.5
    assert slept[:4] == [0.04, 0.08, 0.16, 0.32] and max(slept) == 0.5
    assert len(slept) == len(tries) - 1           # no sleep after the last attempt
    half = []
    list(sl.cas_attempts(sleep=half.append, clock=lambda: 0.0, rand=lambda: 0.0, budget=0.0))
    assert len(half) == sl.CAS_TRIES - 1 and half[0] == 0.02   # jitter: half the step at rand 0


def test_locker_acquire_keeps_retrying_through_guard_contention(tmp_path):
    store = Contended(tmp_path, lose=7, winner_at=lambda: None)
    store.calls = 2                                # no winner write for a lock record
    store.lose = 9
    lock = sl.Locker(store, sleep=lambda s: None).acquire("https://gearuptofit.com/a/", list(sl.CONTENT))
    assert lock.ok and lock.token == 1
