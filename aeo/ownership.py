"""Who owns which work across the portfolio's engines (engine v20, docs/engine-contracts.md C29.B), read from the
versioned matrix contracts/ownership.yaml.

  defer(domain, kind)      whether the owner (the Index Engine for inspect, bing, indexnow) is doing that kind on the
                           site now: its public claims (data/coord/<domain>.json, read by aeo/coord.py this run) are
                           readable, fresh and hold its own claims or usage of the kind on the site within
                           `active_days`. Reported only (doctor, logs): AEO never drops a URL on it. The URLs the owner
                           handled are skipped one by one by coord.should_inspect / should_submit; every other URL
                           stays AEO's (v20 review: a site-wide hand-off left URLs nobody inspected or submitted).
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
VERSIONS = (2, 3)       # v22: 3 adds writes, conflicts and siblings (C32.B)
REPOS = {"index-engine": "douphealth/index-engine", "ace": "douphealth/amazon-optimization",
         "aeo": "douphealth/aeo-optimization"}


@lru_cache(maxsize=1)
def matrix() -> dict:
    doc = yaml.safe_load(PATH.read_text(encoding="utf-8")) or {}
    if doc.get("version") not in VERSIONS:
        raise ValueError(f"contracts/ownership.yaml: unknown version {doc.get('version')!r}")
    return doc


def write_kinds() -> tuple[str, ...]:
    """Every kind of WordPress write the engine makes (v22, C32.B): the auto_fix kinds, the owner's SEO meta, the owner's
    undo commands and the helper install."""
    from .cli import UNDO_COMMANDS
    from .control import FIXES
    return tuple(dict.fromkeys((*FIXES, "seo_meta", *UNDO_COMMANDS, "helper")))


def writer_of(kind: str) -> tuple[str, str]:
    """(scope, owning engine) of an engine write kind; ('', '') when the matrix does not name it."""
    scope = str((matrix().get("writes") or {}).get(kind) or "")
    if not scope:
        return "", ""
    owners = [e for e, v in (matrix().get("engines") or {}).items() if scope in (v or {}).get("owns", [])]
    return scope, (owners[0] if len(owners) == 1 else "")


def siblings() -> dict:
    """{name: {repo, publishes, checked, note}} of siblings recorded as publishing no coordination data, plus the
    open write conflicts ({kind: {owner, scope, note}})."""
    m = matrix()
    return {"publishes_nothing": {k: dict(v or {}) for k, v in (m.get("siblings") or {}).items()},
            "conflicts": {k: dict(v or {}) for k, v in (m.get("conflicts") or {}).items()}}


def owner_of(kind: str) -> str:
    """The engine (matrix name) that owns a coord kind's routine work, '' when AEO owns it."""
    return str(((matrix().get("defer") or {}).get(kind) or {}).get("owner") or "")


def repo_of(engine: str) -> str:
    return str(((matrix().get("engines") or {}).get(engine) or {}).get("repo") or REPOS.get(engine, ""))


def defer(domain: str, kind: str, co=None, today=None) -> tuple[bool, str]:
    """(True, why) when the owner of `kind` (inspect, bing, indexnow) is doing it on this site now; else (False, why).
    Reporting only: no caller skips a URL on it (per URL: coord.should_inspect / should_submit)."""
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
        ok, why = co.fresh(domain, repo_of(owner), kind, int(rule.get("fresh_days", 2)), today,
                           active_days=int(rule.get("active_days", 7)))
    except Exception as exc:          # coordination never stops a run
        return False, f"{owner}'s claims unreadable ({type(exc).__name__}): AEO keeps {kind}"
    return (True, f"{owner} active: {why}") if ok else (False, f"AEO keeps {kind}: {why}")


def claims_line(domain: str, co=None, today=None) -> str:
    """One doctor line on the Index Engine's public claims for the site: "not published" (nothing blocks), "unreadable"
    (prune and consolidate wait), or "published" with the kinds it is doing on the site now."""
    owner = "index-engine"
    if co is None:
        from . import coord
        co = coord.active()
    if co is None:
        return "Index Engine claims: not read (no run coordination)"
    try:
        st = co.status(domain).get(repo_of(owner))
    except Exception as exc:
        return f"Index Engine claims: unreadable ({type(exc).__name__})"
    if st is None:
        return "Index Engine claims: not read by this engine"
    if st.get("state") == "unknown":
        return f"Index Engine claims: unreadable ({st.get('note') or 'no answer'}); prune and consolidate wait"
    if st.get("state") != "ok" or not st.get("updated"):
        return "Index Engine claims: not published"
    active = [k for k in ("inspect", "bing", "indexnow") if defer(domain, k, co, today)[0]]
    return (f"Index Engine claims: published (updated {st['updated']}); doing on this site: "
            + (", ".join(active) if active else "none of inspect, bing, indexnow in 7 days"))


def recovering(domain: str, co=None, today=None) -> tuple[set[str] | None, str]:
    """norm_url of the pages the Index Engine is recovering on this site, or (None, why) when the claims file it
    publishes cannot be read: then nobody can say which pages are safe. A sibling that publishes no claims file for
    the site does not block (v18's rule): (empty set, "... not published")."""
    rule = (matrix().get("protect") or {}).get("recovery") or {}
    owner = str(rule.get("owner") or "index-engine")
    if co is None:
        from . import coord
        co = coord.active()
    if co is None:
        return None, f"{owner}'s claims not read (no run coordination)"
    repo = repo_of(owner)
    try:
        st = co.status(domain).get(repo)
        if st is None:
            return None, f"{owner} is not read by this engine"
        if st.get("state") == "unknown":       # it publishes a file that could not be read: nobody can say what is safe
            return None, f"{owner}'s claims for the site are not readable ({st.get('note') or 'no answer'})"
        if st.get("state") != "ok" or not st.get("updated"):
            # v18's rule (C27): a sibling that publishes nothing does not block; its work is then unknown, not refused
            return set(), f"{owner} claims: not published"
        return co.touched_by(domain, repo, rule.get("kinds") or ("bing", "indexnow", "edit"), int(rule.get("days", 28)), today), \
            f"{owner}'s claims (updated {st['updated']})"
    except Exception as exc:
        return None, f"{owner}'s claims unreadable ({type(exc).__name__})"


def ace_commercial(domain: str, co=None) -> tuple[set[str] | None, str]:
    """norm_url of the pages ACE's evidence marks commercial (a product box, Amazon clicks or estimated Amazon clicks,
    or an ACE lease) on this site; (None, why) when the file cannot be read; (empty, "not published") when ACE
    publishes none."""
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
    if not text:      # v18's rule: a sibling that publishes nothing does not block (the engine's own crawl still counts)
        return set(), "ACE evidence: not published"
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
