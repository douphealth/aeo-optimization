"""Skill: AEO Lost-Citation Alert (daily, after the crawler monitor, before the standup).

Window Y is the latest day of collected answers; window B is the 7 days before it. Flags per
question x engine: LOST NAME, LOST CITE, TAKEOVER, WIN, NEW SOURCE. Each LOST/TAKEOVER gets one
concrete fix from comparing the pages engines cite now with our best page.
"""
from __future__ import annotations

from collections import Counter
from datetime import timedelta

from .. import store
from ..compare import best_owned_page, competitor_domains, fetch_page, page_gaps
from ..config import Site, host_of, norm_url
from ..searchdata import load as load_search
from . import Ctx, owner_dm, publish
from .answers import competitors_in, load_answers, named
from .panel import ensure


def detect(site: Site, y_rows: list[dict], b_rows: list[dict], reg: dict, competitors: list[str], y_day) -> list[dict]:
    """The flag rules, pure (no I/O) so they are unit-tested."""
    flags = []
    questions = {q["id"]: q for q in reg.get("questions", [])}
    pairs = {(a["qid"], a["engine"]) for a in y_rows}
    for qid, engine in sorted(pairs):
        q = questions.get(qid, {"text": next((a["question"] for a in y_rows if a["qid"] == qid), qid), "monitor": "", "added": "2000-01-01"})
        y = [a for a in y_rows if a["qid"] == qid and a["engine"] == engine]
        b = sorted([a for a in b_rows if a["qid"] == qid and a["engine"] == engine], key=lambda a: a["created"])
        if not b:
            continue
        new_question = q.get("added", "2000-01-01") >= str(y_day - timedelta(days=7))
        if new_question and len(b) < 3:
            continue  # insufficient baseline after a panel change
        last3 = b[-3:]
        y_named = any(a.get("named") for a in y)
        y_cited = any(a.get("cited") for a in y)
        b_named_rate = sum(1 for a in b if a.get("named")) / len(b)
        base = {"engine": engine, "qid": qid, "question": q["text"], "monitor": q.get("monitor", "")}
        y_comp = sorted({c for a in y for c in competitors_in(a, competitors)})
        y_domains = sorted({host_of(c["url"]) for a in y for c in a.get("citations", [])})
        if (sum(1 for a in last3 if a.get("named")) >= 2 or b_named_rate >= 0.5) and not y_named:
            n = sum(1 for a in last3 if a.get("named"))
            flags.append({**base, "type": "LOST NAME", "detail": f"named {n}/{len(last3)} → 0/{len(y)} · now cites {', '.join(y_domains[:2]) or 'nothing'}"})
        if sum(1 for a in last3 if a.get("cited")) >= 2 and not y_cited:
            n = sum(1 for a in last3 if a.get("cited"))
            flags.append({**base, "type": "LOST CITE", "detail": f"cited {n}/{len(last3)} → 0/{len(y)} · now cites {', '.join(y_domains[:2]) or 'nothing'}"})
        if y_comp and not y_named and any(a.get("named") for a in b):
            flags.append({**base, "type": "TAKEOVER", "competitor": y_comp[0], "detail": f"{y_comp[0]} named instead · sources: {', '.join(y_domains[:2])}"})
        if not any(a.get("named") or a.get("cited") for a in b) and (y_named or y_cited):
            urls = [c["url"] for a in y for c in a.get("citations", []) if site.owns(c["url"])]
            flags.append({**base, "type": "WIN", "detail": f"now {'cites ' + urls[0] if urls else 'names us'}"})
    y_hosts = Counter(host_of(c["url"]) for a in y_rows for c in a.get("citations", []))
    b_hosts = {host_of(c["url"]) for a in b_rows for c in a.get("citations", [])}
    for host, n in y_hosts.most_common():
        if n >= 3 and host not in b_hosts and not site.owns(host) and b_rows:
            flags.append({"type": "NEW SOURCE", "engine": "all", "qid": "", "question": "", "detail": f"{host} cited {n}× today, never in the prior 7 days", "domain": host})
    return flags


def _fix(ctx: Ctx, site: Site, flag: dict, y_rows: list[dict], b_rows: list[dict], audit_rows: dict) -> str:
    """Compare the top 2 cited pages now with our best page; propose one action."""
    y = [a for a in y_rows if a["qid"] == flag["qid"] and a["engine"] == flag["engine"]]
    cited_now = [c["url"] for a in y for c in a.get("citations", []) if not site.owns(c["url"])][:2]
    ours_before = [c["url"] for a in b_rows if a["qid"] == flag["qid"] for c in a.get("citations", []) if site.owns(c["url"])]
    ours = best_owned_page(audit_rows, flag["question"], ours_before)
    gaps = []
    for u in cited_now:
        p = fetch_page(u)
        if p:
            gaps += [g for g in page_gaps(ours, p, flag["question"]) if g not in gaps]
    if ours is None:
        return f'publish "{flag["question"]}" — answer-first intro, table, FAQ (cited now: {", ".join(host_of(u) for u in cited_now) or "n/a"})'
    if gaps:
        return f"edit {ours['url']}: add {', '.join(gaps[:2])}"
    if cited_now:
        return f"add {host_of(cited_now[0])} to the weekly citation hunt"
    return "no action: noise"


def run(ctx: Ctx, site: Site) -> dict:
    day, cfg = ctx.day, ctx.cfg
    reg = ensure(site, cfg.questions_per_site, day)
    y_day = day
    y_rows = [a for a in load_answers(site.domain, day, day) if not a.get("error")]
    if not y_rows:
        if not cfg.live_engines:
            store.log_run("lost_citation", site.domain, "no answer engines configured", day)
            return {"flags": 0, "skipped": "no engines"}
        res = publish(ctx, "lost-citation", site, [f"AEO alert: no tracker answers collected for {day}; nothing to compare"])
        return {"flags": 0, "post": res}
    b_rows = [a for a in load_answers(site.domain, y_day - timedelta(days=7), y_day - timedelta(days=1)) if not a.get("error")]
    for rows in (y_rows, b_rows):  # recompute with the current brand rules
        for a in rows:
            a["named"] = named(a.get("text", ""), site)
            a["cited"] = any(site.owns(c["url"]) for c in a.get("citations", []))
    competitors = list(dict.fromkeys(site.competitors + competitor_domains(b_rows + y_rows, site)))
    flags = detect(site, y_rows, b_rows, reg, competitors, y_day)
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    for f in flags:
        if f["type"] in ("LOST NAME", "LOST CITE", "TAKEOVER"):
            f["fix"] = _fix(ctx, site, f, y_rows, b_rows, audit_rows)
        elif f["type"] == "NEW SOURCE":
            f["fix"] = f"add {f['domain']} to the weekly citation hunt"
        else:
            f["fix"] = "keep: no action"
    store.add_alerts(site.domain, [{"date": str(day), **f, "status": "open"} for f in flags])

    # AI referrals (GA4): Y vs the same weekday a week earlier
    sd = load_search(site.domain)
    if sd.ai_referrals:
        y_s = sd.ai_sessions(day - timedelta(days=1), day - timedelta(days=1))
        w_s = sd.ai_sessions(day - timedelta(days=8), day - timedelta(days=8))
        change = f"{(y_s - w_s) / w_s * 100:+.0f}%" if w_s else "new"
        referrals = f"AI referrals {y_s} ({change})"
    elif sd.ga4_sources:
        referrals = f"AI referrals {sd.ai_sessions()} (28 days)"
    else:
        referrals = "AI referrals n/a"

    counts = Counter(f["type"] for f in flags)
    lost = counts["LOST NAME"] + counts["LOST CITE"]
    engines_y = {a["engine"] for a in y_rows}
    gaps = [e.name for e in cfg.live_engines if e.name not in engines_y]
    head = f"*AEO alert — {store.fmt_day(day)}* · {lost} lost · {counts['TAKEOVER']} takeovers · {counts['WIN']} wins · {referrals}" + \
           "".join(f" (no {g} data)" for g in gaps)
    details = ctx.master_link(site, "Alert log")
    if not flags:
        lines = [head, "Do next: nothing today.", f"{len(y_rows)} answers · named {sum(a['named'] for a in y_rows)} · cited {sum(a['cited'] for a in y_rows)}"]
    else:
        actionable = [f for f in flags if f["type"] in ("LOST NAME", "LOST CITE", "TAKEOVER") and not f["fix"].startswith("no action")]
        lines = [head, "*Do next*"]
        for i, f in enumerate(actionable[:3], 1):
            owner = "agent" if f["fix"].startswith(("edit", "publish")) else ctx.owner
            lines.append(f'{i}. {owner}: {f["fix"]} — "{f["question"]}" ({f["engine"]})')
        if not actionable:
            lines.append("Nothing to fix: wins and new sources only.")
        lines.append("*Why*")
        why = []
        for f in flags:
            if f["type"] in ("LOST NAME", "LOST CITE"):
                why.append(f'• {f["engine"]} · "{f["question"]}" · {f["detail"]}')
            elif f["type"] == "TAKEOVER":
                why.append(f'• {f["competitor"]} replaced us on "{f["question"]}" ({f["engine"]})')
            elif f["type"] == "WIN":
                why.append(f'• win: "{f["question"]}" ({f["engine"]}) {f["detail"]}')
        new_sources = [f for f in flags if f["type"] == "NEW SOURCE"]
        if new_sources:
            why.append("• new sources: " + ", ".join(f"{f['domain']} ({f['detail'].split()[2]})" for f in new_sources[:4]) + " → weekly hunt")
        lines += why[:5] + [f"Details → {details}"]
    res = publish(ctx, "lost-citation", site, lines)
    # action tracker rows for the fixes (deduplicated)
    for f in flags:
        if f["type"] in ("LOST NAME", "LOST CITE", "TAKEOVER") and f["fix"].startswith(("edit", "publish")):
            store.add_action(site.domain, f["fix"], "lost-citation alert", "agent", evidence=f'{f["type"]} {f["engine"]} "{f["question"]}"',
                             impact=150.0 if f.get("monitor") == "brand" else 80.0, when=day)

    # escalation (at most one DM)
    dm = None
    by_engine = Counter(f["engine"] for f in flags if f["type"] in ("LOST NAME", "LOST CITE"))
    brand_lost = [f for f in flags if f.get("monitor") == "brand" and f["type"] in ("LOST NAME", "LOST CITE")]
    chat_y = [a for a in y_rows if a["engine"] == "chatgpt"]
    chat_b = [a for a in b_rows if a["engine"] == "chatgpt"]
    rate_y = sum(a["named"] for a in chat_y) / len(chat_y) if chat_y else None
    rate_b = sum(a["named"] for a in chat_b) / len(chat_b) if chat_b else None
    reason = None
    if brand_lost:
        reason = f'brand question lost: "{brand_lost[0]["question"]}" ({brand_lost[0]["engine"]})'
    elif by_engine and by_engine.most_common(1)[0][1] >= 3:
        e, n = by_engine.most_common(1)[0]
        reason = f"{n} lost flags on {e} today"
    elif rate_y is not None and rate_b and rate_y < rate_b / 2:
        reason = f"ChatGPT name rate {rate_y:.0%} today vs {rate_b:.0%} last week"
    if reason:
        top = next((f for f in flags if f["type"] != "NEW SOURCE"), flags[0])
        dm = owner_dm(ctx, "lost-citation", site, [reason, f"Post → reports/{day}/lost-citation.md",
                                                     f"Do: {top.get('fix', 'review the alert')}", "Reply here if a decision is needed."])
    return {"flags": len(flags), "counts": dict(counts), "post": res, "dm": dm}
