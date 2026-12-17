"""Engine-written SEO titles and meta descriptions (auto_fix kinds `seo_title` and `seo_description`).

Owner decision (2026-12-08): edits that add no new facts publish on their own. A title or description built only from
the page's own words is such an edit; one that would need a new fact is never written. Each kind has its own switch
(auto_fix, the dashboard's fix switches), its own daily cap (sites.yaml `seo_title.daily_cap`,
`seo_description.daily_cap`, default DAILY_CAP pages a site a day) and the reasons it acts on (`<kind>.reasons`,
kind_reasons; default all).

Which pages (candidates, Search Console page x query data in data/search, the crawler's audit in data/audit).
no_query and ctr need MIN_PAGE_IMPRESSIONS+ non-branded impressions at measured positions behind them; missing and
truncated (a defect on any page Google shows) need MIN_SEEN_IMPRESSIONS+ page-level Search Console impressions in the
28-day window or an indexed URL Inspection verdict (v15, C25.3).
  ctr         ctr_model / ctr_verdict: MIN_CTR_IMPRESSIONS+ such impressions, clicks under CTR_GAP_SHARE of the
              expected, MIN_GAP_CLICKS+ short and Poisson P(X <= clicks | expected) under CTR_P. Expected: the
              industry curve (gsc.curve, at the exact position) times the site's own non-branded clicks / curve-
              expected clicks, shrunk toward 1 by SITE_PRIOR_CLICKS, at most 1, computed without the page itself. A
              site with under MIN_SITE_CLICKS such clicks gets no verdict (suppression or a young site, not a snippet).
  missing     the page serves no title (or only the site name) or no meta description.
  truncated   the served title is over TITLE_MAX characters only by its brand suffix; the description ends in an
              ellipsis (a hand-set one over fixer.DESC_MAX is meta_trim's).
  no_query    the field does not hold every word of the page's main query: its top non-branded query in positions
              1-MAX_POSITION with MIN_QUERY_IMPRESSIONS+ impressions and 2+ content words (_branded: a brand as a
              whole word). A title never for a query that is the main query of two pages.
Left out: anything not a 200, indexable article of the site, a page about the site, a utility or listing page
(_about_site: prune.TRUST, prune.UTILITY_TYPES, NOT_TOPIC), a page in a prune or consolidate record or plan that is
not undone (_active_elsewhere), a page with an open or recent refresh (refresh._busy: a refresh may set the title), a
page the owner gave a title or description (`aeo decide seo_meta`, any seo_meta or seo_meta_revert record, a pending
seo_meta decision), a page where this kind was written within REEDIT_DAYS or ever reverted, a post this engine
(fixer.OWN_HELD) or a sibling saved within fixer.EDIT_HOLD_DAYS, and a page the live re-read finds noindex.

What is written (compose_title, compose_description; deterministic first, no AI needed):
  title        with no_query, never on a YMYL or product page: the query's words as an H1-H3 heading or a page
               sentence with no negation, myth, claim or hearsay writes them (supported_phrase; from a question
               only the whole question with its "?"; capitals not kept), leading the current title or its leading
               part (the current title always stays), keeping the brand suffix when it is the site's pattern; with
               truncated alone: only a brand suffix the site does not use consistently goes; with missing: the H1
               with the suffix. At most TITLE_MAX characters, at least TITLE_MIN.
  description  the page's own first answer-like sentence(s) of running text (answer_sentences: never a callout,
               quote, table, box, list, shortcode paragraph, "[" text or the engine's own answer or summary) about
               the page's topic (_on_topic), never a disclaimer, disclosure, author line, breadcrumb or a sentence
               that reports or refutes a claim; whole, preferring the first one holding the main query, a second
               adjacent sentence when it fits; over DESC_CAP it is cut at a clause end that drops no qualifier.
  AI           with a drafting provider (aeo/llm.py), on pages that are neither YMYL nor product pages
               (tier_a.is_ymyl / is_product), the model proposes first (AI_TRIES a site a run); its text is used
               only when it passes the same checks, else the deterministic text is.
Every text passes grounding_problem: no markup or ellipsis, no first person and no year the current field lacks,
tier_a.fact_problem and tier_a._new_facts (every word, number, quantity, name and claim word on the page), and each
description sentence restates one page sentence or two adjacent ones with the same polarity (tier_a._span_problem),
each title part a heading, a part of the current title or a plain page sentence (a question only as asked). No
page's text equals or nearly equals another page's on the site, and no two titles lead with the same phrase (_clash).

Every write: the switch, the site not paused, no Google update hold (refresh.hold / updates.evaluation_hold), the
action-plan check (fixer.validate_plan, fail closed), the helper with seo_meta and keep_modified (never a date
move: without them nothing is written), the live page answering 200 before, a JSON backup of the fields
(backups/<domain>/<id>-<day>-seo_auto.json), the records written `saving` before the write, one write through the
helper for the page's kinds, then a cache-busted live re-check: a page that stops answering 200 gets its fields
restored at once (result `reverted`); otherwise live / saved / unverified (fixer.judge). One record per kind in
data/fixes/<domain>.json (fix seo_title / seo_description: before, after, reasons, query, how, backup), measured by
impact.py like any fix. `aeo decide seo_meta_revert <url>` restores the fields that still hold the engine's text
(seo_meta.revert), and the page is never written again by this module after that. The run's picks and skips:
data/seo_auto/<domain>.json; a dry run without the login lists nothing for a site that cannot apply (public_ready).
"""
from __future__ import annotations

import html as H
import json
import re
import time
from collections import Counter
from datetime import date, timedelta

from .. import store
from ..sharedlocks import restoring
from ..config import Site, norm_url
from ..http import fetch, fetch_as, is_challenge
from . import Ctx

KINDS = ("seo_title", "seo_description")
FIELD = {"seo_title": "title", "seo_description": "description"}
DAILY_CAP = 5                    # pages a site a day, per kind
REEDIT_DAYS = 90                 # a page's field written by this module is not written again for this long
AI_TRIES = 6                     # AI proposals asked per site per run, at most
MAX_POSITION = 20
MIN_CTR_IMPRESSIONS = 100        # non-branded impressions at measured positions 1-MAX_POSITION over 28 days behind a verdict
CTR_GAP_SHARE = 0.5              # CTR under this share of what the positions earn is "well below"
MIN_GAP_CLICKS = 2.0             # ...and at least this many clicks short over 28 days
CTR_P = 0.05                     # ...and so few clicks that P(X <= clicks | Poisson(expected)) is under this
SITE_PRIOR_CLICKS = 20.0         # shrinkage of the site's own clicks/expected ratio toward the industry curve (1.0)
MIN_SITE_CLICKS = 5              # non-branded clicks site-wide in positions 1-20 under this: suppression, no CTR verdict
MIN_QUERY_IMPRESSIONS = 10       # the main query's impressions over 28 days, at least
MIN_PAGE_IMPRESSIONS = 50        # no_query and ctr need this many measured non-branded impressions behind them
# v15 (C25.3): a field missing or cut off is a defect on any page Google shows or keeps: at least this many page-level
# Search Console impressions in the 28-day window (gsc_pages.csv), or an indexed URL Inspection verdict
MIN_SEEN_IMPRESSIONS = 1
TITLE_MAX, TITLE_MIN = 60, 20
DESC_MIN = 70
DESC_CAP = 155                   # fixer.DESC_CUT: what is written; a 156-160 character sentence is cut at a clause end
NEAR_SAME = 0.9                  # difflib ratio at or over this to another page's title / description: not written
RECHECK_WAIT = 3
ATTEMPTS = ("saving", "live", "saved", "unverified", "unconfirmed", "reverted", "revert_failed", "interrupted", "error")
SEPARATORS = (" | ", " - ", " – ", " — ", " · ", " :: ", " / ")
SMALL = {"a", "an", "the", "and", "or", "nor", "but", "for", "to", "of", "in", "on", "at", "by", "with", "vs", "vs.",
         "from", "as", "per", "via", "into"}
YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
ELLIPSIS = re.compile(r"(\.\.\.|…)\s*$")
FILLER = re.compile(r"^(?:in this (?:article|guide|post|review|piece)|welcome\b|let'?s\b|let me\b|have you ever|are you\b|"
                    r"if you'?re\b|so,|well,|disclosure|as an amazon|this (?:post|article|page) (?:may )?contains?|"
                    r"affiliate|table of contents|(?:last )?updated\b|written by|by\s|click|read on|keep reading|"
                    r"scroll|today,? we|hey\b|hi\b|quick answer|short answer|tl;?dr|note:)", re.I)
# a sentence that leans on the one before, or a list item, not a statement: "Whether dimensions ... match the dog."
FRAGMENT = re.compile(r"^(?:whether|and|but|or|nor|which|plus|also|then|so|because|although|though|while|such as|"
                      r"including|this|that|these|those|it|they|its)\b", re.I)
CALL_TO_ACTION = re.compile(r"\b(?:click|read more|check out|buy now|shop now|sign up|subscribe|download|learn more|bookmark|"
                            r"see below|below|above|this (?:article|guide|post)|we'll|you'll learn)\b", re.I)
# a sentence that reports or refutes a claim rather than making it: never a source for a title or description
REFUTE = re.compile(r"\b(?:myths?|misconceptions?|false|untrue|debunk\w*|so-called|supposedly|allegedly|rumou?rs?|"
                    r"claims?|claimed|according to|believe[sd]?|think|thinks|says?|said|forums?|hoax|scam)\b|\?", re.I)
DISCLAIMER = re.compile(r"\b(?:cannot replace|can't replace|not (?:a )?substitute|no substitute|consult\w*|informational "
                        r"purposes|educational purposes|not (?:medical|legal|financial|veterinary) advice|individual "
                        r"(?:results|fit|needs) var\w*|results (?:may )?vary|at no (?:extra )?cost to you|commission|"
                        r"cookies?|privacy|terms of|all rights reserved|copyright)\b", re.I)
BIO = re.compile(r"^[A-Z][a-z]+(?: [A-Z]\.)? [A-Z][a-z'-]+ (?:is|has been|was|has)\b")
CRUMB = re.compile(r"[»›→]|\s>\s")
# pages that are about the site, not a topic searchers came for (with prune.TRUST and prune.UTILITY_TYPES)
NOT_TOPIC = re.compile(r"/(faqs?|blog|news|methodology|review-methodology|how-we-test|how-we-review|start-here|resources|"
                       r"categor(?:y|ies)|tags?|archives?|page)(/|$)", re.I)
ENGINE_CLASS = re.compile(r"""class=["'][^"']*\baeo-|"className":"[^"]*\baeo-""")
NAV_WORDS = {"com", "site", "website", "blog", "review", "reviews", "login", "app", "reddit", "net", "org", "www"}


# ---------------- small text helpers ----------------

def _plain(s) -> str:
    from .refresh import norm_text
    return norm_text(str(s or ""))


def _clean(s) -> str:
    """Text as the page shows it (entities decoded, whitespace collapsed), its dashes and quotes kept: for writing."""
    import html
    return re.sub(r"\s+", " ", html.unescape(str(s or ""))).strip()


def _words(text: str) -> list[str]:
    from .tier_a import _content
    return _content(_plain(text))


def _stemset(text: str) -> set[str]:
    from .tier_a import _stems
    return _stems(_plain(text))


def has_query(text: str, query: str) -> bool:
    """Every content word of the query is in the text (lemmatised: "traps" matches "trap")."""
    from .tier_a import _stem
    have = _stemset(text)
    words = _words(query)
    return bool(words) and all(w in have or _stem(w) in have for w in words)


def _branded(query: str, site: Site) -> bool:
    """A brand search: the brand written as one word ("plantastichaven", "outdoormisting", the domain's name) or an
    owner-set brand term anywhere in the query as a whole word; a brand written as words ("outdoor misting", "efficient
    gpt prompts", which are also ordinary searches) only as the whole query or with navigational words ("com", "site",
    "reviews", "login")."""
    q = re.sub(r"[^a-z0-9]+", " ", query.lower()).strip()
    toks = q.split()
    names = [str(x or "") for x in [*site.brand_names, site.name, site.domain.split(".")[0]]]
    one_word = {re.sub(r"[^a-z0-9]+", "", n.lower()) for n in names}
    terms = {re.sub(r"[^a-z0-9]+", " ", str(t).lower()).strip() for t in getattr(site, "brand_terms", []) or []}
    if any(len(w) >= 4 and w in toks for w in one_word) or "".join(toks) in one_word:
        return True
    if any(t and re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", q) for t in terms):
        return True
    for n in names:
        phrase = re.sub(r"[^a-z0-9]+", " ", n.lower()).strip()
        if len(phrase.split()) < 2:
            continue
        for rest in (q[len(phrase):] if q.startswith(phrase) else None, q[: -len(phrase)] if q.endswith(phrase) else None):
            if rest is not None and set(rest.split()) <= NAV_WORDS:
                return True
    return False


def trailing_brand(title: str, site: Site) -> str:
    """The brand suffix the title ends with (" | PlantasticHaven", " - Mice Gone Guide"), as written; "" when none."""
    t = _clean(title)
    low = t.lower()
    for n in sorted({str(x) for x in [*site.brand_names, site.name] if x}, key=len, reverse=True):
        for sep in SEPARATORS:
            if low.endswith((sep + n).lower()) and len(t) > len(sep + n):
                return t[-len(sep) - len(n):]
    return ""


def brand_suffix(titles: list[str], site: Site) -> str:
    """The brand suffix the site's titles end with most often (" | PlantasticHaven"), as they write it, when at least
    half of them (and 3 or more) carry one; "" otherwise."""
    titles = [t for t in (_clean(t) for t in titles) if t]
    seen = Counter(s for s in (trailing_brand(t, site) for t in titles) if s)
    if not seen:
        return ""
    suffix, _ = seen.most_common(1)[0]
    n = sum(seen.values())
    return suffix if n >= 3 and n * 2 >= len(titles) else ""


def _title_style(text: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z][\w'’-]*", text) if len(w) >= 4]
    if not words:
        return "title"
    return "title" if sum(w[0].isupper() for w in words) >= 0.7 * len(words) else "sentence"


def _cased(phrase: str, style: str) -> str:
    """The page's own phrase in the site's title style; words with capitals inside (ChatGPT, iPhone) as written."""
    out = []
    for i, w in enumerate(phrase.split()):
        if any(c.isupper() for c in w[1:]) or not w[:1].isalpha():
            out.append(w)
        elif style == "title" and (i == 0 or w.lower() not in SMALL):
            out.append(w[:1].upper() + w[1:])
        elif i == 0:
            out.append(w[:1].upper() + w[1:])
        else:
            out.append(w)
    return " ".join(out)


def _claims(sentence: str) -> bool:
    """The sentence states something plainly: no negation, no question, no myth, claim or hearsay it reports."""
    from .tier_a import NEGATION_ANY
    return not NEGATION_ANY.search(sentence) and not REFUTE.search(sentence)


def _source_sentences(sources: list[str]) -> list[str]:
    """Each source (a heading is one) as its sentences, plain; a block or heading never run into the next."""
    out = []
    for src in sources:
        out += _page_sentences(src)
    return out


def supported_phrase(query: str, sources: list[str]) -> str:
    """The query's words, in its order, as one of `sources` (the H1, H2/H3 headings, page text) writes them: that exact
    text, or "" when no source has them together (so the title never words the query in a way the page does not).
    Only from a heading or sentence that states it plainly (_claims: no negation, myth, claim it reports); from a
    question, the whole question with its "?" (at most 10 words), never the question turned into a statement. A
    phrase the page writes in capitals goes in lower case (the title style then cases it)."""
    words = re.findall(r"[a-z0-9][a-z0-9'’]*", query.lower())
    if len(words) < 2:
        return ""
    pat = re.compile(r"(?<![\w'’-])" + r"[\s\-–]+".join(re.escape(w) for w in words) + r"(?![\w'’-])", re.I)
    for sent in _source_sentences(sources):
        m = pat.search(sent)
        if not m:
            continue
        from .tier_a import NEGATION_ANY
        if sent.rstrip().endswith("?"):
            if NEGATION_ANY.search(sent) or REFUTE.search(sent.replace("?", "")) or len(sent.split()) > 10:
                continue
            phrase = sent.strip()
        elif _claims(sent):
            phrase = m.group(0)
        else:
            continue
        return phrase.lower() if phrase.upper() == phrase else phrase
    return ""


def _segments(core: str) -> list[str]:
    """The title's leading parts at its separators: "A: B - C" -> ["A", "A: B", "A: B - C"]."""
    cuts = [m.start() for m in re.finditer(r":\s|\s[|\-–—·]\s|\s\(", core)]
    return [core[:c].rstrip(" :|-–—·(") for c in cuts if c > 0] + [core]


def _parts(title: str) -> list[str]:
    """The title's parts between separators: "A: B - C" -> ["A", "B", "C"]; a question keeps its "?"."""
    return [p.strip(" :|-–—·()") for p in re.split(r":\s|\s[|\-–—·]\s|\?\s+|\s\(|\)", title) if p.strip(" :|-–—·()")]


# ---------------- the no-new-facts check ----------------

def _page_sentences(page: str) -> list[str]:
    """The page text's sentences, a heading or block never run into the next one (refresh.page_text puts blocks on
    their own lines, headings as "## ...")."""
    from .tier_a import sentences
    out = []
    for line in re.split(r"\n+", str(page or "")):
        t = _plain(line.lstrip("#>*- ").strip())
        out += [t[a:z].strip() for a, z in sentences(t)] if t else []
    return [x for x in out if x]


def _spans(sents: list[str]) -> list[str]:
    """Page sentences and adjacent pairs a text may restate: none that reports, refutes or asks (REFUTE)."""
    spans = sents + [f"{a} {b}" for a, b in zip(sents, sents[1:])]
    return [x for x in spans if not REFUTE.search(x)]


def _restates(piece: str, spans: list[str]) -> str:
    """'' when `piece` says what one of `spans` says (tier_a._span_problem: its content words there in that order,
    each negation on the same word, numbers between the same words, no modal or claim word the span lacks)."""
    from .tier_a import _span_problem, _tokens
    words = {v for k, v in _tokens(piece) if k == "word"}
    if not words:
        return ""
    closest = ""
    for sp in spans:
        have = {v for k, v in _tokens(sp) if k == "word"}
        if not words <= have:
            continue
        why = _span_problem(piece, sp, set())
        if not why:
            return ""
        closest = closest or why
    return f"{closest or 'no heading or page sentence says this'} (in {piece[:60]!r})"


def _title_facts(s: str, hay: str) -> str:
    """tier_a.fact_problem for a title: Title Case capitalises ordinary words, so only a word with a capital inside or
    a digit (ChatGPT, iPhone, 5G) must be on the page as written; the other checks as they are."""
    from .tier_a import fact_problem
    for m in re.finditer(r"[A-Za-z0-9][\w'’&.+-]*", s):
        w = m.group(0).rstrip(".'’")
        if any(c.isalpha() for c in w) and (any(c.isupper() for c in w[1:]) or any(c.isdigit() for c in w)) and \
                not re.search(rf"(?<![\w]){re.escape(w)}(?![\w])", hay):
            return f"name {w!r} is not in the page"
    return fact_problem(s.lower(), hay.lower())


def grounding_problem(text: str, page: str, context: str = "", old: str = "", cap: int = TITLE_MAX,
                      field: str = "", heads: list[str] | tuple = (), brands: list[str] | tuple = ()) -> str:
    """Why `text` may not go into the field ('' when it may). `page` the post's text, `context` its title and H1,
    `heads` its H1-H3 headings, `old` the field's current text, `brands` the site's brand names.
      every field  no markup, at most `cap` characters, no year or first person `old` lacks, tier_a.fact_problem
                   (every address, number, quantity with its unit, name on the page; no claim word, superlative or
                   comparative the page does not use) and tier_a._new_facts (every content word on the page, each
                   number with its word, no negation the page does not make);
      description  each sentence restates one page sentence or two adjacent ones (_restates, tier_a's _span_problem:
                   same words in the same order, the same negations on the same words), never one that reports or
                   refutes a claim (REFUTE) and never a question;
      title        each part between separators (the brand suffix aside) restates a heading, a part of the current
                   title or such a page sentence; a question only as the page asks it."""
    from .tier_a import FIRST_PERSON_ANY, _new_facts, fact_problem, sentences
    field = field or ("title" if cap <= TITLE_MAX else "description")
    s = _plain(text)
    if not s:
        return "empty"
    if "<" in s or ">" in s or "[" in s:
        return "markup"
    if len(s) > cap:
        return f"{len(s)} characters (at most {cap})"
    if ELLIPSIS.search(s):
        return "ends in an ellipsis"
    for y in YEAR.findall(s):
        if y not in _plain(old):
            return f"adds the year {y}"
    if FIRST_PERSON_ANY.search(s) and not FIRST_PERSON_ANY.search(_plain(old)):
        return f"first person ({FIRST_PERSON_ANY.search(s).group(0)!r})"
    body = _plain(page)
    hay = _plain(f"{context}\n" + "\n".join(heads) + f"\n{page}")
    sents = _page_sentences(page) or [body]
    if field == "description":
        if "?" in s:
            return "a question"
        problem = fact_problem(s, hay)
        if problem:
            return problem
        problem = _new_facts(s, [hay[a:z] for a, z in sentences(hay)] or [hay])
        if problem:
            return problem
        spans = _spans(sents)
        for a, z in sentences(s):
            problem = _restates(s[a:z].strip(), spans)
            if problem:
                return problem
        return ""
    core = s
    for n in sorted({_plain(b) for b in brands if b}, key=len, reverse=True):
        for sep in SEPARATORS:
            if core.lower().endswith((sep + n).lower()):
                core = core[: -len(sep + n)].rstrip()
    problem = _title_facts(core, hay)
    if problem:
        return problem
    problem = _new_facts(core.replace(" | ", ", ").replace(": ", ", ").replace("?", ","),
                         [hay[a:z] for a, z in sentences(hay)] or [hay])
    if problem:
        return problem
    own = [p for p in _parts(_plain(old))]
    headings = [_plain(h) for h in heads if _plain(h)]
    plain_spans = own + [h for h in headings + sents if _claims(h)]      # a title states: never from a negation
    questions = [h for h in headings + sents if h.rstrip().endswith("?")]
    for part in re.split(r":\s|\s[|\-–—·]\s|(?<=\?)\s+", core):
        part = part.strip(" :|-–—·")
        if not part:
            continue
        if part.endswith("?"):
            if not any(_plain(q).lower().rstrip("?").strip() == part.lower().rstrip("?").strip() for q in questions):
                return f"the question {part!r} is not asked on the page"
            continue
        problem = _restates(part, plain_spans)
        if problem:
            return problem
    return ""


# ---------------- composition (deterministic) ----------------

def compose_title(cur: str, h1: str, sources: list[str], query: str, suffix: str, reasons: list[str],
                  own: str = "", guarded: bool = False) -> tuple[str, str]:
    """(new title, how) or ("", why not). `cur` the served title, `sources` the H1, H2/H3 headings and page text,
    `suffix` the site's brand suffix (its consistent pattern, brand_suffix), `own` the brand suffix this title ends
    with (trailing_brand), `guarded` a YMYL or product page (tier_a.is_ymyl / is_product): its title is never reworded."""
    cur = _clean(cur)
    own = own or (suffix if suffix and cur.lower().endswith(suffix.lower()) else "")
    core = (cur[: -len(own)].rstrip() if own else cur) or _clean(h1)
    h1 = _clean(h1)
    style = _title_style(core or h1)
    # the title's own suffix; the site's on a page with no title; none on a page whose title goes without (its choice)
    sfx = own or (suffix if not cur else "")
    fits = lambda t: TITLE_MIN <= len(t) <= TITLE_MAX
    if "no_query" in reasons and query and cur:
        if guarded:
            return "", "a YMYL or product page: its title is not reworded"
        phrase = supported_phrase(query, sources)
        if not phrase:
            return "", "no heading or plain page sentence writes the query's words together: not put in the title"
        lead = _cased(phrase, style)
        lead_words = set(_words(lead))
        # the current title stays: whole, else its leading part; never replaced by the query alone
        for tail in [x for x in dict.fromkeys([core, *_segments(core)[:-1][::-1]]) if x]:
            if lead.lower() in tail.lower():
                continue
            tail_words = set(_words(tail))
            if lead_words and len(lead_words & tail_words) >= 0.5 * len(lead_words):
                continue        # the tail repeats most of the query: "Pothos Care: Pothos Care Guide" is not written
            joint = " " if lead.endswith("?") else ": "
            for t in (f"{lead}{joint}{tail}{sfx}", f"{lead}{joint}{tail}" if sfx and sfx != suffix else ""):
                if t and fits(t):
                    return t, "query phrase leads the title"
        return "", "no title with the query phrase and the current title fits 60 characters"
    if "truncated" in reasons:
        # only the brand goes: a title cut inside its own words loses what it says (and Google shows the site name)
        if own and suffix and own.lower() == suffix.lower():
            return "", "the brand suffix is the site's pattern: kept (the title is long in Search only by it)"
        if own and fits(core) and len(cur) > TITLE_MAX:
            return core, "brand suffix dropped: the title fits 60 characters without it"
        return "", "the title is long in its own words: cutting them would lose what it says; left as it is"
    if "missing" in reasons and h1:
        for t in (f"{h1}{suffix}", h1, *[f"{s}{suffix}" for s in _segments(h1)[:-1][::-1]]):
            if fits(t):
                return t, "the H1 as the title"
        return "", "the H1 does not fit 60 characters"
    return "", "nothing to change deterministically (the title holds the query and fits)"


_DASH = (("—", "—"), ("&mdash;", "—"), ("&#8212;", "—"), ("&#x2014;", "—"), ("–", "–"), ("&ndash;", "–"),
         ("&#8211;", "–"), ("&#x2013;", "–"))


def _dashes(raw: str, text: str, pos: list[int]) -> str:
    """refresh.visible's text with the page's own en and em dashes back (it folds them into "-" for matching)."""
    out = list(text)
    for k, ch in enumerate(out):
        if ch == "-" and k < len(pos):
            out[k] = next((v for s, v in _DASH if raw.startswith(s, pos[k])), "-")
    return "".join(out)


def answer_sentences(raw: str, limit: int = 8) -> list[list[str]]:
    """The first `limit` running-text paragraphs (fixer.prose_paragraphs: never a callout, quote, table, list or box),
    each as its sentences. Never the engine's own quick answer or summary (fixer.ANSWER_MARK, any aeo- class), a
    paragraph with a shortcode (fixer.SHORTCODE: the public page renders it, the post holds the code) or a "[" in its
    text: what is composed is what a write sees, in the dry run and the real one alike."""
    from .fixer import SHORTCODE, mask, prose_paragraphs
    from .refresh import visible
    from .tier_a import sentences
    masked = mask(raw or "")
    out = []
    for pm, linkable in prose_paragraphs(raw or "", masked):
        if len(out) >= limit:
            break
        whole = raw[pm.start():pm.end()]
        if not linkable or ENGINE_CLASS.search(whole) or SHORTCODE.search(whole):
            continue
        text = _dashes(raw, *visible(raw, pm.start(2), pm.end(2), masked)).strip()
        if text and "[" not in text:
            out.append([text[a:z].strip() for a, z in sentences(text)])
    return out


def _answer_like(s: str, old: str) -> bool:
    from .tier_a import FIRST_PERSON_ANY, disclosure
    n = len(s.split())
    return (8 <= n <= 45 and s.endswith(".") and "?" not in s and not FILLER.search(s) and not CALL_TO_ACTION.search(s)
            and s[:1].isupper() and not FRAGMENT.search(s)
            and not FIRST_PERSON_ANY.search(s) and not any(y not in old for y in YEAR.findall(s)) and ":" not in s[-3:]
            and "|" not in s and "[" not in s and not s.lstrip().startswith(("-", "•", "*"))
            and not REFUTE.search(s) and not DISCLAIMER.search(s) and not disclosure(s) and not BIO.search(s)
            and not CRUMB.search(s))


def _on_topic(s: str, topic: str, brands: list[str] | tuple = ()) -> bool:
    """The sentence shares a content word (lemmatised) with the page's H1, title or main query, brand words aside."""
    from .tier_a import _stem
    brand = {_stem(w) for b in brands for w in _words(b)}
    want = {_stem(w) for w in _words(topic)} - brand
    return bool(want & {_stem(w) for w in _words(s)})


def _clause_kept(full: str, cut: str) -> bool:
    """A cut that drops a qualifier ("..., but only in empty rooms") changes what the sentence says: not kept."""
    rest = _plain(full)[len(_plain(cut).rstrip(".")):].lstrip(" ,;:–—-")
    return not re.match(r"(?:but|only|unless|except|if|although|though|however|provided|as long as|when|while|until|"
                        r"so long as|yet|not)\b", rest, re.I)


def compose_description(cur: str, paragraphs: list[list[str]], query: str, reasons: list[str], topic: str = "",
                        brands: list[str] | tuple = ()) -> tuple[str, str]:
    """(new description, how) or ("", why not): the page's own sentences, whole (a sentence over DESC_CAP characters
    cut at a clause end that drops no qualifier). Only a sentence about the page's topic (_on_topic: a content word of
    `topic`, the H1, title and main query) and never a disclaimer, disclosure, author line, breadcrumb or a sentence
    that reports or refutes a claim (_answer_like)."""
    from .fixer import trim_description
    if not ({"missing", "truncated"} & set(reasons)):
        # a description someone wrote is not swapped for a page sentence: only an AI proposal within the page's words
        return "", "the description is written and whole: only an AI proposal may replace it"
    if not _words(f"{topic} {query}"):
        return "", "no H1, title or query to check the sentence's topic against"
    cur = _plain(cur)
    flat = [(i, j, s) for i, p in enumerate(paragraphs) for j, s in enumerate(p)]
    ok = [(i, j, s) for i, j, s in flat if _answer_like(s, cur) and _on_topic(s, f"{topic} {query}", brands)]
    if not ok:
        return "", "no answer-like sentence about the page's topic in its first paragraphs"
    with_q = [x for x in ok if has_query(x[2], query)] if query else []
    picks = with_q[:1] if with_q else [x for x in ok if x[0] < 3][:1]
    if not picks:
        return "", "no answer-like sentence in the page's first 3 paragraphs"
    i, j, first = picks[0]
    text = first
    if len(text) > DESC_CAP:
        cut = trim_description(text, over=DESC_CAP)
        if not cut or (query and has_query(text, query) and not has_query(cut, query)):
            return "", "its first answer-like sentence is too long and has no clause end to cut at"
        if not _clause_kept(text, cut):
            return "", "cutting its first answer-like sentence would drop a qualifier (but, only, unless...)"
        return cut, "the page's own sentence, cut at a clause end"
    nxt = paragraphs[i][j + 1] if j + 1 < len(paragraphs[i]) else ""
    if nxt and _answer_like(nxt, cur) and len(f"{text} {nxt}") <= DESC_CAP:
        text = f"{text} {nxt}"
    if len(text) < DESC_MIN:
        return "", f"the page's answer sentence is {len(text)} characters (at least {DESC_MIN})"
    if text == cur:
        return "", "the description already is that sentence"
    return text, "the page's own first answer sentence" + ("s" if text != first else "")


# ---------------- AI proposal ----------------

AI_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["text"], "properties": {"text": {"type": "string"}}}
AI_SYSTEM = {
    "title": ("You write the SEO title of a web page, at most 60 characters. Use only words, names and numbers that are in "
              "the page text given. Lead with the searcher's query as the page words it. Never add a number, year, date, "
              "name, brand, price, superlative, comparison, claim or promise that is not in the page. Each part of the "
              "title (between ':' or '|') must restate a heading of the page, a part of the current title or a "
              "sentence of the page, with the same meaning: never turn a question, a negation or a myth the page "
              "refutes into a statement. No first person. Keep the brand suffix given, if any. Plain text."),
    "description": ("You write the meta description of a web page, at most 155 characters, one or two sentences that "
                    "answer the searcher's query the way the page does. Use only words, names and numbers in the page text "
                    "given. Never add a number, year, date, name, brand, price, superlative, comparison, claim or promise that "
                    "is not in the page. Each sentence must restate one sentence of the page with the same meaning (never drop a "
                    "'not', never state a myth the page refutes). No question, no first person, no 'In this "
                    "article', no call to action, no disclaimer. Plain text."),
}


def ai_propose(ctx: Ctx, url: str, field: str, cur: str, query: str, suffix: str, page: str, context: str,
               heads: list[str] | tuple = (), brands: list[str] | tuple = ()) -> tuple[str, str, dict | None]:
    """(text, problem, drafted_by): the model's proposal when it passes grounding_problem (each sentence or title part
    restating a page sentence or heading, polarity kept) and, for a description, is no disclaimer or disclosure;
    else ('', why)."""
    from .tier_a import disclosure
    from ..llm import drafted_by
    if not getattr(ctx.drafter, "available", False):
        return "", "no drafting provider", None
    cap = TITLE_MAX if field == "title" else DESC_CAP
    out = ctx.drafter.json(AI_SYSTEM[field], f"Page: {url}\nCurrent {field}: {cur or '(none)'}\nMain search query: {query or '(none)'}\n"
                                             + (f"Brand suffix: {suffix}\n" if field == "title" and suffix else "")
                                             + f"\nPage text:\n{page[:8000]}\n\nWrite the {field}.", AI_SCHEMA,
                           max_tokens=600, tier="standard")
    by = drafted_by(ctx.drafter) if out else None
    text = _plain((out or {}).get("text"))
    if not text:
        return "", "no draft", by
    problem = grounding_problem(text, page, context, cur, cap, field=field, heads=heads, brands=brands)
    if not problem and field == "description" and (DISCLAIMER.search(text) or disclosure(text) or CRUMB.search(text)):
        problem = "a disclaimer, disclosure or breadcrumb"
    if not problem and field == "title" and len(text) < TITLE_MIN:
        problem = f"{len(text)} characters (at least {TITLE_MIN})"
    if not problem and field == "description" and len(text) < DESC_MIN:
        problem = f"{len(text)} characters (at least {DESC_MIN})"
    if not problem and query and not has_query(text, query):
        problem = "the main query is not in it"
    if not problem and text == _plain(cur):
        problem = "the same as now"
    return ("" if problem else text), problem, by


# ---------------- selection ----------------

def daily_cap(cfg, kind: str) -> int:
    raw = getattr(cfg, "raw", None) or {}
    block = raw.get(kind) if isinstance(raw.get(kind), dict) else {}
    v = block.get("daily_cap", DAILY_CAP)
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else DAILY_CAP


REASONS = ("missing", "truncated", "no_query", "ctr")
FIELD_OF = {"seo_title": "title", "seo_description": "description"}


def used_today(rows: list[dict], kind: str, day) -> int:
    """Today's attempts against a kind's daily cap: this module's own records, and the engine's grounded writes of an
    approved refresh's field (fix "seo_meta" by "engine", refresh.grounded_seo_meta, C24.G): one cap for both."""
    return sum(1 for r in rows if isinstance(r, dict) and str(r.get("date")) == str(day) and r.get("result") in ATTEMPTS
               and (r.get("fix") == kind or r.get("fix") == "seo_meta" and r.get("by") == "engine"
                    and FIELD_OF[kind] in (r.get("after") or {})))


def hold_safe(kind: str, current: str, site: Site) -> str:
    """The HOLD_SAFE reason ("missing" or "truncated") a field's current text gives, or "": what may be written during
    a Google update hold (the same judgement candidates makes)."""
    cur = _plain(current)
    names = {_plain(x).lower() for x in [*site.brand_names, site.name] if x}
    if kind == "seo_title":
        if not cur or cur.lower() in names:
            return "missing"
        bsfx = trailing_brand(cur, site) if len(cur) > TITLE_MAX else ""
        return "truncated" if bsfx and len(cur) - len(bsfx) <= TITLE_MAX else ""
    if not cur:
        return "missing"
    return "truncated" if ELLIPSIS.search(cur) or len(cur) > SERVED_MAX else ""
# reasons that judge no traffic change (a field missing or cut off): they run during a Google update hold (C24.E)
HOLD_SAFE = ("missing", "truncated")
SERVED_MAX = 160                 # a served description over this is cut off in results (publish-index asks over 165)
# meta_trim's verdicts that leave a long description to a fresh one written from the page (routing.HANDED_TO_SEO)
TRIM_LEFT = re.compile(r"no hand-set description|no sentence or clause end", re.I)


def meta_trim_left(domain: str) -> set[str]:
    """Pages whose last meta_trim record left the description: no hand-set text (the plugin's template or the excerpt)
    or no clause end to cut at. seo_description may write them a description from the page's own words."""
    last: dict[str, dict] = {}
    for r in _history(domain):
        if r.get("fix") == "meta_trim" and r.get("url"):
            last[norm_url(r["url"])] = r
    return {k for k, r in last.items() if r.get("result") == "skipped" and TRIM_LEFT.search(str(r.get("detail") or ""))}


def kind_reasons(cfg, kind: str) -> tuple[str, ...]:
    """The reasons a kind acts on (sites.yaml `<kind>.reasons`, default all of REASONS): a page whose only reasons are
    others is not a candidate."""
    raw = getattr(cfg, "raw", None) or {}
    block = raw.get(kind) if isinstance(raw.get(kind), dict) else {}
    v = block.get("reasons")
    return tuple(r for r in v if r in REASONS) if isinstance(v, list) else REASONS


def enabled_kinds(ctx: Ctx, site: Site) -> list[str]:
    try:
        on = ctx.cfg.fixes_for(site)
    except Exception:
        return []
    return [k for k in KINDS if k in on] if site.wordpress else []


def _measured(rows: list[dict], site: Site) -> list[tuple[str, float, float, float]]:
    """Non-branded rows at a measured position 1-MAX_POSITION as (page key, position, impressions, clicks)."""
    out = []
    for r in rows:
        try:
            pos = float(r.get("position") or 0)
        except (TypeError, ValueError):
            continue
        if 0 < pos <= MAX_POSITION and not _branded(str(r.get("query") or ""), site):
            out.append((norm_url(str(r.get("page") or "").split("#")[0]), pos, float(r.get("impressions") or 0),
                        float(r.get("clicks") or 0)))
    return out


def poisson_cdf(k: float, lam: float) -> float:
    """P(X <= k) for X ~ Poisson(lam)."""
    import math
    k = int(math.floor(k))
    if k < 0:
        return 0.0
    term = total = math.exp(-lam)
    for i in range(1, k + 1):
        term *= lam / i
        total += term
    return min(1.0, total)


def ctr_model(rows: list[dict], site: Site) -> dict:
    """What a page's positions earn on this site: the industry curve (gsc.curve, by exact position, no rounding)
    scaled by the site's own non-branded clicks / curve-expected clicks in positions 1-MAX_POSITION, shrunk toward 1
    with SITE_PRIOR_CLICKS (a few clicks never set the bar), never above 1 (never stricter than the industry curve),
    and computed without the page itself (leave-one-out: a page never sets its own bar). A site with fewer than
    MIN_SITE_CLICKS such clicks gets no CTR verdict: near-zero clicks site-wide is suppression or a young site, not a
    snippet problem. {"suppressed", "site_clicks", "site_expected", "ratio", "pages": {key: (imp, clicks, curve_exp)}}."""
    from .gsc import curve
    industry = curve()
    pages: dict[str, list[float]] = {}
    for key, pos, imp, clk in _measured(rows, site):
        p = pages.setdefault(key, [0.0, 0.0, 0.0])
        p[0] += imp
        p[1] += clk
        p[2] += imp * industry(pos)
    a = sum(p[1] for p in pages.values())
    e = sum(p[2] for p in pages.values())
    return {"suppressed": a < MIN_SITE_CLICKS, "site_clicks": a, "site_expected": e,
            "ratio": min(1.0, (a + SITE_PRIOR_CLICKS) / (e + SITE_PRIOR_CLICKS)),
            "pages": {k: tuple(v) for k, v in pages.items()}}


def ctr_verdict(model: dict, key: str) -> dict:
    """{"impressions", "clicks", "expected", "p", "gap"} for one page: "gap" True when it had MIN_CTR_IMPRESSIONS+
    measured impressions, fewer than CTR_GAP_SHARE of the expected clicks, MIN_GAP_CLICKS+ short, and a Poisson
    P(X <= clicks | expected) under CTR_P."""
    imp, clk, cexp = model["pages"].get(norm_url(key.split("#")[0]), (0.0, 0.0, 0.0))
    a, e = model["site_clicks"] - clk, model["site_expected"] - cexp
    ratio = min(1.0, (a + SITE_PRIOR_CLICKS) / (e + SITE_PRIOR_CLICKS))
    expected = cexp * ratio
    p = poisson_cdf(clk, expected) if expected > 0 else 1.0
    gap = (not model["suppressed"] and imp >= MIN_CTR_IMPRESSIONS and clk < CTR_GAP_SHARE * expected
           and expected - clk >= MIN_GAP_CLICKS and p < CTR_P)
    return {"impressions": imp, "clicks": clk, "expected": expected, "p": p, "gap": gap}


def _active_elsewhere(domain: str) -> set[str]:
    """Pages another module is acting on: any prune record or plan pick that is not undone, skipped or failed, and
    the keeper and weak page of any active or planned merge (data/prune, data/consolidate)."""
    out: set[str] = set()
    done = ("skipped", "error", "failed", "reverted", "unpruned", "rejected", "owner_restored", "unmerged")
    for r in store.read_json(store.data("prune", f"{domain}.json"), []) or []:
        if isinstance(r, dict) and r.get("url") and r.get("result") not in done:
            out.add(norm_url(r["url"]))
    plan = store.read_json(store.data("prune", "plans", f"{domain}.json"), {}) or {}
    for p in (plan.get("picks") or []) + [{"url": u} for u in plan.get("utility") or [] if isinstance(u, str)]:
        if isinstance(p, dict) and p.get("url"):
            out.add(norm_url(p["url"]))
    for r in store.read_json(store.data("consolidate", f"{domain}.json"), []) or []:
        if isinstance(r, dict) and r.get("result") not in done:
            for side in ("keeper", "weak"):
                u = (r.get(side) or {}).get("url") if isinstance(r.get(side), dict) else None
                if u:
                    out.add(norm_url(u))
            if r.get("url"):
                out.add(norm_url(r["url"]))
    plan = store.read_json(store.data("consolidate", "plans", f"{domain}.json"), {}) or {}
    for m in plan.get("merges") or []:
        if isinstance(m, dict):
            out |= {norm_url(m[x]) for x in ("keeper", "weak") if isinstance(m.get(x), str) and m[x]}
    return out


def _about_site(url: str) -> bool:
    """A page about the site (prune.TRUST), a utility page (prune.UTILITY_TYPES) or a listing (NOT_TOPIC)."""
    from urllib.parse import urlsplit
    from .prune import TRUST, UTILITY_TYPES
    path = urlsplit(url).path or "/"
    return bool(TRUST.search(path) or UTILITY_TYPES.search(path) or NOT_TOPIC.search(path))


def _owner_set(site: Site) -> set[str]:
    """Pages whose title or description the owner decided (records, applied or pending seo_meta decisions)."""
    from .. import control
    out = {norm_url(r.get("url") or "") for r in _history(site.domain) if r.get("fix") in ("seo_meta", "seo_meta_revert")}
    try:
        for d in control.decisions():
            if d.get("kind") == "seo_meta" and site.owns(str(d.get("target") or "")):
                out.add(norm_url(str(d["target"])))
    except Exception:          # an unreadable decision store: hold every page rather than overwrite the owner
        out.add("*")
    return out


def _history(domain: str) -> list[dict]:
    rows = store.read_json(store.data("fixes", f"{domain}.json"), []) or []
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


LEFT_WHY = {"engine_gate": "held back by the engine's own gate (holdout control, other writers' churn, one kind per page or a noindexed/moved page)",
            "not_in_audit": "not in the crawler's audit as a 200, indexable article",
            "about_site_or_utility": "a page about the site or a utility page",
            "prune_or_consolidate": "being pruned or merged", "owner_set": "the owner set its SEO fields",
            "no_reason": "nothing missing or cut off only by a brand suffix (shortening it would reword the title: the owner's)",
            "no_reason_description": "no missing or cut-off description (a long hand-set one is meta_trim's)",
            "held_by_history": "written by the engine within 90 days, or a write was reverted",
            "not_seen_by_google": "no Search Console impression in 28 days and no indexed URL Inspection verdict",
            "too_few_impressions": f"under {MIN_PAGE_IMPRESSIONS} non-branded impressions for a query or CTR reason"}


def candidates(site: Site, day: date, kinds: list[str], allowed: dict | None = None,
               why: dict | None = None) -> tuple[list[dict], dict]:
    """Pages to look at today, most clicks short first (then impressions), with each kind's reasons (only those in
    `allowed[kind]`, kind_reasons). Returns (candidates, stats). With `why` (a dict), each audited page left out gets
    {(kind, norm_url): LEFT_WHY key} (v15: routing names the real gate per page)."""
    def left(k: str, reason: str, only: list[str] | None = None) -> None:
        if why is not None:
            for kind in only or kinds:
                why[(kind, k)] = reason
    from ..searchdata import load
    from . import refresh as R
    from .indexation import bucket
    sd = load(site.domain)
    audit = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    audit = {norm_url(r["url"]): r for r in (audit.values() if isinstance(audit, dict) else []) if isinstance(r, dict) and r.get("url")}
    model = ctr_model(sd.queries, site)
    suffix = brand_suffix([r.get("title") or "" for r in audit.values() if r.get("kind") in ("article", "home")], site)
    busy = R._busy(R.load(site.domain), day, rejected=True)
    trim_left = meta_trim_left(site.domain)
    owner = _owner_set(site)
    elsewhere = _active_elsewhere(site.domain)
    since = str(day - timedelta(days=REEDIT_DAYS))
    recent: dict[str, set[str]] = {k: set() for k in KINDS}
    never: dict[str, set[str]] = {k: set() for k in KINDS}
    for r in _history(site.domain):
        if r.get("fix") in KINDS and r.get("url"):
            k = norm_url(r["url"])
            if r.get("reverted") or r.get("result") in ("reverted", "revert_failed"):
                never[r["fix"]].add(k)
            elif str(r.get("date") or "") >= since and r.get("result") in ATTEMPTS and r.get("result") != "error":
                recent[r["fix"]].add(k)
    # v20 (C29.D): a field write the write journal holds counts too, so a record lost with a failed push never lets a
    # page be rewritten inside REEDIT_DAYS
    from .. import journal
    try:
        jrows = journal.entries(site.domain, REEDIT_DAYS)
    except (journal.JournalError, OSError) as exc:
        # v23 review: which pages the engine wrote lately is not known: no candidate (fail closed), never a crash of
        # the step or of routing (which reads the same candidates)
        return [], {"held": f"write journal unreadable ({exc}): no engine field writes until it reads"}
    for r in jrows:
        if r.get("op") == "seo_meta" and r.get("phase") in ("sent", "done") and r.get("url") and str(r.get("at", ""))[:10] >= since:
            fields = str(r.get("fields") or "")
            if "title" in fields:
                recent["seo_title"].add(norm_url(r["url"]))
            if "desc" in fields:
                recent["seo_description"].add(norm_url(r["url"]))
    by_page: dict[str, list[dict]] = {}
    for q in sd.queries:
        by_page.setdefault(norm_url(str(q.get("page") or "").split("#")[0]), []).append(q)
    main: dict[str, str] = {}
    for k, qs in by_page.items():
        top = [q for q in qs if 0 < float(q.get("position") or 0) <= MAX_POSITION and not _branded(str(q["query"]), site)
               and float(q.get("impressions") or 0) >= MIN_QUERY_IMPRESSIONS and len(_words(str(q["query"]))) >= 2]
        top.sort(key=lambda q: (-float(q["impressions"]), -float(q["clicks"]), str(q["query"])))
        if top:
            main[k] = str(top[0]["query"])
    shared = {q for q, n in Counter(main.values()).items() if n > 1}
    stats = Counter()
    out = []
    for k, row in audit.items():
        if (row.get("kind", "article") != "article" or str(row.get("status", 200)) != "200" or noindexed(row)
                or not site.owns(row["url"]) or k in busy):
            left(k, "not_in_audit")
            continue
        if _about_site(row["url"]):
            stats["about_site_or_utility"] += 1
            left(k, "about_site_or_utility")
            continue
        if k in elsewhere:
            stats["prune_or_consolidate"] += 1
            left(k, "prune_or_consolidate")
            continue
        if k in owner or "*" in owner:
            stats["owner_set"] += 1
            left(k, "owner_set")
            continue
        query = main.get(k, "")
        v = ctr_verdict(model, k)
        page_imp = float((sd.pages.get(k) or {}).get("impressions") or 0)
        indexed = bucket(sd.index[k]) == "indexed" if k in sd.index else False
        # query rows imply page impressions (a page missing from gsc_pages.csv but shown for queries is seen too)
        seen = max(page_imp, v["impressions"]) >= MIN_SEEN_IMPRESSIONS or indexed
        title, desc = _plain(row.get("title")), _plain(row.get("meta_description"))
        names = {_plain(x).lower() for x in [*site.brand_names, site.name] if x}
        reasons = {"seo_title": [], "seo_description": []}
        if not title or title.lower() in names:
            reasons["seo_title"].append("missing")
        elif len(title) > TITLE_MAX and (bsfx := trailing_brand(title, site)) and len(title) - len(bsfx) <= TITLE_MAX:
            reasons["seo_title"].append("truncated")     # cut off only because of the brand suffix
        if not desc:
            reasons["seo_description"].append("missing")
        elif ELLIPSIS.search(desc):
            reasons["seo_description"].append("truncated")   # an excerpt cut off; a long hand-set one is meta_trim's
        elif len(desc) > SERVED_MAX and k in trim_left:
            reasons["seo_description"].append("truncated")   # over the cut-off and meta_trim could not shorten it (C24.E)
        if query:
            if title and not has_query(title, query) and query not in shared:
                reasons["seo_title"].append("no_query")
            if desc and not has_query(desc, query):
                reasons["seo_description"].append("no_query")
        if v["gap"]:
            for rs in reasons.values():
                rs.append("ctr")
        want = {}
        for kind in kinds:
            rs = [r for r in reasons[kind] if allowed is None or r in allowed.get(kind, REASONS)]
            if not rs:
                left(k, "no_reason" if kind == "seo_title" else "no_reason_description", [kind])
                continue
            if k in never[kind] or k in recent[kind]:
                stats[f"{kind}_held_by_history"] += 1
                left(k, "held_by_history", [kind])
                continue
            # a field missing or cut off: any page Google shows (1+ page impression in 28 days) or has indexed (v15);
            # a missing query or a CTR gap: MIN_PAGE_IMPRESSIONS measured non-branded impressions behind it
            keep = [r for r in rs if (seen if r in HOLD_SAFE else v["impressions"] >= MIN_PAGE_IMPRESSIONS)]
            if not keep:
                gate = "not_seen_by_google" if all(r in HOLD_SAFE for r in rs) else "too_few_impressions"
                stats[f"{kind}_{gate}"] += 1
                left(k, gate, [kind])
                continue
            want[kind] = keep
        if not want:
            continue
        for kind in want:
            stats[f"{kind}_candidates"] += 1
        out.append({"url": row["url"], "title": title, "description": desc, "h1": _plain(row.get("h1")), "query": query,
                    "impressions": int(v["impressions"]), "clicks": int(v["clicks"]),
                    "page_impressions": int(page_imp), "indexed": indexed,
                    "expected_clicks": float(f"{v['expected']:.1f}"), "p": float(f"{v['p']:.3f}"),
                    "gap": float(f"{max(0.0, v['expected'] - v['clicks']):.1f}") if v["gap"] else 0.0,
                    "reasons": want, "suffix": suffix})
    out.sort(key=lambda c: (-c["gap"], -c["impressions"], -c["page_impressions"], c["url"]))
    stats["pages"] = len(out)
    return out, {**dict(stats), "suffix": suffix, "site_clicks": int(model["site_clicks"]),
                 "site_expected": float(f"{model['site_expected']:.1f}"), "ratio": float(f"{model['ratio']:.3f}"),
                 "ctr_suppressed": model["suppressed"]}


# ---------------- reading the page ----------------

def public_post(site: Site, url: str, html: str = "") -> dict | None:
    """The published post at `url` from the site's public REST listing (no login; read-only): {kind, id, link, title,
    raw (rendered content), modified}; by its slug, else by the post id the live page `html` carries (custom
    permalinks). For dry runs without the WordPress secret."""
    from urllib.parse import urlsplit
    from ..wp import post_ids
    slug = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
    tries = [(k, f"?slug={slug}&") for k in ("posts", "pages")] if slug else []
    tries += [(k, f"/{i}?") for k, i in post_ids(html or "")]
    for kind, q in tries:
        got = fetch(f"https://{site.domain}/wp-json/wp/v2/{kind}{q}_fields=id,link,title,content,modified", timeout=40)
        if got.status != 200:
            continue
        try:
            items = json.loads(got.text)
        except ValueError:
            continue
        items = [items] if isinstance(items, dict) else items
        for it in items if isinstance(items, list) else []:
            if isinstance(it, dict) and norm_url(it.get("link") or "") == norm_url(url):
                return {"kind": kind, "id": it.get("id"), "link": it["link"], "modified": it.get("modified") or "",
                        "title": H.unescape(((it.get("title") or {}).get("rendered") or "")),
                        "raw": ((it.get("content") or {}).get("rendered") or "")}
    return None


def public_ready(site: Site) -> bool:
    """For a dry run without the WordPress login: the site's public REST index lists the helper's route (aeo/v1)
    and its home page carries Yoast's or Rank Math's mark. Read-only GETs."""
    got = fetch(f"https://{site.domain}/wp-json/", timeout=30)
    try:
        spaces = json.loads(got.text).get("namespaces") or [] if got.status == 200 else []
    except (ValueError, AttributeError):
        spaces = []
    if "aeo/v1" not in spaces:
        return False
    home = fetch(f"https://{site.domain}/", timeout=30)
    low = (home.text or "").lower()
    return home.status == 200 and ("yoast" in low or "rank-math" in low or "rank math" in low)


def _live(url: str):
    from .fixer import busted
    return fetch_as(busted(url), "Googlebot")


def _browser(url: str):
    from .fixer import busted
    return fetch(busted(url))


def _look(url: str):
    """The live page for a decision (v18, C27.F): Googlebot's user agent first; when that answers a wall for this
    runner (fixer.walled: a challenge or a plain 401/403/429, plantastichaven's Cloudflare 403 to a Googlebot user
    agent from a non-Google address), a browser's user agent (read-only GET, the same fallback as tier_a._look).
    A wall on both stays a wall: the page is never judged from it."""
    from .fixer import walled
    live = _live(url)
    if _ok(live) or not walled(live):
        return live
    alt = _browser(url)
    return alt if _ok(alt) else live


def _ok(live) -> bool:
    return live.status == 200 and not is_challenge(live.status, live.headers, live.text)


def _key(text: str, site: Site | None = None) -> str:
    """A field's words for comparing pages: lower case, no punctuation, the brand suffix aside."""
    t = _clean(text)
    if site is not None:
        own = trailing_brand(t, site)
        t = t[: -len(own)] if own else t
    return " ".join(re.findall(r"[a-z0-9]+", t.lower()))


def taken_fields(site: Site) -> dict:
    """The site's served titles and descriptions by page (data/audit), to keep every page's own: {"title": {url key:
    key}, "description": {...}, "lead": {phrase key: url key}}."""
    audit = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    out: dict = {"title": {}, "description": {}, "lead": {}}
    for r in audit.values() if isinstance(audit, dict) else []:
        if isinstance(r, dict) and r.get("url") and str(r.get("status", 200)) == "200":
            k = norm_url(r["url"])
            if r.get("title"):
                out["title"][k] = _key(r["title"], site)
            if r.get("meta_description"):
                out["description"][k] = _key(r["meta_description"])
    return out


def _clash(field: str, value: str, url: str, taken: dict, site: Site) -> str:
    """Why `value` would not be this page's own ('' when it is): the same or nearly the same (NEAR_SAME) as another
    page's title or description, or a title led by a query phrase another page's title already leads with."""
    from difflib import SequenceMatcher
    me = norm_url(url)
    key = _key(value, site if field == "title" else None)
    for other, k in taken.get(field, {}).items():
        if other == me or not k:
            continue
        if k == key:
            return f"the same {field} as {other}"
        sm = SequenceMatcher(None, key, k)
        if sm.real_quick_ratio() >= NEAR_SAME and sm.quick_ratio() >= NEAR_SAME and sm.ratio() >= NEAR_SAME:
            return f"nearly the same {field} as {other}"
    if field == "title":
        lead = _key(re.split(r":\s|\?\s|\s[|\-–—·]\s", _clean(value))[0])
        owner = taken.get("lead", {}).get(lead)
        if owner and owner != me:
            return f"another page's title already leads with {lead!r} ({owner})"
        if len(lead.split()) >= 2 and any(o != me and k.startswith(lead + " ") or (o != me and k == lead)
                                          for o, k in taken.get("title", {}).items()):
            return f"another page's title already leads with {lead!r}"
    return ""


def _claim(field: str, value: str, url: str, taken: dict, site: Site, how: str) -> None:
    """Record a planned value so no other page of the run gets the same (or the same lead)."""
    me = norm_url(url)
    taken.setdefault(field, {})[me] = _key(value, site if field == "title" else None)
    if field == "title" and how == "query phrase leads the title":
        taken.setdefault("lead", {})[_key(re.split(r":\s|\?\s|\s[|\-–—·]\s", _clean(value))[0])] = me


def plan_page(ctx: Ctx, site: Site, cand: dict, post: dict, live_html: str, fields: dict | None,
              ai_left: list[int], taken: dict | None = None, headers: dict | None = None) -> tuple[dict, dict]:
    """({kind: {"value", "how", "reasons", "drafted_by"?}}, {kind: why not}) for one page, read fresh. `taken` the
    site's other titles and descriptions (taken_fields), updated with what is planned here."""
    from ..page import parse
    from . import refresh as R
    from .fixer import TEMPLATE_VAR
    from .tier_a import is_product, is_ymyl
    page = parse(cand["url"], live_html, headers={str(k).lower(): v for k, v in (headers or {}).items()})
    if page.noindex:
        return {}, {k: "the live page is noindex now: not changed" for k in cand["reasons"]}
    taken = taken if taken is not None else {"title": {}, "description": {}, "lead": {}}
    served = {"title": _plain(page.title), "description": _plain(page.meta_description)}
    shown = {"title": _clean(page.title), "description": _clean(page.meta_description)}   # as written, for composing
    raw = post.get("raw") or ""
    text = R.page_text(raw)
    h1 = _clean(page.h1 or cand.get("h1") or post.get("title"))
    heads = [t for lvl, t in page.headings if lvl in (2, 3)]
    context = "\n".join([served["title"], h1, cand.get("suffix") or ""])
    sources = [h1, *heads, text]
    brands = [x for x in [*site.brand_names, site.name] if x]
    guarded = is_ymyl(served["title"], h1, cand["url"], headings=heads)[0] or is_product(served["title"], h1, cand["url"], raw)[0]
    paragraphs = answer_sentences(raw)
    out, why = {}, {}
    for kind, reasons in cand["reasons"].items():
        field = FIELD[kind]
        cur = served[field]
        if fields is not None:
            fv = _plain(fields.get(field))
            if fv and not TEMPLATE_VAR.search(fv) and fv != cur:
                why[kind] = (f"the SEO plugin's {field} differs from what the page serves (another plugin or the theme "
                             "sets it): not changed")
                continue
        # the reasons again on the page as served now (the audit may be days old)
        now = list(reasons)
        if field == "title" and "no_query" in now and cand["query"] and has_query(cur, cand["query"]):
            now.remove("no_query")
        if field == "description" and "no_query" in now and cand["query"] and has_query(cur, cand["query"]):
            now.remove("no_query")
        if field == "description" and "missing" in now and cur:
            now.remove("missing")
        if not now:
            why[kind] = "fixed since the audit"
            continue
        value, how, by = "", "", None
        if not guarded and ai_left[0] > 0 and getattr(ctx.drafter, "available", False):
            ai_left[0] -= 1
            value, problem, by = ai_propose(ctx, cand["url"], field, cur, cand["query"], cand["suffix"], text, context,
                                            heads=[h1, *heads], brands=brands)
            how = "AI proposal within the page's words" if value else ""
            if value and _clash(field, value, cand["url"], taken, site):
                value, how = "", ""
            if not value:
                by = None
        if not value:
            if field == "title":
                value, how = compose_title(shown[field], h1, sources, cand["query"], cand["suffix"], now,
                                           trailing_brand(shown[field], site), guarded=guarded)
            else:
                value, how = compose_description(cur, paragraphs, cand["query"], now,
                                                 topic=f"{h1} {served['title']}", brands=brands)
            if not value:
                why[kind] = how
                continue
            problem = grounding_problem(value, text, context, shown[field], TITLE_MAX if field == "title" else DESC_CAP,
                                        field=field, heads=[h1, *heads], brands=brands)
            if problem:
                why[kind] = f"the composed {field} fails the no-new-facts check: {problem}"
                continue
        if _plain(value) == cur:
            why[kind] = "the same as the page serves"
            continue
        clash = _clash(field, value, cand["url"], taken, site)
        if clash:
            why[kind] = f"not unique: {clash}"
            continue
        _claim(field, value, cand["url"], taken, site, how)
        out[kind] = {"value": _clean(value), "how": how, "reasons": now, "served": cur}
        if by:
            out[kind]["drafted_by"] = by
    return out, why


# ---------------- the write ----------------

def _put(domain: str, rec: dict) -> None:
    """Write one record (replacing the one with its id and kind) at once: a crash later never loses it. Under
    store.LOCK: data/fixes/<domain>.json is shared with the fixer and seo_meta."""
    p = store.data("fixes", f"{domain}.json")
    with store.LOCK:
        rows = store.read_json(p, []) or []
        rows = rows if isinstance(rows, list) else []
        for i, r in enumerate(rows):
            if isinstance(r, dict) and r.get("id") == rec["id"] and r.get("fix") == rec.get("fix"):
                rows[i] = rec
                break
        else:
            rows.append(rec)
        store.write_json(p, rows)


def _record_id(site: Site, post_id, day: date) -> str:
    stem = re.sub(r"[^a-z0-9]+", "", site.domain.split(".")[0].lower())[:24] or "site"
    return f"sa-{stem}-{post_id}-{day:%Y%m%d}"


def reconcile(site: Site, wp) -> int:
    """Settle records a stopped run left `saving`: the field as the engine meant to write it -> unconfirmed; as it was
    before -> interrupted; anything else -> interrupted (someone else changed it)."""
    n = 0
    for rec in [r for r in _history(site.domain) if r.get("fix") in KINDS and r.get("result") == "saving"]:
        field = FIELD[rec["fix"]]
        try:
            now = wp.get_seo_meta(rec.get("kind") or "posts", rec["post_id"])
        except Exception:
            continue
        if now is None:
            continue
        v = _plain(now.get(field))
        if v == _plain((rec.get("after") or {}).get(field)):
            rec.update(result="unconfirmed", detail="written by a run that stopped before its live re-check")
        else:
            rec.update(result="interrupted", detail="the run stopped before the write landed" if v == _plain((rec.get("before") or {}).get(field))
                       else "the run stopped around the write and the field now holds other text")
        _put(site.domain, rec)
        n += 1
    return n


def noindexed(row: dict) -> bool:
    """The crawler's audit row says the page asks not to be indexed (v15 review R2). Audit rows carry it as the issue
    code `noindex` (aeo/score.py: meta robots or X-Robots-Tag); a `robots` field or a `noindex` key, when a row has
    one, counts too."""
    codes = {(i.get("code") if isinstance(i, dict) else str(i)) for i in row.get("issues") or []}
    return "noindex" in codes or bool(row.get("noindex")) or "noindex" in str(row.get("robots") or "").lower()


EVIDENCE = {
    "missing": "its SEO {field} is missing (the page has Search Console impressions in 28 days or is indexed)",
    "truncated": "its SEO {field} is cut off in results (the page has Search Console impressions in 28 days or is indexed)",
    "no_query": "its {field} lacks the page's main query (50+ non-branded impressions in positions 1-20)",
    "ctr": "its CTR is well below its positions (50+ non-branded impressions in positions 1-20)",
}


def _validate(ctx: Ctx, site: Site, url: str, kinds: list[str], post_id, reasons: dict | None = None) -> str:
    from .fixer import validate_plan
    action = {"title": f"{'+'.join(kinds)} on {url}", "target": url, "action_type": "metadata-change",
              "evidence": ("Search Console: " + ("; ".join(
                  EVIDENCE.get(str(w), str(w)).format(field=FIELD.get(k, k))
                  for k in kinds for w in ((reasons or {}).get(k) or [])) or "see the page's reasons")
                  + "; the text uses only the page's own words (no new facts: owner decision 2026-12-08)"),
              "validation": "re-fetch the live page as Googlebot past page caches: HTTP 200 and the new title / description shown",
              "permission_level": "P3", "risk": "low",
              "backup": f"backups/{site.domain}/{post_id}-{ctx.day}-seo_auto.json (the SEO plugin's fields) before the write",
              "rollback": f"python -m aeo decide seo_meta_revert {url} (done at once if the page stops answering 200)",
              "success_metric": "page clicks and CTR against the rest of the site (impact module)",
              "observation_window": "28 days"}
    res = validate_plan([action])
    if res.get("status") == "blocked":
        return "blocked by the action-plan safety check: " + "; ".join(res.get("errors") or [])[:200]
    return ""


def write(ctx: Ctx, site: Site, wp, post: dict, recs: list[dict], fields_before: dict) -> list[dict]:
    """One helper write of every planned field of the page, with a backup and a live re-check; the fields go back at
    once when the page stops answering 200."""
    from .fixer import WALLED_HOW, _backup_json, confirm_walled, judge, walled
    values = {FIELD[r["fix"]]: r["after"][FIELD[r["fix"]]] for r in recs}
    backup = _backup_json(site, post, ctx.day, "seo_auto", {"before": fields_before, "after": values})
    at = store.now().isoformat(timespec="seconds")
    for r in recs:
        r.update(result="saving", backup=backup, at=at)
        _put(site.domain, r)
    error = ""
    try:
        ok = wp.set_seo_meta(post["kind"], post["id"], keep_modified=True, **values)
    except Exception as exc:            # a timeout after WordPress stored the values: read them before deciding
        error = f"{type(exc).__name__}: {str(exc)[:120]}"
        try:
            now = wp.get_seo_meta(post["kind"], post["id"]) or {}
            ok = all(_plain(now.get(f)) == _plain(v) for f, v in values.items())
        except Exception:
            for r in recs:
                r.update(result="unconfirmed", detail=f"write raised {error}; the fields could not be read back")
                _put(site.domain, r)
            return recs
    if not ok:
        for r in recs:
            r.update(result="error", detail=("WordPress did not store the values" + (f" ({error})" if error else "")
                                             + "; nothing else was changed"))
            _put(site.domain, r)
        return recs
    after = getattr(wp, "last_modified", None)
    kept = not (after and post.get("modified") and after != post["modified"])
    time.sleep(RECHECK_WAIT)
    live = _look(post["link"] if post.get("link") else recs[0]["url"])
    # review R3: a wall for this runner (a challenge, or a plain 401/403/429: fixer.walled) is not the page failing
    if not _ok(live) and not walled(live):
        time.sleep(RECHECK_WAIT)
        live = _look(recs[0]["url"])
    if not _ok(live) and not walled(live):
        restore = {f: fields_before.get(f, "") for f in values}
        try:
            with restoring():
                back = wp.set_seo_meta(post["kind"], post["id"], keep_modified=True, **restore)
        except Exception:
            back = False
        for r in recs:
            r.update(result="reverted" if back else "revert_failed", kept_modified=kept, live_status=live.status,
                     detail=f"live page answered HTTP {live.status} after the write; "
                            + ("the fields were restored" if back else "restoring the fields failed: restore them from the backup"))
            _put(site.domain, r)
        if not back:
            store.add_action(site.domain, f"SEO title/description write on {recs[0]['url']} could not be undone automatically: "
                             f"restore the fields from {backup}", "fix", ctx.owner, link=recs[0]["url"],
                             key=f"seo-auto-restore-{site.domain}-{post['id']}")
        return recs
    for r in recs:
        r.update(kept_modified=kept, detail=f"SEO {FIELD[r['fix']]} written ({r['how']})"
                 + ("" if kept else "; modified date moved although the helper was asked to keep it"))
        judge(r, live)
        # v15 (C25.7, review R3): a page walled for this runner (plantastichaven's 403): the stored field confirms the
        # write (stored_confirmed), only a crawl fetched after the save confirms what the page serves
        if r["result"] == "unverified" and walled(live):
            if how := confirm_walled(r, wp):
                r.update(result="live", verified_by=how, detail=f"{r['detail']}; confirmed in {WALLED_HOW[how]}")
            elif r.get("stored_confirmed"):
                r["detail"] += "; the SEO field holds the new text, the served page waits for a crawl after the save"
        _put(site.domain, r)
    return recs


# ---------------- the run ----------------

def waiting_reason(wp) -> str:
    """What this site lacks for an engine SEO field write, named exactly (v15, C25.3), or "" when nothing: the AEO
    helper answering at all, its seo_meta and keep_modified features, and Yoast or Rank Math as the helper reports it
    (never a date move for a title)."""
    if hasattr(wp, "helper"):
        info = wp.helper() or {}
    else:
        feats = set(wp.helper_features()) if hasattr(wp, "helper_features") else set()
        plugin = wp.seo_plugin() if hasattr(wp, "seo_plugin") else "none"
        info = {"features": feats, "seo_plugin": plugin} if feats or plugin != "none" else {}
    if not info:
        return ("the AEO helper does not answer on this site (not installed, switched off, or this login may not see "
                "/wp-json/aeo/v1/ping): install it with `aeo helper`")
    feats = set(info.get("features") or ())
    lacks = [f"the helper's {f} feature" for f in ("seo_meta", "keep_modified") if f not in feats]
    plugin = str(info.get("seo_plugin") or "none")
    if plugin not in ("yoast", "rankmath"):
        lacks.append(f"Yoast or Rank Math (the helper reports SEO plugin: {plugin})")
    if not lacks:
        return ""
    return "missing " + " and ".join(lacks) + " (never a date move for a title)"


def run(ctx: Ctx, site: Site, apply: bool = False, stale: str = "") -> dict:
    """seo_title / seo_description for one site (module docstring). Dry run (planned, nothing written) unless `apply`.
    `stale` (v18, C27.E: the doctor finds the Search Console data stale): like a Google update hold, only the reasons
    that judge no traffic (HOLD_SAFE: a missing or cut-off field) run."""
    from .. import control
    from . import refresh as R
    from .fixer import APPLIED, _own_hold, _sibling_hold, own_edits
    from ..wp import NoAccess, WordPress, auth_for
    kinds = enabled_kinds(ctx, site)
    if not kinds:
        return {"planned": 0, "reason": "seo_title / seo_description not switched on" if site.wordpress else "not WordPress"}
    plan: dict = {"day": str(ctx.day), "kinds": kinds, "picked": [], "skipped": []}
    held, why = R.hold(ctx.day, site.domain)
    if stale and not held:
        held, why = True, stale
    reasons = {k: kind_reasons(ctx.cfg, k) for k in kinds}
    if held and site.domain not in control.settings()["paused"]:
        # a Google update hold stops what judges clicks (no_query, ctr); a field that is missing or cut off judges no
        # traffic change and still runs (2026-12-09 descriptions; v14 titles and cut-off fields too, C24.E)
        reasons = {k: tuple(r for r in v if r in HOLD_SAFE) for k, v in reasons.items()}
        reasons = {k: v for k, v in reasons.items() if v}
        if reasons:
            kinds, held = list(reasons), False
            plan["kinds"], plan["update_hold"] = kinds, why
    if site.domain in control.settings()["paused"]:
        held, why = True, "site paused"
    if held:
        plan["held"] = why
        store.write_json(store.data("seo_auto", f"{site.domain}.json"), plan)
        return {"planned": 0, "held": why}
    cands, stats = candidates(site, ctx.day, kinds, reasons)
    plan.update(candidates=len(cands), stats=stats)
    out: dict = {"candidates": len(cands)}
    wp = WordPress(site.domain) if auth_for(site.domain) else None
    need = ("the AEO helper with seo_meta and keep_modified and Yoast or Rank Math are needed (never a date move for a "
            "title)")
    if wp is not None:
        if why_not := waiting_reason(wp):
            plan["waiting"] = out["waiting"] = why_not
    elif apply:
        plan["waiting"] = out["waiting"] = "no WP_AUTH secret"
    elif cands and not public_ready(site):
        # a dry run without the login: what the public site shows (the helper's REST route, the SEO plugin's mark)
        plan["waiting"] = out["waiting"] = need + " (seen from the public site)"
    if plan.get("waiting"):
        store.write_json(store.data("seo_auto", f"{site.domain}.json"), plan)
        return out
    if apply:
        try:
            reconcile(site, wp)
        except Exception as exc:
            ctx.log(f"[{site.domain}] seo_auto reconcile: {type(exc).__name__}: {str(exc)[:120]}")
    rows = _history(site.domain)
    used = {k: used_today(rows, k, ctx.day) for k in kinds}
    caps = {k: daily_cap(ctx.cfg, k) for k in kinds}
    mine = own_edits(site, ctx.day, rows)
    ai_left = [AI_TRIES]
    taken = taken_fields(site)
    moved = False
    for cand in cands:
        if all(used[k] >= caps[k] for k in kinds):
            break
        todo = {k: v for k, v in cand["reasons"].items() if used[k] < caps[k]}
        if not todo:
            continue
        cand = {**cand, "reasons": todo}
        reason = _sibling_hold(site, cand["url"], ctx.day) or _own_hold(mine, cand["url"])
        if reason:
            plan["skipped"].append({"url": cand["url"], "reason": reason})
            continue
        # v25 (C36): nothing read for a write that could not be sent (budget, slots, churn), nor on a noindexed page or
        # one whose address redirects
        from .. import allocation, pagestate
        if apply and wp is not None:
            waits = {k: w for k in todo if (w := allocation.gate(site.domain, k, ctx.day))}
            if len(waits) == len(todo):
                plan["skipped"].append({"url": cand["url"], "reason": next(iter(waits.values()))})
                out["write_wait"] = next(iter(waits.values()))
                break
            if waits:
                cand = {**cand, "reasons": {k: v for k, v in todo.items() if k not in waits}}
        # the gate the allocation's bids share (churn, holdout, one kind per page, page state; a missing field is never
        # deferred or held out), per kind with its own reasons
        held = {k: w for k in cand["reasons"] if (w := (allocation.writable(site.domain, k, cand["url"], ctx.day, cand["reasons"][k])
                                                         if apply and wp is not None else
                                                         pagestate.blocked(site.domain, cand["url"], ctx.day, live_only=True)))}
        if len(held) == len(cand["reasons"]):
            plan["skipped"].append({"url": cand["url"], "reason": next(iter(held.values()))})
            continue
        cand = {**cand, "reasons": {k: v for k, v in cand["reasons"].items() if k not in held}}
        live = _look(cand["url"])
        if not _ok(live):
            plan["skipped"].append({"url": cand["url"], "reason": f"the live page did not answer 200 (HTTP {live.status}): not touched"})
            continue
        if apply and wp is not None:      # the look just made is today's live evidence (C36.C): noindexed, no write
            st = pagestate.classify(cand["url"], live, ctx.day)
            if st.get("state") == "redirect":     # it followed redirects (a 301 and a 302 look alike): never recorded;
                reason = pagestate.check_before_save(site.domain, cand["url"], ctx.day)   # the unfollowed look decides
            else:
                pagestate.record(site.domain, cand["url"], {**st, "source": "seo-auto's live look"})
                reason = pagestate.reason(st)
            if reason:
                plan["skipped"].append({"url": cand["url"], "reason": reason})
                continue
        try:
            post = wp.find(cand["url"]) if wp is not None else public_post(site, cand["url"], live.text)
        except NoAccess as exc:
            out["error"] = f"WordPress refused: {exc}"
            break
        except Exception as exc:
            plan["skipped"].append({"url": cand["url"], "reason": f"post not read ({type(exc).__name__})"})
            continue
        if not post or norm_url(post.get("link") or "") != norm_url(cand["url"]):
            plan["skipped"].append({"url": cand["url"], "reason": "no published post at this address"})
            continue
        reason = _sibling_hold(site, cand["url"], ctx.day, post["id"]) or _own_hold(mine, cand["url"], post["id"])
        if reason:
            plan["skipped"].append({"url": cand["url"], "reason": reason})
            continue
        fields = None
        if wp is not None:
            try:
                fields = wp.get_seo_meta(post["kind"], post["id"])
            except NoAccess as exc:
                out["error"] = f"WordPress refused: {exc}"
                break
            if fields is None and apply:
                plan["skipped"].append({"url": cand["url"], "reason": "the SEO fields cannot be read (helper seo_meta, Yoast or Rank Math)"})
                continue
        props, nots = plan_page(ctx, site, cand, post, live.text, fields, ai_left, taken, live.headers)
        for k, w in nots.items():
            plan["skipped"].append({"url": cand["url"], "kind": k, "reason": w})
        if not props:
            continue
        rid = _record_id(site, post["id"], ctx.day)
        recs = []
        for kind, p in props.items():
            f = FIELD[kind]
            rec = {"id": rid, "date": str(ctx.day), "url": cand["url"], "fix": kind, "post_id": post["id"], "kind": post["kind"],
                   "result": "planned", "detail": "", "before": {f: str((fields or {}).get(f, p["served"]))},
                   "served_before": p["served"], "after": {f: p["value"]}, "reasons": p["reasons"], "how": p["how"],
                   "query": cand["query"], "impressions": cand["impressions"], "clicks": cand["clicks"],
                   "expected_clicks": cand["expected_clicks"]}
            if p.get("drafted_by"):
                rec["drafted_by"] = p["drafted_by"]
            recs.append(rec)
        entry = {"url": cand["url"], "query": cand["query"], "gap": cand["gap"],
                 "changes": [{"kind": r["fix"], "before": r["served_before"], "after": r["after"][FIELD[r["fix"]]],
                              "reasons": r["reasons"], "how": r["how"]} for r in recs]}
        if not apply:
            plan["picked"].append(entry)
            for r in recs:
                used[r["fix"]] += 1
            continue
        check = _validate(ctx, site, cand["url"], [r["fix"] for r in recs], post["id"], {r["fix"]: r["reasons"] for r in recs})
        if check:
            plan["skipped"].append({"url": cand["url"], "reason": check})
            continue
        before = {f: str((fields or {}).get(f) or "") for f in ("title", "description")}
        try:
            write(ctx, site, wp, post, recs, before)
        except NoAccess as exc:
            for r in recs:
                r.update(result="error", detail=f"WordPress refused: {exc}")
                _put(site.domain, r)
            out["error"] = f"WordPress refused: {exc}"
            break
        for r in recs:
            used[r["fix"]] += 1
            out[f"{r['fix']}_{r['result']}"] = out.get(f"{r['fix']}_{r['result']}", 0) + 1
        if any(r.get("result") not in ("error", "skipped", "planned") for r in recs):
            allocation.spend(site.domain, recs[0]["fix"], ctx.day, url=cand["url"])    # one request: the fields go in one write
        entry["result"] = recs[0]["result"]
        plan["picked"].append(entry)
        ctx.log(f"[{site.domain}] seo_auto {rid}: {recs[0]['result']} {cand['url']}")
        mine = own_edits(site, ctx.day)
        if any(r.get("kept_modified") is False for r in recs):
            moved = True            # the helper did not keep the date: no more writes on this site today
            plan["stopped"] = "the modified date moved although the helper was asked to keep it"
            break
    # v13: "written" counts saves that went through (fixer.APPLIED), "live" those seen on a cache-bypassing fetch;
    # an error, a revert or a save that may not have landed is neither
    results = [e.get("result") for e in plan["picked"]]
    if apply:
        out["written"] = sum(1 for r in results if r in APPLIED)
        out["live"] = sum(1 for r in results if r == "live")
    else:
        out["planned"] = len(plan["picked"])
    plan["counts"] = {k: v for k, v in out.items() if isinstance(v, int)}
    store.write_json(store.data("seo_auto", f"{site.domain}.json"), plan)
    if apply and plan["picked"]:
        other = len(results) - out["written"]
        store.log_run("seo_auto", site.domain, f"{out['written']} of {len(results)} pages saved ({out['live']} seen live)"
                      + (f", {other} not saved or unknown" if other else "") + ": titles/descriptions from the page's own words"
                      + ("; stopped: a date moved" if moved else ""), ctx.day)
    return out
