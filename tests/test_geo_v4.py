"""Engine v4, GEO stream: AI visibility without any AI provider key (docs/engine-contracts.md B and D).

GA4 AI-referral history per property, the ai_visibility block, the lost AI landing page alert, the doctor's GA4
access problem and autopilot freshness, the docs pass's honest actions, the entity audit without canonical facts,
intros that skip product boxes, and the Bing AI Performance drop-in. No network: every API is a fake."""
from __future__ import annotations

import csv
import json
import shutil
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import aivis, bing_ai, searchdata, store
from aeo.config import Config, Site
from aeo.modules import Ctx, answerability, doctor, entity, geo, lost_citation
from aeo.page import parse
from aeo.score import PageContext, audit
from tests.test_geo import AUDIT, DAY, SITE, U, put, write_csv
from tests.test_geo import full as full  # noqa: F401  (fixture)
from tests.test_geo import home as home  # noqa: F401  (fixture)
from tests.test_searchdata_2026 import FakeGoogle, Resp, _ga4_row

HIST_FIELDS = searchdata.AI_HISTORY_FIELDS


def _rows(path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def gctx(owner="owner", engines=()) -> Ctx:
    cfg = Config(sites=[SITE], owner=owner)
    return Ctx(cfg=cfg, day=DAY, drafter=SimpleNamespace(available=False, json=lambda *a, **k: None),
               log=lambda *a: None, deliver=False)


# ---------------- GA4: every property, per-property status, an append-only history ----------------

def _ga4_handler(rows_by_prop: dict, status_by_prop: dict | None = None, seen: list | None = None):
    def handler(url, body):
        prop = url.split("/properties/")[1].split(":")[0]
        if (status_by_prop or {}).get(prop):
            return Resp(status=status_by_prop[prop])
        names = [d["name"] for d in body["dimensions"]]
        if names == ["date", "sessionSource", "landingPage", "sessionDefaultChannelGroup"]:
            if seen is not None:
                seen.append((prop, body["dateRanges"][0]["startDate"], body["dateRanges"][0]["endDate"]))
            start, end = body["dateRanges"][0]["startDate"], body["dateRanges"][0]["endDate"]
            got = [_ga4_row([d.replace("-", ""), src, landing, "AI Assistant"], [n, n, 0])
                   for d, src, landing, n in rows_by_prop.get(prop, []) if start <= d <= end]
            return Resp({"rows": got, "rowCount": len(got)})
        return Resp({"rows": [], "rowCount": 0})        # affiliate and revenue reports
    return handler


def test_pull_ga4_reads_every_property_records_a_403_and_bootstraps_63_days(home):
    site = Site(domain="example.com", ga4_properties=["409497113", "407291494"])
    seen = []
    rows = {"407291494": [("2026-10-01", "chatgpt.com", "/a/", 2), ("2026-11-20", "chatgpt.com", "/a/", 3)]}
    assert searchdata.pull_ga4(site, FakeGoogle(_ga4_handler(rows, {"409497113": 403}, seen)), DAY, log=lambda *a: None)
    meta = json.loads((searchdata.folder("example.com") / "meta.json").read_text(encoding="utf-8"))
    first, second = meta["ga4_properties"]["409497113"], meta["ga4_properties"]["407291494"]
    assert first["status"] == "no_access" and first["http"] == 403 and first["role"] == "unreadable" and "history" not in first
    assert second["status"] == "ok" and second["role"] == "stream"
    assert second["history"] == {"start": str(DAY - timedelta(days=63)), "end": str(DAY - timedelta(days=1))}
    assert seen == [("407291494", str(DAY - timedelta(days=63)), str(DAY - timedelta(days=1)))]   # the 403 is never re-asked here
    hist = _rows(searchdata.folder("example.com") / searchdata.AI_HISTORY)
    assert [(r["date"], r["property"], r["sessions"]) for r in hist] == [("2026-10-01", "407291494", "2"), ("2026-11-20", "407291494", "3")]
    window = _rows(searchdata.folder("example.com") / "ai_referrals.csv")
    assert [r["date"] for r in window] == ["2026-11-20"] and window[0]["property"] == "407291494"   # the 35-day file
    assert meta["ga4"]["property"] == "407291494" and meta["ga4"]["source"] == "api"


def test_the_next_pull_refetches_the_last_three_days_and_keeps_the_rest(home):
    site = Site(domain="example.com", ga4_properties=["1"])
    rows = {"1": [("2026-10-15", "chatgpt.com", "/old/", 4), ("2026-11-29", "chatgpt.com", "/a/", 1), ("2026-11-30", "perplexity", "/b/", 1)]}
    assert searchdata.pull_ga4(site, FakeGoogle(_ga4_handler(rows)), DAY, log=lambda *a: None)
    seen = []
    # GA4 now says: 11-29 grew (outside the re-fetched days: kept as stored), 11-30 vanished, 12-01 is new
    later = {"1": [("2026-11-29", "chatgpt.com", "/a/", 9), ("2026-12-01", "chatgpt.com", "/c/", 5)]}
    assert searchdata.pull_ga4(site, FakeGoogle(_ga4_handler(later, seen=seen)), DAY + timedelta(days=1), log=lambda *a: None)
    assert seen == [("1", "2026-11-30", "2026-12-03")]       # the last 3 covered days, and the new one
    hist = _rows(searchdata.folder("example.com") / searchdata.AI_HISTORY)
    assert [(r["date"], r["landing"], r["sessions"]) for r in hist] == [
        ("2026-10-15", "/old/", "4"), ("2026-11-29", "/a/", "1"), ("2026-12-01", "/c/", "5")]
    rows_, cov = searchdata.ai_stream("example.com")
    assert cov["start"] == str(DAY - timedelta(days=63)) and cov["end"] == "2026-12-03" and len(rows_) == 3


def test_two_readable_properties_are_never_added_unless_marked_separate(home):
    rows = {"1": [("2026-11-20", "chatgpt.com", "/a/", 3)], "2": [("2026-11-20", "chatgpt.com", "/a/", 7)]}
    site = Site(domain="example.com", ga4_properties=["1", "2"])
    searchdata.pull_ga4(site, FakeGoogle(_ga4_handler(rows)), DAY, log=lambda *a: None)
    meta = json.loads((searchdata.folder("example.com") / "meta.json").read_text(encoding="utf-8"))
    assert meta["ga4_properties"]["2"]["role"] == "reported" and searchdata.load("example.com").ai_sessions() == 3
    assert {r["property"] for r in _rows(searchdata.folder("example.com") / searchdata.AI_HISTORY)} == {"1", "2"}
    sep = Site(domain="example.com", ga4_properties=["1", "2"], ga4_streams="separate")
    searchdata.pull_ga4(sep, FakeGoogle(_ga4_handler(rows)), DAY, log=lambda *a: None)
    assert searchdata.load("example.com").ai_sessions() == 10
    assert searchdata.ai_stream("example.com")[1]["properties"] == ["1", "2"]
    with pytest.raises(ValueError):
        Site(domain="x.com", ga4_streams="sum")


# ---------------- ai_visibility (contract B) ----------------

HIST = [  # 63 days of history: 2026-10-01..2026-12-02
    ("2026-10-10", "chatgpt.com", "/best-trail-shoes/", 3),
    ("2026-10-25", "chatgpt.com", "/how-to-clean-shoes/", 3),
    ("2026-11-01", "chatgpt.com", "/guides/", 3),                 # 3 sessions: under the 4 a loss needs
    ("2026-11-10", "chatgpt.com", "/how-to-clean-shoes/", 2),     # then none since 11-19: a lost AI landing page
    ("2026-11-20", "chatgpt.com", "/best-trail-shoes/", 4),
    ("2026-11-25", "perplexity", "/best-trail-shoes/", 1),
    ("2026-11-26", "chatgpt.com", "(not set)", 2),
    ("2026-11-27", "claude.ai", "/trail-shoe-finder/", 1),
]


def with_history(home, rows=HIST, start="2026-10-01", end="2026-12-02"):
    s = home / "data" / "search" / "example.com"
    write_csv(s / searchdata.AI_HISTORY, HIST_FIELDS, [
        {"date": d, "property": "111", "source": src, "landing": landing, "channel": "AI Assistant", "sessions": n,
         "new_users": n, "key_events": 0} for d, src, landing, n in rows])
    meta = json.loads((s / "meta.json").read_text(encoding="utf-8"))
    meta.update(ga4_stream={"mode": "primary", "properties": ["111"]},
                ga4_properties={"111": {"status": "ok", "history": {"start": start, "end": end}}})
    (s / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    write_csv(s / "gsc_index.csv", ["url", "inspected", "verdict", "coverage"], [
        {"url": f"{U}/best-trail-shoes/", "inspected": "2026-11-27", "verdict": "NEUTRAL", "coverage": "Crawled - currently not indexed"},
        {"url": f"{U}/how-to-clean-shoes/", "inspected": "2026-11-28", "verdict": "PASS", "coverage": "Submitted and indexed"}])
    put(home, "crawl/example.com-rows.json", {
        f"{U}/best-trail-shoes/|GPTBot": {"status": 200, "shell": False}, f"{U}/best-trail-shoes/|Googlebot": {"status": 200, "shell": False},
        f"{U}/how-to-clean-shoes/|GPTBot": {"status": 200, "shell": False}, f"{U}/how-to-clean-shoes/|Googlebot": {"status": 200, "shell": False}})
    return home


def test_ai_visibility_follows_contract_b_with_the_prior_period_and_eligible_pages(full):
    with_history(full)
    res, doc = geo.run(geo_ctx := Ctx(cfg=SimpleNamespace(owner="owner", repository=""), day=DAY, drafter=None,
                                      log=lambda *a: None, deliver=False), SITE), None
    doc = json.loads((full / "data" / "geo" / "example.com.json").read_text(encoding="utf-8"))
    v = doc["ai_visibility"]
    assert set(v) >= {"status", "period", "prior", "sessions", "prior_sessions", "by_source", "pages", "eligible", "bing_ai",
                      "losses", "updated"}
    assert v["status"] == "measured" and v["sessions"] == 10 and v["prior_sessions"] == 9
    assert v["period"] == {"start": "2026-11-05", "end": "2026-12-02"} and v["prior"] == {"start": "2026-10-08", "end": "2026-11-04"}
    assert v["by_source"][0] == {"source": "chatgpt.com", "sessions": 8, "prior": 9}
    pages = {p["url"]: p for p in v["pages"]}
    best = pages[f"{U}/best-trail-shoes/"]
    assert best == {"url": f"{U}/best-trail-shoes/", "sessions": 5, "sources": ["chatgpt.com", "perplexity"],
                    "google_index": "not_indexed", "google_verdict": "Crawled - currently not indexed",
                    "bing_ai_citations": None, "answer_first": False, "crawlers_ok": True}
    assert pages[f"{U}/how-to-clean-shoes/"]["google_index"] == "indexed"
    assert pages[f"{U}/trail-shoe-finder/"]["google_index"] == "unknown" and pages[f"{U}/trail-shoe-finder/"]["crawlers_ok"] is None
    assert v["eligible"] == {"checked": 3, "eligible": 1,         # only how-to-clean-shoes: indexed, readable, answer-first
                             "index_and_crawl": 1, "answer_first": 1}   # v20 (C29.G): the two categories apart
    assert v["bing_ai"] == {"status": "missing", "period": None, "citations": None, "pages": [], "queries": []}
    assert v["losses_status"] == "evaluated" and [(x["url"], x["prior"], x["recent"]) for x in v["losses"]] == [
        (f"{U}/how-to-clean-shoes/", 5, 0)]
    assert "Google: Submitted and indexed (2026-11-28)" in v["losses"][0]["note"] and "GPTBot 200" in v["losses"][0]["note"]
    ix = [a for a in doc["actions"] if a["kind"] == "ai_index"]
    assert [(a["page"], a["metric"], a["value"]) for a in ix] == [(f"{U}/best-trail-shoes/", "ai_sessions", 5)]
    assert res["ai_visibility"]["status"] == "measured" and res["ai_visibility"]["eligible"]["eligible"] == 1


def test_ai_visibility_is_too_few_under_ten_sessions_and_missing_without_ga4(home):
    put(home, "search/example.com/meta.json", {})
    with_history(home, rows=[("2026-11-20", "chatgpt.com", "/a/", 3)], start="2026-11-01")
    rows, cov = searchdata.ai_stream("example.com")
    facts = aivis.PageFacts(SITE, searchdata.load("example.com"), {})
    v = geo.ai_visibility(SITE, DAY, [], {}, facts, {"status": "missing"}, (False, ""))
    assert v["status"] == "too_few" and v["sessions"] == 3 and v["prior"] is None and v["prior_sessions"] is None
    assert v["by_source"] == [{"source": "chatgpt.com", "sessions": 3, "prior": None}]
    assert v["losses"] == [] and v["losses_status"] == "not_evaluable"
    assert v["period"] == {"start": "2026-11-05", "end": "2026-12-02"}          # the full 28 days
    other = Site(domain="none.example")
    v = geo.ai_visibility(other, DAY, [], {}, aivis.PageFacts(other, searchdata.load("none.example"), {}), {"status": "missing"}, (False, ""))
    assert v["status"] == "missing" and v["sessions"] is None and v["period"] is None and v["losses_status"] == "missing"


def test_losses_are_held_while_an_update_holds_evaluation(full):
    with_history(full)
    facts = aivis.PageFacts(SITE)
    v = geo.ai_visibility(SITE, DAY, [], {}, facts, {"status": "missing"}, (True, "December 2026 core update rolling out"))
    assert v["losses"] == [] and v["losses_status"] == "held" and "core update" in v["losses_reason"]


# ---------------- lost AI landing pages (lost_citation, no engines needed) ----------------

def test_lost_ai_landing_page_is_raised_once_without_engines_with_the_join(full):
    with_history(full)
    out = lost_citation.run(gctx(), SITE)
    assert out["skipped"] == "no engines" and out["ai_raised"] == 1 and out["ai_losses"] == 1
    assert out["ai_referrals"].startswith("AI referrals 10 in 28 days vs 9 the 28 before")
    lines = out["post"]["lines"]
    assert lines[0] == "Do next" and lines[1].startswith("1. owner: check /how-to-clean-shoes/ still answers") and len(lines) <= 12
    acts = [a for a in store.actions() if a["source"] == "lost-citation alert"]
    assert len(acts) == 1 and acts[0]["key"] == "ai landing loss example.com/how-to-clean-shoes 2026-11-10"
    assert "5 AI-assistant sessions" in acts[0]["evidence"] and "last edit: 2026-11-01" in acts[0]["evidence"]
    rows = store.actions()
    rows[-1]["status"] = "done"
    store.save_actions(rows)
    again = lost_citation.run(gctx(), SITE)                       # closed by the owner: not raised again
    assert again["ai_raised"] == 0 and "post" not in again


def test_small_numbers_raise_nothing_and_an_update_hold_judges_nothing(full):
    with_history(full, rows=[r for r in HIST if r[2] != "/how-to-clean-shoes/"] + [("2026-11-10", "chatgpt.com", "/how-to-clean-shoes/", 3)])
    out = lost_citation.run(gctx(), SITE)
    assert out["ai_raised"] == 0 and out["ai_losses"] == 0 and "too few" not in out["ai_referrals"]
    with_history(full)
    put(full, "google/updates.json", {"updates": [{"id": "u1", "name": "December 2026 core update", "kind": "core",
                                                   "state": "rolling_out", "start": "2026-12-01", "end": None}]})
    out = lost_citation.run(gctx(), SITE)
    assert out["ai_raised"] == 0 and out["ai_losses"] is None and "not judged" in out["ai_referrals"]


# ---------------- doctor: GA4 access and the autopilot's freshness (contract D) ----------------

def test_doctor_raises_a_ga4_403_for_the_owner_and_reports_autopilot_freshness(home):
    put(home, "search/example.com/meta.json", {"ga4": {"source": "api", "end": "2026-12-02"}, "ga4_properties": {
        "409497113": {"status": "no_access", "http": 403, "checked": "2026-12-03", "role": "unreadable"},
        "407291494": {"status": "ok", "http": 200, "checked": "2026-12-03", "role": "stream"}}})
    for name in ("2026-11-29-morning", "2026-11-30-afternoon", "2026-12-02-morning-site-example.com", "2026-12-02-pull"):
        put(home, f"runs/{name}.json", {"day": name[:10]})
    doctor.run(Config(sites=[SITE], owner="owner"), [SITE], DAY, log=lambda *a: None)
    rep = store.read_json(store.data("connections.json"))
    ga = [p for p in rep["problems"] if p["kind"] == "ga4_access"]
    assert len(ga) == 1 and ga[0]["text"].startswith("GA4 409497113: 403, no access") and ga[0]["owner"] == "owner"
    assert rep["freshness"]["autopilot"] == {"status": "stale", "end": "2026-11-30", "age_days": 3, "cadence_days": 1, "stale": True,
                                             "last_morning": "2026-11-29", "last_afternoon": "2026-11-30"}
    assert any(p["kind"] == "autopilot" and "2026-11-29" in p["text"] for p in rep["problems"])
    put(home, "runs/2026-12-03-morning.json", {"day": "2026-12-03"})
    doctor.run(Config(sites=[SITE], owner="owner"), [SITE], DAY + timedelta(days=1), log=lambda *a: None)
    auto = store.read_json(store.data("connections.json"))["freshness"]["autopilot"]
    assert auto["status"] == "ok" and auto["stale"] is False and auto["last_morning"] == "2026-12-03"


# ---------------- docs pass: real questions, briefs without a key, honest "not measured" ----------------

def test_docs_pass_raises_a_brief_only_for_articles_that_miss_a_measured_question(full, monkeypatch):
    monkeypatch.setattr(answerability, "fetch_as", lambda *a, **k: SimpleNamespace(status=0, is_html=False, text="", headers={}))
    shutil.rmtree(full / "data" / "answers")                  # no tracked answers: citations are not measured, not 0
    out = answerability.run(gctx(), SITE)
    acts = [a for a in store.actions() if a["source"] == "docs pass"]
    assert out["actions"] == 1 and len(acts) == 1
    a = acts[0]
    assert a["action"] == f'add a 40-60 word answer to "best trail running shoes" in the first paragraph of {U}/best-trail-shoes/'
    assert a["owner"] == "owner" and a["key"] == "docs pass example.com/best-trail-shoes" and a["impact"] == 10.0
    assert a["evidence"].startswith('GSC 28d: 400 impr at pos 6.0 for "best trail running shoes"') and "first 60 words" in a["evidence"]
    section = store.get_section("example.com", f"Answerability {DAY:%Y-%m}")
    assert "not measured" in section and "drafted answer" not in section and "site:" not in section
    assert "add a 40-60 word answer in the first paragraph" in section
    assert "cited: not measured" in " ".join(out["post"]["lines"]) and "drafted" not in " ".join(out["post"]["lines"])


def test_wrong_docs_pass_rows_are_closed_once_with_the_reason(full):
    old = lambda i, url, q, key=None: {"id": i, "site": "example.com", "action": f'replace the intro on {url} with the drafted answer to "{q}"',
                                       "source": "docs pass", "owner": "unassigned", "status": "open", "added": "2026-12-01", "done": "",
                                       "link": url, "evidence": "", "impact": 40, "key": key or f"old {i}"}
    put(full, "actions.json", [old(1, f"{U}/how-to-clean-shoes/", "How to Clean Running Shoes"),
                               old(2, f"{U}/best-trail-shoes/", "site:example.com"),
                               old(3, f"{U}/best-trail-shoes/", "best trail running shoes"),
                               old(4, f"{U}/best-trail-shoes/", "best trail running shoes", key="docs pass example.com/best-trail-shoes")])
    assert answerability.retire_wrong(gctx(), SITE) == 3
    rows = {r["id"]: r for r in store.actions()}
    assert rows[1]["status"] == "done" and rows[1]["evidence"].endswith("page already answers directly")
    assert "pseudo-question" in rows[2]["evidence"] and "no draft exists" in rows[3]["evidence"]
    assert rows[4]["status"] == "open"                         # raised under the new rules
    rows[4]["status"] = "open"
    put(full, "actions.json", list(rows.values()) + [old(5, f"{U}/best-trail-shoes/", "site:example.com")])
    assert answerability.retire_wrong(gctx(), SITE) == 0       # once per site
    assert store.read_json(store.data("answerability", "example.com.json"))["last_pass"] == "2026-12-01"   # the pass's state untouched


# ---------------- entity audit without canonical facts ----------------

HOME_HTML = ('<html><head><title>ExampleGear</title><script type="application/ld+json">{"@context": "https://schema.org", '
             '"@type": "Organization", "name": "Example Gear", "sameAs": ["https://social.example/eg", "not a url"]}</script>'
             '</head><body><main><h1>ExampleGear</h1><p>Gear reviews.</p><a href="https://example.com/about/">About</a></main></body></html>')
PROFILE_HTML = '<html><head><title>EG on Social</title></head><body><p>Our site: <a href="https://example.com/">example.com</a></p></body></html>'


def test_entity_without_an_entity_block_reads_same_as_and_asks_once_for_the_facts(home, monkeypatch):
    pages = {"https://example.com/": HOME_HTML, "https://example.com/about/": HOME_HTML, "https://social.example/eg": PROFILE_HTML}
    monkeypatch.setattr(entity, "fetch", lambda url, **kw: SimpleNamespace(
        status=200 if url in pages else 404, text=pages.get(url, ""), is_html=url in pages, headers={}, final_url=url, error=""))
    put(home, "actions.json", [{"id": 1, "site": "example.com", "action": 'set name on homepage schema to "ExampleGear"',
                                "source": "entity audit", "owner": "Eng", "status": "open", "added": "2026-11-27", "done": "",
                                "link": f"{U}/", "evidence": "", "impact": 15, "key": "k1"}])
    out = entity.run(gctx(), SITE)
    saved = store.read_json(store.data("entity", "example.com.json"))
    assert saved["conflicts"] == [] and saved["canonical_missing"] is True and saved["same_as"] == ["https://social.example/eg"]
    assert saved["profiles_linking_back"] == ["https://social.example/eg"]
    rows = store.actions()
    assert rows[0]["status"] == "done" and "not canonical facts" in rows[0]["evidence"]
    asks = [r for r in rows if r["status"] == "open"]
    assert [(r["action"], r["owner"]) for r in asks] == [(entity.CANON_MISSING, "owner")]
    assert out["post"]["lines"][:2] == ["Do next", f"1. owner: {entity.CANON_MISSING}"]
    again = entity.run(gctx(), SITE)
    assert "post" not in again and len([r for r in store.actions() if r["status"] == "open"]) == 1


# ---------------- intros skip product boxes and disclosures ----------------

BOXED = ('<html><head><title>How often to water a snake plant</title><script type="application/ld+json">'
         '{"@type": "Article", "headline": "x", "datePublished": "2026-01-01"}</script></head><body><main>'
         '<h1>How often to water a snake plant</h1><!-- HERMES-SURGERY marker -->'
         '<div class="quick-picks"><p>Quick picks</p><p>As an Amazon Associate, we earn from qualifying purchases.</p>'
         '<a href="https://www.amazon.com/dp/B01?tag=xx-20" rel="sponsored">Moisture meter</a> Check price</div>'
         '<p><em>As an Amazon Associate I earn from qualifying purchases.</em></p>'
         '<p>Water a snake plant every 2 to 3 weeks, when the soil is dry all the way down; in winter, once a month is enough.</p>'
         + "<p>More detail about light and soil follows here for readers who want it.</p>" * 40 + "</main></body></html>")


def test_intro_skips_product_boxes_disclosures_and_comments_and_flags_the_box():
    p = parse("https://example.com/snake/", BOXED)
    assert p.intro.startswith("Water a snake plant every 2 to 3 weeks") and p.box_before_answer
    assert "Amazon" not in p.intro and "HERMES" not in p.intro
    codes = audit(p, PageContext(site=SITE, question="how often to water a snake plant")).codes()
    assert "answer_below_product_box" in codes and "no_direct_answer" not in codes
    plain = parse("https://example.com/snake/", BOXED.replace('<div class="quick-picks">', "<div>").replace(
        '<a href="https://www.amazon.com/dp/B01?tag=xx-20" rel="sponsored">Moisture meter</a> Check price', ""))
    assert not plain.box_before_answer


def test_an_h1_outside_the_main_content_starts_the_intro_at_its_top():
    html = ("<html><body><header><h1>Snake plant care</h1></header><article><p>Water it every 2 to 3 weeks.</p>"
            + "<p>Background on the plant.</p>" * 30 + "</article></body></html>")
    assert parse("https://example.com/s/", html).intro.startswith("Water it every 2 to 3 weeks.")


# ---------------- geo: leads that are notes or boxes ----------------

def test_a_lead_holding_an_internal_note_or_a_box_is_one_owner_edit(full):
    rows = json.loads((full / "data" / "audit" / "example.com.json").read_text(encoding="utf-8"))
    rows["example.com/how-to-clean-shoes"]["intro"] = ("2026 canonical cleaning guide: this page now serves as the main hub. "
                                                       "Older URLs should point here. Clean running shoes by hand with mild soap.")
    rows["example.com/best-trail-shoes"]["intro"] = "Quick picks Helpful picks for trail running As an Amazon Associate, we earn."
    put(full, "audit/example.com.json", rows)
    geo.run(Ctx(cfg=SimpleNamespace(owner="owner", repository=""), day=DAY, drafter=None, log=lambda *a: None, deliver=False), SITE)
    doc = json.loads((full / "data" / "geo" / "example.com.json").read_text(encoding="utf-8"))
    assert doc["answer_extraction"]["lead_issues"] == {"internal_note": 1, "box_first": 1}
    acts = {a["page"]: a for a in doc["actions"] if a["kind"] == "answer_extraction"}
    note = acts[f"{U}/how-to-clean-shoes/"]
    assert note["owner"] == "owner" and note["action"].startswith('remove the note "2026 canonical cleaning guide: this page now serves')
    box = acts[f"{U}/best-trail-shoes/"]
    assert box["action"].startswith('start /best-trail-shoes/ with its answer to "best trail running shoes"')
    assert geo.lead_answers_first("example.com/best-trail-shoes", rows["example.com/best-trail-shoes"], {}) is False


# ---------------- Bing AI Performance: the owner's CSV exports ----------------

def test_bing_ai_exports_are_read_header_tolerantly_and_joined_to_the_fanout(full):
    folder = full / "data" / "bing" / "ai-performance" / "example.com"
    folder.mkdir(parents=True)
    (folder / "citations.csv").write_text("Date,Citations\n2026-11-30,4\n2026-12-01,6\n", encoding="utf-8")
    (folder / "queries.csv").write_text("﻿Grounding Query,Total Citations,Mystery Column\n"
                                        "Best Trail Running Shoes,7,x\nwhat is gore-tex,2,y\n", encoding="utf-8")
    (folder / "pages.csv").write_text('Page URL,Citations\n"https://example.com/best-trail-shoes/","1,203"\n', encoding="utf-8")
    (folder / "odd.csv").write_text("Something,Else\n1,2\n", encoding="utf-8")
    b = bing_ai.load("example.com")
    assert b["status"] == "measured" and b["citations"] == 10 and b["period"] == {"start": "2026-11-30", "end": "2026-12-01"}
    assert b["queries"][0] == {"query": "best trail running shoes", "citations": 7} and b["pages"][0]["citations"] == 1203
    assert "Mystery Column" in b["unknown_columns"]
    assert any(f["file"] == "odd.csv" and "no citations column" in f["missing"] for f in b["files"])
    geo.run(Ctx(cfg=SimpleNamespace(owner="owner", repository=""), day=DAY, drafter=None, log=lambda *a: None, deliver=False), SITE)
    doc = json.loads((full / "data" / "geo" / "example.com.json").read_text(encoding="utf-8"))
    g = doc["query_fanout"]["bing_grounding"]
    assert g["queries"][0] == {"query": "best trail running shoes", "citations": 7, "page": f"{U}/best-trail-shoes/"}
    assert g["queries"][1]["page"] is None and g["matched"] == 1
    assert doc["ai_visibility"]["bing_ai"]["citations"] == 10
    assert {p["url"]: p["bing_ai_citations"] for p in doc["ai_visibility"]["pages"]}[f"{U}/best-trail-shoes/"] == 1203
    assert doc["sources"]["bing_ai"]["status"] == "ok"


def test_no_bing_export_folder_is_missing_not_zero(home):
    b = bing_ai.load("example.com")
    assert b["status"] == "missing" and b["citations"] is None and "no API" in b["reason"]


def test_an_empty_copied_ai_referral_file_is_not_measured_rather_than_zero(home):
    s = home / "data" / "search" / "example.com"
    write_csv(s / "ai_referrals.csv", searchdata.AI_REFERRAL_FIELDS, [])
    (s / "meta.json").write_text(json.dumps({"ga4": {"source": "github:sibling/repo", "start": "2026-11-03", "end": "2026-11-30"}}),
                                 encoding="utf-8")
    out = lost_citation.run(gctx(), SITE)
    assert out["ai_referrals"].startswith("AI referrals n/a") and out["ai_raised"] == 0 and "None" not in out["ai_referrals"]
