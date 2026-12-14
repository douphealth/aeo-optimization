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
                if required:
                    f.flush()
                    os.fsync(f.fileno())
    except OSError as exc:
        print(f"[journal] not written ({type(exc).__name__}): {op} {domain} {fields.get('post_id')}", flush=True)
        if required:
            raise JournalError(f"journal line not stored ({type(exc).__name__}): {op} {domain} "
                               f"{fields.get('post_id')}: nothing sent") from None
    return row


# Per-file cache: old run files are immutable. Never interpret a damaged or unreadable
# write journal as an empty one. Cache invalidation includes inode, size and nanosecond mtime.
_file_cache = {}


def _read_rows(p) -> list[dict]:
    st = p.stat()
    stamp = (st.st_ino, st.st_size, st.st_mtime_ns)
    cached = _file_cache.get(p)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    rows = []
    for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("not a JSON object")
        except ValueError as exc:
            raise JournalError(f"unreadable journal data/journal/{p.name}:{n}") from exc
        rows.append(row)
    _file_cache[p] = (stamp, rows)
    return rows


def entries(domain: str | None = None, days: int | None = KEEP_DAYS) -> list[dict]:
    """Recent events for telemetry, or every retained event with days=None for safety."""
    d = _dir()
    if not d.exists():
        return []
    oldest = (datetime.now(timezone.utc).date() - timedelta(days=days)).isoformat() if days is not None else None
    out = []
    with _lock:
        paths = sorted(d.glob("*.jsonl"))
        for p in paths:
            if oldest is not None and p.name[:10] < oldest:
                continue
            for row in _read_rows(p):
                if domain is None or row.get("domain") == domain:
                    out.append(dict(row))
    return out


def damage() -> str:
    """"" when every retained journal file reads, else where it does not ("unreadable journal data/journal/<file>:<line>").
    For reporters (doctor, locks-check, planners): they name the place to the owner and carry on, while the write gate
    (wp.WordPress._journal_gate) keeps failing closed on the same error: nothing new is sent (v23 review)."""
    try:
        entries(None, None)
    except JournalError as exc:
        return str(exc)
    except (OSError, ValueError) as exc:
        return f"unreadable journal ({type(exc).__name__})"
    return ""


def recent(domain: str, post_id, days: int = 7) -> list[dict]:
    """This site's journal lines for one post in the last `days` days, oldest first."""
    pid = str(post_id)
    return [r for r in entries(domain, days) if str(r.get("post_id")) == pid]


# phases that end a request: "superseded" (v22) is a settled line whose post changed since, so whether the save
# landed cannot be told; nothing is ever sent again for it
CLOSING = ("done", "failed", "skipped", "superseded")
DEAD_LETTER_RUNS = 3      # v22 (C32.B): an outcome unresolved on this many runs becomes one owner row


def unfinished(domain: str | None = None, days: int | None = 7) -> list[dict]:
    """"sent" lines with no "done", "failed" or "skipped" line of the same request: the save may or may not have
    landed ("unknown", a timeout the live re-read could not settle, stays here too)."""
    rows = entries(domain, days)
    closed = {r.get("req") for r in rows if r.get("phase") in CLOSING}
    return [r for r in rows if r.get("phase") == "sent" and r.get("req") not in closed]


def pending(domain: str, post_id=None, kind: str | None = None, rows: list[dict] | None = None,
            other_runs: bool = True) -> list[dict]:
    """v22 (C32.B): "sent" lines of this site (of earlier runs with `other_runs`) whose outcome is still open over the
    whole retained journal (not a rolling window: unresolved requests never expire)."""
    rows = entries(domain, None) if rows is None else rows
    closed = {r.get("req") for r in rows if r.get("phase") in CLOSING}
    me = run_id()
    return [r for r in rows if r.get("phase") == "sent" and r.get("req") not in closed
            and r.get("domain") == domain and not (other_runs and r.get("run") == me)
            and (post_id is None or str(r.get("post_id")) == str(post_id))
            and (kind is None or r.get("kind") == kind)]


def field_norm(key: str, v):
    """A field's setting as the write's own read-back compares it (v22 review 2): Yoast deletes a robots value equal to
    its default, so unset, "" and "0" are one setting; Rank Math's robots list in any order, None as no list; text
    with WordPress's whitespace folding."""
    if key.startswith("_yoast_wpseo_meta-robots"):
        return "" if v in (None, "", "0", 0) else str(v).strip()
    if key == "rank_math_robots":
        items = v if isinstance(v, (list, tuple)) else ([] if v in (None, "") else [v])
        return sorted({str(x).strip() for x in items if str(x).strip()})
    if isinstance(v, (list, tuple)):
        return sorted(" ".join(str(x).split()) for x in v)
    return " ".join(str(v if v is not None else "").split())


def expect_hash(values: dict) -> str:
    """v22 review (C32.B): what a field write sets, as a short hash stored on its "sent" line (never the text itself),
    so a later run can settle a lost answer from the field; each value normalised as its plugin stores it
    (field_norm), so the hash of what was sent and of what landed agree."""
    raw = json.dumps({str(k): field_norm(str(k), v) for k, v in values.items()}, sort_keys=True)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def rolled_back(line: dict, rows: list[dict] | None) -> bool:
    """The engine's own restore of the same post finished after the line in the same run: whatever the save did, the
    engine undid it (a later run must not call that save "failed")."""
    if not rows:
        return False
    at, run = str(line.get("at") or ""), line.get("run")
    return any(r.get("phase") == "done" and r.get("restore") and r.get("run") == run and str(r.get("at") or "") >= at
               and str(r.get("post_id")) == str(line.get("post_id")) and r.get("kind") == line.get("kind")
               and r.get("req") != line.get("req") for r in rows)


def settle_from(line: dict, raw: str | None, rows: list[dict] | None = None) -> tuple[str, str]:
    """(phase, why) for an open "sent" content save from the post's content as WordPress holds it now; phase "" when
    the copy cannot settle it (the post is gone or unreadable, or the line names no content revision: a field write,
    settled by settle_field instead). The post holds the change: done. It still holds the copy the write was made
    against, a run later: failed (the save did not land), unless the engine's own restore undid it in that run
    (superseded). Anything else: superseded (changed since; whether it landed cannot be told)."""
    from .sharedlocks import revision
    after, before = line.get("rev_after"), line.get("rev_before")
    if raw is None or not after:
        return "", ("the post could not be read" if raw is None else "the line names no content revision to compare")
    now = revision(raw)
    if now == after:
        return "done", "the live post holds the change (settled on a later run, nothing sent again)"
    if rolled_back(line, rows):
        return "superseded", "the engine's own restore undid this save in the same run (nothing sent again)"
    if before and now == before:
        return "failed", "the live post still holds the copy before the change a run later: the save did not land"
    return "superseded", "the post changed since; whether the save landed cannot be told (nothing sent again)"


def settle_field(line: dict, now: dict | None) -> tuple[str, str]:
    """(phase, why) for an open field write (status, SEO fields, robots field, redirect entry) from the value read now
    (`now`: {name: value} of the names the line's `expect_keys` lists; None when unreadable). It holds what the line
    set (`expect`): done. Else superseded: the field differs now, so the write did not land or something changed it
    since; it is never sent again and the next write reads the field itself."""
    want = line.get("expect")
    if not want:
        return "", "the line names no expected value"
    if now is None:
        return "", "the field could not be read"
    if expect_hash(now) == want:
        return "done", "the live field holds the change (settled on a later run, nothing sent again)"
    return "superseded", "the live field holds another value; nothing sent again"


def owner_settled(domain: str) -> set[str]:
    """Request ids whose dead-letter row (doctor, key "journal dead-letter <req>") is closed: the owner looked and
    settled that one send, so its line no longer holds writes. Keyed by the request id, never the op id (v22 review
    2): an op id is stable across runs for the same change, so a closed row keyed by it would settle every later lost
    answer of that change without anyone looking."""
    out = set()
    for r in store.actions():
        key = str(r.get("key") or "")
        if r.get("status") == "done" and r.get("site") == domain and key.startswith("journal dead-letter "):
            out.add(key.rsplit(" ", 1)[-1])
    return out


def owner_settle(req: str, by: str = "owner") -> int:
    """`aeo decide journal settle <request id>` (control): the open line of that one send is settled "superseded" by
    the owner (nothing sent again) and its dead-letter row closes. Returns the number of lines settled."""
    n = 0
    for line in [r for r in unfinished(None, None) if str(r.get("req") or "") == req]:
        settle(line, "superseded", f"settled by {by}: the owner checked the live post")
        n += 1
    for r in store.actions():
        if r.get("status") != "done" and str(r.get("key") or "") == f"journal dead-letter {req}":
            store.close_action(r["id"], None, f"settled by {by} (aeo decide journal settle {req})")
    return n


def settle(line: dict, phase: str, why: str) -> dict:
    """Close an open line with the outcome read from the live post (same `req`, so unfinished() drops it)."""
    keep = {k: line.get(k) for k in ("req", "op_id", "kind", "post_id", "url")}
    return record(str(line.get("op") or ""), str(line.get("domain") or ""), phase, required=True, settled=True,
                  settles_run=line.get("run"), why=why, **keep)


def note_unresolved(line: dict, why: str, rows: list[dict] | None = None) -> bool:
    """Record once per run that an open line was looked at and could not be settled (phase "unresolved", not a
    closing phase). True when a line was written."""
    rows = entries(line.get("domain"), None) if rows is None else rows
    me = run_id()
    if any(r.get("phase") == "unresolved" and r.get("req") == line.get("req") and r.get("run") == me for r in rows):
        return False
    record(str(line.get("op") or ""), str(line.get("domain") or ""), "unresolved", req=line.get("req"),
           op_id=line.get("op_id"), kind=line.get("kind"), post_id=line.get("post_id"), url=line.get("url"),
           why=why[:200])
    return True


def dead_letters(domain: str | None = None, rows: list[dict] | None = None) -> list[dict]:
    """Open lines that DEAD_LETTER_RUNS or more runs looked at without settling: {line, runs, last_why}."""
    rows = entries(domain, None) if rows is None else rows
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
    """Prune only a settled prefix. Preserve the earliest unresolved send and all subsequent evidence."""
    d = _dir()
    if not d.exists():
        return 0
    oldest = (datetime.now(timezone.utc).date() - timedelta(days=days)).isoformat()
    with _lock:
        paths = sorted(d.glob("*.jsonl"))
        try:
            by_file = {p: _read_rows(p) for p in paths}
        except (OSError, ValueError) as exc:
            print(f"[journal] retention held: {type(exc).__name__}", flush=True)
            return 0
        closed = {r.get("req") for rows in by_file.values() for r in rows if r.get("phase") in CLOSING and r.get("req")}
        for p, rows in by_file.items():
            if any(r.get("phase") == "sent" and (not r.get("req") or r["req"] not in closed) for r in rows):
                oldest = min(oldest, p.name[:10])
        # Preserve terminal evidence for any sends kept in the retained suffix, even if file dates disagree.
        retained = {r.get("req") for p, rows in by_file.items() if p.name[:10] >= oldest
                    for r in rows if r.get("phase") == "sent" and r.get("req")}
        n = 0
        for p, rows in by_file.items():
            if p.name[:10] < oldest and not any(r.get("req") in retained for r in rows):
                p.unlink(missing_ok=True)
                _file_cache.pop(p, None)
                n += 1
        return n
