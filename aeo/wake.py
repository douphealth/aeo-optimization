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
MAX_TRIES = 2                                      # a timed-out run leaves no record: at most two attempts a slot


def slot_due(hour: int, done, tries) -> str | None:
    """The slot due at local `hour`: the morning chain once from 05:00, then publish-to-index once from 15:00 (after
    the morning ran or used up its attempts). `done(slot)` and `tries(slot)` read today's records."""
    if hour >= 5 and not done("morning") and tries("morning") < MAX_TRIES:
        return "morning"
    if hour >= 15 and not done("afternoon") and tries("afternoon") < MAX_TRIES and (
            done("morning") or tries("morning") >= MAX_TRIES):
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
        return (runs / f"{day}-{slot}.json").exists()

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
