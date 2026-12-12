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


def reserve(op, domain, url, restoring, **fields):
    """Check both day budgets inside the journal reservation, counting ambiguous sends too.
    Workflow concurrency serializes runs. Emergency restores bypass the cap."""
    from .wp import WriteConflict
    from datetime import datetime, timezone
    from urllib.parse import unquote
    with _reservation:
        if not restoring and path().exists():
            try:
                rules = read()
                today = datetime.now(timezone.utc).date().isoformat()
                rows = [r for r in journal.entries(days=1) if r.get("phase") == "sent"
                        and str(r.get("at", "")).startswith(today) and not r.get("restore")]
                for scope in ("*", domain):
                    rule = rules.get(scope)
                    if not rule:
                        continue
                    u = urlsplit(url or "")
                    if rule["exclude"] and (not u.path.strip("/") or any(
                            unquote(u.path).casefold().startswith(p.casefold()) for p in rule["exclude"])):
                        raise WriteConflict("Excluded or unresolved URL")
                    if rule["limit"] is not None and sum(1 for r in rows if scope == "*" or r.get("domain") == domain) >= rule["limit"]:
                        raise WriteConflict("Daily WP request limit reached")
            except WriteConflict:
                raise
            except Exception as exc:
                raise WriteConflict("Cannot verify owner limits") from exc
        journal.record(op, domain, "sent", required=True, url=url, **fields)
