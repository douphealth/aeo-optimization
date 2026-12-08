"""The morning list of drafts waiting for the owner: ONE GitHub issue "AEO drafts <date>" (label aeo-drafts).

Once per morning run (cli: autopilot, morning slot), when content drafts wait for approval, the engine opens that
day's issue, or updates its body, with the workflow's own GITHUB_TOKEN (as the owner inbox in aeo/notify.py does; only
inside GitHub Actions). Each draft has a number that never changes within the issue: a draft first listed as 3 stays
3; a draft whose content changed after it was listed gets a new number, and the old number is closed ("changed"), so
a comment never approves content the owner did not see. data/drafts/batches.json keeps, per issue, the numbers, the
refresh ids, their sites and the content_hash each number stands for (aeo.modules.refresh.content_hash).

The owner answers with one comment on that issue (aeo/comment_control.py, owner only):
  /approve-all   approves every open draft of the list; it is the owner's fact check for the batch (recorded as
                 "owner batch approval #<issue>"); evidence asks are waived (to answer them: /approve r-… with e1: lines)
  /approve 1,3   only those      /reject 2   one or more, by number
Older open "AEO drafts" issues are closed when a new day's issue opens (their lists still work in a comment).
The repository is public: the body carries only what the engine already commits (page paths, edit counts, the
draft's own words), scrubbed by notify.public_text.
"""
from __future__ import annotations

import requests

from . import notify, store
from .config import norm_url

TITLE = "AEO drafts {day}"
LABEL = "aeo-drafts"
BODY_MAX = 60000
KINDS = {"engine draft": "Tier B: new-fact refresh (needs your fact check)",
         "tier a summary": "Summary on a health, safety, money or product page (needs your fact check)",
         "tier a claims": "Claim removals the engine could not make safely on its own (needs your check)",
         "owner request": "Owner-requested refresh"}


def _path():
    return store.data("drafts", "batches.json")


def load() -> list[dict]:
    d = store.read_json(_path(), {}) or {}
    rows = d.get("batches") if isinstance(d, dict) else None
    return [b for b in rows or [] if isinstance(b, dict) and isinstance(b.get("issue"), int)]


def save(batches: list[dict]) -> None:
    store.write_json(_path(), {"batches": batches[-60:]})


def batch_for(issue) -> dict | None:
    """The list posted on this issue, None when the engine posted none there."""
    try:
        n = int(str(issue).strip())
    except (TypeError, ValueError):
        return None
    return next((b for b in load() if b["issue"] == n), None)


def waiting() -> list[dict]:
    """Every refresh waiting for the owner's approval that a batch approval can publish: status drafted, its own edits
    (an evidence-only follow-up needs the owner's words, never a batch), a preview that applies."""
    from .modules import refresh as R
    folder = store.data("refresh")
    out = []
    for p in sorted(folder.glob("*.json")) if folder.exists() else []:
        for r in R.load(p.stem):
            if (r.get("status") == "drafted" and r.get("ops") and (r.get("preview") or {}).get("ok")
                    and not r.get("stale_reason")):
                out.append({**r, "site": r.get("site") or p.stem})
    return sorted(out, key=lambda r: (str(r.get("created", "")), r["id"]))


def _link(cfg, rel: str) -> str:
    base = str((getattr(cfg, "raw", None) or {}).get("dashboard_url") or "").rstrip("/")
    if base.startswith("https://") and rel.startswith("reports/"):
        parts = rel.split("/")          # reports/<day>/previews/<file>
        if len(parts) == 4 and parts[2] == "previews":
            return f"{base}/previews/{parts[1]}/{parts[3]}"
    repo = getattr(cfg, "repository", "") or ""
    return f"https://github.com/{repo}/blob/main/{rel}" if repo else rel


def _what(r: dict) -> str:
    ops = r.get("ops") or []
    kinds: dict[str, int] = {}
    for o in ops:
        k = str((o or {}).get("op", "")).replace("_", " ")
        kinds[k] = kinds.get(k, 0) + 1
    pv = r.get("preview") or {}
    parts = [", ".join(f"{n} {k}" for k, n in kinds.items())]
    if pv.get("words_before") is not None:
        parts.append(f"words {pv['words_before']} → {pv.get('words_after')}")
    if pv.get("added_headings"):
        parts.append("adds headings: " + "; ".join(f"“{h}”" for h in pv["added_headings"][:3]))
    if r.get("seo_title") or r.get("meta_description"):
        parts.append("new SEO title/description")
    return " · ".join(p for p in parts if p)


def body(cfg, day, batch: dict, recs: dict[str, dict]) -> str:
    n_open = sum(1 for it in batch["items"] if it.get("state") == "open")
    lines = [f"**{n_open} draft{'s' * (n_open != 1)} wait for you** ({day}). Approve with ONE comment here "
             "(only the repository owner's comments are read):",
             "",
             "- `/approve-all`: approves every open draft below. It is your fact check for this batch (recorded as "
             "\"owner batch approval\" with this issue's number); their evidence questions are skipped. To answer one, "
             "comment `/approve r-…` with `fact-checked` and `e1: …` lines instead.",
             "- `/approve 1,3`: only those numbers. `/reject 2`: reject (numbers, comma-separated).",
             "",
             "Not listed here because they publish on their own (no new facts): unverifiable first-person money claims "
             "the engine can remove whole, and a summary built only from the page's own text on pages that are not about "
             "health, safety, money or products. Listed here for you: those summaries on health, safety, money, review "
             "and product pages (and any that states a price, rating or spec), claims the engine could not remove "
             "cleanly, and every refresh that adds facts.",
             ""]
    for it in batch["items"]:
        r = recs.get(it["id"])
        head = f"**{it['n']}.** {it['site']} · `{_path_of(it.get('url', ''))}`"
        if it.get("state") != "open":
            lines.append(f"~~{it['n']}.~~ {it['site']} · `{_path_of(it.get('url', ''))}`: {it.get('state')}")
            continue
        lines.append(f"{head} · {KINDS.get(str(r.get('source')), str(r.get('source') or 'refresh'))}")
        lines.append(f"   - id `{it['id']}` · {_what(r)}")
        if r.get("why"):
            lines.append(f"   - why: {str(r['why'])[:300]}")
        if r.get("numbers_to_check"):
            lines.append("   - numbers to check: " + ", ".join(map(str, r["numbers_to_check"][:10])))
        asks = [e for e in r.get("evidence_needed") or [] if isinstance(e, dict)]
        if asks:
            lines.append(f"   - {len(asks)} evidence question{'s' * (len(asks) != 1)} (skipped by a batch approval): "
                         + " / ".join(str(e.get("ask", ""))[:140] for e in asks[:2]))
        if r.get("growth_warning"):
            lines.append(f"   - growth warning: {r['growth_warning'][:200]}")
        if r.get("preview_file"):
            lines.append(f"   - before/after: {_link(cfg, r['preview_file'])}")
    text = notify.public_text("\n".join(lines))
    return text if len(text) <= BODY_MAX else text[:BODY_MAX] + "\n\n(cut: the full list is in data/drafts/batches.json)"


def _path_of(url: str) -> str:
    from urllib.parse import urlsplit
    return urlsplit(url or "").path or "/"


def _open_issues() -> list[dict] | None:
    r = notify._gh("GET", "/issues", params={"state": "open", "labels": LABEL, "per_page": 100, "sort": "created", "direction": "asc"})
    if not r.ok:
        return None
    return [it for it in r.json() or [] if isinstance(it, dict) and "pull_request" not in it and isinstance(it.get("number"), int)]


def flush(cfg, day, log=print) -> dict | None:
    """Open or update today's drafts issue. None when nothing waits and no issue is open today, or outside Actions;
    otherwise {"issue", "drafts", "status"} or {"error"}."""
    if notify.DISABLED["value"] or not notify.inbox_available():
        return None
    drafts = waiting()
    try:
        issues = _open_issues()
        if issues is None:
            return {"error": "the drafts issues could not be listed"}
        title = TITLE.format(day=day)
        today = next((it for it in issues if it.get("title") == title), None)
        if not drafts and today is None:
            return None
        batches = load()
        number = today["number"] if today else None
        if number is None:
            notify._gh("POST", "/labels", json={"name": LABEL, "color": "1d76db",
                                                "description": "Content drafts waiting for the owner's approval"})
            c = notify._gh("POST", "/issues", json={"title": title, "labels": [LABEL], "body": "Listing the drafts…"})
            if not c.ok:
                return {"error": f"HTTP {c.status_code} creating the drafts issue"}
            number = (c.json() or {}).get("number")
            if not isinstance(number, int):
                return {"error": "the drafts issue has no number"}
            for it in issues:            # older days' lists: closed (a comment there still works)
                notify._gh("PATCH", f"/issues/{it['number']}", json={"state": "closed", "state_reason": "completed"})
        from .modules import refresh as R
        batch = next((b for b in batches if b["issue"] == number), None)
        if batch is None:
            batch = {"issue": number, "date": str(day), "title": title, "items": []}
            batches.append(batch)
        recs = {r["id"]: r for r in drafts}
        listed = {}
        for it in batch["items"]:
            if it.get("state") != "open":
                continue
            r = recs.get(it["id"])
            if r is None or norm_url(r.get("url", "")) != norm_url(it.get("url", "")) or r.get("site") != it.get("site"):
                it["state"] = "settled"          # published, rejected, approved or gone
            elif R.content_hash(r) != it.get("hash"):
                it["state"] = "changed (listed again below)"
            else:
                listed[it["id"]] = it
        nxt = max((it["n"] for it in batch["items"]), default=0)
        for r in drafts:
            if r["id"] in listed:
                continue
            nxt += 1
            batch["items"].append({"n": nxt, "id": r["id"], "site": r["site"], "url": r.get("url", ""),
                                   "hash": R.content_hash(r), "source": r.get("source", ""), "listed": str(day), "state": "open"})
        batch["updated"] = str(day)
        save(batches)
        u = notify._gh("PATCH", f"/issues/{number}", json={"body": body(cfg, day, batch, recs)})
        return {"issue": number, "drafts": len(drafts), "status": u.status_code}
    except (requests.RequestException, ValueError, KeyError) as exc:
        log(f"drafts issue: {type(exc).__name__}: {str(exc)[:160]}")
        return {"error": type(exc).__name__}
