"""Command line: python -m aeo <command> [--site domain ...] [--no-post]

  autopilot [--slot morning|afternoon]   run whatever the cadence says is due now (the scheduler)
  daily                                  pull → doctor → crawl → answers → alert → standup
  pull | crawl | answers | alert | standup | publish-index | reddit | weekly [--publish]
  hunt | panel [--approve 1,3|all|skip] | compare | entity | answerability
  gsc | indexation | links | plan | impact          search-console-seo, index coverage, internal links, 90-day plan, results
  bing | bing-submit | triage | doctor           Bing index and crawl health, Bing URL submission, URL triage, data freshness
  opportunities | monetize | generate | fix [--apply]
  refresh [--apply] [--draft]                   content refreshes: check, publish the approved ones, draft new ones
  decide <kind> <target> <decision> [--note ..] record an owner decision (refresh r-… approve, action 12 done, site x pause)
  control                                       apply pending decisions, then publish approved refreshes
  pitch <build_pitch.py flags>                  new-business-pitch-builder for a prospect (see .claude/skills/)
  pitch-seo --site domain [--site-out file]     seo_pages.csv for the pitch builder from a site's Search Console data
  site [--site-out dist] [--mirror build ...]   build the dashboard
  status | done <id> | init
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from datetime import timedelta
from pathlib import Path

from . import control, http, masterdoc, notify, store
from .config import load
from .llm import Drafter, has_credentials
from .modules import Ctx
from .modules import (answerability, answers, bing, citation_hunt, comparison, crawler, doctor, entity, fixer, generate, gsc, impact,
                      indexation, links, lost_citation, monetize, opportunities, panel, pitch, plan, publish_index, reddit, refresh,
                      standup, triage, weekly)

PER_SITE = {
    "crawl": crawler.run, "alert": lost_citation.run, "standup": standup.run, "publish-index": publish_index.run,
    "reddit": reddit.run, "hunt": citation_hunt.run, "panel": panel.run, "compare": comparison.run, "entity": entity.run,
    "answerability": answerability.run, "opportunities": opportunities.run, "monetize": monetize.run, "generate": generate.run,
    "gsc": gsc.run, "indexation": indexation.run, "links": links.run, "plan": plan.run, "impact": impact.run,
    "bing": bing.run, "bing-submit": bing.submit_run, "triage": triage.run,
}


WRITES = {"autopilot", "daily", "control", "refresh", "fix", "bing-submit", "publish-index", "weekly"}


def due(day, slot: str, cfg) -> list[str]:
    """The skillset's cadence, in the configured timezone."""
    if slot == "afternoon":
        return ["publish-index"]
    wd = day.weekday()  # Monday = 0
    steps = ["control", "pull", "doctor", "crawl", "answers", "alert"]
    if any(cfg.submit_for(s) for s in cfg.sites):
        steps.append("bing-submit")
    if any(cfg.fixes_for(s) for s in cfg.sites):
        steps.append("fix")
    steps.append("standup")
    if wd < 5:
        steps.append("reddit")
    if wd == 0:
        # search-console-seo first: opportunities skips what it covers, links targets its page-1 finds,
        # the plan values everything, and the weekly report picks its three actions from the result
        steps += ["gsc", "opportunities", "indexation", "bing", "triage", "links", "monetize", "plan", "impact", "weekly"]
    steps.append("refresh")   # publishes approved refreshes daily; on Mondays (after gsc) it also drafts new ones
    if wd == 1:
        steps.append("hunt")
        if day.day <= 7:  # first Tuesday of the month (cron cannot express this reliably)
            steps.append("answerability")
    if wd == 2:
        steps += ["panel", "compare"]
    if wd == 3:
        steps.append("entity")
    if wd == 4:
        steps.append("generate")
    return steps


def run_step(step: str, ctx: Ctx, sites, args) -> dict:
    out = {}
    if step == "pull":
        from .searchdata import pull
        return pull(ctx.cfg, sites, ctx.day, log=ctx.log)
    if step == "answers":
        return answers.run(ctx, sites)
    if step == "control":
        try:
            res = {"applied": control.apply(ctx, ctx.cfg, log=ctx.log)}
        except Exception as exc:   # a broken decision file must not stop the run
            ctx.log(f"control FAILED: {type(exc).__name__}: {exc}")
            traceback.print_exc(file=sys.stderr)
            res = {"error": f"{type(exc).__name__}: {exc}"}
        # the decisions may have paused a site or switched a fix: this same run honours them
        paused = control.apply_settings(ctx.cfg)
        if paused:
            sites[:] = [s for s in sites if s.domain not in paused]
            res["paused"] = sorted(paused)
        return res
    if step == "doctor":   # a report on the data, never a reason to stop the run
        try:
            return doctor.run(ctx.cfg, sites, ctx.day, log=ctx.log)
        except Exception as exc:
            ctx.log(f"doctor FAILED: {type(exc).__name__}: {exc}")
            traceback.print_exc(file=sys.stderr)
            return {"error": f"{type(exc).__name__}: {exc}"}
    for site in sites:
        started = time.monotonic()
        try:
            if step == "weekly":
                res = weekly.run(ctx, site, publish_now=getattr(args, "publish", False))
            elif step == "fix":
                res = fixer.run(ctx, site, apply=getattr(args, "apply", False) or getattr(args, "autopilot", False))
            elif step == "refresh":
                auto = getattr(args, "autopilot", False)
                res = refresh.run(ctx, site, apply=(getattr(args, "apply", False) or auto) and not getattr(args, "no_fix", False),
                                  draft_new=getattr(args, "draft", False) or (auto and ctx.day.weekday() == 0))
            else:
                res = PER_SITE[step](ctx, site)
        except Exception as exc:  # one site failing must never stop the portfolio
            ctx.log(f"[{site.domain}] {step} FAILED: {type(exc).__name__}: {exc}")
            traceback.print_exc(file=sys.stderr)
            res = {"error": f"{type(exc).__name__}: {exc}"}
        res = {k: v for k, v in (res or {}).items() if k not in ("post", "dm", "log")} | {"seconds": round(time.monotonic() - started, 1)}
        out[site.domain] = res
    if step == "plan":
        out["portfolio"] = {k: v for k, v in plan.portfolio(ctx.cfg, ctx.day).items() if k != "top"}
    return out


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["pitch"]:
        return pitch.main(argv[1:])
    ap = argparse.ArgumentParser(prog="aeo", description="Answer Engine Optimization engine for a portfolio of websites")
    ap.add_argument("command")
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--config", default="sites.yaml")
    ap.add_argument("--site", action="append", help="limit to one or more domains")
    ap.add_argument("--no-post", action="store_true", help="write reports but deliver nothing")
    ap.add_argument("--slot", default="morning", choices=["morning", "afternoon"])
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
    http.OWNED_HOSTS.update(s.domain.lower().removeprefix("www.") for s in cfg.sites)
    day = store.today(cfg.timezone)
    paused = control.apply_settings(cfg)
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
                          "claude_drafting": has_credentials(), "delivery": notify.configured(),
                          "open_actions": {s.domain: len(store.open_actions(s.domain)) for s in sites}}, indent=1))
        return 0
    if cmd == "done":
        ok = store.close_action(int(args.rest[0]), day, "closed by hand")
        print("closed" if ok else "no open action with that id")
        masterdoc.render_all(cfg, cfg.sites, day)
        return 0 if ok else 1
    if cmd == "init":
        for s in sites:
            reg = panel.ensure(s, cfg.questions_per_site, day)
            print(f"[{s.domain}] panel: {len(reg.get('questions', []))} questions")
        masterdoc.render_all(cfg, sites, day)
        return 0
    if cmd == "decide":
        if len(args.rest) != 3:
            ap.error("decide <kind> <target> <decision>, e.g. decide refresh r-3426-20261130 approve")
        try:
            d = control.record(*args.rest, by=args.by or cfg.owner, note=args.note, cfg=cfg)
        except ValueError as exc:
            ap.error(str(exc))
        print(f"recorded {d['id']}: {d['kind']} {d['target']} {d['decision']}")
        for row in control.apply(ctx, cfg):
            print(f"  {row['result']}")
        return 0
    if cmd == "panel" and args.approve:
        for s in sites:
            print(f"[{s.domain}] " + "; ".join(panel.approve(s, args.approve, day)))
        return 0

    aliases = {"alert": "alert", "lost-citation": "alert", "comparison": "compare", "citation-hunt": "hunt", "llms": "generate", "schema": "generate",
               "publish": "publish-index"}
    if cmd == "daily":
        steps = ["pull", "doctor", "crawl", "answers", "alert", "standup"]
    elif cmd == "control":
        steps = ["control", "refresh"]
        args.apply = not args.no_fix
    elif cmd == "autopilot":
        args.autopilot = True
        steps = [s for s in due(day, args.slot, cfg) if not (args.no_fix and s == "fix")]
    else:
        steps = [aliases.get(cmd, cmd)]
    unknown = [s for s in steps if s not in PER_SITE and s not in ("pull", "doctor", "answers", "weekly", "fix", "control", "refresh")]
    if unknown:
        ap.error(f"unknown command: {cmd}")
    summary = {"day": str(day), "slot": args.slot if cmd == "autopilot" else cmd, "steps": {}}
    for step in steps:
        ctx.log(f"== {step} ==")
        t = time.monotonic()
        summary["steps"][step] = run_step(step, ctx, sites, args)
        ctx.log(f"== {step} done in {time.monotonic() - t:.0f}s")
    masterdoc.render_all(cfg, cfg.sites, day)
    store.write_json(store.data("runs", f"{day}-{summary['slot']}.json"), summary)
    print(json.dumps(summary, indent=1, default=str)[:6000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
