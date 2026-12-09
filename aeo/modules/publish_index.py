"""Skill: AEO Publish-to-Index Pipeline (daily, afternoon).

What went live: sitemap URLs that are new, or whose <lastmod> moved, since the previous run (these
sites publish through WordPress, not a repository). A lastmod that moved because of the engine's own save
(data/fixes/<domain>.json: FAQ markup, answer boxes, internal links, rel attributes; matched by the save's own time)
is not a publication: the fixer re-checked those pages itself. Each page is fetched as Googlebot and GPTBot and
checked for indexability, metadata, schema and sitemap coverage (FAQPage markup and llms.txt are not asked for:
Google's FAQ rich results ended on 2026-05-07 and Search does not use llms.txt). A bot challenge from this runner
makes a page unverifiable, never a fix. Report-only by default; with submit_to_index on, URLs that pass go to IndexNow (owned hosts only, existing
key only). Without INDEXNOW_KEY IndexNow is "not used": Bing URL Submission (bing.py) already covers Bing, so a missing
key is never reported as a problem or asked for. Search Console inspection runs only on pages edited 2+ days ago: Google cannot have recrawled a page
edited hours ago, so each new or changed page waits in data/publish/<domain>.json ("inspect": url -> due day) and
is inspected on the first run from that day. "Indexed" is counted only when inspection confirms it.
Changes wait in a durable queue ("pending", MAX_CHANGED_PER_RUN checks a run). Once per site, the run reconciles
what the old 40-URL cap dropped unchecked (lost_to_cap; state "reconciled": date and count) into that queue behind
fresh changes; those checks are logged as "recovered", not "published".
"""
from __future__ import annotations

import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlsplit

import requests

from datetime import date

from .. import coord, store
from ..config import Site, norm_url
from ..discover import read_robots, read_sitemaps
from ..http import BYPASS_HEADER, fetch, fetch_as, is_challenge, pmap
from ..page import parse
from ..quality import engine_saves
from ..searchdata import google_info, google_session, gsc_property, SC
from . import Ctx, publish

INDEXNOW = "https://api.indexnow.org/indexnow"
REFUSED = (401, 403, 429, 503)
INSPECT_AFTER_DAYS = 2      # URL Inspection only for pages edited at least this many days ago
INSPECT_PER_RUN = 50        # inspect() asks about this many URLs at most per run
INSPECT_WORKERS = 3         # URL Inspection calls in flight per property
MAX_CHANGED_PER_RUN = 40    # bounded crawl; unprocessed changes remain in the durable FIFO
INSPECT_KEEP_DAYS = 7       # a queued inspection still unanswered this long after it fell due is dropped
SAVE_WINDOW = timedelta(minutes=15)   # an engine save and the lastmod it set: clocks and the save itself
OLD_CAP = 40                # before the durable queue, every change past the 40th of a run was dropped unchecked
RECOVER_MARGIN_DAYS = 2     # a change that cap dropped has a lastmod no older than the first capped run minus this
RECOVER_PER_RUN = 80        # recovered URLs checked per run on top of fresh changes (about 4 s each: a backlog of
                            # hundreds clears in a few runs even when GitHub starts one run a day)
_CHECKED = re.compile(r"- (\d{4}-\d{2}-\d{2}) (?:published|recovered) (\S+?);")   # publish-index's Changelog line per check


def _lastmod_day(lastmod: str) -> date | None:
    try:
        return date.fromisoformat((lastmod or "")[:10])
    except ValueError:
        return None


def _instant(value: str) -> datetime | None:
    """A date-time with its offset (sitemap lastmods, the fixer's "at"); None for a bare date or a time without one."""
    if (value or "")[10:11] != "T":
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else None


def engine_saved(lastmod: str, records: list[dict]) -> bool:
    """Did this lastmod come from an engine save? `records` are the saves that could move a date
    (quality.engine_saves: saves that kept the date are not among them). When lastmod carries a time, only a save
    stamped with its own time ("at", UTC) within 15 minutes of it counts: a record without one cannot tell its save
    from a real edit later that day, so the page is checked. A lastmod without a time matches a save made that day."""
    d = _lastmod_day(lastmod)
    if d is None:
        return False
    moved = _instant(lastmod)
    for r in records:
        if moved is not None:
            at = _instant(str(r.get("at") or ""))
            if at is not None and abs(moved - at) <= SAVE_WINDOW:
                return True
        elif _lastmod_day(str(r.get("date", ""))) == d:
            return True
    return False


def check_url(site: Site, url: str, in_sitemap: bool = True, in_llms: bool | None = None) -> dict:
    """Fixes a new or updated page needs. `in_llms` is accepted for old callers and not checked."""
    g = fetch_as(url, "Googlebot")
    res = {"url": url, "googlebot": "fail", "gptbot": "fail", "schema": [], "sitemap": in_sitemap, "fixes": [], "unverifiable": ""}
    if is_challenge(g.status, g.headers, g.text):
        # Bot protection verifies crawlers by IP: a crawler name from this runner proves nothing about Googlebot.
        res.update(googlebot="unverifiable", gptbot="unverifiable",
                   unverifiable=f"bot challenge (HTTP {g.status}) to Googlebot's user agent from this runner")
        return res
    if g.status in REFUSED:
        browser = fetch(url, tries=2)
        if browser.status != 200 or is_challenge(browser.status, browser.headers, browser.text):
            res.update(googlebot="unverifiable", gptbot="unverifiable",
                       unverifiable=f"HTTP {g.status} to Googlebot's user agent and {browser.status or browser.error} to a browser from this runner")
        else:
            res["fixes"].append(f"let Googlebot fetch the page (Googlebot's user agent gets {g.status}, a browser gets 200)")
        return res
    if g.status != 200 or not g.is_html:
        res["fixes"].append(f"restore HTTP 200 (Googlebot got {g.status or g.error})")
        return res
    gpt = fetch_as(url, "GPTBot")
    p = parse(url, g.text, g.status, g.headers)
    p.final_url = g.final_url
    q = parse(url, gpt.text, gpt.status, gpt.headers) if gpt.status == 200 and gpt.is_html else None
    gpt_walled = is_challenge(gpt.status, gpt.headers, gpt.text)
    fx = res["fixes"]
    if p.noindex:
        fx.append("remove noindex")
    if not p.canonical or norm_url(p.canonical) != norm_url(g.final_url):
        fx.append("make the canonical self-referencing")
    if not p.title:
        fx.append("add a <title>")
    elif len(p.title) > 65:
        fx.append(f"shorten the title ({len(p.title)} chars)")
    if not p.meta_description:
        fx.append("add a meta description")
    elif len(p.meta_description) > 165:
        fx.append(f"shorten the meta description ({len(p.meta_description)} chars)")
    if len(p.h1s) != 1:
        fx.append(f"use exactly one H1 (found {len(p.h1s)})")
    if p.jsonld_errors:
        fx.append("fix JSON-LD that does not parse")
    is_post = bool(p.published) or p.word_count >= 600
    if is_post and not p.has_type("Article", "BlogPosting", "NewsArticle", "Review", "HowTo", "Recipe"):
        fx.append("add Article/BlogPosting schema")
    if p.og_image:
        og = fetch(p.og_image, head=True, tries=1, timeout=15)
        if og.status != 200:
            fx.append(f"fix og:image ({og.status or og.error})")
        elif p.og_image_logo:
            fx.append("set an og:image from the page, not the site logo")
    else:
        fx.append("set an og:image")
    gpt_ok = q is not None and q.text_chars > 1500 and not q.noindex
    if not gpt_ok and not gpt_walled:
        fx.append(f"serve GPTBot the full page ({q.text_chars if q else gpt.status} chars)")
    brand_ok = any(b.lower() in (p.title + " " + p.og_title + " " + " ".join(str(b2.get('name', '')) for b2 in p.schema_of('Organization', 'WebSite'))).lower()
                   for b in site.brand_names)
    if not brand_ok:
        fx.append(f'write the brand as "{site.brand_names[0]}" in the title or schema')
    internal = [u for u in p.internal_links if norm_url(u) != norm_url(url)][:8]
    dead = [h.url for h in pmap(lambda u: fetch(u, head=True, tries=1, timeout=12), internal, workers=4) if h.status in (404, 410)]
    if dead:
        fx.append(f"fix {len(dead)} broken internal link(s), e.g. {dead[0]}")
    if not in_sitemap:
        fx.append("add to the sitemap")
    res.update({"googlebot": "pass" if not p.noindex else "fail", "gptbot": "unverifiable" if gpt_walled else ("pass" if gpt_ok else "fail"),
                "schema": p.jsonld_types[:4], "title": p.title})
    return res


NOT_USED = "not used"     # no INDEXNOW_KEY: Bing URL Submission (bing.py) covers Bing; not a problem, never an ask


def indexnow_submit(site: Site, urls: list[str], log=print) -> str:
    key = os.environ.get("INDEXNOW_KEY", "").strip()
    if not key:
        return NOT_USED
    by_host: dict[str, list[str]] = {}
    for u in urls:
        host = urlsplit(u).netloc
        if site.owns(host):  # never submit third-party URLs
            by_host.setdefault(host, []).append(u)
    codes = []
    for host, batch in by_host.items():
        kf = fetch(f"https://{host}/{key}.txt", tries=2)
        if kf.status != 200 or kf.text.strip() != key:
            codes.append(f"{host}: key file missing")
            continue
        try:
            r = requests.post(INDEXNOW, json={"host": host, "key": key, "keyLocation": f"https://{host}/{key}.txt", "urlList": batch[:10000]},
                              headers={"Content-Type": "application/json; charset=utf-8"}, timeout=60)
            codes.append(str(r.status_code))
        except requests.RequestException as exc:
            codes.append(type(exc).__name__)
    return ",".join(codes) or "nothing to submit"


def inspect(site: Site, urls: list[str], log=print) -> dict[str, str]:
    if not google_info() or not urls:
        return {}
    try:
        sess = google_session(SC)
        prop = gsc_property(sess, site)
    except Exception as exc:
        log(f"[{site.domain}] inspection unavailable: {exc}")
        return {}
    if not prop:
        return {}
    quota = threading.Event()   # the first 429 stops the run's inspections: calls not yet started are not made

    def one(u: str) -> str | None:
        if quota.is_set():
            return None
        try:
            r = sess.post("https://searchconsole.googleapis.com/v1/urlInspection/index:inspect", json={"inspectionUrl": u, "siteUrl": prop}, timeout=90)
            if r.status_code == 429:
                quota.set()
                return "quota"
            s = r.json().get("inspectionResult", {}).get("indexStatusResult", {})
            return "indexed" if s.get("verdict") == "PASS" else (s.get("coverageState") or s.get("verdict") or f"HTTP {r.status_code}")
        except Exception as exc:
            return type(exc).__name__

    batch = urls[:INSPECT_PER_RUN]
    return {u: v for u, v in zip(batch, pmap(one, batch, workers=INSPECT_WORKERS)) if v is not None}


def fix_kind(fix: str) -> str:
    """One tracker row per kind of fix: the fix text without its per-page details (parentheses, the example, counts).
    Digits inside words and codes stay: "use exactly one H1", "restore HTTP 200"."""
    kind = re.sub(r"\s*\(.*?\)|, e\.g\. \S+", "", fix)
    kind = re.sub(r"(?<!\S)\d+(?=\s)", "", kind)     # a count before a word: "fix 3 broken internal link(s)"
    return re.sub(r"\s+", " ", kind).strip()


# Tracker keys the old kind rule (every digit stripped) produced, and the key the same fix has now.
MANGLED_KINDS = {"use exactly one H": "use exactly one H1", "restore HTTP": "restore HTTP 200",
                 "fix  broken internal link": "fix broken internal link"}


def migrate_kind_keys(domain: str) -> int:
    """Re-key this site's open publish-to-index rows that carry a digit-stripped kind, so the next recurrence of the
    same fix updates them instead of opening a twin. Idempotent. Returns how many rows changed."""
    with store.LOCK:
        rows = store.actions()
        n = 0
        for r in rows:
            old = str(r.get("key") or "").removeprefix("publish ")
            if r.get("site") != domain or r.get("source") != "publish-to-index" or r.get("status") == "done" or old not in MANGLED_KINDS:
                continue
            new = MANGLED_KINDS[old]
            r["key"] = f"publish {new}"
            if str(r.get("action", "")).startswith(old + " "):
                r["action"] = new + r["action"][len(old):]
            n += 1
        if n:
            store.save_actions(rows)
    return n


def checked_history(domain: str) -> tuple[set[str], dict[str, int]]:
    """The URLs publish-index has checked (norm_url), from its own Changelog lines ("published" for a change,
    "recovered" for a URL the reconciliation queued: the standup counts only the first as shipped), and checks per day."""
    urls: set[str] = set()
    per_day: dict[str, int] = {}
    for line in store.get_section(domain, "Changelog").splitlines():
        m = _CHECKED.match(line)
        if m:
            urls.add(norm_url(m.group(2)))
            per_day[m.group(1)] = per_day.get(m.group(1), 0) + 1
    return urls, per_day


def lost_to_cap(site: Site, sitemap: dict, known: dict[str, str], queued: set[str]) -> tuple[list[str], str | None]:
    """The one-time reconciliation: sitemap URLs the old `changed[:40]` dropped. It saved every change into `known`
    but checked only the first 40, so a dropped URL is in `known`, still in the sitemap and owned, has no "published"
    Changelog line, and its saved lastmod is no older than the first day with 40 checks (minus a margin). Sites that
    never had a 40-check day lost nothing. Returns (URLs in sitemap order, that first capped day)."""
    checked, per_day = checked_history(site.domain)
    capped = sorted(d for d, n in per_day.items() if n >= OLD_CAP)
    if not capped or not known:
        return [], None
    since = str(date.fromisoformat(capped[0]) - timedelta(days=RECOVER_MARGIN_DAYS))
    queued_norm = {norm_url(u) for u in queued}
    out, seen = [], set()
    for u in sitemap:
        k = norm_url(u)
        if k in seen or k in checked or k in queued_norm or k not in known or not site.owns(u):
            continue
        lastmod = str(known.get(k) or "")[:10]
        if not lastmod or lastmod >= since:      # no lastmod: nothing rules the drop out
            out.append(u)
            seen.add(k)
    return out, capped[0]


def run(ctx: Ctx, site: Site, submit: bool = True) -> dict:
    """`submit` False (v13: control failed this run): every check and the report run, nothing goes to IndexNow."""
    day = ctx.day
    spath = store.data("publish", f"{site.domain}.json")
    state = store.read_json(spath, {}) or {}
    robots = read_robots(site)
    sitemap = read_sitemaps(site, robots)
    if not sitemap:
        store.log_run("publish_index", site.domain, "sitemap unreachable; nothing checked", day)
        return {"urls": 0}
    known: dict[str, str] = state.get("known", {})
    since = state.get("last_run") or (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    saves = engine_saves(site.domain, since[:10]) if known else {}
    changed, engine_only = [], []
    for u, e in sitemap.items():
        k = norm_url(u)
        if not site.owns(u):
            continue
        if known and k not in known:
            changed.append(u)
        elif e.lastmod and e.lastmod != known.get(k) and (e.lastmod >= since[:10] if not known else True):
            (engine_only if engine_saved(e.lastmod, saves.get(k, [])) else changed).append(u)
    # Snapshot all discovered changes, but never confuse discovery with completed checks.
    # Persist a bounded-work FIFO before network I/O; a crash or a large sitemap update
    # must not silently acknowledge URLs that were not checked. Removed/foreign URLs
    # are not retried. Older backlog is drained first, without duplicate checks.
    newly_changed = changed

    def live(u) -> bool:
        return isinstance(u, str) and u in sitemap and site.owns(u)

    # Once per site: URLs the old 40-URL cap dropped join the queue behind it (state["reconciled"] says it ran).
    # They wait in "recovering" (also in "pending") with their own allowance of RECOVER_PER_RUN a run beside the
    # MAX_CHANGED_PER_RUN fresh changes, so neither starves the other. Nothing is re-checked, nothing is queued for inspection.
    reconciled = state.get("reconciled")
    recovered: list[str] = []
    if not isinstance(reconciled, dict):
        recovered, capped_since = lost_to_cap(site, sitemap, known, set(newly_changed) | set(state.get("pending") or []))
        reconciled = {"date": str(day), "count": len(recovered), "capped_since": capped_since}
        if recovered:
            store.log_run("publish_index", site.domain, f"reconciled: {len(recovered)} sitemap URL(s) the old {OLD_CAP}-URL "
                          f"cap skipped since {capped_since} queued for checking", day)
    fresh_now = set(newly_changed)
    recovering = [u for u in dict.fromkeys([*(state.get("recovering") or []), *recovered]) if live(u) and u not in fresh_now]
    held = set(recovering)
    fresh = list(dict.fromkeys([u for u in (state.get("pending") or []) if live(u) and u not in held] + newly_changed))
    pending = fresh + recovering
    changed = fresh[:MAX_CHANGED_PER_RUN] + recovering[:RECOVER_PER_RUN]
    # Google cannot have recrawled a page edited hours ago, and a changed page is "changed" on one run only: its
    # inspection waits in the state until INSPECT_AFTER_DAYS after its lastmod, and runs on the first run from then
    expired = str(day - timedelta(days=INSPECT_KEEP_DAYS))
    queue: dict[str, str] = {u: d for u, d in (state.get("inspect") or {}).items() if isinstance(d, str) and d >= expired}
    for u in newly_changed:
        queue[u] = str((_lastmod_day(sitemap[u].lastmod) or day) + timedelta(days=INSPECT_AFTER_DAYS))

    def save_state() -> None:
        store.write_json(spath, {"last_run": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                 "known": {norm_url(u): e.lastmod for u, e in sitemap.items() if site.owns(u)},
                                 "pending": pending, "inspect": queue, "recovering": recovering, "reconciled": reconciled},
                         indent=None)

    def inspect_due() -> dict[str, str]:
        due = [u for u, d in sorted(queue.items(), key=lambda kv: (kv[1], kv[0])) if d <= str(day)][:INSPECT_PER_RUN]
        started = time.monotonic()
        answers = inspect(site, due, ctx.log) if due else {}
        if due:
            ctx.log(f"[{site.domain}] publish-index: URL Inspection of {len(due)} due URL(s): {len(answers)} answered "
                    f"in {time.monotonic() - started:.1f} s" + (" (quota reached)" if "quota" in answers.values() else ""))
        for u, v in answers.items():
            if v != "quota":       # out of quota: asked again on the next run
                queue.pop(u, None)
        save_state()
        return answers

    save_state()
    migrate_kind_keys(site.domain)
    if engine_only:
        ctx.log(f"[{site.domain}] publish-index: {len(engine_only)} lastmod change(s) were the engine's own saves; not re-checked")
    if not changed:
        gsc = inspect_due()
        if gsc:
            store.prepend_section(site.domain, "Changelog", [f"- {day} GSC inspection of {u}: {v}" for u, v in gsc.items()], keep=1500)
        indexed = sum(1 for v in gsc.values() if v == "indexed")
        store.log_run("publish_index", site.domain, "no public URLs changed" + (f" ({len(engine_only)} engine saves skipped)" if engine_only else "")
                      + (f"; GSC inspected {len(gsc)}, {indexed} indexed" if gsc else ""), day)
        # nothing queued means nothing recovered or recovering either: the result keeps its old shape
        return {"urls": 0, "engine_saves_skipped": len(engine_only), "inspected": len(gsc), "indexed": indexed}
    results = pmap(lambda u: check_url(site, u, True), changed, workers=min(site.concurrency, 3))
    completed = {r["url"] for r in results}
    pending = [u for u in pending if u not in completed]
    recovering = [u for u in recovering if u not in completed]
    if pending:
        ctx.log(f"[{site.domain}] publish-index: {len(pending)} changed URL(s) still queued for checking")
    checked = [r for r in results if not r["unverifiable"]]
    unverifiable = [r for r in results if r["unverifiable"]]
    passing = [r["url"] for r in checked if not r["fixes"] or all(f.startswith(("shorten", "set an og", "write the brand")) for f in r["fixes"])]
    may_submit, submit = submit, "report-only"
    if ctx.cfg.submit_for(site) and not os.environ.get("INDEXNOW_KEY", "").strip():
        submit = NOT_USED      # no key: IndexNow is not part of the pipeline, whatever a sibling engine sent
    elif ctx.cfg.submit_for(site) and not may_submit:
        submit = "not sent: control failed this run"
    elif ctx.cfg.submit_for(site):
        co = coord.active()
        to_send = passing
        if co is not None:
            when = {u: str(sitemap[u].lastmod or "")[:10] for u in passing if u in sitemap}
            to_send = [u for u in passing if co.should_submit(site.domain, u, "indexnow", changed=when.get(u) or None,
                                                               today=day, include_self=False).go]
            if len(to_send) < len(passing):
                ctx.log(f"[{site.domain}] IndexNow: {len(passing) - len(to_send)} URL(s) already sent by a sibling engine since they changed")
        submit = (indexnow_submit(site, to_send, ctx.log) if to_send
                  else "sent by a sibling engine" if passing else "nothing to submit")
        if co is not None and to_send and all(c in ("200", "202") for c in str(submit).split(",")):
            co.record(site.domain, "indexnow", to_send, day)
    gsc = inspect_due()
    indexed = sum(1 for v in gsc.values() if v == "indexed")
    need_fix = [r for r in checked if r["fixes"]]

    def gsc_state(u: str) -> str:
        return gsc.get(u) or (f"inspection queued for {queue[u]}" if u in queue else "not inspected")

    used = submit != NOT_USED       # without a key IndexNow is simply not part of the pipeline: not mentioned per page

    def indexnow(u: str) -> str:
        return (f"IndexNow {submit if u in passing else 'skipped'}, " if used else "")

    log_lines = [f"- {day} {'recovered' if r['url'] in held else 'published'} {r['url']}; "
                 + (f"unverifiable from this runner: {r['unverifiable']}" if r["unverifiable"] else
                    f"indexing: {indexnow(r['url'])}GSC {gsc_state(r['url'])}")
                 + (f"; fixes: {'; '.join(r['fixes'])}" if r["fixes"] else "") for r in results]
    log_lines += [f"- {day} GSC inspection of {u}: {v}" for u, v in gsc.items() if u not in changed]
    store.prepend_section(site.domain, "Changelog", log_lines, keep=1500)
    head = (f"*Publish-to-index — {store.fmt_short(day)}* · {len(results)} URLs checked"
            + (f" · {indexed} of {len(gsc)} inspected indexed" if gsc else "") + f" · {len(need_fix)} need a fix"
            + (f" · {len(unverifiable)} unverifiable" if unverifiable else "")
            + (f" · {len(pending)} checks queued" if pending else "")
            + (f" · {len(recovered)} URLs the old {OLD_CAP}-URL cap skipped recovered" if recovered else ""))
    # the crawler classifies what this runner cannot see from Google's own fetch: where that covers the site, the
    # pages wait for Google's crawl and the owner is not asked for a bypass
    crawl_state = store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}
    vantage = crawl_state.get("vantage") if isinstance(crawl_state, dict) else None
    # only a vantage record from today's or yesterday's crawl counts: an older one says nothing about today's wall
    covered = (isinstance(vantage, dict) and vantage.get("covered") is True
               and str(vantage.get("day") or "") in (str(day), str(day - timedelta(days=1))))
    walled = (f"Owner: let the autopilot runner past bot protection ({len(unverifiable)} pages unverifiable, see the action queue)"
              if unverifiable and not covered else "")
    if not need_fix:
        lines = [head, f"Do next: {walled or 'nothing.'}",
                 f"{len(checked)} URLs passed every check" + (f" · IndexNow {submit}" if used else "")
                 + (f" · {len(engine_only)} engine saves skipped" if engine_only else "")]
    else:
        lines = [head, "*Do next*"]
        for i, r in enumerate(need_fix[:3], 1):
            owner = "Eng" if any(w in r["fixes"][0] for w in ("schema", "canonical", "noindex", "200", "GPTBot", "Googlebot", "H1", "sitemap")) else "agent"
            lines.append(f"{i}. {owner}: {r['fixes'][0]} — {r['url']}")
        if walled:
            lines.append(f"{min(len(need_fix), 3) + 1}. {walled}")
        lines.append("*Why*")
        for r in sorted(checked, key=lambda r: -len(r["fixes"]))[:5]:
            lines.append(f"• {r['url']} · Googlebot {r['googlebot']} · GPTBot {r['gptbot']} · schema {'/'.join(r['schema']) or 'none'} · "
                         f"sitemap {'pass' if r['sitemap'] else 'fail'} · "
                         + (f"IndexNow {submit if r['url'] in passing else 'skipped'} · " if used else "") + f"GSC {gsc_state(r['url'])}")
        if len(checked) > 5:
            lines.append(f"{len(checked) - len(need_fix)} more passed all checks")
        lines.append(f"Details → {ctx.master_link(site, 'Changelog')}")
    if unverifiable and not covered:   # same key as the crawler's: one owner action per site, whichever module sees it first
        store.add_action(site.domain, f"Bot protection stops the autopilot's checks on {len(unverifiable)} new/updated page(s), so they "
                         f"were not checked: add a WAF rule that skips challenges when header {BYPASS_HEADER} equals the AEO_BYPASS_TOKEN secret",
                         "publish-to-index", "Owner", link=unverifiable[0]["url"], evidence=unverifiable[0]["unverifiable"],
                         impact=150.0, when=day, key=f"crawler vantage {site.domain}")
    # one tracker row per kind of fix, not per URL
    groups: dict[str, list[str]] = {}
    for r in need_fix:
        for fx in r["fixes"]:
            kind = fix_kind(fx)
            groups.setdefault(kind, []).append(r["url"])
    for kind, urls in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:4]:
        store.add_action(site.domain, f"{kind} on {len(urls)} new/updated page(s), e.g. {urlsplit(urls[0]).path}", "publish-to-index", "Eng",
                         link=urls[0], evidence=f"{day}: {len(urls)} pages", impact=10.0 + 2 * len(urls), when=day, key=f"publish {kind}")
    return {"urls": len(results), "need_fix": len(need_fix), "indexed": indexed, "submit": submit, "unverifiable": len(unverifiable),
            "engine_saves_skipped": len(engine_only), "inspected": len(gsc), "pending_checks": len(pending),
            "recovered": len(recovered), "recovery_pending": len(recovering),
            "post": publish(ctx, "publish-index", site, lines)}
