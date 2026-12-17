"""Content refreshes: win back pages that lost rankings, with exact, reviewable edits to the post.

A refresh is a list of ops applied to the post's raw WordPress content (Gutenberg blocks or classic HTML).
Every anchor is found by its *visible* text, so the same refresh can be checked against the public
rendered page (no login) and then applied to the raw post (WP_AUTH_<DOMAIN>).

  replace_paragraph       match, html   the one paragraph whose visible text contains `match`
  insert_after_paragraph  match, html
  insert_before_heading   match, html   the h2/h3/h4 whose visible text equals `match`
  insert_after_heading    match, html
  replace_heading         match, html   one heading of the same level
  remove_section          match, allow_drop   the heading and everything up to the next heading of the same or higher level
  remove_paragraph        match, allow_drop
  remove_jsonld           match         the one ld+json script whose text contains `match`
  insert_at_start         html          Tier A's answer-first summary (tier_a.place_summary), for the owner
  remove_sentences        paragraph_before, sentences, paragraph_after, paragraph_removed   Tier A's claim removals
                                        for the owner: the paragraph whose visible text is still exactly
                                        paragraph_before, cut as Tier A cuts (tier_a.remove_sentences); `match` is the
                                        removed text

Each op has `required`. Required ops all apply or nothing is saved; an optional op that cannot be applied
safely is skipped and reported. New html may use only p, h2-h4, ul, ol, li, strong, em, a, table parts and br,
with href as the only attribute and links only to the site's own live URLs. Nothing that holds an image, an
affiliate link, a shortcode or a plugin block is ever replaced or removed; every image and affiliate link of
the post must still be there afterwards, and every other link unless an op allows dropping it.

Lifecycle (data/refresh/<domain>.json): drafted → approved (owner: chat, dashboard or CLI) → published
(backup in backups/<domain>/, live re-check) → measured by impact.py as fix:refresh. A refresh whose anchors
no longer match is "stale".

Approval (docs/engine-contracts.md C3): every draft is AI output, and Google asks for a manual fact-check of all
of it, titles and descriptions included (https://developers.google.com/search/docs/fundamentals/using-gen-ai-content).
An approval applies only with `fact_checked: true` and the owner's own words (or a waived reason) for every
`evidence_needed` ask; otherwise the refresh keeps its status with `blocked`. No draft publishes without that,
`refresh` in auto_fix included. Owner evidence goes in verbatim (HTML-escaped) as its own paragraph under its
anchor heading, through the same guards and the same all-or-nothing rule as every other edit.

Pacing: at most 1 refresh published per site per day and 3 per rolling 7 days (the rest wait, still approved);
at most drafts_per_day engine drafts per site per day (sites.yaml drafting.drafts_per_site_per_day, default 2), drafted
every morning, none while a Google core or spam update rolls out and until Search Console data reaches a week after
it ends (aeo.modules.updates.evaluation_hold). A draft that grows the page by more than 60% carries `growth_warning`.
Each draft gets a before/after preview (reports/<day>/previews/<id>.html, `preview_file`), and every morning the
waiting drafts are listed in one GitHub issue (aeo/drafts_issue.py) that the owner approves with one comment
(`/approve-all`, `/approve 1,3`, `/reject 2`; aeo/comment_control.py): a batch approval is the owner's fact check for
the drafts it lists (approved.fact_check_evidence "owner batch approval #N"), pinned to their content (content_hash).

Tier A (aeo/modules/tier_a.py, auto_fix content_tier_a): edits that add no new facts publish without the fact check
(owner decision 2026-12-08). Everything else above still needs it.

Drafting order (draft_order): pages the content checks flag (aeo.quality: a past year presented as current, an
unverifiable first-person money or result claim) first, then pages that lost rankings. Drafts use the flagship tier
(aeo/llm.py) and record `drafted_by`; an edit or SEO title that only sets a year is dropped (the engine never moves a
date to look fresh: the content must change, and the owner fact-checks it).
"""
from __future__ import annotations

import hashlib
import html as H
import json
import re
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from html.parser import HTMLParser
from urllib.parse import urlsplit

import requests

from .. import coord, evidence, store
from ..config import Site, norm_url
from ..http import BROWSER, fetch, fetch_as, is_challenge
from ..page import AFFILIATE_HOST, AFFILIATE_PATH, parse
from ..wp import NoAccess, WordPress, WriteConflict, auth_for
from . import Ctx
from .fixer import BLOCK, OPAQUE, SHORTCODE, busted, mask

OPS = ("replace_paragraph", "insert_after_paragraph", "insert_before_heading", "insert_after_heading", "replace_heading",
       "remove_section", "remove_paragraph", "remove_jsonld",
       "insert_at_start",         # Tier A's answer-first summary on a YMYL page (aeo/modules/tier_a.py); never drafted by AI ops
       "remove_sentences")        # Tier A's claim removals for the owner (tier_a.remove_sentences); never drafted by AI ops
DRAFT_OPS = tuple(o for o in OPS if o not in ("insert_at_start", "remove_sentences"))
ALLOWED_TAGS = {"p", "h2", "h3", "h4", "ul", "ol", "li", "strong", "em", "a", "table", "thead", "tbody", "tr", "th", "td", "br"}
BLOCK_TAGS = {"p", "div", "section", "article", "header", "footer", "aside", "nav", "figure", "figcaption", "ul", "ol", "li",
              "table", "thead", "tbody", "tfoot", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6", "br", "hr",
              "blockquote", "details", "summary", "dl", "dt", "dd", "main", "pre"}
# blocks whose saved HTML is plain markup: safe to cut around or edit inside
CORE_SAFE = {"paragraph", "heading", "list", "list-item", "html", "freeform", "separator", "spacer", "group", "table",
             "quote", "columns", "column", "details", "core-embed", "preformatted", "verse", "pullquote"}
AFFILIATE_TEXT = re.compile(r"check price|\brel\s*=\s*[\"'][^\"']*sponsored|[?&]tag=[\w-]+-2\d|amzn\.to|amazon\.[a-z.]+/", re.I)
IMAGE = re.compile(r"<img\b|<figure\b[^>]*wp-block-image|<!--\s+wp:(image|gallery|cover|media-text)\b", re.I)
HREF = re.compile(r"""\bhref\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
SRC = re.compile(r"""\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
HEADING = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1\s*>", re.S | re.I)
LDJSON = re.compile(r"<script\b[^>]*type\s*=\s*[\"']application/ld\+json[\"'][^>]*>(.*?)</script\s*>", re.S | re.I)
STATUSES = ("drafted", "approved", "published", "failed", "stale", "rejected")
MAX_DRAFTS_PER_SITE = 2          # engine drafts per site per day (sites.yaml drafting.drafts_per_site_per_day)
COOLDOWN_DAYS = 60
PUBLISH_PER_DAY = 1              # refreshes published per site per day
PUBLISH_PER_WEEK = 3             # ... and per rolling 7 days
GROWTH_WARN = 0.6                # a draft growing the page by more than this share of words is flagged to the owner
MAX_EVIDENCE = 4
WAIVE_MAX = 500                  # characters of a waived reason kept on the approval record
EVIDENCE_KINDS = ("experience", "measurement", "photo", "source")
FACT_CHECK_DOC = "https://developers.google.com/search/docs/fundamentals/using-gen-ai-content"
# first-hand claims and prices only the owner can make: a draft op that adds one the page does not already carry is dropped
FIRST_HAND = re.compile(r"\b(?:we|i)(?:'ve| have)? (?:tested|tried|measured|grew|kept|used|noticed|found|compared|bought)\b"
                        r"|\bin (?:my|our) (?:experience|tests?|testing|home|garden|office)\b|\bour (?:tests?|testing|team)\b"
                        r"|\bhands-on\b|\bfirst-hand\b", re.I)
PRICE = re.compile(r"[$€£]\s?\d[\d,.]*|\b\d[\d,.]*\s?(?:usd|eur|gbp|dollars|euros|pounds)\b", re.I)


class RefreshError(Exception):
    """An op cannot be applied safely."""


class Stale(RefreshError):
    """An anchor is not in the post any more."""


# ---------------- visible text ----------------

_CHAR = {"‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'", "`": "'",
         "“": '"', "”": '"', "„": '"', "″": '"',
         "–": "-", "—": "-", "‒": "-", "−": "-", "×": "x", " ": " ", " ": " ", " ": " "}


def norm_text(s: str) -> str:
    s = H.unescape(s)
    s = "".join(_CHAR.get(c, c) for c in s).replace("…", "...")
    s = re.sub(r"-{2,}", "-", s)
    return re.sub(r"\s+", " ", s).strip()


def visible(raw: str, start: int = 0, end: int | None = None, masked: str | None = None,
            first: bool = False) -> tuple[str, list[int]]:
    """Normalized visible text of raw[start:end] and, per character, its position in raw.
    Comments, scripts, styles and attribute values are skipped; block-level tags count as a space.
    `first`: stop after the first visible character that is not a space (an emptiness test: the text is then a
    prefix, empty after strip() exactly when the whole would be)."""
    m = masked if masked is not None else mask(raw)
    end = len(raw) if end is None else end
    out: list[str] = []
    pos: list[int] = []
    i = start

    def put(ch: str, at: int) -> None:
        if ch.isspace():
            if not out or out[-1] == " ":
                return
            ch = " "
        out.append(ch)
        pos.append(at)

    while i < end:
        if first and out and out[-1] != " ":
            break
        c = m[i]
        if c == "<":
            j = m.find(">", i)
            if j < 0:
                break
            name = re.match(r"</?\s*([a-zA-Z0-9]+)", m[i:j + 1])
            if name and name.group(1).lower() in BLOCK_TAGS:
                put(" ", i)
            i = j + 1
            continue
        if raw[i] != m[i]:          # masked (comment, script, attribute): treat as a gap
            put(" ", i)
            i += 1
            continue
        if c == "&":
            em = re.match(r"&(#\d+|#x[0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);", raw[i:i + 12])
            if em:
                for ch in norm_text(em.group(0)) or " ":
                    put(ch, i)
                i += len(em.group(0))
                continue
        for ch in ("..." if c == "…" else _CHAR.get(c, c)):
            put(ch, i)
        i += 1
    text = "".join(out)
    # collapse runs of '-' the way norm_text does, keeping the first position
    t2, p2 = [], []
    for ch, p in zip(text, pos):
        if ch == "-" and t2 and t2[-1] == "-":
            continue
        t2.append(ch)
        p2.append(p)
    return "".join(t2), p2


def find_text(raw: str, match: str, masked: str | None = None) -> list[tuple[int, int]]:
    """Raw spans whose visible text contains `match` (normalized)."""
    want = norm_text(match)
    if not want:
        return []
    text, pos = visible(raw, masked=masked)
    spans, k = [], text.find(want)
    while k >= 0:
        spans.append((pos[k], pos[k + len(want) - 1] + 1))
        k = text.find(want, k + 1)
    return spans


# ---------------- structure ----------------

@dataclass
class Block:
    name: str
    start: int
    end: int                       # after the closing comment
    inner: tuple[int, int]
    parent: "Block | None" = None
    children: list = field(default_factory=list)


def blocks(raw: str) -> list[Block]:
    """Top-level Gutenberg blocks (with children). Empty for classic content."""
    top: list[Block] = []
    stack: list[Block] = []
    for m in BLOCK.finditer(raw):
        closing, name, selfclose = m.groups()
        name = name.removeprefix("core/")
        if selfclose:
            b = Block(name, m.start(), m.end(), (m.end(), m.end()), stack[-1] if stack else None)
            (stack[-1].children if stack else top).append(b)
        elif closing:
            if any(b.name == name for b in stack):
                while stack:
                    b = stack.pop()
                    b.end, b.inner = m.end(), (b.inner[0], m.start())
                    if b.name == name:
                        break
        else:
            b = Block(name, m.start(), -1, (m.end(), -1), stack[-1] if stack else None)
            (stack[-1].children if stack else top).append(b)
            stack.append(b)
    return top


def _walk(bs: list[Block]):
    for b in bs:
        yield b
        yield from _walk(b.children)


def block_at(tree: list[Block], pos: int) -> Block | None:
    best = None
    for b in _walk(tree):
        if b.start <= pos < b.end and (best is None or b.start >= best.start):
            best = b
    return best


@dataclass
class Unit:
    kind: str           # paragraph | heading
    start: int
    end: int
    level: int = 0
    block: Block | None = None    # the wp:paragraph / wp:heading block when the unit is one
    context: Block | None = None  # the block whose inner HTML holds the unit (None: classic or top level)


_BLOCK_TAG_RE = re.compile(r"</?(?:" + "|".join(sorted(BLOCK_TAGS - {"br"})) + r")\b[^>]*>", re.I)
BLANK = re.compile(r"\r?\n[ \t\r]*\n")            # a wpautop paragraph break, CRLF and whitespace-only lines included
TAGS = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)\b[^>]*?(/?)>")
VOID = {"br", "img", "hr", "input", "meta", "link", "source", "wbr", "col", "area", "base", "embed", "param", "track"}
# a paragraph or heading inside these is not one the engine may edit or insert next to
BAD_ANCESTORS = {"li", "td", "th", "caption", "figcaption", "summary", "dt", "dd", "a", "button", "label", "table", "thead",
                 "tbody", "tfoot", "tr", "ul", "ol", "dl", "select", "option", "nav", "header", "footer", "figure", "form"}
CONTAINERS = {"div", "section", "aside", "article", "details", "figure", "table", "ul", "ol", "blockquote", "nav", "header",
              "footer", "main", "p", "li", "dl", "h1", "h2", "h3", "h4", "h5", "h6"}
CODE = re.compile(r"<(style|script)\b", re.I)
DELIM = re.compile(r"<!--\s+/?wp:")


def is_affiliate_href(href: str) -> bool:
    parts = urlsplit(href or "")
    host = parts.netloc.lower().removeprefix("www.")
    return bool(host and AFFILIATE_HOST.search(host)) or bool(AFFILIATE_PATH.match(parts.path or "")) or "amzn" in host


def has_affiliate(region: str) -> bool:
    return bool(AFFILIATE_TEXT.search(region)) or any(is_affiliate_href(h) for h in _hrefs(region))


def _open_stack(masked: str, lo: int, pos: int) -> list[tuple[str, int]]:
    """Elements open at `pos` (scanning from `lo`): [(name, start)], outermost first."""
    stack: list[tuple[str, int]] = []
    for m in TAGS.finditer(masked, lo, pos):
        closing, name, selfc = m.group(1), m.group(2).lower(), m.group(3)
        if name in VOID or selfc:
            continue
        if closing:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == name:
                    del stack[i:]
                    break
        else:
            stack.append((name, m.start()))
    return stack


def _element_end(masked: str, name: str, start: int, hi: int) -> int:
    depth = 0
    for m in re.finditer(rf"<(/?){name}\b[^>]*>", masked[start:hi], re.I):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return start + m.end()
    return hi


def _p_bounds(raw: str, masked: str, s: int, e: int, lo: int, hi: int) -> tuple[int, int] | None:
    """The <p> element around raw[s:e] inside [lo, hi), or the autop text chunk for classic content
    (wpautop: a paragraph runs between blank lines and block-level tags)."""
    for pm in re.finditer(r"<p\b[^>]*>.*?</p\s*>", masked[lo:hi], re.S | re.I):
        a, b = lo + pm.start(), lo + pm.end()
        if a <= s and e <= b:
            return a, b
    a = lo
    for m in _BLOCK_TAG_RE.finditer(masked, lo, s):
        a = m.end()
    for m in BLANK.finditer(masked, a, s):
        a = m.end()
    m = _BLOCK_TAG_RE.search(masked, e, hi)
    b = m.start() if m else hi
    m = BLANK.search(masked, e, b)
    b = m.start() if m else b
    if _BLOCK_TAG_RE.search(masked, a, b):
        return None
    while a < b and raw[a].isspace():
        a += 1
    while b > a and raw[b - 1].isspace():
        b -= 1
    return (a, b) if a < b else None


def _in_product_box(raw: str, masked: str, lo: int, pos: int, hi: int) -> bool:
    """True when `pos` sits inside a product box: a container element that holds an affiliate link and is small
    (at most 400 words, or a quarter of the content if that is more). A wrapper around the whole article that
    happens to contain the product cards further down is not a product box."""
    total = None
    for name, start in _open_stack(masked, lo, pos):
        if name not in ("div", "section", "aside", "figure", "details", "table", "article"):
            continue
        end = _element_end(masked, name, start, hi)
        if not has_affiliate(raw[start:end]):
            continue
        if total is None:
            total = len(visible(raw, masked=masked)[0].split())     # the whole post, not just this block
        words = len(visible(raw, start, end, masked)[0].split())
        if words <= max(400, total // 4) and words < 0.8 * total:     # a wrapper around (nearly) everything is not a box
            return True
    return False


def _check_place(raw: str, masked: str, lo: int, pos: int, hi: int, what: str, match: str) -> None:
    bad = [n for n, _ in _open_stack(masked, lo, pos) if n in BAD_ANCESTORS]
    if bad:
        raise RefreshError(f"{what} sits inside <{bad[-1]}>: {match[:60]!r}")
    if _in_product_box(raw, masked, lo, pos, hi):
        raise RefreshError(f"{what} sits in a product box: {match[:60]!r}")


def _check_block_ancestors(raw: str, b: Block, what: str, match: str) -> None:
    p = b.parent
    while p is not None:
        if p.name not in CORE_SAFE or p.name in ("list", "list-item", "table", "quote", "pullquote"):
            raise RefreshError(f"{what} sits in a {p.name} block: {match[:60]!r}")
        if has_affiliate(raw[p.start:p.end]):
            raise RefreshError(f"{what} sits in a block that holds affiliate links: {match[:60]!r}")
        p = p.parent


def paragraph(raw: str, match: str) -> Unit:
    masked = mask(raw)
    spans = find_text(raw, match, masked)
    if not spans:
        raise Stale(f"paragraph not found: {match[:60]!r}")
    tree = blocks(raw)
    units = []
    for s, e in spans:
        b = block_at(tree, s)
        if b and b.name == "heading":
            continue
        if b and b.name == "paragraph":
            _check_block_ancestors(raw, b, "paragraph", match)
            u = Unit("paragraph", b.start, b.end, block=b, context=b.parent)
        else:
            if b and b.name not in ("html", "freeform", "group", "column"):
                raise RefreshError(f"paragraph sits in a {b.name} block: {match[:60]!r}")
            lo, hi = (b.inner if b else (0, len(raw)))
            if any(hm.start() <= s < hm.end() for hm in HEADING.finditer(masked, lo, hi)):
                continue
            bounds = _p_bounds(raw, masked, s, e, lo, hi)
            if not bounds:
                raise RefreshError(f"no paragraph element around: {match[:60]!r}")
            _check_place(raw, masked, lo, bounds[0], hi, "paragraph", match)
            if b is not None:
                _check_block_ancestors(raw, b, "paragraph", match)
            u = Unit("paragraph", *bounds, context=b)
        if not (u.start <= s and e <= u.end):
            raise RefreshError(f"the match runs past one paragraph: {match[:60]!r}")
        units.append(u)
    uniq = {(u.start, u.end): u for u in units}
    if not uniq:
        raise Stale(f"no paragraph holds: {match[:60]!r}")
    if len(uniq) != 1:
        raise RefreshError(f"{len(uniq)} paragraphs contain: {match[:60]!r}")
    u = next(iter(uniq.values()))
    if SHORTCODE.search(raw[u.start:u.end]):
        raise RefreshError(f"paragraph holds a shortcode: {match[:60]!r}")
    return u


def heading(raw: str, match: str) -> Unit:
    masked = mask(raw)
    want = norm_text(match)
    tree = blocks(raw)
    found = []
    for hm in HEADING.finditer(masked):
        if raw[hm.start():hm.start() + 2] != masked[hm.start():hm.start() + 2]:
            continue
        text, _ = visible(raw, hm.start(), hm.end(), masked)
        if text.strip() != want:
            continue
        b = block_at(tree, hm.start())
        level = int(hm.group(1))
        if b and b.name == "heading":
            _check_block_ancestors(raw, b, "heading", match)
            found.append(Unit("heading", b.start, b.end, level, block=b, context=b.parent))
        elif b is None or b.name in ("html", "freeform", "group", "column"):
            lo, hi = (b.inner if b else (0, len(raw)))
            _check_place(raw, masked, lo, hm.start(), hi, "heading", match)
            if b is not None:
                _check_block_ancestors(raw, b, "heading", match)
            found.append(Unit("heading", hm.start(), hm.end(), level, context=b))
        else:
            raise RefreshError(f"heading sits in a {b.name} block: {match[:60]!r}")
    if not found:
        raise Stale(f"heading not found: {match[:60]!r}")
    if len(found) > 1:
        raise RefreshError(f"{len(found)} headings read {match[:60]!r}")
    return found[0]


def _stop_in_html(raw: str, masked: str, start: int, hi: int, level: int) -> int | None:
    """The first point after `start` where a section opened by an h<level> must end inside plain HTML: a heading
    of the same or higher level, a closing tag of an element opened before `start`, a block delimiter, a style or
    script. None when the section may run to `hi`."""
    stops = []
    for rx in (DELIM, CODE):
        m = rx.search(raw, start, hi)
        if m:
            stops.append(m.start())
    depth = 0
    for m in TAGS.finditer(masked, start, min(stops + [hi])):
        closing, name, selfc = m.group(1), m.group(2).lower(), m.group(3)
        if name in VOID or selfc:
            continue
        if not closing and depth == 0 and re.fullmatch(r"h[1-6]", name) and int(name[1]) <= level:
            stops.append(m.start())
            break
        if closing:
            if depth == 0:
                stops.append(m.start())
                break
            depth -= 1
        else:
            depth += 1
    return min(stops) if stops else None


def section_end(raw: str, u: Unit) -> int:
    """Where the section that heading `u` opens ends, never crossing the container it sits in: the next heading of
    the same or higher level (in any later sibling, nested or not), a block delimiter or closing tag that belongs
    to an outer element, a stylesheet or a script."""
    masked = mask(raw)
    if u.block is not None:                     # a heading block: walk its sibling blocks
        sibs = u.block.parent.children if u.block.parent else blocks(raw)
        cursor = u.end
        for b in [x for x in sibs if x.start >= u.end]:
            gap = _stop_in_html(raw, masked, cursor, b.start, u.level)    # freeform HTML between blocks
            if gap is not None and not DELIM.match(raw, gap):
                return gap
            if CODE.search(raw, b.start, b.end) or any(int(h.group(1)) <= u.level for h in HEADING.finditer(masked, b.start, b.end)):
                return b.start
            cursor = b.end
        return cursor
    lo, hi = (u.context.inner if u.context else (0, len(raw)))
    stop = _stop_in_html(raw, masked, u.end, hi, u.level)
    return hi if stop is None else stop


# ---------------- new html ----------------

TOP_TAGS = {"p", "h2", "h3", "h4", "ul", "ol", "table"}


class _Sanitizer(HTMLParser):
    def __init__(self, allowed_links: set[str] | None):
        super().__init__(convert_charrefs=False)
        self.allowed_links, self.problems, self.links, self.depth = allowed_links, [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag not in ALLOWED_TAGS:
            self.problems.append(f"<{tag}> is not allowed")
        if self.depth == 0 and tag not in TOP_TAGS:
            self.problems.append(f"<{tag}> at the top level (use p, h2-h4, ul, ol or table)")
        for k, v in attrs:
            if not (tag == "a" and k == "href"):
                self.problems.append(f"attribute {k} on <{tag}>")
            elif not re.match(r"https://", v or ""):
                self.problems.append(f"link {v!r} is not an absolute https URL")
            else:
                self.links.append(v)
                if self.allowed_links is not None and norm_url(v) not in self.allowed_links:
                    self.problems.append(f"link {v} is not one of the site's live URLs")
        if tag == "a" and not any(k == "href" for k, _ in attrs):
            self.problems.append("<a> without href")
        if tag not in VOID:
            self.depth += 1

    def handle_endtag(self, tag):
        if tag not in VOID:
            self.depth = max(0, self.depth - 1)

    def handle_data(self, data):
        if self.depth == 0 and data.strip():
            self.problems.append(f"text outside a block element: {data.strip()[:30]!r}")
        if SHORTCODE.search(data):
            self.problems.append("shortcodes are not allowed")

    def handle_comment(self, data):
        self.problems.append("HTML comments are not allowed")

    def handle_decl(self, decl):
        self.problems.append("declarations are not allowed")

    def handle_pi(self, data):
        self.problems.append("processing instructions are not allowed")

    def unknown_decl(self, data):
        self.problems.append("declarations are not allowed")


def check_html(fragment: str, allowed_links: set[str] | None) -> list[str]:
    s = _Sanitizer(allowed_links)
    s.feed(fragment)
    s.close()
    if not norm_text(re.sub(r"<[^>]+>", " ", fragment)):
        s.problems.append("empty html")
    return s.problems


def _top_elements(fragment: str) -> list[tuple[str, str]]:
    """Split a fragment into its top-level elements: (tag, outer html)."""
    out, depth, start, tag = [], 0, None, ""
    for m in re.finditer(r"<(/?)([a-z0-9]+)\b[^>]*?(/?)>", fragment, re.I):
        closing, name, selfc = m.group(1), m.group(2).lower(), m.group(3)
        if name == "br" or selfc:
            continue
        if not closing:
            if depth == 0:
                start, tag = m.start(), name
            depth += 1
        else:
            depth -= 1
            if depth == 0 and start is not None:
                out.append((tag, fragment[start:m.end()]))
                start = None
    return out


def as_blocks(fragment: str) -> str:
    """Core blocks for a Gutenberg post: paragraphs and headings as their own blocks, lists and tables inside a
    Custom HTML block (always valid in the editor, same front-end output)."""
    parts = []
    for tag, el in _top_elements(fragment):
        if tag == "p":
            parts.append(f"<!-- wp:paragraph -->\n{el}\n<!-- /wp:paragraph -->")
        elif tag in ("h2", "h3", "h4"):
            lvl = int(tag[1])
            inner = re.sub(r"^<h\d[^>]*>|</h\d>\s*$", "", el, flags=re.I)
            attrs = "" if lvl == 2 else f' {{"level":{lvl}}}'
            parts.append(f'<!-- wp:heading{attrs} -->\n<h{lvl} class="wp-block-heading">{inner}</h{lvl}>\n<!-- /wp:heading -->')
        else:
            parts.append(f"<!-- wp:html -->\n{el}\n<!-- /wp:html -->")
    return "\n\n".join(parts)


def _fit(fragment: str, gutenberg: bool, context: Block | None) -> str:
    """The fragment as it must be written at a point: blocks between blocks, plain HTML inside HTML."""
    if gutenberg and not (context is not None and context.name in ("html", "freeform")):
        return "\n\n" + as_blocks(fragment) + "\n\n"
    return "\n" + fragment.strip() + "\n"


# ---------------- applying ----------------

def _hrefs(s: str) -> list[str]:
    return [H.unescape(a or b) for a, b in HREF.findall(s)]


def _srcs(s: str) -> list[str]:
    return [H.unescape(a or b) for a, b in SRC.findall(s)]


def _words(raw: str) -> int:
    return len(visible(raw)[0].split())


def _balanced(region: str) -> bool:
    """Block delimiters and container tags open and close inside the region."""
    stack: list[str] = []
    for m in BLOCK.finditer(region):
        closing, name, selfc = m.groups()
        if selfc:
            continue
        if closing:
            if not stack or stack[-1] != name:
                return False
            stack.pop()
        else:
            stack.append(name)
    if stack:
        return False
    tags: list[str] = []
    for m in TAGS.finditer(mask(region)):
        closing, name, selfc = m.group(1), m.group(2).lower(), m.group(3)
        if name not in CONTAINERS or selfc:
            continue
        if closing:
            if not tags or tags[-1] != name:
                return False
            tags.pop()
        else:
            tags.append(name)
    return not tags


def _guard_removed(region: str, op: dict) -> None:
    if IMAGE.search(region):
        raise RefreshError("the region holds an image")
    if re.search(r"<(style|script|iframe|form)\b", region, re.I):
        raise RefreshError("the region holds a script, style, iframe or form")
    if has_affiliate(region):
        raise RefreshError("the region holds an affiliate link or product box")
    if SHORTCODE.search(re.sub(OPAQUE, "", region)):
        raise RefreshError("the region holds a shortcode")
    for b in BLOCK.finditer(region):
        name = b.group(2).removeprefix("core/")
        if name not in CORE_SAFE:
            raise RefreshError(f"the region holds a {name} block")
    if not _balanced(region):
        raise RefreshError("the region cuts across a block or container element")


def apply_op(raw: str, op: dict, allowed_links: set[str] | None) -> str:
    kind, match = op.get("op"), op.get("match", "")
    if kind not in OPS:
        raise RefreshError(f"unknown op {kind!r}")
    gutenberg = "<!-- wp:" in raw
    new_html = op.get("html", "")
    if kind not in ("remove_section", "remove_paragraph", "remove_jsonld", "remove_sentences"):
        problems = check_html(new_html, allowed_links)
        if problems:
            raise RefreshError("; ".join(problems[:4]))
    if kind == "remove_sentences":         # Tier A's claim removals, approved by the owner: the same cut Tier A makes
        from .tier_a import remove_sentences
        return remove_sentences(raw, op)
    if kind == "remove_jsonld":
        hits = [m for m in LDJSON.finditer(raw) if match in m.group(1)]
        if len(hits) != 1:
            raise (Stale if not hits else RefreshError)(f"{len(hits)} ld+json scripts contain {match[:40]!r}")
        m = hits[0]
        b = block_at(blocks(raw), m.start())
        if b and b.name == "html":
            rest = raw[b.inner[0]:m.start()] + raw[m.end():b.inner[1]]
            if not rest.strip():          # the script was all the block held: remove the block with it
                return raw[:b.start] + raw[b.end:]
        return raw[:m.start()] + raw[m.end():]
    if kind == "insert_at_start":          # Tier A's summary: under the content's H1 (or the theme's), with its mark
        from .tier_a import place_summary
        new, why = place_summary(raw, visible(new_html)[0].strip())
        if why:
            raise RefreshError(why)
        return new
    if kind in ("replace_paragraph", "insert_after_paragraph", "remove_paragraph"):
        u = paragraph(raw, match)
        region = raw[u.start:u.end]
        if kind == "insert_after_paragraph":
            return raw[:u.end] + _fit(new_html, gutenberg, u.context) + raw[u.end:]
        _guard_removed(region, op)
        if kind == "replace_paragraph":
            missing = [h for h in _hrefs(region) if h not in _hrefs(new_html)]
            if missing:
                raise RefreshError(f"the replacement drops links: {', '.join(missing[:3])}")
            return raw[:u.start] + _fit(new_html, gutenberg, u.context).strip("\n") + raw[u.end:]
        return raw[:u.start] + raw[u.end:]
    u = heading(raw, match)
    if kind == "insert_before_heading":
        return raw[:u.start] + _fit(new_html, gutenberg, u.context).lstrip("\n") + raw[u.start:]
    if kind == "insert_after_heading":
        return raw[:u.end] + _fit(new_html, gutenberg, u.context) + raw[u.end:]
    if kind == "replace_heading":
        els = _top_elements(new_html)
        if len(els) != 1 or els[0][0] != f"h{u.level}":
            raise RefreshError(f"replace_heading needs one <h{u.level}>")
        return raw[:u.start] + _fit(new_html, gutenberg, u.context).strip("\n") + raw[u.end:]
    # remove_section
    end = section_end(raw, u)
    region = raw[u.start:end]
    _guard_removed(region, op)
    out = raw[:u.start] + raw[end:]
    if u.context is not None and u.context.name == "html":
        b = block_at(blocks(out), u.start if u.start < len(out) else len(out) - 1)
        if b and b.name == "html" and not norm_text(re.sub(r"<[^>]+>", " ", out[b.inner[0]:b.inner[1]])):
            out = out[:b.start] + out[b.end:]
    return out


@dataclass
class Result:
    raw: str
    applied: list[int]
    skipped: list[dict]
    words_before: int
    words_after: int
    added_headings: list[str]
    removed_headings: list[str]


def apply_refresh(raw: str, spec: dict, allowed_links: set[str] | None) -> Result:
    """Apply every op in order. Raises Stale/RefreshError when a required op fails or a global check fails."""
    work, applied, skipped, allow = raw, [], [], set()
    ops = list(enumerate(spec.get("ops") or []))
    ops.sort(key=lambda t: t[1].get("op") != "remove_jsonld")    # schema first: a section removal must not hold a script
    for i, op in ops:
        try:
            work = apply_op(work, op, allowed_links)
            applied.append(i)
            allow.update(op.get("allow_drop") or [])
        except RefreshError as exc:
            if op.get("required", True):
                raise type(exc)(f"edit {i + 1} ({op.get('op')}): {exc}") from None
            skipped.append({"op": i + 1, "reason": str(exc)})
    if not applied:
        raise RefreshError("no op applied")
    lost_src = [s for s in set(_srcs(raw)) if s not in work]
    if lost_src:
        raise RefreshError(f"images would be lost: {', '.join(lost_src[:3])}")
    before, after = set(_hrefs(raw)), set(_hrefs(work))
    lost = [h for h in before - after if not (norm_url(h) in {norm_url(a) for a in allow} or h in allow)]
    if [h for h in before - after if is_affiliate_href(h)]:
        raise RefreshError("affiliate links would be lost")
    if lost:
        raise RefreshError(f"links would be lost: {', '.join(sorted(lost)[:3])}")
    wb, wa = _words(raw), _words(work)
    if wa < wb * 0.9:
        raise RefreshError(f"the post would shrink from {wb} to {wa} words")
    heads = lambda s: [visible(s, m.start(), m.end())[0].strip() for m in HEADING.finditer(mask(s))]
    hb, ha = heads(raw), heads(work)
    return Result(work, applied, skipped, wb, wa, [h for h in ha if h not in hb], [h for h in hb if h not in ha])


# ---------------- queue ----------------

def _path(domain: str):
    return store.data("refresh", f"{domain}.json")


def load(domain: str) -> list[dict]:
    d = store.read_json(_path(domain), {}) or {}
    return [r for r in (d.get("items") if isinstance(d, dict) else d) or [] if isinstance(r, dict)]


def save(domain: str, items: list[dict]) -> None:
    store.write_json(_path(domain), {"items": items})


def find(rid: str) -> tuple[str, list[dict], dict] | None:
    """The refresh with this id; `domain:id` limits the search to one site. None when missing or ambiguous."""
    domain, _, rid = rid.rpartition(":") if ":" in rid else ("", "", rid)
    folder = store.data("refresh")
    hits = []
    for p in sorted(folder.glob("*.json")) if folder.exists() else []:
        if domain and p.stem != domain:
            continue
        items = load(p.stem)
        hits += [(p.stem, items, r) for r in items if r.get("id") == rid]
    return hits[0] if len(hits) == 1 else None


def _event(rec: dict, day: date, event: str, detail: str = "") -> None:
    rec.setdefault("history", []).append({"date": str(day), "event": event, "detail": detail[:300]})


CONTENT_KEYS = ("ops", "why", "target_queries", "seo_title", "meta_description", "sources", "post_id", "based_on_modified", "seo_current",
                "evidence_needed", "numbers_to_check", "screened", "quality", "drafted_by")


def requires(rec: dict) -> dict:
    """What an approval of this refresh must carry (C3): a fact check, and every evidence ask answered or waived."""
    return {"fact_check": True, "evidence": [e["id"] for e in rec.get("evidence_needed") or [] if isinstance(e, dict) and e.get("id")]}


def parse_note(note) -> dict:
    """The structured approval note (C3): {"fact_checked", "evidence": {id: text}, "waived"}. A plain-text note is {}."""
    if isinstance(note, dict):
        return note
    text = str(note or "").strip()
    if not text.startswith("{"):
        return {}
    try:
        d = json.loads(text)
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _given(approval: dict) -> dict[str, str]:
    ev = approval.get("evidence") if isinstance(approval, dict) else None
    return {str(k): str(v).strip() for k, v in ev.items() if str(v or "").strip()} if isinstance(ev, dict) else {}


def approval_problem(rec: dict, approval: dict | None) -> str:
    """Why this approval cannot apply ('' when it can)."""
    approval = approval if isinstance(approval, dict) else {}
    if approval.get("fact_checked") is not True:
        return ("fact_checked is not true: check every fact, number, title and description by hand, then approve with "
                f'{{"fact_checked": true}} ({FACT_CHECK_DOC})')
    seen = str(approval.get("content_hash") or "")
    if seen and seen != content_hash(rec):
        return (f"the draft changed after it was listed{' in batch #' + str(approval['batch']) if approval.get('batch') else ''}: "
                "approve it from the newer list")
    given = _given(approval)
    missing = [i for i in (rec.get("requires") or requires(rec))["evidence"] if i not in given]
    if missing and not str(approval.get("waived") or "").strip():
        return f"evidence missing for {', '.join(missing)}: write it in your own words, or give a \"waived\" reason"
    asked = {e.get("id") for e in rec.get("evidence_needed") or [] if isinstance(e, dict)}
    if asked and not (rec.get("ops") or []) and not (set(given) & asked):     # an evidence-only follow-up, all of it waived
        return "nothing to publish: this refresh has no edits and no evidence text (reject it instead)"
    return ""


def evidence_paragraphs(text: str) -> list[str]:
    """The paragraphs an evidence answer becomes on the page: a blank line starts a new one, and the spaces and
    line breaks inside one collapse to single spaces. Nothing else changes (the owner's words go in verbatim)."""
    return [" ".join(p.split()) for p in re.split(r"\n\s*\n", str(text or "")) if p.strip()]


def evidence_ops(rec: dict) -> list[dict]:
    """The owner's evidence as edits: verbatim, HTML-escaped, its own paragraph right under its anchor heading.
    Required, so a missing anchor or a failed guard stops the whole refresh (all or nothing)."""
    given = _given(rec.get("approved") or {})
    out = []
    for e in rec.get("evidence_needed") or []:
        text = given.get(str(e.get("id"))) if isinstance(e, dict) else None
        if not text:
            continue
        out.append({"op": "insert_after_heading", "match": e.get("anchor", ""), "required": True, "allow_drop": [], "evidence": e["id"],
                    "html": "".join(f"<p>{H.escape(p, quote=False)}</p>" for p in evidence_paragraphs(text))})
    return out


def with_evidence(rec: dict) -> dict:
    """The refresh as it is applied: its own edits, then the owner's evidence."""
    return {**rec, "ops": list(rec.get("ops") or []) + evidence_ops(rec)}


def add(domain: str, spec: dict, day: date, source: str, approved: dict | None = None) -> dict:
    """Queue a refresh. A newer refresh for a page that already has an open one replaces its content; the old
    approval and check go with the old content (new content always needs its own approval)."""
    items = load(domain)
    for r in items:
        if norm_url(r["url"]) == norm_url(spec["url"]) and r.get("status") in ("drafted", "approved", "stale", "failed"):
            changed = any(k in spec and r.get(k) != spec[k] for k in ("ops", "seo_title", "meta_description", "evidence_needed"))
            r.update({k: spec[k] for k in CONTENT_KEYS if k in spec})
            for k in ("quality", "drafted_by"):   # they describe the content they came with, never a newer one
                if k not in spec:
                    r.pop(k, None)
            r["requires"] = requires(r)
            r["source"] = source
            if approved:
                r.update(status="approved", approved=approved)
            elif changed:
                r.update(status="drafted", approved=None)
            if changed:
                r.pop("preview", None)
                r.pop("preview_file", None)
                r.pop("blocked", None)
                r.pop("growth_warning", None)
                r.pop("stale_reason", None)
            r["manual"] = manual_steps(r)
            _event(r, day, "updated", source + ("; approval needed again" if changed and not approved else ""))
            save(domain, items)
            return r
    stem = re.sub(r"[^a-z0-9]+", "", domain.split(".")[0].lower())[:24] or "site"
    base = f"r-{stem}-{spec.get('post_id') or hashlib.sha1(norm_url(spec['url']).encode()).hexdigest()[:6]}-{day:%Y%m%d}"
    taken = {r["id"] for r in items}
    rid, n = base, 2
    while rid in taken:
        rid, n = f"{base}-{n}", n + 1
    rec = {"id": rid, "site": domain, "url": spec["url"], "post_id": spec.get("post_id"), "status": "approved" if approved else "drafted",
           "created": str(day), "source": source, "based_on_modified": spec.get("based_on_modified", ""),
           "why": spec.get("why", ""), "target_queries": spec.get("target_queries", []),
           "seo_title": spec.get("seo_title", ""), "meta_description": spec.get("meta_description", ""),
           "seo_current": spec.get("seo_current", {}), "ops": spec.get("ops", []), "sources": spec.get("sources", []),
           "evidence_needed": spec.get("evidence_needed", []), "approved": approved, "history": []}
    for k in ("numbers_to_check", "screened", "quality", "drafted_by"):
        if spec.get(k):
            rec[k] = spec[k]
    rec["requires"] = requires(rec)
    rec["manual"] = manual_steps(rec)
    _event(rec, day, "drafted", source)
    if approved:
        _event(rec, day, "approved", f"{approved.get('by')} via {approved.get('via')}")
    items.append(rec)
    save(domain, items)
    return rec


def manual_steps(rec: dict) -> list[str]:
    cur = rec.get("seo_current") or {}
    out = []
    if rec.get("seo_title") and rec["seo_title"] != cur.get("title"):
        out.append(f"Yoast SEO title → {rec['seo_title']}")
    if rec.get("meta_description") and rec["meta_description"] != cur.get("meta_description"):
        out.append(f"Yoast meta description → {rec['meta_description']}")
    return out


def _missing(rid: str) -> str:
    return f"no single refresh {rid} (missing, or the id exists on several sites: use <domain>:<id>)"


def _not_open(domain: str, rid: str, rec: dict) -> str:
    """Why this refresh cannot be approved any more ('' when it can). A published refresh that has an open evidence
    follow-up points to it: that is where the owner's evidence goes."""
    if rec["status"] in ("drafted", "stale", "failed"):
        return ""
    follow = rec.get("evidence_followup")
    hit = find(f"{domain}:{follow}") if follow else None
    hint = f"; its evidence goes to the follow-up {follow}: approve that one" if hit and hit[2].get("status") in ("drafted", "stale", "failed") else ""
    return f"{rid} is {rec['status']}{hint}"


def approve_check(rid: str, note) -> tuple[dict | None, str]:
    """The refresh that `decide(rid, "approve", note=note)` would act on, and why it would not approve it ('' when it
    would). Reads only: for checking an approval before it is recorded (an issue comment)."""
    hit = find(rid)
    if not hit:
        return None, _missing(rid)
    domain, _, rec = hit
    return rec, _not_open(domain, rid, rec) or approval_problem({**rec, "requires": requires(rec)}, parse_note(note))


def decide(rid: str, decision: str, day: date, by: str = "owner", via: str = "cli", note: str = "") -> str:
    hit = find(rid)
    if not hit:
        return _missing(rid)
    domain, items, rec = hit
    if decision == "approve":
        settled = _not_open(domain, rid, rec)
        if settled:
            return settled
        ap = parse_note(note)
        rec["requires"] = requires(rec)
        problem = approval_problem(rec, ap)
        if problem:            # the refresh keeps its status: the owner approves again with the missing parts
            rec["blocked"] = problem
            _event(rec, day, "approval blocked", f"{by} via {via}: {problem}")
            save(domain, items)
            return f"{rid} awaiting: blocked: {problem}"
        asked = set(rec["requires"]["evidence"])
        rec.update(status="approved", approved={
            "by": by, "on": str(day), "via": via, "note": "" if ap else str(note or "")[:500], "fact_checked": True,
            "evidence": {k: v for k, v in _given(ap).items() if k in asked}, "waived": str(ap.get("waived") or "")[:WAIVE_MAX]})
        if isinstance(ap.get("batch"), int) and not isinstance(ap.get("batch"), bool):
            # one owner comment on the drafts issue approved a list: that comment is the fact check's evidence
            rec["approved"].update(batch=ap["batch"], fact_check_evidence=f"owner batch approval #{ap['batch']}")
        if ap.get("content_hash"):
            rec["approved"]["content_hash"] = str(ap["content_hash"])[:40]
        rec.pop("blocked", None)
    elif decision == "reject":
        if rec["status"] == "published":
            return f"{rid} is already published (restore from its backup to undo)"
        rec["status"] = "rejected"
        # what the content checks found at rejection: the page is not drafted again until that changes
        from .. import quality
        rec["rejected"] = {"on": str(day), "findings": quality.findings_key(quality.page_content(domain, rec["url"]) or rec.get("quality"))}
    else:
        return f"unknown decision {decision!r}"
    shown = "" if decision == "approve" and parse_note(note) else note    # the evidence lives in `approved`, not twice in history
    _event(rec, day, {"approve": "approved", "reject": "rejected"}[decision], f"{by} via {via}" + (f": {shown}" if shown else ""))
    save(domain, items)
    warn = f"; growth warning: {rec['growth_warning']}" if decision == "approve" and rec.get("growth_warning") else ""
    return f"{rid} {rec['status']}{warn}"


# ---------------- run ----------------

def live_urls(domain: str) -> set[str]:
    au = store.read_json(store.data("audit", f"{domain}.json"), {}) or {}
    return {norm_url(r["url"]) for r in au.values() if isinstance(r, dict) and r.get("url") and r.get("status") == 200 and not r.get("noindex")}


def rendered(url: str, post_id: int | None) -> tuple[str, str]:
    """Public rendered content and modified time, for checking a refresh without a login."""
    host = urlsplit(url).netloc
    for kind in ("posts", "pages"):
        if not post_id:
            break
        r = requests.get(f"https://{host}/wp-json/wp/v2/{kind}/{post_id}", params={"_fields": "link,modified,content"},
                         headers={"User-Agent": BROWSER}, timeout=40)
        if r.ok and norm_url(r.json().get("link", "")) == norm_url(url):
            j = r.json()
            return j["content"]["rendered"], j.get("modified", "")
    return "", ""


def preview(rec: dict, raw: str, allowed: set[str], day: date, source: str) -> dict:
    try:
        res = apply_refresh(raw, with_evidence(rec), allowed)
        rec["preview"] = {"date": str(day), "ok": True, "against": source, "applied": len(res.applied), "skipped": res.skipped,
                          "words_before": res.words_before, "words_after": res.words_after,
                          "added_headings": res.added_headings[:20], "removed_headings": res.removed_headings[:20]}
        growth = res.words_after / max(res.words_before, 1) - 1
        if growth > GROWTH_WARN:
            rec["growth_warning"] = (f"the page grows {res.words_before} → {res.words_after} words (+{growth:.0%}, over "
                                     f"{GROWTH_WARN:.0%}): check that every added section answers a real question")
        else:
            rec.pop("growth_warning", None)
        return {"ok": True, "result": res}
    except Stale as exc:
        rec["preview"] = {"date": str(day), "ok": False, "against": source, "stale": True, "error": str(exc)}
    except RefreshError as exc:
        rec["preview"] = {"date": str(day), "ok": False, "against": source, "error": str(exc)}
    return {"ok": False}


def _snippets(rec: dict, applied: list[int]) -> tuple[list[str], list[str]]:
    """Text that must appear on the live page after publishing (the first words of every applied insert or
    replacement) and text that must be gone (the sentences a remove_sentences op cut)."""
    ops = rec.get("ops") or []
    show, gone = [], []
    for i in applied:
        op = ops[i] or {}
        if op.get("op") == "remove_sentences":
            gone += [norm_text(t) for t in op.get("sentences") or [] if norm_text(t)]
            continue
        words = norm_text(re.sub(r"<[^>]+>", " ", op.get("html", ""))).split()
        if words:
            show.append(" ".join(words[:8]))
    return show, gone


P_OPEN = re.compile(r"<p\b[^>]*>", re.I)
P_CLOSE = re.compile(r"</p\s*>", re.I)
P_DELIM = re.compile(r"<!--\s+/?wp:paragraph\b.*?-->", re.S)


def _paragraph_texts(html_: str) -> list[str]:
    """The normalized text of each <p> of an evidence op's html, in order."""
    return [norm_text(re.sub(r"<[^>]+>", " ", m)) for m in re.findall(r"<p\b[^>]*>(.*?)</p\s*>", html_, re.S | re.I)]


def _leading_paragraphs(raw: str, start: int, end: int, n: int) -> list[str]:
    """The visible text of up to `n` paragraphs that follow `start` directly: only whitespace and paragraph block
    delimiters may sit between them. Anything else (text outside a <p>, an image, a list) ends the run."""
    masked, out, i = mask(raw), [], start
    while len(out) < n:
        while i < end and raw[i].isspace():
            i += 1
        d = P_DELIM.match(raw, i)
        if d and d.end() <= end:
            i = d.end()
            continue
        m = P_OPEN.match(masked, i)
        if not m or raw[i:i + 2] != masked[i:i + 2]:
            break
        c = P_CLOSE.search(masked, m.end(), end)
        if not c:
            break
        out.append(visible(raw, m.start(), c.end(), masked)[0].strip())
        i = c.end()
    return out


def _evidence_in_place(raw: str, anchor: str, ops: list[dict]) -> bool:
    """True when the owner's evidence ops for one anchor already sit right under that heading, as the refresh put
    them: each answer's own paragraphs, the last one applied first (every evidence op inserts right after the
    heading). The same words anywhere else in the section, or inside another paragraph, are not a past publish."""
    want = [t for o in reversed(ops) for t in _paragraph_texts(o.get("html", ""))]
    if not want or not all(want):
        return False
    try:
        u = heading(raw, anchor)
    except RefreshError:
        return False
    return _leading_paragraphs(raw, u.end, section_end(raw, u), len(want)) == want


def already_in(raw: str, rec: dict) -> bool:
    """True when every edit of the refresh is already in the post (it was published before but its status was not
    saved): publishing again would duplicate content. Owner evidence counts only as its own paragraphs right under its
    anchor heading, where the refresh inserts it. A replaced or removed paragraph counts only when the text it removes
    (`match`) is gone from the post (and a replacement's new text is there); a remove_sentences op only when its
    paragraph no longer reads as it did and the paragraph it leaves is there; Tier A's summary (insert_at_start)
    only when the post carries the summary mark and its text. Other new text by its first 8 words when it has at least
    5 (a shorter text could be one the post already had). An insert that cannot be checked proves nothing: with no
    checkable edit the refresh is not in the post."""
    from .tier_a import SUMMARY_MARK
    text, checks, adds = visible(raw)[0], [], 0
    by_anchor: dict[str, list[dict]] = {}
    for o in rec.get("ops") or []:
        o = o or {}
        if o.get("html") and o.get("evidence"):
            by_anchor.setdefault(norm_text(o.get("match", "")), []).append(o)
    placed = {a: _evidence_in_place(raw, group[0].get("match", ""), group) for a, group in by_anchor.items()}
    for o in rec.get("ops") or []:
        o = o or {}
        kind, match = o.get("op"), norm_text(o.get("match", ""))
        new = norm_text(visible(o.get("html", ""))[0]) if o.get("html") else ""
        if o.get("evidence"):
            ok = placed[norm_text(o.get("match", ""))]
        elif kind == "remove_sentences":
            before, after = norm_text(o.get("paragraph_before") or ""), norm_text(o.get("paragraph_after") or "")
            if not before:
                continue
            ok = before not in text and (not after or after in text) and not any(
                norm_text(t) and norm_text(t) in text for t in o.get("sentences") or [] if norm_text(t) not in after)
        elif kind == "insert_at_start":
            ok = SUMMARY_MARK in raw and bool(new) and new in text
        elif kind in ("replace_paragraph", "remove_paragraph"):
            if not match:
                continue
            if kind == "replace_paragraph" and match in new:
                ok = bool(new) and new in text      # the new paragraph keeps the anchor: the whole of it must be there
            else:
                ok = match not in text and (kind == "remove_paragraph" or not new or new in text)
        elif not o.get("html"):
            continue
        else:
            words = new.split()[:8]
            if len(words) < 5:
                continue
            ok = " ".join(words) in text
        checks.append(ok)
        adds += kind != "replace_heading"
    return adds > 0 and all(checks)


def publish(ctx: Ctx, site: Site, rec: dict, wp: WordPress, allowed: set[str]) -> dict:
    post = wp.get("posts", rec["post_id"]) if rec.get("post_id") else None
    if post is None and rec.get("post_id"):
        post = wp.get("pages", rec["post_id"])
    if post is None or norm_url(post["link"]) != norm_url(rec["url"]):
        post = wp.find(rec["url"])
    if not post:
        return {"status": "failed", "detail": "no published post at this URL"}
    spec = with_evidence(rec)
    if already_in(post["raw"], spec):
        return {"status": "live", "post_id": post["id"], "kind": post["kind"], "saved": False,
                "detail": "already in the post (published before); nothing saved"}
    pv = preview(rec, post["raw"], allowed, ctx.day, "raw post")
    if not pv["ok"]:
        return {"status": "stale" if rec["preview"].get("stale") else "failed", "detail": rec["preview"]["error"]}
    backup = store.path("backups", site.domain, f"{post['id']}-{ctx.day}-refresh.html")
    if not backup.exists():
        store.write_text(backup, post["raw"])
    wp.save(post["kind"], post["id"], pv["result"].raw)
    receipt = getattr(wp, "last_write_receipt", None)
    identity = {k: receipt[k] for k in ("request_id", "op_id") if isinstance(receipt, dict) and receipt.get(k)}
    rec["result"] = {"date": str(ctx.day), "status": "saved", "post_id": post["id"], "kind": post["kind"], **identity}   # recorded before the re-check
    time.sleep(3)
    live, via = recheck(rec["url"])
    base = {"post_id": post["id"], "kind": post["kind"], "backup": str(backup.relative_to(store.path())).replace("\\", "/")}
    base.update(identity)
    show, cut = _snippets(spec, pv["result"].applied)
    gone = [norm_text(h) for h in pv["result"].removed_headings if h] + cut
    # what recheck_saved looks for on a later day when this check could not confirm the edits (v13)
    base["expect"] = {"show": show[:30], "cut": cut[:30], "gone": list(dict.fromkeys(gone))[:30]}
    if live.status != 200 or is_challenge(live.status, live.headers, live.text):
        # a 403 or a bot challenge shows nothing about the edits: saved, but unverified, never "visible"
        what = "a bot challenge" if is_challenge(live.status, live.headers, live.text) else ("no response" if not live.status else "an error page")
        return {**base, "status": "unverified", "http_status": live.status,
                "detail": f"saved to WordPress; the live re-check got HTTP {live.status} ({what}), so no edit is verified on the live page"}
    text = visible(live.text)[0]
    missing = [s for s in show if s not in text] + [s for s in cut if s in text]
    ok = not missing and not any(h in text for h in gone)
    seen = "" if via == "Googlebot" else " (read as a browser: Googlebot's user agent was refused)"
    return {**base, "status": "live" if ok else "saved", "http_status": 200,
            "detail": (f"every edit confirmed on the live page{seen}" if ok
                       else f"saved; live page 200{seen}, {len(missing)} of {len(show) + len(cut)} edits not visible yet (cache?)")}


def recheck(url: str):
    """The live page as Googlebot's user agent gets it, else as a browser (bot protection often challenges a spoofed
    crawler user agent from a datacenter, and the edits can still be read). Both past page caches (fixer.busted, v13):
    a cached copy can neither confirm nor deny the save, so "live" means the edits are on the page WordPress serves now."""
    live = fetch_as(busted(url), "Googlebot")
    if live.status == 200 and not is_challenge(live.status, live.headers, live.text):
        return live, "Googlebot"
    alt = fetch(busted(url))
    if alt.status == 200 and not is_challenge(alt.status, alt.headers, alt.text):
        return alt, "browser"
    return live, "Googlebot"


RECHECK_SAVED_DAYS = 14     # a refresh saved but not seen live is looked at again once a day for this long
RECHECK_SAVED_LIMIT = 5     # fetches per site per run


def recheck_saved(site: Site, day: date, items: list[dict] | None = None, limit: int = RECHECK_SAVED_LIMIT) -> dict:
    """Published refreshes whose save the re-check did not see ("saved") or could not read ("unverified") get one look
    a day past page caches on later days (v13, as fixer.recheck_stored does for the fixer's saves): when every edit
    shows, the record and its data/fixes row become live. Only records that kept what to look for (`expect`)."""
    items = load(site.domain) if items is None else items
    since = str(day - timedelta(days=RECHECK_SAVED_DAYS))
    ended = final_states(site, day, items, since)
    todo = [r for r in items if r.get("status") == "published" and isinstance(r.get("result"), dict)
            and r["result"].get("status") in ("saved", "unverified") and isinstance(r["result"].get("expect"), dict)
            and not r["result"].get("final")
            and since <= str(r["result"].get("date") or "") < str(day) and r["result"].get("rechecked") != str(day)][:limit]
    up = 0
    for r in todo:
        res, exp = r["result"], r["result"]["expect"]
        res["rechecked"] = str(day)
        live, via = recheck(r["url"])
        if live.status != 200 or is_challenge(live.status, live.headers, live.text):
            continue
        text = visible(live.text)[0]
        ok = (all(x in text for x in exp.get("show") or []) and not any(x in text for x in exp.get("cut") or [])
              and not any(x in text for x in exp.get("gone") or []))
        if ok and (exp.get("show") or exp.get("cut") or exp.get("gone")):
            res.update(status="live", http_status=200, detail=f"{res.get('detail', '')}; every edit confirmed on a cache-bypassing fetch on {day}")
            _event(r, day, "live", "confirmed on a cache-bypassing fetch")
            up += 1
            fixes = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
            for f in fixes:
                if isinstance(f, dict) and f.get("fix") == "refresh" and str(f.get("detail", "")).startswith(f"{r['id']}:"):
                    f.update(result="live", verified=True, rechecked=str(day))
            store.write_json(store.data("fixes", f"{site.domain}.json"), fixes)
    if todo or ended:
        save(site.domain, items)
    return {"rechecked": len(todo), "live": up, **({"final": ended} if ended else {})}


def final_states(site: Site, day: date, items: list[dict], since: str) -> int:
    """v19 (C28.I): published refreshes left saved or unverified that no later look can settle get their last word
    (`final`, also on their data/fixes row): one saved before v13 kept what to look for (`expect`; plantastichaven
    r-3426 and r-3442 of 2026-11-30), or one whose RECHECK_SAVED_DAYS window has ended. The status stays (a write
    never confirmed live); nothing looks again. Changes `items` in place; returns how many."""
    done: dict[str, str] = {}
    for r in items:
        res = r.get("result") if isinstance(r.get("result"), dict) else None
        if (r.get("status") != "published" or not res or res.get("status") not in ("saved", "unverified")
                or res.get("final")):
            continue
        if not isinstance(res.get("expect"), dict):
            why = "no re-check possible: saved before the refresh kept what to look for (expect); never confirmed live"
        elif str(res.get("date") or "") < since:
            why = (f"re-check window ended ({RECHECK_SAVED_DAYS} days after the save); last looked "
                   f"{res.get('rechecked') or 'never'}; never confirmed live")
        else:
            continue
        res.update(final=why, final_on=str(day), detail=f"{res.get('detail', '')}; {why}")
        done[str(r.get("id"))] = why
    if done:
        p = store.data("fixes", f"{site.domain}.json")
        fixes = store.read_json(p, []) or []
        touched = False
        for f in fixes if isinstance(fixes, list) else []:
            rid = str(f.get("detail", "")).split(":", 1)[0] if isinstance(f, dict) and f.get("fix") == "refresh" else ""
            if rid in done and f.get("result") in ("saved", "unverified") and not f.get("final"):
                f.update(final=done[rid], final_on=str(day))
                touched = True
        if touched:
            store.write_json(p, fixes)
    return len(done)


def pace(items: list[dict], day: date) -> str:
    """Why an approved refresh must wait today ('' when it may publish): 1 per site per day, 3 per rolling 7 days."""
    dates = [str((r.get("result") or {}).get("date", "")) for r in items
             if r.get("status") == "published" and (r.get("result") or {}).get("saved") is not False]
    today = sum(1 for d in dates if d == str(day))
    week = sum(1 for d in dates if str(day - timedelta(days=6)) <= d <= str(day))
    if today >= PUBLISH_PER_DAY:
        return f"{today} refresh already published on this site today (limit {PUBLISH_PER_DAY} a day)"
    if week >= PUBLISH_PER_WEEK:
        return f"{week} refreshes published on this site in the last 7 days (limit {PUBLISH_PER_WEEK})"
    return ""


def drafted_this_week(items: list[dict], day: date) -> int:
    return sum(1 for r in items if r.get("source") == "engine draft" and str(r.get("created", "")) >= str(day - timedelta(days=6)))


# every draft the engine writes for the owner's batch: one daily budget (drafting.drafts_per_site_per_day)
DRAFT_SOURCES = ("engine draft", "tier a summary", "tier a claims")


def drafted_today(items: list[dict], day: date) -> int:
    """Engine drafts written today (Tier A's owner drafts included): new records and older records a draft
    replaced today."""
    return sum(1 for r in items if r.get("source") in DRAFT_SOURCES and (
        str(r.get("created", "")) == str(day)
        or any(isinstance(h, dict) and h.get("date") == str(day) and h.get("event") == "updated"
               and str(h.get("detail", "")).startswith(DRAFT_SOURCES) for h in r.get("history") or [])))


STARTED = time.monotonic()            # this process's start: the morning run's clock for AI work
AI_WALL_SECONDS = 60 * 60             # no new AI work after this (the workflow is stopped at 120 minutes)


def ai_time_left() -> bool:
    """True while the run is young enough to start AI work (drafts, Tier A summaries)."""
    return time.monotonic() - STARTED < AI_WALL_SECONDS


def ai_share(ctx: Ctx) -> int:
    """One site's share of the run's AI calls (the drafter's budget, llm max_drafts_per_run, over the WordPress
    sites, at least 1), so the sites drafted last still get theirs. No limit when the drafter states no budget."""
    budget = getattr(ctx.drafter, "budget", None)
    if not isinstance(budget, int) or isinstance(budget, bool):
        return 10 ** 6
    n = sum(1 for s in getattr(ctx.cfg, "sites", None) or [] if getattr(s, "wordpress", False)) or 1
    return max(1, budget // n)


def ai_used(ctx: Ctx) -> int:
    v = getattr(ctx.drafter, "used", 0)
    return v if isinstance(v, int) else 0


def drafts_per_day(cfg) -> int:
    """sites.yaml drafting.drafts_per_site_per_day (a whole number of 0 or more), else MAX_DRAFTS_PER_SITE."""
    raw = getattr(cfg, "raw", None) or {}
    d = raw.get("drafting") if isinstance(raw, dict) else None
    v = d.get("drafts_per_site_per_day", MAX_DRAFTS_PER_SITE) if isinstance(d, dict) else MAX_DRAFTS_PER_SITE
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else MAX_DRAFTS_PER_SITE


def content_hash(rec: dict) -> str:
    """A fingerprint of what an approval approves (edits, SEO fields, evidence asks, page): a batch approval names
    the hash it saw, so a draft replaced after it was listed is never approved by that listing."""
    keep = {k: rec.get(k) for k in ("url", "ops", "seo_title", "meta_description", "evidence_needed")}
    return hashlib.sha1(json.dumps(keep, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()[:12]


def hold(day: date, domain: str | None = None) -> tuple[bool, str]:
    """True while a Google core or spam update rolls out, and after it ends until Search Console data (the domain's
    newest day, else day - 3) reaches end + 7 (C1). Without the updates module there is no hold; when it fails,
    drafting holds (nothing is lost by drafting a day later)."""
    try:
        from .updates import evaluation_hold
    except ImportError:
        return False, ""
    try:
        held, reason = evaluation_hold(day, domain) if domain else evaluation_hold(day)
    except Exception as exc:   # an unreadable update feed must not let drafting run blind into a rollout
        return True, f"update check failed ({type(exc).__name__}): drafting waits"
    return bool(held), str(reason or "")


def candidates(site: Site, day: date, items: list[dict]) -> list[dict]:
    """Pages whose average position worsened by 3+ with real impressions (page totals, current vs prior). None while
    a Google core or spam update rolls out, or until the site's Search Console data reaches a week after it ends: a
    drop then is not evidence about the page."""
    import csv
    f = store.data("search", site.domain)
    if not (f / "gsc_pages_prior.csv").exists() or hold(day, site.domain)[0]:
        return []
    def rd(name: str) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for r in csv.DictReader((f / name).open(encoding="utf-8")):
            k = norm_url(r["page"].split("#")[0])
            clean = "#" not in r["page"] and "?" not in r["page"]
            cur = out.get(k)
            if cur is None or (clean and not cur["_clean"]) or (clean == cur["_clean"] and float(r["impressions"] or 0) > float(cur["impressions"] or 0)):
                out[k] = {**r, "_clean": clean}
        return out
    cur, pri = rd("gsc_pages.csv"), rd("gsc_pages_prior.csv")
    busy = _busy(items, day)
    out = []
    for k, p in pri.items():
        c = cur.get(k) or {}
        pi, pp = float(p.get("impressions") or 0), float(p.get("position") or 0)
        ci, cp = float(c.get("impressions") or 0), float(c.get("position") or 0)
        if k in busy or pi < 150 or not cp or cp - pp < 3:
            continue
        out.append({"url": p["page"].split("#")[0], "impressions_prior": pi, "impressions": ci, "position_prior": pp, "position": cp,
                    "clicks_prior": float(p.get("clicks") or 0), "clicks": float(c.get("clicks") or 0), "score": pi * (cp - pp)})
    return sorted(out, key=lambda r: -r["score"])


FAILED_PAUSE_DAYS = 30   # a draft that failed its checks: no new draft for that page for this long


def _last_event(rec: dict, event: str) -> str:
    """The date of the record's newest `event` (its created date when the history has none)."""
    dates = [str(h.get("date", "")) for h in rec.get("history") or [] if isinstance(h, dict) and h.get("event") == event]
    return max(dates) if dates else str(rec.get("created", ""))


def _busy(items: list[dict], day: date, rejected: bool = True) -> set[str]:
    """Pages that get no new draft: an open refresh, one published within COOLDOWN_DAYS, one that failed its checks
    or went stale within FAILED_PAUSE_DAYS, and (`rejected`) one the owner rejected within COOLDOWN_DAYS. Content-check pages judge
    a rejection by its findings instead (quality_candidates)."""
    out = set()
    for r in items:
        st = r.get("status")
        if (st in ("drafted", "approved")
                or (st == "published" and str((r.get("result") or {}).get("date", "")) >= str(day - timedelta(days=COOLDOWN_DAYS)))
                or (st in ("failed", "stale") and _last_event(r, st) >= str(day - timedelta(days=FAILED_PAUSE_DAYS)))
                or (rejected and st == "rejected" and _last_event(r, "rejected") >= str(day - timedelta(days=COOLDOWN_DAYS)))):
            out.add(norm_url(r["url"]))
    return out


def quality_candidates(site: Site, day: date, items: list[dict]) -> list[dict]:
    """Pages the content checks flagged (aeo.quality: a past year presented as current in an H2 or the first
    paragraph, an unverifiable first-person money or result claim), most severe first. A page the owner rejected is
    not drafted again while its findings are the ones it was rejected with. The draft updates the content, never just
    the year, and publishes only after the owner's fact check (C3)."""
    from .. import quality
    busy = _busy(items, day, rejected=False)
    turned_down: dict[str, set[str]] = {}
    for r in items:
        if r.get("status") == "rejected":
            turned_down.setdefault(norm_url(r["url"]), set()).add(
                str((r.get("rejected") or {}).get("findings") or quality.findings_key(r.get("quality"))))
    out = []
    for p in quality.refresh_targets(site.domain):
        k = norm_url(p["url"])
        if k in busy or not site.owns(p["url"]) or quality.findings_key(p) in turned_down.get(k, ()):
            continue
        out.append({"url": p["url"], "title": p.get("title", ""),
                    "quality": {"stale_years": list(p.get("stale_years") or []), "claims": list(p.get("claims") or [])}})
    return out


def draft_order(site: Site, day: date, items: list[dict]) -> list[dict]:
    """Refresh candidates in drafting order. Pages that lost rankings and are flagged by the content checks come first
    (biggest drop first), then ranking drops and content-check pages alternate, a ranking drop first: of the two
    weekly drafts a site gets, one always goes to a ranking drop while there is one, so hundreds of flagged pages never
    starve them."""
    lost = candidates(site, day, items)
    by_url = {norm_url(c["url"]): c for c in lost}
    both, flagged = [], []
    for q in quality_candidates(site, day, items):
        c = by_url.pop(norm_url(q["url"]), None)
        (both if c else flagged).append({**c, **q} if c else q)
    drops = sorted(both, key=lambda r: -r["score"]) + [c for c in lost if norm_url(c["url"]) in by_url]
    out = []
    for i in range(max(len(drops), len(flagged))):
        out += drops[i:i + 1] + flagged[i:i + 1]
    return out


SPEC_SCHEMA = {
    "type": "object",
    "properties": {
        "why": {"type": "string"}, "target_queries": {"type": "array", "items": {"type": "string"}},
        "seo_title": {"type": "string"}, "meta_description": {"type": "string"},
        "ops": {"type": "array", "items": {"type": "object", "properties": {
            "op": {"type": "string", "enum": list(DRAFT_OPS)}, "match": {"type": "string"}, "html": {"type": "string"},
            "required": {"type": "boolean"}, "allow_drop": {"type": "array", "items": {"type": "string"}}},
            "required": ["op", "match", "html", "required", "allow_drop"], "additionalProperties": False}},
        "evidence_needed": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string"}, "ask": {"type": "string"}, "kind": {"type": "string", "enum": list(EVIDENCE_KINDS)},
            "anchor": {"type": "string"}}, "required": ["id", "ask", "kind", "anchor"], "additionalProperties": False}},
    },
    "required": ["why", "target_queries", "seo_title", "meta_description", "ops", "evidence_needed"], "additionalProperties": False,
}

DRAFT_SYSTEM = (
    "You refresh an existing article on a small content website. You make exact, minimal-risk edits described as ops "
    "(see the schema).\n"
    "What to write:\n"
    "- Lead with what only this site can say: its own observations, tests, measurements, photos and decisions. You do "
    "not have that material. Never write first-hand claims ('we tested', 'in my experience', 'I found'), test results, "
    "numbers, prices or dates that are not already in the page text. Where the page needs the owner's own material, "
    "return 1-4 evidence_needed asks instead: each a specific question the owner can answer in a few sentences (which "
    "plant, where, how long, what happened, a reading, a photo and what it shows), kind experience|measurement|photo|"
    "source, and an anchor that is the exact full text of an h2-h4 heading on the page or added by your ops: the "
    "owner's answer is inserted as a paragraph right under that heading.\n"
    "- Answer the page's long, specific questions (the longer queries below, with several conditions) inside the "
    "existing section that covers each topic, in the first sentence or two of that section. Google's December 2026 core "
    "update targets longer and more complex questions.\n"
    "- One section answers a group of related queries. Never add a section per query variation and never suggest new "
    "pages: Google treats pages made for query variations as scaled content abuse.\n"
    "- Keep general facts to what is well established, give ranges, no filler. Remove duplicated or boilerplate sections. "
    "Keep the page within about 40% more words than now.\n"
    "- Never change only a year in a title, heading or sentence: a page's date moves only with a real content update. "
    "Where the page presents a past year as current, update the content that year stands for (what is recommended, "
    "what changed, what still holds) or drop the year; what you cannot confirm becomes an evidence_needed ask.\n"
    "- A first-person money or result claim the page cannot prove ('I made $X', 'we grew traffic 300%') is removed, or "
    "kept only with an evidence_needed ask (kind measurement or source) for the owner's proof.\n"
    "Edit rules: `match` is copied exactly from the page text below (6-14 words of one paragraph, or a heading's full "
    "text) and occurs once; html uses only p, h2, h3, h4, ul, ol, li, strong, em, a, table, thead, tbody, tr, th, td, br, "
    "no attributes except href; links only to the site URLs listed; never touch paragraphs with images, product boxes "
    "or affiliate links. Return 3-8 ops.")


def page_text(content: str) -> str:
    """Rendered post HTML as plain text, headings marked with ##."""
    t = re.sub(r"<(h[2-4])[^>]*>", "\n\n## ", content)
    t = re.sub(r"</(p|li|h[2-4]|tr|div|section|blockquote)>|<br\s*/?>", "\n\n", t, flags=re.I)
    t = re.sub(r"</t[dh]>", " | ", t, flags=re.I)
    t = H.unescape(re.sub(r"<[^>]+>", "", t))
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", t)).strip()


def _headings(html_: str) -> list[str]:
    return [visible(html_, m.start(), m.end())[0].strip() for m in HEADING.finditer(mask(html_)) if m.group(1) in "234"]


def screen(ops: list[dict], text: str) -> tuple[list[dict], list[str], list[str]]:
    """Drop draft ops that add a first-hand claim or a price the page does not already carry (only the owner can
    make those); list the other numbers the owner must fact-check. Returns (kept ops, dropped reasons, numbers)."""
    have = norm_text(text).lower()
    blocks = [norm_text(b.removeprefix("## ")) for b in re.split(r"\n\s*\n", text) if b.strip()]
    kept, dropped, numbers = [], [], []
    for i, o in enumerate(ops, 1):
        new = norm_text(re.sub(r"<[^>]+>", " ", (o or {}).get("html", "")))
        bad = [m.group(0) for rx in (FIRST_HAND, PRICE) for m in rx.finditer(new) if norm_text(m.group(0)).lower() not in have]
        if bad:
            dropped.append(f"edit {i} dropped: adds {', '.join(repr(b) for b in bad[:3])}, which only the owner can state")
            continue
        match = norm_text((o or {}).get("match", ""))
        old = next((b for b in blocks if match and match in b), "") if str((o or {}).get("op", "")).startswith("replace") else ""
        bump = year_bump(old, new) if old else []
        if not old and str((o or {}).get("op", "")).startswith("insert") and DATE_STAMP.match(new):   # "Updated December 2026"
            bump = YEARS.findall(new)
        if bump:
            dropped.append(f"edit {i} dropped: it only sets the year to {', '.join(bump)}; a page's date moves only with a "
                           "real content update")
            continue
        kept.append(o)
        numbers += [n for n in re.findall(r"\d+(?:[.,]\d+)?", new) if n not in have and n not in numbers]
    return kept, dropped, numbers[:20]


YEARS = re.compile(r"\b(?:19|20)\d{2}\b")
# an inserted date stamp and nothing else ("Updated: December 2026", "Last reviewed 1 Dec 2026", "(2026)")
DATE_STAMP = re.compile(r"^\W*(?:(?:last\s+)?(?:updated|reviewed|revised|refreshed|checked|fact[- ]checked|current|accurate)"
                        r"(?:\s+(?:as\s+of|on|in|for))?\W*)?(?:\d{1,2}(?:st|nd|rd|th)?\s+)?"
                        r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+)?(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?"
                        r"(?:19|20)\d{2}\W*$", re.I)


def _no_years(s: str) -> str:
    return " ".join(re.sub(r"[()\[\]|:,–—-]", " ", YEARS.sub(" ", norm_text(s))).lower().split())


def year_bump(old: str, new: str) -> list[str]:
    """The years `new` adds when it otherwise says exactly what `old` says (a year-only edit), else []."""
    added = sorted(set(YEARS.findall(norm_text(new))) - set(YEARS.findall(norm_text(old))))
    return added if added and _no_years(old) == _no_years(new) else []


def evidence_asks(asks: list[dict], headings: list[str], fallback_query: str) -> list[dict]:
    """1-4 evidence asks, each anchored to a heading that exists (on the page or added by the draft), renumbered e1..eN."""
    have = {norm_text(h): h for h in headings if h}
    out = []
    for a in asks or []:
        anchor = have.get(norm_text((a or {}).get("anchor", "")))
        ask = " ".join(str((a or {}).get("ask", "")).split())
        if anchor and ask and len(out) < MAX_EVIDENCE:
            out.append({"id": f"e{len(out) + 1}", "ask": ask[:300], "anchor": anchor,
                        "kind": a.get("kind") if a.get("kind") in EVIDENCE_KINDS else "experience"})
    if not out and have:
        out.append({"id": "e1", "kind": "experience", "anchor": next(iter(have.values())),
                    "ask": f'What have you seen yourself that answers "{fallback_query}"? A few sentences in your own words.'})
    return out


def draft(ctx: Ctx, site: Site, cand: dict, content: str, modified: str, seo_current: dict | None = None) -> dict | None:
    """Claude drafts a refresh from the page's own text and its Search Console queries. Needs the owner's fact check
    and evidence before it can publish."""
    import csv
    f = store.data("search", site.domain)
    q = lambda n: sorted(([r for r in csv.DictReader((f / n).open(encoding="utf-8")) if norm_url(r["page"].split("#")[0]) == norm_url(cand["url"])]
                          if (f / n).exists() else []), key=lambda r: -float(r["impressions"] or 0))[:25]
    text = page_text(content)[:18000]
    links = "\n".join(sorted(live_urls(site.domain)))[:6000]
    now, before = q("gsc_queries.csv"), q("gsc_queries_prior.csv")
    long_q = sorted({r["query"] for r in now + before if len(r["query"].split()) >= 6}, key=lambda s: -len(s))[:12]
    dropped_rank = cand.get("position_prior") is not None
    found = cand.get("quality") or {}
    problems = ([f"- A past year presented as current ({y['where']}): \"{y['text']}\"" for y in found.get("stale_years", [])]
                + [f"- An unverifiable first-person {c['kind']} claim: \"{c['text']}\"" for c in found.get("claims", [])])
    q_blob = " ".join([cand.get("title", ""), cand["url"], *(r["query"] for r in now[:8])])
    vault_hits = evidence.match(site.domain, q_blob, limit=4)
    vault_block = (
        "\nVerified first-hand owner observations already in the site's evidence vault "
        "(you may weave these exact facts in verbatim without inventing extra numbers or claims):\n"
        + "\n".join(f"- [{e.get('kind', 'experience')}] {e.get('text', '')}" for e in vault_hits)
        + "\n"
        if vault_hits else ""
    )
    spec = ctx.drafter.json(
        DRAFT_SYSTEM,
        f"Page: {cand['url']}\n"
        + (f"Google: {cand['impressions_prior']:.0f} impressions at position {cand['position_prior']:.1f} the 28 days "
           f"before, now {cand['impressions']:.0f} at {cand['position']:.1f}.\n" if dropped_rank else "")
        + (f"Today is {ctx.day:%B %Y}. Content problems the engine's checks found; fix these first (see the rules on "
           "years and claims):\n" + "\n".join(problems[:10]) + "\n" if problems else "")
        + vault_block
        + "Queries now: " + "; ".join(f"{r['query']} (pos {r['position']}, {r['impressions']} impr)" for r in now)
        + "\nQueries before: " + "; ".join(f"{r['query']} (pos {r['position']}, {r['impressions']} impr)" for r in before)
        + "\nLong, specific questions to answer inside existing sections: " + ("; ".join(long_q) or "none in the data")
        + f"\n\nSite URLs you may link to:\n{links}\n\nPage text (## marks headings):\n{text}",
        SPEC_SCHEMA, max_tokens=16000, tier="flagship")
    if not spec:
        return None
    from ..llm import drafted_by
    by = drafted_by(ctx.drafter)
    proposed = [o for o in spec.get("ops") or [] if isinstance(o, dict) and o.get("op") in DRAFT_OPS]
    ops, dropped, numbers = screen(proposed, text)
    # an edit anchored on a heading that only a dropped edit would have added cannot apply: it goes too
    on_page = {norm_text(h) for h in _headings(content)}
    lost_heads = {norm_text(h) for o in proposed if not any(o is k for k in ops) for h in _headings(o.get("html", ""))} - on_page
    for o in [o for o in ops if o.get("op") in HEADING_ANCHORED and norm_text(o.get("match", "")) in lost_heads]:
        ops.remove(o)
        dropped.append(f"edit {proposed.index(o) + 1} dropped: its heading “{o.get('match', '')}” came from a dropped edit")
    lost_required = [i for i, o in enumerate(proposed, 1) if o.get("required") and not any(o is k for k in ops)]
    seo_current = {k: v for k, v in (seo_current or {}).items() if v}
    current_title = seo_current.get("title") or cand.get("title") or ""
    if current_title and spec.get("seo_title") and (year_bump(current_title, spec["seo_title"])
                                                    or year_bump(_brandless(current_title), _brandless(spec["seo_title"]))):
        dropped.append(f"SEO title dropped: it only sets the year ({spec['seo_title']}); the title's year changes with the content")
        spec["seo_title"] = ""
    added = [h for o in ops for h in _headings((o or {}).get("html", ""))]
    top = (now or before or [{"query": cand["url"]}])[0]["query"]
    why = []
    if dropped_rank:
        why.append(f"Position {cand['position_prior']:.1f} → {cand['position']:.1f} on {cand['impressions_prior']:.0f} → "
                   f"{cand['impressions']:.0f} impressions (Search Console page totals).")
    if found.get("stale_years"):
        why.append("Presents " + ", ".join(sorted({str(y["year"]) for y in found["stale_years"]})) + " as current (content check).")
    if found.get("claims"):
        why.append(f"{len(found['claims'])} first-person money or result claim{'s' if len(found['claims']) != 1 else ''} "
                   "readers cannot verify (content check).")
    out = {**spec, "ops": ops, "url": cand["url"], "post_id": None, "based_on_modified": modified,
           "evidence_needed": evidence_asks(spec.get("evidence_needed") or [], _headings(content) + added, top),
           "screened": dropped, "numbers_to_check": numbers, "why": " ".join(why + [spec.get("why", "")]).strip()}
    if found:
        out["quality"] = found
    if by:
        out["drafted_by"] = by
    if seo_current:
        out["seo_current"] = seo_current
    if lost_required:      # never silently: the refresh would not be what was drafted, so it waits for a redraft
        out["stale_reason"] = (f"screening dropped required edit{'s' if len(lost_required) > 1 else ''} "
                               f"{', '.join(map(str, lost_required))} (see screened): redraft needed")
    return out


HEADING_ANCHORED = ("insert_after_heading", "insert_before_heading", "replace_heading", "remove_section")


def _brandless(title: str) -> str:
    """A title without its trailing site-name part ("Best Traps 2025 | MiceGone" → "Best Traps 2025")."""
    parts = re.split(r"\s+[|–—-]\s+", str(title or "").strip())
    return parts[0] if len(parts) > 1 else str(title or "")


def seo_of(page_html: str) -> dict:
    """The live SEO title and meta description of a public page (what the SEO plugin rendered)."""
    t = re.search(r"<title[^>]*>(.*?)</title\s*>", page_html or "", re.S | re.I)
    d = re.search(r"<meta\b(?=[^>]*\bname\s*=\s*[\"']description[\"'])[^>]*\bcontent\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", page_html or "", re.I)
    return {"title": " ".join(H.unescape(t.group(1)).split()) if t else "",
            "meta_description": " ".join(H.unescape(d.group(1) or d.group(2) or "").split()) if d else ""}


def _log_fix(site: Site, row: dict) -> None:
    history = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
    store.write_json(store.data("fixes", f"{site.domain}.json"), history + [row])


# Two refreshes went live on 2026-11-30, before evidence asks existed: Claude-written expansions with no first-hand
# material, approved in chat without a fact-check record. They are not reverted; the owner is asked for specific
# first-hand evidence, each under a heading the refresh added, and it goes in as a follow-up refresh.
LEGACY_EVIDENCE = {
    "r-3426-20261130": [
        {"id": "e1", "kind": "experience", "anchor": "How much light does a philodendron need? Light levels in numbers",
         "ask": "Which of your own philodendrons (variety) grows where: window direction, distance from the glass in feet, "
                "and how its new leaves changed over the following weeks."},
        {"id": "e2", "kind": "measurement", "anchor": "How many hours of light does a philodendron need?",
         "ask": "A light reading you took at your plant's spot (foot-candles or lux, from a meter or phone app), with the "
                "time of day and the window direction."},
        {"id": "e3", "kind": "photo", "anchor": "Which grow light works best for a philodendron?",
         "ask": "If you grow one under a lamp: which lamp, how far above the leaves, how many hours a day, and one sentence "
                "describing your photo of the setup (upload the photo in WordPress)."}],
    "r-3442-20261130": [
        {"id": "e1", "kind": "experience", "anchor": "Which houseplants handle dry air and AC best?",
         "ask": "Which plants you have kept in an air-conditioned room yourself, how far from the vent, for how long, "
                "and which of them struggled."},
        {"id": "e2", "kind": "measurement", "anchor": "What humidity do plants need in an AC room?",
         "ask": "A hygrometer reading from your own AC room (percent relative humidity, with the month and how long the "
                "AC had been running)."},
        {"id": "e3", "kind": "photo", "anchor": "Best plants for air-conditioned offices",
         "ask": "One sentence describing your photo of a plant in your AC room or office: where it stands and how it looks "
                "(upload the photo in WordPress)."}],
}


# the close evidence only the owner writes: control.apply ("done|dismissed by <who> via dashboard", also for issue
# comments) and `aeo done <id>` ("closed by hand"). Every other close is the engine's: store.sweep ("not re-detected"),
# the standup's audit check ("audit <day>: <code> resolved on <url>"), and this module's own closes.
OWNER_CLOSE = re.compile(r"(?:^|· )done: (?:(?:done|dismissed) by [^·]+? via \w+|closed by hand)\s*(?:·|$)")


def _closed_by_owner(domain: str, key: str) -> bool:
    """The owner closed or dismissed this action: the engine stops raising it. Only the owner's own close counts;
    an engine close (the sweep, the standup's audit check) is no decision of theirs."""
    return any(r.get("site") == domain and r.get("key") == key and r.get("status") == "done"
               and OWNER_CLOSE.search(str(r.get("evidence") or "")) for r in store.actions())


def _close(domain: str, key: str, day: date, evidence: str) -> None:
    for r in store.open_actions(domain):
        if r.get("key") == key:
            store.close_action(r["id"], day, evidence)


def _bump(out: dict, k: str) -> None:
    out[k] = out.get(k, 0) + 1


def evidence_followups(ctx: Ctx, site: Site) -> int:
    """For each published refresh in LEGACY_EVIDENCE that was approved without a fact check, keep one evidence-only
    follow-up refresh (its asks, no edits) and one owner action naming what to add and where. Returns the open count."""
    items = load(site.domain)
    by_id = {r.get("id"): r for r in items}
    for rec in items:
        asks = LEGACY_EVIDENCE.get(rec.get("id"))
        if not asks or rec.get("status") != "published" or (rec.get("approved") or {}).get("fact_checked") or rec.get("evidence_followup"):
            continue
        if any(norm_url(r["url"]) == norm_url(rec["url"]) and r.get("status") in ("drafted", "approved", "stale", "failed") for r in items):
            continue      # another refresh of this page is open: add() would replace it; ask again once it is settled
        f = add(site.domain, {"url": rec["url"], "post_id": rec.get("post_id"), "ops": [], "evidence_needed": asks,
                              "target_queries": rec.get("target_queries", []),
                              "why": f"Adds your own first-hand evidence to {rec['id']}, published {(rec.get('result') or {}).get('date', '')} "
                                     "(Claude-written, no first-hand material). Nothing is removed."}, ctx.day, "evidence follow-up")
        items = load(site.domain)
        by_id = {r.get("id"): r for r in items}
        by_id[rec["id"]]["evidence_followup"] = f["id"]
        _event(by_id[rec["id"]], ctx.day, "evidence asked", f"follow-up {f['id']}")
        save(site.domain, items)
    pend = [(r, by_id.get(r.get("evidence_followup"))) for r in items if r.get("id") in LEGACY_EVIDENCE and r.get("status") == "published"
            and not (r.get("approved") or {}).get("fact_checked")]
    pend = [(r, f) for r, f in pend if f is None or f.get("status") not in ("published", "rejected")]
    key = f"refresh-evidence:{site.domain}"
    if not pend:
        _close(site.domain, key, ctx.day, "evidence saved to WordPress or declined")
        return 0
    if not _closed_by_owner(site.domain, key):
        parts = []
        for r, f in pend:
            asks = (f or {}).get("evidence_needed") or LEGACY_EVIDENCE[r["id"]]
            parts.append(f"{urlsplit(r['url']).path} ({(f or {}).get('id', 'follow-up not created yet')}): "
                         + "; ".join(f'{e["id"]} under "{e["anchor"]}": {e["ask"].rstrip(".")}' for e in asks))
        store.add_action(site.domain, f"Add your own first-hand evidence to the {len(pend)} Claude-written refreshes published "
                         "without any (no revert needed). " + " | ".join(parts) + " Then: python -m aeo decide refresh <id> approve "
                         "--note '{\"fact_checked\": true, \"evidence\": {\"e1\": \"your words\"}, \"waived\": \"why any is skipped\"}'",
                         "refresh", ctx.owner, link=pend[0][0]["url"], evidence=f"{len(pend)} published refreshes with no first-hand material",
                         when=ctx.day, key=key)
    return len(pend)


def _live_seo(wp: WordPress, kind: str, post_id: int) -> dict | None:
    """The SEO title and description the post's SEO plugin holds now ({"title", "description"}, "" when unset),
    read through the helper; None when they cannot be read."""
    read = getattr(wp, "get_seo_meta", None)
    if read is None:
        return None
    try:
        got = read(kind, post_id)
    except (requests.RequestException, NoAccess, ValueError):
        return None
    return got if isinstance(got, dict) else None


def _same(a, b) -> bool:
    return " ".join(str(a or "").split()) == " ".join(str(b or "").split())


def seo_meta(ctx: Ctx, site: Site, rec: dict, wp: WordPress | None, apply: bool) -> str:
    """The approved SEO title and meta description: written through the helper plugin when it is installed, the
    approval carries the fact check and each field still holds what it held before (empty, or its value when the
    refresh was drafted), else left to the owner as one paste action. A field that already holds the approved value
    is not written again; one that holds anything else was set by hand and is never overwritten. Once the owner
    closes the paste action, the engine leaves both fields to them. Returns written|owner|action|none."""
    if rec.get("status") != "published" or not rec.get("manual") or rec.get("seo_meta"):
        return "none"
    key = f"refresh-seo:{rec['id']}"
    if _closed_by_owner(site.domain, key):      # pasted (perhaps edited) or declined by the owner: never written over
        rec["seo_meta"] = {"date": str(ctx.day), "by": "owner"}
        rec["manual"] = []
        _event(rec, ctx.day, "seo meta left to the owner", "the owner closed the paste action")
        return "owner"
    try:
        feats = (getattr(wp, "helper_features", None) or (lambda: frozenset()))() if (apply and wp is not None) else frozenset()
    except (requests.RequestException, NoAccess, ValueError):
        feats = frozenset()          # helper unreachable: the owner action stays
    if "seo_meta" in feats and (rec.get("approved") or {}).get("fact_checked") and (rec.get("result") or {}).get("post_id"):
        cur = rec.get("seo_current") or {}
        kind, pid = rec["result"].get("kind") or "posts", rec["result"]["post_id"]
        live = _live_seo(wp, kind, pid)
        write, previous, by_hand = {}, {}, []
        for field, cur_key, new in (("title", "title", rec.get("seo_title")), ("description", "meta_description", rec.get("meta_description"))):
            if live is None or not new or new == cur.get(cur_key) or _same(live.get(field), new):
                continue
            if _same(live.get(field), "") or _same(live.get(field), cur.get(cur_key)):
                write[field], previous[cur_key] = new, str(live.get(field) or "")
            else:
                by_hand.append(field)
        if live is not None and not by_hand:
            try:
                ok = (wp.set_seo_meta(kind, pid, title=write.get("title"), description=write.get("description"))
                      if write else True)            # nothing to write: the fields already hold the approved values
            except (requests.RequestException, NoAccess, ValueError):
                ok = False
            except WriteConflict as exc:     # the owner's limits or the shared lock: a wait, never a paste ask
                ctx.log(f"[{site.domain}] refresh {rec['id']} SEO fields wait: {str(exc)[:160]}")
                return "none"
            if ok:
                rec["seo_meta"] = ({"date": str(ctx.day), "title": write.get("title"), "description": write.get("description"),
                                    "previous": previous} if write else {"date": str(ctx.day), "by": "owner"})
                rec["manual"] = []
                _event(rec, ctx.day, "seo meta written" if write else "seo meta already set",
                       "SEO fields saved through the helper" if write else "the SEO plugin already holds the approved values")
                _close(site.domain, key, ctx.day, "written by the engine through the helper" if write else "already set in the SEO plugin")
                return "written" if write else "owner"
    why = ""
    if "seo_meta" in feats and not (rec.get("approved") or {}).get("fact_checked") and (rec.get("result") or {}).get("post_id"):
        done, why = grounded_seo_meta(ctx, site, rec, wp)
        if done:
            _close(site.domain, key, ctx.day, f"written by the engine through the helper: {done}")
            return "written"
    if not why:     # nothing tried this run (helper unreachable, no apply): a re-raise keeps what the row last said
        old = next((r for r in store.open_actions(site.domain) if r.get("key") == key), None)
        why = str((old or {}).get("evidence") or "").partition(" · ")[2]
        note = f" · {why}" if why else ""
    else:
        note = f" · {why}" if why.startswith("waits: ") else f" · not written by the engine: {why}"
    store.add_action(site.domain, f"Paste the approved SEO fields for {rec['url']} in the SEO plugin: " + "; ".join(rec["manual"]),
                     "refresh", ctx.owner, link=rec["url"], evidence=f"refresh {rec['id']} published without them" + note,
                     when=ctx.day, key=key)
    return "action"


def grounded_seo_meta(ctx: Ctx, site: Site, rec: dict, wp) -> tuple[str, str]:
    """An approved refresh's SEO title and description without the owner's fact check (v14, C24.G): written only when
    each passes seo_auto.grounding_problem against the published page (its own words: every number, name and claim on
    the page, Tier A's no-new-facts checks) and the length checks, each field still holds what it held when the
    refresh was drafted (never over a hand-set value), through the helper's seo_meta with keep_modified, a backup and a
    live re-check (seo_meta._write), recorded in data/fixes as fix "seo_meta" by "engine". Returns (what was
    written, "") or ("", why not)."""
    from . import seo_auto, seo_meta as SM
    from .fixer import APPLIED, _backup_json, _own_hold, _sibling_hold, own_edits
    kind, pid = rec["result"].get("kind") or "posts", rec["result"]["post_id"]
    busy = _sibling_hold(site, rec["url"], ctx.day, pid) or _own_hold(own_edits(site, ctx.day), rec["url"], pid)
    if busy:                      # one edit per post in EDIT_HOLD_DAYS, sibling engines included: wait
        return "", f"waits: {busy}"
    live = _live_seo(wp, kind, pid)
    if live is None:
        return "", "the SEO fields could not be read"
    content = ""
    try:      # WordPress's own rendered content, read logged in (a bot wall on the public page does not hide it)
        content = wp.rendered(kind, int(pid)) if hasattr(wp, "rendered") else ""
    except Exception:
        content = ""
    if not content:
        try:
            content, _ = rendered(rec["url"], pid)
        except (requests.RequestException, ValueError):
            content = ""
    page = seo_auto._plain(content)
    if not page:
        return "", "the published page's text could not be read to check the fields against"
    cur = rec.get("seo_current") or {}
    heads = [seo_auto._plain(h) for h in re.findall(r"<h[1-3][^>]*>(.*?)</h[1-3]>", content, re.S | re.I)]
    context = f"{cur.get('title') or ''} {heads[0] if heads else ''}"
    values, previous, waits = {}, {}, []
    held, held_why = hold(ctx.day, site.domain)
    history = SM._history(site)
    for field, cur_key, new, cap in (("title", "title", rec.get("seo_title"), SM.TITLE_MAX),
                                     ("description", "meta_description", rec.get("meta_description"), SM.DESC_MAX)):
        if not new or _same(live.get(field), new):
            continue
        fkind = "seo_title" if field == "title" else "seo_description"
        if held and not seo_auto.hold_safe(fkind, str(live.get(field) or ""), site):
            waits.append(f"the {field} waits for the Google update hold ({held_why}); only a missing or cut-off field "
                         "is written during one")
            continue
        if seo_auto.used_today(history, fkind, ctx.day) >= seo_auto.daily_cap(ctx.cfg, fkind):
            waits.append(f"today's {fkind} cap ({seo_auto.daily_cap(ctx.cfg, fkind)}) is used")
            continue
        if not (_same(live.get(field), "") or _same(live.get(field), cur.get(cur_key))):
            return "", f"the {field} was changed by hand since the draft: never written over"
        problem = SM.check(new if field == "title" else None, new if field == "description" else None) or \
            seo_auto.grounding_problem(new, page, context, old=str(cur.get(cur_key) or ""), cap=cap, field=field,
                                       heads=heads, brands=[*site.brand_names, site.name])
        if problem:
            return "", f"{field}: {problem}"
        values[field], previous[field] = SM.clean(new), str(live.get(field) or "")
    if waits:                     # both fields or neither: a half-written refresh would close its paste row early
        return "", "waits: " + "; ".join(waits)
    if not values:
        rec["seo_meta"], rec["manual"] = {"date": str(ctx.day), "by": "owner"}, []
        _event(rec, ctx.day, "seo meta already set", "the SEO plugin already holds the approved values")
        return "already set", ""
    post = {"id": pid, "kind": kind, "modified": (rec.get("result") or {}).get("modified")}
    fx = {"date": str(ctx.day), "url": rec["url"], "fix": "seo_meta", "result": "refused", "detail": "", "by": "engine",
          "how": f"approved refresh {rec['id']}: grounded in the page (no fact check needed: no new facts)",
          "before": previous, "after": values}
    fx["backup"] = _backup_json(site, post, ctx.day, "seo_meta", {"before": previous, "after": values})
    SM._write(ctx, site, wp, post, fx, values)
    if fx["result"] == "refused":
        return "", f"waits: {fx['detail'][:160]}"
    SM._append(site, fx)
    if fx["result"] not in APPLIED:
        return "", f"the helper write was not confirmed ({fx['result']}: {fx['detail'][:120]})"
    rec["seo_meta"] = {"date": str(ctx.day), **values, "previous": previous, "by": "engine (grounded)", "result": fx["result"]}
    rec["manual"] = []
    _event(rec, ctx.day, "seo meta written", f"grounded in the page; {fx['result']}")
    return f"{' and '.join(sorted(values))} ({fx['result']})", ""


SCAN_EVERY_DAYS = 7   # how often the post listing is read only to refresh the content report (see run)


def _scan_stale(domain: str, day) -> bool:
    """True when the last WordPress listing behind data/quality/<domain>.json "content" is missing or SCAN_EVERY_DAYS
    old or more."""
    data = store.read_json(store.data("quality", f"{domain}.json"), {}) or {}
    content = data.get("content") if isinstance(data, dict) and isinstance(data.get("content"), dict) else {}
    try:
        return (day - date.fromisoformat(str(content.get("wordpress_day")))).days >= SCAN_EVERY_DAYS
    except ValueError:
        return True


def run(ctx: Ctx, site: Site, apply: bool = False, draft_new: bool = False, tier_a: bool = False) -> dict:
    """Check every open refresh against the live post, publish the approved ones (paced), run Tier A (`tier_a`, the
    auto_fix kind content_tier_a: edits that add no new facts, aeo/modules/tier_a.py) and, with `draft_new` (every
    morning), draft new ones for flagged pages and pages that lost rankings, up to drafts_per_day a site, each with a
    before/after preview (aeo/modules/previews.py). Every change to a record is saved at once, so a crash later in the
    run never loses a publish. No draft publishes without the owner's fact check, `refresh` in auto_fix included."""
    items = load(site.domain)
    allowed = live_urls(site.domain)
    wp = WordPress(site.domain) if site.wordpress and auth_for(site.domain) else None
    out = {"previewed": 0, "published": 0, "drafted": 0, "waiting": 0, "errors": 0}
    for rec in items:
        if rec.get("status") not in ("drafted", "approved"):
            continue
        go = rec["status"] == "approved"
        try:
            problem = approval_problem(rec, rec.get("approved")) if go else ""
            if problem:              # approved some other way (chat, an old record) without what C3 asks for
                rec.update(status="drafted", blocked=problem)
                _event(rec, ctx.day, "approval blocked", problem)
                _bump(out, "blocked")
                save(site.domain, items)
                continue
            wait = pace(items, ctx.day) if (apply and go and wp is not None) else ""
            if apply and go and wp is not None and not wait:
                from .. import allocation, pagestate     # v25 (C36): budget and slots first; never into such a page
                wait = allocation.gate(site.domain, "content_refresh", ctx.day) or pagestate.blocked(site.domain, rec["url"], ctx.day)
            if apply and go and wp is not None and not wait and (co := coord.active()) is not None:
                d = co.post_recently_edited(site.domain, rec.get("post_id") or rec["url"], today=ctx.day)
                if d.go and rec.get("post_id"):
                    d = co.post_recently_edited(site.domain, rec["url"], today=ctx.day)
                wait = "" if d.go else d.reason
            if wait:
                rec["paced"] = {"date": str(ctx.day), "reason": wait}
                _bump(out, "paced")
                ctx.log(f"[{site.domain}] refresh {rec['id']} waits: {wait}")
            if apply and go and wp is not None and not wait:
                try:
                    res = publish(ctx, site, rec, wp, allowed)
                    if wp.last_write_sent() if hasattr(wp, "last_write_sent") else res.get("status") == "published":
                        allocation.spend(site.domain, "content_refresh", ctx.day, url=rec["url"])
                except NoAccess as exc:
                    res = {"status": "failed", "detail": f"WordPress refused: {exc}"}
                except WriteConflict as exc:
                    # v20 (C29.A): the post changed between the read and the save, or another engine holds the page's
                    # shared lock: nothing was saved; the approved refresh waits for the next run (re-read then)
                    rec["paced"] = {"date": str(ctx.day), "reason": f"not saved: {str(exc)[:160]}"}
                    _bump(out, "paced")
                    save(site.domain, items)
                    ctx.log(f"[{site.domain}] refresh {rec['id']} waits: {str(exc)[:160]}")
                    continue
                rec["result"] = {"date": str(ctx.day), **res}
                rec["status"] = {"live": "published", "saved": "published", "unverified": "published"}.get(res["status"], res["status"])
                rec.pop("paced", None)
                _event(rec, ctx.day, rec["status"], res.get("detail", ""))
                save(site.domain, items)
                ctx.log(f"[{site.domain}] refresh {rec['id']}: {res['status']} {res.get('detail', '')}")
                if res["status"] in ("live", "saved", "unverified") and res.get("saved") is not False:
                    # v13: "published" counts only refreshes seen on the live page; a save the re-check did not see
                    # ("saved") or could not read ("unverified") is counted as saved, never as published
                    evidence.ingest_approval(site.domain, rec, ctx.day)
                    _bump(out, "saved")
                    if res["status"] == "live":
                        out["published"] += 1
                    elif res["status"] == "unverified":
                        _bump(out, "unverified")
                    _log_fix(site, {"date": str(ctx.day), "url": rec["url"], "fix": "refresh",
                                    "result": res["status"],   # live, saved or unverified as found (impact measures all three)
                                    "verified": res["status"] == "live", "http_status": res.get("http_status"),
                                    "detail": f"{rec['id']}: {len(with_evidence(rec)['ops'])} edits", "post_id": res.get("post_id"),
                                    **{k: res[k] for k in ("request_id", "op_id") if res.get(k)}})
                continue
            # an evidence-only follow-up has nothing to check until the owner writes the evidence
            content, _ = rendered(rec["url"], rec.get("post_id")) if with_evidence(rec)["ops"] else ("", "")
            if content:
                preview(rec, content, allowed, ctx.day, "public rendered page")
                out["previewed"] += 1
                if rec["preview"].get("stale"):
                    rec["status"] = "stale"
                    _event(rec, ctx.day, "stale", rec["preview"]["error"])
            if go and wp is None:
                out["waiting"] += 1
        except (requests.RequestException, ValueError, KeyError) as exc:   # one record must not stop the rest
            out["errors"] += 1
            rec.setdefault("preview", {})["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            ctx.log(f"[{site.domain}] refresh {rec.get('id')}: {type(exc).__name__}: {str(exc)[:160]}")
        save(site.domain, items)
    if apply and wp is not None and any(r.get("status") == "published" and r.get("manual") and not r.get("seo_meta")
                                        for r in items):
        try:      # routing reads this: a paste row is the engine's only where an applying run found seo_meta on
            out["helper_seo_meta"] = "seo_meta" in (getattr(wp, "helper_features", None) or (lambda: frozenset()))()
        except (requests.RequestException, NoAccess, ValueError):
            out["helper_seo_meta"] = False
    for rec in items:             # published (now or before): SEO fields still to write, or to paste by hand
        done = seo_meta(ctx, site, rec, wp, apply)
        if done == "written":
            _bump(out, "seo_written")
        if done in ("written", "owner"):
            save(site.domain, items)
    held, why = hold(ctx.day) if draft_new else (False, "")
    if held:
        out["held"] = why
        ctx.log(f"[{site.domain}] refresh drafting held: {why}")
    from . import tier_a as TA
    tier_on = tier_a and TA.enabled(ctx, site)
    ai_start, share = ai_used(ctx), ai_share(ctx)
    # the content checks read every post (public listing) when this run drafts from them. Tier A works from the stored
    # findings and re-reads each post before it writes, so for Tier A alone the listing is read once a week
    # (gearuptofit's listing took 183 s of the 2026-12-09 morning)
    posts: list[dict] | None = None
    tier_scan = tier_on and apply and not TA.held(ctx, site) and _scan_stale(site.domain, ctx.day)
    import time as _time
    timing: dict = {}              # v15 (C25.4): where the step's time went on this site, in seconds
    if site.wordpress and ((draft_new and not held and ctx.drafter.available) or tier_scan):
        t0 = _time.monotonic()
        try:
            from .. import quality
            posts = []
            content = quality.scan_content(site, ctx.day, sink=posts)
            out["content_flagged"] = sum(1 for p in content.get("pages") or [] if quality.refreshable(p))
        except Exception as exc:   # a failed scan leaves the last findings in place; drafting goes on without it
            posts = None
            ctx.log(f"[{site.domain}] content checks failed: {type(exc).__name__}: {str(exc)[:160]}")
        timing["content_scan"] = round(_time.monotonic() - t0, 1)
    budget = drafts_per_day(ctx.cfg) - drafted_today(items, ctx.day)
    will_draft = draft_new and not held and ctx.drafter.available
    deferred: list[dict] = []
    if tier_on:
        # the refresh drafts (Tier B) come first within drafts_per_day: Tier A's owner drafts are written after them,
        # in what is left, and plan with room for what the refresh drafting is expected to take
        reserve = min(max(0, budget), len(draft_order(site, ctx.day, items))) if will_draft else 0
        t0 = _time.monotonic()
        try:
            for k, v in TA.run(ctx, site, apply=apply, posts=posts, reserve=reserve, deferred=deferred).items():
                out[k] = v
        except Exception as exc:   # Tier A never stops the refresh step; its records are saved as they go
            out["tier_a_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            ctx.log(f"[{site.domain}] tier A FAILED: {out['tier_a_error']}")
        timing["tier_a"] = round(_time.monotonic() - t0, 1)
    if timing:
        out["timing"] = timing
        items = load(site.domain)
        budget = drafts_per_day(ctx.cfg) - drafted_today(items, ctx.day)
    if will_draft:   # ctx.drafter.available is a property, not a method
        from ..wp import post_ids
        for cand in draft_order(site, ctx.day, items)[:max(0, budget)]:
            if not ctx.drafter.available:    # budget spent or every provider's limit reached: stop cleanly
                break
            if ai_used(ctx) - ai_start >= share or not ai_time_left():   # this site's share, the run's clock
                out["drafting"] = "site share used" if ai_time_left() else "run time limit"
                break
            try:
                page = requests.get(cand["url"], headers={"User-Agent": BROWSER}, timeout=40)
                ids = post_ids(page.text)
                post_id = ids[0][1] if ids else None
                post_html, modified = rendered(cand["url"], post_id)
            except (requests.RequestException, ValueError, KeyError):
                continue
            if not post_html:
                continue
            spec = draft(ctx, site, cand, post_html, modified, seo_current=seo_of(page.text))
            if not spec:
                continue
            spec["post_id"] = post_id
            rec = add(site.domain, spec, ctx.day, "engine draft")
            items = load(site.domain)
            rec = next(r for r in items if r["id"] == rec["id"])
            pv = preview(rec, post_html, allowed, ctx.day, "public rendered page")
            if pv.get("ok"):
                from . import previews
                rec["preview_file"] = previews.write(rec, page_text(post_html), page_text(pv["result"].raw), ctx.day)
            if spec.get("stale_reason"):     # screening removed a required edit: shown, never applied half
                rec.update(status="stale", stale_reason=spec["stale_reason"])
                _event(rec, ctx.day, "stale", spec["stale_reason"])
            elif not rec["preview"]["ok"]:
                rec["status"] = "failed"
                _event(rec, ctx.day, "failed", "draft failed the checks: " + rec["preview"]["error"])
            save(site.domain, items)
            out["drafted"] += 1
    if deferred:
        try:
            n = TA.write_owner_drafts(ctx, site, deferred)
            if n:
                out["tier_a_owner_drafts"] = n
        except Exception as exc:   # never stops the refresh step
            out["tier_a_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            ctx.log(f"[{site.domain}] tier A owner drafts FAILED: {out['tier_a_error']}")
    if draft_new and not held and getattr(ctx.cfg, "ai_off", False):
        out["drafting"] = "not used (owner decision)"
    if draft_new and getattr(ctx.drafter, "limit_reached", False) is True:
        out["drafting"] = "limit reached"
    try:     # earlier saves the re-check did not see: one more look past page caches (never stops the step)
        again = recheck_saved(site, ctx.day)
        if again["rechecked"]:
            out["rechecked"], out["rechecked_live"] = again["rechecked"], again["live"]
    except requests.RequestException as exc:
        ctx.log(f"[{site.domain}] refresh re-check of earlier saves: {type(exc).__name__}")
    pending = evidence_followups(ctx, site)
    if pending:
        out["evidence_pending"] = pending
    if out["waiting"]:
        store.add_action(site.domain, f"Add the WP_AUTH_{re.sub(r'[^A-Za-z0-9]', '_', site.domain).upper()} secret so approved "
                         "content refreshes can publish (.venv\\Scripts\\python.exe infra\\setup_secrets.py --wordpress)", "refresh", ctx.owner)
    store.log_run("refresh", site.domain, json.dumps(out), ctx.day)
    return out
