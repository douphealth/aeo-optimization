"""Render the AEO master doc per site (master/<domain>.md) from data/. Never hand-edit it: the
sections are views of the records each module owns, re-rendered after every run.
"""
from __future__ import annotations

from collections import Counter
from datetime import timedelta

from . import store
from .config import Config, Site
from .modules.answers import is_reused

SECTION_ORDER = ["90-day plan", "Crawler change history", "Changelog", "Entity audit", "Comparison gaps", "Citation targets",
                 "Weekly results", "Reddit log", "Cited Reddit threads (weekly)"]
SECTION_LIMIT = {"Crawler change history": 60, "Changelog": 80, "Citation targets": 120, "Reddit log": 30}


def _status(site: Site, day) -> list[str]:
    audit = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    arts = [r for r in audit.values() if r.get("kind") == "article"]
    answers, reused = [], 0
    for back in range(7):
        for a in store.read_jsonl(store.data("answers", site.domain, f"{day - timedelta(days=back)}.jsonl")):
            if is_reused(a):        # a copy of another call's answer: not a fresh answer or citation
                reused += 1
            elif not a.get("error"):
                answers.append(a)
    alerts = [a for a in store.alerts(site.domain) if a["date"] >= str(day - timedelta(days=7))]
    c = Counter(a["type"] for a in alerts)
    base = store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}
    lines = [f"- AEO page score: {sum(r['score'] for r in arts) / len(arts):.0f}/100 over {len(arts)} articles" if arts else "- AEO page score: not audited yet",
             f"- AI answers (7 days): {len(answers)} · named {sum(1 for a in answers if a.get('named'))} · cited {sum(1 for a in answers if a.get('cited'))}"
             + (f" · {reused} reused {'copy' if reused == 1 else 'copies'} not counted" if reused else ""),
             f"- Alerts (7 days): {c['LOST NAME'] + c['LOST CITE']} lost · {c['TAKEOVER']} takeovers · {c['WIN']} wins · {c['NEW SOURCE']} new sources",
             f"- Crawlers: {len(base.get('sitemap_urls', []))} sitemap URLs · AI tokens blocked in robots.txt: {', '.join(base.get('blocked_ai', [])) or 'none'} · "
             f"llms.txt {base.get('llms_status', 'n/a')}",
             f"- Open actions: {len(store.countable(store.open_actions(site.domain)))}"]
    idx = store.read_json(store.data("indexation", f"{site.domain}.json"), {}) or {}
    if idx.get("total"):
        c = idx.get("counts", {})
        lines.append(f"- Google index: {idx['indexed']}/{idx['total']} sitemap URLs indexed ({idx['rate']:.0%}) · "
                     f"{c.get('crawled', 0)} crawled-not-indexed · {c.get('discovered', 0)} discovered · {c.get('unknown', 0)} unknown "
                     f"(inspected {idx.get('inspected', '')})")
    g = store.read_json(store.data("gsc", f"{site.domain}.json"), {}) or {}
    if g.get("summary"):
        s = g["summary"]
        lines.append(f"- Search Console {g['window'][0]}..{g['window'][1]}: {s.get('clicks', 0)} clicks · {s.get('impressions', 0)} impressions · "
                     f"position {s.get('position') or 0:.1f} · {len(g.get('items', []))} findings ({g.get('mode', '')})")
    p = store.read_json(store.data("plan", f"{site.domain}.json"), {}) or {}
    if p.get("headline"):
        lines.append(f"- 90-day plan: +{p['headline']['adjusted_monthly_clicks']:.0f} organic clicks/month est. (non-overlapping, after confidence haircuts)")
    return lines


def render(cfg: Config, site: Site, day) -> str:
    out = [f"# {site.brand_names[0]} — AEO master doc", "",
           f"_Generated {day} from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/{site.domain}.yaml, "
           f"or close actions with `python -m aeo done <id>`._", "", "## Status at a glance", ""] + _status(site, day)
    rows = [r for r in store.actions() if r["site"] == site.domain]
    open_rows = sorted([r for r in rows if r["status"] != "done"], key=lambda r: (-(r.get("impact") or 0), r["added"]))
    done_rows = sorted([r for r in rows if r["status"] == "done"], key=lambda r: r.get("done", ""), reverse=True)[:30]
    out += ["", "## Action tracker", "", "| # | Action | Source | Owner | Status | Added | Done |", "|---|---|---|---|---|---|---|"]
    out += [f"| {r['id']} | {r['action'].replace('|', '/')[:160]} | {r['source']} | {r['owner']} | {r['status']} | {r['added']} | {r.get('done', '')} |" for r in open_rows + done_rows]
    alerts = sorted(store.alerts(site.domain), key=lambda a: a["date"], reverse=True)
    alerts = [a for a in alerts if a["date"] >= str(day - timedelta(days=60))]
    out += ["", "## Alert log", "", "_Newest first. LOST NAME / LOST CITE / TAKEOVER / WIN / NEW SOURCE from the daily lost-citation alert._", ""]
    out += [f"- {a['date']} · {a['type']} · {a['engine']} · \"{a.get('question', '')}\" · {a.get('detail', '')} · fix: {a.get('fix', '')} · status: {a.get('status', 'open')}" for a in alerts[:300]]
    for name in SECTION_ORDER:
        body = store.get_section(site.domain, name)
        if body.strip():
            lines = body.splitlines()
            limit = SECTION_LIMIT.get(name)
            if limit and len(lines) > limit:
                lines = lines[:limit] + [f"_… {len(lines) - limit} older lines in data/sections/{site.domain}/_"]
            out += ["", f"## {name}", ""] + lines
    months = sorted(store.data("sections", site.domain).glob("answerability-*.md")) if store.data("sections", site.domain).exists() else []
    if months:
        out += ["", "## Docs answerability", "", f"Latest pass: [{months[-1].stem}](../data/sections/{site.domain}/{months[-1].name})"]
        reviewed = (store.read_json(store.data("answerability", f"{site.domain}.json"), {}) or {}).get("reviewed", [])
        out += ["", "### Reviewed", ""] + [f"- https://{u}" for u in reviewed[:200]]
    return "\n".join(out).rstrip() + "\n"


def render_all(cfg: Config, sites: list[Site], day) -> None:
    for s in sites:
        store.write_text(store.path("master", f"{s.domain}.md"), render(cfg, s, day))
    index = ["# AEO master docs", "", "| Site | Open actions | Doc |", "|---|---|---|"]
    index += [f"| {s.name} | {len(store.countable(store.open_actions(s.domain)))} | [{s.domain}.md]({s.domain}.md) |" for s in cfg.sites]
    store.write_text(store.path("master", "README.md"), "\n".join(index) + "\n")
