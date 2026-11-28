"""AEO / GEO / SEO page audit: one score per page and a list of concrete, owned fixes.

The score answers "how likely is an answer engine to read, trust and quote this page?". It has
four parts: crawl (can every crawler read it), answer (does it answer its question first and in a
quotable shape), structure (does markup say what it is), authority (would an engine trust it).
Points come off for each failed check; a page that cannot be crawled or indexed scores 0.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlsplit

from .config import Site, norm_url
from .page import PageFacts

STOP = set("""a an the and or of to in on for with without by at from is are was were be been being it its this that these
those your you yours our we they their them i me my how what why when where which who whom whose can could do does did
should will would may might vs versus best top more most much many any some all no not into than then there here about
over under up down out off get got make made use using used way ways guide tips tip 2024 2025 2026 2027""".split())
FLUFF = re.compile(r"^(in this (article|post|guide|blog)|have you ever|welcome|if you('re| are) (looking|wondering|struggling)|are you (looking|wondering|struggling|tired)|when it comes to|let's|let us|we've all|we have all|imagine|picture this|did you know|whether you('re| are)|so,? you|looking for)", re.I)
ANSWER_VERB = re.compile(r"\b(is|are|means|refers?|requires?|takes?|costs?|should|can|will|use|uses|need|needs|helps?|works?|depends|lasts?|ranges?|averages?|recommend(ed)?|best|yes|no)\b", re.I)
ARTICLE_TYPES = ("Article", "BlogPosting", "NewsArticle", "TechArticle", "HowTo", "Recipe", "Review", "MedicalWebPage", "Product")


@dataclass
class Issue:
    code: str
    category: str      # crawl | answer | structure | authority | discover
    points: int
    message: str       # what is wrong, with numbers
    fix: str           # the exact change
    owner: str = "agent"   # agent | Eng | owner
    auto: str = ""     # name of the fixer that can apply it ("" = manual)


@dataclass
class PageContext:
    site: Site
    in_sitemap: bool = True
    in_llms: bool | None = None          # None: the site has no llms.txt
    inlinks: int | None = None           # internal links pointing here (None: unknown)
    ai_blocked: list[str] = field(default_factory=list)   # retrieval crawlers robots.txt blocks for this path
    question: str = ""                   # the question the page should answer (top search query or H1)
    today: date = field(default_factory=date.today)
    ai_shell: bool = False               # an AI crawler got an empty shell while Googlebot got the page
    demand: float = 0.0                  # clicks + impressions/40 (Google and Bing)


@dataclass
class PageAudit:
    url: str
    kind: str
    score: int
    parts: dict[str, int]
    issues: list[Issue]
    question: str

    def codes(self) -> list[str]:
        return [i.code for i in self.issues]


def page_kind(p: PageFacts, site: Site) -> str:
    path = urlsplit(p.final_url or p.url).path.strip("/")
    if not path:
        return "home"
    if p.has_type(*ARTICLE_TYPES) or (p.published and p.word_count >= 300):
        return "article"
    if re.search(r"(^|/)(category|tag|author|page)/", path + "/"):
        return "archive"
    return "article" if p.word_count >= 600 else "page"


def key_terms(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return list(dict.fromkeys(w.rstrip("s") if len(w) > 4 else w for w in words if len(w) > 2 and w not in STOP))


def answers_first(intro: str, question: str) -> tuple[bool, str]:
    """Does the start of the copy answer `question` directly? Returns (verdict, reason)."""
    head = " ".join(intro.split()[:70])
    if not head:
        return False, "no body copy after the H1"
    if FLUFF.match(head):
        return False, f'opens with filler ("{" ".join(head.split()[:6])}…")'
    terms = key_terms(question)
    if terms:
        stem_head = " ".join(w.rstrip("s") if len(w) > 4 else w for w in re.findall(r"[a-z0-9]+", head.lower()))
        covered = sum(1 for t in terms if re.search(rf"\b{re.escape(t)}", stem_head))
        share = covered / len(terms)
        if share < 0.5:
            return False, f"first 70 words cover {covered}/{len(terms)} terms of \"{question}\""
    if not ANSWER_VERB.search(head):
        return False, "first 70 words state no answer"
    return True, "answers in the first 70 words"


def _age_days(value: str, today: date) -> int | None:
    try:
        return (today - date.fromisoformat(value[:10])).days
    except ValueError:
        return None


def audit(p: PageFacts, ctx: PageContext) -> PageAudit:
    kind = page_kind(p, ctx.site)
    question = ctx.question or p.h1 or p.title
    issues: list[Issue] = []
    add = issues.append
    article = kind == "article"

    # ---- crawl (gate) ----
    if p.error or p.status != 200:
        add(Issue("not_200", "crawl", 100, f"returns {p.status or p.error}", "restore the page or remove it from the sitemap and internal links", "Eng"))
        return PageAudit(p.url, kind, 0, {"crawl": 0, "answer": 0, "structure": 0, "authority": 0, "discover": 0}, issues, question)
    if p.noindex:
        add(Issue("noindex", "crawl", 100, f"robots says {', '.join(p.robots_flags)}", "remove noindex (meta robots / X-Robots-Tag) or drop the page from the sitemap", "Eng"))
    if p.app_shell or ctx.ai_shell:
        add(Issue("app_shell", "crawl", 40, f"{p.text_chars:,} characters of visible text: crawlers see an empty shell",
                  "server-render the main copy so it is in the HTML without JavaScript", "Eng"))
    if p.canonical and norm_url(p.canonical) != norm_url(p.final_url or p.url):
        add(Issue("canonical_elsewhere", "crawl", 25, f"canonical points to {p.canonical}", "make the canonical self-referencing, or remove this URL from the sitemap", "Eng"))
    if ctx.ai_blocked:
        add(Issue("ai_blocked", "crawl", 30, f"robots.txt blocks {', '.join(ctx.ai_blocked[:4])}: AI search cannot fetch or cite it",
                  "allow these answer-engine crawlers in robots.txt", "Eng"))
    if not ctx.in_sitemap and kind != "home":
        add(Issue("not_in_sitemap", "crawl", 5, "not listed in any sitemap", "add the URL to the XML sitemap", "Eng"))
    if p.elapsed_ms > 3500:
        add(Issue("slow", "crawl", 3, f"HTML took {p.elapsed_ms:,} ms", "cache the page (full-page cache / CDN)", "Eng"))

    # ---- answer ----
    if article:
        ok, why = answers_first(p.intro, question)
        if not ok:
            add(Issue("no_direct_answer", "answer", 15, why,
                      f'open with a 40-60 word direct answer to "{question}" before any background', "agent", "answer_box"))
        if p.word_count < 300:
            add(Issue("thin", "answer", 10, f"{p.word_count} words of copy", "expand to cover the question fully, or merge into a stronger page", "agent"))
        if p.word_count >= 600 and p.question_headings == 0:
            add(Issue("no_question_headings", "answer", 5, "no H2/H3 is phrased as a question",
                      "rephrase 2-3 H2s as the questions readers ask (from Search Console queries)", "agent"))
        if p.word_count >= 800 and len(p.faq) < 2:
            add(Issue("no_faq", "answer", 5, f"{len(p.faq)} question/answer pairs", "add an FAQ with 3-5 real follow-up questions and 40-60 word answers", "agent"))
        if p.word_count >= 600 and p.lists == 0 and p.tables == 0:
            add(Issue("no_lists_tables", "answer", 5, "no list or table an engine can quote", "add a summary list or comparison table", "agent"))
        if p.avg_paragraph_words > 90:
            add(Issue("long_paragraphs", "answer", 3, f"paragraphs average {p.avg_paragraph_words:.0f} words", "split paragraphs to 2-4 sentences, one idea each", "agent"))

    # ---- structure ----
    if p.jsonld_blocks == 0:
        add(Issue("no_jsonld", "structure", 10, "no JSON-LD structured data", "add JSON-LD (Article + BreadcrumbList; Organization/WebSite on the homepage)", "Eng"))
    elif p.jsonld_errors:
        add(Issue("jsonld_invalid", "structure", 5, f"{p.jsonld_errors} JSON-LD block(s) do not parse", "fix the JSON syntax in the structured data", "Eng"))
    if article and p.jsonld_blocks and not p.has_type(*ARTICLE_TYPES):
        add(Issue("no_article_schema", "structure", 6, f"schema types: {', '.join(p.jsonld_types[:5]) or 'none'}", "add Article/BlogPosting schema with author, datePublished and dateModified", "Eng"))
    if len(p.faq) >= 2 and not p.has_type("FAQPage"):
        add(Issue("faq_schema_missing", "structure", 6, f"{len(p.faq)} visible Q&A pairs, no FAQPage schema", "add FAQPage JSON-LD built from the visible Q&A", "agent", "faq_schema"))
    if article and not p.has_type("BreadcrumbList"):
        add(Issue("no_breadcrumb", "structure", 2, "no BreadcrumbList schema", "enable breadcrumbs schema in the SEO plugin", "Eng"))
    if kind == "home" and not p.has_type("Organization", "WebSite", "Person", "LocalBusiness"):
        add(Issue("home_no_org", "structure", 6, "homepage has no Organization/WebSite schema", "add Organization + WebSite JSON-LD with name, logo, sameAs", "Eng"))
    if len(p.h1s) != 1:
        add(Issue("h1_count", "structure", 4, f"{len(p.h1s)} H1 headings", "use exactly one H1 that states the page's question or topic", "Eng"))
    if not p.title:
        add(Issue("title_missing", "structure", 6, "no <title>", "write a title under 60 characters", "agent"))
    elif len(p.title) > 65 or len(p.title) < 20:
        add(Issue("title_length", "structure", 3, f"title is {len(p.title)} characters", "rewrite the title to 30-60 characters with the main query first", "agent"))
    if not p.meta_description:
        add(Issue("meta_description_missing", "structure", 4, "no meta description", "write a 120-155 character description that answers the query", "agent"))
    elif not 50 <= len(p.meta_description) <= 165:
        add(Issue("meta_description_length", "structure", 2, f"meta description is {len(p.meta_description)} characters", "rewrite to 120-155 characters", "agent"))
    if not p.og_image:
        add(Issue("og_image_missing", "structure", 2, "no og:image", "set a featured image (1200x630)", "agent"))

    # ---- authority (E-E-A-T / GEO) ----
    if article:
        if not p.author:
            add(Issue("no_author", "authority", 5, "no author in meta or schema", "show a named author with a bio page and Person schema", "owner"))
        if not (p.published or p.modified):
            add(Issue("no_dates", "authority", 4, "no published or modified date", "show the publish/updated date and add it to Article schema", "Eng"))
        age = _age_days(p.modified or p.published, ctx.today) if (p.modified or p.published) else None
        if age is not None and age > 365:
            add(Issue("stale", "authority", 4, f"last updated {age} days ago", "refresh facts, prices and dates; update dateModified", "agent"))
        if p.word_count >= 600 and p.authority_links == 0:
            add(Issue("no_citations", "authority", 5, "cites no external source", "cite 2-3 authoritative sources (studies, official docs, manufacturers)", "agent"))
        if p.word_count >= 600 and p.stats < 3:
            add(Issue("few_stats", "authority", 4, f"{p.stats} numbers/measurements in the copy", "add specific numbers (measurements, percentages, prices, dates) engines can quote", "agent"))

    # ---- discover ----
    if ctx.in_llms is False and (kind == "home" or (kind == "article" and ctx.demand >= 5)):  # llms.txt is curated: only pages with demand
        add(Issue("not_in_llms", "discover", 2, "not listed in llms.txt", "regenerate llms.txt (aeo llms) so it lists this page", "agent", "llms_txt"))
    if ctx.inlinks is not None and ctx.inlinks < 2 and kind == "article":
        add(Issue("orphan", "discover", 5, f"{ctx.inlinks} internal links point here", "link to it from 3+ related articles with descriptive anchors", "agent"))
    if p.images_no_alt:
        add(Issue("images_no_alt", "discover", 2, f"{p.images_no_alt} of {p.images} images lack alt text", "add descriptive alt text", "agent"))

    parts = {"crawl": 100, "answer": 100, "structure": 100, "authority": 100, "discover": 100}
    budget = {"crawl": 100, "answer": 43, "structure": 45, "authority": 22, "discover": 9}
    for i in issues:
        parts[i.category] = max(0, parts[i.category] - round(100 * i.points / max(budget[i.category], 1)))
    total = 100 - sum(i.points for i in issues)
    if any(i.code in ("noindex",) for i in issues):
        total = 0
    return PageAudit(p.url, kind, max(0, min(100, total)), parts, issues, question)
