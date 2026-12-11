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
