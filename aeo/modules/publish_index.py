"""Skill: AEO Publish-to-Index Pipeline (daily, afternoon).

What went live: sitemap URLs that are new, or whose <lastmod> moved, since the previous run (these
sites publish through WordPress, not a repository). Each is fetched as Googlebot and GPTBot and
checked for indexability, metadata, schema, sitemap and llms.txt coverage. Report-only by default;
with submit_to_index on, URLs that pass go to IndexNow (owned hosts only, existing key only), and
Search Console inspection reports whether Google has indexed them. "Indexed" is counted only when
inspection confirms it.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlsplit

import requests

from .. import store
from ..config import Site, norm_url
from ..discover import read_llms, read_robots, read_sitemaps
from ..http import fetch, fetch_as, pmap
from ..page import parse
from ..searchdata import google_info, google_session, gsc_property, SC
from . import Ctx, publish

INDEXNOW = "https://api.indexnow.org/indexnow"


def check_url(site: Site, url: str, in_sitemap: bool, in_llms: bool | None) -> dict:
    g = fetch_as(url, "Googlebot")
    gpt = fetch_as(url, "GPTBot")
    res = {"url": url, "googlebot": "fail", "gptbot": "fail", "schema": [], "sitemap": in_sitemap, "llms": in_llms, "fixes": []}
    if g.status != 200 or not g.is_html:
        res["fixes"].append(f"restore HTTP 200 (Googlebot got {g.status or g.error})")
        return res
    p = parse(url, g.text, g.status, g.headers)
    p.final_url = g.final_url
    q = parse(url, gpt.text, gpt.status, gpt.headers) if gpt.status == 200 and gpt.is_html else None
    fx = res["fixes"]
    if p.noindex:
        fx.append("remove noindex")
    if not p.canonical or norm_url(p.canonical) != norm_url(g.final_url):
        fx.append("make the canonical self-referencing")
    if not p.title:
        fx.append("add a <title>")
    elif len(p.title) > 65:
        fx.append(f"shorten the title ({len(p.title)} chars)")
    if not p.meta_description:
        fx.append("add a meta description")
    elif len(p.meta_description) > 165:
        fx.append(f"shorten the meta description ({len(p.meta_description)} chars)")
    if len(p.h1s) != 1:
        fx.append(f"use exactly one H1 (found {len(p.h1s)})")
    if p.jsonld_errors:
        fx.append("fix JSON-LD that does not parse")
    is_post = bool(p.published) or p.word_count >= 600
    if is_post and not p.has_type("Article", "BlogPosting", "NewsArticle", "Review", "HowTo", "Recipe"):
        fx.append("add Article/BlogPosting schema")
    if len(p.faq) >= 2 and not p.has_type("FAQPage"):
        fx.append(f"add FAQPage schema ({len(p.faq)} Q&A visible)")
    if p.og_image:
        og = fetch(p.og_image, head=True, tries=1, timeout=15)
        if og.status != 200:
            fx.append(f"fix og:image ({og.status or og.error})")
    else:
        fx.append("set an og:image")
    gpt_ok = q is not None and q.text_chars > 1500 and not q.noindex
    if not gpt_ok:
        fx.append(f"serve GPTBot the full page ({q.text_chars if q else gpt.status} chars)")
    brand_ok = any(b.lower() in (p.title + " " + p.og_title + " " + " ".join(str(b2.get('name', '')) for b2 in p.schema_of('Organization', 'WebSite'))).lower()
                   for b in site.brand_names)
    if not brand_ok:
        fx.append(f'write the brand as "{site.brand_names[0]}" in the title or schema')
    internal = [u for u in p.internal_links if norm_url(u) != norm_url(url)][:8]
    dead = [h.url for h in pmap(lambda u: fetch(u, head=True, tries=1, timeout=12), internal, workers=4) if h.status in (404, 410)]
    if dead:
        fx.append(f"fix {len(dead)} broken internal link(s), e.g. {dead[0]}")
    if not in_sitemap:
        fx.append("add to the sitemap")
    if in_llms is False:
        fx.append("add to llms.txt")
    res.update({"googlebot": "pass" if not p.noindex else "fail", "gptbot": "pass" if gpt_ok else "fail",
                "schema": p.jsonld_types[:4], "title": p.title})
    return res


def indexnow_submit(site: Site, urls: list[str], log=print) -> str:
    key = os.environ.get("INDEXNOW_KEY", "").strip()
    if not key:
        return "skipped: no INDEXNOW_KEY"
    by_host: dict[str, list[str]] = {}
    for u in urls:
        host = urlsplit(u).netloc
        if site.owns(host):  # never submit third-party URLs
            by_host.setdefault(host, []).append(u)
    codes = []
    for host, batch in by_host.items():
        kf = fetch(f"https://{host}/{key}.txt", tries=2)
        if kf.status != 200 or kf.text.strip() != key:
            codes.append(f"{host}: key file missing")
            continue
        try:
            r = requests.post(INDEXNOW, json={"host": host, "key": key, "keyLocation": f"https://{host}/{key}.txt", "urlList": batch[:10000]},
                              headers={"Content-Type": "application/json; charset=utf-8"}, timeout=60)
            codes.append(str(r.status_code))
        except requests.RequestException as exc:
            codes.append(type(exc).__name__)
    return ",".join(codes) or "nothing to submit"


def inspect(site: Site, urls: list[str], log=print) -> dict[str, str]:
    if not google_info() or not urls:
        return {}
    try:
        sess = google_session(SC)
        prop = gsc_property(sess, site)
    except Exception as exc:
        log(f"[{site.domain}] inspection unavailable: {exc}")
        return {}
    if not prop:
        return {}
    out = {}
    for u in urls[:50]:
        try:
            r = sess.post("https://searchconsole.googleapis.com/v1/urlInspection/index:inspect", json={"inspectionUrl": u, "siteUrl": prop}, timeout=90)
            if r.status_code == 429:
                out[u] = "quota"
                break
            s = r.json().get("inspectionResult", {}).get("indexStatusResult", {})
            out[u] = "indexed" if s.get("verdict") == "PASS" else (s.get("coverageState") or s.get("verdict") or f"HTTP {r.status_code}")
        except Exception as exc:
            out[u] = type(exc).__name__
    return out


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    spath = store.data("publish", f"{site.domain}.json")
    state = store.read_json(spath, {}) or {}
    robots = read_robots(site)
    sitemap = read_sitemaps(site, robots)
    if not sitemap:
        store.log_run("publish_index", site.domain, "sitemap unreachable; nothing checked", day)
        return {"urls": 0}
    known: dict[str, str] = state.get("known", {})
    since = state.get("last_run") or (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    changed = []
    for u, e in sitemap.items():
        k = norm_url(u)
        if not site.owns(u):
            continue
        if known and k not in known:
            changed.append(u)
        elif e.lastmod and e.lastmod != known.get(k) and (e.lastmod >= since[:10] if not known else True):
            changed.append(u)
    store.write_json(spath, {"last_run": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "known": {norm_url(u): e.lastmod for u, e in sitemap.items()}}, indent=None)
    if not changed:
        store.log_run("publish_index", site.domain, "no public URLs changed", day)
        return {"urls": 0}
    changed = changed[:40]
    llms = read_llms(site)
    llms_ok = any(l.status == 200 for l in llms)
    llms_urls = set().union(*(l.urls for l in llms if l.status == 200)) if llms_ok else set()
    results = pmap(lambda u: check_url(site, u, True, (norm_url(u) in llms_urls) if llms_ok else None), changed, workers=min(site.concurrency, 3))
    passing = [r["url"] for r in results if not r["fixes"] or all(f.startswith(("add to llms", "shorten", "set an og", "write the brand")) for f in r["fixes"])]
    submit = "report-only"
    if ctx.cfg.submit_for(site):
        submit = indexnow_submit(site, passing, ctx.log)
    gsc = inspect(site, [r["url"] for r in results], ctx.log)
    indexed = sum(1 for v in gsc.values() if v == "indexed")
    need_fix = [r for r in results if r["fixes"]]
    log_lines = [f"- {day} published {r['url']}; indexing: IndexNow {submit if r['url'] in passing else 'skipped'}, GSC {gsc.get(r['url'], 'not inspected')}"
                 + (f"; fixes: {'; '.join(r['fixes'])}" if r["fixes"] else "") for r in results]
    store.prepend_section(site.domain, "Changelog", log_lines, keep=1500)
    head = f"*Publish-to-index — {store.fmt_short(day)}* · {len(results)} URLs live · {indexed} indexed · {len(need_fix)} need a fix"
    if not need_fix:
        lines = [head, "Do next: nothing.", f"{len(results)} URLs passed every check · IndexNow {submit}"]
    else:
        lines = [head, "*Do next*"]
        for i, r in enumerate(need_fix[:3], 1):
            owner = "Eng" if any(w in r["fixes"][0] for w in ("schema", "canonical", "noindex", "200", "GPTBot", "H1", "sitemap", "llms")) else "agent"
            lines.append(f"{i}. {owner}: {r['fixes'][0]} — {r['url']}")
        lines.append("*Why*")
        for r in sorted(results, key=lambda r: -len(r["fixes"]))[:5]:
            lines.append(f"• {r['url']} · Googlebot {r['googlebot']} · GPTBot {r['gptbot']} · schema {'/'.join(r['schema']) or 'none'} · "
                         f"sitemap {'pass' if r['sitemap'] else 'fail'} · llms {'n/a' if r['llms'] is None else ('pass' if r['llms'] else 'fail')} · "
                         f"IndexNow {submit} · GSC {gsc.get(r['url'], 'n/a')}")
        if len(results) > 5:
            lines.append(f"{len(results) - len(need_fix)} more passed all checks")
        lines.append(f"Details → {ctx.master_link(site, 'Changelog')}")
    # one tracker row per kind of fix, not per URL
    groups: dict[str, list[str]] = {}
    for r in need_fix:
        for fx in r["fixes"]:
            kind = re.sub(r"\s*\(.*?\)|, e\.g\. \S+|\d+", "", fx).strip()
            groups.setdefault(kind, []).append(r["url"])
    for kind, urls in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:4]:
        store.add_action(site.domain, f"{kind} on {len(urls)} new/updated page(s), e.g. {urlsplit(urls[0]).path}", "publish-to-index", "Eng",
                         link=urls[0], evidence=f"{day}: {len(urls)} pages", impact=10.0 + 2 * len(urls), when=day, key=f"publish {kind}")
    return {"urls": len(results), "need_fix": len(need_fix), "indexed": indexed, "submit": submit, "post": publish(ctx, "publish-index", site, lines)}
