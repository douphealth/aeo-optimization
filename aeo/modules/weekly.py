"""Skill: Weekly AEO & SEO Report (Monday, after the standup opens the weekly thread).

AI answers per engine (same questions and engines both weeks), the daily alerts, AI referrals
(GA4) and Google search (Search Console), with three actions first. The draft goes to the owner;
it is published to the report channel only after explicit approval:
    python -m aeo weekly --publish            (or the workflow's "publish_weekly" input)
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta

from .. import store
from ..config import Site
from ..searchdata import load as load_search
from . import Ctx, owner_dm, publish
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


def search_numbers(site: Site, sd, start: date, end: date, country: str = "") -> dict:
    brand = [b.lower() for b in site.brand_names] + [site.domain.split(".")[0]]
    if sd.query_daily:
        rows = [r for r in sd.query_daily if str(start) <= r["date"] <= str(end) and (not country or r.get("country", "").lower() == country.lower())]
        clicks = sum(float(r["clicks"]) for r in rows)
        weekday = sum(float(r["clicks"]) for r in rows if date.fromisoformat(r["date"]).weekday() < 5)
        nonbrand = sum(float(r["clicks"]) for r in rows if not any(b in r["query"].lower() for b in brand))
        return {"clicks": clicks, "weekday": weekday, "nonbrand": nonbrand, "impressions": sum(float(r["impressions"]) for r in rows)}
    rows = [r for r in sd.daily if str(start) <= r["date"] <= str(end)]
    if not rows:
        return {}
    return {"clicks": sum(float(r["clicks"]) for r in rows),
            "weekday": sum(float(r["clicks"]) for r in rows if date.fromisoformat(r["date"]).weekday() < 5),
            "nonbrand": None, "impressions": sum(float(r["impressions"]) for r in rows)}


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
    s_last, s_prior = search_numbers(site, sd, start, end, country), search_numbers(site, sd, pstart, pend, country)
    notes.append(f"- Search: {country.upper() + ' only' if country else 'all countries'}" + ("" if sd.query_daily else " · daily totals only (non-brand needs the Search Console API)"))
    if sd.ai_referrals:
        ai_l, ai_p = sd.ai_sessions(start, end), sd.ai_sessions(pstart, pend)
        signups_l = sum(int(float(r["key_events"])) for r in sd.ai_referrals if str(start) <= r["date"] <= str(end))
        signups_p = sum(int(float(r["key_events"])) for r in sd.ai_referrals if str(pstart) <= r["date"] <= str(pend))
        landing = Counter()
        for r in sd.ai_referrals:
            if str(start) <= r["date"] <= str(end):
                landing[r["landing"]] += int(float(r["sessions"]))
        ga = {"sessions": (ai_l, ai_p), "signups": (signups_l, signups_p), "landing": [l for l, _ in landing.most_common(3)]}
    else:
        ga = None
        if sd.ga4_sources:
            notes.append(f"- AEO: GA4 daily split unavailable; AI referrals {sd.ai_sessions()} sessions over the last 28 days")

    open_rows = sorted(store.open_actions(site.domain), key=lambda r: (-(r.get("impact") or 0), r["added"]))[:3]
    week_rows = [r for r in store.actions() if r["site"] == site.domain]
    added = sum(1 for r in week_rows if str(start) <= r["added"] <= str(end))
    done = sum(1 for r in week_rows if r.get("done") and str(start) <= r["done"] <= str(end))
    stale = sum(1 for r in week_rows if r["status"] != "done" and r["added"] <= str(day - timedelta(days=14)))
    copies = f"{reused} reused {'copy' if reused == 1 else 'copies'} not counted"
    if not hist and not total:
        notes.append(f"- AEO: no fresh AI answers this week ({copies}); baseline not recorded" if reused else
                     "- AEO: no AI answers collected yet (add an answer-engine key); baseline not recorded")
    lines = ["Next 3 actions"]
    for i, r in enumerate(open_rows, 1):
        age = (day - date.fromisoformat(r["added"])).days
        lines.append(f"{i}. {r['owner']}: {r['action'][:160]} · {r.get('evidence', '')[:60] or 'impact ' + str(r.get('impact'))} · "
                     f"{r.get('link') or 'tracker #' + str(r['id'])}" + (f" (open {age} days)" if age > 7 else ""))
    lines.append(f"Tracker: {added} added last week, {done} done, {stale} open >14 days")
    lines.append("```")
    lines.append(f"{site.brand_names[0]} AEO & SEO: {store.fmt_short(start)}–{store.fmt_short(end)} vs {store.fmt_short(pstart)}–{store.fmt_short(pend)}")
    lines.append("Notes")
    lines += notes[:2]
    lines.append("AI answers (same questions & engines both weeks" + (f"; {copies})" if reused else ")"))
    lines.append(f"{'Engine':<14}{'Answers':>8}{'Name':>7}{'Cite':>7}  WoW")
    lines += [f"{r['engine']:<14}{r['answers']:>8}{r['named']:>7}{r['cited']:>7}  {r['wow']}" for r in table] or \
        [f"(no fresh answers: {copies})" if reused else "(no answers collected: set an answer-engine key)"]
    if hist:
        rate = f"{hist['named']}/{hist['answers']}" if hist.get("answers") else "n/a"
        lines.append(f"Progress: {rate} on {hist['date']} → {total_named}/{total} = {total_named / total:.0%} now" if total else
                     f"Progress: {rate} on {hist['date']} → no {'fresh ' if reused else ''}answers this week")
    lines.append(f"Buyer questions: named {sum(a['named'] for a in buyer)}/{len(buyer)}" + (f" ({sum(a['named'] for a in buyer) / len(buyer):.0%})" if buyer else "") + f", cited {sum(a['cited'] for a in buyer)}")
    lines.append(f"Daily alerts: {c['LOST NAME'] + c['LOST CITE']} lost, {c['TAKEOVER']} takeovers" + (f" (top: {comps.most_common(1)[0][0]})" if comps else "") + f", {c['WIN']} wins, {c['NEW SOURCE']} new sources")
    lines.append("AI referrals (GA4)")
    lines.append(f"{'':<17}{'Last':>8}{'Prior':>8}  WoW")
    if ga:
        lines.append(f"{'Sessions':<17}{ga['sessions'][0]:>8}{ga['sessions'][1]:>8}  {_pct(*ga['sessions'])}")
        lines.append(f"{'Signups':<17}{ga['signups'][0]:>8}{ga['signups'][1]:>8}  {_pct(*ga['signups'])}")
        lines.append(f"Top landing: {', '.join(ga['landing']) or 'n/a'}")
    else:
        lines.append(f"{'Sessions':<17}{'n/a':>8}{'n/a':>8}")
    lines.append(f"Google search ({country.upper() + ' only' if country else 'all countries'})")
    lines.append(f"{'':<17}{'Last':>8}{'Prior':>8}  WoW")
    for label, key in (("Clicks", "clicks"), ("Clicks Mon–Fri", "weekday"), ("Non-brand clicks", "nonbrand"), ("Impressions", "impressions")):
        a, b = s_last.get(key), s_prior.get(key)
        lines.append(f"{label:<17}{'n/a' if a is None else int(a):>8}{'n/a' if b is None else int(b):>8}  {'' if a is None or b is None else _pct(a, b)}")
    lines.append("```")
    lines.append("What moved")
    if table:
        best = max(table, key=lambda r: r["named"])
        zero = [r["engine"] for r in table if r["named"] == 0 and r["cited"] == 0]
        lines.append(f"- {best['engine']}: named in {best['named']}/{best['answers']}, cited in {best['cited']}" + (f"; still 0 on {', '.join(zero)}" if zero else ""))
    lines.append(f"- alerts: {c['LOST NAME'] + c['LOST CITE']} lost, {c['TAKEOVER']} takeovers" + (f", most by {comps.most_common(1)[0][0]}" if comps else "") + f", {c['WIN']} wins")
    if s_last:
        lines.append(f"- Google: {int(s_last['clicks'])} clicks ({_pct(s_last['clicks'], s_prior.get('clicks') or 0)}), {int(s_last['impressions'])} impressions")
    data = {"start": str(start), "end": str(end), "engines": table, "reused": reused, "alerts": dict(c), "search": s_last,
            "search_prior": s_prior, "ga": ga}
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
