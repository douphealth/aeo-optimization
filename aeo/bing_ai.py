"""Bing Webmaster Tools "AI Performance" exports, dropped in by the owner.

Bing shows how often Copilot and Bing's AI answers cite a site (citations, cited pages, grounding queries), but its
Webmaster API has no endpoint for it, so the engine cannot pull it. The owner downloads the report's CSV exports into
data/bing/ai-performance/<domain>/ (any file name ending in .csv); this module reads them.

The parser is header-tolerant: it recognises a date, a query, a page and a citations column by name (case, spaces
and punctuation ignored). A column it does not recognise is reported, never guessed at; a file without a citations
column it recognises adds nothing. Exports of the same kind cover different periods, so they are never added
together: the newest file of each kind is read (by the newest date in it, else the file's modification time).
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from pathlib import Path

from . import store
from .config import norm_url

FOLDER = ("bing", "ai-performance")
COLUMNS = {
    "date": ("date", "day", "reportdate"),
    "query": ("groundingquery", "groundingqueries", "query", "queries", "searchquery", "keyword", "prompt"),
    "page": ("url", "page", "pageurl", "pages", "citedpage", "citedurl", "citedpages", "citedurls", "landingpage"),
    "citations": ("citations", "citation", "totalcitations", "citationcount", "aicitations", "timescited", "cited",
                  "numberofcitations"),
}


def _norm(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (h or "").lower())


def _int(v) -> int | None:
    s = re.sub(r"[,\s]", "", str(v or ""))
    try:
        return int(float(s)) if s else None
    except ValueError:
        return None


def _date(v) -> str | None:
    s = str(v or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date().isoformat()
        except ValueError:
            continue
    return None


def read_export(path: Path) -> dict:
    """One CSV export: {"file", "kind": "daily|queries|pages|unknown", "rows": [...], "columns": {role: header},
    "unknown_columns": [...], "missing": "reason" | None}."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    headers = [h for h in (reader.fieldnames or []) if h is not None]
    roles: dict[str, str] = {}
    unknown = []
    for h in headers:
        role = next((r for r, names in COLUMNS.items() if _norm(h) in names), None)
        if role and role not in roles:
            roles[role] = h
        else:
            unknown.append(h)
    out = {"file": path.name, "kind": "unknown", "rows": [], "columns": roles, "unknown_columns": unknown, "missing": None}
    if "citations" not in roles:
        out["missing"] = f"no citations column recognised (columns: {', '.join(headers) or 'none'})"
        return out
    kind = "queries" if "query" in roles else "pages" if "page" in roles else "daily" if "date" in roles else "unknown"
    if kind == "unknown":
        out["missing"] = f"no date, query or page column recognised (columns: {', '.join(headers)})"
        return out
    out["kind"] = kind
    for r in reader:
        n = _int(r.get(roles["citations"]))
        if n is None:
            continue
        row = {"citations": n}
        if "date" in roles:
            row["date"] = _date(r.get(roles["date"]))
        if kind == "queries":
            row["query"] = " ".join(str(r.get(roles["query"]) or "").lower().split())
        elif kind == "pages":
            row["url"] = str(r.get(roles["page"]) or "").strip()
        if kind == "daily" and not row.get("date"):
            continue
        if kind != "daily" and not (row.get("query") or row.get("url")):
            continue
        out["rows"].append(row)
    return out


def load(domain: str) -> dict:
    """The site's Bing AI performance: {"status": "measured|missing", "period", "citations", "pages", "queries",
    "files", "unknown_columns", "reason"}. Citations are Bing's own count; pages and queries are the newest export of
    each, most cited first. Nothing usable (or no folder): status "missing", never zeros."""
    folder = store.data(*FOLDER, domain)
    files = sorted(folder.glob("*.csv")) if folder.exists() else []
    res = {"status": "missing", "period": None, "citations": None, "pages": [], "queries": [], "files": [],
           "unknown_columns": [], "reason": None}
    if not files:
        res["reason"] = (f"no export in data/bing/ai-performance/{domain}/ (Bing Webmaster Tools > AI Performance > "
                         "Export; Bing has no API for this report)")
        return res
    parsed = []
    for p in files:
        try:
            e = read_export(p)
        except (OSError, csv.Error) as exc:
            e = {"file": p.name, "kind": "unknown", "rows": [], "columns": {}, "unknown_columns": [],
                 "missing": f"unreadable: {type(exc).__name__}"}
        dates = [r["date"] for r in e["rows"] if r.get("date")]
        e["newest"] = max(dates) if dates else date.fromtimestamp(p.stat().st_mtime).isoformat()
        e["dates"] = (min(dates), max(dates)) if dates else None
        parsed.append(e)
        res["files"].append({"file": e["file"], "kind": e["kind"], "rows": len(e["rows"]), "missing": e["missing"]})
        res["unknown_columns"] += [c for c in e["unknown_columns"] if c not in res["unknown_columns"]]
    newest = {}
    for e in parsed:
        if e["kind"] != "unknown" and e["rows"] and (e["kind"] not in newest or e["newest"] > newest[e["kind"]]["newest"]):
            newest[e["kind"]] = e
    if not newest:
        res["reason"] = "; ".join(f"{e['file']}: {e['missing'] or 'no rows'}" for e in parsed)
        return res
    res["status"] = "measured"
    daily = newest.get("daily")
    if daily:
        res["citations"] = sum(r["citations"] for r in daily["rows"])
        res["period"] = {"start": daily["dates"][0], "end": daily["dates"][1]}
    for kind, key in (("pages", "url"), ("queries", "query")):
        e = newest.get(kind)
        if not e:
            continue
        agg: dict[str, int] = {}
        for r in e["rows"]:
            agg[r[key]] = agg.get(r[key], 0) + r["citations"]
        res[kind] = [{key: k, "citations": n} for k, n in sorted(agg.items(), key=lambda kv: (-kv[1], kv[0]))]
        if res["period"] is None and e["dates"]:
            res["period"] = {"start": e["dates"][0], "end": e["dates"][1]}
    return res


def page_citations(bing: dict) -> dict[str, int]:
    """norm url -> citations, from the pages export (empty when there is none)."""
    return {norm_url(p["url"]): p["citations"] for p in bing.get("pages") or [] if p.get("url")}
