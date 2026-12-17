"""v24: the production default (no lock secrets, AEO_SHARED_LOCKS unset = observe) must still save. The shared-fence
gate (aeo/sharedlocks.authority_problem) refused every write outside enforce, so every fixer save, Tier A edit,
seo_auto field, prune robots field and even the engine's own rollback was refused in observe mode, against the
documented observe contract (lock, log, never block). Enforce stays fail-closed without the ACE authority."""
from datetime import datetime, timedelta, timezone

import pytest

from aeo import journal, limits, sharedlocks as sl, store, wp as wpmod
from test_v20_locks import FakeWP

DOMAIN = "gearuptofit.com"
REAL_AUTHORITY = sl.authority_problem      # captured at import, before conftest swaps in its test authority


@pytest.fixture
def production_env(tmp_path, monkeypatch):
    """The workflow's environment with the lock secrets and the AEO_SHARED_LOCKS variable not set."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    for k in ("AEO_LOCKS_URL", "AEO_LOCKS_TOKEN", "ACE_LOCKS_URL", "ACE_LOCKS_TOKEN", "AEO_SHARED_LOCKS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(sl, "authority_problem", REAL_AUTHORITY)
    sl._locker[:] = [None, None]
    assert sl.mode() == "observe" and not sl.active()
    return tmp_path


def test_observe_default_sends_saves_fields_status_and_helper_writes(production_env):
    fake = FakeWP(None)
    c = wpmod.WordPress(DOMAIN, session=fake)
    c.get("posts", 5)
    assert c.save("posts", 5, "new", keep_modified=True) == "new"
    assert c.set_seo_meta("posts", 5, description="A page sentence.")
    assert c.set_status("posts", 5, "draft") == "draft"
    assert len(fake.posts) == 3 and fake.raw == "new" and fake.status == "draft"
    sent = [r for r in journal.entries(DOMAIN) if r["phase"] == "sent"]
    assert len(sent) == 3 and all(r["lock_mode"] == "observe" for r in sent)


def test_observe_default_lets_the_engines_rollback_through(production_env):
    fake = FakeWP(None)
    c = wpmod.WordPress(DOMAIN, session=fake)
    c.get("posts", 5)
    c.save("posts", 5, "engine edit")
    c.get("posts", 5)
    with sl.restoring():
        assert c.save("posts", 5, "old") == "old"
    assert fake.raw == "old"


def test_observe_keeps_the_owners_local_ceilings_and_evidence_holds(production_env, monkeypatch):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    monkeypatch.setattr(limits, "_now", lambda: now + timedelta(seconds=5))
    fake = FakeWP(None)
    c = wpmod.WordPress(DOMAIN, session=fake)
    with pytest.raises(wpmod.SafetyHold) as held:          # no authenticated before-copy: nothing sent
        c.save("posts", 5, "no copy read")
    assert held.value.code == "copy_missing"          # the target itself was proven from WordPress's own link
    for n in range(limits.SITE_REQUESTS_24H):
        c.set_seo_meta("posts", 5, description=f"Sentence {n}.")
    with pytest.raises(wpmod.SafetyHold) as held:
        c.set_seo_meta("posts", 5, description="One too many.")
    assert held.value.code == "site_24h" and len(fake.posts) == limits.SITE_REQUESTS_24H


@pytest.mark.parametrize("url,token", [("", ""), ("github://example/not-ace@locks", "tok"),
                                       (sl.ACE_AUTHORITY, "")])
def test_enforce_without_the_confirmed_ace_authority_still_refuses(production_env, monkeypatch, url, token):
    monkeypatch.setenv("AEO_SHARED_LOCKS", "enforce")
    if url:
        monkeypatch.setenv("AEO_LOCKS_URL", url)
    if token:
        monkeypatch.setenv("AEO_LOCKS_TOKEN", token)
    fake = FakeWP(None)
    c = wpmod.WordPress(DOMAIN, session=fake)
    c.get("posts", 5)
    with pytest.raises(wpmod.LockRefused, match="analysis only"):
        c.save("posts", 5, "never")
    with sl.restoring(), pytest.raises(wpmod.LockRefused, match="analysis only"):
        c.save("posts", 5, "never either")
    assert fake.posts == []
