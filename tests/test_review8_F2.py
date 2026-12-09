"""Review 8, group F2: owner evidence counts as published only where the refresh puts it (item 2), a new-page gap in
the 90-day plan is the owner's call (3), opportunities and triage report every current finding so resolved asks
close and reworded ones stay one row (4), only the owner's own close leaves the SEO fields to them (5), the hold
docs name spam updates and data days (12), and the rate-drop DM and post point at the drop (15, 16).
No network: page fetches and HTTP calls are faked."""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from aeo import cli, store
from aeo.config import Site, exact_key
from aeo.http import Fetched
from aeo.modules import Ctx
from aeo.modules import refresh as R
from aeo.searchdata import SearchData
from tests.test_content_2026 import DAY, SITE, URL, WP, _approved, _publishing, ctx
from tests.test_refresh import CLASSIC, GUTENBERG, SITE_URLS

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = SITE.domain
P = "https://plantastichaven.com"
FT = "Final takeaway"          # GUTENBERG: "Most philodendrons do best in bright indirect light, and getting ..."
WHY = "Why light matters so much for philodendrons"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


def octx(day=DAY, owner="owner"):
    c = SimpleNamespace(fixes_for=lambda site: [], owner=owner, repository="", live_engines=[], daily_answer_budget=160,
                        sites=[SITE], questions_per_site=20)
    return Ctx(cfg=c, day=day, drafter=SimpleNamespace(available=False), log=lambda *a: None, deliver=False)


# ---------------- item 2: owner evidence is in the post only right under its heading ----------------

def _evidence(*pairs) -> dict:
    asks = [{"id": f"e{i}", "kind": "experience", "anchor": a, "ask": "?"} for i, (a, _) in enumerate(pairs, 1)]
    return R.with_evidence({"evidence_needed": asks,
                            "approved": {"fact_checked": True, "evidence": {f"e{i}": t for i, (_, t) in enumerate(pairs, 1)}}})


@pytest.mark.parametrize("answer", ["bright indirect light", "Most philodendrons do best in bright indirect light"])
def test_short_evidence_the_section_already_says_is_not_taken_as_published(answer):
    """The section's own paragraph holds the owner's short answer (or starts with it): that is not a past publish."""
    spec = _evidence((FT, answer))
    assert answer in GUTENBERG and not R.already_in(GUTENBERG, spec)
    done = R.apply_refresh(GUTENBERG, spec, SITE_URLS).raw
    assert R.already_in(done, spec)


def test_several_answers_under_one_heading_are_recognised_once_published():
    spec = _evidence((FT, "East window, 3 ft.\n\nNew leaves since October."), (FT, "40%"), (WHY, "200 fc at noon"))
    assert not R.already_in(GUTENBERG, spec)
    done = R.apply_refresh(GUTENBERG, spec, SITE_URLS).raw
    assert R.already_in(done, spec)
    assert not R.already_in(done, _evidence((FT, "40%"), (WHY, "philodendron")))     # 'philodendron' is not its own paragraph


def test_classic_content_evidence_counts_only_as_its_own_paragraph():
    anchor, said = "Why air conditioning stresses houseplants", "Keep pots at least a few feet from the vent."
    spec = _evidence((anchor, said))
    assert said in CLASSIC and not R.already_in(CLASSIC, spec)
    done = R.apply_refresh(CLASSIC, spec, SITE_URLS).raw
    assert R.already_in(done, spec)


def test_a_follow_up_whose_short_answer_the_section_already_holds_is_saved(home, monkeypatch):
    """The reproduction: approve a follow-up with a short answer its section already contains; it used to be marked
    published with nothing saved, and the owner was never asked again."""
    wp = WP({3426: (URL, GUTENBERG)})
    _publishing(monkeypatch, wp)
    rec = R.add(DOMAIN, {"url": URL, "post_id": 3426, "ops": [],
                         "evidence_needed": [{"id": "e1", "kind": "experience", "anchor": FT, "ask": "?"}]}, DAY, "evidence follow-up")
    note = json.dumps({"fact_checked": True, "evidence": {"e1": "bright indirect light"}})
    assert R.decide(rec["id"], "approve", DAY, note=note).endswith("approved")
    out = R.run(ctx(), SITE, apply=True)
    r = R.find(rec["id"])[2]
    assert out["published"] == 1 and wp.saved == [3426] and r["result"]["status"] == "live"
    assert "<!-- wp:paragraph -->\n<p>bright indirect light</p>" in wp.posts[3426][1]


# ---------------- item 3: a new-page gap in the plan is the owner's ----------------

def test_a_new_page_gap_in_the_plan_is_the_owners_call(home):
    from aeo.modules import plan
    gap_action = 'decide: a new page for "why do snake plant leaves split" only if you have first-hand material for it'
    store.write_json(store.data("opportunities", f"{DOMAIN}.json"), {"updated": str(DAY), "items": [
        {"type": "gap", "page": "", "query": "why do snake plant leaves split", "impressions": 400, "position": 40.0,
         "impact": 7.2, "action": gap_action},
        {"type": "striking", "page": f"{P}/a/", "query": "snake plant care", "impressions": 100, "position": 6.0, "impact": 3.0,
         "action": 'answer "snake plant care" directly in the section that covers it'}]})
    out = plan.run(octx(owner="sam"), SITE)
    gaps = {g["type"]: g for g in store.read_json(store.data("plan", f"{DOMAIN}.json"))["gaps"]}
    assert gaps["gap"]["owner"] == "sam" and gaps["striking"]["owner"] == "agent"
    assert [l for l in out["post"]["lines"] if l.startswith(("1. sam: decide: a new page", "2. sam: decide: a new page"))]


# ---------------- item 4: opportunities and triage report every current finding ----------------

MON = date(2026, 12, 7)


def _q(page, query, impressions, position, clicks=0):
    return {"page": page, "query": query, "clicks": clicks, "impressions": impressions, "position": position}


def _long_titles(n: int) -> dict:
    return {f"plantastichaven.com/t{i}": {"url": f"{P}/t{i}/", "kind": "article", "issues": [{"code": "title_length"}],
                                          "title": f"Running shoe model number {i} reviewed in depth this year | Brand"}
            for i in range(n)}


def _opportunities(monkeypatch, day, titles: int, queries: list, bing: list):
    from aeo.modules import opportunities as O
    store.write_json(store.data("audit", f"{DOMAIN}.json"), _long_titles(titles))
    monkeypatch.setattr(O, "load_search", lambda d: SearchData(domain=d, queries=queries, bing_queries=bing))
    current: dict = {}
    res = cli.run_step("opportunities", octx(day), [SITE], SimpleNamespace(), current)
    return res[DOMAIN], current, store.sweep(current, day)


def _seo(status="open") -> dict:
    return {a["source"]: a for a in store.actions() if a["source"].startswith("seo:") and a["status"] == status}


WEEK1 = [_q(f"{P}/a/", "snake plant care tip", 1000, 5.0),
         _q(f"{P}/q/", "how often should you water a snake plant", 60, 25.0),
         _q(f"{P}/repot/", "repot snake plant", 80, 18.0)]
GAP = [{"query": "why do snake plant leaves split down the middle", "clicks": 0, "impressions": 60, "position": 38.0}]


def test_opportunities_keep_one_row_per_finding_and_close_what_is_gone(home, monkeypatch):
    """The reproduction: the template count and the question count change between Mondays, and the striking query
    reaches the top 3. Each reworded ask used to open a second row, and the resolved one stayed open."""
    _opportunities(monkeypatch, MON, 12, WEEK1, GAP)
    first = _seo()
    assert sorted(first) == ["seo:gap", "seo:questions", "seo:striking", "seo:template", "seo:video"]
    week2 = [_q(f"{P}/a/", "snake plant care tip", 1000, 2.0),                        # now top 3: no longer striking
             _q(f"{P}/q/", "how often should you water a snake plant", 60, 25.0),
             _q(f"{P}/q/", "how much light does a snake plant need indoors", 50, 30.0),
             _q(f"{P}/repot/", "repot snake plant", 80, 18.0)]
    res, current, swept = _opportunities(monkeypatch, MON + timedelta(days=7), 11, week2, GAP)
    now = _seo()
    assert sorted(now) == ["seo:gap", "seo:questions", "seo:template", "seo:video"]
    assert len([a for a in store.open_actions(DOMAIN)]) == 4                       # no second template or questions row
    for src in ("seo:template", "seo:questions", "seo:gap", "seo:video"):
        assert now[src]["id"] == first[src]["id"]
    assert "fixes 11 titles" in now["seo:template"]["action"]                     # v14 (C24.J): the row takes the current wording
    assert "fixes 12 titles" in now["seo:template"]["history"][-1]["action"]     # ...and keeps the old one in its history
    gone = _seo("done")["seo:striking"]
    assert gone["id"] == first["seo:striking"]["id"] and swept == 1
    assert gone["evidence"].endswith(f"done: not re-detected on {MON + timedelta(days=7)}")
    assert "current_keys" not in res and ("seo:decay", DOMAIN) not in current    # no snapshot: decay not evaluated


def test_opportunities_adopt_rows_raised_before_stable_keys(home, monkeypatch):
    """Rows raised with text keys (old wording, other counts) are re-keyed, not swept as gone; a twin is closed as the
    same finding; a decay ask the run could not evaluate stays open."""
    old = MON - timedelta(days=7)
    t1, _ = store.add_action(DOMAIN, 'drop "| Brand" from the SEO title template (fixes 15 titles over 65 characters at once)',
                             "seo:template", "Eng", when=old)
    t2, _ = store.add_action(DOMAIN, 'drop "| Brand" from the SEO title template (fixes 14 titles over 65 characters at once)',
                             "seo:template", "Eng", when=old)
    s1, _ = store.add_action(DOMAIN, 'answer "snake plant care tip" in its own H2 with a 40-60 word direct answer, and use the '
                             "query in the title on /a/", "seo:striking", "agent", link=f"{P}/a/", when=old)
    d1, _ = store.add_action(DOMAIN, "refresh: clicks 40 → 10; check the facts on /old/", "seo:decay", "agent",
                             link=f"{P}/old/", when=old)
    _opportunities(monkeypatch, MON, 12, WEEK1, GAP)
    rows = {a["id"]: a for a in store.actions()}
    assert rows[t2["id"]]["status"] == "open" and rows[t2["id"]]["key"].startswith("seo template")
    assert rows[t1["id"]]["status"] == "done" and rows[t1["id"]]["evidence"].endswith(f"same finding as #{t2['id']}")
    assert rows[s1["id"]]["status"] == "open" and rows[s1["id"]]["key"].startswith("seo striking")
    assert rows[d1["id"]]["status"] == "open"
    assert len([a for a in store.open_actions(DOMAIN) if a["source"] in ("seo:template", "seo:striking")]) == 2


def _triage_home(monkeypatch, audit: dict, bing_issues=()):
    from aeo.modules import triage
    store.write_json(store.data("audit", "example.com.json"), audit)
    f = store.data("search", "example.com")
    f.mkdir(parents=True, exist_ok=True)
    (f / "gsc_pages.csv").write_text("page,clicks,impressions,position\nhttps://example.com/b/,4,90,8\n", encoding="utf-8")
    monkeypatch.setattr(triage, "load_search", lambda d: SearchData(domain=d, bing_issues=list(bing_issues)))
    monkeypatch.setattr(triage, "fetch_as", lambda *a, **k: Fetched(url=a[0], status=0, error="offline"))
    monkeypatch.setattr(triage, "live_check", lambda urls: {})                 # Bing's codes cannot be re-checked


def _a(url, status=200, issues=()):
    return {"url": url, "status": status, "issues": [{"code": c, "message": c} for c in issues], "checked": "2026-12-01"}


def _triage(day):
    current: dict = {}
    cli.run_step("triage", octx(day), [Site(domain="example.com", name="E")], SimpleNamespace(), current)
    return current, store.sweep(current, day)


def test_triage_closes_fixed_urls_and_keeps_unverified_5xx(home, monkeypatch):
    broken = {f"example.com/s{i}": _a(f"https://example.com/s{i}/", status=500) for i in range(3)}
    _triage_home(monkeypatch, {"example.com/b": _a("https://example.com/b/", issues=["noindex"]), **broken})
    current, _ = _triage(MON)
    keys = {a["key"]: a for a in store.open_actions("example.com")}
    assert set(keys) == {f"triage-{exact_key('https://example.com/b/')}", "triage-5xx"}
    assert f"triage-{exact_key('https://example.com/b/')}" in current[("triage", "example.com")]
    # a week later /b/ is indexable again; the 5xx URLs are only in Bing's old crawl and cannot be re-checked
    _triage_home(monkeypatch, {"example.com/b": _a("https://example.com/b/")},
                 bing_issues=[{"url": f"https://example.com/s{i}/", "http_code": "500", "issues": "5xx"} for i in range(3)])
    current, swept = _triage(MON + timedelta(days=7))
    assert swept == 1 and [a["key"] for a in store.open_actions("example.com")] == ["triage-5xx"]
    # today's crawl reads them 200: the site-level ask is gone too
    _triage_home(monkeypatch, {"example.com/b": _a("https://example.com/b/"),
                               **{f"example.com/s{i}": _a(f"https://example.com/s{i}/") for i in range(3)}})
    current, swept = _triage(MON + timedelta(days=14))
    assert swept == 1 and store.open_actions("example.com") == [] and current[("triage", "example.com")] == set()


# ---------------- item 5: only the owner's own close leaves the SEO fields to them ----------------

def test_a_standup_close_of_the_paste_action_is_not_the_owners_decision(home, monkeypatch):
    """The reproduction: the morning standup closed the paste action because the audit saw a title and description;
    the refresh run then took that for the owner's close and never wrote the approved fields."""
    from aeo.modules import standup
    url = f"{P}/b/"
    wp = WP({7: (url, GUTENBERG)})
    _publishing(monkeypatch, wp)
    rec = _approved(url, 7)
    R.run(ctx(), SITE, apply=True)                                     # no helper yet: the paste action is raised
    store.write_json(store.data("audit", f"{DOMAIN}.json"),
                     {"plantastichaven.com/b": {"url": url, "checked": str(DAY + timedelta(days=1)), "issues": []}})
    closed = standup.maintain_tracker(SITE, DAY + timedelta(days=2))
    assert closed == []   # an audit cannot prove the approved SEO text is live: the standup leaves the ask open
    R.run(ctx(day=DAY + timedelta(days=2)), SITE, apply=True)          # still no helper: the ask stays
    r = R.find(rec["id"])[2]
    assert "seo_meta" not in r and r["manual"] and [a["key"] for a in store.open_actions(DOMAIN)] == [f"refresh-seo:{rec['id']}"]
    wp.features = frozenset({"seo_meta"})
    R.run(ctx(day=DAY + timedelta(days=3)), SITE, apply=True)
    r = R.find(rec["id"])[2]
    assert wp.meta == [("posts", 7, "New title", None)] and r["seo_meta"]["title"] == "New title" and r["manual"] == []


@pytest.mark.parametrize("evidence, owner", [("done by owner via dashboard", True), ("dismissed by sam via dashboard", True),
                                             ("closed by hand", True), ("not re-detected on 2026-12-02", False),
                                             ("audit 2026-12-02: title_length resolved on https://x.com/b/", False),
                                             ("written by the engine through the helper", False)])
def test_only_the_owners_own_close_counts(home, evidence, owner):
    row, _ = store.add_action(DOMAIN, "Paste the approved SEO fields", "refresh", "owner", key="refresh-seo:r-1", when=DAY)
    store.close_action(row["id"], DAY, evidence)
    assert R._closed_by_owner(DOMAIN, "refresh-seo:r-1") is owner


# ---------------- item 12: the hold is for core and spam updates, until the data reaches end + 7 ----------------

def test_hold_docs_name_spam_updates_and_data_days():
    from aeo.modules import gsc
    docs = (ROOT / "docs/control-and-refresh.md").read_text(encoding="utf-8")
    for text in (gsc.__doc__, R.__doc__, R.hold.__doc__, R.candidates.__doc__, docs):
        flat = " ".join(text.split())
        assert "core or spam update" in flat, flat[:80]
        assert not re.search(r"core update (?:rolls out|is being evaluated|rolling out)", flat)
    assert "until a week after it ends" not in " ".join(docs.split())
    assert "spam" in Path(gsc.__file__).read_text(encoding="utf-8").split("HELD_TYPES = ")[0].rsplit("\n\n", 1)[-1]


# ---------------- items 15 and 16: the rate-drop DM and post ----------------

def _drop_day(extra_today=(), extra_before=()):
    from tests.test_review7_D3 import _answer, _registry, _write_answers
    _registry([(f"q{i}", f"question q{i}") for i in range(1, 6)])
    rows = [_answer(DAY - timedelta(days=d), q, "chatgpt", named=True) for d in range(1, 11) for q in ("q1", "q2", "q3")]
    rows += [_answer(DAY, q, "chatgpt") for q in ("q1", "q2", "q3")]
    _write_answers(rows + list(extra_today) + list(extra_before))


def _alert():
    from aeo.modules import lost_citation
    from tests.test_review7_D3 import ctx as d3ctx
    return lost_citation.run(d3ctx(), SITE)


DROPPED = 'review ChatGPT\'s answers to "question q1" and 2 more: named in the prior 7 days, not today'


def test_a_win_on_another_engine_never_becomes_the_rate_drop_dms_do(home):
    from tests.test_review7_D3 import _answer
    _drop_day(extra_before=[_answer(DAY - timedelta(days=d), "q4", "perplexity") for d in (1, 2, 3)],
              extra_today=[_answer(DAY, "q4", "perplexity", named=True)])
    out = _alert()
    assert out["counts"] == {"WIN": 1}
    assert out["dm"]["lines"][0] == "ChatGPT name rate 0% today vs 100% last week" and out["dm"]["lines"][2] == f"Do: {DROPPED}"
    lines = out["post"]["lines"]
    assert lines[2] == f"1. owner: {DROPPED}" and "Nothing to fix: wins and new sources only." not in lines
    assert "• ChatGPT name rate 0% today vs 100% last week" in lines and lines[-1].startswith("Details → ")


def test_a_new_source_never_becomes_the_rate_drop_dms_do(home):
    from tests.test_review7_D3 import _answer
    _drop_day(extra_today=[_answer(DAY, q, "gemini", cites=("https://newsite.com/x/",)) for q in ("q1", "q2", "q3")])
    out = _alert()
    assert out["counts"] == {"NEW SOURCE": 1} and out["dm"]["lines"][2] == f"Do: {DROPPED}"


def test_a_rate_drop_with_no_flag_is_in_the_post(home):
    _drop_day()
    out = _alert()
    lines = out["post"]["lines"]
    assert out["flags"] == 0 and "Do next: nothing today." not in lines
    assert lines[1:5] == ["*Do next*", f"1. owner: {DROPPED}", "*Why*", "• ChatGPT name rate 0% today vs 100% last week"]


def test_the_rotation_fallback_names_todays_questions_and_their_file(home):
    """Item 16: the panel rotated, so no question ChatGPT named last week was asked today; the fallback pointed at an
    Alert log that holds no answers."""
    from tests.test_review7_D3 import _answer, _registry, _write_answers
    _registry([(f"q{i}", f"question q{i}") for i in range(1, 8)])
    rows = [_answer(DAY - timedelta(days=d), q, "chatgpt", named=True) for d in range(1, 8) for q in ("q3", "q4", "q5")]
    rows += [_answer(DAY, q, "chatgpt") for q in ("q6", "q7")]
    _write_answers(rows)
    out = _alert()
    want = (f'review today\'s 2 ChatGPT answers (0 name us), to "question q6" and 1 more: '
            f"data/answers/{DOMAIN}/{DAY}.jsonl")
    assert out["flags"] == 0 and out["dm"]["lines"][2] == f"Do: {want}"
    assert out["post"]["lines"][2] == f"1. owner: {want}" and "Alert log" not in " ".join(out["dm"]["lines"])
