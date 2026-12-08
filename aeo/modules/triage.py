"""URL triage (Monday), the portfolio-growth-command-center way: protect historical value first.

Builds one URL inventory per site from what the engine already holds: the crawler's audit (status,
noindex, canonical), Google's URL Inspection verdicts, Google and Bing clicks and impressions, and the
URLs Bing reports crawl issues for. The skill's own script (aeo/vendor/portfolio_growth/
classify_url_inventory.py, unchanged) classifies every URL. Its classifications are provisional: the
skill forbids using them as automatic redirect, delete, canonical or noindex decisions, so this module
only reports and queues owner reviews.

Evidence rules on top of the script:
  - URLs are kept apart by exact address (http://, https://, www and trailing-slash variants are different
    rows), so a variant that redirects is never mistaken for the page it redirects to.
  - For a URL the engine's crawl fetched, the crawl decides status, noindex and canonical (an old Google
    verdict never outlives today's page); a fetch that was redirected counts as a redirect.
  - Bing's crawl-issue status is its last crawl, often months old. Before classifying, up to LIVE_MAX
    such URLs per site (busiest first) are fetched live as Bingbot; a Cloudflare challenge or a failed
    fetch leaves Bing's code in place, labelled as such.
  - The script reads a missing index verdict as "not indexed"; URLs Google has not inspected yet are
    relabelled `index-unknown`.
  - Owner reviews are queued only for URLs with search history (clicks or impressions) whose status
    comes from a current source; confirmed 5xx URLs without history become one site-level action.
  - URL Inspection rows for URLs out of the sitemap and re-inspected once (searchdata.stale_index_keys) are left out.
  - Live WordPress posts outside the sitemap (indexation's inventory) become three owner-review groups, report only:
    lift noindex on the best, 301-merge near-duplicates, 410 the scaled or legacy rest (noindex_groups).
  - Each run reports every URL still in a review class (`current_keys`, C6), so the autopilot closes a review
    only once its URL is fixed or gone; the 5xx ask stays while unverified Bing 5xx codes could still make it true.
"""
from __future__ import annotations

import csv
import re
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from .. import store
from ..config import Site, exact_key, norm_url
from ..http import fetch_as, is_challenge, pmap
from ..searchdata import _read_csv, folder as search_folder, load as load_search, stale_index_keys
from . import Ctx, publish

SCRIPT = Path(__file__).resolve().parents[1] / "vendor" / "portfolio_growth" / "classify_url_inventory.py"
FIELDS = ["url", "http_status", "status_source", "indexable", "indexed", "robots_blocked", "soft_404", "noindex", "canonical",
          "impressions", "clicks", "bing_clicks", "gsc_clicks", "index_known", "google_crawl", "sources"]
REVIEW = {"server-error", "historical-missing", "suppressed-historical", "canonicalized-historical", "robots-blocked"}
CURRENT = {"crawl", "live", "google-inspection"}
RISK_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
CANON = re.compile(r"canonical points to (\S+)")
LIVE_MAX = 50


def _status_from_coverage(cov: str) -> tuple[int, bool]:
    """(HTTP status implied by Google's coverage state, soft 404?)."""
    c = (cov or "").lower()
    if "soft 404" in c:
        return 200, True
    if "not found" in c or "404" in c:
        return 404, False
    if "server error" in c or "5xx" in c:
        return 500, False
    if "redirect" in c:
        return 301, False
    return 0, False


def _n(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def inventory(site: Site, sd, audit_rows: dict, stale_keys: set[str] | frozenset = frozenset()) -> dict[str, dict]:
    """`stale_keys`: URL Inspection rows for URLs out of the sitemap and inspected once since (stale_index_keys):
    their verdict describes a page the site no longer lists, so it is left out."""
    rows: dict[str, dict] = {}
    host = site.domain.lower().removeprefix("www.")

    def row(url: str) -> dict | None:
        if (urlsplit(url).hostname or "").lower().removeprefix("www.") != host:
            return None
        k = exact_key(url)
        if k not in rows:
            rows[k] = {f: "" for f in FIELDS} | {"url": url, "sources": set(), "impressions": 0.0, "clicks": 0.0,
                                                  "bing_clicks": 0.0, "gsc_clicks": 0.0}
        return rows[k]

    for r in sd.bing_issues:              # weakest status evidence first; stronger sources overwrite it
        x = row(r.get("url") or "")
        if x is None:
            continue
        x["sources"].add("bing-issue")
        code = str(r.get("http_code") or "")
        if code.isdigit() and int(code):
            x["http_status"], x["status_source"] = int(code), "bing-last-crawl"
        if "blocked_by_robots" in (r.get("issues") or ""):
            x["robots_blocked"] = "yes"
    for k, r in sd.index.items():
        if k in stale_keys:
            continue
        x = row(r.get("url") or "")
        if x is None:
            continue
        x["sources"].add("gsc-inspection")
        x["google_crawl"] = r.get("last_crawl") or ""
        x["index_known"] = "yes"
        x["indexed"] = "yes" if r.get("verdict") == "PASS" else "no"
        status, soft = _status_from_coverage(r.get("coverage", ""))
        if (r.get("page_fetch") or "").upper() == "SUCCESSFUL" and not status:
            status = 200
        if status:
            x["http_status"], x["status_source"] = status, "google-inspection"
        if soft:
            x["soft_404"] = "yes"
        if "noindex" in (r.get("coverage") or "").lower():
            x["noindex"] = "yes"
        if (r.get("robots_txt") or "").upper() == "DISALLOWED":
            x["robots_blocked"] = "yes"
        uc = r.get("user_canonical") or ""
        if uc and exact_key(uc) != exact_key(r["url"]):
            x["canonical"] = uc
    for r in audit_rows.values():         # the engine's own crawl is the freshest evidence: it decides
        x = row(r.get("url") or "")
        if x is None:
            continue
        x["sources"].add("crawl")
        if not r.get("status"):
            continue                       # the fetch failed: no evidence either way
        redirected = bool(r.get("redirects")) or bool(r.get("final_url") and exact_key(r["final_url"]) != exact_key(r["url"]))
        status = int(r["status"])
        # a redirect that ends on an error is broken; one that ends on a page is a redirect
        x["http_status"], x["status_source"] = (status if redirected and status >= 400 else 301 if redirected else status), "crawl"
        if redirected:
            continue                       # the page it lands on is not this address: keep its flags out of it
        if x.get("google_crawl") and str(r.get("checked") or "") <= x["google_crawl"]:
            continue                       # Google saw the page after this crawl: its flags are the newer evidence
        x["noindex"], x["canonical"] = "", ""
        for i in r.get("issues") or []:
            code = i.get("code") if isinstance(i, dict) else ""
            if code == "noindex":
                x["noindex"] = "yes"
            elif code == "canonical_elsewhere":
                m = CANON.search(i.get("message", ""))
                if m:
                    x["canonical"] = m.group(1)
    # traffic per exact address, read from the files (the loaded data merges http/https/www variants)
    f = search_folder(site.domain)
    for p in _read_csv(f / "gsc_pages.csv"):
        x = row(p.get("page") or "")
        if x is not None:
            x["sources"].add("gsc-clicks")
            x["clicks"] += _n(p.get("clicks"))
            x["gsc_clicks"] += _n(p.get("clicks"))
            x["impressions"] += _n(p.get("impressions"))
    for p in _read_csv(f / "bing_pages.csv"):
        x = row(p.get("page") or "")
        if x is not None:
            x["sources"].add("bing-clicks")
            x["bing_clicks"] += _n(p.get("clicks"))
            x["clicks"] += _n(p.get("clicks"))
            x["impressions"] += _n(p.get("impressions"))
    return rows


def live_check(urls: list[str]) -> dict[str, int]:
    """Current status as Bingbot sees it: a redirect counts as 301; challenges and failures are left out."""
    def one(u: str):
        f = fetch_as(u, "Bingbot", tries=1, timeout=10)
        if f.error or not f.status or is_challenge(f.status, f.headers, f.text):
            return u, 0
        return u, 301 if f.redirects else f.status
    return {u: s for u, s in pmap(one, urls, workers=2) if s}


def finish(rows: dict[str, dict], checker: Callable[[list[str]], dict[str, int]] | None) -> list[dict]:
    stale = sorted((x for x in rows.values() if x["status_source"] == "bing-last-crawl"),
                   key=lambda x: (-(x["clicks"] + x["impressions"]), -int(x["http_status"] or 0), x["url"]))[:LIVE_MAX]
    if stale and checker:
        for u, status in checker([x["url"] for x in stale]).items():
            x = rows[exact_key(u)]
            x["http_status"], x["status_source"] = status, "live"
            x["sources"].add("live")
    out = []
    for x in rows.values():
        x["indexable"] = "no" if x["noindex"] == "yes" else "yes"
        x["index_known"] = x["index_known"] or "no"
        x["sources"] = " ".join(sorted(x["sources"]))
        out.append(x)
    return sorted(out, key=lambda r: r["url"])


def classify(rows: list[dict]) -> list[dict]:
    """Run the skill's script on the inventory (isolated interpreter, temp files)."""
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = Path(tmp) / "urls.csv", Path(tmp) / "triage.csv"
        with src.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(rows)
        subprocess.run([sys.executable, "-I", "-X", "utf8", str(SCRIPT), str(src), "--output", str(dst)],
                       check=True, capture_output=True, text=True, encoding="utf-8", timeout=300)
        with dst.open(newline="", encoding="utf-8") as f:
            out = list(csv.DictReader(f))
    for r in out:
        if r["triage_classification"] == "indexable-not-indexed" and r.get("index_known") != "yes":
            r.update(triage_classification="index-unknown", triage_risk="low", recommended_review="inspect-when-quota-allows",
                     triage_reason="Google has not inspected this URL yet, so its index status is unknown.")
    return out


NOINDEX_MIN_OUTSIDE = 10
LIFT_MIN_INLINKS = 3
MERGE_SIMILARITY = 0.6


SLUG_STOP = set("a an and the of for to in on with at by from how what why is are vs your my best".split())


def _slug_terms(url: str) -> set[str]:
    """The slug's words; numbers and years left out ("apple-watch-series-10" and "-12" are one topic), short model
    words kept ("vitamin-k2" is not "vitamin-e")."""
    segs = [s for s in urlsplit(url).path.split("/") if s]
    words = re.findall(r"[a-z0-9]+", segs[-1].lower()) if segs else []
    return {w.rstrip("s") if len(w) > 4 else w for w in words if not w.isdigit() and w not in SLUG_STOP}


def noindex_groups(sd, audit_rows: dict, inv: dict | None, sitemap: set[str]) -> dict | None:
    """Owner-review groups for live posts outside the sitemap (indexation's WordPress inventory). Report only: the
    skill forbids treating any of this as an automatic 410, redirect or noindex decision.
      lift_noindex  search history (Google or Bing) or LIFT_MIN_INLINKS+ links from indexable pages: the best ones
      merge_301     the slug says the same as a sitemap page (key-term overlap >= MERGE_SIMILARITY, differing only in
                    words many slugs share): near-duplicates
      gone_410      no search history, no links, no twin: scaled or legacy posts"""
    if not inv or inv.get("status") != "measured" or inv.get("outside", 0) < NOINDEX_MIN_OUTSIDE:
        return None
    noidx = {norm_url(s["url"]): s.get("noindex") for s in inv.get("sample") or []}
    keep = [(k, a.get("url") or k, _slug_terms(a.get("url") or "")) for k, a in audit_rows.items() if k in sitemap and a.get("status") == 200]
    # a word few slugs share names the topic ("k2" in best-vitamin-k2-supplements): twins may differ only in common words
    df = Counter(t for _, _, ts in keep for t in ts) + Counter(t for o in inv.get("outside_urls") or [] for t in _slug_terms(o["url"]))
    rare = lambda t: df.get(t, 0) <= 3   # noqa: E731

    def twin(mine: set[str], theirs: set[str]) -> float:
        if not mine or not theirs or any(rare(t) for t in mine ^ theirs):
            return 0.0
        return len(mine & theirs) / len(mine | theirs)
    lift, merge, gone = [], [], []
    for o in inv.get("outside_urls") or []:
        k = norm_url(o["url"])
        g, b = sd.pages.get(k) or {}, sd.bing_pages.get(k) or {}
        value = _n(g.get("clicks")) + _n(b.get("clicks")) + (_n(g.get("impressions")) + _n(b.get("impressions"))) / 40
        row = {"url": o["url"], "inlinks": o.get("inlinks", 0), "search_value": round(value, 1), "noindex": noidx.get(k)}
        if value > 0 or row["inlinks"] >= LIFT_MIN_INLINKS:
            lift.append(row)
            continue
        mine = _slug_terms(o["url"])
        best = max(((twin(mine, t), u) for _, u, t in keep), default=(0.0, ""))
        if best[0] >= MERGE_SIMILARITY:
            merge.append(row | {"into": best[1], "similarity": round(best[0], 2)})
        else:
            gone.append(row)
    lift.sort(key=lambda r: (-r["search_value"], -r["inlinks"], r["url"]))
    merge.sort(key=lambda r: (-r["similarity"], r["url"]))
    return {"checked": inv.get("checked"), "posts": inv.get("posts"), "outside": inv.get("outside"),
            "groups": {"lift_noindex": {"count": len(lift), "urls": lift[:25]},
                       "merge_301": {"count": len(merge), "urls": merge[:25]},
                       "gone_410": {"count": len(gone), "urls": gone[:25]}}}


NOINDEX_TEXT = {
    "lift_noindex": "lift noindex (and list in the sitemap) on the {n} live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them",
    "merge_301": "301-merge {n} live posts outside the sitemap into the sitemap page with the same slug topic, after checking each pair",
    "gone_410": "decide on {n} live posts outside the sitemap with no search history, links or twin (scaled or legacy): 410 them, or keep them noindexed",
}


def noindex_text(group: str, n: int) -> str:
    return NOINDEX_TEXT[group].format(n=n)


def analyze(site: Site, sd, audit_rows: dict, technical: set[str], day: date,
            checker: Callable[[list[str]], dict[str, int]] | None = live_check,
            stale_keys: set[str] | frozenset = frozenset()) -> dict | None:
    rows = inventory(site, sd, audit_rows, stale_keys)
    if not rows:
        return None
    out = classify(finish(rows, checker))
    out.sort(key=lambda r: (RISK_ORDER.get(r["triage_risk"], 9), -_n(r["impressions"]), r["url"]))
    review = [{"url": r["url"], "class": r["triage_classification"], "risk": r["triage_risk"], "review": r["recommended_review"],
               "reason": r["triage_reason"], "http_status": r["http_status"], "status_source": r["status_source"],
               "clicks": _n(r["clicks"]), "impressions": _n(r["impressions"]), "gsc_clicks": _n(r["gsc_clicks"]),
               "sources": r["sources"], "in_indexation": norm_url(r["url"]) in technical}
              for r in out if r["triage_classification"] in REVIEW]
    # every 5xx a current source confirms; run() gives the busiest their own review and counts the rest site-wide
    confirmed_5xx = [r for r in review if r["class"] == "server-error" and r["status_source"] in CURRENT]
    return {"updated": str(day), "urls": len(out),
            "counts": dict(Counter(r["triage_classification"] for r in out)),
            "risk": dict(Counter(r["triage_risk"] for r in out)),
            "status_sources": dict(Counter(r["status_source"] or "none" for r in out)),
            "live_checked": sum(1 for r in out if r["status_source"] == "live"),
            "confirmed_5xx_count": len(confirmed_5xx), "confirmed_5xx": [r["url"] for r in confirmed_5xx][:50],
            "review": review[:200], "rows": out}


def queue(res: dict) -> list[dict]:
    """Reviews worth an owner's time: search history, a current status, not already queued by indexation."""
    return [r for r in res["review"] if not r["in_indexation"] and r["risk"] in ("critical", "high")
            and r["status_source"] in CURRENT and r["clicks"] + r["impressions"] > 0]


def review_text(url: str, cls: str, review: str) -> str:
    """The owner action for one URL (the text add_action gets; its stable key is triage-<exact address>)."""
    return f"review {urlsplit(url).path or '/'} ({cls}): {review.replace('-', ' ')}"


def server_error_text(n: int) -> str:
    return f"{n} URLs answer crawlers with a server error (5xx): make removed pages return 404/410 and fix the rest"


def current_keys(rows: list[dict], n5: int, noindex: dict | None = None) -> dict:
    """Every finding this run classified (C6), as {"triage": keys}: each URL still in a review class, whatever its
    risk, traffic, status source or indexation queue (a URL is resolved only once it leaves those classes or the
    inventory), and the site-level 5xx ask while 3+ URLs answer 5xx, counting Bing's 5xx codes that could not be
    re-checked live (unknown is not fixed)."""
    keys = []
    for r in rows:
        if r["triage_classification"] in REVIEW:
            keys += store.action_keys(review_text(r["url"], r["triage_classification"], r["recommended_review"]),
                                      f"triage-{exact_key(r['url'])}")
    unverified = sum(1 for r in rows if r["triage_classification"] == "server-error" and r["status_source"] not in CURRENT)
    if n5 >= 3 or (unverified and n5 + unverified >= 3):
        keys += store.action_keys(server_error_text(n5), "triage-5xx")
    for g, v in ((noindex or {}).get("groups") or {}).items():
        if v["count"]:
            keys += store.action_keys(noindex_text(g, v["count"]), f"triage-noindex-{g}")
    return {"triage": keys}


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    sd = load_search(site.domain)
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    idx = store.read_json(store.data("indexation", f"{site.domain}.json"), {}) or {}
    technical = {norm_url(p["url"]) for p in idx.get("pages", []) if p.get("bucket") == "technical"}
    res = analyze(site, sd, audit_rows, technical, day, checker=live_check, stale_keys=stale_index_keys(site.domain))
    if not res:
        store.log_run("triage", site.domain, "no URLs to triage yet (crawl and search data first)", day)
        return {"urls": 0}
    rows = res.pop("rows")
    crawl_state = store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}
    noindex = noindex_groups(sd, audit_rows, store.read_json(store.data("indexation", "inventory", f"{site.domain}.json"), None),
                             set(crawl_state.get("sitemap_urls") or []))
    res["noindex_review"] = noindex
    # where the redirecting addresses come from: the sitemap, or only Bing's record of old links (its last crawl, not
    # the current state; 2026-12-08: 0 of 542 and 0 of 717 were in the live sitemaps)
    red = [r for r in rows if r["triage_classification"] == "redirect"]
    sm = {exact_key(u) for u in crawl_state.get("sitemap_urls") or []}
    res["redirects"] = {"total": len(red), "in_sitemap": sum(1 for r in red if exact_key(r["url"]) in sm) if sm else None,
                        "bing_last_crawl_only": sum(1 for r in red if r["status_source"] == "bing-last-crawl")}
    p = store.data("triage", f"{site.domain}.csv")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    store.write_json(store.data("triage", f"{site.domain}.json"), res)
    todo = queue(res)
    own = {r["url"] for r in todo[:5]}
    site_5xx = [u for u in res["confirmed_5xx"] if u not in own]
    for r in todo[:5]:
        store.add_action(site.domain, review_text(r["url"], r["class"], r["review"]),
                         f"triage:{r['class']}", "owner", link=r["url"],
                         evidence=f"{r['reason']} · {int(r['clicks'])} clicks, {int(r['impressions'])} impr. (Google + Bing) · "
                                  f"status from {r['status_source']}",
                         when=day, key=f"triage-{exact_key(r['url'])}")
    n5 = res["confirmed_5xx_count"] - (len(res["confirmed_5xx"]) - len(site_5xx))
    if n5 >= 3:
        eg = ", ".join(urlsplit(u).path for u in site_5xx[:3])
        store.add_action(site.domain, server_error_text(n5),
                         "triage:server-error", "owner", evidence=f"confirmed by the crawl, Google or a live fetch · e.g. {eg}",
                         when=day, key="triage-5xx")
    for g, v in ((noindex or {}).get("groups") or {}).items():
        if v["count"]:
            eg = ", ".join(urlsplit(u["url"]).path + (f" → {urlsplit(u['into']).path}" if u.get("into") else "") for u in v["urls"][:3])
            store.add_action(site.domain, noindex_text(g, v["count"]), "triage:noindex", "owner",
                             evidence=f"WordPress REST post list {noindex['checked']}: {noindex['outside']} of {noindex['posts']} posts "
                                      f"outside the sitemap · e.g. {eg} · report only: never an automatic 410, redirect or noindex",
                             when=day, key=f"triage-noindex-{g}")
    c = res["counts"]
    lines = ["*Do next*"]
    for i, r in enumerate(todo[:3], 1):
        lines.append(f"{i}. owner: {r['review'].replace('-', ' ')} · {urlsplit(r['url']).path or '/'} ({r['class']}, "
                     f"{int(r['clicks'])} clicks, {int(r['impressions'])} impr.)")
    if n5 >= 3:
        lines.append(f"{len(lines)}. owner: {n5} URLs answer 5xx to crawlers: return 404/410 for removed pages")
    if len(lines) == 1:
        held = [r for r in res["review"] if r["clicks"] + r["impressions"] > 0]
        in_idx = sum(1 for r in held if r["in_indexation"])
        if held:
            lines.append(f"1. nothing new to review: {in_idx} URLs with search history are in the indexation queue, "
                         f"{len(held) - in_idx} wait for a current status (Bing's last crawl only)")
        else:
            lines.append("1. nothing with search history is broken or suppressed")
    lines.append(f"*URL triage — {store.fmt_short(day)}* · {res['urls']} URLs · {c.get('healthy-indexed', 0)} healthy-indexed · "
                 f"{c.get('indexable-not-indexed', 0)} indexable-not-indexed · {c.get('index-unknown', 0)} not inspected · "
                 f"{res['live_checked']} re-checked live")
    if noindex:
        gr = noindex["groups"]
        lines.append(f"Live posts outside the sitemap: {noindex['outside']} of {noindex['posts']} · lift noindex "
                     f"{gr['lift_noindex']['count']} · 301-merge {gr['merge_301']['count']} · 410 or keep noindexed {gr['gone_410']['count']}")
    rd = res["redirects"]
    if rd["total"]:
        lines.append(f"Redirecting addresses: {rd['total']} · " + (f"{rd['in_sitemap']} in the sitemap · " if rd["in_sitemap"] is not None else "")
                     + f"{rd['bing_last_crawl_only']} known only from Bing's last crawl (old links Bing still follows)")
    lines.append("Provisional (portfolio-growth-command-center): never an automatic redirect, delete or noindex decision")
    lines.append(f"Details → {ctx.link(f'data/triage/{site.domain}.csv')}")
    return {"urls": res["urls"], "queued": min(len(todo), 5), "confirmed_5xx": n5, "current_keys": current_keys(rows, n5, noindex),
            "post": publish(ctx, "triage", site, lines)}
