"""What every open action is worth, who does it, and in what order (contract A, docs/engine-contracts.md).

apply(cfg, day) runs at the start of every standup (and before the plan and the weekly report pick their actions).
It writes onto each OPEN row of data/actions.json:

  priority    P1..P4 from value and confidence; ties fall back to the date added (sort_key)
  value       an estimate (always "est.") in `unit`, or None when no data supports one
  unit        clicks/28d | ai_sessions/28d | pages | None; values in different units are never added or compared
  basis       the evidence the value rests on
  confidence  high (observed clicks on the pages a blocker hits) | medium | low
  executor    auto (an auto_fix kind the fixer does on this site) | owner | info (monitor only: never in Do next)

How a row is valued, by what it is:
  - search findings (gsc, seo opportunities, indexation, internal links): the 90-day plan's gap with the same action
    key (plan.gather stores `action_key`), at the plan's confidence (which impact.py's observed lifts can move);
    without a plan gap, the finding's own est. clicks
  - blockers (crawler status / noindex / canonical / robots regressions, publish-to-index "restore HTTP", quality,
    URL triage): the Search Console clicks of the 28 days on the URLs involved: clicks at risk, not a gain
  - AI-only work (llms.txt, entity, AI-crawler access, answer-first intros, citations): AI-assistant sessions from
    data/geo/<domain>.json ai_visibility (contract B) when it is measured, else unvalued
  - monetization, refresh asks, Bing counts and title templates: unvalued (no unit the data supports)

It also keeps the tracker honest every day: declines and refreshes are held while a Google core or spam update
settles (updates.evaluation_hold), monitor-only declines and a stale ask for the Search Console secret are closed,
duplicate edit-velocity rows are merged, and the owner labels "Eng", "agent" and "unassigned" become the configured
owner unless the fixer really does the work.

archive(day) moves done actions older than 30 days to data/actions-archive/<yyyy-mm>.jsonl; history() reads them back.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from urllib.parse import urlsplit

from . import execution, scchecks, store
from .config import Config, Site, norm_url

CLICKS, AI, PAGES = "clicks/28d", "ai_sessions/28d", "pages"
UNIT_RANK = {CLICKS: 0, AI: 1, PAGES: 2, None: 3}
CONF_WEIGHT = {"high": 1.0, "medium": 0.6, "low": 0.35}
# P1 from / P2 from, on value x confidence weight
RISK_WEIGHT = {"low": 1, "medium": .7, "high": .35}
# v22 (C32.E): how current the evidence is: the row's last_seen (the day its module last found it) against the run day.
# A factor within one unit only (units are never added: the unit sorts before the value)
FRESH_WEIGHT = ((7, 1.0), (28, 0.7))      # seen within 7 days: 1; within 28: 0.7; older: STALE_WEIGHT
STALE_WEIGHT = 0.4
UNKNOWN_FRESH = 0.7                        # no last_seen: neither fresh nor stale
THRESHOLDS = {CLICKS: (30.0, 10.0), AI: (20.0, 5.0)}
PAGES_P3 = 10                        # a "pages" count is P3 from this many pages, else P4
OWNER_LABELS = {"eng", "agent", "unassigned", "owner", "watch", "grouped"}
HELD_SOURCES = ("gsc:declining_page", "gsc:site_drop")      # plus every "refresh" row
# indexation asks that become watch items (info) once the owner's Search Console checks are on file (aeo/scchecks.py)
WATCH_SOURCES = ("index:site_suppression", "index:crawl_dropped", "index:crawl_resumed")
# rows whose priority is the owner's decision, not their value (v25, C36.D: trust pages noindexed by anyone, P1)
FIXED_PRIORITY = {"pages:trust_noindex": "P1"}
ARCHIVE_AFTER_DAYS = 30
ARCHIVE_DIR = "actions-archive"
# The owner queue (C17.C). The default view shows a row when it is P1/P2 or carries an estimated gain of at least
# FOCUS_MIN_VALUE clicks or AI-assistant sessions per 28 days (an estimate under one rounds to nothing at this data's
# precision; a page count measures the size of the work, not what it is worth). Everything else stays behind "show all".
FOCUS_UNITS = (CLICKS, AI)
FOCUS_MIN_VALUE = 1.0
# Expiry of event-style asks (C17.C), never a C6 source: these modules raise an ask when they see something and stamp
# last_seen each time they see it again; none of them recomputes all its findings, so store.sweep may not close their
# rows. A row is closed as expired when its module ran cleanly on the site EXPIRE_RUNS times since it last raised it
# (clean_run: a failed, skipped, capped or bot-walled run is not "gone") and EXPIRE_DAYS have passed (a weekly module
# had its weekly run).
# source -> the run step (data/runs/<day>-<slot>.json "steps") that raises it. Not here: quality (closes its own ask
# after 14 clean days), refresh (the owner's own obligations, C3), updates, indexation (its own close), the crawler
# (regressions: blockers verified by the standup), fix:* (failed reverts and other safety asks).
# publish-to-index is not here since v14: its rows are judged by their own pages (publish_index.reconcile_rows, C24.J)
EXPIRE_SOURCES = {"entity audit": "entity", "lost-citation alert": "alert", "answer accuracy": "answer-intel"}
EXPIRE_RUNS = 3
EXPIRE_DAYS = 7
# asks that never expire, whatever their priority: a page answering an error, noindexed, canonicalised elsewhere or
# blocked by robots. publish-index re-checks a page only when its lastmod changes, so its silence says nothing here
EXPIRE_NEVER = re.compile(r"restore HTTP|\bHTTP [45]\d\d\b|noindex|canonical|robots", re.I)

# crawler regression codes (crawler.py FIX_TEXT): what blocks Google search, what only AI crawlers or llms.txt
SEARCH_BLOCKERS = {"status": "high", "robots_meta": "high", "canonical": "high", "bytes_drop": "medium",
                   "redirect_chain": "medium", "title_missing": "medium", "h1_missing": "low", "sitemap_drop": "medium",
                   "jsonld_removed": "low", "org_removed": "low"}
AI_CODES = {"app_shell", "ua_mismatch", "robots_txt", "robots_training", "llms_drop", "llms_404"}
PUBLISH_BLOCKER = re.compile(r"restore HTTP|noindex|canonical|robots", re.I)
PUBLISH_AI = re.compile(r"llms\.txt|GPTBot|AI crawler", re.I)
PUBLISH_SEO_META = re.compile(r"\b(?:shorten|lengthen) the (?:title|meta description)\b|\badd a meta description\b", re.I)
AI_SOURCES = ("entity audit", "lost-citation alert", "comparison monitor", "citation hunt", "reddit", "docs pass", "geo",
              "answer accuracy")
CLICK_SOURCES = ("gsc:", "seo:", "index:", "links", "triage:")
# indexation findings the module marks "unvalued" (est_clicks 0.0 is a placeholder, never a value); site-level
# suppression is a blocker whose pages are not listed, so it lands at P2
INDEX_UNVALUED = ("index:site_suppression", "index:noindex_live", "index:crawl_resumed", "index:crawl_dropped")
MONITOR = re.compile(r"\bmonitor\b[^.]*\bno on-page fix\b", re.I)
GROUPED = re.compile(r"\bon (\d+) (?:new/updated )?page\(s\)")
# fixer result values that mean the fixer reached the site (fixer.COUNTED)
FIXER_REACHED = ("live", "saved", "unverified", "unconfirmed")


# ---------------- order ----------------

def weight(r: dict) -> float:
    """value x confidence weight; -1 for an unvalued row, so it sorts after every valued one of its priority."""
    v = r.get("value")
    return -1.0 if v is None else float(v) * CONF_WEIGHT.get(r.get("confidence") or "low", 0.35)


def critical(r: dict) -> bool:
    """An open row that reports a problem there is now and somebody can act on (C31.E): never a closed row, nor one the
    engine only watches ("No manual action or security issue (checked …)" is good news under a blocker's source)."""
    if r.get("status") == "done" or r.get("executor") == "info" or r.get("execution") == "MONITOR":
        return False
    return bool(r.get("blocker") or r.get("source") in {
        "index:site_suppression", "index:crawl_dropped", "triage:server_error",
        "regression:noindex", "regression:canonical", "regression:robots"})


def freshness(r: dict, day: date) -> float:
    """v22 (C32.E): FRESH_WEIGHT of the row's last_seen on `day`; UNKNOWN_FRESH without one."""
    try:
        age = (day - date.fromisoformat(str(r.get("last_seen") or "")[:10])).days
    except ValueError:
        return UNKNOWN_FRESH
    return next((w for d, w in FRESH_WEIGHT if age <= d), STALE_WEIGHT)


def rank_value(r: dict) -> float:
    """Value x confidence (the probability the estimate holds, from the evidence's quality) x freshness x risk discount,
    for rows of one unit; -1 unvalued. Risk is the penalty for cost of being wrong and for what cannot be undone (high:
    redirects, noindex, merges). Never divided by the handler's cost: most rows have no measured cost (C31.E); cost
    breaks ties only. `freshness` is set by apply() (1 when absent, so an unapplied row is not penalised)."""
    v = weight(r)
    f = r.get("freshness")
    return v if v < 0 else v * RISK_WEIGHT.get(r.get("risk"), .7) * (f if isinstance(f, (int, float)) else 1.0)


def sort_key(r: dict) -> tuple:
    """Critical rows, then priority, then unit (clicks before AI sessions before page counts), then the risk-discounted
    weighted value; between equal values the cheaper measured handler first and an unmeasured one last, then the date
    added and the id. One tuple per row, so the order is total and transitive (aeo/dashboard/app.js sortKey mirrors it).
    A row apply() has not reached yet sorts after every prioritised one, by its legacy impact."""
    p = str(r.get("priority") or "")
    if not re.fullmatch(r"P[1-4]", p):
        return (9, 9, -float(r.get("impact") or 0), str(r.get("added", "")), r.get("id", 0))
    # v18 (C27.G): on an indexation-first site, rows on pages with search history or inlinks lead their priority
    cost = r.get("cost_seconds")
    known = isinstance(cost, (int, float)) and cost > 0
    return (0 if critical(r) else 1, int(p[1]), 0 if r.get("index_evidence") else 1,
            UNIT_RANK.get(r.get("unit"), 3), str(r.get("unit") or ""), r.get("value") is None,
            -rank_value(r), float(cost) if known else float("inf"),
            str(r.get("added", "")), r.get("id", 0))


def doable(r: dict) -> bool:
    """Whether a row may appear in a "Do next" list: open, not monitor-only, not held for a Google update, not a member
    of a group row (v14: the group row is the to-do, C24.H)."""
    return r.get("status") != "done" and r.get("executor") != "info" and not r.get("held") and not r.get("grouped_into")


def do_next(rows: list[dict], limit: int) -> list[dict]:
    return sorted([r for r in rows if doable(r)], key=sort_key)[:limit]


def in_focus(r: dict) -> bool:
    """In the owner's default view (dashboard and Monday post): doable, and P1/P2 or an estimated gain of at least
    FOCUS_MIN_VALUE clicks or AI-assistant sessions per 28 days."""
    if not doable(r):
        return False
    v = r.get("value")
    return str(r.get("priority") or "") in ("P1", "P2") or \
        (isinstance(v, (int, float)) and r.get("unit") in FOCUS_UNITS and v >= FOCUS_MIN_VALUE)


def group_key(r: dict) -> str:
    """The identity of a cross-site template ask: the same source and the same words (store.template_key)."""
    return store.template_key(r)


def group_lead(rows: list[dict]) -> dict:
    """The row a cross-site template ask is shown as: the best-sorted one in the default view, else the best-sorted
    one (so a P1 on one site is never hidden behind another site's P3)."""
    return min(rows, key=lambda r: (not in_focus(r), sort_key(r)))


def label(r: dict) -> str:
    """ "P1 · est. +28 clicks/28d, medium conf." or "P3 · unvalued" for a post line."""
    p = r.get("priority") or ""
    if r.get("value") is None:
        return f"{p} · unvalued".strip(" ·")
    v = r["value"]
    num = f"{v:,.0f}" if abs(v) >= 10 else f"{v:,.1f}".rstrip("0").rstrip(".")
    sign = "" if r.get("unit") == PAGES else "+"
    return f"{p} · est. {sign}{num} {r.get('unit')}, {r.get('confidence')} conf.".strip(" ·")


# ---------------- site context ----------------

class SiteData:
    """What apply() reads once per site."""

    def __init__(self, cfg: Config, site: Site, day: date, gaps: list[dict] | None = None, runs: dict | None = None):
        from .modules import updates
        from .searchdata import load as load_search
        self.site, self.day, self.cfg = site, day, cfg
        sd = load_search(site.domain)
        self.meta = sd.meta or {}
        self.clicks = {k: float(v.get("clicks") or 0) for k, v in sd.pages.items()} if sd.pages else None
        if gaps is None:
            gaps = (store.read_json(store.data("plan", f"{site.domain}.json"), {}) or {}).get("gaps") or []
        self.gaps: dict[str, list[dict]] = {}       # by action key, and by the action's text key (rows raised before
        self.text_gaps: dict[str, list[dict]] = {}  # their module passed a stable key carry that one)
        for g in gaps:
            if isinstance(g, dict) and g.get("action_key"):
                self.gaps.setdefault(str(g["action_key"]), []).append(g)
                self.text_gaps.setdefault(str(g.get("text_key") or store._key(str(g.get("title", "")))), []).append(g)
        geo = store.read_json(store.data("geo", f"{site.domain}.json"), {}) or {}
        self.ai = geo.get("ai_visibility") if isinstance(geo.get("ai_visibility"), dict) else None
        q = store.read_json(store.data("quality", f"{site.domain}.json"), {}) or {}
        self.bulk = ((q.get("edit_velocity") or {}).get("bulk")) or None
        self.hold, self.why = updates.evaluation_hold(day, site.domain)
        self.auto = set(cfg.fixes_for(site))
        self.fixer_ready = fixer_ready(site.domain, day)
        self.runs = runs if runs is not None else {}      # (step, site) -> [(day, result)]: routing reads the gates
        from .routing import index_first
        self.index_first = index_first(site.domain)
        self._evidence: dict[str, dict] | None = None

    def page_evidence(self) -> dict[str, dict]:
        """norm_url -> {"clicks", "impressions", "inlinks"}: Google clicks and impressions over the whole 16-month
        history (gsc_page_weekly_16m.csv) and inlinks from the page audit. Read once, only on an indexation-first site."""
        if self._evidence is None:
            import csv
            from .searchdata import folder
            out: dict[str, dict] = {}
            p = folder(self.site.domain) / "gsc_page_weekly_16m.csv"
            if p.exists():
                with p.open(newline="", encoding="utf-8") as f:
                    for row in csv.DictReader(f):
                        e = out.setdefault(norm_url(row.get("page") or ""), {"clicks": 0.0, "impressions": 0.0, "inlinks": 0})
                        for k in ("clicks", "impressions"):
                            try:
                                e[k] += float(row.get(k) or 0)
                            except ValueError:
                                pass
            audit = store.read_json(store.data("audit", f"{self.site.domain}.json"), {}) or {}
            for row in audit.values() if isinstance(audit, dict) else []:
                if isinstance(row, dict) and row.get("url"):
                    e = out.setdefault(norm_url(row["url"]), {"clicks": 0.0, "impressions": 0.0, "inlinks": 0})
                    try:
                        e["inlinks"] = int(row.get("inlinks") or 0)
                    except (TypeError, ValueError):
                        pass
            self._evidence = out
        return self._evidence


def index_evidence(r: dict, sx: "SiteData") -> int:
    """On an indexation-first site (routing.index_first): how many of the row's pages have Google impressions or
    clicks in the 16-month history or at least one inlink (real source evidence only; 0 when none or no URL)."""
    urls, _ = row_urls(r, sx.site)
    ev = sx.page_evidence()
    return sum(1 for u in urls if (e := ev.get(norm_url(u))) and (e["impressions"] > 0 or e["clicks"] > 0 or e["inlinks"] > 0))


def fixer_ready(domain: str, day: date) -> bool:
    """The fixer can write to this site: its WP_AUTH secret is in this run, or the fixer reached it in the last 30 days."""
    from .wp import auth_for
    if auth_for(domain):
        return True
    since = str(day - timedelta(days=30))
    return any(r.get("result") in FIXER_REACHED and str(r.get("date", "")) >= since
               for r in store.read_json(store.data("fixes", f"{domain}.json"), []) or [] if isinstance(r, dict))


def row_urls(r: dict, site: Site) -> tuple[list[str], int]:
    """(the URLs a row names, how many pages it says it covers): its `urls` list when it has one, else its link and
    the addresses or "e.g." paths in its text."""
    if r.get("urls"):
        urls = [str(u) for u in r["urls"]]
        return urls, len(urls)
    found = [r.get("link") or ""] + re.findall(r"https?://[^\s,;)]+", r.get("action", ""))
    found += [site.abs(p) for p in re.findall(r"e\.g\. (/[^\s,;)]*)", r.get("action", ""))]
    urls = list(dict.fromkeys(u.rstrip(".,)") for u in found if u.startswith("http") and site.owns(u)))
    g = GROUPED.search(r.get("action", ""))
    return urls, max(int(g.group(1)) if g else 1, len(urls))


# ---------------- value ----------------

def _v(value, unit, basis, confidence) -> dict:
    return {"value": None if value is None else round(float(value), 1), "unit": None if value is None else unit,
            "basis": basis, "confidence": confidence}


def conf_label(c: float | None) -> str:
    """The plan's numeric confidence haircut as a label."""
    return "medium" if (c or 0) >= 0.5 else "low"


def at_risk(r: dict, sx: SiteData, confidence: str, what: str) -> dict:
    """Search Console clicks of the last 28 days on the URLs a blocker hits: clicks at risk, observed."""
    urls, n = row_urls(r, sx.site)
    if sx.clicks is None:
        return {**_v(None, None, f"{what}: no Search Console page data", "low"), "blocker": True}
    if not urls:
        return {**_v(None, None, f"{what}: the URLs are not listed", "low"), "blocker": True}
    clicks = sum(sx.clicks.get(norm_url(u), 0.0) for u in urls)
    part = "" if len(urls) >= n else f" (floor: {len(urls)} of {n} URLs listed)"
    return {**_v(clicks, CLICKS, f"{what}: GSC 28d clicks at risk on {len(urls)} URL(s){part}",
                 confidence if len(urls) >= n else ("medium" if confidence == "high" else "low")), "blocker": True}


def ai_value(r: dict, sx: SiteData, sitewide: bool = False) -> dict:
    """AI-assistant sessions (GA4, last 28 days) on the pages a row names, or on the site for site-wide work."""
    ai = sx.ai
    if not ai or ai.get("status") == "missing":
        return _v(None, None, "AI visibility: not measured", "low")
    if ai.get("status") != "measured":
        return _v(None, None, "AI visibility: too few sessions to judge", "low")
    if sitewide:
        if ai.get("sessions") is None:
            return _v(None, None, "AI visibility: no session count", "low")
        return _v(ai["sessions"], AI, f"GA4 28d: {ai['sessions']} AI-assistant sessions on the whole site (site-wide fix)", "low")
    pages = {norm_url(p.get("url", "")): p.get("sessions") for p in ai.get("pages") or [] if isinstance(p, dict)}
    urls, _ = row_urls(r, sx.site)
    hits = [pages[norm_url(u)] for u in urls if norm_url(u) in pages and pages[norm_url(u)] is not None]
    if not hits:
        return _v(None, None, "not among the top AI-assistant landing pages (GA4 28d)", "low")
    return _v(sum(hits), AI, f"GA4 28d: {sum(hits)} AI-assistant sessions on {len(hits)} page(s)", "medium")


def plan_value(r: dict, sx: SiteData) -> dict | None:
    """The plan gap(s) with this row's action key: est. clicks per 28 days at the plan's confidence."""
    key = str(r.get("key") or "")
    gaps = sx.gaps.get(key) or sx.text_gaps.get(key) or sx.text_gaps.get(store._key(str(r.get("action", ""))))
    if not gaps:
        return None
    est = sum(g.get("est_clicks_28d", g.get("raw_monthly_clicks", 0) / (30 / 28)) for g in gaps)
    conf = max((g.get("confidence") or 0) for g in gaps)
    ev = gaps[0].get("evidence", "")
    basis = (f"plan: {len(gaps)} gaps, " if len(gaps) > 1 else "plan: ") + f"est. {est:.0f} clicks/28d at {conf:.0%} conf." \
        + (f" ({ev[:80]})" if ev else "") + (f"; {gaps[0]['confidence_basis']}" if gaps[0].get("confidence_basis") else "")
    return _v(est, CLICKS, basis, conf_label(conf))


def crawler_code(r: dict) -> str:
    k = str(r.get("key") or "")
    if str(r.get("source", "")).endswith(":robots"):
        return "robots_txt"
    m = re.match(r"crawler (\S+)", k)
    return m.group(1) if m else ""


def value_of(r: dict, sx: SiteData) -> dict:
    src, text = str(r.get("source", "")), str(r.get("action", ""))
    if src == "pages:trust_noindex":
        _, n = row_urls(r, sx.site)
        return _v(n, PAGES, f"{n} trust page(s) noindexed by another writer; not valued in clicks (P1: owner decision)", "high")
    if src == "gsc:declining_page" and MONITOR.search(text):
        return _v(0, CLICKS, "monitor only: lower demand at a held position; no on-page fix indicated", "medium")
    if src.startswith("crawler monitor"):
        code = crawler_code(r)
        if code == "vantage":
            return _v(None, None, "bot protection hides the pages from the engine's checks; not a search blocker", "low")
        if code in AI_CODES:
            return ai_value(r, sx, sitewide=code.startswith("robots"))
        return at_risk(r, sx, SEARCH_BLOCKERS.get(code, "medium"), f"crawler {code or 'regression'}")
    if src == "publish-to-index":
        if str(r.get("key", "")).startswith("crawler vantage"):
            return _v(None, None, "bot protection hides the pages from the engine's checks; not a search blocker", "low")
        if PUBLISH_BLOCKER.search(text):
            return at_risk(r, sx, "high", "publish check")
        if PUBLISH_AI.search(text):
            return ai_value(r, sx)
        _, n = row_urls(r, sx.site)
        return _v(n, PAGES, f"{n} page(s) fail a publish check; not valued in clicks", "low")
    if src == "quality":
        b = sx.bulk
        if b and b.get("clicks_28d") is not None:
            return {"blocker": True, **_v(b["clicks_28d"], CLICKS, f"GSC 28d clicks on {b.get('visible', b.get('owner_modified'))} of the "
                      f"{b.get('owner_modified')} posts redated by hand on {b.get('date')} (risk, not a measured loss)", "low")}
        return _v(None, None, "quality: the redated posts' clicks are not recorded yet", "low")
    if src.startswith(AI_SOURCES):
        return ai_value(r, sx, sitewide=src in ("entity audit", "answer accuracy"))
    if src == "seo:template":
        return _v(None, None, "sitewide title template; no click estimate the data supports", "low")
    if src == "gsc:site_drop":
        return _v(r.get("impact") or 0, CLICKS, f"observed: clicks fell {r.get('impact') or 0:.0f} in 28 days", "medium")
    if src in INDEX_UNVALUED:
        f = _v(None, None, f"{src[6:]}: indexation finding with no click estimate the data supports", "low")
        return {**f, "blocker": True} if src == "index:site_suppression" else f
    if src == "triage:noindex":     # a count of noindex URLs by group: no URL list to price, and not a regression
        return _v(None, None, "noindex review: no click estimate the data supports", "low")
    if src.startswith("triage:"):
        return at_risk(r, sx, "medium", "URL triage")
    if src == "demand":    # aeo/modules/demand.py: a page or section for searches no page answers
        est = float(r.get("impact") or 0)
        return (_v(est, CLICKS, f"est. {est:.0f} clicks/28d if the page or section reaches position 10", "low") if est
                else _v(None, None, "demand brief; its value is counted in the search-console ask it overlaps", "low"))
    if src.startswith(CLICK_SOURCES):
        pv = plan_value(r, sx)
        if pv:
            return pv
        if src == "seo:video":
            return _v(None, None, "video idea; unvalued", "low")
        if src == "index:technical":
            return at_risk(r, sx, "high", "index technical")
        est = float(r.get("impact") or 0)
        return _v(est, CLICKS, f"finding est. {est:.0f} clicks/28d (no plan gap)", "low")
    if src.startswith("bing:"):
        return _v(None, None, "Bing reports URL counts, not clicks", "low")
    if src.startswith("monetization"):
        return _v(None, None, "monetization: not valued in clicks", "low")
    if src == "refresh":
        return _v(None, None, "refresh follow-up; unvalued", "low")
    return _v(None, None, "constant (no data)", "low")


def priority_of(f: dict, executor: str, blocker: bool = False) -> str:
    """P1-P4 from the value weighted by confidence. A blocker (clicks at risk) never drops below P3, and is P2 when
    the pages it hits are not known; an unvalued row is P3; a zero value or a short page count is P4."""
    if executor == "info":
        return "P4"
    v, unit = f["value"], f["unit"]
    if v is None:
        return "P2" if blocker else "P3"
    if unit == PAGES:
        return "P3" if v >= PAGES_P3 else "P4"
    if v <= 0:
        return "P3" if blocker else "P4"
    w = v * CONF_WEIGHT[f["confidence"]]
    p1, p2 = THRESHOLDS.get(unit, THRESHOLDS[CLICKS])
    return "P1" if w >= p1 else "P2" if w >= p2 else "P3"


# ---------------- executor ----------------

def fix_kind(r: dict) -> str | None:
    """The auto_fix kind that does this row's work, if one does (routing.kind_of, C24.A)."""
    from .routing import kind_of
    return kind_of(r)


def executor_of(r: dict, sx: SiteData) -> str:
    return route_of(r, sx)[0]


def route_of(r: dict, sx: SiteData) -> tuple[str, str]:
    """(executor, why): monitor-only declines and watched indexation rows are info; the rest is routing.route."""
    from .routing import route
    if r.get("source") == "gsc:declining_page" and MONITOR.search(str(r.get("action", ""))):
        return "info", "monitor only: lower demand at a held position"
    if r.get("source") in WATCH_SOURCES and scchecks.manual_clear(str(r.get("site") or sx.site.domain), sx.day):
        return "info", "no manual action on record: the crawl is watched"   # a suppressed site's crawl is watched, not checked
    return route(r, sx)


# ---------------- apply ----------------

def _close_stale(cfg: Config, site: Site, sx: SiteData, day: date) -> int:
    """Closes that no module makes on its own schedule: monitor-only declines (gsc), the ask for a Search Console
    secret once Search Console runs from the API, duplicate edit-velocity rows (quality), and what routing.close_stale
    finds finished (v14, C24.F)."""
    from . import quality, routing
    from .modules import gsc
    n = gsc.close_monitor_only(site.domain, day)
    n += routing.close_stale(site, day, sx.runs, sx.fixer_ready)
    n += 1 if quality.merge_velocity_rows(site.domain, day) else 0
    n += merge_duplicates(site.domain, day)
    api = api_window(site.domain, sx.meta)
    if api:
        for r in store.open_actions(site.domain):
            if r.get("source") == "gsc:site_drop" and "GSC_SERVICE_ACCOUNT_JSON" in str(r.get("action", "")):
                n += store.close_action(r["id"], day, f"Search Console runs from the API (GSC_SERVICE_ACCOUNT_JSON is set: {api}); "
                                                       "the weekly period-over-period run names the pages and queries")
    return n


def _runs_by_step(day: date) -> dict[tuple[str, str], list[tuple[str, dict]]]:
    """(step, site) -> [(day, the step's result on the site)] of the run records (data/runs/*.json, up to `day`) in
    which the step finished on the site: a site result that is a dict and did not fail."""
    out: dict[tuple[str, str], list[tuple[str, dict]]] = {}
    folder = store.data("runs")
    for p in sorted(folder.glob("*.json")) if folder.exists() else []:
        rec = store.read_json(p, {}) or {}
        d = str(rec.get("day") or "")
        if not d or d > str(day) or not isinstance(rec.get("steps"), dict):
            continue
        for step, res in rec["steps"].items():
            if not isinstance(res, dict):
                continue
            for site, r in res.items():
                if isinstance(r, dict) and not r.get("failed"):
                    out.setdefault((step, site), []).append((d, r))
    return out


def _num0(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == 0


def clean_run(step: str, res: dict, r: dict) -> bool:
    """Whether a run of `step` (its result on the site) looked everywhere it could have raised the ask `r` again: not
    skipped, and nothing it could not check. publish-index: no page unverifiable (bot wall) and none left queued by
    its check cap (pending_checks, recovery_pending). entity: every profile read (`unchecked` 0; a record without the
    count is not clean). alert: a run skipped for "no engines" still judged the AI landing pages from GA4, so it is
    clean for those asks (key "ai landing loss ...") when it did (ai_losses not null), never for answer-engine asks."""
    if res.get("failed"):
        return False
    if step == "publish-index":
        return not res.get("skipped") and all(not res.get(k) for k in ("unverifiable", "pending_checks", "recovery_pending"))
    if step == "entity":
        return not res.get("skipped") and _num0(res.get("unchecked"))
    if step == "alert":
        if str(r.get("key") or "").startswith("ai landing loss"):
            return res.get("skipped") in (None, "no engines") and res.get("ai_losses") is not None
        return not res.get("skipped")
    return not res.get("skipped")


def expire_events(domain: str, day: date, runs: dict | None = None) -> int:
    """Close the owner's event-style asks (EXPIRE_SOURCES) their module stopped raising: open, the owner's (not the
    engine's, not watch-only), not in the default view (in_focus: never a P1/P2 or valued row), never a blocker
    (EXPIRE_NEVER: HTTP status, noindex, canonical, robots), last raised EXPIRE_DAYS or more ago, and the module
    finished EXPIRE_RUNS clean runs on the site after that day (clean_run: no bot wall, nothing left by a cap). The
    evidence says "expired". An ask raised again later opens a new row. Returns how many closed."""
    runs = _runs_by_step(day) if runs is None else runs
    n = 0
    for r in store.open_actions(domain):
        step = EXPIRE_SOURCES.get(str(r.get("source", "")))
        if not step or r.get("executor") in ("auto", "info") or in_focus(r) or EXPIRE_NEVER.search(str(r.get("action", ""))):
            continue
        seen = str(r.get("last_seen") or r.get("added") or "")[:10]
        if not seen or seen > str(day - timedelta(days=EXPIRE_DAYS)):
            continue
        after = sorted({d for d, res in runs.get((step, domain), []) if d > seen and clean_run(step, res, r)})
        if len(after) >= EXPIRE_RUNS:
            n += store.close_action(r["id"], day, f"expired: {r.get('source')} has not raised it since {seen}, over "
                                                   f"{len(after)} clean runs of `{step}` on this site ({after[0]}..{after[-1]})")
    return n


def merge_duplicates(domain: str, day: date) -> int:
    """Close an open row that repeats another open row of the site word for word from the same source (a key
    changed under it): the oldest stays and takes the most recently seen twin's last_seen and key (the key its source
    reports now, so the sweep, C6, still finds it). Returns how many closed."""
    rows = store.open_actions(domain)
    first: dict[str, dict] = {}
    n = 0
    for r in sorted(rows, key=lambda x: x.get("id", 0)):
        k = group_key(r)
        if k not in first:
            first[k] = r
            continue
        keep = first[k]
        if str(r.get("last_seen") or "") > str(keep.get("last_seen") or ""):
            keep = store.update_action(keep["id"], last_seen=r["last_seen"], **({"key": r["key"]} if r.get("key") else {})) or keep
            first[k] = keep
        n += store.close_action(r["id"], day, f"duplicate of #{keep['id']} (same source, same words)")
    return n


def mark_groups(rows: list[dict], order: list[str]) -> int:
    """Write `group` (group_key) and `group_sites` (the sites, in sites.yaml order) onto every open row whose source
    and words are open on two or more sites and point at the same third-party link (store.site_free: one Done closes
    them all); clear them elsewhere. Returns the number of groups."""
    by: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("status") != "done" and not r.get("grouped_into") and not r.get("members"):
            by.setdefault(group_key(r), []).append(r)
    rank = {d: i for i, d in enumerate(order)}
    n = 0
    for k, rs in by.items():
        sites = sorted({str(r.get("site")) for r in rs}, key=lambda d: (rank.get(d, len(rank)), d))
        one = len(sites) > 1 and store.site_free(rs)
        for r in rs:
            if one:
                r["group"], r["group_sites"] = k, sites
            else:
                r.pop("group", None)
                r.pop("group_sites", None)
        n += one
    for r in rows:
        if r.get("status") == "done":
            r.pop("group", None)
            r.pop("group_sites", None)
    return n


def api_window(domain: str, meta: dict) -> str:
    """Evidence that this engine reads Search Console from the API, or "": the gsc module's last report ran in api mode
    (data/gsc/<domain>.json), or the search data's own gsc pull came from the API."""
    rep = store.read_json(store.data("gsc", f"{domain}.json"), {}) or {}
    if "(api)" in str(rep.get("mode", "")) and rep.get("window"):
        return f"gsc report {rep.get('updated')}, {rep.get('mode')}, {rep['window'][0]}..{rep['window'][-1]}"
    g = meta.get("gsc") or {}
    return f"Search Console {g.get('start')}..{g.get('end')} from the API" if g.get("source") == "api" else ""


def apply(cfg: Config, day: date, sites: list[Site] | None = None, gaps: dict[str, list[dict]] | None = None) -> dict:
    """Write the contract-A fields onto every open action of `sites` (all by default). `gaps` (domain -> plan gaps)
    overrides the stored plan, for plan.run. Returns counts by priority and executor, and how many rows closed."""
    from . import routing
    sites = list(sites) if sites is not None else list(cfg.sites)
    runs0 = _runs_by_step(day)
    ctx = {s.domain: SiteData(cfg, s, day, (gaps or {}).get(s.domain), runs0) for s in sites}
    closed = sum(_close_stale(cfg, s, ctx[s.domain], day) for s in sites)
    rows = store.actions()
    counts = {"priority": {}, "executor": {}, "held": 0, "closed": closed, "expired": 0}
    docs: dict[str, dict] = {}
    fixc: dict[str, dict] = {}
    for r in rows:
        sx = ctx.get(r.get("site"))
        if r.get("status") == "done" or sx is None:
            continue
        f = value_of(r, sx)
        blocker = f.pop("blocker", False)
        ex, why = route_of(r, sx)
        # the execution model (v17, C26.A): what the engine does with the row first; `executor` derives from it
        d = sx.site.domain
        if d not in docs:
            docs[d] = execution.results(d)
        fields = execution.classify(r, sx, ex, why, docs[d], fixc.setdefault(d, {}))
        ex, why = fields.pop("executor"), (fields.pop("why", "") or why)
        execution.apply_row(r, fields)
        r.update(f, executor=ex, priority=FIXED_PRIORITY.get(str(r.get("source") or "")) or priority_of(f, ex, blocker),
                 freshness=freshness(r, day))
        if blocker:
            r["blocker"] = True
        else:
            r.pop("blocker", None)
        if sx.index_first and (n := index_evidence(r, sx)):
            r["index_evidence"] = n
        else:
            r.pop("index_evidence", None)
        if why:
            r["route"] = why
        else:
            r.pop("route", None)
        who = str(r.get("owner", "")).lower()
        if ex == "auto" and who in OWNER_LABELS | {cfg.owner.lower()}:
            r["owner"] = "agent"      # the engine does it
        elif ex == "info" and who in OWNER_LABELS | {cfg.owner.lower()}:
            r["owner"] = "watch"      # watched, never the owner's to-do (v14)
        elif who in OWNER_LABELS:
            r["owner"] = cfg.owner
        src = str(r.get("source", ""))
        if sx.hold and (src in HELD_SOURCES or src == "refresh"):
            r["held"] = f"held: {sx.why}"
            counts["held"] += 1
        else:
            r.pop("held", None)
        counts["priority"][r["priority"]] = counts["priority"].get(r["priority"], 0) + 1
        counts["executor"][ex] = counts["executor"].get(ex, 0) + 1
    counts["grouped"] = routing.regroup(rows, cfg.owner, day, scope=set(ctx))     # C24.H
    for r in rows:      # group rows written by regroup take the execution model too (C26.A)
        sx = ctx.get(r.get("site"))
        if sx is not None and r.get("status") != "done" and str(r.get("source", "")).startswith("group:"):
            fields = execution.classify(r, sx, str(r.get("executor") or "owner"), str(r.get("route") or ""),
                                        docs.setdefault(sx.site.domain, execution.results(sx.site.domain)), {})
            r["executor"] = fields.pop("executor")
            fields.pop("why", None)
            execution.apply_row(r, fields)
    execution.link_dependencies(rows)
    counts["execution"] = execution.counts(rows)
    counts["groups"] = mark_groups(rows, [s.domain for s in cfg.sites])
    store.save_actions(rows)
    # expiry reads the fields just written (executor, priority, value): after the save
    runs = _runs_by_step(day)
    counts["expired"] = sum(expire_events(s.domain, day, runs) for s in sites)
    if counts["expired"]:
        counts["groups"] = mark_groups(rows := store.actions(), [s.domain for s in cfg.sites])
        store.save_actions(rows)
    return counts


# ---------------- archive ----------------

def _keep_forever(r: dict) -> bool:
    """Done rows other modules read as decisions (they look for any done row with the key): the owner's own closes
    (refresh.OWNER_CLOSE), the Amazon ask (monetize) and robots.txt policy rows (crawler)."""
    ev = str(r.get("evidence") or "")
    return bool(re.search(r"(?:^|· )done: (?:(?:done|dismissed) by [^·]+? via \w+|closed by hand)\s*(?:·|$)", ev)) \
        or r.get("key") == "monetize-amazon-content-partners" or str(r.get("source", "")).endswith(":robots") \
        or bool(r.get("closed_with"))     # an owner's decision taken on another site's row of the same ask


def archive(day: date, keep_days: int = ARCHIVE_AFTER_DAYS) -> int:
    """Move done actions closed more than `keep_days` days ago to data/actions-archive/<yyyy-mm>.jsonl (by the month
    they closed). The row with the highest id always stays, so add_action never hands out an archived id again.
    Returns how many rows moved."""
    rows = store.actions()
    if not rows:
        return 0
    cutoff = str(day - timedelta(days=keep_days))
    top = max(r.get("id", 0) for r in rows)
    old = [r for r in rows if r.get("status") == "done" and str(r.get("done") or "")[:10] and str(r.get("done"))[:10] < cutoff
           and r.get("id") != top and not _keep_forever(r)]
    if not old:
        return 0
    by_month: dict[str, list[dict]] = {}
    for r in old:
        by_month.setdefault(str(r["done"])[:7], []).append(r)
    for month, part in sorted(by_month.items()):   # written before the tracker drops them: a crash keeps both copies
        have = {x.get("id") for x in store.read_jsonl(store.data(ARCHIVE_DIR, f"{month}.jsonl"))}
        store.append_jsonl(store.data(ARCHIVE_DIR, f"{month}.jsonl"), [r for r in part if r.get("id") not in have])
    gone = {id(r) for r in old}
    store.save_actions([r for r in rows if id(r) not in gone])
    return len(old)


def archived(domain: str | None = None) -> list[dict]:
    folder = store.data(ARCHIVE_DIR)
    out = []
    for p in sorted(folder.glob("*.jsonl")) if folder.exists() else []:
        out += [r for r in store.read_jsonl(p) if domain is None or r.get("site") == domain]
    return out


def history(domain: str | None = None) -> list[dict]:
    """Every action ever raised: the archive, then the tracker (open and done). An id in both counts once (the tracker's)."""
    live = [r for r in store.actions() if domain is None or r.get("site") == domain]
    ids = {r.get("id") for r in live}
    return [r for r in archived(domain) if r.get("id") not in ids] + live
