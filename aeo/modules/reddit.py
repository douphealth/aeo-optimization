"""Skill: Reddit AEO Engagement + Citation Tracker (weekdays).

1. Which Reddit threads AI engines cite for the site's questions (from the tracker; no sampling).
2. Up to 3 fresh threads (last 24 hours) worth a helpful reply, through Reddit's official API
   (REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET / REDDIT_USER_AGENT; Reddit requires approved API access).
   Without access, fresh-target research is skipped with one line.
3. Drafts for the owner to finish. Every draft carries a required "[your own experience: ...]" paragraph that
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


def rank(post: dict, site: Site, cited_subs: Counter) -> int:
    text = f"{post.get('title', '')} {post.get('selftext', '')}"
    score = 0
    if ASKS_TOOLS.search(post.get("title", "")):
        score += 3
    if any(t.lower().split()[0] in text.lower() for t in site.topics):
        score += 2
    if cited_subs.get(post.get("subreddit", "").lower()):
        score += 1
    return score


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
    token = _token()
    if not token:
        skipped = "fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)"
    else:
        subs = [s for s, _ in cited_subs.most_common(4)] + [s.lower() for s in site.subreddits]
        subs = list(dict.fromkeys(subs))[:6] or [""]
        lost = next((al["question"] for al in reversed(store.alerts(site.domain)) if al.get("type") in ("LOST NAME", "LOST CITE")), "")
        queries = [f"{t} recommend OR best OR help" for t in site.topics[:2]] + ([lost] if lost else [])
        seen = set()
        for sub in subs:
            for q in queries[:3]:
                for post in search(token, sub, q):
                    link = "https://www.reddit.com" + post.get("permalink", "")
                    age_h = (time.time() - post.get("created_utc", 0)) / 3600
                    if link in seen or age_h > 24 or post.get("over_18") or SKIP.search(post.get("title", "") + " " + post.get("link_flair_text", "") or ""):
                        continue
                    seen.add(link)
                    targets.append({"subreddit": post.get("subreddit", ""), "title": post.get("title", ""), "permalink": link,
                                    "score": post.get("score", 0), "comments": post.get("num_comments", 0), "age": f"{age_h:.0f}h",
                                    "selftext": (post.get("selftext") or "")[:1500], "rank": rank(post, site, cited_subs)})
                time.sleep(0.7)  # stay far under 100 requests/minute
        targets = sorted(targets, key=lambda t: -t["rank"])[:3]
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
                else "no draft yet: write the reply yourself")
        lines.append(f"{i}. {ctx.owner}: {step} in r/{t['subreddit']} · \"{t['title'][:80]}\" · {t['permalink']} · {t['score']}/{t['comments']}/{t['age']}")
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
    return {"targets": len(targets), "cited_threads": len(cites), "post": publish(ctx, "reddit", site, lines, limit=15)}
