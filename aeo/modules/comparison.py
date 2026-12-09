"""Skill: AEO Comparison & Alternatives Page Monitor (weekly, Wednesday).

Which products, brands or sites do AI engines name next to (or instead of) us, and do we have the
comparison / alternatives / review pages engines cite for them? Ranks the gaps. Named entities come from
Claude (when a key is set) plus configured competitors and the publishers engines cite.

Comparisons are evidence-led and rare. Google's review guidance asks for evidence of own use, measurements and
first-hand reasons (https://developers.google.com/search/docs/specialty/ecommerce/write-high-quality-reviews), and
Rankability reported (2026-11-29) that comparison pages without hands-on evidence lost in the November 2026 core
update. So by default this module never says "build <X> alternatives": it asks for evidence on the comparison pages
the site already has. An outline (with an evidence plan: what to test, measure and photograph, and where the other
product is better) is drafted only for an entity listed in the site's `comparisons_used` (products the owner has used
themselves), at most one per site per 30 days.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import timedelta
from urllib.parse import urlsplit

from .. import store
from ..compare import competitor_domains
from ..config import Site, host_of, norm_url
from . import Ctx, publish
from .answers import competitors_in, load_answers, named

COMPARE_SLUG = re.compile(r"(^|[/-])(vs|versus|alternatives?|compare|comparison|review|reviews)([/-]|$)", re.I)
OUTLINE_EVERY_DAYS = 30
OUTLINE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["url", "title", "questions", "intro", "table_columns", "evidence_plan", "sources", "tracker_questions"],
    "properties": {
        "url": {"type": "string"}, "title": {"type": "string"}, "questions": {"type": "array", "items": {"type": "string"}},
        "intro": {"type": "string"}, "table_columns": {"type": "array", "items": {"type": "string"}},
        "evidence_plan": {"type": "object", "additionalProperties": False,
                          "required": ["tested", "measured", "photographed", "competitor_better"],
                          "properties": {k: {"type": "array", "items": {"type": "string"}}
                                         for k in ("tested", "measured", "photographed", "competitor_better")}},
        "sources": {"type": "array", "items": {"type": "string"}}, "tracker_questions": {"type": "array", "items": {"type": "string"}}},
}


def used_by_owner(name: str, used: list[str]) -> bool:
    """True when the entity is one the owner lists as used (case and punctuation ignored, either way contained)."""
    k = re.sub(r"[^a-z0-9]+", "", name.lower().split(".")[0])
    return bool(k) and any((u := re.sub(r"[^a-z0-9]+", "", x.lower().split(".")[0])) and (u in k or k in u) for x in used)


def outline_allowed(state: dict, day) -> bool:
    last = str((state or {}).get("last_outline") or "")
    return not last or last <= str(day - timedelta(days=OUTLINE_EVERY_DAYS))


def fallback_outline(site: Site, s: dict) -> dict:
    slug = re.sub(r"[^a-z0-9]+", "-", s["name"].lower()).strip("-")
    return {"url": s["page"] or f"https://{site.domain}/{slug}-review/", "title": f"{s['name']}: what we found using it",
            "questions": s["questions"][:3], "intro": "(2 sentences: what you used it for, for how long, and the one result that decides it)",
            "table_columns": ["Option", "What you tested", "Your result", "Where it is better"],
            "evidence_plan": {"tested": [f"the tasks you used {s['name']} for, and for how long"],
                              "measured": ["one number you recorded yourself (time, cost you paid, result)"],
                              "photographed": ["your own screenshots or photos of it in use"],
                              "competitor_better": [f"where the alternative beats {s['name']}, said plainly"]},
            "sources": s["sources"], "tracker_questions": s["questions"][:3]}


def extract_entities(ctx: Ctx, site: Site, answers: list[dict]) -> list[str]:
    """Products/brands/vendors named in the answers (Claude), else configured competitors."""
    names = [c for c in site.competitors if "." not in c]
    texts = [a["text"][:1500] for a in answers if a.get("text")][:40]
    if texts:
        out = ctx.drafter.json(
            "You extract named products, brands, tools and vendors from AI search answers. Return only names that appear verbatim. Exclude generic nouns, people and the publisher site itself.",
            f"Site being measured: {site.name} ({site.domain}). Answers:\n\n" + "\n---\n".join(texts),
            {"type": "object", "properties": {"entities": {"type": "array", "items": {"type": "string"}}},
             "required": ["entities"], "additionalProperties": False}, max_tokens=3000, tier="cheap")
        if out:
            names += [e.strip() for e in out.get("entities", []) if 2 < len(e.strip()) < 60]
    return list(dict.fromkeys(names))[:60]


STALE_DAYS = 90


def keyless(ctx: Ctx, site: Site) -> dict:
    """The comparison data that needs no answer engine (owner decision: no AI provider): the site's comparison,
    alternatives and review pages from the audit (COMPARE_SLUG), each with its Search Console impressions and clicks
    as the audit stored them, its last modified date (stale after STALE_DAYS) and the configured competitors its title
    or address names. Written to data/comparison/<domain>.json (`pages`, mode "no_ai") and the master doc; no post,
    no action: who AI answers name is not measured, so nothing is ranked as a gap."""
    day = ctx.day
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    comps = [c for c in site.competitors if c]
    pages = []
    for r in audit_rows.values() if isinstance(audit_rows, dict) else []:
        if not isinstance(r, dict) or not r.get("url") or not COMPARE_SLUG.search(urlsplit(r["url"]).path):
            continue
        hay = f"{urlsplit(r['url']).path} {r.get('title') or ''}".lower()
        changed = str(r.get("modified") or r.get("published") or "")
        pages.append({"url": r["url"], "title": r.get("title") or "", "modified": changed[:10] or None,
                      "stale": bool(changed) and changed[:10] < str(day - timedelta(days=STALE_DAYS)),
                      "impressions": r.get("impressions"), "clicks": r.get("clicks"),
                      "competitors": [c for c in comps if c.lower().split(".")[0] in hay]})
    pages.sort(key=lambda p: (-float(p["impressions"] or 0), -float(p["clicks"] or 0), p["url"]))
    prev = store.read_json(store.data("comparison", f"{site.domain}.json"), {}) or {}
    stale = sum(1 for p in pages if p["stale"])
    store.write_json(store.data("comparison", f"{site.domain}.json"), {
        "updated": str(day), "mode": "no_ai", "competitors": [], "pages": pages[:50],
        "outlines": prev.get("outlines", []), "last_outline": prev.get("last_outline", ""),
        "comparisons_used": [str(u) for u in site.comparisons_used]})
    md = ["_AI answer tracking is not used (owner decision): which competitors AI answers name is not measured. "
          "Your comparison, alternatives and review pages:_", "", "| page | impressions | clicks | last changed | competitors named |",
          "|---|---|---|---|---|"]
    md += [f"| {p['url']} | {p['impressions'] if p['impressions'] is not None else '—'} | {p['clicks'] if p['clicks'] is not None else '—'} | "
           f"{p['modified'] or '—'}{' · stale' if p['stale'] else ''} | {', '.join(p['competitors']) or '—'} |" for p in pages[:30]]
    store.set_section(site.domain, "Comparison gaps", "\n".join(md))
    store.log_run("comparison", site.domain, f"AI answers not used (owner decision): {len(pages)} comparison pages listed, "
                  f"{stale} unchanged for {STALE_DAYS}+ days", day)
    return {"competitors": 0, "comparison_pages": len(pages), "stale": stale, "mode": "no_ai"}


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    if getattr(ctx.cfg, "ai_off", False):
        return keyless(ctx, site)
    if not ctx.cfg.live_engines:      # nothing measures which competitors engines name: log the run, post nothing
        store.log_run("comparison", site.domain, "no answer engines configured", day)
        return {"competitors": 0, "skipped": "no engines"}
    # fresh answers only: a copy reused from another call would count one answer twice
    answers = [a for a in load_answers(site.domain, day - timedelta(days=7), day, fresh_only=True)
               if not a.get("error") and a.get("monitor") in ("category", "buyer", "")]
    answers30 = [a for a in load_answers(site.domain, day - timedelta(days=30), day, fresh_only=True) if not a.get("error")]
    if not answers:
        store.log_run("comparison", site.domain, "no fresh answers in the last 7 days", day)
        return {"competitors": 0}
    for a in answers:
        a["named"] = named(a.get("text", ""), site)
    entities = extract_entities(ctx, site, answers) + competitor_domains(answers, site, top=8)
    entities = list(dict.fromkeys(entities))
    stats: dict[str, dict] = {}
    for e in entities:
        hit = [a for a in answers if competitors_in(a, [e])]
        if not hit:
            continue
        per_engine = Counter(a["engine"] for a in hit)
        absent = sum(1 for a in hit if not a["named"])
        sources = Counter(host_of(c["url"]) for a in hit for c in a.get("citations", []) if not site.owns(c["url"]))
        stats[e] = {"name": e, "named": len(hit), "per_engine": dict(per_engine), "absent": absent, "we_named": len(hit) - absent,
                    "questions": sorted({a["question"] for a in hit})[:5], "sources": [d for d, _ in sources.most_common(3)],
                    "weight": len(hit) + absent}
    ranked = sorted(stats.values(), key=lambda s: -s["weight"])[:10]

    # our comparison/review pages (from the audit; no refetch)
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    cited7 = Counter(norm_url(c["url"]) for a in answers for c in a.get("citations", []) if site.owns(c["url"]))
    cited30 = Counter(norm_url(c["url"]) for a in answers30 for c in a.get("citations", []) if site.owns(c["url"]))
    for s in ranked:
        key = s["name"].lower().split(".")[0]
        slug_key = re.sub(r"[^a-z0-9]+", "-", key).strip("-")
        pages = [r for r in audit_rows.values() if slug_key and (slug_key in urlsplit(r["url"]).path.lower() or key in (r.get("title") or "").lower())]
        pages.sort(key=lambda r: -(cited30.get(norm_url(r["url"]), 0)))
        page = pages[0] if pages else None
        s["page"] = page["url"] if page else ""
        s["cited7"] = cited7.get(norm_url(page["url"]), 0) if page else 0
        s["cited30"] = cited30.get(norm_url(page["url"]), 0) if page else 0
        s["status"] = "NO PAGE" if not page else ("HAS PAGE + CITED" if s["cited30"] else "HAS PAGE + NOT CITED")
        s["stale"] = bool(page and (page.get("modified") or page.get("published") or "9999") < str(day - timedelta(days=90)))
    comparison_pages = [r for r in audit_rows.values() if COMPARE_SLUG.search(urlsplit(r["url"]).path)]
    never_cited = [r for r in comparison_pages if not cited30.get(norm_url(r["url"]))]

    # outlines only for what the owner has used, at most one per site per 30 days; everything else: evidence on existing pages
    used = [str(u) for u in (getattr(site, "comparisons_used", None) or []) if str(u).strip()]
    prev = store.read_json(store.data("comparison", f"{site.domain}.json"), {}) or {}
    eligible = [s for s in ranked if s["status"] != "HAS PAGE + CITED" and used_by_owner(s["name"], used)]
    for s in ranked:
        s["used_by_owner"] = used_by_owner(s["name"], used)
    outlines = []
    for s in (eligible[:1] if outline_allowed(prev, day) else []):
        o = ctx.drafter.json(
            "You outline an evidence-led comparison or review page for a small content website whose owner has used the product "
            "themselves. Every claim on the page will come from the owner's own use: the evidence plan lists exactly what the owner "
            "must test, measure and photograph, and where the other option is better (say it plainly). Factual, no marketing "
            "adjectives, no FAQ markup, never rank the site's own brand first. Use the brand name exactly as given.",
            f"Site: {site.name} ({site.domain}), topics: {', '.join(site.topics)}.\nEntity AI engines keep naming: {s['name']} "
            f"(named {s['named']}x this week; our site absent in {s['absent']}).\nQuestions where it appears: {s['questions']}\n"
            f"Sources engines cite for it: {s['sources']}\nOur existing page: {s['page'] or 'none'} (improve it rather than add a page)\n\n"
            "Outline the page and its evidence plan.", OUTLINE_SCHEMA, max_tokens=4000, tier="standard") or fallback_outline(site, s)
        outlines.append((s, o))
    evidence_pages = [s for s in ranked if s["page"] and s["status"] != "HAS PAGE + CITED" and s not in eligible[:len(outlines)]]

    md = ["## Outlines", f"_Only for products listed in `comparisons_used` (used by you: {', '.join(used) or 'none listed'}); "
          f"at most 1 per {OUTLINE_EVERY_DAYS} days._"]
    for s, o in outlines:
        ep = o.get("evidence_plan") or {}
        md += [f"### {o['title']}", f"- {'Improve' if s['page'] else 'Proposed'} URL: {o['url']}", f"- Answer first: {'; '.join(o['questions'][:4])}",
               f"- Intro: {o['intro']}", f"- Table columns: {' | '.join(o['table_columns'])}",
               f"- Evidence plan: tested: {'; '.join(ep.get('tested', [])[:4]) or '—'} · measured: {'; '.join(ep.get('measured', [])[:4]) or '—'}"
               f" · photographed: {'; '.join(ep.get('photographed', [])[:4]) or '—'} · where the other option is better: "
               f"{'; '.join(ep.get('competitor_better', [])[:4]) or '—'}",
               f"- Cite: {', '.join(o['sources'][:5])}", f"- Should start citing it: {'; '.join(o['tracker_questions'][:4])}", ""]
    md += ["## Gap table", "| entity | named (per engine) | we named | page | cited 7d/30d | status |", "|---|---|---|---|---|---|"]
    md += [f"| {s['name']} | {s['named']} ({', '.join(f'{k} {v}' for k, v in s['per_engine'].items())}) | {s['we_named']} | {s['page'] or '—'} | "
           f"{s['cited7']}/{s['cited30']} | {s['status']}{' · stale' if s['stale'] else ''}{' · used by you' if s['used_by_owner'] else ''} |"
           for s in ranked]
    hist = [f"- {day}: {len(stats)} entities named · {sum(1 for s in ranked if s['status'] == 'NO PAGE')} with no page · "
            f"{len(never_cited)}/{len(comparison_pages)} comparison pages uncited in 30 days"]
    old_hist = [l for l in store.get_section(site.domain, "Comparison gaps").split("## History")[-1].splitlines() if l.startswith("- ")] \
        if "## History" in store.get_section(site.domain, "Comparison gaps") else []
    store.set_section(site.domain, "Comparison gaps", "\n".join(md + ["", "## History"] + hist + old_hist[:100]))
    store.write_json(store.data("comparison", f"{site.domain}.json"), {
        "updated": str(day), "competitors": ranked, "outlines": [o for _, o in outlines] or prev.get("outlines", []),
        "last_outline": str(day) if outlines else prev.get("last_outline", ""), "comparisons_used": used})

    lines = ["Do next"]
    for s, o in outlines:
        target = s["page"] or f'"{o["title"]}"'
        lines.append(f"{len(lines)}. {ctx.owner}: {'improve' if s['page'] else 'write'} {target} from your own use of {s['name']} — "
                     f"named {s['named']}× this week, we were absent in {s['absent']} — evidence plan → {ctx.master_link(site, 'Comparison gaps')}")
        store.add_action(site.domain, f"{'improve' if s['page'] else 'write'} {target} from your own use of {s['name']} (evidence plan in "
                         "Comparison gaps)", "comparison monitor", ctx.owner, link=s["page"],
                         evidence=f"named {s['named']}x, absent {s['absent']}; listed in comparisons_used", impact=10 + 5 * s["weight"], when=day)
    ask = "add what you tested, measured or photographed yourself, and where the other option is better"
    for s in evidence_pages[:max(0, 3 - len(outlines))]:
        lines.append(f"{len(lines)}. {ctx.owner}: on {s['page']}, {ask} — {s['name']} named {s['named']}×, page cited {s['cited30']}× in 30 days")
    if evidence_pages:
        s = evidence_pages[0]
        store.add_action(site.domain, f"on {s['page']}, {ask} (comparison: {s['name']})", "comparison monitor", ctx.owner, link=s["page"],
                         evidence=f"named {s['named']}x, absent {s['absent']}, page cited {s['cited30']}x in 30 days", impact=5 + 2 * s["weight"], when=day)
    if len(lines) < 3 and never_cited:
        r = next((r for r in never_cited if r["url"] not in {s["page"] for s in evidence_pages}), None)
        if r:
            lines.append(f"{len(lines)}. {ctx.owner}: on {r['url']}, {ask} — never cited in 30 days")
    if len(lines) == 1:
        lines.append("1. nothing to do: no uncited comparison page, and no product in comparisons_used")
    lines.append(f"Comparison pages — {store.fmt_short(day)} · {len(stats)} named · {sum(1 for s in ranked if s['status'] == 'NO PAGE')} with no page · {len(never_cited)} pages never cited")
    lines.append("Why")
    for s in ranked[:5]:
        lines.append(f"• {s['name']} · named ({', '.join(f'{k} {v}' for k, v in s['per_engine'].items())}) · we named {s['we_named']} · "
                     f"{'page' if s['page'] else 'no page'} · cited {s['cited7']}/{s['cited30']}")
    lines.append(f"Details → {ctx.master_link(site, 'Comparison gaps')}")
    return {"competitors": len(stats), "no_page": sum(1 for s in ranked if s["status"] == "NO PAGE"), "post": publish(ctx, "comparison", site, lines)}
