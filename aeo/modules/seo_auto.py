"""Engine-written SEO titles and meta descriptions (auto_fix kinds `seo_title` and `seo_description`).

Owner decision (2026-12-08): edits that add no new facts publish on their own. A title or description built only from
the page's own words is such an edit; one that would need a new fact is never written. Each kind has its own switch
(auto_fix, the dashboard's fix switches) and its own daily cap (sites.yaml `seo_title.daily_cap`,
`seo_description.daily_cap`, default DAILY_CAP pages a site a day).

Which pages (candidates, Search Console page x query data in data/search, the crawler's audit in data/audit):
  ctr         the page's queries in positions 1-MAX_POSITION had MIN_CTR_IMPRESSIONS+ impressions over 28 days and
              its CTR on them is under CTR_GAP_SHARE of what those positions earn. What a position earns: the site's
              own non-branded CTR at that position where it has SITE_CURVE_MIN_IMPRESSIONS+ impressions there over
              SITE_CURVE_MIN_PAGES+ pages, and
              never more than the published industry curve (aeo/vendor/search_console_seo/ctr_curve.json, gsc.curve):
              the lower of the two, so a site whose results all get few clicks is judged against itself.
  missing     the page serves no title (or only the site name) or no meta description.
  truncated   the served title is over TITLE_MAX characters or ends in an ellipsis; the description ends in one or
              is over fixer.DESC_MAX (a hand-set one over that is meta_trim's).
  no_query    the field does not hold every word of the page's main query: its top non-branded query in positions
              1-MAX_POSITION with MIN_QUERY_IMPRESSIONS+ impressions and 2+ content words.
Left out: anything not a 200, indexable article of the site, a page with an open or recent refresh (refresh._busy:
a refresh may set the title), a page the owner gave a title or description (`aeo decide seo_meta`, any seo_meta or
seo_meta_revert record, a pending seo_meta decision), a page where this kind was written within REEDIT_DAYS or ever
reverted, and a post this engine (fixer.OWN_HELD) or a sibling saved within fixer.EDIT_HOLD_DAYS.

What is written (compose_title, compose_description; deterministic first, no AI needed):
  title        with no_query: the query's words as the page's own H1, headings or text phrase them (that casing,
               the site's title style), leading the current title ("<phrase>: <title>"), else its first segment,
               else the H1, keeping the site's brand suffix (" | Brand", the pattern most of its titles use); with
               truncated alone: the title cut at a segment boundary (": ", " - ", " | ", " (") keeping the query;
               with missing: the H1 with the suffix. At most TITLE_MAX characters, at least TITLE_MIN.
  description  the page's own first answer-like sentence(s) of running text (fixer.prose_paragraphs: never a callout,
               quote, table, box or list), whole, preferring the first one holding the main query, a second
               adjacent sentence when it fits; a long sentence is cut at a clause end (fixer.trim_description). No
               question, first person, filler ("In this article"), call to action or year. TITLE_MAX / DESC_CUT.
  AI           with a drafting provider (aeo/llm.py), on pages that are neither YMYL nor product pages
               (tier_a.is_ymyl / is_product), the model proposes first (AI_TRIES a site a run); its text is used
               only when it passes the same checks, else the deterministic text is.
Every text passes grounding_problem: Tier A's no-new-facts checks (tier_a._new_facts: every content word on the page,
lemmatised; each number with its word; no negation the page does not make), no claim word, superlative or
comparative the page does not use, no address, no markup, no first person and no year the current field does not
already have (a year is never added to look fresh).

Every write: the switch, the site not paused, no Google update hold (refresh.hold / updates.evaluation_hold), the
action-plan check (fixer.validate_plan, fail closed), the helper with seo_meta and keep_modified (never a date
move: without them nothing is written), the live page answering 200 before, a JSON backup of the fields
(backups/<domain>/<id>-<day>-seo_auto.json), the records written `saving` before the write, one write through the
helper for the page's kinds, then a cache-busted live re-check: a page that stops answering 200 gets its fields
restored at once (result `reverted`); otherwise live / saved / unverified (fixer.judge). One record per kind in
data/fixes/<domain>.json (fix seo_title / seo_description: before, after, reasons, query, how, backup), measured by
impact.py like any fix. `aeo decide seo_meta_revert <url>` restores the fields (seo_meta.revert), and the page is
never written again by this module after that. The run's picks and skips: data/seo_auto/<domain>.json.
"""
from __future__ import annotations

import html as H
import json
import re
import time
from collections import Counter
from datetime import date, timedelta

from .. import store
from ..config import Site, norm_url
from ..http import fetch, fetch_as, is_challenge
from . import Ctx

KINDS = ("seo_title", "seo_description")
FIELD = {"seo_title": "title", "seo_description": "description"}
DAILY_CAP = 5                    # pages a site a day, per kind
REEDIT_DAYS = 90                 # a page's field written by this module is not written again for this long
AI_TRIES = 6                     # AI proposals asked per site per run, at most
MAX_POSITION = 20
MIN_CTR_IMPRESSIONS = 100        # impressions in positions 1-MAX_POSITION over 28 days behind a CTR verdict
CTR_GAP_SHARE = 0.5              # CTR under this share of what the positions earn is "well below"
MIN_GAP_CLICKS = 2.0             # ...and at least this many clicks short over 28 days
MIN_QUERY_IMPRESSIONS = 10       # the main query's impressions over 28 days, at least
SITE_CURVE_MIN_IMPRESSIONS = 300  # a position's own-site CTR is used with this many non-branded impressions there
SITE_CURVE_MIN_PAGES = 5          # ...over at least this many pages (one page never sets the bar for itself)
TITLE_MAX, TITLE_MIN = 60, 20
DESC_MIN = 70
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
    q = re.sub(r"[^a-z0-9]+", "", query.lower())
    names = [*site.brand_names, site.name, site.domain.split(".")[0], *getattr(site, "brand_terms", [])]
    return any(len(n) >= 4 and n in q for n in (re.sub(r"[^a-z0-9]+", "", str(x or "").lower()) for x in names))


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


def supported_phrase(query: str, sources: list[str]) -> str:
    """The query's words, in its order, as one of `sources` (the H1, headings, page text) writes them: that exact
    text, or "" when no source has them together (so the title never words the query in a way the page does not)."""
    words = re.findall(r"[a-z0-9][a-z0-9'’]*", query.lower())
    if len(words) < 2:
        return ""
    pat = re.compile(r"(?<![\w'’-])" + r"[\s\-–]+".join(re.escape(w) for w in words) + r"(?![\w'’-])", re.I)
    for src in sources:
        m = pat.search(_plain(src))
        if m:
            return m.group(0)
    return ""


def _segments(core: str) -> list[str]:
    """The title's leading parts at its separators: "A: B - C" -> ["A", "A: B", "A: B - C"]."""
    cuts = [m.start() for m in re.finditer(r":\s|\s[|\-–—·]\s|\s\(", core)]
    return [core[:c].rstrip(" :|-–—·(") for c in cuts if c > 0] + [core]


# ---------------- the no-new-facts check ----------------

def grounding_problem(text: str, page: str, context: str = "", old: str = "", cap: int = TITLE_MAX) -> str:
    """Why `text` may not go into the field ('' when it may). Tier A's checks (tier_a._new_facts: every content word on
    the page or its title/H1 `context`, lemmatised; each number on the page with its word; no negation the page does
    not make), plus: no markup, at most `cap` characters, no address, no claim word, superlative or comparative the page
    does not use, no first person and no year that the field's current text `old` does not already have."""
    from .tier_a import (CLAIM_WORDS, COMPARATIVE, FIRST_PERSON_ANY, NUMBER, URLISH, _new_facts, sentences)
    s = _plain(text)
    if not s:
        return "empty"
    if "<" in s or ">" in s:
        return "markup"
    if len(s) > cap:
        return f"{len(s)} characters (at most {cap})"
    for y in YEAR.findall(s):
        if y not in _plain(old):
            return f"adds the year {y}"
    if FIRST_PERSON_ANY.search(s) and not FIRST_PERSON_ANY.search(_plain(old)):
        return f"first person ({FIRST_PERSON_ANY.search(s).group(0)!r})"
    hay = _plain(f"{context}\n{page}")
    low = hay.lower()
    page_words = set(re.findall(r"[\w'#+-]+", low))
    for u in URLISH.findall(s):
        if u.lower().rstrip(".,;:)") not in low:
            return f"address {u!r} is not in the page"
    for m in NUMBER.finditer(s):
        if not re.search(rf"(?<![\d.,]){re.escape(m.group(0))}(?![\d])", hay):
            return f"number {m.group(0)} is not in the page"
    for w in re.findall(r"[\w#'-]+", s.lower()):
        if (w in CLAIM_WORDS or COMPARATIVE.fullmatch(w)) and w not in page_words:
            return f"claim word {w!r} is not in the page"
    for m in re.finditer(r"\b(\w+er) than\b", s, re.I):
        if m.group(1).lower() not in page_words:
            return f"comparison {m.group(0)!r} is not in the page"
    sents = [hay[a:z] for a, z in sentences(hay)] or [hay]
    # a title's separators are no sentence ends: check it as one phrase
    return _new_facts(s.replace(" | ", ", ").replace(": ", ", "), sents)


# ---------------- composition (deterministic) ----------------

def compose_title(cur: str, h1: str, sources: list[str], query: str, suffix: str, reasons: list[str],
                  own: str = "") -> tuple[str, str]:
    """(new title, how) or ("", why not). `cur` the served title, `sources` the H1, headings and page text, `suffix`
    the site's brand suffix, `own` the brand suffix this title ends with (trailing_brand)."""
    cur = _clean(cur)
    own = own or (suffix if suffix and cur.lower().endswith(suffix.lower()) else "")
    core = (cur[: -len(own)].rstrip() if own else cur) or _clean(h1)
    h1 = _clean(h1)
    style = _title_style(core or h1)
    # the title's own suffix; the site's on a page with no title; none on a page whose title goes without (its choice)
    sfx = own or (suffix if not cur else "")
    fits = lambda t: TITLE_MIN <= len(t) <= TITLE_MAX
    if "no_query" in reasons and query:
        phrase = supported_phrase(query, sources)
        if not phrase:
            return "", "the page never writes the query's words together: not put in the title"
        lead = _cased(phrase, style)
        lead_words = set(_words(lead))
        rest = [x for x in dict.fromkeys([core, *_segments(core)[:-1][::-1], h1]) if x]
        for tail in rest:
            if lead.lower() in tail.lower():
                continue
            tail_words = set(_words(tail))
            if lead_words and len(lead_words & tail_words) >= 0.5 * len(lead_words):
                continue        # the tail repeats most of the query: "Pothos Care: Pothos Care Guide" is not written
            for t in (f"{lead}: {tail}{sfx}", f"{lead}: {tail}" if sfx else ""):
                if t and fits(t):
                    return t, "query phrase leads the title"
        if fits(f"{lead}{sfx}") and len(set(_words(core)) - lead_words) <= 1:
            return f"{lead}{sfx}", "query phrase as the title"
        return "", "no title with the query phrase fits 60 characters"
    if "truncated" in reasons:
        # only the brand goes: a title cut inside its own words loses what it says (and Google shows the site name)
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
    each as its sentences."""
    from .fixer import mask, prose_paragraphs
    from .refresh import visible
    from .tier_a import sentences
    masked = mask(raw or "")
    out = []
    for pm, _ in prose_paragraphs(raw or "", masked)[:limit]:
        text = _dashes(raw, *visible(raw, pm.start(2), pm.end(2), masked)).strip()
        if text:
            out.append([text[a:z].strip() for a, z in sentences(text)])
    return out


def _answer_like(s: str, old: str) -> bool:
    from .tier_a import FIRST_PERSON_ANY
    n = len(s.split())
    return (8 <= n <= 45 and s.endswith(".") and "?" not in s and not FILLER.search(s) and not CALL_TO_ACTION.search(s)
            and s[:1].isupper() and not FRAGMENT.search(s)
            and not FIRST_PERSON_ANY.search(s) and not any(y not in old for y in YEAR.findall(s)) and ":" not in s[-3:]
            and "|" not in s and not s.lstrip().startswith(("-", "•", "*")))


def compose_description(cur: str, paragraphs: list[list[str]], query: str, reasons: list[str]) -> tuple[str, str]:
    """(new description, how) or ("", why not): the page's own sentences, whole (a long one cut at a clause end)."""
    from .fixer import DESC_CUT, trim_description
    if not ({"missing", "truncated"} & set(reasons)):
        # a description someone wrote is not swapped for a page sentence: only an AI proposal within the page's words
        return "", "the description is written and whole: only an AI proposal may replace it"
    cur = _plain(cur)
    flat = [(i, j, s) for i, p in enumerate(paragraphs) for j, s in enumerate(p)]
    ok = [(i, j, s) for i, j, s in flat if _answer_like(s, cur)]
    if not ok:
        return "", "no answer-like sentence in the page's first paragraphs"
    with_q = [x for x in ok if has_query(x[2], query)] if query else []
    picks = with_q[:1] if with_q else [x for x in ok if x[0] < 3][:1]
    if not picks:
        return "", "no answer-like sentence in the page's first 3 paragraphs"
    i, j, first = picks[0]
    text = first
    if len(text) > DESC_CUT:
        cut = trim_description(text)
        if not cut or (query and has_query(text, query) and not has_query(cut, query)):
            return "", "its first answer-like sentence is too long and has no clause end to cut at"
        return cut, "the page's own sentence, cut at a clause end"
    nxt = paragraphs[i][j + 1] if j + 1 < len(paragraphs[i]) else ""
    if nxt and _answer_like(nxt, cur) and len(f"{text} {nxt}") <= DESC_CUT:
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
              "name, brand, price, superlative, comparison, claim or promise that is not in the page. No first person. "
              "Keep the brand suffix given, if any. Plain text."),
    "description": ("You write the meta description of a web page, at most 155 characters, one or two sentences that "
                    "answer the searcher's query the way the page does. Use only words, names and numbers in the page text "
                    "given. Never add a number, year, date, name, brand, price, superlative, comparison, claim or promise that "
                    "is not in the page. No first person, no 'In this article', no call to action. Plain text."),
}


def ai_propose(ctx: Ctx, url: str, field: str, cur: str, query: str, suffix: str, page: str, context: str) -> tuple[str, str, dict | None]:
    """(text, problem, drafted_by): the model's proposal when it passes grounding_problem, else ('', why)."""
    from ..llm import drafted_by
    if not getattr(ctx.drafter, "available", False):
        return "", "no drafting provider", None
    cap = TITLE_MAX if field == "title" else 155
    out = ctx.drafter.json(AI_SYSTEM[field], f"Page: {url}\nCurrent {field}: {cur or '(none)'}\nMain search query: {query or '(none)'}\n"
                                             + (f"Brand suffix: {suffix}\n" if field == "title" and suffix else "")
                                             + f"\nPage text:\n{page[:8000]}\n\nWrite the {field}.", AI_SCHEMA,
                           max_tokens=600, tier="standard")
    by = drafted_by(ctx.drafter) if out else None
    text = _plain((out or {}).get("text"))
    if not text:
        return "", "no draft", by
    problem = grounding_problem(text, page, context, cur, cap)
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


def enabled_kinds(ctx: Ctx, site: Site) -> list[str]:
    try:
        on = ctx.cfg.fixes_for(site)
    except Exception:
        return []
    return [k for k in KINDS if k in on] if site.wordpress else []


def ctr_curve(rows: list[dict], site: Site):
    """expected(position) -> CTR: the lower of the site's own non-branded CTR at that rounded position (where it has
    SITE_CURVE_MIN_IMPRESSIONS+ impressions over SITE_CURVE_MIN_PAGES+ pages) and the industry curve (gsc.curve); the industry curve alone elsewhere.
    Returns (expected, {position: own CTR} for the report)."""
    from .gsc import curve
    default = curve()
    agg: dict[int, list[float]] = {}
    for r in rows:
        pos = float(r.get("position") or 0)
        if 0 < pos <= MAX_POSITION and not _branded(str(r.get("query") or ""), site):
            a = agg.setdefault(max(1, round(pos)), [0.0, 0.0, set()])
            a[0] += float(r.get("clicks") or 0)
            a[1] += float(r.get("impressions") or 0)
            a[2].add(norm_url(str(r.get("page") or "")))
    own = {p: c / i for p, (c, i, pages) in agg.items() if i >= SITE_CURVE_MIN_IMPRESSIONS and len(pages) >= SITE_CURVE_MIN_PAGES}

    def expected(pos: float) -> float:
        d = default(pos)
        o = own.get(max(1, round(pos)))
        return min(d, o) if o is not None else d
    return expected, {p: round(v, 4) for p, v in sorted(own.items())}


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


def candidates(site: Site, day: date, kinds: list[str]) -> tuple[list[dict], dict]:
    """Pages to look at today, most clicks short first (then impressions), with each kind's reasons. Returns
    (candidates, stats)."""
    from ..searchdata import load
    from . import refresh as R
    sd = load(site.domain)
    audit = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    audit = {norm_url(r["url"]): r for r in (audit.values() if isinstance(audit, dict) else []) if isinstance(r, dict) and r.get("url")}
    expected, own = ctr_curve(sd.queries, site)
    suffix = brand_suffix([r.get("title") or "" for r in audit.values() if r.get("kind") in ("article", "home")], site)
    busy = R._busy(R.load(site.domain), day, rejected=True)
    owner = _owner_set(site)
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
    by_page: dict[str, list[dict]] = {}
    for q in sd.queries:
        by_page.setdefault(norm_url(str(q.get("page") or "").split("#")[0]), []).append(q)
    stats = Counter()
    out = []
    for k, row in audit.items():
        if (row.get("kind", "article") != "article" or str(row.get("status", 200)) != "200" or row.get("noindex")
                or not site.owns(row["url"]) or k in busy):
            continue
        if k in owner or "*" in owner:
            stats["owner_set"] += 1
            continue
        qs = [q for q in by_page.get(k, []) if 0 < float(q.get("position") or 0) <= MAX_POSITION]
        top = [q for q in qs if not _branded(str(q["query"]), site) and float(q.get("impressions") or 0) >= MIN_QUERY_IMPRESSIONS
               and len(_words(str(q["query"]))) >= 2]
        top.sort(key=lambda q: (-float(q["impressions"]), -float(q["clicks"]), str(q["query"])))
        query = str(top[0]["query"]) if top else ""
        imp = sum(float(q.get("impressions") or 0) for q in qs)
        clicks = sum(float(q.get("clicks") or 0) for q in qs)
        exp_clicks = sum(float(q.get("impressions") or 0) * expected(float(q["position"])) for q in qs)
        ctr_gap = imp >= MIN_CTR_IMPRESSIONS and clicks < CTR_GAP_SHARE * exp_clicks and exp_clicks - clicks >= MIN_GAP_CLICKS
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
        if query:
            if title and not has_query(title, query):
                reasons["seo_title"].append("no_query")
            if desc and not has_query(desc, query):
                reasons["seo_description"].append("no_query")
        if ctr_gap:
            for v in reasons.values():
                v.append("ctr")
        want = {}
        for kind in kinds:
            rs = reasons[kind]
            if not rs or k in never[kind] or k in recent[kind]:
                if rs and (k in never[kind] or k in recent[kind]):
                    stats[f"{kind}_held_by_history"] += 1
                continue
            # a page nobody sees is no priority: anything but a missing field needs impressions behind it
            if "missing" not in rs and imp < MIN_CTR_IMPRESSIONS / 2:
                continue
            want[kind] = rs
        if not want:
            continue
        for kind in want:
            stats[f"{kind}_candidates"] += 1
        out.append({"url": row["url"], "title": title, "description": desc, "h1": _plain(row.get("h1")), "query": query,
                    "impressions": round(imp), "clicks": round(clicks), "expected_clicks": round(exp_clicks, 1),
                    "gap": round(max(0.0, exp_clicks - clicks), 1), "reasons": want, "suffix": suffix})
    out.sort(key=lambda c: (-c["gap"], -c["impressions"], c["url"]))
    stats["pages"] = len(out)
    return out, {**dict(stats), "suffix": suffix, "own_ctr": own}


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


def _live(url: str):
    from .fixer import busted
    return fetch_as(busted(url), "Googlebot")


def _ok(live) -> bool:
    return live.status == 200 and not is_challenge(live.status, live.headers, live.text)


def plan_page(ctx: Ctx, site: Site, cand: dict, post: dict, live_html: str, fields: dict | None,
              ai_left: list[int]) -> tuple[dict, dict]:
    """({kind: {"value", "how", "reasons", "drafted_by"?}}, {kind: why not}) for one page, read fresh."""
    from ..page import parse
    from . import refresh as R
    from .fixer import TEMPLATE_VAR
    from .tier_a import is_product, is_ymyl
    page = parse(cand["url"], live_html)
    served = {"title": _plain(page.title), "description": _plain(page.meta_description)}
    shown = {"title": _clean(page.title), "description": _clean(page.meta_description)}   # as written, for composing
    raw = post.get("raw") or ""
    text = R.page_text(raw)
    h1 = _clean(page.h1 or cand.get("h1") or post.get("title"))
    heads = [t for lvl, t in page.headings if lvl in (2, 3)]
    context = "\n".join([served["title"], h1, cand.get("suffix") or "", *heads])
    sources = [h1, *heads, text]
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
            value, problem, by = ai_propose(ctx, cand["url"], field, cur, cand["query"], cand["suffix"], text, context)
            how = "AI proposal within the page's words" if value else ""
            if not value:
                by = None
        if not value:
            if field == "title":
                value, how = compose_title(shown[field], h1, sources, cand["query"], cand["suffix"], now,
                                           trailing_brand(shown[field], site))
            else:
                value, how = compose_description(cur, paragraphs, cand["query"], now)
            if not value:
                why[kind] = how
                continue
            problem = grounding_problem(value, text, context, cur, TITLE_MAX if field == "title" else 155)
            if problem:
                why[kind] = f"the composed {field} fails the no-new-facts check: {problem}"
                continue
        if _plain(value) == cur:
            why[kind] = "the same as the page serves"
            continue
        out[kind] = {"value": _clean(value), "how": how, "reasons": now, "served": cur}
        if by:
            out[kind]["drafted_by"] = by
    return out, why


# ---------------- the write ----------------

def _put(domain: str, rec: dict) -> None:
    """Write one record (replacing the one with its id and kind) at once: a crash later never loses it."""
    p = store.data("fixes", f"{domain}.json")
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


def _validate(ctx: Ctx, site: Site, url: str, kinds: list[str], post_id) -> str:
    from .fixer import validate_plan
    action = {"title": f"{'+'.join(kinds)} on {url}", "target": url, "action_type": "metadata-change",
              "evidence": ("Search Console: the page ranks in positions 1-20 with CTR well below its positions, or its title or "
                           "description is missing, cut off or lacks its main query; the text uses only the page's own words "
                           "(no new facts: owner decision 2026-12-08)"),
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
    from .fixer import _backup_json, judge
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
    live = _live(post["link"] if post.get("link") else recs[0]["url"])
    if not _ok(live) and not is_challenge(live.status, live.headers, live.text):
        time.sleep(RECHECK_WAIT)
        live = _live(recs[0]["url"])
    if not _ok(live) and not is_challenge(live.status, live.headers, live.text):
        restore = {f: fields_before.get(f, "") for f in values}
        try:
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
        _put(site.domain, r)
    return recs


# ---------------- the run ----------------

def run(ctx: Ctx, site: Site, apply: bool = False) -> dict:
    """seo_title / seo_description for one site (module docstring). Dry run (planned, nothing written) unless `apply`."""
    from .. import control
    from . import refresh as R
    from .fixer import _own_hold, _sibling_hold, own_edits
    from ..wp import NoAccess, WordPress, auth_for
    kinds = enabled_kinds(ctx, site)
    if not kinds:
        return {"planned": 0, "reason": "seo_title / seo_description not switched on" if site.wordpress else "not WordPress"}
    plan: dict = {"day": str(ctx.day), "kinds": kinds, "picked": [], "skipped": []}
    held, why = R.hold(ctx.day, site.domain)
    if site.domain in control.settings()["paused"]:
        held, why = True, "site paused"
    if held:
        plan["held"] = why
        store.write_json(store.data("seo_auto", f"{site.domain}.json"), plan)
        return {"planned": 0, "held": why}
    cands, stats = candidates(site, ctx.day, kinds)
    plan.update(candidates=len(cands), stats=stats)
    out: dict = {"candidates": len(cands)}
    wp = WordPress(site.domain) if auth_for(site.domain) else None
    if apply:
        if wp is None:
            plan["waiting"] = out["waiting"] = "no WP_AUTH secret"
        else:
            feats = wp.helper_features() if hasattr(wp, "helper_features") else frozenset()
            if not {"seo_meta", "keep_modified"} <= set(feats) or wp.seo_plugin() not in ("yoast", "rankmath"):
                plan["waiting"] = out["waiting"] = ("the AEO helper with seo_meta and keep_modified and Yoast or Rank Math are "
                                                    "needed (never a date move for a title)")
                wp = None
    if apply and wp is None:
        store.write_json(store.data("seo_auto", f"{site.domain}.json"), plan)
        return out
    if apply:
        try:
            reconcile(site, wp)
        except Exception as exc:
            ctx.log(f"[{site.domain}] seo_auto reconcile: {type(exc).__name__}: {str(exc)[:120]}")
    rows = _history(site.domain)
    used = {k: sum(1 for r in rows if r.get("fix") == k and str(r.get("date")) == str(ctx.day) and r.get("result") in ATTEMPTS)
            for k in kinds}
    caps = {k: daily_cap(ctx.cfg, k) for k in kinds}
    mine = own_edits(site, ctx.day, rows)
    ai_left = [AI_TRIES]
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
        live = _live(cand["url"])
        if not _ok(live):
            plan["skipped"].append({"url": cand["url"], "reason": f"the live page did not answer 200 (HTTP {live.status}): not touched"})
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
        props, nots = plan_page(ctx, site, cand, post, live.text, fields, ai_left)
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
        check = _validate(ctx, site, cand["url"], [r["fix"] for r in recs], post["id"])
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
        entry["result"] = recs[0]["result"]
        plan["picked"].append(entry)
        ctx.log(f"[{site.domain}] seo_auto {rid}: {recs[0]['result']} {cand['url']}")
        mine = own_edits(site, ctx.day)
        if any(r.get("kept_modified") is False for r in recs):
            moved = True            # the helper did not keep the date: no more writes on this site today
            plan["stopped"] = "the modified date moved although the helper was asked to keep it"
            break
    out["planned" if not apply else "written"] = len(plan["picked"])
    plan["counts"] = {k: v for k, v in out.items() if isinstance(v, int)}
    store.write_json(store.data("seo_auto", f"{site.domain}.json"), plan)
    if apply and plan["picked"]:
        store.log_run("seo_auto", site.domain, f"{len(plan['picked'])} pages: titles/descriptions from the page's own words"
                      + ("; stopped: a date moved" if moved else ""), ctx.day)
    return out
