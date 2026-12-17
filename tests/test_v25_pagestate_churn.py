"""v25 (C36.C/E): what a page's live state forbids (noindexed or redirecting: no write, link or inspection), and how
many posts other writers re-dated. No network: every request is faked."""
from __future__ import annotations

import csv
import json
from datetime import date, datetime, timedelta, timezone

from aeo import churn, journal, pagestate, store
from aeo.http import Fetched
from aeo.modules import fixer

DAY = date(2026, 12, 17)


def test_classify_tells_a_header_noindex_from_a_meta_one_and_never_judges_a_wall():
    url = "https://example.com/author/alex/"
    both = Fetched(url=url, status=200, final_url=url, headers={"X-Robots-Tag": "noindex"},
                   text='<meta name="robots" content="index, follow">')
    st = pagestate.classify(url, both, DAY)
    assert st["state"] == "noindex" and st["by"] == "header" and st["meta_index"] is True
    meta = Fetched(url=url, status=200, final_url=url, text='<meta content="noindex,follow" name="robots">')
    assert pagestate.classify(url, meta, DAY)["by"] == "meta"
    other_bot = Fetched(url=url, status=200, final_url=url, headers={"x-robots-tag": "otherbot: noindex"})
    assert pagestate.classify(url, other_bot, DAY)["state"] == "ok"
    moved = Fetched(url=url, status=200, final_url="https://example.com/about/", redirects=1)
    assert pagestate.classify(url, moved, DAY) == {"day": str(DAY), "state": "redirect", "status": 200,
                                                   "final": "https://example.com/about/", "hop": "unknown"}
    wall = Fetched(url=url, status=403, final_url=url, text="Just a moment...")
    assert pagestate.classify(url, wall, DAY)["state"] == "walled"


def test_blocked_reads_the_newest_evidence_and_a_wall_blocks_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    url = "https://example.com/privacy-policy/"
    folder = store.data("search", "example.com")
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "gsc_index.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["url", "indexing_state", "last_crawl"])
        w.writeheader()
        w.writerow({"url": url, "indexing_state": "BLOCKED_BY_META_TAG", "last_crawl": "2026-12-10T05:00:00Z"})
    why = pagestate.blocked("example.com", url, DAY)
    assert "noindexed" in why and "verified by Google's fetch on 2026-12-10" in why
    pagestate.record("example.com", url, {"day": "2026-12-16", "state": "walled", "status": 403})
    assert pagestate.blocked("example.com", url, DAY)                 # a wall overrules nothing
    pagestate.record("example.com", url, {"day": "2026-12-16", "state": "ok", "status": 200})
    assert pagestate.blocked("example.com", url, DAY) == ""           # this runner's newer live look wins
    assert pagestate.blocked("example.com", url, DAY + timedelta(days=30)) == ""   # old answers expire


def test_a_saves_live_check_that_found_another_page_blocks_the_next_save(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("fixes", "example.com.json"), [
        {"date": "2026-12-15", "url": "https://example.com/old/", "fix": "internal_links", "result": "saved",
         "served_elsewhere": "https://example.com/new/", "rechecked": "2026-12-16"}])
    assert "redirects to https://example.com/new/" in pagestate.blocked("example.com", "https://example.com/old/", DAY)


def test_check_before_save_looks_once_and_is_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    seen = []

    def live(url, ua, **kw):
        seen.append(url)
        return Fetched(url=url, status=200, final_url=url, headers={"x-robots-tag": "noindex"})
    monkeypatch.setattr(fixer, "fetch_as", live)
    u = "https://example.com/a/"
    assert "noindexed (header" in pagestate.check_before_save("example.com", u, DAY)
    assert "noindexed" in pagestate.check_before_save("example.com", u, DAY) and len(seen) == 1   # recorded: no 2nd GET
    for i in range(10):
        pagestate.check_before_save("example.com", f"https://example.com/p{i}/", DAY)
    assert len(seen) == pagestate.PROBE_CAP


def test_trust_pages_are_recognised_by_their_path():
    for p in ("/about-us/", "/author/alex/", "/corrections-policy/", "/review-methodology/", "/safety-disclaimer/",
              "/editorial-guidelines/", "/privacy-policy/", "/terms/", "/affiliate-disclosure/", "/contact/"):
        assert pagestate.is_trust("https://example.com" + p), p
    for p in ("/best-running-shoes/", "/angel-number-111/", "/", "/food-safety-tips/", "/about-angel-numbers/"):
        assert not pagestate.is_trust("https://example.com" + p), p


def _journal_sent(at: datetime, post_id: int, kind="posts"):
    p = journal._dir() / f"{at.date()}-test.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": at.isoformat(timespec="seconds").replace("+00:00", "Z"), "op": "save",
                            "domain": "example.com", "phase": "sent", "kind": kind, "post_id": post_id}) + "\n")


def test_churn_counts_posts_redated_by_other_writers_not_by_this_engine(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    mine = now - timedelta(days=2)
    _journal_sent(mine + timedelta(minutes=3), 1)          # this engine's save moved post 1's date
    listing = [{"kind": "posts", "id": 1, "modified_gmt": mine.isoformat(), "link": "https://example.com/1/"},
               {"kind": "posts", "id": 2, "modified_gmt": (now - timedelta(days=1)).isoformat(), "link": "https://example.com/2/"},
               {"kind": "posts", "id": 3, "modified_gmt": (now - timedelta(days=30)).isoformat(), "link": "https://example.com/3/"},
               {"kind": "pages", "id": 4, "modified_gmt": (now - timedelta(hours=5)).isoformat(), "link": "https://example.com/4/"}]
    doc = churn.observe("example.com", listing, now)
    assert (doc["total"], doc["redated"], doc["by_others"]) == (4, 3, 2) and doc["share"] == 0.5 and doc["over"]
    assert churn.text(doc).startswith("other writers re-dated 2 of 4 posts in 7 days (50%")
    d = now.date()
    assert "re-dated 2 of 4" in churn.defer("example.com", d, "content_tier_a")
    assert churn.defer("example.com", d, "internal_404") == ""             # a broken path is never deferred
    assert churn.defer("example.com", d + timedelta(days=5), "content_tier_a") == ""   # a stale measure defers nothing
    assert churn.text(None) == "other writers' re-dating: not measured yet"


def test_an_update_hold_defers_no_edit_that_judges_no_traffic_change(tmp_path, monkeypatch):
    """The owner's hold split (CLAUDE.md, 2026-12-09): only CTR titles, refresh drafts and switch-offs wait; links,
    redirect hygiene, Tier A and missing descriptions run during a hold."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    from aeo.modules import updates
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, domain=None, skip=None: (True, "December core update"))
    for kind in ("internal_links", "internal_redirect", "meta_trim", "content_tier_a", "seo_description"):
        assert churn.defer("example.com", DAY, kind) == "", kind


def test_trust_pages_noindexed_by_another_writer_raise_one_p1_owner_row_and_it_closes_when_lifted(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from aeo import priority, routing
    from aeo.config import Site
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.reset_run()
    site = Site(domain="example.com", name="Example", wordpress=True)
    rows = {u: {"url": u, "issues": []} for u in ("https://example.com/about-us/", "https://example.com/author/alex/",
                                                    "https://example.com/best-shoes/")}
    store.write_json(store.data("audit", "example.com.json"), rows)
    seen = []

    def live(url, ua, **kw):
        seen.append(url.split("?")[0])
        if "/about-us/" in url:
            return Fetched(url=url, status=200, final_url=url, headers={"X-Robots-Tag": "noindex, follow"},
                           text='<meta name="robots" content="index, follow">')
        return Fetched(url=url, status=200, final_url=url, text="<p>ok</p>")
    monkeypatch.setattr(fixer, "fetch_as", live)
    ctx = SimpleNamespace(day=DAY, owner="owner")
    got = pagestate.trust_check(ctx, site)
    assert got == {"checked": 2, "probed": 2, "noindexed": 1}
    assert sorted(seen) == ["https://example.com/about-us/", "https://example.com/author/alex/"]   # never an article
    row = next(r for r in store.open_actions("example.com") if r["source"] == pagestate.TRUST_SOURCE)
    assert row["urls"] == ["https://example.com/about-us/"] and "this engine does not change it" in row["action"]
    assert "X-Robots-Tag header" in row["evidence"] and "meta robots tag says index" in row["evidence"]
    assert routing.route(row, SimpleNamespace(site=site))[0] == "owner"
    assert priority.FIXED_PRIORITY[pagestate.TRUST_SOURCE] == "P1"
    pagestate.trust_check(ctx, site)
    assert len(seen) == 2                               # probed at most once per PROBE_DAYS
    pagestate.record("example.com", "https://example.com/about-us/", {"day": str(DAY), "state": "ok", "status": 200})
    pagestate.trust_check(ctx, site)
    assert not [r for r in store.open_actions("example.com") if r["source"] == pagestate.TRUST_SOURCE]


def test_links_to_noindexed_pages_are_reported_never_unlinked(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    pagestate.record("example.com", "https://example.com/hidden/", {"day": str(DAY), "state": "noindex", "by": "meta"})
    corpus = {"https://example.com/a": {"post": {"link": "https://example.com/a/"},
                                        "links": [{"href": "https://example.com/hidden/"}, {"href": "https://example.com/b/"}]},
              "https://example.com/c": {"post": {"link": "https://example.com/c/"}, "links": [{"href": "https://example.com/hidden/"}]}}
    got = pagestate.links_to_noindexed("example.com", corpus, DAY)
    assert (got["links"], got["pages"], got["sources"]) == (2, 1, 2)
