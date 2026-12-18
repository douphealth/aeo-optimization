"""Growth OS. Read models and bounded, non-mutating URL recovery investigations."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import date, timedelta

from . import execution, priority, recovery, store


def revision():
    for key in ("CF_PAGES_COMMIT_SHA", "GITHUB_SHA"):
        if os.environ.get(key):
            return os.environ[key]
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], timeout=3, stderr=subprocess.DEVNULL).decode().strip()
    except (OSError, subprocess.SubprocessError):
        return None


def fingerprint(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()


def panel_fingerprint(site):
    """What a panel approval ("domain:1,3") points into: the newest proposal block's items (not its status, which an
    earlier approval from the same list changes). None without one, or when the file cannot be read: it never stops a
    build, and an approval then has nothing to bind to."""
    import yaml
    from .modules import panel
    try:
        blocks = panel.load_registry(site).get("proposals") or []
    except (OSError, yaml.YAMLError):
        return None
    return fingerprint(blocks[0].get("items")) if blocks else None


def project(payload, cfg):
    sites = {s.domain: s for s in cfg.sites} if cfg else {}
    ordered = sorted((a for a in payload["actions"] if a.get("status") != "done"), key=priority.sort_key)
    for i, a in enumerate(ordered):
        a["rank"] = i
        if priority.critical(a):
            a["critical"] = True
    payload["revision"] = revision()
    payload["portfolio_paused"] = store.path("control", "portfolio-pause.json").exists()
    for a in ordered:
        if a.get("source") != "links" or a.get("handler") != "fix:internal_links" or a.get("urls"):
            continue
        links = store.read_json(store.data("links", a["site"]+".json"), {}) or {}
        if isinstance(links, dict) and links.get("suggestions"):
            targets = list(dict.fromkeys(s["target"] for s in links["suggestions"] if isinstance(s, dict) and s.get("target")))
            a.update(urls=targets, action=f"Check {len(targets)} planned link targets for eligible existing anchors",
                     last_seen=links.get("updated") or a.get("last_seen"))
    payload["missions"] = [execution.mission(a, sites.get(a.get("site"))) for a in ordered
                           if priority.doable(a) or a.get("held") or a.get("depends_on")]
    payload["missions"].sort(key=lambda m: m["state"] == "blocked")
    for s in payload["sites"]:
        d = s["domain"]
        rev = (payload.get("intel", {}).get("revenue", {}).get("sites") or {}).get(d) or {}
        raw = store.read_json(store.data("revenue", f"{d}.json"), {}) or {}
        org = raw.get("organic") if isinstance(raw, dict) else None
        ai = (payload.get("ai_visibility", {}).get(d) or {}).get("bing_ai") or {}
        outcomes = (payload.get("outcomes", {}).get("sites") or {}).get(d) or {}
        totals = ((outcomes.get("verification_28d") or {}).get("total") or {})
        s["metrics"] = {"revenue": rev.get("organic_revenue"), "currency": rev.get("currency"),
                        "period": rev.get("period"), "events": org.get("key_events") if isinstance(org, dict) else None,
                        "citations": ai.get("citations") if ai.get("status") == "measured" else None,
                        "citation_period": ai.get("period"), "index_date": (payload["indexation"].get(d) or {}).get("updated"),
                        "verified": totals.get("live"), "writes": totals.get("writes"),
                        "autonomous": (outcomes.get("funnel_28d") or {}).get("verified_autonomous")}
    return payload


def checks_path(domain):
    return store.data("recovery", f"{domain}-checks.json")


def cohort(site, day):
    domain = site.domain
    idx = store.read_json(store.data("indexation", f"{domain}.json"), {}) or {}
    if not isinstance(idx, dict) or idx.get("rate") is None or idx["rate"] >= .5:
        return None
    from . import ownership, coord
    from .config import norm_url
    from .searchdata import interval_for
    # Rebuild from current inspections, not the weekly, top-300 export.
    co = coord.active()
    protected, why = ownership.ace_commercial(domain, co) if co else (None, "no live claims at build time")
    sibling, _ = ownership.recovering(domain, co, day) if co else (None, "")
    doc = recovery.build(site, day, idx, protected, why, persist=False)
    if not doc:
        return None
    checks = store.read_json(checks_path(domain), {}) or {}
    due_days, _ = interval_for(domain, day, log=lambda *a: None)     # v26 (C37.A): the schedule refresh_index keeps
    for r in doc["rows"]:
        url, diag, p = r["url"], r["diagnosis"], r.get("proposal") or {}
        check = checks.get(url) or {}
        r["owner"] = "Index Engine recovery claim" if sibling and norm_url(url) in sibling else check.get("owner")
        r["inspection_due"] = None
        if diag.get("in_sitemap") and diag.get("http_status") == 200:
            try:
                due = date.fromisoformat(diag["inspected"][:10]) + timedelta(days=due_days(url)+1)
            except (TypeError, ValueError):
                due = day
            r["inspection_due"] = str(max(day, due))
        proposal = {"redirect_301": "Review 301 to " + str(p.get("to")),
                    "owner_check": "Confirm exclusion intent before changing robots, noindex or sitemap",
                    "recheck": "Recheck live HTTP before choosing a repair"}.get(p.get("kind"),
                    "Compare HTTP, canonical and index verdict before selecting a repair")
        risky = p.get("kind") in ("redirect_301", "owner_check")
        m = execution.mission({"site": domain, "urls": [url], "source": "index:recovery",
            "action": proposal, "evidence": r["observed"], "last_seen": diag.get("inspected"),
            "risk": "high" if risky else "low", "priority": "P1" if risky else "P2",
            "executor": "owner" if risky else "auto", "handler": "recovery",
            "state": "blocked" if risky else check.get("state", "proposed"),
            "depends_on": ["owner authorization"] if risky else [], "verification": check or None,
            "next_attempt": check.get("next") or str(day), "validation": "HTTP recheck plus fresh URL Inspection",
            "rollback": "Read only. Redirects require a separately approved reversible change."})
        r["mission"] = m
    doc["index_date"] = idx.get("updated")
    return doc


def investigate(site, day, limit=6, checker=None):
    """Two workers maximum. HTTP success is not an indexation win. Retain the prior observation."""
    from .modules.triage import live_check
    doc = cohort(site, day)
    if not doc:
        return {"checked": 0}
    path = checks_path(site.domain)
    checks = store.read_json(path, {}) or {}
    candidates = [r for r in doc["rows"] if site.owns(r["url"]) and r["mission"]["next_attempt"] <= str(day)]
    candidates.sort(key=lambda r: (r["mission"]["next_attempt"], -r["rank"]))
    batch = candidates[:max(0, min(limit, 12))]
    if not batch:
        return {"checked": 0}
    answers = (checker or live_check)([r["url"] for r in batch])
    for r in batch:
        u = r["url"]
        old = checks.get(u) or {}
        code = answers.get(u)
        failures = 0 if code else old.get("failures", 0) + 1
        checks[u] = {"day": str(day), "operation_id": r["mission"]["operation_id"], "owner": r.get("owner"), "before": old.get("http", r["diagnosis"]["http_status"]),
                     "http": code, "state": "unknown" if not code else "reachable" if code == 200 else "blocked",
                     "scope": "HTTP only", "failures": failures,
                     "next": str(day + timedelta(days=min(14, 2 ** min(failures, 4)) if failures else 7))}
    store.write_json(path, checks)
    return {"checked": len(batch), "unknown": sum(not answers.get(r["url"]) for r in batch)}

def batch_preview(cfg, day):
    """Use the fixer's saved inputs, without WordPress, network calls or mutation."""
    from .modules import Ctx, fixer
    ctx = Ctx(cfg=cfg, day=day, drafter=None, deliver=False)
    plans = {}
    for site in cfg.sites:
        enabled = [k for k in cfg.fixes_for(site) if k in ("internal_links", "meta_trim")]
        rows = plans[site.domain] = []
        if not site.wordpress or not enabled:
            continue
        for job in fixer.plan(ctx, site, enabled):
            if job["fix"] == "meta_trim":
                before = job["served"].get("meta_description") or ""
                after = fixer.trim_description(before)
                if after:
                    rows.append({"url": job["url"], "change": before + " → " + after})
            else:
                rows.append({"url": job["target"], "change": "Link from a matching published paragraph using " +
                             " / ".join(job["anchors"]), "sources": job["sources"]})
    return {"plans": plans, "policy": store.read_json(store.path("control/growth.json"), {})}


def detail(site, day):
    domain = site.domain
    raw = store.read_json(store.data("impact", f"{domain}.json"), {}) or {}
    raw = raw if isinstance(raw, dict) else {}
    return {"movement": movement(domain, day), "recovery": cohort(site, day), "works": raw.get("works"),
            "impact_date": raw.get("updated")}

def movement(domain, day):
    """Count observed transitions, not differences between changing sitemap denominators."""
    from .modules.impact import inspection_log
    start = str(day - timedelta(days=27))
    changes = []
    compared = 0
    for url, history in inspection_log(domain, write=False).items():
        if not history or history[-1][1] < start or history[-1][1] > str(day):
            continue
        prior_start = str(day - timedelta(days=55))
        # History compresses identical verdicts. Require a recorded endpoint in the prior window.
        previous = [r for r in history if any(prior_start <= t < start for t in r[:2])]
        if not previous:
            continue
        before, after = previous[-1][2], history[-1][2]
        if "other" in (before, after):
            continue
        compared += 1
        if (before == "indexed") != (after == "indexed"):
            changes.append({"url":url,"before":before,"after":after,"inspected":history[-1][1]})
    return {"compared":compared, "changes":changes,
            "gains":sum(x["after"]=="indexed" for x in changes) if compared else None,
            "losses":sum(x["before"]=="indexed" for x in changes) if compared else None}

def stamp(domain, rows):
    """Persist actor and workflow at the save, never infer from a timestamp."""
    for r in rows:
        if r.get("result") not in {"live", "saved", "unverified", "failed", "reverted"}:
            continue
        r["intervention_id"] = fingerprint([domain, r.get("date"), r.get("url"), r.get("fix"),
                                           r.get("post_id"), r.get("target"), r.get("backup")])[:32]
        r["actor"] = "fixer"
        if os.getenv("GITHUB_RUN_ID"):
            r["workflow_run"] = os.environ["GITHUB_RUN_ID"]


def receipts(domains):
    """Only explicit run and intervention joins. Report mixed batches as separate counts."""
    out = {}
    for domain in domains:
        fixes = store.read_json(store.data("fixes", domain+".json"), []) or []
        impact = store.read_json(store.data("impact", domain+".json"), {}) or {}
        measured = {m["intervention_id"] for m in (impact.get("changes") or []) if isinstance(m,dict)
                    and m.get("intervention_id") and m.get("status") == "measured"} if isinstance(impact,dict) else set()
        for r in fixes:
            if not isinstance(r,dict) or not r.get("workflow_run") or not r.get("intervention_id"):
                continue
            batch = out.setdefault(str(r["workflow_run"]), {})
            key = {"live":"verified", "saved":"saved", "unverified":"saved", "failed":"failed",
                   "reverted":"rolled_back"}.get(r.get("result"),"unknown")
            batch[key] = batch.get(key,0)+1
            if r["intervention_id"] in measured:
                batch["measured"] = batch.get("measured",0)+1
    return dict(sorted(out.items(),reverse=True)[:100])
