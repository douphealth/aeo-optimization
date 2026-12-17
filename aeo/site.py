"""Build the static dashboard: dist/index.html, app.css, app.js, data.json, pages.json and index.json.

The build only reads files the engine already wrote (data/, reports/, master/, control/, sites.yaml
and the autopilot workflow); it never crawls or calls an API. Every input is optional, so a first run
renders empty states that say which command fills them. Pages ask search engines not to index them
(_headers + robots.txt) and run under a strict Content-Security-Policy: same-origin scripts, styles and
requests only (the control API at /api is same-origin), no inline code, no outside fonts or CDNs.

    python -m aeo site                         # -> dist/
    python -m aeo site --mirror build public   # extra copies for static hosts

data.json is what every view needs. The page audit (pages.json) and the per-URL index verdicts
(index.json) are most of the bytes and only two views read them, so the app fetches each one when its
view opens. In all three, issues are codes plus one `issue_types` table, and the lazy files leave out
fields equal to a per-field default the file names (`defaults`; `same_as_url` fields equal the row's url).

The payload's control keys follow docs/control-and-refresh.md: `refreshes`, `decisions`, `control`,
`setup` and `schedule`; `google` and `quality` follow docs/engine-contracts.md (C1, C4), `last_summary`
carries the run errors still open across recent summaries and the autopilot slots that started but wrote no
summary (C7), and `unlock` the setup steps still open, most valuable first. `intel` feeds the Growth
intelligence view (revenue per organic visit by currency, GA4 channels, source freshness, tracking gaps, GEO);
an absent source is reported missing there, never as zero.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import shutil
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import evidence, firstpaint, store
from .config import host_of, norm_url
from .engines import OBSERVATION
from .modules.answers import is_reused
from .searchdata import is_ai_row   # GA4's AI Assistant channel plus the source regex

ASSETS = Path(__file__).parent / "dashboard"
ASSET_FILES = ("index.html", "app.css", "app.js", "growth.js", "growth.css")
DATA_FILES = ("data.json", "pages.json", "index.json", "more.json")
# v21 (C30.F): keys no first view reads (today, the menu counts; measured with the dashboard harness) go to more.json,
# which the app fetches right after the first paint; a view that reads one before it arrives shows "Loading more.json"
# and is drawn again when it is in. Every view keeps every key.
DEFER = ("missions", "queue", "impact_rows", "plans", "plan_top", "monetize_items", "monetize", "opportunities", "gsc_items", "gsc",
         "reports", "runlog", "content_edits", "indexation", "bing", "impact", "triage")
HEAVY = {"links", "intro", "faq_pairs", "meta_description"}
SITES_DIR = "sites"   # v22 (C32.F): per-site parts of more.json's keys, dist/sites/<domain>.json (split_sites)
ISSUE_FIELDS = ("category", "points", "message", "fix", "owner", "auto")
ALERT_TYPES = ("LOST NAME", "LOST CITE", "TAKEOVER", "WIN", "NEW SOURCE")
AI_SOURCE = re.compile(r"(chatgpt|openai|perplexity|claude\.ai|anthropic|gemini|bard|copilot|you\.com|phind|mistral|grok|deepseek|meta\.ai)", re.I)
# Same-origin only: data.json and the control API (/api/session, /api/decide, /api/run, /api/runs).
# No inline script or style (the app sets sizes through the CSSOM), no outside hosts at all.
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
HEADERS = ("/*\n  X-Robots-Tag: noindex, nofollow\n  Referrer-Policy: no-referrer\n  X-Content-Type-Options: nosniff\n"
           f"  Content-Security-Policy: {CSP}\n  X-Frame-Options: DENY\n"
           "  Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=()\n"
           # always revalidated (never stale), but an unchanged file costs a 304, not a download
           + "".join(f"/{name}\n  Cache-Control: no-cache\n" for name in DATA_FILES)
           + f"/{SITES_DIR}/*\n  Cache-Control: no-cache\n")
# v18 (C27.D): with sites.yaml `dashboard: {public: summary}` the full data files go to dist/private/ (served only through
# /api/detail behind the Cloudflare Access check; functions/private/ answers 404 to direct requests) and data.json is a
# public summary with no operational detail
PRIVATE_DIR = "private"
OPEN_NOTE = ("Private view needs Cloudflare Access (infra/setup_remote.py); until then the full data is public, here and "
             "in the public GitHub repository.")
PUBLIC_NOTE = ("Public summary only. The detail (queue, URLs, write records, backups, decisions, prepared patches) "
               "loads after a Cloudflare Access login, through /api/detail. The GitHub repository itself is public: its "
               "data/ folder holds the same records for anyone reading it; making it private is the owner's decision.")


def public_summary(payload: dict) -> dict:
    """data.json when the detail is private: counts only, no URL, no write record, backup, decision, credential flag or
    prepared patch. An allowlist: a new payload key is private until it is added here."""
    acts = payload.get("actions") or []
    return {"public_summary": True, "generated": payload.get("generated"), "today": payload.get("today"),
            "sites": len(payload.get("sites") or []), "open_actions": sum(1 for a in acts if isinstance(a, dict) and a.get("status") != "done"),
            "detail": "api/detail?file=data.json", "note": PUBLIC_NOTE}


def split_public(cfg) -> bool:
    """sites.yaml `dashboard: {public: summary}` (v18): the public data.json is a summary, the rest is private."""
    d = ((getattr(cfg, "raw", None) or {}).get("dashboard") or {}) if cfg is not None else {}
    return isinstance(d, dict) and str(d.get("public") or "").strip().lower() == "summary"
ROBOTS = "User-agent: *\nDisallow: /\n"
WORKFLOW = ".github/workflows/aeo-autopilot.yml"
SETUP_CMD = r".venv\Scripts\python.exe infra\setup_secrets.py"
# what each engine secret unlocks (README, Secrets); doctor.py records which ones the last run had. INDEXNOW_KEY is not
# listed: Bing URL Submission covers Bing, so the dashboard never asks for it (publish_index still uses one if set)
SECRET_INFO = (
    ("GSC_SERVICE_ACCOUNT_JSON", "Search data", "Live Google Search Console, GA4 and URL Inspection data, and daily re-checks of up to 300 URLs a site", "--search"),
    ("BING_API_KEY", "Search data", "Live Bing Webmaster data (traffic, crawl, index) and daily URL submission to Bing", "--search"),
    ("OPENAI_API_KEY", "AI answers", "ChatGPT in the AI-answer tracker (named and cited rates), plus drafting when no Claude key is set", "--only OPENAI_API_KEY"),
    ("PERPLEXITY_API_KEY", "AI answers", "Perplexity in the AI-answer tracker", "--only PERPLEXITY_API_KEY"),
    ("GEMINI_API_KEY", "AI answers", "Gemini in the AI-answer tracker, plus drafting when no Claude or OpenAI key is set", "--only GEMINI_API_KEY"),
    ("ANTHROPIC_API_KEY", "AI answers", "Claude in the AI-answer tracker, plus drafting: answer-first intros, FAQs, outlines, titles, refreshes and Reddit replies", "--only ANTHROPIC_API_KEY"),
    ("AEO_BYPASS_TOKEN", "Crawling", "Lets the GitHub runner past Cloudflare bot challenges on your own sites, so crawler checks verify every page", "--only AEO_BYPASS_TOKEN"),
)
AI_KEYS = ("OPENAI_API_KEY", "PERPLEXITY_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY")
# owner-DM channels (aeo/notify.py): any one of them carries failure alerts
DELIVERY = (("TELEGRAM_BOT_TOKEN", "TELEGRAM_OWNER_CHAT_ID"), ("SLACK_OWNER_WEBHOOK_URL",), ("DISCORD_OWNER_WEBHOOK_URL",))
PY = r".venv\Scripts\python.exe"
# the "Unlock next" steps, most valuable first (remote control is added by the app, which can see the session)
UNLOCKS = (
    ("anthropic", "Claude API key (ANTHROPIC_API_KEY)",
     "Drafting: content refreshes, answer-first intros, FAQs, titles and Reddit replies are written for your review",
     (rf"{PY} infra\setup_secrets.py --only ANTHROPIC_API_KEY",)),
    ("helper", "WordPress helper plugin",
     "The engine writes SEO titles and meta descriptions itself (no Yoast paste) and keeps the modified date on "
     "small fixes, so dates change only with real edits",
     (rf"{PY} infra\install_helper.py",)),
    ("delivery", "A delivery channel (Telegram, Slack or Discord)",
     "Failure alerts and decisions that wait for you reach your phone the same day",
     (rf"{PY} infra\setup_secrets.py --only TELEGRAM_BOT_TOKEN TELEGRAM_OWNER_CHAT_ID",)),
    ("bypass", "AEO bypass rule (AEO_BYPASS_TOKEN + Cloudflare rule)",
     "The crawler gets past Cloudflare bot challenges on your own sites, so fixes and new pages are verified live",
     (rf"{PY} infra\setup_secrets.py --only AEO_BYPASS_TOKEN", rf"{PY} infra\cloudflare_bypass.py --apply")),
)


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
    """(sites, repository, owner, timezone, engines, cfg). Falls back to the domains found in data/ (cfg None)."""
    try:
        from .config import load
        cfg = load(store.path("sites.yaml"))
        sites = [{"domain": s.domain, "name": s.name, "topics": list(s.topics), "auto_fix": cfg.fixes_for(s),
                  "wordpress": bool(s.wordpress), "submit": cfg.submit_for(s), "value_per_visit": s.value_per_visit} for s in cfg.sites]
        engines = [{"name": e.name, "provider": e.provider, "model": e.model, "live": e.available and not cfg.ai_off}
                   for e in cfg.engines]
        return sites, cfg.repository, cfg.owner, cfg.timezone, engines, cfg
    except Exception:
        found = set()
        for kind in ("audit", "crawl", "alerts", "answers", "opportunities", "targets"):
            d = store.data(kind)
            if d.exists():
                for p in d.iterdir():
                    name = p.stem if p.is_file() else p.name
                    if "." in name:
                        found.add(name)
        return [{"domain": d, "name": d, "topics": []} for d in sorted(found)], "", "owner", "UTC", [], None


def _gh(repo: str, rel: str) -> str:
    return f"https://github.com/{repo}/blob/main/{rel}" if repo else ""


# ---------------- per-source summaries ----------------

def _score_issues() -> dict[str, dict]:
    """score.ISSUES (C4: code -> category, fix, owner), when the scorer has it: the fallback for issue codes
    an audit row stores without their details."""
    try:
        from .score import ISSUES
    except Exception:
        return {}
    out = {}
    for code, v in (ISSUES.items() if isinstance(ISSUES, dict) else []):
        if isinstance(v, dict):
            out[str(code)] = {k: v[k] for k in ISSUE_FIELDS if k in v}
        elif isinstance(v, (tuple, list)):
            out[str(code)] = dict(zip(("category", "fix", "owner", "points"), v))
        else:   # dataclass-like
            out[str(code)] = {k: getattr(v, k) for k in ISSUE_FIELDS if hasattr(v, k)}
    return out


def _issue(i, known: dict[str, dict]) -> dict | None:
    """One audit issue as a dict, whether the row stored the full object or only its code."""
    if isinstance(i, str) and i:
        return {"code": i, **known.get(i, {})}
    if isinstance(i, dict) and i.get("code"):
        return {**known.get(str(i["code"]), {}), **i}
    return None


def _pages(domain: str, known: dict[str, dict] | None = None) -> list[dict]:
    rows = _json(store.data("audit", f"{domain}.json"), {}) or {}
    known = known or {}
    out = []
    for row in rows.values() if isinstance(rows, dict) else []:
        if not isinstance(row, dict) or not row.get("url"):
            continue
        clean = {k: v for k, v in row.items() if k not in HEAVY}
        clean["site"] = domain
        clean["issues"] = [x for x in (_issue(i, known) for i in row.get("issues", []) or []) if x]
        out.append(clean)
    out.sort(key=lambda r: (-_num(r.get("demand")), r.get("url", "")))
    return out


# ---------------- compact payload: issue codes + one table, defaults left out ----------------

def _dump(v) -> str:
    return json.dumps(v, ensure_ascii=False, sort_keys=True, default=str)


def issue_types(rows: list[dict]) -> dict[str, dict]:
    """{code: the most common category, points, message, fix, owner and auto of that code}."""
    seen: dict[str, Counter] = defaultdict(Counter)
    for i in rows:
        seen[str(i.get("code"))][_dump({k: i.get(k, "") for k in ISSUE_FIELDS})] += 1
    return {code: json.loads(c.most_common(1)[0][0]) for code, c in sorted(seen.items())}


def compact_issue(i: dict, types: dict[str, dict]):
    """A code when the issue matches its type exactly, else {code, the fields that differ}."""
    base = types.get(str(i.get("code")), {})
    diff = {k: i.get(k, "") for k in ISSUE_FIELDS if _dump(i.get(k, "")) != _dump(base.get(k, ""))}
    return {"code": i["code"], **diff} if diff else i["code"]


def _scalar(v) -> bool:
    return v is None or isinstance(v, (bool, int, float)) or (isinstance(v, str) and len(v) <= 60)


def pack_rows(rows: list[dict], same_as_url: tuple[str, ...] = (), skip: tuple[str, ...] = ()) -> dict:
    """Rows grouped by site, each without the fields equal to that field's default.

    A field's default is its most common scalar value when at least 30% of rows share it. A row that never
    had a defaulted field gets it as null, so unpacking restores the rows exactly: no value is invented."""
    counts: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        for k, v in r.items():
            if k not in ("site", "url", *same_as_url, *skip) and _scalar(v):
                counts[k][_dump(v)] += 1
    floor = max(2, math.ceil(len(rows) * 0.3))
    defaults = {k: c.most_common(1)[0][0] for k, c in counts.items() if c.most_common(1)[0][1] >= floor}
    sites: dict[str, list] = defaultdict(list)
    for r in rows:
        out = {}
        for k, v in r.items():
            if k == "site" or (k in same_as_url and v == r.get("url")) or (k in defaults and _dump(v) == defaults[k]):
                continue
            out[k] = v
        for k in (*defaults, *same_as_url):
            if k not in r:
                out[k] = None
        sites[str(r.get("site", ""))].append(out)
    return {"defaults": {k: json.loads(v) for k, v in sorted(defaults.items())}, "same_as_url": list(same_as_url),
            "sites": dict(sites)}


def unpack_rows(doc: dict) -> list[dict]:
    """The inverse of pack_rows (the app does the same in JavaScript)."""
    out = []
    for site_, rows in (doc.get("sites") or {}).items():
        for r in rows:
            row = {**r}
            for k, v in (doc.get("defaults") or {}).items():
                row.setdefault(k, v)
            for k in doc.get("same_as_url") or []:
                row.setdefault(k, row.get("url"))
            out.append({**row, "site": site_})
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
        copy = is_reused(a)          # a copy of another call's answer: shown apart, never a fresh answer or citation
        for win in ("d28",) + (("d7",) if a["_day"] >= since7 else ()):
            c = engines[eng][win]
            c["reused"] += 1 if copy else 0
            if copy:
                continue
            c["answers"] += 1 if ok else 0
            c["errors"] += 0 if ok else 1
            c["named"] += 1 if ok and a.get("named") else 0
            c["cited"] += 1 if ok and a.get("cited") else 0
            if ok and "recommended" in a:       # answers stored before the field are not counted either way
                c["rec_known"] += 1
                c["recommended"] += 1 if a.get("recommended") else 0
                rank = (a.get("position") or {}).get("rank")
                if isinstance(rank, int) and not isinstance(rank, bool) and rank > 0:
                    c["ranked"] += 1
                    c["rank_sum"] += rank
        if ok and not copy:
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
                                 "named_rate": _rate(c["named"], c["answers"]), "cited_rate": _rate(c["cited"], c["answers"]),
                                 "reused": c["reused"], "recommended": c["recommended"],
                                 "recommended_rate": _rate(c["recommended"], c["rec_known"]) if c["rec_known"] else None,
                                 "avg_rank": round(c["rank_sum"] / c["ranked"], 2) if c["ranked"] else None}
    matrix = []
    for qid, q in questions.items():
        cells = {}
        for (k, eng), a in latest.items():
            if k != qid:
                continue
            cells[eng] = {
                "date": a.get("_day", ""), "named": bool(a.get("named")), "cited": bool(a.get("cited")),
                "recommended": a.get("recommended") if "recommended" in a else None,
                "rank": (a.get("position") or {}).get("rank"), "of": (a.get("position") or {}).get("of"),
                "searches": [str(x)[:120] for x in (a.get("searches") or [])[:6]],
                "country": str(a.get("country") or ""), "location": str(a.get("location") or ""), "via": str(a.get("via") or "")[:80],
                "error": (a.get("error") or "")[:120], "model": a.get("model", ""),
                "snippet": re.sub(r"\s+", " ", a.get("text", "") or "")[:300],
                "citations": [c.get("url", "") for c in (a.get("citations") or [])[:6] if c.get("url")],
            }
            if is_reused(a):         # the latest answer is a copy: say so, with when the engine produced it
                cells[eng].update(cached=True, fetched=a.get("fetched", ""))
        matrix.append({**q, "cells": cells})
    matrix.sort(key=lambda q: ({"brand": 0, "category": 1}.get(q["monitor"], 2), q["question"]))
    return {"engines": eng_out, "matrix": matrix, "observation": OBSERVATION, "intel": _answer_intel(domain),
            "top_domains": [{"domain": d, "count": n, "count7": domains7.get(d, 0)} for d, n in domains28.most_common(15)]}


def _answer_intel(domain: str) -> dict | None:
    """answer_intel's file for the dashboard, capped: share of voice (discovery questions only), discovery visibility,
    open questions, fan-out gaps and brand-accuracy flags. None when the module has not written one."""
    from .modules.answer_intel import load
    doc = load(domain)
    if not doc.get("updated"):
        return None
    sov = doc.get("share_of_voice") or {}
    fan = doc.get("fanout") or {}
    acc = doc.get("accuracy") or {}

    def side(x):
        return {"answers": x.get("answers", 0), "citations": x.get("citations", 0), "domains": (x.get("domains") or [])[:20],
                "platforms": x.get("platforms") or {}}
    return {"updated": doc["updated"], "window": doc.get("window") or {}, "scope": doc.get("scope", ""),
            "observation": doc.get("observation", OBSERVATION), "answers": doc.get("answers") or {},
            "visibility": doc.get("visibility") or {},
            "sov": {"overall": side(sov.get("overall") or {}), "engines": {e: side(v) for e, v in (sov.get("engines") or {}).items()}},
            "open_questions": (doc.get("open_questions") or [])[:20],
            "fanout": {"gaps": [r for r in fan.get("recurring") or [] if r.get("verdict") == "gap"][:20],
                       "recurring": len(fan.get("recurring") or []), "answers_with_searches": fan.get("answers_with_searches", 0),
                       "engines_not_reporting": fan.get("engines_not_reporting") or []},
            "accuracy": {"compared": bool(acc.get("compared")), "note": acc.get("note", ""), "flags": (acc.get("flags") or [])[:20]}}


def _alerts(domain: str, today: date) -> list[dict]:
    since = str(today - timedelta(days=27))
    out = []
    for r in store.read_jsonl(store.data("alerts", f"{domain}.jsonl")):
        if str(r.get("date", "")) >= since:
            out.append({k: r.get(k, "") for k in ("date", "type", "engine", "question", "detail", "fix", "status", "competitor", "domain")} | {"site": domain})
    out.sort(key=lambda r: r["date"], reverse=True)
    return out


def _day(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _daily(rows: list[dict], field: str = "clicks") -> dict[date, float]:
    out: dict[date, float] = {}
    for r in rows:
        d = _day(r.get("date"))
        if d:
            out[d] = out.get(d, 0.0) + _num(r.get(field))
    return out


def _windows(by_day: dict[date, float], days: int = 28) -> dict | None:
    """Last `days` days of a daily file vs the `days` before, ending on the file's last day.

    A day inside the file's range with no row counts as 0 (the APIs omit days without data); the
    prior window is None unless the file reaches back to its first day, so a short file is never
    compared against a guess."""
    if not by_day:
        return None
    first, end = min(by_day), max(by_day)
    start, prior_start = end - timedelta(days=days - 1), end - timedelta(days=2 * days - 1)
    cur = sum(v for d, v in by_day.items() if d >= start)
    prior = sum(v for d, v in by_day.items() if prior_start <= d < start) if first <= prior_start else None
    return {"start": str(start), "end": str(end), "clicks": int(round(cur)), "prior": int(round(prior)) if prior is not None else None,
            "days": (end - max(first, start)).days + 1}


def _compact(by_day: dict[date, float], days: int = 90) -> dict | None:
    """The last `days` days as one array from `start` (null before the file's first day): small in data.json."""
    if not by_day:
        return None
    first, end = min(by_day), max(by_day)
    start = end - timedelta(days=days - 1)
    vals = []
    for i in range(days):
        d = start + timedelta(days=i)
        vals.append(None if d < first else int(round(by_day.get(d, 0.0))))
    return {"start": str(start), "end": str(end), "clicks": vals}


def _meta(folder: Path, domain: str) -> dict:
    """The site's search meta.json as readers see it: GA4 entries of properties sites.yaml no longer configures are
    left out (searchdata.current_meta)."""
    from .searchdata import current_meta
    meta = _json(folder / "meta.json", {}) or {}
    return current_meta(domain, meta) if isinstance(meta, dict) else {}


def _ai_csv(folder: Path) -> list[dict]:
    """ai_referrals.csv without rows of a GA4 property sites.yaml no longer configures (the folder is the domain)."""
    from .searchdata import configured_ga4
    rows, keep = _csv(folder / "ai_referrals.csv"), configured_ga4(folder.name)
    return rows if keep is None else [r for r in rows if not r.get("property") or str(r["property"]) in keep]


def _search(domain: str, today: date) -> dict:
    folder = store.data("search", domain)
    meta = _meta(folder, domain)
    google_days = _daily(_csv(folder / "gsc_daily.csv"))
    bing_days = _daily(_csv(folder / "bing_daily.csv"))
    extra = {"google": _windows(google_days), "bing": _windows(bing_days),
             "daily": {"google": _compact(google_days), "bing": _compact(bing_days)},
             "ai": _ai_windows(folder, meta, today)}
    daily = [(r.get("date", ""), _num(r.get("clicks")), _num(r.get("impressions"))) for r in _csv(folder / "gsc_daily.csv") if r.get("date")]
    daily.sort()
    daily = daily[-90:]
    referrals, by_source, landing = None, Counter(), Counter()
    ai = _ai_csv(folder)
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
                if is_ai_row(r):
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
        **extra,
    }


def _ai_windows(folder: Path, meta: dict, today: date) -> dict | None:
    """AI-assistant sessions (GA4), last 28 days vs the 28 before. None when GA4 is not connected.

    The prior window is reported only when GA4's pull reaches back over all of it (meta ga4.start);
    days without a row inside the pulled range are days without AI sessions."""
    ga = meta.get("ga4") if isinstance(meta, dict) and isinstance(meta.get("ga4"), dict) else {}
    path = folder / "ai_referrals.csv"
    if not path.exists():
        src = _csv(folder / "ga4_sources.csv")
        if not src:
            return None
        total = sum(int(_num(r.get("sessions"))) for r in src if is_ai_row(r))
        return {"sessions": total, "prior": None, "end": ga.get("end"), "basis": "GA4 sources (no daily split)"}
    by_day = _daily(_ai_csv(folder), "sessions")
    end = _day(ga.get("end")) or (max(by_day) if by_day else today)
    start, prior_start = end - timedelta(days=27), end - timedelta(days=55)
    first = _day(ga.get("start"))
    cur = sum(v for d, v in by_day.items() if start <= d <= end)
    prior = sum(v for d, v in by_day.items() if prior_start <= d < start) if first and first <= prior_start else None
    return {"sessions": int(cur), "prior": int(prior) if prior is not None else None, "start": str(start), "end": str(end),
            "basis": "GA4 AI-assistant sessions"}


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


# ---------------- control plane (docs/control-and-refresh.md) ----------------

def _refreshes(today: date | None = None) -> list[dict]:
    """Every content refresh from data/refresh/<domain>.json, newest first."""
    folder = store.data("refresh")
    out = []
    if folder.is_dir():
        for p in sorted(folder.glob("*.json")):
            doc = _json(p, {}) or {}
            items = doc.get("items") if isinstance(doc, dict) else doc if isinstance(doc, list) else []
            for it in items or []:
                if isinstance(it, dict) and it.get("id"):
                    row = {**it, "site": it.get("site") or p.stem}
                    url = _preview_url(it.get("preview_file"), today)
                    if url:
                        row["preview_url"] = url
                    out.append(row)
    out.sort(key=lambda r: (str(r.get("created") or ""), str(r.get("id"))), reverse=True)
    return out


PREVIEW_FILE = re.compile(r"^reports/(\d{4}-\d{2}-\d{2})/previews/([A-Za-z0-9._-]+\.html)$")
PREVIEW_DAYS = 14


def _preview_url(rel, today: date | None = None) -> str:
    """A draft's before/after preview (aeo/modules/previews.py) as the dashboard serves it: previews/<day>/<file>, copied
    there by build() for the last PREVIEW_DAYS days. '' when the record names none, or none that build copies."""
    m = PREVIEW_FILE.match(str(rel or ""))
    if not m or not store.path(str(rel)).is_file():
        return ""
    if today and m.group(1) < str(today - timedelta(days=PREVIEW_DAYS - 1)):
        return ""
    return f"previews/{m.group(1)}/{m.group(2)}"


def _content_edits(today: date) -> list[dict]:
    """Tier A edits (aeo/modules/tier_a.py, data/fixes/<domain>.json fix content_tier_a or content_revert) of the
    last 60 days, newest first, with the command that undoes each."""
    from .modules import tier_a
    out = []
    folder = store.data("fixes")
    for p in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        if p.stem.count(".") < 1 or "-" in p.stem.split(".")[-1]:
            continue
        for r in tier_a.recent_records(p.stem, today):
            row = {k: r.get(k) for k in ("id", "fix", "date", "url", "post_id", "result", "detail", "edits", "ymyl", "backup",
                                         "words_before", "words_after", "undone", "of", "verified")}
            row["site"] = p.stem
            if r.get("fix") == tier_a.KIND and r.get("result") in tier_a.DONE and not r.get("undone"):
                row["undo"] = f"python -m aeo revert-content {r['id']} --site {p.stem}"
            out.append(row)
    out.sort(key=lambda r: (str(r.get("date") or ""), str(r.get("id"))), reverse=True)
    return out[:300]


def _drafts_issue(repo: str) -> dict | None:
    """The newest "AEO drafts" issue the engine posted (aeo/drafts_issue.py): number, date, link, open drafts."""
    from . import drafts_issue
    batches = drafts_issue.load()
    if not batches:
        return None
    b = max(batches, key=lambda x: (str(x.get("updated") or x.get("date") or ""), x["issue"]))
    return {"issue": b["issue"], "date": b.get("date"), "updated": b.get("updated"),
            "url": f"https://github.com/{repo}/issues/{b['issue']}" if repo else "",
            "open": sum(1 for it in b.get("items") or [] if isinstance(it, dict) and it.get("state") == "open")}


def _applied() -> list[dict]:
    """data/control/applied.json: {"applied": [{id, at, applied, kind, target, decision, result}]} (aeo/control.py).
    A bare list of ids is tolerated too."""
    raw = _json(store.data("control", "applied.json"), None)
    rows = raw.get("applied") if isinstance(raw, dict) else raw
    out = []
    for v in rows if isinstance(rows, list) else []:
        if isinstance(v, dict) and v.get("id"):
            out.append({**v, "id": str(v["id"])})
        elif isinstance(v, (str, int)) and not isinstance(v, bool):
            out.append({"id": str(v)})
    return out


def _decisions() -> dict:
    """Owner decisions (control/decisions/<id>.json, plus the older control/decisions.json) split into pending
    (not yet applied by the engine) and the last 50 applied, newest first. Applied rows carry the engine's
    outcome (`applied` day, `result`) next to who decided."""
    from .control import decisions as all_decisions
    try:
        rows = [{**r, "id": str(r["id"])} for r in all_decisions()]
    except Exception:   # a broken decision file never breaks the dashboard
        rows = []
    by_id = {r["id"]: r for r in rows}
    applied = _applied()
    done = {a["id"] for a in applied}
    pending = [r for r in rows if r["id"] not in done]
    merged = [{**by_id.get(a["id"], {}), **a} for a in applied]
    newest = lambda r: (str(r.get("at") or ""), str(r.get("applied") or ""))
    return {"pending": sorted(pending, key=newest, reverse=True), "applied": sorted(merged, key=newest, reverse=True)[:50]}


def _control(sites: list[dict] | None = None) -> dict:
    """control/settings.json: pauses and per-site fix switches. "fixes" holds each switched site's effective list:
    the owner's deltas on top of sites.yaml (`sites`' auto_fix; v15, C25.2), the way control.apply_settings reads them.
    When sites.yaml could not be read (no auto_fix known for the site) the effective list is unknown: None, the site in
    "fixes_unknown" and its deltas in "fix_deltas" (review R4), never the enables alone."""
    from . import control as ctl
    raw = _json(store.path("control", "settings.json"), {}) or {}
    if not isinstance(raw, dict):
        raw = {}
    paused = [str(d) for d in raw.get("paused") or [] if isinstance(d, str)]
    fixes = raw.get("fixes") if isinstance(raw.get("fixes"), dict) else {}
    yaml = {str(s.get("domain")): list(s.get("auto_fix") or []) for s in sites or [] if "auto_fix" in s}
    out, unknown, given = {}, [], {}
    for k, v in fixes.items():
        if isinstance(v, (list, dict)) and str(k) not in yaml:
            out[str(k)] = None
            unknown.append(str(k))
            given[str(k)] = v
        elif isinstance(v, (list, dict)):
            try:
                out[str(k)] = ctl.effective(yaml.get(str(k), []), ctl.deltas(v, str(k), yaml.get(str(k), [])))
            except Exception:
                out[str(k)] = [str(f) for f in v] if isinstance(v, list) else []
    return {**raw, "paused": paused, "fixes": out, **({"fixes_unknown": sorted(unknown), "fix_deltas": given} if unknown else {})}


def _ai(conn: dict, ai: dict | None = None) -> dict:
    """The portfolio's AI setting: sites.yaml (Config.ai_record) when readable, else the doctor's last record."""
    rec = ai if isinstance(ai, dict) and ai else conn.get("ai") if isinstance(conn.get("ai"), dict) else {}
    return {"provider": str(rec.get("provider") or "auto"), "off": rec.get("off") is True,
            "decision": str(rec.get("decision") or ""), "label": "not used (owner decision)" if rec.get("off") is True else ""}


def _setup(conn: dict, sites: list[dict], ai: dict | None = None) -> dict:
    """Engine secrets the last run did not have and what each unlocks, from the doctor's record. Under the owner's
    no-AI decision (sites.yaml ai.provider none) the AI keys are "not used (owner decision)": never missing, never a
    step, whether or not one is set."""
    env = conn.get("secrets_in_this_run") if isinstance(conn.get("secrets_in_this_run"), dict) else {}
    ai = _ai(conn, ai)
    items = []
    for name, group, unlocks, flag in SECRET_INFO:
        state = env.get(name) if name in env else None
        item = {"secret": name, "group": group, "unlocks": unlocks, "set": state, "command": f"{SETUP_CMD} {flag}"}
        if ai["off"] and name in AI_KEYS:
            item.update(not_used=ai["label"], command="")
        items.append(item)
    wp = []
    per_site = conn.get("sites") if isinstance(conn.get("sites"), dict) else {}
    for s in sites:
        w = (per_site.get(s["domain"]) or {}).get("wordpress") if isinstance(per_site.get(s["domain"]), dict) else None
        if isinstance(w, dict) and w.get("secret"):
            wp.append({"site": s["domain"], "secret": w["secret"], "set": bool(w.get("set_in_this_run")),
                       "unlocks": f"The WordPress fixer and refresh publishing on {s.get('name') or s['domain']}",
                       "command": f"{SETUP_CMD} --only {w['secret']}"})
    missing = [i["secret"] for i in items if i["set"] is False and not i.get("not_used")] + [w["secret"] for w in wp if not w["set"]]
    drafting = conn.get("drafting") if isinstance(conn.get("drafting"), dict) else None
    if ai["off"]:
        drafting = {"available": False, "providers": [], "mode": "none", "not_used": "owner decision"}
    return {"checked": conn.get("checked") or None, "known": bool(env), "command": SETUP_CMD, "items": items, "wordpress": wp,
            "missing": missing, "ai_connected": False if ai["off"] else any(env.get(k) for k in AI_KEYS) if env else None,
            "ai": ai,
            "problems": [p for p in conn.get("problems") or [] if isinstance(p, dict)],
            # which AI provider drafts (doctor's llm.status() record): names and model ids only
            "drafting": drafting}


def _expand(field: str, lo: int, hi: int) -> set[int]:
    out: set[int] = set()
    for part in field.split(","):
        rng, _, step = part.partition("/")
        if rng == "*":
            a, b = lo, hi
        elif "-" in rng:
            a, b = (int(x) for x in rng.split("-", 1))
        else:
            a = b = int(rng)
        out.update(range(a, b + 1, int(step) if step else 1))
    return out


def _cron_times(cron: str, start: datetime, days: int) -> list[datetime]:
    """UTC run times of a 5-field cron expression from `start` over `days` days."""
    try:
        minute, hour, dom, month, dow = cron.split()
        mins, hours = sorted(_expand(minute, 0, 59)), sorted(_expand(hour, 0, 23))
        doms, months = _expand(dom, 1, 31), _expand(month, 1, 12)
        dows = {d % 7 for d in _expand(dow, 0, 7)}
    except ValueError:
        return []
    out = []
    for i in range(days + 1):
        d = (start + timedelta(days=i)).date()
        cron_dow = (d.weekday() + 1) % 7
        day_ok = d.day in doms and cron_dow in dows if dom == "*" or dow == "*" else (d.day in doms or cron_dow in dows)
        if not day_ok or d.month not in months:
            continue
        for h in hours:
            for m in mins:
                t = datetime(d.year, d.month, d.day, h, m, tzinfo=timezone.utc)
                if t >= start:
                    out.append(t)
    return out


# cli.resolve_slot with `--slot auto`: each slot runs once a local day, at the first wake-up from this hour, and the
# afternoon only after the morning (tests/test_review7_B.py holds these to resolve_slot)
AUTO_SLOTS = (("morning", 5), ("afternoon", 15))


def _auto_runs(crons: list[str], zone, now: datetime, steps) -> dict:
    """The schedule of the hourly self-deciding autopilot: the wake-ups that run a slot (the others find nothing
    due and exit), today's slot times and those runs over the next 14 days."""
    local_today = now.astimezone(zone).date()
    start = datetime(local_today.year, local_today.month, local_today.day, tzinfo=zone).astimezone(timezone.utc)
    by_day: dict[date, list[datetime]] = defaultdict(list)
    for t in sorted({t for cron in crons for t in _cron_times(cron, start, 15)}):
        by_day[t.astimezone(zone).date()].append(t)
    runs = []
    for _, ticks in sorted(by_day.items()):
        after = None
        for slot, hour in AUTO_SLOTS:
            t = next((t for t in ticks if t.astimezone(zone).hour >= hour and (after is None or t > after)), None)
            if t is None:
                break
            runs.append((t, slot))
            after = t
    wake = " + ".join(crons)
    slots = []
    for slot, hour in AUTO_SLOTS:
        t = next((t for t, s in runs if s == slot), None)
        if t:
            slots.append({"cron": wake, "slot": slot, "note": f"first hourly wake-up from {hour:02d}:00",
                          "utc": t.strftime("%H:%M"), "local": t.astimezone(zone).strftime("%H:%M")})
    nxt = []
    for t, slot in runs:
        if now <= t <= now + timedelta(days=14):
            lt = t.astimezone(zone)
            nxt.append({"at": t.isoformat(), "local": lt.strftime("%Y-%m-%d %H:%M"), "weekday": lt.strftime("%A"),
                        "slot": slot, "steps": steps(lt.date(), slot)})
    return {"mode": "auto", "wake": wake, "slots": slots, "next": nxt}


TICK_WORKFLOW = ".github/workflows/aeo-tick.yml"


def _tick(repo: str) -> dict | None:
    """The engine's own clock (aeo-tick.yml re-arms itself about hourly; its cron only restarts a broken chain).
    The tick writes no record the build can read, so its last run is not known here: the app links GitHub."""
    try:
        text = store.path(TICK_WORKFLOW).read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        return None
    crons = re.findall(r"^\s*-\s*cron:\s*[\"']([^\"']+)[\"']", text, re.M)
    return {"workflow": TICK_WORKFLOW, "url": f"https://github.com/{repo}/actions/workflows/{Path(TICK_WORKFLOW).name}" if repo else "",
            "rearm": crons[0] if crons else None}


def _schedule(cfg, tz: str, repo: str, now: datetime) -> dict:
    """The autopilot's slots, what runs in each by weekday, and the next two weeks of runs. `mode` is "cron" when
    each cron is a slot, "auto" when the crons only wake the self-deciding scheduler (`--slot auto`)."""
    try:
        text = store.path(WORKFLOW).read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        text = ""
    out = {"workflow": WORKFLOW, "url": f"https://github.com/{repo}/actions/workflows/{Path(WORKFLOW).name}" if repo else "",
           "timezone": tz, "mode": "cron", "wake": "", "slots": [], "week": [], "next": [],
           # the local hours from which each slot is due (wake.SLOT_HOURS): the app ages the last run against them
           "due": [{"slot": s, "hour": h} for s, h in AUTO_SLOTS], "tick": _tick(repo)}
    if not text:
        return out
    named = dict(re.findall(r"github\.event\.schedule\s*==\s*'([^']+)'\s*&&\s*'(\w+)'", text))
    try:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(tz)
    except Exception:
        zone = timezone.utc
    try:
        from .cli import due
    except Exception:
        due = None

    class _NoConfig:   # the cadence without sites.yaml: nothing site-specific is due
        sites: list = []
        fixes_for = staticmethod(lambda s: [])
        submit_for = staticmethod(lambda s: False)

    def steps(day: date, slot: str) -> list[str]:
        if due is None:
            return []
        try:
            return list(due(day, slot, cfg or _NoConfig()))
        except Exception:
            return []

    crons = re.findall(r"^\s*-\s*cron:\s*[\"']([^\"']+)[\"']\s*(?:#\s*(.*))?$", text, re.M)
    if crons and re.search(r"\bSLOT:[^\n]*'auto'|--slot[ =]auto\b", text):
        # the self-deciding scheduler (cli.resolve_slot): the crons only wake the engine, which runs each slot once
        out |= _auto_runs([c for c, _ in crons], zone, now, steps)
        crons = []
    for cron, note in crons:
        slot = named.get(cron) or ("afternoon" if "afternoon" in (note or "").lower() else "morning")
        times = _cron_times(cron, now.replace(hour=0, minute=0, second=0, microsecond=0), 1)
        local = times[0].astimezone(zone).strftime("%H:%M") if times else ""
        out["slots"].append({"cron": cron, "slot": slot, "note": (note or "").strip(), "utc": times[0].strftime("%H:%M") if times else "",
                             "local": local})
        for t in _cron_times(cron, now, 14):
            lt = t.astimezone(zone)
            out["next"].append({"at": t.isoformat(), "local": lt.strftime("%Y-%m-%d %H:%M"), "weekday": lt.strftime("%A"),
                                "slot": slot, "steps": steps(lt.date(), slot)})
    out["next"].sort(key=lambda r: r["at"])
    # one representative week (from the next Monday); the first Tuesday of a month adds the answerability pass
    monday = now.astimezone(zone).date() + timedelta(days=(7 - now.astimezone(zone).weekday()) % 7)
    slots = sorted({s["slot"] for s in out["slots"]}, key=lambda s: (s != "morning", s))
    for i in range(7):
        d = monday + timedelta(days=i)
        out["week"].append({"day": d.strftime("%A"), **{s: steps(d, s) for s in slots}})
    return out


def _activity(sites: list[dict], actions: list[dict], refreshes: list[dict], today: date) -> dict:
    """What the engine did in the last 7 days. None means the record does not exist (not zero)."""
    since = today - timedelta(days=6)
    fixes, fix_types, fix_seen = 0, Counter(), False
    for s in sites:
        hist = _json(store.data("fixes", f"{s['domain']}.json"), None)
        if isinstance(hist, list):
            fix_seen = True
            for r in hist:
                if isinstance(r, dict) and r.get("result") in ("live", "saved", "unverified") and (_day(r.get("date")) or date.min) >= since:
                    fixes += 1
                    fix_types[str(r.get("fix") or "")] += 1
    if not fix_seen:   # no history file yet: fall back to this week's fix logs
        for i in range(7):
            rows = _csv(store.path("reports", str(today - timedelta(days=i)), "fix-log.csv"))
            if rows:
                fix_seen = True
            for r in rows:
                if r.get("result") in ("live", "saved", "unverified"):
                    fixes += 1
                    fix_types[r.get("fix", "")] += 1
    bing, bing_seen = 0, False
    for s in sites:
        rows = _csv(store.data("bing", "submitted", f"{s['domain']}.csv"))
        if rows:
            bing_seen = True
        bing += sum(1 for r in rows if (_day(r.get("submitted")) or date.min) >= since)
    published = saved = None
    if store.data("refresh").is_dir():
        published = saved = 0
        for r in refreshes:
            res = r.get("result") if isinstance(r.get("result"), dict) else {}
            if r.get("status") == "published" and res.get("saved") is not False and (
                    (_day(res.get("date")) or _day(r.get("created")) or date.min) >= since):
                # v13: published = seen on the live page; a save the re-check did not see or could not read is "saved"
                if res.get("status") == "live":
                    published += 1
                else:
                    saved += 1
    return {"since": str(since), "fixes_saved": fixes if fix_seen else None, "fix_types": dict(fix_types),
            "bing_submitted": bing if bing_seen else None, "refreshes_published": published, "refreshes_saved": saved,
            "actions_closed": sum(1 for a in actions if a.get("status") == "done" and (_day(a.get("done")) or date.min) >= since),
            "actions_added": sum(1 for a in actions if (_day(a.get("added")) or date.min) >= since)}


def _weekly_drafts(repo: str, sites: list[dict], today: date) -> dict:
    """The latest weekly report draft per site from the last 7 days, and whether each was published since."""
    root = store.path("reports")
    if not root.exists():
        return {}
    days = sorted((p for p in root.iterdir() if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name)
                   and (_day(p.name) or date.min) >= today - timedelta(days=7)), key=lambda p: p.name)
    names = {s["domain"]: s.get("name") or s["domain"] for s in sites}
    latest: dict[str, tuple] = {}
    for d in days:
        for p in d.glob("weekly-draft-*.md"):
            latest[p.stem.removeprefix("weekly-draft-")] = (d, p)     # later days overwrite earlier ones
    if not latest:
        return {}
    out = []
    for domain, (d, p) in sorted(latest.items()):
        posted = "".join((x / "weekly.md").read_text(encoding="utf-8", errors="replace") for x in days
                         if x.name >= d.name and (x / "weekly.md").exists())
        out.append({"site": domain, "name": names.get(domain, domain), "date": d.name, "url": _gh(repo, f"reports/{d.name}/{p.name}"),
                    "published": f"## {domain}\n" in posted, "text": p.read_text(encoding="utf-8", errors="replace")[:8000]})
    return {"date": max(x["date"] for x in out), "drafts": out}


def _index_history(domain: str) -> list[list]:
    rows = _json(store.data("indexation", "history", f"{domain}.json"), []) or []
    out = [[r.get("date"), r.get("indexed"), r.get("total")] for r in rows if isinstance(r, dict) and r.get("date") and r.get("total")]
    return sorted(out)[-26:]


def _run_files() -> list[tuple[Path, dict]]:
    """Run summaries (C7), newest first: by day, then the summary's own `finished` time when it has one, then
    the file's modification time (a run's own file is newer than the checkout's), then the name. Only a file with
    a `steps` dict is a summary: the autopilot's attempt records (`<day>-<slot>.attempts.json`, or
    data/runs/attempts/) and anything else in the folder are not runs."""
    folder = store.data("runs")
    if not folder.is_dir():
        return []
    out = []
    for p in folder.glob("*.json"):
        if p.name.endswith(".attempts.json"):
            continue
        doc = _json(p, None)
        if isinstance(doc, dict) and isinstance(doc.get("steps"), dict):
            try:
                mtime = p.stat().st_mtime
            except OSError:
                mtime = 0.0
            out.append(((str(doc.get("day") or p.stem[:10]), str(doc.get("finished") or ""), mtime, p.name), p, doc))
    out.sort(key=lambda x: x[0], reverse=True)
    return [(p, doc) for _, p, doc in out]


def _run_errors(doc: dict) -> list[dict]:
    rows = doc.get("errors") if isinstance(doc.get("errors"), list) else []
    return [{"step": str(e.get("step") or ""), "site": str(e.get("site") or ""), "error": str(e.get("error") or "")[:300]}
            for e in rows if isinstance(e, dict)]


def _run_history(limit: int = 20) -> list[dict]:
    out = []
    for p, doc in _run_files()[:limit]:
        out.append({"name": p.stem, "day": doc.get("day", p.stem[:10]), "slot": doc.get("slot", ""),
                    "steps": list((doc.get("steps") or {}).keys()) if isinstance(doc.get("steps"), dict) else [],
                    "errors": len(_run_errors(doc)), "seconds": doc.get("seconds")})
    return out


RUN_LOOKBACK = 35   # days of summaries the failure banner reads: the longest cadence is monthly (answerability)


def _when(v) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _attempt_records() -> dict[str, dict]:
    """The autopilot's attempt records by "<day>-<slot>" (cli._attempt writes {n, at} as a slot starts, before any
    step), from data/runs/<day>-<slot>.attempts.json or data/runs/attempts/<day>-<slot>.json."""
    folder = store.data("runs")
    out: dict[str, dict] = {}
    for p in [*folder.glob("*.attempts.json"), *(folder / "attempts").glob("*.json")]:
        key = p.name.removesuffix(".json").removesuffix(".attempts")
        doc = _json(p, None)
        if isinstance(doc, dict) and re.fullmatch(r"\d{4}-\d{2}-\d{2}-[\w-]+", key):
            old = out.get(key)
            if old is None or str(doc.get("at") or "") > str(old.get("at") or ""):
                out[key] = doc
    return out


def _open_errors(files: list[tuple[Path, dict]], since: str) -> list[dict]:
    """Errors still open (C7), newest first: a step's error on a site stays until a newer summary ran that step
    on that site (a step-level error: ran that step) again. Each (step, site) counts once, from its newest run."""
    decided: set[tuple[str, str]] = set()
    out = []
    for p, doc in files:
        day = str(doc.get("day") or p.stem[:10])
        if day < since:
            break
        errors = _run_errors(doc)
        run = {"run": p.stem, "day": day, "slot": str(doc.get("slot") or "")}
        out += [e | run for e in errors if (e["step"], e["site"]) not in decided]
        for step, res in doc["steps"].items():
            decided.add((step, ""))
            if isinstance(res, dict):
                decided.update((step, str(k)) for k in res)
        decided.update((e["step"], e["site"]) for e in errors)
    return out


def _unfinished(files: list[tuple[Path, dict]], attempts: dict[str, dict], since: str) -> list[dict]:
    """Autopilot slots that started but wrote no summary (the run crashed or timed out): the slot's newest attempt
    is later than its summary, and no later day's summary of that slot exists. Newest first."""
    by_name = {p.stem: doc for p, doc in files}
    latest: dict[str, str] = {}
    for p, doc in files:
        slot, day = str(doc.get("slot") or ""), str(doc.get("day") or p.stem[:10])
        latest[slot] = max(latest.get(slot, ""), day)
    out = []
    for key, rec in attempts.items():
        day, slot = key[:10], key[11:]
        if day < since or latest.get(slot, "") > day:
            continue
        doc = by_name.get(key)
        if doc is not None:
            at, done = _when(rec.get("at")), _when(doc.get("finished"))
            if at is None or done is None or done >= at:
                continue
        out.append({"name": key, "day": day, "slot": slot, "attempts": rec.get("n"), "at": rec.get("at")})
    return sorted(out, key=lambda r: (r["day"], str(r["at"] or "")), reverse=True)


# the per-site switches of a step: off for a site, the step never runs there again (fix: no fixes; bing-submit: no submit)
STEP_SWITCH = {"fix": "fixes", "bing-submit": "submit"}


def _set_aside_why(e: dict, sites: dict[str, dict] | None, paused: set[str]) -> str:
    """Why an open per-site error can no longer be cleared by a run, or "": the engine skips a paused site, a site
    no longer in sites.yaml, and a step switched off for that site, so no later summary decides that (step, site)."""
    site = e["site"]
    if not site or "." not in site:   # a step-level error, or a key that is not a domain
        return ""
    if site in paused:
        return "paused"
    if sites is not None:
        if site not in sites:
            return "removed"
        switch = STEP_SWITCH.get(e["step"])
        if switch and not sites[site].get(switch):
            return "off"
    return ""


def _last_summary(sites: dict[str, dict] | None = None, paused: set[str] | frozenset = frozenset()) -> dict | None:
    """The dashboard's failure banner (C7): the newest run summary, the errors still open across the summaries of
    the last RUN_LOOKBACK days (a later clean run of another step never hides them) and the autopilot slots that
    started but wrote no summary. None without any summary or attempt record.

    `sites` ({domain: {"fixes", "submit"}}, None when sites.yaml could not be read) and `paused` set aside the errors
    no run will ever clear: on a paused site, a site removed from sites.yaml or a step switched off for that site.
    They leave `errors` (no red banner for work the engine will not redo) and are listed in `set_aside`."""
    files = _run_files()
    attempts = _attempt_records() if store.data("runs").is_dir() else {}
    days = [d for d in (_day(doc.get("day") or p.stem) for p, doc in files) if d] + [d for d in map(_day, attempts) if d]
    if not files and not attempts:
        return None
    since = str(max(days) - timedelta(days=RUN_LOOKBACK)) if days else ""
    errors, aside = [], []
    for e in _open_errors(files, since):
        why = _set_aside_why(e, sites, set(paused))
        if why:
            aside.append(e | {"why": why})
        else:
            errors.append(e)
    out = {"name": None, "day": None, "slot": "", "seconds": None, "finished": None}
    if files:
        p, doc = files[0]
        out = {"name": p.stem, "day": doc.get("day", p.stem[:10]), "slot": doc.get("slot", ""), "seconds": doc.get("seconds"),
               "finished": doc.get("finished")}
    return out | {"error_count": len(errors), "errors": errors[:40], "runs": len({e["run"] for e in errors}),
                  "unfinished": _unfinished(files, attempts, since), "set_aside": aside[:40]}


# ---------------- Google updates (C1) and quality signals (C4) ----------------

def _plus(day, n: int) -> str | None:
    d = _day(day)
    return str(d + timedelta(days=n)) if d else None


def _phase_local(today: date, updates: list[dict]) -> dict:
    """The C1 phase, computed here when aeo.modules.updates is not available: rolling out, then settling
    (complete, until end + 7 days), then pre-announced, else quiet."""
    ranked = [u for u in updates if u.get("kind") in ("core", "spam")]
    for u in ranked:
        start, end = _day(u.get("start")), _day(u.get("end"))
        if u.get("state") != "preannounced" and start and start <= today and (end is None or today <= end):
            return {"state": "rolling_out", "update": u.get("name"), "eval_from": _plus(end, 7) if end else None, "url": u.get("url")}
    for u in ranked:
        end = _day(u.get("end"))
        if u.get("state") == "complete" and end and end < today <= end + timedelta(days=7):
            return {"state": "settling", "update": u.get("name"), "eval_from": _plus(end, 7), "url": u.get("url")}
    for u in updates:
        if u.get("state") == "preannounced":
            return {"state": "preannounced", "update": u.get("name"), "eval_from": None, "url": u.get("url")}
    return {"state": "quiet", "update": None, "eval_from": None, "url": None}


def _phase(today: date, updates: list[dict]) -> dict:
    """aeo.modules.updates.phase_on (the one reading of data/google/updates.json); the local reading only when
    that module is missing or fails."""
    try:
        from .modules import updates as google_updates
        p = google_updates.phase_on(today)
        if isinstance(p, dict) and p.get("state"):
            name = p.get("update")
            return {"state": str(p["state"]), "update": name.get("name") if isinstance(name, dict) else name,
                    "eval_from": p.get("eval_from"), "url": p.get("url")}
    except Exception:
        pass
    return _phase_local(today, updates)


def _update_impact() -> list[dict]:
    """data/google/impact/<update-id>/<domain>.json: each site's clicks before and after a completed update."""
    root = store.data("google", "impact")
    out = []
    if not root.is_dir():
        return out
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        for p in sorted(folder.glob("*.json")):
            doc = _json(p, None)
            if not isinstance(doc, dict):
                continue
            pages = [r for r in doc.get("pages") or [] if isinstance(r, dict)]
            pages.sort(key=lambda r: -abs(_num(r.get("post_clicks")) - _num(r.get("pre_clicks"))))
            out.append({"update_id": folder.name, "update": doc.get("update") or folder.name, "site": doc.get("site") or p.stem,
                        "pre": doc.get("pre") if isinstance(doc.get("pre"), dict) else {},
                        "post": doc.get("post") if isinstance(doc.get("post"), dict) else {},
                        "change_pct": doc.get("change_pct"), "note": doc.get("note", ""), "pages": pages[:15]})
    return out


def _google(today: date) -> dict:
    """Update windows, the current phase, the newest Search Central changes and per-site impact.
    {} when the engine has not fetched anything yet (a missing file is "no data", never "quiet")."""
    doc = _json(store.data("google", "updates.json"), None)
    impact = _update_impact()
    if not isinstance(doc, dict) and not impact:
        return {}
    doc = doc if isinstance(doc, dict) else {}
    updates = [u for u in doc.get("updates") or [] if isinstance(u, dict) and u.get("name")]
    updates.sort(key=lambda u: str(u.get("start") or u.get("announced") or ""), reverse=True)
    docs = sorted((d for d in doc.get("docs") or [] if isinstance(d, dict) and d.get("title")),
                  key=lambda d: str(d.get("date") or ""), reverse=True)
    return {"fetched": doc.get("fetched"), "phase": _phase(today, updates) if doc else None,
            "updates": [{k: u.get(k) for k in ("id", "name", "kind", "state", "start", "end", "announced", "url")} for u in updates[:16]],
            "docs": [{k: d.get(k) for k in ("date", "title", "url", "source")} for d in docs[:5]], "impact": impact}


def _quality(sites: list[dict]) -> dict:
    """data/quality/<domain>.json per site (C4): site-level trust pages, the edit-velocity alert and the pages most
    exposed (commercial intent without first-hand evidence)."""
    out = {}
    for s in sites:
        q = _json(store.data("quality", f"{s['domain']}.json"), None)
        if not isinstance(q, dict) or not q:
            continue
        sig = q.get("site_signals") if isinstance(q.get("site_signals"), dict) else {}
        ev = q.get("edit_velocity") if isinstance(q.get("edit_velocity"), dict) else {}
        days = [d for d in ev.get("days") or [] if isinstance(d, dict) and d.get("date")]
        days.sort(key=lambda d: str(d["date"]))
        exposed = [r for r in q.get("exposed") or [] if isinstance(r, dict) and r.get("url")]
        out[s["domain"]] = {"day": q.get("day"), "site_signals": {str(k): v for k, v in sig.items()},
                            "edit_velocity": {"days": days[-60:], "max_share": ev.get("max_share"), "alert": ev.get("alert")} if ev else None,
                            "exposed": exposed[:60], "exposed_total": len(exposed)}
    return out


def _unlock(conn: dict, sites: list[dict], ai: dict | None = None) -> list[dict]:
    """The setup steps still open, most valuable first, each with what it unlocks and its command. A step is
    "missing" when the engine's last data check saw it unset and "unknown" when that check did not look. The Claude
    key is never a step under the owner's no-AI decision (sites.yaml ai.provider none)."""
    off = _ai(conn, ai)["off"]
    env = conn.get("secrets_in_this_run") if isinstance(conn.get("secrets_in_this_run"), dict) else {}
    per_site = conn.get("sites") if isinstance(conn.get("sites"), dict) else {}

    def secret(*names) -> bool | None:
        if not all(n in env for n in names):
            return None
        return all(bool(env[n]) for n in names)

    def helper() -> tuple[bool | None, str]:
        wp = [s for s in sites if s.get("wordpress")]
        if not wp and sites and all("wordpress" in s for s in sites):
            return True, ""            # sites.yaml has no WordPress site: nothing to install
        seen = {}
        for s in wp:
            entry = per_site.get(s["domain"]) if isinstance(per_site.get(s["domain"]), dict) else {}
            w = entry.get("wordpress") if isinstance(entry.get("wordpress"), dict) else {}
            h = w.get("helper", entry.get("helper"))
            if isinstance(h, dict):
                h = h.get("features", h.get("installed"))
            if isinstance(h, (list, tuple, set)):
                seen[s["domain"]] = {"keep_modified", "seo_meta"} <= {str(x) for x in h}
            elif isinstance(h, bool):
                seen[s["domain"]] = h
        if not seen:
            return None, f"{len(wp)} WordPress site{'s' if len(wp) != 1 else ''}; the last data check did not look for the helper" if wp else ""
        missing = [d for d, ok in seen.items() if not ok]
        return (not missing), (f"not installed on {len(missing)} of {len(seen)} WordPress sites checked" if missing else "")

    def bypass() -> tuple[bool | None, str]:
        """The token, or the crawler's fallback: where every site the runner cannot see is covered by Google's own
        fetch (crawl baseline `vantage.covered`, crawler.FALLBACK_COVERS), no bypass step is left to do."""
        token = secret("AEO_BYPASS_TOKEN")
        if token is True:
            return True, ""
        seen, open_, unknown = 0, [], []
        for s in sites:
            path = store.data("crawl", f"{s['domain']}.json")
            if not path.exists():
                continue          # never crawled: nothing recorded either way
            base = _json(path, {}) or {}
            v = base.get("vantage") if isinstance(base, dict) else None
            n = v.get("unverifiable_live") if isinstance(v, dict) else None
            if not isinstance(n, (int, float)):
                unknown.append(s["domain"])     # a crawl record without a vantage record: not known to be live
                continue
            seen += 1
            if n > 0 and v.get("covered") is not True:
                open_.append(s["domain"])
        if open_:
            return False, f"the runner cannot see {', '.join(open_)} and Google's own fetch does not cover it"
        if unknown:
            return token, f"no vantage record yet for {', '.join(unknown)}"
        # every site with a crawl record is seen live or covered by Google's fetch: nothing left to unlock
        return (True, "") if seen else (token, "")

    channels = [secret(*group) for group in DELIVERY]
    states = {
        "anthropic": (secret("ANTHROPIC_API_KEY"), ""),
        "helper": helper(),
        # one channel set is enough, and so is the "AEO inbox" issue the run writes with GitHub's own token (doctor's
        # `inbox`); "missing" only when the check saw every channel unset and no inbox
        "delivery": (True if True in channels or conn.get("inbox") is True
                     else False if channels and all(c is False for c in channels) else None, ""),
        "bypass": bypass(),
    }
    out = []
    for key, title, unlocks, commands in UNLOCKS:
        if off and key == "anthropic":
            continue
        ok, detail = states[key]
        if ok is True:
            continue
        out.append({"key": key, "title": title, "unlocks": unlocks, "commands": list(commands),
                    "state": "missing" if ok is False else "unknown", "detail": detail})
    return out


def _window_total(sites: list[dict], key: str) -> dict | None:
    """Portfolio sum of one 28-day window; the prior is None unless every contributing site has one."""
    rows = [s["search"].get(key) for s in sites if isinstance(s["search"].get(key), dict)]
    if not rows:
        return None
    field = "sessions" if key == "ai" else "clicks"
    priors = [r.get("prior") for r in rows]
    return {field: sum(r.get(field) or 0 for r in rows), "prior": sum(priors) if all(p is not None for p in priors) else None,
            "sites": len(rows), "end": max((r.get("end") or "") for r in rows) or None}


# ---------------- growth intelligence (payload key `intel`) ----------------
# Every field is optional: an absent source is {"status": "missing"} (or a null number), never a zero.
# Money stays in its own currency, clicks and sessions stay apart from money, and lists are capped.

INTEL_CAP = 10
INTEL_CADENCE = {"gsc": 5, "ga4": 3, "bing": 3, "url_inspection": 7, "publish_index": 1, "crawl": 1}
INTEL_SOURCES = ("gsc", "ga4", "bing", "url_inspection")
REVENUE_STATUS = ("measured", "not_tracked", "owner_set", "no_ga4", "missing")


def _fin(v):
    """A finite number (int when whole), or None: missing stays missing, never 0."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, str):
        try:
            v = float(v.strip())
        except ValueError:
            return None
    if not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return int(v) if float(v).is_integer() else round(float(v), 4)


def _txt(v, n: int = 240) -> str:
    return re.sub(r"\s+", " ", v).strip()[:n] if isinstance(v, str) else ""


def _first(doc: dict, *keys):
    for k in keys:
        if doc.get(k) not in (None, "", [], {}):
            return doc[k]
    return None


def _count(v) -> int | None:
    """A count given as a number or as the list itself."""
    if isinstance(v, list):
        return len(v)
    n = _fin(v)
    return int(n) if n is not None and n >= 0 else None


def _intel_priorities(plan: dict | None, rows: list[dict], sites: list[dict]) -> dict:
    """Where plan_revenue_top comes from; the rows stay in `plan_revenue_top` (one copy in data.json). A row
    without a value_basis is owner_set only when its value_per_visit is the one sites.yaml sets for its site."""
    if not isinstance(plan, dict) or "revenue_top" not in plan:
        return {"status": "missing", "key": "plan_revenue_top"}
    vpv = {s["domain"]: s.get("value_per_visit") for s in sites}
    for r in rows:
        if not _txt(r.get("value_basis"), 20):
            r["value_basis"] = ("owner_set" if r.get("value_per_visit") is not None and r.get("value_per_visit") == vpv.get(r.get("site"))
                                else "unknown")
    vs = plan.get("value_sites")
    return {"status": "ok", "key": "plan_revenue_top", "updated": plan.get("updated"), "rows": len(rows),
            "value_sites": [d for d in vs if isinstance(d, str)] if isinstance(vs, list) else None}


def _revenue_row(doc) -> dict:
    """One site's data/revenue/<domain>.json, mapped defensively (unknown keys ignored)."""
    if not isinstance(doc, dict) or not doc:
        return {"status": "missing"}
    st = doc.get("status")
    out = {"status": st if st in REVENUE_STATUS else "unknown"}
    cur = _txt(doc.get("currency"), 8).upper()
    if cur:
        out["currency"] = cur
    per = doc.get("period") if isinstance(doc.get("period"), dict) else doc
    start, end = _day(per.get("start")), _day(per.get("end"))
    if start or end:
        out["period"] = {"start": str(start) if start else None, "end": str(end) if end else None}
    att = doc.get("attribution")
    if isinstance(att, dict):
        att = ", ".join(f"{k} {v}" for k, v in att.items() if _scalar(v) and v not in (None, ""))
    if _txt(att, 160):
        out["attribution"] = _txt(att, 160)
    org = doc.get("organic") if isinstance(doc.get("organic"), dict) else {}   # aeo/modules/revenue.py writes organic.{sessions,revenue}
    sessions = _fin(doc.get("organic_sessions") if doc.get("organic_sessions") is not None else org.get("sessions"))
    rev = doc.get("organic_revenue") if doc.get("organic_revenue") is not None else org.get("revenue")
    total = None
    if isinstance(rev, dict):
        parts = {k: v for k, v in rev.items() if k != "total"}
        by = {_txt(k, 40): _fin(v) for k, v in parts.items() if _fin(v) is not None}
        total = _fin(rev.get("total"))
        if total is None and by and len(by) == len(parts):      # one currency, every part known: a real total
            total = _fin(sum(by.values()))
        if by:
            out["revenue_by_type"] = dict(list(by.items())[:8])
    else:
        total = _fin(rev)
    rpv = _fin(doc.get("revenue_per_organic_visit"))
    if rpv is None and total is not None and sessions:
        rpv, out["rpv_computed"] = _fin(round(total / sessions, 4)), True
    out.update({"organic_sessions": sessions, "organic_revenue": total, "revenue_per_organic_visit": rpv})
    gaps = []
    for g in doc.get("tracking_gaps") or [] if isinstance(doc.get("tracking_gaps"), list) else []:
        text = _txt(g) if isinstance(g, str) else _txt(_first(g, "text", "gap", "issue")) if isinstance(g, dict) else ""
        if text:
            gaps.append({"text": text, **({"fix": _txt(_first(g, "fix", "action"))} if isinstance(g, dict) and _first(g, "fix", "action") else {}),
                         **({"key": _txt(g.get("key"), 60)} if isinstance(g, dict) and g.get("key") else {})})
    if gaps:
        out["tracking_gaps"] = gaps[:INTEL_CAP]
    if _day(doc.get("updated")):
        out["updated"] = str(_day(doc.get("updated")))
    return out


def _revenue_rollup(per_site: dict[str, dict]) -> list[dict]:
    """Measured revenue per currency. Different currencies are never added; a site whose revenue or sessions
    are missing is listed in `left_out`, not counted as zero."""
    groups: dict[str, dict] = {}
    for d, r in per_site.items():
        if r.get("status") != "measured" or not r.get("currency"):
            continue
        g = groups.setdefault(r["currency"], {"currency": r["currency"], "sites": [], "left_out": [], "organic_sessions": 0,
                                              "organic_revenue": 0, "periods": set()})
        if r.get("organic_revenue") is None or not r.get("organic_sessions"):
            g["left_out"].append(d)
            continue
        g["sites"].append(d)
        g["organic_sessions"] += r["organic_sessions"]
        g["organic_revenue"] += r["organic_revenue"]
        p = r.get("period") or {}
        g["periods"].add((p.get("start"), p.get("end")))
    out = []
    for c in sorted(groups):
        g = groups[c]
        periods = g.pop("periods")
        starts = [s for s, _ in periods if s]
        ends = [e for _, e in periods if e]
        out.append({**g, "organic_revenue": _fin(round(g["organic_revenue"], 2)) if g["sites"] else None,
                    "organic_sessions": g["organic_sessions"] if g["sites"] else None,
                    "revenue_per_organic_visit": _fin(round(g["organic_revenue"] / g["organic_sessions"], 4)) if g["organic_sessions"] else None,
                    "start": min(starts) if starts else None, "end": max(ends) if ends else None, "periods_differ": len(periods) > 1})
    return out


def _fold(c: Counter, n: int, rest: str) -> dict:
    """The n largest entries, the remainder summed under `rest`: a channel left out is never read as 0."""
    top = c.most_common()
    out = dict(top[:n])
    if len(top) > n:
        out[rest] = out.get(rest, 0) + sum(v for _, v in top[n:])
    return out


def _src_state(entry, today: date, fallback_end: date | None = None) -> dict:
    """{status, end, age_days} of one data source; age counted to the build day, not the doctor's check."""
    e = entry if isinstance(entry, dict) else {}
    end = _day(e.get("end")) or fallback_end
    if not end:
        return {"status": "missing"}
    st = e.get("status") if e.get("status") in ("ok", "stale", "missing", "error") else "ok"
    return {"status": st, "end": str(end), "age_days": max(0, (today - end).days)}


def _fresh(state: dict, cadence: int) -> dict:
    age = state.get("age_days")
    return {**state, "cadence_days": cadence, "stale": (age > cadence) if age is not None else None}


def _doctor_freshness(conn: dict, domain: str) -> dict:
    """The doctor's own freshness verdicts when connections.json carries them (preferred), keyed like ours."""
    site = (conn.get("sites") or {}).get(domain) if isinstance(conn.get("sites"), dict) else None
    raw = (site or {}).get("freshness") if isinstance(site, dict) else None
    if not isinstance(raw, dict):
        top = conn.get("freshness")
        raw = top.get(domain) if isinstance(top, dict) else None
    out = {}
    for k, v in (raw or {}).items() if isinstance(raw, dict) else []:
        if isinstance(v, dict):
            out[str(k).replace("-", "_")] = v
    return out


def _intel_site(s: dict, today: date, conn: dict) -> tuple[dict, dict]:
    """(channels, freshness) for one site."""
    d = s["domain"]
    folder = store.data("search", d)
    meta = _meta(folder, d)
    mend = lambda k, *f: max([x for x in (_day((meta.get(k) or {}).get(n)) for n in f) if x], default=None) if isinstance(meta.get(k), dict) else None
    cs = (conn.get("sites") or {}).get(d) if isinstance(conn.get("sites"), dict) else None
    cs = cs if isinstance(cs, dict) else {}
    src_path = folder / "ga4_sources.csv"
    src = _csv(src_path)
    sources = {"gsc": _src_state(cs.get("gsc"), today, mend("gsc", "end")),
               "ga4": _src_state(cs.get("ga4"), today, mend("ga4", "end") if src else None),
               "bing": _src_state(cs.get("bing"), today, mend("bing", "end", "crawl_end")),
               "url_inspection": _src_state(cs.get("url_inspection"), today)}
    days = []
    try:
        days = [x for x in (_day(p.stem) for p in store.data("answers", d).glob("*.jsonl")) if x and x <= today]
    except OSError:
        pass
    sources["answers"] = {"status": "ok", "end": str(max(days)), "age_days": (today - max(days)).days} if days else {"status": "missing"}

    if src:
        by_ch, ai = Counter(), Counter()
        for r in src:
            n = int(_num(r.get("sessions")))
            by_ch[_txt(r.get("channel"), 40) or "Unassigned"] += n
            if is_ai_row(r):
                ai[_txt(r.get("source"), 60) or "(not set)"] += n
        ga = meta.get("ga4") if isinstance(meta.get("ga4"), dict) else {}
        ga4 = {"status": "ok", "start": str(_day(ga.get("start"))) if _day(ga.get("start")) else None, "end": sources["ga4"].get("end"),
               "sessions": sum(by_ch.values()), "by_channel": _fold(by_ch, 20, "Other channels"), "ai_sessions": sum(ai.values()),
               "ai_sources": [{"source": k, "sessions": n} for k, n in ai.most_common(8)]}
    elif src_path.exists() and sources["ga4"]["status"] != "missing":
        # GA4 is connected and the pull wrote the file, but GA4 returned no rows: no sessions recorded, not missing data
        ga = meta.get("ga4") if isinstance(meta.get("ga4"), dict) else {}
        ga4 = {"status": "empty", "start": str(_day(ga.get("start"))) if _day(ga.get("start")) else None, "end": sources["ga4"].get("end"),
               "sessions": 0}
    else:
        ga4 = {"status": "missing"}
    channels = {"ga4": ga4, "sources": sources}

    fresh = {k: _fresh(sources[k], INTEL_CADENCE[k]) for k in INTEL_SOURCES}
    pub = _json(store.data("publish", f"{d}.json"), {}) or {}
    fresh["publish_index"] = _fresh(_src_state({"end": pub.get("last_run")} if isinstance(pub, dict) else {}, today), INTEL_CADENCE["publish_index"])
    cr = _json(store.data("crawl", f"{d}.json"), {}) or {}
    fresh["crawl"] = _fresh(_src_state({"end": cr.get("updated")} if isinstance(cr, dict) else {}, today), INTEL_CADENCE["crawl"])
    for k, v in _doctor_freshness(conn, d).items():      # the doctor's verdict wins; gaps filled from its own end date
        end = _day(v.get("end"))
        age = _fin(v.get("age_days"))
        age = int(age) if age is not None else (max(0, (today - end).days) if end else None)
        cad = _fin(_first(v, "cadence_days", "expected_days", "cadence"))
        cad = int(cad) if cad is not None else INTEL_CADENCE.get(k)
        stale = v.get("stale") if isinstance(v.get("stale"), bool) else ((age > cad) if age is not None and cad is not None else None)
        st = v.get("status") if v.get("status") in ("ok", "stale", "missing", "error") else ("missing" if not end and age is None else "ok")
        fresh[k] = {"status": st, "end": str(end) if end else None, "age_days": age, "cadence_days": cad, "stale": stale, "basis": "doctor"}
    return channels, fresh


def _intel_gaps(d: str, channels: dict, revenue: dict) -> list[dict]:
    """Tracking gaps for one site: the revenue module's, GA4's own absence, the monetize module's affiliate-click
    hints and the GA4 affiliate export. One finding is listed once (shared keys), whatever reports it."""
    gaps, seen = [], {}
    # the revenue module's keys for findings this view also measures itself: listed once, the measured text wins
    alias = {"no_affiliate_click_events": "affiliate_events_missing", "no_ga4": "ga4_missing"}

    def gap(source: str, text: str, fix: str = "", key: str = ""):
        k = alias.get(key, key) or source + ":" + text.lower()
        row = {"source": source, "text": text, **({"fix": fix} if fix else {})}
        if not text:
            return
        if k in seen:
            if source != "revenue" and gaps[seen[k]]["source"] == "revenue":
                gaps[seen[k]] = row        # GA4's own export carries the counts and the dates
        elif len(gaps) < INTEL_CAP:
            seen[k] = len(gaps)
            gaps.append(row)

    for g in revenue.get("tracking_gaps") or []:
        gap("revenue", g["text"], g.get("fix", ""), g.get("key", ""))
    connected = channels["sources"]["ga4"]["status"] != "missing" or channels["ga4"]["status"] != "missing"
    if not connected:
        gap("ga4", "No GA4 data for this site, so organic sessions, AI-assistant sessions, affiliate clicks and revenue per visit are unmeasured",
            "add the GA4 property to ga4_properties in sites.yaml, give the service account in GSC_SERVICE_ACCOUNT_JSON Viewer access, "
            "then run python -m aeo pull", "ga4_missing")
    ga = channels["ga4"]
    if ga["status"] == "empty":
        gap("ga4", f"GA4 is connected but recorded no sessions ({ga.get('start') or '?'} to {ga.get('end') or '?'}): the GA4 tag may be missing "
            "from the site, or ga4_properties names the wrong property",
            "check the site's stream in GA4 Admin > Data streams receives data, then run python -m aeo pull", "ga4_no_sessions")
        return gaps     # click and revenue gaps on top of no sessions at all would count one cause twice
    mon = _json(store.data("monetize", f"{d}.json"), {}) or {}
    if isinstance(mon, dict):
        for t in mon.get("tracking") or [] if isinstance(mon.get("tracking"), list) else []:
            text = _txt(t) if isinstance(t, str) else _txt(_first(t, "issue", "text")) if isinstance(t, dict) else ""
            gap("monetize", text, _txt(_first(t, "action", "fix")) if isinstance(t, dict) else "", _txt(t.get("key"), 60) if isinstance(t, dict) else "")
        aff = mon.get("affiliate_clicks") if isinstance(mon.get("affiliate_clicks"), dict) else {}
        sess = _fin(aff.get("sessions"))
        if aff.get("tracked") is False and sess:
            gap("monetize", f"GA4 recorded 0 outbound link clicks ({aff.get('start') or '?'} to {aff.get('end') or '?'}) on pages with {sess:,} sessions",
                "GA4 Admin > Data streams > Enhanced measurement: switch on Outbound clicks, then check DebugView", "affiliate_events_missing")
        n = _count(aff.get("redirect_unmeasured_count"))
        if n:
            gap("monetize", f"{n} high-session page(s) send affiliate clicks through same-site redirects GA4 does not attribute",
                "send an explicit affiliate_click event from the redirect and validate it in GA4", "redirect_unmeasured")
    # ga4_affiliate.csv (aeo/searchdata.py): outbound_clicks 0 in its meta means GA4 does not measure the clicks
    aff_rows = _csv(store.data("search", d, "ga4_affiliate.csv"))
    meta = _meta(store.data("search", d), d)
    am = meta.get("ga4_affiliate") if isinstance(meta, dict) and isinstance(meta.get("ga4_affiliate"), dict) else None
    window = f" ({am.get('start') or '?'} to {am.get('end') or '?'})" if am else ""
    clicks = sum(int(_num(r.get("clicks"))) for r in aff_rows)
    per_page: dict[str, int] = {}
    for r in aff_rows:   # a page's sessions repeat on each of its rows: once per page
        per_page[r.get("page") or ""] = max(per_page.get(r.get("page") or "", 0), int(_num(r.get("sessions"))))
    pages, sess = len(per_page), sum(per_page.values())
    on = f" on {pages} page{'s' if pages != 1 else ''} with {sess:,} sessions" if pages else ""
    outbound = _fin(am.get("outbound_clicks")) if am else None
    if am and outbound == 0:
        gap("ga4_affiliate", f"GA4 recorded 0 outbound link clicks{window}{on}: outbound-click measurement is off or not firing",
            "GA4 Admin > Data streams > Enhanced measurement: switch on Outbound clicks, then check DebugView", "affiliate_events_missing")
    elif aff_rows and clicks == 0 and outbound:
        gap("ga4_affiliate", f"GA4 measures {outbound:,} outbound click{'' if outbound == 1 else 's'}{window} but 0 to an affiliate host{on}: same-site redirect links "
            "(/go/) are invisible to GA4, or these pages carry no affiliate links",
            "send an explicit affiliate_click event (with link_domain) from the redirect, or link to the network directly",
            "affiliate_clicks_unattributed")
    elif aff_rows and clicks == 0:
        gap("ga4_affiliate", f"GA4's affiliate export shows 0 affiliate clicks{window}{on}: the click event is missing or not firing",
            "GA4 Admin > Data streams > Enhanced measurement: switch on Outbound clicks (or send an affiliate_click event), then check DebugView",
            "affiliate_events_missing")
    elif aff_rows and not any(_txt(r.get("link_domain")) for r in aff_rows):
        gap("ga4_affiliate", f"GA4 counts {clicks:,} clicks{window} but no link_domain, so no click can be tied to an affiliate network",
            "send link_domain with the click event (GA4's outbound click event does), then run python -m aeo pull", "affiliate_link_domain_missing")
    elif not aff_rows and not am and connected:
        gap("ga4_affiliate", "No GA4 affiliate-click export (ga4_affiliate.csv) yet",
            "run python -m aeo pull with GSC_SERVICE_ACCOUNT_JSON set", "affiliate_export_missing")
    return gaps


def _intel_geo(doc) -> dict | None:
    """One site's data/geo/<domain>.json, mapped defensively; None when the file is absent."""
    if not isinstance(doc, dict) or not doc:
        return None
    pages = []
    cited = _first(doc, "citation_evidence", "cited_pages", "evidence_pages", "citations") or []
    if isinstance(cited, dict):          # geo.py writes {status, sessions, pages: [...], ...}
        cited = cited.get("pages") or []
    for p in cited if isinstance(cited, list) else []:
        if not isinstance(p, dict) or not isinstance(p.get("url"), str):
            continue
        srcs = p.get("sources")
        if isinstance(srcs, dict):       # {source: sessions}, most first
            srcs = [k for k, _ in sorted(srcs.items(), key=lambda kv: -(_fin(kv[1]) or 0))]
        srcs = srcs if isinstance(srcs, list) else []
        pages.append({"url": p["url"][:300], "sessions": _fin(p.get("sessions")),
                      "sources": [x for x in (_txt(s, 60) if isinstance(s, str) else _txt(_first(s, "source", "name", "engine"), 60)
                                              if isinstance(s, dict) else "" for s in srcs) if x][:5]})
        if len(pages) >= INTEL_CAP:
            break
    acts = []
    for a in _first(doc, "actions", "top_actions") or []:
        if not isinstance(a, dict) or not _txt(_first(a, "title", "action")):
            continue
        imp = _first(a, "est_impact", "impact", "estimate", "est")
        conf = _first(a, "confidence", "conf")
        eff = _first(a, "effort", "effort_weeks")
        if a.get("effort") in (None, "") and _fin(eff) is not None:
            eff = f"{_fin(eff)} week{'' if _fin(eff) == 1 else 's'}"
        acts.append({"title": _txt(_first(a, "title", "action"), 200), "evidence": _txt(a.get("evidence"), 240),
                     "est_impact": _fin(imp) if _fin(imp) is not None else _txt(imp, 80) or None,
                     "impact_unit": _txt(_first(a, "impact_unit", "unit", "metric"), 40) or None,
                     "confidence": _fin(conf) if _fin(conf) is not None else _txt(conf, 20) or None,
                     "effort": _fin(eff) if _fin(eff) is not None else _txt(eff, 40) or None,
                     "owner": _txt(a.get("owner"), 40) or None,
                     "url": (_first(a, "url", "page") or "")[:300] if isinstance(_first(a, "url", "page"), str) else None})
        if len(acts) >= INTEL_CAP:
            break
    counts = doc.get("counts") if isinstance(doc.get("counts"), dict) else {}

    def pick(*keys):   # an empty list is a count of 0; an absent key stays None
        for src in (counts, doc):
            for k in keys:
                if k in src and src[k] is not None:
                    return _count(src[k])
        return None

    def section(name, field):   # geo.py's own sections: {section: {field: n}}
        s = doc.get(name)
        return _fin(s.get(field)) if isinstance(s, dict) else None
    fan = doc.get("query_fanout") if isinstance(doc.get("query_fanout"), dict) else {}
    fan_pages = [p for p in fan.get("pages") or [] if isinstance(p, dict)]
    fan_total = sum(_fin(p.get("not_seen_total")) or 0 for p in fan_pages) if fan_pages else None
    return {"updated": str(_day(doc.get("updated"))) if _day(doc.get("updated")) else None,
            "citation_pages": pages, "actions": acts,
            "fan_out_gaps": first_not_none(pick("fan_out_gaps", "query_fan_out_gaps", "fanout_gaps"), fan_total),
            "entity_conflicts": first_not_none(pick("entity_conflicts", "conflicts"), section("entity_consistency", "conflicts")),
            "first_hand_missing": first_not_none(pick("first_hand_missing", "pages_lacking_first_hand", "no_first_hand"),
                                                 section("original_evidence", "listed"))}


def first_not_none(*values):
    return next((v for v in values if v is not None), None)


AI_VIS_STATUS = ("measured", "too_few", "missing")
LOSS_STATUS = ("evaluated", "held", "not_evaluable", "missing")   # geo.py losses_status
INDEX_STATES = ("indexed", "not_indexed", "unknown")


def _period(v) -> dict | None:
    if not isinstance(v, dict):
        return None
    s, e = _day(v.get("start")), _day(v.get("end"))
    return {"start": str(s) if s else None, "end": str(e) if e else None} if s or e else None


def _flag(v) -> bool | None:
    return v if isinstance(v, bool) else None


def _ai_visibility(doc) -> dict:
    """data/geo/<domain>.json `ai_visibility` (docs contract B: AI-assistant sessions, page eligibility, Bing AI
    citations, losses), checked and capped for data.json. Absent or unreadable is {"status": "missing"}; a count the
    file lacks stays None, never 0. Sessions are never added to clicks or money."""
    v = doc.get("ai_visibility") if isinstance(doc, dict) else None
    if not isinstance(v, dict) or not v:
        return {"status": "missing"}
    rows = lambda x: [r for r in x if isinstance(r, dict)] if isinstance(x, list) else []   # noqa: E731
    url = lambda r: r["url"][:300] if isinstance(r.get("url"), str) and r["url"] else None   # noqa: E731
    pages = []
    for p in rows(v.get("pages")):
        if url(p) and len(pages) < 20:
            gi = p.get("google_index")
            pages.append({"url": url(p), "sessions": _count(p.get("sessions")),
                          "sources": [_txt(s, 60) for s in (p.get("sources") or []) if isinstance(s, str) and _txt(s, 60)][:5]
                          if isinstance(p.get("sources"), list) else [],
                          "google_index": gi if gi in INDEX_STATES else "unknown", "google_verdict": _txt(p.get("google_verdict"), 80) or None,
                          "bing_ai_citations": _count(p.get("bing_ai_citations")), "answer_first": _flag(p.get("answer_first")),
                          "crawlers_ok": _flag(p.get("crawlers_ok"))})
    el = v.get("eligible") if isinstance(v.get("eligible"), dict) else {}
    b = v.get("bing_ai") if isinstance(v.get("bing_ai"), dict) else {}
    bing = {"status": "measured" if b.get("status") == "measured" else "missing", "period": _period(b.get("period")),
            "citations": _count(b.get("citations")),
            "pages": [{"url": url(r), "citations": _count(r.get("citations"))} for r in rows(b.get("pages")) if url(r)][:10],
            "queries": [{"query": _txt(r.get("query"), 120), "citations": _count(r.get("citations"))}
                        for r in rows(b.get("queries")) if _txt(r.get("query"), 120)][:10]}
    if _txt(b.get("hint"), 200):
        bing["hint"] = _txt(b.get("hint"), 200)      # optional: how to drop the AI Performance CSV in, when the GEO step says
    losses = [{"url": url(r), "prior": _count(r.get("prior")), "recent": _count(r.get("recent")), "note": _txt(r.get("note"), 200)}
              for r in rows(v.get("losses")) if url(r)][:10]
    return {"status": v.get("status") if v.get("status") in AI_VIS_STATUS else "missing",
            "period": _period(v.get("period")), "prior": _period(v.get("prior")),
            "sessions": _count(v.get("sessions")), "prior_sessions": _count(v.get("prior_sessions")),
            "by_source": [{"source": _txt(r.get("source"), 60), "sessions": _count(r.get("sessions")), "prior": _count(r.get("prior"))}
                          for r in rows(v.get("by_source")) if _txt(r.get("source"), 60)][:10],
            "pages": pages,
            "eligible": {"checked": _count(el.get("checked")), "eligible": _count(el.get("eligible"))} if el else None,
            "bing_ai": bing,
            "losses": losses,
            # whether losses could be judged at all: [] alone would read as "nothing lost" while held or missing. A file
            # from before the status was written counts as evaluated only when it lists a loss.
            "losses_status": v["losses_status"] if v.get("losses_status") in LOSS_STATUS else "evaluated" if losses else "missing",
            "losses_reason": _txt(v.get("losses_reason"), 200) or None,
            "updated": str(_day(v.get("updated"))) if _day(v.get("updated")) else None}


COORD_KINDS = ("bing", "indexnow", "inspect", "edit")
COORD_OVERLAPS = ("submitted_by_both", "inspected_by_both_7d", "posts_edited_by_both", "posts_edited_by_both_3d", "window_days")


def _intel_coord(doc) -> dict:
    """One site's data/coord/report/<domain>.json (aeo/coord.py report), compact for data.json: per-sibling `by_repo`
    counts are left out. Missing when the file is absent or unreadable; a count the report lacks stays None."""
    if not isinstance(doc, dict) or not isinstance(doc.get("siblings"), dict):
        return {"status": "missing"}
    kinds = lambda v: [k for k in COORD_KINDS if isinstance(v, list) and k in v]   # noqa: E731
    repos = lambda v: [_txt(r, 80) for r in v if _txt(r, 80)][:8] if isinstance(v, list) else []   # noqa: E731
    sib = {}
    for repo, s in doc["siblings"].items():
        if _txt(repo, 80) and isinstance(s, dict) and len(sib) < 8:
            sib[_txt(repo, 80)] = {"state": s.get("state") if s.get("state") in ("ok", "none", "unknown") else "unknown",
                                   "claims": _count(s.get("claims")), "covers": kinds(s.get("covers")),
                                   "acts": kinds(s.get("acts")), "note": _txt(s.get("note"), 200)}
    o = doc.get("overlaps") if isinstance(doc.get("overlaps"), dict) else {}
    it = doc.get("inspect_today") if isinstance(doc.get("inspect_today"), dict) else {}
    used = it.get("used") if isinstance(it.get("used"), dict) else {}
    un = doc.get("unknown") if isinstance(doc.get("unknown"), dict) else {}
    return {"status": "ok", "day": str(_day(doc.get("day"))) if _day(doc.get("day")) else None, "siblings": sib,
            "overlaps": {k: _count(o.get(k)) for k in COORD_OVERLAPS},
            # v17 (C26.G): who acted first on each shared address; absent in reports written before v17
            "direction": {k: {d: _count((v or {}).get(d)) for d in ("we_duplicated_them", "they_duplicated_us", "same_day")}
                          for k, v in (o.get("direction") or {}).items() if k in COORD_OVERLAPS and isinstance(v, dict)}
                         if isinstance(o.get("direction"), dict) else None,
            "inspect_today": {"left": _count(it.get("left")),
                              "used": {_txt(r, 80): _count(n) for r, n in list(used.items())[:8] if _txt(r, 80) and _count(n) is not None},
                              "unknown": repos(it.get("unknown"))},
            "unknown": {k: repos(un.get(k)) for k in COORD_KINDS}}


def _intel(sites: list[dict], today: date, connections: dict | None = None, plan: dict | None = None,
           revenue_top: list[dict] | None = None) -> dict:
    """The Growth intelligence payload. collect() passes the connections and the plan portfolio it already read."""
    conn = connections if isinstance(connections, dict) else (_json(store.data("connections.json"), {}) or {})
    conn = conn if isinstance(conn, dict) else {}
    if plan is None and revenue_top is None:
        plan = _json(store.data("plan", "portfolio.json"), None)
        plan = plan if isinstance(plan, dict) else None
        revenue_top = [r for r in ((plan or {}).get("revenue_top") or []) if isinstance(r, dict)][:30]
    revenue, channels, freshness, tracking, geo, coord = {}, {}, {}, {}, {}, {}
    for s in sites:
        d = s["domain"]
        rev = _revenue_row(_json(store.data("revenue", f"{d}.json"), None))
        if s.get("value_per_visit") is not None:
            rev["owner_value_per_visit"] = s["value_per_visit"]   # sites.yaml, no currency stated
        revenue[d] = rev
        channels[d], freshness[d] = _intel_site(s, today, conn)
        tracking[d] = _intel_gaps(d, channels[d], rev)
        g = _intel_geo(_json(store.data("geo", f"{d}.json"), None))
        geo[d] = g if g is not None else {"status": "missing"}
        coord[d] = _intel_coord(_json(store.data("coord", "report", f"{d}.json"), None))
    return {"priorities": _intel_priorities(plan, revenue_top or [], sites),
            "revenue": {"sites": revenue, "rollup": _revenue_rollup(revenue)},
            "channels": channels, "freshness": freshness, "tracking_gaps": tracking, "geo": geo, "coord": coord,
            "cadence_days": dict(INTEL_CADENCE)}


def _bloat_patterns(domain: str) -> dict:
    """Index-bloat report from Bing's crawl issues (aeo/bloat.py, C26.F): 404/410 evidence only, static files and
    WordPress internals never a pattern, report only."""
    from . import bloat
    return bloat.summarize(domain)


def _outcomes(sites: list[dict], actions: list[dict], today: date) -> dict:
    """C26.H: verification rate, failures and rollbacks, autonomous completion, owner intervention, 7/28/90-day
    windows. A source that cannot be read is reported missing, never as zero."""
    from . import outcomes
    try:
        return outcomes.portfolio([s["domain"] for s in sites], actions, today)
    except Exception as exc:   # the dashboard is built whatever one reader does
        return {"error": f"{type(exc).__name__}: {exc}"[:200]}


def _writes(sites: list[dict], today) -> dict:
    """v25 (C36): per WordPress site, what the engine may write now: free write slots (limits.free_slots, the day the
    first frees when none), the day's slot allocation (data/budget), other writers' re-dating (data/churn, a line the
    app shows as written) and the internal links pointing at noindexed pages (a report, never an unlink)."""
    from . import allocation, churn, limits
    out: dict = {}
    for s in sites:
        d = s.get("domain")
        if not d or s.get("wordpress") is False:
            continue
        try:
            doc = churn.read(d)
            ps = _json(store.data("pagestate", f"{d}.json"), {}) or {}
            out[d] = {"budget": limits.free_slots(d), "allocation": allocation.summary(d, today),
                      "churn": doc, "churn_line": churn.text(doc),
                      "links_to_noindexed": ps.get("links_to_noindexed") if isinstance(ps, dict) else None}
        except Exception as exc:  # noqa: BLE001 - one unreadable site never stops the build
            out[d] = {"error": type(exc).__name__}
    return out


def _helper_status(sites: list[dict]) -> dict:
    """Read-only diagnostic status from data/helper/<domain>-status.json (names, counts, probe and root cause only)."""
    out = {}
    for s in sites:
        d = s["domain"]
        doc = _json(store.data("helper", f"{d}-status.json"), None)
        if not isinstance(doc, dict) or not doc:
            continue
        out[d] = {
            "domain": d,
            "updated": str(doc.get("updated") or ""),
            "helper_answers": bool(doc.get("helper_answers")),
            "ping": doc.get("ping"),
            "aeo_v1": str(doc.get("aeo_v1") or ""),
            "snippets": doc.get("snippets") if isinstance(doc.get("snippets"), dict) else None,
            "probe": doc.get("probe") if isinstance(doc.get("probe"), dict) else None,
            "site_snippets_not_running": [str(x)[:100] for x in (doc.get("site_snippets_not_running") or []) if x][:10],
            "plugins_flagged": [str(p.get("name") or "")[:100] for p in (doc.get("plugins_flagged") or [])
                                if isinstance(p, dict) and p.get("name")][:15],
            "root_cause": str(doc.get("root_cause") or doc.get("summary") or "")[:600],
        }
    return out


def _prepared_items(sites: list[dict]) -> list[dict]:
    """Prepared reports and per-URL approval capabilities."""
    from . import prepared
    out = []
    for s in sites:
        d = s["domain"]
        recovery = prepared.recovery_report(d)
        if recovery["items"]:
            out.append(prepared.attach(recovery))
        receipts = prepared.receipts(d)
        if receipts:
            out.append({"site": d, "folder": "prepared", "kind": "repair-receipts", "path": f"data/prepared-applied/{d}",
                        "updated": max(r["date"] or "" for r in receipts), "items": receipts[-25:], "count": len(receipts)})
        for folder in ("prepared", "research"):
            base = store.data(folder, d)
            if not base.is_dir():
                continue
            for p in sorted(base.glob("*.json")):
                doc = _json(p, None)
                if not isinstance(doc, dict):
                    continue
                rel = f"data/{folder}/{d}/{p.name}"
                kind = re.sub(r"-\d+$", "", p.stem)
                rec: dict = {"site": d, "folder": folder, "kind": kind, "path": rel,
                             "updated": str(doc.get("updated") or ""), "row": doc.get("row"),
                             "note": str(doc.get("note") or "")[:300]}
                if isinstance(doc.get("proposals"), list):
                    rec["items"] = doc["proposals"][:25]
                    rec["count"] = len(doc["proposals"])
                elif isinstance(doc.get("patches"), list):
                    rec["items"] = doc["patches"][:25]
                    rec["count"] = len(doc["patches"])
                elif isinstance(doc.get("urls"), list):
                    rec["items"] = doc["urls"][:30]
                    rec["count"] = len(doc["urls"])
                    if isinstance(doc.get("causes"), dict):
                        rec["causes"] = doc["causes"]
                elif isinstance(doc.get("pages"), list):
                    rec["items"] = doc["pages"][:10]
                    rec["count"] = len(doc["pages"])
                    rec["verdict"] = str(doc.get("verdict") or "")[:300]
                    rec["redirect_map"] = (doc.get("redirect_map") or [])[:10]
                elif isinstance(doc.get("proposed_entity"), dict) or isinstance(doc.get("found_on_site"), dict):
                    rec["proposed_entity"] = doc.get("proposed_entity") or {}
                    rec["about_page"] = doc.get("about_page") or {}
                    rec["missing"] = doc.get("missing") or []
                    rec["count"] = len(rec["proposed_entity"])
                elif isinstance(doc.get("good"), list) or isinstance(doc.get("bad"), list):
                    rec["good"] = (doc.get("good") or [])[:20]
                    rec["bad"] = (doc.get("bad") or [])[:20]
                    rec["not_judged"] = (doc.get("not_judged") or [])[:20]
                    rec["pages_in_row"] = doc.get("pages_in_row")
                    rec["count"] = len(rec["good"]) + len(rec["bad"]) + len(rec["not_judged"])
                else:
                    rec["count"] = 0
                out.append(prepared.attach(rec))
    out.sort(key=lambda x: (x.get("updated") or "", x.get("site") or "", x.get("path") or ""), reverse=True)
    return out[:120]


def _autonomy_stats(open_actions: list[dict], sites: list[dict]) -> dict:
    """Open actions by who handles them (v17 fix, C26.F): `executor` as routing.py and execution.py write it (auto =
    engine, info = watched, owner) and `grouped_into` (grouped); a row no standup has routed yet is "unrouted", never
    counted as the owner's. `by_execution` adds the C26.A classes."""
    def bucket_of(a: dict) -> str:
        if a.get("grouped_into"):
            return "grouped"
        ex = a.get("executor")
        return {"auto": "engine", "info": "watched", "owner": "owner"}.get(str(ex or ""), "unrouted")

    def tally(rows: list[dict]) -> dict:
        c = Counter(bucket_of(a) for a in rows)
        return {"total": len(rows), "engine": c["engine"], "watched": c["watched"], "grouped": c["grouped"],
                "owner": c["owner"], "unrouted": c["unrouted"],
                "by_execution": dict(Counter(str(a.get("execution") or "unclassified") for a in rows if not a.get("grouped_into")))}

    return {"portfolio": tally(open_actions),
            "sites": {s["domain"]: tally([a for a in open_actions if a.get("site") == s["domain"]]) for s in sites}}


# ---------------- build ----------------

def collect(today: date | None = None) -> dict:
    sites, repo, owner, tz, engines, cfg = _config()
    now = datetime(today.year, today.month, today.day, tzinfo=timezone.utc) if today else datetime.now(timezone.utc)
    today = today or store.today(tz)
    since7 = str(today - timedelta(days=6))
    control = _control(sites)
    connections = _json(store.data("connections.json"), {}) or {}
    if not isinstance(connections, dict):
        connections = {}
    refreshes = _refreshes(today)
    known_issues = _score_issues()
    all_pages, all_alerts, opportunities, monetize_items, targets = [], [], [], [], []
    answers, comparison, entity, monetize = {}, {}, {}, {}
    gsc, indexation, plans, impact, bing, triage = {}, {}, {}, {}, {}, {}
    gsc_items, index_pages, impact_rows = [], [], []
    site_rows, ai_visibility = [], {}
    bloat, links_hubs, evidence_vault = {}, {}, {}
    actions = [a for a in (_json(store.data("actions.json"), []) or []) if isinstance(a, dict)]
    open_actions = [a for a in actions if a.get("status") != "done"]
    recent_done = [a for a in actions if a.get("status") == "done" and str(a.get("done", "")) >= str(today - timedelta(days=14))]

    for s in sites:
        d = s["domain"]
        pages = _pages(d, known_issues)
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
            from .modules.monetize import channel_summary
            aff = mon.get("affiliate_clicks") or {}
            monetize[d] = {"updated": mon.get("updated", ""), "summary": channel_summary(pages) if pages else mon.get("summary", {}),
                           "tracking": {k: aff[k] for k in ("start", "end", "tracked", "redirect_unmeasured_count") if k in aff}}
            monetize_items += [{**it, "site": d} for it in mon.get("items", []) if isinstance(it, dict)]
        ai_visibility[d] = _ai_visibility(_json(store.data("geo", f"{d}.json"), None))
        bloat[d] = _bloat_patterns(d)
        ln_doc = _json(store.data("links", f"{d}.json"), {}) or {}
        links_hubs[d] = [h for h in (ln_doc.get("top_hubs") or []) if isinstance(h, dict)][:10]
        evidence_vault[d] = evidence.load(d)[:60]
        tg = _json(store.data("targets", f"{d}.json"), {}) or {}
        if isinstance(tg, dict):
            targets += [{**r, "site": d} for r in tg.get("rows", []) if isinstance(r, dict)]
        cmp_ = _json(store.data("comparison", f"{d}.json"), {}) or {}
        if isinstance(cmp_, dict) and (cmp_.get("competitors") or cmp_.get("pages")):
            comparison[d] = {"updated": cmp_.get("updated", ""), "competitors": cmp_.get("competitors", []),
                             "pages": cmp_.get("pages", []) if isinstance(cmp_.get("pages"), list) else [],
                             "mode": cmp_.get("mode", "")}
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
            impact[d] = {"updated": im.get("updated"), "by_type": im.get("by_type") or {}, "works": im.get("works") or {}}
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
            "open_actions": sum(1 for a in open_actions if a.get("site") == d and not a.get("grouped_into")),
            "questions": len(reg.get("questions", []) or []),
            "proposals": [p for p in (reg.get("proposals", []) or [])[:1] if isinstance(p, dict) and str(p.get("status", "")).startswith("awaiting")],
            "paused": d in control["paused"],
            "fixes": control["fixes"].get(d, s.get("auto_fix", [])),
            "fixes_unknown": d in control.get("fixes_unknown", []),
            "index_history": _index_history(d),
            "data_status": {k: v.get("status") for k, v in ((connections.get("sites") or {}).get(d) or {}).items()
                            if isinstance(v, dict) and v.get("status")},
            "refreshes": dict(Counter(r.get("status", "") for r in refreshes if r.get("site") == d)),
        })

    queue = []
    for p in all_pages:
        for i in p.get("issues", []):
            queue.append({"site": p["site"], "url": p["url"], "title": p.get("title", ""), "code": i.get("code", ""),
                          "category": i.get("category", ""), "message": i.get("message", ""), "fix": i.get("fix", ""),
                          "owner": i.get("owner", ""), "auto": i.get("auto", ""), "points": i.get("points", 0),
                          "impact": _impact(i.get("points"), p.get("demand"))})
    queue.sort(key=lambda r: -r["impact"])
    types = issue_types([i for p in all_pages for i in p.get("issues", [])])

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
        "open_actions": len(store.countable(open_actions)), "alerts7": sum(1 for a in all_alerts if a["date"] >= since7),
        "lost7": sum(1 for a in all_alerts if a["date"] >= since7 and a["type"] in ("LOST NAME", "LOST CITE")),
        "wins7": sum(1 for a in all_alerts if a["date"] >= since7 and a["type"] == "WIN"),
        "ai_referrals": sum(referrals) if referrals else None,
        "clicks_28": sum(s["search"]["clicks_28"] for s in site_rows),
        "issues": len(queue), "auto_fixable": sum(1 for q in queue if q["auto"]),
        "indexed": sum(v["indexed"] or 0 for v in indexation.values()) if indexation else None,
        "index_total": sum(v["total"] or 0 for v in indexation.values()) if indexation else None,
        "plan_clicks": round(sum(_num(v["headline"].get("adjusted_monthly_clicks")) for v in plans.values()), 1) if plans else None,
        "changes": len(impact_rows), "measured": sum(1 for c in impact_rows if c.get("status") == "measured"),
        # 28-day windows vs the 28 days before, kept apart: Google and Bing clicks, GA4 AI-assistant sessions
        "google": _window_total(site_rows, "google"), "bing": _window_total(site_rows, "bing"), "ai": _window_total(site_rows, "ai"),
        "index_prior": _index_prior(site_rows, indexation, today),
        "actions_added7": sum(1 for a in actions if str(a.get("added", "")) >= since7),
        "actions_closed7": sum(1 for a in actions if a.get("status") == "done" and str(a.get("done", "")) >= since7),
    }
    opportunities.sort(key=lambda r: -_num(r.get("impact")))
    monetize_items.sort(key=lambda r: -_num(r.get("impact")))
    targets.sort(key=lambda r: (str(r.get("priority", "P9")), -_num(r.get("score"))))
    runlog = store.read_jsonl(store.data("runlog.jsonl"))[-60:]
    plan_pf = _json(store.data("plan", "portfolio.json"), None)    # read once: plan_top, plan_revenue_top and intel
    plan_pf = plan_pf if isinstance(plan_pf, dict) else None
    revenue_top = [r for r in (plan_pf or {}).get("revenue_top") or [] if isinstance(r, dict)][:30]
    from . import growth
    return growth.project({
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "today": str(today), "repository": repo, "owner": owner, "timezone": tz,
        "engines": engines, "last_run": _json(store.data("last-run.json"), None),
        "portfolio": portfolio, "sites": site_rows, "issue_types": types,
        # build() moves these two to pages.json and index.json
        "pages": [{**p, "issues": [compact_issue(i, types) for i in p.get("issues", [])]} for p in all_pages],
        "actions": [_action_row(a) for a in open_actions + recent_done], "queue": [_queue_row(q, types) for q in queue[:600]], "alerts": all_alerts,
        "answers": answers, "opportunities": opportunities[:500], "monetize": monetize, "monetize_items": monetize_items[:400],
        "targets": targets[:400], "comparison": comparison, "entity": entity,
        "gsc": gsc, "gsc_items": sorted(gsc_items, key=lambda r: -_num(r.get("est_clicks")))[:400],
        "indexation": indexation, "index_pages": index_pages[:6000], "plans": plans,
        "plan_top": [r for r in (plan_pf or {}).get("top") or [] if isinstance(r, dict)][:30],
        "plan_revenue_top": revenue_top,
        "impact": impact, "impact_rows": impact_rows, "bing": bing, "triage": triage,
        "connections": connections,
        "reports": _reports(repo), "runlog": list(reversed(runlog)),
        # control plane (docs/control-and-refresh.md)
        "refreshes": refreshes, "decisions": _decisions(), "control": control,
        "content_edits": _content_edits(today), "drafts_issue": _drafts_issue(repo),
        "ai": _ai(connections, cfg.ai_record() if cfg is not None else None),
        "setup": _setup(connections, sites, cfg.ai_record() if cfg is not None else None), "schedule": _schedule(cfg, tz, repo, now),
        "activity": _activity(sites, actions, refreshes, today), "weekly": _weekly_drafts(repo, sites, today),
        "run_history": _run_history(),
        "last_summary": _last_summary({s["domain"]: {"fixes": control["fixes"].get(s["domain"], s.get("auto_fix") or []),
                                                     "submit": bool(s.get("submit"))} for s in sites} if cfg is not None else None,
                                      set(control["paused"])),
        # docs/engine-contracts.md C1 and C4, and the setup steps still open
        "google": _google(today), "quality": _quality(sites), "unlock": _unlock(connections, sites, cfg.ai_record() if cfg is not None else None),
        # Growth intelligence view: revenue, channels, freshness, tracking gaps, GEO (missing stays missing)
        "intel": _intel(sites, today, connections, plan_pf, revenue_top),
        # AI visibility from GA4, Google and Bing data (contract B): GA4 AI-assistant sessions, eligibility, Bing AI citations
        "ai_visibility": ai_visibility,
        # Optimization Lab (v16): Cloudflare Edge 410 index-bloat, Internal PageRank hubs, Evidence Vault, Autonomy routing
        "bloat": bloat,
        "links_hubs": links_hubs,
        "evidence_vault": evidence_vault,
        "autonomy_stats": _autonomy_stats(open_actions, sites),
        "outcomes": _outcomes(sites, actions, today),
        "helper_status": _helper_status(sites),
        "writes": _writes(sites, today),
        "prepared_items": _prepared_items(sites),
    }, cfg)


def _action_row(a: dict) -> dict:
    """An action for data.json: the tracker's dedupe `key` and empty strings stay in data/actions.json (the app reads
    neither); the priority fields (contract A) pass through as they are, a null value staying null."""
    return {k: v for k, v in a.items() if k != "key" and v != ""}


def _queue_row(q: dict, types: dict[str, dict]) -> dict:
    """A page fix for the Actions view: its issue type's fields come from `issue_types` unless this one differs.
    The page title stays in pages.json (the view shows the path)."""
    issue = compact_issue(q, types)
    extra = {k: v for k, v in issue.items() if k != "code"} if isinstance(issue, dict) else {}
    return {"site": q["site"], "url": q["url"], "code": q["code"], "impact": q["impact"], **extra}


def split(payload: dict) -> tuple[dict, dict, dict, dict]:
    """(data.json, pages.json, index.json, more.json) from collect()'s payload. data.json says how many rows each lazy
    file holds, so a view can tell "nothing audited" from "not loaded yet", and which keys more.json holds."""
    data = dict(payload)
    pages, index_pages = data.pop("pages", []) or [], data.pop("index_pages", []) or []
    head = {"generated": payload.get("generated"), "today": payload.get("today")}
    more = {k: data.pop(k) for k in DEFER if k in data}
    keys = sorted(more)
    slices = {}
    for k, sp in firstpaint.spec().items():          # v21 (C30.F): the today view's slice; the whole key in more.json
        if k in data:
            more[k] = data[k]
            data[k] = firstpaint.prune(data[k], sp)
            slices[k] = sp
    data["lazy"] = {"pages": {"file": "pages.json", "rows": len(pages)}, "index": {"file": "index.json", "rows": len(index_pages)},
                    "more": {"file": "more.json", "keys": keys, "slices": slices}}
    pages_doc = {**head, "issue_types": payload.get("issue_types", {}), **pack_rows(pages, same_as_url=("final_url", "canonical"))}
    index_doc = {**head, **pack_rows(index_pages)}
    return data, pages_doc, index_doc, {**head, **more}


def split_sites(more: dict, data: dict, domains: list[str]) -> tuple[dict, dict[str, dict]]:
    """v22 (C32.F): (more.json, {domain: sites/<domain>.json}) from split()'s more.json. Each deferred key (DEFER, not
    a first-paint slice: the slices keep their whole arrays, which the app reads by path) whose rows all belong to one
    site each is cut by site: a list keeps every row's place in the whole list (`i`), so the app joins the sites it
    loaded back in the original order; a dict keyed by domain keeps its key order. Rows of no configured site stay in
    more.json (`rest`). data.json's lazy.more names the files and the split keys. A single-site view loads only its
    site's file; a portfolio view loads every one, and the whole is then exactly the unsplit key."""
    doms = set(domains)
    lazy = data.get("lazy", {}).get("more", {})
    slices = set(lazy.get("slices") or {})
    shared = dict(more)
    per: dict[str, dict] = {d: {"generated": more.get("generated"), "today": more.get("today"), "site": d} for d in domains}
    meta: dict[str, dict] = {}
    for k in [k for k in DEFER if k in more and k not in slices]:
        v = more[k]
        if isinstance(v, list) and v and all(isinstance(r, dict) for r in v):
            rest = {"i": [], "rows": []}
            parts: dict[str, dict] = {}
            for i, r in enumerate(v):
                d = r.get("site") if r.get("site") in doms else r.get("domain") if r.get("domain") in doms else None
                tgt = parts.setdefault(d, {"i": [], "rows": []}) if d else rest
                tgt["i"].append(i)
                tgt["rows"].append(r)
            meta[k] = {"type": "list", "n": len(v), "rest": rest}
        elif isinstance(v, dict) and v and set(v) & doms:
            parts = {d: {"v": v[d]} for d in v if d in doms}
            meta[k] = {"type": "dict", "order": list(v), "rest": {x: y for x, y in v.items() if x not in doms}}
        else:
            continue
        shared.pop(k)
        for d, part in parts.items():
            per[d][k] = part
    shared["split"] = meta
    lazy["sites"] = {d: f"{SITES_DIR}/{d}.json" for d in domains}
    lazy["split"] = sorted(meta)
    return shared, per


def read_more(folder: Path) -> dict:
    """more.json with its per-site keys joined back from sites/<domain>.json (split_sites), in the whole key's order:
    what a portfolio view holds once every site is in (tools and tests)."""
    folder = Path(folder)
    more = json.loads((folder / "more.json").read_text(encoding="utf-8"))
    meta = more.pop("split", None) or {}
    per = {}
    for f in sorted((folder / SITES_DIR).glob("*.json")) if (folder / SITES_DIR).is_dir() else []:
        per[f.stem] = json.loads(f.read_text(encoding="utf-8"))
    for k, m in meta.items():
        if m.get("type") == "list":
            out = [None] * int(m.get("n") or 0)
            for part in [m.get("rest") or {}] + [doc[k] for doc in per.values() if k in doc]:
                for i, r in zip(part.get("i") or [], part.get("rows") or []):
                    out[i] = r
            more[k] = [r for r in out if r is not None]
        else:
            rest = m.get("rest") or {}
            more[k] = {x: rest[x] if x in rest else per[x][k]["v"] for x in m.get("order") or []
                       if x in rest or (x in per and k in per[x])}
    return more


def _index_prior(site_rows: list[dict], indexation: dict, today: date) -> dict | None:
    """Portfolio index share at least 7 days ago, from each site's indexation history; None unless every
    site with a current figure also has an earlier one (a partial sum would fake a trend)."""
    if not indexation:
        return None
    cutoff = str(today - timedelta(days=7))
    indexed = total = 0
    dates = []
    for s in site_rows:
        if s["domain"] not in indexation:
            continue
        earlier = [h for h in s.get("index_history") or [] if str(h[0]) <= cutoff and h[2]]
        if not earlier:
            return None
        d, i, t = earlier[-1]
        indexed, total = indexed + (i or 0), total + (t or 0)
        dates.append(str(d))
    return {"indexed": indexed, "total": total, "rate": _rate(indexed, total), "date": min(dates)} if total else None


def build(out: Path = Path("dist"), mirror: list[str] | tuple[str, ...] = (), today: date | None = None,
          *, force_private: bool = False) -> Path:
    """Write the dashboard to `out` (and copies to each `mirror` directory). Returns `out`."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    payload = collect(today)
    for name in ASSET_FILES:
        if name in ("app.js", "growth.js"):
            # Single-line literals only (a test checks it), so whole-line comments and indentation go. Line numbers stay.
            js = (ASSETS / name).read_text(encoding="utf-8")
            js = re.sub(r"(?m)^[ \t]+", "", re.sub(r"(?m)^[ \t]*//[^\n]*", "", js))
            (out / name).write_bytes(js.encode("utf-8"))
        else:
            shutil.copyfile(ASSETS / name, out / name)
    # cache busting: index.html asks for app.css/app.js by content hash, so a new build is never served stale
    index = (out / "index.html").read_text(encoding="utf-8")
    for name in ("app.css", "app.js", "growth.js", "growth.css"):
        digest = hashlib.sha1((out / name).read_bytes()).hexdigest()[:10]
        index = re.sub(rf'(["\']){re.escape(name)}(\?v=[0-9a-f]*)?(["\'])', rf"\g<1>{name}?v={digest}\g<3>", index)
    (out / "index.html").write_text(index, encoding="utf-8")
    private = force_private or split_public(_config()[5])
    if not private:
        payload["privacy"] = {"split": False, "note": OPEN_NOTE}
    dump = lambda doc: json.dumps(doc, ensure_ascii=False, separators=(",", ":"), default=str)   # noqa: E731
    shutil.rmtree(out / PRIVATE_DIR, ignore_errors=True)
    shutil.rmtree(out / SITES_DIR, ignore_errors=True)
    docs = list(split(payload))
    domains = [s["domain"] for s in payload.get("sites") or [] if isinstance(s, dict)
               and re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}", str(s.get("domain") or ""))]
    docs[3], per_site = split_sites(docs[3], docs[0], domains)      # v22 (C32.F): more.json per site
    where = out / PRIVATE_DIR if private else out
    for name, doc in zip(DATA_FILES, docs):
        if private:
            (out / PRIVATE_DIR).mkdir(exist_ok=True)
            (out / PRIVATE_DIR / name).write_text(dump(doc), encoding="utf-8")
            if name != "data.json":
                (out / name).unlink(missing_ok=True)      # never left public from an earlier build
        else:
            (out / name).write_text(dump(doc), encoding="utf-8")
    if per_site:
        (where / SITES_DIR).mkdir(parents=True, exist_ok=True)
        for d, doc in per_site.items():
            (where / SITES_DIR / f"{d}.json").write_text(dump(doc), encoding="utf-8")
    from . import growth
    cfg = _config()[5]
    if cfg:
        folder = out / PRIVATE_DIR
        folder.mkdir(exist_ok=True)
        from .modules import refresh
        manifest = {"revision": payload.get("revision"), "generated": payload["generated"],
                    "sites": [s.domain for s in cfg.sites],
                    "drafts": {r["id"]: growth.fingerprint(r) for s in cfg.sites for r in refresh.load(s.domain) if r.get("id")},
                    "panels": {s.domain: fp for s in cfg.sites if (fp := growth.panel_fingerprint(s))},
                    "rollbacks": {r["id"]: r["site"] for r in payload.get("content_edits", []) if r.get("undo")}}
        from . import prepared
        manifest["prepared"] = {pid: entry[0].domain for pid, entry in prepared.catalog(cfg.sites).items()}
        manifest["prepared_reverts"] = {r["id"]: s.domain for s in cfg.sites for r in prepared.receipts(s.domain)
                                        if r["status"] in prepared.REVERTIBLE}
        manifest["receipts"] = growth.receipts(manifest["sites"])
        batch = growth.batch_preview(cfg, date.fromisoformat(payload["today"]))
        (folder / "growth-batch.json").write_text(dump({"generated": payload["generated"], **batch}), encoding="utf-8")
        (folder / "operations.json").write_text(dump(manifest), encoding="utf-8")
        for site in cfg.sites:
            doc = growth.detail(site, date.fromisoformat(payload["today"]))
            (folder / f"growth-{site.domain}.json").write_text(dump({"generated": payload["generated"], **doc}), encoding="utf-8")
    if private:
        (out / "data.json").write_text(dump(public_summary(payload)), encoding="utf-8")
    (out / "_headers").write_text(HEADERS, encoding="utf-8")
    (out / "robots.txt").write_text(ROBOTS, encoding="utf-8")
    # previews hold page text and URLs: never in a public build whose detail is private (v18 review)
    copied = [] if private else _copy_previews(out, payload.get("today"))
    if private:
        shutil.rmtree(out / "previews", ignore_errors=True)
    for m in mirror:
        target = Path(m)
        if target.resolve() == out.resolve():
            continue
        target.mkdir(parents=True, exist_ok=True)
        for name in (*ASSET_FILES, *DATA_FILES, "_headers", "robots.txt"):
            if (out / name).exists():
                shutil.copyfile(out / name, target / name)
        shutil.rmtree(target / PRIVATE_DIR, ignore_errors=True)
        shutil.rmtree(target / SITES_DIR, ignore_errors=True)
        if (out / SITES_DIR).is_dir():
            shutil.copytree(out / SITES_DIR, target / SITES_DIR)
        if private:
            shutil.rmtree(target / "previews", ignore_errors=True)
        if (out / PRIVATE_DIR).is_dir():
            shutil.copytree(out / PRIVATE_DIR, target / PRIVATE_DIR)
        for rel in copied:
            (target / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(out / rel, target / rel)
    return out


def _copy_previews(out: Path, today) -> list[str]:
    """Copy the before/after previews (reports/<day>/previews/*.html, aeo/modules/previews.py) of the last
    PREVIEW_DAYS days to <out>/previews/<day>/: the dashboard links them. Returns the copied paths, relative to out.
    Only names PREVIEW_FILE accepts are copied: nothing else under reports/ is published."""
    try:
        day0 = date.fromisoformat(str(today))
    except ValueError:
        return []
    shutil.rmtree(out / "previews", ignore_errors=True)
    copied = []
    for back in range(PREVIEW_DAYS):
        d = str(day0 - timedelta(days=back))
        src = store.path("reports", d, "previews")
        if not src.is_dir():
            continue
        for f in sorted(src.glob("*.html")):
            if not PREVIEW_FILE.match(f"reports/{d}/previews/{f.name}"):
                continue
            rel = Path("previews") / d / f.name
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, out / rel)
            copied.append(rel.as_posix())
    return copied
