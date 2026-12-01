"""Connection doctor (daily, after the pull): where each site's search data comes from and how old it is.

Reports per site and source (Search Console, URL Inspection, Bing, GA4) the source (API, the portfolio
repository's copy, none), the last day the data covers, and its age. Stale or missing sources become
one line in the standup and a table on the dashboard, so no report silently runs on old numbers.
A Search Console source that is fresh but sees under 5% of the sitemap's URLs is reported too (problem kind
"gsc_coverage"): that points at the property or its access before it points at the site.
Secrets are only ever checked for presence, never read out.
"""
from __future__ import annotations

import os
import re
from datetime import date

from .. import store
from ..config import Config
from ..searchdata import load as load_search

STALE_DAYS = 10            # Search Console data lags 2-3 days; a weekly copy is up to 10 days old
SECRETS = ("GSC_SERVICE_ACCOUNT_JSON", "BING_API_KEY", "INDEXNOW_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY",
           "PERPLEXITY_API_KEY", "GEMINI_API_KEY", "AEO_BYPASS_TOKEN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_OWNER_CHAT_ID",
           "SLACK_OWNER_WEBHOOK_URL", "DISCORD_OWNER_WEBHOOK_URL")
FIX = "run infra/setup_secrets.py --search"
COVERAGE_MIN = 0.05        # Search Console pages / sitemap URLs below this: the data source, not the site, is suspect
COVERAGE_MIN_SITEMAP = 20  # too few sitemap URLs to judge a share
PROPERTY_DOC = "https://support.google.com/webmasters/answer/34592"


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


def site_status(domain: str, today: date, wordpress: bool) -> dict:
    sd = load_search(domain)
    m = sd.meta
    out = {"gsc": _entry(_source(m.get("gsc")), _d((m.get("gsc") or {}).get("end")), today,
                         {"pages": len(sd.pages), "page_queries": len(sd.queries)})}
    inspected = [r.get("inspected", "") for r in sd.index.values() if r.get("inspected")]
    crawl = store.read_json(store.data("crawl", f"{domain}.json"), {}) or {}
    sitemap = len(crawl.get("sitemap_urls") or [])
    if out["gsc"]["status"] != "missing" and sitemap >= COVERAGE_MIN_SITEMAP and len(sd.pages) < COVERAGE_MIN * sitemap:
        out["gsc"].update({"coverage_low": True, "sitemap_urls": sitemap, "property": (m.get("gsc") or {}).get("property", "")})
    out["url_inspection"] = _entry(_source(m.get("index") or m.get("gsc")), _d(max(inspected)) if inspected else None, today,
                                   {"urls": len(sd.index), "sitemap_urls": sitemap})
    bing_end = _d((m.get("bing") or {}).get("end"))
    crawl_end = _d(sd.bing_crawl[-1]["date"]) if sd.bing_crawl else None
    out["bing"] = _entry(_source(m.get("bing")), max([d for d in (bing_end, crawl_end) if d], default=None), today,
                         {"window_end": str(bing_end) if bing_end else None, "crawl_end": str(crawl_end) if crawl_end else None,
                          "pages": len(sd.bing_pages), "crawl_issue_urls": len(sd.bing_issues)})
    if m.get("ga4") or sd.ga4_sources or sd.ai_referrals:
        out["ga4"] = _entry(_source(m.get("ga4")), _d((m.get("ga4") or {}).get("end")), today)
    if wordpress:
        name = "WP_AUTH_" + re.sub(r"[^A-Za-z0-9]", "_", domain).upper()
        out["wordpress"] = {"secret": name, "set_in_this_run": bool(os.environ.get(name, "").strip())}
    return out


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
            f"right, treat it as an index drop and read URL Inspection")


def run(cfg: Config, sites, today: date, log=print) -> dict:
    env = {k: bool(os.environ.get(k, "").strip()) for k in SECRETS}
    old = store.read_json(store.data("connections.json"), {}) or {}
    known = {s.domain for s in cfg.sites}
    # a run for some sites keeps the others' last check (only sites still in the config)
    report = {"checked": str(today), "secrets_in_this_run": env, "problems": [],
              "sites": {d: v for d, v in (old.get("sites") or {}).items() if d in known}}
    for s in sites:
        try:
            report["sites"][s.domain] = site_status(s.domain, today, s.wordpress)
        except Exception as exc:   # one site's unreadable file must not hide the others
            report["sites"][s.domain] = {"error": f"{type(exc).__name__}: {exc}"}
            log(f"doctor: [{s.domain}] could not read its data: {type(exc).__name__}: {exc}")
    problems = report["problems"]
    for kind, label, secret in KINDS:
        stale = [(d, v[kind]) for d, v in report["sites"].items() if kind in v and v[kind]["status"] != "ok"]
        if stale:
            problems.append({"kind": kind, "sites": [d for d, _ in stale],
                             "text": problem_text(label, [v for _, v in stale], secret, env[secret])})
    low = [(d, v["gsc"]) for d, v in report["sites"].items() if isinstance(v.get("gsc"), dict) and v["gsc"].get("coverage_low")]
    if low:
        problems.append({"kind": "gsc_coverage", "sites": [d for d, _ in low], "text": coverage_text(low)})
    store.write_json(store.data("connections.json"), report)
    for p in problems:
        log("doctor: " + p["text"])
    if not problems:
        log(f"doctor: search data fresh on all {len(sites)} sites")
    return {"problems": len(problems), "api": {k: v for k, v in env.items() if k in ("GSC_SERVICE_ACCOUNT_JSON", "BING_API_KEY")}}


def freshness_line(domain: str) -> str:
    """One standup line when this site's search data is stale or missing; empty when fresh."""
    rep = store.read_json(store.data("connections.json"), {}) or {}
    v = (rep.get("sites") or {}).get(domain)
    if not v:
        return ""
    bad = [(k, v[k]) for k in ("gsc", "url_inspection", "bing", "ga4") if isinstance(v.get(k), dict) and v[k].get("status") != "ok"]
    gsc = v.get("gsc") if isinstance(v.get("gsc"), dict) else {}
    coverage = (f"Search Console sees {gsc.get('pages', 0)} of {gsc.get('sitemap_urls')} sitemap URLs "
                f"→ check the property type and the service account's access") if gsc.get("coverage_low") else ""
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
