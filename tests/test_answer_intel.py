"""AI-answer intelligence: per-answer mentioned / cited / recommended / position, the engines' own searches (fan-out)
from each provider's response shape, country passed to engines that take a location, share of voice over discovery
questions only, fan-out gaps, open questions, brand-answer accuracy, the API-observation labels and the dashboard.
No network: provider responses are mocked JSON in the shapes engines.py parses (a real request fails the test)."""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from aeo import answer_text, engines, llm, site as dash, store
from aeo.config import Config, Engine, Site
from aeo.engines import Answer, OBSERVATION
from aeo.modules import Ctx, answer_intel, answers, panel, weekly
from aeo.modules.panel import save_registry

DAY = date(2026, 12, 9)
KEYS = ("OPENAI_API_KEY", "PERPLEXITY_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")
SITE = Site(domain="outdoormisting.com", name="OutdoorMisting", topics=["patio misting", "misting fans"],
            competitors=["coolmist.com", "Fogco"])
CANON_SITE = Site(domain="outdoormisting.com", name="OutdoorMisting", topics=["patio misting"],
                  entity={"founder": "Jane Doe", "founding_year": 2015, "category": "outdoor misting systems",
                          "hq": "Austin, Texas", "legal_entity": "Mist Media LLC"})
CHATGPT = Engine("chatgpt", "openai", "gpt-test")
GEMINI = Engine("gemini", "gemini", "gemini-test")
CLAUDE = Engine("claude", "anthropic", "claude-test")
PPLX = Engine("perplexity", "perplexity", "fast")
NODE = shutil.which("node")
HARNESS = Path(__file__).with_name("dashboard_harness.cjs")


def _no_network(*a, **kw):
    raise AssertionError("network call in a test")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    for name in ("request", "get", "post"):
        monkeypatch.setattr(requests, name, _no_network)
    monkeypatch.setattr(engines, "_sleep", lambda s: None)
    return tmp_path


def _post(monkeypatch, body):
    seen = []

    def fake(url, headers, payload):
        seen.append({"url": url, "body": payload})
        return body
    monkeypatch.setattr(engines, "_post", fake)
    return seen


# ---------------- provider shapes: searches, spans, location ----------------

OPENAI_RESPONSE = {"output": [
    {"type": "web_search_call", "status": "completed",
     "action": {"type": "search", "query": "best patio misting system 2026", "queries": ["best patio misting system 2026", "misting fan vs mister"],
                "sources": [{"type": "url", "url": "https://outdoormisting.com/guide/"}, {"type": "url", "url": "https://coolmist.com/a"}]}},
    {"type": "web_search_call", "status": "completed", "action": {"type": "open_page", "url": "https://coolmist.com/a"}},
    {"type": "message", "content": [{"type": "output_text", "text": "  Patio misting works best with a pump [cite].", "annotations": [
        {"type": "url_citation", "url": "https://outdoormisting.com/guide/", "title": "Guide", "start_index": 2, "end_index": 46}]}]},
]}


def test_openai_searches_spans_and_user_location(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    seen = _post(monkeypatch, OPENAI_RESPONSE)
    out = engines.ask_openai("q?", "gpt-test", country="GR")
    assert out["searches"] == ["best patio misting system 2026", "misting fan vs mister"]   # open_page runs no search
    assert out["citations"][0]["spans"] == [[0, 44]]                     # moved with the stripped leading spaces
    assert out["text"][0:44].startswith("Patio misting")
    assert seen[0]["body"]["tools"] == [{"type": "web_search", "user_location": {"type": "approximate", "country": "GR"}}]
    engines.ask_openai("q?", "gpt-test")
    assert seen[1]["body"]["tools"] == [{"type": "web_search"}]          # no country: no location


GEMINI_RESPONSE = {"candidates": [{"content": {"parts": [{"text": "Misting fans cool patios. OutdoorMisting reviews pumps."}]},
    "groundingMetadata": {"webSearchQueries": ["misting fan patio", "misting fan patio", "high pressure misting pump"],
                          "groundingChunks": [{"web": {"uri": "https://outdoormisting.com/pumps/", "title": "outdoormisting.com"}},
                                              {"web": {"uri": "https://reddit.com/r/x/comments/1", "title": "reddit.com"}}],
                          "groundingSupports": [{"segment": {"startIndex": 26, "endIndex": 55, "text": "OutdoorMisting reviews pumps."},
                                                 "groundingChunkIndices": [0]}]}}]}


def test_gemini_web_search_queries_and_segment_spans(home, monkeypatch):
    seen = _post(monkeypatch, GEMINI_RESPONSE)
    out = engines.ask_gemini("q?", "gemini-test")
    assert out["searches"] == ["misting fan patio", "high pressure misting pump"]
    assert [c["url"] for c in out["citations"]] == ["https://outdoormisting.com/pumps/"]
    assert out["citations"][0]["spans"] == [[26, 55]]
    assert "user_location" not in json.dumps(seen[0]["body"])


def _claude_client(monkeypatch, blocks):
    calls = []

    def create(**kw):
        calls.append(kw)
        return SimpleNamespace(content=blocks, stop_reason="end_turn")
    monkeypatch.setattr(llm, "client", lambda: SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create))))
    return calls


def test_claude_server_tool_use_queries_spans_and_location(home, monkeypatch):
    cite = SimpleNamespace(url="https://outdoormisting.com/a/", title="A")
    blocks = [SimpleNamespace(type="server_tool_use", name="web_search", input={"query": "outdoormisting reviews"}),
              SimpleNamespace(type="web_search_tool_result", content=[SimpleNamespace(url="https://outdoormisting.com/a/", title="A")]),
              SimpleNamespace(type="text", text="Intro. ", citations=None),
              SimpleNamespace(type="text", text="OutdoorMisting sizes pumps.", citations=[cite]),
              SimpleNamespace(type="server_tool_use", name="web_search", input={"query": "outdoormisting reviews"})]
    calls = _claude_client(monkeypatch, blocks)
    out = llm.ask_with_search("q?", "claude-test", "low", country="US")
    assert out["searches"] == ["outdoormisting reviews"]
    assert out["citations"] == [{"url": "https://outdoormisting.com/a/", "title": "A", "spans": [[7, 34]]}]
    assert out["text"][7:34] == "OutdoorMisting sizes pumps."
    assert calls[0]["tools"][0]["user_location"] == {"type": "approximate", "country": "US"}
    calls.clear()
    llm.ask_with_search("q?", "claude-test")
    assert "user_location" not in calls[0]["tools"][0]


def test_perplexity_agent_markers_and_searches_only_when_reported(home, monkeypatch):
    monkeypatch.setenv("PERPLEXITY_API_KEY", "k")
    body = {"output": [{"type": "search_results", "results": [{"id": 1, "url": "https://quora.com/q1"}, {"id": 2, "url": "https://outdoormisting.com/p/"}]},
                       {"type": "message", "content": [{"type": "output_text", "text": "Use a 1000 psi pump [2]. Forums agree [1]."}]}]}
    _post(monkeypatch, body)
    out = engines.ask_perplexity("q?", "fast")
    assert out["searches"] is None                                   # the documented shape carries no queries
    assert [c["url"] for c in out["citations"]] == ["https://quora.com/q1", "https://outdoormisting.com/p/"]
    own = out["citations"][1]
    assert out["text"][own["spans"][0][0]:own["spans"][0][1]] == "[2]"
    body["output"][0]["queries"] = ["misting pump psi"]
    _post(monkeypatch, body)
    assert engines.ask_perplexity("q?", "fast")["searches"] == ["misting pump psi"]


def test_perplexity_sonar_fallback_reports_no_searches(home, monkeypatch):
    monkeypatch.setenv("PERPLEXITY_API_KEY", "k")
    def fake(url, headers, payload):
        if url.endswith("/v1/agent"):
            raise engines.ProviderError("bad_request", "HTTP 400: no", 400)
        return {"choices": [{"message": {"content": "Answer [1]."}}], "search_results": [{"url": "https://a.com/x", "title": "x"}]}
    monkeypatch.setattr(engines, "_post", fake)
    out = engines.ask_perplexity("q?", "fast")
    assert out["searches"] is None and out["citations"][0]["spans"] == [[7, 10]]


@pytest.mark.parametrize("engine,location", [(CHATGPT, "applied"), (GEMINI, "ignored"), (PPLX, "ignored")])
def test_ask_records_country_location_and_the_api_route(home, monkeypatch, engine, location):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("PERPLEXITY_API_KEY", "k")
    seen = _post(monkeypatch, OPENAI_RESPONSE if engine.provider in ("openai", "perplexity") else GEMINI_RESPONSE)
    a = engines.ask(engine, "q?", "s", "q1", "buyer", country="gr")
    assert a.country == "GR" and a.location == location and a.via == engines.VIA[engine.provider]
    assert ("user_location" in json.dumps(seen[0]["body"])) == (location == "applied")
    assert isinstance(a.searches, list) or engine.provider == "perplexity"
    b = engines.ask(engine, "q?", "s", "q1", "buyer", country="Greece")       # not an ISO code: asked without one
    assert b.country == "" and b.location == ""


# ---------------- what one answer says about the site ----------------

LIST_ANSWER = """Here are good places for patio misting advice:

1. **Reddit r/HomeImprovement** - real user threads
2. **OutdoorMisting.com** – detailed sizing guides ([outdoormisting.com](https://outdoormisting.com/guide/?utm_source=openai))
3. **Fogco** – a misting manufacturer
   - a sub point that is not an item
4. [Gardeners Path](https://gardenerspath.com/x) - tips
"""


def test_list_rank_position_and_put_forward():
    a = {"text": LIST_ANSWER, "citations": [{"url": "https://coolmist.com/a"}, {"url": "https://coolmist.com/a?utm_source=x"},
                                            {"url": "https://outdoormisting.com/guide/?utm_source=openai"}]}
    out = answers.enrich(a, SITE, ["coolmist.com", "fogco"])
    assert out["mentioned"] and out["named"] and out["cited"] and out["recommended"] and out["recommended_by"] == "list"
    assert out["position"] == {"rank": 2, "of": 4, "citation": 2, "citations": 2}     # utm copies are one URL
    assert out["cited_urls"] == ["https://outdoormisting.com/guide/?utm_source=openai"]
    kinds = [(p["host"], p["kind"]) for p in out["put_forward"]]
    assert kinds == [("reddit.com", "reddit"), ("outdoormisting.com", "own"), ("", "competitor"), ("gardenerspath.com", "other")]


@pytest.mark.parametrize("text,recommended", [
    ("For sizing, I recommend OutdoorMisting and its pump charts.", True),
    ("OutdoorMisting.com is one of the best resources for patio misting.", True),
    ("Resources such as Wirecutter and OutdoorMisting compare fans.", True),
    ("OutdoorMisting is highly recommended by installers.", True),
    ("OutdoorMisting is a blog about misting.", False),                       # named, not put forward
    ("According to OutdoorMisting, pumps need filters.", False),
    ("I would not recommend OutdoorMisting for repairs.", False),              # negation
    ("OutdoorMisting is the best option, but its guides are outdated.", False),
    ("Misting fans cool patios.", False),
])
def test_sentence_recommendation_rule(text, recommended):
    out = answers.enrich({"text": text, "citations": []}, SITE, [])
    assert out["recommended"] is recommended
    assert out["recommended_by"] == ("sentence" if recommended else "")
    assert out["position"]["rank"] is None


def test_a_failed_answer_is_neither_mentioned_nor_recommended():
    out = answers.enrich({"text": "", "error": "HTTP 500", "citations": []}, SITE, [])
    assert out["mentioned"] is False and out["recommended"] is False and out["position"]["of"] == 0


CANON = {"name": "OutdoorMisting", "founder": "Jane Doe", "founding_year": "2015", "category": "outdoor misting systems",
         "hq": "Austin, Texas", "legal_entity": "Mist Media LLC"}


def _contra(text, canon=CANON, site=CANON_SITE):
    return {c["field"]: c["said"] for c in answer_text.contradictions({"text": text}, site, canon, answers.brand_pattern(site))}


def test_clear_contradictions_of_recorded_facts_are_flagged():
    got = _contra("OutdoorMisting is a website about indoor houseplant propagation and succulents. It was founded in 2012 "
                  "by John Smith and is headquartered in Denver, Colorado. OutdoorMisting is owned by Acme Holdings.")
    assert got == {"category": "website about indoor houseplant propagation and succulents", "founding_year": "2012",
                   "founder": "John Smith", "hq": "Denver, Colorado", "owner": "Acme Holdings"}


@pytest.mark.parametrize("text", [
    "OutdoorMisting is a website about patio misting systems. It was founded in 2015 by Jane Doe in Austin.",
    "OutdoorMisting was founded by J. Doe and is based in Austin, TX. It is owned by Mist Media.",
    "I could not find who founded OutdoorMisting; it may have been started in 2010.",       # hedged: states nothing
    "Unlike OutdoorMisting, CoolMist was founded in 2010 by Bob Lee.",                       # about another entity
    "Misting systems were invented in 1960 by Bob Lee.",                                     # not about the brand
    "OutdoorMisting, also known as Outdoor Misting Guide, reviews pumps.",                   # holds the brand name
])
def test_agreeing_hedged_or_unrelated_statements_are_not_flagged(text):
    assert _contra(text) == {}


def test_only_recorded_facts_are_compared():
    text = "OutdoorMisting was founded in 2012 by John Smith and is a site about indoor houseplant propagation tips."
    assert _contra(text, canon={"name": "OutdoorMisting"}) == {}
    assert set(_contra(text, canon={"name": "OutdoorMisting", "founding_year": "2015"})) == {"founding_year"}
    assert _contra("OutdoorMisting is also known as CoolBreeze Systems.", canon={"name": "OutdoorMisting"}) == {"name": "CoolBreeze Systems"}


def test_claim_sources_prefer_the_span_then_inline_links_then_markers():
    text = "OutdoorMisting was founded in 2012. Other text ([src](https://b.com/x)). Third [2]."
    a = {"text": text, "citations": [{"url": "https://a.com/about", "spans": [[0, 35]]}, {"url": "https://c.com/z"}]}
    sents = answer_text.sentences(text)
    assert answer_text.claim_sources(a, sents[0][0], sents[0][1]) == {"urls": ["https://a.com/about"], "basis": "span"}
    assert answer_text.claim_sources(a, sents[1][0], sents[1][1]) == {"urls": ["https://b.com/x"], "basis": "inline"}
    assert answer_text.claim_sources(a, sents[2][0], sents[2][1]) == {"urls": ["https://c.com/z"], "basis": "marker"}
    assert answer_text.claim_sources({"text": text, "citations": []}, 0, 5)["basis"] == "none"


def test_platform_kinds():
    k = lambda h, url="": answer_text.platform(h, SITE, ["coolmist.com"], url)
    assert [k("outdoormisting.com"), k("shop.coolmist.com"), k("old.reddit.com"), k("youtu.be"), k("forums.example.com"),
            k("trustpilot.com"), k("x.org", "https://x.org/reviews/fans"), k("amazon.co.uk"), k("en.wikipedia.org"), k("blog.example.com")] == \
        ["own", "competitor", "reddit", "youtube", "forum", "review/directory", "review/directory", "marketplace", "reference", "other"]


# ---------------- the tracker stores the new fields and passes the country ----------------

def _cfg(engines_=(CHATGPT, GEMINI)):
    return Config(sites=[SITE], engines=list(engines_), daily_answer_budget=50, questions_per_site=4, raw={"answers": {}})


def _ctx(cfg, day=DAY, logs=None):
    return Ctx(cfg=cfg, day=day, drafter=SimpleNamespace(available=False), log=(logs.append if logs is not None else (lambda *a: None)),
               deliver=False)


def test_tracker_stores_fields_and_asks_a_country_question_as_its_own_call(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    save_registry(SITE, {"site": SITE.domain, "created": "2026-10-01", "proposals": [], "run_notes": [], "changes": [], "questions": [
        {"id": "q1", "text": "best patio misting kit?", "monitor": "buyer", "added": "2026-10-01", "source": "t"},
        {"id": "q2", "text": "best patio misting kit?", "monitor": "buyer", "added": "2026-10-01", "source": "t", "country": "gr"}]})
    calls = []

    def fake(engine, question, site="", qid="", monitor="", **kw):
        calls.append((engine.name, qid, kw))
        c = kw.get("country", "")
        return Answer(site=site, engine=engine.name, model=engine.model, qid=qid, question=question, monitor=monitor,
                      created=f"{DAY}T05:00:00+00:00", fetched=f"{DAY}T05:00:00+00:00", text=LIST_ANSWER,
                      citations=[{"url": "https://outdoormisting.com/guide/"}], searches=["patio misting kit"], country=c,
                      location=("applied" if engine.provider == "openai" else "ignored") if c else "", via=engines.VIA[engine.provider])
    monkeypatch.setattr(answers, "ask", fake)
    monkeypatch.setattr(answers, "probe", lambda e: {"result": "ok", "status": 200, "message": "", "method": "m", "at": "t", "ms": 1})
    out = answers.run(_ctx(_cfg()), [SITE])
    assert len(calls) == 4                                                      # same words, another country: not a copy
    assert {c[2].get("country") for c in calls if c[1] == "q2"} == {"GR"} and all(not c[2] for c in calls if c[1] == "q1")
    assert out["observation"] == OBSERVATION and out["sites"][SITE.domain]["recommended"] == 4
    rows = store.read_jsonl(store.data("answers", SITE.domain, f"{DAY}.jsonl"))
    r = next(x for x in rows if x["qid"] == "q2" and x["engine"] == "gemini")
    assert r["country"] == "GR" and r["location"] == "ignored" and r["searches"] == ["patio misting kit"]
    assert r["mentioned"] and r["recommended"] and r["position"]["rank"] == 2 and r["via"].startswith("Gemini API")


# ---------------- answer_intel ----------------

def _row(engine, qid, question, monitor, text, cites, day=DAY, searches=None, **extra):
    a = {"site": SITE.domain, "engine": engine, "model": "m", "qid": qid, "question": question, "monitor": monitor,
         "created": f"{day}T05:00:00+00:00", "fetched": f"{day}T05:00:00+00:00", "text": text, "error": "",
         "citations": [{"url": u, "title": ""} for u in cites], "sources": [], "searches": searches, **extra}
    return a


def _write_rows(site, rows):
    by_day = {}
    for r in rows:
        by_day.setdefault(r["created"][:10], []).append(answers.enrich(dict(r), site, answers.competitor_names(site)))
    for d, rs in by_day.items():
        store.append_jsonl(store.data("answers", site.domain, f"{d}.jsonl"), rs)


FORUMS_ONLY = "Try these:\n\n1. **Reddit** - r/patio threads\n2. **Quora** - answers from owners\n"
NO_SITE = "Use a 1000 psi pump, brass nozzles and a filter. Mist lines go 8-10 feet up."
COMPETITOR = "Options:\n\n- **coolmist.com** – kits\n- **Reddit** – threads\n"


def _fixture(site=SITE):
    y = DAY - timedelta(days=1)
    rows = [
        _row("chatgpt", "q1", "What is OutdoorMisting?", "brand", "OutdoorMisting is a blog about misting.", ["https://brandonly.com/a", "https://brandonly.com/b"]),
        _row("chatgpt", "q2", "best patio misting kit", "buyer", LIST_ANSWER, ["https://outdoormisting.com/guide/", "https://coolmist.com/a"],
             searches=["misting nozzle clogging fix", "misting kit reviews"]),
        _row("gemini", "q2", "best patio misting kit", "buyer", NO_SITE, ["https://reddit.com/r/patio/comments/1", "https://coolmist.com/b"],
             searches=["Misting nozzles clogging  fix"]),
        _row("chatgpt", "q3", "how high should misting line be", "category", FORUMS_ONLY, ["https://reddit.com/r/x/comments/2"],
             searches=["misting line height feet"]),
        _row("gemini", "q3", "how high should misting line be", "category", NO_SITE, ["https://quora.com/q"], day=y,
             searches=["misting line height feet"]),
        _row("chatgpt", "q4", "misting fan or mister", "buyer", COMPETITOR, ["https://coolmist.com/c"], searches=None),
        _row("chatgpt", "q5", "cheapest mist pump", "buyer", NO_SITE, ["https://youtube.com/watch?v=1"], day=y),
        # a reused copy and a failed call: never counted
        _row("gemini", "q4", "misting fan or mister", "buyer", LIST_ANSWER, ["https://outdoormisting.com/x/"] * 3, cached=True,
             searches=["misting line height feet"]),
        _row("claude", "q4", "misting fan or mister", "buyer", "", [], error="HTTP 500"),
    ]
    rows[-1]["error"] = "HTTP 500"
    _write_rows(site, rows)
    save_registry(site, {"site": site.domain, "created": "2026-10-01", "proposals": [], "run_notes": [], "changes": [], "questions": [
        {"id": "q1", "text": "What is OutdoorMisting?", "monitor": "brand", "added": "2026-10-01", "source": "seed"},
        {"id": "q2", "text": "best patio misting kit", "monitor": "buyer", "added": "2026-10-01", "source": "search: 900 impressions"},
        {"id": "q3", "text": "how high should misting line be", "monitor": "category", "added": "2026-10-01", "source": "search: 40 impressions"},
        {"id": "q4", "text": "misting fan or mister", "monitor": "buyer", "added": "2026-10-01", "source": "seed"},
        {"id": "q5", "text": "cheapest mist pump", "monitor": "buyer", "added": "2026-10-01", "source": "seed"}]})


def test_without_fresh_answers_nothing_is_written(home):
    out = answer_intel.run(_ctx(_cfg()), SITE)
    assert out == {"skipped": "no fresh answers"} and not answer_intel.path(SITE.domain).exists()
    assert answer_intel.panel_candidates(SITE) == []


def test_share_of_voice_counts_discovery_answers_only(home):
    _fixture()
    out = answer_intel.run(_ctx(_cfg()), SITE)
    doc = answer_intel.load(SITE.domain)
    sov = doc["share_of_voice"]
    assert sov["scope"] == answer_intel.SCOPE and "brand questions are never" in sov["scope"]
    o = sov["overall"]
    assert o["answers"] == 6                       # q2 x2, q3 x2, q4 and q5 (chatgpt); not the brand row, the copy or the error
    hosts = {d["domain"]: d for d in o["domains"]}
    assert "brandonly.com" not in hosts                                   # brand question citations are never here
    assert hosts["coolmist.com"]["citations"] == 3 and hosts["coolmist.com"]["kind"] == "competitor"
    assert hosts["outdoormisting.com"]["citations"] == 1 and hosts["outdoormisting.com"]["kind"] == "own"
    assert o["citations"] == 8 and hosts["coolmist.com"]["share"] == round(3 / 8, 4)
    assert o["platforms"]["youtube"]["citations"] == 1
    p = o["platforms"]
    assert (p["own"]["citations"], p["competitor"]["citations"], p["reddit"]["citations"], p["forum"]["citations"]) == (1, 3, 2, 1)
    assert set(sov["engines"]) == {"chatgpt", "gemini"} and sov["engines"]["gemini"]["answers"] == 2
    v = doc["visibility"]["overall"]
    assert v["answers"] == 6 and v["recommended"] == 1 and v["avg_rank"] == 2.0 and v["avg_citation"] == 1.0
    assert out["observation"] == OBSERVATION and doc["observation"] == OBSERVATION
    md = store.path("reports", str(DAY), f"answer-intel-{SITE.domain}.md").read_text(encoding="utf-8")
    assert "API observation" in md and "discovery questions only" in md


def test_open_questions_rank_by_known_demand(home):
    _fixture()
    answer_intel.run(_ctx(_cfg()), SITE)
    opens = answer_intel.load(SITE.domain)["open_questions"]
    by_q = {o["qid"]: o for o in opens}
    assert set(by_q) == {"q3", "q5"}       # q2: the site is recommended; q4: a competitor is put forward
    assert by_q["q3"]["why"] == "only forums/aggregators: quora.com, reddit.com" and by_q["q5"]["why"] == "no site recommended"
    assert [o["qid"] for o in opens] == ["q3", "q5"]            # 40 known impressions before unknown demand
    assert by_q["q3"]["impressions"] == 40 and by_q["q5"]["impressions"] is None


def test_fanout_without_page_data_is_not_judged(home):
    _fixture()
    answer_intel.run(_ctx(_cfg()), SITE)
    fan = answer_intel.load(SITE.domain)["fanout"]
    rec = {r["search"]: r for r in fan["recurring"]}
    assert set(rec) == {"misting line height feet", "misting nozzle clogging fix"}      # the cached copy's search is not counted
    assert rec["misting nozzle clogging fix"]["variants"] == 2 and rec["misting nozzle clogging fix"]["answers"] == 2
    assert all(r["verdict"] == "unknown" for r in rec.values()) and fan["gaps"] == 0
    assert fan["engines_not_reporting"] == ["chatgpt"]          # q4's chatgpt answer reported none (None)


def test_fanout_gaps_against_pages_feed_the_panel(home, monkeypatch):
    _fixture()
    store.write_json(store.data("audit", f"{SITE.domain}.json"), {
        "a": {"url": "https://outdoormisting.com/misting-line-height/", "status": 200, "title": "Misting line height: how many feet",
              "h1": "How high to hang a misting line", "meta_description": "", "intro": ""},
        "b": {"url": "https://outdoormisting.com/pumps/", "status": 200, "title": "Mist pumps", "h1": "Pumps", "meta_description": "", "intro": ""}})
    answer_intel.run(_ctx(_cfg()), SITE)
    rec = {r["search"]: r for r in answer_intel.load(SITE.domain)["fanout"]["recurring"]}
    assert rec["misting line height feet"]["verdict"] == "answered"
    assert rec["misting line height feet"]["page"] == "https://outdoormisting.com/misting-line-height/"
    gap = rec["misting nozzle clogging fix"]
    assert gap["verdict"] == "gap" and gap["impressions"] is None
    cands = answer_intel.panel_candidates(SITE)
    assert cands == [{"query": "misting nozzle clogging fix", "impressions": 0, "source": "AI fan-out search, 2 answers (chatgpt, gemini)"}]
    # the panel refresh proposes it (owner approval still needed); its question set is unchanged until then
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    before = panel.load_registry(SITE)["questions"]
    out = panel.run(_ctx(_cfg()), SITE)
    reg = panel.load_registry(SITE)
    items = reg["proposals"][0]["items"]
    assert out["proposals"] >= 1 and any(i["source"].startswith("AI fan-out search") for i in items)
    assert reg["questions"] == before


def test_brand_accuracy_flags_contradictions_with_their_likely_source(home):
    text = ("OutdoorMisting is a website about indoor houseplant propagation and succulents. It was founded in 2012 by John Smith. "
            "OutdoorMisting has guides.")
    _write_rows(CANON_SITE, [
        _row("chatgpt", "q1", "What is OutdoorMisting?", "brand", text, ["https://wrong-dir.com/outdoormisting", "https://other.com/x"]),
        _row("gemini", "q1", "What is OutdoorMisting?", "brand", "OutdoorMisting was founded in 2012 by John Smith.", ["https://wrong-dir.com/o"]),
    ])
    rows = store.read_jsonl(store.data("answers", CANON_SITE.domain, f"{DAY}.jsonl"))
    rows[0]["citations"][0]["spans"] = [[0, 80]]                      # the API tied the first citation to the first sentence
    store.data("answers", CANON_SITE.domain, f"{DAY}.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    out = answer_intel.run(_ctx(Config(sites=[CANON_SITE], engines=[CHATGPT])), CANON_SITE)
    acc = answer_intel.load(CANON_SITE.domain)["accuracy"]
    flags = {f["field"]: f for f in acc["flags"]}
    assert acc["compared"] and set(flags) == {"category", "founding_year", "founder"}
    assert flags["category"]["sources"] == ["https://wrong-dir.com/outdoormisting"] and flags["category"]["basis"] == "span"
    assert sorted(flags["founding_year"]["engines"]) == ["chatgpt", "gemini"]          # one finding, two engines
    acts = [r for r in store.actions() if r["source"] == answer_intel.ACTION_SOURCE]
    assert out["accuracy_flags"] == 3 and len(acts) == 3 and all(a["action"].startswith("trace and correct the source") for a in acts)
    assert all("API observation" in a["evidence"] for a in acts)
    answer_intel.run(_ctx(Config(sites=[CANON_SITE], engines=[CHATGPT])), CANON_SITE)      # a rerun opens no twin
    assert len([r for r in store.actions() if r["source"] == answer_intel.ACTION_SOURCE]) == 3


def test_without_canonical_facts_nothing_is_compared(home):
    _fixture()
    answer_intel.run(_ctx(_cfg()), SITE)
    acc = answer_intel.load(SITE.domain)["accuracy"]
    assert acc == {"compared": False, "note": "no entity block in sites.yaml: no canonical facts, nothing compared", "flags": []}
    assert not [r for r in store.actions() if r["source"] == answer_intel.ACTION_SOURCE]


def test_weekly_line_is_labelled_and_scoped(home):
    _fixture()
    answer_intel.run(_ctx(_cfg()), SITE)
    line = weekly.share_line(SITE.domain, DAY)
    assert "discovery questions only" in line and "API observations" in line and "own site 12% of 8 citations" in line
    assert weekly.share_line(SITE.domain, DAY + timedelta(days=1)) == ""          # an older file does not cover the week


def test_the_morning_runs_answer_intel_after_the_alert(home):
    from aeo import cli
    steps = cli.due(DAY, "morning", Config(sites=[SITE]))
    assert steps.index("answer-intel") == steps.index("alert") + 1 and "answer-intel" in cli.PER_SITE


# ---------------- dashboard ----------------

def test_dashboard_shows_recommendations_share_of_voice_and_flags(home):
    (home / "sites.yaml").write_text("repository: example/aeo\nowner: sam\nsites:\n  - domain: outdoormisting.com\n    name: OutdoorMisting\n"
                                     "    competitors: [coolmist.com]\n    entity: {founder: Jane Doe, founding_year: 2015, "
                                     "category: outdoor misting systems}\n", encoding="utf-8")
    _fixture()
    _write_rows(CANON_SITE, [_row("gemini", "q1", "What is OutdoorMisting?", "brand", "OutdoorMisting was founded in 2012 by John Smith.",
                                  ["https://wrong-dir.com/o"])])
    from aeo.config import load
    cfg = load(home / "sites.yaml")
    answer_intel.run(_ctx(cfg), cfg.sites[0])
    out = dash.build(home / "dist", today=DAY)
    data = json.loads((out / "data.json").read_text(encoding="utf-8"))
    a = data["answers"][SITE.domain]
    assert a["observation"] == OBSERVATION and a["intel"]["sov"]["overall"]["citations"] == 8
    assert a["engines"]["chatgpt"]["d7"]["recommended"] == 1 and a["engines"]["chatgpt"]["d7"]["avg_rank"] == 2.0
    assert a["intel"]["accuracy"]["flags"][0]["field"] in ("founding_year", "founder")
    if not NODE:
        pytest.skip("node is not installed")
    r = subprocess.run([NODE, str(HARNESS), str(dash.ASSETS / "app.js"), str(out / "data.json"), "2026-12-09T08:00:00Z", "answers"],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    main = json.loads(r.stdout)["views"]["answers"]["main"]
    assert "could not be drawn" not in main
    for text in ("Recommended 7d", "Avg position 7d", "Share of voice (discovery questions, 28 days)", "coolmist.com",
                 "Open questions", "only forums/aggregators", "Fan-out searches no page answers", "Brand-answer accuracy",
                 "John Smith", "wrong-dir.com", "not the ChatGPT, Claude, Gemini or Perplexity apps or Google AI Overviews",
                 "brand questions are never in a discovery rate"):
        assert text in main, text


def test_demand_briefs_are_marked_with_matching_fanout_searches(home):
    _fixture()
    answer_intel.run(_ctx(_cfg()), SITE)
    briefs = [{"stems": ["clog", "mist", "nozzl"], "queries": [{"query": "misting nozzle clogging"}]},
              {"stems": ["cost", "pump"], "queries": [{"query": "pump cost"}]}]
    assert answer_intel.annotate_briefs(SITE, briefs) == 1
    assert briefs[0]["ai_fanout"] == [{"search": "misting nozzle clogging fix", "answers": 2, "engines": ["chatgpt", "gemini"]}]
    assert "ai_fanout" not in briefs[1]
