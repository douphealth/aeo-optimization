"""Engine v14 (docs/engine-contracts.md C24): the owner queue routed to the engine. Fix kinds that exist, pages about
the site not asked article fixes, brand spellings, one noindexed-post ask, titles on for missing/cut-off only, stale
rows closed from stored data, grounded SEO fields written without a paste ask, groups for human work, the engine's own
read-only checks, rows that take their source's current words, and the fixer's re-checks and run notes. No network."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from aeo import priority, routing, store
from aeo.config import Config, Site, load
from aeo.modules import Ctx, crawler, entity, fixer, lost_citation, monetize, publish_index, refresh, seo_auto, updates

D = "a.com"
P = "https://a.com"
SITE = Site(domain=D, name="A Site", brand_names=["A Site"])
DAY = date(2026, 12, 9)
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (False, ""))
    monkeypatch.delenv("WP_AUTH_A_COM", raising=False)
    return tmp_path


def cfg(auto=(), owner="owner") -> Config:
    return Config(sites=[SITE], owner=owner, auto_fix=list(auto))


def _add(action, source, owner="owner", **kw):
    return store.add_action(D, action, source, owner, when=kw.pop("when", date(2026, 12, 1)), **kw)[0]


def _rows() -> dict[int, dict]:
    return {r["id"]: r for r in store.actions()}


def _ready():
    """The fixer reached the site lately (priority.fixer_ready) and its helper keeps dates."""
    store.write_json(store.data("fixes", f"{D}.json"), [{"date": "2026-12-08", "url": f"{P}/x/", "fix": "internal_links", "result": "live"}])


def _run(step: str, res: dict, day: str = "2026-12-08", slot: str = "morning") -> None:
    store.write_json(store.data("runs", f"{day}-{slot}.json"), {"day": day, "slot": slot, "steps": {step: {D: res}}})


# ---------------- 1. fix kinds that exist; safety gates that passed 0 pages ----------------

@pytest.mark.parametrize("text,source,kind", [
    ("shorten the title on 2 new/updated page(s), e.g. /a/", "publish-to-index", "seo_title"),
    ("add a meta description on 1 new/updated page(s), e.g. /a/", "publish-to-index", "seo_description"),
    ("shorten the meta description on 3 new/updated page(s), e.g. /a/", "publish-to-index", "meta_trim"),
    ("fix 2 broken internal link(s), e.g. /x/ on 1 new/updated page(s), e.g. /a/", "publish-to-index", "internal_404"),
    ("10 URLs are unknown to Google or not crawled yet: add links to them", "index:discovery", "internal_links"),
    ("noindex or merge the 40 weakest posts", "index:concentrate", "prune_noindex"),
    ("301-merge the 9 live posts outside the sitemap into their twins", "triage:noindex", "consolidate"),
])
def test_rows_map_to_the_auto_fix_kinds_sites_have(text, source, kind):
    assert priority.fix_kind({"source": source, "action": text}) == kind


def test_a_meta_description_row_is_the_engines_where_seo_description_is_on(home, monkeypatch):
    _ready()
    monkeypatch.setattr(seo_auto, "candidates", lambda site, day, kinds, allowed=None, why=None: (
        [{"url": f"{P}/a/", "reasons": {"seo_description": ["missing"]}}], {}))
    row = _add("add a meta description on 1 new/updated page(s), e.g. /a/", "publish-to-index", link=f"{P}/a/",
               key="publish add a meta description")
    priority.apply(cfg(auto=("seo_description",)), DAY)
    r = _rows()[row["id"]]
    assert r["executor"] == "auto" and r["owner"] == "agent" and "seo_description" in r["route"]


def test_concentrate_is_watched_with_the_gate_counts_when_prune_and_consolidate_passed_nothing(home):
    _ready()
    row = _add("noindex or merge the 40 weakest posts", "index:concentrate")
    _run("prune", {"planned": 0, "applied": 0, "skipped": {"edited within 90 days": 30, "GA4/Bing visits": 12, "20+ impressions": 5}})
    _run("consolidate", {"planned": 0, "applied": 0, "skipped": {"no similar pair": 7}}, slot="afternoon")
    priority.apply(cfg(auto=("prune_noindex", "consolidate")), DAY)
    r = _rows()[row["id"]]
    assert r["executor"] == "info" and r["owner"] == "watch"
    assert "0 pages passed its gates" in r["route"] and "edited within 90 days 30" in r["route"]


# ---------------- 2. pages about the site are not asked article fixes ----------------

@pytest.mark.parametrize("url,kind,asked", [
    (f"{P}/", "add Article/BlogPosting schema", False),
    (f"{P}/blog/", "set an og:image", False),
    (f"{P}/blog-articles/", "use exactly one H1", False),
    (f"{P}/disclaimer/", "set an og:image", False),
    (f"{P}/disclaimer/", "add a meta description", False),   # a trust page: seo_auto skips it too
    (f"{P}/", "shorten the meta description", True),
    (f"{P}/disclaimer/", "remove noindex", False),
    (f"{P}/how-to-grow-basil/", "add Article/BlogPosting schema", True),
    (f"{P}/", "restore HTTP 200", True),                     # indexability is asked everywhere
])
def test_article_only_fixes_are_not_asked_of_pages_about_the_site(url, kind, asked):
    assert publish_index.applies(kind, url) is asked


def test_a_tool_is_known_by_its_last_segment_and_its_structured_data():
    assert not publish_index.applies("add Article/BlogPosting schema", f"{P}/promptgrade/", ["WebApplication", "WebPage"])
    assert publish_index.applies("add Article/BlogPosting schema", f"{P}/promptgrade/")          # types unknown: asked
    assert publish_index.applies("set an og:image", f"{P}/bmi-calculator/", ["Article", "WebPage"])   # an article
    for path in ("/house-numerology-calculator-guide/", "/fitness-and-health-calculators/bmi-reduction-tips/"):
        assert publish_index.page_type(P + path, ["WebPage"]) == ""


# ---------------- 3. brand spellings, a Person publisher, entity keys ----------------

def test_brand_spellings_are_one_name():
    s = Site(domain="mysticaldigits.com", name="Mystical Digits", brand_names=["Mystical Digits"])
    for n in ("MysticalDigits.com", "mysticaldigits", "Mystical  Digits", "MYSTICAL-DIGITS"):
        assert entity.same_brand(n, s)
    assert not entity.same_brand("Mystic Numbers", s)
    g = Site(domain="gearuptofit.com", name="GearUpToFit", brand_names=["GearUpToFit"])
    assert entity.same_brand("Gear Up to Fit", g)


def test_entity_keys_carry_rows_about_surfaces_the_run_could_not_read(home):
    prof = _add('set description on profile x.com to "A Site makes things"', "entity audit", link="https://x.com/asite")
    about = _add('set description on about to "A Site makes things"', "entity audit", link=f"{P}/about/")
    keys = entity.current_keys(SITE, [], [{"surface": "profile x.com", "url": "https://x.com/asite"}])["current_keys"]["entity audit"]
    assert prof["key"] in keys and about["key"] not in keys          # the blocked profile stays, the read page is swept
    assert entity.current_keys(SITE, [], [])["current_keys"]["entity audit"] == []     # nothing current: the sweep closes all


def test_open_name_rows_that_are_spellings_close(home):
    s = Site(domain=D, name="Plantastic Haven", brand_names=["Plantastic Haven"])
    row = store.add_action(D, 'set name on homepage schema to "Plantastic Haven"', "entity audit", "Eng", when=DAY)[0]
    pub = store.add_action(D, 'set publisher on homepage schema to "Organization"', "entity audit", "owner", when=DAY)[0]
    store.write_json(store.data("entity", f"{D}.json"), {"conflicts": [
        {"field": "name", "theirs": "PlantasticHaven"}, {"field": "publisher", "theirs": 'Person "Ann"'}]})
    assert routing.close_brand_spellings(s, DAY) == 2
    assert _rows()[row["id"]]["status"] == "done" and _rows()[pub["id"]]["status"] == "done"


# ---------------- 4. one noindexed-post population ----------------

def test_already_noindexed_posts_are_watched_and_twins_go_to_consolidate(home):
    store.write_json(store.data("triage", f"{D}.json"), {"noindex_review": {"checked": "2026-12-08", "groups": {
        "lift_noindex": {"count": 0}, "gone_410": {"count": 12},
        "merge_301": {"count": 1, "urls": [{"url": f"{P}/old-twin/", "into": f"{P}/twin/"}]}}}})
    r410 = _add("410 them, or keep them noindexed: 12 posts", "triage:noindex")
    live = _add("12 noindexed posts are live", "index:noindex_live")
    priority.apply(cfg(), DAY)
    assert _rows()[r410["id"]]["executor"] == "info" and _rows()[live["id"]]["executor"] == "info"
    assert "consolidate as candidates" in _rows()[live["id"]]["route"]
    from aeo.modules import consolidate
    assert consolidate.triage_twins(D) == {(consolidate.norm_url(f"{P}/old-twin/"), consolidate.norm_url(f"{P}/twin/"))}


def test_the_noindex_population_asked_three_ways_is_one_row(home):
    a = _add("lift noindex (and list in the sitemap) on the 8 live posts outside the sitemap", "triage:noindex")
    b = _add("8 noindexed posts are live", "index:noindex_live")
    c = _add("Bing finds 20 pages outside the sitemap", "bing:bing_outside_sitemap")
    priority.apply(cfg(), DAY)
    rows = _rows()
    lead = next(r for r in rows.values() if r["source"] == "group:noindex")
    assert set(lead["members"]) == {a["id"], b["id"], c["id"]}
    assert lead["action"].startswith("lift noindex") and "3 rows merged" in lead["action"]
    for m in (a, b, c):
        assert rows[m["id"]]["grouped_into"] == lead["id"] and rows[m["id"]]["status"] == "open"
        assert not priority.doable(rows[m["id"]])


# ---------------- 5. seo_title for missing or cut-off titles ----------------

def test_seo_title_is_on_for_helper_sites_for_missing_and_truncated_only():
    c = load(ROOT / "sites.yaml")
    helper = [s for s in c.sites if "seo_description" in c.fixes_for(s)]
    assert helper and all("seo_title" in c.fixes_for(s) for s in helper)
    assert seo_auto.kind_reasons(c, "seo_title") == ("missing", "truncated")
    assert seo_auto.kind_reasons(c, "seo_description") == ("missing", "truncated")
    assert set(seo_auto.HOLD_SAFE) == {"missing", "truncated"}


def test_descriptions_meta_trim_could_not_cut_are_left_to_seo_description(home):
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-12-05", "url": f"{P}/a/", "fix": "meta_trim", "result": "skipped", "detail": "no hand-set description"},
        {"date": "2026-12-05", "url": f"{P}/b/", "fix": "meta_trim", "result": "skipped", "detail": "the description is already 150 characters"},
        {"date": "2026-12-05", "url": f"{P}/c/", "fix": "meta_trim", "result": "skipped", "detail": "no sentence or clause end"},
        {"date": "2026-12-06", "url": f"{P}/c/", "fix": "meta_trim", "result": "live", "detail": "cut"}])
    assert seo_auto.meta_trim_left(D) == {seo_auto.norm_url(f"{P}/a/")}


# ---------------- 6. stale rows closed from stored data ----------------

def test_the_wp_auth_ask_closes_once_the_fixer_writes_and_nothing_waits(home):
    _ready()
    row = _add("Add the WP_AUTH_A_COM secret so approved content refreshes can publish", "refresh")
    _run("refresh", {"waiting": 0})
    priority.apply(cfg(), DAY)
    assert _rows()[row["id"]]["status"] == "done"


def test_llms_rows_close_as_a_retired_check(home):
    row = _add("add to llms.txt on 3 new/updated page(s), e.g. /a/", "publish-to-index", link=f"{P}/a/", key="publish add to llms.txt")
    assert publish_index.reconcile_rows(SITE, DAY, log=lambda *_: None)["closed"] == 1
    assert _rows()[row["id"]]["status"] == "done"


def test_a_publish_row_takes_its_still_failing_pages_and_closes_when_they_pass(home):
    store.prepend_section(D, "Changelog", [
        f"- 2026-12-03 published {P}/a/; checked; fixes: restore HTTP 200",
        f"- 2026-12-03 published {P}/b/; checked; fixes: restore HTTP 200"])
    row = _add("restore HTTP 200 on 2 new/updated page(s), e.g. /a/", "publish-to-index", link=f"{P}/a/", key="publish restore HTTP 200")
    store.write_json(store.data("crawl", f"{D}.json"), {"updated": "2026-12-08", "last_checked": {publish_index.norm_url(f"{P}/a/"): "2026-12-08"}})
    store.write_json(store.data("crawl", f"{D}-rows.json"), {f"{P}/a/|Googlebot": {"status": 200, "robots": ""}})
    out = publish_index.reconcile_rows(SITE, DAY, log=lambda *_: None)
    r = _rows()[row["id"]]
    assert out["updated"] == 1 and r["urls"] == [f"{P}/b/"] and r["status"] == "open"     # /a/ answers 200 now
    store.write_json(store.data("crawl", f"{D}-rows.json"), {f"{P}/a/|Googlebot": {"status": 200}, f"{P}/b/|Googlebot": {"status": 200}})
    store.write_json(store.data("crawl", f"{D}.json"), {"updated": "2026-12-08"})
    assert publish_index.reconcile_rows(SITE, DAY, log=lambda *_: None)["closed"] == 1


def test_sitemap_drops_close_when_every_example_left_on_purpose(home):
    row = store.add_action(D, "put the URLs back in the sitemap on 3 page(s)", crawler.CRAWLER_SOURCE, "owner", when=DAY,
                           key=f"crawler sitemap_drop {D}")[0]
    with store.LOCK:
        rows = store.actions()
        rows[-1]["examples"] = [{"url": f"{P}/cookie-policy"}, {"url": f"{P}/pruned"}, {"url": f"{P}/kept"}]
        store.save_actions(rows)
    store.write_json(store.data("crawl", f"{D}.json"), {"sitemap_urls": ["a.com/kept"], "sitemap_complete": True})
    store.write_json(store.data("prune", f"{D}.json"), [{"url": f"{P}/pruned", "result": "noindexed"}])
    assert crawler.close_desired_drops(SITE, DAY) == 1 and _rows()[row["id"]]["status"] == "done"
    assert crawler.drop_desired(f"{P}/privacy-policy/") and not crawler.drop_desired(f"{P}/live-post/", None, {"status": 404})


def test_a_dropped_page_answering_404_asks_the_owner_to_confirm(home):
    row = store.add_action(D, "put the URLs back in the sitemap on 1 page(s)", crawler.CRAWLER_SOURCE, "owner", when=DAY,
                           key=f"crawler sitemap_drop {D}")[0]
    with store.LOCK:
        rows = store.actions()
        rows[-1]["examples"] = [{"url": f"{P}/best-snap-traps"}]
        store.save_actions(rows)
    store.write_json(store.data("crawl", f"{D}.json"), {"sitemap_urls": [], "sitemap_complete": True})
    store.write_json(store.data("crawl", f"{D}-rows.json"), {f"{P}/best-snap-traps|Googlebot": {"status": 404}})
    assert crawler.close_desired_drops(SITE, DAY) == 0
    r = _rows()[row["id"]]
    assert r["status"] == "open" and r["action"].startswith("unpublished or noindexed: confirm") and "HTTP 404" in r["action"]


def test_a_live_indexable_page_out_of_the_sitemap_stays_a_regression(home):
    store.add_action(D, "put the URLs back in the sitemap on 1 page(s)", crawler.CRAWLER_SOURCE, "owner", when=DAY,
                     key=f"crawler sitemap_drop {D}")
    with store.LOCK:
        rows = store.actions()
        rows[-1]["examples"] = [{"url": f"{P}/live-post"}]
        store.save_actions(rows)
    store.write_json(store.data("crawl", f"{D}.json"), {"sitemap_urls": [], "sitemap_complete": True})
    store.write_json(store.data("crawl", f"{D}-rows.json"), {f"{P}/live-post|Googlebot": {"status": 200, "robots": ""}})
    assert crawler.close_desired_drops(SITE, DAY) == 0


# ---------------- 7. approved SEO fields: grounded, written through the helper ----------------

PAGE = ("<h1>Philodendron Light Requirements</h1><p>Philodendrons need bright, indirect light. Most philodendrons grow "
        "well near an east window. Direct afternoon sun burns the leaves, and low light makes the stems leggy.</p>")


class FakeWP:
    def __init__(self, live=None):
        self.live = live or {"title": "", "description": ""}
        self.writes = []
        self.last_modified = None

    def helper_features(self):
        return frozenset({"seo_meta", "keep_modified"})

    def get_seo_meta(self, kind, pid):
        return dict(self.live)

    def set_seo_meta(self, kind, pid, title=None, description=None, keep_modified=False):
        self.writes.append({"title": title, "description": description})
        self.live.update({k: v for k, v in (("title", title), ("description", description)) if v is not None})
        return True

    def rendered(self, kind, pid):
        return PAGE


def _approved(title, desc):
    return {"id": "r-1", "url": f"{P}/philodendron-light-requirements/", "status": "published", "approved": {"by": "owner"},
            "result": {"post_id": 7, "kind": "posts"}, "manual": [f"title → {title}", f"description → {desc}"],
            "seo_title": title, "meta_description": desc, "seo_current": {"title": "", "meta_description": ""}, "events": []}


def test_approved_seo_fields_grounded_in_the_page_are_written_without_a_paste_ask(home, monkeypatch):
    from aeo.modules import seo_meta as SM
    monkeypatch.setattr(SM.fixer, "judge", lambda rec, live: rec.update(result="live"))
    monkeypatch.setattr(SM, "fetch_as", lambda *a, **k: SimpleNamespace(status=200, text=PAGE, headers={}))
    wp = FakeWP()
    rec = _approved("Philodendron Light Requirements", "Most philodendrons grow well near an east window. Direct afternoon sun burns the leaves, and low light makes the stems leggy.")
    ctx = Ctx(cfg=cfg(), day=DAY, drafter=None, log=lambda *a: None)
    assert refresh.seo_meta(ctx, SITE, rec, wp, apply=True) == "written"
    assert wp.writes and rec["seo_meta"]["by"] == "engine (grounded)" and rec["manual"] == []
    fx = store.read_json(store.data("fixes", f"{D}.json"), [])
    assert fx[-1]["fix"] == "seo_meta" and fx[-1]["backup"] and fx[-1]["result"] == "live"
    assert not [r for r in store.actions() if r["status"] == "open"]


def test_an_approved_field_with_a_new_fact_stays_with_the_owner_and_says_why(home):
    wp = FakeWP()
    rec = _approved("Philodendron Light: 37 Tested Windows", "Philodendrons need bright, indirect light.")
    assert refresh.seo_meta(Ctx(cfg=cfg(), day=DAY, drafter=None, log=lambda *a: None), SITE, rec, wp, apply=True) == "action"
    row = next(r for r in store.actions() if r["status"] == "open")
    assert not wp.writes and "not written by the engine: title" in row["evidence"]


def test_a_paste_row_is_the_engines_unless_grounding_refused_it(home):
    _ready()
    _run("refresh", {"waiting": 0, "helper_seo_meta": True})
    row = _add("Paste the approved SEO fields for https://a.com/p/ in the SEO plugin: x", "refresh")
    bad = _add("Paste the approved SEO fields for https://a.com/q/ in the SEO plugin: y", "refresh",
               evidence="refresh r-2 published without them · not written by the engine: title: a number not on the page")
    priority.apply(cfg(), DAY)
    assert _rows()[row["id"]]["executor"] == "auto"
    assert _rows()[bad["id"]]["executor"] == "owner" and "a number not on the page" in _rows()[bad["id"]]["route"]


# ---------------- 8. watch rows and groups ----------------

def test_counts_with_no_action_are_watched(home):
    ids = [_add("Bing indexes 900 URLs for 300 in the sitemap", "bing:bing_bloat")["id"],
           _add("3 utility pages in the sitemap", "index:utility_in_sitemap")["id"],
           _add("a sitemap Google stopped reading", "index:sitemap_stale")["id"],
           _add("sitemap errors in Search Console", "index:sitemap_errors")["id"]]
    priority.apply(cfg(), DAY)
    assert all(_rows()[i]["executor"] == "info" and _rows()[i]["owner"] == "watch" for i in ids)


def test_monetization_ideas_are_one_row_per_site_and_dissolve_when_one_is_left(home):
    a = _add("add 2-3 recommended products on /a/", "monetization", link=f"{P}/a/")
    b = _add("add an opt-in on /b/", "monetization", link=f"{P}/b/")
    priority.apply(cfg(), DAY)
    lead = next(r for r in _rows().values() if r["source"] == "group:monetization")
    assert lead["owner"] == "owner" and lead["members"] and {m["id"] for m in lead["member_rows"]} == {a["id"], b["id"]}
    assert f"#{a['id']}" in lead["evidence"] and _rows()[a["id"]]["owner"] == "grouped"
    store.close_action(b["id"], DAY, "done by hand")
    priority.apply(cfg(), DAY)
    rows = _rows()
    assert rows[lead["id"]]["status"] == "done" and "dissolved" in rows[lead["id"]]["evidence"]
    assert "grouped_into" not in rows[a["id"]] and rows[a["id"]]["owner"] == "owner"


def test_content_needing_first_hand_facts_is_one_backlog_row_and_held_members_count(home, monkeypatch):
    q = _add("add a specific answer for these 9 questions to /a/", "seo:questions")
    rq = _add("rising query 'x' on /b/", "gsc:rising_query")
    dec = _add("Check /c/ for recent edits; refresh content for 'y'", "gsc:declining_page")
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (True, "core update rolling out"))
    priority.apply(cfg(), DAY)
    rows = _rows()
    lead = next(r for r in rows.values() if r["source"] == "group:content")
    assert set(lead["members"]) == {q["id"], rq["id"], dec["id"]} and rows[dec["id"]]["held"] and not lead.get("held")


def test_bulk_date_rows_are_one_watch_row(home):
    store.add_action("a.com", "stop bulk date changes: 40 posts", "quality", "owner", when=DAY)
    store.add_action("b.com", "stop bulk date changes: 12 posts", "quality", "owner", when=DAY)
    c = Config(sites=[SITE, Site(domain="b.com", name="B")], owner="owner", auto_fix=[])
    priority.apply(c, DAY)
    lead = next(r for r in store.actions() if r["source"] == "group:bulk-dates")
    assert lead["executor"] == "info" and lead["owner"] == "watch" and len(lead["members"]) == 2


def test_the_update_ask_takes_the_engines_page_list(home):
    store.write_json(store.data("google", "impact", "U1", f"{D}.json"), {"pages": [
        {"url": f"{P}/spider/", "pre_clicks": 136, "post_clicks": 5}, {"url": f"{P}/drip/", "pre_clicks": 52, "post_clicks": 1}]})
    row = _add(f"Core update: clicks per day fell 87%. {routing.OLD_UPDATE_ASK} with Google's helpful-content questions",
               "updates", key="google-update-U1", evidence="Search Console 328 vs 11")
    assert routing.reword_update_rows(SITE, DAY) == 1
    r = _rows()[row["id"]]
    assert routing.OLD_UPDATE_ASK not in r["action"] and "/spider/ 136→5" in r["evidence"] and r["history"]


# ---------------- 9. the engine's own read-only checks ----------------

def test_affiliate_links_are_checked_by_the_engine_not_asked(monkeypatch):
    aff = {"tracked": True, "zero_click": [{"url": f"{P}/a/", "sessions": 266, "affiliate_links": 2}]}
    items = monetize.clicks_items(SITE, aff, check=lambda u: {"checked": 2, "live": 1, "dead": [{"url": "https://amzn.to/x", "status": 404}],
                                                              "unknown": 0, "day": "2026-12-09"})
    assert items[0]["action"].startswith("replace the 1 dead affiliate link") and "amzn.to/x (404)" in items[0]["issue"]
    items = monetize.clicks_items(SITE, aff, check=lambda u: {"checked": 2, "live": 2, "dead": [], "unknown": 0, "day": "2026-12-09"})
    assert not items[0]["action"].startswith("check the affiliate links")


def test_link_liveness_is_read_only_and_paced(monkeypatch):
    calls, slept = [], []
    page = SimpleNamespace(status=200, is_html=True, text='<a href="https://amzn.to/a">a</a><a href="https://amzn.to/b">b</a>', headers={})

    def fake(url, head=False, follow=True, **k):
        if url.endswith("/robots.txt"):
            return SimpleNamespace(status=404, text="", headers={})
        calls.append(("HEAD" if head else "GET", url, follow))
        if url == f"{P}/a/":
            return page
        return SimpleNamespace(status=404 if url.endswith("/b") else 302, headers={})
    monkeypatch.setattr("aeo.http.fetch", fake)
    monkeypatch.setattr("time.sleep", lambda s: slept.append(s))
    out = monetize.link_liveness(SITE, f"{P}/a/", DAY)
    assert out["checked"] == 2 and out["live"] == 1 and out["dead"] == [{"url": "https://amzn.to/b", "status": 404}]
    # Amazon links: one HEAD that does not follow the redirect (no click in Associates reports), never a GET
    assert [c for c in calls[1:]] == [("HEAD", "https://amzn.to/a", False), ("HEAD", "https://amzn.to/b", False)]
    assert slept == [monetize.LIVENESS_PAUSE]


@pytest.mark.parametrize("status", [403, 429])
def test_a_refused_or_rate_limited_link_is_unknown_and_not_retried(monkeypatch, status):
    calls = []
    page = SimpleNamespace(status=200, is_html=True, text='<a href="https://www.shareasale.com/r.cfm?b=1">x</a>', headers={})

    def fake(url, head=False, follow=True, **k):
        if url.endswith("/robots.txt"):
            return SimpleNamespace(status=200, text="User-agent: *\nAllow: /\n", headers={})
        calls.append(url)
        return page if url == f"{P}/a/" else SimpleNamespace(status=status, headers={})
    monkeypatch.setattr("aeo.http.fetch", fake)
    monkeypatch.setattr("time.sleep", lambda s: None)
    out = monetize.link_liveness(SITE, f"{P}/a/", DAY)
    assert out["dead"] == [] and out["unknown"] == 1 and len(calls) == 2


def test_a_link_robots_txt_disallows_is_not_fetched(monkeypatch):
    calls = []
    page = SimpleNamespace(status=200, is_html=True, text='<a href="https://www.shareasale.com/r.cfm?b=1">x</a>', headers={})

    def fake(url, head=False, follow=True, **k):
        if url.endswith("/robots.txt"):
            return SimpleNamespace(status=200, text="User-agent: *\nDisallow: /r.cfm\n", headers={})
        calls.append(url)
        return page
    monkeypatch.setattr("aeo.http.fetch", fake)
    out = monetize.link_liveness(SITE, f"{P}/a/", DAY)
    assert calls == [f"{P}/a/"] and out["robots_disallowed"] == 1 and out["checked"] == 0


def test_an_unreadable_outbound_clicks_setting_is_watched_not_asked():
    aff = {"tracked": False, "sessions": 1125}
    items = monetize.clicks_items(SITE, aff, setting=lambda: {"enabled": None, "why": "no service account in this run"})
    assert items[0]["watch"] and items[0]["impact"] == 0.0 and not items[0]["action"].startswith("check GA4")
    assert monetize.clicks_items(SITE, aff, setting=lambda: {"enabled": True}) == []


def test_a_lost_ai_landing_page_is_checked_by_the_engine(home, monkeypatch):
    row = _add("check /a/ still answers the question AI assistants sent readers for (indexed, readable, last edit unknown)",
               "lost-citation alert", link=f"{P}/a/")
    monkeypatch.setattr(lost_citation, "page_check", lambda u: {"ok": True, "problem": "", "note": "Googlebot 200, indexable"})
    assert lost_citation.recheck_asks(SITE, DAY) == 1 and _rows()[row["id"]]["status"] == "done"


def test_stale_verdict_pages_are_link_targets_whatever_their_length():
    from aeo.modules import links
    from aeo.searchdata import SearchData
    rows = {f"a.com/p{i}": {"url": f"{P}/p{i}/", "status": 200, "kind": "article", "inlinks": 3, "affiliate_links": 0, "words": 900,
                            "title": f"Basil Growing Guide Part {i}", "h1": "", "links": []} for i in range(6)}
    rows["a.com/short"] = {"url": f"{P}/short/", "status": 200, "kind": "article", "inlinks": 0, "affiliate_links": 0, "words": 250,
                           "title": "Basil Seed Spacing", "h1": "", "links": []}
    rows["a.com/thin"] = {"url": f"{P}/thin/", "status": 200, "kind": "article", "inlinks": 0, "affiliate_links": 0, "words": 250,
                          "title": "Basil Pot Drainage", "h1": "", "links": []}
    idx = {"pages": [{"url": f"{P}/short/", "bucket": "stale", "words": 250},
                     {"url": f"{P}/thin/", "bucket": "crawled", "words": 250}]}
    res = links.plan(SITE, rows, SearchData(domain=D), idx, {}, {})
    reasons = {s["target"]: s.get("reason", "") for s in res["suggestions"]}
    assert "not indexed (stale)" in reasons.get(f"{P}/short/", "")       # a stale verdict is a target whatever its length
    assert "not indexed" not in reasons.get(f"{P}/thin/", "")            # a short crawled page is not


# ---------------- 10. rows take their source's current words ----------------

def test_a_row_raised_again_takes_the_new_words_and_pages_and_keeps_the_old(home):
    r1, _ = store.add_action(D, "shorten the title on 2 new/updated page(s), e.g. /a/", "publish-to-index", "Eng",
                             key="publish shorten the title", when=date(2026, 12, 1), urls=[f"{P}/a/", f"{P}/b/"], evidence="2 pages")
    r2, created = store.add_action(D, "shorten the title on 5 new/updated page(s), e.g. /c/", "publish-to-index", "Eng",
                                   key="publish shorten the title", when=DAY, urls=[f"{P}/c/"], evidence="5 pages", link=f"{P}/c/")
    assert not created and r2["id"] == r1["id"] and r2["action"].startswith("shorten the title on 5") and r2["urls"] == [f"{P}/c/"]
    assert r2["history"][-1]["action"].startswith("shorten the title on 2") and r2["history"][-1]["evidence"] == "2 pages"
    old, _ = store.add_action(D, "shorten the title on 9 new/updated page(s), e.g. /z/", "publish-to-index", "Eng",
                              key="publish shorten the title", when=date(2026, 11, 30))
    assert old["action"].startswith("shorten the title on 5")          # a replayed older day never rewrites a newer row


def test_publish_index_raises_every_kind_with_its_pages(home):
    need = [{"url": f"{P}/p{i}/", "fixes": [f"fix kind {i}"]} for i in range(6)]
    out = publish_index.raise_rows(SITE, DAY, need)
    rows = [r for r in store.actions() if r["source"] == "publish-to-index"]
    assert out["kinds"] == 6 and len(rows) == 6 and all(len(r["urls"]) == 1 for r in rows)     # not only the top 4


# ---------------- 11. the fixer: re-checks, run notes, Related lines ----------------

def test_a_walled_save_is_confirmed_in_wordpress_rendered_content(home, monkeypatch):
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-12-07", "url": f"{P}/a/", "fix": "internal_links", "result": "saved", "post_id": 5, "kind": "posts",
         "target": f"{P}/t/", "anchor": "grow light", "detail": '"grow light" → https://a.com/t/'}])
    monkeypatch.setattr(fixer, "fetch_as", lambda *a, **k: SimpleNamespace(
        status=403, text="<html><head><title>Just a moment...</title></head></html>", headers={"server": "cloudflare"}, error=""))
    monkeypatch.setattr(fixer, "visible", lambda rec, text: "aeo-link" in text)
    wp = SimpleNamespace(rendered=lambda kind, pid: '<p>a <a class="aeo-link" href="https://a.com/t/">grow light</a></p>')
    out = fixer.recheck_stored(SITE, DAY, wp=wp)
    rec = store.read_json(store.data("fixes", f"{D}.json"), [])[0]
    assert out["live"] == 1 and out.get("rest") == 1 and rec["result"] == "live" and rec["verified_by"] == "rest_rendered"


def test_a_plan_only_run_and_held_posts_are_named_in_the_result():
    log = [{"result": "planned"}, {"result": "deferred", "detail": "held: this engine saved this post on 2026-12-09"},
           {"result": "deferred", "detail": "held for sibling: x"}, {"result": "deferred", "detail": "live page answered a bot challenge"}]
    assert fixer.run_notes(log, [], apply=False) == {"held": 2, "plan_only": True}
    assert fixer.run_notes([{"result": "live"}], [], apply=True) == {}


def test_a_skipped_link_says_why_no_related_line_went_in():
    from collections import Counter
    note = fixer.related_note(Counter({"links it already or is full": 3, "held": 1}), 0.41, "Grow lights")
    assert note == "Related line: 4 post(s) at relevance 0.30+ (links it already or is full 3, held 1); best relevance 0.41"
    assert fixer.related_note(Counter(), 0.12, "x").endswith("0 post(s) at relevance 0.30+; best relevance 0.12")


# ---------------- 8. the dashboard shows a group's members, never the members as to-dos ----------------

def test_next_five_shows_a_group_row_with_its_members(tmp_path, monkeypatch):
    from test_dashboard_v4 import SITES_YAML, _build, _render, _write
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "sites.yaml").write_text(SITES_YAML, encoding="utf-8")
    member = {"site": "a.com", "status": "open", "added": "2026-12-01", "owner": "grouped", "executor": "owner", "grouped_into": 30,
              "priority": "P3", "value": None, "unit": None, "confidence": "low", "source": "monetization"}
    rows = [{**member, "id": 31, "action": "MEMBER-ONE add products on /a/", "link": "https://a.com/a/"},
            {**member, "id": 32, "action": "MEMBER-TWO add an opt-in on /b/"},
            {"id": 30, "site": "a.com", "status": "open", "added": "2026-12-09", "owner": "owner", "executor": "owner",
             "source": "group:monetization", "action": "GROUP-ROW Monetization: 2 page ideas", "priority": "P3", "value": 4,
             "unit": "clicks/28d", "confidence": "low", "members": [31, 32], "evidence": "#31 … | #32 …",
             "member_rows": [{"id": 31, "action": "MEMBER-ONE add products on /a/", "link": "https://a.com/a/"},
                             {"id": 32, "action": "MEMBER-TWO add an opt-in on /b/"}]}]
    _write(tmp_path / "data" / "actions.json", rows)
    main = _render(_build(tmp_path), "2026-12-09T08:00:00Z", "today")["views"]["today"]["main"]
    card = main[main.index("Next 5"):main.index("Inbox")]
    assert "GROUP-ROW" in card and "2 rows in this group" in card and "#31 MEMBER-ONE" in card and "#32 MEMBER-TWO" in card
    assert card.count("MEMBER-ONE") == 1                     # listed under its group, never a to-do of its own


def test_the_owners_decision_on_a_group_row_closes_its_members(home):
    a = _add("add 2-3 recommended products on /a/", "monetization", link=f"{P}/a/")
    b = _add("add an opt-in on /b/", "monetization", link=f"{P}/b/")
    other = _add("add an opt-in on /c/", "seo:questions")
    priority.apply(cfg(), DAY)
    lead = next(r for r in _rows().values() if r["source"] == "group:monetization")
    assert store.close_group(lead["id"], DAY, "dismissed by owner via dashboard") == 3
    rows = _rows()
    assert rows[a["id"]]["status"] == rows[b["id"]]["status"] == "done" and rows[a["id"]]["closed_with"] == lead["id"]
    assert rows[other["id"]]["status"] == "open"


# ================ independent review of v14 (D1-D6): reproductions, asserting the correct behaviour ================

# D1: a lost AI landing page the engine could NOT judge (bot wall) is deliberately given to the owner by
# lost_citation.ai_referrals (owner="owner", text unchanged), but routing.route makes every row with that text "auto"
# and priority.apply relabels it "agent": hidden from the owner, and nothing ever does it.
def test_unjudged_lost_landing_page_stays_with_the_owner(home):
    row, _ = store.add_action(D, "check /a/ still answers the question AI assistants sent readers for (indexed, readable, last edit unknown)",
                              "lost-citation alert", "owner", link=f"{P}/a/", when=DAY,
                              evidence="GA4: 12 sessions; Googlebot: not judged from this runner (403)")
    priority.apply(cfg(), DAY)
    r = next(x for x in store.actions() if x["id"] == row["id"])
    assert r["executor"] == "owner", (r["executor"], r.get("owner"), r.get("route"))


# D2: publish-index asks "shorten the title" over 65 characters; routing sends it to seo_title (auto), but seo_title's
# only hold-safe reason "truncated" fires only when the title minus a brand suffix fits 60 characters, and every
# reason needs 50+ impressions. A 75-character title without a brand suffix on a new page is never shortened, yet
# the row is the engine's (hidden from the owner) for as long as reconcile_rows keeps it open.
def test_long_title_without_brand_suffix_is_not_routed_to_an_engine_that_cannot_do_it(home):
    _ready()
    long_title = "How to Keep Philodendrons Happy Indoors With Bright Indirect Window Light"   # 75 chars, no brand
    assert len(long_title) > 65 and not seo_auto.trailing_brand(long_title, SITE)
    row, _ = store.add_action(D, "shorten the title on 1 new/updated page(s), e.g. /a/", "publish-to-index", "Eng",
                              link=f"{P}/a/", key="publish shorten the title", urls=[f"{P}/a/"], when=DAY)
    priority.apply(cfg(auto=("seo_title",)), DAY)
    r = next(x for x in store.actions() if x["id"] == row["id"])
    # v17 (C26.A): no engine write takes it (never AUTO_EXECUTE); the engine prepares a grounded proposal for the owner
    assert r["execution"] != "AUTO_EXECUTE" and r["handler"] == "prepare.seo_title", r.get("route")


# D3: recheck_stored falls back to WordPress's REST content for ANY reason the public fetch cannot be judged,
# including a real HTTP 500/404 from the live page (not a bot wall). A save that broke the page is recorded "live".
@pytest.mark.parametrize("status", [500, 404])
def test_a_broken_live_page_is_never_confirmed_from_rest(home, monkeypatch, status):
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-12-07", "url": f"{P}/a/", "fix": "internal_links", "result": "saved", "post_id": 5, "kind": "posts",
         "target": f"{P}/t/", "anchor": "grow light", "detail": "x"}])
    monkeypatch.setattr(fixer, "fetch_as", lambda *a, **k: SimpleNamespace(status=status, text="<h1>Error</h1>", headers={}, error=""))
    monkeypatch.setattr(fixer, "visible", lambda rec, text: "aeo-link" in text)
    wp = SimpleNamespace(rendered=lambda kind, pid: '<p><a class="aeo-link" href="https://a.com/t/">grow light</a></p>')
    fixer.recheck_stored(SITE, DAY, wp=wp)
    rec = store.read_json(store.data("fixes", f"{D}.json"), [])[0]
    assert rec["result"] != "live", rec


# D4: page_type's TOOL pattern matches anywhere in the path, so ordinary articles whose slug contains "finder",
# "checker", "generator", "quiz" or "converter" are treated as tool pages: Article schema, meta description, og:image,
# one H1 and the brand are no longer asked there, and reconcile_rows closes open rows for them.
@pytest.mark.parametrize("path", ["/best-stud-finder-for-plaster-walls/", "/soil-moisture-checker-review/",
                                  "/best-whole-house-generator/", "/mouse-trap-quiz-results-explained/"])
def test_an_article_with_a_tool_word_in_its_slug_is_still_an_article(path):
    assert publish_index.applies("add a meta description", P + path)
    assert publish_index.applies("add Article/BlogPosting schema", P + path)


def test_reconcile_closes_an_article_row_because_its_slug_says_finder(home):
    url = f"{P}/best-stud-finder-for-plaster-walls/"
    store.prepend_section(D, "Changelog", [f"- 2026-12-08 published {url}; indexing: GSC not inspected; fixes: add a meta description"])
    row, _ = store.add_action(D, "add a meta description on 1 new/updated page(s), e.g. /best-stud-finder-for-plaster-walls/",
                              "publish-to-index", "Eng", link=url, key="publish add a meta description", urls=[url], when=DAY)
    publish_index.reconcile_rows(SITE, DAY, log=lambda *a: None)
    r = next(x for x in store.actions() if x["id"] == row["id"])
    assert r["status"] != "done", r.get("evidence")


# D5: grounded_seo_meta (the refresh's approved title/description written without a fact check) runs during a Google
# update hold. The owner's own `seo_meta set` decision waits for the hold (control.py), and seo_auto keeps titles to
# missing/truncated during holds; this path replaces an existing title during the hold.
REVIEW_PAGE = ("<h1>Philodendron Light Requirements</h1><p>Philodendrons need bright, indirect light. Most philodendrons grow "
        "well near an east window. Direct afternoon sun burns the leaves, and low light makes the stems leggy.</p>")


class HoldWP:
    def __init__(self):
        self.live = {"title": "Old Title", "description": ""}
        self.writes, self.last_modified = [], None

    def helper_features(self):
        return frozenset({"seo_meta", "keep_modified"})

    def get_seo_meta(self, kind, pid):
        return dict(self.live)

    def set_seo_meta(self, kind, pid, title=None, description=None, keep_modified=False):
        self.writes.append({"title": title, "description": description})
        return True

    def rendered(self, kind, pid):
        return REVIEW_PAGE


def test_grounded_refresh_seo_fields_wait_for_a_google_update_hold(home, monkeypatch):
    from aeo.modules import seo_meta as SM
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (True, "core update rolling out"))
    monkeypatch.setattr(SM.fixer, "judge", lambda rec, live: rec.update(result="live"))
    monkeypatch.setattr(SM, "fetch_as", lambda *a, **k: SimpleNamespace(status=200, text=REVIEW_PAGE, headers={}))
    wp = HoldWP()
    rec = {"id": "r-1", "url": f"{P}/philodendron-light-requirements/", "status": "published", "approved": {"by": "owner"},
           "result": {"post_id": 7, "kind": "posts"}, "manual": ["title → x"], "seo_title": "Philodendron Light Requirements",
           "meta_description": "", "seo_current": {"title": "Old Title", "meta_description": ""}, "events": []}
    refresh.seo_meta(Ctx(cfg=cfg(), day=DAY, drafter=None, log=lambda *a: None), SITE, rec, wp, apply=True)
    assert not wp.writes, wp.writes


# D6: a sitemap_drop regression closes as "on purpose" when the dropped article answers 404/410 or serves noindex,
# although nothing shows the owner or the engine meant it (only prune/consolidate records and trust/utility pages do).
# Yoast/Rank Math drop a post from the sitemap the moment it is noindexed or trashed, so an accidental noindex or
# deletion is exactly what this row exists to catch; once out of the sitemap the crawler no longer checks the page.
@pytest.mark.parametrize("row", [{"status": 404}, {"status": 200, "robots": "noindex, follow"}])
def test_an_accidentally_noindexed_or_deleted_article_stays_a_regression(home, row):
    from aeo.modules import crawler
    store.add_action(D, "put the URLs back in the sitemap on 1 page(s)", crawler.CRAWLER_SOURCE, "owner", when=DAY,
                     key=f"crawler sitemap_drop {D}")
    with store.LOCK:
        rows = store.actions()
        rows[-1]["examples"] = [{"url": f"{P}/best-snap-traps-tested"}]
        store.save_actions(rows)
    store.write_json(store.data("crawl", f"{D}.json"), {"sitemap_urls": [], "sitemap_complete": True})
    store.write_json(store.data("crawl", f"{D}-rows.json"), {f"{P}/best-snap-traps-tested|Googlebot": row})
    assert crawler.close_desired_drops(SITE, DAY) == 0


# ---------------- review follow-ups ----------------

def test_a_lost_landing_page_behind_a_bot_wall_gets_the_note_and_stays_the_owners(home, monkeypatch):
    row = _add("check /a/ still answers the question AI assistants sent readers for (indexed, readable, last edit unknown)",
               "lost-citation alert", link=f"{P}/a/", evidence="GA4: 6 sessions")
    monkeypatch.setattr(lost_citation, "page_check", lambda u: {"ok": None, "problem": "", "note": "Googlebot: not judged from this runner (403)"})
    assert lost_citation.recheck_asks(SITE, DAY) == 1
    assert lost_citation.recheck_asks(SITE, DAY) == 0                       # noted once
    priority.apply(cfg(), DAY)
    r = _rows()[row["id"]]
    assert r["executor"] == "owner" and r["status"] == "open" and "not judged" in r["evidence"]


def test_a_watched_lost_landing_page_is_not_fetched_again(home, monkeypatch):
    store.write_json(store.data("alerts", f"{D}-ai-landing-watch.json"), [{"day": "2026-12-08", "key": "ai landing loss a.com/a 2026-11-21"}])
    src = __import__("inspect").getsource(lost_citation.ai_referrals)
    assert "known |= {str(w.get(\"key\"))" in src and '"key": key' in src


def test_a_paste_row_without_a_known_seo_meta_helper_stays_the_owners(home):
    _ready()
    row = _add("Paste the approved SEO fields for https://a.com/p/ in the SEO plugin: x", "refresh")
    _run("refresh", {"waiting": 0})                         # no applying run saw the helper's seo_meta
    priority.apply(cfg(), DAY)
    assert _rows()[row["id"]]["executor"] == "owner"


def test_a_re_raised_paste_row_keeps_the_engines_note(home):
    rec = _approved("Philodendron Light: 37 Tested Windows", "x")
    rec["id"] = "r-9"
    ctx = Ctx(cfg=cfg(), day=DAY, drafter=None, log=lambda *a: None)
    refresh.seo_meta(ctx, SITE, rec, FakeWP(), apply=True)
    refresh.seo_meta(Ctx(cfg=cfg(), day=DAY + timedelta(days=1), drafter=None, log=lambda *a: None), SITE, rec, None, apply=False)
    row = next(r for r in store.actions() if r["status"] == "open")
    assert "not written by the engine: title" in row["evidence"]


def test_grounded_fields_write_a_missing_description_during_a_hold_and_count_against_the_cap(home, monkeypatch):
    from aeo.modules import seo_meta as SM
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (True, "core update rolling out"))
    monkeypatch.setattr(SM.fixer, "judge", lambda rec, live: rec.update(result="live"))
    monkeypatch.setattr(SM, "fetch_as", lambda *a, **k: SimpleNamespace(status=200, text=PAGE, headers={}))
    wp = FakeWP({"title": "Philodendron Light Requirements", "description": ""})
    rec = _approved("Philodendron Light Requirements",
                    "Most philodendrons grow well near an east window. Direct afternoon sun burns the leaves, and low light makes the stems leggy.")
    rec["seo_current"] = {"title": "Philodendron Light Requirements", "meta_description": ""}
    ctx = Ctx(cfg=cfg(), day=DAY, drafter=None, log=lambda *a: None)
    assert refresh.seo_meta(ctx, SITE, rec, wp, apply=True) == "written" and wp.writes[0]["description"]
    hist = store.read_json(store.data("fixes", f"{D}.json"), [])
    assert seo_auto.used_today(hist, "seo_description", DAY) == 1 and seo_auto.used_today(hist, "seo_title", DAY) == 0


def test_grounded_fields_wait_when_the_days_cap_is_used(home, monkeypatch):
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": str(DAY), "url": f"{P}/x{i}/", "fix": "seo_description", "result": "live"} for i in range(5)])
    wp = FakeWP()
    rec = _approved("", "Most philodendrons grow well near an east window. Direct afternoon sun burns the leaves, and low light makes the stems leggy.")
    assert refresh.seo_meta(Ctx(cfg=cfg(), day=DAY, drafter=None, log=lambda *a: None), SITE, rec, wp, apply=True) == "action"
    row = next(r for r in store.actions() if r["status"] == "open")
    assert not wp.writes and "waits: today's seo_description cap (5) is used" in row["evidence"]
    assert "not written by the engine" not in row["evidence"]


def test_a_save_older_than_14_days_never_looked_at_gets_one_look(home, monkeypatch):
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-11-01", "url": f"{P}/old/", "fix": "internal_links", "result": "saved", "detail": "x", "target": f"{P}/t/"},
        {"date": "2026-11-02", "url": f"{P}/seen/", "fix": "internal_links", "result": "saved", "detail": "x", "target": f"{P}/t/", "rechecked": "2026-11-03"}])
    seen = []
    monkeypatch.setattr(fixer, "fetch_as", lambda url, *a, **k: seen.append(url) or SimpleNamespace(status=200, text="<p>x</p>", headers={}, error=""))
    fixer.recheck_stored(SITE, DAY)
    assert len(seen) == 1 and "/old/" in seen[0]


def test_a_group_decision_closes_only_the_members_it_showed(home):
    a = _add("add products on /a/", "monetization", link=f"{P}/a/")
    b = _add("add an opt-in on /b/", "monetization", link=f"{P}/b/")
    priority.apply(cfg(), date(2026, 12, 8))
    c = _add("add ads on /c/", "monetization", link=f"{P}/c/", when=DAY)
    priority.apply(cfg(), DAY)
    lead = next(r for r in _rows().values() if r["source"] == "group:monetization" and r["status"] == "open")
    assert set(lead["members"]) == {a["id"], b["id"], c["id"]}
    assert store.close_group(lead["id"], DAY, "done by owner via dashboard", decided_at="2026-12-08T20:00:00Z") == 3
    rows = _rows()
    assert rows[c["id"]]["status"] == "open" and rows[a["id"]]["status"] == "done"


def test_counts_of_open_actions_count_a_group_once(home):
    a = _add("add products on /a/", "monetization", link=f"{P}/a/")
    _add("add an opt-in on /b/", "monetization", link=f"{P}/b/")
    priority.apply(cfg(), DAY)
    assert len(store.open_actions(D)) == 3 and len(store.countable(store.open_actions(D))) == 1
    from aeo import masterdoc
    assert "store.countable(store.open_actions(" in __import__("inspect").getsource(masterdoc)


def test_only_first_hand_search_rows_are_content(home):
    rows = [_add("site clicks fell 40%", "gsc:site_drop"), _add("rewrite the title for 'q'", "gsc:ctr_opportunity"),
            _add("rising query 'x' on /b/", "gsc:rising_query"), _add("page-1 chance for 'y' on /c/", "gsc:page1_opportunity")]
    priority.apply(cfg(), DAY)
    got = _rows()
    assert not got[rows[0]["id"]].get("grouped_into") and not got[rows[1]["id"]].get("grouped_into")
    assert got[rows[2]["id"]].get("grouped_into") and got[rows[2]["id"]]["grouped_into"] == got[rows[3]["id"]]["grouped_into"]


def test_an_update_row_keeps_one_page_list():
    note = routing.update_pages_note([{"url": f"{P}/spider/", "pre_clicks": 136, "post_clicks": 5}])
    assert note.startswith(routing.PAGES_NOTE) and "/spider/ 136→5" in note
    import inspect
    assert "update_pages_note(rec['pages'])" in inspect.getsource(updates.site_impact)


def test_hubs_the_structured_data_calls_collections_are_listings():
    assert publish_index.page_type(f"{P}/guides/", ["CollectionPage", "WebPage"]) == "listing"
    assert publish_index.page_type(f"{P}/health/", ["ItemList", "WebPage", "WebSite"]) == "listing"
    assert publish_index.page_type(f"{P}/health/best-sleep-tips/", ["ItemList", "WebPage"]) == ""      # a listicle post
    assert publish_index.page_type(f"{P}/health/", ["ItemList", "Article"]) == ""
    assert publish_index.page_type(f"{P}/health/") == ""                                               # types unknown


def test_a_contact_page_is_not_asked_for_a_meta_description():
    assert not publish_index.applies("add a meta description", f"{P}/contact-us/")
    assert publish_index.applies("add a meta description", f"{P}/")                 # the home snippet matters
    assert publish_index.applies("add a meta description", f"{P}/some-post/")


def test_a_row_whose_pages_are_all_about_the_site_closes_without_a_check_on_file(home):
    store.write_json(store.data("crawl", f"{D}-rows.json"), {f"{P}/health/|Googlebot": {"status": 200, "types": ["ItemList", "WebPage"]}})
    a = _add("set an og:image on 1 new/updated page(s), e.g. /health/", "publish-to-index", link=f"{P}/health/",
             key="publish set an og:image", urls=[f"{P}/health/"])
    b = _add("add a meta description on 1 new/updated page(s), e.g. /contact-us/", "publish-to-index",
             link=f"{P}/contact-us/", key="publish add a meta description", urls=[f"{P}/contact-us/"])
    c = _add("add Article/BlogPosting schema on 1 new/updated page(s), e.g. /post/", "publish-to-index", link=f"{P}/post/",
             key="publish add Article/BlogPosting schema", urls=[f"{P}/post/"])
    assert publish_index.reconcile_rows(SITE, DAY, log=lambda *_: None)["closed"] == 2
    rows = _rows()
    assert rows[a["id"]]["status"] == rows[b["id"]]["status"] == "done" and rows[c["id"]]["status"] == "open"
