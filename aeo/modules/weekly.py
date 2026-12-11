"""Skill: Weekly AEO & SEO Report (Monday, after the standup opens the weekly thread).

Three actions first (priority, then value: aeo/priority.py; never a monitor-only or update-held row), then AI
visibility (GA4 AI-assistant sessions, the last 28 days against the 28 before, from data/geo/<domain>.json
ai_visibility; "too few sessions to judge" under 10, "not measured" without it), tracked AI answers only when there
are any, the daily alerts and Google search (Search Console). The draft goes to the owner; it is published to the
report channel only after explicit approval:
    python -m aeo weekly --publish            (or the workflow's "publish_weekly" input)
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta

from urllib.parse import urlsplit

from .. import priority, store
from ..config import Site
from ..searchdata import load as load_search
from . import Ctx, owner_dm, publish, updates
from .answers import fresh, load_answers, named
from .panel import ensure


def _pct(a: float, b: float) -> str:
    if not b:
        return "new" if a else "0%"
    return f"{(a - b) / b * 100:+.0f}%"


def engine_table(site: Site, last: list[dict], prior: list[dict], breaks: list[str], start: date) -> list[dict]:
    rows = []
    engines = sorted({a["engine"] for a in last})
    both_q = {a["qid"] for a in last} & {a["qid"] for a in prior}
    baseline_break = any(str(start - timedelta(days=7)) <= b <= str(start + timedelta(days=6)) for b in breaks)
    for e in engines:
        l = [a for a in last if a["engine"] == e and (a["qid"] in both_q or baseline_break)]
        p = [a for a in prior if a["engine"] == e and a["qid"] in both_q]
        n, nm, ct = len(l), sum(a["named"] for a in l), sum(a["cited"] for a in l)
        if not p or baseline_break:
            wow = "new"
        else:
            wow = f"{(nm / n if n else 0) - sum(a['named'] for a in p) / len(p):+.0%} name"
        rows.append({"engine": e, "answers": n, "named": nm, "cited": ct, "wow": wow})
    return rows


SEARCH_DAYS = 28


API_LABEL = "API observations, not the consumer apps or AI Overviews"


def share_line(domain: str, end: date) -> str:
    """The own site's AI share of voice from answer_intel's latest file, when it covers the week's end: discovery
    questions only (brand questions are never in it), an API observation."""
    from .answer_intel import load
    doc = load(domain)
    o = ((doc.get("share_of_voice") or {}).get("overall") or {})
    if not o.get("citations") or str(doc.get("updated", "")) < str(end):
        return ""
    own = (o.get("platforms") or {}).get("own") or {}
    top = next((d["domain"] for d in o.get("domains") or [] if d.get("kind") != "own"), "")
    return (f"AI share of voice, discovery questions only (28 days, {API_LABEL}): own site {(own.get('share') or 0):.0%} of "
            f"{o['citations']} citations" + (f", most cited other: {top}" if top else ""))


def search_windows(sd) -> tuple[date, date, date, date] | None:
    """The newest SEARCH_DAYS days of Search Console data and the SEARCH_DAYS before them (whole windows: the data lags
    by days, so a calendar week would compare a part-week with a full one). None without daily data."""
    days = sorted(r["date"] for r in sd.daily if r.get("date"))
    if not days:
        return None
    end = date.fromisoformat(days[-1])
    start = end - timedelta(days=SEARCH_DAYS - 1)
    return start, end, start - timedelta(days=SEARCH_DAYS), start - timedelta(days=1)


def search_numbers(site: Site, sd, start: date, end: date, country: str = "") -> dict:
    """Google totals for [start, end]: the daily totals (anonymized queries included) unless a country is asked, then
    the per-query rows of that country. Non-brand clicks need per-query rows covering the whole window. A window the
    data does not fully cover is {} (not compared)."""
    brand = [b.lower() for b in site.brand_names] + [site.domain.split(".")[0]]
    covers = lambda rows: bool(rows) and min(r["date"] for r in rows) <= str(start) and max(r["date"] for r in rows) >= str(end)
    if not country and covers(sd.daily):
        rows = [r for r in sd.daily if str(start) <= r["date"] <= str(end)]
        q = [r for r in sd.query_daily if str(start) <= r["date"] <= str(end)] if covers(sd.query_daily) else None
        return {"clicks": sum(float(r["clicks"]) for r in rows),
                "weekday": sum(float(r["clicks"]) for r in rows if date.fromisoformat(r["date"]).weekday() < 5),
                "nonbrand": None if q is None else sum(float(r["clicks"]) for r in q if not any(b in r["query"].lower() for b in brand)),
                "impressions": sum(float(r["impressions"]) for r in rows)}
    if not country or not covers(sd.query_daily):
        return {}
    rows = [r for r in sd.query_daily if str(start) <= r["date"] <= str(end) and r.get("country", "").lower() == country.lower()]
    return {"clicks": sum(float(r["clicks"]) for r in rows),
            "weekday": sum(float(r["clicks"]) for r in rows if date.fromisoformat(r["date"]).weekday() < 5),
            "nonbrand": sum(float(r["clicks"]) for r in rows if not any(b in r["query"].lower() for b in brand)),
            "impressions": sum(float(r["impressions"]) for r in rows)}


MIN_AI_SESSIONS = 10


def ai_visibility_lines(domain: str) -> tuple[list[str], dict | None]:
    """A short AI-visibility summary (contract B), 28 days against the 28 before. Sessions are never added to clicks."""
    geo = store.read_json(store.data("geo", f"{domain}.json"), {}) or {}
    ai = geo.get("ai_visibility") if isinstance(geo.get("ai_visibility"), dict) else None
    if not ai or ai.get("status") == "missing" or ai.get("sessions") is None:
        return ["AI visibility: not measured"], None
    per = ai.get("period") or {}
    head = f"AI visibility (referral: GA4 AI-assistant sessions, 28 days to {per.get('end', '?')} vs the 28 before)"
    n, p = ai.get("sessions"), ai.get("prior_sessions")
    if ai.get("status") == "too_few" or n < MIN_AI_SESSIONS:
        out = [head, f"{n} sessions (prior {'n/a' if p is None else p}): too few sessions to judge"]
    else:
        out = [head, f"{'Sessions':<17}{n:>8}{'n/a' if p is None else p:>8}  {'' if p is None else _pct(n, p)}"]
        src = [f"{x.get('source')} {x.get('sessions')}" for x in (ai.get("by_source") or [])[:3]]
        if src:
            out.append("Top sources: " + ", ".join(src))
        pages = [f"{urlsplit(x.get('url', '')).path or '/'} {x.get('sessions')}" for x in (ai.get("pages") or [])[:3]]
        if pages:
            out.append("Top pages: " + ", ".join(pages))
    bing = ai.get("bing_ai") or {}
    if bing.get("status") == "measured" and bing.get("citations") is not None:
        out.append(f"Bing AI citations: {bing['citations']} (proxy: Bing's AI Performance export)")
    el = ai.get("eligible") or {}
    if el.get("checked") and el.get("index_and_crawl") is not None:   # v20 (C29.G): two categories, never one number
        out.append(f"Index eligibility + crawl access: {el['index_and_crawl']} of {el['checked']} important pages "
                   "(Google index + AI crawler access)")
        out.append(f"Answer-first lead: {el.get('answer_first', 0)} of {el['checked']} (on-page heuristic, not a Google requirement)")
    elif el.get("checked"):
        out.append(f"Eligible for AI answers: {el.get('eligible', 0)} of {el['checked']} important pages (proxy)")
    direct = (geo.get("measurement") or {}).get("direct_citations")
    if direct:
        out.append(direct[:1].upper() + direct[1:])     # v18 (C27.H): never a proxy presented as citations
    return out, ai


def build(ctx: Ctx, site: Site) -> tuple[list[str], dict]:
    day = ctx.day
    start, end = store.last_full_week(day)
    pstart, pend = start - timedelta(days=7), start - timedelta(days=1)
    reg = ensure(site, ctx.cfg.questions_per_site, day)
    # fresh answers only: a copy reused from another call is not an observation (its count is shown apart)
    last_all = [a for a in load_answers(site.domain, start, end) if not a.get("error")]
    last = fresh(last_all)
    reused = len(last_all) - len(last)
    prior = [a for a in load_answers(site.domain, pstart, pend, fresh_only=True) if not a.get("error")]
    for a in last + prior:
        a["named"] = named(a.get("text", ""), site)
        a["cited"] = any(site.owns(c["url"]) for c in a.get("citations", []))
    table = engine_table(site, last, prior, [c["date"] for c in reg.get("changes", [])], start)
    buyer = [a for a in last if a.get("monitor") == "buyer"]
    hist = reg.get("historical_baseline")
    total_named, total = sum(a["named"] for a in last), len(last)
    notes = []
    if not hist and total:
        notes.append(f"- AEO: baseline not recorded; this week ({total_named}/{total}) is the recorded baseline")
        reg["historical_baseline"] = {"date": str(end), "named": total_named, "answers": total}
        from .panel import save_registry
        save_registry(site, reg)
    alerts = [a for a in store.alerts(site.domain) if str(start) <= a["date"] <= str(end)]
    c = Counter(a["type"] for a in alerts)
    comps = Counter(a.get("competitor") for a in alerts if a.get("competitor"))
    sd = load_search(site.domain)
    country = str(ctx.cfg.raw.get("search_country", "") or "")
    win = search_windows(sd)
    s_last, s_prior = (search_numbers(site, sd, win[0], win[1], country), search_numbers(site, sd, win[2], win[3], country)) if win else ({}, {})
    notes.append(f"- Search: {country.upper() + ' only' if country else 'all countries'}" + ("" if sd.query_daily else " · daily totals only (non-brand needs the Search Console API)"))
    ai_lines, ai = ai_visibility_lines(site.domain)

    open_rows = priority.do_next(store.open_actions(site.domain), 3)
    week_rows = [r for r in store.actions() if r["site"] == site.domain]
    added = sum(1 for r in week_rows if str(start) <= r["added"] <= str(end))
    done = sum(1 for r in week_rows if r.get("done") and str(start) <= r["done"] <= str(end))
    stale = sum(1 for r in week_rows if r["status"] != "done" and r["added"] <= str(day - timedelta(days=14)))
    copies = f"{reused} reused {'copy' if reused == 1 else 'copies'} not counted"
    lines = ["Next 3 actions"]
    for i, r in enumerate(open_rows, 1):
        age = (day - date.fromisoformat(r["added"])).days
        worth = priority.label(r) if r.get("priority") else (r.get("evidence", "")[:60] or "unvalued")
        lines.append(f"{i}. {r['owner']}: {r['action'][:160]} · {worth} · "
                     f"{r.get('link') or 'tracker #' + str(r['id'])}" + (f" (open {age} days)" if age > 7 else ""))
    lines.append(f"Tracker: {added} added last week, {done} done, {stale} open >14 days")
    try:   # v17 (C26.H): what the engine's own work came to
        from .. import outcomes
        lines.append(outcomes.weekly_line(site.domain, [r for r in store.actions() if isinstance(r, dict)], day))
    except Exception as exc:
        ctx.log(f"[{site.domain}] weekly outcomes line skipped: {type(exc).__name__}: {exc}")
    lines.append("```")
    lines.append(f"{site.brand_names[0]} AEO & SEO: {store.fmt_short(start)}–{store.fmt_short(end)} vs {store.fmt_short(pstart)}–{store.fmt_short(pend)}")
    lines.append("Notes")
    lines += notes[:2]
    lines += ai_lines
    if table or reused:     # tracked answers only when some exist: no empty table
        rec = [a for a in last if "recommended" in a]       # answers stored before the field: not counted either way
        lines.append(f"Tracked AI answers ({API_LABEL}): named {total_named}/{total}, cited {sum(a['cited'] for a in last)}"
                     + (f", recommended {sum(bool(a['recommended']) for a in rec)}/{len(rec)}" if rec else "")
                     + (f", buyer questions named {sum(a['named'] for a in buyer)}/{len(buyer)}" if buyer else "")
                     + (f" ({copies})" if reused else "") if total else f"Tracked AI answers ({API_LABEL}): no fresh answers ({copies})")
        sov = share_line(site.domain, end)
        if sov:
            lines.append(sov)
        if hist and total:
            rate = f"{hist['named']}/{hist['answers']}" if hist.get("answers") else "n/a"
            lines.append(f"Progress: {rate} on {hist['date']} → {total_named}/{total} = {total_named / total:.0%} now")
    if alerts:
        lines.append(f"Daily alerts: {c['LOST NAME'] + c['LOST CITE']} lost, {c['TAKEOVER']} takeovers" + (f" (top: {comps.most_common(1)[0][0]})" if comps else "") + f", {c['WIN']} wins, {c['NEW SOURCE']} new sources")
    lines.append(f"Google search ({country.upper() + ' only' if country else 'all countries'}), "
                 + (f"28 days to {win[1]} vs the 28 before" if win else "no daily data"))
    lines.append(f"{'':<17}{'Last':>8}{'Prior':>8}  Change")
    for label, key in (("Clicks", "clicks"), ("Clicks Mon–Fri", "weekday"), ("Non-brand clicks", "nonbrand"), ("Impressions", "impressions")):
        a, b = s_last.get(key), s_prior.get(key)
        lines.append(f"{label:<17}{'n/a' if a is None else int(a):>8}{'n/a' if b is None else int(b):>8}  {'' if a is None or b is None else _pct(a, b)}")
    lines.append("```")
    lines.append("What moved")
    if ai and ai.get("status") == "measured" and (ai.get("sessions") or 0) >= MIN_AI_SESSIONS and ai.get("prior_sessions") is not None:
        lines.append(f"- AI visibility: {ai['sessions']} AI-assistant sessions in 28 days ({_pct(ai['sessions'], ai['prior_sessions'])})")
    if alerts:
        lines.append(f"- alerts: {c['LOST NAME'] + c['LOST CITE']} lost, {c['TAKEOVER']} takeovers" + (f", most by {comps.most_common(1)[0][0]}" if comps else "") + f", {c['WIN']} wins")
    if s_last:
        lines.append(f"- Google: {int(s_last['clicks'])} clicks in 28 days" + (f" ({_pct(s_last['clicks'], s_prior['clicks'])})" if s_prior else "")
                     + f", {int(s_last['impressions'])} impressions")
        held, why = updates.evaluation_hold(ctx.day, site.domain)
        if held:
            lines.append(f"- not judged: {why}")
    data = {"start": str(start), "end": str(end), "engines": table, "reused": reused, "alerts": dict(c), "search": s_last,
           "search_prior": s_prior, "ai_visibility": {k: ai.get(k) for k in ("status", "period", "prior", "sessions", "prior_sessions")} if ai else None}
    return lines, data


def run(ctx: Ctx, site: Site, publish_now: bool = False) -> dict:
    day = ctx.day
    lines, data = build(ctx, site)
    draft_path = store.path("reports", str(day), f"weekly-draft-{site.domain}.md")
    store.write_text(draft_path, "\n".join(lines) + "\n")
    store.prepend_section(site.domain, "Weekly results", [f"- {data['start']}–{data['end']} · engines: " +
                                                          ", ".join(f"{r['engine']} {r['named']}/{r['answers']} named, {r['cited']} cited" for r in data["engines"]) +
                                                          f" · alerts {data['alerts']} · search {data['search']}"], keep=200)
    if publish_now:
        res = publish(ctx, "weekly", site, lines, limit=40)
        return {"published": True, "post": res}
    dm = owner_dm(ctx, "weekly", site, ["Weekly AEO report draft. Reply approved / post it, or tell me what to change."] + lines, limit=41)
    return {"published": False, "draft": str(draft_path), "dm": dm}
