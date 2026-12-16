"""Live mutation safety at the real WordPress boundary; every network/lock effect is synthetic."""
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from threading import Event

import pytest

from aeo import journal, limits, outcomes, sharedlocks as sl, store, wp as wpmod
from test_v20_locks import FakeWP, URL

DOMAIN = "gearuptofit.com"
REAL_AUTHORITY = sl.authority_problem
REAL_READ = sl.FileCAS.read


def make(root, monkeypatch):
    monkeypatch.setattr(store, "ROOT", root)
    locks = root / "locks"
    monkeypatch.setenv("AEO_LOCKS_URL", locks.as_uri())
    return locks


@pytest.mark.parametrize("engine", ["ace", "index-engine"])
def test_sibling_fence_holds_alias_of_the_same_wordpress_post(tmp_path, monkeypatch, engine):
    locks = make(tmp_path, monkeypatch)
    theirs = sl.Locker(sl.FileCAS(locks), engine=engine)
    locked = theirs.acquire(URL, list(sl.CONTENT), key="peer")
    fake = FakeWP(locks)
    c = wpmod.WordPress(DOMAIN, session=fake)
    c.get("posts", 5)
    alias = f"https://{DOMAIN}/old-slug-from-plan/"
    with pytest.raises(wpmod.LockRefused, match=f"locked by {engine}"):
        c.save("posts", 5, "safe rewrite", url=alias)
    refused = journal.entries(DOMAIN)
    assert [r["phase"] for r in refused] == ["refused"] and refused[0]["url"] == URL
    assert fake.posts == [] and c.last_write_sent is False
    assert theirs.release(locked)
    assert c.save("posts", 5, "safe rewrite", url=alias) == "safe rewrite"
    assert len(fake.posts) == 1
    assert fake.posts[0]["holders"][0]["token"] > locked.token


def test_identical_audience_of_two_aeo_runners_cannot_adopt_the_same_fence(tmp_path, monkeypatch):
    locks = make(tmp_path, monkeypatch)
    started, release = Event(), Event()
    fake = FakeWP(locks)
    original_post = fake.post

    def slow_post(*args, **kw):
        started.set()
        if not release.wait(5):
            raise AssertionError("test release timed out")
        return original_post(*args, **kw)

    monkeypatch.setattr(fake, "post", slow_post)
    first, second = [wpmod.WordPress(DOMAIN, session=fake) for _ in range(2)]
    first.get("posts", 5)
    second.get("posts", 5)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(first.save, "posts", 5, "same plan")
        try:
            assert started.wait(5)
            # Simulate the other runner's independent journal, so the shared fence must do the holding.
            monkeypatch.setattr(second, "_journal_gate", lambda *args: None)
            with pytest.raises(wpmod.LockRefused, match="locked by aeo"):
                second.save("posts", 5, "same plan")
            assert second.last_write_sent is False
        finally:
            release.set()
        assert future.result(timeout=5) == "same plan"
    assert len(fake.posts) == 1
    assert sum(r["phase"] == "sent" for r in journal.entries(DOMAIN)) == 1


@pytest.mark.parametrize("condition,code", [("missing", "copy_missing"), ("unreadable", "copy_unreadable"),
                                            ("changed", "revision_conflict")])
def test_content_evidence_missing_or_changed_never_sends(tmp_path, monkeypatch, condition, code):
    locks = make(tmp_path, monkeypatch)
    fake = FakeWP(locks)
    c = wpmod.WordPress(DOMAIN, session=fake)
    if condition != "missing":
        c.get("posts", 5)
    if condition == "unreadable":
        monkeypatch.setattr(c, "_raw_now", lambda *args: None)
    if condition == "changed":
        fake.raw = "owner wrote a new revision"
    with pytest.raises(wpmod.WriteConflict):
        c.save("posts", 5, "unverified proposal")
    rows = journal.entries(DOMAIN)
    assert fake.posts == [] and c.last_write_sent is False
    assert len(rows) == 1 and rows[0]["hold"] == code and rows[0]["phase"] != "sent"


def test_enforce_with_a_wrong_authority_is_read_only_and_observe_off_save(tmp_path, monkeypatch):
    """v24: enforce without the ACE authority refuses; observe and off keep their documented meaning (never block)."""
    make(tmp_path, monkeypatch)
    monkeypatch.setattr(sl, "authority_problem", REAL_AUTHORITY)
    fake = FakeWP(None)
    c = wpmod.WordPress(DOMAIN, session=fake)
    c.get("posts", 5)
    monkeypatch.setenv("AEO_LOCKS_URL", "github://example/not-ace@locks")
    monkeypatch.setenv("AEO_LOCKS_TOKEN", "test-token")
    monkeypatch.setenv("AEO_SHARED_LOCKS", "enforce")
    with pytest.raises(wpmod.LockRefused, match="analysis only"):
        c.save("posts", 5, "never")
    assert fake.posts == []
    assert limits.report(DOMAIN)["holds_7d"] == {"authority": 1}
    monkeypatch.delenv("AEO_LOCKS_URL")
    monkeypatch.delenv("AEO_LOCKS_TOKEN")
    for mode, text in (("observe", "first"), ("off", "second")):
        monkeypatch.setenv("AEO_SHARED_LOCKS", mode)
        assert c.set_seo_meta("posts", 5, description=f"The {text} page sentence.")
    assert len(fake.posts) == 2


def test_rolling_limits_are_not_reset_at_midnight_and_hold_bulk_and_duplicates(tmp_path, monkeypatch):
    make(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    monkeypatch.setattr(limits, "_now", lambda: now)
    other = "other.test"
    for i in range(limits.SITE_REQUESTS_24H):
        journal.record("save", DOMAIN, "sent", post_id=i, kind="posts", op_id=f"p-{i}",
                       at=(now - timedelta(hours=23)).isoformat())
    assert "rolling 24 hours" in limits.refusal(DOMAIN, [URL])
    assert limits.refusal(other, [f"https://{other}/a/"]) == ""
    assert "Bulk" in limits.refusal(other, [f"https://{other}/a/"], need=3)
    with pytest.raises(wpmod.SafetyHold, match="already attempted"):
        limits.reserve("save", DOMAIN, URL, False, op_id="p-0", post_id=1, kind="posts")
    for i in range(limits.SITE_REQUESTS_7D):
        journal.record("seo_meta", other, "sent", post_id=i, at=(now - timedelta(days=2)).isoformat())
    assert "seven days" in limits.refusal(other, [f"https://{other}/a/"])
    assert limits.report(DOMAIN)["attempts_7d"] == limits.SITE_REQUESTS_24H


def test_outcome_report_never_turns_missing_or_damaged_evidence_into_zero(tmp_path, monkeypatch):
    make(tmp_path, monkeypatch)
    d = datetime.now(timezone.utc).date()
    unopened = outcomes.site(DOMAIN, [], d)["write_safety"]
    assert unopened == {"coverage": "unmeasured", "attempts_7d": None, "holds_7d": None}
    journal.record("save", DOMAIN, "deferred", hold="post_cooldown")
    measured = outcomes.site(DOMAIN, [], d)["write_safety"]
    assert measured == {"coverage": "available", "attempts_7d": 0, "holds_7d": {"post_cooldown": 1}}
    journal.path().write_text("incomplete", encoding="utf-8")
    damaged = outcomes.site(DOMAIN, [], d)["write_safety"]
    assert damaged == {"coverage": "unavailable", "attempts_7d": None, "holds_7d": None}
    assert limits._decision(DOMAIN, [URL])[0] == "budget_unknown"


def test_shared_quota_missing_or_damaged_never_bootstraps(tmp_path, monkeypatch):
    make(tmp_path, monkeypatch)
    monkeypatch.setattr(sl.FileCAS, "read", REAL_READ)
    c = sl.FileCAS(tmp_path / "lock-store")
    key = limits.quota_path(DOMAIN)
    with pytest.raises(wpmod.SafetyHold, match="shared site quota"):
        limits.reserve_shared(c, DOMAIN, "a" * 12)
    rec, rev = c.read(key)
    assert rec is None
    assert c.write(key, {"schema": limits.QUOTA_SCHEMA, "reservations": [{"id": "bad"}]}, rev)
    with pytest.raises(wpmod.SafetyHold, match="shared site quota"):
        limits.reserve_shared(c, DOMAIN, "b" * 12)


def test_separate_runner_processes_on_different_posts_share_last_site_slot(tmp_path, monkeypatch):
    make(tmp_path, monkeypatch)
    monkeypatch.setattr(sl.FileCAS, "read", REAL_READ)
    root = tmp_path / "shared"
    c = sl.FileCAS(root)
    key = limits.quota_path(DOMAIN)
    now = datetime.now(timezone.utc).isoformat()
    assert c.write(key, {"schema": limits.QUOTA_SCHEMA,
                        "reservations": [{"id": "a" * 12, "at": now}, {"id": "b" * 12, "at": now}]}, None)
    worker = """
import sys
from pathlib import Path
from aeo import limits, sharedlocks, store
from aeo.wp import SafetyHold
root, ledger, req, path = sys.argv[1:]
store.ROOT = Path(ledger)
try:
    limits.reserve("save", "gearuptofit.com", "https://gearuptofit.com/"+path+"/", False,
                   assert_fence=lambda: None, shared_store=sharedlocks.FileCAS(Path(root)),
                   req=req, op_id=req, post_id=path, kind="posts")
except SafetyHold as exc:
    print("held:"+exc.code)
else:
    print("reserved")
"""
    workers = [subprocess.Popen([sys.executable, "-B", "-c", worker, str(root), str(tmp_path / r), r * 12, str(i)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
               for i, r in enumerate(("c", "d"), 10)]
    result = []
    try:
        for runner in workers:
            stdout, stderr = runner.communicate(timeout=15)
            assert runner.returncode == 0, stderr
            result.append(stdout.strip())
    finally:
        for runner in workers:
            if runner.poll() is None:
                runner.kill()
                runner.communicate()
    assert sorted(result) == ["held:site_24h", "reserved"]
    rows = c.read(key)[0]["reservations"]
    assert len(rows) == limits.SITE_REQUESTS_24H
    assert all(set(r) == {"id", "at"} for r in rows)
