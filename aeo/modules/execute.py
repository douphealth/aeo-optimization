"""The engine's own research, preparation and validation (engine v17, docs/engine-contracts.md C26.B-E).

`python -m aeo execute` (morning, before the fixer and the standup) runs, for each site, the handlers that
execution.classify gives the site's open rows (AUTO_RESEARCH, AUTO_PREPARE, AUTO_VALIDATE) when the row has no result
younger than execution.RESULT_TTL_DAYS, and records each result in data/execution/<domain>.json. Every handler is
read-only on the site and on every third party: GET requests, capped per run (MAX_FETCH), a page walled for the
runner (bot challenge, 401/403/429, no answer) is never judged (C25.7: WordPress's own copy decides where it can be
read). Findings and patches go to data/research/<domain>/ and data/prepared/<domain>/. Only AUTO_VALIDATE closes a row,
and only on evidence a re-fetch shows.

  research.sitemap_drops   each URL that left the sitemap (data/crawl/<domain>-drops.json, written by the crawler):
                           live status, redirect, robots, canonical, and the WordPress status (REST read where
                           WP_AUTH exists), a cause, ranked by demand (Google 16 months, Bing, GA4 90 days)
  research.noindex         the triage lift_noindex posts: noindex confirmed or not (live page, X-Robots-Tag, Yoast's
                           REST field), who set it where knowable (engine prune record or not), per-URL lift proposals
                           (data/prepared/<domain>/noindex-lift.json): one decision per URL, never bulk, no change
  prepare.og_image         the post's featured image (public REST) as the og:image to set
  prepare.one_h1           the H1s after the first as an H1->H2 diff, and whether they are in the post content
  prepare.article_schema   Article/BlogPosting JSON-LD from the page's own fields (generate.article_jsonld)
  prepare.seo_title        a title from the page's own words that passes seo_auto's grounding checks, offered as a
                           `seo_meta` decision for the owner
  prepare.cannibalization  an intent check of the competing pages and a proposed redirect map (proposal only)
  prepare.entity_facts     Organization JSON-LD and the About page's own sentences, "found on the site", for the owner
  validate.refetch         HTTP 200 restored, GPTBot served the full page, robots noindex removed: closes on evidence
  helper.inspect           where the AEO helper does not answer: the read-only inspection, weekly, recorded in
                           data/helper/<domain>-status.json (never the probe, never an install)
"""
from __future__ import annotations

import csv
import json
import re
import sys
import time
from collections import Counter
from datetime import date, timedelta
from urllib.parse import urlsplit

from .. import execution, store
from ..config import Site, exact_key, norm_url
from ..http import BROWSER, fetch, fetch_as, is_challenge

MAX_FETCH = 40            # live fetches per handler per site per run
MAX_PAGES_PER_ROW = 20    # pages prepared per row per run
HELPER_INSPECT_DAYS = 7   # the read-only helper inspection runs at most weekly per site
WALL = "not judged from this runner (bot wall or no answer)"
DROPS_KEEP_DAYS = 30
SITE_BUDGET_S = 300      # wall seconds of handlers per site per run; the rest is deferred to the next run
REUSE_DAYS = 28          # v26 (C37.B): a live look a handler took answers again this long while its inputs are unchanged


# ---------------- shared reads ----------------

def _csv(path) -> list[dict]:
    if not path.exists():
        return []
    try:
        with path.open(encoding="utf-8", errors="replace", newline="") as f:
            return list(csv.DictReader(f))
    except OSError:
        return []


def _n(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def demand(site: Site) -> dict[str, dict]:
    """norm_url -> {gsc_clicks, gsc_impressions (16 months), bing_clicks (Bing's buckets, ~6 months), ga4_sessions
    (90 days)} from data/search/<domain>/. A missing file is reported as missing (`sources`), never as 0."""
    f = store.data("search", site.domain)
    out: dict[str, dict] = {}

    def row(u: str) -> dict:
        return out.setdefault(norm_url(u), {"gsc_clicks": 0.0, "gsc_impressions": 0.0, "bing_clicks": 0.0, "ga4_sessions": 0.0})
    for r in _csv(f / "gsc_page_weekly_16m.csv"):
        d = row(r.get("page") or "")
        d["gsc_clicks"] += _n(r.get("clicks"))
        d["gsc_impressions"] += _n(r.get("impressions"))
    for r in _csv(f / "bing_pages_all.csv"):
        row(r.get("page") or "")["bing_clicks"] += _n(r.get("clicks"))
    for r in _csv(f / "ga4_pages_90d.csv"):
        p = str(r.get("page") or "")
        if p.startswith("/"):
            row(site.abs(p))["ga4_sessions"] += _n(r.get("sessions"))
    return out


def demand_sources(site: Site) -> dict[str, bool]:
    f = store.data("search", site.domain)
    return {"gsc_16m": (f / "gsc_page_weekly_16m.csv").exists(), "bing": (f / "bing_pages_all.csv").exists(),
            "ga4_90d": (f / "ga4_pages_90d.csv").exists()}


def _score(d: dict | None) -> float:
    d = d or {}
    return d.get("gsc_clicks", 0) * 10 + d.get("bing_clicks", 0) * 10 + d.get("ga4_sessions", 0) + d.get("gsc_impressions", 0) * 0.1


def _dem_text(d: dict | None) -> str:
    d = d or {}
    return (f"Google {d.get('gsc_clicks', 0):.0f} clicks/{d.get('gsc_impressions', 0):.0f} impr. (16 mo), "
            f"Bing {d.get('bing_clicks', 0):.0f} clicks, GA4 {d.get('ga4_sessions', 0):.0f} sessions (90 d)")


def _path(url: str) -> str:
    return urlsplit(url).path or "/"


def walled(f) -> bool:
    return (not f.status or f.status in (401, 403, 429)
            or is_challenge(f.status, f.headers or {}, f.text or ""))


def facts(url: str, ua: str = "") -> tuple[dict | None, object]:
    """(crawler.quick_facts of the live page, the fetch) or (None, fetch) when the page is walled for the runner."""
    from .crawler import quick_facts
    f = fetch_as(url, ua, timeout=20, tries=2) if ua else fetch(url, BROWSER, timeout=20, tries=2)
    if walled(f):
        return None, f
    return quick_facts(f), f


def page_facts(url: str):
    """(page.parse of the live page, its html) or (None, "") when walled or not HTML."""
    from ..page import parse
    f = fetch(url, BROWSER, timeout=20, tries=2)
    if walled(f) or f.status != 200 or not f.is_html:
        return None, ""
    return parse(url, f.text, f.status, f.headers), f.text


def _seen(item: dict | None, stamp: str = "") -> str:
    """The day a stored look was taken: its own `checked` (or `day`), else the report's `updated` (`stamp`)."""
    item = item or {}
    return str(item.get("checked") or item.get("day") or stamp or "")[:10]


def reusable(item: dict | None, day: date, stamp: str = "") -> bool:
    """v26 (C37.B): a stored live look still answers: taken within REUSE_DAYS of `day`, not a wall (a walled look
    judged nothing, C25.7, so it is asked again) and not a failed read (`failed`: a REST read that did not answer). The
    caller checks that the look's inputs are unchanged."""
    seen = _seen(item, stamp)
    return bool(seen) and seen >= str(day - timedelta(days=REUSE_DAYS)) and not (item or {}).get("walled") \
        and not (item or {}).get("failed") and (item or {}).get("why") != WALL


def _wp(site: Site):
    from ..wp import WordPress, auth_for
    return WordPress(site.domain) if site.wordpress and auth_for(site.domain) else None


def _public_post(site: Site, url: str, fields: str, failed: list | None = None) -> dict | None:
    """The published post or page at `url` from the site's public REST API (no login), by slug; None when absent or
    not readable. A listing that did not answer 200 with JSON is appended to `failed` (v26: such a look is not
    reused)."""
    slug = _path(url).rstrip("/").rsplit("/", 1)[-1]
    if not slug or not site.wordpress:
        return None
    for kind in ("posts", "pages"):
        f = fetch(f"https://{site.domain}/wp-json/wp/v2/{kind}?slug={slug}&_fields={fields},link", BROWSER, timeout=20, tries=2)
        if f.status != 200:
            if failed is not None:
                failed.append(f"{kind} {f.status or 'no answer'}")
            continue
        try:
            items = json.loads(f.text or "[]")
        except ValueError:
            if failed is not None:
                failed.append(f"{kind} not JSON")
            continue
        for it in items if isinstance(items, list) else []:
            if isinstance(it, dict) and norm_url(str(it.get("link") or "")) == norm_url(url):
                return {**it, "_kind": kind}
    return None


def _write(domain: str, folder: str, name: str, doc) -> str:
    p = store.data(folder, domain, name)
    store.write_json(p, doc)
    return f"data/{folder}/{domain}/{name}"


# ---------------- research.sitemap_drops ----------------

def drops_path(domain: str):
    return store.data("crawl", f"{domain}-drops.json")


def record_drops(domain: str, day, urls: list[str]) -> None:
    """The crawler's list of URLs that left the sitemap today (it stores only a few examples on the row)."""
    doc = store.read_json(drops_path(domain), {}) or {}
    days = doc.get("days") if isinstance(doc.get("days"), dict) else {}
    days[str(day)] = sorted(set(days.get(str(day)) or []) | set(urls))
    keep = str(date.fromisoformat(str(day)[:10]) - timedelta(days=DROPS_KEEP_DAYS))
    store.write_json(drops_path(domain), {"days": {d: v for d, v in sorted(days.items()) if d >= keep}})


def dropped_urls(site: Site, rows: list[dict]) -> list[str]:
    """URLs out of the sitemap now that a crawl saw leave it (data/crawl/<domain>-drops.json, last 30 days) plus the
    rows' stored examples."""
    state = store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}
    now = {norm_url("https://" + u) for u in state.get("sitemap_urls") or []}
    doc = store.read_json(drops_path(site.domain), {}) or {}
    urls = [("https://" + u if "://" not in u else u) for v in (doc.get("days") or {}).values() for u in v or []]
    urls += [str(ex.get("url")) for r in rows for ex in r.get("examples") or [] if isinstance(ex, dict) and ex.get("url")]
    return [u for u in dict.fromkeys(urls) if norm_url(u) not in now]


def drop_cause(url: str, live: dict | None, wp_state: dict | None, desired: str) -> str:
    if desired:
        return f"on purpose: {desired}"
    st = str((wp_state or {}).get("status") or "")
    if st and st != "publish":
        return f"unpublished in WordPress ({st})"
    if live is None:
        return ("published in WordPress; " if st == "publish" else "") + WALL
    s = live.get("status")
    if s in (404, 410):
        return f"HTTP {s}"
    if s and s != 200:
        return f"HTTP {s}"
    if live.get("final_url") and norm_url(live["final_url"]) != norm_url(url):
        return f"redirects to {_path(live['final_url'])}"
    if "noindex" in str(live.get("robots") or ""):
        return "noindex"
    canon = str(live.get("canonical") or "")
    if canon and norm_url(canon) != norm_url(url):
        return f"canonical points to {_path(canon)}"
    return "200 and indexable: left out by the sitemap plugin's settings, or unknown"


def research_sitemap_drops(ctx, site: Site, rows: list[dict]) -> list[tuple]:
    from .crawler import drop_desired, engine_dropped
    urls = dropped_urls(site, rows)
    if not urls:
        return [(r["id"], "done", "no URL is out of the sitemap any more", "", False) for r in rows]
    dem = demand(site)
    urls.sort(key=lambda u: (-_score(dem.get(norm_url(u))), u))
    done = engine_dropped(site.domain)
    prev = store.read_json(store.data("research", site.domain, "sitemap-drops.json"), {}) or {}
    # keyed by the exact address: a ?lang= copy is never answered by its base page's look (C36.C)
    old = {exact_key(x["url"]): x for x in prev.get("urls") or [] if isinstance(x, dict) and x.get("url")}
    wp = _wp(site)
    checked = []
    fetched = reused = 0
    for u in urls:
        desired = drop_desired(u, done)
        rec = old.get(exact_key(u))
        if not desired and rec is not None and "http" in rec and reusable(rec, ctx.day):
            reused += 1                     # v26 (C37.B): looked at within REUSE_DAYS; its own `day` stays
            rec = dict(rec)
        elif not desired and fetched < MAX_FETCH:
            fetched += 1
            live, _ = facts(u)
            st = None
            if wp is not None:
                try:
                    st = wp.state_by_url(u)
                except Exception as exc:     # a REST read that failed is not a status
                    st = {"status": "", "error": type(exc).__name__}
            rec = {"url": u, "day": str(ctx.day), "http": (live or {}).get("status"),
                   "final_url": (live or {}).get("final_url") or "", "robots": (live or {}).get("robots") or "",
                   "canonical": (live or {}).get("canonical") or "", "walled": live is None,
                   "failed": bool((st or {}).get("error")),
                   "wp_status": (st or {}).get("status") or ("not found by slug" if wp is not None and st is None else ""),
                   "cause": drop_cause(u, live, st, "")}
        elif desired:
            rec = {"url": u, "day": str(ctx.day), "cause": drop_cause(u, None, None, desired)}
        elif rec is None:
            rec = {"url": u, "cause": f"not checked yet (cap of {MAX_FETCH} fetches a run)"}
        rec["demand"] = dem.get(norm_url(u)) or {}
        checked.append(rec)
    causes = Counter(re.sub(r" to /.*| points to /.*", "", c["cause"]) for c in checked)
    top = [c for c in checked if _score(c.get("demand")) > 0][:3]
    summary = (f"{len(urls)} URL(s) out of the sitemap, {fetched} fetched this run"
               + (f", {reused} answered by a look of the last {REUSE_DAYS} days" if reused else "") + "; causes: "
               + "; ".join(f"{n} {k}" for k, n in causes.most_common(6))
               + (f". Most demand: " + "; ".join(f"{_path(c['url'])} ({_dem_text(c['demand'])})" for c in top) if top else ""))
    rel = _write(site.domain, "research", "sitemap-drops.json",
                 {"updated": str(ctx.day), "urls": checked, "causes": dict(causes), "demand_sources": demand_sources(site),
                  "note": "read-only: live fetch and WordPress REST status; nothing was changed. Only engine records, "
                          "trust and utility pages count as on purpose (C24.F); a noindex, 404 or redirect stays the "
                          "owner's to confirm."})
    return [(r["id"], "done", summary, rel, False) for r in rows]


# ---------------- research.noindex ----------------

def lift_urls(domain: str) -> list[dict]:
    t = store.read_json(store.data("triage", f"{domain}.json"), {}) or {}
    g = ((t.get("noindex_review") or {}).get("groups") or {}) if isinstance(t, dict) else {}
    return [u for u in (g.get("lift_noindex") or {}).get("urls") or [] if isinstance(u, dict) and u.get("url")]


def helper_status(domain: str) -> dict:
    doc = store.read_json(store.data("helper", f"{domain}-status.json"), {}) or {}
    return doc if isinstance(doc, dict) else {}


def research_noindex(ctx, site: Site, rows: list[dict]) -> list[tuple]:
    items = lift_urls(site.domain)
    if not items:
        return [(r["id"], "skipped", "triage lists no post to lift on this site", "", False) for r in rows]
    dem = demand(site)
    pruned = {norm_url(r["url"]): r for r in store.read_json(store.data("prune", f"{site.domain}.json"), []) or []
              if isinstance(r, dict) and r.get("url") and r.get("result") in ("noindexed", "already", "saving")}
    hs = helper_status(site.domain)
    no_snippets = (hs.get("probe") or {}).get("result") == "no_snippets_run"
    wp = _wp(site)
    robots_field: list[bool] = []

    def wp_has_robots() -> bool:     # asked once, and only when a page is looked at again (v26)
        if not robots_field:
            try:
                robots_field.append(wp is not None and "robots" in wp.helper_features())
            except Exception:
                robots_field.append(False)
        return robots_field[0]
    prev = store.read_json(store.data("prepared", site.domain, "noindex-lift.json"), {}) or {}
    stamp = str(prev.get("updated") or "") if isinstance(prev, dict) else ""
    before = {exact_key(str(x["url"])): x for x in (prev.get("proposals") or [] if isinstance(prev, dict) else [])
              if isinstance(x, dict) and x.get("url")}
    out = []
    reused = 0
    for it in items[:MAX_FETCH]:
        u = str(it["url"])
        was = before.get(exact_key(u))
        # v26 (C37.B): a page looked at within REUSE_DAYS whose inputs are unchanged (triage's flag, the engine's own
        # prune record, the helper's robots field) is not fetched again; a walled look (noindex_served None) is. A look
        # that could not read the SEO plugin's field is taken again once the helper exposes it (one features read a run)
        if (was is not None and was.get("noindex_served") is not None and reusable(was, ctx.day, stamp)
                and was.get("triage_noindex") == it.get("noindex")
                and str(was.get("set_by") or "").startswith("the engine") == (norm_url(u) in pruned)
                and not (was.get("seo_plugin_field") == "not readable" and not was.get("robots_field")
                         and wp is not None and wp_has_robots())):
            reused += 1
            out.append({**was, "checked": _seen(was, stamp), "inlinks": it.get("inlinks"),
                        "demand": dem.get(norm_url(u)) or {}})
            continue
        live, _ = facts(u)
        pub = _public_post(site, u, "id,status,yoast_head_json")
        yo = ((pub or {}).get("yoast_head_json") or {}).get("robots") if isinstance((pub or {}).get("yoast_head_json"), dict) else None
        plugin = (str(yo.get("index") or "").lower() if isinstance(yo, dict) else "")
        plugin = plugin if plugin in ("index", "noindex") else ""
        plugin_name = "Yoast" if plugin else ""
        if not plugin and wp is not None and isinstance(pub, dict) and pub.get("id") and wp_has_robots():
            try:
                from . import prune
                plug, _ = prune._robots_helper(wp)
                state = prune._read_state(wp, str(pub.get("_kind") or "posts"), int(pub["id"])) or {}
                key = prune.ROBOTS_KEYS.get(plug)
                meta = state.get("meta")
                # An absent, malformed or unsupported field is unknown, not "index".
                # The read-only probe must use the same actual REST contract as the
                # approved repair, rather than a removed get_robots() interface.
                raw = meta.get(key) if isinstance(meta, dict) and key else None
                if plug == "yoast" and isinstance(raw, (str, int)) and not isinstance(raw, bool) and str(raw) in ("", "0", "1", "2"):
                    plugin = "noindex" if str(raw) == "1" else "index"
                    plugin_name = plug
                elif plug == "rankmath" and isinstance(raw, list) and all(isinstance(d, str) for d in raw):
                    directives = set(raw)
                    if directives <= prune.RANKMATH_KNOWN and not {"index", "noindex"} <= directives:
                        plugin = "noindex" if "noindex" in directives else "index"
                        plugin_name = plug
            except Exception:
                pass
        served = None if live is None else ("noindex" in str(live.get("robots") or ""))
        if norm_url(u) in pruned:
            who = f"the engine (prune, {pruned[norm_url(u)].get('date') or pruned[norm_url(u)].get('day') or 'date not recorded'})"
        elif plugin == "noindex":
            who = f"the SEO plugin's field ({plugin_name or 'Yoast'}); not the engine (no prune record)"
        elif served and plugin == "index":
            who = "not the engine (no prune record) and not the SEO plugin's field: a theme, plugin or snippet setting"
        elif served:
            who = "not the engine (no prune record); SEO plugin field unreadable, origin unknown"
        else:
            who = "not the engine (no prune record)"
        if served is None:
            proposal = f"{WALL}: no proposal until the page can be read"
        elif served:
            proposal = f"lift noindex on {_path(u)} and list it in the sitemap"
        else:
            proposal = f"no noindex is served on {_path(u)}: list it in the sitemap only"
        out.append({"url": u, "noindex_served": served, "seo_plugin_field": plugin or "not readable", "set_by": who,
                    "triage_noindex": it.get("noindex"), "inlinks": it.get("inlinks"), "demand": dem.get(norm_url(u)) or {},
                    "proposal": proposal, "decision": "one per URL (never bulk); the engine changes nothing",
                    "checked": str(ctx.day), "robots_field": bool(robots_field and robots_field[0])})
    out.sort(key=lambda x: -_score(x["demand"]))
    confirmed = sum(1 for x in out if x["noindex_served"])
    note = ("Code Snippets runs no snippets on this site (data/helper): a noindex set by a site snippet is not served"
            if no_snippets else "")
    rel = _write(site.domain, "prepared", "noindex-lift.json",
                 {"updated": str(ctx.day), "proposals": out, "note": note, "demand_sources": demand_sources(site)})
    summary = (f"{len(out)} post(s) checked: noindex served on {confirmed}, not on "
               f"{sum(1 for x in out if x['noindex_served'] is False)}, {sum(1 for x in out if x['noindex_served'] is None)} "
               f"not judged; {len(out)} per-URL proposals"
               + (f"; {reused} answered by a look of the last {REUSE_DAYS} days" if reused else "")
               + (f"; {note}" if note else ""))
    return [(r["id"], "done", summary, rel, False) for r in rows]


# ---------------- prepare.* ----------------

def _row_urls(site: Site, r: dict) -> list[str]:
    from ..priority import row_urls
    return row_urls(r, site)[0][:MAX_PAGES_PER_ROW]


def _all_row_urls(site: Site, r: dict) -> list[str]:
    """The row's pages, one spelling each (norm_url, the first kept): coverage is counted per page (v19 review)."""
    from ..priority import row_urls
    seen: dict[str, str] = {}
    for u in row_urls(r, site)[0]:
        seen.setdefault(norm_url(u), u)
    return list(seen.values())


def _batch(ctx, site: Site, r: dict, name: str, key: str) -> tuple[list[str], list[dict], int]:
    """v19 (C28.D): (the URLs to prepare this run, the items of the row's earlier report kept as they are, how many
    URLs the row lists). A row longer than MAX_PAGES_PER_ROW is prepared over several runs: the URLs its report does
    not cover yet come first; once every URL is covered, the oldest-checked items are checked again, v26 (C37.B) only
    those no longer `reusable` (older than REUSE_DAYS, or walled). A URL the row no longer lists leaves the report."""
    urls = _all_row_urls(site, r)
    doc = store.read_json(store.data("prepared", site.domain, name), {}) or {}
    items = doc.get(key) if isinstance(doc, dict) and isinstance(doc.get(key), list) else []
    stamp = str(doc.get("updated") or "") if isinstance(doc, dict) else ""
    # an item keeps the day it was looked at (legacy items: the report's own day), so a rewrite never refreshes it
    have = {exact_key(str(i["url"])): {**i, "checked": _seen(i, stamp)} for i in items if isinstance(i, dict) and i.get("url")}
    want = {exact_key(u) for u in urls}
    have = {k: i for k, i in have.items() if k in want}
    new = [u for u in urls if exact_key(u) not in have]
    if new:
        todo = new[:MAX_PAGES_PER_ROW]
    else:
        due = [k for k in have if not reusable(have[k], ctx.day)]
        oldest = sorted(due, key=lambda k: (str(have[k].get("checked") or ""), urls.index(next(u for u in urls if exact_key(u) == k))))
        todo = [str(have[k]["url"]) for k in oldest[:MAX_PAGES_PER_ROW]]
    redo = {exact_key(u) for u in todo}
    kept = [i for k, i in have.items() if k not in redo]
    return todo, kept, len(urls)


def _merged(ctx, kept: list[dict], fresh: list[dict], urls_total: int) -> tuple[list[dict], dict, str]:
    """(the report's items, the result's coverage, a note for the summary when URLs wait for the next run)."""
    for i in fresh:
        i["checked"] = str(ctx.day)
    items = kept + fresh
    cov = {"covered": len(items), "of": urls_total}
    rest = urls_total - len(items)
    return items, cov, (f"; {len(items)} of {urls_total} page(s) covered so far, {rest} next run" if rest > 0 else "")


def prepare_og_image(ctx, site: Site, rows: list[dict]) -> list[tuple]:
    out = []
    for r in rows:
        patches = []
        name = f"og-image-{r['id']}.json"
        todo, kept, total = _batch(ctx, site, r, name, "patches")
        for u in todo:
            pf, _ = page_facts(u)
            fails: list = []
            pub = _public_post(site, u, "id,featured_media", failed=fails)
            media = int((pub or {}).get("featured_media") or 0)
            img = ""
            if media:
                f = fetch(f"https://{site.domain}/wp-json/wp/v2/media/{media}?_fields=source_url", BROWSER, timeout=20, tries=2)
                try:
                    img = str((json.loads(f.text or "{}") or {}).get("source_url") or "") if f.status == 200 else ""
                except ValueError:
                    img = ""
                if f.status != 200:
                    fails.append(f"media {f.status or 'no answer'}")
            # v26 (C37.B): a page that could not be read (walled, not 200, not HTML) or a REST read that failed is
            # marked, so the look is taken again next run instead of standing for REUSE_DAYS
            patches.append({"url": u, "current_og_image": (pf.og_image if pf else None), "proposed_og_image": img or None,
                            "why": ("the post's featured image (REST read)" if img else
                                    "no featured image readable: the owner picks one" if pub else
                                    "post not found in the public REST API"),
                            **({"walled": True} if pf is None else {}),
                            **({"failed": "; ".join(fails)} if fails and not img else {})})
        patches, cov, more = _merged(ctx, kept, patches, total)
        n = sum(1 for p in patches if p.get("proposed_og_image"))
        rel = _write(site.domain, "prepared", name, {"updated": str(ctx.day), "row": r["id"], "patches": patches})
        out.append((r["id"], "done" if n else "partial", f"og:image proposed for {n} of {len(patches)} page(s) from the "
                    f"featured image; set it in the SEO plugin's social image field{more}", rel, False, {**cov, "prepared_items": n}))
    return out


def prepare_one_h1(ctx, site: Site, rows: list[dict]) -> list[tuple]:
    out = []
    for r in rows:
        patches = []
        name = f"one-h1-{r['id']}.json"
        todo, kept, total = _batch(ctx, site, r, name, "patches")
        for u in todo:
            pf, html = page_facts(u)
            if pf is None:
                patches.append({"url": u, "h1s": None, "why": WALL})
                continue
            h1s = [t for lvl, t in pf.headings if lvl == 1]
            body = _public_post(site, u, "id,content")
            content = str(((body or {}).get("content") or {}).get("rendered") or "") if isinstance((body or {}).get("content"), dict) else ""
            diff = [{"h1": t, "in_post_content": bool(content) and re.search(r"<h1[^>]*>\s*" + re.escape(t[:40]), content, re.I) is not None,
                     "diff": f"- <h1>{t}</h1>\n+ <h2>{t}</h2>"} for t in h1s[1:]]
            patches.append({"url": u, "h1s": len(h1s), "keep": h1s[0] if h1s else "", "demote": diff,
                            "why": "one H1 already" if len(h1s) <= 1 else
                                   "H1s in the post content: edit them to H2; others come from the theme or a plugin"})
        patches, cov, more = _merged(ctx, kept, patches, total)
        n = sum(1 for p in patches if p.get("demote"))
        rel = _write(site.domain, "prepared", name, {"updated": str(ctx.day), "row": r["id"], "patches": patches})
        out.append((r["id"], "done", f"H1->H2 diff for {n} of {len(patches)} page(s){more}", rel, False, cov))
    return out


def prepare_article_schema(ctx, site: Site, rows: list[dict]) -> list[tuple]:
    from .generate import article_jsonld
    out = []
    for r in rows:
        patches = []
        name = f"article-schema-{r['id']}.json"
        todo, kept, total = _batch(ctx, site, r, name, "patches")
        for u in todo:
            pf, _ = page_facts(u)
            if pf is None:
                patches.append({"url": u, "jsonld": None, "why": WALL})
                continue
            patches.append({"url": u, "jsonld": article_jsonld(u, pf, site),
                            "why": "built only from the page's own title, H1, dates, author and image"})
        patches, cov, more = _merged(ctx, kept, patches, total)
        n = sum(1 for p in patches if p.get("jsonld"))
        rel = _write(site.domain, "prepared", name, {"updated": str(ctx.day), "row": r["id"], "patches": patches})
        out.append((r["id"], "done" if n else "partial", f"Article JSON-LD prepared for {n} of {len(patches)} page(s){more}",
                    rel, False, {**cov, "prepared_items": n}))
    return out


def title_proposal(site: Site, cur: str, h1: str, heads: list[str], page: str) -> tuple[str, str]:
    """(title, how) from the page's own words that passes seo_auto.grounding_problem, or ("", why not). Tries
    seo_auto.compose_title's "truncated" rule (the brand suffix dropped), then the current title's leading parts."""
    from . import seo_auto
    suffix = seo_auto.brand_suffix([cur], site)
    own = seo_auto.trailing_brand(cur, site)
    cands = []
    t, how = seo_auto.compose_title(cur, h1, [h1, *heads, page], "", suffix, ["truncated"], own=own)
    if t:
        cands.append((t, how))
    core = cur[: -len(own)].rstrip() if own and cur.endswith(own) else cur
    segs = seo_auto._segments(core)
    for k in range(len(segs) - 1, 0, -1):
        s = segs[k - 1] if k - 1 < len(segs) else ""
        if s and seo_auto.TITLE_MIN <= len(s) <= seo_auto.TITLE_MAX:
            cands.append((s, "the current title's leading part"))
    for t, how in cands:
        problem = seo_auto.grounding_problem(t, page, context=f"{cur}\n{h1}", old=cur, field="title", heads=heads,
                                             brands=site.brand_names)
        if not problem:
            return t, how
    return "", "no title from the page's own words fits 60 characters and passes the grounding checks"


def prepare_seo_title(ctx, site: Site, rows: list[dict]) -> list[tuple]:
    from .refresh import page_text
    from .tier_a import is_product, is_ymyl
    out = []
    for r in rows:
        props = []
        name = f"seo-title-{r['id']}.json"
        todo, kept, total = _batch(ctx, site, r, name, "proposals")
        for u in todo:
            pf, html = page_facts(u)
            if pf is None:
                props.append({"url": u, "title": None, "why": WALL})
                continue
            heads = [t for lvl, t in pf.headings if lvl <= 3]
            h1 = next((t for lvl, t in pf.headings if lvl == 1), "")
            text = page_text(html.split("<body", 1)[-1])
            t, how = title_proposal(site, pf.title, h1, heads, text)
            guarded = is_ymyl(title=pf.title, h1=h1, url=u)[0] or is_product(title=pf.title, h1=h1, url=u)[0]
            item = {"url": u, "current": pf.title, "title": t or None, "how": how, "ymyl_or_product": guarded}
            if t:
                safe_t = t.replace('"', '\\"')
                item["decision"] = {"kind": "seo_meta", "target": u, "decision": "set", "note": json.dumps({"title": t})}
                item["command"] = f'python -m aeo decide seo_meta {u} "title={safe_t}"'
            props.append(item)
        props, cov, more = _merged(ctx, kept, props, total)
        n = sum(1 for p in props if p.get("title"))
        rel = _write(site.domain, "prepared", name, {"updated": str(ctx.day), "row": r["id"], "proposals": props})
        out.append((r["id"], "done" if n else "partial", f"{n} of {len(props)} title(s) proposed from the page's own words "
                    f"(seo_auto's grounding checks), each a one-click seo_meta decision{more}", rel, False,
                    {**cov, "prepared_items": n}))
    return out


CANNIBAL_PATHS = re.compile(r"(/[^\s,]*/?) (\d+)%")


def _terms(*texts: str) -> set[str]:
    stop = {"the", "a", "an", "and", "or", "to", "of", "for", "in", "on", "how", "what", "with", "your", "is", "are", "best"}
    return {w for t in texts for w in re.findall(r"[a-z0-9]+", str(t).lower()) if len(w) > 2 and w not in stop}


def prepare_cannibalization(ctx, site: Site, rows: list[dict]) -> list[tuple]:
    dem = demand(site)
    out = []
    for r in rows:
        paths = [(p, int(s)) for p, s in CANNIBAL_PATHS.findall(str(r.get("evidence") or ""))]
        urls = list(dict.fromkeys(site.abs(p) for p, _ in paths)) or _row_urls(site, r)
        prev = store.read_json(store.data("prepared", site.domain, f"cannibalization-{r['id']}.json"), {}) or {}
        stamp = str(prev.get("updated") or "") if isinstance(prev, dict) else ""
        looked = {exact_key(str(p["url"])): p for p in (prev.get("pages") or [] if isinstance(prev, dict) else [])
                  if isinstance(p, dict) and p.get("url") and p.get("terms") is not None}
        pages = []
        for u in urls[:5]:
            was = looked.get(exact_key(u))
            if was is not None and reusable(was, ctx.day, stamp):     # v26 (C37.B): the page's own words, looked at lately
                pages.append({**was, "url": u, "checked": _seen(was, stamp), "demand": dem.get(norm_url(u)) or {}})
                continue
            pf, _ = page_facts(u)
            pages.append({"url": u, "title": pf.title if pf else None,
                          "h1": next((t for lvl, t in pf.headings if lvl == 1), "") if pf else None,
                          "terms": sorted(_terms(pf.title, *[t for lvl, t in pf.headings if lvl <= 2])) if pf else None,
                          "demand": dem.get(norm_url(u)) or {}, "checked": str(ctx.day)})
        readable = [p for p in pages if p["terms"] is not None]
        if len(readable) < 2:
            rel = _write(site.domain, "prepared", f"cannibalization-{r['id']}.json", {"updated": str(ctx.day), "row": r["id"], "pages": pages,
                                                                               "verdict": WALL})
            out.append((r["id"], "partial", f"fewer than 2 competing pages readable ({WALL})", rel, False))
            continue
        a, b = set(readable[0]["terms"]), set(readable[1]["terms"])
        overlap = len(a & b) / max(1, len(a | b))
        keeper = max(readable, key=lambda p: (_score(p["demand"]), norm_url(p["url"]) == norm_url(str(r.get("link") or ""))))
        same = overlap >= 0.5
        plan = ([{"from": p["url"], "to": keeper["url"], "type": 301} for p in readable if p is not keeper] if same else [])
        verdict = (f"same intent (title/heading overlap {overlap:.0%}): one page can serve the query; proposed 301s into "
                   f"{_path(keeper['url'])}, the page with the most demand" if same else
                   f"different intents (title/heading overlap {overlap:.0%}): no redirect; sharpen each page's angle")
        rel = _write(site.domain, "prepared", f"cannibalization-{r['id']}.json",
                     {"updated": str(ctx.day), "row": r["id"], "pages": pages, "overlap": round(overlap, 2), "verdict": verdict,
                      "redirect_map": plan, "note": "proposal only: the engine redirects nothing; a merge goes through "
                                                    "consolidate's gates or the owner"})
        out.append((r["id"], "done", verdict, rel, False))
    return out


ABOUT_PATHS = ("/about/", "/about-us/", "/about-me/", "/our-story/")


def prepare_entity_facts(ctx, site: Site, rows: list[dict]) -> list[tuple]:
    prev = store.read_json(store.data("prepared", site.domain, "entity-facts.json"), {}) or {}
    if (isinstance(prev, dict) and (prev.get("found_on_site") or prev.get("about_page"))
            and reusable({"checked": prev.get("checked") or prev.get("updated")}, ctx.day)):
        # v26 (C37.B): the facts the site published, read within REUSE_DAYS: the same report, nothing fetched
        return _entity_result(site, rows, prev, reused=True)
    pf, _ = page_facts(site.home)
    found: dict = {}
    if pf is not None:
        for b in pf.jsonld:
            if not isinstance(b, dict):
                continue
            types = b.get("@type") if isinstance(b.get("@type"), list) else [b.get("@type")]
            if "Organization" in types:
                for k in ("name", "description", "foundingDate", "logo", "url"):
                    if b.get(k) and k not in found:
                        found[k] = b[k] if not isinstance(b[k], dict) else (b[k].get("url") or b[k].get("@id"))
                if isinstance(b.get("founder"), dict) and b["founder"].get("name"):
                    found["founder"] = b["founder"]["name"]
                if b.get("sameAs"):
                    found["sameAs"] = b["sameAs"] if isinstance(b["sameAs"], list) else [b["sameAs"]]
    about = {}
    for p in ABOUT_PATHS:
        apf, _ = page_facts(site.abs(p))
        if apf is not None and apf.intro:
            about = {"url": site.abs(p), "intro": apf.intro[:600]}
            break
    block = {k: found[k] for k in ("description", "founder", "foundingDate", "sameAs") if k in found}
    missing = [k for k in ("description", "founder", "foundingDate", "sameAs") if k not in found]
    doc = {"updated": str(ctx.day), "checked": str(ctx.day), "found_on_site": found, "about_page": about,
           "proposed_entity": block, "missing": missing,
           "note": "found on the site, quoted as published: the owner confirms each fact before it goes into sites.yaml; "
                   "nothing is invented"}
    _write(site.domain, "prepared", "entity-facts.json", doc)
    return _entity_result(site, rows, doc)


def _entity_result(site: Site, rows: list[dict], doc: dict, reused: bool = False) -> list[tuple]:
    block, about = doc.get("proposed_entity") or {}, doc.get("about_page") or {}
    missing = doc.get("missing") or []
    rel = f"data/prepared/{site.domain}/entity-facts.json"
    seen = str(doc.get("checked") or doc.get("updated") or "")
    summary = (f"found on the site: {', '.join(sorted(block)) or 'no canonical fact'}"
               + (f"; About page {about['url']}" if about.get("url") else "; no About page readable")
               + (f"; still missing: {', '.join(missing)}" if missing else "")
               + (f" (read {seen}, within {REUSE_DAYS} days)" if reused and seen else ""))
    status = "done" if block or about else "partial"
    items = len(block) + bool(about)
    return [(r["id"], status, summary, rel, False, {"prepared_items": items}) for r in rows]


# ---------------- validate.refetch ----------------

ROBOT_FLAGS = ("noindex", "nofollow", "noarchive")


def _row_page_count(r: dict) -> int:
    """N in the row's "on N page(s)" (crawler and publish-to-index rows), else 0 (unknown)."""
    m = re.search(r"\bon (\d+) (?:new/updated )?page", str(r.get("action", "")))
    return int(m.group(1)) if m else 0


def validate_refetch(ctx, site: Site, rows: list[dict]) -> list[tuple]:
    """Re-fetch the row's pages, each with the user agent its example names; close the row only when the checked
    pages cover the row's page count and every one shows the claimed state for every flag the row names. Fewer
    checked pages than the row counts: done "checked k of N", row left open. A walled page is never judged
    (C25.7): a row with only walled pages is skipped, and the stall rule gives it to the owner."""
    out = []
    for r in rows:
        low = str(r.get("action", "")).lower()
        ua_of = {str(e.get("url")): str(e.get("ua") or "") for e in (r.get("examples") or [])
                 if isinstance(e, dict) and e.get("url")}
        urls = list(dict.fromkeys(_row_urls(site, r) + list(ua_of)))[:MAX_PAGES_PER_ROW]
        flags = [x for x in ROBOT_FLAGS if x in low]
        good, bad, unknown = [], [], []
        for u in urls:
            ua = ua_of.get(u, "")
            if "gptbot" in low:
                g, _ = facts(u, "GPTBot")
                b, _ = facts(u, "Googlebot")
                if g is None or b is None:
                    unknown.append(u)
                elif g.get("status") == 200 and not g.get("shell") and g.get("text", 0) >= 0.8 * max(1, b.get("text", 0)):
                    good.append(u)
                else:
                    bad.append(f"{_path(u)} (GPTBot {g.get('status')}, {g.get('text', 0)} of {b.get('text', 0)} text chars)")
            else:
                live, _ = facts(u, ua)
                if live is None:
                    unknown.append(u)
                elif flags:
                    served = [x for x in flags if x in str(live.get("robots") or "")]
                    (bad.append(f"{_path(u)} still {'/'.join(served)}" + (f" ({ua})" if ua else "")) if served
                     else good.append(u))
                elif live.get("status") == 200:
                    good.append(u)
                else:
                    bad.append(f"{_path(u)} HTTP {live.get('status')}")
        need = max(_row_page_count(r), len(urls))
        rec = {"updated": str(ctx.day), "row": r["id"], "pages_in_row": need, "good": good, "bad": bad,
               "not_judged": unknown}
        rel = _write(site.domain, "research", f"validate-{r['id']}.json", rec)
        if urls and len(good) == len(urls) and len(good) >= need:
            ev = f"re-fetched {ctx.day}: all {len(good)} page(s) show the claimed state (validate.refetch)"
            closed = bool(store.close_action(r["id"], ctx.day, ev))
            out.append((r["id"], "done", ev, rel, closed))
        elif bad:
            out.append((r["id"], "done", f"re-fetched {ctx.day}: still wrong on {len(bad)}: " + "; ".join(bad[:4]), rel, False))
        elif good:
            out.append((r["id"], "done", f"re-fetched {ctx.day}: checked {len(good)} of {need} page(s), all fine; "
                        "the rest are not listed, so the row stays open" + (f"; {len(unknown)} {WALL}" if unknown else ""),
                        rel, False))
        else:
            out.append((r["id"], "skipped", f"re-fetched {ctx.day}: {len(unknown)} page(s) {WALL}", rel, False))
    return out


# ---------------- helper.inspect ----------------

def _install_helper():
    from pathlib import Path
    infra = Path(__file__).resolve().parents[2] / "infra"
    if str(infra) not in sys.path:
        sys.path.insert(0, str(infra))
    import install_helper   # noqa: E402
    return install_helper


def helper_inspect(ctx, site: Site, rows: list[dict]) -> list[tuple]:
    """Weekly, read-only: where the helper does not answer, run `aeo helper inspect` for the site and record it
    (data/helper/<domain>-status.json; names and counts only). Never the probe, never an install."""
    hs = helper_status(site.domain)
    fresh = str(hs.get("updated") or "") >= str(ctx.day - timedelta(days=HELPER_INSPECT_DAYS))
    rel = f"data/helper/{site.domain}-status.json"
    if not fresh:
        from ..wp import auth_for
        auth = auth_for(site.domain)
        if site.wordpress and auth:
            ih = _install_helper()
            s = ih.session_for(auth)
            status, data = ih.ping(s, site.domain)
            if ih.complete(data):
                ih.record_status(site.domain, {"helper_answers": True, "ping": status}, str(ctx.day))
            else:
                ih.inspect_site(site.domain, s, say=lambda *_: None, record=True, day=str(ctx.day))
            hs = helper_status(site.domain)
    summary = str(hs.get("root_cause") or hs.get("summary") or "no helper status recorded")
    st = "done" if hs else "skipped"
    return [(r["id"], st, summary, rel if hs else "", False) for r in rows]


# ---------------- the step ----------------

def plan_rows(site: Site, day: date) -> dict[str, list[dict]]:
    """handler name -> the site's open rows whose research / prepare / validate handler (the row's `handler`, kept
    after its result made the row the owner's) has no result younger than execution.RESULT_TTL_DAYS, or whose result
    prepared nothing (execution.empty_prepare, v22 C32.F) on an earlier day."""
    docs = execution.results(site.domain)
    reg = execution.registry()
    want: dict[str, list[dict]] = {}
    for r in store.open_actions(site.domain):
        handler = str(r.get("handler") or "")
        if not r.get("execution"):       # not classified yet (before the first standup of v17): routing's executor
            handler = execution.target(r, str(r.get("executor") or "owner"), str(r.get("route") or ""))[1]
        h = reg.get(handler)
        if h is None or h.mode == "execute":
            continue
        rec = execution.result_for(site.domain, r.get("id"), handler, day, docs)
        if not rec or _uncovered(site, r, rec, day) or execution.retry_empty(rec, r, day):
            want.setdefault(handler, []).append(r)
    return want


def _uncovered(site: Site, r: dict, rec: dict, day: date) -> bool:
    """v19 (C28.D): a fresh prepare result that does not cover the row yet (more URLs than one run prepares) or was
    made for another URL list (the row grew or shrank since) runs again on the next day, not a week later."""
    if not isinstance(rec.get("of"), int) or str(rec.get("day") or "") >= str(day):
        return False
    total = len(_all_row_urls(site, r))
    return int(rec.get("covered") or 0) < rec["of"] or total != rec["of"]


def run(ctx, site: Site) -> dict:
    reg = execution.registry()
    want = plan_rows(site, ctx.day)
    out = {"handlers": {}, "closed": 0, "failed": 0}
    start = time.monotonic()
    from .. import priority
    # The existing portfolio priority contract, not alphabetic handler names, drives the budget.
    ordered = sorted(want.items(), key=lambda item: (min(priority.sort_key(r) for r in item[1]), item[0]))
    for name, rows in ordered:
        rows = sorted(rows, key=priority.sort_key)
        h = reg.get(name)
        if h is None or h.mode == "execute":
            continue
        if time.monotonic() - start > SITE_BUDGET_S:      # the rest waits for the next run (no result: retried)
            out.setdefault("deferred", []).append(name)
            continue
        started = time.perf_counter()
        try:
            res = h.fn(ctx, site, rows)
        except Exception as exc:          # one handler failing never stops the others; recorded, retried next run
            ctx.log(f"[{site.domain}] execute {name}: {type(exc).__name__}: {exc}")
            res = [(r["id"], "failed", f"{type(exc).__name__}: {str(exc)[:200]}", "", False) for r in rows]
        elapsed = round(time.perf_counter() - started, 6)
        for row_id, status, summary, prepared, closed, *more in res:
            # a prepare handler adds its coverage ({"covered", "of"}: v19, C28.D) as a sixth element
            extra = dict(more[0]) if more and isinstance(more[0], dict) else {}
            if elapsed > 0 and len(res) == len(rows) and rows:
                extra.update(batch_seconds=elapsed, batch_rows=len(rows))
            execution.record(site.domain, row_id, name, ctx.day, status, summary, prepared, closed, extra)
            out["closed"] += bool(closed)
            out["failed"] += status == "failed"
        out["handlers"][name] = len(res)
    if time.monotonic() - start < SITE_BUDGET_S - 12:
        from .. import growth
        try:
            checks = growth.investigate(site, ctx.day, limit=2)
            if checks["checked"]:
                out["recovery"] = checks
            from .. import recovery            # v22 (C32.C): repairs gone live, their re-inspection and 7/14/28 days
            tracked = recovery.track(site, ctx.day)
            if tracked.get("tracked"):
                out["recovery_tracking"] = tracked
        except Exception as exc:
            ctx.log(f"[{site.domain}] recovery deferred: {type(exc).__name__}")
            out.setdefault("deferred", []).append("recovery")
    if out["handlers"]:
        ctx.log(f"[{site.domain}] execute: " + ", ".join(f"{k} {v}" for k, v in out["handlers"].items())
                + (f"; {out['closed']} closed on evidence" if out["closed"] else ""))
    return out
