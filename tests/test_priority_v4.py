"""Engine v4, PRIO stream: contract-A fields on open actions (aeo/priority.py), Do next by priority, monitor-only
declines, update holds on the tracker, the standup's done checks, one edit-velocity row per site, the unvalued title
template, impact's new change sources and early reads, the plan's action keys and observed confidence, the weekly
AI-visibility summary, and the action archive. No network."""
from __future__ import annotations

import csv
import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import priority, quality, store
from aeo.config import Config, Site
from aeo.discover import SitemapEntry
from aeo.modules import Ctx, gsc, impact, plan, standup, updates, weekly
from aeo.searchdata import SearchData

D = "a.com"
SITE = Site(domain=D, name="A", brand_names=["A"])
DAY = date(2026, 12, 4)
P = "https://a.com"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (False, ""))
    monkeypatch.delenv("WP_AUTH_A_COM", raising=False)
    return tmp_path


def cfg(auto=("internal_links", "affiliate_rel"), owner="owner") -> Config:
    return Config(sites=[SITE], owner=owner, auto_fix=list(auto))


def _csv(name: str, fields: list[str], rows: list[dict]) -> None:
    p = store.data("search", D, name)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def _pages(clicks: dict[str, int]) -> None:
    _csv("gsc_pages.csv", ["page", "clicks", "impressions", "position"],
         [{"page": f"{P}{path}", "clicks": c, "impressions": c * 20, "position": 5} for path, c in clicks.items()])


def _add(action, source, owner="Eng", **kw):
    return store.add_action(D, action, source, owner, when=kw.pop("when", date(2026, 12, 1)), **kw)[0]


def _rows() -> dict[int, dict]:
    return {r["id"]: r for r in store.actions()}


# ---------------- priority.apply: values, units, executors, order ----------------

def test_apply_values_each_kind_in_its_own_unit_and_orders_by_priority(home):
    _pages({"/down/": 80, "/a/": 5, "/b/": 3})
    store.write_json(store.data("search", D, "meta.json"), {"gsc": {"source": "api", "start": "2026-11-03", "end": "2026-11-30"}})
    store.write_json(store.data("plan", f"{D}.json"), {"gaps": [
        {"type": "ctr_opportunity", "title": 'Rewrite the title for "q"', "est_clicks_28d": 40.0, "confidence": 0.5,
         "evidence": "position 3", "action_key": "gsc ctr_opportunity q"}]})
    blocker = _add("restore HTTP 200 on 1 page(s), e.g. https://a.com/down/", "crawler monitor", impact=300.0, link=f"{P}/down/",
                   key="crawler status 2026-12-01")
    llms = _add("fix or remove dead llms.txt links on 1 page(s), e.g. https://a.com/x", "crawler monitor", impact=300.0,
                key="crawler llms_404 2026-12-01")
    ctr = _add('Rewrite the title for "q"', "gsc:ctr_opportunity", "agent", impact=40.0, key="gsc ctr_opportunity q")
    links = _add("add internal links to 3 pages that need them", "links", "agent", impact=2.0, key="links-plan")
    money = _add("add 2-3 recommended products on /a/", "monetization", "owner", impact=25.0, link=f"{P}/a/")
    monitor = _add("Position held but impressions fell on /b/; likely lower demand. Monitor; no on-page fix indicated by the data.",
                   "gsc:declining_page", "owner", impact=70.0, link=f"{P}/b/")
    docs = _add("replace the intro on https://a.com/a/ with the drafted answer to \"q a\"", "docs pass", "unassigned", impact=40)
    store.write_json(store.data("fixes", f"{D}.json"), [{"date": "2026-12-02", "url": f"{P}/a/", "fix": "internal_links", "result": "live"}])
    counts = priority.apply(cfg(), DAY)
    r = _rows()
    assert (r[blocker["id"]]["value"], r[blocker["id"]]["unit"], r[blocker["id"]]["confidence"]) == (80.0, "clicks/28d", "high")
    assert r[blocker["id"]]["priority"] == "P1" and "clicks at risk" in r[blocker["id"]]["basis"]
    assert (r[llms["id"]]["value"], r[llms["id"]]["unit"], r[llms["id"]]["basis"]) == (None, None, "AI visibility: not measured")
    assert (r[ctr["id"]]["value"], r[ctr["id"]]["confidence"], r[ctr["id"]]["priority"]) == (40.0, "medium", "P2")
    assert r[links["id"]]["executor"] == "auto" and r[links["id"]]["owner"] == "agent"     # internal_links, the fixer reached the site
    assert r[money["id"]]["value"] is None and r[money["id"]]["priority"] == "P3"
    assert r[monitor["id"]]["status"] == "done" and "monitor only" in r[monitor["id"]]["evidence"]
    assert r[docs["id"]]["executor"] == "owner" and r[docs["id"]]["owner"] == "owner"     # answer_box is opt-in: the owner's
    assert r[blocker["id"]]["owner"] == "owner"                                          # "Eng" is the configured owner
    assert counts["executor"] == {"owner": 5, "auto": 1}
    order = [x["id"] for x in standup._choose(SITE, 10)]
    assert order[:2] == [blocker["id"], ctr["id"]] and order.index(links["id"]) < order.index(money["id"])


def test_ai_work_is_valued_in_ai_sessions_when_measured(home):
    store.write_json(store.data("geo", f"{D}.json"), {"ai_visibility": {
        "status": "measured", "sessions": 40, "prior_sessions": 30,
        "pages": [{"url": f"{P}/a/", "sessions": 25, "sources": ["chatgpt.com"]}]}})
    page = _add("serve GPTBot the full page on 1 new/updated page(s), e.g. /a/", "publish-to-index", link=f"{P}/a/", key="publish serve GPTBot the full page")   # v14: llms.txt rows close (a retired check)
    other = _add("serve GPTBot the full page on 1 new/updated page(s), e.g. /z/", "publish-to-index", link=f"{P}/z/", key="publish x")
    ent = _add('set name on homepage schema to "A"', "entity audit", link=f"{P}/")
    priority.apply(cfg(), DAY)
    r = _rows()
    assert (r[page["id"]]["value"], r[page["id"]]["unit"], r[page["id"]]["priority"]) == (25.0, "ai_sessions/28d", "P2")
    assert r[other["id"]]["value"] is None and "not among the top" in r[other["id"]]["basis"]
    assert (r[ent["id"]]["value"], r[ent["id"]]["confidence"]) == (40.0, "low")


def test_a_title_hygiene_row_counts_pages_and_a_grouped_blocker_says_it_is_a_floor(home):
    _pages({"/a/": 12})
    hyg = _add("shorten the title on 3 new/updated page(s), e.g. /a/", "publish-to-index", link=f"{P}/a/", key="publish shorten the title")
    down = _add("restore HTTP on 40 new/updated page(s), e.g. /a/", "publish-to-index", link=f"{P}/a/", key="publish restore HTTP")
    priority.apply(cfg(), DAY)
    r = _rows()
    assert (r[hyg["id"]]["value"], r[hyg["id"]]["unit"], r[hyg["id"]]["priority"]) == (3.0, "pages", "P4")
    assert r[down["id"]]["value"] == 12.0 and "floor: 1 of 40" in r[down["id"]]["basis"] and r[down["id"]]["confidence"] == "medium"


def test_seo_meta_rows_are_auto_only_where_the_fixer_does_them(home):
    row = _add("shorten the meta description on 1 new/updated page(s), e.g. /a/", "publish-to-index", link=f"{P}/a/")
    store.write_json(store.data("fixes", f"{D}.json"), [{"date": "2026-12-03", "url": f"{P}/a/", "fix": "meta_trim", "result": "live"}])
    priority.apply(cfg(), DAY)
    assert _rows()[row["id"]]["executor"] == "owner"
    priority.apply(cfg(auto=("meta_trim",)), DAY)          # v14: the real kind (no site ever had "seo_meta")
    assert _rows()[row["id"]]["executor"] == "auto" and _rows()[row["id"]]["owner"] == "agent"


def test_held_rows_leave_do_next_and_the_stale_secret_ask_closes(home, monkeypatch):
    store.write_json(store.data("search", D, "meta.json"), {"gsc": {"source": "api", "start": "2026-11-03", "end": "2026-11-30"}})
    drop = _add("clicks fell 43% (331→188, 28 days vs the 28 before): add the GSC_SERVICE_ACCOUNT_JSON secret so next Monday's "
                "run names the pages and queries that lost them", "gsc:site_drop", "owner", impact=143.0, key="gsc-site-drop")
    dec = _add("Check /x/ for recent edits, indexing or canonical changes; refresh content for \"x\".", "gsc:declining_page", "owner",
               impact=24.0, link=f"{P}/x/")
    ref = _add("Paste the approved SEO fields", "refresh", "owner", key="refresh-seo:r-1")
    keep = _add("add 2-3 recommended products on /a/", "monetization", "owner")
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (True, "November 2026 core update settling"))
    counts = priority.apply(cfg(), DAY)
    r = _rows()
    assert r[drop["id"]]["status"] == "done" and "runs from the API" in r[drop["id"]]["evidence"]
    assert r[dec["id"]]["held"].startswith("held: November") and r[ref["id"]]["held"] and counts["held"] == 2
    assert [x["id"] for x in standup._choose(SITE, 5)] == [keep["id"]]
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (False, ""))
    priority.apply(cfg(), DAY + timedelta(days=1))
    assert "held" not in _rows()[dec["id"]] and len(standup._choose(SITE, 5)) == 3


def test_the_secret_ask_closes_when_the_gsc_report_ran_from_the_api(home):
    """Production: the search data's gsc pull comes from the sibling engine, but the gsc module itself runs in api mode."""
    store.write_json(store.data("search", D, "meta.json"), {"gsc": {"source": "github:x/y", "start": "2026-11-02", "end": "2026-11-29"}})
    drop = _add("clicks fell 43%: add the GSC_SERVICE_ACCOUNT_JSON secret so next Monday's run names the pages",
                "gsc:site_drop", "owner", impact=143.0, key="gsc-site-drop")
    priority.apply(cfg(), DAY)
    assert _rows()[drop["id"]]["status"] == "open"
    store.write_json(store.data("gsc", f"{D}.json"), {"updated": "2026-11-30", "mode": "period-over-period (api)",
                                                      "window": ["2026-10-31", "2026-11-27"]})
    priority.apply(cfg(), DAY)
    assert _rows()[drop["id"]]["status"] == "done" and "2026-10-31..2026-11-27" in _rows()[drop["id"]]["evidence"]


def test_sort_key_breaks_ties_by_date_added_and_puts_unprioritised_rows_last():
    a = {"id": 2, "priority": "P2", "unit": "clicks/28d", "value": 20, "confidence": "low", "added": "2026-12-02"}
    b = {"id": 1, "priority": "P2", "unit": "clicks/28d", "value": 20, "confidence": "low", "added": "2026-12-03"}
    c = {"id": 3, "priority": "P1", "unit": "ai_sessions/28d", "value": 40, "confidence": "medium", "added": "2026-12-04"}
    d = {"id": 4, "impact": 300, "added": "2026-11-01"}
    assert [x["id"] for x in sorted([d, b, a, c], key=priority.sort_key)] == [3, 2, 1, 4]
    assert priority.label(c) == "P1 · est. +40 ai_sessions/28d, medium conf." and priority.label({"priority": "P3", "value": None}) == "P3 · unvalued"


def test_standup_applies_priorities_and_its_do_today_follows_them(home):
    _pages({"/down/": 50})
    low = _add("add 2-3 recommended products on /a/", "monetization", "owner", impact=99.0)
    high = _add("restore HTTP 200 on 1 page(s), e.g. https://a.com/down/", "crawler monitor", impact=1.0, link=f"{P}/down/",
                key="crawler status 2026-12-01")
    ctx = Ctx(cfg=cfg(), day=DAY, drafter=None, log=lambda *a: None, deliver=False)
    out = standup.run(ctx, SITE)                     # a Friday: the daily post
    lines = out["post"]["lines"]
    first = lines[lines.index("*Do today*") + 1]
    assert first.startswith(f"1. owner: restore HTTP 200") and "P1 · est. +50 clicks/28d, high conf." in first
    assert lines[lines.index("*Do today*") + 2].startswith("2. owner: add 2-3") and out["priority"]["priority"] == {"P1": 1, "P3": 1}
    assert {high["id"], low["id"]} == {r["id"] for r in store.open_actions(D)}


# ---------------- gsc: monitor-only declines are not work ----------------

def test_gsc_monitor_only_detection_and_close():
    assert gsc.monitor_only({"type": "declining_page", "cause": "impressions_drop", "action": "x"})
    assert gsc.monitor_only({"type": "declining_page", "action": "Position held ... Monitor; no on-page fix indicated by the data."})
    assert not gsc.monitor_only({"type": "declining_page", "cause": "position_drop", "action": "Check /x/"})


def test_plan_leaves_monitor_only_declines_out_and_keys_every_gap(home):
    store.write_json(store.data("gsc", f"{D}.json"), {"items": [
        {"type": "declining_page", "page": f"{P}/m/", "query": "m", "est_clicks": 70.0, "cause": "impressions_drop",
         "action": "Position held but impressions fell on /m/; likely lower demand. Monitor; no on-page fix indicated by the data."},
        {"type": "ctr_opportunity", "page": f"{P}/c/", "query": "c q", "est_clicks": 20.0, "action": 'Rewrite "c q"'}]})
    store.write_json(store.data("indexation", f"{D}.json"), {"findings": [{"key": "discovery", "action": "link them", "est_clicks": 5.0,
                                                                         "owner": "agent"}], "pages": []})
    gaps = plan.gather(SITE, "owner", DAY)
    assert [(g["type"], g["action_key"]) for g in gaps] == [("ctr_opportunity", "gsc ctr_opportunity c q"), ("index_discovery", "index-discovery")]
    assert gaps[0]["est_clicks_28d"] == 20.0


def test_plan_confidence_moves_toward_the_observed_lift_from_five_measured_changes(home):
    store.write_json(store.data("impact", f"{D}.json"), {"by_type": {"fix:internal_links": {"lifts": [0.8, 0.9, 1.2, 0.7]}}})
    assert plan.observed_confidence(D) == {}
    store.write_json(store.data("impact", f"{D}.json"), {"by_type": {"fix:internal_links": {"lifts": [0.8, 0.9, 1.2, 0.7, 0.85]}}})
    conf, basis = plan.observed_confidence(D)["links"]
    assert conf == round(0.35 * (1 - 5 / 15) + 1.0 * 5 / 15, 2) and "5 of 5 measured changes" in basis   # 5 of 5 lifted
    g = plan.gap("links", "link /x/", f"{P}/x/", 10.0, "", "agent", None, "links-plan", (conf, basis))
    assert g["confidence"] == conf and g["confidence_basis"] == basis


# ---------------- standup.verify_done ----------------

def _audit(**kw) -> dict:
    return {"url": f"{P}/a/", "checked": "2026-12-03", "kind": "article", "words": 900, "issues": [], **kw}


def test_verify_done_needs_every_url_of_a_grouped_row():
    row = {"action": "shorten the title on 3 new/updated page(s), e.g. /a/", "link": f"{P}/a/", "added": "2026-12-01", "evidence": "",
           "source": "publish-to-index"}
    rows = {"a.com/a": _audit()}
    assert standup.verify_done(row, rows, [], "2026-12-01") == ""          # no list: one example proves nothing
    row["urls"] = [f"{P}/a/", f"{P}/b/"]
    assert standup.verify_done(row, rows, [], "2026-12-01") == ""          # /b/ not audited since
    rows["a.com/b"] = _audit(url=f"{P}/b/")
    assert "title_length resolved on all 2 pages" in standup.verify_done(row, rows, [], "2026-12-01")


def test_verify_done_maps_codes_exactly_and_only_on_what_the_audit_evaluated():
    one = lambda text, page: standup.verify_done({"action": text, "link": f"{P}/a/", "added": "2026-12-01", "evidence": "",
                                                  "source": "publish-to-index"},
                                                 {"a.com/a": page}, [], "2026-12-01")
    length = _audit(issues=[{"code": "meta_description_length"}])
    assert one("shorten the meta description on 1 new/updated page(s), e.g. /a/", length) == ""
    assert "meta_description_missing resolved" in one("add a meta description on 1 new/updated page(s), e.g. /a/", length)
    assert one('Rewrite the title and meta description for "q"', _audit()) == ""        # a CTR rewrite is not a length fix
    intro = 'replace the intro on https://a.com/a/ with the drafted answer to "q"'
    assert one(intro, _audit(kind="about")) == ""                                       # answers are tested on articles only
    assert "no_direct_answer resolved" in one(intro, _audit())


# ---------------- quality: one edit-velocity row, engine saves apart ----------------

def _sitemap(n: int, moved: dict[int, str]) -> dict:
    return {f"{P}/p{i}/": SitemapEntry(f"{P}/p{i}/", moved.get(i, "2026-06-01T10:00:00+00:00"), f"{P}/post-sitemap.xml") for i in range(n)}


def test_edit_velocity_keys_by_site_excludes_engine_saves_merges_and_closes(home):
    ctx = SimpleNamespace(day=DAY, log=lambda *a: None)
    for day_ in ("2026-11-30", "2026-12-01"):
        _add(f"Stop bulk date changes on {day_}", "quality", "Owner", key=f"edit velocity {D} {day_}")
    moved = {i: "2026-12-03T05:00:00+00:00" for i in range(6)}
    store.write_json(store.data("fixes", f"{D}.json"), [{"date": "2026-12-03", "url": f"{P}/p{i}/", "fix": "internal_links",
                                                         "result": "saved"} for i in range(3)])
    sd = SearchData(D, pages={f"a.com/p{i}": {"clicks": 10} for i in range(6)})
    quality.run(ctx, SITE, _sitemap(20, moved), set(), sd)
    rows = [r for r in store.actions() if r["source"] == "quality"]
    open_ = [r for r in rows if r["status"] != "done"]
    assert len(open_) == 1 and open_[0]["key"] == f"edit velocity {D}"
    assert open_[0]["action"].startswith("Stop bulk date changes: 3 of 20 posts (15%)") and "3 engine saves" in open_[0]["action"]
    assert any("same finding as" in r["evidence"] for r in rows if r["status"] == "done")
    bulk = store.read_json(store.data("quality", f"{D}.json"))["edit_velocity"]["bulk"]
    assert (bulk["owner_modified"], bulk["clicks_28d"]) == (3, 30)
    # engine saves only: no owner ask
    store.write_json(store.data("fixes", f"{D}.json"), [{"date": "2026-12-03", "url": f"{P}/p{i}/", "fix": "internal_links",
                                                         "result": "saved"} for i in range(6)])
    v = quality.edit_velocity(SITE, _sitemap(20, moved), DAY)
    assert not v["alert"] and v["max_share"] == 0.3
    # 14 days on with no bulk day: the ask closes
    later = SimpleNamespace(day=DAY + timedelta(days=15), log=lambda *a: None)
    quality.run(later, SITE, _sitemap(20, {}), set(), sd)
    assert not [r for r in store.open_actions(D) if r["source"] == "quality"]


# ---------------- impact: more change sources, early reads ----------------

def test_impact_ingests_refreshes_and_done_actions_and_reads_early(home):
    store.write_json(store.data("refresh", f"{D}.json"), {"items": [
        {"id": "r-1", "status": "published", "url": f"{P}/r/", "result": {"date": "2026-11-10", "status": "saved"}},
        {"id": "r-2", "status": "drafted", "url": f"{P}/d/"}]})
    a = _add("shorten the title on https://a.com/t/", "publish-to-index", link=f"{P}/t/")
    b = _add("add 2-3 products on https://a.com/m/", "monetization", link=f"{P}/m/")
    store.close_action(a["id"], date(2026, 11, 12), "done by owner via dashboard")
    store.close_action(b["id"], date(2026, 11, 12), "not re-detected on 2026-11-12")
    ch = impact.other_changes(SITE)
    assert [(c["type"], c["url"]) for c in ch] == [("fix:refresh", f"{P}/r/"), ("action:publish-to-index", f"{P}/t/")]
    daily = []
    for i in range(30):
        dd = str(date(2026, 10, 27) + timedelta(days=i))
        daily += [{"date": dd, "page": f"{P}/r/", "clicks": 1.0 if dd < "2026-11-10" else 3.0},
                  {"date": dd, "page": f"{P}/other/", "clicks": 5.0}]
    e = impact.early_read({"date": "2026-11-10", "url": f"{P}/r/"}, daily)
    assert e["label"] == "early" and (e["before_clicks"], e["after_clicks"]) == (14, 42) and e["lift"] == 2.0
    assert impact.early_read({"date": "2026-11-20", "url": f"{P}/r/"}, daily) is None     # 14 days after not in the data yet


# ---------------- weekly: AI visibility, never a key ----------------

def test_weekly_ai_visibility_summary(home):
    assert weekly.ai_visibility_lines(D) == (["AI visibility: not measured"], None)
    store.write_json(store.data("geo", f"{D}.json"), {"ai_visibility": {"status": "too_few", "sessions": 4, "prior_sessions": 2,
                                                                       "period": {"start": "2026-11-05", "end": "2026-12-02"}}})
    lines, _ = weekly.ai_visibility_lines(D)
    assert "too few sessions to judge" in lines[1]
    store.write_json(store.data("geo", f"{D}.json"), {"ai_visibility": {
        "status": "measured", "sessions": 30, "prior_sessions": 20, "period": {"end": "2026-12-02"},
        "by_source": [{"source": "chatgpt.com", "sessions": 25}], "pages": [{"url": f"{P}/a/", "sessions": 12}],
        "bing_ai": {"status": "measured", "citations": 7}, "eligible": {"checked": 10, "eligible": 6}}})
    lines, ai = weekly.ai_visibility_lines(D)
    assert lines[1].split() == ["Sessions", "30", "20", "+50%"] and "chatgpt.com 25" in lines[2] and "/a/ 12" in lines[3]
    assert "Bing AI citations: 7 (proxy: Bing's AI Performance export)" in lines and not any("key" in l.lower() for l in lines)


# ---------------- archive ----------------

def test_archive_moves_old_done_rows_and_history_reads_them(home):
    old = _add("old fix on https://a.com/o/", "publish-to-index", link=f"{P}/o/")
    owner = _add("owner decision", "refresh", "owner", key="refresh-seo:r-9")
    recent = _add("recent fix", "links", "agent")
    last = _add("last fix", "links", "agent", key="x")
    store.close_action(old["id"], date(2026, 10, 1), "audit 2026-10-01: title_length resolved on https://a.com/o/")
    store.close_action(owner["id"], date(2026, 10, 1), "dismissed by sam via dashboard")
    store.close_action(recent["id"], date(2026, 11, 20), "x")
    store.close_action(last["id"], date(2026, 10, 1), "x")
    assert priority.archive(DAY) == 1
    assert [r["id"] for r in store.actions()] == [owner["id"], recent["id"], last["id"]]   # owner's decision and the top id stay
    arch = store.read_jsonl(store.data("actions-archive", "2026-10.jsonl"))
    assert [r["id"] for r in arch] == [old["id"]] and priority.archive(DAY) == 0
    assert {r["id"] for r in priority.history(D)} == {old["id"], owner["id"], recent["id"], last["id"]}
    assert store.add_action(D, "new", "links", "agent")[0]["id"] == last["id"] + 1


# ---------------- opportunities: the title template is unvalued ----------------

def test_title_template_action_is_unvalued(home, monkeypatch):
    from aeo.modules import opportunities as O
    rows = {f"a.com/t{i}": {"url": f"{P}/t{i}/", "kind": "article", "issues": [{"code": "title_length"}],
                            "title": f"Running shoe model number {i} reviewed in depth this year | Brand"} for i in range(12)}
    store.write_rows(store.data("audit", f"{D}.json"), rows)
    monkeypatch.setattr(O, "load_search", lambda d: SearchData(domain=d, queries=[{"query": "x", "page": f"{P}/t1/", "clicks": 0,
                                                                                    "impressions": 5, "position": 40.0}]))
    ctx = Ctx(cfg=cfg(), day=DAY, drafter=None, log=lambda *a: None, deliver=False)
    res = O.run(ctx, SITE)
    tmpl = next(a for a in store.actions() if a["source"] == "seo:template")
    assert tmpl["impact"] == 0 and "unvalued" in tmpl["evidence"]
    assert any("sitewide · unvalued" in l for l in res["post"]["lines"])
    item = next(i for i in store.read_json(store.data("opportunities", f"{D}.json"))["items"] if i["type"] == "template")
    assert item["impact"] is None


def test_weekly_reports_search_numbers_but_does_not_judge_them_during_an_update_hold(home, monkeypatch):
    _csv("gsc_daily.csv", ["date", "clicks", "impressions", "position"],
         [{"date": str(DAY - timedelta(days=i)), "clicks": 5, "impressions": 100, "position": 5} for i in range(1, 70)])
    ctx = Ctx(cfg=cfg(), day=DAY, drafter=None, log=lambda *a: None, deliver=False)
    lines, data = weekly.build(ctx, SITE)
    assert data["search"]["clicks"] == 140 and not any(l.startswith("- not judged") for l in lines)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (True, "November 2026 core update settling"))
    lines, _ = weekly.build(ctx, SITE)
    assert "- not judged: November 2026 core update settling" in lines and len(lines) < 40
