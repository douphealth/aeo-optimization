"""Which autopilot slot is due, decided from the run records alone.

Standard library only: the tick workflow (.github/workflows/aeo-tick.yml) runs `python -m aeo.wake` on a bare runner,
without installing the engine, and starts the autopilot only when something is due. cli.resolve_slot uses the same
rule, so the two can never disagree.
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

SLOT_HOURS = (("morning", 5), ("afternoon", 15))   # local hour from which each slot is due (site.AUTO_SLOTS mirrors it)
MAX_TRIES = 2                                      # at most two attempts a slot: a timed-out run, or one with failed steps


def failures(steps) -> list[dict]:
    """Steps or sites that raised (the CLI's run_step marks them `failed`); expected conditions are not failures.
    [{"step", "site" ("" for the whole step), "error"}]."""
    out = []
    for step, res in (steps or {}).items() if isinstance(steps, dict) else ():
        if not isinstance(res, dict):
            continue
        if res.get("failed"):
            out.append({"step": step, "site": "", "error": str(res.get("error", ""))[:300]})
        for site, r in res.items():
            if isinstance(r, dict) and r.get("failed"):
                out.append({"step": step, "site": site, "error": str(r.get("error", ""))[:300]})
    return out


def record_done(rec) -> bool:
    """A slot's run record counts as done only when no step or site in it failed (v13). A record with failures is
    taken up again by the next wake-up while attempts remain (slot_due), which re-runs only what failed; after the
    last attempt the attempt counter, not this, ends the slot for the day."""
    if not isinstance(rec, dict):
        return False
    errors = rec.get("errors")
    if not isinstance(errors, list):     # a record written before "errors" existed: derive them from the steps
        errors = failures(rec.get("steps"))
    return not errors


def slot_due(hour: int, done, tries, ran=()) -> str | None:
    """The slot due at local `hour`: the morning chain once from 05:00, then publish-to-index once from 15:00 (after
    the morning ran or used up its attempts). `done(slot)` (a record without failures, record_done) and `tries(slot)`
    read today's records. A slot whose record has failures is due again until MAX_TRIES attempts were made. `ran`:
    slots this job already ran (cli._autopilot), never offered twice in one job; a morning that ran in this job and
    failed lets the afternoon follow, and the next wake-up retries the morning. Deliberate: the afternoon is
    publish-to-index, which needs the morning to have run, not to have succeeded; GitHub fires few wake-ups, so
    waiting for the morning's retry could cost the afternoon for the whole day. A morning that failed in an earlier
    job, with an attempt left, goes first at the next wake-up and the afternoon follows it."""
    if hour >= 5 and "morning" not in ran and not done("morning") and tries("morning") < MAX_TRIES:
        return "morning"
    if hour >= 15 and "afternoon" not in ran and not done("afternoon") and tries("afternoon") < MAX_TRIES and (
            done("morning") or tries("morning") >= MAX_TRIES or "morning" in ran):
        return "afternoon"
    return None


def _timezone(home: Path) -> str:
    """sites.yaml's `timezone:` line, read without a YAML parser (this runs before any install)."""
    try:
        text = (home / "sites.yaml").read_text(encoding="utf-8")
    except OSError:
        return "UTC"
    m = re.search(r"^timezone:\s*['\"]?([\w/+-]+)", text, re.M)
    return m.group(1) if m else "UTC"


def due_now(home: Path, now: datetime | None = None) -> tuple[str | None, str]:
    """(slot due now or None, local day) for the repository at `home`."""
    zone = ZoneInfo(_timezone(home))
    local = (now or datetime.now(ZoneInfo("UTC"))).astimezone(zone)
    day: date = local.date()
    runs = home / "data" / "runs"

    def done(slot):
        try:
            return record_done(json.loads((runs / f"{day}-{slot}.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return False

    def tries(slot):
        try:
            return int(json.loads((runs / "attempts" / f"{day}-{slot}.json").read_text(encoding="utf-8")).get("n", 0))
        except (OSError, ValueError, AttributeError):
            return 0

    return slot_due(local.hour, done, tries), str(day)


def main() -> int:
    home = Path(os.environ.get("AEO_HOME") or ".")
    slot, day = due_now(home)
    print(f"due={slot or 'none'}")
    print(f"day={day}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"due={slot or 'none'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
