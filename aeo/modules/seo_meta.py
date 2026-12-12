"""Owner-typed SEO title and meta description (decision kind `seo_meta`, docs/control-and-refresh.md).

The owner types the text (dashboard, `aeo decide seo_meta <url> title=… description=…`); the engine never composes a
title or description itself. The handler refuses a title over 60 or a description over 155 characters, reads the
SEO plugin's current values (kept as the record's `before`, and in a backup), writes through the AEO helper with
keep_modified (no post content is saved), re-fetches the live page past page caches and compares <title> and the
meta description, records fix "seo_meta" in data/fixes (impact.py measures it like any fix) and closes the open
Search Console CTR action for that URL. `seo_meta_revert <url>` (decision "revert") restores the stored values.
control.apply holds a write while updates.evaluation_hold is true for the site.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from .. import store
from ..sharedlocks import undo as _lock_undo
from ..config import Site, norm_url
from ..http import fetch_as
from ..wp import WriteConflict
from . import Ctx, fixer

TITLE_MAX, DESC_MAX = 60, 155
FIELDS = ("title", "description")


def clean(value) -> str:
    return " ".join(str(value or "").split())


def check(title: str | None, description: str | None) -> str | None:
    """Why these values are refused, or None. Lengths count the text as stored (whitespace collapsed)."""
    if title is None and description is None:
        return "give title=… and/or description=…"
    for name, value, cap in (("title", title, TITLE_MAX), ("description", description, DESC_MAX)):
        if value is None:
            continue
        if not isinstance(value, str) or not clean(value):
            return f"{name} is empty"
        if len(clean(value)) > cap:
            return f"{name} is {len(clean(value))} characters; the limit is {cap}"
        if "<" in value:
            return f"{name} contains '<'"
    return None


def parse_note(note: str) -> tuple[str | None, str | None]:
    """(title, description) from a decision note {"title": …, "description": …}; ValueError when it is not that."""
    try:
        data = json.loads(note or "")
    except ValueError as exc:
        raise ValueError(f"seo_meta note is not JSON: {exc}") from None
    if not isinstance(data, dict) or set(data) - set(FIELDS):
        raise ValueError('seo_meta note is {"title": "…", "description": "…"} (either or both)')
    title, desc = data.get("title"), data.get("description")
    err = check(title, desc)
    if err:
        raise ValueError(err)
    return (clean(title) if title is not None else None), (clean(desc) if desc is not None else None)


def note_for(title: str | None, description: str | None) -> str:
    err = check(title, description)
    if err:
        raise ValueError(err)
    return json.dumps({k: clean(v) for k, v in (("title", title), ("description", description)) if v is not None}, ensure_ascii=False)


def _history(site: Site) -> list[dict]:
    return store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []


def _append(site: Site, rec: dict, history: list[dict] | None = None) -> None:
    rows = history if history is not None else _history(site)
    store.write_json(store.data("fixes", f"{site.domain}.json"), rows + [rec])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _write(ctx: Ctx, site: Site, wp, post: dict, rec: dict, values: dict) -> dict:
    """Write `values` into the SEO fields, then check the live page. Fills rec's result and detail."""
    keep = "keep_modified" in (wp.helper_features() if hasattr(wp, "helper_features") else frozenset())
    rec["post_id"], rec["kind"] = post["id"], post["kind"]
    try:
        ok = wp.set_seo_meta(post["kind"], post["id"], keep_modified=True,
                             **{k: v for k, v in values.items() if k in FIELDS})
    except WriteConflict as exc:   # the owner's limits or the shared lock refused it: nothing was sent
        rec.update(result="refused", detail=f"not saved: {str(exc)[:200]}")
        return rec
    except Exception as exc:     # a 5xx or timeout after WordPress stored the value: re-read before deciding
        try:
            now = wp.get_seo_meta(post["kind"], post["id"]) or {}
        except Exception as exc2:
            rec.update(result="unconfirmed", detail=f"write raised {type(exc).__name__}; re-read raised "
                                                    f"{type(exc2).__name__}: check the page before deciding again")
            return rec
        ok = all((now.get(k) or "") == v for k, v in values.items() if k in FIELDS)
        if not ok:
            rec.update(result="error", detail=f"write failed: {type(exc).__name__}: {str(exc)[:160]}")
            return rec
    if not ok:
        rec.update(result="error", detail="WordPress did not store the values (a '<' or a %XX code its sanitizer would change, "
                                          "no access, or its answer did not show them); nothing else was changed")
        return rec
    rec["at"] = _now()
    kept = fixer._kept(keep, post.get("modified"), wp)
    rec.update(result="saved", kept_modified=kept, detail=f"SEO {' and '.join(sorted(values))} written" + fixer._date_note(keep, kept))
    if not any(v and not fixer.TEMPLATE_VAR.search(v) for v in values.values()):
        rec["detail"] += "; the plugin's default shows now, not compared on the live page"
        return rec
    fixer.judge(rec, fetch_as(fixer.busted(rec["url"]), "Googlebot"))
    return rec


def _site_post(wp, url: str, post_id=None, kind=None):
    if post_id:
        got = wp.get(kind or "posts", int(post_id)) or (wp.get("pages", int(post_id)) if (kind or "posts") == "posts" else None)
        if got:
            return got
    return wp.find(url)


def _close_ctr(site: Site, url: str, day, rec: dict) -> list[int]:
    closed = []
    for r in store.open_actions(site.domain):
        if r.get("source") == "gsc:ctr_opportunity" and norm_url(r.get("link") or "") == norm_url(url):
            if store.close_action(r["id"], day, f"owner set the SEO {' and '.join(sorted(rec['after']))} on {day} "
                                                f"(data/fixes seo_meta, {rec['result']}); impact measures the change"):
                closed.append(r["id"])
    return closed


def set_meta(ctx: Ctx, site: Site, url: str, title: str | None, description: str | None, by: str = "owner") -> dict:
    """Write the owner's title and/or description for the page at `url`. Returns the fix record (also in data/fixes
    unless refused before anything was read)."""
    rec = {"date": str(ctx.day), "url": url, "fix": "seo_meta", "result": "refused", "detail": "", "by": by}
    err = check(title, description)
    if err:
        rec["detail"] = err
        return rec
    after = {k: clean(v) for k, v in (("title", title), ("description", description)) if v is not None}
    rec["after"] = after
    if not fixer.auth_for(site.domain):
        rec.update(result="failed", detail=f"no WordPress login for {site.domain}")
        return rec
    wp = fixer.WordPress(site.domain)
    post = wp.find(url)
    if not post:
        rec.update(result="failed", detail="no published post or page at this URL")
        return rec
    before = wp.get_seo_meta(post["kind"], post["id"])
    if before is None:
        rec.update(result="failed", detail="the SEO fields cannot be read here (the AEO helper with seo_meta and Yoast or Rank Math are needed)")
        return rec
    rec["before"] = {k: str(before.get(k) or "") for k in FIELDS}
    if all(clean(before.get(k)) == v for k, v in after.items()):
        rec.update(result="unchanged", detail="the SEO plugin already holds these values", post_id=post["id"])
        return rec
    rec["backup"] = fixer._backup_json(site, post, ctx.day, "seo_meta", {"before": rec["before"], "after": after})
    _write(ctx, site, wp, post, rec, after)
    _append(site, rec)
    if rec["result"] in fixer.APPLIED:
        closed = _close_ctr(site, url, ctx.day, rec)
        if closed:
            rec["closed_actions"] = closed
    store.log_run("seo_meta", site.domain, f"{rec['result']}: {url}; {rec['detail']}", ctx.day)
    return rec


ENGINE_KINDS = ("seo_title", "seo_description")   # aeo/modules/seo_auto.py: one record per field, one write per page


@_lock_undo   # v20 review: an owner undo goes ahead without a reachable lock store (never over another engine's lock)
def revert(ctx: Ctx, site: Site, url: str, by: str = "owner") -> dict:
    """Restore the values the newest seo_meta write for `url` replaced (only the fields it wrote). The engine's own
    writes (seo_title / seo_description, seo_auto.py) revert the same way: every field of that one write (its records
    share an id and a time) goes back, and seo_auto never writes the page's fields again."""
    rec = {"date": str(ctx.day), "url": url, "fix": "seo_meta_revert", "result": "failed", "detail": "", "by": by}
    history = _history(site)
    last = next((r for r in reversed(history) if isinstance(r, dict) and r.get("fix") in ("seo_meta",) + ENGINE_KINDS
                 and not r.get("reverted") and r.get("result") in fixer.COUNTED and norm_url(r.get("url") or "") == norm_url(url)
                 and isinstance(r.get("before"), dict) and isinstance(r.get("after"), dict)), None)
    if last is None:
        rec["detail"] = "no seo_meta write on record for this URL to revert"
        return rec
    if last.get("fix") in ENGINE_KINDS:     # the other field of the same engine write goes back with it
        group = [r for r in history if isinstance(r, dict) and r.get("fix") in ENGINE_KINDS and r.get("id") == last.get("id")
                 and r.get("at") == last.get("at") and not r.get("reverted") and r.get("result") in fixer.COUNTED
                 and isinstance(r.get("before"), dict) and isinstance(r.get("after"), dict)]
        last = {**last, "before": {k: v for g in group for k, v in g["before"].items()},
                "after": {k: v for g in group for k, v in g["after"].items()}, "_group": group}
    if not fixer.auth_for(site.domain):
        rec["detail"] = f"no WordPress login for {site.domain}"
        return rec
    wp = fixer.WordPress(site.domain)
    post = _site_post(wp, url, last.get("post_id"), last.get("kind"))
    if not post:
        rec["detail"] = "no published post or page at this URL"
        return rec
    now = wp.get_seo_meta(post["kind"], post["id"])
    if now is None:
        rec["detail"] = "the SEO fields cannot be read here (the AEO helper with seo_meta is needed)"
        return rec
    restore = {k: str(last["before"].get(k) or "") for k in last["after"] if k in FIELDS}
    if last.get("fix") in ENGINE_KINDS:
        # only a field that still holds the engine's text goes back: one someone changed since is theirs now
        changed = [k for k in restore if " ".join(str(now.get(k) or "").split()) != " ".join(str(last["after"].get(k) or "").split())]
        restore = {k: v for k, v in restore.items() if k not in changed}
        if not restore:
            for r in last.pop("_group", None) or [last]:
                r["reverted"] = str(ctx.day)     # the engine never writes these fields again
            rec.update(result="skipped", detail=f"the {' and '.join(changed)} changed since the engine wrote it: left as it is")
            _append(site, rec, history)
            return rec
        if changed:
            rec["kept"] = changed
    rec.update(before={k: str(now.get(k) or "") for k in FIELDS}, after=restore, reverts=last.get("date"))
    rec["backup"] = fixer._backup_json(site, post, ctx.day, "seo_meta_revert", {"before": rec["before"], "after": restore})
    _write(ctx, site, wp, post, rec, restore)
    if rec["result"] in fixer.APPLIED:
        for r in last.pop("_group", None) or [last]:
            r["reverted"] = str(ctx.day)
    _append(site, rec, history)
    store.log_run("seo_meta", site.domain, f"revert {rec['result']}: {url}; {rec['detail']}", ctx.day)
    return rec
