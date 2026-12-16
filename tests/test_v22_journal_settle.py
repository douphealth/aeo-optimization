"""v22 (C32.B): an earlier run's write whose answer was lost is settled from the live post before any new write to
that post (done / failed / superseded, never sent again); one the live post cannot settle defers new writes and,
after three runs, becomes one owner row with the evidence."""
import pytest
import requests

from aeo import journal, wp as wpmod
from aeo import store

from test_v20_locks import FakeWP


def _client(fake):
    c = wpmod.WordPress("gearuptofit.com", session=fake)
    c.get("posts", 5)
    return c


def _next_run(monkeypatch, n: int):
    monkeypatch.setattr(journal, "run_id", lambda: f"run-{n}")


def test_a_lost_save_that_landed_is_settled_done_on_the_next_run_and_not_resent(monkeypatch):
    _next_run(monkeypatch, 1)
    fake = FakeWP(None)
    c = _client(fake)
    real_post, real_raw = fake.post, c._raw_now

    def landed_then_lost(*a, **k):
        real_post(*a, **k)
        raise requests.ConnectionError("reset")
    monkeypatch.setattr(fake, "post", landed_then_lost)
    monkeypatch.setattr(c, "_raw_now", lambda kind, pid: None if fake.posts else real_raw(kind, pid))
    with pytest.raises(requests.ConnectionError):
        c.save("posts", 5, "new body")
    assert len(journal.unfinished("gearuptofit.com")) == 1
    sent_before = len(fake.posts)
    # next run: a new write to the same post settles the old line first
    _next_run(monkeypatch, 2)
    monkeypatch.setattr(fake, "post", real_post)
    c2 = _client(fake)
    with pytest.raises(wpmod.SafetyHold, match="last 24 hours"):
        c2.save("posts", 5, "newer body")
    rows = journal.entries("gearuptofit.com")
    settled = [r for r in rows if r.get("settled")]
    assert [r["phase"] for r in settled] == ["done"] and settled[0]["settles_run"] == "run-1"
    assert journal.unfinished("gearuptofit.com") == []
    assert len(fake.posts) == sent_before, "settlement does not bypass the post cooldown"


def test_a_lost_save_that_did_not_land_is_settled_failed(monkeypatch):
    _next_run(monkeypatch, 1)
    fake = FakeWP(None)
    c = _client(fake)
    real = fake.post
    fake.post = lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError("reset"))
    with pytest.raises(requests.ConnectionError):
        c.save("posts", 5, "new body")
    fake.post = real
    _next_run(monkeypatch, 2)
    fake2 = FakeWP(None)
    fake2.raw = fake.raw
    c2 = _client(fake2)
    with pytest.raises(wpmod.SafetyHold, match="last 24 hours"):
        c2.save("posts", 5, "other body")
    assert not fake2.posts
    phases = [r["phase"] for r in journal.entries("gearuptofit.com") if r.get("settled")]
    assert phases == ["failed"]


def test_an_unsettleable_line_defers_new_writes_and_dead_letters_after_three_runs(monkeypatch):
    _next_run(monkeypatch, 1)
    journal.record("seo_meta", "gearuptofit.com", "sent", req="r1", op_id="op1", kind="posts", post_id=5,
                   url="https://gearuptofit.com/p/", fields="_yoast_wpseo_metadesc")
    journal.record("seo_meta", "gearuptofit.com", "unknown", req="r1", op_id="op1", kind="posts", post_id=5)
    fake = FakeWP(None)
    for n in (2, 3, 4):
        _next_run(monkeypatch, n)
        c = _client(fake)
        with pytest.raises(wpmod.JournalPending):
            c.save("posts", 5, f"body {n}")
        assert fake.posts == [], "nothing new is sent while the earlier outcome is open"
    dead = journal.dead_letters("gearuptofit.com")
    assert len(dead) == 1 and dead[0]["runs"] == ["run-2", "run-3", "run-4"]
    assert dead[0]["line"]["op_id"] == "op1"


def test_doctor_turns_a_dead_letter_into_one_owner_row(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    from aeo.modules import doctor
    _next_run(monkeypatch, 1)
    journal.record("save", "gearuptofit.com", "sent", req="r9", op_id="op9", kind="posts", post_id=7,
                   url="https://gearuptofit.com/q/")
    for n in (2, 3, 4):
        _next_run(monkeypatch, n)
        journal.note_unresolved(journal.pending("gearuptofit.com", 7)[0], "the post could not be read")
    for _ in range(2):        # raised again on the next check: still one row
        assert doctor.journal_dead_letters() == 1
    rows = [r for r in store.actions() if r.get("source") == "journal"]
    assert len(rows) == 1 and rows[0]["status"] == "open" and "op9" in rows[0]["evidence"]
    assert "never sent again" in rows[0]["action"]
