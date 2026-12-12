"""Revenue per organic visit, measured in GA4 and never invented.

Reads data/search/<domain>/ga4_revenue.json (aeo/searchdata.pull_ga4_revenue: sessions and revenue per session default
channel group for exactly the Search Console window) and writes data/revenue/<domain>.json:

  status   measured     GA4 records revenue for the window; revenue_per_organic_visit = Organic Search revenue /
                        Organic Search sessions (0.0 only when the property records revenue elsewhere in the window)
           not_tracked  GA4 has no revenue or ad-revenue signal at all: reported as missing, never as 0
           owner_set    sites.yaml value_per_visit: an owner input, not a measurement; it wins for the plan
           no_ga4       no GA4 property configured
           missing      GA4 configured but no usable report (not pulled yet, no sessions at all in the window: the tag
                        or the property id is wrong, no organic sessions, or a window that does not match the Search
                        Console window: refused rather than paired)

Revenue is only what GA4 sees: purchases, subscriptions and linked ad revenue. Affiliate commissions never reach GA4
and no affiliate earnings source is connected, so on sites with affiliate links the figure is a lower bound and says
so. Different currencies and different periods are never added together.
"""
from __future__ import annotations

from datetime import date

from .. import searchdata, store
from ..config import Site
from . import Ctx, publish

ORGANIC = "Organic Search"
ATTRIBUTION = searchdata.GA4_REVENUE_ATTRIBUTION
STATUSES = ("measured", "not_tracked", "owner_set", "no_ga4", "missing")


def _gsc_window(domain: str) -> tuple[str, str] | None:
    g = (store.read_json(searchdata.folder(domain) / "meta.json", {}) or {}).get("gsc") or {}
    return (str(g["start"]), str(g["end"])) if g.get("start") and g.get("end") else None


def _monetize(domain: str) -> dict | None:
    """The monetization audit's page counts (affiliate_pages, ad_pages), or None when it has not run."""
    s = (store.read_json(store.data("monetize", f"{domain}.json"), {}) or {}).get("summary")
    return s if isinstance(s, dict) else None


def _revenue(c: dict) -> dict:
    t, p, a = float(c.get("total_revenue") or 0), float(c.get("purchase_revenue") or 0), float(c.get("ad_revenue") or 0)
    # GA4 totalRevenue = purchase + subscription + ad revenue - refunds; the remainder is kept, never dropped
    return {"total": round(t, 2), "purchase": round(p, 2), "ad": round(a, 2), "subscription_net_of_refunds": round(t - p - a, 2)}


def _sum(channels: list[dict]) -> dict:
    out = {"total_revenue": 0.0, "purchase_revenue": 0.0, "ad_revenue": 0.0}
    for c in channels:
        for k in out:
            out[k] += float(c.get(k) or 0)
    return out


def _impressions(channels: list[dict]) -> int | None:
    vals = [c.get("ad_impressions") for c in channels if c.get("ad_impressions") is not None]
    return int(sum(vals)) if vals else None


def _key_events(channels: list[dict]) -> float | None:
    """GA4 key events (conversions) over these channels; None when the report did not ask for them (an older pull or a
    property that refused the metric), never 0 for missing."""
    vals = [c.get("key_events") for c in channels if c.get("key_events") is not None]
    return round(sum(vals), 2) if vals else None


def split(out: dict, site: Site) -> dict:
    """v21 (C30.D): actual revenue, estimate, attribution confidence and what is missing, side by side. Actual is GA4's
    own revenue for organic sessions (None unless measured); estimate is only the owner's sites.yaml value_per_visit;
    attribution confidence says how far the actual figure may be credited to organic search (GA4 credits the session's
    default channel group: medium when nothing is excluded, low when it is a lower bound, None when not measured).
    Missing names each source the figure cannot see, with the secret or export that would add it."""
    o = out.get("organic") or {}
    measured = out.get("ga4_status") == "measured"
    missing = []
    if not measured:
        missing.append(f"GA4 revenue ({out.get('ga4_status') or 'missing'}: {out.get('reason') or ''})".strip())
    if "affiliate commissions" in (out.get("excludes") or []):
        missing.append("affiliate commissions: no earnings source (blocked: needs a network API secret, e.g. an Amazon "
                       "Associates or affiliate-network reporting key, or the owner's earnings export for the period)")
    if "ad revenue" in (out.get("excludes") or []):
        missing.append("ad revenue: the ad account is not linked to GA4")
    missing.append("direct sales (blocked: no Stripe secret, e.g. a restricted STRIPE_API_KEY with read access)")
    if o and o.get("key_events") is None:
        missing.append("GA4 key events (not in this pull)")
    return {"actual": {"organic_revenue": (o.get("revenue") or {}).get("total") if measured else None,
                       "organic_sessions": o.get("sessions"), "organic_key_events": o.get("key_events"),
                       "currency": out.get("currency"), "source": "GA4" if measured else None},
            "estimate": ({"value_per_visit": float(site.value_per_visit), "source": "owner input, not measured"}
                         if site.value_per_visit is not None else None),
            "attribution_confidence": (None if not measured else "low" if out.get("lower_bound") else "medium"),
            "attribution_basis": out.get("attribution_note"),
            "missing": missing}


def _event_counts(rec: dict, channel: str | None = None) -> dict | None:
    if rec.get("events") is None:
        return None
    out = {"outbound_click": 0, "affiliate_event": 0, "purchase": 0, "ad_impression": 0}
    for e in rec["events"]:
        if e.get("kind") in out and (channel is None or e.get("channel") == channel):
            out[e["kind"]] += int(e.get("count") or 0)
    return out


def _owner_value(site: Site) -> dict:
    return {"value": float(site.value_per_visit), "source": "owner_set", "label": "owner input (sites.yaml value_per_visit), not measured",
            "currency": None, "currency_note": "not stated in sites.yaml", "period": None, "lower_bound": None}


def _gap(key: str, gap: str, evidence: str, fix: str, owner: str) -> dict:
    return {"key": key, "gap": gap, "evidence": evidence, "fix": fix, "owner": owner}


def assess(site: Site, rec: dict | None, gsc_window: tuple[str, str] | None, monetize: dict | None,
           others: dict[str, str] | None = None, owner: str = "owner", affiliate_meta: dict | None = None) -> dict:
    """The revenue record for one site. `rec` is ga4_revenue.json (None when absent), `monetize` the monetization
    audit's summary, `others` {domain: currency} for the portfolio's other sites, `affiliate_meta` meta.json's
    ga4_affiliate entry (used for affiliate clicks when the revenue report has no events). Pure: no reads, no writes."""
    rec = rec or None
    others = {d: c for d, c in (others or {}).items() if c and d != site.domain}
    out = {"domain": site.domain, "status": "", "reason": "", "ga4_status": "", "attribution": ATTRIBUTION,
           "attribution_note": "revenue is credited to the default channel group of the session it happened in",
           "period": None, "currency": None, "organic": None, "all_channels": None,
           "revenue_per_organic_visit": None, "value_per_visit": None, "excludes": [], "lower_bound": None,
           "tracking_gaps": []}
    gaps = out["tracking_gaps"]
    aff_pages = (monetize or {}).get("affiliate_pages")
    ad_pages = (monetize or {}).get("ad_pages")
    period = f"{rec['start']}..{rec['end']}" if rec else ""
    no_sessions = False

    # 1. what GA4 itself says, independent of any owner input
    if not site.ga4_properties:
        ga4, why = "no_ga4", "no GA4 property in sites.yaml"
        gaps.append(_gap("no_ga4", "No GA4 property, so no revenue or organic sessions can be measured", why,
                         "Add the site's GA4 property id to ga4_properties in sites.yaml and give the service account Viewer access", owner))
    elif not rec:
        ga4, why = "missing", f"GA4 revenue report not pulled yet (data/search/{site.domain}/ga4_revenue.json)"
    elif gsc_window and (rec.get("start"), rec.get("end")) != gsc_window:
        ga4 = "missing"
        why = f"window mismatch: GA4 {period} vs Search Console {gsc_window[0]}..{gsc_window[1]}; refused to pair them"
        gaps.append(_gap("window_mismatch", "GA4 revenue and Search Console cover different periods", why,
                         "Re-run `python -m aeo pull`: the GA4 revenue report is re-read for the Search Console window", "agent"))
    else:
        channels = rec.get("channels") or []
        tot = _sum(channels)
        impressions = _impressions(channels)
        tracked = any(abs(v) > 0 for v in tot.values())
        org = next((c for c in channels if c.get("channel") == ORGANIC), None)
        org_sessions = int((org or {}).get("sessions") or 0)
        out["period"] = {"start": rec["start"], "end": rec["end"], "aligned_with": rec.get("aligned_with"),
                         "days": (date.fromisoformat(rec["end"]) - date.fromisoformat(rec["start"])).days + 1}
        out["currency"] = rec.get("currency")
        out["source"] = {"kind": "ga4", "property": rec.get("property"), "pulled": rec.get("pulled"), "time_zone": rec.get("time_zone")}
        all_sessions = sum(int(c.get("sessions") or 0) for c in channels)
        if all_sessions <= 0:
            # no channel rows (or only 0-session rows): the tag or the property id is wrong, not the revenue tracking.
            # Every zero in this report is missing data, so no revenue, ad or click gap is read from it (one cause, once)
            no_sessions = True
            ga4, why = "missing", f"GA4 recorded no sessions in {period}"
            gaps.append(_gap("ga4_no_sessions", "GA4 recorded no sessions, so organic sessions and revenue per visit are missing",
                             f"property {rec.get('property')}: {len(channels)} channel rows, 0 sessions, {period}",
                             f"Check that the site's pages carry the GA4 tag of property {rec.get('property')} (GA4 Admin > Data streams) "
                             "and that ga4_properties in sites.yaml names that property, then run `python -m aeo pull`", owner))
        else:
            out["all_channels"] = {"sessions": all_sessions, "revenue": _revenue(tot) if tracked else None, "ad_impressions": impressions,
                                   "key_events": _key_events(channels)}
            out["organic"] = {"channel": ORGANIC, "sessions": org_sessions,
                              "revenue": _revenue(org or {}) if tracked else None,
                              "ad_impressions": (org or {}).get("ad_impressions"),
                              "key_events": _key_events([org]) if org else None}
            if not tracked:
                ga4, why = "not_tracked", f"GA4 recorded no revenue of any kind in any channel, {period}"
                evid = f"0 revenue, purchases and ad revenue in every channel; {impressions if impressions is not None else 'unknown'} ad impressions"
                gaps.append(_gap("no_revenue_tracking", "GA4 records no revenue: revenue per visit is missing, not zero", evid,
                                 "Link AdSense or Ad Manager in GA4 (Admin > Product links), or send purchase / ad_impression events with value and currency", owner))
            elif org_sessions <= 0:
                ga4, why = "missing", f"no {ORGANIC} sessions in GA4, {period}"
            else:
                ga4, why = "measured", f"GA4 {ORGANIC} revenue / {ORGANIC} sessions, {period}"
                out["revenue_per_organic_visit"] = round(out["organic"]["revenue"]["total"] / org_sessions, 6)
                if not out["currency"]:
                    gaps.append(_gap("currency_unknown", "GA4 returned revenue without a currency code", f"property {rec.get('property')}",
                                     "Set the reporting currency in GA4 (Admin > Property details)", owner))
            if ad_pages and not tot["ad_revenue"]:
                evid = (f"{ad_pages} pages carry ad code; GA4 ad revenue 0 and "
                        f"{impressions if impressions is not None else 'no'} ad impressions, {period}")
                gaps.append(_gap("no_ad_revenue_link", "Ads are on the site but no ad revenue reaches GA4", evid,
                                 "Link the ad account to GA4 (AdSense / Ad Manager product link) or send ad_impression events with value", owner))
                out["excludes"].append("ad revenue")
            ev = _event_counts(rec)
            if aff_pages and ev is not None and not (ev["outbound_click"] or ev["affiliate_event"]):
                gaps.append(_gap("no_affiliate_click_events", "Affiliate clicks are not measured",
                                 f"{aff_pages} pages carry affiliate links; GA4 recorded 0 outbound clicks and 0 affiliate events, {period}",
                                 "Turn on Enhanced measurement > Outbound clicks in GA4, or send an affiliate_click event from the links", owner))
        if out["currency"] and others:
            differ = sorted(d for d, c in others.items() if c != out["currency"])
            if differ:
                gaps.append(_gap("currency_mismatch", f"This property reports {out['currency']}; other sites report "
                                 f"{', '.join(sorted({others[d] for d in differ}))}",
                                 f"{len(differ)} sites differ: {', '.join(differ[:4])}",
                                 "Totals are kept per currency; set one reporting currency across the GA4 properties to compare sites", owner))
    # affiliate clicks from the older affiliate report when the revenue report has no events
    if site.ga4_properties and aff_pages and not no_sessions and not any(g["key"] == "no_affiliate_click_events" for g in gaps) \
            and (not rec or rec.get("events") is None):
        m = affiliate_meta or {}
        if m.get("outbound_clicks") == 0:
            gaps.append(_gap("no_affiliate_click_events", "Affiliate clicks are not measured",
                             f"{aff_pages} pages carry affiliate links; GA4 recorded 0 outbound clicks, {m.get('start')}..{m.get('end')} (ga4_affiliate)",
                             "Turn on Enhanced measurement > Outbound clicks in GA4, or send an affiliate_click event from the links", owner))
    if aff_pages:
        out["excludes"].append("affiliate commissions")
        gaps.append(_gap("affiliate_commissions_not_measured", "Affiliate commissions are not in GA4 and no earnings source is connected",
                         f"{aff_pages} pages carry affiliate links", "Export network earnings (e.g. Associates reports) for the same period; "
                         "until then revenue per visit excludes commissions", owner))
    out["ga4_status"], out["reason"] = ga4, why
    out["lower_bound"] = bool(out["excludes"]) if monetize is not None else None
    out["affiliate_clicks"] = affiliate_clicks(affiliate_meta)

    # 2. the value the plan may use: the owner's input wins and is labelled as such
    if site.value_per_visit is not None:
        out["status"] = "owner_set"
        out["reason"] = f"owner input: sites.yaml value_per_visit {site.value_per_visit} (not measured; GA4: {ga4}, {why})"
        out["value_per_visit"] = _owner_value(site)
    else:
        out["status"] = ga4
        if ga4 == "measured":
            out["value_per_visit"] = {"value": out["revenue_per_organic_visit"], "source": "measured",
                                      "label": f"measured: {why}, {out['currency'] or 'currency unknown'}"
                                               + (f"; excludes {', '.join(out['excludes'])} (lower bound)" if out["excludes"] else ""),
                                      "currency": out["currency"], "period": out["period"], "lower_bound": out["lower_bound"]}
    out["split"] = split(out, site)
    return out


AFFILIATE_LABEL = "affiliate clicks, not revenue (GA4 outbound clicks to affiliate hosts; commissions are not measured)"


def affiliate_clicks(meta: dict | None) -> dict | None:
    """The affiliate-click proxy (v18, C27.I) from meta.json's ga4_affiliate entry: GA4 outbound clicks to affiliate
    hosts in its window. A count of clicks, labelled as such: never revenue, never a value per visit, never added to
    revenue. None when GA4 has no such report."""
    m = meta or {}
    n = m.get("affiliate_clicks")
    if not isinstance(n, (int, float)) or isinstance(n, bool) or not m.get("start") or not m.get("end"):
        return None
    return {"clicks": int(n), "outbound_clicks": m.get("outbound_clicks"), "period": f"{m['start']}..{m['end']}",
            "property": m.get("property"), "kind": "proxy", "label": AFFILIATE_LABEL}


# what only the owner can set up in GA4 (v18, C27.I): one row per site with the same words, grouped by routing into
# one portfolio row ("revenue-tracking"); closed on a site once GA4 records revenue there
GA4_SETUP_KEY = "revenue ga4 no revenue tracking"
GA4_SETUP_TEXT = ("GA4 records no revenue: link AdSense or Ad Manager in GA4 (Admin > Product links) or send purchase / "
                  "ad_impression events with value and currency; affiliate commissions need a network earnings export")


def raise_setup_row(site: Site, res: dict, owner: str, day) -> str:
    """Open (or keep) the site's GA4 setup row while GA4 records no revenue; close it only once GA4 measures revenue
    above 0 (v18 review): a missing report, no GA4, a 403 or no sessions say nothing about the setup, so the row stays.
    Returns "open", "closed" or ""."""
    if res.get("ga4_status") == "not_tracked":
        gap = next((g for g in res.get("tracking_gaps") or [] if g.get("key") == "no_revenue_tracking"), {})
        store.add_action(site.domain, GA4_SETUP_TEXT, "revenue", owner, evidence=str(gap.get("evidence") or "")[:300],
                         when=day, key=GA4_SETUP_KEY)
        return "open"
    total = ((res.get("all_channels") or {}).get("revenue") or {}).get("total") or 0
    if res.get("ga4_status") != "measured" or not total > 0:
        return ""
    closed = ""
    for r in store.open_actions(site.domain):
        if r.get("source") == "revenue" and r.get("key") == GA4_SETUP_KEY:
            store.close_action(r["id"], day, f"GA4 status {res.get('ga4_status')}: {res.get('reason', '')[:160]}")
            closed = "closed"
    return closed


def value_per_visit(site: Site) -> dict | None:
    """For plan.py: {value, source: owner_set|measured, label, currency, period, lower_bound}, or None when neither
    exists. The owner's sites.yaml value wins; a measured value is used only while its period still equals the
    Search Console window on disk (a stale record is not reused)."""
    if site.value_per_visit is not None:
        return _owner_value(site)
    rec = store.read_json(store.data("revenue", f"{site.domain}.json"), {}) or {}
    vpv = rec.get("value_per_visit") or {}
    if rec.get("status") != "measured" or vpv.get("source") != "measured" or vpv.get("value") is None:
        return None
    p, g = rec.get("period") or {}, _gsc_window(site.domain)
    if g and (p.get("start"), p.get("end")) != g:
        return None
    return dict(vpv)


def _currencies(cfg) -> dict[str, str]:
    out = {}
    for s in getattr(cfg, "sites", []) or []:
        c = (searchdata.read_meta(s.domain).get("ga4_revenue") or {}).get("currency")
        if c:
            out[s.domain] = c
    return out


def _fmt(v: float | None, cur: str | None) -> str:
    return "missing" if v is None else f"{v:.4f} {cur or '(currency unknown)'}"


def markdown(res: dict) -> str:
    p = res.get("period") or {}
    out = [f"**Status: {res['status']}** · {res['reason']}"]
    if res.get("organic"):
        out.append("")
        o = res["organic"]
        rev = o["revenue"]
        out.append(f"- Period {p.get('start')}..{p.get('end')} ({p.get('days')} days, aligned with {p.get('aligned_with')}) · {res['attribution']}")
        out.append(f"- {ORGANIC}: {o['sessions']} sessions · revenue "
                   + (f"{rev['total']:.2f} {res['currency'] or ''} (purchase {rev['purchase']:.2f}, ad {rev['ad']:.2f})" if rev else "missing (not tracked)"))
        out.append(f"- Revenue per organic visit: {_fmt(res['revenue_per_organic_visit'], res['currency'])}"
                   + (f" · excludes {', '.join(res['excludes'])}" if res["excludes"] else ""))
    if res.get("affiliate_clicks"):
        a = res["affiliate_clicks"]
        out.append(f"- {a['clicks']} {a['label']}, {a['period']}")
    if res.get("value_per_visit"):
        if not res.get("organic"):
            out.append("")
        out.append(f"- Plan value per visit: {res['value_per_visit']['value']} ({res['value_per_visit']['label']})")
    if res["tracking_gaps"]:
        out += ["", "**Tracking gaps**"] + [f"- {g['gap']}: {g['evidence']} → {g['fix']}" for g in res["tracking_gaps"]]
    return "\n".join(out)


def run(ctx: Ctx, site: Site) -> dict:
    d = site.domain
    rec = store.read_json(searchdata.folder(d) / "ga4_revenue.json", None)
    configured = searchdata.configured_ga4(d)
    if isinstance(rec, dict) and rec.get("property") and configured is not None and str(rec["property"]) not in configured:
        rec = None       # pulled from a property sites.yaml no longer configures: not this site's revenue now
    aff = searchdata.read_meta(d).get("ga4_affiliate")
    res = {"updated": str(ctx.day), **assess(site, rec, _gsc_window(d), _monetize(d), _currencies(ctx.cfg), ctx.owner, aff)}
    store.write_json(store.data("revenue", f"{d}.json"), res)
    store.set_section(d, "Revenue per organic visit", markdown(res))
    row = raise_setup_row(site, res, ctx.owner, ctx.day)
    fixes = [g for g in res["tracking_gaps"] if g["key"] not in ("affiliate_commissions_not_measured",)] or res["tracking_gaps"]
    lines = ["*Do next*"] + [f"{n}. {g['owner']}: {g['fix'][:150]}" for n, g in enumerate(fixes[:3], 1)]
    if len(lines) == 1:
        lines.append("1. nothing to fix in revenue tracking")
    lines.append(f"*Revenue per organic visit — {store.fmt_short(ctx.day)}* · {res['status']}: "
                 + (f"{res['value_per_visit']['value']} ({res['value_per_visit']['source']})" if res.get("value_per_visit")
                    else _fmt(res["revenue_per_organic_visit"], res["currency"])))
    if res.get("organic"):
        lines.append(f"{res['organic']['sessions']} organic sessions, {(res.get('period') or {}).get('start')}..{(res.get('period') or {}).get('end')}")
    lines.append(f"Revenue → {ctx.link(f'data/revenue/{d}.json')}")
    return {"status": res["status"], "ga4_status": res["ga4_status"], "revenue_per_organic_visit": res["revenue_per_organic_visit"],
            "currency": res["currency"], "gaps": len(res["tracking_gaps"]),
            **({"affiliate_clicks": res["affiliate_clicks"]["clicks"]} if res.get("affiliate_clicks") else {}),
            **({"setup_row": row} if row else {}), "post": publish(ctx, "revenue", site, lines)}


def portfolio(cfg, day) -> dict:
    """data/revenue/portfolio.json: measured organic revenue grouped by currency and period, never added across them.
    A measurement without a currency code is listed on its own in `currency_unknown` and never summed: two such
    properties may well report different currencies. Owner inputs are listed apart and never summed with measurements."""
    groups: dict[tuple[str, str, str], dict] = {}
    status: dict[str, list[str]] = {s: [] for s in STATUSES}
    owner_set, currency_unknown = [], []
    for s in cfg.sites:
        r = store.read_json(store.data("revenue", f"{s.domain}.json"), {}) or {}
        if r.get("status") in status:
            status[r["status"]].append(s.domain)
        if r.get("status") == "owner_set":
            owner_set.append({"site": s.domain, "value_per_visit": (r.get("value_per_visit") or {}).get("value"), "label": "owner input, not measured"})
        if r.get("ga4_status") != "measured" or not (r.get("organic") or {}).get("revenue"):
            continue
        p = r.get("period") or {}
        cur = r.get("currency").strip() if isinstance(r.get("currency"), str) else ""
        if not cur:
            rev = r["organic"]["revenue"]
            currency_unknown.append({"site": s.domain, "start": p.get("start"), "end": p.get("end"),
                                     "organic_sessions": r["organic"].get("sessions"),
                                     "organic_revenue": {t: rev.get(t) for t in ("total", "purchase", "ad")},
                                     "revenue_per_organic_visit": r.get("revenue_per_organic_visit"),
                                     "lower_bound": r.get("lower_bound")})
            continue
        k = (cur, p.get("start", ""), p.get("end", ""))
        g = groups.setdefault(k, {"currency": k[0], "start": k[1], "end": k[2], "sites": [], "organic_sessions": 0,
                                  "organic_revenue": {"total": 0.0, "purchase": 0.0, "ad": 0.0}, "lower_bound_sites": []})
        g["sites"].append(s.domain)
        g["organic_sessions"] += int(r["organic"]["sessions"])
        for t in g["organic_revenue"]:
            g["organic_revenue"][t] = round(g["organic_revenue"][t] + float(r["organic"]["revenue"][t]), 2)
        if r.get("lower_bound"):
            g["lower_bound_sites"].append(s.domain)
    out_groups = []
    for g in sorted(groups.values(), key=lambda g: (g["currency"], g["start"], g["end"])):
        g["revenue_per_organic_visit"] = round(g["organic_revenue"]["total"] / g["organic_sessions"], 6) if g["organic_sessions"] else None
        out_groups.append(g)
    currencies = sorted({g["currency"] for g in out_groups})
    proxies = [{"site": s.domain, **a} for s in cfg.sites
               if (a := (store.read_json(store.data("revenue", f"{s.domain}.json"), {}) or {}).get("affiliate_clicks"))]
    out = {"updated": str(day), "attribution": ATTRIBUTION, "groups": out_groups,
           "affiliate_clicks": {"label": AFFILIATE_LABEL, "sites": proxies}, "currencies": currencies,
           "currency_mismatch": len(currencies) > 1, "currency_unknown": currency_unknown, "status": status, "owner_set": owner_set,
           "note": "Measured GA4 revenue only, grouped by currency and period; different currencies or periods are never added together. "
                   "Sites whose GA4 property reports no currency are listed one by one in currency_unknown, never summed."}
    store.write_json(store.data("revenue", "portfolio.json"), out)
    return out
