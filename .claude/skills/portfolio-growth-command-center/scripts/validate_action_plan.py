#!/usr/bin/env python3
"""Validate a JSON website action plan for execution readiness and safety."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

DESTRUCTIVE_TYPES = {
    "delete",
    "redirect",
    "noindex",
    "canonical-change",
    "database-edit",
    "plugin-install",
    "plugin-remove",
    "theme-change",
    "template-change",
    "permalink-change",
    "bulk-edit",
    "robots-change",
}

MEDIUM_RISK_TYPES = {
    "publish",
    "schema-change",
    "navigation-change",
    "affiliate-link-change",
    "tracking-change",
    "cache-change",
}


def load_plan(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read valid JSON: {exc}") from exc
    if isinstance(payload, dict):
        payload = payload.get("actions")
    if not isinstance(payload, list) or not all(isinstance(item, dict) for item in payload):
        raise ValueError('Plan must be a list or an object containing an "actions" list.')
    return payload


def nonempty(action: dict[str, Any], key: str) -> bool:
    value = action.get(key)
    return value is not None and str(value).strip() != ""


def normalize_type(action: dict[str, Any]) -> str:
    return str(action.get("action_type", action.get("type", ""))).strip().lower().replace("_", "-")


def validate_action(action: dict[str, Any], index: int) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    label = str(action.get("title", action.get("target", f"action #{index + 1}")))
    action_type = normalize_type(action)

    for field in ("target", "evidence", "validation"):
        if not nonempty(action, field):
            errors.append(f"{label}: missing required field '{field}'.")
    if not action_type:
        errors.append(f"{label}: missing action_type.")

    if action_type in DESTRUCTIVE_TYPES:
        if action.get("approval_required") is not True:
            errors.append(f"{label}: destructive action must set approval_required=true.")
        if str(action.get("permission_level", "")).upper() != "P4":
            errors.append(f"{label}: destructive action requires permission_level P4.")
        for field in ("backup", "rollback", "risk"):
            if not nonempty(action, field):
                errors.append(f"{label}: destructive action missing '{field}'.")

    if action_type in MEDIUM_RISK_TYPES:
        if not nonempty(action, "rollback"):
            warnings.append(f"{label}: medium-risk action should define rollback.")
        if not nonempty(action, "permission_level"):
            warnings.append(f"{label}: medium-risk action should state permission_level.")

    if action_type == "redirect":
        if not nonempty(action, "destination"):
            errors.append(f"{label}: redirect missing destination.")
        if action.get("historical_review") is not True:
            errors.append(f"{label}: redirect must confirm historical_review=true.")
        if action.get("equivalent_intent_confirmed") is not True:
            errors.append(f"{label}: redirect must confirm equivalent_intent_confirmed=true.")

    if action_type in {"noindex", "delete", "canonical-change"} and action.get("historical_review") is not True:
        errors.append(f"{label}: {action_type} must confirm historical_review=true.")

    if not nonempty(action, "success_metric"):
        warnings.append(f"{label}: missing success_metric.")
    if not nonempty(action, "observation_window"):
        warnings.append(f"{label}: missing observation_window.")

    return errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="JSON action plan")
    parser.add_argument("--json", action="store_true", help="Print machine-readable validation output")
    args = parser.parse_args()

    try:
        actions = load_plan(args.input)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    all_errors: list[str] = []
    all_warnings: list[str] = []
    for index, action in enumerate(actions):
        errors, warnings = validate_action(action, index)
        all_errors.extend(errors)
        all_warnings.extend(warnings)

    result = {
        "actions_checked": len(actions),
        "errors": all_errors,
        "warnings": all_warnings,
        "status": "blocked" if all_errors else ("ready-with-warnings" if all_warnings else "ready"),
    }

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"Status: {result['status']}")
        print(f"Actions checked: {len(actions)}")
        if all_errors:
            print("Errors:")
            for item in all_errors:
                print(f"- {item}")
        if all_warnings:
            print("Warnings:")
            for item in all_warnings:
                print(f"- {item}")
        if not all_errors and not all_warnings:
            print("No validation issues found.")

    return 1 if all_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
