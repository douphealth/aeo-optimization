"""SEO traffic opportunities from Search Console and Bing (weekly): the fastest ways to more clicks.

  striking   queries ranking 4-15 with real impressions: answer them directly in the section that covers them
  questions  question and long (6+ word) queries a page already gets impressions for: add a specific answer for
             them to that page, grouped per page (one page answers many related questions)
  gap        a question no page on the site covers: a new page, only if the owner has first-hand material for it;
             owner-gated and at most 1 per site per 30 days (Google treats pages made per query variation as scaled
             content abuse: https://developers.google.com/search/docs/fundamentals/ai-optimization-guide)
  video      up to 3 how-to / visual queries with impressions: record a short video and embed it on the page (unvalued)
  decay      pages whose clicks fell 40%+ against a snapshot three or more weeks old: refresh
             (only while search-console-seo has no prior window; its declining pages replace it after)

CTR rewrites, page-1 pushes, cannibalization and declining pages come from search-console-seo (gsc.py),
which runs first; queries it already covers are skipped here so no fix is counted twice.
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
MAX_VIDEOS = 3
VISUAL = re.compile(r"\b(how to|how do (i|you)|step by step|diy|install|set ?up|assemble|repot|propagat\w*|prun\w*|"
                    r"repair|clean|replace|identify|tutorial|demo|what does .+ look like|looks? like|pictures?|photos?|"
                    r"before and after)\b", re.I)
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


def questions(sd, audit_rows: dict, used: set, skip_q: set) -> list[dict]:
    """Question and long queries, mapped to the page that already gets them (Search Console page x query) and grouped
    per page: one item per page. A question no page covers is a new-page candidate ("gap"), one item per query."""
    groups: dict[str, dict] = {}
    homeless: dict[str, dict] = {}
    for q in sd.queries + [dict(b, page="") for b in sd.bing_queries]:
        text, imp, pos = q["query"], float(q["impressions"] or 0), float(q["position"] or 0)
        words = len(text.split())
        if text in skip_q or words < 3 or not (QUESTIONISH.search(text) or words >= LONG_QUERY) or 0 < pos <= 3:
            continue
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
    out = []
    for g in groups.values():
        qs = sorted(g["queries"].items(), key=lambda kv: -kv[1]["impressions"])
        total = sum(v["impressions"] for _, v in qs)
        if total < 40:
            continue
        names = [k for k, _ in qs][:12]
        out.append({"type": "questions", "page": g["page"], "query": names[0], "queries": names, "clicks": 0, "impressions": total,
                    "position": round(sum(v["position"] * v["impressions"] for _, v in qs) / max(total, 1), 1),
                    "action": f"add a specific answer for these {len(names)} question{'s' if len(names) != 1 else ''} to "
                              f"{urlsplit(g['page']).path or g['page']}, inside the sections that cover them: {_quoted(names)}",
                    "impact": round(sum(v["impressions"] * max(0.0, expected_ctr(10) - expected_ctr(v["position"])) for _, v in qs), 1)})
    for h in homeless.values():
        if h["impressions"] >= 40:
            out.append({"type": "gap", "page": "", "query": h["query"], "clicks": 0, "impressions": h["impressions"], "position": h["position"],
                        "action": f'decide: a new page for "{h["query"]}" only if you have first-hand material for it (no page on the '
                                  "site covers this topic)",
                        "impact": round(h["impressions"] * expected_ctr(10), 1)})
    return out


def videos(sd, audit_rows: dict, skip_q: set) -> list[dict]:
    """Up to 3 how-to / visual queries with impressions, one per page: a short video embedded on the page. Unvalued:
    the data cannot say what a video earns."""
    best: dict[str, dict] = {}
    for q in sorted(sd.queries, key=lambda r: -float(r["impressions"] or 0)):
        if q["query"] in skip_q or not float(q["impressions"] or 0) or not VISUAL.search(q["query"]) or not q.get("page"):
            continue
        best.setdefault(norm_url(q["page"]), q)
    out = []
    for q in list(best.values())[:MAX_VIDEOS]:
        page = (audit_rows.get(norm_url(q["page"])) or {}).get("url") or q["page"]
        out.append({"type": "video", "page": page, "query": q["query"], "clicks": q["clicks"], "impressions": q["impressions"],
                    "position": q["position"], "action": f'record a short video answering "{q["query"]}" and embed it on '
                                                         f"{urlsplit(page).path or page}", "impact": None, "why": VIDEO_WHY})
    return out


def find(site: Site, sd, audit_rows: dict, snapshots: dict | None = None, covered: set | None = None,
         covered_queries: set | None = None) -> list[dict]:
    """covered: (page, query) pairs search-console-seo already reports; covered_queries: queries it reports for
    every page (split queries), so no striking or gap item contradicts a consolidation."""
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
    items += videos(sd, audit_rows, skip_q)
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
            "evidence": f"{n} of {len(long_titles)} long titles end with \"{suffix.strip()}\""}


def _snapshot(site: Site, sd, day) -> dict:
    """Keep weekly click snapshots; return the newest one at least 21 days old."""
    folder = store.data("search", site.domain, "snapshots")
    if sd.pages:
        store.write_json(folder / f"{day}.json", {k: v["clicks"] for k, v in sd.pages.items()}, indent=None)
    old = sorted(p for p in folder.glob("*.json") if p.stem <= str(day - timedelta(days=21))) if folder.exists() else []
    return store.read_json(old[-1], {}) if old else {}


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
    items = find(site, sd, audit_rows, snaps if gsc.get("mode", "current-only") == "current-only" else {}, covered, split)
    prev = store.read_json(store.data("opportunities", f"{site.domain}.json"), {}) or {}
    items, held, offered = gate_new_pages(items, prev, day)
    last_new = str(day) if offered else prev.get("last_new_page", "")
    template = title_template(audit_rows)
    if template:
        store.add_action(site.domain, template["action"], "seo:template", "Eng", evidence=template["evidence"], impact=60.0, when=day)
        items.append({"type": "template", "page": "", "query": "", "clicks": 0, "impressions": 0, "position": 0,
                      "action": template["action"], "impact": 60.0})
    store.write_json(store.data("opportunities", f"{site.domain}.json"), {"updated": str(day), "items": items[:300], "last_new_page": last_new,
                                                                         "new_pages_held": held})
    for it in [i for i in items if i["type"] not in ("template", "video")][:3]:
        where = urlsplit(it["page"]).path if it["page"] else "a new page"
        owner = ctx.owner if it["type"] == "gap" else "agent"           # a new page is the owner's call
        store.add_action(site.domain, it["action"] if it["type"] in ("gap", "questions") else f"{it['action']} on {where}", f"seo:{it['type']}", owner,
                         link=it["page"], evidence=f"{int(it['impressions'])} impressions, position {it['position']:.1f}", impact=it["impact"] or 0.0, when=day)
    vids = [i for i in items if i["type"] == "video"]
    if vids:
        store.add_action(site.domain, vids[0]["action"], "seo:video", ctx.owner, link=vids[0]["page"],
                         evidence=f"{int(vids[0]['impressions'])} impressions; unvalued; {UTILITY_DOC}", when=day)
    counts = {t: sum(1 for i in items if i["type"] == t) for t in ("striking", "questions", "gap", "video", "decay")}
    lines = ["*Do next*"]
    for n, it in enumerate([i for i in items if i["type"] != "video"][:3], 1):
        if it["type"] == "template":
            lines.append(f"{n}. Eng: {it['action']} · sitewide")
        else:
            who = ctx.owner if it["type"] == "gap" else "agent"
            lines.append(f"{n}. {who}: {it['action']} · {it['page'] or 'new page'} · +{it['impact']:.0f} clicks/28d est., low confidence")
    if vids:
        lines.append(f"{len(lines)}. {ctx.owner}: {vids[0]['action']} · unvalued · Google ranks videos on utility like any result: {UTILITY_DOC}")
    lines.append(f"*SEO opportunities — {store.fmt_short(day)}* · {counts['striking']} striking-distance · {counts['questions']} pages with "
                 f"unanswered questions · {counts['gap']} new-page candidate (1 per {NEW_PAGE_EVERY_DAYS} days; {held} held) · "
                 f"{counts['video']} video ideas · {counts['decay']} decaying")
    lines.append("*Why*")
    for it in [i for i in items if i["type"] != "video"][3:8]:
        lines.append(f"• {it['type']} · \"{it['query']}\" · pos {it['position']:.1f} · {int(it['impressions'])} impr.")
    lines.append(f"Details → {ctx.link(f'data/opportunities/{site.domain}.json')}")
    return {"items": len(items), "counts": counts, "post": publish(ctx, "opportunities", site, lines)}


def gate_new_pages(items: list[dict], prev: dict, day) -> tuple[list[dict], int, bool]:
    """Keep at most one new-page candidate per site per NEW_PAGE_EVERY_DAYS (the one with the most demand); inside
    the window only the one already offered stays listed, the others are held. Returns (items, held, newly offered)."""
    prev = prev or {}
    gaps = [i for i in items if i["type"] == "gap"]
    last = str(prev.get("last_new_page") or "")
    if not last or last <= str(day - timedelta(days=NEW_PAGE_EVERY_DAYS)):
        keep, offered = gaps[:1], bool(gaps)
    else:
        before = {p.get("query") for p in prev.get("items") or [] if p.get("type") == "gap"}
        keep, offered = [g for g in gaps if g["query"] in before][:1], False
    return [i for i in items if i["type"] != "gap" or i in keep], len(gaps) - len(keep), offered
