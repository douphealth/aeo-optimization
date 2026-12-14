"""Owner decisions and switches, from the dashboard, the CLI or a GitHub Actions run.

control/decisions/<id>.json  one decision per file (written by the dashboard's control API, `aeo decide`, or by
                             hand); one file each means two writers never conflict. control/decisions.json (a list
                             under "decisions") is still read for decisions written before this layout.
control/settings.json        switches: {"paused": ["domain", ...],
                             "fixes": {"domain": {"enable": ["internal_links"], "disable": ["meta_trim"]}}}: the owner's
                             per-site changes on top of sites.yaml (v15, C25.2), never a copy of the yaml list. A
                             list there (written before v15) is read as deltas (legacy_deltas) and rewritten as deltas
                             by the next switch.
data/control/applied.json    which decisions the engine has applied, with the outcome (every id for good, the
                             newest 1000 with their detail)

Decisions are applied once: by `aeo control`, at the start of every autopilot slot, and before any other writing
command while decisions are pending (aeo/cli.py). A paused site gets no writes and no runs. See
docs/control-and-refresh.md.

A refresh approval carries its note as a JSON string of at most 4000 characters (docs/engine-contracts.md C3):
{"fact_checked": true, "evidence": {"e1": "owner's own words"}, "waived": "reason"}. refresh.decide applies it only
when the fact check and the evidence are there; otherwise the refresh stays as it is, with `blocked`.

An SEO meta decision (kind "seo_meta", target the page's URL) carries the owner's own text in its note:
decision "set" with {"title": "…", "description": "…"} (either or both; at most 60 and 155 characters), decision
"revert" with no note. aeo/modules/seo_meta.py writes it; a "set" waits while a Google update holds evaluation
(updates.evaluation_hold) and every seo_meta decision waits while its site is paused. On the command line:
`aeo decide seo_meta <url> title=… description=…` and `aeo decide seo_meta_revert <url>` (parse_cli).
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from . import store
from .config import Config

KINDS = {"policy": {"set"}, "portfolio": {"pause", "resume"}, "refresh": {"approve", "reject"}, "action": {"done", "dismiss"}, "panel": {"approve"}, "weekly": {"approve"},
         "site": {"pause", "resume"}, "fix": {"enable", "disable"}, "seo_meta": {"set", "revert"},
         "journal": {"settle"}, "prepared": {"approve", "revert"}}   # v22 review (C32.B): the owner settles a lost write answer (journal.owner_settle)
REQ_ID = re.compile(r"^[0-9a-f]{12}$")   # one write's request id (wp.py: secrets.token_hex(6))
FIXES = ("faq_schema", "answer_box", "internal_links", "affiliate_rel", "meta_trim", "internal_redirect", "internal_404",
         "duplicate_draft", "refresh", "prune_noindex",
         "content_tier_a")
FIXES += ("demand_draft",)   # WordPress drafts from Search Console demand (aeo/modules/demand.py), never published
FIXES += ("consolidate",)   # merge thin, overlapping posts into the strongest one (aeo/modules/consolidate.py)
FIXES += ("seo_title",)   # SEO titles from the page's own words (aeo/modules/seo_auto.py)
FIXES += ("seo_description",)   # meta descriptions from the page's own sentences (aeo/modules/seo_auto.py)
URL = re.compile(r"^https?://[^\s/]+\.[^\s/]+(/\S*)?$", re.I)
NOTE_MAX = 4000


def _dir():
    return store.path("control", "decisions")


def _legacy_path():
    return store.path("control", "decisions.json")


def _settings_path():
    return store.path("control", "settings.json")


def _applied_path():
    return store.data("control", "applied.json")


def decisions() -> list[dict]:
    """Every decision on record, oldest first. Unreadable files are skipped, never rewritten."""
    rows = []
    legacy = store.read_json(_legacy_path(), {}) or {}
    rows += [x for x in (legacy.get("decisions") if isinstance(legacy, dict) else []) or [] if isinstance(x, dict) and x.get("id")]
    d = _dir()
    for p in sorted(d.glob("*.json")) if d.exists() else []:
        x = store.read_json(p, None)
        if isinstance(x, dict) and x.get("id"):
            rows.append(x)
    seen, out = set(), []
    for x in sorted(rows, key=lambda r: (str(r.get("at", "")), str(r["id"]))):
        if x["id"] not in seen:
            seen.add(x["id"])
            out.append(x)
    return out


def applied() -> list[dict]:
    d = store.read_json(_applied_path(), {}) or {}
    return [x for x in (d.get("applied") if isinstance(d, dict) else []) or [] if isinstance(x, dict)]


def pending() -> list[dict]:
    done = {a.get("id") for a in applied()}
    return [d for d in decisions() if d["id"] not in done]


class SettingsUnreadable(RuntimeError):
    """control/settings.json exists but cannot be read as a JSON object: the pauses and fix switches in it are
    unknown, so nothing may write to a live site (and nothing may write the file over) until it is repaired."""


REPAIR = "control/settings.json is unreadable, repair it in git (a JSON object with \"paused\" and \"fixes\")"
RECORDED_WAITING = "recorded; applies once control/settings.json is repaired (edit it in git)"


def settings() -> dict:
    """The owner's pauses and fix switches. A missing file is "no decisions"; an unreadable one raises
    SettingsUnreadable (v13: fail closed), never reads as "nothing paused"."""
    p = _settings_path()
    try:
        s = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        s = {}
    except (OSError, ValueError) as exc:
        raise SettingsUnreadable(f"{REPAIR} ({type(exc).__name__}); pauses and fix switches unknown") from exc
    if s is None:
        s = {}
    if not isinstance(s, dict):
        raise SettingsUnreadable(f"{REPAIR} (it holds a {type(s).__name__}, not an object); pauses and fix switches unknown")
    return {"paused": _paused(s.get("paused")), "fixes": _fixes(s.get("fixes"))}


def _bad(what: str) -> SettingsUnreadable:
    return SettingsUnreadable(f"{REPAIR}: {what}; pauses and fix switches unknown")


def _paused(v) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise _bad(f'"paused" must be a list of domains, not {json.dumps(v)[:80]}')
    return list(v)


def _kinds(domain: str, where: str, v) -> list[str]:
    """One list of fix kinds; anything else (a string, a number, an unknown kind) raises (review R4: fail closed, a
    malformed disable must never read as "no disable")."""
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise _bad(f'fixes["{domain}"]{where} must be a list of fix kinds, not {json.dumps(v)[:80]}')
    unknown = [x for x in v if x not in FIXES]
    if unknown:
        raise _bad(f'fixes["{domain}"]{where} names unknown fix kind(s) {", ".join(unknown)} (one of {", ".join(FIXES)})')
    return list(v)


def _fixes(v) -> dict:
    if v is None:
        return {}
    if not isinstance(v, dict):
        raise _bad(f'"fixes" must be an object of site entries, not {json.dumps(v)[:80]}')
    out: dict = {}
    for k, e in v.items():
        if isinstance(e, list):                 # before v15: the whole list (legacy_deltas reads it)
            out[k] = _kinds(k, "", e)
        elif isinstance(e, dict):
            extra = sorted(set(e) - {"enable", "disable"})
            if extra:
                raise _bad(f'fixes["{k}"] holds {", ".join(extra)} (only "enable" and "disable")')
            out[k] = {w: _kinds(k, f'["{w}"]', e.get(w)) for w in ("enable", "disable")}
        else:
            raise _bad(f'fixes["{k}"] must be {{"enable": [...], "disable": [...]}}, not {json.dumps(e)[:80]}')
    return out


def _fix_decisions(domain: str) -> dict[str, str]:
    """{fix: "enable" | "disable"}: the owner's newest applied fix decision per kind for this site, from the decision
    log (a pending one counts once control.apply has applied it)."""
    out: dict[str, str] = {}
    done = {a.get("id") for a in applied()}
    for d in decisions():
        if d["id"] not in done:
            continue
        target = str(d.get("target") or "")
        if d.get("kind") == "fix" and d.get("decision") in ("enable", "disable") and ":" in target:
            dom, fix = target.split(":", 1)
            if dom == domain and fix in FIXES:
                out[fix] = d["decision"]
    return out


def legacy_deltas(domain: str, stored: list[str], yaml_list: list[str]) -> dict[str, list[str]]:
    """The owner's changes held in a pre-v15 settings entry: the whole auto_fix list, copied from sites.yaml when the
    first switch was made (control._switch) and frozen there, so kinds added to sites.yaml later never reached the site.
    Rule (C25.2): every kind the decision log switched for this site keeps its newest decision; a kind in the stored list
    that the current sites.yaml lacks is an owner enable; a kind sites.yaml has and the stored list lacks is an owner
    disable only when the log says so, otherwise it is sites.yaml's (added after the list was copied: the list was
    only ever written as "sites.yaml at that moment plus the decision"). A list with no fix decision for the site in
    the log was written by hand, not copied: it keeps its pre-v15 meaning, the owner's whole choice (every sites.yaml
    kind it lacks is a disable)."""
    decided = _fix_decisions(domain)
    enable = {f for f, d in decided.items() if d == "enable"} | {f for f in stored if f not in yaml_list and f not in decided}
    disable = {f for f, d in decided.items() if d == "disable"}
    if not decided:
        disable |= {f for f in yaml_list if f not in stored}
    return {"enable": sorted(enable), "disable": sorted(disable)}


def deltas(entry, domain: str, yaml_list: list[str]) -> dict[str, list[str]]:
    """{"enable": [...], "disable": [...]} for one site's settings entry (delta or pre-v15 list)."""
    if isinstance(entry, list):
        return legacy_deltas(domain, entry, yaml_list)
    entry = entry if isinstance(entry, dict) else {}
    return {"enable": list(entry.get("enable") or []), "disable": list(entry.get("disable") or [])}


def effective(yaml_list: list[str], delta: dict) -> list[str]:
    """sites.yaml's kinds, minus the owner's disables, plus the owner's enables (a disable wins over sites.yaml, and
    an enable over a disable never happens: a switch removes the kind from the other side)."""
    off = set(delta.get("disable") or [])
    out = [f for f in yaml_list if f not in off]
    return out + [f for f in delta.get("enable") or [] if f not in out and f not in off]


def apply_settings(cfg: Config) -> set[str]:
    """The owner's per-site fix switches, applied as deltas on top of sites.yaml (v15; a removed switch restores
    sites.yaml, a kind added to sites.yaml reaches the site); returns the paused domains. Safe to call again after
    decisions changed the switches."""
    s = settings()
    for site in cfg.sites:
        if not hasattr(site, "_yaml_auto_fix"):
            site._yaml_auto_fix = site.auto_fix
        if site.domain in s["fixes"]:
            base = list(site._yaml_auto_fix if site._yaml_auto_fix is not None else cfg.auto_fix)
            site.auto_fix = effective(base, deltas(s["fixes"][site.domain], site.domain, base))
        else:
            site.auto_fix = site._yaml_auto_fix
    return set(s["paused"])


def validate(kind: str, target: str, decision: str) -> str | None:
    if kind not in KINDS:
        return f"unknown kind {kind!r} (one of {', '.join(KINDS)})"
    if decision not in KINDS[kind]:
        return f"{kind}: decision must be one of {', '.join(sorted(KINDS[kind]))}"
    if not str(target).strip():
        return "target is empty"
    if kind == "fix" and (":" not in target or target.split(":", 1)[1] not in FIXES):
        return f"fix target is site:fix, fix one of {', '.join(FIXES)}"
    if kind == "seo_meta" and not URL.match(str(target)):
        return "seo_meta target is the page's full URL"
    if kind == "prepared" and not re.fullmatch(r"p-[0-9a-f]{40}", str(target)):
        return "prepared target must name an exact proposal or receipt"
    if kind == "journal" and not REQ_ID.match(str(target)):
        return "journal target is the request id the dead-letter row names"
    return None


def parse_cli(rest: list[str], note: str = "") -> tuple[str, str, str, str]:
    """(kind, target, decision, note) from `aeo decide` arguments: <kind> <target> <decision>, or
    seo_meta <url> title=… description=… (the words after title= up to description= are the title, quoted or not),
    or seo_meta_revert <url>."""
    from .modules import seo_meta
    if rest and rest[0] == "seo_meta_revert":
        if len(rest) != 2:
            raise ValueError("decide seo_meta_revert <url>")
        return "seo_meta", rest[1], "revert", ""
    if rest and rest[0] == "seo_meta" and len(rest) >= 3 and rest[2] not in ("set", "revert"):
        parts = re.split(r"(?:^|\s+)(title|description)=", " ".join(rest[2:]))
        if parts[0].strip():
            raise ValueError(f"unexpected {parts[0].strip()!r}: decide seo_meta <url> title=… description=…")
        fields = dict(zip(parts[1::2], parts[2::2]))
        return "seo_meta", rest[1], "set", seo_meta.note_for(fields.get("title"), fields.get("description"))
    if len(rest) == 3 and rest[0] == "journal" and rest[1] == "settle":     # aeo decide journal settle <request id>
        return "journal", rest[2], "settle", note
    if len(rest) != 3:
        raise ValueError("decide <kind> <target> <decision>, e.g. decide refresh r-plantastichaven-3426-20261201 approve, "
                         "or decide seo_meta <url> title=… description=…")
    return rest[0], rest[1], rest[2], note


def check_note(note: str) -> str | None:
    """A JSON note must parse to an object and fit whole: a cut-off JSON note would lose the owner's evidence."""
    text = str(note or "").strip()
    if not text.startswith("{"):
        return None
    if len(text) > NOTE_MAX:
        return f"note is {len(text)} characters; the limit is {NOTE_MAX}"
    try:
        ok = isinstance(json.loads(text), dict)
    except ValueError as exc:
        return f"note is not valid JSON: {exc}"
    return None if ok else "note must be a JSON object"


_LAST_AT: datetime | None = None   # last `at` this process recorded (record keeps them strictly increasing)


def record(kind: str, target: str, decision: str, by: str = "owner", note: str = "", cfg: Config | None = None) -> dict:
    err = validate(kind, target, decision) or check_note(note)
    if err:
        raise ValueError(err)
    if kind == "seo_meta":
        from .modules import seo_meta
        note = seo_meta.note_for(*seo_meta.parse_note(note)) if decision == "set" else ""
    global _LAST_AT
    now = datetime.now(timezone.utc)
    now = now.replace(microsecond=now.microsecond // 1000 * 1000)   # `at` keeps milliseconds: compare at that grain
    if _LAST_AT is not None and now <= _LAST_AT:      # decisions sort by `at`: two in one millisecond must keep their order
        now = _LAST_AT + timedelta(milliseconds=1)
    _LAST_AT = now
    at = now.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    rec = {"id": "d-" + hashlib.sha1(f"{at}|{kind}|{target}|{decision}".encode()).hexdigest()[:10], "at": at, "by": by,
           "kind": kind, "target": str(target), "decision": decision, "note": str(note or "")[:NOTE_MAX]}
    store.write_json(_dir() / f"{rec['id']}.json", rec)
    if kind in ("site", "fix"):
        _switch(rec, cfg)
    return rec


def _switch(d: dict, cfg: Config | None = None) -> None:
    s = settings()
    if d["kind"] == "site":
        path = store.path("control", "portfolio-pause.json")
        if path.exists():
            if d["decision"] == "resume":
                raise ValueError("Resume the portfolio before resuming a site")
            prior = store.read_json(path, None)
            store.write_json(path, {"paused": sorted(set(prior["paused"]) | {d["target"]})})
        paused = [p for p in s["paused"] if p != d["target"]]
        s["paused"] = paused + [d["target"]] if d["decision"] == "pause" else paused
    else:
        domain, fix = d["target"].split(":", 1)
        cur = s["fixes"].get(domain)
        if isinstance(cur, list):      # a pre-v15 whole list: read as deltas first (needs sites.yaml as it is now)
            if cfg is None and store.path("sites.yaml").exists():
                from .config import load
                cfg = load(store.path("sites.yaml"))
            site = next((x for x in cfg.sites if x.domain == domain), None) if cfg else None
            yaml_list = list((site._yaml_auto_fix if getattr(site, "_yaml_auto_fix", None) is not None else cfg.fixes_for(site))
                             if site else [])
            cur = legacy_deltas(domain, [f for f in cur], yaml_list)     # this decision is added just below
        cur = deltas(cur, domain, [])
        other = "disable" if d["decision"] == "enable" else "enable"
        cur[other] = [f for f in cur[other] if f != fix]
        cur[d["decision"]] = sorted(set(cur[d["decision"]]) | {fix})
        s["fixes"][domain] = cur
    store.write_json(_settings_path(), s)


KEEP_DETAIL = 1000


def _mark(row: dict) -> None:
    """Record an applied decision. Every id is kept for good (decision files are never pruned, and an id that left
    this list would read as pending and be applied again); only the newest KEEP_DETAIL rows keep their detail."""
    rows = applied() + [row]
    old, new = rows[:-KEEP_DETAIL], rows[-KEEP_DETAIL:]
    store.write_json(_applied_path(), {"applied": [{"id": r["id"]} for r in old if r.get("id")] + new})


def matches_refresh(target, digest):
    from .growth import fingerprint
    from .modules import refresh
    hit = refresh.find(target)
    return bool(hit and fingerprint(hit[2]) == digest)


def apply(ctx, cfg: Config, log=print, publishes: bool = True, writes: bool = True) -> list[dict]:
    """Apply every pending decision once, recording each as soon as it is applied (a crash never re-applies one).
    A weekly approval waits for a run that delivers posts; with publishes=False (no refresh step follows in this
    run), a refresh approval waits for a run that publishes it. Returns [{id, kind, target, decision, result}]."""
    from .growth import panel_fingerprint
    from .modules import panel, refresh, weekly
    out = []
    by_domain = {s.domain: s for s in cfg.sites}
    # v13: with unreadable settings nothing is applied and nothing is marked: every decision stays pending until the
    # file is repaired (a pause marked "failed" here would be lost, and the site written again after the repair)
    settings()
    for d in pending():
        kind, target, decision = d.get("kind"), str(d.get("target", "")), d.get("decision")
        try:
            err = validate(kind, target, decision)
            if err:
                result = f"ignored: {err}"
            elif kind == "refresh" and decision == "approve" and not publishes:
                log(f"decision {d['id']}: refresh {target} approve waits for a run that publishes refreshes")
                continue
            elif kind == "policy":
                from . import limits
                limits.apply(target, d["note"], by_domain)
                result = "WP request limits saved"
            elif kind == "portfolio":
                if target != "*":
                    raise ValueError("Invalid portfolio target")
                current = settings()
                # Resuming a portfolio must preserve pre-existing individual pauses.
                path = store.path("control", "portfolio-pause.json")
                saved = store.read_json(path, None)
                if decision == "pause":
                    if saved is None:
                        store.write_json(path, {"paused": current["paused"]})
                    current["paused"] = sorted(set(current["paused"]) | set(by_domain))
                elif saved is not None:
                    current["paused"] = saved["paused"]
                store.write_json(_settings_path(), current)
                if decision == "resume":
                    path.unlink(missing_ok=True)
                result = f"portfolio {decision}d"
            elif kind == "refresh" and d.get("fingerprint") and not matches_refresh(target, d["fingerprint"]):
                result = "blocked: draft changed since approval"
            elif kind == "refresh":
                result = refresh.decide(target, decision, ctx.day, by=d.get("by", "owner"), via="dashboard", note=d.get("note", ""))
            elif kind == "action":
                # one decision for a cross-site template ask closes it on every site (the owner saw it as one row)
                n = store.close_group(int(target), ctx.day, f"{'dismissed' if decision == 'dismiss' else 'done'} by {d.get('by', 'owner')} via dashboard",
                                     decided_at=str(d.get("at") or ""))
                result = (f"action {target} closed" + (f" with {n - 1} same ask(s) on other sites" if n > 1 else "")) if n else f"no open action {target}"
            elif kind == "panel":
                domain, _, picks = target.partition(":")
                site = by_domain.get(domain)
                if site and d.get("fingerprint") and d["fingerprint"] != panel_fingerprint(site):
                    result = "blocked: proposals changed since approval"     # the picks are numbers into the list shown
                else:
                    result = "; ".join(panel.approve(site, picks or "all", ctx.day)) if site else f"unknown site {domain}"
            elif kind == "seo_meta":
                site = site_for_url(cfg, target)
                if site is None:
                    result = f"no WordPress site in sites.yaml serves {target}"
                elif site.domain in settings()["paused"]:
                    log(f"decision {d['id']}: seo_meta {target} {decision} waits: {site.domain} is paused")
                    continue
                else:
                    from .modules import seo_meta, updates
                    hold, why = updates.evaluation_hold(ctx.day, site.domain) if decision == "set" else (False, "")
                    if hold:
                        log(f"decision {d['id']}: seo_meta {target} set waits: {why}")
                        continue
                    if decision == "set":
                        title, desc = seo_meta.parse_note(d.get("note", ""))
                        rec = seo_meta.set_meta(ctx, site, target, title, desc, by=d.get("by", "owner"))
                    else:
                        rec = seo_meta.revert(ctx, site, target, by=d.get("by", "owner"))
                    result = f"{rec['result']}: {rec['detail']}"
            elif kind == "prepared":
                if not writes:
                    continue
                from . import prepared
                res = prepared.apply(ctx, cfg, target, d.get("at"), decision)
                if res["status"] == "waiting":
                    log(f"decision {d['id']}: waits: {res['detail']}")
                    continue
                result = f"{res['status']}: {res['detail']}"
            elif kind == "journal":
                from . import journal
                n = journal.owner_settle(target, by=str(d.get("by") or "owner"))
                result = f"{n} open journal line(s) of request {target} settled by the owner; nothing sent again"
            elif kind == "weekly":
                site = by_domain.get(target)
                if site is None:
                    result = f"unknown site {target}"
                elif not getattr(ctx, "deliver", True):
                    log(f"decision {d['id']}: weekly {target} approve waits for a run that delivers posts")
                    continue
                else:
                    res = weekly.run(ctx, site, publish_now=True) or {}
                    sent = ((res.get("post") or {}).get("receipts") if isinstance(res, dict) else None)
                    result = (f"weekly report published for {target}" if sent
                              else f"weekly report for {target} approved and saved to reports/; no delivery channel is set up")
            else:
                _switch(d, cfg)
                result = f"{target} {decision}d" if decision.endswith("e") else f"{target} {decision}ed"
            log(f"decision {d['id']}: {kind} {target} {decision} -> {result}")
        except SettingsUnreadable:   # the file broke mid-run: stop, leave this and the rest pending
            raise
        except Exception as exc:   # one bad decision must not stop the rest
            result = f"failed: {type(exc).__name__}: {str(exc)[:200]}"
            log(f"decision {d.get('id')}: {result}")
        row = {"id": d["id"], "at": d.get("at"), "applied": str(ctx.day), "kind": kind, "target": target, "decision": decision, "result": result}
        _mark(row)
        out.append(row)
    return out


def site_for_url(cfg: Config, url: str):
    """The WordPress site in sites.yaml that serves `url` (www or not), or None."""
    host = (urlsplit(str(url)).hostname or "").lower().removeprefix("www.")
    return next((s for s in cfg.sites if s.domain.lower().removeprefix("www.") == host and getattr(s, "wordpress", True)), None)


def summary() -> str:
    return json.dumps({"pending": len(pending()), "paused": settings()["paused"]})
