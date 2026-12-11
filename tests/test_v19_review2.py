"""v19 review 2 repros (049110b..1252611): each asserts the contract (C28.J, C28.K); all three defect tests failed on 1252611.
for; a failure is the defect."""
from __future__ import annotations

import socket
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from aeo import store
from aeo.config import Site
from aeo.modules import fixer, updates


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(*a, **k):
        raise OSError("network blocked in review tests")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (False, ""))
    return tmp_path


# ---- C28.J: a keep_modified save outside data/fixes (consolidate's unmerge) is never read again ----

def test_unmerge_restore_with_kept_date_is_read_again(home):
    from aeo import corpus as wpcorpus
    from test_fixer_v6 import FakeWP, _post, _summary
    merged = "<p>Keeper intro paragraph with enough words.</p><h2>Moved from weak</h2><p>Section moved from the weak post.</p>"
    t1 = "2026-12-09T10:00:00"                     # the merge save moved the keeper's date
    wp = FakeWP([_post(1, "keeper", merged, t1)] + [_post(i, f"p{i}", f"<p>Post {i}.</p>", "2026-11-01T10:00:00") for i in range(2, 6)])
    wpcorpus.sync(wp, "example.com", _summary, now=datetime(2026, 12, 10, 6, tzinfo=timezone.utc))
    # 12-10: `aeo unmerge` restores the keeper with keep_modified (consolidate.undo); the date stays t1
    restored = "<p>Keeper intro paragraph with enough words.</p>"
    wp.posts[0] = dict(wp.posts[0], raw=restored)
    store.write_json(store.data("consolidate", "example.com.json"), [
        {"id": "m-1", "url": "https://example.com/weak/", "result": "unmerged",
         "keeper": {"post_id": 1, "url": "https://example.com/keeper/"},
         "keeper_saves": [{"day": "2026-12-09", "moved": True}, {"day": "2026-12-10", "moved": False}]}])
    also = fixer._recent_saves(Site(domain="example.com", name="E"), [])
    c = wpcorpus.sync(wp, "example.com", _summary, now=datetime(2026, 12, 11, 6, tzinfo=timezone.utc), also=also)
    assert c.posts["posts:1"]["hash"] == wpcorpus.content_hash(restored), \
        "the corpus still holds the merged keeper (its paragraphs, heads and links) until the weekly full read"


# ---- C28.K: placeholders are not research findings; stale findings leave the row ----

D, P = "a.com", "https://a.com"
SITE = Site(domain=D, name="A Site", brand_names=["A Site"])


def _drop_row(research):
    store.write_json(store.data("crawl", f"{D}.json"), {"updated": "2026-12-11", "sitemap_urls": ["a.com/kept/"],
                                                      "sitemap_complete": True})
    store.write_json(store.data("crawl", f"{D}-rows.json"), {})
    store.write_json(store.data("research", D, "sitemap-drops.json"), research)
    row = store.add_action(D, "pages left the sitemap: confirm", "crawler monitor", "owner", when=date(2026, 12, 1),
                           key=f"crawler sitemap_drop {D}", link=f"{P}/gone-0/")[0]
    store.update_action(row["id"], examples=[{"url": f"{P}/gone-0/", "ua": ""}])
    return row


def test_a_url_past_the_fetch_cap_is_no_dated_cause_on_the_row(home):
    from aeo.modules import crawler
    row = _drop_row({"updated": "2026-12-10", "urls": [
        {"url": f"{P}/gone-0/", "day": "2026-12-10", "http": 200, "robots": "noindex", "cause": "noindex"},
        {"url": f"{P}/gone-1/", "cause": "not checked yet (cap of 40 fetches a run)"}]})
    crawler.close_desired_drops(SITE, date(2026, 12, 11))
    r = next(x for x in store.actions() if x["id"] == row["id"])
    causes = {c["url"]: c for c in r.get("drop_causes") or []}
    assert f"{P}/gone-1/" not in causes, f"a placeholder is put on the row as a cause researched {causes[f'{P}/gone-1/']['day']}"


def test_drop_causes_leave_the_row_once_the_research_is_stale(home):
    from aeo.modules import crawler
    row = _drop_row({"updated": "2026-12-10", "urls": [
        {"url": f"{P}/gone-0/", "day": "2026-12-10", "http": 200, "robots": "noindex", "cause": "noindex"}]})
    crawler.close_desired_drops(SITE, date(2026, 12, 11))
    assert next(x for x in store.actions() if x["id"] == row["id"]).get("drop_causes")
    crawler.close_desired_drops(SITE, date(2026, 12, 20))       # the research is 10 days old: not a cause any more
    r = next(x for x in store.actions() if x["id"] == row["id"])
    assert r["status"] != "done" and not r.get("drop_causes"), "stale research stays on the row as drop_causes"


# ---- C28.I: refresh re-checks starve past 5, then end "last looked never" ----

def test_every_published_refresh_gets_a_look_before_its_window_ends(home, monkeypatch):
    from aeo.modules import refresh
    items = [{"id": f"r-{i}", "url": f"{P}/r{i}/", "status": "published",
              "result": {"status": "saved", "date": f"2026-12-0{i}", "expect": {"show": ["edit"], "cut": [], "gone": []}}}
             for i in range(1, 8)]
    looked: list[str] = []
    monkeypatch.setattr(refresh, "recheck", lambda url: (looked.append(url) or
                                                         SimpleNamespace(status=200, headers={}, text="<p>cached copy</p>"), "Googlebot"))
    for n in range(8, 23):                       # one run a day, 12-08 .. 12-22
        refresh.recheck_saved(SITE, date(2026, 12, n), items=items)
    never = [r["id"] for r in items if f"{P}/r{r['id'][2:]}/" not in looked]
    assert not never, f"{never} were never looked at and ended: {[r['result'].get('final') for r in items if r['id'] in never]}"
