#!/usr/bin/env python3
"""Triage a URL inventory CSV for manual indexation review.

This script creates provisional classifications only. It must not be used as an
automatic redirect, deletion, canonical, or noindex decision engine.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Any

TRUE_VALUES = {"1", "true", "yes", "y", "indexable", "indexed", "blocked"}
FALSE_VALUES = {"0", "false", "no", "n", "not indexable", "not_indexable", "not indexed", "not_indexed", ""}


def first(row: dict[str, str], *keys: str) -> str:
    lowered = {str(k).strip().lower(): (v or "") for k, v in row.items()}
    for key in keys:
        if key.lower() in lowered:
            return lowered[key.lower()].strip()
    return ""


def to_bool(value: str, default: bool = False) -> bool:
    normalized = value.strip().lower()
    if normalized in TRUE_VALUES:
        return True
    if normalized in FALSE_VALUES:
        return False
    return default


def to_float(value: str) -> float:
    try:
        return float(value.replace(",", "").strip()) if value.strip() else 0.0
    except ValueError:
        return 0.0


def status_code(row: dict[str, str]) -> int:
    raw = first(row, "http_status", "status", "status_code", "response_code")
    try:
        return int(float(raw))
    except ValueError:
        return 0


def classify(row: dict[str, str]) -> tuple[str, str, str, str]:
    status = status_code(row)
    url = first(row, "url", "address")
    indexable = to_bool(first(row, "indexable", "is_indexable"), default=True)
    indexed = to_bool(first(row, "indexed", "is_indexed", "gsc_indexed"), default=False)
    robots_blocked = to_bool(first(row, "robots_blocked", "blocked_by_robots"), default=False)
    soft_404 = to_bool(first(row, "soft_404", "is_soft_404"), default=False)
    noindex = to_bool(first(row, "noindex", "meta_noindex"), default=False)
    canonical = first(row, "canonical_target", "canonical", "canonical_url")
    impressions = to_float(first(row, "impressions", "gsc_impressions"))
    clicks = to_float(first(row, "clicks", "gsc_clicks"))
    backlinks = to_float(first(row, "backlinks", "referring_domains", "ref_domains"))
    historical = impressions > 0 or clicks > 0 or backlinks > 0

    if not url:
        return "invalid-row", "high", "repair-input", "Missing URL value."
    if status >= 500:
        return "server-error", "critical", "fix-server-response", f"HTTP {status} prevents reliable access."
    if robots_blocked:
        return "robots-blocked", "high", "review-blocking-intent", "Robots blocking must be confirmed as intentional."
    if 300 <= status < 400:
        return "redirect", "medium", "validate-one-hop-and-destination", f"HTTP {status}; check chain, target equivalence, and internal links."
    if status in {404, 410}:
        if historical:
            return "historical-missing", "critical", "restore-or-equivalent-review", "Missing URL has historical search/link signals; do not auto-redirect."
        return "missing-no-known-value", "medium", "review-retire-or-equivalent", "No supplied historical signals; confirm before retirement."
    if soft_404:
        return "soft-404", "high", "improve-restore-or-retire", "Page is flagged or supplied as a soft 404."
    if noindex or not indexable:
        if historical:
            return "suppressed-historical", "critical", "review-indexability-conflict", "Nonindexable URL has historical signals."
        return "nonindexable", "medium", "confirm-intentional", "Confirm that exclusion is intentional and sitemap/internal links agree."
    if canonical and canonical.rstrip("/") != url.rstrip("/"):
        if historical:
            return "canonicalized-historical", "high", "review-canonical-choice", "Historical URL points to another canonical."
        return "canonicalized", "medium", "confirm-canonical-choice", "Check equivalence and internal/sitemap consistency."
    if status == 200 and indexable and indexed:
        return "healthy-indexed", "low", "retain-and-monitor", "200, indexable, and reported indexed."
    if status == 200 and indexable and not indexed:
        risk = "high" if historical else "medium"
        reason = "Indexable 200 is not reported indexed"
        if historical:
            reason += " despite historical signals."
        else:
            reason += "; evaluate uniqueness, quality, links, and demand."
        return "indexable-not-indexed", risk, "diagnose-before-requesting-indexing", reason
    return "unclassified", "medium", "manual-review", f"Insufficient or unusual signals (HTTP {status or 'unknown'})."


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Input CSV URL inventory")
    parser.add_argument("--output", type=Path, required=True, help="Output CSV path")
    args = parser.parse_args()

    try:
        with args.input.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise ValueError("CSV has no header row.")
            rows = list(reader)
    except (OSError, csv.Error, ValueError) as exc:
        print(f"ERROR: Could not read input CSV: {exc}", file=sys.stderr)
        return 2

    output_fields = list(reader.fieldnames) + [
        "triage_classification",
        "triage_risk",
        "recommended_review",
        "triage_reason",
    ]

    try:
        with args.output.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=output_fields)
            writer.writeheader()
            for row in rows:
                classification, risk, review, reason = classify(row)
                enriched: dict[str, Any] = dict(row)
                enriched.update(
                    {
                        "triage_classification": classification,
                        "triage_risk": risk,
                        "recommended_review": review,
                        "triage_reason": reason,
                    }
                )
                writer.writerow(enriched)
    except OSError as exc:
        print(f"ERROR: Could not write output CSV: {exc}", file=sys.stderr)
        return 2

    print(f"Wrote {len(rows)} triaged URLs to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
