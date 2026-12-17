"""Verification of the v25 review fixes: repros of defects the fixes introduced. Each test states the behaviour
CLAUDE.md / C36 asks for and fails on v25 (d9eea50). No network."""
from __future__ import annotations

import csv
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import allocation, experiment, pagestate, store
from aeo.config import Site
from aeo.http import Fetched
from aeo.modules import fixer

DAY = date(2026, 12, 17)
D = "example.com"
SITE = Site(domain=D, name="Example", wordpress=True)


def _ctx(auto_fix):
    from aeo.config import Config
    return SimpleNamespace(cfg=Config(sites=[SITE], auto_fix=list(auto_fix), non_substantive_daily_cap=50), day=DAY,
                           log=lambda *a: None, owner="owner")


class _SD:
    def __init__(self, values):
        self.values = values

    def page_value(self, url):
        return self.values.get(url, 0.0)


@pytest.fixture(autouse=True)
def _fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    experiment.forget(sources=True)
    yield
    pagestate.reset_run()
    experiment.forget(sources=True)


# (a) RESERVE_404 with one free slot (the common case under 3/24h, 8/7d): no 404 known, the fixer's compliance fix
# is refused all day by its own step's reserve; the fixer ends before anything else may use the slot.
def test_the_404_reserve_never_starves_the_fixer_on_a_one_slot_day(monkeypatch):
    from aeo import searchdata
    from aeo.modules import seo_auto, tier_a
    monkeypatch.setattr(fixer, "plan", lambda ctx, site, allowed, notes=None: [
        {"fix": "affiliate_rel", "url": "https://example.com/a/"}])
    monkeypatch.setattr(fixer, "redirect_findings", lambda site: ({}, [], ""))      # no broken link known yet
    monkeypatch.setattr(tier_a, "enabled", lambda ctx, site: False)
    monkeypatch.setattr(seo_auto, "enabled_kinds", lambda ctx, site: [])
    monkeypatch.setattr(searchdata, "load", lambda d: _SD({"https://example.com/a/": 10.0}))
    ctx = _ctx(["internal_404", "affiliate_rel"])
    allocation.plan(ctx, SITE, {"free": 1}, log=lambda *a: None)
    # the link pass found no broken link: the slot must be usable by the fixer's other planned work
    assert allocation.why_not(D, "affiliate_rel", DAY, free_now=1) == ""


# (b)/(e) "Google's verdict never decides a save": writable() is the gate writers ask before check_before_save, and it
# calls pagestate.blocked() without live_only, so Google's 20-day-old noindex refuses the save and the probe never runs.
def test_googles_verdict_alone_never_refuses_a_write_at_the_shared_gate():
    from aeo import searchdata
    url = "https://example.com/lifted/"
    p = searchdata.folder(D) / "gsc_index.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["url", "indexing_state", "last_crawl"])
        w.writeheader()
        w.writerow({"url": url, "indexing_state": "BLOCKED_BY_META_TAG", "last_crawl": str(DAY - timedelta(days=20))})
    assert allocation.writable(D, "content_tier_a", url, DAY, claims=True) == ""


# (c) probes no longer follow: a 301 that only canonicalises the address (trailing slash, http->https, www) is the
# same page and must not block (classify compares exact_key/norm_url only on followed answers).
@pytest.mark.parametrize("asked,location", [
    ("https://example.com/post", "https://example.com/post/"),
    ("http://example.com/post/", "https://example.com/post/"),
    ("https://www.example.com/post/", "https://example.com/post/"),
])
def test_a_canonicalising_301_never_blocks_a_save(monkeypatch, asked, location):
    monkeypatch.setattr(fixer, "fetch_as", lambda u, ua, **kw: Fetched(url=u, status=301, final_url=u,
                                                                       headers={"Location": location}))
    assert pagestate.check_before_save(D, asked, DAY) == ""


# (c) seo_auto's own look follows redirects and is classified and recorded as today's evidence: a 302 to a login page
# becomes a "redirect" with no hop, which blocks every writer on the page for PROBE_DAYS ("a temporary redirect
# never blocks").
def test_seo_autos_look_never_records_a_temporary_redirect_as_a_move(monkeypatch):
    from aeo.modules import seo_auto
    url = "https://example.com/post/"

    def transport(u, ua, **kw):
        if kw.get("follow", True):
            return Fetched(url=u, status=200, final_url="https://example.com/login/", text="<p>login</p>")
        return Fetched(url=u, status=302, final_url=u, headers={"Location": "https://example.com/login/"})
    monkeypatch.setattr(seo_auto, "fetch_as", transport)
    live = seo_auto._look(url)
    st = pagestate.classify(url, live, DAY)          # what seo_auto.run does with its look when applying
    pagestate.record(D, url, st)
    assert pagestate.blocked(D, url, DAY) == ""


# (d) an engine link pointed at a page (now recorded on the target) blocks that page's claim removal and its missing
# description for 28 days through one-kind-per-page: CLAUDE.md says those never wait.
def test_a_link_target_still_takes_a_claim_removal_and_a_missing_description():
    url = "https://example.com/target/"
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": str(DAY - timedelta(days=1)), "url": "https://example.com/source/", "target": url,
         "fix": "internal_links", "result": "live", "post_id": 7}])
    assert allocation.writable(D, "content_tier_a", url, DAY, claims=True) == ""
    assert allocation.writable(D, "seo_description", url, DAY, reasons=("missing",)) == ""


# (d) a Tier A page with claims AND a summary passes writable(claims=True), so the answer-first summary is written on a
# held-out page (and during churn): the holdout covers answer-first summaries.
def test_a_claim_removal_never_carries_a_summary_onto_a_held_out_page(monkeypatch):
    from aeo import control, wp as wpmod
    from aeo.modules import refresh as R, tier_a
    monkeypatch.setattr(experiment, "HOLDOUT_SHARE", 1.0)
    url = "https://example.com/claims/"
    monkeypatch.setattr(control, "settings", lambda: {"paused": []})
    monkeypatch.setattr(tier_a, "candidates", lambda site, day, sel=None, posts=None: [
        {"url": url, "title": "What is X?", "h1": "What is X?", "question": "", "claims": 2, "summary": True,
         "ymyl": False, "ymyl_term": ""}])

    class WP:
        def __init__(self, d):
            pass

        def helper_features(self):
            return frozenset({"keep_modified"})

        def find(self, u):
            return {"id": 1, "link": u}
    monkeypatch.setattr(wpmod, "WordPress", WP)
    monkeypatch.setattr(wpmod, "auth_for", lambda d: "x")
    monkeypatch.setattr(tier_a, "reconcile", lambda *a: 0)
    monkeypatch.setattr(tier_a, "history", lambda d: [])
    monkeypatch.setattr(tier_a, "extractive", lambda ctx: True)
    monkeypatch.setattr(tier_a, "page_queries", lambda d, top=5: {})
    monkeypatch.setattr(tier_a, "daily_cap", lambda cfg: 5)
    monkeypatch.setattr(tier_a, "_topic", lambda wp, post, cand: {})
    for name, fn in (("ai_used", lambda ctx: 0), ("ai_share", lambda ctx: 0), ("drafts_per_day", lambda cfg: 2),
                     ("drafted_today", lambda doc, day: 0), ("load", lambda d: {}), ("ai_time_left", lambda: True)):
        monkeypatch.setattr(R, name, fn)
    monkeypatch.setattr(fixer, "own_edits", lambda site, day, rows: {})
    monkeypatch.setattr(fixer, "_sibling_hold", lambda *a, **k: "")
    monkeypatch.setattr(fixer, "_own_hold", lambda *a, **k: "")
    monkeypatch.setattr(fixer, "moved_today", lambda site, day: 0)
    monkeypatch.setattr(allocation, "gate", lambda *a, **k: "")
    monkeypatch.setattr(pagestate, "check_before_save", lambda *a, **k: "")
    seen = {}

    class Stop(Exception):
        pass

    def plan_page(ctx, site, cand, post, summary_ok=True, owner_room=True):
        seen.update(summary=cand.get("summary"), summary_ok=summary_ok)
        raise Stop
    monkeypatch.setattr(tier_a, "plan_page", plan_page)
    ctx = SimpleNamespace(**_ctx(["content_tier_a"]).__dict__, drafter=SimpleNamespace(available=False))
    with pytest.raises(Stop):
        tier_a.run(ctx, SITE, apply=True)
    assert not (seen["summary"] and seen["summary_ok"]), seen
