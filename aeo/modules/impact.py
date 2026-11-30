"""Impact (weekly, Monday): did the changes work? Search Console before/after for every change.

Changes come from two places:
  - the fixer's log (data/fixes/<domain>.json): FAQ markup, quick answers, internal links (on the target)
  - the crawl: a page whose title, H1 or meta description changed since the engine last saw it, e.g. a
    CTR rewrite from the plan done by hand. Recorded with the date it was first seen.
For each change, "before" is the newest archived 28-day window that ended before it and "after" is the
first window starting 7+ days after it (Google needs time to recrawl). The rest of the site over the same
two windows is the control, so a sitewide swing is not credited to the change. By fix type: changes
measured and the median lift (page change minus control change). Correlation, not proof; posts say so.
"""
from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path
from statistics import median

from .. import store
from ..config import Site, norm_url
from ..searchdata import windows_archived
from . import Ctx, publish

SETTLE_DAYS = 7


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


def measure(change: dict, windows: list[tuple[date, date, Path]], cache: dict) -> dict:
    d = date.fromisoformat(change["date"])
    before = [w for w in windows if w[1] < d]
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
    pb, pa = cache[b[2]].get(k), cache[a[2]].get(k)
    site_b = sum(v["clicks"] for kk, v in cache[b[2]].items() if kk != k)
    site_a = sum(v["clicks"] for kk, v in cache[a[2]].items() if kk != k)
    sb, sa = _summ(pb), _summ(pa)
    page_change, control = _pct(sa["clicks"], sb["clicks"]), _pct(site_a, site_b)
    lift = None if page_change is None or control is None else round(page_change - control, 3)
    return {**change, "status": "measured", "before_window": f"{b[0]}..{b[1]}", "after_window": f"{a[0]}..{a[1]}",
            "before": sb, "after": sa, "page_change": None if page_change is None else round(page_change, 3),
            "control_change": None if control is None else round(control, 3), "lift": lift}


def detect_edits(site: Site, audit_rows: dict, day: date) -> list[dict]:
    """Title / H1 / meta description changes since the last run, as changes to measure."""
    p = store.data("impact", "seen", f"{site.domain}.json")
    seen = store.read_json(p, {}) or {}
    now = {k: {"title": r.get("title", ""), "h1": r.get("h1", ""), "meta": r.get("meta_description", "")}
           for k, r in audit_rows.items() if r.get("status") == 200}
    changes = []
    if seen:
        for k, cur in now.items():
            old = seen.get(k)
            if not old:
                continue
            for field in ("title", "h1", "meta"):
                if old[field] and cur[field] and old[field] != cur[field]:
                    changes.append({"date": str(day), "url": audit_rows[k]["url"], "type": f"edit:{field}", "from": old[field][:160],
                                    "to": cur[field][:160], "source": "crawl"})
    store.write_json(p, now, indent=None)
    return changes


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    state = store.read_json(store.data("impact", f"{site.domain}.json"), {}) or {}
    changes = state.get("changes", [])
    known = {(c["date"], norm_url(c["url"]), c["type"]) for c in changes}
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    new = detect_edits(site, audit_rows, day) if audit_rows else []
    for f in store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []:
        if f.get("result") in ("live", "saved"):
            url = f.get("target") or f.get("url")
            new.append({"date": f["date"], "url": url, "type": f"fix:{f['fix']}", "from": "", "to": f.get("detail", "")[:160], "source": "fixer"})
    for c in new:
        key = (c["date"], norm_url(c["url"]), c["type"])
        if key not in known:
            known.add(key)
            changes.append(c)
    windows = windows_archived(site.domain)
    cache: dict = {}
    measured = [measure(c, windows, cache) for c in changes[-500:]]
    by_type: dict[str, dict] = {}
    for m in measured:
        t = by_type.setdefault(m["type"], {"changes": 0, "measured": 0, "lifts": []})
        t["changes"] += 1
        if m.get("status") == "measured":
            t["measured"] += 1
            if m.get("lift") is not None:
                t["lifts"].append(m["lift"])
    summary = {t: {"changes": v["changes"], "measured": v["measured"], "median_lift": round(median(v["lifts"]), 3) if v["lifts"] else None}
               for t, v in by_type.items()}
    store.write_json(store.data("impact", f"{site.domain}.json"), {"updated": str(day), "changes": measured, "by_type": summary})
    done = [m for m in measured if m.get("status") == "measured"]
    lines = ["*Do next*"]
    wins = sorted([m for m in done if (m.get("lift") or 0) > 0.1], key=lambda m: -(m["lift"] or 0))
    flops = sorted([m for m in done if (m.get("lift") or 0) < -0.1], key=lambda m: m["lift"] or 0)
    if flops:
        f = flops[0]
        lines.append(f"1. owner: review {f['type']} on {f['url']}: clicks {f['before']['clicks']}→{f['after']['clicks']} while the site moved {f['control_change']:+.0%}")
    if wins:
        w = wins[0]
        lines.append(f"{len(lines)}. agent: repeat {w['type']} on similar pages: {w['url']} clicks {w['before']['clicks']}→{w['after']['clicks']} (site {w['control_change']:+.0%})")
    if len(lines) == 1:
        lines.append("1. nothing to act on: results are still accumulating")
    lines.append(f"*Impact — {store.fmt_short(day)}* · {len(changes)} changes tracked · {len(done)} measured · {len(new)} new this run")
    for t, v in sorted(summary.items(), key=lambda kv: -kv[1]["changes"])[:4]:
        lift = f"median lift {v['median_lift']:+.0%}" if v["median_lift"] is not None else "no result yet"
        lines.append(f"• {t}: {v['changes']} changes · {v['measured']} measured · {lift}")
    lines.append("Lift = page change minus the rest of the site over the same windows. Correlation, not proof.")
    return {"changes": len(changes), "measured": len(done), "new": len(new), "post": publish(ctx, "impact", site, lines)}
