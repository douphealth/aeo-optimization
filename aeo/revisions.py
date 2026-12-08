"""What a WordPress revision DID to a post's text: the owner-edit rule of pruning and merging (aeo/modules/prune.py
owner_edit, consolidate.py) counts a revision as the owner's when it changed the words a reader sees.

A post's text is read per revision (REST `/<kind>/<id>/revisions/<rid>`, context edit: needs the site's WP_AUTH login)
and cut into words. Words are compared in order (difflib, word level). Every visible word counts, wherever it stands:
paragraphs, headings, lists, tables, quotes, callouts, <details> answers, "Notes" sections, roundup items. Who wrote
a word cannot be told from where it stands, so the fixer's no-link zones (aeo/modules/fixer.py) are not used here.
Only these change no words and never count:
  - markup only (classes, block comments, attributes, wrappers): the words stay the same;
  - links only: a link put around words that were already there, or taken off them;
  - product boxes (fixer.BOX_MARK: data-asin, aawp, lasso, product-box ...), shortcodes, and a short call-to-action
    paragraph that is mostly affiliate-link text ("Check the price on Amazon"): their words are not the article's;
  - a written date changed ("Updated December 2025" to "January 2026"): a date is one token;
  - whitespace and entity spelling (&#8217; or a typographic apostrophe).
Numbers, prices, ratings and model codes are words, and a changed number counts NUMBER_WEIGHT (3) words: a fact
rewrite (prices, durations, counts) is the maintenance that shows the owner keeps a page alive, so 9 changed numbers
are an edit on their own. Chinese, Japanese and Korean text counts one token per character (no spaces there).
PROSE_MIN_WORDS is the line between a touch and an edit: an average English sentence runs 15 to 20 words, so 25
changed words is more than one sentence rewritten or added, while a typo, a changed price or a one-line disclosure stays
under it (measured on the engine's own fixtures: link insertion 0, box insertion 0, a date refresh 0, a one-sentence
edit 9 to 18, a rewritten paragraph 40+). The changes of every revision no engine save explains are added up, so many
small edits by the owner still count once they reach the line.

Fail closed (aeo/modules/prune.py judge): revisions that cannot be listed, a post that keeps none, more revisions in the
window than one read may check, a revision whose text cannot be read, an oldest kept revision inside the window (older
ones trimmed), and a modified date with no revision at its time whose current text differs from the newest revision,
all count as an owner edit.
"""
from __future__ import annotations

import difflib
import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

PROSE_MIN_WORDS = 25          # changed words of visible text that make the unexplained revisions an owner edit
REVISIONS_PER_PAGE = 100      # one listing read (WordPress's maximum per page)
MAX_TEXT_READS = 30           # revision texts read for one post; more in the window: not all checked (an owner edit)
CTA_LINK_SHARE = 0.5          # a short paragraph whose words are mostly affiliate-link text is a call to action ...
CTA_MAX_WORDS = 12            # ... "short": at most this many words (a button line, not a paragraph of prose)
SAME_TIME_S = 60              # a revision this close to the modified time is the save that set it
NUMBER_WEIGHT = 3             # a changed number (price, duration, count) counts as this many words: a fact rewrite is
                              # the owner's maintenance, so 9 changed numbers cross PROSE_MIN_WORDS on their own

ENTITY = re.compile(r"&(?:#\d+|#x[0-9a-f]+|[a-z][a-z0-9]*);", re.I)
WORD = re.compile(r"[^\W_](?:[\w'’.,-]*[^\W_])?", re.U)
# Chinese, Japanese and Korean put no spaces between words: each character is one token
CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿가-힯]")
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
# a written date: a month with a year ("December 2025", "Dec 5, 2025"), day month year, an ISO or a slashed date. A
# month name alone ("may", "march") is an ordinary word.
DATE = re.compile(rf"\b(?:{_MONTH}\.?\s+(?:\d{{1,2}}(?:st|nd|rd|th)?,?\s+)?\d{{4}}|\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}\.?,?\s+\d{{4}}|"
                  r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4})\b", re.I)
ANCHOR = re.compile(r"<a\b([^>]*)>(.*?)</a\s*>", re.S | re.I)
PARA = re.compile(r"<p\b[^>]*>(.*?)</p\s*>", re.S | re.I)
START = re.compile(r"<([a-z][a-z0-9-]*)\b[^>]*?(/?)>", re.I)
VOID = frozenset("area base br col embed hr img input link meta source track wbr".split())


@dataclass
class Rev:
    id: int
    at: datetime
    text: str | None = None          # the revision's HTML, once read
    read: bool = False


@dataclass
class Verdict:
    """`owner`: why the post counts as edited by someone no engine save explains ('' when not); `explained`: the
    engine saves that explain revisions; `quiet`: in-window revisions with no counted change (markup, links, boxes,
    dates, or under the line); `words`: words changed by the unexplained revisions (None when one could not be
    measured)."""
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


# ---------------- words ----------------

def _token(w: str) -> str:
    """One word as compared: lower case, one apostrophe, outer punctuation off; numbers stay as written."""
    return re.sub(r"['’]+", "'", w.lower()).strip(".,'-")


def _not_article(raw: str, masked: str) -> bytearray:
    """1 over the characters whose words are not the article's: product boxes (an element whose start tag carries
    fixer.BOX_MARK, to its end) and short call-to-action paragraphs that are mostly affiliate-link text."""
    from .modules.fixer import AFFILIATE_BOX, BOX_MARK, TAG, _element_end
    out = bytearray(len(raw))
    for m in START.finditer(masked):
        tag = m.group(1).lower()
        if m.group(2) or tag in VOID or not BOX_MARK.search(raw[m.start():m.end()]):
            continue
        end = _element_end(masked, tag, m.start())
        out[m.start():end] = bytes([1]) * (end - m.start())
    for p in PARA.finditer(masked):
        text = html.unescape(TAG.sub(" ", masked[p.start(1):p.end(1)]))
        n = len(WORD.findall(text))
        if not n or n > CTA_MAX_WORDS:
            continue
        linked = sum(len(WORD.findall(html.unescape(TAG.sub(" ", a.group(2)))))
                     for a in ANCHOR.finditer(raw, *p.span(1)) if AFFILIATE_BOX.search(a.group(1)) or AFFILIATE_BOX.search(a.group(2)))
        if linked >= CTA_LINK_SHARE * n:
            out[p.start():p.end()] = bytes([1]) * (p.end() - p.start())
    return out


def _weight(tok: str) -> int:
    """What a changed token counts: NUMBER_WEIGHT for a number (any token with a digit; a written date is "#date"),
    else 1."""
    return NUMBER_WEIGHT if any(c.isdigit() for c in tok) else 1


def words(raw: str) -> tuple[list[str], list[bool]]:
    """(the visible words in order as tokens, whether each counts: not in a product box or call-to-action line)."""
    from .modules.fixer import SHORTCODE, TAG, mask
    # entities as the characters they spell (an apostrophe written &#8217; or typed is the same word); the ones
    # that spell markup characters stay, so no tag appears that was not there
    raw = ENTITY.sub(lambda e: e.group(0) if html.unescape(e.group(0)) in '<>&"' else html.unescape(e.group(0)), raw or "")
    masked = mask(raw)
    skip = _not_article(raw, masked)
    blank = lambda x: " " * len(x.group(0))
    visible = ENTITY.sub(blank, TAG.sub(blank, SHORTCODE.sub(blank, masked)))
    toks, counts = [], []
    spans = sorted([(d.start(), d.end(), "#date") for d in DATE.finditer(visible)]
                   + [(w.start(), w.end(), None) for w in WORD.finditer(DATE.sub(blank, visible))])
    for s, e, fixed in spans:
        if fixed:
            pieces = [(s, fixed)]
        else:   # CJK characters one by one, the rest as words
            pieces, word = [], visible[s:e]
            for m in re.finditer(rf"{CJK.pattern}|(?:(?!{CJK.pattern}).)+", word, re.S):
                pieces += [(s + m.start(), m.group(0))] if CJK.match(m.group(0)) else \
                          [(s + m.start() + w.start(), _token(w.group(0))) for w in WORD.finditer(m.group(0))]
        for at, tok in pieces:
            if tok:
                toks.append(tok)
                counts.append(not skip[at])
    return toks, counts


def prose_change(old: str, new: str) -> int:
    """Visible words changed between two versions of a post's HTML: inserted plus deleted words, a replaced run
    counting its longer side; a number counts NUMBER_WEIGHT words; words in product boxes and call-to-action lines
    never count."""
    a, ca = words(old)
    b, cb = words(new)
    n = 0
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        da = sum(_weight(t) for t, c in zip(a[i1:i2], ca[i1:i2]) if c)
        db = sum(_weight(t) for t, c in zip(b[j1:j2], cb[j1:j2]) if c)
        n += max(da, db) if op == "replace" else da + db
    return n


# ---------------- WordPress ----------------

def listing(wp, kind: str, pid: int) -> list[Rev] | None:
    """The post's revisions, oldest first (by time, then id), without their text; None when they cannot be read."""
    try:
        resp = wp.session.get(f"{wp.base}/{kind}/{pid}/revisions", params={"context": "edit", "per_page": REVISIONS_PER_PAGE,
                                                                           "_fields": "id,date_gmt"}, timeout=40)
        body = resp.json() if resp.status_code == 200 else None
        if not isinstance(body, list):
            return None
        revs = [Rev(int(r.get("id") or 0), _utc(r.get("date_gmt"))) for r in body if isinstance(r, dict)]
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


def _raw(wp, url: str) -> str | None:
    """content.raw of a post or revision (context edit), None when not readable."""
    try:
        resp = wp.session.get(url, params={"context": "edit", "_fields": "id,content"}, timeout=40)
        body = resp.json() if resp.status_code == 200 else None
        c = body.get("content") if isinstance(body, dict) else None
        return c.get("raw") if isinstance(c, dict) and isinstance(c.get("raw"), str) else None
    except Exception:
        return None


def same_as_newest(wp, kind: str, pid: int, rev: Rev) -> bool:
    """Whether the post's current text (content.raw) is the newest revision's, character for character: a later save
    that left no revision then changed no text. False when either cannot be read."""
    now = _raw(wp, f"{wp.base}/{kind}/{pid}")
    if now is None:
        return False
    then = _raw(wp, f"{wp.base}/{kind}/{pid}/revisions/{rev.id}")
    return then is not None and now.strip() == then.strip()
