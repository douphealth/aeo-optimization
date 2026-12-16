"""v20 (C29.A): the portfolio's shared write lock (aeo/sharedlocks.py, the protocol of amazon-optimization ace/locks.py
that index-engine's engine/sharedlocks.py also speaks) around every WordPress mutation, the copy check at the write
boundary, and the write journal. With ACE_REPO pointing at a checkout of douphealth/amazon-optimization, ACE's own
Locker runs against the same store (the way index-engine's CI does it)."""
import hashlib
import importlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aeo import journal, sharedlocks as sl, wp as wpmod

URL = "https://www.gearuptofit.com/fitness/keto-guide/"


class Resp:
    def __init__(self, code, body, url="https://x"):
        self.status_code, self._body, self.url, self.headers = code, body, url, {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeWP:
    """A WordPress REST site with one post; records every mutation and what the lock record held at that moment."""

    def __init__(self, root: Path | None, raw="old"):
        self.raw, self.meta, self.status, self.posts, self.root = raw, {}, "publish", [], root
        self.headers, self.auth, self.cookies = {}, None, {}

    def holders(self):
        if self.root is None:
            return []
        p = self.root / sl.key_for(URL)
        return json.loads(p.read_text())["holders"] if p.exists() else []

    def get(self, url, params=None, timeout=None):
        if url.endswith("/aeo/v1/ping"):
            return Resp(200, {"version": 4, "features": ["keep_modified", "seo_meta", "robots", "redirects"], "seo_plugin": "yoast"})
        return Resp(200, {"id": 5, "link": URL, "modified": "2026-12-01T00:00:00", "modified_gmt": "2026-12-01T00:00:00",
                          "status": self.status, "title": {"raw": "T"}, "content": {"raw": self.raw}, "meta": self.meta})

    def post(self, url, params=None, json=None, timeout=None):
        self.posts.append({"url": url, "body": json, "holders": self.holders()})
        body = json or {}
        if "content" in body:
            self.raw = body["content"]
        if "meta" in body:
            self.meta.update(body["meta"])
        if "status" in body:
            self.status = body["status"]
        return Resp(200, {"id": 5, "content": {"raw": self.raw}, "modified": "2026-12-02T00:00:00", "meta": self.meta,
                          "status": self.status, "path": (json or {}).get("path"), "post_id": (json or {}).get("post_id")})

    def delete(self, url, params=None, timeout=None):
        self.posts.append({"url": url, "delete": params, "holders": self.holders()})
        return Resp(200, {})


@pytest.fixture
def store_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AEO_LOCKS_URL", tmp_path.as_uri())
    monkeypatch.setenv("AEO_SHARED_LOCKS", "enforce")
    sl._locker[:] = [None, None]
    return tmp_path


def client(fake):
    c = wpmod.WordPress("gearuptofit.com", session=fake)
    return c


def ace_holds(root: Path, minutes=20, scopes=("content", "links")):
    """A live ACE holder, written the way ace/locks.py writes it."""
    store = sl.FileCAS(root)
    now = datetime.now(timezone.utc)
    rec = {"url": URL, "fence": 4, "holders": [{
        "engine": "ace", "scopes": list(scopes), "token": 4, "key": "run-9:123", "revision": "abc",
        "acquired": sl._iso(now), "expires": sl._iso(now + timedelta(minutes=minutes))}]}
    _, version = store.read(sl.key_for(URL))
    assert store.write(sl.key_for(URL), rec, version)


# ---------------- the protocol, as ACE and index-engine write it ----------------

def test_record_name_is_aces_for_every_variant_of_the_url():
    n = "gearuptofit.com/fitness/keto-guide"
    want = f"gearuptofit.com/{hashlib.sha1(n.encode()).hexdigest()[:20]}.json"
    for v in (URL, "http://gearuptofit.com/fitness/keto-guide", "https://GEARUPTOFIT.com/fitness/keto-guide/?x=1#y"):
        assert sl.key_for(v) == want


def test_acquire_clash_release_and_the_fence_only_grows(tmp_path):
    store = sl.FileCAS(tmp_path)
    ours = sl.Locker(store, sleep=lambda s: None)
    a = ours.acquire(URL, list(sl.CONTENT), revision="r1", key="k1")
    assert a.ok and a.token == 1
    theirs = sl.Locker(store, engine="index-engine", sleep=lambda s: None)
    assert "locked by aeo" in theirs.acquire(URL, ["content"]).detail
    assert theirs.acquire(URL, list(sl.META)).ok, "another scope may proceed"
    assert ours.acquire(URL, list(sl.CONTENT), key="k1").token == 1, "a retry with the same key is ours"
    assert ours.release(a) and not ours.check(a)
    assert ours.acquire(URL, ["content"], key="k4").token == 3
    rec = json.loads((tmp_path / sl.key_for(URL)).read_text())
    assert set(rec) == {"url", "fence", "holders"}
    assert set(rec["holders"][0]) == {"engine", "scopes", "token", "key", "revision", "acquired", "expires"}


def test_an_expired_holder_never_blocks(tmp_path):
    ace_holds(tmp_path, minutes=-1)
    assert sl.Locker(sl.FileCAS(tmp_path)).acquire(URL, list(sl.CONTENT)).ok


# ---------------- every mutation in aeo/wp.py takes the lock ----------------

def test_save_takes_the_lock_checks_the_copy_and_releases(store_dir):
    fake = FakeWP(store_dir)
    c = client(fake)
    post = c.get("posts", 5)
    c.save("posts", 5, post["raw"] + " new")
    assert [h["engine"] for h in fake.posts[-1]["holders"]] == ["aeo"]
    assert fake.posts[-1]["holders"][0]["scopes"] == ["content", "links"]
    assert fake.holders() == [], "released after the save"
    lines = journal.entries("gearuptofit.com")
    assert [r["phase"] for r in lines] == ["sent", "done"] and lines[0]["op"] == "save" and lines[0]["token"] == 1


@pytest.mark.parametrize("call,scopes", [
    (lambda c: c.set_seo_meta("posts", 5, description="A description"), ["meta"]),
    (lambda c: c.set_status("posts", 5, "draft"), ["content", "links", "status"]),
])
def test_field_and_status_writes_take_the_lock(store_dir, call, scopes):
    fake = FakeWP(store_dir)
    c = client(fake)
    c.get("posts", 5)
    call(c)
    assert [(h["engine"], h["scopes"]) for h in fake.posts[-1]["holders"]] == [("aeo", scopes)]
    assert fake.holders() == []


def test_robots_and_redirect_writes_take_the_lock(store_dir):
    from aeo.modules import consolidate, prune
    fake = FakeWP(store_dir)
    c = client(fake)
    prune._write_meta(c, "posts", 5, prune.YOAST_KEY, "1", url=URL)
    assert [h["scopes"] for h in fake.posts[-1]["holders"]] == [["indexing"]]
    red = consolidate.Redirects(c)
    red.add("/fitness/keto-guide/", 7)
    assert [h["scopes"] for h in fake.posts[-1]["holders"]] == [["redirect"]]
    red.remove("/fitness/keto-guide/")
    assert [h["scopes"] for h in fake.posts[-1]["holders"]] == [["redirect"]]
    assert {r["op"] for r in journal.entries("gearuptofit.com")} == {"robots", "redirect_add", "redirect_remove"}


def test_enforce_refuses_a_page_another_engine_holds(store_dir, monkeypatch):
    monkeypatch.setenv("AEO_SHARED_LOCKS", "enforce")
    ace_holds(store_dir)
    fake = FakeWP(store_dir)
    c = client(fake)
    c.get("posts", 5)
    with pytest.raises(wpmod.LockRefused):
        c.save("posts", 5, "new")
    with pytest.raises(wpmod.WriteConflict):          # callers already skip a WriteConflict
        c.set_status("posts", 5, "draft")
    assert fake.posts == [], "nothing saved while ACE holds the page"
    assert c.set_seo_meta("posts", 5, description="x"), "a title or description is another scope (as in ACE)"
    assert c.get("posts", 5)["raw"] == "old", "read-only work goes on"
    assert [r["phase"] for r in journal.entries("gearuptofit.com")][:2] == ["refused", "refused"]


def test_observe_logs_but_never_blocks(store_dir, capsys, monkeypatch):
    """v24: observe (the default) is a diagnostic that never blocks a save, as documented; enforce refuses."""
    monkeypatch.setenv("AEO_SHARED_LOCKS", "observe")
    ace_holds(store_dir)
    fake = FakeWP(store_dir)
    c = client(fake)
    c.get("posts", 5)
    with sl.guard(URL, sl.CONTENT):
        pass
    assert "enforce would not save" in capsys.readouterr().out
    assert sl.EVENTS and sl.EVENTS[-1]["kind"] == "observe"
    c.save("posts", 5, "new")
    assert fake.raw == "new" and len(fake.posts) == 1


def test_enforce_fails_closed_without_a_store_or_when_it_is_down(tmp_path, monkeypatch):
    monkeypatch.setenv("AEO_SHARED_LOCKS", "enforce")
    monkeypatch.delenv("AEO_LOCKS_URL")
    fake = FakeWP(None)
    c = client(fake)
    c.get("posts", 5)
    with pytest.raises(wpmod.LockRefused):
        c.save("posts", 5, "new")
    monkeypatch.setenv("AEO_LOCKS_URL", tmp_path.as_uri())
    monkeypatch.setattr(sl.FileCAS, "read", lambda self, key: (_ for _ in ()).throw(OSError("down")))
    with pytest.raises(wpmod.LockRefused):
        c.save("posts", 5, "new")
    assert fake.posts == []


def test_enforce_refuses_when_the_token_is_gone_right_before_the_save(store_dir, monkeypatch):
    monkeypatch.setenv("AEO_SHARED_LOCKS", "enforce")
    fake = FakeWP(store_dir)
    c = client(fake)
    c.get("posts", 5)
    real = c._raw_now

    def drop_then_read(kind, pid):          # the lock expires and is cleared between acquire and the save
        (store_dir / sl.key_for(URL)).unlink()
        return real(kind, pid)
    monkeypatch.setattr(c, "_raw_now", drop_then_read)
    with pytest.raises(wpmod.LockRefused):
        c.save("posts", 5, "new")
    assert fake.posts == []


def test_no_store_and_observe_saves(monkeypatch):
    """v24: the production default (no lock secrets, observe) saves; the journal's ceilings still apply."""
    monkeypatch.delenv("AEO_LOCKS_URL")
    monkeypatch.setenv("AEO_SHARED_LOCKS", "observe")
    fake = FakeWP(None)
    c = client(fake)
    c.get("posts", 5)
    c.save("posts", 5, "new")
    assert len(fake.posts) == 1 and fake.raw == "new"


# ---------------- the copy check at the write boundary ----------------

def test_a_post_changed_since_the_copy_being_edited_is_never_overwritten(tmp_path):
    fake = FakeWP(None)
    c = client(fake)
    post = c.get("posts", 5)
    fake.raw = "an owner's edit in wp-admin"
    with pytest.raises(wpmod.WriteConflict):
        c.save("posts", 5, post["raw"] + " engine change")
    assert fake.posts == [] and fake.raw == "an owner's edit in wp-admin"
    with pytest.raises(wpmod.WriteConflict):          # an explicit copy is checked the same way
        c.save("posts", 5, "x", expect="something else")


def test_a_post_that_already_holds_the_change_is_not_saved_again(tmp_path):
    fake = FakeWP(None)
    c = client(fake)
    c.get("posts", 5)
    fake.raw = "old + the engine's change"        # landed in a run whose record was lost
    assert c.save("posts", 5, "old + the engine's change") == "old + the engine's change"
    assert fake.posts == []
    assert journal.entries("gearuptofit.com")[-1]["phase"] == "skipped"


def test_fixer_and_tier_a_treat_a_conflict_as_nothing_saved():
    import inspect
    from aeo.modules import fixer, tier_a
    assert "except WriteConflict" in inspect.getsource(fixer.save_batch)
    assert "except WriteConflict" in inspect.getsource(tier_a)


# ---------------- ACE's own Locker against the same store ----------------

@pytest.mark.skipif(not os.environ.get("ACE_REPO"), reason="ACE_REPO (a checkout of amazon-optimization) not set")
def test_ace_and_this_engine_see_each_other(tmp_path):
    sys.path.insert(0, os.environ["ACE_REPO"])
    try:
        ace = importlib.import_module("ace.locks")
    finally:
        sys.path.remove(os.environ["ACE_REPO"])
    theirs = ace.Locker(ace.FileCAS(tmp_path), sleep=lambda s: None)
    ours = sl.Locker(sl.FileCAS(tmp_path), sleep=lambda s: None)
    assert ace.key_for(URL) == sl.key_for(URL)
    a = theirs.acquire(URL, ["content", "links"], revision="r", key="run:1")
    assert a.ok
    assert "locked by ace" in ours.acquire(URL, list(sl.CONTENT)).detail
    assert ours.acquire(URL, list(sl.META)).ok, "a title write may go on beside ACE's body lock"
    theirs.release(a)
    b = ours.acquire(URL, list(sl.CONTENT), key="aeo:1")
    assert b.ok and b.token == 3
    assert "locked by aeo" in theirs.acquire(URL, ["content"]).detail
    assert theirs.check(a) is False and ours.check(b) is True


def test_an_approved_refresh_waits_when_the_save_meets_a_conflict(tmp_path, monkeypatch):
    """v20 (C29.A): a refresh whose save is refused (post changed since the read, or another engine's lock) stays
    approved and waits for the next run; the rest of the site's refreshes still run."""
    from aeo import store as st
    from aeo.modules import refresh as R
    from aeo.wp import LockRefused
    from tests.test_content_2026 import GUTENBERG, SITE, URL, WP, _approved, _publishing, ctx
    monkeypatch.setattr(st, "ROOT", tmp_path)

    class Held(WP):
        def save(self, kind, pid, content, keep_modified=False):
            raise LockRefused(f"{URL} is held by index-engine (content): nothing saved")
    wp = Held({3426: (URL, GUTENBERG)})
    _publishing(monkeypatch, wp)
    _approved(URL, 3426)
    out = R.run(ctx(), SITE, apply=True)
    r = R.load("plantastichaven.com")[0]
    assert out["published"] == 0 and out["paced"] == 1
    assert r["status"] == "approved" and "held by index-engine" in r["paced"]["reason"]
