"""Cross-writer churn: how many of a site's posts other writers re-dated lately (v25, docs/engine-contracts.md C36.E).

Other engines and hand-run jobs re-date posts in bulk (ACE box refreshes without keep-modified, batch jobs, the Index
Engine's cleanups): 39-98% of each site's posts in the 30 days to 2026-12-17. A page another writer is rewriting is
neither a fair place for this engine's small edits nor a page whose results can be read. measure() compares the
WordPress listing's modified dates (every published post and page, read by the fixer: the corpus sync, or the
listing alone when the site has no write slot) with this engine's own saves in the write journal: a post whose
modified date moved within WINDOW_DAYS and that no save of this engine explains (a "sent" line for the post within
MATCH_MINUTES of the date) was re-dated by another writer. Stored in data/churn/<domain>.json, shown by the doctor,
the dashboard data and the standup ("other writers re-dated X of Y posts in 7 days").

defer(domain, day, kind, reasons, claims) is what a writer of a non-urgent edit asks before it plans it: while the
share is over THRESHOLD, the edit waits. Deferrable: internal links, redirect hygiene, FAQ markup, description trims,
Tier A answer-first summaries and SEO title/description rewrites. Never deferred: Tier A claim removals, a missing
title or description, fixes for a broken path (internal_404), affiliate rel compliance, owner-approved refreshes,
duplicate drafts, prune and consolidate (their own gates). A missing or stale measurement defers nothing and says so:
it is reported as missing, never as 0.

A Google update hold defers nothing here: CLAUDE.md's hold split (only CTR titles, refresh drafts and switch-offs
wait) is applied where those are written (seo_auto HOLD_SAFE, refresh, impact).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import journal, store

WINDOW_DAYS = 7
THRESHOLD = 0.20            # over this share of posts re-dated by others in WINDOW_DAYS, non-urgent writes wait
MATCH_MINUTES = 15          # a modified date this close to one of this engine's saves of the post is that save
FRESH_DAYS = 2              # a measurement older than this defers nothing (reported as stale)
DEFERRABLE = ("content_tier_a", "seo_title", "seo_description", "internal_links", "internal_redirect", "faq_schema",
              "meta_trim")
SEO_KINDS = ("seo_title", "seo_description")


def fills_missing(kind: str, reasons=()) -> bool:
    """A title or description written where the page has none: never deferred, never held out (C36.E/F)."""
    return kind in SEO_KINDS and "missing" in tuple(reasons or ())


def path(domain: str):
    return store.data("churn", f"{domain}.json")


def _when(v) -> datetime | None:
    s = str(v or "").strip()
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def own_saves(domain: str, days: int = WINDOW_DAYS + 1) -> dict[tuple[str, str], list[datetime]]:
    """(kind, post id) -> the times this engine sent a save (or field write) for the post (journal "sent" lines)."""
    out: dict[tuple[str, str], list[datetime]] = {}
    for r in journal.entries(domain, days=days):
        if r.get("phase") != "sent" or not r.get("post_id"):
            continue
        at = _when(r.get("at"))
        if at:
            out.setdefault((str(r.get("kind") or ""), str(r["post_id"])), []).append(at)
    return out


def measure(domain: str, listing, now: datetime | None = None, source: str = "listing") -> dict:
    """The share of `listing` (dicts with kind, id, modified_gmt or modified) re-dated by other writers in WINDOW_DAYS.
    The journal unreadable: the measurement is missing (None), never a guess."""
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=WINDOW_DAYS)
    try:
        own = own_saves(domain)
    except (OSError, ValueError, journal.JournalError) as exc:
        return {"day": str(now.date()), "total": None, "by_others": None, "share": None,
                "why": f"write journal unreadable ({type(exc).__name__})"}
    total = redated = others = 0
    examples: list[str] = []
    for p in listing:
        total += 1
        # modified_gmt is UTC; the site's local `modified` only when there is no gmt (then up to a day off: still 7 days)
        at = _when(p.get("modified_gmt")) or _when(p.get("modified"))
        if at is None or at < since or at > now + timedelta(days=1):
            continue
        redated += 1
        mine = own.get((str(p.get("kind") or ""), str(p.get("id"))), [])
        if any(abs((at - t).total_seconds()) <= MATCH_MINUTES * 60 for t in mine):
            continue
        others += 1
        if len(examples) < 5 and p.get("link"):
            examples.append(p["link"])
    share = round(others / total, 3) if total else None
    return {"day": str(now.date()), "source": source, "window_days": WINDOW_DAYS, "total": total,
            "redated": redated, "by_others": others, "share": share, "threshold": THRESHOLD,
            "over": bool(share is not None and share > THRESHOLD), "examples": examples}


def observe(domain: str, listing, now: datetime | None = None, source: str = "listing", log=print) -> dict:
    doc = measure(domain, list(listing), now, source)
    try:
        store.write_json(path(domain), doc)
    except OSError as exc:
        log(f"[{domain}] churn not written ({type(exc).__name__})")
    return doc


def read(domain: str) -> dict | None:
    doc = store.read_json(path(domain), None)
    return doc if isinstance(doc, dict) else None


def text(doc: dict | None) -> str:
    """One line for the doctor, the standup and the dashboard."""
    if not doc:
        return "other writers' re-dating: not measured yet"
    if doc.get("share") is None:
        return f"other writers' re-dating: not measured ({doc.get('why') or 'no listing'})"
    line = (f"other writers re-dated {doc['by_others']} of {doc['total']} posts in {doc.get('window_days', WINDOW_DAYS)} "
            f"days ({doc['share']:.0%}, {doc['day']})")
    if doc.get("over"):
        line += f": over {doc.get('threshold', THRESHOLD):.0%}, this engine's non-urgent edits wait"
    return line


def defer(domain: str, day, kind: str, reasons=(), claims: bool = False) -> str:
    """Why a write of `kind` on the site waits today ("" when it may go): churn over THRESHOLD in a fresh measurement.
    `reasons`: the SEO field's reasons ("missing" is never deferred); `claims`: a Tier A claim removal (never)."""
    if kind not in DEFERRABLE or (kind == "content_tier_a" and claims) or fills_missing(kind, reasons):
        return ""
    doc = read(domain)
    if doc and doc.get("over") and str(doc.get("day") or "") >= str(day - timedelta(days=FRESH_DAYS)):
        return (f"other writers re-dated {doc['by_others']} of {doc['total']} posts on this site in "
                f"{doc.get('window_days', WINDOW_DAYS)} days ({doc['share']:.0%} > {THRESHOLD:.0%}): this engine's "
                "non-urgent edits wait until the site settles (C36.E)")
    return ""
