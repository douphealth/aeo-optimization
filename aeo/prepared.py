"""C34 (docs/engine-contracts.md): fingerprint-bound approval of individual prepared repairs, no bulk/live-page retirement."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from . import store
from .config import exact_key
from .modules import consolidate, execute, fixer, prune

ID = re.compile(r"^p-[0-9a-f]{40}$")
KINDS = {"one-h1", "noindex-lift", "recovery-redirect"}


def exact_url(domain, url):
    try:
        p = urlsplit(url)
        return (p.scheme == "https" and p.netloc.lower() in {domain, "www." + domain}
                and not p.query and not p.fragment and p.path not in ("", "/")
                and not any(x in p.path.lower() for x in ("//", "%2f", "%5c", "..", "\\"))
                and len(p.path) <= consolidate.MAX_PATH)
    except (ValueError, TypeError):
        return False


def fingerprint_item(kind, item):
    """What an approval binds to. A noindex lift binds only to its identity and the evidence that decides the write
    (url, the served noindex, the SEO plugin's field): research rewrites demand, inlinks and set_by every day, and an
    approval must not go stale on those (v23 review). The other kinds bind to the whole proposal."""
    if kind == "noindex-lift":
        return {k: item.get(k) for k in ("url", "noindex_served", "seo_plugin_field")}
    return item


def identify(domain, kind, path, item):
    if not isinstance(item, dict) or kind not in KINDS or not exact_url(domain, item.get("url", "")):
        return None
    if kind == "one-h1":
        ds = item.get("demote")
        ok = isinstance(ds, list) and bool(ds) and bool(item.get("keep")) and all(
            isinstance(d, dict) and d.get("in_post_content") is True and isinstance(d.get("h1"), str) and d["h1"].strip() for d in ds)
    elif kind == "noindex-lift":
        ok = item.get("noindex_served") is True and str(item.get("seo_plugin_field")).lower() == "noindex"
    else:
        ok = (item.get("kind") == "redirect_301" and item.get("applied") is False
              and exact_url(domain, item.get("to", "")) and exact_key(item["url"]) != exact_key(item["to"])
              and isinstance(item.get("similarity"), (float, int))
              and isinstance(item.get("runner_up"), (float, int))
              and 0 <= item["runner_up"] <= item["similarity"] <= 1
              and item["similarity"] >= .25 and item["similarity"] - item["runner_up"] >= .05 - 1e-8)
    if not ok:
        return None
    return "p-" + hashlib.sha256(json.dumps([domain, kind, path, fingerprint_item(kind, item)], sort_keys=True).encode()).hexdigest()[:40]


def recovery_report(domain):
    from . import recovery
    doc = recovery.load(domain)
    items = []
    for row in doc.get("rows") or []:
        p = row.get("proposal") if isinstance(row, dict) else None
        if isinstance(p, dict) and p.get("kind") == "redirect_301" and p.get("from") == row.get("url"):
            items.append({**p, "url": row["url"]})
    return {"site": domain, "folder": "prepared", "kind": "recovery-redirect",
            "path": f"data/recovery/{domain}.json", "updated": str(doc.get("updated") or ""),
            "items": items[:25], "count": len(items), "note": "Still-missing 404s only; never retire a live page."}


def attach(report):
    if report["kind"] in KINDS:
        report["items"] = [{**item, **({"approval_id": pid} if (pid := identify(report["site"], report["kind"], report["path"], item)) else {})}
                           for item in report.get("items") or [] if isinstance(item, dict)]
    return report


def catalog(sites):
    out = {}
    for site in sites:
        if not site.wordpress:
            continue
        d = site.domain
        reports = [recovery_report(d)]
        for p in sorted(store.data("prepared", d).glob("*.json")):
            kind = re.sub(r"-\d+$", "", p.stem)
            if kind not in KINDS:
                continue
            doc = store.read_json(p, None)
            if isinstance(doc, dict):
                reports.append({"site": d, "kind": kind, "path": f"data/prepared/{d}/{p.name}",
                                "updated": doc.get("updated"), "items": doc.get("patches") or doc.get("proposals") or []})
        for report in reports:
            for item in report.get("items") or []:
                pid = identify(d, report["kind"], report["path"], item)
                if pid:
                    out[pid] = (site, report["kind"], report["updated"], item)
    return out


def _path(domain, pid):
    if not ID.fullmatch(pid):
        raise ValueError("Invalid prepared repair id")
    return store.data("prepared-applied", domain, pid + ".json")


def _read(domain, pid):
    p = _path(domain, pid)
    if not p.exists():
        return None
    rec = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(rec, dict) or rec.get("id") != pid:
        raise ValueError("Unreadable prepared receipt")
    return rec


def receipts(domain):
    """Every receipt of the site, oldest file first. One that cannot be read is listed as status "unreadable" (a
    recorded problem the dashboard shows), never a failure of the dashboard build or of every other decision."""
    rows = []
    for p in sorted(store.data("prepared-applied", domain).glob("p-*.json")):
        if not ID.fullmatch(p.stem):
            continue
        try:
            rec = _read(domain, p.stem)
        except (ValueError, OSError) as exc:
            print(f"[prepared] receipt {p.name} of {domain} unreadable ({type(exc).__name__}): skipped", flush=True)
            rows.append({"id": p.stem, "site": domain, "kind": None, "url": None, "to": None, "status": "unreadable",
                         "detail": f"receipt data/prepared-applied/{domain}/{p.name} could not be read ({type(exc).__name__})",
                         "date": None})
            continue
        if rec:
            rows.append({k: rec.get(k) for k in ("id", "site", "kind", "url", "to", "status", "detail", "date")})
    return rows


def archived(domain):
    """Receipts set aside when a later approval of the same id started a new attempt (archive_receipt)."""
    rows = []
    for p in sorted(store.data("prepared-applied", domain, "archive").glob("p-*.json")):
        rec = store.read_json(p, None)
        if isinstance(rec, dict):
            rows.append(rec)
    return rows


def lift_held(domain):
    """(norm URLs with a noindex-lift receipt in any status but not_sent, archived ones included, and unreadable
    receipts): prune never noindexes a page the owner had un-noindexed here, and holds while a receipt cannot be
    read (it may be one)."""
    from .config import norm_url
    held, bad = set(), []
    for r in receipts(domain) + archived(domain):
        if r.get("status") == "unreadable":
            bad.append(r["detail"])
        elif r.get("kind") == "noindex-lift" and r.get("status") != NOT_SENT and r.get("url"):
            held.add(norm_url(r["url"]))
    return held, bad


def unreadable_rows(day, sites):
    """One owner row per prepared receipt that does not parse (it blocks prune and merges on its site), naming the
    file; closed once it reads again or is gone."""
    bad = {}
    for site in sites:
        for r in receipts(site.domain):
            if r["status"] == "unreadable":
                bad[f"prepared receipt unreadable {r['id']}"] = (site.domain, r["detail"])
    for row in store.actions():
        key = str(row.get("key") or "")
        if row.get("status") != "done" and key.startswith("prepared receipt unreadable ") and key not in bad:
            store.close_action(row["id"], day, "the receipt reads again or is gone")
    for key, (domain, detail) in bad.items():
        store.add_action(domain, f"Repair or remove the prepared repair receipt named here: {detail}. Prune and merges on "
                         "this site are held until it reads (check its backup in data/backups first)", "prepared",
                         owner="owner", evidence=detail, when=day, key=key)
    return len(bad)


def result(status, detail):
    return {"status": status, "detail": detail}


def fresh(day, stamp):
    try:
        return 0 <= (day - date.fromisoformat(str(stamp)[:10])).days <= 7
    except ValueError:
        return False


class _Unjudged:
    """live(): the page could not be judged from the runner (no answer, a bot wall, 401/403/429, a 5xx). Falsy."""

    def __bool__(self):
        return False

    def __repr__(self):
        return "UNJUDGED"


UNJUDGED = _Unjudged()
WALLED = (401, 403, 429)


def unjudged(r):
    """A fetch the runner cannot judge: no answer, a wall (401/403/429 or a challenge page) or a 5xx (C25.7)."""
    from .http import is_challenge
    return bool(r.error or not r.status or r.status in WALLED or r.status >= 500 or is_challenge(r.status, r.headers, r.text))


def redirect_live(old, to):
    """consolidate.old_live with live()'s rule for what cannot be judged: (True, why) a 301 to the target; (False,
    why) a readable answer that is not; (None, why) a fetch the runner cannot judge, which never undoes anything."""
    r = consolidate._fetch(old, follow=False)
    if unjudged(r):
        return None, f"old address not judged ({r.error or r.status})"
    return consolidate.old_live(old, to)


def live(url):
    """The parsed live page (HTTP 200 at that exact address); None when it definitively is not one (another status,
    a redirect away); UNJUDGED when the runner could not judge it (C25.7: a wall is never judged)."""
    from .page import parse
    from .http import fetch_as
    r = fetch_as(fixer.busted(url), "Googlebot", follow=False, timeout=30, tries=2)
    if unjudged(r):
        return UNJUDGED
    if fixer._live_ok(r) or exact_key(fixer.unbusted(r.final_url or r.url)) != exact_key(url):
        return None
    return parse(url, r.text, r.status, r.headers)


def _look(url):
    try:
        return live(url)
    except Exception:  # noqa: BLE001 - a re-check that raised could not judge
        return UNJUDGED


def canonical(pf, url):
    return bool(pf and pf.canonical and exact_key(fixer.unbusted(pf.canonical)) == exact_key(url))


def _text(x):
    return " ".join(x.split())


H1 = re.compile(r"<h1(?:\s[^<>]*?)?>(?P<body>.*?)</h1\s*>", re.I | re.S)


def demote(raw, item, live_h1s):
    # No block-editor rewrites or heading-like text inside scripts/code; preserve the raw bytes of other tags.
    if any(x in raw.lower() for x in ("<!--", "<script", "<pre", "<code", "<textarea", "<template")):
        return None
    headings = [_text(x) for x in live_h1s]
    want = [_text(d["h1"]) for d in item["demote"]]
    if headings != [_text(item["keep"]), *want] or len(set(headings)) != len(headings):
        return None
    hits = list(H1.finditer(raw))
    texts = [_text(BeautifulSoup(m["body"], "html.parser").get_text(" ", strip=True)) for m in hits]
    if texts not in (want, headings):
        return None
    for m in reversed(hits[1 if texts == headings else 0:]):
        old = m.group()
        new = re.sub(r"^<h1", "<h2", old, count=1, flags=re.I)
        new = re.sub(r"</h1(\s*)>$", r"</h2\1>", new, count=1, flags=re.I)
        raw = raw[:m.start()] + new + raw[m.end():]
    return raw


NOT_SENT = "not_sent"
AMBIGUOUS = ("sending", "unknown")
ROLLBACK_AMBIGUOUS = ("rollback_sending", "rollback_unknown", "rollback_unverified")
REVERTIBLE = ("verified", "unverified", "revert_failed")


def begin(ctx, site, pid, kind, item, before, after, post):
    p = store.path("backups", site.domain, pid + ".json")
    if p.exists():
        # a backup with no receipt (a crash between the two writes: the receipt is written before any request) or
        # with a not_sent receipt sent nothing and may be replaced; an unreadable receipt may be anything
        prev = _read(site.domain, pid)
        if prev is not None and prev.get("status") != NOT_SENT:
            raise ValueError("Existing prepared backup; reconcile before sending again")
    store.write_json(p, {"url": item["url"], "kind": kind, "before": before, "after": after,
                         "post_id": post["id"], "post_kind": post["kind"]})
    # begun_at: every journal "sent" line to the post at or after it may be this request (settle, review 2)
    rec = {"id": pid, "site": site.domain, "kind": kind, "url": item["url"], "to": item.get("to"),
           "date": str(ctx.day), "begun_at": _now(), "status": "sending", "detail": "Intent persisted before mutation"}
    store.write_json(_path(site.domain, pid), rec)
    return rec


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _stamp(x):
    """A decision or receipt time as an aware UTC datetime (a bare date is its midnight); None when unreadable."""
    from datetime import datetime, timezone
    try:
        t = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


# terminal receipts with nothing of the repair live: a later approval may start a new attempt (archive_receipt)
RETRYABLE = ("failed", "reverted", "rolled_back")


def archive_receipt(site, rec):
    """Set a terminal, nothing-live receipt and its backup aside (data/prepared-applied/<d>/archive/, data/backups/<d>/
    archive/) so a later approval of the same id starts a new attempt; lift_held still reads the archive."""
    n = len(list(store.data("prepared-applied", site.domain, "archive").glob(rec["id"] + "*.json")))
    name = f"{rec['id']}-{n + 1}.json"
    store.write_json(store.data("prepared-applied", site.domain, "archive", name), rec)
    b = store.path("backups", site.domain, rec["id"] + ".json")
    if b.exists():
        store.write_json(store.path("backups", site.domain, "archive", name), store.read_json(b, None))
        b.unlink()
    _path(site.domain, rec["id"]).unlink()


def finish(site, rec, status, detail, wp=None, field="request_id"):
    if wp is not None:
        receipt = getattr(wp, "last_write_receipt", None)
        if isinstance(receipt, dict) and receipt.get("request_id"):
            rec[field] = receipt["request_id"]
            if field == "request_id" and receipt.get("op_id"):
                rec["op_id"] = receipt["op_id"]
    rec.update(status=status, detail=detail, updated_at=_now())
    store.write_json(_path(site.domain, rec["id"]), rec)
    return rec


def _reset(wp):
    fn = getattr(wp, "forget_last_write", None)
    if callable(fn):
        fn()


def _sent(wp):
    """Did the last write reach its request? WordPress clients say so (last_write_sent); a stand-in without it only by
    its receipt (the "sent" line is stored right before the request)."""
    s = getattr(wp, "last_write_sent", None)
    if isinstance(s, bool):
        return s
    return getattr(wp, "last_write_receipt", None) is not None


def _why(exc):
    return f"{type(exc).__name__}: {str(exc)[:160]}" if str(exc) else type(exc).__name__


def _not_sent(site, rec, why):
    """A refusal before anything was sent (a lock held, an earlier send unsettled, the owner's daily limit, the copy
    check, the "sent" line not stored): nothing changed, so the approval stays pending ("waiting") and the receipt is
    marked not_sent, which a later run may apply again (begin)."""
    finish(site, rec, NOT_SENT, "Nothing sent: " + why)
    return result("waiting", "Nothing sent, tried again on the next run: " + why)


def _backup(site, rec):
    b = store.read_json(store.path("backups", site.domain, rec["id"] + ".json"), None)
    if not isinstance(b, dict) or b.get("url") != rec["url"] or b.get("kind") != rec["kind"]:
        return None
    return b


def _helper_silent(wp):
    try:
        return hasattr(wp, "helper") and not wp.helper()
    except Exception:  # noqa: BLE001
        return True


def _owner_row(day, site, rec):
    store.add_action(
        site.domain, f"Check {rec['url']}: the approved {rec['kind']} repair failed its live re-check and the engine "
        "could not undo it; put the backed-up value back by hand, or ask the revert again once the cause is fixed",
        "prepared", owner="owner", link=rec["url"],
        evidence=f"receipt data/prepared-applied/{site.domain}/{rec['id']}.json: {rec['detail']}"[:600],
        when=day, key=f"prepared revert_failed {rec['id']}", urls=[rec["url"]])


def apply(ctx, cfg, pid, approved_at, decision="approve"):
    from . import control, sharedlocks
    from .modules import updates
    from .wp import WordPress, auth_for
    for site in cfg.sites:
        try:
            existing = _read(site.domain, pid)
        except (ValueError, OSError) as exc:
            return result("blocked", f"Receipt unreadable ({type(exc).__name__}): settle it by hand; never sent again")
        if not existing:
            continue
        if existing["status"] in AMBIGUOUS + ROLLBACK_AMBIGUOUS:
            settled = settle(site, existing)
            if settled is None:
                if fresh(ctx.day, approved_at):
                    return result("waiting", "Outcome of the earlier send not settled yet; never sent again blind")
                return result(existing["status"], "Existing receipt: " + existing["detail"] + "; never sent again")
            existing = settled
        if decision == "revert":
            return revert(ctx, site, existing, approved_at)
        if existing["status"] in RETRYABLE:
            when, then = _stamp(approved_at), _stamp(existing.get("updated_at") or existing.get("date"))
            if when is not None and then is not None and when > then:
                archive_receipt(site, existing)     # nothing of the earlier attempt is live: a new approval, a new try
                break
        if existing["status"] != NOT_SENT:
            return result(existing["status"], "Existing receipt: " + existing["detail"] + "; never sent again")
        break               # nothing was sent for this approval: it may be applied now
    if decision != "approve":
        return result("blocked", "Nothing to roll back: no repair was sent")
    proposal = catalog(cfg.sites).get(pid)
    if not proposal:
        return result("blocked", "Proposal changed or no longer exists; review fresh evidence")
    site, kind, updated, item = proposal
    if not fresh(ctx.day, updated) or not fresh(ctx.day, approved_at):
        return result("blocked", "Proposal or approval expired")
    if site.domain in control.settings()["paused"]:
        return result("waiting", "Site paused")
    if not auth_for(site.domain):
        return result("waiting", "WordPress login missing")
    if sharedlocks.mode() != "enforce" or not sharedlocks.settings()[0]:
        return result("waiting", "Shared write locks must be configured and enforcing")
    if kind == "one-h1":
        hold, why = updates.evaluation_hold(ctx.day, site.domain)
        if hold:
            return result("waiting", why)
    wp = WordPress(site.domain)
    try:
        return _apply(ctx, site, wp, pid, kind, item)
    except Exception as exc:  # noqa: BLE001
        # every step after begin() catches its own errors; one escaping here came before anything was written (a read
        # that failed: a 5xx, a dropped connection), unless a receipt says otherwise. The approval stays pending,
        # bounded by its 7-day freshness (checked above on every run).
        try:
            rec = _read(site.domain, pid)
        except (ValueError, OSError):
            rec = {"status": "unreadable"}
        if rec is not None and rec.get("status") != NOT_SENT:
            raise
        return result("waiting", "A read before the write failed (" + _why(exc) + "); tried again on the next run")


def _apply(ctx, site, wp, pid, kind, item):
    url = item["url"]
    if kind == "recovery-redirect":
        return redirect(ctx, site, wp, pid, item)
    pf = _look(url)
    if pf is UNJUDGED:
        return result("waiting", "Live page could not be judged from the runner; tried again on the next run")
    if not canonical(pf, url):
        return result("blocked", "Not a readable self-canonical 200")
    post = wp.find(url)
    if not post or exact_key(post["link"]) != exact_key(url):
        return result("blocked", "Published WordPress post does not match exact URL")
    if kind == "one-h1":
        new = demote(post["raw"], item, pf.h1s)
        if not new or new == post["raw"] or pf.noindex:
            return result("blocked", "Headings changed, include theme headings, or cannot safely be edited")
        rec = begin(ctx, site, pid, kind, item, post["raw"], new, post)
        _reset(wp)
        try:
            got = wp.save(post["kind"], post["id"], new, keep_modified=True, expect=post["raw"], url=url)
        except Exception as exc:
            if not _sent(wp):
                return _not_sent(site, rec, _why(exc))
            return finish(site, rec, "unknown", "Reconcile outcome: " + type(exc).__name__, wp)
        now = _look(url)
        if now is UNJUDGED:
            return finish(site, rec, "unverified", "Saved; the live page could not be judged from the runner", wp)
        if got == new and canonical(now, url) and not now.noindex and [_text(h) for h in now.h1s] == [_text(item["keep"])]:
            return finish(site, rec, "verified", "Single original H1 verified on live page", wp)
        why = ("WordPress kept other content than sent" if got != new else
               "the live page does not show the kept H1 alone at its own canonical")
        return undo(ctx, site, rec, wp, "Live re-check failed: " + why, holds=got if isinstance(got, str) else None)
    return lift(ctx, site, wp, pid, item, post, pf)


def lift(ctx, site, wp, pid, item, post, pf):
    url = item["url"]
    if not pf.noindex or "noindex" in pf.x_robots.lower() or "none" in pf.x_robots.lower():
        return result("blocked", "Noindex absent or header-controlled")
    if not any(exact_key(r["url"]) == exact_key(url) for r in execute.lift_urls(site.domain)):
        return result("blocked", "URL no longer belongs to reviewed lift cohort")
    if any(exact_key(r.get("url", "")) == exact_key(url) and r.get("result") in
           ("noindexed", "already", "saving", "revert_failed") for r in prune.records(site.domain)):
        return result("blocked", "Engine-pruned URL: use existing unprune workflow")
    if _helper_silent(wp):
        return result("waiting", "The helper did not answer; tried again on the next run")
    plugin, why = prune._robots_helper(wp)
    if not plugin or "robots" not in wp.helper_features():
        return result("blocked", why or "Robots helper unavailable")
    key = prune.ROBOTS_KEYS[plugin]
    state = prune._read_state(wp, post["kind"], post["id"]) or {}
    meta = state.get("meta") or {}
    if key not in meta or state.get("status") != "publish" or exact_key(state.get("link", "")) != exact_key(url):
        return result("blocked", "Cannot read exact published robots field")
    prior = meta[key]
    if not prune._noindex_value(plugin, prior)[1] or prune._unknown_directives(plugin, prior):
        return result("blocked", "No explicit supported noindex field")
    after = "0" if plugin == "yoast" else [x for x in prior if x not in ("noindex", "index")] + ["index"]
    rec = begin(ctx, site, pid, "noindex-lift", item, {"plugin": plugin, "key": key, "value": prior},
                {"plugin": plugin, "key": key, "value": after}, post)
    _reset(wp)
    try:
        ans = prune._write_meta(wp, post["kind"], post["id"], key, after, url=url, expect_before={"value": prior})
    except Exception as exc:
        if not _sent(wp):
            return _not_sent(site, rec, _why(exc))
        return finish(site, rec, "unknown", "Reconcile outcome: " + type(exc).__name__, wp)
    if ans.get("error"):
        if not _sent(wp):
            return _not_sent(site, rec, str(ans["error"]))
        return finish(site, rec, "failed", f"WordPress refused the field write ({ans['error']}); nothing changed", wp)
    note = ""
    if not (key in (ans.get("meta") or {}) and prune._same(plugin, ans["meta"][key], after)):
        held = _state(site, rec, _backup(site, rec), wp)
        if held == "before":
            return finish(site, rec, "failed", "The robots field still holds its earlier value; nothing changed", wp)
        if held == "other":         # a read showing another value: definitive
            return undo(ctx, site, rec, wp, "The robots field holds another value than approved after the write")
        if held is None:            # no evidence either way: never undone on that alone (review 2)
            note = "field saved; read-back failed; "
    now = _look(url)
    if now is UNJUDGED:
        return finish(site, rec, "unverified", note + "Field saved; the live page could not be judged from the runner", wp)
    if canonical(now, url) and not now.noindex:
        return finish(site, rec, "verified", "Public noindex removed; sitemap and indexation remain separate checks", wp)
    return undo(ctx, site, rec, wp, "Live re-check failed: the page still serves noindex or another canonical")


def redirect(ctx, site, wp, pid, item):
    url, to = item["url"], item["to"]
    response = consolidate._fetch(url, follow=False)
    if unjudged(response):
        return result("waiting", "Source could not be judged from the runner; tried again on the next run")
    if response.status != 404:
        return result("blocked", "Source not a confirmed 404; never retire a live page")
    pf = _look(to)
    if pf is UNJUDGED:
        return result("waiting", "Target could not be judged from the runner; tried again on the next run")
    if not canonical(pf, to) or pf.noindex:
        return result("blocked", "Target not self-canonical indexable 200")
    post = wp.find(to)
    if not post or post["kind"] != "posts" or exact_key(post["link"]) != exact_key(to):
        return result("blocked", "Target not exact published WordPress post")
    if _helper_silent(wp):
        return result("waiting", "The helper did not answer; tried again on the next run")
    red, why = consolidate.redirect_tool(wp)
    if not red:
        return result("blocked", why)
    path = urlsplit(url).path
    entries = red.listing()
    if entries is None:
        return result("waiting", "Redirect map unreadable; tried again on the next run")
    if consolidate.redirect_key(path) in entries:
        return result("blocked", "Existing redirect for this address; never overwrite")
    rec = begin(ctx, site, pid, "recovery-redirect", item, None, {"path": path, "post_id": post["id"]}, post)
    _reset(wp)
    try:
        err = red.add(path, post["id"], absent=True)
    except Exception as exc:
        if not _sent(wp):
            return _not_sent(site, rec, _why(exc))
        return finish(site, rec, "unknown", "Reconcile outcome: " + type(exc).__name__, wp)
    if err:
        if not _sent(wp):
            return _not_sent(site, rec, err)
        return finish(site, rec, "unknown", err, wp)
    try:
        ok, how = redirect_live(url, to)
    except Exception as exc:  # noqa: BLE001 - could not judge
        ok, how = None, f"re-check failed: {type(exc).__name__}"
    if ok is None:
        return finish(site, rec, "unverified", how, wp)
    if ok:
        return finish(site, rec, "verified", how, wp)
    return undo(ctx, site, rec, wp, "Live re-check failed: " + how)


def _state(site, rec, b, wp):
    """What WordPress holds now for the repair: "after" (the repair's value), "before", "other", or None (unreadable)."""
    if not b:
        return None
    before, after, pid, kind = (b.get(k) for k in ("before", "after", "post_id", "post_kind"))
    try:
        if rec["kind"] == "one-h1":
            post = wp.get(kind, pid)
            raw = post.get("raw") if isinstance(post, dict) else None
            if not isinstance(raw, str):
                return None
            return "after" if raw in (after, rec.get("saved_as")) else "before" if raw == before else "other"
        if rec["kind"] == "noindex-lift":
            meta = (prune._read_state(wp, kind, pid) or {}).get("meta")
            key, plugin = after["key"], after["plugin"]
            if not isinstance(meta, dict) or key not in meta:
                return None
            return ("after" if prune._same(plugin, meta[key], after["value"]) else
                    "before" if prune._same(plugin, meta[key], before["value"]) else "other")
        red, _ = consolidate.redirect_tool(wp)
        held = red.listing() if red else None
        if held is None:
            return None
        got = held.get(consolidate.redirect_key(after["path"]))
        return "after" if got == after["post_id"] else "before" if got is None else "other"
    except Exception:  # noqa: BLE001 - unreadable settles nothing
        return None


def _journal(domain, req, post_id, since=""):
    """The request's journal outcome: "open", one of journal.CLOSING, or "none" (no "sent" line). Without a request id
    (a run stopped between the request and finish()): every "sent" line to the post at or after `since` (the
    receipt's begun_at, else its day) may be this request: "open" when one is unsettled, "maybe" when one closed in
    any way (it may have landed: never "no request was sent"), "none" only when there is none. Any unsettled send to
    the post is "open" too. None when the journal cannot be read."""
    from . import journal
    try:
        rows = journal.entries(domain, None)
    except Exception:  # noqa: BLE001 - unreadable: unknown
        return None
    if req:
        mine = [r for r in rows if r.get("req") == req]
        closing = [r.get("phase") for r in mine if r.get("phase") in journal.CLOSING]
        if closing:
            return closing[-1]
        return "open" if any(r.get("phase") == "sent" for r in mine) else "none"
    if journal.pending(domain, post_id, rows=rows, other_runs=False):
        return "open"
    sent = [r for r in rows if r.get("phase") == "sent" and str(r.get("post_id")) == str(post_id)
            and str(r.get("at") or "") >= str(since or "")]
    return "maybe" if sent else "none"


def settle(site, rec):
    """Settle a receipt whose outcome is open (sending, unknown, or a rollback's) from its stored request id against the
    write journal and from the field, post or map read now; never sends anything. Returns the updated receipt, or None
    when it cannot be settled yet (no login, unreadable, the request still open)."""
    from .wp import WordPress, auth_for
    b = _backup(site, rec)
    if b is None or not auth_for(site.domain):
        return None
    wp = WordPress(site.domain)
    now = _state(site, rec, b, wp)
    rolling = rec["status"].startswith("rollback_")
    phase = _journal(site.domain, rec.get("rollback_request_id" if rolling else "request_id"), b.get("post_id"),
                     rec.get("begun_at") or rec.get("date") or "")
    if now is None or phase is None:
        return None
    if rolling:
        if now == "before":
            return finish(site, rec, "rolled_back", "Settled: WordPress holds the value before the repair again")
        if now == "after" and phase != "open":
            return finish(site, rec, rec.get("prior") or "unverified", "Settled: the rollback did not land; it may be asked again")
        if now == "other":
            return finish(site, rec, "superseded", "Settled: the value changed since; never sent again")
        return None
    if now == "after":
        return finish(site, rec, "unverified", "Settled: WordPress holds the repair (public re-check not repeated)")
    if phase == "open":
        return None
    if now == "before":
        if phase == "none":
            return finish(site, rec, NOT_SENT, "Settled: no request was sent; the approval may be applied again")
        if phase == "failed":
            return finish(site, rec, "failed", "Settled: WordPress refused the request; nothing changed")
        return finish(site, rec, "superseded", "Settled: WordPress holds the earlier value again; never sent again")
    return finish(site, rec, "superseded", "Settled: the post changed since; never sent again")


def _restore(site, rec, b, wp, holds=None):
    """Put the backed-up value back, only while WordPress still holds the repair's own value (the expect checks:
    never over someone else's edit). Call inside sharedlocks.restoring(). (state, detail): "changed" or "waiting"
    (nothing sent), "not_sent" (refused before the request), "done", "unverified" or "unknown"."""
    before, after, pid, kind = (b[k] for k in ("before", "after", "post_id", "post_kind"))
    url = rec["url"]

    def mark():
        if not rec["status"].startswith("rollback_"):
            rec["prior"] = rec["status"]
        finish(site, rec, "rollback_sending", "Rollback intent persisted")
        _reset(wp)
    try:
        if rec["kind"] == "one-h1":
            have = after if holds is None else holds
            post = wp.get(kind, pid)
            if not post or post["raw"] != have or exact_key(post["link"]) != exact_key(url):
                return "changed", "Content changed since repair; never overwrite another edit"
            mark()
            ok = wp.save(kind, pid, before, keep_modified=True, expect=have, url=url) == before
        elif rec["kind"] == "noindex-lift":
            current = (prune._read_state(wp, kind, pid) or {}).get("meta") or {}
            key, plugin = after["key"], after["plugin"]
            if key not in current or not prune._same(plugin, current[key], after["value"]):
                return "changed", "Robots field changed since repair"
            mark()
            got = prune._write_meta(wp, kind, pid, key, before["value"], url=url, expect_before={"value": after["value"]})
            if got.get("error") and not _sent(wp):
                return "not_sent", str(got["error"])
            ok = not got.get("error") and key in (got.get("meta") or {}) and prune._same(plugin, got["meta"][key], before["value"])
        else:
            if _helper_silent(wp):
                return "waiting", "The helper did not answer"
            red, why = consolidate.redirect_tool(wp)
            if not red:
                return "changed", why
            current = red.listing()
            if current is None:
                return "waiting", "Redirect map unreadable"
            if current.get(consolidate.redirect_key(after["path"])) != pid:
                return "changed", "Redirect changed since repair"
            mark()
            err = red.remove(after["path"], expect_post=pid)
            if err and not _sent(wp):
                return "not_sent", err
            ok = not err
    except Exception as exc:  # noqa: BLE001
        if rec["status"] == "rollback_sending" and not _sent(wp):
            return "not_sent", _why(exc)
        if rec["status"] != "rollback_sending":
            return "waiting", "Could not read the current value: " + _why(exc)
        return "unknown", "Reconcile rollback: " + type(exc).__name__
    finally:
        receipt = getattr(wp, "last_write_receipt", None)
        if rec["status"] == "rollback_sending" and isinstance(receipt, dict) and receipt.get("request_id"):
            rec["rollback_request_id"] = receipt["request_id"]
    return ("done", "Stored value restored") if ok else ("unverified", "Rollback outcome not verified")


def undo(ctx, site, rec, wp, why, holds=None):
    """C34 / v23 review: a live re-check that definitively failed undoes the repair at once, as a restore of the
    engine's own change (sharedlocks.restoring) with the same expect checks: "reverted", else "revert_failed" and one
    owner row. A re-check that could not judge stays "unverified" (never undone on no evidence)."""
    from . import sharedlocks
    if isinstance(holds, str):
        rec["saved_as"] = holds
    finish(site, rec, "unverified", why + "; undoing it at once", wp)
    b = _backup(site, rec)
    if b is None:
        state, detail = "changed", "Backup missing or inconsistent"
    else:
        with sharedlocks.restoring():
            state, detail = _restore(site, rec, b, wp, holds)
    if state == "done":
        return finish(site, rec, "reverted", f"{why}; undone at once ({detail})")
    finish(site, rec, "revert_failed", f"{why}; the undo did not complete ({state}: {detail})")
    _owner_row(getattr(ctx, "day", None), site, rec)
    return rec


def revert(ctx, site, rec, approved_at=None):
    """The owner's revert of one repair: an owner undo (sharedlocks.restoring, like cli.UNDO_COMMANDS) that keeps the
    expect checks. A refusal before anything was sent restores the receipt's status and waits (the decision stays
    pending), so a held lock never leaves an ambiguous receipt."""
    from . import control, sharedlocks
    from .wp import WordPress, auth_for

    def wait(detail):        # like approve: a revert decision waits at most 7 days, then expires with its reason
        if approved_at is None or fresh(ctx.day, approved_at):
            return result("waiting", detail)
        return result("expired", "Revert decision older than 7 days, not carried out: " + detail + "; ask again")
    if rec["status"] == "rolled_back":
        return result("rolled_back", "Already rolled back")
    if rec["status"] == "reverted":
        return result("rolled_back", "Already undone after its failed live re-check")
    if rec["status"] not in REVERTIBLE:
        return result("blocked", f"Nothing to roll back ({rec['status']}): " + rec["detail"])
    if site.domain in control.settings()["paused"] or not auth_for(site.domain):
        return wait("Site paused or login missing")
    if sharedlocks.mode() != "enforce" or not sharedlocks.settings()[0]:
        return wait("Shared write locks must be enforcing")
    b = _backup(site, rec)
    if b is None:
        return result("blocked", "Backup missing or inconsistent")
    wp = WordPress(site.domain)
    prior = rec["status"]
    with sharedlocks.restoring():
        state, detail = _restore(site, rec, b, wp, rec.get("saved_as"))
    if state == "changed":
        return result("blocked", detail)
    if state == "waiting":
        return wait(detail + "; tried again on the next run")
    if state == "not_sent":
        finish(site, rec, rec.get("prior") or prior, "Rollback not sent: " + detail)
        return wait("Rollback not sent, tried again on the next run: " + detail)
    if state == "done":
        return finish(site, rec, "rolled_back", detail)
    return finish(site, rec, "rollback_unverified" if state == "unverified" else "rollback_unknown", detail)
