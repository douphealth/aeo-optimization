"""Owner restrictions can narrow existing WP permissions, never expand them."""
import json
import re
from threading import Lock
from urllib.parse import urlsplit

from . import journal, store

_reservation = Lock()


def path():
    return store.path("control", "growth.json")


def validate(item):
    if not isinstance(item, dict) or set(item) - {"limit", "exclude"}:
        raise ValueError("Expected limit and exclude")
    n, paths = item.get("limit"), item.get("exclude", [])
    if n is not None and (type(n) is not int or not 0 <= n <= 1000):
        raise ValueError("Daily WP request limit must be 0–1000 or null")
    if not isinstance(paths, list) or len(paths) > 50 or any(
            not isinstance(p, str) or not p.startswith("/") or len(p) > 240 or "?" in p or "#" in p for p in paths):
        raise ValueError("Use up to 50 URL path prefixes")
    return {"limit": n, "exclude": list(dict.fromkeys(paths))}


def read():
    if not path().exists():
        return {}
    raw = json.loads(path().read_text(encoding="utf-8"))
    return {d: validate(v) for d, v in raw.items()}


def apply(domain, note, sites):
    if domain != "*" and domain not in sites:
        raise ValueError("Unknown scope")
    rules = read()
    rules[domain] = validate(json.loads(note))
    store.write_json(path(), rules)


# Hard ceilings; the existing owner rules can only narrow these.
SITE_REQUESTS_24H = 3
SITE_REQUESTS_7D = 8
BATCH_REQUESTS = 2


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)


def _sent_rows():
    from datetime import datetime, timezone
    observed = _now()
    out = []
    for row in journal.entries(days=7):
        if row.get("phase") != "sent" or row.get("restore"):
            continue
        at = datetime.fromisoformat(row.get("at", ""))
        if at.tzinfo is None or at > observed:
            raise ValueError("unverifiable request timestamp")
        out.append((at.astimezone(timezone.utc), row))
    return observed, out


def _decision(domain, urls, need=1, *, op="", op_id="", kind="", post_id=None):
    """The same admission policy is used by compound plans and the last request gate."""
    from datetime import timedelta
    from urllib.parse import unquote
    if type(need) is not int or not 1 <= need <= BATCH_REQUESTS:
        return "batch", f"Bulk or multi-request batch held (maximum {BATCH_REQUESTS}); review one target at a time"
    try:
        rules = read()
        now, all_rows = _sent_rows()
        for scope in ("*", domain):
            rule = rules.get(scope)
            if not rule:
                continue
            for p in [unquote(urlsplit(u or "").path) for u in urls] if rule["exclude"] else []:
                if not p.strip("/") or any(p.casefold().startswith(x.casefold()) for x in rule["exclude"]):
                    return "owner_policy", "Excluded or unresolved URL"
            if rule["limit"] is not None and sum(1 for at, r in all_rows if at.date() == now.date()
                                                  and (scope == "*" or r.get("domain") == domain)) + need > rule["limit"]:
                return "owner_policy", "Daily WP request limit reached"
        recent = [(at, row) for at, row in all_rows
                  if row.get("domain") == domain and at > now - timedelta(days=7)]
        daily = [row for at, row in recent if at > now - timedelta(hours=24)]
        if op_id and any(r.get("op_id") == op_id for _, r in recent):
            return "duplicate", "This exact change was already attempted within seven days; review the live state"
        if op == "save" and post_id and any(r.get("op") == "save" and r.get("kind") == kind
                                          and str(r.get("post_id")) == str(post_id) for r in daily):
            return "post_cooldown", "Another content change was attempted on this post in the last 24 hours"
        if len(daily) + need > SITE_REQUESTS_24H:
            return "site_24h", f"Site safety budget reached ({SITE_REQUESTS_24H} requests per rolling 24 hours)"
        if len(recent) + need > SITE_REQUESTS_7D:
            return "site_7d", f"Site safety budget reached ({SITE_REQUESTS_7D} requests per rolling seven days)"
    except (OSError, ValueError, TypeError, AttributeError, journal.JournalError):
        return "budget_unknown", "Cannot verify the WordPress write budget or journal; nothing sent"
    return "", ""


def refusal(domain, urls, need=1):
    """Why a plan cannot start. Checks the complete batch before the first change."""
    return _decision(domain, urls, need)[1]


def free_slots(domain) -> dict:
    """v25 (C36.A): how many more WordPress requests the site may send now under every ceiling (the rolling 24 h and
    7 day budgets, the owner's daily limits for the site and for "*"), read before any planning so a site with none
    reads nothing for writes. Returns {"free": n, "code": the binding ceiling ("" when n > 0), "frees_at": ISO time
    the first slot frees (UTC; None when n > 0 or unknown), "frees_on": its day}. Reads only the journal and the owner's
    rules; never widens a ceiling: the save still asks _decision inside its reservation. An unreadable journal or rule
    file is 0 free ("budget_unknown"), as _decision holds then."""
    from datetime import timedelta
    try:
        rules = read()
        now, all_rows = _sent_rows()
        recent = sorted(at for at, row in all_rows if row.get("domain") == domain and at > now - timedelta(days=7))
        daily = [at for at in recent if at > now - timedelta(hours=24)]
        limits_ = [("site_24h", SITE_REQUESTS_24H - len(daily),
                    daily[len(daily) - SITE_REQUESTS_24H] + timedelta(hours=24) if len(daily) >= SITE_REQUESTS_24H else None),
                   ("site_7d", SITE_REQUESTS_7D - len(recent),
                    recent[len(recent) - SITE_REQUESTS_7D] + timedelta(days=7) if len(recent) >= SITE_REQUESTS_7D else None)]
        for scope in ("*", domain):
            rule = rules.get(scope) or {}
            if rule.get("limit") is not None:
                if int(rule["limit"]) <= 0:       # the owner's 0: nothing frees until the owner changes it
                    limits_.append(("owner_limit_0", 0, None))
                    continue
                used = sum(1 for at, r in all_rows if at.date() == now.date() and (scope == "*" or r.get("domain") == domain))
                nxt = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
                limits_.append(("owner_policy", rule["limit"] - used, nxt if rule["limit"] - used <= 0 else None))
        shared = _shared_rows(domain, now)
        if shared == "unknown":
            return {"free": 0, "code": "shared_budget_unknown", "frees_at": None, "frees_on": None}
        if shared is not None:            # the cross-worker quota other AEO runners spend too (reserve_shared)
            sday = [at for at in shared if at > now - timedelta(hours=24)]
            limits_ += [("site_24h", SITE_REQUESTS_24H - len(sday),
                         sday[len(sday) - SITE_REQUESTS_24H] + timedelta(hours=24) if len(sday) >= SITE_REQUESTS_24H else None),
                        ("site_7d", SITE_REQUESTS_7D - len(shared),
                         shared[len(shared) - SITE_REQUESTS_7D] + timedelta(days=7) if len(shared) >= SITE_REQUESTS_7D else None)]
    except (OSError, ValueError, TypeError, AttributeError, KeyError, journal.JournalError):
        return {"free": 0, "code": "budget_unknown", "frees_at": None, "frees_on": None}
    free = max(0, min(n for _, n, _ in limits_))
    if free:
        return {"free": free, "code": "", "frees_at": None, "frees_on": None}
    full = [(code, at) for code, n, at in limits_ if n <= 0]
    at = max((a for _, a in full if a is not None), default=None)
    code = next(c for c, a in full if a == at) if at is not None else full[0][0]
    return {"free": 0, "code": code, "frees_at": at.isoformat(timespec="seconds") if at else None,
            "frees_on": str(at.date()) if at else None}


_SHARED_MEMO: dict = {}
SHARED_MEMO_SECONDS = 60


def _shared_rows(domain, now):
    """Sorted reservation times of the shared site quota in the last 7 days, read from the store the page fence uses,
    when one is configured (sharedlocks.settings); None when none is configured, or under observe when it cannot be
    read (the journal's ceilings then hold, as limits.reserve does); "unknown" under enforce when it cannot be read.
    Memoized for SHARED_MEMO_SECONDS per site (free_slots is asked before every planned write)."""
    import time
    from datetime import datetime, timedelta
    from . import sharedlocks
    url, token = sharedlocks.settings()
    if not url:
        return None
    hit = _SHARED_MEMO.get((url, domain))
    if hit and time.monotonic() - hit[0] < SHARED_MEMO_SECONDS:
        return hit[1]
    try:
        doc, _ = sharedlocks.store_from(url, token).read(quota_path(domain))
        if not isinstance(doc, dict) or doc.get("schema") != QUOTA_SCHEMA:
            raise ValueError("unreadable shared quota")
        got = sorted(at for at in (datetime.fromisoformat(i["at"]) for i in doc.get("reservations") or [])
                     if now - timedelta(days=7) < at <= now)
    except Exception:  # noqa: BLE001 - transport, schema and parse failures alike
        got = "unknown" if sharedlocks.mode() == "enforce" else None
    _SHARED_MEMO[(url, domain)] = (time.monotonic(), got)
    return got


QUOTA_SCHEMA = "aeo-write-quota/1"


def quota_path(domain):
    """Separate from ACE/Index Engine's <host>/<URL hash>.json lease keys."""
    host = domain.lower().removeprefix("www.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,253}", host):
        raise ValueError("unrecognized quota domain")
    return f"aeo-write-quota/{host}.json"


def reserve_shared(store, domain, req, sleep=None):
    """Conservative atomic quota on the same store as the page fence, even across independent journals.

    No automatic initialization: a missing record can mean loss or cleanup. Only an authorized, measured
    bootstrap can install an empty record. Each reserved slot is spent even if the request later fails.
    """
    from datetime import datetime, timedelta
    from .wp import SafetyHold
    from . import sharedlocks
    try:
        key = quota_path(domain)
        if not re.fullmatch(r"[0-9a-f]{12}", req):
            raise ValueError("invalid reservation identity")
        for _ in sharedlocks.cas_attempts(sleep):
            doc, version = store.read(key)
            # v27: the clock is read after the record, every attempt: a reservation another process stamped between
            # this call's start and its read is not "in the future" (it held as shared_budget_unknown before).
            now = _now()
            if (not isinstance(doc, dict) or doc.get("schema") != QUOTA_SCHEMA
                    or not isinstance(doc.get("reservations"), list) or version is None):
                raise ValueError("uninitialized or unreadable shared site quota")
            active = []
            seen = set()
            for item in doc["reservations"]:
                at = datetime.fromisoformat(item["at"])
                rid = item["id"]
                if at.tzinfo is None or at > now or not re.fullmatch(r"[0-9a-f]{12}", rid) or rid in seen:
                    raise ValueError("invalid shared quota reservation")
                seen.add(rid)
                if at > now - timedelta(days=7):
                    active.append((at, item))
            if req in seen:
                raise ValueError("reservation identity already used")
            if sum(at > now - timedelta(hours=24) for at, _ in active) >= SITE_REQUESTS_24H:
                raise SafetyHold("site_24h", f"Shared site budget reached ({SITE_REQUESTS_24H} requests per rolling 24 hours)")
            if len(active) >= SITE_REQUESTS_7D:
                raise SafetyHold("site_7d", f"Shared site budget reached ({SITE_REQUESTS_7D} requests per rolling seven days)")
            reservations = [item for _, item in active] + [{"id": req, "at": now.isoformat()}]
            if store.write(key, {"schema": QUOTA_SCHEMA, "reservations": reservations}, version):
                return
        raise ValueError("shared quota compare-and-swap not confirmed")
    except SafetyHold:
        raise
    except Exception as exc:
        # Store transport failures, malformed and absent records, and unknown CAS outcomes all hold.
        raise SafetyHold("shared_budget_unknown", "Cannot confirm the AEO shared site quota; nothing sent") from exc


def reserve(op, domain, url, restoring, assert_fence=None, shared_store=None, **fields):
    """Serialize safety checks and the durable send marker inside a runner.

    GitHub's shared job queue serializes AEO runs. The ACE fence protects individual pages across
    engines. Neither is represented as a global budget for other engines or independent ledgers.
    """
    from .wp import SafetyHold
    with _reservation:
        if not restoring:
            code, why = _decision(domain, [url], op=op, op_id=fields.get("op_id", ""),
                                  kind=fields.get("kind", ""), post_id=fields.get("post_id"))
            if why:
                raise SafetyHold(code, why)
        if assert_fence is not None:
            assert_fence()
        if not restoring and shared_store is not None:
            reserve_shared(shared_store, domain, fields.get("req"))
            # Recheck ownership after the remote quota reservation, just before the local send marker.
            assert_fence()
        journal.record(op, domain, "sent", required=True, url=url, **fields)


def report(domain):
    """Separate holds and request attempts; a missing or damaged ledger never asserts zero."""
    from collections import Counter
    from datetime import datetime, timedelta
    try:
        now = _now()
        rows = journal.entries(domain, days=7)
        if not rows:
            return {"coverage": "unmeasured", "attempts_7d": None, "holds_7d": None}
        window = []
        for r in rows:
            at = datetime.fromisoformat(r.get("at", ""))
            if at.tzinfo is None or at > now:
                raise ValueError("unverifiable request timestamp")
            if at > now - timedelta(days=7):
                window.append(r)
        if not window:
            return {"coverage": "unmeasured", "attempts_7d": None, "holds_7d": None}
    except (OSError, ValueError, TypeError, AttributeError, journal.JournalError):
        return {"coverage": "unavailable", "attempts_7d": None, "holds_7d": None}
    holds = Counter(str(r["hold"]) for r in window if r.get("hold")
                    and r.get("phase") in ("conflict", "deferred", "refused"))
    return {"coverage": "available", "attempts_7d": sum(r.get("phase") == "sent" and not r.get("restore", False)
                                                        for r in window),
            "holds_7d": dict(sorted(holds.items()))}
