"""The AI-answer tracker: ask each site's panel questions to every configured answer engine, within
the daily budget, and store answers with their citations in data/answers/<domain>/<date>.jsonl.

Rotation: every question x engine pair that has never been asked goes first, then the pairs asked
longest ago, so a panel bigger than the budget is still covered every few days.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from .. import store
from ..config import Config, Site, host_of
from ..engines import ask
from ..http import pmap
from . import Ctx
from .panel import ensure


def brand_pattern(site: Site) -> re.Pattern:
    variants = set()
    for name in site.brand_names + site.owned_domains:
        n = name.strip()
        if not n:
            continue
        variants.add(re.escape(n).replace(r"\ ", r"[\s\-]?"))
        if " " in n:
            variants.add(re.escape(n.replace(" ", "")))
    return re.compile(r"(?<![\w.])(" + "|".join(sorted(variants, key=len, reverse=True)) + r")(?![\w])", re.I)


def named(text: str, site: Site) -> bool:
    if not text:
        return False
    for ex in site.brand_exclusions:
        text = re.sub(re.escape(ex), " ", text, flags=re.I)
    return bool(brand_pattern(site).search(text))


def cited(answer: dict, site: Site) -> bool:
    return any(site.owns(c["url"]) for c in answer.get("citations", []))


def cited_urls(answer: dict, site: Site) -> list[str]:
    return [c["url"] for c in answer.get("citations", []) if site.owns(c["url"])]


def competitors_in(answer: dict, competitors: list[str]) -> list[str]:
    """Competitor names in the answer text, or competitor domains among its citations."""
    text = answer.get("text", "").lower()
    hosts = {host_of(c["url"]) for c in answer.get("citations", [])}
    out = []
    for comp in competitors:
        c = comp.lower()
        if "." in c and (c in hosts or any(h.endswith("." + c) for h in hosts)):
            out.append(comp)
        elif "." not in c and re.search(rf"\b{re.escape(c)}\b", text):
            out.append(comp)
    return out


def load_answers(domain: str, start: date, end: date) -> list[dict]:
    rows = []
    d = start
    while d <= end:
        rows += store.read_jsonl(store.data("answers", domain, f"{d}.jsonl"))
        d += timedelta(days=1)
    return rows


def plan(cfg: Config, site: Site, reg: dict, day: date, budget: int) -> list[tuple[dict, object]]:
    engines = cfg.live_engines
    if not engines or budget <= 0:
        return []
    history = load_answers(site.domain, day - timedelta(days=21), day)
    last: dict[tuple[str, str], str] = {}
    for a in history:
        if not a.get("error"):
            key = (a["qid"], a["engine"])
            last[key] = max(last.get(key, ""), a["created"])
    asked_today = {(a["qid"], a["engine"]) for a in history if a["created"][:10] == str(day)}
    pairs = [(q, e) for q in reg.get("questions", []) for e in engines if (q["id"], e.name) not in asked_today]
    # never asked first, then oldest; brand questions break ties (they drive escalations)
    pairs.sort(key=lambda qe: (last.get((qe[0]["id"], qe[1].name), ""), qe[0]["monitor"] != "brand"))
    return pairs[:budget]


def run(ctx: Ctx, sites: list[Site]) -> dict:
    """Collect today's answers for `sites`, sharing the daily budget across them."""
    cfg, day = ctx.cfg, ctx.day
    if not cfg.live_engines:
        ctx.log("answers: no answer-engine API key set (OPENAI_API_KEY, PERPLEXITY_API_KEY, GEMINI_API_KEY, ANTHROPIC_API_KEY); skipped")
        return {"collected": 0, "engines": []}
    spent_today = sum(1 for s in cfg.sites for a in store.read_jsonl(store.data("answers", s.domain, f"{day}.jsonl")))
    remaining = max(cfg.daily_answer_budget - spent_today, 0)
    share = remaining // max(len(sites), 1)
    total = 0
    summary = {}
    for i, site in enumerate(sites):
        reg = ensure(site, cfg.questions_per_site, day)
        jobs = plan(cfg, site, reg, day, share + (remaining - share * len(sites) if i == 0 else 0))
        if not jobs:
            continue
        ctx.log(f"[{site.domain}] asking {len(jobs)} question x engine pairs")
        results = pmap(lambda qe: ask(qe[1], qe[0]["text"], site.domain, qe[0]["id"], qe[0]["monitor"]), jobs, workers=6)
        rows = []
        for a in results:
            d = a.to_dict()
            d["named"] = named(a.text, site)
            d["cited"] = cited(d, site)
            d["text"] = d["text"][:3000]          # keep the repository small
            d["sources"] = d["sources"][:12]
            rows.append(d)
        store.append_jsonl(store.data("answers", site.domain, f"{day}.jsonl"), rows)
        ok = [r for r in rows if not r["error"]]
        errs = sorted({f"{r['engine']}: {r['error'][:80]}" for r in rows if r["error"]})
        for e in errs[:4]:
            ctx.log(f"[{site.domain}]   error {e}")
        summary[site.domain] = {"asked": len(rows), "ok": len(ok), "named": sum(r["named"] for r in ok), "cited": sum(r["cited"] for r in ok)}
        total += len(rows)
    prune(sites, day)
    return {"collected": total, "engines": [e.name for e in cfg.live_engines], "sites": summary}


KEEP_DAYS = 100


def prune(sites: list[Site], day: date) -> None:
    """Answers older than KEEP_DAYS are deleted (the longest window any skill reads is 92 days)."""
    cutoff = str(day - timedelta(days=KEEP_DAYS))
    for site in sites:
        folder = store.data("answers", site.domain)
        for f in folder.glob("*.jsonl") if folder.exists() else []:
            if f.stem < cutoff:
                f.unlink()
