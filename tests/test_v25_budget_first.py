"""v25 (C36.A/B): the site's free write slots are known before any read for a write, and the few slots go to the most
valuable writes across steps, not to whatever the chain runs first. No network: every request is faked."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from aeo import allocation, journal, limits, store
from aeo.http import Fetched
from aeo.modules import fixer
from test_fixer_v12_speed import AMZ, DAY, SITE, Clock, FakeWP, _ctx, _post, _setup_run

NOW = datetime.now(timezone.utc).replace(microsecond=0)     # the journal's own file window is the real clock's


def _sent(n, start, step=timedelta(hours=1), domain="example.com"):
    """n "sent" journal lines for the site, the first at `start` (written as the journal writes them)."""
    import json
    for i in range(n):
        at = start + i * step
        p = journal._dir() / f"{at.date()}-test.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        row = {"at": at.isoformat(timespec="seconds").replace("+00:00", "Z"), "run": "test", "op": "save",
               "domain": domain, "phase": "sent", "url": f"https://{domain}/x{i}/", "req": f"{i:012x}",
               "op_id": f"op{i}", "kind": "posts", "post_id": 100 + i}
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")


def test_free_slots_names_the_binding_ceiling_and_the_day_a_slot_frees(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(limits, "_now", lambda: NOW)
    assert limits.free_slots("example.com") == {"free": 3, "code": "", "frees_at": None, "frees_on": None}
    _sent(8, NOW - timedelta(days=6))          # 8 in the week, the first 6 days ago, none in the last 24 h
    got = limits.free_slots("example.com")
    assert got["free"] == 0 and got["code"] == "site_7d"
    assert got["frees_on"] == str((NOW + timedelta(days=1)).date())     # the oldest of the 8 leaves the window then
    assert limits.free_slots("other.com")["free"] == 3


def test_free_slots_counts_the_24h_ceiling_and_the_owner_daily_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(limits, "_now", lambda: NOW)
    _sent(2, NOW - timedelta(hours=5))
    assert limits.free_slots("example.com")["free"] == 1
    store.write_json(limits.path(), {"example.com": {"limit": 2, "exclude": []}})
    got = limits.free_slots("example.com")
    assert got["free"] == 0 and got["code"] == "owner_policy" and got["frees_on"] == str((NOW + timedelta(days=1)).date())


def test_a_site_with_no_free_slot_reads_nothing_for_writes_and_still_rechecks_earlier_saves(tmp_path, monkeypatch):
    clock = Clock()
    posts = [_post(i, f"p{i}", f'<p>Pick <a href="{AMZ}&amp;n={i}">this</a>.</p>') for i in (1, 2, 3)]
    wp = FakeWP(posts, features={"keep_modified"}, clock=clock)
    synced = []
    from types import SimpleNamespace
    monkeypatch.setattr(fixer.wpcorpus, "sync", lambda *a, **k: synced.append(1) or SimpleNamespace(
        posts={p["id"]: p for p in posts}, stats={"mode": "incremental", "read": 0}))
    _setup_run(tmp_path, monkeypatch, wp, clock, 3)
    earlier = {"date": "2026-12-08", "url": "https://example.com/p1/", "fix": "affiliate_rel", "result": "saved",
               "post_id": 1, "links": 1, "detail": "saved"}
    store.write_json(store.data("fixes", "example.com.json"), [earlier])
    for n in range(3):
        journal.record("save", "example.com", "sent", required=True, url=f"https://example.com/x{n}/", req=f"{n:012x}",
                       op_id=f"op{n}", kind="posts", post_id=100 + n)
    out = fixer.run(_ctx(("affiliate_rel", "internal_404")), SITE, apply=True)
    assert synced == [1] and wp.gets == [] and wp.saved == []       # the incremental sync only, no read to plan, no save
    assert out["write_budget_full"]["code"] == "site_24h" and out["write_budget_full"]["frees_on"]
    assert "links_checked" not in out and out["corpus"]["mode"] == "incremental"   # the link pass never ran
    assert out["rechecked"]["rechecked"] == 1                          # the earlier save was looked at again
    assert out["churn"]["total"] == 3                                  # the synced listing feeds the churn measure


def test_with_one_free_slot_only_one_post_is_planned_and_read(tmp_path, monkeypatch):
    clock = Clock()
    posts = [_post(i, f"p{i}", f'<p>Pick <a href="{AMZ}&amp;n={i}">this</a>.</p>') for i in (1, 2, 3)]
    wp = FakeWP(posts, features={"keep_modified"}, clock=clock)
    _setup_run(tmp_path, monkeypatch, wp, clock, 3)
    for n in range(2):
        journal.record("save", "example.com", "sent", required=True, url=f"https://example.com/x{n}/", req=f"{n:012x}",
                       op_id=f"op{n}", kind="posts", post_id=100 + n)
    out = fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)
    assert len(wp.gets) <= 2 and len(wp.saved) == 1                    # origin/main read and planned all three
    assert [r["result"] for r in out["log"]].count("deferred") == 2
    assert out["timing"]["plan_reads"] <= 1


def test_bids_rank_broken_paths_and_value_over_chain_order():
    bids = [{"kind": "internal_redirect", "url": "https://e.com/a/", "value": 50.0},
            {"kind": "content_tier_a", "url": "https://e.com/b/", "value": 40.0},
            {"kind": "internal_404", "url": "https://e.com/c/", "value": 0.0},
            {"kind": "seo_description", "url": "https://e.com/b/", "value": 40.0},
            {"kind": "internal_links", "url": "https://e.com/d/", "value": 1.0}]
    ranked, quota = allocation.grant(bids, 3)
    assert [b["kind"] for b in ranked if b["granted"]] == ["internal_404", "content_tier_a", "internal_redirect"]
    # 40 x medium (0.6) = 24 beats 50 x low (0.35) = 17.5; one slot per page: b's description gets none
    assert quota == {"internal_404": 1, "content_tier_a": 1, "internal_redirect": 1}


def test_a_later_step_keeps_its_slots_until_it_runs_and_takes_what_the_fixer_left(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(allocation.path("example.com"), {"day": str(DAY), "free": 3, "quota": {"content_tier_a": 2,
                                                                                            "internal_redirect": 1},
                                                      "used": {}, "done": []})
    assert allocation.take("example.com", "internal_redirect", DAY, free_now=3) == ""
    assert "held for higher-value writes" in allocation.take("example.com", "internal_links", DAY, free_now=2)
    assert allocation.step_room("example.com", "fix", DAY, 2) == 0
    allocation.release("example.com", "refresh", DAY)             # Tier A ran and left its quota
    assert allocation.take("example.com", "internal_links", DAY, free_now=2) == ""
    # prune bids nothing: it only takes slots nobody holds
    store.write_json(allocation.path("example.com"), {"day": str(DAY), "free": 1, "quota": {"seo_description": 1},
                                                      "used": {}, "done": []})
    assert allocation.why_not("example.com", "prune_noindex", DAY, free_now=1)
    assert allocation.why_not("example.com", "seo_description", DAY, free_now=1) == ""


def test_the_fixer_plans_nothing_when_the_days_slots_are_held_for_higher_value_writes(tmp_path, monkeypatch):
    clock = Clock()
    posts = [_post(i, f"p{i}", f'<p>Pick <a href="{AMZ}&amp;n={i}">this</a>.</p>') for i in (1, 2, 3)]
    wp = FakeWP(posts, features={"keep_modified"}, clock=clock)
    _setup_run(tmp_path, monkeypatch, wp, clock, 3)
    store.write_json(allocation.path("example.com"), {"day": str(DAY), "free": 3, "quota": {"content_tier_a": 3},
                                                      "used": {}, "done": []})
    out = fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)
    assert wp.saved == [] and wp.gets == []
    assert out["write_slots_reserved"] == {"content_tier_a": 3}
    assert "fix" in store.read_json(allocation.path("example.com"))["done"]


def test_allocation_plan_gathers_bids_from_stored_data_and_is_kept_for_the_day(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    rows = [{"url": f"https://example.com/p{i}/", "demand": i, "issues": [], "affiliate_unsponsored": 1,
             "checked": str(DAY)} for i in (1, 2)]
    store.write_json(store.data("audit", "example.com.json"), {r["url"]: r for r in rows})
    store.write_json(store.data("crawl", "example.com-redirects.json"), {"checked": str(DAY), "links": [
        {"source": "https://example.com/p2/", "href": "https://example.com/gone/", "status": 404}]})
    ctx = _ctx(("affiliate_rel", "internal_404"))
    doc = allocation.plan(ctx, SITE, {"free": 1, "code": "", "frees_on": None})
    assert doc["quota"] == {"internal_404": 1} and doc["bids_total"] == 3
    again = allocation.plan(ctx, SITE, {"free": 3, "code": "", "frees_on": None})
    assert again["free"] == 1                                    # the morning's allocation stands for the day


def test_a_fixer_save_never_goes_to_a_post_whose_address_redirects(tmp_path, monkeypatch):
    clock = Clock()
    posts = [_post(1, "p1", f'<p>Pick <a href="{AMZ}">this</a>.</p>')]
    wp = FakeWP(posts, features={"keep_modified"}, clock=clock)
    _setup_run(tmp_path, monkeypatch, wp, clock, 1)
    seen = []

    def live(url, ua, **kw):
        seen.append(url)
        return Fetched(url=url, status=200, final_url="https://example.com/elsewhere/", redirects=1, text="<p>x</p>")
    monkeypatch.setattr(fixer, "fetch_as", live)
    out = fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)
    assert wp.saved == [] and len(seen) == 1                    # one look, no save (origin/main saved, then found it)
    rec = out["log"][0]
    assert rec["result"] == "skipped" and "redirects to https://example.com/elsewhere/" in rec["detail"]
