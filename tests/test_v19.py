"""Engine v19 (docs/engine-contracts.md C28): the bottlenecks between findings and verified live outcomes that the
2026-12-10/11 run records showed. Every test here fails on c0fb77f."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from aeo import outcomes, store
from aeo.config import Site
from aeo.modules import fixer, updates

D = "a.com"
P = "https://a.com"
SITE = Site(domain=D, name="A Site", brand_names=["A Site"])
DAY = date(2026, 12, 11)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (False, ""))
    monkeypatch.delenv("WP_AUTH_A_COM", raising=False)
    return tmp_path


def page(status=200, text="", final=""):
    return SimpleNamespace(status=status, text=text, headers={}, error="", final_url=final)


LINKED = '<html><body><article><p>See <a class="aeo-link" href="https://a.com/t/">the guide</a>.</p></article></body></html>'
PLAIN = "<html><body><article><p>Another page, no link here.</p></article></body></html>"


# ---------------- C28.A: a fetch that ends on another page never judges the saved post ----------------

def test_a_redirected_address_never_confirms_an_unwrap(home, monkeypatch):
    # affiliatemarketingforsuccess 12-09: an internal_404 unwrap read "live" on a page that redirected elsewhere,
    # because any page without the link passes the "no more links than left" check
    rec = {"date": "2026-12-09", "url": f"{P}/a/", "fix": "internal_404", "result": "saved", "detail": "x",
           "hrefs": {}, "left": {f"{P}/gone/": 0}}
    fixer.judge(rec, page(text=PLAIN, final=f"{P}/b/?aeo_nc=1"))
    assert rec["result"] == "saved" and rec["served_elsewhere"] == f"{P}/b/" and "redirects to" in rec["detail"]


def test_recheck_stored_names_the_redirect_instead_of_change_not_on_the_page(home, monkeypatch):
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-12-05", "url": f"{P}/a/", "fix": "internal_redirect", "result": "saved", "detail": "x",
         "hrefs": {f"{P}/t/": 1}}])
    monkeypatch.setattr(fixer, "fetch_as", lambda *a, **k: page(text=LINKED, final=f"{P}/b/"))
    fixer.recheck_stored(SITE, DAY)
    rec = store.read_json(store.data("fixes", f"{D}.json"), [])[0]
    assert rec["result"] == "saved" and rec["served_elsewhere"] == f"{P}/b/" and "redirects to" in rec["detail"]


def test_a_trailing_slash_or_cache_parameter_is_not_another_page(home):
    rec = {"date": "2026-12-09", "url": f"{P}/a/", "fix": "internal_links", "result": "saved", "detail": "x",
           "target": f"{P}/t/"}
    fixer.judge(rec, page(text=LINKED, final=f"{P}/a?aeo_nc=abc"))
    assert rec["result"] == "live" and "served_elsewhere" not in rec


# ---------------- C28.B: new saves never starve the older ones out of their re-check window ----------------

def test_older_saves_keep_a_share_of_the_recheck_slots(home, monkeypatch):
    fresh = [{"date": "2026-12-10", "url": f"{P}/n{i}/", "fix": "internal_links", "result": "saved", "detail": "x",
              "target": f"{P}/t/"} for i in range(fixer.RECHECK_STORED)]
    old = [{"date": "2026-11-30", "url": f"{P}/o{i}/", "fix": "internal_links", "result": "saved", "detail": "x",
            "target": f"{P}/t/", "rechecked": "2026-12-06", "rechecks": 4} for i in range(3)]
    store.write_json(store.data("fixes", f"{D}.json"), fresh + old)
    asked = []
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua: asked.append(url) or page(text=PLAIN))
    out = fixer.recheck_stored(SITE, DAY)
    assert out["rechecked"] == fixer.RECHECK_STORED
    assert sum("/o" in u for u in asked) == 3          # all three older saves were looked at again


# ---------------- C28.C: an owner's unlink is an undo: verified, and the link it removed stops waiting ----------------

def _unlinked_history():
    return [{"date": "2026-12-03", "url": f"{P}/a/", "target": f"{P}/t/", "fix": "internal_links", "result": "saved",
             "detail": "x", "post_id": 7},
            {"date": "2026-12-03", "url": f"{P}/a/", "target": f"{P}/t/", "fix": "unlink", "result": "saved",
             "detail": "removed 1 engine link(s), text kept; the live page still shows a link to the target (cache?)",
             "post_id": 7},
            {"date": "2026-12-04", "url": f"{P}/c/", "target": f"{P}/t/", "fix": "internal_links", "result": "live",
             "detail": "x", "post_id": 8}]


def test_an_unlinked_link_is_not_rechecked_and_the_unlink_is(home, monkeypatch):
    store.write_json(store.data("fixes", f"{D}.json"), _unlinked_history())
    monkeypatch.setattr(fixer, "fetch_as", lambda *a, **k: page(text=PLAIN))
    out = fixer.recheck_stored(SITE, DAY)
    recs = store.read_json(store.data("fixes", f"{D}.json"), [])
    assert out["rechecked"] == 1 and out["live"] == 1
    assert recs[1]["result"] == "live"                  # the unlink, gone from the served page
    assert "rechecked" not in recs[0]                   # the link the owner removed is not looked for again


def test_outcomes_count_neither_the_undo_nor_the_undone_link_as_writes(home):
    store.write_json(store.data("fixes", f"{D}.json"), _unlinked_history())
    v = outcomes.verification(D)
    assert v["total"]["writes"] == 1 and v["total"]["live"] == 1 and "unlink" not in v["by_kind"]
    f = outcomes.failures(D)["fixer"]
    assert f["rolled_back"] == 1 and f["writes"] == 2


def test_a_link_added_again_after_the_unlink_still_counts(home):
    rows = _unlinked_history() + [{"date": "2026-12-08", "url": f"{P}/a/", "target": f"{P}/t/", "fix": "internal_links",
                                   "result": "live", "detail": "x", "post_id": 7}]
    store.write_json(store.data("fixes", f"{D}.json"), rows)
    assert outcomes.verification(D)["total"]["writes"] == 2


# ---------------- C28.D: a prepare cut by MAX_PAGES_PER_ROW continues the next run, not a week later ----------------

def _xctx(day):
    from aeo.config import Config
    from aeo.modules import Ctx
    return Ctx(cfg=Config(sites=[SITE], owner="owner", auto_fix=[]), day=day, drafter=None, log=lambda *a: None)


def _title_html(url):
    from aeo.http import Fetched
    html = ("<html><head><title>Pothos Care Guide: Light, Water and Soil for Healthy Indoor Plants | A Site</title></head>"
            "<body><h1>Pothos Care Guide</h1><p>Pothos care guide for healthy indoor plants.</p></body></html>")
    return Fetched(url=url, status=200, final_url=url, text=html, headers={"content-type": "text/html"}, bytes=len(html))


def test_a_long_row_is_prepared_over_several_runs(home, monkeypatch):
    from aeo import execution
    from aeo.modules import execute
    monkeypatch.setattr(execute, "fetch", lambda url, *a, **k: _title_html(url))
    urls = [f"{P}/p{i}/" for i in range(45)]
    row = store.add_action(D, "shorten the title on 45 new/updated page(s), e.g. /p0/", "publish-to-index", "owner",
                           when=date(2026, 12, 1), urls=urls, link=urls[0])[0]
    store.update_action(row["id"], handler="prepare.seo_title", execution="AUTO_PREPARE")
    seen = []
    for day in (date(2026, 12, 10), date(2026, 12, 11), date(2026, 12, 12)):
        out = execute.run(_xctx(day), SITE)
        rec = execution.results(D)[str(row["id"])]
        seen.append((out["handlers"].get("prepare.seo_title", 0), rec["covered"], rec["of"]))
    assert seen == [(1, 20, 45), (1, 40, 45), (1, 45, 45)]
    doc = store.read_json(store.data("prepared", D, f"seo-title-{row['id']}.json"))
    assert len({p["url"] for p in doc["proposals"]}) == 45
    # covered and unchanged: fresh for RESULT_TTL_DAYS, as before
    assert execute.run(_xctx(date(2026, 12, 13)), SITE)["handlers"] == {}


def test_a_row_that_grew_is_prepared_again_the_next_day(home, monkeypatch):
    from aeo.modules import execute
    monkeypatch.setattr(execute, "fetch", lambda url, *a, **k: _title_html(url))
    urls = [f"{P}/p{i}/" for i in range(3)]
    row = store.add_action(D, "shorten the title on 3 new/updated page(s), e.g. /p0/", "publish-to-index", "owner",
                           when=date(2026, 12, 1), urls=urls, link=urls[0])[0]
    store.update_action(row["id"], handler="prepare.seo_title", execution="AUTO_PREPARE")
    assert execute.run(_xctx(date(2026, 12, 10)), SITE)["handlers"] == {"prepare.seo_title": 1}
    assert execute.run(_xctx(date(2026, 12, 11)), SITE)["handlers"] == {}
    store.update_action(row["id"], urls=urls + [f"{P}/p3/"])
    assert execute.run(_xctx(date(2026, 12, 12)), SITE)["handlers"] == {"prepare.seo_title": 1}
    doc = store.read_json(store.data("prepared", D, f"seo-title-{row['id']}.json"))
    assert [p["url"] for p in doc["proposals"]][-1] == f"{P}/p3/" and len(doc["proposals"]) == 4


# ---------------- C28.E: a group row shows every member's findings ----------------

def test_a_group_row_carries_every_members_report(home):
    from aeo import routing
    rows = [{"id": i, "site": f"s{i}.com", "status": "open", "added": "2026-12-01", "owner": "owner", "executor": "owner",
             "source": "entity audit", "key": f"entity canonical missing s{i}.com", "priority": "P2",
             "action": "canonical facts missing (add entity: description, founder, founding_year, sameAs to sites.yaml)",
             "prepared": f"data/prepared/s{i}.com/entity-facts.json"} for i in (1, 2, 3)]
    assert routing.group_of(rows[0]) == "entity-facts"
    routing.regroup(rows, "owner", DAY)
    lead = next(r for r in rows if str(r.get("source", "")).startswith("group:"))
    assert lead["prepared"] == "data/prepared/s1.com/entity-facts.json"
    assert lead["prepared_all"] == [f"data/prepared/s{i}.com/entity-facts.json" for i in (1, 2, 3)]
    assert all(m.get("prepared") for m in lead["member_rows"])


# ---------------- C28.F: the helper-gated hygiene fixes follow the helper ----------------

def test_every_site_whose_helper_answers_has_the_date_keeping_fixes():
    """data/helper/<domain>-status.json says the helper answers (gearuptofit.com, efficientgptprompts.com since
    2026-12-10): meta_trim, internal_redirect and internal_404 wait only for that (sites.yaml), so they are on there.
    prune_noindex and consolidate are not switched on by the engine."""
    from pathlib import Path
    from aeo.config import load
    root = Path(__file__).resolve().parents[1]
    conf = load(root / "sites.yaml")
    checked = 0
    for s in conf.sites:
        st = store.read_json(root / "data" / "helper" / f"{s.domain}-status.json", {}) or {}
        if s.wordpress and st.get("helper_answers"):
            checked += 1
            assert {"meta_trim", "internal_redirect", "internal_404"} <= set(conf.fixes_for(s)), s.domain
    assert checked >= 2


# ---------------- C28.G: a parallel step starts its slowest site first ----------------

def test_a_parallel_step_starts_the_slowest_site_first_and_reports_in_config_order(home, monkeypatch):
    from aeo import cli
    from aeo.config import Config
    from aeo.modules import Ctx
    sites = [Site(domain=f"s{i}.com", name=f"S{i}") for i in range(5)]
    store.write_json(store.data("runs", "2026-12-10-afternoon.json"),
                     {"steps": {"publish-index": {"s0.com": {"seconds": 3}, "s3.com": {"seconds": 150}, "s4.com": {"seconds": 40}}}})
    store.write_json(store.data("runs", "2026-12-11-morning.json"), {"steps": {"crawl": {"s1.com": {"seconds": 99}}}})
    assert [s.domain for s in cli.slowest_first("publish-index", sites)] == ["s3.com", "s4.com", "s0.com", "s1.com", "s2.com"]
    assert [s.domain for s in cli.slowest_first("fix", sites)] == [s.domain for s in sites]      # no record: config order
    started = []
    monkeypatch.setitem(cli.PER_SITE, "publish-index", lambda ctx, site: started.append(site.domain) or {"n": site.domain})
    monkeypatch.setattr(cli, "SITE_WORKERS", 1)
    ctx = Ctx(cfg=Config(sites=sites, owner="owner", auto_fix=[]), day=DAY, drafter=None, log=lambda *a: None)
    out = cli.run_step("publish-index", ctx, sites, SimpleNamespace())
    assert started[0] == "s3.com"
    assert [k for k in out if k.endswith(".com")] == [s.domain for s in sites]
    assert all(out[s.domain]["n"] == s.domain for s in sites)


# ---------------- C28.H: publish-index's URL Inspection calls share the property's daily quota ----------------

def test_publish_index_inspections_stay_inside_the_quota_room_and_are_recorded(tmp_path, monkeypatch):
    from test_quality_2026 import SITE as XS, _ctx
    from aeo import coord
    from aeo.config import norm_url
    from aeo.discover import Robots, SitemapEntry
    from aeo.modules import publish_index
    monkeypatch.setattr(store, "ROOT", tmp_path)
    day = date(2026, 12, 11)
    urls = [f"https://example.com/{c}/" for c in "abc"]
    lm = "2026-11-20T10:00:00+00:00"
    store.write_json(store.data("publish", "example.com.json"),
                     {"last_run": "2026-12-10T15:00:00+00:00", "known": {norm_url(u): lm for u in urls},
                      "inspect": {u: "2026-12-10" for u in urls}})
    spent, leased, inspected = [], [], []

    class Co:
        def inspect_room(self, domain, today=None):
            return SimpleNamespace(left=2, used={})

        def lease(self, domain, kind, items, **k):
            leased.extend(items)

        def record(self, domain, kind, items, day=None):
            spent.extend(items)

        def __getattr__(self, name):          # anything else (IndexNow): nothing to send in this run
            return lambda *a, **k: SimpleNamespace(go=False, why="")

    monkeypatch.setattr(coord, "_RUN", Co())
    monkeypatch.setattr(publish_index, "read_robots", lambda site: Robots(status=200))
    monkeypatch.setattr(publish_index, "read_sitemaps", lambda site, robots: {u: SitemapEntry(u, lm) for u in urls})
    monkeypatch.setattr(publish_index, "inspect", lambda site, u, log=print: inspected.extend(u) or {x: "indexed" for x in u})
    monkeypatch.setattr(publish_index, "publish", lambda ctx, module, site, lines: {"lines": lines})
    publish_index.run(_ctx(day), XS)
    assert inspected == urls[:2] and leased == urls[:2]
    assert [x["url"] for x in spent] == urls[:2]
    assert list(store.read_json(store.data("publish", "example.com.json"))["inspect"]) == [urls[2]]   # waits for room


# ---------------- C28.I: a re-check that can never settle gets a final state, counted as not live ----------------

def test_a_save_past_its_recheck_window_gets_its_last_word_and_stays_not_live(home, monkeypatch):
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-12-01", "url": f"{P}/a/", "fix": "faq_schema", "result": "saved", "rechecked": "2026-12-06",
         "rechecks": 3, "detail": "x; not confirmed on a cache-bypassing fetch on 2026-12-06 (change not on the page)"}])
    monkeypatch.setattr(fixer, "fetch_as", lambda *a, **k: pytest.fail("a closed re-check is not fetched"))
    fixer.recheck_stored(SITE, date(2026, 12, 16))
    rec = store.read_json(store.data("fixes", f"{D}.json"), [])[0]
    assert rec["result"] == "saved" and rec["final_on"] == "2026-12-16"
    assert "re-check window ended" in rec["final"] and "last seen 2026-12-06: change not on the page" in rec["final"]
    v = outcomes.verification(D)["total"]
    assert v["writes"] == 1 and v["live"] == 0 and v["final"] == 1
    fixer.recheck_stored(SITE, date(2026, 12, 17))           # nothing looks again, nothing is written twice
    assert store.read_json(store.data("fixes", f"{D}.json"), [])[0]["final_on"] == "2026-12-16"


def test_a_refresh_saved_without_expect_is_closed_not_rechecked_forever(home, monkeypatch):
    from aeo.modules import refresh
    item = {"id": "r-1-20261130", "url": f"{P}/a/", "status": "published",
            "result": {"status": "saved", "date": "2026-11-30", "detail": "saved; live page 403"}}
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-11-30", "url": f"{P}/a/", "fix": "refresh", "result": "saved", "detail": "r-1-20261130: 15 edits"}])
    monkeypatch.setattr(refresh, "recheck", lambda url: pytest.fail("nothing to look for"))
    out = refresh.recheck_saved(SITE, DAY, items=[item])
    assert out["final"] == 1 and "expect" in item["result"]["final"] and item["result"]["status"] == "saved"
    row = store.read_json(store.data("fixes", f"{D}.json"), [])[0]
    assert row["result"] == "saved" and "expect" in row["final"]
    assert outcomes.verification(D)["total"]["final"] == 1


# ---------------- C28.J: the corpus reads only what changed ----------------

def test_the_corpus_reads_only_changed_posts_and_rereads_when_unsure(home):
    from datetime import datetime, timedelta, timezone
    from aeo import corpus as wpcorpus
    from test_fixer_v6 import FakeWP, _post, _summary
    now = datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc)
    same = [_post(i, f"p{i}", f"<p>Post {i}.</p>", "2026-12-08T10:00:00") for i in range(1, 31)]
    wp = FakeWP(same)
    wpcorpus.sync(wp, "example.com", _summary, now=now)
    # next day: one post edited; the other 29 keep the date of the day before (inside the old one-day window)
    edited = dict(same[0], raw="<p>Post 1 edited.</p>", modified="2026-12-08T18:00:00", modified_gmt="2026-12-08T18:00:00")
    undated = dict(same[1], modified="", modified_gmt="")
    wp.posts = [edited, undated] + same[2:]
    wp.calls.clear()
    c = wpcorpus.sync(wp, "example.com", _summary, now=now + timedelta(days=1))
    assert c.stats["read"] == 2 and c.stats["changed"] == 2          # the edit, and the post whose date is unknown
    assert wp.calls == ["post_index", ("by_ids", "posts", [1, 2])]
    assert len(c.posts) == 30 and c.raw["posts:1"] == "<p>Post 1 edited.</p>"


# ---------------- C28.K: sitemap-drop research goes on its row; newer evidence wins ----------------

def _drop_setup(research_day, cause="noindex"):
    urls = [f"{P}/gone-{i}/" for i in range(4)]
    store.write_json(store.data("crawl", f"{D}.json"), {"updated": "2026-12-11", "sitemap_urls": ["a.com/kept/"],
                                                      "sitemap_complete": True})
    store.write_json(store.data("crawl", f"{D}-rows.json"), {f"{urls[0]}|Googlebot": {"status": 404, "final_url": urls[0]}})
    store.write_json(store.data("research", D, "sitemap-drops.json"), {"updated": research_day, "urls": [
        {"url": u, "day": research_day, "http": 200, "robots": "noindex", "cause": cause} for u in urls]})
    row = store.add_action(D, "pages left the sitemap: confirm", "crawler monitor", "owner", when=date(2026, 12, 1),
                           key=f"crawler sitemap_drop {D}", link=urls[0])[0]
    store.update_action(row["id"], examples=[{"url": urls[0], "ua": ""}, {"url": urls[1], "ua": ""}])
    return row, urls


def test_todays_crawl_wins_over_older_research_and_every_finding_is_on_the_row(home):
    from aeo.modules import crawler
    row, urls = _drop_setup("2026-12-10")
    crawler.close_desired_drops(SITE, DAY)
    r = next(x for x in store.actions() if x["id"] == row["id"])
    assert f"{urls[0]} (unpublished (HTTP 404))" in r["evidence"]            # the crawl of 12-11, not the 12-10 noindex
    assert f"{urls[1]} (noindex, researched 2026-12-10)" in r["evidence"]
    assert [c["url"] for c in r["drop_causes"]] == urls and r["drop_causes"][1]["cause"] == "noindex"


def test_research_past_its_freshness_is_not_a_cause(home):
    from aeo.modules import crawler
    row, urls = _drop_setup("2026-12-01")
    crawler.close_desired_drops(SITE, DAY)
    r = next(x for x in store.actions() if x["id"] == row["id"])
    assert "researched" not in str(r.get("evidence")) and not r.get("drop_causes")


# ---------------- C28.L: reports of rows closed long ago are deleted ----------------

def test_housekeeping_deletes_reports_whose_rows_closed_over_30_days_ago(home):
    from aeo import execution, housekeeping
    old = store.add_action(D, "old ask", "publish-to-index", "owner", when=date(2026, 10, 1))[0]
    shared = store.add_action(D, "shared ask", "publish-to-index", "owner", when=date(2026, 10, 1))[0]
    still = store.add_action(D, "open ask", "publish-to-index", "owner", when=date(2026, 10, 1))[0]
    store.close_action(old["id"], date(2026, 10, 20), "done by hand")
    store.close_action(shared["id"], date(2026, 10, 20), "done by hand")
    for name, rid in (("seo-title-1.json", old["id"]), ("noindex-lift.json", shared["id"]), ("noindex-lift.json", still["id"]),
                      ("orphan.json", None)):
        store.write_json(store.data("prepared", D, name), {"updated": "2026-10-10", "row": rid})
        if rid:
            execution.record(D, rid, "prepare.x", date(2026, 10, 10), "done", "x", f"data/prepared/{D}/{name}")
    out = housekeeping.run(DAY, log=lambda *a: None)
    assert out["reports"] == 1
    assert not store.data("prepared", D, "seo-title-1.json").exists()
    assert store.data("prepared", D, "noindex-lift.json").exists()      # one of its rows is open
    assert store.data("prepared", D, "orphan.json").exists()            # no record names it: kept
