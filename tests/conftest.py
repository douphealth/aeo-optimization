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
