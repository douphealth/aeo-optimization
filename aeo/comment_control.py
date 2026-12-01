"""Owner decisions from a GitHub issue comment (works from the GitHub mobile app, no extra setup).

The workflow .github/workflows/aeo-comment-control.yml runs this only for comments by the repository OWNER, with the
comment body passed through an environment variable (never interpolated into a shell). Each command line becomes a
decision through aeo.control.record, exactly like `python -m aeo decide`:

    /approve r-3426-20261130          approve a content refresh; the lines below it form the approval note:
    fact-checked                      required (Google: fact-check all AI-generated text before publishing)
    e1: my own words for evidence e1  owner evidence, one line per id (contract C3)
    waive: reason                     instead of evidence
    /reject r-3426-20261130
    /done 45   /dismiss 45            owner actions by id
    /pause plantastichaven.com   /resume plantastichaven.com
    /enable plantastichaven.com:internal_links   /disable …
    /approve-panel plantastichaven.com:1,3   /approve-weekly plantastichaven.com

Anything else is ignored. Returns the reply text for the issue.
"""
from __future__ import annotations

import json
import re

from . import control

SIMPLE = {"reject": ("refresh", "reject"), "done": ("action", "done"), "dismiss": ("action", "dismiss"),
          "pause": ("site", "pause"), "resume": ("site", "resume"), "enable": ("fix", "enable"),
          "disable": ("fix", "disable"), "approve-panel": ("panel", "approve"), "approve-weekly": ("weekly", "approve")}
COMMAND = re.compile(r"^/([a-z-]+)\s+(\S+)\s*$")
EVIDENCE = re.compile(r"^(e\d+)\s*:\s*(.+)$", re.I)


def parse(body: str) -> list[tuple[str, str, str, str]]:
    """[(kind, target, decision, note)] from a comment body."""
    out, current = [], None
    for raw in (body or "").splitlines():
        line = raw.strip()
        m = COMMAND.match(line)
        if m:
            cmd, target = m.group(1).lower(), m.group(2)
            if cmd == "approve":
                current = {"target": target, "fact_checked": False, "evidence": {}, "waived": ""}
                out.append(("refresh", target, "approve", current))
            elif cmd in SIMPLE:
                current = None
                out.append((*SIMPLE[cmd][:1], target, SIMPLE[cmd][1], ""))
            continue
        if current is None or not line:
            continue
        if line.lower().replace(" ", "").replace("_", "-") in ("fact-checked", "factchecked", "ifact-checkedthis"):
            current["fact_checked"] = True
        elif line.lower().startswith("waive:"):
            current["waived"] = line.split(":", 1)[1].strip()[:500]
        elif (e := EVIDENCE.match(line)):
            current["evidence"][e.group(1).lower()] = e.group(2).strip()[:1500]
    result = []
    for kind, target, decision, note in out:
        if isinstance(note, dict):
            note = json.dumps({k: v for k, v in {"fact_checked": note["fact_checked"], "evidence": note["evidence"],
                                                 "waived": note["waived"]}.items() if v not in ("", {})})[:4000]
        result.append((kind, target, decision, note))
    return result


def run(body: str, by: str, cfg) -> str:
    rows = parse(body)
    if not rows:
        return ("No command found. Use one per line, e.g. `/approve r-…` (then `fact-checked` and `e1: …` lines), "
                "`/reject r-…`, `/done 12`, `/dismiss 12`, `/pause domain`, `/resume domain`.")
    lines = []
    for kind, target, decision, note in rows:
        try:
            d = control.record(kind, target, decision, by=by, note=note, cfg=cfg)
            lines.append(f"- recorded `{d['id']}`: {kind} {target} {decision}")
        except ValueError as exc:
            lines.append(f"- not recorded: {kind} {target} {decision}: {exc}")
    return "\n".join(lines)
