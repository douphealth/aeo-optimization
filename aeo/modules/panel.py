"""The tracking registry (questions each site is measured on) and the skill
AEO Question-Panel Refresh (weekly): propose up to six ADD / SWAP / REWORD changes from real buyer
language, with quota math, as a private owner DM. Nothing changes until the owner approves.

Buyer language comes from Search Console and Bing queries (what people actually type) and, when
present, phrases pasted into data/panel/<domain>-buyer-language.txt (sales calls, emails, comments).
Up to two recurring AI fan-out searches no page of the site answers (answer_intel.panel_candidates: the web searches
the engines' APIs ran for the discovery questions) are candidates too, after the buyer notes and before the search
queries, labelled as such. A panel question may carry an optional `country` (ISO 3166-1 alpha-2, set by hand): the
tracker passes it to engines whose web search takes a location (answers.country_of).
Approve with:  python -m aeo panel --approve 1,3 --site <domain>
"""
from __future__ import annotations

import re
from datetime import date, timedelta

import yaml

from .. import store
from ..config import Site
from ..score import key_terms
from ..searchdata import load as load_search
from . import Ctx, owner_dm

MAX_QUESTION_CHARS = 120
QUESTIONISH = re.compile(r"^(how|what|why|when|where|which|who|can|do|does|is|are|should|will|best|top|vs|difference|alternatives?)\b|\b(vs|versus|best|review|alternatives?|how to|cost|price|safe|worth)\b", re.I)


def registry_path(domain: str):
    return store.data("panel", f"{domain}.yaml")


def load_registry(site: Site) -> dict:
    p = registry_path(site.domain)
    if p.exists():
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return {}


def save_registry(site: Site, reg: dict) -> None:
    p = registry_path(site.domain)
    p.parent.mkdir(parents=True, exist_ok=True)
    head = ("# Tracking registry: the questions this site is measured on in AI answers.\n"
            "# Edit `questions` by hand or approve proposals with: python -m aeo panel --approve 1,2 --site " + site.domain + "\n"
            "# Every change to the question set is recorded under `changes` (a baseline break for alerts).\n")
    p.write_text(head + yaml.safe_dump(reg, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")


def _similar(a: str, b: str) -> float:
    ta, tb = set(key_terms(a)), set(key_terms(b))
    return len(ta & tb) / max(len(ta | tb), 1)


def candidate_queries(site: Site, limit: int = 60) -> list[dict]:
    """Search queries that read like buyer questions, by demand, deduplicated by intent."""
    sd = load_search(site.domain)
    agg: dict[str, dict] = {}
    for q in sd.queries + sd.bing_queries:
        text = q.get("query", "").strip().lower()
        if not text or len(text.split()) < 3 or any(b.lower() in text for b in site.brand_names):
            continue
        a = agg.setdefault(text, {"query": text, "impressions": 0.0, "clicks": 0.0, "page": q.get("page", "")})
        a["impressions"] += q["impressions"]
        a["clicks"] += q["clicks"]
    rows = sorted(agg.values(), key=lambda r: (-(bool(QUESTIONISH.search(r["query"]))), -r["impressions"]))
    out: list[dict] = []
    for r in rows:
        if any(_similar(r["query"], o["query"]) >= 0.6 for o in out):
            continue
        out.append(r)
        if len(out) >= limit:
            break
    return out


def as_question(q: str) -> str:
    """Keep the buyer's own words; only capitalise the first letter."""
    q = q.strip()
    return q[:1].upper() + q[1:]


def seed(site: Site, per_site: int, day: date) -> dict:
    """Create the registry: brand + category questions, then the top buyer queries."""
    topic = site.topics[0] if site.topics else site.name
    questions = []

    def add(text, monitor, source):
        if any(_similar(text, q["text"]) >= 0.6 for q in questions):
            return
        questions.append({"id": f"q{len(questions) + 1}", "text": text, "monitor": monitor, "added": str(day), "source": source})

    add(f"What is {site.name}?", "brand", "seed")
    add(f"Is {site.domain} a reliable source for {topic}?", "brand", "seed")
    for t in (site.topics or [topic])[:2]:
        add(f"What are the best websites for {t} advice?", "category", "seed")
    for q in site.questions:
        add(q, "buyer", "sites.yaml")
    for r in candidate_queries(site):
        if len(questions) >= per_site:
            break
        add(as_question(r["query"]), "buyer", f"search: {int(r['impressions'])} impressions")
    reg = {"site": site.domain, "created": str(day), "questions": questions,
           "changes": [{"date": str(day), "note": f"panel created with {len(questions)} questions (baseline starts)"}],
           "proposals": [], "run_notes": []}
    save_registry(site, reg)
    return reg


def ensure(site: Site, per_site: int, day: date) -> dict:
    reg = load_registry(site)
    if not reg.get("questions"):
        reg = seed(site, per_site, day)
    return reg


def baseline_breaks(reg: dict) -> list[str]:
    return [c["date"] for c in reg.get("changes", []) if c.get("date")]


# ---------------- weekly refresh ----------------

def _key(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def usable(candidates: list[dict], active: list[dict]) -> list[dict]:
    """Candidates that can become panel questions: at most MAX_QUESTION_CHARS characters, not a duplicate of another
    candidate or of an active question (same words, case and punctuation ignored)."""
    seen = {_key(q.get("text", "")) for q in active}
    out = []
    for c in candidates:
        k = _key(c["query"])
        if not k or k in seen or len(as_question(c["query"])) > MAX_QUESTION_CHARS:
            continue
        seen.add(k)
        out.append(c)
    return out


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    reg = ensure(site, ctx.cfg.questions_per_site, day)
    no_ai = bool(getattr(ctx.cfg, "ai_off", False))
    if not no_ai and not ctx.cfg.live_engines:      # nothing measures the panel: changing it would only move a baseline that does not exist
        note = "no answer engines configured: no question is measured, so the panel is left as it is"
        reg.setdefault("run_notes", []).insert(0, f"{day}: {note}")
        reg["run_notes"] = reg["run_notes"][:50]
        save_registry(site, reg)
        store.log_run("panel", site.domain, note, day)
        return {"proposals": 0, "skipped": note}
    active = reg.get("questions", [])
    # no AI provider (owner decision): no engine asks the panel, so its questions cost nothing; they are the site's
    # buyer language for the keyless Reddit research and the demand briefs, and proposals come from Search Console
    engines = 0 if no_ai else max(len(ctx.cfg.live_engines), 1)
    # quota: the tracker's daily budget is shared across sites
    share = ctx.cfg.daily_answer_budget / max(len(ctx.cfg.sites), 1)
    per_day_now = min(len(active) * engines, share)
    month_end = (day.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    days_left = (month_end - day).days + 1
    from .answers import load_answers      # here: answers imports this module
    # engine calls this month (an error was a call too); a copy reused from another call cost none
    used = len(load_answers(site.domain, day.replace(day=1), day, fresh_only=True))
    quota = int(share * month_end.day)

    # evidence: last 7 days of fresh answers (two copies of one answer are not two observations)
    recent = load_answers(site.domain, day - timedelta(days=6), day, fresh_only=True)
    by_q: dict[str, list[dict]] = {}
    for a in recent:
        by_q.setdefault(a["qid"], []).append(a)

    buyer_phrases = []
    extra = store.data("panel", f"{site.domain}-buyer-language.txt")
    if extra.exists():
        buyer_phrases = [l.strip() for l in extra.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
    from .answer_intel import panel_candidates      # here: answer_intel reads this module's registry
    candidates = [{"query": p, "impressions": 0, "source": "buyer notes"} for p in buyer_phrases] + \
                 panel_candidates(site) + \
                 [{**c, "source": f"search {int(c['impressions'])} impr."} for c in candidate_queries(site)]
    candidates = usable([c for c in candidates if not any(_similar(c["query"], q["text"]) >= 0.5 for q in active)], active)

    # weak questions: generic (no source cited from any brand) or saturated (one domain everywhere)
    weak = []
    for q in active:
        if q["monitor"] != "buyer":
            continue
        answers = by_q.get(q["id"], [])
        if len(answers) < 2:
            continue
        domains = [{c["url"].split("/")[2] for c in a.get("citations", []) if "//" in c["url"]} for a in answers]
        if all(not d for d in domains):
            weak.append((q, "no engine cites any source: too generic"))
        elif len(set.union(*domains)) <= 2:
            weak.append((q, f"saturated: only {', '.join(sorted(set.union(*domains)))} cited"))

    proposals = []
    for (q, why), cand in zip(weak, candidates):
        proposals.append({"kind": "SWAP", "old": q["text"], "old_id": q["id"], "new": as_question(cand["query"]), "monitor": "buyer",
                          "from": cand["query"], "source": cand["source"], "why": why, "cost": 0})
    used_c = {p["from"] for p in proposals}
    for cand in candidates:
        if len(proposals) >= 6:
            break
        if cand["query"] in used_c:
            continue
        projected = used + per_day_now * days_left + engines * days_left * (sum(1 for p in proposals if p["kind"] == "ADD") + 1)
        if projected > quota:
            break
        proposals.append({"kind": "ADD", "new": as_question(cand["query"]), "monitor": "buyer", "from": cand["query"],
                          "source": cand["source"], "why": "buyer language not covered by the panel", "cost": engines})
    if not proposals:
        reg.setdefault("run_notes", []).insert(0, f"{day}: no meaningful buyer language beyond the active panel; no proposal")
        save_registry(site, reg)
        store.log_run("panel", site.domain, "no proposals", day)
        return {"proposals": 0}

    adds = sum(p["cost"] for p in proposals)
    projected = int(used + per_day_now * days_left + adds * days_left)
    block = {"date": str(day), "status": f"awaiting {ctx.owner}", "quota": {"used": used, "per_day": round(per_day_now, 1),
             "days_left": days_left, "added_per_day": adds, "projected": projected, "quota": quota},
             "items": [{"n": i, **p} for i, p in enumerate(proposals, 1)]}
    reg.setdefault("proposals", []).insert(0, block)
    save_registry(site, reg)
    lines = ['Reply "approve 1,3", "approve all" or "skip". Nothing changes until you do.',
             f"Panel refresh — {store.fmt_short(day)} · {len(proposals)} proposals · "
             + ("buyer questions from Search Console for Reddit research and demand briefs (AI answers not used: owner decision)"
                if no_ai else f"quota after: {projected}/{quota}")]
    for i, p in enumerate(proposals, 1):
        quote = " ".join(p["from"].split()[:6])
        old = f'"{p["old"]}" → ' if p.get("old") else ""
        lines.append(f'{i}. {p["kind"]} · {old}"{p["new"]}" · {p["monitor"]} · from: "{quote}" ({p["source"]}) · +{p["cost"]}/day')
    lines.append(f"Details → {ctx.link(f'data/panel/{site.domain}.yaml')}")
    dm = owner_dm(ctx, "panel", site, lines, limit=10)
    return {"proposals": len(proposals), "dm": dm}


def approve(site: Site, picks: str, day: date) -> list[str]:
    """Apply the newest proposal block: picks = "1,3" | "all" | "skip"."""
    reg = load_registry(site)
    blocks = reg.get("proposals", [])
    if not blocks:
        return ["no proposal to approve"]
    block = blocks[0]
    if picks.strip().lower() == "skip":
        block["status"] = f"skipped {day}"
        save_registry(site, reg)
        return ["skipped"]
    chosen = [it for it in block["items"] if picks.strip().lower() == "all" or str(it["n"]) in {x.strip() for x in picks.split(",")}]
    done = []
    qs = reg.setdefault("questions", [])
    next_id = max([int(q["id"][1:]) for q in qs if q["id"][1:].isdigit()] or [0]) + 1
    for it in chosen:
        if it["kind"] in ("SWAP", "REWORD"):
            qs[:] = [q for q in qs if q["id"] != it.get("old_id")]
        qs.append({"id": f"q{next_id}", "text": it["new"], "monitor": it["monitor"], "added": str(day), "source": it["source"]})
        next_id += 1
        done.append(f"{it['kind']}: {it['new']}")
    block["status"] = f"approved {','.join(str(it['n']) for it in chosen)} on {day}"
    reg.setdefault("changes", []).insert(0, {"date": str(day), "note": "; ".join(done)})
    save_registry(site, reg)
    return done
