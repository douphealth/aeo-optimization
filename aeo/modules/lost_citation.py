"""Skill: AEO Lost-Citation Alert (daily, after the crawler monitor, before the standup).

Window Y is the latest day of collected answers; window B is the 7 days before it. Flags per
question x engine: LOST NAME, LOST CITE, TAKEOVER, WIN, NEW SOURCE. Each LOST/TAKEOVER gets one
concrete fix from comparing the pages engines cite now with our best page.

AI citations change from one day to the next (Ahrefs reported this from about 37,500 citations:
https://ahrefs.com/blog/how-stable-are-ai-citations/), so one missing day is not a loss. With the answer history
(the run passes the last 45 days), a loss is alerted only when the name or citation was present on at least 4 of
the 7 sampled days before and absent on the last 3 or more consecutive sampled days, once per loss. A sampled
day is a day the tracker asked that question on that engine (the panel rotates, so not every calendar day).

Only fresh observations are compared: an answer the tracker reused from an earlier call (cached=true, see
answers.fresh) is neither a citation nor a loss on the day it was filed.
"""
from __future__ import annotations

from collections import Counter
from datetime import timedelta
from urllib.parse import urlsplit

PRIOR_DAYS, PRESENT_MIN, ABSENT_RUN = 7, 4, 3
HISTORY_DAYS = 45
LOSS = ("LOST NAME", "LOST CITE", "TAKEOVER")
POST_LINES = 12                   # the channel post's line cap (publish() keeps the first 12)

from .. import aivis, searchdata, store
from ..compare import best_owned_page, competitor_domains, fetch_page, page_gaps
from ..config import Site, host_of, norm_url
from ..searchdata import load as load_search
from . import Ctx, owner_dm, publish
from .updates import evaluation_hold
from .answers import competitors_in, engine_note, fresh, load_answers, named

API_LABEL = "API observations, not the consumer apps or AI Overviews"   # engines.OBSERVATION, short
from .answerability import retire_wrong
from .panel import ensure


def sampled_days(rows: list[dict], qid: str, engine: str, key: str) -> list[tuple[str, bool]]:
    """[(day, present)] for every day this question was sampled on this engine, oldest first."""
    days: dict[str, bool] = {}
    for a in rows:
        if a.get("qid") == qid and a.get("engine") == engine and a.get("created"):
            d = str(a["created"])[:10]
            days[d] = days.get(d, False) or bool(a.get(key))
    return sorted(days.items())


def stable_loss(days: list[tuple[str, bool]]) -> dict | None:
    """A loss that holds: absent on the last ABSENT_RUN+ consecutive sampled days, after being present on at least
    PRESENT_MIN of the PRIOR_DAYS sampled days before that run. None otherwise."""
    run = 0
    for _, present in reversed(days):
        if present:
            break
        run += 1
    if run < ABSENT_RUN:
        return None
    before = days[:len(days) - run][-PRIOR_DAYS:]
    n = sum(1 for _, p in before if p)
    if n < PRESENT_MIN:
        return None
    return {"since": days[len(days) - run][0], "present": n, "of": len(before), "absent": run}


def detect(site: Site, y_rows: list[dict], b_rows: list[dict], reg: dict, competitors: list[str], y_day,
           history: list[dict] | None = None) -> list[dict]:
    """The flag rules, pure (no I/O) so they are unit-tested. With `history` (every sampled answer up to and
    including Y), LOST NAME / LOST CITE / TAKEOVER need a stable loss (see the module docstring) and carry `since`
    (the first absent day) so the run alerts each loss once; without it, the 7-day window rule applies."""
    flags = []
    y_rows, b_rows = fresh(y_rows), fresh(b_rows)          # fresh vs fresh only: a reused answer observes nothing
    history = fresh(history) if history is not None else None
    questions = {q["id"]: q for q in reg.get("questions", [])}
    pairs = {(a["qid"], a["engine"]) for a in y_rows}
    for qid, engine in sorted(pairs):
        q = questions.get(qid, {"text": next((a["question"] for a in y_rows if a["qid"] == qid), qid), "monitor": "", "added": "2000-01-01"})
        y = [a for a in y_rows if a["qid"] == qid and a["engine"] == engine]
        b = sorted([a for a in b_rows if a["qid"] == qid and a["engine"] == engine], key=lambda a: a["created"])
        if not b and history is None:
            continue
        new_question = q.get("added", "2000-01-01") >= str(y_day - timedelta(days=7))
        if new_question and len(b) < 3 and history is None:
            continue  # insufficient baseline after a panel change (the history rule needs 4 present days anyway)
        last3 = b[-3:]
        y_named = any(a.get("named") for a in y)
        y_cited = any(a.get("cited") for a in y)
        b_named_rate = sum(1 for a in b if a.get("named")) / max(len(b), 1)
        base = {"engine": engine, "qid": qid, "question": q["text"], "monitor": q.get("monitor", "")}
        y_comp = sorted({c for a in y for c in competitors_in(a, competitors)})
        y_domains = sorted({host_of(c["url"]) for a in y for c in a.get("citations", [])})
        now = f"now cites {', '.join(y_domains[:2]) or 'nothing'}"
        if history is not None:
            name_loss = stable_loss(sampled_days(history, qid, engine, "named"))
            cite_loss = stable_loss(sampled_days(history, qid, engine, "cited"))
            if name_loss:
                flags.append({**base, "type": "LOST NAME", "since": name_loss["since"], "detail": f"named on {name_loss['present']}/"
                              f"{name_loss['of']} sampled days, then absent on the last {name_loss['absent']} · {now}"})
            if cite_loss:
                flags.append({**base, "type": "LOST CITE", "since": cite_loss["since"], "detail": f"cited on {cite_loss['present']}/"
                              f"{cite_loss['of']} sampled days, then absent on the last {cite_loss['absent']} · {now}"})
            if y_comp and name_loss:
                flags.append({**base, "type": "TAKEOVER", "since": name_loss["since"], "competitor": y_comp[0],
                              "detail": f"{y_comp[0]} named instead · sources: {', '.join(y_domains[:2])}"})
        else:
            if (sum(1 for a in last3 if a.get("named")) >= 2 or b_named_rate >= 0.5) and not y_named:
                n = sum(1 for a in last3 if a.get("named"))
                flags.append({**base, "type": "LOST NAME", "detail": f"named {n}/{len(last3)} → 0/{len(y)} · {now}"})
            if sum(1 for a in last3 if a.get("cited")) >= 2 and not y_cited:
                n = sum(1 for a in last3 if a.get("cited"))
                flags.append({**base, "type": "LOST CITE", "detail": f"cited {n}/{len(last3)} → 0/{len(y)} · {now}"})
            if y_comp and not y_named and any(a.get("named") for a in b):
                flags.append({**base, "type": "TAKEOVER", "competitor": y_comp[0], "detail": f"{y_comp[0]} named instead · sources: {', '.join(y_domains[:2])}"})
        if b and not any(a.get("named") or a.get("cited") for a in b) and (y_named or y_cited):
            urls = [c["url"] for a in y for c in a.get("citations", []) if site.owns(c["url"])]
            flags.append({**base, "type": "WIN", "detail": f"now {'cites ' + urls[0] if urls else 'names us'}"})
    y_hosts = Counter(host_of(c["url"]) for a in y_rows for c in a.get("citations", []))
    b_hosts = {host_of(c["url"]) for a in b_rows for c in a.get("citations", [])}
    for host, n in y_hosts.most_common():
        if n >= 3 and host not in b_hosts and not site.owns(host) and b_rows:
            flags.append({"type": "NEW SOURCE", "engine": "all", "qid": "", "question": "", "detail": f"{host} cited {n}× today, never in the prior 7 days", "domain": host})
    return flags


def already_alerted(flag: dict, alerts: list[dict]) -> bool:
    """A stable loss is alerted once: an alert of the same type, question and engine dated on or after its first
    absent day means this loss was reported already."""
    since = flag.get("since")
    return bool(since) and any(a.get("type") == flag["type"] and a.get("qid") == flag["qid"] and a.get("engine") == flag["engine"]
                               and str(a.get("date", "")) >= since for a in alerts)


def cited_before(site: Site, flag: dict, history: list[dict]) -> list[str]:
    """Our pages engines cited for the flag's question before the loss began (its `since`), the flag's engine first,
    then newest first. A stable loss spans several sampled days, so the last 7 calendar days can hold only absent
    answers: the whole loaded history is searched, not just that week."""
    since = flag.get("since") or "9999-12-31"
    rows = [a for a in history if a.get("qid") == flag["qid"] and str(a.get("created", ""))[:10] < since]
    rows.sort(key=lambda a: (a.get("engine") == flag["engine"], str(a.get("created", ""))), reverse=True)
    return list(dict.fromkeys(c["url"] for a in rows for c in a.get("citations", []) if site.owns(c["url"])))


def _fix(ctx: Ctx, site: Site, flag: dict, y_rows: list[dict], history: list[dict], audit_rows: dict) -> str:
    """Compare the top 2 cited pages now with our best page (the one engines cited before the loss); propose one
    action. `history` is every answer before Y the run loaded (HISTORY_DAYS)."""
    y = [a for a in y_rows if a["qid"] == flag["qid"] and a["engine"] == flag["engine"]]
    cited_now = [c["url"] for a in y for c in a.get("citations", []) if not site.owns(c["url"])][:2]
    ours = best_owned_page(audit_rows, flag["question"], cited_before(site, flag, history))
    gaps = []
    for u in cited_now:
        p = fetch_page(u)
        if p:
            gaps += [g for g in page_gaps(ours, p, flag["question"]) if g not in gaps]
    if ours is None:    # a new page is the owner's call, and only with first-hand material (never one page per question)
        return (f'decide: a page answering "{flag["question"]}" only if you have first-hand material for it '
                f'(cited now: {", ".join(host_of(u) for u in cited_now) or "n/a"})')
    if gaps:
        return f"edit {ours['url']}: add {', '.join(gaps[:2])}"
    if cited_now:
        return f"add {host_of(cited_now[0])} to the weekly citation hunt"
    return "no action: noise"


CHECK_ASK = "still answers the question AI assistants sent readers for"


def recheck_asks(site: Site, day) -> int:
    """Open "check <page> still answers..." rows raised before v14: the engine checks the page itself (page_check) and
    closes the row when the page is fine, or turns it into the fix the check found. Returns how many changed."""
    n = 0
    for r in store.open_actions(site.domain):
        if r.get("source") != "lost-citation alert" or CHECK_ASK not in str(r.get("action", "")) or not r.get("link"):
            continue
        pc = page_check(r["link"])
        if pc["ok"] is True:
            n += store.close_action(r["id"], day, f"the engine checked the page {day}: {pc['note']}; the AI-referral drop "
                                                  "is not a page problem (watched in data/alerts)")
        elif pc["ok"] is False:
            with store.LOCK:
                rows = store.actions()
                row = next((x for x in rows if x.get("id") == r["id"]), None)
                if row is not None and store.refresh_row(row, str(day), action=f"fix {urlsplit(r['link']).path or '/'}: {pc['problem']} "
                                                                             "(AI-assistant visits stopped)"):
                    row["owner"] = "Eng"
                    store.save_actions(rows)
                    n += 1
        elif "not judged from this runner" not in str(r.get("evidence") or ""):
            # the engine could not look (a bot wall, no answer): the row says so and stays the owner's (routing, C24.I)
            with store.LOCK:
                rows = store.actions()
                row = next((x for x in rows if x.get("id") == r["id"]), None)
                if row is not None and store.refresh_row(row, str(day), evidence=f"{row.get('evidence') or ''}; {pc['note']}".strip("; ")):
                    store.save_actions(rows)
                    n += 1
    return n


def landing_fix(facts: aivis.PageFacts, loss: dict) -> tuple[str, str]:
    """(owner kind, the one thing to check) for a lost AI landing page, from what the engine knows about it: Google's
    URL Inspection verdict, AI crawler access, the post's last edit. Owner kind: "owner" or "Eng"."""
    k, url = loss["key"], loss["url"]
    path = urlsplit(url).path or "/"
    state, cov, when = facts.google(k)
    ok, why = facts.crawlers(k, url)
    edit = facts.last_edit(k)
    if ok is False:
        return "Eng", f"let AI search fetchers read {path} again ({why})"
    if state == "not_indexed":
        return "owner", f'find why Google does not index {path} ("{cov}", inspected {when}), fix it, then request indexing'
    if edit and edit >= loss["last_session"]:      # the visits stopped once it changed
        return "owner", f"compare {path} with its version before the {edit} edit: AI-assistant visits stopped after it"
    return "check", f"check {path} still answers the question AI assistants sent readers for (indexed, readable, last edit {edit or 'unknown'})"


def page_check(url: str) -> dict:
    """The engine's own read-only look at a lost AI landing page (v14, C24.I), instead of asking the owner to check it:
    as Googlebot and as GPTBot, the status, noindex and readable text. {"ok": bool | None, "problem", "note"}; ok None
    when the page could not be judged from this runner (a bot wall or no answer)."""
    from ..http import fetch_as, is_challenge
    from ..page import parse
    notes = []
    for ua in ("Googlebot", "GPTBot"):
        f = fetch_as(url, ua, timeout=20, tries=2)
        if is_challenge(f.status, f.headers, f.text) or not f.status:
            return {"ok": None, "problem": "", "note": f"{ua}: not judged from this runner ({f.status or f.error})"}
        if f.status != 200 or not f.is_html:
            return {"ok": False, "problem": f"{ua} gets HTTP {f.status}", "note": ""}
        p = parse(url, f.text, f.status, f.headers)
        if p.noindex:
            return {"ok": False, "problem": f"the page serves noindex to {ua}", "note": ""}
        if p.text_chars < 1500:
            return {"ok": False, "problem": f"{ua} reads only {p.text_chars} characters", "note": ""}
        notes.append(f"{ua} 200, indexable, {p.text_chars} characters")
    return {"ok": True, "problem": "", "note": "; ".join(notes)}


def ai_referrals(ctx: Ctx, site: Site, day) -> dict:
    """GA4 AI-assistant referrals, whatever answer engines are configured: the last 28 days against the 28 before them,
    and lost AI landing pages (aivis.landing_losses: at least 4 sessions in the 28 days before the last 14, none in
    those 14), each joined to Google's index verdict, AI crawler access and the last edit, raised once as an action.
    Small numbers stay small: no change is judged under aivis.TOO_FEW sessions, and nothing is judged while a Google
    update holds evaluation. Returns {"line", "raised": [{"url", "owner", "fix", "why"}], "losses", "held"}."""
    rows, cov = searchdata.ai_stream(site.domain)
    if cov.get("source") is None:
        sd = load_search(site.domain)
        line = f"AI referrals {sd.ai_sessions()} (GA4 source totals, no landing pages)" if sd.ga4_sources else "AI referrals n/a"
        return {"line": line, "raised": [], "losses": None, "held": False}
    rows = aivis.ai_rows(rows)
    span = aivis.window(cov)
    prior = aivis.window(cov, back=aivis.PERIOD_DAYS)
    s, p = aivis.sessions_in(rows, span), aivis.sessions_in(rows, prior)
    if not cov.get("start"):          # a copied file with no rows and no window of its own: nothing is measured
        line = "AI referrals n/a (GA4 AI-referral file has no rows and no recorded window)"
    elif span is None:
        s = sum(aivis._n(r.get("sessions")) for r in rows if str(r.get("date")) >= str(cov["start"]))
        line = f"AI referrals {s} ({cov['start']}..{cov['end']}, under 28 days of GA4 data)"
    else:
        line = f"AI referrals {s} in 28 days" + (f" vs {p} the 28 before" if p is not None else "")
        if s < aivis.TOO_FEW and (p is None or p < aivis.TOO_FEW):
            line += f" (under {aivis.TOO_FEW}: too few to compare)"
    held, why = evaluation_hold(day, site.domain)
    if held:
        return {"line": line + " · AI landing pages not judged: " + why, "raised": [], "losses": None, "held": True}
    lost = aivis.landing_losses(site, rows, cov)
    if lost["status"] != "evaluated":
        return {"line": line, "raised": [], "losses": None, "held": False, "reason": lost.get("reason")}
    facts = aivis.PageFacts(site)
    rechecked = recheck_asks(site, day)
    known = {str(r.get("key")) for r in store.actions() if r.get("site") == site.domain}
    watch_path = store.data("alerts", f"{site.domain}-ai-landing-watch.json")
    prev = store.read_json(watch_path, []) or []
    known |= {str(w.get("key")) for w in prev if isinstance(w, dict) and w.get("key")}   # watched once: not fetched again
    raised, watched = [], []
    for x in lost["losses"]:
        key = f"ai landing loss {x['key']} {x['last_session']}"      # one loss = one alert, even after it is closed
        if key in known:
            continue
        owner, fix = landing_fix(facts, x)
        why_ = (f"GA4: {x['prior']} AI-assistant sessions ({', '.join(x['sources'])}) {lost['prior']['start']}..{lost['prior']['end']}, "
                f"none {lost['recent']['start']}..{lost['recent']['end']}; {facts.note(x['key'], x['url'])}")
        if owner == "check":       # nothing known wrong: the engine looks itself rather than asking (C24.I)
            pc = page_check(x["url"])
            if pc["ok"] is True:
                watched.append({"key": key, "url": x["url"], "why": f"{why_}; the engine checked it {day}: {pc['note']}"})
                continue
            if pc["ok"] is False:
                owner, fix = "Eng", f"fix {urlsplit(x['url']).path or '/'}: {pc['problem']} (AI-assistant visits stopped)"
            else:
                owner = "owner"
                why_ += f"; {pc['note']}"
        store.add_action(site.domain, fix, "lost-citation alert", ctx.owner if owner == "owner" else "Eng", link=x["url"],
                         evidence=why_, impact=float(x["prior"]), when=day, key=key)
        raised.append({"url": x["url"], "owner": ctx.owner if owner == "owner" else "Eng", "fix": fix, "why": why_})
    if watched:
        store.write_json(watch_path, (prev + [{"day": str(day), **w} for w in watched])[-200:])
    return {"line": line, "raised": raised, "losses": len(lost["losses"]), "held": False, "watched": len(watched)}


def run(ctx: Ctx, site: Site) -> dict:
    day, cfg = ctx.day, ctx.cfg
    reg = ensure(site, cfg.questions_per_site, day)
    retire_wrong(ctx, site)       # once per site: the docs-pass actions raised under the old rules that are wrong
    y_day = day
    y_all = [a for a in load_answers(site.domain, day, day) if not a.get("error")]
    y_rows = fresh(y_all)
    if not y_rows:
        ga = ai_referrals(ctx, site, day)
        res = None
        if ga["raised"]:      # a lost AI landing page is news with or without answer engines
            lines = ["Do next"] + [f"{i}. {r['owner']}: {r['fix']}" for i, r in enumerate(ga["raised"][:3], 1)]
            lines += [f"AEO alert — {store.fmt_day(day)} · {ga['line']}", "Why"]
            lines += [f"• {r['url']}: {r['why'][:220]}" for r in ga["raised"][:3]]
            lines.append(f"Details → {ctx.master_link(site, 'Alert log')}")
            res = publish(ctx, "lost-citation", site, lines[:POST_LINES])
        elif cfg.live_engines:
            note = f" ({len(y_all)} reused answers are not compared)" if y_all else ""
            res = publish(ctx, "lost-citation", site, [f"AEO alert: no fresh tracker answers collected for {day}{note}; nothing to compare",
                                                       ga["line"]])
        none = ("answer engines not used (owner decision); " if getattr(cfg, "ai_off", False)
                else "no answer engines configured; ")
        store.log_run("lost_citation", site.domain, ("" if cfg.live_engines else none) + ga["line"]
                      + (f"; {len(ga['raised'])} lost AI landing page(s) raised" if ga["raised"] else ""), day)
        out = {"flags": 0, "ai_referrals": ga["line"], "ai_losses": ga["losses"], "ai_raised": len(ga["raised"]),
               "cached_excluded": len(y_all)}
        if not cfg.live_engines:
            out["skipped"] = "not used (owner decision)" if getattr(cfg, "ai_off", False) else "no engines"
        if res is not None:
            out["post"] = res
        return out
    older_all = [a for a in load_answers(site.domain, y_day - timedelta(days=HISTORY_DAYS), y_day - timedelta(days=1)) if not a.get("error")]
    older = fresh(older_all)
    cached_excluded = len(y_all) - len(y_rows) + len(older_all) - len(older)
    b_rows = [a for a in older if str(a.get("created", ""))[:10] >= str(y_day - timedelta(days=7))]
    for rows in (y_rows, older):  # recompute with the current brand rules
        for a in rows:
            a["named"] = named(a.get("text", ""), site)
            a["cited"] = any(site.owns(c["url"]) for c in a.get("citations", []))
    competitors = list(dict.fromkeys(site.competitors + competitor_domains(b_rows + y_rows, site)))
    flags = detect(site, y_rows, b_rows, reg, competitors, y_day, history=older + y_rows)
    flags = [f for f in flags if not already_alerted(f, store.alerts(site.domain))]
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    for f in flags:
        if f["type"] in ("LOST NAME", "LOST CITE", "TAKEOVER"):
            f["fix"] = _fix(ctx, site, f, y_rows, older, audit_rows)
        elif f["type"] == "NEW SOURCE":
            f["fix"] = f"add {f['domain']} to the weekly citation hunt"
        else:
            f["fix"] = "keep: no action"
    store.add_alerts(site.domain, [{"date": str(day), **f, "status": "open"} for f in flags])

    # AI referrals (GA4): 28 days against the 28 before, and lost AI landing pages (one day against another is noise
    # at a few sessions a day)
    ga = ai_referrals(ctx, site, day)
    referrals = ga["line"]

    counts = Counter(f["type"] for f in flags)
    lost = counts["LOST NAME"] + counts["LOST CITE"]
    engines_y = {a["engine"] for a in y_rows}
    gaps = [e.name for e in cfg.live_engines if e.name not in engines_y]
    notes = {g: engine_note(g) for g in gaps}       # e.g. "breaker open: invalid key"
    head = f"*AEO alert — {store.fmt_day(day)}* · {lost} lost · {counts['TAKEOVER']} takeovers · {counts['WIN']} wins · {referrals}" + \
           "".join(f" (no {g} data: {notes[g]})" if notes[g] else f" (no {g} data)" for g in gaps)
    details = ctx.master_link(site, "Alert log")
    actionable = [f for f in flags if f["type"] in LOSS and not f["fix"].startswith("no action")]
    # the ChatGPT name rate halved: news for the owner even when no flag is new today (the first days of a broad loss
    # raise no stable-loss flag yet, and a loss alerted already is not re-flagged). Unless a ChatGPT loss flag already
    # carries the fix, the post and the DM name the drop and the answers behind it.
    chat_y = [a for a in y_rows if a["engine"] == "chatgpt"]
    chat_b = [a for a in b_rows if a["engine"] == "chatgpt"]
    rate_y = sum(a["named"] for a in chat_y) / len(chat_y) if chat_y else None
    rate_b = sum(a["named"] for a in chat_b) / len(chat_b) if chat_b else None
    rate_drop = rate_y is not None and bool(rate_b) and rate_y < rate_b / 2
    chat_loss = [f for f in actionable if f["engine"] == "chatgpt"]
    drop_why = f"ChatGPT name rate {rate_y:.0%} today vs {rate_b:.0%} last week" if rate_drop else ""
    drop_do = (rate_drop_action(chat_y, chat_b, ctx.link(f"data/answers/{site.domain}/{day}.jsonl"))
               if rate_drop and not chat_loss else "")
    tally = (f"{len(y_rows)} answers · named {sum(a['named'] for a in y_rows)} · cited {sum(a['cited'] for a in y_rows)}"
             f" · {API_LABEL}")
    # a lost AI landing page is the Do next of a day with no answer flag (its action is raised either way)
    lost_ai = [f"{r['owner']}: {r['fix']}" for r in ga["raised"][:2]]
    if not flags and not drop_do and not lost_ai:
        lines = [head, "Do next: nothing today.", tally]
    elif not flags and not drop_do:
        lines = [head, "*Do next*", *[f"{i}. {x}" for i, x in enumerate(lost_ai, 1)], "*Why*",
                 *[f"• {r['url']}: {r['why'][:200]}" for r in ga["raised"][:2]], tally]
    elif not flags:
        lines = [head, "*Do next*", f"1. {ctx.owner}: {drop_do}", "*Why*", f"• {drop_why}", tally]
    else:
        lines = [head, "*Do next*"]
        for i, f in enumerate(actionable[:3], 1):
            owner = "agent" if f["fix"].startswith("edit") else ctx.owner
            lines.append(f'{i}. {owner}: {f["fix"]} — "{f["question"]}" ({f["engine"]})')
        if drop_do:
            lines.append(f"{len(actionable[:3]) + 1}. {ctx.owner}: {drop_do}")
        elif not actionable:
            lines.append("Nothing to fix: wins and new sources only.")
        lines.append("*Why*")
        why = [f"• {drop_why}"] if drop_do else []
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
        lines += why[:min(5, POST_LINES - 1 - len(lines))] + [f"Details → {details}"]   # Details stays under the cap
    res = publish(ctx, "lost-citation", site, lines)
    # action tracker rows for the fixes (deduplicated)
    for f in flags:
        if f["type"] in ("LOST NAME", "LOST CITE", "TAKEOVER") and f["fix"].startswith(("edit", "decide")):
            store.add_action(site.domain, f["fix"], "lost-citation alert", "agent" if f["fix"].startswith("edit") else ctx.owner,
                             evidence=f'{f["type"]} {f["engine"]} "{f["question"]}": {f["detail"]}',
                             impact=150.0 if f.get("monitor") == "brand" else 80.0, when=day)

    # escalation (at most one DM)
    dm = None
    by_engine = Counter(f["engine"] for f in flags if f["type"] in ("LOST NAME", "LOST CITE"))
    brand_lost = [f for f in flags if f.get("monitor") == "brand" and f["type"] in ("LOST NAME", "LOST CITE")]
    # the DM's Do comes from the flag behind its reason, never from a WIN or a NEW SOURCE
    reason, top = None, None
    if brand_lost:
        reason, top = f'brand question lost: "{brand_lost[0]["question"]}" ({brand_lost[0]["engine"]})', brand_lost[0]
    elif by_engine and by_engine.most_common(1)[0][1] >= 3:
        e, n = by_engine.most_common(1)[0]
        reason = f"{n} lost flags on {e} today"
        top = next(f for f in flags if f["type"] in ("LOST NAME", "LOST CITE") and f["engine"] == e)
    elif rate_drop:
        reason, top = drop_why, (chat_loss[0] if chat_loss else None)
    if reason:
        do = top.get("fix", "review the alert") if top else drop_do
        dm = owner_dm(ctx, "lost-citation", site, [reason, f"Post → reports/{day}/lost-citation.md",
                                                     f"Do: {do}", "Reply here if a decision is needed."])
    return {"flags": len(flags), "counts": dict(counts), "post": res, "dm": dm, "cached_excluded": cached_excluded}


def rate_drop_action(chat_y: list[dict], chat_b: list[dict], where: str = "") -> str:
    """The one thing to do when the ChatGPT name rate halved and no ChatGPT loss flag carries a fix: the questions
    ChatGPT named in the prior 7 days and did not name today; when none of them was asked today (the panel rotates),
    today's questions and the file holding today's answers (`where`)."""
    named_before = {a["qid"] for a in chat_b if a.get("named")}
    dropped = list(dict.fromkeys(a.get("question") or a["qid"] for a in chat_y if a["qid"] in named_before and not a.get("named")))
    if dropped:
        more = f" and {len(dropped) - 1} more" if len(dropped) > 1 else ""
        return f'review ChatGPT\'s answers to "{dropped[0]}"{more}: named in the prior 7 days, not today'
    named_y = sum(1 for a in chat_y if a.get("named"))
    asked = list(dict.fromkeys(a.get("question") or a["qid"] for a in chat_y))
    more = f" and {len(asked) - 1} more" if len(asked) > 1 else ""
    n = len(chat_y)
    return (f"review today's {n} ChatGPT answer{'s' if n != 1 else ''} ({named_y} name us), to \"{asked[0]}\"{more}"
            + (f": {where}" if where else ""))
