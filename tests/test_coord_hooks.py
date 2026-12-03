"""The coordination hooks: a sibling engine's recent action holds this engine's duplicate; no run, no checks."""
from datetime import date

from aeo import coord
from aeo.config import Site
from aeo.modules import fixer

DAY = date(2026, 12, 3)


def _site():
    fields = Site.__dataclass_fields__
    kw = {"domain": "example.com"}
    for name in ("url", "homepage", "home"):
        if name in fields:
            kw[name] = "https://example.com/"
    return Site(**kw)


class FakeCoord:
    def __init__(self, edited=()):
        self.edited = set(edited)

    def post_recently_edited(self, domain, ref, days=3, today=None, include_self=False):
        if ref in self.edited:
            return coord.Decision(False, "amazon-optimization saved this post on 2026-12-02", "douphealth/amazon-optimization", "2026-12-02")
        return coord.Decision(True, "no engine saved this post in the last 3 days")


def test_no_run_means_no_hold(monkeypatch):
    assert coord.active() is None
    assert fixer._sibling_hold(_site(), "https://example.com/a/", DAY) == ""


def test_sibling_edit_holds_the_fix(monkeypatch):
    monkeypatch.setattr(coord, "_RUN", FakeCoord({"https://example.com/a/"}))
    held = fixer._sibling_hold(_site(), "https://example.com/a/", DAY)
    assert "amazon-optimization saved this post" in held and "later run" in held
    assert fixer._sibling_hold(_site(), "https://example.com/b/", DAY) == ""


def test_offline_fetch_makes_siblings_unknown_not_held():
    c = coord.reset(today=DAY, log=lambda *_: None)
    d = c.should_submit("example.com", "https://example.com/a/", "bing", changed="2026-12-01", today=DAY)
    assert d.go is True                 # unreadable siblings never block, they are named as unknown
    assert c.inspect_room("example.com", DAY).left > 0
