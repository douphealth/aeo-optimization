"""Skill: AEO Comparison & Alternatives Page Monitor (weekly, Wednesday).

Which products, brands or sites do AI engines name next to (or instead of) us, and do we have the
comparison / alternatives / review pages engines cite for them? Ranks the gaps and drafts two
answer-first outlines. Named entities come from Claude (when a key is set) plus configured
competitors and the publishers engines cite.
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


def extract_entities(ctx: Ctx, site: Site, answers: list[dict]) -> list[str]:
    """Products/brands/vendors named in the answers (Claude), else configured competitors."""
    names = [c for c in site.competitors if "." not in c]
    texts = [a["text"][:1500] for a in answers if a.get("text")][:40]
    if texts:
        out = ctx.drafter.json(
            "You extract named products, brands, tools and vendors from AI search answers. Return only names that appear verbatim. Exclude generic nouns, people and the publisher site itself.",
            f"Site being measured: {site.name} ({site.domain}). Answers:\n\n" + "\n---\n".join(texts),
            {"type": "object", "properties": {"entities": {"type": "array", "items": {"type": "string"}}},
             "required": ["entities"], "additionalProperties": False}, max_tokens=3000)
        if out:
            names += [e.strip() for e in out.get("entities", []) if 2 < len(e.strip()) < 60]
    return list(dict.fromkeys(names))[:60]


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    answers = [a for a in load_answers(site.domain, day - timedelta(days=7), day) if not a.get("error") and a.get("monitor") in ("category", "buyer", "")]
    answers30 = [a for a in load_answers(site.domain, day - timedelta(days=30), day) if not a.get("error")]
    if not answers:
        store.log_run("comparison", site.domain, "no answers in the last 7 days", day)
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

    gaps = [s for s in ranked if s["status"] != "HAS PAGE + CITED"][:2]
    outlines = []
    for s in gaps:
        o = ctx.drafter.json(
            "You outline answer-first comparison pages for a content website. Factual, no marketing adjectives. Use the brand name exactly as given.",
            f"Site: {site.name} ({site.domain}), topics: {', '.join(site.topics)}.\nEntity AI engines keep naming: {s['name']} "
            f"(named {s['named']}x this week; our site absent in {s['absent']}).\nQuestions where it appears: {s['questions']}\n"
            f"Sources engines cite for it: {s['sources']}\nOur existing page: {s['page'] or 'none'}\n\n"
            "Outline the page that should earn the citation.",
            {"type": "object", "additionalProperties": False,
             "required": ["url", "title", "questions", "intro", "table_columns", "faq", "sources", "tracker_questions"],
             "properties": {"url": {"type": "string"}, "title": {"type": "string"}, "questions": {"type": "array", "items": {"type": "string"}},
                            "intro": {"type": "string"}, "table_columns": {"type": "array", "items": {"type": "string"}},
                            "faq": {"type": "array", "items": {"type": "string"}}, "sources": {"type": "array", "items": {"type": "string"}},
                            "tracker_questions": {"type": "array", "items": {"type": "string"}}}}, max_tokens=4000)
        if not o:
            slug = re.sub(r"[^a-z0-9]+", "-", s["name"].lower()).strip("-")
            o = {"url": f"https://{site.domain}/{slug}-alternatives/", "title": f"{s['name']} alternatives and comparison",
                 "questions": s["questions"][:3], "intro": "(write a 2-sentence factual answer to the first question)",
                 "table_columns": ["Option", "Best for", "Price", "Key difference"], "faq": [f"Is {s['name']} worth it?"],
                 "sources": s["sources"], "tracker_questions": s["questions"][:3]}
        outlines.append((s, o))

    md = ["## Outlines"]
    for s, o in outlines:
        md += [f"### {o['title']}", f"- Proposed URL: {o['url']}", f"- Answer first: {'; '.join(o['questions'][:4])}",
               f"- Intro: {o['intro']}", f"- Table columns: {' | '.join(o['table_columns'])}", f"- FAQ (FAQPage): {'; '.join(o['faq'][:6])}",
               f"- Cite: {', '.join(o['sources'][:5])}", f"- Should start citing it: {'; '.join(o['tracker_questions'][:4])}", ""]
    md += ["## Gap table", "| entity | named (per engine) | we named | page | cited 7d/30d | status |", "|---|---|---|---|---|---|"]
    md += [f"| {s['name']} | {s['named']} ({', '.join(f'{k} {v}' for k, v in s['per_engine'].items())}) | {s['we_named']} | {s['page'] or '—'} | "
           f"{s['cited7']}/{s['cited30']} | {s['status']}{' · stale' if s['stale'] else ''} |" for s in ranked]
    hist = [f"- {day}: {len(stats)} entities named · {sum(1 for s in ranked if s['status'] == 'NO PAGE')} with no page · "
            f"{len(never_cited)}/{len(comparison_pages)} comparison pages uncited in 30 days"]
    old_hist = [l for l in store.get_section(site.domain, "Comparison gaps").split("## History")[-1].splitlines() if l.startswith("- ")] \
        if "## History" in store.get_section(site.domain, "Comparison gaps") else []
    store.set_section(site.domain, "Comparison gaps", "\n".join(md + ["", "## History"] + hist + old_hist[:100]))
    store.write_json(store.data("comparison", f"{site.domain}.json"), {"updated": str(day), "competitors": ranked,
                                                                        "outlines": [o for _, o in outlines]})

    lines = ["Do next"]
    for i, (s, o) in enumerate(outlines, 1):
        verb = "build" if s["status"] == "NO PAGE" else "fix"
        target = f'"{o["title"]}"' if verb == "build" else s["page"]
        lines.append(f"{i}. agent/{ctx.owner}: {verb} {target} — {s['name']} named {s['named']}× this week, we were absent in {s['absent']} — outline → {ctx.master_link(site, 'Comparison gaps')}")
        store.add_action(site.domain, f"{verb} {target} (comparison: {s['name']})", "comparison monitor", "unassigned",
                         link=s["page"], evidence=f"named {s['named']}x, absent {s['absent']}", impact=10 + 5 * s["weight"], when=day)
    if never_cited and len(lines) < 4:
        r = never_cited[0]
        lines.append(f"{len(lines)}. Eng/agent: fix {r['url']} — never cited in 30 days; add an answer-first intro, comparison table and FAQ")
    lines.append(f"Comparison pages — {store.fmt_short(day)} · {len(stats)} named · {sum(1 for s in ranked if s['status'] == 'NO PAGE')} with no page · {len(never_cited)} pages never cited")
    lines.append("Why")
    for s in ranked[:5]:
        lines.append(f"• {s['name']} · named ({', '.join(f'{k} {v}' for k, v in s['per_engine'].items())}) · we named {s['we_named']} · "
                     f"{'page' if s['page'] else 'no page'} · cited {s['cited7']}/{s['cited30']}")
    lines.append(f"Details → {ctx.master_link(site, 'Comparison gaps')}")
    return {"competitors": len(stats), "no_page": sum(1 for s in ranked if s["status"] == "NO PAGE"), "post": publish(ctx, "comparison", site, lines)}
