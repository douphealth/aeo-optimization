"""Adversarial review 2 of v22 (4f54a10..d899a5d): failing repros. Each test states the behaviour that should hold."""
from datetime import date, timedelta

import pytest

from aeo import journal, store, wp as wpmod
from aeo.config import Site, norm_url
from aeo.discover import SitemapEntry, parse_robots
from aeo.http import Fetched
from aeo.modules import crawler, doctor

from test_engine_v4_eng import PAGE, _ctx
from test_v20_locks import FakeWP

DOM = "gearuptofit.com"


def _run(monkeypatch, n):
    monkeypatch.setattr(journal, "run_id", lambda: f"run-{n}")


def _client(fake):
    c = wpmod.WordPress(DOM, session=fake)
    c.get("posts", 5)
    return c


def _lost(op_id, req):
    """A write whose answer was lost and that the live post cannot settle (no rev_after, no settle_by)."""
    journal.record("seo_meta", DOM, "sent", req=req, op_id=op_id, kind="posts", post_id=5,
                   url=f"https://{DOM}/p/", fields="_yoast_wpseo_metadesc")


# ---- 1. one owner settlement (or doctor's own close) is a standing settlement of the op id ----

@pytest.mark.parametrize("closer", ["doctor", "owner"])
def test_a_closed_dead_letter_row_does_not_settle_a_later_lost_answer_of_the_same_op(monkeypatch, tmp_path, closer):
    """op_id is stable across runs for the same change (journal.op_id), and owner_settled() returns every *done*
    "journal dead-letter <op>" row of the site, whoever closed it and whenever. So once a dead-letter row of op X is
    closed (doctor closes it itself when the line later settles from the post, or the owner settles it), every later
    lost answer of the same change X is settled "superseded: settled by the owner" at the first gate, with no hold,
    no dead letter, and no owner ever having looked at it."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    fake = FakeWP(None)
    _run(monkeypatch, 1)
    _lost("op1", "r1")
    for n in (2, 3, 4):
        _run(monkeypatch, n)
        with pytest.raises(wpmod.JournalPending):
            _client(fake).save("posts", 5, f"body {n}")
    assert doctor.journal_dead_letters(date(2026, 12, 13)) == 1
    if closer == "owner":
        journal.owner_settle("r1")
    else:      # a later run settles the line from the post; doctor then closes the row on its own
        line = next(r for r in journal.unfinished(None, journal.KEEP_DAYS) if r.get("req") == "r1")
        journal.settle(line, "done", "the live post holds the change")
        doctor.journal_dead_letters(date(2026, 12, 14))
    assert any(r.get("status") == "done" for r in store.actions() if r.get("source") == "journal")
    # weeks later the engine makes the same change again (same op id) and its answer is lost again
    _run(monkeypatch, 9)
    _lost("op1", "r9")
    _run(monkeypatch, 10)
    with pytest.raises(wpmod.JournalPending):
        _client(fake).save("posts", 5, "body 10")     # today: settled "by the owner" and sent


# ---- 2. a page the runner could not verify counts as checked clean for 7 days ----

def test_a_page_the_runner_could_not_verify_is_not_fresh_the_next_day(tmp_path, monkeypatch):
    """crawler.run sets last_checked[u] = today for every URL in the run, while vantage_check keeps yesterday's
    baseline row for pages the runner cannot see (rows = old_rows + facts without the unverifiable ones). The next day
    fresh_urls sees "checked yesterday, lastmod unchanged, last Googlebot row a clean 200" and skips the page for up
    to FRESH_DAYS: a runner-walled page is judged unchanged (C25.7) and counted as checked in the coverage."""
    day = date(2026, 12, 4)
    home, p0 = "https://example.com/", "https://example.com/p0/"
    pages = {u: PAGE.format(url=u, links="") for u in [home] + [f"https://example.com/p{i}/" for i in range(4)]}
    lastmod = {u: "2026-11-01" for u in pages}
    walled = set()
    calls = []

    def fetch_as(url, ua, timeout=20, headers=None, follow=True, **kw):
        calls.append((url, ua))
        if url in walled:
            return Fetched(url=url, status=403, final_url=url, text="<html><title>Just a moment...</title></html>",
                           headers={"content-type": "text/html", "cf-mitigated": "challenge"}, bytes=40)
        body = pages.get(url)
        if body is None:
            return Fetched(url=url, status=404, final_url=url, text="<html>gone</html>", headers={"content-type": "text/html"}, bytes=17)
        return Fetched(url=url, status=200, final_url=url, text=body, headers={"content-type": "text/html"}, bytes=len(body))

    from aeo import searchdata
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(crawler, "read_robots", lambda site: parse_robots("User-agent: *\nAllow: /\n"))
    monkeypatch.setattr(crawler, "read_sitemaps", lambda site, robots, failures=None: {u: SitemapEntry(u, lastmod[u]) for u in pages})
    monkeypatch.setattr(crawler, "read_llms", lambda site: [])
    monkeypatch.setattr(crawler, "load_search", lambda domain: searchdata.SearchData(domain))
    monkeypatch.setattr(crawler, "fetch_as", fetch_as)
    monkeypatch.setattr(crawler, "fetch", lambda url, head=False, **kw: fetch_as(url, "browser"))
    monkeypatch.setattr(crawler, "pmap", lambda fn, items, workers=1: [fn(i) for i in items])
    monkeypatch.setattr(crawler, "publish", lambda ctx, module, site, lines: {"lines": lines})
    monkeypatch.setattr(crawler, "owner_dm", lambda ctx, module, site, lines: {"lines": lines})
    monkeypatch.setattr(crawler, "LINK_INTERVAL", 0)
    journal._dir().mkdir(parents=True, exist_ok=True)
    site = Site(domain="example.com", name="Ex", brand_names=["Ex"], max_pages=100)

    crawler.run(_ctx(day), site)                                  # day 1: every page clean
    lastmod[p0] = "2026-12-04"                                    # p0 edited: fetched on day 2 ...
    walled.add(p0)                                                # ... and the runner gets a challenge for it
    calls.clear()
    crawler.run(_ctx(day + timedelta(days=1)), site)
    assert any(u == p0 for u, _ in calls), "p0 was fetched on day 2 (changed lastmod)"
    base = store.read_json(store.data("crawl", "example.com.json"))
    # day 3: p0 has never been seen clean since its edit; it must be fetched again
    calls.clear()
    crawler.run(_ctx(day + timedelta(days=2)), site)
    assert any(u == p0 for u, _ in calls), (
        f"p0 skipped as fresh: last_checked={base['last_checked'].get(norm_url(p0))}, its row is day 1's clean 200")


# ---- 3. field settlement compares raw values where the write's own reconcile compares settings ----

def test_a_landed_yoast_robots_revert_settles_done():
    """prune's reconcile treats Yoast "" and "0" as one setting (_same); settle_field hashes the raw value, so a revert
    that landed (Yoast deletes "0", the field reads "") settles "superseded", not "done". Same for Rank Math's
    revert to None (the field reads [])."""
    k = "_yoast_wpseo_meta-robots-noindex"
    line = {"settle_by": "meta", "expect_keys": [k], "expect": journal.expect_hash({k: "0"})}
    assert journal.settle_field(line, {k: ""})[0] == "done"
    rk = "rank_math_robots"
    line = {"settle_by": "meta", "expect_keys": [rk], "expect": journal.expect_hash({rk: None})}
    assert journal.settle_field(line, {rk: []})[0] == "done"
