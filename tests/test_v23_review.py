"""Adversarial review repros for PR #33 (prepared repairs). Each test asserts the SAFE/expected behaviour and fails on
the PR head."""
from datetime import date
from types import SimpleNamespace

import pytest

from aeo import control, journal, prepared, sharedlocks, store, wp as wpmod
from aeo.config import Site
from aeo.modules import consolidate, updates

S = Site(domain="example.com")
U = "https://example.com/p/"
T = "https://example.com/new/"
H = {"url": U, "keep": "Title", "demote": [{"h1": "Details", "in_post_content": True}]}
P = "data/prepared/example.com/one-h1-1.json"
RAW = "<p>Copy</p><h1>Details</h1><p>More</p>"
DAY = date(2026, 12, 14)


def _env(monkeypatch, tmp_path, fake):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(control, "settings", lambda: {"paused": [], "fixes": {}})
    monkeypatch.setattr(wpmod, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(wpmod, "WordPress", lambda d: fake)
    monkeypatch.setattr(sharedlocks, "mode", lambda: "enforce")
    monkeypatch.setattr(sharedlocks, "settings", lambda: ("file:///locks", None))
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, d: (False, ""))
    page = SimpleNamespace(canonical=U, noindex=False, h1s=["Title", "Details"], x_robots="")
    monkeypatch.setattr(prepared, "live", lambda url: page)


class RefusingWP:
    """WordPress whose write is refused BEFORE anything is sent (shared lock held by the sibling engine, an earlier
    open journal line on the post, or the owner's daily request limit)."""

    def __init__(self, exc):
        self.exc, self.sent = exc, []
        self.post = {"id": 5, "kind": "posts", "link": U, "raw": RAW}

    def find(self, url):
        return dict(self.post)

    def get(self, kind, pid):
        return dict(self.post)

    def save(self, *a, **k):
        raise self.exc


@pytest.mark.parametrize("exc", [wpmod.LockDeferred("page lock held by amazon-optimization"),
                                 wpmod.JournalPending("an earlier send to post 5 is unresolved"),
                                 wpmod.WriteConflict("Daily WP request limit reached")])
def test_presend_refusal_must_not_burn_the_owner_approval(monkeypatch, tmp_path, exc):
    fake = RefusingWP(exc)
    _env(monkeypatch, tmp_path, fake)
    store.write_json(store.path(*P.split("/")), {"updated": str(DAY), "patches": [H]})
    pid = prepared.identify(S.domain, "one-h1", P, H)
    ctx, cfg = SimpleNamespace(day=DAY), SimpleNamespace(sites=[S])
    first = prepared.apply(ctx, cfg, pid, str(DAY))
    # Nothing was sent, so the outcome is known: it must stay retryable ("waiting"), never an "unknown" receipt.
    assert first["status"] != "unknown", first
    fake.save = lambda *a, **k: RAW.replace("<h1>Details</h1>", "<h2>Details</h2>")
    second = prepared.apply(ctx, cfg, pid, str(DAY))
    assert "never sent again" not in second["detail"], second


def test_refused_rollback_must_stay_retryable(monkeypatch, tmp_path):
    after = RAW.replace("<h1>Details</h1>", "<h2>Details</h2>")
    fake = RefusingWP(wpmod.LockDeferred("page lock held by amazon-optimization"))
    fake.post["raw"] = after
    _env(monkeypatch, tmp_path, fake)
    pid = "p-" + "a" * 40
    prepared.begin(SimpleNamespace(day=DAY), S, pid, "one-h1", H, RAW, after, fake.post)
    rec = prepared._read(S.domain, pid)
    prepared.finish(S, rec, "verified", "ok")
    first = prepared.apply(SimpleNamespace(day=DAY), SimpleNamespace(sites=[S]), pid, str(DAY), "revert")
    assert first["status"] not in ("rollback_unknown", "rollback_unverified"), first
    fake.save = lambda *a, **k: RAW
    second = prepared.apply(SimpleNamespace(day=DAY), SimpleNamespace(sites=[S]), pid, str(DAY), "revert")
    assert second["status"] == "rolled_back", second


class FakeRedirects:
    def __init__(self):
        self.map, self.removed = {}, []

    def listing(self):
        return dict(self.map)

    def add(self, path, post_id, absent=False):
        self.map[consolidate.redirect_key(path)] = post_id
        return ""

    def remove(self, path, expect_post=None):
        self.removed.append(path)
        self.map.pop(consolidate.redirect_key(path), None)
        return ""


def test_failed_live_check_after_redirect_reverts_it(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    red = FakeRedirects()
    wp = SimpleNamespace(find=lambda url: {"id": 9, "kind": "posts", "link": T}, last_write_receipt=None)
    monkeypatch.setattr(consolidate, "_fetch", lambda *a, **k: SimpleNamespace(status=404, error="", headers={}, text=""))
    monkeypatch.setattr(prepared, "live", lambda url: SimpleNamespace(canonical=T, noindex=False))
    monkeypatch.setattr(consolidate, "redirect_tool", lambda w: (red, ""))
    # the live re-check fails: the old address answers something other than a 301 to the target
    monkeypatch.setattr(consolidate, "old_live", lambda old, to: (False, "old address redirects to https://example.com/other/"))
    out = prepared.redirect(SimpleNamespace(day=DAY), S, wp, "p-" + "b" * 40, {"url": U, "to": T})
    assert out["status"] == "reverted", out          # C34: undone at once, recorded "reverted"
    # contract: live re-check, revert on failure; the entry must not be left in the map
    assert red.removed and not red.map, (out, red.map)


def test_damaged_journal_line_does_not_crash_doctor(monkeypatch, tmp_path):
    from aeo.modules import doctor
    monkeypatch.setattr(store, "ROOT", tmp_path)
    p = journal._dir() / "2026-12-13-1-1.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"phase": "sent", "req": "abc"}\n{"phase": "do', encoding="utf-8")   # run killed mid-append
    doctor.journal_dead_letters(DAY)   # the step that should report the damage must not die on it


# ---------------------------------------------------------------------------------------------------------------------
# v23 review, beyond the six repros: each case fails on 8fce8ee.
import threading
import time

from aeo import lockscheck
from aeo.modules import demand, doctor, execute, prune, seo_auto

NEW = RAW.replace("<h1>Details</h1>", "<h2>Details</h2>")


class LiveWP:
    """A WordPress whose post changes when saved; records whether each save ran as a restore (sharedlocks.restoring)."""

    def __init__(self):
        self.post = {"id": 5, "kind": "posts", "link": U, "raw": RAW}
        self.saves = []

    def find(self, url):
        return dict(self.post)

    def get(self, kind, pid):
        return dict(self.post)

    def save(self, kind, pid, content, keep_modified=False, expect=None, url=None):
        assert self.post["raw"] == expect, "expect check"
        self.saves.append((content, sharedlocks.restoring_now()))
        self.post["raw"] = content
        return content


def _pages(monkeypatch, fake, after=None):
    """live(): the page as the fake post renders it (or `after` once a save happened)."""
    def look(url):
        if after is not None and fake.saves:
            return after
        h1s = ["Title", "Details"] if "<h1>Details</h1>" in fake.post["raw"] else ["Title"]
        return SimpleNamespace(canonical=U, noindex=False, h1s=h1s, x_robots="")
    monkeypatch.setattr(prepared, "live", look)


def _approve(fake=None):
    store.write_json(store.path(*P.split("/")), {"updated": str(DAY), "patches": [H]})
    return prepared.identify(S.domain, "one-h1", P, H)


CTX, CFG = SimpleNamespace(day=DAY), SimpleNamespace(sites=[S])


def test_not_sent_receipt_is_applied_once_the_refusal_clears(monkeypatch, tmp_path):
    fake = LiveWP()
    _env(monkeypatch, tmp_path, fake)
    _pages(monkeypatch, fake)
    pid = _approve()
    real = fake.save
    fake.save = lambda *a, **k: (_ for _ in ()).throw(wpmod.LockDeferred("held"))
    first = prepared.apply(CTX, CFG, pid, str(DAY))
    assert first["status"] == "waiting" and prepared._read(S.domain, pid)["status"] == prepared.NOT_SENT
    fake.save = real
    second = prepared.apply(CTX, CFG, pid, str(DAY))
    assert second["status"] == "verified", second
    assert fake.saves == [(NEW, False)]


def test_definitive_failed_recheck_reverts_h1_at_once_as_a_restore(monkeypatch, tmp_path):
    fake = LiveWP()
    _env(monkeypatch, tmp_path, fake)
    _pages(monkeypatch, fake, after=SimpleNamespace(canonical=U, noindex=False, h1s=["Title", "Details"], x_robots=""))
    pid = _approve()
    out = prepared.apply(CTX, CFG, pid, str(DAY))
    assert out["status"] == "reverted", out
    assert fake.post["raw"] == RAW and fake.saves == [(NEW, False), (RAW, True)]


def test_recheck_that_cannot_judge_stays_unverified(monkeypatch, tmp_path):
    fake = LiveWP()
    _env(monkeypatch, tmp_path, fake)
    _pages(monkeypatch, fake, after=prepared.UNJUDGED)
    pid = _approve()
    out = prepared.apply(CTX, CFG, pid, str(DAY))
    assert out["status"] == "unverified" and fake.post["raw"] == NEW and len(fake.saves) == 1


def test_failed_undo_is_one_owner_row(monkeypatch, tmp_path):
    fake = LiveWP()
    _env(monkeypatch, tmp_path, fake)
    _pages(monkeypatch, fake, after=SimpleNamespace(canonical=U, noindex=True, h1s=["Title"], x_robots=""))
    pid = _approve()
    real_save = fake.save

    def save_then_someone_edits(*a, **k):
        got = real_save(*a, **k)
        fake.post["raw"] = got + "<p>owner edit</p>"
        return got
    fake.save = save_then_someone_edits
    out = prepared.apply(CTX, CFG, pid, str(DAY))
    assert out["status"] == "revert_failed", out
    assert len(fake.saves) == 1                       # the owner's edit is never overwritten
    rows = [r for r in store.actions() if r.get("key") == f"prepared revert_failed {pid}"]
    assert len(rows) == 1 and rows[0]["owner"] == "owner" and rows[0]["status"] != "done"


def test_owner_revert_is_a_restore_with_expect_checks(monkeypatch, tmp_path):
    fake = LiveWP()
    fake.post["raw"] = NEW
    _env(monkeypatch, tmp_path, fake)
    pid = "p-" + "c" * 40
    prepared.begin(CTX, S, pid, "one-h1", H, RAW, NEW, fake.post)
    prepared.finish(S, prepared._read(S.domain, pid), "verified", "ok")
    fake.post["raw"] = NEW + "<p>owner edit</p>"
    assert prepared.apply(CTX, CFG, pid, str(DAY), "revert")["status"] == "blocked"
    assert fake.saves == [] and prepared._read(S.domain, pid)["status"] == "verified"
    fake.post["raw"] = NEW
    assert prepared.apply(CTX, CFG, pid, str(DAY), "revert")["status"] == "rolled_back"
    assert fake.saves == [(RAW, True)]


def _journal_line(phase, req, **k):
    journal.record("save", S.domain, phase, req=req, kind="posts", post_id=5, url=U, **k)


@pytest.mark.parametrize("raw, lines, want", [
    (RAW, [], "not_sent"),                                             # nothing sent: may be applied again
    (NEW, [("sent", "r1"), ("done", "r1")], "unverified"),            # landed
    (RAW, [("sent", "r1"), ("failed", "r1")], "failed"),              # WordPress refused it
    (RAW, [("sent", "r1")], "unknown"),                               # still open: never resent, keeps waiting
    (RAW + "<p>x</p>", [("sent", "r1"), ("done", "r1")], "superseded"),
])
def test_ambiguous_receipt_is_settled_from_journal_and_post(monkeypatch, tmp_path, raw, lines, want):
    fake = LiveWP()
    _env(monkeypatch, tmp_path, fake)
    monkeypatch.setattr(journal, "run_id", lambda: "earlier-run")
    pid = "p-" + "d" * 40
    rec = prepared.begin(CTX, S, pid, "one-h1", H, RAW, NEW, fake.post)
    if lines:
        prepared.finish(S, {**rec, "request_id": "r1"}, "unknown", "lost answer")
    for phase, req in lines:
        _journal_line(phase, req)
    fake.post["raw"] = raw
    monkeypatch.setattr(prepared, "catalog", lambda sites: {})       # proposal gone: nothing may be sent anyway
    out = prepared.apply(CTX, CFG, pid, str(DAY))
    assert prepared._read(S.domain, pid)["status"] == want
    assert fake.saves == []
    if want == "unknown":
        assert out["status"] == "waiting"


def test_presend_refusal_on_redirect_and_transient_states_wait(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    red = FakeRedirects()
    wp = SimpleNamespace(find=lambda url: {"id": 9, "kind": "posts", "link": T}, last_write_receipt=None)
    gone = SimpleNamespace(status=404, error="", headers={}, text="")
    monkeypatch.setattr(consolidate, "_fetch", lambda *a, **k: gone)
    monkeypatch.setattr(prepared, "live", lambda url: SimpleNamespace(canonical=T, noindex=False))
    monkeypatch.setattr(consolidate, "redirect_tool", lambda w: (red, ""))
    monkeypatch.setattr(consolidate, "old_live", lambda old, to: (True, "HTTP 301 to the keeper"))
    pid, item = "p-" + "e" * 40, {"url": U, "to": T}
    red.add = lambda path, post_id, absent=False: "LockDeferred: page lock held by amazon-optimization"
    out = prepared.redirect(CTX, S, wp, pid, item)
    assert out["status"] == "waiting" and prepared._read(S.domain, pid)["status"] == prepared.NOT_SENT
    red.add = FakeRedirects.add.__get__(red)
    assert prepared.redirect(CTX, S, wp, pid, item)["status"] == "verified"
    # transient: a wall on the source, the target not judged, an unreadable map, a silent helper: never consumed
    pid2 = "p-" + "f" * 40
    monkeypatch.setattr(consolidate, "_fetch", lambda *a, **k: SimpleNamespace(status=503, error="", headers={}, text=""))
    assert prepared.redirect(CTX, S, wp, pid2, item)["status"] == "waiting"
    monkeypatch.setattr(consolidate, "_fetch", lambda *a, **k: gone)
    monkeypatch.setattr(prepared, "live", lambda url: prepared.UNJUDGED)
    assert prepared.redirect(CTX, S, wp, pid2, item)["status"] == "waiting"
    monkeypatch.setattr(prepared, "live", lambda url: SimpleNamespace(canonical=T, noindex=False))
    red.listing = lambda: None
    assert prepared.redirect(CTX, S, wp, pid2, item)["status"] == "waiting"
    silent = SimpleNamespace(find=wp.find, last_write_receipt=None, helper=lambda: {})
    assert prepared.redirect(CTX, S, silent, pid2, item)["status"] == "waiting"
    assert prepared._read(S.domain, pid2) is None


def test_live_page_not_judged_keeps_the_approval_pending(monkeypatch, tmp_path):
    fake = LiveWP()
    _env(monkeypatch, tmp_path, fake)
    monkeypatch.setattr(prepared, "live", lambda url: prepared.UNJUDGED)
    assert prepared.apply(CTX, CFG, _approve(), str(DAY))["status"] == "waiting"
    assert fake.saves == []


class LiftWP:
    def __init__(self):
        self.field = ["noindex", "follow"]
        self.writes = []

    def find(self, url):
        return {"id": 5, "kind": "posts", "link": U, "raw": RAW}

    def helper(self):
        return {"version": prune.HELPER_MIN_VERSION, "seo_plugin": "rankmath", "features": frozenset({"robots"})}

    def helper_features(self):
        return frozenset({"robots"})


def _lift_env(monkeypatch, tmp_path, fake, served_after):
    _env(monkeypatch, tmp_path, fake)
    key = prune.ROBOTS_KEYS["rankmath"]
    state = {"page": SimpleNamespace(canonical=U, noindex=True, h1s=["Title"], x_robots="")}
    monkeypatch.setattr(prepared, "live", lambda url: state["page"])
    monkeypatch.setattr(execute, "lift_urls", lambda d: [{"url": U}])
    monkeypatch.setattr(prune, "records", lambda d: [])
    monkeypatch.setattr(prune, "_read_state", lambda wp, kind, pid: {"status": "publish", "link": U, "meta": {key: list(fake.field)}})

    def write(wp, kind, pid, k, value, url=None, expect_before=None):
        assert prune._same("rankmath", fake.field, expect_before["value"]), "expect check"
        fake.writes.append((list(value), sharedlocks.restoring_now()))
        fake.field = list(value)
        state["page"] = served_after
        return {"meta": {k: list(value)}}
    monkeypatch.setattr(prune, "_write_meta", write)
    item = {"url": U, "noindex_served": True, "seo_plugin_field": "noindex", "demand": {"clicks": 1}, "inlinks": 3,
            "set_by": "the SEO plugin's field"}
    path = "data/prepared/example.com/noindex-lift.json"
    store.write_json(store.path(*path.split("/")), {"updated": str(DAY), "proposals": [item]})
    return prepared.identify(S.domain, "noindex-lift", path, item), path, item


def test_lift_presend_refusal_waits_and_failed_recheck_reverts(monkeypatch, tmp_path):
    fake = LiftWP()
    still = SimpleNamespace(canonical=U, noindex=True, h1s=["Title"], x_robots="")
    pid, _, _ = _lift_env(monkeypatch, tmp_path, fake, still)
    real = prune._write_meta
    monkeypatch.setattr(prune, "_write_meta", lambda *a, **k: (_ for _ in ()).throw(wpmod.JournalPending("open send")))
    assert prepared.apply(CTX, CFG, pid, str(DAY))["status"] == "waiting"
    monkeypatch.setattr(prune, "_write_meta", real)
    out = prepared.apply(CTX, CFG, pid, str(DAY))
    assert out["status"] == "reverted", out
    assert fake.writes == [(["follow", "index"], False), (["noindex", "follow"], True)]


def test_lift_fingerprint_ignores_daily_research_fields(monkeypatch, tmp_path):
    fake = LiftWP()
    pid, path, item = _lift_env(monkeypatch, tmp_path, fake, None)
    later = {**item, "demand": {"clicks": 9}, "inlinks": 7, "set_by": "the SEO plugin's field (Rank Math)"}
    assert prepared.identify(S.domain, "noindex-lift", path, later) == pid
    assert prepared.identify(S.domain, "noindex-lift", path, {**item, "url": T}) != pid
    store.write_json(store.path(*path.split("/")), {"updated": str(DAY), "proposals": [later]})
    assert pid in prepared.catalog([S])


def test_corrupt_receipt_is_skipped_with_a_problem(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    bad = "p-" + "1" * 40
    p = store.data("prepared-applied", S.domain, bad + ".json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"id": "p-', encoding="utf-8")
    rows = prepared.receipts(S.domain)
    assert [r["status"] for r in rows] == ["unreadable"] and bad in rows[0]["detail"]
    assert prepared.lift_held(S.domain)[1]
    assert prepared.apply(CTX, CFG, bad, str(DAY))["status"] == "blocked"


def test_prune_never_renoindexes_an_owner_lift(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pid = "p-" + "2" * 40
    store.write_json(store.data("prepared-applied", S.domain, pid + ".json"),
                     {"id": pid, "site": S.domain, "kind": "noindex-lift", "url": U, "status": "verified", "detail": "", "date": str(DAY)})
    out, blockers, _ = prune.protection(S.domain, DAY)
    assert norm(U) in out and not blockers
    wp = SimpleNamespace(find=lambda url: pytest.fail("never reached"))
    rec = prune.noindex_one(SimpleNamespace(day=DAY), S, wp, "rankmath", {"url": U}, "prune")
    assert rec["result"] == "skipped" and "lifted" in rec["detail"]
    store.write_json(store.data("prepared-applied", S.domain, pid + ".json"),
                     {"id": pid, "site": S.domain, "kind": "noindex-lift", "url": U, "status": "not_sent", "detail": "", "date": str(DAY)})
    assert norm(U) not in prune.protection(S.domain, DAY)[0]


def norm(u):
    from aeo.config import norm_url
    return norm_url(u)


def test_wordpress_state_is_made_once_across_threads(monkeypatch):
    wp = wpmod.WordPress.__new__(wpmod.WordPress)       # a client built without its per-thread state
    real, made = threading.local, []

    def slow():
        time.sleep(0.02)
        made.append(1)
        return real()
    monkeypatch.setattr(wpmod.threading, "local", slow)
    go, got = threading.Barrier(8), []

    def grab():
        go.wait()
        got.append(wp._tls())
    ts = [threading.Thread(target=grab) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(made) == 1 and all(g is got[0] for g in got)


def test_write_reports_whether_the_request_was_sent(monkeypatch, tmp_path):
    from unittest.mock import MagicMock
    monkeypatch.setattr(store, "ROOT", tmp_path)
    wp = wpmod.WordPress(S.domain, session=MagicMock())
    wp._seen_map()[("posts", 5)] = (sharedlocks.revision("old body"), U)

    def refuse():
        raise wpmod.WriteConflict("changed since")
    with pytest.raises(wpmod.WriteConflict):
        wp._write("save", "posts", 5, sharedlocks.CONTENT, lambda: "x", url=U, pre=refuse)
    assert wp.last_write_sent is False and wp.last_write_receipt is None
    assert wp._write("save", "posts", 5, sharedlocks.CONTENT, lambda: "x", url=U, pre=lambda: None) == "x"
    assert wp.last_write_sent is True and wp.last_write_receipt["request_id"]


def _damage(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    p = journal._dir() / "2026-12-13-1-1.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"phase": "sent", "req": "abc", "domain": "example.com"}\n{"phase": "do', encoding="utf-8")
    return p


def test_damaged_journal_is_one_owner_row_naming_file_and_line(monkeypatch, tmp_path):
    p = _damage(tmp_path, monkeypatch)
    assert doctor.journal_dead_letters(DAY, S.domain) == 0
    doctor.journal_dead_letters(DAY, S.domain)
    rows = [r for r in store.actions() if r.get("status") != "done" and str(r.get("key", "")).startswith("journal damaged")]
    assert len(rows) == 1 and "data/journal/2026-12-13-1-1.jsonl:2" in rows[0]["action"]
    p.write_text('{"phase": "sent", "req": "abc", "domain": "example.com"}\n', encoding="utf-8")
    doctor.journal_dead_letters(DAY, S.domain)
    assert all(r["status"] == "done" for r in store.actions() if str(r.get("key", "")).startswith("journal damaged"))


def test_damaged_journal_reporters_carry_on_and_the_write_gate_holds(monkeypatch, tmp_path):
    from unittest.mock import MagicMock
    _damage(tmp_path, monkeypatch)
    rep = lockscheck.check(probe=False, today=DAY)
    assert rep["journal_damage"] and rep["verdict"] != "ready for enforce (the owner's switch)"
    assert consolidate.active_keepers(S.domain) == set()
    assert "unreadable" in demand.draft_one(SimpleNamespace(day=DAY), S, [], {})["skipped"]
    _, blockers, _ = prune.protection(S.domain, DAY)
    assert any("journal" in b for b in blockers)
    wp = wpmod.WordPress(S.domain, session=MagicMock())
    with pytest.raises(wpmod.JournalPending):               # the write gate still fails closed
        wp._journal_gate("save", S.domain, 5, {"req": "x"})


def test_damaged_journal_holds_seo_auto_candidates(monkeypatch, tmp_path):
    _damage(tmp_path, monkeypatch)
    cands, stats = seo_auto.candidates(S, DAY, ["seo_description"], {"seo_description": ("missing",)})
    assert cands == [] and "journal" in stats["held"]
