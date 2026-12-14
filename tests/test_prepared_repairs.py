from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

from aeo import prepared, store
from aeo.config import Site

S = Site(domain="example.com")
U = "https://example.com/p/"
H = {"url": U, "keep": "Title", "demote": [{"h1": "Details", "in_post_content": True}]}
P = "data/prepared/example.com/one-h1-1.json"


def test_exact_proposal_fingerprint_and_conservative_heading_edit():
    pid = prepared.identify(S.domain, "one-h1", P, H)
    assert prepared.ID.fullmatch(pid)
    assert prepared.identify(S.domain, "one-h1", P, {**H, "keep": "Different"}) != pid
    assert prepared.identify(S.domain, "one-h1", P, {**H, "url": "https://other.example/p/"}) is None
    raw = '<p>Copy</p><h1 id="d">Details</h1><p>More</p>'
    assert prepared.demote(raw, H, ["Title", "Details"]) == raw.replace("<h1", "<h2").replace("</h1>", "</h2>")
    assert prepared.demote(raw, H, ["Different", "Details"]) is None
    assert prepared.demote("<!-- wp:heading -->" + raw, H, ["Title", "Details"]) is None


def test_catalog_is_current_and_receipts_prevent_repeat(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    doc = {"updated": "2026-12-14", "patches": [H]}
    store.write_json(store.path(*P.split("/")), doc)
    pid = prepared.identify(S.domain, "one-h1", P, H)
    assert pid in prepared.catalog([S])
    store.write_json(store.path(*P.split("/")), {**doc, "patches": [{**H, "keep": "New"}]})
    assert pid not in prepared.catalog([S])
    ctx = SimpleNamespace(day=date(2026, 12, 14))
    cfg = SimpleNamespace(sites=[S])
    assert prepared.apply(ctx, cfg, pid, "2026-12-14")["status"] == "blocked"
    prepared.begin(ctx, S, pid, "one-h1", H, "old", "new", {"id": 5, "kind": "posts"})
    # v23 review: an open outcome that cannot be settled now (no login here) keeps a fresh approval pending; it is
    # never sent again, and an expired approval reports the receipt as it stands
    assert prepared.apply(ctx, cfg, pid, "2026-12-14")["status"] == "waiting"
    assert prepared.apply(ctx, cfg, pid, "2026-12-01")["status"] == "sending"
    assert prepared.apply(ctx, cfg, pid, "2026-12-14", "revert")["status"] == "waiting"
    assert prepared._read(S.domain, pid)["status"] == "sending"


def test_redirect_refuses_live_source_before_any_mutation(monkeypatch):
    item = {"url": U, "to": "https://example.com/new/"}
    monkeypatch.setattr(prepared.consolidate, "_fetch", lambda *a, **k: SimpleNamespace(status=200, error="", headers={}, text=""))
    wp = Mock()
    assert prepared.redirect(None, S, wp, "p-" + "0"*40, item)["status"] == "blocked"
    wp.find.assert_not_called()


def test_noindex_approval_requires_supported_explicit_field():
    item = {"url": U, "noindex_served": True, "seo_plugin_field": "noindex"}
    assert prepared.identify(S.domain, "noindex-lift", P, item)
    assert not prepared.identify(S.domain, "noindex-lift", P, {**item, "seo_plugin_field": "not readable"})
    assert not prepared.identify(S.domain, "noindex-lift", P, {**item, "noindex_served": False})
