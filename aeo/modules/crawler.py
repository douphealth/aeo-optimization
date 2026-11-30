"""Skill: AEO Crawler Visibility Monitor (daily, first in the sequence) + the page audit.

Fetches the page set as GPTBot and Googlebot (the full crawler set on critical and most-cited
pages), compares with the saved baseline and posts only regressions, with a Monday all-clear.
The same fetches feed the AEO page audit (aeo/score.py), so each page is downloaded once a day.
"""
from __future__ import annotations

import hashlib
import html as htmllib
import math
import re
from collections import Counter
from dataclasses import asdict
from urllib.parse import urlsplit

from .. import store
from ..config import Site, norm_url
from ..discover import read_llms, read_robots, read_sitemaps
from ..http import AI_CRAWLERS, BYPASS_HEADER, CRAWLERS, fetch, fetch_as, is_challenge, pmap
from ..page import is_shell, parse
from ..score import PageContext, audit
from ..searchdata import load as load_search
from . import Ctx, owner_dm, publish

COMPARISON = re.compile(r"(^|[/-])(vs|versus|alternatives?|compare|comparison|best)([/-]|$)", re.I)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_H1 = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
_META = re.compile(r"<meta\b[^>]*>", re.I)
_LINK = re.compile(r"<link\b[^>]*>", re.I)
_ATTR = re.compile(r'([a-zA-Z:-]+)\s*=\s*("([^"]*)"|\'([^\']*)\')')
_LD = re.compile(r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.I | re.S)
_TYPES = re.compile(r'"@type"\s*:\s*(\[[^\]]*\]|"[^"]*")')
_NOISE = re.compile(r"<(script|style|noscript|template|svg)\b.*?</\1\s*>", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")


def _attrs(tag: str) -> dict:
    return {m.group(1).lower(): (m.group(3) if m.group(3) is not None else m.group(4)) for m in _ATTR.finditer(tag)}


def _strip(fragment: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(_TAG.sub(" ", fragment))).strip()


def coarse(n: int) -> int:
    """Two significant figures: the regression rules compare ratios, and exact byte counts
    (nonces, timestamps in the HTML) would rewrite every baseline row every day."""
    return int(float(f"{n:.2g}")) if n else 0


BLOCK_STATUS = (401, 403, 429, 503)


def blocked(facts: dict) -> bool:
    """Refused or challenged, as opposed to served (a timeout is not a block)."""
    return bool(facts.get("challenge")) or facts.get("status") in BLOCK_STATUS


def quick_facts(f) -> dict:
    """The per-fetch fields the baseline stores (cheap regex parse, same for every crawler)."""
    if f.error or not f.status:
        return {"status": 0, "error": f.error, "bytes": 0, "text": 0, "shell": False}
    html = f.text if f.is_html else ""
    robots, canonical = [], ""
    for tag in _META.findall(html[:200000]):
        a = _attrs(tag)
        if a.get("name", "").lower() in ("robots", "googlebot", "gptbot"):
            robots.append(a.get("content", "").lower())
    for tag in _LINK.findall(html[:200000]):
        a = _attrs(tag)
        if "canonical" in a.get("rel", "").lower().split():
            canonical = a.get("href", "")
    flags = ",".join(robots) + "," + f.headers.get("x-robots-tag", "").lower()
    ld = _LD.findall(html)
    types = sorted({t.strip().strip('"') for block in ld for m in _TYPES.findall(block) for t in m.strip("[]").split(",") if t.strip()})
    text = len(_strip(_NOISE.sub(" ", html.split("<body", 1)[-1]))) if html else 0
    title = _TITLE.search(html)
    h1 = _H1.search(html)
    facts = {
        "status": f.status, "final_url": f.final_url, "redirects": f.redirects, "bytes": coarse(f.bytes),
        "title": _strip(title.group(1))[:200] if title else "", "h1": _strip(h1.group(1))[:200] if h1 else "",
        "robots": ",".join(x for x in ("noindex", "nofollow", "noarchive") if x in flags),
        "canonical": canonical, "jsonld": len(ld), "types": types,
        "faq": "FAQPage" in types, "article": any(t in types for t in ("Article", "BlogPosting", "NewsArticle")),
        "org": "Organization" in types, "app": "SoftwareApplication" in types,
        "text": coarse(text), "shell": f.status == 200 and is_shell(text, html),
    }
    if is_challenge(f.status, f.headers, f.text):
        facts["challenge"] = True
    return facts


def _hash(s: str) -> int:
    return int(hashlib.sha1(s.encode()).hexdigest()[:8], 16)


def build_page_set(site: Site, sitemap: dict, demand: dict[str, float], cited: Counter, day) -> tuple[list[str], set[str]]:
    """The URLs to check today, and the ones that get the full crawler set."""
    def in_sections(u: str) -> bool:
        path = urlsplit(u).path or "/"
        return not site.page_sections or path == "/" or any(path.startswith(p) for p in site.page_sections)

    urls = [u for u in sitemap if site.owns(u) and in_sections(u)]
    critical = {site.abs(p) for p in site.critical_pages} | {site.home}
    comparisons = {u for u in urls if COMPARISON.search(urlsplit(u).path)}
    recent = {u for u in urls if sitemap[u].lastmod[:10] >= str(day.fromordinal(day.toordinal() - 60))}
    top_demand = {u for u, _ in sorted(((u, demand.get(norm_url(u), 0)) for u in urls), key=lambda x: -x[1])[:20] if _ > 0}
    by_norm = {norm_url(u): u for u in urls}
    top_cited = {by_norm[k] for k, _ in cited.most_common(40) if k in by_norm}
    top_cited = set(list(top_cited)[:20])
    full_set = critical | top_cited
    if len(urls) + len(critical) <= site.max_pages:
        return list(dict.fromkeys([*critical, *urls])), full_set
    always = list(dict.fromkeys([*critical, *sorted(comparisons), *sorted(recent), *sorted(top_demand), *sorted(top_cited)]))
    rest = sorted((u for u in urls if u not in set(always)), key=_hash)
    chunk = math.ceil(len(rest) / 7)
    allowance = max(site.max_pages - len(always), chunk)  # never lose weekly coverage
    start = (day.toordinal() % 7) * chunk
    return always + rest[start:start + allowance], full_set


def _cited_counts(domain: str, day) -> Counter:
    c = Counter()
    for back in range(0, 30):
        d = day.fromordinal(day.toordinal() - back)
        for a in store.read_jsonl(store.data("answers", domain, f"{d}.jsonl")):
            for cit in a.get("citations", []):
                c[norm_url(cit["url"])] += 1
    return c


# ---------------- regression rules ----------------

def compare_fetch(url: str, ua: str, old: dict | None, new: dict, google_now: dict | None, critical: bool) -> tuple[list[dict], list[dict]]:
    regs, fixes = [], []

    def reg(code, text):
        regs.append({"code": code, "url": url, "ua": ua, "text": text})

    def fix(code, text):
        fixes.append({"code": code, "url": url, "ua": ua, "text": text})

    if old is None:
        return regs, fixes
    if old.get("status") == 200 and new.get("status") != 200:
        reg("status", f"status 200 → {new.get('status') or new.get('error')}")
    elif old.get("status") != 200 and new.get("status") == 200:
        fix("status", f"status {old.get('status')} → 200")
    if new.get("redirects", 0) > 1 and old.get("redirects", 0) <= 1:
        reg("redirect_chain", f"{new['redirects']}-hop redirect chain")
    if new.get("status") != 200:
        return regs, fixes
    added = [f for f in ("noindex", "nofollow", "noarchive") if f in new.get("robots", "") and f not in old.get("robots", "")]
    if added:
        reg("robots_meta", f"now serves {', '.join(added)}")
    removed = [f for f in ("noindex",) if f in old.get("robots", "") and f not in new.get("robots", "")]
    if removed:
        fix("robots_meta", "noindex removed")
    if old.get("bytes") and new.get("bytes", 0) < old["bytes"] * 0.4:
        reg("bytes_drop", f"{old['bytes']:,} → {new['bytes']:,} bytes")
    if ua in AI_CRAWLERS and google_now:
        if new.get("shell") and not google_now.get("shell") and not old.get("shell"):
            reg("app_shell", f"empty app shell for {ua} ({new['text']:,} chars) while Googlebot gets {google_now['text']:,}")
        if google_now.get("status") == 200 and new.get("bytes", 0) < google_now.get("bytes", 0) * 0.5 and old.get("bytes", 0) >= google_now.get("bytes", 0) * 0.5:
            reg("ua_mismatch", f"{ua} gets {new['bytes']:,} bytes vs Googlebot {google_now['bytes']:,}")
    if old.get("shell") and not new.get("shell"):
        fix("app_shell", f"full page again ({new['text']:,} chars)")
    if old.get("canonical") and new.get("canonical") and norm_url(old["canonical"]) != norm_url(new["canonical"]):
        reg("canonical", f"canonical {old['canonical']} → {new['canonical']}")
    if old.get("jsonld", 0) > 0 and new.get("jsonld", 0) == 0:
        reg("jsonld_removed", f"JSON-LD blocks {old['jsonld']} → 0")
    elif old.get("jsonld", 0) == 0 and new.get("jsonld", 0) > 0:
        fix("jsonld_added", f"JSON-LD added ({', '.join(new.get('types', [])[:3])})")
    if old.get("faq") and not new.get("faq"):
        reg("faq_removed", "FAQPage schema gone")
    elif new.get("faq") and not old.get("faq"):
        fix("faq_added", "FAQPage schema added")
    if critical and old.get("org") and not new.get("org"):
        reg("org_removed", "Organization schema gone")
    if old.get("title") and not new.get("title"):
        reg("title_missing", "title missing")
    if old.get("h1") and not new.get("h1"):
        reg("h1_missing", "H1 missing")
    return regs, fixes


def _group(items: list[dict]) -> list[str]:
    """Group identical regressions: one line with the count and 3 example URLs."""
    by: dict[tuple, list[dict]] = {}
    for r in items:
        by.setdefault((r["code"], r.get("ua", "")), []).append(r)
    out = []
    for (code, ua), rows in sorted(by.items(), key=lambda kv: -len(kv[1])):
        urls = list(dict.fromkeys(r["url"] for r in rows))
        ex = ", ".join(urls[:3])
        who = f" ({ua})" if ua else ""
        out.append(f"{len(urls)} pages{who}: {rows[0]['text']} — e.g. {ex}" if len(urls) > 1 else f"{urls[0]}{who}: {rows[0]['text']}")
    return out


FIX_TEXT = {
    "status": "restore HTTP 200", "redirect_chain": "collapse the redirect chain to one hop",
    "robots_meta": "remove the robots noindex/nofollow/noarchive", "bytes_drop": "restore the full HTML",
    "app_shell": "serve the server-rendered page to AI crawlers", "ua_mismatch": "serve AI crawlers the same HTML as Googlebot",
    "canonical": "point the canonical back at the page itself", "jsonld_removed": "restore the JSON-LD blocks",
    "faq_removed": "restore the FAQPage schema", "org_removed": "restore Organization schema",
    "title_missing": "restore the <title>", "h1_missing": "restore the H1", "robots_txt": "remove the Disallow for AI crawlers in robots.txt",
    "sitemap_drop": "put the URLs back in the sitemap", "llms_drop": "put the URLs back in llms.txt", "llms_404": "fix or remove dead llms.txt links",
}


def run(ctx: Ctx, site: Site) -> dict:
    day, log = ctx.day, ctx.log
    log(f"[{site.domain}] crawler monitor")
    robots = read_robots(site)
    sitemap_failures: list[str] = []
    sitemap = read_sitemaps(site, robots, failures=sitemap_failures)
    llms = read_llms(site)
    llms_main = next((l for l in llms if l.url.endswith("llms.txt") and l.status == 200), None)
    llms_urls = set().union(*(l.urls for l in llms if l.status == 200)) if llms else set()
    sd = load_search(site.domain)
    demand = {k: sd.page_value(v["url"]) for k, v in sd.pages.items()}
    for k, v in sd.bing_pages.items():
        demand[k] = demand.get(k, 0) + v.get("clicks", 0)
    cited = _cited_counts(site.domain, day)
    urls, full_set = build_page_set(site, sitemap, demand, cited, day)
    log(f"[{site.domain}] {len(sitemap)} sitemap URLs, checking {len(urls)} today ({len(full_set)} with every crawler)")

    jobs = [(u, ua) for u in urls for ua in (CRAWLERS if u in full_set else ("Googlebot", "GPTBot"))]
    fetched = dict(zip(jobs, pmap(lambda j: fetch_as(j[0], j[1], timeout=20), jobs, workers=site.concurrency)))
    facts = {f"{u}|{ua}": quick_facts(f) for (u, ua), f in fetched.items()}
    unverifiable, vantage_why = vantage_check(site, facts, log)
    if unverifiable:
        jobs = [j for j in jobs if j[0] not in unverifiable]
        facts = {k: v for k, v in facts.items() if k.split("|")[0] not in unverifiable}

    # ---------- baseline ----------
    bpath = store.data("crawl", f"{site.domain}.json")
    rpath = store.data("crawl", f"{site.domain}-rows.json")
    base = store.read_json(bpath)
    if base is not None and "rows" not in base:
        base["rows"] = store.read_json(rpath, {}) or {}
    robots_known = robots.status != 0 and robots.status not in BLOCK_STATUS and robots.status < 500
    if not robots_known and base:  # refused or down: yesterday's rules still stand, nothing to compare
        robots_state = {k: base.get(k) for k in ("robots_status", "robots_text", "blocked_ai")}
    else:
        robots_state = {"robots_status": robots.status, "robots_text": robots.text[:20000], "blocked_ai": robots.blocked_ai("/")}
    now_state = {
        **robots_state,
        "sitemap_urls": sorted(norm_url(u) for u in sitemap), "sitemap_complete": not sitemap_failures,
        "sitemap_failures": sitemap_failures[:20], "llms_urls": sorted(llms_urls),
        "llms_status": llms_main.status if llms_main else 0,
    }
    regs, fixes = [], []
    if base:
        old_rows = base.get("rows", {})
        for (u, ua) in jobs:
            new = facts[f"{u}|{ua}"]
            g = facts.get(f"{u}|Googlebot")
            r, fx = compare_fetch(u, ua, old_rows.get(f"{u}|{ua}"), new, g, u in full_set)
            regs += r
            fixes += fx
        newly_blocked = sorted(set(now_state["blocked_ai"] or []) - set(base.get("blocked_ai") or [])) if robots_known else []
        unblocked = sorted(set(base.get("blocked_ai") or []) - set(now_state["blocked_ai"] or [])) if robots_known else []
        if newly_blocked:
            regs.append({"code": "robots_txt", "url": f"https://{site.domain}/robots.txt", "ua": "", "text": f"robots.txt now disallows {', '.join(newly_blocked)}"})
        if unblocked:
            fixes.append({"code": "robots_txt", "url": f"https://{site.domain}/robots.txt", "ua": "", "text": f"robots.txt allows {', '.join(unblocked)} again"})
        if sitemap:  # an unreachable sitemap is not evidence that URLs were dropped
            dropped = sorted(set(base.get("sitemap_urls", [])) - set(now_state["sitemap_urls"]))
            if 0 < len(dropped) <= max(50, len(base.get("sitemap_urls", [])) // 2):
                regs += [{"code": "sitemap_drop", "url": "https://" + d, "ua": "", "text": "dropped from the sitemap"} for d in dropped]
        if llms_main and llms_main.status == 200 and base.get("llms_urls"):
            gone = sorted(set(base["llms_urls"]) - llms_urls)
            regs += [{"code": "llms_drop", "url": "https://" + d, "ua": "", "text": "dropped from llms.txt"} for d in gone[:200]]
        elif base.get("llms_status") == 200 and (not llms_main or llms_main.status != 200):
            regs.append({"code": "llms_drop", "url": f"https://{site.domain}/llms.txt", "ua": "", "text": f"llms.txt now returns {llms_main.status if llms_main else 'nothing'}"})
    # llms.txt links that do not resolve (rotating sample of 120 a day)
    llms_links = sorted({u for l in llms if l.status == 200 for _, u in l.links if site.owns(u)})
    if llms_links:
        start = (day.toordinal() * 120) % len(llms_links)
        sample = (llms_links + llms_links)[start:start + min(120, len(llms_links))]
        heads = pmap(lambda u: fetch(u, head=True, tries=2, timeout=15), sample, workers=site.concurrency)
        dead = [h.url for h in heads if h.status in (404, 410)]
        prev_dead = set((base or {}).get("llms_dead", []))
        regs += [{"code": "llms_404", "url": u, "ua": "", "text": "llms.txt link returns 404"} for u in dead if u not in prev_dead]
        now_state["llms_dead"] = sorted(set(dead) | (prev_dead - set(sample)))

    rows = dict((base or {}).get("rows", {}))
    rows.update(facts)
    live = {norm_url(u) for u in sitemap} | {norm_url(site.abs(p)) for p in site.critical_pages}
    rows = {k: v for k, v in rows.items() if norm_url(k.split("|")[0]) in live} if sitemap else rows
    first_run = base is None
    store.write_json(bpath, {"site": site.domain, "created": (base or {}).get("created", str(day)), "updated": str(day), **now_state})
    store.write_rows(rpath, dict(sorted(rows.items())))

    # ---------- page audit (Googlebot fetch) ----------
    audits = _audit_pages(ctx, site, fetched, facts, [u for u in urls if u not in unverifiable], sitemap, llms_urls if llms_main and llms_main.status == 200 else None, robots, sd)

    # ---------- change history ----------
    if regs or fixes:
        lines = [f"- {day} · {len(regs)} regressions · {len(fixes)} fixes"] + [f"  - REGRESSION {r['url']} · {r.get('ua', '')} · {r['text']}" for r in regs[:300]] + \
                [f"  - FIX {f['url']} · {f.get('ua', '')} · {f['text']}" for f in fixes[:100]]
        store.prepend_section(site.domain, "Crawler change history", lines, keep=1500)

    in_sitemap_share = 100.0
    llms_share = (100.0 * sum(1 for u in urls if norm_url(u) in llms_urls) / len(urls)) if (llms_urls and urls) else 0.0
    if unverifiable:
        store.add_action(site.domain, f"Bot protection stops the autopilot's crawler checks on {len(unverifiable)} page(s), so they were "
                         f"skipped: add a WAF rule that skips challenges when header {BYPASS_HEADER} equals the AEO_BYPASS_TOKEN secret",
                         "crawler monitor", "Owner", link=sorted(unverifiable)[0],
                         evidence=vantage_why, impact=150.0, when=day, key=f"crawler vantage {site.domain}")
    result = {"checked": len(urls) - len(unverifiable), "unverifiable": len(unverifiable),
              "fetches": len(jobs), "regressions": len(regs), "fixes": len(fixes), "first_run": first_run,
              "audited": len(audits), "llms_share": round(llms_share), "blocked_ai": now_state["blocked_ai"], "sitemap_urls": len(sitemap)}

    # ---------- post / DM / silence ----------
    details = ctx.master_link(site, "Crawler change history")
    if first_run:
        store.log_run("crawler", site.domain, f"baseline created: {len(urls) - len(unverifiable)} pages × crawlers"
                      + (f" ({len(unverifiable)} unverifiable from this runner)" if unverifiable else ""), day)
        result["post"] = None
        return result
    weekday = day.weekday()
    if regs:
        pages = len({r["url"] for r in regs})
        lines = [f"*AEO crawler check — {store.fmt_day(day)}* · {len(regs)} regressions on {pages} pages · {len(fixes)} fixed", "*Do next*"]
        grouped: dict[str, list[dict]] = {}
        for r in regs:
            grouped.setdefault(r["code"], []).append(r)
        for i, (code, rows_) in enumerate(sorted(grouped.items(), key=lambda kv: -len(kv[1]))[:3], 1):
            ex = rows_[0]
            target = ex["url"] if len(rows_) == 1 else f"{len({r['url'] for r in rows_})} pages, e.g. {', '.join(list(dict.fromkeys(r['url'] for r in rows_))[:2])}"
            ua = ex.get("ua") or "Googlebot"
            repro = f'curl -A "{CRAWLERS.get(ua, CRAWLERS["Googlebot"])}" {ex["url"]}' if ex["url"].startswith("http") else ""
            lines.append(f"{i}. Eng: {FIX_TEXT.get(code, 'fix')} on {target} — {ex['text']} — repro: {repro}")
        why = _group(regs)[3:7] + ([f"fixed: {f}" for f in _group(fixes)[:1]] if fixes else [])
        lines += ["*Why*"] + [f"• {w}" for w in why[:5]] + [f"Details → {details}"]
        result["post"] = publish(ctx, "crawler", site, lines)
        for code, rows_ in grouped.items():
            urls_ = list(dict.fromkeys(r["url"] for r in rows_))
            store.add_action(site.domain, f"{FIX_TEXT.get(code, 'fix')} on {len(urls_)} page(s), e.g. {urls_[0]}", "crawler monitor", "Eng",
                             link=urls_[0], evidence=rows_[0]["text"], impact=300.0, when=day, key=f"crawler {code} {day}")
        blocking = [r for r in regs if r["code"] in ("robots_meta", "app_shell", "robots_txt", "status") and
                    (r["code"] == "robots_txt" or norm_url(r["url"]) in {norm_url(site.abs(p)) for p in site.critical_pages} | {norm_url(site.home)}
                     or r.get("ua") in AI_CRAWLERS)]
        crit = [r for r in blocking if r["code"] == "robots_txt" or norm_url(r["url"]) in {norm_url(site.abs(p)) for p in site.critical_pages} | {norm_url(site.home)}]
        if crit or len({r["url"] for r in blocking if r["code"] in ("robots_meta", "app_shell")}) >= 3:
            r = (crit or blocking)[0]
            result["dm"] = owner_dm(ctx, "crawler", site, [
                f"{r['text']} on {len({x['url'] for x in blocking})} pages ({site.domain})",
                f"Post → reports/{day}/crawler.md",
                f"Eng: {FIX_TEXT.get(r['code'], 'fix')} — {r['url']}",
                f'curl -A "{CRAWLERS.get(r.get("ua") or "GPTBot", CRAWLERS["GPTBot"])}" {r["url"]}'])
    elif weekday == 0:
        last = _days_since_last_regression(site.domain, day)
        lines = [f"*AEO crawler check — {store.fmt_day(day)}* · {len(urls) - len(unverifiable)} pages × {len(CRAWLERS)} crawlers checked · 0 regressions",
                 "Do next: nothing." if not unverifiable else
                 f"Do next: Owner: let the autopilot runner past bot protection ({len(unverifiable)} pages unverifiable, see the action queue).",
                 f"sitemap coverage {in_sitemap_share:.0f}% · llms.txt coverage {llms_share:.0f}% · {last}"]
        result["post"] = publish(ctx, "crawler", site, lines)
    else:
        store.log_run("crawler", site.domain, f"no regressions on {len(urls) - len(unverifiable)} pages"
                      + (f"; {len(unverifiable)} unverifiable from this runner" if unverifiable else ""), day)
        result["post"] = None
    return result


def vantage_check(site: Site, facts: dict, log=print) -> tuple[set[str], str]:
    """URLs whose crawler fetches say more about this runner than about the page, and why.

    A crawler check sends a crawler's User-Agent from somewhere that is not the crawler's network.
    Two kinds of refusal therefore prove nothing about what the real crawler gets:
    - a challenge interstitial ("Just a moment..."): Cloudflare and similar verify crawlers by IP
      and let real ones skip it, while a crawler name from any other network looks like a fake bot;
    - a hard refusal that a normal browser fetch from the same runner gets too: the runner's IP is
      what is blocked.
    A hard refusal that a browser does not get is reported as a regression. Unverifiable pages keep
    yesterday's baseline row."""
    suspect = sorted({k.split("|")[0] for k, v in facts.items() if blocked(v)})
    if not suspect:
        return set(), ""
    challenged = {k.split("|")[0] for k, v in facts.items() if v.get("challenge")}
    hard = [u for u in suspect if u not in challenged]
    out, why = set(challenged), []
    if challenged:
        why.append(f"{len(challenged)} pages answer crawler User-Agents from this runner with a bot challenge")
    if hard:
        probe = hard[:3]
        control = dict(zip(probe, (quick_facts(f) for f in pmap(lambda u: fetch(u, tries=2, timeout=20), probe, workers=3))))
        if not all(blocked(c) for c in control.values()):
            rest = hard[3:]
            control.update(zip(rest, (quick_facts(f) for f in pmap(lambda u: fetch(u, tries=2, timeout=20), rest, workers=site.concurrency))))
        else:
            control.update({u: {"status": 403} for u in hard[3:]})  # the runner is refused: no need to ask again
        refused = {u for u, c in control.items() if blocked(c)}
        if refused:
            why.append(f"{len(refused)} pages refuse a normal browser from this runner too")
        out |= refused
    if out:
        log(f"[{site.domain}] {len(out)} pages unverifiable today: {'; '.join(why)}")
    return out, "; ".join(why)


def _days_since_last_regression(domain: str, day) -> str:
    for line in store.get_section(domain, "Crawler change history").splitlines():
        m = re.match(r"- (\d{4}-\d{2}-\d{2}) · (\d+) regressions", line)
        if m and int(m.group(2)) > 0:
            from datetime import date
            return f"{(day - date.fromisoformat(m.group(1))).days} days since the last regression"
    return "no regression recorded yet"


def _audit_pages(ctx: Ctx, site: Site, fetched: dict, facts: dict, urls: list[str], sitemap: dict,
                 llms_urls: set | None, robots, sd) -> dict:
    """Score every page fetched as Googlebot today and merge into data/audit/<domain>.json."""
    apath = store.data("audit", f"{site.domain}.json")
    known = store.read_json(apath, {}) or {}
    sitemap_norms = {norm_url(u) for u in sitemap}
    parsed = {}
    for u in urls:
        f = fetched.get((u, "Googlebot"))
        if f is None:
            continue
        if f.status == 200 and f.is_html:
            p = parse(u, f.text, f.status, f.headers)
        else:
            from ..page import PageFacts
            p = PageFacts(url=u, error=f.error)
        p.status, p.final_url, p.bytes, p.elapsed_ms, p.redirects = f.status, f.final_url, f.bytes, f.elapsed_ms, f.redirects
        parsed[u] = p
    # internal link graph across the merged audit (today's pages refresh their own out-links)
    links = {k: v.get("links", []) for k, v in known.items()}
    for u, p in parsed.items():
        links[norm_url(u)] = sorted({norm_url(x) for x in p.internal_links if norm_url(x) in sitemap_norms and norm_url(x) != norm_url(u)})
    inlinks = Counter(t for outs in links.values() for t in outs)
    complete = len(links) >= 0.8 * max(len(sitemap_norms), 1)
    for u, p in parsed.items():
        k = norm_url(u)
        gpt = facts.get(f"{u}|GPTBot", {})
        g = facts.get(f"{u}|Googlebot", {})
        pctx = PageContext(site=site, in_sitemap=k in sitemap_norms or not sitemap_norms,
                           in_llms=(k in llms_urls) if llms_urls is not None else None,
                           inlinks=inlinks.get(k, 0) if complete else None,
                           ai_blocked=robots.blocked_retrieval(urlsplit(u).path or "/"),
                           question=sd.top_query(u), today=ctx.day,
                           ai_shell=bool(gpt.get("shell") and not g.get("shell")), demand=sd.page_value(u))
        a = audit(p, pctx)
        known[k] = {
            "url": u, "checked": str(ctx.day), "kind": a.kind, "score": a.score, "parts": a.parts, "question": a.question,
            "issues": [asdict(i) for i in a.issues], "demand": round(sd.page_value(u), 1),
            "clicks": sd.pages.get(k, {}).get("clicks", 0) + sd.bing_pages.get(k, {}).get("clicks", 0),
            "impressions": sd.pages.get(k, {}).get("impressions", 0) + sd.bing_pages.get(k, {}).get("impressions", 0),
            "position": sd.pages.get(k, {}).get("position", 0),
            "title": p.title, "h1": p.h1, "meta_description": p.meta_description, "words": p.word_count, "faq": len(p.faq),
            "types": p.jsonld_types, "published": p.published, "modified": p.modified, "author": p.author,
            "stats": p.stats, "tables": p.tables, "lists": p.lists, "authority_links": p.authority_links,
            "affiliate_links": p.affiliate_links, "affiliate_unsponsored": p.affiliate_unsponsored, "ads": p.ads,
            "disclosure": p.disclosure, "email_capture": p.email_capture, "intro": p.intro[:600],
            "faq_pairs": [{"q": x.question, "a": x.answer} for x in p.faq[:8]],
            "status": p.status, "final_url": p.final_url or u, "redirects": p.redirects, "canonical": p.canonical,
            "inlinks": inlinks.get(k, 0), "links": links.get(k, []),
            "gptbot_status": gpt.get("status"), "gptbot_text": gpt.get("text"),
        }
    if sitemap_norms:
        known = {k: v for k, v in known.items() if k in sitemap_norms or k == norm_url(site.home)}
    store.write_rows(apath, known)
    return {norm_url(u): known.get(norm_url(u)) for u in parsed}
