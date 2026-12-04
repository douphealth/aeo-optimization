"""Owner-verified Search Console checks (data/google/search-console-checks.json).

Manual actions, security issues, removals, the Page indexing summary and Crawl stats exist only in the Search Console
UI, not in the API. When the owner has read them, the file holds what was shown, per site, with the day it was read
and its source. The indexation check and the doctor use it so they never ask for a check that was done recently:
`manual_clear` says when no manual action and no security issue were shown within MANUAL_WINDOW_DAYS.
Nothing here is estimated; a site without an entry keeps the ask to check.
"""
from __future__ import annotations

from datetime import date

from . import store

MANUAL_WINDOW_DAYS = 90


def _d(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def site_checks(domain: str) -> dict:
    """The recorded checks of one site, {} when there are none (or the file cannot be read)."""
    doc = store.read_json(store.data("google", "search-console-checks.json"), {}) or {}
    sites = doc.get("sites") if isinstance(doc, dict) else None
    entry = sites.get(domain) if isinstance(sites, dict) else None
    return entry if isinstance(entry, dict) else {}


def _state(entry: dict, field: str) -> str:
    v = entry.get(field)
    return str(v.get("state") or "") if isinstance(v, dict) else str(v or "")


def manual_clear(domain: str, today: date | None = None) -> str | None:
    """The day (ISO) the owner read "no manual action" and "no security issue" in Search Console, when that was
    within MANUAL_WINDOW_DAYS of `today` (and not in its future); None otherwise."""
    entry = site_checks(domain)
    when = _d(entry.get("checked"))
    today = today or date.today()
    if not when or when > today or (today - when).days > MANUAL_WINDOW_DAYS:
        return None
    if _state(entry, "manual_actions") != "none" or _state(entry, "security_issues") != "none":
        return None
    return str(when)


def evidence(domain: str) -> str:
    """One line of what the owner read, for a finding's evidence ("" without an entry). The Crawl stats notes (for
    example 404s for a removed plugin's files) are said here once: informational, never an action."""
    e = site_checks(domain)
    if not e:
        return ""
    src = e.get("source") or f"Search Console UI, read {e.get('checked')}"
    parts = []
    for field, label in (("manual_actions", "manual actions"), ("security_issues", "security issues"), ("removals", "removals")):
        v = e.get(field)
        if isinstance(v, dict) and v.get("shown"):
            parts.append(f"{label}: {v['shown']}")
    cs = e.get("crawl_stats") if isinstance(e.get("crawl_stats"), dict) else {}
    if cs:
        resp = ", ".join(f"{share} {code}" for code, share in (cs.get("by_response") or {}).items())
        purpose = ", ".join(f"{k} {v}" for k, v in (cs.get("by_purpose") or {}).items())
        window = f" ({cs['window_days']} days)" if cs.get("window_days") else ""
        parts.append(f"Crawl stats{window}: {cs.get('requests_shown', '?')} requests"
                     + (f"; responses {resp}" if resp else "") + (f"; purpose {purpose}" if purpose else "")
                     + (f"; host {cs['host_status']}" if cs.get("host_status") else "")
                     + (f" ({', '.join(cs['host_problems'])})" if cs.get("host_problems") else "")
                     + (f". {cs['notes']}" if cs.get("notes") else ""))
    return f"{src}: " + "; ".join(parts) if parts else ""
