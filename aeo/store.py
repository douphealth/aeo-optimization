"""Where the engine keeps state, and the shared records every module reads and writes.

Layout (relative to the repository, or $AEO_HOME):

  data/                      machine state, the source of truth
    actions.json             the Action tracker for every site
    alerts/<domain>.jsonl    Alert log entries (LOST NAME, LOST CITE, TAKEOVER, WIN, NEW SOURCE)
    answers/<domain>/<date>.jsonl   AI answers collected by the tracker
    panel/<domain>.yaml      the tracking registry: active questions, changes, proposals
    crawl/<domain>.json      crawler baseline; audit/<domain>.json the latest page audit
    sections/<domain>/*.md   narrative sections a module owns (entity audit, weekly results...)
    runlog.jsonl             one line per module run
  reports/<date>/<module>.md the posts each run produced ("Do next" first)
  master/<domain>.md         the AEO master doc, rendered from data/ after every run
"""
from __future__ import annotations

import functools
import json
import os
import re
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(os.environ.get("AEO_HOME", "."))
# Sites of one step may run in parallel threads (cli.run_step): every read-modify-write of a shared file (actions.json,
# append-only logs, posts, sections) holds this lock. Re-entrant, so a caller can hold it around several store calls.
LOCK = threading.RLock()


def path(*parts: str) -> Path:
    return ROOT.joinpath(*parts)


def data(*parts: str) -> Path:
    return path("data", *parts)


def read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def write_json(p: Path, obj, indent: int | None = 1) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=indent, ensure_ascii=False, sort_keys=False, default=str) + "\n", encoding="utf-8")
    tmp.replace(p)


def write_rows(p: Path, obj: dict) -> None:
    """A JSON object with one top-level key per line: small git diffs for big, slowly changing maps."""
    p.parent.mkdir(parents=True, exist_ok=True)
    body = ",\n".join(f"{json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False, default=str, separators=(',', ':'))}"
                      for k, v in obj.items())
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text("{\n" + body + "\n}\n", encoding="utf-8")
    tmp.replace(p)


def append_jsonl(p: Path, rows) -> None:
    rows = list(rows)
    if not rows:
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in rows)
    with LOCK, p.open("a", encoding="utf-8") as f:
        f.write(text)


def read_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def write_text(p: Path, text: str) -> bool:
    """Write only when the content changed. Returns True when the file changed."""
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists() and p.read_text(encoding="utf-8") == text:
        return False
    p.write_text(text, encoding="utf-8")
    return True


# ---------------- time ----------------

def now(tz: str = "UTC") -> datetime:
    override = os.environ.get("AEO_NOW")  # for tests and replays: 2026-11-30T06:00
    if override:
        return datetime.fromisoformat(override).replace(tzinfo=ZoneInfo(tz))
    return datetime.now(ZoneInfo(tz))


def today(tz: str = "UTC") -> date:
    return now(tz).date()


def fmt_day(d: date) -> str:
    return f"{d:%A, %b} {d.day}"


def fmt_short(d: date) -> str:
    return f"{d:%b} {d.day}"


def last_full_week(d: date) -> tuple[date, date]:
    """The last completed Sunday-Saturday week before `d`."""
    end = d - timedelta(days=(d.weekday() + 2) % 7 or 7)
    return end - timedelta(days=6), end


# ---------------- run log and posts ----------------

def log_run(module: str, site: str, summary: str, when: date | None = None) -> None:
    append_jsonl(data("runlog.jsonl"), [{"date": str(when or date.today()), "module": module, "site": site, "summary": summary}])


def cap(lines: list[str], limit: int) -> list[str]:
    """Hard line cap for posts: keep the first `limit` non-empty lines."""
    return [l for l in lines if l.strip()][:limit]


def write_post(day: date, module: str, site: str, lines: list[str]) -> Path:
    """Append one site's post to reports/<date>/<module>.md."""
    p = path("reports", str(day), f"{module}.md")
    p.parent.mkdir(parents=True, exist_ok=True)
    with LOCK:
        header = f"\n## {site}\n\n" if p.exists() else f"# {module} — {day}\n\n## {site}\n\n"
        with p.open("a", encoding="utf-8") as f:
            f.write(header + "\n".join(lines) + "\n")
    return p


# ---------------- Action tracker ----------------

ACTIONS = "actions.json"


def _locked(fn):
    """Run `fn` holding LOCK: a read-modify-write of a shared file never interleaves with another thread's."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with LOCK:
            return fn(*args, **kwargs)
    return wrapper


@_locked
def actions() -> list[dict]:
    """Every action row. A tracker that exists but does not parse raises: returning [] would let the next write
    replace every row with the few that write adds."""
    p = data(ACTIONS)
    try:
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    try:
        rows = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"{p} exists but does not parse ({exc}); fix or restore it before the engine writes actions") from exc
    if rows is not None and not isinstance(rows, list):
        raise ValueError(f"{p} holds a {type(rows).__name__}, not a list of actions")
    return rows or []


def _closer_module() -> str:
    """The module that asked for this save (the first frame outside this file), e.g. "aeo.modules.crawler"."""
    import sys
    f = sys._getframe(1)
    while f is not None and f.f_globals.get("__name__") in (__name__, "functools", "contextlib"):
        f = f.f_back
    return str(f.f_globals.get("__name__") or "unknown") if f is not None else "unknown"


def _last_note(r: dict) -> str:
    # v22 (C32.E): "closed <day>: why" (answerability, entity) is a closing note too; it was read as no evidence
    notes = re.findall(r"(?:done|closed \d{4}-\d{2}-\d{2}): ([^·]*)", str(r.get("evidence") or ""))
    return notes[-1].strip()[:240] if notes else ""


@_locked
def save_actions(rows: list[dict]) -> None:
    """v20 (C29.E): every row that became done in this save carries `closed_by` {"module", "how", "day", "evidence"}:
    the module that closed it (the caller, or the sweep's source module) and the evidence it gave, so every future
    closure is attributed. Rows already done before keep what they had (history is never rewritten)."""
    try:
        before = {r.get("id") for r in (json.loads(data(ACTIONS).read_text(encoding="utf-8")) or [])
                  if isinstance(r, dict) and r.get("status") == "done"}
    except (FileNotFoundError, ValueError):
        before = set()
    caller = None
    for r in rows:
        if isinstance(r, dict) and r.get("status") == "done" and not r.get("closed_by") and r.get("id") not in before:
            caller = caller or _closer_module()
            note = _last_note(r)
            r["closed_by"] = {"module": caller, "how": "closer", "day": str(r.get("done") or ""), "evidence": note}
            if not note:            # v22 (C32.E): a closer that gave no evidence is marked, never silently blank
                r["closed_by"]["evidence_missing"] = True
    write_json(data(ACTIONS), rows)


@_locked
def update_action(action_id: int, **fields) -> dict | None:
    """Set fields on one open action (a recurring finding's fresh evidence). Returns the row, or None."""
    rows = actions()
    for r in rows:
        if r.get("id") == action_id and r.get("status") != "done":
            if any(r.get(k) != v for k, v in fields.items()):
                r.update(fields)
                save_actions(rows)
            return r
    return None


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()[:160]


@_locked
def add_action(site: str, action: str, source: str, owner: str = "unassigned", link: str = "",
               evidence: str = "", impact: float = 0.0, when: date | None = None, key: str | None = None,
               urls: list[str] | None = None) -> tuple[dict, bool]:
    """Add an open action unless the same one is already open. Returns (row, created).

    `key` is a stable identity the caller chooses (C6); without one the key comes from the action text, so a
    reworded action counts as a new one. Every call stamps `last_seen` with the day, which sweep() reads to
    tell an action its source raised again from one it no longer finds. A row raised again on its last_seen day or
    later takes the new text, evidence, link and `urls` (the pages it covers) when they changed; what it said before
    goes to its `history` (newest last, HISTORY_KEEP entries) (v14, C24.J)."""
    rows = actions()
    day = str(when or date.today())
    text_key = _key(action)
    k = key or text_key
    match = next((r for r in rows if r["site"] == site and r.get("key") == k and r["status"] != "done"), None)
    changed = False
    if match is None and key and key != text_key:
        # raised before its source passed a stable key: adopt that row instead of opening a twin
        match = next((r for r in rows if r["site"] == site and r.get("key") == text_key and r["status"] != "done"), None)
        if match is not None:
            match["key"], changed = k, True
    if match is None:
        # the same source asking the same thing in the same words under another key: one row, not a twin (C17.C)
        match = next((r for r in rows if r["site"] == site and r.get("source") == source and r["status"] != "done"
                      and _key(str(r.get("action", ""))) == text_key), None)
        if match is not None and match.get("key") != k:
            match["key"], changed = k, True      # the latest key: the sweep (C6) checks the keys reported this run
    if match is not None:
        if str(match.get("last_seen") or "") <= day:     # a replayed older day never rewrites a newer row
            changed = refresh_row(match, day, action=action, evidence=evidence, link=link, urls=urls) or changed
        if str(match.get("last_seen") or "") < day:     # never moves back on a replayed day
            match["last_seen"], changed = day, True
        if changed:
            save_actions(rows)
        return match, False
    row = {"id": max([r["id"] for r in rows] or [0]) + 1, "site": site, "action": action, "source": source,
           "owner": owner, "status": "open", "added": day, "done": "",
           "link": link, "evidence": evidence, "impact": round(impact, 2), "key": k, "last_seen": day}
    if urls is not None:
        row["urls"] = list(dict.fromkeys(str(u) for u in urls if u))
    rows.append(row)
    save_actions(rows)
    return row, True


HISTORY_KEEP = 10


def refresh_row(r: dict, day: str, action: str = "", evidence: str = "", link: str = "", urls: list[str] | None = None) -> bool:
    """Give an open row raised again its source's current words (C24.J): text, evidence, link and urls, each only
    when given and different. What changed is kept in `history` ({"day", "action", "evidence", "link"}: the old
    values, stamped with the day they were last current). Returns whether anything changed."""
    new: dict = {}
    if action and _key(action) != _key(str(r.get("action") or "")):     # a case or spacing change is the same words
        new["action"] = action
    if evidence and evidence != r.get("evidence"):
        new["evidence"] = evidence
    if link and link != r.get("link"):
        new["link"] = link
    if urls is not None:
        u = list(dict.fromkeys(str(x) for x in urls if x))
        if u != r.get("urls"):
            new["urls"] = u
    if not new:
        return False
    old = {k: r.get(k) for k in ("action", "evidence", "link") if k in new}
    if old:
        hist = r.get("history") if isinstance(r.get("history"), list) else []
        hist.append({"day": str(r.get("last_seen") or r.get("added") or day), **old})
        r["history"] = hist[-HISTORY_KEEP:]
    r.update(new)
    return True


def action_keys(action: str, key: str | None = None) -> list[str]:
    """The keys add_action knows this action by (C6): the explicit key, and the text-derived key that a row raised
    before its source passed one still carries (add_action adopts that row). A module lists these for every
    current finding in its `current_keys`."""
    return list(dict.fromkeys(k for k in (key, _key(action)) if k))


def _close(r: dict, day: str) -> None:
    r["status"], r["done"] = "done", day
    r["evidence"] = (r.get("evidence", "") + f" · done: not re-detected on {day}").strip(" ·")
    src = str(r.get("source") or "")
    r["closed_by"] = {"module": src.split(":", 1)[0] or "unknown", "how": "sweep", "day": day,
                      "evidence": f"{src or 'its source'} reported every current finding on {r.get('site')} on {day}; "
                                  "this row's key was not among them (who fixed it is not known)"}


@_locked
def sweep(current, day: date | str, sites=None) -> int:
    """Close open actions a module re-evaluated on `day` and no longer finds (C6). Returns how many closed.

    `current` maps (source, site) to the keys of EVERY finding that source still has on that site: held, capped and
    not promoted ones included (action_keys). A source is an action's full source ("gsc:declining_page") or the
    part before ":" ("gsc"). Only the pairs given are touched, so a source that did not run, failed, was skipped,
    had no data or is paused on a site reports nothing for it and keeps its actions. An action added or seen on
    `day` is kept. The evidence says "not re-detected on <day>".

    Legacy form, no longer called by the engine: an iterable of source names or (source, site) pairs closes every
    action of those sources not stamped on `day`, whatever the module still finds."""
    day = str(day)
    if isinstance(current, dict):
        wanted: dict[tuple[str, str], set] = {}
        for pair, keys in current.items():
            if isinstance(pair, (tuple, list)) and len(pair) == 2 and pair[0] and pair[1]:
                wanted.setdefault((str(pair[0]), str(pair[1])), set()).update(str(k) for k in keys or () if k)
        if not wanted:
            return 0
        rows = actions()
        closed = 0
        for r in rows:
            if r.get("status") == "done":
                continue
            src, site = str(r.get("source", "")), str(r.get("site", ""))
            hits = [wanted[p] for p in ((src, site), (src.split(":", 1)[0], site)) if p in wanted]
            if not hits or str(r.get("last_seen") or "") >= day or str(r.get("added") or "") >= day:
                continue
            if (r.get("key") or _key(str(r.get("action", "")))) in set().union(*hits):
                continue
            _close(r, day)
            closed += 1
        if closed:
            save_actions(rows)
        return closed
    every, pairs = set(), set()
    for s in current or ():
        if isinstance(s, (tuple, list)) and len(s) == 2:
            pairs.add((str(s[0]), str(s[1])))
        elif s:
            every.add(str(s))
    if not every and not pairs:
        return 0
    allowed = set(sites) if sites is not None else None
    rows = actions()
    closed = 0
    for r in rows:
        if r.get("status") == "done":
            continue
        src, site = str(r.get("source", "")), str(r.get("site", ""))
        base = src.split(":", 1)[0]
        ran = ((src in every or base in every) and (allowed is None or site in allowed)) or (src, site) in pairs or (base, site) in pairs
        if not ran or str(r.get("last_seen") or "") >= day or str(r.get("added") or "") >= day:
            continue
        _close(r, day)
        closed += 1
    if closed:
        save_actions(rows)
    return closed


@_locked
def close_action(action_id: int, when: date | None = None, evidence: str = "") -> bool:
    rows = actions()
    for r in rows:
        if r["id"] == action_id and r["status"] != "done":
            r["status"], r["done"] = "done", str(when or date.today())
            if evidence:
                r["evidence"] = (r.get("evidence", "") + f" · done: {evidence}").strip(" ·")
            save_actions(rows)
            return True
    return False


def template_key(r: dict) -> str:
    """The identity of a cross-site template ask: the same source and the same words."""
    return f"{r.get('source', '')}|{_key(str(r.get('action', '')))}"


def site_free(rows: list[dict]) -> bool:
    """Whether same-worded asks on several sites are one ask (C17.C): every row points at the same non-empty link,
    and that link is on none of their sites (a third party's page, as Amazon's Content Partners). Asks without a link
    or with links on the sites (a sitemap's URLs, a page) depend on each site's own data: one site's Done says
    nothing about another's."""
    from urllib.parse import urlsplit
    links = {str(r.get("link") or "").strip() for r in rows}
    if len(links) != 1 or not next(iter(links)):
        return False
    host = (urlsplit(next(iter(links))).hostname or "").lower().removeprefix("www.")
    return bool(host) and not any(host == d or host.endswith("." + d)
                                  for d in {str(r.get("site") or "").lower().removeprefix("www.") for r in rows})


@_locked
def close_group(action_id: int, when: date | None = None, evidence: str = "", decided_at: str = "") -> int:
    """Close an open action and, when it is a cross-site template ask (site_free), every open action on other sites
    that asks the same thing from the same source in the same words: the owner's views show them as one row. The
    others (and the members of a v14 group row, C24.H) carry `closed_with` (the id decided on) and say "closed with
    #id on <site>", never a change made on their own pages (aeo/modules/impact.py CHANGE_CLOSE does not read it).
    Returns how many closed (0 when the action is not open)."""
    rows = actions()
    first = next((r for r in rows if r.get("id") == action_id and r.get("status") != "done"), None)
    if first is None:
        return 0
    same = [r for r in rows if r.get("status") != "done" and template_key(r) == template_key(first)]
    if not site_free(same):
        same = [first]
    if first.get("members"):      # a v14 group row (C24.H): the owner's decision covers the members it showed then
        since = first.get("member_since") if isinstance(first.get("member_since"), dict) else {}
        cut = str(decided_at or "")[:10]
        same += [r for r in rows if r.get("status") != "done" and r.get("grouped_into") == action_id and r not in same
                 and (not cut or str(since.get(str(r.get("id")), "")) <= cut)]
    day, n = str(when or date.today()), 0
    for r in same:
        r["status"], r["done"] = "done", day
        if r is first:
            note = evidence
        else:
            r["closed_with"] = action_id
            note = f"closed with #{action_id} on {first.get('site')}" + (f" ({evidence})" if evidence else "")
        if note:
            r["evidence"] = (r.get("evidence", "") + f" · done: {note}").strip(" ·")
        n += 1
    save_actions(rows)
    return n


def countable(rows: list[dict]) -> list[dict]:
    """Rows a count of open actions shows: a v14 group row counts once, its members (grouped_into) not again."""
    return [r for r in rows if not r.get("grouped_into")]


@_locked
def open_actions(site: str | None = None) -> list[dict]:
    return [r for r in actions() if r["status"] != "done" and (site is None or r["site"] == site)]


# ---------------- Alert log ----------------

def alerts(domain: str) -> list[dict]:
    return read_jsonl(data("alerts", f"{domain}.jsonl"))


def add_alerts(domain: str, rows: list[dict]) -> None:
    append_jsonl(data("alerts", f"{domain}.jsonl"), rows)


# ---------------- module-owned narrative sections ----------------

def set_section(domain: str, name: str, body: str) -> None:
    write_text(data("sections", domain, f"{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')}.md"), body.rstrip() + "\n")


def get_section(domain: str, name: str) -> str:
    p = data("sections", domain, f"{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')}.md")
    return p.read_text(encoding="utf-8") if p.exists() else ""


@_locked
def prepend_section(domain: str, name: str, lines: list[str], keep: int = 400) -> None:
    """Newest-first log section: put `lines` on top, keep the newest `keep` lines."""
    old = [l for l in get_section(domain, name).splitlines() if l.strip()]
    set_section(domain, name, "\n".join((lines + old)[:keep]))
