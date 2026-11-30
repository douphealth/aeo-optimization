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

Each op has `required`. Required ops all apply or nothing is saved; an optional op that cannot be applied
safely is skipped and reported. New html may use only p, h2-h4, ul, ol, li, strong, em, a, table parts and br,
with href as the only attribute and links only to the site's own live URLs. Nothing that holds an image, an
affiliate link, a shortcode or a plugin block is ever replaced or removed; every image and affiliate link of
the post must still be there afterwards, and every other link unless an op allows dropping it.

Lifecycle (data/refresh/<domain>.json): drafted → approved (owner: chat, dashboard or CLI) → published
(backup in backups/<domain>/, live re-check) → measured by impact.py as fix:refresh. Engine drafts need
approval unless `refresh` is in the site's auto_fix. A refresh whose anchors no longer match is "stale".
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

from .. import store
from ..config import Site, norm_url
from ..http import BROWSER, fetch_as
from ..page import AFFILIATE_HOST, AFFILIATE_PATH, parse
from ..wp import NoAccess, WordPress, auth_for
from . import Ctx
from .fixer import BLOCK, OPAQUE, SHORTCODE, mask

OPS = ("replace_paragraph", "insert_after_paragraph", "insert_before_heading", "insert_after_heading", "replace_heading",
       "remove_section", "remove_paragraph", "remove_jsonld")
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
MAX_DRAFTS_PER_SITE = 2
COOLDOWN_DAYS = 60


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


def visible(raw: str, start: int = 0, end: int | None = None, masked: str | None = None) -> tuple[str, list[int]]:
    """Normalized visible text of raw[start:end] and, per character, its position in raw.
    Comments, scripts, styles and attribute values are skipped; block-level tags count as a space."""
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
    if kind not in ("remove_section", "remove_paragraph", "remove_jsonld"):
        problems = check_html(new_html, allowed_links)
        if problems:
            raise RefreshError("; ".join(problems[:4]))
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


CONTENT_KEYS = ("ops", "why", "target_queries", "seo_title", "meta_description", "sources", "post_id", "based_on_modified", "seo_current")


def add(domain: str, spec: dict, day: date, source: str, approved: dict | None = None) -> dict:
    """Queue a refresh. A newer refresh for a page that already has an open one replaces its content; the old
    approval and check go with the old content (new content always needs its own approval)."""
    items = load(domain)
    for r in items:
        if norm_url(r["url"]) == norm_url(spec["url"]) and r.get("status") in ("drafted", "approved", "stale", "failed"):
            changed = any(k in spec and r.get(k) != spec[k] for k in ("ops", "seo_title", "meta_description"))
            r.update({k: spec[k] for k in CONTENT_KEYS if k in spec})
            r["source"] = source
            if approved:
                r.update(status="approved", approved=approved)
            elif changed:
                r.update(status="drafted", approved=None)
            if changed:
                r.pop("preview", None)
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
           "approved": approved, "history": []}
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


def decide(rid: str, decision: str, day: date, by: str = "owner", via: str = "cli", note: str = "") -> str:
    hit = find(rid)
    if not hit:
        return f"no single refresh {rid} (missing, or the id exists on several sites: use <domain>:<id>)"
    domain, items, rec = hit
    if decision == "approve":
        if rec["status"] not in ("drafted", "stale", "failed"):
            return f"{rid} is {rec['status']}"
        rec.update(status="approved", approved={"by": by, "on": str(day), "via": via, "note": note})
    elif decision == "reject":
        if rec["status"] == "published":
            return f"{rid} is already published (restore from its backup to undo)"
        rec["status"] = "rejected"
    else:
        return f"unknown decision {decision!r}"
    _event(rec, day, {"approve": "approved", "reject": "rejected"}[decision], f"{by} via {via}" + (f": {note}" if note else ""))
    save(domain, items)
    return f"{rid} {rec['status']}"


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
        res = apply_refresh(raw, rec, allowed)
        rec["preview"] = {"date": str(day), "ok": True, "against": source, "applied": len(res.applied), "skipped": res.skipped,
                          "words_before": res.words_before, "words_after": res.words_after,
                          "added_headings": res.added_headings[:20], "removed_headings": res.removed_headings[:20]}
        return {"ok": True, "result": res}
    except Stale as exc:
        rec["preview"] = {"date": str(day), "ok": False, "against": source, "stale": True, "error": str(exc)}
    except RefreshError as exc:
        rec["preview"] = {"date": str(day), "ok": False, "against": source, "error": str(exc)}
    return {"ok": False}


def _snippets(rec: dict, applied: list[int]) -> tuple[list[str], list[str]]:
    """Text that must appear on the live page after publishing (the first words of every applied insert or
    replacement) and text that must be gone (removed headings)."""
    ops = rec.get("ops") or []
    show = []
    for i in applied:
        html_ = (ops[i] or {}).get("html", "")
        words = norm_text(re.sub(r"<[^>]+>", " ", html_)).split()
        if words:
            show.append(" ".join(words[:8]))
    return show, []


def already_in(raw: str, rec: dict) -> bool:
    """True when every insert and replacement of the refresh is already in the post (it was published before but
    its status was not saved): publishing again would duplicate content."""
    text = visible(raw)[0]
    show, _ = _snippets(rec, list(range(len(rec.get("ops") or []))))
    adds = [o for o in rec.get("ops") or [] if (o or {}).get("html") and o.get("op") not in ("replace_heading",)]
    return bool(adds) and all(s in text for s in show if len(s.split()) >= 5)


def publish(ctx: Ctx, site: Site, rec: dict, wp: WordPress, allowed: set[str]) -> dict:
    post = wp.get("posts", rec["post_id"]) if rec.get("post_id") else None
    if post is None and rec.get("post_id"):
        post = wp.get("pages", rec["post_id"])
    if post is None or norm_url(post["link"]) != norm_url(rec["url"]):
        post = wp.find(rec["url"])
    if not post:
        return {"status": "failed", "detail": "no published post at this URL"}
    if already_in(post["raw"], rec):
        return {"status": "live", "post_id": post["id"], "detail": "already in the post (published before); nothing saved"}
    pv = preview(rec, post["raw"], allowed, ctx.day, "raw post")
    if not pv["ok"]:
        return {"status": "stale" if rec["preview"].get("stale") else "failed", "detail": rec["preview"]["error"]}
    backup = store.path("backups", site.domain, f"{post['id']}-{ctx.day}-refresh.html")
    if not backup.exists():
        store.write_text(backup, post["raw"])
    wp.save(post["kind"], post["id"], pv["result"].raw)
    rec["result"] = {"date": str(ctx.day), "status": "saved", "post_id": post["id"]}   # recorded before the re-check
    time.sleep(3)
    live = fetch_as(rec["url"], "Googlebot")
    text = visible(live.text)[0] if live.status == 200 else ""
    show, _ = _snippets(rec, pv["result"].applied)
    gone = [norm_text(h) for h in pv["result"].removed_headings if h]
    missing = [s for s in show if s not in text]
    ok = live.status == 200 and not missing and not any(h in text for h in gone)
    return {"status": "live" if ok else "saved", "post_id": post["id"], "backup": str(backup.relative_to(store.path())).replace("\\", "/"),
            "detail": "every edit confirmed on the live page" if ok
            else f"saved; live page {live.status}, {len(missing)} of {len(show)} edits not visible yet (cache?)"}


def candidates(site: Site, day: date, items: list[dict]) -> list[dict]:
    """Pages whose average position worsened by 3+ with real impressions (page totals, current vs prior)."""
    import csv
    f = store.data("search", site.domain)
    if not (f / "gsc_pages_prior.csv").exists():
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
    busy = {norm_url(r["url"]) for r in items if r.get("status") in ("drafted", "approved")
            or (r.get("status") == "published" and str((r.get("result") or {}).get("date", "")) >= str(day - timedelta(days=COOLDOWN_DAYS)))}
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


SPEC_SCHEMA = {
    "type": "object",
    "properties": {
        "why": {"type": "string"}, "target_queries": {"type": "array", "items": {"type": "string"}},
        "seo_title": {"type": "string"}, "meta_description": {"type": "string"},
        "ops": {"type": "array", "items": {"type": "object", "properties": {
            "op": {"type": "string", "enum": list(OPS)}, "match": {"type": "string"}, "html": {"type": "string"},
            "required": {"type": "boolean"}, "allow_drop": {"type": "array", "items": {"type": "string"}}},
            "required": ["op", "match", "html", "required", "allow_drop"], "additionalProperties": False}},
    },
    "required": ["why", "target_queries", "seo_title", "meta_description", "ops"], "additionalProperties": False,
}


def draft(ctx: Ctx, site: Site, cand: dict, content: str, modified: str) -> dict | None:
    """Claude drafts a refresh from the page's own text and its Search Console queries. Needs approval."""
    import csv
    f = store.data("search", site.domain)
    q = lambda n: sorted(([r for r in csv.DictReader((f / n).open(encoding="utf-8")) if norm_url(r["page"].split("#")[0]) == norm_url(cand["url"])]
                          if (f / n).exists() else []), key=lambda r: -float(r["impressions"] or 0))[:25]
    t = re.sub(r"<(h[2-4])[^>]*>", "\n\n## ", content)
    t = re.sub(r"</(p|li|h[2-4]|tr|div|section|blockquote)>|<br\s*/?>", "\n\n", t, flags=re.I)
    t = re.sub(r"</t[dh]>", " | ", t, flags=re.I)
    t = H.unescape(re.sub(r"<[^>]+>", "", t))
    text = re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", t)).strip()[:18000]
    links = "\n".join(sorted(live_urls(site.domain)))[:6000]
    spec = ctx.drafter.json(
        "You refresh existing articles on a content website so they win back rankings. You make exact, minimal-risk edits "
        "described as ops (see the schema). Rules: `match` is copied exactly from the page text below (6-14 words of one "
        "paragraph, or a heading's full text) and occurs once; html uses only p, h2, h3, h4, ul, ol, li, strong, em, a, table, "
        "thead, tbody, tr, th, td, br, no attributes except href; links only to the site URLs listed; never touch paragraphs "
        "with images, product boxes or affiliate links; answer the main query directly in the first 40-60 words; add the "
        "specifics the queries ask for that the page lacks; state only well-established facts and give ranges; no invented "
        "experience, no dates, no filler; remove duplicated or boilerplate sections. Return 3-8 ops.",
        f"Page: {cand['url']}\nGoogle: {cand['impressions_prior']:.0f} impressions at position {cand['position_prior']:.1f} the 28 days "
        f"before, now {cand['impressions']:.0f} at {cand['position']:.1f}.\nQueries now: "
        + "; ".join(f"{r['query']} (pos {r['position']}, {r['impressions']} impr)" for r in q("gsc_queries.csv"))
        + "\nQueries before: " + "; ".join(f"{r['query']} (pos {r['position']}, {r['impressions']} impr)" for r in q("gsc_queries_prior.csv"))
        + f"\n\nSite URLs you may link to:\n{links}\n\nPage text (## marks headings):\n{text}",
        SPEC_SCHEMA, max_tokens=16000)
    if not spec:
        return None
    return {**spec, "url": cand["url"], "post_id": None, "based_on_modified": modified,
            "why": f"Position {cand['position_prior']:.1f} → {cand['position']:.1f} on {cand['impressions_prior']:.0f} → "
                   f"{cand['impressions']:.0f} impressions (Search Console page totals). " + spec.get("why", "")}


def _log_fix(site: Site, row: dict) -> None:
    history = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
    store.write_json(store.data("fixes", f"{site.domain}.json"), history + [row])


def run(ctx: Ctx, site: Site, apply: bool = False, draft_new: bool = False) -> dict:
    """Check every open refresh against the live post, publish the approved ones (or engine drafts when
    `refresh` is in auto_fix), and on Mondays draft new ones for pages that lost rankings. Every change to a
    record is saved at once, so a crash later in the run never loses a publish."""
    items = load(site.domain)
    allowed = live_urls(site.domain)
    auto = "refresh" in (ctx.cfg.fixes_for(site) or [])
    wp = WordPress(site.domain) if site.wordpress and auth_for(site.domain) else None
    out = {"previewed": 0, "published": 0, "drafted": 0, "waiting": 0, "errors": 0}
    for rec in items:
        if rec.get("status") not in ("drafted", "approved"):
            continue
        go = rec["status"] == "approved" or (auto and rec.get("source") == "engine draft")
        try:
            if apply and go and wp is not None:
                try:
                    res = publish(ctx, site, rec, wp, allowed)
                except NoAccess as exc:
                    res = {"status": "failed", "detail": f"WordPress refused: {exc}"}
                rec["result"] = {"date": str(ctx.day), **res}
                rec["status"] = {"live": "published", "saved": "published"}.get(res["status"], res["status"])
                _event(rec, ctx.day, rec["status"], res.get("detail", ""))
                save(site.domain, items)
                ctx.log(f"[{site.domain}] refresh {rec['id']}: {res['status']} {res.get('detail', '')}")
                if res["status"] in ("live", "saved"):
                    out["published"] += 1
                    _log_fix(site, {"date": str(ctx.day), "url": rec["url"], "fix": "refresh", "result": res["status"],
                                    "detail": f"{rec['id']}: {len(rec.get('ops', []))} edits", "post_id": res.get("post_id")})
                continue
            content, _ = rendered(rec["url"], rec.get("post_id"))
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
    if draft_new and ctx.drafter.available:   # a property, not a method
        from ..wp import post_ids
        for cand in candidates(site, ctx.day, items)[:MAX_DRAFTS_PER_SITE]:
            try:
                page = requests.get(cand["url"], headers={"User-Agent": BROWSER}, timeout=40)
                ids = post_ids(page.text)
                post_id = ids[0][1] if ids else None
                post_html, modified = rendered(cand["url"], post_id)
            except (requests.RequestException, ValueError, KeyError):
                continue
            if not post_html:
                continue
            spec = draft(ctx, site, cand, post_html, modified)
            if not spec:
                continue
            spec["post_id"] = post_id
            rec = add(site.domain, spec, ctx.day, "engine draft")
            items = load(site.domain)
            rec = next(r for r in items if r["id"] == rec["id"])
            preview(rec, post_html, allowed, ctx.day, "public rendered page")
            if not rec["preview"]["ok"]:
                rec["status"] = "failed"
                _event(rec, ctx.day, "failed", "draft failed the checks: " + rec["preview"]["error"])
            save(site.domain, items)
            out["drafted"] += 1
    if out["waiting"]:
        store.add_action(site.domain, f"Add the WP_AUTH_{re.sub(r'[^A-Za-z0-9]', '_', site.domain).upper()} secret so approved "
                         "content refreshes can publish (.venv\\Scripts\\python.exe infra\\setup_secrets.py --wordpress)", "refresh", ctx.owner)
    store.log_run("refresh", site.domain, json.dumps(out), ctx.day)
    return out
