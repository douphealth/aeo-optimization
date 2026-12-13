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


# phases that end a request: "superseded" (v22) is a settled line whose post changed since, so whether the save
# landed cannot be told; nothing is ever sent again for it
CLOSING = ("done", "failed", "skipped", "superseded")
DEAD_LETTER_RUNS = 3      # v22 (C32.B): an outcome unresolved on this many runs becomes one owner row


def unfinished(domain: str | None = None, days: int = 7) -> list[dict]:
    """"sent" lines with no "done", "failed" or "skipped" line of the same request: the save may or may not have
    landed ("unknown", a timeout the live re-read could not settle, stays here too)."""
    rows = entries(domain, days)
    closed = {r.get("req") for r in rows if r.get("phase") in CLOSING}
    return [r for r in rows if r.get("phase") == "sent" and r.get("req") not in closed]


def pending(domain: str, post_id=None, kind: str | None = None, rows: list[dict] | None = None,
            other_runs: bool = True) -> list[dict]:
    """v22 (C32.B): "sent" lines of this site (of earlier runs with `other_runs`) whose outcome is still open over the
    whole kept journal (KEEP_DAYS, not unfinished()'s 7 days: an old unknown is never forgotten by age)."""
    rows = entries(domain, KEEP_DAYS) if rows is None else rows
    closed = {r.get("req") for r in rows if r.get("phase") in CLOSING}
    me = run_id()
    return [r for r in rows if r.get("phase") == "sent" and r.get("req") not in closed
            and r.get("domain") == domain and not (other_runs and r.get("run") == me)
            and (post_id is None or str(r.get("post_id")) == str(post_id))
            and (kind is None or r.get("kind") == kind)]


def settle_from(line: dict, raw: str | None) -> tuple[str, str]:
    """(phase, why) for an open "sent" line from the post's content as WordPress holds it now; phase "" when the
    copy cannot settle it (the post is gone or unreadable, or the line names no content revision: an SEO field
    write). The post holds the change: done. It still holds the copy the write was made against, a run later:
    failed (the save did not land). Anything else: superseded (changed since; whether it landed cannot be told)."""
    from .sharedlocks import revision
    after, before = line.get("rev_after"), line.get("rev_before")
    if raw is None or not after:
        return "", ("the post could not be read" if raw is None else "the line names no content revision to compare")
    now = revision(raw)
    if now == after:
        return "done", "the live post holds the change (settled on a later run, nothing sent again)"
    if before and now == before:
        return "failed", "the live post still holds the copy before the change a run later: the save did not land"
    return "superseded", "the post changed since; whether the save landed cannot be told (nothing sent again)"


def settle(line: dict, phase: str, why: str) -> dict:
    """Close an open line with the outcome read from the live post (same `req`, so unfinished() drops it)."""
    keep = {k: line.get(k) for k in ("req", "op_id", "kind", "post_id", "url")}
    return record(str(line.get("op") or ""), str(line.get("domain") or ""), phase, settled=True,
                  settles_run=line.get("run"), why=why, **keep)


def note_unresolved(line: dict, why: str, rows: list[dict] | None = None) -> bool:
    """Record once per run that an open line was looked at and could not be settled (phase "unresolved", not a
    closing phase). True when a line was written."""
    rows = entries(line.get("domain"), KEEP_DAYS) if rows is None else rows
    me = run_id()
    if any(r.get("phase") == "unresolved" and r.get("req") == line.get("req") and r.get("run") == me for r in rows):
        return False
    record(str(line.get("op") or ""), str(line.get("domain") or ""), "unresolved", req=line.get("req"),
           op_id=line.get("op_id"), kind=line.get("kind"), post_id=line.get("post_id"), url=line.get("url"),
           why=why[:200])
    return True


def dead_letters(domain: str | None = None, rows: list[dict] | None = None) -> list[dict]:
    """Open lines that DEAD_LETTER_RUNS or more runs looked at without settling: {line, runs, last_why}."""
    rows = entries(domain, KEEP_DAYS) if rows is None else rows
    closed = {r.get("req") for r in rows if r.get("phase") in CLOSING}
    seen: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("phase") == "unresolved":
            seen.setdefault(str(r.get("req")), []).append(r)
    out = []
    for r in rows:
        if r.get("phase") != "sent" or r.get("req") in closed:
            continue
        checks = seen.get(str(r.get("req")), [])
        runs = sorted({str(c.get("run")) for c in checks})
        if len(runs) >= DEAD_LETTER_RUNS:
            out.append({"line": r, "runs": runs, "last_why": str(checks[-1].get("why") or "")})
    return out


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
