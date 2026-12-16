"""Read-only evidence coverage. Do not equate reported impressions, visits, or citations."""
from datetime import date
from math import isfinite

from . import store


def as_date(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def count(value):
    """Missing, malformed, and non-finite are not observations."""
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
        return int(n) if isfinite(n) and n >= 0 and n.is_integer() else None
    except (ValueError, TypeError, OverflowError):
        return None


def _dict(value):
    return value if isinstance(value, dict) else {}


def _row(source, unit, day, *, start=None, end=None, value=None, inventory=None, cadence=7, state=None, checked=None):
    if state is None:
        if end is None:
            state = "unmeasured"
        elif end > day or (start is not None and start > end):
            state = "incomplete"
        elif (day - end).days > cadence:
            state = "stale"
        else:
            state = "available"
    return {"source": source, "unit": unit, "status": state,
            "start": str(start) if start else None, "end": str(end) if end else None,
            "checked": str(checked) if checked else None, "value": value if state == "available" else None,
            "inventory": inventory if state == "available" else None}


def ga4_status(domain, coverage, day):
    """Identify configuration, permission and separate-stream gaps before presenting totals."""
    from .searchdata import configured_ga4, configured_ga4_mode, read_meta
    props = configured_ga4(domain)
    meta = _dict(read_meta(domain))
    states = _dict(meta.get("ga4_properties"))
    stream = _dict(meta.get("ga4_stream"))
    mode = configured_ga4_mode(domain) or stream.get("mode")
    configured = set(map(str, props or []))
    used = set(map(str, coverage.get("properties") or []))
    required = configured if mode == "separate" else used or configured
    rows = [_dict(states.get(p)) for p in required]
    checked = max((x for r in rows if (x := as_date(r.get("checked"))) and x <= day), default=None)
    if props == []:
        return "unconfigured", checked
    if not used and rows and all(r.get("status") == "no_access" for r in rows):
        return "restricted", checked
    if used and any(_dict(states.get(p)).get("status") == "no_access" for p in used):
        return "restricted", checked
    if any(r.get("status") in {"error", "incomplete"} for r in rows):
        return "incomplete", checked
    if mode == "separate" and configured - used:
        return "incomplete", checked
    if coverage.get("source") and (not coverage.get("start") or not coverage.get("end")):
        return "incomplete", checked
    return None, checked


def coverage(domain, day, series, inspections, trends):
    """Portfolio dashboard row schema. Only dates and observations, never property identifiers."""
    gsc = series.get("google_clicks") or {}
    gsc_state = (trends.get("google_clicks", {}).get("28") or {})
    ga4 = series.get("ai_referrals") or {}
    g_end = gsc.get("end")
    g_start = g_end if g_end else None
    # Match the most recent date, not the total of an unspecified or incomplete period.
    g_value = gsc.get("by_day", {}).get(str(g_end)) if g_end else None
    newest = next((r for r in reversed(inspections) if r[0] <= day), None)
    a_status, a_checked = ga4_status(domain, ga4.get("coverage") or {}, day)
    a_start, a_end = ga4.get("start"), ga4.get("end")
    if a_status is None and ga4 and not ga4["bounded"]:
        a_status = "incomplete"
    a_value = None
    if a_start and a_end and a_start <= a_end <= day and ga4.get("bounded"):
        a_value = sum(v for d, v in ga4["by_day"].items() if str(a_start) <= d <= str(a_end))
    geo = _dict(store.read_json(store.data("geo", f"{domain}.json"), {}) or {})
    b = _dict(_dict(geo.get("ai_visibility")).get("bing_ai"))
    period = _dict(b.get("period"))
    b_value = count(b.get("citations")) if b.get("status") == "measured" else None
    b_start, b_end = as_date(period.get("start")), as_date(period.get("end"))
    b_state = None if b_value is not None and b_start and b_end else (
        "incomplete" if b.get("status") == "measured" else "unmeasured")
    return {
        "search_console": {**_row("Google Search Console", "organic clicks on the reported day", day,
                                  start=g_start, end=g_end, value=g_value, cadence=5,
                                  state="incomplete" if g_end and g_value is None else None),
                           "comparison_28d": "unavailable" if "last" not in gsc_state else
                           "held" if gsc_state.get("held") else "available"},
        "url_inspection": _row("Google URL Inspection", "URLs with an indexed verdict", day,
                               end=newest[0] if newest else None, value=newest[1] if newest else None,
                               inventory=newest[2] if newest else None),
        "ga4_ai_referrals": _row("GA4", "AI-referred sessions, not citations", day,
                                 start=a_start, end=a_end, value=a_value, cadence=3, state=a_status, checked=a_checked),
        "bing_ai_citations": _row("Bing AI Performance export", "Bing-reported citations, not visits", day,
                                  start=b_start, end=b_end, value=b_value, cadence=31, state=b_state),
    }
