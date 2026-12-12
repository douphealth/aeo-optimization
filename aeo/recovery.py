"""Indexation recovery cohort (engine v21, docs/engine-contracts.md C30.A): on a site under 50% indexed, every URL with
any recorded value, ranked, each with its diagnosis and, for a valuable 404, a 301 proposal.

Read-only: it reads only files other steps wrote (data/search/<domain>/, data/triage/<domain>.csv,
data/indexation/<domain>.json, data/crawl/<domain>-rows.json, the corpus cache when present, ACE's evidence through
run coordination) and writes data/recovery/<domain>.json. It never writes to a site and never adds an owner row: a
301 proposal is one decision per URL for the owner, with no engine write path (`applied` is always false).

Value per URL (each source named; a missing source is listed in `missing` and its field is null, never 0):
Google clicks and impressions over the stored 16 months, Bing clicks, GA4 sessions (90 days), GA4 affiliate clicks
(90 days), inbound links (Bing's link report, partial evidence), internal inlinks (the engine's crawl), and ACE's
commercial mark. `rank` is a heuristic ordering (execute._score plus links and commercial weight), not an estimate.

Diagnosis keeps observation and hypothesis apart: `observed` lists only facts with their source and date;
`hypotheses` are labelled "not proven". Nothing here calls a page or a site penalized.
"""
from __future__ import annotations

import csv
import re
from datetime import date
from urllib.parse import unquote, urlsplit

from . import store
from .config import Site, exact_key, norm_url

MAX_ROWS = 300                 # rows kept in the file (ranked); the counts cover every URL
REDIRECT_MIN_SIM = 0.25        # a 301 is proposed only to a page this close (shared terms / union of terms)
REDIRECT_MIN_MARGIN = 0.05     # ... and clearly closer than the second-best page
LINK_WEIGHT, COMMERCIAL_WEIGHT, AFFILIATE_WEIGHT = 25.0, 50.0, 5.0
STOP = set("""a an the and or but of in on at to for with from by about into over is are was were be been how what why
when which who your you our my best top vs review reviews guide com www html php page post category tag amp""".split())
WORD = re.compile(r"[a-z0-9]+")


def _csv(path) -> list[dict] | None:
    try:
        with open(path, encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))
    except (OSError, csv.Error, UnicodeDecodeError):
        return None


def _n(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def terms(text: str) -> set[str]:
    out = set()
    for w in WORD.findall(unquote(str(text or "")).lower().replace("-", " ").replace("_", " ")):
        if w in STOP or len(w) < 3 or w.isdigit():
            continue
        out.add(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def slug_terms(url: str) -> set[str]:
    return terms(" ".join(urlsplit(url).path.split("/")))


def similarity(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _sources(site: Site) -> tuple[dict, list[str]]:
    """Every per-URL value source as norm_url -> number, and the names of the missing ones."""
    f = store.data("search", site.domain)
    missing, val = [], {k: {} for k in ("gsc_clicks_16m", "gsc_impressions_16m", "bing_clicks", "ga4_sessions_90d",
                                        "affiliate_clicks_90d", "inbound_links")}

    def add(field, url, n):
        if url:
            k = norm_url(url)
            val[field][k] = val[field].get(k, 0.0) + n
    rows = _csv(f / "gsc_page_weekly_16m.csv")
    if rows is None:
        missing += ["gsc_clicks_16m", "gsc_impressions_16m"]
    for r in rows or []:
        add("gsc_clicks_16m", r.get("page"), _n(r.get("clicks")))
        add("gsc_impressions_16m", r.get("page"), _n(r.get("impressions")))
    for name, file, col, field in (("bing", "bing_pages_all.csv", "clicks", "bing_clicks"),
                                   ("ga4", "ga4_pages_90d.csv", "sessions", "ga4_sessions_90d"),
                                   ("ga4 affiliate", "ga4_affiliate.csv", "clicks", "affiliate_clicks_90d"),
                                   ("bing links", "bing_links.csv", "count", "inbound_links")):
        rows = _csv(f / file)
        if rows is None:
            missing.append(field)
        for r in rows or []:
            u = str(r.get("page") or r.get("url") or "")
            add(field, site.abs(u) if u.startswith("/") else u, _n(r.get(col)))
    for field in missing:
        val[field] = None
    return val, missing


def _top_queries(site: Site) -> dict[str, list[str]]:
    f = store.data("search", site.domain)
    out: dict[str, list[tuple[float, str]]] = {}
    for file in ("gsc_queries.csv", "gsc_queries_prior.csv", "bing_page_queries.csv"):
        for r in _csv(f / file) or []:
            if r.get("page") and r.get("query"):
                out.setdefault(norm_url(r["page"]), []).append((_n(r.get("impressions")) + 10 * _n(r.get("clicks")), r["query"]))
    return {k: [q for _, q in sorted(v, reverse=True)[:10]] for k, v in out.items()}


def _live_pages(site: Site, triage: list[dict], index_doc: dict) -> dict[str, dict]:
    """norm_url -> {url, title, terms} of live, indexable pages (redirect targets). Titles from the engine's crawl and
    indexation, headings from the corpus cache when this machine has it."""
    titles = {norm_url(p["url"]): p.get("title") or "" for p in index_doc.get("pages") or [] if p.get("url")}
    crawl = store.read_json(store.data("crawl", f"{site.domain}-rows.json"), {}) or {}
    for k, r in crawl.items():
        if isinstance(r, dict) and r.get("status") == 200 and r.get("title"):
            titles.setdefault(norm_url(str(k).split("|", 1)[0]), r["title"])
    heads: dict[str, str] = {}
    try:
        from . import corpus
        doc = corpus.load(site.domain) or {}
        for e in (doc.get("posts") or {}).values():
            if isinstance(e, dict) and e.get("link"):
                heads[norm_url(e["link"])] = " ".join([str(e.get("title") or "")] + [str(h) for h in e.get("heads") or []])
    except Exception:
        heads = {}
    out = {}
    for r in triage:
        if str(r.get("http_status")) == "200" and r.get("indexable") == "yes" and r.get("noindex") != "yes":
            k = norm_url(r["url"])
            text = " ".join([titles.get(k, ""), heads.get(k, ""), " ".join(urlsplit(r["url"]).path.split("/"))])
            out[k] = {"url": r["url"], "title": titles.get(k, ""), "terms": terms(text)}
    return out


def propose_redirect(url: str, queries: list[str], live: dict[str, dict]) -> dict:
    """The live page closest to a 404's address and its search queries; a proposal only above REDIRECT_MIN_SIM and
    clearly ahead of the runner-up, else why not."""
    src = slug_terms(url) | {t for q in queries for t in terms(q)}
    scored = sorted(((similarity(src, p["terms"]), k) for k, p in live.items() if k != norm_url(url)), reverse=True)
    if not src or not scored or scored[0][0] < REDIRECT_MIN_SIM:
        return {"kind": "none", "why": "no live page shares enough of this address's terms and queries "
                                       f"(best {scored[0][0]:.2f} < {REDIRECT_MIN_SIM})" if scored else "no live page to compare"}
    best, k = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0.0
    if best - second < REDIRECT_MIN_MARGIN:
        return {"kind": "none", "why": f"two live pages are as close ({best:.2f} vs {second:.2f}): the owner picks, or restores the page"}
    p = live[k]
    return {"kind": "redirect_301", "from": url, "to": p["url"], "to_title": p["title"], "similarity": round(best, 2),
            "runner_up": round(second, 2), "shared_terms": sorted(src & p["terms"])[:12],
            "basis": "terms of the old address and its search queries vs the live page's title, headings and address",
            "decision": "owner, one per URL", "applied": False}


CURRENT_SOURCES = ("live", "crawl")   # a status the engine fetched itself; Bing's last crawl or an inspection is not now


def build(site: Site, day: date, index_doc: dict | None = None, commercial: set[str] | None = None,
          commercial_why: str = "", *, persist: bool = True) -> dict | None:
    """The cohort for one site, or None when the triage inventory is missing (nothing to diagnose)."""
    triage = _csv(store.data("triage", f"{site.domain}.csv"))
    if triage is None:
        return None
    index_doc = index_doc if index_doc is not None else (store.read_json(store.data("indexation", f"{site.domain}.json"), {}) or {})
    sitemap = {norm_url(p["url"]) for p in index_doc.get("pages") or [] if p.get("url")} if index_doc.get("pages") else None
    inlinks = {norm_url(p["url"]): p.get("inlinks") for p in index_doc.get("pages") or [] if p.get("url")}
    insp = {exact_key(r["url"]): r for r in _csv(store.data("search", site.domain, "gsc_index.csv")) or [] if r.get("url")}
    val, missing = _sources(site)
    queries = _top_queries(site)
    live = _live_pages(site, triage, index_doc)
    suppressed = bool((index_doc.get("suppression") or {}).get("suppressed"))
    rows = []
    for r in triage:
        url = r.get("url") or ""
        k = norm_url(url)
        value = {f: (None if v is None else round(v.get(k, 0.0), 1)) for f, v in val.items()}
        value["internal_inlinks"] = inlinks.get(k)
        value["commercial"] = None if commercial is None else (k in commercial)
        rank = sum(_n(value[f]) * w for f, w in (("gsc_clicks_16m", 10), ("bing_clicks", 10), ("ga4_sessions_90d", 1),
                                                 ("gsc_impressions_16m", 0.1), ("inbound_links", LINK_WEIGHT),
                                                 ("affiliate_clicks_90d", AFFILIATE_WEIGHT)))
        rank += COMMERCIAL_WEIGHT if value["commercial"] else 0.0
        i = insp.get(exact_key(url)) or {}
        indexed = i.get("verdict") == "PASS" or r.get("indexed") == "yes"
        status = r.get("http_status") or ""
        # v21 review: a Bing last-crawl code (or an inspection's) is not the current state (CLAUDE.md): it never
        # skips a URL as a redirect, never counts as a 404 and never earns a 301 proposal, only a re-check
        current = (r.get("status_source") or "") in CURRENT_SOURCES
        if indexed or rank <= 0 or (current and status in ("301", "302", "308")):
            continue
        diag = {"http_status": int(status) if status.isdigit() else None, "status_source": r.get("status_source") or None,
                "status_current": current,
                "noindex": r.get("noindex") == "yes", "robots_blocked": r.get("robots_blocked") == "yes",
                "canonical": r.get("canonical") or None, "in_sitemap": None if sitemap is None else k in sitemap,
                "verdict": i.get("verdict") or None, "coverage": i.get("coverage") or None,
                "google_canonical": i.get("google_canonical") or None, "inspected": i.get("inspected") or None,
                "last_crawl": i.get("last_crawl") or r.get("google_crawl") or None}
        observed = [(f"HTTP {status} ({diag['status_source']})" + ("" if current else ": not the current state"))
                    if status else "HTTP status not recorded"]
        if diag["noindex"]:
            observed.append("noindex on the page")
        if diag["robots_blocked"]:
            observed.append("robots.txt blocks Googlebot")
        if diag["canonical"]:
            observed.append(f"canonical points to {diag['canonical']}")
        if diag["in_sitemap"] is False:
            observed.append("not in the sitemap")
        if diag["coverage"]:
            observed.append(f"Google: {diag['coverage']} (inspected {diag['inspected'] or '?'}, last crawl {diag['last_crawl'] or 'none'})")
        hyp = []
        if suppressed:
            hyp.append("site-level: Google crawls this site very little, so a per-page fix alone may not move it (not proven)")
        if status == "200" and diag["coverage"] == "URL is unknown to Google":
            hyp.append("discovery: Google has not crawled it yet; internal links from indexed pages may help (not proven)")
        if diag["coverage"] and "not indexed" in diag["coverage"].lower() and "crawled" in diag["coverage"].lower():
            hyp.append("Google crawled it and chose not to index it: a quality or duplication judgment (not proven)")
        row = {"url": url, "rank": round(rank, 1), "value": value, "diagnosis": diag, "observed": observed, "hypotheses": hyp}
        if status and not current:
            row["proposal"] = {"kind": "recheck", "why": f"HTTP {status} is from {diag['status_source'] or 'an unknown source'}, "
                                                         "not a fetch of the page now: triage's live check decides first",
                               "applied": False}
        elif status in ("404", "410"):
            row["proposal"] = propose_redirect(url, queries.get(k, []), live)
        elif status == "200" and (diag["noindex"] or diag["robots_blocked"] or diag["in_sitemap"] is False):
            row["proposal"] = {"kind": "owner_check", "why": "a page with recorded value is held out of the index by the "
                                                             "site itself (see observed)", "applied": False}
        rows.append(row)
    rows.sort(key=lambda x: (-x["rank"], x["url"]))
    counts = {"cohort": len(rows),
              "http_404": sum(r["diagnosis"]["http_status"] in (404, 410) and r["diagnosis"]["status_current"] for r in rows),
              "rechecks": sum((r.get("proposal") or {}).get("kind") == "recheck" for r in rows),
              "redirect_proposals": sum((r.get("proposal") or {}).get("kind") == "redirect_301" for r in rows),
              "owner_checks": sum((r.get("proposal") or {}).get("kind") == "owner_check" for r in rows),
              "commercial": sum(bool(r["value"]["commercial"]) for r in rows)}
    doc = {"updated": str(day), "domain": site.domain, "indexed": index_doc.get("indexed"), "total": index_doc.get("total"),
           "suppressed": suppressed, "missing": missing,
           "commercial_source": commercial_why or ("not read" if commercial is None else "ACE evidence"),
           "rank_basis": ("heuristic order, not an estimate: 10 x clicks (Google 16 months, Bing) + GA4 sessions + "
                          f"0.1 x impressions + {LINK_WEIGHT:g} x inbound links + {AFFILIATE_WEIGHT:g} x affiliate clicks "
                          f"+ {COMMERCIAL_WEIGHT:g} if ACE marks it commercial"),
           "counts": counts, "rows": rows[:MAX_ROWS] if persist else rows}
    if persist:
        store.write_json(store.data("recovery", f"{site.domain}.json"), doc)
    return doc


def summary_line(doc: dict) -> str:
    c = doc["counts"]
    top = ", ".join(urlsplit(r["url"]).path for r in doc["rows"][:3])
    return (f"recovery cohort: {c['cohort']} unindexed URLs with recorded value ({c['http_404']} answer 404, "
            f"{c['redirect_proposals']} with a 301 proposal for the owner, {c['owner_checks']} held out by the site, "
            f"{c.get('rechecks', 0)} to re-check: status from Bing's last crawl)"
            + (f"; top: {top}" if top else "") + (f"; missing: {', '.join(doc['missing'])}" if doc["missing"] else ""))
