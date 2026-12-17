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
from datetime import date, timedelta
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


# ---------------- v22 (C32.C): root cause per URL, its repair and handler ----------------

# class -> (repairs in order, each (kind, handler, executor)). A handler "fix:<kind>" is an existing auto_fix path; an
# "owner:<kind>" repair is one decision per URL through the owner queue (never bulk, never applied by the engine); a
# "research:" one is read-only. Nothing here writes.
REPAIRS = {
    "live_404_equity": [("redirect_301_proposal", "owner:redirect_301", "owner")],
    "unverified_status": [("recheck", "research:recovery_recheck", "auto")],
    "waf_challenge": [("waf_allow_ask", "owner:waf", "owner")],
    "robots_blocked": [("robots_fix_ask", "owner:robots", "owner")],
    "noindex": [("noindex_lift_proposal", "owner:noindex_lift", "owner")],
    "redirect_chain": [("internal_redirect", "fix:internal_redirect", "auto"), ("redirect_chain_ask", "owner:redirect_chain", "owner")],
    "canonical_elsewhere": [("canonical_fix_proposal", "owner:canonical", "owner")],
    "duplicate_twin": [("canonical_or_merge_review", "owner:duplicate", "owner")],
    "soft_404": [("refresh_candidate", "owner:refresh", "owner")],
    "crawled_not_indexed": [("internal_links", "fix:internal_links", "auto"), ("refresh_candidate", "owner:refresh", "owner")],
    "not_discovered": [("internal_links", "fix:internal_links", "auto"), ("sitemap_fix_ask", "owner:sitemap", "owner")],
    "not_inspected": [("inspect", "research:url_inspection", "auto")],
}
CHALLENGE_CODES = (401, 403, 429, 503)
THIN_TEXT = 1500            # characters of visible text under which a crawled page reads as a thin or empty template
HELD_IN_UPDATE = ("refresh_candidate",)   # judged on traffic: held while updates.evaluation_hold is on (CLAUDE.md)


def _same(a: str, b: str) -> bool:
    return bool(a) and bool(b) and norm_url(a) == norm_url(b)


def cause(url: str, r: dict, diag: dict, crawl: dict | None, inspection: dict, set_by: str | None,
          pruned: bool) -> dict:
    """{class, confirmed, evidence[], detail} for one unindexed URL with value, from stored data only. `confirmed` is
    true only when an observation names the cause (Google's own coverage words, the page's served tags, a fetch of
    ours as Googlebot); a cause inferred from absence is a hypothesis."""
    status = diag.get("http_status")
    cov = str(diag.get("coverage") or "")
    low = cov.lower()
    ev: list[str] = []
    g = crawl or {}
    if status in (404, 410) and diag.get("status_current"):
        return {"class": "live_404_equity", "confirmed": True,
                "evidence": [f"HTTP {status} on our fetch ({diag.get('status_source')})", "recorded value (see value)"]}
    if status and not diag.get("status_current"):
        return {"class": "unverified_status", "confirmed": False,
                "evidence": [f"HTTP {status} from {diag.get('status_source') or 'an unknown source'}: not a fetch now"]}
    if "access forbidden" in low or "blocked due to" in low and "403" in low or "(401)" in low:
        # Google's own fetch was refused: the one confirmed wall (v22 review)
        return {"class": "waf_challenge", "confirmed": True, "evidence": [f"Google: {cov}"]}
    if diag.get("robots_blocked") or str(inspection.get("robots_txt") or "").upper() == "DISALLOWED":
        return {"class": "robots_blocked", "confirmed": True,
                "evidence": ["robots.txt blocks Googlebot (" + ("triage" if diag.get("robots_blocked") else "URL Inspection") + ")"]}
    if diag.get("noindex") or "noindex" in low:
        who = ("the engine (prune record)" if pruned else set_by) or "not known (no prune record; research.noindex has not named it)"
        return {"class": "noindex", "confirmed": True,
                "evidence": [("noindex served (triage)" if diag.get("noindex") else f"Google: {cov}"), f"set by: {who}"],
                "set_by": who}
    if int(g.get("redirects") or 0) >= 2:
        return {"class": "redirect_chain", "confirmed": True,
                "evidence": [f"{g.get('redirects')} redirects to {g.get('final_url')} on our Googlebot fetch"]}
    canon = str(diag.get("canonical") or g.get("canonical") or "")
    if canon and not _same(canon, url):
        return {"class": "canonical_elsewhere", "confirmed": True, "evidence": [f"the page's canonical is {canon}"]}
    gcanon = str(diag.get("google_canonical") or "")
    if (gcanon and not _same(gcanon, url)) or "duplicate" in low:
        return {"class": "duplicate_twin", "confirmed": True,
                "evidence": [f"Google: {cov or 'canonical chosen elsewhere'}" + (f"; Google's canonical {gcanon}" if gcanon else "")]}
    if r.get("soft_404") == "yes" or "soft 404" in low:
        return {"class": "soft_404", "confirmed": True, "evidence": ["soft 404 (" + ("triage" if r.get("soft_404") == "yes" else "Google") + ")"]}
    text = g.get("text")
    if "crawled - currently not indexed" in low:
        if isinstance(text, (int, float)) and (text < THIN_TEXT or g.get("shell")):
            return {"class": "soft_404", "confirmed": False,
                    "evidence": [f"Google: {cov}", f"{int(text)} characters of text on our fetch: a thin or empty template (not proven)"]}
        return {"class": "crawled_not_indexed", "confirmed": True, "evidence": [f"Google: {cov} (last crawl {diag.get('last_crawl') or 'none'})"]}
    if "unknown to google" in low or "discovered - currently not indexed" in low:
        if diag.get("in_sitemap") is False:
            ev.append("not in the sitemap")
        inl = r.get("_inlinks")
        if inl == 0:
            ev.append("no internal links on our crawl")
        return {"class": "not_discovered", "confirmed": True, "evidence": [f"Google: {cov}"] + ev}
    if g.get("status") in CHALLENGE_CODES:
        # v22 review: our runner's wall is no evidence about Google (C25.7): a hypothesis, after Google's own classes
        fetch_ok = str(inspection.get("page_fetch") or "").upper() == "SUCCESSFUL"
        return {"class": "waf_challenge", "confirmed": False,
                "evidence": [f"our fetch with Googlebot's user agent got HTTP {g.get('status')} (runner vantage, not Google's)"]
                + ([f"Google: {cov}"] if cov else [])
                + ([f"Google's own fetch succeeded ({inspection.get('inspected')}): the block may be our runner only"] if fetch_ok else [])}
    if not cov:
        return {"class": "not_inspected", "confirmed": False, "evidence": ["no URL Inspection on record"]}
    return {"class": "not_inspected", "confirmed": False, "evidence": [f"Google: {cov}: no repair class matches"]}


def repairs_for(c: dict, diag: dict, hold: tuple[bool, str], proposal: dict | None) -> list[dict]:
    """The repairs a cause maps to, in order, with handler and executor; a sitemap ask only when the URL is out of the
    sitemap; a refresh candidate held during an update hold; a 301 only as propose_redirect found one."""
    out = []
    for kind, handler, executor in REPAIRS.get(c["class"], []):
        if kind == "sitemap_fix_ask" and diag.get("in_sitemap") is not False:
            continue
        rep = {"kind": kind, "handler": handler, "executor": executor, "applied": False}
        if kind == "redirect_301_proposal":
            if (proposal or {}).get("kind") != "redirect_301":
                rep.update(kind="restore_or_redirect_review", note=(proposal or {}).get("why") or "no 301 target found")
            else:
                rep.update(to=proposal.get("to"), similarity=proposal.get("similarity"), decision="owner, one per URL")
        if kind in HELD_IN_UPDATE and hold[0]:
            rep.update(held=True, held_why=hold[1])
        if kind == "noindex_lift_proposal" and str(c.get("set_by") or "").startswith("the engine"):
            rep.update(handler="undo:unprune", note="the engine's own prune: `aeo unprune <url> --site D` restores it")
        out.append(rep)
    return out


def _noindex_set_by(domain: str) -> dict[str, str]:
    doc = store.read_json(store.data("prepared", domain, "noindex-lift.json"), {}) or {}
    return {norm_url(p["url"]): str(p.get("set_by") or "") for p in doc.get("proposals") or [] if isinstance(p, dict) and p.get("url")}


def _pruned(domain: str) -> set[str]:
    try:
        from .modules.links import prune_held
        return {norm_url(u) for u in prune_held(domain)}
    except Exception:  # noqa: BLE001 - unreadable prune records name no setter (the class still says noindex)
        return set()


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
    crawl_rows = store.read_json(store.data("crawl", f"{site.domain}-rows.json"), {}) or {}
    as_google = {norm_url(str(k).split("|", 1)[0]): v for k, v in crawl_rows.items()
                 if isinstance(v, dict) and str(k).endswith("|Googlebot")}
    set_by, pruned = _noindex_set_by(site.domain), _pruned(site.domain)
    try:
        from .modules.updates import evaluation_hold
        hold = evaluation_hold(day, site.domain)
    except Exception as exc:  # noqa: BLE001 - an unknown hold holds (fail closed)
        hold = (True, f"update hold unknown ({type(exc).__name__})")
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
        indexed = i.get("verdict") == "PASS" if i.get("verdict") else r.get("indexed") == "yes"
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
        r["_inlinks"] = value["internal_inlinks"]
        c = cause(url, r, diag, as_google.get(k), i, set_by.get(k), k in pruned)
        if status and not current:
            row["proposal"] = {"kind": "recheck", "why": f"HTTP {status} is from {diag['status_source'] or 'an unknown source'}, "
                                                         "not a fetch of the page now: triage's live check decides first",
                               "applied": False}
        elif status in ("404", "410"):
            row["proposal"] = propose_redirect(url, queries.get(k, []), live)
        elif status == "200" and (diag["noindex"] or diag["robots_blocked"] or diag["in_sitemap"] is False):
            row["proposal"] = {"kind": "owner_check", "why": "a page with recorded value is held out of the index by the "
                                                             "site itself (see observed)", "applied": False}
        row["cause"] = {**c, "repairs": repairs_for(c, diag, hold, row.get("proposal"))}
        rows.append(row)
    rows.sort(key=lambda x: (-x["rank"], x["url"]))
    counts = {"cohort": len(rows),
              "http_404": sum(r["diagnosis"]["http_status"] in (404, 410) and r["diagnosis"]["status_current"] for r in rows),
              "rechecks": sum((r.get("proposal") or {}).get("kind") == "recheck" for r in rows),
              "redirect_proposals": sum((r.get("proposal") or {}).get("kind") == "redirect_301" for r in rows),
              "owner_checks": sum((r.get("proposal") or {}).get("kind") == "owner_check" for r in rows),
              "commercial": sum(bool(r["value"]["commercial"]) for r in rows),
              "causes": dict(sorted(_count(r["cause"]["class"] for r in rows).items())),
              "confirmed": sum(bool(r["cause"]["confirmed"]) for r in rows)}
    doc = {"updated": str(day), "domain": site.domain, "indexed": index_doc.get("indexed"), "total": index_doc.get("total"),
           "suppressed": suppressed, "missing": missing,
           "commercial_source": commercial_why or ("not read" if commercial is None else "ACE evidence"),
           "rank_basis": ("heuristic order, not an estimate: 10 x clicks (Google 16 months, Bing) + GA4 sessions + "
                          f"0.1 x impressions + {LINK_WEIGHT:g} x inbound links + {AFFILIATE_WEIGHT:g} x affiliate clicks "
                          f"+ {COMMERCIAL_WEIGHT:g} if ACE marks it commercial"),
           "counts": counts, "rows": rows[:MAX_ROWS] if persist else rows}
    if persist:
        old = store.read_json(store.data("recovery", f"{site.domain}.json"), {}) or {}
        if isinstance(old, dict) and isinstance(old.get("tracking"), dict):
            doc["tracking"] = old["tracking"]           # track() owns it; a rebuild never drops a measurement
        store.write_json(store.data("recovery", f"{site.domain}.json"), doc)
    return doc


def _count(items) -> dict:
    out: dict = {}
    for x in items:
        out[x] = out.get(x, 0) + 1
    return out


def summary_line(doc: dict) -> str:
    c = doc["counts"]
    top = ", ".join(urlsplit(r["url"]).path for r in doc["rows"][:3])
    return (f"recovery cohort: {c['cohort']} unindexed URLs with recorded value ({c['http_404']} answer 404, "
            f"{c['redirect_proposals']} with a 301 proposal for the owner, {c['owner_checks']} held out by the site, "
            f"{c.get('rechecks', 0)} to re-check: status from Bing's last crawl)"
            + (f"; top: {top}" if top else "") + (f"; missing: {', '.join(doc['missing'])}" if doc["missing"] else ""))


# ---------------- v22 (C32.C): after a repair goes live: a fresh inspection, then 7/14/28-day index state ----------------

CHECKPOINTS = (7, 14, 28)
REINSPECT_GRACE = 3          # a checkpoint's inspection may come this many days after it
LINK_TARGETS_MAX = 20        # recovery URLs fed to the internal-link plan as priority targets per site


def load(domain: str) -> dict:
    doc = store.read_json(store.data("recovery", f"{domain}.json"), {}) or {}
    return doc if isinstance(doc, dict) else {}


def cohort_doc(site: Site, day: date, max_age_days: int = 7) -> dict | None:
    """The stored cohort when it is at most `max_age_days` old, else one built now from stored files (not saved)."""
    doc = load(site.domain)
    try:
        fresh = (day - date.fromisoformat(str(doc.get("updated"))[:10])).days <= max_age_days
    except ValueError:
        fresh = False
    if doc.get("rows") is not None and fresh:
        return doc
    idx = store.read_json(store.data("indexation", f"{site.domain}.json"), {}) or {}
    if not isinstance(idx, dict) or idx.get("rate") is None or idx["rate"] >= 0.5:
        return None
    return build(site, day, idx, persist=False)


def link_targets(site: Site, day: date) -> dict[str, dict]:
    """norm_url -> {reason, value}: the cohort's URLs whose cause maps to internal links (not discovered, crawled not
    indexed), best ranked first, at most LINK_TARGETS_MAX. The link plan puts them first (links.plan `priority`)."""
    doc = cohort_doc(site, day)
    out: dict[str, dict] = {}
    for r in (doc or {}).get("rows") or []:
        c = r.get("cause") or {}
        if any(x.get("handler") == "fix:internal_links" for x in c.get("repairs") or []):
            out[norm_url(r["url"])] = {"reason": f"recovery: {c.get('class')} ({'confirmed' if c.get('confirmed') else 'hypothesis'})",
                                       "value": 1000.0 + float(r.get("rank") or 0)}
        if len(out) >= LINK_TARGETS_MAX:
            break
    return out


def _inspections(domain: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in _csv(store.data("search", domain, "gsc_index.csv")) or []:
        if r.get("url") and r.get("inspected"):
            out.setdefault(norm_url(r["url"]), []).append(r)
    hist = store.data("search", domain, "gsc_index_history.csv")
    for r in _csv(hist) or []:
        if r.get("url") and r.get("inspected"):
            out.setdefault(norm_url(r["url"]), []).append(r)
    for v in out.values():
        v.sort(key=lambda x: str(x.get("inspected")))
    return out


def _state(r: dict | None) -> str | None:
    if not r:
        return None
    return "indexed" if r.get("verdict") == "PASS" else str(r.get("coverage") or r.get("verdict") or "") or None


def _repair_identity(f: dict, target: str) -> dict:
    """Never infer a request from a post and day. Legacy records retain explicitly unverified attribution."""
    if f.get("request_id") and f.get("op_id"):
        return {"request_id": f["request_id"], "op_id": f["op_id"], "attribution": "exact_request"}
    at = str(f.get("at") or f.get("date") or "")
    return {"op_id": f"fix:{f.get('fix') or 'unknown'}:{norm_url(f.get('url') or '')}>{target}@{at}",
            "attribution": "legacy_fix_record"}


def _measure(start: date, rows: list[dict], day: date, snap: dict | None = None) -> tuple[dict, dict, list[dict]]:
    # Date-only inspection evidence on the intervention day has ambiguous ordering.
    before = [r for r in rows if str(r["inspected"])[:10] < str(start)]
    after = [r for r in rows if str(start) < str(r["inspected"])[:10] <= str(day)]
    prior = before[-1] if before else None
    baseline = {"state": _state(prior), "inspected": prior["inspected"] if prior else None}
    # v25 (C36.F): no inspection before the repair in the log: the verdict stored when the write was decided
    # (experiment.snapshot), only if that inspection itself predates the repair; else the baseline stays missing
    ins = (snap or {}).get("inspection") or {}
    if baseline["state"] is None and ins.get("inspected") and str(ins["inspected"])[:10] < str(start):
        baseline = {"state": _state(ins), "inspected": ins["inspected"], "source": "pre-write snapshot"}
    checks = {}
    for n in CHECKPOINTS:
        at = start + timedelta(days=n)
        if day < at:
            checks[str(n)] = {"due": str(at), "state": None}
            continue
        seen = [r for r in after if str(at) <= str(r["inspected"])[:10] <= str(at + timedelta(days=REINSPECT_GRACE))]
        observed = seen[-1] if seen else None
        st, base = _state(observed), baseline["state"]
        direction = ("unknown" if st is None or base is None else "unchanged" if st == base
                     else "improved" if st == "indexed" else "regressed" if base == "indexed" else "changed")
        checks[str(n)] = {"due": str(at), "state": st, "inspected": observed["inspected"] if observed else None,
                          "changed": None if st is None or base is None else st != base, "direction": direction}
    return baseline, checks, after


# Only actual verified fixes are admitted; proposed, saved-only and unverified operations are not outcomes.
RECOVERY_FIXES = frozenset({"internal_links", "internal_404", "internal_redirect", "unlink", "refresh",
                            "content_tier_a", "answer_box", "faq_schema", "seo_title", "seo_description",
                            "seo_meta", "meta_trim"})


def track(site: Site, day: date, persist: bool = True) -> dict:
    """Track verified interventions on recovery URLs, each with its own operation receipt and inspection windows.
    Distinguish public verification from WordPress/crawl evidence. Observed transitions are not causal lift.
    Reads stored records only; redirect/canonical/sitemap proposals are not treated as implemented repairs."""
    doc = cohort_doc(site, day)
    stored = load(site.domain)
    tracking = dict(stored.get("tracking") or {}) if isinstance(stored.get("tracking"), dict) else {}
    if doc is None and not tracking:
        return {"tracked": 0}
    cohort = {norm_url(r["url"]): r for r in (doc or {}).get("rows") or []}
    fixes = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
    for f in fixes if isinstance(fixes, list) else []:
        if not isinstance(f, dict) or f.get("fix") not in RECOVERY_FIXES or f.get("result") != "live":
            continue
        kind = f["fix"]
        target = f.get("target") if kind == "internal_links" else f.get("url")
        if not target or not site.owns(target):
            continue
        k = norm_url(target)
        if k not in cohort and k not in tracking:
            continue
        at = str(f.get("at") or f.get("date") or "")
        try:
            if date.fromisoformat(at[:10]) > day:
                continue
        except ValueError:
            continue
        e = tracking.setdefault(k, {"url": cohort.get(k, {}).get("url") or target, "repairs": []})
        identity = _repair_identity(f, k)
        key = identity.get("request_id") or identity["op_id"]
        if not any(x.get("kind") == kind and ((x.get("request_id") or x.get("op_id")) == key
                   or (not identity.get("request_id") and not x.get("request_id")
                       and x.get("from") == f.get("url") and x.get("live_at") == at))
                   for x in e["repairs"]):
            e["repairs"].append({"kind": kind, "from": f.get("url"), "live_at": at, **identity,
                                 "verified_at": str(f.get("rechecked") or f.get("at") or f.get("date") or ""),
                                 "verification_source": f.get("verified_by") or "live_fix_record",
                                 "cause": (cohort.get(k, {}).get("cause") or {}).get("class")})
    insp = _inspections(site.domain)
    due = 0
    for k, e in tracking.items():
        lives = []
        for x in e.get("repairs") or []:
            try:
                dt = date.fromisoformat(str(x.get("live_at") or "")[:10])
                if dt <= day:
                    lives.append(dt)
            except ValueError:
                continue
        if not lives:
            continue
        start = min(lives)
        rows = insp.get(k, [])
        e["first_live"] = str(start)
        e["baseline"], e["checks"], after = _measure(start, rows, day, _snap(site.domain, e.get("url") or k, start))
        e["inspect_queued"] = reinspect(e, day, after)
        # Each later intervention gets its own baseline and due windows, not the first repair's.
        for repair in e.get("repairs") or []:
            if not repair.get("attribution"):
                repair["attribution"] = "legacy_unverified"
            try:
                live = date.fromisoformat(str(repair.get("live_at") or "")[:10])
            except ValueError:
                continue
            repair["baseline"], repair["checks"], observed = _measure(live, rows, day, _snap(site.domain, e.get("url") or k, live))
            e["inspect_queued"] = e["inspect_queued"] or reinspect({"first_live": str(live)}, day, observed)
        due += bool(e["inspect_queued"])
    if persist:
        with store.LOCK:
            cur = load(site.domain) or {"domain": site.domain}
            cur["tracking"] = tracking
            store.write_json(store.data("recovery", f"{site.domain}.json"), cur)
    return {"tracked": len(tracking), "inspect_due": due,
            "changed": sum(1 for e in tracking.values() for c in (e.get("checks") or {}).values() if c.get("changed"))}


def _snap(domain: str, url: str, start: date) -> dict | None:
    try:
        from .experiment import baseline_before
        return baseline_before(domain, url, start)
    except Exception:  # noqa: BLE001 - no snapshot: the baseline stays what the log says
        return None


def reinspect(e: dict, day: date, after: list[dict]) -> bool:
    """A fresh inspection is due: none since the repair went live, or a checkpoint passed with none in its window."""
    if not e.get("first_live"):
        return False
    start = date.fromisoformat(e["first_live"])
    if not after:
        # A first verification remains useful even if a checkpoint was missed.
        return day > start
    last = str(after[-1]["inspected"])[:10]
    for n in CHECKPOINTS:
        at = start + timedelta(days=n)
        if at <= day <= at + timedelta(days=REINSPECT_GRACE) and last < str(at):
            return True
    return False


def reinspect_urls(domain: str) -> list[str]:
    """URLs whose repair went live and need a fresh URL Inspection now (track's `inspect_queued`): searchdata.refresh_index
    puts them in its bounded recovery slice, inside the shared quota and the siblings' claims."""
    out: dict[str, str] = {}     # one URL once (v22 review: two repairs of one page are one inspection)
    for e in (load(domain).get("tracking") or {}).values():
        if isinstance(e, dict) and e.get("inspect_queued") and e.get("url"):
            out.setdefault(norm_url(e["url"]), e["url"])
    return list(out.values())
