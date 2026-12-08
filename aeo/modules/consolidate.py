"""Merge executor (auto_fix kind `consolidate`): on sites Google keeps mostly out of its index, fold thin and
overlapping posts into the strongest post on the same topic, then send their old addresses to it with a 301.

Owner decision 2026-12-08: "merge, not just noindex, on the suppressed sites: fold thin and overlapping posts into the
strongest one on the topic, then redirect the old addresses; reversible like pruning." Google's helpful-content
guidance asks owners to improve, merge or remove content that does not help people (docs/google-2026.md, "Pruning").

Clusters (plan): only on sites whose Google index share (data/indexation/<domain>.json `rate`) is under 50%, from the
fixer's WordPress corpus cache (aeo/corpus.py: titles, H2/H3 texts and prose of every published post). Two posts are on
the same topic when the TF-IDF cosine of their text (title x3, headings x2, prose) is at least SIM_MIN and their titles
share TITLE_MIN of their words (weighted by rarity among the site's titles), or TITLE_QUERY_MIN when their Search
Console / Bing queries overlap by QUERY_MIN. Text similarity alone never makes a cluster: posts built on one template
share most of their prose (measured 2026-12-08: running shoes and smartwatches at cosine 0.71). Posts are taken strongest first; each one gathers the posts directly similar to it that no stronger post took
(at most CLUSTER_MAX - 1), so every weak page is on its keeper's topic (no chains). Strength, in this order: Google +
Bing clicks over the stored history, GA4 visits (90 days) + AI referrals, indexed (triage / URL Inspection), Google
impressions, internal inlinks, words.

A weak page is merged only when every one of these holds (`select`):
  - a WordPress post (not a page), not the homepage, not a trust or utility page (prune.TRUST, prune.UTILITY_TYPES),
    not noindex (triage) and not noindexed by prune, not in the homepage's navigation, header, footer or sidebar, no
    open refresh or pending owner decision, not the keeper of an earlier merge;
  - published more than 180 days ago and not edited by the owner in 90 days (prune's engine-save explanation, re-read
    from WordPress with its revisions before the write); the keeper must not be edited by the owner in 90 days either
    (this module's own merges explain a keeper's dates);
  - traffic: none (prune's rule: 0 Google clicks and under 20 impressions over the stored history, 0 Bing clicks,
    0 GA4 visits, 0 AI referrals), or small (at most SMALL Google clicks, Bing clicks and GA4 visits, at most
    SMALL_IMPRESSIONS impressions, 0 AI referrals) when the keeper has at least KEEPER_RATIO times its clicks and GA4
    visits and at least QUERY_SMALL of the weak page's queries also bring up the keeper;
  - a product review (a title with "review", or a roundup on a money or health (YMYL) topic) only when the keeper
    covers the same product (its title holds YMYL_SAME of the review's own title words): two reviews of
    different products are never one topic, however alike their text (measured: Amazfit Balance 2 / Suunto Race 2);
  - two titles naming different model or item numbers ("Race 2" / "Path 6") are never one topic;
  - affiliate links are never moved: a weak page with affiliate links is merged only into a keeper that has its own.
Data that is missing blocks the site's writes (prune.load_evidence; nothing is assumed 0).

Content (`prepare`): sections of the weak page (a top-level H2 and what follows it) whose heading no keeper heading
covers (HEAD_COVERED) and whose text the keeper does not already hold (BODY_COVERED) are copied before the keeper's
closing run of sections (conclusion, FAQ, sources...), or before its last H2. Only paragraphs, lists and H3/H4 headings
are copied, rebuilt from their text with plain inline markup (links, bold, italics); never images, tables, embeds,
shortcodes, product or callout boxes, plugin blocks, disclosures or affiliate links (an element holding one is left
out). A sentence that aeo/quality.py flags as an unverifiable first-person money or result claim is dropped (the
element, when it carries markup). Author bios, methodology, top picks and numbered list items ("2. Oatmeal") stay.
At most MAX_SECTIONS sections and WORDS_CAP words per merge; nothing worth moving makes the merge a redirect.
The words already lived on the owner's site, so this is no new fact (owner decision); nothing is rewritten.

Writes (`merge_one`), only with the switch, a WP_AUTH secret, the site not paused, no Google update evaluation hold,
the helper version 4 with `redirects`, the portfolio-growth validator passing a redirect plan, no sibling save of
either post in 3 days, no own save in 3 days, at most CAP_PER_DAY merges per site per day: both posts read fresh;
JSON backups of both (the keeper's content, the weak post's status and slug); the keeper saved with the sections (a
real edit: its date moves) and re-checked live (200, self-canonical, no noindex, every moved heading on the page);
the redirect added (old path -> keeper id; the helper serves it only while the old path answers 404); the weak post
set to draft (never trash, never delete); the old address re-checked live (301 to the keeper) and the keeper again
(200). Any failure undoes everything in reverse order (weak post published again with its slug, redirect removed,
moved sections taken out of the keeper); an undo that fails raises an owner action. The record is written as
"saving" before the first write; a run stopped there is settled by the next run before anything new.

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

from .. import control, store
from ..config import Site, exact_key, norm_url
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
MARK = "aeo-merged"           # class on every element the engine moved (unmerge takes them out again)
WRITTEN = ("merged", "reverted", "restore_failed", "saving", "interrupted")
COUNTED = WRITTEN + ("unmerged", "unmerge_partial")
ACTIVE = ("merged", "saving", "restore_failed", "unmerge_partial")   # the weak post may be drafted / redirected
RECHECK_WAITS = (2, 10)
BACKLINKS = prune.BACKLINKS

REVIEW = re.compile(r"\b(reviews?|best|vs\.?|versus|top\s+\d+|compared|comparisons?|alternatives?|buying guide|buyer'?s guide)\b", re.I)
YMYL = re.compile(r"\b(health|healthy|medical|medicines?|supplements?|vitamins?|diets?|weight loss|symptoms?|treatments?|"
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
    return (e["google_clicks"] + e["bing_clicks"], e["ga4_visits_90d"] + e["ai_referrals"], 1 if p.get("indexed") else 0,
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
        k = r.get("keeper") or {}
        for at in r.get("keeper_saves") or []:
            t, d = prune._utc(at), prune._day(at)
            if d is None:
                continue
            s = prune.Save(t.date() if t else d, "this engine", KIND, t)
            if k.get("url"):
                out[norm_url(k["url"])].add(s)
            if k.get("post_id"):
                out[f"post:{k['post_id']}"].add(s)
    return out


def all_saves(domain: str) -> tuple[dict, list[str]]:
    saves, notes = prune.engine_saves(domain)
    merged: dict[str, set] = defaultdict(set)
    for src in (saves, own_saves(domain)):
        for k, v in src.items():
            merged[k] |= set(v)
    return merged, notes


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


def similar_pairs(posts: dict[str, dict], queries: dict[str, set]) -> dict[tuple[str, str], dict]:
    """(a, b) -> {"cosine", "title", "queries"} for every pair of posts on one topic (see the module docstring)."""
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
    titles = {k: _stems(posts[k].get("title") or "") for k in keys}
    df = Counter(s for t in titles.values() for s in t)
    size = max(len(keys), TITLE_SITE_MIN)      # a small site's few titles all share its topic words: not rare-weighted to 0
    weight = {s: math.log(1 + size / n) for s, n in df.items()}
    out = {}
    for a in keys:
        cands = set().union(*(index[s] for s in top[a])) if top[a] else set()
        for b in sorted(c for c in cands if c > a):
            cos = TfIdf.cosine(tf.vectors[a], tf.vectors[b])
            if not same_subject(posts[a], posts[b]):
                continue
            if cos < SIM_MIN:
                continue
            t = title_overlap(titles[a], titles[b], weight)
            qa, qb = queries.get(a) or set(), queries.get(b) or set()
            q = _overlap(qa, qb) if qa and qb else None
            if q is not None and q == 0 and min(len(qa), len(qb)) >= QUERY_VETO:
                continue          # both pages are found, never for the same query: two topics
            if t >= TITLE_MIN or (q is not None and q >= QUERY_MIN and t >= TITLE_QUERY_MIN):
                out[(a, b)] = {"cosine": round(cos, 3), "title": round(t, 2), "queries": None if q is None else round(q, 2)}
    return out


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


def pair_of(pairs: dict, a: str, b: str) -> dict:
    return pairs.get((a, b)) or pairs.get((b, a)) or {}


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


def identifiers(title: str) -> set[str]:
    """Model or item numbers in a title: a number right after a word ("Race 2", "Path 6", "Series 9"), not a year, not
    a list count ("Top 10", "50 Prompts")."""
    out = set()
    for m in re.finditer(r"\b([A-Za-z][A-Za-z'’-]*)\s+(\d{1,4}[A-Za-z]?)\b", title or ""):
        if re.fullmatch(r"(?:19|20)\d\d", m.group(2)):
            continue
        if m.group(1).lower() not in ("top", "best", "of", "for", "in", "and", "with", "over", "under", "than", "the",
                                      "to", "at", "by", "from", "only", "just", "all", "every", "these", "our", "my"):
            out.add(m.group(2).lower())
    return out


def same_subject(a: dict, b: dict) -> bool:
    """False when two posts cannot be one topic whatever their text: different model or item numbers, or a product
    review whose product the other post's title does not name."""
    ta, tb = a.get("title") or "", b.get("title") or ""
    if different_items(ta, tb):
        return False
    if product_review(ta) or product_review(tb):
        best = max(same_product(ta, tb, b.get("heads")) if product_review(ta) else 0.0,
                   same_product(tb, ta, a.get("heads")) if product_review(tb) else 0.0)
        return best >= YMYL_SAME
    return True


def different_items(a: str, b: str) -> bool:
    ia, ib = identifiers(a), identifiers(b)
    return bool(ia and ib and not ia & ib)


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
    out["blockers"] = list(blockers)
    tri, blocked, indexed = prune.triage_rows(site.domain), prune.blocked_urls(site.domain), _indexed(site.domain)
    queries = page_queries(site.domain)
    saves, notes = all_saves(site.domain)
    out["engine_edits"] = {"not_read": notes}
    links_in = Counter()
    for e in posts.values():
        for t in {norm_url(l["href"]) for l in e.get("links") or [] if l.get("href")}:
            if t != norm_url(e["link"]):
                links_in[t] += 1
    audit_in = prune.inlinks({k: {"links": _list(r.get("links"))} for k, r in audit.items()})
    pruned = {norm_url(r["url"]) for r in prune.records(site.domain) if r.get("result") in ("noindexed", "already", "saving", "revert_failed")}
    recs = records(site.domain)
    keepers_of = {norm_url((r.get("keeper") or {}).get("url") or "") for r in recs if r.get("result") in ACTIVE}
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
    pairs = similar_pairs({k: posts[k] for k in pages}, queries)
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
        kwhy = keeper_problem(kp, day, saves, blocked, pruned)
        cl = {"keeper": kp["url"], "keeper_evidence": _ev_out(kp), "keeper_ok": not kwhy, "keeper_why": kwhy, "weak": []}
        for wk in g["weak"]:
            wp_ = pages[wk]
            sim = pair_of(pairs, g["keeper"], wk)
            qa, qk = queries.get(wk) or set(), queries.get(g["keeper"]) or set()
            qshare = (len(qa & qk) / len(qa)) if qa else None
            w_why = weak_problem(wp_, kp, day, saves, blocked, pruned, keepers_of, nav, qshare)
            rule = ""
            if not w_why:
                rule, w_why = traffic_rule(wp_["evidence"], kp["evidence"], qshare)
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
                                      "weak_id": wp_["post_id"], "rule": rule, "similarity": sim,
                                      "query_share": item["query_share"],
                                      "evidence": {"keeper": cl["keeper_evidence"], "weak": item["evidence"]}})
        out["clusters"].append(cl)
    out["skipped"] = dict(why)
    out["pairs"] = len(pairs)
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
            "backlinks": BACKLINKS}


def _owner_edited(p: dict, day: date, saves: dict) -> str:
    t = prune._utc(p.get("modified_gmt"))
    if t is None or (day - t.date()).days > EDIT_DAYS:
        return ""
    if prune.explained_by(prune.page_saves(saves, p["url"], p.get("post_id")), t=t) is None:
        return f"edited {t.date()} and no engine save explains it"
    return ""


def _noindex(p: dict) -> bool:
    return str((p.get("triage") or {}).get("noindex", "")).lower() in ("yes", "true", "1")


def keeper_problem(p: dict, day: date, saves: dict, blocked: set, pruned: set) -> str:
    a = p.get("audit") or {}
    k = norm_url(p["url"])
    if a and _num(a.get("status")) not in (None, 200):
        return f"answers HTTP {a.get('status')}"
    if a.get("final_url") and norm_url(a["final_url"]) != k:
        return "redirects elsewhere"
    if _noindex(p) or k in pruned:
        return "noindex"
    if k in blocked:
        return "open refresh or decision"
    if why := _owner_edited(p, day, saves):
        return f"owner edit: {why}"
    return ""


def weak_problem(p: dict, kp: dict, day: date, saves: dict, blocked: set, pruned: set, keepers_of: set,
                 nav: set | None, qshare) -> str:
    a = p.get("audit") or {}
    k = norm_url(p["url"])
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
    if why := _owner_edited(p, day, saves):
        return f"owner edit: {why}"
    if k in blocked:
        return "open refresh or decision"
    if nav is None:
        return "navigation not read"
    if k in nav:
        return "in the navigation"
    if product_review(p["title"]) and same_product(p["title"], kp["title"], kp.get("heads")) < YMYL_SAME:
        return ("YMYL product review" if ymyl_review(p["title"]) else "product review") + " the keeper does not cover"
    if different_items(p["title"], kp["title"]):
        return "the titles name different models or items"
    if (p.get("affiliate_links") or 0) > 0 and kp.get("affiliate_links") == 0:
        return "affiliate links would be lost (the keeper has none)"
    return ""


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


def render(heading: str, elements: list[tuple[str, str]], gutenberg: bool) -> str:
    """The moved section as the keeper's editor stores it, every element marked with class MARK."""
    h = html.escape(heading, quote=False)
    if not gutenberg:
        parts = [f'<h2 class="{MARK}">{h}</h2>']
        for tag, inner in elements:
            parts.append(f'<{tag} class="{MARK}">{inner}</{tag}>')
        return "\n\n".join(parts)
    parts = [f'<!-- wp:heading {{"className":"{MARK}"}} -->\n<h2 class="wp-block-heading {MARK}">{h}</h2>\n<!-- /wp:heading -->']
    for tag, inner in elements:
        if tag == "p":
            parts.append(f'<!-- wp:paragraph {{"className":"{MARK}"}} -->\n<p class="{MARK}">{inner}</p>\n<!-- /wp:paragraph -->')
        elif tag == "h3":
            parts.append(f'<!-- wp:heading {{"level":3,"className":"{MARK}"}} -->\n<h3 class="wp-block-heading {MARK}">{inner}</h3>\n'
                         f'<!-- /wp:heading -->')
        else:
            items = re.findall(r"<li>(.*?)</li>", inner, re.S)
            lis = "".join(f"<!-- wp:list-item -->\n<li>{i}</li>\n<!-- /wp:list-item -->" for i in items)
            attrs = '{"ordered":true,"className":"%s"}' % MARK if tag == "ol" else '{"className":"%s"}' % MARK
            parts.append(f'<!-- wp:list {attrs} -->\n<{tag} class="wp-block-list {MARK}">{lis}</{tag}>\n<!-- /wp:list -->')
    return "\n\n".join(parts)


def prepare(keeper_raw: str, weak_raw: str, keeper_url: str, weak_url: str, unwrap=()) -> dict:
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
        blocks.append(render(head, elements, "<!-- wp:" in keeper_raw))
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

class Redirects:
    """The helper's redirect map (version 4, feature `redirects`): GET/POST/DELETE /wp-json/aeo/v1/redirects."""
    via = "helper"

    def __init__(self, wp):
        self.wp = wp
        self.url = f"{wp.root}/aeo/v1/redirects"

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

    def add(self, path: str, post_id: int) -> str:
        """"" when the map now holds path -> post_id, else why not."""
        try:
            r = self.wp.session.post(self.url, json={"path": path, "post_id": int(post_id)}, timeout=60)
        except Exception as exc:
            return f"{type(exc).__name__}"
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code != 200:
            return f"HTTP {r.status_code} {str((data or {}).get('code') or '')}".strip()
        if not isinstance(data, dict) or data.get("path") != redirect_key(path) or int(data.get("post_id") or 0) != int(post_id):
            return "the helper did not confirm the entry"
        return ""

    def remove(self, path: str) -> str:
        """"" when the map no longer holds the path (removed, or not there), else why not."""
        try:
            r = self.wp.session.delete(self.url, params={"path": path}, timeout=60)
        except Exception as exc:
            return f"{type(exc).__name__}"
        if r.status_code != 200:
            return f"HTTP {r.status_code}"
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
           "query_share": m.get("query_share"), "evidence": m["evidence"], "backlinks": BACKLINKS, "result": "skipped"}
    if norm_url(m["weak"]) == norm_url(m["keeper"]) or not path_of(m["weak"]).strip("/"):
        return {**rec, "detail": "the keeper itself or the homepage: never redirected"}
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
        if edited:
            return {**rec, "detail": f"{who}: {edited}"}
        if engine:
            rec.setdefault("edits_by_engines", {})[who] = engine
    weak_aff, keeper_aff = affiliate_count(wpost["raw"], m["weak"]), affiliate_count(kpost["raw"], m["keeper"])
    rec["affiliate_links"] = {"weak": weak_aff, "keeper": keeper_aff, "moved": 0}
    if weak_aff and not keeper_aff:
        return {**rec, "detail": f"the weak post has {weak_aff} affiliate link(s) and the keeper none: they would be lost"}
    if product_review(wpost["title"]):
        heads = [_text(x.group(2)) for x in ANY_HEAD.finditer(kpost["raw"])]
        if same_product(wpost["title"], kpost["title"], heads) < YMYL_SAME:
            return {**rec, "detail": "a product review the keeper does not cover"}
    if different_items(wpost["title"], kpost["title"]):
        return {**rec, "detail": "the titles name different models or items"}
    # both live before anything is written: the weak address serves the weak post, the keeper is fine
    pre, how = _twice(keeper_live, m["keeper"], [])
    if not pre:
        return {**rec, "result": "deferred" if pre is None else "skipped", "detail": f"keeper before the merge: {how}"}
    from ..wp import post_ids
    wl = _fetch(m["weak"])
    if wl.status != 200 or wpost["id"] not in {i for _, i in post_ids(wl.text)}:
        return {**rec, "result": "deferred", "detail": f"the weak address does not answer 200 naming post {wpost['id']} (HTTP {wl.status or wl.error})"}
    prep = prepare(kpost["raw"], wpost["raw"], m["keeper"], m["weak"], unwrap=m.get("cluster") or ())
    rec["moved"] = prep["moved"]
    rec["skipped_sections"] = prep["skipped"]
    rec["words_added"] = prep["words"]
    if prep.get("why"):
        rec["content_note"] = prep["why"]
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
    if prep["content"] is not None:
        rec["steps"].append("keeper_save_sent")
    _save_record(site.domain, rec)          # on file before the first write: a crash still counts and is settled
    try:
        fail = ""
        if prep["content"] is not None:
            try:
                saved = wp.save("posts", kpost["id"], prep["content"])
            except Exception as exc:
                saved, fail = None, f"keeper save failed: {type(exc).__name__}: {str(exc)[:120]}"
                rec["steps"].append("keeper_save_raised")
            if saved is not None:
                rec["steps"].append("keeper_saved")
                rec["keeper_saves"].append(_gmt_of(wp, kpost["id"]))
                if saved != prep["content"]:
                    # WordPress stored something else than what was sent: only the inserted part may differ
                    pre_, post_ = prep["content"][:prep["position"]], prep["content"][prep["position"] + len(prep["inserted"]):]
                    if saved.startswith(pre_) and saved.endswith(post_) and len(saved) > len(pre_) + len(post_):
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
                got = wp.set_status("posts", wpost["id"], "draft")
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
        undo = _undo(wp, red, rec)
        rec["undo"] = undo
        rec["result"] = "reverted" if undo["ok"] else "restore_failed"
    finally:
        if rec["result"] == "saving":
            rec["detail"] = "stopped between the writes and their checks: the next run settles it"
        _save_record(site.domain, rec)
    if rec["result"] == "restore_failed":
        _restore_action(ctx, site, rec)
    return rec


def _gmt_of(wp, pid: int) -> str:
    """The keeper's modified time (UTC) after a save, read back from WordPress; the day (UTC) when it cannot be read,
    which explains the save a day either side (prune.EXPLAIN_DAYS)."""
    from datetime import datetime, timezone
    try:
        st = _state(wp, "posts", pid) or {}
        if prune._utc(st.get("modified_gmt")):
            return str(st["modified_gmt"])
    except Exception:
        pass
    return str(datetime.now(timezone.utc).date())


def _undo(wp, red: Redirects, rec: dict) -> dict:
    """Put the weak post back, take the redirect out, take the moved sections out of the keeper. In that order: the
    old address is never left answering 404 (the helper's redirect serves only while the post is unpublished).
    Returns {"ok", "weak", "redirect", "keeper"} (each "restored", "nothing to do" or why it failed)."""
    out = {"weak": "", "redirect": "", "keeper": ""}
    w, before = rec.get("weak") or {}, rec.get("weak_before") or {}
    # 1. the weak post published again with its slug, read back
    try:
        st = wp.post_state("posts", w["post_id"])
        if st is None:
            out["weak"] = f"post {w['post_id']} not found"
        elif st.get("status") == before.get("status") and st.get("slug") == before.get("slug"):
            out["weak"] = "nothing to do"
        else:
            got = wp.set_status("posts", w["post_id"], before.get("status") or "publish", slug=before.get("slug"))
            back = wp.post_state("posts", w["post_id"]) or {}
            off = [k for k in ("status", "slug", "link") if before.get(k) and back.get(k) != before.get(k)]
            out["weak"] = "restored" if got == before.get("status") and not off else \
                f"reads back {', '.join(f'{k} {back.get(k)!r}' for k in off) or got}"
    except Exception as exc:
        out["weak"] = f"{type(exc).__name__}"
    weak_ok = out["weak"] in ("restored", "nothing to do")
    # 2. the redirect, only once the post answers at its address again (else the address would 404)
    r = rec.get("redirect") or {}
    if not weak_ok:
        out["redirect"] = "kept: the weak post is not published again, the old address keeps its 301"
    elif r.get("path"):
        listing = red.listing()
        if listing is not None and r.get("key", redirect_key(r["path"])) not in listing:
            out["redirect"] = "nothing to do"
        else:
            why = red.remove(r["path"])
            out["redirect"] = "restored" if not why else why
    else:
        out["redirect"] = "nothing to do"
    # 3. the moved sections out of the keeper (exactly what was inserted, found once)
    k, ins = rec.get("keeper") or {}, rec.get("inserted") or ""
    steps = rec.get("steps") or []
    if not ins or not ({"keeper_saved", "keeper_save_raised", "keeper_save_sent"} & set(steps)):
        out["keeper"] = "nothing to do"
    else:
        try:
            post = wp.get("posts", k["post_id"])
            raw = (post or {}).get("raw")
            backup = _backup_content(rec) if rec.get("keeper_restore") == "whole backup" else None
            if raw is None:
                out["keeper"] = "the keeper could not be read"
            elif backup is not None:
                # WordPress changed more than the inserted part on the merge's own save: the whole backup goes back
                saved = wp.save("posts", k["post_id"], backup)
                rec.setdefault("keeper_saves", []).append(_gmt_of(wp, k["post_id"]))
                out["keeper"] = "restored" if saved == backup else "the backup save did not read back equal"
            elif raw.count(ins) == 1:
                new = raw.replace(ins, "", 1)
                saved = wp.save("posts", k["post_id"], new)
                rec.setdefault("keeper_saves", []).append(_gmt_of(wp, k["post_id"]))
                out["keeper"] = "restored" if ins not in saved else "the save did not take the sections out"
            elif raw.count(ins) == 0 and "keeper_saved" not in steps and MARK not in raw:
                out["keeper"] = "nothing to do"     # the save that raised (or was cut off) never landed
            else:
                out["keeper"] = "the keeper changed since the merge: the moved sections are not found exactly once"
        except Exception as exc:
            out["keeper"] = f"{type(exc).__name__}"
    out["ok"] = all(v in ("restored", "nothing to do") for v in (out["weak"], out["redirect"], out["keeper"]))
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
    ins = rec.get("inserted") or ""
    if w.get("status") != "draft" or (rec.get("redirect") or {}).get("key") not in listing or not k \
            or (ins and k["raw"].count(ins) != 1):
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
            rec["undo"] = _undo(wp, red, rec)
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
    p = plan(site, day)
    merges = p["merges"]
    out = {"share": p["share"], "clusters": len(p["clusters"]), "planned": len(merges), "applied": 0,
           "blockers": p["blockers"], "skipped": p["skipped"]}
    if settle["settled"] or settle["open"]:
        out["settled"], out["unsettled"] = settle["settled"], settle["open"]
    recs = records(site.domain)
    done = {norm_url(r["url"]) for r in recs if r.get("result") in ACTIVE + ("unmerged",)}
    recent = {norm_url(r["url"]) for r in recs if r.get("result") in WRITTEN
              and str(r.get("date", "")) >= str(day - timedelta(days=RETRY_DAYS))}
    merges = [m for m in merges if norm_url(m["weak"]) not in done | recent]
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


def unmerge(ctx: Ctx, site: Site, url: str, apply: bool = True) -> dict:
    """Undo one merge (owner-dispatched: `aeo unmerge <old url> --site D`): the weak post published again with its
    slug, the redirect removed, the moved sections taken out of the keeper."""
    from ..wp import WordPress
    rec = next((r for r in reversed(records(site.domain)) if norm_url(r.get("url", "")) == norm_url(url)
                and r.get("result") in ACTIVE), None)
    if rec is None:
        return {"url": url, "result": "absent", "detail": "no merge by the engine on record for this address"}
    if not apply:
        return {"url": url, "result": "planned", "keeper": rec["keeper"]["url"], "inserted_words": rec.get("words_added")}
    wp = WordPress(site.domain)
    red, why = redirect_tool(wp)
    if red is None:
        return {"url": url, "result": "refused", "detail": why}
    undo = _undo(wp, red, rec)
    rec = {**rec, "undo": undo, "unmerged": str(ctx.day),
           "result": "unmerged" if undo["ok"] else "unmerge_partial"}
    _save_record(site.domain, rec)
    if not undo["ok"]:
        _restore_action(ctx, site, rec)
    return {"url": url, "result": rec["result"], "detail": undo}
