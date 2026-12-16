"""v21 (C30.B): fault injection at the write boundary. A "sent" line that cannot be stored stops the write; a lost
answer is settled by re-reading the post (never a blind retry); every line has an op id stable across runs."""
import shutil

import pytest
import requests

from aeo import journal, wp as wpmod

from test_v20_locks import FakeWP


def _client(fake):
    c = wpmod.WordPress("gearuptofit.com", session=fake)
    c.get("posts", 5)
    return c


def test_a_sent_line_that_cannot_be_stored_stops_the_write(tmp_path, monkeypatch):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    monkeypatch.setattr(journal, "path", lambda day=None: blocker / "j.jsonl")   # mkdir fails: disk/IO error
    fake = FakeWP(None)
    c = _client(fake)
    with pytest.raises(journal.JournalError):
        c.save("posts", 5, "new body")
    assert fake.posts == [] and fake.raw == "old", "nothing reached WordPress"


def test_a_timeout_after_wordpress_saved_is_settled_by_the_live_copy(monkeypatch):
    fake = FakeWP(None)
    c = _client(fake)
    real = fake.post

    def saved_then_timeout(*a, **k):
        real(*a, **k)
        raise requests.ReadTimeout("answer lost")
    monkeypatch.setattr(fake, "post", saved_then_timeout)
    assert c.save("posts", 5, "new body") == "new body"
    assert len(fake.posts) == 1, "never sent twice"
    rows = journal.recent("gearuptofit.com", 5)
    assert [r["phase"] for r in rows] == ["sent", "done"] and rows[1]["reconciled"] is True
    assert journal.unfinished("gearuptofit.com") == []


def test_a_timeout_with_the_old_copy_still_live_stays_unknown_not_retried(monkeypatch):
    """v21 review: a re-read that still shows the copy before the save is no proof it will not land: "unknown"."""
    fake = FakeWP(None)
    c = _client(fake)

    def lost(*a, **k):
        raise requests.ReadTimeout("no answer")
    monkeypatch.setattr(fake, "post", lost)
    with pytest.raises(requests.ReadTimeout):
        c.save("posts", 5, "new body")
    rows = journal.recent("gearuptofit.com", 5)
    assert [r["phase"] for r in rows] == ["sent", "unknown"] and rows[1]["reconciled"] is True
    assert fake.raw == "old" and len(journal.unfinished("gearuptofit.com")) == 1, "never retried, stays open"


def test_a_lost_answer_with_no_reread_stays_unknown_and_unfinished(monkeypatch):
    fake = FakeWP(None)
    c = _client(fake)

    def dropped(*a, **k):
        raise requests.ConnectionError("connection reset after the request")
    monkeypatch.setattr(fake, "post", dropped)
    with pytest.raises(requests.ConnectionError):
        c.set_status("posts", 5, "draft")
    assert [r["phase"] for r in journal.recent("gearuptofit.com", 5)] == ["sent", "unknown"]
    assert [r["phase"] for r in journal.unfinished("gearuptofit.com")] == ["sent"], "may have landed"


def test_an_http_error_answer_is_failed_not_unknown(monkeypatch):
    assert not wpmod.ambiguous(requests.ConnectTimeout("never connected"))
    assert not wpmod.ambiguous(requests.HTTPError("500"))
    assert wpmod.ambiguous(requests.ReadTimeout("lost"))
    assert wpmod.ambiguous(requests.exceptions.ChunkedEncodingError("cut off"))
    assert wpmod.ambiguous(ValueError("not JSON")) and wpmod.ambiguous(KeyError("content"))
    assert not wpmod.ambiguous(RuntimeError(500)) and not wpmod.ambiguous(wpmod.NoAccess("403"))


def test_the_same_change_has_the_same_op_id_in_every_run(monkeypatch):
    ids = []
    for run in ("101", "102"):
        monkeypatch.setenv("GITHUB_RUN_ID", run)
        fake = FakeWP(None)
        if run == "101":
            _client(fake).save("posts", 5, "new body")
        else:
            with pytest.raises(wpmod.SafetyHold, match="already attempted"):
                _client(fake).save("posts", 5, "new body")
            assert not fake.posts
        ids.append([r["op_id"] for r in journal.recent("gearuptofit.com", 5) if r["run"].startswith(run)])
    assert ids[0] and ids[0][0] == ids[1][0] and len(set(ids[0])) == 1
    other = FakeWP(None)
    with pytest.raises(wpmod.SafetyHold, match="last 24 hours"):
        _client(other).save("posts", 5, "other body")
    assert not other.posts
    assert journal.recent("gearuptofit.com", 5)[-1]["op_id"] != ids[0][0]


def test_cache_loss_and_failed_push_never_write_twice(tmp_path, monkeypatch):
    """Coverage (already true on v20): the journal AND the data records are both lost; the live copy alone stops a
    second save."""
    fake = FakeWP(None, raw="<p>Body.</p>")
    run1 = wpmod.WordPress("gearuptofit.com", session=fake)
    run1.save("posts", 5, "<p>A.</p>" + run1.get("posts", 5)["raw"])
    shutil.rmtree(journal._dir())                  # the cache entry is gone too
    n = len(fake.posts)
    run2 = wpmod.WordPress("gearuptofit.com", session=fake)
    raw = run2.get("posts", 5)["raw"]
    run2.save("posts", 5, raw if raw.startswith("<p>A.</p>") else "<p>A.</p>" + raw)
    assert len(fake.posts) == n
