"""What a cited competitor page has that ours lacks: the one-line diff behind every "fix this page"."""
from __future__ import annotations

import re
from collections import Counter

from .config import Site, host_of, norm_url
from .http import fetch
from .page import PageFacts, parse
from .score import answers_first, key_terms

PLATFORMS = {"youtube.com", "reddit.com", "wikipedia.org", "en.wikipedia.org", "amazon.com", "quora.com", "facebook.com",
             "pinterest.com", "instagram.com", "tiktok.com", "x.com", "twitter.com", "linkedin.com", "medium.com", "google.com",
             "support.google.com", "apple.com", "github.com", "nih.gov", "ncbi.nlm.nih.gov", "pubmed.ncbi.nlm.nih.gov",
             "vertexaisearch.cloud.google.com", "bing.com", "yahoo.com", "duckduckgo.com"}


def fetch_page(url: str) -> PageFacts | None:
    f = fetch(url, timeout=20, tries=2)
    if f.status != 200 or not f.is_html:
        return None
    p = parse(url, f.text, f.status, f.headers)
    p.final_url = f.final_url
    return p


def page_gaps(ours: dict | None, theirs: PageFacts, question: str) -> list[str]:
    """`ours` is an audit row (aeo/modules/crawler.py) or None when we have no page.

    Content gaps only. Never FAQPage/HowTo markup (Google stopped showing FAQ rich results on 2026-05-07, and AI
    features need no special schema) and never "recency": a newer date on their page is no reason to change ours, and
    Google warns against changing dates without substantial changes
    (https://developers.google.com/search/docs/fundamentals/creating-helpful-content)."""
    gaps = []
    t_direct, _ = answers_first(theirs.intro, question)
    if ours is None:
        return ["a page for this question"]
    o_direct, _ = answers_first(ours.get("intro", ""), question)
    if t_direct and not o_direct:
        gaps.append("a direct answer in the first 70 words")
    if theirs.tables and not ours.get("tables"):
        gaps.append("a comparison table")
    if len(theirs.faq) >= 2 and ours.get("faq", 0) < 2:
        gaps.append(f"an FAQ ({len(theirs.faq)} Q&A)")
    if theirs.stats >= 2 * max(ours.get("stats", 0), 2):
        gaps.append(f"{theirs.stats} specific numbers vs {ours.get('stats', 0)}")
    if theirs.word_count > 1.6 * max(ours.get("words", 0), 300):
        gaps.append(f"depth ({theirs.word_count:,} words vs {ours.get('words', 0):,})")
    if re.search(r"[$€£]\s?\d", theirs.main_text) and not re.search(r"[$€£]\s?\d", ours.get("intro", "")):
        gaps.append("prices")
    if theirs.lists >= 3 and ours.get("lists", 0) == 0:
        gaps.append("scannable lists")
    return gaps[:3]


def best_owned_page(audit_rows: dict, question: str, preferred_urls: list[str] = ()) -> dict | None:
    """Our page that should answer `question`: one an engine cited before, else best title match."""
    for u in preferred_urls:
        row = audit_rows.get(norm_url(u))
        if row:
            return row
    terms = set(key_terms(question))
    if not terms:
        return None
    best, best_score = None, 0.0
    for row in audit_rows.values():
        if row.get("kind") not in ("article", "page", None):
            continue
        hay = set(key_terms(" ".join([row.get("title", ""), row.get("h1", ""), row.get("question", "")])))
        score = len(terms & hay) / len(terms)
        if score > best_score:
            best, best_score = row, score
    return best if best_score >= 0.5 else None


def competitor_domains(answers: list[dict], site: Site, top: int = 12) -> list[str]:
    """Publishers engines cite for this site's questions, excluding owned domains and platforms."""
    c = Counter()
    for a in answers:
        for h in {host_of(x["url"]) for x in a.get("citations", [])}:
            if h and not site.owns(h) and h not in PLATFORMS and not any(h.endswith("." + p) for p in PLATFORMS):
                c[h] += 1
    configured = [x for x in site.competitors if "." in x]
    return list(dict.fromkeys(configured + [d for d, _ in c.most_common(top)]))[:top]
