"""GEO/AEO intelligence (aeo/modules/geo.py): evidence from files other modules wrote, labelled heuristics, ranked
and deduplicated actions. No network: every input is a file written here."""
from __future__ import annotations

import csv
import json
from datetime import date
from types import SimpleNamespace

import pytest

from aeo import store
from aeo.config import Site
from aeo.modules import Ctx, geo

DAY = date(2026, 12, 3)
SITE = Site(domain="example.com", name="ExampleGear", brand_names=["ExampleGear"])
U = "https://example.com"


def ctx() -> Ctx:
    return Ctx(cfg=SimpleNamespace(owner="owner", repository=""), day=DAY, drafter=None, log=lambda *a: None, deliver=False)


def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def put(tmp_path, rel, obj):
    p = tmp_path / "data" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")
    return p


AUDIT = {
    "example.com": {"url": f"{U}/", "kind": "home", "status": 200, "title": "ExampleGear", "h1": "ExampleGear"},
    "example.com/best-trail-shoes": {
        "url": f"{U}/best-trail-shoes/", "kind": "article", "status": 200, "checked": "2026-12-01", "intent": "best", "v": 2,
        "title": "Best Trail Running Shoes | ExampleGear", "h1": "Best Trail Running Shoes",
        "intro": "In this article we look at the shoes people ask about most and what to think about before buying.",
        "faq_pairs": [{"q": "What is this about?", "a": "This article covers trail shoes. Read the full guide."},
                      {"q": "Are trail shoes waterproof?", "a": "Some are. Gore-Tex pairs keep water out but drain slowly."}],
        "first_hand": 0, "images_own": 0, "images_camera": 0, "methodology": False, "author": "", "author_url": "",
        "tables": 0, "stats": 1, "published": "2026-10-01", "modified": ""},
    "example.com/how-to-clean-shoes": {
        "url": f"{U}/how-to-clean-shoes/", "kind": "article", "status": 200, "checked": "2026-12-02", "intent": "how", "v": 2,
        "title": "How to Clean Running Shoes", "h1": "How to Clean Running Shoes",
        "intro": "Clean running shoes by hand: brush off dry mud, wash the uppers with mild soap and cold water, and air-dry "
                 "them away from heat. Never use a dryer.",
        "faq_pairs": [{"q": "Can I bleach white shoes?", "a": "No. Bleach yellows the foam; use a baking soda paste."}],
        "first_hand": 2, "images_own": 3, "images_camera": 1, "methodology": False, "author": "Ana Lima",
        "author_url": f"{U}/author/ana/", "tables": 1, "stats": 5, "published": "2026-09-01", "modified": "2026-11-01"},
    "example.com/trail-shoe-finder": {
        "url": f"{U}/trail-shoe-finder/", "kind": "page", "status": 200, "title": "Trail Shoe Finder", "h1": "Trail Shoe Finder",
        "intro": "Pick your terrain and the finder lists three pairs.", "faq_pairs": [], "author": ""},
    "example.com/guides": {"url": f"{U}/guides/", "kind": "article", "status": 200, "title": "Guides", "h1": "Guides",
                           "intro": "All guides.", "first_hand": 0, "images_own": 0, "author": ""},
}
QUERIES = [
    ("best-trail-shoes", "best trail running shoes", 10, 400, 6.0),
    ("best-trail-shoes", "best trail running shoes for flat feet", 2, 60, 9.0),
    ("best-trail-shoes", "trail running shoes vs hiking boots", 1, 30, 12.0),
    ("best-trail-shoes", "examplegear trail shoes", 5, 50, 1.0),          # brand: left out
    ("best-trail-shoes", "site:example.com", 0, 10, 1.0),                  # search operator: left out
    ("best-trail-shoes", "trail shoes near me", 0, 25, 30.0),             # local: a page cannot be near anyone
    ("how-to-clean-shoes", "how to clean running shoes", 20, 300, 4.0),
    ("how-to-clean-shoes", "how to clean running shoes in washing machine", 3, 40, 7.0),
]
STRIKING = {"id": 2, "site": "example.com", "action": 'answer "how to clean running shoes in washing machine" in its own H2 with a '
            "40-60 word direct answer on /how-to-clean-shoes/", "source": "seo:striking", "owner": "agent", "status": "open",
            "added": "2026-11-28", "done": "", "link": f"{U}/how-to-clean-shoes/", "evidence": "", "impact": 10, "key": "k2"}
ENTITY_ACTION = {"id": 1, "site": "example.com", "action": 'set name on homepage schema to "ExampleGear"', "source": "entity audit",
                 "owner": "Eng", "status": "open", "added": "2026-11-27", "done": "", "link": f"{U}/", "evidence": "", "impact": 15, "key": "k1"}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


@pytest.fixture
def full(home):
    s = home / "data" / "search" / "example.com"
    write_csv(s / "gsc_queries.csv", ["page", "query", "clicks", "impressions", "position"],
              [{"page": f"{U}/{p}/", "query": q, "clicks": c, "impressions": i, "position": pos} for p, q, c, i, pos in QUERIES])
    write_csv(s / "gsc_pages.csv", ["page", "clicks", "impressions", "position"],
              [{"page": f"{U}/best-trail-shoes/", "clicks": 20, "impressions": 600, "position": 7},
               {"page": f"{U}/how-to-clean-shoes/", "clicks": 30, "impressions": 400, "position": 5}])
    write_csv(s / "ai_referrals.csv", ["date", "source", "landing", "sessions", "new_users", "key_events", "channel"], [
        {"date": "2026-11-20", "source": "chatgpt.com", "landing": "/best-trail-shoes/", "sessions": 4, "new_users": 4, "key_events": 1, "channel": "AI Assistant"},
        {"date": "2026-11-25", "source": "perplexity", "landing": "/best-trail-shoes/", "sessions": 1, "new_users": 1, "key_events": 0, "channel": "Unassigned"},
        {"date": "2026-11-26", "source": "chatgpt.com", "landing": "(not set)", "sessions": 2, "new_users": 2, "key_events": 0, "channel": "AI Assistant"},
        {"date": "2026-11-27", "source": "claude.ai", "landing": "/trail-shoe-finder/", "sessions": 1, "new_users": 1, "key_events": 0, "channel": "AI Assistant"},
        {"date": "2026-11-27", "source": "google", "landing": "/how-to-clean-shoes/", "sessions": 9, "new_users": 9, "key_events": 0, "channel": "Organic Search"},
    ])
    write_csv(s / "gsc_index.csv", ["url", "inspected", "verdict", "coverage"],
              [{"url": f"{U}/best-trail-shoes/", "inspected": "2026-11-27", "verdict": "NEUTRAL", "coverage": "Crawled - currently not indexed"}])
    (s / "meta.json").write_text(json.dumps({"gsc": {"start": "2026-11-03", "end": "2026-11-30"},
                                             "ga4": {"source": "api", "start": "2026-10-29", "end": "2026-12-02"}}), encoding="utf-8")
    put(home, "audit/example.com.json", AUDIT)
    put(home, "crawl/example.com-rows.json", {
        f"{U}/best-trail-shoes/|GPTBot": {"status": 200, "shell": False}, f"{U}/best-trail-shoes/|Googlebot": {"status": 200, "shell": False},
        f"{U}/how-to-clean-shoes/|GPTBot": {"status": 403, "shell": False}, f"{U}/how-to-clean-shoes/|Googlebot": {"status": 200, "shell": False}})
    put(home, "crawl/example.com.json", {"updated": "2026-12-03", "blocked_ai": []})
    put(home, "entity/example.com.json", {"updated": "2026-12-03", "surfaces": 3, "variants": {"Example Gear": 4},
                                          "canonical": {"name": "ExampleGear"}, "unchecked": [], "note": "",
                                          "conflicts": [{"surface": "homepage schema", "field": "name", "theirs": "Example Gear",
                                                         "canonical": "ExampleGear", "owner": "Eng", "url": f"{U}/", "status": "open"}]})
    put(home, "answerability/example.com.json", {"reviewed": [], "drafts": {}, "last_pass": "2026-12-01"})
    put(home, "panel/example.com.yaml", "site: example.com\nquestions:\n- id: q1\n  text: 'What is ExampleGear?'\n  monitor: brand\n"
                                        "- id: q5\n  text: Best trail running shoes for flat feet\n  monitor: buyer\n")
    put(home, "quality/example.com.json", {"day": "2026-12-03", "exposed": [{"url": f"{U}/best-trail-shoes/"}]})
    put(home, "answers/example.com/2026-11-30.jsonl", "\n".join(json.dumps(a) for a in [
        {"engine": "openai", "question": "best trail shoes", "citations": [{"url": f"{U}/best-trail-shoes/"}], "error": ""},
        {"engine": "openai", "question": "clean shoes", "citations": [{"url": f"{U}/how-to-clean-shoes/"}], "error": "", "cached": True},
        {"engine": "perplexity", "question": "x", "citations": [], "error": "429 rate limited"}]))
    put(home, "actions.json", [ENTITY_ACTION, STRIKING, {**STRIKING, "id": 3, "site": "other.com"}])
    return home


def run_full(home):
    res = geo.run(ctx(), SITE)
    return res, json.loads((home / "data" / "geo" / "example.com.json").read_text(encoding="utf-8"))


# ---------------- pure helpers ----------------

def test_intent_of_reads_the_modifier_and_ignores_for_the_topic_itself():
    assert geo.intent_of("trail running shoes vs hiking boots") == "vs"
    assert geo.intent_of("how much do trail shoes cost") == "cost"
    assert geo.intent_of("philodendron leaves turning yellow") == "troubleshoot"
    assert geo.intent_of("best trail running shoes for flat feet") == "best"
    assert geo.intent_of("how often to water philodendron") == "how"
    assert geo.intent_of("when to plant philodendron") == "when"
    assert geo.intent_of("why is my philodendron dripping") == "why"
    assert geo.intent_of("are spider plants toxic to cats") == "yes_no"
    assert geo.intent_of("shoe repair near me") == "near_me"
    assert geo.intent_of("low light plants for bedrooms", {"low", "light", "plant"}) == "for_audience"
    # "for philodendron" on a philodendron page is the topic, not an audience
    assert geo.intent_of("lowest temp for philodendron", {"philodendron", "cold"}) == "core"
    assert geo.intent_of("trail running shoes") == "core"


def test_seen_in_counts_head_variants_as_seen_and_flags_added_terms():
    core = set(geo.terms("Houseplants for Low Light"))
    hay = "Houseplants for Low Light. The plants below grow in a north room; water them every two weeks."
    ht = set(geo.terms(hay))
    assert geo.seen_in("house plants for low light", "core", core, ht, hay)          # split compound of the head term
    assert geo.seen_in("great houseplants for low light", "for_audience", core, ht, hay)  # generic adjective adds nothing
    assert not geo.seen_in("low light plants for bedrooms", "for_audience", core, ht, hay)
    assert geo.terms("growing watering planted") == ["grow", "water", "plant"]
    assert geo.seen_in("growing houseplants in low light", "core", core, ht, hay)         # "growing" meets "grow"
    assert not geo.seen_in("how to grow houseplants in low light", "how", core, ht, hay)    # no how/steps wording stored
    # "when" needs a time in the stored text, not only the topic words
    assert not geo.seen_in("when to repot houseplants", "when", core, ht, "Houseplants for low light: repot carefully.")
    assert geo.seen_in("when to repot houseplants", "when", core, set(geo.terms("repot")) | core, "Repot houseplants in spring.")


def test_direct_answer_fails_only_clear_non_answers():
    assert not geo.direct_answer("This article covers How Is Number 8 in Numerology. Read the full guide.")
    assert not geo.direct_answer("Are you looking for the best shoes? Read on.")
    assert not geo.direct_answer("")
    assert not geo.direct_answer(" ".join(["word"] * 50) + ". Short second sentence.")
    assert geo.direct_answer("Not exactly. It is often a different chlorophytum type with orange stems.")
    assert geo.direct_answer("Start by filling in the business context, audience and offer.")


def test_cached_answer_flags_and_listing_pages():
    assert geo.is_cached({"cached": True}) and geo.is_cached({"from_cache": 1}) and not geo.is_cached({"cached": False})
    rows = {f"example.com/productivity/{i}": {"url": f"{U}/productivity/{i}/"} for i in range(3)}
    hubs = geo.section_hubs(rows)
    assert hubs == {"productivity"}
    assert geo.is_listing(f"{U}/productivity/", hubs) and geo.is_listing(f"{U}/blog/", hubs) and geo.is_listing(f"{U}/tag/shoes/", hubs)
    assert not geo.is_listing(f"{U}/productivity/time-blocking/", hubs) and not geo.is_listing(f"{U}/best-trail-shoes/", hubs)


# ---------------- the module end to end ----------------

def test_citation_evidence_is_measured_from_ga4_and_never_counts_cached_answers(full):
    _, doc = run_full(full)
    ce = doc["citation_evidence"]
    assert ce["status"] == "measured" and ce["period"] == {"start": "2026-10-29", "end": "2026-12-02"}
    # 4 + 1 + 1 AI sessions on pages, 2 with no landing page; the organic Google session is not AI
    assert ce["sessions"] == 8 and ce["unattributed_sessions"] == 2 and ce["pages_with_sessions"] == 2
    top = ce["pages"][0]
    assert top["url"] == f"{U}/best-trail-shoes/" and top["sessions"] == 5 and top["assistant_channel"] == 4
    assert top["sources"] == {"chatgpt.com": 4, "perplexity": 1} and top["key_events"] == 1
    assert top["google_index"] == "Crawled - currently not indexed"
    assert ce["google_index"] == {**ce["google_index"], "inspected": 1, "not_indexed": 1, "not_inspected": 1}
    assert [p["url"] for p in ce["top_search_pages_without"]["pages"]] == [f"{U}/how-to-clean-shoes/"]
    tr = ce["tracker"]
    assert tr["status"] == "measured" and tr["fresh"] == 1 and tr["cached_excluded"] == 1 and tr["errors"] == 1
    assert [p["url"] for p in tr["cited_pages"]] == [f"{U}/best-trail-shoes/"] and tr["cited_answers"] == 1


def test_query_fanout_groups_sub_intents_and_lists_what_the_stored_text_does_not_show(full):
    _, doc = run_full(full)
    fan = doc["query_fanout"]
    assert fan["status"] == "measured" and "not stored" in fan["note"] and "never on a new page per query" in fan["note"]
    pages = {p["url"]: p for p in fan["pages"]}
    best = pages[f"{U}/best-trail-shoes/"]
    assert best["coverage"] == "lead+faq" and best["coverage_confidence"] == "low"
    assert {s["q"] for s in best["not_seen"]} == {"best trail running shoes for flat feet", "trail running shoes vs hiking boots"}
    assert all(s["seen"] is False for s in best["not_seen"])
    every = json.dumps(fan)
    assert "examplegear trail shoes" not in every and "site:example.com" not in every   # brand and operator queries
    assert "near me" not in json.dumps(best["not_seen"]) and best["intents"]["near_me"]["queries"] == 1
    clean = pages[f"{U}/how-to-clean-shoes/"]
    # already in the tracker: referenced, never raised again
    assert clean["not_seen"] == [{"q": "how to clean running shoes in washing machine", "intent": "how", "impressions": 40,
                                  "position": 7.0, "seen": False, "existing_action": 2}]
    assert fan["panel_questions"] == [{"id": "q5", "q": "Best trail running shoes for flat feet", "monitor": "buyer",
                                       "page": f"{U}/best-trail-shoes/", "lead": fan["panel_questions"][0]["lead"]}]


def test_competitor_gaps_are_missing_not_invented_and_comparison_queries_are_demand(full):
    _, doc = run_full(full)
    cg = doc["competitor_gaps"]
    assert cg["status"] == "missing" and "comparison" in cg["reason"] and "comparison" not in cg and "citation_targets" not in cg
    assert cg["comparison_queries"]["top"] == [{"q": "trail running shoes vs hiking boots", "page": f"{U}/best-trail-shoes/",
                                                "impressions": 30, "position": 12.0}]
    assert "not AI evidence" in cg["comparison_queries"]["source"]


def test_competitor_gaps_read_the_comparison_monitor_and_citation_hunt(full):
    put(full, "comparison/example.com.json", {"updated": "2026-12-02", "competitors": [
        {"name": "TrailCo", "named": 3, "absent": 3, "we_named": 0, "page": "", "cited30": 0, "status": "NO PAGE", "sources": ["a.com", "b.com", "c.com", "d.com"]},
        {"name": "Cited", "named": 2, "absent": 0, "we_named": 2, "page": f"{U}/x/", "cited30": 2, "status": "HAS PAGE + CITED"}]})
    put(full, "targets/example.com.json", {"rows": [{"url": "https://list.com/best", "domain": "list.com", "cites": 4, "priority": "P1", "score": 20},
                                                    {"url": "https://z.com/a", "domain": "z.com", "cites": 1, "priority": "P3", "score": 5}]})
    _, doc = run_full(full)
    cg = doc["competitor_gaps"]
    assert cg["status"] == "measured" and "reason" not in cg
    assert [g["name"] for g in cg["comparison"]["gaps"]] == ["TrailCo"] and cg["comparison"]["gaps"][0]["sources"] == ["a.com", "b.com", "c.com"]
    assert cg["comparison"]["age_days"] == 1
    assert [r["domain"] for r in cg["citation_targets"]["top"]] == ["list.com", "z.com"]


def give_demand(home, path, impressions):
    """Add a Search Console page row, so the page is among the important (top search) pages."""
    p = home / "data" / "search" / "example.com" / "gsc_pages.csv"
    with p.open("a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([f"{U}{path}", 1, impressions, 9])


def test_entity_evidence_and_extraction_sections(full):
    give_demand(full, "/guides/", 300)        # /guides/ has demand: only is_listing keeps it out of both lists
    _, doc = run_full(full)
    assert f"{U}/guides/" in [p["url"] for p in doc["citation_evidence"]["top_search_pages_without"]["pages"]]
    ent = doc["entity_consistency"]
    assert ent["status"] == "measured" and ent["conflicts"] == 1 and ent["by_owner"] == {"Eng": 1} and ent["variant_uses"] == 4
    oe = doc["original_evidence"]
    assert oe["label"].startswith("heuristic") and "none of these is a Google ranking factor" in oe["label"]
    listed = {p["url"]: p for p in oe["pages"]}
    assert set(listed) == {f"{U}/best-trail-shoes/"}            # the tested how-to is not listed; /guides/ is a listing page
    best = listed[f"{U}/best-trail-shoes/"]
    assert best["no_first_hand"] and best["in_quality_exposed"] and best["ai_sessions"] == 5
    assert {"first_hand", "own_images", "author", "numbers_or_tables", "methodology"} <= set(best["missing"])
    ax = doc["answer_extraction"]
    assert "not a ranking factor" in ax["label"]
    pages = {p["url"]: p for p in ax["pages"]}
    bp = pages[f"{U}/best-trail-shoes/"]
    assert bp["question"] == "best trail running shoes" and bp["question_source"] == "query" and bp["lead"] != "yes"
    assert bp["faq_weak"] == ["What is this about?"] and bp["faq_weak_total"] == 1
    finder = pages[f"{U}/trail-shoe-finder/"]
    assert finder["question_source"] == "title"                 # no measured question: reported, never actioned
    assert f"{U}/how-to-clean-shoes/" not in pages               # answers first, FAQ answers first
    # the title-only finder is counted in "lead" but not in "lead_measured"
    assert sum(ax["lead"].values()) == 3 and sum(ax["lead_measured"].values()) == 2 and ax["lead_measured"]["yes"] == 1
    assert f"{U}/guides/" not in pages


def test_the_listing_page_is_kept_out_by_is_listing_alone(full, monkeypatch):
    give_demand(full, "/guides/", 300)
    monkeypatch.setattr(geo, "is_listing", lambda url, hubs: False)
    _, doc = run_full(full)
    # without the listing rule the same /guides/ row would be asked for a byline and a lead
    assert f"{U}/guides/" in [p["url"] for p in doc["original_evidence"]["pages"]]
    assert f"{U}/guides/" in [p["url"] for p in doc["answer_extraction"]["pages"]]


def test_actions_are_ranked_deduplicated_and_never_mix_units(full):
    before = (full / "data" / "actions.json").read_bytes()
    res, doc = run_full(full)
    acts = doc["actions"]
    assert [(a["rank"], a["kind"], a["status"]) for a in acts] == [
        (1, "ai_index", "new"), (2, "answer_extraction", "new"), (3, "original_evidence", "new"), (4, "ai_access", "new"),
        (5, "query_fanout", "new"), (6, "entity", "tracked")]
    by = {a["kind"]: a for a in acts}
    # an AI-visited page Google has not indexed: ranked in AI-assistant sessions, for the owner
    ix = by["ai_index"]
    assert ix["page"] == f"{U}/best-trail-shoes/" and ix["metric"] == "ai_sessions" and ix["value"] == 5 and ix["owner"] == "owner"
    assert "Crawled - currently not indexed" in ix["action"] and "request indexing" in ix["action"]
    assert by["answer_extraction"]["metric"] == "ai_sessions" and by["answer_extraction"]["value"] == 5
    assert by["original_evidence"]["owner"] == "owner" and by["original_evidence"]["effort"] == "M"
    assert by["ai_access"]["owner"] == "Eng" and by["ai_access"]["metric"] == "impressions" and by["ai_access"]["value"] == 400
    assert "GPTBot" in by["ai_access"]["action"] and "403" in by["ai_access"]["action"]
    fan = by["query_fanout"]
    assert fan["value"] == 90 and fan["page"] == f"{U}/best-trail-shoes/" and "check the full page first" in fan["action"]
    assert by["entity"]["existing_action"] == 1 and by["entity"]["est"].startswith("unvalued") and by["entity"]["confidence"] is None
    for a in acts:
        if a["value"] is not None:
            assert a["est"].startswith("est.") and "not a forecast" in a["est"] and a["confidence"] in ("low", "medium")
        assert a["key"].startswith("geo:") and a["effort"] in ("S", "M", "L")
    assert len({a["key"] for a in acts}) == len(acts)
    # no finder lead action (its question is only its title), no FAQ-markup / llms.txt / schema asks
    assert not any("trail-shoe-finder" in (a["page"] or "") for a in acts)
    text = json.dumps([a["action"] for a in acts]).lower()
    assert "faqpage" not in text and "llms.txt" not in text and "schema" not in text.replace("homepage schema", "")
    # the tracker is left alone: geo references open actions, it never adds or closes one
    assert (full / "data" / "actions.json").read_bytes() == before
    assert res["actions"] == 6 and res["actions_new"] == 5 and res["ai_sessions"] == 8


def test_post_leads_with_do_next_within_the_cap_and_file_stays_small(full):
    res, doc = run_full(full)
    lines = res["post"]["lines"]
    assert lines[0] == "Do next" and len(lines) <= 12 and not any("@" in l for l in lines)
    assert lines[1].startswith("1. owner: find why Google does not index") and any(l.startswith("GEO — Dec 3") for l in lines)
    assert any("not Google ranking factors" in l for l in lines)
    assert doc["sources"]["gsc"]["age_days"] == 3 and doc["sources"]["gsc"]["stale"] is False
    assert doc["sources"]["audit"]["full_text"] is False and doc["sources"]["answers"]["cached_excluded"] == 1
    assert (full / "data" / "geo" / "example.com.json").stat().st_size < 30_000


def test_lists_are_capped_with_counts_of_the_rest(home):
    s = home / "data" / "search" / "example.com"
    write_csv(s / "ai_referrals.csv", ["date", "source", "landing", "sessions", "new_users", "key_events", "channel"],
              [{"date": "2026-11-20", "source": "chatgpt.com", "landing": f"/p{i}/", "sessions": 1 + i, "new_users": 1, "key_events": 0,
                "channel": "AI Assistant"} for i in range(30)])
    _, doc = run_full(home)
    ce = doc["citation_evidence"]
    assert len(ce["pages"]) == geo.LIST_CAP and ce["pages_more"] == 30 - geo.LIST_CAP and ce["pages_with_sessions"] == 30
    assert ce["pages"][0]["sessions"] == 30 and ce["sessions"] == sum(range(1, 31))


def test_a_site_with_no_data_reports_missing_and_invents_nothing(home):
    res, doc = geo.run(ctx(), Site(domain="empty.com")), json.loads((home / "data" / "geo" / "empty.com.json").read_text(encoding="utf-8"))
    assert doc["citation_evidence"]["status"] == "missing" and doc["citation_evidence"]["sessions"] is None
    assert "ga4_properties" in doc["citation_evidence"]["reason"]
    assert doc["citation_evidence"]["tracker"]["status"] == "missing"
    for k in ("query_fanout", "competitor_gaps", "entity_consistency", "ai_access"):
        assert doc[k]["status"] == "missing" and doc[k].get("reason")
    assert doc["original_evidence"]["checked"] == 0 and doc["answer_extraction"]["checked"] == 0
    assert doc["actions"] == [] and res["actions"] == 0 and res["ai_sessions"] is None
    assert all(v["status"] == "missing" for v in doc["sources"].values())
    assert res["post"]["lines"][0].startswith("Do next: nothing new")


def test_ga4_connected_with_no_ai_sessions_is_measured_zero(home):
    s = home / "data" / "search" / "example.com"
    write_csv(s / "ai_referrals.csv", ["date", "source", "landing", "sessions", "new_users", "key_events", "channel"], [])
    (s / "meta.json").write_text(json.dumps({"ga4": {"source": "api", "start": "2026-10-29", "end": "2026-12-02"}}), encoding="utf-8")
    _, doc = run_full(home)
    ce = doc["citation_evidence"]
    assert ce["status"] == "measured" and ce["sessions"] == 0 and ce["pages"] == [] and "reason" not in ce


def test_ga4_source_totals_without_landing_pages(home):
    write_csv(home / "data" / "search" / "example.com" / "ga4_sources.csv", ["source", "medium", "channel", "sessions", "engaged_sessions"],
              [{"source": "chatgpt.com", "medium": "referral", "channel": "AI Assistant", "sessions": 7, "engaged_sessions": 3},
               {"source": "google", "medium": "organic", "channel": "Organic Search", "sessions": 90, "engaged_sessions": 50}])
    _, doc = run_full(home)
    ce = doc["citation_evidence"]
    assert ce["status"] == "site_total_only" and ce["sessions"] == 7 and ce["pages"] == [] and "landing pages are unknown" in ce["reason"]


# ---------------- review regressions ----------------

AI_FIELDS = ["date", "source", "landing", "sessions", "new_users", "key_events", "channel"]
SOURCE_FIELDS = ["source", "medium", "channel", "sessions", "engaged_sessions"]
SIBLING_GA4 = {"source": "github:owner/sibling", "start": "2026-10-01", "end": "2026-11-28"}


def ai_row(day, landing, sessions, source="chatgpt.com"):
    return {"date": day, "source": source, "landing": landing, "sessions": sessions, "new_users": sessions, "key_events": 0,
            "channel": "AI Assistant"}


def test_a_sibling_ga4_copy_without_ai_referrals_reports_its_source_totals_not_a_measured_zero(home):
    s = home / "data" / "search" / "example.com"
    write_csv(s / "ga4_sources.csv", SOURCE_FIELDS,
              [{"source": "chatgpt.com", "medium": "referral", "channel": "AI Assistant", "sessions": 7, "engaged_sessions": 3},
               {"source": "google", "medium": "organic", "channel": "Organic Search", "sessions": 90, "engaged_sessions": 50}])
    (s / "meta.json").write_text(json.dumps({"ga4": SIBLING_GA4}), encoding="utf-8")
    res, doc = run_full(home)
    ce = doc["citation_evidence"]
    assert ce["status"] == "site_total_only" and ce["sessions"] == 7 and ce["pages"] == []
    assert ce["period"] == {"start": "2026-10-01", "end": "2026-11-28"} and "ga4_sources.csv" in ce["source"]
    assert "landing pages are unknown" in ce["reason"] and doc["sources"]["ga4"]["status"] == "ok"
    assert any("7 AI-assistant sessions" in l for l in res["post"]["lines"])


def test_ai_referrals_under_a_sibling_ga4_meta_take_the_period_from_their_own_rows(home):
    s = home / "data" / "search" / "example.com"
    write_csv(s / "ai_referrals.csv", AI_FIELDS, [ai_row("2026-11-05", "/a/", 2), ai_row("2026-11-20", "/b/", 1)])
    (s / "meta.json").write_text(json.dumps({"ga4": SIBLING_GA4}), encoding="utf-8")
    _, doc = run_full(home)
    ce = doc["citation_evidence"]
    # the sibling's dates describe its source totals, not this file
    assert ce["status"] == "measured" and ce["sessions"] == 3 and ce["period"] == {"start": "2026-11-05", "end": "2026-11-20"}
    assert "first and last day" in ce["period_basis"]


def test_ga4_meta_without_either_ga4_file_is_missing(home):
    s = home / "data" / "search" / "example.com"
    s.mkdir(parents=True)
    (s / "meta.json").write_text(json.dumps({"ga4": SIBLING_GA4}), encoding="utf-8")
    _, doc = run_full(home)
    assert doc["citation_evidence"]["status"] == "missing" and doc["citation_evidence"]["sessions"] is None
    assert doc["sources"]["ga4"]["status"] == "missing"


def test_actions_come_from_the_full_lists_and_only_the_file_is_cut(full, monkeypatch):
    monkeypatch.setattr(geo, "LIST_CAP", 1)
    monkeypatch.setattr(geo, "SUB_CAP", 1)
    # an AI-visited article ranks first in every list: no measured question, no byline, GPTBot refused
    put(full, "audit/example.com.json", {**AUDIT, "example.com/trail-notes": {
        "url": f"{U}/trail-notes/", "kind": "article", "status": 200, "title": "Trail notes", "h1": "Trail notes",
        "intro": "Notes from the trail.", "first_hand": 2, "images_own": 1, "images_camera": 1, "author": "",
        "tables": 1, "stats": 4, "published": "2026-10-01"}})
    s = full / "data" / "search" / "example.com"
    with (s / "ai_referrals.csv").open("a", newline="", encoding="utf-8") as f:
        csv.DictWriter(f, fieldnames=AI_FIELDS).writerow(ai_row("2026-11-28", "/trail-notes/", 9))
    with (s / "gsc_queries.csv").open("a", newline="", encoding="utf-8") as f:
        # a bigger sub-question the page does not rank for (position 35) sorts ahead of the two it does
        csv.writer(f).writerow([f"{U}/best-trail-shoes/", "how waterproof are trail running shoes", 0, 100, 35.0])
    rows = json.loads((full / "data" / "crawl" / "example.com-rows.json").read_text(encoding="utf-8"))
    put(full, "crawl/example.com-rows.json", {**rows, f"{U}/trail-notes/|GPTBot": {"status": 403, "shell": False},
                                              f"{U}/trail-notes/|Googlebot": {"status": 200, "shell": False}})
    res, doc = run_full(full)
    got = {(a["kind"], a["page"]): a for a in doc["actions"]}
    best, clean = f"{U}/best-trail-shoes/", f"{U}/how-to-clean-shoes/"
    assert {("answer_extraction", best), ("original_evidence", best), ("ai_access", clean), ("query_fanout", best)} <= set(got)
    assert got[("query_fanout", best)]["value"] == 90           # flat feet 60 + vs 30; the position-35 question is not one
    assert doc["actions_total"] == len(doc["actions"]) == res["actions"] == 8
    # the file still ships the cut lists, with counts of the rest
    oe, ax, acc = doc["original_evidence"], doc["answer_extraction"], doc["ai_access"]
    assert len(oe["pages"]) == 1 and oe["pages_more"] == 1 and len(ax["pages"]) == 1 and ax["pages_more"] == 2
    assert len(acc["problems"]) == 1 and acc["problems_more"] == 1
    fan = {p["url"]: p for p in doc["query_fanout"]["pages"]}[best]
    assert len(fan["not_seen"]) == 1 and fan["not_seen_total"] == 3


def test_sub_questions_on_a_page_with_no_stored_text_are_unknown_not_unseen(full):
    put(full, "audit/example.com.json", {k: v for k, v in AUDIT.items() if k != "example.com/best-trail-shoes"})
    res, doc = run_full(full)
    best = {p["url"]: p for p in doc["query_fanout"]["pages"]}[f"{U}/best-trail-shoes/"]
    assert best["coverage"] == "unknown" and best["not_seen"] == [] and best["not_seen_total"] == 0
    # "best trail running shoes" (400), "... for flat feet" (60), "... vs hiking boots" (30): nothing to compare them with
    assert best["not_seen_impressions"] == 0 and best["unknown_total"] == 3 and best["unknown_impressions"] == 490
    head = next(l for l in res["post"]["lines"] if l.startswith("GEO — "))
    assert "1 sub-question not seen (3 unknown: no stored page text)" in head      # the tracked washing-machine one


def test_evidence_headline_counts_only_articles_whose_first_hand_signals_are_known(full):
    older = {k: v for k, v in AUDIT["example.com/how-to-clean-shoes"].items() if k not in ("first_hand", "images_own", "images_camera")}
    put(full, "audit/example.com.json", {**AUDIT, "example.com/how-to-clean-shoes": older})
    res, doc = run_full(full)
    oe = doc["original_evidence"]
    assert oe["checked"] == 2 and oe["known"] == 1 and oe["listed_known"] == 1 and oe["first_hand_unknown"] == 1
    head = next(l for l in res["post"]["lines"] if l.startswith("GEO — "))
    assert "1 of 1 articles show no first-hand signal or byline (1 more not yet audited for first-hand signals)" in head


def test_ai_access_flags_only_real_blocks_and_shells_googlebot_does_not_get(home):
    cases = {   # GPTBot row, Googlebot row
        "refused": ({"status": 403}, {"status": 200, "shell": False}),
        "challenged": ({"status": 200, "challenge": True}, {"status": 200, "shell": False}),
        "shell": ({"status": 200, "shell": True}, {"status": 200, "shell": False}),
        "timeout": ({"status": 0, "error": "timeout"}, {"status": 200, "shell": False}),     # a timeout is not a block
        "gone": ({"status": 404}, {"status": 404}),                                           # Googlebot gets it too
        "down": ({"status": 503}, {"status": 503}),                                           # a refusal Googlebot shares
        "shell-both": ({"status": 200, "shell": True}, {"status": 200, "shell": True}),
        "shell-no-control": ({"status": 200, "shell": True}, {"status": 0, "error": "timeout"}),
    }
    write_csv(home / "data" / "search" / "example.com" / "gsc_pages.csv", ["page", "clicks", "impressions", "position"],
              [{"page": f"{U}/{n}/", "clicks": 1, "impressions": 100, "position": 5} for n in cases])
    put(home, "crawl/example.com-rows.json", {f"{U}/{n}/|{bot}": row for n, (g, b) in cases.items()
                                              for bot, row in (("GPTBot", g), ("Googlebot", b))})
    _, doc = run_full(home)
    acc = doc["ai_access"]
    assert {p["url"] for p in acc["problems"]} == {f"{U}/refused/", f"{U}/challenged/", f"{U}/shell/"}
    assert acc["checked"] == 8 and acc["ok"] == 1 and acc["unconfirmed"] == 4      # ok: the shell Googlebot gets too
    texts = {a["page"]: a["action"] for a in doc["actions"] if a["kind"] == "ai_access"}
    assert set(texts) == {f"{U}/refused/", f"{U}/challenged/", f"{U}/shell/"} and "bot challenge" in texts[f"{U}/challenged/"]


def test_an_open_action_is_tracking_only_on_the_same_page_with_the_same_change(full):
    best, clean = f"{U}/best-trail-shoes/", f"{U}/how-to-clean-shoes/"

    def act(i, text, source, link):
        return {"id": i, "site": "example.com", "action": text, "source": source, "owner": "agent", "status": "open",
                "added": "2026-11-28", "done": "", "link": link, "evidence": "", "impact": 10, "key": f"k{i}"}

    base = [ENTITY_ACTION, STRIKING,
            act(10, f"Paste the approved SEO fields for {best} in the SEO plugin: title", "refresh", best),
            act(11, f"restore the JSON-LD blocks on 1 page(s), e.g. {clean}", "crawler monitor", clean),
            act(12, f'replace the intro on {best} with the drafted answer to "best trail running shoes"', "docs pass", best)]
    put(full, "actions.json", base)
    _, doc = run_full(full)
    got = {(a["kind"], a["page"]): a for a in doc["actions"]}
    # same page and family, a different change: still new
    assert got[("original_evidence", best)]["status"] == "new" and got[("ai_access", clean)]["status"] == "new"
    # the docs pass covers the lead, not the FAQ answers: only the FAQ part is asked
    ax = got[("answer_extraction", best)]
    assert ax["status"] == "new" and ax["action"] == "make 1 visible FAQ answer start with the answer on /best-trail-shoes/"
    assert "#12" in ax["evidence"]

    put(full, "actions.json", base + [
        act(13, f"on {best}, add what you tested, measured or photographed yourself, and where the other option is better "
                "(comparison: TrailCo)", "comparison monitor", best),
        act(14, f"serve the server-rendered page to AI crawlers on 1 page(s), e.g. {clean}", "crawler monitor", clean)])
    _, doc = run_full(full)
    got = {(a["kind"], a["page"]): a for a in doc["actions"]}
    oe = got[("original_evidence", best)]
    assert oe["status"] == "new" and oe["action"] == "on /best-trail-shoes/, show who wrote it (a byline linked to an author page)"
    assert got[("ai_access", clean)]["status"] == "tracked" and got[("ai_access", clean)]["existing_action"] == 14

    put(full, "actions.json", base + [
        act(13, f"on {best}, add what you tested, measured or photographed yourself (comparison: TrailCo)", "comparison monitor", best),
        act(15, f"add an author byline to {best}", "manual", best)])
    _, doc = run_full(full)
    oe = {(a["kind"], a["page"]): a for a in doc["actions"]}[("original_evidence", best)]
    assert oe["status"] == "tracked" and oe["existing_action"] == 13
