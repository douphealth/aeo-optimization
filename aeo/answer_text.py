"""What one AI answer says about a site, read from its text and citations. Deterministic rules, no AI: the same
answer always gives the same result, and every rule below errs towards "not recommended" and "no contradiction".

Every answer is an API observation (aeo/engines.py OBSERVATION): the provider's developer API with web search, not
the consumer ChatGPT, Claude, Gemini or Perplexity apps or Google AI Overviews.

Per answer (answers._row stores these beside the older `named` / `cited`, kept for compatibility):
  mentioned     the brand is named (== named: a brand name or owned domain as a whole word, brand_exclusions removed).
  cited         one of the site's pages is among the citations; cited_urls lists them (each once, as cited).
  recommended   the answer puts the site forward. Two rules, either suffices:
                LIST: a top-level list item (numbered "1." / "1)", a "### 1." heading, or a "-", "*", "•" bullet with at
                most one space of indent; at least two such items in the answer) whose label names the brand or an
                owned domain, or links to the site. The label is the item's leading bold text or link, else its text
                up to the first ":", " - ", " – ", " — " or " (".
                SENTENCE: one sentence that names the brand, holds no negation or doubt word (NEGATION), and
                (a) puts a suggesting verb at most 60 characters before the name ("recommend", "check out", "consider",
                "try", "visit", "turn to", "start with", "bookmark"), or (b) follows the name within 40 characters with
                "is/are/remains (one of) the/a ..." and a ranking word ("best", "top", "go-to", "leading", "excellent",
                "great", "reliable", "trusted", "recommended", "top-rated", "authoritative", "standout"), or
                (c) lists it after "resources/sites/websites/sources/blogs/options/guides/tools/brands/retailers/
                stores like / such as / including" within 80 characters, or (d) says it "is/are (highly) recommended",
                "ranks first/#1/highly" or "tops".
                recommended_by: "list" | "sentence" | "".
  position      {"rank": the 1-based place of the first list item that names the site among the answer's top-level
                list items (None when it is in none), "of": how many there are, "citation": the 1-based place of the
                site's first page among the answer's cited URLs (each URL once; None when not cited), "citations": how
                many distinct URLs it cites}.
  put_forward   the answer's list items (at most MAX_ITEMS) as {"label", "host", "kind"}: host is the site the item
                names (a link or a domain in its label, the brand, a known platform by name, or a cited site whose
                name the label spells), "" when it names none; kind is platform(host), "competitor" for a competitor
                named without a domain (host ""), "" when the item names no site.

Platform kinds (platform()): own, competitor, reddit, youtube, forum, review/directory, marketplace, reference,
social, other. AGGREGATORS are the kinds that host other people's content or list other sites.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .config import Site, clean_url, host_of

MAX_ITEMS = 15
LABEL_CHARS = 100

ITEM = re.compile(r"^(?P<indent>[ \t]?)(?:#{1,6}[ \t]*(?=\d))?(?:(?P<num>\d{1,2})[.)]|[-*•+])[ \t]+(?P<body>\S.*)$")
BOLD = re.compile(r"^\s*(?:\*\*|__)(.+?)(?:\*\*|__)")
MD_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
LEAD_LINK = re.compile(r"^\s*\[([^\]]+)\]\((https?://[^)\s]+)\)")
DOMAIN = re.compile(r"(?<![\w@.-])((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:com|org|net|co|io|info|guide|uk|us|ca|au|de|fr|"
                    r"es|it|nl|blog|app|ai|edu|gov|news|shop|store|garden|health|tv|me))(?![\w-])", re.I)
CUT = re.compile(r":\s|\s[-–—]\s|\s\(")

NEGATION = re.compile(r"\b(?:not|no|never|avoid|don['’]?t|doesn['’]?t|isn['’]?t|aren['’]?t|wasn['’]?t|"
                      r"without|lacks?|lacking|instead of|rather than|unreliable|less reliable|questionable|caution|beware|"
                      r"scam|unclear|couldn['’]?t|could not|cannot|can['’]?t|unable|outdated|however|but)\b", re.I)
SUGGEST = re.compile(r"\b(?:recommend(?:s|ed)?|check out|consider(?:ing)?|try|visit(?:ing)?|turn to|start with|bookmark(?:ing)?)\b", re.I)
RANKING = re.compile(r"^\W{0,3}(?:is|are|remains?)\s+(?:(?:one|among)\s+of\s+)?(?:the|a|an)?\s*(?:very\s+|most\s+|highly\s+)?"
                     r"(?:best|top|go-to|leading|excellent|great|reliable|trusted|recommended|top-rated|authoritative|standout)\b", re.I)
LIKE = re.compile(r"\b(?:resources|sites|websites|sources|blogs|options|guides|tools|brands|retailers|stores|publications)\s+"
                  r"(?:like|such as|including|include)\b", re.I)
STATED = re.compile(r"^\W{0,3}(?:(?:is|are)\s+(?:highly\s+|often\s+|widely\s+)?recommended|ranks?\s+(?:first|#\s?1|highly)|tops\b)", re.I)

# known platforms by the name an answer uses for them
NAMED_PLATFORMS = [
    (re.compile(r"\breddit\b|\br/[a-z0-9_]+", re.I), "reddit.com"), (re.compile(r"\byoutube\b", re.I), "youtube.com"),
    (re.compile(r"\bquora\b", re.I), "quora.com"), (re.compile(r"\bwikipedia\b", re.I), "wikipedia.org"),
    (re.compile(r"\bstack ?(?:exchange|overflow)\b", re.I), "stackexchange.com"), (re.compile(r"\bamazon\b", re.I), "amazon.com"),
    (re.compile(r"\bhome depot\b", re.I), "homedepot.com"), (re.compile(r"\blowe['’]?s\b", re.I), "lowes.com"),
    (re.compile(r"\bwalmart\b", re.I), "walmart.com"), (re.compile(r"\betsy\b", re.I), "etsy.com"), (re.compile(r"\bebay\b", re.I), "ebay.com"),
    (re.compile(r"\byelp\b", re.I), "yelp.com"), (re.compile(r"\btrustpilot\b", re.I), "trustpilot.com"),
    (re.compile(r"\bconsumer reports\b", re.I), "consumerreports.org"), (re.compile(r"\bwirecutter\b", re.I), "nytimes.com"),
    (re.compile(r"\bcapterra\b", re.I), "capterra.com"), (re.compile(r"\bg2\b"), "g2.com"),
    (re.compile(r"\btripadvisor\b", re.I), "tripadvisor.com"), (re.compile(r"\bhouzz\b", re.I), "houzz.com"),
    (re.compile(r"\bfacebook\b", re.I), "facebook.com"), (re.compile(r"\bpinterest\b", re.I), "pinterest.com"),
    (re.compile(r"\btiktok\b", re.I), "tiktok.com"), (re.compile(r"\binstagram\b", re.I), "instagram.com"),
]

FORUM_HOSTS = ("quora.com", "stackexchange.com", "stackoverflow.com", "answers.com", "tapatalk.com", "discord.com")
REVIEW_HOSTS = ("yelp.com", "trustpilot.com", "g2.com", "capterra.com", "getapp.com", "softwareadvice.com", "tripadvisor.com",
                "consumerreports.org", "bbb.org", "angi.com", "angieslist.com", "houzz.com", "thumbtack.com", "yellowpages.com",
                "sitejabber.com", "rtings.com", "producthunt.com", "alternativeto.net", "crunchbase.com", "productreview.com.au",
                "goodhousekeeping.com", "techradar.com", "tomsguide.com", "pcmag.com", "cnet.com")
MARKET_HOSTS = ("amazon.", "ebay.", "walmart.com", "etsy.com", "homedepot.com", "lowes.com", "target.com", "bestbuy.com",
                "aliexpress.com", "wayfair.com", "temu.com")
REFERENCE_HOSTS = ("wikipedia.org", "wikihow.com", "britannica.com", "wiktionary.org")
SOCIAL_HOSTS = ("facebook.com", "pinterest.com", "instagram.com", "tiktok.com", "x.com", "twitter.com", "linkedin.com", "medium.com",
                "substack.com", "threads.net")
REVIEW_PATH = re.compile(r"/(?:reviews?|directory|listings?|compare|comparisons?|alternatives?)(?:/|-|$)", re.I)
KINDS = ("own", "competitor", "reddit", "youtube", "forum", "review/directory", "marketplace", "reference", "social", "other")
AGGREGATORS = ("reddit", "youtube", "forum", "review/directory", "marketplace", "reference", "social")


def _is(host: str, names) -> bool:
    return any(host == n or host.endswith("." + n) or (n.endswith(".") and (host.startswith(n) or ("." + n) in host))
               for n in names)


def platform(host: str, site: Site | None = None, competitors=(), url: str = "") -> str:
    """The kind of site `host` is (KINDS). `competitors`: competitor hosts. `url`: a cited URL whose path may say it is
    a review or directory page."""
    host = (host or "").lower().removeprefix("www.")
    if not host:
        return "other"
    if site is not None and site.owns(host):
        return "own"
    if _is(host, [c.lower().removeprefix("www.") for c in competitors if "." in c]):
        return "competitor"
    if _is(host, ("reddit.com",)):
        return "reddit"
    if _is(host, ("youtube.com", "youtu.be")):
        return "youtube"
    if _is(host, FORUM_HOSTS) or re.match(r"^(?:forums?|community|discuss|boards?)\.", host) or "forum" in host.split(".")[0]:
        return "forum"
    if _is(host, REVIEW_HOSTS) or (url and REVIEW_PATH.search(urlsplit(url).path)):
        return "review/directory"
    if _is(host, MARKET_HOSTS):
        return "marketplace"
    if _is(host, REFERENCE_HOSTS):
        return "reference"
    if _is(host, SOCIAL_HOSTS):
        return "social"
    return "other"


# ---------------- list items ----------------

def list_items(text: str) -> list[dict]:
    """The answer's top-level list items, in order: {"label", "body", "links": [urls in the label], "start", "end"}.
    Fewer than two items is not a list: []."""
    out, pos = [], 0
    for line in (text or "").split("\n"):
        m = ITEM.match(line.rstrip("\r"))
        if m:
            body = m.group("body").strip()
            label, links = _label(body)
            if label:
                out.append({"label": label, "body": body, "links": links, "start": pos, "end": pos + len(line)})
        pos += len(line) + 1
    return out if len(out) >= 2 else []


def _plain(s: str) -> str:
    s = MD_LINK.sub(lambda m: m.group(1), s)
    s = re.sub(r"[*_`#]+", "", s)
    return " ".join(s.split()).strip(" .:;,–—-")


def _label(body: str) -> tuple[str, list[str]]:
    m = BOLD.match(body)
    if m:
        raw = m.group(1)
    else:
        m = LEAD_LINK.match(body)
        raw = m.group(0) if m else CUT.split(body, 1)[0]
    links = [u for _, u in MD_LINK.findall(raw)]
    return _plain(raw)[:LABEL_CHARS], links


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _host_name(host: str) -> str:
    """The name part of a host: "www.gardenerspath.com" -> "gardenerspath"."""
    parts = host.lower().removeprefix("www.").split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "net") and len(parts[-1]) == 2:
        return parts[-3]
    return parts[-2] if len(parts) >= 2 else parts[0]


def item_host(item: dict, site: Site, brand: re.Pattern | None, competitors=(), cited_hosts=()) -> tuple[str, str]:
    """(host, kind) of the site a list item names; ("", "competitor") for a competitor named without a domain;
    ("", "") when it names none (see the module docstring for the order of the rules)."""
    label = item["label"]
    comp_hosts = [c for c in competitors if "." in c]
    for u in item.get("links") or []:
        if host_of(u):
            return host_of(u), platform(host_of(u), site, comp_hosts, u)
    m = DOMAIN.search(label)
    if m:
        h = m.group(1).lower().removeprefix("www.")
        return h, platform(h, site, comp_hosts)
    if brand is not None and brand.search(label):
        return site.domain, "own"
    low = label.lower()
    for c in competitors:
        if "." not in c and re.search(rf"\b{re.escape(c.lower())}\b", low):
            return "", "competitor"
    for rx, host in NAMED_PLATFORMS:
        if rx.search(label):
            return host, platform(host, site, comp_hosts)
    sq = _squash(label)
    if len(sq) >= 4:
        for h in cited_hosts:
            name = _host_name(h)
            if len(name) >= 4 and (sq == name or sq == _squash(h)):
                return h, platform(h, site, comp_hosts)
    return "", ""


# ---------------- the site in one answer ----------------

def _clean(text: str, site: Site) -> str:
    for ex in site.brand_exclusions:
        text = re.sub(re.escape(ex), lambda m: " " * len(m.group(0)), text, flags=re.I)
    return text


def sentences(text: str) -> list[tuple[int, int, str]]:
    """(start, end, sentence) in order. A sentence ends at ".", "!" or "?" followed by space (a "[n]" marker right
    after it stays with it), or at a line break."""
    out, pos = [], 0
    for m in re.finditer(r"(?<=[.!?])(?:\s*\[\d{1,2}\])*[ \t]+|\n+", text or ""):
        end = m.start() + len(m.group(0).rstrip())
        if text[pos:end].strip():
            out.append((pos, end, text[pos:end]))
        pos = m.end()
    if pos < len(text or "") and text[pos:].strip():
        out.append((pos, len(text), text[pos:]))
    return out


def _sentence_recommends(sent: str, brand: re.Pattern) -> bool:
    if NEGATION.search(sent):
        return False
    for m in brand.finditer(sent):
        before, after = sent[max(m.start() - 60, 0):m.start()], sent[m.end():m.end() + 80]
        if SUGGEST.search(before) or LIKE.search(sent[max(m.start() - 80, 0):m.start()]):
            return True
        tail = re.sub(r"^(?:\.[a-z]{2,6}|['’]s)", "", after)
        if RANKING.match(tail) or STATED.match(tail):
            return True
    return False


def analyse(answer: dict, site: Site, brand: re.Pattern | None, competitors=()) -> dict:
    """The fields above for one answer (`brand`: answers.brand_pattern(site), None when the site has no name)."""
    text = _clean(answer.get("text", "") or "", site)
    cites = answer.get("citations") or []
    distinct = list(dict.fromkeys(clean_url(c["url"]) for c in cites if c.get("url")))
    own = list(dict.fromkeys(c["url"] for c in cites if c.get("url") and site.owns(c["url"])))
    first_own = next((i for i, u in enumerate(distinct, 1) if site.owns(host_of(u))), None)
    cited_hosts = list(dict.fromkeys(host_of(c["url"]) for c in cites + (answer.get("sources") or []) if c.get("url")))
    items = list_items(text)
    rank, by = None, ""
    put = []
    for i, it in enumerate(items, 1):
        host, kind = item_host(it, site, brand, competitors, cited_hosts)
        names_site = (brand is not None and bool(brand.search(it["label"]))) or (bool(host) and site.owns(host))
        if names_site and rank is None:
            rank, by = i, "list"
        if len(put) < MAX_ITEMS:
            put.append({"label": it["label"], "host": host, "kind": kind})
    if not by and brand is not None and any(_sentence_recommends(s, brand) for _, _, s in sentences(text)):
        by = "sentence"
    mentioned = bool(brand is not None and text and brand.search(text))
    return {"mentioned": mentioned, "cited_urls": own, "recommended": bool(by), "recommended_by": by,
            "position": {"rank": rank, "of": len(items), "citation": first_own, "citations": len(distinct)},
            "put_forward": put}


# ---------------- where a claim came from ----------------

def claim_sources(answer: dict, start: int, end: int, limit: int = 5) -> dict:
    """The cited URLs a sentence at [start, end) most likely came from: {"urls", "basis"}. basis: "span" (the API
    tied those citations to that text), "inline" (links written in the sentence), "marker" ([n] markers in it),
    "answer" (no per-claim link: all the answer's citations), "none" (it cites nothing)."""
    text = answer.get("text", "") or ""
    cites = [c for c in answer.get("citations") or [] if c.get("url")]
    hit = [c["url"] for c in cites if any(a < end and b > start for a, b in (c.get("spans") or []) if isinstance(a, int) and isinstance(b, int))]
    if hit:
        return {"urls": list(dict.fromkeys(hit))[:limit], "basis": "span"}
    sent = text[start:end]
    inline = [u for _, u in MD_LINK.findall(sent)]
    if inline:
        return {"urls": list(dict.fromkeys(inline))[:limit], "basis": "inline"}
    marked = [cites[int(n) - 1]["url"] for n in re.findall(r"\[(\d{1,2})\]", sent) if 1 <= int(n) <= len(cites)]
    if marked:
        return {"urls": list(dict.fromkeys(marked))[:limit], "basis": "marker"}
    if cites:
        return {"urls": list(dict.fromkeys(c["url"] for c in cites))[:limit], "basis": "answer"}
    return {"urls": [], "basis": "none"}


# ---------------- brand facts that contradict the canonical record ----------------

HEDGE = re.compile(r"\b(?:couldn['\u2019]?t find|could not find|no (?:reliable |public |specific |verified )?(?:information|record|details)|"
                   r"not sure|unclear|unknown|unable to (?:find|verify|confirm)|not (?:publicly )?(?:disclosed|available))\b", re.I)
CONTINUES = re.compile(r"^\W*(?:it|its|the (?:site|website|blog|company|brand|business|publication|platform))\b", re.I)
CONTRAST = re.compile(r"\b(?:while|whereas|unlike|but|however|compared|versus|vs\.?|than|other|another|competitor)\b", re.I)
_PROPER = r"(?:[A-Z][\w.'\u2019&-]*)(?:\s+(?:[A-Z][\w.'\u2019&-]*|de|van|von|da|del|la|le|bin|and|&)){0,4}"
FOUNDER_RX = [re.compile(r"\b(?:co-)?(?:founded|created|started|established|launched|built)\s+(?:in\s+\d{4}\s+)?by\s+(?:[Tt]he\s+)?(?P<v>" + _PROPER + ")"),
              re.compile(r"\b(?:its|the)\s+(?:co-)?founders?\s*(?:,|:|is|was|are|were)?\s*(?P<v>" + _PROPER + ")")]
OWNER_RX = [re.compile(r"\b(?:owned|operated|run|acquired)\s+by\s+(?:[Tt]he\s+)?(?P<v>" + _PROPER + ")"),
            re.compile(r"\b(?:a\s+)?(?:subsidiary|property|division)\s+of\s+(?:[Tt]he\s+)?(?P<v>" + _PROPER + ")")]
YEAR_RX = [re.compile(r"\b(?:co-)?(?:founded|established|launched|started|created|went live|began)\b[^.\d]{0,30}?\b(?P<v>19\d{2}|20\d{2})\b"),
           re.compile(r"\b(?:online|around|operating|active|running|publishing)\s+since\s+(?P<v>19\d{2}|20\d{2})\b")]
HQ_RX = [re.compile(r"\b(?:based|headquartered)\s+(?:in|out of)\s+(?:the\s+)?(?P<v>[A-Z][\w.'-]*(?:,?\s+[A-Z][\w.'-]*){0,3})")]
NAME_RX = [re.compile(r"\b(?:also known as|known as|called|named|branded as|formerly)\s+[\"\u201c']?(?P<v>[A-Z][\w&.'\u2019-]*(?:\s+[A-Z][\w&.'\u2019-]*){0,4})")]
DEFINE = re.compile(r"^(?:\.[a-z]{2,6})?\W{0,3}(?:is|was)\s+(?:a|an|the)\s+(?P<v>[^.;:]{8,160})")
NOT_NAMES = {"it", "its", "this", "he", "she", "they", "a", "an", "the", "his", "her", "their"}
LEGAL = {"inc", "llc", "ltd", "co", "corp", "company", "gmbh", "limited", "plc", "sa", "srl", "the", "and"}
GENERIC = set("""website site blog company brand online resource resources platform source store shop business publication information
popular independent small dedicated focused provide provides providing offer offers offering cover covers covering specializing
specialize specialise specialising based known helpful useful comprehensive content article articles review reviews product
products tip advice expert experts community service services news magazine digital personal family owned run web page pages people
user users home help learn find everything variety range wide various topic topics related including such like guide guides hub
portal network media outlet reliable trusted leading great excellent best good free new large one well also where which""".split())


def _tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", (s or "").lower()) if len(t) >= 3 and t not in LEGAL}


def _value(m: re.Match) -> str:
    v = m.group("v").strip().rstrip(".,;:'\u2019")
    v = re.sub(r"(?:\s+(?:and|&|de|van|von|da|del|la|le|bin))+$", "", v)
    return re.sub(r"(?:['\u2019]s)$", "", v).strip()


def _terms(s: str) -> set[str]:
    from .score import key_terms
    return {t for t in key_terms(s) if t not in GENERIC and not t.isdigit()}


def _overlaps(a: set[str], b: set[str]) -> bool:
    """Any shared term, a common 5-letter start counting as one ("misting" ~ "mister")."""
    return any(x == y or (len(x) >= 5 and len(y) >= 5 and x[:5] == y[:5]) for x in a for y in b)


def contradictions(answer: dict, site: Site, canon: dict, brand: re.Pattern) -> list[dict]:
    """Statements in one answer about the brand that contradict a fact the canonical record holds. Only sentences
    about the brand count: one that names it with the statement after the name (no contrast word such as "unlike",
    "while" or "than" between them), or the next sentence when it opens with "It" or "The site/company/...". Hedged
    sentences ("could not find", "unclear") state nothing. Rules, each only when the record holds the fact:
      founder        "founded/created/started/... by X" or "its founder X": no word of X in the recorded founder.
      owner          "owned/operated/run/acquired by X" or "a subsidiary/property/division of X": no word of X in the
                     recorded legal entity, founder or brand names.
      founding_year  "founded/established/launched/... in YYYY" or "online since YYYY": another year.
      hq             "based/headquartered in X": no word of X in the recorded HQ.
      name           "known as / called / branded as X": X neither holds nor is held by a brand name (spacing ignored).
      category       "<brand> is a/an/the <what>": at least two topic words in <what> and none shared with the recorded
                     category, description, the site's topics or name (generic words such as "website" left out).
    Returns [{"field", "said", "canonical", "claim", "start", "end"}]."""
    text = _clean(answer.get("text", "") or "", site)
    out: list[dict] = []
    allowed_owner = _tokens(" ".join([canon.get("legal_entity", ""), canon.get("founder", "")] + site.brand_names
                                     + [_host_name(d) for d in site.owned_domains]))
    topic = canon.get("category", "") + " " + canon.get("description", "")
    allowed_topic = _terms(" ".join([topic, *site.topics, site.name, *site.brand_names]))
    squashed = [_squash(n) for n in site.brand_names + [_host_name(d) for d in site.owned_domains] if _squash(n)]
    prev = False
    for start, end, sent in sentences(text):
        if HEDGE.search(sent):
            prev = False
            continue
        spans: list[int] = []        # where the statement may start: after a brand name, or the opening pronoun
        names = list(brand.finditer(sent))
        spans += [m.end() for m in names]
        if prev and CONTINUES.match(sent):
            spans.append(0)
        prev = bool(names) or (prev and bool(CONTINUES.match(sent)))
        if not spans:
            continue

        def about(m: re.Match) -> bool:
            if CONTRAST.search(sent[:m.start()]):        # "Unlike <brand>, X was founded ..." is about X
                return False
            return any(0 <= m.start() - s <= 120 for s in spans)

        def flag(field: str, said: str, canonical: str):
            if not any(f["field"] == field and f["said"].lower() == said.lower() for f in out):
                out.append({"field": field, "said": said[:80], "canonical": canonical[:120], "claim": " ".join(sent.split())[:240],
                            "start": start, "end": end})

        if canon.get("founder"):
            for rx in FOUNDER_RX:
                for m in rx.finditer(sent):
                    v = _value(m)
                    if about(m) and v.lower() not in NOT_NAMES and _tokens(v) and not (_tokens(v) & _tokens(canon["founder"])):
                        flag("founder", v, canon["founder"])
        if canon.get("legal_entity") or canon.get("founder"):
            for rx in OWNER_RX:
                for m in rx.finditer(sent):
                    v = _value(m)
                    if about(m) and v.lower() not in NOT_NAMES and _tokens(v) and not (_tokens(v) & allowed_owner):
                        flag("owner", v, canon.get("legal_entity") or canon.get("founder", ""))
        year = str(canon.get("founding_year", ""))[:4]
        if re.fullmatch(r"\d{4}", year):
            for rx in YEAR_RX:
                for m in rx.finditer(sent):
                    if about(m) and m.group("v") != year:
                        flag("founding_year", m.group("v"), year)
        if canon.get("hq"):
            for rx in HQ_RX:
                for m in rx.finditer(sent):
                    v = _value(m)
                    if about(m) and _tokens(v) and not (_tokens(v) & _tokens(canon["hq"])):
                        flag("hq", v, canon["hq"])
        if canon.get("name"):
            for rx in NAME_RX:
                for m in rx.finditer(sent):
                    v, sq = _value(m), _squash(_value(m))
                    if about(m) and sq and not any(n in sq or sq in n for n in squashed):
                        flag("name", v, canon["name"])
        if topic.strip():
            for nm in names:
                m = DEFINE.match(sent[nm.end():])
                if m:
                    what = m.group("v")
                    terms = _terms(what)
                    if len(terms) >= 2 and allowed_topic and not _overlaps(terms, allowed_topic):
                        flag("category", what.strip()[:80], (canon.get("category") or canon.get("description", "")))
                    break
    return out
