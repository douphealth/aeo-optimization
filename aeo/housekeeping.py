"""Per-run artefacts that nothing reads, deleted after their keep window (docs/engine-contracts.md C13.D).

Only files no module, the dashboard (aeo/site.py) or the control API (functions/) reads are listed here, each with the
reason it is safe; tests/test_v6_ops.py checks the source for other readers. Everything a module reads for baselines,
history or the next run stays. Git keeps every deleted version in history, so this trims the working tree and the
files each run scans, not what a clone downloads.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from . import store

FIX_PLANS_KEEP_DAYS = 30        # data/fixes/plans/<domain>-<day>.json: the fixer's validated action plan of one run;
                                # written by fixer.run, read by nothing (the dashboard's "plans" are data/plan/)
SNAPSHOT_KEEP_DAYS = 63         # data/search/<domain>/snapshots/<day>.json: opportunities reads only the newest one at
SNAPSHOT_MIN_AGE = 21           # least 21 days old (opportunities._snapshot); that one is always kept
# data/runs/checkpoints/<day>-<slot>.json (cli._checkpoint_path): a slot's run so far, read only by the next attempt
# of that slot on that day. A leftover (the last attempt was stopped) is deleted once the slot's attempts are used up
# (data/runs/attempts/<day>-<slot>.json n >= wake.MAX_TRIES) or its day has passed.
DAY_IN_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})")
# data/prepared/<domain>/*.json and data/research/<domain>/*.json (execute.py, v17): a handler's findings for open rows,
# read by the dashboard (site._prepared_items), by the next run of the same handler and by crawler.close_desired_drops
# (sitemap-drops.json) only while their rows are open. v19 (C28.L): a report every row of which (the execution
# records naming it) is closed for REPORT_KEEP_DAYS, and itself that old, is deleted; one no record names is kept.
REPORT_KEEP_DAYS = 30


def _day(name: str) -> date | None:
    m = DAY_IN_NAME.search(name)
    try:
        return date.fromisoformat(m.group(1)) if m else None
    except ValueError:
        return None


def run(day: date, log=print) -> dict:
    """Delete what is past its window. Returns {"fix_plans": n, "snapshots": n}."""
    out = {"fix_plans": 0, "snapshots": 0}
    plans = store.data("fixes", "plans")
    if plans.is_dir():
        cutoff = day - timedelta(days=FIX_PLANS_KEEP_DAYS)
        for p in sorted(plans.glob("*.json")):
            d = _day(p.name)
            if d and d < cutoff:
                p.unlink()
                out["fix_plans"] += 1
    search = store.data("search")
    for folder in sorted(search.glob("*/snapshots")) if search.is_dir() else []:
        dated = sorted((d, p) for p in folder.glob("*.json") if (d := _day(p.stem)) and p.stem == str(d))
        read = [p for d, p in dated if d <= day - timedelta(days=SNAPSHOT_MIN_AGE)]
        keep = read[-1] if read else None          # the one opportunities reads today
        for d, p in dated:
            if d < day - timedelta(days=SNAPSHOT_KEEP_DAYS) and p != keep:
                p.unlink()
                out["snapshots"] += 1
    gone = 0
    from .wake import MAX_TRIES
    for p in sorted(store.data("runs", "checkpoints").glob("*.json")):
        d = _day(p.name)
        tries = (store.read_json(store.data("runs", "attempts", p.name), {}) or {}).get("n", 0)
        if d is None or d < day or (isinstance(tries, int) and tries >= MAX_TRIES):
            p.unlink()
            gone += 1
    if gone:
        out["checkpoints"] = gone
        log(f"housekeeping: deleted {gone} slot checkpoint(s) whose day passed or whose attempts are used up")
    from . import journal
    old_journal = journal.prune()              # v20 (C29.D): write-journal files past their 30 days
    if old_journal:
        out["journal"] = old_journal
        log(f"housekeeping: deleted {old_journal} write-journal file(s) older than {journal.KEEP_DAYS} days")
    reports = closed_reports(day)
    if reports:
        out["reports"] = reports
        log(f"housekeeping: deleted {reports} prepared/research report(s) whose rows closed over {REPORT_KEEP_DAYS} days ago")
    if out["fix_plans"] or out["snapshots"]:
        log(f"housekeeping: deleted {out['fix_plans']} fix plans older than {FIX_PLANS_KEEP_DAYS} days, "
            f"{out['snapshots']} opportunity snapshots older than {SNAPSHOT_KEEP_DAYS} days")
    return out


def closed_reports(day: date) -> int:
    """Delete prepared and research reports whose rows are all closed (done) since before day - REPORT_KEEP_DAYS and
    whose own `updated` day is that old. The rows naming a report are the execution records (data/execution/<domain>.json,
    row id -> {"prepared": path}); a row the tracker or its archive no longer knows, or one still open, keeps it."""
    from . import execution, priority
    cutoff = str(day - timedelta(days=REPORT_KEEP_DAYS))
    rows = {r.get("id"): r for r in priority.history() if isinstance(r, dict)}
    gone = 0
    for folder in ("prepared", "research"):
        base = store.data(folder)
        for site_dir in sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []:
            names: dict[str, list] = {}
            for rid, rec in execution.results(site_dir.name).items():
                if isinstance(rec, dict) and rec.get("prepared"):
                    names.setdefault(str(rec["prepared"]), []).append(rid)
            for p in sorted(site_dir.glob("*.json")):
                ids = names.get(f"data/{folder}/{site_dir.name}/{p.name}") or []
                doc = store.read_json(p, {}) or {}
                updated = str(doc.get("updated") or "") if isinstance(doc, dict) else ""
                if not ids or not updated or updated >= cutoff:
                    continue
                owners = [rows.get(int(i)) if str(i).isdigit() else None for i in ids]
                if all(r is not None and r.get("status") == "done" and str(r.get("done") or "9999") < cutoff for r in owners):
                    p.unlink()
                    gone += 1
    return gone
