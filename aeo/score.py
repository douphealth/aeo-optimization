"""AEO / GEO / SEO page audit: one score per page and a list of concrete, owned fixes.

The score is this engine's heuristic, not a Google metric. It asks "would a person, and an answer engine,
trust and use this page?" and follows Google's helpful-content guidance
(https://developers.google.com/search/docs/fundamentals/creating-helpful-content): the main-content
attributes Effort, Originality, Talent/skill and Accuracy, and the "who, how, why" questions of trust.

Parts: crawl (can every crawler read and quote it: a gate), experience (effort, originality, skill: first-hand
use, own photos, a method), accuracy (sources, current facts, an honest title), trust (who wrote it, how it was
made, why it exists: author, disclosure, review markup that follows the rules, no spam patterns), answer (does it
answer its question early), structure (does the markup describe it) and discover (can readers reach it).
Points come off for each failed check; a page that cannot be crawled or indexed scores 0.

Not scored: FAQ markup (Google's FAQ rich results ended on 2026-05-07), question-shaped headings and llms.txt
(Google Search does not use it). Google's AI guide says no special schema or chunking is needed for AI features
(https://developers.google.com/search/docs/fundamentals/ai-optimization-guide).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlsplit

from .config import Site, norm_url
from .page import ORG_TYPES, PageFacts

SCORE_LABEL = "engine heuristic, not a Google metric"
SCORE_VERSION = 2   # audit rows from an older version are re-fetched in full, never revalidated with a 304

HELPFUL = "https://developers.google.com/search/docs/fundamentals/creating-helpful-content"
REVIEWS_GUIDE = "https://developers.google.com/search/docs/specialty/ecommerce/write-high-quality-reviews"
REVIEW_SNIPPET = "https://developers.google.com/search/docs/appearance/structured-data/review-snippet"
GEN_AI_CONTROLS = "https://developers.google.com/search/docs/fundamentals/gen-ai-controls"
BACK_BUTTON = "https://developers.google.com/search/blog/2026/04/back-button-hijacking"
QUALIFY_LINKS = "https://developers.google.com/search/docs/crawling-indexing/qualify-outbound-links"
GOOGLE_IMAGES = "https://developers.google.com/search/docs/appearance/google-images"
BING_GROUNDING = "https://blogs.bing.com/search/2026/10/your-content-your-choice-clearer-preferences-for-training-and-grounding/"

STOP = set("""a an the and or of to in on for with without by at from is are was were be been being it its this that these
those your you yours our we they their them i me my how what why when where which who whom whose can could do does did
should will would may might vs versus best top more most much many any some all no not into than then there here about
over under up down out off get got make made use using used way ways guide tips tip 2024 2025 2026 2027""".split())
FLUFF = re.compile(r"^(in this (article|post|guide|blog)|have you ever|welcome|if you('re| are) (looking|wondering|struggling)|are you (looking|wondering|struggling|tired)|when it comes to|let's|let us|we've all|we have all|imagine|picture this|did you know|whether you('re| are)|so,? you|looking for)", re.I)
ANSWER_VERB = re.compile(r"\b(is|are|means|refers?|requires?|takes?|costs?|should|can|will|use|uses|need|needs|helps?|works?|depends|lasts?|ranges?|averages?|recommend(ed)?|best|yes|no)\b", re.I)
ARTICLE_TYPES = ("Article", "BlogPosting", "NewsArticle", "TechArticle", "HowTo", "Recipe", "Review", "MedicalWebPage", "Product")
REVIEW_INTENTS = ("best", "vs", "review", "alternatives", "list")

# Every code an audit row can carry: category, the most points it costs, the exact fix, who does it, and the
# fixer that can apply it ("" = manual). Messages carry the page's own numbers.
ISSUES: dict[str, dict] = {
    # ---- crawl: can every crawler read, index and quote it (a gate) ----
    "not_200": {"category": "crawl", "points": 100, "owner": "Eng", "fix": "restore the page or remove it from the sitemap and internal links"},
    "noindex": {"category": "crawl", "points": 100, "owner": "Eng", "fix": "remove noindex (meta robots / X-Robots-Tag) or drop the page from the sitemap"},
    "app_shell": {"category": "crawl", "points": 40, "owner": "Eng", "fix": "server-render the main copy so it is in the HTML without JavaScript"},
    "canonical_elsewhere": {"category": "crawl", "points": 25, "owner": "Eng", "fix": "make the canonical self-referencing, or remove this URL from the sitemap"},
    "ai_blocked": {"category": "crawl", "points": 30, "owner": "Eng", "fix": "allow these answer-engine crawlers in robots.txt"},
    "snippet_blocked": {"category": "crawl", "points": 20, "owner": "owner",
                        "fix": f"remove nosnippet / max-snippet:0 unless you mean to keep this page out of snippets, AI Overviews and AI Mode (Google: {GEN_AI_CONTROLS})"},
    "nosnippet_main": {"category": "crawl", "points": 12, "owner": "owner",
                       "fix": f"keep data-nosnippet only on passages you do not want quoted; Google leaves that text out of snippets and AI Overviews (Google: {GEN_AI_CONTROLS})"},
    "bing_grounding_blocked": {"category": "crawl", "points": 8, "owner": "owner",
                               "fix": f"remove 'X-Robots-Tag: Bingbot: ai-grounding:disallow' unless you mean to keep this page out of Copilot answers (Bing: {BING_GROUNDING})"},
    "not_in_sitemap": {"category": "crawl", "points": 4, "owner": "Eng", "fix": "add the URL to the XML sitemap"},
    "slow": {"category": "crawl", "points": 3, "owner": "Eng", "fix": "cache the page (full-page cache / CDN)"},
    # ---- experience: effort, originality, talent/skill ----
    "no_first_hand": {"category": "experience", "points": 12, "owner": "owner",
                      "fix": f"add what you saw yourself: what you tested or grew, for how long, your own measurements and photos (Google: {HELPFUL})"},
    "no_original_images": {"category": "experience", "points": 6, "owner": "owner",
                           "fix": f"add your own photos of the products or results in use; stock and merchant images show nothing you saw (Google: {REVIEWS_GUIDE})"},
    "no_methodology": {"category": "experience", "points": 8, "owner": "owner",
                       "fix": f"add a 'How we tested' section: what was compared, for how long, which measurements, and why each pick won (Google: {REVIEWS_GUIDE})"},
    "thin": {"category": "experience", "points": 10, "owner": "agent", "fix": "expand with what only you can add (your use, data, photos), or merge into a stronger page"},
    # ---- accuracy ----
    "no_citations": {"category": "accuracy", "points": 6, "owner": "agent",
                     "fix": "cite 2-3 primary sources (studies, official docs, manufacturers) next to the facts they support"},
    "past_year_title": {"category": "accuracy", "points": 5, "owner": "owner",
                        "fix": f"remove the year from this evergreen title, or update the page substantively first; never change only the year or date (Google: {HELPFUL})"},
    "stale": {"category": "accuracy", "points": 2, "owner": "agent",
              "fix": f"re-check facts, prices and availability; change the visible date only after a substantial update (Google: {HELPFUL})"},
    "few_stats": {"category": "accuracy", "points": 3, "owner": "agent",
                  "fix": "add the specific numbers you measured or a cited source gives (sizes, temperatures, prices, durations)"},
    # ---- trust: who, how, why ----
    "no_author": {"category": "trust", "points": 6, "owner": "owner", "fix": "show a named author byline that links to a bio page, plus Person schema"},
    "no_author_page": {"category": "trust", "points": 3, "owner": "owner",
                       "fix": "link the byline to an author page that says who they are and why they know the topic"},
    "no_dates": {"category": "trust", "points": 3, "owner": "Eng", "fix": "show the publish/updated date and add it to Article schema"},
    "no_affiliate_disclosure": {"category": "trust", "points": 8, "owner": "owner",
                                "fix": "add a plain disclosure near the top: you earn a commission when readers buy through these links"},
    "affiliate_unsponsored": {"category": "trust", "points": 5, "owner": "Eng",
                              "fix": f'add rel="sponsored" to every affiliate link (Google: {QUALIFY_LINKS})'},
    "review_markup_invalid": {"category": "trust", "points": 6, "owner": "Eng",
                              "fix": f"make each Review cover one specific item, with a Person or Organization author whose name is a real name under 100 characters, and keep ratings only when the page shows them (Google: {REVIEW_SNIPPET})"},
    "review_self_serving": {"category": "trust", "points": 8, "owner": "Eng",
                            "fix": f"remove Review/AggregateRating markup about your own organization; Google does not allow self-serving reviews (Google: {REVIEW_SNIPPET})"},
    "review_undisclosed": {"category": "trust", "points": 6, "owner": "owner",
                           "fix": f"disclose the affiliate relationship next to the review, or remove the review markup; Google does not allow undisclosed incentivized reviews (Google: {REVIEW_SNIPPET})"},
    "back_button_hijack": {"category": "trust", "points": 10, "owner": "Eng",
                           "fix": f"open the page in a browser: if Back does not leave it, remove the script; Google treats back-button hijacking as spam from 2026-06-15 (Google: {BACK_BUTTON})"},
    # ---- answer: does it answer its question early ----
    "no_direct_answer": {"category": "answer", "points": 6, "owner": "agent", "auto": "answer_box",
                         "fix": "open with a 40-60 word direct answer to the question before any background"},
    "answer_below_product_box": {"category": "answer", "points": 3, "owner": "owner",
                                 "fix": "start the page with its answer: put the product box after the first paragraph, and keep the affiliate disclosure clear and close to the picks"},
    "no_lists_tables": {"category": "answer", "points": 2, "owner": "agent", "fix": "add a summary list or comparison table"},
    "long_paragraphs": {"category": "answer", "points": 2, "owner": "agent", "fix": "split paragraphs to 2-4 sentences, one idea each"},
    # ---- structure ----
    "no_jsonld": {"category": "structure", "points": 4, "owner": "Eng", "fix": "add JSON-LD (Article + BreadcrumbList; Organization/WebSite on the homepage)"},
    "jsonld_invalid": {"category": "structure", "points": 4, "owner": "Eng", "fix": "fix the JSON syntax in the structured data"},
    "no_article_schema": {"category": "structure", "points": 3, "owner": "Eng", "fix": "add Article/BlogPosting schema with author, datePublished and dateModified"},
    "no_breadcrumb": {"category": "structure", "points": 1, "owner": "Eng", "fix": "enable breadcrumbs schema in the SEO plugin"},
    "home_no_org": {"category": "structure", "points": 4, "owner": "Eng", "fix": "add Organization + WebSite JSON-LD with name, logo, sameAs"},
    "h1_count": {"category": "structure", "points": 3, "owner": "Eng", "fix": "use exactly one H1 that states the page's question or topic"},
    "title_missing": {"category": "structure", "points": 6, "owner": "agent", "fix": "write a title under 60 characters"},
    "title_length": {"category": "structure", "points": 2, "owner": "agent", "fix": "rewrite the title to 30-60 characters with the main query first"},
    "meta_description_missing": {"category": "structure", "points": 3, "owner": "agent", "fix": "write a 120-155 character description that answers the query"},
    "meta_description_length": {"category": "structure", "points": 1, "owner": "agent", "fix": "rewrite to 120-155 characters"},
    "og_image_missing": {"category": "structure", "points": 2, "owner": "agent", "fix": "set a featured image (1200x630)"},
    "og_image_logo": {"category": "structure", "points": 3, "owner": "agent",
                      "fix": f"set a featured image from the page itself, at least 1200 px wide; Google avoids logos as result images (Google: {GOOGLE_IMAGES})"},
    # ---- discover ----
    "orphan": {"category": "discover", "points": 5, "owner": "agent", "fix": "link to it from 3+ related articles with descriptive anchors"},
    "images_no_alt": {"category": "discover", "points": 2, "owner": "agent", "fix": "add descriptive alt text"},
}
CATEGORIES = ("crawl", "experience", "accuracy", "trust", "answer", "structure", "discover")
# Each part is scored against what its checks can take off; crawl is a gate on its own scale.
BUDGET = {c: (100 if c == "crawl" else sum(v["points"] for v in ISSUES.values() if v["category"] == c)) for c in CATEGORIES}


@dataclass
class Issue:
    code: str
    category: str      # one of CATEGORIES
    points: int
    message: str       # what is wrong, with numbers
    fix: str           # the exact change
    owner: str = "agent"   # agent | Eng | owner
    auto: str = ""     # name of the fixer that can apply it ("" = manual)


def issue(code: str, message: str, points: int | None = None, fix: str | None = None) -> Issue:
    """An Issue for a registered code; `points` and `fix` override the defaults when the page needs it."""
    spec = ISSUES[code]
    return Issue(code, spec["category"], spec["points"] if points is None else points, message,
                 fix or spec["fix"], spec["owner"], spec.get("auto", ""))


@dataclass
class PageContext:
    site: Site
    in_sitemap: bool = True
    in_llms: bool | None = None          # kept for callers; not scored (Google Search does not use llms.txt)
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


def _brand_match(names: list[str], urls: list[str], site: Site) -> bool:
    brands = {re.sub(r"[^a-z0-9]", "", b.lower()) for b in [*site.brand_names, site.name, site.domain.split(".")[0]] if b}
    if any(re.sub(r"[^a-z0-9]", "", n.lower()) in brands for n in names):
        return True
    return any(site.owns(u) for u in urls if u.startswith("http"))


# Google's review snippets take a Person or an Organization as the author (subtypes included); the name must be a
# valid name under 100 characters, not text such as "50% off until Saturday".
PERSON_TYPES = {"person", "patient"}
PROMO_NAME = re.compile(r"\d\s*%|\b(discount|coupon|promo code|free shipping|buy now|limited time|until (mon|tues|wednes|thurs|fri|satur|sun)day)\b", re.I)


def review_author_problems(author_type: str, author_name: str) -> list[str]:
    t, name = (author_type or "").strip(), " ".join((author_name or "").split())
    if not t and not name:
        return ["a Review has no author"]
    out = []
    low = t.lower()
    if t and low not in PERSON_TYPES and low not in ORG_TYPES and not low.endswith("organization"):
        out.append(f"a Review's author is a{'n' if t[0].upper() in 'AEIOU' else ''} {t}, not a Person or Organization")
    if not name:
        out.append("a Review's author has no name")
    elif len(name) >= 100:
        out.append(f"a Review's author name is {len(name)} characters (Google: under 100)")
    elif PROMO_NAME.search(name):
        out.append(f'a Review\'s author name reads like an offer ("{name[:40]}"), not a name')
    return out


def review_problems(p: PageFacts, site: Site) -> tuple[list[str], list[str], bool]:
    """(rule problems in the review markup, self-serving items, undisclosed) for Google's review-snippet rules."""
    problems, self_serving = [], []
    for r in p.reviews:
        if r["item_count"] == 0:
            problems.append("a Review names no itemReviewed")
        elif r["item_count"] > 1:
            problems.append(f"a Review covers {r['item_count']} items, not one")
        problems += review_author_problems(r["author_type"], r["author_name"])
        if {t.lower() for t in r["item_types"]} & ORG_TYPES and _brand_match(r["item_names"], r["item_urls"], site):
            self_serving += r["item_names"][:1] or ["the site's organization"]
    text = p.main_text
    for g in p.ratings:
        if g["count"] >= 2 and f"{g['count']:,}" not in text and str(g["count"]) not in text:
            problems.append(f"aggregateRating claims {g['count']:,} ratings the page does not show")
        if {t.lower() for t in g["item_types"]} & ORG_TYPES and _brand_match(g["item_names"], g["item_urls"], site):
            self_serving += g["item_names"][:1] or ["the site's organization"]
    undisclosed = bool(p.reviews or p.ratings) and p.affiliate_links > 0 and not p.disclosure
    return list(dict.fromkeys(problems)), list(dict.fromkeys(self_serving)), undisclosed


def audit(p: PageFacts, ctx: PageContext) -> PageAudit:
    kind = page_kind(p, ctx.site)
    question = ctx.question or p.h1 or p.title
    issues: list[Issue] = []
    add = issues.append
    article = kind == "article"
    reviewish = article and p.intent in REVIEW_INTENTS

    # ---- crawl (gate) ----
    if p.error or p.status != 200:
        add(issue("not_200", f"returns {p.status or p.error}"))
        return PageAudit(p.url, kind, 0, {c: 0 for c in CATEGORIES}, issues, question)
    if p.noindex:
        add(issue("noindex", f"robots says {', '.join(p.robots_flags)}"))
    if p.app_shell or ctx.ai_shell:
        add(issue("app_shell", f"{p.text_chars:,} characters of visible text: crawlers see an empty shell"))
    if p.canonical and norm_url(p.canonical) != norm_url(p.final_url or p.url):
        add(issue("canonical_elsewhere", f"canonical points to {p.canonical}"))
    if ctx.ai_blocked:
        add(issue("ai_blocked", f"robots.txt blocks {', '.join(ctx.ai_blocked[:4])}: AI search cannot fetch or cite it"))
    if p.snippet_block:
        add(issue("snippet_blocked", f"{p.snippet_block}: Google shows no snippet and AI Overviews/AI Mode cannot quote it"))
    elif p.nosnippet_share >= 0.5:
        add(issue("nosnippet_main", f"data-nosnippet covers {p.nosnippet_share:.0%} of the main copy"))
    if p.bing_grounding:
        add(issue("bing_grounding_blocked", "Bingbot ai-grounding:disallow: Copilot cannot ground answers on this page"))
    if not ctx.in_sitemap and kind != "home":
        add(issue("not_in_sitemap", "not listed in any sitemap"))
    if p.elapsed_ms > 3500:
        add(issue("slow", f"HTML took {p.elapsed_ms:,} ms"))

    # ---- experience: effort, originality, talent/skill ----
    if article:
        if p.first_hand == 0 and p.images_camera == 0 and (reviewish or p.word_count >= 600):
            what = f"a {p.intent} page with " if reviewish else ""
            add(issue("no_first_hand", f"{what}0 first-hand statements (\"we tested\", \"in my experience\") and 0 camera-original photos",
                      points=12 if reviewish else 5, fix=None if not reviewish else
                      f"add what you saw yourself: what you tested, for how long, your own measurements and photos, and why each pick won (Google: {REVIEWS_GUIDE})"))
        if reviewish and p.images_own == 0:
            add(issue("no_original_images", f"0 own photos among {p.images} images ({p.images_stock} stock/AI, {p.images_merchant} merchant)"))
        elif p.images >= 2 and p.images_own == 0 and p.images_stock:
            add(issue("no_original_images", f"0 own photos: {p.images_stock} of {p.images} images are stock or AI-generated", points=2))
        if reviewish and not p.methodology:
            add(issue("no_methodology", f"a {p.intent} page with no 'how we tested' section or link to a method"))
        if p.word_count < 300:
            add(issue("thin", f"{p.word_count} words of copy"))

    # ---- accuracy ----
    past = sorted({y for y in p.title_years if y < ctx.today.year})
    if past and kind != "home":
        add(issue("past_year_title", f"title says {past[-1]} on {ctx.today}: \"{p.title[:80]}\""))
    if article:
        if p.word_count >= 600 and not p.citation_domains:
            add(issue("no_citations", "cites no outside source"))
        age = _age_days(p.modified or p.published, ctx.today) if (p.modified or p.published) else None
        if age is not None and age > 365:
            add(issue("stale", f"last updated {age} days ago"))
        if p.word_count >= 600 and p.stats < 3:
            add(issue("few_stats", f"{p.stats} numbers/measurements in the copy"))

    # ---- trust: who, how, why ----
    if article:
        if not p.author:
            add(issue("no_author", "no author byline, meta or schema"))
        elif not p.author_url:
            add(issue("no_author_page", f"author \"{p.author[:40]}\" links to no author page"))
        if not (p.published or p.modified):
            add(issue("no_dates", "no published or modified date"))
    if p.affiliate_links and not p.disclosure:
        add(issue("no_affiliate_disclosure", f"{p.affiliate_links} affiliate links, no disclosure on the page"))
    if p.affiliate_unsponsored:
        add(issue("affiliate_unsponsored", f"{p.affiliate_unsponsored} of {p.affiliate_links} affiliate links lack rel=sponsored or nofollow"))
    if p.reviews or p.ratings:
        problems, self_serving, undisclosed = review_problems(p, ctx.site)
        if problems:
            add(issue("review_markup_invalid", "; ".join(problems[:3])))
        if self_serving:
            add(issue("review_self_serving", f"review markup rates the site's own organization ({', '.join(self_serving[:2])})"))
        if undisclosed:
            add(issue("review_undisclosed", f"review markup on a page with {p.affiliate_links} affiliate links and no disclosure"))
    if p.back_button:
        add(issue("back_button_hijack", "possible back-button hijacking: an inline script adds history entries (pushState/replaceState) and handles popstate"))

    # ---- answer ----
    if article:
        ok, why = answers_first(p.intro, question)
        if not ok:
            add(issue("no_direct_answer", why, fix=f'open with a 40-60 word direct answer to "{question}" before any background'))
        if p.box_before_answer:
            add(issue("answer_below_product_box", "a product or affiliate box comes before the first paragraph of copy"))
        if p.word_count >= 600 and p.lists == 0 and p.tables == 0:
            add(issue("no_lists_tables", "no list or table an engine can quote"))
        if p.avg_paragraph_words > 90:
            add(issue("long_paragraphs", f"paragraphs average {p.avg_paragraph_words:.0f} words"))

    # ---- structure ----
    if p.jsonld_blocks == 0:
        add(issue("no_jsonld", "no JSON-LD structured data"))
    elif p.jsonld_errors:
        add(issue("jsonld_invalid", f"{p.jsonld_errors} JSON-LD block(s) do not parse"))
    if article and p.jsonld_blocks and not p.has_type(*ARTICLE_TYPES):
        add(issue("no_article_schema", f"schema types: {', '.join(p.jsonld_types[:5]) or 'none'}"))
    if article and not p.has_type("BreadcrumbList"):
        add(issue("no_breadcrumb", "no BreadcrumbList schema"))
    if kind == "home" and not p.has_type("Organization", "WebSite", "Person", "LocalBusiness"):
        add(issue("home_no_org", "homepage has no Organization/WebSite schema"))
    if len(p.h1s) != 1:
        add(issue("h1_count", f"{len(p.h1s)} H1 headings"))
    if not p.title:
        add(issue("title_missing", "no <title>"))
    elif len(p.title) > 65 or len(p.title) < 20:
        add(issue("title_length", f"title is {len(p.title)} characters"))
    if not p.meta_description:
        add(issue("meta_description_missing", "no meta description"))
    elif not 50 <= len(p.meta_description) <= 165:
        add(issue("meta_description_length", f"meta description is {len(p.meta_description)} characters"))
    if not p.og_image:
        add(issue("og_image_missing", "no og:image"))
    elif p.og_image_logo and kind != "home":
        add(issue("og_image_logo", f"og:image is the site logo ({p.og_image[:100]})"))

    # ---- discover ----
    if ctx.inlinks is not None and ctx.inlinks < 2 and kind == "article":
        add(issue("orphan", f"{ctx.inlinks} internal links point here"))
    if p.images_no_alt:
        add(issue("images_no_alt", f"{p.images_no_alt} of {p.images} images lack alt text"))

    parts = {c: 100 for c in CATEGORIES}
    for i in issues:
        parts[i.category] = max(0, parts[i.category] - round(100 * i.points / max(BUDGET[i.category], 1)))
    total = 100 - sum(i.points for i in issues)
    if any(i.code in ("noindex",) for i in issues):
        total = 0
    return PageAudit(p.url, kind, max(0, min(100, total)), parts, issues, question)
