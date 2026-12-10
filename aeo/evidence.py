"""First-Hand Evidence Vault: persistent per-site store of verified owner observations, measurements,
photos and hands-on product tests (`data/evidence/<domain>.json`).

Why: Google's 2026 helpful-content and reviews guidance rewards genuine first-hand proof. Once the owner
shares a real observation or measurement (via a refresh approval or CLI), the vault stores it verbatim
indexed by topic terms so future refreshes on related pages can cite real owner proof without asking the
owner the same question twice—and without ever inventing first-hand claims.
"""
from __future__ import annotations

import hashlib
from datetime import date

from . import store
from .score import key_terms

VALID_KINDS = ("experience", "measurement", "photo", "source")


def _path(domain: str):
    return store.data("evidence", f"{domain}.json")


def load(domain: str) -> list[dict]:
    rows = store.read_json(_path(domain), [])
    return rows if isinstance(rows, list) else []


def save(domain: str, items: list[dict]) -> None:
    store.write_json(_path(domain), items)


def add(domain: str, text: str, topics: list[str] | str, kind: str = "experience",
        day: date | None = None, source_refresh: str = "", photo_url: str = "") -> tuple[dict, bool]:
    """Store one verified owner observation verbatim (deduplicated by normalized text hash).
    Returns (entry, created)."""
    clean = " ".join((text or "").split()).strip()
    if not clean:
        raise ValueError("evidence text must not be empty")
    kind = kind if kind in VALID_KINDS else "experience"
    topic_list = [topics] if isinstance(topics, str) else list(topics or [])
    terms = sorted(set(key_terms(" ".join([*topic_list, clean]))))
    sig = hashlib.sha1(clean.lower().encode("utf-8")).hexdigest()[:12]
    items = load(domain)
    for existing in items:
        if existing.get("sig") == sig:
            merged_topics = list(dict.fromkeys([*(existing.get("topics") or []), *topic_list]))
            existing["topics"] = merged_topics[:20]
            existing["terms"] = sorted(set(existing.get("terms") or []) | set(terms))[:40]
            if photo_url and not existing.get("photo_url"):
                existing["photo_url"] = photo_url
            save(domain, items)
            return existing, False
    entry = {
        "id": f"ev-{sig[:8]}",
        "sig": sig,
        "kind": kind,
        "text": clean,
        "topics": [t.strip() for t in topic_list if str(t).strip()][:20],
        "terms": terms[:40],
        "photo_url": (photo_url or "").strip(),
        "source_refresh": source_refresh,
        "added": str(day or date.today()),
    }
    items.append(entry)
    save(domain, items)
    return entry, True


def ingest_approval(domain: str, rec: dict, day: date | None = None) -> int:
    """Archive verbatim owner evidence from an approved refresh into the site's Evidence Vault."""
    approved = rec.get("approved") or {}
    ev_map = approved.get("evidence") or {}
    if not isinstance(ev_map, dict) or not ev_map:
        return 0
    asks = {a.get("id"): a for a in (rec.get("evidence_needed") or []) if isinstance(a, dict)}
    base_topics = list(rec.get("target_queries") or []) + [rec.get("url", "")]
    added = 0
    for eid, answer in ev_map.items():
        if not isinstance(answer, str) or not answer.strip():
            continue
        ask = asks.get(eid) or {}
        topics = [*base_topics, ask.get("anchor", "")]
        _, created = add(domain, answer, topics, kind=ask.get("kind") or "experience",
                         day=day, source_refresh=str(rec.get("id") or ""))
        if created:
            added += 1
    return added


def match(domain: str, query_text: str, limit: int = 5) -> list[dict]:
    """Return up to `limit` verified owner evidence items relevant to `query_text`, best match first."""
    items = load(domain)
    if not items:
        return []
    want = set(key_terms(query_text))
    if not want:
        return []
    scored = []
    for it in items:
        have = set(it.get("terms") or key_terms(" ".join([*(it.get("topics") or []), it.get("text", "")])))
        overlap = len(want & have)
        if overlap >= 2 or (len(want) <= 2 and overlap >= 1):
            score = overlap / max(len(want), 1)
            scored.append((score, overlap, it))
    scored.sort(key=lambda x: (-x[0], -x[1], x[2].get("id", "")))
    return [it for _, _, it in scored[:limit]]
