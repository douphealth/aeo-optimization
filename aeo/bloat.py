"""Index-bloat report from Bing's crawl issues (v17, docs/engine-contracts.md C26.F). Report only.

v16 marked `path:/wp-content/` "SAFE-410" with a `starts_with` expression on real GearUpToFit data: applied, that rule
would answer 410 for every image, stylesheet and script of the site. This module replaces that analysis:

  - WordPress internals and static files are never a pattern: /wp-content/, /wp-includes/, /wp-json/, /wp-admin/ and
    the extensions in STATIC_EXT are counted as `static` and left out.
  - Only 404/410 rows are bloat evidence. A 301 is a redirect doing its job, a 200 a live page, a 5xx a server error:
    none of them is a URL to answer 410 for.
  - Query patterns match the exact parameter name (`any(http.request.uri.args.names[*] == "replytocom")`), never a
    substring of the query string; path patterns match only the path's first segment, the same thing the expression
    tests (`starts_with(http.request.uri.path, "/tag/")`).
  - A pattern is a `candidate` only with 2+ URLs of evidence, no sitemap URL the expression would also match and no
    URL known to answer 200 (a 2xx row of the same report) it would also match. /feed/, /page/ and /author/ are never
    candidates: a rule on them would answer 410 for the live RSS feed, pagination or author archives.
  - Matching is case-sensitive, like Cloudflare's path and argument tests: nothing is lowercased for a match.
  - Nothing here writes to Cloudflare or anywhere else: the expression is text for the owner to review.

No network: reads data/search/<domain>/bing_crawl_issues.csv and data/crawl/<domain>.json.
"""
from __future__ import annotations

import csv
from collections import Counter
from urllib.parse import parse_qsl, urlsplit

from . import store

STATIC_PREFIXES = ("/wp-content/", "/wp-includes/", "/wp-json/", "/wp-admin/")
STATIC_EXT = {"css", "js", "png", "jpg", "jpeg", "gif", "webp", "avif", "svg", "ico", "woff", "woff2", "ttf", "otf",
              "eot", "map", "xml", "txt", "pdf", "mp4", "webm", "mp3", "json"}
EVIDENCE_CODES = {"404", "410"}
PATH_SEGMENTS = ("tag", "attachment", "author", "page", "feed", "amp", "comment-page")
NEVER_CANDIDATE = ("path:/feed/", "path:/page/", "path:/author/")
MIN_EVIDENCE = 2
REPORT_ONLY = ("report only: the engine never writes a Cloudflare rule; review the URLs, then add a rule by hand if "
               "they really are gone")


def _split(url: str):
    return urlsplit(url if "://" in url else f"https://{url}")


def is_static(url: str) -> bool:
    path = (_split(url).path or "/").lower()
    if path.startswith(STATIC_PREFIXES):
        return True
    last = path.rstrip("/").rsplit("/", 1)[-1]
    return "." in last and last.rsplit(".", 1)[-1] in STATIC_EXT


def pattern_of(url: str) -> str | None:
    """The URL's structural pattern, or None for static files and WordPress internals (never a pattern)."""
    if is_static(url):
        return None
    sp = _split(url)
    names = [k.strip() for k, _ in parse_qsl(sp.query, keep_blank_values=True) if k.strip()]
    if names:
        return f"query:{names[0]}"
    segs = [s for s in (sp.path or "/").split("/") if s]
    if segs and segs[0] in PATH_SEGMENTS:
        return f"path:/{segs[0]}/"
    return f"prefix:/{segs[0]}/" if len(segs) > 1 else "top-level"


def expression(pat: str) -> str:
    """The Cloudflare rule expression a pattern stands for ("" for slug-level patterns: never a wildcard)."""
    if pat.startswith("query:"):
        return f'any(http.request.uri.args.names[*] == "{pat.split(":", 1)[1]}")'
    if pat.startswith("path:"):
        return f'starts_with(http.request.uri.path, "{pat.split(":", 1)[1]}")'
    return ""


def matches(pat: str, url: str) -> bool:
    """Whether the pattern's expression would match `url` (the same test Cloudflare would make)."""
    sp = _split(url)
    if pat.startswith("query:"):
        name = pat.split(":", 1)[1]
        return any(k.strip() == name for k, _ in parse_qsl(sp.query, keep_blank_values=True))
    if pat.startswith("path:"):
        return (sp.path or "/").startswith(pat.split(":", 1)[1])
    return False


def _code(row: dict) -> str:
    return str(row.get("http_code") or row.get("status") or row.get("code") or "").strip()


def summarize(domain: str) -> dict:
    """{"total_issues", "evidence", "skipped": {static, redirect, ok, server_error, other}, "candidates" (URLs in
    candidate patterns), "patterns": [{pattern, count, sitemap_overlap, candidate, expression, samples, why}],
    "report_only"}."""
    out = {"total_issues": 0, "evidence": 0, "candidates": 0, "patterns": [], "report_only": REPORT_ONLY,
           "skipped": {"static": 0, "redirect": 0, "ok": 0, "server_error": 0, "other": 0}}
    path = store.data("search", domain, "bing_crawl_issues.csv")
    if not path.exists():
        return out
    crawl = store.read_json(store.data("crawl", f"{domain}.json"), {}) or {}
    sitemap = [u for u in (crawl.get("sitemap_urls") or []) if isinstance(u, str)] if isinstance(crawl, dict) else []
    counts: Counter = Counter()
    samples: dict[str, list[str]] = {}
    live: list[str] = []          # URLs the same report saw answer 2xx: a rule matching them would 410 a live page
    try:
        with path.open(encoding="utf-8", errors="replace", newline="") as f:
            for row in csv.DictReader(f):
                url = (row.get("url") or row.get("Url") or "").strip()
                if not url:
                    continue
                out["total_issues"] += 1
                code = _code(row)
                if code not in EVIDENCE_CODES:
                    key = ("redirect" if code.startswith("3") else "ok" if code.startswith("2")
                           else "server_error" if code.startswith("5") else "other")
                    out["skipped"][key] += 1
                    if key == "ok":
                        live.append(url)
                    continue
                pat = pattern_of(url)
                if pat is None:
                    out["skipped"]["static"] += 1
                    continue
                out["evidence"] += 1
                counts[pat] += 1
                if len(samples.setdefault(pat, [])) < 3:
                    samples[pat].append(url)
    except OSError:
        return out
    for pat, n in counts.most_common(25):
        expr = expression(pat)
        overlap = sum(1 for u in sitemap if matches(pat, u)) if expr else 0
        alive = sum(1 for u in live if matches(pat, u)) if expr else 0
        why = ("slug-level pattern: never a wildcard rule" if not expr
               else f"{pat[5:]} serves the live feed, pagination or author archives: never a rule" if pat in NEVER_CANDIDATE
               else f"{overlap} sitemap URL(s) match the expression" if overlap
               else f"{alive} URL(s) known to answer 200 match the expression" if alive
               else f"under {MIN_EVIDENCE} URLs of 404/410 evidence" if n < MIN_EVIDENCE
               else "404/410 evidence only, 0 sitemap URLs match")
        cand = bool(expr) and pat not in NEVER_CANDIDATE and overlap == 0 and alive == 0 and n >= MIN_EVIDENCE
        out["candidates"] += n if cand else 0
        out["patterns"].append({"pattern": pat, "count": n, "sitemap_overlap": overlap, "candidate": cand,
                                "expression": expr, "samples": samples.get(pat, []), "why": why})
    return out
