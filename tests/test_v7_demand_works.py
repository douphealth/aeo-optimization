"""v7: briefs from Search Console demand (aeo/modules/demand.py, auto_fix demand_draft) and the per-kind "what works"
measurement with its automatic switch-off (aeo/modules/impact.py). No network: WordPress, the page reads and the
drafting model are fakes."""
from __future__ import annotations

import csv
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

import pytest

from aeo import cli, control, notify, priority, store
from aeo.config import Config, Site, norm_url
from aeo.modules import Ctx, demand, impact, updates

DAY = date(2026, 12, 10)          # a Thursday
DOM = "plants.example"
ROOT = Path(__file__).resolve().parents[1]


def _ctx(auto=None, drafter=None) -> Ctx:
    site = Site(domain=DOM, name="Plants", auto_fix=list(auto or []))
    return Ctx(cfg=Config(sites=[site], owner="owner"), day=DAY, drafter=drafter, log=lambda *a: None, deliver=False)


def _csv(p: Path, fields: list[str], rows: list[dict]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def _u(path: str) -> str:
    return f"https://{DOM}/{path}/"


def _home(tmp_path, monkeypatch, rows: list[tuple[str, str, int, float]], audit: dict[str, dict]) -> None:
    """Search data: one current window of page x query rows (page path, query, impressions, position)."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    f = tmp_path / "data" / "search" / DOM
    _csv(f / "gsc_queries.csv", ["page", "query", "clicks", "impressions", "position"],
         [{"page": _u(p) if p else "", "query": q, "clicks": 0, "impressions": i, "position": pos} for p, q, i, pos in rows])
    store.write_json(f / "meta.json", {"gsc": {"start": "2026-11-08", "end": "2026-12-05"}})
    store.write_json(store.data("audit", f"{DOM}.json"),
                     {norm_url(_u(p)): {"url": _u(p), "status": 200, "title": t["title"], "h1": t.get("h1", t["title"]),
                                        "meta_description": "", "intro": t.get("intro", "")} for p, t in audit.items()})


AUDIT = {
    "philodendron-light": {"title": "Philodendron Light Requirements"},
    "snake-plant-care": {"title": "Snake Plant Care Guide"},
    "spider-plant-pots": {"title": "Choosing a Pot for Your Spider Plant"},
    "monstera-care": {"title": "Monstera Care Guide", "intro": "Monstera deliciosa care: light, water, soil."},
}
ROWS = [
    # a topic with variants, shown at 40 on the snake plant page that does not hold it: one new page, never three
    ("snake-plant-care", "philodendron yellow leaves", 40, 40.0),
    ("snake-plant-care", "why are my philodendron leaves turning yellow", 30, 45.0),
    ("snake-plant-care", "philodendron leaves yellow", 20, 50.0),
    # expand: Google shows the pots page at 25 for drainage questions its headings do not hold
    ("spider-plant-pots", "spider plant pot drainage holes", 50, 25.0),
    ("spider-plant-pots", "do spider plant pots need drainage holes", 30, 28.0),
    # top 10 already: nothing to add
    ("monstera-care", "monstera care", 300, 6.0),
    # covered by a page whose title holds it (ranks badly: a ranking job, not new content)
    ("philodendron-light", "philodendron light requirements", 90, 35.0),
    # under the threshold
    ("", "string of pearls propagation", 10, 60.0),
    # a second new topic
    ("snake-plant-care", "fiddle leaf fig brown spots", 70, 70.0),
]


def _h2(url: str):
    return {"spider-plant-pots": ["Pot size", "Pot material"]}.get(url.rstrip("/").rsplit("/", 1)[-1], [])


# ---------------- demand: topics and briefs ----------------

def test_variants_are_one_topic_and_common_words_do_not_glue_topics():
    qs = {q: {"impressions": i, "clicks": 0, "pages": {}} for q, i in [
        ("philodendron yellow leaves", 50), ("why are my philodendron leaves turning yellow", 40), ("philodendron leaves yellow", 30),
        ("purple spider plant", 60), ("spider plant care", 55), ("spider plant pot", 20), ("spider plant babies", 20),
        ("snake plant care", 20), ("plant care", 10), ("golden pothos toxic to cats", 30), ("golden pothos cats", 10)]}
    groups = demand.cluster(qs, demand.weights(qs))
    by_head = {g["head"]: set(g["queries"]) for g in groups}
    assert by_head["philodendron yellow leaves"] == {"philodendron yellow leaves", "why are my philodendron leaves turning yellow",
                                                     "philodendron leaves yellow"}
    assert "spider plant care" not in by_head["purple spider plant"]           # sharing "spider plant" is not a topic
    g = next(g for g in groups if g["head"] == "golden pothos toxic to cats")
    assert demand.subtopics(g, qs, demand.weights(qs)) == ["golden pothos toxic to cats"]   # a variant is not an H2


def test_find_briefs_expand_before_new_and_skips_ranked_and_covered(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, ROWS, AUDIT)
    site = _ctx().cfg.sites[0]
    briefs, stats = demand.find(site, store.read_json(store.data("audit", f"{DOM}.json")), None, read_h2=_h2)
    heads = {b["head"]: b for b in briefs}
    assert set(heads) == {"philodendron yellow leaves", "spider plant pot drainage holes", "fiddle leaf fig brown spots"}
    exp = heads["spider plant pot drainage holes"]
    assert exp["type"] == "expand" and exp["target"] == _u("spider-plant-pots") and exp["existing_h2"] == ["Pot size", "Pot material"]
    assert exp["key"] == "demand expand " + norm_url(_u("spider-plant-pots"))
    new = heads["philodendron yellow leaves"]
    assert new["type"] == "new" and len(new["queries"]) == 3 and new["impressions"] == 90
    assert len(new["outline"]) == 1 and new["title"] == "Philodendron yellow leaves"
    assert any("Photos of the symptom" in a for a in new["first_hand"]) and all(a for a in new["first_hand"])
    assert stats["skipped"].get("top10") == 1 and stats["skipped"].get("covered") == 1


def test_an_h2_that_holds_the_topic_covers_it(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, ROWS, AUDIT)
    site = _ctx().cfg.sites[0]
    briefs, _ = demand.find(site, store.read_json(store.data("audit", f"{DOM}.json")), None,
                            read_h2=lambda u: ["Do spider plant pots need drainage holes?"] if "pots" in u else [])
    assert "spider plant pot drainage holes" not in {b["head"] for b in briefs}


def test_run_raises_owner_asks_once_and_one_new_page_per_30_days(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, ROWS, AUDIT)
    monkeypatch.setattr(demand, "fetch_h2s", _h2)
    ctx = _ctx()
    res = demand.run(ctx, ctx.cfg.sites[0], read_h2=_h2)
    rows = [r for r in store.open_actions(DOM) if r["source"] == "demand"]
    assert res["briefs"] == 3 and res["asked"] == 2 and len(rows) == 2
    assert {r["owner"] for r in rows} == {"owner"} and all(r["key"].startswith("demand ") for r in rows)
    assert sum(1 for r in rows if "new page" in r["action"]) == 1          # the second new topic waits 30 days
    doc = store.read_json(store.data("demand", f"{DOM}.json"))
    held = [b for b in doc["briefs"] if b["status"] == "held"]
    assert len(held) == 1 and "30 days" in held[0]["held"]
    assert {k for k in res["current_keys"]["demand"]} >= {b["key"] for b in doc["briefs"]}     # held ones too (C6)
    md = store.path("reports", str(DAY), f"demand-{DOM}.md").read_text(encoding="utf-8")
    assert "First-hand input needed" in md and "Expand " + _u("spider-plant-pots") in md
    demand.run(ctx, ctx.cfg.sites[0], read_h2=_h2)                           # a rerun finds the same rows
    assert len([r for r in store.open_actions(DOM) if r["source"] == "demand"]) == 2


def test_an_ask_the_owner_closed_or_a_variant_of_an_asked_page_is_not_raised_again(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, ROWS, AUDIT)
    ctx = _ctx()
    demand.run(ctx, ctx.cfg.sites[0], read_h2=_h2)
    row = next(r for r in store.open_actions(DOM) if r["source"] == "demand" and r["link"])
    store.close_action(row["id"], DAY, "done by owner via dashboard")
    demand.run(ctx, ctx.cfg.sites[0], read_h2=_h2)
    assert not [r for r in store.open_actions(DOM) if r["source"] == "demand" and r["link"]]
    doc = store.read_json(store.data("demand", f"{DOM}.json"))
    assert next(b for b in doc["briefs"] if b["type"] == "expand")["status"] == "closed"
    # a month later, a rewording of the page already asked for is that page, not a second one
    doc["last_new_page"] = "2026-10-01"
    doc["new_topics"] = [{"key": "demand new fig-fiddl-leaf-brown-spot", "stems": ["brown", "fiddl", "fig", "leaf"]}]
    store.write_json(store.data("demand", f"{DOM}.json"), doc)
    for r in store.open_actions(DOM):
        store.close_action(r["id"], DAY, "not re-detected")
    demand.run(ctx, ctx.cfg.sites[0], read_h2=_h2)
    doc = store.read_json(store.data("demand", f"{DOM}.json"))
    fig = next(b for b in doc["briefs"] if b["head"] == "fiddle leaf fig brown spots")
    assert fig["status"] == "covered" and "already asked" in fig["covered_by"]


def test_a_topic_already_asked_by_search_console_seo_is_not_asked_twice(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, ROWS, AUDIT)
    store.add_action(DOM, "add a specific answer for these 2 questions to /spider-plant-pots/", "seo:questions", "owner",
                     link=_u("spider-plant-pots"), impact=4.0, when=DAY)
    ctx = _ctx()
    demand.run(ctx, ctx.cfg.sites[0], read_h2=_h2)
    doc = store.read_json(store.data("demand", f"{DOM}.json"))
    b = next(b for b in doc["briefs"] if b["type"] == "expand")
    assert b["status"] == "covered" and b["covered_by"].endswith("seo:questions") and b["est_clicks"] == 0
    assert not [r for r in store.open_actions(DOM) if r["source"] == "demand" and r["link"] == _u("spider-plant-pots")]


def test_priority_values_a_demand_ask_low_confidence():
    sx = type("SX", (), {})()
    v = priority.value_of({"source": "demand", "impact": 12.5, "action": "x"}, sx)
    assert v["unit"] == priority.CLICKS and v["confidence"] == "low" and v["value"] == 12.5
    assert priority.value_of({"source": "demand", "impact": 0, "action": "x"}, sx)["value"] is None


# ---------------- demand: drafts (draft only, never published) ----------------

class FakeDrafter:
    available = True
    last = {"provider": "fake", "model": "m", "tier": "standard"}

    def __init__(self, out):
        self.out, self.calls = out, 0

    def json(self, system, prompt, schema, max_tokens=8000, tier="standard"):
        self.calls += 1
        assert "never claim to have tested" in system
        return self.out


class FakeWP:
    created: list = []

    def __init__(self, domain, status="draft"):
        self.base, self.status, self.set = f"https://{domain}/wp-json/wp/v2", status, []
        self.session = self
        FakeWP.last = self

    def _check(self, resp):
        return resp

    def post(self, url, params=None, json=None, timeout=None):
        assert url.endswith("/posts") and json["status"] == "draft"
        FakeWP.created.append(json)
        st = self.status
        return type("R", (), {"json": lambda s: {"id": 501, "status": st, "link": "x"}})()

    def set_status(self, kind, pid, status):
        self.set.append((kind, pid, status))
        return status


GOOD = {"title": "Drainage holes in spider plant pots", "intro": "Spider plants rot in pots without drainage.",
        "sections": [{"h2": "Do spider plant pots need drainage holes?", "paragraphs": ["Yes: water must leave the pot.",
                                                                                     "Water every 7 days in summer."],
                      "bullets": ["[ADD YOUR PHOTO: your pot's drainage hole]"]}]}


def _draft_ctx(tmp_path, monkeypatch, out, status="draft"):
    _home(tmp_path, monkeypatch, ROWS, AUDIT)
    monkeypatch.setenv("WP_AUTH_PLANTS_EXAMPLE", "u:p")
    FakeWP.created = []
    d = FakeDrafter(out)
    return _ctx(auto=[demand.KIND], drafter=d), d, (lambda dom: FakeWP(dom, status))


def test_draft_is_a_wordpress_draft_with_placeholders_and_checked_numbers(tmp_path, monkeypatch):
    ctx, d, wpf = _draft_ctx(tmp_path, monkeypatch, GOOD)
    res = demand.run(ctx, ctx.cfg.sites[0], apply=True, read_h2=_h2, wp_factory=wpf)
    assert res["draft"] == "draft" and len(FakeWP.created) == 1
    body = FakeWP.created[0]
    assert body["status"] == "draft" and "[ADD YOUR PHOTO" in body["content"] and "[CHECK THIS NUMBER: Water every 7 days" in body["content"]
    assert "Not for publishing as is" in body["content"] and "First-hand input needed" in body["content"]
    doc = store.read_json(store.data("demand", f"{DOM}.json"))
    assert doc["drafts"][-1]["post_id"] == 501 and doc["drafts"][-1]["type"] == "expand"     # expand before a new page
    demand.run(ctx, ctx.cfg.sites[0], apply=True, read_h2=_h2, wp_factory=wpf)                # one a week
    assert len(FakeWP.created) == 1


def test_a_draft_that_claims_experience_is_refused(tmp_path, monkeypatch):
    bad = {**GOOD, "sections": [{"h2": "Drainage", "paragraphs": ["I tested five pots and we found clay works best."], "bullets": []}]}
    ctx, d, wpf = _draft_ctx(tmp_path, monkeypatch, bad)
    res = demand.run(ctx, ctx.cfg.sites[0], apply=True, read_h2=_h2, wp_factory=wpf)
    assert not FakeWP.created and "first person" in res["draft"]


def test_a_save_wordpress_reports_as_published_is_set_back_to_draft(tmp_path, monkeypatch):
    ctx, d, wpf = _draft_ctx(tmp_path, monkeypatch, GOOD, status="publish")
    demand.run(ctx, ctx.cfg.sites[0], apply=True, read_h2=_h2, wp_factory=wpf)
    assert FakeWP.last.set == [("posts", 501, "draft")]


def test_no_provider_means_briefs_only_and_no_wordpress_call(tmp_path, monkeypatch):
    ctx, d, wpf = _draft_ctx(tmp_path, monkeypatch, GOOD)
    d.available = False
    res = demand.run(ctx, ctx.cfg.sites[0], apply=True, read_h2=_h2, wp_factory=wpf)
    assert res["briefs"] == 3 and "Drafter unavailable" in res["draft"] and not FakeWP.created and d.calls == 0
    ctx2 = _ctx(auto=[], drafter=d)                         # switched off: no draft even with a provider
    d.available = True
    demand.run(ctx2, ctx2.cfg.sites[0], apply=True, read_h2=_h2, wp_factory=wpf)
    assert not FakeWP.created and d.calls == 0


def test_demand_is_scheduled_thursday_after_entity_and_its_switch_is_known():
    assert cli._weekday_steps(DAY) == ["entity", "demand"]
    steps = cli.due(DAY, "morning", Config(sites=[Site(domain=DOM)]))
    assert steps.index("demand") == steps.index("entity") + 1 and cli.PER_SITE["demand"] is demand.run and "demand" in cli.WRITES
    assert demand.KIND in control.FIXES and control.validate("fix", f"{DOM}:{demand.KIND}", "disable") is None
    assert "demand_draft" in (ROOT / "functions" / "api" / "[[path]].js").read_text(encoding="utf-8")
    assert 'FIXES.push("demand_draft")' in (ROOT / "aeo" / "dashboard" / "app.js").read_text(encoding="utf-8")


# ---------------- what works: matched control, verdicts, switch-off ----------------

CHANGE = date(2026, 9, 2)          # a Wednesday; post window ends 2026-10-18


def _works_home(tmp_path, monkeypatch, n_treated=25, n_control=60, effect=0.6, seed=7, kind="internal_links"):
    """Weekly page data from 2026-05-04 to 2026-11-29: controls flat with noise; treated pages multiplied by
    `effect` in the weeks after the change."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    rnd = random.Random(seed)
    weeks = [date(2026, 5, 4) + timedelta(days=7 * k) for k in range(30)]
    rows, changes = [], []
    for i in range(n_treated + n_control):
        url = _u(f"p{i}")
        base = rnd.uniform(20, 200)
        for w in weeks:
            mult = effect if i < n_treated and w >= CHANGE + timedelta(days=7) else 1.0
            c = max(0, round(base * mult * rnd.uniform(0.85, 1.15)))
            rows.append({"page": url, "week_start": str(w), "clicks": c, "impressions": c * 20, "position": 8})
        if i < n_treated:
            changes.append({"date": str(CHANGE), "url": url, "type": f"fix:{kind}", "source": "fixer"})
    f = tmp_path / "data" / "search" / DOM
    _csv(f / "gsc_page_weekly_16m.csv", ["page", "week_start", "clicks", "impressions", "position"], rows)
    store.write_json(f / "meta.json", {"history_16m": {"start": "2026-05-04", "end": "2026-11-29", "page_weeks": True}})
    return changes


def test_summarize_interval():
    s = impact.summarize([0.1, 0.2, 0.3, 0.4])
    assert s["n"] == 4 and s["effect"] == 0.25 and s["ci95"][0] < 0.25 < s["ci95"][1]
    half = s["ci95"][1] - 0.25
    assert abs(half - 3.182 * (math.sqrt(0.05 / 3 * 1) / 2)) < 0.06      # t(0.975, 3) = 3.182


def test_a_kind_that_hurts_is_switched_off_once_and_the_owner_is_told(tmp_path, monkeypatch):
    changes = _works_home(tmp_path, monkeypatch, effect=0.6)
    ctx = _ctx(auto=["internal_links", "affiliate_rel"])
    site = ctx.cfg.sites[0]
    works = impact.what_works(ctx, site, changes)
    row = works["internal_links"]
    assert row["verdict"] == "hurts" and row["primary"] == "clicks" and row["clicks"]["n"] == 25
    assert -0.5 < row["clicks"]["effect_pct"] < -0.3                # the true effect is -40%
    assert works["prune_noindex"]["verdict"] == "not judged" and works["consolidate"]["units"] == 0
    assert impact.switch_off(ctx, site, works) == [] and "next weekly" in works["internal_links"]["switch"]   # one week: no
    done = impact.switch_off(ctx, site, works, prev=works)                         # the next week agrees
    assert len(done) == 1 and done[0]["by"] == impact.ENGINE_BY and done[0]["target"] == f"{DOM}:internal_links"
    assert "internal_links" not in control.settings()["fixes"][DOM] and "internal_links" not in ctx.cfg.fixes_for(site)
    assert any("Switched off internal_links" in m["text"] for m in notify.INBOX) or \
        "Switched off internal_links" in store.path("reports", str(DAY), "impact-dm.md").read_text(encoding="utf-8")
    assert impact.switch_off(ctx, site, impact.what_works(ctx, site, changes), prev=works) == []     # already off


def test_the_owner_switching_it_back_on_is_final(tmp_path, monkeypatch):
    changes = _works_home(tmp_path, monkeypatch, effect=0.6)
    ctx = _ctx(auto=["internal_links"])
    site = ctx.cfg.sites[0]
    w0 = impact.what_works(ctx, site, changes)
    assert impact.switch_off(ctx, site, w0, prev=w0)
    control.record("fix", f"{DOM}:internal_links", "enable", by="owner", cfg=ctx.cfg)
    control.apply_settings(ctx.cfg)
    works = impact.what_works(ctx, site, changes)
    assert impact.switch_off(ctx, site, works, prev=works) == [] and "owner switched it back on" in works["internal_links"]["switch"]


def test_no_effect_hygiene_holds_and_small_samples_never_switch_anything(tmp_path, monkeypatch):
    changes = _works_home(tmp_path, monkeypatch, effect=1.0)
    ctx = _ctx(auto=["internal_links"])
    site = ctx.cfg.sites[0]
    works = impact.what_works(ctx, site, changes)
    assert works["internal_links"]["verdict"] == "no effect" and impact.switch_off(ctx, site, works, prev=works) == []

    changes = _works_home(tmp_path, monkeypatch, effect=0.6, kind="affiliate_rel")
    ctx = _ctx(auto=["affiliate_rel"])
    works = impact.what_works(ctx, ctx.cfg.sites[0], changes)
    assert works["affiliate_rel"]["verdict"] == "hurts" and impact.switch_off(ctx, ctx.cfg.sites[0], works, prev=works) == []

    changes = _works_home(tmp_path, monkeypatch, effect=0.6, kind="consolidate")
    monkeypatch.setattr(control, "FIXES", control.FIXES + ("consolidate",))
    ctx = _ctx(auto=["consolidate"])
    works = impact.what_works(ctx, ctx.cfg.sites[0], changes)
    assert works["consolidate"]["verdict"] == "hurts" and impact.switch_off(ctx, ctx.cfg.sites[0], works, prev=works) == []
    assert "owner" in works["consolidate"]["switch"]

    changes = _works_home(tmp_path, monkeypatch, effect=0.6, n_treated=12)
    ctx = _ctx(auto=["internal_links"])
    works = impact.what_works(ctx, ctx.cfg.sites[0], changes)
    assert works["internal_links"]["verdict"] == "not enough data" and "12 of 20" in works["internal_links"]["why"]

    changes = _works_home(tmp_path, monkeypatch, effect=0.6)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, domain=None, skip=None: (True, "core update rolling out"))
    works = impact.what_works(ctx, ctx.cfg.sites[0], changes)
    assert works["internal_links"]["verdict"] == "held" and impact.switch_off(ctx, ctx.cfg.sites[0], works, prev=works) == []


def test_pages_changed_by_another_kind_or_during_an_update_are_left_out(tmp_path, monkeypatch):
    changes = _works_home(tmp_path, monkeypatch, effect=0.6)
    changes += [{"date": str(CHANGE + timedelta(days=3)), "url": c["url"], "type": "fix:meta_trim", "source": "fixer"} for c in changes[:10]]
    ctx = _ctx(auto=["internal_links"])
    works = impact.what_works(ctx, ctx.cfg.sites[0], changes)
    assert works["internal_links"]["mixed"] == 10 and works["internal_links"]["verdict"] == "not enough data"
    monkeypatch.setattr(updates, "overlaps", lambda a, b: [{"name": "December 2026 core update"}])
    works = impact.what_works(ctx, ctx.cfg.sites[0], changes[:25])
    assert works["internal_links"]["confounded"] == 25 and works["internal_links"]["verdict"] == "not enough data"
