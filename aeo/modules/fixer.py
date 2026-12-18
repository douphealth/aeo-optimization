"""The autonomous fixer: applies AEO fixes to WordPress posts, opt-in per site.

Fixes (enable by name under `auto_fix` in sites.yaml, globally or per site; the default is
internal_links and affiliate_rel):
  internal_links  one contextual link to a page that needs it (not indexed, page-1 push, orphan; see
               links.py) from an indexed page on the same topic, on a phrase that already sits in one of
               the source's paragraphs. No new copy; at most 3 engine links per post, 10 per site per run,
               one per source per run, and two per target in total.
  affiliate_rel  affiliate links (aeo.page.is_affiliate: click-tracking endpoints such as the Amazon store, amzn.to,
               sjv.io or shareasale.com/r.cfm, or this site's own /go/-style paths; never a network's company site)
               whose rel has neither sponsored nor nofollow get "sponsored" added, keeping
               the rel words already there; never in a plugin's Gutenberg block. Google's link spam policy asks for
               rel="sponsored" or nofollow on affiliate links
               (https://developers.google.com/search/docs/essentials/spam-policies#link-spam).
  faq_schema   (opt-in) pages that show 2+ question/answer pairs but carry no FAQPage markup get FAQPage
               JSON-LD built only from their own visible Q&A (no new content). No Google rich result since
               2026-05-07 (https://developers.google.com/search/updates); markup kept for other engines.
  answer_box   (opt-in) pages whose first 70 words do not answer their question get a 40-70 word
               "Quick answer" paragraph at the top, drafted by Claude from the page's own text.
               Every number in it must appear in the page (otherwise it is not applied).
  meta_trim    (opt-in) a hand-set meta description over 160 characters (the SEO plugin's field holds exactly the
               text the page serves, so it is not template output) is cut at its last sentence or clause end at
               155 characters or less, keeping at least 70. No word is added. Saved through the helper.
  internal_redirect  (opt-in) a link in a post's running text to an address of the site that answers 301/308 with
               a final 200, self-canonical page (data/crawl/<domain>-redirects.json, re-checked live) points
               straight at the final address. The anchor text stays; a 404 is reported, never changed.
  duplicate_draft  (opt-in) two published posts at one address (data/fixes/<domain>-duplicates.json, from the post
               listing): when a cache-bypassing fetch shows the live page serving the recorded post, the other copy's
               status is set to draft (never trash, never delete; one per site per run). A JSON backup (id, status,
               slug, link, modified) is written first; the address is fetched again after and must still answer 200
               serving the kept post, else the copy is restored to its backed-up status and slug at once.

Modified dates: faq_schema, internal_links, affiliate_rel, meta_trim and internal_redirect are not content changes,
so they are saved with keep_modified on sites that run the AEO helper (infra/wordpress/aeo-engine-helper.php).
Without it each such save moves the post's date, so at most `non_substantive_daily_cap` of them happen per site
per day; the rest wait for the next run (and the post listing is skipped when no save is possible). answer_box
adds text: its date moves.

Safety: dry run unless --apply; only sites whose WP_AUTH_<DOMAIN> secret is set; a copy of the old
content goes to backups/<domain>/<post id>-<date>-<fix[+fix…]>.html.gz (.json for SEO fields) and WordPress keeps a
revision; backups older than 90 days are pruned unless a recent record names them; markers make every fix
idempotent; one engine edit per post per run, always made in a copy of the post read just before the save. After
the batch, one pass re-fetches every saved page as Googlebot with a one-off query parameter, so page caches and
CDNs answer from WordPress (no waiting for them), and records each as live (the change is on the page), saved
(the page answers, the change is not visible) or unverified (a bot challenge, another status or no answer; the
status is kept). Earlier saves left saved or unverified are checked again the same way, at most 30 per site per run.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import html
import json
import math
import re
import secrets
import subprocess
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit

from .. import allocation, churn, coord, experiment, pagestate, store
from ..sharedlocks import restoring, undo as _lock_undo
from .. import corpus as wpcorpus
from ..config import Site, exact_key, norm_url
from ..http import fetch_as, is_challenge, pmap, retry_budget
from ..page import is_affiliate, parse
from ..score import key_terms
from .links import WORD, TfIdf, bigrams, content_stems, stem, stems
from ..wp import NoAccess, WordPress, WriteConflict, auth_for, nocache
from . import Ctx
from .answerability import draft_for, numbers_grounded
from .generate import faq_jsonld
from .indexation import is_utility

FAQ_MARK = "aeo-faq"
ANSWER_MARK = "aeo-quick-answer"
LINK_MARK = "aeo-link"
MAX_ENGINE_LINKS_PER_POST = 3
MAX_LINKS_PER_RUN = 10
RETRY_SKIPPED_AFTER_DAYS = 7
# fixes that change markup or links, not what the page says: they keep the post's modified date when they can
NON_SUBSTANTIVE = ("faq_schema", "internal_links", "affiliate_rel", "meta_trim", "internal_redirect", "internal_404",
                   "duplicate_draft")
# a status change moves the post's modified date whatever the helper offers: it counts against the daily cap everywhere
ALWAYS_CAPPED = ("duplicate_draft",)
# Tier A's small content edits (aeo/modules/tier_a.py) keep the date with the helper and count against the cap without it
NON_SUBSTANTIVE += ("content_tier_a", "content_revert")
# engine SEO titles and descriptions (aeo/modules/seo_auto.py): written only with keep_modified, counted if a date moves anyway
NON_SUBSTANTIVE += ("seo_title", "seo_description")
# a save that went through, whatever the live re-check found; "unconfirmed": the save may have landed
APPLIED = ("live", "saved", "unverified")
COUNTED = APPLIED + ("unconfirmed",)
POLITE_PAUSE = 1.0        # seconds between two saves on one site, at least (fix_pause in sites.yaml may ask for more)
# seconds after the first save before the live pages are re-fetched; the fetch bypasses page caches (busted()), so
# this only gives WordPress a moment. 60 s was not enough for a CDN copy (s-maxage=21600 seen on 2026-12-02)
RECHECK_AFTER = 5
RECHECK_WORKERS = 2       # recheck/recheck_stored on their own; run() uses the site's link_workers
RECHECK_STORED = 30       # earlier saves left saved/unverified, checked again per site per run (GETs)
RECHECK_SAVED_DAYS = 14   # ...once a day, for this many days after the save (v14: not once and never again)
LAST_CALL_DAYS = 3        # v19: records whose window closes within this many days are looked at first
# fixes whose change is in the post body: when the public page is walled for this runner, WordPress's own rendered
# content (authenticated REST, never a cached copy) shows whether the change is there (C24.K)
SERVED_FRESH_DAYS = 14          # meta_trim on a walled page: the crawl that read the served description is this recent
WALL_STATUS = (401, 403, 429)    # answers that mean "not for this runner", never the page's own state
BODY_FIXES = ("faq_schema", "answer_box", "internal_links", "affiliate_rel", "internal_redirect", "internal_404")
STORED_FLOOR = 30.0       # seconds recheck_stored may still start GETs after the site's budget is spent
UNVERIFIED_AGE = timedelta(hours=2)   # a save today's earlier run left unverified waits this long for its second look
# Time per site (engine v12; seconds on fixer.time.monotonic). The morning of 2026-12-09 spent 1,071 s on one site.
FIX_BUDGET = 480.0        # the whole fix step of one site: after it, what is left waits for the next run
RECHECK_RESERVE = 120.0   # ...of which the end is kept for the live check of the saves made: no save starts after,
                          # and that check always has this long from its start, even when a save ran late
LINK_CHECK_BUDGET = 180.0  # the read-only link checks (resolution, final pages) of one site per run
SAVE_WINDOW = 120.0        # ...which never run into the last this-many seconds before the save cutoff: a slow corpus
                           # read plus the link checks took all 360 s on gearuptofit 2026-12-16 (0 of 46 saved); the
                           # addresses not reached are asked first next run
BACKUP_KEEP_DAYS = 90     # WordPress keeps revisions; older backups go unless a recent record names them
# meta_trim: a description over DESC_MAX is cut at a sentence or clause end at DESC_CUT or less, keeping DESC_FLOOR
DESC_MAX, DESC_CUT, DESC_FLOOR = 160, 155, 70
REDIRECT_KEPT = (301, 308)   # permanent redirects only: a 302/307 may change back
TEMPLATE_VAR = re.compile(r"%%[\w-]+%%|%[\w-]+(?:\([^()%]*\))?%")   # Yoast's %%title%%, Rank Math's %title%
# never link inside these: comments (Gutenberg block comments too), raw-text and embedded elements
OPAQUE = re.compile(r"<!--.*?-->|<(script|style|textarea|template|code|pre|svg|noscript|iframe|object|math)\b.*?</\1\s*>", re.S | re.I)
# a start tag whose quoted attribute values may contain "<p>" or ">" (both are legal there)
START_TAG = re.compile(r"""<[A-Za-z][^\s/>]*+(?:\s*+(?:/|[^\s/>][^\s/>=]*+(?:\s*+=\s*+(?:"[^"]*+"|'[^']*+'|[^\s>]++))?+))*+\s*+>""")
# Gutenberg block delimiters; only core paragraph blocks (or classic content) are edited
BLOCK = re.compile(r"<!--\s+(/?)wp:([a-z0-9][a-z0-9/_-]*)\b.*?(/?)-->", re.S)
QUOTED = re.compile(r"""("[^"]*"|'[^']*')""")
SHORTCODE = re.compile(r"\[/?[A-Za-z][\w-]*(?:[\s/=][^\]]*)?\]")
# the text goes on with a numeral or model code: the phrase is part of a longer name ("World War" in "World War I")
CODE_AFTER = re.compile(r"\s+(?!(?:19|20)\d\d(?![\w-]))(?:[IVXLC]{1,4}|\d+[A-Za-z]{0,2}|[A-Za-z]\d[A-Za-z\d]*)(?![\w-])")
# not running text: callouts, quotes, tables, navigation; a paragraph inside one is never linked
NOT_PROSE = ("aside", "figure", "table", "blockquote", "nav", "header", "footer", "form", "details")
CONTAINER = re.compile(r"<(/?)(div|section|article|main|aside|figure|table|blockquote|nav|header|footer|form|details)\b[^>]*?(/?)>", re.I)
# a product or affiliate box (Amazon picks, AAWP, Lasso): its text is the box's, not the article's
AFFILIATE_BOX = re.compile(r"check price|\brel\s*=\s*[\"'][^\"']*sponsored|[?&]tag=[\w-]+-2\d|amzn\.to|amazon\.[a-z.]+/|"
                           r"data-asins?\b|quick-picks|product-box|\baawp|\blasso", re.I)
BOX_MARK = re.compile(r"data-asins?\b|quick-picks|product-box|product-card|\baawp|\blasso|affiliate-box|amazon-box", re.I)
# a callout drawn by hand: a class that names one, or inline styling that sets it apart (a coloured background or a
# border); only for a box inside the article, never a wrapper around most of it
CALLOUT_CLASS = re.compile(r"\bclass\s*=\s*[\"'][^\"']*(summary|callout|pick|tip|alert|notice|highlight|takeaway|"
                           r"info-?box|note-?box|cta|verdict)", re.I)
CALLOUT_STYLE = re.compile(r"\bstyle\s*=\s*[\"'][^\"']*(background(-color|-image)?\s*:|border-left\s*:|border\s*:)", re.I)
# reference lists: a link there would read as part of someone else's title
REFERENCE_TEXT = re.compile(r"^\s*(\[\d+\]|\(\d+\)|sources?\b|references?\b|citations?\b|further reading\b|bibliography\b|"
                            r"works cited\b|notes?:)", re.I)
REFERENCE_CLASS = re.compile(r"\bclass\s*=\s*[\"'][^\"']*\b(muted|references?|sources?|citations?|footnotes?|bibliography)\b", re.I)
REFERENCE_HEADING = re.compile(r"^\s*(sources?|references?|citations?|further reading|bibliography|works cited|notes)\b", re.I)
HREF = re.compile(r"""\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>"']+))""", re.I)
TAG = re.compile(r"<[^>]*>")
# elements a paragraph or phrase must not sit inside when it is linked
BLOCKERS = ("a", "button", "label", "summary", "figcaption", "select", "h1", "h2", "h3", "h4", "h5", "h6")


def _blank(m: re.Match) -> str:
    return re.sub(r"[^\n]", " ", m.group(0))


def mask(raw: str) -> str:
    """Same length as raw, with comments, raw-text elements and quoted attribute values blanked, so a
    search on it only sees real markup and visible text, and its positions map 1:1 onto raw."""
    m = OPAQUE.sub(_blank, raw)
    return START_TAG.sub(lambda t: QUOTED.sub(lambda q: q.group(0)[0] + " " * (len(q.group(0)) - 2) + q.group(0)[-1], t.group(0)), m)


def _inside(masked: str, pos: int) -> bool:
    before = masked[:pos]
    for t in BLOCKERS:
        if len(re.findall(rf"<{t}\b", before, re.I)) > len(re.findall(rf"</{t}\s*>", before, re.I)):
            return True
    return False


def block_at(raw: str, pos: int) -> str | None:
    """The innermost Gutenberg block open at `pos`, or None for classic content."""
    stack: list[str] = []
    for m in BLOCK.finditer(raw, 0, pos):
        closing, name, selfclose = m.groups()
        if selfclose:
            continue
        if closing:
            if name in stack:
                while stack and stack.pop() != name:
                    pass
        else:
            stack.append(name)
    return stack[-1] if stack else None


def engine_links(raw: str) -> int:
    return raw.count(f'class="{LINK_MARK}"')


def links_to(raw: str, target_url: str, base: str = "") -> bool:
    target = norm_url(target_url)
    for groups in HREF.findall(raw):
        h = html.unescape(next((g for g in groups if g), "")).strip()
        if not h or h.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        if norm_url(urljoin(base or target_url, h)) == target:
            return True
    return False


def _open_containers(masked: str, pos: int) -> list[tuple[str, int]]:
    """Container elements open at `pos`, outermost first, as (tag, start)."""
    stack: list[tuple[str, int]] = []
    for m in CONTAINER.finditer(masked, 0, pos):
        closing, tag, selfclose = m.group(1), m.group(2).lower(), m.group(3)
        if selfclose:
            continue
        if closing:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == tag:
                    del stack[i:]
                    break
        else:
            stack.append((tag, m.start()))
    return stack


def _element_end(masked: str, tag: str, start: int) -> int:
    depth = 0
    for m in re.finditer(rf"<(/?){tag}\b[^>]*?(/?)>", masked[start:], re.I):
        if m.group(2):
            continue
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return start + m.end()
    return len(masked)


def _prose(raw: str, masked: str, pm: re.Match) -> bool:
    """Is this <p> running text of the article: not in a callout, quote, table or product box, not a reference
    line, not under a Sources or References heading, not carrying an affiliate link itself?"""
    attrs, inner = raw[pm.start(1):pm.end(1)], raw[pm.start(2):pm.end(2)]
    if AFFILIATE_BOX.search(inner) or REFERENCE_CLASS.search(attrs) or "doi.org/" in inner:
        return False
    if "aeo-merged" in attrs:      # moved in by a merge (consolidate.py): unmerge takes it out whole, nothing is added
        return False
    text = html.unescape(TAG.sub(" ", masked[pm.start(2):pm.end(2)]))
    if REFERENCE_TEXT.match(text):
        return False
    heads = list(re.finditer(r"<h[1-6]\b[^>]*>(.*?)</h[1-6]\s*>", masked[:pm.start()], re.S | re.I))
    if heads and REFERENCE_HEADING.match(html.unescape(TAG.sub(" ", heads[-1].group(1)))):
        return False
    stack = _open_containers(masked, pm.start())
    if any(tag in NOT_PROSE for tag, _ in stack):
        return False
    for tag, at in stack:
        opening = raw[at:masked.index(">", at) + 1]
        if BOX_MARK.search(opening):          # a product box says so in its own markup, whatever its size
            return False
    for tag, at in stack:
        opening = raw[at:masked.index(">", at) + 1]
        if (CALLOUT_CLASS.search(opening) or CALLOUT_STYLE.search(opening)) and \
                _element_end(masked, tag, at) - at < 0.5 * len(raw):
            return False
    if stack:
        tag, at = stack[-1]
        stop = _element_end(masked, tag, at)
        # a box inside the article (not a wrapper around most of it) that holds affiliate links
        if stop - at < 0.5 * len(raw) and AFFILIATE_BOX.search(raw[at:stop]):
            return False
    return True


def _has_words(text: str, words: list[str]) -> bool:
    found = set(key_terms(text))
    return any(set(key_terms(w)) & found for w in words)


PARA = re.compile(r"<p\b([^>]*)>(.*?)</p\s*>", re.S | re.I)
HEADING = re.compile(r"<h([23])\b[^>]*>(.*?)</h\1\s*>", re.S | re.I)


def prose_paragraphs(raw: str, masked: str | None = None) -> list[tuple[re.Match, bool]]:
    """Every <p> of running text (classic content or a core paragraph block, _prose) as (match on masked, linkable):
    linkable when a phrase in it may become a link (not the quick-answer box or an engine Related line, no shortcode)."""
    masked = mask(raw) if masked is None else masked
    out = []
    for pm in PARA.finditer(masked):
        if block_at(raw, pm.start()) not in (None, "paragraph"):   # None: classic content or a top-level Classic block
            continue
        if not _prose(raw, masked, pm):
            continue
        attrs, (s, e) = raw[pm.start(1):pm.end(1)], pm.span(2)
        out.append((pm, not (ANSWER_MARK in attrs or RELATED_MARK in attrs or SHORTCODE.search(raw[s:e]))))
    return out


def linkable_paragraphs(raw: str, masked: str | None = None) -> list[re.Match]:
    return [pm for pm, ok in prose_paragraphs(raw, masked) if ok]


def _segments(masked: str, s: int, e: int) -> list[tuple[int, int]]:
    """The paragraph's text runs outside links, buttons and labels, as (start, end) between its tags."""
    out, depth, pos = [], 0, s
    for tm in list(TAG.finditer(masked, s, e)) + [None]:
        end = tm.start() if tm else e
        if not depth and end > pos:
            out.append((pos, end))
        if tm is None:
            break
        low = tm.group(0).lower()
        if re.match(r"<(a|button|label)\b", low):
            depth += 1
        elif re.match(r"</(a|button|label)\s*>", low):
            depth = max(0, depth - 1)
        pos = tm.end()
    return out


def para_text(masked: str, pm: re.Match) -> str:
    """The linkable text of a paragraph, its runs joined by " | " (a phrase never spans a link or a tag)."""
    runs = (" ".join(html.unescape(masked[s:e]).split()) for s, e in _segments(masked, *pm.span(2)))
    return " | ".join(r for r in runs if r)


def post_summary(raw: str, link: str) -> dict:
    """What the corpus cache keeps of a post: its linkable paragraphs' text and its internal links (absolute href
    without fragment; prose: inside a <p> of running text, the only place the engine changes a link; cls and title
    as written, so a plugin's keyword link can be named)."""
    masked = mask(raw)
    paras = prose_paragraphs(raw, masked)
    texts = [para_text(masked, pm) for pm, ok in paras if ok]
    spans = [(pm.start(), pm.end()) for pm, _ in paras]
    own = (urlsplit(link).hostname or "").lower().removeprefix("www.")
    links = []
    for start, attrs in anchor_tags(raw):
        href = attrs.get("href")
        h = html.unescape(href[0] or "").strip() if href else ""
        if not h or h.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        absu = urljoin(link, h).split("#")[0]
        if urlsplit(absu).scheme not in ("http", "https") or (urlsplit(absu).hostname or "").lower().removeprefix("www.") != own:
            continue
        item = {"href": absu, "prose": any(s <= start < e for s, e in spans)}
        for name in ("class", "title"):
            v = attrs.get(name)
            if v and v[0]:
                item["cls" if name == "class" else "title"] = html.unescape(v[0])[:80]
        links.append(item)
    # H2/H3 texts: the topics a post covers, for the merge step's similarity (aeo/modules/consolidate.py)
    heads = [h for h in (" ".join(html.unescape(TAG.sub(" ", m.group(2))).split())[:120]
                         for m in HEADING.finditer(masked)) if h][:40]
    # could a Related line go in now (a top-level paragraph of running text, none there yet)? links.py plans by it
    spot = RELATED_MARK not in raw and related_line(raw, "https://related.invalid/", "x", link) is not None
    return {"paras": texts, "links": links, "heads": heads, "related": spot}


def insert_link(raw: str, target_url: str, anchors: list[str], base: str = "",
                context: dict[str, list[str]] | None = None) -> tuple[str, str] | None:
    """Link the first natural occurrence of an anchor phrase in a paragraph's visible text.

    Never inside an existing link, a heading, a button or label, the quick-answer box, a comment, a script,
    style or code block, an attribute value, a paragraph with a shortcode, or any Gutenberg block other than a
    core paragraph or the Classic block (a plugin block's HTML must keep matching its saved attributes). Never in
    a callout, quote, table, product or affiliate box, or reference list, and never where the text goes on with a
    numeral or model code ("World War" in "World War I"). An anchor with `context` words (a shorter name cut
    from the target's title, e.g. "Pink Princess" needing "philodendron") is linked only in a paragraph that
    also holds one of them. Never when the post already links to the target (absolute, relative or unquoted
    href) or carries MAX_ENGINE_LINKS_PER_POST engine links. Returns (new_raw, anchor_text) or None.
    """
    hit = link_in(raw, target_url, anchors, base, context, stemmed=False)
    return (hit[0], hit[1]) if hit else None


def _word_runs(masked: str, segs: list[tuple[int, int]]) -> list[list[tuple[int, int, str]]]:
    """Per text run: its words as (start, end, stem)."""
    return [[(m.start(), m.end(), stem(m.group(0))) for m in WORD.finditer(masked, s, e)] for s, e in segs]


def _ok_span(raw: str, masked: str, start: int, end: int, run_end: int) -> bool:
    return (raw[start:end] == masked[start:end] and not _inside(masked, start)
            and not CODE_AFTER.match(masked, end, run_end))


def link_in(raw: str, target_url: str, anchors: list[str], base: str = "", context: dict[str, list[str]] | None = None,
            pairs: list[str] = (), score=None, stemmed: bool = True) -> tuple[str, str, str] | None:
    """The best place for one engine link to the target, with insert_link's rules (never in excluded blocks, an
    existing link, a heading; never before a numeral or model code; context words; never twice; at most
    MAX_ENGINE_LINKS_PER_POST). Three tiers, the first that matches wins: an anchor as written (case aside), an
    anchor in another word form (stemmed: "watering monstera plants" for "water monstera plant", two words or
    more), then a two-word `pairs` phrase (links.bigrams: it names only the target). Within a tier the anchors keep
    their order; paragraphs go by `score(text)` (TF-IDF relevance to the target, highest first), then by place.
    Returns (new_raw, linked_text, tier) or None."""
    if links_to(raw, target_url, base) or engine_links(raw) >= MAX_ENGINE_LINKS_PER_POST:
        return None
    masked = mask(raw)
    href = html.escape(target_url, quote=True)
    context = {k.lower(): v for k, v in (context or {}).items()}
    paragraphs = linkable_paragraphs(raw, masked)
    if score is not None and len(paragraphs) > 1:
        ranked = sorted(enumerate(paragraphs), key=lambda ip: (-score(para_text(masked, ip[1])), ip[0]))
        paragraphs = [pm for _, pm in ranked]
    runs_of: dict[int, tuple] = {}

    def put(start: int, end: int, tier: str):
        text = raw[start:end]
        return raw[:start] + f'<a class="{LINK_MARK}" href="{href}">{text}</a>' + raw[end:], text, tier

    def fits(pm, need) -> bool:
        s, e = pm.span(2)
        return not need or _has_words(html.unescape(TAG.sub(" ", masked[s:e])), need)

    for anchor in anchors:                                # tier 1: as written
        words = anchor.split()
        if not words:
            continue
        need = context.get(" ".join(words).lower())
        pat = re.compile(r"(?<![\w-])(" + r"\s+".join(re.escape(w) for w in words) + r")(?![\w-])", re.I)
        for pm in paragraphs:
            if not fits(pm, need):
                continue
            for s, e in _segments(masked, *pm.span(2)):
                for m in pat.finditer(masked, s, e):
                    if _ok_span(raw, masked, m.start(), m.end(), e):
                        return put(m.start(), m.end(), "exact")
    tiers = ([("stem", a) for a in anchors if len(a.split()) >= 2] if stemmed else []) + [("pair", p) for p in pairs]
    for tier, phrase in tiers:                            # tiers 2 and 3: word forms, then two-word names
        want = stems(phrase)
        if len(want) < 2:
            continue
        need = context.get(" ".join(phrase.split()).lower()) if tier == "stem" else None
        for pm in paragraphs:
            if not fits(pm, need):
                continue
            if pm.start() not in runs_of:
                segs = _segments(masked, *pm.span(2))
                runs_of[pm.start()] = (segs, _word_runs(masked, segs))
            segs, runs = runs_of[pm.start()]
            for (s, e), words in zip(segs, runs):
                for i in range(len(words) - len(want) + 1):
                    if any(words[i + j][2] != want[j] for j in range(len(want))):
                        continue
                    if any(masked[words[i + j][1]:words[i + j + 1][0]].strip() for j in range(len(want) - 1)):
                        continue          # words of one phrase are separated by spaces only
                    start, end = words[i][0], words[i + len(want) - 1][1]
                    if _ok_span(raw, masked, start, end, e):
                        return put(start, end, tier)
    return None


def _block_stack(raw: str, pos: int) -> list[str]:
    stack: list[str] = []
    for m in BLOCK.finditer(raw, 0, pos):
        closing, name, selfclose = m.groups()
        if selfclose:
            continue
        if closing:
            if name in stack:
                while stack and stack.pop() != name:
                    pass
        else:
            stack.append(name)
    return stack


LIST_TAG = re.compile(r"<(/?)(ul|ol|li)\b[^>]*?(/?)>", re.I)


def _in_list(masked: str, pos: int) -> bool:
    """Is `pos` inside a ul, ol or li (a paragraph in a list item: a Related line there would break the list)?"""
    depth = 0
    for m in LIST_TAG.finditer(masked, 0, pos):
        if not m.group(3):
            depth = max(0, depth + (-1 if m.group(1) else 1))
    return depth > 0


RELATED_MARK = "aeo-related"
BLOCK_END_PARAGRAPH = re.compile(r"\s*<!--\s+/wp:paragraph\s+-->")


def related_line(raw: str, target_url: str, title: str, base: str = "", score=None) -> tuple[str, str] | None:
    """The fallback when no source holds an anchor phrase: one short paragraph "Related: <a>Target title</a>" right
    after the most relevant top-level paragraph of running text (`score`, then the earliest). No generated prose: the
    words are "Related:" and the target's own title. Never in a post that already links to the target, already
    carries a Related line or MAX_ENGINE_LINKS_PER_POST engine links; never after a paragraph that opens a list
    (ends with ":"), or inside a container, a quote, a table, a callout or a plugin block. Returns (new_raw, title)."""
    text = _plain(TAG.sub(" ", html.unescape(title or "")))
    if not text or len(text) > 120 or RELATED_MARK in raw:
        return None
    if links_to(raw, target_url, base) or engine_links(raw) >= MAX_ENGINE_LINKS_PER_POST:
        return None
    masked = mask(raw)
    best = None
    for i, pm in enumerate(linkable_paragraphs(raw, masked)):
        words = html.unescape(TAG.sub(" ", masked[pm.start(2):pm.end(2)])).strip()
        if len(words.split()) < 8 or words.endswith(":"):
            continue
        stack = _block_stack(raw, pm.start())
        if _open_containers(masked, pm.start()) or _in_list(masked, pm.start()):
            continue
        if stack == ["paragraph"]:
            close = BLOCK_END_PARAGRAPH.match(raw, pm.end())
            if not close:
                continue
            at, block = close.end(), True
        elif not stack:
            at, block = pm.end(), False
        else:
            continue
        s = score(para_text(masked, pm)) if score else 0.0
        if best is None or s > best[0]:
            best = (s, at, block)
    if best is None:
        return None
    _, at, block = best
    p = (f'<p class="{RELATED_MARK}">Related: <a class="{LINK_MARK}" href="{html.escape(target_url, quote=True)}">'
         f'{html.escape(text, quote=False)}</a></p>')
    piece = f'\n\n<!-- wp:paragraph {{"className":"{RELATED_MARK}"}} -->\n{p}\n<!-- /wp:paragraph -->' if block else f"\n\n{p}"
    return raw[:at] + piece + raw[at:], text


# an engine Related line as related_line writes it: the paragraph, its block comments (block content) and the blank
# line before it
RELATED_PARA = re.compile(r"\s*(?:<!--\s+wp:paragraph\s+\{[^}]*aeo-related[^}]*\}\s+-->\s*)?"
                          r"<p\b[^>]*\bclass=\"[^\"]*\baeo-related\b[^\"]*\"[^>]*>(.*?)</p\s*>"
                          r"(?:\s*<!--\s+/wp:paragraph\s+-->)?", re.S | re.I)


def related_para_at(raw: str, pos: int) -> tuple[int, int] | None:
    """The span of the engine Related line holding position `pos` (blank line and block comments included), when the
    line is still only "Related:" and one link; None otherwise (a line someone edited loses only its link)."""
    for m in RELATED_PARA.finditer(raw):
        if m.start(1) <= pos < m.end(1):
            inner = m.group(1)
            rest = re.sub(r"<a\b.*?</a\s*>", "", inner, flags=re.S | re.I)
            if len(re.findall(r"<a\b", inner, re.I)) == 1 and _plain(TAG.sub(" ", html.unescape(rest))) == "Related:":
                return m.start(), m.end()
            return None
        if m.start() > pos:
            break
    return None


# one attribute of a start tag: its name, then an optional double-quoted, single-quoted or bare value
ATTR = re.compile(r"""([^\s/>=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>"']+)))?""")
A_START = re.compile(r"<a(?=[\s>])", re.I)


def anchor_tags(raw: str) -> list[tuple[int, dict]]:
    """Every <a> start tag in real markup, never one inside a comment (Gutenberg block attributes too), a script,
    style or code block, or an attribute value: (start, attributes). Attributes map a lower-case name to
    (value, start, end, quote) for its first occurrence (as browsers read it), positions in raw; an attribute
    written without a value has value None and spans its name."""
    masked = mask(raw)
    out = []
    for m in START_TAG.finditer(masked):
        if not A_START.match(masked, m.start()):
            continue
        attrs: dict[str, tuple] = {}
        for a in ATTR.finditer(raw, m.start() + 2, m.end() - 1):
            name = a.group(1).lower()
            if name in attrs:
                continue
            g = next((i for i in (2, 3, 4) if a.group(i) is not None), None)
            attrs[name] = (a.group(g), a.start(g), a.end(g), {2: '"', 3: "'", 4: ""}[g]) if g else (None, a.start(1), a.end(1), "")
        out.append((m.start(), attrs))
    return out


def affiliate_href(href: str | None, base: str) -> str | None:
    """The absolute address (no fragment) when `href` is an affiliate link by aeo.page.is_affiliate, the definition
    the audit counts with: a click-tracking endpoint (the Amazon store, amzn.to, sjv.io, shareasale.com/r.cfm…) or a
    /go/-style redirect path on the site itself. A network's company site (impact.com, partnerstack.com) and
    Amazon's other sites (AWS, Associates help, Seller Central) are citations, and the engine never labels a citation
    as a paid link."""
    h = html.unescape(href or "").strip()
    if not h or h.startswith(("#", "mailto:", "tel:", "javascript:")):
        return None
    url = urljoin(base, h).split("#")[0]
    if urlsplit(url).scheme not in ("http", "https"):
        return None
    return url if is_affiliate(url, urlsplit(base).netloc) else None


def _rel_words(attrs: dict) -> set[str]:
    rel = attrs.get("rel")
    return {w.lower() for w in html.unescape((rel[0] or "") if rel else "").split()}


def sponsored_counts(raw: str, base: str) -> Counter:
    """Affiliate address -> how many of its links carry rel sponsored."""
    out: Counter = Counter()
    for _, attrs in anchor_tags(raw):
        target = affiliate_href((attrs.get("href") or (None,))[0], base)
        if target and "sponsored" in _rel_words(attrs):
            out[target] += 1
    return out


def sponsor_links(raw: str, base: str) -> tuple[str, int, list[str], int]:
    """Add "sponsored" to the rel of each affiliate link whose rel has neither sponsored nor nofollow, keeping the
    rel words already there (rel="noopener" becomes rel="noopener sponsored") and everything else in the tag as
    written. Links inside a plugin's Gutenberg block are left alone: the block's saved HTML must keep matching
    the attributes the block stores for itself, or the editor reports it as broken. Core blocks and classic
    content read rel from the HTML, so editing it there is safe.
    Returns (new_raw, links changed, their addresses in order, links left alone in plugin blocks)."""
    edits, hrefs, boxed = [], [], 0
    for start, attrs in anchor_tags(raw):
        target = affiliate_href((attrs.get("href") or (None,))[0], base)
        if not target or _rel_words(attrs) & {"sponsored", "nofollow"}:
            continue
        block = block_at(raw, start)
        if block and "/" in block and not block.startswith("core/"):
            boxed += 1
            continue
        rel = attrs.get("rel")
        if rel is None:
            edits.append((start + 2, start + 2, ' rel="sponsored"'))
        elif rel[0] is None:              # rel written without a value: the span is its name
            edits.append((rel[1], rel[2], 'rel="sponsored"'))
        elif not rel[0].strip():          # rel="" (a bare value is never empty)
            edits.append((rel[1], rel[2], "sponsored"))
        else:
            value = rel[0].rstrip() + " sponsored"
            edits.append((rel[1], rel[2], value if rel[3] else f'"{value}"'))
        hrefs.append(target)
    for s, e, text in reversed(edits):
        raw = raw[:s] + text + raw[e:]
    return raw, len(edits), list(dict.fromkeys(hrefs)), boxed


def faq_block(url: str, pairs: list[dict], gutenberg: bool) -> str:
    payload = json.dumps(faq_jsonld(url, pairs), ensure_ascii=False).replace("</", "<\\/")
    script = f'<script type="application/ld+json">{payload}</script>'
    return f"\n\n<!-- wp:html -->\n{script}\n<!-- /wp:html -->\n" if gutenberg else f"\n\n{script}\n"


def answer_block(text: str, gutenberg: bool) -> str:
    safe = text.replace("<", "&lt;").replace(">", "&gt;")
    p = f'<p class="{ANSWER_MARK}"><strong>Quick answer:</strong> {safe}</p>'
    return f'<!-- wp:paragraph {{"className":"{ANSWER_MARK}"}} -->\n{p}\n<!-- /wp:paragraph -->\n\n' if gutenberg else f"{p}\n\n"


def plan(ctx: Ctx, site: Site, allowed: list[str], notes: dict | None = None) -> list[dict]:
    rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    fixes = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
    done = {(f.get("url"), f.get("fix")) for f in fixes if f.get("result") in COUNTED}
    out = []
    for r in sorted(rows.values(), key=lambda r: -(r.get("demand") or 0)):
        for issue in r.get("issues", []):
            fix = issue.get("auto")
            if fix in allowed and (r["url"], fix) not in done and fix in ("faq_schema", "answer_box"):
                out.append({"url": r["url"], "fix": fix, "row": r})
    out = out[: site.max_fixes_per_run]
    if "affiliate_rel" in allowed:
        out += affiliate_jobs(ctx, rows, fixes)[: site.max_fixes_per_run]
    if "internal_links" in allowed:
        history = [f for f in fixes if f.get("fix") == "internal_links"]
        linked = Counter(f.get("target") for f in history if f.get("result") in COUNTED)
        # a target that found no usable source recently waits, so it does not hold a slot every run
        recent = str(ctx.day - timedelta(days=RETRY_SKIPPED_AFTER_DAYS))
        # only the same wording waits: a new plan with other anchors is tried at once
        waiting = {(f.get("target"), f.get("anchors_sig")) for f in history
                   if f.get("result") in ("skipped", "error") and f.get("date", "") > recent}
        # the plan is weekly; prune and merges run daily: a target noindexed or folded away since is dropped
        from .links import merge_held, prune_held
        gone = prune_held(site.domain) | merge_held(site.domain)
        # v15: a target whose last skip was a Related verdict waits for the corpus, not for new anchors, unless the
        # planner now finds an anchor phrase for it in some post ("how": "anchor")
        parked = related_parked(history, wpcorpus.load(site.domain), ctx.day)
        jobs = [{"url": s["target"], "fix": "internal_links", "row": {}, "target": s["target"], "anchors": s.get("anchors", []),
                 "context": s.get("context") or {}, "sources": [c["url"] for c in s.get("sources", [])]}
                for s in (store.read_json(store.data("links", f"{site.domain}.json"), {}) or {}).get("suggestions", [])
                if linked[s["target"]] < 2 and s.get("anchors") and (s["target"], anchors_sig(s["anchors"])) not in waiting
                and norm_url(s["target"]) not in gone
                and not (norm_url(s["target"]) in parked and s.get("how") != "anchor")]
        if notes is not None and parked:
            notes["related_parked"] = len(parked)
        out += jobs[:link_budget(site)[0]]
    if "meta_trim" in allowed:
        out += meta_jobs(ctx, rows, fixes)[: site.max_fixes_per_run]
    if "internal_redirect" in allowed:
        eligible, _, checked = redirect_findings(site)
        out += redirect_jobs(ctx, fixes, eligible, checked)[: site.max_fixes_per_run]
    if "duplicate_draft" in allowed:
        out += duplicate_jobs(ctx, site, fixes)[:1]          # one per site per run
    return out


def _waiting_and_done(ctx: Ctx, fixes: list[dict], kinds: tuple[str, ...]) -> tuple[set[str], dict[str, str]]:
    """Pages (norm url) whose fix of these kinds was skipped or failed in the last RETRY_SKIPPED_AFTER_DAYS, and
    pages with a counted save of them -> the newest such date."""
    recent = str(ctx.day - timedelta(days=RETRY_SKIPPED_AFTER_DAYS))
    waiting, done = set(), {}
    for f in fixes:
        if not isinstance(f, dict) or f.get("fix") not in kinds:
            continue
        k = norm_url(f.get("url") or "")
        if f.get("result") in ("skipped", "error") and f.get("date", "") > recent:
            waiting.add(k)
        elif f.get("result") in COUNTED:
            done[k] = max(done.get(k, ""), f.get("date", ""))
    return waiting, done


def _plain(text) -> str:
    """Visible text of an SEO field or a tag's text, entities decoded and whitespace collapsed, for comparison."""
    return " ".join(html.unescape(str(text or "")).split())


def meta_jobs(ctx: Ctx, rows: dict, fixes: list[dict]) -> list[dict]:
    """meta_trim: pages whose served meta description (the crawler audit) is over DESC_MAX characters, busiest first.
    A page trimmed before, or one the owner set by hand (seo_meta), is never trimmed again; a skip waits a week."""
    waiting, done = _waiting_and_done(ctx, fixes, ("meta_trim",))
    owner = {norm_url(f.get("url") or "") for f in fixes if isinstance(f, dict) and f.get("fix") in ("seo_meta", "seo_meta_revert")}
    out = []
    for r in sorted(rows.values(), key=lambda r: -(r.get("demand") or 0)):
        k = norm_url(r.get("url") or "")
        if len(_plain(r.get("meta_description"))) > DESC_MAX and k not in waiting and k not in done and k not in owner:
            out.append({"url": r["url"], "fix": "meta_trim", "row": {},
                        "served": {k: r.get(k) for k in ("meta_description", "checked", "status")}})
    return out


# a sentence ends at . ! or ? (closing quotes or brackets may follow) before a space or the end, not after an
# abbreviation or an initial; a clause ends at ; : a spaced dash, or a comma that opens a new clause (", and what
# light…"). A comma between list items is no clause end: a cut there leaves a broken list ("what light, watering.")
SENTENCE_END = re.compile(r"[.!?][\"'”’)\]]*(?=\s+[\"“‘(]?[A-Z]|\s*$)")
ABBREVIATION = re.compile(r"(?:\b(?:e\.g|i\.e|etc|vs|approx|incl|dr|mr|mrs|ms|no|nos|st|mt|vol|fig|oz|ft|lbs?|in|inc|ltd|co|"
                          r"jr|sr|est|min|max|ca|cf|al)|\b[A-Za-z]\.[A-Za-z]|(?:^|\s)[A-Z])$", re.I)
CLAUSE_END = re.compile(r"(?:[;:]|(?<!\d)\s[-–—](?!\s*\d)|,(?=\s+(and|or|nor|but|so|yet|while|which|who|whose|where|when|with|without|"
                        r"including|plus|from|because|although|though|then|whether)\b))(?=\s)", re.I)
# after another comma in the same sentence these start a list item, not a clause: "a, b, and c", "who…, how…, when…"
LIST_JOIN = ("and", "or", "nor", "when", "where", "who", "whose", "whether")


def trim_description(text: str, over: int = DESC_MAX) -> str | None:
    """The description cut at its last sentence or clause end (CLAUSE_END) at DESC_CUT characters or less, keeping at
    least DESC_FLOOR; a clause cut drops its comma, semicolon, colon or dash and ends with a full stop. No word is
    added. None when the text is not over `over` (DESC_MAX) characters or has no such end (left to the owner)."""
    t = _plain(text)
    if len(t) <= over:
        return None
    best = None
    for m in SENTENCE_END.finditer(t):
        if DESC_FLOOR <= m.end() <= DESC_CUT and not ABBREVIATION.search(t[:m.start()]):
            best = t[:m.end()]
    for m in CLAUSE_END.finditer(t):
        if (m.group(1) or "").lower() in LIST_JOIN:
            since = max(t.rfind(c, 0, m.start()) for c in ".!?;:")
            if "," in t[since + 1:m.start()]:
                continue
        cut = t[:m.start()].rstrip()
        cut = cut if cut[-1:] in (".", "!", "?") else cut + "."
        if DESC_FLOOR <= len(cut) <= DESC_CUT and (best is None or len(cut) > len(best)):
            best = cut
    return best if best and _balanced(best) else None


def _balanced(text: str) -> bool:
    """No bracket or quote left open (a cut inside "(models from 2024 - 2026: …" must not ship)."""
    return (text.count("(") == text.count(")") and text.count("[") == text.count("]")
            and text.count('"') % 2 == 0 and text.count("“") == text.count("”"))


def redirect_findings(site: Site) -> tuple[dict, list, str]:
    """data/crawl/<domain>-redirects.json (contract C; written by the crawler, absent until it runs) as
    (eligible, broken, checked). eligible: exact key of a linked address that answers 301/308 within the site, with
    a final 200, self-canonical page -> {"href" (absolute), "location", "sources"}; broken: links to a 404."""
    data = store.read_json(store.data("crawl", f"{site.domain}-redirects.json"), None)
    if not isinstance(data, dict):
        return {}, [], ""
    own = site.domain.lower().removeprefix("www.")
    host = lambda u: (urlsplit(u).hostname or "").lower().removeprefix("www.")
    eligible: dict[str, dict] = {}
    broken = []
    for link in data.get("links") or []:
        if not isinstance(link, dict) or not link.get("source") or not link.get("href"):
            continue
        src = str(link["source"])
        href = urljoin(src, html.unescape(str(link["href"])).strip()).split("#")[0]
        status, final = link.get("status"), link.get("final_status")
        if status in (404, 410) or final in (404, 410):
            broken.append({"source": src, "href": href, "status": status if status in (404, 410) else final})
            continue
        loc = urljoin(href, str(link.get("location") or ""))
        if (status in REDIRECT_KEPT and link.get("location") and host(href) == own and host(loc) == own
                and final == 200 and link.get("final_canonical_self") is True):
            e = eligible.setdefault(exact_key(href), {"href": href, "location": loc, "sources": []})
            if src not in e["sources"]:
                e["sources"].append(src)
    return eligible, broken, str(data.get("checked") or "")


def redirect_jobs(ctx: Ctx, fixes: list[dict], eligible: dict, checked: str) -> list[dict]:
    """internal_redirect: one job per source post, the one with most redirecting links first. A post fixed since
    the crawler last looked waits for its next look; a skip waits a week."""
    waiting, done = _waiting_and_done(ctx, fixes, ("internal_redirect",))
    by_source: dict[str, dict] = {}
    for k, e in eligible.items():
        for src in e["sources"]:
            sk = norm_url(src)
            if sk in waiting or (sk in done and done[sk] >= checked):
                continue
            job = by_source.setdefault(sk, {"url": src, "fix": "internal_redirect", "row": {}, "redirects": []})
            if k not in job["redirects"]:
                job["redirects"].append(k)
    return sorted(by_source.values(), key=lambda j: -len(j["redirects"]))


def affiliate_jobs(ctx: Ctx, rows: dict, fixes: list[dict]) -> list[dict]:
    """affiliate_rel: pages whose live copy has affiliate links without sponsored or nofollow (the crawler audit),
    busiest first. A page fixed since the audit last looked at it waits for the next audit; one where the post had
    nothing to change (the links come from the theme or a widget) or that failed waits RETRY_SKIPPED_AFTER_DAYS."""
    recent = str(ctx.day - timedelta(days=RETRY_SKIPPED_AFTER_DAYS))
    mine = [f for f in fixes if f.get("fix") == "affiliate_rel"]
    waiting = {norm_url(f.get("url") or "") for f in mine if f.get("result") in ("skipped", "error") and f.get("date", "") > recent}
    fixed: dict[str, str] = {}
    for f in mine:
        if f.get("result") in COUNTED:
            k = norm_url(f.get("url") or "")
            fixed[k] = max(fixed.get(k, ""), f.get("date", ""))
    out = []
    for r in sorted(rows.values(), key=lambda r: -(r.get("demand") or 0)):
        k = norm_url(r["url"])
        if not r.get("affiliate_unsponsored") or k in waiting or (k in fixed and fixed[k] >= (r.get("checked") or "")):
            continue
        out.append({"url": r["url"], "fix": "affiliate_rel", "row": {"affiliate_unsponsored": r["affiliate_unsponsored"]}})
    return out


# the matcher's version is part of a wording's signature: a skip under an older matcher does not hold the target back
MATCHER = "m2"


def anchors_sig(anchors: list[str]) -> str:
    return hashlib.sha1((MATCHER + "|" + "|".join(anchors)).encode("utf-8")).hexdigest()[:10]


# ---------------- v15 (C25.5): a target parked on its Related verdict ----------------
RELATED_NEAR = 10         # the posts closest to a target whose text a "no Related line" verdict depends on
RELATED_PARK_DAYS = 30    # ...and the verdict is looked at again after this long whatever the corpus does


def paras_hash(entry: dict) -> str:
    """The relevance input of one corpus entry (its linkable paragraphs), hashed."""
    return hashlib.sha1(" | ".join(entry.get("paras") or []).encode("utf-8")).hexdigest()[:10]


def posts_sig(posts: dict) -> str:
    """Which posts are published (the corpus cache's keys, "kind:id"): a new or removed post changes it."""
    return hashlib.sha1("|".join(sorted(str(k) for k in posts)).encode("utf-8")).hexdigest()[:10]


def related_parked(history: list[dict], doc: dict | None, day) -> set[str]:
    """Targets (norm url) whose newest internal_links record is a skip with a Related verdict (no anchor phrase in any
    post and no post at RELATED_MIN; `related_verdict`) that still holds: the corpus cache (`doc`, aeo.corpus.load)
    has the same published posts and the RELATED_NEAR posts closest to the target hold the same paragraphs, within
    RELATED_PARK_DAYS. Such a target does not depend on its anchors' wording (the 7-day anchors_sig back-off retried
    them on every new plan): it waits for the corpus. Without a cache nothing is parked."""
    if not doc or not isinstance(doc.get("posts"), dict):
        return set()
    newest: dict[str, dict] = {}
    for f in history:
        if isinstance(f, dict) and f.get("fix") == "internal_links" and f.get("target"):
            newest[norm_url(f["target"])] = f
    since = str(day - timedelta(days=RELATED_PARK_DAYS))
    sig = posts_sig(doc["posts"])
    by_url = {norm_url(str(e.get("link") or "")): e for e in doc["posts"].values() if isinstance(e, dict) and e.get("link")}
    out = set()
    for k, f in newest.items():
        v = f.get("related_verdict")
        if f.get("result") != "skipped" or not isinstance(v, dict) or str(f.get("date", "")) < since or v.get("posts") != sig:
            continue
        near = v.get("near") or {}
        if all(n in by_url and paras_hash(by_url[n]) == h for n, h in near.items()):
            out.add(k)
    return out


def flat_text(raw: str) -> str:
    """Lower-case visible text of a post, for a cheap does-it-contain-the-phrase check before insert_link."""
    return " ".join(html.unescape(TAG.sub(" ", OPAQUE.sub(" ", raw))).lower().split())


# pages about the site itself: a contextual link to an article does not belong there
NOT_A_LINK_SOURCE = re.compile(r"/(about(-[a-z0-9-]*)?|editorial[a-z0-9-]*|[a-z0-9-]*methodology[a-z0-9-]*|[a-z0-9-]*disclaimer[a-z0-9-]*|"
                               r"[a-z0-9-]*-polic(y|ies)(-[a-z0-9-]*)?|polic(y|ies)|fact-check[a-z0-9-]*|corrections?(-[a-z0-9-]*)?|"
                               r"refund[a-z0-9-]*|testing-log|our-team|team|meet-[a-z0-9-]+|start-here|advertise[a-z0-9-]*|"
                               r"write-for-us|work-with-us|newsletter|subscribe|how-we-[a-z0-9-]+)(/|$)", re.I)


def corpus_entry(post: dict, summary: dict | None = None) -> dict:
    """{post: kind, id, link, modified, title (and raw when read this run), flat, paras, links} of one post. flat: the
    lower-case text of its linkable paragraphs, runs joined by " | " (the cheap does-it-hold-the-phrase check)."""
    s = summary if summary is not None else post_summary(post.get("raw") or "", post["link"])
    keep = {k: post.get(k) for k in ("kind", "id", "link", "modified", "title")}
    if post.get("raw") is not None:
        keep["raw"] = post["raw"]
    return {"post": keep, "flat": " | ".join(" ".join(p.lower().split()) for p in s["paras"]),
            "paras": s["paras"], "links": s["links"]}


def site_posts(wp: WordPress, exclude: set[str] = frozenset(), duplicates: list | None = None, cache=None) -> dict[str, dict]:
    """norm url -> corpus_entry for every published post and page a link may go into: not the homepage, utility
    pages (contact, privacy), pages about the site itself (about, editorial policy, methodology, disclaimers)
    or `exclude` (pages Google rejected: noindex, 404, redirect). Two published items at one address are resolved
    through `wp.find` (the copy the live page serves); when it cannot tell, the address is left out. With
    `duplicates` (a list), every exact address (exact_key: query kept, so ?lang= translations are apart) with two or
    more published items is added to it as {"url", "post_ids", "served_id"} (served_id None when the live page names
    none of them). `cache`: this run's corpus (aeo.corpus.Cache); without it every post is read from WordPress."""
    out, seen = {}, {}
    if cache is None:
        items = ((p, None) for p in wp.all_posts())
    else:
        items = (({**e, "raw": cache.raw.get(k)}, {"paras": e.get("paras") or [], "links": e.get("links") or []})
                 for k, e in cache.posts.items())
    for post, summary in items:
        key = norm_url(post["link"])
        seen.setdefault(key, []).append(post)
        path = urlsplit(post["link"]).path
        if (path.strip("/") and not is_utility(post["link"]) and not NOT_A_LINK_SOURCE.search(path)
                and key not in exclude):
            out[key] = corpus_entry(post, summary)
    for key, posts in seen.items():
        if len(posts) < 2 or (key not in out and duplicates is None):
            continue
        unknown = False
        try:
            served = wp.find(posts[0]["link"])
        except Exception:      # NoAccess, network: an address the engine cannot resolve is never edited
            served, unknown = None, True
        if duplicates is not None:
            exact: dict[str, list] = {}
            for p in posts:
                exact.setdefault(exact_key(p["link"]), []).append(p)
            for same in exact.values():
                if len(same) < 2:    # its own exact address (a ?lang= translation): no duplicate
                    continue
                s, unk = served, unknown
                if len(same) < len(posts):
                    try:
                        s, unk = wp.find(same[0]["link"]), False
                    except Exception:
                        s, unk = None, True
                    s = s if s and s["id"] in {p["id"] for p in same} else None
                duplicates.append({"url": same[0]["link"], "post_ids": [p["id"] for p in same],
                                   "kinds": {str(p["id"]): p.get("kind") for p in same if p.get("kind")},
                                   "served_id": s["id"] if s else None, **({"unknown": True} if unk else {})})
        if key not in out:
            continue
        if served:
            out[key] = corpus_entry(served)
        else:
            del out[key]
    return out


def duplicates_found(ctx: Ctx, site: Site, dupes: list[dict]) -> None:
    """Record duplicate permalinks in data/fixes/<domain>-duplicates.json and ask, in one action per site, for each
    unserved copy to go: the owner moves it to the trash, or with duplicate_draft on the engine sets it to draft
    (draft_one). The engine never deletes or trashes anything itself."""
    store.write_json(store.data("fixes", f"{site.domain}-duplicates.json"), {"checked": str(ctx.day), "duplicates": dupes})
    duplicates_ask(ctx, site, dupes, f"no duplicate permalinks in the post listing on {ctx.day}")


def duplicates_ask(ctx: Ctx, site: Site, dupes: list[dict], gone: str) -> None:
    """The one duplicate-permalinks action of a site: closed with `gone` when no duplicate is left, else today's list."""
    key = f"duplicate-permalinks-{site.domain}"
    if not dupes:
        for r in store.open_actions(site.domain):
            if r.get("key") == key:
                store.close_action(r["id"], ctx.day, gone)
        return
    parts = []
    known = [d for d in dupes if not d.get("unknown")]
    if not known:      # every lookup failed this run: say nothing rather than guess which copy to trash
        return
    dupes = known
    drafts = "duplicate_draft" in ctx.cfg.fixes_for(site)
    for d in dupes[:5]:
        others = [str(i) for i in d["post_ids"] if i != d["served_id"]]
        parts.append((f"the engine sets the unserved copy (post {', '.join(others)}) at {d['url']} to draft" if drafts else
                      f"move the unserved copy to trash (post {', '.join(others)}) at {d['url']}")
                     + f"; the live page serves post {d['served_id']}"
                     if d["served_id"] else
                     f"{d['url']} has posts {', '.join(others)} and the live page names none of them: keep one, move the other to trash")
    more = f" (+{len(dupes) - 5} more in data/fixes/{site.domain}-duplicates.json)" if len(dupes) > 5 else ""
    text = (f"{len(dupes)} address{'es have' if len(dupes) != 1 else ' has'} two published posts in WordPress: "
            + "; ".join(parts) + more)
    evidence = f"post listing on {ctx.day}: {len(dupes)} duplicate permalinks"
    row, created = store.add_action(site.domain, text, "fix", ctx.owner, link=dupes[0]["url"], evidence=evidence,
                                    when=ctx.day, key=key)
    if not created and row.get("action") != text:   # the list changed: the ask always names today's copies
        store.update_action(row["id"], action=text, evidence=evidence)


def duplicate_jobs(ctx: Ctx, site: Site, fixes: list[dict]) -> list[dict]:
    """duplicate_draft jobs from data/fixes/<domain>-duplicates.json: addresses whose served copy is known, one job per
    unserved copy not drafted yet. A copy skipped or failed in the last RETRY_SKIPPED_AFTER_DAYS waits; the homepage
    address is never touched (the owner decides which front page stays)."""
    doc = store.read_json(store.data("fixes", f"{site.domain}-duplicates.json"), {}) or {}
    dupes = doc.get("duplicates") if isinstance(doc, dict) else None
    recent = str(ctx.day - timedelta(days=RETRY_SKIPPED_AFTER_DAYS))
    # an "unconfirmed" status change is asked again: the next run reads the copy's status (a draft resolves it)
    done = {f.get("post_id") for f in fixes if isinstance(f, dict) and f.get("fix") == "duplicate_draft"
            and f.get("result") in COUNTED and f.get("result") != "unconfirmed"}
    waiting = {f.get("draft_id") for f in fixes if isinstance(f, dict) and f.get("fix") == "duplicate_draft"
               and f.get("result") in ("skipped", "error", "reverted") and str(f.get("date", "")) > recent}
    out = []
    for d in dupes if isinstance(dupes, list) else []:
        if not isinstance(d, dict) or d.get("unknown") or not isinstance(d.get("served_id"), int) or not d.get("url"):
            continue
        if not urlsplit(str(d["url"])).path.strip("/") or not site.owns(str(d["url"])):
            continue
        kinds = d.get("kinds") if isinstance(d.get("kinds"), dict) else {}
        for pid in d.get("post_ids") or []:
            if isinstance(pid, int) and pid != d["served_id"] and pid not in done and pid not in waiting:
                out.append({"url": d["url"], "fix": "duplicate_draft", "row": {}, "served_id": d["served_id"],
                            "draft_id": pid, "kind": kinds.get(str(pid))})
    return out


def _served(text: str) -> set[int]:
    """The post ids a live WordPress page names for itself (body class, shortlink)."""
    from ..wp import post_ids
    return {i for _, i in post_ids(text)}


def draft_one(ctx: Ctx, site: Site, wp: WordPress, job: dict, apply: bool) -> dict:
    """duplicate_draft: set the unserved copy at a duplicate address to draft (reversible: never trash or delete).

    Before: a cache-bypassing fetch must show the live address answering 200 and naming the kept post and not the
    copy; the copy, read fresh, must still be published at that address. Then a JSON backup (id, status, slug, link,
    modified), the status change, and a second cache-bypassing fetch (asked once more after a pause when it cannot be
    judged): 200 naming the kept post makes it live; anything else (404/410, another post, a challenge, no answer)
    restores the copy's status and slug at once ("reverted"), so no draft stands unconfirmed. A restore that fails is an
    error with an owner action. A status change that raised and cannot be re-read is treated as a draft for the live
    re-check (restored when the address fails it); when the address is fine it is "unconfirmed" and asked again next
    run. A copy whose own link is another exact address than `url` (only the path is shared) is never changed."""
    url, keep_id, pid = job["url"], int(job["served_id"]), int(job["draft_id"])
    rec = {"date": str(ctx.day), "url": url, "fix": "duplicate_draft", "result": "skipped", "detail": "",
           "served_id": keep_id, "draft_id": pid}
    if pid == keep_id or not urlsplit(url).path.strip("/"):
        rec["detail"] = "the kept post or the homepage address: never changed by the engine"
        return rec
    live = fetch_as(busted(url), "Googlebot")
    if why := _live_ok(live):
        rec.update(result="deferred", detail=why)          # not a verdict: tried again next run
        return rec
    served = _served(live.text)
    if keep_id not in served or pid in served:
        rec["detail"] = (f"the live page names post(s) {', '.join(map(str, sorted(served))) or 'none'}, not only the kept post "
                         f"{keep_id}: not changed (the next post listing records the address again)")
        return rec
    state = None
    for kind in ([job["kind"]] if job.get("kind") in ("posts", "pages") else ["posts", "pages"]):
        state = wp.post_state(kind, pid)
        if state and state.get("id") == pid:
            break
        state = None
    if not state:
        rec["detail"] = f"post {pid} not found in WordPress"
        return rec
    if state.get("status") != "publish":
        rec.update(detail=f"post {pid} is already {state.get('status')}: nothing to do", resolved=True)
        return rec
    if norm_url(str(state.get("link") or "")) != norm_url(url):
        rec["detail"] = f"post {pid} is no longer at this address ({state.get('link')}): not changed"
        return rec
    if exact_key(str(state["link"])) != exact_key(url):
        # same path, another exact address (?lang=fr, a www/http variant): the copy can be served there (a
        # translation), so it is no duplicate of this page
        rec["detail"] = f"post {pid} has its own address {state['link']}: not a duplicate of {url}, not changed"
        return rec
    if not apply:
        rec.update(result="planned", detail=f"would set post {pid} to draft; the live page serves post {keep_id}")
        return rec
    before = {k: state.get(k) for k in ("id", "status", "slug", "link", "modified")}
    rec.update(post_id=pid, before={"status": before["status"], "slug": before["slug"]},
               backup=_backup_json(site, {"id": pid, "kind": state["kind"]}, ctx.day, "duplicate_draft", before))
    unsure = ""
    try:
        got = wp.set_status(state["kind"], pid, "draft", url=before["link"] or url)
    except NoAccess:
        raise
    except WriteConflict as exc:   # v20 (C29.A): the shared lock refused it: nothing changed
        rec.update(result="deferred", detail=f"not saved: {str(exc)[:200]}")
        return rec
    except Exception as exc:
        # a save can commit and still fail: look before calling it an error
        try:
            again = wp.post_state(state["kind"], pid)
        except Exception as exc2:
            # the copy may be a draft now: the live re-check (and, if needed, the restore) runs as for a draft
            again, unsure = {"status": "draft"}, f"status change raised {type(exc).__name__}; re-read raised {type(exc2).__name__}"
        got = (again or {}).get("status") or ""
        if got != "draft":
            rec.update(result="error", detail=f"status change failed: {type(exc).__name__}: {str(exc)[:160]}")
            return rec
    if got != "draft":
        rec.update(result="error", detail=f"WordPress answered status {got or 'none'}, not draft; nothing else changed")
        return rec
    rec["after"] = {"status": "unknown" if unsure else "draft"}
    what = (f"post {pid} (the unserved copy) may be a draft now ({unsure}); backup {rec['backup']}" if unsure else
            f"post {pid} (the unserved copy) set to draft; backup {rec['backup']}")
    for wait in (2, 10):      # a second look only when the first cannot be judged (no answer, a challenge)
        time.sleep(wait)
        after = fetch_as(busted(url), "Googlebot")
        if not _live_ok(after) or after.status in (404, 410):
            break
    now = _served(after.text) if not _live_ok(after) else set()
    rec["live_status"] = after.status
    if not _live_ok(after) and keep_id in now:
        if unsure:   # the address is fine either way; the next run reads the copy's status again (duplicate_jobs)
            rec.update(result="unconfirmed", detail=f"{what}; the live page still answers 200 serving post {keep_id}, on a "
                                                    "cache-bypassing fetch; the next run reads the copy's status again")
            return rec
        rec.update(result="live", detail=f"{what}; the live page still answers 200 serving post {keep_id}, on a cache-bypassing fetch")
        return rec
    seen = (_live_ok(after) or f"the live page answered HTTP 200 naming post(s) {', '.join(map(str, sorted(now))) or 'none'}")
    try:
        with restoring():
            back = wp.set_status(state["kind"], pid, before["status"], slug=before["slug"], url=before["link"] or url)
    except NoAccess:
        back = "no access"
    except Exception as exc:
        back = f"{type(exc).__name__}"
    if back == before["status"]:
        # read the copy back: status, slug and link must be the backup's again, or the owner is asked to finish it
        try:
            again = wp.post_state(state["kind"], pid)
            off = [k for k in ("status", "slug", "link") if (again or {}).get(k) != before[k]]
            back = ("restored, but the post was not found when read back" if not again else
                    "restored, but it reads back " + ", ".join(f"{k} {again.get(k)!r} (backup {before[k]!r})" for k in off)
                    if off else "")
        except NoAccess:
            back = "restored, but no access to read it back"
        except Exception as exc:
            back = f"restored, but reading it back raised {type(exc).__name__}"
        if not back:
            rec.update(result="reverted", detail=f"{what}; then {seen}, not the kept post {keep_id}: post {pid} restored to "
                                                 f"{before['status']} at once (slug {before['slug']}), read back matching the backup")
            return rec
    rec.update(result="error", detail=f"{what}; then {seen}; restoring post {pid} to {before['status']} failed ({back})")
    store.add_action(site.domain, f"Set post {pid} back to {before['status']} (slug {before['slug']}) in WordPress: the engine set it "
                     f"to draft as an unserved duplicate of {url}, could not confirm the address afterwards, and its restore "
                     f"failed (backup {rec['backup']})", "fix", ctx.owner, link=url, evidence=seen, when=ctx.day,
                     key=f"duplicate-restore-{site.domain}-{pid}")
    return rec


def duplicate_drafted(ctx: Ctx, site: Site, rec: dict) -> None:
    """After a draft (or a copy found already unpublished): take it off the address's entry in the duplicates file
    and bring the site's duplicate-permalinks action up to date (closed once no duplicate is left)."""
    p = store.data("fixes", f"{site.domain}-duplicates.json")
    doc = store.read_json(p, {}) or {}
    if not isinstance(doc, dict):
        return
    left = []
    for d in doc.get("duplicates") or []:
        if isinstance(d, dict) and norm_url(str(d.get("url") or "")) == norm_url(rec["url"]):
            ids = [i for i in d.get("post_ids") or [] if i != rec["draft_id"]]
            if len(ids) < 2:
                continue
            d = {**d, "post_ids": ids}
        left.append(d)
    store.write_json(p, {**doc, "duplicates": left})
    duplicates_ask(ctx, site, left, f"the unserved copies are drafts now (duplicate_draft, {ctx.day}; backups in "
                                    f"backups/{site.domain}/); no duplicate permalink left")


EDIT_HOLD_DAYS = 3        # a post saved by any engine is left alone this many days (coordination, docs/coordination.md)
# own records that changed a post and passed (or could not be judged by) the live re-check; "saved" after the re-check
# means the change was not on the page, so the edit may be made again
OWN_HELD = ("live", "unverified", "unconfirmed")
# review 2026-12-08: a save whose re-check did not see it yet ("saved") or a save a stopped run left ("saving") is
# still a save of the post: it holds the post too (both ways between the fixer and Tier A, no same-day double save)
OWN_HELD += ("saved", "saving")


def _sibling_hold(site: Site, url: str, day, post_id=None) -> str:
    """Why a sibling engine's recent save of this post makes this fix wait, or "" (no run coordination: never)."""
    co = coord.active()
    if co is None or not url:
        return ""
    for ref in ([str(post_id)] if post_id else []) + [url]:
        d = co.post_recently_edited(site.domain, ref, days=EDIT_HOLD_DAYS, today=day)
        if not d.go:
            return f"held for sibling: {d.reason}; tried again on a later run"
    if post_id:      # v18 (C27.A): the post is claimed for this run's save; record() drops the lease, else it expires
        co.lease(site.domain, "edit", [{"url": url, "post_id": str(post_id)}])
    return ""


def own_edits(site: Site, day, history: list | None = None) -> list[dict]:
    """This engine's saves of the last EDIT_HOLD_DAYS days that changed a post: fixer records that passed or could not
    be judged by the live re-check (duplicate_draft changes another copy's status, not the post), published
    refreshes and merges that saved a keeper (aeo/modules/consolidate.py). [{"date", "fix", "url", "post_id"}]"""
    since = str(day - timedelta(days=EDIT_HOLD_DAYS))
    if history is None:
        history = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
    out = [{"date": str(r.get("date")), "fix": r.get("fix"), "url": r.get("url") or "", "post_id": r.get("post_id")}
           for r in history if isinstance(r, dict) and r.get("result") in OWN_HELD and r.get("fix") != "duplicate_draft"
           and str(r.get("date") or "") >= since]
    for r in (store.read_json(store.data("refresh", f"{site.domain}.json"), {}) or {}).get("items") or []:
        res = r.get("result") if isinstance(r, dict) and isinstance(r.get("result"), dict) else {}
        if r.get("status") == "published" and res.get("saved") is not False and str(res.get("date") or "")[:10] >= since:
            out.append({"date": str(res["date"])[:10], "fix": "refresh", "url": r.get("url") or "", "post_id": r.get("post_id")})
    from .consolidate import keeper_save_days
    for r in store.read_json(store.data("consolidate", f"{site.domain}.json"), []) or []:   # a merge saved the keeper
        k = r.get("keeper") if isinstance(r, dict) and isinstance(r.get("keeper"), dict) else {}
        days = keeper_save_days(r) if k.get("url") else []
        if days and days[-1] >= since:           # its latest save: the merge, its undo or an unmerge
            out.append({"date": days[-1], "fix": "consolidate", "url": k["url"], "post_id": k.get("post_id")})
    return out


def _own_hold(edits: list[dict], url: str, post_id=None) -> str:
    k = norm_url(url or "")
    hit = [e for e in edits if (post_id and e.get("post_id") and str(e["post_id"]) == str(post_id))
           or (k and e.get("url") and norm_url(e["url"]) == k)]
    if not hit:
        return ""
    last = max(hit, key=lambda e: e["date"])
    return (f"held: this engine saved this post on {last['date']} ({last['fix']}); one edit per post in "
            f"{EDIT_HOLD_DAYS} days unless the last one failed its live check")


def journal(site: Site, recs: list[dict], tag: str) -> None:
    """Record saves in data/fixes/<domain>.json as they are sent (v13), tagged with this run's `tag`: a "saving" entry
    just before the request (journal_intent) and the result once it is known. A run that raises or is stopped (a job
    timeout) still leaves the attempt on file, so own_edits holds the post and a retry of the step cannot save it a
    second time; such an entry holds the post for the usual EDIT_HOLD_DAYS only (own_edits reads by date). The run's
    final write replaces its tagged copies with the final records (unjournal), so a save that never went out ("error"
    before the request) holds nothing once the run ends."""
    recs = [dict(r, journal=tag) for r in recs if (r.get("post_id") or r.get("url")) and r.get("result") in COUNTED + ("saving",)]
    if not recs:
        return
    with store.LOCK:
        p = store.data("fixes", f"{site.domain}.json")
        history = store.read_json(p, []) or []
        history = history if isinstance(history, list) else []
        # a result replaces this run's "saving" entry for the same post and fix
        results = [r for r in recs if r.get("result") != "saving"]

        def same(h: dict, r: dict) -> bool:
            return h.get("fix") == r.get("fix") and (
                bool(r.get("post_id")) and str(h.get("post_id")) == str(r["post_id"])
                or norm_url(h.get("url") or "") == norm_url(r.get("url") or ""))
        history = [h for h in history if not (isinstance(h, dict) and h.get("journal") == tag and h.get("result") == "saving"
                                               and any(same(h, r) for r in results))]
        store.write_json(p, history + recs)


def journal_intent(site: Site, day, tag: str, url: str, post_id, fixes) -> None:
    """A "saving" entry per fix for the post about to be saved (journal)."""
    journal(site, [{"date": str(day), "url": url, "post_id": post_id, "fix": f, "result": "saving",
                    "detail": "save about to be sent (journal: replaced by the result when the run ends)"} for f in fixes], tag)


def unjournal(history: list, tag: str) -> list:
    return [r for r in history if not (isinstance(r, dict) and r.get("journal") == tag)]


# ---------------- backups ----------------

def backup_name(post_id, day, kinds) -> str:
    return f"{post_id}-{day}-{'+'.join(kinds)}.html.gz"


def write_backup(site: Site, post_id, day, kinds, raw: str) -> str:
    """The post's content before this run's save, gzip-compressed: backups/<domain>/<id>-<day>-<fix[+fix…]>.html.gz,
    one per post per run naming every fix kind in the save. An earlier backup of the same name (either form) is the
    older copy and stays. Returns its path relative to the store."""
    name = backup_name(post_id, day, kinds)
    p = store.path("backups", site.domain, name)
    plain = p.with_name(name[:-3])
    if not p.exists() and not plain.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(name + ".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8", newline="") as f:
            f.write(raw)
        tmp.replace(p)
    return str((p if p.exists() else plain).relative_to(store.path())).replace("\\", "/")


def read_backup(path) -> str | None:
    """A backup's content, from <name>.html or <name>.html.gz (either may be given); None when neither exists."""
    p = Path(path)
    if not p.is_absolute() and not p.exists():
        p = store.path(str(path))
    cands = [p] + ([p.with_name(p.name[:-3])] if p.name.endswith(".gz") else [p.with_name(p.name + ".gz")])
    for c in cands:
        if c.is_file():
            if c.name.endswith(".gz"):
                with gzip.open(c, "rt", encoding="utf-8", newline="") as f:
                    return f.read()
            return c.read_text(encoding="utf-8")
    return None


# ---------------- one save per post per run ----------------

# the order changes go into one post: link targets first (a new engine link never points at an old address), then
# rel, schema, and the new links last
BATCH_ORDER = ("internal_redirect", "internal_404", "affiliate_rel", "faq_schema", "internal_links")


class Batch:
    """Every change of this run to one post, applied to one fresh copy and saved once."""

    def __init__(self, post: dict):
        self.post = post                    # the copy read this run (kind, id, link, raw)
        self.work = post["raw"]             # that copy with the changes accepted so far
        self.changes: list[dict] = []       # {"fix", "rec", "apply": fn(raw, base) -> (new | None, fields | why), "check": fn(raw, base) -> bool}

    @property
    def base(self) -> str:
        return self.post.get("link") or ""


class Batcher:
    """This run's batches: fresh copies read once per post, the holds (sibling engines, this engine's own last 3 days),
    and how many new saves the daily cap still allows (None: no limit, the helper keeps dates). Batches are keyed by
    the post's kind and id (two items at one address, such as ?lang= translations, never share a batch); an address
    finds its batch by exact_key."""

    def __init__(self, ctx: Ctx, site: Site, wp, apply: bool, keep: bool, room: int | None, edits: list[dict],
                 closed: set[str] = frozenset()):
        self.ctx, self.site, self.wp, self.apply, self.keep, self.room = ctx, site, wp, apply, keep, room
        self.edits, self.closed = edits, set(closed)
        self.batches: dict[str, Batch] = {}
        self.fresh: dict[str, dict | None] = {}
        self.got: dict[str, dict | None] = {}      # prefetched wp.get answers, used once by read()
        self.reads = 0                             # WordPress reads made to plan (the save's own re-read not counted)

    @staticmethod
    def key(post: dict) -> str:
        return f"{post.get('kind')}:{post['id']}" if post.get("id") else "url:" + exact_key(post.get("link") or "")

    def batch_for(self, url: str = "", post: dict | None = None) -> Batch | None:
        """This run's batch for the post (by kind and id when known, else by the exact address)."""
        if post and post.get("id"):
            return self.batches.get(self.key(post))
        k = exact_key(url or (post or {}).get("link") or "")
        return next((b for b in self.batches.values() if exact_key(b.base) == k), None)

    def read(self, url: str, kind: str | None = None, post_id=None, copy: dict | None = None) -> dict | None:
        """The post to plan on (one per post per run; custom permalinks through WordPress.find). `copy`: the corpus's
        entry for it, used as it is when it carries the raw content read from WordPress this run (aeo.corpus: a full
        read, or a post read again because it changed): planning needs no second read, since save_batch reads the post
        again just before the save and replays every change on that copy. A post that already has a batch this run
        comes back as that batch's copy."""
        if b := self.batch_for(url, {"kind": kind, "id": post_id} if kind and post_id else None):
            return b.post
        fk = f"{kind}:{post_id}" if kind and post_id else "url:" + exact_key(url)
        if fk not in self.fresh:
            post = None
            if copy and kind and post_id and isinstance(copy.get("raw"), str) \
                    and norm_url(copy.get("link") or "") == norm_url(url):
                post = {**copy, "kind": kind, "id": post_id}
            elif kind and post_id:
                post = self.got.pop(fk) if fk in self.got else self._get(kind, post_id)
                if post and norm_url(post.get("link") or "") != norm_url(url):
                    post = None
            if post is None:
                self.reads += 1
                post = self.wp.find(url)
            self.fresh[fk] = {**post, "link": post.get("link") or url} if post else None
        post = self.fresh[fk]
        if post and (b := self.batches.get(self.key(post))):
            return b.post
        return post

    def _get(self, kind: str, post_id):
        self.reads += 1
        return self.wp.get(kind, post_id)

    def prefetch(self, posts: list[dict], workers: int, until: float | None = None) -> int:
        """Read, `workers` at a time, the posts the jobs will plan on that the corpus did not read this run (read-only;
        the planning loop is sequential). A read that fails is left to read(), which asks again and reports it as
        before. Returns how many were read."""
        todo = list(dict.fromkeys((p["kind"], p["id"]) for p in posts if p.get("kind") and p.get("id")
                                  and not isinstance(p.get("raw"), str) and f"{p['kind']}:{p['id']}" not in self.fresh
                                  and f"{p['kind']}:{p['id']}" not in self.got))
        if not todo:
            return 0

        def one(ref):
            try:
                return ref, self.wp.get(*ref)
            except Exception:      # NoAccess too: read() asks again in the job's own try, which reports it
                return ref, ...
        got = pmap(one, todo, workers=workers, until=until, clock=time.monotonic, missing=(None, ...)) if until is not None \
            else pmap(one, todo, workers=workers)
        n = 0
        for ref, post in got:
            self.reads += ref is not None
            if ref is not None and post is not ...:
                self.got[f"{ref[0]}:{ref[1]}"] = post
                n += 1
        return n

    def hold(self, url: str, post_id=None) -> str:
        return _sibling_hold(self.site, url, self.ctx.day, post_id) or _own_hold(self.edits, url, post_id)

    def can_open(self, url: str, post: dict | None = None) -> bool:
        return self.batch_for(url, post) is not None or self.room is None or len(self.batches) < self.room

    def working(self, post: dict) -> str:
        b = self.batches.get(self.key(post))
        return b.work if b else post["raw"]

    def has(self, url: str, fix: str, post: dict | None = None) -> bool:
        """Does this run's batch for the post already carry a change of this kind? (one new engine link per post per run)"""
        b = self.batch_for(url, post)
        return bool(b) and any(c["fix"] == fix for c in b.changes)

    def add(self, post: dict, fix: str, rec: dict, apply, check) -> bool:
        """Accept one change into the post's batch: it must apply to the copy as the earlier changes left it."""
        k = self.key(post)
        b = self.batches.get(k) or Batch(post)
        new, fields = apply(b.work, b.base)
        if new is None or new == b.work:
            return False
        b.work = new
        if isinstance(fields, dict):
            rec.update(fields)
        b.changes.append({"fix": fix, "rec": rec, "apply": apply, "check": check})
        self.batches[k] = b
        return True

    def ordered(self) -> list[Batch]:
        return list(self.batches.values())


def save_batch(ctx: Ctx, site: Site, wp, b: Batch, keep: bool, cache=None) -> list[dict]:
    """Save one post's batch: read it again just before the save, replay every change on that copy (a change that no
    longer applies is skipped, never forced), write one backup naming every fix kind, save once, and give every
    change its own record. A save that raised is looked at again: each change must be in the re-read copy for any
    of them to count as saved. Returns the records (a re-check of the live page follows in run)."""
    recs = [c["rec"] for c in b.changes]
    if why := _write_budget_refusal(site, b.base):        # v24: the budget is spent: no re-read, no backup
        for r in recs:
            r.update(result="deferred", detail=f"not saved: {why}", held="write_budget")
        return recs
    post = wp.get(b.post["kind"], b.post["id"]) if b.post.get("id") else None
    if not post or norm_url(post.get("link") or "") != norm_url(b.base):
        for r in recs:
            r.update(result="skipped", detail="the post is no longer published at this address")
        return recs
    # optimistic concurrency (v17, C26.G): the post moved since the plan, or a sibling's feed read again now records a
    # save of it today: wait (deferred, never a verdict) and plan again on a later run
    co = coord.active()
    if co is not None:
        why = co.edited_since_plan(site.domain, post.get("link") or b.base, post.get("id"), str(b.post.get("modified") or ""),
                                   str(post.get("modified") or ""), ctx.day)
        if why:
            for r in recs:
                r.update(result="deferred", detail=why)
            return recs
    raw, applied = post["raw"], []
    base = post.get("link") or b.base
    for c in b.changes:
        new, fields = c["apply"](raw, base)
        if new is None or new == raw:
            c["rec"].update(result="skipped", detail=f"the post changed since it was read this run: {fields or 'nothing to change'}")
            continue
        raw = new
        if isinstance(fields, dict):
            c["rec"].update(fields)
        applied.append(c)
    if not applied:
        return recs
    kinds = list(dict.fromkeys(c["fix"] for c in applied))
    backup = write_backup(site, post["id"], ctx.day, kinds, post["raw"])
    for c in applied:
        c["rec"].update(post_id=post["id"], backup=backup, **({"batch": kinds} if len(applied) > 1 else {}))
    kept = None
    try:
        kept = _save(wp, post, raw, keep)
    except NoAccess:
        raise
    except WriteConflict as exc:   # v20 (C29.A): the post changed since this copy, or the shared lock refused: nothing saved
        for c in applied:
            c["rec"].update(result="deferred", detail=f"not saved: {str(exc)[:200]}")
        return recs
    except Exception as exc:
        try:
            after = wp.get(post["kind"], post["id"])
        except Exception as exc2:      # cannot tell whether the write landed: count it, so the cap holds
            for c in applied:
                c["rec"].update(result="unconfirmed", detail=f"save raised {type(exc).__name__}; re-read raised {type(exc2).__name__}")
            return recs
        if not (after and all(c["check"](after["raw"], base) for c in applied)):
            for c in applied:
                c["rec"].update(result="error", detail=f"save failed: {type(exc).__name__}: {str(exc)[:160]}")
            return recs
    at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    receipt = getattr(wp, "last_write_receipt", None)
    if not isinstance(receipt, dict) or receipt.get("op") != "save" or str(receipt.get("post_id")) != str(post["id"]):
        receipt = {}
    identity = {k: receipt[k] for k in ("request_id", "op_id") if receipt.get(k)}
    for c in applied:
        c["rec"].update(identity)
        c["rec"].update(result="saved", detail=c["rec"].get("done", c["rec"].get("detail", "")) + _date_note(keep, kept),
                        kept_modified=kept, at=at)
        c["rec"].pop("done", None)
    if cache is not None:
        cache.update(post, raw, post_summary)
    return recs


# ---------------- internal_links: where the link goes ----------------

STRONG = 0.20             # TF-IDF cosine of a source's paragraphs to the target from which a two-word name may be linked
RELATED_MIN = 0.30        # ...and from which a Related line may be added when no anchor phrase is anywhere
RELATED_PER_DAY = 3       # Related lines per site per day; never more than one in a post, ever
RELATED_PER_DAY_LOW_SHARE = 10   # ...on a site Google indexes under links.LOW_SHARE of (engine v8)
MAX_LINKS_PER_RUN_LOW_SHARE = 20  # link jobs per run there: the plan holds only targets a post can carry


def link_budget(site: Site) -> tuple[int, int]:
    """(link jobs per run, Related lines per day) for the site: more where Google indexes under half of it (the plan
    there is checked against the corpus, so a job is rarely a skip). The per-post limits never change."""
    from .links import low_share
    if low_share(site.domain):
        return MAX_LINKS_PER_RUN_LOW_SHARE, RELATED_PER_DAY_LOW_SHARE
    return MAX_LINKS_PER_RUN, RELATED_PER_DAY


class Relevance:
    """TF-IDF over the corpus's linkable paragraphs: how close a source post and each of its paragraphs are to a target."""

    def __init__(self, corpus: dict[str, dict]):
        self.tf = TfIdf({k: " ".join(e.get("paras") or []) for k, e in corpus.items()})
        self.targets: dict[str, dict] = {}

    def target(self, key: str, entry: dict | None, title: str, anchors: list[str]) -> dict:
        if key not in self.targets:
            extra = Counter()
            for _ in range(3):                      # the target's own name weighs more than its body
                extra.update(content_stems(" ".join([title, *anchors])))
            self.targets[key] = self.tf.vector(" ".join((entry or {}).get("paras") or []), extra)
        return self.targets[key]

    def source(self, key: str, tvec: dict) -> float:
        return TfIdf.cosine(self.tf.vectors.get(key) or {}, tvec)

    def paragraph(self, tvec: dict):
        return lambda text: TfIdf.cosine(self.tf.vector(text), tvec)


def _stem_flat(entry: dict) -> str:
    if "sflat" not in entry:
        entry["sflat"] = " " + " | ".join(" ".join(stems(p)) for p in entry.get("paras") or []) + " "
    return entry["sflat"]


def _may_hold(entry: dict, phrases: list[str], stem_phrases: list[str], pair_phrases: list[str]) -> bool:
    """Cheap look at the cached text: could link_in find something here?"""
    flat, sflat = entry.get("flat") or "", None
    if any(ph in flat for ph in phrases):
        return True
    for ph in stem_phrases + pair_phrases:
        sflat = sflat or _stem_flat(entry)
        if f" {ph} " in sflat:
            return True
    return False


def _links_target(entry: dict, target: str) -> bool:
    tk = norm_url(target)
    return any(norm_url(l.get("href") or "") == tk for l in entry.get("links") or [])


def _engine_count(entry: dict) -> int:
    return sum(1 for l in entry.get("links") or [] if LINK_MARK in (l.get("cls") or "").split())


def link_change(target: str, anchors, context, pairs, score, how: str, title: str):
    """The change one engine link makes (re-applied to the copy read just before the save)."""
    def apply(raw: str, base: str):
        if how == "related":
            hit = related_line(raw, target, title, base, score)
            return (hit[0], {"anchor": hit[1]}) if hit else (None, "no top-level paragraph left for the Related line")
        hit = link_in(raw, target, anchors, base, context, pairs if how == "pair" else (), score, stemmed=how != "exact")
        return (hit[0], {"anchor": hit[1], "how": hit[2]}) if hit else (None, "no anchor phrase left in a linkable paragraph")
    return apply, (lambda raw, base: links_to(raw, target, base))


def link_job(ctx: Ctx, site: Site, job: dict, corpus: dict | None, rank, b: Batcher, rel: Relevance | None = None,
             related: dict | None = None) -> dict:
    """internal_links: one contextual link to the target from a post where an anchor already reads naturally.

    With `corpus` any published post can carry it: the planner's sources first, then the rest by relevance to the
    target (TF-IDF over the cached paragraphs) and search value. The cached text says where to look; the link is
    made in a fresh copy (Batcher.read) and goes into that post's one save of the run. An anchor as written comes
    first, then another word form of it, then (in a strongly related source) a two-word name of the target. When no
    source has any of them, `related` (the day's room for Related lines) lets one "Related: <title>" line go after the
    most relevant paragraph of the most related source. A post held for a sibling engine or saved by this engine
    in the last 3 days is passed over (the job is deferred, not parked)."""
    target = job["target"]
    tk = norm_url(target)
    rec = {"date": str(ctx.day), "url": "", "target": target, "fix": "internal_links", "result": "skipped", "detail": "",
           "anchors_sig": anchors_sig(job["anchors"])}
    # v25 (C36): the one write gate (allocation.writable): churn, the holdout (measured on the target), one kind per
    # page, a noindexed or moved target
    if why := allocation.writable(site.domain, "internal_links", target, ctx.day):
        rec["detail"] = f"target not linked: {why}"
        return rec
    anchors = [a for a in job["anchors"] if a.strip()]
    phrases = [" ".join(a.lower().split()) for a in anchors]
    hinted = [norm_url(u) for u in job["sources"]]
    tentry = (corpus or {}).get(tk)
    title = _plain(TAG.sub(" ", html.unescape(job.get("title") or ((tentry or {}).get("post") or {}).get("title") or "")))
    tvec = rel.target(tk, tentry, title, anchors) if rel else None
    pairs = bigrams(anchors + [title], title, [html.unescape(e["post"].get("title") or "") for k, e in (corpus or {}).items()
                                               if k != tk]) if rel else []
    stem_phrases = [" ".join(stems(a)) for a in anchors if len(a.split()) >= 2] if rel else []
    pair_stems = [" ".join(stems(p)) for p in pairs]
    if corpus is None:
        order = list(dict.fromkeys(hinted))
        urls = {norm_url(u): u for u in job["sources"]}
        scores = {}
    else:
        scores = {k: rel.source(k, tvec) for k in corpus} if rel else {}
        hint_set = set(hinted)
        rest = sorted((k for k in corpus if k not in hint_set),
                      key=lambda k: -(scores.get(k, 0.0) * (1 + math.log1p(max(rank(k) if rank else 0.0, 0.0)))
                                      if rel else (rank(k) if rank else 0.0)))
        order = list(dict.fromkeys(hinted + rest))
        urls = {**{norm_url(u): u for u in job["sources"]}, **{k: corpus[k]["post"]["link"] for k in corpus}}
    why, busy, looked = [], False, 0
    for key in order:
        if key == tk:
            continue
        hint = key in hinted
        src = urls.get(key, key)
        entry = (corpus or {}).get(key)
        strong = bool(rel) and scores.get(key, 0.0) >= STRONG
        if corpus is not None:
            if entry is None:
                if hint:
                    why.append(f"{urlsplit(src).path}: not a published post or page")
                continue
            if _links_target(entry, target) or _engine_count(entry) >= MAX_ENGINE_LINKS_PER_POST:
                if hint:
                    why.append(f"{urlsplit(src).path}: already links to it or has {MAX_ENGINE_LINKS_PER_POST} engine links")
                continue
            if not _may_hold(entry, phrases, stem_phrases, pair_stems if strong else []):
                if hint:
                    why.append(f"{urlsplit(src).path}: no anchor phrase in its text")
                continue
        if gate := allocation.writable(site.domain, "internal_links", src, ctx.day, target=target):   # v25 (C36)
            if hint:
                why.append(f"{urlsplit(src).path}: {gate[:160]}")
            continue
        if key in b.closed or b.has(src, "internal_links", (entry or {}).get("post")):
            busy = True
            why.append(f"{urlsplit(src).path}: already takes an engine link this run")
            continue
        pid = (entry or {}).get("post", {}).get("id")
        if held := b.hold(src, pid):
            busy = True           # a wait, not a verdict on the wording: the job is deferred and tried again
            why.append(f"{urlsplit(src).path}: {held}")
            continue
        p = (entry or {}).get("post") or {}
        post = b.read(src, p.get("kind"), p.get("id"), copy=p)
        if not post:
            why.append(f"{urlsplit(src).path}: no WordPress post or page at this URL")
            continue
        looked += 1
        if pid is None and (held := b.hold(src, post.get("id"))):
            busy = True
            why.append(f"{urlsplit(src).path}: {held}")
            continue
        work = b.working(post)
        if links_to(work, target, src):
            if hint or corpus is None:
                why.append(f"{urlsplit(src).path}: already links to it")
            continue
        if engine_links(work) >= MAX_ENGINE_LINKS_PER_POST:
            if hint or corpus is None:
                why.append(f"{urlsplit(src).path}: already has {MAX_ENGINE_LINKS_PER_POST} engine links")
            continue
        score = rel.paragraph(tvec) if rel else None
        hit = link_in(work, target, anchors, src, job.get("context"), pairs if strong else (), score, stemmed=bool(rel))
        if not hit:
            if hint or corpus is None:
                why.append(f"{urlsplit(src).path}: no paragraph with an anchor phrase")
            continue
        if not b.can_open(src, post):
            busy = True
            why.append(f"{urlsplit(src).path}: the day's date-moving saves are used up (non_substantive_daily_cap)")
            continue
        apply, check = link_change(target, anchors, job.get("context"), pairs, score, hit[2], title)
        if not b.add(post, "internal_links", rec, apply, check):
            why.append(f"{urlsplit(src).path}: the link did not apply to the post as this run's other changes left it")
            continue
        rec.update(url=post["link"], anchor=hit[1], how=hit[2])
        rec.update(result="planned", detail=f'would link "{hit[1]}" → {target} in post {post["id"]}'
                   + ("" if hit[2] == "exact" else f" ({'another word form of an anchor' if hit[2] == 'stem' else 'a two-word name of the target'})"),
                   done=f'"{hit[1]}" → {target}')
        return rec
    wait = ""     # a Related line fits a post, but the day's budget for it is spent: a wait, not a verdict
    # why no Related line went in (v14, C24.K): the evidence for or against RELATED_MIN, never a reason to lower it
    refused: Counter = Counter()
    if related is not None and rel and corpus is not None and title:
        for key in sorted((k for k in corpus if k != tk and scores.get(k, 0.0) >= RELATED_MIN), key=lambda k: -scores[k]):
            entry = corpus[key]
            p = entry["post"]
            if key in related["used"] or str(p.get("id")) in related["used"] or key in b.closed \
                    or b.has(p["link"], "internal_links", p):
                refused["taken this run"] += 1
                continue
            if _links_target(entry, target) or _engine_count(entry) >= MAX_ENGINE_LINKS_PER_POST:
                refused["links it already or is full"] += 1
                continue
            if b.hold(p["link"], p.get("id")):
                refused["held"] += 1
                continue
            if related.get("left", 0) <= 0:
                wait = f"today's Related lines are used up ({urlsplit(p['link']).path} could take one)"
                break
            if not b.can_open(p["link"], p):
                wait = (f"the day's date-moving saves are used up (non_substantive_daily_cap; {urlsplit(p['link']).path} "
                        f"could take a Related line)")
                break
            post = b.read(p["link"], p.get("kind"), p.get("id"), copy=p)
            if not post or RELATED_MARK in b.working(post):
                refused["unreadable or has a Related line"] += 1
                continue
            score = rel.paragraph(tvec)
            apply, check = link_change(target, anchors, None, (), score, "related", title)
            if not b.add(post, "internal_links", rec, apply, check):
                refused["no top-level paragraph to follow"] += 1
                continue
            rec.update(url=post["link"], how="related")
            related["left"] -= 1
            related["used"].update({key, str(post["id"])})
            rec.update(result="planned", detail=f'would add "Related: {rec["anchor"]}" → {target} in post {post["id"]} '
                                                f'(no anchor phrase in any post; relevance {scores[key]:.2f})',
                       done=f'"Related: {rec["anchor"]}" → {target} (no anchor phrase in any post)')
            return rec
    if corpus is not None:
        if related is not None and rel and not wait:
            why.append(related_note(refused, max((scores.get(k, 0.0) for k in corpus if k != tk), default=0.0), title))
            if not refused and not busy:
                # no anchor phrase anywhere and no post at RELATED_MIN: a verdict on the corpus, not on the anchors'
                # wording. The closest posts' text is kept (and the published set, by the caller) to park the target
                near = sorted((k for k in corpus if k != tk), key=lambda k: -scores.get(k, 0.0))[:RELATED_NEAR]
                rec["related_verdict"] = {"best": round(max((scores.get(k, 0.0) for k in near), default=0.0), 2),
                                          "near": {k: paras_hash(corpus[k]) for k in near}}
        why.insert(0, f"no published post has an anchor phrase in a linkable paragraph "
                      f"({len(corpus)} posts searched, {looked} read again)")
    if wait:
        why.insert(0, f"waiting: {wait}; tried again next run")
        busy = True
    rec["detail"] = "; ".join(why) or "no sources"
    if busy:
        rec["result"] = "deferred"   # a source was busy, not unusable: try again next run, do not park the target
    return rec


def related_note(refused: Counter, best: float, title: str) -> str:
    """Why a skipped link job got no Related line (v14, C24.K): how many posts reached RELATED_MIN and what refused
    each, and the best relevance any post had. The evidence for tuning RELATED_MIN, which stays as it is."""
    return (f"Related line: {sum(refused.values())} post(s) at relevance {RELATED_MIN:.2f}+"
            + (f" ({', '.join(f'{k} {v}' for k, v in refused.most_common())})" if refused else "")
            + f"; best relevance {best:.2f}" + ("" if title else "; the target has no title"))


def link_one(ctx: Ctx, site: Site, wp: WordPress, job: dict, apply: bool, touched: set[str],
             corpus: dict[str, dict] | None = None, rank=None, keep: bool = False) -> dict:
    """internal_links on its own (one job, one save): link_job, then, with `apply`, save_batch. `touched`: posts that
    take no edit this run."""
    edits = own_edits(site, ctx.day) if apply or store.data("fixes", f"{site.domain}.json").exists() else []
    b = Batcher(ctx, site, wp, apply, keep, None, edits, closed=touched)
    rec = link_job(ctx, site, job, corpus, rank, b, Relevance(corpus) if corpus else None)
    if rec["result"] != "planned":
        return rec
    if not apply:
        rec.pop("done", None)
        return rec
    for batch in b.ordered():
        save_batch(ctx, site, wp, batch, keep)
    if rec["result"] == "planned":
        rec.pop("done", None)
    return rec


def _save(wp: WordPress, post: dict, new: str, keep: bool) -> bool:
    """Save the post; with `keep` (non-substantive fix, helper installed) ask WordPress to keep its modified date.
    Returns whether the date stayed: the date WordPress reports for this save is trusted over the helper's ping.
    Without `keep` this is the plain three-argument save."""
    if not keep:
        wp.save(post["kind"], post["id"], new)
        return False
    wp.save(post["kind"], post["id"], new, keep_modified=True)
    after = getattr(wp, "last_modified", None)
    return not (after and post.get("modified") and after != post["modified"])


def _date_note(keep: bool, kept: bool | None) -> str:
    if kept:
        return ""
    if kept is None:
        return "; modified date not confirmed"
    return ("; modified date moved although the helper was asked to keep it" if keep
            else "; modified date moved (AEO helper not installed)")


HIDDEN_FAQ = "FAQPage is in the post but not on the live page (something strips it when the page is shown); not changed"


def busted(url: str) -> str:
    """The address with a one-off query parameter (wp.nocache), so a page cache or CDN answers from WordPress."""
    base = url.split("#")[0]
    return base + ("&" if urlsplit(base).query else "?") + urlencode(nocache())


def unbusted(url: str) -> str:
    """The address without busted's one-off parameter (a redirect may carry the query string over)."""
    parts = urlsplit(url)
    if "aeo_nc=" not in parts.query:
        return url
    q = "&".join(x for x in parts.query.split("&") if not x.startswith("aeo_nc="))
    return parts._replace(query=q).geturl()


def _live_ok(live) -> str:
    """Why this fetch of a live page cannot be judged, or "" when it can (HTTP 200, no bot challenge)."""
    if live.error or not live.status:
        return f"live page not fetched ({live.error or 'no answer'})"
    if is_challenge(live.status, live.headers, live.text):
        return f"live page answered a bot challenge (HTTP {live.status}), not checked"
    if live.status != 200:
        return f"live page answered HTTP {live.status}, not checked"
    return ""


def _kept(keep: bool, before: str | None, wp) -> bool | None:
    """Did the modified date stay? The date WordPress reports for the save is trusted over the helper's ping."""
    if not keep:
        return False
    after = getattr(wp, "last_modified", None)
    return not (after and before and after != before)


def _backup_json(site: Site, post: dict, day, fix: str, payload: dict) -> str:
    backup = store.path("backups", site.domain, f"{post['id']}-{day}-{fix}.json")
    if not backup.exists():
        store.write_json(backup, {"post_id": post["id"], "kind": post.get("kind"), **payload})
    return str(backup.relative_to(store.path())).replace("\\", "/")


def meta_one(ctx: Ctx, site: Site, wp: WordPress, job: dict, apply: bool, keep: bool = False) -> dict:
    """meta_trim: shorten a hand-set meta description over DESC_MAX characters (trim_description), only when the SEO
    plugin's field holds exactly the text the page serves (so it is not the plugin's template or excerpt), through
    the helper with keep_modified. The post and the field are read just before the save."""
    url = job["url"]
    rec = {"date": str(ctx.day), "url": url, "fix": "meta_trim", "result": "skipped", "detail": ""}
    post = wp.find(url)
    if not post:
        rec["detail"] = "no published post/page with this URL"
        return rec
    read = getattr(wp, "get_seo_meta", None)
    cur = read(post["kind"], post["id"]) if read else None
    if cur is None:
        rec["detail"] = "the SEO fields cannot be read here (the AEO helper with seo_meta and Yoast or Rank Math are needed)"
        return rec
    desc = str(cur.get("description") or "")
    if not desc.strip():
        rec["detail"] = "no hand-set description: the page shows the SEO plugin's template or the excerpt"
        return rec
    if html.unescape(desc) != desc or "<" in desc or TEMPLATE_VAR.search(desc) or re.search(r"%[0-9a-f]{2}", desc, re.I):
        rec["detail"] = "the description holds markup, HTML entities or template variables; left to the owner"
        return rec
    if len(_plain(desc)) <= DESC_MAX:
        rec["detail"] = f"the description is already {len(_plain(desc))} characters"
        return rec
    live = fetch_as(busted(url), "Googlebot")
    via = ""
    if why := _live_ok(live):
        if not walled(live):
            rec.update(result="deferred", detail=why)      # not a verdict on the page: tried again next run
            return rec
        # v15 (C25.7): walled for this runner (plantastichaven's 403) every run, so a deferral was forever. The
        # crawler's own recent read of the page says what it serves; without one the skip waits like any other
        served = job.get("served") or {}
        since = str(ctx.day - timedelta(days=SERVED_FRESH_DAYS))
        if served.get("status") != 200 or str(served.get("checked") or "") < since:
            rec["detail"] = (f"{why}; no crawl of the page in the last {SERVED_FRESH_DAYS} days to compare the served "
                             f"description with: not changed (tried again after {RETRY_SKIPPED_AFTER_DAYS} days)")
            return rec
        shown, via = served.get("meta_description"), (f" (the live page is walled for this runner: compared with the "
                                                      f"crawl of {served.get('checked')})")
    else:
        shown = parse(url, live.text).meta_description
    if _plain(shown) != _plain(desc):
        rec["detail"] = ("the page serves another description than the SEO field holds (template output or another plugin); "
                         "not changed" + via)
        return rec
    new = trim_description(desc)
    if not new:
        rec["detail"] = f"no sentence or clause end between {DESC_FLOOR} and {DESC_CUT} characters; left to the owner"
        return rec
    rec.update(before={"description": desc}, after={"description": new})
    what = f"meta description cut from {len(_plain(desc))} to {len(new)} characters at a sentence or clause end"
    if not apply:
        rec.update(result="planned", detail=f"would cut the meta description of post {post['id']} from {len(_plain(desc))} to {len(new)} characters")
        return rec
    rec["backup"] = _backup_json(site, post, ctx.day, "meta_trim", {"seo_meta": cur})
    rec["post_id"], rec["kind"] = post["id"], post["kind"]
    try:
        ok = wp.set_seo_meta(post["kind"], post["id"], description=new, keep_modified=True)
    except NoAccess:
        raise
    except WriteConflict as exc:   # the owner's limits or the shared lock refused it: nothing sent, a later run tries
        rec.update(result="deferred", detail=f"not saved: {str(exc)[:200]}")
        return rec
    except Exception as exc:
        # a save can commit and still fail: look before calling it an error
        try:
            again = read(post["kind"], post["id"])
        except Exception as exc2:
            rec.update(result="unconfirmed", detail=f"save raised {type(exc).__name__}; re-read raised {type(exc2).__name__}")
            return rec
        ok = bool(again) and _plain(again.get("description")) == new
        if not ok:
            rec.update(result="error", detail=f"save failed: {type(exc).__name__}: {str(exc)[:160]}")
            return rec
    if not ok:
        rec.update(result="error", detail="WordPress did not store the shortened description (refused, or its answer did not show it)")
        return rec
    kept = _kept(keep, post.get("modified"), wp)
    rec.update(result="saved", detail=what + via + _date_note(keep, kept), kept_modified=kept)
    return rec


def verify_redirect(href: str, site: Site) -> tuple[str | None, str]:
    """(final address, "") when `href` still redirects, within the site, to a page that answers 200 and names itself
    as canonical; (None, why) otherwise. A fresh GET as Googlebot, so a stale crawl is never trusted."""
    own = site.domain.lower().removeprefix("www.")
    first = fetch_as(href, "Googlebot", follow=False)
    if first.error or not first.status:
        return None, f"the address was not fetched ({first.error or 'no answer'})"
    if first.status not in REDIRECT_KEPT:
        return None, f"the address answers HTTP {first.status}, not a permanent redirect"
    f = fetch_as(href, "Googlebot")
    if why := _live_ok(f):
        return None, why.replace("live page", "the address")
    final = (f.final_url or "").split("#")[0]
    if not f.redirects or not final or exact_key(final) == exact_key(href):
        return None, "no longer redirects"
    if (urlsplit(final).hostname or "").lower().removeprefix("www.") != own or urlsplit(final).scheme != "https":
        return None, f"redirects off the site's https address ({final})"
    if urlsplit(final).query:
        return None, f"the final address has a query string ({final})"
    if not urlsplit(final).path.strip("/"):
        return None, "redirects to the homepage (a removed page: left for the owner, never hard-coded)"
    canon = parse(final, f.text).canonical
    if not canon or exact_key(canon) != exact_key(final):
        return None, f"the final page's canonical is not itself ({canon or 'none'})"
    return final, ""


# ---------------- internal_redirect and internal_404: one pass over every post's links ----------------

LINK_WORKERS = 4          # requests at once to the site while its links are resolved
MAX_RESOLVE = 400         # addresses resolved per site per run (never checked, then longest ago, first); a 200 is
                          # remembered 7 days, any other answer the same day (aeo.corpus)
# addresses that are no page: uploads, feeds, the REST API, admin, files
NOT_A_PAGE = re.compile(r"/(wp-content|wp-admin|wp-includes|wp-json|feed|xmlrpc\.php|cdn-cgi|wp-login\.php)(/|$)|"
                        r"\.(jpe?g|png|gif|webp|avif|svg|ico|pdf|zip|mp4|mp3|webm|css|js|xml|txt|csv|docx?|xlsx?)$", re.I)
DEAD = (404, 410)


def _own_host(site: Site, url: str) -> bool:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.") == site.domain.lower().removeprefix("www.")


def link_addresses(site: Site, corpus: dict[str, dict], published: set[str]) -> dict[str, str]:
    """exact key -> address of every internal link in running text across the corpus that may need a fix: not a
    published post's own address (those answer 200), not the homepage, no query string, no file or feed."""
    out: dict[str, str] = {}
    for e in corpus.values():
        for l in e.get("links") or []:
            h = l.get("href") or ""
            if not l.get("prose") or not h or not _own_host(site, h):
                continue
            k = exact_key(h)
            parts = urlsplit(h)
            if k in published or k in out or parts.query or not parts.path.strip("/") or NOT_A_PAGE.search(parts.path):
                continue
            out[k] = h
    return out


def link_workers(site: Site) -> int:
    """Requests at once to the site: LINK_WORKERS, never more than the site's own concurrency (a slow server has 2)."""
    return max(1, min(LINK_WORKERS, int(site.concurrency or 1)))


def resolve(hrefs: list[str], workers: int = LINK_WORKERS, until: float | None = None, stats: dict | None = None) -> dict[str, dict]:
    """exact key -> {"status", "location"} for each address, as Googlebot, `workers` at a time: a HEAD without
    following redirects, a GET when the HEAD is refused or fails, and a GET past page caches (busted) to confirm a
    404/410 (a HEAD or a cached copy can be wrong). A challenge or no answer leaves the address out (unknown:
    nothing is changed for it). With `until` (fixer time) no address is started after it: those are left out too,
    not remembered, so the next run asks them first; `stats["skipped"]` counts them."""
    def one(h: str):
        f = fetch_as(h, "Googlebot", head=True, follow=False, timeout=15, tries=2)
        if f.error or not f.status or f.status in (400, 403, 405, 429, 501) or is_challenge(f.status, f.headers, f.text):
            f = fetch_as(h, "Googlebot", follow=False, timeout=15, tries=2)
        if f.error or not f.status or is_challenge(f.status, f.headers, f.text):
            return h, None
        loc = f.headers.get("location") if 300 <= f.status < 400 else None
        res = {"status": f.status, "location": urljoin(h, loc) if loc else None}
        if f.status in DEAD:
            g = fetch_as(busted(h), "Googlebot", timeout=15, tries=2)
            if g.error or not g.status or is_challenge(g.status, g.headers, g.text):
                return h, None
            if g.status not in DEAD:
                res = {"status": g.status, "location": None, "head_said": f.status}
        return h, res
    got = pmap(one, hrefs, workers=workers, until=until, clock=time.monotonic, missing=(None, None)) if until is not None \
        else pmap(one, hrefs, workers=workers)
    if stats is not None:
        stats["skipped"] = sum(1 for h, _ in got if h is None)
    return {exact_key(h): r for h, r in got if h and r}


def check_final(site: Site, href: str, published: set[str]) -> tuple[str | None, str]:
    """(final address, "") when the redirecting `href`, followed, ends within the site at a published post or page that
    answers 200 and names itself as canonical (the same rules as verify_redirect); (None, why) otherwise. Fetched past
    page caches (busted), so a cached redirect or final page is never trusted."""
    f = fetch_as(busted(href), "Googlebot")
    if why := _live_ok(f):
        return None, why.replace("live page", "the address")
    final = unbusted((f.final_url or href).split("#")[0])
    if not f.redirects or exact_key(final) == exact_key(href):
        return None, "no longer redirects"
    if not _own_host(site, final) or urlsplit(final).scheme != "https":
        return None, f"redirects off the site's https address ({final})"
    if urlsplit(final).query:
        return None, f"the final address has a query string ({final})"
    if not urlsplit(final).path.strip("/"):
        return None, "redirects to the homepage (a removed page: left for the owner, never hard-coded)"
    canon = parse(final, f.text).canonical
    if not canon or exact_key(canon) != exact_key(final):
        return None, f"the final page's canonical is not itself ({canon or 'none'})"
    if exact_key(final) not in published:
        return None, "the final address is not a published post or page"
    return final, ""


def _changed_before(history: list[dict]) -> dict[str, dict[str, str]]:
    """post id -> {exact key of a link this engine changed in it: the day}, from internal_redirect / internal_404 saves
    (newer records list `changed`; older internal_redirect records only their `redirects` map)."""
    out: dict[str, dict[str, str]] = {}
    for r in history:
        if not isinstance(r, dict) or r.get("fix") not in ("internal_redirect", "internal_404") or r.get("result") not in APPLIED:
            continue
        if not r.get("post_id"):
            continue
        keys = r.get("changed") if isinstance(r.get("changed"), list) else list((r.get("redirects") or {}).keys())
        for h in keys:
            out.setdefault(str(r["post_id"]), {})[exact_key(urljoin(r.get("url") or "", h))] = str(r.get("date") or "")
    return out


def _reported(history: list[dict]) -> set[tuple[str, str]]:
    return {(str(r.get("post_id")), exact_key(r.get("href") or "")) for r in history
            if isinstance(r, dict) and r.get("result") == "info" and r.get("href")}


def sitemap_norms(site: Site) -> set[str] | None:
    """norm_url keys of the site's sitemap as the crawler last read it (data/crawl), or None when it was not read whole."""
    state = store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}
    urls = state.get("sitemap_urls") if isinstance(state, dict) else None
    if not urls or not isinstance(urls, list) or state.get("sitemap_complete") is False:
        return None
    return {norm_url(u) for u in urls if isinstance(u, str)}


# check_final answers that hold while the address's 301/308 is remembered (aeo.corpus, REDIRECT_DAYS), once two runs gave
# the same one: each only keeps a link as it is, never makes a change; an answer that lets a link change is fetched again
# on every run. "the final address is not a published post or page" is never remembered: it rests on this run's post list.
FINAL_KEPT = ("redirects off the site", "the final address has a query string", "redirects to the homepage",
              "the final page's canonical is not itself")


def _finals(site: Site, cands: list[tuple[str, str, list[str]]], addresses: dict[str, str], published: set[str],
            until: float | None = None, known: dict[str, str] | None = None,
            cap: int | None = None) -> tuple[dict[str, tuple[str | None, str]], int]:
    """check_final for the redirecting addresses of the posts that can take an internal_redirect job, only as far as
    the run can use them. `cands`: (corpus key, link, redirect keys), in corpus key order; `known`: exact key -> a
    remembered FINAL_KEPT answer (not fetched). Posts go by how many links they could fix at most (their redirect keys
    without a known answer), a few at a time; it stops when max_fixes_per_run posts have a fix and no post left could
    rank above the last of them (more links, or as many and earlier in corpus order: the order the cap keeps), so the
    jobs kept are the ones fetching every address would keep; or at `until`. Returns (exact key -> (final, why),
    redirecting addresses left unchecked). Until engine v12 every redirect was fetched every run: 230 on
    mysticaldigits.com on 2026-12-09, for 10 jobs."""
    cap = max(1, min(int(site.max_fixes_per_run or 1), cap if cap is not None else 10 ** 6))   # v25: the run's slots
    workers = link_workers(site)
    known = known or {}
    finals: dict[str, tuple[str | None, str]] = {k: (None, why) for k, why in known.items()}
    bound = lambda c: sum(1 for k in c[1][2] if k not in known)
    order = sorted(enumerate(cands), key=lambda c: -bound(c))          # stable: corpus key order among equals
    ranked: list[tuple[int, int]] = []                                  # (-fixable, corpus position) of posts with a fix
    i, stopped = 0, False
    while i < len(order) and not stopped:
        if len(ranked) >= cap:
            worst = sorted(ranked)[cap - 1]
            if (-bound(order[i]), order[i][0]) > worst:
                break
        wave, need = [], []
        while i < len(order) and (not wave or len(need) < 2 * workers):
            wave.append(order[i])
            need += [k for k in order[i][1][2] if k not in finals and k not in need]
            i += 1
        if until is not None:
            got = pmap(lambda k: check_final(site, addresses[k], published), need, workers=workers, until=until,
                       clock=time.monotonic)
        else:
            got = pmap(lambda k: check_final(site, addresses[k], published), need, workers=workers)
        for k, r in zip(need, got):
            if r is not None:
                finals[k] = r
            else:
                stopped = True
        for pos, (_, link, keys) in wave:
            n = sum(1 for k in keys if k in finals and finals[k][0] and exact_key(finals[k][0]) not in (k, exact_key(link)))
            if n:
                ranked.append((-n, pos))
    every = {k for _, _, keys in cands for k in keys}
    return finals, len(every - set(finals))


def crawler_answers(site: Site, day) -> dict[str, dict]:
    """exact key -> {"status", "location"} of the internal hrefs the crawler asked (data/crawl/<domain>-redirects.json,
    per-link `checked`) that answered a redirect (301/308) within aeo.corpus REDIRECT_DAYS (v26, C37.D: the crawler
    asks an href again every LINK_RECHECK_DAYS) or 404/410 today (C36.H). A check dated after `day` never counts."""
    from ..corpus import REDIRECT_DAYS
    since = str(date.fromisoformat(str(day)[:10]) - timedelta(days=REDIRECT_DAYS))
    data = store.read_json(store.data("crawl", f"{site.domain}-redirects.json"), None)
    if not isinstance(data, dict):
        return {}
    out: dict[str, dict] = {}
    for link in data.get("links") or []:
        seen = str(link.get("checked") or "")[:10] if isinstance(link, dict) else ""
        if not isinstance(link, dict) or not seen or seen > str(day) or not link.get("href"):
            continue
        st = link.get("status")
        if st in REDIRECT_KEPT and link.get("location") and seen >= since or st in DEAD and seen == str(day):
            href = urljoin(str(link.get("source") or ""), html.unescape(str(link["href"])).strip()).split("#")[0]
            out[exact_key(href)] = {"status": st, "location": urljoin(href, str(link.get("location") or "")) or None}
    return out


def link_pass(ctx: Ctx, site: Site, corpus: dict[str, dict], cache, allowed, history: list[dict],
              sitemap: set[str] | None = ..., hold=None, until: float | None = None,
              cap: int | None = None) -> tuple[list[dict], list[dict], dict]:
    """internal_redirect and internal_404 jobs for every post, from one resolution of every distinct internal address
    the corpus links to in running text. Returns (jobs, info records, stats).

    A redirect (301/308 on the site) is fixed when its target ends at a published, self-canonical 200 page. A link to a
    404/410 is pointed at the one published post with the same slug, or else unlinked (the anchor text stays). A link
    this engine already changed in a post that is in the post again (a plugin such as Link Whisper puts its keyword
    links back) is left alone from then on, and reported once as an info record naming the link.

    A 404 is pointed elsewhere only at a page in the site's sitemap (`sitemap`: norm_url keys, default data/crawl) that
    can carry links (`corpus`: not rejected by Google, not a utility page). With one such same-slug post not usable,
    or the sitemap unknown, the link is left alone; with none, it is unlinked.

    Addresses are resolved never-checked first, then by the day each was last resolved (any answer), at most
    MAX_RESOLVE per run, so a site with more addresses is covered over several runs; a remembered answer (aeo.corpus:
    a 200 for 7 days, a 301/308 for 3, anything else the same day) stands in for a request.

    `hold(url, post_id) -> str`: a post it names (saved lately by this engine or a sibling) takes no job and its links'
    final pages are not fetched (stats "held_posts"). `until` (fixer time): no address resolved and no final page
    fetched after it; what is left is asked first next run (stats "left", "finals_left") and a post whose final pages
    were not all looked at takes no internal_redirect job this run."""
    published = {exact_key(e["link"]) for e in cache.posts.values()} if cache is not None else \
        {exact_key(e["post"]["link"]) for e in corpus.values()}
    addresses = link_addresses(site, corpus, published)
    known = {k: r for k in addresses if cache is not None and (r := cache.known(k))}
    # v25 (C36.H): what the crawler asked today about the same address (exact_key) stands in for a resolution: a
    # redirect still has its final page fetched (_finals) and a 404 is asked again before a job changes a link
    # (_reconfirm_dead); never written into the multi-day cache
    borrowed = {k: r for k, r in crawler_answers(site, ctx.day).items() if k in addresses and k not in known}
    known.update(borrowed)
    order = sorted((k for k in addresses if k not in known), key=lambda k: (cache.last_checked(k) if cache is not None else "", k))
    todo = [addresses[k] for k in order[:MAX_RESOLVE]]
    # A direct public 200 can only remove an address from repair triage this run. Redirect/dead
    # candidates still use fresh probes, and borrowed evidence never extends the on-disk cache.
    reused = set()
    evidence = getattr(ctx, "link_evidence", None)
    if evidence is not None and (until is None or time.monotonic() < until):
        from ..http import _extra_headers
        reused = {exact_key(h) for h in todo
                  if evidence.positive(site.domain, h, "Googlebot", operation="repair_triage",
                                       public_request=not _extra_headers(h))}
    if reused:
        ctx.log(f"[{site.domain}] link triage: skipped {len(reused)} repeated probes of freshly healthy URLs")
    needs_probe = [h for h in todo if exact_key(h) not in reused]
    rstats: dict = {}
    fresh = resolve(needs_probe, workers=link_workers(site), until=until, stats=rstats) if needs_probe else {}
    if cache is not None:
        for k, r in fresh.items():
            if r["status"] not in DEAD:          # a 404 is noted after the mass-404 check below (v24 review)
                cache.remember(k, r)
    results = {**known, **fresh}  # borrowed positives cannot dilute the site's mass-404 safety threshold
    redirects = {k: r for k, r in results.items() if r["status"] in REDIRECT_KEPT and r.get("location") and _own_host(site, r["location"])}
    dead = {k for k, r in results.items() if r["status"] in DEAD}
    before = _changed_before(history)
    reported = _reported(history)
    waiting = {fix: _waiting_and_done(ctx, history, (fix,))[0] for fix in ("internal_redirect", "internal_404")}
    # the posts that can take a job this run: one this engine or a sibling saved lately is held (its job would only be
    # deferred), so neither its links' final pages are fetched nor does it take a place under max_fixes_per_run
    posts, held = {}, 0
    for key, e in sorted(corpus.items()):
        p = e["post"]
        hrefs = {exact_key(l["href"]): l for l in e.get("links") or [] if l.get("prose")}
        if hold and any(k in redirects or k in dead for k in hrefs) and hold(p["link"], p.get("id")):
            held += 1
            hrefs = {}
        posts[key] = hrefs
    finals, unchecked, kept = {}, 0, {}
    if "internal_redirect" in allowed:
        cands = [(key, corpus[key]["post"]["link"],
                  [k for k in hrefs if k in redirects and k not in before.get(str(corpus[key]["post"].get("id") or ""), {})])
                 for key, hrefs in posts.items() if key not in waiting["internal_redirect"]]
        kept = {k: why for _, _, keys in cands for k in keys
                if cache is not None and (why := cache.final_kept(k)) and why.startswith(FINAL_KEPT)}
        finals, unchecked = _finals(site, [c for c in cands if c[2]], addresses, published, until, kept, cap=cap)
        if cache is not None:
            for k, (f, why) in finals.items():
                if k in kept:
                    continue
                if not f and why.startswith(FINAL_KEPT):
                    cache.remember_final(k, why)
                elif f:
                    cache.forget_final(k)
    mapping = {k: f for k, (f, _) in finals.items() if f and exact_key(f) != k}
    stats = {"addresses": len(addresses), "resolved": len(fresh), "known": len(known) - len(borrowed),
             "crawl_reused": len(reused) + len(borrowed),
             "dead_remembered": sum(1 for r in known.values() if r.get("status") in DEAD),
             "left": max(0, len(addresses) - len(known) - len(todo)) + rstats.get("skipped", 0),
             "redirects": len(redirects), "finals_fetched": len(finals) - len(kept), "finals_remembered": len(kept),
             "fixable_redirects": len(mapping), "dead": len(dead),
             "not_fixed": {addresses[k]: why for k, (f, why) in sorted(finals.items()) if not f}}
    if held:
        stats["held_posts"] = held
    if unchecked:
        stats["finals_left"] = unchecked
    rewrite404: dict[str, str] = {}
    unlink404: set[str] = set()
    trusted404 = False
    if dead and "internal_404" in allowed:
        home = fetch_as(f"https://{site.domain}/", "Googlebot", head=True, timeout=15, tries=2)
        if home.status not in (200, 301, 308) or (len(dead) > 10 and len(dead) > 0.5 * max(len(results), 1)):
            ctx.log(f"[{site.domain}] internal_404: {len(dead)} of {len(results)} addresses answered 404/410 and the homepage "
                    f"answered HTTP {home.status or home.error}: not trusted this run, nothing unlinked")
            stats["dead_untrusted"] = True
            dead = set()
        else:
            trusted404 = True
        if sitemap is ...:
            sitemap = sitemap_norms(site)
        slugs: dict[str, list[str]] = {}
        for e in (cache.posts.values() if cache is not None else (c["post"] for c in corpus.values())):
            seg = urlsplit(e["link"]).path.rstrip("/").rsplit("/", 1)[-1]
            if seg:
                slugs.setdefault(seg.lower(), []).append(e["link"])
        held404 = 0
        for k in dead:
            seg = urlsplit(addresses[k]).path.rstrip("/").rsplit("/", 1)[-1].lower()
            same = [u for u in dict.fromkeys(slugs.get(seg) or []) if exact_key(u) != k]
            if not same or len(same) > 1:
                unlink404.add(k)
            elif sitemap is not None and norm_url(same[0]) in sitemap and norm_url(same[0]) in corpus:
                rewrite404[k] = same[0]
            elif sitemap is None:
                held404 += 1          # a page with the slug exists, the sitemap is unknown: left for a later run
            else:
                unlink404.add(k)      # the one same-slug page is not in the sitemap, rejected by Google or a utility page
        if held404:
            stats["dead_held"] = held404
    jobs, info = [], []
    for key, e in sorted(corpus.items()):
        p = e["post"]
        pid = str(p.get("id") or "")
        hrefs = {exact_key(l["href"]): l for l in e.get("links") or [] if l.get("prose")}
        came_back = {k: l for k, l in hrefs.items() if k in before.get(pid, {})}
        usable = posts.get(key) or {}        # empty for a held post: it takes no job this run
        # v25 (C36.E): a Link Whisper keyword link is set in the plugin: changing it in the post makes the plugin put
        # it back on save and re-save the post, which moves the modified date the helper kept (gearuptogrow.com
        # post 5973, 2026-12-16). Never changed here; reported once, like a link that came back
        for k, l in hrefs.items():
            if k in came_back or "wpil_keyword_link" not in (l.get("cls") or "") or (pid, k) in reported:
                continue
            if k in mapping or k in rewrite404 or k in unlink404:
                info.append({"date": str(ctx.day), "url": p["link"], "fix": "internal_404" if k in dead else "internal_redirect",
                             "result": "info", "post_id": p.get("id"), "href": l["href"],
                             "detail": f"the link to {l['href']} is a Link Whisper keyword link"
                                       + (f' (keyword "{l["title"]}")' if l.get("title") else "")
                                       + ": change its address in the plugin's keyword settings; the engine never edits it "
                                         "(the plugin re-adds it on save and moves the post's modified date)"})
        plugin = {k for k, l in hrefs.items() if "wpil_keyword_link" in (l.get("cls") or "")}
        for k, l in came_back.items():
            if (pid, k) in reported:
                continue
            kw = ("a Link Whisper keyword link" + (f' (keyword "{l["title"]}")' if l.get("title") else "")
                  if "wpil_keyword_link" in (l.get("cls") or "") else (f'a link with class "{l["cls"]}"' if l.get("cls") else "a link"))
            info.append({"date": str(ctx.day), "url": p["link"], "fix": "internal_404" if k in dead else "internal_redirect",
                         "result": "info", "post_id": p.get("id"), "href": l["href"],
                         "detail": f"the link to {l['href']} is in the post again after this engine changed it on "
                                   f"{before[pid][k]}; it is {kw}: change its address where it is set (the plugin's "
                                   "keyword settings), the engine leaves this link alone"})
        m = {k: mapping[k] for k in usable if k in mapping and k not in came_back and k not in plugin
             and exact_key(mapping[k]) != exact_key(p["link"])}       # never a link from a post to itself
        whole = all(k in finals for k in usable if k in redirects and k not in came_back and k not in plugin)   # every final page looked at
        if m and whole and "internal_redirect" in allowed and key not in waiting["internal_redirect"]:
            jobs.append({"url": p["link"], "fix": "internal_redirect", "row": {}, "mapping": m, "post": p,
                         "redirects": [hrefs[k]["href"] for k in m]})
        r4 = {k: rewrite404[k] for k in usable if k in rewrite404 and k not in came_back and k not in plugin}
        u4 = sorted(k for k in usable if k in unlink404 and k not in came_back and k not in plugin)
        if (r4 or u4) and key not in waiting["internal_404"]:
            jobs.append({"url": p["link"], "fix": "internal_404", "row": {}, "mapping": r4, "unlink": u4, "post": p,
                         "dead": [hrefs[k]["href"] for k in [*r4, *u4]]})
    if cache is not None:     # remembered for DEAD_DAYS only when this run trusted its 404s, else the same day only
        for k, r in fresh.items():
            if r["status"] in DEAD:
                cache.remember(k, r, trusted=trusted404)
    cap = min(site.max_fixes_per_run, cap) if cap is not None else site.max_fixes_per_run   # v25: no more than can be sent
    for fix in ("internal_redirect", "internal_404"):
        mine = sorted((j for j in jobs if j["fix"] == fix), key=lambda j: -len(j.get("redirects") or j.get("dead") or []))
        if fix == "internal_redirect":
            keep = mine[:cap]
        else:
            # v24 review: remembered 404s are asked again before the cap, a wave at a time, so a job emptied by an
            # address that answers again is replaced by the next one
            keep, i = [], 0
            while len(keep) < cap and i < len(mine):
                wave = mine[i:i + cap - len(keep)]
                i += len(wave)
                keep += _reconfirm_dead(site, wave, fresh, addresses, cache, until, stats)
        jobs = [j for j in jobs if j["fix"] != fix] + keep
    return jobs, info, stats


def _reconfirm_dead(site: Site, jobs: list[dict], fresh: dict, addresses: dict[str, str], cache, until, stats: dict) -> list[dict]:
    """v24: a 404/410 remembered from an earlier run (aeo.corpus DEAD_DAYS) only spares the resolution; before an
    internal_404 job changes a link for it, the address is asked again now (resolve: HEAD, then a GET past page caches),
    only for the jobs kept. A link whose address does not answer 404/410 again (or is not reached before `until`)
    is left out of the job, and a job left with nothing is dropped."""
    stale = sorted({k for j in jobs if j["fix"] == "internal_404" for k in [*j["mapping"], *j["unlink"]] if k not in fresh})
    if not stale:
        return jobs
    again = resolve([addresses[k] for k in stale], workers=link_workers(site), until=until)
    if cache is not None:
        for k, r in again.items():
            cache.remember(k, r)
    ok = {k for k in stale if (again.get(k) or {}).get("status") in DEAD}
    stats["dead_reconfirmed"] = stats.get("dead_reconfirmed", 0) + len(stale)
    if len(ok) < len(stale):
        stats["dead_not_confirmed"] = stats.get("dead_not_confirmed", 0) + len(stale) - len(ok)
    out = []
    for j in jobs:
        if j["fix"] == "internal_404":
            live = lambda k: k in fresh or k in ok
            j = {**j, "mapping": {k: v for k, v in j["mapping"].items() if live(k)},
                 "unlink": [k for k in j["unlink"] if live(k)]}
            keep = set(j["mapping"]) | set(j["unlink"])
            j["dead"] = [h for h in j["dead"] if exact_key(urljoin(j["url"], h)) in keep]
            if not keep:
                continue
        out.append(j)
    return out


def rewrite_links(raw: str, base: str, mapping: dict[str, str], unlink=frozenset()) -> tuple[str, int, dict[str, int], int, list[str]]:
    """Point links in running text whose address (exact_key, resolved against `base`) is a key of `mapping` at its
    value, keeping the fragment, the anchor text and every other attribute; unwrap those whose address is in `unlink`
    (the anchor text and anything inside it stay; the <a> start and end tags go). Only links inside a <p> of classic
    content or a core paragraph block that is prose (_prose: never a callout, quote, table, product box or reference
    list). Returns (new_raw, links pointed elsewhere, final address -> links to it in the new content, links
    unwrapped, the changed addresses' exact keys)."""
    masked = mask(raw)
    spans = [(pm.start(), pm.end()) for pm, _ in prose_paragraphs(raw, masked)]
    edits, changed, moved, cut = [], [], 0, 0
    for start, attrs in anchor_tags(raw):
        href = attrs.get("href")
        if not href or href[0] is None or not any(s <= start < e for s, e in spans):
            continue
        h = html.unescape(href[0]).strip()
        if not h or h.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        absu, _, frag = urljoin(base, h).partition("#")
        k = exact_key(absu)
        final = mapping.get(k)
        if final and exact_key(final.split("#")[0]) == exact_key(base):
            continue                  # it would link the post to itself (an address merged into this post): left
        if final:
            value = html.escape(final + (f"#{frag}" if frag else ""), quote=True)
            edits.append((href[1], href[2], value if href[3] else f'"{value}"'))
            moved += 1
            changed.append(k)
        elif k in unlink:
            if span := related_para_at(raw, start):
                edits.append((span[0], span[1], ""))      # the whole Related line goes, never a bare "Related:"
                cut += 1
                changed.append(k)
                continue
            tag_end = masked.index(">", start) + 1
            close = re.compile(r"</a\s*>", re.I).search(masked, tag_end)
            nxt = A_START.search(masked, tag_end)
            if not close or (nxt and nxt.start() < close.start()):
                continue              # no clean end tag before the next link: left as it is
            edits += [(start, tag_end, ""), (close.start(), close.end(), "")]
            cut += 1
            changed.append(k)
    for s, e, text in sorted(edits, reverse=True):
        raw = raw[:s] + text + raw[e:]
    counts: dict[str, int] = {}
    if moved:
        finals = {exact_key(u): u for u in mapping.values()}
        for _, attrs in anchor_tags(raw):
            h = html.unescape((attrs.get("href") or (None,))[0] or "").strip()
            k = exact_key(urljoin(base, h).split("#")[0]) if h else ""
            if k in finals:
                counts[finals[k]] = counts.get(finals[k], 0) + 1
    return raw, moved, counts, cut, list(dict.fromkeys(changed))


def rewrite_redirects(raw: str, base: str, mapping: dict[str, str]) -> tuple[str, int, dict[str, int]]:
    new, n, counts, _, _ = rewrite_links(raw, base, mapping)
    return new, n, counts


def links_change(fix: str, mapping: dict[str, str], unlink=()):
    unlink = set(unlink)

    def apply(raw: str, base: str):
        new, moved, counts, cut, changed = rewrite_links(raw, base, mapping, unlink)
        if not moved and not cut:
            return None, "no such link left in the post's running text"
        left = {}
        if cut:
            for _, attrs in anchor_tags(new):
                h = html.unescape((attrs.get("href") or (None,))[0] or "").strip()
                k = exact_key(urljoin(base, h).split("#")[0]) if h else ""
                if k in unlink:
                    left[k] = left.get(k, 0) + 1
        fields = {"links": moved + cut, "hrefs": counts, "changed": changed}
        if fix == "internal_404":
            fields.update(unlinked=cut, left={k: left.get(k, 0) for k in unlink if k in changed})
        return new, fields

    def check(raw: str, base: str) -> bool:
        _, moved, _, cut, _ = rewrite_links(raw, base, mapping, unlink)
        return not moved and not cut
    return apply, check


def affiliate_change():
    def apply(raw: str, base: str):
        new, n, changed, boxed = sponsor_links(raw, base)
        if not n:
            return None, "no affiliate link in the post's content lacks sponsored or nofollow"
        expect = sponsored_counts(new, base)
        return new, {"links": n, "hrefs": {h: expect[h] for h in changed},
                     **({"boxed": boxed} if boxed else {})}

    def check(raw: str, base: str) -> bool:
        return not sponsor_links(raw, base)[1]
    return apply, check


def faq_change(url: str, pairs: list[dict]):
    def apply(raw: str, base: str):
        if "FAQPage" in raw or FAQ_MARK in raw:
            return None, "FAQPage already in the post"
        return raw.rstrip() + faq_block(url, pairs, "<!-- wp:" in raw), {}

    def check(raw: str, base: str) -> bool:
        return "FAQPage" in raw or FAQ_MARK in raw
    return apply, check


def crawler_mapping(site: Site, wp, job: dict, eligible: dict, finals: dict) -> tuple[dict, list[str], bool]:
    """internal_redirect without the corpus (the post listing failed): the crawler's redirecting addresses named for
    this post, each verified live once per run (verify_redirect) and its final address looked up in WordPress.
    Returns (mapping, why not, every failure passing)."""
    mapping, why, transient = {}, [], False
    for k in job.get("redirects") or []:
        if k not in eligible:
            continue
        if k not in finals:
            finals[k] = verify_redirect(eligible[k]["href"], site)
        final, reason = finals[k]
        if final and k + "@post" not in finals:
            try:   # the final address must be a published post or page (never an archive or a soft 404)
                finals[k + "@post"] = bool(wp.find(final))
            except NoAccess:
                raise
            except Exception:
                finals[k + "@post"] = None
        if final and finals.get(k + "@post"):
            mapping[k] = final
        elif final:
            why.append(f"{eligible[k]['href']}: the final address is not a published post or page"
                       if finals.get(k + "@post") is False else f"{eligible[k]['href']}: the final address could not be looked up")
            transient = transient or finals.get(k + "@post") is None
        else:
            why.append(f"{eligible[k]['href']}: {reason}")
            transient = transient or reason.startswith(("the address was not fetched", "the address answered a bot challenge"))
    passing = transient and bool(why) and all(("not fetched" in w or "bot challenge" in w or "could not be looked up" in w) for w in why)
    return mapping, why, passing


def apply_one(ctx: Ctx, site: Site, wp: WordPress, job: dict, apply: bool, keep: bool = False) -> dict:
    url, fix, row = job["url"], job["fix"], job["row"]
    rec = {"date": str(ctx.day), "url": url, "fix": fix, "result": "", "detail": ""}
    post = wp.find(url)
    if not post:
        rec.update(result="skipped", detail="no published post/page with this URL")
        return rec
    raw = post["raw"]
    gutenberg = "<!-- wp:" in raw
    if fix == "faq_schema":
        if "FAQPage" in raw or FAQ_MARK in raw:
            live = fetch_as(url, "Googlebot")
            if live.status == 200 and "FAQPage" not in live.text:
                # never a second copy: once the filter is found, the first one would show up too
                rec.update(result="skipped", detail=HIDDEN_FAQ)
            else:
                rec.update(result="skipped", detail="FAQPage already in the post")
            return rec
        pairs = row.get("faq_pairs") or []
        if len(pairs) < 2:
            rec.update(result="skipped", detail="fewer than 2 visible Q&A pairs")
            return rec
        new = raw.rstrip() + faq_block(url, pairs, gutenberg)
        what = f"FAQPage JSON-LD from {len(pairs)} visible Q&A pairs"
    else:
        if ANSWER_MARK in raw or re.search(r"quick answer|short answer|tl;dr|in short:", raw[:3000], re.I):
            rec.update(result="skipped", detail="the post already opens with a short answer")
            return rec
        drafts = (store.read_json(store.data("answerability", f"{site.domain}.json"), {}) or {}).get("drafts", {})
        intro = (drafts.get(norm_url(url)) or {}).get("intro")
        f = fetch_as(url, "Googlebot")
        page_text = parse(url, f.text).main_text if f.status == 200 else ""
        if not intro and page_text:
            d = draft_for(ctx, site, url, row.get("question") or row.get("title", ""), page_text)
            intro = (d or {}).get("intro")
        if not intro:
            rec.update(result="skipped", detail="no grounded draft (Claude key missing or draft rejected)")
            return rec
        words = len(intro.split())
        if not (25 <= words <= 90) or not numbers_grounded(intro, page_text or raw):
            rec.update(result="skipped", detail=f"draft failed checks ({words} words or unsupported numbers)")
            return rec
        new = answer_block(intro, gutenberg) + raw.lstrip()
        rec["text"] = intro
        what = f"quick answer of {words} words added at the top"
    if not apply:
        rec.update(result="planned", detail=f"would save post {post['id']}")
        return rec
    if why := _write_budget_refusal(site, post.get("link") or job.get("url") or ""):
        rec.update(result="deferred", detail=f"not saved: {why}", held="write_budget")
        return rec
    rec["backup"] = write_backup(site, post["id"], ctx.day, [fix], raw)
    keep = keep and fix in NON_SUBSTANTIVE        # answer_box adds text: its date moves
    kept = _save(wp, post, new, keep)
    rec["post_id"] = post["id"]
    rec.update(result="saved", detail=what + (_date_note(keep, kept) if fix in NON_SUBSTANTIVE else ""), kept_modified=kept)
    return rec


VALIDATOR = Path(__file__).resolve().parents[1] / "vendor" / "portfolio_growth" / "validate_action_plan.py"
PLAN_TYPES = {"faq_schema": "schema-change", "answer_box": "content-edit", "internal_links": "internal-link",
              "affiliate_rel": "affiliate-link-change", "meta_trim": "metadata-change", "internal_redirect": "internal-link",
              "internal_404": "internal-link",
              "duplicate_draft": "publish"}     # a publish-state change (medium risk: rollback and permission stated)
PLAN_TEXT = {
    "duplicate_draft": ("two published posts share the address (post listing); a cache-bypassing fetch of the live page shows "
                        "it serving the kept post, so the other copy is never shown to visitors or crawlers",
                        "re-fetch the address past page caches and find HTTP 200 serving the kept post"),
    "meta_trim": (f"the page serves a hand-set meta description over {DESC_MAX} characters (engine audit; the SEO plugin's field "
                  "holds exactly that text); it is cut at a sentence or clause end, no word added",
                  "re-fetch the live page as Googlebot, past page caches, and find the shortened meta description"),
    "internal_redirect": ("the post links to an address of the site that answers 301/308 with a final 200, self-canonical page "
                          "(crawler redirect check, verified live before the edit)",
                          "re-fetch the live page as Googlebot, past page caches, and find the links pointing at the final address"),
    "internal_404": ("a link in the post's running text goes to an address of the site that answers 404/410 (resolved live in "
                     "this run, a GET confirming a HEAD); it is pointed at the one published post with the same slug, or "
                     "unlinked keeping its anchor text",
                     "re-fetch the live page as Googlebot, past page caches, and find no link to the dead address left by the save"),
    "affiliate_rel": ("the live page has affiliate links whose rel has neither sponsored nor nofollow (engine audit); Google's "
                      "link spam policy asks for rel=\"sponsored\" or nofollow on them "
                      "(https://developers.google.com/search/docs/essentials/spam-policies#link-spam)",
                      "re-fetch the live page as Googlebot and find rel=sponsored on every changed link"),
    "faq_schema": ("the page shows 2+ Q&A pairs and has no FAQPage markup (engine audit)",
                   "re-fetch the live page as Googlebot and find FAQPage JSON-LD"),
    "answer_box": ("the page's question has no direct answer in its opening; draft grounded in the page text",
                   "re-fetch the live page as Googlebot and find the answer block"),
    "internal_links": ("the target needs crawl or ranking help (links plan); the source is a published post whose own paragraph "
                       "already holds an anchor phrase naming the target",
                       "re-fetch the live source page as Googlebot and find the link to the target"),
}


def action_plan(ctx: Ctx, site: Site, jobs: list[dict]) -> list[dict]:
    """The run's writes in the portfolio-growth-command-center action-plan format."""
    out = []
    for j in jobs:
        evidence, validation = PLAN_TEXT.get(j["fix"], ("", ""))
        anywhere = f"any published post on {site.domain} whose paragraph already holds an anchor phrase"
        written = (" | ".join([*(j.get("sources") or []), anywhere]) if j["fix"] == "internal_links" else j["url"])
        out.append({"title": f"{j['fix']} on {j['url']}", "target": written or j["url"], "link_target": j["url"] if j["fix"] == "internal_links" else "",
                    "action_type": PLAN_TYPES.get(j["fix"], j["fix"]),
                    "evidence": evidence, "validation": validation, "permission_level": "P3",
                    "risk": "medium" if j["fix"] == "duplicate_draft" else "low",
                    "backup": (f"backups/{site.domain}/<post id>-{ctx.day}-duplicate_draft.json (id, status, slug, link, modified) "
                               "before the status change" if j["fix"] == "duplicate_draft" else
                               f"backups/{site.domain}/<post id>-{ctx.day}-<fix[+fix…]>.html.gz (one per post per run, naming "
                               "every fix in its save) before the save; WordPress keeps a revision"),
                    "rollback": ("set the post's status and slug back to the backup's (done at once if the re-check fails)"
                                 if j["fix"] == "duplicate_draft" else
                                 "restore the backup's content to the post (or its previous WordPress revision)"),
                    "success_metric": "page clicks and impressions against the rest of the site (impact module)",
                    "observation_window": "28 days"})
    return out


def write_fix_log(day, domain: str, rows: list[dict]) -> None:
    """Append a site's rows to reports/<day>/fix-log.csv. Sites run in parallel (cli.PARALLEL_STEPS): store.LOCK keeps
    one writer at a time, so rows never interleave and the header is written once."""
    path = store.path("reports", str(day), "fix-log.csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    with store.LOCK, path.open("a", newline="", encoding="utf-8") as f:
        new_file = f.tell() == 0
        w = csv.DictWriter(f, fieldnames=["date", "site", "url", "target", "fix", "result", "detail"], extrasaction="ignore")
        if new_file:
            w.writeheader()
        for r in rows:
            w.writerow({**r, "site": domain})


def validate_plan(actions: list[dict]) -> dict:
    """Run the skill's validator; anything but a clean answer blocks the writes (fail closed)."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "plan.json"
        f.write_text(json.dumps({"actions": actions}), encoding="utf-8")
        try:
            r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(VALIDATOR), str(f), "--json"],
                               capture_output=True, text=True, encoding="utf-8", timeout=120)
            res = json.loads(r.stdout)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return {"status": "blocked", "errors": [f"validator did not run: {type(exc).__name__}"], "warnings": []}
    return res


SEO_AUTO = ("seo_title", "seo_description")   # aeo/modules/seo_auto.py: one field each, checked like seo_meta


def visible(rec: dict, text: str) -> bool:
    """Is the saved change on this copy of the live page?"""
    fix = rec["fix"]
    if fix == "faq_schema":
        return "FAQPage" in text
    if fix == "answer_box":
        return ANSWER_MARK in text
    if fix == "internal_links":
        # in the copy (an engine Related line included), never only in a menu or a related-posts box (C25.1)
        return norm_url(rec["target"]) in {norm_url(u) for u in parse(rec["url"], text).content_links}
    if fix == "affiliate_rel":
        # as many sponsored links to each changed address as the saved post holds (a widget's copy does not count)
        have = sponsored_counts(text, rec["url"])
        return bool(rec.get("hrefs")) and all(have[h] >= n for h, n in rec["hrefs"].items())
    if fix == "internal_redirect":
        # as many links to each final address as the saved post holds (a menu's or widget's copy may add more)
        have: Counter = Counter()
        for _, attrs in anchor_tags(text):
            h = html.unescape((attrs.get("href") or (None,))[0] or "").strip()
            if h:
                have[exact_key(urljoin(rec["url"], h).split("#")[0])] += 1
        return bool(rec.get("hrefs")) and all(have[exact_key(u)] >= n for u, n in rec["hrefs"].items())
    if fix == "internal_404":
        # every link pointed elsewhere is there as often as the saved post holds it, and an unwrapped address is linked
        # no more often than the saved post still links it (a menu's or widget's copy makes it "saved", never "live")
        have = Counter()
        for _, attrs in anchor_tags(text):
            h = html.unescape((attrs.get("href") or (None,))[0] or "").strip()
            if h:
                have[exact_key(urljoin(rec["url"], h).split("#")[0])] += 1
        moved, left = rec.get("hrefs") or {}, rec.get("left") or {}
        return bool(moved or left) and all(have[exact_key(u)] >= n for u, n in moved.items()) \
            and all(have[k] <= n for k, n in left.items())
    if fix == "unlink":
        # v19 (C28.C): the owner's unlink shows when no engine link to the target is left in the served copy
        return bool(rec.get("target")) and remove_engine_link(text, rec["target"], rec["url"])[1] == 0
    if fix in ("meta_trim", "seo_meta", "seo_meta_revert") + SEO_AUTO:
        # each field written with text of its own (not empty, no template variable) shows as written
        page, after, checks = parse(rec["url"], text), rec.get("after") or {}, []
        for field, shown in (("title", page.title), ("description", page.meta_description)):
            value = after.get(field)
            if value and not TEMPLATE_VAR.search(value):
                checks.append(_plain(shown) == _plain(value))
        return bool(checks) and all(checks)
    return False


RECHECKABLE = ("faq_schema", "answer_box", "internal_links", "affiliate_rel", "meta_trim", "internal_redirect", "internal_404",
               "seo_meta")
RECHECKABLE += ("seo_title", "seo_description")
RECHECKABLE += ("unlink",)        # v19 (C28.C): an unlink the cache hid at its own check is looked at again


def served_elsewhere(rec: dict, live) -> str:
    """v19 (C28.A): the final address of a fetch that followed a redirect away from the record's page ("" when it
    stayed). The page served there is another page: the saved post is not what visitors see, so nothing on it can be
    judged live (an unwrapped link is absent from any other page too)."""
    final = unbusted(str(getattr(live, "final_url", "") or "").split("#")[0])
    return final if final and _page_key(final) != _page_key(str(rec.get("url") or "")) else ""


def redirected_page(rec: dict, live) -> str:
    """v19 review: the other page a walled fetch was redirected to ("" when none). A wall's own detour (a challenge
    path such as /cdn-cgi/ or a __cf_chl query, or no real address) says nothing of the page and still lets
    WordPress's copy decide (C25.7); a redirect to another page of the site never does, walled or not (C28.A)."""
    final = served_elsewhere(rec, live)
    if not final.startswith(("http://", "https://")) or "/cdn-cgi/" in final or "__cf_chl" in final:
        return ""
    return final


def _page_key(url: str) -> str:
    """One page's address for served_elsewhere (v19 review): host without www, path without its trailing slash, the
    query kept (a ?lang= copy is another page) but for the cache parameter; the scheme is ignored (http -> https)."""
    p = urlsplit(unbusted(url).strip())
    q = "&".join(x for x in p.query.split("&") if x and not x.startswith("aeo_nc="))
    return f"{(p.hostname or '').lower().removeprefix('www.')}{p.path.rstrip('/')}" + (f"?{q}" if q else "")


def undone_links(history: list) -> dict[tuple[str, str], str]:
    """v19 (C28.C): (source, target) (norm_url) -> the day of the owner's unlink that removed the engine link, from the
    fixes log's own `unlink` records (an unlink that saved). The internal_links records of that pair made on or before
    that day are undone: never re-checked, never counted as a write that waits to show."""
    out: dict[tuple[str, str], str] = {}
    for r in history or []:
        if isinstance(r, dict) and r.get("fix") == "unlink" and r.get("result") in APPLIED and r.get("url") and r.get("target"):
            k = (norm_url(str(r["url"])), norm_url(str(r["target"])))
            out[k] = max(out.get(k, ""), str(r.get("date") or ""))
    return out


from ..outcomes import UNDO_FIXES   # noqa: E402  undos in the fixes log (unlink, content_revert, seo_meta_revert): never writes


def is_undone(rec: dict, undone: dict[tuple[str, str], str]) -> bool:
    """An engine write that an undo took back: Tier A's `undone`, seo_meta's `reverted` (a day), or an internal link
    an owner's unlink removed (undone_links)."""
    if rec.get("undone") or rec.get("reverted"):
        return True
    if rec.get("fix") != "internal_links" or not rec.get("url") or not rec.get("target"):
        return False
    day = undone.get((norm_url(str(rec["url"])), norm_url(str(rec["target"]))))
    return bool(day) and str(rec.get("date") or "") <= day


def judge(rec: dict, live) -> None:
    """Record what one cache-bypassing fetch of the live page shows: live (the change is there), saved (the page
    answers 200 without it) or unverified (a bot challenge, another status, no answer), keeping the status."""
    rec["live_status"] = live.status
    if why := _live_ok(live):
        # a wall's own redirect (a challenge path) says nothing of the page: WordPress's copy decides (C25.7), and
        # WordPress.rendered reads only a published post, so a post merged away is never confirmed from it
        rec.update(result="unverified", detail=f"{rec['detail']}; {why}")
    elif final := served_elsewhere(rec, live):
        rec.update(result="saved", served_elsewhere=final,
                   detail=f"{rec['detail']}; the address redirects to {final}: the saved post is not the page served there")
    else:
        rec.pop("served_elsewhere", None)          # served at its own address (again): an older redirect note goes
        if visible(rec, live.text):
            rec.update(result="live", detail=f"{rec['detail']}; confirmed on a cache-bypassing fetch")
        else:
            rec.update(result="saved", detail=f"{rec['detail']}; not visible on the live page yet, on a cache-bypassing fetch")


def recheck(recs: list[dict], first_save: float, workers: int = RECHECK_WORKERS, until: float | None = None,
            wp=None) -> None:
    """One pass over a site's saved pages after the batch: from RECHECK_AFTER seconds after the first save, re-fetch
    each as Googlebot past page caches (busted), `workers` at a time, and judge each. Every page is fetched once
    whatever the time; with `until` (fixer time) no retry starts after it (http.retry_budget): a page that did not
    answer is "unverified" and recheck_stored looks again on the next run."""
    wait = RECHECK_AFTER - (time.monotonic() - first_save)
    if wait > 0:
        time.sleep(wait)
    urls = list(dict.fromkeys(r["url"] for r in recs))      # one fetch per page covers every fix of its one save
    if until is None:
        got = pmap(lambda u: fetch_as(busted(u), "Googlebot"), urls, workers=workers)
    else:
        with retry_budget(until - time.monotonic()):
            got = pmap(lambda u: fetch_as(busted(u), "Googlebot"), urls, workers=workers)
    pages = dict(zip(urls, got))
    for rec in recs:
        judge(rec, pages[rec["url"]])
        # v15 (C25.7): a page walled for this runner is judged on WordPress's own copy in the same run, not a day later
        if rec["result"] == "unverified" and walled(pages[rec["url"]]):
            if final := redirected_page(rec, pages[rec["url"]]):
                rec.update(result="saved", served_elsewhere=final,
                           detail=f"{rec['detail']}; the address redirects to {final}: the saved post is not the page served there")
            elif how := confirm_walled(rec, wp):
                rec.update(result="live", verified_by=how, detail=f"{rec['detail']}; confirmed in {WALLED_HOW[how]}")
            elif rec.get("stored_confirmed"):
                rec["detail"] += "; the SEO field holds the new text, the served page waits for a crawl after the save"


def _old_enough(rec: dict, now: datetime) -> bool:
    """A save made today: its `at` (UTC) is at least UNVERIFIED_AGE before `now`. No `at`: it waits for the next day."""
    try:
        at = datetime.fromisoformat(str(rec.get("at") or "").replace("Z", "+00:00"))
    except ValueError:
        return False
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return now - at >= UNVERIFIED_AGE


def finalize(rec: dict, day, why: str) -> None:
    """v19 (C28.I): the record's last word. Its result stays what the last look saw (saved: the page without the
    change; unverified: no page or a wall), so it keeps counting as a write that never showed live; `final` says
    nothing will look again and why."""
    rec["final"], rec["final_on"] = why, str(day)
    rec["detail"] = f"{rec.get('detail', '')}; {why}"


def window_ended(history: list, day) -> int:
    """Close the re-checks of saves whose RECHECK_SAVED_DAYS window has ended after at least one later look
    (recheck_stored looks at a save never re-checked once, whatever its age): `final` "re-check window ended", with
    the day and reason of the last look. Returns how many were closed."""
    if not hasattr(day, "isoformat"):
        return 0
    since = str(day - timedelta(days=RECHECK_SAVED_DAYS))
    n = 0
    for r in history:
        if (isinstance(r, dict) and r.get("fix") in RECHECKABLE and r.get("result") in ("saved", "unverified")
                and not r.get("final") and r.get("rechecked") and str(r.get("date") or "") < since):
            last = re.search(r"not confirmed on (?:a cache-bypassing fetch on )?(\d{4}-\d{2}-\d{2}) \(([^)]*)\)$",
                             str(r.get("detail") or ""))
            seen = f"{last.group(1)}: {last.group(2)}" if last else f"{r['rechecked']}: {r['result']}"
            finalize(r, day, f"re-check window ended ({RECHECK_SAVED_DAYS} days after the save, "
                             f"{int(r.get('rechecks') or 0)} look(s)); last seen {seen}; never confirmed live")
            n += 1
    return n


_BUDGET_SPENT: dict[str, str] = {}     # domain -> the site-wide refusal met by the run under way ("" none yet); a
                                       # domain is a key only while run() of that site is under way
_SITE_WIDE = ("site_24h", "site_7d", "budget_unknown")


def _write_budget_refusal(site: Site, url: str) -> str:
    """Why one more request to `url` may not go ("" when it may): aeo.limits (the site's rolling write budget, the
    owner's rules), asked only for a save that is planned. Once a site-wide reason is met it stands for the rest of
    the run (the budget only fills during a run), so the journal is not read again per job (v24 review). The save
    itself checks again inside its reservation (limits.reserve); this only spares the pause, re-read and backup."""
    memo = site.domain in _BUDGET_SPENT           # outside a run (apply_one, link_one) every call asks afresh
    if memo and (why := _BUDGET_SPENT[site.domain]):
        return why
    from .. import limits
    code, why = limits._decision(site.domain, [url])
    if memo and code in _SITE_WIDE:
        _BUDGET_SPENT[site.domain] = why
    return why


def _fix_slots(ctx: Ctx, site: Site) -> tuple[int, dict]:
    """v25 (C36.A/B): the saves this applying run may plan, asked before the corpus read and the link checks: the
    site's free slots under every ceiling (limits.free_slots) less what the day's allocation holds for later steps'
    higher-value writes (allocation.plan, made here once a day). Returns (slots, the free_slots answer)."""
    from .. import limits
    free = limits.free_slots(site.domain)
    try:
        allocation.plan(ctx, site, free, ctx.log)
    except Exception as exc:          # no allocation: the ceilings alone order the writes, as before v25
        ctx.log(f"[{site.domain}] write-slot allocation not made ({type(exc).__name__}: {str(exc)[:120]})")
    return allocation.step_room(site.domain, "fix", ctx.day, int(free.get("free") or 0)), free


def _rejected(domain: str) -> set[str]:
    """norm urls Google rejected (indexation bucket "technical", stale rows apart): never a link source."""
    from ..searchdata import load as load_search
    from .indexation import bucket
    sd = load_search(domain)
    stale = {norm_url(p["url"]) for p in (store.read_json(store.data("indexation", f"{domain}.json"), {}) or {}).get("pages", [])
             if p.get("bucket") == "stale"}
    return {k for k, r in sd.index.items() if bucket(r) == "technical" and k not in stale}


def link_sources(cache, exclude: set[str] = frozenset()) -> dict[str, dict]:
    """v26 (C37.F): norm url -> {"links"} of the cached posts site_posts would take as link sources (not the
    homepage, utility or about-the-site pages, nor `exclude`), from the corpus cache alone: no request (site_posts
    resolves duplicate addresses through WordPress)."""
    out: dict[str, dict] = {}
    for e in cache.posts.values():
        link = str(e.get("link") or "")
        path = urlsplit(link).path
        if link and path.strip("/") and not is_utility(link) and not NOT_A_LINK_SOURCE.search(path) \
                and norm_url(link) not in exclude:
            out[norm_url(link)] = {"links": e.get("links") or []}
    return out


def _no_slots(ctx: Ctx, site: Site, wp, jobs: list[dict], free: dict, deadline: float, history: list[dict],
              held: dict | None = None) -> dict:
    """The run when no save can be sent (C36.A): the incremental corpus sync (the listing is read anyway; it keeps
    the cache current and measures other writers' re-dating, C36.E), the live re-checks of earlier saves, the day's
    log; no link checks, no reads to plan. v26 (C37.F): `jobs` are those a free slot would let go (kinds churn or a
    missing helper hold are counted in `held`, never as planned), and the links to noindexed pages are reported from
    the synced corpus (no request)."""
    out: dict = {"planned": len(jobs), "applied": 0, "log": []}
    if held:
        out["held"] = dict(held)
    if free.get("free"):
        held = allocation.summary(site.domain, ctx.day) or {}
        out["write_slots_reserved"] = {k: n for k, n in (held.get("quota") or {}).items()
                                       if allocation.STEP_OF.get(k) != "fix"}
        ctx.log(f"[{site.domain}] fixer: the {free['free']} free write slot(s) are held for higher-value writes of later "
                f"steps ({out['write_slots_reserved']}): nothing planned")
    else:
        out["write_budget_full"] = {"code": free.get("code"), "frees_on": free.get("frees_on"),
                                    "frees_at": free.get("frees_at"), "planned": len(jobs), "why": allocation.budget_text(free)}
        ctx.log(f"[{site.domain}] fixer: {allocation.budget_text(free)}: {len(jobs)} planned jobs wait, no link checks")
    try:
        cache = wpcorpus.sync(wp, site.domain, post_summary, also=_recent_saves(site, history), log=ctx.log)
        out["corpus"] = dict(cache.stats)
        out["churn"] = churn.observe(site.domain, cache.posts.values(), source="corpus", log=ctx.log)
        try:
            out["links_to_noindexed"] = pagestate.links_to_noindexed(
                site.domain, link_sources(cache, _rejected(site.domain)), ctx.day)
        except Exception as exc:  # noqa: BLE001 - a report only
            ctx.log(f"[{site.domain}] links to noindexed pages not counted ({type(exc).__name__})")
    except NoAccess:
        raise
    except Exception as exc:
        ctx.log(f"[{site.domain}] listing for churn not read ({type(exc).__name__})")
    stored = recheck_stored(site, ctx.day, workers=link_workers(site), until=max(deadline, time.monotonic() + STORED_FLOOR), wp=wp)
    if stored["rechecked"]:
        out["rechecked"] = stored
        ctx.log(f"[{site.domain}] earlier saves checked again past page caches: {stored['rechecked']}, {stored['live']} now live")
    allocation.release(site.domain, "fix", ctx.day)
    write_fix_log(ctx.day, site.domain, [])
    return out


def baselines(domain: str, day, recs: list[dict]) -> None:
    """v25 (C36.F): the stored numbers of the page each change of a batched save is measured on (a link's target,
    else the post), once per page and kind, in one write. Never stops a save that was already sent."""
    from .. import experiment
    items = list(dict.fromkeys((r.get("target") or r.get("url") or "", r.get("fix") or "") for r in recs))
    items = [(u, k) for u, k in items if u]
    if not items:
        return
    try:
        experiment.snapshot_many(domain, items, day)
        experiment.forget()
    except Exception:  # noqa: BLE001
        pass


def _job_worth(site: Site):
    """Sort key of a fixer job across posts: the allocation's ranking (allocation.score) of the job's page."""
    try:
        from ..searchdata import load as load_search
        sd = load_search(site.domain)
    except Exception:
        sd = None

    def worth(j: dict) -> tuple:
        url = j.get("target") or j.get("url") or ""
        return allocation.score({"kind": j["fix"], "url": url, "value": sd.page_value(url) if sd is not None else 0.0})[:2]
    return worth


def _lead_kind(batch) -> str:
    """The kind a batch's save is counted as: its most valuable change (a broken path before a redirect hop)."""
    kinds = [c["fix"] for c in batch.changes]
    return min(kinds, key=lambda k: allocation.score({"kind": k, "url": "", "value": 0})) if kinds else "internal_links"


def recheck_stored(site: Site, day, limit: int = RECHECK_STORED, workers: int = RECHECK_WORKERS,
                   until: float | None = None, now: datetime | None = None, wp=None) -> dict:
    """Saves from earlier days left saved or unverified (the old re-check read a CDN copy), and today's earlier runs'
    saves left unverified (their check got no answer) once UNVERIFIED_AGE has passed since the save (`at`, UTC; `now`
    defaults to the clock), get another look past page caches: at most `limit` GETs per site per run, least recently
    re-checked first, `workers` at a time, once a day (`rechecked`: the day, `rechecks`: how many) for
    RECHECK_SAVED_DAYS days after the save (v14; it was once and never again). One that shows the change becomes live.
    When the public page cannot be judged from this runner (a bot wall: plantastichaven's Cloudflare answers 403) and
    `wp` (the logged-in WordPress) is given, a body fix is judged on WordPress's rendered content of the post
    (authenticated REST, `verified_by` "rest_rendered") and an SEO field only on a crawler audit fetched after the save
    ("crawl_served"; the stored field sets `stored_confirmed`; review R3, confirm_walled). With `until`
    (fixer time) none is started after it, and those keep their place for the next run. Returns {"rechecked", "live",
    "rest"}."""
    now = now or datetime.now(timezone.utc)
    p = store.data("fixes", f"{site.domain}.json")
    history = store.read_json(p, None)
    if not isinstance(history, list):
        return {"rechecked": 0, "live": 0}
    since = str(day - timedelta(days=RECHECK_SAVED_DAYS)) if hasattr(day, "isoformat") else ""
    if window_ended(history, day):          # v19 (C28.I): written at once, whatever the fetches below do
        store.write_json(p, history)
    undone = undone_links(history)
    todo = [r for r in history if isinstance(r, dict) and r.get("fix") in RECHECKABLE and r.get("url")
            and not is_undone(r, undone)                                         # v19: the owner unlinked it
            and r.get("result") in ("saved", "unverified") and not r.get("final") and str(r.get("rechecked") or "") != str(day)
            and (str(r.get("date", "")) >= since or not r.get("rechecked"))     # an older save never looked at: once
            and (str(r.get("date", "")) < str(day) or r.get("result") == "unverified" and _old_enough(r, now))]
    # v19 (C28.B, review): no record starves. First the last call: records looked at before whose window closes
    # within LAST_CALL_DAYS (plantastichaven 12-10/12-11: 30 new saves took all 30 slots while three faq_schema saves
    # aged toward the window's end); then the saves never re-checked, oldest first (each waits its turn, however many
    # come after it; within a day the last written first, as before); then the least recently re-checked.
    last = str(day - timedelta(days=RECHECK_SAVED_DAYS - LAST_CALL_DAYS)) if hasattr(day, "isoformat") else ""
    again = sorted([r for r in todo if r.get("rechecked")], key=lambda r: (str(r.get("rechecked")), str(r.get("date") or "")))
    urgent = [r for r in again if str(r.get("date") or "") < last]
    fresh = sorted([r for r in todo if not r.get("rechecked")][::-1], key=lambda r: str(r.get("date") or ""))
    rest = [r for r in again if str(r.get("date") or "") >= last]
    todo = (urgent + fresh + rest)[:limit]
    if not todo:
        return {"rechecked": 0, "live": 0}
    # v24: one cache-bypassing GET per page serves each of its records (32 records, 27 pages on 2026-12-16)
    urls = list(dict.fromkeys(r["url"] for r in todo))
    if until is None:
        got = pmap(lambda u: fetch_as(busted(u), "Googlebot"), urls, workers=workers)
    elif time.monotonic() >= until:
        return {"rechecked": 0, "live": 0}
    else:
        with retry_budget(until - time.monotonic()):
            got = pmap(lambda u: fetch_as(busted(u), "Googlebot"), urls, workers=workers, until=until,
                       clock=time.monotonic)
    by_url = dict(zip(urls, got))
    pages = [by_url[r["url"]] for r in todo]
    done = [(rec, live) for rec, live in zip(todo, pages) if live is not None]
    if not done:
        return {"rechecked": 0, "live": 0}
    up = rest = 0
    for rec, live in done:
        rec["rechecked"], rec["rechecks"] = str(day), int(rec.get("rechecks") or 0) + 1
        why = _live_ok(live)
        final = redirected_page(rec, live) if why and walled(live) else ("" if why else served_elsewhere(rec, live))
        if final:                   # v19 (C28.A): another page answers at this address: never judged live
            rec["served_elsewhere"] = final
            why = f"the address redirects to {final}: the saved post is not the page served there"
        elif not why:
            rec.pop("served_elsewhere", None)      # served at its own address again (v19 review)
        if not why and visible(rec, live.text):
            rec.update(result="live", live_status=live.status, detail=f"{rec.get('detail', '')}; confirmed on a cache-bypassing fetch on {day}")
            up += 1
            continue
        # only a bot wall sends the check to WordPress's own copy: a real error (500, 404, no answer) is the page's state
        if why and not final and walled(live) and (how := confirm_walled(rec, wp)):
            rec.update(result="live", verified_by=how,
                       detail=f"{rec.get('detail', '')}; the public page is walled for this runner ({why}); confirmed in "
                              f"{WALLED_HOW[how]} on {day}")
            up += 1
            rest += 1
            continue
        why = why or 'change not on the page'
        if rec.get("stored_confirmed"):
            why += "; the SEO field holds the new text, the served page waits for a crawl after the save"
        note = f"not confirmed on a cache-bypassing fetch on {day} ({why})"
        # one note per record, the latest: a daily re-check must not grow the detail without end
        base = re.sub(r"; not confirmed on (?:a cache-bypassing fetch on )?\d{4}-\d{2}-\d{2} \([^)]*\)$", "", str(rec.get("detail", "")))
        rec["detail"] = f"{base}; {note}"
    store.write_json(p, history)
    return {"rechecked": len(done), "live": up, **({"rest": rest} if rest else {})}


def walled(live) -> bool:
    """The live page answered a bot wall for this runner (a challenge page, or 401/403/429), not its own state."""
    return live is not None and (is_challenge(live.status, live.headers or {}, live.text or "") or live.status in WALL_STATUS)


SEO_FIELD_FIXES = ("meta_trim", "seo_meta") + SEO_AUTO


def confirm_walled(rec: dict, wp) -> str:
    """When the public page is walled for this runner, what can still decide (v14 for body fixes, C25.7 and review R3
    for SEO fields): a body fix (BODY_FIXES) on the post's rendered content read logged in ("rest_rendered"). An SEO
    field (meta_trim, seo_meta, seo_title, seo_description) is live only when the crawler's page audit, fetched after
    the save with HTTP 200, shows the served title / meta description equal to the text written ("crawl_served",
    served_after_save): the field the plugin stores (helper read) only says the write landed, not what the page
    serves (a template or another plugin can override it), so a match there sets `stored_confirmed: true` and the
    record stays saved/unverified for the daily re-checks. Every field the save wrote with text of its own counts,
    never a template. Returns how it was confirmed live, or "" (the record stays as it was)."""
    if rec.get("fix") in BODY_FIXES:
        if wp is None or not rec.get("post_id"):
            return ""
        html_ = rendered_content(wp, rec)
        return "rest_rendered" if html_ and visible(rec, html_) else ""
    if rec.get("fix") in SEO_FIELD_FIXES:
        want = seo_written(rec)
        if not want:
            return ""
        read = getattr(wp, "get_seo_meta", None) if wp is not None and rec.get("post_id") else None
        if read is not None:
            try:
                now = read(rec.get("kind") or "posts", int(rec["post_id"]))
            except Exception:
                now = None
            if isinstance(now, dict):
                rec["stored_confirmed"] = all(_plain(now.get(f)) == _plain(v) for f, v in want.items())
        return "crawl_served" if served_after_save(rec, want) else ""
    return ""


def seo_written(rec: dict) -> dict:
    """{field: text} of the title / description a SEO-field save wrote with text of its own (never a template)."""
    return {f: v for f, v in (rec.get("after") or {}).items()
            if f in ("title", "description") and v and not TEMPLATE_VAR.search(str(v))}


def served_after_save(rec: dict, want: dict | None = None) -> bool:
    """The crawler's page audit of the record's page was fetched after the save (its `checked` day later than the
    save's day), answered 200, and serves every written field exactly (`title`, `meta_description`)."""
    want = want if want is not None else seo_written(rec)
    url = str(rec.get("url") or "")
    if not want or not url:
        return False
    domain = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    rows = store.read_json(store.data("audit", f"{domain}.json"), {}) or {}
    k = norm_url(url)
    row = next((r for r in (rows.values() if isinstance(rows, dict) else []) if isinstance(r, dict) and r.get("url")
                and norm_url(str(r["url"])) == k), None)
    if not row or str(row.get("status")) != "200" or str(row.get("checked") or "")[:10] <= str(rec.get("date") or "")[:10]:
        return False
    served = {"title": row.get("title"), "description": row.get("meta_description")}
    return all(_plain(served[f]) == _plain(v) for f, v in want.items())


WALLED_HOW = {"rest_rendered": "WordPress's rendered content of the post (authenticated REST)",
              "crawl_served": "the crawler's page audit fetched after the save (HTTP 200, the served title/description)",
              "rest_seo_meta": "the SEO plugin's stored field, read through the AEO helper"}   # before review R3: kept for old records


def rendered_content(wp, rec: dict) -> str:
    """WordPress's rendered content of the record's post (authenticated REST, context view): what the_content
    outputs now, never a cached page. "" when it cannot be read."""
    get = getattr(wp, "rendered", None)
    if get is None:
        return ""
    try:
        return get(rec.get("kind") or "posts", int(rec["post_id"])) or ""
    except Exception:
        return ""


def run_notes(log: list[dict], info: list[dict], apply: bool) -> dict:
    """What a run record must say for "planned N, applied 0" to read right (v14, C24.K): `plan_only` for a run without
    --apply (it saves nothing by design: the 2026-12-09 14:45 dispatch), `held` for posts this engine or a sibling saved
    within EDIT_HOLD_DAYS (deferred, tried again on a later run)."""
    out: dict = {}
    held = sum(1 for r in log + info if r.get("result") == "deferred" and str(r.get("detail") or "").startswith("held"))
    if held:
        out["held"] = held
    if not apply:
        out["plan_only"] = True
    return out


OUTCOME_TOP = 3                 # reasons per outcome in the run record


_BUSY = re.compile(r"^waiting:|\bheld\b|already takes an engine link this run|used up", re.I)


def _reason_key(detail: str, result: str = "") -> str:
    """A skip or defer reason without its addresses, post ids and counts, so like reasons count together: the clause
    that decided it (a wait for a deferral, the Related verdict for a link skip), else the first clause."""
    clauses = [c.strip() for c in str(detail or "").split(";") if c.strip()]
    pick = next((c for c in clauses if result == "deferred" and _BUSY.search(c)), "") \
        or next((c for c in clauses if c.startswith("Related line:")), "") or (clauses[0] if clauses else "")
    if pick.startswith("Related line:") and clauses and clauses[0].startswith("no published post has an anchor phrase"):
        pick = "no anchor phrase in any post; " + pick
    text = re.sub(r"https?://\S+|/[a-z0-9][a-z0-9/_.-]*/:?", "<url>", pick)
    text = re.sub(r"\d{4}-\d{2}-\d{2}", "<date>", text)
    text = re.sub(r"\d{4,}", "N", text)          # post ids; counts and HTTP statuses stay
    return " ".join(text.split())[:140] or "(no reason given)"


def outcome_notes(log: list[dict]) -> dict:
    """The planned jobs that were not applied, for the run record (v15, C25.5): {"outcomes": {result: count}} for every
    result other than live/saved/unverified/unconfirmed (skipped, deferred, error, no access, planned...), and
    {"reasons": {result: [[reason, count], ...]}}: the OUTCOME_TOP most common reasons of skips and defers, addresses and
    numbers left out. planned = applied + the outcomes (a dry run's "planned" included)."""
    counts: Counter = Counter()
    reasons: dict[str, Counter] = {}
    for r in log:
        res = str(r.get("result") or "")
        if res in COUNTED:
            continue
        counts[res] += 1
        if res in ("skipped", "deferred", "error"):
            reasons.setdefault(res, Counter())[_reason_key(r.get("detail") or "", res)] += 1
    if not counts:
        return {}
    return {"outcomes": dict(counts),
            "reasons": {k: [[t, n] for t, n in c.most_common(OUTCOME_TOP)] for k, c in reasons.items()}}


BACKUP_DAY = re.compile(r"-(\d{4}-\d{2}-\d{2})(?:-[A-Za-z0-9_+]+)?\.(?:html|json)(?:\.gz)?$")


def prune_backups(domain: str, day, keep_days: int = BACKUP_KEEP_DAYS) -> int:
    """Delete this site's backups older than `keep_days` (WordPress keeps revisions of every save). A backup that a
    record from the last `keep_days` still names (an unlink, a revert, a refresh: any "backups/…" path in
    data/fixes or data/refresh) is kept, and nothing is pruned while either file cannot be read. Returns how many."""
    folder = store.path("backups", domain)
    if not folder.is_dir():
        return 0
    cutoff = str(day - timedelta(days=keep_days))
    rows = []
    for p, pick in ((store.data("fixes", f"{domain}.json"), lambda d: d if isinstance(d, list) else None),
                    (store.data("refresh", f"{domain}.json"), lambda d: (d.get("items") or []) if isinstance(d, dict) else None)):
        if p.exists():
            got = pick(store.read_json(p, None))
            if got is None:
                return 0             # unreadable: a reference could be missed
            rows += got
    named = set()
    for r in rows:
        text = json.dumps(r, ensure_ascii=False).replace("\\\\", "/")
        dates = re.findall(r"\b(20\d\d-\d\d-\d\d)\b", text)
        if dates and max(dates) >= cutoff:
            named.update(m.rstrip("/") for m in re.findall(r"backups/[^\"\s]+", text))
    gone = 0
    for f in sorted(folder.iterdir()):
        m = BACKUP_DAY.search(f.name)
        if not f.is_file() or not m or m.group(1) >= cutoff or f"backups/{domain}/{f.name}" in named:
            continue
        f.unlink()
        gone += 1
    return gone


def moved_today(site: Site, day) -> int:
    """Saves on this site today that moved a modified date (non-substantive fixes, earlier runs today included). The
    records of one batched save share its time (`at`) and count once."""
    seen, n = set(), 0
    for f in store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []:
        if not (f.get("date") == str(day) and f.get("fix") in NON_SUBSTANTIVE and not f.get("kept_modified")
                and (f.get("result") in COUNTED or f.get("fix") in ALWAYS_CAPPED and bool(f.get("after")))):   # reverted too
            continue
        key = (f.get("post_id") or f.get("url"), f.get("at")) if f.get("at") and f.get("batch") else id(f)
        if key not in seen:
            seen.add(key)
            n += 1
    return n


def _recent_saves(site: Site, history: list[dict]):
    """For the corpus sync: post ids and links saved by a sibling engine or this engine since `since` (a day). Those
    saves may have kept the modified date, so the listing alone would not show them."""
    def also(since: str) -> set[str]:
        out: set[str] = set()
        for r in history:
            if isinstance(r, dict) and str(r.get("date") or "") >= since and r.get("result") in COUNTED:
                out.update(x for x in (str(r.get("post_id") or ""), r.get("url") or "") if x)
        # consolidate's keeper saves (a merge, an `aeo unmerge` restore) are recorded only in data/consolidate and may
        # keep the modified date: both posts of such a record are read again (v19 review)
        for r in store.read_json(store.data("consolidate", f"{site.domain}.json"), []) or []:
            if isinstance(r, dict) and any(isinstance(e, dict) and str(e.get("day") or "") >= since
                                           for e in r.get("keeper_saves") or []):
                for side in ("keeper", "weak"):
                    s = r.get(side) if isinstance(r.get(side), dict) else {}
                    out.update(x for x in (str(s.get("post_id") or ""), str(s.get("url") or "")) if x)
        co = coord.active()
        if co is not None:
            try:
                for c in co.siblings(site.domain):
                    if c.kind == "edit" and c.day >= since:
                        out.update(x for x in (c.post_id, c.url) if x)
            except Exception:       # coordination never stops a run
                pass
        return out
    return also


def run(ctx: Ctx, site: Site, apply: bool = False) -> dict:
    _BUDGET_SPENT[site.domain] = ""                 # v24: this run asks the write budget afresh, then remembers a spent one
    try:
        return _run(ctx, site, apply)
    finally:
        _BUDGET_SPENT.pop(site.domain, None)


def _run(ctx: Ctx, site: Site, apply: bool = False) -> dict:
    allowed = ctx.cfg.fixes_for(site)
    if not allowed or not site.wordpress:
        return {"planned": 0, "reason": "no auto_fix enabled" if site.wordpress else "not WordPress"}
    started = time.monotonic()
    deadline = started + FIX_BUDGET                 # the site's whole fix step
    save_cutoff = deadline - RECHECK_RESERVE        # no save starts after this: what is left waits for the next run
    timing: dict[str, float] = {}

    def lap(name: str, since: float) -> float:
        now = time.monotonic()
        timing[name] = round(timing.get(name, 0.0) + now - since, 1)
        return now
    if apply and not auth_for(site.domain):
        return {"planned": 0, "reason": f"no WP_AUTH_{re.sub(r'[^A-Za-z0-9]', '_', site.domain).upper()} secret"}
    plan_notes: dict = {}
    jobs = plan(ctx, site, allowed, plan_notes)
    if apply and jobs:
        actions = action_plan(ctx, site, jobs)
        check = validate_plan(actions)
        store.write_json(store.data("fixes", "plans", f"{site.domain}-{ctx.day}.json"), {"actions": actions, "validation": check})
        if check.get("status") == "blocked":
            ctx.log(f"[{site.domain}] fixer blocked by the action-plan check: {'; '.join(check.get('errors', []))[:300]}")
            store.log_run("fix", site.domain, "blocked by the action-plan safety check", ctx.day)
            return {"planned": len(jobs), "applied": 0, "reason": "blocked by the action-plan safety check"}
    wp = WordPress(site.domain)
    try:
        wp.read_workers = link_workers(site)        # a full corpus read takes listing pages this many at a time
    except AttributeError:
        pass
    if apply:   # a Tier A save a stopped run left "saving" is settled first: it holds the post only if it landed
        try:
            from .tier_a import reconcile as tier_a_reconcile
            tier_a_reconcile(ctx, site, wp)
        except Exception as exc:
            ctx.log(f"[{site.domain}] tier A reconcile: {type(exc).__name__}: {str(exc)[:120]}")
    # one ping per run: with the helper, non-substantive saves keep the post's modified date and are not capped
    keep = "keep_modified" in (wp.helper_features() if hasattr(wp, "helper_features") else frozenset())
    cap = ctx.cfg.daily_cap_for(site)
    # with the helper only the saves that moved a date anyway count (duplicate_draft, a keep that did not hold)
    moved = moved_today(site, ctx.day)
    if not keep and (any(j["fix"] in NON_SUBSTANTIVE for j in jobs) or {"internal_redirect", "internal_404"} & set(allowed)):
        ctx.log(f"[{site.domain}] no AEO helper: markup and link saves move modified dates; {max(0, cap - moved)} of {cap} left today")
    history = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
    history = history if isinstance(history, list) else []
    slots = None              # v25 (C36.A): how many saves this run may plan (None: not an applying run, no limit)
    # v25 (C36.E): a kind-level shortcut of the same churn.defer the one gate (allocation.writable) asks per page
    waits = {k: why for k in allowed if apply and (why := churn.defer(site.domain, ctx.day, k))}
    if apply and not keep:
        # v25 (C36.E): 21 of the 22 saves that moved a modified date (2026-12-01..10) were new internal links on
        # sites without the AEO helper, spent from non_substantive_daily_cap. A new link fixes nothing broken: without
        # the helper it waits instead of moving a date
        waits.update({k: ("no AEO helper on the site: a new link would move the post's modified date; it waits for "
                          "the helper (C36.E)") for k in allowed if k == "internal_links" and k not in waits})
    if apply:
        slots, budget = _fix_slots(ctx, site)
        if not slots:         # nothing could be sent: no corpus read, no link checks, no planning reads
            # v26 (C37.F): what churn or a missing helper holds is no job waiting for the budget
            held = Counter("no_helper" if waits[j["fix"]].startswith("no AEO helper") else "churn"
                           for j in jobs if j["fix"] in waits)
            return _no_slots(ctx, site, wp, [j for j in jobs if j["fix"] not in waits], budget, deadline, history,
                             held=dict(held))
    if waits:
        ctx.log(f"[{site.domain}] fixer: {', '.join(sorted(waits))} wait: {next(iter(waits.values()))}")
        allowed = [k for k in allowed if k not in waits]
    early = [{"date": str(ctx.day), "url": j["url"], "target": j.get("target"), "fix": j["fix"], "result": "deferred",
              "detail": waits[j["fix"]], "held": "churn"} for j in jobs if j["fix"] in waits]
    jobs = [j for j in jobs if j["fix"] not in waits]
    tag = f"{ctx.day}-{secrets.token_hex(4)}"     # marks this run's journal entries (journal)
    log: list[dict] = list(early) if apply else []
    pending: list[dict] = []
    first_save = None
    corpus = rank = cache = None
    listing_failed = False
    out_extra: dict = {}
    eligible, broken, _ = redirect_findings(site) if "internal_redirect" in allowed else ({}, [], "")
    finals: dict = {}
    # every job waits on the daily cap: listing every post would buy nothing
    no_save = not keep and moved >= cap and all(j["fix"] in NON_SUBSTANTIVE for j in jobs)
    if no_save:
        ctx.log(f"[{site.domain}] daily cap of {cap} date-moving saves reached: post listing skipped, every job waits")
    elif any(j["fix"] in ("internal_links", "internal_redirect") for j in jobs) or {"internal_redirect", "internal_404"} & set(allowed):
        try:
            from ..searchdata import load as load_search
            from .indexation import bucket
            sd = load_search(site.domain)
            stale = {norm_url(p["url"]) for p in (store.read_json(store.data("indexation", f"{site.domain}.json"), {}) or {}).get("pages", [])
                     if p.get("bucket") == "stale"}
            rejected = {k for k, r in sd.index.items() if bucket(r) == "technical" and k not in stale}
            t0 = time.monotonic()
            cache = wpcorpus.sync(wp, site.domain, post_summary, also=_recent_saves(site, history), log=ctx.log)
            lap("corpus", t0)
            dupes: list = []
            corpus = site_posts(wp, exclude=rejected, duplicates=dupes, cache=cache)
            rank = lambda k: sd.page_value(corpus[k]["post"]["link"])
            ctx.log(f"[{site.domain}] corpus: {len(cache.posts)} published posts and pages ({cache.stats.get('mode')}, "
                    f"{cache.stats.get('read', 0)} read, {cache.stats.get('seconds')} s); {len(corpus)} can carry links")
            out_extra["corpus"] = dict(cache.stats)
            out_extra["churn"] = churn.observe(site.domain, cache.posts.values(), source="corpus", log=ctx.log)
            out_extra["links_to_noindexed"] = pagestate.links_to_noindexed(site.domain, corpus, ctx.day)
            if apply:
                duplicates_found(ctx, site, dupes)
            if dupes:
                ctx.log(f"[{site.domain}] {len(dupes)} addresses have two published posts: " + "; ".join(d["url"] for d in dupes[:3]))
        except NoAccess:
            raise
        except Exception as exc:      # fall back to the planner's sources, read one by one
            ctx.log(f"[{site.domain}] internal_links: could not read all posts ({type(exc).__name__}); trying the planned sources only")
            corpus = rank = cache = None
            listing_failed = True
    info: list[dict] = []
    edits = own_edits(site, ctx.day, history)

    def holds(url, post_id=None):
        return _sibling_hold(site, url, ctx.day, post_id) or _own_hold(edits, url, post_id)
    linkable = [k for k in ("internal_redirect", "internal_404") if k in allowed]
    if corpus is not None and linkable:
        t0 = time.monotonic()
        extra, info, stats = link_pass(ctx, site, corpus, cache, [k for k in allowed if k not in ("internal_redirect", "internal_404")
                                                                  or k in linkable], history, hold=holds,
                                       until=min(t0 + LINK_CHECK_BUDGET, save_cutoff - SAVE_WINDOW), cap=slots)
        lap("links", t0)
        out_extra["links_checked"] = stats
        ctx.log(f"[{site.domain}] links in running text: {stats['addresses']} addresses, {stats['resolved']} resolved "
                f"({stats['known']} remembered, {stats['left']} left for later runs), {stats['fixable_redirects']} redirects to fix, {stats['dead']} dead")
        if extra and apply and validate_plan(action_plan(ctx, site, extra)).get("status") == "blocked":
            extra = []
        jobs = [j for j in jobs if j["fix"] != "internal_redirect"] + extra     # the pass covers the crawler's findings
    elif broken:
        ctx.log(f"[{site.domain}] {len(broken)} links in posts point at a 404 (crawler; fixed from the corpus when it can be read): "
                + "; ".join(f"{b['href']} in {b['source']}" for b in broken[:3]))
    room = None if keep else max(0, cap - moved)
    if slots is not None:          # v25 (C36.A): no more posts are planned than the run may save
        room = slots if room is None else min(room, slots)
    b = Batcher(ctx, site, wp, apply, keep, room, edits)
    singles: list[tuple[dict, dict | None]] = []

    def deferred(job, detail):
        return {"date": str(ctx.day), "url": job["url"], "target": job.get("target"), "fix": job["fix"], "result": "deferred",
                "detail": detail}
    cap_note = (f"{cap} saves that move a modified date already made on {site.domain} today (non_substantive_daily_cap)"
                "; the AEO helper (infra/install_helper.py) lets these fixes keep dates")
    body = [j for j in jobs if j["fix"] in BATCH_ORDER and j["fix"] != "internal_links"]
    # v25 (C36.B): across posts the most valuable job plans first (a broken path before a redirect hop); BATCH_ORDER
    # stays the order of the changes inside one post (save_batch)
    worth = _job_worth(site)
    best: dict[str, tuple] = {}
    for i, j in enumerate(body):        # a post's rank: its most valuable job, then where the planner put it
        k = norm_url(j["url"])
        best[k] = min(best.get(k, (9, 0, i)), (*worth(j), i))
    body.sort(key=lambda j: (best[norm_url(j["url"])], BATCH_ORDER.index(j["fix"])))
    link_jobs = [j for j in jobs if j["fix"] == "internal_links"]
    rel = Relevance(corpus) if corpus is not None and link_jobs else None
    today_related = sum(1 for r in history if isinstance(r, dict) and r.get("date") == str(ctx.day) and r.get("how") == "related"
                        and r.get("result") in COUNTED)
    related = {"left": max(0, link_budget(site)[1] - today_related),
               "used": {x for r in history if isinstance(r, dict) and r.get("how") == "related" and r.get("result") in COUNTED
                        for x in (norm_url(r.get("url") or ""), str(r.get("post_id") or "")) if x}}
    budget_note = (f"time budget: this site's fix step has used {FIX_BUDGET - RECHECK_RESERVE:.0f} of its {FIX_BUDGET:.0f} s "
                   "(the rest is kept for the live check of today's saves); tried again next run")
    late = 0
    t_plan = time.monotonic()
    for j in body:       # a crawler or audit job names only an address: the corpus knows its post (the served copy)
        if not j.get("post") and corpus is not None and (e := corpus.get(norm_url(j["url"]))):
            j["post"] = e["post"]
    pre = [j["post"] for j in body if j.get("post") and not b.hold(j["url"], j["post"].get("id"))]
    b.prefetch(pre[:room] if room is not None else pre, link_workers(site), until=save_cutoff)
    for job in body + link_jobs:
        fix = job["fix"]
        if apply and time.monotonic() >= save_cutoff:     # no save could start: the job is not even read
            log.append(deferred(job, budget_note))
            late += 1
            continue
        try:
            if fix == "internal_links":
                rec = link_job(ctx, site, job, corpus, rank, b, rel, related)
                if listing_failed and rec["result"] == "skipped":
                    rec["result"] = "deferred"   # the post list could not be read: not a verdict on this wording
                log.append(rec)
                continue
            rec = {"date": str(ctx.day), "url": job["url"], "fix": fix, "result": "skipped", "detail": ""}
            if not b.can_open(job["url"], job.get("post")):
                log.append(deferred(job, cap_note))
                continue
            p = job.get("post") or {}
            if held := b.hold(job["url"], p.get("id")):
                log.append(deferred(job, held))
                continue
            # v25 (C36): the one write gate; Google's verdict never refuses here (check_before_save decides)
            if why := (allocation.writable(site.domain, job["fix"], job["url"], ctx.day, target=job.get("target"))
                       if apply else pagestate.blocked(site.domain, job["url"], ctx.day, live_only=True)):
                rec["detail"] = why
                log.append(rec)
                continue
            post = b.read(job["url"], p.get("kind"), p.get("id"), copy=p)
            if not post:
                rec["detail"] = "no published post/page with this URL"
                log.append(rec)
                continue
            if not p and (held := b.hold(job["url"], post["id"])):
                log.append(deferred(job, held))
                continue
            if fix == "affiliate_rel":
                apply_fn, check_fn = affiliate_change()
                planned = "would add rel=\"sponsored\" to {links} affiliate links in post {id}"
                done = 'rel="sponsored" added to {links} affiliate links'
                none = ("no affiliate link in the post's content lacks sponsored or nofollow; the audit's count can include "
                        "links the theme, a widget or a plugin adds, and an audit made before links to a network's own "
                        "site (impact.com, partnerstack.com) or to Amazon sites other than the store stopped counting; "
                        "those are citations and are left as they are")
            elif fix == "faq_schema":
                raw = b.working(post)
                if "FAQPage" in raw or FAQ_MARK in raw:
                    live = fetch_as(job["url"], "Googlebot")
                    rec["detail"] = HIDDEN_FAQ if live.status == 200 and "FAQPage" not in live.text else "FAQPage already in the post"
                    log.append(rec)
                    continue
                pairs = (job.get("row") or {}).get("faq_pairs") or []
                if len(pairs) < 2:
                    rec["detail"] = "fewer than 2 visible Q&A pairs"
                    log.append(rec)
                    continue
                apply_fn, check_fn = faq_change(job["url"], pairs)
                planned, done, none = "would save post {id}", f"FAQPage JSON-LD from {len(pairs)} visible Q&A pairs", "FAQPage already in the post"
            elif fix in ("internal_redirect", "internal_404"):
                mapping = job.get("mapping")
                if mapping is None:          # a crawler job: the listing failed, so its addresses are checked one by one
                    mapping, why, passing = crawler_mapping(site, wp, job, eligible, finals)
                    if not mapping:
                        rec.update(detail="; ".join(why) or "no redirecting address to change", **({"result": "deferred"} if passing else {}))
                        log.append(rec)
                        continue
                    job["redirects"] = [eligible[k]["href"] for k in mapping]
                apply_fn, check_fn = links_change(fix, mapping, job.get("unlink") or ())
                rec["redirects" if fix == "internal_redirect" else "dead"] = (
                    {eligible.get(k, {}).get("href") or h: mapping[k] for k, h in zip(mapping, job.get("redirects") or mapping)}
                    if fix == "internal_redirect" else job.get("dead") or [])
                if fix == "internal_redirect":
                    planned = "would point {links} links in post {id} at the final address of their redirect"
                    done = "{links} internal links now point at the final address instead of a 301/308 redirect"
                else:
                    planned = "would fix {links} links to a 404 in post {id} ({unlinked} unlinked, anchor text kept)"
                    done = "{links} links to a 404 fixed: pointed at the post with the same slug, or unlinked keeping the anchor text"
                none = ("no such link in the post's running text (callouts, quotes, tables, product boxes and reference lists "
                        "are left alone; a link the theme or a widget adds is not in the post)")
            else:
                singles.append((job, None))
                continue
            if not b.add(post, fix, rec, apply_fn, check_fn):
                rec["detail"] = none
                log.append(rec)
                continue
            fmt = {"links": rec.get("links", 0), "id": post["id"], "unlinked": rec.get("unlinked", 0)}
            rec.update(result="planned", detail=planned.format(**fmt), done=done.format(**fmt))
            log.append(rec)
        except NoAccess as exc:
            log.append({"date": str(ctx.day), "url": job["url"], "fix": fix, "result": "no access", "detail": str(exc)})
            b.batches.clear()
            singles = []
            break
        except Exception as exc:  # one post failing must not stop the rest
            log.append({"date": str(ctx.day), "url": job["url"], "target": job.get("target"), "fix": fix, "result": "error",
                        "detail": f"{type(exc).__name__}: {str(exc)[:200]}"})
    singles += [(j, None) for j in jobs if j["fix"] not in BATCH_ORDER]
    stop = any(r["result"] == "no access" for r in log)
    t_saves = lap("plan", t_plan)
    pause = max(POLITE_PAUSE, site.fix_pause)
    last_end: float | None = None

    def pace() -> None:
        """At least `pause` between the end of one save and the start of the next (none after the last)."""
        if last_end is not None and (wait := pause - (time.monotonic() - last_end)) > 0:
            time.sleep(wait)
    for batch in b.ordered():
        if not apply or stop:
            for c in batch.changes:
                c["rec"].pop("done", None)
            continue
        if time.monotonic() >= save_cutoff:
            for c in batch.changes:          # deferred records are not kept: the next run plans them again
                c["rec"].pop("done", None)
                c["rec"].update(result="deferred", detail=budget_note)
            late += 1
            continue
        # v24: a save is planned and the site's WordPress write budget is spent: it waits, without the pause, the
        # journal intent, the fresh re-read or a backup (a job with nothing to change never gets here, review B4)
        if why := _write_budget_refusal(site, batch.base):
            for c in batch.changes:
                c["rec"].pop("done", None)
                c["rec"].update(result="deferred", detail=f"not saved: {why}", held="write_budget")
            continue
        # v25 (C36.C): one capped cache-bypassing look first: a noindexed page or an address that redirects takes no save
        if why := pagestate.check_before_save(site.domain, batch.base, ctx.day):
            for c in batch.changes:
                c["rec"].pop("done", None)
                c["rec"].update(result="skipped", detail=f"not saved: {why}")
            continue
        # v25 (C36.B): the slot goes to this kind only if no higher-value write of a later step holds it
        # (one slot for the one request; each change's baseline is kept on the page it is measured on, after the save)
        if why := allocation.take(site.domain, _lead_kind(batch), ctx.day):
            for c in batch.changes:
                c["rec"].pop("done", None)
                c["rec"].update(result="deferred", detail=f"not saved: {why}", held="write_slots")
            continue
        pace()
        journal_intent(site, ctx.day, tag, batch.base, batch.post.get("id"), dict.fromkeys(c["fix"] for c in batch.changes))
        try:
            save_batch(ctx, site, wp, batch, keep, cache)
        except NoAccess as exc:
            for c in batch.changes:
                c["rec"].update(result="no access", detail=str(exc))
            stop = True
            continue
        except Exception as exc:
            for c in batch.changes:
                c["rec"].update(result="error", detail=f"{type(exc).__name__}: {str(exc)[:200]}")
            last_end = time.monotonic()       # the request may have reached the site: the next save still waits
            continue
        recs = [c["rec"] for c in batch.changes]
        journal(site, recs, tag)
        baselines(site.domain, ctx.day, [r for r in recs if r.get("post_id") and r["result"] in COUNTED])
        if any(r.get("post_id") for r in recs if r["result"] in COUNTED):
            first_save = first_save or time.monotonic()
            pending += [r for r in recs if r["result"] == "saved"]
            if not any(r.get("kept_modified") for r in recs if r["result"] in COUNTED):
                moved += 1
            last_end = time.monotonic()
    touched = {norm_url(batch.base) for batch in b.batches.values() if any(c["rec"]["result"] in ("saved", "unconfirmed", "planned") for c in batch.changes)}
    for job, _ in singles:
        if stop:
            break
        fix = job["fix"]
        try:
            if fix in NON_SUBSTANTIVE and (not keep or fix in ALWAYS_CAPPED) and moved >= cap:
                # not a verdict on the page: deferred jobs are not recorded, so the next run (or day) tries again
                rec = deferred(job, f"{cap} saves that move a modified date already made on {site.domain} today "
                                    "(non_substantive_daily_cap)" + ("" if fix in ALWAYS_CAPPED else
                                                                     "; the AEO helper (infra/install_helper.py) lets these fixes keep dates"))
            elif fix != "duplicate_draft" and (held := b.hold(job["url"])):
                rec = deferred(job, held)
            elif fix == "duplicate_draft" and (held := _sibling_hold(site, job["url"], ctx.day)):
                rec = deferred(job, held)
            elif norm_url(job["url"]) in touched:
                rec = deferred(job, "the post was already saved this run (this fix is not part of that save)")
            elif apply and time.monotonic() >= save_cutoff:
                rec = deferred(job, budget_note)
                late += 1
            elif apply and (why := allocation.why_not(site.domain, fix, ctx.day)):
                rec = {**deferred(job, f"not saved: {why}"), "held": "write_slots"}
            elif apply and fix != "duplicate_draft" and (why := pagestate.check_before_save(site.domain, job["url"], ctx.day)):
                rec = {"date": str(ctx.day), "url": job["url"], "fix": fix, "result": "skipped", "detail": f"not saved: {why}"}
            elif fix == "meta_trim":
                if apply:
                    pace()
                    journal_intent(site, ctx.day, tag, job["url"], (job.get("post") or {}).get("id"), [fix])
                rec = meta_one(ctx, site, wp, job, apply, keep=keep)
            elif fix == "duplicate_draft":
                if apply:
                    pace()
                rec = draft_one(ctx, site, wp, job, apply)
                if apply and (rec["result"] == "live" or rec.get("resolved")):
                    try:
                        duplicate_drafted(ctx, site, rec)
                    except NoAccess:
                        raise
                    except Exception as exc:   # the draft stands: keep its record (and its count against the cap)
                        rec["detail"] = (f"{rec.get('detail', '')}; updating the duplicates file and the owner ask failed "
                                         f"({type(exc).__name__}): the next post listing brings them up to date")
            else:
                if apply:
                    pace()
                    journal_intent(site, ctx.day, tag, job["url"], (job.get("post") or {}).get("id"), [fix])
                rec = apply_one(ctx, site, wp, job, apply, keep=keep)
            if rec.get("result") in ("saved", "unconfirmed", "planned"):
                touched.add(norm_url(job["url"]))   # one edit per post per run
        except NoAccess as exc:
            log.append({"date": str(ctx.day), "url": job["url"], "fix": fix, "result": "no access", "detail": str(exc)})
            break
        except Exception as exc:  # one post failing must not stop the rest
            rec = {"date": str(ctx.day), "url": job["url"], "target": job.get("target"), "fix": fix, "result": "error",
                   "detail": f"{type(exc).__name__}: {str(exc)[:200]}"}
            if apply:
                last_end = time.monotonic()   # as after a save: the request may have reached the site
        if apply and rec.get("post_id") and rec["result"] in COUNTED and not rec.get("at"):
            # when the save went out (UTC): publish-index tells this save's sitemap lastmod from a later real edit
            rec["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        log.append(rec)
        if apply:
            journal(site, [rec], tag)
        if fix in NON_SUBSTANTIVE and not rec.get("kept_modified") and (
                rec["result"] in ("saved", "unconfirmed", "planned")
                or fix in ALWAYS_CAPPED and (rec["result"] in COUNTED or bool(rec.get("after")))):
            moved += 1
        if apply and rec.get("post_id") and rec["result"] in COUNTED + ("error",):   # a save was sent (or may have landed)
            allocation.spend(site.domain, fix, ctx.day, url=rec.get("target") or rec.get("url") or "")
            first_save = first_save or time.monotonic()
            if rec["result"] == "saved":
                pending.append(rec)
            last_end = time.monotonic()
    if cache is not None:          # the published set a Related verdict was made on (related_parked)
        sig = posts_sig(cache.posts)
        for rec in log:
            if isinstance(rec.get("related_verdict"), dict):
                rec["related_verdict"]["posts"] = sig
    for rec in log:
        rec.pop("done", None)
        if rec.get("result") != "no access":
            ctx.log(f"[{site.domain}] {rec['fix']:<11} {rec['result']:<8} {rec['url']} {rec.get('detail', '')}")
    t_check = lap("saves", t_saves)
    if pending:
        recheck(pending, first_save, workers=link_workers(site), until=max(deadline, time.monotonic() + RECHECK_RESERVE),
                wp=wp if apply else None)
        for rec in pending:
            ctx.log(f"[{site.domain}] {rec['fix']:<11} {rec['result']:<8} {rec['url']} live check: HTTP {rec.get('live_status')}")
    if info:
        for r in info:
            ctx.log(f"[{site.domain}] {r['fix']:<11} info     {r['url']} {r['detail']}")
    hidden = [r["url"] for r in log if r.get("detail") == HIDDEN_FAQ]
    if apply and hidden:
        store.add_action(site.domain, (f"{len(hidden)} posts have" if len(hidden) != 1 else "1 post has") + " FAQPage markup in WordPress that never reaches the live page: "
                         "find the plugin or theme setting that strips <script> from post content, e.g. "
                         f"{hidden[0]}", "fix", ctx.owner, link=hidden[0],
                         evidence=f"{len(hidden)} posts on {ctx.day}", key=f"hidden-faqpage-{site.domain}")
    if apply and info:
        store.add_action(site.domain, f"{len(info)} link(s) the engine leaves alone: set by a plugin (e.g. a Link Whisper keyword "
                         f"link) or back in their posts after a fix: {info[0]['detail'][:300]} ({info[0]['url']})", "fix",
                         ctx.owner, link=info[0]["url"],
                         evidence=f"{len(info)} on {ctx.day}; data/fixes/{site.domain}.json result info", when=ctx.day,
                         key=f"links-came-back-{site.domain}")
    stored = pruned = None
    t_stored = lap("recheck", t_check)
    if apply:
        stored = recheck_stored(site, ctx.day, workers=link_workers(site),
                                until=max(deadline, time.monotonic() + STORED_FLOOR), wp=wp)
        lap("stored", t_stored)
        if stored["rechecked"]:
            ctx.log(f"[{site.domain}] earlier saves checked again past page caches: {stored['rechecked']}, {stored['live']} now live")
        from ..growth import stamp
        stamp(site.domain, log)
        history = unjournal(store.read_json(store.data("fixes", f"{site.domain}.json"), []) or [], tag)
        store.write_json(store.data("fixes", f"{site.domain}.json"),
                         history + [r for r in log if r["result"] not in ("planned", "deferred")] + info)
        pruned = prune_backups(site.domain, ctx.day)
        if pruned:
            ctx.log(f"[{site.domain}] {pruned} backups older than {BACKUP_KEEP_DAYS} days removed (WordPress keeps revisions)")
    if cache is not None:
        try:
            cache.write()
        except OSError as exc:
            ctx.log(f"[{site.domain}] corpus cache not written ({type(exc).__name__})")
    write_fix_log(ctx.day, site.domain, log + info)
    out = {"planned": len(jobs), "applied": sum(1 for r in log if r["result"] in APPLIED), "keep_modified": keep, "log": log,
           **out_extra, "timing": {**timing, "plan_reads": b.reads}}
    out.update(run_notes(log, info, apply))
    out.update(outcome_notes(log))
    if plan_notes.get("related_parked"):
        out["related_parked"] = plan_notes["related_parked"]
    if late:
        out["budget_deferred"] = late
        ctx.log(f"[{site.domain}] time budget of {FIX_BUDGET:.0f} s: {late} saves left for the next run")
    if apply:
        allocation.release(site.domain, "fix", ctx.day)     # what the fixer did not use is free for later steps
    if slots_held := sum(1 for r in log if isinstance(r, dict) and r.get("held") == "write_slots"):
        out["write_slots_held"] = slots_held
    if budget_held := sum(1 for r in log if isinstance(r, dict) and r.get("held") == "write_budget"):
        out["write_budget_held"] = budget_held
        ctx.log(f"[{site.domain}] WordPress write budget: {budget_held} planned saves wait for the next run (nothing sent)")
    if info:
        out["info"] = info
    if no_save:
        out["listing"] = "skipped: daily cap reached"
    if broken:
        out["broken_links"] = len(broken)
    if stored and stored["rechecked"]:
        out["rechecked"] = stored
    if pruned:
        out["backups_pruned"] = pruned
    return out


# ---------------- owner-requested removal of one engine link ----------------

ENGINE_A = re.compile(r"<a\b([^>]*)>(.*?)</a\s*>", re.I | re.S)


def remove_engine_link(raw: str, target: str, base: str) -> tuple[str, int]:
    """Unwrap this engine's own links (class aeo-link) to `target`, keeping their text; an engine Related line whose
    link it is goes whole (never a bare "Related:" left behind). Other links are never touched, whoever added them."""
    want, n = norm_url(target), 0
    for m in reversed(list(RELATED_PARA.finditer(raw))):
        a = ENGINE_A.search(m.group(1))
        if not a or not re.search(rf"""\bclass\s*=\s*["']{LINK_MARK}["']""", a.group(1)):
            continue
        href = HREF.search(a.group(1))
        h = html.unescape(next((g for g in href.groups() if g), "")) if href else ""
        if h and norm_url(urljoin(base, h)) == want and (span := related_para_at(raw, m.start(1))):
            raw = raw[:span[0]] + raw[span[1]:]
            n += 1

    def unwrap(m: re.Match) -> str:
        nonlocal n
        attrs = m.group(1)
        if not re.search(rf"""\bclass\s*=\s*["']{LINK_MARK}["']""", attrs):
            return m.group(0)
        href = HREF.search(attrs)
        h = html.unescape(next((g for g in href.groups() if g), "")) if href else ""
        if not h or norm_url(urljoin(base, h)) != want:
            return m.group(0)
        n += 1
        return m.group(2)
    return ENGINE_A.sub(unwrap, raw), n


@_lock_undo   # v20 review: an owner undo goes ahead without a reachable lock store (never over another engine's lock)
def unlink(ctx: Ctx, site: Site, source: str, target: str, apply: bool = False) -> dict:
    """Owner-dispatched (python -m aeo unlink <source> <target> --site D): remove the engine's link to `target`
    from the post at `source`. A backup is written first, the fresh copy is edited, the live page is checked after,
    and the result goes to the fixes log as fix "unlink"."""
    rec = {"date": str(ctx.day), "url": source, "target": target, "fix": "unlink", "result": "skipped", "detail": ""}
    if apply and not auth_for(site.domain):
        rec["detail"] = f"no WordPress login for {site.domain}"
        return rec
    wp = WordPress(site.domain)
    pid = next((r.get("post_id") for r in reversed(store.read_json(store.data("fixes", f"{site.domain}.json"), []) or [])
                if r.get("fix") == "internal_links" and r.get("post_id") and norm_url(r.get("url", "")) == norm_url(source)
                and norm_url(r.get("target") or "") == norm_url(target)), None)
    post = (wp.get("posts", int(pid)) or wp.get("pages", int(pid))) if pid else None
    post = post or wp.find(source)
    if not post:
        rec.update(result="failed", detail="no WordPress post or page at this URL")
        return rec
    rec["post_id"] = post["id"]
    new, n = remove_engine_link(post["raw"], target, source)
    if not n:
        rec.update(result="absent", detail="no engine link to the target in the post")
    elif not apply:
        rec.update(result="planned", detail=f"would remove {n} engine link(s), keeping the text")
    else:
        backup = write_backup(site, post["id"], ctx.day, ["unlink"], post["raw"])
        keep = "keep_modified" in (wp.helper_features() if hasattr(wp, "helper_features") else frozenset())
        try:
            kept = _save(wp, post, new, keep)
        except Exception as exc:      # v20 review: a refused lock, a changed post or a failed save is recorded, never lost
            kept = None
            rec.update(result="failed", backup=backup, detail=f"not saved: {type(exc).__name__}: {str(exc)[:200]}")
    if apply and n and kept is not None:
        rec.update(result="saved", kept_modified=kept, backup=backup,
                   detail=f"removed {n} engine link(s), text kept" + _date_note(keep, kept))
        time.sleep(2)
        live = fetch_as(busted(source), "Googlebot")
        if live.status == 200 and not is_challenge(live.status, live.headers, live.text) and served_elsewhere(rec, live):
            rec["detail"] += f"; the address redirects to {served_elsewhere(rec, live)}: not judged on another page"
        elif live.status == 200 and not is_challenge(live.status, live.headers, live.text):
            still = remove_engine_link(live.text, target, source)[1] > 0     # only the engine's own link counts
            # v19 (C28.C): gone from the served page is the unlink live; a cached copy is looked at again (recheck_stored)
            if not still:
                rec["result"] = "live"
            rec["detail"] += "; the live page still shows a link to the target, on a cache-bypassing fetch" if still else "; gone from the live page"
        else:
            rec["detail"] += f"; live page not checked (HTTP {live.status or live.error})"
    if rec["result"] != "planned":
        history = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
        store.write_json(store.data("fixes", f"{site.domain}.json"), history + [rec])
    store.log_run("unlink", site.domain, f"{rec['result']}: {source} -> {target}; {rec['detail']}", ctx.day)
    return rec
