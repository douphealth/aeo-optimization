"""new-business-pitch-builder: the skill's own script (aeo/vendor/pitch_builder/build_pitch.py, unchanged).

  python -m aeo pitch --paid p.csv --seo s.csv --funnel f.csv --benchmarks b.csv \\
      --prospect "Name" --aov 85 --gross-margin 55 --as-of 2026-12-01 [--proposed-retainer 9500] [--confidence-scale 0.7]
writes reports/pitches/<prospect>-<as-of>.md (or .json with --json) and prints it.

  python -m aeo pitch-seo --site <domain> [--site-out seo_pages.csv]
writes the pitch builder's seo_pages.csv from a site's Search Console data: one row per page, its top query,
position and monthly clicks. Search Console has no search volume, so `monthly_search_volume` is the page's
impressions for that query scaled to a month: a floor, since impressions undercount searches below page 1.
The `volume_source` column says so (the script ignores extra columns). Use a keyword tool's volume when
you have one. Never invent the paid, funnel or benchmark files: the skill's guardrail is that a pitch
without real inputs is a confident fiction.
"""
from __future__ import annotations

import argparse
import csv
import re
import subprocess
import sys
from pathlib import Path

from .. import store
from ..config import Site
from ..searchdata import folder

SCRIPT = Path(__file__).resolve().parents[1] / "vendor" / "pitch_builder" / "build_pitch.py"


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    proc = subprocess.run([sys.executable, "-I", "-X", "utf8", str(SCRIPT), *argv], capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        return proc.returncode
    ap = argparse.ArgumentParser(add_help=False, allow_abbrev=True)
    ap.add_argument("--prospect", default="")
    ap.add_argument("--as-of", dest="as_of", default="")
    ap.add_argument("--json", action="store_true")
    known, _ = ap.parse_known_args(argv)
    slug = re.sub(r"[\W_]+", "-", known.prospect.lower()).strip("-") or "prospect"   # any script, no reserved characters
    out = store.path("reports", "pitches", f"{slug}-{known.as_of}.{'json' if known.json else 'md'}")
    store.write_text(out, proc.stdout)
    sys.stdout.write(proc.stdout)
    sys.stderr.write(f"\nsaved to {out}\n")
    return 0


def seo_export(site: Site, out: Path | None = None) -> str:
    src = folder(site.domain) / "gsc_queries.csv"
    if not src.exists():
        return f"[{site.domain}] no Search Console rows (run `aeo pull`)"
    best: dict[str, dict] = {}
    with src.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            q = (r.get("query") or "").strip()
            if not q or re.match(r"^(site|inurl|intitle):", q):
                continue
            imp = float(r.get("impressions") or 0)
            if imp > float((best.get(r["page"]) or {}).get("impressions") or -1):
                best[r["page"]] = {**r, "impressions": imp}
    rows = []
    for page, r in best.items():
        pos = float(r.get("position") or 0)
        if pos < 1 or r["impressions"] < 20:
            continue
        rows.append({"url": page, "keyword": r["query"], "monthly_search_volume": round(r["impressions"] * 30 / 28),
                     "current_position": max(1, round(pos)), "monthly_clicks": round(float(r.get("clicks") or 0) * 30 / 28),
                     "volume_source": "search console impressions scaled to a month (a floor)"})
    rows.sort(key=lambda r: -r["monthly_search_volume"])
    out = out or store.path("reports", "pitches", f"{site.domain}-seo_pages.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["url", "keyword", "monthly_search_volume", "current_position", "monthly_clicks", "volume_source"])
        w.writeheader()
        w.writerows(rows[:40])
    return f"[{site.domain}] {min(len(rows), 40)} rows → {out}"
