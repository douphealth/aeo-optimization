"""Shared test guards: the cross-engine coordinator never reads the network in tests, and no run's Coord leaks
from one test into the next."""
import pytest

from aeo import coord


@pytest.fixture(autouse=True)
def _offline_coord(monkeypatch):
    monkeypatch.setattr(coord, "http_get", lambda url: (0, ""))
    monkeypatch.setattr(coord, "_RUN", None)
    yield
