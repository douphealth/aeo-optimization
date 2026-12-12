"""Owner restrictions can narrow existing WP permissions, never expand them."""
import json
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


def refusal(domain, urls, need=1):
    """Why the owner's limits do not allow `need` more requests today that change these pages of `domain`, or "". Counts
    every "sent" journal line of the UTC day, ambiguous sends included and rollbacks left out; unreadable rules refuse.
    An edit of several requests (a merge) asks for all of them before its first one, so it never stops half way."""
    from datetime import datetime, timezone
    from urllib.parse import unquote
    if not path().exists():
        return ""
    try:
        rules = read()
        today = datetime.now(timezone.utc).date().isoformat()
        rows = [r for r in journal.entries(days=1) if r.get("phase") == "sent"
                and str(r.get("at", "")).startswith(today) and not r.get("restore")]
        for scope in ("*", domain):
            rule = rules.get(scope)
            if not rule:
                continue
            for p in [unquote(urlsplit(u or "").path) for u in urls] if rule["exclude"] else []:
                if not p.strip("/") or any(p.casefold().startswith(x.casefold()) for x in rule["exclude"]):
                    return "Excluded or unresolved URL"
            if rule["limit"] is not None and sum(1 for r in rows if scope == "*" or r.get("domain") == domain) + need > rule["limit"]:
                return "Daily WP request limit reached"
    except Exception:
        return "Cannot verify owner limits"
    return ""


def reserve(op, domain, url, restoring, **fields):
    """Check both day budgets inside the journal reservation. Workflow concurrency serializes runs. Only an explicit
    rollback (sharedlocks.restoring) bypasses the limits, never a second new edit of a post."""
    from .wp import WriteConflict
    with _reservation:
        why = "" if restoring else refusal(domain, [url])
        if why:
            raise WriteConflict(why)
        journal.record(op, domain, "sent", required=True, url=url, **fields)
