from datetime import datetime, timedelta, timezone

from aeo import coord_readiness as cr, sharedlocks as sl

AT = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
SITE = "example.test"
URL = "https://example.test/a/"


def row(writer="index-engine", scope="content"):
    return {"domain": SITE, "writer": writer, "scope": scope, "checked_at": AT.isoformat(),
            "authority": cr.AUTHORITY, "revision": "a" * 40, "environment": "staging",
            "repository": cr.ownership.repo_of(writer), "mode": "enforce",
            "probe": {"peer_writer": "ace" if writer != "ace" else "aeo",
                      "allowed_fence": 3, "next_fence": 4, "rejected": True,
                      "stale_fence_rejected": True, "rejected_sends": 0}}


def stub(monkeypatch, rows, authority=cr.AUTHORITY, *, fail=False):
    monkeypatch.setattr(sl, "settings", lambda: (authority, "not-a-real-secret"))
    got = []

    class Reader:
        def read(self, key):
            got.append(key)
            if fail:
                raise OSError("private error text")
            if rows is None:
                return None, None
            return {"schema": cr.SCHEMA, "authority": cr.AUTHORITY, "coverage": rows}, "fixture-sha"

        def write(self, *args):
            raise AssertionError("readiness must never mutate the lock store")

    monkeypatch.setattr(sl, "store_from", lambda *args: Reader())
    return got


def test_staged_ace_index_contest_only_enrolls_exact_scope(monkeypatch, tmp_path):
    store = sl.FileCAS(tmp_path)
    ace = sl.Locker(store, engine="ace")
    ie = sl.Locker(store, engine="index-engine")
    first = ace.acquire(URL, ["content"], key="ace-attempt")
    assert first.ok
    denied = ie.acquire("https://www.example.test/a", ["content"], key="index-attempt")
    sends = int(denied.ok)
    assert not denied.ok and sends == 0
    assert ace.release(first)
    second = ie.acquire(URL, ["content"], key="index-next")
    assert second.ok and not ace.check(first)
    r = row()
    r["probe"].update(allowed_fence=first.token, next_fence=second.token, rejected_sends=sends)
    reads = stub(monkeypatch, [r])
    out = cr.check([SITE, "other.test"], now=AT)
    peers = out["sites"][SITE]
    assert reads == [cr.KEY]       # one read for all sites and writers
    assert out["staged_scopes"] == 1
    assert peers["index-engine"]["scopes"]["content"]["status"] == "staged_coverage"
    assert peers["index-engine"]["scopes"]["links"]["status"] == "monitor_only"
    assert peers["ace"]["scopes"]["content"]["status"] == "monitor_only"
    assert out["sites"]["other.test"]["index-engine"]["scopes"]["content"]["status"] == "monitor_only"
    assert out["production_enforcement"] == "unverified"


def test_invalid_attestations_do_not_extend_coverage(monkeypatch):
    old = row("aeo")
    old["checked_at"] = (AT - timedelta(hours=49)).isoformat()
    wrong = row("ace")
    wrong["authority"] = "file:///wrong"
    invalid = row(scope="links")
    invalid["probe"]["rejected_sends"] = False  # bool is not a request count
    future = row(scope="meta")
    future["checked_at"] = (AT + timedelta(seconds=1)).isoformat()
    duplicate = row(scope="redirect")
    spoof = row(scope="status")
    spoof["repository"] = cr.ownership.repo_of("ace")
    stub(monkeypatch, [old, wrong, invalid, future, duplicate, duplicate, spoof])
    out = cr.check([SITE], now=AT)
    assert out["staged_scopes"] == 0
    p = out["sites"][SITE]
    assert p["aeo"]["scopes"]["content"]["reason"] == "stale_evidence"
    assert p["ace"]["scopes"]["content"]["reason"] == "wrong_authority"
    assert p["index-engine"]["scopes"]["links"]["reason"] == "incomplete_conflict_probe"
    assert p["index-engine"]["scopes"]["meta"]["reason"] == "invalid_timestamp"
    assert p["index-engine"]["scopes"]["redirect"]["reason"] == "duplicate_scope_evidence"
    assert p["index-engine"]["scopes"]["status"]["reason"] == "unverified_runner"


def test_wrong_unreachable_or_missing_authority_never_enables_writes(monkeypatch):
    reads = stub(monkeypatch, [row()], authority="file:///not-the-shared-repo")
    assert cr.check([SITE], now=AT)["source"] == "wrong_authority"
    assert reads == []
    stub(monkeypatch, None)
    assert cr.check([SITE], now=AT)["source"] == "missing"
    stub(monkeypatch, None, fail=True)

    class Claims:
        def status(self, domain):
            return {cr.ownership.repo_of("index-engine"): {"state": "ok", "updated": AT.date().isoformat()}}

    out = cr.check([SITE], now=AT, co=Claims())
    p = out["sites"][SITE]["index-engine"]
    assert out["source"] == "unavailable"
    assert p["claim_feed"] == "recent_file"
    assert p["scopes"]["content"]["status"] == "monitor_only"
    assert "private error text" not in str(out)
