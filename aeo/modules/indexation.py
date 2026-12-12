"""Indexation (weekly, Monday; URL Inspection refreshes daily with the API): get pages into Google's index.

A page that is not indexed cannot rank or be cited. This module joins Google's own verdict per URL
(Search Console URL Inspection, from the API or the portfolio repository) with the engine's crawl of the
same page, and says why each page is out and what moves it in:

  technical     noindex, 404 / soft 404, redirects, robots blocks, Google picking another canonical:
                fix or drop from the sitemap (high confidence, fast)
  unknown       Google has never seen the URL: discovery. In a sitemap Google reads? Linked from indexed pages?
  discovered    Google knows the URL and has not crawled it: crawl demand. Links from indexed pages with traffic
  crawled       Google crawled it and chose not to index it: page value. Thin, low answer score, duplicate
                title, or near-identical to another page → improve, merge, or noindex the weakest

Site-level: the index rate, and when most URLs are out, an explicit "concentrate" recommendation (merge or
noindex the weakest pages so crawl and quality signals go to the best ones). Pruning is never automatic.

Site suppression: per-URL diagnosis assumes Google is still crawling the site. When Google indexes under 5% of 40+
sitemap URLs, has crawled under 10% of them within 30 days of their inspection (`crawl_recency`), and 5+ URLs it has
never seen are linked from pages it crawled after the link was there (`linked_unknown`), discovery is not the
problem: Google has stopped coming. That is consistent with a site-level demotion (possibly a manual action, which only
the owner can see), so the per-page discovery and concentrate asks are dropped (closed once, with the reason) and the owner gets the
Search Console checks instead. Once the owner has recorded those checks (data/google/search-console-checks.json, aeo/
scchecks.py) with no manual action or security issue within 90 days, nothing is asked again: the ask becomes a watch
item (executor info) that states the observation (N of M sitemap URLs indexed, K crawled in 30 days, no manual action
or security issue as of <date>) apart from the hypothesis (CAUSE_HYPOTHESIS: most likely an algorithmic quality
assessment, not proven; Search Console only rules out a manual action and security issues), with the content-triage
queue as the remedy. URL Inspection refreshes (searchdata.refresh_index, daily) append a history row each
time (`record_history`), with crawl_recency: Google crawling again is the recovery signal, raised when it moves.

noindex_live (WordPress sites): published posts from the public REST API (read-only, ~1 request a second, cached
7 days) against the sitemap, with up to 20 of the posts outside it fetched for meta robots.
"""
from __future__ import annotations

import json
import re
import time
import zlib
from collections import Counter
from datetime import date, timedelta
from urllib.parse import urlsplit

from .. import scchecks, store
from ..config import Site, norm_url
from ..http import fetch
from ..page import parse as parse_page
from ..searchdata import load as load_search
from . import Ctx, publish

MIN_MEASURED = 10
BUCKETS = ("indexed", "technical", "unknown", "discovered", "crawled", "canonical_ok", "other")
# site suppression: all four must hold
SUPPRESS_RATE = 0.05          # indexed share of the sitemap below this
SUPPRESS_MIN_TOTAL = 40       # sitemap URLs inspected, at least
SUPPRESS_RECENCY = 0.10       # share of them Google crawled within RECENT_DAYS of their inspection, below this
SUPPRESS_LINKED = 5           # unknown URLs linked from a page Google crawled after the link was there, at least
RECENT_DAYS = 30
CANARY_FIXED = 20             # fixed canary URLs per suppressed site, inspected every run with the homepage-linked unknowns
CANARY_HOME_MAX = 40
HISTORY_KEEP = 400            # history rows (one per inspection refresh, so about a year of daily runs)
SIGNAL_DAYS = 28              # a crawl_recency move is compared with the oldest row this recent
SIGNAL_MIN_POINTS = 0.05      # ... and must be 5+ points and a 1.5x change to count
SIGNAL_RATIO = 1.5
# the remedy a suppressed site gets once the owner's Search Console checks found no manual action (scchecks)
TRIAGE_REMEDY = ("the engine's content-triage queue (URL triage, `aeo triage`: improve, merge or noindex the weakest "
                 "pages, so crawl and quality signals go to the best ones)")
# v13: what the owner's Search Console checks rule out is a manual action and security issues, nothing more; why Google
# crawls a site so little is a hypothesis, never stated as fact (CAUSE_SHORT for one-line posts)
CAUSE_SHORT = "most likely an algorithmic quality assessment, not proven"
CAUSE_HYPOTHESIS = (f"cause: {CAUSE_SHORT} (Search Console rules out only a manual action and security issues)")
# before the owner's checks are on file: what is observed, and the hypothesis (a manual action is still possible)
SITEWIDE_HYPOTHESIS = ("a site-level cause is likely (a manual action, which only the owner can see, or an algorithmic "
                       "quality assessment), not proven")
RECOVERY_RATE = 0.5          # v21: under this share indexed, the per-URL recovery cohort is built (aeo/recovery.py)
WATCH_KEYS = ("site_suppression", "crawl_dropped", "crawl_resumed")   # their open row takes today's text
INVENTORY_DAYS = 7            # the WordPress post list is re-read weekly
INVENTORY_MAX_PAGES = 60      # 6,000 posts
INVENTORY_SAMPLE = 20         # posts outside the sitemap fetched for meta robots
INLINK_SAMPLE = 30            # indexable sitemap pages fetched for their links to posts outside the sitemap
_sleep = time.sleep           # tests replace it


def bucket(row: dict) -> str:
    cov = (row.get("coverage") or "").lower()
    if row.get("verdict") == "PASS" or cov.startswith(("submitted and indexed", "indexed")):
        return "indexed"
    if "unknown to google" in cov:
        return "unknown"
    if cov.startswith("discovered"):
        return "discovered"
    if cov.startswith("crawled"):
        return "crawled"
    if "alternate page with proper canonical" in cov:
        return "canonical_ok"
    if any(k in cov for k in ("noindex", "404", "redirect", "robots", "server error", "duplicate", "soft 404", "blocked", "access")):
        return "technical"
    return "other"


def _title_key(t: str) -> str:
    t = re.split(r"\s[|\-–—]\s", t or "")[0]
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


UTILITY = re.compile(r"/(search|archive|archives|tag|tags|category|categories|author|page/\d+|feed|cart|checkout|my-account|account|login|"
                     r"wp-login\.php|privacy(-policy)?|terms(-of-(service|use))?|terms-and-conditions|disclaimer|cookie(-policy)?|"
                     r"affiliate-disclosure|disclosure|contact(-us)?|sitemap)(/|$)", re.I)


def is_utility(url: str) -> bool:
    return bool(UTILITY.search(urlsplit(url).path or "/"))


def stale_verdict(row: dict, audit: dict | None) -> bool:
    """Google's technical verdict (noindex, 404, 5xx, redirect) is older than today's crawl, which finds the page
    answering 200 with no redirect and no noindex: Google has simply not recrawled it since the fix."""
    a = audit or {}
    if bucket(row) != "technical" or not a or a.get("status") != 200 or a.get("redirects"):
        return False
    cov = (row.get("coverage") or "").lower()
    if "soft 404" in cov or not any(k in cov for k in ("noindex", "404", "not found", "server error", "5xx", "redirect")):
        return False                      # a soft 404 is a 200 by definition: today's 200 does not contradict it
    if any((i.get("code") if isinstance(i, dict) else "") == "noindex" for i in a.get("issues") or []):
        return False
    seen = row.get("last_crawl") or ""
    return bool(seen) and str(a.get("checked") or "") > seen


def diagnose(row: dict, audit: dict | None, dup_titles: set[str], in_sitemap: bool) -> tuple[str, str, str]:
    """(reason, action, owner) for one URL that is not indexed."""
    b, cov = bucket(row), row.get("coverage", "")
    a = audit or {}
    words, score, inlinks = a.get("words") or 0, a.get("score"), a.get("inlinks")
    if stale_verdict(row, a):
        return (f"Google's last crawl ({row.get('last_crawl')}) saw: {cov}; the crawl on {a.get('checked')} finds it indexable",
                "get it recrawled: keep it in the sitemap with a fresh lastmod, link it from indexed pages, and request indexing "
                "for the busiest ones in Search Console", "agent")
    if b in ("unknown", "discovered", "crawled") and is_utility(row.get("url", "")):
        return f"{cov} · a utility page, not content", "nothing to win here: keep it out of the sitemap so crawl goes to content pages", "Eng"
    if b == "technical":
        low = cov.lower()
        if "noindex" in low:
            return cov, "remove the noindex if this page should rank, otherwise drop it from the sitemap", "owner"
        if "404" in low or "soft 404" in low:
            return cov, "restore the page or 301 it to the closest live page, and drop the old URL from the sitemap", "Eng"
        if "redirect" in low:
            return cov, "list the final URL in the sitemap instead of the redirecting one", "Eng"
        if "robots" in low:
            return cov, "unblock it in robots.txt or drop it from the sitemap", "Eng"
        if "401" in low or "unauthorized" in low:
            return cov, "the page asks Googlebot to log in: make it public or drop it from the sitemap", "Eng"
        if "403" in low or "forbidden" in low or "access" in low:
            return cov, "Googlebot is refused (403): let verified Googlebot through the firewall or bot protection", "Eng"
        if "removal" in low:
            return cov, "a removal request hides it: cancel it in Search Console > Removals if the page should show", "owner"
        if "5xx" in low or "server error" in low:
            return cov, "the server errors for Googlebot: check the logs for this URL and fix the error", "Eng"
        if "4xx" in low or "blocked" in low:
            return cov, "the page returns an error to Googlebot: fix it or drop it from the sitemap", "Eng"
        if "duplicate" in low:
            gc = row.get("google_canonical") or "another URL"
            return f"{cov} (Google chose {gc})", "make the canonical, internal links and sitemap agree on one URL, or merge the two pages", "agent"
        return cov, "check URL Inspection and fix the reported problem", "Eng"
    if b == "unknown":
        why = []
        if not in_sitemap:
            why.append("not in the sitemap")
        if inlinks == 0:
            why.append("no internal links")
        reason = "Google has never seen it" + (f" ({', '.join(why)})" if why else " (in the sitemap, so Google has deprioritized it)")
        return reason, "link to it from 2-3 indexed pages on the same topic" + (" and add it to the sitemap" if not in_sitemap else ""), "agent"
    if b == "discovered":
        reason = "Google knows it but has not crawled it (crawl demand)" + (" · orphan: no internal links" if inlinks == 0 else "")
        return reason, "link to it from indexed pages that get impressions; it competes for crawl with every weaker URL on the site", "agent"
    if b == "crawled":
        why = []
        if words and words < 500:
            why.append(f"thin ({words} words)")
        if isinstance(score, (int, float)) and score < 70:
            why.append(f"AEO score {score}")
        if _title_key(a.get("title", "")) in dup_titles:
            why.append("title duplicates another page")
        if inlinks == 0:
            why.append("orphan")
        reason = "crawled, not indexed" + (f": {', '.join(why)}" if why else ": Google judged it not worth indexing yet")
        if words and words < 300:
            action = "merge it into the strongest page on the topic (301), or noindex it"
        elif why:
            action = "make it the best answer on its topic: answer-first intro, specifics only this site has, sources, and links from indexed pages"
        else:
            action = "add what competing results lack (first-hand detail, data, comparison table) and link to it from indexed pages"
        return reason, action, "agent"
    return cov or "unknown state", "check URL Inspection", "owner"


def portfolio_per_page(cfg) -> tuple[float, float, int] | None:
    """Clicks per indexed page across the sites that have enough indexed pages to measure it."""
    clicks, pages = 0.0, 0
    for s in cfg.sites:
        sd = load_search(s.domain)
        idx = [k for k, r in sd.index.items() if bucket(r) == "indexed"]
        if len(idx) >= MIN_MEASURED:
            clicks += sum((sd.pages.get(k) or {}).get("clicks", 0) for k in idx)
            pages += len(idx)
    return (clicks / pages, clicks, pages) if pages else None


# ---------------- site suppression ----------------

def _iso(s) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10]) if s else None
    except ValueError:
        return None


def crawl_recency(rows: dict) -> dict:
    """How many URLs Google crawled within RECENT_DAYS of their own inspection date (each row's last_crawl as
    URL Inspection reported it on that day)."""
    recent = 0
    for r in rows.values():
        seen, asked = _iso(r.get("last_crawl")), _iso(r.get("inspected"))
        if seen and asked and seen >= asked - timedelta(days=RECENT_DAYS):
            recent += 1
    return {"recent": recent, "total": len(rows), "share": round(recent / len(rows), 3) if rows else None}


def linked_unknown(rows: dict, index: dict, audit_rows: dict) -> dict[str, list[str]]:
    """{unknown sitemap URL key: [source URLs]} for URLs Google has never seen although a page it crawled links to
    them, and crawled after the link was there: the source's last crawl is on or after its last change (modified,
    else published), so the copy Google fetched is the one the engine's crawl read the link from."""
    unknown = {k for k, r in rows.items() if bucket(r) == "unknown"}
    out: dict[str, list[str]] = {}
    if not unknown:
        return out
    for k, a in audit_rows.items():
        seen = _iso((index.get(k) or {}).get("last_crawl"))
        changed = _iso(a.get("modified") or a.get("published"))
        if not seen or not changed or seen < changed:
            continue
        for t in set(a.get("links") or []) & unknown:
            out.setdefault(t, []).append(a.get("url") or k)
    return out


def suppression(rows: dict, index: dict, audit_rows: dict) -> dict:
    """The site-level test (module docstring): the evidence, and whether all four conditions hold."""
    total = len(rows)
    indexed = sum(1 for r in rows.values() if bucket(r) == "indexed")
    rec = crawl_recency(rows)
    linked = linked_unknown(rows, index, audit_rows)
    rate = indexed / total if total else 0.0
    hit = (total >= SUPPRESS_MIN_TOTAL and rate < SUPPRESS_RATE and rec["share"] is not None
           and rec["share"] < SUPPRESS_RECENCY and len(linked) >= SUPPRESS_LINKED)
    examples = sorted(linked.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:5]
    return {"suppressed": bool(hit), "total": total, "indexed": indexed, "rate": round(rate, 3),
            "crawl_recency": rec["share"], "crawled_30d": rec["recent"], "linked_unknown": len(linked),
            "linked_examples": [{"url": (audit_rows.get(t) or {}).get("url") or t, "linked_from": sorted(s)[:3]} for t, s in examples]}


def _sitemap_rows(index: dict, crawl_state: dict) -> dict:
    sitemap = set(crawl_state.get("sitemap_urls", []))
    return {k: r for k, r in index.items() if not sitemap or k in sitemap}


def _history_path(domain: str):
    return store.data("indexation", "history", f"{domain}.json")


def _history_row(day: date, sup: dict, rows: dict, source: str) -> dict:
    return {"date": str(day), "inspected": max((r.get("inspected", "") for r in rows.values()), default=""),
            "total": sup["total"], "indexed": sup["indexed"], "counts": dict(Counter(bucket(r) for r in rows.values())),
            "crawl_recency": sup["crawl_recency"], "crawled_30d": sup["crawled_30d"], "linked_unknown": sup["linked_unknown"],
            "suppressed": sup["suppressed"], "source": source}


def append_history(domain: str, row: dict) -> list[dict]:
    """One row per day (a later refresh the same day replaces it), oldest first."""
    hist = [h for h in store.read_json(_history_path(domain), []) or [] if isinstance(h, dict)]
    if hist and hist[-1].get("date") == row["date"]:
        hist[-1] = {**hist[-1], **row}
    else:
        hist.append(row)
    hist = hist[-HISTORY_KEEP:]
    store.write_json(_history_path(domain), hist)
    return hist


def crawl_signal(hist: list[dict]) -> dict | None:
    """Google's crawl of the sitemap moving: the newest crawl_recency against the oldest one within SIGNAL_DAYS.
    {"direction": "resumed"|"dropped", "from", "to", "since"} or None."""
    rows = [h for h in hist if isinstance(h.get("crawl_recency"), (int, float)) and h.get("date")]
    if len(rows) < 2:
        return None
    last = rows[-1]
    cut = str(date.fromisoformat(last["date"]) - timedelta(days=SIGNAL_DAYS))
    base = next((h for h in rows if h["date"] >= cut), None)
    if base is None or base is last:
        return None
    a, b = float(base["crawl_recency"]), float(last["crawl_recency"])
    if b - a >= SIGNAL_MIN_POINTS and b >= a * SIGNAL_RATIO:
        direction = "resumed"
    elif a - b >= SIGNAL_MIN_POINTS and a >= b * SIGNAL_RATIO:
        direction = "dropped"
    else:
        return None
    return {"direction": direction, "from": a, "to": b, "since": base["date"], "on": last["date"],
            "suppressed": bool(base.get("suppressed"))}


def signal_finding(sig: dict, checked: str | None = None) -> dict:
    """`checked`: the day the owner read no manual action and no security issue in Search Console
    (scchecks.manual_clear); the finding is then a watch item that asks for no check."""
    if sig["direction"] == "resumed":
        what = (f"Google is crawling the sitemap again: {sig['to']:.0%} of its URLs crawled within 30 days of inspection on "
                f"{sig['on']}, against {sig['from']:.0%} on {sig['since']}"
                + (" (the recovery signal after the suppression)" if sig["suppressed"] else "")
                + (": watch; the engine's URL Inspection history follows it, judge indexing again once it holds for two weeks"
                   if checked else ": watch Search Console > Pages and Crawl stats; judge indexing again once it holds for two weeks"))
    elif checked:
        what = (f"Google's crawl of the sitemap fell: {sig['to']:.0%} of its URLs crawled within 30 days of inspection on "
                f"{sig['on']}, against {sig['from']:.0%} on {sig['since']}; no manual action or security issue as of "
                f"{checked}. {CAUSE_HYPOTHESIS[0].upper() + CAUSE_HYPOTHESIS[1:]}. Watch: {TRIAGE_REMEDY}")
    else:
        what = (f"Google's crawl of the sitemap fell: {sig['to']:.0%} of its URLs crawled within 30 days of inspection on "
                f"{sig['on']}, against {sig['from']:.0%} on {sig['since']}: check Search Console > Settings > Crawl stats "
                "(host status, response codes) and Security & Manual actions")
    out = {"key": f"crawl_{sig['direction']}", "owner": "owner", "est_clicks": 0.0, "unvalued": True, "action": what}
    if checked:
        out["executor"] = "info"
    return out


def record_history(domain: str, day: date, log=print) -> dict | None:
    """After a URL Inspection refresh: append today's row (counts, crawl_recency, the suppression test) to
    data/indexation/history/<domain>.json, and raise an owner action when Google's crawl of the sitemap moves."""
    sd = load_search(domain)
    crawl_state = store.read_json(store.data("crawl", f"{domain}.json"), {}) or {}
    audit_rows = store.read_json(store.data("audit", f"{domain}.json"), {}) or {}
    rows = _sitemap_rows(sd.index, crawl_state)
    if not rows:
        return None
    row = _history_row(day, suppression(rows, sd.index, audit_rows), rows, "inspection")
    sig = crawl_signal(append_history(domain, row))
    if sig:
        f = signal_finding(sig, scchecks.manual_clear(domain, day))
        evidence = f"crawl_recency {sig['from']:.1%} → {sig['to']:.1%} (URL Inspection)"
        a, created = store.add_action(domain, f["action"], f"index:{f['key']}", f["owner"],
                                      evidence=evidence, when=day, key=f"index-{f['key']}")
        if not created and a.get("action") != f["action"]:   # an ask raised before the owner's checks: today's text
            store.update_action(a["id"], action=f["action"], evidence=evidence)
        if created:
            log(f"[{domain}] indexation: {f['action']}")
    return row


def canary_urls(domain: str, day: date | None = None) -> list[str]:
    """URLs to re-inspect on every run while the site is suppressed (its newest history row says so): the unknown
    URLs the homepage links to, then CANARY_FIXED sitemap content URLs fixed by a hash of their address. Exact
    addresses, from the crawler's audit rows. Empty when the site is not suppressed."""
    hist = store.read_json(_history_path(domain), []) or []
    if not hist or not hist[-1].get("suppressed"):
        return []
    sd = load_search(domain)
    crawl_state = store.read_json(store.data("crawl", f"{domain}.json"), {}) or {}
    audit_rows = store.read_json(store.data("audit", f"{domain}.json"), {}) or {}
    rows = _sitemap_rows(sd.index, crawl_state)
    home = next((a for k, a in audit_rows.items() if a.get("url") and not urlsplit(a["url"]).path.strip("/")), {})
    out = [k for k in sorted(set(home.get("links") or [])) if k in rows and bucket(rows[k]) == "unknown"][:CANARY_HOME_MAX]
    pool = sorted((k for k in (crawl_state.get("sitemap_urls") or []) if k in audit_rows and not is_utility(audit_rows[k].get("url", ""))),
                  key=lambda k: zlib.crc32(k.encode("utf-8")))
    out += [k for k in pool if k not in out][:CANARY_FIXED]
    return [audit_rows[k]["url"] for k in out if (audit_rows.get(k) or {}).get("url")]


# ---------------- WordPress posts outside the sitemap (noindex_live) ----------------

def _inventory_path(domain: str):
    return store.data("indexation", "inventory", f"{domain}.json")


def wp_posts(domain: str, log=print) -> tuple[list[str] | None, str]:
    """Every published post's link from the public REST API, read-only, about one request a second.
    (links, "") or (None, why not)."""
    links: list[str] = []
    for page in range(1, INVENTORY_MAX_PAGES + 1):
        if page > 1:
            _sleep(1.0)
        r = fetch(f"https://{domain}/wp-json/wp/v2/posts?_fields=link&per_page=100&page={page}", tries=2, timeout=30)
        if r.status == 400 and page > 1:
            break                                  # WordPress answers 400 past the last page
        if not r.ok:
            return None, f"REST post list page {page}: {r.error or f'HTTP {r.status}'}"
        try:
            batch = json.loads(r.text)
        except ValueError:
            return None, f"REST post list page {page}: not JSON"
        if not isinstance(batch, list):
            return None, f"REST post list page {page}: unexpected answer"
        links += [p["link"] for p in batch if isinstance(p, dict) and p.get("link")]
        pages = str((r.headers or {}).get("x-wp-totalpages") or "")
        if len(batch) < 100 or (pages.isdigit() and page >= int(pages)):
            break
    return links, ""


def wp_inventory(site: Site, day: date, crawl_state: dict, audit_rows: dict, log=print) -> dict | None:
    """Published posts against the sitemap, cached INVENTORY_DAYS. Inlinks count the links to posts outside the
    sitemap on INLINK_SAMPLE indexable pages (sitemap pages the engine crawled answering 200 without noindex),
    fetched live; up to INVENTORY_SAMPLE posts outside the sitemap, most linked first, are fetched for their meta
    robots. All GETs, about one a second."""
    p = _inventory_path(site.domain)
    old = store.read_json(p, None) if p.exists() else None
    if isinstance(old, dict) and old.get("status") == "measured" and old.get("checked", "") >= str(day - timedelta(days=INVENTORY_DAYS)):
        return old
    links, why = wp_posts(site.domain, log=log)
    if links is None:
        log(f"[{site.domain}] indexation: WordPress post list unavailable ({why}); keeping the last one")
        return old if isinstance(old, dict) else {"status": "missing", "checked": str(day), "reason": why}
    sitemap = set(crawl_state.get("sitemap_urls") or [])
    indexable = {k: a for k, a in audit_rows.items() if a.get("status") == 200 and k in sitemap and a.get("url")
                 and not any((i.get("code") if isinstance(i, dict) else "") == "noindex" for i in a.get("issues") or [])}
    posts = {norm_url(u): u for u in links}
    outside = {k: u for k, u in posts.items() if k not in sitemap}
    # the crawler keeps only links to sitemap pages, so links to posts outside it are read from a fixed sample of
    # indexable pages (the homepage first): inlinks are counts within that sample
    srcs = sorted(indexable, key=lambda k: (bool(urlsplit(indexable[k]["url"]).path.strip("/")), zlib.crc32(k.encode("utf-8"))))
    srcs = srcs[:INLINK_SAMPLE] if outside else []
    inl: dict[str, list[str]] = {}
    for k in srcs:
        _sleep(1.0)
        r = fetch(indexable[k]["url"], tries=1, timeout=20)
        if r.status != 200:
            continue
        for t in {norm_url(x) for x in parse_page(indexable[k]["url"], r.text or "", r.status, r.headers).internal_links} & set(outside):
            inl.setdefault(t, []).append(indexable[k]["url"])
    order = sorted(outside, key=lambda k: (-len(inl.get(k, [])), zlib.crc32(k.encode("utf-8"))))
    sample = []
    for k in order[:INVENTORY_SAMPLE]:
        _sleep(1.0)
        r = fetch(outside[k], tries=1, timeout=20)
        noindex = parse_page(outside[k], r.text or "", r.status, r.headers).noindex if r.status == 200 else None
        sample.append({"url": outside[k], "status": r.status or None, "final_url": r.final_url or outside[k],
                       "noindex": noindex, "inlinks": len(inl.get(k, []))})
    res = {"status": "measured", "checked": str(day), "posts": len(posts), "in_sitemap": len(posts) - len(outside),
           "outside": len(outside), "share": round(len(outside) / len(posts), 3) if posts else None,
           "inlink_sources": len(srcs), "inlinks_total": sum(len(v) for v in inl.values()),
           "outside_urls": [{"url": outside[k], "inlinks": len(inl.get(k, [])), "linked_from": sorted(inl.get(k, []))[:5]}
                            for k in order],
           "sample": sample}
    store.write_json(p, res)
    return res


def noindex_finding(inv: dict | None) -> dict | None:
    if not inv or inv.get("status") != "measured" or inv.get("outside", 0) < 10:
        return None
    checked = [s for s in inv.get("sample") or [] if s.get("noindex") is not None]
    noidx = [s for s in checked if s["noindex"]]
    if not noidx:
        return None
    est = round(len(noidx) / len(checked) * inv["outside"])
    linked = inv.get("inlinks_total") or 0
    top = [s for s in sorted(noidx, key=lambda s: -s["inlinks"]) if s["inlinks"]][:3]
    return {"key": "noindex_live", "owner": "owner", "est_clicks": 0.0, "unvalued": True,
            "count": inv["outside"], "share": inv["share"], "sample_noindex": len(noidx), "sample_checked": len(checked),
            "top": [{"url": s["url"], "inlinks": s["inlinks"]} for s in sorted(noidx, key=lambda s: -s["inlinks"])[:10]],
            "action": (f"{inv['outside']} of {inv['posts']} published posts ({inv['share']:.0%}) are live outside the sitemap; "
                       f"{len(noidx)} of {len(checked)} sampled answer noindex (est. {est} noindexed, medium confidence)"
                       + (f"; {inv.get('inlink_sources', 0)} sampled indexable pages link to them {linked} times" if linked else "")
                       + ": decide per group in the triage report (410 scaled or legacy posts, 301-merge near-duplicates, "
                       "lift noindex on the best)"
                       + ("; most linked noindexed: " + ", ".join(f"{urlsplit(s['url']).path} ({s['inlinks']})" for s in top) if top else ""))}


def analyze(site: Site, sd, audit_rows: dict, crawl_state: dict, day: date, fallback: tuple | None = None,
            inventory: dict | None = None) -> dict:
    sitemap = set(crawl_state.get("sitemap_urls", []))
    rows = {k: r for k, r in sd.index.items() if not sitemap or k in sitemap}
    if not rows:
        return {}
    sup = suppression(rows, sd.index, audit_rows)
    titles = Counter(_title_key(a.get("title", "")) for a in audit_rows.values() if a.get("title"))
    dup_titles = {t for t, n in titles.items() if n > 1 and t}
    clicks_by_page = {k: v.get("clicks", 0) for k, v in sd.pages.items()}
    counts = Counter(bucket(r) for r in rows.values())
    indexed = counts["indexed"]
    indexed_clicks = sum(clicks_by_page.get(k, 0) for k, r in rows.items() if bucket(r) == "indexed")
    # what one more indexed page is worth, always from measured clicks: this site's own when it has enough
    # indexed pages, else the portfolio's, else not valued
    if indexed >= MIN_MEASURED:
        per_page, basis = indexed_clicks / indexed, f"measured: {indexed_clicks:.0f} clicks over {indexed} indexed pages in 28 days"
    elif fallback:
        # never value a page above what this site's own indexed pages earn
        own = indexed_clicks / indexed if indexed else 0.0
        per_page = min(fallback[0], own)
        basis = (f"portfolio average {fallback[0]:.2f} ({fallback[1]:.0f} clicks over {fallback[2]} indexed pages in 28 days), "
                 f"capped at this site's own {own:.2f} ({indexed} indexed here, too few to measure alone)")
    else:
        per_page, basis = 0.0, f"not valued: {indexed} indexed pages, too few to measure"
    if sup["suppressed"]:   # one more indexed page is worth nothing measurable while Google has stopped crawling the site
        per_page, basis = 0.0, ("not valued: Google indexes under 5% of the sitemap and crawled under 10% of it within 30 "
                                f"days (observed); {SITEWIDE_HYPOTHESIS}")
    pages = []
    for k, r in rows.items():
        b = bucket(r)
        if b in ("indexed", "canonical_ok"):
            continue
        a = audit_rows.get(k)
        reason, action, owner = diagnose(r, a, dup_titles, k in sitemap or not sitemap)
        quality = (a or {}).get("score") or 50
        stale = stale_verdict(r, a)
        noindex = "noindex" in (r.get("coverage") or "").lower() and not stale   # an owner decision, not lost traffic
        potential = 0.0 if is_utility(r["url"]) or noindex else per_page * (quality / 100) * (1.5 if (a or {}).get("kind") == "article" else 1.0)
        if stale:
            b = "stale"
        pages.append({"url": r["url"], "bucket": "utility" if is_utility(r["url"]) and b not in ("technical", "stale") else b,
                      "coverage": r.get("coverage", ""), "last_crawl": r.get("last_crawl", ""),
                      "inspected": r.get("inspected", ""), "words": (a or {}).get("words"), "score": (a or {}).get("score"),
                      "inlinks": (a or {}).get("inlinks"), "title": (a or {}).get("title", ""), "reason": reason, "action": action,
                      "owner": owner, "est_clicks": round(potential, 1)})
    order = {"technical": 0, "stale": 1, "discovered": 2, "unknown": 3, "crawled": 4, "other": 5, "utility": 6}
    stale_pages = [p for p in pages if p["bucket"] == "stale"]
    if stale_pages:   # counted apart from technical: Google's reason no longer holds
        counts["technical"] -= len(stale_pages)
        counts["stale"] = len(stale_pages)
    pages.sort(key=lambda p: (order.get(p["bucket"], 9), -(p["score"] or 0), -(p["words"] or 0)))
    total = len(rows)
    rate = indexed / total if total else 0.0
    findings = []
    tech = [p for p in pages if p["bucket"] == "technical" and "noindex" not in p["coverage"].lower()]
    noidx = [p for p in pages if p["bucket"] == "technical" and "noindex" in p["coverage"].lower()]
    if tech:
        findings.append({"key": "technical", "owner": "Eng", "est_clicks": per_page * len(tech),
                         "action": f"fix {len(tech)} URLs Google rejects for technical reasons (404, redirect, canonical, robots) or drop them from the sitemap"})
    if stale_pages:
        seen = sorted(p["last_crawl"] for p in stale_pages if p["last_crawl"])
        findings.append({"key": "stale_verdicts", "owner": "agent", "est_clicks": per_page * len(stale_pages) * 0.2,
                         "action": f"{len(stale_pages)} pages Google last crawled with noindex or an error "
                                   f"({seen[0] if seen else '?'} to {seen[-1] if seen else '?'}) are indexable now: get them recrawled "
                                   "(fresh sitemap lastmod, links from indexed pages, Request indexing for the busiest in Search Console)"})
    if noidx:
        findings.append({"key": "noindex_in_sitemap", "owner": "owner", "est_clicks": 0.0,
                         "action": f"decide on {len(noidx)} noindexed URLs listed in the sitemap: take them out of the sitemap, "
                                   "or remove noindex from the ones that should rank"})
    utility = [p for p in pages if p["bucket"] == "utility"]
    if len(utility) >= 2:
        findings.append({"key": "utility_in_sitemap", "owner": "Eng", "est_clicks": 0.0,
                         "action": f"drop {len(utility)} utility URLs (search, archive, legal, contact) from the sitemap; "
                                   "Google will not index them and they dilute crawl of content pages"})
    thin = [p for p in pages if p["bucket"] == "crawled" and (p["words"] or 9999) < 300]
    if sup["suppressed"]:
        findings.append(suppression_finding(sup, sd, site.domain, day))
    elif total >= 40 and rate < 0.4:
        weak = sum(1 for p in pages if (p["words"] or 0) < 500 or (p["score"] or 100) < 60)
        findings.append({"key": "concentrate", "owner": "owner", "est_clicks": per_page * min(total - indexed, 50) * 0.3,
                         "action": f"concentrate: Google indexes {indexed} of {total} URLs ({rate:.0%}). Merge or noindex the weakest "
                                   f"{max(weak, len(thin))} (thin or low-scoring) and point internal links at the best 20 not-indexed pages"})
    if counts["unknown"] + counts["discovered"] >= 10 and not sup["suppressed"]:
        findings.append({"key": "discovery", "owner": "agent", "est_clicks": per_page * (counts["unknown"] + counts["discovered"]) * 0.2,
                         "action": f"{counts['unknown'] + counts['discovered']} URLs are unknown to Google or not crawled yet: "
                                   "add links to them from indexed pages (see the internal-link plan) and keep the sitemap to indexable URLs only"})
    # sitemaps Search Console still reads (index files and feeds aside): stale ones and URL counts far above the content set
    num = lambda v: int(float(v or 0))
    maps = [m for m in sd.sitemaps if not m.get("path", "").endswith("sitemap_index.xml") and "/feed" not in m.get("path", "")]
    # age is measured from when the report was pulled, so an old copy does not make every sitemap look stale
    pulled = (sd.meta.get("sitemaps") or {}).get("pulled") or max((m.get("last_downloaded") or "" for m in sd.sitemaps), default="")
    ref = min(date.fromisoformat(pulled), day) if pulled else day
    cut = str(ref - timedelta(days=90))
    pending = lambda m: str(m.get("pending", "")).strip().lower() in ("true", "1", "yes")
    stale = [m for m in maps if not pending(m) and (m.get("last_downloaded") or "") < cut
             and (m.get("last_downloaded") or (m.get("last_submitted") or "") < cut)]
    fresh = [m for m in maps if m not in stale]
    sm_errors = [m for m in sd.sitemaps if num(m.get("errors")) or num(m.get("warnings"))]
    if sm_errors:
        findings.append({"key": "sitemap_errors", "owner": "Eng", "est_clicks": 0.0,
                         "action": "fix the errors Search Console reports in " + ", ".join(urlsplit(m["path"]).path for m in sm_errors[:3])})
    if stale:
        findings.append({"key": "sitemap_stale", "owner": "owner", "est_clicks": 0.0,
                         "action": "remove sitemaps Google stopped reading from Search Console: "
                                   + ", ".join(f"{urlsplit(m['path']).path} (last read {m.get('last_downloaded') or 'never'})" for m in stale[:3])})
    sm_urls = sum(num(m.get("web_urls")) for m in fresh)
    if sm_urls and sitemap and sm_urls > 1.5 * len(sitemap):
        listed = ", ".join(f"{urlsplit(m['path']).path} ({num(m.get('web_urls'))})" for m in sorted(fresh, key=lambda m: -num(m.get("web_urls")))[:4])
        findings.append({"key": "sitemap_bloat", "owner": "Eng", "est_clicks": 0.0,
                         "action": f"Search Console reads {sm_urls} URLs from {len(fresh)} sitemaps, but the content crawl found {len(sitemap)} pages: "
                                   f"check each lists only pages you want indexed ({listed})"})
    nl = noindex_finding(inventory)
    if nl:
        findings.append(nl)
    # the near-stop of crawling comes first (observed; its cause a hypothesis): per-page work is not expected to move it
    findings.sort(key=lambda f: (f["key"] != "site_suppression", -f["est_clicks"]))
    return {"updated": str(day), "inspected": max((r.get("inspected", "") for r in rows.values()), default=""),
            "source": (sd.meta.get("index") or {}).get("source") or (sd.meta.get("gsc") or {}).get("source", ""),
            "total": total, "indexed": indexed, "rate": round(rate, 3), "counts": dict(counts), "per_page_clicks": round(per_page, 2),
            "value_basis": basis, "suppression": sup,
            "inventory": {k: v for k, v in (inventory or {}).items() if k not in ("outside_urls",)} or None,
            "sitemaps": sd.sitemaps, "findings": findings, "pages": pages}


def _loss_dating(domain: str) -> str:
    """The drop week updates.py dated from the 16-month Search Console history, when it found one."""
    doc = store.read_json(store.data("google", "loss", f"{domain}.json"), {}) or {}
    drop = next((d for d in doc.get("drops") or [] if isinstance(d, dict) and not d.get("held")), None)
    if drop is None:
        return ""
    near = ", ".join(drop.get("updates") or []) or "no known core or spam update"
    return (f"; Search Console impressions fell {drop['change_pct']:+.0f}% in the week of {drop['week_start']} "
            f"({near})")


def suppression_finding(sup: dict, sd, domain: str, day: date | None = None) -> dict:
    """The owner checks for a site Google has almost stopped crawling. A hypothesis, not a diagnosis: only the owner
    can see manual actions, so the text asks for the checks and names the evidence. Once the owner has read no
    manual action and no security issue within scchecks.MANUAL_WINDOW_DAYS (data/google/search-console-checks.json),
    nothing is asked again: the finding is a watch item (executor info) naming the content-triage queue as the remedy."""
    g = sum(v.get("clicks", 0) for v in sd.pages.values())
    b = sum(v.get("clicks", 0) for v in sd.bing_pages.values())
    eg = "; ".join(f"{urlsplit(e['url']).path} from " + ", ".join(urlsplit(s).path or "/" for s in e["linked_from"])
                   for e in sup["linked_examples"][:2])
    evidence = (f"Google indexes {sup['indexed']} of {sup['total']} sitemap URLs ({sup['rate']:.1%}) and crawled "
                f"{sup['crawled_30d']} ({sup['crawl_recency']:.1%}) within 30 days of their inspection; "
                f"{sup['linked_unknown']} URLs it has never seen are linked from pages it crawled after the link was there"
                + (f" (e.g. {eg})" if eg else "")
                + (f"; Bing sends {b:.0f} clicks against Google's {g:.0f} (28 days, page reports)" if b > g else "")
                + _loss_dating(domain))
    checked = scchecks.manual_clear(domain, day)
    if checked:
        read = scchecks.evidence(domain)
        return {"key": "site_suppression", "owner": "owner", "est_clicks": 0.0, "unvalued": True, "executor": "info",
                "checked": checked, "evidence": evidence + (f"; {read}" if read else ""),
                "action": (f"{sup['indexed']} of {sup['total']} sitemap URLs indexed; Google crawled {sup['crawled_30d']} of them "
                           f"within 30 days; no manual action or security issue as of {checked}. "
                           f"{CAUSE_HYPOTHESIS[0].upper() + CAUSE_HYPOTHESIS[1:]}. Watch: {TRIAGE_REMEDY}. Per-page links and "
                           "recrawl requests are not expected to move this")}
    return {"key": "site_suppression", "owner": "owner", "est_clicks": 0.0, "unvalued": True, "evidence": evidence,
            "action": (f"Google indexes {sup['indexed']} of {sup['total']} sitemap URLs and crawled {sup['crawled_30d']} of "
                       f"them within 30 days (observed): not a discovery problem. {SITEWIDE_HYPOTHESIS[0].upper()}"
                       f"{SITEWIDE_HYPOTHESIS[1:]}. Check Search Console > Security & Manual actions (manual actions and security issues), "
                       "Indexing > Removals, and Settings > Crawl stats. If there is a manual action, fix the stated issue "
                       "and file a reconsideration request. Per-page links and recrawl requests are not expected to move this")}


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    sd = load_search(site.domain)
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    crawl_state = store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}
    inventory = None
    # the post list matters only where a site has enough pages to lose: small sites are not asked
    if site.wordpress and len(crawl_state.get("sitemap_urls") or []) >= SUPPRESS_MIN_TOTAL:
        try:
            inventory = wp_inventory(site, day, crawl_state, audit_rows, log=getattr(ctx, "log", print))
        except Exception as exc:   # a read-only extra: never stops the indexation check
            getattr(ctx, "log", print)(f"[{site.domain}] indexation: WordPress post list failed: {type(exc).__name__}: {exc}")
    res = analyze(site, sd, audit_rows, crawl_state, day, fallback=portfolio_per_page(ctx.cfg), inventory=inventory)
    if not res:
        store.log_run("indexation", site.domain, "no URL Inspection data (API secret or portfolio repository)", day)
        return {"pages": 0}
    prev = append_history(site.domain, _history_row(day, res["suppression"], _sitemap_rows(sd.index, crawl_state), "weekly"))
    sig = crawl_signal(prev)
    if sig:
        res["findings"].insert(1 if res["findings"] and res["findings"][0]["key"] == "site_suppression" else 0,
                               signal_finding(sig, scchecks.manual_clear(site.domain, day)))
    res["crawl_signal"] = sig
    store.write_json(store.data("indexation", f"{site.domain}.json"), res)   # every page: counts and lists must agree
    if (res.get("rate") or 0) < RECOVERY_RATE:   # v21 (C30.A): the per-URL recovery cohort, read-only
        try:
            from .. import ownership, recovery
            comm, why = ownership.ace_commercial(site.domain)
            doc = recovery.build(site, day, res, comm, why)
            if doc:
                getattr(ctx, "log", print)(f"[{site.domain}] indexation: {recovery.summary_line(doc)}")
        except Exception as exc:   # a report: never stops the indexation check
            getattr(ctx, "log", print)(f"[{site.domain}] indexation: recovery cohort failed: {type(exc).__name__}: {exc}")
    for f in res["findings"]:
        evidence = f.get("evidence") or f"{res['indexed']}/{res['total']} indexed"
        a, created = store.add_action(site.domain, f["action"], f"index:{f['key']}", f["owner"], evidence=evidence,
                                      impact=f["est_clicks"], when=day, key=f"index-{f['key']}")
        if not created and f["key"] in WATCH_KEYS and a.get("action") != f["action"]:
            store.update_action(a["id"], action=f["action"], evidence=evidence)   # e.g. the owner's checks are now on file
    # asks that no longer apply are closed with the reason, but only after a complete read: a missing or partial
    # sitemap makes findings vanish without anything having changed
    last_total = prev[-2]["total"] if len(prev) >= 2 else res["total"]
    reliable = bool(crawl_state.get("sitemap_urls")) and crawl_state.get("sitemap_complete", True) is not False \
        and res["total"] >= 0.8 * last_total
    if reliable:
        live = {f"index-{f['key']}" for f in res["findings"]}
        fine = {norm_url(p["url"]): p["bucket"] for p in res["pages"] if p["bucket"] == "stale"}
        fine.update({k: "indexed" for k, r in sd.index.items() if bucket(r) == "indexed"})
        suppressed = res["suppression"]["suppressed"]
        for a in store.open_actions(site.domain):
            k, src = a.get("key") or "", str(a.get("source", ""))
            if suppressed and k in ("index-discovery", "index-concentrate"):
                store.close_action(a["id"], day, f"dropped on {day}: Google has almost stopped crawling the site (observed; "
                                                 f"{SITEWIDE_HYPOTHESIS}), so per-page discovery and concentration are not "
                                                 "expected to move it; see the site_suppression ask")
            elif src.startswith("index:") and k.startswith("index-") and k not in live and "/" not in k:
                store.close_action(a["id"], day, f"no longer found by the indexation check on {day}")
            elif src == "index:technical" and a.get("link") and norm_url(a["link"]) in fine:
                why = "indexed" if fine[norm_url(a["link"])] == "indexed" else "the page answers 200 and is indexable; Google's verdict is outdated"
                store.close_action(a["id"], day, f"{why} ({day})")
    for p in [p for p in res["pages"] if p["bucket"] == "technical"][:5]:
        store.add_action(site.domain, f"{p['action']}: {urlsplit(p['url']).path}", "index:technical", p["owner"], link=p["url"],
                         evidence=p["reason"], impact=p["est_clicks"] + 1, when=day)
    trend = ""
    if len(prev) >= 2:   # history has a row per inspection refresh: compare with the last one a week or more back
        week = [h for h in prev[:-1] if h.get("date", "") <= str(day - timedelta(days=7))]
        base = week[-1] if week else prev[-2]
        d = prev[-1]["indexed"] - base["indexed"]
        trend = f" ({d:+d} since {base.get('inspected') or base.get('date')})"
    c = res["counts"]
    sup = res["suppression"]
    todo = [f for f in res["findings"] if f.get("executor") != "info"]      # a watch item is never a Do next
    lines = ["*Do next*"] + [f"{n}. {f['owner']}: {f['action']}" for n, f in enumerate(todo[:3], 1)]
    if len(lines) == 1:
        lines.append("1. nothing blocks indexing this week")
    lines += [f"Watch: {f['action']}" for f in res["findings"] if f.get("executor") == "info"][:1]
    lines.append(f"*Indexation — {store.fmt_short(day)}* · {res['indexed']}/{res['total']} sitemap URLs indexed ({res['rate']:.0%}){trend}")
    lines.append(f"{c.get('crawled', 0)} crawled-not-indexed · {c.get('discovered', 0)} discovered-not-crawled · "
                 f"{c.get('unknown', 0)} unknown to Google · {c.get('technical', 0)} technical"
                 + (f" · {c['stale']} with an outdated Google verdict" if c.get("stale") else ""))
    if sup["crawl_recency"] is not None:
        lines.append(f"Google crawled {sup['crawled_30d']} of {sup['total']} ({sup['crawl_recency']:.0%}) within 30 days · "
                     f"{sup['linked_unknown']} never-seen URLs linked from crawled pages"
                     + ((f" · SUPPRESSED: no manual action as of {checked}; algorithmic cause likely, not proven"
                         if (checked := scchecks.manual_clear(site.domain, day)) else " · SUPPRESSED: owner checks first")
                        if sup["suppressed"] else ""))
    for p in res["pages"][:3 if not sup["suppressed"] else 1]:
        lines.append(f"• {urlsplit(p['url']).path} · {p['reason']}")
    lines.append(f"Details → {ctx.link(f'data/indexation/{site.domain}.json')}")
    return {"total": res["total"], "indexed": res["indexed"], "rate": res["rate"], "counts": c, "post": publish(ctx, "indexation", site, lines)}
