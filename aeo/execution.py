"""The execution model (engine v17, docs/engine-contracts.md C26.A).

Every open row of data/actions.json gets, on top of routing.py's `executor` and priority.py's fields:

  execution    AUTO_EXECUTE (an auto_fix kind writes it, under its gates) | AUTO_RESEARCH (the engine looks it up,
               read-only) | AUTO_PREPARE (the engine prepares a patch or proposal, writes nothing live) | AUTO_VALIDATE
               (the engine re-fetches to see whether a claimed fix holds) | BLOCKED_DEPENDENCY (waits for another row
               or setup) | MONITOR (watched) | HUMAN_APPROVAL_REQUIRED (only the owner can decide or do it)
  handler      the registered name of the function that does the AUTO_* work (REGISTRY); "" where none runs
  depends_on   row ids or "<what>:<site>" the row waits for
  risk         low | medium | high (what a wrong action would cost)
  state        proposed | validated | approved | applied | verified | measuring | succeeded | failed | rolled_back
  validation   what proves the row done
  rollback     how its change is undone ("nothing to undo" for read-only work)
  prepared     (AUTO_PREPARE / research done) the data file holding the engine's patch or findings

`executor` stays what every reader uses (dashboard, standup, weekly, Next 5, site.py) and is derived from
`execution` (EXECUTOR): AUTO_* -> auto, MONITOR -> info, BLOCKED_DEPENDENCY / HUMAN_APPROVAL_REQUIRED -> owner.

An AUTO_RESEARCH / AUTO_PREPARE / AUTO_VALIDATE row is the engine's while its handler has not produced a result; the
`execute` step (aeo/modules/execute.py) runs the handler and records the result in data/execution/<domain>.json. A
result turns the row into HUMAN_APPROVAL_REQUIRED with the findings (state "proposed") or closes it on evidence
(validation). A handler that has produced nothing STALL_DAYS after the row became the engine's gives the row back
to the owner, saying so: a row never hides behind a handler that does not run.

No network here: data/ only.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from datetime import date, timedelta
from typing import Callable

from . import store

AUTO_EXECUTE, AUTO_RESEARCH, AUTO_PREPARE, AUTO_VALIDATE = "AUTO_EXECUTE", "AUTO_RESEARCH", "AUTO_PREPARE", "AUTO_VALIDATE"
BLOCKED, MONITOR, HUMAN = "BLOCKED_DEPENDENCY", "MONITOR", "HUMAN_APPROVAL_REQUIRED"
AUTO = (AUTO_EXECUTE, AUTO_RESEARCH, AUTO_PREPARE, AUTO_VALIDATE)
EXECUTIONS = AUTO + (BLOCKED, MONITOR, HUMAN)
STATES = ("proposed", "validated", "approved", "applied", "verified", "measuring", "succeeded", "failed", "rolled_back")
EXECUTOR = {AUTO_EXECUTE: "auto", AUTO_RESEARCH: "auto", AUTO_PREPARE: "auto", AUTO_VALIDATE: "auto",
            MONITOR: "info", BLOCKED: "owner", HUMAN: "owner"}
MODES = {AUTO_EXECUTE: "execute", AUTO_RESEARCH: "research", AUTO_PREPARE: "prepare", AUTO_VALIDATE: "validate"}
STALL_DAYS = 3          # an AUTO_* handler with no result this long after the row became the engine's: back to the owner
RESULT_TTL_DAYS = 7     # a research / prepare / validate result older than this is run again
READ_ONLY = "nothing to undo: read-only (no write to the site or any third party)"


@dataclass(frozen=True)
class Handler:
    name: str
    mode: str                 # execute | research | prepare | validate
    fn: Callable
    validation: str
    rollback: str
    risk: str


def _fix_handlers() -> list[Handler]:
    from .modules import consolidate, fixer, prune, seo_auto
    fx = "a cache-bypassing re-fetch shows the change (fixer result 'live'); impact measures the pages after"
    out = []
    for kind, risk, undo in (
            ("internal_links", "low", "`aeo unlink <source> <target> --site D` (one backup per fix in backups/)"),
            ("answer_box", "low", "`aeo revert-content` from the fix's backup"),
            ("internal_404", "medium", "restore from the fix's backup (backups/<domain>/<id>-<day>-internal_404.html)"),
            ("internal_redirect", "medium", "restore from the fix's backup (backups/<domain>/<id>-<day>-internal_redirect.html)"),
            ("meta_trim", "low", "restore the description from the fix's backup"),
            ("duplicate_draft", "medium", "the fixer republishes the copy at once if the live re-check fails; by hand: set the draft back to publish")):
        out.append(Handler(f"fix:{kind}", "execute", fixer.run, fx, undo, risk))
    for kind in seo_auto.KINDS:
        out.append(Handler(f"fix:{kind}", "execute", seo_auto.run,
                           "the live page serves the engine's field (re-fetch); impact measures CTR after",
                           "a revert restores only fields still holding the engine's text (C19)", "low"))
    out.append(Handler("fix:prune_noindex", "execute", prune.run, "the live page answers noindex (re-check after the write)",
                       "`aeo unprune <url> --site D`", "high"))
    out.append(Handler("fix:consolidate", "execute", consolidate.run,
                       "the keeper serves the merged sections and the old address 301s (live checks; any failure undoes all)",
                       "`aeo unmerge <url> --site D`", "high"))
    return out


def _other_handlers() -> list[Handler]:
    from .modules import execute, lost_citation, monetize, refresh
    return [
        Handler("monetize.link_liveness", "execute", monetize.link_liveness,
                "each affiliate link answers (read-only check)", READ_ONLY, "low"),
        Handler("monetize.outbound_clicks_setting", "execute", monetize.outbound_clicks_setting,
                "the GA4 Admin API reports the setting", READ_ONLY, "low"),
        Handler("lost_citation.page_check", "execute", lost_citation.page_check,
                "the page answers 200, is indexable and open to AI crawlers", READ_ONLY, "low"),
        Handler("refresh.grounded_seo_meta", "execute", refresh.grounded_seo_meta,
                "the live page serves the approved fields (re-fetch)", "the helper's backup of the fields", "low"),
        Handler("research.sitemap_drops", "research", execute.research_sitemap_drops,
                "every dropped URL has a recorded cause (live fetch + WordPress status), ranked by demand", READ_ONLY, "low"),
        Handler("research.noindex", "research", execute.research_noindex,
                "noindex confirmed or not per URL (live page + SEO-plugin field), who set it when knowable", READ_ONLY, "low"),
        Handler("prepare.og_image", "prepare", execute.prepare_og_image,
                "a proposed og:image per page from its featured image (REST read)", READ_ONLY, "low"),
        Handler("prepare.one_h1", "prepare", execute.prepare_one_h1,
                "an H1->H2 diff per page that has more than one H1", READ_ONLY, "low"),
        Handler("prepare.article_schema", "prepare", execute.prepare_article_schema,
                "Article/BlogPosting JSON-LD per page from the page's own fields", READ_ONLY, "low"),
        Handler("prepare.seo_title", "prepare", execute.prepare_seo_title,
                "a title proposal per page that passes seo_auto's grounding checks, offered as a seo_meta decision",
                READ_ONLY, "low"),
        Handler("prepare.cannibalization", "prepare", execute.prepare_cannibalization,
                "an intent check of the competing pages and a proposed redirect map (proposal only)", READ_ONLY, "low"),
        Handler("prepare.entity_facts", "prepare", execute.prepare_entity_facts,
                "facts found on the site (Organization JSON-LD, About page), for the owner to confirm", READ_ONLY, "low"),
        Handler("validate.refetch", "validate", execute.validate_refetch,
                "a re-fetch shows the claimed state (HTTP 200, full page for GPTBot, no robots noindex)", READ_ONLY, "low"),
        Handler("helper.inspect", "research", execute.helper_inspect,
                "data/helper/<domain>-status.json says why the helper does not answer (read-only inspect)", READ_ONLY, "low"),
    ]


_REGISTRY: dict[str, Handler] | None = None


def registry() -> dict[str, Handler]:
    """handler name -> Handler. Built on first use (the modules import this one)."""
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = {h.name: h for h in _fix_handlers() + _other_handlers()}
    return _REGISTRY


# ---------------- results (data/execution/<domain>.json) ----------------

def results_path(domain: str):
    return store.data("execution", f"{domain}.json")


def results(domain: str) -> dict:
    doc = store.read_json(results_path(domain), {}) or {}
    return doc if isinstance(doc, dict) else {}


def record(domain: str, row_id, handler: str, day, status: str, summary: str, prepared: str = "",
           closed: bool = False, extra: dict | None = None) -> dict:
    """Record what a handler found for one row (status: done | partial | failed | skipped). Under store.LOCK."""
    rec = {"handler": handler, "day": str(day), "status": status, "summary": summary[:900], "prepared": prepared,
           "closed": closed, **(extra or {})}
    with store.LOCK:
        doc = results(domain)
        doc[str(row_id)] = rec
        store.write_json(results_path(domain), doc)
    return rec


def result_for(domain: str, row_id, handler: str, day: date, docs: dict | None = None) -> dict | None:
    doc = docs if docs is not None else results(domain)
    rec = doc.get(str(row_id))
    if not isinstance(rec, dict) or rec.get("handler") != handler:
        return None
    if str(rec.get("day") or "") < str(day - timedelta(days=RESULT_TTL_DAYS)):
        return None
    return rec


# ---------------- what a row is ----------------

def target(r: dict, ex: str, why: str) -> tuple[str, str]:
    """(execution class, handler) the row's kind calls for, before any result is read."""
    from .routing import kind_of
    src, text, key = str(r.get("source", "")), str(r.get("action", "")), str(r.get("key", ""))
    low = text.lower()
    if src.startswith("group:"):
        name = src[6:]
        if name == "helper":
            return BLOCKED, "helper.inspect"
        if name in ("bulk-dates",):
            return MONITOR, ""
        return HUMAN, ""
    if ex == "info":
        return MONITOR, ""
    if str(why or "").startswith("helper:"):
        return BLOCKED, ""
    if ex == "auto":
        for name in ("monetize.link_liveness", "monetize.outbound_clicks_setting", "lost_citation.page_check",
                     "refresh.grounded_seo_meta"):
            if name in str(why) or (name == "refresh.grounded_seo_meta" and "refresh step writes them" in str(why)):
                return AUTO_EXECUTE, name
        if "seo_description writes" in str(why):
            return AUTO_EXECUTE, "fix:seo_description"
        kind = kind_of(r)
        if kind and f"fix:{kind}" in registry():
            return AUTO_EXECUTE, f"fix:{kind}"
        return HUMAN, ""          # never AUTO_* without a handler
    # the owner's rows the engine can research, prepare or validate first
    if src == "crawler monitor" and key.startswith("crawler sitemap_drop"):
        return AUTO_RESEARCH, "research.sitemap_drops"
    if (src == "triage:noindex" and low.startswith("lift noindex")) or src in ("index:noindex_live", "bing:bing_outside_sitemap"):
        from .modules.execute import lift_urls
        if lift_urls(str(r.get("site") or "")):       # only where triage named posts to verify
            return AUTO_RESEARCH, "research.noindex"
        return HUMAN, ""
    if src == "crawler monitor" and "robots noindex" in low:
        return AUTO_VALIDATE, "validate.refetch"
    if src == "publish-to-index":
        if "og:image" in low:
            return AUTO_PREPARE, "prepare.og_image"
        if "exactly one h1" in low:
            return AUTO_PREPARE, "prepare.one_h1"
        if "article/blogposting schema" in low:
            return AUTO_PREPARE, "prepare.article_schema"
        if low.startswith("shorten the title"):
            return AUTO_PREPARE, "prepare.seo_title"
        if low.startswith("restore http 200") or "serve gptbot the full page" in low:
            return AUTO_VALIDATE, "validate.refetch"
    if src == "gsc:cannibalization":
        return AUTO_PREPARE, "prepare.cannibalization"
    if src == "entity audit" and low.startswith("canonical facts missing"):
        return AUTO_PREPARE, "prepare.entity_facts"
    return HUMAN, ""


RISK_HUMAN = (("noindex", "high"), ("redirect", "high"), ("410", "high"), ("consolidate", "high"), ("robots", "high"),
              ("sitemap", "medium"), ("content", "medium"), ("first-hand", "medium"), ("monetization", "low"))


def _human_risk(r: dict) -> str:
    blob = f"{r.get('source', '')} {r.get('action', '')}".lower()
    return next((v for k, v in RISK_HUMAN if k in blob), "medium")


def _fix_state(domain: str, kind: str, urls: list[str], cache: dict) -> str:
    """The state of an AUTO_EXECUTE row from the fixer's records of its pages: verified (all live), applied (some saved
    or unverified), failed / rolled_back (any), else approved (the auto_fix switch is the owner's standing approval)."""
    from .config import norm_url
    from .routing import last_fix
    if kind not in cache:
        cache[kind] = last_fix(domain, kind)
    got = [cache[kind].get(norm_url(u)) for u in urls]
    got = [g for g in got if g]
    res = {str(g.get("result") or "") for g in got}
    if any("revert" in x for x in res):
        return "rolled_back"
    if "failed" in res:
        return "failed"
    if got and len(got) == len(urls) and res <= {"live"}:
        return "verified"
    if res & {"saved", "unverified", "unconfirmed", "live"}:
        return "applied"
    return "approved"


_NOTHING = re.compile(r"(?:proposed|prepared) for 0 of \d+|^0 of \d+ ")


def empty_prepare(rec: dict | None) -> bool:
    """v22 (C32.F): a partial result that prepared nothing for the owner ("og:image proposed for 0 of 3"). It counts
    as no result: tried again the next day, back to the owner only through the stall fallback. `prepared_items`
    (written since v22) decides; older results are read from their summary."""
    if not isinstance(rec, dict) or rec.get("status") != "partial":
        return False
    if isinstance(rec.get("prepared_items"), int):
        return rec["prepared_items"] == 0
    return bool(_NOTHING.search(str(rec.get("summary") or "")))


def retry_empty(rec: dict | None, r: dict, day: date) -> bool:
    """execute.plan_rows runs an empty prepare (empty_prepare) again the next day only while the row is inside its
    stall window (execution_since, else the day it was added, within STALL_DAYS); after that it waits for expiry
    like any other result, so a page set that never yields anything costs one run a week, not one a day."""
    if not empty_prepare(rec) or str(rec.get("day") or "") >= str(day):
        return False
    since = str(r.get("execution_since") or r.get("added") or "")[:10]
    return bool(since) and since >= str(day - timedelta(days=STALL_DAYS))


def next_attempt(rec: dict | None, day: date) -> str:
    """When execute's plan_rows runs the row's handler again (v21, C30.I): today without a current result; the day
    after the result for a prepare that covered fewer URLs than the row has (modules/execute._uncovered, v19 C28.D);
    else the day the result expires (RESULT_TTL_DAYS). A failed or skipped result is current too: it waits for expiry."""
    if not rec or not rec.get("day"):
        return str(day)
    try:
        made = date.fromisoformat(str(rec["day"])[:10])
    except ValueError:
        return str(day)
    if (isinstance(rec.get("of"), int) and int(rec.get("covered") or 0) < rec["of"]) or empty_prepare(rec):
        return str(max(day, made + timedelta(days=1)))
    return str(made + timedelta(days=RESULT_TTL_DAYS))


def classify(r: dict, sx, ex: str, why: str, docs: dict | None = None, cache: dict | None = None) -> dict:
    """The C26.A fields for one open row (module docstring), and the `executor` / `route` they imply. `sx`:
    priority.SiteData (domain, day). Reads data/execution only. Never changes the row's words."""
    from .priority import row_urls
    domain, day = sx.site.domain, sx.day
    cls, handler = target(r, ex, why)
    reg = registry()
    out: dict = {"execution": cls, "handler": handler, "depends_on": [], "prepared": ""}
    h = reg.get(handler) if handler else None
    since = str(r.get("execution_since") or "")
    if cls in AUTO and cls != AUTO_EXECUTE:
        rec = result_for(domain, r.get("id"), handler, day, docs)
        st = str(rec.get("status") or "") if rec else ""
        nothing = empty_prepare(rec)
        if nothing:                # v22 (C32.F): prepared nothing: no finding for the owner, the engine looks again
            st = ""
        cut = str(day - timedelta(days=STALL_DAYS))
        # a result past its TTL restarts the clock: the stall counts from the day it expired, not from `since`
        raw = (docs if docs is not None else results(domain)).get(str(r.get("id")))
        expired = (str(raw.get("day") or "") if isinstance(raw, dict) and raw.get("handler") == handler and not rec
                   else "")
        if isinstance(raw, dict) and raw.get("handler") == handler and raw.get("status") in ("done", "partial"):
            seconds, size = raw.get("batch_seconds"), raw.get("batch_rows")
            if isinstance(seconds, (int, float)) and seconds > 0 and isinstance(size, int) and size > 0:
                out.update(cost_seconds=seconds / size,
                           cost_basis=f"{handler} · {raw.get('day')} · mean of {size} rows")
        clock = since
        if expired and since:
            try:
                clock = max(since, str(date.fromisoformat(expired[:10]) + timedelta(days=RESULT_TTL_DAYS)))
            except ValueError:
                pass
        if st in ("done", "partial"):
            # the engine did its part: the decision is the owner's, with the findings (or the row closed on evidence)
            out.update(execution=HUMAN, state="proposed", prepared=str(rec.get("prepared") or ""),
                       why=f"engine {handler} {rec.get('day')}: {str(rec.get('summary') or '')[:300]}")
            if st == "partial":       # v21 review: the engine still runs it again (the rest of the URLs, or at expiry)
                out["next_attempt"] = next_attempt(rec, day)
        elif clock and clock < cut and st in ("", "skipped"):
            nxt = next_attempt(rec, day)
            if nothing:
                why = (f"the engine's {handler} prepared nothing since {since} "
                       f"({str(rec.get('summary') or '')[:160]}): the owner's again")
                nxt = str(date.fromisoformat(str(rec["day"])[:10]) + timedelta(days=RESULT_TTL_DAYS))  # retry_empty
            elif st == "skipped":
                # skipped (walled pages, C25.7; nothing listed; no status): the engine cannot finish it
                why = (f"the engine's {handler} could not finish it since {since} "
                       f"({str(rec.get('summary') or '')[:160]}): the owner's again")
            elif expired:
                why = (f"the engine's {handler} result of {expired} expired and has not been renewed since "
                       f"{clock}: the owner's again")
            else:
                why = f"the engine's {handler} has produced no result since {since}: the owner's again"
            out.update(execution=HUMAN, state="proposed", why=why, next_attempt=nxt)
        elif st == "failed" and clock and clock < cut:
            out.update(execution=HUMAN, state="failed", next_attempt=next_attempt(rec, day),
                       why=f"the engine's {handler} failed ({str(rec.get('summary') or '')[:160]}): the owner's again")
        else:
            out.update(state="proposed", why=f"the engine runs {handler} ({MODES[cls]}, read-only) before anyone decides")
            # v21 (C30.I): when the engine looks again (next_attempt)
            out["next_attempt"] = next_attempt(rec, day)
    elif cls == AUTO_EXECUTE:
        from .routing import kind_of
        urls, _ = row_urls(r, sx.site)
        kind = handler.split(":", 1)[1] if handler.startswith("fix:") else ""
        out["state"] = _fix_state(domain, kind or (kind_of(r) or ""), urls, cache if cache is not None else {}) if kind else "approved"
    elif cls == MONITOR:
        out["state"] = "measuring"
    elif cls == BLOCKED:
        out["state"] = "proposed"
        out["depends_on"] = [f"helper:{domain}"]
        hs_path = store.data("helper", f"{domain}-status.json")
        if hs_path.exists():
            out["prepared"] = f"data/helper/{domain}-status.json"
    else:
        out["state"] = "proposed"
        if str(r.get("source", "")).startswith("group:") and r.get("prepared"):
            out["prepared"] = str(r["prepared"])
    final = out["execution"]
    out["executor"] = EXECUTOR[final]
    if h is not None:
        out.update(validation=h.validation, rollback=h.rollback, risk=h.risk)
    else:
        out.update(validation=("the owner closes it, or the module that raised it stops finding it" if final == HUMAN
                               else "the watched number changes or the row's module stops raising it" if final == MONITOR
                               else "the dependency's row closes"),
                   rollback="the owner's change, undone by the owner" if final == HUMAN else READ_ONLY,
                   risk=_human_risk(r) if final in (HUMAN, BLOCKED) else "low")
    if final == HUMAN and cls == HUMAN:
        out["risk"] = _human_risk(r)
    out["execution_since"] = since if (cls in AUTO and since) else (str(day) if cls in AUTO else "")
    return out


def mission(r: dict, site=None) -> dict:
    """C31. A proposal/verification projection, never a capability to write."""
    import hashlib
    import json
    from .priority import critical, row_urls
    urls = row_urls(r, site)[0] if site else list(r.get("urls") or [])
    change = r.get("action") or ""
    key = [r.get("site"), r.get("id"), urls, change, r.get("handler"), r.get("evidence")]
    op = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:32]
    return {"version": 1, "operation_id": op, "action_id": r.get("id"), "site": r.get("site"),
            "url": urls[0] if len(urls) == 1 else None, "urls": urls, "diagnosis": r.get("source"),
            "evidence": r.get("evidence") or r.get("basis"), "freshness": r.get("last_seen"),
            "expected_benefit": None if critical(r) else r.get("value"),
            "at_risk": r.get("value") if critical(r) else None, "unit": r.get("unit"),
            "confidence": r.get("confidence"), "cost_seconds": r.get("cost_seconds"), "cost_basis": r.get("cost_basis"),
            "risk": r.get("risk"),
            "priority": r.get("priority"), "critical": critical(r), "index_evidence": r.get("index_evidence"),
            "executor": r.get("executor"), "handler": r.get("handler"), "execution": r.get("execution"),
            "dependencies": r.get("depends_on") or [], "hold": r.get("held"), "change": change,
            "state": "blocked" if r.get("held") or r.get("depends_on") else r.get("state", "unknown"),
            "validation": r.get("validation"), "verification": r.get("verification"),
            "window": {"before_days": 28, "after_days": 28}, "rollback": r.get("rollback"),
            "next_attempt": r.get("next_attempt")}


def apply_row(r: dict, fields: dict) -> None:
    """Write classify's fields on the row; empty optional fields are dropped (old readers see no change)."""
    for k in ("execution", "handler", "risk", "state", "validation", "rollback"):
        r[k] = fields.get(k, "")
    for k in ("depends_on", "prepared", "execution_since", "next_attempt", "cost_seconds", "cost_basis"):
        if fields.get(k):
            r[k] = fields[k]
        else:
            r.pop(k, None)


def link_dependencies(rows: list[dict]) -> int:
    """After routing.regroup: a BLOCKED_DEPENDENCY member depends on its group's row; a group:helper row on the
    helper's state of its site. Returns how many rows changed."""
    n = 0
    for r in rows:
        if r.get("status") == "done":
            continue
        if r.get("execution") == BLOCKED and r.get("grouped_into") and not str(r.get("source", "")).startswith("group:"):
            dep = [int(r["grouped_into"]) if str(r["grouped_into"]).isdigit() else r["grouped_into"]]
            if r.get("depends_on") != dep:
                r["depends_on"] = dep
                n += 1
    return n


def counts(rows: list[dict]) -> dict:
    """Open rows by execution, owner-visible rows (owner executor, not grouped), AUTO_* rows with a registered handler."""
    reg = registry()
    # v22 (C32.F): engine_prepared: owner rows whose AUTO_* handler already produced its result (the engine did its
    # part and handed the decision back with the findings), so a 0 for AUTO_* is not read as "the engine did nothing"
    out = {"by_execution": {}, "owner_visible": 0, "auto_rows": 0, "auto_with_handler": 0, "engine_prepared": 0}
    for r in rows:
        if r.get("status") == "done":
            continue
        ex = r.get("execution") or "unclassified"
        out["by_execution"][ex] = out["by_execution"].get(ex, 0) + 1
        if r.get("executor") == "owner" and not r.get("grouped_into"):
            out["owner_visible"] += 1
        if ex == HUMAN and r.get("handler") and str(r.get("route") or "").startswith("engine "):
            out["engine_prepared"] += 1
        if ex in AUTO:
            out["auto_rows"] += 1
            h = reg.get(str(r.get("handler") or ""))
            out["auto_with_handler"] += bool(h and callable(h.fn))
    return out
