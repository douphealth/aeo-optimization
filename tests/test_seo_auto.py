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
    cur = "Philodendron Guide | Example Garden"
    new, how = S.compose_title(cur, "Philodendron Propagation", sources, "propagate philodendron in water", "",
                               ["no_query", "ctr"], " | Example Garden")
    assert how == "query phrase leads the title"
    assert new == "Propagate Philodendron in Water: Philodendron Guide"     # the current title stays, the brand goes
    assert S.grounding_problem(new, R.page_text(RAW), f"{cur}\nPhilodendron Propagation", old=cur,
                               heads=["Philodendron Propagation", "How to propagate philodendron in water"],
                               brands=["Example Garden"]) == ""
    # the site's consistent brand suffix is kept: then nothing fits
    assert S.compose_title(cur, "Philodendron Propagation", sources, "propagate philodendron in water", " | Example Garden",
                           ["no_query"], " | Example Garden")[0] == ""


def test_title_never_words_a_query_the_page_does_not_write():
    new, why = S.compose_title("Philodendron Propagation Guide", "Philodendron Propagation", [R.page_text(RAW)],
                               "best philodendron fertilizer", "", ["no_query"])
    assert new == "" and "writes the query's words together" in why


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
    assert S.compose_description("", S.answer_sentences(raw), "", ["missing"], topic="Race Pace and Training Zones")[0] == \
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


def test_ctr_bar_is_the_industry_curve_scaled_by_the_sites_own_ratio_without_the_page_itself():
    site = _site()
    rows = [{"page": f"https://ex.com/{i}/", "query": f"plant question {i}", "position": 3, "clicks": 5, "impressions": 400}
            for i in range(10)]
    m = S.ctr_model(rows, site)
    assert not m["suppressed"] and m["ratio"] < 1
    v = S.ctr_verdict(m, "https://ex.com/0/")
    c = gsc.curve()(3)
    exp = 400 * c * min(1.0, (45 + S.SITE_PRIOR_CLICKS) / (9 * 400 * c + S.SITE_PRIOR_CLICKS))
    assert v["expected"] == pytest.approx(exp) and not v["gap"]    # 5 clicks is this site's normal: no verdict
    assert S.poisson_cdf(0, 3.0) == pytest.approx(0.0498, abs=1e-4) and S.poisson_cdf(2, 0) == 1.0
    # a page with no clicks where the rest of the site earns its curve: a verdict
    rows2 = [{**r, "clicks": round(400 * c)} for r in rows[1:]] + [{**rows[0], "clicks": 0}]
    assert S.ctr_verdict(S.ctr_model(rows2, site), "https://ex.com/0/")["gap"]


def test_D4_no_ctr_verdict_on_a_site_with_almost_no_non_branded_clicks_nor_on_a_tiny_sample():
    site = _site()
    rows = [{"page": "https://ex.com/a/", "query": "philodendron care", "position": 6, "clicks": 0, "impressions": 455},
            {"page": "https://ex.com/b/", "query": "example garden", "position": 1, "clicks": 40, "impressions": 60}]
    m = S.ctr_model(rows, site)
    assert m["suppressed"] and not S.ctr_verdict(m, "https://ex.com/a/")["gap"]     # branded clicks do not count
    rows = [{"page": f"https://ex.com/{i}/", "query": f"plant question {i}", "position": 2.5, "clicks": 30, "impressions": 300}
            for i in range(5)] + [{"page": "https://ex.com/a/", "query": "philodendron care", "position": 8, "clicks": 0,
                                   "impressions": 120}]
    v = S.ctr_verdict(S.ctr_model(rows, site), "https://ex.com/a/")
    assert v["p"] >= S.CTR_P and not v["gap"]       # under 3 expected clicks: 0 clicks is no evidence
    # exact positions, no banker's rounding: 2.5 is read as 2.5 (gsc.curve interpolates), not rounded to 2
    assert S.ctr_model(rows, site)["site_expected"] == pytest.approx(5 * 300 * gsc.curve()(2.5) + 120 * gsc.curve()(8))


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


SERVED = {URL: ("Philodendron Guide | Example Garden", "Grow new plants."),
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
        {"page": URL2, "query": "snap traps", "clicks": 0, "impressions": 80, "position": 9},
        # the rest of the site earns clicks for its positions (a CTR verdict needs a site that gets clicks at all)
        {"page": "https://ex.com/watering/", "query": "philodendron watering schedule", "clicks": 30, "impressions": 400,
         "position": 3}])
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
    assert by[URL2]["reasons"]["seo_description"] == ["missing"]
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


def test_paused_site_writes_nothing(home, monkeypatch):
    monkeypatch.setattr(control, "settings", lambda: {"paused": ["ex.com"], "fixes": {}})
    monkeypatch.setattr(R, "hold", lambda day, domain=None: (True, "core update rolling out"))
    out = S.run(_ctx(home), home.site, apply=True)
    assert out.get("held") == "site paused" and FakeWP.writes == []


def test_an_update_hold_stops_titles_but_a_missing_description_is_still_filled(home, monkeypatch):
    monkeypatch.setattr(R, "hold", lambda day, domain=None: (True, "core update rolling out"))
    out = S.run(_ctx(home), home.site, apply=True)
    assert [w[0] for w in FakeWP.writes] == [12] and FakeWP.writes[0][1] is None      # the description only, no title
    assert {r["fix"] for r in _recs()} == {"seo_description"} and out.get("seo_description_live") == 1
    plan = store.read_json(store.data("seo_auto", "ex.com.json"), {})
    # v14 (C24.E): titles run too, for missing or cut-off ones only; this page's title is off-query, so it waits
    assert plan["kinds"] == ["seo_title", "seo_description"] and plan["update_hold"] == "core update rolling out"


def test_an_update_hold_with_only_titles_switched_on_writes_nothing(home, monkeypatch):
    (home.path / "sites.yaml").write_text((home.path / "sites.yaml").read_text(encoding="utf-8").replace(
        "auto_fix: [seo_title, seo_description]", "auto_fix: [seo_title]"), encoding="utf-8")
    cfg = load(home.path / "sites.yaml")
    monkeypatch.setattr(R, "hold", lambda day, domain=None: (True, "core update rolling out"))
    out = S.run(Ctx(cfg=cfg, day=DAY, drafter=Drafter(), log=lambda *a: None), cfg.sites[0], apply=True)
    # v14: a hold leaves titles only their missing / cut-off reasons; none here, so nothing is written
    assert FakeWP.writes == [] and not out.get("written")
    assert store.read_json(store.data("seo_auto", "ex.com.json"), {})["update_hold"] == "core update rolling out"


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
    d = Drafter("Propagate Philodendron in Water: Cut Just Below a Node")
    S.run(_ctx(home, d), home.site, apply=True)
    t = next(r for r in _recs() if r["fix"] == "seo_title")
    assert t["after"]["title"] == "Propagate Philodendron in Water: Cut Just Below a Node" and t["drafted_by"]["provider"] == "anthropic"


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


# ---------------- review of 384ec80: one regression test per defect ----------------

def _P(*paras):
    return "".join(f"<!-- wp:paragraph -->\n<p>{p}</p>\n<!-- /wp:paragraph -->\n" for p in paras)


MYTH_PAGE = ("Does peppermint oil repel mice? Not for long. The claim that peppermint oil repels mice is mostly a myth: "
             "the smell fades within days and mice return. Snap traps placed along walls catch mice within days.")


@pytest.mark.parametrize("text", [
    "Peppermint oil repels mice within days, and mice return to snap traps placed along walls.",   # drops the "not"
    "Peppermint oil repels mice. Snap traps placed along walls catch mice within days.",          # states the myth
    "Snap traps catch mice within days along walls placed.",                                     # words reordered
])
def test_D1_an_ai_description_must_restate_page_sentences_with_their_polarity(text):
    assert S.grounding_problem(text, MYTH_PAGE, "Does Peppermint Oil Repel Mice?", "", S.DESC_CAP, field="description")
    ok = "Snap traps placed along walls catch mice within days."
    assert S.grounding_problem(ok, MYTH_PAGE, "Does Peppermint Oil Repel Mice?", "", S.DESC_CAP, field="description") == ""


@pytest.mark.parametrize("title", [
    "Peppermint Oil Repels Mice: Snap Traps Catch Mice",          # a question and a myth turned into a statement
    "Peppermint Oil Repels Mice | Mice Gone Guide",
    "Mouse Poison Safe for Dogs | Mice Gone Guide",               # from "Some sellers say ...; none is."
])
def test_D1_each_title_part_restates_a_heading_the_current_title_or_a_plain_sentence(title):
    page = MYTH_PAGE + " Some sellers say mouse poison safe for dogs exists; none is."
    got = S.grounding_problem(title, page, "Peppermint Oil and Mice", "Peppermint Oil and Mice | Mice Gone Guide",
                              heads=["Does Peppermint Oil Repel Mice?", "Snap Traps"], brands=["Mice Gone Guide"])
    assert got
    assert S.grounding_problem("Snap Traps: Peppermint Oil and Mice | Mice Gone Guide", page, "", "Peppermint Oil and Mice",
                               heads=["Snap Traps"], brands=["Mice Gone Guide"]) == ""
    # a question as the page asks it, with its "?"
    assert S.grounding_problem("Does Peppermint Oil Repel Mice? Peppermint Oil and Mice", page, "", "Peppermint Oil and Mice",
                               heads=["Does Peppermint Oil Repel Mice?"]) == ""


@pytest.mark.parametrize("src, query", [
    ("It is a myth that peppermint oil kills mice.", "peppermint oil kills mice"),
    ("Many people believe glue traps humane, but they are not.", "glue traps humane"),
    ("Peppermint oil does not repel mice for long.", "peppermint oil repel mice"),
    ("Some sellers say mouse poison safe for dogs exists; none is.", "mouse poison safe for dogs"),
])
def test_D2_the_query_phrase_never_comes_from_a_negated_reported_or_refuted_sentence(src, query):
    assert S.supported_phrase(query, ["Mice Guide", src]) == ""


def test_D2_question_keeps_its_mark_caps_are_not_kept_core_always_kept_and_ymyl_guarded():
    assert S.supported_phrase("do snap traps kill mice", ["Snap Traps", "Do snap traps kill mice instantly? Usually yes."]) \
        == "Do snap traps kill mice instantly?"
    assert S.supported_phrase("what do mouse droppings look like", ["WHAT DO MOUSE DROPPINGS LOOK LIKE"]) \
        == "what do mouse droppings look like"
    new, _ = S.compose_title("Mouse Trap Guide", "Mouse Trap Guide", ["Mouse Trap Guide", "Do snap traps kill mice? Usually."],
                             "do snap traps kill mice", "", ["no_query"])
    assert new == "Do Snap Traps Kill Mice? Mouse Trap Guide"
    # the query never replaces the title: "query phrase as the title" is gone
    new, why = S.compose_title("Mice in the Attic Under Insulation Removal Guide Steps", "Mice",
                               ["How to get rid of mice in attic insulation fast"], "get rid of mice in attic insulation", "",
                               ["no_query"])
    assert new == "" and "fits" in why
    new, why = S.compose_title("Mouse Poison Dangers", "Mouse Poison Dangers", ["Is mouse poison dangerous for dogs"],
                               "mouse poison dangerous for dogs", "", ["no_query", "ctr"], guarded=True)
    assert new == "" and "YMYL" in why


@pytest.mark.parametrize("bad", [
    "Individual fit varies; a product page cannot replace fitting guidance or veterinary advice from your vet.",
    "We may earn a commission when you buy snap traps through links on this page at no extra cost to you.",
    "This site earns a small commission from qualifying snap trap purchases made through the links on the page.",
    "Jane Smith is a certified pest control technician who has caught mice with snap traps for fifteen years.",
    "Peppermint oil keeps mice away from your home for good, according to many online forums about snap traps.",
    "Home » Pest Control » Mice » How to use snap traps for mice in the garage without poison fast today.",
    "Many people believe snap traps are cruel to mice, but they kill quickly when set and baited correctly.",
])
def test_D3_description_never_a_disclaimer_disclosure_bio_breadcrumb_or_myth(bad):
    good = "Snap traps kill mice quickly when they are baited with peanut butter and set along walls."
    new, _ = S.compose_description("", S.answer_sentences(_P(bad, good)), "", ["missing"], topic="Snap Traps for Mice")
    assert new == good


def test_D3_description_must_be_about_the_page_and_about_pages_are_left_out(home):
    raw = _P("French bulldogs need harnesses that fit the chest and leave the shoulders free to move.")
    assert S.compose_description("", S.answer_sentences(raw), "", ["missing"], topic="Review Methodology")[0] == ""
    assert S.compose_description("", S.answer_sentences(raw), "", ["missing"], topic="Best Harness for French Bulldogs")[0]
    for path in ("editorial-policy", "review-methodology", "faq", "blog", "privacy-policy", "about"):
        assert S._about_site(f"https://ex.com/{path}/")
    assert not S._about_site(URL)
    # a missing description needs impressions behind it too
    store.write_json(store.data("audit", "ex.com.json"), {
        **store.read_json(store.data("audit", "ex.com.json")),
        "https://ex.com/quiet/": {"url": "https://ex.com/quiet/", "kind": "article", "status": 200, "title": "Quiet Page",
                                  "meta_description": "", "h1": "Quiet Page"},
        "https://ex.com/review-methodology/": {"url": "https://ex.com/review-methodology/", "kind": "article", "status": 200,
                                               "title": "How We Review", "meta_description": "", "h1": "How We Review"}})
    urls = {c["url"] for c in S.candidates(home.site, DAY, list(S.KINDS))[0]}
    assert "https://ex.com/quiet/" not in urls and "https://ex.com/review-methodology/" not in urls


def test_D3_a_cut_never_drops_a_qualifier_and_156_to_160_characters_are_cut():
    s = ("Ultrasonic repellers drive mice out of a house within days in most garages, attics and garden sheds, but only "
         "in empty rooms with no furniture or boxes to block the sound waves.")
    assert len(s) > 155
    assert S.compose_description("", [[s]], "", ["missing"], topic="Ultrasonic Repellers for Mice")[0] == ""
    s2 = ("Snap traps catch mice in garages, attics and basements within a few nights when placed along walls, "
          "with the trigger side facing the wall and nut butter bait.")
    assert 155 < len(s2) <= 160
    new, how = S.compose_description("", [[s2]], "", ["missing"], topic="Snap Traps for Mice")
    assert new and len(new) <= 155 and "clause" in how


def test_D5_no_shortcode_engine_answer_or_bracket_paragraph_is_a_source():
    raw = ('<!-- wp:paragraph -->\n<p>Snap traps such as the [amazon link="B0001" title="Victor"] kill mice within seconds '
           'when they are baited with peanut butter.</p>\n<!-- /wp:paragraph -->\n'
           f'<!-- wp:paragraph {{"className":"{fixer.ANSWER_MARK}"}} -->\n<p class="{fixer.ANSWER_MARK}">Snap traps baited '
           'with peanut butter work best against mice in most homes and garages.</p>\n<!-- /wp:paragraph -->\n'
           '<!-- wp:paragraph {"className":"aeo-summary"} -->\n<p class="aeo-summary">Snap traps baited with peanut butter '
           'catch mice in most homes within a few nights.</p>\n<!-- /wp:paragraph -->\n'
           '<!-- wp:paragraph -->\n<p>Mice droppings [caption] found near the pantry shelf in a typical kitchen.</p>\n'
           '<!-- /wp:paragraph -->\n')
    assert S.answer_sentences(raw) == []


def test_D6_revert_restores_only_fields_that_still_hold_the_engines_text(home, monkeypatch):
    S.run(_ctx(home), home.site, apply=True)
    FakeWP.fields[11]["title"] = "The Owner's Own Title"          # changed by hand after the engine's write
    monkeypatch.setattr(seo_meta, "fetch_as", lambda url, ua: _live(url))
    monkeypatch.setattr(fixer, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(fixer, "WordPress", FakeWP)
    rec = seo_meta.revert(_ctx(home), home.site, URL)
    assert FakeWP.fields[11]["title"] == "The Owner's Own Title" and rec["result"] == "skipped"
    assert all(r.get("reverted") for r in _recs() if r["url"] == URL)       # and the engine never writes it again


def test_D7_no_two_pages_share_a_title_description_or_lead_phrase():
    site = _site()
    taken = {"title": {"https://ex.com/a/": S._key("Snap Traps for Mice | Example Garden", site)},
             "description": {"https://ex.com/a/": S._key("Snap traps kill mice quickly when baited with peanut butter.")},
             "lead": {}}
    assert "same" in S._clash("title", "Snap Traps for Mice", "https://ex.com/b/", taken, site)
    assert "nearly" in S._clash("description", "Snap traps kill mice quickly when baited with peanut butter!!",
                                "https://ex.com/b/", taken, site) or \
        "same" in S._clash("description", "Snap traps kill mice quickly when baited with peanut butter!!", "https://ex.com/b/", taken, site)
    assert "leads with" in S._clash("title", "Snap Traps for Mice: A Garage Guide", "https://ex.com/b/", taken, site)
    S._claim("title", "Glue Traps: Garage Mice", "https://ex.com/c/", taken, site, "query phrase leads the title")
    assert "leads with" in S._clash("title", "Glue Traps: Attic Mice", "https://ex.com/d/", taken, site)
    assert S._clash("title", "Glue Traps: Garage Mice", "https://ex.com/c/", taken, site) == ""     # its own


def test_D7_a_query_that_leads_two_pages_never_goes_into_either_title(home):
    rows = list(csv.DictReader(store.data("search", "ex.com", "gsc_queries.csv").open(encoding="utf-8")))
    rows.append({"page": URL2, "query": "propagate philodendron in water", "clicks": 0, "impressions": 900, "position": 5})
    _csv(store.data("search", "ex.com", "gsc_queries.csv"), ["page", "query", "clicks", "impressions", "position"], rows)
    by = {c["url"]: c for c in S.candidates(home.site, DAY, list(S.KINDS))[0]}
    assert "no_query" not in by[URL]["reasons"].get("seo_title", [])


def test_D8_pages_being_pruned_or_merged_and_live_noindex_pages_are_left_alone(home):
    store.write_json(store.data("prune", "ex.com.json"), [{"url": URL, "result": "noindexed", "date": "2026-12-01"}])
    store.write_json(store.data("consolidate", "plans", "ex.com.json"), {"merges": [{"keeper": "https://ex.com/k/", "weak": URL2}]})
    assert S.candidates(home.site, DAY, list(S.KINDS))[0] == []
    store.write_json(store.data("prune", "ex.com.json"), [])
    store.write_json(store.data("consolidate", "plans", "ex.com.json"), {})
    noindex = lambda url: SimpleNamespace(**{**vars(_live(url)), "headers": {"X-Robots-Tag": "noindex"}})
    import aeo.modules.seo_auto as mod
    mod_live = mod._live
    try:
        mod._live = noindex
        S.run(_ctx(home), home.site, apply=True)
    finally:
        mod._live = mod_live
    assert FakeWP.writes == []


def test_branded_matches_the_brand_as_a_word_never_a_generic_phrase():
    om = SimpleNamespace(domain="outdoormisting.com", name="Outdoor Misting", brand_names=["Outdoor Misting", "OutdoorMisting"],
                         brand_terms=[])
    assert not S._branded("outdoor misting system", om) and not S._branded("best outdoor misting fans", om)
    assert S._branded("outdoormisting", om) and S._branded("outdoor misting com", om) and S._branded("outdoor misting", om)
    eg = SimpleNamespace(domain="efficientgptprompts.com", name="EfficientGPTPrompts",
                         brand_names=["EfficientGPTPrompts", "Efficient GPT Prompts"], brand_terms=[])
    assert not S._branded("efficient gpt prompts for marketing", eg) and S._branded("efficientgptprompts review", eg)


def test_record_writes_hold_the_store_lock(home, monkeypatch):
    held = []
    real = store.write_json
    monkeypatch.setattr(store, "write_json", lambda p, v: (held.append(store.LOCK._is_owned()), real(p, v)))
    S._put("ex.com", {"id": "x", "fix": "seo_title", "url": URL})
    assert held == [True]


def test_dry_run_lists_nothing_for_a_site_that_cannot_apply(home, monkeypatch):
    monkeypatch.setattr(wpmod, "auth_for", lambda d: None)
    monkeypatch.setattr(S, "public_ready", lambda site: False)
    out = S.run(_ctx(home), home.site, apply=False)
    plan = store.read_json(store.data("seo_auto", "ex.com.json"))
    assert out.get("waiting") and plan.get("picked", []) == []


def test_kind_reasons_limit_what_a_kind_acts_on(home):
    (home.path / "sites.yaml").write_text((home.path / "sites.yaml").read_text(encoding="utf-8").replace(
        "seo_title:\n  daily_cap: 5\n", "seo_title:\n  daily_cap: 5\n  reasons: [missing]\n"), encoding="utf-8")
    cfg = load(home.path / "sites.yaml")
    assert S.kind_reasons(cfg, "seo_title") == ("missing",) and S.kind_reasons(cfg, "seo_description") == S.REASONS
    S.run(Ctx(cfg=cfg, day=DAY, drafter=Drafter(), log=lambda *a: None), cfg.sites[0], apply=True)
    assert all(w[1] is None for w in FakeWP.writes)           # no title is missing: none is written


def test_v13_written_counts_only_saves_that_went_through(home):
    FakeWP.down_after_write = True
    out = S.run(_ctx(home), home.site, apply=True)
    assert {r["result"] for r in _recs()} == {"reverted"}
    assert out["written"] == 0 and out["live"] == 0
    log = store.read_jsonl(store.data("runlog.jsonl"))[-1]["summary"]
    assert log.startswith("0 of ") and "not saved or unknown" in log
