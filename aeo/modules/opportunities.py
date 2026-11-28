"""SEO traffic opportunities from Search Console and Bing (weekly): the fastest ways to more clicks.

  striking   queries ranking 4-15 with real impressions: answer them directly on the page
  ctr        page-1 results with far fewer clicks than their position earns: rewrite title/meta
  gap        question queries with demand and no page that targets them: publish an answer page
  decay      pages whose clicks fell 40%+ against a snapshot three or more weeks old: refresh

Titles and descriptions for the top CTR items are drafted by Claude when a key is set.
"""
from __future__ import annotations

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


def expected_ctr(position: float) -> float:
    if position <= 0:
        return 0.0
    return CTR.get(max(1, round(position)), 0.01 if position <= 20 else 0.003)


def find(site: Site, sd, audit_rows: dict, snapshots: dict | None = None) -> list[dict]:
    items = []
    seen = set()
    for q in sorted(sd.queries, key=lambda r: -r["impressions"]):
        pos, imp, clicks = q["position"], q["impressions"], q["clicks"]
        key = (norm_url(q["page"]), q["query"])
        if key in seen:
            continue
        seen.add(key)
        if 4 <= pos <= 15 and imp >= 30:
            gain = imp * (expected_ctr(3) - expected_ctr(pos))
            items.append({"type": "striking", "page": q["page"], "query": q["query"], "clicks": clicks, "impressions": imp, "position": pos,
                          "action": f'answer "{q["query"]}" in its own H2 with a 40-60 word direct answer, and use the query in the title',
                          "impact": round(gain, 1)})
        elif pos <= 5 and imp >= 50:
            ctr, exp = clicks / imp, expected_ctr(pos)
            if ctr < 0.5 * exp:
                items.append({"type": "ctr", "page": q["page"], "query": q["query"], "clicks": clicks, "impressions": imp, "position": pos,
                              "ctr": round(ctr, 4), "expected_ctr": exp,
                              "action": f'rewrite the title and meta description to answer "{q["query"]}" (CTR {ctr:.1%} vs {exp:.0%} expected)',
                              "impact": round(imp * (exp - ctr), 1)})
    # gaps: question queries with demand whose ranking page does not target them
    by_query: dict[str, dict] = {}
    for q in sd.queries + [dict(b, page="") for b in sd.bing_queries]:
        a = by_query.setdefault(q["query"], {"query": q["query"], "impressions": 0.0, "position": q["position"], "page": q.get("page", "")})
        a["impressions"] += q["impressions"]
        a["position"] = min(a["position"] or 99, q["position"] or 99)
    for q in by_query.values():
        if q["impressions"] < 40 or not QUESTIONISH.search(q["query"]) or len(q["query"].split()) < 3:
            continue
        page = audit_rows.get(norm_url(q["page"])) if q["page"] else best_owned_page(audit_rows, q["query"])
        terms = set(key_terms(q["query"]))
        title_terms = set(key_terms((page or {}).get("title", "") + " " + (page or {}).get("h1", "")))
        if page is None or (q["position"] > 20 and len(terms & title_terms) / max(len(terms), 1) < 0.5):
            items.append({"type": "gap", "page": (page or {}).get("url", ""), "query": q["query"], "clicks": 0, "impressions": q["impressions"],
                          "position": q["position"], "action": f'publish an answer page for "{q["query"]}" (answer-first intro, table, FAQ)',
                          "impact": round(q["impressions"] * expected_ctr(5), 1)})
    # decay against an older snapshot
    for url, old_clicks in (snapshots or {}).items():
        now = sd.pages.get(url, {}).get("clicks", 0)
        if old_clicks >= 10 and now <= 0.6 * old_clicks:
            row = audit_rows.get(url, {})
            items.append({"type": "decay", "page": row.get("url") or "https://" + url, "query": row.get("question", ""), "clicks": now,
                          "impressions": sd.pages.get(url, {}).get("impressions", 0), "position": sd.pages.get(url, {}).get("position", 0),
                          "action": f"refresh: clicks {int(old_clicks)} → {int(now)}; update facts, dates and the answer-first intro",
                          "impact": round(old_clicks - now, 1)})
    items.sort(key=lambda i: -i["impact"])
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
    items = find(site, sd, audit_rows, _snapshot(site, sd, day))
    # draft titles/descriptions for the top CTR items
    drafted = 0
    for it in [i for i in items if i["type"] == "ctr"][:6]:
        row = audit_rows.get(norm_url(it["page"]), {})
        out = ctx.drafter.json(
            "You write search titles and meta descriptions for a content website. Be factual and specific; no clickbait, no superlatives you cannot support, no dates unless given.",
            f"Query people search: {it['query']}\nCurrent title: {row.get('title', '')}\nCurrent meta description: {row.get('meta_description', '')}\n"
            f"Page intro: {row.get('intro', '')[:600]}\n\nWrite a title (max 60 characters, query terms early) and a meta description (120-155 characters) that directly answers the query.",
            {"type": "object", "properties": {"title": {"type": "string"}, "meta_description": {"type": "string"}},
             "required": ["title", "meta_description"], "additionalProperties": False}, max_tokens=2000)
        if out:
            it["draft"] = out
            drafted += 1
    template = title_template(audit_rows)
    if template:
        store.add_action(site.domain, template["action"], "seo:template", "Eng", evidence=template["evidence"], impact=60.0, when=day)
        items.append({"type": "template", "page": "", "query": "", "clicks": 0, "impressions": 0, "position": 0,
                      "action": template["action"], "impact": 60.0})
    store.write_json(store.data("opportunities", f"{site.domain}.json"), {"updated": str(day), "items": items[:300]})
    for it in [i for i in items if i["type"] != "template"][:3]:
        where = urlsplit(it["page"]).path if it["page"] else "a new page"
        store.add_action(site.domain, f"{it['action']} on {where}", f"seo:{it['type']}", "agent",
                         link=it["page"], evidence=f"{int(it['impressions'])} impressions, position {it['position']:.1f}", impact=it["impact"], when=day)
    counts = {t: sum(1 for i in items if i["type"] == t) for t in ("striking", "ctr", "gap", "decay")}
    lines = ["*Do next*"]
    for n, it in enumerate(items[:3], 1):
        if it["type"] == "template":
            lines.append(f"{n}. Eng: {it['action']} · sitewide")
        else:
            lines.append(f"{n}. agent: {it['action']} · {it['page'] or 'new page'} · +{it['impact']:.0f} clicks/28d est.")
    lines.append(f"*SEO opportunities — {store.fmt_short(day)}* · {counts['striking']} striking-distance · {counts['ctr']} low-CTR · {counts['gap']} gaps · {counts['decay']} decaying")
    lines.append("*Why*")
    for it in items[3:8]:
        lines.append(f"• {it['type']} · \"{it['query']}\" · pos {it['position']:.1f} · {int(it['impressions'])} impr.")
    lines.append(f"Details → {ctx.link(f'data/opportunities/{site.domain}.json')}")
    return {"items": len(items), "counts": counts, "drafted": drafted, "post": publish(ctx, "opportunities", site, lines)}
