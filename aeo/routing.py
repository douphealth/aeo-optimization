"""Who does each open row, and which rows are one (v14, docs/engine-contracts.md C24).

The owner does not work through to-do lists, so an open row the owner has to read is a failure of automation unless
only a person can do it. priority.apply calls this on every open row, every standup:

  route(r, sx)      the executor: "auto" when an auto_fix kind on the site does the row's work (kind_of maps every
                    row a fixer, prune, consolidate or seo_auto handles), "info" (watched, never a to-do) when the
                    engine already did what it may and the rest is not an ask (its safety gates passed 0 pages,
                    the fixer judged the pages and left them, a count with no action), else "owner". The reason is
                    written to the row's `route`.
  regroup(rows)     one row per site for work a person must do in bulk (monetization ideas, content that needs
                    first-hand facts, fixes waiting for the AEO helper, the one noindexed-post population asked
                    three ways) and one watch row for bulk date changes. The group's row (`source` "group:<name>",
                    `members`: the member ids) carries the members' list in its evidence; each member stays open
                    with `grouped_into` (the group row's id) and leaves every to-do view. Nothing is deleted: a group
                    of fewer than two open members dissolves and its row closes with the reason.
  close_stale(...)  rows the data shows are finished although no module closes them: the WP_AUTH ask once the secret
                    is set, publish-to-index rows judged by their own pages (publish_index.reconcile_rows), crawler
                    sitemap drops that are on purpose, entity name rows that are spellings of the brand.

No network: everything here reads data/ only.
"""
from __future__ import annotations

import re
from datetime import date
from urllib.parse import urlsplit

from . import store
from .config import norm_url

# rows that are counts or housekeeping with no action the data supports: watched (C24.H)
INFO_SOURCES = {
    "bing:bing_bloat": "Bing's index count against the sitemap; no page to change: watched",
    "index:utility_in_sitemap": "est. 0 clicks: trust and utility pages are protected from pruning (prune.TRUST) and "
                                "Google decides whether to index them; watched",
    "index:sitemap_stale": "a sitemap Google stopped reading changes nothing: robots.txt lists the live ones; watched",
    "index:sitemap_errors": "Search Console's report on a feed, not a page; watched",
}
# first-hand work: what only a person who used the product or did the thing can write (C24.H)
CONTENT_SOURCES = ("seo:questions", "seo:striking", "seo:video", "gsc:rising_query", "gsc:page1_opportunity",
                   "gsc:declining_page")
FIRST_HAND = re.compile(r"first-hand evidence|self-assess", re.I)
# fix kinds the AEO helper must be installed for (field writes with the date kept, redirects, merges)
HELPER_KINDS = {"seo_title", "seo_description", "meta_trim", "internal_404", "internal_redirect", "duplicate_draft",
                "prune_noindex", "consolidate"}
# a fixer verdict on a page that leaves it to nobody: the row's ask is answered (C24.A)
VERDICT_RESULTS = ("skipped",)
NOINDEX_SOURCES = ("index:noindex_live", "bing:bing_outside_sitemap")
GROUP_TEXT = {
    "monetization": "Monetization: {n} page ideas to decide (an affiliate pick, ads or an opt-in) on {site}",
    "content": "Content that needs first-hand facts: {n} pages on {site} (questions, rising queries, striking distance, "
               "video, own evidence); the engine cannot write experience",
    "helper": "Install the AEO helper on {site} (dispatch `aeo helper`): {n} engine fixes wait for it",
    "bulk-dates": "Watch: bulk sitemap-date changes without an engine save on {n} sites; no date is moved to look fresh",
    "revenue-tracking": "Revenue tracking in GA4 on {n} sites: GA4 records no revenue (no AdSense / Ad Manager link, "
                        "no purchase or ad_impression events with value); only you can set this up in GA4 Admin",
    "low-value": "Low-value asks on {site}: {n} rows at P3/P4 with no value the data supports; kept together for "
                 "reference, the engine decides none of them",
    "entity-facts": "Canonical brand facts for {n} sites (an entity block in sites.yaml: description, founder, "
                    "founding_year, sameAs): only you know them; the entity audit compares nothing until they are set",
}
WATCH_GROUPS = ("bulk-dates",)
# open members a group needs (2 by default): low-value rows are grouped only when there are enough to clutter the queue
GROUP_MIN = {"low-value": 3}
# one row for the whole portfolio (v15, C25.6): watch groups, and the owner's canonical-facts ask on every site
CROSS_SITE = WATCH_GROUPS + ("entity-facts", "revenue-tracking")


# indexation first (v18, C27.G): a site whose inspected sitemap URLs Google almost all leaves out of the index gets no
# new content ask until indexation work is done (gearuptofit.com 1 of 530, affiliatemarketingforsuccess.com 1 of 120
# in data/indexation of 2026-12-07)
INDEX_FIRST_RATE = 0.05
INDEX_FIRST_MIN_PAGES = 20


def index_first(domain: str) -> str:
    """Why content asks on this site wait for indexation work, or "" (data/indexation/<domain>.json: indexed/total)."""
    doc = store.read_json(store.data("indexation", f"{domain}.json"), {}) or {}
    try:
        total, indexed = int(doc.get("total") or 0), int(doc.get("indexed") or 0)
    except (TypeError, ValueError):
        return ""
    if total < INDEX_FIRST_MIN_PAGES or indexed / total >= INDEX_FIRST_RATE:
        return ""
    return (f"indexation first: Google indexes {indexed} of {total} sitemap URLs ({indexed / total:.1%}, data/indexation "
            f"of {doc.get('updated') or '?'}); no new content ask until indexation work is done: watched")


def content_ask(r: dict) -> bool:
    """A row that asks for new or rewritten content (first-hand work, demand pages)."""
    src, text = str(r.get("source", "")), str(r.get("action", ""))
    return src.startswith(CONTENT_SOURCES) or src == "demand" or (src in ("refresh", "updates") and bool(FIRST_HAND.search(text)))


# ---------------- kinds ----------------

def kind_of(r: dict) -> str | None:
    """The auto_fix kind that does this row's work, if one does (v14: the kinds sites actually have; "seo_meta" was
    none)."""
    src, text = str(r.get("source", "")), str(r.get("action", ""))
    if src == "links":
        return "internal_links"
    if src == "docs pass":
        return "answer_box"
    if src == "publish-to-index":
        if re.match(r"shorten the title\b", text, re.I):
            return "seo_title"
        if re.match(r"add a meta description\b", text, re.I):
            return "seo_description"
        if re.match(r"shorten the meta description\b", text, re.I):
            return "meta_trim"
        if re.match(r"fix (?:\d+ )?broken internal link", text, re.I):
            return "internal_404"
        return None
    if src in ("index:discovery", "index:stale_verdicts"):
        return "internal_links"        # the link plan targets pages Google has not crawled or judged on an old verdict
    if src == "index:concentrate":
        return "prune_noindex"         # with consolidate: either takes the weakest pages under its own gates
    if src == "triage:noindex" and "301-merge" in text:
        return "consolidate"           # triage's twins are consolidate candidates (consolidate.triage_twins)
    if src == "fix" and str(r.get("key", "")).startswith("duplicate-permalinks-") and "names none of them" not in text:
        return "duplicate_draft"
    if src == "seo:template":
        return "seo_title"             # titles cut off by the brand suffix: seo_title's "truncated" reason, page by page
    return None


def _kinds_on(kind: str, auto: set) -> bool:
    if kind == "prune_noindex":
        return bool({"prune_noindex", "consolidate"} & auto)
    return kind in auto


# ---------------- run evidence ----------------

def latest(runs: dict, step: str, domain: str) -> tuple[str, dict] | None:
    got = sorted(runs.get((step, domain)) or [], key=lambda x: x[0])
    return got[-1] if got else None


def helper_on(runs: dict, domain: str) -> bool | None:
    """Whether the AEO helper answers on the site: the fixer's last run says whether it kept modified dates,
    superseded when a newer (or same-day) `aeo helper inspect` record confirms `helper_answers: true`."""
    got = latest(runs, "fix", domain)
    hs = store.read_json(store.data("helper", f"{domain}-status.json"), None)
    if isinstance(hs, dict) and hs.get("helper_answers") is True:
        hs_day = str(hs.get("updated") or "")
        if not got or (hs_day and hs_day >= str(got[0])):
            return True
    if not got or "keep_modified" not in got[1]:
        return None
    return bool(got[1]["keep_modified"])


def _skips(res: dict, n: int = 4) -> str:
    sk = res.get("skipped") or {}
    return ", ".join(f"{k} {v}" for k, v in sorted(sk.items(), key=lambda kv: -kv[1])[:n]) if isinstance(sk, dict) else ""


def gate_watch(kind: str, runs: dict, domain: str) -> str:
    """When the engine ran this kind on the site and its safety gates passed 0 pages: the evidence (C24.A). The gates
    are never loosened here; a run that plans pages makes the row the engine's again."""
    if kind == "prune_noindex":
        parts = []
        for step in ("prune", "consolidate"):
            got = latest(runs, step, domain)
            if not got:
                return ""
            day, res = got
            if res.get("planned") or res.get("applied") or res.get("blockers") or res.get("reason") or res.get("held"):
                return ""
            parts.append(f"{step} ran {day}: 0 pages passed its gates" + (f" (skipped: {_skips(res)})" if _skips(res) else ""))
        return "; ".join(parts)
    if kind == "consolidate":
        got = latest(runs, "consolidate", domain)
        if not got:
            return ""
        day, res = got
        tw = res.get("triage_twins") or {}
        if res.get("planned") or res.get("applied") or res.get("blockers") or res.get("reason") or not tw:
            return ""
        return (f"consolidate ran {day} with triage's {tw.get('proposed', 0)} twin(s) as candidates: "
                f"{tw.get('paired', 0)} passed its similarity gates, 0 merges planned"
                + (f" (skipped: {_skips(res)})" if _skips(res) else ""))
    return ""


# meta_trim left these to a fresh description written from the page (seo_auto "truncated", C24.E), not to the owner
HANDED_TO_SEO = re.compile(r"no hand-set description|no sentence or clause end", re.I)
# meta_trim found nothing to do: the description already fits
FITS = re.compile(r"the description is already \d+ characters", re.I)


def last_fix(domain: str, kind: str) -> dict[str, dict]:
    last: dict[str, dict] = {}
    for rec in store.read_json(store.data("fixes", f"{domain}.json"), []) or []:
        if isinstance(rec, dict) and rec.get("fix") == kind and rec.get("url"):
            last[norm_url(rec["url"])] = rec
    return last


def fixer_verdict(r: dict, kind: str, domain: str, urls: list[str], auto: set | frozenset = frozenset()) -> tuple[str, str]:
    """When the fixer already judged every page of the row for this kind and left each one (a verdict, not a
    deferral): (executor, evidence) (C24.A). meta_trim: a description that already fits is no ask ("info"); one with
    no hand-set text or no clause end to cut at goes to seo_description where that kind is on ("auto"). ("", "")
    when the row's pages are not all judged."""
    if kind not in ("meta_trim", "internal_404", "internal_redirect") or not urls:
        return "", ""
    last = last_fix(domain, kind)
    got = [last.get(norm_url(u)) for u in urls]
    if not all(got) or not all(g.get("result") in VERDICT_RESULTS for g in got):
        return "", ""
    details = [str(g.get("detail") or "") for g in got]
    why = "; ".join(dict.fromkeys(d[:90] for d in details))
    head = f"the fixer's {kind} judged its {len(got)} page(s) ({got[0].get('date')})"
    if kind == "meta_trim" and all(FITS.search(d) for d in details):
        return "info", f"{head}: {why}"
    if kind == "meta_trim" and all(FITS.search(d) or HANDED_TO_SEO.search(d) for d in details) and "seo_description" in auto:
        return "auto", f"{head}; seo_description writes the ones it could not cut from the page's own words: {why}"
    if kind != "meta_trim":
        return "info", f"{head} and left them: {why}"
    return "", ""


def noindex_handled(domain: str) -> str:
    """The noindexed-post population needs no owner decision when triage found none worth lifting: its twins go to
    consolidate and the rest stay noindexed (C24.D). The evidence, or ""."""
    t = store.read_json(store.data("triage", f"{domain}.json"), {}) or {}
    g = ((t.get("noindex_review") or {}).get("groups") or {}) if isinstance(t, dict) else {}
    if not g or (g.get("lift_noindex") or {}).get("count", 1):
        return ""
    return (f"triage {((t.get('noindex_review') or {}).get('checked'))}: no post worth lifting; "
            f"{(g.get('merge_301') or {}).get('count', 0)} twin(s) go to consolidate as candidates, "
            f"{(g.get('gone_410') or {}).get('count', 0)} stay noindexed (no action): watched")


def trust_listed(r: dict, sx) -> int | None:
    """v27 (C38.E): the id of the open pages:trust_noindex row (C36.D) that lists this row's page, else None. That row
    asks the owner whether the page is indexed; a triage review of the same noindexed page asks it a second time.
    The site's open trust rows are read once per SiteData."""
    from .priority import row_urls
    cache = getattr(sx, "_trust_urls", None)
    if cache is None:
        cache = {}
        for t in store.open_actions(sx.site.domain):
            if t.get("source") == "pages:trust_noindex" and not t.get("grouped_into"):
                cache.update({norm_url(str(u)): t["id"] for u in t.get("urls") or [] if u})
        try:
            sx._trust_urls = cache
        except AttributeError:
            pass
    urls, _ = row_urls(r, sx.site)
    return next((cache[norm_url(u)] for u in urls if norm_url(u) in cache), None)


# ---------------- route ----------------

def route(r: dict, sx) -> tuple[str, str]:
    """(executor, why) for one open row: auto, info or owner (module docstring). `sx`: priority.SiteData."""
    from .priority import row_urls
    src, text = str(r.get("source", "")), str(r.get("action", ""))
    domain = sx.site.domain
    if src in INFO_SOURCES:
        return "info", INFO_SOURCES[src]
    if src == "pages:trust_noindex":     # v25 (C36.D)
        return "owner", ("noindexed by another writer: whether about, author and policy pages are indexed is the "
                         "owner's call; this engine never changes another writer's robots setting (read-only check)")
    if src == "triage:suppressed-historical" and (tid := trust_listed(r, sx)):
        return "info", (f"the same decision is asked in #{tid} (pages:trust_noindex): whether this page about the site is "
                        "indexed is the owner's call there; triage re-evaluates the page on its next run")
    if content_ask(r) and (why := index_first(domain)):
        return "info", why
    if src == "quality" and text.lower().startswith("stop bulk date changes"):
        return "info", "the engine never moves dates; it records each bulk change and the clicks on those posts: watched"
    if src == "index:noindex_live" and noindex_handled(domain):
        return "info", noindex_handled(domain)
    if src == "triage:noindex" and "410 them, or keep them noindexed" in text:
        return "info", ("these posts are already noindexed and out of the sitemap: keeping them so costs nothing; 410 is "
                        "optional and never automatic (triage is report-only)")
    if src == "monetization" and text.startswith("check the affiliate links still work"):
        return "auto", "the engine checks these affiliate links itself (monetize.link_liveness, read-only)"
    if src == "monetization" and text.startswith("GA4 records 0 outbound clicks"):
        return "info", "the GA4 Admin API could not read the Outbound clicks setting: watched, never asked"
    if src == "monetization" and text.startswith("check GA4 Admin"):
        return "auto", "the engine reads the setting through the GA4 Admin API (monetize.outbound_clicks_setting, read-only)"
    if src == "lost-citation alert" and "still answers the question AI assistants sent readers for" in text:
        if NOT_JUDGED in str(r.get("evidence") or ""):     # a bot wall: the engine could not look, a person must
            return "owner", "the engine could not judge the page from its runner (bot wall or no answer)"
        return "auto", "the engine checks the page itself (lost_citation.page_check: status, indexability, AI crawler access)"
    if src == "refresh" and text.startswith("Paste the approved SEO fields"):
        why = str(r.get("evidence") or "").partition("not written by the engine: ")[2]
        if why:                      # grounding or the live fields refused it: a person decides (C24.G)
            return "owner", f"not written by the engine: {why[:200]}"
        ref = latest(sx.runs, "refresh", domain)
        if sx.site.wordpress and sx.fixer_ready and ref and ref[1].get("helper_seo_meta") is True:
            return "auto", (f"the refresh step writes them through the helper (seo_meta on, refresh run of {ref[0]}) when "
                            "each field is grounded in the page (refresh.grounded_seo_meta: no new facts, never over a "
                            "hand-set field)")
        return "owner", "the helper's seo_meta is not known to be on for an applying refresh run"
    kind = kind_of(r)
    if not kind:
        return "owner", ""
    urls, _ = row_urls(r, sx.site)
    if _kinds_on(kind, sx.auto) and sx.fixer_ready and kind in SEO_AUTO_KINDS:
        taken = seo_takes(sx, kind)
        mine = [u for u in urls if norm_url(u) in taken]
        if urls and len(mine) == len(urls):
            return "auto", f"auto_fix {kind}: its gates take every page of the row ({len(mine)})"
        return "owner", seo_left_text(sx, kind, urls, mine)
    if _kinds_on(kind, sx.auto) and sx.fixer_ready:
        why = gate_watch(kind, sx.runs, domain)
        if why:
            return "info", why
        if kind in WRITABLE_CHECKED:
            # v26 (C37.F): the site-wide hold of the writer's gate (churn.defer) counts for a row naming no page too
            # (the links-plan row): the fixer skips the whole kind while it holds
            from . import churn
            if wait := churn.defer(domain, sx.day, kind):
                return "info", f"auto_fix {kind} leaves this row: {wait[:220]}"
        if urls and kind in WRITABLE_CHECKED:     # v25: the writer's own gate refuses every page of the row today
            from .allocation import writable
            refused = [w for u in urls if (w := writable(domain, kind, u, sx.day, target=u if kind == "internal_links" else None))]
            if len(refused) == len(urls):
                return "info", f"auto_fix {kind} leaves this row: {refused[0][:220]}"
        ex, why = fixer_verdict(r, kind, domain, urls, sx.auto)
        return (ex, why) if ex else ("auto", f"auto_fix {kind} on this site")
    if kind in HELPER_KINDS and sx.site.wordpress and helper_on(sx.runs, domain) is False:
        return "owner", f"helper: {kind} needs the AEO helper on this site"
    return "owner", ""


SEO_AUTO_KINDS = ("seo_title", "seo_description")
WRITABLE_CHECKED = ("internal_links", "internal_redirect", "faq_schema", "meta_trim")     # kinds experiment/churn gate
NOT_JUDGED = "not judged from this runner"


def seo_left_text(sx, kind: str, urls: list[str], mine: list[str]) -> str:
    """The route of a row seo_auto does not take whole (v15, C25.3): how many pages it takes and, for the rest, the
    real gate per page from seo_auto.candidates (counted, most first), so the row says what keeps each page the
    owner's."""
    from collections import Counter
    from .modules.seo_auto import LEFT_WHY
    left = seo_takes(sx, kind, explain=True)
    rest = Counter(left.get(norm_url(u), "not_in_audit") for u in urls if u not in mine)
    parts = [f"{n} {LEFT_WHY.get(g, g)}" for g, n in rest.most_common()]
    return (f"{kind} takes {len(mine)} of {len(urls)} page(s) (a missing or cut-off field on a page Google shows or has "
            f"indexed); the rest: " + "; ".join(parts) if parts else f"{kind} takes {len(mine)} of {len(urls)} page(s)")


def seo_takes(sx, kind: str, explain: bool = False):
    """norm_urls seo_auto would act on for `kind` today: its own candidate gates (seo_auto.candidates with the kind's
    reasons; during a Google update hold only HOLD_SAFE ones), computed once per site and kind. Data only. With
    `explain`: {norm_url: LEFT_WHY key} for the audited pages it leaves out."""
    cache = sx.__dict__.setdefault("_seo_takes", {})
    whys = sx.__dict__.setdefault("_seo_left", {})
    if kind not in cache:
        try:
            from .modules import seo_auto
            reasons = tuple(seo_auto.kind_reasons(sx.cfg, kind))
            if sx.hold:
                reasons = tuple(x for x in reasons if x in seo_auto.HOLD_SAFE)
            why: dict = {}
            cands, _ = seo_auto.candidates(sx.site, sx.day, [kind], {kind: reasons}, why=why) if reasons else ([], {})
            whys[kind] = {k: g for (kd, k), g in why.items() if kd == kind}
            # v25 (C36.F/E/C): the writer's own gate (holdout, churn, one kind per page, page state) decides too, so no
            # row is "auto" that seo_auto always refuses
            from .allocation import writable
            cache[kind] = set()
            for c in cands:
                if kind not in (c.get("reasons") or {}):
                    continue
                if writable(sx.site.domain, kind, c["url"], sx.day, c["reasons"][kind]):
                    whys[kind][norm_url(c["url"])] = "engine_gate"
                else:
                    cache[kind].add(norm_url(c["url"]))
        except Exception:          # data missing or unreadable: nothing is known to be the engine's
            cache[kind], whys[kind] = set(), {}
    return whys.get(kind, {}) if explain else cache[kind]


# ---------------- groups ----------------

def group_of(r: dict) -> str | None:
    """The per-site group an open owner row belongs to (C24.H), or None."""
    src, text = str(r.get("source", "")), str(r.get("action", ""))
    if src == "quality" and text.lower().startswith("stop bulk date changes"):
        return "bulk-dates"
    if r.get("executor") != "owner" or src.startswith("group:"):
        return None
    if src == "entity audit" and text.startswith("canonical facts missing"):
        return "entity-facts"       # facts only the owner has: one ask for every site (v15)
    if src == "revenue" and text.startswith("GA4 records no revenue"):
        return "revenue-tracking"   # GA4 settings only the owner can change: one ask for every site (v18)
    content = src.startswith(CONTENT_SOURCES) or (src in ("refresh", "updates") and bool(FIRST_HAND.search(text)))
    if r.get("held") and not content:     # a held content row still belongs to the site's backlog (it stays held)
        return None
    if str(r.get("route") or "").startswith("helper:"):
        return "helper"
    if src.startswith("monetization"):
        return "monetization"
    if content:
        return "content"
    if src in NOINDEX_SOURCES or (src == "triage:noindex" and text.startswith("lift noindex")):
        return "noindex"
    if low_value(r):
        return "low-value"
    return None


def low_value(r: dict) -> bool:
    """An owner row with nothing to rank it by (v18, C27.J): P3 or P4, no value (no estimate the data supports) and no
    blocker. One per-site group row holds them; members stay open and are never decided by the engine."""
    return (str(r.get("priority") or "") in ("P3", "P4") and r.get("value") is None and not r.get("blocker")
            and r.get("executor") == "owner")


def _lead_text(name: str, site: str, members: list[dict]) -> str:
    if name == "noindex":
        lift = next((m for m in members if str(m.get("action", "")).startswith("lift noindex")), None)
        base = next((m for m in members if m.get("source") == "index:noindex_live"), None)
        first = lift or base or members[0]
        return f"{first['action']} (one ask for the noindexed-post population; {len(members)} rows merged)"
    if name == "helper":
        hs = store.read_json(store.data("helper", f"{site}-status.json"), {}) or {}
        if isinstance(hs, dict) and hs.get("root_cause") and not hs.get("helper_answers"):
            # the confirmed cause, from `aeo helper inspect/probe` (v17, C26.D): one blocked row, not an install ask
            return f"Blocked on {site}: {hs['root_cause']}. {len(members)} engine fixes wait for it"
    sites = sorted({str(m.get("site")) for m in members})
    return GROUP_TEXT[name].format(n=len(sites) if name in CROSS_SITE else len(members), site=site)


def _evidence(members: list[dict]) -> str:
    return " | ".join(f"#{m['id']} {str(m.get('action', ''))[:110]}" + (f" [{str(m.get('evidence'))[:80]}]" if m.get("evidence") else "")
                      for m in members)[:1800]


def member_view(m: dict) -> dict:
    return {k: m.get(k) for k in ("id", "site", "action", "source", "link", "priority", "value", "unit", "confidence",
                                   "executor", "evidence", "prepared")}


def regroup(rows: list[dict], owner: str, day: date, scope: set[str] | None = None) -> dict:
    """Write the group rows and the members' `grouped_into` on `rows` in place (module docstring), for the sites in
    `scope` (all when None; a watch group spans every site whatever the scope). Returns counts."""
    from .priority import sort_key
    day_s = str(day)
    inside = (lambda d: True) if scope is None else (lambda d: d in scope)   # noqa: E731
    want: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        if r.get("status") == "done":
            continue
        g = group_of(r)
        if g and (g in CROSS_SITE or inside(str(r.get("site")))):
            site = "*" if g in CROSS_SITE else str(r.get("site"))
            want.setdefault((g, site), []).append(r)
    leads = {}
    for r in rows:
        name = str(r.get("source", ""))[6:]
        if r.get("status") != "done" and str(r.get("source", "")).startswith("group:"):
            if name in CROSS_SITE:
                leads[(name, "*")] = r
            elif inside(str(r.get("site"))):
                leads[(name, str(r.get("site")))] = r
    next_id = max([int(r.get("id") or 0) for r in rows] or [0]) + 1
    out = {"groups": 0, "grouped": 0, "dissolved": 0}
    grouped_ids: set[int] = set()
    for (name, site), members in sorted(want.items()):
        if len(members) < GROUP_MIN.get(name, 2):
            continue
        members.sort(key=lambda m: (sort_key(m), m.get("id", 0)))
        best = members[0]
        lead = leads.pop((name, site), None)
        lead_site = str(best.get("site")) if site == "*" else site
        text = _lead_text(name, lead_site, members)
        if lead is None:
            lead = {"id": next_id, "site": lead_site, "action": text, "source": f"group:{name}", "owner": owner,
                    "status": "open", "added": day_s, "done": "", "link": "", "evidence": "", "impact": 0.0,
                    "key": f"group {name}", "last_seen": day_s}
            next_id += 1
            rows.append(lead)
        store.refresh_row(lead, day_s, action=text, evidence=_evidence(members))
        lead["last_seen"] = max(str(lead.get("last_seen") or ""), day_s)
        lead["members"] = [m["id"] for m in members]
        since = lead.get("member_since") if isinstance(lead.get("member_since"), dict) else {}
        lead["member_since"] = {str(m["id"]): since.get(str(m["id"]), day_s) for m in members}   # what a decision saw
        lead["member_rows"] = [member_view(m) for m in members]
        preps = list(dict.fromkeys(str(m["prepared"]) for m in members if m.get("prepared")))
        if preps:
            lead["prepared"] = preps[0]
        # v19 (C28.E): every member's own findings, not only the first member's (group:entity-facts held 9 sites'
        # reports and showed gearuptofit's alone)
        if len(preps) > 1:
            lead["prepared_all"] = preps
        else:
            lead.pop("prepared_all", None)
        watch = name in WATCH_GROUPS
        lead.update({k: best.get(k) for k in ("priority", "value", "unit", "confidence")},
                    basis=(f"best of {len(members)} members: #{best['id']} " + str(best.get("basis") or ""))[:300],
                    executor="info" if watch else "owner", owner="watch" if watch else owner,
                    route=f"group of {len(members)} rows: {', '.join('#' + str(m['id']) for m in members)}")
        held = [m.get("held") for m in members]
        if all(held):                    # every member waits for a Google update: so does the group
            lead["held"] = held[0]
        else:
            lead.pop("held", None)
        for m in members:
            m["grouped_into"], m["owner"] = lead["id"], "grouped"
            grouped_ids.add(id(m))
        out["groups"] += 1
        out["grouped"] += len(members)
    for (name, site), lead in leads.items():         # fewer than two open members left: the group dissolves
        lead["status"], lead["done"] = "done", day_s
        lead["evidence"] = (str(lead.get("evidence") or "") + f" · done: group dissolved on {day_s} (fewer than 2 open members)").strip(" ·")
        out["dissolved"] += 1
    for r in rows:
        if r.get("grouped_into") and id(r) not in grouped_ids and (inside(str(r.get("site"))) or group_of(r) in CROSS_SITE):
            r.pop("grouped_into", None)
            if r.get("owner") == "grouped":
                r["owner"] = owner
    return out


# ---------------- stale rows ----------------

def close_stale(site, day: date, runs: dict, fixer_ready: bool) -> int:
    """Close rows the data shows are finished (module docstring). Returns how many closed."""
    from .modules import crawler, publish_index
    domain = site.domain
    n = 0
    ref = latest(runs, "refresh", domain)
    for r in store.open_actions(domain):
        if r.get("source") == "refresh" and str(r.get("action", "")).startswith("Add the WP_AUTH_"):
            if fixer_ready and ref and ref[1].get("waiting") == 0 and not ref[1].get("failed"):
                n += store.close_action(r["id"], day, f"the WP_AUTH secret is set (the fixer writes to the site) and the "
                                                      f"refresh run of {ref[0]} had nothing waiting for it")
    n += publish_index.reconcile_rows(site, day, log=lambda *_: None)["closed"]
    n += crawler.close_desired_drops(site, day)
    n += close_brand_spellings(site, day)
    reword_update_rows(site, day)
    return n


# the update action's wording before v14: the comparison and the page list are the engine's work (updates.site_impact)
OLD_UPDATE_ASK = "Compare the week after with the week before, list the pages and queries that dropped, self-assess them"
NEW_UPDATE_ASK = ("Self-assess the pages that dropped with Google's helpful-content questions (the engine already "
                  "compared the week after with the week before and lists the pages that lost clicks in the report)")


PAGES_NOTE = "pages that lost clicks (the engine's before/after"


def update_pages_note(pages: list[dict]) -> str:
    """The evidence line naming the pages an update cost clicks (updates.site_impact's record), top 5."""
    pages = [p for p in pages if isinstance(p, dict) and p.get("url")]
    listed = ", ".join(f"{path(p['url'])} {p.get('pre_clicks')}→{p.get('post_clicks')}" for p in pages[:5])
    return f"{PAGES_NOTE}, {len(pages)} pages): {listed}"


def reword_update_rows(site, day: date) -> int:
    """Open update rows raised before v14 asked the owner to compare the weeks and list the pages: the engine did both
    (data/google/impact/<update>/<domain>.json). They take the v14 words and the engine's page list (C24.I). No
    network. Returns how many changed."""
    n = 0
    with store.LOCK:
        rows = store.actions()
        for r in rows:
            if r.get("site") != site.domain or r.get("status") == "done" or r.get("source") != "updates":
                continue
            text = str(r.get("action") or "")
            if OLD_UPDATE_ASK not in text:
                continue
            uid = str(r.get("key") or "").removeprefix("google-update-")
            rec = store.read_json(store.data("google", "impact", uid, f"{site.domain}.json"), {}) if uid else {}
            pages = [p for p in (rec or {}).get("pages") or [] if isinstance(p, dict) and p.get("url")]
            if not pages:
                continue                 # nothing measured to point at: the row keeps its words
            ev = str(r.get("evidence") or "")
            if PAGES_NOTE not in ev:
                ev = f"{ev} · {update_pages_note(pages)}".strip(" ·")
            n += store.refresh_row(r, str(day), action=text.replace(OLD_UPDATE_ASK, NEW_UPDATE_ASK), evidence=ev)
        if n:
            store.save_actions(rows)
    return n


def close_brand_spellings(site, day: date) -> int:
    """Entity rows "set name on homepage schema to X" whose recorded conflict (data/entity) is a spelling of the
    brand (entity.same_brand, C24.C): not a conflict. The next entity run's sweep agrees."""
    from .modules.entity import same_brand
    ent = store.read_json(store.data("entity", f"{site.domain}.json"), {}) or {}
    names = [c for c in ent.get("conflicts") or [] if isinstance(c, dict) and c.get("field") == "name"]
    spelled = bool(names) and all(same_brand(str(c.get("theirs") or ""), site) for c in names)
    publisher = any(isinstance(c, dict) and c.get("field") == "publisher" for c in ent.get("conflicts") or [])
    n = 0
    for r in store.open_actions(site.domain):
        if r.get("source") != "entity audit":
            continue
        m = re.match(r'set (name|publisher) on homepage schema to "(.*)"$', str(r.get("action", "")))
        if not m:
            continue
        if m.group(1) == "name" and spelled:
            n += store.close_action(r["id"], day, "the homepage schema writes a spelling of the brand (case, spaces and "
                                                  "punctuation aside it is a sites.yaml brand name): not a conflict (v14)")
        elif m.group(1) == "publisher" and publisher:
            n += store.close_action(r["id"], day, "a Person publisher is a valid choice: reported by the entity audit as "
                                                  "a watch item, not an ask (v14)")
    return n


def path(url: str) -> str:
    return urlsplit(url).path or "/"
