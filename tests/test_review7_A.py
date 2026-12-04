"""Review 7, group A: the opt-in sweep (C6), the hourly scheduler's records and pending decisions, held gsc findings
in the plan and the link planner, the once-per-site Amazon ask, and the two workflows. No network."""
from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path

import pytest
import yaml

from aeo import cli, notify, store
from aeo.config import Config, Site
from aeo.modules import Ctx
from aeo.searchdata import SearchData

ROOT = Path(__file__).resolve().parents[1]
SITE_A = Site(domain="a.com", name="A", brand_names=["A"])
MON, MON2 = date(2026, 11, 30), date(2026, 12, 7)
YAML = """timezone: Europe/Athens
owner: owner
auto_fix: []
submit_to_index: false
sites:
  - {domain: a.com, name: A}
  - {domain: b.com, name: B}
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setitem(notify.DISABLED, "value", notify.DISABLED.get("value", False))   # --no-post sets it globally
    (tmp_path / "sites.yaml").write_text(YAML, encoding="utf-8")
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "GITHUB_OUTPUT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AEO_NOW", "2026-12-07T06:30")       # a Monday, 06:30 Athens
    return tmp_path


def _ctx(day: date, sites=(SITE_A,)) -> Ctx:
    class Drafter:
        available = False

        def json(self, *a, **kw):
            return None
    return Ctx(cfg=Config(sites=list(sites)), day=day, drafter=Drafter(), log=lambda *a: None, deliver=False)


def _open(site: str, source_prefix: str) -> list[dict]:
    return [r for r in store.open_actions(site) if r["source"].split(":", 1)[0] == source_prefix]


def _autopilot(monkeypatch, steps, extra=()) -> dict:
    monkeypatch.setattr(cli, "due", lambda day, slot, cfg: list(steps))
    cli.main(["autopilot", "--slot", "morning", "--no-post", "--no-fix", *extra])
    runs = sorted((store.data("runs")).glob("*.json"))
    return store.read_json(runs[-1]) if runs else {}


# ---------------- store.sweep: explicit (source, site) -> current keys ----------------

def test_sweep_closes_only_keys_missing_from_a_reported_pair(home):
    keep, _ = store.add_action("a.com", "fix A", "gsc:ctr_opportunity", key="gsc ctr_opportunity a", when=MON)
    gone, _ = store.add_action("a.com", "fix B", "gsc:ctr_opportunity", key="gsc ctr_opportunity b", when=MON)
    legacy, _ = store.add_action("a.com", "fix C", "gsc:cannibalization", when=MON)          # text-keyed row
    other_site, _ = store.add_action("b.com", "fix B", "gsc:ctr_opportunity", key="gsc ctr_opportunity b", when=MON)
    other_src, _ = store.add_action("a.com", "fix D", "seo:striking", when=MON)
    today, _ = store.add_action("a.com", "fix E", "gsc:rising_query", when=MON2)
    n = store.sweep({("gsc", "a.com"): store.action_keys("fix A", "gsc ctr_opportunity a") + store.action_keys("fix C")}, MON2)
    rows = {r["id"]: r for r in store.actions()}
    assert n == 1 and rows[gone["id"]]["status"] == "done"
    assert rows[gone["id"]]["evidence"].endswith("not re-detected on 2026-12-07")
    for r in (keep, legacy, other_site, other_src, today):
        assert rows[r["id"]]["status"] == "open"
    # a full source narrows to that source only; an empty list means "evaluated, nothing found"
    assert store.sweep({("gsc:cannibalization", "a.com"): []}, MON2) == 1 and rows[keep["id"]]["status"] == "open"
    assert store.sweep({}, MON2) == 0 and store.sweep({("gsc", ""): []}, MON2) == 0


def test_action_keys_match_what_add_action_stores():
    assert store.action_keys("Fix 3 titles!", "k-1") == ["k-1", "fix 3 titles"]
    assert store.action_keys("Fix 3 titles!") == ["fix 3 titles"]


# ---------------- findings 2, 5, 14: only what a module reported is swept ----------------

def test_a_paused_skipped_or_failed_site_keeps_its_actions(home, monkeypatch):
    for site in ("a.com", "b.com"):
        store.add_action(site, "review /x/", "monetization", when=MON)
        store.add_action(site, "fix /y/", "gsc:ctr_opportunity", when=MON)
    store.write_json(home / "control" / "settings.json", {"paused": ["b.com"]})
    seen = []

    def monetize_run(ctx, site):          # a.com recomputed: nothing current
        seen.append(site.domain)
        return {"items": 0, "current_keys": {"monetization": []}}

    def gsc_run(ctx, site):               # analyzer crash: failed, reports nothing
        raise RuntimeError("analyzer exit 2")
    monkeypatch.setitem(cli.PER_SITE, "monetize", monetize_run)
    monkeypatch.setitem(cli.PER_SITE, "gsc", gsc_run)
    summary = _autopilot(monkeypatch, ["gsc", "monetize"])
    assert seen == ["a.com"]                                                      # the paused site never ran
    assert not _open("a.com", "monetization") and _open("b.com", "monetization")   # paused: untouched
    assert _open("a.com", "gsc") and _open("b.com", "gsc")                         # failed: untouched
    assert summary["swept"] == 1 and "current_keys" not in json.dumps(summary["steps"])


def test_gsc_no_data_and_analyzer_errors_close_nothing(home, monkeypatch):
    from aeo.modules import gsc
    store.add_action("a.com", "fix /y/", "gsc:ctr_opportunity", when=MON)
    monkeypatch.setattr(gsc, "analyze", lambda site, day, log=print: {"error": "no query rows for 2026-11-01..2026-11-28"})
    assert gsc.run(_ctx(MON2), SITE_A) == {"error": "no query rows for 2026-11-01..2026-11-28"}
    monkeypatch.setattr(gsc, "analyze", lambda site, day, log=print: {"error": "Traceback", "failed": True})
    out = cli.run_step("gsc", _ctx(MON2), [SITE_A], None, current := {})
    assert out["a.com"]["failed"] and current == {}
    assert cli.failures({"gsc": out}) == [{"step": "gsc", "site": "a.com", "error": "Traceback"}]


# ---------------- findings 1, 3, 13: held, unpromoted and reworded gsc findings keep their actions ----------------

ITEMS = [
    {"type": "declining_page", "page": "https://a.com/a/", "query": "q", "priority": "critical", "est_clicks": 80.0,
     "basis": "observed loss", "evidence": "clicks 100→20", "action": "review /a/"},
    {"type": "rising_query", "page": "https://a.com/b/", "query": "r", "priority": "high", "est_clicks": 30.0,
     "basis": "est.", "evidence": "up", "action": "build on r"},
    {"type": "page1_opportunity", "page": "https://a.com/c/", "query": "s", "priority": "high", "est_clicks": 20.0,
     "basis": "est.", "evidence": "position 8.9", "action": "push s from position 8.86 onto page 1"},
    {"type": "ctr_opportunity", "page": "https://a.com/d/", "query": "t", "priority": "high", "est_clicks": 15.0,
     "basis": "est.", "evidence": "position 2", "action": "rewrite the title of /d/"},
]


def _gsc(monkeypatch, items, mode="period-over-period (archive)", summary=None):
    from aeo.modules import gsc
    canned = {"mode": mode, "result": {"summary": summary or {"clicks": 100, "clicks_prior": 110}}, "markdown": "",
              "items": copy.deepcopy(items), "window": ["2026-11-01", "2026-11-28"], "prior": None,
              "property": "sc-domain:a.com", "low_volume": False}
    monkeypatch.setattr(gsc, "analyze", lambda site, day, log=print: copy.deepcopy(canned))
    monkeypatch.setattr(gsc, "publish", lambda ctx, module, site, lines: {"lines": lines})
    return gsc


def test_held_and_unpromoted_gsc_findings_keep_their_actions_through_the_sweep(home, monkeypatch):
    from aeo.modules import updates
    gsc = _gsc(monkeypatch, ITEMS)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a: (False, ""))
    current = {}
    cli.run_step("gsc", _ctx(MON), [SITE_A], None, current)
    store.sweep(current, MON)
    first = {r["source"]: r for r in _open("a.com", "gsc")}
    assert set(first) == {"gsc:declining_page", "gsc:rising_query", "gsc:page1_opportunity", "gsc:ctr_opportunity"}

    # a week later: a core update holds declines and rising queries, the page-1 position moved (new text), the CTR
    # finding dropped to medium (not promoted), and nothing else changed
    later = copy.deepcopy(ITEMS)
    later[2]["action"] = "push s from position 8.83 onto page 1"
    later[3]["priority"] = "medium"
    gsc = _gsc(monkeypatch, later)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a: (True, "December 2026 core update rolling out"))
    current = {}
    out = cli.run_step("gsc", _ctx(MON2), [SITE_A], None, current)
    assert out["a.com"]["held"] == 2 and "current_keys" not in out["a.com"]
    assert store.sweep(current, MON2) == 0
    now = {r["source"]: r for r in _open("a.com", "gsc")}
    assert {s: r["id"] for s, r in now.items()} == {s: r["id"] for s, r in first.items()}   # same rows, nothing reopened

    # the declining page recovers once the hold is over: only that action closes
    gone = [i for i in later if i["type"] != "declining_page"]
    _gsc(monkeypatch, gone)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a: (False, ""))
    current = {}
    cli.run_step("gsc", _ctx(date(2026, 12, 14)), [SITE_A], None, current)
    assert store.sweep(current, date(2026, 12, 14)) == 1
    assert "gsc:declining_page" not in {r["source"] for r in _open("a.com", "gsc")}


def test_current_only_gsc_runs_do_not_judge_declines_or_rising_queries(home, monkeypatch):
    from aeo.modules import updates
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a: (False, ""))
    dec, _ = store.add_action("a.com", "review /a/", "gsc:declining_page", when=MON)
    drop, _ = store.add_action("a.com", "clicks fell 40%", "gsc:site_drop", key="gsc-site-drop", when=MON)
    _gsc(monkeypatch, [ITEMS[3]], mode="current-only", summary={"clicks": 90, "clicks_prior": 100})
    current = {}
    cli.run_step("gsc", _ctx(MON2), [SITE_A], None, current)
    assert ("gsc:declining_page", "a.com") not in current and ("gsc:rising_query", "a.com") not in current
    store.sweep(current, MON2)
    rows = {r["id"]: r for r in store.actions()}
    assert rows[dec["id"]]["status"] == "open"            # not evaluated without a prior window
    assert rows[drop["id"]]["status"] == "done"           # a 10% drop: the ask no longer applies


def test_text_keyed_gsc_actions_take_the_stable_key_and_duplicates_close_as_such(home, monkeypatch):
    from aeo.modules import updates
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a: (False, ""))
    held_text = "Position held but impressions fell on /x/; likely lower demand. Monitor; no on-page fix indicated by the data."
    legacy = [("gsc:page1_opportunity", 'Push "q1" from position 8.86 onto page 1: expand /a/ and add internal links.'),
              ("gsc:page1_opportunity", 'Push "q1" from position 8.83 onto page 1: expand /a/ and add internal links.'),
              ("gsc:page1_opportunity", 'Push "q2" from position 8.15 onto page 1: expand /b/ and add internal links.'),
              ("gsc:declining_page", 'Check /x/ for recent edits, indexing or canonical changes; refresh content for "x".'),
              ("gsc:declining_page", held_text),
              ("gsc:declining_page", 'Check /x/y/ for recent edits, indexing or canonical changes; refresh content for "y".')]
    ids = [store.add_action("a.com", text, src, when=MON)[0]["id"] for src, text in legacy]       # text-derived keys
    today = [
        {"type": "page1_opportunity", "page": "https://a.com/a/", "query": "q1", "priority": "high", "est_clicks": 9.0,
         "basis": "est.", "evidence": "position 8.83", "action": legacy[1][1]},
        {"type": "page1_opportunity", "page": "https://a.com/c/", "query": "q2", "priority": "medium", "est_clicks": 5.0,
         "basis": "est.", "evidence": "position 8.08", "action": 'Push "q2" from position 8.08 onto page 1: expand /c/ and add internal links.'},
        {"type": "declining_page", "page": "https://a.com/x/", "query": "x", "priority": "medium", "est_clicks": 7.0,
         "basis": "observed loss", "evidence": "impressions fell", "action": held_text}]
    _gsc(monkeypatch, today)
    current = {}
    cli.run_step("gsc", _ctx(MON2), [SITE_A], None, current)
    assert store.sweep(current, MON2) == 1
    rows = {r["id"]: r for r in store.actions()}
    q1_old, q1, q2, x_old, x, xy = (rows[i] for i in ids)
    assert q1["status"] == "open" and q1["key"] == "gsc page1_opportunity q1"           # worded as today: kept
    assert q1_old["status"] == "done" and q1_old["evidence"].endswith(f"same finding as #{q1['id']}")
    assert q2["status"] == "open" and q2["key"] == "gsc page1_opportunity q2"           # moved, not promoted: kept
    assert x_old["evidence"].endswith(f"same finding as #{x['id']}")
    assert x["status"] == "done" and "monitor only" in x["evidence"]                   # "monitor; no on-page fix" is no action
    assert xy["status"] == "done" and xy["evidence"].endswith("not re-detected on 2026-12-07")   # /x/y/ is not /x/
    assert len(store.actions()) == len(ids)                                              # nothing reopened


# ---------------- finding 20: held findings drive neither the plan nor the link planner ----------------

def test_held_gsc_items_are_not_planned_or_linked(home):
    from aeo.modules import links, plan
    held = "held: December 2026 core update rolling out"
    items = [{"type": "declining_page", "page": "https://a.com/x/", "query": "x", "est_clicks": 90.0, "action": "review /x/", "held": held},
             {"type": "rising_query", "page": "https://a.com/y/", "query": "y", "est_clicks": 40.0, "action": "build on y", "held": held},
             {"type": "ctr_opportunity", "page": "https://a.com/z/", "query": "z", "est_clicks": 10.0, "action": "rewrite /z/"}]
    store.write_json(store.data("gsc", "a.com.json"), {"items": items})
    assert [g["type"] for g in plan.gather(SITE_A) if g["page"]] == ["ctr_opportunity"]
    page = lambda p: {"url": f"https://a.com/{p}/", "status": 200, "kind": "article", "inlinks": 2, "title": f"{p} guide"}
    audit = {f"a.com/{p}": page(p) for p in ("y", "w")}
    gsc_state = {"items": [dict(items[1], type="page1_opportunity"), items[1]]}
    assert links.plan(SITE_A, audit, SearchData(domain="a.com"), {}, gsc_state, {})["targets"] == 0
    gsc_state["items"][0].pop("held")
    assert links.plan(SITE_A, audit, SearchData(domain="a.com"), {}, gsc_state, {})["targets"] == 1


def test_links_reports_its_plan_action_so_an_empty_plan_closes_it(home, monkeypatch):
    from aeo.modules import links
    store.add_action("a.com", "add internal links to 3 pages", "links", "agent", key="links-plan", when=MON)
    store.write_json(store.data("audit", "a.com.json"), {"a.com/w": {"url": "https://a.com/w/", "status": 200, "kind": "article", "inlinks": 2}})
    monkeypatch.setattr(links, "publish", lambda *a, **k: {})
    current = {}
    cli.run_step("links", _ctx(MON2), [SITE_A], None, current)
    assert current == {("links", "a.com"): set()}
    assert store.sweep(current, MON2) == 1 and not _open("a.com", "links")


# ---------------- monetize: every finding is current; the Amazon ask is once per site (finding 39) ----------------

def _monetize_home():
    row = lambda p, **kw: {"url": f"https://a.com/{p}/", "status": 200, "kind": "article", "title": f"best {p}", **kw}
    store.write_json(store.data("audit", "a.com.json"), {
        "a.com/p1": row("p1", demand=9), "a.com/p2": row("p2", demand=8), "a.com/p3": row("p3", demand=1),
        "a.com/amz": row("amz", affiliate_links=2, disclosure=True, affiliate_hosts=["www.amazon.com"])})
    store.write_json(store.data("crawl", "a.com.json"), {"robots_status": 200, "robots_text": "User-agent: *\nAllow: /\n"})


def test_monetize_keeps_unpromoted_findings_and_raises_the_amazon_ask_once(home, monkeypatch):
    from aeo.modules import monetize
    monkeypatch.setattr(monetize, "publish", lambda *a, **k: {})
    _monetize_home()
    third, _ = store.add_action("a.com", "add 2-3 recommended products (with rel=\"sponsored\" links) near the answer on /p3/",
                                "monetization", when=MON)                     # promoted once, now ranked 3rd
    current = {}
    cli.run_step("monetize", _ctx(MON2), [SITE_A], None, current)
    assert store.sweep(current, MON2) == 0
    assert any(r["id"] == third["id"] for r in _open("a.com", "monetization"))
    ask = next(r for r in store.actions() if r["key"] == monetize.AMAZON_KEY)
    assert "may be used to train Amazon AI models" in ask["action"] and "allows Amazonbot" in ask["action"]
    store.close_action(ask["id"], MON2, "dismissed by owner via dashboard")
    for day in (date(2026, 12, 14), date(2026, 12, 21)):
        current = {}
        cli.run_step("monetize", _ctx(day), [SITE_A], None, current)
        store.sweep(current, day)
    assert [r["status"] for r in store.actions() if r["key"] == monetize.AMAZON_KEY] == ["done"]   # never back


# ---------------- bing: a finding the data cannot judge keeps its action ----------------

def test_bing_sweeps_only_the_findings_it_could_evaluate(home, monkeypatch):
    from aeo.modules import bing
    monkeypatch.setattr(bing, "publish", lambda *a, **k: {})
    bloat, _ = store.add_action("a.com", "Bing indexes 900 URLs", "bing:bing_bloat", key="bing-bing_bloat", when=MON)
    redir, _ = store.add_action("a.com", "4 sitemap URLs redirect", "bing:bing_sitemap_redirects", key="bing-bing_sitemap_redirects", when=MON)
    store.write_json(store.data("crawl", "a.com.json"), {"sitemap_urls": [f"a.com/p{i}" for i in range(50)], "sitemap_complete": False})
    crawl = [{"date": f"2026-11-{d:02d}", "crawled_pages": 100, "in_index": 60, "code_5xx": 0} for d in range(1, 27)]
    monkeypatch.setattr(bing, "load_search", lambda domain: SearchData(domain="a.com", bing_crawl=crawl))
    current = {}
    cli.run_step("bing", _ctx(MON2), [SITE_A], None, current)
    assert ("bing:bing_bloat", "a.com") in current                               # judged: 60 indexed vs 50 listed
    assert ("bing:bing_sitemap_redirects", "a.com") not in current               # partial sitemap: not judged
    store.sweep(current, MON2)
    rows = {r["id"]: r for r in store.actions()}
    assert rows[bloat["id"]]["status"] == "done" and rows[redir["id"]]["status"] == "open"
    monkeypatch.setattr(bing, "load_search", lambda domain: SearchData(domain="a.com"))
    assert cli.run_step("bing", _ctx(MON2), [SITE_A], None, current := {})["a.com"]["skipped"] and current == {}


# ---------------- findings 15, 36: slot records ----------------

def test_a_one_site_dispatch_never_stands_in_for_the_portfolio_slot(home, monkeypatch):
    monkeypatch.setattr(cli, "run_step", lambda step, ctx, sites, args, current=None: {s.domain: {} for s in sites})
    summary = _autopilot(monkeypatch, ["standup"], extra=("--site", "a.com"))
    runs = home / "data" / "runs"
    assert sorted(p.name for p in runs.glob("*.json")) == ["2026-12-07-morning-site-a.com.json"]
    assert summary["sites"] == ["a.com"] and not (runs / "attempts").exists()
    assert cli.resolve_slot(MON2, 6) == "morning"                                  # the portfolio's morning still runs
    _autopilot(monkeypatch, ["standup"])                                           # the portfolio-wide run
    assert (runs / "2026-12-07-morning.json").exists() and (runs / "attempts" / "2026-12-07-morning.json").exists()
    assert cli.resolve_slot(MON2, 6) is None


# ---------------- findings 12, 16: a wake-up with nothing due applies pending decisions ----------------

def test_a_wake_up_with_nothing_due_applies_pending_decisions(home, monkeypatch, tmp_path):
    out = tmp_path / "gh-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    store.write_json(store.data("runs", "2026-12-07-morning.json"), {"day": "2026-12-07", "slot": "morning"})
    calls = []
    monkeypatch.setattr(cli, "run_step", lambda step, ctx, sites, args, current=None:
                        calls.append((step, getattr(args, "autopilot", False), args.apply)) or {})
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0
    assert calls == [] and out.read_text() == "due=none\n"                         # nothing pending: nothing runs

    store.write_json(home / "control" / "decisions" / "d-1.json",
                     {"id": "d-1", "at": "2026-12-07T04:00:00Z", "kind": "action", "target": "1", "decision": "done"})
    out.unlink()
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0
    assert calls == [("control", False, True), ("refresh", False, True)]          # never drafts (not an autopilot slot)
    assert out.read_text() == "due=control\n"                                      # so the workflow commits the result
    assert store.data("runs", "2026-12-07-control.json").exists() and not store.data("runs", "attempts").exists()
    calls.clear()
    assert cli.main(["autopilot", "--slot", "auto", "--no-post", "--no-fix"]) == 0
    assert calls[-1] == ("refresh", False, False)                                  # --no-fix publishes nothing


def test_the_real_control_step_drains_what_the_wake_up_saw(home, monkeypatch):
    store.write_json(store.data("runs", "2026-12-07-morning.json"), {"day": "2026-12-07", "slot": "morning"})
    store.write_json(home / "control" / "decisions" / "d-2.json",
                     {"id": "d-2", "at": "2026-12-07T04:00:00Z", "kind": "site", "target": "b.com", "decision": "pause"})
    monkeypatch.setattr(cli.refresh, "run", lambda ctx, site, apply, draft_new: {"published": 0})
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0
    from aeo import control
    assert control.pending() == [] and control.settings()["paused"] == ["b.com"]


# ---------------- workflows: findings 10, 35, 37 ----------------

def test_scheduled_wake_ups_commit_only_when_the_cli_said_what_ran():
    wf = yaml.safe_load((ROOT / ".github/workflows/aeo-autopilot.yml").read_text(encoding="utf-8"))
    cond = next(s for s in wf["jobs"]["run"]["steps"] if s.get("name") == "Commit results")["if"]
    assert "steps.run.outputs.due != 'none'" in cond and "steps.run.outputs.due != ''" in cond
    assert "github.event_name == 'workflow_dispatch'" in cond
    assert "concurrency" not in wf and "queue" not in wf["jobs"]["run"]["concurrency"]   # the group is the run job's (review 8)


def test_comment_workflow_saves_decisions_only_and_always_replies():
    wf = yaml.safe_load((ROOT / ".github/workflows/aeo-comment-control.yml").read_text(encoding="utf-8"))
    steps = wf["jobs"]["decide"]["steps"]
    save = next(s for s in steps if s.get("name") == "Commit and start the control run")["run"]
    reply = next(s for s in steps if s.get("name") == "Reply")
    assert "git add control\n" not in save and "git add control/decisions" in save       # never the shared settings.json
    assert "control/settings.json" in save
    assert "pushed=yes" in save and save.index('if [ "$pushed" != yes ]') < save.index("gh workflow run")
    assert "exit 1" in save.split('if [ "$pushed" != yes ]', 1)[1].split("fi", 1)[0]       # a failed push never says applying
    assert "always()" in reply["if"] and "gh issue comment" in reply["run"]
    assert "gh issue comment" not in save
