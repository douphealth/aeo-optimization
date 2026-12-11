"""Bing index and crawl health (Monday), and Bing URL submission for owned sites (daily).

Bing's index feeds Bing, Yahoo, DuckDuckGo, Ecosia, Microsoft Copilot and ChatGPT search, so for AI
visibility a page Bing has not indexed is invisible in two of the largest answer engines. Data comes
from the Bing Webmaster API (BING_API_KEY) or the portfolio repository's copy of the same files.

Findings (each from Bing's own numbers or the engine's crawl, never valued in clicks):
  - index bloat: Bing indexes many more URLs than the sitemap lists (old, parameter or archive URLs
    competing for crawl and quality signals); the owner decides per URL pattern (410, noindex, keep). The
    patterns Bing last crawled as redirects are named with what up to 5 of their URLs answer live now
  - in_index trend: weekly points of Bing's running count (compared, never summed)
  - sitemap URLs that still fail (Bing's error and the engine's crawl agree), and sitemap URLs that
    redirect; addresses are compared exactly, so an http:// or www variant is never taken for the page
  - server errors: more URLs in Bing's 5xx count than a week earlier (code_* are Bing's running counts of
    URLs per status, not responses per day, so they are compared, never summed)
  - URLs dropping out of Bing's index; pages that earn Bing clicks but are missing from the sitemap
Submission: sitemap URLs the crawler saw answer 200, indexable and self-canonical, within Bing's daily
quota: first those Bing last saw failing (a recrawl clears the error), then never-submitted pages
(newest first), then pages changed since their submission. Logged in data/bing/submitted/<domain>.csv.
"""
from __future__ import annotations

import csv
from collections import Counter
from datetime import date, timedelta
from urllib.parse import urlsplit

from .. import bingapi, coord, ownership, store
from ..config import Site, exact_key
from ..searchdata import load as load_search
from . import Ctx, publish

BLOAT_RATIO = 3.0          # Bing index / sitemap URLs before the gap is worth an owner decision
BLOAT_MIN_EXTRA = 200
MIN_5XX_URLS = 10          # URLs Bing currently records as 5xx before a rise is worth an owner check
MAX_SUBMIT_PER_DAY = 100   # never more than this per site and day, whatever the quota
RESUBMIT_FAILED_AFTER_DAYS = 30
SUBMIT_FIELDS = ["url", "submitted", "modified"]


def _i(v) -> int:
    try:
        return int(float(v or 0))
    except (TypeError, ValueError):
        return 0


def _row_on_or_before(rows: list[dict], day: str) -> dict | None:
    prior = [r for r in rows if r.get("date", "") <= day]
    return prior[-1] if prior else None


def _sum(rows: list[dict], field: str, a: str, b: str) -> int:
    return sum(_i(r.get(field)) for r in rows if a <= r.get("date", "") <= b)


def _pattern(url: str, host: str) -> str:
    """A coarse URL pattern for grouping: scheme and host variants, archives, parameters, depth."""
    p = urlsplit(url)
    h = (p.hostname or "").lower()
    if p.scheme == "http":
        return "http:// variants"
    if h != host and h.removeprefix("www.") == host.removeprefix("www."):
        return "www/non-www variants"
    if p.query:
        return f"?{p.query.split('=')[0]}= parameters"
    path = p.path.lower()
    for k in ("tag", "category", "author", "page", "feed", "amp", "attachment", "wp-content", "comment-page"):
        if f"/{k}/" in path or path.endswith(f"/{k}"):
            return f"/{k}/ archives"
    segs = [x for x in path.split("/") if x]
    return f"/{segs[0]}/... pages" if len(segs) > 1 else "top-level pages"


def _codes(r: dict) -> set[str]:
    return set((r.get("issues") or "").split())


def redirected(row: dict) -> bool:
    """The crawler's fetch of this address was redirected (audit rows store the final status after redirects)."""
    return bool(row.get("redirects")) or bool(row.get("final_url") and exact_key(row["final_url"]) != exact_key(row["url"]))


def answers_200(row: dict) -> bool:
    return row.get("status") == 200 and not redirected(row)


def self_canonical(row: dict) -> bool:
    """No canonical, or one naming exactly this address (scheme and host included)."""
    c = row.get("canonical") or ""
    return not c or exact_key(c) == exact_key(row["url"])


def sitemap_exact(crawl_state: dict, audit_rows: dict) -> dict[str, dict]:
    """{exact address: audit row} for sitemap URLs the crawler has seen (the sitemap lists exact addresses)."""
    out = {}
    for k in crawl_state.get("sitemap_urls") or []:
        r = audit_rows.get(k) or {}
        if r.get("url"):
            out[exact_key(r["url"])] = r
    return out


LIVE_PER_PATTERN = 5       # URLs per redirect pattern re-fetched live before the pattern is named (Bing's codes are its last crawl)
TREND_WEEKS = 13


def in_index_trend(crawl: list[dict]) -> list[dict]:
    """Bing's in_index once a week (the last row on or before each weekly mark, newest last). in_index is a running
    count of URLs, so the points are compared with each other, never added up."""
    if not crawl:
        return []
    end = date.fromisoformat(crawl[-1]["date"])
    out = []
    for w in range(TREND_WEEKS - 1, -1, -1):
        r = _row_on_or_before(crawl, str(end - timedelta(days=7 * w)))
        if r and (not out or out[-1]["date"] != r["date"]):
            out.append({"date": r["date"], "in_index": _i(r.get("in_index"))})
    return out


def redirect_patterns(issues: list[dict], host: str, checker=None, top: int = 3) -> list[dict]:
    """The URL patterns Bing last crawled as redirects, biggest first, with up to LIVE_PER_PATTERN URLs of each
    fetched live (`checker`: urls -> {url: status}, triage.live_check) so the report says what they answer now."""
    groups: dict[str, list[str]] = {}
    for r in issues:
        if {"redirect_301", "redirect_302"} & _codes(r) and r.get("url"):
            groups.setdefault(_pattern(r["url"], host), []).append(r["url"])
    out = []
    for pat, urls in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:top]:
        picked = urls[:LIVE_PER_PATTERN]
        live = {}
        if checker is not None and picked:
            try:
                live = checker(picked) or {}
            except Exception:   # a failed live check leaves Bing's code, labelled as such
                live = {}
        out.append({"pattern": pat, "urls": len(urls), "checked": len(live),
                    "live": dict(Counter(str(s) for s in live.values())), "examples": picked[:3]})
    return out


def _pattern_text(p: dict) -> str:
    if not p["checked"]:
        return f"{p['pattern']} ({p['urls']}) as of Bing's last crawl, not re-checked"
    mix = ", ".join(f"{code} ×{n}" for code, n in sorted(p["live"].items(), key=lambda kv: -kv[1]))
    still = p["live"].get("301", 0)
    head = "still redirect" if still == p["checked"] else "no longer redirect" if not still else "partly redirect"
    return f"{p['pattern']} ({p['urls']}) {head}: {p['checked']} re-checked live answer {mix}"


def analyze(site: Site, sd, crawl_state: dict, audit_rows: dict, day: date, checker=None) -> dict | None:
    crawl, issues = sd.bing_crawl, sd.bing_issues
    if not crawl and not issues and not sd.bing_daily:
        return None
    sitemap = set(crawl_state.get("sitemap_urls") or [])
    exact = sitemap_exact(crawl_state, audit_rows)
    host = site.domain.lower()
    src = sd.meta.get("bingcrawl") or sd.meta.get("bing") or {}
    res: dict = {"updated": str(day), "sitemap_urls": len(sitemap), "source": src.get("source", ""), "pulled": src.get("pulled", "")}
    findings: list[dict] = []
    # the finding keys this run could judge from the data it has (C6): a finding it could not judge keeps its action
    complete = bool(sitemap) and crawl_state.get("sitemap_complete", True) is not False
    evaluated: list[str] = []

    if crawl:
        last = crawl[-1]
        end = date.fromisoformat(last["date"])
        then = _row_on_or_before(crawl, str(end - timedelta(days=28)))
        wk = (str(end - timedelta(days=6)), str(end))
        res.update(crawl_end=last["date"], in_index=_i(last.get("in_index")),
                   in_index_28d_ago=_i(then.get("in_index")) if then else None,
                   crawled_7d=_sum(crawl, "crawled_pages", *wk), code_5xx=_i(last.get("code_5xx")),
                   code_4xx=_i(last.get("code_4xx")), blocked_by_robots=_i(last.get("blocked_by_robots")))
        week_ago = _row_on_or_before(crawl, str(end - timedelta(days=7)))
        res["code_5xx_7d_ago"] = _i(week_ago.get("code_5xx")) if week_ago else None
        res["code_5xx_28d_ago"] = _i(then.get("code_5xx")) if then else None
        res["crawled_per_day"] = round(res["crawled_7d"] / 7)
        n = len(sitemap)
        evaluated += (["bing_bloat"] if n else []) + (["bing_index_drop"] if res["in_index_28d_ago"] is not None else []) \
            + (["bing_5xx"] if res["code_5xx_7d_ago"] is not None else [])
        res["in_index_trend"] = in_index_trend(crawl)
        if n and res["in_index"] >= BLOAT_RATIO * n and res["in_index"] - n >= BLOAT_MIN_EXTRA:
            patterns = redirect_patterns(issues, host, checker)
            res["redirect_patterns"] = patterns
            sample = ", ".join(_pattern_text(p) for p in patterns)
            findings.append({
                "key": "bing_bloat", "owner": "owner",
                "action": (f"Bing indexes {res['in_index']:,} URLs but the sitemap lists {n}: list the extra URL patterns "
                           "(Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each pattern"),
                "evidence": f"{res['in_index']:,} in Bing's index vs {n} sitemap URLs ({res['in_index'] / n:.0f}x)"
                            + (f"; URLs Bing last crawled as redirects, by pattern: {sample}" if sample else "")})
        before = res["in_index_28d_ago"]
        if before and before >= 50 and res["in_index"] <= before * 0.8:
            findings.append({"key": "bing_index_drop", "owner": "owner",
                             "action": f"Bing dropped {before - res['in_index']:,} URLs from its index in 28 days: check Bing Webmaster > "
                                       "Site Explorer and recent changes (robots, noindex, redirects, server errors)",
                             "evidence": f"in Bing's index: {before:,} → {res['in_index']:,}"})
        was = res["code_5xx_7d_ago"]
        if was is not None and res["code_5xx"] >= MIN_5XX_URLS and res["code_5xx"] >= was + max(5, was // 4):
            findings.append({"key": "bing_5xx", "owner": "owner",
                             "action": f"Bing now records {res['code_5xx']} URLs answering 5xx (a week ago: {was}): check hosting limits, "
                                       "the firewall and caching for bot traffic",
                             "evidence": f"Bing crawl stats on {last['date']} vs {week_ago['date']}; repeated 5xx make crawlers slow down"})

    errors = [r for r in issues if _codes(r) & bingapi.CRAWL_ERRORS]
    redirects = [r for r in issues if ({"redirect_301", "redirect_302"} & _codes(r)) and not _codes(r) & bingapi.CRAWL_ERRORS]
    res["issue_urls"] = len(issues)
    res["errors_by_type"] = dict(Counter(t for r in errors for t in _codes(r) if t in bingapi.CRAWL_ERRORS))
    sm_err = [r for r in errors if exact_key(r["url"]) in exact]
    still = [r for r in sm_err if not answers_200(exact[exact_key(r["url"])]) and not redirected(exact[exact_key(r["url"])])]
    recovered = [r for r in sm_err if answers_200(exact[exact_key(r["url"])])]
    sm_redirects = [r for r in redirects if exact_key(r["url"]) in exact]
    seen = {exact_key(r["url"]) for r in sm_redirects}
    # sitemap URLs the engine's own crawl saw redirect (Bing may not have listed them yet)
    sm_redirects += [{"url": row["url"], "issues": "redirect (crawl)"} for k, row in exact.items() if redirected(row) and k not in seen]
    res["sitemap_errors"] = [{"url": r["url"], "http_code": r.get("http_code", ""), "issues": r.get("issues", "")} for r in still[:50]]
    res["sitemap_recovered"] = [r["url"] for r in recovered[:50]]
    res["sitemap_redirects"] = [r["url"] for r in sm_redirects[:50]]
    if complete and exact and (crawl or issues):   # Bing's crawl report, read against the whole sitemap
        evaluated += ["bing_sitemap_errors", "bing_sitemap_redirects"]
    if still:
        findings.append({"key": "bing_sitemap_errors", "owner": "owner",
                         "action": f"{len(still)} sitemap URLs fail for Bing and for the engine's crawl: fix them or drop them from the sitemap",
                         "evidence": "; ".join(f"{urlsplit(r['url']).path} ({r.get('issues', '')})" for r in still[:3])})
    if sm_redirects:
        findings.append({"key": "bing_sitemap_redirects", "owner": "owner",
                         "action": f"{len(sm_redirects)} sitemap URLs redirect for Bing: list the final URLs in the sitemap instead",
                         "evidence": "; ".join(urlsplit(r["url"]).path or "/" for r in sm_redirects[:3])})

    # pages that earn Bing clicks but are not in the sitemap: Google may never discover them
    if complete and sd.bing_pages:
        evaluated.append("bing_outside_sitemap")
    outside = sorted((p for k, p in sd.bing_pages.items() if complete and k not in sitemap and p["clicks"] >= 1
                      and (urlsplit(p["url"]).hostname or "").lower().removeprefix("www.") == host.removeprefix("www.")),
                     key=lambda p: -p["clicks"])
    res["bing_pages_outside_sitemap"] = [{"url": p["url"], "clicks": p["clicks"], "impressions": p["impressions"]} for p in outside[:50]]
    clicks_out = sum(p["clicks"] for p in outside)
    if len(outside) >= 10 or clicks_out >= 20:
        findings.append({"key": "bing_outside_sitemap", "owner": "owner",
                         "action": f"{len(outside)} pages earn Bing clicks but are missing from the sitemap: add the ones that should rank, "
                                   "so Google discovers them too",
                         "evidence": f"{int(clicks_out)} Bing clicks; e.g. " + ", ".join(urlsplit(p['url']).path for p in outside[:3])})

    daily = sd.bing_daily
    if daily:
        end = date.fromisoformat(daily[-1]["date"])
        cur = (str(end - timedelta(days=27)), str(end))
        pri = (str(end - timedelta(days=55)), str(end - timedelta(days=28)))
        res["traffic"] = {"end": str(end), "clicks": _sum(daily, "clicks", *cur), "clicks_prior": _sum(daily, "clicks", *pri),
                          "impressions": _sum(daily, "impressions", *cur), "impressions_prior": _sum(daily, "impressions", *pri)}
    submitted = _read_submitted(site.domain)
    week = str(day - timedelta(days=6))
    res["submitted_7d"] = sum(1 for r in submitted.values() if r.get("submitted", "") >= week)
    res["submitted_total"] = len(submitted)
    res["findings"] = findings
    res["evaluated"] = sorted(set(evaluated) | {f["key"] for f in findings})
    return res


# ---------------- submission ----------------

def _submitted_path(domain: str):
    return store.data("bing", "submitted", f"{domain}.csv")


def _read_submitted(domain: str) -> dict[str, dict]:
    p = _submitted_path(domain)
    if not p.exists():
        return {}
    with p.open(newline="", encoding="utf-8") as f:
        return {exact_key(r["url"]): r for r in csv.DictReader(f) if r.get("url")}


def candidates(site: Site, audit_rows: dict, crawl_state: dict, sd, submitted: dict[str, dict], day: date) -> list[str]:
    """Sitemap URLs worth submitting, in the order the module docstring gives."""
    exact = sitemap_exact(crawl_state, audit_rows)
    failed = {exact_key(r["url"]) for r in sd.bing_issues if _codes(r) & bingapi.CRAWL_ERRORS}
    host = site.domain.lower().removeprefix("www.")
    again = str(day - timedelta(days=RESUBMIT_FAILED_AFTER_DAYS))
    recrawl, fresh, changed = [], [], []
    for k, r in exact.items():
        url = r["url"]
        if not answers_200(r) or not self_canonical(r) or (urlsplit(url).hostname or "").lower().removeprefix("www.") != host:
            continue
        codes = {(i.get("code") if isinstance(i, dict) else "") for i in r.get("issues") or []}
        if codes & {"noindex", "canonical_elsewhere"}:
            continue
        mod = str(r.get("modified") or r.get("published") or "")[:10]
        prev = submitted.get(k)
        if k in failed and (prev is None or (prev.get("submitted") or "") < again):
            recrawl.append((mod, url))
        elif prev is None:
            fresh.append((mod, url))
        elif mod and mod > (prev.get("submitted") or ""):
            changed.append((mod, url))
    return [u for _, u in sorted(recrawl, reverse=True)] + [u for _, u in sorted(fresh, reverse=True)] + \
           [u for _, u in sorted(changed, reverse=True)]


_SITES: dict[str, list[str] | None] = {}   # None: GetUserSites failed this run, so every site skips at once


def submit_run(ctx: Ctx, site: Site, client=None) -> dict:
    if not ctx.cfg.submit_for(site):
        return {"skipped": "submit_to_index is off"}
    if client is None and not bingapi.api_key():
        return {"skipped": "no BING_API_KEY"}
    client = client or bingapi.shared_client()
    key = getattr(client, "key", "")
    if key not in _SITES:
        try:
            _SITES[key] = bingapi.verified_sites(client)
        except RuntimeError as exc:
            _SITES[key] = None
            ctx.log(f"Bing submission skipped this run: {exc}")
    if _SITES[key] is None:
        return {"skipped": "Bing did not answer GetUserSites this run"}
    site_url = bingapi.resolve_site(site, _SITES[key])
    if not site_url:
        return {"skipped": "not verified in this Bing account"}
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    crawl_state = store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}
    submitted = _read_submitted(site.domain)
    todo = candidates(site, audit_rows, crawl_state, load_search(site.domain), submitted, ctx.day)
    co = coord.active()
    if co is not None and todo:
        off, why = ownership.defer(site.domain, "bing", co, ctx.day)
        if off:     # v20 (C29.B): Bing URL Submission is the Index Engine's while its claims for the site are fresh
            ctx.log(f"[{site.domain}] Bing: {len(todo)} URL(s) {why}")
            return {"submitted": 0, "deferred": len(todo), "reason": why}
    if co is not None and todo:
        # a sibling engine that sent the URL to Bing or IndexNow since it last changed already reached Bing
        mod = {exact_key(r["url"]): str(r.get("modified") or "")[:10] for r in audit_rows.values() if r.get("url")}
        held = [u for u in todo if not co.should_submit(site.domain, u, "bing", changed=mod.get(exact_key(u)) or None,
                                                         today=ctx.day, include_self=False).go]
        if held:
            ctx.log(f"[{site.domain}] Bing: {len(held)} URL(s) already sent by a sibling engine since they changed; not resent")
            todo = [u for u in todo if u not in set(held)]
    if not todo:
        return {"submitted": 0, "reason": "nothing new or changed"}
    today_sent = sum(1 for r in submitted.values() if r.get("submitted") == str(ctx.day))
    room = min(bingapi.quota(client, site_url), MAX_SUBMIT_PER_DAY - today_sent)
    batch = todo[:max(room, 0)]
    if not batch:
        return {"submitted": 0, "reason": "today's quota is used up", "waiting": len(todo)}
    if co is not None:
        co.lease(site.domain, "bing", batch)                # v18 (C27.A): claimed before the submission
    sent = bingapi.submit(client, site_url, batch)
    if co is not None and sent:
        co.record(site.domain, "bing", batch[:sent], ctx.day)
    by_key = {exact_key(r["url"]): r for r in audit_rows.values() if r.get("url")}
    for url in batch[:sent]:
        k = exact_key(url)
        submitted[k] = {"url": url, "submitted": str(ctx.day), "modified": str((by_key.get(k) or {}).get("modified") or "")[:10]}
    p = _submitted_path(site.domain)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SUBMIT_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(submitted.values(), key=lambda r: r["url"]))
    store.log_run("bing-submit", site.domain, f"{sent} URLs submitted to Bing ({len(todo) - sent} waiting)", ctx.day)
    ctx.log(f"[{site.domain}] Bing: submitted {sent} URLs ({len(todo) - sent} waiting for quota)")
    return {"submitted": sent, "waiting": len(todo) - sent}


# ---------------- weekly analysis ----------------

def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    sd = load_search(site.domain)
    crawl_state = store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    from .triage import live_check   # the same live Bingbot fetch triage uses (CLAUDE.md: re-check Bing's codes)
    res = analyze(site, sd, crawl_state, audit_rows, day, checker=live_check)
    if not res:
        store.log_run("bing", site.domain, "no Bing crawl or traffic data (BING_API_KEY or the portfolio repository)", day)
        return {"skipped": "no Bing data"}
    store.write_json(store.data("bing", f"{site.domain}.json"), res)
    for f in res["findings"]:
        store.add_action(site.domain, f["action"], f"bing:{f['key']}", f["owner"], evidence=f["evidence"], when=day, key=f"bing-{f['key']}")
    found = {f["key"]: f for f in res["findings"]}
    current = {f"bing:{k}": store.action_keys(found[k]["action"], f"bing-{k}") if k in found else [] for k in res["evaluated"]}
    lines = ["*Do next*"] + [f"{n}. {f['owner']}: {f['action']}" for n, f in enumerate(res["findings"][:3], 1)]
    if len(lines) == 1:
        lines.append("1. nothing blocks Bing this week")
    head = f"*Bing index (feeds Copilot and ChatGPT search) — {store.fmt_short(day)}*"
    if "in_index" in res:
        ago = res.get("in_index_28d_ago")
        head += f" · {res['in_index']:,} URLs indexed" + (f" ({res['in_index'] - ago:+,} in 28 days)" if ago is not None else "") + \
                f" · sitemap {res['sitemap_urls']} · crawl to {res['crawl_end']}"
    lines.append(head)
    tr = res.get("in_index_trend") or []
    if len(tr) >= 3:   # running counts: read as points, never summed
        pts = [tr[0], tr[len(tr) // 2], tr[-1]]
        lines.append("URLs in Bing's index: " + " → ".join(f"{p['in_index']:,} ({store.fmt_short(date.fromisoformat(p['date']))})" for p in pts))
    t = res.get("traffic")
    if t:
        lines.append(f"Bing clicks, 28 days to {t['end']}: {t['clicks']:,} (prior 28: {t['clicks_prior']:,}) · impressions {t['impressions']:,} "
                     f"(prior {t['impressions_prior']:,})")
    if res.get("errors_by_type"):
        lines.append("Crawl issues Bing recorded: " + ", ".join(f"{k} {v}" for k, v in sorted(res["errors_by_type"].items(), key=lambda kv: -kv[1]))
                     + (f" · {len(res['sitemap_recovered'])} sitemap URLs Bing saw failing answer 200 now" if res.get("sitemap_recovered") else ""))
    if "code_5xx" in res:
        lines.append(f"URLs Bing records as 5xx: {res['code_5xx']} (a week ago: {res.get('code_5xx_7d_ago')}, 28 days ago: "
                     f"{res.get('code_5xx_28d_ago')}) · 4xx: {res['code_4xx']}")
    if res.get("submitted_total"):
        lines.append(f"Submitted to Bing: {res['submitted_7d']} this week, {res['submitted_total']} in total")
    lines.append(f"Source: {res['source'] or 'unknown'} (pulled {res['pulled'] or '?'}) · Details → {ctx.link(f'data/bing/{site.domain}.json')}")
    return {"in_index": res.get("in_index"), "findings": len(res["findings"]), "current_keys": current,
            "post": publish(ctx, "bing", site, lines)}
