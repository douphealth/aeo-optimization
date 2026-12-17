"""Skill: AEO Daily Standup (daily, after the crawler monitor and the lost-citation alert).

Tuesday-Sunday: one post about yesterday. Monday: a weekly title plus a reply covering last
Monday-Sunday. Before choosing actions it closes Action tracker rows that the latest evidence
proves done (the page audit no longer shows the issue, or a WIN alert for the question).
When Google is pre-announcing, rolling out or settling an update, one "Google:" line says so, and up to two
lines name Search Central docs changes first seen today (by the daily updates step), within the line caps.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta

from .. import priority, store
from ..config import Site, norm_url
from . import Ctx, doctor, publish, updates

DOC_LINES = 2

# The audit code an action's wording asks to clear: exact phrases, so "rewrite the title and meta description" (a CTR
# rewrite) maps to nothing and "shorten the meta description" is the length issue, never the missing one.
ISSUE_PATTERNS = (
    ("no_direct_answer", re.compile(r"direct answer|answer-first|drafted answer|replace the intro")),
    ("no_lists_tables", re.compile(r"comparison table|\badd an? (?:list|table)\b")),
    ("noindex", re.compile(r"\bremove (?:the )?(?:robots )?noindex\b")),
    ("meta_description_missing", re.compile(r"\badd an? meta description\b")),
    ("meta_description_length", re.compile(r"\b(?:shorten|lengthen) the meta description\b")),
    ("title_length", re.compile(r"\b(?:shorten|lengthen) the title\b")),
    ("no_article_schema", re.compile(r"article/blogposting schema")),
)
GROUPED = re.compile(r"\bon (\d+) (?:new/updated )?page\(s\)")
# the sources that raise an action from an audit code the page had: only there does the code's absence mean "resolved".
# A Search Console ask that merely mentions a "direct answer" (seo:striking) never had the code, so its absence proves nothing.
AUDIT_SOURCES = ("docs pass", "publish-to-index", "crawler monitor")


def evaluated(code: str, page: dict) -> bool:
    """Whether the audit tested `code` on this page (aeo/score.py): answers, lists and article schema only on articles
    (lists from 600 words, article schema only where JSON-LD exists), a title's length only when it has one. An issue
    the audit never looked for is not "resolved"."""
    article = page.get("kind") == "article"
    codes = {i.get("code") for i in page.get("issues", [])}
    if code == "no_direct_answer":
        return article
    if code == "no_lists_tables":
        return article and (page.get("words") or 0) >= 600
    if code == "no_article_schema":
        return article and "no_jsonld" not in codes and bool(page.get("types"))
    if code == "title_length":
        return "title_missing" not in codes
    return code in ("noindex", "meta_description_missing", "meta_description_length")


def _urls(row: dict) -> list[str]:
    """Every page an action covers. A grouped row ("on 32 page(s), e.g. ...") counts only with its full list
    (`urls`); with one page its example is the list; without a list it covers nothing that can be checked."""
    if row.get("urls"):
        return [str(u) for u in row["urls"]]
    g = GROUPED.search(row["action"])
    if g and int(g.group(1)) != 1:
        return []
    m = re.search(r"https?://\S+", row["action"] + " " + row.get("link", ""))
    return [m.group(0).rstrip(".,)")] if m else []


def verify_done(row: dict, audit_rows: dict, alerts: list[dict], since: str) -> str:
    """Evidence that an open action is done, or "" when there is none."""
    if str(row.get("key", "")).startswith(("refresh-seo", "refresh-evidence")):
        return ""   # an audit cannot show that the approved text, or the owner's evidence, is on the page
    text = row["action"].lower()
    if re.search(r"\bfaq ?page\b|\bfaq (schema|markup)\b", text):   # retired ask, whatever the page says now
        return "no longer an action: Google stopped showing FAQ rich results on 2026-05-07 (developers.google.com/search/updates)"
    wanted = [code for code, rx in ISSUE_PATTERNS if rx.search(text)] if row.get("source") in AUDIT_SOURCES else []
    urls = _urls(row)
    pages = [audit_rows.get(norm_url(u)) for u in urls]
    if urls and all(p and p.get("checked", "") > row["added"] for p in pages):
        if wanted and all(evaluated(c, p) and c not in {i["code"] for i in p.get("issues", [])} for p in pages for c in wanted):
            last = max(p["checked"] for p in pages)
            where = pages[0]["url"] if len(pages) == 1 else f"all {len(pages)} pages"
            return f"audit {last}: {', '.join(wanted)} resolved on {where}"
        if "table" in text and all(p.get("tables") for p in pages):
            return f"audit {max(p['checked'] for p in pages)}: table present"
    q = re.search(r'"([^"]{8,})"', row.get("evidence", "") + " " + row["action"])
    if q:
        for al in alerts:
            if al.get("type") == "WIN" and al.get("question") == q.group(1) and al["date"] >= since:
                return f"WIN {al['date']} on {al['engine']}"
    return ""


def maintain_tracker(site: Site, day: date) -> list[dict]:
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    alerts = store.alerts(site.domain)
    closed = []
    for row in store.open_actions(site.domain):
        ev = verify_done(row, audit_rows, alerts, row["added"])
        if ev and store.close_action(row["id"], day - timedelta(days=1), ev):
            closed.append({**row, "evidence": ev})
    return closed


def _yesterday_lines(site: Site, start: date, end: date, closed: list[dict], owner: str) -> list[str]:
    def in_window(d: str) -> bool:
        return str(start) <= d[:10] <= str(end)
    changelog = [l for l in store.get_section(site.domain, "Changelog").splitlines() if l.startswith("- ") and in_window(l[2:12])]
    crawler = [l for l in store.get_section(site.domain, "Crawler change history").splitlines() if l.startswith("- ") and in_window(l[2:12])]
    regs = sum(int(m.group(1)) for l in crawler for m in [re.search(r"· (\d+) regressions", l)] if m)
    fixes = sum(int(m.group(1)) for l in crawler for m in [re.search(r"· (\d+) fixes", l)] if m)
    alerts = [a for a in store.alerts(site.domain) if in_window(a["date"])]
    c = Counter(a["type"] for a in alerts)
    comps = Counter(a.get("competitor") for a in alerts if a.get("competitor"))
    fixlog = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
    from .fixer import UNDO_FIXES, is_undone, undone_links
    undone = undone_links(fixlog)
    # v19 (C28.C): an owner's undo is no AEO fix, and a fix already undone no longer counts as live
    applied = [f for f in fixlog if isinstance(f, dict) and in_window(f.get("date", "")) and f.get("result") == "live"
               and f.get("fix") not in UNDO_FIXES and not is_undone(f, undone)]
    out = []
    # Changelog also contains URL Inspection, refresh and other events. Only count
    # distinct URLs in the publish-to-index records, not arbitrary changelog lines.
    publications = {m.group(1) for line in changelog
                    if (m := re.match(r"- \d{4}-\d{2}-\d{2} published (https?://\S+?);", line))}
    inspections = sum(1 for line in changelog if re.match(r"- \d{4}-\d{2}-\d{2} GSC inspection of ", line))
    if publications or applied:
        out.append(f"• shipped: {len(publications)} distinct publication/update checks · {len(applied)} AEO fixes live" + (f" · e.g. {applied[0]['url']}" if applied else ""))
    if inspections:
        out.append(f"• inspected: {inspections} separate Google URL Inspection result(s)")
    if regs or fixes:
        out.append(f"• site/technical: {regs} crawler regressions caught · {fixes} fixed")
    if alerts:
        out.append(f"• tracking: {c['LOST NAME'] + c['LOST CITE']} lost, {c['TAKEOVER']} takeovers" + (f" ({comps.most_common(1)[0][0]})" if comps else "") + f", {c['WIN']} wins")
    if closed:
        out.append(f"• done: {len(closed)} tracker rows closed with evidence (#{', #'.join(str(r['id']) for r in closed[:4])})")
    waiting = priority.do_next([r for r in store.open_actions(site.domain) if r["owner"] == owner], 1)
    if waiting:
        out.append(f"• waiting on {owner}: {waiting[0]['action'][:90]}")
    return out


def _action_line(i: int, r: dict) -> str:
    link = r.get("link") or ""
    return (f"{i}. {r['owner']}: {r['action'][:180]}" + (f" · {link}" if link and link not in r["action"] else "")
            + (f" · {priority.label(r)}" if r.get("priority") else ""))


def _choose(site: Site, limit: int) -> list[dict]:
    """The open actions to do first: by priority, then value (priority.sort_key); never a monitor-only row or one held
    for a Google update."""
    return priority.do_next(store.open_actions(site.domain), limit)


def _week_focus(site: Site, limit: int) -> tuple[list[dict], int]:
    """The Monday post's priorities (C17.C): only P1/P2 rows and rows with an estimated gain (priority.in_focus); a
    cross-site template ask only in the post of the site whose row leads the group (priority.group_lead: the
    best-sorted in-focus one, so a P1 on any site reaches a post), naming the others. Returns (rows, how many open
    rows to do are left out: the dashboard's "show all")."""
    every = [r for r in store.open_actions() if priority.doable(r)]
    groups: dict[str, list[dict]] = {}
    for r in every:
        if r.get("group"):
            groups.setdefault(r["group"], []).append(r)
    rows = [r for r in every if r.get("site") == site.domain]
    lead = [r for r in rows if not r.get("group") or priority.group_lead(groups[r["group"]]) is r]
    focus = sorted([r for r in lead if priority.in_focus(r)], key=priority.sort_key)
    return focus[:limit], len(lead) - len(focus[:limit])


def _focus_line(i: int, r: dict) -> str:
    line = _action_line(i, r)
    others = [d for d in r.get("group_sites") or [] if d != r.get("site")]
    return line + (f" · same ask on {len(others)} more site{'s' if len(others) != 1 else ''} ({', '.join(others)})" if others else "")


def google_lines(day: date) -> tuple[list[str], list[str]]:
    """(the "Google:" line when the phase is not quiet, up to DOC_LINES docs changes first seen today)."""
    line = updates.status_line(day)
    return ([line] if line else []), [updates.doc_line(d) for d in updates.new_docs(day)[:DOC_LINES]]


def _fit(room: int, shipped: list[str], docs: list[str]) -> tuple[list[str], list[str]]:
    """Share the lines left under the cap: yesterday's work keeps at least 2 (or all it has), docs news gets the rest."""
    keep = min(len(shipped), room, max(min(len(shipped), 2), room - len(docs)))
    return shipped[:keep], docs[:max(room - keep, 0)]


def writes_line(site: Site) -> str:
    """v25 (C36.A/E): one line on what the engine may write on the site: free WordPress write slots (the first day one
    frees when none) and other writers' re-dating. "" for a site without WordPress or with nothing measured."""
    if not getattr(site, "wordpress", True):
        return ""
    from .. import churn, limits
    doc = churn.read(site.domain)
    b = limits.free_slots(site.domain)
    if doc is None and b.get("free"):
        return ""
    if b.get("free"):
        slots = f"{b['free']} write slot(s) free"
    elif b.get("code") in ("budget_unknown", "shared_budget_unknown"):
        slots = "write budget unknown (journal or shared quota unreadable): nothing sent"      # never "full"
    elif b.get("code") == "owner_limit_0":
        slots = "owner's daily write limit is 0: nothing sent until the owner changes it"
    else:
        slots = f"0 write slots until {b.get('frees_on') or 'unknown'} ({b.get('code') or 'budget'})"
    return f"• writes: {slots}; {churn.text(doc)}"


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    prio = priority.apply(ctx.cfg, day, [site])     # values, priorities, executors and holds for today
    priority.archive(day)
    closed = maintain_tracker(site, day)
    details = ctx.master_link(site)
    if day.weekday() == 0:
        start, end = day - timedelta(days=7), day - timedelta(days=1)
        title = publish(ctx, "standup", site, [f"*AEO weekly — Mon, {store.fmt_short(day)}*"])
        rows = store.actions()
        site_rows = [r for r in rows if r["site"] == site.domain]
        added = [r for r in site_rows if str(start) <= r["added"] <= str(end)]
        # a row closed with another site's row of the same ask (store.close_group) is counted there, once
        done = [r for r in site_rows if r.get("done") and str(start) <= r["done"] <= str(end) and not r.get("closed_with")]
        old = [r for r in site_rows if r["status"] != "done" and r["added"] <= str(day - timedelta(days=14))]
        alerts = [a for a in store.alerts(site.domain) if str(start) <= a["date"] <= str(end)]
        c = Counter(a["type"] for a in alerts)
        comps = Counter(a.get("competitor") for a in alerts if a.get("competitor"))
        crawler = [l for l in store.get_section(site.domain, "Crawler change history").splitlines() if l.startswith("- ") and str(start) <= l[2:12] <= str(end)]
        regs = sum(int(m.group(1)) for l in crawler for m in [re.search(r"· (\d+) regressions", l)] if m)
        fixes = sum(int(m.group(1)) for l in crawler for m in [re.search(r"· (\d+) fixes", l)] if m)
        audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
        scores = [r["score"] for r in audit_rows.values() if r.get("kind") == "article"]
        google, docs = google_lines(day)
        lines = ["*This week's priorities* (P1/P2 and valued)"]
        week, rest = _week_focus(site, 6)
        lines += [_focus_line(i, r) for i, r in enumerate(week, 1)] or ["Nothing at P1/P2 or with a value."]
        if rest:
            lines.append(f"+{rest} more open, P3/P4 without a value: dashboard Inbox, \"show all\"")
        lines += google + docs
        lines += ["*Last week in numbers*",
                  f"• tracker: {len(done)} done / {len(added)} added / {len(old)} open >14 days",
                  f"• daily alerts: {c['LOST NAME'] + c['LOST CITE']} lost, {c['TAKEOVER']} takeovers" + (f" ({comps.most_common(1)[0][0]})" if comps else "") + f", {c['WIN']} wins",
                  f"• crawler regressions: {regs} caught / {fixes} fixed"]
        if scores:
            lines.append(f"• AEO page score: {sum(scores) / len(scores):.0f}/100 average over {len(scores)} articles")
        stale = doctor.freshness_line(site.domain, day)
        tail = ([stale] if stale else []) + [f"Details → {details}"]
        if (wl := writes_line(site)) and len(lines) + 1 + len(tail) <= 20:   # v25: only where the 20-line cap has room
            lines.append(wl)
        weak = sorted(audit_rows.values(), key=lambda r: -(r.get("demand") or 0))
        gaps = Counter(i["code"] for r in weak[:50] for i in r.get("issues", []))
        room = 20 - len(lines) - len(tail)   # the gaps give way so the details link always fits the 20-line cap
        if gaps and room >= 2:
            lines.append("*Biggest gaps*")
            lines += [f"• {n} of the top {min(50, len(weak))} pages: {code.replace('_', ' ')}" for code, n in gaps.most_common(min(3, room - 1))]
        lines += tail
        reply = publish(ctx, "standup", site, lines, limit=20)
        return {"closed": len(closed), "priority": prio, "post": [title, reply]}
    y = day - timedelta(days=1)
    actions = _choose(site, 3)
    shipped = _yesterday_lines(site, y, y, closed, ctx.owner)
    open_rows = store.open_actions(site.domain)
    mine = sum(1 for r in open_rows if r["owner"] == ctx.owner and priority.doable(r))
    n_shipped = next((int(m.group(1)) for l in shipped for m in [re.search(r"shipped: (\d+)", l)] if m), 0)
    lines = [f"*AEO daily — {store.fmt_day(day)}* · {n_shipped} shipped yesterday · {len(store.countable(open_rows))} open actions ({mine} on {ctx.owner})", "*Do today*"]
    lines += [_action_line(i, r) for i, r in enumerate(actions, 1)] or ["Nothing open."]
    stale = doctor.freshness_line(site.domain, day)
    wl = writes_line(site)
    google, docs = google_lines(day)
    lines += google
    # 12-line cap: header, "Do today", actions, "Yesterday" and the details link are fixed; the rest share what is left
    room = 12 - len(lines) - 2 - (1 if stale else 0) - (1 if wl else 0)
    shipped, docs = _fit(room, shipped or ["• nothing shipped or flagged yesterday"], docs)
    lines += ["*Yesterday*"] + shipped + docs + ([stale] if stale else []) + ([wl] if wl else []) + [f"Details → {details}"]
    return {"closed": len(closed), "priority": prio, "post": publish(ctx, "standup", site, lines)}
