"""Measurability of the engine's own writes (v25, docs/engine-contracts.md C36.F).

On 2026-12-17 data/impact held 620 units and measured none: 213 overlapped a Google update, 407 were "mixed" (another
engine kind wrote the same page inside the span), 81% of the recovery rows had no baseline, and nothing was held out.
Three rules make the next writes readable:

- one kind per page (exclusive): a page this engine wrote with kind X takes no write of another kind for
  EXCLUSIVE_DAYS, and an internal link is not pointed at such a page (its unit is the target); fixes of a broken path
  (internal_404), affiliate rel compliance and the owner's own decisions (an approved refresh, owner-typed SEO fields) are exempt.
- a baseline before every write (snapshot): the page's latest complete Google week and Bing week, and its stored URL
  Inspection verdict, from stored data only; a missing source stays missing (null), never 0. recovery.track uses
  it when no inspection predates the repair.
- a holdout (held_out): a seeded, stable HOLDOUT_SHARE of each site's pages per kind is never written by that kind's
  optional edits: internal links, Tier A answer-first summaries, SEO title rewrites and rewrites of an existing
  description. Never held out: Tier A claim removals, a missing title or description, compliance and broken-path fixes,
  owner-approved writes. impact.what_works prefers held-out pages as the matched controls of the kind's units.
"""
from __future__ import annotations

import csv
import hashlib
import threading
from datetime import date, timedelta

from . import store
from .config import norm_url

EXCLUSIVE_DAYS = 28
EXEMPT = ("internal_404", "affiliate_rel", "content_refresh", "seo_meta", "duplicate_draft")   # broken paths, compliance, owner decisions, unserved copies
HOLDOUT_KINDS = ("internal_links", "content_tier_a", "seo_title", "seo_description")
HOLDOUT_SHARE = 0.20
HOLDOUT_SEED = "aeo-holdout-v1"      # changing it reshuffles every holdout: never, once units were measured
KEEP_PER_PAGE = 10
_memo: dict[tuple[str, str], object] = {}
_lock = threading.Lock()


def _day(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def held_out(domain: str, kind: str, url: str) -> bool:
    """Is the page in the kind's holdout on the site? Stable (a hash of seed, site, kind and the page's norm URL),
    about HOLDOUT_SHARE of pages, independent per kind."""
    if kind not in HOLDOUT_KINDS or not url:
        return False
    h = hashlib.sha256(f"{HOLDOUT_SEED}|{domain.lower()}|{kind}|{norm_url(url)}".encode()).hexdigest()
    return int(h[:8], 16) % 100 < int(HOLDOUT_SHARE * 100)


def holdout_reason(domain: str, kind: str, url: str, reasons=(), claims: bool = False) -> str:
    """Why the edit is not written: the page is in the kind's holdout and the edit is an optional one (module
    docstring). `reasons`: the SEO field's reasons; `claims`: a Tier A claim removal."""
    from .churn import fills_missing
    if (kind == "content_tier_a" and claims) or fills_missing(kind, reasons):
        return ""
    if held_out(domain, kind, url):
        return (f"in the {kind} holdout ({HOLDOUT_SHARE:.0%} of pages, seeded): never written by this kind, it is the "
                "control that makes the kind's effect measurable (C36.F)")
    return ""


def _engine_writes(domain: str) -> dict[str, list[tuple[date, str]]]:
    """norm url -> [(day, kind)] of this engine's writes on record (prune.engine_saves, this engine only)."""
    key = (str(store.ROOT), domain)
    with _lock:
        if key in _memo:
            return _memo[key]          # type: ignore[return-value]
    out: dict[str, list[tuple[date, str]]] = {}
    try:
        from .modules.prune import engine_saves
        saves, _ = engine_saves(domain)
    except Exception:  # noqa: BLE001 - unreadable records: nothing known, nothing refused here
        saves = {}
    for k, ss in saves.items():
        if k.startswith("post:"):
            continue
        for s in ss:
            if s.who == "this engine":
                out.setdefault(k, []).append((s.day, str(s.what)))
    # an engine link is measured on its target (impact.kind_units): the target counts as written by internal_links
    for f in store.read_json(store.data("fixes", f"{domain}.json"), []) or []:
        if (isinstance(f, dict) and f.get("fix") == "internal_links" and f.get("target")
                and f.get("result") in ("live", "saved", "unverified", "unconfirmed") and (d := _day(f.get("date")))):
            out.setdefault(norm_url(str(f["target"])), []).append((d, "internal_links"))
    with _lock:
        _memo[key] = out
    return out


def forget(sources: bool = False) -> None:
    """A write landed: read this engine's write records again. The stored search data (snapshot sources) does not
    change inside a run; `sources` forgets it too (a new run, a test)."""
    with _lock:
        for k in [k for k in _memo if sources or not str(k[1]).startswith("sources:")]:
            _memo.pop(k, None)


def other_kind(domain: str, url: str, kind: str, day, reasons=(), claims: bool = False) -> str:
    """Why a write of `kind` on `url` would mix two kinds in one measurement ("" when it would not): this engine wrote
    the page with another kind within EXCLUSIVE_DAYS. Never for the writes that never wait (a Tier A claim removal,
    a missing title or description), as in the holdout."""
    from .churn import fills_missing
    if kind in EXEMPT or not url or (kind == "content_tier_a" and claims) or fills_missing(kind, reasons):
        return ""
    d = _day(day)
    if d is None:
        return ""
    since = d - timedelta(days=EXCLUSIVE_DAYS)
    hits = sorted((w, k) for w, k in _engine_writes(domain).get(norm_url(url), ()) if since <= w <= d and k != kind
                  and k not in EXEMPT)
    if not hits:
        return ""
    w, k = hits[-1]
    return (f"this engine wrote the page with {k} on {w}: one kind per page for {EXCLUSIVE_DAYS} days keeps both "
            f"measurable (until {w + timedelta(days=EXCLUSIVE_DAYS + 1)}, C36.F)")


def guard(domain: str, kind: str, url: str, day, target: str | None = None, reasons=(), claims: bool = False) -> str:
    """What a writer asks before it plans a write of `kind` on `url` (and, for a link, on its `target`): the holdout,
    then one kind per page. "" when the write may be planned."""
    measured = target or url
    if why := holdout_reason(domain, kind, measured, reasons, claims):
        return why
    if why := other_kind(domain, url, kind, day, reasons, claims):
        return why
    if target and (why := other_kind(domain, target, kind, day, reasons, claims)):
        return "the link's target: " + why
    return ""


# ---------------- baselines (C36.F) ----------------

def path(domain: str):
    return store.data("baselines", f"{domain}.json")


def _latest_week(series: dict, covered: set, key: str) -> dict | None:
    if not covered:
        return None
    w = max(covered)
    row = (series.get(key) or {}).get(w)
    return {"week": str(w), "clicks": row[0] if row else 0.0, "impressions": row[1] if row else 0.0}


def _sources(domain: str) -> dict:
    key = (str(store.ROOT), "sources:" + domain)
    with _lock:
        if key in _memo:
            return _memo[key]          # type: ignore[return-value]
    from .modules import impact
    from .searchdata import folder
    got: dict = {}
    for name, fn in (("google", impact.search_weeks), ("bing", impact.bing_weeks)):
        try:
            got[name] = fn(domain)
        except Exception:  # noqa: BLE001 - a missing source stays missing
            got[name] = None
    insp: dict[str, dict] = {}
    try:
        p = folder(domain) / "gsc_index.csv"
        if p.exists():
            with p.open(encoding="utf-8", newline="") as f:
                for r in csv.DictReader(f):
                    if r.get("url"):
                        insp[norm_url(r["url"])] = {k: r.get(k) for k in ("verdict", "coverage", "indexing_state",
                                                                          "last_crawl", "inspected")}
    except (OSError, ValueError):
        insp = {}
    got["inspection"] = insp
    with _lock:
        _memo[key] = got
    return got


def snapshot(domain: str, url: str, kind: str, day) -> dict:
    """Record the page's stored numbers before a write of `kind` (called once the write is decided, before or as it
    is sent; stored data does not change inside the run). Missing sources stay null."""
    return snapshot_many(domain, [(url, kind)], day)[0]


def snapshot_many(domain: str, items, day) -> list[dict]:
    """snapshot for several (url, kind) pairs in one read and one write of the baselines file (a batched save)."""
    src = _sources(domain)
    snaps = []
    for url, kind in items:
        k = norm_url(url)
        snaps.append((k, {"day": str(day), "kind": kind,
                          "google": _latest_week(*src["google"], k) if src.get("google") else None,
                          "bing": _latest_week(*src["bing"], k) if src.get("bing") else None,
                          "inspection": (src.get("inspection") or {}).get(k)}))
    with store.LOCK:
        doc = store.read_json(path(domain), {}) or {}
        doc = doc if isinstance(doc, dict) else {}
        changed = False
        for k, snap in snaps:
            rows = doc.setdefault(k, [])
            if not any(r.get("day") == snap["day"] and r.get("kind") == snap["kind"] for r in rows):
                rows.append(snap)
                doc[k] = rows[-KEEP_PER_PAGE:]
                changed = True
        if changed:
            store.write_json(path(domain), doc)
    return [snap for _, snap in snaps]


def baseline_before(domain: str, url: str, day) -> dict | None:
    """The newest snapshot of the page taken on or before `day` (recovery.track's fallback baseline)."""
    rows = (store.read_json(path(domain), {}) or {}).get(norm_url(url)) or []
    rows = [r for r in rows if isinstance(r, dict) and str(r.get("day") or "") <= str(day)]
    return max(rows, key=lambda r: str(r.get("day"))) if rows else None
