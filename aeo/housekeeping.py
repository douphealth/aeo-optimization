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
DAY_IN_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})")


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
    if any(out.values()):
        log(f"housekeeping: deleted {out['fix_plans']} fix plans older than {FIX_PLANS_KEEP_DAYS} days, "
            f"{out['snapshots']} opportunity snapshots older than {SNAPSHOT_KEEP_DAYS} days")
    return out
