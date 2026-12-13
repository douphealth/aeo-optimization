"""Internal links (weekly, Monday): send the site's own link equity to the pages that need it.

Targets, most valuable first:
  not indexed     pages Google has not crawled or indexed (see indexation.py). Links from indexed pages are
                  the strongest discovery and crawl-priority signal a site controls.
  page-1 pushes   queries at positions 8-20 (search-console-seo page-1 findings, striking distance)
  orphans         pages no other page links to in the crawl
Sources: pages on the same topic (shared key terms across title, H1 and top query) that Google has not rejected,
strongest first by Google and Bing clicks and impressions, that do not already link to the target. These are
hints: the fixer searches every published post for a paragraph that already holds an anchor phrase.
Anchors: the target's own search queries (most impressions first), its H1 and title, then shorter phrases cut
from them that still name only this page on the site ("Pink Princess" for "Philodendron Pink Princess Care", never
"light requirements" when three pages are about light requirements). The fixer (auto_fix: internal_links) only
links a phrase that already sits in a paragraph of a source, so it never writes new copy; giving it several real
phrasings and up to SOURCES_PER_TARGET sources is what lets it find one. A query is an anchor only if every word in
it that sets a topic apart is in the target's title, H1 or slug ("how often to water rhododendrons" never links a
philodendron page).
On a site the indexation check flags (observed: Google has almost stopped crawling it; a site-level cause is likely,
not proven), links between unindexed pages are not expected to help: a source must already have value (indexed in Google, or Google or Bing clicks or impressions), and a
target without such a source is dropped. Links from indexable pages to posts sampled as noindexed are flagged.
With the fixer's corpus cache (aeo/corpus.py, read only here), a target is planned only when some published post
already holds one of its anchors (the fixer's own cheap check, `fixer._may_hold`, on the cached linkable paragraphs) in
a post that can still take an engine link, or, failing that, when a post is close enough on topic for a Related line
(fixer.RELATED_MIN; one per post, ever). Anchor targets come first, Related-only ones after. On a site whose Google
index share is under LOW_SHARE, every indexable sitemap article Google has not indexed is a candidate too, and up to
MAX_TARGETS_LOW_SHARE targets are planned (MAX_TARGETS elsewhere, and without the cache).
"""
from __future__ import annotations

import functools
import html
import math
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

from .. import corpus as wpcorpus
from .. import store
from ..config import Site, norm_url
from ..score import key_terms
from ..searchdata import load as load_search, stale_index_keys
from . import Ctx, publish
from .indexation import bucket, is_utility

MAX_TARGETS = 40
MAX_TARGETS_LOW_SHARE = 150   # with the corpus check, on a site Google indexes under LOW_SHARE of
LOW_SHARE = 0.5               # prune.SHARE_MAX: the same "under 50% indexed" line
SITEMAP_MIN_WORDS = 300       # an indexable sitemap article this long is worth a link on a low-share site
CORPUS_MAX_AGE_DAYS = 14      # an older corpus cache says too little about today's posts: plan without it
SOURCES_PER_TARGET = 8
MAX_PER_SOURCE = 6      # targets that may list one source; the fixer still adds at most 3 links per post
MAX_ANCHORS = 12
QUERIES_PER_TARGET = 6


def _clean_title(t: str) -> str:
    return re.split(r"\s*[:|]\s|\s[-–—]\s", t or "")[0].strip()


FUNCTION_WORDS = set("""a an the and or of to in on for with without by at from vs versus your our my their its is are
was be that which than as how what why when where who into about over under after before per via""".split())
# words that do not name a subject: a shorter anchor may not start or end with one, and needs two other words
WEAK = FUNCTION_WORDS | set("""have has had do does did can could will would should may might must get gets got make makes
made help helps need needs know use using used like look looks want wants keep keeps start stop let lets go goes
people person other others thing things way ways really very just also more most much many some any all every each
own new good better great best top easy simple quick ultimate complete essential important real right
one two three you your yours me my we us our they them it this these those there here not no yes""".split())
# a title turns to a new part at these words, so the words before them can stand alone ("Snap Traps | for Mice");
# pairing words ("&", "and", "vs") join two subjects, so cutting there leaves half of the subject
BOUNDARY = {"for", "with", "in", "on", "-", "–", "—"}


# ---------------- word forms and relevance (the fixer's matching inside paragraphs) ----------------

# one word of running text as the fixer's anchor match sees it: a hyphenated compound or a possessive is one word,
# the same boundaries insert_link's exact match keeps ((?<![\w-]) … (?![\w-]))
WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*(?:-[^\W_]+(?:['’][^\W_]+)*)*")


@functools.lru_cache(maxsize=200_000)
def stem(word: str) -> str:
    """A light, deterministic stem: plural, possessive, -ing and -ed forms of an English word fall together
    ("plants", "plant's", "planting" -> "plant"; "watering", "watered" -> "water"; "care", "caring" -> "car"). Short
    words and numbers stay as they are. Used only to compare words, never written anywhere."""
    w = word.lower().replace("’", "'")
    if w.endswith("'s"):
        w = w[:-2]
    elif w.endswith("s'"):
        w = w[:-1]
    if len(w) <= 3 or not w.isalpha():
        return w
    if w.endswith("sses"):
        w = w[:-2]
    elif w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith(("ches", "shes", "xes", "zes")):
        w = w[:-2]
    elif w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    if w.endswith("ied") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith("ing") and len(w) > 5:
        w = w[:-3]
        if len(w) > 2 and w[-1] == w[-2] and w[-1] not in "lsz":
            w = w[:-1]
    elif w.endswith("ed") and len(w) > 4:
        w = w[:-2]
        if len(w) > 2 and w[-1] == w[-2] and w[-1] not in "lsz":
            w = w[:-1]
    if len(w) > 3 and w.endswith("e"):
        w = w[:-1]
    return w


def stems(text: str) -> list[str]:
    return [stem(m.group(0)) for m in WORD.finditer(text or "")]


def content_stems(text: str) -> list[str]:
    """Stems of the words that can carry a topic (not function or weak words, not bare numbers)."""
    return [stem(w) for w in (m.group(0).lower() for m in WORD.finditer(text or ""))
            if w not in WEAK and len(w) > 2 and not w.isdigit()]


class TfIdf:
    """TF-IDF over the cached corpus (one document per post: its linkable paragraphs), so a source and a paragraph are
    scored by how much of the target's own vocabulary they share, rare words counting most."""

    def __init__(self, docs: dict[str, str]):
        self.vectors: dict[str, dict[str, float]] = {}
        counts = {k: Counter(content_stems(t)) for k, t in docs.items()}
        self.df = Counter(s for c in counts.values() for s in c)
        self.n = max(len(docs), 1)
        for k, c in counts.items():
            self.vectors[k] = self._norm(c)

    def idf(self, s: str) -> float:
        return math.log((self.n + 1) / (self.df.get(s, 0) + 1)) + 1.0

    def _norm(self, counts: Counter) -> dict[str, float]:
        v = {s: (1 + math.log(n)) * self.idf(s) for s, n in counts.items() if n}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {s: x / norm for s, x in v.items()}

    def vector(self, text: str, extra: Counter | None = None) -> dict[str, float]:
        c = Counter(content_stems(text))
        if extra:
            c.update(extra)
        return self._norm(c)

    @staticmethod
    def cosine(a: dict[str, float], b: dict[str, float]) -> float:
        if len(a) > len(b):
            a, b = b, a
        return sum(x * b.get(s, 0.0) for s, x in a.items())


def bigrams(phrases, own_title: str, other_titles, max_owners: int = 1, owned: list[set[str]] | None = None) -> list[str]:
    """Two-word anchors cut from the target's anchors and title: both words name something (no weak word, no bare
    number), and no other post's title holds both stems (`other_titles`: the rest of the site's titles, or `owned`:
    their stem sets, already cut), so the pair names only this target. Both words come from the target's title.
    Longest words first, at most 6."""
    if not (own_title or "").strip():
        return []
    owned = owned if owned is not None else [set(stems(t)) for t in other_titles]
    title = set(stems(own_title))
    out: dict[str, None] = {}
    for ph in phrases:
        words = [m.group(0) for m in WORD.finditer(ph or "")]
        for a, b in zip(words, words[1:]):
            if a.lower() in WEAK or b.lower() in WEAK or a.isdigit() or b.isdigit() or len(a) < 3 or len(b) < 3:
                continue
            pair = {stem(a), stem(b)}
            if not pair <= title:                 # the pair is part of the target's own title
                continue
            if sum(1 for o in owned if pair <= o) >= max_owners:
                continue
            out.setdefault(f"{a} {b}".lower(), None)
    return sorted(out, key=lambda p: -len(p))[:6]


def _fragment_ok(frag: str, next_word: str) -> bool:
    """A title prefix is a usable anchor only if it is a whole phrase: no punctuation inside, no dangling
    function word, and the title continues with a joiner, so the cut is a real phrase boundary."""
    words = frag.split()
    if re.search(r"[^\w\s'-]", frag) or words[-1].lower() in FUNCTION_WORDS or words[0].lower() in FUNCTION_WORDS - {"how", "what", "why"}:
        return False
    return next_word.lower() in BOUNDARY


# a numeral or model code belongs to the words before it ("World War II", "Suunto Vertical 2", "angel number 777");
# a year is not part of a name. A bare "I" counts too: a missed link costs nothing, a wrong one misleads
CODE = re.compile(r"[IVXLC]{1,4}|\d+[a-zA-Z]{0,2}|[a-zA-Z]\d[a-zA-Z\d]*")
# a title may name its subject and then say what kind of page it is: a shorter name may stop before these
TYPE_WORDS = set("""care guide guides tips review reviews ideas prompts examples checklist basics explained meaning meanings
benefits calculator chart varieties types recipes recipe questions facts essentials insights overview tutorial list
lists strategies mistakes steps faq faqs comparison alternatives""".split())


def _code(word: str) -> bool:
    w = word.strip("()[],.:;!?\"'")
    return bool(CODE.fullmatch(w)) and not re.fullmatch(r"(19|20)\d\d", w)


def _names(phrase: str) -> int:
    """How many words in a phrase name something (not weak words, not years or bare numbers)."""
    return sum(1 for t in key_terms(phrase) if t not in WEAK and not t.isdigit())


def _phrase(text: str) -> str:
    return " ".join((text or "").split())


def _usable(words: list[str], sub: bool) -> bool:
    """A whole phrase: no punctuation inside, two or more words that name something. A cut phrase (`sub`) may
    not start or end with a weak word ("Mice have", "other people"); a full query may open with how/what/why."""
    if not 2 <= len(words) <= 8 or re.search(r"[^\w\s'-]", " ".join(words)):
        return False
    weak = WEAK if sub else FUNCTION_WORDS
    edge = weak if sub else weak - {"how", "what", "why"}
    if words[0].lower() in edge or words[-1].lower() in weak:
        return False
    return sum(w.lower() not in WEAK for w in words) >= 2


def _same_word(t: str, words: set[str]) -> bool:
    """`t` is one of `words` in another form: equal, one a 4+ letter prefix of the other ("sept", "september";
    "journal", "journaling"), or sharing a 6-letter stem ("tolerance", "tolerate"). "rhododendron" is not
    "philodendron"."""
    for w in words:
        if w == t:
            return True
        short, long_ = sorted((w, t), key=len)
        if len(short) >= 4 and long_.startswith(short):
            return True
        if len(short) >= 6 and short[:6] == long_[:6]:
            return True
    return False


def anchors_for(row: dict, queries, brand_terms: list[str], distinctive=None, unique=None,
                context: dict[str, list[str]] | None = None) -> list[str]:
    """Anchor phrases for a target, most specific first: its search queries, H1 and title as they read, then
    shorter phrases cut from the title. With `unique` (the site's other pages), a query must point at this page
    alone, and a shorter phrase must keep every word that sets the title apart (`distinctive`) and point at no
    other page: "Pink Princess" for "Philodendron Pink Princess Care", never "House Plants" for "House Plants in
    a Fish Tank". A shorter name ends where the title ends or before a page-type word ("care", "guide"); one that
    drops leading name words ("Pink Princess" without "Philodendron") is recorded in `context` with those words,
    and the fixer links it only in a paragraph that also holds one. A title cut at its colon must point at this
    page alone too. Without `unique` only title prefixes that end at a phrase boundary are cut. `queries` is one
    query or a list."""
    queries = [queries] if isinstance(queries, str) else list(queries or [])
    brand = [re.compile(r"(?<![\w])" + re.escape(b.strip()) + r"(?![\w])", re.I) for b in brand_terms if b and b.strip()]
    out: list[str] = []

    def take(cand: str) -> None:   # the site's own name is a whole word or phrase, never a letter inside a word
        if cand and cand.lower() not in (a.lower() for a in out) and not any(b.search(cand) for b in brand):
            out.append(cand)

    qs = [_phrase(q) for q in queries if q and not re.match(r"^(site|inurl|intitle):", q.strip(), re.I)]
    # a broad query the page also shows for ("spider plant" for a lookalikes page) must not become its anchor
    qs = [q for q in qs if unique is None or (unique(q) and _usable(q.split(), sub=False))]
    if distinctive is not None:
        # nor one about something else Google matched it to: every word of the query that sets a topic apart must be
        # in the page's own title, H1 or slug ("how often to water rhododendrons" is not a philodendron page)
        slug = re.sub(r"[-_/]+", " ", urlsplit(row.get("url") or "").path)
        own = set(key_terms(" ".join([row.get("title", ""), row.get("h1", ""), slug])))
        qs = [q for q in qs if all(_same_word(t, own) for t in key_terms(q) if t not in WEAK and distinctive(t))]
    heads = []
    for field in ("h1", "title"):
        full = _phrase(row.get(field, ""))
        head = _phrase(_clean_title(full))
        # a head cut at its colon ("Strength Training for Runners: …") may name another page's topic
        if head and (head == full or unique is None or unique(head)):
            heads.append(head)
    bases = qs + heads
    # "2026 Guide" or "Numerology 2026" is a title head, not a name for the page
    bases = [b for b in bases if 2 <= len(b.split()) <= 8 and _names(b) >= 2]
    for cand in bases:          # the page's own title, H1 and specific queries, as they read
        take(cand)
        bare = re.sub(r"^(the|a|an)\s+", "", cand, flags=re.I)
        if bare != cand and len(bare.split()) >= 2:
            take(bare)
    head = _clean_title(row.get("h1") or row.get("title", "")).split()
    # the words that set this page apart: every shorter anchor must keep all of them
    subject = {t for t in key_terms(" ".join(head)) if t not in WEAK and (distinctive is None or distinctive(t))}

    def keeps_subject(frag: str) -> bool:
        return bool(subject) and subject <= set(key_terms(frag))

    for n in (4, 3, 2):    # title prefixes that end where the title turns ("Snap Traps | for Mice")
        if len(head) > n:
            frag = " ".join(head[:n])
            if not (len(key_terms(frag)) >= 2 and _fragment_ok(frag, head[n])) or _code(head[n]):
                continue
            if unique is None:
                if distinctive is None or any(distinctive(t) for t in key_terms(frag)):
                    take(frag)
            elif _usable(frag.split(), sub=True) and keeps_subject(frag) and unique(frag):
                take(frag)
    if unique is not None:  # any shorter run of the title or H1 that still names this page alone
        cuts: list[tuple[str, list[str]]] = []
        soft = WEAK | BOUNDARY

        def tail_is_type(rest: list[str]) -> bool:
            """The words after a cut, up to the next joining word, say what kind of page it is: they end with a
            page-type word and the rest are the site's everyday words ("Writing Prompts", "Plant Care")."""
            tail = []
            for w in rest:
                if w.lower() in soft:
                    break
                tail.append(w.lower())
            if not tail or tail[-1] not in TYPE_WORDS:
                return False
            return all(not key_terms(w) or w in TYPE_WORDS or (distinctive is not None and not any(distinctive(t) for t in key_terms(w)))
                       for w in tail[:-1])
        for base in [_phrase(_clean_title(row.get("h1", ""))), _phrase(_clean_title(row.get("title", "")))]:
            words = base.split()
            for n in range(min(5, len(words) - 1), 1, -1):
                for i in range(len(words) - n + 1):
                    sub = words[i:i + n]
                    frag = " ".join(sub)
                    after = words[i + n] if i + n < len(words) else ""
                    # it must not stop inside the name ("Blue House" | Plants) or cut a numeral off it; it may stop
                    # before what kind of page it is ("Pink Princess" | Care, "String of Pearls" | Plant Care)
                    if after and (_code(after) or not (after.lower() in soft or tail_is_type(words[i + n:]))):
                        continue
                    if i > 0 and _code(words[i - 1]):
                        continue
                    if not (_usable(sub, sub=True) and keeps_subject(frag) and unique(frag)):
                        continue
                    # leading name words it drops ("Philodendron" | Pink Princess) must be in the same paragraph
                    dropped = [] if i == 0 or words[i - 1].lower() in soft else \
                        [w for w in words[:i] if w.lower() not in soft and key_terms(w)]
                    cuts.append((frag, dropped))
        for frag, dropped in cuts:
            before = len(out)
            take(frag)
            if len(out) > before and dropped and context is not None:
                context[frag] = dropped
    return out[:MAX_ANCHORS]


def noindex_links(inventory: dict | None) -> list[dict]:
    """Links from indexable posts to live posts the sample found noindexed (indexation's WordPress inventory): link
    equity and readers sent to pages Google is told to drop. The owner decides per group in the triage report."""
    if not inventory or inventory.get("status") != "measured":
        return []
    by_url = {norm_url(o["url"]): o for o in inventory.get("outside_urls") or []}
    out = []
    for s in inventory.get("sample") or []:
        o = by_url.get(norm_url(s["url"])) or {}
        if s.get("noindex") and o.get("inlinks"):
            out.append({"target": s["url"], "inlinks": o["inlinks"], "linked_from": o.get("linked_from", [])})
    return sorted(out, key=lambda x: -x["inlinks"])


def index_share(domain: str) -> float | None:
    from .prune import index_share as share
    return share(domain)


def low_share(domain: str) -> bool:
    """Google indexes under LOW_SHARE of the site's sitemap (data/indexation `rate`); False when unknown."""
    s = index_share(domain)
    return s is not None and s < LOW_SHARE


def site_corpus(domain: str, exclude: set[str] | frozenset = frozenset(), today: date | None = None) -> dict[str, dict] | None:
    """The fixer's corpus as its last sync cached it (aeo/corpus.py; read only): norm url -> fixer.corpus_entry of every
    post a link may go into, by fixer.site_posts' rules (not the homepage, utility or about-the-site pages, `exclude`).
    An address two cached posts share is left out (only the fixer can tell which one the live page serves). None
    without a cache, or with one older than CORPUS_MAX_AGE_DAYS."""
    from .fixer import NOT_A_LINK_SOURCE, corpus_entry
    doc = wpcorpus.load(domain)
    if not doc:
        return None
    stamp = str(doc.get("synced") or doc.get("full_sync") or "")
    try:
        synced = datetime.fromisoformat(stamp.replace("Z", "+00:00")).date()
    except ValueError:
        return None
    if (today or datetime.now(timezone.utc).date()) - synced > timedelta(days=CORPUS_MAX_AGE_DAYS):
        return None
    out: dict[str, dict] = {}
    seen: Counter = Counter()
    for e in doc["posts"].values():
        link = str((e or {}).get("link") or "")
        if not link:
            continue
        key = norm_url(link)
        seen[key] += 1
        path = urlsplit(link).path
        if path.strip("/") and not is_utility(link) and not NOT_A_LINK_SOURCE.search(path) and key not in exclude:
            out[key] = corpus_entry(e, {"paras": e.get("paras") or [], "links": e.get("links") or []})
            if "related" in e:        # a top-level paragraph for a Related line (entries cached before v8: unknown)
                out[key]["related"] = bool(e["related"])
    return {k: v for k, v in out.items() if seen[k] == 1}


def held_back(site: Site, day: date) -> set[str]:
    """Pages a link must not go to (norm urls): what prune would noindex today (its picks and the pages waiting only
    for GA4 data, the homepage navigation not read, so a wider set), pages it noindexed or is writing, and the weak
    posts of a merge that is active or planned (consolidate). Prune and merges run daily, the plan weekly."""
    from . import prune
    out: set[str] = set()
    try:
        p = prune.plan(site, day, nav_html="<html></html>")
        out |= {norm_url(x["url"]) for x in (p.get("picks") or []) + (p.get("waiting_for_ga4") or []) if x.get("url")}
    except Exception:          # a prune plan that cannot be made holds nothing back here; its records still do
        pass
    out |= prune_held(site.domain) | merge_held(site.domain)
    return out


def prune_held(domain: str) -> set[str]:
    """Pages whose newest prune record leaves them noindexed or in a write (not reverted or unpruned)."""
    from . import prune
    last: dict[str, str] = {}
    for r in prune.records(domain):
        if isinstance(r, dict) and r.get("url"):
            last[norm_url(r["url"])] = str(r.get("result") or "")
    return {k for k, res in last.items() if res in ("saving", "interrupted", "noindexed", "revert_failed", "already")}


def merge_held(domain: str) -> set[str]:
    """Weak posts of an active merge (consolidate.ACTIVE) or of one in the day's merge plan."""
    from . import consolidate
    out = {norm_url(r["url"]) for r in consolidate.records(domain)
           if isinstance(r, dict) and r.get("url") and r.get("result") in consolidate.ACTIVE}
    plan_doc = store.read_json(store.data("consolidate", "plans", f"{domain}.json"), {}) or {}
    out |= {norm_url(m["weak"]) for m in plan_doc.get("merges") or [] if isinstance(m, dict) and m.get("weak")}
    return out


def related_used(domain: str) -> set[str]:
    """Posts (norm url) that already carry an engine Related line (the fixer's log): one per post, ever."""
    from .fixer import COUNTED
    return {norm_url(str(r.get("url") or "")) for r in store.read_json(store.data("fixes", f"{domain}.json"), []) or []
            if isinstance(r, dict) and r.get("fix") == "internal_links" and r.get("how") == "related"
            and r.get("result") in COUNTED and r.get("url")}


class CorpusCheck:
    """Which cached posts could carry a link to a target: the fixer's link_job tiers, on the cached text (an anchor
    as written, another word form of it, a two-word name of the target in a strongly related post), then the Related
    fallback. Room per post: fixer.MAX_ENGINE_LINKS_PER_POST engine links, minus what the plan already gave it."""

    def __init__(self, corpus: dict[str, dict], used_related: set[str], may_source=lambda k: True):
        from . import fixer
        self.fx, self.corpus = fixer, corpus
        self.rel = fixer.Relevance(corpus)
        self.room = {k: fixer.MAX_ENGINE_LINKS_PER_POST - fixer._engine_count(e) for k, e in corpus.items()}
        self.used_related = set(used_related)
        self.may_source = may_source
        self.titles = {k: html.unescape(e["post"].get("title") or "") for k, e in corpus.items()}
        self.title_stems = {k: set(stems(t)) for k, t in self.titles.items()}
        # postings (stem -> [(post, weight)]), for _above: the same sums as Relevance.source, over the posts that share
        # a stem with the target only
        self.postings: dict[str, list[tuple[str, float]]] = {}
        for k, v in self.rel.tf.vectors.items():
            for st, x in v.items():
                self.postings.setdefault(st, []).append((k, x))
        self.maxw = {st: max(y for _, y in post) for st, post in self.postings.items()}
        self.words: dict[str, set[str]] = {}       # each post's stemmed words (from fixer._stem_flat), on first use
        self.linked = {k: {norm_url(str(l.get("href") or "")) for l in e.get("links") or []} for k, e in corpus.items()}

    def _above(self, tvec: dict[str, float], eligible: set[str], floor: float) -> dict[str, float]:
        """Exact relevance of each post in `eligible` that scores `floor` or more. Target stems are taken heaviest
        first; a source vector has unit length, so once the stems left weigh under `floor` (their norm) a post not
        reached yet cannot get there, and a reached one is finished only while its sum plus that norm can."""
        items = sorted(tvec.items(), key=lambda kv: -kv[1] * self.maxw.get(kv[0], 0.0))
        sq, ms = [0.0] * (len(items) + 1), [0.0] * (len(items) + 1)
        for i in range(len(items) - 1, -1, -1):
            sq[i] = sq[i + 1] + items[i][1] ** 2
            ms[i] = ms[i + 1] + items[i][1] * self.maxw.get(items[i][0], 0.0)
        rest = [min(math.sqrt(a), b) for a, b in zip(sq, ms)]
        sc: dict[str, float] = {}
        i = 0
        while i < len(items) and rest[i] >= floor:      # a post not reached yet may still get to floor
            st, x = items[i]
            for k, y in self.postings.get(st, ()):
                if k in eligible:
                    sc[k] = sc.get(k, 0.0) + x * y
            i += 1
        vec = self.rel.tf.vectors
        for j in range(i, len(items)):                              # only the posts already reached can
            bound = rest[j]
            sc = {k: s for k, s in sc.items() if s + bound >= floor}
            if not sc:
                break
            st, x = items[j]
            post = self.postings.get(st, ())
            if len(sc) < len(post):
                for k in sc:
                    sc[k] += x * vec[k].get(st, 0.0)
            else:
                for k, y in post:
                    if k in sc:
                        sc[k] += x * y
        return {k: s for k, s in sc.items() if s >= floor}

    def _holds(self, k: str, e: dict, padded: list[tuple[str, set[str]]]) -> bool:
        words = self.words.get(k)
        if words is None:
            words = self.words[k] = set(self.fx._stem_flat(e).split())
        return any(need <= words and p in e["sflat"] for p, need in padded)

    def check(self, target: str, title: str, anchors: list[str]) -> tuple[str, list[tuple[str, float]]]:
        """("anchor", [(source key, relevance)...] best first) or ("related", [(key, relevance)]) or ("", []).
        Cheap filters first (room, already linked, may_source, the anchor phrases in the cached text); only the posts
        left are scored."""
        fx = self.fx
        tk = norm_url(target)
        anchors = [a for a in anchors if a.strip()]
        title = _clean_space(self.titles.get(tk) or title)      # the post's own title first, as link_job takes it
        tvec = self.rel.target(tk, self.corpus.get(tk), title, anchors)
        phrases = [" ".join(a.lower().split()) for a in anchors]
        stem_phrases = [" ".join(stems(a)) for a in anchors if len(a.split()) >= 2]
        pairs = bigrams(anchors + [title], title, (), owned=[s for k, s in self.title_stems.items() if k != tk])
        pair_stems = [" ".join(stems(p)) for p in pairs]
        cands = [k for k in self.corpus if k != tk and self.room.get(k, 0) > 0 and tk not in self.linked[k]
                 and self.may_source(k)]
        hits = []
        # fixer._may_hold's test, with the padded stem phrases built once per target rather than once per post
        # (a padded stem phrase can be in the text only if each of its stems is one of the post's words: checked first)
        spad = [(f" {p} ", set(p.split())) for p in stem_phrases]
        ppad = [(f" {p} ", set(p.split())) for p in pair_stems]
        for k in cands:
            e = self.corpus[k]
            flat = e.get("flat") or ""
            if any(ph in flat for ph in phrases) or (spad and self._holds(k, e, spad)):
                hits.append((k, self.rel.source(k, tvec)))
            elif ppad and self._holds(k, e, ppad):
                # a two-word name of the target counts only in a strongly related post
                sc = self.rel.source(k, tvec)
                if sc >= fx.STRONG:
                    hits.append((k, sc))
        if hits:
            hits.sort(key=lambda h: -h[1])
            self.room[hits[0][0]] -= 1
            return "anchor", hits[:SOURCES_PER_TARGET]
        eligible = {k for k in cands if k not in self.used_related and self.corpus[k].get("related", True)}
        found = self._above(tvec, eligible, fx.RELATED_MIN) if eligible else {}
        if found:
            best = max(found.items(), key=lambda kv: kv[1])
            self.room[best[0]] -= 1
            self.used_related.add(best[0])
            return "related", [best]
        return "", []


def _clean_space(s: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html.unescape(s)).split())


def internal_pagerank(pages: dict[str, dict], damping: float = 0.85, iterations: int = 15) -> dict[str, float]:
    """Iterative Internal PageRank across the site's crawled content link graph (never `related_links` chrome).
    Normalized so the highest-authority hub scores 1.0 (0.0 when empty)."""
    nodes = list(pages.keys())
    n = len(nodes)
    if n == 0:
        return {}
    by_norm = {norm_url(k): k for k in nodes}
    out_edges: dict[str, list[str]] = {}
    for k, r in pages.items():
        # R5: editorial body `links` only, never related-post plugin chrome
        seen: set[str] = set()
        targets: list[str] = []
        for u in (r.get("links") or []):
            if not u:
                continue
            tgt = by_norm.get(norm_url(u))
            if tgt and tgt != k and tgt not in seen:
                seen.add(tgt)
                targets.append(tgt)
        out_edges[k] = targets
    rank = {k: 1.0 / n for k in nodes}
    base = (1.0 - damping) / n
    for _ in range(iterations):
        dangling = sum(rank[k] for k in nodes if not out_edges[k])
        nxt = {k: base + damping * dangling / n for k in nodes}
        for k, targets in out_edges.items():
            if targets:
                share = damping * rank[k] / len(targets)
                for t in targets:
                    nxt[t] += share
        rank = nxt
    peak = max(rank.values(), default=0.0)
    return {k: round(v / peak, 4) if peak > 0 else 0.0 for k, v in rank.items()}


def plan(site: Site, audit_rows: dict, sd, index_state: dict, gsc_state: dict, opp_state: dict,
         inventory: dict | None = None, stale_keys: set[str] | frozenset = frozenset(),
         corpus: dict[str, dict] | None = None, used_related: set[str] | frozenset = frozenset(),
         share: float | None = None, sitemap: set[str] | None = None, held: set[str] | frozenset = frozenset(),
         priority: dict[str, dict] | None = None) -> dict:
    """`stale_keys`: inspection rows for URLs out of the sitemap (searchdata.stale_index_keys), left out. On a site
    the indexation check found suppressed, a link counts only from a source that already has value (indexed in
    Google, or Google or Bing clicks or impressions): links between unindexed pages do nothing there.
    `corpus` (site_corpus): plan only targets some post can carry (CorpusCheck); `used_related`: posts with a Related
    line already. `share`: the site's Google index share; under LOW_SHARE every indexable article of `sitemap` (norm
    urls; all audit rows when None) that Google has not indexed is a candidate, and the corpus plan holds up to
    MAX_TARGETS_LOW_SHARE targets. `held` (held_back): never a target."""
    pages = {k: r for k, r in audit_rows.items() if r.get("status") == 200 and not is_utility(r.get("url", ""))}
    if not pages:
        return {}
    index = {k: r for k, r in sd.index.items() if k not in stale_keys}
    indexed = {k for k, r in index.items() if bucket(r) == "indexed"}
    # noindex, 404, redirect: never a link target, unless today's crawl shows Google's verdict is outdated
    stale = {norm_url(p["url"]) for p in (index_state or {}).get("pages", []) if p.get("bucket") == "stale"}
    rejected = {k for k, r in index.items() if bucket(r) == "technical" and k not in stale}
    suppressed = bool(((index_state or {}).get("suppression") or {}).get("suppressed"))
    names = sorted({n.lower() for n in [*site.brand_names, *site.brand_terms, site.domain] if n and n.strip()}, key=len, reverse=True)
    brand_re = re.compile("|".join(r"(?<![\w])" + re.escape(n) + r"(?![\w])" for n in names), re.I) if names else None

    def num(v) -> float:
        try:
            return float(v or 0)
        except (TypeError, ValueError):
            return 0.0

    pr = internal_pagerank(pages)

    def strength(k: str) -> float:
        g, b = sd.pages.get(k) or {}, sd.bing_pages.get(k) or {}
        return (3 * (num(g.get("clicks")) + num(b.get("clicks"))) + (num(g.get("impressions")) + num(b.get("impressions"))) / 50
                + (2 if k in indexed else 0) + 1.5 * pr.get(k, 0.0))

    def has_value(k: str) -> bool:
        g, b = sd.pages.get(k) or {}, sd.bing_pages.get(k) or {}
        return k in indexed or num(g.get("clicks")) + num(g.get("impressions")) + num(b.get("clicks")) + num(b.get("impressions")) > 0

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
        if k in pages and k not in targets and k not in rejected and k not in held:
            targets[k] = {"reason": reason, "value": value}

    def linkable(k: str) -> bool:
        """The audit gates of the not-indexed paths below (v22 review): an article the crawl measured at
        SITEMAP_MIN_WORDS+ words, with no noindex, canonical-elsewhere or thin finding. A thin page needs content first
        (recovery's refresh repair), not links."""
        r = pages.get(k) or {}
        codes = {i.get("code") for i in r.get("issues") or [] if isinstance(i, dict)}
        return (r.get("kind") == "article" and num(r.get("words")) >= SITEMAP_MIN_WORDS
                and not codes & {"noindex", "canonical_elsewhere", "thin"})

    # v22 (C32.C): the recovery cohort's URLs whose root cause is a discovery or crawl-priority one go first, under the
    # same gates as every target (a page the crawl knows, not rejected, not held back for prune or merge) and the
    # audit gates of the not-indexed paths (linkable)
    for k, t in (priority or {}).items():
        if linkable(k):
            add(k, t["reason"], t["value"])
    for p in (index_state or {}).get("pages", []):
        # a stale verdict (Google last saw noindex or an error; the page is fine now) is a target whatever its length:
        # a link from an indexed page is how it gets recrawled, and no date is ever moved for it (C24.I)
        if p.get("bucket") == "stale" or (p.get("bucket") in ("discovered", "unknown", "crawled") and (p.get("words") or 0) >= 400):
            add(norm_url(p["url"]), f"not indexed ({p['bucket']})", p.get("est_clicks", 1.0))
    for it in (gsc_state or {}).get("items", []):   # a finding held for a core update is not a reason to link (gsc.py)
        if it.get("type") in ("page1_opportunity", "rising_query") and it.get("page") and not it.get("held"):
            add(norm_url(it["page"]), f"{it['type'].replace('_', ' ')}: \"{it['query']}\"", it.get("est_clicks", 1.0))
    for it in (opp_state or {}).get("items", []):
        if it.get("type") == "striking" and it.get("page"):
            add(norm_url(it["page"]), f"striking distance: \"{it['query']}\" at {it.get('position', 0):.0f}", it.get("impact", 1.0))
    for k, r in pages.items():
        if r.get("inlinks") == 0 and r.get("kind") == "article":
            add(k, "orphan: no internal links", 1.0)
    low = share is not None and share < LOW_SHARE
    expanded = 0
    if low:   # Google indexes under half the site: every indexable sitemap article it has not indexed is worth a link
        for k, r in pages.items():
            codes = {i.get("code") for i in r.get("issues") or [] if isinstance(i, dict)}
            if (r.get("kind") == "article" and k not in indexed and k not in targets and (sitemap is None or k in sitemap)
                    and not codes & {"noindex", "canonical_elsewhere", "thin"} and num(r.get("words")) >= SITEMAP_MIN_WORDS):
                add(k, "not indexed (in the sitemap)", 0.2 + strength(k) / 100)
                expanded += k in targets

    def owners(phrase: str) -> set[str]:
        t = set(key_terms(phrase))
        return {pk for pk, ts in page_terms.items() if t <= ts}

    ranked = sorted(targets.items(), key=lambda kv: -kv[1]["value"])
    cap = MAX_TARGETS_LOW_SHARE if low and corpus is not None else MAX_TARGETS
    if corpus is None:
        ranked = ranked[:MAX_TARGETS]
        check = None
    else:   # on a suppressed site only a post with value carries the link (the rule above, for the corpus too)
        check = CorpusCheck(corpus, set(used_related), may_source=(lambda sk: has_value(sk) and sk not in rejected)
                            if suppressed else (lambda sk: sk not in rejected))
    used = Counter()
    out, later = [], []
    stopped = no_anchor = checked = 0
    for k, t in ranked:
        if len(out) + len(later) >= cap:
            break
        row = pages[k]
        bq = [r for r in sd.bing_page_queries if norm_url(r.get("page", "")) == k]
        qrows = sorted(sd.queries_for(row["url"]) + bq, key=lambda r: (-num(r.get("impressions")), -num(r.get("clicks"))))
        queries = list(dict.fromkeys(r["query"] for r in qrows if r.get("query")))[:QUERIES_PER_TARGET]
        q = queries[0] if queries else ""
        tt = terms(row, q)
        if len(tt) < 2:
            continue
        cands: list[dict] = []
        if check is not None:
            needs: dict[str, list[str]] = {}
            anchors = anchors_for(row, queries, site.brand_names + site.brand_terms, distinctive,
                                  unique=lambda ph, k=k: owners(ph) <= {k} and set(key_terms(ph)) <= terms(row, " ".join(queries)),
                                  context=needs)
            if not anchors:
                continue
            checked += 1
            how, found = check.check(row["url"], row.get("title", ""), anchors)
            if not how:
                no_anchor += 1
                continue
            cands = [{"url": corpus[sk]["post"]["link"], "title": _clean_space(corpus[sk]["post"].get("title") or ""),
                      "relevance": round(sc, 2), "strength": round(strength(sk), 1),
                      "pagerank": pr.get(sk, 0.0), "score": round(sc * (1 + strength(sk)), 3)}
                     for sk, sc in found]
            reason = t["reason"]
            if suppressed and reason.startswith("not indexed"):
                reason += " · for Bing and readers: Google suppresses the site, so this does not get it indexed"
            (out if how == "anchor" else later).append(
                {"target": row["url"], "title": row.get("title", ""), "reason": reason, "how": how,
                 "est_clicks": round(t["value"], 1) if not suppressed and t["reason"] != "not indexed (in the sitemap)" else 0.0,
                 "anchors": anchors, "context": {a: w for a, w in needs.items() if a in anchors}, "sources": cands})
            continue
        t_weight = sum(idf(x) for x in tt)
        # the target's subject (title head and top query), so pages that only share aspects like "soil" don't match
        subject = {x for x in set(key_terms(_clean_title(row.get("h1") or row.get("title", "")))) | set(key_terms(q)) if distinctive(x)} & tt
        s_weight = sum(idf(x) for x in subject)
        for sk, sr in pages.items():
            if sk == k or k in set(sr.get("links") or []) or used[sk] >= MAX_PER_SOURCE:
                continue
            if not urlsplit(sr["url"]).path.strip("/"):   # the homepage is not a WordPress post the fixer can edit
                continue
            # Google rejected it (noindex, 404, redirect): no source. Not yet indexed is fine: Googlebot still
            # crawls it, Bing may index it (on some sites Bing sends most of the clicks) and readers follow it.
            if sk in rejected:
                continue
            if suppressed and not has_value(sk):   # Google ignores it and no reader or Bing searcher arrives there
                continue
            shared = tt & page_terms[sk]
            hit = shared & subject
            if not hit or sum(idf(x) for x in hit) < 0.5 * s_weight:   # the source must share the subject, not one stray word
                continue
            rel = sum(idf(x) for x in shared) / t_weight if t_weight else 0
            if rel < 0.3:
                continue
            cands.append({"url": sr["url"], "title": sr.get("title", ""), "relevance": round(rel, 2),
                          "strength": round(strength(sk), 1), "pagerank": pr.get(sk, 0.0),
                          "score": round(rel * (1 + strength(sk)), 3)})
        cands.sort(key=lambda c: -c["score"])
        cands = cands[:SOURCES_PER_TARGET]
        if suppressed and not cands:   # no source with value: nothing a link would do here
            stopped += 1
            continue
        needs: dict[str, list[str]] = {}
        anchors = anchors_for(row, queries, site.brand_names + site.brand_terms, distinctive,
                              unique=lambda ph, k=k: owners(ph) <= {k} and set(key_terms(ph)) <= terms(row, " ".join(queries)),
                              context=needs)
        if not anchors:
            continue
        for c in cands:
            used[norm_url(c["url"])] += 1
        reason = t["reason"]
        if suppressed and reason.startswith("not indexed"):
            reason += " · for Bing and readers: Google suppresses the site, so this does not get it indexed"
        out.append({"target": row["url"], "title": row.get("title", ""), "reason": reason,
                    "est_clicks": round(t["value"], 1) if not suppressed else 0.0,
                    "anchors": anchors, "context": {a: w for a, w in needs.items() if a in anchors}, "sources": cands})
    orphans = sum(1 for r in pages.values() if r.get("inlinks") == 0 and r.get("kind") == "article")
    top_hubs = [{"url": pages[k]["url"], "pagerank": score, "inlinks": int(pages[k].get("inlinks") or 0)}
                for k, score in sorted(pr.items(), key=lambda kv: -kv[1])[:10]]
    res = {"suggestions": out + later, "targets": len(targets), "orphans": orphans, "suppressed": suppressed,
           "stopped": stopped, "noindex_links": noindex_links(inventory), "top_hubs": top_hubs}
    if check is not None:
        res.update(corpus=len(corpus), checked=checked, no_anchor=no_anchor, anchor=len(out), related=len(later), cap=cap)
    if low:
        res.update(low_share=True, expanded=expanded)
    if held:
        res["held_back"] = len(set(held) & set(pages))
    return res


def _recovery_targets(site: Site, day: date) -> dict[str, dict]:
    """v22 (C32.C): recovery.link_targets, or {} when the cohort cannot be read (reported, never a stop)."""
    try:
        from .. import recovery
        return recovery.link_targets(site, day)
    except Exception as exc:  # noqa: BLE001
        print(f"[{site.domain}] links: recovery targets not read ({type(exc).__name__})", flush=True)
        return {}


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    if not audit_rows:
        store.log_run("links", site.domain, "no page audit yet (run the crawler first)", day)
        return {"suggestions": 0}
    sd = load_search(site.domain)
    index_state = store.read_json(store.data("indexation", f"{site.domain}.json"), {}) or {}
    stale = {norm_url(p["url"]) for p in index_state.get("pages", []) if p.get("bucket") == "stale"}
    rejected = {k for k, r in sd.index.items() if bucket(r) == "technical" and k not in stale}
    corpus = site_corpus(site.domain, exclude=rejected, today=day)
    sm = (store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}).get("sitemap_urls")
    res = plan(site, audit_rows, sd, index_state,
               store.read_json(store.data("gsc", f"{site.domain}.json"), {}) or {},
               store.read_json(store.data("opportunities", f"{site.domain}.json"), {}) or {},
               inventory=store.read_json(store.data("indexation", "inventory", f"{site.domain}.json"), None),
               stale_keys=stale_index_keys(site.domain), corpus=corpus, used_related=related_used(site.domain),
               share=index_share(site.domain), sitemap={norm_url(u) for u in sm} if sm else None, held=held_back(site, day),
               priority=_recovery_targets(site, day))
    if not res:
        return {"suggestions": 0}
    sug = res["suggestions"]
    store.write_json(store.data("links", f"{site.domain}.json"), {"updated": str(day), **res})
    auto = "internal_links" in ctx.cfg.fixes_for(site)
    current = []
    if sug:
        total = sum(s["est_clicks"] for s in sug)
        text = (f"add internal links to {len(sug)} pages that need them (plan: data/links/{site.domain}.json)"
                + (" · the fixer adds them where the anchor already appears" if auto else ""))
        store.add_action(site.domain, text, "links", "agent",
                         evidence=f"{sum(1 for s in sug if s['reason'].startswith('not indexed'))} not indexed · {res['orphans']} orphans",
                         impact=total, when=day, key="links-plan")
        current = store.action_keys(text, "links-plan")
    lines = ["*Do next*"]
    for n, s in enumerate(sug[:3], 1):
        frm = urlsplit(s["sources"][0]["url"]).path if s["sources"] else "any post that mentions it"
        lines.append(f"{n}. agent: link {urlsplit(s['target']).path} from {frm} (anchor \"{(s['anchors'] or ['its topic'])[0]}\") · {s['reason']}")
    if len(lines) == 1:
        lines.append("1. no internal links needed this week")
    lines.append(f"*Internal links — {store.fmt_short(day)}* · {len(sug)} pages to link · {res['orphans']} orphans"
                 + (" · auto-fix on" if auto else ""))
    if res.get("corpus") is not None:
        lines.append(f"Checked against {res['corpus']} published posts: {res['anchor']} targets have an anchor phrase in a post, "
                     f"{res['related']} get a Related line, {res['no_anchor']} have neither and wait"
                     + (f" · index share under {LOW_SHARE:.0%}: up to {res['cap']} targets" if res.get("low_share") else "")
                     + (" · Google suppresses this site: only posts with Google or Bing value count" if res.get("suppressed") else ""))
    elif res.get("suppressed"):
        lines.append(f"Google suppresses this site: links only from pages with Google or Bing value; {res['stopped']} targets "
                     "stopped (every candidate source was unindexed with no traffic)")
    nl = res.get("noindex_links") or []
    if nl:
        lines.append(f"{sum(x['inlinks'] for x in nl)} links from indexable pages point at {len(nl)} sampled noindexed posts, e.g. "
                     + ", ".join(f"{urlsplit(x['target']).path} ({x['inlinks']})" for x in nl[:2]) + " · owner decides in triage")
    lines.append(f"Plan → {ctx.link(f'data/links/{site.domain}.json')}")
    # the whole plan was recomputed: an open plan action with nothing left to link is done (C6)
    return {"suggestions": len(sug), "orphans": res["orphans"], "current_keys": {"links": current},
            "post": publish(ctx, "links", site, lines)}
