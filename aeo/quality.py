"""Site-level quality signals (contract C4): `data/quality/<domain>.json`, written by the crawler each morning.

- site_signals: does the site say who is behind it and how it works (about, editorial or review policy, author
  pages, contact)? Read from the sitemap, the links on the pages fetched today and the audited bylines.
- edit_velocity: the share of posts whose sitemap lastmod moved, per day over the last 14 days. Google asks not to
  change a page's date without a substantial change; a day when over 10% moved without an engine save (data/fixes,
  counted apart) raises one owner action per site (key "edit velocity <domain>"), closed after 14 days with no such day.
- exposed: best / vs / review / alternatives / top-N pages with affiliate links that miss first-hand, author or
  methodology signals, most Search Console clicks first.
- content: per-page findings of two deterministic checks (content_findings), which refresh drafting takes first:
  stale_years  a past year (the current year minus 1 or older) presented as current in the title, H1, an H2 or the
               first paragraph ("Best traps 2025", "what works in 2025"); history ("since 2019", "In 2024, Google ...",
               "2019-2025") is not flagged. The engine never changes the year itself: a date moves only with a real
               content update, drafted as a refresh and published only after the owner's fact check (C3).
  claims       first-person money or result claims no reader can verify ("I've personally spent $12,450",
               "my site made $847,000 in revenue", "we grew traffic by 300%"): Tier A removes the high-confidence
               money claims on its own (aeo/modules/tier_a.py); the owner proves or removes the rest.
  Read daily from the crawl audit (title, H1, intro: no request), and on refresh-drafting and Tier A mornings from the
  site's public WordPress REST listing (title, H2s, first paragraph and full text of every post; fetch_posts, read-only).
"""
from __future__ import annotations

import hashlib
import html as H
import re
from collections import Counter
from datetime import date, timedelta
from urllib.parse import urlsplit

import requests

from . import store
from .config import Site, norm_url
from .score import HELPFUL, REVIEW_INTENTS

WINDOW_DAYS = 14
ALERT_SHARE = 0.10
ALERT_RECENT_DAYS = 3        # raise an action for a spike this new; older days stay in the file only
# results of an engine write that went out (the fixer's COUNTED: "unverified" is a save whose live re-check was
# walled or failed, "unconfirmed" one that may have landed); a refresh is a real content change and is not listed
SAVED = ("live", "saved", "unverified", "unconfirmed")
SIGNALS = {
    "about": re.compile(r"^/(about|about-us|about-me|our-story|who-we-are|our-team)/?$", re.I),
    "editorial_policy": re.compile(r"^/((editorial|review|reviews|content|fact-?checking|corrections)[-_](policy|policies|guidelines|standards|process|methodology)|"
                                   r"how-we-(test|review|rate|work)|methodology|editorial|our-(review|testing)-process)/?$", re.I),
    "author_pages": re.compile(r"^/(author|authors|team|contributors?|writers?|experts?)/[^/]+/?$", re.I),
    "contact": re.compile(r"^/(contact|contact-us|contact-me|get-in-touch)/?$", re.I),
}
ARCHIVE = re.compile(r"(^|/)(category|tag|author|page|feed)/", re.I)
POST_SITEMAP = re.compile(r"(^|/)(post-sitemap\d*\.xml|wp-sitemap-posts-post-\d+\.xml|sitemap-posts?(-\d+)?\.xml)", re.I)


def site_signals(urls) -> dict:
    """Which trust pages exist, from any set of the site's own URLs. No URLs: unknown (None), never False."""
    paths = {urlsplit(u).path.lower() or "/" for u in urls}
    if not paths:
        return {k: None for k in SIGNALS}
    return {k: any(rx.match(p) for p in paths) for k, rx in SIGNALS.items()}


def site_trust(site: Site, sitemap: dict, links: set[str], rows: dict, previous: dict | None = None) -> dict:
    """site_signals for one site. A byline that links to a bio page on the site is an author page whatever its path
    (/about-ana-lima/), from any audited page (`rows`, the merged audit, so a day without fresh pages still knows it).
    Author archives are usually left out of sitemaps and other trust pages may be linked only from the nav or footer:
    on a run that parsed no page (`links` empty) a signal earlier runs found stays found, and with nothing read at
    all yesterday's reading stands."""
    previous = previous or {}
    own = {u for u in [*sitemap, *links] if site.owns(u)}
    if not own and previous:
        signals = dict(previous)
    else:
        signals = site_signals(own)
        if not links and previous:
            signals = {k: True if v is False and previous.get(k) is True else v for k, v in signals.items()}
    if any(isinstance(r, dict) and r.get("author_url") and site.owns(r["author_url"]) and urlsplit(r["author_url"]).path.strip("/")
           for r in rows.values()):
        signals["author_pages"] = True
    return signals


def engine_saves(domain: str, since: str = "") -> dict[str, list[dict]]:
    """Engine writes that may have moved a post's modified date (FAQ markup, answer boxes, internal links, rel
    attributes), by norm URL, dated `since` or later. Saves that kept the date (kept_modified true, through the
    helper) cannot explain a moved lastmod and are left out; so are refreshes: they are substantive changes and count
    as real edits. A duplicate_draft changes the unserved copy, never the post the address serves: left out too."""
    out: dict[str, list[dict]] = {}
    for r in store.read_json(store.data("fixes", f"{domain}.json"), []) or []:
        if r.get("url") and r.get("result") in SAVED and r.get("fix") not in ("refresh", "duplicate_draft") and r.get("kept_modified") is not True \
                and str(r.get("date", "")) >= since[:10]:
            out.setdefault(norm_url(r["url"]), []).append(r)
    return out


def _day(lastmod: str) -> str:
    return lastmod[:10] if re.match(r"\d{4}-\d{2}-\d{2}", lastmod or "") else ""


def post_entries(site: Site, sitemap: dict) -> list:
    """Sitemap entries for posts: the post sitemaps when the site has them, else every owned non-archive URL."""
    owned = [e for u, e in sitemap.items() if site.owns(u) and urlsplit(u).path.strip("/") and not ARCHIVE.search(urlsplit(u).path)]
    posts = [e for e in owned if POST_SITEMAP.search(getattr(e, "sitemap", "") or "")]
    return posts or owned


def edit_velocity(site: Site, sitemap: dict, day: date, previous: dict | None = None) -> dict:
    """Posts whose lastmod moved per day over the last 14 days. A sitemap holds only each post's newest date, so a
    count an earlier run saw for a day is kept when it was higher (later edits hide earlier ones)."""
    previous = previous or {}
    posts = post_entries(site, sitemap)
    if not posts:   # no sitemap today: keep what earlier runs saw, nothing new is known
        return previous or {"days": [], "max_share": None, "alert": False, "posts": None}
    start = str(day - timedelta(days=WINDOW_DAYS - 1))
    counts = Counter(d for d in (_day(e.lastmod) for e in posts) if start <= d <= str(day))
    saves = engine_saves(site.domain, start)
    engine = Counter(_day(e.lastmod) for e in posts if any(r.get("date") == _day(e.lastmod) for r in saves.get(norm_url(e.url), [])))
    seen = {d["date"]: d for d in previous.get("days", []) if start <= d.get("date", "") <= str(day)}
    days = []
    for d in sorted(set(counts) | set(seen)):
        n, e = counts.get(d, 0), engine.get(d, 0)
        if seen.get(d, {}).get("modified", 0) > n:
            n, e = seen[d]["modified"], max(e, seen[d].get("engine", 0))
        if n:
            days.append({"date": d, "modified": n, "share": round(n / len(posts), 3), "engine": e})
    max_share = max((d["share"] for d in days), default=0.0)
    # the engine's own saves are counted apart and never raise the owner's alert
    alert = any(owner_share(d, len(posts)) > ALERT_SHARE for d in days)
    return {"days": days, "max_share": max_share, "alert": alert, "posts": len(posts)}


def owner_share(d: dict, posts: int | None) -> float:
    """The share of posts whose date moved on a day without an engine save that day."""
    return (d.get("modified", 0) - d.get("engine", 0)) / posts if posts else 0.0


def velocity_key(domain: str) -> str:
    return f"edit velocity {domain}"


def merge_velocity_rows(domain: str, day) -> int:
    """One edit-velocity action per site: rows raised before the key dropped the date (one per spike day) become one,
    the newest, re-keyed; the others close as the same finding. Returns how many rows changed."""
    with store.LOCK:   # the crawl runs sites in parallel: no other thread may save actions.json in between
        rows = store.actions()
        key = velocity_key(domain)
        mine = [r for r in rows if r.get("site") == domain and r.get("status") != "done" and r.get("source") == "quality"
                and str(r.get("key", "")).startswith(key)]
        if not mine or (len(mine) == 1 and mine[0].get("key") == key):
            return 0
        keep = max(mine, key=lambda r: r["id"])
        keep["key"] = key
        for r in mine:
            if r is not keep:
                r["status"], r["done"] = "done", str(day)
                r["evidence"] = (r.get("evidence", "") + f" · done: same finding as #{keep['id']}").strip(" ·")
        store.save_actions(rows)
        return len(mine)


def _owner_moved(site: Site, sitemap: dict, d: str) -> list[str]:
    """Posts whose sitemap date is day `d` with no engine save on that day."""
    saves = engine_saves(site.domain, d)
    return [e.url for e in post_entries(site, sitemap)
            if _day(e.lastmod) == d and not any(r.get("date") == d for r in saves.get(norm_url(e.url), []))]


def exposed(rows: dict, clicks: dict | None) -> list[dict]:
    """Commercial-investigation pages with affiliate links that miss first-hand, author or methodology signals.
    `clicks` maps norm URL -> 28-day Search Console clicks; None when gsc_pages.csv is absent (left unvalued)."""
    out = []
    for k, r in rows.items():
        intent = r.get("intent")
        if intent not in REVIEW_INTENTS or not r.get("affiliate_links") or "first_hand" not in r:
            continue   # rows audited before these signals existed are re-audited within the week's rotation
        missing = [m for m, gap in (("first_hand", not r.get("first_hand") and not r.get("images_camera")),
                                    ("author", not r.get("author")), ("methodology", not r.get("methodology"))) if gap]
        if not missing:
            continue
        missing += [m for m, gap in (("own_photos", not r.get("images_own")), ("disclosure", not r.get("disclosure")),
                                     ("citations", not r.get("citations"))) if gap]
        out.append({"url": r.get("url") or "https://" + k, "title": r.get("title", ""), "intent": intent, "missing": missing,
                    "affiliate_links": r.get("affiliate_links", 0),
                    "clicks_28d": None if clicks is None else int(clicks.get(k, 0))})
    out.sort(key=lambda x: (-(x["clicks_28d"] or 0), -x["affiliate_links"], x["url"]))
    return out


def run(ctx, site: Site, sitemap: dict, links: set[str], sd) -> dict:
    """Write data/quality/<domain>.json and raise the edit-velocity action. `links` are the site's own URLs linked
    from the pages fetched today (nav and footer included)."""
    day = ctx.day
    qpath = store.data("quality", f"{site.domain}.json")
    prev = store.read_json(qpath, {}) or {}
    rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    signals = site_trust(site, sitemap, links, rows, prev.get("site_signals"))
    velocity = edit_velocity(site, sitemap, day, prev.get("edit_velocity"))
    clicks = {k: v.get("clicks", 0) for k, v in sd.pages.items()} if getattr(sd, "pages", None) else None
    try:
        content = content_findings(day, rows, previous=prev.get("content"))
    except Exception as exc:   # a malformed earlier record must not stop the crawl's quality step: keep it as it was
        ctx.log(f"[{site.domain}] content checks failed: {type(exc).__name__}: {str(exc)[:160]}")
        content = prev.get("content")
    out = {"day": str(day), "site_signals": signals, "edit_velocity": velocity, "exposed": exposed(rows, clicks),
           "content": content}
    store.write_json(qpath, out)

    merge_velocity_rows(site.domain, day)
    key, posts = velocity_key(site.domain), velocity.get("posts")
    recent = str(day - timedelta(days=ALERT_RECENT_DAYS - 1))
    bulk_days = [d for d in velocity.get("days", []) if owner_share(d, posts) > ALERT_SHARE]
    fresh = bool(post_entries(site, sitemap))   # today's sitemap was read: the 14-day window is current
    if bulk_days and fresh:   # the newest bulk day in the window, with the clicks its redated posts had (priority.py)
        d = max(bulk_days, key=lambda x: x["date"])
        urls = _owner_moved(site, sitemap, d["date"])
        at_risk = (sum(int((sd.pages.get(norm_url(u)) or {}).get("clicks", 0)) for u in urls)
                   if urls and getattr(sd, "pages", None) else None)
        velocity["bulk"] = {"date": d["date"], "owner_modified": d["modified"] - d.get("engine", 0), "engine": d.get("engine", 0),
                            "posts": posts, "visible": len(urls), "clicks_28d": at_risk, "urls": urls[:50]}
        store.write_json(qpath, out)
    spikes = [d for d in bulk_days if d["date"] >= recent]
    if spikes:
        d = max(spikes, key=lambda x: x["date"])
        owner = d["modified"] - d.get("engine", 0)
        engine = f" ({d['engine']} engine saves that day are not counted)" if d.get("engine") else ""
        text = (f"Stop bulk date changes: {owner} of {posts} posts ({owner / posts:.0%}) on {site.domain} changed their "
                f"sitemap date on {d['date']} without an engine save{engine}. Change a page's date only with a substantial "
                f"update (Google: {HELPFUL})")
        evidence = "; ".join(f"{x['date']}: {x['modified'] - x.get('engine', 0)} posts by hand"
                             + (f" + {x['engine']} engine saves" if x.get("engine") else "") for x in velocity["days"][-5:])
        row, created = store.add_action(site.domain, text, "quality", "Owner", link=f"https://{site.domain}/",
                                        evidence=evidence, impact=100.0, when=day, key=key)
        if not created and (row.get("action") != text or row.get("evidence") != evidence):
            with store.LOCK:
                rows = store.actions()
                for r in rows:
                    if r["id"] == row["id"]:
                        r["action"], r["evidence"] = text, evidence
                store.save_actions(rows)
    elif fresh and posts and not any(owner_share(x, posts) > ALERT_SHARE for x in velocity.get("days", [])):
        for r in store.open_actions(site.domain):   # 14 days without a bulk day: the ask is met
            if r.get("source") == "quality" and str(r.get("key", "")).startswith(key):
                store.close_action(r["id"], day, f"no bulk date change in the {WINDOW_DAYS} days to {day}: no day on which "
                                                 f"over {ALERT_SHARE:.0%} of posts changed their date by hand (engine saves not counted)")
    missing = [k for k, v in signals.items() if v is False]
    ctx.log(f"[{site.domain}] quality: {len(out['exposed'])} exposed pages · max edit share {velocity.get('max_share') or 0:.0%}"
            + (f" · no {', '.join(missing)} page" if missing else ""))
    return {"exposed": len(out["exposed"]), "max_share": velocity.get("max_share"), "alert": velocity.get("alert", False),
            "signals_missing": missing}


# ---------------- content checks: stale years and unverifiable first-person claims ----------------

CONTENT_PAGES_MAX = 400          # findings kept per site (most severe first)
WP_POSTS_MAX_PAGES = 50          # public REST pages read per site (100 posts each: at most 5,000 posts)
YEAR = re.compile(r"(?<![\d/.-])(20\d{2})(?![\d/]|-\d{2}-)")
# words just before a year that make it history, not a claim that the page is current
# a statistic's baseline year ("up from 41% in 2020", "compared with 2023", "vs. 2024") is history too
STAT_BEFORE = re.compile(r"\b(?:up|down|rising|falling|rose|fell|increased|decreased|climbed|dropped)\s+from\b[^.!?]{0,40}$"
                         r"|\bcompared\s+(?:to|with)\b[^.!?]{0,30}$|\b(?:vs\.?|versus)\s+(?:in\s+)?$", re.I)
QUOTES = ("\"", "“", "”", "'", "‘", "’", "«")
HISTORY_BEFORE = re.compile(r"(?:since|from|between|until|till|before|after|back in|founded in|launched in|released in|"
                            r"published in|established in|started in|began in|introduced in|announced in|history|"
                            r"©|copyright|\(c\)|est\.?)\s*(?:in\s+)?$", re.I)
RANGE_AFTER = re.compile(r"^\s*(?:[-–—/]|to\b|and\b|through\b)\s*(?:20)?\d{2}", re.I)
# a sentence written in the past tense is history ("Prices rose 20% in 2024.")
PAST = re.compile(r"\b(?:was|were|did|had|rose|fell|grew|dropped|launched|released|introduced|announced|changed|became|"
                  r"began|started|ended|happened|published|founded|acquired|updated its|reported)\b", re.I)
# first paragraph: a year framed as the page's present (a headline field needs no framing)
CURRENT_FRAME = re.compile(r"\b(?:best|top|ultimate|complete|updated?|latest|current|new|newest|as of|this year'?s?|right now|"
                           r"today|guide|review|picks|list|rankings?|edition)\b[^.!?]{0,60}$", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+")
BLOCK_TAG = re.compile(r"</?(?:p|li|h[1-6]|td|th|tr|div|section|article|aside|blockquote|ul|ol|table|figure|figcaption|"
                       r"details|summary|button|br|hr)\b[^>]*>", re.I)
# affiliate disclosures and shop boxes: "we earn" there is the disclosure, not a claim
DISCLOSURE = re.compile(r"amazon associate|qualifying purchases|affiliate (?:links?|commissions?)|at no (?:extra|additional) cost|"
                        r"earn(?:s)? (?:a )?(?:small )?commissions?|check (?:the )?price|on amazon\b", re.I)
# a full date ("October 1, 2025", "1 October 2025", "Oct 2025") is a dated statement, not a claim to be current
MONTH_BEFORE = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?$"
                          r"|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?,?\s+$", re.I)
# case-sensitive: "I", and "us" only in lower case (never "US", the country)
FIRST_PERSON = re.compile(r"\b(?:I|I'(?:ve|m|d)|[Mm]e|[Mm]y|[Ww]e|[Ww]e'(?:ve|re|d)|us|[Oo]ur)\b")
MONEY = re.compile(r"(?:[$€£]\s?(\d[\d,]*(?:\.\d+)?)\s?(k|m|million|billion|thousand)?\b"
                   r"|\b(\d[\d,]*(?:\.\d+)?)\s?(k|m|million|billion|thousand)?\s?(?:usd|eur|gbp|dollars|euros|pounds sterling)\b)", re.I)
EARN_VERB = re.compile(r"\b(?:made|make|earned|earn|generated|grossed|netted|banked|cleared|profited|brought in|pulled in|"
                       r"took home|pocketed)\b", re.I)
EARN_NOUN = re.compile(r"\b(?:revenue|income|profits?|earnings|commissions?)\b", re.I)
SPEND = re.compile(r"\b(?:spent|invested|paid|lost|saved|blew|wasted|dropped)\b", re.I)
# a claim about the author's own work without a pronoun ("This strategy generated $847,000 in revenue")
SELF = re.compile(r"\b(?:this|these|that)\s+(?:exact\s+|same\s+)?(?:strateg(?:y|ies)|method|site|blog|system|approach|post|"
                  r"guide|funnel|campaign|business|store|channel|page|course)\b|\bclients?\b", re.I)
IN_REVENUE = re.compile(r"\bin\s+(?:revenue|sales|profits?|earnings|commissions?|income)\b", re.I)
RESULT = re.compile(r"\b(?:increased|grew|boosted|doubled|tripled|quadrupled|went from|jumped|skyrocketed|lost|gained|"
                    r"dropped)\b[^.!?]{0,80}?(?:\b\d[\d,.]*\s?%|\b\d[\d,.]*\s?x\b|\b\d[\d,]*\s?(?:visitors|subscribers|"
                    r"followers|clicks|sessions|pageviews|leads|customers|sales|pounds|lbs|kg|kilos)\b)", re.I)


def _amount(m: re.Match) -> float:
    num, unit = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
    try:
        v = float((num or "0").replace(",", ""))
    except ValueError:
        return 0.0
    return v * {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "billion": 1e9}.get((unit or "").lower(), 1)


def _clean(s: str) -> str:
    t = H.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    return " ".join(t.replace("’", "'").replace("‘", "'").split())


def _segments(text: str) -> list[str]:
    """Visible text cut at block boundaries (paragraphs, list items, headings, cells, boxes), scripts and styles left
    out, so a product box or a heading never runs into the next sentence."""
    t = re.sub(r"<(script|style|noscript|template)\b.*?</\1\s*>", " ", text or "", flags=re.S | re.I)
    t = BLOCK_TAG.sub("\n", t)
    return [s for s in (_clean(x) for x in t.split("\n")) if s]


def stale_years(text: str, year: int, where: str) -> list[dict]:
    """Past years (year - 1 or older) that `text` presents as current. `where` is title, h1, h2 or intro: a headline
    field presents any year it carries unless it is history or a range; the first paragraph only when the year ends a
    present-tense sentence ("... that work in 2025.") or follows a framing word ("best ... 2025", "updated 2025")."""
    text = _clean(text)
    if not text:
        return []
    out = []
    for sent in (SENTENCE.split(text) if where == "intro" else [text]):
        years = [int(y) for y in YEAR.findall(sent)]
        if any(y >= year for y in years):     # the same field names this year or later: a comparison, not a stale claim
            continue
        for m in YEAR.finditer(sent):
            y = int(m.group(1))
            if not 2000 <= y <= year - 1:
                continue
            before, after = sent[:m.start()], sent[m.end():]
            if (HISTORY_BEFORE.search(before) or RANGE_AFTER.match(after) or re.search(r"[-–—]\s*$", before)
                    or MONTH_BEFORE.search(before) or STAT_BEFORE.search(before)):
                continue
            if where == "intro":
                if PAST.search(sent) or DISCLOSURE.search(sent):   # history, or a shop box in front of the text
                    continue
                at_end = re.match(r"\s*(?:[.!?:)]|$)", after) is not None and re.search(r"\b(?:in|for|of)\s+$", before)
                lead = re.match(r"\s*(?:in|for)\s*$", before, re.I) is not None   # "In 2025, ..." opens a history sentence
                if lead or not (at_end or CURRENT_FRAME.search(before)):
                    continue
            out.append({"where": where, "year": y, "text": sent[:200]})
            break
    return out


def claims(text: str) -> list[dict]:
    """First-person money and result claims, one per sentence: earnings of 100 or more, spending of 1,000 or more,
    an amount "in revenue/sales/profit" with an earning verb, or a growth figure (%, x, visitors, pounds)."""
    out, seen = [], set()
    for sent in (s for seg in _segments(text) for s in SENTENCE.split(seg)):
        # a question ("Can I make $5,000 a month?") or a quotation ("“I made $X,” one reader wrote") is not the author's claim
        if len(sent) < 12 or sent in seen or DISCLOSURE.search(sent) or sent.rstrip().endswith("?") or sent.lstrip()[:1] in QUOTES:
            continue
        seen.add(sent)
        first = FIRST_PERSON.search(sent) is not None
        money = [(_amount(m), m) for m in MONEY.finditer(sent)]
        big = max((a for a, _ in money), default=0.0)
        kind = ""
        earns = EARN_VERB.search(sent) is not None
        if money and ((first and (earns or EARN_NOUN.search(sent)) and big >= 100) or (first and SPEND.search(sent) and big >= 1000)
                      or ((first or SELF.search(sent)) and IN_REVENUE.search(sent) and earns and big >= 1000)):
            kind = "money"
        elif first and RESULT.search(sent):
            kind = "result"
        if kind:
            out.append({"kind": kind, "text": sent[:240]})
    return out


def _first_paragraph(html_: str) -> str:
    for m in re.finditer(r"<p\b[^>]*>(.*?)</p\s*>", html_ or "", re.S | re.I):
        t = _clean(m.group(1))
        if len(t.split()) >= 8 and not DISCLOSURE.search(t):   # the first real paragraph, not a disclosure or shop box
            return t
    return ""


def page_findings(url: str, title: str = "", h1: str = "", h2s=(), intro: str = "", body: str = "", year: int = 0,
                  source: str = "audit") -> dict | None:
    """One page's stale years and claims, or None when it has neither."""
    years = []
    for where, text in [("title", title), ("h1", h1), *(("h2", h) for h in h2s), ("intro", intro)]:
        if text and not (where == "h1" and _clean(text) == _clean(title)):
            years += stale_years(text, year, where)
    found = claims(body or intro)
    if not years and not found:
        return None
    return {"url": url, "title": _clean(title or h1)[:200], "source": source,
            "stale_years": [{**y, "source": source} for y in years[:6]], "claims": [{**c, "source": source} for c in found[:6]]}


def fetch_posts(domain: str, max_pages: int = WP_POSTS_MAX_PAGES, get=None) -> tuple[list[dict] | None, bool]:
    """Published posts from the site's public WordPress REST listing (no login, read-only): ([{url, title, html, modified}],
    complete) (v15: with each post's modified date). Pages are read until the listing ends, at most `max_pages` x 100 posts. `complete` is False when the
    listing stopped early (an error part-way, or the cap): the caller keeps earlier findings for the posts it did not
    read. (None, False) when nothing could be read (not WordPress, blocked, a network error)."""
    from .http import BROWSER
    get = get or requests.get
    out: list[dict] = []
    for page in range(1, max_pages + 1):
        try:
            r = get(f"https://{domain}/wp-json/wp/v2/posts", params={"per_page": 100, "page": page, "_fields": "link,title,content,modified"},
                    headers={"User-Agent": BROWSER}, timeout=60)
        except requests.RequestException:
            return out or None, False
        if r.status_code == 400 and page > 1:          # past the last page
            return out, True
        if r.status_code != 200:
            return out or None, False
        try:
            items = r.json()
        except ValueError:
            return out or None, False
        if not isinstance(items, list):
            return out or None, False
        for it in items:
            if isinstance(it, dict) and it.get("link"):
                out.append({"url": it["link"], "title": ((it.get("title") or {}).get("rendered") or ""),
                            "html": ((it.get("content") or {}).get("rendered") or ""),
                            "modified": str(it.get("modified") or "")})
        total = r.headers.get("X-WP-TotalPages")
        if len(items) < 100 or (total and str(total).isdigit() and page >= int(total)):
            return out, True
    return out, False                                  # the cap: more posts may follow


def refreshable(p: dict) -> bool:
    """A refresh can act on the page: a claim, or a stale year in an H2 or the first paragraph. A year only in the
    post title or H1 is outside the post content a refresh edits: it is recorded as information, never drafted."""
    return bool(p.get("claims")) or any(y.get("where") in ("h2", "intro") for y in p.get("stale_years", []))


TITLE_ONLY_INFO = ("the past year is only in the post title or H1, which a content refresh cannot change: change it in "
                   "WordPress together with a real update of the page")


def findings_key(p: dict | None) -> str:
    """A short fingerprint of a page's findings: unchanged findings, unchanged key (a rejected draft stays rejected)."""
    p = p if isinstance(p, dict) else {}
    parts = sorted(f"y:{y.get('where')}:{y.get('year')}" for y in p.get("stale_years", []) if isinstance(y, dict)) + \
        sorted("c:" + re.sub(r"\W+", "", str(c.get("text", "")).lower())[:80] for c in p.get("claims", []) if isinstance(c, dict))
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:12] if parts else ""


def _severity(p: dict) -> tuple:
    head = sum(1 for y in p.get("stale_years", []) if y["where"] in ("title", "h1"))
    return (not refreshable(p), -len(p.get("claims", [])), -head, -len(p.get("stale_years", [])), p["url"])


def content_findings(day: date, rows: dict, posts: list[dict] | None = None, previous: dict | None = None,
                     complete: bool = True) -> dict:
    """data/quality/<domain>.json "content": findings from the crawl audit rows (title, H1, intro) merged with those
    from the WordPress post listing (title, H2s, first paragraph, full text). Without a fresh listing (`posts` None)
    the last listing's findings stand, with the day they were read; after a partial listing (`complete` False) they
    stand for the posts it did not reach."""
    previous = previous if isinstance(previous, dict) else {}
    year = day.year
    pages: dict[str, dict] = {}

    def merge(f: dict | None) -> None:
        if not f:
            return
        k = norm_url(f["url"])
        cur = pages.get(k)
        if cur is None:
            pages[k] = f
            return
        seen = {(y["where"], y["year"]) for y in cur["stale_years"]}
        cur["stale_years"] += [y for y in f["stale_years"] if (y["where"], y["year"]) not in seen]
        same = lambda t: re.sub(r"\W+", "", t.lower())[:80]   # the audit intro and the post text quote differently
        texts = {same(c["text"]) for c in cur["claims"]}
        cur["claims"] += [c for c in f["claims"] if same(c["text"]) not in texts]
        cur["title"] = cur["title"] or f["title"]
        cur["source"] = "+".join(sorted(set(cur["source"].split("+")) | set(f["source"].split("+"))))

    # the last listing's findings as read then (audit findings are re-derived from today's rows below)
    kept = [{"url": p["url"], "title": p.get("title", ""), "source": "wordpress",
             "stale_years": [dict(y) for y in p.get("stale_years", []) if isinstance(y, dict) and y.get("source") == "wordpress"
                             and isinstance(y.get("year"), int) and y["year"] <= year - 1],
             "claims": [dict(c) for c in p.get("claims", []) if isinstance(c, dict) and c.get("source") == "wordpress"]}
            for p in previous.get("pages", []) if isinstance(p, dict) and p.get("url") and "wordpress" in str(p.get("source", ""))]
    if posts is not None:
        wp = [page_findings(p["url"], title=p.get("title", ""), h2s=[_clean(h) for h in re.findall(r"<h2\b[^>]*>(.*?)</h2\s*>", p.get("html", ""), re.S | re.I)],
                            intro=_first_paragraph(p.get("html", "")), body=p.get("html", ""), year=year, source="wordpress")
              for p in posts]
        if not complete:
            read = {norm_url(p["url"]) for p in posts}
            wp += [p for p in kept if norm_url(p["url"]) not in read]
        wp_day, wp_count = str(day), len(posts)
    else:
        wp, wp_day, wp_count = kept, previous.get("wordpress_day"), previous.get("wordpress_posts")
    for f in wp:
        merge(f)
    for r in rows.values():
        if isinstance(r, dict) and r.get("url") and r.get("status", 200) == 200:
            merge(page_findings(r["url"], title=r.get("title", ""), h1=r.get("h1", ""), intro=r.get("intro", ""), year=year))
    out = sorted((p for p in pages.values() if p["stale_years"] or p["claims"]), key=_severity)
    for p in out:
        p["refreshable"] = refreshable(p)
        if p["refreshable"]:
            p.pop("info", None)
        else:
            p["info"] = TITLE_ONLY_INFO
    return {"day": str(day), "year": year, "audited": len(rows), "wordpress_day": wp_day, "wordpress_posts": wp_count,
            "wordpress_complete": complete if posts is not None else previous.get("wordpress_complete"),
            "stale_year_pages": sum(1 for p in out if p["stale_years"]), "claim_pages": sum(1 for p in out if p["claims"]),
            "refreshable_pages": sum(1 for p in out if p["refreshable"]), "info_only_pages": sum(1 for p in out if not p["refreshable"]),
            "pages": out[:CONTENT_PAGES_MAX]}


def scan_content(site: Site, day: date, get=None, sink: list | None = None) -> dict:
    """Read the site's WordPress posts (public listing) and write the merged content findings. Returns them; the posts
    read ({url, title, html}) go into `sink` when one is given (Tier A's section checks read them, no second listing)."""
    qpath = store.data("quality", f"{site.domain}.json")
    data = store.read_json(qpath, {}) or {}
    rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    posts, complete = fetch_posts(site.domain, get=get) if site.wordpress else (None, False)
    if sink is not None and posts:
        sink.extend(posts)
    data["content"] = content_findings(day, rows, posts=posts, previous=data.get("content"), complete=complete)
    store.write_json(qpath, data)
    return data["content"]


def page_content(domain: str, url: str) -> dict | None:
    """The content findings recorded for one page, None when it has none."""
    data = store.read_json(store.data("quality", f"{domain}.json"), {}) or {}
    data = data if isinstance(data, dict) else {}
    content = data.get("content") if isinstance(data.get("content"), dict) else {}
    k = norm_url(url)
    return next((p for p in content.get("pages", []) if isinstance(p, dict) and p.get("url") and norm_url(p["url"]) == k), None)


def refresh_targets(domain: str) -> list[dict]:
    """Pages a refresh can act on, most severe first (claims, then a stale year in an H2 or the first paragraph).
    Pages whose only finding is in the post title or H1 are information in the file, not drafting targets."""
    data = store.read_json(store.data("quality", f"{domain}.json"), {}) or {}
    data = data if isinstance(data, dict) else {}
    content = data.get("content") if isinstance(data.get("content"), dict) else {}
    return [p for p in content.get("pages", []) if isinstance(p, dict) and p.get("url") and refreshable(p)]
