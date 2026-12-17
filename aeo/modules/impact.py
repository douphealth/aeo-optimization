"""Impact (weekly, Monday): did the changes work? Search Console before/after for every change.

Changes come from:
  - the fixer's log (data/fixes/<domain>.json): FAQ markup, quick answers, internal links (on the target), SEO fields
    written through the helper ("fix": "seo_meta"), refreshes
  - published content refreshes (data/refresh/<domain>.json), as fix:refresh, once with the fixer's record
  - actions closed as done that name a page: by the owner ("done by ... via ...", "closed by hand") or on the audit's
    evidence ("audit ...: ... resolved"), from the tracker and its archive (priority.history), as action:<source>
  - the crawl: a page whose title, H1 or meta description changed since the engine last saw it, e.g. a
    CTR rewrite from the plan done by hand. Recorded with the date it was first seen.
For each change, "before" is the newest archived 28-day window that ended before it and "after" is the
first window starting 7+ days after it (Google needs time to recrawl). The rest of the site over the same
two windows is the control, so a sitewide swing is not credited to the change. By fix type: changes
measured and the median lift (page change minus control change). Correlation, not proof; posts say so.
A measurement whose span (before window start to after window end) overlaps a Google core or spam rollout is
marked confounded with the update's name: still listed, never counted as a win, a loss or in the medians.
Until the full windows exist, an early read compares the page's Search Console clicks in the 14 days after the change
with the 14 days before (gsc_page_daily.csv), against the rest of the site: labelled "early", never a win or a loss.
by_type keeps the unconfounded lifts (`lifts`), which the 90-day plan blends into its confidence once there are 5.
Each change also carries its page's URL Inspection state before it and INDEX_DAYS after (`index`, from the inspection
log this module keeps), and what_works adds per kind an index and crawl read against matched unchanged pages and Bing
clicks and impressions per week (see the notes above `index_read` and `what_works`).
"""
from __future__ import annotations

import csv
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from statistics import median

import re

from .. import experiment, priority, store
from ..config import Site, norm_url
from ..searchdata import page_daily, windows_archived
from . import Ctx, publish, updates

SETTLE_DAYS = 7
MIN_CONTROL_CLICKS = 20
EARLY_DAYS = 14
# a close that records a change on the page: the owner's own close or the audit seeing the issue gone
CHANGE_CLOSE = re.compile(r"(?:^|· )done: (?:done by [^·]+? via \w+|closed by hand|audit \S+: [^·]*(?:resolved|present))")
# a fix record (the fixer's, or a published refresh) and the tracker close or crawl edit of the same page within this
# many days are one change: counted once, as the fix
DEDUP_DAYS = 3
FIX_RECORDS = ("fixer", "refresh")


def page_metrics(path: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    with path.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            k = norm_url(r.get("page", ""))
            a = out.setdefault(k, {"clicks": 0.0, "impressions": 0.0, "wpos": 0.0})
            c, i = float(r.get("clicks") or 0), float(r.get("impressions") or 0)
            a["clicks"] += c
            a["impressions"] += i
            a["wpos"] += float(r.get("position") or 0) * i
    return out


def _summ(a: dict | None) -> dict:
    a = a or {"clicks": 0.0, "impressions": 0.0, "wpos": 0.0}
    i = a["impressions"]
    return {"clicks": round(a["clicks"]), "impressions": round(i), "position": round(a["wpos"] / i, 1) if i else None,
            "ctr": round(a["clicks"] / i, 4) if i else None}


def _pct(now: float, before: float) -> float | None:
    return None if before <= 0 else (now - before) / before


def measure(change: dict, windows: list[tuple[date, date, Path]], cache: dict, others: list[tuple[str, str]] = ()) -> dict:
    """Before/after for one change. `others` are (date, norm url) of every tracked change: pages changed between
    the two windows are left out of the control, so a sitewide edit is not compared with itself."""
    d = date.fromisoformat(change["date"])
    # a crawl-detected edit happened after `since` (the old value's last sighting) and by `date` (the first sighting
    # of the new one): the before window must end by `since`
    since = date.fromisoformat(change["since"]) if change.get("since") else d - timedelta(days=1)
    before = [w for w in windows if w[1] <= since]
    after = [w for w in windows if w[0] >= d + timedelta(days=SETTLE_DAYS)]
    if not before:
        return {**change, "status": "no window before the change"}
    if not after:
        ready = d + timedelta(days=SETTLE_DAYS + 28 + 3)
        return {**change, "status": f"measuring: first full window after the change ends about {ready}"}
    b, a = before[-1], after[0]
    for w in (b, a):
        if w[2] not in cache:
            cache[w[2]] = page_metrics(w[2])
    k = norm_url(change["url"])
    excluded = {u for dd, u in others if str(b[1]) < dd <= str(a[1])} | {k}
    pb, pa = cache[b[2]].get(k), cache[a[2]].get(k)
    site_b = sum(v["clicks"] for kk, v in cache[b[2]].items() if kk not in excluded)
    site_a = sum(v["clicks"] for kk, v in cache[a[2]].items() if kk not in excluded)
    sb, sa = _summ(pb), _summ(pa)
    # the rest of the site is a usable control only with enough clicks in it
    control = _pct(site_a, site_b) if site_b >= MIN_CONTROL_CLICKS else None
    page_change = _pct(sa["clicks"], sb["clicks"])
    lift = None if page_change is None or control is None else round(page_change - control, 3)
    # absolute gain against what the site's trend predicts (the raw change when there is no usable control);
    # defined even when the page had 0 clicks before
    gain = round(sa["clicks"] - sb["clicks"] * (1 + (control or 0)), 1)
    return {**change, "status": "measured", "before_window": f"{b[0]}..{b[1]}", "after_window": f"{a[0]}..{a[1]}",
            "before": sb, "after": sa, "page_change": None if page_change is None else round(page_change, 3),
            "control_change": None if control is None else round(control, 3), "lift": lift, "click_gain": gain,
            "control": "rest of site" if control is not None else f"none (rest of site under {MIN_CONTROL_CLICKS} clicks)"}


def confound(m: dict) -> dict:
    """Mark a measurement whose before..after span overlaps a Google core or spam rollout. Re-checked every run, so
    results measured before an update was on record are marked too."""
    if m.get("status") != "measured" or not (m.get("before_window") and m.get("after_window")):
        return m
    try:
        start = date.fromisoformat(m["before_window"].split("..")[0])
        end = date.fromisoformat(m["after_window"].split("..")[-1])
    except ValueError:
        return m
    hits = updates.overlaps(start, end)
    out = {k: v for k, v in m.items() if k != "confounded"}
    if hits:
        out["confounded"] = ", ".join(u.get("name", "") for u in hits)
    return out


def early_read(change: dict, daily: list[dict], others: list[tuple[str, str]] = ()) -> dict | None:
    """The page's clicks in the EARLY_DAYS days after the change against the EARLY_DAYS before, with the rest of the site
    (pages changed in that span left out) as the control. None until the daily data covers the days after."""
    if not daily:
        return None
    d = date.fromisoformat(change["date"])
    b0, b1 = d - timedelta(days=EARLY_DAYS), d - timedelta(days=1)
    a0, a1 = d + timedelta(days=1), d + timedelta(days=EARLY_DAYS)
    if max(r["date"] for r in daily) < str(a1) or min(r["date"] for r in daily) > str(b0):
        return None
    k = norm_url(change["url"])
    excluded = {u for dd, u in others if str(b0) <= dd <= str(a1)} | {k}
    page, site = {"b": 0.0, "a": 0.0}, {"b": 0.0, "a": 0.0}
    for r in daily:
        side = "b" if str(b0) <= r["date"] <= str(b1) else "a" if str(a0) <= r["date"] <= str(a1) else None
        if side is None:
            continue
        u = norm_url(r["page"])
        if u == k:
            page[side] += r["clicks"]
        elif u not in excluded:
            site[side] += r["clicks"]
    control = _pct(site["a"], site["b"]) if site["b"] >= MIN_CONTROL_CLICKS else None
    change_ = _pct(page["a"], page["b"])
    return {"label": "early", "window": f"{b0}..{b1} vs {a0}..{a1}", "before_clicks": round(page["b"]),
            "after_clicks": round(page["a"]), "page_change": None if change_ is None else round(change_, 3),
            "control_change": None if control is None else round(control, 3),
            "lift": None if change_ is None or control is None else round(change_ - control, 3)}


def other_changes(site: Site) -> list[dict]:
    """Published refreshes and the done actions that changed a page (CHANGE_CLOSE), as changes to measure."""
    out = []
    for rec in (store.read_json(store.data("refresh", f"{site.domain}.json"), {}) or {}).get("items", []) or []:
        res = rec.get("result") or {}
        # a record "already in the post" (saved False) changed nothing that day (v13)
        if isinstance(rec, dict) and rec.get("status") == "published" and rec.get("url") and res.get("date") and (
                res.get("saved") is not False):
            out.append({"date": str(res["date"])[:10], "url": rec["url"], "type": "fix:refresh", "from": "",
                        "to": f"refresh {rec.get('id', '')}"[:160], "source": "refresh"})
    for r in priority.history(site.domain):
        link = str(r.get("link") or "")
        if r.get("status") == "done" and r.get("done") and link.startswith("http") and site.owns(link) \
                and CHANGE_CLOSE.search(str(r.get("evidence") or "")):
            out.append({"date": str(r["done"])[:10], "url": link, "type": f"action:{r.get('source', '')}", "from": "",
                        "to": f"#{r.get('id')} {str(r.get('action', ''))[:140]}", "source": "tracker"})
    return out


def _day(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def dedupe(changes: list[dict]) -> list[dict]:
    """Drop a tracker close or a crawl edit of a page that a fix record changed within DEDUP_DAYS days: the fixer's
    answer box and the audit seeing the answer, or its title and the crawl seeing the new title, are one change, and
    counting both would count its lift twice (plan.OBSERVED). The fix record is kept."""
    fixed: dict[str, list[date]] = {}
    for c in changes:
        if c.get("source") in FIX_RECORDS and _day(c.get("date")):
            fixed.setdefault(norm_url(str(c.get("url") or "")), []).append(_day(c["date"]))
    out = []
    for c in changes:
        d = _day(c.get("date"))
        if c.get("source") not in FIX_RECORDS and d and any(abs((d - f).days) <= DEDUP_DAYS
                                                           for f in fixed.get(norm_url(str(c.get("url") or "")), [])):
            continue
        out.append(c)
    return out


SIBLINGS_UNKNOWN = "unknown"


def sibling_edits(domain: str) -> dict[str, list[tuple[str, str]]] | str:
    """norm_url -> [(day, repo)] of the sibling engines' saves read by this run's coordination; SIBLINGS_UNKNOWN when
    coordination is not running or cannot be read (v21 review: unknown is never "none": what-works does not judge)."""
    from .. import coord
    co = coord.active()
    if co is None:
        return SIBLINGS_UNKNOWN
    try:
        return co.sibling_edits(domain)
    except Exception:          # unreadable siblings: nothing is known (never guessed)
        return SIBLINGS_UNKNOWN


def _known(sib) -> dict:
    return sib if isinstance(sib, dict) else {}


def sibling_in(sib: dict, url: str, start: str, end: str) -> str:
    """The sibling save of `url` dated inside start..end, as "<repo> on <day>", or ""."""
    hits = sorted((d, r) for d, r in sib.get(norm_url(url), []) if start <= d <= end)
    return f"{hits[-1][1].rsplit('/', 1)[-1]} on {hits[-1][0]}" if hits else ""


def confound_sibling(m: dict, sib: dict) -> dict:
    """Mark a measurement whose before..after span holds a sibling engine's save of the page (v17, C26.G): its lift is
    not this engine's alone. Listed, never counted (as an update confounder)."""
    if m.get("status") != "measured" or not (m.get("before_window") and m.get("after_window")):
        return m
    hit = m.get("sibling_edit") or sibling_in(sib, str(m.get("url") or ""), m["before_window"].split("..")[0],
                                              m["after_window"].split("..")[-1])
    if not hit:
        return m
    # kept on the record: the siblings' claims age out of their files, the confounder does not
    return {**m, "sibling_edit": hit, "confounded": m.get("confounded") or f"sibling edit ({hit})"}


def detect_edits(site: Site, audit_rows: dict, day: date, sib: dict | None = None) -> list[dict]:
    """Title / H1 / meta description changes since the last run, as changes to measure. A change on a page a sibling
    engine saved between the two sightings is that engine's (v17, C26.G): left out, never measured as ours."""
    p = store.data("impact", "seen", f"{site.domain}.json")
    seen = store.read_json(p, {}) or {}
    now = {k: {"title": r.get("title", ""), "h1": r.get("h1", ""), "meta": r.get("meta_description", ""), "checked": r.get("checked") or str(day)}
           for k, r in audit_rows.items() if r.get("status") == 200}
    changes = []
    for k, cur in now.items():
        old = seen.get(k)
        if not old:
            continue
        for field in ("title", "h1", "meta"):
            if old.get(field) and cur[field] and old[field] != cur[field]:
                if sib and sibling_in(sib, audit_rows[k]["url"], str(old.get("checked") or ""), str(cur["checked"])):
                    continue
                # the edit happened after the old value was last seen and by the crawl that first saw the new one
                changes.append({"date": cur["checked"], "since": old.get("checked") or "", "url": audit_rows[k]["url"],
                                "type": f"edit:{field}", "from": old[field][:160], "to": cur[field][:160], "source": "crawl"})
    # pages missing from this audit keep their last known values, so a page that drops out and returns is not an "edit"
    store.write_json(p, {**seen, **now}, indent=None)
    return changes


def run(ctx: Ctx, site: Site, write: bool = True, why_not: str = "--no-fix") -> dict:
    """`write` False (--no-fix, or control failed: `why_not`): measured and reported, no switch-off recorded."""
    day = ctx.day
    state = store.read_json(store.data("impact", f"{site.domain}.json"), {}) or {}
    changes = state.get("changes", [])
    known = {(c["date"], norm_url(c["url"]), c["type"]) for c in changes}
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    sib = _known(sibling_edits(site.domain))   # per change: a confounder when known (listed results, never a switch)
    new = detect_edits(site, audit_rows, day, sib) if audit_rows else []
    for f in store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []:
        if f.get("result") in ("live", "saved", "unverified"):
            url = f.get("target") or f.get("url")
            new.append({"date": f["date"], "url": url, "type": f"fix:{f['fix']}", "from": "", "to": f.get("detail", "")[:160], "source": "fixer",
                        **{k: f[k] for k in ("intervention_id", "workflow_run", "request_id", "op_id") if k in f}})
    new += other_changes(site)
    added = []
    for c in new:
        key = (c["date"], norm_url(c["url"]), c["type"])
        if key not in known:
            known.add(key)
            changes.append(c)
            added.append(c)
    changes = dedupe(changes)
    kept = {id(c) for c in changes}
    added = [c for c in added if id(c) in kept]
    windows = windows_archived(site.domain)
    cache: dict = {}
    others = [(c["date"], norm_url(c["url"])) for c in changes]
    # a measured change keeps its result: the windows it used are eventually pruned from the archive
    measured = [confound(c) if c.get("status") == "measured" else confound(measure(c, windows, cache, others)) for c in changes]
    measured = [confound_sibling(m, sib) for m in measured]
    daily = None
    for i, m in enumerate(measured):   # an early read until the full windows exist: listed, never a win or a loss
        m.pop("early", None)
        if m.get("status") != "measured" and m.get("url") and m.get("date"):
            daily = page_daily(site.domain) if daily is None else daily
            e = early_read(m, daily, others)
            if e:
                measured[i] = {**m, "early": e}
    by_type: dict[str, dict] = {}
    for m in measured:
        t = by_type.setdefault(m["type"], {"changes": 0, "measured": 0, "confounded": 0, "lifts": [], "gain": 0.0, "early": 0})
        t["early"] += 1 if m.get("early") else 0
        t["changes"] += 1
        if m.get("status") == "measured":
            t["measured"] += 1
            if m.get("confounded"):   # listed, never counted
                t["confounded"] += 1
                continue
            t["gain"] += m.get("click_gain") or 0
            if m.get("lift") is not None:
                t["lifts"].append(m["lift"])
    summary = {t: {"changes": v["changes"], "measured": v["measured"], "confounded": v["confounded"],
                   "median_lift": round(median(v["lifts"]), 3) if v["lifts"] else None, "click_gain": round(v["gain"], 1),
                   "lifts": [round(x, 3) for x in v["lifts"]], "early": v["early"]}
               for t, v in by_type.items()}
    log = inspection_log(site.domain)
    for m in measured:      # each change's own index and crawl state, BEFORE and INDEX_DAYS after (listed, not judged)
        m.pop("index", None)
        d, rows = _day(m.get("date")), log.get(norm_url(str(m.get("url") or "")))
        if d and rows:
            end = d + timedelta(days=INDEX_DAYS)
            b, a = seen_before(rows, d), (state_at(rows, end) if end <= day else None)
            m["index"] = {"before": b[0] if b else None, "before_crawl": b[1] if b else None,
                          "after": a[0] if a else None, "after_crawl": a[1] if a else None,
                          "crawled_since": None if a is None else bool(a[1] and a[1] > str(d)),
                          "unreadable": a is None and end <= day and logged_after(rows, end)}
    works = what_works(ctx, site, measured, log)
    hist = state.get("works_history") if isinstance(state.get("works_history"), dict) else {}
    switched = switch_off(ctx, site, works, history=hist, write=write, why_not=why_not)
    store.write_json(store.data("impact", f"{site.domain}.json"), {"updated": str(day), "changes": measured, "by_type": summary,
                                                                    "works": works,
                                                                    "works_history": record_history(hist, works, day)})
    done = [m for m in measured if m.get("status") == "measured"]
    mixed = [m for m in done if m.get("confounded")]
    clean = [m for m in done if not m.get("confounded")]
    lines = ["*Do next*"]
    clicks = lambda m: f"{(m.get('before') or {}).get('clicks', '?')}→{(m.get('after') or {}).get('clicks', '?')}"
    site_move = lambda m: f"site {m['control_change']:+.0%}" if m.get("control_change") is not None else "site trend unknown"
    # a real move: 3+ clicks against the trend and, where a relative lift exists, more than 10% of it
    moved = lambda m, sign: sign * (m.get("click_gain") or 0) >= 3 and (m.get("lift") is None or sign * m["lift"] > 0.1)
    wins = sorted([m for m in clean if moved(m, 1)], key=lambda m: -m["click_gain"])
    flops = sorted([m for m in clean if moved(m, -1)], key=lambda m: m["click_gain"])
    if flops:
        f = flops[0]
        lines.append(f"1. owner: review {f['type']} on {f['url']}: clicks {clicks(f)} ({site_move(f)})")
    if wins:
        w = wins[0]
        lines.append(f"{len(lines)}. agent: repeat {w['type']} on similar pages: {w['url']} clicks {clicks(w)} ({site_move(w)})")
    if len(lines) == 1:
        lines.append("1. nothing to act on: results are still accumulating")
    lines.append(f"*Impact — {store.fmt_short(day)}* · {len(changes)} changes tracked · {len(done)} measured · {len(added)} new this run")
    for t, v in sorted(summary.items(), key=lambda kv: -kv[1]["changes"])[:4]:
        if v["measured"] > v["confounded"]:
            lift = f"{v['click_gain']:+.0f} clicks vs the site trend" + (f", median lift {v['median_lift']:+.0%}" if v["median_lift"] is not None else "")
        elif v["measured"]:
            lift = "every result overlaps a Google update, not counted"
        else:
            lift = "no result yet"
        lines.append(f"• {t}: {v['changes']} changes · {v['measured']} measured" + (f" ({v['confounded']} confounded)" if v["confounded"] else "")
                     + f" · {lift}")
    early = [m for m in measured if m.get("early")]
    if early:
        up = sum(1 for m in early if (m["early"].get("lift") or 0) > 0.1)
        down = sum(1 for m in early if (m["early"].get("lift") or 0) < -0.1)
        lines.append(f"Early reads ({EARLY_DAYS} days vs {EARLY_DAYS}): {len(early)} changes · {up} ahead of the site trend · "
                     f"{down} behind · not counted until the full windows exist")
    if mixed:
        names = sorted({n.strip() for m in mixed for n in m["confounded"].split(",")})
        lines.append(f"{len(mixed)} measurements overlap {', '.join(names[:2])}: listed in the data, not counted as wins or losses.")
    reads = [m for m in measured if (m.get("index") or {}).get("crawled_since") is not None]
    if reads:
        lines.append(f"Index and crawl ({INDEX_DAYS} days after): {len(reads)} changed pages read · "
                     f"{sum(1 for m in reads if m['index']['crawled_since'])} crawled since the change · "
                     f"{sum(1 for m in reads if m['index']['after'] == 'indexed' and m['index']['before'] != 'indexed')} newly indexed"
                     + (f" · {unread} unreadable (crawled again before the next inspection)" if (unread := sum(
                         1 for m in measured if (m.get("index") or {}).get("unreadable"))) else ""))
    verdicts = Counter(v.get("verdict") for v in works.values() if v.get("units"))
    if verdicts:
        lines.append("What works (28 days vs matched unchanged pages): " + " · ".join(f"{n} {v}" for v, n in sorted(verdicts.items()))
                     + (f" · switched off: {', '.join(k for k, v in works.items() if v.get('switched_off'))}" if switched else ""))
    lines.append("Gain = clicks after minus clicks before scaled by the rest of the site's change. Correlation, not proof.")
    return {"changes": len(changes), "measured": len(done), "new": len(added), "switched_off": len(switched),
            "post": publish(ctx, "impact", site, lines)}


# ---------------- what works: every engine change kind against a matched control (owner decision, 2026-12-08) ----------------
#
# Unit: one page and one kind, at the first change of that kind on the page (a link fix counts on its target). Its
# windows, in whole Monday weeks: PRE the 4 weeks before the change's week, POST the 4 weeks from the first week that
# starts SETTLE_DAYS+ after the change (Google needs time to recrawl), TREND the 4 weeks before PRE. A unit is left out
# when its page had a change of another kind (or an owner edit) inside TREND..POST (mixed), or that span overlaps a
# Google core or spam rollout (confounded). Control: for each unit and metric, the CONTROLS_PER_PAGE pages of the same
# site with no tracked change inside the unit's span whose PRE level and PRE-vs-TREND trend (log1p) are closest.
# Effect per unit = (log1p POST - log1p PRE) of the page minus the same for its controls' mean (difference in
# differences, so a sitewide swing and the page's own pre-trend are not credited to the change). Per kind: the mean
# effect over units whose page had any data in the metric, with a t interval clustered by change week (CR1, G - 1
# degrees of freedom): units changed in the same week share their dates, controls and any shock that week, so a week
# counts as one draw. A control is never a page changed in the span, a page changed earlier by the same kind, or the
# source post of a link fix.
#
# Verdict per kind and site, on the first metric of PRIMARY_ORDER with WORK_MIN_PAGES pages in WORK_MIN_WEEKS change
# weeks (Google impressions when none has): not enough data (fewer than WORK_MIN_PAGES units with a full POST window,
# or fewer than WORK_MIN_WEEKS distinct change weeks), helps / hurts (95% interval above / below 0), no effect.
# Automatic switch-off (control.record, by "engine:impact", shown on the dashboard and undone there), all of: "hurts"
# with the 99% interval wholly below a SWITCH_MIN_LOSS loss and the same engine's impressions not helped; a "hurts"
# verdict on the same metric recorded CONFIRM_DAYS+ days earlier (works_history, one entry per day) AND new evidence
# since (more units than then, or the earlier and later change weeks each showing the loss on their own: a rerun of
# the same units adds nothing); outside every update hold; the site not paused and the run allowed to write (not
# --no-fix); only a kind in SWITCHABLE that the site has switched on; never a hygiene kind, consolidation or refresh (OWNER_ONLY); never again after the owner
# switched it back on; not while the index read says "helps". "No effect" only reports.

WORK_KINDS = ("internal_links", "internal_redirect", "internal_404", "meta_trim", "affiliate_rel", "faq_schema",
              "duplicate_draft", "prune_noindex", "content_tier_a", "consolidate", "refresh", "demand_draft")
WORK_MIN_PAGES = 20
WORK_MIN_WEEKS = 3            # distinct change weeks (clusters) behind any verdict: one week's shock is one draw
CONFIRM_DAYS = 6              # a switch-off needs a "hurts" verdict recorded at least this many days before
HISTORY_KEEP = 12             # verdicts kept per kind (one per day, the latest of the day)
WORK_WEEKS = 4
CONTROLS_PER_PAGE = 5
SWITCH_MIN_LOSS = 0.05        # a switch-off needs the 99% interval below a 5% loss
Z95, Z99 = 1.96, 2.576
ENGINE_BY = "engine:impact"
HYGIENE = {"affiliate_rel": 'Google asks for rel="sponsored" on affiliate links: required hygiene, reported, never switched off'}
# measured and reported, but a switch-off is the owner's call: consolidation retires pages by design, so the pages a
# record names may lose clicks while the site gains
OWNER_ONLY = {"consolidate": "consolidation retires pages by design: reported for the owner, never switched off by the engine",
              "refresh": "content refreshes are approved one by one by the owner: reported, never switched off by the engine"}
# the auto_fix kinds a writer actually reads per page (fixer.py) and that a per-page measurement can judge: only
# these are ever switched off by the engine. A kind named here only once a writer reads it.
SWITCHABLE = ("internal_links", "internal_redirect", "internal_404", "meta_trim", "faq_schema", "duplicate_draft")
NOT_PER_PAGE = {
    "prune_noindex": "a noindexed page leaves the index by design, so its own clicks fall to zero: a per-page effect says "
                     "nothing about the site; counted, not judged",
    "demand_draft": "an engine draft is not live; the owner publishes it by hand as a new page or section, with no "
                    "before period to compare; counted, not judged",
}
METRICS = ("clicks", "impressions", "bing_clicks", "bing_impressions", "ai_referrals", "ai_citations")
BING_METRICS = ("bing_clicks", "bing_impressions")
# the verdict's metric, first with WORK_MIN_PAGES measured pages: Google clicks, then Bing clicks (on sites Google barely
# indexes, Bing sends most clicks), then Google impressions. Bing clicks get the same rules as Google clicks.
PRIMARY_ORDER = ("clicks", "bing_clicks")
# a metric with 20+ pages but fewer than WORK_MIN_WEEKS change weeks is passed over for the next one (then impressions)
IMPRESSIONS_OF = {"clicks": "impressions", "bing_clicks": "bing_impressions"}   # the switch-off's "impressions helped"
LABELS = {"clicks": "Google clicks", "impressions": "Google impressions", "bing_clicks": "Bing clicks",
          "bing_impressions": "Bing impressions", "ai_referrals": "AI-assistant visits", "ai_citations": "AI-answer citations"}


def pick_primary(row: dict) -> str:
    """The verdict's metric: the first of PRIMARY_ORDER measured on WORK_MIN_PAGES pages in WORK_MIN_WEEKS change weeks,
    else Google impressions."""
    return next((m for m in PRIMARY_ORDER if (row.get(m) or {}).get("n", 0) >= WORK_MIN_PAGES
                 and (row.get(m) or {}).get("clusters", 0) >= WORK_MIN_WEEKS), "impressions")


def label(metric: str | None) -> str:
    return LABELS.get(metric or "", metric or "the same metric")


# ---------------- index and crawl reads (engine v8) ----------------
#
# On a site Google barely indexes, clicks cannot move for weeks, but crawling and indexing can. Per unit (as above):
# BEFORE is the page's URL Inspection state as last seen on or before the change day (the inspection log below; a state
# seen only later is never used, so the outcome cannot pick its own units), AFTER its state on day d + INDEX_DAYS: the
# log entry that covers that day, or the next one when its last_crawl is on or before that day (no crawl in between, so
# no new verdict). Outcomes: "crawl" = Google crawled the page in (d, d + INDEX_DAYS]; "index" = indexed by then, for
# pages not indexed BEFORE. Controls: pages with no tracked change in d - 28 .. d + INDEX_DAYS and no earlier change of
# the kind, with the same BEFORE group (indexed / not indexed / not seen) and last-crawl age band, at least
# INDEX_CONTROLS of them with a known outcome (the group alone when the band has too few). Effect per unit = its outcome
# (0/1) minus its controls' mean, so per kind a difference in rates (percentage points), clustered by change week like
# the clicks read. Units whose span overlaps a Google update, or whose page had another kind of change in the span
# (mixed: any save moves lastmod and invites a crawl), are left out. A unit whose log has passed d + INDEX_DAYS but
# cannot tell the state on it (Google crawled again before the next inspection) is "unreadable", not waiting. The pull
# feeds the log every day (searchdata.pull), so each 6-12 day inspection is kept, not only Monday's newest. These reads
# inform the owner and never switch a kind off; an index "helps" (pages becoming indexed) keeps one on while it lasts. A
# crawl read never does: more crawling is the mechanical effect of any edit, not evidence that the change works.
INDEX_DAYS = 14
INDEX_CONTROLS = 5
INDEX_SPAN_BEFORE = 28        # days before the change in which a control must have no tracked change
LOG_KEEP = 12                 # inspection-log entries kept per URL (a new entry only when the state changed)
AGE_BANDS = (30, 120)         # last-crawl age bands, days: 0-30, 31-120, older or never


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def inspection_log(domain: str, write: bool = True) -> dict[str, list[list[str]]]:
    """norm url -> [[first_inspected, last_inspected, bucket, last_crawl], ...] oldest first: every URL Inspection
    state seen in gsc_index.csv (newest row per address), a new entry only when the bucket or last_crawl changed, at
    most LOG_KEEP per URL. Kept in data/impact/inspections/<domain>.json (gsc_index.csv holds only the newest row)."""
    from ..searchdata import _read_csv, folder
    from .indexation import bucket
    p = store.data("impact", "inspections", f"{domain}.json")
    log = store.read_json(p, {}) or {}
    log = log if isinstance(log, dict) else {}
    newest: dict[str, dict] = {}
    for r in _read_csv(folder(domain) / "gsc_index.csv"):
        ins = str(r.get("inspected") or "")[:10]
        if r.get("url") and _day(ins):
            k = norm_url(r["url"])
            if k not in newest or ins > str(newest[k].get("inspected") or "")[:10]:
                newest[k] = r
    for k, r in newest.items():
        ins, b, lc = str(r["inspected"])[:10], bucket(r), str(r.get("last_crawl") or "")[:10]
        rows = log.setdefault(k, [])
        if rows and rows[-1][2] == b and rows[-1][3] == lc:
            rows[-1][1] = max(rows[-1][1], ins)
        elif not rows or ins > rows[-1][1]:
            rows.append([ins, ins, b, lc])
        del rows[:-LOG_KEEP]
    if write and newest:
        store.write_json(p, log, indent=None)
    return log


def state_at(rows: list[list[str]], d: date) -> tuple[str, str] | None:
    """(bucket, last_crawl) on day `d`, or None when the log cannot tell: the entry inspected around it, or the next
    entry when Google had not crawled the page again between `d` and that inspection (last_crawl on or before `d`)."""
    s = str(d)
    for i, (first, last, b, lc) in enumerate(rows):
        if first <= s <= last:
            return b, lc
        if first > s:
            return (b, lc) if lc <= s else None      # "" (never crawled) sorts first: no crawl in between either
    return None


def logged_after(rows: list[list[str]], d: date) -> bool:
    """Whether any logged inspection falls after `d`."""
    return any(r[1] > str(d) for r in rows)


def seen_before(rows: list[list[str]], d: date) -> tuple[str, str] | None:
    """The state as last seen on or before `d` (pre-change information only), or None."""
    s = str(d)
    prior = [r for r in rows if r[0] <= s]
    if not prior:
        return None
    _, _, b, lc = prior[-1]      # observed at its first inspection, on or before `d`
    return b, lc


def _group(st: tuple[str, str] | None, d: date) -> tuple[str, int]:
    """(BEFORE group, last-crawl age band) of a page's pre-change state."""
    if st is None:
        return "unseen", 2
    b, lc = st
    lcd = _day(lc)
    age = (d - lcd).days if lcd else None
    band = 2 if age is None else 0 if age <= AGE_BANDS[0] else 1 if age <= AGE_BANDS[1] else 2
    return ("indexed" if b == "indexed" else "not indexed"), band


def _outcomes(rows: list[list[str]], d: date) -> dict[str, int] | None:
    """{"crawl": 0/1, "index": 0/1} INDEX_DAYS after `d`, or None when the log does not cover that day."""
    st = state_at(rows, d + timedelta(days=INDEX_DAYS))
    if st is None:
        return None
    b, lc = st
    return {"crawl": int(bool(lc) and lc > str(d)), "index": int(b == "indexed")}


def index_read(u: dict, log: dict, touched: dict, pool: list[str]) -> dict | str:
    """One unit's index and crawl read: {"before", "after", "crawl": effect, "index": effect or None, "controls"}, or
    why it has none ("window": no logged inspection after d + INDEX_DAYS yet; "unreadable": the log has passed that
    day but cannot tell the state on it, as Google crawled the page again before the next inspection; "control": too
    few matched pages)."""
    d = u["date"]
    rows = log.get(u["key"]) or []
    out = _outcomes(rows, d)
    if out is None:
        return "unreadable" if logged_after(rows, d + timedelta(days=INDEX_DAYS)) else "window"
    g, band = _group(seen_before(rows, d), d)
    span0, span1 = d - timedelta(days=INDEX_SPAN_BEFORE), d + timedelta(days=INDEX_DAYS)
    exact, loose = [], []
    for c in pool:
        if c == u["key"] or any(span0 <= dd <= span1 or (k == u["kind"] and dd < span0) for dd, k in touched.get(c, ())):
            continue
        crows = log.get(c) or []
        cg, cb = _group(seen_before(crows, d), d)
        if cg != g:
            continue
        co = _outcomes(crows, d)
        if co is None:
            continue
        (exact if cb == band else loose).append(co)
    ctrl = exact if len(exact) >= INDEX_CONTROLS else exact + loose
    if len(ctrl) < INDEX_CONTROLS:
        return "control"
    rate = lambda m: sum(c[m] for c in ctrl) / len(ctrl)   # noqa: E731
    return {"before": g, "after": "crawled" if out["crawl"] else "not crawled", "indexed_after": bool(out["index"]),
            "crawl": out["crawl"] - rate("crawl"), "index": out["index"] - rate("index") if g == "not indexed" else None,
            "controls": len(ctrl), "control_crawl_rate": round(rate("crawl"), 3), "control_index_rate": round(rate("index"), 3)}


def _pp(effects: list[float], weeks: list[date]) -> dict:
    """summarize() for differences in rates: the effect and intervals in percentage points (no % change)."""
    s = summarize(effects, weeks)
    out = {"n": s["n"], "clusters": s["clusters"]}
    if s["n"]:
        out["effect_pp"] = round(100 * s["effect"], 1)
        out["ci95_pp"] = [round(100 * x, 1) for x in s["ci95"]] if s.get("ci95") else None
    return out


def index_verdicts(mine: list[dict], log: dict, touched: dict, hold: bool, day: date) -> dict:
    """Per kind: {"crawl": _pp + "verdict", "index": ..., "read", "waiting", "control"} over the kind's units."""
    pool = sorted(log)
    eff = {"crawl": [], "index": []}
    wk = {"crawl": [], "index": []}
    waiting = control = confounded = mixed = unreadable = 0
    for u in mine:
        span0, span1 = u["date"] - timedelta(days=INDEX_SPAN_BEFORE), u["date"] + timedelta(days=INDEX_DAYS)
        if any(span0 <= d <= span1 and k != u["kind"] for d, k in touched.get(u["key"], ())):
            mixed += 1     # another kind of change on the page in the span (a save moves lastmod and invites a crawl)
            continue
        if span1 > day:
            waiting += 1
            continue
        if updates.overlaps(span0, span1):
            confounded += 1
            continue
        r = index_read(u, log, touched, pool)
        if r == "window":
            waiting += 1
            continue
        if r == "unreadable":
            unreadable += 1
            continue
        if r == "control":
            control += 1
            continue
        for m in ("crawl", "index"):
            if r[m] is not None:
                eff[m].append(r[m])
                wk[m].append(_monday(u["date"]))
    out: dict = {"days": INDEX_DAYS, "waiting": waiting, "unreadable": unreadable, "no_control": control,
                 "confounded": confounded, "mixed": mixed}
    for m in ("crawl", "index"):
        p = _pp(eff[m], wk[m])
        if p["n"] < WORK_MIN_PAGES or p["clusters"] < WORK_MIN_WEEKS:
            p["verdict"] = "not enough data"
        elif hold:
            p["verdict"] = "held"
        else:
            lo, hi = p["ci95_pp"]
            p["verdict"] = "helps" if lo > 0 else "hurts" if hi < 0 else "no effect"
        out[m] = p
    return out


def bing_weeks(domain: str) -> tuple[dict[str, dict[date, list[float]]], set[date]]:
    """norm url -> Monday -> [Bing clicks, impressions] from bing_page_weekly.csv (Bing's weekly buckets), and the weeks
    covered. A bucket is keyed by the Monday of its last day, so a bucket counted before a change ended before it."""
    from ..searchdata import _read_csv, folder
    series: dict[str, dict[date, list[float]]] = {}
    covered: set[date] = set()
    for r in _read_csv(folder(domain) / "bing_page_weekly.csv"):
        start = _day(r.get("week_start"))
        if not start or not r.get("page"):
            continue
        w = _monday(start + timedelta(days=6))
        covered.add(w)
        a = series.setdefault(norm_url(r["page"]), {}).setdefault(w, [0.0, 0.0])
        a[0] += float(r.get("clicks") or 0)
        a[1] += float(r.get("impressions") or 0)
    return series, covered


def _complete_weeks(start: date, end: date) -> set[date]:
    w, out = _monday(start) + (timedelta(days=7) if start.weekday() else timedelta(0)), set()
    while w + timedelta(days=6) <= end:
        out.add(w)
        w += timedelta(days=7)
    return out


def search_weeks(domain: str) -> tuple[dict[str, dict[date, list[float]]], set[date]]:
    """norm url -> Monday -> [clicks, impressions], and the weeks covered. Weeks the 120-day daily file covers whole
    come from it (fresher); older weeks from the 16-month weekly file (pulled monthly), up to its last whole week."""
    from ..searchdata import _read_csv, folder
    series: dict[str, dict[date, list[float]]] = {}
    covered: set[date] = set()
    daily = page_daily(domain)
    dweeks: set[date] = set()
    if daily:
        dweeks = _complete_weeks(date.fromisoformat(daily[0]["date"]), date.fromisoformat(daily[-1]["date"]))
        for r in daily:
            w = _monday(date.fromisoformat(r["date"]))
            if w in dweeks:
                a = series.setdefault(norm_url(r["page"]), {}).setdefault(w, [0.0, 0.0])
                a[0] += r["clicks"]
                a[1] += r["impressions"]
        covered |= dweeks
    meta = (store.read_json(folder(domain) / "meta.json", {}) or {}).get("history_16m") or {}
    try:
        wstart, wend = date.fromisoformat(str(meta.get("start"))), date.fromisoformat(str(meta.get("end")))
    except ValueError:
        wstart = wend = None
    if wstart and meta.get("page_weeks"):
        wweeks = _complete_weeks(wstart, wend) - dweeks
        for r in _read_csv(folder(domain) / "gsc_page_weekly_16m.csv"):
            try:
                w = date.fromisoformat(r.get("week_start") or "")
            except ValueError:
                continue
            if w in wweeks:
                a = series.setdefault(norm_url(r.get("page") or ""), {}).setdefault(w, [0.0, 0.0])
                a[0] += float(r.get("clicks") or 0)
                a[1] += float(r.get("impressions") or 0)
        covered |= wweeks
    return series, covered


def ai_weeks(site: Site) -> dict[str, tuple[dict[str, dict[date, float]], set[date]]]:
    """GA4 AI-assistant referrals per landing page and AI-answer citations per page, per Monday week, with the weeks
    each source covers ({} for a source with no data: missing data is never zeros)."""
    from ..searchdata import _read_csv, folder
    out: dict[str, tuple[dict, set]] = {}
    rows = [r for r in _read_csv(folder(site.domain) / "ai_referrals_history.csv") if r.get("date") and r.get("landing")]
    if rows:
        days = sorted(r["date"] for r in rows)
        s: dict[str, dict[date, float]] = {}
        for r in rows:
            w = _monday(date.fromisoformat(r["date"]))
            u = norm_url(site.abs(r["landing"]))
            s.setdefault(u, {})[w] = s.get(u, {}).get(w, 0.0) + float(r.get("sessions") or 0)
        out["ai_referrals"] = (s, _complete_weeks(date.fromisoformat(days[0]), date.fromisoformat(days[-1])))
    folder_a = store.data("answers", site.domain)
    files = sorted(folder_a.glob("*.jsonl")) if folder_a.exists() else []
    if files:
        s, seen = {}, set()
        for p in files:
            try:
                d = date.fromisoformat(p.stem)
            except ValueError:
                continue
            seen.add(d)
            for a in store.read_jsonl(p):
                for c in a.get("citations") or []:
                    if isinstance(c, dict) and site.owns(str(c.get("url") or "")):
                        u = norm_url(c["url"])
                        s.setdefault(u, {})[_monday(d)] = s.get(u, {}).get(_monday(d), 0.0) + 1
        weeks = {w for w in {_monday(d) for d in seen} if all(w + timedelta(days=i) in seen for i in range(7))}
        out["ai_citations"] = (s, weeks)
    return out


# Student t quantiles, two-sided 95% and 99% (df 1..30); past 30 the Cornish-Fisher expansion is within 0.1%
T975 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
        2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042)
T995 = (63.657, 9.925, 5.841, 4.604, 4.032, 3.707, 3.499, 3.355, 3.250, 3.169, 3.106, 3.055, 3.012, 2.977, 2.947,
        2.921, 2.898, 2.878, 2.861, 2.845, 2.831, 2.819, 2.807, 2.797, 2.787, 2.779, 2.771, 2.763, 2.756, 2.750)


def _t(z: float, df: int) -> float:
    """Student t quantile for the normal quantile z (Z95 or Z99) and df degrees of freedom."""
    df = max(df, 1)
    if df <= 30 and z in (Z95, Z99):
        return (T975 if z == Z95 else T995)[df - 1]
    return z + (z ** 3 + z) / (4 * df) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * df ** 2)


def summarize(effects: list[float], clusters: list | None = None) -> dict:
    """Mean log effect with 95% and 99% intervals, also as % change (exp - 1). With `clusters` (one label per effect:
    the change week), the standard error is cluster-robust (CR1) with G - 1 degrees of freedom: units changed in the
    same week share their dates, their controls and any shock that week, so they count as one draw, not many. Without
    labels every unit is its own cluster (the plain t interval)."""
    import math
    n = len(effects)
    if not n:
        return {"n": 0, "clusters": 0}
    labels = list(clusters) if clusters is not None else list(range(n))
    m = sum(effects) / n
    sums: dict = {}
    for e, g in zip(effects, labels):
        sums[g] = sums.get(g, 0.0) + (e - m)
    g_n = len(sums)
    if g_n > 1:
        var = g_n / (g_n - 1) * sum(s * s for s in sums.values()) / (n * n)
        se = math.sqrt(var)
    else:
        se = float("inf")
    lo95, hi95 = m - _t(Z95, g_n - 1) * se, m + _t(Z95, g_n - 1) * se
    lo99, hi99 = m - _t(Z99, g_n - 1) * se, m + _t(Z99, g_n - 1) * se
    pct = lambda x: round(math.exp(x) - 1, 3) if math.isfinite(x) else None
    ok = g_n > 1
    return {"n": n, "clusters": g_n, "effect": round(m, 4), "ci95": [round(lo95, 4), round(hi95, 4)] if ok else None,
            "ci99": [round(lo99, 4), round(hi99, 4)] if ok else None,
            "effect_pct": pct(m), "ci95_pct": [pct(lo95), pct(hi95)] if ok else None}


def split_halves(effects: list[float], clusters: list) -> list[float] | None:
    """The mean effect of the earlier and of the later change weeks (two disjoint groups of weeks, as even in units as
    the weeks allow), or None with fewer than 2 weeks."""
    weeks = sorted(set(clusters))
    if len(weeks) < 2:
        return None
    count = {w: sum(1 for c in clusters if c == w) for w in weeks}
    half, run, cut = sum(count.values()) / 2, 0, weeks[0]
    for w in weeks[:-1]:
        run += count[w]
        cut = w
        if run >= half:
            break
    early = [e for e, c in zip(effects, clusters) if c <= cut]
    late = [e for e, c in zip(effects, clusters) if c > cut]
    return [sum(early) / len(early), sum(late) / len(late)] if early and late else None


def _windows(d: date) -> dict[str, list[date]]:
    cw = _monday(d)
    post0 = _monday(d + timedelta(days=SETTLE_DAYS + 6))       # the first Monday at least SETTLE_DAYS after the change
    return {"trend": [cw - timedelta(days=7 * k) for k in range(2 * WORK_WEEKS, WORK_WEEKS, -1)],
            "pre": [cw - timedelta(days=7 * k) for k in range(WORK_WEEKS, 0, -1)],
            "post": [post0 + timedelta(days=7 * k) for k in range(WORK_WEEKS)]}


def _sum(series: dict, url: str, weeks: list[date], i: int | None) -> float:
    """A page's total over `weeks`: series values are [clicks, impressions] (i picks one) or a plain number (i None)."""
    s = series.get(url) or {}
    if i is None:
        return sum(s.get(w, 0.0) for w in weeks)
    return sum(s[w][i] for w in weeks if w in s)


def kind_units(measured: list[dict], site: Site, sib=None) -> tuple[list[dict], dict[str, list[tuple[date, str]]]]:
    """(units: {"kind", "url", "date"} at the first change of a kind on a page; every page's change dates and kinds).
    `sib`: sibling_edits(site) (read when not given; unknown adds nothing here, what_works does not judge then)."""
    first: dict[tuple[str, str], dict] = {}
    touched: dict[str, list[tuple[date, str]]] = {}
    rows = list(measured)
    try:
        from .prune import records as prune_records
        rows += [{"type": f"fix:{r.get('fix') or 'prune_noindex'}", "url": r["url"], "date": r["date"]}
                 for r in prune_records(site.domain) if isinstance(r, dict) and r.get("url") and r.get("date")
                 and r.get("result") in ("noindexed", "revert_failed", "interrupted")]
    except Exception:
        pass
    # a link fix is measured on its target, but it edits its source post too: that page was changed, so it is never a
    # control for the span, and a unit on it of another kind is mixed
    for f in store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []:
        if isinstance(f, dict) and f.get("result") in ("live", "saved", "unverified") and f.get("url") and f.get("target") \
                and norm_url(str(f["url"])) != norm_url(str(f["target"])):
            d = _day(f.get("date"))
            if d:
                touched.setdefault(norm_url(str(f["url"])), []).append((d, str(f.get("fix") or "")))
    # v21 (C30.H): a sibling engine's save on a page is a change too: a unit of any kind on it is mixed for the span,
    # and the page is never a control (the per-change measure already marks it confounded)
    for k, saves in _known(sibling_edits(site.domain) if sib is None else sib).items():
        for day_, repo in saves or ():
            d = _day(day_)
            if d:
                touched.setdefault(k, []).append((d, f"sibling:{repo}"))
    for c in rows:
        d = _day(c.get("date"))
        url = str(c.get("url") or "")
        if not d or not url:
            continue
        t = str(c.get("type") or "")
        kind = t[4:] if t.startswith("fix:") else t
        k = norm_url(url)
        touched.setdefault(k, []).append((d, kind))
        if t.startswith("fix:"):
            cur = first.get((kind, k))
            if cur is None or d < cur["date"]:
                first[(kind, k)] = {"kind": kind, "url": url, "key": k, "date": d}
    return sorted(first.values(), key=lambda u: (u["kind"], u["date"], u["key"])), touched


def unit_effect(u: dict, series: dict, covered: set[date], touched: dict, metric_i: int | None, pool: list[str]) -> float | str:
    """One unit's difference-in-differences effect on one metric, or why it has none. A control is a page with no
    tracked change inside the unit's span and no change of the unit's kind before it (that page is treated: its
    effect may still be running)."""
    import math
    w = _windows(u["date"])
    need = w["trend"] + w["pre"] + w["post"]
    if not all(x in covered for x in need):
        return "window"
    span0, span1 = need[0], need[-1] + timedelta(days=6)
    pre_t = _sum(series, u["key"], w["pre"], metric_i)
    post_t = _sum(series, u["key"], w["post"], metric_i)
    trend_t = _sum(series, u["key"], w["trend"], metric_i)
    if pre_t + post_t + trend_t <= 0:
        return "no data"
    lvl, tr = math.log1p(pre_t), math.log1p(pre_t) - math.log1p(trend_t)
    cands = []
    for c in pool:
        if c == u["key"] or any(span0 <= d <= span1 or (k == u["kind"] and d < span0) for d, k in touched.get(c, ())):
            continue
        pre, trend = _sum(series, c, w["pre"], metric_i), _sum(series, c, w["trend"], metric_i)
        cl, ctr = math.log1p(pre), math.log1p(pre) - math.log1p(trend)
        cands.append((abs(cl - lvl) + abs(ctr - tr), c, pre))
    if len(cands) < CONTROLS_PER_PAGE:
        return "control"
    cands.sort()
    ctrl = [math.log1p(_sum(series, c, w["post"], metric_i)) - math.log1p(pre) for _, c, pre in cands[:CONTROLS_PER_PAGE]]
    return (math.log1p(post_t) - math.log1p(pre_t)) - sum(ctrl) / len(ctrl)


def what_works(ctx: Ctx, site: Site, measured: list[dict], log: dict | None = None) -> dict:
    """kind -> {"units", "mixed", "confounded", "waiting", metric -> summarize(), "verdict", "why", "switched_off",
    "index": index_verdicts()}. `log`: the inspection log (inspection_log), for the index and crawl reads."""
    sib = sibling_edits(site.domain)
    units, touched = kind_units(measured, site, sib)
    if not isinstance(sib, dict):
        # v21 review: without the siblings' saves a sibling's change could sit inside any span: nothing is judged
        why = ("not judged: the sibling engines' saves could not be read (coordination not running or unreadable), so "
               "a change of theirs could be mixed into any measurement")
        return {kind: {"units": sum(u["kind"] == kind for u in units), "mixed": 0, "confounded": 0, "waiting": 0,
                       "verdict": "not judged", "why": NOT_PER_PAGE.get(kind, why)}
                for kind in list(WORK_KINDS) + sorted({u["kind"] for u in units} - set(WORK_KINDS))}
    series, covered = search_weeks(site.domain)
    sources = {"clicks": (series, covered, 0), "impressions": (series, covered, 1)}
    bseries, bcovered = bing_weeks(site.domain)
    if bcovered:
        sources["bing_clicks"], sources["bing_impressions"] = (bseries, bcovered, 0), (bseries, bcovered, 1)
    for name, (s, wk) in ai_weeks(site).items():
        sources[name] = (s, wk, None)
    hold, why_hold = updates.evaluation_hold(ctx.day, site.domain)
    out: dict[str, dict] = {}
    # every page the site has data for is a possible control, also for the AI metrics (a page with no AI visit is a 0)
    pools = {name: sorted(set(series) | set(s)) for name, (s, _, _) in sources.items()}
    for kind in list(WORK_KINDS) + sorted({u["kind"] for u in units} - set(WORK_KINDS)):
        mine = [u for u in units if u["kind"] == kind]
        row: dict = {"units": len(mine), "mixed": 0, "confounded": 0, "waiting": 0}
        if kind in NOT_PER_PAGE:
            row.update(verdict="not judged", why=NOT_PER_PAGE[kind])
            out[kind] = row
            continue
        if log:
            row["index"] = index_verdicts(mine, log, touched, hold, ctx.day)
        effects: dict[str, list[float]] = {m: [] for m in sources}
        weeks: dict[str, list[date]] = {m: [] for m in sources}
        # v25 (C36.F): the kind's holdout pages (never written by it) are the preferred controls
        held = {m: [c for c in pool if experiment.held_out(site.domain, kind, c)] for m, pool in pools.items()} \
            if kind in experiment.HOLDOUT_KINDS else {}
        hold_bing: dict[str, list[float]] = {m: [] for m in BING_METRICS}
        hold_weeks: dict[str, list[date]] = {m: [] for m in BING_METRICS}
        for u in mine:
            w = _windows(u["date"])
            span0, span1 = w["trend"][0], w["post"][-1] + timedelta(days=6)
            if any(span0 <= d <= span1 and k != kind for d, k in touched.get(u["key"], ())):
                row["mixed"] += 1
                continue
            rollout = bool(updates.overlaps(span0, span1))
            if rollout:
                row["confounded"] += 1           # left out of every verdict (CLAUDE.md: impact leaves rollout edits out)
                if not (hold and any(m in BING_METRICS for m in sources)):
                    continue
            if span1 > ctx.day:
                row["waiting"] += 1
                continue
            if rollout:              # v25 (C36.F): while the hold lasts, read on Bing for information only
                row["bing_only"] = row.get("bing_only", 0) + 1
            for m, (s, wk, i) in sources.items():
                if rollout and m not in BING_METRICS:
                    continue
                e = unit_effect(u, s, wk, touched, i, held[m]) if len(held.get(m) or ()) >= CONTROLS_PER_PAGE else "control"
                if isinstance(e, float):
                    row["holdout_controls"] = row.get("holdout_controls", 0) + 1
                else:
                    e = unit_effect(u, s, wk, touched, i, pools[m])
                if isinstance(e, float):
                    if m in BING_METRICS and hold:
                        hold_bing[m].append(e)
                        hold_weeks[m].append(_monday(u["date"]))
                    if not rollout:
                        effects[m].append(e)
                        weeks[m].append(_monday(u["date"]))
        for m in sources:
            row[m] = summarize(effects[m], weeks[m])
        for m in METRICS:
            row.setdefault(m, {"n": 0, "clusters": 0, "why": "no data source"})
        primary = pick_primary(row)
        row["primary"] = primary
        p = row[primary]
        if primary in weeks:
            row["weeks"] = sorted({str(w) for w in weeks[primary]})
            halves = split_halves(effects[primary], weeks[primary])
            row["halves"] = [round(h, 4) for h in halves] if halves else None
        if p.get("n", 0) < WORK_MIN_PAGES or p.get("clusters", 0) < WORK_MIN_WEEKS:
            row.update(verdict="not enough data",
                       why=f"{label(primary)}: {p.get('n', 0)} of {WORK_MIN_PAGES} pages, changed in {p.get('clusters', 0)} of "
                           f"{WORK_MIN_WEEKS} distinct weeks, measured over 28 days before and after "
                           f"({row['waiting']} still in their window, {row['mixed']} mixed with other changes, "
                           f"{row['confounded']} overlap a Google update)")
        elif hold:
            row.update(verdict="held", why=f"not judged during a Google update: {why_hold}")
        else:
            lo, hi = p["ci95"]
            row["verdict"] = "helps" if lo > 0 else "hurts" if hi < 0 else "no effect"
            row["why"] = (f"{label(primary)} est. {p['effect_pct']:+.0%} vs matched unchanged pages "
                          f"(95% CI {p['ci95_pct'][0]:+.0%} to {p['ci95_pct'][1]:+.0%}, n={p['n']} pages in "
                          f"{p['clusters']} change weeks)")
        if hold:                     # v25 (C36.F): Bing's read while Google is held, information only (never a verdict)
            b = summarize(hold_bing["bing_clicks"], hold_weeks["bing_clicks"])
            if b.get("n", 0) >= WORK_MIN_PAGES and b.get("ci95"):
                lo, hi = b["ci95"]
                row["bing_read"] = (f"Bing clicks est. {b['effect_pct']:+.0%} vs matched unchanged pages (95% CI "
                                    f"{b['ci95_pct'][0]:+.0%} to {b['ci95_pct'][1]:+.0%}, n={b['n']} pages in "
                                    f"{b['clusters']} change weeks, rollout edits included): "
                                    + ("helps" if lo > 0 else "hurts" if hi < 0 else "no effect")
                                    + " on Bing (information only: no verdict or switch-off during the hold)")
        if kind in HYGIENE:
            row["note"] = HYGIENE[kind]
        out[kind] = row
    return out


def history_entry(row: dict, day: date) -> dict:
    """What a later run needs to know of this verdict: its day, verdict, metric, units and change weeks."""
    p = row.get(row.get("primary") or "clicks") or {}
    return {"day": str(day), "verdict": row.get("verdict"), "primary": row.get("primary"), "n": p.get("n", 0),
            "clusters": p.get("clusters", 0), "effect": p.get("effect")}


def record_history(hist: dict, works: dict, day: date) -> dict:
    """works_history: kind -> verdicts, one per day (a rerun the same day replaces that day's), newest last."""
    out = {}
    for kind in set(hist) | set(works):
        rows = [h for h in hist.get(kind) or [] if isinstance(h, dict) and h.get("day") != str(day)]
        if kind in works:
            rows.append(history_entry(works[kind], day))
        out[kind] = sorted(rows, key=lambda h: str(h.get("day")))[-HISTORY_KEEP:]
    return out


def confirmed(row: dict, past: list[dict], day: date) -> str:
    """Why this "hurts" is not yet confirmed ("" when it is): a "hurts" on the same metric CONFIRM_DAYS+ days before
    (an entry without its metric, from before engine v8, never counts), and new evidence since (more units, or the
    earlier and the later change weeks each showing the loss on their own)."""
    import math
    cut = str(day - timedelta(days=CONFIRM_DAYS))
    before = [h for h in past if h.get("verdict") == "hurts" and str(h.get("day") or "") <= cut
              and h.get("primary") and h.get("primary") == row.get("primary")]
    if not before:
        return (f"kept on: switched off only when a measurement on {label(row.get('primary'))} {CONFIRM_DAYS}+ days "
                f"later agrees")
    p = row.get(row.get("primary") or "clicks") or {}
    more = p.get("n", 0) > max(int(h.get("n") or 0) for h in before)
    halves = row.get("halves") or []
    split = len(halves) == 2 and all(h <= math.log(1 - SWITCH_MIN_LOSS) for h in halves)
    if not (more or split):
        return "kept on: no new evidence since the earlier measurement (the same pages measured again)"
    return ""


def switch_off(ctx: Ctx, site: Site, works: dict, history: dict | None = None, write: bool = True,
               why_not: str = "--no-fix") -> list[dict]:
    """Record an engine decision switching a kind off where it hurts with confidence and the verdict is confirmed
    (see the notes above; `history` is works_history before this run). Each switch-off also goes to the owner inbox.
    Nothing is written when `write` is False (`why_not`: --no-fix, or control failed) or the site is paused; with
    control/settings.json unreadable nothing is written either (v13: the measurement still stands). Returns the
    decisions recorded."""
    import json
    import math
    from .. import control
    from . import owner_dm
    done = []
    if getattr(ctx, "cfg", None) is None:     # no configuration to switch (a bare report run)
        return done
    enabled = set(ctx.cfg.fixes_for(site))
    decisions = [d for d in control.decisions() if d.get("kind") == "fix"]
    paused = False
    if write:
        try:
            paused = site.domain in (control.settings().get("paused") or [])
        except control.SettingsUnreadable:
            write, why_not = False, "control failed: control/settings.json is unreadable, repair it in git"
    for kind, row in works.items():
        p = row.get(row.get("primary") or "clicks") or {}
        imp = row.get(IMPRESSIONS_OF.get(row.get("primary") or "clicks", "impressions")) or {}   # the same search engine
        if row.get("verdict") != "hurts" or kind in HYGIENE or kind in NOT_PER_PAGE or kind not in enabled or not p.get("ci99"):
            continue
        if kind in OWNER_ONLY:
            row["switch"] = OWNER_ONLY[kind]
            continue
        if kind not in SWITCHABLE or kind not in control.FIXES:
            row["switch"] = "reported: the engine switches off only the fixer's own per-page kinds"
            continue
        if p.get("clusters", 0) < WORK_MIN_WEEKS:
            row["switch"] = f"kept on: fewer than {WORK_MIN_WEEKS} distinct change weeks"
            continue
        if p["ci99"][1] >= math.log(1 - SWITCH_MIN_LOSS) or (imp.get("ci95") and imp["ci95"][0] > 0):
            row["switch"] = "kept on: the loss is not certain enough for an automatic switch-off"
            continue
        why = confirmed(row, list((history or {}).get(kind) or []), ctx.day)
        if why:
            row["switch"] = why
            continue
        ix = (row.get("index") or {}).get("index") or {}
        if ix.get("verdict") == "helps":   # pages becoming indexed keep the kind on; a crawl read never does
            row["switch"] = (f"kept on: Google indexes the changed pages more than matched unchanged ones within "
                             f"{INDEX_DAYS} days (est. {ix.get('effect_pp', 0):+.1f} pts, n={ix.get('n', 0)})")
            continue
        target = f"{site.domain}:{kind}"
        mine = [d for d in decisions if d.get("target") == target]
        first_off = next((i for i, d in enumerate(mine) if d.get("by") == ENGINE_BY and d.get("decision") == "disable"), None)
        if first_off is not None and any(d.get("decision") == "enable" for d in mine[first_off + 1:]):
            row["switch"] = "kept on: the owner switched it back on after the engine's switch-off"
            continue
        if paused or not write:
            row["switch"] = "would switch off: not written (" + ("site paused" if paused else why_not) + ")"
            continue
        note = json.dumps({"why": row["why"], "primary": row.get("primary"), "n": p.get("n"), "ci99": p.get("ci99"),
                           "day": str(ctx.day)})
        d = control.record("fix", target, "disable", by=ENGINE_BY, note=note, cfg=ctx.cfg)
        control.apply_settings(ctx.cfg)
        row["switched_off"] = d["id"]
        done.append(d)
        owner_dm(ctx, "impact", site, [f"Switched off {kind} on {site.domain}: {row['why']}.",
                                       f"Measured against unchanged pages with the same trend, 28 days before and after; "
                                       f"99% CI {math.exp(p['ci99'][0]) - 1:+.0%} to {math.exp(p['ci99'][1]) - 1:+.0%}.",
                                       f"Switch it back on in the dashboard (Controls) or: aeo decide fix {target} enable"])
    return done
