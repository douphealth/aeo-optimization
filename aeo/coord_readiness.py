"""Read-only portfolio write-readiness inventory.

One optional, owner-controlled staged-results manifest on the incumbent ACE
lock branch: locks/_readiness/aeo-writers.json. It must not contain WP URLs,
post bodies, credential values, or production approvals. This report never
acquires a lock and cannot enable or authorize a write.

Manifest format: schema and authority below, plus a coverage array. Every row
names domain, writer, repository, revision (tested Git commit), scope, authority,
checked_at (timezone-aware ISO timestamp), environment=staging and mode=enforce.
Its probe records the distinct peer_writer, allowed_fence, next_fence, rejected,
rejected_sends, and stale_fence_rejected actually observed in that staged check.
A row is not a production attestation. Do not initialize this document from
runtime settings, README assertions, an activity feed, or a Reachable GET alone.
"""
from datetime import datetime, timedelta, timezone
import re

from . import ownership, sharedlocks

AUTHORITY = "github://douphealth/amazon-optimization@ace-locks"
KEY = "_readiness/aeo-writers.json"
SCHEMA = "portfolio-write-readiness/1"
MAX_AGE = timedelta(hours=48)
MAX_ROWS = 1200
WRITERS = ("aeo", "ace", "index-engine")
SCOPES = tuple(dict.fromkeys((*sharedlocks.STATUS, *sharedlocks.META, *sharedlocks.ROBOTS,
                              *sharedlocks.REDIRECT)))
NEXT_ACTION = {
    "monitor_only": "Record a fresh, scope-specific staged fence and refusal for this writer/site.",
    "staged_coverage": "Review deployed configuration and production writer enrollment separately.",
}


def _utc(value):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
        return dt.astimezone(timezone.utc) if dt.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def _evidence(row, now):
    if row.get("authority") != AUTHORITY:
        return "wrong_authority", None
    at = _utc(row.get("checked_at"))
    if at is None or at > now:
        return "invalid_timestamp", None
    if now - at > MAX_AGE:
        return "stale_evidence", at
    revision = row.get("revision")
    probe = row.get("probe")
    if (row.get("environment") != "staging" or row.get("mode") != "enforce"
            or row.get("repository") != ownership.repo_of(row["writer"])
            or not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{40}", revision)
            or not isinstance(probe, dict)):
        return "unverified_runner", at
    fence, next_fence = probe.get("allowed_fence"), probe.get("next_fence")
    if (probe.get("peer_writer") not in WRITERS or probe["peer_writer"] == row["writer"]
            or type(fence) is not int or fence < 1 or type(next_fence) is not int or next_fence <= fence
            or type(probe.get("rejected_sends")) is not int or probe["rejected_sends"] != 0
            or probe.get("rejected") is not True or probe.get("stale_fence_rejected") is not True):
        return "incomplete_conflict_probe", at
    return "staged_coverage", at


def _manifest(lock_store):
    if lock_store is None:
        return "not_configured", []
    try:
        doc, _ = lock_store.read(KEY)
    except Exception:  # an unreachable source is not proof of no competing writers
        return "unavailable", []
    if doc is None:
        return "missing", []
    if (not isinstance(doc, dict) or doc.get("schema") != SCHEMA or doc.get("authority") != AUTHORITY
            or not isinstance(doc.get("coverage"), list) or len(doc["coverage"]) > MAX_ROWS):
        return "invalid_manifest", []
    return "available", doc["coverage"]


def check(domains, *, today=None, now=None, co=None):
    """Report each site/writer/scope; staging evidence never implies production enforcement."""
    now = now or datetime.now(timezone.utc)
    today = today or now.date()
    domains = sorted(set(domains))
    cfg_url, token = sharedlocks.settings()
    state, rows = ("not_configured", [])
    if cfg_url and cfg_url != AUTHORITY:
        state = "wrong_authority"
    elif cfg_url == AUTHORITY and token:
        try:
            state, rows = _manifest(sharedlocks.store_from(cfg_url, token))
        except (ValueError, OSError):
            state = "unavailable"

    by_key = {}
    duplicates = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = tuple(row.get(k) for k in ("domain", "writer", "scope"))
        if not all(isinstance(v, str) for v in key):
            continue
        d, w, scope = key
        if d not in domains or w not in WRITERS or scope not in SCOPES:
            continue
        if key in by_key:
            duplicates.add(key)
        by_key[key] = row

    sites = {}
    staged = 0
    for domain in domains:
        sites[domain] = {}
        for writer in WRITERS:
            activity = "not_checked" if writer == "aeo" or co is None else "unknown"
            if co is not None and writer != "aeo":
                try:
                    # Activity is not a lock attestation and cannot fill in any scope's missing evidence.
                    st = co.status(domain).get(ownership.repo_of(writer), {})
                    if st.get("state") == "ok":
                        from datetime import date
                        try:
                            age = (today - date.fromisoformat(st.get("updated") or "")).days
                            activity = "recent_file" if 0 <= age <= 2 else ("stale_file" if age > 2 else "unknown")
                        except ValueError:
                            activity = "undated_claims"
                    elif st.get("state") == "none":
                        activity = "not_published"
                except Exception:
                    pass
            scopes = {}
            sites[domain][writer] = {"claim_feed": activity, "scopes": scopes}
            for scope in SCOPES:
                key = (domain, writer, scope)
                row = by_key.get(key)
                if key in duplicates:
                    why, checked = "duplicate_scope_evidence", None
                elif row is not None:
                    why, checked = _evidence(row, now)
                else:
                    why, checked = state if state != "available" else "no_scope_evidence", None
                status = why if why == "staged_coverage" else "monitor_only"
                staged += status == "staged_coverage"
                scopes[scope] = {"status": status, "reason": why, "checked_at": checked.isoformat() if checked else None,
                                 "next": NEXT_ACTION[status], "production_enforcement": "unverified"}
    return {"checked": str(today), "source": state, "authority": AUTHORITY, "local_mode": sharedlocks.mode(),
            "staged_scopes": staged, "monitor_only_scopes": len(domains) * len(WRITERS) * len(SCOPES) - staged,
            "production_enforcement": "unverified", "sites": sites}


def line(report):
    return (f"Writer readiness ({report['local_mode']}): {report['staged_scopes']} staged scope checks; "
            f"{report['monitor_only_scopes']} monitor-only. Production enforcement unverified. "
            f"ACE coverage source: {report['source'].replace('_', ' ')}.")
