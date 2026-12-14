"""C34: fingerprint-bound approval of individual prepared repairs, no bulk/live-page retirement."""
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
    return "p-" + hashlib.sha256(json.dumps([domain, kind, path, item], sort_keys=True).encode()).hexdigest()[:40]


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
    rows = []
    for p in sorted(store.data("prepared-applied", domain).glob("p-*.json")):
        if not ID.fullmatch(p.stem):
            continue
        rec = _read(domain, p.stem)
        if rec:
            rows.append({k: rec.get(k) for k in ("id", "site", "kind", "url", "to", "status", "detail", "date")})
    return rows


def result(status, detail):
    return {"status": status, "detail": detail}


def fresh(day, stamp):
    try:
        return 0 <= (day - date.fromisoformat(str(stamp)[:10])).days <= 7
    except ValueError:
        return False


def live(url):
    from .page import parse
    from .http import fetch_as
    r = fetch_as(fixer.busted(url), "Googlebot", follow=False, timeout=30, tries=2)
    if fixer._live_ok(r) or exact_key(fixer.unbusted(r.final_url or r.url)) != exact_key(url):
        return None
    return parse(url, r.text, r.status, r.headers)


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


def begin(ctx, site, pid, kind, item, before, after, post):
    p = store.path("backups", site.domain, pid + ".json")
    if p.exists():
        raise ValueError("Existing prepared backup; reconcile before sending again")
    store.write_json(p, {"url": item["url"], "kind": kind, "before": before, "after": after,
                         "post_id": post["id"], "post_kind": post["kind"]})
    rec = {"id": pid, "site": site.domain, "kind": kind, "url": item["url"], "to": item.get("to"),
           "date": str(ctx.day), "status": "sending", "detail": "Intent persisted before mutation"}
    store.write_json(_path(site.domain, pid), rec)
    return rec


def finish(site, rec, status, detail, wp=None):
    if wp is not None:
        receipt = getattr(wp, "last_write_receipt", None)
        if isinstance(receipt, dict):
            rec.update({k: receipt[k] for k in ("request_id", "op_id") if receipt.get(k)})
    rec.update(status=status, detail=detail)
    store.write_json(_path(site.domain, rec["id"]), rec)
    return rec


def apply(ctx, cfg, pid, approved_at, decision="approve"):
    from . import control, sharedlocks
    from .modules import updates
    from .wp import WordPress, auth_for
    for site in cfg.sites:
        existing = _read(site.domain, pid)
        if existing:
            if decision == "revert":
                return revert(site, existing)
            return result(existing["status"], "Existing receipt: " + existing["detail"] + "; never sent again")
    proposal = catalog(cfg.sites).get(pid)
    if decision != "approve" or not proposal:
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
    url = item["url"]
    if kind == "recovery-redirect":
        return redirect(ctx, site, wp, pid, item)
    pf = live(url)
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
        try:
            got = wp.save(post["kind"], post["id"], new, keep_modified=True, expect=post["raw"], url=url)
            now = live(url)
            ok = got == new and canonical(now, url) and not now.noindex and [_text(h) for h in now.h1s] == [_text(item["keep"])]
            return finish(site, rec, "verified" if ok else "unverified",
                          "Single original H1 verified on live page" if ok else "Save not publicly verified", wp)
        except Exception as exc:
            return finish(site, rec, "unknown", "Reconcile outcome: " + type(exc).__name__, wp)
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
    try:
        ans = prune._write_meta(wp, post["kind"], post["id"], key, after, url=url, expect_before={"value": prior})
        now = live(url)
        ok = not ans.get("error") and key in (ans.get("meta") or {}) and prune._same(plugin, ans["meta"][key], after) and canonical(now, url) and not now.noindex
        return finish(site, rec, "verified" if ok else "unverified",
                      "Public noindex removed; sitemap and indexation remain separate checks" if ok else "Public indexing directives not verified", wp)
    except Exception as exc:
        return finish(site, rec, "unknown", "Reconcile outcome: " + type(exc).__name__, wp)


def redirect(ctx, site, wp, pid, item):
    from .http import is_challenge
    url, to = item["url"], item["to"]
    response = consolidate._fetch(url, follow=False)
    if response.status != 404 or response.error or is_challenge(response.status, response.headers, response.text):
        return result("blocked", "Source not a confirmed 404; never retire a live page")
    pf = live(to)
    if not canonical(pf, to) or pf.noindex:
        return result("blocked", "Target not self-canonical indexable 200")
    post = wp.find(to)
    if not post or post["kind"] != "posts" or exact_key(post["link"]) != exact_key(to):
        return result("blocked", "Target not exact published WordPress post")
    red, why = consolidate.redirect_tool(wp)
    if not red:
        return result("blocked", why)
    path = urlsplit(url).path
    entries = red.listing()
    if entries is None or consolidate.redirect_key(path) in entries:
        return result("blocked", "Existing or unreadable redirect map; never overwrite")
    rec = begin(ctx, site, pid, "recovery-redirect", item, None, {"path": path, "post_id": post["id"]}, post)
    try:
        err = red.add(path, post["id"], absent=True)
        if err:
            return finish(site, rec, "unknown", err, wp)
        ok, how = consolidate.old_live(url, to)
        return finish(site, rec, "verified" if ok else "unverified", how, wp)
    except Exception as exc:
        return finish(site, rec, "unknown", "Reconcile outcome: " + type(exc).__name__, wp)


def revert(site, rec):
    from . import control, sharedlocks
    from .wp import WordPress, auth_for
    if rec["status"] == "rolled_back":
        return result("rolled_back", "Already rolled back")
    if rec["status"] not in ("verified", "unverified"):
        return result("blocked", "Ambiguous receipt: reconcile before rollback")
    if site.domain in control.settings()["paused"] or not auth_for(site.domain):
        return result("waiting", "Site paused or login missing")
    if sharedlocks.mode() != "enforce" or not sharedlocks.settings()[0]:
        return result("waiting", "Shared write locks must be enforcing")
    b = store.read_json(store.path("backups", site.domain, rec["id"] + ".json"), None)
    if not isinstance(b, dict) or b.get("url") != rec["url"] or b.get("kind") != rec["kind"]:
        return result("blocked", "Backup missing or inconsistent")
    wp = WordPress(site.domain)
    before, after, pid, kind = (b[k] for k in ("before", "after", "post_id", "post_kind"))
    url = rec["url"]
    try:
        if rec["kind"] == "one-h1":
            post = wp.get(kind, pid)
            if not post or post["raw"] != after or exact_key(post["link"]) != exact_key(url):
                return result("blocked", "Content changed since repair; never overwrite another edit")
            finish(site, rec, "rollback_sending", "Rollback intent persisted")
            ok = wp.save(kind, pid, before, keep_modified=True, expect=after, url=url) == before
        elif rec["kind"] == "noindex-lift":
            current = (prune._read_state(wp, kind, pid) or {}).get("meta") or {}
            key, plugin = after["key"], after["plugin"]
            if key not in current or not prune._same(plugin, current[key], after["value"]):
                return result("blocked", "Robots field changed since repair")
            finish(site, rec, "rollback_sending", "Rollback intent persisted")
            got = prune._write_meta(wp, kind, pid, key, before["value"], url=url, expect_before={"value": after["value"]})
            ok = not got.get("error") and key in (got.get("meta") or {}) and prune._same(plugin, got["meta"][key], before["value"])
        else:
            red, why = consolidate.redirect_tool(wp)
            if not red:
                return result("blocked", why)
            current = red.listing()
            if current is None or current.get(consolidate.redirect_key(after["path"])) != pid:
                return result("blocked", "Redirect changed since repair")
            finish(site, rec, "rollback_sending", "Rollback intent persisted")
            ok = not red.remove(after["path"], expect_post=pid)
        return finish(site, rec, "rolled_back" if ok else "rollback_unverified", "Stored value restored" if ok else "Rollback outcome not verified")
    except Exception as exc:
        return finish(site, rec, "rollback_unknown", "Reconcile rollback: " + type(exc).__name__)
