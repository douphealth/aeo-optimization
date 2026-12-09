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
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    yield


@pytest.fixture(autouse=True)
def _ai_setting_reset():
    """The run-wide no-AI switch (llm.set_off, set from sites.yaml ai.provider by every Ctx) never carries over."""
    from aeo import llm
    llm.set_off(False)
    yield
    llm.set_off(False)
