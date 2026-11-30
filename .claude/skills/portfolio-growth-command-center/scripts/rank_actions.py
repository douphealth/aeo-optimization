#!/usr/bin/env python3
"""Rank website-growth actions with a transparent heuristic.

Input: JSON list or {"actions": [...]}.
Each action should include 1-5 ratings for impact, confidence, urgency,
strategic_value (or revenue_value), reversibility, effort, and risk.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

RATING_FIELDS = (
    "impact",
    "confidence",
    "urgency",
    "strategic_value",
    "reversibility",
    "effort",
    "risk",
)


def load_actions(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read valid JSON from {path}: {exc}") from exc

    if isinstance(payload, dict):
        payload = payload.get("actions")
    if not isinstance(payload, list):
        raise ValueError('Input must be a JSON list or an object containing an "actions" list.')
    if not payload:
        raise ValueError("The actions list is empty.")
    if not all(isinstance(item, dict) for item in payload):
        raise ValueError("Every action must be a JSON object.")
    return payload


def rating(action: dict[str, Any], field: str) -> float:
    aliases = {"strategic_value": ("strategic_value", "revenue_value", "business_value")}
    keys = aliases.get(field, (field,))
    value = None
    for key in keys:
        if key in action:
            value = action[key]
            break
    if value is None:
        raise ValueError(f"Missing rating '{field}' for action: {action.get('title', action)}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Rating '{field}' must be numeric for action: {action.get('title', action)}") from exc
    if not 1 <= number <= 5:
        raise ValueError(f"Rating '{field}' must be between 1 and 5 for action: {action.get('title', action)}")
    return number


def score_action(action: dict[str, Any]) -> dict[str, Any]:
    values = {field: rating(action, field) for field in RATING_FIELDS}
    benefit = (
        0.30 * values["impact"]
        + 0.20 * values["confidence"]
        + 0.15 * values["urgency"]
        + 0.20 * values["strategic_value"]
        + 0.15 * values["reversibility"]
    )
    cost = 0.60 * values["effort"] + 0.40 * values["risk"]
    score = min(100.0, (benefit / 5.0) * 70.0 + ((6.0 - cost) / 5.0) * 20.0 + (10.0 if bool(action.get("blocker")) else 0.0))

    if score >= 75:
        band = "execute-now"
    elif score >= 55:
        band = "next"
    elif score >= 35:
        band = "later-or-test"
    else:
        band = "defer"

    result = dict(action)
    result["priority_score"] = round(score, 1)
    result["priority_band"] = band
    result["score_basis"] = {
        "benefit": round(benefit, 2),
        "cost": round(cost, 2),
        "blocker_bonus": 10 if bool(action.get("blocker")) else 0,
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="JSON file containing growth actions")
    parser.add_argument("--output", type=Path, help="Write ranked JSON to this file")
    args = parser.parse_args()

    try:
        ranked = [score_action(action) for action in load_actions(args.input)]
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    ranked.sort(key=lambda item: (-item["priority_score"], str(item.get("title", item.get("action", "")))))
    output = {"method": "transparent heuristic; review assumptions before acting", "actions": ranked}
    text = json.dumps(output, indent=2, ensure_ascii=False) + "\n"

    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
