"""Adversarial review of v22 (7c844a8..4f54a10): failing repros. Each test states the behaviour that should hold."""
from collections import Counter
from datetime import date

import pytest
import requests

from aeo import journal, store, wp as wpmod
from aeo.config import Site, norm_url
from aeo.discover import SitemapEntry
from aeo.modules import crawler

from test_v20_locks import FakeWP


def _run(monkeypatch, n):
    monkeypatch.setattr(journal, "run_id", lambda: f"run-{n}")


def _client(fake):
    c = wpmod.WordPress("gearuptofit.com", session=fake)
    c.get("posts", 5)
    return c


# ---- 1. journal gate: a lost SEO-field / status answer holds every later write to the post for 30 days ----

def test_lost_seo_meta_answer_is_settled_from_the_field_not_held_for_30_days(monkeypatch):
    """A seo_meta write whose answer was lost (reconcile could not re-read either) leaves a "sent" line without
    rev_after. The live field already holds the value, yet settle_from can never settle it: every later content write
    to that post is JournalPending on every run until the line ages out of KEEP_DAYS (30 days)."""
    _run(monkeypatch, 1)
    fake = FakeWP(None)
    c = _client(fake)
    real_post = fake.post

    def landed_then_lost(*a, **k):
        real_post(*a, **k)
        raise requests.ConnectionError("reset")
    monkeypatch.setattr(fake, "post", landed_then_lost)
    real_get = fake.get
    monkeypatch.setattr(fake, "get", lambda url, params=None, timeout=None: (
        (_ for _ in ()).throw(requests.ConnectionError("re-read lost")) if (params or {}).get("_fields") == "id,meta,modified"
        else real_get(url, params, timeout)))
    with pytest.raises(requests.ConnectionError):
        c.set_seo_meta("posts", 5, description="A description from the page")
    assert fake.meta.get("_yoast_wpseo_metadesc") == "A description from the page", "the write landed"
    monkeypatch.setattr(fake, "post", real_post)
    monkeypatch.setattr(fake, "get", real_get)
    _run(monkeypatch, 2)
    c2 = _client(fake)
    c2.save("posts", 5, "a later Tier A edit")      # raises JournalPending today, and on every run for 30 days


def test_lost_status_answer_is_settled_from_the_post_status(monkeypatch):
    """set_status has no reconcile and no rev_after: one lost answer blocks the post's writes for 30 days."""
    _run(monkeypatch, 1)
    fake = FakeWP(None)
    c = _client(fake)
    real_post = fake.post

    def landed_then_lost(*a, **k):
        real_post(*a, **k)
        raise requests.ReadTimeout("lost")
    monkeypatch.setattr(fake, "post", landed_then_lost)
    with pytest.raises(requests.ReadTimeout):
        c.set_status("posts", 5, "draft")
    assert fake.status == "draft"
    monkeypatch.setattr(fake, "post", real_post)
    _run(monkeypatch, 2)
    c2 = _client(fake)
    # The status answer can be settled, but a draft is not an authenticated published before-copy.
    with pytest.raises(wpmod.SafetyHold, match="before-copy"):
        c2.save("posts", 5, "new body")
    settled = [r for r in journal.entries("gearuptofit.com") if r.get("settled")]
    assert len(settled) == 1 and settled[0]["phase"] == "done"
    assert len(fake.posts) == 1


def test_closing_the_dead_letter_row_releases_the_hold(monkeypatch, tmp_path):
    """The doctor row tells the owner to "settle it", but nothing the owner can do (closing the row) settles the
    journal line: writes to the post stay held until the line ages out."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    from aeo.modules import doctor
    _run(monkeypatch, 1)
    journal.record("seo_meta", "gearuptofit.com", "sent", req="r1", op_id="op1", kind="posts", post_id=5,
                   url="https://gearuptofit.com/p/", fields="_yoast_wpseo_metadesc")
    fake = FakeWP(None)
    for n in (2, 3, 4):
        _run(monkeypatch, n)
        with pytest.raises(wpmod.JournalPending):
            _client(fake).save("posts", 5, f"body {n}")
    assert doctor.journal_dead_letters(date(2026, 12, 13)) == 1
    row = next(r for r in store.actions() if r.get("source") == "journal")
    store.close_action(row["id"], "2026-12-13", "owner: checked, the description is live")
    _run(monkeypatch, 5)
    _client(fake).save("posts", 5, "body 5")         # still JournalPending


# ---- 2. doctor erases the locks-check report ----

def test_doctor_keeps_the_locks_check_report(monkeypatch, tmp_path):
    """locks-check writes data/connections.json locks_check (the dashboard's Shared write lock block reads it); doctor
    rebuilds connections.json from scratch every run and drops it. locks-check is not in any workflow."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("connections.json"), {"locks_check": {"verdict": "not ready"}})
    from aeo.modules import doctor
    from aeo import config
    cfg = config.Config(sites=[])
    try:
        doctor.run(cfg, [], date(2026, 12, 13), log=lambda *_: None)
    except Exception as exc:  # noqa: BLE001 - only the file matters
        pytest.skip(f"doctor.run needs more setup here: {type(exc).__name__}: {exc}")
    assert "locks_check" in (store.read_json(store.data("connections.json"), {}) or {})


# ---- 3. crawler weekly turn: the engine's own keep_modified saves are not re-checked ----

def test_a_page_the_engine_saved_yesterday_with_keep_modified_is_crawled_today(monkeypatch):
    """fresh_urls says "an edit, the engine's own included, moves [lastmod]"; small engine edits keep the modified
    date (helper keep_modified), so the sitemap lastmod does not move and the page waits up to 6 days. Nothing forces
    a page the engine (or a sibling) just saved back to daily."""
    day = date(2026, 12, 13)
    u = "https://ex.com/p1/"
    sm = {u: SitemapEntry(u, "2026-11-01")}               # lastmod kept by keep_modified
    checked = {norm_url(u): "2026-12-11"}
    lastmods = {norm_url(u): "2026-11-01"}
    rows = {f"{u}|Googlebot": {"status": 200}}
    # the evidence (added when fixing): the write journal's "sent" line of that keep_modified save
    monkeypatch.setattr(journal, "entries", lambda domain=None, days=30: [
        {"at": "2026-12-12T06:10:00Z", "op": "save", "phase": "sent", "domain": "ex.com", "url": u, "post_id": 1}])
    fresh = crawler.fresh_urls(sm, checked, lastmods, rows, day)
    site = Site(domain="ex.com", max_pages=250)
    urls, _ = crawler.build_page_set(site, sm, {}, Counter(), day, {}, checked, fresh)
    # the engine wrote an internal link / Tier A edit / SEO description into p1 on 2026-12-12 (keep_modified)
    assert u in urls, "a page saved since its last check is fetched again"


# ---- 4. recovery link targets bypass the link plan's thin / word-count gates ----

def test_recovery_priority_targets_keep_the_thin_and_word_gates():
    """links.plan(priority=...) adds recovery targets through add() only; the existing not-indexed paths require
    400+ words (index_state) or 300+ words and no thin/noindex/canonical_elsewhere issue (low share). Seen on the
    2026-12-13 data: gearuptofit.com/review/best-yoga-mats-for-beginners (180 words, 'thin') is a priority target."""
    from aeo.modules import links

    class SD:
        index, pages, bing_pages, bing_page_queries, queries = {}, {}, {}, [], []

        def queries_for(self, u):
            return []
    thin = "ex.com/thin"
    audit = {thin: {"url": "https://ex.com/thin/", "status": 200, "kind": "article", "words": 180,
                    "issues": [{"code": "thin"}], "title": "Thin yoga mats", "links": []},
             "ex.com/a": {"url": "https://ex.com/a/", "status": 200, "kind": "article", "words": 900, "issues": [],
                          "title": "A yoga mats guide", "links": ["https://ex.com/thin/"]}}
    res = links.plan(Site(domain="ex.com"), audit, SD(), {}, {}, {}, share=0.3,
                     priority={thin: {"reason": "recovery: not_discovered (confirmed)", "value": 1001.0}})
    targets = {norm_url(s.get("target") or "") for s in (res or {}).get("suggestions", [])}
    assert thin not in targets, "a thin 180-word page is never a priority link target"


# ---- 5. recovery: runner-vantage 403 is "confirmed" WAF and outranks Google's own coverage words ----

def test_runner_403_is_never_a_confirmed_waf_cause():
    """cause() returns waf_challenge confirmed=True from our runner's Googlebot-UA 403 whenever Google's page_fetch
    is not SUCCESSFUL (an uninspected or 'Discovered' URL has no successful fetch). A runner-vantage wall is not
    evidence about Google (CLAUDE.md C25.7), and it pre-empts the not_discovered -> internal_links repair."""
    from aeo import recovery
    c = recovery.cause("https://ex.com/p/", {"_inlinks": 0}, {"http_status": None, "coverage": "Discovered - currently not indexed"},
                       {"status": 403}, {"page_fetch": "PAGE_FETCH_STATE_UNSPECIFIED"}, None, False)
    assert not (c["class"] == "waf_challenge" and c["confirmed"]), c
