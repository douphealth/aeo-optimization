"""The write journal (engine v20, docs/engine-contracts.md C29.D): one line per WordPress mutation, written by aeo/wp.py
at the write boundary, before the request ("sent") and after it ("done" or "failed").

Why: the modules' own records (data/fixes, data/prune, data/consolidate, ...) reach the repository only when the run's
commit is pushed. A push that fails after WordPress saved left the site changed and the engine without a record of it.
The journal is a file of its own per run (data/journal/<day>-<run>.jsonl, never edited by another run, so it never
conflicts on a rebase), and the workflow keeps it in the Actions cache when the push fails and puts it back first
on the next run (.github/workflows/aeo-autopilot.yml), so a write is never forgotten.

`recent(domain, post_id)` is what a writer reads before it writes again: a "sent" with no "done" means the save may
have landed. Every write kind also checks the live post itself before it writes (C29.D lists each one), so a lost
record never causes a second write; the journal is the evidence when it would have.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime, timedelta, timezone

from . import store

KEEP_DAYS = 30
_lock = threading.Lock()


class JournalError(OSError):
    """A line the write needs ("sent") could not be stored: the write is not sent (v21, C30.B: fail closed)."""


def op_id(op: str, domain: str, kind: str, post_id, what) -> str:
    """A stable id of one intended mutation: the same change to the same post has the same id in every run and every
    retry (the request id `req` is new each time). `what` is what the write sets (the new content's hash, the
    status, the fields), never a timestamp."""
    raw = json.dumps([op, domain, kind, str(post_id), what], sort_keys=True, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def run_id() -> str:
    rid = os.environ.get("GITHUB_RUN_ID")
    if rid:
        return f"{rid}-{os.environ.get('GITHUB_RUN_ATTEMPT', '1')}"
    return f"local-{os.getpid()}"


def _dir():
    return store.data("journal")


def path(day: str | None = None):
    day = day or datetime.now(timezone.utc).date().isoformat()
    return _dir() / f"{day}-{run_id()}.jsonl"


def record(op: str, domain: str, phase: str, required: bool = False, **fields) -> dict:
    """Append one line. With `required` (the "sent" line before a request) a line that cannot be stored raises
    JournalError, so the request is never sent without its record (v21, C30.B); otherwise it never raises (an outcome
    line that cannot be written leaves the "sent" line unfinished, which reads as "may have landed"), and the failure
    is printed."""
    now = datetime.now(timezone.utc)
    row = {"at": now.isoformat(timespec="seconds").replace("+00:00", "Z"), "run": run_id(), "op": op,
           "domain": domain, "phase": phase, **{k: v for k, v in fields.items() if v not in (None, "")}}
    try:
        with _lock:
            p = path(now.date().isoformat())
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, sort_keys=True) + "\n")
    except OSError as exc:
        print(f"[journal] not written ({type(exc).__name__}): {op} {domain} {fields.get('post_id')}", flush=True)
        if required:
            raise JournalError(f"journal line not stored ({type(exc).__name__}): {op} {domain} "
                               f"{fields.get('post_id')}: nothing sent") from None
    return row


def entries(domain: str | None = None, days: int = KEEP_DAYS) -> list[dict]:
    d = _dir()
    if not d.exists():
        return []
    oldest = (datetime.now(timezone.utc).date() - timedelta(days=days)).isoformat()
    out = []
    for p in sorted(d.glob("*.jsonl")):
        if p.name[:10] < oldest:
            continue
        for row in store.read_jsonl(p):
            if isinstance(row, dict) and (domain is None or row.get("domain") == domain):
                out.append(row)
    return out


def recent(domain: str, post_id, days: int = 7) -> list[dict]:
    """This site's journal lines for one post in the last `days` days, oldest first."""
    pid = str(post_id)
    return [r for r in entries(domain, days) if str(r.get("post_id")) == pid]


def unfinished(domain: str | None = None, days: int = 7) -> list[dict]:
    """"sent" lines with no "done", "failed" or "skipped" line of the same request: the save may or may not have
    landed ("unknown", a timeout the live re-read could not settle, stays here too)."""
    rows = entries(domain, days)
    closed = {r.get("req") for r in rows if r.get("phase") in ("done", "failed", "skipped")}
    return [r for r in rows if r.get("phase") == "sent" and r.get("req") not in closed]


def prune(days: int = KEEP_DAYS) -> int:
    """Delete journal files older than `days` (housekeeping)."""
    d = _dir()
    if not d.exists():
        return 0
    oldest = (datetime.now(timezone.utc).date() - timedelta(days=days)).isoformat()
    n = 0
    for p in d.glob("*.jsonl"):
        if p.name[:10] < oldest:
            p.unlink(missing_ok=True)
            n += 1
    return n
