"""Internal links (weekly, Monday): send the site's own link equity to the pages that need it.

Targets, most valuable first:
  not indexed     pages Google has not crawled or indexed (see indexation.py). Links from indexed pages are
                  the strongest discovery and crawl-priority signal a site controls.
  page-1 pushes   queries at positions 8-20 (search-console-seo page-1 findings, striking distance)
  orphans         pages no other page links to in the crawl
Sources: indexed pages on the same topic (shared key terms across title, H1 and top query), strongest first
by Search Console clicks and impressions, that do not already link to the target.
Anchors: the target's top query, then its title and H1. The fixer (auto_fix: internal_links) only links a
phrase that already sits in a paragraph of the source, so it never writes new copy.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from urllib.parse import urlsplit

from .. import store
from ..config import Site, norm_url
from ..score import key_terms
from ..searchdata import load as load_search
from . import Ctx, publish
from .indexation import bucket, is_utility

MAX_TARGETS = 40
SOURCES_PER_TARGET = 4
MAX_PER_SOURCE = 3


def _clean_title(t: str) -> str:
    return re.split(r"\s*[:|]\s|\s[-–—]\s", t or "")[0].strip()


FUNCTION_WORDS = set("""a an the and or of to in on for with without by at from vs versus your our my their its is are
was be that which than as how what why when where who into about over under after before per via""".split())
# a title turns to a new part at these words, so the words before them can stand alone ("Snap Traps | for Mice");
# pairing words ("&", "and", "vs") join two subjects, so cutting there leaves half of the subject
BOUNDARY = {"for", "with", "in", "on", "-", "–", "—"}


def _fragment_ok(frag: str, next_word: str) -> bool:
    """A title prefix is a usable anchor only if it is a whole phrase: no punctuation inside, no dangling
    function word, and the title continues with a joiner, so the cut is a real phrase boundary."""
    words = frag.split()
    if re.search(r"[^\w\s'-]", frag) or words[-1].lower() in FUNCTION_WORDS or words[0].lower() in FUNCTION_WORDS - {"how", "what", "why"}:
        return False
    return next_word.lower() in BOUNDARY


def anchors_for(row: dict, top_query: str, brand_terms: list[str], distinctive=None) -> list[str]:
    """Anchor phrases for a target: its top query, H1 and title, then whole-phrase title prefixes that still
    name the subject (`distinctive` decides which words do; without it every key word counts)."""
    out = []
    brand = [b.lower() for b in brand_terms if b]
    for cand in (top_query, _clean_title(row.get("h1", "")), _clean_title(row.get("title", ""))):
        cand = " ".join((cand or "").split())
        words = cand.split()
        if not (2 <= len(words) <= 8) or re.match(r"^(site|inurl|intitle):", cand, re.I):
            continue
        if any(b in cand.lower() for b in brand):
            continue
        if cand.lower() not in (a.lower() for a in out):
            out.append(cand)
    # shorter fallbacks: the title's first 3-4 words exactly as they read, only when they form a whole phrase
    words = _clean_title(row.get("h1") or row.get("title", "")).split()
    for n in (4, 3, 2):
        if len(words) > n:
            frag = " ".join(words[:n])
            if (len(key_terms(frag)) >= 2 and _fragment_ok(frag, words[n]) and not any(b in frag.lower() for b in brand)
                    and (distinctive is None or any(distinctive(t) for t in key_terms(frag)))
                    and frag.lower() not in (a.lower() for a in out)):
                out.append(frag)
    return out[:5]


def plan(site: Site, audit_rows: dict, sd, index_state: dict, gsc_state: dict, opp_state: dict) -> dict:
    pages = {k: r for k, r in audit_rows.items() if r.get("status") == 200 and not is_utility(r.get("url", ""))}
    if not pages:
        return {}
    has_index = bool(sd.index)
    indexed = {k for k, r in sd.index.items() if bucket(r) == "indexed"}
    # noindex, 404, redirect: never a link target, unless today's crawl shows Google's verdict is outdated
    stale = {norm_url(p["url"]) for p in (index_state or {}).get("pages", []) if p.get("bucket") == "stale"}
    rejected = {k for k, r in sd.index.items() if bucket(r) == "technical" and k not in stale}
    names = sorted({n.lower() for n in [*site.brand_names, *site.brand_terms, site.domain] if n and n.strip()}, key=len, reverse=True)
    brand_re = re.compile("|".join(r"(?<![\w])" + re.escape(n) + r"(?![\w])" for n in names), re.I) if names else None

    def strength(k: str) -> float:
        g = sd.pages.get(k) or {}
        return 3 * g.get("clicks", 0) + g.get("impressions", 0) / 50 + (2 if k in indexed else 0)

    def terms(r: dict, q: str = "") -> set[str]:
        text = " ".join([r.get("title", ""), r.get("h1", ""), r.get("question", ""), q])
        return set(key_terms(brand_re.sub(" ", text) if brand_re else text))   # topic words, not the site's name

    # words on most of the site's pages ("plant", "care", "guide") say nothing about topic: weight by rarity
    page_terms = {k: terms(r) for k, r in pages.items()}
    df = Counter(t for ts in page_terms.values() for t in ts)
    n = max(len(pages), 1)
    idf = lambda t: math.log((n + 1) / (df.get(t, 0) + 1)) + 0.1
    distinctive = lambda t: df.get(t, 0) <= max(2, 0.15 * n)

    targets: dict[str, dict] = {}

    def add(k: str, reason: str, value: float) -> None:
        if k in pages and k not in targets and k not in rejected:
            targets[k] = {"reason": reason, "value": value}

    for p in (index_state or {}).get("pages", []):
        if p.get("bucket") in ("stale", "discovered", "unknown", "crawled") and (p.get("words") or 0) >= 400:
            add(norm_url(p["url"]), f"not indexed ({p['bucket']})", p.get("est_clicks", 1.0))
    for it in (gsc_state or {}).get("items", []):
        if it.get("type") in ("page1_opportunity", "rising_query") and it.get("page"):
            add(norm_url(it["page"]), f"{it['type'].replace('_', ' ')}: \"{it['query']}\"", it.get("est_clicks", 1.0))
    for it in (opp_state or {}).get("items", []):
        if it.get("type") == "striking" and it.get("page"):
            add(norm_url(it["page"]), f"striking distance: \"{it['query']}\" at {it.get('position', 0):.0f}", it.get("impact", 1.0))
    for k, r in pages.items():
        if r.get("inlinks") == 0 and r.get("kind") == "article":
            add(k, "orphan: no internal links", 1.0)

    ranked = sorted(targets.items(), key=lambda kv: -kv[1]["value"])[:MAX_TARGETS]
    used = Counter()
    out = []
    for k, t in ranked:
        row = pages[k]
        q = sd.top_query(row["url"])
        tt = terms(row, q)
        if len(tt) < 2:
            continue
        cands = []
        t_weight = sum(idf(x) for x in tt)
        # the target's subject (title head and top query), so pages that only share aspects like "soil" don't match
        subject = {x for x in set(key_terms(_clean_title(row.get("h1") or row.get("title", "")))) | set(key_terms(q)) if distinctive(x)} & tt
        s_weight = sum(idf(x) for x in subject)
        for sk, sr in pages.items():
            if sk == k or k in set(sr.get("links") or []) or used[sk] >= MAX_PER_SOURCE:
                continue
            if not urlsplit(sr["url"]).path.strip("/"):   # the homepage is not a WordPress post the fixer can edit
                continue
            if has_index and sk not in indexed:
                continue
            shared = tt & page_terms[sk]
            hit = shared & subject
            if not hit or sum(idf(x) for x in hit) < 0.5 * s_weight:   # the source must share the subject, not one stray word
                continue
            rel = sum(idf(x) for x in shared) / t_weight if t_weight else 0
            if rel < 0.3:
                continue
            cands.append({"url": sr["url"], "title": sr.get("title", ""), "relevance": round(rel, 2),
                          "strength": round(strength(sk), 1), "score": round(rel * (1 + strength(sk)), 3)})
        cands.sort(key=lambda c: -c["score"])
        cands = cands[:SOURCES_PER_TARGET]
        if not cands:
            continue
        for c in cands:
            used[norm_url(c["url"])] += 1
        out.append({"target": row["url"], "title": row.get("title", ""), "reason": t["reason"], "est_clicks": round(t["value"], 1),
                    "anchors": anchors_for(row, q, site.brand_names + site.brand_terms, distinctive), "sources": cands})
    orphans = sum(1 for r in pages.values() if r.get("inlinks") == 0 and r.get("kind") == "article")
    return {"suggestions": out, "targets": len(targets), "orphans": orphans}


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    if not audit_rows:
        store.log_run("links", site.domain, "no page audit yet (run the crawler first)", day)
        return {"suggestions": 0}
    sd = load_search(site.domain)
    res = plan(site, audit_rows, sd, store.read_json(store.data("indexation", f"{site.domain}.json"), {}) or {},
               store.read_json(store.data("gsc", f"{site.domain}.json"), {}) or {},
               store.read_json(store.data("opportunities", f"{site.domain}.json"), {}) or {})
    if not res:
        return {"suggestions": 0}
    sug = res["suggestions"]
    store.write_json(store.data("links", f"{site.domain}.json"), {"updated": str(day), **res})
    auto = "internal_links" in ctx.cfg.fixes_for(site)
    if sug:
        total = sum(s["est_clicks"] for s in sug)
        store.add_action(site.domain, f"add internal links to {len(sug)} pages that need them (plan: data/links/{site.domain}.json)"
                         + (" · the fixer adds them where the anchor already appears" if auto else ""),
                         "links", "agent", evidence=f"{sum(1 for s in sug if s['reason'].startswith('not indexed'))} not indexed · {res['orphans']} orphans",
                         impact=total, when=day, key="links-plan")
    lines = ["*Do next*"]
    for n, s in enumerate(sug[:3], 1):
        src = s["sources"][0]
        lines.append(f"{n}. agent: link {urlsplit(s['target']).path} from {urlsplit(src['url']).path} (anchor \"{(s['anchors'] or ['its topic'])[0]}\") · {s['reason']}")
    if len(lines) == 1:
        lines.append("1. no internal links needed this week")
    lines.append(f"*Internal links — {store.fmt_short(day)}* · {len(sug)} pages to link · {res['orphans']} orphans"
                 + (" · auto-fix on" if auto else ""))
    lines.append(f"Plan → {ctx.link(f'data/links/{site.domain}.json')}")
    return {"suggestions": len(sug), "orphans": res["orphans"], "post": publish(ctx, "links", site, lines)}
