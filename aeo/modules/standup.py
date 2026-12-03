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

from .. import store
from ..config import Site, norm_url
from . import Ctx, doctor, publish, updates

DOC_LINES = 2

ISSUE_WORDS = {
    "no_direct_answer": ("direct answer", "answer-first", "drafted answer", "replace the intro"),
    "no_lists_tables": ("comparison table", "table"), "noindex": ("noindex",),
    "meta_description_missing": ("meta description",), "title_length": ("title",), "no_article_schema": ("article/blogposting schema",),
}


def verify_done(row: dict, audit_rows: dict, alerts: list[dict], since: str) -> str:
    """Evidence that an open action is done, or "" when there is none."""
    if str(row.get("key", "")).startswith(("refresh-seo", "refresh-evidence")):
        return ""   # an audit cannot show that the approved text, or the owner's evidence, is on the page
    text = row["action"].lower()
    if re.search(r"\bfaq ?page\b|\bfaq (schema|markup)\b", text):   # retired ask, whatever the page says now
        return "no longer an action: Google stopped showing FAQ rich results on 2026-05-07 (developers.google.com/search/updates)"
    m = re.search(r"https?://\S+", row["action"] + " " + row.get("link", ""))
    page = audit_rows.get(norm_url(m.group(0).rstrip(".,)"))) if m else None
    if page and page.get("checked", "") > row["added"]:
        codes = {i["code"] for i in page.get("issues", [])}
        for code, words in ISSUE_WORDS.items():
            if any(w in text for w in words) and code not in codes:
                return f"audit {page['checked']}: {code} resolved on {page['url']}"
        if "table" in text and page.get("tables"):
            return f"audit {page['checked']}: table present"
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
    applied = [f for f in fixlog if in_window(f.get("date", "")) and f.get("result") == "live"]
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
    waiting = [r for r in store.open_actions(site.domain) if r["owner"] == owner]
    if waiting:
        out.append(f"• waiting on {owner}: {waiting[0]['action'][:90]}")
    return out


def _action_line(i: int, r: dict) -> str:
    link = r.get("link") or ""
    return f"{i}. {r['owner']}: {r['action'][:180]}" + (f" · {link}" if link and link not in r["action"] else "")


def _choose(site: Site, limit: int) -> list[dict]:
    rows = store.open_actions(site.domain)
    rows.sort(key=lambda r: (-(r.get("impact") or 0), r["added"]))
    return rows[:limit]


def google_lines(day: date) -> tuple[list[str], list[str]]:
    """(the "Google:" line when the phase is not quiet, up to DOC_LINES docs changes first seen today)."""
    line = updates.status_line(day)
    return ([line] if line else []), [updates.doc_line(d) for d in updates.new_docs(day)[:DOC_LINES]]


def _fit(room: int, shipped: list[str], docs: list[str]) -> tuple[list[str], list[str]]:
    """Share the lines left under the cap: yesterday's work keeps at least 2 (or all it has), docs news gets the rest."""
    keep = min(len(shipped), room, max(min(len(shipped), 2), room - len(docs)))
    return shipped[:keep], docs[:max(room - keep, 0)]


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    closed = maintain_tracker(site, day)
    details = ctx.master_link(site)
    if day.weekday() == 0:
        start, end = day - timedelta(days=7), day - timedelta(days=1)
        title = publish(ctx, "standup", site, [f"*AEO weekly — Mon, {store.fmt_short(day)}*"])
        rows = store.actions()
        site_rows = [r for r in rows if r["site"] == site.domain]
        added = [r for r in site_rows if str(start) <= r["added"] <= str(end)]
        done = [r for r in site_rows if r.get("done") and str(start) <= r["done"] <= str(end)]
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
        lines = ["*This week's priorities*"]
        lines += [_action_line(i, r) for i, r in enumerate(_choose(site, 6), 1)]
        lines += google + docs
        lines += ["*Last week in numbers*",
                  f"• tracker: {len(done)} done / {len(added)} added / {len(old)} open >14 days",
                  f"• daily alerts: {c['LOST NAME'] + c['LOST CITE']} lost, {c['TAKEOVER']} takeovers" + (f" ({comps.most_common(1)[0][0]})" if comps else "") + f", {c['WIN']} wins",
                  f"• crawler regressions: {regs} caught / {fixes} fixed"]
        if scores:
            lines.append(f"• AEO page score: {sum(scores) / len(scores):.0f}/100 average over {len(scores)} articles")
        stale = doctor.freshness_line(site.domain)
        tail = ([stale] if stale else []) + [f"Details → {details}"]
        weak = sorted(audit_rows.values(), key=lambda r: -(r.get("demand") or 0))
        gaps = Counter(i["code"] for r in weak[:50] for i in r.get("issues", []))
        room = 20 - len(lines) - len(tail)   # the gaps give way so the details link always fits the 20-line cap
        if gaps and room >= 2:
            lines.append("*Biggest gaps*")
            lines += [f"• {n} of the top {min(50, len(weak))} pages: {code.replace('_', ' ')}" for code, n in gaps.most_common(min(3, room - 1))]
        lines += tail
        reply = publish(ctx, "standup", site, lines, limit=20)
        return {"closed": len(closed), "post": [title, reply]}
    y = day - timedelta(days=1)
    actions = _choose(site, 3)
    shipped = _yesterday_lines(site, y, y, closed, ctx.owner)
    open_rows = store.open_actions(site.domain)
    mine = sum(1 for r in open_rows if r["owner"] == ctx.owner)
    n_shipped = next((int(m.group(1)) for l in shipped for m in [re.search(r"shipped: (\d+)", l)] if m), 0)
    lines = [f"*AEO daily — {store.fmt_day(day)}* · {n_shipped} shipped yesterday · {len(open_rows)} open actions ({mine} on {ctx.owner})", "*Do today*"]
    lines += [_action_line(i, r) for i, r in enumerate(actions, 1)] or ["Nothing open."]
    stale = doctor.freshness_line(site.domain)
    google, docs = google_lines(day)
    lines += google
    # 12-line cap: header, "Do today", actions, "Yesterday" and the details link are fixed; the rest share what is left
    room = 12 - len(lines) - 2 - (1 if stale else 0)
    shipped, docs = _fit(room, shipped or ["• nothing shipped or flagged yesterday"], docs)
    lines += ["*Yesterday*"] + shipped + docs + ([stale] if stale else []) + [f"Details → {details}"]
    return {"closed": len(closed), "post": publish(ctx, "standup", site, lines)}
