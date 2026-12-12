"""v7: briefs from Search Console demand (aeo/modules/demand.py, auto_fix demand_draft) and the per-kind "what works"
measurement with its automatic switch-off (aeo/modules/impact.py). No network: WordPress, the page reads and the
drafting model are fakes."""
from __future__ import annotations

import csv
import json
import math
import random
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from aeo import cli, control, notify, priority, store
from aeo.config import Config, Site, norm_url
from aeo.modules import Ctx, demand, impact, updates


@pytest.fixture(autouse=True)
def _siblings_read(monkeypatch):
    """v21 review: what-works judges only when the sibling engines' saves were read; here they were, and hold none."""
    monkeypatch.setattr(impact, "sibling_edits", lambda domain: {})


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

    def set_status(self, kind, pid, status, slug=None, url=None):
        self.set.append((kind, pid, status))
        self.status = status
        return status

    def post_state(self, kind, pid):
        return {"id": pid, "status": self.status}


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


def test_demand_is_scheduled_thursday_after_entity_and_its_switch_is_known(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)           # never the repo's own data/runs
    assert cli._weekday_steps(DAY) == ["entity", "demand"]
    steps = cli.due(DAY, "morning", Config(sites=[Site(domain=DOM)]))
    assert steps.index("demand") == steps.index("entity") + 1 and cli.PER_SITE["demand"] is demand.run and "demand" in cli.WRITES
    assert demand.KIND in control.FIXES and control.validate("fix", f"{DOM}:{demand.KIND}", "disable") is None
    assert "demand_draft" in (ROOT / "functions" / "api" / "[[path]].js").read_text(encoding="utf-8")
    assert 'FIXES.push("demand_draft")' in (ROOT / "aeo" / "dashboard" / "app.js").read_text(encoding="utf-8")


# ---------------- what works: matched control, verdicts, switch-off ----------------

CHANGE = date(2026, 9, 2)          # a Wednesday; post window ends 2026-10-18


def _works_home(tmp_path, monkeypatch, n_treated=25, n_control=60, effect=0.6, seed=7, kind="internal_links", spread=5,
                shock=1.0):
    """Weekly page data from 2026-05-04 to 2026-11-29: controls flat with noise; treated page i changed on CHANGE plus
    (i % spread) weeks and multiplied by `effect` in the weeks after its change; `shock` multiplies the treated pages
    (only) from CHANGE + 7 days on, whatever their change: a common shock, not an effect."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    rnd = random.Random(seed)
    weeks = [date(2026, 5, 4) + timedelta(days=7 * k) for k in range(30)]
    rows, changes = [], []
    for i in range(n_treated + n_control):
        url = _u(f"p{i}")
        base = rnd.uniform(20, 200)
        changed = CHANGE + timedelta(days=7 * (i % spread))
        for w in weeks:
            mult = effect if i < n_treated and w >= changed + timedelta(days=7) else 1.0
            mult *= shock if i < n_treated and w >= CHANGE + timedelta(days=7) else 1.0
            c = max(0, round(base * mult * rnd.uniform(0.85, 1.15)))
            rows.append({"page": url, "week_start": str(w), "clicks": c, "impressions": c * 20, "position": 8})
        if i < n_treated:
            changes.append({"date": str(changed), "url": url, "type": f"fix:{kind}", "source": "fixer"})
    f = tmp_path / "data" / "search" / DOM
    _csv(f / "gsc_page_weekly_16m.csv", ["page", "week_start", "clicks", "impressions", "position"], rows)
    store.write_json(f / "meta.json", {"history_16m": {"start": "2026-05-04", "end": "2026-11-29", "page_weeks": True}})
    return changes


def _earlier(works, days=7):
    """works_history as if the same verdicts had been recorded `days` before DAY."""
    return {k: [impact.history_entry(v, DAY - timedelta(days=days))] for k, v in works.items()}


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
    assert impact.switch_off(ctx, site, works) == [] and "days later agrees" in works["internal_links"]["switch"]   # no earlier verdict: no
    done = impact.switch_off(ctx, site, works, history=_earlier(works))                         # the next week agrees
    assert len(done) == 1 and done[0]["by"] == impact.ENGINE_BY and done[0]["target"] == f"{DOM}:internal_links"
    assert "internal_links" not in control.settings()["fixes"][DOM] and "internal_links" not in ctx.cfg.fixes_for(site)
    assert any("Switched off internal_links" in m["text"] for m in notify.INBOX) or \
        "Switched off internal_links" in store.path("reports", str(DAY), "impact-dm.md").read_text(encoding="utf-8")
    assert impact.switch_off(ctx, site, impact.what_works(ctx, site, changes), history=_earlier(works)) == []     # already off


def test_the_owner_switching_it_back_on_is_final(tmp_path, monkeypatch):
    changes = _works_home(tmp_path, monkeypatch, effect=0.6)
    ctx = _ctx(auto=["internal_links"])
    site = ctx.cfg.sites[0]
    w0 = impact.what_works(ctx, site, changes)
    assert impact.switch_off(ctx, site, w0, history=_earlier(w0))
    control.record("fix", f"{DOM}:internal_links", "enable", by="owner", cfg=ctx.cfg)
    control.apply_settings(ctx.cfg)
    works = impact.what_works(ctx, site, changes)
    seen = [(d.get("at"), d.get("by"), d.get("decision"), d.get("target")) for d in control.decisions()]
    done = impact.switch_off(ctx, site, works, history=_earlier(works))
    assert done == [] and "owner switched it back on" in works["internal_links"]["switch"], (seen, works["internal_links"].get("switch"))


def test_no_effect_hygiene_holds_and_small_samples_never_switch_anything(tmp_path, monkeypatch):
    changes = _works_home(tmp_path, monkeypatch, effect=1.0)
    ctx = _ctx(auto=["internal_links"])
    site = ctx.cfg.sites[0]
    works = impact.what_works(ctx, site, changes)
    assert works["internal_links"]["verdict"] == "no effect" and impact.switch_off(ctx, site, works, history=_earlier(works)) == []

    changes = _works_home(tmp_path, monkeypatch, effect=0.6, kind="affiliate_rel")
    ctx = _ctx(auto=["affiliate_rel"])
    works = impact.what_works(ctx, ctx.cfg.sites[0], changes)
    assert works["affiliate_rel"]["verdict"] == "hurts" and impact.switch_off(ctx, ctx.cfg.sites[0], works, history=_earlier(works)) == []

    changes = _works_home(tmp_path, monkeypatch, effect=0.6, kind="consolidate")
    monkeypatch.setattr(control, "FIXES", control.FIXES + ("consolidate",))
    ctx = _ctx(auto=["consolidate"])
    works = impact.what_works(ctx, ctx.cfg.sites[0], changes)
    assert works["consolidate"]["verdict"] == "hurts" and impact.switch_off(ctx, ctx.cfg.sites[0], works, history=_earlier(works)) == []
    assert "owner" in works["consolidate"]["switch"]

    changes = _works_home(tmp_path, monkeypatch, effect=0.6, n_treated=12)
    ctx = _ctx(auto=["internal_links"])
    works = impact.what_works(ctx, ctx.cfg.sites[0], changes)
    assert works["internal_links"]["verdict"] == "not enough data" and "12 of 20" in works["internal_links"]["why"]

    changes = _works_home(tmp_path, monkeypatch, effect=0.6)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, domain=None, skip=None: (True, "core update rolling out"))
    works = impact.what_works(ctx, ctx.cfg.sites[0], changes)
    assert works["internal_links"]["verdict"] == "held" and impact.switch_off(ctx, ctx.cfg.sites[0], works, history=_earlier(works)) == []


def test_pages_changed_by_another_kind_or_during_an_update_are_left_out(tmp_path, monkeypatch):
    changes = _works_home(tmp_path, monkeypatch, effect=0.6)
    changes += [{"date": str(CHANGE + timedelta(days=3)), "url": c["url"], "type": "fix:meta_trim", "source": "fixer"} for c in changes[:10]]
    ctx = _ctx(auto=["internal_links"])
    works = impact.what_works(ctx, ctx.cfg.sites[0], changes)
    assert works["internal_links"]["mixed"] == 10 and works["internal_links"]["verdict"] == "not enough data"
    monkeypatch.setattr(updates, "overlaps", lambda a, b: [{"name": "December 2026 core update"}])
    works = impact.what_works(ctx, ctx.cfg.sites[0], changes[:25])
    assert works["internal_links"]["confounded"] == 25 and works["internal_links"]["verdict"] == "not enough data"


# ---------------- review fixes (2026-12-08) ----------------

def test_a_rerun_the_same_day_never_confirms_a_switch_off_and_a_week_later_needs_new_evidence(tmp_path, monkeypatch):
    changes = _works_home(tmp_path, monkeypatch, effect=0.6)
    store.write_json(store.data("fixes", f"{DOM}.json"),
                     [{"date": c["date"], "url": c["url"], "fix": "internal_links", "result": "live"} for c in changes])
    ctx = _ctx(auto=["internal_links"])
    site = ctx.cfg.sites[0]
    assert impact.run(ctx, site)["switched_off"] == 0
    assert impact.run(ctx, site)["switched_off"] == 0            # the same day again: one verdict, not two
    hist = store.read_json(store.data("impact", f"{DOM}.json"))["works_history"]["internal_links"]
    assert [h["day"] for h in hist] == [str(DAY)]
    later = Ctx(cfg=ctx.cfg, day=DAY + timedelta(days=7), drafter=None, log=lambda *a: None, deliver=False)
    assert impact.run(later, site, write=False)["switched_off"] == 0          # --no-fix: never written
    assert "internal_links" in ctx.cfg.fixes_for(site)
    # a week later the earlier and the later change weeks each show the loss on their own: confirmed
    assert impact.run(later, site)["switched_off"] == 1


def test_the_same_units_measured_again_are_no_new_evidence():
    row = {"verdict": "hurts", "primary": "clicks", "clicks": {"n": 25, "clusters": 5}, "halves": [-0.3, 0.01]}
    past = [{"day": str(DAY - timedelta(days=7)), "verdict": "hurts", "primary": "clicks", "n": 25}]
    assert "no new evidence" in impact.confirmed(row, past, DAY)
    assert impact.confirmed({**row, "clicks": {"n": 30, "clusters": 6}}, past, DAY) == ""        # more units
    assert impact.confirmed({**row, "halves": [-0.3, -0.2]}, past, DAY) == ""                    # both halves lose
    assert "days later" in impact.confirmed(row, [{**past[0], "day": str(DAY - timedelta(days=2))}], DAY)


def test_a_common_shock_in_one_change_week_is_never_a_verdict(tmp_path, monkeypatch):
    # every treated page changed the same week; a topic-level drop of 12% hits them all: no true effect
    changes = _works_home(tmp_path, monkeypatch, effect=1.0, spread=1, shock=0.88)
    ctx = _ctx(auto=["internal_links"])
    w = impact.what_works(ctx, ctx.cfg.sites[0], changes)["internal_links"]
    assert w["clicks"]["n"] == 25 and w["clicks"]["clusters"] == 1 and w["clicks"]["ci99"] is None
    assert w["verdict"] == "not enough data" and "1 of 3 distinct weeks" in w["why"]


def test_clustered_interval_is_wider_than_the_naive_one_when_weeks_share_a_shock():
    rnd = random.Random(3)
    effects, weeks = [], []
    for g, shock in enumerate([-0.2, 0.1, -0.05, 0.15]):
        for _ in range(10):
            effects.append(shock + rnd.gauss(0, 0.02))
            weeks.append(g)
    naive, clustered = impact.summarize(effects), impact.summarize(effects, weeks)
    assert clustered["clusters"] == 4 and naive["clusters"] == 40
    assert clustered["ci95"][0] < 0 < clustered["ci95"][1] and naive["ci95"][1] - naive["ci95"][0] < clustered["ci95"][1] - clustered["ci95"][0]
    assert impact._t(impact.Z99, 3) == 5.841 and impact._t(impact.Z95, 1) == 12.706


def test_refresh_and_kinds_no_writer_reads_are_never_switched_off_nor_on_a_paused_site(tmp_path, monkeypatch):
    for kind in ("refresh", "content_tier_a"):
        changes = _works_home(tmp_path, monkeypatch, effect=0.6, kind=kind)
        monkeypatch.setattr(control, "FIXES", tuple(control.FIXES) + (kind,))
        ctx = _ctx(auto=[kind])
        works = impact.what_works(ctx, ctx.cfg.sites[0], changes)
        assert works[kind]["verdict"] == "hurts" and impact.switch_off(ctx, ctx.cfg.sites[0], works, history=_earlier(works)) == []
    changes = _works_home(tmp_path, monkeypatch, effect=0.6)
    ctx = _ctx(auto=["internal_links"])
    control.record("site", DOM, "pause", by="owner", cfg=ctx.cfg)
    control.apply_settings(ctx.cfg)
    works = impact.what_works(ctx, ctx.cfg.sites[0], changes)
    assert impact.switch_off(ctx, ctx.cfg.sites[0], works, history=_earlier(works)) == [] and "paused" in works["internal_links"]["switch"]


def test_link_source_pages_and_pages_treated_earlier_are_never_controls(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("fixes", f"{DOM}.json"),
                     [{"date": "2026-09-02", "url": _u("source"), "target": _u("target"), "fix": "internal_links", "result": "live"}])
    units, touched = impact.kind_units([{"date": "2026-09-02", "url": _u("target"), "type": "fix:internal_links"}],
                                       Site(domain=DOM))
    assert norm_url(_u("source")) in touched and [u["key"] for u in units] == [norm_url(_u("target"))]
    weeks = {date(2026, 5, 4) + timedelta(days=7 * k) for k in range(30)}
    series = {f"c{i}": {w: [10.0, 100.0] for w in weeks} for i in range(5)}
    series["u"] = {w: [10.0, 100.0] for w in weeks}
    u = {"kind": "internal_links", "key": "u", "date": date(2026, 9, 2)}
    early = {"c0": [(date(2026, 3, 1), "internal_links")]}                 # the same kind, before the span
    assert impact.unit_effect(u, series, weeks, early, 0, sorted(series)) == "control"      # 4 left of 5: not enough
    assert isinstance(impact.unit_effect(u, series, weeks, {"c0": [(date(2026, 3, 1), "meta_trim")]}, 0, sorted(series)), float)


TYPO_AUDIT = {"future-trends-outdoor-cooling-solutions": {"title": "Future Trends in Outdoor Cooling Solutions"},
              "productivity/context-switching": {"title": "Context Switching: How to Stop Losing Focus"}}
TYPO_ROWS = [("future-trends-outdoor-cooling-solutions", "sustainble cooling for leisure activities", 76, 89.0),
             ("future-trends-outdoor-cooling-solutions", "sustainable cooling for leisure activities", 15, 86.8),
             ("productivity/context-switching", "content switching productivity solutions", 60, 63.0),
             ("productivity/context-switching", "context switching", 145, 76.0)]


def test_misspelt_searches_fold_onto_the_site_spelling_and_never_become_new_pages(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, TYPO_ROWS, TYPO_AUDIT)
    site = _ctx().cfg.sites[0]
    briefs, st = demand.find(site, store.read_json(store.data("audit", f"{DOM}.json")), None, read_h2=lambda u: [])
    assert st["respelled"] == 2
    heads = {b["head"]: b for b in briefs}
    assert not any("content" in h or "sustainble" in h for h in heads)      # "content switching" is the context page's
    b = heads["sustainable cooling for leisure activities"]
    assert b["type"] == "expand" and b["target"] == _u("future-trends-outdoor-cooling-solutions") and b["impressions"] == 91
    assert b["outline"][0].startswith("Sustainable") and b["queries"][0]["searched_as"] == ["sustainble cooling for leisure activities"]
    assert not demand.close_spelling("mouse", "house") and not demand.close_spelling("plant", "plants")
    assert not any(demand.close_spelling(a, b) for a, b in [("planted", "planter"), ("companion", "comparison"),
                                                            ("grader", "grade"), ("standing", "stacking")])
    assert demand.close_spelling("sustainble", "sustainable") and demand.close_spelling("content", "context")


def test_brand_filter_matches_whole_brand_words_not_generic_topic_phrases(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    f = tmp_path / "data" / "search" / DOM
    _csv(f / "gsc_queries.csv", ["page", "query", "clicks", "impressions", "position"],
         [{"page": "", "query": q, "clicks": 0, "impressions": 100, "position": 30}
          for q in ("outdoor misting system for patio", "best outdoor misting fan", "outdoormisting reviews", "outdoormisting.com")])
    store.write_json(f / "meta.json", {"gsc": {"start": "2026-11-08", "end": "2026-12-05"}})
    site = Site(domain=DOM, name="Outdoor Misting", brand_names=["Outdoor Misting", "OutdoorMisting"],
                topics=["outdoor misting systems", "patio cooling"])
    qs, cov = demand.load_queries(site)
    assert set(qs) == {"outdoor misting system for patio", "best outdoor misting fan"} and cov["days"] == 28


def test_query_windows_take_the_archived_prior_when_the_api_gave_none(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, ROWS, AUDIT)
    from aeo.modules import gsc
    prior = tmp_path / "archived.csv"
    prior.write_text("page,query,clicks,impressions,position\n", encoding="utf-8")
    monkeypatch.setattr(gsc, "windows_archived", lambda d: [(date(2026, 10, 11), date(2026, 11, 7), prior)])
    monkeypatch.setattr(demand, "windows_archived", lambda d: [(date(2026, 10, 25), date(2026, 11, 21), prior)])
    wins = demand.query_windows(DOM)
    assert [(str(a), str(b)) for a, b, _ in wins] == [("2026-11-08", "2026-12-05"), ("2026-10-11", "2026-11-07")]


def test_a_new_page_ask_keeps_its_key_when_the_head_query_shifts(tmp_path, monkeypatch):
    rows1 = [("snake-plant-care", "philodendron yellow leaves", 60, 40.0),
             ("snake-plant-care", "why are my philodendron leaves turning yellow", 30, 45.0)]
    _home(tmp_path, monkeypatch, rows1, AUDIT)
    ctx = _ctx()
    demand.run(ctx, ctx.cfg.sites[0], read_h2=lambda u: [])
    open1 = [r for r in store.open_actions(DOM) if r["source"] == "demand"]
    assert len(open1) == 1
    rows2 = [("snake-plant-care", "philodendron yellow leaves", 30, 40.0),
             ("snake-plant-care", "why are my philodendron leaves turning yellow", 60, 45.0)]
    _home(tmp_path, monkeypatch, rows2, AUDIT)
    ctx2 = Ctx(cfg=ctx.cfg, day=DAY + timedelta(days=7), drafter=None, log=lambda *a: None, deliver=False)
    r2 = demand.run(ctx2, ctx2.cfg.sites[0], read_h2=lambda u: [])
    assert store.sweep({("demand", DOM): r2["current_keys"]["demand"]}, ctx2.day) == 0
    open2 = [r for r in store.open_actions(DOM) if r["source"] == "demand"]
    assert [r["id"] for r in open2] == [open1[0]["id"]]


def test_a_failed_revert_records_the_post_counts_the_week_and_tells_the_owner(tmp_path, monkeypatch):
    class Stuck(FakeWP):
        def set_status(self, kind, pid, status, slug=None, url=None):
            raise RuntimeError("500 from set_status")

    ctx, d, _ = _draft_ctx(tmp_path, monkeypatch, GOOD, status="publish")
    res = demand.run(ctx, ctx.cfg.sites[0], apply=True, read_h2=_h2, wp_factory=lambda dom: Stuck(dom, "publish"))
    doc = store.read_json(store.data("demand", f"{DOM}.json"))
    rec = doc["drafts"][-1]
    assert res["draft"] == "not a draft" and rec["post_id"] == 501 and rec["status"] == "publish" and "revert_error" in rec
    alert = [r for r in store.open_actions(DOM) if r["key"] == demand.status_alert_key(501)]
    assert len(alert) == 1 and "set WordPress post 501 to draft" in alert[0]["action"]
    assert demand.status_alert_key(501) in res["current_keys"]["demand"]
    ctx2 = Ctx(cfg=ctx.cfg, day=DAY + timedelta(days=1), drafter=d, log=lambda *a: None, deliver=False)
    demand.run(ctx2, ctx2.cfg.sites[0], apply=True, read_h2=_h2, wp_factory=lambda dom: Stuck(dom, "publish"))
    assert len(FakeWP.created) == 1                                   # the week is used: no second post


def test_guard_reads_us_as_the_country_guards_headings_and_escapes_shortcodes():
    assert demand.guard("Misting systems are common in the US South.")[1] is False
    assert demand.guard("Let us look at misting.")[1] is True
    b = {"type": "new", "title": "T", "head": "t", "queries": [{"query": "t"}], "first_hand": ["x"]}
    sec = lambda h2, p: {"title": "T", "intro": "", "sections": [{"h2": h2, "paragraphs": [p], "bullets": []}]}
    assert demand.render(b, sec("How I fixed my plants", "Water them."), DAY)[2] is not None
    t, body, refused = demand.render(b, sec("Watering [gallery ids=\"1\"]", "See [contact-form-7 id=\"9\"] and "
                                            "[ADD YOUR PHOTO: your pot [embed]x[/embed]]."), DAY)
    assert refused is None and "[contact-form-7" not in body and "&#91;contact-form-7" in body and "[gallery" not in body
    assert "[embed]" not in body and "[ADD YOUR EXPERIENCE: x]" in body


def test_a_drafted_topic_is_never_drafted_again_after_the_draft_list_is_capped(tmp_path, monkeypatch):
    ctx, d, wpf = _draft_ctx(tmp_path, monkeypatch, GOOD)
    demand.run(ctx, ctx.cfg.sites[0], apply=True, read_h2=_h2, wp_factory=wpf)
    doc = store.read_json(store.data("demand", f"{DOM}.json"))
    key = doc["drafts"][-1]["key"]
    doc["drafts"] = [{"date": "2026-01-01", "key": f"k{i}", "post_id": i} for i in range(50)]    # the topic fell off
    store.write_json(store.data("demand", f"{DOM}.json"), doc)
    later = Ctx(cfg=ctx.cfg, day=DAY + timedelta(days=8), drafter=d, log=lambda *a: None, deliver=False)
    demand.run(later, later.cfg.sites[0], apply=True, read_h2=_h2, wp_factory=wpf)
    doc = store.read_json(store.data("demand", f"{DOM}.json"))
    assert key in doc["drafted_keys"] and all(x.get("key") != key for x in doc["drafts"][50:])


def test_no_new_asks_and_no_drafts_during_an_update_hold(tmp_path, monkeypatch):
    ctx, d, wpf = _draft_ctx(tmp_path, monkeypatch, GOOD)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, domain=None, skip=None: (True, "core update rolling out"))
    res = demand.run(ctx, ctx.cfg.sites[0], apply=True, read_h2=_h2, wp_factory=wpf)
    assert res["briefs"] == 3 and res["asked"] == 0 and not FakeWP.created and "Google update" in res["draft"]
    assert not [r for r in store.open_actions(DOM) if r["source"] == "demand"]


def test_two_decisions_in_one_millisecond_keep_their_order(tmp_path, monkeypatch):
    """CI flake on PR #11: an engine disable and an owner enable written in the same millisecond sorted by hash id."""
    _works_home(tmp_path, monkeypatch, effect=0.6)
    ctx = _ctx(auto=["internal_links"])
    times = iter([datetime(2026, 12, 9, 8, 0, 0, 123100, tzinfo=timezone.utc),
                  datetime(2026, 12, 9, 8, 0, 0, 123900, tzinfo=timezone.utc)])   # 0.8 ms apart, the same millisecond

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return next(times)
    monkeypatch.setattr(control, "datetime", Frozen)
    a = control.record("fix", f"{DOM}:internal_links", "disable", by=impact.ENGINE_BY, cfg=ctx.cfg)
    b = control.record("fix", f"{DOM}:internal_links", "enable", by="owner", cfg=ctx.cfg)
    assert a["at"] < b["at"]
    mine = [d for d in control.decisions() if d.get("target") == f"{DOM}:internal_links"]
    assert [d["decision"] for d in mine][-2:] == ["disable", "enable"]
