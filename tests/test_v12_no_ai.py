"""v12: the owner's no-AI decision (2026-12-09, sites.yaml `ai: {provider: none}`). The engine runs end to end without
an AI provider key: AI steps skip with one "not used" line, nothing asks for a key, keyless parts keep running, Tier A's
answer-first summary is an extractive quick answer copied from the page, Reddit research needs no AI. Tests never
touch the network: every HTTP call is a fake."""
from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from aeo import llm, store
from aeo.config import Config, Engine, Site, load
from aeo.modules import Ctx
from aeo.modules import refresh as R
from aeo.modules import tier_a as T
from tests.test_tier_a import (DAY, RAW, URL2, URL3, Drafter, FakeWP, _audit, home)  # noqa: F401  (home is a fixture)

ROOT = Path(__file__).resolve().parents[1]
SITE = Site(domain="plantastichaven.com", name="PlantasticHaven", topics=["houseplant care"], subreddits=["houseplants"])
NO_AI = "repository: example/aeo\nowner: sam\nai:\n  provider: none\n  decision: owner, 2026-12-09\nsites:\n  - domain: ex.com\n"


def _cfg(tmp_path, text=NO_AI) -> Config:
    p = tmp_path / "sites.yaml"
    p.write_text(text, encoding="utf-8")
    return load(p)


# ---------------- the setting ----------------

def test_repo_sites_yaml_records_the_owner_decision():
    cfg = load(ROOT / "sites.yaml")
    assert cfg.ai_off and cfg.ai_provider == "none" and "2026-12-09" in cfg.ai_decision
    assert cfg.ai_record()["label"] == "not used (owner decision)"


def test_setting_parses_and_rejects_unknown_values(tmp_path):
    assert _cfg(tmp_path, "sites:\n  - domain: ex.com\n").ai_provider == "auto"          # no block: keys decide
    assert _cfg(tmp_path).ai_off
    with pytest.raises(ValueError):
        _cfg(tmp_path, "ai: {provider: openai}\nsites:\n  - domain: ex.com\n")
    with pytest.raises(ValueError):
        _cfg(tmp_path, "ai: none\nsites:\n  - domain: ex.com\n")


def test_a_key_set_later_changes_nothing_until_the_owner_changes_the_setting(tmp_path, monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "PERPLEXITY_API_KEY"):
        monkeypatch.setenv(k, "set-later")
    cfg = _cfg(tmp_path, NO_AI.replace("sites:", "engines:\n  chatgpt: {provider: openai, model: m}\nsites:"))
    ctx = Ctx(cfg=cfg, day=DAY, drafter=llm.Drafter(), log=lambda *a: None, deliver=False)
    assert ctx.ai_off and llm.ai_off()
    assert cfg.live_engines == [] and not cfg.engines[0].available
    assert llm.providers() == [] and not llm.has_search() and not ctx.drafter.available
    st = llm.status()
    assert st["available"] is False and st["not_used"] == "owner decision" and st["mode"] == "none"
    monkeypatch.setattr(llm, "_create", lambda **kw: pytest.fail("no provider request under the no-AI setting"))
    with pytest.raises(RuntimeError, match="not used"):
        llm.ask_with_search("q")
    assert ctx.drafter.json("s", "p", {"type": "object"}) is None and ctx.drafter.used == 0
    # the owner switches back: the keys count again
    auto = _cfg(tmp_path, NO_AI.replace("provider: none", "provider: auto"))
    Ctx(cfg=auto, day=DAY, drafter=llm.Drafter(), log=lambda *a: None, deliver=False)
    assert not llm.ai_off() and llm.providers()


# ---------------- AI steps skip in well under a second, one line, no to-do ----------------

@pytest.mark.parametrize("step", ["answers", "answer-intel", "hunt"])
def test_ai_only_steps_skip_with_one_line(tmp_path, monkeypatch, step):
    from aeo import cli
    monkeypatch.setattr(store, "ROOT", tmp_path)
    cfg = _cfg(tmp_path)
    lines = []
    ctx = Ctx(cfg=cfg, day=DAY, drafter=llm.Drafter(), log=lines.append, deliver=False)
    t0 = time.monotonic()
    out = cli.run_step(step, ctx, list(cfg.sites), SimpleNamespace())
    assert time.monotonic() - t0 < 0.5
    assert out == {"not_used": "owner decision"} and len(lines) == 1 and "not used (owner decision" in lines[0]
    assert store.actions() == []


def test_doctor_records_ai_not_used_and_closes_open_ai_key_asks(tmp_path, monkeypatch):
    from aeo.modules import doctor
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.add_action("ex.com", "Add the ANTHROPIC_API_KEY secret so drafts are written", "refresh", "sam", when=DAY)
    store.add_action("ex.com", "Set an AI provider key to switch on answer tracking", "answers", "sam", when=DAY)
    store.add_action("ex.com", "Add the WP_AUTH_EX_COM secret", "refresh", "sam", when=DAY)
    cfg = _cfg(tmp_path)
    out = doctor.run(cfg, cfg.sites, DAY, log=lambda *a: None)
    rep = store.read_json(store.data("connections.json"), {})
    assert rep["ai"]["off"] is True and rep["drafting"]["not_used"] == "owner decision" and out["ai"] == "not used (owner decision)"
    assert not any(k in p["text"] for p in rep["problems"] for k in ("ANTHROPIC", "OPENAI", "GEMINI", "PERPLEXITY", "AI provider"))
    left = [a["action"] for a in store.open_actions()]
    assert left == ["Add the WP_AUTH_EX_COM secret"]
    done = [a for a in store.actions() if a["status"] == "done"]
    assert len(done) == 2 and all("owner decision" in a["evidence"] for a in done)


def test_dashboard_never_asks_for_an_ai_key_under_the_setting():
    from aeo import site as dash
    conn = {"checked": str(DAY), "inbox": True, "secrets_in_this_run": {k: False for k, *_ in dash.SECRET_INFO},
            "drafting": {"available": False, "providers": []}}
    ai = {"provider": "none", "off": True, "decision": "owner, 2026-12-09"}
    su = dash._setup(conn, [], ai)
    ai_items = [i for i in su["items"] if i["secret"] in dash.AI_KEYS]
    assert ai_items and all(i["not_used"] == "not used (owner decision)" and not i["command"] for i in ai_items)
    assert not set(su["missing"]) & set(dash.AI_KEYS)
    assert su["ai_connected"] is False and su["drafting"]["not_used"] == "owner decision"
    assert "anthropic" not in [u["key"] for u in dash._unlock(conn, [], ai)]
    # without the setting the Claude key is still a step (the dashboard's old behaviour)
    assert "anthropic" in [u["key"] for u in dash._unlock(conn, [], {"provider": "auto", "off": False})]
    # the doctor's record stands in when sites.yaml cannot be read
    assert dash._setup({**conn, "ai": ai}, [])["ai"]["off"] is True


def test_dashboard_app_shows_not_used_and_keeps_panel_decisions():
    js = (ROOT / "aeo" / "dashboard" / "app.js").read_text(encoding="utf-8")
    assert "const aiOff = ()" in js and "badge(r.not_used || \"optional, not used\", \"muted\")" in js
    assert "AI drafting and AI answer tracking: not used (owner decision)" in js
    assert "!enginesLive() && !aiOff()" in js


# ---------------- keyless parts keep running ----------------

def test_panel_proposes_search_console_buyer_questions_without_engines(tmp_path, monkeypatch):
    from aeo.modules import panel
    monkeypatch.setattr(store, "ROOT", tmp_path)
    cfg = _cfg(tmp_path)
    site = cfg.sites[0]
    panel.save_registry(site, {"site": "ex.com", "questions": [{"id": "q1", "text": "Is ex good", "monitor": "brand"}],
                               "changes": [], "proposals": []})
    monkeypatch.setattr(panel, "candidate_queries", lambda s, limit=60: [
        {"query": "how often to water a pothos", "impressions": 300.0}, {"query": "why are my snake plant leaves mushy", "impressions": 90.0}])
    ctx = Ctx(cfg=cfg, day=DAY, drafter=llm.Drafter(), log=lambda *a: None, deliver=False)
    out = panel.run(ctx, site)
    assert out["proposals"] == 2
    block = panel.load_registry(site)["proposals"][0]
    assert all(it["kind"] == "ADD" and it["cost"] == 0 for it in block["items"])
    assert "AI answers not used: owner decision" in out["dm"]["lines"][1]


def test_compare_lists_the_sites_comparison_pages_without_engines(tmp_path, monkeypatch):
    from aeo.modules import comparison
    monkeypatch.setattr(store, "ROOT", tmp_path)
    cfg = _cfg(tmp_path, NO_AI.replace("- domain: ex.com", "- domain: ex.com\n    competitors: [Trello]"))
    store.write_json(store.data("audit", "ex.com.json"), {
        "a": {"url": "https://ex.com/trello-vs-asana/", "title": "Trello vs Asana", "modified": "2026-01-02", "impressions": 120, "clicks": 4},
        "b": {"url": "https://ex.com/best-tools-review/", "title": "Tools review", "modified": "2026-12-01", "impressions": 30, "clicks": 1},
        "c": {"url": "https://ex.com/about/", "title": "About"}})
    ctx = Ctx(cfg=cfg, day=DAY, drafter=llm.Drafter(), log=lambda *a: None, deliver=False)
    out = comparison.run(ctx, cfg.sites[0])
    assert out == {"competitors": 0, "comparison_pages": 2, "stale": 1, "mode": "no_ai"}
    doc = store.read_json(store.data("comparison", "ex.com.json"), {})
    assert [p["url"] for p in doc["pages"]] == ["https://ex.com/trello-vs-asana/", "https://ex.com/best-tools-review/"]
    assert doc["pages"][0]["competitors"] == ["Trello"] and doc["pages"][0]["stale"] is True
    assert store.actions() == []


def test_alert_keeps_the_ga4_part_and_says_engines_are_not_used(tmp_path, monkeypatch):
    from aeo.modules import lost_citation
    monkeypatch.setattr(store, "ROOT", tmp_path)
    cfg = _cfg(tmp_path)
    monkeypatch.setattr(lost_citation, "ai_referrals", lambda ctx, site, day: {"line": "AI referrals: 3 sessions", "raised": [], "losses": 0})
    ctx = Ctx(cfg=cfg, day=DAY, drafter=llm.Drafter(), log=lambda *a: None, deliver=False)
    out = lost_citation.run(ctx, cfg.sites[0])
    assert out["skipped"] == "not used (owner decision)" and out["ai_referrals"] == "AI referrals: 3 sessions"
    assert any("not used (owner decision)" in r for r in store.read_jsonl(store.data("runlog.jsonl")) for r in [json.dumps(r)])


# ---------------- Reddit without AI ----------------

class _Resp:
    def __init__(self, status=200, data=None, text="", headers=None):
        self.status_code, self._data, self.text, self.headers = status, data, text, headers or {}
        self.ok = 200 <= status < 300

    def json(self):
        return self._data


def _listing(*posts):
    return {"data": {"children": [{"data": p} for p in posts]}}


def _post(title, hours=2, text="", sub="houseplants", **kw):
    return {"permalink": f"/r/{sub}/comments/{abs(hash(title)) % 99999}/x/", "created_utc": time.time() - hours * 3600,
            "subreddit": sub, "title": title, "selftext": text, "score": 2, "num_comments": 1, **kw}


@pytest.fixture
def reddit_home(tmp_path, monkeypatch):
    from aeo.modules import panel, reddit
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(reddit, "_token", lambda: None)
    monkeypatch.setattr(reddit.time, "sleep", lambda s: None)
    monkeypatch.setattr(reddit, "_PUBLIC", {"last": 0.0, "used": 0, "stopped": ""})
    monkeypatch.setattr(panel, "candidate_queries", lambda s, limit=60: [{"query": "pothos yellow leaves", "impressions": 400.0}])
    panel.save_registry(SITE, {"site": SITE.domain, "questions": [
        {"id": "q1", "text": "How often should I water a snake plant", "monitor": "buyer"}], "changes": [], "proposals": []})
    cfg = SimpleNamespace(ai_off=True, ai_decision="", owner="owner", repository="", live_engines=[], fixes_for=lambda s: [])
    return SimpleNamespace(reddit=reddit, ctx=Ctx(cfg=cfg, day=DAY, drafter=llm.Drafter(), log=lambda *a: None, deliver=False))


def test_reddit_lists_fresh_matching_threads_from_the_public_listing_with_no_drafts(reddit_home, monkeypatch):
    calls = []

    def get(url, params=None, headers=None, timeout=None, allow_redirects=True):
        calls.append((url, params, headers))
        return _Resp(200, _listing(
            _post("My pothos has yellow leaves, what now?", text="Lower leaves turning yellow."),
            _post("Can anyone recommend a low light plant?"),
            _post("Look at my monstera", hours=3),                       # matches nothing the buyers ask
            _post("Snake plant watering: how often?", hours=30),         # older than 24 hours
            _post("Weekly thread: show your plants"),                    # a megathread
            _post("NSFW pothos", over_18=True)))
    monkeypatch.setattr(reddit_home.reddit.requests, "get", get)
    out = reddit_home.reddit.run(reddit_home.ctx, SITE)
    assert out["targets"] == 2 and len(calls) == 1                     # one request per site, every subreddit joined
    url, params, headers = calls[0]
    assert url == "https://www.reddit.com/r/houseplants/new.json" and params["limit"] == 100
    ua = headers["User-Agent"]
    assert "aeo-engine" in ua and "never posts" in ua and "/u/" not in ua and "@" not in ua
    lines = out["post"]["lines"]
    assert any("yellow leaves" in l and "search query: pothos yellow leaves" in l for l in lines)
    assert not any(l.startswith("> ") for l in lines)                   # no draft: the owner writes the reply
    assert "write the reply yourself" in lines[1] and "asks for a recommendation" in lines[1]   # the skill's rank 1


def test_reddit_block_is_remembered_and_429_stops_the_run(reddit_home, monkeypatch):
    calls = []
    monkeypatch.setattr(reddit_home.reddit.requests, "get",
                        lambda *a, **k: calls.append(a) or _Resp(403, None, "<html>blocked by network security.</html>"))
    out = reddit_home.reddit.run(reddit_home.ctx, SITE)
    assert out["targets"] == 0 and "403 blocked" in out["skipped"] and len(calls) == 1
    other = Site(domain="ex.com", subreddits=["plants"])
    assert reddit_home.reddit.run(reddit_home.ctx, other)["targets"] == 0 and len(calls) == 1      # stopped for the run
    reddit_home.reddit._PUBLIC.update(stopped="", used=0)
    assert reddit_home.reddit.run(reddit_home.ctx, other)["targets"] == 0 and len(calls) == 1      # remembered for 7 days
    st = store.read_json(store.data("reddit", "public.json"), {})
    assert st["blocked"] == str(DAY)
    store.write_json(store.data("reddit", "public.json"), {"blocked": "2026-11-20"})
    reddit_home.reddit._PUBLIC.update(stopped="", used=0)
    monkeypatch.setattr(reddit_home.reddit.requests, "get", lambda *a, **k: calls.append(a) or _Resp(429))
    out = reddit_home.reddit.run(reddit_home.ctx, other)
    assert "429" in out["skipped"] and len(calls) == 2
    reddit_home.reddit.run(reddit_home.ctx, SITE)
    assert len(calls) == 2


def test_reddit_public_requests_are_paced(reddit_home, monkeypatch):
    waits = []
    monkeypatch.setattr(reddit_home.reddit.time, "sleep", waits.append)
    monkeypatch.setattr(reddit_home.reddit.requests, "get", lambda *a, **k: _Resp(200, _listing()))
    reddit_home.reddit.run(reddit_home.ctx, SITE)
    reddit_home.reddit.run(reddit_home.ctx, Site(domain="ex.com", subreddits=["plants"]))
    assert waits and waits[0] > 5.0


# ---------------- Tier A: the extractive quick answer ----------------

H1 = '<!-- wp:heading {"level":1} -->\n<h1>Pothos Care Basics</h1>\n<!-- /wp:heading -->\n\n'


def _p(text):
    return f"<!-- wp:paragraph -->\n<p>{text}</p>\n<!-- /wp:paragraph -->\n\n"


INTRO = _p("Have you ever looked at a drooping pothos and wondered what went wrong in its corner of the room?") + _p("Pothos plants are among the most popular houseplants in the world, and they forgive a lot of mistakes in "
           "bright kitchens and dim offices alike.") + _p(
    "Their trailing vines look good on shelves, in hanging baskets and on top of kitchen cabinets, and new cuttings "
    "root quickly in a small glass jar on a sunny windowsill.")
ANSWER = "Water a pothos every 1-2 weeks, when the top two inches of soil feel dry."
POTHOS = (H1 + INTRO + '<!-- wp:heading -->\n<h2>How often to water a pothos</h2>\n<!-- /wp:heading -->\n\n'
          + _p(f"{ANSWER} In winter the plant needs water less often because growth slows down.")
          + _p("Yellow leaves usually mean the soil stayed wet for too long after watering."))


def test_quick_answer_copies_page_sentences_and_passes_the_grounding_check():
    text, why, info = T.quick_answer(POTHOS, "How Often Should You Water a Pothos?", "how often to water pothos",
                                     ["how often water pothos"])
    assert why == "" and text.startswith(ANSWER)
    assert text in R.norm_text(R.page_text(POTHOS))                     # verbatim
    assert len(text.split()) <= T.QUICK_MAX_WORDS and 1 <= len(T.sentences(text)) <= 2
    assert T.grounding_problem(text, R.page_text(POTHOS), "How Often Should You Water a Pothos?", min_sentences=1) == ""
    assert info["section"] == "How often to water a pothos"
    placed, spot = T.place_summary(POTHOS, text)
    assert spot == "" and placed.index(T.SUMMARY_MARK) > placed.index("</h1>")


def test_quick_answer_skips_a_side_section_that_adds_its_own_topic():
    # the paragraph lacks one of the question's words, so only the section's heading can place it as the answer
    base = POTHOS.replace("In winter the plant needs water less often because growth slows down.", "In winter growth slows down.")
    q = ("How Often Should You Water a Pothos?", "how often to water pothos")
    assert T.quick_answer(base, *q)[0].startswith(ANSWER)
    side = base.replace("<h2>How often to water a pothos</h2>", "<h2>How often to water a pothos for decorating</h2>")
    assert T.quick_answer(side, *q)[0] == ""


def test_quick_answer_keeps_the_pages_own_typography():
    # the check runs on normalized text, but what goes on the page is the page's characters (en dash, curly quote)
    raw = POTHOS.replace(ANSWER, "Water a pothos every 1&#8211;2 weeks, when the top two inches of the plant’s soil "
                                 "feel <em>dry</em>.")
    text, why, _ = T.quick_answer(raw, "How Often Should You Water a Pothos?", "how often to water pothos")
    assert why == "" and text.startswith("Water a pothos every 1–2 weeks, when the top two inches of the plant’s soil feel dry.")
    assert "&#" not in text and "<" not in text
    assert R.norm_text(text) in R.norm_text(R.page_text(raw))
    placed, spot = T.place_summary(raw, text)
    assert spot == "" and "1–2" in placed


@pytest.mark.parametrize("wrap", [
    "<!-- wp:list -->\n<ul><li>{a}</li></ul>\n<!-- /wp:list -->\n\n",
    "<!-- wp:quote -->\n<blockquote class=\"wp-block-quote\"><p>{a}</p></blockquote>\n<!-- /wp:quote -->\n\n",
    "<div class=\"callout\"><p>{a}</p></div>\n\n",
    "<!-- wp:table -->\n<figure class=\"wp-block-table\"><table><tr><td>{a}</td></tr></table></figure>\n<!-- /wp:table -->\n\n",
    _p("{a} <a href=\"https://ex.com/meter\">See the meter</a>").replace("{a} <a", "Water a pothos every 1-2 weeks with <a")
    .replace("See the meter</a>", "a meter</a> when the top two inches of soil feel dry."),
    _p("I water a pothos every 1-2 weeks, when the top two inches of soil feel dry."),
    _p("Never water a pothos every 1-2 weeks when the top two inches of soil feel wet."),
    _p("Should you water a pothos every 1-2 weeks when the top two inches of soil feel dry?"),
    _p("Disclaimer: water a pothos every 1-2 weeks, as an Amazon Associate we may earn from soil sales."),
    _p("It is a myth that you must water a pothos every 1-2 weeks when the soil feels dry."),
    _p("Understanding how often to water a pothos is essential for anyone who wants the soil to feel dry."),
    _p("Describe how often you water a pothos every 1-2 weeks when the top two inches of soil feel dry."),
])
def test_quick_answer_never_copies_boxes_lists_quotes_links_or_unsafe_sentences(wrap):
    raw = H1 + INTRO + wrap.format(a=ANSWER)
    text, why, _ = T.quick_answer(raw, "How Often Should You Water a Pothos?", "how often to water pothos")
    assert text == "" and why


def test_quick_answer_needs_a_question_and_enough_shared_words():
    assert T.quick_answer(POTHOS, "Our Story", "")[1] == "the title asks no question"
    raw = H1 + INTRO + _p("Monstera plants climb moss poles when they get enough bright, indirect light every day.")
    assert T.quick_answer(raw, "How Often Should You Water a Pothos?", "how often to water pothos")[0] == ""


def test_tier_a_publishes_a_quick_answer_and_sends_a_ymyl_one_to_the_owner(home):
    home.cfg.ai_provider = "none"
    FakeWP.posts = {URL2: {"id": 12, "kind": "posts", "raw": POTHOS, "link": URL2, "title": "How Often Should You Water a Pothos?", "modified": ""},
                    URL3: {"id": 13, "kind": "posts", "raw": POTHOS.replace("Basics</h1>", "for Weight Loss</h1>"),
                           "link": URL3, "title": "Keto diet guide: how often to water a pothos?", "modified": ""}}
    _audit(home, [{"url": URL2, "title": "How Often Should You Water a Pothos?", "issues": [{"code": "no_direct_answer"}],
                   "question": "how often to water pothos", "impressions": 50},
                  {"url": URL3, "title": "Keto diet guide: how often to water a pothos?", "issues": [{"code": "no_direct_answer"}],
                   "question": "how often to water pothos", "impressions": 40}])
    d = Drafter()                                   # no provider: never asked
    ctx = Ctx(cfg=home.cfg, day=DAY, drafter=d, log=lambda *a: None, deliver=False)
    out = T.run(ctx, home.site, apply=True)
    assert d.calls == 0 and out.get("tier_a_live") == 1 and out["tier_a_quick_answer_tried"] == 2
    assert [pid for pid, _ in FakeWP.saves] == [12]
    saved = FakeWP.saves[0][1]
    assert f'<p class="{T.SUMMARY_MARK}">{ANSWER}' in saved and saved.index(T.SUMMARY_MARK) > saved.index("</h1>")
    [rec] = [r for r in T.history("ex.com") if r["fix"] == T.KIND]
    [e] = rec["edits"]
    assert e["type"] == "summary_added" and e["method"] == "extractive" and e["after"].startswith(ANSWER)
    assert rec["result"] == "live" and rec["backup"].endswith(".html.gz")
    [draft] = R.load("ex.com")
    assert draft["url"] == URL3 and draft["source"] == "tier a summary" and "copied word for word" in draft["why"]


def test_tier_a_quick_answer_failure_waits_30_days(home):
    home.cfg.ai_provider = "none"
    raw = H1 + INTRO + _p("Monstera plants climb moss poles when they get enough bright, indirect light every day.")
    FakeWP.posts = {URL2: {"id": 12, "kind": "posts", "raw": raw, "link": URL2, "title": "How Often Should You Water a Pothos?", "modified": ""}}
    _audit(home, [{"url": URL2, "title": "How Often Should You Water a Pothos?", "issues": [{"code": "no_direct_answer"}],
                   "question": "how often to water pothos", "impressions": 50}])
    ctx = Ctx(cfg=home.cfg, day=DAY, drafter=Drafter(), log=lambda *a: None, deliver=False)
    T.run(ctx, home.site, apply=True)
    assert FakeWP.saves == [] and "ex.com/blog/other-tools" in T.summary_failures("ex.com", DAY)
    assert not [c for c in T.candidates(home.site, DAY) if c["url"] == URL2]


# ---------------- time: report-only sites read no revisions ----------------

@pytest.mark.parametrize("mod", ["prune", "consolidate"])
def test_report_only_sites_read_no_revisions(tmp_path, monkeypatch, mod):
    from aeo import wp as wpmod
    from aeo.modules import consolidate, prune
    m = {"prune": prune, "consolidate": consolidate}[mod]
    monkeypatch.setattr(store, "ROOT", tmp_path)
    cfg = _cfg(tmp_path)
    monkeypatch.setattr(wpmod, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(wpmod, "WordPress", lambda d: SimpleNamespace())
    base = {"share": 0.2, "blockers": [], "skipped": {}, "edit_review": ["https://ex.com/a/"]}
    monkeypatch.setattr(m, "plan", lambda *a, **k: {**base, "picks": [], "utility": [], "merges": [], "clusters": []})
    monkeypatch.setattr(prune, "review_posts", lambda *a, **k: pytest.fail("a report-only site's revisions were read"))
    ctx = Ctx(cfg=cfg, day=DAY, drafter=llm.Drafter(), log=lambda *a: None, deliver=False)
    out = m.run(ctx, cfg.sites[0], apply=True)
    assert "revision_review" not in out



def _h2(text):
    return f"<!-- wp:heading -->\n<h2>{text}</h2>\n<!-- /wp:heading -->\n\n"


def test_quick_answer_grounds_against_its_paragraph_not_a_heading_run_into_it():
    # the whole page's text runs "... Garmin Fenix 8" (a heading) into the next sentence: the copy is still verbatim
    raw = (H1.replace("Pothos Care Basics", "Apple Watch vs Garmin") + INTRO + _h2("Apple Watch Ultra vs Garmin Fenix 8")
           + _p("The Garmin Fenix lasts far longer on one charge than the Apple Watch Ultra, which suits long hikes and races."))
    title = "Apple Watch vs Garmin: Which Smartwatch Should You Buy?"
    text, why, info = T.quick_answer(raw, title, "apple watch vs garmin")
    assert why == "" and text.startswith("The Garmin Fenix lasts far longer") and info["overlap"] == "3/3"
    assert T.grounding_problem(text, R.page_text(raw), title, min_sentences=1)      # the old check: a false alarm
    para = "The Garmin Fenix lasts far longer on one charge than the Apple Watch Ultra, which suits long hikes and races."
    assert T.grounding_problem(text, para, title, min_sentences=1) == ""


def test_quick_answer_skips_a_fact_from_a_side_section():
    # "Humidity Needs" answers another question than the care guide the title promises; "Quick answer" announces one
    filler = _p("More text about many kinds of plants that people keep at home in pots and in hanging baskets.")
    side = _h2("Philodendron Red Emerald Humidity Needs") + _p(
        "A red emerald philodendron grows aerial roots faster when the humidity stays above 60 percent.")
    title = "Philodendron Red Emerald Care: The Complete Guide"
    raw = H1 + INTRO + filler + side
    assert T.quick_answer(raw, title, "philodendron red emerald care")[0] == ""
    lead = _h2("Quick answer") + _p("Philodendron red emerald care comes down to bright indirect light, a chunky mix and "
                                    "water when the top inch dries.")
    text, why, info = T.quick_answer(H1 + INTRO + filler + lead + side, title, "philodendron red emerald care")
    assert why == "" and text.startswith("Philodendron red emerald care comes down") and info["section"] == "Quick answer"


@pytest.mark.parametrize("step", ["compare", "reddit", "refresh", "demand", "gsc"])
def test_partly_ai_steps_say_once_what_is_not_used_and_run_the_rest(tmp_path, monkeypatch, step):
    from aeo import cli
    monkeypatch.setattr(store, "ROOT", tmp_path)
    cfg = _cfg(tmp_path)
    ran = []
    monkeypatch.setitem(cli.PER_SITE, step, lambda ctx, site, **k: ran.append(site.domain) or {})
    for name in ("refresh", "demand"):
        monkeypatch.setattr(getattr(cli, name), "run", lambda ctx, site, **k: ran.append(site.domain) or {})
    lines = []
    ctx = Ctx(cfg=cfg, day=DAY, drafter=llm.Drafter(), log=lines.append, deliver=False)
    cli.run_step(step, ctx, list(cfg.sites), SimpleNamespace())
    assert ran == ["ex.com"]
    assert len([l for l in lines if "not used (owner decision" in l]) == 1 and lines[0].startswith(f"{step}: ") and "the rest runs" in lines[0]


def test_dashboard_leads_the_ai_group_with_keyless_measures():
    js = (ROOT / "aeo" / "dashboard" / "app.js").read_text(encoding="utf-8")
    assert "const hasAnswers = () => !aiOff() &&" in js and "citations: () => !aiOff() &&" in js
    workspaces = (ROOT / "aeo" / "dashboard" / "growth.js").read_text(encoding="utf-8")
    assert '"ai","answers","citations"' in workspaces          # AI visibility (GA4, Bing AI, crawlers) first
    assert "!i.not_used && i.group !== \"AI answers\"" in js
