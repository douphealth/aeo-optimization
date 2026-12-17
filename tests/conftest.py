"""Shared test guards: the cross-engine coordinator never reads the network in tests, and no run's Coord leaks
from one test into the next."""
import pytest

from aeo import coord


@pytest.fixture(autouse=True)
def _offline_coord(monkeypatch):
    monkeypatch.setattr(coord, "http_get", lambda url: (0, ""))
    monkeypatch.setattr(coord, "_RUN", None)
    yield


@pytest.fixture(autouse=True)
def _no_owner_inbox(monkeypatch):
    """The owner inbox writes to GitHub only inside Actions: tests never run as if they were there unless they say so,
    and no held DM or posted slot carries over between tests."""
    from aeo import notify
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    notify.INBOX.clear()
    notify.INBOX_POSTED.clear()
    yield
    notify.INBOX.clear()
    notify.INBOX_POSTED.clear()


@pytest.fixture(autouse=True)
def _no_ai_keys(monkeypatch):
    """Drafting and the AI-answer tracker see no provider unless a test sets one: a key in the developer's own
    environment must never route a test's drafting call to a real provider."""
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
              "AEO_AI_KEY"):
        monkeypatch.delenv(k, raising=False)
    yield


@pytest.fixture(autouse=True)
def _ai_setting_reset():
    """The run-wide no-AI switch (llm.set_off, set from sites.yaml ai.provider by every Ctx) never carries over."""
    from aeo import llm
    llm.set_off(False)
    llm.set_custom(None)
    yield
    llm.set_off(False)
    llm.set_custom(None)


# ---------------- no network, ever ----------------
# CLAUDE.md: tests never touch the network. A fetch a test forgot to stub used to reach the real host on CI (where
# example.com answers 404) and pass offline, so the result depended on the machine. Any connection or name lookup
# to a non-loopback host now fails at once, the way an unreachable host does, on every machine.
import socket as _socket

_real_connect = _socket.socket.connect
_real_getaddrinfo = _socket.getaddrinfo
_LOCAL = ("127.0.0.1", "::1", "localhost")


def _host(address):
    return address[0] if isinstance(address, tuple) else address


def _guarded_connect(self, address):
    if _host(address) not in _LOCAL and not isinstance(address, (str, bytes)):
        raise OSError("network disabled in tests")
    return _real_connect(self, address)


def _guarded_getaddrinfo(host, *a, **kw):
    if host not in _LOCAL and host is not None:
        raise _socket.gaierror("network disabled in tests")
    return _real_getaddrinfo(host, *a, **kw)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    monkeypatch.setattr(_socket.socket, "connect", _guarded_connect)
    monkeypatch.setattr(_socket, "getaddrinfo", _guarded_getaddrinfo)
    monkeypatch.setattr(_socket, "create_connection",
                        lambda address, *a, **kw: (_ for _ in ()).throw(OSError("network disabled in tests"))
                        if _host(address) not in _LOCAL else _real_create(address, *a, **kw))
    yield


_real_create = _socket.create_connection


@pytest.fixture(autouse=True)
def _no_shared_lock_store(monkeypatch, tmp_path_factory):
    """v20 (C29.A/D): no test takes part in the real shared write lock (a lock store in the developer's environment
    is ignored), and the write journal goes to a temporary folder, never the repository's data/journal."""
    from aeo import journal, sharedlocks
    for k in ("AEO_LOCKS_URL", "AEO_LOCKS_TOKEN", "ACE_LOCKS_URL", "ACE_LOCKS_TOKEN", "AEO_SHARED_LOCKS",
              "AEO_LOCKS_MAX_WRITES"):
        monkeypatch.delenv(k, raising=False)
    # All integration/unit requests use a disposable in-process test authority, never the owner's GitHub branch.
    production_authority = sharedlocks.authority_problem
    fixture_store = tmp_path_factory.mktemp("locks")
    monkeypatch.setenv("AEO_LOCKS_URL", fixture_store.as_uri())
    monkeypatch.setenv("AEO_SHARED_LOCKS", "enforce")

    def test_authority():
        if sharedlocks.mode() == "enforce" and sharedlocks.settings()[0].startswith("file://"):
            return ""
        return production_authority()

    monkeypatch.setattr(sharedlocks, "authority_problem", test_authority)
    from aeo import limits
    fixture_read = sharedlocks.FileCAS.read

    def provisioned_fixture_read(self, key):
        value, version = fixture_read(self, key)
        if key.startswith("aeo-write-quota/") and value is None:
            # Offline fixtures start with a registered schema. The production reader never auto-provisions.
            self.write(key, {"schema": limits.QUOTA_SCHEMA, "reservations": []}, version)
            return fixture_read(self, key)
        return value, version

    monkeypatch.setattr(sharedlocks.FileCAS, "read", provisioned_fixture_read)
    sharedlocks._locker[:] = [None, None]
    sharedlocks.EVENTS.clear()
    sharedlocks._count["writes"] = 0
    jdir = tmp_path_factory.mktemp("journal")
    monkeypatch.setattr(journal, "_dir", lambda: jdir)
    yield
    sharedlocks._locker[:] = [None, None]


@pytest.fixture(autouse=True)
def _holdout_off(monkeypatch):
    """v25 (C36.F): the seeded 20% holdout would make a fixture's link target or Tier A page unwritable at random;
    tests run without it unless they switch it on (experiment.HOLDOUT_SHARE)."""
    from aeo import experiment
    monkeypatch.setattr(experiment, "HOLDOUT_SHARE", 0.0)
    experiment.forget(sources=True)
    yield
    experiment.forget(sources=True)
