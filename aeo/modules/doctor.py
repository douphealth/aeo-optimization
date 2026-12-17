"""Connection doctor (daily, after the pull): where each site's search data comes from and how old it is.

Reports per site and source (Search Console, URL Inspection, Bing, GA4) the source (API, the portfolio
repository's copy, none), the last day the data covers, and its age. Stale or missing sources become
one line in the standup and a table on the dashboard, so no report silently runs on old numbers.
A Search Console source that is fresh but sees under 5% of the sitemap's URLs is reported too, after a cross-check
with URL Inspection (authoritative per URL): when most inspected sitemap URLs are not indexed, it is a confirmed
index-coverage loss (problem kind "index_coverage", counts by coverage state and the inspection date); when inspection
shows indexed URLs Search Analytics does not see, or there is too little inspection data, the property or its access
is the suspect (kind "gsc_coverage").
Each site also gets its freshness: every source's age against its expected cadence (CADENCE_DAYS), so a source that
stopped updating is flagged before the 10-day "stale" status. It sits at report["freshness"][<domain>], never under
report["sites"][<domain>] (every object there but "wordpress" is a source row with a status); report["freshness"]["stale"]
lists the overdue ones.
Drafting (report["drafting"], from llm.status()): whether any AI provider is set up for drafting, which ones, the
model each tier would use first, and whether web search (Anthropic only) is available. Names only, never values.
AI (report["ai"], Config.ai_record): the portfolio's AI setting. With sites.yaml `ai: {provider: none}` (owner decision
2026-12-09) AI features are "not used (owner decision)": no AI key is a problem, a step or a to-do, and an open action
that asks for one is closed (close_ai_key_asks).
Secrets are only ever checked for presence, never read out.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import date

from .. import llm, notify, scchecks, store
from ..config import Config
from ..searchdata import load as load_search
from .indexation import CAUSE_HYPOTHESIS, CAUSE_SHORT, SITEWIDE_HYPOTHESIS, TRIAGE_REMEDY, bucket

STALE_DAYS = 10            # Search Console data lags 2-3 days; a weekly copy is up to 10 days old
SECRETS = ("GSC_SERVICE_ACCOUNT_JSON", "BING_API_KEY", "INDEXNOW_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY",
           "PERPLEXITY_API_KEY", "GEMINI_API_KEY", "AEO_BYPASS_TOKEN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_OWNER_CHAT_ID",
           "SLACK_OWNER_WEBHOOK_URL", "DISCORD_OWNER_WEBHOOK_URL")
FIX = "run infra/setup_secrets.py --search"
COVERAGE_MIN = 0.05        # Search Console pages / sitemap URLs below this: the data source, not the site, is suspect
COVERAGE_MIN_SITEMAP = 20  # too few sitemap URLs to judge a share
PROPERTY_DOC = "https://support.google.com/webmasters/answer/34592"
INSPECTION_MIN = 20        # inspected sitemap URLs needed before URL Inspection decides what low coverage means
# the most days old each source may be before it is overdue: publish-index runs daily, URL Inspection re-asks every
# 6-12 days per URL (newest answer within a week), Search Console lags 2-3 days, GA4 and Bing pull daily
CADENCE_DAYS = {"publish_index": 1, "url_inspection": 7, "gsc": 5, "ga4": 3, "bing": 3}
AI_KEY_ASK = re.compile(r"\b(?:ANTHROPIC|OPENAI|GEMINI|GOOGLE|PERPLEXITY)_API_KEY\b|\b(?:AI|Claude|OpenAI|Gemini|Perplexity|"
                        r"answer[- ]engine|drafting)\s+(?:provider\s+|API\s+)?key\b", re.I)
CADENCE_LABEL = {"publish_index": "publish-index state", "url_inspection": "URL Inspection", "gsc": "Search Console",
                 "ga4": "GA4", "bing": "Bing Webmaster"}


def _d(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _source(meta: dict) -> str:
    s = (meta or {}).get("source", "")
    return "api" if s == "api" else (s.replace("github:", "copy from ") if s else "none")


def _entry(source: str, end: date | None, today: date, extra: dict | None = None) -> dict:
    age = (today - end).days if end else None
    status = "missing" if not end else ("stale" if age > STALE_DAYS else "ok")
    return {"source": source, "end": str(end) if end else None, "age_days": age, "status": status, **(extra or {})}


def inspection_evidence(sd, sitemap_norms: set[str]) -> dict:
    """What URL Inspection says about this site's sitemap URLs: how many were inspected and indexed, the counts by
    Google's coverage state, the inspection dates, and indexed URLs Search Analytics has no row for."""
    rows = [(k, r) for k, r in sd.index.items() if k in sitemap_norms and r.get("inspected")]
    if not rows:
        return {"inspected": 0}
    indexed = [k for k, r in rows if bucket(r) == "indexed"]
    dates = sorted(str(r["inspected"])[:10] for _, r in rows)
    states = Counter(r.get("coverage") or r.get("verdict") or "no verdict" for _, r in rows)
    return {"inspected": len(rows), "indexed": len(indexed), "not_indexed": len(rows) - len(indexed),
            "indexed_unseen": sum(1 for k in indexed if k not in sd.pages),
            "states": dict(sorted(states.items(), key=lambda kv: (-kv[1], kv[0]))), "date": dates[-1], "oldest": dates[0]}


def coverage_cause(ev: dict) -> str:
    """"index_loss" when most inspected sitemap URLs are not indexed (Google itself says so); otherwise "property":
    inspection finds them indexed but Search Analytics does not see them, or there is too little inspection data."""
    n = ev.get("inspected", 0)
    return "index_loss" if n >= INSPECTION_MIN and ev.get("not_indexed", 0) * 2 > n else "property"


def freshness(domain: str, entries: dict, today: date) -> dict:
    """Each source's age in days against CADENCE_DAYS: ok, stale (older than its cadence) or missing. GA4 only where
    the site has it; publish-index from its state file's last run."""
    out = {}
    for src, max_age in CADENCE_DAYS.items():
        if src == "publish_index":
            end = _d((store.read_json(store.data("publish", f"{domain}.json"), {}) or {}).get("last_run"))
        elif isinstance(entries.get(src), dict):
            end = _d(entries[src].get("end"))
        else:
            continue
        age = (today - end).days if end else None
        out[src] = {"end": str(end) if end else None, "age_days": age, "max_age_days": max_age,
                    "status": "missing" if end is None else ("stale" if age > max_age else "ok")}
    return out


# what each step judges traffic from (v18, C27.E): on a site where one of these sources is older than its cadence
# (CADENCE_DAYS) or missing, its traffic-judging writes stop: seo-auto keeps only the reasons an update hold keeps
# (a missing or cut-off field), refresh drafts nothing new (Tier A and approved refreshes judge no traffic and run),
# demand writes no WordPress draft
WRITE_SOURCES = {"seo-auto": ("gsc",), "refresh": ("gsc",), "demand": ("gsc",)}


def stale_for(domain: str, sources, today: date) -> str:
    """Why a step must not write on this site from `sources`, or "": a source the doctor's freshness record
    (data/connections.json `freshness`) lists as missing, or whose last day is older than its cadence today (the age is
    judged again from the record's end day, so an older record still counts). A site with no freshness record at all
    has not been checked by the doctor yet: not judged here (the morning chain runs doctor before every write)."""
    rec = ((store.read_json(store.data("connections.json"), {}) or {}).get("freshness") or {}).get(domain)
    if not isinstance(rec, dict):
        return ""
    out = []
    for src in sources:
        e = rec.get(src)
        if not isinstance(e, dict):
            continue
        end, max_age = _d(e.get("end")), int(e.get("max_age_days") or CADENCE_DAYS.get(src, 0))
        if end is None:
            out.append(f"{CADENCE_LABEL.get(src, src)} data missing")
        elif (today - end).days > max_age:
            out.append(f"{CADENCE_LABEL.get(src, src)} data ends {end} ({(today - end).days} days, limit {max_age})")
    return ("stale source, no live write (fail closed): " + "; ".join(out)) if out else ""


RUN_SLOT = re.compile(r"(\d{4}-\d{2}-\d{2})-(morning|afternoon)")


def autopilot(today: date) -> dict:
    """The autopilot's own freshness (contract D): the last day a portfolio-wide morning and afternoon run finished
    (data/runs/<day>-<slot>.json is written at the end of a run, C7; a run limited by --site does not count). Stale when
    the last morning run is more than 1 day old: the daily morning is the engine's heartbeat."""
    last = {"morning": None, "afternoon": None}
    folder = store.data("runs")
    for p in folder.glob("*.json") if folder.exists() else []:
        m = RUN_SLOT.fullmatch(p.stem)
        d = _d(m.group(1)) if m else None
        if d and d <= today and (last[m.group(2)] is None or d > last[m.group(2)]):
            last[m.group(2)] = d
    end = max([d for d in last.values() if d], default=None)
    # no run on record at all (a fresh install, or the engine run by hand): missing, not stale
    stale = end is not None and (last["morning"] is None or (today - last["morning"]).days > 1)
    return {"status": "missing" if end is None else ("stale" if stale else "ok"), "end": str(end) if end else None,
            "age_days": (today - end).days if end else None, "cadence_days": 1, "stale": stale,
            "last_morning": str(last["morning"]) if last["morning"] else None,
            "last_afternoon": str(last["afternoon"]) if last["afternoon"] else None}


def site_status(domain: str, today: date, wordpress: bool) -> dict:
    sd = load_search(domain)
    m = sd.meta
    out = {"gsc": _entry(_source(m.get("gsc")), _d((m.get("gsc") or {}).get("end")), today,
                         {"pages": len(sd.pages), "page_queries": len(sd.queries)})}
    inspected = [r.get("inspected", "") for r in sd.index.values() if r.get("inspected")]
    crawl = store.read_json(store.data("crawl", f"{domain}.json"), {}) or {}
    sitemap = len(crawl.get("sitemap_urls") or [])
    if out["gsc"]["status"] != "missing" and sitemap >= COVERAGE_MIN_SITEMAP and len(sd.pages) < COVERAGE_MIN * sitemap:
        ev = inspection_evidence(sd, set(crawl.get("sitemap_urls") or []))
        out["gsc"].update({"coverage_low": True, "sitemap_urls": sitemap, "property": (m.get("gsc") or {}).get("property", ""),
                           "coverage_cause": coverage_cause(ev), "inspection": ev})
    out["url_inspection"] = _entry(_source(m.get("index") or m.get("gsc")), _d(max(inspected)) if inspected else None, today,
                                   {"urls": len(sd.index), "sitemap_urls": sitemap})
    bing_end = _d((m.get("bing") or {}).get("end"))
    crawl_end = _d(sd.bing_crawl[-1]["date"]) if sd.bing_crawl else None
    out["bing"] = _entry(_source(m.get("bing")), max([d for d in (bing_end, crawl_end) if d], default=None), today,
                         {"window_end": str(bing_end) if bing_end else None, "crawl_end": str(crawl_end) if crawl_end else None,
                          "pages": len(sd.bing_pages), "crawl_issue_urls": len(sd.bing_issues)})
    props = m.get("ga4_properties") if isinstance(m.get("ga4_properties"), dict) else {}
    if m.get("ga4") or sd.ga4_sources or sd.ai_referrals or props:
        out["ga4"] = _entry(_source(m.get("ga4")), _d((m.get("ga4") or {}).get("end")), today,
                            {"properties": {p: {k: v.get(k) for k in ("status", "http", "role", "checked")}
                                            for p, v in props.items() if isinstance(v, dict)}} if props else None)
    if wordpress:
        name = "WP_AUTH_" + re.sub(r"[^A-Za-z0-9]", "_", domain).upper()
        out["wordpress"] = {"secret": name, "set_in_this_run": bool(os.environ.get(name, "").strip())}
    return out


def writes_status(domain: str) -> dict:
    """v25 (C36.A/E): the site's free WordPress write slots now (and the day the first frees when none), and how many
    posts other writers re-dated in 7 days (data/churn; missing stays missing)."""
    from .. import churn, limits
    doc = churn.read(domain)
    return {"budget": limits.free_slots(domain), "churn": {k: (doc or {}).get(k) for k in
                                                           ("day", "total", "by_others", "share", "over")} if doc else None,
            "churn_line": churn.text(doc)}


KINDS = (("gsc", "Search Console", "GSC_SERVICE_ACCOUNT_JSON"), ("url_inspection", "URL Inspection", "GSC_SERVICE_ACCOUNT_JSON"),
         ("bing", "Bing Webmaster", "BING_API_KEY"), ("ga4", "GA4", "GSC_SERVICE_ACCOUNT_JSON"))


def problem_text(label: str, stale: list[dict], secret: str, secret_set: bool) -> str:
    aged = [v["age_days"] for v in stale if v.get("age_days") is not None]
    missing = sum(1 for v in stale if v["status"] == "missing")
    parts = []
    if aged:
        parts.append(f"{len(aged)} site(s) on data up to {max(aged)} days old")
    if missing:
        parts.append(f"{missing} with no data")
    hint = f"{secret} is set: check the pull step's log" if secret_set else f"no {secret} in this run ({FIX})"
    return f"{label}: " + ", ".join(parts) + f"; {hint}"


def coverage_text(low: list[tuple[str, dict]]) -> str:
    """Search Console sees almost none of the sitemap. The data says something is wrong, not which of the usual
    causes it is, so the text lists both checks and then the index-drop reading, without picking one."""
    seen = ", ".join(f"{d} {v['pages']} of {v['sitemap_urls']} sitemap URLs ({v['pages'] / v['sitemap_urls']:.1%}"
                     + (f", property {v['property']}" if v.get("property") else "") + ")" for d, v in low)
    return (f"Search Console: check the property type and the service account's access; it sees under {COVERAGE_MIN:.0%} "
            f"of the sitemap: {seen}. A URL-prefix property counts only URLs under its exact protocol and host, a Domain "
            f"property (sc-domain:) counts every protocol and subdomain ({PROPERTY_DOC}). The service account needs access "
            f"to the property that holds the traffic (Search Console > Settings > Users and permissions). If both are "
            f"right, treat it as an index drop and read URL Inspection" + "".join(
                f". URL Inspection finds {v['inspection']['indexed_unseen']} indexed sitemap URLs on {d} that Search "
                f"Analytics does not see (inspected {v['inspection']['date']})"
                for d, v in low if (v.get("inspection") or {}).get("inspected", 0) >= INSPECTION_MIN
                and v["inspection"].get("indexed_unseen")))


def index_loss_text(lost: list[tuple[str, dict]], today: date | None = None) -> str:
    """URL Inspection says Google has not indexed most of the sitemap: the low Search Analytics coverage is real.
    Where the indexation check found Google has almost stopped crawling the site (observed; a site-level cause is
    likely, not proven), the Do
    next is the owner's Search Console checks instead of links and recrawls; where the owner has already read no
    manual action and no security issue (scchecks.manual_clear), nothing is asked: the site is watched and the
    content-triage queue is the remedy. The cause of the low crawl is stated as a hypothesis (CAUSE_HYPOTHESIS), never
    as a fact: the owner's checks rule out only a manual action and security issues."""
    parts, suppressed, checked = [], [], {}
    for d, v in lost:
        ev = v["inspection"]
        when = ev["date"] if ev["oldest"] == ev["date"] else f"{ev['oldest']} to {ev['date']}"
        states = ", ".join(f"{s} {n}" for s, n in ev["states"].items())
        sup = (store.read_json(store.data("indexation", f"{d}.json"), {}) or {}).get("suppression") or {}
        crawl = ""
        if sup.get("suppressed"):
            crawl = f"; Google crawled {sup['crawled_30d']} of {sup['total']} within 30 days ({sup['crawl_recency']:.1%})"
            clear = scchecks.manual_clear(d, today)
            if clear:
                checked[d] = clear
            else:
                suppressed.append(d)
        parts.append(f"{d} {ev['indexed']} of {ev['inspected']} inspected sitemap URLs indexed ({states}; inspected {when}), "
                     f"Search Analytics sees {v['pages']} page(s){crawl}")
    head = "Google index coverage loss, confirmed by URL Inspection, not a Search Console property or access problem: " + "; ".join(parts)
    watch = "".join(f". {d}: no manual action or security issue as of {c}; {CAUSE_HYPOTHESIS}; watch, the remedy is "
                    f"{TRIAGE_REMEDY}" for d, c in checked.items())
    if suppressed or checked:
        rest = [d for d, _ in lost if d not in suppressed and d not in checked]
        ask = (f". Do next: Owner ({', '.join(suppressed)}: Google has almost stopped crawling (observed); "
               f"{SITEWIDE_HYPOTHESIS}): "
               "Search Console > Security & Manual actions (manual actions and security issues), Indexing > Removals, "
               "Settings > Crawl stats; if there is a manual action, fix the stated issue and file a reconsideration "
               "request. Links and recrawl requests are not expected to move such a site") if suppressed else ""
        return (head + ask + watch
                + (f". {', '.join(rest)}: agent: link the unindexed URLs from indexed pages (internal-link plan); Eng: keep "
                   "the sitemap to indexable, canonical, 200 URLs" if rest else ""))
    return (head + ". Do next: agent: link the unindexed URLs from indexed pages (internal-link plan); "
            "Eng: keep the sitemap to indexable, canonical, 200 URLs; Owner: after that, resubmit the sitemap and request "
            "a recrawl of the most valuable URLs in Search Console by hand (per-URL list: indexation report)")


def close_ai_key_asks(today: date, decision: str = "") -> int:
    """Close every open action that asks the owner for an AI provider key (AI_KEY_ASK): the owner decided not to add
    one (sites.yaml ai.provider none). Returns how many were closed."""
    rows = store.actions()
    n = 0
    for r in rows:
        if r.get("status") != "done" and AI_KEY_ASK.search(str(r.get("action", ""))):
            r["status"], r["done"] = "done", str(today)
            r["evidence"] = (str(r.get("evidence", "")) + f" · done: AI not used (owner decision{', ' + decision if decision else ''})").strip(" ·")
            n += 1
    if n:
        store.save_actions(rows)
    return n


def control_api_setup() -> dict:
    """What infra/setup_remote.py last saved on the Pages project (control/remote-setup.json: names and the allow
    list's size only). Without ALLOWED_EMAILS the control API refuses every write, the pause included (C32.A): a
    problem. No file: {} (not known here; never read as "set" or "missing")."""
    rec = store.read_json(store.path("control", "remote-setup.json"), None)
    if not isinstance(rec, dict):
        return {}
    out = {k: rec.get(k) for k in ("saved", "host", "env", "allowed_emails")}
    if "ALLOWED_EMAILS" not in (rec.get("env") or []) or not int(rec.get("allowed_emails") or 0):
        out["problem"] = ("Remote control: no allow list (ALLOWED_EMAILS) on the Pages project, so the dashboard's "
                          "buttons, the emergency pause included, are refused. Do next: run "
                          "python infra/setup_remote.py --emails <owner email>")
    return out


JOURNAL_DAMAGE_KEY = "journal damaged"


def _damaged_site(where: str) -> str:
    """The one site whose writes the damaged run file holds (its readable lines), else "" (portfolio-wide)."""
    from .. import journal
    name = where.removeprefix("unreadable journal ").removeprefix("data/journal/").rsplit(":", 1)[0]
    try:
        text = (journal._dir() / name).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""
    sites = set()
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("domain"):
            sites.add(str(row["domain"]))
    return sites.pop() if len(sites) == 1 else ""


def journal_damage(today: date | None = None, site: str = "") -> str:
    """v23 review: a journal line that does not parse (a run stopped mid-append) is one owner row naming file:line,
    raised again while it stays and closed once every file reads. The write gate holds every new write meanwhile
    (fails closed); reporters carry on. Returns the damage ("" when none)."""
    from .. import journal
    where = journal.damage()
    for r in store.actions():
        if (r.get("status") != "done" and r.get("source") == "journal"
                and str(r.get("key") or "").startswith(JOURNAL_DAMAGE_KEY) and r.get("key") != f"{JOURNAL_DAMAGE_KEY} {where}"):
            store.close_action(r["id"], today, "journal: every retained file reads again" if not where else f"now: {where}")
    if where:
        # filed under the site whose writes the file holds when that is one site, else portfolio-wide (no site)
        store.add_action(
            site or _damaged_site(where), f"Repair the write journal: {where.removeprefix('unreadable journal ')} does not parse (a run stopped "
            "mid-append?). New engine writes are held until it reads; check whether that line's request landed, then fix "
            "or remove the line in the repository", "journal", owner="owner", evidence=where, when=today,
            key=f"{JOURNAL_DAMAGE_KEY} {where}")
    return where


def journal_dead_letters(today: date | None = None, site: str = "") -> int:
    """v22 (C32.B): every write whose outcome stayed unresolved over journal.DEAD_LETTER_RUNS runs (the live post could
    not settle it, so new writes to that post are held) is one owner row with the evidence; never sent again. Returns
    the number of dead letters. A damaged journal (v23 review) is one owner row instead (journal_damage); the
    dead-letter rows then stay as they are, since nothing can be settled from an unreadable journal."""
    from .. import journal
    if journal_damage(today, site):
        return 0
    try:
        dead = journal.dead_letters()
        # a dead-letter row closes only after the send has a terminal outcome; unresolved sends never age out
        # keyed by the request id (one send), never the op id (v22 review 2: stable across runs for the same change)
        open_reqs = {str(r.get("req") or "") for r in journal.unfinished(None, None)}
    except (journal.JournalError, OSError):     # damaged between the two reads: next run
        return 0
    for r in store.actions():
        key = str(r.get("key") or "")
        if r.get("status") != "done" and r.get("source") == "journal" and key.startswith("journal dead-letter "):
            req = key.rsplit(" ", 1)[-1]
            if req not in open_reqs:
                store.close_action(r["id"], today, f"journal: request {req} no longer unresolved; nothing sent again")
    for d in dead:
        line = d["line"]
        op, req = str(line.get("op_id") or ""), str(line.get("req") or "")
        where = str(line.get("url") or f"{line.get('kind')}/{line.get('post_id')}")
        store.add_action(
            str(line.get("domain") or ""),
            f"Check whether the engine's {line.get('op')} of {where} (sent {line.get('at')}) is live, then settle it: "
            "its answer was lost and the live post cannot tell. New engine writes to this post are held; the change is "
            f"never sent again (settle: aeo decide journal settle {req})",
            "journal", owner="owner", link=str(line.get("url") or ""),
            evidence=(f"op {op}; request {line.get('req')}; run {line.get('run')}; unresolved on {len(d['runs'])} runs "
                      f"({', '.join(d['runs'])}): {d['last_why']}"),
            when=today, key=f"journal dead-letter {req}", urls=[str(line["url"])] if line.get("url") else None)
    return len(dead)


def run(cfg: Config, sites, today: date, log=print) -> dict:
    env = {k: bool(os.environ.get(k, "").strip()) for k in SECRETS}
    old = store.read_json(store.data("connections.json"), {}) or {}
    known = {s.domain for s in cfg.sites}
    # a run for some sites keeps the others' last check (only sites still in the config), freshness included; a check
    # written when freshness still sat inside the site's entry has it moved out
    old_sites = old.get("sites") if isinstance(old.get("sites"), dict) else {}
    old_fresh = old.get("freshness") if isinstance(old.get("freshness"), dict) else {}
    # inbox: owner DMs can reach the "AEO inbox" issue in this run (GitHub Actions with its token), which counts as a
    # delivery channel for "Unlock next" when no Telegram/Slack/Discord owner channel is set
    off = bool(getattr(cfg, "ai_off", False))
    report = {"checked": str(today), "secrets_in_this_run": env, "inbox": notify.inbox_available(), "drafting": llm.status(),
              "ai": cfg.ai_record() if hasattr(cfg, "ai_record") else {"provider": "auto", "off": False}, "problems": [], "sites": {}}
    if off:
        report["drafting"].update(available=False, providers=[], mode="none", not_used="owner decision")
        closed = close_ai_key_asks(today, getattr(cfg, "ai_decision", ""))
        if closed:
            log(f"doctor: closed {closed} open action(s) asking for an AI key: AI not used (owner decision)")
    fresh: dict[str, dict] = {}
    for d, v in old_sites.items():
        if d not in known or not isinstance(v, dict):
            continue
        report["sites"][d] = {k: e for k, e in v.items() if k != "freshness"}
        f = v.get("freshness") if isinstance(v.get("freshness"), dict) else old_fresh.get(d)
        if isinstance(f, dict):
            fresh[d] = f
    from .. import ownership
    for s in sites:
        try:
            report["sites"][s.domain] = site_status(s.domain, today, s.wordpress)
            line = ownership.claims_line(s.domain, today=today)      # v20 review (C29.B); not a source row
            report.setdefault("index_engine", {})[s.domain] = line
            log(f"doctor: [{s.domain}] {line}")
            fresh[s.domain] = freshness(s.domain, report["sites"][s.domain], today)
        except Exception as exc:   # one site's unreadable file must not hide the others
            report["sites"][s.domain] = {"error": f"{type(exc).__name__}: {exc}"}
            fresh.pop(s.domain, None)
            log(f"doctor: [{s.domain}] could not read its data: {type(exc).__name__}: {exc}")
    problems = report["problems"]
    for kind, label, secret in KINDS:
        stale = [(d, v[kind]) for d, v in report["sites"].items() if kind in v and v[kind]["status"] != "ok"]
        if stale:
            problems.append({"kind": kind, "sites": [d for d, _ in stale],
                             "text": problem_text(label, [v for _, v in stale], secret, env[secret])})
    for d, v in sorted(report["sites"].items()):
        ga = v.get("ga4") if isinstance(v.get("ga4"), dict) else {}
        for prop, e in sorted((ga.get("properties") or {}).items()):
            if isinstance(e, dict) and e.get("status") == "no_access":
                problems.append({"kind": "ga4_access", "owner": cfg.owner, "sites": [d], "property": prop,
                                 "text": f"GA4 {prop}: {e.get('http') or 403}, no access ({d}, checked {e.get('checked')}). Do next: "
                                         f"{cfg.owner}: give the service account Viewer access to property {prop} (GA4 Admin > "
                                         "Property access management), or remove it from ga4_properties in sites.yaml"})
    low = [(d, v["gsc"]) for d, v in report["sites"].items() if isinstance(v.get("gsc"), dict) and v["gsc"].get("coverage_low")]
    lost = [(d, g) for d, g in low if g.get("coverage_cause") == "index_loss"]
    suspect = [(d, g) for d, g in low if g.get("coverage_cause") != "index_loss"]
    if suspect:
        problems.append({"kind": "gsc_coverage", "sites": [d for d, _ in suspect], "text": coverage_text(suspect)})
    if lost:
        problems.append({"kind": "index_coverage", "sites": [d for d, _ in lost], "text": index_loss_text(lost, today)})
    overdue = [{"site": d, "source": src, **{k: f.get(k) for k in ("age_days", "max_age_days", "status", "end")}}
               for d, v in sorted(fresh.items())
               for src, f in v.items() if isinstance(f, dict) and f.get("status") != "ok"]
    # v25 (C36.A/E): beside the source rows, never among them
    report["writes"] = {s.domain: writes_status(s.domain) for s in sites if getattr(s, "wordpress", True)}
    for d, w in sorted(report["writes"].items()):
        b = w.get("budget") or {}
        log(f"doctor: [{d}] {w['churn_line']}; write slots free now: {b.get('free')}"
            + (f" (first frees {b['frees_on']})" if not b.get("free") and b.get("frees_on") else ""))
    auto = autopilot(today)
    from .. import journal, sharedlocks      # v21 (C30.C): enforce readiness, a report only (never flips the mode)
    url, token = sharedlocks.settings()
    try:
        jrows, damaged = journal.entries(days=sharedlocks.READY_DAYS), ""
    except (journal.JournalError, OSError) as exc:      # v23 review: reported below, never a failed doctor
        jrows, damaged = [], str(exc)
    ready = sharedlocks.readiness(jrows, url, token)
    if damaged:
        ready["ready"] = False
        ready["gaps"] = list(ready.get("gaps") or []) + [f"write journal damaged ({damaged})"]
        problems.append({"kind": "journal_damaged", "sites": [], "text": f"{damaged}: new engine writes are held until it reads"})
    report["shared_locks"] = ready
    log("doctor: " + sharedlocks.readiness_line(ready))
    from .. import coord, coord_readiness
    report["writer_readiness"] = coord_readiness.check(
        (s.domain for s in cfg.sites if getattr(s, "wordpress", True)), today=today, co=coord.active())
    log("doctor: " + coord_readiness.line(report["writer_readiness"]))
    dead = journal_dead_letters(today)          # v22 (C32.B)
    from .. import prepared
    if prepared.unreadable_rows(today, [s for s in cfg.sites if getattr(s, "wordpress", True)]):   # v23 review 2
        problems.append({"kind": "prepared_receipt_unreadable", "sites": [],
                         "text": "a prepared repair receipt does not parse: prune and merges on its site are held"})
    # v22 review: locks-check's report (aeo/lockscheck.py) is its own; doctor rebuilds the file and keeps it
    if isinstance(old.get("locks_check"), dict):
        report["locks_check"] = old["locks_check"]
    ctl = control_api_setup()
    if ctl:
        report["control_api"] = ctl
        if ctl.get("problem"):
            problems.append({"kind": "control_api", "sites": [], "text": ctl["problem"]})
    if dead:
        log(f"doctor: {dead} write(s) with an outcome unresolved over {journal.DEAD_LETTER_RUNS} runs: owner rows")
    if auto["stale"]:
        problems.append({"kind": "autopilot", "sites": [], "text": (
            f"Autopilot: last morning run {auto['last_morning']} ({(today - _d(auto['last_morning'])).days} days ago)"
            if auto["last_morning"] else "Autopilot: no finished morning run on record (data/runs)")
            + "; check the scheduled workflow runs (aeo-tick, aeo-autopilot) on GitHub Actions"})
    # per site next to the summary: {<domain>: {<source>: {end, age_days, max_age_days, status}}}; the portfolio-wide
    # "autopilot" source next to them (docs/engine-contracts.md D)
    report["freshness"] = {"cadence_days": CADENCE_DAYS, "stale": overdue, "autopilot": auto, **dict(sorted(fresh.items()))}
    store.write_json(store.data("connections.json"), report)
    for p in problems:
        log("doctor: " + p["text"])
    for src in CADENCE_DAYS:
        rows = [r for r in overdue if r["source"] == src]
        if rows:
            aged = [r for r in rows if r["age_days"] is not None]
            log(f"doctor: {CADENCE_LABEL[src]} older than {CADENCE_DAYS[src]} day(s) on {len(rows)} site(s)"
                + (f", oldest {max(r['age_days'] for r in aged)} days" if aged else "")
                + (f", {len(rows) - len(aged)} with none" if len(aged) < len(rows) else ""))
    if not problems and not overdue:
        log(f"doctor: search data fresh on all {len(sites)} sites")
    out = {"problems": len(problems), "stale_sources": len(overdue),
           "api": {k: v for k, v in env.items() if k in ("GSC_SERVICE_ACCOUNT_JSON", "BING_API_KEY")}}
    if off:
        out["ai"] = "not used (owner decision)"
    return out


def freshness_line(domain: str, today: date | None = None) -> str:
    """One standup line when this site's search data is stale or missing; empty when fresh."""
    rep = store.read_json(store.data("connections.json"), {}) or {}
    v = (rep.get("sites") or {}).get(domain)
    if not v:
        return ""
    bad = [(k, v[k]) for k in ("gsc", "url_inspection", "bing", "ga4") if isinstance(v.get(k), dict) and v[k].get("status") != "ok"]
    gsc = v.get("gsc") if isinstance(v.get("gsc"), dict) else {}
    coverage = (f"Search Console sees {gsc.get('pages', 0)} of {gsc.get('sitemap_urls')} sitemap URLs "
                f"→ check the property type and the service account's access") if gsc.get("coverage_low") else ""
    ev = gsc.get("inspection") if isinstance(gsc.get("inspection"), dict) else {}
    if coverage and gsc.get("coverage_cause") == "index_loss" and _d(ev.get("date")):
        sup = ((store.read_json(store.data("indexation", f"{domain}.json"), {}) or {}).get("suppression") or {})
        clear = scchecks.manual_clear(domain, today) if sup.get("suppressed") else None
        crawled = (f"Google crawled {sup['crawled_30d']} of {sup['total']} in 30 days; "
                   if clear and sup.get("crawled_30d") is not None and sup.get("total") else "")
        todo = (f"{crawled}no manual action or security issue as of {clear}; {CAUSE_SHORT}; watch, remedy: the "
                "content-triage queue" if clear else
                "Google has almost stopped crawling (observed; a site-level cause is likely, not proven): check Search "
                "Console → Security & Manual actions, Removals and Crawl stats"
                if sup.get("suppressed") else "internal links, sitemap hygiene, recrawl")
        coverage = (f"Google indexes {ev.get('indexed', 0)} of {ev.get('inspected', 0)} inspected sitemap URLs "
                    f"(URL Inspection {store.fmt_short(_d(ev['date']))}) → index loss, not the property: {todo}")
    if not bad:
        return f"⚠ Data: {coverage}" if coverage else ""
    env = rep.get("secrets_in_this_run") or {}
    need = {"gsc": "GSC_SERVICE_ACCOUNT_JSON", "url_inspection": "GSC_SERVICE_ACCOUNT_JSON", "bing": "BING_API_KEY", "ga4": "GSC_SERVICE_ACCOUNT_JSON"}
    hint = FIX if any(not env.get(need[k]) for k, _ in bad) else "keys are set: check the pull step's log"
    parts = []
    for k, e in bad:
        label = {"gsc": "Search Console", "url_inspection": "URL Inspection", "bing": "Bing", "ga4": "GA4"}[k]
        end = _d(e["end"])
        parts.append(f"{label} missing" if not end else f"{label} to {store.fmt_short(end)} ({e['age_days']}d old)")
    return "⚠ Data: " + ", ".join(parts) + f" → {hint}" + (f"; {coverage}" if coverage else "")
