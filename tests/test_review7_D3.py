"""Review 7, group D3: lost-citation alerts (escalation without a flag, the page that lost the citation, no schema or
recency asks) and SEO opportunities (Bing page mapping, new-page candidates, question values, video demand, the
12-line post). No network: page fetches are faked."""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import store
from aeo.config import Site, norm_url
from aeo.modules import Ctx
from aeo.searchdata import SearchData

DAY = date(2026, 12, 1)
SITE = Site(domain="plantastichaven.com", name="PlantasticHaven", topics=["houseplant care"])
P = "https://plantastichaven.com"


def ctx(day=DAY):
    c = SimpleNamespace(fixes_for=lambda site: [], owner="owner", repository="", live_engines=[], daily_answer_budget=160,
                        sites=[SITE], questions_per_site=20)
    return Ctx(cfg=c, day=day, drafter=SimpleNamespace(available=False), log=lambda *a: None, deliver=False)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


# ---------------- lost citations ----------------

def _registry(questions):
    from aeo.modules.panel import save_registry
    save_registry(SITE, {"site": SITE.domain, "created": "2026-10-01", "proposals": [], "run_notes": [], "changes": [],
                         "questions": [{"id": qid, "text": text, "monitor": "buyer", "added": "2026-10-01", "source": "test"}
                                       for qid, text in questions]})


def _answer(day, qid, engine, named=False, cites=("https://gardenmag.com/plants/",)):
    return {"qid": qid, "engine": engine, "question": f"question {qid}", "created": f"{day}T07:00:00+00:00",
            "text": "PlantasticHaven says water weekly." if named else "Water weekly.",
            "citations": [{"url": u, "title": ""} for u in cites]}


def _write_answers(rows):
    by_day = {}
    for r in rows:
        by_day.setdefault(r["created"][:10], []).append(r)
    for d, rs in by_day.items():
        store.append_jsonl(store.data("answers", SITE.domain, f"{d}.jsonl"), rs)


def test_name_rate_drop_without_a_flag_sends_the_dm_instead_of_crashing(home):
    """Finding 4 (a): the first absent day of a broad ChatGPT loss raises no stable-loss flag, but the name rate
    halved: the run used to raise IndexError on flags[0] after posting, and the owner DM was never sent."""
    from aeo.modules import lost_citation
    _registry([("q1", "question q1"), ("q2", "question q2"), ("q3", "question q3")])
    rows = [_answer(DAY - timedelta(days=d), q, "chatgpt", named=True) for d in range(1, 11) for q in ("q1", "q2", "q3")]
    rows += [_answer(DAY, q, "chatgpt") for q in ("q1", "q2", "q3")]
    _write_answers(rows)
    out = lost_citation.run(ctx(), SITE)
    # review 8 item 16: the post names the drop the DM escalates, never "nothing today"
    assert out["flags"] == 0 and out["post"]["lines"][1:3] == [
        "*Do next*", '1. owner: review ChatGPT\'s answers to "question q1" and 2 more: named in the prior 7 days, not today']
    dm = out["dm"]["lines"]
    assert dm[0] == "ChatGPT name rate 0% today vs 100% last week"
    assert dm[2] == 'Do: review ChatGPT\'s answers to "question q1" and 2 more: named in the prior 7 days, not today'


def test_name_rate_drop_after_the_loss_was_alerted_still_sends_the_dm(home):
    """Finding 4 (b): the stable loss was alerted yesterday, so already_alerted removes every flag, while the ChatGPT
    name rate is still below half of last week's."""
    from aeo.modules import lost_citation
    _registry([("q1", "question q1"), ("q2", "question q2"), ("q3", "question q3")])
    rows = [_answer(DAY - timedelta(days=d), q, "chatgpt", named=d >= 4) for d in range(0, 11) for q in ("q1", "q2", "q3")]
    _write_answers(rows)
    since = str(DAY - timedelta(days=3))
    store.add_alerts(SITE.domain, [{"date": str(DAY - timedelta(days=1)), "type": t, "qid": q, "engine": "chatgpt",
                                    "since": since, "status": "open"} for q in ("q1", "q2", "q3") for t in ("LOST NAME", "TAKEOVER")])
    out = lost_citation.run(ctx(), SITE)
    assert out["flags"] == 0 and out["dm"] is not None
    assert out["dm"]["lines"][0] == "ChatGPT name rate 0% today vs 57% last week"
    assert out["dm"]["lines"][2].startswith('Do: review ChatGPT\'s answers to "question q1" and 2 more')


def test_rate_drop_action_without_a_dropped_question():
    from aeo.modules.lost_citation import rate_drop_action
    y = [{"qid": "q4", "question": "question q4", "named": False}]
    b = [{"qid": "q1", "question": "question q1", "named": True}]
    # review 8 item 16: the Alert log holds no answers; the fallback names today's questions and, given, their file
    assert rate_drop_action(y, b) == 'review today\'s 1 ChatGPT answer (0 name us), to "question q4"'
    assert rate_drop_action(y, b, "data/answers/x.com/2026-12-01.jsonl").endswith(': data/answers/x.com/2026-12-01.jsonl')


def test_the_fix_inspects_the_page_cited_before_the_loss_not_a_title_match(home, monkeypatch):
    """Finding 44: a stable loss spans several sampled days, so the 7 days before Y held only absent answers and the
    fix diagnosed whichever page matched the question's title instead of the page that lost the citation."""
    from aeo.modules import lost_citation
    lost = f"{P}/watering-needs-of-philodendrons/"
    bait = f"{P}/philodendron-watering-schedule/"
    store.write_json(store.data("audit", f"{SITE.domain}.json"), {
        norm_url(lost): {"url": lost, "title": "Watering needs of philodendrons", "kind": "article"},
        norm_url(bait): {"url": bait, "title": "How often to water philodendron: a schedule", "kind": "article"}})
    _registry([("q1", "how often to water philodendron")])
    rows = [_answer(DAY - timedelta(days=d), "q1", "gemini", cites=(lost,)) for d in (20, 17, 14, 11)]
    rows += [_answer(DAY - timedelta(days=d), "q1", "gemini", cites=("https://rival.com/water/",)) for d in (8, 4, 0)]
    _write_answers(rows)
    seen = []
    monkeypatch.setattr(lost_citation, "fetch_page", lambda url: SimpleNamespace(url=url))
    monkeypatch.setattr(lost_citation, "page_gaps", lambda ours, theirs, q: seen.append(ours["url"]) or ["a comparison table"])
    out = lost_citation.run(ctx(), SITE)
    assert out["counts"] == {"LOST CITE": 1}
    assert out["post"]["lines"][2].startswith(f"1. agent: edit {lost}: add a comparison table")
    assert seen == [lost]


def test_cited_before_prefers_the_flag_engine_then_the_newest_citation():
    from aeo.modules.lost_citation import cited_before
    a, b, c = (f"{P}/{x}/" for x in "abc")
    hist = [_answer(date(2026, 11, 10), "q1", "perplexity", cites=(c,)), _answer(date(2026, 11, 12), "q1", "gemini", cites=(a,)),
            _answer(date(2026, 11, 15), "q1", "gemini", cites=(b,)), _answer(date(2026, 11, 25), "q1", "gemini", cites=(c,)),
            _answer(date(2026, 11, 14), "q2", "gemini", cites=(f"{P}/other/",))]
    flag = {"qid": "q1", "engine": "gemini", "since": "2026-11-20"}
    assert cited_before(SITE, flag, hist) == [b, a, c]       # the 11-25 citation is after the loss began


def test_page_gaps_never_ask_for_faq_or_howto_schema_or_a_new_date():
    """Finding 25: a cited rival page with FAQPage/HowTo markup and a newer date produced "add FAQPage/HowTo schema"
    and "recency (updated X vs Y)", which the standup then closed as a retired ask."""
    from aeo.compare import page_gaps
    from aeo.page import parse
    html = ("<html><head><title>Water</title><script type='application/ld+json'>"
            '{"@context":"https://schema.org","@graph":[{"@type":"FAQPage","mainEntity":[]},{"@type":"HowTo","name":"x"},'
            '{"@type":"Article","dateModified":"2026-11-28"}]}</script></head>'
            "<body><main><h1>Water</h1><p>Water a philodendron every 7 to 10 days.</p></main></body></html>")
    theirs = parse("https://rival.com/water/", html)
    assert theirs.has_type("FAQPage") and theirs.has_type("HowTo") and theirs.modified.startswith("2026-11-28")
    ours = {"url": f"{P}/water/", "intro": "Water a philodendron every 7 to 10 days.", "types": ["Article"],
            "modified": "2025-01-01", "words": 900, "stats": 3, "faq": 0, "tables": 0, "lists": 2}
    gaps = page_gaps(ours, theirs, "how often to water philodendron")
    assert not [g for g in gaps if "schema" in g.lower() or "faq" in g.lower() or "recency" in g.lower() or "updated" in g]


# ---------------- SEO opportunities ----------------

def _q(page, query, impressions, position, clicks=0):
    return {"page": page, "query": query, "clicks": clicks, "impressions": impressions, "position": position}


def _b(query, impressions, position, page=None):
    row = {"query": query, "clicks": 0, "impressions": impressions, "position": position}
    return {**row, "page": page} if page else row


def test_a_query_that_ranks_or_is_not_a_question_is_never_a_new_page(home):
    """Finding 26: a long non-question Bing query the site ranks 5.5 for became the site's new-page candidate."""
    from aeo.modules import opportunities as O
    sd = SearchData(domain="x.com", bing_queries=[
        _b("read more about construction software body may indicate your ideal weight", 82, 5.5),   # ranks, no question
        _b("construction software body weight calculator for builders on site", 90, 40.0),           # no question form
        _b("how often should a snake plant be watered in winter", 70, 12.0),                         # a question that ranks
        _b("why do snake plant leaves split down the middle", 60, 38.0)])                            # the only real gap
    gaps = [i for i in O.find(SITE, sd, {}, {}) if i["type"] == "gap"]
    assert [g["query"] for g in gaps] == ["why do snake plant leaves split down the middle"]


def test_the_new_page_window_starts_only_when_the_candidate_is_raised(home, monkeypatch):
    """Finding 26: the 30-day new-page slot was used up even when the candidate never reached the owner (not among
    the 3 items that become actions)."""
    from aeo.modules import opportunities as O
    striking = [_q(f"https://x.com/s{i}/", f"snake plant care tip {i}", 1000, 5.0) for i in range(3)]
    gap = _q("https://x.com/monstera/", "why do snake plant leaves split", 100, 40.0)
    audit = {"x.com/monstera": {"url": "https://x.com/monstera/", "title": "Monstera care", "kind": "article"}}
    store.write_json(store.data("audit", f"{SITE.domain}.json"), audit)
    monkeypatch.setattr(O, "load_search", lambda d: SearchData(domain=d, queries=striking + [gap]))
    out = O.run(ctx(), SITE)
    saved = store.read_json(store.data("opportunities", f"{SITE.domain}.json"))
    assert out["counts"]["gap"] == 1 and saved["last_new_page"] == ""
    assert not [a for a in store.actions() if "new page" in str(a)]
    monkeypatch.setattr(O, "load_search", lambda d: SearchData(domain=d, queries=[gap]))
    out = O.run(ctx(DAY + timedelta(days=7)), SITE)
    saved = store.read_json(store.data("opportunities", f"{SITE.domain}.json"))
    assert saved["last_new_page"] == str(DAY + timedelta(days=7))
    assert out["post"]["lines"][1].startswith('1. owner: decide: a new page for "why do snake plant leaves split"')


def test_bing_questions_go_to_the_page_bing_ranks_not_a_title_match():
    """Finding 27: Bing rows lost their page and were matched by title, so Pinterest questions went to the YouTube
    page while Bing ranks the Pinterest page for them."""
    from aeo.modules import opportunities as O
    pin, yt = "https://x.com/affiliate-marketing-on-pinterest/", "https://x.com/how-to-use-youtube-for-affiliate-marketing/"
    audit = {norm_url(pin): {"url": pin, "title": "Affiliate marketing on Pinterest", "kind": "article"},
             norm_url(yt): {"url": yt, "title": "How to earn money from affiliate links", "kind": "article"}}
    sd = SearchData(domain="x.com",
                    bing_queries=[_b("how to earn money on pinterest affiliate links", 50, 7.0),
                                  _b("how to earn from pinterest affiliate links", 30, 9.0)],
                    bing_page_queries=[{"page": pin, "query": "how to earn money on pinterest affiliate links", "clicks": "0",
                                        "impressions": "50", "position": "7.0"}],
                    queries=[_q(pin, "how to earn from pinterest affiliate links", 20, 11.0)])
    groups = [i for i in O.find(SITE, sd, audit, {}) if i["type"] == "questions"]
    assert [(g["page"], sorted(g["queries"])) for g in groups] == [
        (pin, ["how to earn from pinterest affiliate links", "how to earn money on pinterest affiliate links"])]
    assert groups[0]["impressions"] == 100     # Search Console 20 + Bing 30 + Bing 50, one page


def test_a_bing_query_search_console_already_handles_is_counted_once():
    from aeo.modules import opportunities as O
    a = "https://x.com/snake-plant-water/"
    sd = SearchData(domain="x.com", queries=[_q(a, "how often to water a snake plant", 300, 6.0)],
                    bing_queries=[_b("how often to water a snake plant", 80, 30.0)])
    items = O.find(SITE, sd, {norm_url(a): {"url": a, "title": "Snake plant watering", "kind": "article"}}, {})
    assert [i["type"] for i in items] == ["striking"]


def test_questions_on_page_one_are_valued_and_a_zero_gain_is_unvalued(home, monkeypatch):
    """Finding 46: questions were valued as the gain to position 10, so every group on page 1 read "+0 clicks"."""
    from aeo.modules import opportunities as O
    climb, attic = "https://x.com/can-mice-climb-walls/", "https://x.com/mice-in-attic/"
    sd = SearchData(domain="x.com", queries=[_q(attic, "how to get mice out of the attic", 60, 36.9)],
                    bing_queries=[_b("can mice climb walls", 113, 5.6)],      # Bing: no striking item covers it
                    bing_page_queries=[{"page": climb, "query": "can mice climb walls", "impressions": "113", "position": "5.6"}])
    items = {i["page"]: i for i in O.find(SITE, sd, {}, {}) if i["type"] == "questions"}
    assert items[climb]["impact"] == round(113 * (O.expected_ctr(3) - O.expected_ctr(5.6)), 1) == 6.8
    assert items[attic]["impact"] == round(60 * (O.expected_ctr(10) - O.expected_ctr(36.9)), 1)
    assert items[climb]["impact"] > items[attic]["impact"]
    assert O.question_gain(3.4, 500) == 0.0
    flat = "https://x.com/flat/"
    monkeypatch.setattr(O, "load_search", lambda d: SearchData(domain=d, queries=[_q(flat, "can mice climb glass walls", 50, 3.4)]))
    out = O.run(ctx(), SITE)
    line = out["post"]["lines"][1]
    assert line.startswith("1. agent: add a specific answer") and line.endswith("· unvalued") and "+0" not in line


def test_videos_need_demand_and_a_visual_task(home, monkeypatch):
    """Finding 45: any "how to" with 1-7 impressions became an owner action to record a video."""
    from aeo.modules import opportunities as O
    assert not O.VISUAL.search("how to find destiny number") and not O.VISUAL.search("how to write a paper on historical event")
    assert O.VISUAL.search("how to repot a philodendron") and O.VISUAL.search("pruning spider plant")
    page = "https://x.com/repot/"
    sd = SearchData(domain="x.com", queries=[
        _q(page, "how to repot a philodendron", 500, 45.0),               # most demand, but the page does not show
        _q(page, "repot philodendron step by step", 40, 9.0),             # worth a video
        _q("https://x.com/prune/", "how to prune a pothos", 7, 21.7),     # too few impressions
        _q("https://x.com/destiny/", "how to find destiny number", 400, 6.0)])
    vids = O.videos(sd, {}, set(), floor=True)
    assert [(v["page"], v["query"]) for v in vids] == [(page, "repot philodendron step by step")]
    monkeypatch.setattr(O, "load_search", lambda d: SearchData(domain=d, queries=[
        _q("https://x.com/prune/", "how to prune a pothos", 7, 21.7), _q("https://x.com/d/", "how to find destiny number", 4, 82.0)]))
    out = O.run(ctx(), SITE)
    assert out["counts"]["video"] == 0 and not [l for l in out["post"]["lines"] if "record a short video" in l]
    assert not [a for a in store.actions() if "video" in str(a)]


def test_the_post_keeps_its_details_link_with_a_video_line(home, monkeypatch):
    """Finding 47: Do next (3) + the video line + summary + Why + 5 why rows + Details made 13 lines, and the 12-line
    cap cut the Details link."""
    from aeo.modules import opportunities as O
    rows = [_q(f"https://x.com/p{i}/", f"snake plant care tip {i}", 500 + i, 6.0) for i in range(9)]
    rows.append(_q("https://x.com/repot/", "repot a snake plant step by step", 80, 8.0))
    monkeypatch.setattr(O, "load_search", lambda d: SearchData(domain=d, queries=rows))
    lines = O.run(ctx(), SITE)["post"]["lines"]
    assert len(lines) <= 12 and lines[-1].startswith("Details → data/opportunities/plantastichaven.com.json")
    assert lines[4].startswith("4. owner: record a short video answering \"repot a snake plant step by step\"")
    assert sum(1 for l in lines if l.startswith("• ")) == 4
