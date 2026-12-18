"""Engine outcomes (engine v17, docs/engine-contracts.md C26.H). Reads data/ only; writes only data/outcomes/history.json.

  verification(domain)   per fix kind: writes seen live by a cache-bypassing fetch vs saved (not yet seen) vs
                         unverified; rate = live / (live + saved + unverified). Skipped, deferred and planned rows are
                         not writes. Saved is not published (CLAUDE.md): only "live" counts as verified.
  failures(domain)       failed writes and rollbacks across the modules that write: fixer (failed, error, unconfirmed,
                         reverted), prune (failed, interrupted, unpruned), consolidate (failed, unmerged,
                         owner_restored), refresh (a saved refresh the owner rejected later is not counted: only the
                         module's own failed / reverted results)
  closures(rows)         who closed the rows done in a window: the engine (only a known engine handler that did or
                         verified the work: validate.refetch, a crawler re-test, prune, refresh/fixer writes, the page
                         check), the owner (a dashboard / comment / CLI decision, an owner-typed SEO field),
                         housekeeping (expiry, dedupe, a retired rule: nobody did the work) or unknown (no close note,
                         the C6 sweep's "not re-detected", any other note). Autonomous completion rate =
                         engine / (engine + owner); unknown and housekeeping are shown, never split.
  intervention(rows)     open rows the owner must read (executor owner, not grouped) / all open rows.
  trends(domain, day)    7/28/90-day windows against the window before, for Google clicks and impressions
                         (gsc_daily_16m.csv + gsc_daily.csv), Bing clicks (bing_daily.csv), indexed coverage (the
                         indexation history: newest vs the entry at the window's start) and AI referrals (GA4,
                         searchdata.ai_stream). A window the data does not cover is None with "missing"; a window that
                         overlaps a Google core or spam update says so (updates.overlaps), never judged.

Never adds clicks, AI visibility and money together (CLAUDE.md estimates rule); each number stands alone.
"""
from __future__ import annotations

import csv
import re
from collections import Counter
from datetime import date, timedelta
from types import SimpleNamespace

from . import store
from .config import norm_url

WINDOWS = (7, 28, 90)
WRITES = ("live", "saved", "unverified")
FIX_FAILED = {"failed", "error", "unconfirmed"}
FIX_ROLLED_BACK = {"reverted"}
UNDO_FIXES = ("unlink", "content_revert", "seo_meta_revert")   # v19 (C28.C): undos in the fixes log, never writes
PRUNE_FAILED, PRUNE_ROLLED_BACK = {"failed", "interrupted"}, {"unpruned"}
MERGE_FAILED, MERGE_ROLLED_BACK = {"failed"}, {"unmerged", "owner_restored"}
OWNER_CLOSE = re.compile(r"via dashboard|closed by hand|owner set the seo|by owner\b|dismissed by|via issue comment|"
                         r"owner decision|approved by", re.I)
HISTORY_KEEP = 400


def _d(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _n(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _list(p) -> list[dict]:
    doc = store.read_json(p, []) or []
    return [r for r in doc if isinstance(r, dict)] if isinstance(doc, list) else []


# ---------------- writes ----------------

def verification(domain: str, since: date | None = None) -> dict:
    """{"by_kind": {kind: {live, saved, unverified, writes, rate}}, "total": {...}} from data/fixes/<domain>.json.
    rate None when there was no write."""
    from .modules.fixer import is_undone, undone_links
    by: dict[str, Counter] = {}
    backed: Counter = Counter()
    rows = _list(store.data("fixes", f"{domain}.json"))
    undone = undone_links(rows)
    for r in rows:
        res = str(r.get("result") or "")
        if res not in WRITES or (since and (_d(r.get("date")) or date.min) < since):
            continue
        # v19 (C28.C): an owner's unlink is an undo, not a write; the link it removed is rolled back (failures), so
        # neither waits to show live
        if r.get("fix") in UNDO_FIXES or is_undone(r, undone):
            continue
        by.setdefault(str(r.get("fix") or "?"), Counter())[res] += 1
        # v19 (C28.I): a write nothing will look at again (`final`) stays counted as not live; `final` says how many
        by[str(r.get("fix") or "?")]["final"] += bool(r.get("final")) and res != "live"
        backed[str(r.get("fix") or "?")] += bool(r.get("backup"))

    def row(c: Counter) -> dict:
        w = sum(c[k] for k in WRITES)
        return {**{k: c[k] for k in WRITES}, "writes": w, "rate": round(c["live"] / w, 3) if w else None,
                "final": c["final"]}

    total = sum(by.values(), Counter())
    # v18 (C27.C): how many writes of each kind carry the backup their rollback needs (outcomes.rollback)
    return {"by_kind": {k: row(c) for k, c in sorted(by.items())}, "total": row(total),
            "with_backup": {k: backed[k] for k in sorted(by)}}


# how each write kind is undone (v18, C27.C): the backup file is on the record, the command reverts it from that backup
# the fields each command needs from the record (every one must be present, else the backup is the way back)
ROLLBACK = {
    "content_tier_a": ("python -m aeo revert-content {id} --site {site}", ("id",)),        # tier_a.revert: the ta-… id
    "seo_title": ("python -m aeo decide seo_meta_revert {url}", ("url",)),
    "seo_description": ("python -m aeo decide seo_meta_revert {url}", ("url",)),
    "internal_links": ("python -m aeo unlink {url} {target} --site {site}", ("url", "target")),   # source, target
    "prune_noindex": ("python -m aeo unprune {url} --site {site}", ("url",)),
    "consolidate": ("python -m aeo unmerge {url} --site {site}", ("url",)),
}
ROLLBACK_SHOWN = 20


def rollback(rec: dict, domain: str) -> dict:
    """{"backup", "command"} for one write record: the real undo command when its kind has one and the record holds
    every field it needs, else "restore from backup <file>", else None (nothing recorded to undo it with)."""
    spec = ROLLBACK.get(str(rec.get("fix") or ""))
    backup = rec.get("backup") or None
    if spec and all(rec.get(k) for k in spec[1]):
        cmd = spec[0].format(site=domain, **{k: rec[k] for k in spec[1]})
    else:
        cmd = f"restore from backup {backup}" if backup else None
    return {"backup": backup, "command": cmd}


def rollbacks(domain: str, since: date | None = None) -> list[dict]:
    """The newest writes (saved, live, unverified) with how each is undone, newest first, at most ROLLBACK_SHOWN."""
    from .modules.fixer import is_undone, undone_links
    every = _list(store.data("fixes", f"{domain}.json"))
    undone = undone_links(every)
    # v19 (C28.C): an undo is not a write to undo, and a write already taken back offers no rollback
    rows = [r for r in every if str(r.get("result") or "") in WRITES and r.get("fix") not in UNDO_FIXES
            and not is_undone(r, undone) and not (since and (_d(r.get("date")) or date.min) < since)]
    rows.sort(key=lambda r: str(r.get("at") or r.get("date") or ""), reverse=True)
    return [{"date": str(r.get("date") or ""), "fix": str(r.get("fix") or ""), "url": str(r.get("url") or ""),
             "result": str(r.get("result")), **rollback(r, domain)} for r in rows[:ROLLBACK_SHOWN]]


def measured(domain: str) -> dict:
    """Changes impact has judged ("measured") vs still in their measuring window, from data/impact/<domain>.json:
    a write is measured only once a full window after it has passed (and outside update holds)."""
    doc = store.read_json(store.data("impact", f"{domain}.json"), {}) or {}
    c = Counter()
    for ch in doc.get("changes") or [] if isinstance(doc, dict) else []:
        if isinstance(ch, dict):
            st = str(ch.get("status") or "")
            c["measuring" if st.startswith("measuring") else "not_judged" if "not judged" in st or "held" in st
              else "measured"] += 1
    return {"measured": c["measured"], "measuring": c["measuring"], "not_judged": c["not_judged"]}


def failures(domain: str, since: date | None = None) -> dict:
    """{module: {"failed": n, "rolled_back": n, "writes": n}} for fixer, prune, consolidate, refresh."""
    from .modules.fixer import is_undone, undone_links

    def tally(rows, failed, back, writes, undone=None):
        out = Counter()
        for r in rows:
            if since and (_d(r.get("date") or r.get("day")) or date.min) < since:
                continue
            res = str(r.get("result") or "")
            if undone is not None and r.get("fix") in UNDO_FIXES:
                continue                 # v19 (C28.C): the undo itself is neither a write nor a failure
            out["failed"] += res in failed
            out["rolled_back"] += res in back or (undone is not None and res in WRITES and is_undone(r, undone))
            out["writes"] += res in writes
        return {"failed": out["failed"], "rolled_back": out["rolled_back"], "writes": out["writes"]}

    fixes = _list(store.data("fixes", f"{domain}.json"))
    out = {"fixer": tally(fixes, FIX_FAILED, FIX_ROLLED_BACK, set(WRITES) | FIX_FAILED | FIX_ROLLED_BACK,
                          undone_links(fixes)),
           "prune": tally(_list(store.data("prune", f"{domain}.json")), PRUNE_FAILED, PRUNE_ROLLED_BACK,
                          {"noindexed"} | PRUNE_FAILED | PRUNE_ROLLED_BACK),
           "consolidate": tally(_list(store.data("consolidate", f"{domain}.json")), MERGE_FAILED, MERGE_ROLLED_BACK,
                                {"merged"} | MERGE_FAILED | MERGE_ROLLED_BACK)}
    ref = store.read_json(store.data("refresh", f"{domain}.json"), {}) or {}
    items = ref.get("items", []) if isinstance(ref, dict) else []
    rc = Counter()
    for it in items if isinstance(items, list) else []:
        res = it.get("result") if isinstance(it, dict) and isinstance(it.get("result"), dict) else {}
        if not res or (since and (_d(res.get("date")) or date.min) < since):
            continue
        st = str(res.get("status") or "")
        rc["writes"] += 1
        rc["failed"] += st in ("failed", "error")
        rc["rolled_back"] += st in ("reverted", "restored")
    out["refresh"] = {"failed": rc["failed"], "rolled_back": rc["rolled_back"], "writes": rc["writes"]}
    return out


# ---------------- the queue ----------------

# closes that are queue housekeeping (expiry, dedupe, a rule retired): nobody did the work, so not in the rate
HOUSEKEEPING_CLOSE = re.compile(r"^\s*(expired:|duplicate of #|same finding as #|superseded by #|no longer an action\b|"
                                r"publish-index no longer makes the check)", re.I)
# closes written by a known engine handler that did or verified the work itself (C26.H); anything else, the C6
# sweep's "not re-detected" included (nobody knows who fixed it), is unknown
ENGINE_CLOSE = re.compile(r"\(validate\.refetch\)|^\s*re-tested (on )?\d|^\s*prune noindexed\b|"
                          r"^\s*written by the engine\b|^\s*the engine checked the page\b|"
                          r"^\s*the unserved copies are drafts now \(duplicate_draft|\bfixed live\b|\bmerged by the engine\b|"
                          r"\btier a\b.*\blive\b|\bseo_auto\b.*\blive\b", re.I)


def _who(note: str) -> str:
    if OWNER_CLOSE.search(note):
        return "owner"
    if HOUSEKEEPING_CLOSE.search(note):
        return "housekeeping"
    return "engine" if ENGINE_CLOSE.search(note) else "unknown"


def closer(r: dict) -> str:
    """engine | owner | housekeeping | other_writer | unknown: who closed a done row, from its close note (store._close
    / close_action). Engine only for closes from a known engine handler; expiry and dedupe are housekeeping. v25
    (C36.G): a sweep close carries `closed_by.attributed` when the stored saves show who changed the row's pages."""
    att = str((r.get("closed_by") or {}).get("attributed") or "")
    if att in ("engine", "other_writer"):
        return att
    ev = str(r.get("evidence") or "")
    notes = re.findall(r"done: ([^·]*)", ev)
    if r.get("closed_with"):
        # a member closed with a group's decision follows the decision's closer (the note quotes it)
        inner = [re.sub(r"^\s*closed with #\d+ on \S+\s*\(?", "", n).rstrip(") ") for n in notes]
        return _who(inner[-1]) if inner else "unknown"
    if not notes:
        return "unknown"
    return _who(notes[-1])


RATE_LABEL = "conditional: engine / (engine + owner) among attributed closes only; unknown closes are not in it"


def closures(rows: list[dict], since: date | None = None) -> dict:
    """v20 (C29.E): the conditional autonomous rate stays, labelled, beside its attribution coverage: attributed
    (engine + owner) / every close that is not housekeeping. Expiry is housekeeping, never completed work."""
    done = [r for r in rows if r.get("status") == "done" and (since is None or (_d(r.get("done")) or date.min) >= since)]
    c = Counter(closer(r) for r in done)
    decided = c["engine"] + c["owner"]
    work = decided + c["unknown"] + c["other_writer"]
    unknown_by = Counter(str((r.get("closed_by") or {}).get("module") or "not recorded (before v20)")
                         for r in done if closer(r) == "unknown")
    known = decided + c["other_writer"]
    return {"engine": c["engine"], "owner": c["owner"], "unknown": c["unknown"], "housekeeping": c["housekeeping"],
            "other_writer": c["other_writer"],
            "autonomous_rate": round(c["engine"] / decided, 3) if decided else None, "autonomous_rate_label": RATE_LABEL,
            "attributed": known, "attribution_coverage": round(known / work, 3) if work else None,
            "attribution_label": f"{known} of {work} non-housekeeping closes say who did the work",
            "recorded_closer": sum(1 for r in done if r.get("closed_by")),
            "unknown_by_module": dict(unknown_by.most_common())}


def _fix_rows(domain: str) -> list[dict]:
    """This engine's fix records whose save landed (live, saved or unverified)."""
    rows = store.read_json(store.data("fixes", f"{domain}.json"), []) or []
    return [f for f in rows if isinstance(f, dict) and f.get("result") in ("live", "saved", "unverified")]


ATTRIBUTE_DAYS = 7     # v27 (C38.B): rows closed this many days back that still name no closer are looked at again
# v27 (C38.B): site-level rows (no page named) whose work a verified engine write of these kinds on the site did:
# index:utility_in_sitemap is the ask whose utility pages prune noindexes (why "utility"); index:concentrate asks to
# merge or noindex the weakest pages, and is the engine's only when those writes account for the rate's rise
# (_concentrate_explained: prune runs on exactly the sites under 50% indexed, so a write alone proves nothing)
SITE_KINDS = {"index:concentrate": ("prune", "consolidate"), "index:utility_in_sitemap": ("prune_utility",)}


def _site_writes(domain: str, kinds: tuple[str, ...]) -> list[tuple[date, str]]:
    """(day, what) of this engine's verified site-level writes: prune noindexes the live re-check confirmed
    ("noindexed"), merges that stayed live ("merged")."""
    from .modules import consolidate, prune
    out = []
    if "prune" in kinds or "prune_utility" in kinds:
        for r in prune.records(domain):
            d = _d(str((r or {}).get("date") or "")[:10]) if isinstance(r, dict) else None
            if d and r.get("result") == "noindexed" and ("prune" in kinds or r.get("why") == "utility"):
                out.append((d, f"prune noindex of {r.get('url')}"))
    if "consolidate" in kinds:
        for r in consolidate.records(domain):
            d = _d(str((r or {}).get("date") or "")[:10]) if isinstance(r, dict) else None
            if d and r.get("result") == "merged":
                out.append((d, f"merge into {(r.get('keeper') or {}).get('url')}"))
    return sorted(out)


def _index_counts(domain: str, on: date) -> tuple[int, int] | None:
    """(indexed, total) of the newest indexation history row dated on or before `on`, else None."""
    rows = [h for h in store.read_json(store.data("indexation", "history", f"{domain}.json"), []) or []
            if isinstance(h, dict) and (_d(str(h.get("date") or "")) or date.max) <= on]
    if not rows:
        return None
    h = max(rows, key=lambda x: str(x.get("date")))
    try:
        return int(h["indexed"]), int(h["total"])
    except (KeyError, TypeError, ValueError):
        return None


def _concentrate_explained(r: dict, domain: str, since: date, closed: date, writes: int) -> bool:
    """v27 review (C38.B): the index-ratio rise of an index:concentrate close is the engine's only when the indexable
    denominator fell by at least the `writes` pages it noindexed or merged and removing them alone (none of them
    indexed) gives at least the rate at the close. Counts at the raise: the row's own "N/M indexed" evidence, else the
    history row on its raise day; at the close: the history row on or before the close day. Missing: False."""
    m = re.search(r"(\d+)/(\d+) indexed", str(r.get("evidence") or ""))
    before = (int(m.group(1)), int(m.group(2))) if m else _index_counts(domain, since)
    after = _index_counts(domain, closed)
    if not before or not after or not writes or before[1] - writes <= 0 or after[1] <= 0:
        return False
    if before[1] - after[1] < writes:
        return False
    return after[0] / after[1] <= before[0] / (before[1] - writes) + 1e-9


def _engine_touches(domain: str) -> dict[str, list]:
    """norm URL -> (day, UTC time or None) of every save this engine may have made to the page: the fixer, refresh
    and merge records (coord._derived), prune's records, and every "sent" line of the write journal (it may have
    landed). A page's modified date within a day of one of these is never another writer's (conservative)."""
    from . import coord, journal
    from .modules import prune
    from .modules.crawler import SAVE_OPS
    out: dict[str, list] = {}

    def add(url, d, t=None):
        if url and d:
            out.setdefault(norm_url(str(url)), []).append((d, t))
    for r in coord._derived(domain):
        if r.get("kind") == "edit":
            add(r.get("url"), _d(str(r.get("day") or "")[:10]))
    for r in prune.records(domain):
        if isinstance(r, dict):
            add(r.get("url"), _d(str(r.get("date") or "")[:10]))
    for r in journal.entries(domain, None):     # every retained event: the window reaches back to the row's raise
        if r.get("phase") == "sent" and r.get("op") in SAVE_OPS:
            t = prune._utc(r.get("at"))
            add(r.get("url"), t.date() if t else None, t)
    return out


def _own_dates(domain: str) -> dict[str, object]:
    """norm URL -> the UTC modified date of each post or page in the corpus cache (aeo/corpus.py), the front page
    left out: only for these is a sitemap lastmod the page's own modified date. /blog, a posts-listing front page and
    archives carry the newest post's date in Yoast and Rank Math sitemaps."""
    from . import corpus
    from .modules.prune import _utc
    doc = corpus.load(domain) or {}
    home = norm_url(f"https://{domain}/")
    out = {}
    for e in (doc.get("posts") or {}).values():
        link = str((e or {}).get("link") or "") if isinstance(e, dict) else ""
        t = _utc(e.get("modified_gmt")) if link else None
        if t is not None and norm_url(link) != home:
            out[norm_url(link)] = t
    return out


def _lastmod_writer(site, urls: list[str], since: date, until: date, touches: dict, own: dict | None = None) -> str:
    """v27 (C38.B): who else changed the row's pages, from stored evidence only: the sitemap lastmod the crawler
    recorded for the page (data/crawl lastmod_checked: WordPress's modified date when the page was last fetched).
    A lastmod strictly between the day the row was raised and the day it closed, with no save of this engine
    within a day of it, is another writer's change. A later lastmod hides what happened in the window: nothing.
    v27 review: only for a post or page whose own modified date in the corpus cache (`own`, _own_dates) is that
    lastmod, to the second; the front page, the posts page and archives stay unknown."""
    from .modules.prune import _utc
    lastmods = (store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}).get("lastmod_checked") or {}
    own = _own_dates(site.domain) if own is None else own
    for u in urls:
        t = _utc(lastmods.get(norm_url(u)))
        if t is None or not since < t.date() < until:
            continue
        if own.get(norm_url(u)) is None or own[norm_url(u)].replace(microsecond=0) != t.replace(microsecond=0):
            continue
        if any(abs((d - t.date()).days) <= 1 for d, _ in touches.get(norm_url(u), ())):
            continue
        return f"WordPress modified {t.isoformat(timespec='minutes')} (sitemap lastmod) on {u}; no save of this engine explains it"
    return ""


def attribute_sweeps(cfg, day: date) -> int:
    """v25 (C36.G): who changed the pages of the rows the C6 sweep closed today. The sweep knows only that a module no
    longer finds the row; the stored saves (prune.engine_saves: this engine's records in data/fixes, prune and
    consolidate, and the sibling engines' published saves when the run's coordination is up) say who wrote to the
    row's pages between the day it was raised and the close: this engine with the row's own kind (routing.kind_of)
    is "engine", any other writer's save is "other_writer" (named), else the close stays unknown. Written onto
    `closed_by` ("attributed", "by"); nothing else of the row changes. Returns how many were attributed.
    v27 (C38.B): also closes a closer module gave without saying who did the work (indexation, publish-index:
    closer() "unknown"), rows closed in the last ATTRIBUTE_DAYS days still unattributed (each judged up to its own
    close day), site-level rows from the engine's verified prune and merge records (SITE_KINDS), and another writer
    from the sitemap lastmod the crawler stored (_lastmod_writer). No request is made; nothing found stays unknown."""
    with store.LOCK:        # v27 review: the actions file is read and saved without another thread's write between
        return _attribute(cfg, day)


def _attribute(cfg, day: date) -> int:
    from .modules.prune import engine_saves, page_saves
    from .priority import row_urls
    from .routing import kind_of
    rows = store.actions()
    sites = {s.domain: s for s in getattr(cfg, "sites", [])}
    saves: dict[str, dict] = {}
    fixes: dict[str, list[dict]] = {}
    touches: dict[str, dict] = {}
    own: dict[str, dict] = {}
    oldest = day - timedelta(days=ATTRIBUTE_DAYS)
    n = 0
    for r in rows:
        cb = r.get("closed_by") or {}
        closed = _d(str(r.get("done") or ""))
        if (r.get("status") != "done" or closed is None or not oldest <= closed <= day or cb.get("attributed")
                or r.get("site") not in sites or r.get("closed_with")):
            continue
        if cb.get("how") != "sweep" and not (cb.get("how") == "closer" and closer(r) == "unknown"):
            continue
        site = sites[r["site"]]
        if site.domain not in saves:
            try:
                saves[site.domain] = engine_saves(site.domain)[0]
            except Exception:  # noqa: BLE001 - unreadable records attribute nothing
                saves[site.domain] = {}
        urls, _ = row_urls(r, site)
        since = _d(r.get("added")) or date.min
        hits = sorted({s for u in urls for s in page_saves(saves[site.domain], u) if since <= s.day <= closed},
                      key=lambda s: (s.day, s.who, s.what))
        kind = kind_of(r)
        mine = [s for s in hits if s.who == "this engine" and kind and s.what == kind]
        if not mine and kind == "internal_links":   # a link's save is on its source post; the row names the target
            keys = {norm_url(u) for u in urls}
            mine = [SimpleNamespace(day=d) for f in fixes.setdefault(site.domain, _fix_rows(site.domain))
                    if f.get("fix") == kind and norm_url(str(f.get("target") or "")) in keys
                    and (d := _d(f.get("date"))) and since <= d <= closed]
        other = [s for s in hits if s.who != "this engine"]
        site_kinds = SITE_KINDS.get(str(r.get("source") or "")) if not urls else None
        if mine:
            cb.update(attributed="engine", by=f"this engine's {kind} on {mine[-1].day}")
        elif other:
            cb.update(attributed="other_writer", by="; ".join(s.label() for s in other[-3:]))
        elif (site_kinds and (done_ := [w for w in _site_writes(site.domain, site_kinds) if since <= w[0] <= closed])
              and (r.get("source") != "index:concentrate" or _concentrate_explained(r, site.domain, since, closed, len(done_)))):
            cb.update(attributed="engine", by=f"this engine's {done_[-1][1]} on {done_[-1][0]}")
        else:
            if site.domain not in touches:
                try:
                    touches[site.domain] = _engine_touches(site.domain)
                except Exception:  # noqa: BLE001 - without this engine's saves no change can be called another's
                    touches[site.domain] = None
            if site.domain not in own:
                try:
                    own[site.domain] = _own_dates(site.domain)
                except Exception:  # noqa: BLE001 - no corpus: no page's own date is known
                    own[site.domain] = {}
            who = (_lastmod_writer(site, urls, since, closed, touches[site.domain], own[site.domain])
                   if touches[site.domain] is not None else "")
            if not who:
                continue
            cb.update(attributed="other_writer", by=who)
        r["closed_by"] = cb
        n += 1
    if n:
        store.save_actions(rows)
    return n


def _retries(since: date | None) -> int:
    """Slot runs that needed a second or later attempt (data/runs/<day>-<slot>.json `attempt`), in the window."""
    n = 0
    d = store.data("runs")
    for p in d.glob("*.json") if d.is_dir() else []:
        day = _d(p.name[:10])
        if day is None or (since is not None and day < since):
            continue
        rec = store.read_json(p, {}) or {}
        if isinstance(rec, dict) and isinstance(rec.get("attempt"), int) and rec["attempt"] > 1:
            n += rec["attempt"] - 1
    return n


def funnel(rows: list[dict], since: date | None = None) -> dict:
    """v20 (C29.E): the full denominator of the engine's work in a window. discovered: rows added; eligible: of
    those, rows the engine may complete on its own (an AUTO_* execution); verified_autonomous: closes a known engine
    handler did or verified; manual: owner closes; unknown: closes nobody can attribute (the C6 sweep's "not
    re-detected" among them); expired and housekeeping: closes where nobody did the work (never completed work);
    monitored / blocked / human: rows still open in each execution; retries: slot attempts after the first."""
    from .execution import AUTO, BLOCKED, HUMAN, MONITOR
    inwin = lambda v: since is None or (_d(v) or date.min) >= since   # noqa: E731
    added = [r for r in rows if inwin(r.get("added"))]
    done = [r for r in rows if r.get("status") == "done" and inwin(r.get("done"))]
    open_rows = [r for r in rows if r.get("status") != "done"]
    who = Counter(closer(r) for r in done)
    expired = sum(1 for r in done if closer(r) == "housekeeping" and re.search(r"done: expired:", str(r.get("evidence") or "")))
    return {"discovered": len(added),
            "eligible": sum(1 for r in added if r.get("execution") in AUTO),
            "verified_autonomous": who["engine"], "manual": who["owner"], "unknown": who["unknown"],
            "expired": expired, "housekeeping": who["housekeeping"] - expired,
            "monitored": sum(1 for r in open_rows if r.get("execution") == MONITOR),
            "blocked": sum(1 for r in open_rows if r.get("execution") == BLOCKED),
            "human_open": sum(1 for r in open_rows if r.get("execution") == HUMAN),
            "retries": _retries(since)}


def intervention(rows: list[dict]) -> dict:
    open_rows = [r for r in rows if r.get("status") != "done"]
    owner = sum(1 for r in open_rows if r.get("executor") == "owner" and not r.get("grouped_into"))
    unrouted = sum(1 for r in open_rows if not r.get("executor"))
    return {"open": len(open_rows), "owner": owner, "unrouted": unrouted,
            "rate": round(owner / len(open_rows), 3) if open_rows else None}


def history_path():
    return store.data("outcomes", "history.json")


def snapshot(day: date, rows: list[dict] | None = None) -> dict:
    """Upsert today's queue numbers into data/outcomes/history.json (one entry a day, HISTORY_KEEP kept): the
    intervention rate over time starts the day this runs; earlier days are missing, never rebuilt."""
    rows = rows if rows is not None else [r for r in store.actions() if isinstance(r, dict)]
    from .execution import counts
    entry = {"day": str(day), **intervention(rows), "by_execution": counts(rows)["by_execution"],
             "closed_7d": closures(rows, day - timedelta(days=6))}
    with store.LOCK:
        hist = store.read_json(history_path(), []) or []
        hist = [h for h in hist if isinstance(h, dict) and h.get("day") != str(day)] + [entry]
        hist.sort(key=lambda h: h["day"])
        store.write_json(history_path(), hist[-HISTORY_KEEP:])
    return entry


def history() -> list[dict]:
    doc = store.read_json(history_path(), []) or []
    return [h for h in doc if isinstance(h, dict)] if isinstance(doc, list) else []


# ---------------- 7 / 28 / 90-day windows ----------------

def _csv(p) -> list[dict]:
    try:
        with open(p, encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))
    except (OSError, UnicodeError, csv.Error):
        return []


def _series(domain: str) -> dict[str, dict]:
    """metric -> {"by_day": {date: value}, "start": date | None, "end": date | None} (covered days, both ends)."""
    from .measurement import count
    from .searchdata import ai_stream, folder, is_ai_row
    f = folder(domain)
    out: dict[str, dict] = {}
    g: dict[str, tuple[float, float]] = {}
    for name in ("gsc_daily_16m.csv", "gsc_daily.csv"):         # the newer file wins a day both hold
        for r in _csv(f / name):
            if _d(r.get("date")):
                g[str(r["date"])[:10]] = (count(r.get("clicks")), count(r.get("impressions")))
    if g:
        days = sorted(g)
        for i, key in enumerate(("google_clicks", "google_impressions")):
            out[key] = {"by_day": {d: v[i] for d, v in g.items() if v[i] is not None}, "start": _d(days[0]), "end": _d(days[-1])}
    b = {str(r["date"])[:10]: n for r in _csv(f / "bing_daily.csv")
         if _d(r.get("date")) and (n := count(r.get("clicks"))) is not None}
    if b:
        days = sorted(b)
        out["bing_clicks"] = {"by_day": b, "start": _d(days[0]), "end": _d(days[-1])}
    rows, cov = ai_stream(domain)
    if cov.get("source"):
        a: Counter = Counter()
        bounded = cov.get("basis") in ("the GA4 pulls' covered days", "the GA4 pull's window")
        for r in rows:
            if is_ai_row(r):
                n = count(r.get("sessions"))
                if not _d(r.get("date")) or n is None:
                    bounded = False
                else:
                    a[str(r["date"])[:10]] += n
        out["ai_referrals"] = {"by_day": dict(a), "start": _d(cov.get("start")), "end": _d(cov.get("end")),
                               "bounded": bounded, "coverage": cov}
    return out


def _sum(s: dict, a: date, b: date) -> float:
    lo, hi = str(a), str(b)
    return sum(v for d, v in s["by_day"].items() if lo <= d <= hi)


def _indexed(domain: str) -> list[tuple[date, int, int]]:
    from .measurement import count
    out = {}
    for h in _list(store.data("indexation", "history", f"{domain}.json")):
        d = _d(h.get("inspected"))
        indexed, total = count(h.get("indexed")), count(h.get("total"))
        if d and total and indexed is not None and indexed <= total:
            out[d] = (d, indexed, total)
    return sorted(out.values())


def trends(domain: str, day: date, *, series=None, inspections=None) -> dict:
    """metric -> {str(window): {"last", "prior", "change", "span", "held" | "missing"}}."""
    from .measurement import ga4_status
    from .modules import updates
    series = _series(domain) if series is None else series
    ai_status, _ = ga4_status(domain, (series.get("ai_referrals") or {}).get("coverage") or {}, day)
    out: dict[str, dict] = {}
    for metric in ("google_clicks", "google_impressions", "bing_clicks", "ai_referrals"):
        s = series.get(metric)
        out[metric] = {}
        for n in WINDOWS:
            if metric == "ai_referrals" and ai_status is not None:
                out[metric][str(n)] = {"missing": "GA4 coverage is " + ai_status}
                continue
            if not s or not s["start"] or not s["end"]:
                out[metric][str(n)] = {"missing": "no data file"}
                continue
            end = s["end"]
            max_age = {"ai_referrals": 3, "bing_clicks": 3}.get(metric, 5)
            if (day - end).days > max_age or end > day:
                out[metric][str(n)] = {"missing": f"reporting period ending {end} is stale or not yet observed"}
                continue
            a, pa = end - timedelta(days=n - 1), end - timedelta(days=2 * n - 1)
            if pa < s["start"]:
                out[metric][str(n)] = {"missing": f"data starts {s['start']}: {2 * n} days needed to {end}"}
                continue
            if metric == "ai_referrals":
                complete = s["bounded"]
            else:
                complete = all(str(pa + timedelta(days=i)) in s["by_day"] for i in range(2 * n))
            if not complete:
                out[metric][str(n)] = {"missing": "missing days or unverified reporting coverage"}
                continue
            last, prior = _sum(s, a, end), _sum(s, pa, a - timedelta(days=1))
            rec = {"last": last, "prior": prior, "change": round((last - prior) / prior, 3) if prior else None,
                   "span": [str(a), str(end)]}
            ov = updates.overlaps(pa, end)
            if ov:
                rec["held"] = "overlaps " + ", ".join(str(u.get("name") or u.get("id")) for u in ov[:2]) + ": not judged"
            out[metric][str(n)] = rec
    ix = [r for r in (_indexed(domain) if inspections is None else inspections) if r[0] <= day]
    out["indexed"] = {}
    for n in WINDOWS:
        if not ix:
            out["indexed"][str(n)] = {"missing": "no indexation history"}
            continue
        newest = ix[-1]
        if (day - newest[0]).days > 7:
            out["indexed"][str(n)] = {"missing": f"inspection snapshot ending {newest[0]} is stale"}
            continue
        cut = newest[0] - timedelta(days=n)
        before = [e for e in ix if e[0] <= cut and abs(e[2] - newest[2]) / newest[2] <= 0.05]
        if not before:
            out["indexed"][str(n)] = {"missing": "no earlier snapshot with comparable sitemap inventory"}
            continue
        old = before[-1]
        out["indexed"][str(n)] = {"last": newest[1], "prior": old[1], "total": newest[2],
                                  "change": newest[1] - old[1], "span": [str(old[0]), str(newest[0])]}
    return out


def site(domain: str, rows: list[dict], day: date) -> dict:
    from . import limits
    from .measurement import coverage
    mine = [r for r in rows if r.get("site") == domain]
    series, inspections = _series(domain), _indexed(domain)
    comparisons = trends(domain, day, series=series, inspections=inspections)
    return {"verification": verification(domain), "verification_28d": verification(domain, day - timedelta(days=27)),
            "failures": failures(domain), "closures_28d": closures(mine, day - timedelta(days=27)),
            "funnel_28d": funnel(mine, day - timedelta(days=27)),
            "closures_all": closures(mine), "intervention": intervention(mine), "trends": comparisons,
            "measurement_coverage": coverage(domain, day, series, inspections, comparisons),
            "measured": measured(domain), "rollbacks": rollbacks(domain, day - timedelta(days=27)),
            "write_safety": limits.report(domain)}


def portfolio(domains: list[str], rows: list[dict], day: date) -> dict:
    sites = {d: site(d, rows, day) for d in domains}
    tot = Counter()
    for s in sites.values():
        for k in WRITES + ("final",):
            tot[k] += s["verification"]["total"].get(k, 0)
    w = sum(tot[k] for k in WRITES)
    fails = Counter()
    for s in sites.values():
        for m in s["failures"].values():
            fails["failed"] += m["failed"]
            fails["rolled_back"] += m["rolled_back"]
    return {"day": str(day), "sites": sites,
            "verification": {**{k: tot[k] for k in WRITES}, "writes": w, "rate": round(tot["live"] / w, 3) if w else None,
                             "final": tot["final"]},
            "failures": dict(fails), "closures_28d": closures(rows, day - timedelta(days=27)),
            "funnel_28d": funnel(rows, day - timedelta(days=27)), "funnel_all": funnel(rows),
            "closures_all": closures(rows), "intervention": intervention(rows), "history": history()[-90:]}


def weekly_line(domain: str, rows: list[dict], day: date) -> str:
    """One line for the weekly report (numbers, no adjectives)."""
    s = site(domain, rows, day)
    v, c, i = s["verification_28d"]["total"], s["closures_28d"], s["intervention"]
    f = s["failures"]
    rate = "n/a" if v["rate"] is None else f"{v['rate']:.0%}"
    auto = "n/a" if c["autonomous_rate"] is None else f"{c['autonomous_rate']:.0%}"
    cov = "n/a" if c["attribution_coverage"] is None else f"{c['attribution_coverage']:.0%}"
    return (f"Engine, 28 days: fixes seen live {v['live']}/{v['writes']} ({rate}), {v['saved']} saved not yet seen; "
            f"failed {sum(m['failed'] for m in f.values())}, rolled back {sum(m['rolled_back'] for m in f.values())}; "
            f"closed by the engine {c['engine']}, by the owner {c['owner']} ({auto} of attributed closes), "
            f"{c['unknown']} closed with no known closer (attribution {cov}); "
            f"owner rows open {i['owner']} of {i['open']}")
