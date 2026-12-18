"""v27 C38.E: a triage review of a page the open pages:trust_noindex row already lists is info (same decision asked
there). 2026-12-18: micegoneguide #345 (/review-methodology/) beside #360; replay 63 -> 62 owner-visible rows."""
from __future__ import annotations

from types import SimpleNamespace

from aeo import routing, store
from aeo.config import Site

SITE = Site(domain="micegoneguide.com", name="M")
A, B = "https://micegoneguide.com/review-methodology/", "https://micegoneguide.com/safety-disclaimer-micegoneguide/"


def _rows():
    triage = [{"id": i, "site": SITE.domain, "source": "triage:suppressed-historical", "status": "open", "link": u,
               "action": f"review {u[25:]} (suppressed-historical): review indexability conflict", "key": f"triage-{u}"}
              for i, u in ((345, A), (346, B))]
    trust = {"id": 360, "site": SITE.domain, "source": "pages:trust_noindex", "status": "open", "urls": [A],
             "action": "Decide whether 1 trust page(s) should be indexed", "key": "trust-noindex-micegoneguide.com"}
    return triage, trust


def test_a_triage_review_of_a_page_the_trust_row_lists_is_info(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (a, b), trust = _rows()
    store.save_actions([a, b, trust])
    sx = SimpleNamespace(site=SITE)
    ex, why = routing.route(a, sx)
    assert ex == "info" and "#360" in why
    assert routing.route(b, sx)[0] == "owner"          # not listed there: still the owner's


def test_without_an_open_trust_row_the_triage_review_stays_the_owners(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (a, b), trust = _rows()
    store.save_actions([a, b, {**trust, "status": "done"}])
    assert routing.route(a, SimpleNamespace(site=SITE))[0] == "owner"
