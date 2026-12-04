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
content goes to backups/<domain>/<post id>-<date>-<fix>.html (.json for SEO fields) and WordPress keeps a
revision; backups older than 90 days are pruned unless a recent record names them; markers make every fix
idempotent; one engine edit per post per run, always made in a copy of the post read just before the save. After
the batch, one pass re-fetches every saved page as Googlebot with a one-off query parameter, so page caches and
CDNs answer from WordPress (no waiting for them), and records each as live (the change is on the page), saved
(the page answers, the change is not visible) or unverified (a bot challenge, another status or no answer; the
status is kept). Earlier saves left saved or unverified are checked again the same way, at most 30 per site per run.
"""
from __future__ import annotations

import csv
import hashlib
import html
import json
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit

from .. import coord, store
from ..config import Site, exact_key, norm_url
from ..http import fetch_as, is_challenge, pmap
from ..page import is_affiliate, parse
from ..score import key_terms
from ..wp import NoAccess, WordPress, auth_for, nocache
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
NON_SUBSTANTIVE = ("faq_schema", "internal_links", "affiliate_rel", "meta_trim", "internal_redirect", "duplicate_draft")
# a status change moves the post's modified date whatever the helper offers: it counts against the daily cap everywhere
ALWAYS_CAPPED = ("duplicate_draft",)
# a save that went through, whatever the live re-check found; "unconfirmed": the save may have landed
APPLIED = ("live", "saved", "unverified")
COUNTED = APPLIED + ("unconfirmed",)
POLITE_PAUSE = 1.0        # seconds between two saves on one site, at least (fix_pause in sites.yaml may ask for more)
# seconds after the first save before the live pages are re-fetched; the fetch bypasses page caches (busted()), so
# this only gives WordPress a moment. 60 s was not enough for a CDN copy (s-maxage=21600 seen on 2026-12-02)
RECHECK_AFTER = 5
RECHECK_WORKERS = 2
RECHECK_STORED = 30       # earlier saves left saved/unverified, checked again per site per run (GETs)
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
    if links_to(raw, target_url, base) or engine_links(raw) >= MAX_ENGINE_LINKS_PER_POST:
        return None
    masked = mask(raw)
    href = html.escape(target_url, quote=True)
    context = {k.lower(): v for k, v in (context or {}).items()}
    paragraphs = None
    for anchor in anchors:
        words = anchor.split()
        if not words:
            continue
        need = context.get(" ".join(words).lower())
        pat = re.compile(r"(?<![\w-])(" + r"\s+".join(re.escape(w) for w in words) + r")(?![\w-])", re.I)
        if paragraphs is None:   # the linkable paragraphs, worked out once per post
            paragraphs = []
            for pm in re.finditer(r"<p\b([^>]*)>(.*?)</p\s*>", masked, re.S | re.I):
                s, e = pm.span(2)
                if ANSWER_MARK in raw[pm.start(1):pm.end(1)] or SHORTCODE.search(raw[s:e]):
                    continue
                if block_at(raw, pm.start()) not in (None, "paragraph"):   # None: classic content or a top-level Classic block
                    continue
                if not _prose(raw, masked, pm):
                    continue
                paragraphs.append(pm)
        for pm in paragraphs:
            s, e = pm.span(2)
            if need and not _has_words(html.unescape(TAG.sub(" ", masked[s:e])), need):
                continue
            depth, pos = 0, s
            for tm in list(TAG.finditer(masked, s, e)) + [None]:
                end = tm.start() if tm else e
                if not depth:
                    for m in pat.finditer(masked, pos, end):
                        if CODE_AFTER.match(masked, m.end(), end):
                            continue
                        if raw[m.start():m.end()] == masked[m.start():m.end()] and not _inside(masked, m.start()):
                            text = raw[m.start():m.end()]
                            return raw[:m.start()] + f'<a class="{LINK_MARK}" href="{href}">{text}</a>' + raw[m.end():], text
                if tm is None:
                    break
                low = tm.group(0).lower()
                if re.match(r"<(a|button|label)\b", low):
                    depth += 1
                elif re.match(r"</(a|button|label)\s*>", low):
                    depth = max(0, depth - 1)
                pos = tm.end()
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


def plan(ctx: Ctx, site: Site, allowed: list[str]) -> list[dict]:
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
        jobs = [{"url": s["target"], "fix": "internal_links", "row": {}, "target": s["target"], "anchors": s.get("anchors", []),
                 "context": s.get("context") or {}, "sources": [c["url"] for c in s.get("sources", [])]}
                for s in (store.read_json(store.data("links", f"{site.domain}.json"), {}) or {}).get("suggestions", [])
                if linked[s["target"]] < 2 and s.get("anchors") and (s["target"], anchors_sig(s["anchors"])) not in waiting]
        out += jobs[:MAX_LINKS_PER_RUN]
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
            out.append({"url": r["url"], "fix": "meta_trim", "row": {}})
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


def trim_description(text: str) -> str | None:
    """The description cut at its last sentence or clause end (CLAUSE_END) at DESC_CUT characters or less, keeping at
    least DESC_FLOOR; a clause cut drops its comma, semicolon, colon or dash and ends with a full stop. No word is
    added. None when the text is not over DESC_MAX characters or has no such end (left to the owner)."""
    t = _plain(text)
    if len(t) <= DESC_MAX:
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


def more_redirect_jobs(ctx: Ctx, site: Site, jobs: list[dict], corpus: dict, eligible: dict) -> list[dict]:
    """internal_redirect jobs for posts the crawler did not name: any published post whose running text links to an
    address the crawler found redirecting, up to max_fixes_per_run redirect jobs in all."""
    room = site.max_fixes_per_run - sum(1 for j in jobs if j["fix"] == "internal_redirect")
    if not eligible or room <= 0 or not any(j["fix"] == "internal_redirect" for j in jobs):
        return []
    fixes = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
    waiting, done = _waiting_and_done(ctx, fixes, ("internal_redirect",))
    have = {norm_url(j["url"]) for j in jobs if j["fix"] == "internal_redirect"}
    paths = {k: urlsplit(e["href"]).path for k, e in eligible.items()}
    out = []
    for key, entry in corpus.items():
        if key in have or key in waiting or key in done:
            continue
        raw, link = entry["post"]["raw"], entry["post"]["link"]
        hits = [k for k, p in paths.items() if p and p.strip("/") and p.rstrip("/") in raw]
        if hits:
            _, n, _ = rewrite_redirects(raw, link, {k: eligible[k]["href"] for k in hits})
            if n:
                out.append({"url": link, "fix": "internal_redirect", "row": {}, "redirects": hits})
        if len(out) >= room:
            break
    return out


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


def anchors_sig(anchors: list[str]) -> str:
    return hashlib.sha1("|".join(anchors).encode("utf-8")).hexdigest()[:10]


def flat_text(raw: str) -> str:
    """Lower-case visible text of a post, for a cheap does-it-contain-the-phrase check before insert_link."""
    return " ".join(html.unescape(TAG.sub(" ", OPAQUE.sub(" ", raw))).lower().split())


# pages about the site itself: a contextual link to an article does not belong there
NOT_A_LINK_SOURCE = re.compile(r"/(about(-[a-z0-9-]*)?|editorial[a-z0-9-]*|[a-z0-9-]*methodology[a-z0-9-]*|[a-z0-9-]*disclaimer[a-z0-9-]*|"
                               r"[a-z0-9-]*-polic(y|ies)(-[a-z0-9-]*)?|polic(y|ies)|fact-check[a-z0-9-]*|corrections?(-[a-z0-9-]*)?|"
                               r"refund[a-z0-9-]*|testing-log|our-team|team|meet-[a-z0-9-]+|start-here|advertise[a-z0-9-]*|"
                               r"write-for-us|work-with-us|newsletter|subscribe|how-we-[a-z0-9-]+)(/|$)", re.I)


def site_posts(wp: WordPress, exclude: set[str] = frozenset(), duplicates: list | None = None) -> dict[str, dict]:
    """norm url -> {post, flat} for every published post and page a link may go into: not the homepage, utility
    pages (contact, privacy), pages about the site itself (about, editorial policy, methodology, disclaimers)
    or `exclude` (pages Google rejected: noindex, 404, redirect). Two published items at one address are resolved
    through `wp.find` (the copy the live page serves); when it cannot tell, the address is left out. With
    `duplicates` (a list), every exact address (exact_key: query kept, so ?lang= translations are apart) with two or
    more published items is added to it as {"url", "post_ids", "served_id"} (served_id None when the live page names
    none of them)."""
    out, seen = {}, {}
    for post in wp.all_posts():
        key = norm_url(post["link"])
        seen.setdefault(key, []).append(post)
        path = urlsplit(post["link"]).path
        if (path.strip("/") and not is_utility(post["link"]) and not NOT_A_LINK_SOURCE.search(path)
                and key not in exclude):
            out[key] = {"post": post, "flat": flat_text(post["raw"])}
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
            out[key] = {"post": served, "flat": flat_text(served["raw"])}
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
        got = wp.set_status(state["kind"], pid, "draft")
    except NoAccess:
        raise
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
        back = wp.set_status(state["kind"], pid, before["status"], slug=before["slug"])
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


def _sibling_hold(site: Site, url: str, day) -> str:
    """Why a sibling engine's recent save of this post makes this fix wait, or "" (no run coordination: never)."""
    co = coord.active()
    if co is None or not url:
        return ""
    d = co.post_recently_edited(site.domain, url, today=day)
    return "" if d.go else f"{d.reason}; tried again on a later run"


def link_one(ctx: Ctx, site: Site, wp: WordPress, job: dict, apply: bool, touched: set[str],
             corpus: dict[str, dict] | None = None, rank=None, keep: bool = False) -> dict:
    """internal_links: add one contextual link to the target from a post where an anchor already reads naturally.

    With `corpus` (every published post, read once per run) any post on the site can carry the link: the
    planner's sources are tried first, then the rest by search demand (`rank`), and only posts whose visible
    text holds an anchor phrase are looked at closely. Without it, only the planner's sources are tried.
    `keep`: save with keep_modified (the helper is installed). A save comes back "saved"; run() checks the live page."""
    target = job["target"]
    tk = norm_url(target)
    rec = {"date": str(ctx.day), "url": "", "target": target, "fix": "internal_links", "result": "skipped", "detail": "",
           "anchors_sig": anchors_sig(job["anchors"])}
    phrases = [" ".join(a.lower().split()) for a in job["anchors"] if a.strip()]
    hinted = [norm_url(u) for u in job["sources"]]
    if corpus is None:
        order = list(dict.fromkeys(hinted))
        urls = {norm_url(u): u for u in job["sources"]}
    else:
        hint_set = set(hinted)
        rest = sorted((k for k in corpus if k not in hint_set), key=lambda k: -(rank(k) if rank else 0.0))
        order = list(dict.fromkeys(hinted + rest))
        urls = {**{norm_url(u): u for u in job["sources"]}, **{k: corpus[k]["post"]["link"] for k in corpus}}
    why, busy, looked = [], False, 0
    for key in order:
        if key == tk:
            continue
        hint = key in hinted
        src = urls.get(key, key)
        post = None
        if corpus is not None:
            entry = corpus.get(key)
            if entry is None:
                if hint:
                    why.append(f"{urlsplit(src).path}: not a published post or page")
                continue
            if not any(ph in entry["flat"] for ph in phrases):
                if hint:
                    why.append(f"{urlsplit(src).path}: no anchor phrase in its text")
                continue
            # the copy read at the start of the run only says where to look; check it against that copy first
            # (cheap), then edit a fresh read, so a save made earlier in this run is never written over
            if (links_to(entry["post"]["raw"], target, src) or engine_links(entry["post"]["raw"]) >= MAX_ENGINE_LINKS_PER_POST
                    or not insert_link(entry["post"]["raw"], target, job["anchors"], base=src, context=job.get("context"))):
                if hint:
                    why.append(f"{urlsplit(src).path}: no linkable paragraph with an anchor phrase")
                continue
            post = entry["post"]
        if key in touched:
            busy = True
            why.append(f"{urlsplit(src).path}: already edited this run")
            continue
        if held := _sibling_hold(site, src, ctx.day):
            busy = True           # a wait, not a verdict on the wording: the job is deferred and tried again
            why.append(f"{urlsplit(src).path}: {held}")
            continue
        if post is None or corpus is not None:
            fresh = wp.get(post["kind"], post["id"]) if post is not None else wp.find(src)
            if not fresh:
                why.append(f"{urlsplit(src).path}: no WordPress post or page at this URL")
                continue
            post = fresh
        looked += 1
        if links_to(post["raw"], target, src):
            if hint or corpus is None:
                why.append(f"{urlsplit(src).path}: already links to it")
            continue
        if engine_links(post["raw"]) >= MAX_ENGINE_LINKS_PER_POST:
            if hint or corpus is None:
                why.append(f"{urlsplit(src).path}: already has {MAX_ENGINE_LINKS_PER_POST} engine links")
            continue
        hit = insert_link(post["raw"], target, job["anchors"], base=src, context=job.get("context"))
        if not hit:
            if hint or corpus is None:
                why.append(f"{urlsplit(src).path}: no paragraph with an anchor phrase")
            continue
        new, anchor = hit
        rec.update(url=src, anchor=anchor)
        touched.add(key)          # dry runs choose sources exactly as --apply would
        if not apply:
            rec.update(result="planned", detail=f'would link "{anchor}" → {target} in post {post["id"]}')
            return rec
        backup = store.path("backups", site.domain, f"{post['id']}-{ctx.day}-internal_links.html")
        if not backup.exists():
            store.write_text(backup, post["raw"])
        rec["post_id"] = post["id"]
        kept = None
        try:
            kept = _save(wp, post, new, keep)
        except NoAccess:
            raise
        except Exception as exc:
            # a save can commit and still fail (timeout, a hook's 500): look before calling it an error
            try:
                after = wp.find(src)
            except Exception as exc2:   # cannot tell whether the write landed: count it, so the cap holds
                rec.update(result="unconfirmed", detail=f"save raised {type(exc).__name__}; re-read raised {type(exc2).__name__}")
                return rec
            if not (after and links_to(after["raw"], target, src)):
                rec.update(result="error", detail=f"save failed: {type(exc).__name__}: {str(exc)[:160]}")
                return rec
        if corpus is not None and key in corpus:
            corpus[key] = {"post": {**post, "raw": new}, "flat": flat_text(new)}
        rec.update(result="saved", detail=f'"{anchor}" → {target}' + _date_note(keep, kept), kept_modified=kept)
        return rec
    if corpus is not None:
        why.insert(0, f"no published post has an anchor phrase in a linkable paragraph "
                      f"({len(corpus)} posts searched, {looked} read again)")
    rec["detail"] = "; ".join(why) or "no sources"
    if busy:
        rec["result"] = "deferred"   # a source was busy, not unusable: try again next run, do not park the target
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


def affiliate_one(ctx: Ctx, site: Site, wp: WordPress, job: dict, apply: bool, keep: bool = False) -> dict:
    """affiliate_rel: add "sponsored" to the rel of the post's affiliate links that have neither sponsored nor
    nofollow. The post is read just before the edit (wp.find reads it now, never a copy from earlier in the run)."""
    url = job["url"]
    rec = {"date": str(ctx.day), "url": url, "fix": "affiliate_rel", "result": "skipped", "detail": ""}
    post = wp.find(url)
    if not post:
        rec["detail"] = "no published post/page with this URL"
        return rec
    base = post.get("link") or url
    new, n, changed, boxed = sponsor_links(post["raw"], base)
    left = f"; {boxed} in plugin blocks left as they are" if boxed else ""
    if not n:
        rec["detail"] = ("no affiliate link in the post's content lacks sponsored or nofollow; the audit's count can include "
                         "links the theme, a widget or a plugin adds, and an audit made before links to a network's own "
                         "site (impact.com, partnerstack.com) or to Amazon sites other than the store stopped counting; "
                         "those are citations and are left as they are" + left)
        return rec
    expect = sponsored_counts(new, base)
    rec.update(links=n, hrefs={h: expect[h] for h in changed})
    if not apply:
        rec.update(result="planned", detail=f'would add rel="sponsored" to {n} affiliate links in post {post["id"]}{left}')
        return rec
    backup = store.path("backups", site.domain, f"{post['id']}-{ctx.day}-affiliate_rel.html")
    if not backup.exists():
        store.write_text(backup, post["raw"])
    rec["post_id"] = post["id"]
    kept = None
    try:
        kept = _save(wp, post, new, keep)
    except NoAccess:
        raise
    except Exception as exc:
        # a save can commit and still fail: look before calling it an error
        try:
            after = wp.find(url)
        except Exception as exc2:
            rec.update(result="unconfirmed", detail=f"save raised {type(exc).__name__}; re-read raised {type(exc2).__name__}")
            return rec
        if not after or set(sponsor_links(after["raw"], base)[2]) & set(changed):
            rec.update(result="error", detail=f"save failed: {type(exc).__name__}: {str(exc)[:160]}")
            return rec
    rec.update(result="saved", detail=f'rel="sponsored" added to {n} affiliate links{left}' + _date_note(keep, kept),
               kept_modified=kept)
    return rec


def busted(url: str) -> str:
    """The address with a one-off query parameter (wp.nocache), so a page cache or CDN answers from WordPress."""
    base = url.split("#")[0]
    return base + ("&" if urlsplit(base).query else "?") + urlencode(nocache())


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
    if why := _live_ok(live):
        rec.update(result="deferred", detail=why)          # not a verdict on the page: tried again next run
        return rec
    if _plain(parse(url, live.text).meta_description) != _plain(desc):
        rec["detail"] = "the page serves another description than the SEO field holds (template output or another plugin); not changed"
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
    rec["post_id"] = post["id"]
    try:
        ok = wp.set_seo_meta(post["kind"], post["id"], description=new, keep_modified=True)
    except NoAccess:
        raise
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
    rec.update(result="saved", detail=what + _date_note(keep, kept), kept_modified=kept)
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


def rewrite_redirects(raw: str, base: str, mapping: dict[str, str]) -> tuple[str, int, dict[str, int]]:
    """Point links in running text whose address (exact_key, resolved against `base`) is a key of `mapping` at its
    value, keeping the fragment, the anchor text and every other attribute. Only links inside a <p> of classic
    content or a core paragraph block that is prose (_prose: never a callout, quote, table, product box or reference
    list). Returns (new_raw, links changed, final address -> how many links to it the new content holds)."""
    masked = mask(raw)
    spans = [(pm.start(), pm.end()) for pm in re.finditer(r"<p\b([^>]*)>(.*?)</p\s*>", masked, re.S | re.I)
             if block_at(raw, pm.start()) in (None, "paragraph") and _prose(raw, masked, pm)]
    edits = []
    for start, attrs in anchor_tags(raw):
        href = attrs.get("href")
        if not href or href[0] is None or not any(s <= start < e for s, e in spans):
            continue
        h = html.unescape(href[0]).strip()
        if not h or h.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        absu, _, frag = urljoin(base, h).partition("#")
        final = mapping.get(exact_key(absu))
        if not final:
            continue
        value = html.escape(final + (f"#{frag}" if frag else ""), quote=True)
        edits.append((href[1], href[2], value if href[3] else f'"{value}"'))
    for s, e, text in reversed(edits):
        raw = raw[:s] + text + raw[e:]
    counts: dict[str, int] = {}
    if edits:
        finals = {exact_key(u): u for u in mapping.values()}
        for _, attrs in anchor_tags(raw):
            h = html.unescape((attrs.get("href") or (None,))[0] or "").strip()
            k = exact_key(urljoin(base, h).split("#")[0]) if h else ""
            if k in finals:
                counts[finals[k]] = counts.get(finals[k], 0) + 1
    return raw, len(edits), counts


def redirect_one(ctx: Ctx, site: Site, wp: WordPress, job: dict, apply: bool, keep: bool,
                 eligible: dict, finals: dict) -> dict:
    """internal_redirect: point the post's links to redirecting addresses of the site straight at the final address.
    Each address is checked live once per run (`finals` caches verify_redirect); the post is read just before the
    edit (wp.find, never a copy from earlier in the run)."""
    url = job["url"]
    rec = {"date": str(ctx.day), "url": url, "fix": "internal_redirect", "result": "skipped", "detail": ""}
    mapping, why, transient = {}, [], False
    for k in job["redirects"]:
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
            if finals.get(k + "@post") is None:
                transient = True
        else:
            why.append(f"{eligible[k]['href']}: {reason}")
            if reason.startswith(("the address was not fetched", "the address answered a bot challenge")):
                transient = True
    if not mapping:
        rec["detail"] = "; ".join(why) or "no redirecting address to change"
        if transient and len(why) and all(("not fetched" in w or "bot challenge" in w or "could not be looked up" in w) for w in why):
            rec["result"] = "deferred"     # a passing network error never parks the post for a week
        return rec
    post = wp.find(url)
    if not post:
        rec["detail"] = "no published post/page with this URL"
        return rec
    base = post.get("link") or url
    new, n, counts = rewrite_redirects(post["raw"], base, mapping)
    if not n:
        rec["detail"] = ("no link to a redirecting address in the post's running text (callouts, quotes, tables, product "
                         "boxes and reference lists are left alone; a link the theme or a widget adds is not in the post)")
        return rec
    rec.update(links=n, hrefs=counts, redirects={eligible[k]["href"]: v for k, v in mapping.items()})
    if not apply:
        rec.update(result="planned", detail=f"would point {n} links in post {post['id']} at the final address of their redirect")
        return rec
    backup = store.path("backups", site.domain, f"{post['id']}-{ctx.day}-internal_redirect.html")
    if not backup.exists():
        store.write_text(backup, post["raw"])
    rec["post_id"] = post["id"]
    kept = None
    try:
        kept = _save(wp, post, new, keep)
    except NoAccess:
        raise
    except Exception as exc:
        try:
            after = wp.find(url)
        except Exception as exc2:
            rec.update(result="unconfirmed", detail=f"save raised {type(exc).__name__}; re-read raised {type(exc2).__name__}")
            return rec
        if not after or rewrite_redirects(after["raw"], base, mapping)[1]:
            rec.update(result="error", detail=f"save failed: {type(exc).__name__}: {str(exc)[:160]}")
            return rec
    rec.update(result="saved", detail=f"{n} internal links now point at the final address instead of a 301/308 redirect"
               + _date_note(keep, kept), kept_modified=kept)
    return rec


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
    backup = store.path("backups", site.domain, f"{post['id']}-{ctx.day}-{fix}.html")
    if not backup.exists():
        store.write_text(backup, raw)
    keep = keep and fix in NON_SUBSTANTIVE        # answer_box adds text: its date moves
    kept = _save(wp, post, new, keep)
    rec["post_id"] = post["id"]
    rec.update(result="saved", detail=what + (_date_note(keep, kept) if fix in NON_SUBSTANTIVE else ""), kept_modified=kept)
    return rec


VALIDATOR = Path(__file__).resolve().parents[1] / "vendor" / "portfolio_growth" / "validate_action_plan.py"
PLAN_TYPES = {"faq_schema": "schema-change", "answer_box": "content-edit", "internal_links": "internal-link",
              "affiliate_rel": "affiliate-link-change", "meta_trim": "metadata-change", "internal_redirect": "internal-link",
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
                               f"backups/{site.domain}/<post id>-{ctx.day}-{j['fix']}.html before the save; WordPress keeps a revision"),
                    "rollback": ("set the post's status and slug back to the backup's (done at once if the re-check fails)"
                                 if j["fix"] == "duplicate_draft" else
                                 "restore the backup's content to the post (or its previous WordPress revision)"),
                    "success_metric": "page clicks and impressions against the rest of the site (impact module)",
                    "observation_window": "28 days"})
    return out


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


def visible(rec: dict, text: str) -> bool:
    """Is the saved change on this copy of the live page?"""
    fix = rec["fix"]
    if fix == "faq_schema":
        return "FAQPage" in text
    if fix == "answer_box":
        return ANSWER_MARK in text
    if fix == "internal_links":
        return norm_url(rec["target"]) in {norm_url(u) for u in parse(rec["url"], text).internal_links}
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
    if fix in ("meta_trim", "seo_meta", "seo_meta_revert"):
        # each field written with text of its own (not empty, no template variable) shows as written
        page, after, checks = parse(rec["url"], text), rec.get("after") or {}, []
        for field, shown in (("title", page.title), ("description", page.meta_description)):
            value = after.get(field)
            if value and not TEMPLATE_VAR.search(value):
                checks.append(_plain(shown) == _plain(value))
        return bool(checks) and all(checks)
    return False


RECHECKABLE = ("faq_schema", "answer_box", "internal_links", "affiliate_rel", "meta_trim", "internal_redirect", "seo_meta")


def judge(rec: dict, live) -> None:
    """Record what one cache-bypassing fetch of the live page shows: live (the change is there), saved (the page
    answers 200 without it) or unverified (a bot challenge, another status, no answer), keeping the status."""
    rec["live_status"] = live.status
    if why := _live_ok(live):
        rec.update(result="unverified", detail=f"{rec['detail']}; {why}")
    elif visible(rec, live.text):
        rec.update(result="live", detail=f"{rec['detail']}; confirmed on a cache-bypassing fetch")
    else:
        rec.update(result="saved", detail=f"{rec['detail']}; not visible on the live page yet, on a cache-bypassing fetch")


def recheck(recs: list[dict], first_save: float) -> None:
    """One pass over a site's saved pages after the batch: from RECHECK_AFTER seconds after the first save, re-fetch
    each as Googlebot past page caches (busted), RECHECK_WORKERS at a time, and judge each."""
    wait = RECHECK_AFTER - (time.monotonic() - first_save)
    if wait > 0:
        time.sleep(wait)
    pages = pmap(lambda r: fetch_as(busted(r["url"]), "Googlebot"), recs, workers=RECHECK_WORKERS)
    for rec, live in zip(recs, pages):
        judge(rec, live)


def recheck_stored(site: Site, day, limit: int = RECHECK_STORED) -> dict:
    """Saves from earlier days left saved or unverified (the old re-check read a CDN copy) get one more look past
    page caches: at most `limit` GETs per site per run, newest first. A record seen once is marked `rechecked` and
    never fetched again; one that shows the change becomes live. Returns {"rechecked", "live"}."""
    p = store.data("fixes", f"{site.domain}.json")
    history = store.read_json(p, None)
    if not isinstance(history, list):
        return {"rechecked": 0, "live": 0}
    todo = [r for r in reversed(history) if isinstance(r, dict) and r.get("fix") in RECHECKABLE and r.get("url")
            and r.get("result") in ("saved", "unverified") and not r.get("rechecked") and str(r.get("date", "")) < str(day)][:limit]
    if not todo:
        return {"rechecked": 0, "live": 0}
    pages = pmap(lambda r: fetch_as(busted(r["url"]), "Googlebot"), todo, workers=RECHECK_WORKERS)
    up = 0
    for rec, live in zip(todo, pages):
        rec["rechecked"] = str(day)
        if not _live_ok(live) and visible(rec, live.text):
            rec.update(result="live", live_status=live.status, detail=f"{rec.get('detail', '')}; confirmed on a cache-bypassing fetch on {day}")
            up += 1
        else:
            rec["detail"] = f"{rec.get('detail', '')}; not confirmed on a cache-bypassing fetch on {day} ({_live_ok(live) or 'change not on the page'})"
    store.write_json(p, history)
    return {"rechecked": len(todo), "live": up}


BACKUP_DAY = re.compile(r"-(\d{4}-\d{2}-\d{2})(?:-[A-Za-z_]+)?\.(?:html|json)$")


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
    """Non-substantive saves on this site today that moved a modified date, earlier runs today included."""
    return sum(1 for f in store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
               if f.get("date") == str(day) and f.get("fix") in NON_SUBSTANTIVE and not f.get("kept_modified")
               and (f.get("result") in COUNTED or f.get("fix") in ALWAYS_CAPPED and bool(f.get("after"))))   # reverted too


def run(ctx: Ctx, site: Site, apply: bool = False) -> dict:
    allowed = ctx.cfg.fixes_for(site)
    if not allowed or not site.wordpress:
        return {"planned": 0, "reason": "no auto_fix enabled" if site.wordpress else "not WordPress"}
    if apply and not auth_for(site.domain):
        return {"planned": 0, "reason": f"no WP_AUTH_{re.sub(r'[^A-Za-z0-9]', '_', site.domain).upper()} secret"}
    jobs = plan(ctx, site, allowed)
    if apply and jobs:
        actions = action_plan(ctx, site, jobs)
        check = validate_plan(actions)
        store.write_json(store.data("fixes", "plans", f"{site.domain}-{ctx.day}.json"), {"actions": actions, "validation": check})
        if check.get("status") == "blocked":
            ctx.log(f"[{site.domain}] fixer blocked by the action-plan check: {'; '.join(check.get('errors', []))[:300]}")
            store.log_run("fix", site.domain, "blocked by the action-plan safety check", ctx.day)
            return {"planned": len(jobs), "applied": 0, "reason": "blocked by the action-plan safety check"}
    wp = WordPress(site.domain)
    # one ping per run: with the helper, non-substantive saves keep the post's modified date and are not capped
    keep = "keep_modified" in (wp.helper_features() if hasattr(wp, "helper_features") else frozenset())
    cap = ctx.cfg.daily_cap_for(site)
    # with the helper only the saves that moved a date anyway count (duplicate_draft, a keep that did not hold)
    moved = moved_today(site, ctx.day)
    if not keep and any(j["fix"] in NON_SUBSTANTIVE for j in jobs):
        ctx.log(f"[{site.domain}] no AEO helper: markup and link saves move modified dates; {max(0, cap - moved)} of {cap} left today")
    log = []
    touched: set[str] = set()
    pending: list[dict] = []
    first_save = None
    corpus = rank = None
    listing_failed = False
    eligible, broken, _ = redirect_findings(site) if "internal_redirect" in allowed else ({}, [], "")
    finals: dict = {}
    if broken:
        ctx.log(f"[{site.domain}] {len(broken)} links in posts point at a 404 (reported, never changed): "
                + "; ".join(f"{b['href']} in {b['source']}" for b in broken[:3]))
    # every job waits on the daily cap: listing every post (46-78 s on the larger sites) would buy nothing
    no_save = not keep and moved >= cap and bool(jobs) and all(j["fix"] in NON_SUBSTANTIVE for j in jobs)
    if no_save:
        ctx.log(f"[{site.domain}] daily cap of {cap} date-moving saves reached: post listing skipped, every job waits")
    elif any(j["fix"] in ("internal_links", "internal_redirect") for j in jobs):
        try:
            from ..searchdata import load as load_search
            from .indexation import bucket
            sd = load_search(site.domain)
            stale = {norm_url(p["url"]) for p in (store.read_json(store.data("indexation", f"{site.domain}.json"), {}) or {}).get("pages", [])
                     if p.get("bucket") == "stale"}
            rejected = {k for k, r in sd.index.items() if bucket(r) == "technical" and k not in stale}
            dupes: list = []
            corpus = site_posts(wp, exclude=rejected, duplicates=dupes)
            rank = lambda k: sd.page_value(corpus[k]["post"]["link"])
            ctx.log(f"[{site.domain}] internal_links: searching {len(corpus)} published posts and pages")
            if apply:
                duplicates_found(ctx, site, dupes)
            if dupes:
                ctx.log(f"[{site.domain}] {len(dupes)} addresses have two published posts: " + "; ".join(d["url"] for d in dupes[:3]))
            extra = more_redirect_jobs(ctx, site, jobs, corpus, eligible)
            if extra and apply and validate_plan(action_plan(ctx, site, extra)).get("status") == "blocked":
                extra = []
            jobs += extra
        except NoAccess:
            raise
        except Exception as exc:      # fall back to the planner's sources, read one by one
            ctx.log(f"[{site.domain}] internal_links: could not read all posts ({type(exc).__name__}); trying the planned sources only")
            corpus = rank = None
            listing_failed = True
    for job in jobs:
        fix = job["fix"]
        try:
            if fix in NON_SUBSTANTIVE and (not keep or fix in ALWAYS_CAPPED) and moved >= cap:
                # not a verdict on the page: deferred jobs are not recorded, so the next run (or day) tries again
                rec = {"date": str(ctx.day), "url": job["url"], "target": job.get("target"), "fix": fix, "result": "deferred",
                       "detail": f"{cap} saves that move a modified date already made on {site.domain} today "
                                 "(non_substantive_daily_cap)" + ("" if fix in ALWAYS_CAPPED else
                                                                 "; the AEO helper (infra/install_helper.py) lets these fixes keep dates")}
            elif fix != "internal_links" and (held := _sibling_hold(site, job["url"], ctx.day)):
                rec = {"date": str(ctx.day), "url": job["url"], "target": job.get("target"), "fix": fix, "result": "deferred",
                       "detail": held}
            elif fix != "internal_links" and norm_url(job["url"]) in touched:
                rec = {"date": str(ctx.day), "url": job["url"], "fix": fix, "result": "deferred",
                       "detail": "the post was already edited this run"}
            elif fix == "internal_links":
                rec = link_one(ctx, site, wp, job, apply, touched, corpus, rank, keep=keep)
                if listing_failed and rec["result"] == "skipped":
                    rec["result"] = "deferred"   # the post list could not be read: not a verdict on this wording
            elif fix == "affiliate_rel":
                rec = affiliate_one(ctx, site, wp, job, apply, keep=keep)
            elif fix == "meta_trim":
                rec = meta_one(ctx, site, wp, job, apply, keep=keep)
            elif fix == "internal_redirect":
                rec = redirect_one(ctx, site, wp, job, apply, keep, eligible, finals)
            elif fix == "duplicate_draft":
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
                rec = apply_one(ctx, site, wp, job, apply, keep=keep)
            if fix != "internal_links" and rec.get("result") in ("saved", "unconfirmed", "planned"):
                touched.add(norm_url(job["url"]))   # one edit per post per run
        except NoAccess as exc:
            log.append({"date": str(ctx.day), "url": job["url"], "fix": fix, "result": "no access", "detail": str(exc)})
            break
        except Exception as exc:  # one post failing must not stop the rest
            rec = {"date": str(ctx.day), "url": job["url"], "target": job.get("target"), "fix": fix, "result": "error",
                   "detail": f"{type(exc).__name__}: {str(exc)[:200]}"}
        if apply and rec.get("post_id") and rec["result"] in COUNTED:
            # when the save went out (UTC): publish-index tells this save's sitemap lastmod from a later real edit
            rec["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        log.append(rec)
        ctx.log(f"[{site.domain}] {rec['fix']:<11} {rec['result']:<8} {rec['url']} {rec.get('detail', '')}")
        if fix in NON_SUBSTANTIVE and not rec.get("kept_modified") and (
                rec["result"] in ("saved", "unconfirmed", "planned")
                or fix in ALWAYS_CAPPED and (rec["result"] in COUNTED or bool(rec.get("after")))):
            moved += 1
        if apply and rec.get("post_id"):          # a save was sent
            first_save = first_save or time.monotonic()
            if rec["result"] == "saved":
                pending.append(rec)
            time.sleep(max(POLITE_PAUSE, site.fix_pause))
    if pending:
        recheck(pending, first_save)
        for rec in pending:
            ctx.log(f"[{site.domain}] {rec['fix']:<11} {rec['result']:<8} {rec['url']} live check: HTTP {rec.get('live_status')}")
    hidden = [r["url"] for r in log if r.get("detail") == HIDDEN_FAQ]
    if apply and hidden:
        store.add_action(site.domain, (f"{len(hidden)} posts have" if len(hidden) != 1 else "1 post has") + " FAQPage markup in WordPress that never reaches the live page: "
                         "find the plugin or theme setting that strips <script> from post content, e.g. "
                         f"{hidden[0]}", "fix", ctx.owner, link=hidden[0],
                         evidence=f"{len(hidden)} posts on {ctx.day}", key=f"hidden-faqpage-{site.domain}")
    stored = pruned = None
    if apply:
        stored = recheck_stored(site, ctx.day)
        if stored["rechecked"]:
            ctx.log(f"[{site.domain}] earlier saves checked again past page caches: {stored['rechecked']}, {stored['live']} now live")
        history = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
        store.write_json(store.data("fixes", f"{site.domain}.json"), history + [r for r in log if r["result"] not in ("planned", "deferred")])
        pruned = prune_backups(site.domain, ctx.day)
        if pruned:
            ctx.log(f"[{site.domain}] {pruned} backups older than {BACKUP_KEEP_DAYS} days removed (WordPress keeps revisions)")
    path = store.path("reports", str(ctx.day), "fix-log.csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["date", "site", "url", "target", "fix", "result", "detail"], extrasaction="ignore")
        if new_file:
            w.writeheader()
        for r in log:
            w.writerow({**r, "site": site.domain})
    out = {"planned": len(jobs), "applied": sum(1 for r in log if r["result"] in APPLIED), "keep_modified": keep, "log": log}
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
    """Unwrap this engine's own links (class aeo-link) to `target`, keeping their text. Other links are never
    touched, whoever added them."""
    want, n = norm_url(target), 0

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
        backup = store.path("backups", site.domain, f"{post['id']}-{ctx.day}-unlink.html")
        if not backup.exists():
            store.write_text(backup, post["raw"])
        keep = "keep_modified" in (wp.helper_features() if hasattr(wp, "helper_features") else frozenset())
        kept = _save(wp, post, new, keep)
        rec.update(result="saved", kept_modified=kept, backup=str(backup.relative_to(store.path())).replace("\\", "/"),
                   detail=f"removed {n} engine link(s), text kept" + _date_note(keep, kept))
        time.sleep(2)
        live = fetch_as(busted(source), "Googlebot")
        if live.status == 200 and not is_challenge(live.status, live.headers, live.text):
            still = remove_engine_link(live.text, target, source)[1] > 0     # only the engine's own link counts
            rec["detail"] += "; the live page still shows a link to the target, on a cache-bypassing fetch" if still else "; gone from the live page"
        else:
            rec["detail"] += f"; live page not checked (HTTP {live.status or live.error})"
    if rec["result"] != "planned":
        history = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
        store.write_json(store.data("fixes", f"{site.domain}.json"), history + [rec])
    store.log_run("unlink", site.domain, f"{rec['result']}: {source} -> {target}; {rec['detail']}", ctx.day)
    return rec
