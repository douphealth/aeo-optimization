"""Demand (weekly, Thursday): what people search for on Google that no page of the site answers yet, as briefs.

From the stored Search Console page x query windows (the current 28 days, the prior window as search-console-seo
finds it (gsc.find_prior: the API's, else the archived one), then the other archived windows, newest first and never
overlapping, up to COVERAGE_DAYS; the brief states the days actually covered), branded queries left out as gsc.py
does (whole words), misspelt searches folded onto the site's spelling (spell_fold), queries are clustered into topics:
close variants (word order, plurals, typos, "why is my X Y" and "X Y") fall into one group, so a topic gets one page
or one section, never one page per variant (Google treats pages made per query variation as scaled content abuse,
docs/google-2026.md). Titles and H2s use the spelled form; the brief keeps what was searched.

A group is an opportunity when it has MIN_IMPRESSIONS+ impressions over the covered days, no page ranks top 10 for it,
and no page answers it: the pages Google shows rank beyond 20, or their title, H1 and H2s do not hold the query's
key words (IDF-weighted token overlap). A page whose title, H1, slug or H2s hold the topic covers it, and so does a post
whose text is close to it (TF-IDF over the audit's page text and, when the fixer has cached it, every post's prose:
aeo/corpus.py). Covered and striking-distance groups (11-20 on a page that covers them) are left to refresh and
search-console-seo.

When a page covers the topic in part (it ranks for the queries with some of their words, gets MAPPED_SHARE of their
impressions with any of their words, or shares half of them), the brief says "expand page X with section Y" (preferred:
Google asks for the page that already gets a question to answer it). Otherwise it is a new-page brief, at most one
raised to the owner per site per NEW_PAGE_EVERY_DAYS. A new-page topic asked before keeps its key when its head query
shifts (prior_topic). While a Google update holds evaluation (updates.evaluation_hold) briefs are written but nothing
new is asked and nothing drafted.

Each brief (data/demand/<domain>.json, reports/<day>/demand-<domain>.md): the query group with impressions, clicks
and position, the nearest existing page, a suggested title, H2s phrased from the real queries (an H2 the page already
has is left out), internal links to add from and to, and an explicit "First-hand input needed" list. The engine never
writes experience: the brief asks for it.

Owner actions: one per brief for the top MAX_BRIEFS (source "demand", executor owner, est. clicks from impressions at
position 10, low confidence), keyed by topic so a rerun finds the same row. A topic whose queries already sit in an open
search-console ask (opportunities' "questions" on the same page or "gap" for the same query) raises nothing new: the
brief names that action and its value is counted there once. An ask the owner closed is not raised again for
RECLOSE_DAYS, and a new-page topic close to one already asked (another wording, another month) is that page. Every
current finding is reported (`current_keys`, C6).

Drafts (auto_fix kind `demand_draft`, only with an AI provider, on WordPress sites with a WP_AUTH_<DOMAIN> secret and
only from the autopilot or `--apply`): at most one WordPress post per site per DRAFT_EVERY_DAYS, created with status
"draft" and checked to be a draft after the save, never published or scheduled by the engine; a new-page draft at most
once per NEW_PAGE_EVERY_DAYS. The draft carries [ADD YOUR EXPERIENCE: ...] placeholders; a model text or heading that
claims experience (first person) is refused, every sentence with a number becomes a [CHECK THIS NUMBER: ...]
placeholder, and every bracket outside those placeholders is an entity, so no shortcode runs. A save WordPress reports
as anything but a draft is set back and read again; if it still is not a draft, the post id is recorded (it counts
toward the week) and the owner gets an action and a DM at once.
A section draft for an existing page is its own draft post: the live post is never touched. The owner adds the
first-hand input, fact-checks and publishes by hand. Without a provider: briefs only.
"""
from __future__ import annotations

import functools
import html
import math
import re
from datetime import date, timedelta
from urllib.parse import urlsplit

from .. import corpus as wpcorpus
from .. import store
from ..config import Site, norm_url
from ..searchdata import _read_csv, folder, windows_archived
from . import Ctx, publish
from .indexation import is_utility
from .links import TfIdf, content_stems

KIND = "demand_draft"
MIN_IMPRESSIONS = 50          # over the covered days (up to COVERAGE_DAYS)
COVERAGE_DAYS = 90
TOP = 10                      # a page in the top 10 for the topic: nothing to add
FAR = 20                      # beyond this, Google does not see an answer on the site
COVERS = 0.8                  # share of the topic's key words in a title, H1 or H2: that page answers it
PARTIAL = 0.5                 # ...in a page's title, H1 or H2s: expand that page (or the ranking page with any of them)
COVER_COS = 0.45              # TF-IDF similarity of the topic to a post's text that counts as covering it...
MIN_TEXT_WORDS = 50           # ...when the page's text is long enough to say so (a bare title is not)
GROUP_JACCARD = 0.6           # a query joins a topic when it shares this much of the topic's head words
SUB_JACCARD = 0.75            # ...and gets its own H2 below this
MERGE_JACCARD = 0.34          # new-page topics this close are one page
MIN_PAGE_SHARE = 0.1          # a page counts for a topic's position with at least this share of its impressions
MAX_CANDIDATES = 200          # topics examined per site (most impressions first)
MAX_FETCH = 15                # pages read live for their H2s per site per run
MAX_BRIEFS = 3                # owner asks per site; the rest are listed as held
MAX_H2 = 6                     # H2s in a new-page outline
MAX_SECTIONS = 3               # new sections in an expand brief
NEW_PAGE_EVERY_DAYS = 30
RECLOSE_DAYS = 90              # an ask the owner closed is not raised again for this long
SAME_TOPIC = 0.33              # a new-page topic this close (unweighted) to one asked before is that page, not another
DRAFT_EVERY_DAYS = 7
CTR_AT_10 = 0.018             # opportunities.CTR[10]: est. clicks if the answer reached position 10
SOURCE = "demand"
MAPPED_SHARE = 0.8             # a topic with this share of its impressions on one page that holds any of its words: expand it
# first person, case-sensitive where case decides: "us" is the reader and writer, "US" the country; "ME" a state
FIRST_PERSON = re.compile(r"\b(?:I|I['’]m|I['’]ve|I['’]d|I['’]ll|[Ww]e|[Ww]e['’]ve|[Ww]e['’]re|[Ww]e['’]d|[Oo]ur|[Oo]urs|"
                          r"[Mm]y|[Mm]ine|[Mm]e|[Mm]yself|[Oo]urselves|us)\b")
PLACEHOLDER = re.compile(r"\[(?:ADD YOUR [A-Z ]+|CHECK THIS NUMBER):[^\[\]]*\]")
WORD = re.compile(r"[a-z][a-z0-9']*")
WORD_SPLIT = re.compile(r"([a-z][a-z0-9']*)")


# ---------------- Search Console windows ----------------

def query_windows(domain: str) -> list[tuple[date, date, object]]:
    """The page x query windows to read, newest first and never overlapping, until COVERAGE_DAYS are covered."""
    from .gsc import find_prior
    f = folder(domain)
    meta = (store.read_json(f / "meta.json", {}) or {}).get("gsc") or {}
    first = []
    try:
        start, end = date.fromisoformat(str(meta.get("start"))), date.fromisoformat(str(meta.get("end")))
    except ValueError:
        start = end = None
    if start and (f / "gsc_queries.csv").exists():
        first.append((start, end, f / "gsc_queries.csv"))
        # the prior window as search-console-seo reads it: the API's, else the archived window of the same length
        # that ends just before the current one (find_prior's fallback)
        p, a, b, _ = find_prior(domain, start, end, meta)
        if p is not None:
            first.append((a, b, p))
    rest = sorted(windows_archived(domain), key=lambda w: (w[1], w[0]), reverse=True)
    out, days = [], 0
    for a, b, p in first + rest:
        if days >= COVERAGE_DAYS:
            break
        if any(a <= y and b >= x for x, y, _ in out):
            continue
        out.append((a, b, p))
        days += (b - a).days + 1
    return out


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def brand_terms(site: Site) -> list[str]:
    """The brand spellings search-console-seo leaves out (gsc.settings_for): the joined form of every brand name, a
    spaced name only when the site's topics do not use it as a generic phrase ("outdoor misting" on a misting site),
    and the owner's explicit brand_terms."""
    from .gsc import settings_for
    return list(settings_for(site, "", 28).get("brand_terms") or [])


def brand_rx(terms: list[str]) -> re.Pattern | None:
    """Whole words only: "outdoormisting" never matches "outdoor misting system"."""
    terms = sorted({" ".join(str(t).lower().split()) for t in terms if len(str(t).strip()) >= 3}, key=len, reverse=True)
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(t) for t in terms) + r")(?![a-z0-9])") if terms else None


def load_queries(site: Site) -> tuple[dict[str, dict], dict]:
    """query -> {"impressions", "clicks", "pages": {url: [impressions, clicks, impressions x position]}} over the
    windows, branded queries (brand_terms) left out; and the coverage {"days", "start", "end", "windows"}."""
    wins = query_windows(site.domain)
    rx = brand_rx(brand_terms(site))
    out: dict[str, dict] = {}
    for _, _, p in wins:
        for r in _read_csv(p):
            q = " ".join(str(r.get("query") or "").lower().split())
            if not q or (rx is not None and rx.search(q)):
                continue
            imp, clicks, pos = _num(r.get("impressions")), _num(r.get("clicks")), _num(r.get("position"))
            a = out.setdefault(q, {"impressions": 0.0, "clicks": 0.0, "pages": {}})
            a["impressions"] += imp
            a["clicks"] += clicks
            pg = a["pages"].setdefault(r.get("page") or "", [0.0, 0.0, 0.0])
            pg[0] += imp
            pg[1] += clicks
            pg[2] += imp * pos
    cov = {"days": sum((b - a).days + 1 for a, b, _ in wins), "windows": len(wins),
           "start": str(min(a for a, _, _ in wins)) if wins else "", "end": str(max(b for _, b, _ in wins)) if wins else ""}
    return out, cov


# ---------------- topics ----------------

def weights(queries) -> dict[str, float]:
    """IDF of every key word over the site's queries: on a plant site "plant" says little, "purple" a lot."""
    df: dict[str, int] = {}
    for q in queries:
        for s in stems_of(q):
            df[s] = df.get(s, 0) + 1
    n = max(len(queries), 1)
    return {s: math.log((n + 1) / (c + 1)) + 1.0 for s, c in df.items()}


def _w(s: set, w: dict | None) -> float:
    return sum((w or {}).get(x, 1.0) for x in s)


def _jaccard(a: set, b: set, w: dict | None = None) -> float:
    """Weighted Jaccard: the shared words' weight over all words' weight (IDF weights, else 1 each)."""
    u = _w(a | b, w)
    return _w(a & b, w) / u if u else 0.0


def _joins(s: set, head: set, threshold: float, w: dict | None = None) -> bool:
    if s == head:
        return True
    shared = len(s & head)
    if head < s and shared >= 2:          # the head with a modifier ("golden" pothos toxic to cats): a variant of it
        return True
    return _jaccard(s, head, w) >= threshold and shared >= min(2, len(s), len(head))


FILLER = {"kind", "type", "sort", "idea", "exampl", "option", "thing", "stuff"}    # stems that name no subject


IRREGULAR = {"mic": "mous", "leav": "leaf", "kniv": "knif", "wolv": "wolf", "children": "child", "men": "man",
             "women": "woman", "teeth": "tooth", "feet": "foot"}


def stems_of(text: str) -> set[str]:
    return set(_stems(text or ""))


@functools.lru_cache(maxsize=100_000)
def _stems(text: str) -> frozenset:
    return frozenset(IRREGULAR.get(s, s) for s in content_stems(text) if s not in FILLER)


def cluster(queries: dict[str, dict], w: dict | None = None) -> list[dict]:
    """Topics: each query, most impressions first, joins the topic whose head query's key words it shares
    (GROUP_JACCARD by IDF weight, two words at least), else starts one. Compared with the head only, so a topic never
    drifts; and weighted, so two queries that share only the site's common words ("spider plant") stay apart."""
    groups: list[dict] = []
    for q, a in sorted(queries.items(), key=lambda kv: (-kv[1]["impressions"], kv[0])):
        s = stems_of(q)
        if not s:
            continue
        best = max((g for g in groups if _joins(s, g["stems"], GROUP_JACCARD, w)), key=lambda g: _jaccard(s, g["stems"], w),
                   default=None)
        if best is None:
            best = {"head": q, "stems": s, "queries": []}
            groups.append(best)
        best["queries"].append(q)
    for g in groups:
        rows = [queries[q] for q in g["queries"]]
        g["impressions"] = sum(r["impressions"] for r in rows)
        g["clicks"] = sum(r["clicks"] for r in rows)
        pages: dict[str, list[float]] = {}
        for r in rows:
            for url, (imp, clicks, wpos) in r["pages"].items():
                p = pages.setdefault(url, [0.0, 0.0, 0.0])
                p[0], p[1], p[2] = p[0] + imp, p[1] + clicks, p[2] + wpos
        g["pages"] = {u: {"impressions": v[0], "clicks": v[1], "position": round(v[2] / v[0], 1) if v[0] else None}
                      for u, v in pages.items() if u}
        counted = [(u, v) for u, v in g["pages"].items() if v["position"] and v["impressions"] >= MIN_PAGE_SHARE * g["impressions"]]
        best = min(counted, key=lambda uv: uv[1]["position"], default=None)
        ranking = max(g["pages"].items(), key=lambda uv: uv[1]["impressions"], default=None)
        g["best_page"], g["best_position"] = (best[0], best[1]["position"]) if best else ("", None)
        g["ranking_page"] = ranking[0] if ranking else ""
        g["ranking_position"] = ranking[1]["position"] if ranking else None
    return groups


def subtopics(g: dict, queries: dict[str, dict], w: dict | None = None) -> list[str]:
    """The group's distinct questions, most impressions first: one H2 each. A query whose key words another heading
    already holds ("golden pothos cats" under "golden pothos toxic to cats"), or that is SUB_JACCARD close to one, is
    a variant of it, not a section of its own."""
    heads: list[tuple[str, set]] = []
    for q in sorted(g["queries"], key=lambda x: -queries[x]["impressions"]):
        s = stems_of(q)
        if s and not any(s <= h or h <= s or _jaccard(s, h, w) >= SUB_JACCARD for _, h in heads):
            heads.append((q, s))
    return [q for q, _ in heads]


def heading_for(q: str) -> str:
    q = q.strip().rstrip("?").strip()
    text = q[:1].upper() + q[1:]
    return text + ("?" if re.match(r"^(how|what|why|when|where|which|who|can|do|does|did|is|are|should|will|could)\b", q) else "")


def coverage(stems: set, text: str, w: dict | None = None) -> float:
    """Weighted share of the topic's key words that `text` holds."""
    t = _w(stems, w)
    return _w(stems & stems_of(text), w) / t if t else 0.0


# ---------------- the site's pages ----------------

def site_docs(site: Site, audit_rows: dict, cache_doc: dict | None) -> dict[str, dict]:
    """norm url -> {"url", "title", "heads" (title, H1, slug, FAQ questions), "text"} for every live page the audit
    saw and every post in the corpus cache. Home and utility pages are never a target."""
    out: dict[str, dict] = {}
    for k, r in audit_rows.items():
        url = r.get("url") or ""
        if r.get("status") != 200 or not url or urlsplit(url).path in ("", "/") or is_utility(url):
            continue
        faq = " ".join(str(x.get("q") or "") for x in r.get("faq_pairs") or [] if isinstance(x, dict))
        slug = urlsplit(url).path.replace("-", " ").replace("/", " ")
        out[norm_url(url)] = {"url": url, "title": r.get("title") or "", "h1": r.get("h1") or "",
                              "heads": " ".join([r.get("title") or "", r.get("h1") or "", slug]),
                              "text": " ".join([r.get("title") or "", r.get("h1") or "", r.get("meta_description") or "",
                                                r.get("intro") or "", faq])}
    for e in ((cache_doc or {}).get("posts") or {}).values():
        url = e.get("link") or ""
        if not url or urlsplit(url).path in ("", "/") or is_utility(url):
            continue
        d = out.setdefault(norm_url(url), {"url": url, "title": e.get("title") or "", "h1": "",
                                            "heads": " ".join([e.get("title") or "", urlsplit(url).path.replace("-", " ")]),
                                            "text": e.get("title") or ""})
        d["text"] += " " + " ".join(e.get("paras") or [])
        d["corpus"] = True
    return out


def fetch_h2s(url: str) -> list[str] | None:
    """The page's H2s as served (None when it could not be read)."""
    from ..http import fetch
    from ..page import parse
    got = fetch(url)
    if not got.ok or not got.text:
        return None
    return [t for lvl, t in parse(url, got.text, got.status, got.headers).headings if lvl == 2][:40]


# ---------------- misspelt searches ----------------
#
# A misspelt search ("sustainble cooling", "content switching" for a page on context switching) is the same topic as
# the spelled one: never a page of its own, and never a title or H2 with the typo. Words of 5+ letters one edit apart
# inside the word (close_spelling) fold onto the better-attested spelling: the ranking page's title, H1 or slug when
# they hold half the search's other words; else the site's own headings and text, then the spelling more queries use,
# only when that spelling appears with another word of the search in a query or a page heading. A word the site
# itself uses is never folded by the second rule.

def _lev(a: str, b: str, cap: int) -> int:
    """Edit distance, giving up past `cap`."""
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        if min(cur) > cap:
            return cap + 1
        prev = cur
    return prev[-1]


def close_spelling(a: str, b: str) -> bool:
    """One edit apart, inside the word: 5+ letters, the same first letter, not the same stem, and not differing only at
    the end ("planted"/"planter", "grade"/"grader", "plane"/"plant" are other words, not typos). Measured on the
    portfolio's queries, two edits joined different words ("companion"/"comparison", "standing"/"stacking")."""
    if a == b or not a or not b or a[0] != b[0] or min(len(a), len(b)) < 5 or abs(len(a) - len(b)) > 1:
        return False
    if a.startswith(b) or b.startswith(a) or (len(a) == len(b) and a[:-1] == b[:-1]):
        return False
    sa, sb = _stems(a), _stems(b)
    if not sa or not sb or sa == sb:          # a stop word, or an inflection of the same word: nothing to fold
        return False
    return _lev(a, b, 1) <= 1


def spell_fold(queries: dict[str, dict], docs: dict[str, dict]) -> dict[str, str]:
    """raw query -> the query with misspelt words replaced by the site's spelling (the same text when nothing folds)."""
    heads: set[str] = set()
    text: set[str] = set()
    page_heads: dict[str, set[str]] = {}
    # where each word appears with others: every query and every page's title, H1 and slug (not body text, where any
    # two common words meet)
    where: dict[str, set[str]] = {}
    for k, d in docs.items():
        h = set(WORD.findall(d["heads"].lower()))
        page_heads[k] = h
        heads |= h
        text |= set(WORD.findall(d["text"].lower()))
        for w in h:
            where.setdefault(w, set()).add("d:" + k)
    nq: dict[str, int] = {}
    for q in queries:
        for w in set(WORD.findall(q)):
            nq[w] = nq.get(w, 0) + 1
            where.setdefault(w, set()).add("q:" + q)
    score = lambda w: (w in heads, w in text, nq.get(w, 0), len(w))
    pool: dict[tuple[str, int], list[str]] = {}
    for w in heads | text | set(nq):
        if len(w) >= 5:
            pool.setdefault((w[0], len(w)), []).append(w)
    near: dict[str, list[str]] = {}

    def spelled(w: str, others: list[str], q: str) -> str:
        """The better-attested close spelling that appears with another word of this search (in another query or a
        page heading): "sustainble cooling" -> "sustainable" (seen in "sustainable cooling ..."), never "prompt
        rater" -> "rather" or "dry beans" -> "beats", which no query or heading pairs with those words."""
        if len(w) < 5 or w in heads or w in text:
            return w
        if w not in near:
            near[w] = [c for dl in (-2, -1, 0, 1, 2) for c in pool.get((w[0], len(w) + dl), ()) if close_spelling(w, c)]
        seen = set().union(*(where.get(y, set()) for y in others)) - {"q:" + q} if others else set()
        cands = [c for c in near[w] if where.get(c, set()) & seen]
        best = max(cands, key=lambda c: (score(c), c), default=None)
        return best if best is not None and score(best) > score(w) else w

    out = {}
    for q, a in queries.items():
        pages = a.get("pages") or {}
        rk = max(pages, key=lambda u: pages[u][0], default="") if pages else ""
        hs = page_heads.get(norm_url(rk), set()) if rk else set()
        parts = WORD_SPLIT.split(q)          # odd items are words; the rest (digits, spaces) stays as searched
        ws = parts[1::2]
        for i, w in enumerate(ws):
            others = [y for j, y in enumerate(ws) if j != i and _stems(y)]
            x = spelled(w, others, q)
            # the page Google shows for it spells it otherwise, and its title, H1 or slug hold at least half the
            # search's other key words: the page's spelling
            if hs and x not in hs and len(x) >= 5 and others and 2 * sum(1 for y in others if y in hs) >= len(others):
                x = next((h for h in sorted(hs) if close_spelling(x, h)), x)
            parts[2 * i + 1] = x
        out[q] = "".join(parts)
    return out


def fold_queries(queries: dict[str, dict], spelled: dict[str, str]) -> dict[str, dict]:
    """The query table keyed by spelling: variants that fold to one text add up, and keep what was searched."""
    out: dict[str, dict] = {}
    for q, a in queries.items():
        k = spelled.get(q, q)
        b = out.setdefault(k, {"impressions": 0.0, "clicks": 0.0, "pages": {}, "searched": []})
        b["impressions"] += a["impressions"]
        b["clicks"] += a["clicks"]
        for u, v in a["pages"].items():
            p = b["pages"].setdefault(u, [0.0, 0.0, 0.0])
            p[0], p[1], p[2] = p[0] + v[0], p[1] + v[1], p[2] + v[2]
        if q != k:
            b["searched"].append(q)
    return out


# ---------------- first-hand input ----------------

FIRST_HAND = [
    (re.compile(r"\b(best|vs|versus|review|alternatives?|compare|comparison|worth|top)\b"),
     ["Which of these you have used yourself, for how long, and what you measured or noticed",
      "Your own photos of each product in use (no manufacturer images)",
      "Why you would pick one over the other, from your own use"]),
    (re.compile(r"\b(why|dying|yellow\w*|brown\w*|droop\w*|wilt\w*|problem|issue|not working|won'?t|fix|sick|pests?|"
                r"spots?|rot\w*|smell\w*|broken)\b"),
     ["Photos of the symptom on your own plant, device or setup",
      "What caused it in your case and what fixed it, with how long it took",
      "What you tried that did not work"]),
    (re.compile(r"\b(how (much|many|long|often|far|big|cold|hot|warm)|cost|price|temperature|size|times?|minutes?|hours?|"
                r"days?|weeks?|degrees?|watts?|percent|ratio)\b"),
     ["The numbers you measured yourself, with the tool or method you used",
      "Your own log or schedule (dates, amounts) if you have one"]),
    (re.compile(r"\b(how to|steps?|diy|set ?up|install|grow\w*|propagat\w*|repot\w*|make|use|clean\w*|train\w*)\b"),
     ["Step-by-step photos of you doing it",
      "What you did differently from the usual advice, and what happened",
      "Mistakes you made the first time"]),
]
ALWAYS = ["Your own experience with this topic in one or two sentences: what you did and what happened",
          "At least one original photo",
          "A source you trust for every fact you state; fact-check every sentence before publishing"]


def first_hand(queries: list[str]) -> list[str]:
    text = " ".join(queries).lower()
    out: list[str] = []
    for rx, asks in FIRST_HAND:
        if rx.search(text):
            out += [a for a in asks if a not in out]
    return (out + [a for a in ALWAYS if a not in out])[:7]


# ---------------- briefs ----------------

def evaluate(g: dict, docs: dict[str, dict], tf: TfIdf | None, h2s: dict[str, list[str] | None], w: dict | None = None) -> dict:
    """{"verdict": "new" | "expand" | "skip", "why", "target", "nearest", "cover", "sim"} for one topic."""
    if g["best_position"] is not None and g["best_position"] <= TOP:
        return {"verdict": "skip", "why": f"ranks top {TOP} ({g['best_position']}) on {g['best_page']}"}
    stems = g["stems"]
    gv = tf.vector(" ".join(g["queries"])) if tf else {}
    scored = []
    for k, d in docs.items():
        heads = d["heads"] + " " + " ".join(h2s.get(k) or [])
        cov = coverage(stems, heads, w)
        sim = TfIdf.cosine(gv, tf.vectors[k]) if tf and k in tf.vectors else 0.0
        scored.append((cov, sim, k))
    scored.sort(key=lambda t: (-(0.6 * t[0] + 0.4 * t[1]), t[2]))
    near = scored[0] if scored else (0.0, 0.0, "")
    # a title, H1 or H2 that holds the topic, or a post whose text is about it: the site answers it already (a page
    # that holds it and ranks 11-20 is a ranking job for refresh and search-console-seo, not new content)
    for cov, sim, k in scored:
        if cov >= COVERS:
            return {"verdict": "skip", "why": f"covered by {docs[k]['url']} (its headings hold the topic)", "target": docs[k]["url"]}
        if sim >= COVER_COS and len(docs[k]["text"].split()) >= MIN_TEXT_WORDS:
            return {"verdict": "skip", "why": f"covered by {docs[k]['url']} (text similarity {sim:.2f})", "target": docs[k]["url"]}
    rk = norm_url(g["ranking_page"]) if g["ranking_page"] else ""
    rank_doc = docs.get(rk)
    # expand: the page Google already shows for it (top 20 with any of its key words, or half of them anywhere); else
    # the nearest page whose title, H1 or H2s hold half of them
    if rank_doc is not None:
        rc = coverage(stems, rank_doc["heads"] + " " + " ".join(h2s.get(rk) or []), w)
        share = (g["pages"].get(g["ranking_page"]) or {}).get("impressions", 0) / g["impressions"] if g["impressions"] else 0
        near_rank = g["ranking_position"] is not None and g["ranking_position"] <= FAR
        # Google already maps the searches to this page (most of their impressions) and it shares a key word with
        # them: that page answers it better, never a new one beside it
        if rc >= PARTIAL or (rc > 0 and (near_rank or share >= MAPPED_SHARE)):
            return {"verdict": "expand", "target": rank_doc["url"], "key": rk, "cover": round(rc, 2),
                    "sim": round(next((s for c, s, k in scored if k == rk), 0.0), 2),
                    "why": f"Google shows {rank_doc['url']} for it at {g['ranking_position']} ({share:.0%} of its "
                           f"impressions); its headings hold {rc:.0%} of the topic's key words"}
    cov, sim, k = near
    if k and cov >= PARTIAL:
        return {"verdict": "expand", "target": docs[k]["url"], "key": k, "cover": round(cov, 2), "sim": round(sim, 2),
                "why": f"{docs[k]['url']} covers part of the topic ({cov:.0%} of its key words)"}
    return {"verdict": "new", "nearest": docs[k]["url"] if k else "", "cover": round(cov, 2), "sim": round(sim, 2),
            "why": "no page holds the topic" + (f" (nearest {docs[k]['url']}, {cov:.0%} of its key words)" if k else "")}


def related(target_key: str, gv: dict, tf: TfIdf | None, docs: dict, stems: set, w: dict | None = None, n: int = 3) -> list[str]:
    """Pages close to the topic (TF-IDF) whose title, H1 or slug shares one of its key words: where a link to the new
    page or section reads naturally, and where the new page links back."""
    if not tf:
        return []
    sims = sorted(((TfIdf.cosine(gv, v), k) for k, v in tf.vectors.items()
                   if k != target_key and k in docs and coverage(stems, docs[k]["heads"], w) > 0), reverse=True)
    return [docs[k]["url"] for s, k in sims[:n] if s > 0.05]


def topic_key(g: dict, ev: dict) -> str:
    """Stable across runs: the page for an expand brief, the head query's key words for a new page."""
    if ev["verdict"] == "expand":
        return "demand expand " + norm_url(ev["target"])[:120]
    return "demand new " + "-".join(sorted(g["stems"]))[:120]


def brief(g: dict, ev: dict, queries: dict, docs: dict, tf: TfIdf | None, h2s: dict, cov: dict, w: dict | None = None) -> dict:
    subs = subtopics(g, queries, w)
    existing = h2s.get(ev.get("key") or "") or []
    outline = [heading_for(q) for q in subs if not any(coverage(stems_of(q), h, w) >= COVERS for h in existing)][:MAX_H2 if ev["verdict"] == "new" else MAX_SECTIONS]
    gv = tf.vector(" ".join(g["queries"])) if tf else {}
    rel = related(ev.get("key") or "", gv, tf, docs, g["stems"], w)
    days = max(cov.get("days") or 0, 1)
    head = g["head"]
    rows = sorted(g["queries"], key=lambda q: -queries[q]["impressions"])[:15]
    b = {"key": topic_key(g, ev), "type": ev["verdict"], "head": head, "why": ev["why"], "stems": sorted(g["stems"]),
         "impressions": round(g["impressions"]), "clicks": round(g["clicks"]), "days": cov.get("days"),
         "best_position": g["best_position"], "best_page": g["best_page"],
         "ranking_page": g["ranking_page"], "ranking_position": g["ranking_position"],
         "queries": [{"query": q, "impressions": round(queries[q]["impressions"]), "clicks": round(queries[q]["clicks"]),
                      "position": _best_pos(queries[q]),
                      **({"searched_as": queries[q]["searched"][:5]} if queries[q].get("searched") else {})} for q in rows],
         "outline": outline or [heading_for(head)], "first_hand": first_hand(g["queries"]),
         "est_clicks": round(g["impressions"] * 28 / days * CTR_AT_10, 1)}
    if ev["verdict"] == "expand":
        b.update(target=ev["target"], existing_h2=existing[:20], h2_read=ev.get("key") in h2s and h2s[ev["key"]] is not None,
                 section=b["outline"][0], links_from=rel[:2], links_to=[],
                 title="")
    else:
        b.update(target="", nearest=ev.get("nearest", ""), title=heading_for(head), links_from=rel[:3], links_to=rel[:2])
    return b


def _best_pos(q: dict):
    best = [wpos / imp for imp, _, wpos in q["pages"].values() if imp]
    return round(min(best), 1) if best else None


def find(site: Site, audit_rows: dict, cache_doc: dict | None, read_h2=fetch_h2s, log=print) -> tuple[list[dict], dict]:
    """(briefs most impressions first, stats). Deterministic: no AI."""
    raw, cov = load_queries(site)
    stats = {"queries": len(raw), "coverage": cov, "topics": 0, "candidates": 0, "skipped": {}, "fetched": 0}
    if not raw:
        return [], stats
    docs = site_docs(site, audit_rows, cache_doc)
    spelled = spell_fold(raw, docs)
    stats["respelled"] = sum(1 for q, s in spelled.items() if q != s)
    queries = fold_queries(raw, spelled)
    w = weights(queries)
    groups = cluster(queries, w)
    stats["topics"] = len(groups)
    tf = TfIdf({k: d["text"] for k, d in docs.items()}) if docs else None
    cands = sorted((g for g in groups if g["impressions"] >= MIN_IMPRESSIONS), key=lambda g: (-g["impressions"], g["head"]))
    stats["candidates"] = len(cands)
    h2s: dict[str, list[str] | None] = {}
    found: list[tuple[dict, dict]] = []
    for g in cands[:MAX_CANDIDATES]:
        if g["best_position"] is not None and g["best_position"] <= TOP:
            stats["skipped"]["top10"] = stats["skipped"].get("top10", 0) + 1
            continue
        ev = evaluate(g, docs, tf, h2s, w)
        target = ev.get("key")
        if target and target not in h2s and stats["fetched"] < MAX_FETCH:     # read the target's H2s, then decide again
            h2s[target] = read_h2(docs[target]["url"])
            stats["fetched"] += 1
            ev = evaluate(g, docs, tf, h2s, w)
        if ev["verdict"] == "skip":
            reason = ev["why"].split(" (")[0].split(" on ")[0].split(" by ")[0]
            stats["skipped"][reason] = stats["skipped"].get(reason, 0) + 1
            continue
        found.append((g, ev))
    # one brief per page and per topic: topics that would extend the same page become one brief with several
    # sections, and new-page topics that share their weighted key words (MERGE_JACCARD) become one page
    merged: list[tuple[list[dict], dict]] = []
    for g, ev in found:
        home = next((m for m in merged if (ev["verdict"] == "expand" and m[1].get("key") == ev.get("key"))
                     or (ev["verdict"] == m[1]["verdict"] == "new" and _jaccard(g["stems"], m[0][0]["stems"], w) >= MERGE_JACCARD)), None)
        if home is None:
            merged.append(([g], ev))
        else:
            home[0].append(g)
    out = [brief(merge(gs), ev, queries, docs, tf, h2s, cov, w) for gs, ev in merged]
    stats["merged"] = len(found) - len(out)
    return out, stats


def merge(gs: list[dict]) -> dict:
    """Topics briefed together: the first (most impressions) names it; queries and totals add up."""
    if len(gs) == 1:
        return gs[0]
    g = dict(gs[0])
    g["queries"] = [q for x in gs for q in x["queries"]]
    g["impressions"] = sum(x["impressions"] for x in gs)
    g["clicks"] = sum(x["clicks"] for x in gs)
    best = min((x for x in gs if x["best_position"] is not None), key=lambda x: x["best_position"], default=None)
    if best is not None:
        g["best_page"], g["best_position"] = best["best_page"], best["best_position"]
    return g


# ---------------- owner asks ----------------

def overlaps(b: dict, open_rows: list[dict]) -> dict | None:
    """An open search-console ask that already covers this topic: opportunities' "questions" on the same page, or a
    "gap" naming one of the topic's queries."""
    qs = {q["query"] for q in b["queries"]} | {s for q in b["queries"] for s in q.get("searched_as") or []}
    for r in open_rows:
        src, text = str(r.get("source") or ""), str(r.get("action") or "").lower()
        if src == "seo:questions" and b.get("target") and norm_url(str(r.get("link") or "")) == norm_url(b["target"]):
            return r
        if src in ("seo:questions", "seo:gap") and any(f'"{q}"' in text for q in qs):
            return r
    return None


def _n(k: int, word: str) -> str:
    return f"{k} {word}" + ("" if k == 1 else "es" if word.endswith("ch") else "s")


def action_text(b: dict) -> str:
    days = b.get("days") or "?"
    if b["type"] == "expand":
        path = urlsplit(b["target"]).path or b["target"]
        return (f'expand {path} with a section on "{b["head"]}" from your own experience '
                f'({_n(len(b["queries"]), "search")}, {b["impressions"]} impressions in {days} days; brief in data/demand)')
    return (f'decide: a new page on "{b["head"]}" only if you have first-hand material for it '
            f'({_n(len(b["queries"]), "search")}, {b["impressions"]} impressions in {days} days, no page answers it; brief in data/demand)')


def prior_topic(stems: set, topics: list[dict]) -> dict | None:
    """The new-page topic asked before that this one is (another wording, or the head query changed)."""
    best = max(((_jaccard(stems, set(t.get("stems") or [])), t) for t in topics
                if isinstance(t, dict) and t.get("key") and stems & set(t.get("stems") or [])), key=lambda x: x[0], default=None)
    return best[1] if best and best[0] >= SAME_TOPIC else None


def raise_asks(ctx: Ctx, site: Site, briefs: list[dict], state: dict, hold: str = "") -> tuple[list[dict], set[str]]:
    """Owner asks for the top briefs; new pages at most once per NEW_PAGE_EVERY_DAYS; none new while `hold` (a Google
    update: impressions and positions then say little). Returns (asked, every key)."""
    from ..priority import history
    open_rows = store.open_actions(site.domain)
    # the owner closed it (done, dismissed, by hand) within RECLOSE_DAYS: not asked again, whatever Search Console says
    since = str(ctx.day - timedelta(days=RECLOSE_DAYS))
    closed = {str(r.get("key")): r for r in history(site.domain) if r.get("source") == SOURCE and r.get("status") == "done"
              and str(r.get("done") or "") >= since and "not re-detected" not in str(r.get("evidence") or "")}
    topics = [t for t in state.get("new_topics") or [] if isinstance(t, dict)]
    raised = [set(t.get("stems") or []) for t in topics]
    keys: set[str] = set()
    used: set[str] = set()
    asked = []
    last_new = str(state.get("last_new_page") or "")
    new_ok = not last_new or last_new <= str(ctx.day - timedelta(days=NEW_PAGE_EVERY_DAYS))
    for b in briefs:
        if b["type"] == "new":
            # the topic asked before keeps its key when the head query (and so the key words) shifts: the owner's
            # open ask is that row, never swept as "not re-detected" and raised again under a new key
            prev = prior_topic(set(b.get("stems") or []), topics)
            if prev is not None:
                b["key"] = prev["key"]
        text = action_text(b)
        keys.update(store.action_keys(text, b["key"]))
        if b["key"] in used:
            b.update(status="covered", covered_by="another wording in this run", est_clicks=0)
            continue
        used.add(b["key"])
        mine = next((r for r in open_rows if r.get("source") == SOURCE and r.get("key") == b["key"]), None)
        other = overlaps(b, open_rows)
        if other is not None and mine is None:
            b.update(status="covered", covered_by=f"#{other.get('id')} {other.get('source')}", est_clicks=0)
            continue
        if mine is None and b["key"] in closed:
            b.update(status="closed", covered_by=f"#{closed[b['key']].get('id')} closed {closed[b['key']].get('done')}")
            continue
        stems = set(b.get("stems") or [])
        if mine is None and b["type"] == "new" and any(_jaccard(stems, r) >= SAME_TOPIC and stems & r for r in raised):
            # a variant of a new page already asked for (another month, another wording): never a second page
            b.update(status="covered", covered_by="a new page already asked for on this topic", est_clicks=0)
            continue
        if mine is None and hold:
            b.update(status="held", held=f"no new asks during a Google update: {hold}")
            continue
        if mine is None and len(asked) >= MAX_BRIEFS:
            b["status"] = "held"
            continue
        if mine is None and b["type"] == "new" and not new_ok:
            b["status"] = "held"
            b["held"] = f"one new page per {NEW_PAGE_EVERY_DAYS} days (last raised {last_new})"
            continue
        row, created = store.add_action(site.domain, text, SOURCE, owner=ctx.owner, link=b.get("target") or "",
                                        evidence=f"Search Console {b['impressions']} impressions over {b['days']} days, "
                                                 f"{b['clicks']} clicks; {b['why']}; est. {b['est_clicks']} clicks/28d at "
                                                 f"position 10 (low confidence)",
                                        impact=b["est_clicks"], when=ctx.day, key=b["key"])
        b.update(status="asked", action=row["id"])
        asked.append(b)
        if created and b["type"] == "new":
            state["last_new_page"] = str(ctx.day)
            state["new_topics"] = (state.get("new_topics") or []) + [{"key": b["key"], "stems": sorted(stems), "day": str(ctx.day)}]
            raised.append(stems)
            new_ok = False
    return asked, keys


# ---------------- drafts (auto_fix demand_draft) ----------------

DRAFT_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["title", "intro", "sections"],
    "properties": {
        "title": {"type": "string"}, "intro": {"type": "string"},
        "sections": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["h2", "paragraphs", "bullets"],
            "properties": {"h2": {"type": "string"}, "paragraphs": {"type": "array", "items": {"type": "string"}},
                           "bullets": {"type": "array", "items": {"type": "string"}}}}},
    },
}
DRAFT_SYSTEM = (
    "You draft a web page section by section for a site owner, who will add their own first-hand experience before "
    "publishing. Write plain, specific, neutral text in the third or second person. Never write in the first person and "
    "never claim to have tested, used, measured, grown, bought or seen anything: where experience, a photo, a test result "
    "or a measurement belongs, write a placeholder exactly as [ADD YOUR EXPERIENCE: what to add] (or [ADD YOUR PHOTO: ...], "
    "[ADD YOUR MEASUREMENT: ...]). Do not invent numbers, prices, studies, quotes, products or brand facts; when a number "
    "matters, write a placeholder. Answer the heading's question in the first sentence under it. No FAQ section, no "
    "marketing adjectives, no 'In this article'.")


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


def guard(text: str) -> tuple[str, bool]:
    """(text with every sentence holding a number turned into a [CHECK THIS NUMBER: ...] placeholder, whether any
    sentence claims experience in the first person). Placeholders are left as they are."""
    out, first = [], False
    for s in _sentences(text):
        bare = PLACEHOLDER.sub("", s)
        if FIRST_PERSON.search(s):        # inside a placeholder too: "[CHECK THIS NUMBER: I tested 5]" is a claim
            first = True
        out.append(f"[CHECK THIS NUMBER: {s}]" if re.search(r"\d", bare) else s)
    return " ".join(out), first


def esc(text: str) -> str:
    """HTML-escaped, and every square bracket outside the engine's own placeholders written as an entity: model text
    can neither carry markup nor a WordPress shortcode ([gallery], [contact-form-7 ...]) that would run on preview."""
    out, last = [], 0
    for m in PLACEHOLDER.finditer(text):
        out.append(_esc_plain(text[last:m.start()]))
        label, _, inner = m.group(0)[1:-1].partition(":")
        out.append("[" + html.escape(label) + ":" + _esc_plain(inner) + "]")
        last = m.end()
    out.append(_esc_plain(text[last:]))
    return "".join(out)


def _esc_plain(text: str) -> str:
    return html.escape(text).replace("[", "&#91;").replace("]", "&#93;")


def render(b: dict, d: dict, day: date) -> tuple[str, str, str | None]:
    """(title, HTML, refusal). Every text is escaped (esc): the model writes no markup and no shortcode. Headings are
    guarded like the text. Each section ends with at least one first-hand placeholder from the brief."""
    note = ("Engine draft from Search Console demand (" + str(day) + "). Not for publishing as is: replace every [ADD YOUR ...] "
            "with your own words, photos and measurements, check every [CHECK THIS NUMBER], fact-check every sentence, then "
            "delete this note and publish by hand.")
    if b["type"] == "expand":
        note += f" Section draft for {b['target']}: copy what you keep into that post, then delete this draft."
    parts = [f"<p><strong>{esc(note)}</strong></p>",
             "<p>" + esc("Searches this answers: " + "; ".join(q["query"] for q in b["queries"][:8])) + "</p>"]
    asks = list(b["first_hand"]) or ALWAYS
    intro, first = guard(str(d.get("intro") or ""))
    if intro:
        parts.append(f"<p>{esc(intro)}</p>")
    sections = [s for s in d.get("sections") or [] if isinstance(s, dict) and str(s.get("h2") or "").strip()][:MAX_H2 + 2]
    if not sections:
        return "", "", "no sections"
    for i, s in enumerate(sections):
        h2, f = guard(str(s["h2"]).strip()[:120])
        first = first or f
        parts.append(f"<h2>{esc(h2)}</h2>")
        body = []
        for p in s.get("paragraphs") or []:
            t, f = guard(str(p))
            first = first or f
            if t:
                body.append(f"<p>{esc(t)}</p>")
        items = []
        for x in s.get("bullets") or []:
            t, f = guard(str(x))
            first = first or f
            if t:
                items.append(f"<li>{esc(t)}</li>")
        if items:
            body.append("<ul>" + "".join(items) + "</ul>")
        if not any(PLACEHOLDER.search(x) for x in body):
            body.append(f"<p>{esc('[ADD YOUR EXPERIENCE: ' + asks[i % len(asks)] + ']')}</p>")
        parts += body
    parts.append("<p>" + esc("First-hand input needed: " + "; ".join(asks)) + "</p>")
    if first:
        return "", "", "the draft claims experience in the first person"
    title, f = guard(re.sub(r"[<>\[\]]", "", str(d.get("title") or b.get("title") or b["head"])).strip()[:120])
    if f or "[CHECK THIS NUMBER" in title:
        title = re.sub(r"[<>\[\]]", "", b.get("title") or heading_for(b["head"]))
    return title, "\n".join(parts), None


def create_draft(wp, title: str, content: str, key: str = "") -> dict:
    """A new WordPress post with status "draft" (never anything else). After the save the status WordPress reports is
    checked: anything but a draft is set back to draft at once, and the status is read again. Once WordPress has
    returned a post id, nothing raises: the id is always recorded (it counts toward the week), and "status" is what
    WordPress last said ("unknown" when it could not be read)."""
    import hashlib
    import secrets
    from .. import journal
    from .. import limits
    from ..sharedlocks import restoring
    from ..wp import WriteConflict, ambiguous
    domain = getattr(wp, "domain", "") or (urlsplit(str(getattr(wp, "base", "") or "")).hostname or "")
    req = secrets.token_hex(6)
    if why := limits.refusal(domain, []):         # the owner's daily request limit counts this one too (C31.D)
        raise WriteConflict(why)
    # v20 (C29.D): before the request; v21 review (C30.B): a "sent" line that cannot be stored stops the request
    # (journal.JournalError), and the line carries the op id of this brief and title
    oid = journal.op_id("create_draft", domain, "posts", 0, [key, hashlib.sha1(title.encode("utf-8")).hexdigest()[:16]])
    journal.record("create_draft", domain, "sent", required=True, req=req, op_id=oid, brief=key, title=title[:120])
    resp = None
    try:
        resp = wp.session.post(f"{wp.base}/posts", params={"context": "edit", "_fields": "id,status,link"},
                               json={"title": title, "content": content, "status": "draft",
                                     "comment_status": "closed", "ping_status": "closed"}, timeout=60)
        item = wp._check(resp).json()
    except Exception as exc:
        # v20 review: an error answer from WordPress (4xx/5xx) made no post; a request with no answer (a timeout, a lost
        # connection), a proxy's 502/504/524 or a 2xx whose body could not be read may have, and stays "sent"
        # (wp.ambiguous, v21 review: the 7-day hold of draft_one applies)
        code = getattr(resp, "status_code", None)
        if isinstance(code, int) and code >= 400 and not ambiguous(exc):
            journal.record("create_draft", domain, "failed", req=req, op_id=oid, brief=key, http=code, why=type(exc).__name__)
        else:
            journal.record("create_draft", domain, "unanswered", req=req, op_id=oid, brief=key, http=code,
                           why=type(exc).__name__)
        raise
    pid, status = item.get("id"), str(item.get("status") or "")
    if not isinstance(pid, int):
        raise RuntimeError("WordPress returned no post id")
    journal.record("create_draft", domain, "done", req=req, op_id=oid, brief=key, post_id=pid, status=status)
    if status == "draft":
        return {"post_id": pid, "status": status}
    out = {"post_id": pid, "saved_as": status}
    try:
        link = str(item.get("link") or "")
        with restoring():      # taking back a post that must not be public: never held by the owner's daily limit
            wp.set_status("posts", pid, "draft", url=link or None)
    except Exception as exc:
        out["revert_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    try:
        st = wp.post_state("posts", pid)
        status = str((st or {}).get("status") or "missing")
    except Exception as exc:
        status = "unknown"
        out["read_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    out["status"] = status
    out["warning"] = (f"WordPress saved it as {item.get('status')!r}; "
                      + ("set back to draft" if status == "draft" else f"setting it back failed, now {status!r}"))
    return out


def status_alert_key(pid) -> str:
    return f"demand draft status {pid}"


def alert_not_draft(ctx: Ctx, site: Site, rec: dict) -> None:
    """A post the engine made that WordPress does not report as a draft: an owner action and a DM, at once."""
    from . import owner_dm
    pid, status = rec["post_id"], rec.get("status")
    edit = f"https://{site.domain}/wp-admin/post.php?post={pid}&action=edit"
    store.add_action(site.domain, f"set WordPress post {pid} to draft (or delete it): the engine created it as a draft "
                                  f"for \"{rec.get('head', '')}\" and WordPress reports {status!r}", SOURCE, owner=ctx.owner,
                     link=edit, evidence=rec.get("warning", ""), when=ctx.day, key=status_alert_key(pid))
    owner_dm(ctx, "demand", site, [f"Check WordPress post {pid} on {site.domain} now: the engine created it as a draft and "
                                   f"WordPress reports {status!r}; setting it back to draft failed.",
                                   f"Set it to draft or delete it: {edit}"])


def draft_one(ctx: Ctx, site: Site, briefs: list[dict], state: dict, wp_factory=None) -> dict | None:
    """At most one draft per site per DRAFT_EVERY_DAYS (a new page at most per NEW_PAGE_EVERY_DAYS), for the top
    brief the owner was asked about: an expand brief before a new page with less than twice its impressions."""
    from ..wp import WordPress, auth_for
    from .. import journal
    drafts = [d for d in state.get("drafts") or [] if isinstance(d, dict)]
    if any(str(d.get("date") or "") > str(ctx.day - timedelta(days=DRAFT_EVERY_DAYS)) for d in drafts if d.get("post_id")):
        return {"skipped": f"one draft per {DRAFT_EVERY_DAYS} days"}
    # v20 (C29.D): a draft the write journal holds counts even when this file lost it with a failed push: WordPress
    # holds it ("done") or may hold it (a "sent" with no answer), so no second draft is made. A request WordPress
    # answered with an error made nothing (v20 review) and does not hold the week.
    try:
        rows = [r for r in journal.entries(site.domain) if r.get("op") == "create_draft"]
    except (journal.JournalError, OSError) as exc:      # v23 review: no evidence that no draft was made: none now
        return {"skipped": f"write journal unreadable ({exc}): no draft until it reads"}
    answered = {r.get("req") for r in rows if r.get("phase") == "failed" and r.get("http") and r.get("req")}
    sent = [r for r in rows if r.get("phase") in ("sent", "done") and not (r.get("req") and r.get("req") in answered)]
    if any(str(r.get("at", ""))[:10] > str(ctx.day - timedelta(days=DRAFT_EVERY_DAYS)) for r in sent):
        return {"skipped": f"one draft per {DRAFT_EVERY_DAYS} days (write journal)"}
    if not (site.wordpress and auth_for(site.domain)):
        return {"skipped": "not WordPress or no WP_AUTH secret"}
    done = {d.get("key") for d in drafts if d.get("post_id")} | set(state.get("drafted_keys") or []) | {r.get("brief") for r in sent}
    last_new = max((str(d.get("date") or "") for d in drafts if d.get("post_id") and d.get("type") == "new"), default="")
    pool = [b for b in briefs if b.get("status") == "asked" and b["key"] not in done]
    if last_new and last_new > str(ctx.day - timedelta(days=NEW_PAGE_EVERY_DAYS)):
        pool = [b for b in pool if b["type"] != "new"]
    if not pool:
        return {"skipped": "no brief to draft"}
    top = pool[0]
    exp = next((b for b in pool if b["type"] == "expand"), None)
    pick = exp if top["type"] == "new" and exp is not None and exp["impressions"] * 2 >= top["impressions"] else top
    prompt = (f"Site: {site.domain} ({site.name})\n"
              + (f"Existing page to extend: {pick['target']}\nIts H2s now: {'; '.join(pick.get('existing_h2') or []) or 'not read'}\n"
                 if pick["type"] == "expand" else f"New page. Suggested title: {pick['title']}\n")
              + "Real searches it must answer (Google Search Console):\n"
              + "\n".join(f"- {q['query']}" for q in pick["queries"])
              + "\n\nWrite these H2 sections, in this order: " + " | ".join(pick["outline"])
              + "\nWhere first-hand input belongs, use placeholders for: " + "; ".join(pick["first_hand"]))
    d = ctx.drafter.json(DRAFT_SYSTEM, prompt, DRAFT_SCHEMA, max_tokens=6000, tier="standard")
    rec = {"date": str(ctx.day), "key": pick["key"], "type": pick["type"], "head": pick["head"], "target": pick.get("target", "")}
    if not d:
        return {**rec, "result": "no draft (the provider returned nothing)"}
    title, content, refused = render(pick, d, ctx.day)
    if refused:
        return {**rec, "result": f"refused: {refused}"}
    wp = (wp_factory or WordPress)(site.domain)
    made = create_draft(wp, title, content, key=pick["key"])
    from ..llm import drafted_by
    pick["draft"] = made["post_id"]
    return {**rec, **made, "title": title, "result": "draft" if made["status"] == "draft" else "not a draft",
            "drafted_by": drafted_by(ctx.drafter),
            "edit": f"https://{site.domain}/wp-admin/post.php?post={made['post_id']}&action=edit"}


# ---------------- report ----------------

def brief_md(b: dict) -> list[str]:
    lines = [f"### {'Expand ' + b['target'] if b['type'] == 'expand' else 'New page: ' + b['title']}",
             f"- Topic: \"{b['head']}\" · {len(b['queries'])} searches · {b['impressions']} impressions · {b['clicks']} clicks over "
             f"{b['days']} days · best position {b['best_position'] if b['best_position'] is not None else 'none'}",
             f"- Why: {b['why']}",
             f"- Status: {b.get('status', 'listed')}" + (f" (action #{b['action']})" if b.get("action") else "")
             + (f" (counted in {b['covered_by']})" if b.get("covered_by") else "") + (f"; {b['held']}" if b.get("held") else ""),
             f"- est. {b['est_clicks']} clicks/28d if it reaches position 10 (low confidence, effort: a section or a page you write)"]
    if b["type"] == "expand":
        lines.append(f"- Existing H2s: {'; '.join(b['existing_h2']) if b.get('existing_h2') else ('none' if b.get('h2_read') else 'not read')}")
        lines.append(f"- New section(s): {'; '.join(b['outline'])}")
    else:
        lines.append(f"- Suggested title: {b['title']}")
        lines.append(f"- Nearest existing page: {b.get('nearest') or 'none'}")
        lines.append(f"- H2s: {'; '.join(b['outline'])}")
    if b.get("links_from"):
        lines.append(f"- Link to it from: {'; '.join(b['links_from'])} (in a paragraph that already mentions the topic)")
    if b.get("links_to"):
        lines.append(f"- Link from it to: {'; '.join(b['links_to'])}")
    lines.append("- Searches: " + "; ".join(f"\"{q['query']}\" {q['impressions']}" for q in b["queries"][:10]))
    if b.get("ai_fanout"):
        lines.append("- AI engines search it too (their own web searches, API observations): " + "; ".join(
            f"\"{r['search']}\" in {r['answers']} answers ({', '.join(r['engines'])})" for r in b["ai_fanout"]))
    lines.append("- First-hand input needed (the engine never writes this for you):")
    lines += [f"  - {a}" for a in b["first_hand"]]
    if b.get("draft"):
        lines.append(f"- WordPress draft: post {b['draft']} (draft only; add the input above, fact-check, publish by hand)")
    return lines + [""]


def update_hold(day: date, domain: str) -> tuple[bool, str]:
    """updates.evaluation_hold, as refresh reads it: while a core or spam update rolls out and until Search Console
    covers its end + 7 days, no new asks and no drafts (briefs are still written). An unreadable feed holds."""
    try:
        from .updates import evaluation_hold
        held, reason = evaluation_hold(day, domain)
    except Exception as exc:
        return True, f"update check failed ({type(exc).__name__})"
    return bool(held), str(reason or "")


def run(ctx: Ctx, site: Site, apply: bool = False, read_h2=fetch_h2s, wp_factory=None) -> dict:
    day = ctx.day
    path = store.data("demand", f"{site.domain}.json")
    state = store.read_json(path, {}) or {}
    state = state if isinstance(state, dict) else {}
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    briefs, stats = find(site, audit_rows, wpcorpus.load(site.domain), read_h2=read_h2, log=ctx.log)
    from .answer_intel import annotate_briefs        # here: answer_intel uses this module's page and query helpers
    stats["ai_fanout"] = annotate_briefs(site, briefs)
    if not stats["queries"]:
        store.log_run("demand", site.domain, "no Search Console page x query data", day)
        return {"briefs": 0, "reason": "no Search Console page x query data"}
    held, why_held = update_hold(day, site.domain)
    asked, keys = raise_asks(ctx, site, briefs, state, hold=why_held if held else "")
    draft = None
    can_draft = apply and KIND in ctx.cfg.fixes_for(site)
    if can_draft and held:
        draft = {"skipped": f"no drafts during a Google update: {why_held}"}
    elif can_draft and ctx.drafter is not None and ctx.drafter.available:
        try:
            draft = draft_one(ctx, site, briefs, state, wp_factory=wp_factory)
        except Exception as exc:          # a failed draft never stops the briefs
            draft = {"date": str(day), "result": f"failed: {type(exc).__name__}: {str(exc)[:200]}"}
    elif can_draft and getattr(ctx.cfg, "ai_off", False):
        draft = {"skipped": "AI drafts not used (owner decision): briefs only"}
    elif can_draft:
        draft = {"skipped": "Drafter unavailable (no AI provider key): briefs only"}
    drafts = [d for d in state.get("drafts") or [] if isinstance(d, dict)]
    drafted = [k for k in state.get("drafted_keys") or [] if isinstance(k, str)]
    if draft and draft.get("result"):
        drafts.append(draft)
        if draft.get("post_id") and draft.get("key") and draft["key"] not in drafted:
            drafted.append(draft["key"])          # kept apart from the capped draft list: a topic is drafted once
        if draft.get("post_id") and draft.get("status") != "draft":
            alert_not_draft(ctx, site, draft)
    # a post the engine made that is not a draft stays an owner action until the owner closes it
    keys.update(status_alert_key(d["post_id"]) for d in drafts if d.get("post_id") and d.get("status") != "draft")
    n_new = sum(1 for b in briefs if b["type"] == "new")
    doc = {"updated": str(day), "coverage": stats["coverage"], "stats": {k: v for k, v in stats.items() if k != "coverage"},
           "counts": {"new": n_new, "expand": len(briefs) - n_new, "asked": len(asked)},
           "briefs": briefs, "drafts": drafts[-50:], "drafted_keys": drafted[-2000:], "last_new_page": state.get("last_new_page", ""),
           "new_topics": (state.get("new_topics") or [])[-100:],
           "draft_status": draft or {"skipped": "demand_draft is off or this run does not write"}}
    store.write_json(path, doc)
    md = [f"# Demand briefs — {site.domain} — {day}", "",
          f"Search Console: {stats['queries']} queries over {stats['coverage']['days']} days "
          f"({stats['coverage']['start']}..{stats['coverage']['end']}, {stats['coverage']['windows']} windows), "
          f"{stats['topics']} topics, {stats['candidates']} with {MIN_IMPRESSIONS}+ impressions.", ""]
    for b in briefs:
        md += brief_md(b)
    store.write_text(store.path("reports", str(day), f"demand-{site.domain}.md"), "\n".join(md) + "\n")
    lines = ["*Do next*"]
    for i, b in enumerate(asked[:3], 1):
        lines.append(f"{i}. {ctx.owner}: {action_text(b)}")
    if len(lines) == 1:
        lines.append("1. nothing new: every topic with demand has a page or an open ask")
    lines.append(f"*Demand — {store.fmt_short(day)}* · {len(briefs)} topics no page answers ({len(briefs) - n_new} expand, "
                 f"{n_new} new page) · {stats['coverage']['days']} days of Search Console")
    if draft and draft.get("result") == "draft":
        lines.append(f"WordPress draft {draft['post_id']} for \"{draft['head']}\": draft only, add your own experience and publish by hand")
    elif draft and draft.get("post_id"):
        lines.append(f"WordPress post {draft['post_id']} is not a draft ({draft.get('status')!r}): set it to draft or delete it")
    elif draft and draft.get("skipped"):
        lines.append(f"Drafts: {draft['skipped']}")
    lines.append(f"Briefs with first-hand asks: reports/{day}/demand-{site.domain}.md")
    store.log_run("demand", site.domain, f"{len(briefs)} briefs ({n_new} new, {len(briefs) - n_new} expand), {len(asked)} asked", day)
    return {"briefs": len(briefs), "new": n_new, "expand": len(briefs) - n_new, "asked": len(asked),
            "draft": (draft or {}).get("result") or (draft or {}).get("skipped"),
            "post": publish(ctx, "demand", site, lines), "current_keys": {SOURCE: sorted(keys)}}
