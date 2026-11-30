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
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta
from urllib.parse import urlsplit

from .. import store
from ..config import Site, norm_url
from ..searchdata import load as load_search
from . import Ctx, publish

MIN_MEASURED = 10
BUCKETS = ("indexed", "technical", "unknown", "discovered", "crawled", "canonical_ok", "other")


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


def analyze(site: Site, sd, audit_rows: dict, crawl_state: dict, day: date, fallback: tuple | None = None) -> dict:
    sitemap = set(crawl_state.get("sitemap_urls", []))
    rows = {k: r for k, r in sd.index.items() if not sitemap or k in sitemap}
    if not rows:
        return {}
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
    if total >= 40 and rate < 0.4:
        weak = sum(1 for p in pages if (p["words"] or 0) < 500 or (p["score"] or 100) < 60)
        findings.append({"key": "concentrate", "owner": "owner", "est_clicks": per_page * min(total - indexed, 50) * 0.3,
                         "action": f"concentrate: Google indexes {indexed} of {total} URLs ({rate:.0%}). Merge or noindex the weakest "
                                   f"{max(weak, len(thin))} (thin or low-scoring) and point internal links at the best 20 not-indexed pages"})
    if counts["unknown"] + counts["discovered"] >= 10:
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
    findings.sort(key=lambda f: -f["est_clicks"])
    return {"updated": str(day), "inspected": max((r.get("inspected", "") for r in rows.values()), default=""),
            "source": (sd.meta.get("index") or {}).get("source") or (sd.meta.get("gsc") or {}).get("source", ""),
            "total": total, "indexed": indexed, "rate": round(rate, 3), "counts": dict(counts), "per_page_clicks": round(per_page, 2),
            "value_basis": basis,
            "sitemaps": sd.sitemaps, "findings": findings, "pages": pages}


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    sd = load_search(site.domain)
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    crawl_state = store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}
    res = analyze(site, sd, audit_rows, crawl_state, day, fallback=portfolio_per_page(ctx.cfg))
    if not res:
        store.log_run("indexation", site.domain, "no URL Inspection data (API secret or portfolio repository)", day)
        return {"pages": 0}
    store.write_json(store.data("indexation", f"{site.domain}.json"), res)   # every page: counts and lists must agree
    prev = store.read_json(store.data("indexation", "history", f"{site.domain}.json"), []) or []
    if not prev or prev[-1].get("inspected") != res["inspected"]:
        prev.append({"date": str(day), "inspected": res["inspected"], "total": res["total"], "indexed": res["indexed"], "counts": res["counts"]})
        store.write_json(store.data("indexation", "history", f"{site.domain}.json"), prev[-60:])
    for f in res["findings"]:
        store.add_action(site.domain, f["action"], f"index:{f['key']}", f["owner"], evidence=f"{res['indexed']}/{res['total']} indexed",
                         impact=f["est_clicks"], when=day, key=f"index-{f['key']}")
    # asks that no longer apply are closed with the reason, but only after a complete read: a missing or partial
    # sitemap makes findings vanish without anything having changed
    last_total = prev[-2]["total"] if len(prev) >= 2 else res["total"]
    reliable = bool(crawl_state.get("sitemap_urls")) and crawl_state.get("sitemap_complete", True) is not False \
        and res["total"] >= 0.8 * last_total
    if reliable:
        live = {f"index-{f['key']}" for f in res["findings"]}
        fine = {norm_url(p["url"]): p["bucket"] for p in res["pages"] if p["bucket"] == "stale"}
        fine.update({k: "indexed" for k, r in sd.index.items() if bucket(r) == "indexed"})
        for a in store.open_actions(site.domain):
            k, src = a.get("key") or "", str(a.get("source", ""))
            if src.startswith("index:") and k.startswith("index-") and k not in live and "/" not in k:
                store.close_action(a["id"], day, f"no longer found by the indexation check on {day}")
            elif src == "index:technical" and a.get("link") and norm_url(a["link"]) in fine:
                why = "indexed" if fine[norm_url(a["link"])] == "indexed" else "the page answers 200 and is indexable; Google's verdict is outdated"
                store.close_action(a["id"], day, f"{why} ({day})")
    for p in [p for p in res["pages"] if p["bucket"] == "technical"][:5]:
        store.add_action(site.domain, f"{p['action']}: {urlsplit(p['url']).path}", "index:technical", p["owner"], link=p["url"],
                         evidence=p["reason"], impact=p["est_clicks"] + 1, when=day)
    trend = ""
    if len(prev) >= 2:
        d = prev[-1]["indexed"] - prev[-2]["indexed"]
        trend = f" ({d:+d} since {prev[-2]['inspected']})"
    c = res["counts"]
    lines = ["*Do next*"] + [f"{n}. {f['owner']}: {f['action']}" for n, f in enumerate(res["findings"][:3], 1)]
    if len(lines) == 1:
        lines.append("1. nothing blocks indexing this week")
    lines.append(f"*Indexation — {store.fmt_short(day)}* · {res['indexed']}/{res['total']} sitemap URLs indexed ({res['rate']:.0%}){trend}")
    lines.append(f"{c.get('crawled', 0)} crawled-not-indexed · {c.get('discovered', 0)} discovered-not-crawled · "
                 f"{c.get('unknown', 0)} unknown to Google · {c.get('technical', 0)} technical"
                 + (f" · {c['stale']} with an outdated Google verdict" if c.get("stale") else ""))
    for p in res["pages"][:3]:
        lines.append(f"• {urlsplit(p['url']).path} · {p['reason']}")
    lines.append(f"Details → {ctx.link(f'data/indexation/{site.domain}.json')}")
    return {"total": res["total"], "indexed": res["indexed"], "rate": res["rate"], "counts": c, "post": publish(ctx, "indexation", site, lines)}
