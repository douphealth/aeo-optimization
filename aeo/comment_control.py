"""Owner decisions from a GitHub issue comment or a new issue's body (works from the GitHub mobile app, no extra setup).

The workflow .github/workflows/aeo-comment-control.yml runs this only for comments and new issues by the repository
OWNER (the CLI checks the author_association again with `authorized`), with the text passed through an environment
variable (never interpolated into a shell). The dashboard opens such an issue, prefilled with the command, when its
control API is not available; an issue body is read exactly like a comment. Each command line becomes a
decision through aeo.control.record, exactly like `python -m aeo decide`:

    /approve r-plantastichaven-3426-20261201   approve a content refresh; the lines below it form the approval note:
    fact-checked                      required (Google: fact-check all AI-generated text before publishing)
    e1: my own words for evidence e1  owner evidence (contract C3); it may go on over the next lines, and a blank
                                      line starts a new paragraph, until the next eN:, waive:, fact-checked or
                                      command line (a line like `/r/houseplants said so` is text, not a command)
    waive: reason                     instead of evidence
    /reject r-plantastichaven-3426-20261201
    /done 45   /dismiss 45            owner actions by id
    /pause plantastichaven.com   /resume plantastichaven.com
    /enable plantastichaven.com:internal_links   /disable …
    /approve-panel plantastichaven.com:1,3   /approve-weekly plantastichaven.com

On an "AEO drafts <date>" issue (aeo/drafts_issue.py), the numbered list of drafts the engine posted there:
    /approve-all                      approve every open draft of that list: the owner's fact check for the batch
                                      (recorded as "owner batch approval #<issue>"); evidence asks are waived
    /approve 1,3   /reject 2          approve or reject drafts by their number in that list
The issue's number comes from the workflow (ISSUE_NUMBER, GitHub's own event data), never from the comment text, and
each number approves exactly the content it was listed with (content_hash): a draft changed since is refused.

Nothing is cut and nothing is dropped quietly. An approval is checked before it is recorded: an unknown or settled
refresh, a missing fact check or evidence, an evidence id the refresh does not ask for, a line inside the approval
that is not understood (an unknown command such as `/aprove r-…` included: it never ends the approval early), or a
note over the 4000-character limit is refused with the reason, and the owner comments
again. A recorded approval's reply shows, word for word, what will go on the page under which heading. Lines
outside an approval that are not understood are listed in the reply. Returns the reply text for the issue.
"""
from __future__ import annotations

import json
import re

from . import control
from .modules import refresh

SIMPLE = {"reject": ("refresh", "reject"), "done": ("action", "done"), "dismiss": ("action", "dismiss"),
          "pause": ("site", "pause"), "resume": ("site", "resume"), "enable": ("fix", "enable"),
          "disable": ("fix", "disable"), "approve-panel": ("panel", "approve"), "approve-weekly": ("weekly", "approve")}
COMMAND = re.compile(r"^/([a-z-]+)\s+(\S+)\s*$")
BATCH_ALL = re.compile(r"^/approve-all\s*$")
BATCH_PICK = re.compile(r"^/(approve|reject)\s+(\d{1,4}(?:\s*,\s*\d{1,4})*)\s*$")   # numbers of the drafts issue's list
LOOKS_LIKE_COMMAND = re.compile(r"^/[a-z-]+(\s+\S+)?\s*$", re.I)   # `/aprove r-1`, `/Pause x`, `/approve`
EVIDENCE = re.compile(r"^(e\d+)\s*:\s*(.*)$", re.I)
LINE_BREAK = re.compile(r"\r\n|\r|\n")                       # the line ends a comment box or the dashboard can make
ODD_BREAK = re.compile("[\x0b\x0c\x1c-\x1f\x85\u2028\u2029]")   # what else str.splitlines() would break at
WAIVE = re.compile(r"^waive\s*:\s*(.*)$", re.I)
HELP = ("one command per line: `/approve r-…` (then a `fact-checked` line, `e1: …` evidence lines or a `waive: reason` "
        "line), `/reject r-…`, `/done 12`, `/dismiss 12`, `/pause domain`, `/resume domain`; on an AEO drafts issue "
        "`/approve-all`, `/approve 1,3`, `/reject 2`")
# Who may decide: GitHub's author_association of the comment or issue. Only the repository owner, exactly as the
# workflow's own condition; anything else (a collaborator, a member, a missing value) records nothing.
ALLOWED = frozenset({"OWNER"})
REFUSED = "Not recorded: only the repository owner's comments and issues are read."


def authorized(association: str | None) -> bool:
    return association in ALLOWED


def _fact_checked(line: str) -> bool:
    """`fact-checked`, `Fact checked ✅`, `I fact-checked this`: never taken for more evidence text."""
    return re.sub(r"[^a-z]", "", line.lower()) in ("factchecked", "ifactcheckedthis")


def _text(paras: list[list[str]]) -> str:
    """A field's lines as the note carries them: one paragraph per blank-line-separated group, spaces collapsed."""
    return "\n\n".join(refresh.evidence_paragraphs("\n\n".join(" ".join(p) for p in paras if p)))


def read(body: str) -> tuple[list[dict], list[str]]:
    """The commands in a comment body, and the lines outside any /approve block that are not understood.

    Each command is {"kind", "target", "decision"}; an /approve also carries "fact_checked", "evidence" ({id: text}),
    "waived", "unread" (lines in the block that fit nothing) and "twice" (ids given more than once). The text of an
    `eN:` or `waive:` line runs on over the following lines until the next `eN:`, `waive:`, `fact-checked` or command
    line; a blank line in it starts a new paragraph. Only a known command ends an approval: a line in it shaped like
    an unknown command (`/aprove r-1`, `/approve`), or any `/` line outside an `eN:`/`waive:` text, goes to "unread";
    another line starting with `/` (`/r/houseplants said so`) is text like any other."""
    cmds: list[dict] = []
    stray: list[str] = []
    block, fields, field = None, {}, None

    def close() -> None:
        if block is not None:
            block["evidence"] = {k: t for k, v in fields.items() if k != "waive" and (t := _text(v))}
            block["waived"] = _text(fields.get("waive") or [])

    for raw in LINE_BREAK.split(body or ""):
        line = raw.strip()
        if ODD_BREAK.search(raw):
            # \v, \f, \x1c-\x1e, \x85, \u2028/9 split lines for str.splitlines() but not for a browser or a person:
            # such a line is text (or not understood), never a command, an evidence start or a fact check
            if not line:
                pass
            elif block is None:
                stray.append(line)
            elif field is None:
                block["unread"].append(line)
            else:
                field[-1].append(line)
            continue
        mb = BATCH_PICK.match(line)
        if BATCH_ALL.match(line) or mb:    # a drafts issue's list: by number, or all of it
            close()
            block, fields, field = None, {}, None
            cmds.append({"kind": "batch", "decision": mb.group(1) if mb else "approve",
                         "target": ",".join(n.strip() for n in mb.group(2).split(",")) if mb else "all"})
            continue
        m = COMMAND.match(line)
        if m and (m.group(1).lower() == "approve" or m.group(1).lower() in SIMPLE):
            close()
            cmd, target = m.group(1).lower(), m.group(2)
            if cmd == "approve":
                block, fields, field = {"kind": "refresh", "target": target, "decision": "approve", "fact_checked": False,
                                        "evidence": {}, "waived": "", "unread": [], "twice": []}, {}, None
                cmds.append(block)
            else:
                block, fields, field = None, {}, None
                cmds.append({"kind": SIMPLE[cmd][0], "target": target, "decision": SIMPLE[cmd][1]})
            continue
        if line.startswith("/") and block is not None and (LOOKS_LIKE_COMMAND.match(line) or field is None):
            # inside an approval, a command this does not know (a typo, or one without its target) never ends it
            # and is never taken for evidence: the approval is refused with the line, so nothing after it is lost
            block["unread"].append(line)
            continue
        if line.startswith("/") and block is None:   # outside an approval: listed as not understood
            stray.append(line)
            continue
        if block is None:
            if line:
                stray.append(line)
            continue
        if _fact_checked(line):
            block["fact_checked"], field = True, None
            continue
        e, w = EVIDENCE.match(line), WAIVE.match(line)
        if e or w:
            key = e.group(1).lower() if e else "waive"
            if key in fields:
                block["twice"].append(key)
            field = fields[key] = [[]]
            first = (e.group(2) if e else w.group(1)).strip()
            if first:
                field[-1].append(first)
            continue
        if field is None:
            if line:
                block["unread"].append(line)
        elif not line:
            if field[-1]:
                field.append([])
        else:
            field[-1].append(line)
    close()
    return cmds, stray


def note_of(cmd: dict) -> str:
    """An approval's note as JSON (C3), whole: non-ASCII text stays as it is, so the length is the text's own."""
    return json.dumps({k: v for k, v in {"fact_checked": cmd["fact_checked"], "evidence": cmd["evidence"],
                                         "waived": cmd["waived"]}.items() if v not in ("", {})}, ensure_ascii=False)


def parse(body: str) -> list[tuple[str, str, str, str]]:
    """[(kind, target, decision, note)] from a comment body."""
    return [(c["kind"], c["target"], c["decision"], note_of(c) if c["decision"] == "approve" and c["kind"] == "refresh" else "")
            for c in read(body)[0] if c["kind"] != "batch"]


def _block(text: str) -> list[str]:
    """`text` as a fenced block: shown exactly, with no Markdown, links or @-mentions made of it."""
    fence = "`" * max(3, max((len(r) for r in re.findall(r"`+", text)), default=0) + 1)
    return [fence + "text", text, fence]


def _approval(cmd: dict, note: str) -> tuple[str, list[str]]:
    """Why this approval must not be recorded ('' when it may), and the reply lines that show what it will insert
    (or, when refused, the lines that were not understood)."""
    if cmd["unread"]:
        return f"these lines in it are not understood. Use {HELP}", _block("\n".join(cmd["unread"]))
    if cmd["twice"]:
        return (f"{', '.join(sorted(set(cmd['twice'])))} given twice: write each once", [])
    if len(note) > control.NOTE_MAX:
        sizes = ", ".join(f"{k} {len(v):,}" for k, v in cmd["evidence"].items())
        return (f"the note is {len(note):,} characters and the limit is {control.NOTE_MAX:,} (evidence: {sizes}). Nothing "
                "was cut: shorten it and comment again", [])
    if len(cmd["waived"]) > refresh.WAIVE_MAX:
        return (f"the waived reason is {len(cmd['waived']):,} characters and the limit is {refresh.WAIVE_MAX}. Nothing was "
                "cut: shorten it and comment again", [])
    rec, problem = refresh.approve_check(cmd["target"], note)
    if problem:
        return (problem + " (in a comment: a `fact-checked` line, `e1: your words` lines, or a `waive: reason` line)"
                if rec is not None and rec.get("status") in ("drafted", "stale", "failed") else problem, [])
    asks = [e for e in rec.get("evidence_needed") or [] if isinstance(e, dict) and e.get("id")]
    extra = sorted(set(cmd["evidence"]) - {e["id"] for e in asks})
    if extra:
        asked = ", ".join(e["id"] for e in asks) or "no evidence"
        return (f"{', '.join(extra)} not asked by {cmd['target']} (it asks {asked}): nothing was recorded, so those words "
                "would not be lost", [])
    show = []
    for e in asks:
        text = cmd["evidence"].get(e["id"])
        if text:
            n = len(refresh.evidence_paragraphs(text))
            show += [f'{e["id"]} will go in word for word under "{e.get("anchor", "")}" ({n} paragraph{"s" * (n != 1)}):'] + _block(text)
        else:
            show.append(f"{e['id']}: none given (waived)")
    return "", show


def batch_note(issue: int, item: dict) -> str:
    """The approval note one batch comment records for one listed draft (C3): the owner's fact check, the batch as
    its evidence, the evidence asks waived, and the content the number stood for."""
    return json.dumps({"fact_checked": True, "waived": f"owner batch approval #{issue}: no first-hand evidence given",
                       "batch": issue, "content_hash": item.get("hash", "")}, ensure_ascii=False)


def _picks(c: dict, items: dict) -> list[int]:
    """The list numbers a batch command names (`all`: every open draft)."""
    if c["target"] == "all":
        return [n for n, it in sorted(items.items()) if it.get("state") == "open"]
    picks: list[int] = []
    for n in (int(x) for x in c["target"].split(",")):
        if n not in picks:
            picks.append(n)
    return picks


def _rid(target: str) -> str:
    """A refresh id without its `<domain>:` prefix."""
    return str(target or "").rsplit(":", 1)[-1].strip()


def batch_conflicts(cmds: list[dict], issue) -> tuple[set[int], set[str]]:
    """The drafts one comment both approves and rejects, as (list numbers, refresh ids): `/reject 2` with
    `/approve-all`, `/reject r-…` with `/approve 1,3` (a refresh id is mapped to its numbers through the batch's
    items), or `/approve r-…` with `/reject r-…`. None of them is recorded."""
    from . import drafts_issue
    batch = drafts_issue.batch_for(issue) if issue else None
    items = {it["n"]: it for it in (batch or {}).get("items") or [] if isinstance(it, dict) and isinstance(it.get("n"), int)}
    numbers_of: dict[str, set[int]] = {}
    for n, it in items.items():
        numbers_of.setdefault(str(it.get("id") or ""), set()).add(n)
    named: dict[str, set[int]] = {"approve": set(), "reject": set()}
    ids: dict[str, set[str]] = {"approve": set(), "reject": set()}
    for c in cmds:
        if c["kind"] == "batch" and batch is not None:
            picks = _picks(c, items)
            named.setdefault(c["decision"], set()).update(picks)
            ids.setdefault(c["decision"], set()).update(str(items[n].get("id") or "") for n in picks if n in items)
        elif c["kind"] == "refresh" and c["decision"] in ("approve", "reject"):
            rid = _rid(c["target"])
            ids[c["decision"]].add(rid)
            named[c["decision"]].update(numbers_of.get(rid, set()))
    both_ids = (ids["approve"] & ids["reject"]) - {""}
    both = (named["approve"] & named["reject"]) | {n for i in both_ids for n in numbers_of.get(i, set())}
    return both, both_ids | {str(items[n].get("id") or "") for n in both if n in items} - {""}


def _batch(c: dict, by: str, cfg, issue, conflicts: set[int] = frozenset()) -> list[str]:
    """Record one decision per listed draft a batch command names. Every one is checked first, exactly as a single
    approval is (refresh.approve_check), and one refused never stops the others. A number the same comment both
    approves and rejects (`conflicts`) is refused."""
    from . import drafts_issue
    from .modules import refresh as R
    cmd = "/approve-all" if c["target"] == "all" else f"/{c['decision']} {c['target']}"
    batch = drafts_issue.batch_for(issue) if issue else None
    if batch is None:
        return [f"- not recorded: {cmd}: this issue has no draft list. Use it on an \"AEO drafts <date>\" issue (a list "
                "posted in the last few minutes may not be saved yet: comment again shortly)."]
    items = {it["n"]: it for it in batch.get("items") or [] if isinstance(it, dict) and isinstance(it.get("n"), int)}
    picks = _picks(c, items)
    if c["target"] == "all" and not picks:
        return [f"- not recorded: {cmd}: no draft on this list is open any more"]
    out = []
    for n in picks:
        it = items.get(n)
        if it is None:
            out.append(f"- not recorded: {n}: no draft {n} on this list")
            continue
        if n in conflicts:
            out.append(f"- not recorded: {c['decision']} {n}: this comment both approves and rejects {n}; comment "
                       "again with one decision for it")
            continue
        if it.get("state") != "open":
            out.append(f"- not recorded: {n}: {it.get('state')}")
            continue
        target = f"{it['site']}:{it['id']}"
        try:
            if c["decision"] == "approve":
                note = batch_note(batch["issue"], it)
                _, problem = R.approve_check(target, note)
                if problem:
                    out.append(f"- not recorded: {n} (`{it['id']}`): {problem}")
                    continue
                d = control.record("refresh", target, "approve", by=by, note=note, cfg=cfg)
            else:
                hit = R.find(target)
                settled = R._not_open(hit[0], it["id"], hit[2]) if hit else R._missing(it["id"])
                if not settled and R.content_hash(hit[2]) != it.get("hash"):
                    settled = "the draft changed after it was listed: decide on it from the newer list"
                if settled:
                    out.append(f"- not recorded: {n} (`{it['id']}`): {settled}")
                    continue
                d = control.record("refresh", target, "reject", by=by, cfg=cfg)
            out.append(f"- recorded `{d['id']}`: {c['decision']} {n} (`{it['id']}`)")
        except ValueError as exc:
            out.append(f"- not recorded: {n} (`{it['id']}`): {exc}")
    return out


def run(body: str, by: str, cfg, issue=None) -> str:
    cmds, stray = read(body)
    lines = [] if cmds else [f"No command found. Use {HELP}."]
    conflicts, conflict_ids = batch_conflicts(cmds, issue)
    for c in cmds:
        kind, target, decision = c["kind"], c["target"], c["decision"]
        if kind == "batch":
            lines += _batch(c, by, cfg, issue, conflicts)
            continue
        if kind == "refresh" and _rid(target) in conflict_ids:
            lines.append(f"- not recorded: {kind} {target} {decision}: this comment both approves and rejects it; "
                         "comment again with one decision for it")
            continue
        note, show = "", []
        if kind == "refresh" and decision == "approve":
            note = note_of(c)
            problem, show = _approval(c, note)
            if problem:
                lines += [f"- not recorded: {kind} {target} {decision}: {problem}"] + show
                continue
        try:
            d = control.record(kind, target, decision, by=by, note=note, cfg=cfg)
            lines.append(f"- recorded `{d['id']}`: {kind} {target} {decision}")
            lines += show
        except control.SettingsUnreadable:   # the decision file is written: it waits, pending, for the repair
            lines.append(f"- {control.RECORDED_WAITING}: {kind} {target} {decision}")
            lines += show
        except ValueError as exc:
            lines.append(f"- not recorded: {kind} {target} {decision}: {exc}")
    if stray:
        lines += ["Not understood, so ignored:"] + _block("\n".join(stray))
    return "\n".join(lines)
