"""`python -m aeo locks-check` (engine v22, docs/engine-contracts.md C32.B): whether the shared write lock could move from
observe to enforce, with the evidence. Read-only: it reads the lock store (one record GET, and on a file:// store the
lock files themselves), the write journal and the siblings list; it never writes a lock, never changes the mode (the
owner's repository variable AEO_SHARED_LOCKS) and never sets a secret. The report goes to data/connections.json
`locks_check`, which the dashboard's Autopilot workspace shows.

Verdicts (one): "off" (the owner switched the lock off) | "not configured" (no AEO_LOCKS_URL, or a github:// store
without its token) | "store unreachable" | "not ready" (observe evidence short: sharedlocks.readiness gaps, own leftover
locks, unresolved journal outcomes) | "ready for enforce (the owner's switch)" | "enforcing".
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

from . import journal, sharedlocks, store

PROBE_KEY = "_probe/aeo-locks-check.json"     # read only: a missing record is a reachable store


def _probe(lock_store) -> tuple[bool | None, str]:
    """(reachable, detail): True when the store answered a read (a missing record counts), False when it raised,
    None when there is no store to ask."""
    if lock_store is None:
        return None, "no store configured"
    try:
        lock_store.read(PROBE_KEY)
        return True, "answered a read"
    except Exception as exc:  # noqa: BLE001 - any failure is "unreachable", reported, never raised
        return False, f"lock store unreachable: {type(exc).__name__}"


def own_stale(lock_store, rows: list[dict], now: datetime | None = None) -> dict:
    """This engine's locks left behind (a release that failed): live holders by ENGINE in the store when it can be
    listed (file://), and the journal's notes of a write refused by the engine's own lock. Outside a run every live
    holder of this engine is a leftover: enforce would refuse the engine's own next write to that page."""
    now = now or datetime.now(timezone.utc)
    held: list[dict] = []
    listed = False
    root = getattr(lock_store, "root", None)
    if root is not None:
        listed = True
        for p in sorted(root.rglob("*.json")) if root.exists() else []:
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for h in (rec.get("holders") or []) if isinstance(rec, dict) else []:
                try:
                    live = datetime.fromisoformat(str(h.get("expires")).replace("Z", "+00:00")) > now
                except ValueError:
                    live = False
                if live and h.get("engine") == sharedlocks.ENGINE:
                    held.append({"url": rec.get("url"), "expires": h.get("expires"), "token": h.get("token")})
    notes = [n for r in rows for n in (r.get("lock_notes") or []) if isinstance(n, dict)
             and str(n.get("why") or "").startswith(f"locked by {sharedlocks.ENGINE} ")]
    notes += [r for r in rows if r.get("phase") in ("refused", "deferred")
              and f"locked by {sharedlocks.ENGINE} " in str(r.get("why") or "")]
    return {"listed": listed, "live": held, "journal_notes": len(notes)}


def check(lock_store=None, rows: list[dict] | None = None, probe: bool = True, today: date | None = None) -> dict:
    url, token = sharedlocks.settings()
    current = sharedlocks.mode()
    damaged = ""
    try:          # v23 review: a damaged journal is a reason this report names, never a crash (the write gate holds)
        rows = journal.entries(days=sharedlocks.READY_DAYS) if rows is None else rows
        open_outcomes = [{"domain": r.get("domain"), "op_id": r.get("op_id"), "at": r.get("at"), "url": r.get("url")}
                         for r in journal.unfinished(days=None)]
        dead = journal.dead_letters()
    except (journal.JournalError, OSError) as exc:
        damaged, rows, open_outcomes, dead = str(exc), [] if rows is None else rows, [], []
    ready = sharedlocks.readiness(rows, url, token, current)
    if lock_store is None and url and probe:
        try:
            lock_store = sharedlocks.store_from(url, token)
        except ValueError as exc:
            lock_store = None
            ready["gaps"].append(str(exc))
    reachable, detail = _probe(lock_store) if probe else (None, "not checked (--no-probe)")
    stale = own_stale(lock_store, rows)
    refusals = [{"phase": r.get("phase"), "at": r.get("at"), "domain": r.get("domain"), "why": str(r.get("why") or "")[:160]}
                for r in rows if r.get("phase") in ("refused", "deferred")]
    if current == "off":
        verdict = "off"
    elif not ready["configured"]:
        verdict = "not configured"
    elif reachable is False:
        verdict = "store unreachable"
    elif current == "enforce":
        verdict = "enforcing"
    elif (ready["ready"] and reachable and not stale["live"] and not stale["journal_notes"] and not dead and not open_outcomes
          and not damaged):
        verdict = "ready for enforce (the owner's switch)"
    else:
        verdict = "not ready"
    why = list(ready["gaps"])
    if damaged:
        why.append(f"write journal damaged ({damaged}): new writes are held until it reads")
    if reachable is None and ready["configured"]:
        why.append("store reachability not checked")
    if stale["live"]:
        why.append(f"{len(stale['live'])} lock(s) of this engine left in the store")
    if stale["journal_notes"]:
        why.append(f"{stale['journal_notes']} write(s) met this engine's own leftover lock")
    if open_outcomes:
        why.append(f"{len(open_outcomes)} unresolved write outcome(s); reconcile before enforcement")
    if dead:
        why.append(f"{len(dead)} write(s) with an outcome unresolved over {journal.DEAD_LETTER_RUNS} runs")
    from . import ownership
    return {"checked": str(today or date.today()), "mode": current, "verdict": verdict, "why": why,
            "configured": ready["configured"], "store": (url.split("@")[0] if url else ""),
            "reachable": reachable, "reach_detail": detail, "days": sharedlocks.READY_DAYS,
            "writes": ready["writes"], "locked_writes": ready["locked_writes"], "needed_locked_writes": sharedlocks.READY_MIN_WRITES,
            "would_block": ready["would_block"], "conflicts": ready["conflicts"], "refusals": refusals[-20:],
            "own_stale": stale, "open_outcomes": len(open_outcomes), "dead_letters": len(dead), "journal_damage": damaged,
            "siblings": ownership.siblings()}


def line(r: dict) -> str:
    head = f"Shared write lock: {r['mode']}; {r['verdict']}"
    tail = f"; {r['locked_writes']}/{r['needed_locked_writes']} locked writes in {r['days']} days, {len(r['refusals'])} refusals"
    return head + tail + (" (" + "; ".join(r["why"][:4]) + ")" if r["why"] else "")


def main(argv: list[str]) -> int:
    probe = "--no-probe" not in argv
    rep = check(probe=probe)
    path = store.data("connections.json")
    with store.LOCK:
        doc = store.read_json(path, {}) or {}
        if not isinstance(doc, dict):
            doc = {}
        doc["locks_check"] = rep
        store.write_json(path, doc)
    print(line(rep))
    return 0
