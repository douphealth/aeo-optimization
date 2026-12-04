"""Review fixes (analytics): audit closes only for audit-raised asks, unvalued indexation and noindex-triage rows,
held rows never as to-dos, the dashboard's order mirroring priority.sort_key, the 16-month backfill outside the URL
Inspection deadline, plan confidence toward the success rate, losses held/missing shown as such, AI visibility on a
short GA4 history, and a fix counted once in impact."""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import aivis, priority, searchdata, store
from aeo.config import Config, Site
from aeo.modules import Ctx, geo, impact, plan, standup
from tests.test_dashboard_v4 import FULL_AI, SITES_YAML, TICK, _build, _render, _write
from tests.test_geo import DAY as GEO_DAY, SITE as GEO_SITE, U as GEO_U, home as home  # noqa: F401  (fixture)
from tests.test_geo_v4 import with_history

P = "https://a.com"


# ---------------- 1. standup.verify_done: only audit-raised asks close on an audit ----------------

def _page(**kw) -> dict:
    return {"url": f"{P}/a/", "checked": "2026-12-03", "kind": "article", "words": 900, "issues": [], **kw}


def test_a_search_console_ask_that_mentions_a_direct_answer_is_not_closed_by_an_audit_that_never_saw_the_code():
    striking = {"action": 'answer "how often to water philodendron" in its own H2 with a 40-60 word direct answer, and use the '
                          "query in the title on /a/", "source": "seo:striking", "link": f"{P}/a/", "added": "2026-11-28",
                "evidence": "1676 impressions, position 6.4"}
    rows = {"a.com/a": _page()}
    assert standup.verify_done(striking, rows, [], "2026-11-28") == ""          # the code was never there: nothing resolved
    docs = {**striking, "action": f'replace the intro on {P}/a/ with the drafted answer to "q"', "source": "docs pass"}
    assert "no_direct_answer resolved" in standup.verify_done(docs, rows, [], "2026-11-28")


# ---------------- 2 and 8. priority: unvalued indexation rows, triage:noindex ----------------

def _sx() -> SimpleNamespace:
    return SimpleNamespace(site=Site(domain="a.com"), clicks={}, gaps={}, text_gaps={}, ai=None, bulk=None)


@pytest.mark.parametrize("src, prio", [("index:site_suppression", "P2"), ("index:noindex_live", "P3"),
                                       ("index:crawl_resumed", "P3"), ("index:crawl_dropped", "P3"), ("triage:noindex", "P3")])
def test_unvalued_indexation_findings_and_noindex_triage_are_unvalued_not_zero(src, prio):
    r = {"source": src, "action": "Google has almost stopped crawling the site", "impact": 0.0, "key": "k", "owner": "owner"}
    f = priority.value_of(r, _sx())
    blocker = f.pop("blocker", False)
    assert f["value"] is None and f["unit"] is None                               # never 0 clicks
    assert blocker is (src == "index:site_suppression")
    assert priority.priority_of(f, "owner", blocker) == prio


# ---------------- 3 and 7. dashboard: held rows, the sort order ----------------

def _row(i, name, prio, value, unit, conf, executor="owner", **kw) -> dict:
    return {"id": i, "site": "a.com", "action": name, "owner": "owner", "status": "open", "added": "2026-11-30", "impact": 0,
            "key": name.lower(), "priority": prio, "value": value, "unit": unit, "basis": "b", "confidence": conf, "executor": executor, **kw}


ROWS = [
    _row(1, "PAGES-ROW big page count", "P2", 500, "pages", "high"),
    _row(2, "AI-ROW ai sessions", "P2", 100, "ai_sessions/28d", "high"),
    _row(3, "CLICKS-LOW-ROW thirty low", "P2", 30, "clicks/28d", "low"),       # 30 x 0.35 = 10.5
    _row(4, "CLICKS-HIGH-ROW fifteen high", "P2", 15, "clicks/28d", "high"),   # 15 x 1 = 15
    _row(5, "HELD-ROW declining page", "P1", 400, "clicks/28d", "high", source="gsc:declining_page",
         held="held: December 2026 core update rolling out"),
]


@pytest.fixture
def dash(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "sites.yaml").write_text(SITES_YAML, encoding="utf-8")
    d = tmp_path / "data"
    _write(d / "actions.json", ROWS)
    _write(d / "last-run.json", {"run_number": 46, "url": "https://github.com/example/aeo/actions/runs/1", "event": "workflow_dispatch",
                                 "finished": "2026-12-03T21:07:41Z", "outcome": "success"})
    _write(d / "connections.json", {"checked": "2026-12-04", "secrets_in_this_run": {"OPENAI_API_KEY": False, "ANTHROPIC_API_KEY": False}})
    _write(tmp_path / ".github" / "workflows" / "aeo-tick.yml", TICK)
    return tmp_path


def test_held_rows_are_never_to_dos_and_order_mirrors_priority_sort_key(dash):
    out = _render(_build(dash), "2026-12-04T08:00:00Z", "today", "decisions", "site/a.com", "actions")
    today = out["views"]["today"]["main"]
    assert "HELD-ROW" not in today and "1 action held for a Google update" in today
    dec = out["views"]["decisions"]["main"]
    todo = dec[dec.index("You decide or do"):dec.index("Engine will do")]
    assert "HELD-ROW" not in todo                                                  # a P1 held row is not a to-do
    # unit first (clicks, AI sessions, pages), then value x confidence weight: never the raw value across units
    order = [todo.index(n) for n in ("CLICKS-HIGH-ROW", "CLICKS-LOW-ROW", "AI-ROW", "PAGES-ROW")]
    assert order == sorted(order)
    assert dec.index("Held (1)") < dec.index("HELD-ROW") and "December 2026 core update rolling out" in dec[dec.index("HELD-ROW") - 400:]
    page = out["views"]["site/a.com"]["main"]
    do_next = page[page.index("Do next"):page.index("Held (1)")]
    assert "HELD-ROW" not in do_next and page.index("Held (1)") < page.index("HELD-ROW")
    assert "HELD-ROW" in out["views"]["actions"]["main"]                           # still listed in the full table, marked
    keys = sorted(ROWS, key=priority.sort_key)
    assert [r["id"] for r in keys if not r.get("held")] == [4, 3, 2, 1]           # the Python order the app now mirrors


# ---------------- 4. searchdata.pull: the 16-month backfill outside the inspection deadline ----------------

def test_backfill_runs_after_url_inspection_and_never_eats_its_deadline(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    now = [1000.0]
    monkeypatch.setattr(searchdata, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(searchdata, "google_info", lambda: {"type": "service_account"})
    monkeypatch.setattr(searchdata, "google_session", lambda *scopes: object())
    monkeypatch.setattr(searchdata, "pull_gsc", lambda *a, **k: False)
    monkeypatch.setattr(searchdata, "pull_ga4", lambda *a, **k: False)
    monkeypatch.setattr(searchdata, "gsc_property", lambda sess, site: f"sc-domain:{site.domain}")
    monkeypatch.delenv("BING_API_KEY", raising=False)
    steps, shares = [], []

    def inspect(sess, prop, todo, today, log=print, deadline=None):
        steps.append(("inspect", prop))
        shares.append(deadline - now[0])
        return []

    def backfill(sess, prop, domain, today, log=print, force=False):
        steps.append(("backfill", prop))
        now[0] += 300.0                                       # a slow backfill
        return "daily+pages"
    monkeypatch.setattr(searchdata, "inspect_urls", inspect)
    monkeypatch.setattr(searchdata, "pull_history_16m", backfill)
    sites = [Site(domain="s0.com"), Site(domain="s1.com")]
    searchdata.pull(Config(sites=sites), sites, date(2026, 12, 4), log=lambda *a: None, inspect_budget_s=400)
    assert steps == [("inspect", "sc-domain:s0.com"), ("backfill", "sc-domain:s0.com"),
                     ("inspect", "sc-domain:s1.com"), ("backfill", "sc-domain:s1.com")]
    assert shares == [200.0, 400.0]       # each inspection gets its full share: the backfill's 300 s count against neither


# ---------------- 5. plan.observed_confidence: toward the success rate ----------------

def test_measured_success_raises_confidence_and_failures_lower_it(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    prior = plan.PROFILES["links"][0]
    store.write_json(store.data("impact", "a.com.json"), {"by_type": {"fix:internal_links": {"lifts": [0.2] * 5}}})
    conf, basis = plan.observed_confidence("a.com")["links"]
    assert conf == round(prior * (10 / 15) + 1.0 * (5 / 15), 2) and conf > prior    # +20% lifts every time: more confident
    assert "5 of 5 measured changes lifted clicks" in basis and "+20%" in basis
    store.write_json(store.data("impact", "a.com.json"), {"by_type": {"fix:internal_links": {"lifts": [-0.1, -0.2, 0.3, -0.05, -0.4]}}})
    conf, basis = plan.observed_confidence("a.com")["links"]
    assert conf == round(max(prior * (10 / 15) + 0.2 * (5 / 15), 0.05), 2) and conf < prior and "1 of 5" in basis
    store.write_json(store.data("impact", "a.com.json"), {"by_type": {"fix:internal_links": {"lifts": [0.2] * 4}}})
    assert plan.observed_confidence("a.com") == {}                                   # under 5: the profile stands


# ---------------- 6. losses held or missing are never "0 lost" ----------------

def test_losses_status_passes_through_and_the_ai_view_never_reads_held_as_nothing_lost(dash):
    held = {**FULL_AI, "losses": [], "losses_status": "held", "losses_reason": "December 2026 core update rolling out"}
    _write(dash / "data" / "geo" / "a.com.json", {"updated": "2026-12-03", "ai_visibility": held})
    data = json.loads(_build(dash).read_text(encoding="utf-8"))
    a = data["ai_visibility"]["a.com"]
    assert a["losses"] == [] and a["losses_status"] == "held" and "core update" in a["losses_reason"]
    out = _render(_build(dash), "2026-12-04T08:00:00Z", "ai")
    ai = out["views"]["ai"]["main"]
    assert "not judged (held) | Pages losing AI sessions" in ai
    assert "No page lost AI-assistant sessions" not in ai and "core update rolling out" in ai
    # every site evaluated with nothing lost: then, and only then, 0 and "No page lost"
    for d in ("a.com", "b.com"):
        _write(dash / "data" / "geo" / f"{d}.json", {"updated": "2026-12-03",
                                                     "ai_visibility": {**FULL_AI, "losses": [], "losses_status": "evaluated"}})
    ai = _render(_build(dash), "2026-12-04T08:00:00Z", "ai")["views"]["ai"]["main"]
    assert "| 0 | Pages losing AI sessions" in ai and "No page lost AI-assistant sessions in the period." in ai


# ---------------- 9. geo: a GA4 history shorter than 28 days is not a 28-day count ----------------

def test_a_ga4_history_shorter_than_the_period_is_missing_not_measured(home):  # noqa: F811
    store.write_json(store.data("search", "example.com", "meta.json"), {})
    with_history(home, rows=[("2026-11-20", "chatgpt.com", "/a/", 40)], start="2026-11-10")
    facts = aivis.PageFacts(GEO_SITE, searchdata.load("example.com"), {})
    v = geo.ai_visibility(GEO_SITE, GEO_DAY, [], {}, facts, {"status": "missing"}, (False, ""))
    assert v["status"] == "missing" and v["sessions"] is None and v["period"] is None
    assert v["reason"] == "GA4 history covers 23 of the 28 days the period needs" and v["losses_status"] == "missing"
    ctx = Ctx(cfg=Config(sites=[GEO_SITE], owner="owner"), day=GEO_DAY, drafter=SimpleNamespace(available=False),
              log=lambda *a: None, deliver=False)
    doc = {"citation_evidence": {"status": "missing", "period": {"start": None, "end": None}, "pages": []},
           "answer_extraction": {"lead_measured": {"yes": 0, "no": 0, "partly": 0}},
           "original_evidence": {"known": 0, "checked": 0, "no_byline": 0, "listed_known": 0, "first_hand_unknown": 0},
           "query_fanout": {"pages": []}, "actions": [], "ai_visibility": v}
    line = next(x for x in geo._post(ctx, GEO_SITE, doc) if x.startswith("• AI visibility"))
    assert "AI-assistant sessions not measured (GA4 history covers 23 of the 28 days the period needs)" in line
    assert "in 28 days" not in line


# ---------------- 10. impact: a fix and the audit close of the same page count once ----------------

def test_a_fix_and_the_audit_close_or_crawl_edit_of_the_same_page_count_once(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = Site(domain="a.com")
    d = date(2026, 11, 20)
    store.write_json(store.data("fixes", "a.com.json"), [
        {"date": str(d), "url": f"{P}/a/", "fix": "answer_box", "result": "live", "detail": "answer box"}])
    store.save_actions([
        {"id": 1, "site": "a.com", "action": 'answer "q" in its own H2', "source": "seo:striking", "owner": "agent", "status": "done",
         "added": "2026-11-10", "done": str(d + timedelta(days=2)), "link": f"{P}/a/",
         "evidence": "x · done: audit 2026-11-22: no_direct_answer resolved on https://a.com/a/"},
        {"id": 2, "site": "a.com", "action": 'answer "r" in its own H2', "source": "seo:striking", "owner": "agent", "status": "done",
         "added": "2026-11-10", "done": str(d + timedelta(days=2)), "link": f"{P}/b/",
         "evidence": "x · done: audit 2026-11-22: no_direct_answer resolved on https://a.com/b/"}])
    ctx = Ctx(cfg=Config(sites=[site], owner="owner"), day=date(2026, 12, 4), drafter=SimpleNamespace(available=False),
              log=lambda *a: None, deliver=False)
    impact.run(ctx, site)
    changes = store.read_json(store.data("impact", "a.com.json"))["changes"]
    assert sorted((c["url"], c["type"]) for c in changes) == [(f"{P}/a/", "fix:answer_box"), (f"{P}/b/", "action:seo:striking")]
    # a crawl edit two days after a fixer change is the same change; one a week later is another
    fix = {"date": "2026-11-20", "url": f"{P}/c/", "type": "fix:seo_meta", "source": "fixer"}
    near = {"date": "2026-11-22", "url": f"{P}/c/", "type": "edit:title", "source": "crawl"}
    far = {"date": "2026-11-28", "url": f"{P}/c/", "type": "edit:title", "source": "crawl"}
    assert impact.dedupe([near, fix, far]) == [fix, far]
