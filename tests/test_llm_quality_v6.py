"""Drafting providers with tier routing and fallback (aeo/llm.py), the stale-year and unverifiable-claim content checks
(aeo/quality.py) and refresh drafting that takes their pages first (aeo/modules/refresh.py).
No network: every HTTP call goes through a fake (a real one fails the test)."""
from __future__ import annotations

import json
import sys
import types
from datetime import date
from types import SimpleNamespace

import pytest
import requests

from aeo import engines, llm, quality, store
from aeo.config import Site
from aeo.modules import Ctx
from aeo.modules import refresh as R

DAY = date(2026, 12, 7)
URL = "https://micegoneguide.com/best-mouse-traps/"
OTHER = "https://micegoneguide.com/mouse-repellent/"
SITE = Site(domain="micegoneguide.com", name="MiceGoneGuide", wordpress=True)
REAL_LISTED_MODELS = llm.listed_models
SCHEMA = {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"], "additionalProperties": False}


def _no_network(*a, **kw):
    raise AssertionError("network call in a test")


class Resp:
    def __init__(self, status, body=None, headers=None, text=None):
        self.status_code, self._body, self.headers = status, ({} if body is None else body), headers or {}
        self.text = text if text is not None else json.dumps(self._body)
        self.ok = status < 400

    def json(self):
        return self._body


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    for name in ("request", "get", "post"):
        monkeypatch.setattr(requests, name, _no_network)
    monkeypatch.setattr(engines, "_sleep", lambda s: None)
    monkeypatch.setattr(llm, "listed_models", lambda provider: None)   # model lists unknown unless a test reads one
    mod = types.ModuleType("aeo.modules.updates")          # no Google update hold in these tests
    mod.evaluation_hold = lambda day, *a: (False, "")
    monkeypatch.setitem(sys.modules, "aeo.modules.updates", mod)
    return tmp_path


def _http(monkeypatch, *outcomes):
    """requests.request (engines._post) answers with `outcomes` in order; returns the calls."""
    calls, queue = [], list(outcomes)

    def fake(method, url, **kw):
        calls.append({"method": method, "url": url, **kw})
        o = queue.pop(0)
        if isinstance(o, BaseException):
            raise o
        return o
    monkeypatch.setattr(requests, "request", fake)
    return calls


def openai_ok(obj) -> Resp:
    return Resp(200, {"output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(obj)}]}]})


def gemini_ok(obj) -> Resp:
    return Resp(200, {"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}}]})


# ---------------- providers, tiers, fallback, limits ----------------

def test_no_key_means_no_drafting_and_no_request(home):
    d = llm.Drafter(log=lambda *a: None)
    assert not llm.has_credentials() and not d.available
    assert d.json("s", "p", SCHEMA, tier="flagship") is None and d.used == 0
    assert llm.status() == {"available": False, "providers": [], "tiers": {"cheap": None, "standard": None, "flagship": None},
                            "search": False, "verified": llm.VERIFIED}


def test_a_github_token_is_not_a_drafting_provider(home, monkeypatch):
    """GitHub Models was retired on 2026-07-30: models.github.ai answers every request with a plain "OK". The workflow's
    token must never count as drafting, nor be sent anywhere by the drafter."""
    monkeypatch.setenv("GITHUB_TOKEN", "ghs_secretvalue123456")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert not llm.has_credentials() and llm.providers() == []
    assert llm.Drafter(log=lambda *a: None).text("s", "p") is None


def test_tiers_route_to_the_verified_model_of_the_first_provider_set(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    calls = _http(monkeypatch, openai_ok({"title": "A"}), openai_ok({"title": "B"}))
    d = llm.Drafter(log=lambda *a: None)
    assert d.json("sys", "prompt", SCHEMA, tier="cheap") == {"title": "A"}
    assert d.last == {"provider": "openai", "model": "gpt-6-luna", "tier": "cheap"}
    assert d.json("sys", "prompt", SCHEMA, tier="flagship") == {"title": "B"}
    assert d.last["model"] == "gpt-6.2-astra"
    assert llm.drafted_by(d) == {"provider": "openai", "model": "gpt-6.2-astra", "tier": "flagship"}
    assert llm.drafted_by(SimpleNamespace()) is None                        # a stand-in drafter records nothing
    body = calls[0]["json"]
    assert calls[0]["url"] == llm.OPENAI_URL and body["model"] == "gpt-6-luna" and body["instructions"] == "sys"
    assert body["text"]["format"]["type"] == "json_schema" and body["text"]["format"]["schema"] == SCHEMA
    assert calls[0]["headers"]["Authorization"] == "Bearer sk-test-openai"
    assert d.report()["by"] == {"openai:gpt-6-luna": 1, "openai:gpt-6.2-astra": 1} and d.used == 2
    assert llm.status()["tiers"] == {"cheap": "openai:gpt-6-luna", "standard": "openai:gpt-6.1-terra", "flagship": "openai:gpt-6.2-astra"}


def test_anthropic_comes_first_and_a_429_falls_back_and_spends_that_provider(home, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-test-key")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    seen = []

    def anthropic_429(model, *a):
        seen.append(model)
        raise engines.ProviderError("rate_limited", "HTTP 429: slow down", 429)
    monkeypatch.setitem(llm.CALLS, "anthropic", anthropic_429)
    calls = _http(monkeypatch, openai_ok({"title": "A"}), openai_ok({"title": "B"}))
    logs = []
    d = llm.Drafter(log=logs.append)
    assert [p for p, _ in d.route("flagship")] == ["anthropic", "openai"]
    assert d.json("s", "p", SCHEMA, tier="flagship") == {"title": "A"} and seen == ["claude-opus-5-5"]
    assert d.limited == {"anthropic": "limit reached"} and d.last["provider"] == "openai"
    assert d.json("s", "p", SCHEMA, tier="standard") == {"title": "B"} and seen == ["claude-opus-5-5"]   # not asked again
    assert len(calls) == 2 and d.available and not d.limit_reached


def test_every_provider_limited_stops_drafting_cleanly(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test-key")
    calls = _http(monkeypatch, *[Resp(429, {"error": "quota"})] * 3, *[Resp(429, {"error": "quota"})] * 3)
    logs = []
    d = llm.Drafter(log=logs.append)
    assert d.json("s", "p", SCHEMA) is None                     # no exception: the run goes on
    assert d.limit_reached and not d.available and d.limited == {"openai": "limit reached", "gemini": "limit reached"}
    assert any("limit reached" in line for line in logs)
    n = len(calls)
    assert d.json("s", "p", SCHEMA) is None and len(calls) == n    # nothing more is sent this run


def test_server_errors_and_missing_models_fall_through_to_the_next_model(home, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test-key")
    calls = _http(monkeypatch, Resp(404, {"error": {"message": "models/gemini-4-carbon is not found"}}), gemini_ok({"title": "G"}))
    d = llm.Drafter(log=lambda *a: None)
    assert d.json("s", "p", SCHEMA, tier="flagship") == {"title": "G"}
    assert [c["url"].split("/models/")[1] for c in calls] == ["gemini-4-carbon:generateContent", "gemini-3.8-flash:generateContent"]
    gen = calls[1]["json"]["generationConfig"]
    assert gen["responseMimeType"] == "application/json" and gen["responseJsonSchema"] == SCHEMA
    assert calls[1]["json"]["systemInstruction"]["parts"][0]["text"] == "s"
    assert d.last == {"provider": "gemini", "model": "gemini-3.8-flash", "tier": "flagship"} and not d.limited

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    calls = _http(monkeypatch, *[Resp(503, {})] * 3, gemini_ok({"title": "H"}))
    assert d.json("s", "p", SCHEMA, tier="cheap") == {"title": "H"} and d.last["model"] == "gemini-3.5-flash-lite"
    assert len(calls) == 4 and "openai" not in d.limited          # a 5xx is not a spent quota


def test_keys_never_reach_the_log(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-proj-verysecretkey1234")
    _http(monkeypatch, Resp(401, {"error": {"message": "Incorrect API key provided: sk-proj-verysecretkey1234"}}))
    logs = []
    d = llm.Drafter(log=logs.append)
    assert d.text("s", "p") is None and d.limited == {"openai": "key refused"}
    assert logs and not any("verysecretkey" in line for line in logs)


def test_a_refusal_is_not_shopped_around_and_bad_json_is(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test-key")
    calls = _http(monkeypatch, Resp(200, {"output": [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}]}))
    d = llm.Drafter(log=lambda *a: None)
    assert d.json("s", "p", SCHEMA) is None and len(calls) == 1
    calls = _http(monkeypatch, Resp(200, {"output": [{"type": "message", "content": [{"type": "output_text", "text": "not json"}]}]}),
                  gemini_ok({"title": "ok"}))
    assert d.json("s", "p", SCHEMA) == {"title": "ok"} and len(calls) == 2


def test_the_anthropic_path_keeps_structured_output_and_the_configured_flagship(home, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-test-key")
    seen = {}

    def create(**kw):
        seen.update(kw)
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text='{"title": "C"}')])
    monkeypatch.setattr(llm, "_generate_anthropic", create)
    d = llm.Drafter("claude-fable-5-2", "high", log=lambda *a: None)
    assert d.json("s", "p", SCHEMA, tier="flagship") == {"title": "C"}
    assert seen["model"] == "claude-fable-5-2" and seen["output_config"] == {"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}}
    assert d.json("s", "p", SCHEMA, tier="cheap") == {"title": "C"} and seen["model"] == "claude-haiku-5-5"


def test_web_search_stays_anthropic_only(home, monkeypatch):
    from aeo.modules import citation_hunt
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    assert llm.has_credentials() and not llm.has_search()
    monkeypatch.setattr(llm, "ask_with_search", lambda *a, **kw: pytest.fail("no search engine: must not be asked"))
    ctx = SimpleNamespace(cfg=SimpleNamespace(drafting_model="m"), log=lambda *a: None)
    assert citation_hunt._fresh_articles(ctx, Site(domain="x.com", topics=["traps"])) == []


def test_the_dashboard_payload_carries_the_drafting_record():
    from aeo import site
    rec = {"available": True, "providers": ["openai"], "tiers": {"flagship": "openai:gpt-6.2-astra"}}
    assert site._setup({"secrets_in_this_run": {}, "drafting": rec}, [])["drafting"] == rec
    assert site._setup({}, [])["drafting"] is None


# ---------------- content checks ----------------

@pytest.mark.parametrize("text,where,years", [
    ("Best Mouse Traps 2025 (Tested)", "title", [2025]),
    ("Top 10 picks for 2024", "h2", [2024]),
    ("Best Mouse Traps 2026", "title", []),
    ("Mouse traps: 2025 vs 2026", "title", []),             # names this year too: a comparison
    ("How traps changed since 2019", "h2", []),
    ("Trap prices 2019-2025", "h2", []),
    ("© 2024 MiceGoneGuide", "title", []),
    ("These are the traps that still work in 2025.", "intro", [2025]),
    ("Our updated 2025 guide covers every trap.", "intro", [2025]),
    ("In 2025, Google launched a core update.", "intro", []),  # history, not a claim to be current
    ("Prices rose 20% in 2024.", "intro", []),
    ("Published 2025-03-01 by Ana", "intro", []),
    ("Last updated: October 1, 2025. Quick picks for philodendrons below.", "intro", []),   # a dated statement
    ("Quick picks for 2025 Check price on Amazon", "intro", []),                            # a shop box, not the text
])
def test_stale_years(text, where, years):
    assert [y["year"] for y in quality.stale_years(text, 2026, where)] == years


@pytest.mark.parametrize("text,kind", [
    ("I've personally spent $12,450 on traps over the years.", "money"),
    ("My site made $847,000 in revenue last year.", "money"),
    ("This strategy generated $847,000 in revenue.", "money"),
    ("I made $3,200 in my first month.", "money"),
    ("We grew traffic by 300% in six months.", "result"),
    ("I lost 30 pounds in 3 months.", "result"),
    ("The US market made $5 billion in revenue.", None),     # not the author's own claim
    ("A trap costs $25 at most stores.", None),
    ("I paid $29 for this trap.", None),                      # a small price, not a money result
    ("If you spend $2,000 you could earn more.", None),
    ("$399 on Amazon Check Price → As an Amazon Associate we earn from qualifying purchases.", None),   # a disclosure
    ("<style>/* I made $5,000 */</style><h2>Best watches</h2><p>We tested 12 of them.</p>", None),     # styles are not text
])
def test_unverifiable_claims(text, kind):
    assert [c["kind"] for c in quality.claims(text)] == ([kind] if kind else [])


POST_HTML = ("<p>Mice are clever, and the right trap matters more than the bait you choose for it.</p>"
             "<h2>Top picks for 2025</h2><p>Snap traps remain the most reliable choice for most kitchens and garages.</p>"
             "<p>I have personally spent $12,450 testing mouse traps in my garage over the years.</p>"
             "<h2>How to set a trap</h2><p>Place it along the wall where droppings show the route mice take.</p>")
PAGE = f'<html><body class="post-template-default single postid-77"><article>{POST_HTML}</article></body></html>'


def _router(posts_status=200, page=None, seen=None):
    def get(url, params=None, **kw):
        if seen is not None:
            seen.append(url)
        if url.endswith("/wp-json/wp/v2/posts"):
            if posts_status != 200:
                return Resp(posts_status, {})
            return Resp(200, [{"link": URL, "title": {"rendered": "Best Mouse Traps 2025"}, "content": {"rendered": POST_HTML}},
                              {"link": OTHER, "title": {"rendered": "Mouse repellent that works"}, "content": {"rendered": "<p>Fine.</p>"}}],
                        headers={"X-WP-TotalPages": "1"})
        if url == URL:
            return Resp(200, text=page or PAGE)
        if url.endswith("/wp-json/wp/v2/posts/77"):
            return Resp(200, {"link": URL, "modified": "2026-11-02T10:00:00", "content": {"rendered": POST_HTML}})
        return Resp(404, {})
    return get


def test_claims_never_run_across_blocks():
    html = "<h2>How I Lost $12,000 Before Finding What Works</h2><p>Start with the basics and a budget you can keep.</p>"
    assert [c["text"] for c in quality.claims(html)] == ["How I Lost $12,000 Before Finding What Works"]


def test_a_malformed_earlier_record_never_stops_the_quality_step(home):
    from aeo.searchdata import SearchData
    store.write_json(store.data("quality", "micegoneguide.com.json"), {"content": {"pages": [
        {"url": URL, "source": "wordpress", "stale_years": [{"year": "2025", "source": "wordpress"}], "claims": [{"source": "wordpress"}]}]}})
    out = quality.run(SimpleNamespace(day=DAY, log=lambda *a: None), SITE, {}, set(), SearchData("micegoneguide.com"))
    assert "exposed" in out and "content" in store.read_json(store.data("quality", "micegoneguide.com.json"))


def test_scan_content_reads_the_public_listing_and_keeps_it_when_the_listing_fails(home, monkeypatch):
    store.write_json(store.data("quality", "micegoneguide.com.json"), {"day": "2026-12-06", "exposed": [], "site_signals": {}})
    store.write_rows(store.data("audit", "micegoneguide.com.json"), {"micegoneguide.com/mouse-repellent": {
        "url": OTHER, "status": 200, "title": "Mouse Repellent Guide (2024)", "h1": "Mouse repellent", "intro": ""}})
    monkeypatch.setattr(requests, "get", _router())
    content = quality.scan_content(SITE, DAY)
    data = store.read_json(store.data("quality", "micegoneguide.com.json"))
    assert data["exposed"] == [] and data["content"] == content                     # the other keys stay
    assert content["wordpress_posts"] == 2 and content["wordpress_day"] == str(DAY) and content["audited"] == 1
    first = content["pages"][0]                                                    # claims rank first
    assert first["url"] == URL and [c["kind"] for c in first["claims"]] == ["money"]
    assert sorted((y["where"], y["year"]) for y in first["stale_years"]) == [("h2", 2025), ("title", 2025)]
    assert content["pages"][1]["url"] == OTHER and content["pages"][1]["stale_years"][0]["source"] == "audit"
    assert content["pages"][1]["info"]                                              # a year only in the title: info, no draft
    assert [p["url"] for p in quality.refresh_targets("micegoneguide.com")] == [URL]

    monkeypatch.setattr(requests, "get", _router(posts_status=403))              # blocked tomorrow: last findings stand
    again = quality.scan_content(SITE, date(2026, 12, 8))
    assert again["wordpress_day"] == str(DAY) and again["pages"][0]["url"] == URL and again["pages"][0]["claims"]


def test_quality_run_keeps_the_listing_findings_between_scans(home):
    prev = {"wordpress_day": "2026-12-07", "wordpress_posts": 2, "pages": [
        {"url": URL, "title": "t", "source": "audit+wordpress",
         "stale_years": [{"where": "h2", "year": 2025, "text": "Top picks for 2025", "source": "wordpress"},
                         {"where": "title", "year": 2025, "text": "old seo title 2025", "source": "audit"}],
         "claims": [{"kind": "money", "text": "I spent $12,450.", "source": "wordpress"}]}]}
    out = quality.content_findings(date(2026, 12, 8), {}, previous=prev)
    page = out["pages"][0]
    # the audit-sourced finding is not carried over: today's audit rows (none here) decide it
    assert [y["where"] for y in page["stale_years"]] == ["h2"] and page["claims"] and out["wordpress_day"] == "2026-12-07"


# ---------------- refresh drafting takes the flagged pages first ----------------

def test_year_only_edits_are_dropped_and_real_updates_kept():
    text = R.page_text(POST_HTML)
    ops = [{"op": "replace_heading", "match": "Top picks for 2025", "html": "<h2>Top picks for 2026</h2>"},
           {"op": "replace_heading", "match": "Top picks for 2025", "html": "<h2>Top picks</h2>"},   # drops the year: fine
           {"op": "insert_after_heading", "match": "How to set a trap", "html": "<p>Updated December 2026.</p>"},
           {"op": "replace_paragraph", "match": "Snap traps remain the most reliable choice",
            "html": "<p>Snap traps remain the most reliable choice in 2026, and enclosed models now keep pets safe.</p>"}]
    kept, dropped, numbers = R.screen(ops, text)
    assert [o["html"] for o in kept] == ["<h2>Top picks</h2>", ops[3]["html"]]
    assert len(dropped) == 2 and all("only sets the year" in d for d in dropped)
    assert "2026" in numbers                                                    # the owner checks the year too
    assert R.year_bump("Best Mouse Traps 2025", "Best Mouse Traps (2026)") == ["2026"]
    assert R.year_bump("Best Mouse Traps 2025", "Best Mouse Traps 2026: 7 tested picks") == []


def test_monday_drafting_orders_drops_and_flagged_pages_records_the_model_and_still_needs_the_fact_check(home, monkeypatch):
    f = home / "data" / "search" / "micegoneguide.com"
    f.mkdir(parents=True)
    (f / "gsc_pages_prior.csv").write_text(f"page,clicks,impressions,position\n{OTHER},50,9000,4.0\n", encoding="utf-8")
    (f / "gsc_pages.csv").write_text(f"page,clicks,impressions,position\n{OTHER},5,3000,15.0\n", encoding="utf-8")
    monkeypatch.setattr(requests, "get", _router())
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    spec = {"why": "Update the picks and remove the unprovable spend claim.", "target_queries": ["best mouse traps"],
            "seo_title": "Best Mouse Traps 2026", "meta_description": "Which mouse traps work, and how to set them.",
            "ops": [{"op": "replace_heading", "match": "Top picks for 2025", "html": "<h2>Top picks for 2026</h2>", "required": False,
                     "allow_drop": []},
                    {"op": "replace_paragraph", "match": "personally spent $12,450 testing mouse traps in my garage",
                     "html": "<p>Each trap below was chosen for how reliably it catches mice and how safe it is to set.</p>",
                     "required": True, "allow_drop": []}],
            "evidence_needed": [{"id": "x", "ask": "Which traps did you set yourself, and where?", "kind": "experience",
                                 "anchor": "How to set a trap"}]}
    calls = _http(monkeypatch, openai_ok(spec))
    ctx = Ctx(cfg=SimpleNamespace(fixes_for=lambda s: [], owner="owner"), day=DAY, drafter=llm.Drafter(log=lambda *a: None),
              log=lambda *a: None, deliver=False)
    order = [c["url"] for c in (quality.scan_content(SITE, DAY) and R.draft_order(SITE, DAY, []))]
    assert order == [OTHER, URL]                       # the ranking drop keeps its slot; a title-only year adds no draft

    for csv in f.iterdir():                            # without the drop, the flagged page is drafted first
        csv.unlink()
    monkeypatch.setattr(R, "MAX_DRAFTS_PER_SITE", 1)
    out = R.run(ctx, SITE, apply=True, draft_new=True)
    assert out["drafted"] == 1 and out["content_flagged"] == 1 and "drafting" not in out
    body = calls[0]["json"]
    assert body["model"] == "gpt-6.2-astra"                                      # refresh drafts use the flagship tier
    assert "Content problems" in body["input"] and "$12,450" in body["input"] and "Top picks for 2025" in body["input"]
    rec = R.load("micegoneguide.com")[0]
    assert rec["url"] == URL and rec["status"] == "drafted" and rec["preview"]["ok"]
    assert rec["drafted_by"] == {"provider": "openai", "model": "gpt-6.2-astra", "tier": "flagship"}
    assert [o["op"] for o in rec["ops"]] == ["replace_paragraph"] and rec["seo_title"] == ""
    assert any("only sets the year" in s for s in rec["screened"]) and any("SEO title dropped" in s for s in rec["screened"])
    assert rec["quality"]["claims"] and "2025 as current" in rec["why"]
    assert "GITHUB_TOKEN" not in json.dumps(rec) and "sk-test-openai" not in json.dumps(rec)
    # C3: no publish without the owner's fact check, whoever drafted it
    msg = R.decide(rec["id"], "approve", DAY, note="looks good")
    assert "blocked" in msg and R.load("micegoneguide.com")[0]["status"] == "drafted"


def test_a_limit_reached_run_reports_it_and_finishes(home, monkeypatch):
    monkeypatch.setattr(requests, "get", _router())
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    _http(monkeypatch, *[Resp(429, {"error": "quota"})] * 3)
    ctx = Ctx(cfg=SimpleNamespace(fixes_for=lambda s: [], owner="owner"), day=DAY, drafter=llm.Drafter(log=lambda *a: None),
              log=lambda *a: None, deliver=False)
    out = R.run(ctx, SITE, apply=True, draft_new=True)
    assert out["drafting"] == "limit reached" and out["drafted"] == 0 and out["errors"] == 0


# ---------------- review fixes (v6-llm review) ----------------

def test_draft_order_reserves_a_slot_for_ranking_drops_and_puts_pages_with_both_first(monkeypatch):
    drop = lambda u, s: {"url": f"https://micegoneguide.com/{u}/", "score": s}
    lost = [drop("d1", 90), drop("both-small", 10), drop("d2", 50), drop("both-big", 70)]
    flagged = [{"url": f"https://micegoneguide.com/{u}/", "quality": {"claims": [1]}} for u in ("f1", "both-small", "f2", "both-big", "f3")]
    monkeypatch.setattr(R, "candidates", lambda *a: lost)
    monkeypatch.setattr(R, "quality_candidates", lambda *a: flagged)
    order = [c["url"].split("/")[3] for c in R.draft_order(SITE, DAY, [])]
    # both first (biggest drop first), then a ranking drop and a flagged page in turn
    assert order == ["both-big", "f1", "both-small", "f2", "d1", "f3", "d2"]
    assert order[:2] == ["both-big", "f1"]          # of the 2 weekly drafts, one is always a ranking drop
    monkeypatch.setattr(R, "candidates", lambda *a: [drop("d1", 90)])
    monkeypatch.setattr(R, "quality_candidates", lambda *a: flagged[:1] + flagged[2:3])
    assert [c["url"].split("/")[3] for c in R.draft_order(SITE, DAY, [])][:2] == ["d1", "f1"]


def _quality_file(pages):
    store.write_json(store.data("quality", "micegoneguide.com.json"), {"content": {"pages": pages}})


def test_a_rejected_page_stays_rejected_until_its_findings_change_and_failed_pages_pause(home):
    page = {"url": URL, "title": "t", "source": "wordpress", "stale_years": [{"where": "h2", "year": 2025, "source": "wordpress"}],
            "claims": [{"kind": "money", "text": "I spent $12,450.", "source": "wordpress"}]}
    _quality_file([page])
    rec = {"id": "r1", "url": URL, "status": "drafted", "created": "2026-09-01", "ops": [], "history": []}
    R.save("micegoneguide.com", [rec])
    assert "rejected" in R.decide("r1", "reject", date(2026, 9, 2)).lower() or R.load("micegoneguide.com")[0]["status"] == "rejected"
    items = R.load("micegoneguide.com")
    assert items[0]["rejected"]["findings"] == quality.findings_key(page)
    later = date(2026, 12, 7)                                         # long after the 60-day cooldown
    assert R.quality_candidates(SITE, later, items) == []             # same findings: never redrafted
    _quality_file([{**page, "claims": page["claims"] + [{"kind": "result", "text": "We grew traffic by 300%.", "source": "wordpress"}]}])
    assert [c["url"] for c in R.quality_candidates(SITE, later, items)] == [URL]   # new findings: drafted again

    failed = [{"id": "r2", "url": URL, "status": "failed", "created": "2026-11-01",
               "history": [{"date": "2026-11-20", "event": "failed", "detail": "x"}]}]
    assert R.quality_candidates(SITE, later, failed) == []           # failed 17 days ago: paused
    assert [c["url"] for c in R.quality_candidates(SITE, date(2026, 12, 21), failed)] == [URL]   # 31 days: back


def test_a_year_only_in_the_post_title_or_h1_is_info_not_a_draft(home):
    out = quality.content_findings(DAY, {"a": {"url": OTHER, "status": 200, "title": "Mouse Repellent Guide 2025",
                                                "h1": "Best repellent 2025", "intro": ""}})
    p = out["pages"][0]
    assert not p["refreshable"] and p["info"] and out["info_only_pages"] == 1 and out["refreshable_pages"] == 0
    store.write_json(store.data("quality", "micegoneguide.com.json"), {"content": out})
    assert quality.refresh_targets("micegoneguide.com") == [] and R.quality_candidates(SITE, DAY, []) == []
    assert store.open_actions("micegoneguide.com") == []                          # no owner to-do for it


def test_a_read_timeout_is_never_retried_or_sent_to_another_provider(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test-key")
    calls = _http(monkeypatch, requests.ReadTimeout("read timed out"))
    logs = []
    d = llm.Drafter(log=logs.append)
    assert d.json("s", "p", SCHEMA, tier="flagship") is None
    assert len(calls) == 1 and calls[0]["timeout"] == (llm.CONNECT_TIMEOUT, llm.GEN_TIMEOUT) and llm.GEN_TIMEOUT >= 600
    assert any("timed out" in line and "not retried" in line for line in logs)


def test_generation_retries_only_429_5xx_and_unsent_connections(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    calls = _http(monkeypatch, requests.ConnectTimeout("connect"), Resp(503, {"error": "busy"}), openai_ok({"title": "A"}))
    d = llm.Drafter(log=lambda *a: None)
    assert d.json("s", "p", SCHEMA) == {"title": "A"} and len(calls) == 3
    assert not llm._generation_retryable(requests.ReadTimeout("x"))
    assert not llm._generation_retryable(engines.ProviderError("invalid_request", "HTTP 400", 400))


def test_an_anthropic_timeout_is_one_request(home, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-test-key")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    sent = []

    class APITimeoutError(Exception):
        pass

    def create(**kw):
        sent.append(kw)
        raise APITimeoutError("Request timed out.")
    monkeypatch.setattr(llm, "client", lambda: SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create))))
    calls = _http(monkeypatch)
    assert llm.Drafter(log=lambda *a: None).json("s", "p", SCHEMA, tier="flagship") is None
    assert len(sent) == 1 and sent[0]["timeout"] == llm.GEN_TIMEOUT and calls == []


def test_an_empty_answer_falls_back_and_a_refusal_does_not(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test-key")
    empty = Resp(200, {"output": [{"type": "reasoning", "summary": []}], "status": "incomplete",
                       "incomplete_details": {"reason": "max_output_tokens"}})
    calls = _http(monkeypatch, empty, gemini_ok({"title": "G"}))
    logs = []
    d = llm.Drafter(log=logs.append)
    assert d.json("s", "p", SCHEMA, tier="standard") == {"title": "G"} and d.last["provider"] == "gemini"
    assert any("empty answer" in line and "max_output_tokens" in line for line in logs)
    refusal = Resp(200, {"output": [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}]})
    calls = _http(monkeypatch, refusal)
    assert d.json("s", "p", SCHEMA, tier="standard") is None and len(calls) == 1


def test_a_403_on_one_model_skips_only_that_model(home, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test-key")
    calls = _http(monkeypatch, Resp(403, {"error": {"message": "model not available to this project"}}),
                  gemini_ok({"title": "A"}), gemini_ok({"title": "B"}))
    d = llm.Drafter(log=lambda *a: None)
    assert d.json("s", "p", SCHEMA, tier="flagship") == {"title": "A"} and d.last["model"] == "gemini-3.8-flash"
    assert list(d.unusable) == ["gemini:gemini-4-carbon"] and "gemini" not in d.limited
    assert d.json("s", "p", SCHEMA, tier="flagship") == {"title": "B"} and len(calls) == 3   # not asked again
    assert "gemini-4-carbon" in calls[0]["url"] and "gemini-3.8-flash" in calls[2]["url"]


def test_model_ids_missing_from_the_providers_list_are_skipped(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    monkeypatch.setattr(llm, "listed_models", REAL_LISTED_MODELS)          # the real one, with a fake GET
    gets = []

    def get(url, headers=None, **kw):
        gets.append((url, headers))
        return Resp(200, {"data": [{"id": "gpt-6-luna"}, {"id": "gpt-6.1-terra"}]})
    monkeypatch.setattr(requests, "get", get)
    logs = []
    d = llm.Drafter(log=logs.append)
    assert d.route("flagship") == [] and d.route("cheap") == [("openai", "gpt-6-luna")]
    assert len(gets) == 1 and gets[0][1] == {"Authorization": "Bearer sk-test-openai"}          # read once per run
    assert d.unusable == {"openai:gpt-6.2-astra": "not in the provider's model list"}
    assert any("does not list gpt-6.2-astra" in line for line in logs)
    monkeypatch.setattr(requests, "get", lambda *a, **kw: Resp(500, {}))
    assert llm.listed_models("openai") is None                  # unreadable list: every id is tried
    monkeypatch.setattr(requests, "get", lambda *a, **kw: Resp(200, {"models": [{"name": "models/gemini-3.8-flash"}]}))
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test-key")
    assert llm.listed_models("gemini") == {"gemini-3.8-flash"}


def test_ranking_drop_drafts_compare_the_seo_title_with_the_live_one_and_a_lost_required_edit_is_stale(home, monkeypatch):
    f = home / "data" / "search" / "micegoneguide.com"
    f.mkdir(parents=True)
    (f / "gsc_pages_prior.csv").write_text(f"page,clicks,impressions,position\n{URL},50,9000,4.0\n", encoding="utf-8")
    (f / "gsc_pages.csv").write_text(f"page,clicks,impressions,position\n{URL},5,3000,15.0\n", encoding="utf-8")
    live = PAGE.replace("<html>", "<html><head><title>Best Mouse Traps 2025 | MiceGone</title>"
                                  "<meta name=\"description\" content=\"Traps that work.\"></head>")
    monkeypatch.setattr(requests, "get", _router(posts_status=403, page=live))   # no listing: a pure ranking drop
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    spec = {"why": "Lost rankings.", "target_queries": ["best mouse traps"], "seo_title": "Best Mouse Traps 2026 | MiceGone",
            "meta_description": "", "ops": [
                {"op": "replace_heading", "match": "Top picks for 2025", "html": "<h2>Top picks for 2026</h2>", "required": True, "allow_drop": []},
                {"op": "insert_after_heading", "match": "How to set a trap", "html": "<h2>Updated for 2026</h2>", "required": False, "allow_drop": []},
                {"op": "insert_after_heading", "match": "Updated for 2026", "html": "<p>Set two traps per room.</p>", "required": False, "allow_drop": []},
                {"op": "insert_after_heading", "match": "How to set a trap", "html": "<h3>Which trap for 2026 kitchens</h3><p>Enclosed snap traps.</p>",
                 "required": False, "allow_drop": []}],
            "evidence_needed": []}
    _http(monkeypatch, openai_ok(spec))
    ctx = Ctx(cfg=SimpleNamespace(fixes_for=lambda s: [], owner="owner"), day=DAY, drafter=llm.Drafter(log=lambda *a: None),
              log=lambda *a: None, deliver=False)
    out = R.run(ctx, SITE, apply=True, draft_new=True)
    rec = R.load("micegoneguide.com")[0]
    assert out["drafted"] == 1 and rec["url"] == URL
    assert rec["seo_current"] == {"title": "Best Mouse Traps 2025 | MiceGone", "meta_description": "Traps that work."}
    assert rec["seo_title"] == "" and any("SEO title dropped" in s for s in rec["screened"])
    assert any("came from a dropped edit" in s for s in rec["screened"])
    # a new heading that carries a year but changes no existing text is kept
    assert [o["html"] for o in rec["ops"]] == ["<h3>Which trap for 2026 kitchens</h3><p>Enclosed snap traps.</p>"]
    assert rec["status"] == "stale" and "required edit 1" in rec["stale_reason"]
    assert R.quality_candidates(SITE, DAY, R.load("micegoneguide.com")) == [] and R._busy(R.load("micegoneguide.com"), DAY)


def test_claims_skip_questions_and_quotes_and_years_skip_statistic_baselines():
    assert quality.claims("Can I really make $5,000 a month with this?") == []
    assert quality.claims("“I made $3,200 in my first month,” one reader told us.") == []
    assert quality.stale_years("Usage is up from 41% in 2020 to 60% now, compared with 2023 levels.", 2026, "intro") == []
    assert [y["year"] for y in quality.stale_years("The best traps in 2025 for small kitchens.", 2026, "intro")] == [2025]


def test_fetch_posts_reads_past_1000_and_a_partial_listing_keeps_earlier_findings(home):
    def pages(n, fail_at=None):
        def get(url, params=None, **kw):
            p = params["page"]
            if p == fail_at:
                return Resp(500, {})
            if p > n:
                return Resp(400, {})
            return Resp(200, [{"link": f"https://micegoneguide.com/p{p}-{i}/", "title": {"rendered": "t"}, "content": {"rendered": "<p>x</p>"}}
                              for i in range(100)], headers={"X-WP-TotalPages": str(n)})
        return get
    posts, complete = quality.fetch_posts("micegoneguide.com", get=pages(12))
    assert len(posts) == 1200 and complete
    posts, complete = quality.fetch_posts("micegoneguide.com", get=pages(3, fail_at=2))
    assert len(posts) == 100 and not complete
    prev = {"wordpress_day": "2026-12-01", "pages": [
        {"url": "https://micegoneguide.com/unread/", "source": "wordpress", "stale_years": [],
         "claims": [{"kind": "money", "text": "I made $9,000.", "source": "wordpress"}]},
        {"url": "https://micegoneguide.com/p1-0/", "source": "wordpress", "stale_years": [],
         "claims": [{"kind": "money", "text": "I made $9,000.", "source": "wordpress"}]}]}
    out = quality.content_findings(DAY, {}, posts=posts, previous=prev, complete=False)
    urls = [p["url"] for p in out["pages"]]
    assert "https://micegoneguide.com/unread/" in urls             # not reached today: its findings stand
    assert "https://micegoneguide.com/p1-0/" not in urls           # read today, clean now
    assert out["wordpress_complete"] is False
    out = quality.content_findings(DAY, {}, posts=posts, previous=prev, complete=True)
    assert out["pages"] == []


def test_no_wordpress_scan_without_a_drafting_provider(home, monkeypatch):
    seen = []
    monkeypatch.setattr(requests, "get", _router(seen=seen))
    ctx = Ctx(cfg=SimpleNamespace(fixes_for=lambda s: [], owner="owner"), day=DAY, drafter=llm.Drafter(log=lambda *a: None),
              log=lambda *a: None, deliver=False)
    out = R.run(ctx, SITE, apply=True, draft_new=True)
    assert not any(u.endswith("/wp-json/wp/v2/posts") for u in seen) and "content_flagged" not in out


def test_status_reports_drafting_for_any_provider(home, monkeypatch):
    import inspect
    from aeo import cli
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test-key")
    assert llm.Drafter.status() == llm.status() and llm.status()["providers"] == ["gemini"]
    assert '"drafting": Drafter.status()' in inspect.getsource(cli.main) and "claude_drafting" not in inspect.getsource(cli.main)
