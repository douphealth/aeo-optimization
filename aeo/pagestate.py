"""Pages this engine never saves into, links to or inspects (v25, docs/engine-contracts.md C36.C and C36.D).

Another engine (the Index Engine) noindexed 197 pages on five sites on 2026-12-07..10, trust pages among them; this
engine then linked to such pages, saved into them and spent URL Inspections on them. 45 saves never went live because
the post's public address redirects (mysticaldigits 31): the redirect was seen only by the live check after the save.

blocked(domain, url, day) says why a page is no place for a write, a new link or an inspection, from evidence the run
already has (evidence(): newest first wins):
  - this module's own probes (data/pagestate/<domain>.json), PROBE_DAYS: one capped cache-bypassing GET, see probe()
  - the crawler's rows of the page (data/crawl/<domain>-rows.json) from a crawl within PROBE_DAYS
  - execute's sitemap-drop research (fresh, execution.RESULT_TTL_DAYS)
  - the fixer's own live checks: a save whose address answered another page (served_elsewhere) within PROBE_DAYS
  - Google's URL Inspection (gsc_index.csv: BLOCKED_BY_META_TAG / BLOCKED_BY_HTTP_HEADER) crawled within GOOGLE_DAYS,
    labelled "verified by Google's fetch on <last_crawl>"; a newer live answer of this runner overrules it
  - the engine's own prune records (noindexed by the engine)
A walled answer (a bot challenge, 401/403/429) is never judged: it is recorded as walled and blocks nothing.

Existing links to a noindexed page are a report item (links_to_noindexed), never an automatic unlink.
"""
from __future__ import annotations

import csv
import re
import threading
from datetime import date, timedelta
from urllib.parse import urlsplit

from . import store
from .config import exact_key, norm_url

PROBE_DAYS = 7           # a live answer (probe, crawl, a save's live check) stands this long
GOOGLE_DAYS = 28         # Google's verdict counts while its crawl is this recent
PROBE_CAP = 6            # probes per site per run by writers about to save (one GET each)
TRUST_PROBE_CAP = 20     # trust pages probed per site per run (trust_pages)
# pages about the site itself: noindexing them hides who stands behind the content (C36.D)
TRUST_PAGE = re.compile(r"/(?:[a-z0-9-]*-)?(about|author|authors|contact|privacy|terms|polic(?:y|ies)|editorial|"
                        r"methodology|corrections?|disclosure|disclaimer|safety|fact-?check(?:ing)?)(?:-[a-z0-9-]*)?(?:/|$)",
                        re.I)
_memo: dict[tuple[str, str, str], dict] = {}
_probes: dict[str, int] = {}
_lock = threading.Lock()


def path(domain: str):
    return store.data("pagestate", f"{domain}.json")


def _day(day) -> date:
    return day if isinstance(day, date) else date.fromisoformat(str(day)[:10])


def _recent(seen, day, days: int) -> bool:
    try:
        return str(seen)[:10] >= str(_day(day) - timedelta(days=days))
    except ValueError:
        return False


def noindex_from(headers: dict, html: str) -> tuple[str, bool]:
    """("header", "meta", "header+meta" or "") and whether a meta robots tag says index explicitly. Only directives
    for every crawler or Googlebot count."""
    from .page import robots_directives
    hdr = next((v for k, v in (headers or {}).items() if str(k).lower() == "x-robots-tag"), "") or ""
    in_header = any(d in ("noindex", "none") for ua, d in robots_directives(str(hdr)) if ua in ("*", "googlebot"))
    metas = [c for n, c in re.findall(r"<meta\b[^>]*?name=[\"']?(robots|googlebot)[\"']?[^>]*?content=[\"']([^\"']*)[\"']",
                                       (html or "")[:300000], re.I)]
    metas += [c for c, n in re.findall(r"<meta\b[^>]*?content=[\"']([^\"']*)[\"'][^>]*?name=[\"']?(robots|googlebot)[\"']?",
                                       (html or "")[:300000], re.I)]
    in_meta = any(re.search(r"\b(noindex|none)\b", c, re.I) for c in metas)
    meta_index = any(re.search(r"(^|,)\s*index\b", c, re.I) for c in metas)
    return "+".join(x for x, on in (("header", in_header), ("meta", in_meta)) if on), meta_index


def classify(url: str, live, day) -> dict:
    """What one cache-bypassing GET showed about the page at `url`."""
    from .modules.fixer import unbusted, walled
    if live is None or not live.status:
        return {"day": str(day), "state": "unknown", "why": (getattr(live, "error", "") or "no answer")[:80]}
    if walled(live):
        return {"day": str(day), "state": "walled", "status": live.status}
    final = unbusted(live.final_url or url)
    if exact_key(final) != exact_key(url) and norm_url(final) != norm_url(url):
        return {"day": str(day), "state": "redirect", "status": live.status, "final": final}
    if live.status != 200:
        return {"day": str(day), "state": "error", "status": live.status}
    how, meta_index = noindex_from(live.headers, live.text if getattr(live, "text", "") else "")
    if how:
        return {"day": str(day), "state": "noindex", "status": 200, "by": how, **({"meta_index": True} if meta_index else {})}
    return {"day": str(day), "state": "ok", "status": 200}


def _read(domain: str) -> dict:
    doc = store.read_json(path(domain), {}) or {}
    return doc if isinstance(doc, dict) and isinstance(doc.get("pages"), dict) else {"pages": {}}


def record(domain: str, url: str, state: dict) -> None:
    with store.LOCK:
        doc = _read(domain)
        doc["pages"][exact_key(url)] = {"url": url, **state}
        store.write_json(path(domain), doc)
    with _lock:
        for k in [k for k in _memo if k[:2] == (str(store.ROOT), domain)]:
            _memo.pop(k, None)


def probe(domain: str, url: str, day, cap: int = PROBE_CAP) -> dict | None:
    """One cache-bypassing GET as Googlebot (read-only), at most `cap` per site per process run; recorded. None when the
    cap is spent."""
    from .modules import fixer              # the fixer's fetch_as: one place a test or a caller stubs
    pk = f"{store.ROOT}|{domain}|{cap}"
    with _lock:
        if _probes.get(pk, 0) >= cap:
            return None
        _probes[pk] = _probes.get(pk, 0) + 1
    try:
        live = fixer.fetch_as(fixer.busted(url), "Googlebot", timeout=20, tries=1)
    except Exception as exc:  # noqa: BLE001 - a failed probe is no verdict
        live = None
        state = {"day": str(day), "state": "unknown", "why": type(exc).__name__}
    else:
        state = classify(url, live, day)
    record(domain, url, state)
    return state


def _crawl_rows(domain: str, day) -> dict[str, dict]:
    state = store.read_json(store.data("crawl", f"{domain}.json"), {}) or {}
    if not _recent(state.get("updated") or "", day, PROBE_DAYS):
        return {}
    out: dict[str, dict] = {}
    for key, row in (store.read_json(store.data("crawl", f"{domain}-rows.json"), {}) or {}).items():
        if not isinstance(row, dict) or row.get("challenge"):
            continue
        url = str(key).split("|", 1)[0]
        st = str(row.get("status") or "")
        final = str(row.get("final_url") or "")
        if st in ("301", "302", "303", "307", "308") or (final and st == "200" and norm_url(final) != norm_url(url)):
            out[norm_url(url)] = {"state": "redirect", "final": final, "day": str(state.get("updated"))[:10], "source": "crawl"}
        elif st == "200" and "noindex" in str(row.get("robots") or "").lower():
            out[norm_url(url)] = {"state": "noindex", "by": "meta or header", "day": str(state.get("updated"))[:10],
                                  "source": "crawl"}
        elif st == "200" and norm_url(url) not in out:
            # a crawl's plain 200 at its own address: evidence a save today needs no look of its own (check_before_save)
            out[norm_url(url)] = {"state": "ok", "day": str(state.get("updated"))[:10], "source": "crawl"}
    return out


def _google(domain: str, day) -> dict[str, dict]:
    from .searchdata import folder
    out: dict[str, dict] = {}
    p = folder(domain) / "gsc_index.csv"
    if not p.exists():
        return out
    with p.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            st = r.get("indexing_state") or ""
            crawl = str(r.get("last_crawl") or "")[:10]
            if st in ("BLOCKED_BY_META_TAG", "BLOCKED_BY_HTTP_HEADER") and crawl and _recent(crawl, day, GOOGLE_DAYS):
                out[norm_url(r["url"])] = {"state": "noindex", "by": "header" if st.endswith("HEADER") else "meta",
                                           "day": crawl, "source": f"verified by Google's fetch on {crawl}"}
    return out


def evidence(domain: str, day) -> dict[str, dict]:
    """norm url -> the newest stored answer about the page ({"state": ok|noindex|redirect|walled|error|unknown, "day",
    "source", ...}). Memoized per site and day until record() adds a probe."""
    key = (str(store.ROOT), domain, str(day))
    with _lock:
        if key in _memo:
            return _memo[key]
    found: dict[str, dict] = {}

    def put(k: str, st: dict, same_day_wins: bool = False) -> None:
        cur = found.get(k)
        d, c = str(st.get("day") or ""), str((cur or {}).get("day") or "")
        if cur is None or d > c or (same_day_wins and d == c):
            found[k] = st
    try:
        for k, st in _google(domain, day).items():
            put(k, st)
    except (OSError, ValueError, KeyError):
        pass
    try:
        from .modules.crawler import engine_dropped
        for k, why in engine_dropped(domain).items():
            if "noindexed" in why:
                put(k, {"state": "noindex", "by": "this engine (prune)", "day": "0000-00-00", "source": "data/prune"})
    except Exception:  # noqa: BLE001 - one source missing never stops the others
        pass
    try:
        from .execution import RESULT_TTL_DAYS
        res = store.read_json(store.data("research", domain, "sitemap-drops.json"), {}) or {}
        for x in res.get("urls") or []:
            if isinstance(x, dict) and x.get("url") and x.get("day") and _recent(x["day"], day, RESULT_TTL_DAYS) \
                    and not x.get("walled"):
                if "noindex" in str(x.get("robots") or "").lower():
                    put(norm_url(x["url"]), {"state": "noindex", "by": "meta or header", "day": str(x["day"]),
                                             "source": "sitemap-drop research"})
                elif x.get("final_url") and norm_url(x["final_url"]) != norm_url(x["url"]):
                    put(norm_url(x["url"]), {"state": "redirect", "final": x["final_url"], "day": str(x["day"]),
                                             "source": "sitemap-drop research"})
    except Exception:  # noqa: BLE001
        pass
    for r in store.read_json(store.data("fixes", f"{domain}.json"), []) or []:
        if isinstance(r, dict) and r.get("served_elsewhere") and r.get("url") and _recent(r.get("rechecked") or r.get("date") or "", day, PROBE_DAYS):
            put(norm_url(r["url"]), {"state": "redirect", "final": r["served_elsewhere"],
                                     "day": str(r.get("rechecked") or r.get("date"))[:10], "source": "a save's live check"})
    for k, st in _crawl_rows(domain, day).items():
        put(k, st)
    for r in _read(domain)["pages"].values():
        if isinstance(r, dict) and r.get("url") and _recent(r.get("day") or "", day, PROBE_DAYS):
            if r.get("state") not in ("walled", "unknown"):     # a walled or failed look judges nothing
                put(norm_url(r["url"]), {**r, "source": "probe"}, same_day_wins=True)
    with _lock:
        _memo[key] = found
    return found


def reason(st: dict | None) -> str:
    if not st:
        return ""
    if st.get("state") == "noindex":
        return (f"the page is noindexed ({st.get('by') or 'robots'}; {st.get('source')}, {st.get('day')}): "
                "no write, link or inspection (C36.C)")
    if st.get("state") == "redirect":
        return (f"the page's public address redirects to {st.get('final') or 'another page'} ({st.get('source')}, "
                f"{st.get('day')}): a save there never goes live (C36.C)")
    return ""


def blocked(domain: str, url: str, day) -> str:
    """Why `url` is no place for a write, a new link or an inspection ("" when nothing stored says so)."""
    if not url:
        return ""
    return reason(evidence(domain, day).get(norm_url(url)))


def check_before_save(domain: str, url: str, day) -> str:
    """blocked(), and when nothing stored is younger than a day, one capped cache-bypassing GET (probe): a save is the
    one place where a fresh look is worth a request. A walled or failed probe judges nothing."""
    if why := blocked(domain, url, day):
        return why
    st = evidence(domain, day).get(norm_url(url))
    if st and str(st.get("day") or "") >= str(day):
        return ""
    got = probe(domain, url, day)
    return reason(got) if got else ""


def is_trust(url: str) -> bool:
    return bool(TRUST_PAGE.search(urlsplit(url).path or "/"))


def reset_run() -> None:
    """Forget this process's probe counts and memo (a new run)."""
    with _lock:
        _memo.clear()
        _probes.clear()


# ---------------- trust pages noindexed by anyone (C36.D) ----------------

TRUST_SOURCE = "pages:trust_noindex"


def trust_candidates(domain: str) -> list[str]:
    """Trust pages the site is known to have (read-only, stored data): the WordPress listing in the corpus cache, the
    crawler's audit and sitemap, Search Console's inspections, the sitemap-drop research."""
    urls: list[str] = []
    try:
        from . import corpus
        urls += [str(e.get("link") or "") for e in ((corpus.load(domain) or {}).get("posts") or {}).values()]
    except Exception:  # noqa: BLE001
        pass
    urls += [str(r.get("url") or "") for r in (store.read_json(store.data("audit", f"{domain}.json"), {}) or {}).values()
             if isinstance(r, dict)]
    crawl = store.read_json(store.data("crawl", f"{domain}.json"), {}) or {}
    urls += ["https://" + u if not str(u).startswith("http") else str(u) for u in crawl.get("sitemap_urls") or []]
    res = store.read_json(store.data("research", domain, "sitemap-drops.json"), {}) or {}
    urls += [str(x.get("url") or "") for x in res.get("urls") or [] if isinstance(x, dict)]
    try:
        from .searchdata import folder
        p = folder(domain) / "gsc_index.csv"
        if p.exists():
            with p.open(encoding="utf-8", newline="") as f:
                urls += [r.get("url") or "" for r in csv.DictReader(f)]
    except (OSError, ValueError):
        pass
    host = domain.lower().removeprefix("www.")
    out: dict[str, str] = {}
    for u in urls:
        try:
            h = (urlsplit(u).hostname or "").lower().removeprefix("www.")
        except ValueError:
            continue
        if h == host and is_trust(u):
            out.setdefault(norm_url(u), u)
    return sorted(out.values())


def trust_check(ctx, site, cap: int = TRUST_PROBE_CAP) -> dict:
    """Probe the site's trust pages (one cache-bypassing GET each, at most `cap` a run, a page at most once per
    PROBE_DAYS; read-only) and keep one P1 owner row per site listing those noindexed by anyone but this engine, with
    the evidence (X-Robots-Tag header or meta robots). The row closes when every listed page was seen indexable again.
    Never a write, never an unlink. Returns {"checked", "probed", "noindexed"}."""
    day = ctx.day
    cands = trust_candidates(site.domain)
    ev = evidence(site.domain, day)
    due = [u for u in cands if not ((ev.get(norm_url(u)) or {}).get("source") == "probe")][:cap]
    probed = 0
    for u in due:
        if probe(site.domain, u, day, cap=cap) is not None:
            probed += 1
    ev = evidence(site.domain, day)
    try:
        from .modules.crawler import engine_dropped
        mine = set(engine_dropped(site.domain))
    except Exception:  # noqa: BLE001
        mine = set()
    bad = [(u, ev[norm_url(u)]) for u in cands if (ev.get(norm_url(u)) or {}).get("state") == "noindex"
           and norm_url(u) not in mine]
    seen_ok = [u for u in cands if (ev.get(norm_url(u)) or {}).get("state") == "ok"]
    key = f"trust-noindex-{site.domain}"
    if bad:
        def how(st: dict) -> str:
            by = st.get("by") or "robots"
            txt = {"header": "X-Robots-Tag header", "meta": "meta robots", "header+meta": "X-Robots-Tag header and meta robots"}.get(by, by)
            if st.get("meta_index") and "header" in by:
                txt += " (the meta robots tag says index: the header wins)"
            return f"{txt}, {st.get('source')} {st.get('day')}"
        paths = ", ".join(urlsplit(u).path for u, _ in bad[:6]) + (f" and {len(bad) - 6} more" if len(bad) > 6 else "")
        store.add_action(site.domain, f"Decide whether {len(bad)} trust page(s) on {site.domain} should be indexed: "
                         f"{paths} are noindexed by another writer; this engine does not change it",
                         TRUST_SOURCE, getattr(ctx, "owner", "owner"), link=bad[0][0],
                         evidence="; ".join(f"{u}: {how(st)}" for u, st in bad)[:1500], when=day, key=key,
                         urls=[u for u, _ in bad])
    else:
        for r in store.open_actions(site.domain):
            if r.get("key") == key and all(norm_url(u) in {norm_url(x) for x in seen_ok} for u in r.get("urls") or []):
                store.close_action(r["id"], day, evidence=f"every listed trust page answered indexable on a "
                                                          f"cache-bypassing fetch by {day}")
    return {"checked": len(cands), "probed": probed, "noindexed": len(bad)}


def links_to_noindexed(domain: str, corpus: dict, day) -> dict:
    """Report item (C36.C): the internal links in running text that point at a page known to be noindexed. Never an
    automatic unlink: whether the page should be indexed again or the links go is the owner's call. Stored beside the
    probes for the dashboard. `corpus`: the fixer's corpus (norm url -> {"post", "links"})."""
    ev = evidence(domain, day)
    pages: dict[str, int] = {}
    sources: set[str] = set()
    for key, e in corpus.items():
        for link in e.get("links") or []:
            href = str(link.get("href") or "")
            if (ev.get(norm_url(href)) or {}).get("state") == "noindex":
                pages[norm_url(href)] = pages.get(norm_url(href), 0) + 1
                sources.add(key)
    out = {"day": str(day), "links": sum(pages.values()), "pages": len(pages), "sources": len(sources),
           "top": sorted(pages.items(), key=lambda kv: -kv[1])[:10]}
    with store.LOCK:
        doc = _read(domain)
        doc["links_to_noindexed"] = out
        store.write_json(path(domain), doc)
    return out
