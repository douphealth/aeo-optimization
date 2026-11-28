"""Skill: Docs Answerability Pass (monthly, first Tuesday) — applied to every content page.

Reviews 20 pages: the 8 most cited by AI engines in 90 days, 6 that should answer panel questions
and were never cited, and 6 not reviewed before. Scores whether the first 150 words answer the
question a reader types, and drafts a replacement answer-first intro and FAQ pairs grounded only
in the page's own text. Drafts feed the `answer_box` and `faq_schema` fixers.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import timedelta

from .. import store
from ..compare import best_owned_page
from ..config import Site, host_of, norm_url
from ..http import fetch_as
from ..page import parse
from ..score import answers_first, key_terms
from . import Ctx, publish
from .answers import load_answers
from .panel import ensure

DRAFT_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["intro", "faq"],
    "properties": {
        "intro": {"type": "string"},
        "faq": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["q", "a"],
                                           "properties": {"q": {"type": "string"}, "a": {"type": "string"}}}},
    },
}
SYSTEM = ("You rewrite the opening of web pages so answer engines can quote them. Use ONLY facts stated in the page text "
          "provided; never add numbers, products, prices or claims that are not in it. Plain, specific, no marketing adjectives, "
          "no 'In this article'. Write in the page's language.")


def partly(intro: str, question: str) -> str:
    ok, _ = answers_first(intro, question)
    if ok:
        return "yes"
    terms = key_terms(question)
    head = intro.lower()
    return "partly" if terms and sum(1 for t in terms if t in head) / len(terms) >= 0.3 else "no"


def numbers_grounded(text: str, source: str) -> bool:
    """Every number in a draft must appear in the page text (hallucination guard)."""
    return all(n in source for n in re.findall(r"\d+(?:[.,]\d+)?", text))


def draft_for(ctx: Ctx, site: Site, url: str, question: str, main_text: str) -> dict | None:
    out = ctx.drafter.json(SYSTEM, f"Page: {url}\nQuestion readers type: {question}\nBrand (write exactly): {site.brand_names[0]}\n\n"
                                   f"Page text:\n{main_text[:9000]}\n\nWrite: (1) an answer-first intro of 2-4 sentences (40-70 words) that answers the "
                                   "question in its first sentence; (2) 3 FAQ pairs (follow-up questions a reader would ask, 30-60 word answers) "
                                   "answered from the page text.", DRAFT_SCHEMA, max_tokens=3000)
    if not out:
        return None
    out["faq"] = [x for x in out.get("faq", []) if numbers_grounded(x["a"], main_text)][:3]
    if not numbers_grounded(out.get("intro", ""), main_text):
        out["intro_rejected"] = out.pop("intro", "")
    return out


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    pages = {k: r for k, r in audit_rows.items() if r.get("kind") in ("article", "page") and r.get("status") == 200}
    if not pages:
        store.log_run("answerability", site.domain, "no audited pages yet", day)
        return {"pages": 0}
    answers = [a for a in load_answers(site.domain, day - timedelta(days=90), day) if not a.get("error")]
    cited = Counter(norm_url(c["url"]) for a in answers for c in a.get("citations", []) if site.owns(c["url"]))
    cited_q: dict[str, set] = {}
    for a in answers:
        for c in a.get("citations", []):
            if site.owns(c["url"]):
                cited_q.setdefault(norm_url(c["url"]), set()).add(a["question"])
    state = store.read_json(store.data("answerability", f"{site.domain}.json"), {}) or {}
    reviewed = set(state.get("reviewed", []))

    pick: list[tuple[str, str]] = []   # (norm url, why)
    for k, _ in cited.most_common():
        if k in pages and len([p for p in pick if p[1] == "most cited"]) < 8:
            pick.append((k, "most cited"))
    reg = ensure(site, ctx.cfg.questions_per_site, day)
    for q in reg.get("questions", []):
        if len([p for p in pick if p[1] == "panel, never cited"]) >= 6:
            break
        row = best_owned_page(pages, q["text"])
        if row and norm_url(row["url"]) not in cited and norm_url(row["url"]) not in {p[0] for p in pick}:
            pick.append((norm_url(row["url"]), "panel, never cited"))
    for k, r in sorted(pages.items(), key=lambda kv: -(kv[1].get("demand") or 0)):
        if len(pick) >= 20:
            break
        if k not in reviewed and k not in {p[0] for p in pick}:
            pick.append((k, "not reviewed"))

    results = []
    for k, why in pick:
        row = pages[k]
        f = fetch_as(row["url"], "Googlebot")
        p = parse(row["url"], f.text, f.status, f.headers) if f.status == 200 and f.is_html else None
        question = row.get("question") or row.get("h1") or row.get("title")
        intro = p.intro if p else row.get("intro", "")
        verdict = partly(intro, question)
        competitor = ""
        if not cited.get(k):
            rival = Counter(host_of(c["url"]) for a in answers if set(key_terms(a["question"])) & set(key_terms(question))
                            for c in a.get("citations", []) if not site.owns(c["url"]))
            competitor = rival.most_common(1)[0][0] if rival else ""
        draft = draft_for(ctx, site, row["url"], question, p.main_text if p else intro) if verdict != "yes" or not row.get("faq") else None
        has_faq_schema = "FAQPage" in (row.get("types") or [])
        prio = (2 if why == "panel, never cited" else 0) + (2 if verdict == "no" else 1 if verdict == "partly" else 0) + (1 if not cited.get(k) else 0) + (1 if not has_faq_schema else 0)
        results.append({"url": row["url"], "question": question, "answers": verdict, "cited_90d": cited.get(k, 0),
                        "cited_for": sorted(cited_q.get(k, []))[:3], "schema": "/".join(t for t in (row.get("types") or []) if t in ("Article", "BlogPosting", "FAQPage", "HowTo")) or "none",
                        "brand_named": any(b.lower() in intro.lower() for b in site.brand_names), "has_steps_or_table": bool(row.get("lists") or row.get("tables")),
                        "competitor_cited": competitor, "why": why, "priority": prio, "draft": draft})
    results.sort(key=lambda r: -r["priority"])
    month = f"{day:%B %Y}"
    md = [f"# {site.brand_names[0]} answerability — {month}", "", "| URL | question | answers directly? | cited 90d? | schema | fix priority |", "|---|---|---|---|---|---|"]
    md += [f"| {r['url']} | {r['question']} | {r['answers']} | {r['cited_90d']} | {r['schema']} | {r['priority']} |" for r in results]
    for r in results:
        if r["draft"]:
            md += ["", f"## {r['url']}", f"Question: {r['question']}", "", f"**Answer-first intro:** {r['draft'].get('intro') or '(rejected: unsupported numbers)'}", ""]
            md += [f"- **{x['q']}** {x['a']}" for x in r["draft"].get("faq", [])]
    store.set_section(site.domain, f"Answerability {day:%Y-%m}", "\n".join(md))
    state["reviewed"] = sorted(reviewed | {norm_url(r["url"]) for r in results})
    state.setdefault("drafts", {}).update({norm_url(r["url"]): {"date": str(day), "question": r["question"], **(r["draft"] or {})} for r in results if r["draft"]})
    state["last_pass"] = str(day)
    store.write_json(store.data("answerability", f"{site.domain}.json"), state)

    doc = ctx.link(f"data/sections/{site.domain}/answerability-{day:%Y-%m}.md")
    for r in results[:5]:
        store.add_action(site.domain, f"replace the intro on {r['url']} with the drafted answer to \"{r['question']}\"", "docs pass", "unassigned",
                         link=r["url"], impact=20 + 5 * r["priority"], when=day)
    lines = ["Do next"]
    for i, r in enumerate([r for r in results if r["answers"] != "yes"][:2], 1):
        lines.append(f'{i}. agent: replace the intro on {r["url"]} with the drafted answer to "{r["question"]}" — '
                     f'{"never cited; " + r["competitor_cited"] + " is" if r["competitor_cited"] else "cited " + str(r["cited_90d"]) + "x"} — draft → {doc}')
    faq_fix = next((r for r in results if r["draft"] and r["draft"].get("faq") and "FAQPage" not in r["schema"]), None)
    if faq_fix:
        lines.append(f"{len(lines)}. Eng: add FAQPage schema ({len(faq_fix['draft']['faq'])} pairs drafted) to {faq_fix['url']} — draft → {doc}")
    lines.append(f"Answerability — {day:%B} · {len(results)} pages · {sum(r['answers'] == 'yes' for r in results)} answer directly · "
                 f"{sum(1 for r in results if r['cited_90d'])} cited by engines")
    lines.append("Why")
    lines += [f"• {r['url']} · {r['question']} · {r['answers']} · cited {r['cited_90d']}" for r in results[:5]]
    lines.append(f"Details → {doc}")
    return {"pages": len(results), "post": publish(ctx, "answerability", site, lines)}
