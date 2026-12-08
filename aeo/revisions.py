"""What a WordPress revision DID to a post's prose: the owner-edit rule of pruning and merging (aeo/modules/prune.py
owner_edit, consolidate.py) counts a revision as the owner's only when it rewrote running text.

A post's text is read per revision (REST `/<kind>/<id>/revisions/<rid>`, context edit: needs the site's WP_AUTH login)
and cut into words. Words are compared in order (difflib, word level), and a changed word counts only when it stands
in running text: a paragraph, list item or heading outside a product or affiliate box, a callout, a table, a figure,
a quote or a reference list (the fixer's own prose rules, aeo/modules/fixer.py), and not a call-to-action paragraph
that is mostly an affiliate link. So these change no prose and never count:
  - markup only (classes, block comments, attributes, wrappers): the words stay the same;
  - links only: a link put around words that were already there, or taken off them;
  - shortcodes, product boxes, affiliate boxes and call-to-action lines added or removed: their words are not prose;
  - dates and numbers only ("Updated December 2026", a price, a year in a heading): every number is one token and
    month names another, so a changed date is no change;
  - whitespace and entity spelling (&#8217; or a typographic apostrophe).
PROSE_MIN_WORDS is the line between a touch and an edit: an average English sentence runs 15 to 20 words, so 25
changed words is more than one sentence rewritten or added, while a typo, a changed price or year, a renamed product or
a one-line disclosure stays under it (measured on the engine's own fixtures: link insertion 0, box insertion 0, a
date refresh 0, a one-sentence edit 9 to 18, a rewritten paragraph 40+). The changes of every revision no engine save
explains are added up, so many small edits by the owner still count once they reach the line.

Fail closed: revisions that cannot be listed, a post that keeps none, more revisions in the window than one read may
check, a revision whose text cannot be read, or one whose predecessor is not kept, count as an owner edit; a post whose
text has no paragraph, list item or heading at all counts every changed word.
"""
from __future__ import annotations

import difflib
import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

PROSE_MIN_WORDS = 25          # changed words of running text that make the unexplained revisions an owner edit
REVISIONS_PER_PAGE = 100      # one listing read (WordPress's maximum per page)
MAX_TEXT_READS = 30           # revision texts read for one post; more in the window: not all checked (an owner edit)
CTA_LINK_SHARE = 0.5          # a paragraph whose words are mostly affiliate-link text is a call to action, not prose

ELEMENT = re.compile(r"<(p|li|h[1-6])\b([^>]*)>(.*?)</\1\s*>", re.S | re.I)
ENTITY = re.compile(r"&(?:#\d+|#x[0-9a-f]+|[a-z][a-z0-9]*);", re.I)
WORD = re.compile(r"[^\W_](?:[\w'’.,-]*[^\W_])?", re.U)
NUMBER = re.compile(r"^[\d.,'’%-]+$|^\d+(?:st|nd|rd|th|s|k|m)?$", re.I)
MONTHS = frozenset("january february march april may june july august september october november december "
                   "jan feb mar apr jun jul aug sep sept oct nov dec".split())
ANCHOR = re.compile(r"<a\b([^>]*)>(.*?)</a\s*>", re.S | re.I)


@dataclass
class Rev:
    id: int
    at: datetime
    author: str = ""
    text: str | None = None          # the revision's HTML, once read
    read: bool = False


@dataclass
class Verdict:
    """`owner`: why the post counts as edited by someone no engine save explains ('' when not); `explained`: the
    engine saves that explain revisions; `quiet`: in-window revisions with no prose change (markup, links, boxes,
    dates); `words`: prose words changed by the unexplained revisions (None when one could not be measured)."""
    owner: str = ""
    explained: list[str] = field(default_factory=list)
    quiet: int = 0
    words: int | None = 0
    revisions: int = 0


def _utc(v) -> datetime | None:
    s = str(v or "")
    if s[10:11] != "T":
        return None
    try:
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.astimezone(timezone.utc) if t.tzinfo else t.replace(tzinfo=timezone.utc)


# ---------------- prose ----------------

def _token(w: str) -> str:
    """One word as compared: lower case, one apostrophe; any word with a digit is "#" (a number, price, year or model
    code) and a month name "#m", so a changed date or price is no change."""
    w = re.sub(r"['’]+", "'", w.lower()).strip(".,'-")
    if not w:
        return ""
    if any(c.isdigit() for c in w):
        return "#"
    return "#m" if w in MONTHS else w


def _cta(raw: str, inner: tuple[int, int], base_words: int) -> bool:
    """A paragraph that is mostly the text of affiliate links ("Check price on Amazon"): a call to action."""
    from .modules.fixer import AFFILIATE_BOX, TAG
    if not base_words:
        return False
    linked = 0
    for a in ANCHOR.finditer(raw, *inner):
        if AFFILIATE_BOX.search(a.group(1)) or AFFILIATE_BOX.search(a.group(2)):
            linked += len(WORD.findall(html.unescape(TAG.sub(" ", a.group(2)))))
    return linked >= CTA_LINK_SHARE * base_words


def _running(raw: str, masked: str, m: re.Match) -> bool:
    """Running text of the article: the fixer's prose rules (aeo/modules/fixer.py _prose) for a paragraph, list item or
    heading, except that an inline affiliate link does not take a paragraph out of the prose (a link added to a
    sentence is a link-only change); a call-to-action paragraph does."""
    from .modules.fixer import (AFFILIATE_BOX, BOX_MARK, CALLOUT_CLASS, CALLOUT_STYLE, NOT_PROSE, REFERENCE_CLASS,
                                REFERENCE_HEADING, REFERENCE_TEXT, TAG, _element_end, _open_containers)
    attrs = raw[m.start(2):m.end(2)]
    if REFERENCE_CLASS.search(attrs) or "aeo-merged" in attrs:
        return False
    text = html.unescape(TAG.sub(" ", masked[m.start(3):m.end(3)]))
    if REFERENCE_TEXT.match(text) or _cta(raw, m.span(3), len(WORD.findall(text))):
        return False
    heads = list(re.finditer(r"<h[1-6]\b[^>]*>(.*?)</h[1-6]\s*>", masked[:m.start()], re.S | re.I))
    if heads and REFERENCE_HEADING.match(html.unescape(TAG.sub(" ", heads[-1].group(1)))):
        return False
    stack = _open_containers(masked, m.start())
    if any(tag in NOT_PROSE for tag, _ in stack):
        return False
    for tag, at in stack:
        opening = raw[at:masked.index(">", at) + 1]
        if BOX_MARK.search(opening):
            return False
        if (CALLOUT_CLASS.search(opening) or CALLOUT_STYLE.search(opening)) and _element_end(masked, tag, at) - at < 0.5 * len(raw):
            return False
    if stack:
        tag, at = stack[-1]
        stop = _element_end(masked, tag, at)
        if stop - at < 0.5 * len(raw) and AFFILIATE_BOX.search(raw[at:stop]):
            return False
    return True


def words(raw: str) -> tuple[list[str], list[bool], bool]:
    """(the visible words in order as tokens, whether each stands in running text, whether the text has any
    paragraph, list item or heading at all)."""
    from .modules.fixer import SHORTCODE, TAG, mask
    # entities as the characters they spell (an apostrophe written &#8217; or typed is the same word); the ones
    # that spell markup characters stay, so no tag appears that was not there
    raw = ENTITY.sub(lambda e: e.group(0) if html.unescape(e.group(0)) in '<>&"' else html.unescape(e.group(0)), raw or "")
    masked = mask(raw)
    zone = bytearray(len(raw))
    any_element = False
    for m in ELEMENT.finditer(masked):
        any_element = True
        if _running(raw, masked, m):
            s, e = m.span(3)
            zone[s:e] = bytes([1]) * (e - s)
    blank = lambda x: " " * len(x.group(0))
    visible = ENTITY.sub(blank, TAG.sub(blank, SHORTCODE.sub(blank, masked)))
    toks, prose = [], []
    for w in WORD.finditer(visible):
        tok = _token(w.group(0))
        if tok:
            toks.append(tok)
            prose.append(bool(zone[w.start()]))
    return toks, prose, any_element


def prose_change(old: str, new: str) -> int:
    """Words of running text changed between two versions of a post's HTML: inserted plus deleted words, a replaced
    run counting its longer side. Every changed word counts when neither version has a paragraph, list item or
    heading (nothing tells prose from the rest)."""
    a, pa, ea = words(old)
    b, pb, eb = words(new)
    every = not ea and not eb
    n = 0
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        da = (i2 - i1) if every else sum(pa[i1:i2])
        db = (j2 - j1) if every else sum(pb[j1:j2])
        n += max(da, db) if op == "replace" else da + db
    return n


# ---------------- WordPress ----------------

def listing(wp, kind: str, pid: int) -> list[Rev] | None:
    """The post's revisions, oldest first (by time, then id), without their text; None when they cannot be read."""
    try:
        resp = wp.session.get(f"{wp.base}/{kind}/{pid}/revisions", params={"context": "edit", "per_page": REVISIONS_PER_PAGE,
                                                                           "_fields": "id,date_gmt,author"}, timeout=40)
        body = resp.json() if resp.status_code == 200 else None
        if not isinstance(body, list):
            return None
        revs = [Rev(int(r.get("id") or 0), _utc(r.get("date_gmt")), str(r.get("author") or "")) for r in body if isinstance(r, dict)]
    except Exception:
        return None
    if any(r.at is None for r in revs):
        return None
    return sorted(revs, key=lambda r: (r.at, r.id))


def read_text(wp, kind: str, pid: int, rev: Rev) -> str | None:
    """The revision's HTML (rendered, so shortcodes show as the boxes they draw; raw when not rendered), None when
    it cannot be read."""
    if rev.read:
        return rev.text
    rev.read = True
    try:
        resp = wp.session.get(f"{wp.base}/{kind}/{pid}/revisions/{rev.id}", params={"context": "edit", "_fields": "id,date_gmt,content"},
                              timeout=40)
        body = resp.json() if resp.status_code == 200 else None
        c = body.get("content") if isinstance(body, dict) else None
        if isinstance(c, dict):
            rev.text = c.get("rendered") if isinstance(c.get("rendered"), str) else c.get("raw") if isinstance(c.get("raw"), str) else None
        elif isinstance(c, str):
            rev.text = c
    except Exception:
        rev.text = None
    return rev.text
