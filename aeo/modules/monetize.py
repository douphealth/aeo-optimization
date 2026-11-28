"""Monetization audit (weekly): where measured demand meets pages that earn nothing.

Generic across affiliate networks and display ads. Amazon-specific link work (tracking IDs,
product boxes) belongs to the portfolio's Amazon engine; this module finds the pages, not the products.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import timedelta
from urllib.parse import urlsplit

from .. import store
from ..config import Site, norm_url
from . import Ctx, publish
from .answers import load_answers

COMMERCIAL = re.compile(r"\b(best|top \d+|review|reviews|alternatives?|buy|deals?|cheap|price|cost|worth it|recommend(ed)?)\b", re.I)


def find(site: Site, audit_rows: dict, ai_cited: Counter) -> tuple[list[dict], dict]:
    items = []
    pages = [r for r in audit_rows.values() if r.get("status") == 200 and r.get("kind") in ("article", "page", "home")]
    monetized = [r for r in pages if r.get("affiliate_links") or r.get("ads") or r.get("email_capture")]
    for r in pages:
        demand = r.get("demand", 0) or 0
        k = norm_url(r["url"])
        commercial = bool(COMMERCIAL.search((r.get("title") or "") + " " + (r.get("question") or "")))
        earns = bool(r.get("affiliate_links") or r.get("ads"))
        if commercial and not r.get("affiliate_links") and r.get("kind") == "article":
            items.append({"url": r["url"], "issue": "commercial intent, no affiliate links",
                          "action": "add 2-3 recommended products (with rel=\"sponsored\" links) near the answer", "impact": round(3 + demand, 1)})
        elif demand >= 5 and not earns and not r.get("email_capture"):
            items.append({"url": r["url"], "issue": f"demand {demand:.0f}, earns nothing",
                          "action": "add a relevant affiliate recommendation, display ads or an email opt-in", "impact": round(demand, 1)})
        if r.get("affiliate_unsponsored"):
            items.append({"url": r["url"], "issue": f"{r['affiliate_unsponsored']} affiliate links without rel=sponsored",
                          "action": 'add rel="sponsored nofollow" to affiliate links', "impact": 2.0})
        if r.get("affiliate_links") and not r.get("disclosure"):
            items.append({"url": r["url"], "issue": "affiliate links, no disclosure",
                          "action": "add an affiliate disclosure above the first link (FTC)", "impact": 4.0})
        if ai_cited.get(k) and not earns:
            items.append({"url": r["url"], "issue": f"cited by AI engines {ai_cited[k]}× and earns nothing",
                          "action": "add a clear next step for AI-referred readers (product pick, tool, opt-in)", "impact": round(2 + ai_cited[k], 1)})
    items.sort(key=lambda i: -i["impact"])
    summary = {"pages": len(pages), "monetized": len(monetized),
               "affiliate_pages": sum(1 for r in pages if r.get("affiliate_links")),
               "ad_pages": sum(1 for r in pages if r.get("ads")),
               "no_disclosure": sum(1 for r in pages if r.get("affiliate_links") and not r.get("disclosure"))}
    return items, summary


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    if not audit_rows:
        store.log_run("monetize", site.domain, "no page audit yet (run the crawler first)", day)
        return {"items": 0}
    cited = Counter()
    for a in load_answers(site.domain, day - timedelta(days=28), day):
        for c in a.get("citations", []):
            if site.owns(c["url"]):
                cited[norm_url(c["url"])] += 1
    items, summary = find(site, audit_rows, cited)
    store.write_json(store.data("monetize", f"{site.domain}.json"), {"updated": str(day), "summary": summary, "items": items[:300]})
    for it in items[:2]:
        store.add_action(site.domain, f"{it['action']} on {urlsplit(it['url']).path}", "monetization", ctx.owner, link=it["url"],
                         evidence=it["issue"], impact=5 + it["impact"], when=day)
    lines = ["*Do next*"] + [f"{n}. {ctx.owner}: {it['action']} · {it['url']} · {it['issue']}" for n, it in enumerate(items[:3], 1)]
    lines.append(f"*Monetization — {store.fmt_short(day)}* · {summary['monetized']}/{summary['pages']} pages earn · "
                 f"{summary['affiliate_pages']} with affiliate links · {summary['no_disclosure']} missing a disclosure")
    lines.append(f"Details → {ctx.link(f'data/monetize/{site.domain}.json')}")
    return {"items": len(items), "summary": summary, "post": publish(ctx, "monetize", site, lines)}
