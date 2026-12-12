"""Tier A content edits (no new facts, published without the fact check), draft previews, the morning drafts issue
and its batch approval. Owner decision 2026-12-08. Tests never touch the network: WordPress, the live page, GitHub
and the drafting provider are fakes."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from aeo import comment_control, control, drafts_issue, notify, store, wp as wpmod
from aeo import site as dash
from aeo.config import load
from aeo.modules import Ctx, previews
from aeo.modules import refresh as R
from aeo.modules import tier_a as T

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 8)
URL = "https://ex.com/blog/best-tools/"
URL2 = "https://ex.com/blog/other-tools/"
URL3 = "https://ex.com/blog/keto-diet-guide/"

CLAIM1 = "I've personally spent $12,450 testing these tools."
CLAIM2 = "My site made $847,000 in revenue last year."
RAW = ("<!-- wp:paragraph -->\n<p>Good tools save hours every week and the right one depends on your workflow. "
       f"{CLAIM1} The list below covers each option in detail.</p>\n<!-- /wp:paragraph -->\n\n"
       f"<!-- wp:paragraph -->\n<p>{CLAIM2}</p>\n<!-- /wp:paragraph -->\n\n"
       "<!-- wp:image -->\n<figure class=\"wp-block-image\"><img src=\"https://ex.com/a.jpg\" alt=\"\"/></figure>\n<!-- /wp:image -->\n\n"
       + "".join(f"<!-- wp:paragraph -->\n<p>Tool {i} works with Trello and costs 12 dollars a month on the basic plan, "
                 f"which covers 3 users and 10 projects in total for small teams.</p>\n<!-- /wp:paragraph -->\n\n" for i in range(1, 9)))


# ---------------- claims ----------------

@pytest.mark.parametrize("s, ok", [
    (CLAIM1, True),
    (CLAIM2, True),
    ("We earned $3,200 from this blog in March.", True),
    ("We grew traffic by 300% in six months.", False),               # not a money claim
    ("If you spend $500 you could make $5,000.", False),             # hypothetical, second person
    ("According to a survey, bloggers made $5,000 a month.", False),  # third party
    ("Did I make $1,000 from it?", False),                           # question
    ("My clients made $10,000 with this.", False),                   # someone else's result
    ("I never made $100 from ads.", False),                          # negation
    ("\"I made $5,000 in a week,\" one reader wrote.", False),        # quotation
    ("I spent $30 on this mister and it works.", False),             # a purchase price, not a result claim
])
def test_only_high_confidence_own_money_claims_qualify(s, ok):
    assert T.high_confidence(s) is ok


def test_claim_sentence_removed_and_an_emptied_paragraph_goes_whole():
    edits, why = T.claim_removals(RAW, "Best tools")
    assert why == ""
    new = T.apply_edits(RAW, edits)
    assert CLAIM1 not in new and CLAIM2 not in new
    assert "Good tools save hours every week and the right one depends on your workflow. The list below covers" in new
    assert "<!-- wp:paragraph -->\n<p></p>" not in new and new.count("<!-- wp:paragraph -->") == RAW.count("<!-- wp:paragraph -->") - 1
    assert '<img src="https://ex.com/a.jpg"' in new
    assert T._guard(RAW, new) == ""
    assert [e["paragraph_removed"] for e in edits] == [False, True]


@pytest.mark.parametrize("wrap", [
    "<!-- wp:quote -->\n<blockquote class=\"wp-block-quote\"><p>{c}</p></blockquote>\n<!-- /wp:quote -->",
    "<div class=\"callout\"><p>{c}</p></div>",
    "<!-- wp:table -->\n<figure class=\"wp-block-table\"><table><tr><td><p>{c}</p></td></tr></table></figure>\n<!-- /wp:table -->",
    "<!-- wp:list -->\n<ul><li>{c}</li></ul>\n<!-- /wp:list -->",
    "<p>{c} <a href=\"https://amzn.to/x\" rel=\"sponsored\">Buy</a></p>",
    "<p>{c} [product id=\"3\"]</p>",
    "<p>{c}<img src=\"https://ex.com/b.jpg\"></p>",
    "<h2>Case study: my results</h2>\n<p>{c}</p>",
])
def test_never_touches_quotes_callouts_tables_lists_links_shortcodes_images_or_results_sections(wrap):
    raw = "<p>Intro paragraph with enough words to count as prose here.</p>\n" + wrap.format(c=CLAIM1)
    assert T.claim_removals(raw, "Tools")[0] == []


def test_a_page_about_its_own_results_or_built_on_claims_is_left_to_the_owner():
    assert T.claim_removals(RAW, "My Income Report for March")[0] == []
    many = "".join(f"<p>We earned ${n},000 from this blog in month {n}.</p>\n" for n in range(1, 7))
    edits, why = T.claim_removals(many, "Blog tips")
    assert edits == [] and "claim sentences" in why


# ---------------- claim clusters (real paragraphs from the scratch measurement, 2026-12-08) ----------------

LEAD = "<p>Picking a name is the first real decision you make, and it shapes how readers and search engines see the site.</p>\n"
TAIL = "".join(f"<p>Step {i}: compare registrars on renewal price, privacy and transfer rules before you pay for "
               f"anything at all.</p>\n" for i in range(1, 17))


def _plan(par, before=LEAD, after=TAIL):
    raw = before + f"<p>{par}</p>\n" + after
    return raw, T.claim_plan(raw, "How to register a domain name")


@pytest.mark.parametrize("par, gone, kept", [
    # "Generated $47" and "First month: $8,400" are the same story as "I spent $3,000": they go with it, and so do the
    # scraps that lean on them ("Same content." ... "Different domain.")
    ("I learned this the hard way with a site called BestGadgetReviews2021.com. I spent $3,000 on content. "
     "Generated $47 in commissions. The name screamed amateur blogger. Three months later, I bought GearLabPro.com "
     "for $12,900 from a squatter. First month: $8,400 in commissions. Same content. Same affiliate links. Different domain.",
     ["I spent $3,000", "Generated $47", "I bought GearLabPro.com", "First month: $8,400", "Same content.", "Different domain."],
     "I learned this the hard way with a site called BestGadgetReviews2021.com. The name screamed amateur blogger."),
    # "My income plummeted from $15,000/month" is the author's own income figure beside "I lost $127,000"
    ("I panicked. I frantically published more posts, believing volume was the solution. It wasn't. "
     "My income plummeted from $15,000/month to $1,200. I lost $127,000 over the next year.",
     ["$15,000/month", "$127,000"],
     "I panicked. I frantically published more posts, believing volume was the solution. It wasn't."),
    # "That's 17% of my revenue", "I had 347 subscribers" and the plan price are the same story as "made $347"
    ("I screwed this up too. My first online business made $347 in month three. I was on Creator Pro at $59/month. "
     "That's 17% of my revenue going to email features I wasn't even using. I had 347 subscribers. I didn't need "
     "advanced deliverability tracking. I needed to send more emails and stop worrying about shiny features.",
     ["made $347", "$59/month", "17% of my revenue", "347 subscribers"],
     "I screwed this up too. I didn't need advanced deliverability tracking. I needed to send more emails and stop "
     "worrying about shiny features."),
    # "You can skip that expense." leans on the removed sentence
    ("I spent $1,247 on courses before creating this system. You can skip that expense. The free resources are "
     "better than most paid ones because they don't overcomplicate.",
     ["$1,247", "skip that expense"], "The free resources are better than most paid ones because they don't overcomplicate."),
])
def test_a_claim_goes_with_its_cluster(par, gone, kept):
    raw, plan = _plan(par)
    assert plan["owner"] == [] and plan["why"] == ""
    [e] = plan["edits"]
    assert e["paragraph_removed"] is False and e["paragraph_after"] == kept
    new = T.apply_edits(raw, plan["edits"])
    for g in gone:
        assert g not in new
    assert kept in new and LEAD in new and TAIL in new
    assert T._guard(raw, new) == ""


@pytest.mark.parametrize("par", [
    # "The consultant" leans on "consultations", "Then I found" on the story: nothing of the paragraph is left
    "Look, I spent $12,450 on numerology consultations over 18 months before I discovered the gift number calculator "
    "that revealed my true talents in 47 seconds. The consultant charged me $450 per session, gave me vague advice "
    "like trust your path, and I walked away more confused than when I started. Then I found the calculator that "
    "actually works-and it's free.",
    # what is left is under MIN_PARAGRAPH_WORDS words
    "Let's compare. I've spent $12,450 testing these tools. Here's the real breakdown.",
    "I've spent $127,453.21 testing numerology services over the past 5 years. Here's what you're actually paying for.",
    # "It's the same one" leans on the removed sentence
    "I spent 3 years and $47,291 testing different systems before landing on this formula. It's the same one Jasmin "
    "Prasad used to predict her 2024 career shift from the numbers in her water dreams.",
])
def test_a_paragraph_left_as_a_fragment_or_too_short_goes_whole(par):
    raw, plan = _plan(par)
    assert plan["owner"] == []
    [e] = plan["edits"]
    assert e["paragraph_removed"] is True
    new = T.apply_edits(raw, plan["edits"])
    assert new == LEAD + TAIL


def test_the_consultant_sentence_never_stays_without_its_lead_in():
    par = ("Look, I spent $12,450 on numerology consultations over 18 months before I discovered the calculator. "
           "The consultant gave me vague advice and I walked away more confused than when I started, every single time "
           "for well over a year of sessions.")
    raw, plan = _plan(par)
    assert "The consultant" not in T.apply_edits(raw, plan["edits"])


@pytest.mark.parametrize("par, before, after, reason", [
    # whose $47K/month is it? the owner says
    ("Don't buy from squatters unless the site is already making money. I paid $8,500 for a .com once. "
     "The .net was making $47K/month, so it made sense. Don't overpay early.", LEAD, TAIL, "no clear owner"),
    # the story runs on into the next paragraph
    ("I spent $4,200 in legal fees on my 3rd site because I ignored this step.", LEAD,
     "<p>Generated $47 in commissions that month, and the letter arrived a week later by registered mail.</p>\n",
     "next paragraph"),
    ("I spent $4,200 in legal fees on my 3rd site because I ignored this step.", LEAD,
     "<p>That money would have paid for a year of hosting, two themes and a proper logo for the brand.</p>\n",
     "leans on a removed sentence"),
    ("I spent $4,200 in legal fees on my 3rd site because I ignored this step. Check trademarks first.",
     "<p>Here is what happened to me when I skipped the trademark search on a new domain:</p>\n", TAIL,
     "introduces a removed sentence"),
    # a short remainder that holds a link cannot be dropped without the owner
    ("I spent $4,200 in legal fees on my 3rd site. Read <a href=\"https://ex.com/tm/\">the trademark guide</a>.",
     LEAD, TAIL, "holds a link"),
])
def test_an_unclean_cluster_goes_to_the_owner_with_the_removals_proposed(par, before, after, reason):
    raw, plan = _plan(par, before, after)
    assert any(reason in o for o in plan["owner"]), plan["owner"]
    assert plan["edits"]                                             # the proposal the owner sees
    edits, why = T.claim_removals(raw, "How to register a domain name")
    assert edits == [] and why.startswith("the owner decides")


def test_an_owner_cluster_page_becomes_a_draft_and_nothing_is_saved(home):
    par = ("Don't buy from squatters unless the site is already making money. I spent $8,500 for a .com once. "
           "The .net was making $47K/month, so it made sense. Don't overpay early.")
    raw = RAW.replace(f"<p>{CLAIM2}</p>", f"<p>{par}</p>").replace(f" {CLAIM1}", "")
    FakeWP.posts = {URL: {"id": 11, "kind": "posts", "raw": raw, "link": URL, "title": "Best tools", "modified": "2026-11-01T00:00:00"}}
    out = T.run(_ctx(home), home.site, apply=True)
    assert FakeWP.saves == [] and out.get("tier_a_owner_drafts") == 1
    [draft] = R.load("ex.com")
    assert draft["source"] == "tier a claims" and draft["status"] == "drafted" and draft["url"] == URL
    kept = ("Don't buy from squatters unless the site is already making money. The .net was making $47K/month, so it "
            "made sense. Don't overpay early.")
    assert draft["ops"] == [{"op": "remove_sentences", "match": "I spent $8,500 for a .com once.", "paragraph_before": par,
                             "sentences": ["I spent $8,500 for a .com once."], "paragraph_after": kept,
                             "paragraph_removed": False, "required": True, "allow_drop": []}]
    assert "no clear owner" in draft["why"] and draft["preview"]["ok"] is True
    assert drafts_issue.KINDS["tier a claims"]
    plan = store.read_json(store.data("tier_a", "ex.com.json"), {})
    assert plan["owner"][0]["why"] == "claims need the owner"


@pytest.mark.parametrize("s, ok", [
    ("Generated $47 in commissions.", True),
    ("First month: $8,400 in commissions.", True),
    ("The site was making $2,300/month when I got the letter.", True),
    ("The consultant charged me $450 per session.", True),
    ("I had 347 subscribers.", True),
    ("I'm 100% sure about this.", False),                            # a percentage that is no figure of growth
    ("Shah Rukh Khan's $870M empire?", False),                       # someone else's money
    ("They charge $500 for information you could find on Google.", False),
    ("The basic plan costs $29 a month.", False),
])
def test_companion_sentences(s, ok):
    assert T.companion(s) is ok


# ---------------- YMYL ----------------

@pytest.mark.parametrize("title, url, ymyl", [
    ("7-Day Slim-Down Guide to Lose Weight Fast This Summer", "https://gearuptofit.com/weight-loss/ways-to-lose-weight-for-summer/", True),
    ("Refined Carbs Dangers: How They Impact Your Health and Weight", "https://gearuptofit.com/nutrition/stop-eating-refined-carbs/", True),
    ("Medical Supervision in Low-Calorie Diets: 7 Expert Secrets", "https://gearuptofit.com/nutrition/700-calories-a-day/", True),
    ("Treadmill Belly Fat Loss Secrets for Rapid Results", "https://gearuptofit.com/fitness/use-treadmill-to-lose-belly-fat/", True),
    ("Epley Maneuver Benefits for Vertigo Relief", "https://gearuptofit.com/fitness/easy-exercises-to-help-you-relieve-from-tinnitus-and-vertigo/", False),
    ("Garmin Instinct 3 Review: Features, Battery and AMOLED vs MIP", "https://gearuptofit.com/review/garmin-instinct-3/", False),
    ("Dynamic Warm-Up Routines Before Outdoor Runs", "https://gearuptofit.com/running/dynamic-warmup-routines-outdoor-running/", False),
    ("Best Passive Income Ideas", "https://ex.com/make-money/passive-income/", True),
    ("How to Repot a Monstera", "https://ex.com/plants/repot-monstera/", False),
])
def test_ymyl_classifier_on_gearuptofit_titles(title, url, ymyl):
    assert T.is_ymyl(title, "", url)[0] is ymyl


def test_ymyl_classifier_counts_categories():
    assert T.is_ymyl("Morning routine ideas", "", "https://ex.com/routine/", ["Supplements"]) == (True, "supplements")


def test_ymyl_classifier_on_gearuptofit_pages_in_data():
    """The committed audit of gearuptofit.com: every page under /weight-loss/ or /nutrition/ is guarded, every
    guarded page names its term, and the review pages without a health word are not."""
    rows = json.loads((ROOT / "data" / "audit" / "gearuptofit.com.json").read_text(encoding="utf-8"))
    rows = [r for r in (rows.values() if isinstance(rows, dict) else rows) if isinstance(r, dict) and r.get("url")]
    if not rows:
        pytest.skip("no gearuptofit audit in data/")
    guarded = 0
    for r in rows:
        hit, term = T.is_ymyl(r.get("title", ""), r.get("h1", ""), r["url"])
        if "/weight-loss/" in r["url"] or "/nutrition/" in r["url"]:
            assert hit, r["url"]
        if hit:
            guarded += 1
            assert term
    assert 0 < guarded < len(rows)


# ---------------- summary grounding ----------------

PAGE = ("Tool 1 works with Trello and costs 12 dollars a month. The basic plan covers 3 users and 10 projects. "
        "It is the best choice for small teams.")


@pytest.mark.parametrize("summary, why", [
    ("Tool 1 works with Trello and costs 12 dollars a month. The basic plan covers 3 users and 10 projects.", ""),
    # the page's order is the alignment rule (review 2026-12-08): a reordered restatement goes, even a harmless one
    ("Tool 1 costs 12 dollars a month and works with Trello. The basic plan covers 3 users and 10 projects.", "order"),
    ("Tool 1 costs 15 dollars a month. It works with Trello.", "number 15"),
    ("Tool 1 works with Asana. The plan covers 3 users.", "'Asana'"),
    ("Tool 1 is the cheapest option. It works with Trello.", "cheapest"),
    ("Tool 1 is guaranteed to save time. It works with Trello.", "guaranteed"),
    ("We use Tool 1 daily. It works with Trello.", "first person"),
    ("Tool 1 works with Trello.", "1 sentences"),
    ("See https://other.com for more. Tool 1 works with Trello.", "address"),
    (" ".join(["Tool 1 works with Trello."] * 3) + " " + "word " * 50, "words"),
])
def test_summary_must_be_grounded_in_the_page(summary, why):
    problem = T.grounding_problem(summary, PAGE, "Best tools")
    assert (problem == "") if not why else (why in problem), problem


# a summary with no price, rating or spec (those go to the owner: product claims)
SUMMARY_OK = "Tool 1 works with Trello on the basic plan. It covers 3 users and 10 projects for small teams."

MICE = ("Snap traps are the fastest way to catch mice in a garage. Place 3 traps along the walls, 2 feet apart. "
        "Check them every morning. Peanut butter works well as bait. Mice breed quickly, so act within a week. "
        "Step 5: seal gaps with steel wool.")


@pytest.mark.parametrize("summary, why", [         # the review's new facts (2026-12-08): each is rejected
    ("Snap traps catch mice in a garage. Peppermint oil and ultrasonic repellers also keep mice away for good.", "Peppermint"),
    ("Snap traps catch mice in a garage. Mice spread hantavirus and salmonella, so wear gloves and a respirator.", "spread"),
    ("Snap traps catch mice in a garage. Place seven traps along the walls and check them every morning.", "number 7"),
    ("Snap traps do not catch mice in a garage. Check them every morning and seal gaps with steel wool.", "negation"),
    ("Snap traps catch mice in a garage. Each trap catches 5 mice with peanut butter bait.", "5 with 'mice'"),
    ("Snap traps catch mice in a garage. Place 3 traps along the walls, two meters apart.", "meters"),
    ("Snap traps are the fastest way to catch mice in a garage. Place 3 traps along the walls, 2 feet apart, and check "
     "them every morning.", ""),
])
def test_summary_new_facts_are_rejected(summary, why):
    problem = T.grounding_problem(summary, MICE, "How to Get Rid of Mice in the Garage")
    assert (problem == "") if not why else (why in problem), problem


def test_a_page_that_opens_with_an_answer_gets_no_summary():
    assert T.opens_with_answer("<p>Quick answer: Tool 1.</p>" + RAW, "which tool")
    assert T.opens_with_answer(f'<p class="{T.SUMMARY_MARK}">x</p>', "")


# ---------------- the run ----------------

class FakeWP:
    posts: dict = {}
    saves: list = []
    cats: list = []
    down_after_save = False

    def __init__(self, domain):
        self.last_modified = "2026-12-08T09:00:00"

    def find(self, url):
        p = FakeWP.posts.get(url)
        return dict(p) if p else None

    def get(self, kind, pid):
        return next((dict(p) for p in FakeWP.posts.values() if p["id"] == pid), None)

    features: frozenset = frozenset()
    keeps: list = []

    def helper_features(self):
        return FakeWP.features

    def save(self, kind, pid, content, keep_modified=False):
        # a small engine edit: the helper is asked to keep the modified date whenever it offers that
        assert keep_modified is ("keep_modified" in FakeWP.features)
        FakeWP.keeps.append(keep_modified)
        FakeWP.saves.append((pid, content))
        for p in FakeWP.posts.values():
            if p["id"] == pid:
                p["raw"] = content
                self.last_modified = p.get("modified") if keep_modified else "2026-12-08T10:00:00"
        return content

    def categories(self, kind, pid):
        return list(FakeWP.cats)


class Drafter:
    def __init__(self, summary=""):
        self.available = bool(summary)
        self.summary = summary
        self.calls = 0
        self.last = None

    def json(self, system, prompt, schema, max_tokens=0, tier=""):
        self.calls += 1
        assert tier == "standard"
        return {"summary": self.summary}


def _live(url, ua=None):
    raw = next((p["raw"] for p in FakeWP.posts.values() if p["link"] == url.split("?")[0]), "")
    if FakeWP.down_after_save and FakeWP.saves:
        return SimpleNamespace(status=500, headers={}, text="", error="")
    return SimpleNamespace(status=200, headers={}, text=f"<html><body>{raw}</body></html>", error="")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "sites.yaml").write_text(
        "repository: example/aeo\nowner: sam\nauto_fix: [content_tier_a]\ncontent_tier_a:\n  daily_cap: 3\n"
        "dashboard_url: https://dash.example.pages.dev\nsites:\n  - domain: ex.com\n", encoding="utf-8")
    FakeWP.posts = {URL: {"id": 11, "kind": "posts", "raw": RAW, "link": URL, "title": "Best tools", "modified": "2026-11-01T00:00:00"}}
    FakeWP.saves, FakeWP.cats, FakeWP.down_after_save, FakeWP.features, FakeWP.keeps = [], [], False, frozenset(), []
    monkeypatch.setattr(wpmod, "WordPress", FakeWP)
    monkeypatch.setattr(wpmod, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(T, "fetch_as", _live)
    monkeypatch.setattr(T, "fetch", _live)
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    monkeypatch.setattr(R, "hold", lambda day, domain=None: (False, ""))
    from aeo import quality
    monkeypatch.setattr(quality, "refresh_targets", lambda d: [
        {"url": u, "title": p["title"], "claims": [{"kind": "money"}]} for u, p in FakeWP.posts.items() if "spent $" in p["raw"] or "earned $" in p["raw"]])
    cfg = load(tmp_path / "sites.yaml")
    return SimpleNamespace(cfg=cfg, site=cfg.sites[0], path=tmp_path)


def _ctx(h, drafter=None):
    return Ctx(cfg=h.cfg, day=DAY, drafter=drafter or Drafter(), log=lambda *a: None, deliver=False)


def _audit(h, rows):
    store.write_json(store.data("audit", "ex.com.json"), {r["url"]: {"kind": "article", "status": 200, **r} for r in rows})


def test_claims_removed_in_one_save_with_backup_record_and_live_check(home):
    out = T.run(_ctx(home), home.site, apply=True)
    assert out.get("tier_a_live") == 1
    assert len(FakeWP.saves) == 1                                   # every edit of the page in one save
    new = FakeWP.saves[0][1]
    assert CLAIM1 not in new and CLAIM2 not in new and '<img src="https://ex.com/a.jpg"' in new
    [rec] = [r for r in T.history("ex.com") if r["fix"] == T.KIND]
    assert rec["result"] == "live" and rec["verified"] is True and rec["post_id"] == 11
    assert rec["id"] == "ta-ex-11-20261208"
    assert [e["type"] for e in rec["edits"]] == ["claim_removed", "claim_removed"]
    assert rec["edits"][0]["sentences"] == [CLAIM1] and CLAIM1 in rec["edits"][0]["paragraph_before"]
    assert CLAIM1 not in rec["edits"][0]["paragraph_after"]
    assert rec["backup"].endswith(".html.gz")
    from aeo.modules.fixer import read_backup
    assert read_backup(rec["backup"]) == RAW
    # the prune/quality logic counts it as an engine save
    from aeo.modules import prune
    assert T.KIND in prune.ENGINE_FIXES


def test_dry_run_and_no_provider_change_nothing(home):
    T.run(_ctx(home), home.site, apply=False)
    assert FakeWP.saves == []
    # a summary-only page with no provider: no AI call, no save
    FakeWP.posts = {URL2: {"id": 12, "kind": "posts", "raw": RAW.replace(CLAIM1, "").replace(CLAIM2, "Plain text."),
                           "link": URL2, "title": "Other tools", "modified": ""}}
    _audit(home, [{"url": URL2, "title": "Other tools", "issues": [{"code": "no_direct_answer"}], "question": "what is the cheapest software for agencies"}])
    d = Drafter()
    T.run(_ctx(home, d), home.site, apply=True)
    assert FakeWP.saves == [] and d.calls == 0


def test_pause_stops_tier_a_an_update_hold_does_not_and_the_daily_cap_holds(home, monkeypatch):
    monkeypatch.setattr(R, "hold", lambda day, domain=None: (True, "core update rolling out"))
    control.record("site", "ex.com", "pause", cfg=home.cfg)
    assert T.run(_ctx(home), home.site, apply=True)["held"] == "site paused" and FakeWP.saves == []
    control.record("site", "ex.com", "resume", cfg=home.cfg)
    # 2026-12-09: no-new-fact edits judge no traffic change, so a Google update hold does not stop them
    FakeWP.posts[URL2] = {"id": 12, "kind": "posts", "raw": RAW, "link": URL2, "title": "Other tools", "modified": ""}
    home.cfg.raw["content_tier_a"] = {"daily_cap": 1}
    T.run(_ctx(home), home.site, apply=True)
    assert len(FakeWP.saves) == 1
    plan = store.read_json(store.data("tier_a", "ex.com.json"), {})
    assert any("daily cap" in s["reason"] for s in plan["skipped"])
    T.run(_ctx(home), home.site, apply=True)                         # same day again: still capped
    assert len(FakeWP.saves) == 1


def test_a_page_that_stops_answering_is_restored_from_the_backup(home):
    FakeWP.down_after_save = True
    T.run(_ctx(home), home.site, apply=True)
    [rec] = [r for r in T.history("ex.com") if r["fix"] == T.KIND]
    assert rec["result"] == "reverted"
    assert FakeWP.posts[URL]["raw"] == RAW and len(FakeWP.saves) == 2


def test_wordpress_changing_the_content_on_save_is_undone(home, monkeypatch):
    monkeypatch.setattr(FakeWP, "save", lambda self, kind, pid, content, keep_modified=False: (
        FakeWP.saves.append((pid, content)), FakeWP.posts[URL].update(raw=content + "<p>filter</p>" if len(FakeWP.saves) == 1 else content),
        FakeWP.posts[URL]["raw"])[2])
    T.run(_ctx(home), home.site, apply=True)
    [rec] = [r for r in T.history("ex.com") if r["fix"] == T.KIND]
    assert rec["result"] == "reverted" and FakeWP.posts[URL]["raw"] == RAW


def test_summary_added_on_an_ordinary_page_and_sent_to_the_owner_on_a_ymyl_page(home):
    plain = RAW.replace(CLAIM1, "").replace(CLAIM2, "Plain text here.")
    FakeWP.posts = {URL2: {"id": 12, "kind": "posts", "raw": plain, "link": URL2, "title": "Other tools", "modified": ""},
                    URL3: {"id": 13, "kind": "posts", "raw": plain, "link": URL3, "title": "Keto diet guide", "modified": ""}}
    _audit(home, [{"url": URL2, "title": "Other tools", "issues": [{"code": "no_direct_answer"}], "question": "what is the cheapest software for agencies", "impressions": 50},
                  {"url": URL3, "title": "Keto diet guide", "issues": [{"code": "no_direct_answer"}], "question": "keto", "impressions": 40}])
    d = Drafter(SUMMARY_OK)
    T.run(_ctx(home, d), home.site, apply=True)
    assert [pid for pid, _ in FakeWP.saves] == [12]                  # the YMYL page is not saved
    assert FakeWP.saves[0][1].startswith(f'<!-- wp:paragraph {{"className":"{T.SUMMARY_MARK}"}} -->')
    [rec] = [r for r in T.history("ex.com") if r["fix"] == T.KIND]
    assert rec["edits"][0]["type"] == "summary_added" and rec["result"] == "live"
    [draft] = R.load("ex.com")
    assert draft["url"] == URL3 and draft["source"] == "tier a summary" and draft["status"] == "drafted"
    assert draft["ops"][0]["op"] == "insert_at_start" and draft["preview"]["ok"] is True
    assert draft["preview_file"] == f"reports/{DAY}/previews/{draft['id']}.html"
    assert "Trello" in store.path(draft["preview_file"]).read_text(encoding="utf-8")


def test_a_category_makes_a_page_ymyl_and_unreadable_categories_count_as_ymyl(home, monkeypatch):
    plain = RAW.replace(CLAIM1, "").replace(CLAIM2, "Plain text here.")
    FakeWP.posts = {URL2: {"id": 12, "kind": "posts", "raw": plain, "link": URL2, "title": "Other tools", "modified": ""}}
    _audit(home, [{"url": URL2, "title": "Other tools", "issues": [{"code": "no_direct_answer"}], "question": "what is the cheapest software for agencies"}])
    FakeWP.cats = ["Supplements"]
    d = Drafter(SUMMARY_OK)
    T.run(_ctx(home, d), home.site, apply=True)
    assert FakeWP.saves == [] and R.load("ex.com")[0]["source"] == "tier a summary"


def test_an_ungrounded_summary_is_never_saved(home):
    plain = RAW.replace(CLAIM1, "").replace(CLAIM2, "Plain text here.")
    FakeWP.posts = {URL2: {"id": 12, "kind": "posts", "raw": plain, "link": URL2, "title": "Other tools", "modified": ""}}
    _audit(home, [{"url": URL2, "title": "Other tools", "issues": [{"code": "no_direct_answer"}], "question": "what is the cheapest software for agencies"}])
    T.run(_ctx(home, Drafter("Tool 1 is the cheapest at 9 dollars a month. It works with Notion.")), home.site, apply=True)
    assert FakeWP.saves == []
    plan = store.read_json(store.data("tier_a", "ex.com.json"), {})
    assert any("summary:" in s["reason"] for s in plan["skipped"])


def test_revert_restores_the_backup_once_and_refuses_after_other_changes(home):
    T.run(_ctx(home), home.site, apply=True)
    rid = T.history("ex.com")[0]["id"]
    out = T.revert(_ctx(home), home.site, rid)
    assert out["result"] == "live" and FakeWP.posts[URL]["raw"] == RAW
    assert T.revert(_ctx(home), home.site, rid)["result"] == "refused"       # already undone
    rec = next(r for r in T.history("ex.com") if r["id"] == rid)
    assert rec["undone"]["date"] == str(DAY)
    # an undone page is never edited again
    assert URL not in [c["url"] for c in T.candidates(home.site, date(2027, 3, 1))]


def test_revert_refuses_when_the_post_changed_since(home):
    T.run(_ctx(home), home.site, apply=True)
    rid = T.history("ex.com")[0]["id"]
    FakeWP.posts[URL]["raw"] += "<p>owner edit</p>"
    out = T.revert(_ctx(home), home.site, rid)
    assert out["result"] == "refused" and "changed" in out["detail"]
    assert FakeWP.posts[URL]["raw"].endswith("<p>owner edit</p>")


def test_section_findings_detect_only():
    html_ = ("<h2>Specs</h2><h2>Specs</h2><table><tr><td>Weight</td><td>12 oz</td></tr></table>"
             "<p>The weight is 14 oz in total.</p><h3>Empty</h3><h3>Next</h3><p>x</p>")
    kinds = {f["type"] for f in T.section_findings(html_)}
    assert kinds == {"empty_section", "duplicate_heading", "contradiction"}


# ---------------- drafting volume, previews ----------------

def test_drafts_per_day_from_sites_yaml_and_redrafts_count():
    cfg = SimpleNamespace(raw={"drafting": {"drafts_per_site_per_day": 3}})
    assert R.drafts_per_day(cfg) == 3
    assert R.drafts_per_day(SimpleNamespace(raw={})) == R.MAX_DRAFTS_PER_SITE == 2
    assert R.drafts_per_day(SimpleNamespace(raw={"drafting": {"drafts_per_site_per_day": "9"}})) == 2
    items = [{"source": "engine draft", "created": str(DAY)},
             {"source": "engine draft", "created": "2026-11-01", "history": [{"date": str(DAY), "event": "updated", "detail": "engine draft"}]},
             {"source": "owner request", "created": str(DAY)}]
    assert R.drafted_today(items, DAY) == 2


def test_drafting_runs_every_morning(monkeypatch):
    from aeo import cli
    seen = {}
    monkeypatch.setattr(R, "run", lambda ctx, site, apply=False, draft_new=False, tier_a=False: seen.update(d=draft_new, t=tier_a) or {})
    ctx = Ctx(cfg=SimpleNamespace(), day=date(2026, 12, 9), drafter=Drafter(), log=lambda *a: None, deliver=False)   # a Wednesday
    args = SimpleNamespace(autopilot=True, slot="morning", apply=False, no_fix=False, draft=False, command="autopilot")
    cli.run_step("refresh", ctx, [SimpleNamespace(domain="ex.com")], args)
    assert seen == {"d": True, "t": True}
    args.slot = "afternoon"
    cli.run_step("refresh", ctx, [SimpleNamespace(domain="ex.com")], args)
    assert seen == {"d": False, "t": False}


def test_preview_escapes_everything(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    rec = {"id": "r-ex-1-20261208", "url": "https://ex.com/a/", "why": "<script>x</script>", "source": "engine draft"}
    rel = previews.write(rec, "Title\n\nOld <b>text</b> here.", "Title\n\nNew <b>text</b> here.", DAY)
    doc = store.path(rel).read_text(encoding="utf-8")
    assert "<script>" not in doc and "&lt;script&gt;" in doc and "<del>Old</del>" in doc and "<ins>New</ins>" in doc
    out = tmp_path / "dist"
    copied = dash._copy_previews(out, DAY)
    assert copied == [f"previews/{DAY}/r-ex-1-20261208.html"] and (out / copied[0]).is_file()
    assert dash._preview_url(rel, DAY) == copied[0]
    assert dash._preview_url(rel, date(2027, 1, 30)) == ""
    assert dash._preview_url("reports/../x.html", DAY) == ""


# ---------------- the drafts issue and batch approval ----------------

class GH:
    def __init__(self):
        self.calls, self.issues, self.next = [], [], 40

    def __call__(self, method, path, **kw):
        self.calls.append((method, path, kw))
        if method == "GET" and path == "/issues":
            return SimpleNamespace(ok=True, status_code=200, json=lambda: [dict(i) for i in self.issues if i["state"] == "open"])
        if method == "POST" and path == "/issues":
            self.next += 1
            it = {"number": self.next, "title": kw["json"]["title"], "state": "open", "body": kw["json"]["body"]}
            self.issues.append(it)
            return SimpleNamespace(ok=True, status_code=201, json=lambda: dict(it))
        if method == "PATCH" and path.startswith("/issues/"):
            n = int(path.rsplit("/", 1)[1])
            for i in self.issues:
                if i["number"] == n:
                    i.update(kw["json"])
            return SimpleNamespace(ok=True, status_code=200, json=lambda: {})
        return SimpleNamespace(ok=True, status_code=200, json=lambda: {})


def _drafts(n=3):
    raw = "<p>Old paragraph one here.</p>\n<p>Old paragraph two here.</p>\n"
    for i in range(1, n + 1):
        rec = R.add("ex.com", {"url": f"https://ex.com/p{i}/", "post_id": i, "why": f"page {i}",
                               "ops": [{"op": "replace_paragraph", "match": "Old paragraph one here.",
                                        "html": f"<p>New paragraph {i} here.</p>", "required": True}],
                               "evidence_needed": [{"id": "e1", "ask": "your photo", "anchor": "Old"}]}, DAY, "engine draft")
        items = R.load("ex.com")
        r = next(x for x in items if x["id"] == rec["id"])
        pv = R.preview(r, raw, set(), DAY, "raw")
        assert pv["ok"]
        r["preview_file"] = previews.write(r, R.page_text(raw), R.page_text(pv["result"].raw), DAY)
        R.save("ex.com", items)
    return R.load("ex.com")


def test_drafts_issue_lists_waiting_drafts_and_batch_approval_is_the_fact_check(home, monkeypatch):
    gh = GH()
    monkeypatch.setattr(notify, "_gh", gh)
    monkeypatch.setattr(notify, "inbox_available", lambda: True)
    recs = _drafts(3)
    res = drafts_issue.flush(home.cfg, DAY, log=lambda *a: None)
    assert res["issue"] == 41 and res["drafts"] == 3
    issue = gh.issues[0]
    assert issue["title"] == f"AEO drafts {DAY}" and "/approve-all" in issue["body"]
    assert f"https://dash.example.pages.dev/previews/{DAY}/{recs[0]['id']}.html" in issue["body"]
    assert "@" not in issue["body"]
    # a second morning run on the same day updates the same issue, numbers unchanged
    drafts_issue.flush(home.cfg, DAY, log=lambda *a: None)
    assert len(gh.issues) == 1 and [it["n"] for it in drafts_issue.batch_for(41)["items"]] == [1, 2, 3]

    reply = comment_control.run("/approve 1,3\n/reject 2", by="sam", cfg=home.cfg, issue=41)
    assert reply.count("recorded `d-") == 3, reply
    for d in control.pending():
        R.decide(d["target"], d["decision"], DAY, by="sam", via="github", note=d["note"])
    by_id = {r["id"]: r for r in R.load("ex.com")}
    a = by_id[recs[0]["id"]]
    assert a["status"] == "approved" and a["approved"]["fact_checked"] is True
    assert a["approved"]["fact_check_evidence"] == "owner batch approval #41"
    assert by_id[recs[1]["id"]]["status"] == "rejected" and by_id[recs[2]["id"]]["status"] == "approved"


def test_approve_all_and_a_draft_changed_after_listing_is_refused(home, monkeypatch):
    gh = GH()
    monkeypatch.setattr(notify, "_gh", gh)
    monkeypatch.setattr(notify, "inbox_available", lambda: True)
    recs = _drafts(2)
    drafts_issue.flush(home.cfg, DAY, log=lambda *a: None)
    # draft 2 is redrafted after it was listed
    R.add("ex.com", {"url": "https://ex.com/p2/", "post_id": 2, "ops": [{"op": "replace_paragraph", "match": "Old paragraph two here.",
                                                                       "html": "<p>Other words.</p>", "required": True}]}, DAY, "engine draft")
    items = R.load("ex.com")
    items[1]["preview"] = {"ok": True}
    R.save("ex.com", items)
    reply = comment_control.run("/approve-all", by="sam", cfg=home.cfg, issue=41)
    assert reply.count("recorded `d-") == 1 and "changed after it was listed" in reply, reply
    # outside a drafts issue a batch command records nothing
    assert "not recorded" in comment_control.run("/approve-all", by="sam", cfg=home.cfg, issue=None)
    assert "not recorded" in comment_control.run("/approve 1", by="sam", cfg=home.cfg, issue=99)


def test_batch_commands_parse_apart_from_single_approvals():
    cmds, _ = comment_control.read("/approve-all\n/approve 1, 3\n/reject 2\n/approve r-ex-1-20261208\nfact-checked")
    assert [(c["kind"], c["decision"], c["target"]) for c in cmds] == [
        ("batch", "approve", "all"), ("batch", "approve", "1,3"), ("batch", "reject", "2"), ("refresh", "approve", "r-ex-1-20261208")]
    assert comment_control.parse("/approve-all") == []


def test_flush_does_nothing_outside_actions(home):
    _drafts(1)
    assert drafts_issue.flush(home.cfg, DAY, log=lambda *a: None) is None


def test_content_tier_a_is_a_known_fix_everywhere():
    assert "content_tier_a" in control.FIXES
    js = (ROOT / "functions" / "api" / "[[path]].js").read_text(encoding="utf-8")
    assert '"content_tier_a"' in js
    app = (ROOT / "aeo" / "dashboard" / "app.js").read_text(encoding="utf-8")
    assert 'FIXES.push("content_tier_a")' in app


def test_ai_summaries_per_run_are_bounded(home):
    plain = RAW.replace(CLAIM1, "").replace(CLAIM2, "Plain text here.")
    urls = [f"https://ex.com/blog/p{i}/" for i in range(20)]
    FakeWP.posts = {u: {"id": 100 + i, "kind": "posts", "raw": plain, "link": u, "title": f"Page {i}", "modified": ""} for i, u in enumerate(urls)}
    _audit(home, [{"url": u, "title": f"Page {i}", "issues": [{"code": "no_direct_answer"}],
                   "question": "what is the cheapest software for agencies"} for i, u in enumerate(urls)])
    d = Drafter("Tool 9 costs 99 euros. It works with Notion.")          # never grounded
    T.run(_ctx(home, d), home.site, apply=True)
    assert d.calls == T.SUMMARY_TRIES and FakeWP.saves == []


def test_dashboard_shows_tier_a_edits_with_undo_and_drafts_with_previews(tmp_path, monkeypatch):
    from test_dashboard_v4 import TODAY, _render
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "sites.yaml").write_text("repository: example/aeo\nowner: sam\nsites:\n  - domain: ex.com\n", encoding="utf-8")
    store.write_json(store.data("fixes", "ex.com.json"), [
        {"id": "ta-ex-11-20261203", "fix": T.KIND, "date": str(TODAY), "url": URL, "post_id": 11, "result": "live", "ymyl": False,
         "edits": [{"type": "claim_removed", "sentences": [CLAIM1], "paragraph_before": "x", "paragraph_after": "", "paragraph_removed": True}],
         "words_before": 100, "words_after": 92}])
    rec = R.add("ex.com", {"url": URL2, "post_id": 12, "why": "page", "ops": [{"op": "replace_paragraph", "match": "Old one here.",
                                                                           "html": "<p>New one here.</p>", "required": True}]}, TODAY, "engine draft")
    items = R.load("ex.com")
    items[0]["preview"] = {"ok": True}
    items[0]["preview_file"] = previews.write(items[0], "Old one here.", "New one here.", TODAY)
    R.save("ex.com", items)
    store.write_json(store.data("drafts", "batches.json"), {"batches": [{"issue": 41, "date": str(TODAY), "updated": str(TODAY),
                                                                        "items": [{"n": 1, "id": rec["id"], "state": "open"}]}]})
    out = dash.build(tmp_path / "dist", today=TODAY)
    data = json.loads((out / "data.json").read_text(encoding="utf-8"))
    data.update(json.loads((out / "more.json").read_text(encoding="utf-8")))      # v21 (C30.F): deferred keys
    assert data["content_edits"][0]["undo"] == "python -m aeo revert-content ta-ex-11-20261203 --site ex.com"
    assert data["refreshes"][0]["preview_url"] == f"previews/{TODAY}/{rec['id']}.html"
    assert (out / data["refreshes"][0]["preview_url"]).is_file()
    assert data["drafts_issue"]["open"] == 1 and data["drafts_issue"]["url"].endswith("/issues/41")
    view = _render(out / "data.json", f"{TODAY}T08:00:00Z", "refresh")["views"]["refresh"]["main"]
    assert "No-new-fact edits (Tier A)" in view and "revert-content ta-ex-11-20261203" in view and CLAIM1 in view
    assert "/approve-all" in view and "issue #41" in view


# ---------------- independent review of 5e5e6d3 (2026-12-08): one regression test per finding ----------------

PLAIN = RAW.replace(CLAIM1, "").replace(CLAIM2, "Plain text here.")


@pytest.mark.parametrize("title, url", [
    ("Is Rat Poison Safe Around Dogs and Kids?", "https://micegoneguide.com/rat-poison-safe-pets/"),
    ("Are Snake Plants Toxic to Cats?", "https://plantastichaven.com/snake-plant-toxic-cats/"),
    ("Pre-Workout Side Effects You Should Know", "https://gearuptofit.com/fitness/pre-workout-side-effects/"),
    ("How Much Money Can You Make With Affiliate Marketing?", "https://affiliatemarketingforsuccess.com/how-much-money/"),
    ("Creatine Supplementation for Beginners", "https://gearuptofit.com/fitness/creatine-guide/"),
    ("Natural Remedies for Insomnia", "https://ex.com/sleep/natural-remedies-insomnia/"),
    ("Hantavirus From Mice: What to Know", "https://micegoneguide.com/hantavirus-mice/"),
    ("Angel Number 888 Meaning for Money and Wealth", "https://mysticaldigits.com/angel-number-888/"),
    ("Best Testosterone Boosters", "https://gearuptofit.com/testosterone-boosters/"),
    ("How Much Do Affiliate Marketers Earn per Month", "https://affiliatemarketingforsuccess.com/affiliate-earn/"),
    ("Pothos", "https://plantastichaven.com/pothos-toxic-to-cats-and-dogs/"),       # real page (data/audit)
])
def test_review_1_ymyl_guard_misses(title, url):
    assert T.is_ymyl(title, "", url)[0]


def test_review_1_ymyl_reads_strong_h2s_and_the_summary_not_the_body():
    # owner decision 2026-12-08: the guard is the page's topic and what the summary says, never incidental body words
    assert T.is_ymyl("Garage tips", headings=["Is rat poison safe for dogs?"])[0]
    assert T.is_ymyl("Garage tips", summary="Mice carry hantavirus, so wear gloves.")[0]
    assert T.is_ymyl("Plant care", body="The sap is toxic. Symptoms include drooling. Toxicity varies by plant.") == (False, "")
    assert T.is_ymyl("How to repot a snake plant", headings=["Is it safe to repot in winter?", "Budget pots"]) == (False, "")


@pytest.mark.parametrize("title, url, summary, ymyl", [
    ("How to Propagate Pothos in Water", "https://plantastichaven.com/propagate-pothos-in-water/", "", False),
    ("Pothos Toxic to Cats and Dogs", "https://plantastichaven.com/pothos-toxic-to-cats-and-dogs/", "", True),
    ("How to Seal Gaps Mice Use", "https://micegoneguide.com/seal-gaps-mice-use/", "", False),
    ("Is Rat Poison Safe Around Dogs and Kids?", "https://micegoneguide.com/rat-poison-safety/", "", True),
    ("Life Path Number 7 Meaning", "https://mysticaldigits.com/life-path-7/", "", False),
    ("Life Path Number 7 Meaning", "https://mysticaldigits.com/life-path-7/", "Sevens attract money through careful study.", True),
])
def test_guard_is_the_page_topic(title, url, summary, ymyl):
    assert T.is_ymyl(title, "", url, summary=summary)[0] is ymyl


def test_review_1_the_pothos_page_in_data_is_guarded():
    rows = json.loads((ROOT / "data" / "audit" / "plantastichaven.com.json").read_text(encoding="utf-8"))
    rows = rows.values() if isinstance(rows, dict) else rows
    hit = [r for r in rows if isinstance(r, dict) and "pothos-toxic-to-cats-and-dogs" in str(r.get("url"))]
    if not hit:
        pytest.skip("no pothos page in data/audit")
    assert T.is_ymyl(hit[0].get("title", ""), hit[0].get("h1", ""), hit[0]["url"])[0]


@pytest.mark.parametrize("title, url, raw, summary, product", [
    ("Garmin Instinct 3 Review", "https://ex.com/review/garmin/", "", "", True),
    ("Best Snap Traps", "https://ex.com/best-snap-traps/", "", "", True),
    # affiliate links elsewhere on a page do not make it a product page (owner decision 2026-12-08)
    ("Garage tips", "https://ex.com/garage/", '<p><a href="https://amzn.to/x" rel="sponsored">Buy</a></p>', "", False),
    ("Best Running Shoes for Flat Feet", "https://ex.com/best-running-shoes/", "", "", True),
    ("Garage tips", "https://ex.com/garage/", "", "This is the best trap for garages.", True),
    ("Garage tips", "https://ex.com/garage/", "", "It costs $29 a month. It works with Trello.", True),
    ("Garage tips", "https://ex.com/garage/", "", "It is rated 4.5 out of 5. It works well.", True),
    ("Garage tips", "https://ex.com/garage/", "", "It holds a 5000 mAh battery. It works well.", True),
    ("Garage tips", "https://ex.com/garage/", "", "Seal the gaps first. Then set the traps.", False),
])
def test_review_3_product_pages_and_product_facts_wait_for_the_owner(title, url, raw, summary, product):
    assert T.is_product(title, "", url, raw, summary)[0] is product


def test_review_3_a_summary_with_a_price_goes_to_the_owner(home):
    FakeWP.posts = {URL2: {"id": 12, "kind": "posts", "raw": PLAIN, "link": URL2, "title": "Other tools", "modified": ""}}
    _audit(home, [{"url": URL2, "title": "Other tools", "issues": [{"code": "no_direct_answer"}], "question": "what is the cheapest software for agencies"}])
    T.run(_ctx(home, Drafter("Tool 1 works with Trello and costs 12 dollars a month on the basic plan. It covers 3 users "
                             "and 10 projects.")), home.site, apply=True)
    assert FakeWP.saves == []
    [draft] = R.load("ex.com")
    assert draft["source"] == "tier a summary" and "price" in draft["why"]


def _ymyl_page(home):
    FakeWP.posts = {URL3: {"id": 13, "kind": "posts", "raw": PLAIN, "link": URL3, "title": "Keto diet guide", "modified": ""}}
    _audit(home, [{"url": URL3, "title": "Keto diet guide", "issues": [{"code": "no_direct_answer"}], "question": "keto"}])


def test_review_4_a_rejected_owner_summary_is_not_redrafted(home):
    from datetime import timedelta
    _ymyl_page(home)
    d = Drafter(SUMMARY_OK)
    T.run(_ctx(home, d), home.site, apply=True)
    [first] = R.load("ex.com")
    R.decide(f"ex.com:{first['id']}", "reject", DAY)
    ctx2 = _ctx(home, d)
    ctx2.day = DAY + timedelta(days=1)
    T.run(ctx2, home.site, apply=True)
    assert [r["status"] for r in R.load("ex.com")] == ["rejected"] and d.calls == 1


def test_review_5_a_published_owner_summary_carries_the_mark_and_never_doubles(home):
    _ymyl_page(home)
    T.run(_ctx(home, Drafter(SUMMARY_OK)), home.site, apply=True)
    [rec] = R.load("ex.com")
    after = R.apply_op(PLAIN, rec["ops"][0], set())
    assert f'class="{T.SUMMARY_MARK}"' in after and T.opens_with_answer(after, "keto")
    with pytest.raises(R.RefreshError):
        R.apply_op(after, rec["ops"][0], set())                        # a second summary: refused
    assert T.place_summary(after, SUMMARY_OK)[1] == "the page already has a summary"


def test_review_6_each_site_gets_a_share_of_the_ai_budget_and_the_order_turns_daily(monkeypatch):
    from aeo import cli
    sites = [SimpleNamespace(domain=f"s{i}.com", wordpress=True) for i in range(9)]
    ctx = SimpleNamespace(cfg=SimpleNamespace(sites=sites), drafter=SimpleNamespace(budget=40, used=0), day=DAY, log=lambda *a: None)
    assert R.ai_share(ctx) == 4
    seen = []
    monkeypatch.setattr(cli.refresh, "run", lambda ctx, site, **kw: seen.append(site.domain) or {})
    args = SimpleNamespace(autopilot=False, apply=False, slot="", command="refresh", draft=False, no_fix=False)
    out = cli.run_step("refresh", ctx, list(sites), args)
    k = DAY.toordinal() % 9
    assert seen == [s.domain for s in sites[k:] + sites[:k]] and list(out) == [s.domain for s in sites]


def test_review_6_a_failed_summary_is_not_asked_again_for_30_days(home):
    from datetime import timedelta
    FakeWP.posts = {URL2: {"id": 12, "kind": "posts", "raw": PLAIN, "link": URL2, "title": "Other tools", "modified": ""}}
    _audit(home, [{"url": URL2, "title": "Other tools", "issues": [{"code": "no_direct_answer"}], "question": "what is the cheapest software for agencies"}])
    d = Drafter("Tool 1 works with Asana. It covers 3 users.")         # not grounded
    T.run(_ctx(home, d), home.site, apply=True)
    assert d.calls == 1
    for later in (1, 29):
        ctx = _ctx(home, d)
        ctx.day = DAY + timedelta(days=later)
        T.run(ctx, home.site, apply=True)
    assert d.calls == 1
    ctx = _ctx(home, d)
    ctx.day = DAY + timedelta(days=31)
    T.run(ctx, home.site, apply=True)
    assert d.calls == 2


def test_review_6_no_new_ai_work_after_the_run_clock(home, monkeypatch):
    import time as _t
    monkeypatch.setattr(R, "STARTED", _t.monotonic() - 2 * 3600)
    FakeWP.posts = {URL2: {"id": 12, "kind": "posts", "raw": PLAIN, "link": URL2, "title": "Other tools", "modified": ""}}
    _audit(home, [{"url": URL2, "title": "Other tools", "issues": [{"code": "no_direct_answer"}], "question": "what is the cheapest software for agencies"}])
    d = Drafter(SUMMARY_OK)
    T.run(_ctx(home, d), home.site, apply=True)
    assert d.calls == 0 and FakeWP.saves == []


def test_review_7_owner_drafts_count_in_the_daily_draft_budget(home):
    home.cfg.raw["drafting"] = {"drafts_per_site_per_day": 1}
    plain = PLAIN
    FakeWP.posts = {URL3: {"id": 13, "kind": "posts", "raw": plain, "link": URL3, "title": "Keto diet guide", "modified": ""},
                    "https://ex.com/blog/supplement-guide/": {"id": 14, "kind": "posts", "raw": plain,
                                                             "link": "https://ex.com/blog/supplement-guide/",
                                                             "title": "Supplement guide", "modified": ""}}
    _audit(home, [{"url": URL3, "title": "Keto diet guide", "issues": [{"code": "no_direct_answer"}], "question": "keto"},
                  {"url": "https://ex.com/blog/supplement-guide/", "title": "Supplement guide",
                   "issues": [{"code": "no_direct_answer"}], "question": "supplements"}])
    d = Drafter(SUMMARY_OK)
    T.run(_ctx(home, d), home.site, apply=True)
    assert len(R.load("ex.com")) == 1 and R.drafted_today(R.load("ex.com"), DAY) == 1 and d.calls == 1


def test_review_8_with_the_helper_the_modified_date_is_kept(home):
    FakeWP.features = frozenset({"keep_modified"})
    T.run(_ctx(home), home.site, apply=True)
    assert FakeWP.keeps and all(FakeWP.keeps)
    [rec] = [r for r in T.history("ex.com") if r["fix"] == T.KIND]
    assert rec["kept_modified"] is True


def test_review_8_without_the_helper_tier_a_shares_the_date_moving_cap(home):
    from aeo.modules import fixer
    store.write_json(store.data("fixes", "ex.com.json"), [
        {"id": f"f{i}", "fix": "internal_links", "date": str(DAY), "url": f"https://ex.com/x{i}/", "post_id": 100 + i,
         "result": "live"} for i in range(home.cfg.daily_cap_for(home.site))])
    T.run(_ctx(home), home.site, apply=True)
    assert FakeWP.saves == []
    skipped = store.read_json(store.data("tier_a", "ex.com.json"), {})["skipped"]
    assert any("non_substantive_daily_cap" in s["reason"] for s in skipped)
    assert T.KIND in fixer.NON_SUBSTANTIVE        # and the fixer counts Tier A's date-moving saves


def test_review_9_a_fixer_save_the_same_day_holds_the_post(home):
    for result in ("saved", "saving"):
        store.write_json(store.data("fixes", "ex.com.json"), [
            {"id": "f1", "fix": "internal_links", "date": str(DAY), "url": URL, "post_id": 11, "result": result}])
        T.run(_ctx(home), home.site, apply=True)
        assert FakeWP.saves == [], result


def test_review_nit_summary_goes_after_the_content_h1_and_never_into_a_builder_layout(home):
    raw = "<h1>Other tools</h1>\n" + PLAIN
    FakeWP.posts = {URL2: {"id": 12, "kind": "posts", "raw": raw, "link": URL2, "title": "Other tools", "modified": ""}}
    _audit(home, [{"url": URL2, "title": "Other tools", "issues": [{"code": "no_direct_answer"}], "question": "what is the cheapest software for agencies"}])
    T.run(_ctx(home, Drafter(SUMMARY_OK)), home.site, apply=True)
    new = FakeWP.saves[-1][1]
    assert new.index("<h1>") < new.index(T.SUMMARY_MARK)
    assert T.place_summary("[vc_row][vc_column]<p>Text here.</p>[/vc_column][/vc_row]", SUMMARY_OK)[0] == ""
    assert T.place_summary('<div class="wp-block-group"><h1>T</h1></div><p>x</p>', SUMMARY_OK)[0] == ""


def test_review_nit_a_revert_that_reads_back_different_is_an_error_and_may_be_retried(home, monkeypatch):
    T.run(_ctx(home), home.site, apply=True)
    [rec] = [r for r in T.history("ex.com") if r["fix"] == T.KIND]
    real = FakeWP.save
    monkeypatch.setattr(FakeWP, "save", lambda self, kind, pid, content, keep_modified=False: (
        FakeWP.posts[URL].update(raw=content + "<p>x</p>"), content + "<p>x</p>")[1])
    out = T.revert(_ctx(home), home.site, rec["id"])
    rec2 = next(r for r in T.history("ex.com") if r["id"] == rec["id"])
    assert out["result"] == "error" and out["retryable"] is True and "undone" not in rec2
    assert any("revert-content" in json.dumps(a) for a in store.open_actions("ex.com"))
    monkeypatch.setattr(FakeWP, "save", real)
    again = T.revert(_ctx(home), home.site, rec["id"])
    assert again["result"] == "live" and FakeWP.posts[URL]["raw"] == RAW


def test_review_nit_a_500_after_the_save_behind_a_bot_challenge_is_restored(home, monkeypatch):
    states = iter(["challenge", "down", "down"])
    monkeypatch.setattr(T, "_state", lambda live: next(states))
    T.run(_ctx(home), home.site, apply=True)
    [rec] = [r for r in T.history("ex.com") if r["fix"] == T.KIND]
    assert rec["result"] == "reverted" and FakeWP.posts[URL]["raw"] == RAW


def test_review_nit_an_older_failed_draft_is_never_overwritten(home):
    from datetime import timedelta
    _ymyl_page(home)
    old = R.add("ex.com", {"url": URL3, "post_id": 13, "ops": [{"op": "replace_paragraph", "match": "Plain text here.",
                                                               "html": "<p>Other.</p>", "required": True}]},
                DAY - timedelta(days=90), "engine draft")
    items = R.load("ex.com")
    items[0]["status"] = "failed"
    R.save("ex.com", items)
    T.run(_ctx(home, Drafter(SUMMARY_OK)), home.site, apply=True)
    [only] = R.load("ex.com")
    assert only["id"] == old["id"] and only["status"] == "failed" and only["source"] == "engine draft"


def test_review_nit_an_error_with_nothing_changed_does_not_hold_the_page(home):
    from datetime import timedelta
    store.write_json(store.data("fixes", "ex.com.json"), [
        {"id": "ta-ex-11-x", "fix": T.KIND, "date": str(DAY - timedelta(days=2)), "url": URL, "post_id": 11,
         "result": "error", "detail": "save failed, nothing changed"}])
    assert [c["url"] for c in T.candidates(home.site, DAY)] == [URL]


@pytest.mark.parametrize("wrap", [
    "<!-- wp:columns -->\n<div class=\"wp-block-columns\"><!-- wp:column -->\n<div class=\"wp-block-column\">{p}</div>\n"
    "<!-- /wp:column --></div>\n<!-- /wp:columns -->",
    "<div id=\"disclaimer-area\">\n{p}\n</div>",
    "<div class=\"pros-list\">\n{p}\n</div>",
    "<div class=\"my-cons\">\n{p}\n</div>",
])
def test_review_nit_columns_and_disclaimer_pros_cons_boxes_are_never_touched(wrap):
    p = f"<!-- wp:paragraph -->\n<p>Some running text before it. {CLAIM1} More text after it here.</p>\n<!-- /wp:paragraph -->"
    raw = "<p>Intro paragraph with enough words to count as prose here.</p>\n" + wrap.format(p=p)
    assert T.claim_plan(raw, "Tools")["edits"] == []


def test_review_nit_a_comment_that_approves_and_rejects_one_draft_records_neither_for_it(home, monkeypatch):
    gh = GH()
    monkeypatch.setattr(notify, "_gh", gh)
    monkeypatch.setattr(notify, "inbox_available", lambda: True)
    _drafts(3)
    drafts_issue.flush(home.cfg, DAY, log=lambda *a: None)
    reply = comment_control.run("/reject 2\n/approve-all", by="sam", cfg=home.cfg, issue=41)
    assert reply.count("recorded `d-") == 2, reply
    assert "both approves and rejects 2" in reply
    assert [d["decision"] for d in control.pending()] == ["approve", "approve"]     # 1 and 3; nothing for 2


def test_review_nit_tier_a_is_switched_on_in_sites_yaml_not_by_a_hand_edited_switch():
    settings = json.loads((ROOT / "control" / "settings.json").read_text(encoding="utf-8"))
    assert all(T.KIND not in v for v in settings.get("fixes", {}).values())
    assert T.KIND in (ROOT / "sites.yaml").read_text(encoding="utf-8")


# ---------------- second-round review of e01eb51 (2026-12-08): one regression test per finding ----------------

FILL = "".join(f"<!-- wp:paragraph -->\n<p>Filler paragraph number {i} with enough words to count as running prose for "
               f"readers today.</p>\n<!-- /wp:paragraph -->\n\n" for i in range(12))
UNOWNED = "The .net was making $47K/month when it sold, and the buyer kept the content."
FREE = "The free plans are good enough for most readers who start out."
OWNER_PAR = ("Don't buy from squatters unless the site is already making money. I spent $8,500 for a .com once. "
             "The .net was making $47K/month, so it made sense. Don't overpay early.")


def _para(inner, attrs="", pcls=""):
    p = f'<p class="{pcls}">' if pcls else "<p>"
    return f"<!-- wp:paragraph{attrs} -->\n{p}{inner}</p>\n<!-- /wp:paragraph -->"


def _filled(body):
    return FILL + body + "\n\n" + FILL


def test_rr1_an_approved_claims_draft_publishes_and_is_never_taken_as_already_in(home, monkeypatch):
    monkeypatch.setattr(R, "fetch_as", _live)
    monkeypatch.setattr(R, "fetch", _live)
    monkeypatch.setattr(R.time, "sleep", lambda s: None)
    raw = RAW.replace(f"<p>{CLAIM2}</p>", f"<p>{OWNER_PAR}</p>").replace(f" {CLAIM1}", "")
    FakeWP.posts = {URL: {"id": 11, "kind": "posts", "raw": raw, "link": URL, "title": "Best tools", "modified": "2026-11-01T00:00:00"}}
    T.run(_ctx(home), home.site, apply=True)
    [draft] = R.load("ex.com")
    assert not R.already_in(raw, R.with_evidence(draft))
    # the old op shape (kept text as a replacement) is not "already in" either while the claim is on the page
    kept = OWNER_PAR.replace(" I spent $8,500 for a .com once.", "")
    assert not R.already_in(raw, {"ops": [{"op": "replace_paragraph", "match": "I spent $8,500 for a .com once.",
                                           "html": f"<p>{kept}</p>"}]})
    R.decide(f"ex.com:{draft['id']}", "approve", DAY, by="sam", via="github", note='{"fact_checked": true, "waived": "x"}')
    [draft] = R.load("ex.com")
    res = R.publish(_ctx(home), home.site, draft, FakeWP("ex.com"), set())
    new = FakeWP.posts[URL]["raw"]
    assert "I spent $8,500 for a .com once." not in new and kept in new
    assert res["status"] == "live" and res.get("saved") is not False, res
    assert R.already_in(new, R.with_evidence(draft))


def test_rr1_a_summary_copying_a_page_sentence_is_in_only_with_its_mark_and_a_replacement_only_with_the_old_text_gone():
    s = "Tool 1 works with Trello and costs 12 dollars a month on the basic plan. It covers 3 users and 10 projects."
    op = {"op": "insert_at_start", "match": "", "html": f"<p>{s}</p>"}
    assert not R.already_in(PLAIN, {"ops": [op]})
    after = R.apply_op(PLAIN, op, set())
    assert R.already_in(after, {"ops": [op]})
    rep = {"op": "replace_paragraph", "match": "Plain text here.", "html": "<p>New words for this paragraph here.</p>"}
    assert not R.already_in(PLAIN, {"ops": [rep]})
    assert R.already_in(R.apply_op(PLAIN, rep, set()), {"ops": [rep]})


OWNER_CASES = {
    "plain": _para(f"{CLAIM1} {UNOWNED} {FREE}"),
    "aligned": _para(f"{CLAIM1} {UNOWNED} {FREE}", ' {"align":"center"}', "has-text-align-center"),
    "link with target": _para(f'{CLAIM1} {UNOWNED} See <a href="https://x.com/g" target="_blank" rel="noopener">our '
                              "guide</a> for the free plans most readers start with."),
    "code and kbd": _para(f"{CLAIM1} {UNOWNED} Press <kbd>Ctrl</kbd> and <code>S</code> to save the settings in the free plan."),
    "span with class": _para(f'{CLAIM1} {UNOWNED} The <span class="hl">free plans</span> are good enough for most readers '
                             "who start out."),
    "entity apostrophe": _para(f"I&#8217;ve personally spent $12,450 testing these tools. {UNOWNED} {FREE}"),
    "sentence also in a quote": _para(f"{CLAIM1} {UNOWNED} {FREE}") + "\n\n<!-- wp:quote -->\n<blockquote "
                                "class=\"wp-block-quote\"><p>" + CLAIM1 + "</p></blockquote>\n<!-- /wp:quote -->",
    "second paragraph dropped": _para(f"{CLAIM1} {UNOWNED} {FREE}") + "\n\n<!-- wp:heading -->\n<h2>Next</h2>\n"
                                "<!-- /wp:heading -->\n\n" + _para("We spent $3,000 on ads last spring."),
    "two sentences cut": _para(f"{CLAIM1} Same content. {UNOWNED} {FREE}"),
}


@pytest.mark.parametrize("name", list(OWNER_CASES))
def test_rr2_an_owner_claims_draft_applies_exactly_what_its_preview_showed(name):
    raw = _filled(OWNER_CASES[name])
    cp = T.claim_plan(raw, "Tools guide")
    assert cp["owner"] and cp["edits"], cp
    ops = T.owner_ops(cp["edits"])
    assert all(o["op"] == "remove_sentences" and o["match"] == " ".join(o["sentences"]) for o in ops)
    shown = T.apply_edits(raw, cp["edits"])
    assert R.apply_refresh(raw, {"ops": ops}, set()).raw == shown
    assert (CLAIM1 in R.visible(shown)[0]) == (name == "sentence also in a quote")     # the quote keeps its copy
    if name == "two sentences cut":
        assert ops[0]["match"] == f"{CLAIM1} Same content."


def test_rr2_an_owner_edit_of_the_paragraph_after_the_draft_makes_it_stale_and_is_never_reverted(home):
    raw = _filled(_para(f"{CLAIM1} {UNOWNED} {FREE}"))
    ops = T.owner_ops(T.claim_plan(raw, "Tools guide")["edits"])
    edited = raw.replace(FREE, "Since May 2026 the free plans cap exports at 3 a month, so most readers need the paid plan.")
    with pytest.raises(R.Stale):
        R.apply_refresh(edited, {"ops": ops}, set())
    rec = {"ops": ops}
    assert R.preview(rec, edited, set(), DAY, "raw post") == {"ok": False} and rec["preview"]["stale"] is True


@pytest.mark.parametrize("s", [
    "Disclosure: I've earned $300 in commissions from these links.",
    "In the spirit of transparency, we earned $1,500 in affiliate commissions last month.",
    "Full disclosure: I made $2,000 from this program last year.",
])
def test_rr3_a_disclosure_stating_an_amount_stays(s):
    assert not T.high_confidence(s) and not T.companion(s) and not T.unattributed(s)
    raw = _filled(_para(f"{s} The free plans are good enough for most readers who start out with these tools today."))
    assert T.claim_plan(raw, "Tools guide") == {"edits": [], "why": T.NO_CLAIM, "owner": []}     # v15: a refusal says why


GROUND_PAGE = ("Lilies are toxic to cats, not dogs. Snap traps are the fastest way to catch mice in a garage. "
               "Place 3 traps along the walls, 2 feet apart. Check them every morning. Peanut butter works well as bait. "
               "Mice breed quickly, so act within a week. Step 5: seal gaps with steel wool. "
               "The trap costs 12 dollars and lasts 2 years. Mice can squeeze through a gap of 6 mm. "
               "In 2019 the city banned glue traps. Glue traps are cruel and slow. Ultrasonic repellers do not work. "
               "Keep bait away from children and pets. Use gloves when you handle a dead mouse. "
               "Poison works slower than traps and can harm pets.")
GROUND_TITLE = "How to Get Rid of Mice in the Garage"


@pytest.mark.parametrize("summary", [
    "Lilies are toxic to dogs, not cats. Snap traps catch mice in a garage.",                  # reordered
    "Lilies are not toxic to cats. Snap traps catch mice in a garage.",                         # negation moved
    "Ultrasonic repellers work well in a garage. Snap traps catch mice quickly.",               # negation dropped
    "Ultrasonic repellers work. Snap traps catch mice in a garage.",
    "Place 2 traps along the walls, 3 feet apart. Check them every morning.",                   # numbers swapped
    "Place 3 traps along the walls, 6 mm apart. Check them every morning.",                     # unit swapped
    "Place 2-3 traps along the walls. Check them every morning.",                               # range invented
    "Snap traps cost 2 to 12 dollars. Check them every morning.",
    "Traps work slower than poison. Check them every morning.",                                  # comparative flipped
    "Traps are slower than poison and can harm pets. Check them every morning.",
    "In 2019 the city banned snap traps. Check them every morning.",                             # subject/date moved
    "If mice breed, poison can harm children. Check traps every morning.",                     # conditional added
    "Poison is safe around pets. Check traps every morning.",
    "Glue traps work well as bait in a garage. Peanut butter is cruel and slow.",
    "Peanut butter traps mice in a week. Gloves are the fastest way to catch mice.",            # subjects swapped
    "The trap lasts 12 dollars and costs 2 years. Check them every morning.",
    "Peanut butter is toxic to children and pets. Keep bait away from them.",                   # new hazard
    "Mice must be poisoned within a week. Check traps every morning.",                          # new imperative
    "All mice can squeeze through a gap. Check traps every morning.",
    "Pets should handle a dead mouse with gloves. Check traps every morning.",
    "Poison can harm pets within a week. Check traps every morning.",
    "The trap costs 12 dollars a year. Check them every morning.",                              # time qualifier added
    "The trap lasts two weeks. Check them every morning.",
])
def test_rr4_meaning_changing_recombinations_are_rejected(summary):
    assert T.grounding_problem(summary, GROUND_PAGE, GROUND_TITLE) != ""


@pytest.mark.parametrize("summary", [
    "Snap traps are the fastest way to catch mice in a garage. Place 3 traps along the walls, 2 feet apart, and check "
    "them every morning.",
    "Peanut butter works well as bait. Glue traps are cruel and slow, and ultrasonic repellers do not work.",
])
def test_rr4_faithful_summaries_pass(summary):
    assert T.grounding_problem(summary, GROUND_PAGE, GROUND_TITLE) == ""


def _issue(monkeypatch, n=3):
    monkeypatch.setattr(notify, "_gh", GH())
    monkeypatch.setattr(notify, "inbox_available", lambda: True)
    recs = _drafts(n)
    drafts_issue.flush(home_cfg := load(store.path("sites.yaml")), DAY, log=lambda *a: None)
    return recs, home_cfg


@pytest.mark.parametrize("body, recorded, refused", [
    ("/approve-all\n/reject {id2}", {1, 3}, 2),                  # the reject names the draft id, not its number
    ("/approve 1,3\n/reject ex.com:{id1}", {3}, 1),
    ("/approve {id2}\nwaive: none\n/reject 2\n/approve 3", {3}, 2),
])
def test_rr5_a_batch_that_approves_and_rejects_one_draft_by_id_records_neither_for_it(home, monkeypatch, body, recorded, refused):
    recs, cfg = _issue(monkeypatch)
    ids = {i + 1: r["id"] for i, r in enumerate(recs)}
    reply = comment_control.run(body.format(id1=ids[1], id2=ids[2]), by="sam", cfg=cfg, issue=41)
    got = {d["target"].split(":")[-1]: d["decision"] for d in control.pending()}
    assert set(got) == {ids[n] for n in recorded} and all(v == "approve" for v in got.values()), reply
    assert ids[refused] not in got and "both approves and rejects" in reply, reply


def test_rr5_one_id_approved_and_rejected_outside_a_drafts_issue_records_neither(home, monkeypatch):
    recs, cfg = _issue(monkeypatch, 1)
    reply = comment_control.run(f"/approve {recs[0]['id']}\nwaive: none\n/reject {recs[0]['id']}", by="sam", cfg=cfg)
    assert control.pending() == [] and "both approves and rejects" in reply


# ---------------- second-round review nits ----------------

def test_rr_nit_a_cut_between_line_breaks_leaves_one():
    raw = _filled(_para(f"First line of the paragraph with a few words.<br>{CLAIM1}<br>Third line of the paragraph with "
                        "enough words here."))
    [e] = T.claim_plan(raw, "Tools guide")["edits"]
    assert e["replacement"] == ("First line of the paragraph with a few words.<br>Third line of the paragraph with enough "
                                "words here.")


@pytest.mark.parametrize("par, gone, kept", [
    (f"Let me be honest about what this cost me. {CLAIM1} The free plans are good enough for most readers who start out "
     "with these tools today.", "Let me be honest", "The free plans"),
    (f"{CLAIM1} Was it worth it? The free plans are good enough for most readers who start out with these tools today.",
     "Was it worth it?", "The free plans"),
    # ordinary advice stays: only a subject that points back at the removed figure goes with it
    (f"{CLAIM1} It is important to compare plans before you pay for anything on a yearly basis.", CLAIM1,
     "It is important to compare plans"),
    (f"{CLAIM1} Then compare the free plans before you pay for anything on a yearly basis.", CLAIM1, "Then compare"),
    (f"{CLAIM1} These tools all have free plans that are good enough for most readers today.", CLAIM1, "These tools"),
])
def test_rr_nit_lead_ins_and_stranded_questions_go_ordinary_advice_stays(par, gone, kept):
    raw = _filled(_para(par))
    plan = T.claim_plan(raw, "Tools guide")
    assert plan["owner"] == []
    [e] = plan["edits"]
    assert gone not in e["paragraph_after"] and e["paragraph_after"].startswith(kept), e


@pytest.mark.parametrize("s", [
    "We spent $1,200 on the espresso machine and it still works after five years.",
    "I paid $1,499 for the Pro license, which includes two years of updates.",
])
def test_rr_nit_a_first_hand_product_purchase_is_experience_and_stays(s):
    assert not T.high_confidence(s) and not T.companion(s) and not T.unattributed(s)
    raw = _filled(_para(f"{s} The free plans are good enough for most readers who start out with these tools today."))
    assert T.claim_plan(raw, "Espresso at home") == {"edits": [], "why": T.NO_CLAIM, "owner": []}


def test_rr_nit_a_product_summary_with_no_draft_room_waits_30_days(home):
    from datetime import timedelta
    home.cfg.raw["drafting"] = {"drafts_per_site_per_day": 0}
    FakeWP.posts = {URL2: {"id": 12, "kind": "posts", "raw": PLAIN, "link": URL2, "title": "Other tools", "modified": ""}}
    _audit(home, [{"url": URL2, "title": "Other tools", "issues": [{"code": "no_direct_answer"}], "question": "what is the cheapest software for agencies"}])
    d = Drafter("Tool 1 works with Trello and costs 12 dollars a month on the basic plan. It covers 3 users and 10 projects.")
    T.run(_ctx(home, d), home.site, apply=True)
    assert d.calls == 1 and R.load("ex.com") == [] and FakeWP.saves == []
    assert "ex.com/blog/other-tools" in json.dumps(store.read_json(store.data("tier_a", "ex.com-summaries.json"), {}))
    ctx = _ctx(home, d)
    ctx.day = DAY + timedelta(days=1)
    T.run(ctx, home.site, apply=True)
    assert d.calls == 1


def test_rr_nit_a_helper_save_whose_date_moved_counts_against_the_cap(home, monkeypatch):
    FakeWP.features = frozenset({"keep_modified"})
    FakeWP.posts = {u: {"id": i, "kind": "posts", "raw": RAW, "link": u, "title": "Best tools", "modified": "2026-11-01T00:00:00"}
                    for i, u in ((11, URL), (12, URL2))}
    cap = home.cfg.daily_cap_for(home.site)
    store.write_json(store.data("fixes", "ex.com.json"), [
        {"id": f"f{i}", "fix": "internal_links", "date": str(DAY), "url": f"https://ex.com/x{i}/", "post_id": 100 + i,
         "result": "live"} for i in range(cap - 1)])
    real = FakeWP.save

    def moved(self, kind, pid, content, keep_modified=False):
        out = real(self, kind, pid, content, keep_modified)
        self.last_modified = "2026-12-08T10:00:00"           # the helper did not keep the date
        return out
    monkeypatch.setattr(FakeWP, "save", moved)
    T.run(_ctx(home), home.site, apply=True)
    assert len(FakeWP.saves) == 1
    [rec] = [r for r in T.history("ex.com") if r["fix"] == T.KIND]
    assert rec["kept_modified"] is False
    skipped = store.read_json(store.data("tier_a", "ex.com.json"), {})["skipped"]
    assert any("did not keep the modified date" in s["reason"] for s in skipped), skipped


@pytest.mark.parametrize("per_day, tier_b_drafts, written", [
    (1, True, ["engine draft"]),                      # the refresh draft comes first; Tier A's waits
    (2, True, ["engine draft", "tier a claims"]),     # Tier A's uses what is left
    (1, False, ["tier a claims"]),                    # nothing drafted for Tier B: the room is Tier A's
])
def test_rr_nit_refresh_drafts_come_before_tier_a_owner_drafts(home, monkeypatch, per_day, tier_b_drafts, written):
    home.cfg.raw["drafting"] = {"drafts_per_site_per_day": per_day}
    raw = RAW.replace(f"<p>{CLAIM2}</p>", f"<p>{OWNER_PAR}</p>").replace(f" {CLAIM1}", "")
    FakeWP.posts = {URL: {"id": 11, "kind": "posts", "raw": raw, "link": URL, "title": "Best tools", "modified": ""}}
    monkeypatch.setattr(T, "enabled", lambda ctx, site: True)
    monkeypatch.setattr(R, "draft_order", lambda site, day, items: [] if any(r["url"] == URL2 for r in items)
                        else [{"url": URL2, "title": "Other tools"}])
    monkeypatch.setattr(R.requests, "get", lambda *a, **k: SimpleNamespace(text="<html></html>"))
    monkeypatch.setattr(R, "rendered", lambda url, pid: (PLAIN, ""))
    monkeypatch.setattr(R, "draft", lambda ctx, site, cand, html_, modified, seo_current=None: {
        "url": cand["url"], "why": "lost rankings", "ops": [{"op": "replace_paragraph", "match": "Plain text here.",
                                                             "html": "<p>New words for this paragraph.</p>", "required": True,
                                                             "allow_drop": []}]} if tier_b_drafts else None)
    R.run(_ctx(home, Drafter(SUMMARY_OK)), home.site, apply=True, draft_new=True, tier_a=True)
    assert [r["source"] for r in R.load("ex.com")] == written
    assert FakeWP.saves == []


def test_rr_nit_the_dashboard_shows_a_remove_sentences_edit(tmp_path, monkeypatch):
    from test_dashboard_v4 import TODAY, _render
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "sites.yaml").write_text("repository: example/aeo\nowner: sam\nsites:\n  - domain: ex.com\n", encoding="utf-8")
    raw = _filled(_para(f"{CLAIM1} {UNOWNED} {FREE}"))
    ops = T.owner_ops(T.claim_plan(raw, "Tools guide")["edits"])
    rec = R.add("ex.com", {"url": URL, "post_id": 11, "why": "claims", "ops": ops}, TODAY, "tier a claims")
    out = dash.build(tmp_path / "dist", today=TODAY)
    view = _render(out / "data.json", f"{TODAY}T08:00:00Z", f"refresh/{rec['id']}")["views"][f"refresh/{rec['id']}"]["main"]
    assert "Remove sentences" in view and CLAIM1 in view and f"{UNOWNED} {FREE}" in view


def test_v13_an_undo_is_live_only_when_the_page_shows_it(home, monkeypatch):
    """A 200 alone is not "live": the removed sentences must be back on the cache-bypassing fetch."""
    T.run(_ctx(home), home.site, apply=True)
    rid = T.history("ex.com")[0]["id"]
    edited = FakeWP.posts[URL]["raw"]
    monkeypatch.setattr(T, "fetch_as", lambda url, ua=None: SimpleNamespace(status=200, headers={}, error="",
                                                                            text=f"<html><body>{edited}</body></html>"))
    out = T.revert(_ctx(home), home.site, rid)       # the page cache still serves the edited copy
    assert out["result"] == "saved" and "not visible yet" in out["detail"] and FakeWP.posts[URL]["raw"] == RAW
