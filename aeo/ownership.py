"""Who owns which work across the portfolio's engines (engine v20, docs/engine-contracts.md C29.B), read from the
versioned matrix contracts/ownership.yaml.

  defer(domain, kind)      routine URL Inspection, Bing URL Submission and IndexNow belong to the Index Engine. While
                           its public claims for the site (data/coord/<domain>.json, read by aeo/coord.py this run) are
                           readable, cover the kind and are fresh, AEO leaves the work to it and reads its claims
                           instead; when they are stale or unreadable, AEO keeps doing it, conservatively (inside the
                           shared quota, with every unknown sibling held back), and the run says so.
  protected(domain)        pages prune and consolidate never pick (C29.C): the Index Engine's recovery work (its
                           submissions, edits and leases of the last `days`) and pages with affiliate value (the
                           engine's own crawl, ACE's data/evidence/urls.csv). An unreadable source is reported, never
                           read as "nothing to protect".
"""
from __future__ import annotations

import csv
import io
from functools import lru_cache
from pathlib import Path

import yaml

from .config import norm_url

PATH = Path(__file__).resolve().parents[1] / "contracts" / "ownership.yaml"
VERSIONS = (1,)
REPOS = {"index-engine": "douphealth/index-engine", "ace": "douphealth/amazon-optimization",
         "aeo": "douphealth/aeo-optimization"}


@lru_cache(maxsize=1)
def matrix() -> dict:
    doc = yaml.safe_load(PATH.read_text(encoding="utf-8")) or {}
    if doc.get("version") not in VERSIONS:
        raise ValueError(f"contracts/ownership.yaml: unknown version {doc.get('version')!r}")
    return doc


def owner_of(kind: str) -> str:
    """The engine (matrix name) that owns a coord kind's routine work, '' when AEO owns it."""
    return str(((matrix().get("defer") or {}).get(kind) or {}).get("owner") or "")


def repo_of(engine: str) -> str:
    return str(((matrix().get("engines") or {}).get(engine) or {}).get("repo") or REPOS.get(engine, ""))


def defer(domain: str, kind: str, co=None, today=None) -> tuple[bool, str]:
    """(True, why) when AEO should leave `kind` (inspect, bing, indexnow) on this site to its owner now; else
    (False, why): AEO keeps it. Without this run's coordination nothing is deferred."""
    rule = (matrix().get("defer") or {}).get(kind)
    if not rule:
        return False, f"AEO owns {kind}"
    if co is None:
        from . import coord
        co = coord.active()
    owner = str(rule.get("owner"))
    if co is None:
        return False, f"{owner}'s claims not read (no run coordination): AEO keeps {kind}"
    try:
        ok, why = co.fresh(domain, repo_of(owner), kind, int(rule.get("fresh_days", 2)), today)
    except Exception as exc:          # coordination never stops a run
        return False, f"{owner}'s claims unreadable ({type(exc).__name__}): AEO keeps {kind}"
    return (True, f"deferred to {owner}: {why}") if ok else (False, f"AEO keeps {kind} (conservative): {why}")


def recovering(domain: str, co=None, today=None) -> tuple[set[str] | None, str]:
    """norm_url of the pages the Index Engine is recovering on this site, or (None, why) when its claims cannot be
    read: then nobody can say which pages are safe."""
    rule = (matrix().get("protect") or {}).get("recovery") or {}
    owner = str(rule.get("owner") or "index-engine")
    if co is None:
        from . import coord
        co = coord.active()
    if co is None:
        return None, f"{owner}'s claims not read (no run coordination)"
    repo = repo_of(owner)
    try:
        st = co.status(domain).get(repo) or {}
        if st.get("state") != "ok" or not st.get("updated"):
            return None, f"{owner}'s claims for the site are not readable ({st.get('note') or st.get('state') or 'not read'})"
        return co.touched_by(domain, repo, rule.get("kinds") or ("bing", "indexnow", "edit"), int(rule.get("days", 28)), today), \
            f"{owner}'s claims (updated {st['updated']})"
    except Exception as exc:
        return None, f"{owner}'s claims unreadable ({type(exc).__name__})"


def ace_commercial(domain: str, co=None) -> tuple[set[str] | None, str]:
    """norm_url of the pages ACE's evidence marks commercial (a product box, Amazon clicks or estimated Amazon clicks,
    or an ACE lease) on this site; (None, why) when the file cannot be read."""
    rule = (matrix().get("protect") or {}).get("commercial") or {}
    if co is None:
        from . import coord
        co = coord.active()
    if co is None:
        return None, "ACE's evidence not read (no run coordination)"
    try:
        text = co._get(repo_of(str(rule.get("owner") or "ace")), str(rule.get("path") or "data/evidence/urls.csv"))
    except Exception as exc:
        return None, f"ACE's evidence unreadable ({type(exc).__name__})"
    if text is None:
        return None, "ACE's evidence unreadable this run"
    if not text:
        return None, "ACE publishes no evidence file"
    dom = domain.lower().removeprefix("www.")
    out = set()
    try:
        for r in csv.DictReader(io.StringIO(text)):
            if (r.get("site") or "").lower().removeprefix("www.") != dom or not r.get("url"):
                continue
            if commercial_row(r):
                out.add(norm_url(r["url"]))
    except csv.Error as exc:
        return None, f"ACE's evidence unreadable ({type(exc).__name__})"
    return out, "ACE's data/evidence/urls.csv"


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def commercial_row(r: dict) -> bool:
    """A row of ACE's urls.csv with affiliate value: a product box, measured or estimated Amazon clicks, or a live
    ACE lease."""
    return (str(r.get("has_box") or "").strip() in ("1", "true", "True") or _num(r.get("amazon_clicks")) > 0
            or _num(r.get("est_amazon_clicks_28d")) > 0 or str(r.get("lease_engine") or "").strip().lower() == "ace")
