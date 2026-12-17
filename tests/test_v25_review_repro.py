"""Adversarial review of v25 (C36): repro tests. Each test states the behaviour the contract or CLAUDE.md asks for and
fails on v25. No network."""
from __future__ import annotations

import csv
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo.config import norm_url
from aeo import allocation, churn, experiment, pagestate, store
from aeo.config import Site
from aeo.http import Fetched
from aeo.modules import fixer, impact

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


def _bids(monkeypatch, tier_a_url):
    """One planned fixer job (affiliate_rel on /a/) and one Tier A candidate worth more."""
    from aeo import searchdata
    from aeo.modules import seo_auto, tier_a
    monkeypatch.setattr(fixer, "plan", lambda ctx, site, allowed, notes=None: [
        {"fix": "affiliate_rel", "url": "https://example.com/a/"}])
    monkeypatch.setattr(fixer, "redirect_findings", lambda site: ({}, [], ""))
    monkeypatch.setattr(tier_a, "enabled", lambda ctx, site: True)
    monkeypatch.setattr(tier_a, "candidates", lambda site, day: [{"url": tier_a_url}])
    monkeypatch.setattr(seo_auto, "enabled_kinds", lambda ctx, site: [])
    monkeypatch.setattr(searchdata, "load", lambda d: _SD({tier_a_url: 100.0, "https://example.com/a/": 10.0}))


# ---------------- 1. stale bids hold the day's slots (C36.B) ----------------

def test_a_held_out_tier_a_page_never_holds_a_slot_the_fixer_could_use(tmp_path, monkeypatch):
    """gather() bids pages the writer will refuse (holdout, churn, update hold, pagestate, one-kind-per-page). The bid
    wins the slot at the fixer's start, the fixer gets step_room 0, Tier A then refuses the page and releases: the
    slot is unused all day, and the same bid wins again tomorrow (the holdout is permanent)."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(experiment, "HOLDOUT_SHARE", 1.0)          # every page in every holdout: the page is held out
    _bids(monkeypatch, "https://example.com/held/")
    assert experiment.holdout_reason(D, "content_tier_a", "https://example.com/held/")
    doc = allocation.plan(_ctx(("affiliate_rel", "content_tier_a")), SITE, {"free": 1, "code": "", "frees_on": None})
    assert allocation.step_room(D, "fix", DAY, 1) == 1, doc["quota"]


def test_a_churn_deferred_kind_never_holds_a_slot(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    _bids(monkeypatch, "https://example.com/b/")
    store.write_json(churn.path(D), {"day": str(DAY), "total": 10, "by_others": 5, "share": 0.5, "over": True,
                                     "window_days": 7})
    assert churn.defer(D, DAY, "content_tier_a")                   # Tier A will not write today
    doc = allocation.plan(_ctx(("affiliate_rel", "content_tier_a")), SITE, {"free": 1, "code": "", "frees_on": None})
    assert allocation.step_room(D, "fix", DAY, 1) == 1, doc["quota"]


# ---------------- 3. pagestate: norm_url merges ?lang= copies (CLAUDE.md: never duplicates) ----------------

def test_a_redirecting_lang_copy_never_blocks_the_main_page(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    pagestate.record(D, "https://example.com/page/?lang=fr", {"day": str(DAY), "state": "redirect", "status": 200,
                                                             "final": "https://example.com/fr/page/"})
    assert pagestate.blocked(D, "https://example.com/page/", DAY) == ""


def test_a_noindexed_lang_copy_in_url_inspection_never_blocks_the_main_page(tmp_path, monkeypatch):
    from aeo import searchdata
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    p = searchdata.folder(D) / "gsc_index.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["url", "indexing_state", "last_crawl"])
        w.writeheader()
        w.writerow({"url": "https://example.com/page/?lang=fr", "indexing_state": "BLOCKED_BY_META_TAG",
                    "last_crawl": str(DAY - timedelta(days=3))})
    assert pagestate.blocked(D, "https://example.com/page/", DAY) == ""


# ---------------- 6. trust pages (C36.D) ----------------

@pytest.mark.parametrize("path", ["/what-to-know-about-mice/", "/food-safety-tips/", "/contact-lenses-guide/",
                                  "/how-to-write-an-author-bio/", "/garden-terms-explained/"])
def test_an_article_is_not_a_trust_page(path):
    assert not pagestate.is_trust("https://example.com" + path)


def _trust_site(tmp_path, monkeypatch, answer):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    store.write_json(store.data("audit", f"{D}.json"), {"https://example.com/about-us/": {"url": "https://example.com/about-us/"}})
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua, **kw: answer(url))


def test_a_trust_row_the_owner_dismissed_is_not_raised_again_the_next_day(tmp_path, monkeypatch):
    _trust_site(tmp_path, monkeypatch, lambda url: Fetched(url=url, status=200, final_url=url,
                                                           headers={"X-Robots-Tag": "noindex"}, text=""))
    pagestate.trust_check(SimpleNamespace(day=DAY, owner="owner"), SITE)
    row = next(r for r in store.open_actions(D) if r["source"] == pagestate.TRUST_SOURCE)
    store.close_action(row["id"], DAY, evidence="dismissed by owner via dashboard")   # the owner: keep them noindexed
    pagestate.reset_run()
    pagestate.trust_check(SimpleNamespace(day=DAY + timedelta(days=1), owner="owner"), SITE)
    assert not [r for r in store.open_actions(D) if r["source"] == pagestate.TRUST_SOURCE]


def test_a_trust_row_closes_once_no_listed_page_is_noindexed(tmp_path, monkeypatch):
    state = {"gone": False}
    _trust_site(tmp_path, monkeypatch, lambda url: Fetched(url=url, status=404, final_url=url, text="") if state["gone"]
                else Fetched(url=url, status=200, final_url=url, headers={"X-Robots-Tag": "noindex"}, text=""))
    pagestate.trust_check(SimpleNamespace(day=DAY, owner="owner"), SITE)
    assert [r for r in store.open_actions(D) if r["source"] == pagestate.TRUST_SOURCE]
    state["gone"] = True                                   # the page was deleted: nothing is noindexed any more
    pagestate.reset_run()
    pagestate.trust_check(SimpleNamespace(day=DAY + timedelta(days=8), owner="owner"), SITE)
    assert not [r for r in store.open_actions(D) if r["source"] == pagestate.TRUST_SOURCE]


# ---------------- 5. one kind per page: the internal link's unit is its target (C36.F) ----------------

def test_a_page_an_engine_link_was_pointed_at_takes_no_other_kind_for_28_days(tmp_path, monkeypatch):
    """impact.kind_units measures internal_links on the target (and marks a Tier A unit there mixed); engine_saves keys
    the save by its source, so other_kind never sees the target and Tier A writes it the next day."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    experiment.forget()
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": str(DAY), "url": "https://example.com/source/", "target": "https://example.com/target/",
         "fix": "internal_links", "result": "live", "post_id": 7}])
    assert experiment.other_kind(D, "https://example.com/source/", "content_tier_a", DAY + timedelta(days=1))
    assert experiment.guard(D, "content_tier_a", "https://example.com/target/", DAY + timedelta(days=1))


# ---------------- 4. update holds vs C24.E (missing / cut-off titles run during a hold) ----------------

def test_a_missing_title_still_passes_the_gate_during_an_update_hold(tmp_path, monkeypatch):
    """seo_auto keeps HOLD_SAFE reasons ("missing", "truncated") for seo_title during a hold (C24.E); churn.defer puts
    seo_title in HOLD_DEFERRABLE whatever the reason, so allocation.gate stops every title during the hold."""
    from aeo.modules import updates
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, domain=None, skip=None: (True, "December core update"))
    from aeo.modules.seo_auto import HOLD_SAFE
    assert "missing" in HOLD_SAFE
    assert churn.defer(D, DAY, "seo_title") == ""


# ---------------- 5. impact: rollout edits stay out of verdicts (CLAUDE.md) ----------------

def test_rollout_edits_never_feed_a_verdict_after_the_hold(monkeypatch):
    """CLAUDE.md: "impact leaves rollout edits out". v25 measures units whose span overlaps a Google update on Bing
    (bing_only) and, once the hold ends, pick_primary can take bing_clicks: a "hurts" verdict (the switch-off input)
    then rests entirely on rollout edits."""
    site = Site(domain=D, name="Ex")
    kind = "internal_links"
    start = date(2026, 9, 7)
    u = lambda i: f"https://example.com/p{i}/"
    treated = [u(i) for i in range(24)]
    controls = [u(i) for i in range(100, 160)]
    units = [{"kind": kind, "url": x, "key": x, "date": start + timedelta(days=7 * (n % 4))} for n, x in enumerate(treated)]
    weeks = {start + timedelta(days=7 * k) for k in range(-12, 16)}
    series = {x: {w: [10.0, 100.0] for w in weeks} for x in controls}
    for n, x in enumerate(treated):           # clicks halve from the unit's first post week
        series[x] = {w: [5.0 if w >= impact._windows(units[n]["date"])["post"][0] else 10.0, 100.0] for w in weeks}
    monkeypatch.setattr(impact, "sibling_edits", lambda d: {})
    monkeypatch.setattr(impact, "kind_units", lambda m, s, sib=None: (units, {}))
    monkeypatch.setattr(impact, "search_weeks", lambda d: ({}, set()))
    monkeypatch.setattr(impact, "bing_weeks", lambda d: (series, weeks))
    monkeypatch.setattr(impact, "ai_weeks", lambda s: {})
    monkeypatch.setattr(impact.updates, "overlaps", lambda a, b: [{"name": "core"}])     # every span overlaps a rollout
    monkeypatch.setattr(impact.updates, "evaluation_hold", lambda day, domain=None, skip=None: (False, ""))   # hold over
    row = impact.what_works(SimpleNamespace(day=date(2027, 3, 1)), site, [])[kind]
    assert row["verdict"] not in ("hurts", "helps"), (row["verdict"], row.get("primary"), row.get("why"))


# ---------------- 1. verification re-checks of past writes are never skipped ----------------

def test_a_recovery_reinspection_after_a_noindex_lift_is_not_dropped_on_googles_old_verdict(tmp_path, monkeypatch):
    """recovery.reinspect_urls queues a fresh URL Inspection 7/14/28 days after a repair went live (C32.C): for a lifted
    noindex that inspection is the verification. refresh_index now drops it whenever Google's previous verdict (the one
    the repair fixed, crawled within 28 days) is still the newest stored evidence: only canaries are exempt."""
    from aeo import recovery, searchdata
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    url = "https://example.com/lifted/"
    p = searchdata.folder(D) / "gsc_index.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=searchdata.INDEX_FIELDS)
        w.writeheader()
        w.writerow({"url": url, "inspected": str(DAY - timedelta(days=9)), "verdict": "FAIL",
                    "indexing_state": "BLOCKED_BY_META_TAG", "last_crawl": str(DAY - timedelta(days=10))})
    monkeypatch.setattr(searchdata, "gsc_property", lambda sess, site: "sc-domain:example.com")
    monkeypatch.setattr(recovery, "reinspect_urls", lambda d: [url])      # the lift went live 7 days ago
    from aeo.modules import indexation
    monkeypatch.setattr(indexation, "canary_urls", lambda d, t: [])
    asked = []
    monkeypatch.setattr(searchdata, "inspect_urls", lambda sess, prop, todo, today, log=print, **kw: asked.extend(todo) or [])
    searchdata.refresh_index(SITE, object(), DAY, log=lambda *a: None)
    assert url in asked


def test_googles_old_noindex_verdict_never_stands_in_for_a_live_look_before_a_save(tmp_path, monkeypatch):
    """CLAUDE.md: Google's fetch is "verified by Google's fetch on <last_crawl>", never live, and today's look overrules
    an older one. check_before_save returns blocked() first, so a Google verdict up to 28 days old blocks the save
    without the one capped GET that would show the noindex was lifted since."""
    from aeo import searchdata
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    url = "https://example.com/lifted/"
    p = searchdata.folder(D) / "gsc_index.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["url", "indexing_state", "last_crawl"])
        w.writeheader()
        w.writerow({"url": url, "indexing_state": "BLOCKED_BY_META_TAG", "last_crawl": str(DAY - timedelta(days=20))})
    seen = []
    monkeypatch.setattr(fixer, "fetch_as", lambda u, ua, **kw: seen.append(u) or Fetched(url=u, status=200, final_url=u,
                                                                                            text="<p>indexable</p>"))
    assert pagestate.check_before_save(D, url, DAY) == ""


# ---------------- C24 / C26.A: no permanent AUTO row the writer always refuses ----------------

def test_a_missing_description_row_on_a_held_out_page_is_not_routed_auto(monkeypatch):
    """routing.seo_takes asks seo_auto.candidates, which knows nothing of the v25 gates; seo_auto.run then refuses a
    held-out page for good (experiment.guard). The row stays "auto" for ever and nobody does it.
    Coordinator decision (binding, 2026-12-17): the holdout never covers a missing description, so that row is
    written and stays "auto"; a rewrite of a written description on a held-out page is what the writer refuses, and
    seo_takes must leave it out (no AUTO row the writer always refuses)."""
    from aeo import routing
    from aeo.modules import seo_auto
    monkeypatch.setattr(experiment, "HOLDOUT_SHARE", 1.0)
    url = "https://example.com/no-description/"
    got = {"reasons": ["missing"]}
    monkeypatch.setattr(seo_auto, "candidates", lambda site, day, kinds, reasons, why=None: (
        [{"url": url, "reasons": {"seo_description": list(got["reasons"])}}], {}))
    monkeypatch.setattr(seo_auto, "kind_reasons", lambda cfg, kind: ("missing", "ctr"))
    sx = SimpleNamespace(site=SITE, cfg=None, day=DAY, hold=False, auto={"seo_description"}, fixer_ready=True, runs={})
    row = {"source": "publish-to-index", "action": f"add a meta description to {url}", "link": url}
    assert not experiment.guard(D, "seo_description", url, DAY, reasons=("missing",))   # the writer writes it
    assert routing.route(row, sx)[0] == "auto"
    got["reasons"] = ["ctr"]                                       # a rewrite: held out, never written
    sx2 = SimpleNamespace(**{k: v for k, v in sx.__dict__.items() if not k.startswith("_")})
    assert experiment.guard(D, "seo_description", url, DAY, reasons=("ctr",))
    assert norm_url(url) not in routing.seo_takes(sx2, "seo_description")
