"""Merge executor (auto_fix kind `consolidate`): on sites Google keeps mostly out of its index, fold thin and
overlapping posts into the strongest post on the same topic, then send their old addresses to it with a 301.

Owner decision 2026-12-08: "merge, not just noindex, on the suppressed sites: fold thin and overlapping posts into the
strongest one on the topic, then redirect the old addresses; reversible like pruning." Google's helpful-content
guidance asks owners to improve, merge or remove content that does not help people (docs/google-2026.md, "Pruning").

Clusters (plan): only on sites whose Google index share (data/indexation/<domain>.json `rate`) is under 50%, from the
fixer's WordPress corpus cache (aeo/corpus.py: titles, H2/H3 texts and prose of every published post). Two posts are on
the same topic when the TF-IDF cosine of their text (title x3, headings x2, prose) is at least SIM_MIN and their titles
share TITLE_MIN of their words (weighted by rarity among the site's titles), or TITLE_QUERY_MIN when their Search
Console / Bing queries overlap by QUERY_MIN. A site's title templates weigh nothing (template_stems). Without that
query overlap the prose alone must have cosine PROSE_MIN (PROSE_QUIET when the weak page has no
traffic at all and the titles score TITLE_QUIET). Text similarity alone never makes a cluster: posts built on
one template share most of their prose (measured 2026-12-08: running shoes and smartwatches at cosine 0.71; "Numerology
and quantum computing / quantum healing: What the Comparison Means" at 0.80). Posts are taken strongest first; each one
gathers the posts directly similar to it that no stronger post took
(at most CLUSTER_MAX - 1), so every weak page is on its keeper's topic (no chains). Strength, in this order: Google +
Bing clicks over the stored history, inbound links (Bing's link report), GA4 visits (90 days) + AI referrals, indexed
(triage / URL Inspection), Google impressions, internal inlinks, words.

A weak page is merged only when every one of these holds (`select`):
  - a WordPress post (not a page), not the homepage, not a trust or utility page (prune.TRUST, prune.UTILITY_TYPES),
    not noindex (triage) and not noindexed by prune, not in the homepage's navigation, header, footer or sidebar, no
    open refresh or pending owner decision, not the keeper of an earlier merge;
  - published more than 180 days ago and not edited by the owner in 90 days (prune's rule: an engine save or a stored
    revision review explains a recent date in planning; before the write prune.judge reads the revisions and counts
    only unexplained prose edits); the keeper must not be edited by the owner in 90 days either (this module's own
    merges explain a keeper's dates). With a WP_AUTH login the run reviews the revisions of the posts this rule leaves
    (prune.review_posts) and plans again;
  - traffic: none (prune's rule: 0 Google clicks and under 20 impressions over the stored history, 0 Bing clicks,
    0 GA4 visits, 0 AI referrals), or small (at most SMALL Google clicks, Bing clicks and GA4 visits, at most
    SMALL_IMPRESSIONS impressions, 0 AI referrals) when the keeper has at least KEEPER_RATIO times its clicks and GA4
    visits and at least QUERY_SMALL of the weak page's queries also bring up the keeper;
  - thin: under THIN_WORDS words or a thin triage class (prune's rule), or MOVED_SHARE of its words move in;
  - subject_problem clear: the same model or item numbers in both titles, or none in either (never a general page into
    a page on one item: "Angel Numbers" / "Angel Number 1212"); an "X vs Y" page only into a keeper naming every side;
    a product review (a title with "review", or a roundup on a money or health (YMYL) topic) only when the keeper
    covers the same product (its title holds YMYL_SAME of the review's own title words): two reviews of
    different products are never one topic, however alike their text (measured: Amazfit Balance 2 / Suunto Race 2);
    a YMYL page only into a keeper whose title holds all its own words;
  - affiliate links are never moved: a weak page with affiliate links is never merged (v20, C29.C), nor one the Index
    Engine is recovering or ACE marks commercial (prune.protection);
  - backlinks: a weak page with inbound links may merge (the 301 carries them to the keeper), but never into a keeper
    with fewer inbound links than it (Bing's link report, bing_links.csv; partial evidence: only the links Bing found).
Data that is missing blocks the site's writes (prune.load_evidence; nothing is assumed 0): that includes Bing's
inbound-link report when it is missing, incomplete or older than prune.LINKS_MAX_AGE_DAYS. The records and the plan
carry each page's count and the report's date.

Content (`prepare`): sections of the weak page (a top-level H2 and what follows it) whose heading no keeper heading
covers (HEAD_COVERED) and whose text the keeper does not already hold (BODY_COVERED) are copied before the keeper's
closing run of sections (conclusion, FAQ, sources...), or before its last H2. Only paragraphs, lists and H3/H4 headings
are copied, rebuilt from their text with plain inline markup (links, bold, italics); never images, tables, embeds,
shortcodes, product or callout boxes, plugin blocks, disclosures or affiliate links (an element holding one is left
out). A sentence that aeo/quality.py flags as an unverifiable first-person money or result claim is dropped (the
element, when it carries markup). Author bios, methodology, top picks and numbered list items ("2. Oatmeal") stay.
At most MAX_SECTIONS sections and WORDS_CAP words per merge; nothing worth moving makes the merge a redirect.
Every moved element carries the classes MARK and MARK_ID + the merge's id: an undo cuts exactly them. The keeper's own
links to the weak post are unwrapped in the same save (after the redirect they would point at itself) and put back by
an undo. The words already lived on the owner's site, so this is no new fact (owner decision); nothing is rewritten.

Writes (`merge_one`), only with the switch, a WP_AUTH secret, the site not paused, no Google update evaluation hold,
the helper version 4 with `redirects`, the portfolio-growth validator passing a redirect plan, no sibling save of
either post in 3 days, no own save in 3 days, at most CAP_PER_DAY merges per site per day: both posts read fresh;
JSON backups of both (the keeper's content, the weak post's status and slug); the keeper saved with the sections (a
real edit: its date moves) and re-checked live (200, self-canonical, no noindex, every moved heading on the page);
the redirect added (old path -> keeper id; the helper serves it only while the old path answers 404); the weak post
set to draft (never trash, never delete); the old address re-checked live (301 to the keeper) and the keeper again
(200). Any failure undoes everything, keeper first (this merge's elements cut by their class, its links put back; when
that cannot be done safely nothing else is touched), then the weak post published again with its slug, then the
redirect removed; an undo that fails raises an owner action. The record is written as "saving" before the first
write; a run stopped there is settled by the next run before anything new. A weak post someone publishes again by hand
is recorded owner_restored and never touched again; a pair undone MAX_REVERTS times is left to the owner.

`python -m aeo unmerge <old url> --site <domain>` undoes one merge the same way.
"""
from __future__ import annotations

import html
import json
import math
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from .. import control, journal, store
from ..config import Site, exact_key, norm_url
from ..sharedlocks import REDIRECT
from ..sharedlocks import undo as _lock_undo
from ..wp import answered, mutate, status_of
from . import Ctx, publish
from . import prune

KIND = "consolidate"
SHARE_MAX = prune.SHARE_MAX
MIN_AGE_DAYS = prune.MIN_AGE_DAYS
EDIT_DAYS = prune.EDIT_DAYS
CLUSTER_MAX = 5               # posts per cluster, keeper included
SIM_MIN = 0.40                # TF-IDF cosine of the two posts' text (title x3, headings x2, prose), at least
TITLE_MIN = 0.5               # and the titles share this much of their words (of the heavier title), weighted by rarity
TITLE_SITE_MIN = 100          # rarity is counted as if the site had at least this many posts
TITLE_QUERY_MIN = 0.4         # ...or this much, when the two pages' queries overlap QUERY_MIN
QUERY_MIN = 0.5               # overlap coefficient of the two pages' query sets
QUERY_VETO = 3                # two pages with at least this many queries each and none shared are never one topic
CANDIDATE_TERMS = 30          # a pair is scored when the two share one of their top terms
SMALL = 10                    # small traffic: at most this many Google clicks...
SMALL_BING = 3                # ...Bing clicks...
SMALL_GA4 = 30                # ...GA4 visits in 90 days...
SMALL_IMPRESSIONS = 500       # ...and Google impressions,
KEEPER_RATIO = 5              # when the keeper has 5x the weak page's clicks and visits
QUERY_SMALL = 0.5             # and this share of the weak page's queries also bring up the keeper
YMYL_SAME = 0.8               # a product review merges only into a keeper whose title holds this share of its words
HEAD_COVERED = 0.6            # a weak section whose heading shares this much with a keeper heading is already covered
BODY_COVERED = 0.6            # ...or whose text has this TF-IDF cosine with one of the keeper's sections
SECTION_MIN_WORDS = 40        # a section with fewer words left after cleaning is not moved
WORDS_CAP = 600               # words added to the keeper per merge
CAP_PER_DAY = 2               # merges per site per day (undone ones included)
HELPER_MIN_VERSION = 4        # the helper version that serves the redirects
RETRY_DAYS = 7                # a merge undone by its live check waits this long before another try
HOLD_DAYS = 3                 # any engine's save of either post holds the merge this long (docs/coordination.md)
MAX_TRIES = 10                # merges looked at per site per run (each reads both posts, their revisions, both pages)
MARK = "aeo-merged"           # class on every element the engine moved; plus MARK_ID with the merge's own id
MARK_ID = "aeo-merge-"        # + 8 hex digits of the record id: unmerge takes out exactly that merge's elements
WRITTEN = ("merged", "reverted", "restore_failed", "saving")
COUNTED = WRITTEN + ("unmerged", "unmerge_partial")
ACTIVE = ("merged", "saving", "restore_failed", "unmerge_partial")   # the weak post may be drafted / redirected
HOLDS_SECTIONS = ACTIVE + ("owner_restored",)   # the keeper may hold moved sections: prune leaves it, no new merge into it
THIN_WORDS = prune.MAX_WORDS  # a weak page is thin under this many words (or a thin triage class), as for pruning
MOVED_SHARE = 0.7             # ...or at least this share of its words move into the keeper
PROSE_MIN = 0.55              # without shared queries, two posts' prose alone must have this TF-IDF cosine
PROSE_QUIET = 0.40            # ...or this, when the weak page has no traffic at all and the titles score TITLE_QUIET
TITLE_QUIET = 0.7             # (template words out): "7 / 10 Healthy Ground Turkey Recipes" (owner decision 2026-12-08)
TEMPLATE_TITLES = 3           # a run of 3 title stems found in this many titles is a template: its words weigh nothing
TEMPLATE_SHARE = 0.10         # nor does a stem in this share of the site's titles (and at least TEMPLATE_MIN of them)
TEMPLATE_MIN = 5
MAX_PATH = 300                # the helper takes paths up to this length: longer ones are never merged
MAX_REVERTS = 2               # a pair undone this often by its live checks is left to the owner
FRESH_BACK = 3                # a year this recent (or next year) in a title is freshness, not a model number
RECHECK_WAITS = (2, 10)

REVIEW = re.compile(r"\b(reviews?|best|vs\.?|versus|top\s+\d+|compared|comparisons?|alternatives?|buying guide|buyer'?s guide)\b", re.I)
YMYL = re.compile(r"\b(health|healthy|medical|medicines?|supplements?|vitamins?|diets?|weight loss|fat loss|belly fat|"
                  r"calori\w*|nutrition\w*|heart|blood|cholesterol|diabet\w*|anxiety|depression|keto|fasting|symptoms?|treatments?|"
                  r"diseases?|drugs?|dosage|pain|injur(?:y|ies)|pregnan\w*|vets?|veterinary|loans?|credit|debts?|invest\w*|"
                  r"insurance|mortgages?|tax(?:es)?|crypto\w*|banks?|banking|retirement|financ\w*|money|income|earn\w*)\b", re.I)
# sections that close an article: new sections go before them, and none of them is moved
CLOSING = re.compile(r"^\s*(?:\d+[.)]?\s*)?(?:in conclusion|conclusions?|final (?:thoughts|words|verdict|takeaways?)|faqs?\b|"
                     r"frequently asked|people also ask|summary|wrap(?:ping)?[- ]?up|(?:the )?bottom line|(?:our )?verdict|"
                     r"(?:key )?takeaways?|sources|references|related|further reading|in closing|closing thoughts|next steps)", re.I)
NOT_MOVED = re.compile(r"^\s*(?:\d+[.)]?\s*)?(?:table of contents|contents|about the author|about me|about us|disclosure|affiliate|"
                       r"(?:our )?(?:top )?picks?\b|quick picks|at a glance|what we recommend|meet\b|author\b|written by|"
                       r"who (?:am i|we are)|(?:our )?(?:testing )?methodology|how we (?:test|tested|chose|picked))", re.I)
# a numbered heading ("2. Oatmeal") is one item of the weak post's list: out of its list it means nothing
NUMBERED = re.compile(r"^\s*#?\d{1,3}\s*[.):-]\s+\S")
MAX_SECTIONS = 3              # sections moved per merge
KEPT_TAGS = ("p", "ul", "ol", "h3", "h4")
INLINE = ("strong", "b", "em", "i", "code")
REL_KEPT = ("nofollow", "ugc", "noopener", "noreferrer")
EMBEDDED = re.compile(r"<(img|picture|figure|iframe|video|audio|embed|object|svg|script|style|table|form|input|button|"
                      r"select|textarea|canvas|noscript)\b", re.I)
H2 = re.compile(r"<h2\b[^>]*>(.*?)</h2\s*>", re.S | re.I)
ANY_HEAD = re.compile(r"<h([2-4])\b[^>]*>(.*?)</h\1\s*>", re.S | re.I)
_PUNCT = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "...", "\xa0": " "})


# ---------------- text helpers ----------------

def _text(fragment: str) -> str:
    """Visible text of an HTML fragment: tags out, entities decoded, whitespace collapsed."""
    t = re.sub(r"<(script|style)\b.*?</\1\s*>", " ", fragment or "", flags=re.S | re.I)
    t = re.sub(r"<!--.*?-->", " ", t, flags=re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", t)).split())


def _plain(s: str) -> str:
    """Text for comparing what the live page shows with what was saved: typographic quotes and dashes (wptexturize)
    folded, lower case, single spaces."""
    return " ".join(str(s or "").translate(_PUNCT).lower().split())


def _stems(text: str) -> set[str]:
    from .links import content_stems
    return set(content_stems(text or ""))


def _overlap(a: set, b: set, least: int = 1) -> float:
    """|a & b| / min(|a|, |b|); 0 when either has fewer than `least` items."""
    if len(a) < least or len(b) < least:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def _words(text: str) -> int:
    return len(re.findall(r"[^\W_]+(?:['’][^\W_]+)?", text or ""))


def path_of(url: str) -> str:
    return urlsplit(url).path or "/"


def redirect_key(url_or_path: str) -> str:
    """The helper's map key: the path without its trailing slash, lower case."""
    p = path_of(url_or_path) if "//" in str(url_or_path) else str(url_or_path)
    return p.rstrip("/").lower()


# ---------------- evidence ----------------

def _indexed(domain: str) -> dict[str, bool]:
    """norm url -> indexed, from triage's `indexed` column, else the URL Inspection verdict (PASS)."""
    out: dict[str, bool] = {}
    for r in prune._csv(domain, "gsc_index.csv"):
        if r.get("url"):
            out[norm_url(r["url"])] = str(r.get("verdict", "")).upper() == "PASS"
    for k, r in prune.triage_rows(domain).items():
        v = str(r.get("indexed", "")).lower()
        if v in ("yes", "no"):
            out[k] = v == "yes"
    return out


def page_queries(domain: str) -> dict[str, set[str]]:
    """norm url -> the queries that brought it up (Search Console 28 days and the 28 before, Bing), lower case; an older
    address that redirects to the page counts as the page."""
    alias = prune.redirect_aliases(domain)
    out: dict[str, set[str]] = defaultdict(set)
    for name in ("gsc_queries.csv", "gsc_queries_prior.csv", "bing_page_queries.csv"):
        for r in prune._csv(domain, name):
            q = " ".join(str(r.get("query") or "").lower().split())
            if q and r.get("page"):
                k = norm_url(r["page"])
                out[alias.get(k, k)].add(q)
    return out


def strength(p: dict) -> tuple:
    e = p["evidence"]
    return (e["google_clicks"] + e["bing_clicks"], e.get("inbound_links") or 0, e["ga4_visits_90d"] + e["ai_referrals"],
            1 if p.get("indexed") else 0,
            e["google_impressions"], p.get("inlinks") or 0, p.get("words") or 0, -len(p["url"]), p["url"])


def _num(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def own_saves(domain: str) -> dict[str, set]:
    """This module's saves of keepers (the merge and its undo), as prune.Save, by norm URL and "post:<id>": they
    explain a keeper's modified date and revisions, so a keeper takes another merge after its hold."""
    out: dict[str, set] = defaultdict(set)
    for r in records(domain):
        if not isinstance(r, dict):
            continue
        k = r.get("keeper") or {}
        for e in r.get("keeper_saves") or []:
            # {"day", "at" (the modified time read back), "moved"}; a save that kept the date explains no date and no
            # revision (WordPress's revision of it carries the kept date), like the fixer's kept-date saves
            at, day_, moved = (e.get("at"), e.get("day"), e.get("moved", True) is not False) if isinstance(e, dict) else (e, e, True)
            t, d = prune._utc(at), prune._day(at) or prune._day(day_)
            if d is None:
                continue
            s = prune.Save(t.date() if t else d, "this engine", KIND, t, moves=moved, revision=moved, content=True)
            if k.get("url"):
                out[norm_url(k["url"])].add(s)
            if k.get("post_id"):
                out[f"post:{k['post_id']}"].add(s)
    return out


def all_saves(domain: str) -> tuple[dict, list[str]]:
    """Every engine save (prune.engine_saves reads this module's keeper saves too, own_saves)."""
    return prune.engine_saves(domain)


def keeper_save_days(rec: dict) -> list[str]:
    """The days this merge saved its keeper (the merge, its undo, an unmerge), oldest first; the merge's day when a save
    was sent and its outcome is unknown. The 3-day holds and the siblings read the latest."""
    days = []
    for e in rec.get("keeper_saves") or []:
        d = e.get("day") if isinstance(e, dict) else str(e)[:10]
        if prune._day(d):
            days.append(str(prune._day(d)))
    if not days and "keeper_save_sent" in (rec.get("steps") or []) and prune._day(rec.get("date")):
        days.append(str(rec["date"])[:10])
    return sorted(set(days))


def active_keepers(domain: str, recs: list | None = None) -> set[str]:
    """norm URLs of keepers that may hold moved sections: pruning never noindexes them, no merge folds them away.
    v20 (C29.D): a redirect the write journal holds points at a keeper too, so a merge record lost with a failed push
    still protects its keeper (the post id is matched to the audit's rows)."""
    out = {norm_url((r.get("keeper") or {}).get("url") or "") for r in (records(domain) if recs is None else recs)
           if isinstance(r, dict) and r.get("result") in HOLDS_SECTIONS and (r.get("keeper") or {}).get("url")}
    from .. import journal
    try:
        rows = journal.entries(domain)
    except (journal.JournalError, OSError):
        # v23 review: a damaged journal cannot say which keepers its redirects hold: prune.protection blocks the site
        # (and the write gate holds every new write), so the records' keepers are all this can give
        rows = []
    ids = {str(r.get("post_id")) for r in rows if r.get("op") == "redirect_add"
           and r.get("phase") in ("sent", "done") and r.get("post_id")}
    if ids:
        audit = store.read_json(store.data("audit", f"{domain}.json"), {}) or {}
        out |= {norm_url(a["url"]) for a in (audit.values() if isinstance(audit, dict) else [])
                if isinstance(a, dict) and a.get("url") and str(a.get("post_id") or "") in ids}
    return out


# ---------------- clusters ----------------

def corpus_posts(domain: str) -> dict | None:
    """norm url -> corpus entry of every published post (kind posts) in the corpus cache; None when there is none."""
    from .. import corpus
    doc = corpus.load(domain)
    if doc is None:
        return None
    return {norm_url(e["link"]): e for e in doc["posts"].values()
            if isinstance(e, dict) and e.get("kind") == "posts" and e.get("link")}


def doc_text(e: dict) -> str:
    title = str(e.get("title") or "")
    heads = " . ".join(e.get("heads") or [])
    return " . ".join([title] * 3 + [heads] * 2 + list(e.get("paras") or []))


def title_overlap(a: set, b: set, weight: dict[str, float]) -> float:
    """The words two titles share, as a share of the heavier title's words, each word weighted by how rare it is among
    the site's titles (a word in many titles, such as "prompt" on a prompt site, counts for little). Both titles must
    be mostly the same words: "Numerology and biohacking" / "Numerology and social science" share a template, not a
    topic (measured 2026-12-08: such pairs score under 0.5, same-topic pairs over it). 0 below 2 words."""
    if len(a) < 2 or len(b) < 2:
        return 0.0
    high = max(sum(weight.get(s, 0.0) for s in a), sum(weight.get(s, 0.0) for s in b))
    return sum(weight.get(s, 0.0) for s in a & b) / high if high > 0 else 0.0


def similar_pairs(posts: dict[str, dict], queries: dict[str, set], quiet=frozenset(),
                  extra=frozenset()) -> dict[tuple[str, str], dict]:
    """(a, b) -> {"cosine", "prose", "title", "queries", "relaxed"?} for every pair of posts on one topic (see the module
    docstring). `quiet`: keys of pages without any traffic (no_traffic); a pair with one of them may pass on
    PROSE_QUIET prose when the titles score TITLE_QUIET ("relaxed": only that page may be the weak one). `extra`:
    pairs of keys proposed elsewhere (triage's merge_301 twins, C24.D) that are scored even when they share no top
    term; they pass or fail by exactly the same gates."""
    from .links import TfIdf
    keys = sorted(posts)
    tf = TfIdf({k: doc_text(posts[k]) for k in keys})
    top: dict[str, set] = {}
    index: dict[str, set] = defaultdict(set)
    for k in keys:
        v = tf.vectors.get(k) or {}
        top[k] = {s for s, _ in sorted(v.items(), key=lambda x: (-x[1], x[0]))[:CANDIDATE_TERMS]}
        for s in top[k]:
            index[s].add(k)
    titles = {k: _title_stems(posts[k].get("title") or "") for k in keys}
    template = template_stems([_title_seq(posts[k].get("title") or "") for k in keys])
    df = Counter(s for t in titles.values() for s in t)
    size = max(len(keys), TITLE_SITE_MIN)      # a small site's few titles all share its topic words: not rare-weighted to 0
    weight = {s: 0.0 if s in template else math.log(1 + size / n) for s, n in df.items()}
    prose = TfIdf({k: " ".join(posts[k].get("paras") or []) for k in keys})
    out = {}
    proposed: dict[str, set] = defaultdict(set)
    for x, y in extra:
        if x in tf.vectors and y in tf.vectors and x != y:
            proposed[min(x, y)].add(max(x, y))
    for a in keys:
        cands = set().union(*(index[s] for s in top[a])) if top[a] else set()
        cands |= proposed.get(a, set())
        for b in sorted(c for c in cands if c > a):
            # v26 (C37.C): no pair passes below this title overlap (line "t >= TITLE_MIN or (shared and ...)"), so the
            # cheap title score goes first and the text cosines are computed only for pairs that could pass
            t = title_overlap(titles[a], titles[b], weight)
            if t < min(TITLE_MIN, TITLE_QUERY_MIN):
                continue
            cos = TfIdf.cosine(tf.vectors[a], tf.vectors[b])
            if not same_subject(posts[a], posts[b]):
                continue
            if cos < SIM_MIN:
                continue
            qa, qb = queries.get(a) or set(), queries.get(b) or set()
            q = _overlap(qa, qb) if qa and qb else None
            if q is not None and q == 0 and min(len(qa), len(qb)) >= QUERY_VETO:
                continue          # both pages are found, never for the same query: two topics
            shared = q is not None and q >= QUERY_MIN
            pcos = TfIdf.cosine(prose.vectors.get(a) or {}, prose.vectors.get(b) or {})
            # a page without any traffic whose title is the other's (template words out) needs less prose agreement
            relaxed = not shared and PROSE_MIN > pcos >= PROSE_QUIET and t >= TITLE_QUIET and bool({a, b} & quiet)
            if not shared and pcos < PROSE_MIN and not relaxed:
                continue          # no shared queries: the prose itself must say the same things
            if t >= TITLE_MIN or (shared and t >= TITLE_QUERY_MIN):
                out[(a, b)] = {"cosine": round(cos, 3), "prose": round(pcos, 3), "title": round(t, 2),
                               "queries": None if q is None else round(q, 2), **({"relaxed": True} if relaxed else {})}
    return out


def _title_seq(title: str) -> list[str]:
    from .links import content_stems
    return list(content_stems(re.split(r"\s+\|\s+", title or "")[0]))


def _title_stems(title: str) -> set[str]:
    return set(_title_seq(title))


def template_stems(seqs: list[list[str]]) -> set[str]:
    """The stems of a site's title templates: every stem of a run of 3 stems found in TEMPLATE_TITLES titles or more
    ("... What the Comparison Means and Where It Stops", "...: Calculation, Meaning and Limits"), and every stem in
    TEMPLATE_SHARE of the titles (at least TEMPLATE_MIN). Two titles that share only their template share no topic."""
    runs = Counter(r for s in seqs for r in {tuple(s[i:i + 3]) for i in range(len(s) - 2)})
    out = {w for r, n in runs.items() if n >= TEMPLATE_TITLES for w in r}
    df = Counter(w for s in seqs for w in set(s))
    least = max(TEMPLATE_MIN, TEMPLATE_SHARE * len(seqs))
    return out | {w for w, n in df.items() if n >= least}


def clusters(pages: dict[str, dict], pairs: dict) -> list[dict]:
    """Star clusters: strongest page first, each takes the not yet taken pages directly similar to it (most similar
    first, at most CLUSTER_MAX - 1). [{"keeper": url key, "weak": [url keys]}]"""
    near: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for (a, b), s in pairs.items():
        near[a].append((s["cosine"], b))
        near[b].append((s["cosine"], a))
    taken: set[str] = set()
    out = []
    for k in sorted(pages, key=lambda k: strength(pages[k]), reverse=True):
        if k in taken:
            continue
        weak = [b for _, b in sorted(near.get(k) or [], key=lambda x: (-x[0], x[1])) if b not in taken and b in pages]
        weak = weak[:CLUSTER_MAX - 1]
        if weak:
            taken |= {k, *weak}
            out.append({"keeper": k, "weak": weak})
    return out


def triage_twins(domain: str) -> set[tuple[str, str]]:
    """(weak, into) key pairs of triage's merge_301 group (data/triage noindex_review, C24.D): live posts outside the
    sitemap whose slug says the same as a sitemap page. Candidates only: each must still pass every gate here."""
    t = store.read_json(store.data("triage", f"{domain}.json"), {}) or {}
    g = (((t.get("noindex_review") or {}).get("groups") or {}).get("merge_301") or {}) if isinstance(t, dict) else {}
    return {(norm_url(r["url"]), norm_url(r["into"])) for r in g.get("urls") or []
            if isinstance(r, dict) and r.get("url") and r.get("into")}


def pair_of(pairs: dict, a: str, b: str) -> dict:
    return pairs.get((a, b)) or pairs.get((b, a)) or {}


def no_traffic(e: dict) -> bool:
    """0 Google clicks (stored history and recent), 0 Bing clicks, 0 GA4 visits, 0 AI referrals."""
    return not (e["google_clicks"] or e["google_clicks_16m"] or e["bing_clicks"] or e["ga4_visits_90d"] or e["ai_referrals"])


def traffic_rule(w: dict, k: dict, qshare: float | None) -> tuple[str, str]:
    """(the rule the weak page meets, "") or ("", why it is left)."""
    if (w["google_clicks"] == 0 and w["google_clicks_16m"] == 0 and w["google_impressions"] < prune.MAX_IMPRESSIONS
            and w["bing_clicks"] == 0 and w["ga4_visits_90d"] == 0 and w["ai_referrals"] == 0):
        return "no traffic", ""
    if w["ai_referrals"] > 0:
        return "", "AI referrals"
    clicks = max(w["google_clicks"], w["google_clicks_16m"])
    if clicks > SMALL or w["bing_clicks"] > SMALL_BING or w["ga4_visits_90d"] > SMALL_GA4 or w["google_impressions"] > SMALL_IMPRESSIONS:
        return "", "meaningful traffic"
    if qshare is None:
        return "", "small traffic, no query data to compare with the keeper"
    if qshare < QUERY_SMALL:
        return "", f"small traffic, query overlap with the keeper {qshare:.0%} (needs {QUERY_SMALL:.0%})"
    kc = max(k["google_clicks"], k["google_clicks_16m"]) + k["bing_clicks"]
    if kc < KEEPER_RATIO * max(1, clicks + w["bing_clicks"]) or k["ga4_visits_90d"] < KEEPER_RATIO * w["ga4_visits_90d"]:
        return "", f"small traffic, the keeper has under {KEEPER_RATIO}x its clicks and visits"
    return f"small traffic (keeper {KEEPER_RATIO}x, query overlap {qshare:.0%})", ""


def ymyl_review(title: str) -> bool:
    return bool(REVIEW.search(title or "")) and bool(YMYL.search(title or ""))


def product_review(title: str) -> bool:
    """A review of one product (any topic) or a YMYL roundup: merged only into a keeper on the same product."""
    return bool(re.search(r"\breview\b", title or "", re.I)) or ymyl_review(title)


NOT_ITEM = ("top", "best", "of", "for", "in", "and", "with", "over", "under", "than", "the", "to", "at", "by", "from",
            "only", "just", "all", "every", "these", "our", "my", "since", "after", "before", "until", "about", "around")
ITEM = re.compile(r"\b([A-Za-z][A-Za-z'’-]*)\s+(\d{1,4}[A-Za-z]?)\b((?:\s*(?:,|&|\+|/|\band\b|\bor\b|\bvs\.?)\s*\d{1,4}[A-Za-z]?\b)*)")
MODEL = re.compile(r"\b(?!(?:top|best)\d)([A-Za-z]{1,3}\d{1,4}[A-Za-z]{0,2}|[A-Za-z]{2,10}-\d{1,3}[A-Za-z]?)\b", re.I)
VERSUS = re.compile(r"\s+(?:vs\.?|versus|compared (?:to|with))\s+", re.I)


def _fresh_year(n: str) -> bool:
    """A year that dates the article ("2026 Guide", "Feng Shui 2026"), not a model ("Ultraboost 2020")."""
    y = date.today().year
    return bool(re.fullmatch(r"(?:19|20)\d\d", n)) and y - FRESH_BACK <= int(n) <= y + 1


def identifiers(title: str) -> set[str]:
    """Model or item numbers in a title: a number right after a word ("Race 2", "Path 6", "Life Path 1 & 11"), a model
    code ("S23", "GPT-4"), a year that names a model ("Ultraboost 2020"); never a recent year, never a list count
    ("Top 10", "50 Prompts")."""
    t = title or ""
    out = set()
    for m in ITEM.finditer(t):
        if m.group(1).lower() in NOT_ITEM:
            continue
        for n in [m.group(2), *re.findall(r"\d{1,4}[A-Za-z]?", m.group(3) or "")]:
            if not _fresh_year(n):
                out.add(n.lower())
    out |= {x.lower() for x in MODEL.findall(t)}
    return out


def _generic() -> set[str]:
    return _stems("best top guide review reviews expert tips ultimate complete compared comparison versus vs which better "
                  "pick picks ranked rated insights meaning meanings explained updated new")


def _subject(title: str) -> set[str]:
    """A title's own words: no review or guide words, no numbers, no site name after a pipe."""
    t = re.split(r"\s+\|\s+", title or "")[0]
    return {s for s in _stems(t) - _generic() if not s.isdigit()}


def compared(title: str) -> list[set[str]]:
    """The sides of an "X vs Y" (or "X compared to Y") title, as their own words; [] when it compares nothing."""
    for seg in re.split(r"\s*[:|(\[–—]\s*|\s+-\s+", title or ""):
        if VERSUS.search(seg):
            sides = [_subject(x) for x in VERSUS.split(seg)]
            return [x for x in sides if x]
    return []


def subject_problem(weak_title: str, keeper_title: str) -> str:
    """Why the weak post cannot be folded into the keeper whatever their text, or "": different or one-sided model or
    item numbers (a general page never goes into a page on one item, nor the other way); a comparison whose every side
    the keeper's title does not name; a product review of another product; a money or health (YMYL) page whose own
    title words are not all in the keeper's title."""
    ia, ib = identifiers(weak_title), identifiers(keeper_title)
    if ia != ib:
        return "the titles name different models or items" if ia and ib else "only one title names a specific item or number"
    ks = _stems(keeper_title or "")
    sides = compared(weak_title)
    if sides and not all(side <= ks for side in sides):
        return "a comparison: the keeper's title does not name every side"
    if product_review(weak_title) and same_product(weak_title, keeper_title) < YMYL_SAME:
        return ("YMYL product review" if ymyl_review(weak_title) else "product review") + " the keeper does not cover"
    if YMYL.search(weak_title or "") and not _subject(weak_title) <= ks:
        return "a money or health (YMYL) page the keeper's title does not fully cover"
    return ""


def same_subject(a: dict, b: dict) -> bool:
    """Can the two posts be one topic, one folded into the other in either direction (subject_problem)?"""
    ta, tb = a.get("title") or "", b.get("title") or ""
    return not subject_problem(ta, tb) or not subject_problem(tb, ta)


def different_items(a: str, b: str) -> bool:
    return identifiers(a) != identifiers(b)


def same_product(weak_title: str, keeper_title: str, keeper_heads=None) -> float:
    """Share of the review's own title words (review words and numbers left out) found in the keeper's title. Only the
    title: a review that compares itself with another product names it in a heading ("Kinsta vs WPX") without being
    a review of it (measured 2026-12-08). `keeper_heads` is not used."""
    own = {s for s in _stems(REVIEW.sub(" ", weak_title or "")) - _stems("guide top best review") if not s.isdigit()}
    if not own:
        return 0.0
    return len(own & _stems(keeper_title or "")) / len(own)


def plan(site: Site, day: date, read_nav: bool = True, nav_html: str | None = None) -> dict:
    """What this module would do on the site today, without writing: {"share", "blockers", "clusters": [{"keeper",
    "weak": [{"url", "merge": bool, "why" | "rule", "evidence", "similarity"}], "keeper_ok", "keeper_why"}],
    "merges": [{"keeper", "weak", "rule", ...}], "skipped": Counter, "engine_edits"}."""
    share = prune.index_share(site.domain)
    out: dict = {"share": share, "blockers": [], "clusters": [], "merges": [], "skipped": {}}
    if share is None:
        out["blockers"].append("no index share (data/indexation)")
        return out
    if share >= SHARE_MAX:
        out["blockers"].append(f"index share {share:.0%} is {SHARE_MAX:.0%} or more")
        return out
    posts = corpus_posts(site.domain)
    if posts is None:
        out["blockers"].append("no WordPress corpus cache yet (.cache/wp: written by the fixer's sync)")
        return out
    audit = {norm_url(r.get("url") or k): r for k, r in (store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}).items()
             if isinstance(r, dict)}
    ev, blockers = prune.load_evidence(site.domain, day)
    protect, more, notes_p = prune.protection(site.domain, day)     # v20 (C29.C)
    out["blockers"] = list(blockers) + more
    if notes_p:
        out["notes"] = notes_p
    tri, blocked, indexed = prune.triage_rows(site.domain), prune.blocked_urls(site.domain), _indexed(site.domain)
    queries = page_queries(site.domain)
    saves, notes = all_saves(site.domain)
    rev = prune.reviews(site.domain)
    out["engine_edits"] = {"not_read": notes}
    links_in = Counter()
    for e in posts.values():
        for t in {norm_url(l["href"]) for l in e.get("links") or [] if l.get("href")}:
            if t != norm_url(e["link"]):
                links_in[t] += 1
    audit_in = prune.inlinks({k: {"links": _list(r.get("links"))} for k, r in audit.items()})
    pruned = {norm_url(r["url"]) for r in prune.records(site.domain) if r.get("result") in ("noindexed", "already", "saving", "revert_failed")}
    recs = records(site.domain)
    keepers_of = active_keepers(site.domain, recs)
    pages = {}
    for k, e in posts.items():
        url = e["link"]
        path = path_of(url)
        if not path.strip("/") or prune.TRUST.search(path) or prune.UTILITY_TYPES.search(path):
            continue
        a = audit.get(k) or {}
        words = _num(a.get("words"))
        if words is None:
            words = sum(_words(p) for p in e.get("paras") or [])
        pages[k] = {"url": url, "post_id": e.get("id"), "title": e.get("title") or "", "heads": e.get("heads") or [],
                    "evidence": prune.page_evidence(url, ev), "indexed": indexed.get(k, False),
                    "inlinks": max(links_in.get(k, 0), audit_in.get(k, 0), _num(a.get("inlinks")) or 0), "words": words,
                    "published": str(a.get("published") or "")[:10], "modified_gmt": e.get("modified_gmt") or "",
                    "affiliate_links": _num(a.get("affiliate_links")), "audit": a, "triage": tri.get(k) or {}}
    twins = triage_twins(site.domain)
    pairs = similar_pairs({k: posts[k] for k in pages}, queries, {k for k, v in pages.items() if no_traffic(v["evidence"])},
                          extra={p for p in twins if p[0] in pages and p[1] in pages})
    out["triage_twins"] = {"proposed": len(twins), "in_corpus": sum(1 for a, b in twins if a in pages and b in pages),
                           "paired": sum(1 for a, b in twins if pair_of(pairs, a, b))}
    groups = clusters(pages, pairs)
    why: Counter = Counter()
    nav: set | None = set()
    need_nav = bool(groups)
    if need_nav:
        nav = prune.nav_urls(site, nav_html) if read_nav else None
        if nav is None:
            out["blockers"].append("homepage did not answer: navigation links not read")
    for g in groups:
        kp = pages[g["keeper"]]
        kwhy = keeper_problem(kp, day, saves, blocked, pruned, rev=rev, protect=protect)
        cl = {"keeper": kp["url"], "keeper_evidence": _ev_out(kp), "keeper_ok": not kwhy, "keeper_why": kwhy, "weak": []}
        for wk in g["weak"]:
            wp_ = pages[wk]
            sim = pair_of(pairs, g["keeper"], wk)
            qa, qk = queries.get(wk) or set(), queries.get(g["keeper"]) or set()
            qshare = (len(qa & qk) / len(qa)) if qa else None
            w_why = weak_problem(wp_, kp, day, saves, blocked, pruned, keepers_of, nav, qshare, rev=rev, protect=protect)
            rule = ""
            if not w_why:
                rule, w_why = traffic_rule(wp_["evidence"], kp["evidence"], qshare)
            if not w_why and sim.get("relaxed") and not no_traffic(wp_["evidence"]):
                w_why = f"prose similarity {sim['prose']} under {PROSE_MIN} and the page has traffic"
            if not w_why and kwhy:
                w_why = f"keeper: {kwhy}"
            item = {"url": wp_["url"], "merge": not w_why, "evidence": _ev_out(wp_), "similarity": sim,
                    "query_share": None if qshare is None else round(qshare, 2)}
            item.update({"rule": rule} if not w_why else {"why": w_why})
            cl["weak"].append(item)
            if w_why:
                why[w_why.split(":")[0] if w_why.startswith("keeper") else w_why] += 1
            else:
                out["merges"].append({"keeper": kp["url"], "keeper_id": kp["post_id"], "weak": wp_["url"],
                                      "cluster": [kp["url"], *(pages[x]["url"] for x in g["weak"])],
                                      "weak_id": wp_["post_id"], "rule": rule, "similarity": sim, "thin": thin(wp_),
                                      "thin_class": (wp_["triage"] or {}).get("triage_classification", "") in prune.THIN_CLASSES,
                                      "query_share": item["query_share"],
                                      "evidence": {"keeper": cl["keeper_evidence"], "weak": item["evidence"]}})
        out["clusters"].append(cl)
    out["skipped"] = dict(why)
    out["pairs"] = len(pairs)
    # posts left by the owner-edit rule: a revision review (prune.review_posts) may clear them
    out["edit_review"] = list(dict.fromkeys([c["keeper"] for c in out["clusters"] if c["keeper_why"].startswith("owner edit")]
                                            + [w["url"] for c in out["clusters"] for w in c["weak"]
                                               if str(w.get("why", "")).startswith("owner edit")]))
    return out


def _list(v) -> list:
    if isinstance(v, list):
        return v
    if isinstance(v, str) and v.startswith("["):
        try:
            import ast
            got = ast.literal_eval(v)
            return got if isinstance(got, list) else []
        except (ValueError, SyntaxError):
            return []
    return []


def _ev_out(p: dict) -> dict:
    e = p["evidence"]
    return {"google_clicks_16m": max(e["google_clicks"], e["google_clicks_16m"]), "google_impressions": e["google_impressions"],
            "bing_clicks": e["bing_clicks"], "ga4_visits_90d": e["ga4_visits_90d"], "ai_referrals": e["ai_referrals"],
            "indexed": bool(p.get("indexed")), "internal_inlinks": p.get("inlinks") or 0, "words": p.get("words"),
            "published": p.get("published") or "", "title": p.get("title") or "", "windows": e.get("windows") or {},
            "inbound_links": e.get("inbound_links"), "backlinks": e.get("backlinks") or prune.BACKLINKS_UNKNOWN}


def _owner_edited(p: dict, day: date, saves: dict, rev: dict | None = None) -> str:
    """prune's rule: a recent modified date counts as the owner's unless an engine save explains it, or a stored
    revision review of that very date (prune.review_clears) found no owner edit."""
    t = prune._utc(p.get("modified_gmt"))
    if t is None or (day - t.date()).days > EDIT_DAYS:
        return ""
    if prune.explained_by(prune.page_saves(saves, p["url"], p.get("post_id")), t=t) is None \
            and prune.review_clears(rev or {}, p["url"], t=t) is None:
        return f"edited {t.date()} and no engine save explains it"
    return ""


def _noindex(p: dict) -> bool:
    return str((p.get("triage") or {}).get("noindex", "")).lower() in ("yes", "true", "1")


def keeper_problem(p: dict, day: date, saves: dict, blocked: set, pruned: set, rev: dict | None = None,
                   protect: dict | None = None) -> str:
    a = p.get("audit") or {}
    k = norm_url(p["url"])
    if (protect or {}).get(k, "").startswith("Index Engine"):     # v20 (C29.C): its recovery work is left alone
        return protect[k]
    if a and _num(a.get("status")) not in (None, 200):
        return f"answers HTTP {a.get('status')}"
    if a.get("final_url") and norm_url(a["final_url"]) != k:
        return "redirects elsewhere"
    if _noindex(p) or k in pruned:
        return "noindex"
    if k in blocked:
        return "open refresh or decision"
    if why := _owner_edited(p, day, saves, rev):
        return f"owner edit: {why}"
    return ""


def weak_problem(p: dict, kp: dict, day: date, saves: dict, blocked: set, pruned: set, keepers_of: set,
                 nav: set | None, qshare, rev: dict | None = None, protect: dict | None = None) -> str:
    a = p.get("audit") or {}
    k = norm_url(p["url"])
    if k in (protect or {}):            # v20 (C29.C): a sibling's recovery work or commercial page is never merged away
        return protect[k]
    if p.get("affiliate_links") is None:
        return "affiliate links not known (crawl)"
    if p["affiliate_links"] > 0:
        return "affiliate links (commercial value): never merged away"
    if a and _num(a.get("status")) not in (None, 200):
        return f"answers HTTP {a.get('status')}"
    if a.get("final_url") and norm_url(a["final_url"]) != k:
        return "redirects elsewhere"
    if _noindex(p) or k in pruned:
        return "noindex (owner or prune): left"
    if k in keepers_of:
        return "keeper of an earlier merge"
    pub = prune._day(p.get("published"))
    if pub is not None and (day - pub).days <= MIN_AGE_DAYS:
        return f"published within {MIN_AGE_DAYS} days"
    if why := _owner_edited(p, day, saves, rev):
        return f"owner edit: {why}"
    if k in blocked:
        return "open refresh or decision"
    if nav is None:
        return "navigation not read"
    if k in nav:
        return "in the navigation"
    if why := subject_problem(p["title"], kp["title"]):
        return why
    if why := link_direction(p["evidence"], kp["evidence"]):
        return why
    if not thin(p) and (p.get("words") or 0) * MOVED_SHARE > WORDS_CAP:
        return f"not thin ({p.get('words')} words): at most {WORDS_CAP} words move, under {MOVED_SHARE:.0%} of it"
    return ""


def link_direction(w: dict, k: dict) -> str:
    """A weak page with inbound links may merge (the 301 keeps them), but never into a keeper with fewer than it.
    Unknown counts (no usable Bing link report) leave the page: never read as 0."""
    wl, kl = w.get("inbound_links"), k.get("inbound_links")
    if wl is None or kl is None:
        return "backlinks not known"
    if wl > kl:
        return f"more inbound links than the keeper ({wl} vs {kl}, Bing)"
    return ""


def thin(p: dict) -> bool:
    """prune's thin rule: under THIN_WORDS words, or a thin triage class."""
    w = p.get("words")
    return (isinstance(w, int) and 0 < w < THIN_WORDS) or \
        (p.get("triage") or {}).get("triage_classification", "") in prune.THIN_CLASSES


# ---------------- content: which sections move, and where ----------------

def top_sections(raw: str) -> list[dict]:
    """The top-level H2 sections of a post: [{"start" (the heading block's start), "body" (after the heading), "end"
    (the next section's start or the end), "text" (the heading's text)}]. An H2 inside a container (a group block, a
    div, a box) starts no section."""
    from .fixer import _block_stack, _open_containers, mask
    masked = mask(raw)
    heads = []
    for m in H2.finditer(masked):
        pos = m.start()
        stack = _block_stack(raw, pos)
        if stack not in ([], ["heading"]) or _open_containers(masked, pos):
            continue
        start = pos
        if stack == ["heading"]:
            cm = re.search(r"<!--\s+wp:heading\b(?:(?!-->).)*-->\s*$", raw[max(0, pos - 400):pos], re.S)
            if not cm:
                continue
            start = max(0, pos - 400) + cm.start()
        body = m.end()
        em = re.match(r"\s*<!--\s+/wp:heading\s+-->", raw[body:])
        if em:
            body += em.end()
        heads.append({"start": start, "body": body, "text": _text(raw[m.start(1):m.end(1)])})
    for i, h in enumerate(heads):
        h["end"] = heads[i + 1]["start"] if i + 1 < len(heads) else len(raw)
    return heads


def insert_point(secs: list[dict]) -> int | None:
    """Index of the keeper section the moved sections go before: the first of its closing run (conclusion, FAQ,
    sources...), else its last section. None without a top-level H2."""
    if not secs:
        return None
    i = len(secs)
    while i > 0 and CLOSING.match(secs[i - 1]["text"]):
        i -= 1
    return i if i < len(secs) else len(secs) - 1


def _rel(attrs) -> list[str]:
    v = attrs if isinstance(attrs, list) else str(attrs or "").split()
    return [w.lower() for w in v]


def _inline(el, base: str, unwrap: set[str]) -> str:
    """The element's children as plain inline HTML: text escaped, links (absolute; rel words other than nofollow,
    ugc, noopener, noreferrer dropped), bold, italics, code and line breaks kept, any other tag unwrapped."""
    from bs4 import Comment, NavigableString
    out = []
    for c in el.children:
        if isinstance(c, Comment):
            continue
        if isinstance(c, NavigableString):
            out.append(html.escape(str(c), quote=False))
            continue
        name = (c.name or "").lower()
        if name in ("ul", "ol"):
            continue
        if name == "br":
            out.append("<br>")
            continue
        inner = _inline(c, base, unwrap)
        if name == "a":
            href = urljoin(base, html.unescape(str(c.get("href") or "")).strip()).split("#")[0]
            if urlsplit(href).scheme not in ("http", "https") or norm_url(href) in unwrap:
                out.append(inner)
            else:
                rel = [w for w in _rel(c.get("rel")) if w in REL_KEPT]
                out.append(f'<a href="{html.escape(href, quote=True)}"' + (f' rel="{" ".join(rel)}"' if rel else "") + f">{inner}</a>")
        elif name in INLINE:
            out.append(f"<{name}>{inner}</{name}>")
        else:
            out.append(inner)
    return "".join(out)


def _drop_claims(text: str) -> tuple[str, int]:
    """The text without the sentences aeo/quality.py flags as first-person money or result claims, and how many."""
    from ..quality import SENTENCE, claims
    kept, dropped = [], 0
    for sent in SENTENCE.split(text):
        if sent.strip() and claims(sent):
            dropped += 1
        else:
            kept.append(sent)
    return " ".join(s.strip() for s in kept if s.strip()), dropped


def _bad(el, base: str) -> str:
    """Why an element is never moved, or ""."""
    from ..page import DISCLOSURE
    from .fixer import AFFILIATE_BOX, BOX_MARK, CALLOUT_CLASS, CALLOUT_STYLE, REFERENCE_TEXT, SHORTCODE, affiliate_href
    src = str(el)
    text = _text(src)
    if EMBEDDED.search(src):
        return "image, table, embed or form"
    if SHORTCODE.search(text) or SHORTCODE.search(src):
        return "shortcode"
    if "<!-- wp:" in src and re.search(r"<!--\s+wp:(?!paragraph|list|list-item|heading)", src):
        return "plugin block"
    if AFFILIATE_BOX.search(src) or BOX_MARK.search(src) or CALLOUT_CLASS.search(src) or CALLOUT_STYLE.search(src):
        return "product, affiliate or callout box"
    for a in el.find_all("a"):
        if affiliate_href(str(a.get("href") or ""), base) or {"sponsored"} & set(_rel(a.get("rel"))):
            return "affiliate link"
    if DISCLOSURE.search(text) or REFERENCE_TEXT.match(text):
        return "disclosure or reference line"
    return ""


def clean_section(fragment: str, base: str, unwrap: set[str]) -> tuple[list[tuple[str, str]], list[str], int]:
    """The movable elements of a section body as [(tag, inner html)] (lists: inner is the <li> items), what was left
    out (reasons), and the number of claim sentences dropped."""
    from bs4 import BeautifulSoup, Comment, NavigableString
    soup = BeautifulSoup(fragment, "html.parser")
    out, left, claims_dropped = [], [], 0
    for c in soup.contents:
        if isinstance(c, Comment):
            continue
        if isinstance(c, NavigableString):
            if str(c).strip():
                left.append("loose text")
            continue
        name = (c.name or "").lower()
        if name not in KEPT_TAGS:
            left.append(name)
            continue
        if why := _bad(c, base):
            left.append(why)
            continue
        if name in ("ul", "ol"):
            items = []
            for li in c.find_all("li", recursive=False):
                inner, n = _keep_text(li, _inline(li, base, unwrap).strip())
                claims_dropped += n
                if inner:
                    items.append(inner)
            if items:
                out.append((name, "".join(f"<li>{i}</li>" for i in items)))
            continue
        inner = _inline(c, base, unwrap).strip()
        if name in ("h3", "h4"):
            t = _text(inner)
            if t:
                out.append(("h3", html.escape(t, quote=False)))
            continue
        kept, n = _keep_text(c, inner)
        claims_dropped += n
        if kept is None:
            left.append("first-person money or result claim")
            continue
        if _words(_text(kept)) >= 1:
            out.append(("p", kept))
    return out, left, claims_dropped


def _keep_text(el, inner: str) -> tuple[str | None, int]:
    """(`inner` without its first-person money or result claims, how many): plain text loses those sentences; an
    element with markup (a link, bold) that holds one is left out whole (None), so no sentence is cut out of markup."""
    t, n = _drop_claims(_text(inner))
    if not n:
        return inner, 0
    if any(getattr(x, "name", None) for x in el.children):
        return None, n
    return (html.escape(t, quote=False) or None), n


def merge_id(rec_id: str) -> str:
    import hashlib
    return hashlib.sha1(rec_id.encode("utf-8")).hexdigest()[:8]


def render(heading: str, elements: list[tuple[str, str]], gutenberg: bool, mid: str = "") -> str:
    """The moved section as the keeper's editor stores it, every element marked with class MARK and MARK_ID + mid (a
    class, not a data attribute: Gutenberg keeps a block's className and would call a core block with an unknown
    attribute invalid)."""
    h = html.escape(heading, quote=False)
    cls = f"{MARK} {MARK_ID}{mid}" if mid else MARK
    if not gutenberg:
        parts = [f'<h2 class="{cls}">{h}</h2>']
        for tag, inner in elements:
            parts.append(f'<{tag} class="{cls}">{inner}</{tag}>')
        return "\n\n".join(parts)
    parts = [f'<!-- wp:heading {{"className":"{cls}"}} -->\n<h2 class="wp-block-heading {cls}">{h}</h2>\n<!-- /wp:heading -->']
    for tag, inner in elements:
        if tag == "p":
            parts.append(f'<!-- wp:paragraph {{"className":"{cls}"}} -->\n<p class="{cls}">{inner}</p>\n<!-- /wp:paragraph -->')
        elif tag == "h3":
            parts.append(f'<!-- wp:heading {{"level":3,"className":"{cls}"}} -->\n<h3 class="wp-block-heading {cls}">{inner}</h3>\n'
                         f'<!-- /wp:heading -->')
        else:
            items = re.findall(r"<li>(.*?)</li>", inner, re.S)
            lis = "".join(f"<!-- wp:list-item -->\n<li>{i}</li>\n<!-- /wp:list-item -->" for i in items)
            attrs = '{"ordered":true,"className":"%s"}' % cls if tag == "ol" else '{"className":"%s"}' % cls
            parts.append(f'<!-- wp:list {attrs} -->\n<{tag} class="wp-block-list {cls}">{lis}</{tag}>\n<!-- /wp:list -->')
    return "\n\n".join(parts)


MARKED = re.compile(r"<(h2|h3|h4|p|ul|ol)\b[^>]*>", re.I)


def strip_merge(raw: str, mid: str) -> tuple[str, int]:
    """The keeper without the elements of merge `mid` (found by their MARK_ID class, whatever was edited inside them
    since), each with its Gutenberg block comments and the blank line after it; and how many were taken out."""
    from .fixer import _element_end, mask
    cls = f"{MARK_ID}{mid}"
    if not mid or cls not in raw:
        return raw, 0
    masked = mask(raw)
    spans: list[tuple[int, int]] = []
    for m in MARKED.finditer(raw):
        if masked[m.start()] != "<" or (spans and m.start() < spans[-1][1]):
            continue          # inside a comment or an attribute, or inside an element already taken
        c = re.search(r'\bclass\s*=\s*"([^"]*)"', m.group(0))
        if not c or cls not in c.group(1).split():
            continue
        tag = m.group(1).lower()
        start, end = m.start(), _element_end(masked, tag, m.start())
        if end >= len(raw) and not re.search(rf"</{tag}\s*>\s*$", raw[:end], re.I):
            continue          # no end tag: left, and reported (the class stays in the content)
        lead = re.search(r"<!--\s+wp:[a-z0-9/-]+\s+(\{(?:(?!-->).)*\})\s*-->\s*$", raw[max(0, start - 600):start], re.S)
        if lead and cls in lead.group(1):
            start = max(0, start - 600) + lead.start()
            close = re.match(r"\s*<!--\s+/wp:[a-z0-9/-]+\s+-->", raw[end:])
            if close:
                end += close.end()
        if raw[end:end + 2] == "\n\n":
            end += 2
        spans.append((start, end))
    for s, e in reversed(spans):
        raw = raw[:s] + raw[e:]
    return raw, len(spans)


def unlink(raw: str, base: str, target: str) -> tuple[str, list[dict]]:
    """The keeper with its own links to `target` (the weak post) unwrapped, the anchor text kept (an engine Related line
    to it goes whole): after the redirect, internal_redirect would point them at the keeper itself. Returns the new
    raw and what changed, as {"before", "old", "new", "after"} (40 characters each side, in the new content), which
    relink puts back."""
    from .fixer import A_START, anchor_tags, mask, prose_paragraphs, related_para_at
    masked = mask(raw)
    spans = [(pm.start(), pm.end()) for pm, _ in prose_paragraphs(raw, masked)]
    want = exact_key(target)
    edits = []
    for start, attrs in anchor_tags(raw):
        href = attrs.get("href")
        if not href or href[0] is None or not any(s <= start < e for s, e in spans):
            continue
        if exact_key(urljoin(base, html.unescape(href[0]).strip()).split("#")[0]) != want:
            continue
        if span := related_para_at(raw, start):
            edits.append((span[0], span[1], ""))
            continue
        tag_end = masked.index(">", start) + 1
        close = re.compile(r"</a\s*>", re.I).search(masked, tag_end)
        nxt = A_START.search(masked, tag_end)
        if not close or (nxt and nxt.start() < close.start()):
            continue
        edits.append((start, close.end(), raw[tag_end:close.start()]))
    out = []
    for s, e, new in sorted(set(edits), reverse=True):
        old = raw[s:e]
        raw = raw[:s] + new + raw[e:]
        out.append({"before": raw[max(0, s - 40):s], "old": old, "new": new, "after": raw[s + len(new):s + len(new) + 40]})
    return raw, out


def relink(raw: str, changes: list[dict]) -> tuple[str, int]:
    """Put back what unlink changed, each where its text and context are found exactly once; how many were not."""
    missed = 0
    for c in changes:
        needle, back = c["before"] + c["new"] + c["after"], c["before"] + c["old"] + c["after"]
        if raw.count(back) == 1:
            continue          # already there (the save that took it out never landed)
        if needle and raw.count(needle) == 1:
            raw = raw.replace(needle, back, 1)
        else:
            missed += 1
    return raw, missed


def prepare(keeper_raw: str, weak_raw: str, keeper_url: str, weak_url: str, unwrap=(), mid: str = "") -> dict:
    """Which sections of the weak post move into the keeper, and the keeper's new content: {"moved": [{"heading",
    "words", "left_out", "claims_dropped"}], "skipped": [{"heading", "why"}], "words", "insert_before" (the keeper
    heading), "position", "inserted" (the exact text added), "content" (the keeper's new raw content, or None when
    nothing moves), "why" (when nothing moves)}."""
    from .links import TfIdf
    out = {"moved": [], "skipped": [], "words": 0, "insert_before": "", "position": None, "inserted": "", "content": None}
    ksecs, wsecs = top_sections(keeper_raw), top_sections(weak_raw)
    at = insert_point(ksecs)
    if at is None:
        out["why"] = "the keeper has no top-level H2: nothing can be placed safely, nothing moved"
        return out
    if not wsecs:
        out["why"] = "the weak post has no top-level H2 section: nothing moved"
        return out
    unwrap = {norm_url(keeper_url), norm_url(weak_url), *(norm_url(u) for u in unwrap)}
    kheads = [_stems(_text(m.group(2))) for m in ANY_HEAD.finditer(keeper_raw)]
    ktexts = {f"k{i}": _text(keeper_raw[s["start"]:s["end"]]) for i, s in enumerate(ksecs)}
    wtexts = {f"w{i}": _text(weak_raw[s["body"]:s["end"]]) for i, s in enumerate(wsecs)}
    tf = TfIdf({**ktexts, **wtexts})
    blocks = []
    for i, s in enumerate(wsecs):
        head = s["text"]
        if not head or CLOSING.match(head) or NOT_MOVED.match(head):
            out["skipped"].append({"heading": head, "why": "closing or boilerplate section"})
            continue
        if NUMBERED.match(head):
            out["skipped"].append({"heading": head, "why": "a numbered item of the weak post's list"})
            continue
        if len(out["moved"]) >= MAX_SECTIONS:
            out["skipped"].append({"heading": head, "why": f"over {MAX_SECTIONS} sections"})
            continue
        hs = _stems(head)
        cover = max((_overlap(hs, k) for k in kheads), default=0.0)
        if cover >= HEAD_COVERED:
            out["skipped"].append({"heading": head, "why": f"the keeper has a heading on it ({cover:.0%} shared)"})
            continue
        body = max((TfIdf.cosine(tf.vectors[f"w{i}"], tf.vectors[k]) for k in ktexts), default=0.0)
        if body >= BODY_COVERED:
            out["skipped"].append({"heading": head, "why": f"the keeper already says this (similarity {body:.2f})"})
            continue
        elements, left, dropped = clean_section(weak_raw[s["body"]:s["end"]], weak_url, unwrap)
        words = _words(head) + sum(_words(_text(inner)) for _, inner in elements)
        if words - _words(head) < SECTION_MIN_WORDS:
            out["skipped"].append({"heading": head, "why": f"under {SECTION_MIN_WORDS} words of prose after cleaning"})
            continue
        if out["words"] + words > WORDS_CAP:
            out["skipped"].append({"heading": head, "why": f"over the {WORDS_CAP}-word cap"})
            continue
        out["words"] += words
        out["moved"].append({"heading": head, "words": words, "left_out": sorted(set(left)), "claims_dropped": dropped})
        blocks.append(render(head, elements, "<!-- wp:" in keeper_raw, mid))
    if not blocks:
        out["why"] = "no section of the weak post covers something the keeper lacks: redirect only"
        return out
    pos = ksecs[at]["start"]
    out.update(insert_before=ksecs[at]["text"], position=pos, inserted="\n\n".join(blocks) + "\n\n")
    out["content"] = keeper_raw[:pos] + out["inserted"] + keeper_raw[pos:]
    return out


def affiliate_count(raw: str, base: str) -> int:
    from .fixer import affiliate_href, anchor_tags
    n = 0
    for _, attrs in anchor_tags(raw):
        href = attrs.get("href")
        if href and affiliate_href(href[0] or "", base):
            n += 1
    return n


# ---------------- redirects ----------------

def _why(exc: Exception) -> str:
    """An error of a redirect request for the record: the HTTP status with the helper's code, else the error's name."""
    from ..wp import WriteConflict
    if (code := status_of(exc)) is None:
        return f"{type(exc).__name__}" + (f": {str(exc)[:160]}" if isinstance(exc, WriteConflict) else "")
    try:
        said = exc.response.json()
    except Exception:
        said = None
    return f"HTTP {code} {str(said.get('code') or '') if isinstance(said, dict) else ''}".strip()


class Redirects:
    """The helper's redirect map (version 4, feature `redirects`): GET/POST/DELETE /wp-json/aeo/v1/redirects."""
    via = "helper"

    def __init__(self, wp):
        self.wp = wp
        self.url = f"{wp.root}/aeo/v1/redirects"

    def _page(self, path: str) -> str:
        """The address a redirect entry serves (the lock's page, C29.A)."""
        host = urlsplit(self.wp.root).netloc if getattr(self.wp, "root", "") else ""
        return f"https://{host}{path if str(path).startswith('/') else '/' + str(path)}" if host else ""

    def listing(self) -> dict[str, int] | None:
        from ..wp import nocache
        try:
            r = self.wp.session.get(self.url, params=nocache(), timeout=40)
            data = r.json() if r.status_code == 200 else None
        except Exception:
            return None
        if not isinstance(data, dict) or not isinstance(data.get("redirects"), list):
            return None
        return {str(x.get("path")): int(x.get("post_id") or 0) for x in data["redirects"] if isinstance(x, dict)}

    def add(self, path: str, post_id: int, absent: bool = False) -> str:
        """"" when the map now holds path -> post_id, else why not."""
        key = redirect_key(path)

        def reconcile():      # the answer was lost: does the map hold the entry now?
            held = self.listing() or {}
            return ("done", {"path": key, "post_id": post_id}) if held.get(key) == int(post_id) else ("unknown", None)
        def pre():
            from ..wp import WriteConflict
            got = self.listing()
            if got is None or key in got:
                raise WriteConflict("Existing or unreadable redirect map")
            return None
        try:
            data = mutate(self.wp, "redirect_add", "posts", int(post_id), REDIRECT,
                          lambda: answered(self.wp.session.post(self.url, json={"path": path, "post_id": int(post_id)},
                                                                timeout=60)).json(),
                          **({"pre": pre} if absent else {}),
                          url=self._page(path), path=path, reconcile=reconcile,
                          check={"settle_by": "redirect", "path_key": key, "expect_keys": ["path", "post_id"],
                                 "expect": journal.expect_hash({"path": key, "post_id": int(post_id)})})
        except Exception as exc:
            return _why(exc)
        if not isinstance(data, dict) or data.get("path") != redirect_key(path) or int(data.get("post_id") or 0) != int(post_id):
            return "the helper did not confirm the entry"
        return ""

    def remove(self, path: str, expect_post: int | None = None) -> str:
        """"" when the map no longer holds the path (removed, or not there), else why not."""
        def pre():
            from ..wp import WriteConflict
            got = self.listing()
            if got is None or got.get(redirect_key(path)) != expect_post:
                raise WriteConflict("Redirect changed since approval")
            return None
        try:
            mutate(self.wp, "redirect_remove", "posts", expect_post or 0, REDIRECT,
                   lambda: answered(self.wp.session.delete(self.url, params={"path": path}, timeout=60)),
                   **({"pre": pre} if expect_post is not None else {}),
                   url=self._page(path), path=path)
        except Exception as exc:
            return _why(exc)
        got = self.listing()
        if got is None:
            return "the map could not be read back"
        return "" if redirect_key(path) not in got else "still in the map"


def redirect_tool(wp) -> tuple[Redirects | None, str]:
    """The helper's redirects when it offers them, else (None, why). The Redirection plugin's REST API is detected and
    named, never written (no portfolio site runs it; checked 2026-12-08): the helper is the one mechanism."""
    h = wp.helper() if hasattr(wp, "helper") else {}
    if h and int(h.get("version") or 0) >= HELPER_MIN_VERSION and "redirects" in (h.get("features") or ()):
        return Redirects(wp), ""
    seen = f"answers version {h.get('version')}" if h else "not installed or not answering"
    extra = ""
    try:
        r = wp.session.get(f"{wp.root}/", timeout=30)
        if r.status_code == 200 and "redirection/v1" in ((r.json() or {}).get("namespaces") or []):
            extra = "; the Redirection plugin is installed, but the engine uses only the helper's redirects"
    except Exception:
        pass
    return None, f"needs helper version {HELPER_MIN_VERSION} with redirects ({seen}): run `aeo helper`{extra}"


# ---------------- live checks ----------------

def _fetch(url: str, follow: bool = True):
    from ..http import fetch_as
    from .fixer import busted
    return fetch_as(busted(url), "Googlebot", follow=follow, timeout=30, tries=2)


def keeper_live(url: str, headings: list[str]) -> tuple[bool | None, str]:
    """Does the keeper answer 200, name itself canonical, carry no noindex and show every moved heading? None when the
    page could not be judged (no answer, a challenge)."""
    from ..page import parse
    from .fixer import _live_ok
    f = _fetch(url)
    if why := _live_ok(f):
        return None, why
    facts = parse(url, f.text, f.status, f.headers)
    if facts.noindex:
        return False, "the keeper serves noindex"
    from .fixer import unbusted
    if facts.canonical and exact_key(unbusted(facts.canonical)) != exact_key(url):
        return False, f"the keeper's canonical is {facts.canonical}"
    page = _plain(_text(f.text))
    missing = [h for h in headings if _plain(h) not in page]
    if missing:
        return False, f"the live keeper does not show {missing[0]!r}"
    return True, "HTTP 200" + (f", {len(headings)} moved heading(s) shown" if headings else "")


def old_live(old: str, keeper: str) -> tuple[bool | None, str]:
    """Does the old address answer 301 to the keeper? None when it could not be judged."""
    from ..http import is_challenge
    from .fixer import unbusted
    f = _fetch(old, follow=False)
    if f.error or not f.status or is_challenge(f.status, f.headers, f.text):
        return None, f"old address not judged ({f.error or f.status})"
    loc = (f.headers or {}).get("location") or ""
    if f.status != 301:
        return False, f"old address answers HTTP {f.status}" + (f" to {loc}" if loc else "")
    to = unbusted(urljoin(old, loc))
    if exact_key(to) != exact_key(keeper):
        return False, f"old address redirects to {to}, not the keeper"
    return True, "HTTP 301 to the keeper"


def _twice(check, *a):
    """A check asked again after a pause while it cannot be judged (None)."""
    import time
    ok, how = check(*a)
    for wait in RECHECK_WAITS:
        if ok is not None:
            break
        time.sleep(wait)
        ok, how = check(*a)
    return ok, how


# ---------------- records ----------------

def _records_path(domain: str) -> Path:
    return store.data("consolidate", f"{domain}.json")


def records(domain: str) -> list[dict]:
    return store.read_json(_records_path(domain), []) or []


def _save_record(domain: str, rec: dict) -> None:
    with store.LOCK:
        rows = records(domain)
        for i, r in enumerate(rows):
            if r.get("id") == rec["id"]:
                rows[i] = rec
                break
        else:
            rows.append(rec)
        store.write_json(_records_path(domain), rows)


def written_today(domain: str, day: date) -> int:
    return sum(1 for r in records(domain) if r.get("date") == str(day) and r.get("result") in COUNTED)


def action_plan(site: Site, day: date, merges: list[dict]) -> list[dict]:
    """The writes in the portfolio-growth action-plan format: a redirect is destructive there, so each carries the
    owner's standing approval (the auto_fix switch), P4, backups, rollback, the history review and the equivalent
    intent (the cluster rule: same topic, the weak page's traffic none or small)."""
    return [{"title": f"{KIND} {m['weak']} into {m['keeper']}", "target": m["weak"], "destination": m["keeper"],
             "action_type": "redirect", "evidence": json.dumps({"rule": m["rule"], "similarity": m["similarity"],
                                                                "query_share": m.get("query_share"), **m["evidence"]}, sort_keys=True),
             "historical_review": True, "equivalent_intent_confirmed": True, "approval_required": True,
             "approval": f"owner: auto_fix {KIND} switched on for {site.domain} (owner decision 2026-12-08)",
             "permission_level": "P4", "risk": "medium",
             "validation": "the keeper shows the moved sections live; the old address answers 301 to the keeper; else undone",
             "backup": f"backups/{site.domain}/<post id>-{day}-{KIND}.json (the keeper's content, the weak post's status and slug)",
             "rollback": f"python -m aeo unmerge {m['weak']} --site {site.domain}",
             "success_metric": "the site's indexed share; the keeper's clicks and impressions (impact)",
             "observation_window": "28 days"} for m in merges]


# ---------------- writing ----------------

def _state(wp, kind: str, pid: int) -> dict | None:
    resp = wp.session.get(f"{wp.base}/{kind}/{pid}", params={"context": "edit", "_fields": "id,date_gmt,modified_gmt,status,slug,link"},
                          timeout=40)
    if resp.status_code in (401, 403, 404):
        return None
    resp.raise_for_status()
    return resp.json() or None


def _backup(site: Site, pid: int, day: date, payload: dict) -> str:
    p = store.path("backups", site.domain, f"{pid}-{day}-{KIND}.json")
    if not p.exists():
        store.write_json(p, payload)
    return str(p.relative_to(store.path())).replace("\\", "/")


def _hold(site: Site, day: date, url: str, pid) -> str:
    from .fixer import _own_hold, _sibling_hold, own_edits
    return _sibling_hold(site, url, day, pid) or _own_hold(own_edits(site, day), url, pid)


def merge_one(ctx: Ctx, site: Site, wp, red: Redirects, m: dict) -> dict:
    """Fold one weak post into its keeper (see the module docstring). Returns the record."""
    day = ctx.day
    rec = {"id": f"{KIND}-{norm_url(m['weak'])}-{day}", "date": str(day), "fix": KIND, "url": m["weak"],
           "keeper": {"url": m["keeper"]}, "weak": {"url": m["weak"]}, "rule": m["rule"], "similarity": m["similarity"],
           "query_share": m.get("query_share"), "evidence": m["evidence"],
           "backlinks": f"weak {(m['evidence'].get('weak') or {}).get('backlinks') or prune.BACKLINKS_UNKNOWN}; "
                        f"keeper {(m['evidence'].get('keeper') or {}).get('backlinks') or prune.BACKLINKS_UNKNOWN}",
           "result": "skipped"}
    rec["merge_id"] = mid = merge_id(rec["id"])
    if norm_url(m["weak"]) == norm_url(m["keeper"]) or not path_of(m["weak"]).strip("/"):
        return {**rec, "detail": "the keeper itself or the homepage: never redirected"}
    if len(path_of(m["weak"])) > MAX_PATH:
        return {**rec, "detail": f"the old path is over {MAX_PATH} characters: the helper's map does not take it"}
    kpost, wpost = wp.find(m["keeper"]), wp.find(m["weak"])
    if not kpost or not wpost:
        return {**rec, "detail": "keeper or weak post not published at its address"}
    if kpost["kind"] != "posts" or wpost["kind"] != "posts" or kpost["id"] == wpost["id"]:
        return {**rec, "detail": "only two different WordPress posts are merged"}
    rec["keeper"].update(post_id=kpost["id"], kind="posts")
    rec["weak"].update(post_id=wpost["id"], kind="posts")
    for url, pid in ((m["keeper"], kpost["id"]), (m["weak"], wpost["id"])):
        if why := _hold(site, day, url, pid):
            return {**rec, "result": "deferred", "detail": why}
    kstate, wstate = _state(wp, "posts", kpost["id"]), _state(wp, "posts", wpost["id"])
    if not kstate or not wstate or kstate.get("status") != "publish" or wstate.get("status") != "publish":
        return {**rec, "detail": "not published, or not readable with this login"}
    for st, url in ((kstate, m["keeper"]), (wstate, m["weak"])):
        if norm_url(st.get("link") or "") != norm_url(url) or exact_key(st.get("link") or "") != exact_key(url):
            return {**rec, "detail": f"WordPress serves this post at {st.get('link')}"}
    if not prune._when_old(wstate.get("date_gmt"), MIN_AGE_DAYS, day):
        return {**rec, "detail": f"WordPress says the weak post was published {str(wstate.get('date_gmt'))[:10]}"}
    saves, _ = all_saves(site.domain)
    for st, url, who in ((kstate, m["keeper"], "keeper"), (wstate, m["weak"], "weak post")):
        edited, engine = prune.owner_edit(wp, "posts", st["id"], st, prune.page_saves(saves, url, st["id"]), day)
        prune.record_review(site.domain, url, "posts", st["id"], st, edited, engine, day)
        if edited:
            return {**rec, "detail": f"{who}: {edited}"}
        if engine:
            rec.setdefault("edits_by_engines", {})[who] = engine
    weak_aff, keeper_aff = affiliate_count(wpost["raw"], m["weak"]), affiliate_count(kpost["raw"], m["keeper"])
    rec["affiliate_links"] = {"weak": weak_aff, "keeper": keeper_aff, "moved": 0}
    if weak_aff:            # v20 (C29.C): a page with affiliate value is never merged away
        return {**rec, "detail": f"the weak post has {weak_aff} affiliate link(s): a page with affiliate value is never merged away"}
    if why := subject_problem(_text(wpost["title"]), _text(kpost["title"])):
        return {**rec, "detail": why}
    # both live before anything is written: the weak address serves the weak post, the keeper is fine
    pre, how = _twice(keeper_live, m["keeper"], [])
    if not pre:
        return {**rec, "result": "deferred" if pre is None else "skipped", "detail": f"keeper before the merge: {how}"}
    from ..wp import post_ids
    wl = _fetch(m["weak"])
    if wl.status != 200 or wpost["id"] not in {i for _, i in post_ids(wl.text)}:
        return {**rec, "result": "deferred", "detail": f"the weak address does not answer 200 naming post {wpost['id']} (HTTP {wl.status or wl.error})"}
    # the keeper's own links to the weak post go (their text stays): after the redirect they would point at itself
    kraw, unlinked = unlink(kpost["raw"], m["keeper"], m["weak"])
    prep = prepare(kraw, wpost["raw"], m["keeper"], m["weak"], unwrap=m.get("cluster") or (), mid=mid)
    content = prep["content"] if prep["content"] is not None else (kraw if unlinked else None)
    rec["moved"] = prep["moved"]
    rec["skipped_sections"] = prep["skipped"]
    rec["words_added"] = prep["words"]
    rec["unlinked"] = unlinked
    if prep.get("why"):
        rec["content_note"] = prep["why"]
    weak_words = _words(_text(wpost["raw"]))
    rec["weak_words"] = weak_words
    if not (m.get("thin_class") or 0 < weak_words < THIN_WORDS) and prep["words"] < MOVED_SHARE * weak_words:
        return {**rec, "detail": f"not thin ({weak_words} words) and {prep['words']} of them would move "
                                 f"(under {MOVED_SHARE:.0%}): its content would be lost"}
    # the owner's daily request limit and excluded paths, for every request of the merge before its first one: a merge
    # is done whole or not started (its undo passes the limits)
    from .. import limits
    if why := limits.refusal(site.domain, [m["keeper"], m["weak"]], need=(content is not None) + 2):
        return {**rec, "result": "deferred", "detail": f"not started: {why}"}
    from .. import allocation, pagestate      # v25 (C36): slots held for higher-value writes; never into such a keeper
    rec["slots"] = (content is not None) + 2          # what the merge asks for is what it spends (C36.B)
    if why := (allocation.why_not(site.domain, KIND, day, need=rec["slots"])
               or pagestate.blocked(site.domain, m["keeper"], day)):
        return {**rec, "result": "deferred", "detail": f"not started: {why}"}
    path = path_of(m["weak"])
    rec["redirect"] = {"via": red.via, "path": path, "key": redirect_key(path), "post_id": kpost["id"]}
    rec["keeper_backup"] = _backup(site, kpost["id"], day, {"post_id": kpost["id"], "kind": "posts", "url": m["keeper"],
                                                           "modified_gmt": kstate.get("modified_gmt"), "content": kpost["raw"]})
    rec["weak_backup"] = _backup(site, wpost["id"], day, {"post_id": wpost["id"], "kind": "posts", "url": m["weak"],
                                                         **{k: wstate.get(k) for k in ("status", "slug", "link", "modified_gmt")}})
    rec["weak_before"] = {k: wstate.get(k) for k in ("status", "slug", "link")}
    rec["keeper_modified_before"] = kstate.get("modified_gmt")
    rec["keeper_saves"] = []
    rec["steps"] = []
    rec["result"] = "saving"
    rec["inserted"] = prep["inserted"]     # before the save: a save that raised or a stopped run may still have landed
    if content is not None:
        rec["steps"].append("keeper_save_sent")
    _save_record(site.domain, rec)          # on file before the first write: a crash still counts and is settled
    try:
        fail = ""
        if content is not None:
            try:
                saved = wp.save("posts", kpost["id"], content)
            except Exception as exc:
                saved, fail = None, f"keeper save failed: {type(exc).__name__}: {str(exc)[:120]}"
                rec["steps"].append("keeper_save_raised")
            if saved is not None:
                rec["steps"].append("keeper_saved")
                rec["keeper_saves"].append(_save_entry(wp, kpost["id"], day, True))
                rec["keeper_saved_sha"] = _sha(saved)
                if saved != content:
                    # WordPress stored something else than what was sent: only the inserted part may differ
                    at = prep["position"]
                    pre_, post_ = (content[:at], content[at + len(prep["inserted"]):]) if at is not None else ("", "")
                    if at is not None and saved.startswith(pre_) and saved.endswith(post_) and len(saved) > len(pre_) + len(post_):
                        rec["inserted"] = saved[len(pre_):len(saved) - len(post_)]
                    else:
                        fail = "WordPress stored the keeper with other changes than the moved sections"
                        rec["keeper_restore"] = "whole backup"
                _save_record(site.domain, rec)
            if not fail:
                ok, how = _twice(keeper_live, m["keeper"], [x["heading"] for x in prep["moved"]])
                rec["recheck"] = {"keeper": how}
                if not ok:
                    fail = f"keeper after the save: {how}"
        if not fail:
            fail = red.add(path, kpost["id"])
            fail = f"redirect not added: {fail}" if fail else ""
            if not fail:
                rec["steps"].append("redirect_added")
                _save_record(site.domain, rec)
        if not fail:
            rec["steps"].append("weak_status_sent")
            try:
                got = wp.set_status("posts", wpost["id"], "draft", url=m["weak"])
            except Exception as exc:     # a save can commit and still fail: look before calling it an error
                try:
                    got = (wp.post_state("posts", wpost["id"]) or {}).get("status") or type(exc).__name__
                except Exception as exc2:
                    got = f"{type(exc).__name__}, re-read {type(exc2).__name__}"
            if got == "draft":
                rec["steps"].append("weak_drafted")
                _save_record(site.domain, rec)
            else:
                fail = f"the weak post's status change answered {got!r}"
        if not fail:
            ok, how = _twice(old_live, m["weak"], m["keeper"])
            rec.setdefault("recheck", {})["old"] = how
            if ok:
                ok2, how2 = _twice(keeper_live, m["keeper"], [x["heading"] for x in prep["moved"]])
                rec["recheck"]["keeper_after"] = how2
                if not ok2:
                    fail = f"keeper after the redirect: {how2}"
            else:
                fail = f"old address after the merge: {how}"
        if not fail:
            rec.update(result="merged", detail=f"{len(prep['moved'])} section(s), {prep['words']} words moved; "
                                                f"{path} answers 301 to the keeper; post {wpost['id']} is a draft")
            return rec
        rec["detail"] = fail
        undo = _undo(wp, red, rec, day)
        rec["undo"] = undo
        rec["result"] = "reverted" if undo["ok"] else "restore_failed"
    finally:
        if rec["result"] == "saving":
            rec["detail"] = "stopped between the writes and their checks: the next run settles it"
        _save_record(site.domain, rec)
    if rec["result"] == "restore_failed":
        _restore_action(ctx, site, rec)
    return rec


def _sha(text: str) -> str:
    import hashlib
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _save_entry(wp, pid: int, day: date, moved: bool) -> dict:
    """One keeper save for the record: {"day" (the run's day: the holds count from it), "at" (the modified time read
    back from WordPress, when the save moved it), "moved"}."""
    at = None
    if moved:
        try:
            st = _state(wp, "posts", pid) or {}
            at = str(st["modified_gmt"]) if prune._utc(st.get("modified_gmt")) else None
        except Exception:
            at = None
    return {"day": str(day), "at": at, "moved": moved}


def clean_keeper(raw: str, rec: dict) -> tuple[str | None, str]:
    """The keeper without this merge: its marked elements out (by their merge id, whatever was edited inside them), its
    links to the weak post back where their context is found. (None, why) when that cannot be done safely: marks of
    this merge left after the cut, or a moved heading still on the page without its mark."""
    mid = rec.get("merge_id") or ""
    if not mid:
        return None, "no merge id on record: the moved sections are taken out by hand"
    new, n = strip_merge(raw, mid)
    if f"{MARK_ID}{mid}" in new:
        return None, "the keeper changed since the merge: elements of this merge are left after the cut"
    if not n and rec.get("moved"):
        page = _plain(_text(new))
        still = [x["heading"] for x in rec["moved"] if _plain(x["heading"]) in page]
        if still and "keeper_saved" in (rec.get("steps") or []):
            return None, f"the keeper changed since the merge: {still[0]!r} is there without this merge's mark"
    new, missed = relink(new, rec.get("unlinked") or [])
    return new, (f"{missed} link(s) to the weak post not put back (their text changed)" if missed else "")


@_lock_undo   # v21 review: undoing the engine's own merge restores its own change (journal and lock restore rules)
def _undo(wp, red: Redirects, rec: dict, day: date | None = None) -> dict:
    """Take this merge out of the keeper first (only what carries its merge id), then publish the weak post again with
    its slug, then take the redirect out. The keeper goes first so the moved words are never on two live pages; when
    the keeper cannot be cleaned, nothing else is touched (the old address keeps its 301 to the keeper that holds the
    words). The redirect goes last: the old address is never left answering 404 (the helper serves it only while the
    post is unpublished). Returns {"ok", "keeper", "weak", "redirect", "note"} (each "restored", "nothing to do" or why
    not). Saves keep the keeper's modified date where the helper offers it (taking the merge out adds nothing).
    WordPress fires its publish hooks when the post is published again (docs/engine-contracts.md C16)."""
    day = day or date.today()
    out = {"keeper": "", "weak": "", "redirect": "", "note": ""}
    k, w, before = rec.get("keeper") or {}, rec.get("weak") or {}, rec.get("weak_before") or {}
    # 1. the keeper: this merge's elements out, its links back
    steps = set(rec.get("steps") or [])
    if not ({"keeper_saved", "keeper_save_raised", "keeper_save_sent"} & steps):
        out["keeper"] = "nothing to do"
    else:
        try:
            post = wp.get("posts", k["post_id"])
            raw = (post or {}).get("raw")
            if raw is None:
                out["keeper"] = "the keeper could not be read"
            elif rec.get("keeper_restore") == "whole backup":
                backup = _backup_content(rec)
                if backup is None:
                    out["keeper"] = "the backup could not be read"
                elif raw == backup:
                    out["keeper"] = "nothing to do"
                elif _sha(raw) != rec.get("keeper_saved_sha"):
                    out["keeper"] = "the keeper changed since the merge: the whole backup is not put back over it"
                else:
                    saved = wp.save("posts", k["post_id"], backup, keep_modified=True)
                    rec.setdefault("keeper_saves", []).append(_save_entry(wp, k["post_id"], day, False))
                    out["keeper"] = "restored" if saved == backup else "the backup save did not read back equal"
            else:
                new, why = clean_keeper(raw, rec)
                if new is None:
                    out["keeper"] = why
                else:
                    out["note"] = why
                    if new == raw:
                        out["keeper"] = "nothing to do"    # the save that raised (or was cut off) never landed
                    else:
                        saved = wp.save("posts", k["post_id"], new, keep_modified=True)
                        rec.setdefault("keeper_saves", []).append(_save_entry(wp, k["post_id"], day, False))
                        out["keeper"] = "restored" if f"{MARK_ID}{rec['merge_id']}" not in saved else \
                            "the save did not take the sections out"
        except Exception as exc:
            out["keeper"] = f"{type(exc).__name__}"
    keeper_ok = out["keeper"] in ("restored", "nothing to do")
    # 2. the weak post published again with its slug, read back (only once the keeper no longer holds its words)
    try:
        st = wp.post_state("posts", w["post_id"])
        if st is None:
            out["weak"] = f"post {w['post_id']} not found"
        elif rec.get("result") == "owner_restored" and st.get("status") == "publish":
            out["weak"] = "nothing to do"         # the owner published it again: never touched
        elif st.get("status") == before.get("status") and st.get("slug") == before.get("slug"):
            out["weak"] = "nothing to do"
        elif not keeper_ok:
            out["weak"] = "kept as a draft: the keeper still holds its words"
        else:
            got = wp.set_status("posts", w["post_id"], before.get("status") or "publish", slug=before.get("slug"),
                                url=before.get("link") or w.get("url"))     # the post's own address, never home/?p=
            back = wp.post_state("posts", w["post_id"]) or {}
            off = [x for x in ("status", "slug", "link") if before.get(x) and back.get(x) != before.get(x)]
            out["weak"] = "restored" if got == before.get("status") and not off else \
                f"reads back {', '.join(f'{x} {back.get(x)!r}' for x in off) or got}"
    except Exception as exc:
        out["weak"] = f"{type(exc).__name__}"
    weak_ok = out["weak"] in ("restored", "nothing to do")
    # 3. the redirect, only once the post answers at its address again (else the address would 404)
    r = rec.get("redirect") or {}
    if not r.get("path"):
        out["redirect"] = "nothing to do"
    else:
        listing = red.listing()
        if listing is not None and r.get("key", redirect_key(r["path"])) not in listing:
            out["redirect"] = "nothing to do"
        elif not weak_ok:
            out["redirect"] = "kept: the weak post is not published again, the old address keeps its 301"
        else:
            why = red.remove(r["path"])
            out["redirect"] = "restored" if not why else why
    out["ok"] = all(v in ("restored", "nothing to do") for v in (out["keeper"], out["weak"], out["redirect"]))
    return out


def _backup_content(rec: dict) -> str | None:
    b = store.read_json(store.path(*str(rec.get("keeper_backup") or "").split("/")), None) if rec.get("keeper_backup") else None
    return b.get("content") if isinstance(b, dict) and isinstance(b.get("content"), str) else None


def _restore_action(ctx: Ctx, site: Site, rec: dict) -> None:
    u = rec.get("undo") or {}
    store.add_action(site.domain, f"finish undoing the merge of {path_of(rec['url'])} into {path_of(rec['keeper']['url'])}: "
                     f"weak post {u.get('weak')}; redirect {u.get('redirect')}; keeper {u.get('keeper')}",
                     f"fix:{KIND}", ctx.owner, link=rec["url"],
                     evidence=f"backups {rec.get('keeper_backup')}, {rec.get('weak_backup')}; data/consolidate/{site.domain}.json",
                     when=ctx.day, key=f"consolidate-restore-{site.domain}-{(rec.get('weak') or {}).get('post_id')}")


def verify(wp, red: Redirects, rec: dict) -> bool | None:
    """Is a merge fully in place: the keeper holds the moved sections, the redirect is in the map, the weak post is a
    draft, and both live checks pass? None when it cannot be read."""
    try:
        w = wp.post_state("posts", rec["weak"]["post_id"])
        k = wp.get("posts", rec["keeper"]["post_id"])
    except Exception:
        return None
    listing = red.listing()
    if w is None or listing is None:
        return None
    marked = f"{MARK_ID}{rec.get('merge_id')}" in (k or {}).get("raw", "")
    if w.get("status") != "draft" or (rec.get("redirect") or {}).get("key") not in listing or not k \
            or (bool(rec.get("moved")) and not marked):
        return False
    ok, _ = _twice(old_live, rec["url"], rec["keeper"]["url"])
    if not ok:
        return ok
    ok, _ = _twice(keeper_live, rec["keeper"]["url"], [x["heading"] for x in rec.get("moved") or []])
    return ok


def reconcile(ctx: Ctx, site: Site, wp, red: Redirects | None, apply: bool = True) -> dict:
    """Settle the merges a stopped run left "saving": in place and live -> merged; anything else is undone
    (reverted / restore_failed). Unreadable ones stay "saving" and stop new merges this run."""
    out = {"settled": 0, "open": 0}
    for rec in [r for r in records(site.domain) if r.get("result") == "saving"]:
        if red is None or not apply or not (rec.get("weak") or {}).get("post_id"):
            out["open"] += 1
            continue
        ok = verify(wp, red, rec)
        if ok is None:
            out["open"] += 1
            continue
        rec = {**rec, "settled": str(ctx.day)}
        if ok:
            rec.update(result="merged", detail="settled after a stopped run: in place and live")
        else:
            rec["undo"] = _undo(wp, red, rec, ctx.day)
            rec["result"] = "reverted" if rec["undo"]["ok"] else "restore_failed"
            rec["detail"] = "after a stopped run the merge was not fully in place: undone"
            if rec["result"] == "restore_failed":
                _restore_action(ctx, site, rec)
        _save_record(site.domain, rec)
        out["settled"] += 1
    return out


def forget_old(site: Site, urls: list[str]) -> None:
    """The corpus cache's remembered answers for these addresses go, so the fixer's next link pass resolves them again
    (a 301 to the keeper now) and internal_redirect points the links in running text at the keeper."""
    from .. import corpus
    doc = corpus.load(site.domain)
    if not doc or not isinstance(doc.get("checked"), dict):
        return
    keys = {exact_key(u) for u in urls}
    if keys & set(doc["checked"]):
        doc["checked"] = {k: v for k, v in doc["checked"].items() if k not in keys}
        try:
            corpus.save(site.domain, doc)
        except OSError:
            pass


def watch(ctx: Ctx, site: Site, wp) -> int:
    """Merges whose weak post someone published again by hand: recorded `owner_restored`, never touched again by the
    engine (no new merge of that post, no automatic undo). The keeper still holds the moved sections, so the owner is
    told; `aeo unmerge` takes them out. Returns how many were found."""
    n = 0
    for rec in [r for r in records(site.domain) if r.get("result") == "merged"]:
        try:
            st = wp.post_state("posts", rec["weak"]["post_id"])
        except Exception:
            continue
        if not st or st.get("status") != "publish":
            continue
        moved = len(rec.get("moved") or [])
        rec = {**rec, "result": "owner_restored", "owner_restored": str(ctx.day),
               "detail": f"the weak post is published again, not by the engine: left as it is; the keeper still holds "
                         f"{moved} moved section(s)"}
        _save_record(site.domain, rec)
        store.add_action(site.domain, f"{path_of(rec['url'])} is published again after its merge into "
                         f"{path_of(rec['keeper']['url'])}" + (f": the keeper still holds its {moved} moved section(s); "
                         f"`python -m aeo unmerge {rec['url']} --site {site.domain}` takes them out" if moved else ""),
                         f"fix:{KIND}", ctx.owner, link=rec["url"], evidence=f"data/consolidate/{site.domain}.json",
                         when=ctx.day, key=f"consolidate-owner-{site.domain}-{rec['weak'].get('post_id')}")
        n += 1
    return n


def run(ctx: Ctx, site: Site, apply: bool = False) -> dict:
    day = ctx.day
    enabled = KIND in ctx.cfg.fixes_for(site)
    if not site.wordpress:
        return {"planned": 0, "reason": "not WordPress"}
    from ..wp import WordPress, auth_for
    wp, red, why_red = None, None, ""
    settle = {"settled": 0, "open": 0}
    if apply and any(r.get("result") == "saving" for r in records(site.domain)):
        if auth_for(site.domain):
            wp = WordPress(site.domain)
            red, why_red = redirect_tool(wp)
            settle = reconcile(ctx, site, wp, red, apply=site.domain not in control.settings()["paused"])
        else:
            settle["open"] = sum(1 for r in records(site.domain) if r.get("result") == "saving")
    restored = 0
    if apply and any(r.get("result") == "merged" for r in records(site.domain)) and auth_for(site.domain):
        wp = wp or WordPress(site.domain)
        restored = watch(ctx, site, wp)
    p = plan(site, day)
    from .. import allocation
    # a report-only site (consolidate off) merges nothing, so its revisions are not read (gearuptofit's 3 posts took
    # 26 s of the 2026-12-09 morning); v26 (C37.C): nor on a day no write slot is free for a merge (fail closed)
    review_wait = (allocation.gate(site.domain, KIND, day)
                   if enabled and p.get("edit_review") and auth_for(site.domain) else "")
    if review_wait:
        p["revision_review_wait"] = review_wait
    elif enabled and p.get("edit_review") and auth_for(site.domain) and site.domain not in control.settings()["paused"]:
        # read-only: the revisions of the posts the owner-edit rule leaves; a cleared one is planned again
        wp = wp or WordPress(site.domain)
        rv_out = prune.review_posts(site, wp, p["edit_review"], day, log=ctx.log)
        if rv_out["cleared"]:
            p = plan(site, day)
        p["revision_review"] = rv_out
    merges = p["merges"]
    out = {"share": p["share"], "clusters": len(p["clusters"]), "planned": len(merges), "applied": 0,
           "blockers": p["blockers"], "skipped": p["skipped"]}
    if (p.get("triage_twins") or {}).get("proposed"):
        out["triage_twins"] = p["triage_twins"]
    if settle["settled"] or settle["open"]:
        out["settled"], out["unsettled"] = settle["settled"], settle["open"]
    if restored:
        out["owner_restored"] = restored
    if p.get("revision_review"):
        out["revision_review"] = p["revision_review"]
    if p.get("revision_review_wait"):
        out["revision_review_wait"] = p["revision_review_wait"]
    recs = records(site.domain)
    done = {norm_url(r["url"]) for r in recs if r.get("result") in HOLDS_SECTIONS + ("unmerged",)}
    recent = {norm_url(r["url"]) for r in recs if r.get("result") in WRITTEN
              and str(r.get("date", "")) >= str(day - timedelta(days=RETRY_DAYS))}
    undone = Counter(norm_url(r["url"]) for r in recs if r.get("result") in ("reverted", "restore_failed"))
    for m in merges:
        if undone[norm_url(m["weak"])] >= MAX_REVERTS and norm_url(m["weak"]) not in done | recent:
            store.add_action(site.domain, f"merging {path_of(m['weak'])} into {path_of(m['keeper'])} was undone "
                             f"{undone[norm_url(m['weak'])]} times by its live checks: the engine stops trying; merge it by "
                             "hand or leave it", f"fix:{KIND}", ctx.owner, link=m["weak"],
                             evidence=f"data/consolidate/{site.domain}.json", when=day,
                             key=f"consolidate-gaveup-{site.domain}-{m.get('weak_id')}")
    merges = [m for m in merges if norm_url(m["weak"]) not in done | recent and undone[norm_url(m["weak"])] < MAX_REVERTS]
    store.write_json(store.data("consolidate", "plans", f"{site.domain}.json"), {"date": str(day), **p})
    if not merges:
        return out
    reason = ""
    if p["blockers"]:
        reason = "blocked: " + "; ".join(p["blockers"])[:300]
    elif settle["open"]:
        reason = f"{settle['open']} merge(s) of a stopped run not settled yet: no new merges"
    elif not enabled:
        reason = f"{KIND} is not switched on for this site (report only)"
    elif not apply:
        reason = "dry run"
    elif not auth_for(site.domain):
        reason = f"no WP_AUTH_{re.sub(r'[^A-Za-z0-9]', '_', site.domain).upper()} secret"
    elif site.domain in control.settings()["paused"]:
        reason = "site paused"
    else:
        from . import updates
        held, hwhy = updates.evaluation_hold(day, site.domain)
        if held:
            reason = f"Google update hold: {hwhy}"
    if reason:
        out["reason"] = reason
        return out
    left = CAP_PER_DAY - written_today(site.domain, day)
    if left <= 0:
        out["reason"] = f"daily cap of {CAP_PER_DAY} reached"
        return out
    wp = wp or WordPress(site.domain)
    if red is None:
        red, why_red = redirect_tool(wp)
    if red is None:
        out["reason"] = why_red
        ctx.log(f"[{site.domain}] consolidate: {len(merges)} merges qualify; {why_red}")
        return out
    check = prune.validate(action_plan(site, day, merges))
    if check.get("status") == "blocked":
        out["reason"] = "blocked by the action-plan safety check: " + "; ".join(check.get("errors", []))[:300]
        return out
    results, used = [], set()
    for m in merges[:MAX_TRIES]:
        if left <= 0 or site.domain in control.settings()["paused"]:
            break
        k = norm_url(m["keeper"])
        if k in used:          # one merge per keeper per run: its live check covers one change
            continue
        try:
            rec = merge_one(ctx, site, wp, red, m)
        except Exception as exc:   # one merge failing never stops the rest; a write that may have landed counts
            rec = {"url": m["weak"], "result": "failed", "detail": f"{type(exc).__name__}: {str(exc)[:160]}"}
            ctx.log(f"[{site.domain}] consolidate {m['weak']}: {rec['detail']}")
        results.append(rec)
        if rec.get("result") in WRITTEN or rec.get("result") == "failed":
            left -= 1
            used.add(k)
            from .. import allocation
            if rec.get("slots"):          # only a merge that got past its asks sent anything
                allocation.spend(site.domain, KIND, ctx.day, need=rec["slots"], url=m.get("keeper") or "")
    merged = [r for r in results if r.get("result") == "merged"]
    if merged:
        forget_old(site, [r["url"] for r in merged])
        from .. import coord
        co = coord.active()
        if co is not None:
            try:
                co.record(site.domain, "edit", [{"url": r["keeper"]["url"], "post_id": r["keeper"].get("post_id"), "detail": KIND}
                                                for r in merged], day)
            except Exception as exc:   # coordination never stops a run
                ctx.log(f"[{site.domain}] consolidate: coordination record failed ({type(exc).__name__})")
    out["applied"] = len(merged)
    out["reverted"] = sum(1 for r in results if r.get("result") in ("reverted", "restore_failed"))
    out["results"] = [{k: r.get(k) for k in ("url", "result", "detail")} for r in results]
    lines = ["*Do next*", f"1. owner: glance at the {len(merged)} merges in data/consolidate/{site.domain}.json; "
             f"`python -m aeo unmerge <old url> --site {site.domain}` undoes one" if merged else "1. nothing to do",
             f"*Merge — {store.fmt_short(day)}* · index share {p['share']:.0%} · {len(p['clusters'])} clusters, "
             f"{len(merged)} merged, {out['reverted']} undone, {len(p['merges'])} qualified"]
    lines += [f"{r['result']}: {path_of(r['url'])}" + (f" → {path_of(r['keeper']['url'])}" if isinstance(r.get("keeper"), dict) else "")
              for r in results[:8]]
    publish(ctx, KIND, site, lines)
    store.log_run(KIND, site.domain, f"{len(merged)} merged, {out['reverted']} undone of {len(merges)}", day)
    return out


@_lock_undo   # v20 review: an owner undo goes ahead without a reachable lock store (never over another engine's lock)
def unmerge(ctx: Ctx, site: Site, url: str, apply: bool = True) -> dict:
    """Undo one merge (owner-dispatched: `aeo unmerge <old url> --site D`): the weak post published again with its
    slug, the redirect removed, the moved sections taken out of the keeper."""
    from ..wp import WordPress
    rec = next((r for r in reversed(records(site.domain)) if norm_url(r.get("url", "")) == norm_url(url)
                and r.get("result") in HOLDS_SECTIONS), None)
    if rec is None:
        return {"url": url, "result": "absent", "detail": "no merge by the engine on record for this address"}
    if not apply:
        return {"url": url, "result": "planned", "keeper": rec["keeper"]["url"], "inserted_words": rec.get("words_added")}
    wp = WordPress(site.domain)
    red, why = redirect_tool(wp)
    if red is None:
        return {"url": url, "result": "refused", "detail": why}
    undo = _undo(wp, red, rec, ctx.day)
    rec = {**rec, "undo": undo, "unmerged": str(ctx.day),
           "result": "unmerged" if undo["ok"] else "unmerge_partial"}
    _save_record(site.domain, rec)
    if not undo["ok"]:
        _restore_action(ctx, site, rec)
    return {"url": url, "result": rec["result"], "detail": undo}
