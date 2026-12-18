"""Command line: python -m aeo <command> [--site domain ...] [--no-post]

  autopilot [--slot auto|morning|afternoon] run whatever the cadence says is due now (the scheduler; auto decides
                                         from today's run records, so a late or missed trigger catches up: it runs
                                         every slot due today that has not run, morning then afternoon; every
                                         slot starts with `control`, and with nothing due it still applies pending
                                         decisions, as `control` does). Any other writing command applies pending
                                         decisions first.
  updates                                Google Search update status and Search Central changes (read-only)
  daily                                  pull → doctor → crawl → answers → alert → standup
  pull | crawl | answers | alert | standup | publish-index | reddit | weekly [--publish]
  hunt | panel [--approve 1,3|all|skip] | compare | entity | answerability
  gsc | indexation | links | plan | impact          search-console-seo, index coverage, internal links, 90-day plan, results
  bing | bing-submit | triage | doctor           Bing index and crawl health, Bing URL submission, URL triage, data freshness
  opportunities | monetize | generate | fix [--apply]
  prune [--apply]                               noindex pages with no traffic on sites under 50% indexed (auto_fix prune_noindex)
  unprune <url> --site D                        put a pruned page's robots field back
  consolidate [--apply]                         merge thin, overlapping posts into the strongest one on sites under 50%
                                                indexed, 301 from the old address (auto_fix consolidate)
  unmerge <old url> --site D                    undo one merge: the post published again, redirect and moved sections out
  refresh [--apply] [--draft]                   content refreshes: check, publish the approved ones, Tier A edits, draft new ones
  revert-content <ta-id> --site D               undo one Tier A edit (no-new-fact content edit) from its backup
  demand [--apply]                              briefs for searches no page answers; --apply: WordPress drafts (auto_fix demand_draft)
  decide <kind> <target> <decision> [--note ..] record an owner decision (refresh r-… approve, action 12 done, site x pause;
                                         seo_meta <url> title=… description=…; seo_meta_revert <url>)
  control                                       apply pending decisions, then publish approved refreshes
  pitch <build_pitch.py flags>                  new-business-pitch-builder for a prospect (see .claude/skills/)
  pitch-seo --site domain [--site-out file]     seo_pages.csv for the pitch builder from a site's Search Console data
  site [--site-out dist] [--mirror build ...]   build the dashboard
  status | done <id> | init
  comment                                       record decisions from a GitHub issue comment (COMMENT_BODY env)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

from . import control, coord, evidence, http, masterdoc, notify, priority, store, wake
from .config import load
from .llm import Drafter, has_credentials
from .modules import Ctx
from .modules import (answerability, answers, bing, citation_hunt, comparison, crawler, doctor, entity, fixer, generate, geo, gsc,
                      impact, indexation, links, lost_citation, monetize, opportunities, panel, pitch, plan, publish_index, reddit,
                      prune, refresh, revenue, standup, triage, updates, weekly)
from .modules import demand
from .modules import consolidate
from .modules import seo_auto
from .modules import answer_intel
from .modules import execute

PER_SITE = {
    "crawl": crawler.run, "alert": lost_citation.run, "standup": standup.run, "publish-index": publish_index.run,
    "reddit": reddit.run, "hunt": citation_hunt.run, "panel": panel.run, "compare": comparison.run, "entity": entity.run,
    "answerability": answerability.run, "opportunities": opportunities.run, "monetize": monetize.run, "generate": generate.run,
    "gsc": gsc.run, "indexation": indexation.run, "links": links.run, "plan": plan.run, "impact": impact.run,
    "bing": bing.run, "bing-submit": bing.submit_run, "triage": triage.run,
    "coord": coord.run, "revenue": revenue.run, "geo": geo.run, "prune": prune.run,
}
PER_SITE["demand"] = demand.run
PER_SITE["consolidate"] = consolidate.run
PER_SITE["seo-auto"] = seo_auto.run   # engine SEO titles / descriptions from the page's own words
PER_SITE["answer-intel"] = answer_intel.run   # share of voice, fan-out gaps, open questions, brand accuracy (no network)
PER_SITE["execute"] = execute.run   # v17 (C26.B-E): the engine's own research, preparation and validation (read-only)


WRITES = {"autopilot", "daily", "control", "refresh", "fix", "unlink", "bing-submit", "publish-index", "weekly", "helper", "prune",
          "unprune",
          "revert-content"}
WRITES.add("demand")   # WordPress drafts (auto_fix demand_draft), never published
WRITES |= {"consolidate", "unmerge"}
WRITES.add("seo-auto")   # SEO title / description fields through the helper (auto_fix seo_title, seo_description)
# Steps that write to a live site or a third party (v13, fail closed): when `control` could not apply the owner's
# decisions or read control/settings.json, a pause or switch-off may be in force that this run cannot see, so these are
# skipped for the run ("skipped: control failed", marked failed so the next wake-up retries them after control).
#   fix, prune, consolidate, seo-auto: WordPress saves; refresh: approved refreshes published + Tier A edits;
#   demand: WordPress drafts; bing-submit: Bing URL Submission API; publish-index: IndexNow submissions.
# impact still measures, but records no automatic switch-off (a control write). Everything else only reads the sites
# and APIs or writes this repository (reports, data/, generated/), and runs.
LIVE_WRITES = ("fix", "prune", "consolidate", "seo-auto", "refresh", "demand", "bing-submit", "publish-index")
# of those, these still run their read-only part (briefs, previews and drafts, checks and the report) with writes off
READ_ONLY_WHEN_FAILED = ("demand", "publish-index", "refresh")
CONTROL_FAILED = "skipped: control failed"
# owner rollbacks: they still run while control/settings.json is unreadable (that is when the owner needs them); only
# forward writes are blocked (`helper` installs are forward; its inspect/probe/isolate/reactivate are not)
UNDO_COMMANDS = ("unlink", "revert-content", "unprune", "unmerge")


def control_fix(reason: str) -> str:
    """What the owner repairs after control failed for `reason`."""
    if "settings" in reason or "SettingsUnreadable" in reason:
        return control.REPAIR
    return f"control failed ({reason[:200]}); repair the decision files in control/ in git"


def control_note(reason: str) -> str:
    """The skip note for a write step after control failed, naming the fix."""
    return f"{CONTROL_FAILED}: {control_fix(reason)}"
CATCHUP_BUDGET_S = 60 * 60   # a late wake-up starts a further due slot only this long after its first one started


MONDAY_STEPS = ["gsc", "opportunities", "indexation", "bing", "triage", "links", "monetize", "plan", "impact", "weekly"]
CATCHUP_DAYS = 6   # a missed weekday's steps are caught up within the next six days (one week's backlog at most)


def _weekday_steps(d) -> list[str]:
    """The steps bound to `d`'s weekday (Monday's are placed before refresh, the others after it)."""
    wd = d.weekday()
    if wd == 0:
        return list(MONDAY_STEPS)
    if wd == 1:
        return ["hunt"] + (["answerability"] if d.day <= 7 else [])  # first Tuesday of the month
    return {2: ["panel", "compare"], 3: ["entity", "demand"], 4: ["generate"]}.get(wd, [])


def _ran(d, names: tuple[str, ...] | None = None) -> set[str]:
    """Steps that a portfolio-wide run record of day `d` lists (the morning chain, a slot or a single command; only
    `{d}-<name>.json` for the given names). A run limited to some sites (`--site`) never counts for the portfolio."""
    out: set[str] = set()
    folder = store.data("runs")
    if not folder.exists():
        return out
    paths = [folder / f"{d}-{n}.json" for n in names] if names else folder.glob(f"{d}-*.json")
    for p in paths:
        if "-site-" in p.name or not p.exists():
            continue
        rec = store.read_json(p, {}) or {}
        if rec.get("sites"):
            continue
        steps = rec.get("steps")
        if isinstance(steps, dict):
            out.update(steps)
    return out


def catch_up(day) -> tuple[list[str], bool]:
    """(weekday-bound steps whose day passed without them, whether yesterday's publish-to-index slot never ran).

    GitHub starts few scheduled runs, so a whole morning can be missed: Monday's search analysis or Friday's schema
    generation would then wait a week. Only days after the engine's first morning record count (a new install or a
    test home catches nothing up), and a step counts as done when any run record from its day on lists it."""
    folder = store.data("runs")
    if not folder.exists():
        return [], False
    mornings = sorted(p.name[:10] for p in folder.glob("*-morning.json"))
    if not mornings:
        return [], False
    first = mornings[0]
    missed: list[str] = []
    for back in range(CATCHUP_DAYS, 0, -1):
        d = day - timedelta(days=back)
        if str(d) <= first:
            continue
        wanted = _weekday_steps(d)
        if not wanted:
            continue
        seen: set[str] = set()
        for k in range(back, 0, -1):
            seen |= _ran(day - timedelta(days=k))
        missed += [s for s in wanted if s not in seen and s not in missed]
    y = day - timedelta(days=1)
    afternoon_missed = str(y) > first and "publish-index" not in _ran(y, ("afternoon", "publish-index"))
    return missed, afternoon_missed


def due(day, slot: str, cfg) -> list[str]:
    """The skillset's cadence, in the configured timezone. Every slot starts by applying pending owner decisions, so
    a pause saved since the last run holds before anything is written. A morning also catches up what missed runs
    skipped (catch_up): yesterday's publish-to-index and the weekday-bound steps of the past six days."""
    if slot == "afternoon":
        return ["control", "publish-index"]
    missed, afternoon_missed = catch_up(day)
    weekly = _weekday_steps(day)
    weekly += [s for s in missed if s not in weekly]
    # updates reads fresh Search Console data; coord reads the sibling engines' claims before anything submits or edits;
    # revenue and geo only read files the pull and the crawl just wrote (no API calls)
    steps = ["control", "pull", "coord"]
    if afternoon_missed:
        steps.append("publish-index")   # before the doctor, so its freshness check sees the caught-up run
    # answer-intel only reads the stored answers: without fresh ones (no engine key) it writes nothing
    steps += ["doctor", "updates", "crawl", "answers", "alert", "answer-intel", "revenue", "geo"]
    steps.append("execute")   # v17: research, prepare and validate the owner's rows (read-only), before the standup
    if any(cfg.submit_for(s) for s in cfg.sites):
        steps.append("bing-submit")
    if any(cfg.fixes_for(s) for s in cfg.sites):
        steps.append("fix")
    steps.append("standup")
    if day.weekday() < 5:
        steps.append("reddit")
    # search-console-seo first: opportunities skips what it covers, links targets its page-1 finds,
    # the plan values everything, and the weekly report picks its three actions from the result
    steps += [s for s in MONDAY_STEPS if s in weekly]
    if any(prune.KIND in cfg.fixes_for(s) for s in cfg.sites):
        steps.append("prune")   # after triage (Mondays) and the indexation check it reads; its own cap of 10 a site a day
    if any(consolidate.KIND in cfg.fixes_for(s) for s in cfg.sites):
        steps.append("consolidate")   # after the fixer's corpus sync and prune; its own cap of 2 merges a site a day
    if any(set(seo_auto.KINDS) & set(cfg.fixes_for(s)) for s in cfg.sites):
        steps.append("seo-auto")   # after the fixer and merges (one engine edit per post in 3 days); its own caps
    steps.append("refresh")   # publishes approved refreshes, runs Tier A and drafts new ones (up to 2 a site) every morning
    steps += [s for s in ("hunt", "answerability", "panel", "compare", "entity", "demand", "generate") if s in weekly]
    return steps


# Closing actions a module no longer finds is opt-in (C6): a module that recomputes ALL its findings on a site returns
# "current_keys": {"<source or source prefix>": [store.action_keys of every current finding, held, capped and not
# promoted ones included]}, and main() sweeps exactly those (source, site) pairs. gsc, bing, monetize, links,
# opportunities and triage opt in, and so does the crawler's robots.txt check (source "crawler monitor:robots" only,
# and only on a run that read robots.txt), and entity (v14: it recomputes every conflict; rows about a surface the
# run could not read are reported as current, so the sweep works per surface). indexation closes its own asks after a reliable read; publish-to-index judges its rows
# by their own pages (publish_index.reconcile_rows); event-style sources (crawler regressions, the once-per-update
# Google action) are never swept.


def _attempts_path(day, slot: str):
    """Attempt counters live apart from the run summaries (data/runs/*.json, C7), so nothing reads one as a run."""
    return store.data("runs", "attempts", f"{day}-{slot}.json")


def resolve_slot(day, hour: int, ran=()) -> str | None:
    """Which autopilot slot is due now, from today's run records. GitHub starts scheduled runs hours late or drops
    them, so the workflow triggers hourly and this decides: the morning chain from 05:00 local, then publish-to-index
    from 15:00, each until its record has no failed step (v13), at most wake.MAX_TRIES attempts per slot (a timed-out
    run leaves no record, a failed step is retried). Only portfolio-wide autopilot runs write these records: a run for
    some sites never stands in for the slot. `ran`: slots this job already ran (wake.slot_due)."""
    def done(slot):   # a record without failed steps (wake.record_done): a failed step is retried at the next wake-up
        return wake.record_done(store.read_json(store.data("runs", f"{day}-{slot}.json"), None))

    def tries(slot):
        return (store.read_json(_attempts_path(day, slot), {}) or {}).get("n", 0)

    return wake.slot_due(hour, done, tries, ran)


def _attempt(day, slot: str) -> int:
    p = _attempts_path(day, slot)
    n = (store.read_json(p, {}) or {}).get("n", 0) + 1
    store.write_json(p, {"n": n, "at": store.now().isoformat(timespec="seconds")})
    return n


CHECKPOINTS = ("runs", "checkpoints")


def _checkpoint_path(day, slot: str):
    """The slot's run so far, written after every step (v13): a run the job timeout stops leaves no record, and the
    next attempt reads this to skip the steps that already completed. Removed once the run record is written; a
    leftover is swept by housekeeping once its slot's attempts are used up or its day has passed. Its own folder: the
    dashboard reads data/runs/attempts/ as attempt counters."""
    return store.data(*CHECKPOINTS, f"{day}-{slot}.json")


def _resume_base(day, slot: str) -> dict | None:
    """What a new attempt at today's `slot` continues from: the run record when it has failed steps, else the
    checkpoint a stopped run left; None for a fresh run (no record, or a record without failures: run it all)."""
    rec = store.read_json(store.data("runs", f"{day}-{slot}.json"), None)
    if isinstance(rec, dict):
        return rec if not wake.record_done(rec) and isinstance(rec.get("steps"), dict) else None
    cp = store.read_json(_checkpoint_path(day, slot), None)
    if isinstance(cp, dict) and isinstance(cp.get("steps"), dict) and cp["steps"]:
        return {**cp, "resumed_from": "checkpoint"}
    return None


def _retry_plan(step: str, prev) -> list[str] | None | bool:
    """For a resumed slot: True = the step completed in an earlier attempt (keep its result, do not repeat it);
    a list = re-run it for these failed sites only; None = run it whole (never ran, or failed as a whole). `control`
    always runs again: decisions saved since hold before anything writes."""
    if step == "control" or not isinstance(prev, dict) or prev.get("failed"):
        return None
    bad = sorted(d for d, r in prev.items() if isinstance(r, dict) and r.get("failed"))
    return bad or True


def _summary_name(day, slot: str, cmd: str, sites_arg) -> str:
    """data/runs/<day>-<slot>.json for portfolio-wide runs; an autopilot run limited by --site gets its own name, so
    resolve_slot never takes it for the whole portfolio's slot."""
    if cmd == "autopilot" and sites_arg:
        tag = "_".join(sorted(re.sub(r"[^a-z0-9.-]+", "-", s.lower()) for s in sites_arg))[:120]
        return f"{day}-{slot}-site-{tag}.json"
    return f"{day}-{slot}.json"


def _gh_output(name: str, value: str) -> None:
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def failures(steps: dict) -> list[dict]:
    """Steps or sites that raised (run_step marks them failed); expected conditions are not failures. The rule lives
    in wake.py (standard library only), which decides from the same records whether a slot is done."""
    return wake.failures(steps)


# Sites of these steps run in parallel threads. Each touches only its own site's files and remote properties; the
# shared files (actions.json, runlog, posts) are written under store.LOCK, results are merged in config order.
# Measured (data/runs, 2026-11-28..12-08, serial seconds summed over 9 sites): indexation 414, triage 92, bing 35.
# fix (added 2026-12-09): each site writes to its own WordPress host with its own caps, backups, corpus cache and
# data/fixes file; its shared writes (actions, the day's fix-log.csv) go through store.LOCK. Serial it took 1,870 s of
# the 2,725 s morning run on 2026-12-09 (affiliatemarketingforsuccess 1,071 s, mysticaldigits 480 s).
# Not here: refresh (the run's AI budget is shared in site order), entity and answerability (read-modify-write of
# actions.json and a shared retired-pages file outside store.LOCK), bing-submit (one Bing key, its quota and throttle).
# Steps that only exist to ask AI providers (the answer tracker, its read-out, the citation hunt). Under the owner's no-AI
# setting (sites.yaml ai.provider: none) each is one "not used" line and no work; every other step keeps its keyless part.
AI_ONLY_STEPS = ("answers", "answer-intel", "hunt")
NOT_USED = "not used (owner decision: sites.yaml ai.provider none)"
# Steps with an AI part: under the no-AI setting that part is one "not used" line for the run, and the rest runs
PARTLY_AI = {"alert": "AI answer comparison", "panel": "answer-engine quota checks", "compare": "competitors named in AI answers",
             "reddit": "AI reply drafts", "refresh": "AI refresh drafts", "demand": "AI article drafts",
             "gsc": "AI title and description drafts", "seo-auto": "AI titles and descriptions",
             "answerability": "AI answer-first intros"}
PARALLEL_STEPS = {"crawl", "publish-index", "indexation", "triage", "bing", "fix", "links", "seo-auto", "execute"}
SITE_WORKERS = 4
LAST_RUNS_READ = 8        # newest run records looked at for a step's per-site seconds (slowest_first)


def slowest_first(step: str, sites) -> list:
    """v19 (C28.G): the sites in the order a parallel step should start them: the slowest in the newest run record
    (by its `finished` time, among the LAST_RUNS_READ newest-named files) that ran this step among others first (a slow site
    started last decides the step's wall time: mysticaldigits began publish-index 39 s in on 2026-12-11 afternoon,
    39 + 153 of its 193 s), then the rest in config order. A record of one step alone (`aeo fix`) is a manual run, not
    a slot's: left out. No record: config order."""
    sites = list(sites)
    folder = store.data("runs")
    try:
        # the file names start with the run's day: the newest days' records, then the newest `finished` among them
        files = sorted((p for p in folder.glob("*.json") if p.is_file()), key=lambda p: p.name, reverse=True)[:LAST_RUNS_READ]
    except OSError:
        return sites
    best, seconds = "", {}
    for p in files:
        doc = store.read_json(p, None)
        steps = doc.get("steps") if isinstance(doc, dict) else None
        per = steps.get(step) if isinstance(steps, dict) and len(steps) > 1 else None
        when = str(doc.get("finished") or "") if isinstance(doc, dict) else ""
        if isinstance(per, dict) and per and when > best:
            got = {d: float(v["seconds"]) for d, v in per.items()
                   if isinstance(v, dict) and isinstance(v.get("seconds"), (int, float))}
            if got:
                best, seconds = when, got
    order = {s.domain: i for i, s in enumerate(sites)}
    return sorted(sites, key=lambda s: (-seconds.get(s.domain, 0.0), order[s.domain]))


def run_step(step: str, ctx: Ctx, sites, args, current: dict | None = None) -> dict:
    """Run one step for `sites`. A site result's `current_keys` (C6) goes into `current` as {(source, site): keys},
    never into the run summary."""
    out = {}
    if step in AI_ONLY_STEPS and getattr(ctx.cfg, "ai_off", False):
        ctx.log(f"{step}: {NOT_USED}")
        return {"not_used": "owner decision"}
    if step in PARTLY_AI and getattr(ctx.cfg, "ai_off", False):
        ctx.log(f"{step}: {PARTLY_AI[step]} {NOT_USED}; the rest runs")
    if step == "pull":
        from .searchdata import pull
        return pull(ctx.cfg, sites, ctx.day, log=ctx.log, full=getattr(args, "full", False), workers=SITE_WORKERS)
    if step == "answers":
        return answers.run(ctx, sites)
    if step == "control":
        errors = []
        try:
            res = {"applied": control.apply(ctx, ctx.cfg, log=ctx.log, publishes=getattr(args, "refresh_follows", True), writes=not getattr(args, "no_fix", False))}
        except Exception as exc:   # a broken decision file must not stop the run, but nothing may write after it
            ctx.log(f"control FAILED: {type(exc).__name__}: {exc}")
            traceback.print_exc(file=sys.stderr)
            res, errors = {}, [f"{type(exc).__name__}: {exc}"]
        # the decisions may have paused a site or switched a fix: this same run honours them
        try:
            paused = control.apply_settings(ctx.cfg)
        except Exception as exc:   # unreadable settings: the pauses are unknown
            ctx.log(f"control settings FAILED: {type(exc).__name__}: {exc}")
            paused, errors = set(), errors + [f"settings: {type(exc).__name__}: {exc}"]
        if paused:
            sites[:] = [s for s in sites if s.domain not in paused]
            res["paused"] = sorted(paused)
        # fail closed (v13): a pause or switch-off that failed to apply must not be ignored by this run's writes
        args.control_failed = "; ".join(errors)
        if errors:
            ctx.log(f"control failed: {control_fix(args.control_failed)}; no live-site write this run "
                    f"({', '.join(LIVE_WRITES)}); read-only steps run")
            fix = control_fix(args.control_failed)
            res.update(error=f"control failed: {fix}" + ("" if fix == control.REPAIR else f" [{args.control_failed[:300]}]"),
                       failed=True)
        return res
    if step == "updates":  # Google's update status: read-only, never a reason to stop the run
        try:
            return updates.run(ctx, sites)
        except Exception as exc:
            ctx.log(f"updates FAILED: {type(exc).__name__}: {exc}")
            traceback.print_exc(file=sys.stderr)
            return {"error": f"{type(exc).__name__}: {exc}", "failed": True}
    if step == "doctor":   # a report on the data, never a reason to stop the run
        try:
            return doctor.run(ctx.cfg, sites, ctx.day, log=ctx.log)
        except Exception as exc:
            ctx.log(f"doctor FAILED: {type(exc).__name__}: {exc}")
            traceback.print_exc(file=sys.stderr)
            return {"error": f"{type(exc).__name__}: {exc}", "failed": True}
    def one(site) -> tuple[dict, dict | None]:
        started = time.monotonic()
        # v18 (C27.E): a step that picks its pages from a source the doctor finds stale or missing writes nothing there
        stale = doctor.stale_for(site.domain, doctor.WRITE_SOURCES[step], ctx.day) if step in doctor.WRITE_SOURCES else ""
        if stale:
            ctx.log(f"[{site.domain}] {step}: {stale}")
        try:
            if step == "weekly":
                res = weekly.run(ctx, site, publish_now=getattr(args, "publish", False))
            elif step == "fix":
                if getattr(args, "command", "") == "safe":
                    from .modules import updates
                    hold, why = updates.evaluation_hold(ctx.day, site.domain)
                    stale = doctor.stale_for(site.domain, ("gsc",), ctx.day)
                    fresh = ((store.read_json(store.data("connections.json"), {}) or {}).get("freshness") or {}).get(site.domain) or {}
                    if (fresh.get("gsc") or {}).get("status") != "ok":
                        return {"skipped": "Fresh GSC evidence required"}, None
                    if hold or stale:
                        return {"skipped": stale or why}, None
                    site.auto_fix = [k for k in ctx.cfg.fixes_for(site) if k in ("internal_links", "meta_trim")]
                    if not site.auto_fix:
                        return {"skipped": "No enabled low-risk handlers"}, None
                res = fixer.run(ctx, site, apply=getattr(args, "apply", False) or getattr(args, "autopilot", False))
            elif step == "prune":
                res = prune.run(ctx, site, apply=getattr(args, "apply", False) or getattr(args, "autopilot", False))
            elif step == "demand":    # briefs always; WordPress drafts only from the autopilot or --apply, never with --no-fix
                res = demand.run(ctx, site, apply=(getattr(args, "apply", False) or getattr(args, "autopilot", False))
                                 and not getattr(args, "no_fix", False) and not getattr(args, "control_failed", "")
                                 and not stale)
            elif step == "publish-index" and getattr(args, "control_failed", ""):   # checks and report; no IndexNow
                res = publish_index.run(ctx, site, submit=False)
            elif step == "impact":    # measured always; an automatic switch-off is a write: never with --no-fix
                failed_control = getattr(args, "control_failed", "")
                res = impact.run(ctx, site, write=not getattr(args, "no_fix", False) and not failed_control,
                                 why_not=control_note(failed_control) if failed_control else "--no-fix")
            elif step == "seo-auto":   # titles / descriptions written from the autopilot or --apply, never with --no-fix
                res = seo_auto.run(ctx, site, apply=(getattr(args, "apply", False) or getattr(args, "autopilot", False))
                                   and not getattr(args, "no_fix", False), **({"stale": stale} if stale else {}))
            elif step == "consolidate":
                res = consolidate.run(ctx, site, apply=getattr(args, "apply", False) or getattr(args, "autopilot", False))
            elif step == "refresh":
                auto = getattr(args, "autopilot", False)
                morning = auto and getattr(args, "slot", "") == "morning"
                # drafting and Tier A run in the morning chain (and `aeo refresh`), not in the control runs a comment starts
                tier = morning or getattr(args, "command", "") == "refresh"
                res = refresh.run(ctx, site, apply=(getattr(args, "apply", False) or auto) and not getattr(args, "no_fix", False)
                                  and not getattr(args, "control_failed", ""),
                                  draft_new=(getattr(args, "draft", False) or morning) and not stale, **({"tier_a": True} if tier else {}))
            else:
                res = PER_SITE[step](ctx, site)
        except Exception as exc:  # one site failing must never stop the portfolio
            ctx.log(f"[{site.domain}] {step} FAILED: {type(exc).__name__}: {exc}")
            traceback.print_exc(file=sys.stderr)
            res = {"error": f"{type(exc).__name__}: {exc}", "failed": True}
        if step in ("fix", "prune", "consolidate", "seo-auto", "refresh"):   # also after a failed step
            try:   # v25 (C36.B): what this step was allotted and did not use is free for the steps after it
                from . import allocation
                allocation.release(site.domain, step, ctx.day)
            except Exception as exc:  # noqa: BLE001 - a quota left held only orders writes, never allows one
                ctx.log(f"[{site.domain}] write-slot release after {step}: {type(exc).__name__}")
        if stale and isinstance(res, dict):
            res["stale_hold"] = stale
        keys = (res or {}).get("current_keys") if isinstance(res, dict) else None
        keys = keys if isinstance(keys, dict) and not res.get("failed") else None
        res = {k: v for k, v in (res or {}).items() if k not in ("post", "dm", "log", "current_keys")} | {"seconds": round(time.monotonic() - started, 1)}
        return res, keys

    # C13.A exception: with AI off there is no draft budget to share, and refresh and Tier A then touch only their own
    # site's files, or shared ones through locked helpers (store, journal, limits, coord, sharedlocks): two lanes.
    concurrent_refresh = (step == "refresh" and getattr(ctx.cfg, "ai_off", False)
                          and getattr(ctx.drafter, "available", True) is False)
    if (step in PARALLEL_STEPS or concurrent_refresh) and len(sites) > 1:
        # network-bound steps: a few sites at once (each keeps its own per-host concurrency); results in config order
        start = slowest_first(step, sites)
        with ThreadPoolExecutor(max_workers=2 if concurrent_refresh else SITE_WORKERS) as pool:
            by = {s.domain: r for s, r in zip(start, pool.map(one, start))}
        done = [by[s.domain] for s in sites]
    elif step == "refresh" and len(sites) > 1:
        # the run's AI budget is shared per site (refresh.ai_share); the order turns daily so no site is always last
        k = ctx.day.toordinal() % len(sites)
        turned = list(sites[k:]) + list(sites[:k])
        by = {s.domain: r for s, r in zip(turned, [one(site) for site in turned])}
        done = [by[s.domain] for s in sites]
    else:
        done = [one(site) for site in sites]
    for site, (res, keys) in zip(sites, done):
        if current is not None and keys:
            for src, ks in keys.items():
                current[(src, site.domain)] = set(ks or ())
        out[site.domain] = res
    if step == "plan":
        out["portfolio"] = {k: v for k, v in plan.portfolio(ctx.cfg, ctx.day).items() if k != "top"}
    if step == "revenue":
        out["portfolio"] = revenue.portfolio(ctx.cfg, ctx.day)
    return out


def entry(argv: list[str] | None = None) -> int:
    """`python -m aeo`: main(), then, success or not, this run's coord leases are dropped (v18 review, C27.A)."""
    try:
        return main(argv)
    finally:
        try:
            coord.end_run()
        except Exception as exc:     # never turns a finished run into a failure
            print(f"coord: leases not released ({type(exc).__name__}: {exc})", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["pitch"]:
        return pitch.main(argv[1:])
    if argv[:1] == ["locks-check"]:      # v22 (C32.B): read-only lock readiness report, no config needed
        from . import lockscheck
        return lockscheck.main(argv[1:])
    if argv[:1] in (["secret-scan"], ["retention"], ["privacy-plan"]):   # v21 (C30.E): read-only, no config needed
        from . import privacy
        return privacy.main(argv)
    ap = argparse.ArgumentParser(prog="aeo", description="Answer Engine Optimization engine for a portfolio of websites")
    ap.add_argument("command")
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--config", default="sites.yaml")
    ap.add_argument("--site", action="append", help="limit to one or more domains")
    ap.add_argument("--no-post", action="store_true", help="write reports but deliver nothing")
    ap.add_argument("--slot", default="morning", choices=["auto", "morning", "afternoon"])
    ap.add_argument("--publish", action="store_true", help="weekly: publish the approved report")
    ap.add_argument("--apply", action="store_true", help="fix: save changes to WordPress")
    ap.add_argument("--approve", help="panel: approve proposals (1,3 | all | skip)")
    ap.add_argument("--no-fix", action="store_true", help="autopilot: skip the WordPress fixer this run")
    ap.add_argument("--full", action="store_true", help="crawl: check every sitemap URL today (ignore max_pages)")
    ap.add_argument("--draft", action="store_true", help="refresh: draft refreshes for pages that lost rankings")
    ap.add_argument("--note", default="", help="decide: a note stored with the decision")
    ap.add_argument("--by", default="", help="decide: who decided (default: the configured owner)")
    ap.add_argument("--site-out", default="dist")
    ap.add_argument("--mirror", nargs="*", default=[])
    args = ap.parse_args(argv)

    cfg = load(store.path(args.config) if not Path(args.config).is_absolute() else args.config)
    http.count_requests()
    http.OWNED_HOSTS.update(s.domain.lower().removeprefix("www.") for s in cfg.sites)
    day = store.today(cfg.timezone)
    try:
        paused = control.apply_settings(cfg)
        args.control_failed = ""
    except Exception as exc:   # unreadable control/settings.json: fail closed (no live-site write this run)
        paused, args.control_failed = set(), f"settings: {type(exc).__name__}: {exc}"
        print(f"{control.REPAIR}: live-site writes are skipped this run; owner undo commands still run", file=sys.stderr)
    sites = cfg.select(args.site)
    if paused and (not args.site or args.command in WRITES):   # a paused site gets no writes, even when named
        sites = [s for s in sites if s.domain not in paused]
    if args.full:
        for s in sites:
            s.max_pages = 100000
    if args.no_post:
        notify.disable()
    ctx = Ctx(cfg=cfg, day=day, drafter=Drafter(cfg.drafting_model, cfg.drafting_effort, cfg.max_drafts_per_run), deliver=not args.no_post)
    cmd = args.command
    if cmd == "safe":
        if args.control_failed or control.pending():
            print("Apply pending decisions and verify settings before a safe batch.")
            return 1
        sites = [s for s in sites if s.domain not in paused]
        cmd, args.apply = "fix", not args.no_fix
    if cmd in WRITES or cmd in ("coord", "pull", "impact"):   # impact: what-works judges only with the siblings read
        # one Coord per run: submits, inspections and edits check the sibling engines' claims and record their own
        coord.current(today=day, log=ctx.log, repo=getattr(cfg, "repository", "") or coord.THIS_REPO)

    if cmd == "recovery":
        from . import growth
        if args.control_failed:
            return 1
        for site in sites:
            if site.domain not in paused:
                print(site.domain, growth.investigate(site, day))
        return 0
    if cmd == "pitch-seo":
        if args.site_out != "dist" and len(sites) != 1:
            ap.error("pitch-seo --site-out needs exactly one --site (without it, each site gets its own file)")
        for s in sites:
            print(pitch.seo_export(s, Path(args.site_out) if args.site_out != "dist" else None))
        return 0
    if cmd == "site":
        from .site import build
        out = build(Path(args.site_out), args.mirror)
        print(f"dashboard written to {out}")
        return 0
    if cmd == "status":
        print(json.dumps({"day": str(day), "sites": [s.domain for s in sites], "engines": [e.name for e in cfg.live_engines],
                          "ai": cfg.ai_record(), "drafting": Drafter.status(), "delivery": notify.configured(),
                          "open_actions": {s.domain: len(store.open_actions(s.domain)) for s in sites}}, indent=1))
        return 0
    if cmd == "ai-test":   # v20 (C29.F): what the AI setting allows; with ai.provider custom, one tiny call to it
        from . import llm
        rec = llm.ai_test()
        print(json.dumps(rec, indent=1))
        return 0 if rec.get("ok") else 1
    if cmd == "evidence":
        sub = args.rest[0] if args.rest else "list"
        if sub == "list":
            for s in sites:
                entries = evidence.load(s.domain)
                print(f"[{s.domain}] {len(entries)} evidence entries")
                for e in entries[:15]:
                    print(f"  {e.get('id')} ({e.get('kind')} · {','.join(e.get('topics') or [])}): {str(e.get('text', ''))[:100]}")
            return 0
        if sub == "add":
            if len(sites) != 1 or len(args.rest) < 3:
                ap.error("evidence add --site <domain> <topics-comma-separated> <text> [kind]")
            topics = [t.strip() for t in args.rest[1].split(",") if t.strip()]
            text = args.rest[2]
            kind = args.rest[3] if len(args.rest) > 3 else "experience"
            item, created = evidence.add(sites[0].domain, text, topics=topics, kind=kind, day=day)
            verb = "added" if created else "updated"
            print(f"[{sites[0].domain}] {verb} {item['id']}: {item['text'][:80]}")
            return 0
        ap.error("evidence: use `list` or `add`")
    if cmd == "done":
        ok = store.close_group(int(args.rest[0]), day, "closed by hand")     # a cross-site template ask: every site (C17.C)
        print(f"closed {ok}" if ok else "no open action with that id")
        masterdoc.render_all(cfg, cfg.sites, day)
        return 0 if ok else 1
    if cmd == "init":
        for s in sites:
            reg = panel.ensure(s, cfg.questions_per_site, day)
            print(f"[{s.domain}] panel: {len(reg.get('questions', []))} questions")
        masterdoc.render_all(cfg, sites, day)
        return 0
    if cmd == "decide":
        try:   # <kind> <target> <decision>, or seo_meta <url> title=… description=…, or seo_meta_revert <url>
            kind, target, decision, note = control.parse_cli(args.rest, args.note)
            d = control.record(kind, target, decision, by=args.by or cfg.owner, note=note, cfg=cfg)
        except control.SettingsUnreadable:
            print(f"{control.RECORDED_WAITING}: {kind} {target} {decision}")
            return 1
        except ValueError as exc:
            ap.error(str(exc))
        print(f"recorded {d['id']}: {d['kind']} {d['target']} {d['decision']}")
        try:
            rows = control.apply(ctx, cfg, writes=not args.no_fix)
        except control.SettingsUnreadable as exc:
            print(f"not applied: {exc}")
            return 1
        for row in rows:
            print(f"  {row['result']}")
        return 0
    if cmd == "comment":   # decisions from a GitHub issue comment or new issue (aeo-comment-control.yml; owner only)
        from . import comment_control
        assoc = os.environ.get("COMMENT_ASSOCIATION", "")
        if comment_control.authorized(assoc):
            issue = os.environ.get("ISSUE_NUMBER", "").strip()   # GitHub's event data (the workflow), never the comment
            reply = comment_control.run(os.environ.get("COMMENT_BODY", ""), by=os.environ.get("COMMENT_AUTHOR") or cfg.owner, cfg=cfg,
                                        issue=int(issue) if issue.isdigit() else None)
        else:   # the workflow already skips everyone else; this is the second check, and it records nothing
            reply = comment_control.REFUSED
        if os.environ.get("REPLY_FILE"):
            Path(os.environ["REPLY_FILE"]).write_text(reply, encoding="utf-8")
        print(reply)
        return 0
    if args.control_failed and cmd == "helper" and not {"inspect", "probe", "isolate"} & set(args.rest) \
            and not any(a.startswith("reactivate=") for a in args.rest):
        print(f"helper install: refused, {control_note(args.control_failed)}")   # a forward write; rollbacks still run
        return 1
    if cmd == "helper":   # install or check the WordPress helper with the saved WP_AUTH logins; owner-dispatched, never scheduled
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "infra"))
        import install_helper
        chosen = [a for s in sites if s.wordpress for a in ("--site", s.domain)]
        if not chosen:
            print("no WordPress site selected (paused sites are left out)")
            return 1
        if "inspect" in args.rest:      # read only: why an active helper snippet does not run
            return install_helper.main(chosen + ["--inspect"])
        if "probe" in args.rest:        # one removed empty snippet: does Code Snippets run snippets at all
            return install_helper.main(chosen + ["--probe"])
        if "isolate" in args.rest:      # one site: switch off every other active snippet (listed in data/helper/ first)
            return install_helper.main(chosen + ["--isolate"])
        again = next((a.split("=", 1)[1] for a in args.rest if a.startswith("reactivate=")), None)
        if again:                       # one site: switch the listed snippet ids back on
            return install_helper.main(chosen + ["--reactivate", again])
        return install_helper.main(chosen + (["--dry-run"] if args.no_fix else [])
                                   + (["--with-code-snippets"] if "with-code-snippets" in args.rest else []))
    if cmd == "unlink":   # owner-dispatched: remove one engine link (python -m aeo unlink <source> <target> --site D)
        from .modules import fixer
        if len(sites) != 1 or len(args.rest) != 2:
            print("usage: python -m aeo unlink <source post URL> <target URL> --site <domain>")
            return 1
        rec = fixer.unlink(ctx, sites[0], args.rest[0], args.rest[1], apply=not args.no_fix)
        print(json.dumps(rec, indent=1))
        return 0 if rec["result"] in ("saved", "planned", "absent") else 1
    if cmd == "revert-content":   # owner-dispatched: undo one Tier A edit from its backup (python -m aeo revert-content <id> --site D)
        from .modules import tier_a
        if len(sites) != 1 or len(args.rest) != 1:
            print("usage: python -m aeo revert-content <record id, ta-…> --site <domain>")
            return 1
        rec = tier_a.revert(ctx, sites[0], args.rest[0], apply=not args.no_fix)
        print(json.dumps(rec, indent=1))
        return 0 if rec["result"] in ("live", "saved", "unverified", "planned") else 1
    if cmd == "unprune":   # owner-dispatched: put a pruned page's robots field back (python -m aeo unprune <url> --site D)
        if len(sites) != 1 or len(args.rest) != 1:
            print("usage: python -m aeo unprune <page URL> --site <domain>")
            return 1
        rec = prune.revert_page(ctx, sites[0], args.rest[0], apply=not args.no_fix)
        print(json.dumps(rec, indent=1))
        return 0 if rec["result"] in ("unpruned", "planned") else 1
    if cmd == "unmerge":   # owner-dispatched: undo one merge (python -m aeo unmerge <old url> --site D)
        if len(sites) != 1 or len(args.rest) != 1:
            print("usage: python -m aeo unmerge <old post URL> --site <domain>")
            return 1
        rec = consolidate.unmerge(ctx, sites[0], args.rest[0], apply=not args.no_fix)
        print(json.dumps(rec, indent=1, default=str))
        return 0 if rec["result"] in ("unmerged", "planned") else 1
    if cmd == "panel" and args.approve:
        for s in sites:
            print(f"[{s.domain}] " + "; ".join(panel.approve(s, args.approve, day)))
        return 0

    aliases = {"alert": "alert", "lost-citation": "alert", "comparison": "compare", "citation-hunt": "hunt", "llms": "generate", "schema": "generate",
               "publish": "publish-index"}
    if cmd == "daily":
        steps = ["pull", "doctor", "updates", "crawl", "answers", "alert", "answer-intel", "standup"]
    elif cmd == "control":
        steps = ["control", "refresh"]
        args.apply = not args.no_fix
    elif cmd == "autopilot":
        auto = args.slot == "auto"
        slot = args.slot if not auto else resolve_slot(day, store.now(cfg.timezone).hour)
        waiting = [] if slot else control.pending()
        if not slot and not waiting:
            print(f"autopilot: nothing due ({day}, {store.now(cfg.timezone):%H:%M} {cfg.timezone})")
            _gh_output("due", "none")
            return 0
        if not slot:
            # Decisions wait (a comment's or the dashboard's control run can be replaced in the queue by this very
            # wake-up): apply them now, exactly as `aeo control` does.
            print(f"autopilot: nothing due ({day}, {store.now(cfg.timezone):%H:%M} {cfg.timezone}); "
                  f"{len(waiting)} pending decision(s): running control")
            _gh_output("due", "control")
            cmd, steps = "control", ["control", "refresh"]
            args.apply = not args.no_fix
        else:
            _gh_output("due", slot)
            return _autopilot(slot, auto, ctx, sites, args, cfg, day, ap)
    else:
        steps = [aliases.get(cmd, cmd)]
    return _execute(cmd, steps, ctx, sites, args, cfg, day, ap)


def _autopilot(slot: str, auto: bool, ctx: Ctx, sites, args, cfg, day, ap) -> int:
    """Run `slot`. With --slot auto, then run every further slot due today that has not run yet, in order, in this
    same job: GitHub fires few of the hourly wake-ups, and a late one used to run the morning chain only, so the
    afternoon slot was skipped for whole days. Each slot keeps its own attempt counter and run record, so
    resolve_slot never runs a slot twice in one job, and a slot again on a later wake-up only to retry what failed
    (at most wake.MAX_TRIES attempts; a retry re-runs only the failed steps and sites, _execute); a slot is started only within CATCHUP_BUDGET_S of the first
    (the workflow's job timeout is 120 minutes), otherwise the next wake-up takes it. Exit 1 if any slot failed."""
    started, code, ran = time.monotonic(), 0, []
    while slot and slot not in ran:
        ran.append(slot)
        args.autopilot, args.slot = True, slot
        n, resume = 0, None
        if not args.site:      # only a portfolio-wide run counts as the slot's attempt (resolve_slot)
            n = _attempt(day, slot)
            if n > wake.MAX_TRIES:
                # an owner's explicit dispatch after the day's attempts were used: a fresh run of the whole slot
                ctx.log(f"autopilot: {slot} dispatched by the owner after today's {wake.MAX_TRIES} attempts: it runs in full")
            else:
                resume = _resume_base(day, slot)   # a retry re-runs only what failed (or never ran) earlier today
            if resume is not None:
                ctx.log(f"autopilot: {slot} attempt {n} of {wake.MAX_TRIES}: continuing from the earlier "
                        f"{resume.get('resumed_from', 'record')}; only failed or unfinished steps run")
        steps = [s for s in due(day, slot, cfg) if not (args.no_fix and s in ("fix", "prune", "consolidate"))]
        code = max(code, _execute("autopilot", steps, ctx, sites, args, cfg, day, ap, resume=resume, attempt=n))
        if not auto or args.site:     # an explicit slot or a run for some sites never chains
            break
        slot = resolve_slot(day, store.now(cfg.timezone).hour, ran)
        if slot and slot not in ran:
            used = time.monotonic() - started
            if used > CATCHUP_BUDGET_S:
                ctx.log(f"autopilot: {slot} is due too; left to the next wake-up ({used:.0f}s of {CATCHUP_BUDGET_S}s used)")
                break
            ctx.log(f"autopilot: {slot} is due too: catching it up in this run")
    return code


def _execute(cmd: str, steps: list[str], ctx: Ctx, sites, args, cfg, day, ap, resume: dict | None = None,
             attempt: int = 0) -> int:
    """Run `steps` as one command: pending decisions first where it writes, then each step, the sweep, the master
    docs and the run record (data/runs/<day>-<slot or command>.json). Exit 1 if a step or site failed.

    A portfolio-wide autopilot slot writes a checkpoint after every step. With `resume` (an earlier attempt's record
    with failures, or a stopped run's checkpoint) a step that completed is not repeated, a step that failed for some
    sites runs again for those sites only, and the results are merged into the same record (_retry_plan)."""
    if "control" not in steps and (cmd in WRITES or any(s in WRITES for s in steps)) and control.pending():
        # a decision saved since the last run (a /pause by comment exists only as a decision file) holds before
        # this command writes anything
        steps = ["control"] + steps
    if "control" in steps:
        # a refresh approval is applied only by a run that publishes refreshes afterwards; otherwise it stays
        # pending for the next control run instead of waiting for tomorrow morning's refresh step
        args.refresh_follows = "refresh" in steps[steps.index("control") + 1:]
    unknown = [s for s in steps if s not in PER_SITE and s not in ("pull", "doctor", "answers", "weekly", "fix", "control", "refresh", "updates")]
    if unknown:
        ap.error(f"unknown command: {cmd}")
    summary = {"day": str(day), "slot": args.slot if cmd == "autopilot" else cmd, "steps": {}}
    if args.site:   # a site-limited run never stands in for the portfolio (resolve_slot, catch_up)
        summary["sites"] = sorted(args.site)
    started = time.monotonic()
    current: dict = {}
    slot_run = cmd == "autopilot" and not args.site
    before = (resume or {}).get("steps") or {}
    if resume is not None:
        summary["resumed_from"] = resume.get("resumed_from", "record")
        summary["step_seconds"] = dict(resume.get("step_seconds") or {})   # the earlier attempt's wall times stay
        summary["step_requests"] = dict(resume.get("step_requests") or {})  # and its request counts (v21 review)
        summary["retried"] = []
    if attempt:
        summary["attempt"] = attempt
    for step in steps:
        prev = before.get(step)
        plan_ = _retry_plan(step, prev) if resume is not None and step in before else None
        if plan_ is True:
            summary["steps"][step] = prev
            ctx.log(f"== {step}: completed in an earlier attempt today, not repeated ==")
            continue
        only = plan_ or None
        if resume is not None:
            summary["retried"].append({"step": step, "sites": only or []})
        failed_control = getattr(args, "control_failed", "")
        if step in LIVE_WRITES and failed_control and step not in READ_ONLY_WHEN_FAILED:
            # fail closed: never a live write after control failed; marked failed so the next attempt runs it
            skip = {"skipped": "control failed", "error": control_note(failed_control), "failed": True}
            summary["steps"][step] = ({**prev, **{d: dict(skip) for d in only}} if only else skip)
            ctx.log(f"== {step}: {control_note(failed_control)} ==")
        else:
            ctx.log(f"== {step} ==" + (f" (again for {', '.join(only)})" if only else ""))
            t, req0 = time.monotonic(), dict(http.REQUESTS)
            run_sites = [s for s in sites if s.domain in only] if only else sites
            res = run_step(step, ctx, run_sites, args, current)
            if only and isinstance(res, dict):
                # a failed site the control step paused since is relabelled; any other missing site keeps its failure
                paused = set(((summary["steps"].get("control") or {}).get("paused")) or [])
                gone = {d: {"skipped": "site paused"} for d in only if d in paused}
                res = {**prev, **gone, **res}
            if step in LIVE_WRITES and failed_control and isinstance(res, dict):
                # its read-only part ran with writes off: still failed, so the next attempt runs it with writes on
                res = {**res, "error": control_note(failed_control) + " (writes only; the read-only part ran)", "failed": True}
            summary["steps"][step] = res
            key = "retry_step_seconds" if step in summary.get("step_seconds", {}) else "step_seconds"
            summary.setdefault(key, {})[step] = round(time.monotonic() - t, 1)   # wall time (parallel steps overlap sites)
            # v21 (C30.G): requests this step sent through `requests`, per host (the efficiency profile's evidence)
            summary.setdefault(key.replace("seconds", "requests"), {})[step] = http.requests_since(req0)
            ctx.log(f"== {step} done in {time.monotonic() - t:.0f}s")
        if slot_run:
            store.write_json(_checkpoint_path(day, summary["slot"]), summary)
    # a step an earlier attempt ran that this attempt's list leaves out (--no-fix, a fix switched off since) keeps its
    # earlier result, failures included: a shorter list never makes a failed slot look done (v13 review)
    carried = [k for k in before if k not in summary["steps"]]
    for k in carried:
        summary["steps"][k] = before[k]
    if carried:
        summary["carried"] = carried
    summary["errors"] = failures(summary["steps"])
    if slot_run and summary["errors"]:
        what = "; ".join(f"{e['step']}" + (f" ({e['site']})" if e["site"] else "") for e in summary["errors"])[:600]
        if attempt >= wake.MAX_TRIES:
            # the last attempt: the slot is over for today (no endless retries); the run log says what stayed failed
            summary["stayed_failed"] = summary["errors"]
            which = (f"attempt {attempt} of {wake.MAX_TRIES}" if attempt <= wake.MAX_TRIES
                     else "the owner's run after the day's attempts")
            store.log_run("autopilot", "portfolio", f"{summary['slot']}: still failed after {which}, not retried "
                          f"today: {what}", day)
        else:
            store.log_run("autopilot", "portfolio", f"{summary['slot']}: failed in attempt {attempt or 1} of "
                          f"{wake.MAX_TRIES}, the next wake-up re-runs only these: {what}", day)
    summary["seconds"] = round(time.monotonic() - started)
    summary["finished"] = store.now().isoformat(timespec="seconds")
    if current:
        # close what a module re-evaluated and no longer finds: only the (source, site) pairs it reported (C6)
        summary["swept"] = store.sweep(current, day)
    if summary["steps"] and sites:
        try:   # v25 (C36.G): who changed the swept rows' pages, from the stored saves; v27 (C38.B): closer closes
            from . import outcomes      # with no closer and the last ATTRIBUTE_DAYS days too, swept today or not
            summary["swept_attributed"] = outcomes.attribute_sweeps(cfg, day)
        except Exception as exc:  # noqa: BLE001 - attribution never fails a run
            ctx.log(f"sweep attribution skipped: {type(exc).__name__}: {exc}")
    if summary["steps"] and sites:
        # v15 (C25.6): routing once more after every step, so a row a later step raised (entity, publish-index, gsc...)
        # has its executor, priority, value and group today, not at tomorrow's standup
        t = time.monotonic()
        try:
            summary["routed"] = {**priority.apply(cfg, day, list(sites)), "seconds": round(time.monotonic() - t, 1)}
        except Exception as exc:   # never a reason to fail the run: tomorrow's standup routes again
            ctx.log(f"routing after the run skipped: {type(exc).__name__}: {exc}")
        try:   # v17 (C26.H): the day's queue numbers, so the intervention rate has a history
            from . import outcomes
            summary["outcomes"] = outcomes.snapshot(day)
        except Exception as exc:
            ctx.log(f"outcomes snapshot skipped: {type(exc).__name__}: {exc}")
    masterdoc.render_all(cfg, cfg.sites, day)
    if cmd in WRITES or any(s in WRITES for s in steps):
        try:   # per-run artefacts nothing reads, past their window (C13.D); never a reason to fail the run
            from . import housekeeping
            gone = housekeeping.run(day, log=ctx.log)
            if any(gone.values()):
                summary["housekeeping"] = gone
        except Exception as exc:
            ctx.log(f"housekeeping skipped: {type(exc).__name__}: {exc}")
    if cmd == "autopilot" and summary["slot"] == "morning" and not args.site:
        try:   # drafts waiting for the owner: one "AEO drafts <date>" issue, approved with one comment (in Actions only)
            from . import drafts_issue
            listed = drafts_issue.flush(cfg, day, log=ctx.log)
            if listed:
                summary["drafts_issue"] = listed
        except Exception as exc:
            ctx.log(f"drafts issue skipped: {type(exc).__name__}: {exc}")
    # owner DMs held this slot (no DM channel set, in Actions): one comment on the "AEO inbox" issue
    inbox = notify.flush_inbox(summary["slot"], day)
    if inbox:
        summary["inbox"] = inbox
    store.write_json(store.data("runs", _summary_name(day, summary["slot"], cmd, args.site)), summary)
    if slot_run:
        _checkpoint_path(day, summary["slot"]).unlink(missing_ok=True)   # the record supersedes it
    print(json.dumps(summary, indent=1, default=str)[:6000])
    for e in summary["errors"]:   # a GitHub annotation per failure; the run turns red and GitHub emails the owner
        print(f"::error title=aeo {e['step']}::{e['site'] or 'portfolio'}: {e['error']}"[:900])
    return 1 if summary["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
