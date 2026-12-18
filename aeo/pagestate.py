"""Pages this engine never saves into, links to or inspects (v25, docs/engine-contracts.md C36.C and C36.D).

Another engine (the Index Engine) noindexed 197 pages on five sites on 2026-12-07..10, trust pages among them; this
engine then linked to such pages, saved into them and spent URL Inspections on them. 45 saves never went live because
the post's public address redirects (mysticaldigits 31): the redirect was seen only by the live check after the save.

blocked(domain, url, day) says why a page is no place for a write, a new link or an inspection, from evidence the run
already has (evidence(): newest first wins), keyed by the exact address (config.exact_key: a ?lang= copy is never the
page it copies):
  - this module's own probes (data/pagestate/<domain>.json), PROBE_DAYS: one capped cache-bypassing GET, see probe()
  - the crawler's Googlebot rows of the page (data/crawl/<domain>-rows.json) from a crawl within PROBE_DAYS: a
    301/308 or a noindex; a 302/307 is temporary and an AI bot's row says nothing about Google, neither blocks
  - execute's sitemap-drop research (fresh, execution.RESULT_TTL_DAYS)
  - the fixer's own live checks: a save whose address answered another page (served_elsewhere) within PROBE_DAYS
  - Google's URL Inspection (gsc_index.csv: BLOCKED_BY_META_TAG / BLOCKED_BY_HTTP_HEADER) crawled within GOOGLE_DAYS,
    labelled "verified by Google's fetch on <last_crawl>" (`google`): never live. It never blocks a URL Inspection
    (blocked(live_only=True)), and before a save a probe decides (check_before_save)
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
# whole path segments only (an article slug such as /food-safety-tips/ is never one): prune.TRUST's pages plus these
TRUST_EXTRA = re.compile(r"/(methodology|review-methodology|testing-methodology|how-we-test|corrections|corrections-policy|"
                         r"editorial-policy|editorial-standards|safety-disclaimer|medical-disclaimer|disclosure|"
                         r"affiliate-disclosure|privacy-notice|fact-checking|fact-checking-policy)(/|$)", re.I)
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
    if live.status in (302, 303, 307):      # a temporary redirect never blocks a write (C36.C)
        return {"day": str(day), "state": "temporary", "status": live.status}
    if live.status in (301, 308):           # the first answer (probe asks without following): a permanent move
        loc = next((v for k, v in (getattr(live, "headers", None) or {}).items() if str(k).lower() == "location"), "") or getattr(live, "final_url", "")
        from urllib.parse import urljoin
        final = unbusted(urljoin(url, loc)) if loc else ""
        if final and norm_url(final) == norm_url(url):    # slash, http->https or www only: the same page, not a move
            return {"day": str(day), "state": "canonical", "status": live.status, "final": final}
        return {"day": str(day), "state": "redirect", "status": live.status, "final": final, "hop": "permanent"}
    final = unbusted(getattr(live, "final_url", "") or url)
    if exact_key(final) != exact_key(url) and norm_url(final) != norm_url(url):
        # a look that followed redirects (a 301 and a 302 look alike): never a verdict on its own (check_before_save)
        return {"day": str(day), "state": "redirect", "status": live.status, "final": final, "hop": "unknown"}
    if live.status != 200:
        return {"day": str(day), "state": "error", "status": live.status}
    how, meta_index = noindex_from(live.headers, live.text if getattr(live, "text", "") else "")
    if how:
        return {"day": str(day), "state": "noindex", "status": 200, "by": how, **({"meta_index": True} if meta_index else {})}
    return {"day": str(day), "state": "ok", "status": 200}


def _read(domain: str) -> dict:
    doc = store.read_json(path(domain), {}) or {}
    return doc if isinstance(doc, dict) and isinstance(doc.get("pages"), dict) else {"pages": {}}


def _key(url: str) -> str:
    return exact_key(str(url or ""))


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
        live = fixer.fetch_as(fixer.busted(url), "Googlebot", timeout=20, tries=1, follow=False)   # the first answer
    except Exception as exc:  # noqa: BLE001 - a failed probe is no verdict
        live = None
        state = {"day": str(day), "state": "unknown", "why": type(exc).__name__}
    else:
        state = classify(url, live, day)
    state.setdefault("source", "live look")
    record(domain, url, state)
    return state


def _crawl_rows(domain: str, day) -> dict[str, dict]:
    state = store.read_json(store.data("crawl", f"{domain}.json"), {}) or {}
    if not _recent(state.get("updated") or "", day, PROBE_DAYS):
        return {}
    # v26 (C37.E): a row is dated with the day its page was fetched (the crawler's last_checked), not the crawl's
    # `updated`: a page fetched days ago is no look of today (check_before_save). Pages outside last_checked (critical
    # pages off the sitemap, fetched every run) keep `updated`.
    # v26 review: the crawler keeps these dates per norm url (no query), so a ?lang= copy's row is never dated by its
    # base page: it is no evidence here and the copy's own look decides (C36.C). A plain 200 stands in only with the
    # day the runner's own Googlebot fetch verified it clean (`verified_clean`, set after a successful fetch): a page
    # whose fetch was skipped, walled or unverifiable keeps an older row and is looked at again
    when = state.get("last_checked") if isinstance(state.get("last_checked"), dict) else {}
    clean = state.get("verified_clean") if isinstance(state.get("verified_clean"), dict) else {}
    out: dict[str, dict] = {}
    for key, row in (store.read_json(store.data("crawl", f"{domain}-rows.json"), {}) or {}).items():
        url, _, ua = str(key).partition("|")
        if not isinstance(row, dict) or row.get("challenge") or (ua and ua != "Googlebot"):
            continue
        try:
            if urlsplit(url).query:
                continue
        except ValueError:
            continue
        st = str(row.get("status") or "")
        final = str(row.get("final_url") or "")
        n = norm_url(url)
        seen = str(when.get(n) or state.get("updated"))[:10]
        if n in when and st == "200" and "noindex" not in str(row.get("robots") or "").lower() \
                and not row.get("noindex_by") and not (final and norm_url(final) != n):
            seen = str(clean.get(n) or "")[:10]       # a plain 200 of a sitemap page: its last verified clean fetch
        if not _recent(seen, day, PROBE_DAYS):
            continue
        day_ = seen
        if st in ("301", "308") and not (final and norm_url(final) == norm_url(url)):   # a canonicalising hop is no move
            out[_key(url)] = {"state": "redirect", "final": final, "day": day_, "source": "crawl", "hop": "permanent"}
        elif final and st == "200" and _key(final) != _key(url) and norm_url(final) != norm_url(url):
            # followed: a 301 and a 302 look alike here; planning goes on and the look before the save decides
            out[_key(url)] = {"state": "redirect", "final": final, "day": day_, "source": "crawl", "hop": "unknown"}
        elif st == "200" and ("noindex" in str(row.get("robots") or "").lower() or row.get("noindex_by")):
            out[_key(url)] = {"state": "noindex", "by": row.get("noindex_by") or "meta or header", "day": day_,
                              "source": "crawl"}
        elif st == "200" and _key(url) not in out:
            # a crawl's plain 200 at its own address: evidence a save today needs no look of its own (check_before_save).
            # `robots_read`: the row was read by noindex_from (robots `none` included), so it may stand in for a trust
            # probe (C37.E); an older row may not
            out[_key(url)] = {"state": "ok", "day": day_, "source": "crawl", "robots_read": "noindex_by" in row}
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
                out[_key(r["url"])] = {"state": "noindex", "by": "header" if st.endswith("HEADER") else "meta",
                                       "day": crawl, "source": f"verified by Google's fetch on {crawl}", "google": True}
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
    for r in store.read_json(store.data("prune", f"{domain}.json"), []) or []:
        if isinstance(r, dict) and r.get("url") and r.get("result") in ("noindexed", "already", "saving"):
            put(_key(r["url"]), {"state": "noindex", "by": "this engine (prune)", "day": "0000-00-00", "source": "data/prune"})
    try:
        from .execution import RESULT_TTL_DAYS
        res = store.read_json(store.data("research", domain, "sitemap-drops.json"), {}) or {}
        for x in res.get("urls") or []:
            if isinstance(x, dict) and x.get("url") and x.get("day") and _recent(x["day"], day, RESULT_TTL_DAYS) \
                    and not x.get("walled"):
                if "noindex" in str(x.get("robots") or "").lower():
                    put(_key(x["url"]), {"state": "noindex", "by": "meta or header", "day": str(x["day"]),
                                         "source": "sitemap-drop research"})
                elif x.get("final_url") and _key(x["final_url"]) != _key(x["url"]) and norm_url(x["final_url"]) != norm_url(x["url"]):
                    put(_key(x["url"]), {"state": "redirect", "final": x["final_url"], "day": str(x["day"]),
                                         "source": "sitemap-drop research", "hop": "unknown"})
    except Exception:  # noqa: BLE001
        pass
    for r in store.read_json(store.data("fixes", f"{domain}.json"), []) or []:
        if isinstance(r, dict) and r.get("served_elsewhere") and r.get("url") and _recent(r.get("rechecked") or r.get("date") or "", day, PROBE_DAYS):
            put(_key(r["url"]), {"state": "redirect", "final": r["served_elsewhere"],
                                     "day": str(r.get("rechecked") or r.get("date"))[:10], "source": "a save's live check"})
    for k, st in _crawl_rows(domain, day).items():
        put(k, st)
    for r in _read(domain)["pages"].values():
        if isinstance(r, dict) and r.get("url") and _recent(r.get("day") or "", day, PROBE_DAYS):
            if r.get("state") not in ("walled", "unknown"):     # a walled or failed look judges nothing
                put(_key(r["url"]), {**r, "source": r.get("source") or "live look"}, same_day_wins=True)
    with _lock:
        _memo[key] = found
    return found


def reason(st: dict | None, strict: bool = False) -> str:
    """Why the page is no place for a write. A redirect seen only after following (a 301 and a 302 look alike) blocks
    only when `strict` (the look before a save could not be taken); a temporary redirect never blocks."""
    if not st:
        return ""
    if st.get("state") == "redirect" and st.get("hop") == "unknown" and not strict:
        return ""
    if st.get("state") == "noindex":
        return (f"the page is noindexed ({st.get('by') or 'robots'}; {st.get('source')}, {st.get('day')}): "
                "no write, link or inspection (C36.C)")
    if st.get("state") == "redirect":
        return (f"the page's public address redirects to {st.get('final') or 'another page'} ({st.get('source')}, "
                f"{st.get('day')}): a save there never goes live (C36.C)")
    return ""


def state_of(domain: str, url: str, day) -> dict | None:
    return evidence(domain, day).get(_key(url)) if url else None


def blocked(domain: str, url: str, day, live_only: bool = False) -> str:
    """Why `url` is no place for a write, a new link or an inspection ("" when nothing stored says so). `live_only`:
    Google's own verdict does not count (a URL Inspection is how that verdict is refreshed)."""
    st = state_of(domain, url, day)
    if live_only and st and st.get("google"):
        return ""
    return reason(st)


def check_before_save(domain: str, url: str, day) -> str:
    """Before a save: stored evidence from today's own look decides. Anything else (nothing stored, Google's verdict,
    which is never live, or a look older than today) gets one capped cache-bypassing GET (probe) that decides; a
    walled or failed probe, or a spent cap, leaves the stored answer standing."""
    st = state_of(domain, url, day)
    if st and not st.get("google") and str(st.get("day") or "") >= str(day) and st.get("hop") != "unknown":
        return reason(st)
    got = probe(domain, url, day)
    if got and got.get("state") not in ("walled", "unknown"):
        return reason(got, strict=True)     # the look itself (a transport that followed anyway: still a move)
    # no look of today: Google's verdict is never live, so it never judges the page; the save waits for a look
    if st and st.get("google") and reason(st):
        return "no live look before the save could be taken this run (Google's last verdict alone never decides): deferred"
    return reason(st, strict=True)       # a followed redirect fails closed


def is_trust(url: str) -> bool:
    """A page about the site itself: a whole path segment is a trust word (prune.TRUST, TRUST_EXTRA); v26 (C37.E) also
    when the last segment is a trust word plus the site's own name (/editorial-policy-micegoneguide/)."""
    from .modules.prune import TRUST
    parts = urlsplit(url)
    path_ = parts.path or "/"
    if TRUST.search(path_) or TRUST_EXTRA.search(path_):
        return True
    label = (parts.hostname or "").lower().removeprefix("www.").split(".")[0]
    last = path_.rstrip("/").rsplit("/", 1)[-1].lower()
    if label and last.endswith("-" + label) and len(last) > len(label) + 1:
        bare = "/" + last[: -len(label) - 1] + "/"
        return bool(TRUST.search(bare) or TRUST_EXTRA.search(bare))
    return False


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
            # v26 (C37.E): one page once: /about-us, /about-us/, http:// and www. spellings are one page; a ?lang=
            # copy is its own address (C36.C) and is probed and listed on its own. The first spelling found
            # (WordPress's own link comes first) is the one probed
            q = urlsplit(u).query
            out.setdefault(norm_url(u) + (f"?{q}" if q else ""), u)
    return sorted(out.values())


TRUST_CLOSE_MARK = "trust-check:"     # this check's own closes; any other close of the row is the owner's


def _dismissed(domain: str, key: str) -> set[str]:
    """Pages of trust rows the owner closed (done or dismissed): never raised again (C36.D)."""
    out: set[str] = set()
    for r in store.actions():
        if (r.get("site") == domain and r.get("key") == key and r.get("status") == "done"
                and TRUST_CLOSE_MARK not in str(r.get("evidence") or "")):
            out |= {_key(u) for u in r.get("urls") or []}
    return out


def trust_check(ctx, site, cap: int = TRUST_PROBE_CAP) -> dict:
    """Probe the site's trust pages (one cache-bypassing GET each, at most `cap` a run, a page at most once per
    PROBE_DAYS, a walled answer included; read-only) and keep one P1 owner row per site listing those noindexed by
    anyone but this engine, with the evidence (X-Robots-Tag header or meta robots). Pages the owner already closed a row
    for are never listed again. The row closes when no listed page still serves noindex: a page that now answers 404,
    redirects or is walled drops out of the list with a note. Never a write, never an unlink. Returns {"checked",
    "probed", "noindexed"}."""
    day = ctx.day
    cands = trust_candidates(site.domain)
    looked = {_key(r["url"]) for r in _read(site.domain)["pages"].values()
              if isinstance(r, dict) and r.get("url") and _recent(r.get("day") or "", day, PROBE_DAYS)}
    # v26 (C37.E): a clean 200 of the crawler's own Googlebot fetch within PROBE_DAYS (header and meta robots read, its
    # own day) is a look too; the probes run in parallel (each is one GET, recorded under store.LOCK)
    looked |= {k for k, st in _crawl_rows(site.domain, day).items() if st.get("state") == "ok" and st.get("robots_read")}
    due = [u for u in cands if _key(u) not in looked][:cap]
    from .http import pmap
    probed = sum(1 for got in pmap(lambda u: probe(site.domain, u, day, cap=cap), due,
                                   workers=max(1, min(4, int(getattr(site, "concurrency", 4) or 4))))
                 if got is not None)
    ev = evidence(site.domain, day)
    mine = {_key(r["url"]) for r in store.read_json(store.data("prune", f"{site.domain}.json"), []) or []
            if isinstance(r, dict) and r.get("url")}
    key = f"trust-noindex-{site.domain}"
    gone = _dismissed(site.domain, key)
    bad = [(u, ev[_key(u)]) for u in cands if (ev.get(_key(u)) or {}).get("state") == "noindex"
           and _key(u) not in mine and _key(u) not in gone]
    row = next((r for r in store.open_actions(site.domain) if r.get("key") == key), None)
    if bad:
        def how(st: dict) -> str:
            by = st.get("by") or "robots"
            txt = {"header": "X-Robots-Tag header", "meta": "meta robots", "header+meta": "X-Robots-Tag header and meta robots"}.get(by, by)
            if st.get("meta_index") and "header" in by:
                txt += " (the meta robots tag says index: the header wins)"
            return f"{txt}, {st.get('source')} {st.get('day')}"
        dropped = [u for u in (row or {}).get("urls") or [] if _key(u) not in {_key(b) for b, _ in bad}]
        paths = ", ".join(urlsplit(u).path for u, _ in bad[:6]) + (f" and {len(bad) - 6} more" if len(bad) > 6 else "")
        note = "; ".join(f"{u}: {how(st)}" for u, st in bad)
        if dropped:
            note += "; no longer noindexed (deleted, redirected, walled or lifted): " + ", ".join(dropped)
        store.add_action(site.domain, f"Decide whether {len(bad)} trust page(s) on {site.domain} should be indexed: "
                         f"{paths} are noindexed by another writer; this engine does not change it",
                         TRUST_SOURCE, getattr(ctx, "owner", "owner"), link=bad[0][0], evidence=note[:1500], when=day,
                         key=key, urls=[u for u, _ in bad])
        if row is not None and row.get("urls") != [u for u, _ in bad]:     # the list follows the pages
            rows = store.actions()
            for r in rows:
                if r.get("id") == row.get("id"):
                    r["urls"] = [u for u, _ in bad]
            store.save_actions(rows)
    elif row is not None:
        store.close_action(row["id"], day, evidence=f"{TRUST_CLOSE_MARK} no listed trust page serves noindex any more "
                                                    f"(deleted, redirected, walled or lifted) by {day}")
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
            if (ev.get(_key(href)) or {}).get("state") == "noindex":
                pages[_key(href)] = pages.get(_key(href), 0) + 1
                sources.add(key)
    out = {"day": str(day), "links": sum(pages.values()), "pages": len(pages), "sources": len(sources),
           "top": sorted(pages.items(), key=lambda kv: -kv[1])[:10]}
    with store.LOCK:
        doc = _read(domain)
        doc["links_to_noindexed"] = out
        store.write_json(path(domain), doc)
    return out
