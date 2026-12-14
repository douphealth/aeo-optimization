"""Review-2 repros for the PR #33 fixes. Each asserts the safe behaviour and fails on pr33."""
from types import SimpleNamespace

from aeo import journal, prepared, store
from aeo.modules import consolidate, prune

from tests.test_v23_review import (CFG, CTX, DAY, NEW, RAW, S, T, U, FakeRedirects, LiftWP, LiveWP, _approve, _env,
                                   _lift_env, _pages)


def test_crashed_sending_receipt_whose_request_landed_is_never_resent(monkeypatch, tmp_path):
    """A run killed after WordPress saved (journal sent+done) but before finish(): the receipt stays "sending" with no
    request id. The owner then puts the old content back by hand. settle() must not call that "no request was sent"."""
    fake = LiveWP()
    _env(monkeypatch, tmp_path, fake)
    _pages(monkeypatch, fake)
    monkeypatch.setattr(journal, "run_id", lambda: "earlier-run")
    pid = _approve()
    prepared.begin(CTX, S, pid, "one-h1", {"url": U}, RAW, NEW, fake.post)      # crash: no finish, no request id
    journal.record("save", S.domain, "sent", req="r1", kind="posts", post_id=5, url=U)
    journal.record("save", S.domain, "done", req="r1", kind="posts", post_id=5, url=U)
    monkeypatch.setattr(journal, "run_id", lambda: "this-run")
    fake.post["raw"] = RAW            # the owner restored the H1 by hand after the engine's save landed
    out = prepared.apply(CTX, CFG, pid, str(DAY))
    assert fake.saves == [], (out, "the approved change was sent a second time over the owner's restore")
    assert prepared._read(S.domain, pid)["status"] != prepared.NOT_SENT


def test_redirect_recheck_wall_or_5xx_is_unjudged_never_undone(monkeypatch, tmp_path):
    """C34.D: a re-check the runner could not judge stays unverified. consolidate.old_live calls a plain 429/503
    (no challenge markers) a definitive failure, so prepared.redirect removes the owner-approved redirect at once."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    red = FakeRedirects()
    wp = SimpleNamespace(find=lambda url: {"id": 9, "kind": "posts", "link": T}, last_write_receipt=None)
    calls = []

    def fetch(url, follow=True):
        calls.append(url)
        status = 404 if len(calls) == 1 else 429          # source check: 404; re-check right after: rate-limited
        return SimpleNamespace(status=status, error="", headers={}, text="Too many requests", final_url=url, url=url)
    monkeypatch.setattr(consolidate, "_fetch", fetch)
    monkeypatch.setattr(prepared, "live", lambda url: SimpleNamespace(canonical=T, noindex=False))
    monkeypatch.setattr(consolidate, "redirect_tool", lambda w: (red, ""))
    out = prepared.redirect(CTX, S, wp, "p-" + "9" * 40, {"url": U, "to": T})
    assert out["status"] == "unverified", out
    assert red.map and not red.removed, (out, red.map)


def test_lift_field_unreadable_after_write_is_never_undone(monkeypatch, tmp_path):
    """C34.D "never undone on no evidence": the write's answer does not echo the field and the read-back fails once
    (_state -> None); lift() undoes the landed lift anyway (held != "after")."""
    fake = LiftWP()
    pid, _, _ = _lift_env(monkeypatch, tmp_path, fake, SimpleNamespace(canonical=U, noindex=False, h1s=["Title"], x_robots=""))
    key = prune.ROBOTS_KEYS["rankmath"]
    env_write = prune._write_meta

    def write(*a, **k):
        env_write(*a, **k)
        return {"id": 5}                                   # 200 answer without the meta echo
    monkeypatch.setattr(prune, "_write_meta", write)
    n = {"reads": 0}

    def read_state(wp, kind, pid_):
        n["reads"] += 1
        if n["reads"] == 2:                               # the read-back right after the write: transient 502
            raise RuntimeError("502 Bad Gateway")
        return {"status": "publish", "link": U, "meta": {key: list(fake.field)}}
    monkeypatch.setattr(prune, "_read_state", read_state)
    out = prepared.apply(CTX, CFG, pid, str(DAY))
    assert len(fake.writes) == 1, (out, fake.writes)
    assert out["status"] in ("unverified", "verified"), out


def test_new_lift_approval_after_a_terminal_receipt_is_not_swallowed(monkeypatch, tmp_path):
    """The narrowed lift fingerprint makes the id hash(domain, path, url): the first lift's receipt (here: WordPress
    refused it once, nothing changed) answers every later approval of a later proposal for that URL with
    "never sent again", while the dashboard keeps offering the same approval_id."""
    fake = LiftWP()
    pid, path, item = _lift_env(monkeypatch, tmp_path, fake, SimpleNamespace(canonical=U, noindex=False, h1s=["Title"], x_robots=""))
    store.write_json(store.data("prepared-applied", S.domain, pid + ".json"),
                     {"id": pid, "site": S.domain, "kind": "noindex-lift", "url": U, "status": "failed",
                      "detail": "WordPress refused the field write (HTTP 403); nothing changed", "date": "2026-10-01"})
    assert prepared.attach({"site": S.domain, "kind": "noindex-lift", "path": path, "items": [item]})["items"][0]["approval_id"] == pid
    out = prepared.apply(CTX, CFG, pid, str(DAY))     # a fresh approval of today's proposal
    assert "never sent again" not in out["detail"], out


# ---------------------------------------------------------------------------------------------------------------------
# Review 2 nits and edges: each fails on 15baf84.
import pytest

from aeo import wp as wpmod
from aeo.modules import doctor
from tests.test_v23_review import H


def test_terminal_receipt_retry_keeps_prune_protection_and_never_for_maybe_live(monkeypatch, tmp_path):
    fake = LiftWP()
    pid, _, _ = _lift_env(monkeypatch, tmp_path, fake, SimpleNamespace(canonical=U, noindex=False, h1s=["Title"], x_robots=""))
    base = {"id": pid, "site": S.domain, "kind": "noindex-lift", "url": U, "detail": "earlier", "date": "2026-12-10",
            "updated_at": "2026-12-10T08:00:00Z"}
    store.write_json(store.data("prepared-applied", S.domain, pid + ".json"), {**base, "status": "superseded"})
    out = prepared.apply(CTX, CFG, pid, "2026-12-14T09:00:00Z")      # superseded may be live: never retried
    assert "never sent again" in out["detail"] and fake.writes == []
    store.write_json(store.data("prepared-applied", S.domain, pid + ".json"), {**base, "status": "rolled_back"})
    out = prepared.apply(CTX, CFG, pid, "2026-12-09T09:00:00Z")      # an approval older than the receipt
    assert out["status"] == "rolled_back" and fake.writes == []
    out = prepared.apply(CTX, CFG, pid, "2026-12-14T09:00:00Z")      # a later approval: a new attempt
    assert out["status"] == "verified", out
    assert [r["status"] for r in prepared.archived(S.domain)] == ["rolled_back"]
    held, _ = prepared.lift_held(S.domain)
    assert held                                                        # prune still never re-noindexes it


def test_backup_without_receipt_is_replaced_but_unreadable_receipt_blocks(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pid = "p-" + "3" * 40
    store.write_json(store.path("backups", S.domain, pid + ".json"), {"url": U})       # crash before the receipt
    rec = prepared.begin(CTX, S, pid, "one-h1", H, RAW, NEW, {"id": 5, "kind": "posts"})
    assert rec["status"] == "sending" and rec["begun_at"]
    prepared._path(S.domain, pid).write_text("{", encoding="utf-8")
    with pytest.raises(ValueError):
        prepared.begin(CTX, S, pid, "one-h1", H, RAW, NEW, {"id": 5, "kind": "posts"})


def test_transient_read_before_the_write_waits(monkeypatch, tmp_path):
    fake = LiveWP()
    _env(monkeypatch, tmp_path, fake)
    _pages(monkeypatch, fake)
    pid = _approve()

    def down(url):
        raise wpmod.requests.ConnectionError("reset")
    fake.find = down
    assert prepared.apply(CTX, CFG, pid, str(DAY))["status"] == "waiting"
    lift = LiftWP()
    lpid, _, _ = _lift_env(monkeypatch, tmp_path, lift, None)

    def bad_gateway(*a, **k):
        raise wpmod.requests.HTTPError("502 Bad Gateway")
    monkeypatch.setattr(prune, "_read_state", bad_gateway)
    assert prepared.apply(CTX, CFG, lpid, str(DAY))["status"] == "waiting" and lift.writes == []
    assert prepared._read(S.domain, lpid) is None


def test_owner_revert_waiting_expires_after_seven_days(monkeypatch, tmp_path):
    fake = LiveWP()
    fake.post["raw"] = NEW
    _env(monkeypatch, tmp_path, fake)
    pid = "p-" + "4" * 40
    prepared.begin(CTX, S, pid, "one-h1", H, RAW, NEW, fake.post)
    prepared.finish(S, prepared._read(S.domain, pid), "verified", "ok")
    fake.save = lambda *a, **k: (_ for _ in ()).throw(wpmod.LockDeferred("held"))
    assert prepared.apply(CTX, CFG, pid, "2026-12-10", "revert")["status"] == "waiting"
    out = prepared.apply(CTX, CFG, pid, "2026-12-01", "revert")
    assert out["status"] == "expired" and "ask again" in out["detail"]
    assert prepared._read(S.domain, pid)["status"] == "verified"


@pytest.mark.parametrize("lines, site", [
    ('{"phase": "sent", "req": "a", "domain": "example.com"}\n', "example.com"),
    ('{"phase": "sent", "req": "a", "domain": "example.com"}\n{"phase": "sent", "req": "b", "domain": "other.com"}\n', ""),
])
def test_journal_damage_row_is_filed_under_its_site_or_portfolio(monkeypatch, tmp_path, lines, site):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    p = journal._dir() / "2026-12-13-1-1.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(lines + '{"phase": "do', encoding="utf-8")
    doctor.journal_dead_letters(DAY)
    rows = [r for r in store.actions() if str(r.get("key", "")).startswith("journal damaged")]
    assert [r["site"] for r in rows] == [site]


def test_unreadable_receipt_is_one_owner_row_naming_the_file(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pid = "p-" + "5" * 40
    p = store.data("prepared-applied", S.domain, pid + ".json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{", encoding="utf-8")
    assert prepared.unreadable_rows(DAY, [S]) == 1
    prepared.unreadable_rows(DAY, [S])
    rows = [r for r in store.actions() if r.get("key") == f"prepared receipt unreadable {pid}"]
    assert len(rows) == 1 and pid + ".json" in rows[0]["action"] and rows[0]["site"] == S.domain
    p.unlink()
    prepared.unreadable_rows(DAY, [S])
    assert all(r["status"] == "done" for r in store.actions() if r.get("key") == f"prepared receipt unreadable {pid}")
