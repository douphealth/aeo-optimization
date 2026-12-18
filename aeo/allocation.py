"""The site's write slots for one day, given to the highest-value writes across steps (v25, docs/engine-contracts.md C36.B).

aeo.limits holds every WordPress request to the owner's ceilings (3 a site per rolling 24 h, 8 per 7 days, batch 2):
they are never widened here. What this module decides is *which* writes get the few slots there are. Before v25 the
chain order did: the fixer runs first and queues internal_redirect first, so a day's slots went to hygiene redirects
before a Tier A edit, an engine description or an owner-approved refresh could ask.

plan(ctx, site) runs once per site per day, from the fixer's start (the first WordPress writer of the morning chain),
before any read for a write. It asks limits.free_slots for the slots free now, gathers bids from stored data only
(no request): the fixer's planned jobs and the crawler's broken links, Tier A's and seo_auto's candidates, approved
refreshes waiting to publish. Each bid is valued like an action row (aeo.priority): the page's demand
(searchdata.page_value: clicks plus a share of impressions, Google and Bing) times the confidence weight of its kind
(priority.CONF_WEIGHT[KIND_CONFIDENCE]). A bid the writer would refuse today is never placed: writable() is the one
gate the bids, routing and the writers share (churn, the holdout and one kind per page, page state); Tier A pages
remembered with no claim to remove bid nothing. Two classes go first whatever their value: a fix of a broken user path
(internal_404: readers follow those links today) and an owner-approved write (the owner decided it). When the fixer
may fix 404s, one slot is reserved for that work (RESERVE_404): the link pass finds most broken links only after the
allocation, and a reserved slot it does not use is released when the fixer ends. Slots go down the ranking, one per
page, and become a quota per kind, stored in data/budget/<domain>.json.

take(domain, kind, step) is what a writer asks right before it reads a post for a save: yes when its kind has quota
left, or when the slots free now exceed what is still held for the other kinds of steps that have not finished. A
step that ends calls release(domain, step): its unused quota stops holding slots, so a later step can claim a slot
the fixer did not need. Prune and consolidate bid nothing (their pages have no clicks by their gates): they take only
slots nobody holds. No allocation for the day (a hand-run module, a site without the fixer) means no ordering: the
ceilings in aeo.limits still hold every request.
"""
from __future__ import annotations

from datetime import date, timedelta

from . import store
from .config import norm_url

# kind -> the cli step that writes it
STEP_OF = {
    "internal_404": "fix", "internal_redirect": "fix", "internal_links": "fix", "affiliate_rel": "fix",
    "faq_schema": "fix", "meta_trim": "fix", "duplicate_draft": "fix",
    "content_tier_a": "refresh", "content_refresh": "refresh",
    "seo_title": "seo-auto", "seo_description": "seo-auto",
    "prune_noindex": "prune", "consolidate": "consolidate",
}
# how sure a write of the kind moves its page's demand (priority.CONF_WEIGHT): a missing description and an answer-
# first summary are read by every searcher; a redirect hop or a rel attribute changes nothing a reader sees
KIND_CONFIDENCE = {
    "content_refresh": "high", "internal_404": "high",
    "content_tier_a": "medium", "seo_description": "medium", "internal_links": "medium", "affiliate_rel": "medium",
    "duplicate_draft": "medium",
    "seo_title": "low", "internal_redirect": "low", "faq_schema": "low", "meta_trim": "low",
    "prune_noindex": "low", "consolidate": "low",
}
BROKEN_PATH = ("internal_404",)          # a link a reader can follow today ends on an error page
OWNER_DECIDED = ("content_refresh",)     # the owner approved the exact text
WAITING_DAYS = 3                         # a stored seo_auto "waiting" this recent still holds its bids (v26 review)
KEEP_BIDS = 40                           # bids kept in the file for the dashboard (the ranking, granted first)
RESERVE_404 = {"kind": "internal_404", "url": "", "value": 0.0, "basis": "reserved for broken links the link pass finds"}


def writable(domain: str, kind: str, url: str, day, reasons=(), claims: bool = False, target: str | None = None) -> str:
    """Why this engine will not write `kind` on `url` today ("" when it may): other writers' churn (churn.defer), the
    kind's holdout and one kind per page (experiment.guard), a noindexed or redirecting page (pagestate.blocked; for a
    link its target too). `reasons`: an SEO field's reasons; `claims`: a Tier A claim removal. Stored data only."""
    from . import churn, experiment, pagestate
    return (churn.defer(domain, day, kind, reasons, claims)
            or experiment.guard(domain, kind, url, day, target=target, reasons=reasons, claims=claims)
            or pagestate.blocked(domain, url, day, live_only=True)       # Google's verdict never refuses here:
            or (pagestate.blocked(domain, target, day, live_only=True) if target else ""))   # check_before_save decides


def path(domain: str):
    return store.data("budget", f"{domain}.json")


def score(bid: dict) -> tuple:
    """Sort key: broken paths and owner decisions first, then value x confidence, then the kind and the page."""
    from .priority import CONF_WEIGHT
    first = 0 if bid["kind"] in BROKEN_PATH or bid["kind"] in OWNER_DECIDED else 1
    if bid.get("basis") == RESERVE_404["basis"]:
        first = 0
    w = CONF_WEIGHT.get(KIND_CONFIDENCE.get(bid["kind"], "low"), CONF_WEIGHT["low"])
    return (first, -round(float(bid.get("value") or 0.0) * w, 3), bid["kind"], bid.get("url") or "")


def grant(bids: list[dict], free: int) -> tuple[list[dict], dict[str, int]]:
    """Rank the bids and give `free` slots down the ranking, one per page (a run saves a post once). Returns (the
    ranked bids, each with `granted`, and the quota per kind)."""
    ranked = sorted(bids, key=score)
    pages: set[str] = set()
    quota: dict[str, int] = {}
    for b in ranked:
        k = norm_url(b.get("url") or "")
        b["granted"] = bool(free > 0 and (not k or k not in pages))
        if b["granted"]:
            if k:
                pages.add(k)
            quota[b["kind"]] = quota.get(b["kind"], 0) + 1
            free -= 1
    return ranked, quota


def _bid(kind: str, url: str, sd, basis: str, **why) -> dict:
    v = sd.page_value(url) if sd is not None and url else 0.0
    return {"kind": kind, "url": url, "value": round(float(v), 2), "basis": basis, **why}


def gather(ctx, site, log=print, free_n: int = 2) -> tuple[list[dict], list[str]]:
    """Bids from stored data only, per writer that is switched on for the site. Returns (bids, writers that could not
    bid: named in the file, never a reason to stop)."""
    from .searchdata import load as load_search
    bids: list[dict] = []
    failed: list[str] = []
    try:
        sd = load_search(site.domain)
    except Exception:
        sd = None
    allowed = list(ctx.cfg.fixes_for(site))
    try:
        from .modules import fixer
        for j in fixer.plan(ctx, site, allowed):
            bids.append(_bid(j["fix"], j["url"], sd, "planned fix", target=j.get("target")))
        if "internal_404" in allowed:
            _, broken, _ = fixer.redirect_findings(site)
            for b in broken:
                bids.append(_bid("internal_404", b["source"], sd, f"a link to an HTTP {b.get('status')} page"))
            if not broken and free_n >= 2:      # never the only slot: the fixer's other planned work would starve
                bids.append(dict(RESERVE_404))
    except Exception as exc:
        failed.append(f"fix ({type(exc).__name__})")
    try:
        from .modules import tier_a
        if tier_a.enabled(ctx, site):
            remembered = tier_a.no_claim_memory(site.domain, ctx.day)
            for c in tier_a.candidates(site, ctx.day):
                if c.get("claims") and not c.get("summary") and norm_url(c["url"]) in remembered:
                    continue          # read before with no claim to remove: tier_a reads it again only if it changed
                bids.append(_bid(tier_a.KIND, c["url"], sd, "claims to remove" if c.get("claims") else "answer-first summary",
                                 claims=bool(c.get("claims"))))
    except Exception as exc:
        failed.append(f"tier_a ({type(exc).__name__})")
    try:
        from .modules import seo_auto
        kinds = seo_auto.enabled_kinds(ctx, site)
        reasons = {k: tuple(seo_auto.kind_reasons(ctx.cfg, k)) for k in kinds}
        # v26 (C37.F): bid only what seo_auto.run would write today: nothing while its last run waited for the helper
        # or an SEO plugin (stored data/seo_auto, no request), and during a Google update hold only HOLD_SAFE reasons
        # (v26 review) A stored "waiting" counts only while it is recent (WAITING_DAYS): an older one says nothing of
        # today. Stale Search Console data holds seo-auto like an update hold (doctor.stale_for, C27.E): mirrored here
        last = store.read_json(store.data("seo_auto", f"{site.domain}.json"), {}) or {}
        if (kinds and isinstance(last, dict) and last.get("waiting")
                and str(last.get("day") or "")[:10] >= str(ctx.day - timedelta(days=WAITING_DAYS))):
            kinds = []
        if kinds:
            from .modules import doctor
            from .modules import refresh as R
            if R.hold(ctx.day, site.domain)[0] or doctor.stale_for(site.domain, doctor.WRITE_SOURCES["seo-auto"], ctx.day):
                reasons = {k: tuple(r for r in v if r in seo_auto.HOLD_SAFE) for k, v in reasons.items()}
                kinds = [k for k in kinds if reasons.get(k)]
        if kinds:
            cands, _ = seo_auto.candidates(site, ctx.day, kinds, {k: reasons[k] for k in kinds})
            for c in cands:
                for kind in [k for k in kinds if (c.get("reasons") or {}).get(k)] or kinds[:1]:
                    bids.append(_bid(kind, c["url"], sd, "engine SEO field", reasons=list((c.get("reasons") or {}).get(kind) or ())))
    except Exception as exc:
        failed.append(f"seo_auto ({type(exc).__name__})")
    try:
        from .modules import refresh
        for r in refresh.load(site.domain):
            if r.get("status") == "approved" and r.get("url"):
                bids.append(_bid("content_refresh", r["url"], sd, "approved by the owner"))
    except Exception as exc:
        failed.append(f"refresh ({type(exc).__name__})")
    on = set(allowed) | {"content_refresh"}
    out = []
    for b in bids:
        if b["kind"] not in on or b["kind"] not in STEP_OF:
            continue
        if b["url"] and b["kind"] != "content_refresh" and writable(site.domain, b["kind"], b["url"], ctx.day,
                                                                    b.get("reasons") or (), bool(b.get("claims")),
                                                                    b.get("target")):
            continue          # the writer would refuse it today: it holds no slot
        out.append(b)
    return out, failed


def plan(ctx, site, free: dict | None = None, log=print) -> dict:
    """The day's allocation for the site (module docstring), written once a day: a later run the same day (a retry,
    the afternoon) keeps the morning's quotas and what was used of them. Returns the stored document."""
    from . import limits
    day = str(ctx.day)
    with store.LOCK:
        doc = store.read_json(path(site.domain), None)
        if isinstance(doc, dict) and doc.get("day") == day:
            return doc
    free = free if free is not None else limits.free_slots(site.domain)
    bids, failed = gather(ctx, site, log, int(free.get("free") or 0)) if free.get("free") else ([], [])
    ranked, quota = grant(bids, int(free.get("free") or 0))
    doc = {"day": day, "free": int(free.get("free") or 0), "code": free.get("code") or "",
           "frees_on": free.get("frees_on"), "quota": quota, "used": {}, "done": [],
           "bids": [b for b in ranked if b["granted"]] + [b for b in ranked if not b["granted"]][:KEEP_BIDS],
           "bids_total": len(ranked), **({"unbid": failed} if failed else {})}
    with store.LOCK:
        store.write_json(path(site.domain), doc)
    return doc


def _today(domain: str, day) -> dict | None:
    doc = store.read_json(path(domain), None)
    return doc if isinstance(doc, dict) and doc.get("day") == str(day) else None


def held_for_others(doc: dict, kind: str) -> dict[str, int]:
    """Quota still held for the kinds of other steps that have not finished today. Inside one step the step orders its
    own writes by the same ranking (the fixer's jobs, Tier A's candidates), so its kinds never hold slots from each
    other."""
    done = set(doc.get("done") or [])
    used = doc.get("used") or {}
    mine = STEP_OF.get(kind)
    # a broken-path quota is held from the fixer's other kinds too: a redirect hop never takes the 404 slot
    return {k: q - int(used.get(k, 0)) for k, q in (doc.get("quota") or {}).items()
            if k != kind and (STEP_OF.get(k) != mine or k in BROKEN_PATH) and STEP_OF.get(k) not in done
            and q - int(used.get(k, 0)) > 0}


def room(domain: str, kind: str, day, free_now: int) -> int:
    """How many of the `free_now` slots a write of `kind` may use today (without taking one)."""
    doc = _today(domain, day)
    if doc is None:
        return free_now
    own = max(0, int((doc.get("quota") or {}).get(kind, 0)) - int((doc.get("used") or {}).get(kind, 0)))
    return max(0, min(free_now, max(own, free_now - sum(held_for_others(doc, kind).values()))))


def step_room(domain: str, step: str, day, free_now: int) -> int:
    """How many of the `free_now` slots a step may plan for today: what other unfinished steps hold is not its."""
    doc = _today(domain, day)
    if doc is None:
        return max(0, free_now)
    done, used = set(doc.get("done") or []), doc.get("used") or {}
    held = sum(max(0, q - int(used.get(k, 0))) for k, q in (doc.get("quota") or {}).items()
               if STEP_OF.get(k) != step and STEP_OF.get(k) not in done)
    return max(0, free_now - held)


def why_not(domain: str, kind: str, day, need: int = 1, free_now: int | None = None) -> str:
    """Why a write of `kind` may not have `need` slots now ("" when it may), without claiming them. Never a yes the
    ceilings would refuse: those are asked again at the request (aeo.limits); with `free_now` unknown it is read."""
    from . import limits
    doc = _today(domain, day)
    if doc is None:
        return ""
    if free_now is None:
        free_now = int(limits.free_slots(domain).get("free") or 0)
    if room(domain, kind, day, free_now) >= need:
        return ""
    others = held_for_others(doc, kind)
    if not others:
        return ""                         # nothing is held for another kind: the ceilings decide
    return ("write slots held for higher-value writes today ("
            + ", ".join(f"{k} {n}" for k, n in sorted(others.items())) + "; data/budget, C36.B)")


def spend(domain: str, kind: str, day, need: int = 1, url: str = "") -> None:
    """Count `need` slots as used by `kind` today (a write was sent). With `url` (the page the write is measured on),
    the page's stored numbers are kept as its baseline (experiment.snapshot, C36.F)."""
    if url:
        try:
            from . import experiment
            experiment.snapshot(domain, url, kind, day)
            experiment.forget()
        except Exception:  # noqa: BLE001 - a baseline not kept never stops a write that was already sent
            pass
    with store.LOCK:
        doc = _today(domain, day)
        if doc is None:
            return
        used = doc.setdefault("used", {})
        used[kind] = int(used.get(kind, 0)) + need
        store.write_json(path(domain), doc)


def take(domain: str, kind: str, day, need: int = 1, free_now: int | None = None, url: str = "") -> str:
    """why_not, and when the write may go, spend: for a caller that sends the write right after."""
    with store.LOCK:
        if why := why_not(domain, kind, day, need, free_now):
            return why
        spend(domain, kind, day, need, url=url)
        return ""


def release(domain: str, step: str, day) -> None:
    """The step finished for the site today: its unused quota no longer holds slots."""
    with store.LOCK:
        doc = _today(domain, day)
        if doc is None or step in (doc.get("done") or []):
            return
        doc.setdefault("done", []).append(step)
        store.write_json(path(domain), doc)


def summary(domain: str, day: date | str) -> dict | None:
    """For the dashboard and the standup: {"free", "frees_on", "quota", "used", "top": the granted bids}."""
    doc = _today(domain, day)
    if doc is None:
        return None
    return {"free": doc.get("free"), "frees_on": doc.get("frees_on"), "code": doc.get("code"),
            "quota": doc.get("quota") or {}, "used": doc.get("used") or {},
            "top": [{k: b.get(k) for k in ("kind", "url", "value")} for b in doc.get("bids") or [] if b.get("granted")]}


def budget_text(free: dict) -> str:
    """Why no slot is free, in words: an unreadable budget is unknown, never "full"; an owner limit of 0 frees nothing."""
    code = free.get("code") or ""
    if code in ("budget_unknown", "shared_budget_unknown"):
        return "WordPress write budget unknown (the write journal or the shared quota could not be read): nothing sent (C36.A)"
    if code == "owner_limit_0":
        return "the owner's daily write limit for the site is 0: nothing is sent until the owner changes it (C36.A)"
    return (f"WordPress write budget full ({code or 'no slot'}); the first slot frees "
            f"{free.get('frees_on') or 'on an unknown day'} (C36.A)")


def gate(domain: str, kind: str, day, need: int = 1) -> str:
    """What a writer asks before it reads a post for a write of `kind` (C36.A/B): "" when the write could go, else why
    it waits: no free slot under the ceilings (limits.free_slots, with the day the first one frees) or the free slots
    held for higher-value writes (why_not). Whether this page may take this edit is writable(). Nothing is claimed:
    call spend() once the write was sent."""
    from . import limits
    free = limits.free_slots(domain)
    if int(free.get("free") or 0) < need:
        return budget_text(free)
    return why_not(domain, kind, day, need, free_now=int(free["free"]))
