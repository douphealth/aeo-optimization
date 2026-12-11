"""v19 review repros (c0fb77f..6a85a6d): each test asserts the contract (C28.A-D); all failed on 6a85a6d."""
from __future__ import annotations

import socket
from datetime import date, timedelta

import pytest

from aeo import store
from aeo.modules import fixer
from test_v19 import D, P, SITE, LINKED, PLAIN, page, home, _xctx, _title_html  # noqa: F401


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("network blocked in review repro")
    monkeypatch.setattr(socket.socket, "connect", boom)


class WP:
    """Logged-in WordPress stand-in: the post's rendered content still holds the engine link."""
    def rendered(self, kind, pid):
        return LINKED


# ---- A: a fetch that ends on another address must never confirm live (walled branch bypasses it) ----

def test_recheck_stored_redirect_to_walled_page_is_never_live(home, monkeypatch):
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-12-05", "url": f"{P}/a/", "target": f"{P}/t/", "fix": "internal_links", "result": "saved",
         "detail": "x", "post_id": 7}])
    # /a/ now 301s to /b/ (merged / redirected), and /b/ answers 429 to the runner
    monkeypatch.setattr(fixer, "fetch_as", lambda *a, **k: page(status=429, text="slow down", final=f"{P}/b/"))
    fixer.recheck_stored(SITE, date(2026, 12, 11), wp=WP())
    rec = store.read_json(store.data("fixes", f"{D}.json"), [])[0]
    assert rec["result"] != "live", rec          # C28.A: never live when another address answered


def test_same_run_recheck_redirect_to_walled_page_is_never_live(home, monkeypatch):
    monkeypatch.setattr(fixer, "RECHECK_AFTER", 0)
    rec = {"date": "2026-12-11", "url": f"{P}/a/", "target": f"{P}/t/", "fix": "internal_links", "result": "saved",
           "detail": "x", "post_id": 7}
    monkeypatch.setattr(fixer, "fetch_as", lambda *a, **k: page(status=403, text="denied", final=f"{P}/b/"))
    fixer.recheck([rec], first_save=0.0, wp=WP())
    assert rec["result"] != "live", rec


# ---- D: a row naming one page under two spellings is re-prepared every day, forever ----

def test_row_with_norm_duplicate_urls_reaches_full_coverage(home, monkeypatch):
    from aeo import execution
    from aeo.modules import execute
    monkeypatch.setattr(execute, "fetch", lambda url, *a, **k: _title_html(url))
    urls = [f"{P}/p{i}/" for i in range(21)] + [f"{P}/p0"]          # p0 twice: with and without the slash
    row = store.add_action(D, "shorten the title on 21 new/updated page(s), e.g. /p0/", "publish-to-index", "owner",
                           when=date(2026, 12, 1), urls=urls, link=urls[0])[0]
    store.update_action(row["id"], handler="prepare.seo_title", execution="AUTO_PREPARE")
    runs = []
    for k in range(6):
        out = execute.run(_xctx(date(2026, 12, 10) + timedelta(days=k)), SITE)
        rec = execution.results(D)[str(row["id"])]
        runs.append((out["handlers"].get("prepare.seo_title", 0), rec["covered"], rec["of"]))
    # once every distinct page is covered the row must rest until RESULT_TTL_DAYS
    assert runs[-1][0] == 0, runs


# ---- C: the standup counts the owner's undo as a shipped fix now that unlink records end "live" ----

def test_standup_does_not_count_an_unlink_as_an_aeo_fix_live(home):
    from aeo.modules import standup
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-12-10", "url": f"{P}/a/", "target": f"{P}/t/", "fix": "unlink", "result": "live",
         "detail": "removed 1 engine link(s), text kept; gone from the live page", "post_id": 7}])
    lines = standup._yesterday_lines(SITE, date(2026, 12, 10), date(2026, 12, 10), [], "owner")
    assert not any("AEO fixes live" in l for l in lines), lines


# ---- B: with 25 new unconfirmed saves a day, never-rechecked saves starve (they were all served before v19) ----

def test_never_rechecked_saves_do_not_starve(home, monkeypatch):
    monkeypatch.setattr(fixer, "fetch_as", lambda *a, **k: page(text=PLAIN))   # the change never shows
    p = store.data("fixes", f"{D}.json")
    store.write_json(p, [])
    start = date(2026, 12, 1)
    for k in range(5):
        day = start + timedelta(days=k)
        hist = store.read_json(p, [])
        hist += [{"date": str(day - timedelta(days=1)), "url": f"{P}/d{k}-{i}/", "target": f"{P}/t/",
                  "fix": "internal_links", "result": "saved", "detail": "x"} for i in range(25)]
        store.write_json(p, hist)
        fixer.recheck_stored(SITE, day)
    hist = store.read_json(p, [])
    never = [r["url"] for r in hist if not r.get("rechecked") and r["date"] < str(start + timedelta(days=3))]
    assert not never, f"{len(never)} saves from the first days never got their first re-check"


def test_a_challenge_detour_still_confirms_from_wordpress(home, monkeypatch):
    """Guard (C25.7): a wall's own redirect (a /cdn-cgi/ challenge path) is not another page, so WordPress's copy decides."""
    monkeypatch.setattr(fixer, "RECHECK_AFTER", 0)
    rec = {"date": "2026-12-11", "url": f"{P}/a/", "target": f"{P}/t/", "fix": "internal_links", "result": "saved",
           "detail": "x", "post_id": 7}
    monkeypatch.setattr(fixer, "fetch_as", lambda *a, **k: page(status=403, text="denied",
                                                                final=f"{P}/cdn-cgi/challenge-platform/h/b"))
    fixer.recheck([rec], first_save=0.0, wp=WP())
    assert rec["result"] == "live" and rec.get("verified_by") and "served_elsewhere" not in rec, rec
