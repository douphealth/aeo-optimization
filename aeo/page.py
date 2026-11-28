"""Parse one HTML page into the facts every AEO, GEO, SEO and monetization check reads.

Parsing happens once per page; checks never re-parse HTML.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag

NOISE_TAGS = ("script", "style", "noscript", "template", "svg", "iframe", "form", "button", "select")
CHROME_TAGS = ("nav", "header", "footer", "aside")
CHROME_CLASS = re.compile(r"(^|[\s_-])(toc|ez-toc|table-of-contents|breadcrumb|breadcrumbs|sidebar|widget|share|sharing|social|related|comments?|author-box|newsletter|cookie|menu|nav)([\s_-]|$)", re.I)
QUESTION_START = re.compile(r"^(how|what|why|when|where|which|who|whom|whose|can|could|do|does|did|is|are|was|were|should|will|would|may|might|has|have|vs\b)", re.I)
NUMBER = re.compile(r"(?<![\w/])(\d{1,3}(?:[,.]\d{3})+|\d+(?:\.\d+)?)\s?(%|percent|per cent|x\b|times|mg|g\b|kg|lbs?|oz|ml|l\b|cm|mm|in\b|inches|ft|feet|hours?|minutes?|days?|weeks?|months?|years?|calories|kcal|\$|usd|°[cf]?)", re.I)
MONEY = re.compile(r"[$€£]\s?\d")
AFFILIATE_HOST = re.compile(r"(^|\.)(amazon\.[a-z.]+|amzn\.to|amzn\.eu|shareasale\.com|awin1\.com|anrdoezrs\.net|jdoqocy\.com|tkqlhce\.com|dpbolvw\.net|kqzyfj\.com|linksynergy\.com|hop\.clickbank\.net|prf\.hn|avantlink\.com|flexlinkspro\.com|skimresources\.com|go\.skimresources\.com|sjv\.io|pxf\.io|7eer\.net|ojrq\.net|partnerstack\.com|impact\.com|shopstyle\.it|rstyle\.me|howl\.me|geni\.us|bit\.ly/amzn)$", re.I)
AFFILIATE_PATH = re.compile(r"^/(go|recommends?|out|refer|visit|link|aff|affiliate)/", re.I)
AD_MARKERS = re.compile(r"adsbygoogle|googlesyndication\.com|mediavine|ezoic|adthrive|raptive|scripts\.grow\.me|journeymv|monumetric|sovrn|adsense|pubmatic|amazon-adsystem", re.I)
DISCLOSURE = re.compile(r"(as an amazon associate|affiliate (link|commission|disclosure)|we (may )?earn (a )?(small )?commission|this (post|article|page) (may )?contains? affiliate|paid commission|disclosure:)", re.I)
APP_SHELL_CHARS = 1500
APP_MARKERS = re.compile(r'<div id="(root|app|__next|__nuxt|svelte)"[^>]*>\s*</div>|please enable javascript|you need to enable javascript|ng-app=', re.I)


def is_shell(text_chars: int, html: str) -> bool:
    """An empty app shell: almost no visible text, or little text plus a client-side app mount point.
    Short real pages (contact, legal) are not shells."""
    return text_chars < 300 or (text_chars < APP_SHELL_CHARS and bool(APP_MARKERS.search(html[:300000])))


@dataclass
class QA:
    question: str
    answer: str


@dataclass
class PageFacts:
    url: str
    status: int = 0
    final_url: str = ""
    bytes: int = 0
    elapsed_ms: int = 0
    redirects: int = 0
    error: str = ""
    x_robots: str = ""
    lang: str = ""
    title: str = ""
    meta_description: str = ""
    meta_robots: str = ""
    canonical: str = ""
    og_title: str = ""
    og_description: str = ""
    og_image: str = ""
    h1s: list[str] = field(default_factory=list)
    headings: list[tuple[int, str]] = field(default_factory=list)
    jsonld_blocks: int = 0
    jsonld_errors: int = 0
    jsonld_types: list[str] = field(default_factory=list)
    jsonld: list[dict] = field(default_factory=list)
    text_chars: int = 0          # visible text anywhere in <body>
    word_count: int = 0          # words in the main content
    intro: str = ""              # first ~150 words of the main content after the H1
    paragraphs: int = 0
    avg_paragraph_words: float = 0.0
    lists: int = 0
    tables: int = 0
    question_headings: int = 0
    faq: list[QA] = field(default_factory=list)
    internal_links: list[str] = field(default_factory=list)
    external_links: list[str] = field(default_factory=list)
    authority_links: int = 0     # external, non-affiliate, non-social links (citations)
    images: int = 0
    images_no_alt: int = 0
    author: str = ""
    published: str = ""
    modified: str = ""
    stats: int = 0               # numbers with units / percentages in the main content
    quotes: int = 0
    affiliate_links: int = 0
    affiliate_unsponsored: int = 0
    ads: bool = False
    disclosure: bool = False
    email_capture: bool = False
    shell: bool = False
    main_text: str = ""

    @property
    def noindex(self) -> bool:
        return "noindex" in (self.meta_robots + "," + self.x_robots).lower()

    @property
    def robots_flags(self) -> list[str]:
        flags = (self.meta_robots + "," + self.x_robots).lower()
        return [f for f in ("noindex", "nofollow", "noarchive") if f in flags]

    @property
    def app_shell(self) -> bool:
        return self.status == 200 and self.shell

    @property
    def h1(self) -> str:
        return self.h1s[0] if self.h1s else ""

    def has_type(self, *types: str) -> bool:
        wanted = {t.lower() for t in types}
        return any(t.lower() in wanted for t in self.jsonld_types)

    def schema_of(self, *types: str) -> list[dict]:
        wanted = {t.lower() for t in types}
        return [b for b in self.jsonld if {str(t).lower() for t in _types(b)} & wanted]


def _types(block: dict) -> list[str]:
    t = block.get("@type", [])
    return [str(x) for x in (t if isinstance(t, list) else [t])]


def _flatten_jsonld(data) -> list[dict]:
    out = []
    if isinstance(data, list):
        for item in data:
            out += _flatten_jsonld(item)
    elif isinstance(data, dict):
        if "@graph" in data:
            out += _flatten_jsonld(data["@graph"])
        if "@type" in data:
            out.append(data)
        for key in ("mainEntity", "itemListElement"):
            if isinstance(data.get(key), (list, dict)) and key == "mainEntity":
                out += [d for d in _flatten_jsonld(data[key]) if d is not data]
    return out


def _text(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip() if node else ""


def _meta(soup, **attrs) -> str:
    tag = soup.find("meta", attrs=attrs)
    return (tag.get("content") or "").strip() if tag else ""


def _is_chrome(tag: Tag) -> bool:
    if tag.name in CHROME_TAGS:
        return True
    cls = " ".join(tag.get("class") or []) + " " + (tag.get("id") or "")
    return bool(cls.strip()) and bool(CHROME_CLASS.search(cls))


def _main(soup: BeautifulSoup) -> Tag:
    for sel in ("article .entry-content", ".entry-content", ".post-content", ".article-content", "article", "main", "[role=main]", "#content"):
        node = soup.select_one(sel)
        if node and len(_text(node)) > 200:
            return node
    return soup.body or soup


def _date(value) -> str:
    return str(value or "")[:10] if re.match(r"\d{4}-\d{2}-\d{2}", str(value or "")) else ""


def parse(url: str, html: str, status: int = 200, headers: dict | None = None) -> PageFacts:
    headers = headers or {}
    soup = BeautifulSoup(html, "lxml")
    p = PageFacts(url=url, status=status, x_robots=headers.get("x-robots-tag", ""))
    host = urlsplit(url).netloc.lower().removeprefix("www.")

    # JSON-LD first (before noise tags are removed)
    for tag in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)}):
        p.jsonld_blocks += 1
        raw = (tag.string or tag.get_text() or "").strip()
        try:
            data = json.loads(raw)
        except ValueError:
            try:
                data = json.loads(re.sub(r"[\x00-\x1f]", " ", raw))
            except ValueError:
                p.jsonld_errors += 1
                continue
        p.jsonld += _flatten_jsonld(data)
    p.jsonld_types = sorted({t for b in p.jsonld for t in _types(b)})
    p.ads = bool(AD_MARKERS.search(html))

    html_tag = soup.find("html")
    p.lang = (html_tag.get("lang") or "") if html_tag else ""
    p.title = _text(soup.title)
    p.meta_description = _meta(soup, name=re.compile("^description$", re.I))
    p.meta_robots = ",".join(filter(None, [_meta(soup, name=re.compile("^robots$", re.I)), _meta(soup, name=re.compile("^(googlebot|gptbot)$", re.I))]))
    link = soup.find("link", rel=lambda v: v and "canonical" in [x.lower() for x in (v if isinstance(v, list) else [v])])
    p.canonical = urljoin(url, link.get("href", "")) if link and link.get("href") else ""
    p.og_title = _meta(soup, property="og:title")
    p.og_description = _meta(soup, property="og:description")
    p.og_image = _meta(soup, property="og:image")
    p.author = _meta(soup, name="author")
    p.published = _date(_meta(soup, property="article:published_time"))
    p.modified = _date(_meta(soup, property="article:modified_time") or _meta(soup, property="og:updated_time"))
    for block in p.jsonld:
        p.published = p.published or _date(block.get("datePublished"))
        p.modified = p.modified or _date(block.get("dateModified"))
        if not p.author and block.get("author"):
            a = block["author"]
            a = a[0] if isinstance(a, list) and a else a
            p.author = (a.get("name", "") if isinstance(a, dict) else str(a))[:80]
    if not p.published:
        t = soup.find("time", attrs={"datetime": True})
        p.published = _date(t.get("datetime")) if t else ""
    p.email_capture = bool(soup.find("input", attrs={"type": "email"}))

    for t in soup.find_all(NOISE_TAGS):
        t.decompose()
    body = soup.body or soup
    p.text_chars = len(_text(body))
    p.shell = is_shell(p.text_chars, html)

    for level in range(1, 5):
        for h in body.find_all(f"h{level}"):
            txt = _text(h)
            if txt:
                p.headings.append((level, txt))
    p.h1s = [t for lvl, t in p.headings if lvl == 1]
    p.question_headings = sum(1 for lvl, t in p.headings if lvl > 1 and (t.endswith("?") or QUESTION_START.match(t)))

    main = _main(soup)
    for t in [t for t in main.find_all(True) if _is_chrome(t)]:
        if not t.decomposed:
            t.decompose()
    main_text = _text(main)
    p.main_text = main_text[:20000]
    p.word_count = len(main_text.split())
    p.intro = _intro(main, p.h1)
    paras = [len(_text(x).split()) for x in main.find_all("p") if len(_text(x).split()) >= 5]
    p.paragraphs = len(paras)
    p.avg_paragraph_words = round(sum(paras) / len(paras), 1) if paras else 0.0
    p.lists = sum(1 for l in main.find_all(["ul", "ol"]) if len(l.find_all("li", recursive=False)) >= 2)
    p.tables = len(main.find_all("table"))
    p.quotes = len(main.find_all("blockquote"))
    p.stats = len(NUMBER.findall(main_text)) + len(MONEY.findall(main_text))
    p.faq = _faq(main)
    p.disclosure = bool(DISCLOSURE.search(_text(body)))

    for img in main.find_all("img"):
        p.images += 1
        if not (img.get("alt") or "").strip():
            p.images_no_alt += 1

    internal, external = set(), set()
    for a in body.find_all("a", href=True):
        href = urljoin(url, a["href"]).split("#")[0]
        parts = urlsplit(href)
        if parts.scheme not in ("http", "https"):
            continue
        link_host = parts.netloc.lower().removeprefix("www.")
        rel = " ".join(a.get("rel") or []).lower()
        is_aff = bool(AFFILIATE_HOST.search(link_host)) or (link_host == host and AFFILIATE_PATH.match(parts.path))
        if is_aff:
            p.affiliate_links += 1
            if "sponsored" not in rel and "nofollow" not in rel:
                p.affiliate_unsponsored += 1
            continue
        if link_host == host:
            internal.add(href)
        else:
            external.add(href)
    p.internal_links = sorted(internal)
    p.external_links = sorted(external)
    in_main = {urljoin(url, a["href"]).split("#")[0] for a in main.find_all("a", href=True)}
    p.authority_links = sum(1 for u in external if u in in_main and not _social(u))
    return p


SOCIAL = re.compile(r"(facebook|twitter|x\.com|instagram|pinterest|linkedin|tiktok|youtube\.com/(c|channel|@)|whatsapp|t\.me|reddit\.com/(user|u)/|gravatar|wordpress\.org|w\.org)", re.I)


def _social(url: str) -> bool:
    return bool(SOCIAL.search(url))


def _intro(main: Tag, h1: str, words: int = 150) -> str:
    """First `words` words of body copy, starting after the H1 when the H1 sits in the main content."""
    out: list[str] = []
    started = not h1
    for el in main.descendants:
        if isinstance(el, Tag) and el.name == "h1":
            started = True
            continue
        if not started or not isinstance(el, NavigableString):
            continue
        parent = el.parent
        if parent is None or parent.name in ("h1",) or any(getattr(a, "name", "") == "h1" for a in el.parents):
            continue
        txt = str(el).strip()
        if txt:
            out += txt.split()
        if len(out) >= words:
            break
    if not out:  # the H1 was outside the main content
        out = _text(main).split()
    return " ".join(out[:words])


FAQ_TITLE = re.compile(r"\b(faqs?|frequently asked|common questions|questions and answers|q\s?&\s?a|people also ask)\b", re.I)
HEADING = re.compile(r"^h[1-6]$")


def _answer_after(el: Tag, stop_level: int = 6) -> str:
    """Text of the siblings after a question element, up to the next heading."""
    out = []
    for sib in el.find_next_siblings():
        if not isinstance(sib, Tag):
            continue
        if HEADING.match(sib.name or "") and int(sib.name[1]) <= stop_level:
            break
        if sib.find(["strong", "b"]) and _text(sib.find(["strong", "b"])).endswith("?") and out:
            break  # next bold question in a <p><strong>Q?</strong></p> list
        out.append(_text(sib))
        if sum(len(a) for a in out) > 500:
            break
    return " ".join(x for x in out if x).strip()


def _faq(main: Tag) -> list[QA]:
    """Visible FAQ pairs: <details>/<dt> anywhere, plus questions inside a section titled FAQ.

    Question-shaped H2s in the body of an article are counted as question headings, not as an FAQ,
    so FAQPage markup is only ever proposed for a real FAQ."""
    pairs: dict[str, str] = {}
    for s in main.find_all("summary"):
        q = _text(s)
        details = s.find_parent("details")
        if q.endswith("?") and details:
            pairs.setdefault(q, _text(details).replace(q, "", 1).strip())
    for dt in main.find_all("dt"):
        q = _text(dt)
        dd = dt.find_next_sibling("dd")
        if q.endswith("?") and dd:
            pairs.setdefault(q, _text(dd))
    start = next((h for h in main.find_all(["h2", "h3", "h4"]) if FAQ_TITLE.search(_text(h))), None)
    if start is not None:
        level = int(start.name[1])
        for el in start.find_all_next():
            if main not in el.parents:
                break
            if HEADING.match(el.name or "") and int(el.name[1]) <= level:
                break
            if el.name in ("h3", "h4", "h5", "h6") or (el.name in ("strong", "b") and el.parent is not None and el.parent.name == "p"):
                q = _text(el)
                if not q.endswith("?") or len(q) > 200 or q in pairs:
                    continue
                if el.name in ("strong", "b"):
                    rest = _text(el.parent).replace(q, "", 1).strip()
                    pairs[q] = rest if len(rest) >= 30 else _answer_after(el.parent)
                else:
                    pairs[q] = _answer_after(el, int(el.name[1]))
    return [QA(question=q, answer=a[:600]) for q, a in pairs.items() if len(a) >= 30]
