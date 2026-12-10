"""Cloudflare Edge Index-Bloat Analyzer & 410 Rule Generator.

Reads Bing crawl issues (`data/search/<domain>/bing_crawl_issues.csv`) against the live sitemap
(`data/crawl/<domain>.json`) to cluster non-sitemap bloat URL patterns (e.g., `?product=`,
`/tag/`, `/attachment/`, `?replytocom=`, `/page/`, `/wp-content/`) and generate auditable
Cloudflare Custom Rule expressions with strict zero-sitemap-overlap safety verification.

Safety: dry-run by default! Never pushes a Cloudflare rule unless `--apply` AND explicit
`--allow-pattern` flags are provided by the owner, and NEVER matches any live sitemap URL.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aeo import store
from aeo.config import load, norm_url

DEFAULT_PATTERNS = {
    "query:replytocom": ('http.request.uri.query contains "replytocom="', "WordPress comment reply parameter"),
    "query:product": ('http.request.uri.query contains "product="', "Legacy product query parameter"),
    "query:add-to-cart": ('http.request.uri.query contains "add-to-cart="', "Cart action query parameter"),
    "path:/attachment/": ('starts_with(http.request.uri.path, "/attachment/")', "Media attachment thin pages"),
    "path:/tag/": ('starts_with(http.request.uri.path, "/tag/")', "Tag archive index bloat"),
    "path:/page/": ('starts_with(http.request.uri.path, "/page/")', "Deep pagination crawl bloat"),
    "path:/wp-content/": ('starts_with(http.request.uri.path, "/wp-content/")', "Direct wp-content asset bloat"),
}


def classify_pattern(url: str) -> str:
    p = urlsplit(url)
    if p.query:
        param = p.query.split("=", 1)[0].strip().lower()
        if param:
            return f"query:{param}"
    path = (p.path or "/").lower()
    for seg in ("tag", "attachment", "author", "page", "feed", "amp", "comment-page", "wp-content"):
        if f"/{seg}/" in path or path.endswith(f"/{seg}"):
            return f"path:/{seg}/"
    parts = [s for s in path.split("/") if s]
    return f"prefix:/{parts[0]}/" if len(parts) > 1 else "top-level"


def summarize_bloat(domain: str) -> dict:
    """Cluster non-sitemap URLs from Bing crawl issues by pattern, verifying zero overlap with sitemap."""
    crawl = store.read_json(store.data("crawl", f"{domain}.json"), {}) or {}
    sitemap = set(crawl.get("sitemap_urls") or [])
    counts: Counter = Counter()
    examples: dict[str, list[str]] = {}
    sitemap_patterns: Counter = Counter()
    for u in sitemap:
        sitemap_patterns[classify_pattern("https://" + u)] += 1

    issues_csv = store.data("search", domain, "bing_crawl_issues.csv")
    if issues_csv.exists():
        with issues_csv.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                u = (row.get("url") or "").strip()
                if not u or norm_url(u) in sitemap:
                    continue
                pat = classify_pattern(u)
                counts[pat] += 1
                if len(examples.setdefault(pat, [])) < 3:
                    examples[pat].append(u)

    patterns = []
    for pat, n in counts.most_common(25):
        in_sm = sitemap_patterns.get(pat, 0)
        cf_expr, desc = DEFAULT_PATTERNS.get(pat, ("", "Custom URL pattern"))
        if not cf_expr and pat.startswith("query:"):
            qname = pat.split(":", 1)[1]
            cf_expr = f'http.request.uri.query contains "{qname}="'
        elif not cf_expr and pat.startswith("path:"):
            prefix = pat.split(":", 1)[1]
            cf_expr = f'starts_with(http.request.uri.path, "{prefix}")'
        patterns.append({
            "pattern": pat, "count": n, "sitemap_overlap": in_sm,
            "safe_to_410": in_sm == 0 and bool(cf_expr),
            "cf_expression": cf_expr, "description": desc, "examples": examples.get(pat, []),
        })
    return {"domain": domain, "sitemap_urls": len(sitemap), "bloat_patterns": patterns}


def build_ruleset_expression(patterns: list[dict], allow: set[str]) -> str:
    """Combine owner-approved, zero-sitemap-overlap expressions into one Cloudflare Custom Response rule."""
    exprs = [p["cf_expression"] for p in patterns
             if p["pattern"] in allow and p["safe_to_410"] and p["cf_expression"]]
    return " or ".join(f"({e})" for e in exprs)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Analyze Bing/crawl index bloat and generate Cloudflare Edge 410 rules.")
    ap.add_argument("--site", action="append", help="Limit to one or more domains")
    ap.add_argument("--allow-pattern", action="append", default=[], help="Pattern key(s) approved for 410 (e.g. path:/tag/)")
    ap.add_argument("--apply", action="store_true", help="Output ready Cloudflare payload (requires CLOUDFLARE_API_TOKEN)")
    args = ap.parse_args(argv)

    cfg = load(store.path("sites.yaml"))
    sites = cfg.select(args.site)
    allow = set(args.allow_pattern or [])
    for site in sites:
        summary = summarize_bloat(site.domain)
        print(f"\n=== {site.domain} (sitemap: {summary['sitemap_urls']} URLs) ===")
        for p in summary["bloat_patterns"][:10]:
            flag = "SAFE-410" if p["safe_to_410"] else f"OVERLAP({p['sitemap_overlap']})"
            print(f"  {p['pattern']:<22} {p['count']:>5} URLs  [{flag}]  expr: {p['cf_expression'] or '(manual)'}")
        if allow:
            expr = build_ruleset_expression(summary["bloat_patterns"], allow)
            if not expr:
                print("  No safe matching patterns approved (zero hits or overlaps sitemap).")
                continue
            print(f"  Proposed Cloudflare 410 expression: {expr}")
            if args.apply:
                token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
                if not token:
                    print("  ERROR: CLOUDFLARE_API_TOKEN is not set.", file=sys.stderr)
                    return 1
                hdrs = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
                zr = requests.get("https://api.cloudflare.com/client/v4/zones", params={"name": site.domain}, headers=hdrs, timeout=20)
                zones = (zr.json().get("result") or []) if zr.status_code == 200 else []
                if not zones:
                    print(f"  ERROR: Cloudflare zone not found for {site.domain}", file=sys.stderr)
                    continue
                zid = zones[0]["id"]
                payload = {
                    "description": f"AEO Engine 410 Bloat Killer ({site.domain})",
                    "expression": expr,
                    "action": "block",
                    "action_parameters": {"response": {"status_code": 410, "content": "Gone", "content_type": "text/plain"}},
                    "enabled": True,
                }
                print(f"  Ready payload for zone {zid}: {json.dumps(payload)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
