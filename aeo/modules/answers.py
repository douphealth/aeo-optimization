"""The AI-answer tracker: ask each site's panel questions to every configured answer engine, within
the daily budget, and store answers with their citations in data/answers/<domain>/<date>.jsonl.

Rotation: every question x engine pair that has never been asked goes first, then the pairs asked
longest ago, so a panel bigger than the budget is still covered every few days.

Provider health and cost control (sites.yaml `answers:`; defaults in DEFAULTS):
  - Without any engine key the run is a no-op: one log line, no request, no file written.
  - Once a day per engine a free probe checks the key and the model (engines.probe; Perplexity's checks the key
    only); results and the circuit breaker live in data/answers/health.json. An engine whose breaker is open is
    skipped, and one whose probe today found a bad key or a missing model gets no half-open trial that day.
  - daily_budget caps engine calls per day across all sites and engines. The count is persisted in
    data/answers/usage.json (and recounted from the day's answer files), so a rerun never exceeds it;
    max_per_run caps one run. The budget is shared round-robin across sites; when it runs out the run reports
    stopped=true and the pairs left unasked (budget.waiting).
  - max_concurrency calls run at once in all, per_engine_concurrency per engine (1 while half-open).
  - An identical question (normalized text) to the same engine and model is asked once per day; another site or
    question asking it the same day gets a copy marked cached=true with the original `fetched` time. A copy costs
    no call. Cached rows are never fresh observations: every reader counts answers, names, citations and spent
    calls from fresh() (or load_answers(..., fresh_only=True)) and may show copies only apart.

Each stored answer is an API observation (engines.OBSERVATION), never a reading of the consumer apps or Google AI
Overviews. Besides `named` and `cited` (kept for every older reader) a row carries what aeo/answer_text.py reads from
it: mentioned, cited_urls, recommended (+ recommended_by), position {rank, of, citation, citations} and put_forward,
plus the engine's own web searches (`searches`, None when the API does not report them) and, for a question with a
`country` (ISO 3166-1 alpha-2, optional in the panel), the country and whether the engine applied or ignored it.
A question with a country is its own call: the same words without one (or with another) are not a copy of it.
"""
from __future__ import annotations

import math
import re
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from .. import store
from .. import answer_text
from ..config import Config, Site, host_of
from ..engines import COUNTRY, OBSERVATION, PROBED, Health, ask, probe
from . import Ctx
from .panel import ensure

HEALTH = ("answers", "health.json")
USAGE = ("answers", "usage.json")
USAGE_DAYS = 14
# key: (default, minimum, whole number?)
DEFAULTS = {"max_per_run": (None, 0, True), "max_concurrency": (6, 1, True), "per_engine_concurrency": (2, 1, True),
            "breaker_failures": (3, 1, True), "breaker_cooldown_hours": (24, 0, False)}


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


def load_answers(domain: str, start: date, end: date, fresh_only: bool = False) -> list[dict]:
    """The stored answer rows for `domain` from `start` to `end` (inclusive). fresh_only: without the copies reused
    from an earlier call (see fresh()); anything that counts answers, citations or calls wants that."""
    rows = []
    d = start
    while d <= end:
        rows += store.read_jsonl(store.data("answers", domain, f"{d}.jsonl"))
        d += timedelta(days=1)
    return fresh(rows) if fresh_only else rows


def is_reused(row: dict) -> bool:
    """A copy of an answer an earlier call produced the same day (cached=true): it observes nothing new and cost
    no engine call."""
    return bool(row.get("cached"))


def fresh(rows: list[dict]) -> list[dict]:
    """Answers the engine produced for that row: copies reused from an earlier call (cached=true) are left out."""
    return [a for a in rows if not is_reused(a)]


def norm_question(text: str) -> str:
    """The question as the dedupe key sees it: case, spacing and closing punctuation do not matter."""
    return re.sub(r"\s+", " ", str(text or "")).strip().lower().rstrip("?!. ").strip(" \"'")


# ---------------- settings, budget, health ----------------

def settings(cfg) -> dict:
    """The tracker's limits from sites.yaml `answers:`; a value that is not a usable number stops the run."""
    raw = ((getattr(cfg, "raw", None) or {}).get("answers") or {})
    out = {}
    for key, (default, minimum, whole) in DEFAULTS.items():
        v = raw.get(key, default)
        if v is None and default is None:
            out[key] = None
            continue
        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= minimum \
            and (not whole or float(v).is_integer())
        if not ok:
            raise ValueError(f"sites.yaml answers.{key} must be a {'whole ' if whole else ''}number >= {minimum}, got {v!r}")
        out[key] = int(v) if whole else float(v)
    return out


class Budget:
    """Engine calls left today (daily cap across all sites and engines, minus what earlier runs spent) and in this
    run (per-run cap). take() is thread-safe; a refused take means the budget is spent."""

    def __init__(self, daily: int, spent: int, per_run: int | None = None):
        self.daily, self.spent_before, self.per_run = max(int(daily), 0), max(int(spent), 0), per_run
        self.used = 0
        self.refused = 0
        self._lock = threading.Lock()

    @property
    def remaining(self) -> int:
        left = max(self.daily - self.spent_before - self.used, 0)
        if self.per_run is not None:
            left = min(left, max(self.per_run - self.used, 0))
        return left

    def take(self) -> bool:
        with self._lock:
            if self.remaining <= 0:
                self.refused += 1
                return False
            self.used += 1
            return True

    @property
    def daily_left(self) -> int:
        return max(self.daily - self.spent_before - self.used, 0)

    def report(self, waiting: int = 0) -> dict:
        """`waiting`: question x engine pairs the planner left unasked because the budget ran out. stopped: the run
        ended with pairs unasked (or a take was refused)."""
        spent = self.spent_before + self.used
        return {"daily": self.daily, "spent": spent, "remaining": max(self.daily - spent, 0), "this_run": self.used,
                "per_run_cap": self.per_run, "stopped": self.refused > 0 or waiting > 0, "waiting": int(waiting)}

    def stop_note(self, waiting: int) -> str:
        """The log line for a run that left `waiting` pairs unasked: which cap stopped it and when they get asked."""
        if self.daily_left <= 0:
            return f"daily budget spent ({self.spent_before + self.used}/{self.daily}); {waiting} pairs wait for tomorrow"
        if self.per_run is not None and self.used >= self.per_run:
            return f"per-run cap reached ({self.per_run}); {waiting} pairs wait for the next run"
        return f"{waiting} pairs wait for the next run"


def spent_today(cfg, day: date) -> int:
    """Engine calls already made today: the larger of the usage ledger and today's own (non-cached) answer rows."""
    rows = sum(1 for s in cfg.sites for a in store.read_jsonl(store.data("answers", s.domain, f"{day}.jsonl"))
               if not is_reused(a))
    ledger = store.read_json(store.data(*USAGE), {}) or {}
    entry = ((ledger.get("days") or {}) if isinstance(ledger, dict) else {}).get(str(day)) or {}
    try:
        logged = int(entry.get("calls") or 0)
    except (TypeError, ValueError):
        logged = 0
    return max(rows, logged)


def _save_usage(day: date, daily: int, calls: int, by_engine: Counter, reused: int) -> None:
    ledger = store.read_json(store.data(*USAGE), {}) or {}
    days = dict(ledger.get("days") or {}) if isinstance(ledger, dict) else {}
    entry = dict(days.get(str(day)) or {})
    engines = Counter(entry.get("by_engine") or {})
    engines.update(by_engine)
    entry.update(calls=calls, by_engine=dict(sorted(engines.items())), reused=int(entry.get("reused") or 0) + reused)
    days[str(day)] = entry
    keep = sorted(days)[-USAGE_DAYS:]
    store.write_json(store.data(*USAGE), {"daily_budget": daily, "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                          "days": {d: days[d] for d in keep}})


def load_health(opts: dict | None = None) -> Health:
    opts = opts or {k: v[0] for k, v in DEFAULTS.items()}
    return Health(store.read_json(store.data(*HEALTH), {}) or {}, threshold=opts["breaker_failures"],
                  cooldown=timedelta(hours=opts["breaker_cooldown_hours"]))


def engine_note(name: str, health: Health | None = None) -> str:
    """Why an engine has no data: "breaker open: invalid key" (from `health`, else data/answers/health.json), or ""
    while its breaker is closed."""
    engines = health.engines if health is not None else         ((store.read_json(store.data(*HEALTH), {}) or {}).get("engines") or {})
    h = engines.get(name) or {}
    if h.get("state") in ("open", "half_open"):
        kind = (h.get("last_error") or {}).get("kind") or "failures"
        return f"breaker {h['state'].replace('_', '-')}: {kind.replace('_', ' ')}"
    return ""


# ---------------- planning ----------------

def plan(cfg: Config, site: Site, reg: dict, day: date, budget: int, engines=None) -> list[tuple[dict, object]]:
    engines = cfg.live_engines if engines is None else engines
    if not engines or budget <= 0:
        return []
    history = load_answers(site.domain, day - timedelta(days=21), day)
    last: dict[tuple[str, str], str] = {}
    for a in history:
        if not a.get("error"):
            key = (a["qid"], a["engine"])
            last[key] = max(last.get(key, ""), a["created"])
    # asked on `day` = filed under that day's file. `created` is a UTC wall-clock stamp (a reused copy's is the time it
    # was filed), so it names another date for a catch-up run, a run in another time zone than UTC, or a test's fixed day
    asked_today = {(a["qid"], a["engine"]) for a in store.read_jsonl(store.data("answers", site.domain, f"{day}.jsonl"))}
    pairs = [(q, e) for q in reg.get("questions", []) for e in engines if (q["id"], e.name) not in asked_today]
    # never asked first, then oldest; brand questions break ties (they drive escalations)
    pairs.sort(key=lambda qe: (last.get((qe[0]["id"], qe[1].name), ""), qe[0]["monitor"] != "brand"))
    return pairs[:budget]


def country_of(q: dict) -> str:
    """The panel question's ISO 3166-1 alpha-2 country, upper case; "" when it has none (or not a valid code)."""
    c = str(q.get("country") or "").strip().upper()
    return c if COUNTRY.match(c) else ""


def _dedupe_key(engine, question: str, country: str = "") -> tuple[str, str, str]:
    return engine.name, engine.model, norm_question(question) + (f" @{country}" if country else "")


def reusable_today(cfg, day: date) -> dict[tuple[str, str, str], dict]:
    """Today's answers the engines produced without error, by dedupe key (engine, model, normalized question)."""
    out = {}
    for s in cfg.sites:
        for a in store.read_jsonl(store.data("answers", s.domain, f"{day}.jsonl")):
            if a.get("error") or is_reused(a) or not a.get("text"):
                continue
            c = str(a.get("country") or "")
            key = (a.get("engine", ""), a.get("model", ""), norm_question(a.get("question", "")) + (f" @{c}" if c else ""))
            out.setdefault(key, a)
    return out


def _allocate(queues: list[list[tuple]], budget: int, stored) -> tuple[list[tuple], int]:
    """Share `budget` engine calls round-robin across the sites' planned (site, question, engine) pairs, each list in
    its own priority order, so budget a small panel cannot use goes to the others. A pair whose engine, model and
    question was answered earlier today (`stored`) or already has a call in this pass is a free copy and takes no
    slot. Returns (the jobs, the pairs left unasked because the budget ran out)."""
    keys = [[_dedupe_key(e, q["text"], country_of(q)) for _, q, e in pairs] for pairs in queues]
    owners, pos, left = set(stored), [0] * len(queues), max(int(budget), 0)
    while left > 0:
        took = False
        for i, ks in enumerate(keys):
            while pos[i] < len(ks) and ks[pos[i]] in owners:
                pos[i] += 1                                  # a free copy: does not use this site's turn
            if left > 0 and pos[i] < len(ks):
                owners.add(ks[pos[i]])
                pos[i] += 1
                left -= 1
                took = True
        if not took:
            break
    jobs = [job for pairs, ks in zip(queues, keys) for job, k in zip(pairs, ks) if k in owners]
    return jobs, sum(1 for ks in keys for k in ks if k not in owners)


def _interleave(calls: list) -> list:
    """Round-robin over engines, so per-engine limits do not leave the global workers waiting on one engine."""
    by_engine: dict[str, list] = defaultdict(list)
    for c in calls:
        by_engine[c[2].name].append(c)
    out, queues = [], list(by_engine.values())
    while any(queues):
        for q in queues:
            if q:
                out.append(q.pop(0))
    return out


def _execute(calls: list, health: Health, budget: Budget, opts: dict) -> dict:
    """Ask each (site, question, engine) once, at most max_concurrency at a time and per_engine_concurrency per
    engine (1 for a half-open engine: its first call is the trial). Returns {id(call): ("asked", Answer) |
    ("breaker", None) | ("budget", None)}."""
    sems = {}
    for _, _, e in calls:
        if e.name not in sems:
            sems[e.name] = threading.Semaphore(1 if health.state(e.name) == "half_open" else opts["per_engine_concurrency"])

    def one(call):
        site, q, e = call
        with sems[e.name]:
            if not health.allow(e.name):
                return "breaker", None
            if not budget.take():
                return "budget", None
            c = country_of(q)       # passed only when set: a question without one is asked as before
            a = ask(e, q["text"], site.domain, q["id"], q["monitor"], **({"country": c} if c else {}))
            if a.error_kind in ("", "empty"):
                health.success(e.name)       # the provider answered
            else:
                health.failure(e.name, a.error_kind, a.error)
            return "asked", a

    ordered = _interleave(calls)
    if not ordered:
        return {}
    with ThreadPoolExecutor(max_workers=max(1, min(opts["max_concurrency"], len(ordered)))) as pool:
        results = list(pool.map(one, ordered))
    return {id(c): r for c, r in zip(ordered, results)}


def competitor_names(site: Site) -> list[str]:
    """The site's competitors: configured names and domains, plus those the comparison monitor found engines naming."""
    found = [str(c.get("name") or "") for c in (store.read_json(store.data("comparison", f"{site.domain}.json"), {}) or {})
             .get("competitors") or [] if isinstance(c, dict)]
    return list(dict.fromkeys(c.strip().lower() for c in site.competitors + found if c and c.strip()))


def enrich(d: dict, site: Site, competitors: list[str] | None = None) -> dict:
    """Add what answer_text reads from an answer (mentioned, cited_urls, recommended, position, put_forward) and keep
    `named` / `cited` for the older readers. Read from the full text, before it is cut for storage."""
    d["named"] = named(d.get("text", ""), site)
    d["cited"] = cited(d, site)
    if d.get("error") or not d.get("text"):
        d.update(mentioned=False, cited_urls=[], recommended=False, recommended_by="",
                 position={"rank": None, "of": 0, "citation": None, "citations": 0}, put_forward=[])
        return d
    d.update(answer_text.analyse(d, site, brand_pattern(site) if site.brand_names else None,
                                 competitor_names(site) if competitors is None else competitors))
    d["mentioned"] = d["named"]
    return d


def _row(d: dict, site: Site) -> dict:
    enrich(d, site)
    d["text"] = d.get("text", "")[:3000]          # keep the repository small
    d["sources"] = (d.get("sources") or [])[:12]
    return d


def _reuse(src: dict, site: Site, q: dict, now: str) -> dict:
    """A copy of an answer produced earlier today for the same engine, model and question, filed for `site`/`q`.
    Marked cached with the original fetch time: it is not a new observation."""
    row = {k: v for k, v in src.items() if k not in ("named", "cited", "mentioned", "cited_urls", "recommended",
                                                       "recommended_by", "position", "put_forward")}
    row.update(site=site.domain, qid=q["id"], question=q["text"], monitor=q.get("monitor", ""), created=now, ms=0,
               cached=True, fetched=src.get("fetched") or src.get("created", ""),
               cache_of={"site": src.get("site", ""), "qid": src.get("qid", "")})
    return _row(row, site)


# ---------------- the run ----------------

MAX_PASSES = 2


def _one_pass(ctx: Ctx, sites: list[Site], usable: list, health: Health, budget: Budget, opts: dict,
              skipped: Counter, by_engine: Counter, summary: dict) -> tuple[bool, int]:
    """Plan, dedupe, ask and store one round. Returns (an engine's breaker opened during it, pairs left unasked
    because the budget ran out)."""
    cfg, day = ctx.cfg, ctx.day
    queues = []
    for site in sites:
        reg = ensure(site, cfg.questions_per_site, day)
        every = len(reg.get("questions") or []) * len(usable)
        queues.append([(site, q, e) for q, e in plan(cfg, site, reg, day, every, engines=usable)])

    # one call per (engine, model, question) per day: earlier today's answers and this run's first ask are reused
    stored = reusable_today(cfg, day)
    jobs, waiting = _allocate(queues, budget.remaining, stored)
    calls, owner = [], {}
    for job in jobs:
        key = _dedupe_key(job[2], job[1]["text"], country_of(job[1]))
        if key not in stored and key not in owner:
            owner[key] = job
            calls.append(job)
    results = _execute(calls, health, budget, opts)

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    by_site: dict[str, list[dict]] = defaultdict(list)
    opened = False
    for job in jobs:
        site, q, e = job
        key = _dedupe_key(e, q["text"], country_of(q))
        if owner.get(key) is job:
            status, a = results.get(id(job), ("budget", None))
            if status != "asked":
                skipped[f"{e.name}:{status}"] += 1
                opened = opened or status == "breaker"
                continue
            by_engine[e.name] += 1
            by_site[site.domain].append(_row(a.to_dict(), site))
            continue
        src, status = stored.get(key), "stored"
        if src is None:
            status, a = results.get(id(owner[key]), ("budget", None))
            src = a.to_dict() if status == "asked" and not a.error else None
        if src is None:      # the one call for this question failed or was not made: nothing to reuse
            skipped[f"{e.name}:{'failed' if status == 'asked' else status}"] += 1
            continue
        by_site[site.domain].append(_reuse(src, site, q, now))

    for site in sites:
        rows = by_site.get(site.domain) or []
        if not rows:
            continue
        n_reused = sum(1 for r in rows if is_reused(r))
        ctx.log(f"[{site.domain}] {len(rows)} question x engine answers ({n_reused} reused)")
        store.append_jsonl(store.data("answers", site.domain, f"{day}.jsonl"), rows)
        new = fresh([r for r in rows if not r["error"]])
        for err in sorted({f"{r['engine']}: {r['error'][:80]}" for r in rows if r["error"]})[:4]:
            ctx.log(f"[{site.domain}]   error {err}")
        s = summary.setdefault(site.domain, {"asked": 0, "ok": 0, "reused": 0, "named": 0, "cited": 0, "recommended": 0})
        s["asked"] += len(rows) - n_reused
        s["ok"] += len(new)
        s["reused"] += n_reused
        s["named"] += sum(r["named"] for r in new)
        s["cited"] += sum(r["cited"] for r in new)
        s["recommended"] += sum(bool(r.get("recommended")) for r in new)
    return opened, waiting


def run(ctx: Ctx, sites: list[Site]) -> dict:
    """Collect today's answers for `sites`, sharing the daily budget across them."""
    cfg, day = ctx.cfg, ctx.day
    live = cfg.live_engines
    if getattr(cfg, "ai_off", False):
        ctx.log("answers: not used (owner decision: sites.yaml ai.provider none)")
        return {"collected": 0, "engines": [], "not_used": "owner decision"}
    if not live:
        ctx.log("answers: no answer-engine API key set (OPENAI_API_KEY, PERPLEXITY_API_KEY, GEMINI_API_KEY, ANTHROPIC_API_KEY); skipped")
        return {"collected": 0, "engines": []}
    opts = settings(cfg)
    health = load_health(opts)
    for e in live:
        health.track(e)
        if e.provider in PROBED and health.probe_due(e.name, day):
            res = probe(e)
            if res is not None:
                health.record_probe(e.name, res, day)
                if res["result"] == "unverified":
                    ctx.log(f"answers: {e.name} probe unverified (HTTP {res.get('status')}: it cannot tell whether the key works); "
                            "its first question decides")
                elif res["result"] != "ok":
                    ctx.log(f"answers: {e.name} probe failed: {res['result']} ({res.get('status')})")
    # a bad key or missing model found by today's probe: no trial call can succeed, whatever the cooldown
    usable = [e for e in live if not health.probe_failed(e.name, day) and health.allow(e.name)]
    for e in live:
        if e not in usable:
            ctx.log(f"answers: {e.name} skipped: {engine_note(e.name, health)}")

    budget = Budget(cfg.daily_answer_budget, spent_today(cfg, day), opts["max_per_run"])
    if usable and budget.remaining <= 0:
        ctx.log(f"answers: daily budget spent ({budget.spent_before}/{budget.daily}); nothing asked")
    skipped: Counter = Counter()
    by_engine: Counter = Counter()
    summary: dict[str, dict] = {}
    waiting = 0
    # a second pass only when a breaker opened during the first: the budget planned for that engine goes to the others.
    # A pass with no budget left still files free copies and counts the pairs that wait.
    for _ in range(MAX_PASSES):
        if not usable:
            break
        opened, waiting = _one_pass(ctx, sites, usable, health, budget, opts, skipped, by_engine, summary)
        usable = [e for e in usable if health.state(e.name) == "closed"]
        if not opened or budget.remaining <= 0:
            break
    total = sum(s["asked"] + s["reused"] for s in summary.values())
    reused = sum(s["reused"] for s in summary.values())

    if health.changed:
        store.write_json(store.data(*HEALTH), health.to_dict())
    if budget.used or reused:
        _save_usage(day, cfg.daily_answer_budget, budget.spent_before + budget.used, by_engine, reused)
    report = budget.report(waiting + budget.refused)
    if report["stopped"]:
        ctx.log(f"answers: {budget.stop_note(report['waiting'])}")
    prune(sites, day)
    return {"collected": total, "fresh": total - reused, "reused": reused, "engines": [e.name for e in live], "observation": OBSERVATION,
            "sites": summary, "budget": report, "health": health.summary([e.name for e in live]),
            "skipped": dict(sorted(skipped.items()))}


KEEP_DAYS = 100


def prune(sites: list[Site], day: date) -> None:
    """Answers older than KEEP_DAYS are deleted (the longest window any skill reads is 92 days)."""
    cutoff = str(day - timedelta(days=KEEP_DAYS))
    for site in sites:
        folder = store.data("answers", site.domain)
        for f in folder.glob("*.jsonl") if folder.exists() else []:
            if f.stem < cutoff:
                f.unlink()
