"""The 90-day plan (weekly, Monday): every finding valued, discounted and ranked, the new-business-pitch-builder way.

Each gap carries a raw monthly value (organic clicks; also money when the site sets `value_per_visit`),
a stated confidence haircut and a delivery effort. Adjusted value = raw x confidence; priority = adjusted
annual value / effort weeks, so a one-week fix outranks a quarter-long project of similar size. The plan
fills three 30-day phases from the gaps that actually scored, never from a template.

Honest arithmetic, from the skill:
  - raw and adjusted values are both kept; only adjusted ones are summed
  - findings on the same page overlap (a CTR rewrite and a page-1 push lift the same clicks), so the
    headline counts only the largest adjusted value per page; site-wide items are listed, never added
  - clicks, AI visibility and revenue are different units and are never added together
  - every value is an estimate against a CTR curve, not a forecast
"""
from __future__ import annotations

import re
from collections import defaultdict
from urllib.parse import urlsplit

from datetime import date
from statistics import median

from .. import priority, store
from ..config import Site, exact_key, norm_url
from . import Ctx, gsc as gsc_mod, opportunities as opp_mod, publish, revenue, updates
from .triage import queue as triage_queue

# confidence haircut and effort (weeks) per gap type: the engine's opinion, stated openly
PROFILES = {
    "index_technical":   (0.60, 1, "Indexation"),
    "index_utility":     (0.50, 1, "Indexation"),
    "sitemap":           (0.50, 1, "Indexation"),
    "ctr_opportunity":   (0.50, 1, "Search snippets"),
    "template":          (0.50, 1, "Search snippets"),
    "links":             (0.35, 1, "Internal links"),
    "declining_page":    (0.40, 2, "Content refresh"),
    "decay":             (0.40, 2, "Content refresh"),
    "rising_query":      (0.35, 2, "Rankings"),
    "striking":          (0.35, 2, "Rankings"),
    "index_discovery":   (0.30, 2, "Indexation"),
    "cannibalization":   (0.40, 3, "Consolidation"),
    "index_quality":     (0.25, 4, "Indexation"),
    "page1_opportunity": (0.30, 4, "Rankings"),
    "gap":               (0.25, 4, "New content"),
    "index_concentrate": (0.30, 4, "Indexation"),
    "bing_index":        (0.50, 1, "Indexation"),
    "url_triage":        (0.50, 1, "Indexation"),
}
WORKSTREAMS = {
    "Indexation": "Fix technical rejections, keep sitemaps to indexable content, and link not-indexed pages from indexed ones",
    "Search snippets": "Rewrite titles and descriptions where the position earns more clicks than the page gets",
    "Internal links": "Add contextual links from strong pages to pages that need crawl and ranking help",
    "Content refresh": "Refresh pages that lost clicks: facts, dates, answer-first intro, internal links",
    "Rankings": "Expand near-page-1 pages with what the top results have and they lack",
    "Consolidation": "One URL per query: merge split pages and redirect the rest",
    "New content": "Publish answer pages for questions with demand and no page",
}
PHASES = (("Days 1-30: stop the leaks", "Fixes that need no new content and pay back fastest."),
          ("Days 31-60: convert what already ranks", "Refreshes, consolidation and pages Google knows but skips."),
          ("Days 61-90: compound", "Slower work started now so it lands in months 4 to 6."))
MONTH = 30 / 28
# impact.py's change types whose observed, unconfounded lifts speak for a gap type (impact by_type "lifts")
OBSERVED = {
    "ctr_opportunity": ("fix:seo_meta", "edit:title", "edit:meta", "action:gsc:ctr_opportunity"),
    "template": ("fix:seo_meta", "edit:title"),
    "links": ("fix:internal_links", "action:links"),
    "declining_page": ("fix:refresh", "action:gsc:declining_page"),
    "decay": ("fix:refresh", "action:seo:decay"),
    "striking": ("action:seo:striking", "fix:answer_box"),
    "page1_opportunity": ("action:gsc:page1_opportunity",),
    "rising_query": ("action:gsc:rising_query",),
    "cannibalization": ("action:gsc:cannibalization",),
}
MIN_OBSERVED = 5        # measured changes before the observed lift moves a confidence


def gap(kind: str, title: str, page: str, est_clicks_28d: float, evidence: str, owner: str, value_per_visit: float | None,
        action_key: str = "", confidence: tuple[float, str] | None = None, text_key: str = "") -> dict:
    """One valued gap. `action_key` is the key of the tracker action the finding raised (priority.apply joins on it;
    `text_key`, the key of its action text when that differs from the title, finds a row raised before the stable
    key); `confidence` (value, basis) replaces the profile's haircut when observed results moved it."""
    conf, effort, area = PROFILES[kind]
    if confidence:
        conf = confidence[0]
    raw = max(est_clicks_28d, 0.0) * MONTH
    adj = raw * conf
    g = {"type": kind, "area": area, "title": title, "page": page, "evidence": evidence, "owner": owner,
         "raw_monthly_clicks": round(raw, 1), "est_clicks_28d": round(max(est_clicks_28d, 0.0), 1), "confidence": conf,
         "adjusted_monthly_clicks": round(adj, 1), "effort_weeks": effort, "score": round(adj * 12 / effort, 2)}
    if action_key:
        g["action_key"] = action_key
    if text_key:
        g["text_key"] = text_key
    if confidence:
        g["confidence_basis"] = confidence[1]
    if value_per_visit is not None:
        g["adjusted_monthly_value"] = round(adj * value_per_visit, 2)
        g["value_per_visit"] = value_per_visit
        g["revenue_score"] = round(adj * value_per_visit * 12 / effort, 2)
    return g


def observed_confidence(domain: str) -> dict[str, tuple[float, str]]:
    """Gap type -> (confidence, basis) blended toward the observed success rate (the share of lifts above 0) of the
    site's measured, unconfounded changes of the matching kinds (data/impact/<domain>.json), once there are
    MIN_OBSERVED of them. A confidence is a probability, so it moves toward how often such a change worked, never toward
    the size of a lift. The weight of the observation grows with n: n / (n + 10). The profile's haircut stands until then."""
    by_type = (store.read_json(store.data("impact", f"{domain}.json"), {}) or {}).get("by_type") or {}
    out = {}
    for kind, types in OBSERVED.items():
        lifts = [x for t in types for x in (by_type.get(t) or {}).get("lifts") or [] if isinstance(x, (int, float))]
        if len(lifts) < MIN_OBSERVED:
            continue
        prior, n, m = PROFILES[kind][0], len(lifts), median(lifts)
        wins = sum(1 for x in lifts if x > 0)
        w = n / (n + 10)
        conf = round(min(max(prior * (1 - w) + (wins / n) * w, 0.05), 0.9), 2)
        out[kind] = (conf, f"confidence {prior:.0%} → {conf:.0%}: {wins} of {n} measured changes lifted clicks "
                           f"(median lift {m:+.0%})")
    return out


def gather(site: Site, owner: str = "owner", day: date | None = None) -> list[dict]:
    """Every valued finding of the site as a plan gap. `owner` is the site owner (ctx.owner): the work only they can
    decide, such as a new page, is theirs here as in the module that raised it. Each gap carries the key of the
    action its finding raised (`action_key`). Monitor-only declines are not work and are left out; declines and rising
    queries are left out while a Google update hold is on for the site (updates.evaluation_hold on `day`)."""
    d = site.domain
    vv = revenue.value_per_visit(site)   # owner_set (sites.yaml) wins; a measured GA4 value only for the current GSC window
    v = vv["value"] if vv else None
    seen = observed_confidence(d)
    out = []
    held_now = updates.evaluation_hold(day, d)[0] if day else False
    g = store.read_json(store.data("gsc", f"{d}.json"), {}) or {}
    for it in g.get("items", []):
        if it.get("held") or (held_now and it.get("type") in gsc_mod.HELD_TYPES):
            continue   # held for a core or spam update: judged once the update has settled, not valued now
        if gsc_mod.monitor_only(it):
            continue   # "monitor; no on-page fix indicated": worth 0, not a plan item
        out.append(gap(it["type"], it["action"], it.get("page", ""), it["est_clicks"], it.get("evidence", ""), "agent", v,
                       gsc_mod.item_key(it), seen.get(it["type"])))
    idx = store.read_json(store.data("indexation", f"{d}.json"), {}) or {}
    kinds = {"technical": "index_technical", "concentrate": "index_concentrate", "discovery": "index_discovery",
             "sitemap_errors": "sitemap", "sitemap_bloat": "sitemap", "utility_in_sitemap": "index_utility", "noindex_in_sitemap": "sitemap",
             "stale_verdicts": "index_discovery"}
    for f in idx.get("findings", []):
        out.append(gap(kinds.get(f["key"], "index_discovery"), f["action"], "", f["est_clicks"],
                       f"{idx.get('indexed')}/{idx.get('total')} indexed · value {idx.get('value_basis', '')}", f["owner"], v,
                       f"index-{f['key']}"))
    for p in idx.get("pages", []):
        text = f"{p['action']}: {urlsplit(p['url']).path}"
        if p["bucket"] == "technical" and "noindex" not in p.get("coverage", "").lower():
            out.append(gap("index_technical", text, p["url"], p["est_clicks"], p["reason"], p["owner"], v, store._key(text)))
        elif p["bucket"] == "crawled" and p["est_clicks"] > 0:
            out.append(gap("index_quality", text, p["url"], p["est_clicks"], p["reason"], p["owner"], v, store._key(text)))
    bg = store.read_json(store.data("bing", f"{d}.json"), {}) or {}
    for f in bg.get("findings", []):   # Bing reports counts, not clicks: listed, never valued
        out.append(gap("bing_index", f["action"], "", 0.0, f"{f['evidence']}; not valued in clicks", f["owner"], v, f"bing-{f['key']}"))
    tr = store.read_json(store.data("triage", f"{d}.json"), {}) or {}
    for r in (triage_queue(tr) if tr.get("review") else [])[:10]:   # protects clicks it already has: listed, not valued
        out.append(gap("url_triage", f"review {urlsplit(r['url']).path or '/'} ({r['class']}): {r['review'].replace('-', ' ')}", r["url"],
                       0.0, f"{r['reason']} · {int(r.get('clicks', 0))} clicks at risk (Google + Bing); not valued as a gain", "owner", v,
                       f"triage-{exact_key(r['url'])}"))
    links = store.read_json(store.data("links", f"{d}.json"), {}) or {}
    for s in links.get("suggestions", []):
        src = s["sources"][0]["url"] if s.get("sources") else ""
        out.append(gap("links", f"link {urlsplit(s['target']).path} from {urlsplit(src).path}", s["target"], s["est_clicks"], s["reason"],
                       "agent", v, "links-plan", seen.get("links")))
    opp = store.read_json(store.data("opportunities", f"{d}.json"), {}) or {}
    for it in opp.get("items", []):
        if it.get("type") in ("striking", "gap", "decay"):
            who = owner if it["type"] == "gap" else "agent"          # a new page is owner-gated (opportunities.py)
            out.append(gap(it["type"], it["action"], it.get("page", ""), it.get("impact") or 0, f"{int(it.get('impressions', 0))} impr.", who, v,
                           opp_mod.item_key(it), seen.get(it["type"]), store._key(opp_mod.action_text(it))))
        elif it.get("type") == "template":   # real fix, but no click estimate the data supports
            out.append(gap("template", it["action"], "", 0.0, "sitewide title template; not valued in clicks", owner, v, opp_mod.item_key(it)))
    if vv:
        for x in out:
            x["value_basis"], x["currency"] = vv.get("source"), vv.get("currency")
    out.sort(key=lambda x: -x["score"])
    return out


def headline(gaps: list[dict]) -> dict:
    """Non-overlapping total: the largest adjusted value per page; site-wide items are never added."""
    per_page: dict[str, float] = defaultdict(float)
    for x in gaps:
        if x["page"]:
            k = norm_url(x["page"])
            per_page[k] = max(per_page[k], x["adjusted_monthly_clicks"])
    return {"adjusted_monthly_clicks": round(sum(per_page.values()), 1), "pages": len(per_page),
            "site_wide_items": sum(1 for x in gaps if not x["page"])}


def build_plan(gaps: list[dict], per_phase: int = 6) -> list[dict]:
    phases = [{"title": t, "focus": f, "workstreams": [], "items": []} for t, f in PHASES]
    seen_area = set()
    for x in gaps:
        i = 0 if x["effort_weeks"] <= 1 else (1 if x["effort_weeks"] <= 3 else 2)
        if len(phases[i]["items"]) < per_phase:
            phases[i]["items"].append(x)
        if x["area"] not in seen_area:
            seen_area.add(x["area"])
            phases[i]["workstreams"].append({"workstream": WORKSTREAMS[x["area"]], "driver": x["title"], "area": x["area"]})
            if i == 2:
                phases[0]["workstreams"].append({"workstream": f"Scope and baseline the {x['area'].lower()} work so month 3 starts from evidence",
                                                 "driver": x["title"], "area": x["area"]})
    return phases


AI_WORK = re.compile(r"\b(?:llms\.txt|faqpage|schema|json-ld|gptbot|claudebot|perplexitybot|crawlers?|ai (?:answers?|engines?|crawlers?)|"
                     r"answer[- ]first|quick answer|cited|citations?|entity|brand|reddit|panel|comparison|listicle|profiles?)\b", re.I)


def other_streams(site: Site) -> dict:
    """Work the plan cannot value in clicks, ranked by priority then value (priority.sort_key) and never converted: AI
    visibility, monetization, and search hygiene (titles, noindex, sitemaps) that has no click estimate. Monitor-only
    and update-held rows are left out."""
    acts = [a for a in store.open_actions(site.domain) if priority.doable(a)]
    money = [a for a in acts if a["source"].startswith("monetization")]
    rest = [a for a in acts if not a["source"].startswith(("monetization", "seo:", "gsc:", "index:", "links"))]
    # classify a publish-to-index row by its fix, not by the example URL after "e.g."
    kind = lambda a: re.split(r",? e\.g\. ", a["action"], maxsplit=1)[0]
    ai = [a for a in rest if a["source"] != "publish-to-index" or AI_WORK.search(kind(a))]
    hygiene = [a for a in rest if a not in ai]
    pick = lambda rows: [{"id": a["id"], "action": a["action"], "owner": a["owner"], "priority": a.get("priority"), "value": a.get("value"),
                          "unit": a.get("unit")} for a in sorted(rows, key=priority.sort_key)[:3]]
    return {"ai_visibility": pick(ai), "monetization": pick(money), "search_hygiene": pick(hygiene)}


def markdown(site: Site, res: dict) -> str:
    h = res["headline"]
    cur = f" {res['currency']}" if res.get("currency") else ""
    money = (f" (≈ {res['headline_value']:.0f}{cur} a month at {res['value_per_visit']}{cur} per visit, {res.get('value_basis')})"
             if res.get("headline_value") is not None else "")
    out = [f"Non-overlapping estimate: **+{h['adjusted_monthly_clicks']:.0f} organic clicks a month** across {h['pages']} pages after confidence "
           f"haircuts{money}. Arithmetic against a CTR curve, not a forecast.", ""]
    for ph in res["phases"]:
        out.append(f"**{ph['title']}** · {ph['focus']}")
        for w in ph["workstreams"]:
            out.append(f"- {w['workstream']} (driver: {w['driver'][:110]})")
        for x in ph["items"][:4]:
            out.append(f"  - {x['title'][:140]} · +{x['adjusted_monthly_clicks']:.0f}/mo adj. · {x['confidence']:.0%} conf. · {x['effort_weeks']}w")
        out.append("")
    for name, rows in (("AI visibility", res["other"]["ai_visibility"]), ("Monetization", res["other"]["monetization"]),
                       ("Search hygiene", res["other"].get("search_hygiene", []))):
        if rows:
            out.append(f"**{name}** (not valued in clicks)")
            out += [f"- #{r['id']} {r['owner']}: {r['action'][:140]}" + (f" · {priority.label(r)}" if r.get("priority") else "") for r in rows]
            out.append("")
    return "\n".join(out).rstrip()


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    gaps = gather(site, ctx.owner, day)
    priority.apply(ctx.cfg, day, [site], {site.domain: gaps})   # the tracker's values follow this plan before other_streams reads them
    res = {"updated": str(day), "headline": headline(gaps), "phases": build_plan(gaps), "other": other_streams(site),
           "profiles": {k: {"confidence": c, "effort_weeks": e, "area": a} for k, (c, e, a) in PROFILES.items()}, "gaps": gaps[:200]}
    vv = revenue.value_per_visit(site)
    if vv:
        res.update(value_per_visit=vv["value"], value_basis=vv.get("source"), currency=vv.get("currency"),
                   headline_value=round(res["headline"]["adjusted_monthly_clicks"] * vv["value"], 2))
    store.write_json(store.data("plan", f"{site.domain}.json"), res)
    store.set_section(site.domain, "90-day plan", markdown(site, res))
    lines = ["*Do next*"] + [f"{n}. {x['owner']}: {x['title'][:160]} · +{x['adjusted_monthly_clicks']:.0f} clicks/mo adj. · {x['effort_weeks']}w"
                             for n, x in enumerate(gaps[:3], 1)]
    if len(lines) == 1:
        lines.append("1. no valued gaps this week")
    lines.append(f"*90-day plan — {store.fmt_short(day)}* · +{res['headline']['adjusted_monthly_clicks']:.0f} organic clicks/mo est. "
                 f"(non-overlapping, after haircuts) across {res['headline']['pages']} pages")
    for ph in res["phases"]:
        lines.append(f"• {ph['title']}: {len(ph['items'])} items, {len(ph['workstreams'])} workstreams")
    lines.append(f"Plan → {ctx.link(f'data/plan/{site.domain}.json')}")
    return {"gaps": len(gaps), "headline": res["headline"], "post": publish(ctx, "plan", site, lines)}


def portfolio(cfg, day) -> dict:
    """One ranked list across every site: where the next week of work pays most."""
    rows, total = [], 0.0
    for s in cfg.sites:
        p = store.read_json(store.data("plan", f"{s.domain}.json"), {}) or {}
        total += (p.get("headline") or {}).get("adjusted_monthly_clicks", 0)
        rows += [{**g, "site": s.domain} for g in p.get("gaps", [])[:40]]
    rows.sort(key=lambda g: -g["score"])
    # Money and clicks are not interchangeable. Unknown is not zero revenue.
    # each site's value as its own plan recorded it (owner_set or measured); a different currency is never compared
    values = {}
    for s in cfg.sites:
        p = store.read_json(store.data("plan", f"{s.domain}.json"), {}) or {}
        if p.get("value_per_visit") is not None:
            values[s.domain] = p["value_per_visit"]
    money = [g for g in rows if g["site"] in values and g.get("value_per_visit") == values[g["site"]]
             and g.get("revenue_score") is not None]
    money.sort(key=lambda g: (g.get("currency") or "", -g["revenue_score"], -g["score"], g["site"], g.get("page", "")))
    out = {"updated": str(day), "adjusted_monthly_clicks": round(total, 1), "top": rows[:30],
           "revenue_top": money[:30], "value_sites": sorted(values)}
    store.write_json(store.data("plan", "portfolio.json"), out)
    return out
