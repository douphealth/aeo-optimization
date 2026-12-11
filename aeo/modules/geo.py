"""GEO/AEO intelligence per site: data/geo/<domain>.json, built only from data other modules already wrote. Needs
no AI provider key, fetches nothing, and writes nothing but its own file and its post.

Measured evidence and engine heuristics are kept apart and labelled in every section:
- citation_evidence (measured): landing pages that received AI-assistant sessions in GA4 (its "AI Assistant"
  channel or a known AI source), with sessions, sources and the period; the most visited search pages with none;
  tracked AI answers citing the site. Only fresh answers count: a cached answer is never a citation.
- query_fanout (measured demand, heuristic grouping): for the top pages by search impressions, their Google and Bing
  queries grouped into sub-intents by modifier (how / what / why / when / best / vs / cost / for-audience / near-me
  ...), and the sub-questions not seen in the page text the engine stores (title, H1, lead, FAQ; headings when the
  crawler stores them). The body text is not stored, so "not seen" means "check the page", never "missing".
- competitor_gaps: read from the comparison monitor and the citation hunt; "missing" when they have nothing. Never
  invented. Search Console / Bing comparison queries are listed apart, as demand, not as AI evidence.
- entity_consistency: the entity audit's conflicts and who fixes each.
- original_evidence (heuristic): important pages where the crawler detected no first-hand signal (first-person
  testing statements, own or camera photos), no author byline, no numbers or tables, no dates; methodology on
  best / vs / review pages. Not detected is not proof of absence.
- answer_extraction (extractability heuristic, not a ranking factor): does the lead answer the page's top query in
  its first 70 words, and do the visible FAQ answers answer first.
- actions: ranked, one per page and kind, built from the full section lists (the file's lists are cut after), each
  with its evidence, the measured demand at stake (est., not a forecast) with confidence, effort and owner. An open
  tracker action on the same page worded for the same change is referenced (status "tracked"), never duplicated;
  when it covers only part of an action, the action asks for the rest. This module adds nothing to data/actions.json.

Not used as ranking factors: word counts are never read; schema and FAQ markup are never asked for (Google ended FAQ
rich results on 2026-05-07 and its AI features need no special schema); llms.txt is not a Google signal;
sub-questions are answered on the page that already gets them, never on one new page per query (docs/google-2026.md).
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from urllib.parse import urlsplit

import yaml

from .. import aivis, bing_ai, searchdata, store
from ..compare import best_owned_page
from ..config import Site, norm_url
from ..page import DISCLOSURE
from ..score import FLUFF, REVIEW_INTENTS, answers_first, key_terms
from . import Ctx, publish
from .answerability import partly
from .answers import brand_pattern, load_answers
from .crawler import blocked as crawler_blocked
from .updates import evaluation_hold

VERSION = 1
LABEL = ("GEO/AEO evidence. 'measured' sections come from GA4, Search Console, Bing and the crawler; 'heuristic' "
         "sections are engine heuristics, not Google ranking factors. Word counts and markup are not used as signals.")
TOP_PAGES = 8               # pages in query_fanout
IMPORTANT = 25              # top search pages checked for evidence and extractability (plus every AI-visited page)
LIST_CAP = 12               # rows per list in the file (the dashboard ships it): the rest are counted
SUB_CAP = 4                 # sub-questions listed per page
ACTIONS_CAP = 10
ANSWER_DAYS = 30            # tracked AI answers read
FANOUT_MIN_IMPRESSIONS = 20  # a not-seen sub-question this big (Google + Bing) can raise an action ...
FANOUT_MAX_POSITION = 20     # ... where the page already ranks in the top 20 for it (it already gets that query)
QUESTION_MIN_IMPRESSIONS = 20  # a page's top query is the question its lead should answer from this many impressions
QUESTION_MAX_WORDS = 8         # longer queries are one person's phrasing, not the page's question
KIND_ORDER = {"ai_index": 0, "ai_access": 1, "answer_extraction": 2, "original_evidence": 3, "query_fanout": 4, "entity": 5}
AI_TIER_MIN = 3              # AI-assistant sessions that rank a page's action by AI evidence (fewer: by search demand)
STALE_DAYS = {"gsc": 7, "ga4": 7, "bing": 14, "audit": 14, "entity": 10, "answerability": 40, "comparison": 10}
CACHE_FLAGS = ("cached", "from_cache", "cache_hit", "cache")
OPERATOR = re.compile(r"\b(site|inurl|intitle|intext|related|cache|filetype):", re.I)
QUESTION = re.compile(r"^(how|what|why|when|where|which|who|can|should|is|are|does|do|will)\b|\?\s*$", re.I)
LISTING = re.compile(r"^/((blog|news|articles|reviews|guides|resources|shop|store)/?|(category|tag|author|page)/.*)$", re.I)
GENERIC = frozenset({"great", "good", "nice", "easy", "simple", "really", "space", "thing", "stuff", "actually", "ever", "also",
                     "like", "kind", "type"})

# A query's sub-intent: the first modifier that matches, in this order.
INTENTS: tuple[tuple[str, re.Pattern], ...] = tuple((n, re.compile(p, re.I)) for n, p in (
    ("near_me", r"\b(near me|nearby|near)\b"),
    ("vs", r"\b(vs\.?|versus|compared?|comparison|difference between|alternatives?)\b"),
    ("cost", r"\b(cost|costs|price|prices|pricing|cheap|cheapest|budget|affordable|how much|worth it|fees?)\b|[$€£]"),
    ("troubleshoot", r"\b(fix|fixing|problems?|issues?|not working|won'?t|dying|drooping|yellow(ing)?|brown(ing)?|"
                     r"turning|causes?|symptoms?|signs? of|mistakes?|wrong)\b"),
    ("best", r"\b(best|top|reviews?|rated|recommended)\b"),
    ("how", r"^how\b|\bhow (to|do|does|can|should|often|long|many)\b|\b(steps?|step by step|guide|tutorial)\b"),
    ("what", r"^(what|which|who)\b|\b(what is|what are|meaning|definition|define)\b"),
    ("why", r"\bwhy\b"),
    ("when", r"^when\b|\bwhen (to|do|does|should|is|are)\b|\b(season|time of year)\b"),
    ("yes_no", r"^(can|should|is|are|does|do|will|could|would)\b"),
    ("tool", r"\b(calculator|chart|generator|template|checklist|quiz|printable|pdf|app)\b"),
    ("examples", r"\b(ideas|examples|types|kinds|list|names|varieties)\b"),
    ("for_audience", r"\bfor (a |an |the )?(?!sale\b|free\b)[a-z]"),
))
# Words in the stored text that show the page speaks to that kind of sub-question at all.
CUES = {
    "when": re.compile(r"\b(when|season|spring|summer|autumn|fall|winter|months?|weeks?|days?|years?|time)\b", re.I),
    "cost": re.compile(r"[$€£]\s?\d|\b(price|prices|cost|costs|budget|cheap|expensive|free|dollars?|euros?|pounds?)\b", re.I),
    "how": re.compile(r"\b(how|steps?|first|then|next|start by|until)\b", re.I),
    "why": re.compile(r"\b(why|because|reasons?|causes?|due to|so that)\b", re.I),
    "troubleshoot": re.compile(r"\b(fix|causes?|because|signs?|problems?|if)\b", re.I),
}
SELF_REF = re.compile(r"^(this (article|post|guide|page|section) (covers|explains|discusses|is about|will)|in this (article|post|guide)|"
                      r"read (on|the full|our|more)|see (below|above|our)|click|check out|learn more|great question|it depends\.?$)", re.I)
# Words (lower case, whole words) that show an open tracker action on the same page asks for the same change.
TRACKED = {
    "ai_access": ("gptbot", "ai crawler", "ai crawlers", "restore http 200"),
    "lead": ("intro", "opening sentence", "opening sentences", "direct answer"),
    "faq": ("faq answer", "faq answers"),
    "first_hand": ("first-hand", "tested", "photographed", "own use", "own photos"),
    "byline": ("byline", "author page", "author bio"),
}
# A lead that is not the page's answer: an internal or editorial note left in the copy, or a product box or disclosure
# before any answer (the visitor and an answer engine read that first). Heuristic, on the first 70 words.
INTERNAL_NOTE = re.compile(r"this (page|post|article|guide) now serves|should (now )?point here|\bcanonical\b|internal note|"
                           r"editor'?s note|\bTODO\b|complete rewrite|count-accurate", re.I)
BOX_LEAD = re.compile(r"^\W*(quick picks?|helpful picks|top picks|our (top )?picks|featured in\b|transparency:|(affiliate )?disclosure:|"
                      r"affiliate disclosure|as an amazon associate|this (post|article|page) (may )?contains? affiliate)", re.I)
VIS_PAGES = 20               # ai_visibility pages listed
VIS_SOURCES = 10
HEURISTIC_EVIDENCE = ("heuristic: signals the crawler detected in the page HTML (first-person testing statements, own "
                      "and camera photos, byline, numbers or tables, dates; methodology on best/vs/review pages). Not "
                      "detected is not proof of absence, and none of these is a Google ranking factor.")
HEURISTIC_EXTRACT = ("extractability heuristic, not a ranking factor: can an answer engine lift a self-contained answer "
                     "from the lead (first 70 words) and the visible FAQ answers. Google's AI features need no special "
                     "markup; nothing here asks for FAQ or other schema.")


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _age(day_str, today: date) -> int | None:
    try:
        return (today - date.fromisoformat(str(day_str)[:10])).days
    except (TypeError, ValueError):
        return None


def _path(url: str) -> str:
    if "//" in url:
        return urlsplit(url).path or "/"
    return "/" + url.split("/", 1)[1] if "/" in url else "/"


def _src(status: str, **kw) -> dict:
    return {"status": status, **{k: v for k, v in kw.items() if v is not None}}


def _stem(w: str) -> str:
    for suf in ("ing", "ed"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[:-len(suf)]
    return w


def terms(text: str) -> list[str]:
    """score.key_terms plus a light -ing/-ed stem, so "growing" meets "grow". Used the same way on both sides."""
    return list(dict.fromkeys(_stem(t) for t in key_terms(text or "")))


def added_terms(query: str, known: set[str]) -> list[str]:
    """The terms a query adds to `known`: not generic, and not a split compound of a known term ("house plants" is
    "houseplant")."""
    qt = terms(query)
    joined = set()
    for a, b in zip(qt, qt[1:]):
        if _stem((a + b).rstrip("s")) in known:
            joined |= {a, b}
    return [t for t in qt if t not in known and t not in joined and t not in GENERIC]


def intent_of(query: str, core: set[str] | frozenset = frozenset()) -> str:
    """A query's sub-intent: the first modifier that matches. "for X" is an audience or use only when X is not
    the page's own topic ("lowest temp for philodendron" on a philodendron page is not an audience)."""
    q = " ".join(query.lower().split())
    for name, rx in INTENTS:
        if not rx.search(q):
            continue
        if name == "for_audience":
            m = re.search(r"\bfor (?:a |an |the )?([a-z][a-z-]*(?: [a-z][a-z-]*)?)", q)
            if not m or not added_terms(m.group(1), set(core)):
                continue
        return name
    return "core"


def direct_answer(text: str) -> bool:
    """Does a visible answer (an FAQ answer under its question) answer first? Its question heading gives the
    context, so only clear non-answers fail: empty, filler, a pointer elsewhere ("This article covers ...", "Read
    the full guide"), or a first sentence over 45 words."""
    t = " ".join((text or "").split())
    if not t or FLUFF.match(t) or SELF_REF.match(t):
        return False
    first = re.split(r"(?<=[.!?])\s", t, maxsplit=1)[0]
    return len(first.split()) <= 45


def is_cached(answer: dict) -> bool:
    return any(answer.get(k) for k in CACHE_FLAGS)


def stored_text(row: dict | None) -> tuple[str, str]:
    """(the page text the engine keeps, what it is). The crawler keeps the title, H1, the lead (~100 words) and the
    visible FAQ; headings only when a newer crawler stores them. Empty text: coverage unknown."""
    if not isinstance(row, dict):
        return "", "unknown"
    heads = []
    for h in row.get("headings") or []:
        heads.append(h if isinstance(h, str) else (str(h[1]) if isinstance(h, (list, tuple)) and len(h) > 1 else ""))
    faq = [f"{p.get('q', '')} {p.get('a', '')}" for p in row.get("faq_pairs") or [] if isinstance(p, dict)]
    text = " ".join(str(x) for x in [row.get("title"), row.get("h1"), row.get("intro"), *faq, *heads] if x)
    if not text.strip():
        return "", "unknown"
    return text, ("headings, title, H1, lead and FAQ" if any(heads) else "title, H1, lead (first ~100 words) and FAQ")


def seen_in(query: str, intent: str, core: set[str], hay_terms: set[str], hay: str) -> bool:
    """A sub-question is seen when every term it adds to the page's own topic appears in the stored text, and the
    text speaks to its kind of question (a time for "when", a price for "cost", ...). A head-term variant adds no
    term and is seen. Heuristic."""
    if added_terms(query, set(core) | set(hay_terms)):
        return False
    cue = CUES.get(intent)
    return not cue or bool(cue.search(hay))


# ---------------- inputs ----------------

def _read(*parts: str):
    p = store.data(*parts)
    if p.suffix in (".yaml", ".yml"):
        try:
            return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else None
        except (OSError, yaml.YAMLError):
            return None
    return store.read_json(p, None)


def _page_metrics(sd) -> dict[str, dict]:
    """norm url -> measured clicks and impressions, Google and Bing apart and together (their own windows)."""
    out: dict[str, dict] = {}
    for engine, table in (("google", sd.pages), ("bing", sd.bing_pages)):
        for k, r in table.items():
            m = out.setdefault(k, {"url": r.get("url") or f"https://{k}/", "clicks": 0.0, "impressions": 0.0,
                                   "google_impressions": 0.0, "bing_impressions": 0.0})
            m["clicks"] += _num(r.get("clicks"))
            m["impressions"] += _num(r.get("impressions"))
            m[f"{engine}_impressions"] += _num(r.get("impressions"))
            if engine == "google" and r.get("url"):
                m["url"] = r["url"]
    for m in out.values():
        m["value"] = m["clicks"] + m["impressions"] / 40      # the engine's demand measure (searchdata.page_value)
    return out


def _page_queries(sd, site: Site) -> dict[str, dict[str, dict]]:
    """norm url -> query -> Google and Bing impressions. Brand queries are left out (navigational)."""
    pat = brand_pattern(site)

    def brand(q: str) -> bool:
        for ex in site.brand_exclusions:
            q = re.sub(re.escape(ex), " ", q, flags=re.I)
        return bool(pat.search(q))

    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for engine, rows in (("google", sd.queries), ("bing", sd.bing_page_queries)):
        for r in rows:
            q = " ".join(str(r.get("query") or "").lower().split())
            k = norm_url(str(r.get("page") or ""))
            if not q or not k or brand(q) or OPERATOR.search(q):
                continue
            e = out[k].setdefault(q, {"q": q, "impressions": 0.0, "google": 0.0, "bing": 0.0, "clicks": 0.0, "position": None})
            imp = _num(r.get("impressions"))
            e[engine] += imp
            e["impressions"] += imp
            e["clicks"] += _num(r.get("clicks"))
            pos = _num(r.get("position"))
            if pos and (e["position"] is None or pos < e["position"]):
                e["position"] = round(pos, 1)
    return out


def _answers(domain: str, day: date) -> tuple[list[dict], dict]:
    rows = load_answers(domain, day - timedelta(days=ANSWER_DAYS), day)
    fresh = [a for a in rows if not a.get("error") and not is_cached(a)]
    stats = {"rows": len(rows), "fresh": len(fresh), "cached_excluded": sum(1 for a in rows if not a.get("error") and is_cached(a)),
             "errors": sum(1 for a in rows if a.get("error"))}
    return fresh, stats


def _existing(open_rows: list[dict], page: str = "", words: tuple = (), text: str = "") -> int | None:
    """An open tracker action already covering this change: on the same page (when the change has one) and worded as
    the same change (`text` in it, or one of `words` as a word). The source family alone is no match: a crawler
    action about a page's JSON-LD does not cover GPTBot's access to it."""
    for r in open_rows:
        act = str(r.get("action", "")).lower()
        if page and norm_url(str(r.get("link") or "")) != page:
            continue
        if (text and text.lower() in act) or any(re.search(rf"\b{re.escape(w)}\b", act) for w in words):
            return r.get("id")
    return None


def _untracked(open_rows: list[dict], page: str, asks: list[str]) -> tuple[list[str], list]:
    """(the asks no open action on the page is worded for, the ids of the open actions that cover the others)."""
    left, ids = [], []
    for a in asks:
        found = _existing(open_rows, page, words=TRACKED[a])
        if found is None:
            left.append(a)
        else:
            ids.append(found)
    return left, ids


# ---------------- sections ----------------

def ai_pages(site: Site, sd) -> tuple[dict[str, dict], int]:
    """norm url -> AI-assistant sessions per landing page (GA4), and the sessions with no landing page."""
    pages: dict[str, dict] = {}
    unattributed = 0
    for r in sd.ai_referrals:
        if not searchdata.is_ai_row(r):
            continue
        landing = str(r.get("landing") or "").strip()
        sessions = int(_num(r.get("sessions")))
        if not landing or landing.startswith("(not set)"):
            unattributed += sessions
            continue
        url = landing if landing.startswith("http") else site.abs(landing)
        p = pages.setdefault(norm_url(url), {"url": url, "sessions": 0, "key_events": 0, "assistant_channel": 0,
                                             "sources": Counter(), "first": "", "last": ""})
        p["sessions"] += sessions
        p["key_events"] += int(_num(r.get("key_events")))
        p["assistant_channel"] += sessions if (r.get("channel") or "").strip() == searchdata.GA4_AI_CHANNEL else 0
        p["sources"][str(r.get("source") or "")] += sessions
        d = str(r.get("date") or "")
        p["first"] = min(p["first"] or d, d)
        p["last"] = max(p["last"], d)
    return pages, unattributed


def citation_evidence(site: Site, sd, metrics: dict, pages: dict, unattributed: int, fresh: list[dict], ans_stats: dict) -> dict:
    """Measured only when ai_referrals.csv (the GA4 pull's per-landing-page file) exists, as the dashboard reads it
    (site._ai_windows): meta.json's ga4 entry can be a sibling copy that brought only ga4_sources.csv."""
    ga4 = sd.meta.get("ga4") if isinstance(sd.meta.get("ga4"), dict) else {}
    api = ga4.get("source") == "api"     # the pull's own window; a sibling copy's dates describe its source totals
    rows = [r for r in sd.ai_referrals if searchdata.is_ai_row(r)]
    ranked = sorted(pages.items(), key=lambda kv: (-kv[1]["sessions"], kv[0]))
    out_pages = []
    for k, p in ranked[:LIST_CAP]:
        ix = sd.index.get(k) or {}
        out_pages.append({**{x: p[x] for x in ("url", "sessions", "key_events", "assistant_channel", "first", "last")},
                          "sources": dict(p["sources"].most_common(4)),
                          "google_index": ix.get("coverage") or None})
    dates = sorted(str(r.get("date")) for r in rows if r.get("date"))
    if searchdata.folder(site.domain).joinpath("ai_referrals.csv").exists():
        status, source = "measured", "GA4 sessions: the AI Assistant channel or a known AI source (ai_referrals.csv)"
        total = sum(p["sessions"] for p in pages.values()) + unattributed     # 0: GA4 read, no AI-assistant session
        if api and ga4.get("start") and ga4.get("end"):
            period, basis = {"start": ga4["start"], "end": ga4["end"]}, "the GA4 pull's window"
        else:
            period = {"start": dates[0] if dates else None, "end": dates[-1] if dates else None}
            basis = "first and last day with an AI-assistant session (the pull's window is not recorded)"
    elif sd.ga4_sources:
        status, source = "site_total_only", "GA4 source totals: the AI Assistant channel or a known AI source (ga4_sources.csv)"
        total = sum(int(_num(r.get("sessions"))) for r in sd.ga4_sources if searchdata.is_ai_row(r))
        period = {"start": None, "end": None} if api else {"start": ga4.get("start"), "end": ga4.get("end")}
        basis = "the GA4 copy's window" if period["start"] else "unknown"
    else:
        status, source, total, period, basis = "missing", "GA4 (ai_referrals.csv or ga4_sources.csv)", None, {"start": None, "end": None}, "unknown"
    res = {"status": status, "source": source, "period": period, "period_basis": basis,
           "sessions": total, "pages_with_sessions": len(pages), "unattributed_sessions": unattributed,
           "pages": out_pages, "pages_more": max(0, len(pages) - LIST_CAP)}
    if status == "missing":
        res["reason"] = ("no GA4 file for this site (ai_referrals.csv from sites.yaml ga4_properties, or a sibling's "
                         "ga4_sources.csv): AI-assistant visits are not measured")
    elif status == "site_total_only":
        res["reason"] = "only GA4 source totals are available: landing pages are unknown"
    inspected = [sd.index[k] for k in pages if k in sd.index]
    res["google_index"] = {"note": "AI-assistant landing pages by Google's URL Inspection verdict (as of each inspection date)",
                           "inspected": len(inspected), "not_indexed": sum(1 for ix in inspected if str(ix.get("verdict") or "").upper() != "PASS"),
                           "not_inspected": len(pages) - len(inspected)}
    if status == "measured":
        without = [(k, m) for k, m in sorted(metrics.items(), key=lambda kv: (-kv[1]["value"], kv[0])) if k not in pages and m["value"] > 0]
        res["top_search_pages_without"] = {
            "note": "search pages with no AI-assistant session measured in the period (not proof that no AI answer cites them)",
            "count": len(without), "pages": [{"url": m["url"], "clicks": round(m["clicks"]), "impressions": round(m["impressions"])}
                                             for _, m in without[:8]]}
    # tracked AI answers (the answer tracker), fresh only
    cites: dict[str, dict] = {}
    for a in fresh:
        for c in a.get("citations") or []:
            u = str(c.get("url") or "") if isinstance(c, dict) else ""
            if u and site.owns(u):
                e = cites.setdefault(norm_url(u), {"url": u, "cites": 0, "questions": set()})
                e["cites"] += 1
                e["questions"].add(str(a.get("question") or ""))
    tracker = {"status": "measured" if fresh else "missing", "days": ANSWER_DAYS, **ans_stats,
               "cited_answers": sum(1 for a in fresh if any(site.owns(str(c.get("url") or "")) for c in a.get("citations") or [] if isinstance(c, dict))),
               "cited_pages": [{"url": e["url"], "cites": e["cites"], "questions": sorted(q for q in e["questions"] if q)[:3]}
                               for e in sorted(cites.values(), key=lambda e: -e["cites"])[:LIST_CAP]]}
    if not fresh:
        tracker["reason"] = ("no fresh tracked AI answers in 30 days: AI citations are not measured here (GA4 AI-assistant "
                             "sessions and Bing's AI Performance export are); cached answers are never counted as citations")
    res["tracker"] = tracker
    return res


def query_fanout(site: Site, metrics: dict, queries: dict, audit_rows: dict, open_rows: list[dict]) -> dict:
    top = [k for k, m in sorted(metrics.items(), key=lambda kv: (-kv[1]["impressions"], kv[0])) if len(queries.get(k, {})) >= 2][:TOP_PAGES]
    pages = []
    for k in top:
        row = audit_rows.get(k)
        hay, basis = stored_text(row)
        hay_terms = set(terms(hay))
        core = set(terms(" ".join(str(x) for x in ((row or {}).get("title"), (row or {}).get("h1")) if x) or k.replace("-", " ")))
        intents: dict[str, dict] = {}
        subs, unknown = [], []
        for e in sorted(queries[k].values(), key=lambda e: (-e["impressions"], e["q"])):
            it = intent_of(e["q"], core)
            g = intents.setdefault(it, {"queries": 0, "impressions": 0})
            g["queries"] += 1
            g["impressions"] += round(e["impressions"])
            if it in ("core", "near_me"):     # the head term is the page itself; a page cannot be near anyone
                continue
            if not hay:                        # no stored text: neither seen nor not seen
                unknown.append(round(e["impressions"]))
                continue
            if seen_in(e["q"], it, core, hay_terms, hay):
                continue
            sub = {"q": e["q"], "intent": it, "impressions": round(e["impressions"]), "position": e["position"], "seen": False}
            existing = _existing(open_rows, k, text=e["q"])
            subs.append(sub | ({"existing_action": existing} if existing else {}))
        seen_n = sum(g["queries"] for it, g in intents.items() if it not in ("core", "near_me")) - len(subs) - len(unknown)
        m = metrics[k]
        # not_seen is the full list here: build_actions reads it before the file is cut to SUB_CAP (cut_for_file)
        pages.append({"url": (row or {}).get("url") or m["url"], "impressions": round(m["impressions"]), "clicks": round(m["clicks"]),
                      "queries": len(queries[k]), "intents": dict(sorted(intents.items(), key=lambda kv: -kv[1]["impressions"])),
                      "coverage": "unknown" if basis == "unknown" else ("headings+lead+faq" if basis.startswith("headings") else "lead+faq"),
                      "coverage_confidence": None if basis == "unknown" else ("medium" if basis.startswith("headings") else "low"),
                      "seen": seen_n, "not_seen": subs, "not_seen_total": len(subs),
                      "not_seen_impressions": sum(s["impressions"] for s in subs),
                      "unknown_total": len(unknown), "unknown_impressions": sum(unknown)})
    return {"status": "measured" if pages else "missing",
            "method": ("heuristic grouping of measured Search Console and Bing queries by modifier; a sub-question is 'seen' "
                       "when its added terms and kind (time, price, reason...) appear in the stored page text"),
            "note": ("the page body is not stored: 'seen: false' means not in the title, H1, lead or FAQ, so check the page "
                     "before writing; 'unknown_total' counts the sub-questions of a page with no stored text (coverage "
                     "unknown), kept out of not_seen. Answer a sub-question on the page that already gets it, never on a "
                     "new page per query."),
            "impressions_basis": "Google (Search Console window) + Bing (its 4-week window) impressions per query",
            "pages": pages, **({} if pages else {"reason": "no page has two or more non-brand queries in Search Console or Bing"})}


def panel_questions(site: Site, audit_rows: dict) -> list[dict]:
    reg = _read("panel", f"{site.domain}.yaml")
    questions = (reg.get("questions") or []) if isinstance(reg, dict) else []
    pages = {k: r for k, r in audit_rows.items() if isinstance(r, dict) and r.get("kind") in ("article", "page") and r.get("status") == 200}
    out = []
    for q in questions:
        if not isinstance(q, dict) or q.get("monitor") != "buyer" or not q.get("text"):   # category questions ask for sites, not a page
            continue
        row = best_owned_page(pages, str(q["text"]))
        out.append({"id": q.get("id"), "q": q["text"], "monitor": q["monitor"], "page": row["url"] if row else None,
                    "lead": partly(row.get("intro", ""), str(q["text"])) if row else None})
    return out[:LIST_CAP]


def competitor_gaps(site: Site, queries: dict, metrics: dict, fresh_answers: int, day: date) -> dict:
    cmp_ = _read("comparison", f"{site.domain}.json")
    tg = _read("targets", f"{site.domain}.json")
    comps = [c for c in (cmp_ or {}).get("competitors") or [] if isinstance(c, dict)] if isinstance(cmp_, dict) else []
    rows = [r for r in (tg or {}).get("rows") or [] if isinstance(r, dict)] if isinstance(tg, dict) else []
    res: dict = {"status": "measured" if comps or rows else "missing"}
    if comps:
        gaps = [c for c in comps if c.get("status") != "HAS PAGE + CITED"]
        res["comparison"] = {"updated": cmp_.get("updated"), "age_days": _age(cmp_.get("updated"), day), "competitors": len(comps),
                             "gaps": [{k: c.get(k) for k in ("name", "named", "absent", "we_named", "page", "cited30", "status", "used_by_owner")}
                                      | {"sources": (c.get("sources") or [])[:3]} for c in gaps[:8]], "gaps_more": max(0, len(gaps) - 8)}
    if rows:
        rows.sort(key=lambda r: (str(r.get("priority") or "P9"), -_num(r.get("score"))))
        res["citation_targets"] = {"rows": len(rows), "top": [{k: r.get(k) for k in ("url", "domain", "cites", "type", "feasibility", "priority")}
                                                             for r in rows[:5]]}
    if not comps and not rows:
        res["reason"] = ("no comparison-monitor or citation-hunt output for this site; both are built from tracked AI answers"
                         + (" and none were collected in 30 days" if not fresh_answers else ""))
    demand = []
    for k, qs in queries.items():
        for e in qs.values():
            if intent_of(e["q"]) == "vs":
                demand.append({"q": e["q"], "page": metrics.get(k, {}).get("url") or f"https://{k}/", "impressions": round(e["impressions"]),
                               "position": e["position"]})
    demand.sort(key=lambda d: (-d["impressions"], d["q"]))
    res["comparison_queries"] = {"source": "Search Console + Bing queries with a vs/alternatives modifier: demand, not AI evidence",
                                 "count": len(demand), "top": demand[:5]}
    return res


def entity_consistency(site: Site, day: date) -> dict:
    ent = _read("entity", f"{site.domain}.json")
    if not isinstance(ent, dict) or not ent:
        return {"status": "missing", "reason": "the entity audit has not run for this site"}
    conflicts = [c for c in ent.get("conflicts") or [] if isinstance(c, dict)]
    variants = ent.get("variants") if isinstance(ent.get("variants"), dict) else {}
    canon = ent.get("canonical") if isinstance(ent.get("canonical"), dict) else {}
    return {"status": "measured", "updated": ent.get("updated"), "age_days": _age(ent.get("updated"), day),
            "surfaces": ent.get("surfaces"), "conflicts": len(conflicts),
            "by_owner": dict(Counter(str(c.get("owner") or "unassigned") for c in conflicts)),
            "items": [{"surface": c.get("surface"), "field": c.get("field"), "theirs": str(c.get("theirs") or "")[:100],
                       "canonical": str(c.get("canonical") or "")[:100], "owner": c.get("owner"), "url": c.get("url")} for c in conflicts[:6]],
            "items_more": max(0, len(conflicts) - 6),
            "variants": dict(sorted(variants.items(), key=lambda kv: -_num(kv[1]))[:3]), "variant_uses": int(sum(_num(v) for v in variants.values())),
            "canonical_description": "description" in canon, "unchecked": len(ent.get("unchecked") or []),
            "note": str(ent.get("note") or "")[:200]}


def evidence_signals(row: dict) -> tuple[dict, list[str], list[str]]:
    """(signals, missing, unknown) for one audit row. Unknown: an older audit row without the field."""
    intent = row.get("intent")
    sig = {"first_hand": row.get("first_hand"), "own_images": row.get("images_own"), "camera_images": row.get("images_camera"),
           "author": bool(row.get("author")), "numbers_or_tables": bool(_num(row.get("tables")) or _num(row.get("stats")) >= 3),
           "dates": bool(row.get("published") or row.get("modified"))}
    if intent in REVIEW_INTENTS:
        sig["methodology"] = row.get("methodology")
    missing, unknown = [], []
    for k in ("first_hand", "own_images"):
        if sig[k] is None:
            unknown.append(k)
        elif not _num(sig[k]) and not (k == "first_hand" and _num(sig["camera_images"])):
            missing.append(k)
    for k in ("author", "numbers_or_tables", "dates"):
        if not sig[k]:
            missing.append(k)
    if "methodology" in sig and sig["methodology"] is None:
        unknown.append("methodology")
    elif "methodology" in sig and not sig["methodology"]:
        missing.append("methodology")
    return sig, missing, unknown


def original_evidence(rows: list[tuple[str, dict]], ai: dict, metrics: dict, exposed: set[str]) -> dict:
    """Articles with no first-hand signal or no byline. `known` / `listed_known` count only the articles whose
    first-hand fields the crawler recorded (older audit rows lack them): the headline ratio uses those."""
    listed, checked, unknown_n, fh_unknown, listed_known, no_byline = [], 0, 0, 0, 0, 0
    for k, row in rows:
        if row.get("kind") != "article":
            continue
        checked += 1
        sig, missing, unknown = evidence_signals(row)
        unknown_n += bool(unknown)
        known = not {"first_hand", "own_images"} & set(unknown)
        fh_unknown += not known
        no_first_hand = "first_hand" in missing and "own_images" in missing
        no_byline += "author" in missing
        if not (no_first_hand or "author" in missing):
            continue
        listed_known += known
        m = metrics.get(k, {})
        listed.append({"url": row.get("url"), "intent": row.get("intent"), "ai_sessions": ai.get(k, 0),
                       "clicks": round(m.get("clicks", 0)), "impressions": round(m.get("impressions", 0)),
                       "missing": missing, "unknown": unknown, "no_first_hand": no_first_hand, "in_quality_exposed": k in exposed})
    # pages is the full list here: build_actions reads it before the file is cut to LIST_CAP (cut_for_file)
    return {"label": HEURISTIC_EVIDENCE, "checked": checked, "listed": len(listed), "unknown_rows": unknown_n,
            "known": checked - fh_unknown, "listed_known": listed_known, "first_hand_unknown": fh_unknown,
            "no_byline": no_byline, "pages": listed}


def page_question(k: str, row: dict, queries: dict) -> tuple[str, str]:
    """(the question the lead should answer, where it comes from): the page's top non-brand search query (Google or
    Bing), else a question-shaped H1, else the H1 or title ("title": not a question anyone was measured asking)."""
    qs = queries.get(k) or {}
    top = max(qs.values(), key=lambda e: (e["impressions"], e["clicks"], e["q"])) if qs else None
    if top and top["impressions"] >= QUESTION_MIN_IMPRESSIONS and len(top["q"].split()) <= QUESTION_MAX_WORDS:
        return top["q"], "query"
    h1 = str(row.get("h1") or "").strip()
    if h1 and QUESTION.search(h1):
        return h1, "h1"
    return str(row.get("question") or h1 or row.get("title") or ""), "title"


def lead_issue(row: dict) -> tuple[str, str] | None:
    """(code, detail) when the stored lead is not the page's answer: "internal_note" (an editorial or internal note in
    its first 70 words) or "box_first" (it opens with a product box or an affiliate disclosure, or the audit found a
    product box above the first paragraph). Heuristic."""
    head = " ".join(str(row.get("intro") or "").split()[:70])
    m = INTERNAL_NOTE.search(head)
    if m:      # the sentence holding the note, so the owner can find it
        start = max(head.rfind(". ", 0, m.start()) + 2, 0) if head.rfind(". ", 0, m.start()) >= 0 else 0
        stop = head.find(". ", m.end())
        return "internal_note", head[start:stop + 1 if stop >= 0 else len(head)][:140]
    codes = {i.get("code") for i in row.get("issues") or [] if isinstance(i, dict)}
    if head and (BOX_LEAD.match(head) or DISCLOSURE.search(" ".join(head.split()[:15]))):
        return "box_first", " ".join(head.split()[:6])
    if "answer_below_product_box" in codes:
        return "box_first", "a product box above the first paragraph"
    return None


def lead_answers_first(k: str, row: dict, queries: dict) -> bool | None:
    """Does the stored lead answer the page's question first (the extractability heuristic)? None: no stored lead."""
    intro = str(row.get("intro") or "")
    if not intro.strip():
        return None
    if lead_issue(row):
        return False
    question, _ = page_question(k, row, queries)
    return partly(intro, question) == "yes" if question else None


def answer_extraction(rows: list[tuple[str, dict]], queries: dict, drafts: dict) -> dict:
    out, counts = [], Counter()
    for k, row in rows:
        if row.get("kind") not in ("article", "page"):
            continue
        question, source = page_question(k, row, queries)
        intro = str(row.get("intro") or "")
        lead = partly(intro, question) if question else "unknown"
        issue = lead_issue(row)
        counts[lead] += 1
        if source != "title":
            counts[f"measured_{lead}"] += 1
        if issue:
            counts[f"issue_{issue[0]}"] += 1
        faq = [p for p in row.get("faq_pairs") or [] if isinstance(p, dict) and p.get("q")]
        weak = [str(p["q"]) for p in faq if not direct_answer(str(p.get("a") or ""))]
        counts["faq_weak_pages"] += bool(weak)
        if lead == "yes" and not weak and not issue:
            continue
        out.append({"url": row.get("url"), "question": question, "question_source": source, "lead": lead,
                    "why": answers_first(intro, question)[1] if question else "no question",
                    "lead_issue": issue[0] if issue else None, "lead_issue_detail": issue[1] if issue else None,
                    "faq_pairs": len(faq), "faq_weak": weak[:3], "faq_weak_total": len(weak),
                    "draft": bool((drafts.get(k) or {}).get("intro")) if isinstance(drafts, dict) else False})
    # pages is the full list here: build_actions reads it before the file is cut to LIST_CAP (cut_for_file)
    return {"label": HEURISTIC_EXTRACT, "checked": sum(counts[x] for x in ("yes", "partly", "no", "unknown")),
            "lead": {x: counts[x] for x in ("yes", "partly", "no", "unknown")},
            # leads judged against a measured question (top search query or a question-shaped H1), not a title
            "lead_measured": {x: counts[f"measured_{x}"] for x in ("yes", "partly", "no")}, "faq_weak_pages": counts["faq_weak_pages"],
            # heuristic: an internal/editorial note in the first 70 words, or a product box or disclosure before the answer
            "lead_issues": {"internal_note": counts["issue_internal_note"], "box_first": counts["issue_box_first"]},
            "pages": out}


def ai_access(site: Site, norms: list[str], audit_rows: dict) -> dict:
    """Can the AI crawler read the important pages (crawler rows: GPTBot next to Googlebot)? A problem is a real block
    (crawler.blocked: 401/403/429/503 or a challenge) that Googlebot does not share, or an empty shell while Googlebot
    gets 200 with the full page. A timeout, a 404/5xx or a refusal Googlebot gets too is not a GPTBot access problem:
    those are counted as unconfirmed."""
    rows = _read("crawl", f"{site.domain}-rows.json")
    base = _read("crawl", f"{site.domain}.json")
    if not isinstance(rows, dict) or not rows:
        return {"status": "missing", "reason": "no crawler rows for this site yet"}
    by: dict[str, dict] = defaultdict(dict)
    for key, r in rows.items():
        if isinstance(r, dict) and "|" in key:
            u, bot = key.rsplit("|", 1)
            by[norm_url(u)][bot] = r
    problems, checked, ok = [], 0, 0
    for k in norms:
        gpt, goo = by.get(k, {}).get("GPTBot"), by.get(k, {}).get("Googlebot") or {}
        if not gpt:
            continue
        checked += 1
        refused = crawler_blocked(gpt) and not crawler_blocked(goo)
        shell = gpt.get("status") == 200 and bool(gpt.get("shell")) and goo.get("status") == 200 and not goo.get("shell")
        if refused or shell:
            problems.append({"url": (audit_rows.get(k) or {}).get("url") or f"https://{k}/", "bot": "GPTBot", "status": gpt.get("status"),
                             "challenge": bool(gpt.get("challenge")), "shell": shell, "googlebot_status": goo.get("status")})
        elif gpt.get("status") == 200 and (not gpt.get("shell") or (goo.get("status") == 200 and goo.get("shell"))):
            ok += 1             # served as Googlebot is (a shell for both is no AI-access problem)
    # problems is the full list here: build_actions reads it before the file is cut to LIST_CAP (cut_for_file)
    return {"status": "measured", "checked": checked, "ok": ok, "unconfirmed": checked - ok - len(problems), "problems": problems,
            "note": ("problem: GPTBot refused or challenged while Googlebot is not, or an empty shell while Googlebot gets the "
                     "full page; unconfirmed: a timeout, an error, a refusal Googlebot gets too, or a shell with no "
                     "Googlebot page to compare"),
            "robots_blocked_ai": list((base or {}).get("blocked_ai") or []) if isinstance(base, dict) else [],
            "crawled": (base or {}).get("updated") if isinstance(base, dict) else None}


def bing_grounding(bing: dict, queries: dict, metrics: dict) -> dict:
    """Bing's grounding queries (the AI Performance export) joined to the query fan-out: the page whose Search Console
    or Bing queries already hold each one."""
    if bing.get("status") != "measured" or not bing.get("queries"):
        return {"status": "missing", "queries": [],
                "reason": bing.get("reason") or "the Bing AI Performance export has no grounding-query file"}
    where: dict[str, str] = {}
    for k, qs in queries.items():
        for q, e in qs.items():
            if q not in where or e["impressions"] > queries[where[q]][q]["impressions"]:
                where[q] = k
    out = []
    for g in bing["queries"][:VIS_SOURCES]:
        k = where.get(g["query"])
        out.append({"query": g["query"], "citations": g["citations"],
                    "page": (metrics.get(k) or {}).get("url") or (f"https://{k}/" if k else None)})
    return {"status": "measured", "period": bing.get("period"), "queries": out,
            "matched": sum(1 for g in out if g["page"]), "total": len(bing["queries"])}


def ai_visibility(site: Site, day: date, important: list[tuple[str, dict]], queries: dict, facts: "aivis.PageFacts",
                  bing: dict, hold: tuple[bool, str]) -> dict:
    """data/geo/<domain>.json `ai_visibility` (docs/engine-contracts.md B): GA4 AI-assistant sessions for the last
    PERIOD_DAYS of GA4 data and the period before it when the history holds it, the landing pages joined to Google's
    URL Inspection verdict, AI crawler access and the answer-first heuristic, how many important pages are eligible
    (indexed, readable by AI search fetchers, answer-first), Bing's AI citations (owner's export) and the lost AI
    landing pages (none listed while an update holds evaluation)."""
    rows, cov = searchdata.ai_stream(site.domain)
    rows = aivis.ai_rows(rows)
    end = aivis._d(cov.get("end"))
    start = aivis._d(cov.get("start"))
    bing_cites = bing_ai.page_citations(bing) if bing.get("status") == "measured" and bing.get("pages") else None
    elig = idx_crawl = lead_first = 0
    for k, row in important:
        open_ = facts.google(k)[0] == "indexed" and facts.crawlers(k, str(row.get("url") or f"https://{k}/"))[0] is True
        first = lead_answers_first(k, row, queries) is True
        idx_crawl += open_          # v20 (C29.G): index eligibility + crawl access, the facts Google and crawlers decide
        lead_first += first         # the engine's on-page heuristic, reported apart: not a Google requirement
        elig += open_ and first
    vis = {"status": "missing", "period": None, "prior": None, "sessions": None, "prior_sessions": None, "by_source": [],
           "pages": [], "eligible": {"checked": len(important), "eligible": elig, "index_and_crawl": idx_crawl,
                                     "answer_first": lead_first},
           "bing_ai": {"status": bing.get("status", "missing"), "period": bing.get("period"), "citations": bing.get("citations"),
                       "pages": [{"url": p["url"], "citations": p["citations"]} for p in (bing.get("pages") or [])[:VIS_SOURCES]],
                       "queries": [{"query": q["query"], "citations": q["citations"]} for q in (bing.get("queries") or [])[:VIS_SOURCES]]},
           "losses": [], "losses_status": "missing", "losses_reason": "no GA4 AI-referral rows for this site",
           "updated": str(day)}
    if cov.get("source") is None or not end or not start:
        return vis
    span = aivis.window(cov)
    if span is None:   # GA4 history shorter than the 28-day period: a "28 days" count would be a shorter one, so missing
        have = (end - start).days + 1
        vis["reason"] = f"GA4 history covers {have} of the {aivis.PERIOD_DAYS} days the period needs"
        vis["losses_reason"] = vis["reason"]
        return vis
    prior = aivis.window(cov, back=aivis.PERIOD_DAYS)
    sessions = aivis.sessions_in(rows, span)
    vis.update(status="measured" if sessions >= aivis.TOO_FEW else "too_few",
               period={"start": str(span[0]), "end": str(span[1])},
               prior={"start": str(prior[0]), "end": str(prior[1])} if prior else None,
               sessions=sessions, prior_sessions=aivis.sessions_in(rows, prior))
    by_src, by_src_prior = Counter(), Counter()
    for r in rows:
        d = str(r.get("date"))
        if str(span[0]) <= d <= str(span[1]):
            by_src[str(r.get("source") or "")] += aivis._n(r.get("sessions"))
        elif prior and str(prior[0]) <= d <= str(prior[1]):
            by_src_prior[str(r.get("source") or "")] += aivis._n(r.get("sessions"))
    vis["by_source"] = [{"source": s, "sessions": n, "prior": by_src_prior.get(s, 0) if prior else None}
                        for s, n in sorted(by_src.items(), key=lambda kv: (-kv[1], kv[0]))[:VIS_SOURCES] if n]
    land = aivis.per_landing(site, rows, span)
    pages = []
    for k, p in sorted(land.items(), key=lambda kv: (-kv[1]["sessions"], kv[0]))[:VIS_PAGES]:
        state, verdict, _ = facts.google(k)
        row = facts.audit.get(k)
        pages.append({"url": p["url"], "sessions": p["sessions"], "sources": [s for s, _ in p["sources"].most_common(4)],
                      "google_index": state, "google_verdict": verdict,
                      "bing_ai_citations": bing_cites.get(k, 0) if bing_cites is not None else None,
                      "answer_first": lead_answers_first(k, row, queries) if isinstance(row, dict) else None,
                      "crawlers_ok": facts.crawlers(k, p["url"])[0]})
    vis["pages"] = pages
    held, why = hold
    lost = aivis.landing_losses(site, rows, cov)
    # beside the contract's list, whether it could be judged: [] alone would read as "nothing lost"
    vis["losses_status"] = "held" if held else lost["status"]
    vis["losses_reason"] = why if held else lost.get("reason")
    if lost["status"] == "evaluated" and not held:
        vis["losses"] = [{"url": x["url"], "prior": x["prior"], "recent": x["recent"],
                          "note": f"{x['prior']} AI sessions {lost['prior']['start']}..{lost['prior']['end']}, none since "
                                  f"{lost['recent']['start']}; {facts.note(x['key'], x['url'])}"} for x in lost["losses"]]
    return vis


# ---------------- actions ----------------

def build_actions(ctx: Ctx, site: Site, sections: dict, ai: dict, metrics: dict, open_rows: list[dict]) -> list[dict]:
    acts: dict[str, dict] = {}

    def add(kind, page_url, text, owner, effort, evidence, metric, value, confidence, existing=None):
        k = norm_url(page_url) if page_url else ""
        key = f"geo:{kind}:{k}" if k else f"geo:{kind}:{text[:60].lower()}"
        if key in acts:
            return
        valued = metric is not None and value
        acts[key] = {"key": key, "kind": kind, "action": text, "page": page_url or None, "owner": owner, "effort": effort,
                     "evidence": evidence, "metric": metric if valued else None, "value": round(value) if valued else None,
                     "est": (f"est. {round(value):,} {metric.replace('_', ' ')} at stake (measured demand on this page, not a forecast)"
                             if valued else "unvalued: the data cannot tie this fix to clicks or citations"),
                     "confidence": confidence if valued else None, "status": "tracked" if existing else "new",
                     "existing_action": existing}

    def demand(k):
        """(metric, value, evidence) for a page: AI-assistant sessions when there are enough to rank by, else its
        search impressions. The two are never added together."""
        s, m = ai.get(k, 0), metrics.get(k) or {}
        imp = m.get("impressions", 0)
        ev = "; ".join(x for x in (f"{s} AI-assistant session{'s' if s != 1 else ''} (GA4)" if s else "",
                                   f"{round(imp):,} impressions, {round(m.get('clicks', 0))} clicks" if m else "no search data") if x)
        if s >= AI_TIER_MIN or (s and not imp):
            return "ai_sessions", s, ev
        return ("impressions", imp, ev) if imp else (None, 0, ev)

    def tracked_note(ids):
        return f"; the rest is already in the tracker (#{', #'.join(str(i) for i in ids)})" if ids else ""

    # every list here is the full one: the file's copies are cut only after this (cut_for_file)
    vis = sections.get("ai_visibility") or {}
    span = vis.get("period") or {}
    for p in vis.get("pages", []):
        if p["google_index"] != "not_indexed":      # never inspected: unknown, not a finding
            continue
        k = norm_url(p["url"])
        add("ai_index", p["url"], f'find why Google does not index {_path(p["url"])} ("{p["google_verdict"]}"): link it from '
            "indexed pages, fix what URL Inspection names, then request indexing in Search Console", ctx.owner, "S",
            f'GA4 {span.get("start")}..{span.get("end")}: {p["sessions"]} AI-assistant session{"s" if p["sessions"] != 1 else ""} '
            f'({", ".join(p["sources"])}); URL Inspection: {p["google_verdict"]}', "ai_sessions", p["sessions"], "medium",
            _existing(open_rows, k, words=("indexed", "indexing", "index")))
    for p in sections["ai_access"].get("problems", []):
        k = norm_url(p["url"])
        metric, value, ev = demand(k)
        got = f"{p['status']}{', a bot challenge' if p['challenge'] else ''}{', an empty shell' if p['shell'] else ''}"
        add("ai_access", p["url"], f"let GPTBot read {_path(p['url'])} (it got {got}; Googlebot got {p['googlebot_status']})",
            "Eng", "S", f"crawler rows: GPTBot {got}; {ev}", metric, value, "medium",
            _existing(open_rows, k, words=TRACKED["ai_access"]))
    for p in sections["answer_extraction"]["pages"]:
        k = norm_url(p["url"])
        metric, value, ev = demand(k)
        if p.get("lead_issue"):     # the lead is a note or a box, whatever it says: one owner edit, before any rewrite
            fix = (f'remove the note "{p["lead_issue_detail"]}" from the opening of {_path(p["url"])}' if p["lead_issue"] == "internal_note"
                   else f'start {_path(p["url"])} with its answer'
                        + (f' to "{p["question"][:80]}"' if p["question_source"] != "title" else "")
                        + "; keep the disclosure clear and the product box after the first paragraph")
            add("answer_extraction", p["url"], fix, ctx.owner, "S",
                f'heuristic: the first 70 words {"hold an internal note" if p["lead_issue"] == "internal_note" else "open with a product box or disclosure"} '
                f'("{p["lead_issue_detail"]}"); {ev}', metric, value, "low", _existing(open_rows, k, text=fix[:40]))
            continue
        asks = (["lead"] if p["lead"] in ("no", "partly") and p["question_source"] != "title" else []) + \
               (["faq"] if p["faq_weak_total"] else [])                            # a title is no measured question
        if not asks:
            continue
        left, ids = _untracked(open_rows, k, asks)
        parts = []
        if "lead" in (left or asks):
            parts.append(f'answer "{p["question"][:80]}" in the opening sentences of {_path(p["url"])}'
                         + (" (an answer-first draft is waiting: review it)" if p["draft"] else ""))
        if "faq" in (left or asks):
            parts.append(f"make {p['faq_weak_total']} visible FAQ answer{'s' if p['faq_weak_total'] > 1 else ''} start with the answer"
                         + ("" if parts else f" on {_path(p['url'])}"))
        add("answer_extraction", p["url"], "; ".join(parts), "agent", "S",
            f"lead: {p['lead']} ({p['why']}); " + (f"{p['faq_weak_total']} of {p['faq_pairs']} FAQ answers do not answer first; " if p["faq_pairs"] else "")
            + ev + (tracked_note(ids) if left else ""), metric, value, "low", None if left else ids[0])
    asks_text = {"first_hand": "add what you tested, measured or photographed yourself",
                 "byline": "show who wrote it (a byline linked to an author page)"}
    for p in sections["original_evidence"]["pages"]:
        k = norm_url(p["url"])
        metric, value, ev = demand(k)
        asks = (["first_hand"] if p["no_first_hand"] else []) + (["byline"] if "author" in p["missing"] else [])
        left, ids = _untracked(open_rows, k, asks)
        add("original_evidence", p["url"], f"on {_path(p['url'])}, {' and '.join(asks_text[a] for a in left or asks)}", ctx.owner, "M",
            f"heuristic, not detected by the crawler: {', '.join(x.replace('_', ' ') for x in p['missing'])}; {ev}"
            + (tracked_note(ids) if left else ""), metric, value, "low", None if left else ids[0])
    for p in sections["query_fanout"]["pages"]:
        subs = [s for s in p["not_seen"] if s["seen"] is False and not s.get("existing_action") and s["impressions"] >= FANOUT_MIN_IMPRESSIONS
                and s["position"] is not None and s["position"] <= FANOUT_MAX_POSITION]
        if not subs:
            continue
        value = sum(s["impressions"] for s in subs)
        more = f" and {len(subs) - 1} more sub-question{'s' if len(subs) > 2 else ''}" if len(subs) > 1 else ""
        add("query_fanout", p["url"], f'add a specific answer to "{subs[0]["q"]}"{more} on {_path(p["url"])}; check the full page '
            "first (only its title, H1, lead and FAQ were compared); the owner fact-checks before it publishes", "agent", "M",
            f"{', '.join(s['q'] + ' (' + str(s['impressions']) + ')' for s in subs[:3])}: impressions, not seen in the stored text",
            "impressions", value, "low")
    ent = sections["entity_consistency"]
    for c in ent.get("items", [])[:3] if ent.get("status") == "measured" else []:
        owner = "Eng" if c.get("owner") == "Eng" else ctx.owner
        add("entity", None, f'set {c["field"]} on {c["surface"]} to "{(c["canonical"] or site.home)[:80]}" (now "{c["theirs"][:60]}")',
            owner, "S", f"entity audit {ent.get('updated')}: {c['surface']} · {c['field']}", None, 0, None,
            _existing(open_rows, text=f"set {c['field']} on {c['surface']}"))
    def order(a):
        """New before tracked; then pages with enough AI-assistant sessions (ranked by sessions), then by search
        impressions at stake, then the rest (a session or two, unvalued). Units are never mixed or added."""
        cls = 0 if a["metric"] == "ai_sessions" and a["value"] >= AI_TIER_MIN else 1 if a["metric"] == "impressions" else 2
        return (a["status"] != "new", cls, -(a["value"] or 0), KIND_ORDER.get(a["kind"], 9), a["key"])

    ranked = sorted(acts.values(), key=order)
    for i, a in enumerate(ranked, 1):
        a["rank"] = i
    return ranked


def cut_for_file(sections: dict) -> None:
    """Cut the lists build_actions read in full to what the file ships (the dashboard reads it); the rest is counted."""
    for name, key in (("original_evidence", "pages"), ("answer_extraction", "pages"), ("ai_access", "problems")):
        sec = sections[name]
        if isinstance(sec.get(key), list):
            items = sec[key]
            sec[key], sec[f"{key}_more"] = items[:LIST_CAP], max(0, len(items) - LIST_CAP)
    for p in sections["query_fanout"]["pages"]:
        p["not_seen"] = p["not_seen"][:SUB_CAP]        # not_seen_total keeps the full count


# ---------------- run ----------------

def section_hubs(audit_rows: dict) -> set[str]:
    """First path segments that hold 3+ audited pages below them: /productivity/ is then a section hub, not an article."""
    segs = [_path(str(r.get("url") or k)).strip("/").split("/") for k, r in audit_rows.items()]
    count = Counter(x[0] for x in segs if len(x) > 1)
    return {s for s, n in count.items() if n >= 3}


def is_listing(url: str, hubs: set[str]) -> bool:
    """Blog index, category, tag, author and section hub pages: no lead, byline or first-hand ask applies."""
    path = _path(url)
    segs = path.strip("/").split("/")
    return bool(LISTING.match(path)) or (len(segs) == 1 and segs[0] in hubs)


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    sd = searchdata.load(site.domain)
    audit_rows = {k: r for k, r in (_read("audit", f"{site.domain}.json") or {}).items() if isinstance(r, dict)}
    open_rows = store.open_actions(site.domain)
    metrics = _page_metrics(sd)
    queries = _page_queries(sd, site)
    fresh, ans_stats = _answers(site.domain, day)

    visited, unattributed = ai_pages(site, sd)
    ce = citation_evidence(site, sd, metrics, visited, unattributed, fresh, ans_stats)
    ai = {k: p["sessions"] for k, p in visited.items() if p["sessions"]}
    # important pages: every AI-visited page first, then the top search pages
    norms = list(dict.fromkeys([*sorted(ai, key=lambda k: -ai[k]),
                                *[k for k, m in sorted(metrics.items(), key=lambda kv: (-kv[1]["value"], kv[0])) if m["value"] > 0][:IMPORTANT]]))
    hubs = section_hubs(audit_rows)
    important = [(k, audit_rows[k]) for k in norms if k in audit_rows and audit_rows[k].get("status") == 200
                 and not is_listing(str(audit_rows[k].get("url") or k), hubs)]
    quality = _read("quality", f"{site.domain}.json")
    exposed = {norm_url(str(r.get("url"))) for r in (quality or {}).get("exposed") or [] if isinstance(r, dict) and r.get("url")} \
        if isinstance(quality, dict) else set()
    ans_state = _read("answerability", f"{site.domain}.json")
    drafts = (ans_state or {}).get("drafts") or {} if isinstance(ans_state, dict) else {}

    fan = query_fanout(site, metrics, queries, audit_rows, open_rows)
    fan["panel_questions"] = panel_questions(site, audit_rows)
    sections = {
        "citation_evidence": ce,
        "query_fanout": fan,
        "competitor_gaps": competitor_gaps(site, queries, metrics, len(fresh), day),
        "entity_consistency": entity_consistency(site, day),
        "original_evidence": original_evidence(important, ai, metrics, exposed),
        "answer_extraction": answer_extraction(important, queries, drafts),
        "ai_access": ai_access(site, norms, audit_rows),
    }
    facts = aivis.PageFacts(site, sd, audit_rows)
    bing = bing_ai.load(site.domain)
    fan["bing_grounding"] = bing_grounding(bing, queries, metrics)
    sections["ai_visibility"] = ai_visibility(site, day, important, queries, facts, bing, evaluation_hold(day, site.domain))
    actions = build_actions(ctx, site, sections, ai, metrics, open_rows)
    cut_for_file(sections)

    gm, bm, gam = (sd.meta.get(x) if isinstance(sd.meta.get(x), dict) else {} for x in ("gsc", "bing", "ga4"))
    checked = sorted(str(r.get("checked")) for _, r in important if r.get("checked"))
    cmp_ = _read("comparison", f"{site.domain}.json")
    sources = {
        "gsc": _src("ok" if sd.queries or sd.pages else "missing", start=gm.get("start"), end=gm.get("end"), age_days=_age(gm.get("end"), day),
                    queries=len(sd.queries), pages=len(sd.pages)),
        "bing": _src("ok" if sd.bing_page_queries or sd.bing_pages else "missing", start=bm.get("start"), end=bm.get("end"),
                     age_days=_age(bm.get("end"), day), page_queries=len(sd.bing_page_queries)),
        "ga4": _src("ok" if ce["status"] != "missing" else "missing", file="ai_referrals.csv" if ce["status"] == "measured" else
                    "ga4_sources.csv" if ce["status"] == "site_total_only" else None,
                    start=gam.get("start"), end=gam.get("end"), age_days=_age(gam.get("end"), day)),
        "audit": _src("ok" if audit_rows else "missing", pages=len(audit_rows), important=len(important),
                      checked_oldest=checked[0] if checked else None, checked_newest=checked[-1] if checked else None,
                      age_days=_age(checked[0], day) if checked else None,
                      v2_rows=sum(1 for r in audit_rows.values() if "first_hand" in r), full_text=False),
        "entity": _src("ok" if sections["entity_consistency"]["status"] == "measured" else "missing",
                       updated=sections["entity_consistency"].get("updated"), age_days=sections["entity_consistency"].get("age_days")),
        "answerability": _src("ok" if isinstance(ans_state, dict) and ans_state else "missing",
                              updated=(ans_state or {}).get("last_pass") if isinstance(ans_state, dict) else None,
                              age_days=_age((ans_state or {}).get("last_pass"), day) if isinstance(ans_state, dict) else None,
                              drafts=sum(1 for d in drafts.values() if isinstance(d, dict) and d.get("intro")) if isinstance(drafts, dict) else 0),
        "comparison": _src("ok" if isinstance(cmp_, dict) and cmp_ else "missing", updated=(cmp_ or {}).get("updated") if isinstance(cmp_, dict) else None,
                           age_days=_age((cmp_ or {}).get("updated"), day) if isinstance(cmp_, dict) else None),
        "answers": _src("ok" if fresh else "missing", **ans_stats),
        "quality": _src("ok" if isinstance(quality, dict) and quality else "missing", updated=(quality or {}).get("day") if isinstance(quality, dict) else None),
        "bing_ai": _src("ok" if bing["status"] == "measured" else "missing", folder=f"data/bing/ai-performance/{site.domain}/",
                        files=bing["files"] or None, unknown_columns=bing["unknown_columns"] or None,
                        end=(bing.get("period") or {}).get("end"), age_days=_age((bing.get("period") or {}).get("end"), day),
                        reason=bing.get("reason") if bing["status"] != "measured" else None),
    }
    for name, s in sources.items():
        lim = STALE_DAYS.get(name)
        if lim and s.get("age_days") is not None:
            s["stale"] = s["age_days"] > lim
    from .. import aimeasure
    doc = {"updated": str(day), "version": VERSION, "site": site.domain, "label": LABEL, "sources": sources, **sections,
           "measurement": aimeasure.section(ctx.cfg),       # v18 (C27.H): sampled citation / referral / proxy
           "actions": actions[:ACTIONS_CAP], "actions_total": len(actions), "actions_new": sum(1 for a in actions if a["status"] == "new")}
    store.write_json(store.data("geo", f"{site.domain}.json"), doc)

    lines = _post(ctx, site, doc)
    vis = sections["ai_visibility"]
    return {"ai_sessions": ce.get("sessions"), "ai_pages": ce.get("pages_with_sessions"), "fanout_pages": len(fan["pages"]),
            "ai_visibility": {"status": vis["status"], "sessions": vis["sessions"], "prior_sessions": vis["prior_sessions"],
                              "eligible": vis["eligible"], "losses": len(vis["losses"]), "losses_status": vis["losses_status"]},
            "lead_not_direct": sections["answer_extraction"]["lead_measured"]["no"] + sections["answer_extraction"]["lead_measured"]["partly"],
            "evidence_pages": sections["original_evidence"]["listed"],
            "entity_conflicts": sections["entity_consistency"].get("conflicts"), "actions": len(actions),
            "actions_new": doc["actions_new"], "post": publish(ctx, "geo", site, lines)}


def _post(ctx: Ctx, site: Site, doc: dict) -> list[str]:
    ce, ax, oe, fan = doc["citation_evidence"], doc["answer_extraction"], doc["original_evidence"], doc["query_fanout"]
    new = [a for a in doc["actions"] if a["status"] == "new"]
    period = f" ({ce['period']['start']}–{ce['period']['end']})" if ce["period"]["start"] and ce["period"]["end"] else " (period unknown)"
    if ce["status"] == "measured":
        ai = f"{ce['sessions']} AI-assistant sessions on {ce['pages_with_sessions']} pages{period}"
    elif ce["status"] == "site_total_only":
        ai = f"{ce['sessions']} AI-assistant sessions site-wide, landing pages unknown{period}"
    else:
        ai = f"AI-assistant visits {ce['status'].replace('_', ' ')}"
    lm = ax["lead_measured"]
    not_seen, unknown = (sum(p.get(x, 0) for p in fan["pages"]) for x in ("not_seen_total", "unknown_total"))
    head = (f"GEO — {store.fmt_short(ctx.day)} · {ai} · {lm['no'] + lm['partly']} of {sum(lm.values())} leads miss their search question · "
            + (f"{oe['listed_known']} of {oe['known']} articles show no first-hand signal or byline"
               + (f" ({oe['first_hand_unknown']} more not yet audited for first-hand signals)" if oe["first_hand_unknown"] else "")
               if oe["known"] else
               f"{oe.get('no_byline', 0)} of {oe['checked']} articles have no byline (first-hand signals not yet audited)")
            + f" · {not_seen} sub-question{'s' if not_seen != 1 else ''} not seen"
            + (f" ({unknown} unknown: no stored page text)" if unknown else ""))
    lines = ["Do next"] if new else ["Do next: nothing new; open GEO items are already in the tracker."]
    for i, a in enumerate(new[:3], 1):
        lines.append(f"{i}. {a['owner']}: {a['action'][:200]} — {a['evidence'][:120]}")
    lines += [head, "Why"]
    if ce["pages"]:
        p = ce["pages"][0]
        lines.append(f"• Measured: {_path(p['url'])} got {p['sessions']} AI-assistant session{'s' if p['sessions'] != 1 else ''} "
                     f"({', '.join(f'{k} {v}' for k, v in p['sources'].items())})")
    vis = doc.get("ai_visibility") or {}
    if vis:
        el = vis["eligible"]
        prior = f" (prior 28 days {vis['prior_sessions']})" if vis.get("prior_sessions") is not None else ""
        got = (f"{vis['sessions']} AI-assistant sessions in 28 days{prior}" + (" — too few to compare" if vis["status"] == "too_few" else "")
               if vis["status"] != "missing" else "AI-assistant sessions not measured" + (f" ({vis['reason']})" if vis.get("reason") else ""))
        lines.append(f"• AI visibility: {got} · {el['eligible']} of {el['checked']} important pages indexed, readable by AI "
                     "search fetchers and answer-first")
    lines.append("• Extractability and first-hand signals are engine heuristics, not Google ranking factors")
    lines.append(f"Details → {ctx.link(f'data/geo/{site.domain}.json')}")
    return lines
