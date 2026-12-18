"""Engine v15 (docs/engine-contracts.md C25): fixes from the audit of the first v12-v14 production run
(data/runs/2026-12-10-morning.json). No network."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from aeo import store
from aeo.config import Config, Site, norm_url
from aeo.modules import fixer
from aeo.page import parse

D = "a.com"
P = "https://a.com"
SITE = Site(domain=D, name="A Site", brand_names=["A Site"])
DAY = date(2026, 12, 10)
ROOT = Path(__file__).resolve().parents[1]
FILLER = "<p>" + " ".join(["Plain words about watering and light for indoor plants."] * 40) + "</p>"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


def page(body: str, outside: str = "") -> str:
    return (f"<html><head><title>T</title></head><body><header><nav><a href=\"{P}/\">Home</a></nav></header>{outside}"
            f"<main><article><div class=\"entry-content\">{body}</div></article></main></body></html>")


# ---------------- C25.1: the engine's own Related line is copy, never chrome ----------------

def test_engine_related_line_is_seen_by_the_live_check_and_the_link_graph():
    raw = FILLER + "<p>" + " ".join(["More plain words about soil and pots for houseplants today."] * 3) + "</p>"
    got = fixer.related_line(raw, f"{P}/target/", "Target Title", base=f"{P}/source/")
    assert got, "a Related line fits after the long paragraph"
    html_ = page(got[0])
    facts = parse(f"{P}/source/", html_)
    assert f"{P}/target/" in facts.content_links and f"{P}/target/" in facts.internal_links
    assert "Related: Target Title" in facts.main_text
    rec = {"fix": "internal_links", "url": f"{P}/source/", "target": f"{P}/target/"}
    assert fixer.visible(rec, html_)
    # WordPress's rendered content (the REST fallback for walled pages) has no article wrapper at all
    assert fixer.visible(rec, got[0])


def test_related_posts_boxes_stay_out_of_the_copy_and_out_of_the_link_graph():
    # review R5: plugin related boxes (often rotating, never editable by the fixer) must not make a page a non-orphan,
    # a link source or a link-checker target: their links are kept apart in related_links
    box = f'<div class="yarpp yarpp-related"><a href="{P}/other/">Other post with a long title</a></div>'
    facts = parse(f"{P}/source/", page(FILLER + box))
    assert "Other post" not in facts.main_text
    assert f"{P}/other/" not in facts.internal_links and f"{P}/other/" not in facts.content_links
    assert facts.related_links == [f"{P}/other/"]
    # a link the copy also holds stays in the graph, and is not listed twice
    both = parse(f"{P}/source/", page(FILLER + f'<p>See <a href="{P}/other/">other</a>.</p>' + box))
    assert f"{P}/other/" in both.internal_links and both.related_links == []
    # an engine link is "live" only when the copy holds it: a related-posts box or a menu never stands in for it
    rec = {"fix": "internal_links", "url": f"{P}/source/", "target": f"{P}/other/"}
    assert not fixer.visible(rec, page(FILLER + box))
    menu = f'<div class="menu"><a href="{P}/other/">Other</a></div>'
    assert not fixer.visible(rec, page(FILLER, outside=menu))


def test_engine_classes_are_never_chrome_but_real_chrome_still_is():
    from bs4 import BeautifulSoup
    from aeo.page import _chrome_kind
    soup = BeautifulSoup('<p class="aeo-related">x</p><div class="aeo-summary">y</div><div id="aeo-related">z</div>'
                         '<div class="share-bar">s</div><div class="crp_related">r</div><div class="aeo-related menu">m</div>',
                         "html.parser")
    kinds = [_chrome_kind(t) for t in soup.find_all(True)]
    assert kinds == ["", "", "", "chrome", "related", "chrome"]


# ---------------- C25.2: owner fix switches are deltas on top of sites.yaml ----------------

def _real_yaml_list(domain: str) -> list[str]:
    from aeo.config import load
    cfg = load(ROOT / "sites.yaml")
    site = next(s for s in cfg.sites if s.domain == domain)
    return cfg.fixes_for(site)


def test_plantastichaven_gets_every_kind_sites_yaml_added_after_the_owner_switch(home):
    """The real case: on 2026-12-04 the owner enabled internal_links; _switch copied sites.yaml's list of that moment
    ([internal_links, affiliate_rel, meta_trim, internal_redirect, duplicate_draft]) into settings.json, and every kind
    sites.yaml added later (internal_404, content_tier_a, demand_draft, seo_description, seo_title) stayed off there."""
    from aeo import control
    from aeo.config import Config, Site
    decision = json.loads((ROOT / "control" / "decisions" / "d-e0232587e1.json").read_text(encoding="utf-8"))
    assert decision["target"] == "plantastichaven.com:internal_links" and decision["decision"] == "enable"
    store.write_json(store.path("control", "decisions", "d-e0232587e1.json"), decision)
    store.write_json(store.data("control", "applied.json"), {"applied": [{"id": "d-e0232587e1"}]})
    legacy = ["affiliate_rel", "meta_trim", "internal_redirect", "duplicate_draft", "internal_links"]   # settings.json at 2260677
    store.write_json(store.path("control", "settings.json"), {"paused": [], "fixes": {"plantastichaven.com": legacy}})
    yaml_list = _real_yaml_list("plantastichaven.com")
    assert {"internal_404", "content_tier_a", "demand_draft", "seo_description", "seo_title"} <= set(yaml_list)
    cfg = Config(sites=[Site(domain="plantastichaven.com", name="P", auto_fix=list(yaml_list))])
    control.apply_settings(cfg)
    assert set(cfg.fixes_for(cfg.sites[0])) == set(yaml_list)          # nothing the owner switched is lost, nothing frozen
    assert control.legacy_deltas("plantastichaven.com", legacy, yaml_list) == {"enable": ["internal_links"], "disable": []}
    # a later yaml change reaches the site; the owner's enable still holds when yaml drops the kind
    cfg2 = Config(sites=[Site(domain="plantastichaven.com", name="P", auto_fix=[f for f in yaml_list if f != "internal_links"])])
    control.apply_settings(cfg2)
    assert "internal_links" in cfg2.fixes_for(cfg2.sites[0])


def test_the_committed_settings_hold_deltas_that_give_plantastichaven_its_yaml_kinds():
    from aeo import control
    raw = json.loads((ROOT / "control" / "settings.json").read_text(encoding="utf-8"))
    for domain, entry in raw["fixes"].items():
        assert isinstance(entry, dict) and set(entry) <= {"enable", "disable"}, domain
    yaml_list = _real_yaml_list("plantastichaven.com")
    delta = control.deltas(raw["fixes"]["plantastichaven.com"], "plantastichaven.com", yaml_list)
    eff = control.effective(yaml_list, delta)
    # every sites.yaml kind the site lacks is an explicit owner disable (e.g. the 2026-12-14 Phase 0 edit freeze),
    # never one lost by reading a pre-v15 list
    assert set(yaml_list) - set(eff) == set(yaml_list) & set(delta["disable"])


def test_an_owner_disable_wins_over_sites_yaml_and_switches_write_deltas(home):
    from aeo import control
    from aeo.config import Config, Site
    cfg = Config(sites=[Site(domain="a.com", name="A", auto_fix=["internal_links", "meta_trim"])])
    control.apply_settings(cfg)
    control.record("fix", "a.com:meta_trim", "disable", cfg=cfg)
    control.record("fix", "a.com:seo_title", "enable", cfg=cfg)
    assert control.settings()["fixes"]["a.com"] == {"enable": ["seo_title"], "disable": ["meta_trim"]}
    control.apply_settings(cfg)
    assert cfg.fixes_for(cfg.sites[0]) == ["internal_links", "seo_title"]
    cfg.sites[0]._yaml_auto_fix = ["internal_links", "meta_trim", "internal_404"]     # sites.yaml gains a kind later
    control.apply_settings(cfg)
    assert cfg.fixes_for(cfg.sites[0]) == ["internal_links", "internal_404", "seo_title"]
    control.record("fix", "a.com:meta_trim", "enable", cfg=cfg)
    assert control.settings()["fixes"]["a.com"] == {"enable": ["meta_trim", "seo_title"], "disable": []}


def test_a_legacy_list_with_a_logged_disable_keeps_the_disable(home):
    from aeo import control
    store.write_json(store.path("control", "decisions", "d-1.json"),
                     {"id": "d-1", "at": "2026-12-01T00:00:00.000Z", "kind": "fix", "target": "a.com:faq_schema", "decision": "disable"})
    store.write_json(store.data("control", "applied.json"), {"applied": [{"id": "d-1"}]})
    # stored: yaml of that day minus faq_schema; yaml later gained meta_trim; the owner hand-added answer_box
    got = control.legacy_deltas("a.com", ["internal_links", "answer_box"], ["internal_links", "faq_schema", "meta_trim"])
    assert got == {"enable": ["answer_box"], "disable": ["faq_schema"]}
    assert control.effective(["internal_links", "faq_schema", "meta_trim"], got) == ["internal_links", "meta_trim", "answer_box"]


def test_a_hand_written_legacy_list_without_any_logged_switch_stays_the_owners_whole_choice(home):
    from aeo import control
    got = control.legacy_deltas("a.com", ["answer_box"], ["internal_links", "meta_trim"])
    assert got == {"enable": ["answer_box"], "disable": ["internal_links", "meta_trim"]}
    assert control.effective(["internal_links", "meta_trim"], control.legacy_deltas("a.com", [], ["internal_links", "meta_trim"])) == []


def test_a_string_disable_is_not_silently_dropped(tmp_path, monkeypatch):
    # review R4: {"disable": "meta_trim"} was read character by character and the owner's disable was lost
    from aeo import control
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.path("control", "settings.json"), {"paused": [], "fixes": {"a.com": {"disable": "meta_trim"}}})
    cfg = Config(sites=[Site(domain="a.com", name="A", auto_fix=["internal_links", "meta_trim"])])
    with pytest.raises(control.SettingsUnreadable):
        control.apply_settings(cfg)


@pytest.mark.parametrize("fixes,paused", [
    ({"a.com": {"disable": 5}}, []),                          # a number: was a TypeError, not the fail-closed error
    ({"a.com": {"disable": "meta_trim"}}, []),                # a string
    ({"a.com": {"disable": ["meta_trimm"]}}, []),             # an unknown kind in a disable
    ({"a.com": {"enable": ["no_such_fix"]}}, []),             # an unknown kind in an enable
    ({"a.com": {"disabled": ["meta_trim"]}}, []),             # a misspelt key holding a disable
    ({"a.com": "meta_trim"}, []),                             # an entry neither a list nor an object
    ({"a.com": 3}, []),
    ({"a.com": ["internal_links", 7]}, []),                   # a pre-v15 list with a non-kind
    (["a.com"], []),                                          # "fixes" not an object
    ({}, "a.com"),                                            # "paused" a string: read as characters before
])
def test_a_malformed_settings_entry_fails_closed(tmp_path, monkeypatch, fixes, paused):
    from aeo import control
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.path("control", "settings.json"), {"paused": paused, "fixes": fixes})
    with pytest.raises(control.SettingsUnreadable):
        control.settings()


def test_well_formed_settings_still_read(tmp_path, monkeypatch):
    from aeo import control
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.path("control", "settings.json"), {"paused": ["b.com"], "fixes": {
        "a.com": {"enable": ["internal_links"]}, "c.com": {"disable": ["meta_trim"], "enable": []}, "d.com": ["meta_trim"]}})
    got = control.settings()
    assert got["paused"] == ["b.com"] and got["fixes"]["a.com"] == {"enable": ["internal_links"], "disable": []}
    assert got["fixes"]["d.com"] == ["meta_trim"]


def test_the_dashboard_shows_the_effective_list(home):
    from aeo import site as dash
    store.write_json(store.path("control", "settings.json"), {"paused": [], "fixes": {"a.com": {"enable": ["seo_title"], "disable": ["meta_trim"]}}})
    got = dash._control([{"domain": "a.com", "auto_fix": ["internal_links", "meta_trim"]}])
    assert got["fixes"]["a.com"] == ["internal_links", "seo_title"]


def test_the_dashboard_says_unknown_when_sites_yaml_cannot_be_read(home):
    # review R4 nit: without sites.yaml the enables alone are not the effective list
    from aeo import site as dash
    store.write_json(store.path("control", "settings.json"), {"paused": [], "fixes": {"a.com": {"enable": ["seo_title"], "disable": []}}})
    got = dash._control([{"domain": "a.com", "name": "a.com", "topics": []}])      # site.py's fallback: no auto_fix
    assert got["fixes"]["a.com"] is None and got["fixes_unknown"] == ["a.com"]
    assert got["fix_deltas"]["a.com"] == {"enable": ["seo_title"], "disable": []}
    assert dash._control(None)["fixes"]["a.com"] is None


# ---------------- C25.3: a missing or cut-off SEO field on any page Google shows or has indexed ----------------

from tests.test_seo_auto import URL2, FakeWP, _csv, _ctx            # noqa: E402
from tests.test_seo_auto import home as seo_home                     # noqa: E402,F401  (fixture)
from aeo.modules import seo_auto as S                                # noqa: E402


def _seo_search(h, url2_impressions: float, index_row: dict | None = None):
    """URL2 (no meta description) gets only `url2_impressions` page-level impressions and no query rows."""
    _csv(store.data("search", "ex.com", "gsc_queries.csv"), ["page", "query", "clicks", "impressions", "position"], [
        {"page": "https://ex.com/watering/", "query": "philodendron watering schedule", "clicks": 30, "impressions": 400,
         "position": 3}])
    _csv(store.data("search", "ex.com", "gsc_pages.csv"), ["page", "clicks", "impressions", "position"],
         [{"page": URL2, "clicks": 0, "impressions": url2_impressions, "position": 40}] if url2_impressions else [])
    if index_row:
        _csv(store.data("search", "ex.com", "gsc_index.csv"), list(index_row), [index_row])


@pytest.mark.parametrize("imp,index,taken", [
    (3, None, True),                                          # 3 page impressions in 28 days: Google shows it
    (0, {"url": URL2, "verdict": "PASS", "coverage": "Submitted and indexed"}, True),   # indexed, no impression yet
    (0, {"url": URL2, "verdict": "NEUTRAL", "coverage": "Discovered - currently not indexed"}, False),
    (0, None, False),
])
def test_a_missing_description_needs_one_impression_or_an_indexed_verdict(seo_home, imp, index, taken):
    _seo_search(seo_home, imp, index)
    why: dict = {}
    cands, stats = S.candidates(seo_home.site, DAY, ["seo_description"], {"seo_description": S.HOLD_SAFE}, why=why)
    by = {c["url"]: c for c in cands}
    assert (URL2 in by) == taken
    if taken:
        assert by[URL2]["reasons"]["seo_description"] == ["missing"]
    else:
        assert stats.get("seo_description_not_seen_by_google") == 1
        assert why[("seo_description", norm_url(URL2))] == "not_seen_by_google"


def test_a_noindexed_article_is_not_an_seo_auto_candidate(seo_home):
    # review R2: audit rows carry noindex as an issue code, never as a key; with the 1-impression gate a noindexed page
    # with a missing description would otherwise be taken
    _seo_search(seo_home, 3)
    rows = store.read_json(store.data("audit", "ex.com.json"), {})
    k = next(k for k, r in rows.items() if r.get("url") == URL2)
    rows[k]["issues"] = list(rows[k].get("issues") or []) + [{"code": "noindex", "severity": "high"}]
    store.write_json(store.data("audit", "ex.com.json"), rows)
    cands, _ = S.candidates(seo_home.site, DAY, ["seo_description"], {"seo_description": S.HOLD_SAFE})
    assert URL2 not in {c["url"] for c in cands}, "noindexed page taken by seo_auto"


def test_a_page_noindexed_since_the_audit_is_not_written(seo_home):
    page = ('<html><head><title>Mouse Traps</title><meta name="robots" content="noindex,follow"></head>'
            '<body><h1>Mouse Traps</h1><p>Set traps along the walls.</p></body></html>')
    cand = {"url": URL2, "reasons": {"seo_description": ["missing"]}, "query": "", "title": "Mouse Traps", "description": ""}
    props, nots = S.plan_page(_ctx(seo_home), seo_home.site, cand, {"id": 1, "kind": "posts", "raw": ""}, page, {}, [0])
    assert props == {} and nots["seo_description"].startswith("the live page is noindex")


def test_the_validator_evidence_states_the_pages_real_reason(seo_home, monkeypatch):
    seen = []
    monkeypatch.setattr(fixer, "validate_plan", lambda actions: seen.extend(actions) or {"ok": True, "errors": []})
    S._validate(_ctx(seo_home), seo_home.site, URL2, ["seo_description"], 7, {"seo_description": ["missing"]})
    ev = seen[0]["evidence"]
    assert "SEO description is missing" in ev and "positions 1-20" not in ev


def test_tier_a_leaves_out_a_noindexed_page(ta_home, monkeypatch):
    from aeo import quality
    url = "https://ex.com/noindexed/"
    monkeypatch.setattr(quality, "refresh_targets", lambda d: [{"url": url, "title": "Tools", "claims": [{"kind": "money"}]}])
    store.write_json(store.data("audit", "ex.com.json"), {url: {"url": url, "kind": "article", "status": 200,
                     "issues": [{"code": "noindex"}, {"code": "no_direct_answer"}], "impressions": 30}})
    assert T.candidates(ta_home.site, DAY) == []


def test_no_query_and_ctr_still_need_fifty_measured_impressions(seo_home):
    _csv(store.data("search", "ex.com", "gsc_queries.csv"), ["page", "query", "clicks", "impressions", "position"], [
        {"page": URL2, "query": "snap traps", "clicks": 0, "impressions": 20, "position": 9}])
    store.write_json(store.data("audit", "ex.com.json"), {URL2: {"url": URL2, "kind": "article", "status": 200,
                     "title": "Mouse Traps | Example Garden", "meta_description": "Set traps along the walls of a kitchen.", "h1": "Mouse Traps"}})
    cands, stats = S.candidates(seo_home.site, DAY, list(S.KINDS))
    assert cands == [] and stats.get("seo_description_too_few_impressions") == 1     # no_query on 20 impressions: no


def test_the_daily_cap_still_holds_with_many_newly_eligible_pages(seo_home, monkeypatch):
    audit, pages = {}, []
    for i in range(8):
        u = f"https://ex.com/p{i}/"
        audit[u] = {"url": u, "kind": "article", "status": 200, "title": f"Page {i} | Example Garden", "meta_description": "", "h1": f"Page {i}"}
        pages.append({"page": u, "clicks": 0, "impressions": 2, "position": 30})
    store.write_json(store.data("audit", "ex.com.json"), audit)
    _csv(store.data("search", "ex.com", "gsc_queries.csv"), ["page", "query", "clicks", "impressions", "position"], [])
    _csv(store.data("search", "ex.com", "gsc_pages.csv"), ["page", "clicks", "impressions", "position"], pages)
    cands, _ = S.candidates(seo_home.site, DAY, ["seo_description"], {"seo_description": S.HOLD_SAFE})
    assert len(cands) == 8 and S.daily_cap(seo_home.cfg, "seo_description") == S.DAILY_CAP == 5


@pytest.mark.parametrize("helper,expect", [
    ({}, "the AEO helper does not answer"),
    ({"version": 3, "features": frozenset({"keep_modified"}), "seo_plugin": "yoast"}, "missing the helper's seo_meta feature ("),
    ({"version": 3, "features": frozenset({"keep_modified", "seo_meta"}), "seo_plugin": "none"},
     "missing Yoast or Rank Math (the helper reports SEO plugin: none)"),
    ({"version": 3, "features": frozenset({"keep_modified", "seo_meta"}), "seo_plugin": "rankmath"}, ""),
])
def test_the_waiting_message_names_the_exact_missing_requirement(helper, expect):
    wp = SimpleNamespace(helper=lambda: helper)
    got = S.waiting_reason(wp)
    assert (got == "") if not expect else got.startswith(expect), got


def test_a_shorten_the_title_row_says_how_many_pages_seo_title_takes_and_why_not_the_rest(home, monkeypatch):
    from aeo import priority
    from aeo.modules import seo_auto
    import aeo.routing as routing
    monkeypatch.setattr(seo_auto, "candidates", lambda site, day, kinds, allowed=None, why=None: (
        [{"url": f"{P}/a/", "reasons": {"seo_title": ["truncated"]}}],
        {} if why is None else why.update({("seo_title", norm_url(f"{P}/b/")): "no_reason",
                                           ("seo_title", norm_url(f"{P}/c/")): "not_seen_by_google"}) or {}))
    sx = SimpleNamespace(site=SITE, day=DAY, cfg=Config(sites=[SITE]), hold=False)
    urls = [f"{P}/a/", f"{P}/b/", f"{P}/c/", f"{P}/d/"]
    text = routing.seo_left_text(sx, "seo_title", urls, [f"{P}/a/"])
    assert text.startswith("seo_title takes 1 of 4 page(s)")
    assert "1 nothing missing or cut off only by a brand suffix" in text and "1 no Search Console impression in 28 days" in text
    assert "1 not in the crawler's audit" in text and "50+" not in text


# ---------------- C25.4: Tier A remembers a post with no removable claim ----------------

from tests.test_tier_a import FakeWP as TaWP, _ctx as ta_ctx       # noqa: E402
from tests.test_tier_a import home as ta_home                      # noqa: E402,F401  (fixture)
from aeo.modules import tier_a as T                                # noqa: E402

TA_URL = "https://ex.com/quoted-claim/"
# a first-person money claim in a paragraph that holds an image: Tier A never cuts there
QUOTED = ("<!-- wp:paragraph -->\n<p>" + " ".join(["Plain sentences about tools for a small blog that help readers."] * 6)
          + "</p>\n<!-- /wp:paragraph -->\n<!-- wp:paragraph -->\n<p><img src=\"https://ex.com/a.jpg\" alt=\"x\"> I earned "
          "$5,000 last month with this tool. It took a while to get there.</p>\n<!-- /wp:paragraph -->")


TODAY_SYNC = "2026-12-10T05:00:00"


def _corpus(modified: str, raw: str, synced: str = ""):
    """The corpus cache; synced=TODAY_SYNC when the fixer's link job ran today, "" (never synced) is a stale cache."""
    from aeo import corpus
    corpus.save("ex.com", {"version": corpus.VERSION, "domain": "ex.com", "synced": synced, "posts": {"posts:21": {
        "kind": "posts", "id": 21, "link": TA_URL, "modified": modified, "hash": corpus.content_hash(raw)}}})


class CountingWP(TaWP):
    reads: list = []

    def find(self, url):
        CountingWP.reads.append(url)
        return super().find(url)


def test_a_post_with_no_removable_claim_is_read_once_until_it_changes(ta_home, monkeypatch):
    from aeo import wp as wpmod
    from aeo import quality
    TaWP.posts = {TA_URL: {"id": 21, "kind": "posts", "raw": QUOTED, "link": TA_URL, "title": "Tools", "modified": "2026-11-01T00:00:00"}}
    CountingWP.reads = []
    monkeypatch.setattr(wpmod, "WordPress", CountingWP)
    monkeypatch.setattr(quality, "refresh_targets", lambda d: [{"url": TA_URL, "title": "Tools", "claims": [{"kind": "money"}]}])
    _corpus("2026-11-01T00:00:00", QUOTED, TODAY_SYNC)
    T.run(ta_ctx(ta_home), ta_home.site, apply=True)
    assert CountingWP.reads == [TA_URL] and TaWP.saves == []
    plan = store.read_json(store.data("tier_a", "ex.com.json"), {})
    assert plan["skipped"][0]["reason"].startswith("no removable claim: 1 claim sentence(s) sit where Tier A never cuts")
    assert set(plan["timing"]) >= {"select", "reads", "plan", "writes", "posts_read", "seconds"} and plan["timing"]["posts_read"] == 1
    # the next morning: same modified date, same content in the corpus cache -> not read again
    out = T.run(ta_ctx(ta_home), ta_home.site, apply=True)
    assert CountingWP.reads == [TA_URL] and out.get("tier_a_claims_remembered") == 1
    assert out["tier_a_timing"]["posts_read"] == 0
    # the owner edits the post (a new modified date in the cache): it is read again
    _corpus("2026-12-09T08:00:00", QUOTED + "<p>new</p>", TODAY_SYNC)
    T.run(ta_ctx(ta_home), ta_home.site, apply=True)
    assert CountingWP.reads == [TA_URL, TA_URL]


def test_memo_skips_a_post_the_owner_changed_when_the_corpus_cache_is_stale(ta_home, monkeypatch):
    # review C25.4: the cache is synced only on fixer link/redirect days; a cache from an earlier day must not hide an
    # owner edit (an added claim) for up to 30 days
    from tests.test_tier_a import RAW
    from aeo import quality
    from aeo import wp as wpmod
    TaWP.posts = {TA_URL: {"id": 21, "kind": "posts", "raw": QUOTED, "link": TA_URL, "title": "Tools",
                           "modified": "2026-11-01T00:00:00"}}
    CountingWP.reads = []
    monkeypatch.setattr(wpmod, "WordPress", CountingWP)
    monkeypatch.setattr(quality, "refresh_targets", lambda d: [{"url": TA_URL, "title": "Tools", "claims": [{"kind": "money"}]}])
    _corpus("2026-11-01T00:00:00", QUOTED, synced="2026-12-01T05:00:00")
    T.run(ta_ctx(ta_home), ta_home.site, apply=True)
    assert CountingWP.reads == [TA_URL]
    TaWP.posts[TA_URL] = {**TaWP.posts[TA_URL], "raw": RAW, "modified": "2026-12-09T08:00:00"}
    T.run(ta_ctx(ta_home), ta_home.site, apply=True)
    assert CountingWP.reads == [TA_URL, TA_URL], "changed post not read: memo judged it on a stale cache"


def test_memo_follows_this_runs_wordpress_listing_over_the_cache(ta_home, monkeypatch):
    from aeo import quality
    from aeo import wp as wpmod
    TaWP.posts = {TA_URL: {"id": 21, "kind": "posts", "raw": QUOTED, "link": TA_URL, "title": "Tools",
                           "modified": "2026-11-01T00:00:00"}}
    CountingWP.reads = []
    monkeypatch.setattr(wpmod, "WordPress", CountingWP)
    monkeypatch.setattr(quality, "refresh_targets", lambda d: [{"url": TA_URL, "title": "Tools", "claims": [{"kind": "money"}]}])
    T.run(ta_ctx(ta_home), ta_home.site, apply=True)                        # no cache at all: read, remembered
    listing = [{"url": TA_URL, "title": "Tools", "html": "", "modified": "2026-11-01T00:00:00"}]
    T.run(ta_ctx(ta_home), ta_home.site, apply=True, posts=listing)         # the listing shows the same version
    assert CountingWP.reads == [TA_URL]
    # a today-synced cache that still holds the old date does not overrule the listing's newer one
    _corpus("2026-11-01T00:00:00", QUOTED, TODAY_SYNC)
    T.run(ta_ctx(ta_home), ta_home.site, apply=True, posts=[{**listing[0], "modified": "2026-12-09T08:00:00"}])
    assert CountingWP.reads == [TA_URL, TA_URL]


def test_the_content_scan_listing_carries_the_modified_date():
    class R:
        status_code, headers = 200, {}

        def json(self):
            return [{"link": TA_URL, "title": {"rendered": "Tools"}, "content": {"rendered": "<p>x</p>"},
                     "modified": "2026-12-09T08:00:00"}]
    seen = {}

    def get(url, params=None, **kw):
        seen.update(params or {})
        return R()
    from aeo import quality
    posts, complete = quality.fetch_posts("ex.com", get=get)
    assert complete and posts[0]["modified"] == "2026-12-09T08:00:00" and "modified" in seen["_fields"]


def test_without_the_corpus_cache_nothing_is_known_unchanged(ta_home):
    T.remember_no_claim("ex.com", TA_URL, {"modified": "2026-11-01T00:00:00", "raw": QUOTED}, "x", DAY)
    assert T.current_versions("ex.com") == {}
    assert not T._unchanged(T.no_claim_memory("ex.com", DAY)[norm_url(TA_URL)], None)
    # a rules change or 30 days forget the verdict
    assert T.no_claim_memory("ex.com", DAY + timedelta(days=T.NO_CLAIM_DAYS + 1)) == {}


@pytest.mark.parametrize("raw,why", [
    ("<p>" + " ".join(["Plain sentences about tools for a small blog that help readers."] * 6) + "</p>", "NO_CLAIM"),
    (QUOTED, "NO_CLAIM_PLACE"),
])
def test_claim_plan_always_says_why_it_removes_nothing(raw, why):
    cp = T.claim_plan(raw, "Tools")
    assert cp["edits"] == [] and cp["why"].startswith("no removable claim"), cp
    assert cp["why"] == (T.NO_CLAIM if why == "NO_CLAIM" else T.NO_CLAIM_PLACE.format(n=1))


def test_a_summary_only_page_whose_title_asks_nothing_is_not_read(ta_home, monkeypatch):
    from aeo import wp as wpmod
    from aeo import quality
    url = "https://ex.com/tool-list/"
    TaWP.posts = {url: {"id": 22, "kind": "posts", "raw": QUOTED, "link": url, "title": "Tool List", "modified": "2026-11-01T00:00:00"}}
    CountingWP.reads = []
    monkeypatch.setattr(wpmod, "WordPress", CountingWP)
    monkeypatch.setattr(quality, "refresh_targets", lambda d: [])
    store.write_json(store.data("audit", "ex.com.json"), {url: {"url": url, "kind": "article", "status": 200, "title": "Tool List",
                     "h1": "Tool List", "question": "", "issues": [{"code": "no_direct_answer"}], "impressions": 30}})
    monkeypatch.setattr(T, "extractive", lambda ctx: True)      # no-AI mode: the extractive quick answer
    ctx = ta_ctx(ta_home)
    T.run(ctx, ta_home.site, apply=True)
    assert CountingWP.reads == []
    assert norm_url(url) in T.summary_failures("ex.com", DAY)


def test_the_refresh_record_carries_a_timing_breakdown(ta_home, monkeypatch):
    from aeo.modules import refresh as R
    monkeypatch.setattr(T, "run", lambda ctx, site, **kw: {"tier_a_timing": {"select": 0.1, "reads": 0.0, "plan": 0.0,
                                                                            "writes": 0.0, "posts_read": 0, "seconds": 0.1}})
    monkeypatch.setattr(T, "enabled", lambda ctx, site: True)
    out = R.run(ta_ctx(ta_home), ta_home.site, apply=False, tier_a=True)
    assert "tier_a" in out["timing"] and out["tier_a_timing"]["posts_read"] == 0


# ---------------- C25.5: the fix run record says why planned jobs did not apply; Related verdicts park ----------------

def test_the_run_record_counts_skips_and_defers_with_their_top_reasons():
    log = [{"result": "live"}, {"result": "saved"},
           {"result": "skipped", "detail": "no published post has an anchor phrase in a linkable paragraph (482 posts searched, "
                                           "0 read again); Related line: 0 post(s) at relevance 0.30+; best relevance 0.23"},
           {"result": "skipped", "detail": "no published post has an anchor phrase in a linkable paragraph (482 posts searched, "
                                           "0 read again); Related line: 0 post(s) at relevance 0.30+; best relevance 0.14"},
           {"result": "deferred", "detail": "live page answered a bot challenge (HTTP 403), not checked"},
           {"result": "deferred", "detail": "no published post has an anchor phrase (9 posts searched, 1 read again); "
                                            "/a/: held: this engine saved this post on 2026-12-09 (internal_links)"}]
    notes = fixer.outcome_notes(log)
    assert notes["outcomes"] == {"skipped": 2, "deferred": 2}
    assert 2 + sum(notes["outcomes"].values()) == len(log)                 # planned = applied + skipped + deferred
    assert notes["reasons"]["skipped"] == [["no anchor phrase in any post; Related line: 0 post(s) at relevance 0.30+", 2]]
    assert ["live page answered a bot challenge (HTTP 403), not checked", 1] in notes["reasons"]["deferred"]
    assert ["<url> held: this engine saved this post on <date> (internal_links)", 1] in notes["reasons"]["deferred"]
    assert fixer.outcome_notes([{"result": "live"}]) == {}


def _entry(pid: int, slug: str, paras: list[str]) -> dict:
    return {"kind": "posts", "id": pid, "link": f"https://example.com/{slug}/", "modified": "2026-11-01T00:00:00",
            "paras": paras, "links": []}


def test_a_related_verdict_parks_the_target_until_the_close_posts_or_the_published_set_change(home):
    from aeo import corpus as wpcorpus
    site = Site(domain="example.com", name="E", wordpress=True)
    target = "https://example.com/body-horror/"
    posts = {f"posts:{i}": _entry(i, f"p{i}", [f"Text of post {i} about gardens."]) for i in range(1, 4)}
    wpcorpus.save("example.com", {"version": wpcorpus.VERSION, "domain": "example.com", "posts": posts})
    near = {norm_url(posts["posts:1"]["link"]): fixer.paras_hash(posts["posts:1"])}
    rec = {"date": str(DAY), "target": target, "fix": "internal_links", "result": "skipped", "anchors_sig": fixer.anchors_sig(["a"]),
           "related_verdict": {"best": 0.2, "near": near, "posts": fixer.posts_sig(posts)}}
    store.write_json(store.data("fixes", "example.com.json"), [rec])
    store.write_json(store.data("links", "example.com.json"), {"suggestions": [{"target": target, "anchors": ["new wording"], "sources": []}]})
    ctx = SimpleNamespace(day=DAY + timedelta(days=1))
    notes: dict = {}
    assert fixer.plan(ctx, site, ["internal_links"], notes) == [] and notes == {"related_parked": 1}   # new anchors: still parked
    # the planner now finds an anchor phrase for it: tried at once
    store.write_json(store.data("links", "example.com.json"), {"suggestions": [{"target": target, "anchors": ["x"], "sources": [], "how": "anchor"}]})
    assert [j["target"] for j in fixer.plan(ctx, site, ["internal_links"])] == [target]
    store.write_json(store.data("links", "example.com.json"), {"suggestions": [{"target": target, "anchors": ["x"], "sources": []}]})
    # a close post's text changes: tried again
    wpcorpus.save("example.com", {"version": wpcorpus.VERSION, "domain": "example.com",
                                  "posts": {**posts, "posts:1": _entry(1, "p1", ["Text of post 1 about body horror now."])}})
    assert [j["target"] for j in fixer.plan(ctx, site, ["internal_links"])] == [target]
    # a new post is published: tried again
    wpcorpus.save("example.com", {"version": wpcorpus.VERSION, "domain": "example.com", "posts": {**posts, "posts:9": _entry(9, "p9", ["New."])}})
    assert [j["target"] for j in fixer.plan(ctx, site, ["internal_links"])] == [target]
    # unchanged corpus but RELATED_PARK_DAYS later: tried again
    wpcorpus.save("example.com", {"version": wpcorpus.VERSION, "domain": "example.com", "posts": posts})
    assert fixer.plan(ctx, site, ["internal_links"]) == []
    late = SimpleNamespace(day=DAY + timedelta(days=fixer.RELATED_PARK_DAYS + 1))
    assert [j["target"] for j in fixer.plan(late, site, ["internal_links"])] == [target]


def test_link_job_keeps_the_related_verdict_only_when_no_post_reached_related_min(home):
    from aeo.modules.fixer import Batcher, Relevance, corpus_entry
    corpus = {norm_url(f"https://example.com/p{i}/"): corpus_entry(
        {"kind": "posts", "id": i, "link": f"https://example.com/p{i}/", "title": f"P{i}", "modified": "x"},
        {"paras": [f"Soil and pots for houseplants number {i} indoors."], "links": []}) for i in range(1, 4)}
    tk = "https://example.com/zebra/"
    job = {"target": tk, "anchors": ["zebra quokka"], "sources": [], "title": "Zebra Quokka Facts"}
    ctx = SimpleNamespace(day=DAY, log=lambda *a: None)
    b = Batcher(ctx, Site(domain="example.com", name="E", wordpress=True), None, False, True, None, [])
    rec = fixer.link_job(ctx, Site(domain="example.com", name="E", wordpress=True), job, corpus, lambda k: 0.0, b,
                         rel=Relevance(corpus), related={"used": set(), "left": 3})
    assert rec["result"] == "skipped" and "Related line: 0 post(s)" in rec["detail"]
    assert set(rec["related_verdict"]["near"]) == set(corpus) and rec["related_verdict"]["best"] < fixer.RELATED_MIN


# ---------------- C25.6: routing after every run; one cross-site row for the canonical facts ----------------

from aeo import cli, notify, routing                                  # noqa: E402
from tests.test_ops_indexation import home as ops_home, _record_steps  # noqa: E402,F401  (fixture)


def _canon_row(i: int, domain: str) -> dict:
    from aeo.modules.entity import CANON_MISSING
    return {"id": i, "site": domain, "action": CANON_MISSING, "source": "entity audit", "owner": "owner", "status": "open",
            "added": "2026-12-10", "done": "", "link": f"https://{domain}/", "evidence": "", "impact": 15.0,
            "key": f"entity canonical missing {domain}", "executor": "owner", "priority": "P3", "value": 0}


def test_canonical_facts_rows_of_every_site_are_one_owner_row():
    rows = [_canon_row(1, "a.com"), _canon_row(2, "b.org"), _canon_row(3, "c.net")]
    out = routing.regroup(rows, "owner", DAY, scope={"a.com"})          # a cross-site group whatever the scope
    lead = [r for r in rows if r.get("source") == "group:entity-facts"]
    assert out["groups"] == 1 and len(lead) == 1
    assert lead[0]["executor"] == "owner" and lead[0]["owner"] == "owner" and lead[0]["members"] == [1, 2, 3]
    assert lead[0]["action"].startswith("Canonical brand facts for 3 sites")
    assert all(r["grouped_into"] == lead[0]["id"] and r["owner"] == "grouped" for r in rows[:3])
    # facts set on two sites: their rows close, the group dissolves and the last row is the owner's again
    rows[0]["status"] = rows[1]["status"] = "done"
    routing.regroup(rows, "owner", DAY)
    assert lead[0]["status"] == "done" and rows[2]["owner"] == "owner" and "grouped_into" not in rows[2]


def test_every_run_routes_the_rows_its_steps_raised(ops_home, monkeypatch):
    calls = _record_steps(monkeypatch)
    seen = []
    monkeypatch.setattr(cli.priority, "apply", lambda cfg, day, sites=None, gaps=None: seen.append(
        (str(day), sorted(s.domain for s in sites), len(calls))) or {"closed": 0})
    assert cli.main(["autopilot", "--slot", "morning", "--no-post", "--no-fix"]) == 0
    assert seen and seen[-1][2] == len(calls) and seen[-1][1] == ["a.com", "b.com"]    # after the last step
    rec = store.read_json(store.data("runs", "2026-12-03-morning.json"))
    assert rec["routed"]["closed"] == 0 and "seconds" in rec["routed"]


# ---------------- C25.7: a page walled for this runner (plantastichaven's 403) ----------------

from aeo.http import Fetched                                                   # noqa: E402
from tests import test_fixer_v4 as V4                                          # noqa: E402

WALL = Fetched(url="https://example.com/snake/", status=403, final_url="https://example.com/snake/",
               text="<html><head><title>Just a moment...</title></head></html>", headers={"server": "cloudflare"})


def wall_at(url, *a, **k):
    """The wall as a real fetch reports it: served at the address asked for (v19: a redirect elsewhere is another page)."""
    return Fetched(url=url, status=403, final_url=url, text=WALL.text, headers=WALL.headers)


def test_meta_trim_on_a_walled_page_compares_with_a_recent_crawl_and_waits_for_a_crawl_after_the_save(tmp_path, monkeypatch):
    wp = V4.FakeWP([V4._post(4, "snake", "<p>x</p>")], meta={4: {"title": "", "description": V4.LONG}})
    V4._setup(tmp_path, monkeypatch, wp, wall_at)
    row = {"url": "https://example.com/snake/", "demand": 3, "issues": [], "meta_description": V4.LONG, "status": 200,
           "checked": str(V4.DAY - timedelta(days=5))}
    store.write_json(store.data("audit", "example.com.json"), {"example.com/snake": row})
    rec = fixer.run(V4._ctx(), V4.SITE, apply=True)["log"][0]
    # review R3: the stored field confirms the write only; live waits for a crawl of the served page after the save
    assert rec["result"] == "unverified" and rec["stored_confirmed"] is True and "verified_by" not in rec
    assert "walled for this runner" in rec["detail"] and "waits for a crawl after the save" in rec["detail"]
    assert wp.meta_saved == [(4, None, V4.SHORT, True)]


@pytest.mark.parametrize("checked,status,served", [(20, 200, None), (5, 403, None), (5, 200, "Another text from a template.")])
def test_meta_trim_on_a_walled_page_without_a_matching_recent_crawl_is_skipped_not_deferred(tmp_path, monkeypatch, checked, status, served):
    wp = V4.FakeWP([V4._post(4, "snake", "<p>x</p>")], meta={4: {"title": "", "description": V4.LONG}})
    V4._setup(tmp_path, monkeypatch, wp, wall_at)
    row = {"url": "https://example.com/snake/", "demand": 3, "issues": [], "meta_description": served or V4.LONG,
           "status": status, "checked": str(V4.DAY - timedelta(days=checked))}
    if served:       # the audit still lists it as long: the field is long too, the page serves another text
        row["meta_description"] = served + " " + V4.LONG
    store.write_json(store.data("audit", "example.com.json"), {"example.com/snake": row})
    rec = fixer.run(V4._ctx(), V4.SITE, apply=True)["log"][0]
    assert rec["result"] == "skipped" and wp.meta_saved == []
    assert fixer.plan(V4._ctx(), V4.SITE, ["meta_trim"]) == []          # stored: waits RETRY_SKIPPED_AFTER_DAYS, not every run


def test_meta_trim_still_defers_on_a_real_error(tmp_path, monkeypatch):
    wp = V4.FakeWP([V4._post(4, "snake", "<p>x</p>")], meta={4: {"title": "", "description": V4.LONG}})
    V4._setup(tmp_path, monkeypatch, wp, lambda u: Fetched(url=u, status=503, final_url=u, text="busy"))
    store.write_json(store.data("audit", "example.com.json"), {"example.com/snake": {
        "url": "https://example.com/snake/", "demand": 3, "issues": [], "meta_description": V4.LONG, "status": 200, "checked": str(V4.DAY)}})
    assert fixer.run(V4._ctx(), V4.SITE, apply=True)["log"][0]["result"] == "deferred"


@pytest.mark.parametrize("fix,after,stored,crawl,ok", [
    # the stored field alone (no crawl after the save) never makes it live: it stays unverified, stored_confirmed
    ("seo_description", {"description": "New words."}, {"title": "", "description": "New words."}, None, False),
    # a crawl of 12-08 (after the 12-07 save) that serves the new text: live
    ("seo_description", {"description": "New words."}, {"title": "", "description": "New words."},
     {"checked": "2026-12-08", "status": 200, "meta_description": "New words."}, True),
    # a crawl after the save serving another text (a template or another plugin): not live, although the field holds it
    ("meta_trim", {"description": "Cut."}, {"title": "", "description": "Cut."},
     {"checked": "2026-12-08", "status": 200, "meta_description": "Theme excerpt text."}, False),
    # a crawl from before the save (or the save's own day) proves nothing
    ("seo_title", {"title": "A title"}, {"title": "A title", "description": ""},
     {"checked": "2026-12-07", "status": 200, "title": "A title"}, False),
    ("seo_title", {"title": "A title"}, {"title": "A title", "description": ""},
     {"checked": "2026-12-09", "status": 200, "title": "A title"}, True),
    ("seo_title", {"title": "%%title%% x"}, {"title": "%%title%% x", "description": ""},
     {"checked": "2026-12-09", "status": 200, "title": "%%title%% x"}, False)])   # a template: never
def test_a_walled_seo_field_save_needs_a_crawl_after_the_save_to_go_live(home, monkeypatch, fix, after, stored, crawl, ok):
    D = "example.com"
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-12-07", "url": "https://example.com/a/", "fix": fix, "result": "unverified", "post_id": 5, "kind": "posts",
         "after": after, "detail": "written"}])
    if crawl:
        store.write_json(store.data("audit", f"{D}.json"), {"example.com/a": {"url": "https://example.com/a/", **crawl}})
    monkeypatch.setattr(fixer, "fetch_as", wall_at)
    wp = SimpleNamespace(get_seo_meta=lambda kind, pid: stored)
    out = fixer.recheck_stored(Site(domain=D, name="E", wordpress=True), DAY, wp=wp)
    rec = store.read_json(store.data("fixes", f"{D}.json"))[0]
    assert (rec["result"] == "live") is ok and (rec.get("verified_by") == "crawl_served") is ok and out["live"] == int(ok)
    if not ok:
        assert rec["result"] == "unverified"
    if "%%" not in str(after):
        assert rec.get("stored_confirmed") is True


def test_seo_auto_does_not_revert_on_a_plain_403_wall(seo_home, monkeypatch):
    # review R3: the revert condition follows fixer.walled: a 401/403/429 with no challenge markers is a wall for this
    # runner, not the page failing after the write
    from tests.test_seo_auto import FakeWP as SeoWP, _live as seo_live
    plain403 = SimpleNamespace(status=403, headers={}, text="Forbidden", error="")
    monkeypatch.setattr(S, "_live", lambda url: plain403 if SeoWP.writes else seo_live(url))
    S.run(_ctx(seo_home), seo_home.site, apply=True)
    recs = store.read_json(store.data("fixes", "ex.com.json"), [])
    assert recs and all(r["result"] not in ("reverted", "revert_failed") for r in recs), [r["result"] for r in recs]
    assert all(t is not None or d is not None for _, t, d in SeoWP.writes) and len(SeoWP.writes) == len(recs)


def test_seo_auto_does_not_write_a_field_the_page_does_not_serve(seo_home):
    # guard (plan_page): a hand-set SEO field the page does not serve (template output or another plugin) is not written
    page = ('<html><head><title>Mouse Traps</title><meta name="description" content="A theme excerpt."></head>'
            '<body><h1>Mouse Traps</h1><p>Set traps along the walls.</p></body></html>')
    cand = {"url": URL2, "reasons": {"seo_title": ["truncated"]}, "query": "", "title": "Mouse Traps", "description": ""}
    props, nots = S.plan_page(_ctx(seo_home), seo_home.site, cand, {"id": 1, "kind": "posts", "raw": ""}, page,
                              {"title": "Another Title Set In Yoast", "description": ""}, [0])
    assert props == {} and "differs from what the page serves" in nots["seo_title"]


def test_the_same_runs_recheck_uses_wordpress_when_the_page_is_walled(monkeypatch):
    monkeypatch.setattr(fixer, "fetch_as", wall_at)
    monkeypatch.setattr(fixer, "RECHECK_AFTER", 0)
    rec = {"url": "https://example.com/a/", "fix": "internal_links", "target": "https://example.com/t/", "post_id": 5,
           "kind": "posts", "result": "saved", "detail": "saved"}
    wp = SimpleNamespace(rendered=lambda kind, pid: page('<p>see <a class="aeo-link" href="https://example.com/t/">t</a></p>'))
    fixer.recheck([rec], 0.0, wp=wp)
    assert rec["result"] == "live" and rec["verified_by"] == "rest_rendered"
    other = {**rec, "result": "saved", "detail": "saved"}
    fixer.recheck([other], 0.0)                         # without WordPress: unverified, as before
    assert other["result"] == "unverified"
