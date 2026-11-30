"""Build the static dashboard: dist/index.html, app.css, app.js and one data.json.

The build only reads files the engine already wrote (data/, reports/, master/, sites.yaml); it
never crawls or calls an API. Every input is optional, so a first run renders empty states that say
which command fills them. Pages ask search engines not to index them (_headers + robots.txt).

    python -m aeo site                         # -> dist/
    python -m aeo site --mirror build public   # extra copies for static hosts
"""
from __future__ import annotations

import csv
import json
import math
import re
import shutil
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import store
from .config import host_of

ASSETS = Path(__file__).parent / "dashboard"
ASSET_FILES = ("index.html", "app.css", "app.js")
HEAVY = {"links", "intro", "faq_pairs", "meta_description"}
ALERT_TYPES = ("LOST NAME", "LOST CITE", "TAKEOVER", "WIN", "NEW SOURCE")
AI_SOURCE = re.compile(r"(chatgpt|openai|perplexity|claude\.ai|anthropic|gemini|bard|copilot|you\.com|phind|mistral|grok|deepseek|meta\.ai)", re.I)
HEADERS = "/*\n  X-Robots-Tag: noindex, nofollow\n  Referrer-Policy: no-referrer\n  X-Content-Type-Options: nosniff\n"
ROBOTS = "User-agent: *\nDisallow: /\n"


# ---------------- small readers (all tolerant of missing or broken files) ----------------

def _json(p: Path, default=None):
    return store.read_json(p, default)


def _yaml(p: Path) -> dict:
    try:
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except (FileNotFoundError, yaml.YAMLError, UnicodeDecodeError):
        return {}


def _csv(p: Path) -> list[dict]:
    try:
        with p.open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except (FileNotFoundError, UnicodeDecodeError, csv.Error):
        return []


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 3) if d else None


# ---------------- config ----------------

def _config():
    """(sites, repository, owner, timezone, engines). Falls back to the domains found in data/."""
    try:
        from .config import load
        cfg = load(store.path("sites.yaml"))
        sites = [{"domain": s.domain, "name": s.name, "topics": list(s.topics)} for s in cfg.sites]
        engines = [{"name": e.name, "provider": e.provider, "model": e.model, "live": e.available} for e in cfg.engines]
        return sites, cfg.repository, cfg.owner, cfg.timezone, engines
    except Exception:
        found = set()
        for kind in ("audit", "crawl", "alerts", "answers", "opportunities", "targets"):
            d = store.data(kind)
            if d.exists():
                for p in d.iterdir():
                    name = p.stem if p.is_file() else p.name
                    if "." in name:
                        found.add(name)
        return [{"domain": d, "name": d, "topics": []} for d in sorted(found)], "", "owner", "UTC", []


def _gh(repo: str, rel: str) -> str:
    return f"https://github.com/{repo}/blob/main/{rel}" if repo else ""


# ---------------- per-source summaries ----------------

def _pages(domain: str) -> list[dict]:
    rows = _json(store.data("audit", f"{domain}.json"), {}) or {}
    out = []
    for row in rows.values() if isinstance(rows, dict) else []:
        if not isinstance(row, dict) or not row.get("url"):
            continue
        clean = {k: v for k, v in row.items() if k not in HEAVY}
        clean["site"] = domain
        clean["issues"] = [i for i in row.get("issues", []) if isinstance(i, dict)]
        out.append(clean)
    out.sort(key=lambda r: (-_num(r.get("demand")), r.get("url", "")))
    return out


def _crawler(domain: str) -> dict:
    base = _json(store.data("crawl", f"{domain}.json"), None)
    if not isinstance(base, dict):
        return {}
    rows = base.get("rows") or _json(store.data("crawl", f"{domain}-rows.json"), {}) or {}
    if not isinstance(rows, dict):
        rows = {}
    urls, shells, errors, uas = set(), Counter(), Counter(), Counter()
    for key, r in rows.items():
        url, _, ua = key.rpartition("|")
        urls.add(url)
        uas[ua] += 1
        if r.get("shell"):
            shells[ua] += 1
        if r.get("status") != 200:
            errors[ua] += 1
    sitemap = set(base.get("sitemap_urls", []) or [])
    llms = set(base.get("llms_urls", []) or [])
    matrix = {}
    try:
        from .discover import parse_robots
        from .http import ROBOTS_TOKENS
        robots = parse_robots(base.get("robots_text", "") or "")
        matrix = {t: robots.allowed(t, "/") for t in ROBOTS_TOKENS}
    except Exception:
        pass
    return {
        "updated": base.get("updated", ""), "created": base.get("created", ""),
        "pages": len(urls), "fetches": len(rows), "user_agents": dict(uas),
        "blocked_ai": base.get("blocked_ai", []) or [], "robots_status": base.get("robots_status", 0),
        "robots": matrix, "llms_status": base.get("llms_status", 0), "llms_urls": len(llms),
        "sitemap_urls": len(sitemap), "llms_coverage": _rate(len(sitemap & llms), len(sitemap)),
        "shells": dict(shells), "errors": dict(errors), "llms_dead": len(base.get("llms_dead", []) or []),
    }


def _answers(domain: str, today: date) -> dict:
    rows = []
    for back in range(28):
        d = today - timedelta(days=back)
        for a in store.read_jsonl(store.data("answers", domain, f"{d}.jsonl")):
            a["_day"] = str(d)
            rows.append(a)
    if not rows:
        return {}
    since7 = str(today - timedelta(days=6))
    engines: dict[str, dict] = defaultdict(lambda: {"d7": Counter(), "d28": Counter()})
    domains7, domains28 = Counter(), Counter()
    latest: dict[tuple[str, str], dict] = {}
    questions: dict[str, dict] = {}
    for a in rows:
        eng = a.get("engine", "?")
        ok = not a.get("error")
        for win in ("d28",) + (("d7",) if a["_day"] >= since7 else ()):
            c = engines[eng][win]
            c["answers"] += 1 if ok else 0
            c["errors"] += 0 if ok else 1
            c["named"] += 1 if ok and a.get("named") else 0
            c["cited"] += 1 if ok and a.get("cited") else 0
        if ok:
            hosts = {host_of(c.get("url", "")) for c in a.get("citations", []) or [] if c.get("url")}
            for h in hosts:
                domains28[h] += 1
                if a["_day"] >= since7:
                    domains7[h] += 1
        qid = a.get("qid") or a.get("question", "")
        questions.setdefault(qid, {"qid": qid, "question": a.get("question", ""), "monitor": a.get("monitor", "")})
        key = (qid, eng)
        if key not in latest or a.get("created", "") > latest[key].get("created", ""):
            latest[key] = a
    eng_out = {}
    for eng, wins in engines.items():
        eng_out[eng] = {}
        for win, c in wins.items():
            eng_out[eng][win] = {"answers": c["answers"], "errors": c["errors"], "named": c["named"], "cited": c["cited"],
                                 "named_rate": _rate(c["named"], c["answers"]), "cited_rate": _rate(c["cited"], c["answers"])}
    matrix = []
    for qid, q in questions.items():
        cells = {}
        for (k, eng), a in latest.items():
            if k != qid:
                continue
            cells[eng] = {
                "date": a.get("_day", ""), "named": bool(a.get("named")), "cited": bool(a.get("cited")),
                "error": (a.get("error") or "")[:120], "model": a.get("model", ""),
                "snippet": re.sub(r"\s+", " ", a.get("text", "") or "")[:300],
                "citations": [c.get("url", "") for c in (a.get("citations") or [])[:6] if c.get("url")],
            }
        matrix.append({**q, "cells": cells})
    matrix.sort(key=lambda q: ({"brand": 0, "category": 1}.get(q["monitor"], 2), q["question"]))
    return {"engines": eng_out, "matrix": matrix,
            "top_domains": [{"domain": d, "count": n, "count7": domains7.get(d, 0)} for d, n in domains28.most_common(15)]}


def _alerts(domain: str, today: date) -> list[dict]:
    since = str(today - timedelta(days=27))
    out = []
    for r in store.read_jsonl(store.data("alerts", f"{domain}.jsonl")):
        if str(r.get("date", "")) >= since:
            out.append({k: r.get(k, "") for k in ("date", "type", "engine", "question", "detail", "fix", "status", "competitor", "domain")} | {"site": domain})
    out.sort(key=lambda r: r["date"], reverse=True)
    return out


def _search(domain: str, today: date) -> dict:
    folder = store.data("search", domain)
    meta = _json(folder / "meta.json", {}) or {}
    daily = [(r.get("date", ""), _num(r.get("clicks")), _num(r.get("impressions"))) for r in _csv(folder / "gsc_daily.csv") if r.get("date")]
    daily.sort()
    daily = daily[-90:]
    referrals, by_source, landing = None, Counter(), Counter()
    ai = _csv(folder / "ai_referrals.csv")
    if ai:
        since = str(today - timedelta(days=28))
        referrals = 0
        for r in ai:
            if r.get("date", "") >= since:
                s = int(_num(r.get("sessions")))
                referrals += s
                by_source[r.get("source", "")] += s
                landing[r.get("landing", "")] += s
        window = "28 days (GA4)"
    else:
        src = _csv(folder / "ga4_sources.csv")
        if src:
            referrals = 0
            for r in src:
                if AI_SOURCE.search(r.get("source", "")):
                    s = int(_num(r.get("sessions")))
                    referrals += s
                    by_source[r.get("source", "")] += s
        window = "GA4 window"
    gsc = meta.get("gsc", {}) if isinstance(meta, dict) else {}
    return {
        "trend": [[d, c] for d, c, _ in daily],
        "clicks_28": int(sum(c for _, c, _ in daily[-28:])), "impressions_28": int(sum(i for _, _, i in daily[-28:])),
        "ai_referrals": referrals, "ai_window": window if referrals is not None else "",
        "ai_sources": [{"source": s, "sessions": n} for s, n in by_source.most_common(6)],
        "ai_landing": [{"page": p, "sessions": n} for p, n in landing.most_common(5)],
        "source": {k: (v.get("source", "") if isinstance(v, dict) else "") for k, v in (meta.items() if isinstance(meta, dict) else [])},
        "gsc_window": f"{gsc.get('start', '')} to {gsc.get('end', '')}".strip(" to") if isinstance(gsc, dict) else "",
    }


def _reports(repo: str, limit: int = 14) -> list[dict]:
    root = store.path("reports")
    if not root.exists():
        return []
    dates = sorted((p for p in root.iterdir() if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name)), reverse=True)[:limit]
    out = []
    for d in dates:
        files = sorted(p.name for p in d.iterdir() if p.is_file() and p.suffix in (".md", ".csv", ".json"))
        out.append({"date": d.name, "files": [{"name": f, "url": _gh(repo, f"reports/{d.name}/{f}")} for f in files]})
    return out


def _impact(points, demand) -> float:
    return round(_num(points) * (1 + math.log1p(max(_num(demand), 0))), 2)


# ---------------- build ----------------

def collect(today: date | None = None) -> dict:
    sites, repo, owner, tz, engines = _config()
    today = today or store.today(tz)
    since7 = str(today - timedelta(days=6))
    all_pages, all_alerts, opportunities, monetize_items, targets = [], [], [], [], []
    answers, comparison, entity, monetize = {}, {}, {}, {}
    gsc, indexation, plans, impact, bing, triage = {}, {}, {}, {}, {}, {}
    gsc_items, index_pages, impact_rows = [], [], []
    site_rows = []
    actions = [a for a in (_json(store.data("actions.json"), []) or []) if isinstance(a, dict)]
    open_actions = [a for a in actions if a.get("status") != "done"]
    recent_done = [a for a in actions if a.get("status") == "done" and str(a.get("done", "")) >= str(today - timedelta(days=14))]

    for s in sites:
        d = s["domain"]
        pages = _pages(d)
        all_pages += pages
        crawler = _crawler(d)
        ans = _answers(d, today)
        if ans:
            answers[d] = ans
        alerts = _alerts(d, today)
        all_alerts += alerts
        search = _search(d, today)

        opp = _json(store.data("opportunities", f"{d}.json"), {}) or {}
        for it in opp.get("items", []) if isinstance(opp, dict) else []:
            if isinstance(it, dict):
                opportunities.append({**it, "site": d})
        mon = _json(store.data("monetize", f"{d}.json"), {}) or {}
        if isinstance(mon, dict) and mon:
            monetize[d] = {"updated": mon.get("updated", ""), "summary": mon.get("summary", {})}
            monetize_items += [{**it, "site": d} for it in mon.get("items", []) if isinstance(it, dict)]
        tg = _json(store.data("targets", f"{d}.json"), {}) or {}
        if isinstance(tg, dict):
            targets += [{**r, "site": d} for r in tg.get("rows", []) if isinstance(r, dict)]
        cmp_ = _json(store.data("comparison", f"{d}.json"), {}) or {}
        if isinstance(cmp_, dict) and cmp_.get("competitors"):
            comparison[d] = {"updated": cmp_.get("updated", ""), "competitors": cmp_.get("competitors", [])}
        ent = _json(store.data("entity", f"{d}.json"), {}) or {}
        if isinstance(ent, dict) and ent:
            entity[d] = {"updated": ent.get("updated", ""), "surfaces": ent.get("surfaces", 0), "conflicts": ent.get("conflicts", [])}
        reg = _yaml(store.data("panel", f"{d}.yaml"))
        g = _json(store.data("gsc", f"{d}.json"), {}) or {}
        if isinstance(g, dict) and isinstance(g.get("items"), list):
            gsc[d] = {k: g.get(k) for k in ("updated", "mode", "window", "prior", "summary", "low_volume", "not_evaluated")}
            gsc_items += [{**it, "site": d} for it in g["items"][:150] if isinstance(it, dict)]
        ix = _json(store.data("indexation", f"{d}.json"), {}) or {}
        if isinstance(ix, dict) and ix.get("total"):
            indexation[d] = {k: ix.get(k) for k in ("updated", "inspected", "total", "indexed", "rate", "counts", "findings", "value_basis", "source")}
            index_pages += [{**pg, "site": d} for pg in (ix.get("pages") or []) if isinstance(pg, dict)]
        bx = _json(store.data("bing", f"{d}.json"), {}) or {}
        if isinstance(bx, dict) and bx.get("updated"):
            bing[d] = {k: bx.get(k) for k in ("updated", "in_index", "in_index_28d_ago", "sitemap_urls", "crawl_end", "crawled_per_day",
                                              "traffic", "errors_by_type", "findings", "source", "pulled", "submitted_7d", "submitted_total")}
        tx = _json(store.data("triage", f"{d}.json"), {}) or {}
        if isinstance(tx, dict) and tx.get("urls"):
            triage[d] = {"updated": tx.get("updated"), "urls": tx.get("urls"), "counts": tx.get("counts"), "risk": tx.get("risk"),
                         # the dashboard table is about URLs that earned clicks or impressions
                         "review": [r for r in (tx.get("review") or []) if isinstance(r, dict)
                                    and (r.get("clicks") or 0) + (r.get("impressions") or 0) > 0][:40]}
        pl = _json(store.data("plan", f"{d}.json"), {}) or {}
        if isinstance(pl, dict) and isinstance(pl.get("headline"), dict):
            plans[d] = {k: pl.get(k) for k in ("updated", "headline", "headline_value", "phases", "other")}
        im = _json(store.data("impact", f"{d}.json"), {}) or {}
        if isinstance(im, dict) and isinstance(im.get("changes"), list):
            impact[d] = {"updated": im.get("updated"), "by_type": im.get("by_type") or {}}
            impact_rows += [{**c, "site": d} for c in im["changes"][-150:] if isinstance(c, dict)]

        scored = [p for p in pages if isinstance(p.get("score"), (int, float))]
        demand_total = sum(_num(p.get("demand")) for p in scored)
        weighted = (sum(p["score"] * (_num(p.get("demand")) + 1) for p in scored) / (demand_total + len(scored))) if scored else None
        issue_counts = Counter(i.get("code", "") for p in pages for i in p.get("issues", []))
        e7 = Counter()
        for eng in (ans.get("engines", {}) if ans else {}).values():
            for k in ("answers", "named", "cited"):
                e7[k] += eng.get("d7", {}).get(k, 0)
        site_rows.append({
            **s,
            "master": _gh(repo, f"master/{d}.md"),
            "pages": len(pages),
            "score": round(sum(p["score"] for p in scored) / len(scored), 1) if scored else None,
            "score_weighted": round(weighted, 1) if weighted is not None else None,
            "kinds": dict(Counter(p.get("kind", "") for p in pages)),
            "top_issues": [{"code": c, "count": n} for c, n in issue_counts.most_common(6)],
            "crawler": crawler,
            "answers7": {"answers": e7["answers"], "named": e7["named"], "cited": e7["cited"],
                         "named_rate": _rate(e7["named"], e7["answers"]), "cited_rate": _rate(e7["cited"], e7["answers"])},
            "alerts7": dict(Counter(a["type"] for a in alerts if a["date"] >= since7)),
            "search": search,
            "index": {k: indexation[d][k] for k in ("indexed", "total", "rate")} if d in indexation else None,
            "plan_clicks": plans[d]["headline"].get("adjusted_monthly_clicks") if d in plans else None,
            "open_actions": sum(1 for a in open_actions if a.get("site") == d),
            "questions": len(reg.get("questions", []) or []),
            "proposals": [p for p in (reg.get("proposals", []) or [])[:1] if isinstance(p, dict) and str(p.get("status", "")).startswith("awaiting")],
        })

    queue = []
    for p in all_pages:
        for i in p.get("issues", []):
            queue.append({"site": p["site"], "url": p["url"], "title": p.get("title", ""), "code": i.get("code", ""),
                          "category": i.get("category", ""), "message": i.get("message", ""), "fix": i.get("fix", ""),
                          "owner": i.get("owner", ""), "auto": i.get("auto", ""), "points": i.get("points", 0),
                          "impact": _impact(i.get("points"), p.get("demand"))})
    queue.sort(key=lambda r: -r["impact"])

    scored = [s for s in site_rows if s["score"] is not None]
    tot = Counter()
    for s in site_rows:
        for k in ("answers", "named", "cited"):
            tot[k] += s["answers7"][k]
    referrals = [s["search"]["ai_referrals"] for s in site_rows if s["search"].get("ai_referrals") is not None]
    portfolio = {
        "sites": len(site_rows), "pages": len(all_pages),
        "score": round(sum(s["score"] * s["pages"] for s in scored) / max(sum(s["pages"] for s in scored), 1), 1) if scored else None,
        "answers7": tot["answers"], "named_rate7": _rate(tot["named"], tot["answers"]), "cited_rate7": _rate(tot["cited"], tot["answers"]),
        "open_actions": len(open_actions), "alerts7": sum(1 for a in all_alerts if a["date"] >= since7),
        "lost7": sum(1 for a in all_alerts if a["date"] >= since7 and a["type"] in ("LOST NAME", "LOST CITE")),
        "wins7": sum(1 for a in all_alerts if a["date"] >= since7 and a["type"] == "WIN"),
        "ai_referrals": sum(referrals) if referrals else None,
        "clicks_28": sum(s["search"]["clicks_28"] for s in site_rows),
        "issues": len(queue), "auto_fixable": sum(1 for q in queue if q["auto"]),
        "indexed": sum(v["indexed"] or 0 for v in indexation.values()) if indexation else None,
        "index_total": sum(v["total"] or 0 for v in indexation.values()) if indexation else None,
        "plan_clicks": round(sum(_num(v["headline"].get("adjusted_monthly_clicks")) for v in plans.values()), 1) if plans else None,
        "changes": len(impact_rows), "measured": sum(1 for c in impact_rows if c.get("status") == "measured"),
    }
    opportunities.sort(key=lambda r: -_num(r.get("impact")))
    monetize_items.sort(key=lambda r: -_num(r.get("impact")))
    targets.sort(key=lambda r: (str(r.get("priority", "P9")), -_num(r.get("score"))))
    runlog = store.read_jsonl(store.data("runlog.jsonl"))[-60:]
    return {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "today": str(today), "repository": repo, "owner": owner, "timezone": tz,
        "engines": engines, "last_run": _json(store.data("last-run.json"), None),
        "portfolio": portfolio, "sites": site_rows, "pages": all_pages,
        "actions": open_actions + recent_done, "queue": queue[:600], "alerts": all_alerts,
        "answers": answers, "opportunities": opportunities[:500], "monetize": monetize, "monetize_items": monetize_items[:400],
        "targets": targets[:400], "comparison": comparison, "entity": entity,
        "gsc": gsc, "gsc_items": sorted(gsc_items, key=lambda r: -_num(r.get("est_clicks")))[:400],
        "indexation": indexation, "index_pages": index_pages[:6000], "plans": plans,
        "plan_top": [r for r in ((_json(store.data("plan", "portfolio.json"), {}) or {}).get("top") or []) if isinstance(r, dict)][:30]
        if isinstance(_json(store.data("plan", "portfolio.json"), {}), dict) else [],
        "impact": impact, "impact_rows": impact_rows, "bing": bing, "triage": triage,
        "connections": _json(store.data("connections.json"), {}) or {},
        "reports": _reports(repo), "runlog": list(reversed(runlog)),
    }


def build(out: Path = Path("dist"), mirror: list[str] | tuple[str, ...] = (), today: date | None = None) -> Path:
    """Write the dashboard to `out` (and copies to each `mirror` directory). Returns `out`."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    payload = collect(today)
    for name in ASSET_FILES:
        shutil.copyfile(ASSETS / name, out / name)
    (out / "data.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str), encoding="utf-8")
    (out / "_headers").write_text(HEADERS, encoding="utf-8")
    (out / "robots.txt").write_text(ROBOTS, encoding="utf-8")
    for m in mirror:
        target = Path(m)
        if target.resolve() == out.resolve():
            continue
        target.mkdir(parents=True, exist_ok=True)
        for name in (*ASSET_FILES, "data.json", "_headers", "robots.txt"):
            shutil.copyfile(out / name, target / name)
    return out
