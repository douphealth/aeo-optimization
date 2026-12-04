"""SEO traffic opportunities from Search Console and Bing (weekly): the fastest ways to more clicks.

  striking   queries ranking 4-15 with real impressions: answer them directly in the section that covers them
  questions  question and long (6+ word) queries a page already gets impressions for (Search Console's page, else
             the page Bing ranks): add a specific answer for them to that page, grouped per page (one page answers
             many related questions); valued up to position 3 from 4-15 and up to 10 from further down, else unvalued
  gap        a question (never just a long query) no page on the site covers and no page ranks top 20 for on either
             engine: a new page, only if the owner has first-hand material for it; owner-gated and at most 1 per site
             per 30 days, counted from the day it is raised to the owner (Google treats pages made per query variation
             as scaled content abuse: https://developers.google.com/search/docs/fundamentals/ai-optimization-guide)
  video      up to 3 visual queries with 30+ impressions where the page ranks top 20: record a short video and embed
             it on the page (unvalued)
  decay      pages whose clicks fell 40%+ against a snapshot three or more weeks old: refresh
             (only while search-console-seo has no prior window; its declining pages replace it after)

CTR rewrites, page-1 pushes, cannibalization and declining pages come from search-console-seo (gsc.py),
which runs first; queries it already covers are skipped here so no fix is counted twice.

Every action carries a stable key (item_key: its type and page, query or title suffix), so a finding whose numbers
move stays one row. Each run reports the keys of every finding it evaluated (`current_keys`, C6, per `seo:<type>`):
held new-page candidates and videos past the cap of 3 included, so the autopilot closes only asks whose finding is
gone. A type the run could not evaluate is left out: striking and video without Search Console queries, decay
without a snapshot 3+ weeks old or once search-console-seo has a prior window, the template without an audit.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import timedelta
from urllib.parse import urlsplit

from .. import store
from ..compare import best_owned_page
from ..config import Site, norm_url
from ..score import key_terms
from ..searchdata import load as load_search
from . import Ctx, publish
from .panel import QUESTIONISH

CTR = {1: 0.28, 2: 0.15, 3: 0.10, 4: 0.07, 5: 0.05, 6: 0.04, 7: 0.03, 8: 0.025, 9: 0.02, 10: 0.018}
LONG_QUERY = 6                    # words: Google's December 2026 core update targets longer, more complex questions
NEW_PAGE_EVERY_DAYS = 30
POST_LINES = 12                   # the channel post's line cap (publish() keeps the first 12)
MAX_VIDEOS = 3
VIDEO_MIN_IMPRESSIONS, VIDEO_MAX_POSITION = 30, 20     # demand a video needs: 28-day impressions, and the page shows
# a task you show or a thing you look at; a bare "how to" ("how to find destiny number") is not visual
VISUAL = re.compile(r"\b(step by step|diy|install|set ?up|assemble|repot|propagat\w*|prun\w*|trim|tie|fold|sew|knit|"
                    r"mount|wire|seal|repair|clean|replace|identify|tutorial|demo|what does .+ look like|looks? like|"
                    r"pictures?|photos?|before and after)\b", re.I)
UTILITY_DOC = "https://developers.google.com/search/docs/ranking/principles-for-ranking-results"
VIDEO_WHY = ("Google ranks every result format, videos included, on its utility for the query (" + UTILITY_DOC + "). "
             "Reported by SISTRIX (UK data, November 2026 core update): YouTube was the one stand-out gainer. Reported by an "
             "SEO tutorial (Rob Hoffman, 2026-12-01), not confirmed by Google: YouTube is the most-cited domain in AI Overviews.")


def expected_ctr(position: float) -> float:
    if position <= 0:
        return 0.0
    return CTR.get(max(1, round(position)), 0.01 if position <= 20 else 0.003)


def _covers(row: dict | None, query: str, position: float) -> bool:
    """The page that gets the query is on its topic: it ranks in the top 20 for it, or a quarter of the query's key
    terms are in its title or H1 (a page that shares none of them got the impressions by accident)."""
    if not row:
        return False
    if position and position <= 20:
        return True
    terms = set(key_terms(query))
    have = set(key_terms((row.get("title") or "") + " " + (row.get("h1") or "")))
    return len(terms & have) / max(len(terms), 1) >= 0.25


def _quoted(qs: list[str], n: int = 3) -> str:
    more = f" and {len(qs) - n} more" if len(qs) > n else ""
    return "; ".join(f'"{q}"' for q in qs[:n]) + more


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _ranked_page(rows: list[dict]) -> dict | None:
    """Of the rows naming a page for one query, the page that gets it most (most impressions, then best position)."""
    rows = [r for r in rows if r.get("page")]
    return min(rows, key=lambda r: (-_num(r.get("impressions")), _num(r.get("position")) or 999)) if rows else None


def question_gain(position: float, impressions: float) -> float:
    """Clicks/28d est. from answering a question on the page that gets it: up to position 3 from striking distance
    (4-15, as the striking items), up to position 10 from further down. 0 when it already ranks there."""
    target = 3 if position <= 15 else 10
    return impressions * max(0.0, expected_ctr(target) - expected_ctr(position))


def questions(sd, audit_rows: dict, used: set, skip_q: set) -> list[dict]:
    """Question and long queries, mapped to the page that already gets them and grouped per page: one item per page.
    Search Console rows name their page; a Bing query goes to the page Bing ranks for it (Bing's page x query data),
    else the page Search Console shows for it, and only then to the best title match.

    A query no page covers is a new-page candidate ("gap"), one item per query, and only when it is a question: a long
    query without one is never a new page. A query that ranks in the top 20 on either engine is covered by a page
    already, so it is never a gap."""
    bing_pages: dict[str, list[dict]] = {}
    for r in sd.bing_page_queries:
        bing_pages.setdefault((r.get("query") or "").strip().lower(), []).append(r)
    gsc_pages: dict[str, list[dict]] = {}
    for r in sd.queries:
        gsc_pages.setdefault((r.get("query") or "").strip().lower(), []).append(r)
    used_q = {q for _, q in used}
    ranked: dict[str, float] = {}           # best position of every query on either engine
    for q in sd.queries + sd.bing_queries:
        pos = _num(q.get("position"))
        if pos > 0:
            ranked[q["query"]] = min(ranked.get(q["query"], 99.0), pos)

    groups: dict[str, dict] = {}
    homeless: dict[str, dict] = {}
    rows = [dict(q, source="gsc") for q in sd.queries] + [dict(b, page="", source="bing") for b in sd.bing_queries]
    for q in rows:
        text, imp, pos = q["query"], _num(q["impressions"]), _num(q["position"])
        words = len(text.split())
        if text in skip_q or words < 3 or not (QUESTIONISH.search(text) or words >= LONG_QUERY) or 0 < pos <= 3:
            continue
        if q["source"] == "bing":
            if text in used_q:            # Search Console already has this query handled on a page: count it once
                continue
            key = text.strip().lower()
            hit = _ranked_page(bing_pages.get(key, [])) or _ranked_page(gsc_pages.get(key, []))
            if hit:
                q["page"] = hit["page"]
        if q.get("page") and (norm_url(q["page"]), text) in used:
            continue
        row = (audit_rows.get(norm_url(q["page"])) or {"url": q["page"]}) if q.get("page") else None
        if not (row and (_covers(row, text, pos) or norm_url(q["page"]) not in audit_rows)):
            row = best_owned_page(audit_rows, text)
        if row is None:
            h = homeless.setdefault(text, {"query": text, "impressions": 0.0, "position": pos or 99})
            h["impressions"] += imp
            h["position"] = min(h["position"], pos or 99)
            continue
        g = groups.setdefault(norm_url(row["url"]), {"page": row["url"], "queries": {}})
        cur = g["queries"].setdefault(text, {"impressions": 0.0, "position": pos or 99})
        cur["impressions"] += imp
        cur["position"] = min(cur["position"], pos or 99)
    grouped = {t for g in groups.values() for t in g["queries"]}
    out = []
    for g in groups.values():
        qs = sorted(g["queries"].items(), key=lambda kv: -kv[1]["impressions"])
        total = sum(v["impressions"] for _, v in qs)
        if total < 40:
            continue
        names = [k for k, _ in qs][:12]
        gain = round(sum(question_gain(v["position"], v["impressions"]) for _, v in qs), 1)
        out.append({"type": "questions", "page": g["page"], "query": names[0], "queries": names, "clicks": 0, "impressions": total,
                    "position": round(sum(v["position"] * v["impressions"] for _, v in qs) / max(total, 1), 1),
                    "action": f"add a specific answer for these {len(names)} question{'s' if len(names) != 1 else ''} to "
                              f"{urlsplit(g['page']).path or g['page']}, inside the sections that cover them: {_quoted(names)}",
                    "impact": gain or None})        # a gain the data cannot support is left unvalued, never "+0"
    for h in homeless.values():
        if h["query"] in grouped or ranked.get(h["query"], 99.0) <= 20 or not QUESTIONISH.search(h["query"]):
            continue
        if h["impressions"] >= 40:
            out.append({"type": "gap", "page": "", "query": h["query"], "clicks": 0, "impressions": h["impressions"], "position": h["position"],
                        "action": f'decide: a new page for "{h["query"]}" only if you have first-hand material for it (no page on the '
                                  "site covers this topic)",
                        "impact": round(h["impressions"] * expected_ctr(10), 1)})
    return out


def worth_a_video(q: dict) -> bool:
    """A video costs the owner hours: only for a query with real demand (VIDEO_MIN_IMPRESSIONS+ impressions in 28
    days) that the page already shows for (top VIDEO_MAX_POSITION)."""
    pos = _num(q.get("position"))
    return _num(q.get("impressions")) >= VIDEO_MIN_IMPRESSIONS and 0 < pos <= VIDEO_MAX_POSITION


def videos(sd, audit_rows: dict, skip_q: set, floor: bool = False, limit: int | None = MAX_VIDEOS) -> list[dict]:
    """Up to 3 visual queries (a task you show, not every "how to") with impressions, one per page: a short video
    embedded on the page. Unvalued: the data cannot say what a video earns. `floor` keeps only queries worth a video
    (worth_a_video); run() always sets it, so no owner is asked to record a video for a handful of impressions.
    `limit` None lists every candidate (run() reports them all as current findings)."""
    best: dict[str, dict] = {}
    for q in sorted(sd.queries, key=lambda r: -_num(r["impressions"])):
        if q["query"] in skip_q or not _num(q["impressions"]) or not VISUAL.search(q["query"]) or not q.get("page"):
            continue
        if floor and not worth_a_video(q):
            continue
        best.setdefault(norm_url(q["page"]), q)
    out = []
    for q in list(best.values())[:limit]:
        page = (audit_rows.get(norm_url(q["page"])) or {}).get("url") or q["page"]
        out.append({"type": "video", "page": page, "query": q["query"], "clicks": q["clicks"], "impressions": q["impressions"],
                    "position": q["position"], "action": f'record a short video answering "{q["query"]}" and embed it on '
                                                         f"{urlsplit(page).path or page}", "impact": None, "why": VIDEO_WHY})
    return out


def find(site: Site, sd, audit_rows: dict, snapshots: dict | None = None, covered: set | None = None,
         covered_queries: set | None = None, video_floor: bool = False) -> list[dict]:
    """covered: (page, query) pairs search-console-seo already reports; covered_queries: queries it reports for
    every page (split queries), so no striking or gap item contradicts a consolidation. video_floor: see videos()."""
    items = []
    seen = set(covered or ())
    skip_q = set(covered_queries or ())
    striking = set()
    for q in sorted(sd.queries, key=lambda r: -r["impressions"]):
        pos, imp, clicks = q["position"], q["impressions"], q["clicks"]
        key = (norm_url(q["page"]), q["query"])
        if key in seen or q["query"] in skip_q:
            continue
        seen.add(key)
        if 4 <= pos <= 15 and imp >= 30:
            striking.add(key)
            gain = imp * (expected_ctr(3) - expected_ctr(pos))
            items.append({"type": "striking", "page": q["page"], "query": q["query"], "clicks": clicks, "impressions": imp, "position": pos,
                          "action": f'answer "{q["query"]}" directly in the section that covers it (its first one or two sentences)',
                          "impact": round(gain, 1)})
    items += questions(sd, audit_rows, set(covered or ()) | striking, skip_q)
    items += videos(sd, audit_rows, skip_q, floor=video_floor)
    # decay against an older snapshot
    for url, old_clicks in (snapshots or {}).items():
        now = sd.pages.get(url, {}).get("clicks", 0)
        if old_clicks >= 10 and now <= 0.6 * old_clicks:
            row = audit_rows.get(url, {})
            items.append({"type": "decay", "page": row.get("url") or "https://" + url, "query": row.get("question", ""), "clicks": now,
                          "impressions": sd.pages.get(url, {}).get("impressions", 0), "position": sd.pages.get(url, {}).get("position", 0),
                          "action": f"refresh: clicks {int(old_clicks)} → {int(now)}; check the facts and add what only you can "
                                    "say (a date change alone is not an update)",
                          "impact": round(old_clicks - now, 1)})
    items.sort(key=lambda i: -(i["impact"] or 0))
    return items


def title_template(audit_rows: dict) -> dict | None:
    """When most over-long titles share one suffix (" | Brand"), one template setting fixes them all."""
    long_titles = [r["title"] for r in audit_rows.values() if any(i["code"] == "title_length" for i in r.get("issues", [])) and r.get("title")]
    if len(long_titles) < 10:
        return None
    suffixes = Counter(t[t.rfind(sep):] for t in long_titles for sep in (" | ", " - ", " – ", " — ") if t.rfind(sep) > 20)
    if not suffixes:
        return None
    suffix, n = suffixes.most_common(1)[0]
    if n < 0.6 * len(long_titles):
        return None
    return {"action": f'drop "{suffix.strip()}" from the SEO title template (fixes {n} titles over 65 characters at once)',
            "evidence": f"{n} of {len(long_titles)} long titles end with \"{suffix.strip()}\"", "suffix": suffix.strip()}


def _snapshot(site: Site, sd, day) -> dict:
    """Keep weekly click snapshots; return the newest one at least 21 days old."""
    folder = store.data("search", site.domain, "snapshots")
    if sd.pages:
        store.write_json(folder / f"{day}.json", {k: v["clicks"] for k, v in sd.pages.items()}, indent=None)
    old = sorted(p for p in folder.glob("*.json") if p.stem <= str(day - timedelta(days=21))) if folder.exists() else []
    return store.read_json(old[-1], {}) if old else {}


def action_text(it: dict) -> str:
    """The text an item's action carries: what run() passes to add_action, so current_keys lists the same keys."""
    if it["type"] in ("striking", "decay"):
        return f"{it['action']} on {urlsplit(it['page']).path if it['page'] else 'a new page'}"
    return it["action"]


def item_key(it: dict) -> str:
    """A finding's stable action key (C6): its type and what it is about, never its numbers, so "fixes 435 titles"
    and "fixes 432 titles" stay one action: the title suffix (template), the page (questions, decay), the query (gap,
    video), the page and the query (striking)."""
    page = norm_url(it.get("page") or "")
    ident = {"template": it.get("suffix", ""), "questions": page, "decay": page,
             "striking": f"{page} {it.get('query', '')}"}.get(it["type"], it.get("query", ""))
    return f"seo {it['type']} {store._key(str(ident or ''))}"


def _names(it: dict, row: dict) -> bool:
    """Whether an action raised before item_key names this finding: its quoted title suffix or query (and, for a
    striking item, its page), or its page (questions, decay)."""
    text, link = str(row.get("action", "")), norm_url(str(row.get("link") or ""))
    if it["type"] == "template":
        return bool(it.get("suffix")) and f'"{it["suffix"]}"' in text
    if it["type"] in ("questions", "decay"):
        return bool(it.get("page")) and link == norm_url(it["page"])
    quoted = bool(it.get("query")) and f'"{it["query"]}"' in text
    return quoted and (it["type"] != "striking" or link == norm_url(it.get("page") or ""))


def adopt_legacy(domain: str, findings: list[dict], day) -> int:
    """Open seo actions raised before item_key carry their text as key, numbers included ("fixes 435 titles", "these
    4 questions"), so a finding whose numbers moved would look new and its action gone. Each current finding gives
    its stable key to the open legacy action that names it (_names): the one worded as today, else the newest. Other
    open copies of the same finding are closed as "same finding as #N". Returns how many rows changed."""
    rows = store.actions()
    mine = [r for r in rows if r.get("site") == domain and r.get("status") != "done" and str(r.get("source", "")).startswith("seo:")]
    keyed = {(r["source"], r.get("key")): r for r in mine}
    legacy = [r for r in mine if not str(r.get("key") or "").startswith("seo ")]
    changed = 0
    for it in findings:
        src, k = f"seo:{it['type']}", item_key(it)
        cands = [r for r in legacy if r["source"] == src and _names(it, r)]
        if not cands:
            continue
        keep = keyed.get((src, k))
        if keep is None:
            worded = store._key(action_text(it))
            keep = ([r for r in cands if r.get("key") == worded] or sorted(cands, key=lambda r: r["id"]))[-1]
            keep["key"] = k
            keyed[(src, k)] = keep
        for r in cands:
            legacy.remove(r)
            if r is not keep:
                r["status"], r["done"] = "done", str(day)
                r["evidence"] = (r.get("evidence", "") + f" · done: same finding as #{keep['id']}").strip(" ·")
        changed += len(cands)
    if changed:
        store.save_actions(rows)
    return changed


def current_keys(findings: list[dict], evaluated: set[str]) -> dict:
    """The keys of every finding of each evaluated type, by action source (C6): held new-page candidates and capped
    videos included. A type left out of `evaluated` is not judged, so its open actions stay."""
    out = {f"seo:{t}": [] for t in sorted(evaluated)}
    for it in findings:
        if f"seo:{it['type']}" in out:
            out[f"seo:{it['type']}"].extend(store.action_keys(action_text(it), item_key(it)))
    return out


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    sd = load_search(site.domain)
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    if not sd.queries and not sd.bing_queries:
        store.log_run("opportunities", site.domain, "no search data (run `aeo pull`)", day)
        return {"items": 0}
    gsc = store.read_json(store.data("gsc", f"{site.domain}.json"), {}) or {}
    covered = {(norm_url(i.get("page", "")), i.get("query", "")) for i in gsc.get("items", [])}
    split = {i.get("query", "") for i in gsc.get("items", []) if i.get("type") == "cannibalization"}
    snaps = _snapshot(site, sd, day)
    current_only = gsc.get("mode", "current-only") == "current-only"
    items = find(site, sd, audit_rows, snaps if current_only else {}, covered, split, video_floor=True)
    found = list(items) + videos(sd, audit_rows, split, floor=True, limit=None)   # every finding, before gate and cap
    prev = store.read_json(store.data("opportunities", f"{site.domain}.json"), {}) or {}
    items, held, window_open = gate_new_pages(items, prev, day)
    raised = [i for i in items if i["type"] not in ("template", "video")][:3]      # these become actions and Do next
    # the 30-day window starts only when a candidate actually reaches the owner, not when one was merely listed
    offered = window_open and any(i["type"] == "gap" for i in raised)
    last_new = str(day) if offered else prev.get("last_new_page", "")
    template = title_template(audit_rows)
    tmpl = None
    if template:
        tmpl = {"type": "template", "page": "", "query": "", "suffix": template["suffix"], "clicks": 0, "impressions": 0,
                "position": 0, "action": template["action"], "impact": None}   # sitewide: no click estimate the data supports
        found.append(tmpl)
    adopt_legacy(site.domain, found, day)
    if tmpl:
        store.add_action(site.domain, template["action"], "seo:template", "Eng", evidence=f"{template['evidence']}; unvalued", when=day,
                         key=item_key(tmpl))
        items.append(tmpl)
    store.write_json(store.data("opportunities", f"{site.domain}.json"), {"updated": str(day), "items": items[:300], "last_new_page": last_new,
                                                                         "new_pages_held": held})
    for it in raised:
        owner = ctx.owner if it["type"] == "gap" else "agent"           # a new page is the owner's call
        store.add_action(site.domain, action_text(it), f"seo:{it['type']}", owner, link=it["page"],
                         evidence=f"{int(it['impressions'])} impressions, position {it['position']:.1f}", impact=it["impact"] or 0.0,
                         when=day, key=item_key(it))
    vids = [i for i in items if i["type"] == "video"]
    if vids:
        store.add_action(site.domain, vids[0]["action"], "seo:video", ctx.owner, link=vids[0]["page"],
                         evidence=f"{int(vids[0]['impressions'])} impressions; unvalued; {UTILITY_DOC}", when=day, key=item_key(vids[0]))
    evaluated = {"questions", "gap"} | ({"striking", "video"} if sd.queries else set()) \
        | ({"decay"} if current_only and snaps else set()) | ({"template"} if audit_rows else set())
    counts = {t: sum(1 for i in items if i["type"] == t) for t in ("striking", "questions", "gap", "video", "decay")}
    lines = ["*Do next*"]
    for n, it in enumerate([i for i in items if i["type"] != "video"][:3], 1):
        if it["type"] == "template":
            lines.append(f"{n}. Eng: {it['action']} · sitewide · unvalued")
        else:
            who = ctx.owner if it["type"] == "gap" else "agent"
            value = f"+{it['impact']:.0f} clicks/28d est., low confidence" if it["impact"] else "unvalued"
            lines.append(f"{n}. {who}: {it['action']} · {it['page'] or 'new page'} · {value}")
    if vids:
        lines.append(f"{len(lines)}. {ctx.owner}: {vids[0]['action']} · unvalued · Google ranks videos on utility like any result: {UTILITY_DOC}")
    lines.append(f"*SEO opportunities — {store.fmt_short(day)}* · {counts['striking']} striking-distance · {counts['questions']} pages with "
                 f"unanswered questions · {counts['gap']} new-page candidate (1 per {NEW_PAGE_EVERY_DAYS} days; {held} held) · "
                 f"{counts['video']} video ideas · {counts['decay']} decaying")
    lines.append("*Why*")
    room = POST_LINES - len(lines) - 1          # the Details link is the last line and must fit under the cap
    for it in [i for i in items if i["type"] != "video"][3:3 + max(0, min(5, room))]:
        lines.append(f"• {it['type']} · \"{it['query']}\" · pos {it['position']:.1f} · {int(it['impressions'])} impr.")
    lines.append(f"Details → {ctx.link(f'data/opportunities/{site.domain}.json')}")
    return {"items": len(items), "counts": counts, "current_keys": current_keys(found, evaluated),
            "post": publish(ctx, "opportunities", site, lines)}


def gate_new_pages(items: list[dict], prev: dict, day) -> tuple[list[dict], int, bool]:
    """Keep at most one new-page candidate per site per NEW_PAGE_EVERY_DAYS (the one with the most demand); inside
    the window only the one already offered stays listed, the others are held. Returns (items, held, open): `open` is
    true when the window is open and a candidate is kept; run() starts a new window only if that candidate is raised."""
    prev = prev or {}
    gaps = [i for i in items if i["type"] == "gap"]
    last = str(prev.get("last_new_page") or "")
    if not last or last <= str(day - timedelta(days=NEW_PAGE_EVERY_DAYS)):
        keep, offered = gaps[:1], bool(gaps)
    else:
        before = {p.get("query") for p in prev.get("items") or [] if p.get("type") == "gap"}
        keep, offered = [g for g in gaps if g["query"] in before][:1], False
    return [i for i in items if i["type"] != "gap" or i in keep], len(gaps) - len(keep), offered
