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
    ("Tool 1 costs 12 dollars a month and works with Trello. The basic plan covers 3 users and 10 projects.", ""),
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

    def save(self, kind, pid, content, keep_modified=False):
        assert keep_modified is False                     # a content edit: the modified date moves
        FakeWP.saves.append((pid, content))
        for p in FakeWP.posts.values():
            if p["id"] == pid:
                p["raw"] = content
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
    FakeWP.saves, FakeWP.cats, FakeWP.down_after_save = [], [], False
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


def test_pause_hold_and_daily_cap(home, monkeypatch):
    control.record("site", "ex.com", "pause", cfg=home.cfg)
    assert T.run(_ctx(home), home.site, apply=True)["held"] == "site paused" and FakeWP.saves == []
    control.record("site", "ex.com", "resume", cfg=home.cfg)
    monkeypatch.setattr(R, "hold", lambda day, domain=None: (True, "core update rolling out"))
    assert "core update" in T.run(_ctx(home), home.site, apply=True)["held"] and FakeWP.saves == []
    monkeypatch.setattr(R, "hold", lambda day, domain=None: (False, ""))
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
    d = Drafter("Tool 1 works with Trello and costs 12 dollars a month on the basic plan. It covers 3 users and 10 projects.")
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
    d = Drafter("Tool 1 works with Trello and costs 12 dollars a month on the basic plan. It covers 3 users and 10 projects.")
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
    assert data["content_edits"][0]["undo"] == "python -m aeo revert-content ta-ex-11-20261203 --site ex.com"
    assert data["refreshes"][0]["preview_url"] == f"previews/{TODAY}/{rec['id']}.html"
    assert (out / data["refreshes"][0]["preview_url"]).is_file()
    assert data["drafts_issue"]["open"] == 1 and data["drafts_issue"]["url"].endswith("/issues/41")
    view = _render(out / "data.json", f"{TODAY}T08:00:00Z", "refresh")["views"]["refresh"]["main"]
    assert "No-new-fact edits (Tier A)" in view and "revert-content ta-ex-11-20261203" in view and CLAIM1 in view
    assert "/approve-all" in view and "issue #41" in view
