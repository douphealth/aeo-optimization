"""v21 (C30.H): "what works" treats a sibling engine's save like any other change: the unit is mixed for the span and
the page is never a control."""
from datetime import date

from aeo import store
from aeo.config import Site
from aeo.modules import impact

S = Site(domain="a.com", name="A", brand_names=["A"])


def test_sibling_saves_are_changes_in_what_works(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(impact, "sibling_edits", lambda d: {"a.com/x": [("2026-11-10", "douphealth/amazon-optimization")],
                                                            "a.com/ctrl": [("2026-11-12", "douphealth/index-engine")]})
    measured = [{"type": "fix:internal_links", "url": "https://a.com/x/", "date": "2026-11-09"}]
    units, touched = impact.kind_units(measured, S)
    assert [u["key"] for u in units] == ["a.com/x"]
    assert (date(2026, 11, 10), "sibling:douphealth/amazon-optimization") in touched["a.com/x"]
    assert touched["a.com/ctrl"] == [(date(2026, 11, 12), "sibling:douphealth/index-engine")]
    u = units[0]
    span0, span1 = date(2026, 10, 1), date(2026, 12, 6)
    assert any(span0 <= d <= span1 and k != u["kind"] for d, k in touched[u["key"]]), "the unit reads as mixed"


def test_unreadable_siblings_are_unknown_and_what_works_judges_nothing(tmp_path, monkeypatch):
    """v21 review: coordination not running or unreadable is "unknown", never "no sibling saves"."""
    from types import SimpleNamespace
    from aeo import coord
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(coord, "_RUN", None)
    assert impact.sibling_edits("a.com") == impact.SIBLINGS_UNKNOWN

    class Broken:
        def sibling_edits(self, domain):
            raise OSError("sibling file unreadable")
    monkeypatch.setattr(coord, "_RUN", Broken())
    assert impact.sibling_edits("a.com") == impact.SIBLINGS_UNKNOWN
    ctx = SimpleNamespace(day=date(2026, 12, 12))
    measured = [{"type": "fix:internal_links", "url": "https://a.com/x/", "date": "2026-10-01"}]
    works = impact.what_works(ctx, S, measured)
    assert works["internal_links"]["verdict"] == "not judged" and works["internal_links"]["units"] == 1
    assert all(r["verdict"] == "not judged" for r in works.values())
