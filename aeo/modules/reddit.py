"""Skill: Reddit AEO Engagement + Citation Tracker (weekdays).

1. Which Reddit threads AI engines cite for the site's questions (from the tracker; no sampling).
2. Up to 3 fresh threads (last 24 hours) worth a helpful reply, through Reddit's official API
   (REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET / REDDIT_USER_AGENT; Reddit requires approved API access). Without it,
   Reddit's public JSON listing of the site's subreddits (read-only, no login): one request per site (the subreddits
   joined, newest 100 posts), at least PUBLIC_GAP_S apart (Reddit allows unauthenticated clients about 10 a minute), at
   most PUBLIC_MAX per run, a generic descriptive User-Agent with no personal data; a 429 or a block (403) stops it for
   the run, and after a block it is tried again only PUBLIC_RETRY_DAYS later. Threads are matched to what the site's
   buyers ask (terms: the panel's buyer questions, the top Search Console queries, the topics) and ranked: asks for a
   recommendation, matches a buyer question or query, matches a topic, a question title. Neither path needs AI.
   Without either, fresh-target research is skipped with one line.
3. Drafts for the owner to finish (only with an AI provider; under the owner's no-AI decision the threads are listed
   and the owner writes the reply). Every draft carries a required "[your own experience: ...]" paragraph that
   only the owner can write, and is never presented as ready to post while it is there. Nothing is ever posted,
   voted or sent to Reddit; the owner posts by hand and records it in data/reddit/<domain>-commented.csv
   (date,permalink,subreddit).
"""
from __future__ import annotations

import csv
import os
import re
import time
from collections import Counter
from datetime import timedelta
from urllib.parse import urlsplit

import requests

from .. import store
from ..config import Site, clean_url, norm_url
from . import Ctx, publish
from .answers import load_answers

ASKS_TOOLS = re.compile(r"\b(recommend|suggestions?|best|looking for|anyone (use|tried)|which (one|should)|what (tool|app|product)|alternatives?)\b", re.I)
SKIP = re.compile(r"\b(megathread|weekly thread|daily thread|nsfw|crypto|meme|i will not promote)\b", re.I)
EXPERIENCE = "[your own experience:"
EXPERIENCE_RX = re.compile(r"\[your own experience:[^\]]*\]", re.I)


def with_experience(draft: str, topic: str) -> str:
    """Every draft keeps one paragraph for the owner's own experience; a draft without one gets it appended."""
    if EXPERIENCE_RX.search(draft or ""):
        return draft
    return (draft or "").rstrip() + f"\n\n{EXPERIENCE} what you have seen yourself with {topic}: what, where, how long, what happened. "\
        "Required before posting]"


def needs_owner(draft: str) -> bool:
    """True while the experience paragraph is still a placeholder: the draft is not ready to post."""
    return bool(EXPERIENCE_RX.search(draft or ""))


def _token() -> str | None:
    cid, secret = os.environ.get("REDDIT_CLIENT_ID"), os.environ.get("REDDIT_CLIENT_SECRET")
    if not (cid and secret):
        return None
    try:
        r = requests.post("https://www.reddit.com/api/v1/access_token", auth=(cid, secret), data={"grant_type": "client_credentials"},
                          headers={"User-Agent": _ua()}, timeout=30)
        return r.json().get("access_token") if r.ok else None
    except (requests.RequestException, ValueError):
        return None


def _ua() -> str:
    return os.environ.get("REDDIT_USER_AGENT", "server:aeo-engine:1.0 (read-only research)")


def search(token: str, subreddit: str, query: str) -> list[dict]:
    path = f"/r/{subreddit}/search" if subreddit else "/search"
    params = {"q": query, "sort": "new", "t": "day", "limit": 25, "type": "link"}
    if subreddit:
        params["restrict_sr"] = 1
    try:
        r = requests.get(f"https://oauth.reddit.com{path}", params=params, headers={"Authorization": f"bearer {token}", "User-Agent": _ua()}, timeout=30)
        if not r.ok:
            return []
        return [c["data"] for c in r.json().get("data", {}).get("children", [])]
    except (requests.RequestException, ValueError):
        return []


PUBLIC = "https://www.reddit.com"
PUBLIC_UA = "python:aeo-engine:1.0 (read-only research of public threads; never posts)"
PUBLIC_GAP_S = 6.5          # seconds between unauthenticated requests: Reddit allows about 10 a minute
PUBLIC_MAX = 12             # unauthenticated requests per run, all sites together
PUBLIC_RETRY_DAYS = 7       # after Reddit blocked the unauthenticated reads, try again this many days later
FRESH_HOURS = 24
_PUBLIC = {"last": 0.0, "used": 0, "stopped": ""}      # this run's pacing (one process = one run)
QUESTION_TITLE = re.compile(r"\?|^(how|what|why|when|where|which|who|can|should|is|are|does|do|will|any)\b", re.I)
STOPWORDS = set("""a an the and or but of in on at to for with from by about into over under is are was were be been
do does did how what why when where which who can should will would could my your our their it its this that these
those i me you we they he she them his her best good get vs""".split())


def _words(text: str) -> set[str]:
    return {w.rstrip("s") if len(w) > 4 else w for w in re.findall(r"[a-z0-9']+", (text or "").lower())
            if len(w) > 2 and w not in STOPWORDS}


def terms(site: Site, limit: int = 20) -> list[dict]:
    """What the site's buyers ask, without AI: the panel's buyer questions, the top Search Console queries (panel's
    candidate_queries: question-like first, by impressions) and the configured topics, as {"text", "kind", "words"}."""
    from .panel import candidate_queries, load_registry
    out, seen = [], set()

    def add(text: str, kind: str) -> None:
        w = _words(text)
        k = " ".join(sorted(w))
        if w and k not in seen:
            seen.add(k)
            out.append({"text": text, "kind": kind, "words": w})
    for q in (load_registry(site) or {}).get("questions") or []:
        if isinstance(q, dict) and q.get("monitor") == "buyer" and q.get("text"):
            add(str(q["text"]), "buyer question")
    try:
        for c in candidate_queries(site, limit=limit):
            add(c["query"], "search query")
    except Exception:          # no search data: the questions and topics still match
        pass
    for t in site.topics:
        add(t, "topic")
    return out


def match(post: dict, site_terms: list[dict]) -> dict | None:
    """The term a post matches best: every word of a 1-2 word term, or 2+ words (at least half) of a longer one, in
    the post's title and text. None when it matches none."""
    have = _words(f"{post.get('title', '')} {post.get('selftext', '')}")
    best = None
    for t in site_terms:
        hit = len(t["words"] & have)
        need = len(t["words"]) if len(t["words"]) <= 2 else max(2, (len(t["words"]) + 1) // 2)
        if hit >= need and (best is None or hit > best[0]):
            best = (hit, t)
    return best[1] if best else None


def rank(post: dict, site: Site, cited_subs: Counter, site_terms: list[dict] | None = None) -> int:
    """The skill's order: (1) asks for a recommendation, (2) matches a buyer question or search query, (3) a
    subreddit engines cite or a topic match; a question title breaks ties."""
    text = f"{post.get('title', '')} {post.get('selftext', '')}"
    score = 0
    if ASKS_TOOLS.search(post.get("title", "")):
        score += 4
    m = match(post, site_terms) if site_terms is not None else None
    if m is not None and m["kind"] != "topic":
        score += 3
    elif (m is not None and m["kind"] == "topic") or (site_terms is None and any(t.lower().split()[0] in text.lower() for t in site.topics)):
        score += 2
    if cited_subs.get(post.get("subreddit", "").lower()):
        score += 1
    if QUESTION_TITLE.search(post.get("title", "").strip()):
        score += 1
    return score


def _public_state() -> dict:
    return store.read_json(store.data("reddit", "public.json"), {}) or {}


def public_new(subs: list[str], day) -> tuple[list[dict], str]:
    """The newest posts of these subreddits from Reddit's public JSON listing (read-only, no login): (posts, why
    none). Paced and capped per run (module docstring); a block is remembered for PUBLIC_RETRY_DAYS."""
    if _PUBLIC["stopped"]:
        return [], _PUBLIC["stopped"]
    st = _public_state()
    blocked = str(st.get("blocked") or "")
    if blocked and blocked > str(day - timedelta(days=PUBLIC_RETRY_DAYS)):
        _PUBLIC["stopped"] = f"Reddit blocked unauthenticated reads on {blocked} ({st.get('why', 'HTTP 403')}); next try after {PUBLIC_RETRY_DAYS} days"
        return [], _PUBLIC["stopped"]
    if _PUBLIC["used"] >= PUBLIC_MAX:
        return [], f"this run's {PUBLIC_MAX} unauthenticated Reddit requests are used"
    wait = PUBLIC_GAP_S - (time.monotonic() - _PUBLIC["last"])
    if _PUBLIC["used"] and wait > 0:
        time.sleep(wait)
    _PUBLIC["used"] += 1
    try:
        r = requests.get(f"{PUBLIC}/r/{'+'.join(subs)}/new.json", params={"limit": 100, "raw_json": 1},
                         headers={"User-Agent": PUBLIC_UA, "Accept": "application/json"}, timeout=30, allow_redirects=False)
    except requests.RequestException as exc:
        return [], f"Reddit public listing failed ({type(exc).__name__})"
    finally:
        _PUBLIC["last"] = time.monotonic()
    if r.status_code == 429:
        _PUBLIC["stopped"] = "Reddit rate limit (HTTP 429): no more unauthenticated reads this run"
        return [], _PUBLIC["stopped"]
    if r.status_code in (401, 403):
        why = f"HTTP {r.status_code}" + (" blocked by network security" if "blocked" in (r.text or "")[:200000].lower() else "")
        store.write_json(store.data("reddit", "public.json"), {"blocked": str(day), "why": why})
        _PUBLIC["stopped"] = f"Reddit refused unauthenticated reads ({why}); next try after {PUBLIC_RETRY_DAYS} days"
        return [], _PUBLIC["stopped"]
    if not r.ok:
        return [], f"Reddit public listing answered HTTP {r.status_code}"
    try:
        rem = r.headers.get("x-ratelimit-remaining")
        if rem is not None and float(rem) < 1:
            _PUBLIC["stopped"] = "Reddit's rate-limit allowance is used up for this run"
        posts = [c["data"] for c in r.json().get("data", {}).get("children", []) if isinstance(c, dict) and c.get("data")]
    except (ValueError, AttributeError, TypeError):
        return [], "Reddit public listing was not JSON"
    if st.get("blocked"):
        store.write_json(store.data("reddit", "public.json"), {"blocked": "", "ok": str(day)})
    return posts, ""


def fresh_target(post: dict, site: Site, cited_subs: Counter, site_terms: list[dict], seen: set) -> dict | None:
    """A thread worth listing: from the last FRESH_HOURS, not NSFW, stickied, locked or a megathread, in the site's
    subreddits, and either asking for a recommendation or matching one of the site's terms (what its buyers ask)."""
    link = "https://www.reddit.com" + post.get("permalink", "")
    age_h = (time.time() - float(post.get("created_utc") or 0)) / 3600
    if (link in seen or age_h > FRESH_HOURS or post.get("over_18") or post.get("stickied") or post.get("locked")
            or SKIP.search(post.get("title", "") + " " + (post.get("link_flair_text") or ""))):
        return None
    m = match(post, site_terms)
    if m is None and not ASKS_TOOLS.search(post.get("title", "")):
        return None
    seen.add(link)
    return {"subreddit": post.get("subreddit", ""), "title": post.get("title", ""), "permalink": link,
            "score": post.get("score", 0), "comments": post.get("num_comments", 0), "age": f"{age_h:.0f}h",
            "selftext": (post.get("selftext") or "")[:1500], "rank": rank(post, site, cited_subs, site_terms),
            "matches": f"{m['kind']}: {m['text'][:80]}" if m else "asks for a recommendation"}


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    answers = [a for a in load_answers(site.domain, day - timedelta(days=7), day, fresh_only=True) if not a.get("error")]
    cites: dict[str, dict] = {}
    for a in answers:
        for c in a.get("citations", []):
            if "reddit.com" in urlsplit(c["url"]).netloc and "/comments/" in c["url"]:
                k = clean_url(c["url"])
                row = cites.setdefault(k, {"url": c["url"], "title": c.get("title", ""), "count": 0, "engines": set(), "questions": set(),
                                           "subreddit": (re.search(r"/r/([^/]+)", c["url"]) or [None, ""])[1].lower()})
                row["count"] += 1
                row["engines"].add(a["engine"])
                row["questions"].add(a["question"])
    cited_subs = Counter()
    for r in cites.values():
        cited_subs[r["subreddit"]] += r["count"]
    top_cited = sorted(cites.values(), key=lambda r: -r["count"])[:5]

    commented_path = store.data("reddit", f"{site.domain}-commented.csv")
    commented = []
    if commented_path.exists():
        with commented_path.open(newline="", encoding="utf-8") as f:
            commented = list(csv.DictReader(f))
    now_cited = [c for c in commented if clean_url(c.get("permalink", "")) in cites]

    targets, skipped = [], ""
    no_ai = bool(getattr(ctx.cfg, "ai_off", False))
    site_terms = terms(site)
    subs = [s for s, _ in cited_subs.most_common(4)] + [s.lower() for s in site.subreddits]
    subs = list(dict.fromkeys(subs))[:6]
    seen: set = set()
    token = _token()
    if not token:
        if not subs:
            skipped = "fresh-target research skipped: no subreddits in sites.yaml and no approved Reddit API access"
        else:
            posts, why = public_new(subs, day)
            targets = [t for t in (fresh_target(p, site, cited_subs, site_terms, seen) for p in posts) if t]
            if why and not posts:
                skipped = f"fresh-target research skipped: {why} (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)"
    else:
        subs = subs or [""]
        lost = next((al["question"] for al in reversed(store.alerts(site.domain)) if al.get("type") in ("LOST NAME", "LOST CITE")), "")
        # the buyers' own words first (panel buyer questions, top Search Console queries), then the topics
        asked = [t["text"] for t in site_terms if t["kind"] != "topic"][:2]
        queries = asked + [f"{t} recommend OR best OR help" for t in site.topics[:2]] + ([lost] if lost else [])
        for sub in subs:
            for q in queries[:3]:
                for post in search(token, sub, q):
                    t = fresh_target(post, site, cited_subs, site_terms, seen)
                    if t:
                        targets.append(t)
                time.sleep(0.7)  # stay far under 100 requests/minute
    targets = sorted(targets, key=lambda t: -t["rank"])[:3]
    if targets and no_ai:
        for t in targets:
            t["draft"] = ""            # no AI provider (owner decision): the owner writes the reply
    elif targets:
        log_state = store.read_json(store.data("reddit", f"{site.domain}.json"), {}) or {}
        branded_so_far = log_state.get("branded", 0)
        drafted_so_far = log_state.get("drafted", 0)
        for t in targets:
            may_name = bool(ASKS_TOOLS.search(t["title"])) and (branded_so_far + 1) / (drafted_so_far + 1) <= 0.1
            out = ctx.drafter.text(
                "You draft helpful Reddit replies for a site owner to finish and post by hand. Help first, specific and practical, under 100 words, "
                "no links unless essential, no marketing tone. Never claim personal experiences yourself: include exactly one paragraph "
                f'"{EXPERIENCE} <what the owner should describe from their own experience with this question>]" for the owner to replace '
                "with their own words. "
                + (f'If, and only if, a resource is genuinely useful, you may mention {site.brand_names[0]} once with the disclosure "I work on {site.brand_names[0]}".' if may_name else
                   f"Do not mention {site.brand_names[0]} or any product you are affiliated with."),
                f"Subreddit: r/{t['subreddit']}\nTitle: {t['title']}\nPost: {t['selftext']}", max_tokens=1200, tier="standard")
            t["draft"] = with_experience(out.strip(), (site.topics or [site.name])[0]) if out else "(no draft: no AI provider answered; see the run log)"
            if out:
                from ..llm import drafted_by
                if drafted_by(ctx.drafter):
                    t["drafted_by"] = drafted_by(ctx.drafter)
            drafted_so_far += 1
            if may_name and site.brand_names[0].lower() in t["draft"].lower():
                branded_so_far += 1
        log_state.update({"drafted": drafted_so_far, "branded": branded_so_far})
        store.write_json(store.data("reddit", f"{site.domain}.json"), log_state)

    store.prepend_section(site.domain, "Reddit log", [f"- {day} · suggested: {', '.join(t['permalink'] for t in targets) or 'none'} · "
                                                      f"cited threads this week: {len(cites)}" + (f" · {skipped}" if skipped else "")], keep=400)
    store.set_section(site.domain, "Cited Reddit threads (weekly)", "\n".join(
        [f"_Week to {day}_"] + [f"- [{r['title'] or r['url']}]({r['url']}) · r/{r['subreddit']} · {r['count']} cites ({', '.join(sorted(r['engines']))})" for r in sorted(cites.values(), key=lambda r: -r['count'])]))

    lines = [f"Do next ({ctx.owner})"]
    for i, t in enumerate(targets, 1):
        step = ("write your own experience where marked, then review and post by hand" if needs_owner(t["draft"])
                else "write the reply yourself, if you have something first-hand to add")
        lines.append(f"{i}. {ctx.owner}: {step} in r/{t['subreddit']} · \"{t['title'][:80]}\" · {t['permalink']} · {t['score']}/{t['comments']}/{t['age']}"
                     + (f" · {t['matches']}" if t.get("matches") else ""))
        if t["draft"]:
            lines.append("> " + t["draft"].replace("\n", " "))
    if not targets:
        lines.append(skipped or "No fresh thread worth a reply today.")
    top_sub = cited_subs.most_common(1)[0][0] if cited_subs else "none"
    lines.append(f"Reddit AEO — {store.fmt_day(day)} · {len(targets)} targets · engines cited Reddit {sum(cited_subs.values())}× this week"
                 + (f", mostly r/{top_sub}" if cited_subs else ""))
    lines.append("Why")
    if top_cited:
        r = top_cited[0]
        lines.append(f"• {r['title'] or r['url']} · {r['count']} cites ({', '.join(sorted(r['engines']))})")
    lines.append(f"• commented threads now cited: {len(now_cited)}")
    if day.weekday() == 0:
        lines.append(f"Commented on something? Add it to the log → {ctx.link(f'data/reddit/{site.domain}-commented.csv')}")
    out = {"targets": len(targets), "cited_threads": len(cites), "post": publish(ctx, "reddit", site, lines, limit=15)}
    if skipped:
        out["skipped"] = skipped
    return out
