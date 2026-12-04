"""Site-level quality signals (contract C4): `data/quality/<domain>.json`, written by the crawler each morning.

- site_signals: does the site say who is behind it and how it works (about, editorial or review policy, author
  pages, contact)? Read from the sitemap, the links on the pages fetched today and the audited bylines.
- edit_velocity: the share of posts whose sitemap lastmod moved, per day over the last 14 days. Google asks not to
  change a page's date without a substantial change; a day when over 10% moved without an engine save (data/fixes,
  counted apart) raises one owner action per site (key "edit velocity <domain>"), closed after 14 days with no such day.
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
    out = {"day": str(day), "site_signals": signals, "edit_velocity": velocity, "exposed": exposed(rows, clicks)}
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
