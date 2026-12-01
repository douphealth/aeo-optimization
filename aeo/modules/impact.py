"""Impact (weekly, Monday): did the changes work? Search Console before/after for every change.

Changes come from two places:
  - the fixer's log (data/fixes/<domain>.json): FAQ markup, quick answers, internal links (on the target)
  - the crawl: a page whose title, H1 or meta description changed since the engine last saw it, e.g. a
    CTR rewrite from the plan done by hand. Recorded with the date it was first seen.
For each change, "before" is the newest archived 28-day window that ended before it and "after" is the
first window starting 7+ days after it (Google needs time to recrawl). The rest of the site over the same
two windows is the control, so a sitewide swing is not credited to the change. By fix type: changes
measured and the median lift (page change minus control change). Correlation, not proof; posts say so.
A measurement whose span (before window start to after window end) overlaps a Google core or spam rollout is
marked confounded with the update's name: still listed, never counted as a win, a loss or in the medians.
"""
from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path
from statistics import median

from .. import store
from ..config import Site, norm_url
from ..searchdata import windows_archived
from . import Ctx, publish, updates

SETTLE_DAYS = 7
MIN_CONTROL_CLICKS = 20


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


def detect_edits(site: Site, audit_rows: dict, day: date) -> list[dict]:
    """Title / H1 / meta description changes since the last run, as changes to measure."""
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
                # the edit happened after the old value was last seen and by the crawl that first saw the new one
                changes.append({"date": cur["checked"], "since": old.get("checked") or "", "url": audit_rows[k]["url"],
                                "type": f"edit:{field}", "from": old[field][:160], "to": cur[field][:160], "source": "crawl"})
    # pages missing from this audit keep their last known values, so a page that drops out and returns is not an "edit"
    store.write_json(p, {**seen, **now}, indent=None)
    return changes


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    state = store.read_json(store.data("impact", f"{site.domain}.json"), {}) or {}
    changes = state.get("changes", [])
    known = {(c["date"], norm_url(c["url"]), c["type"]) for c in changes}
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    new = detect_edits(site, audit_rows, day) if audit_rows else []
    for f in store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []:
        if f.get("result") in ("live", "saved", "unverified"):
            url = f.get("target") or f.get("url")
            new.append({"date": f["date"], "url": url, "type": f"fix:{f['fix']}", "from": "", "to": f.get("detail", "")[:160], "source": "fixer"})
    added = []
    for c in new:
        key = (c["date"], norm_url(c["url"]), c["type"])
        if key not in known:
            known.add(key)
            changes.append(c)
            added.append(c)
    windows = windows_archived(site.domain)
    cache: dict = {}
    others = [(c["date"], norm_url(c["url"])) for c in changes]
    # a measured change keeps its result: the windows it used are eventually pruned from the archive
    measured = [confound(c) if c.get("status") == "measured" else confound(measure(c, windows, cache, others)) for c in changes]
    by_type: dict[str, dict] = {}
    for m in measured:
        t = by_type.setdefault(m["type"], {"changes": 0, "measured": 0, "confounded": 0, "lifts": [], "gain": 0.0})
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
                   "median_lift": round(median(v["lifts"]), 3) if v["lifts"] else None, "click_gain": round(v["gain"], 1)}
               for t, v in by_type.items()}
    store.write_json(store.data("impact", f"{site.domain}.json"), {"updated": str(day), "changes": measured, "by_type": summary})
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
    if mixed:
        names = sorted({n.strip() for m in mixed for n in m["confounded"].split(",")})
        lines.append(f"{len(mixed)} measurements overlap {', '.join(names[:2])}: listed in the data, not counted as wins or losses.")
    lines.append("Gain = clicks after minus clicks before scaled by the rest of the site's change. Correlation, not proof.")
    return {"changes": len(changes), "measured": len(done), "new": len(added), "post": publish(ctx, "impact", site, lines)}
