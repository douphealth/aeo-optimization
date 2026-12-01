"""Site-level quality signals (contract C4): `data/quality/<domain>.json`, written by the crawler each morning.

- site_signals: does the site say who is behind it and how it works (about, editorial or review policy, author
  pages, contact)? Read from the sitemap and the links on the pages fetched today.
- edit_velocity: the share of posts whose sitemap lastmod moved, per day over the last 14 days. Google asks not to
  change a page's date without a substantial change; a day above 10% raises one owner action.
- exposed: best / vs / review / alternatives / top-N pages with affiliate links that miss first-hand, author or
  methodology signals, most Search Console clicks first.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta
from urllib.parse import urlsplit

from . import store
from .config import Site, norm_url
from .score import HELPFUL, REVIEW_INTENTS

WINDOW_DAYS = 14
ALERT_SHARE = 0.10
ALERT_RECENT_DAYS = 3        # raise an action for a spike this new; older days stay in the file only
# results of an engine write that moved the post's modified date (a refresh is a real content change: not listed)
SAVED = ("live", "saved", "unconfirmed")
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


def engine_saves(domain: str, since: str = "") -> dict[str, list[dict]]:
    """Engine writes that moved a post's modified date (FAQ markup, answer boxes, internal links), by norm URL,
    dated `since` or later. Refreshes are left out: they are substantive changes and count as real edits."""
    out: dict[str, list[dict]] = {}
    for r in store.read_json(store.data("fixes", f"{domain}.json"), []) or []:
        if r.get("url") and r.get("result") in SAVED and r.get("fix") != "refresh" and str(r.get("date", "")) >= since[:10]:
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
    return {"days": days, "max_share": max_share, "alert": max_share > ALERT_SHARE, "posts": len(posts)}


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
    own = {u for u in [*sitemap, *links] if site.owns(u)}
    signals = site_signals(own)
    if not own and prev.get("site_signals"):
        signals = prev["site_signals"]   # nothing fetched today: yesterday's reading still stands
    velocity = edit_velocity(site, sitemap, day, prev.get("edit_velocity"))
    rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    clicks = {k: v.get("clicks", 0) for k, v in sd.pages.items()} if getattr(sd, "pages", None) else None
    out = {"day": str(day), "site_signals": signals, "edit_velocity": velocity, "exposed": exposed(rows, clicks)}
    store.write_json(qpath, out)

    recent = str(day - timedelta(days=ALERT_RECENT_DAYS - 1))
    spikes = [d for d in velocity.get("days", []) if d["share"] > ALERT_SHARE and d["date"] >= recent]
    if spikes:
        d = max(spikes, key=lambda x: x["date"])
        engine = f", {d['engine']} of them engine saves" if d.get("engine") else ""
        store.add_action(site.domain,
                         f"Stop bulk date changes: {d['modified']} of {velocity['posts']} posts ({d['share']:.0%}) on {site.domain} "
                         f"changed their sitemap date on {d['date']}{engine}. Change a page's date only with a substantial update "
                         f"(Google: {HELPFUL})", "quality", "Owner", link=f"https://{site.domain}/",
                         evidence="; ".join(f"{x['date']}: {x['modified']} posts ({x['share']:.0%})" for x in velocity["days"][-5:]),
                         impact=100.0, when=day, key=f"edit velocity {site.domain} {d['date']}")
    missing = [k for k, v in signals.items() if v is False]
    ctx.log(f"[{site.domain}] quality: {len(out['exposed'])} exposed pages · max edit share {velocity.get('max_share') or 0:.0%}"
            + (f" · no {', '.join(missing)} page" if missing else ""))
    return {"exposed": len(out["exposed"]), "max_share": velocity.get("max_share"), "alert": velocity.get("alert", False),
            "signals_missing": missing}
