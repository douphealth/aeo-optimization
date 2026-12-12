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


def project(payload, cfg):
    sites = {s.domain: s for s in cfg.sites} if cfg else {}
    ordered = sorted((a for a in payload["actions"] if a.get("status") != "done"), key=priority.sort_key)
    for i, a in enumerate(ordered):
        a["rank"] = i
        if priority.critical(a):
            a["critical"] = True
    payload["revision"] = revision()
    payload["portfolio_paused"] = store.path("control", "portfolio-pause.json").exists()
    payload["missions"] = [execution.mission(a, sites.get(a.get("site"))) for a in ordered
                           if priority.doable(a) or a.get("held") or a.get("depends_on")]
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
    doc = store.read_json(store.data("recovery", f"{domain}.json"), {}) or {}
    if not doc or doc.get("updated", "") < (idx.get("updated") or ""):
        doc = recovery.build(site, day, idx, persist=False)
    if not doc:
        return None
    checks = store.read_json(checks_path(domain), {}) or {}
    for r in doc["rows"]:
        url, diag, p = r["url"], r["diagnosis"], r.get("proposal") or {}
        check = checks.get(url) or {}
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
        checks[u] = {"day": str(day), "before": old.get("http", r["diagnosis"]["http_status"]),
                     "http": code, "state": "unknown" if not code else "verified" if code == 200 else "blocked",
                     "scope": "HTTP only", "failures": failures,
                     "next": str(day + timedelta(days=min(14, 2 ** min(failures, 4)) if failures else 7))}
    store.write_json(path, checks)
    return {"checked": len(batch), "unknown": len(batch) - len(answers)}

def detail(site, day):
    domain = site.domain
    raw = store.read_json(store.data("impact", f"{domain}.json"), {}) or {}
    raw = raw if isinstance(raw, dict) else {}
    return {"recovery": cohort(site, day), "works": raw.get("works"),
            "impact_date": raw.get("updated"), "policy": store.read_json(store.path("control/growth.json"), {})}
