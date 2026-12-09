"""Monetization audit (weekly): where measured demand meets pages that earn nothing.

Generic across affiliate networks and display ads. Amazon-specific link work (tracking IDs,
product boxes) belongs to the portfolio's Amazon engine; this module finds the pages, not the products.

With GA4 connected (data/search/<domain>/ga4_affiliate.csv, outbound `click` events on affiliate hosts) it also
measures affiliate clicks per page: the top pages by clicks (for the link planner and refreshes) and pages with
>= ZERO_CLICK_SESSIONS sessions, affiliate links and no affiliate click in 28 days.
"""
from __future__ import annotations

import html
import re
from collections import Counter, defaultdict
from datetime import timedelta
from urllib.parse import urljoin, urlsplit

from .. import store
from ..config import Site, norm_url
from ..discover import parse_robots
from ..searchdata import load as load_search
from . import Ctx, publish
from .answers import load_answers

COMMERCIAL = re.compile(r"\b(best|top \d+|review|reviews|alternatives?|buy|deals?|cheap|price|cost|worth it|recommend(ed)?)\b", re.I)
ZERO_CLICK_SESSIONS = 50     # sessions in 28 days before "no affiliate click" means something
TOP_PAGES = 25
AMAZON_HOST = re.compile(r"(^|\.)(amazon\.[a-z.]+|amzn\.to|amzn\.eu)$", re.I)
AMAZONBOT_DOC = "https://developer.amazon.com/amazonbot"
AMAZON_KEY = "monetize-amazon-content-partners"
MIN_TRACKED_SESSIONS = 500   # GA4 sessions in 28 days before "0 outbound clicks" points at tracking, not readers
# the engine's own read-only checks instead of owner asks (v14, C24.I)
LIVENESS_PAGES = 5           # zero-click pages whose affiliate links are checked per run
LIVENESS_LINKS = 8           # affiliate links checked per page, one at a time
LIVENESS_PAUSE = 1.0         # seconds between two link checks (polite to the networks)
DEAD = (404, 410)
HREF = re.compile(r"""<a\b[^>]*?\bhref\s*=\s*["']([^"']+)["']""", re.I)
ADMIN = "https://analyticsadmin.googleapis.com"


def affiliate_clicks(site: Site, rows: list[dict], audit_rows: dict, meta: dict) -> dict:
    """Affiliate clicks per page from ga4_affiliate.csv, joined to the page audit.

    ctr is affiliate clicks / sessions on the page (a session can click more than once, so it can exceed 1).
    A page's sessions repeat on each of its rows, so they are taken once per page, never summed across rows."""
    if not rows:
        return {}
    pages: dict[str, dict] = {}
    for r in rows:
        path = r.get("page") or ""
        if not path.startswith("/"):
            continue
        k = norm_url(site.abs(path))
        p = pages.setdefault(k, {"path": path, "clicks": 0, "sessions": 0, "link_domains": defaultdict(int)})
        n = int(float(r.get("clicks") or 0))
        p["clicks"] += n
        p["sessions"] = max(p["sessions"], int(float(r.get("sessions") or 0)))
        if r.get("link_domain") and n:
            p["link_domains"][r["link_domain"]] += n
    outbound = int(float(meta.get("outbound_clicks") or 0))
    sessions = sum(p["sessions"] for p in pages.values())
    tracked = outbound > 0
    top, zero, redirect_gaps = [], [], []
    for k, p in pages.items():
        a = audit_rows.get(k) or {}
        url = a.get("url") or site.abs(p["path"])
        entry = {"url": url, "clicks": p["clicks"], "sessions": p["sessions"],
                 "ctr": round(p["clicks"] / p["sessions"], 3) if p["sessions"] else None,
                 "affiliate_links": a.get("affiliate_links"), "link_domains": dict(p["link_domains"])}
        has_redirect = any(site.owns(h) for h in (a.get("affiliate_hosts") or []) if h)
        if has_redirect and p["sessions"] >= ZERO_CLICK_SESSIONS:
            redirect_gaps.append(entry)
        if p["clicks"]:
            top.append(entry)
        elif (tracked and p["sessions"] >= ZERO_CLICK_SESSIONS and (a.get("affiliate_links") or 0) > 0
              and not has_redirect):   # mixed direct/redirect links also lack complete attribution
            zero.append(entry)
    top.sort(key=lambda e: (-e["clicks"], -e["sessions"]))
    zero.sort(key=lambda e: -e["sessions"])
    redirect_gaps.sort(key=lambda e: -e["sessions"])
    amazon = sum(n for p in pages.values() for d, n in p["link_domains"].items() if AMAZON_HOST.search(d))
    return {"source": "GA4 outbound click events on affiliate hosts", "start": meta.get("start"), "end": meta.get("end"),
            "tracked": tracked, "outbound_clicks": outbound, "clicks": sum(p["clicks"] for p in pages.values()),
            "sessions": sessions, "amazon_clicks": amazon, "ctr_note": "affiliate clicks / sessions on the page",
            "top": top[:TOP_PAGES], "zero_click": zero[:100],
            "redirect_unmeasured_count": len(redirect_gaps), "redirect_unmeasured": redirect_gaps[:100]}


def amazonbot_access(crawl_state: dict) -> str:
    """'allowed', 'blocked' or 'unknown' for Amazonbot at /, from the robots.txt the crawler stored."""
    status = int(crawl_state.get("robots_status") or 0)
    if 400 <= status < 500:
        return "allowed"            # no robots.txt: everything is allowed
    if status != 200 or crawl_state.get("robots_text") is None:
        return "unknown"
    return "allowed" if parse_robots(crawl_state.get("robots_text") or "").allowed("Amazonbot", "/") else "blocked"


def amazon_evidence(aff: dict, audit_rows: dict) -> str:
    """Why we think the site links to Amazon: GA4 clicks on Amazon links, or audit rows that list Amazon hosts."""
    if aff.get("amazon_clicks"):
        return f"{aff['amazon_clicks']} clicks on Amazon links in GA4 ({aff.get('start')} to {aff.get('end')})"
    hosts = sum(1 for r in audit_rows.values() if any(AMAZON_HOST.search(h or "") for h in r.get("affiliate_hosts") or []))
    return f"{hosts} audited pages link to Amazon" if hosts else ""


def channel_summary(rows) -> dict:
    """Count observed channel signals, not income. Individual channels may overlap."""
    pages = [r for r in rows if r.get("status") == 200 and r.get("kind") in ("article", "page", "home")]
    channels = [(bool(r.get("affiliate_links")), bool(r.get("ads")), bool(r.get("email_capture"))) for r in pages]
    return {"pages": len(pages), "monetized": sum(any(c) for c in channels),
            "affiliate_pages": sum(c[0] for c in channels), "ad_pages": sum(c[1] for c in channels),
            "email_capture_pages": sum(c[2] for c in channels),
            "email_only_pages": sum(c == (False, False, True) for c in channels),
            "multi_channel_pages": sum(sum(c) > 1 for c in channels),
            "no_channel_pages": sum(not any(c) for c in channels),
            "no_disclosure": sum(1 for r in pages if r.get("affiliate_links") and not r.get("disclosure"))}


def find(site: Site, audit_rows: dict, ai_cited: Counter) -> tuple[list[dict], dict]:
    items = []
    pages = [r for r in audit_rows.values() if r.get("status") == 200 and r.get("kind") in ("article", "page", "home")]
    for r in pages:
        demand = r.get("demand", 0) or 0
        k = norm_url(r["url"])
        commercial = bool(COMMERCIAL.search((r.get("title") or "") + " " + (r.get("question") or "")))
        earns = bool(r.get("affiliate_links") or r.get("ads"))
        if commercial and not r.get("affiliate_links") and r.get("kind") == "article":
            items.append({"url": r["url"], "issue": "commercial intent, no affiliate links",
                          "action": "add 2-3 recommended products (with rel=\"sponsored\" links) near the answer", "impact": round(3 + demand, 1)})
        elif demand >= 5 and not earns and not r.get("email_capture"):
            items.append({"url": r["url"], "issue": f"demand {demand:.0f}, earns nothing",
                          "action": "add a relevant affiliate recommendation, display ads or an email opt-in", "impact": round(demand, 1)})
        if r.get("affiliate_unsponsored"):
            items.append({"url": r["url"], "issue": f"{r['affiliate_unsponsored']} affiliate links without rel=sponsored",
                          "action": 'add rel="sponsored nofollow" to affiliate links', "impact": 2.0})
        if r.get("affiliate_links") and not r.get("disclosure"):
            items.append({"url": r["url"], "issue": "affiliate links, no disclosure",
                          "action": "add an affiliate disclosure above the first link (FTC)", "impact": 4.0})
        if ai_cited.get(k) and not earns:
            items.append({"url": r["url"], "issue": f"cited by AI engines {ai_cited[k]}× and earns nothing",
                          "action": "add a clear next step for AI-referred readers (product pick, tool, opt-in)", "impact": round(2 + ai_cited[k], 1)})
    items.sort(key=lambda i: -i["impact"])
    return items, channel_summary(pages)


def own_links_only(audit_row: dict, site) -> bool:
    """True when every affiliate link on the page goes through the site's own host (/go/ cloaking): GA4's outbound
    click events never fire for those, so 0 clicks there means "not measurable", not "nobody clicks"."""
    hosts = [h for h in (audit_row.get("affiliate_hosts") or []) if h]
    return bool(hosts) and all(site.owns(h) for h in hosts)

def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    if not audit_rows:
        store.log_run("monetize", site.domain, "no page audit yet (run the crawler first)", day)
        return {"items": 0}
    cited = Counter()
    for a in load_answers(site.domain, day - timedelta(days=28), day, fresh_only=True):   # reused copies are not citations
        for c in a.get("citations", []):
            if site.owns(c["url"]):
                cited[norm_url(c["url"])] += 1
    items, summary = find(site, audit_rows, cited)
    sd = load_search(site.domain)
    aff = affiliate_clicks(site, sd.ga4_affiliate, audit_rows, sd.meta.get("ga4_affiliate") or {})
    items += clicks_items(site, aff, check=lambda u: link_liveness(site, u, day), setting=lambda: outbound_clicks_setting(site), day=day)
    items.sort(key=lambda i: -i["impact"])
    path = store.data("monetize", f"{site.domain}.json")
    out = store.read_json(path, {}) or {}     # other modules may add keys here: keep them
    out.update({"updated": str(day), "summary": summary, "items": items[:300]})
    if aff:
        out["affiliate_clicks"] = aff
    else:   # this module's own key: without GA4 data it would go stale, not stay true
        out.pop("affiliate_clicks", None)
    bot = amazonbot_access(store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {})
    evidence = amazon_evidence(aff, audit_rows)
    out["amazonbot"] = {"robots": bot, "amazon_links": evidence or "none found", "source": AMAZONBOT_DOC, "checked": str(day)}
    store.write_json(path, out)
    text = lambda it: f"{it['action']} on {urlsplit(it['url']).path}"
    for it in items[:2]:
        store.add_action(site.domain, text(it), "monetization", ctx.owner, link=it["url"],
                         evidence=it["issue"], impact=5 + it["impact"], when=day)
    # every finding still true keeps its action, the top 2 and the rest alike (C6)
    current = [k for it in items for k in store.action_keys(text(it))]
    if evidence:
        current += store.action_keys(amazon_action(bot), AMAZON_KEY)
        if not amazon_closed(site.domain):   # a one-off ask: once dismissed or done, never raised again
            store.add_action(site.domain, amazon_action(bot), "monetization", ctx.owner, link=AMAZONBOT_DOC,
                             evidence=f"{evidence}; robots.txt: Amazonbot {bot}", impact=1.0, when=day, key=AMAZON_KEY)
    lines = ["*Do next*"] + [f"{n}. {ctx.owner}: {it['action']} · {it['url']} · {it['issue']}" for n, it in enumerate(items[:3], 1)]
    lines.append(f"*Monetization — {store.fmt_short(day)}* · {summary['monetized']}/{summary['pages']} pages have channel signals · "
                 f"{summary['affiliate_pages']} with affiliate links · {summary['no_disclosure']} missing a disclosure")
    if aff and aff["tracked"]:
        best = aff["top"][0] if aff["top"] else None
        lines.append(f"Affiliate clicks (GA4, {aff['start']} to {aff['end']}): {aff['clicks']} on {len(aff['top'])} pages"
                     + (f" · top {urlsplit(best['url']).path} ({best['clicks']})" if best else "")
                     + f" · {len(aff['zero_click'])} pages with {ZERO_CLICK_SESSIONS}+ sessions and 0")
    lines.append(f"Details → {ctx.link(f'data/monetize/{site.domain}.json')}")
    return {"items": len(items), "summary": summary, "affiliate_clicks": aff.get("clicks") if aff else None,
            "current_keys": {"monetization": current}, "post": publish(ctx, "monetize", site, lines)}


def link_liveness(site: Site, url: str, day=None, robots: dict | None = None) -> dict:
    """Read-only (C24.I): GET the page, then check each of its outbound affiliate links, at most LIVENESS_LINKS, one at
    a time with LIVENESS_PAUSE between them, only where the target host's robots.txt allows it. A link on the site's
    own host (a /go/ redirect plugin) or to Amazon gets one HEAD that does not follow the redirect, so no click is
    counted in the plugin or in Associates reports (a 3xx answer is live); any other link a HEAD, then a GET only when
    HEAD is not allowed (405/501). 403 and 429 are never "dead" (unknown) and 429 is not retried. {"checked", "live",
    "dead": [{"url", "status"}], "unknown", "day", "links"}; "error" when the page itself did not answer."""
    import time
    from ..discover import parse_robots
    from ..http import fetch
    from ..page import is_affiliate
    page = fetch(url, tries=2, timeout=20)
    out = {"url": url, "day": str(day or ""), "checked": 0, "live": 0, "dead": [], "unknown": 0}
    if page.status != 200 or not page.is_html:
        return {**out, "error": f"the page answered {page.status or page.error}"}
    # page.parse counts affiliate links but keeps them out of its link lists: read the hrefs here
    host = (urlsplit(site.home).hostname or "").removeprefix("www.")
    hrefs = (urljoin(url, html.unescape(h)).split("#")[0] for h in HREF.findall(page.text))
    links = [u for u in dict.fromkeys(hrefs) if urlsplit(u).scheme in ("http", "https") and is_affiliate(u, host)]
    robots = {} if robots is None else robots
    first = True
    for u in links[:LIVENESS_LINKS]:
        parts = urlsplit(u)
        target = (parts.hostname or "").lower()
        if target not in robots:
            r = fetch(f"{parts.scheme}://{parts.netloc}/robots.txt", tries=1, timeout=10)
            robots[target] = parse_robots(r.text if r.status == 200 else "", r.status or 0)
        if not robots[target].allowed("*", parts.path or "/"):
            out["unknown"] += 1
            out.setdefault("robots_disallowed", 0)
            out["robots_disallowed"] += 1
            continue
        if not first:
            time.sleep(LIVENESS_PAUSE)
        first = False
        no_click = target.removeprefix("www.") == host or bool(AMAZON_HOST.search(target))
        h = fetch(u, head=True, tries=1, timeout=15, follow=not no_click)
        if not no_click and h.status in (405, 501):
            h = fetch(u, tries=1, timeout=15)
        out["checked"] += 1
        if h.status in DEAD:
            out["dead"].append({"url": u, "status": h.status})
        elif h.status and h.status < 400:
            out["live"] += 1
        else:
            out["unknown"] += 1       # 403, 429, 5xx or no answer: not judged
    out["links"] = len(links)
    return out


def outbound_clicks_setting(site: Site) -> dict:
    """Read-only (C24.I): GA4 Enhanced measurement "Outbound clicks" of the site's web streams through the GA4 Admin
    API with the analytics.readonly service account the pulls use. {"enabled": True|False|None, "why", "streams"}:
    None when it cannot be read (no credentials, no access, the API refused)."""
    from ..searchdata import GA, google_info, google_session
    if not site.ga4_properties:
        return {"enabled": None, "why": "no GA4 property in sites.yaml"}
    try:
        if not google_info():
            return {"enabled": None, "why": "no service account in this run"}
        sess = google_session(GA)
    except Exception as exc:
        return {"enabled": None, "why": f"no Google session ({type(exc).__name__})"}
    streams = []
    for prop in site.ga4_properties:
        try:
            r = sess.get(f"{ADMIN}/v1beta/properties/{prop}/dataStreams", timeout=30)
            if r.status_code != 200:
                return {"enabled": None, "why": f"the Admin API answered HTTP {r.status_code} for property {prop}"}
            for st in r.json().get("dataStreams") or []:
                if st.get("type") != "WEB_DATA_STREAM":
                    continue
                e = sess.get(f"{ADMIN}/v1alpha/{st['name']}/enhancedMeasurementSettings", timeout=30)
                if e.status_code != 200:
                    return {"enabled": None, "why": f"the Admin API answered HTTP {e.status_code} for {st['name']}"}
                j = e.json()
                streams.append({"stream": st["name"], "enabled": bool(j.get("streamEnabled")) and bool(j.get("outboundClicksEnabled"))})
        except Exception as exc:
            return {"enabled": None, "why": f"the Admin API call failed ({type(exc).__name__})"}
    if not streams:
        return {"enabled": None, "why": "no web data stream"}
    return {"enabled": all(s["enabled"] for s in streams), "why": "", "streams": streams}


def clicks_items(site: Site, aff: dict, check=None, setting=None, day=None) -> list[dict]:
    """Monetization items from measured affiliate clicks: pages readers reach but whose links nobody clicks,
    and a site where GA4 records no outbound clicks at all. `check(url)` (link_liveness) and `setting()`
    (outbound_clicks_setting) are the engine's own read-only checks (C24.I); without them nothing is asked of the
    owner that the engine can look up itself."""
    if not aff:
        return []
    if not aff["tracked"]:
        if aff["sessions"] < MIN_TRACKED_SESSIONS:
            return []
        got = setting() if setting else {"enabled": None, "why": "not read this run"}
        issue = f"GA4 recorded 0 outbound link clicks in 28 days on pages with a combined {aff['sessions']} sessions"
        if got.get("enabled") is False:
            return [{"url": site.home, "issue": f"{issue}; the GA4 Admin API shows Outbound clicks off ({day})",
                     "action": "switch on GA4 Admin > Data streams > Enhanced measurement > Outbound clicks (it is off), so "
                               "affiliate clicks per page can be measured", "impact": 3.0}]
        if got.get("enabled") is True:
            return []         # measured on, and readers click nothing: the zero-click pages carry it, not a tracking ask
        return [{"url": site.home, "issue": f"{issue}; the setting could not be read: {got.get('why')}",
                 "action": "GA4 records 0 outbound clicks: watched until the Admin API can read the Outbound clicks setting",
                 "impact": 0.0, "watch": True}]
    gaps = aff.get("redirect_unmeasured_count", 0)
    tracking = [{"url": site.home, "issue": f"{gaps} high-session page(s) use same-site affiliate redirects with incomplete outbound-click attribution",
                 "action": "instrument an explicit affiliate_click event on same-site redirects and validate it in GA4 before judging conversion",
                 "impact": 3.0}] if gaps else []
    out = list(tracking)
    for i, e in enumerate(aff["zero_click"]):
        issue = f"{e['sessions']} sessions, {e['affiliate_links']} affiliate links, 0 affiliate clicks in 28 days"
        live = check(e["url"]) if check and i < LIVENESS_PAGES else None
        if live and live.get("dead"):
            action = f"replace the {len(live['dead'])} dead affiliate link(s) and put the top pick next to the answer"
            issue += "; dead: " + ", ".join(f"{d['url'][:80]} ({d['status']})" for d in live["dead"][:3])
        else:
            action = "put the top pick next to the answer"
            if live and not live.get("error"):
                issue += f"; the engine checked {live['checked']} affiliate link(s) on {live.get('day')}: {live['live']} answer"
        out.append({"url": e["url"], "issue": issue, "action": action, "impact": round(2 + e["sessions"] / ZERO_CLICK_SESSIONS, 1),
                    **({"liveness": live} if live else {})})
    return out


def amazon_closed(domain: str) -> bool:
    """True once the owner closed the Amazon ask (done or dismissed) or a run closed it: it is never raised again."""
    return any(r.get("site") == domain and r.get("key") == AMAZON_KEY and r.get("status") == "done" for r in store.actions())


def amazon_action(bot: str) -> str:
    """One informational ask; Amazon's own words are 'may be eligible', so the text never says more. The same page
    says Amazonbot may be used to train Amazon AI models, so the ask states that trade-off too."""
    state = {"allowed": "this site's robots.txt allows Amazonbot", "blocked": "this site's robots.txt blocks Amazonbot"}.get(
        bot, "the last crawl could not read this site's robots.txt")
    return (f"check eligibility for Amazon Content Partners (contentpartners.amazon.com): Amazon's Amazonbot page says sites that "
            f"allow Amazonbot in robots.txt may be eligible (Amazon reports +1% commission on eligible sales) and that Amazonbot "
            f"may be used to train Amazon AI models; {state}")
