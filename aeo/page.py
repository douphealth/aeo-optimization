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
CHROME_CLASS = re.compile(r"(^|[\s_-])(toc|ez-toc|table-of-contents|breadcrumb|breadcrumbs|sidebar|widget|share|sharing|social|comments?|author-box|newsletter|cookie|menu|nav)([\s_-]|$)", re.I)
# Related-posts plugins put other posts' thumbnails inside the copy (Related Posts Thumbnails: relpost-*, YARPP,
# Jetpack: jp-relatedposts, Contextual Related Posts: crp_related, Related Posts for WP: rp4wp): "related" counts
# anywhere in a class or id, not only as a whole word. Their words are not the page's copy, but their links are real
# links to the site's posts: the internal-link graph keeps them (C25.1).
RELATED_CLASS = re.compile(r"related|relpost|yarpp|rp4wp", re.I)
# The engine's own marks (aeo-related, aeo-link, aeo-summary, aeo-faq, aeo-merged...) are copy the engine wrote into
# the post, never chrome: "aeo-related" once matched RELATED_CLASS and hid every engine Related line (C25.1).
ENGINE_CLASS = re.compile(r"^aeo-", re.I)
QUESTION_START = re.compile(r"^(how|what|why|when|where|which|who|whom|whose|can|could|do|does|did|is|are|was|were|should|will|would|may|might|has|have|vs\b)", re.I)
NUMBER = re.compile(r"(?<![\w/])(\d{1,3}(?:[,.]\d{3})+|\d+(?:\.\d+)?)\s?(%|percent|per cent|x\b|times|mg|g\b|kg|lbs?|oz|ml|l\b|cm|mm|in\b|inches|ft|feet|hours?|minutes?|days?|weeks?|months?|years?|calories|kcal|\$|usd|°[cf]?)", re.I)
MONEY = re.compile(r"[$€£]\s?\d")
# Affiliate links are recognised by where they go: a click-tracking endpoint, never a network's own company site.
# impact.com, partnerstack.com or shareasale.com's home page, blog or case studies are citations (sites that review
# the networks link them as sources), and the engine never labels a citation as a paid link.
AMAZON_STORE = r"^(www\.|smile\.)?amazon\.[a-z.]+$"     # the store, with or without tag= (not AWS, Seller Central, Associates help)
# hosts that only track clicks: every link to them is an affiliate link
TRACKING_HOSTS = ("amzn.to", "amzn.eu", "awin1.com", "anrdoezrs.net", "jdoqocy.com", "tkqlhce.com", "dpbolvw.net", "kqzyfj.com",
                  "click.linksynergy.com", "ad.linksynergy.com", "hop.clickbank.net", "prf.hn", "flexlinkspro.com",
                  "skimresources.com", "sjv.io", "pxf.io", "7eer.net", "ojrq.net", "partnerlinks.io", "shopstyle.it",
                  "rstyle.me", "howl.me", "geni.us")
# networks whose click tracker shares the company site's host: only these paths are affiliate links
TRACKING_PATHS = {"shareasale.com": re.compile(r"^/(r|m-pr|u)\.cfm$", re.I),
                  "avantlink.com": re.compile(r"^/click\.php$", re.I)}


def _host_alternation(names) -> str:
    return r"(^|\.)(" + "|".join(re.escape(n) for n in names) + r")$"


AFFILIATE_TRACKING_HOST = re.compile(AMAZON_STORE + "|" + _host_alternation(TRACKING_HOSTS), re.I)
# Hosts that can carry an affiliate link: the tracking hosts plus the networks' shared hosts. For callers that only
# have a host and must err on the side of caution (a content refresh never removes a possible affiliate link);
# whether one link IS an affiliate link is is_affiliate()'s decision.
AFFILIATE_HOST = re.compile(AMAZON_STORE + "|" + _host_alternation((*TRACKING_HOSTS, *TRACKING_PATHS)), re.I)
AFFILIATE_PATH = re.compile(r"^/(go|recommends?|out|refer|visit|link|aff|affiliate)/", re.I)


def is_affiliate(url: str, own_host: str = "") -> bool:
    """Is this absolute link an affiliate link? A tracking host (amzn.to, the Amazon store, sjv.io, geni.us…), a
    network's tracking path on its shared host (shareasale.com/r.cfm, avantlink.com/click.php), or a /go/-style
    redirect on the page's own host (`own_host`). The one definition the audit and the affiliate_rel fixer share."""
    parts = urlsplit(url or "")
    host = (parts.hostname or "").removeprefix("www.")
    if not host:
        return False
    if AFFILIATE_TRACKING_HOST.search(host):
        return True
    path = parts.path or "/"
    if any((host == name or host.endswith("." + name)) and rx.match(path) for name, rx in TRACKING_PATHS.items()):
        return True
    own = (own_host or "").lower().split(":")[0].removeprefix("www.")
    return bool(own) and host == own and bool(AFFILIATE_PATH.match(path))
AD_MARKERS = re.compile(r"adsbygoogle|googlesyndication\.com|mediavine|ezoic|adthrive|raptive|scripts\.grow\.me|journeymv|monumetric|sovrn|adsense|pubmatic|amazon-adsystem", re.I)
DISCLOSURE = re.compile(r"(as an amazon associate|affiliate (link|commission|disclosure)|we (may )?(earn|receive|get) (a )?(small )?(commission|fee)|"
                        r"earn from qualifying purchases|this (post|article|page) (may )?contains? affiliate|paid commission|disclosure:)", re.I)
APP_SHELL_CHARS = 1500
APP_MARKERS = re.compile(r'<div id="(root|app|__next|__nuxt|svelte)"[^>]*>\s*</div>|please enable javascript|you need to enable javascript|ng-app=', re.I)

# ---- signals of effort, originality and trust (Google's helpful-content attributes) ----
# First-person statements of use. They show a claim of experience, not proof of it: the score treats their
# absence as a gap, never their presence as a guarantee.
FIRST_HAND = re.compile(
    r"\b(i|we)(\s+have|'ve)?\s+(personally\s+|actually\s+)?(tested|tried|used|measured|timed|weighed|bought|purchased|grown|grew|planted|"
    r"repotted|propagated|trained|compared|wore|cooked|built|installed|ran)\b|"
    r"\bin (my|our) (own )?(experience|testing|tests|trials?|garden|home|kitchen|house|apartment|greenhouse)\b|"
    r"\b(hands-on|first-hand|firsthand)\b|"
    r"\bafter (\d+|a few|several|two|three|four|six) (days|weeks|months|years) of (using|testing|wearing|growing|running)\b|"
    r"\bour (test|testing) (results|data|process|team)\b|\bwhen (i|we) (tested|tried|used)\b", re.I)
NEGATED = re.compile(r"\b(no|not|never|without|nor|don't|doesn't|didn't|haven't|hasn't|cannot|can't)\b[^.!?]{0,60}$", re.I)
METHOD_TEXT = re.compile(
    r"\b(how (we|i) (test|tested|review|reviewed|chose|picked|selected|evaluate|evaluated|rate|rated|rank|ranked|research|researched)|"
    r"our (testing|review|research|selection|evaluation|rating) (process|method|methodology|criteria)|methodology|"
    r"testing (process|method|criteria)|test (setup|criteria|results)|why (you can )?trust (us|me|our))\b", re.I)
METHOD_PATH = re.compile(r"/(how-we-(test|review|rate|choose)|methodology|review-(process|policy|methodology)|testing-process)", re.I)
STOCK_HOST = re.compile(r"(^|\.)(unsplash\.com|pexels\.com|pixabay\.com|shutterstock\.com|istockphoto\.com|gettyimages\.[a-z.]+|depositphotos\.com|"
                        r"stock\.adobe\.com|ftcdn\.net|dreamstime\.com|freepik\.com|123rf\.com|bigstockphoto\.com|stocksy\.com|alamy\.com|"
                        r"envato\.com|canva\.com)$", re.I)
# stock libraries and image generators leave their names in downloaded file names
STOCK_FILE = re.compile(r"(shutterstock|istock|gettyimages|adobestock|depositphotos|dreamstime|pexels|unsplash|pixabay|freepik|123rf|bigstock|"
                        r"stocksy|alamy|envato|stock[-_]?photo|dall[-_.]?e|midjourney|ai[-_]generated|firefly|stable[-_]diffusion)", re.I)
MERCHANT_IMG = re.compile(r"(^|\.)(media-amazon\.com|ssl-images-amazon\.com|images-amazon\.com|amazon-adsystem\.com|alicdn\.com|ebayimg\.com|"
                          r"walmartimages\.com|scene7\.com)$", re.I)
ICON_FILE = re.compile(r"(logo|icon|favicon|avatar|gravatar|badge|button|sprite|spacer|pixel|placeholder|emoji|loader|loading)", re.I)
CAMERA_FILE = re.compile(r"(^|[/_-])(img|dsc|dscn|dscf|pxl|mvimg|gopr|dji|p\d{7})[-_]?\d{3,}", re.I)
LOGO_FILE = re.compile(r"(^|[/_.-])(logo|logos|favicon|site-?icon|apple-touch-icon)([/_.-]|\d|$)", re.I)
BYLINE_CLASS = re.compile(r"(^|[\s_-])(byline|by-line|post-author|entry-author|author-name|meta-author|vcard|writer)([\s_-]|$)", re.I)
YEAR = re.compile(r"\b(20\d{2})\b")
ROBOTS_DIRECTIVES = {"all", "index", "follow", "noindex", "nofollow", "none", "nosnippet", "indexifembedded", "notranslate", "noimageindex",
                     "noarchive", "nocache", "max-snippet", "max-image-preview", "max-video-preview", "unavailable_after", "ai-grounding",
                     "noai", "noimageai"}
HISTORY_PUSH = re.compile(r"history\.(pushState|replaceState)\s*\(")
POPSTATE = re.compile(r"""addEventListener\s*\(\s*['"]popstate|onpopstate\s*=|\.on\(\s*['"]popstate""")
# schema.org Organization and all its subtypes (Google's review and self-serving rules cover them all), lowercased
ORG_TYPES = {t.lower() for t in """
Organization Airline Consortium Cooperative Corporation EducationalOrganization CollegeOrUniversity ElementarySchool
HighSchool MiddleSchool Preschool School FundingScheme GovernmentOrganization LibrarySystem MedicalOrganization
DiagnosticLab Hospital MedicalClinic Pharmacy Physician IndividualPhysician PhysiciansOffice VeterinaryCare Dentist NGO
NewsMediaOrganization OnlineBusiness OnlineStore PerformingGroup DanceGroup MusicGroup TheaterGroup PoliticalParty Project
FundingAgency ResearchProject ResearchOrganization SearchRescueOrganization SportsOrganization SportsTeam WorkersUnion
LocalBusiness AnimalShelter ArchiveOrganization ChildCare DryCleaningOrLaundry EmploymentAgency InternetCafe Library
ProfessionalService RadioStation RealEstateAgent RecyclingCenter SelfStorage ShoppingCenter TelevisionStation
TouristInformationCenter TravelAgency
AutomotiveBusiness AutoBodyShop AutoDealer AutoPartsStore AutoRental AutoRepair AutoWash GasStation MotorcycleDealer
MotorcycleRepair
EmergencyService FireStation PoliceStation
EntertainmentBusiness AdultEntertainment AmusementPark ArtGallery Casino ComedyClub MovieTheater NightClub
FinancialService AccountingService AutomatedTeller BankOrCreditUnion InsuranceAgency
FoodEstablishment Bakery BarOrPub Brewery CafeOrCoffeeShop Distillery FastFoodRestaurant IceCreamShop Restaurant Winery
GovernmentOffice PostOffice
HealthAndBeautyBusiness BeautySalon DaySpa HairSalon HealthClub NailSalon TattooParlor
HomeAndConstructionBusiness Electrician GeneralContractor HVACBusiness HousePainter Locksmith MovingCompany Plumber
RoofingContractor
LegalService Attorney Notary
LodgingBusiness BedAndBreakfast Campground Hostel Hotel Motel Resort SkiResort VacationRental
MedicalBusiness CommunityHealth Dermatology DietNutrition Emergency Geriatric Gynecologic Midwifery Nursing Obstetric
Oncologic Optician Optometric Otolaryngologic Pediatric Physiotherapy PlasticSurgery Podiatric PrimaryCare Psychiatric
PublicHealth
SportsActivityLocation BowlingAlley ExerciseGym GolfCourse PublicSwimmingPool SportsClub StadiumOrArena TennisComplex
Store BikeStore BookStore ClothingStore ComputerStore ConvenienceStore DepartmentStore ElectronicsStore Florist
FurnitureStore GardenStore GroceryStore HardwareStore HobbyShop HomeGoodsStore JewelryStore LiquorStore MensClothingStore
MobilePhoneStore MovieRentalStore MusicStore OfficeEquipmentStore OutletStore PawnShop PetStore ShoeStore
SportingGoodsStore TireShop ToyStore WholesaleStore
""".split()}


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
    intro: str = ""              # first ~150 words of the main content after the H1, product boxes and disclosures left out
    box_before_answer: bool = False  # a product or affiliate box comes before the first paragraph of copy
    paragraphs: int = 0
    avg_paragraph_words: float = 0.0
    lists: int = 0
    tables: int = 0
    question_headings: int = 0
    faq: list[QA] = field(default_factory=list)
    internal_links: list[str] = field(default_factory=list)   # the site's own links anywhere in the body (the link graph)
    related_links: list[str] = field(default_factory=list)    # the site's own links in related-posts boxes (plugin
    # output the fixer cannot edit, often rotating): shown, never part of the link graph (review R5)
    content_links: list[str] = field(default_factory=list)    # the site's own links in the copy (chrome and related boxes out)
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
    affiliate_hosts: list = field(default_factory=list)
    affiliate_unsponsored: int = 0
    ads: bool = False
    disclosure: bool = False
    email_capture: bool = False
    shell: bool = False
    main_text: str = ""
    # who, how, why (trust) and effort, originality, skill (experience)
    intent: str = ""             # best | vs | review | alternatives | list | "" (commercial-investigation pages)
    byline: str = ""             # visible author name next to the copy
    author_url: str = ""         # the author's bio page (byline link, rel=author or schema author url)
    author_type: str = ""        # schema type of the article's author (Person, Organization)
    first_hand: int = 0          # first-person statements of use ("we tested", "in my experience")
    first_hand_examples: list[str] = field(default_factory=list)
    images_own: int = 0          # main-content images hosted by the site, not stock, merchant or AI-generated
    images_camera: int = 0       # own images whose file names come straight from a camera (IMG_1234, DSC_0042)
    images_stock: int = 0        # stock-library or image-generator images (by host or file name)
    images_merchant: int = 0     # product images hot-linked from a merchant (Amazon and similar)
    methodology: bool = False    # a "how we tested" section, or a link to a methodology page
    citation_domains: list[str] = field(default_factory=list)   # distinct outside sources cited in the copy
    title_years: list[int] = field(default_factory=list)        # years the title is dated with ("in 2025", "(2025)")
    snippet_block: str = ""      # nosnippet / max-snippet:0 for Google, and where it was set
    nosnippet_share: float = 0.0 # share of the main copy inside data-nosnippet
    bing_grounding: bool = False # Bingbot ai-grounding:disallow (header or meta)
    back_button: bool = False    # inline script pushes history entries and handles popstate
    og_image_logo: bool = False  # og:image is the site logo
    reviews: list[dict] = field(default_factory=list)   # Review markup: item_count, item_types, item_names, author_type, author_name
    ratings: list[dict] = field(default_factory=list)   # AggregateRating markup: item_types, item_names, count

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


def _chrome_kind(tag: Tag) -> str:
    """"chrome" (navigation, sidebars, share bars, comments...), "related" (a related-posts box) or "" (copy). The
    engine's own classes and ids (aeo-*) are never read as either."""
    if tag.name in CHROME_TAGS:
        return "chrome"
    names = [c for c in (tag.get("class") or []) if not ENGINE_CLASS.match(c)]
    if tag.get("id") and not ENGINE_CLASS.match(str(tag.get("id"))):
        names.append(str(tag.get("id")))
    cls = " ".join(names)
    if not cls.strip():
        return ""
    if CHROME_CLASS.search(cls):
        return "chrome"
    return "related" if RELATED_CLASS.search(cls) else ""


def _is_chrome(tag: Tag) -> bool:
    return bool(_chrome_kind(tag))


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
    p.reviews, p.ratings = _review_markup(p.jsonld)
    # Back-button hijacking pushes history entries and catches popstate. Only inline scripts are visible
    # here (external files are not fetched), so this is a "possible", for a person to confirm in a browser.
    inline = " ".join(t.get_text() for t in soup.find_all("script") if not t.get("src") and "json" not in (t.get("type") or "").lower())
    p.back_button = bool(HISTORY_PUSH.search(inline) and POPSTATE.search(inline))
    p.snippet_block, p.bing_grounding = _snippet_controls(soup, p.x_robots)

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
    if p.og_image:
        og = urljoin(url, p.og_image)
        p.og_image_logo = bool(LOGO_FILE.search(urlsplit(og).path)) or og in _logo_urls(p.jsonld, url)
    p.author = _meta(soup, name="author")
    p.published = _date(_meta(soup, property="article:published_time"))
    p.modified = _date(_meta(soup, property="article:modified_time") or _meta(soup, property="og:updated_time"))
    by_id = {b["@id"]: b for b in p.jsonld if isinstance(b.get("@id"), str)}
    for block in p.jsonld:
        p.published = p.published or _date(block.get("datePublished"))
        p.modified = p.modified or _date(block.get("dateModified"))
        if block.get("author") and not (p.author and p.author_type):
            a = block["author"]
            a = a[0] if isinstance(a, list) and a else a
            if isinstance(a, dict) and isinstance(a.get("@id"), str) and a["@id"] in by_id:
                a = {**by_id[a["@id"]], **a}   # Yoast and Rank Math point to a Person node elsewhere in the graph
            p.author = p.author or (a.get("name", "") if isinstance(a, dict) else str(a))[:80]
            if isinstance(a, dict):
                p.author_type = p.author_type or (_types(a) or [""])[0]
                u = a.get("url") or (a.get("@id") if str(a.get("@id", "")).startswith("http") and "#" not in a.get("@id", "") else "")
                p.author_url = p.author_url or (str(u) if isinstance(u, str) else "")
    if not p.published:
        t = soup.find("time", attrs={"datetime": True})
        p.published = _date(t.get("datetime")) if t else ""
    p.email_capture = bool(soup.find("input", attrs={"type": "email"}))

    for t in soup.find_all(NOISE_TAGS):
        t.decompose()
    body = soup.body or soup
    p.text_chars = len(_text(body))
    p.shell = is_shell(p.text_chars, html)
    byline, author_link = _byline(soup, body, url, host)
    p.byline = byline
    p.author = p.author or byline
    p.author_url = author_link or p.author_url

    for level in range(1, 5):
        for h in body.find_all(f"h{level}"):
            txt = _text(h)
            if txt:
                p.headings.append((level, txt))
    p.h1s = [t for lvl, t in p.headings if lvl == 1]
    p.question_headings = sum(1 for lvl, t in p.headings if lvl > 1 and (t.endswith("?") or QUESTION_START.match(t)))

    main = _main(soup)
    related_hrefs: list[str] = []      # links in related-posts boxes: neither copy nor the link graph (related_links)
    for t in [t for t in main.find_all(True) if _is_chrome(t)]:
        if not t.decomposed:
            if _chrome_kind(t) == "related":
                related_hrefs += [a["href"] for a in t.find_all("a", href=True)]
            t.decompose()
    main_text = _text(main)
    p.main_text = main_text[:20000]
    p.word_count = len(main_text.split())
    skipped: list[str] = []
    p.intro = _intro(main, p.h1, skipped=skipped)
    p.box_before_answer = "box" in skipped
    paras = [len(_text(x).split()) for x in main.find_all("p") if len(_text(x).split()) >= 5]
    p.paragraphs = len(paras)
    p.avg_paragraph_words = round(sum(paras) / len(paras), 1) if paras else 0.0
    p.lists = sum(1 for l in main.find_all(["ul", "ol"]) if len(l.find_all("li", recursive=False)) >= 2)
    p.tables = len(main.find_all("table"))
    p.quotes = len(main.find_all("blockquote"))
    p.stats = len(NUMBER.findall(main_text)) + len(MONEY.findall(main_text))
    p.faq = _faq(main)
    p.disclosure = bool(DISCLOSURE.search(_text(body)))
    p.intent = page_intent(url, p.title, p.h1)
    p.title_years = title_years(p.title)
    # "we do not claim hands-on testing" is a disclaimer, not experience
    marks = [m.group(0) for m in FIRST_HAND.finditer(main_text) if not NEGATED.search(main_text[max(0, m.start() - 80):m.start()])]
    p.first_hand, p.first_hand_examples = len(marks), list(dict.fromkeys(marks))[:3]
    # in the copy itself: a site-wide footer link to a review policy is not a method for this page
    p.methodology = any(METHOD_TEXT.search(_text(h)) for h in main.find_all(["h2", "h3", "h4", "h5", "strong", "b"])) or any(
        METHOD_PATH.search(urlsplit(urljoin(url, a["href"])).path) for a in main.find_all("a", href=True))
    p.nosnippet_share = _nosnippet_share(main, len(main_text))

    for img in main.find_all("img"):
        p.images += 1
        if not (img.get("alt") or "").strip():
            p.images_no_alt += 1
        kind = image_kind(img, url, host)
        p.images_own += kind in ("own", "camera")
        p.images_camera += kind == "camera"
        p.images_stock += kind == "stock"
        p.images_merchant += kind == "merchant"

    internal, external = set(), set()
    for a in body.find_all("a", href=True):
        href = urljoin(url, a["href"]).split("#")[0]
        parts = urlsplit(href)
        if parts.scheme not in ("http", "https"):
            continue
        link_host = parts.netloc.lower().removeprefix("www.")
        rel = " ".join(a.get("rel") or []).lower()
        if is_affiliate(href, host):
            p.affiliate_links += 1
            if link_host and link_host not in p.affiliate_hosts:
                p.affiliate_hosts.append(link_host)
            if "sponsored" not in rel and "nofollow" not in rel:
                p.affiliate_unsponsored += 1
            continue
        if link_host == host:
            internal.add(href)
        else:
            external.add(href)
    in_main = {urljoin(url, a["href"]).split("#")[0] for a in main.find_all("a", href=True)}
    p.content_links = sorted(u for u in internal if u in in_main)
    related = set()
    for raw in related_hrefs:
        href = urljoin(url, raw).split("#")[0]
        parts = urlsplit(href)
        if parts.scheme in ("http", "https") and parts.netloc.lower().removeprefix("www.") == host and not is_affiliate(href, host):
            related.add(href)
    # review R5: a related-posts box is plugin output (often rotating, never editable by the fixer): its links are kept
    # apart, so orphans, link sources and the internal 404/redirect checks see the page's own links only, as before v15
    p.related_links = sorted(related - internal)
    p.internal_links = sorted(internal)
    p.external_links = sorted(external)
    p.authority_links = sum(1 for u in external if u in in_main and not _social(u))
    cited = {urlsplit(u).netloc.lower().split(":")[0].removeprefix("www.") for u in external if u in in_main and not _social(u)}
    p.citation_domains = sorted(d for d in cited if d and not d.endswith("." + host))   # the site's own subdomains cite nothing
    return p


# ---------------- experience and trust signals ----------------

def page_intent(url: str, title: str, h1: str) -> str:
    """The commercial-investigation shape of a page: vs, alternatives, best, review, list, or ""."""
    path = urlsplit(url).path.strip("/").lower()
    words = path.rsplit("/", 1)[-1].replace("-", " ").replace("_", " ")
    texts = [words, title.lower().strip(), h1.lower().strip()]
    if any(re.search(r"(^|\s)(vs\.?|versus)(\s|$)", t) for t in texts):
        return "vs"
    if any(re.search(r"\balternatives?\b", t) for t in texts):
        return "alternatives"
    if any(re.search(r"^(the\s+)?(\d{1,3}\s+)?best\b|\b(ranking|ranked)\b.*\bbest\b|\btop picks?\b", t) for t in texts):
        return "best"
    if path.split("/", 1)[0] in ("review", "reviews") or re.search(r"(^|\s)review(\s20\d\d)?$", words) or \
            any(re.search(r"\breview\b\s*([:(|–—-]|20\d\d|$)", t) for t in texts[1:]):
        return "review"
    if any(re.search(r"^(top\s+)?\d{1,3}\s+[a-z]|\btop\s+\d{1,3}\b", t) for t in texts):
        return "list"
    return ""


def title_years(title: str) -> list[int]:
    """Years a title is dated with ("Best X in 2025", "X (2025)", "2025 Guide", "Best X 2025 | Site"); years that
    name history ("since 2010", "from 2019 to 2024") are not dates of the page."""
    out = []
    for m in YEAR.finditer(title):
        before, after = title[:m.start()].rstrip().lower(), title[m.end():].lstrip().lower()
        if re.search(r"(\b(since|from|until|till|between|before|after|by|circa|to)|\d{4}\s*[-–])\s*$", before):
            continue
        if re.search(r"(\b(in|for|of|updated|update|edition)|[(\[])\s*$", before) or not after or after[0] in ")]|:–—-," \
                or re.match(r"(guide|update|edition|review|reviews|picks|list|ranking|rankings|buyer)", after) \
                or re.search(r"\b(best|top)\b", title, re.I):
            out.append(int(m.group(1)))
    return out


def robots_directives(value: str, ua: str = "*") -> list[tuple[str, str]]:
    """(user agent, directive) pairs from a robots meta content or an X-Robots-Tag value.
    "googlebot: nosnippet, otherbot: noindex" scopes directives to a crawler; "max-snippet: 0" is a directive."""
    out, current = [], ua.lower()
    for token in value.split(","):
        t = token.strip().lower()
        head, sep, rest = t.partition(":")
        if sep and head.strip() not in ROBOTS_DIRECTIVES:
            current, t = head.strip(), rest.strip()
        if t:
            out.append((current, re.sub(r"\s+", "", t)))
    return out


def _snippet_controls(soup, x_robots: str) -> tuple[str, bool]:
    """(the nosnippet/max-snippet:0 directive Google gets and where, Bingbot ai-grounding:disallow set)."""
    found = [(d, "X-Robots-Tag") for d in robots_directives(x_robots)]
    for tag in soup.find_all("meta", attrs={"name": re.compile(r"^(robots|googlebot|bingbot)$", re.I)}):
        name = tag.get("name", "").lower()
        found += [(d, f"meta {name}") for d in robots_directives(tag.get("content") or "", "*" if name == "robots" else name)]
    block = next((f"{d} ({where})" for (ua, d), where in found if ua in ("*", "googlebot") and (d == "nosnippet" or d == "max-snippet:0")), "")
    grounding = any(ua in ("*", "bingbot") and d == "ai-grounding:disallow" for (ua, d), _ in found)
    return block, grounding


def _nosnippet_share(main: Tag, main_chars: int) -> float:
    """Share of the main copy that data-nosnippet hides from snippets and AI Overviews."""
    if not main_chars:
        return 0.0
    if main.has_attr("data-nosnippet") or main.find_parent(attrs={"data-nosnippet": True}):
        return 1.0
    hidden = sum(len(_text(t)) for t in main.find_all(attrs={"data-nosnippet": True}) if not t.find_parent(attrs={"data-nosnippet": True}))
    return round(min(1.0, hidden / main_chars), 2)


def _img_src(img: Tag) -> str:
    """The real image URL: lazy loaders keep it in a data-*src attribute (data-src, data-lazy-src, data-lzl-src…)
    and put a data: placeholder in src."""
    lazy = [v for k, v in img.attrs.items() if k.startswith("data-") and k.endswith("src") and isinstance(v, str)]
    for v in [*lazy, img.get("src") or ""]:
        v = v.strip()
        if v and not v.startswith("data:"):
            return v
    srcset = next((v for k, v in img.attrs.items() if k.endswith("srcset") and isinstance(v, str) and v.strip()), "").strip()
    return srcset.split(",")[0].split()[0] if srcset else ""


def image_kind(img: Tag, page_url: str, host: str) -> str:
    """own | camera | stock | merchant | icon | other. File names are the evidence: a stock photo saved under a
    neutral name still counts as own, so own photos are a ceiling, camera file names a floor."""
    src = _img_src(img)
    if not src:
        return "icon"
    parts = urlsplit(urljoin(page_url, src))
    img_host, path = parts.netloc.lower().split(":")[0].removeprefix("www."), parts.path
    name = path.rsplit("/", 1)[-1]
    small = any(str(img.get(a, "")).isdigit() and int(img.get(a)) < 100 for a in ("width", "height"))
    if small or name.lower().endswith((".svg", ".gif")) or ICON_FILE.search(name):
        return "icon"
    if STOCK_HOST.search(img_host) or STOCK_FILE.search(name):
        return "stock"
    if MERCHANT_IMG.search(img_host):
        return "merchant"
    if img_host == host or img_host.endswith("." + host) or f"/{host}/" in path.lower():   # own host, subdomain or image CDN
        return "camera" if CAMERA_FILE.search(name) else "own"
    return "other"


def _logo_urls(blocks: list[dict], base: str) -> set[str]:
    """Logo image URLs declared in the structured data (Organization/publisher logo)."""
    out = set()
    for node in _walk(blocks):
        logo = node.get("logo")
        for v in (logo if isinstance(logo, list) else [logo]):
            u = v.get("url") or v.get("contentUrl") if isinstance(v, dict) else v
            if isinstance(u, str) and u:
                out.add(urljoin(base, u))
    return out


def _walk(node, seen: set | None = None):
    """Every dict inside parsed JSON-LD, once."""
    seen = set() if seen is None else seen
    if isinstance(node, list):
        for x in node:
            yield from _walk(x, seen)
    elif isinstance(node, dict) and id(node) not in seen:
        seen.add(id(node))
        yield node
        for v in node.values():
            if isinstance(v, (dict, list)):
                yield from _walk(v, seen)


def _named(items) -> tuple[list[str], list[str]]:
    types, names = [], []
    for it in items:
        if isinstance(it, dict):
            types += _types(it)
            if it.get("name"):
                names.append(str(it["name"])[:120])
        elif isinstance(it, str):
            names.append(it[:120])
    return types, names


def _review_markup(blocks: list[dict]) -> tuple[list[dict], list[dict]]:
    """Review and AggregateRating markup, summarised for the review-snippet rules: what is reviewed (one item?),
    by whom (a person?), and how many ratings are claimed."""
    reviews, ratings, seen = [], [], set()
    # nodes by @id, the fullest copy of each: an author may be {"@type": "Person", "@id": …} with its name on the
    # Person node elsewhere in the @graph (Yoast, Rank Math), as Google resolves it
    by_id: dict[str, dict] = {}
    for n in _walk(blocks):
        i = n.get("@id")
        if isinstance(i, str) and len(n) > len(by_id.get(i, {})):
            by_id[i] = n

    def visit(node, parent=None, key=""):
        if isinstance(node, list):
            for x in node:
                visit(x, parent, key)
            return
        if not isinstance(node, dict) or id(node) in seen:
            return
        seen.add(id(node))
        types = {t.lower() for t in _types(node)}
        if types & {"review", "criticreview"}:
            item = node.get("itemReviewed") or (parent if key in ("review", "reviews") else None)
            items = item if isinstance(item, list) else ([item] if item else [])
            count = len(items)
            for it in items:   # a "review" of a list is a review of many things
                if isinstance(it, dict) and {t.lower() for t in _types(it)} & {"itemlist", "collectionpage"}:
                    count = max(count, int(it.get("numberOfItems") or 0) or len(it.get("itemListElement") or []) or 2)
            a = node.get("author")
            a = a[0] if isinstance(a, list) and a else a
            if isinstance(a, dict) and isinstance(a.get("@id"), str) and a["@id"] in by_id:
                a = {**by_id[a["@id"]], **a}
            itypes, inames = _named(items)
            reviews.append({"item_count": count, "item_types": itypes, "item_names": inames,
                            "item_urls": [str(it.get("url", "")) for it in items if isinstance(it, dict) and it.get("url")],
                            "author_type": (_types(a) or [""])[0] if isinstance(a, dict) else "",
                            # long enough to tell a name over Google's 100-character limit
                            "author_name": (str(a.get("name", "")) if isinstance(a, dict) else str(a or "")).strip()[:200]})
        if "aggregaterating" in types or (key == "aggregateRating" and not types):
            item = node.get("itemReviewed") or (parent if key == "aggregateRating" else None)
            items = item if isinstance(item, list) else ([item] if item else [])
            itypes, inames = _named(items)
            try:
                count = int(float(str(node.get("ratingCount") or node.get("reviewCount") or 0).replace(",", "")))
            except ValueError:
                count = 0
            ratings.append({"item_types": itypes, "item_names": inames, "count": count,
                            "item_urls": [str(it.get("url", "")) for it in items if isinstance(it, dict) and it.get("url")]})
        for k, v in node.items():
            if isinstance(v, (dict, list)):
                visit(v, node, k)

    visit(blocks)
    return reviews, ratings


def _byline(soup, body: Tag, url: str, host: str) -> tuple[str, str]:
    """(visible author name, link to the author's page) from the byline, before chrome is stripped."""
    link = soup.find("a", rel=lambda v: v and "author" in (v if isinstance(v, list) else [v])) or \
        next((a for a in body.find_all("a", href=True) if "/author/" in a["href"] and
              (urlsplit(urljoin(url, a["href"])).netloc.lower().removeprefix("www.") in (host, ""))), None)
    head_link = soup.find("link", rel=lambda v: v and "author" in (v if isinstance(v, list) else [v]))
    href = urljoin(url, link["href"]) if link is not None and link.get("href") else (
        urljoin(url, head_link["href"]) if head_link is not None and head_link.get("href") else "")
    name = _text(link) if link is not None else ""
    if not name or len(name) > 60:
        el = next((t for t in body.find_all(True) if _byline_class(t) and 0 < len(_text(t)) <= 80), None)
        name = _text(el) if el is not None else ""
    name = re.sub(r"^(written\s+by|reviewed\s+by|posted\s+by|by|author|about(\s+the\s+author)?)\s*:?\s*", "", name, flags=re.I).strip()
    return (name[:80] if 1 < len(name) <= 60 else ""), href


def _byline_class(tag: Tag) -> bool:
    cls = " ".join(tag.get("class") or []) + " " + (tag.get("id") or "")
    return bool(cls.strip()) and bool(BYLINE_CLASS.search(cls))


SOCIAL = re.compile(r"(facebook|twitter|x\.com|instagram|pinterest|linkedin|tiktok|youtube\.com/(c|channel|@)|whatsapp|t\.me|reddit\.com/(user|u)/|gravatar|wordpress\.org|w\.org|"
                    r"quora\.com/profile|tumblr\.com|medium\.com/@|threads\.net|bsky\.app)", re.I)


def _social(url: str) -> bool:
    return bool(SOCIAL.search(url))


BOX_CONTAINERS = ("div", "section", "aside", "figure", "table", "ul", "ol", "details")
DISCLOSURE_HOLDERS = ("p", "div", "small", "em", "span", "aside", "section", "strong")


def _attrs_text(tag: Tag) -> str:
    return " ".join(f'{k}="{" ".join(v) if isinstance(v, list) else v}"' for k, v in (tag.attrs or {}).items())


def _box_kind(tag: Tag, main_chars: int, cache: dict) -> str | None:
    """"box" for a product or affiliate box (the fixer's BOX_MARK in its own markup, or a container under half the
    copy holding AFFILIATE_BOX links), "disclosure" for a short affiliate disclosure, else None. Cached per element."""
    from .modules.fixer import AFFILIATE_BOX, BOX_MARK      # imported, not copied: one definition of a product box
    if id(tag) in cache:
        return cache[id(tag)]
    kind = None
    if BOX_MARK.search(f"<{tag.name} {_attrs_text(tag)}>"):
        kind = "box"
    elif tag.name in BOX_CONTAINERS:
        text = _text(tag)
        if len(text) < 0.5 * main_chars and AFFILIATE_BOX.search(str(tag)):
            kind = "box"
        elif tag.name in DISCLOSURE_HOLDERS and len(text.split()) <= 60 and DISCLOSURE.search(text):
            kind = "disclosure"
    elif tag.name in DISCLOSURE_HOLDERS:
        text = _text(tag)
        if len(text.split()) <= 60 and DISCLOSURE.search(text):
            kind = "disclosure"
    cache[id(tag)] = kind
    return kind


def _intro(main: Tag, h1: str, words: int = 150, skipped: list | None = None) -> str:
    """First `words` words of body copy, starting after the H1 when the H1 sits in the main content. Product and
    affiliate boxes (quick picks, data-asin, AAWP, Lasso: the fixer's BOX_MARK / AFFILIATE_BOX) and short affiliate
    disclosures ("As an Amazon Associate ...") are left out: they are not the page's answer. `skipped` receives, in
    order, the kinds ("box", "disclosure") skipped before the first word of copy."""
    out: list[str] = []
    started = not h1 or main.find("h1") is None      # an H1 outside the main content: the copy starts at its top
    main_chars = max(len(_text(main)), 1)
    cache: dict = {}
    for el in main.descendants:
        if isinstance(el, Tag) and el.name == "h1":
            started = True
            continue
        # visible text only: comments, script and style strings are NavigableString subclasses
        if not started or type(el) is not NavigableString:
            continue
        parent = el.parent
        if parent is None or parent.name in ("h1", "script", "style", "noscript", "template") or any(getattr(a, "name", "") == "h1" for a in el.parents):
            continue
        txt = str(el).strip()
        if not txt:
            continue
        kind = None
        node = parent
        while node is not None and node is not main:
            kind = _box_kind(node, main_chars, cache)
            if kind:
                break
            node = node.parent
        if kind:
            if skipped is not None and not out and (not skipped or skipped[-1] != kind):
                skipped.append(kind)
            continue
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
