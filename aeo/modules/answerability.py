"""Skill: Docs Answerability Pass (monthly, first Tuesday) — applied to every content page.

Reviews 20 pages: the 8 most cited by AI engines in 90 days, 6 that should answer panel questions
and were never cited, and 6 not reviewed before. Scores whether the first 150 words answer the
question a reader types, and drafts a replacement answer-first intro grounded only in the page's own
text. Drafts feed the `answer_box` fixer.

No FAQPage-markup advice: Google stopped showing FAQ rich results on 2026-05-07
(https://developers.google.com/search/updates), and its AI features need no special schema
(https://developers.google.com/search/docs/fundamentals/ai-optimization-guide). Answer-first writing stays.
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
    "type": "object", "additionalProperties": False, "required": ["intro"],
    "properties": {"intro": {"type": "string"}},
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
                                   f"Page text:\n{main_text[:9000]}\n\nWrite an answer-first intro of 2-4 sentences (40-70 words) that answers the "
                                   "question in its first sentence.", DRAFT_SCHEMA, max_tokens=3000, tier="standard")
    if not out:
        return None
    from ..llm import drafted_by
    if drafted_by(ctx.drafter):
        out["drafted_by"] = drafted_by(ctx.drafter)
    if not numbers_grounded(out.get("intro", ""), main_text):
        out["intro_rejected"] = out.pop("intro", "")
    return out


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    pages = {k: r for k, r in audit_rows.items() if r.get("kind") in ("article", "page") and r.get("status") == 200}
    retire_wrong(ctx, site)
    if not pages:
        store.log_run("answerability", site.domain, "no audited pages yet", day)
        return {"pages": 0}
    # fresh answers only: a copy reused from another call is not a citation
    answers = [a for a in load_answers(site.domain, day - timedelta(days=90), day, fresh_only=True) if not a.get("error")]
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
    panel_for: dict[str, str] = {}      # norm url -> the panel question it is the best page for
    for q in reg.get("questions", []):
        row = best_owned_page(pages, q["text"])
        if row:
            panel_for.setdefault(norm_url(row["url"]), q["text"])
        if len([p for p in pick if p[1] == "panel, never cited"]) >= 6:
            continue
        if row and norm_url(row["url"]) not in cited and norm_url(row["url"]) not in {p[0] for p in pick}:
            pick.append((norm_url(row["url"]), "panel, never cited"))
    for k, r in sorted(pages.items(), key=lambda kv: -(kv[1].get("demand") or 0)):
        if len(pick) >= 20:
            break
        if k not in reviewed and k not in {p[0] for p in pick}:
            pick.append((k, "not reviewed"))

    from .geo import _page_queries        # geo imports this module: read its question rule at run time
    from ..searchdata import load as load_search
    sd = load_search(site.domain)
    queries = _page_queries(sd, site)
    measured = bool(answers)              # no fresh tracked answer in 90 days: citations are not measured, not 0
    panel_q = panel_for
    results = []
    for k, why in pick:
        row = pages[k]
        f = fetch_as(row["url"], "Googlebot")
        p = parse(row["url"], f.text, f.status, f.headers) if f.status == 200 and f.is_html else None
        question, source = real_question(k, row, queries, panel_q.get(k))
        shown = question or row.get("question") or row.get("h1") or row.get("title") or ""
        intro = p.intro if p else row.get("intro", "")
        verdict = partly(intro, shown) if shown else "unknown"
        competitor = ""
        if not cited.get(k) and measured:
            rival = Counter(host_of(c["url"]) for a in answers if set(key_terms(a["question"])) & set(key_terms(shown))
                            for c in a.get("citations", []) if not site.owns(c["url"]))
            competitor = rival.most_common(1)[0][0] if rival else ""
        actionable = verdict not in ("yes", "unknown") and row.get("kind") == "article" and bool(question)
        draft = draft_for(ctx, site, row["url"], question, p.main_text if p else intro) if actionable and ctx.drafter.available else None
        prio = (2 if why == "panel, never cited" else 0) + (2 if verdict == "no" else 1 if verdict == "partly" else 0) + (1 if measured and not cited.get(k) else 0)
        results.append({"url": row["url"], "question": shown, "question_source": source if question else "title",
                        "answers": verdict, "cited_90d": cited.get(k, 0) if measured else None,
                        "cited_for": sorted(cited_q.get(k, []))[:3], "schema": "/".join(t for t in (row.get("types") or []) if t in ("Article", "BlogPosting", "HowTo")) or "none",
                        "brand_named": any(b.lower() in intro.lower() for b in site.brand_names), "has_steps_or_table": bool(row.get("lists") or row.get("tables")),
                        "competitor_cited": competitor, "why": why, "priority": prio, "draft": draft, "actionable": actionable,
                        "demand": query_demand(sd, k, question, source) if actionable else None,
                        "lead60": " ".join(intro.split()[:60]), "why_not": answers_first(intro, shown)[1] if shown else "no question"})
    results.sort(key=lambda r: -r["priority"])
    month = f"{day:%B %Y}"
    cited_cell = (lambda r: str(r["cited_90d"])) if measured else (lambda r: "not measured")
    md = [f"# {site.brand_names[0]} answerability — {month}", "", "| URL | question | answers directly? | cited 90d? | schema | fix priority |", "|---|---|---|---|---|---|"]
    md += [f"| {r['url']} | {r['question']} | {r['answers']} | {cited_cell(r)} | {r['schema']} | {r['priority']} |" for r in results]
    for r in results:
        if r["draft"]:
            md += ["", f"## {r['url']}", f"Question: {r['question']}", "", f"**Answer-first intro:** {r['draft'].get('intro') or '(rejected: unsupported numbers)'}", ""]
        elif r["actionable"]:
            md += ["", f"## {r['url']}", *brief(r)]
    store.set_section(site.domain, f"Answerability {day:%Y-%m}", "\n".join(md))
    state["reviewed"] = sorted(reviewed | {norm_url(r["url"]) for r in results})
    state.setdefault("drafts", {}).update({norm_url(r["url"]): {"date": str(day), "question": r["question"], **(r["draft"] or {})}
                                           for r in results if r["draft"] and r["draft"].get("intro")})
    state["last_pass"] = str(day)
    store.write_json(store.data("answerability", f"{site.domain}.json"), state)

    doc = ctx.link(f"data/sections/{site.domain}/answerability-{day:%Y-%m}.md")
    todo = sorted([r for r in results if r["actionable"]], key=lambda r: (-(r["demand"] or {}).get("impressions", 0), -r["priority"]))
    for r in todo[:ACTIONS_PER_PASS]:
        raise_action(ctx, site, r, day)
    lines = ["Do next" if todo else "Do next: nothing; every reviewed article with a measured question answers it first."]
    for i, r in enumerate(todo[:2], 1):
        lines.append(f'{i}. {ctx.owner if not (r["draft"] or {}).get("intro") else "agent"}: {action_text(r)} — '
                     f'{(r["demand"] or {}).get("basis", "")} — brief → {doc}')
    lines.append(f"Answerability — {day:%B} · {len(results)} pages · {sum(r['answers'] == 'yes' for r in results)} answer directly · "
                 + (f"{sum(1 for r in results if r['cited_90d'])} cited by engines" if measured else "cited: not measured"))
    lines.append("Why")
    lines += [f"• {r['url']} · {r['question']} · {r['answers']} · " + (f"cited {r['cited_90d']}" if measured else "cited: not measured")
              for r in results[:5]]
    lines.append(f"Details → {doc}")
    return {"pages": len(results), "actions": min(len(todo), ACTIONS_PER_PASS), "post": publish(ctx, "answerability", site, lines)}


ACTIONS_PER_PASS = 5
RETIRED = "retired-v4.json"      # sites whose pre-v4 docs-pass actions were reviewed once (retire_wrong)
OPERATOR = re.compile(r"\b(site|inurl|intitle|intext|related|cache|filetype):", re.I)
ACTION_RE = re.compile(r'^replace the intro on (\S+) with the drafted answer to "(.*)"$', re.S)


def real_question(k: str, row: dict, queries: dict, panel: str | None = None) -> tuple[str, str]:
    """(the question a reader is measured asking, "query" | "panel"), or ("", "") when there is none: the page's top
    non-brand search query (geo.page_question's rule, never a search operator), else the panel question matched to it.
    A title or H1 is no measured question."""
    from .geo import page_question
    q, source = page_question(k, row, queries)
    if source == "query" and q and not OPERATOR.search(q):
        return q, "query"
    if panel and not OPERATOR.search(panel):
        return panel, "panel"
    return "", ""


def query_demand(sd, k: str, question: str, source: str) -> dict:
    """GSC demand behind the action: the query's own impressions and impression-weighted position on the page, or for a
    panel question the page's impressions and position. {"impressions", "position", "basis"}."""
    rows = [q for q in sd.queries if norm_url(str(q.get("page") or "")) == k
            and " ".join(str(q.get("query") or "").lower().split()) == question] if source == "query" else []
    if rows:
        imp = sum(float(q["impressions"]) for q in rows)
        pos = sum(float(q["position"]) * float(q["impressions"]) for q in rows) / imp if imp else None
        basis = f'GSC 28d: {imp:,.0f} impr at pos {pos:.1f} for "{question}"' if pos else f"GSC 28d: {imp:,.0f} impr"
    else:
        pg = sd.pages.get(k) or {}
        imp, pos = float(pg.get("impressions") or 0), (float(pg.get("position") or 0) or None)
        basis = (f"GSC 28d: {imp:,.0f} impr at pos {pos:.1f} on the page" if pos else
                 "GSC 28d: no impressions recorded for the page")
    return {"impressions": round(imp), "position": round(pos, 1) if pos else None, "basis": basis}


def action_text(r: dict) -> str:
    if (r["draft"] or {}).get("intro"):
        return f'replace the intro on {r["url"]} with the drafted answer to "{r["question"]}"'
    return f'add a 40-60 word answer to "{r["question"]}" in the first paragraph of {r["url"]}'


def brief(r: dict) -> list[str]:
    """The deterministic brief written when there is no draft: the question, its demand, the opening as it is now, and
    the change. Nothing in it is generated."""
    return [f"Question ({'top search query' if r['question_source'] == 'query' else 'panel question'}): {r['question']}",
            f"Demand: {(r['demand'] or {}).get('basis', 'unknown')}",
            f"Answers directly: {r['answers']} ({r['why_not']})",
            f'First 60 words now: "{r["lead60"]}"',
            "Change: add a 40-60 word answer in the first paragraph, from what the page already says or what you know first-hand; "
            "fact-check it before it publishes."]


def raise_action(ctx: Ctx, site: Site, r: dict, day) -> None:
    d = r["demand"] or {}
    drafted = bool((r["draft"] or {}).get("intro"))
    store.add_action(site.domain, action_text(r), "docs pass", "agent" if drafted else ctx.owner, link=r["url"],
                     evidence=f'{d.get("basis", "")}; answers directly: {r["answers"]} ({r["why_not"]}); '
                              f'first 60 words: "{r["lead60"][:400]}"',
                     impact=round((d.get("impressions") or 0) / 40, 2), when=day, key=f"docs pass {norm_url(r['url'])}")


def retire_wrong(ctx: Ctx, site: Site) -> int:
    """Once per site: close the open docs-pass actions raised before these rules that are wrong, with the reason:
    "page already answers directly" (the pass's own table, else the stored lead, rates it yes), "pseudo-question" (a
    search operator, a title or H1 instead of a measured question), or "no draft exists" (they asked to paste a draft
    no key ever wrote; the next pass raises a brief where one is due). Returns how many closed."""
    done_path = store.data("answerability", RETIRED)          # its own file: the per-site state stays the pass's
    done = store.read_json(done_path, {}) or {}
    if site.domain in done:
        return 0
    state = store.read_json(store.data("answerability", f"{site.domain}.json"), {}) or {}
    from .geo import _page_queries
    from ..searchdata import load as load_search
    audit_rows = {k: r for k, r in (store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}).items() if isinstance(r, dict)}
    queries = _page_queries(load_search(site.domain), site)
    table = {}
    for name in sorted(n for n in _section_names(site.domain) if n.startswith("Answerability ")):
        for line in store.get_section(site.domain, name).splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 3 and cells[0].startswith("http"):
                table[norm_url(cells[0])] = cells[2]
    drafts = state.get("drafts") if isinstance(state.get("drafts"), dict) else {}
    closed = 0
    rows = store.actions()
    day = str(ctx.day)
    for r in rows:
        if (r.get("site") != site.domain or r.get("source") != "docs pass" or r.get("status") == "done"
                or str(r.get("key") or "").startswith("docs pass ")):      # raised under these rules: never retired
            continue
        m = ACTION_RE.match(str(r.get("action") or ""))
        if not m:
            continue
        url, question = m.group(1), m.group(2)
        k = norm_url(url)
        row = audit_rows.get(k) or {}
        q, _ = real_question(k, row, queries) if row else ("", "")
        if table.get(k) == "yes" or (row.get("intro") and question and partly(str(row["intro"]), question) == "yes"):
            why = "page already answers directly"
        elif OPERATOR.search(question) or question != q:
            why = "pseudo-question (not the page's measured search question)"
        elif not (drafts.get(k) or {}).get("intro"):
            why = "no draft exists to paste; the monthly pass raises a brief instead"
        else:
            continue
        r["status"], r["done"] = "done", day
        r["evidence"] = (str(r.get("evidence") or "") + f" · closed {day}: {why}").strip(" ·")
        closed += 1
    if closed:
        store.save_actions(rows)
    done[site.domain] = {"day": day, "closed": closed}
    store.write_json(done_path, done)
    return closed


def _section_names(domain: str) -> list[str]:
    folder = store.data("sections", domain)
    names = []
    for p in sorted(folder.glob("answerability-*.md")) if folder.exists() else []:
        names.append("Answerability " + p.stem.removeprefix("answerability-"))
    return names
