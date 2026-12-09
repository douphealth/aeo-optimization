"""search-console-seo (weekly, Monday): period-over-period Search Console analysis.

Runs the skill's own analyzer, unchanged (aeo/vendor/search_console_seo/gsc_analyze.py), on the
engine's Search Console data and turns its findings into tracked actions:

  declining pages     clicks down >20%, with the metric that moved alongside (never a guessed cause)
  CTR opportunities   positions 1-5 earning fewer clicks than the CTR curve: title/snippet rewrites
  rising queries      momentum to build on
  cannibalization     queries split across 2+ URLs: consolidate
  page-1 pushes       positions 8-12 with the est. gain at position 5

Inputs (the skill's DATA_CONTRACT.md):
  current   query x page for the latest 28-day window
  prior     the 28 days before: from the API, or an archived window ending 1-4 days before the current
            one starts (searchdata.archive_window keeps one window every 3+ days for 150 days; when the
            archived window ends early, the report is relabelled with its real dates)
  totals    both windows summed from the daily series, which includes anonymized queries
  devices / countries   API only
Without a prior window the run is current-only: CTR, page-1 and cannibalization findings stand, and
declining pages and rising queries are reported as not evaluated. Never compares against an empty or
partial window. Every projection carries "est."; the skill's markdown report is kept untruncated in
reports/<date>/search-console/<domain>.md.
While a Google core or spam update rolls out, and after it ends until the site's Search Console data reaches end + 7
(updates.evaluation_hold), declining pages and rising queries are listed as held and create no actions; CTR, page-1
and split-query findings carry on.
Each run reports every finding it evaluated (`current_keys`, C6), held and unpromoted ones included, so the
autopilot closes only actions whose finding is gone; an analyzer crash reports nothing and closes nothing.
"""
from __future__ import annotations

import csv
import json
import re
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urldefrag, urlsplit

from .. import store
from ..config import Site, norm_url
from ..searchdata import folder, load as load_search, windows_archived
from . import Ctx, fixer, publish, updates

VENDOR = Path(__file__).resolve().parents[1] / "vendor" / "search_console_seo"
ANALYZER = VENDOR / "gsc_analyze.py"
LAG = 3
FIELDS = ["query", "page", "clicks", "impressions", "position"]
# Findings that judge a change over time: held while a Google core or spam update rolls out and until the site's
# Search Console data reaches end + 7 (developers.google.com/search/docs/ranking/stay-informed). CTR, page-1 and
# split-query findings are not.
HELD_TYPES = ("declining_page", "rising_query")
# Declines the analyzer reads as lower demand at a held position: its own advice is "Monitor; no on-page fix
# indicated by the data" (settings.json finding_actions). Listed and kept in current_keys, never an action or a value.
MONITOR_CAUSES = ("impressions_drop",)
MONITOR_TEXT = "no on-page fix indicated"


# ---------------- inputs ----------------

def settings_for(site: Site, prop: str, period: int) -> dict:
    cfg = json.loads((VENDOR / "settings.json").read_text(encoding="utf-8"))
    terms = set()
    topics = " ".join(t.lower() for t in site.topics)
    norm = lambda b: " ".join(str(b).lower().split())
    for b in [*site.brand_names, site.domain.split(".")[0]]:
        b = norm(b)
        if not b:
            continue
        joined = re.sub(r"[^a-z0-9]+", "", b)
        if joined:
            terms.add(joined)
        generic = " " in b and re.search(r"(?<![a-z0-9])" + re.escape(b) + r"(?![a-z0-9])", topics)
        if b != joined and not generic:
            terms.add(b)
    for b in site.brand_terms:   # the owner's explicit brand spellings always count, in both forms
        b = norm(b)
        if b:
            terms.add(b)
            if re.sub(r"[^a-z0-9]+", "", b):
                terms.add(re.sub(r"[^a-z0-9]+", "", b))
    cfg.update(gsc_property=prop, compare_period=period, data_lag_days=LAG, brand_terms=sorted(terms),
               exclude_query_patterns=[r"^(site|inurl|intitle|cache|related|info):"])
    return cfg


def curve():
    data = json.loads((VENDOR / "ctr_curve.json").read_text(encoding="utf-8"))["positions"]
    pts = sorted((float(k), float(v)) for k, v in data.items())

    def at(pos: float) -> float:
        if pos <= pts[0][0]:
            return pts[0][1]
        for (p1, c1), (p2, c2) in zip(pts, pts[1:]):
            if pos <= p2:
                return c1 + (c2 - c1) * (pos - p1) / (p2 - p1)
        return pts[-1][1]
    return at


def _clean_rows(path: Path) -> list[dict]:
    """query x page rows; blank queries (anonymized) are not part of the contract. URLs that differ only by a
    #fragment (jump links) are one page: clicks are summed, impressions and position come from the row with
    the most impressions (Search Console counts an impression for each jump-link URL on the same result)."""
    if not path.exists():
        return []
    merged: dict[tuple[str, str], dict] = {}
    with path.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            q = (r.get("query") or "").strip()
            if not q:
                continue
            page = urldefrag(r.get("page", "")).url
            row = {"query": r.get("query", ""), "page": page, "clicks": r.get("clicks", ""), "impressions": r.get("impressions", ""),
                   "position": r.get("position", "")}
            key = (row["query"], page)
            if key not in merged:
                merged[key] = row
                continue
            a = merged[key]
            num = lambda v: float(v or 0)
            best = row if num(row["impressions"]) > num(a["impressions"]) else a
            clicks = min(num(a["clicks"]) + num(row["clicks"]), num(best["impressions"]))   # clicks never exceed impressions
            merged[key] = {**best, "clicks": int(clicks) if clicks == int(clicks) else clicks}
    return list(merged.values())


def _clean_pages(path: Path) -> list[dict]:
    """Page totals (they include anonymized queries). Jump-link URLs (#fragment) are one page, merged the same
    way as _clean_rows: clicks summed, impressions and position from the row with the most impressions."""
    if not path.exists():
        return []
    merged: dict[str, dict] = {}
    num = lambda v: float(v or 0)
    with path.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            page = urldefrag(r.get("page", "")).url
            if not page:
                continue
            row = {"page": page, "clicks": r.get("clicks", ""), "impressions": r.get("impressions", ""), "position": r.get("position", "")}
            a = merged.get(page)
            if a is None:
                merged[page] = row
                continue
            best = row if num(row["impressions"]) > num(a["impressions"]) else a
            clicks = min(num(a["clicks"]) + num(row["clicks"]), num(best["impressions"]))
            merged[page] = {**best, "clicks": int(clicks) if clicks == int(clicks) else clicks}
    return list(merged.values())


def _query_totals(rows: list[dict]) -> list[dict]:
    """query x page rows → one row per query (the shape the analyzer's page-level mode expects)."""
    agg: dict[str, list[float]] = {}
    for r in rows:
        a = agg.setdefault(r["query"], [0.0, 0.0, 0.0])
        i = float(r["impressions"] or 0)
        a[0] += float(r["clicks"] or 0)
        a[1] += i
        a[2] += float(r["position"] or 0) * i
    return [{"query": q, "clicks": int(c) if c == int(c) else c, "impressions": int(i), "position": round(w / i, 2) if i else ""}
            for q, (c, i, w) in agg.items() if i > 0]


def _top_query(page: str, cur_rows: list[dict], prior_rows: list[dict]) -> str | None:
    """The analyzer's own rule: the page's query with the largest click loss, then the most prior clicks, then A-Z."""
    now = {r["query"]: float(r["clicks"] or 0) for r in cur_rows if r["page"] == page}
    best = None
    for r in prior_rows:
        if r["page"] != page:
            continue
        a = float(r["clicks"] or 0)
        cand = (a - now.get(r["query"], 0.0), a, r["query"])
        if best is None or (cand[0], cand[1]) > (best[0], best[1]) or ((cand[0], cand[1]) == (best[0], best[1]) and cand[2] < best[2]):
            best = cand
    return best[2] if best else None


def page_level_declines(t: Path, cur_rows: list[dict], prior_rows: list[dict], cur_pages: list[dict], prior_pages: list[dict],
                        common: list[str]) -> tuple[list[dict] | None, str]:
    """Declining pages from page totals, by the same analyzer in its page-level (reduced) mode.

    Its full mode adds a page's clicks up from query x page rows, which leave out anonymized queries; on a
    content site that is often most of the clicks, so real losses look small or vanish. Returns the declining
    pages (top query filled in from the query x page rows) and that section of the markdown report."""
    d = t / "pages"
    d.mkdir()
    _write(d / "q_cur.csv", ["query", "clicks", "impressions", "position"], _query_totals(cur_rows))
    _write(d / "q_pri.csv", ["query", "clicks", "impressions", "position"], _query_totals(prior_rows))
    _write(d / "p_cur.csv", ["page", "clicks", "impressions", "position"], cur_pages)
    _write(d / "p_pri.csv", ["page", "clicks", "impressions", "position"], prior_pages)
    args = ["--current", str(d / "q_cur.csv"), "--prior", str(d / "q_pri.csv"),
            "--current-pages", str(d / "p_cur.csv"), "--prior-pages", str(d / "p_pri.csv"), *common]
    code, out, _ = run_analyzer(args + ["--json"])
    if code != 0:
        return None, ""
    declining = json.loads(out).get("declining_pages")
    if declining is None:
        return None, ""
    for x in declining:
        x["top_query"] = x.get("top_query") or _top_query(x["page"], cur_rows, prior_rows)
    code, md, _ = run_analyzer(args)
    section = ""
    if code == 0:
        m = re.search(r"\*\*\U0001f53b Declining pages\*\*.*?(?=\n\n\*\*|\Z)", md, re.S)
        if m:
            from ..vendor.search_console_seo.gsc_analyze import md_cell
            section = m.group(0)
            for x in declining:   # table rows are in list order; put the filled-in top query where it said n/a
                if x["top_query"]:
                    section = section.replace("| n/a (no query x page data) |", f"| {md_cell(chr(34) + x['top_query'] + chr(34))} |", 1)
                elif "| n/a (no query x page data) |" in section:
                    section = section.replace("| n/a (no query x page data) |", "| (anonymized queries only) |", 1)
    return declining, section


def _write(path: Path, fields: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def totals(daily: list[dict], start: date, end: date) -> dict | None:
    """Window totals from the daily series; None unless every day of the window is present."""
    days = {r["date"]: r for r in daily}
    clicks = impr = weighted = 0.0
    d = start
    while d <= end:
        r = days.get(str(d))
        if r is None:
            return None
        c, i = float(r.get("clicks") or 0), float(r.get("impressions") or 0)
        clicks, impr, weighted = clicks + c, impr + i, weighted + float(r.get("position") or 0) * i
        d += timedelta(days=1)
    if impr <= 0:
        return None
    return {"clicks": int(round(clicks)), "impressions": int(round(impr)), "position": round(weighted / impr, 2)}


def find_prior(domain: str, start: date, end: date, api_meta: dict) -> tuple[Path | None, date | None, date | None, str]:
    period = (end - start).days + 1
    f = folder(domain)
    if api_meta.get("prior_start") and (f / "gsc_queries_prior.csv").exists():
        return f / "gsc_queries_prior.csv", date.fromisoformat(api_meta["prior_start"]), date.fromisoformat(api_meta["prior_end"]), "api"
    best = None
    for a, b, p in windows_archived(domain):
        if (b - a).days + 1 == period and start - timedelta(days=4) <= b < start:
            if best is None or b > best[1]:
                best = (a, b, p)
    if best:
        return best[2], best[0], best[1], "archive"
    return None, None, None, ""


def run_analyzer(args: list[str]) -> tuple[int, str, str]:
    proc = subprocess.run([sys.executable, "-I", "-X", "utf8", str(ANALYZER), *args], capture_output=True, text=True,
                          encoding="utf-8", timeout=600)
    return proc.returncode, proc.stdout, proc.stderr.strip()


# ---------------- findings → items ----------------

def _path(url: str) -> str:
    return urlsplit(url).path or "/" if url.startswith("http") else url


def items_from(res: dict, rows: list[dict], cfg: dict, current_only: bool) -> list[dict]:
    """One flat, value-ranked list. est_clicks is per 28 days; observed losses are labelled as such."""
    ctr_at = curve()
    by_query: dict[str, list[dict]] = {}
    for r in rows:
        by_query.setdefault(r["query"], []).append(r)

    def ranking_page(q: str) -> str:
        cands = by_query.get(q, [])
        return max(cands, key=lambda r: float(r["impressions"] or 0))["page"] if cands else ""

    fa = cfg["finding_actions"]
    split = {c["query"] for c in (res.get("cannibalization") or [])}   # valued once, by the consolidation item
    out = []
    if not current_only:
        for d in (res.get("declining_pages") or []):
            code = d.get("cause_code") or "unexplained"
            text = fa.get(f"declining_page:{code}", fa["declining_page:unexplained"]).format(page=_path(d["page"]), query=d.get("top_query") or "its top query")
            out.append({"type": "declining_page", "page": d["page"], "query": d.get("top_query", ""), "priority": d.get("priority"),
                        "est_clicks": float(d["click_loss"]), "basis": "observed loss", "evidence": f"clicks {d['clicks_prior']}→{d['clicks_now']} · {d.get('likely_cause', '')}",
                        "action": text, "cause": code, **({"monitor": True} if code in MONITOR_CAUSES else {})})
        for q in (res.get("rising_queries") or []):
            if q["query"] in split:
                continue
            page = ranking_page(q["query"])
            pos, prior_pos = q.get("position_now") or 10, q.get("position_prior")
            est = max(0.0, q["impressions"] * ctr_at(pos) - (q.get("impressions_prior") or 0) * ctr_at(prior_pos or pos))
            out.append({"type": "rising_query", "page": page, "query": q["query"], "priority": q.get("priority"),
                        "est_clicks": round(est, 1), "basis": "est.", "evidence": q.get("trend", ""),
                        "action": fa["rising_query"].format(query=q["query"])})
    for c in (res.get("ctr_opportunities") or []):
        page = ranking_page(c["query"])
        out.append({"type": "ctr_opportunity", "page": page, "query": c["query"], "priority": c.get("priority"),
                    "est_clicks": float(c["est_click_gain"]), "basis": "est.",
                    "evidence": f"position {c['position']} · CTR {c['ctr']:.1%} vs {c['expected_ctr']:.1%} expected · {c['impressions']} impr.",
                    "action": fa["ctr_opportunity"].format(query=c["query"], position=c["position"], gap=f"{c['gap_pp']}pp")})
    for c in (res.get("cannibalization") or []):
        urls = c.get("urls", [])
        best = c.get("best_page") or (urls[0]["page"] if urls else "")
        best_pos = min((u.get("position") or 99 for u in urls), default=10)
        clicks = sum(u.get("clicks", 0) for u in urls)
        est = max(0.0, c["query_impressions"] * ctr_at(best_pos) - clicks)
        out.append({"type": "cannibalization", "page": best, "query": c["query"], "priority": c.get("priority"),
                    "est_clicks": round(est, 1), "basis": "est.",
                    "evidence": f"{len(urls)} URLs share {c['query_impressions']} impr.: " + ", ".join(f"{_path(u['page'])} {u['share']:.0%}" for u in urls[:3]),
                    "action": fa["cannibalization"].format(query=c["query"], page=_path(best))})
    for p in (res.get("page1_opportunities") or []):
        out.append({"type": "page1_opportunity", "page": p.get("ranking_page", ""), "query": p["query"], "priority": p.get("priority"),
                    "est_clicks": float(p["est_click_gain"]), "basis": "est.",
                    "evidence": f"position {p['position']} · {p['impressions']} impr. · {p['clicks']} clicks",
                    "action": fa["page1_opportunity"].format(query=p["query"], position=p["position"], page=_path(p.get("ranking_page", "")))})
    rank = {"critical": 0, "high": 1, "medium": 2}
    out.sort(key=lambda i: (rank.get(i.get("priority") or "", 3), -i["est_clicks"]))
    return out


# ---------------- run ----------------

def analyze(site: Site, day: date, log=print) -> dict:
    """Build the inputs, run the analyzer, return {mode, result, markdown, items, ...} or {error}."""
    sd = load_search(site.domain)
    meta = sd.meta.get("gsc", {}) or {}
    if not (meta.get("start") and meta.get("end")):
        return {"error": "no Search Console window on record (run `aeo pull`)"}
    start, end = date.fromisoformat(meta["start"]), date.fromisoformat(meta["end"])
    period = (end - start).days + 1
    cur_rows = _clean_rows(folder(site.domain) / "gsc_queries.csv")
    if not cur_rows:
        return {"error": f"no query rows for {start}..{end}"}
    prior_path, p_start, p_end, prior_src = find_prior(site.domain, start, end, meta)
    current_only = prior_path is None
    prop = meta.get("property") or site.gsc_property or f"sc-domain:{site.domain}"
    cfg = settings_for(site, prop, period)
    as_of = end + timedelta(days=LAG)
    with tempfile.TemporaryDirectory(prefix="aeo-gsc-") as tmp:
        t = Path(tmp)
        _write(t / "current.csv", FIELDS, cur_rows)
        prior_rows = cur_rows if current_only else _clean_rows(prior_path)
        if not prior_rows:
            current_only, prior_rows = True, cur_rows
        _write(t / "prior.csv", FIELDS, prior_rows)
        (t / "settings.json").write_text(json.dumps(cfg, indent=1), encoding="utf-8")
        args = ["--current", str(t / "current.csv"), "--prior", str(t / "prior.csv"), "--config", str(t / "settings.json"),
                "--property", prop, "--as-of", str(as_of)]
        cur_tot = totals(sd.daily, start, end)
        pri_tot = totals(sd.daily, p_start, p_end) if p_start else totals(sd.daily, start - timedelta(days=period), start - timedelta(days=1))
        if cur_tot and (pri_tot or current_only):
            _write(t / "totals.csv", ["period", "clicks", "impressions", "position"],
                   [{"period": "current", **cur_tot}, {"period": "prior", **(cur_tot if current_only else pri_tot)}])
            args += ["--totals", str(t / "totals.csv")]
        f = folder(site.domain)
        for flag, fname, dim in (("--devices", "gsc_devices.csv", "device"), ("--countries", "gsc_countries.csv", "country")):
            if not current_only and prior_src == "api" and (f / fname).exists() and (f / fname).stat().st_size > 40:
                with (f / fname).open(newline="", encoding="utf-8") as fh:
                    rows = [r for r in csv.DictReader(fh) if (r.get("query") or "").strip()]
                if rows:
                    _write(t / fname, ["query", dim, "clicks", "impressions", "position"], rows)
                    args += [flag, str(t / fname)]
        code, out, err = run_analyzer(args + ["--json"])
        if code != 0:   # a crash, not missing data: the run reports it (and closes nothing)
            return {"error": err or f"analyzer exit {code}", "failed": True}
        res = json.loads(out)
        markdown = ""
        if not current_only:
            code, markdown, err = run_analyzer(args)
            markdown = markdown if code == 0 else ""
        res["declining_source"] = "query x page rows"
        if not current_only and prior_src == "api" and meta.get("pages_prior"):
            cur_pages, prior_pages = _clean_pages(f / "gsc_pages.csv"), _clean_pages(f / "gsc_pages_prior.csv")
            if cur_pages and prior_pages:
                common = ["--config", str(t / "settings.json"), "--property", prop, "--as-of", str(as_of)]
                if "--totals" in args:
                    common += ["--totals", str(t / "totals.csv")]
                declining, section = page_level_declines(t, cur_rows, prior_rows, cur_pages, prior_pages, common)
                if declining is not None:
                    counts = res.setdefault("counts", {})
                    for old, sign in ((res.get("declining_pages") or [], -1), (declining, 1)):
                        for d in old:
                            if d.get("priority") in counts:
                                counts[d["priority"]] += sign
                    res["declining_pages"], res["declining_source"] = declining, "page totals"
                    if markdown and section:
                        markdown = re.sub(r"\*\*\U0001f53b Declining pages\*\*.*?(?=\n\n\*\*|\Z)", lambda _: section, markdown, count=1, flags=re.S)
    if not current_only and p_start and p_end != start - timedelta(days=1):
        # the analyzer labels the prior window as the 28 days right before; say which window was really used
        from ..vendor.search_console_seo.gsc_analyze import frange
        assumed = (start - timedelta(days=period), start - timedelta(days=1))
        res.setdefault("periods", {})["prior"] = {"start": str(p_start), "end": str(p_end)}
        if markdown:
            markdown = markdown.replace(f"vs. {frange(*assumed)}", f"vs. {frange(p_start, p_end)}")
    if current_only:
        for k in ("declining_pages", "rising_queries"):
            res[k] = []
        # property totals for the prior window come from the daily series (real data, site level only);
        # page and query changes stay "not evaluated" until a prior query x page window exists
        res["summary"] = {**res.get("summary", {}), "clicks_prior": (pri_tot or {}).get("clicks"),
                          "impressions_prior": (pri_tot or {}).get("impressions"), "position_prior": (pri_tot or {}).get("position"),
                          "prior_source": "daily totals" if pri_tot else ""}
    items = items_from(res, cur_rows, cfg, current_only)
    return {"mode": "current-only" if current_only else f"period-over-period ({prior_src})", "result": res, "markdown": markdown,
            "items": items, "window": [str(start), str(end)], "prior": [str(p_start), str(p_end)] if p_start else None,
            "property": prop, "low_volume": bool(res.get("summary", {}).get("low_volume"))}


def _pct(now, prior) -> str:
    if prior in (None, 0) or now is None:
        return ""
    return f" ({(now - prior) / prior:+.0%})"


TYPES = ("declining_page", "rising_query", "ctr_opportunity", "cannibalization", "page1_opportunity")


def item_key(it: dict) -> str:
    """A finding's stable action key (C6): its type and the page (declining pages) or the query (the rest), so the
    same finding stays one action when its numbers move (a position of 8.86 one week and 8.83 the next)."""
    ident = it.get("page") if it["type"] == "declining_page" else it.get("query")
    return f"gsc {it['type']} {store._key(str(ident or ''))}"


def adopt_legacy(domain: str, items: list[dict], day) -> int:
    """Open gsc actions raised before item_key carry their text as key, numbers included, so a finding whose position
    moved would look new and its action gone. Each current finding gives its stable key to the open legacy action
    that names it (its quoted query, or its page for a declining page): the one worded as today, else the newest.
    Other open copies of the same finding are closed as "same finding as #N". Returns how many rows changed."""
    rows = store.actions()
    mine = [r for r in rows if r.get("site") == domain and r.get("status") != "done" and str(r.get("source", "")).startswith("gsc:")]
    by_key = {(r["source"], r.get("key")): r for r in mine}
    legacy = [r for r in mine if not str(r.get("key") or "").startswith("gsc ") and r.get("key") != "gsc-site-drop"]
    changed = 0
    for it in items:
        src, k = f"gsc:{it['type']}", item_key(it)
        ident = _path(it.get("page") or "") if it["type"] == "declining_page" else it.get("query")
        if not ident:
            continue
        pat = (re.compile(r"(?<!\S)" + re.escape(ident) + r"(?=[\s;,]|$)") if it["type"] == "declining_page"
               else re.compile(re.escape(f'"{ident}"'), re.I))
        cands = [r for r in legacy if r["source"] == src and pat.search(str(r.get("action", "")))]
        if not cands:
            continue
        keep = by_key.get((src, k))
        if keep is None:
            keep = ([r for r in cands if r.get("key") == store._key(it["action"])] or sorted(cands, key=lambda r: r["id"]))[-1]
            keep["key"] = k
            by_key[(src, k)] = keep
        for r in cands:
            legacy.remove(r)
            if r is not keep:
                r["status"], r["done"] = "done", str(day)
                r["evidence"] = (r.get("evidence", "") + f" · done: same finding as #{keep['id']}").strip(" ·")
        changed += len(cands)
    if changed:
        store.save_actions(rows)
    return changed


def monitor_only(it: dict) -> bool:
    """A declining page whose only advice is to monitor (lower demand at a held position): never an action or a value.
    Items written before `cause` was stored are recognised by the analyzer's own wording."""
    return it.get("type") == "declining_page" and (it.get("cause") in MONITOR_CAUSES or MONITOR_TEXT in str(it.get("action", "")).lower())


def close_monitor_only(domain: str, day) -> int:
    """Close the open gsc:declining_page actions that only ask to monitor (raised before gsc stopped promoting them).
    Returns how many closed; nothing is left to close on later runs."""
    rows = store.actions()
    n = 0
    for r in rows:
        if r.get("site") == domain and r.get("status") != "done" and r.get("source") == "gsc:declining_page" \
                and MONITOR_TEXT in str(r.get("action", "")).lower():
            r["status"], r["done"] = "done", str(day)
            r["evidence"] = (r.get("evidence", "") + " · done: monitor only: impressions fell at a held position "
                             "(lower demand); the data indicates no on-page fix").strip(" ·")
            n += 1
    if n:
        store.save_actions(rows)
    return n


def site_drop_text(s: dict) -> str | None:
    """The current-only 'clicks fell' ask, or None when the drop is under 25% (or there is no prior total)."""
    cp, cn = s.get("clicks_prior"), s.get("clicks")
    if not (cp and cn is not None and cp >= 100 and (cp - cn) / cp >= 0.25):
        return None
    return (f"clicks fell {(cp - cn) / cp:.0%} ({cp}→{cn}, 28 days vs the 28 before): add the GSC_SERVICE_ACCOUNT_JSON "
            "secret so next Monday's run names the pages and queries that lost them")


def current_keys(items: list[dict], current_only: bool, drop: str | None) -> dict:
    """Every finding this run evaluated, held and unpromoted ones included, by action source (C6). In current-only
    mode declining pages and rising queries were not evaluated, so their open actions are not judged."""
    out = {f"gsc:{t}": [] for t in TYPES if not (current_only and t in HELD_TYPES)}
    for it in items:
        out.setdefault(f"gsc:{it['type']}", []).extend(store.action_keys(it["action"], item_key(it)))
    out["gsc:site_drop"] = store.action_keys(drop, "gsc-site-drop") if drop and current_only else []
    return out


WRITTEN_META = ("seo_meta", "seo_title", "seo_description")


def recent_seo_meta(domain: str, day, days: int = 28) -> set[str]:
    """Pages (norm_url) whose SEO title or description an owner seo_meta decision, or the engine (seo_title /
    seo_description, aeo/modules/seo_auto.py), wrote within `days` of `day`."""
    out: set[str] = set()
    for r in store.read_json(store.data("fixes", f"{domain}.json"), []) or []:
        if not isinstance(r, dict) or r.get("fix") not in WRITTEN_META or r.get("reverted") or r.get("result") not in fixer.APPLIED:
            continue
        try:
            when = date.fromisoformat(str(r.get("date", ""))[:10])
        except ValueError:
            continue
        if 0 <= (day - when).days < days and r.get("url"):
            out.add(norm_url(r["url"]))
    return out


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    out = analyze(site, day, log=ctx.log)
    if out.get("error"):
        store.log_run("gsc", site.domain, out["error"], day)
        ctx.log(f"[{site.domain}] search-console-seo: {out['error']}")
        return {"error": out["error"], **({"failed": True} if out.get("failed") else {})}
    res, items = out["result"], out["items"]
    hold, why = updates.evaluation_hold(day, site.domain)
    if hold:
        for it in items:
            if it["type"] in HELD_TYPES:
                it["held"] = f"held: {why}"
    active = [i for i in items if not i.get("held") and not monitor_only(i)]
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    # Claude drafts paste-ready titles and descriptions for the top CTR fixes
    drafted = 0
    # no drafting provider (or the owner's no-AI setting): no draft, no call
    for it in [i for i in items if i["type"] == "ctr_opportunity"][:5] if getattr(ctx.drafter, "available", False) else []:
        row = audit_rows.get(norm_url(it["page"]), {})
        d = ctx.drafter.json(
            "You write search result titles and meta descriptions for a content website. Be factual and specific; no clickbait, no claims the page does not support, no dates unless given.",
            f"Query people search: {it['query']}\nThe page ranks {it['evidence']}.\nCurrent title: {row.get('title', '')}\n"
            f"Current meta description: {row.get('meta_description', '')}\nPage intro: {row.get('intro', '')[:600]}\n\n"
            "Write a title (max 60 characters, the query's words early) and a meta description (120-155 characters) that answers the query directly.",
            {"type": "object", "properties": {"title": {"type": "string"}, "meta_description": {"type": "string"}},
             "required": ["title", "meta_description"], "additionalProperties": False}, max_tokens=2000, tier="cheap")
        if d:
            from ..llm import drafted_by
            if drafted_by(ctx.drafter):
                d["drafted_by"] = drafted_by(ctx.drafter)
            it["draft"], drafted = d, drafted + 1
    s = res.get("summary", {})
    store.write_json(store.data("gsc", f"{site.domain}.json"), {
        "updated": str(day), "mode": out["mode"], "property": out["property"], "window": out["window"], "prior": out["prior"],
        "summary": s, "counts": res.get("counts", {}), "low_volume": out["low_volume"], "items": items[:300],
        "declining_source": res.get("declining_source", ""),
        "breakdown": (res.get("breakdown") or [])[:5],
        "not_evaluated": ["declining pages", "rising queries"] if out["mode"] == "current-only" else [],
        "held": f"held: {why}" if hold else "",
    })
    if out["markdown"]:
        store.write_text(store.path("reports", str(day), "search-console", f"{site.domain}.md"), out["markdown"])
    # critical and high findings become actions; low-volume sites (no priorities) get their top 3 by est. value;
    # held findings create none (and, being still found, keep the actions they already have: current_keys)
    adopt_legacy(site.domain, items, day)
    close_monitor_only(site.domain, day)     # "monitor; no on-page fix" is not work: listed in the data, never an action
    # a page whose title/description the owner set (seo_meta) in the last 28 days is being measured, not re-asked:
    # its CTR finding still shows in the data but reopens no action until a full window covers the new snippet
    recent_meta = recent_seo_meta(site.domain, day)
    active = [i for i in active if not (i["type"] == "ctr_opportunity" and norm_url(i["page"]) in recent_meta)]
    picked = [i for i in active if i.get("priority") in ("critical", "high")] or (active[:3] if out["low_volume"] else [])
    for it in picked[:8]:
        store.add_action(site.domain, it["action"], f"gsc:{it['type']}", "agent" if it["type"] != "declining_page" else ctx.owner,
                         link=it["page"], evidence=f"{it['evidence']} · {it['basis']} {it['est_clicks']:.0f} clicks/28d",
                         impact=it["est_clicks"], when=day, key=item_key(it))
    cp, cn = s.get("clicks_prior"), s.get("clicks")
    current_only = out["mode"] == "current-only"
    drop = site_drop_text(s)
    if current_only and drop:
        store.add_action(site.domain, drop, "gsc:site_drop", ctx.owner,
                         evidence=f"Search Console daily totals {out['window'][0]}..{out['window'][1]}", impact=float(cp - cn), when=day, key="gsc-site-drop")
    counts = {t: sum(1 for i in items if i["type"] == t) for t in ("declining_page", "ctr_opportunity", "rising_query", "cannibalization", "page1_opportunity")}
    lines = ["*Do next*"]
    for n, it in enumerate(active[:3], 1):
        lines.append(f"{n}. {it['action']} · {it['basis']} +{it['est_clicks']:.0f} clicks/28d")
    if len(lines) == 1:
        lines.append("1. nothing to fix this week")
    head = (f"*Search Console — {store.fmt_short(day)}* · clicks {s.get('clicks', 0)}{_pct(s.get('clicks'), s.get('clicks_prior'))}"
            f" · impr. {s.get('impressions', 0)}{_pct(s.get('impressions'), s.get('impressions_prior'))} · pos {s.get('position') or 0:.1f}")
    lines.append(head)
    if out["low_volume"]:
        lines.append(f"Low volume: under {s.get('low_volume_threshold', 1000)} clicks, so patterns are unreliable and no priorities are set.")
    if out["mode"] == "current-only":
        lines.append("Current window only: declining pages and rising queries need a prior window (GSC API secret, or the next window in 4 weeks).")
    lines.append(f"{counts['ctr_opportunity']} CTR · {counts['page1_opportunity']} page-1 · {counts['cannibalization']} split queries"
                 + ("" if out["mode"] == "current-only" else f" · {counts['declining_page']} declining · {counts['rising_query']} rising"))
    n_monitor = sum(1 for i in items if monitor_only(i) and not i.get("held"))
    if n_monitor:
        lines.append(f"{n_monitor} declining page(s) only lost demand at a held position: monitored, no action")
    n_held = sum(1 for i in items if i.get("held"))
    if n_held:
        lines.append(f"{counts['declining_page']} declining · {counts['rising_query']} rising: held: {why}, no actions until then "
                     f"(Google: wait for completion plus a week, https://developers.google.com/search/docs/ranking/stay-informed)")
    lines.append(f"Details → {ctx.link(f'data/gsc/{site.domain}.json')}")
    return {"mode": out["mode"], "items": len(items), "counts": counts, "drafted": drafted, "low_volume": out["low_volume"],
            "held": n_held, "current_keys": current_keys(items, current_only, drop), "post": publish(ctx, "gsc", site, lines)}
