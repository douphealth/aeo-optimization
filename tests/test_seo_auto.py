"""Engine-written SEO titles and meta descriptions (auto_fix seo_title / seo_description, aeo/modules/seo_auto.py).
Owner decision 2026-12-08: edits that add no new facts publish on their own. Tests never touch the network: WordPress,
the live page and the drafting provider are fakes."""
from __future__ import annotations

import csv
import html
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from aeo import control, store
from aeo import wp as wpmod
from aeo.config import load
from aeo.modules import Ctx, fixer, gsc, seo_auto as S, seo_meta
from aeo.modules import refresh as R

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 8)
URL = "https://ex.com/philodendron-propagation/"
URL2 = "https://ex.com/no-description/"
RAW = ("<!-- wp:paragraph -->\n<p>Philodendron propagation in water takes about 3 weeks for roots to form on a healthy cutting. "
       "Cut just below a node and keep the leaves above the water line.</p>\n<!-- /wp:paragraph -->\n\n"
       "<!-- wp:heading -->\n<h2>How to propagate philodendron in water</h2>\n<!-- /wp:heading -->\n\n"
       "<!-- wp:paragraph -->\n<p>Change the water every week so the stem does not rot. Roots of 2 inches are ready for soil.</p>\n"
       "<!-- /wp:paragraph -->\n")
RAW2 = ("<div class=\"callout\"><p>Quick picks: the best traps in this guide are listed below for busy readers.</p></div>\n"
        "<p>In this article we look at mouse traps.</p>\n"
        "<p>Snap traps kill mice quickly when they are baited with peanut butter and set along walls. "
        "Place them every 2 feet where droppings show up.</p>\n")


# ---------------- pure functions ----------------

def _site(**kw):
    return SimpleNamespace(domain="ex.com", name="Example Garden", brand_names=["Example Garden", "ExampleGarden"],
                           brand_terms=[], wordpress=True, owns=lambda u: "ex.com" in u, **kw)


def test_brand_suffix_is_the_pattern_most_titles_use():
    site = _site()
    titles = ["A | Example Garden", "B | Example Garden", "C - Example Garden", "D | Example Garden", "E"]
    assert S.brand_suffix(titles, site) == " | Example Garden"
    assert S.brand_suffix(["A", "B", "C | Example Garden"], site) == ""
    assert S.trailing_brand("How to Water Plants - ExampleGarden", site) == " - ExampleGarden"


def test_title_leads_with_the_query_as_the_page_writes_it():
    sources = ["Philodendron Propagation", "How to propagate philodendron in water", R.page_text(RAW)]
    new, how = S.compose_title("Philodendron Propagation Guide | Example Garden", "Philodendron Propagation",
                               sources, "propagate philodendron in water", " | Example Garden", ["no_query", "ctr"])
    assert how == "query phrase leads the title"
    assert new.startswith("Propagate Philodendron in Water") and len(new) <= 60
    assert S.grounding_problem(new, R.page_text(RAW), "Philodendron Propagation Guide | Example Garden\nPhilodendron Propagation") == ""


def test_title_never_words_a_query_the_page_does_not_write():
    new, why = S.compose_title("Philodendron Propagation Guide", "Philodendron Propagation", [R.page_text(RAW)],
                               "best philodendron fertilizer", "", ["no_query"])
    assert new == "" and "never writes" in why


def test_a_long_title_only_loses_its_brand_never_its_own_words():
    site = _site()
    cur = "String of Pearls Indoor Care: Light, Watering, Soil & Fixes - Example Garden"
    new, how = S.compose_title(cur, "", [], "", "", ["truncated"], S.trailing_brand(cur, site))
    assert new == "String of Pearls Indoor Care: Light, Watering, Soil & Fixes" and "brand" in how
    cur2 = "How to Grow Philodendron: Beginner Growing & Propagation Guide For Everyone"
    assert S.compose_title(cur2, "", [], "", "", ["truncated"])[0] == ""


def test_missing_title_is_the_h1_with_the_site_suffix():
    new, _ = S.compose_title("", "Philodendron Propagation", [], "", " | Example Garden", ["missing"])
    assert new == "Philodendron Propagation | Example Garden"


def test_description_is_the_pages_own_first_answer_sentence_skipping_boxes_and_filler():
    paras = S.answer_sentences(RAW2)
    new, how = S.compose_description("", paras, "snap traps", ["missing"])
    assert new.startswith("Snap traps kill mice quickly when they are baited with peanut butter and set along walls.")
    assert "Quick picks" not in new and "In this article" not in new and len(new) <= 155
    # a description someone wrote stays unless an AI proposal within the page's words replaces it
    assert S.compose_description("Our guide to traps.", paras, "snap traps", ["no_query", "ctr"])[0] == ""


def test_the_pages_own_dashes_and_quotes_are_written_as_the_page_has_them():
    raw = ("<p>Estimate race pace, set training zones and plan calories&mdash;without wading through jargon "
           "or long tables.</p>")
    assert S.compose_description("", S.answer_sentences(raw), "", ["missing"])[0] == \
        "Estimate race pace, set training zones and plan calories—without wading through jargon or long tables."
    cur = "Pothos Care — Light, Water &amp; Soil for “Beginners” | Example Garden"
    new, _ = S.compose_title(cur, "", [], "", "", ["truncated"], S.trailing_brand(cur, _site()))
    assert new == "Pothos Care — Light, Water & Soil for “Beginners”"


@pytest.mark.parametrize("text, problem", [
    ("Philodendron propagation in water takes about 3 weeks.", ""),
    ("Philodendron propagation in water takes about 4 weeks.", "number 4"),
    ("Philodendron Propagation in Water (2026 Guide)", "year 2026"),
    ("The best way to propagate philodendron in water.", "claim word 'best'"),
    ("Philodendron propagation with rooting hormone.", "hormone"),
    ("I propagate philodendron in water.", "first person"),
    ("<b>Philodendron</b> propagation", "markup"),
])
def test_grounding_refuses_any_new_fact_year_claim_or_first_person(text, problem):
    got = S.grounding_problem(text, R.page_text(RAW), "Philodendron Propagation")
    assert (got == "") if not problem else (problem in got)


def test_a_year_already_in_the_field_may_stay():
    old = "Philodendron Propagation 2026"
    assert S.grounding_problem("Philodendron propagation 2026", R.page_text(RAW), old, old=old) == ""
    assert "year" in S.grounding_problem("Philodendron propagation 2026", R.page_text(RAW), old, old="Philodendron Propagation")


def test_ctr_curve_is_the_lower_of_the_site_and_the_industry_curve():
    site = _site()
    rows = [{"page": f"https://ex.com/{i}/", "query": f"q{i}", "position": 3, "clicks": 1, "impressions": 100}
            for i in range(5)]                                                                    # 1% at position 3
    expected, own = S.ctr_curve(rows, site)
    assert own == {3: 0.01} and expected(3) == 0.01
    assert expected(1) == gsc.curve()(1)                         # no own data at position 1: the industry curve
    assert S.ctr_curve(rows[:4], site)[1] == {}                  # fewer than 5 pages: no own figure
    rows = [{**r, "clicks": 30} for r in rows]                                                 # 30%: capped
    assert S.ctr_curve(rows, site)[0](3) == gsc.curve()(3)


# ---------------- the run ----------------

class FakeWP:
    posts: dict = {}
    fields: dict = {}
    writes: list = []
    features = frozenset({"keep_modified", "seo_meta"})
    plugin = "yoast"
    down_after_write = False
    move_date = False

    def __init__(self, domain):
        self.last_modified = None

    def find(self, url):
        p = FakeWP.posts.get(url)
        return dict(p) if p else None

    def get(self, kind, pid):
        return next((dict(p) for p in FakeWP.posts.values() if p["id"] == pid), None)

    def helper_features(self):
        return FakeWP.features

    def seo_plugin(self):
        return FakeWP.plugin

    def get_seo_meta(self, kind, pid):
        return dict(FakeWP.fields.setdefault(pid, {"title": "", "description": ""}))

    def set_seo_meta(self, kind, pid, title=None, description=None, keep_modified=True):
        assert keep_modified is True
        FakeWP.writes.append((pid, title, description))
        f = FakeWP.fields.setdefault(pid, {"title": "", "description": ""})
        if title is not None:
            f["title"] = title
        if description is not None:
            f["description"] = description
        post = next(p for p in FakeWP.posts.values() if p["id"] == pid)
        self.last_modified = "2026-12-08T10:00:00" if FakeWP.move_date else post["modified"]
        return True


SERVED = {URL: ("Philodendron Propagation Guide | Example Garden", "Grow new plants."),
          URL2: ("Mouse Traps | Example Garden", "")}


def _live(url):
    url = url.split("?")[0]
    if FakeWP.down_after_write and FakeWP.writes:
        return SimpleNamespace(status=500, headers={}, text="", error="")
    post = FakeWP.posts[url]
    f = FakeWP.fields.get(post["id"]) or {}
    title = f.get("title") or SERVED[url][0]
    desc = f.get("description") or SERVED[url][1]
    meta = f'<meta name="description" content="{html.escape(desc)}">' if desc else ""
    h1 = "Philodendron Propagation" if url == URL else "Mouse Traps"
    return SimpleNamespace(status=200, headers={}, error="",
                           text=f"<html><head><title>{html.escape(title)}</title>{meta}</head><body><main><h1>{h1}</h1>"
                                f"{post['raw']}</main></body></html>")


def _csv(path: Path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "sites.yaml").write_text(
        "repository: example/aeo\nowner: sam\nauto_fix: [seo_title, seo_description]\nseo_title:\n  daily_cap: 5\n"
        "sites:\n  - domain: ex.com\n    name: Example Garden\n    brand_names: [Example Garden]\n", encoding="utf-8")
    FakeWP.posts = {URL: {"id": 11, "kind": "posts", "raw": RAW, "link": URL, "title": "Philodendron Propagation",
                          "modified": "2026-11-01T00:00:00"},
                    URL2: {"id": 12, "kind": "posts", "raw": RAW2, "link": URL2, "title": "Mouse Traps",
                           "modified": "2026-11-02T00:00:00"}}
    FakeWP.fields, FakeWP.writes, FakeWP.down_after_write, FakeWP.move_date = {}, [], False, False
    FakeWP.features, FakeWP.plugin = frozenset({"keep_modified", "seo_meta"}), "yoast"
    monkeypatch.setattr(wpmod, "WordPress", FakeWP)
    monkeypatch.setattr(wpmod, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(S, "_live", _live)
    monkeypatch.setattr(S.time, "sleep", lambda s: None)
    monkeypatch.setattr(R, "hold", lambda day, domain=None: (False, ""))
    monkeypatch.setattr(fixer, "validate_plan", lambda actions: {"status": "ok", "errors": [], "warnings": []})
    store.write_json(store.data("audit", "ex.com.json"), {
        URL: {"url": URL, "kind": "article", "status": 200, "title": SERVED[URL][0], "meta_description": SERVED[URL][1],
              "h1": "Philodendron Propagation"},
        URL2: {"url": URL2, "kind": "article", "status": 200, "title": SERVED[URL2][0], "meta_description": "", "h1": "Mouse Traps"}})
    _csv(store.data("search", "ex.com", "gsc_queries.csv"), ["page", "query", "clicks", "impressions", "position"], [
        {"page": URL, "query": "propagate philodendron in water", "clicks": 0, "impressions": 400, "position": 4},
        {"page": URL, "query": "example garden philodendron", "clicks": 5, "impressions": 20, "position": 1},
        {"page": URL2, "query": "snap traps", "clicks": 0, "impressions": 30, "position": 9}])
    _csv(store.data("search", "ex.com", "gsc_pages.csv"), ["page", "clicks", "impressions", "position"], [
        {"page": URL, "clicks": 5, "impressions": 420, "position": 4}])
    cfg = load(tmp_path / "sites.yaml")
    return SimpleNamespace(cfg=cfg, site=cfg.sites[0], path=tmp_path)


class Drafter:
    def __init__(self, text=""):
        self.available = bool(text)
        self.text, self.calls, self.last, self.prompts = text, 0, None, []

    def json(self, system, prompt, schema, max_tokens=0, tier=""):
        self.calls += 1
        self.prompts.append(prompt)
        self.last = {"provider": "anthropic", "model": "m", "tier": tier}
        return {"text": self.text}


def _ctx(h, drafter=None):
    return Ctx(cfg=h.cfg, day=DAY, drafter=drafter or Drafter(), log=lambda *a: None, deliver=False)


def _recs():
    return [r for r in S._history("ex.com") if r.get("fix") in S.KINDS]


def test_candidates_from_search_console_with_reasons_branded_queries_left_out(home):
    cands, stats = S.candidates(home.site, DAY, list(S.KINDS))
    by = {c["url"]: c for c in cands}
    assert by[URL]["query"] == "propagate philodendron in water"     # the branded query never leads
    assert "no_query" in by[URL]["reasons"]["seo_title"] and "ctr" in by[URL]["reasons"]["seo_title"]
    assert by[URL2]["reasons"] == {"seo_description": ["missing"]}
    assert cands[0]["url"] == URL                                    # most clicks short first


def test_run_writes_through_the_helper_keeping_the_date_with_backup_records_and_live_check(home):
    out = S.run(_ctx(home), home.site, apply=True)
    assert len(FakeWP.writes) == 2
    pid, title, desc = FakeWP.writes[0]
    assert pid == 11 and title.startswith("Propagate Philodendron in Water") and desc is None   # a written description stays
    assert FakeWP.writes[1] == (12, None, "Snap traps kill mice quickly when they are baited with peanut butter and set along "
                                          "walls. Place them every 2 feet where droppings show up.")
    recs = _recs()
    assert {(r["fix"], r["result"]) for r in recs} == {("seo_title", "live"), ("seo_description", "live")}
    t = next(r for r in recs if r["fix"] == "seo_title")
    assert t["before"] == {"title": ""} and t["served_before"] == SERVED[URL][0] and t["kept_modified"] is True
    assert t["backup"].endswith("-seo_auto.json") and (home.path / t["backup"]).exists()
    assert t["query"] == "propagate philodendron in water" and t["id"] == "sa-ex-11-20261208"
    assert out.get("seo_title_live") == 1 and out.get("seo_description_live") == 1
    # a second run the same day changes nothing: the page was written (REEDIT_DAYS) and the post is held 3 days
    FakeWP.writes.clear()
    S.run(_ctx(home), home.site, apply=True)
    assert FakeWP.writes == []


def test_dry_run_writes_nothing(home):
    out = S.run(_ctx(home), home.site, apply=False)
    assert out["planned"] == 2 and FakeWP.writes == [] and _recs() == []
    plan = store.read_json(store.data("seo_auto", "ex.com.json"), {})
    assert plan["picked"][0]["changes"][0]["before"] == SERVED[URL][0]


def test_daily_cap_per_kind(home):
    (home.path / "sites.yaml").write_text((home.path / "sites.yaml").read_text(encoding="utf-8").replace(
        "seo_title:\n  daily_cap: 5\n", "seo_title:\n  daily_cap: 0\nseo_description:\n  daily_cap: 1\n"), encoding="utf-8")
    cfg = load(home.path / "sites.yaml")
    S.run(Ctx(cfg=cfg, day=DAY, drafter=Drafter(), log=lambda *a: None), cfg.sites[0], apply=True)
    assert [r["fix"] for r in _recs()] == ["seo_description"]


@pytest.mark.parametrize("hold", ["paused", "update"])
def test_paused_site_and_update_hold_write_nothing(home, monkeypatch, hold):
    if hold == "paused":
        monkeypatch.setattr(control, "settings", lambda: {"paused": ["ex.com"], "fixes": {}})
    else:
        monkeypatch.setattr(R, "hold", lambda day, domain=None: (True, "core update rolling out"))
    out = S.run(_ctx(home), home.site, apply=True)
    assert out.get("held") and FakeWP.writes == []


def test_owner_decided_pages_are_never_overwritten(home):
    store.write_json(store.data("fixes", "ex.com.json"), [
        {"date": "2026-10-01", "url": URL, "fix": "seo_meta", "result": "live", "after": {"title": "Owner title"}}])
    S.run(_ctx(home), home.site, apply=True)
    assert all(w[0] != 11 for w in FakeWP.writes)


def test_pending_owner_decision_holds_the_page(home):
    control.record("seo_meta", URL, "set", note='{"title": "Owner words"}', cfg=home.cfg)
    S.run(_ctx(home), home.site, apply=True)
    assert all(w[0] != 11 for w in FakeWP.writes)


def test_sibling_or_own_recent_save_holds_the_post(home):
    store.write_json(store.data("fixes", "ex.com.json"), [
        {"date": "2026-12-07", "url": URL, "fix": "internal_links", "result": "live", "post_id": 11}])
    S.run(_ctx(home), home.site, apply=True)
    assert all(w[0] != 11 for w in FakeWP.writes)
    assert any("held" in s["reason"] for s in store.read_json(store.data("seo_auto", "ex.com.json"))["skipped"])


def test_no_helper_or_no_keep_modified_writes_nothing(home):
    FakeWP.features = frozenset({"seo_meta"})
    out = S.run(_ctx(home), home.site, apply=True)
    assert "keep_modified" in out["waiting"] and FakeWP.writes == []


def test_a_page_that_stops_answering_gets_its_fields_back(home):
    FakeWP.down_after_write = True
    S.run(_ctx(home), home.site, apply=True)
    assert {r["result"] for r in _recs()} == {"reverted"}
    assert FakeWP.fields[11]["title"] == "" and FakeWP.writes[1] == (11, "", None)


def test_a_moved_date_stops_the_site_for_the_day(home):
    FakeWP.move_date = True
    S.run(_ctx(home), home.site, apply=True)
    assert len({w[0] for w in FakeWP.writes}) == 1
    assert store.read_json(store.data("seo_auto", "ex.com.json"))["stopped"]
    assert fixer.moved_today(home.site, DAY) >= 1


def test_owner_revert_restores_every_field_of_the_write_and_the_page_is_never_written_again(home, monkeypatch):
    S.run(_ctx(home), home.site, apply=True)
    monkeypatch.setattr(seo_meta, "fetch_as", lambda url, ua: _live(url))
    monkeypatch.setattr(fixer, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(fixer, "WordPress", FakeWP)
    rec = seo_meta.revert(_ctx(home), home.site, URL)
    assert rec["result"] in fixer.APPLIED and FakeWP.fields[11]["title"] == ""
    assert all(r.get("reverted") for r in _recs() if r["url"] == URL)
    cands, _ = S.candidates(home.site, date(2027, 6, 1), list(S.KINDS))
    assert URL not in {c["url"] for c in cands}


def test_ai_proposal_used_only_when_grounded(home):
    d = Drafter("Propagate Philodendron in Water: Roots in 3 Weeks")
    S.run(_ctx(home, d), home.site, apply=True)
    t = next(r for r in _recs() if r["fix"] == "seo_title")
    assert t["after"]["title"] == "Propagate Philodendron in Water: Roots in 3 Weeks" and t["drafted_by"]["provider"] == "anthropic"


def test_ungrounded_ai_proposal_falls_back_to_the_deterministic_text(home):
    d = Drafter("Propagate Philodendron in Water Fast: Proven 2026 Method")
    S.run(_ctx(home, d), home.site, apply=True)
    t = next(r for r in _recs() if r["fix"] == "seo_title")
    assert "2026" not in t["after"]["title"] and "drafted_by" not in t and d.calls >= 1


def test_ymyl_page_never_asks_the_model(home):
    FakeWP.posts[URL]["raw"] = RAW.replace("<h2>How to propagate philodendron in water</h2>", "<h2>Is philodendron sap toxic?</h2>")
    d = Drafter("Propagate Philodendron in Water")
    S.run(_ctx(home, d), home.site, apply=False)
    assert not any(URL in p for p in d.prompts) and any(URL2 in p for p in d.prompts)


# ---------------- wiring ----------------

def test_switches_recheck_impact_and_gsc_know_the_kinds(home):
    for k in S.KINDS:
        assert k in control.FIXES and control.validate("fix", f"ex.com:{k}", "enable") is None
        assert k in fixer.NON_SUBSTANTIVE and k in fixer.RECHECKABLE
        api = (ROOT / "functions" / "api" / "[[path]].js").read_text(encoding="utf-8")
        app = (ROOT / "aeo" / "dashboard" / "app.js").read_text(encoding="utf-8")
        assert f'FIXES.push("{k}");' in api and f'FIXES.push("{k}");' in app and f"FIX_LABEL.{k} =" in app
    rec = {"fix": "seo_title", "url": URL, "after": {"title": "New Title"}}
    assert fixer.visible(rec, "<html><head><title>New Title</title></head></html>")
    assert not fixer.visible(rec, "<html><head><title>Old</title></head></html>")
    store.write_json(store.data("fixes", "ex.com.json"), [{"date": "2026-12-08", "url": URL, "fix": "seo_description", "result": "live"}])
    assert gsc.recent_seo_meta("ex.com", DAY) == {fixer.norm_url(URL)}


def test_morning_chain_runs_the_step_only_where_switched_on(home):
    from aeo import cli
    assert "seo-auto" in cli.due(DAY, "morning", home.cfg)
    assert cli.due(DAY, "morning", home.cfg).index("seo-auto") > cli.due(DAY, "morning", home.cfg).index("fix")
    home.cfg.auto_fix = ["internal_links"]
    assert "seo-auto" not in cli.due(DAY, "morning", home.cfg)
