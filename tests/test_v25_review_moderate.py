"""v25 review, moderate items and nits (C36): each test fails on the first v25 build. No network."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from aeo import allocation, experiment, limits, pagestate, sharedlocks, store
from aeo.config import Site
from aeo.http import Fetched
from aeo.modules import fixer

DAY = date(2026, 12, 17)
D = "example.com"
SITE = Site(domain=D, name="Example", wordpress=True)


# ---------------- C36.C: a temporary redirect never blocks a write; the look before a save does not follow ----------------

def test_a_temporary_redirect_never_blocks_a_save_and_the_probe_asks_without_following(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    asked = []

    def live(url, ua, **kw):
        asked.append(kw.get("follow"))
        return Fetched(url=url, status=302, final_url=url, headers={"Location": "https://example.com/login/"})
    monkeypatch.setattr(fixer, "fetch_as", live)
    assert pagestate.check_before_save(D, "https://example.com/post/", DAY) == ""
    assert asked == [False]


def test_a_permanent_redirect_seen_on_the_first_answer_blocks(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua, **kw: Fetched(
        url=url, status=301, final_url=url, headers={"location": "/other/"}))
    why = pagestate.check_before_save(D, "https://example.com/post/", DAY)
    assert "redirects to https://example.com/other/" in why


def test_a_followed_crawl_redirect_does_not_stop_planning_and_the_probe_decides(tmp_path, monkeypatch):
    """A crawl row follows redirects: a 302 to a login page and a 301 look alike there."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    store.write_json(store.data("crawl", f"{D}.json"), {"updated": str(DAY)})
    store.write_json(store.data("crawl", f"{D}-rows.json"), {
        "https://example.com/post/|Googlebot": {"status": 200, "final_url": "https://example.com/login/"},
        "https://example.com/bot/|GPTBot": {"status": 200, "final_url": "https://example.com/elsewhere/"}})
    url = "https://example.com/post/"
    assert pagestate.blocked(D, url, DAY) == ""                   # planning goes on
    assert pagestate.blocked(D, "https://example.com/bot/", DAY) == ""   # an AI-bot row never blocks
    monkeypatch.setattr(fixer, "fetch_as", lambda u, ua, **kw: Fetched(url=u, status=307, final_url=u, headers={}))
    assert pagestate.check_before_save(D, url, DAY) == ""          # the look shows a temporary move
    pagestate.reset_run()
    monkeypatch.setattr(pagestate, "probe", lambda *a, **k: None)          # the run's probe cap is spent
    monkeypatch.setattr(pagestate, "_read", lambda d: {"pages": {}})
    assert "redirects" in pagestate.check_before_save(D, url, DAY)   # no look possible: fails closed


# ---------------- C36.A: an unreadable budget is unknown, never "full"; an owner limit of 0 ----------------

def test_budget_words_never_call_an_unknown_budget_full():
    assert "unknown" in allocation.budget_text({"free": 0, "code": "budget_unknown"})
    assert "full" not in allocation.budget_text({"free": 0, "code": "budget_unknown"})
    assert "limit" in allocation.budget_text({"free": 0, "code": "owner_limit_0"})
    assert "full" not in allocation.budget_text({"free": 0, "code": "owner_limit_0"})


def test_an_owner_limit_of_0_frees_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(limits, "read", lambda: {D: {"limit": 0}})
    b = limits.free_slots(D)
    assert b["free"] == 0 and b["code"] == "owner_limit_0" and b["frees_on"] is None


def test_free_slots_counts_the_shared_quota_other_runners_spent(tmp_path, monkeypatch):
    """The journal of this runner is empty, but the shared quota (the store the page fence uses) holds 8 reservations
    of other runners in the last 7 days: no slot is free."""
    limits._SHARED_MEMO.clear()
    url, token = sharedlocks.settings()
    st = sharedlocks.store_from(url, token)
    now = datetime.now(timezone.utc)
    _, version = st.read(limits.quota_path(D))
    st.write(limits.quota_path(D), {"schema": limits.QUOTA_SCHEMA, "reservations": [
        {"id": f"r{i}", "at": (now - timedelta(days=2, minutes=i)).isoformat()} for i in range(limits.SITE_REQUESTS_7D)]},
        version)
    b = limits.free_slots(D)
    assert b["free"] == 0 and b["code"] == "site_7d" and b["frees_on"]


# ---------------- C36.B: slots are spent only for what was sent, and as many as asked ----------------

def test_a_skipped_fixer_record_spends_no_slot(tmp_path, monkeypatch):
    """The fixer's singles loop: a record that carries the post id but was skipped (nothing sent) spends nothing."""
    import inspect
    src = inspect.getsource(fixer)
    i = src.index("allocation.spend(site.domain, fix, ctx.day")
    assert 'rec.get("post_id") and rec["result"] in COUNTED' in src[i - 200:i]


def test_consolidate_spends_what_it_asked_for():
    import inspect
    from aeo.modules import consolidate
    src = inspect.getsource(consolidate)
    assert 'need=rec["slots"]' in src and "need=2, url" not in src


# ---------------- C36.F: a batched save keeps each change's baseline on its own page, in one write ----------------

def test_a_batched_save_keeps_baselines_on_each_links_target(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    experiment.forget(sources=True)
    writes = []
    real = store.write_json
    monkeypatch.setattr(store, "write_json", lambda p, d, *a, **k: writes.append(str(p)) or real(p, d, *a, **k))
    fixer.baselines(D, DAY, [
        {"url": "https://example.com/source/", "target": "https://example.com/t1/", "fix": "internal_links"},
        {"url": "https://example.com/source/", "target": "https://example.com/t2/", "fix": "internal_links"},
        {"url": "https://example.com/source/", "fix": "affiliate_rel"}])
    doc = store.read_json(experiment.path(D), {})
    assert set(doc) == {"example.com/t1", "example.com/t2", "example.com/source"}      # norm_url keys
    assert doc["example.com/t1"][0]["kind"] == "internal_links"
    assert sum(1 for p in writes if "baselines" in p) == 1


def test_forget_keeps_the_stored_sources_memo(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    experiment.forget(sources=True)
    experiment._sources(D)
    key = (str(store.ROOT), "sources:" + D)
    assert key in experiment._memo
    experiment.forget()
    assert key in experiment._memo
    experiment.forget(sources=True)
    assert key not in experiment._memo


# ---------------- C36.D: a walled trust page is not asked again for 7 days ----------------

def test_a_walled_trust_probe_counts_as_looked_for_7_days(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    url = "https://example.com/about-us/"
    monkeypatch.setattr(pagestate, "trust_candidates", lambda d: [url])
    asked = []
    monkeypatch.setattr(fixer, "fetch_as", lambda u, ua, **kw: asked.append(u) or Fetched(url=u, status=403, text="cf-chl"))
    monkeypatch.setattr(fixer, "walled", lambda live: live.status in (401, 403, 429))
    ctx = SimpleNamespace(day=DAY, owner="owner", log=lambda *a: None)
    pagestate.trust_check(ctx, SITE)
    pagestate.reset_run()
    pagestate.trust_check(SimpleNamespace(day=DAY + timedelta(days=3), owner="owner", log=lambda *a: None), SITE)
    assert len(asked) == 1
    assert not [r for r in store.open_actions(D) if r.get("source") == pagestate.TRUST_SOURCE]


# ---------------- C17.C: the Monday post keeps its 20-line cap ----------------

def test_the_monday_writes_line_gives_way_to_the_cap(tmp_path, monkeypatch):
    from aeo.modules import standup
    import inspect
    src = inspect.getsource(standup.run)
    i = src.index("writes_line(site)) and len(lines)")
    assert "<= 20" in src[i:i + 80]


# ---------------- cli: a failed fixer step releases its quota ----------------

def test_a_failed_fix_step_releases_its_quota():
    import inspect
    from aeo import cli
    src = inspect.getsource(cli)
    assert 'if step in ("fix", "prune", "consolidate", "seo-auto", "refresh"):' in src


# ---------------- C36.C: a block reason names where its evidence came from ----------------

def test_a_probes_block_reason_names_its_source(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua, **kw: Fetched(
        url=url, status=200, final_url=url, headers={"X-Robots-Tag": "noindex"}, text="<p>x</p>"))
    why = pagestate.check_before_save(D, "https://example.com/post/", DAY)
    assert "live look" in why and "None" not in why
    pagestate.reset_run()
    assert "live look" in pagestate.blocked(D, "https://example.com/post/", DAY)   # the stored probe, read back


def test_the_fixer_asks_the_one_write_gate():
    import inspect
    src = inspect.getsource(fixer)
    assert "experiment.guard(" not in src and "experiment.other_kind(" not in src and "experiment.holdout_reason(" not in src
    assert src.count("allocation.writable(") >= 3
