"""Google Search update awareness (contract: docs/engine-contracts.md, C1).

Reads the Google Search Status Dashboard (status.search.google.com/incidents.json) and the Search Central
changelog, so the rest of the engine knows when a core or spam update is pre-announced, rolling out or settling.
Google's guidance (developers.google.com/search/docs/ranking/stay-informed): wait until an update is complete,
plus at least a week of data, before judging a change.

This file is the interface stub; the implementation fills in run() and the readers below without changing
their signatures.
"""
from __future__ import annotations

from datetime import date

from .. import store

HOLD_DAYS_AFTER = 7   # Google: at least a week of post-rollout data


def _state() -> dict:
    return store.read_json(store.data("google", "updates.json"), {}) or {}


def phase_on(day: date) -> dict:
    """{"state": "quiet"|"preannounced"|"rolling_out"|"settling", "update": name|None, "eval_from": "YYYY-MM-DD"|None,
    "url": str|None}. Missing data means quiet."""
    return {"state": "quiet", "update": None, "eval_from": None, "url": None}


def evaluation_hold(day: date) -> tuple[bool, str]:
    """True (with a reason) while a core update rolls out and until its end + HOLD_DAYS_AFTER days."""
    return False, ""


def overlaps(start: date, end: date) -> list[dict]:
    """Core and spam update windows (rolling out or complete) that intersect [start, end]."""
    return []


def run(ctx, sites=None) -> dict:
    """Daily, portfolio-wide: refresh data/google/updates.json (read-only on Google)."""
    return {"skipped": "not implemented yet"}
