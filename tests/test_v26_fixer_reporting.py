"""v26 (C37.F): what a full-budget day reports. On 2026-12-18 efficientgptprompts (planned 45) and plantastichaven
(planned 25) were said to wait for the budget until 12-22 / 12-19, though every job was internal_links held by other
writers' re-dating (churn over: 92% and 23%), and links_to_noindexed was absent on the 6 sites with no free slot."""
from __future__ import annotations

from types import SimpleNamespace

from aeo import churn, journal, pagestate
from aeo.modules import fixer
from test_fixer_v12_speed import AMZ, SITE, Clock, FakeWP, _ctx, _post, _setup_run


def test_a_full_budget_day_counts_only_jobs_a_slot_would_free_and_reports_links_to_noindexed(tmp_path, monkeypatch):
    clock = Clock()
    posts = [_post(i, f"p{i}", f'<p>Pick <a href="{AMZ}&amp;n={i}">this</a>.</p>') for i in (1, 2, 3)]
    wp = FakeWP(posts, features={"keep_modified"}, clock=clock)
    cached = {p["id"]: {**p, "links": [{"href": "https://example.com/hidden/"}]} for p in posts}
    monkeypatch.setattr(fixer.wpcorpus, "sync", lambda *a, **k: SimpleNamespace(
        posts=cached, stats={"mode": "incremental", "read": 0}))
    _setup_run(tmp_path, monkeypatch, wp, clock, 3)
    jobs = [{"fix": "internal_links", "url": f"https://example.com/p{i}/", "target": "https://example.com/t/"} for i in (1, 2, 3)]
    jobs.append({"fix": "affiliate_rel", "url": "https://example.com/p1/"})
    monkeypatch.setattr(fixer, "plan", lambda ctx, site, allowed, notes=None: list(jobs))
    monkeypatch.setattr(churn, "defer", lambda domain, day, kind, *a, **k:
                        "other writers re-dated 45 of 49 posts in 7 days" if kind == "internal_links" else "")
    pagestate.record("example.com", "https://example.com/hidden/", {"day": "2026-12-09", "state": "noindex", "by": "meta"})
    for n in range(3):
        journal.record("save", "example.com", "sent", required=True, url=f"https://example.com/x{n}/", req=f"{n:012x}",
                       op_id=f"op{n}", kind="posts", post_id=100 + n)
    out = fixer.run(_ctx(("affiliate_rel", "internal_links")), SITE, apply=True)
    assert out["planned"] == 1 and out["write_budget_full"]["planned"] == 1     # origin/main: 4
    assert out["held"] == {"churn": 3}
    assert out["links_to_noindexed"]["links"] == 3 and out["links_to_noindexed"]["pages"] == 1
    assert pagestate._read("example.com")["links_to_noindexed"]["sources"] == 3


def test_a_site_level_link_row_is_info_while_churn_defers_the_kind(tmp_path, monkeypatch):
    """efficientgptprompts' links-plan row (no URLs) stayed P1 "auto" on 2026-12-18 while churn (92%) made the fixer
    skip every internal_links job: C36.F says no row is auto that the writer always refuses."""
    from aeo import routing, store
    monkeypatch.setattr(store, "ROOT", tmp_path)
    from datetime import date
    sx = SimpleNamespace(site=SITE, cfg=None, day=date(2026, 12, 18), hold=False,
                         auto={"internal_links"}, fixer_ready=True, runs={})
    row = {"source": "links", "key": "links-plan", "site": SITE.domain,
           "action": "add internal links to 12 pages that need them (plan: data/links/example.com.json)"}
    monkeypatch.setattr(churn, "defer", lambda domain, day, kind, *a, **k: "")
    assert routing.route(row, sx)[0] == "auto"
    monkeypatch.setattr(churn, "defer", lambda domain, day, kind, *a, **k:
                        "other writers re-dated 454 of 493 posts in 7 days (92%)" if kind == "internal_links" else "")
    ex, why = routing.route(row, sx)
    assert ex == "info" and "re-dated 454 of 493" in why


def test_no_seo_bid_while_seo_auto_waits_or_only_held_reasons_remain(tmp_path, monkeypatch):
    """micegoneguide's budget (2026-12-18) granted a seo_title slot (value 70.92) that seo-auto could not use: "missing
    Yoast or Rank Math (the helper reports SEO plugin: none)"."""
    from datetime import date
    from aeo import allocation, store
    from aeo.config import Config
    from aeo.modules import refresh, seo_auto, tier_a
    monkeypatch.setattr(store, "ROOT", tmp_path)
    ctx = SimpleNamespace(cfg=Config(sites=[SITE], auto_fix=["seo_title"]), day=date(2026, 12, 18), log=lambda *a: None)
    monkeypatch.setattr(fixer, "plan", lambda *a, **k: [])
    monkeypatch.setattr(tier_a, "enabled", lambda ctx, site: False)
    monkeypatch.setattr(refresh, "load", lambda domain: [])
    monkeypatch.setattr(allocation, "writable", lambda *a, **k: "")
    monkeypatch.setattr(seo_auto, "enabled_kinds", lambda ctx, site: ["seo_title"])
    reasons = {"r": ("truncated", "ctr")}
    monkeypatch.setattr(seo_auto, "kind_reasons", lambda cfg, k: reasons["r"])
    asked = []
    monkeypatch.setattr(seo_auto, "candidates", lambda site, day, kinds, rs, *a, **k: asked.append(rs) or (
        [{"url": "https://example.com/a/", "reasons": {"seo_title": list(rs["seo_title"])}}], {}))
    hold = {"on": False}
    monkeypatch.setattr(refresh, "hold", lambda day, domain=None: (hold["on"], "December 2026 core update"))
    bids, _ = allocation.gather(ctx, SITE)
    assert [b["kind"] for b in bids] == ["seo_title"]
    hold["on"] = True                                     # an update hold: only the hold-safe reasons bid
    allocation.gather(ctx, SITE)
    assert asked[-1] == {"seo_title": ("truncated",)}
    reasons["r"] = ("ctr",)
    assert allocation.gather(ctx, SITE)[0] == []
    hold["on"], reasons["r"] = False, ("truncated",)
    store.write_json(store.data("seo_auto", f"{SITE.domain}.json"),
                     {"day": "2026-12-18", "waiting": "missing Yoast or Rank Math (the helper reports SEO plugin: none)"})
    assert allocation.gather(ctx, SITE)[0] == []            # origin/main: the seo_title bid takes a slot
    # v26 review: a stored "waiting" older than WAITING_DAYS says nothing of today: the bid comes back
    store.write_json(store.data("seo_auto", f"{SITE.domain}.json"),
                     {"day": "2026-12-01", "waiting": "missing Yoast or Rank Math (the helper reports SEO plugin: none)"})
    assert [b["kind"] for b in allocation.gather(ctx, SITE)[0]] == ["seo_title"]


def test_stale_search_console_data_holds_seo_bids_like_seo_auto(tmp_path, monkeypatch):
    """v26 review: seo_auto.run gets doctor.stale_for(gsc) and then keeps only HOLD_SAFE reasons; allocation.gather bid
    every reason, so a CTR-only title took a slot seo-auto would refuse."""
    from datetime import date
    from aeo import allocation, store
    from aeo.config import Config
    from aeo.modules import doctor, refresh, seo_auto, tier_a
    monkeypatch.setattr(store, "ROOT", tmp_path)
    ctx = SimpleNamespace(cfg=Config(sites=[SITE], auto_fix=["seo_title"]), day=date(2026, 12, 18), log=lambda *a: None)
    monkeypatch.setattr(fixer, "plan", lambda *a, **k: [])
    monkeypatch.setattr(tier_a, "enabled", lambda ctx, site: False)
    monkeypatch.setattr(refresh, "load", lambda domain: [])
    monkeypatch.setattr(refresh, "hold", lambda day, domain=None: (False, ""))
    monkeypatch.setattr(allocation, "writable", lambda *a, **k: "")
    monkeypatch.setattr(seo_auto, "enabled_kinds", lambda ctx, site: ["seo_title"])
    monkeypatch.setattr(seo_auto, "kind_reasons", lambda cfg, k: ("ctr",))
    monkeypatch.setattr(seo_auto, "candidates", lambda site, day, kinds, rs, *a, **k: (
        [{"url": "https://example.com/a/", "reasons": {"seo_title": list(rs["seo_title"])}}], {}))
    assert [b["kind"] for b in allocation.gather(ctx, SITE)[0]] == ["seo_title"]
    store.write_json(store.data("connections.json"), {"freshness": {SITE.domain: {"gsc": {"end": "2026-12-01"}}}})
    assert doctor.stale_for(SITE.domain, doctor.WRITE_SOURCES["seo-auto"], ctx.day)
    assert allocation.gather(ctx, SITE)[0] == []
