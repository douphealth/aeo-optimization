"""Index-bloat report from Bing's crawl issues (report only; the analysis is aeo/bloat.py, contract C26.F).

Prints, per site, the 404/410 URL patterns Bing keeps crawling outside the sitemap, the Cloudflare expression each
pattern stands for, and why it is or is not a candidate. Static files and WordPress internals (/wp-content/,
/wp-includes/, /wp-json/) are never a pattern; 301/200/5xx rows are never bloat evidence. Nothing is applied: this
script has no write path and needs no token. A rule is the owner's to add by hand after reviewing the URLs.

    python infra/cloudflare_bloat.py [--site D]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aeo import bloat, store  # noqa: E402
from aeo.config import load  # noqa: E402


def summarize_bloat(domain: str) -> dict:
    return bloat.summarize(domain)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Report index-bloat URL patterns from Bing crawl issues (report only).")
    ap.add_argument("--site", action="append", help="Limit to one or more domains")
    args = ap.parse_args(argv)
    cfg = load(store.path("sites.yaml"))
    for site in cfg.select(args.site):
        s = bloat.summarize(site.domain)
        sk = ", ".join(f"{k} {v}" for k, v in s["skipped"].items() if v)
        print(f"\n=== {site.domain}: {s['evidence']} 404/410 URLs of {s['total_issues']} crawl issues"
              + (f" (left out: {sk})" if sk else "") + " ===")
        for p in s["patterns"][:12]:
            flag = "candidate" if p["candidate"] else "no"
            print(f"  {p['pattern']:<24} {p['count']:>5}  [{flag}: {p['why']}]  {p['expression'] or ''}")
        print(f"  {bloat.REPORT_ONLY}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
