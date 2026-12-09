"""Skill: AI Citation Target Hunt (weekly, Tuesday).

Finds pages AI engines cite for the site's questions, classifies them with the rubric, scores them,
rechecks listed/contacted rows, and queues the best for human-reviewed outreach. Read-only on every
third party: it never contacts, submits or posts anything.

Priority score = min(cites, 6) x 2 + engines x 1.5 + topic fit x 3 + feasibility (High 6, Medium 3, Low 1)
P1 = High feasibility and score >= 17; P2 = score >= 14; P3 = the rest.

No self-post routes (LinkedIn, Substack, Quora, Medium, dev.to, Pinterest posts by the owner): Google says seeking
inauthentic mentions across the web is not as helpful as it may seem
(https://developers.google.com/search/docs/fundamentals/ai-optimization-guide). Every pitch offers original data or
first-hand material, and a paid placement is an ad whose link must carry rel="sponsored"
(https://developers.google.com/search/docs/crawling-indexing/qualify-outbound-links).
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .. import store
from ..compare import competitor_domains
from ..config import Site, clean_url, host_of
from ..http import fetch, pmap
from . import Ctx, publish
from .answers import load_answers, named

FEAS_POINTS = {"High": 6, "Medium": 3, "Low": 1}
LISTICLE = re.compile(r"\b(best|top\s?\d+|\d+\s+best|reviews?|alternatives?|vs\.?|versus|compared|comparison|roundup|picks|ranked|ultimate list|tools for)\b", re.I)
NOT_POSSIBLE_HOST = re.compile(r"(\.gov|\.edu|\.ac\.[a-z]{2}|\.mil|wikipedia\.org|wikimedia\.org|amazon\.|ebay\.|walmart\.|etsy\.|apple\.com|google\.com|bing\.com|microsoft\.com|vertexaisearch)$", re.I)
CHANNELS = {"reddit.com": ("Reddit thread", "High"), "youtube.com": ("YouTube creator", "Medium")}
# platforms where the only route is the owner posting about their own site: ruled out
SELF_POST = ("medium.com", "dev.to", "linkedin.com", "substack.com", "quora.com", "pinterest.com")
PAID = re.compile(r"sponsored (post|content|listing)|paid (placement|listing|review)|advertise with us|featured listing|media kit|"
                  r"pricing for (listing|placement)|submit .{0,20}\$\d", re.I)
SPONSORED_DOC = "https://developers.google.com/search/docs/crawling-indexing/qualify-outbound-links"
OFFER = ("offer original data or first-hand material only: your own test notes, measurements or photos on {topic}; "
         "no pitch without it")


def offer(site: Site, paid: bool) -> str:
    """What every pitch must carry; a paid placement is an ad and needs rel=sponsored on its link."""
    text = OFFER.format(topic=(site.topics[0] if site.topics else site.name))
    return text + (f'. Paid placement: an ad, so the link must carry rel="sponsored" ({SPONSORED_DOC})' if paid else "")


def topic_fit(text: str, site: Site) -> int:
    t = text.lower()
    core = site.topics[:2] or [site.name]
    adjacent = site.topics[2:]
    if any(all(w in t for w in c.lower().split()[:2]) for c in core):
        return 3
    if any(all(w in t for w in c.lower().split()[:2]) for c in adjacent):
        return 2
    return 1


def contact_route(url: str, html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    routes = {"submit": "", "write": "", "email": "", "contact": ""}
    for a in soup.find_all("a", href=True):
        href, text = a["href"], a.get_text(" ", strip=True).lower()
        blob = (href + " " + text).lower()
        if "cdn-cgi/l/email-protection" in href or "github.com/contact" in href:
            continue
        if not routes["submit"] and re.search(r"(submit|list your|add your|suggest a|get listed)", blob):
            routes["submit"] = urljoin(url, href)
        elif not routes["write"] and re.search(r"(write for us|contribute|guest post|contributor)", blob):
            routes["write"] = urljoin(url, href)
        elif not routes["email"] and href.startswith("mailto:"):
            routes["email"] = href[7:].split("?")[0]
        elif not routes["contact"] and re.search(r"/contact", href.lower()):
            routes["contact"] = urljoin(url, href)
    for k in ("submit", "write", "email", "contact"):
        if routes[k]:
            return f"{k}: {routes[k]}"
    return "None found yet. Find a verified address before emailing"


def classify(url: str, title: str, site: Site, competitors: list[str], fetched_ok: bool, has_write: bool) -> tuple[str, str]:
    """Return (type, feasibility) where feasibility is High | Medium | Low | Low odds | Not possible."""
    host = host_of(url)
    path = urlsplit(url).path.lower()
    if site.owns(host):
        return "owned", "Not possible"
    if any(host == ch or host.endswith("." + ch) for ch in SELF_POST):
        return "Self-post platform", "Not possible"
    for ch, (kind, feas) in CHANNELS.items():
        if host == ch or host.endswith("." + ch):
            if ch == "reddit.com" and "/comments/" not in path:
                return "Reddit (non-thread)", "Not possible"
            return kind, feas
    if host == "github.com" or host.endswith(".github.com"):
        return ("Awesome list", "High") if "awesome" in path else ("Vendor repo", "Not possible")
    if NOT_POSSIBLE_HOST.search(host):
        return "Institution/platform", "Not possible"
    if any(c.lower().strip(".") in host for c in competitors if "." in c):
        return ("Competitor listicle", "Low odds") if LISTICLE.search(title) else ("Competitor page", "Not possible")
    if re.search(r"(directory|listing|/submit|/tools/|/apps/)", path):
        return "Directory", "High"
    if LISTICLE.search(title):
        feas = "High" if fetched_ok else "Medium"
        return "Listicle/review", feas
    if has_write:
        return "Outlet taking contributions", "Medium"
    if not fetched_ok:
        return "Article (not verified)", "Medium"
    return "Article", "Low"


def score(cites: int, engines: int, fit: int, feasibility: str) -> float:
    return min(cites, 6) * 2 + engines * 1.5 + fit * 3 + FEAS_POINTS.get(feasibility, 0)


def priority(feasibility: str, s: float) -> str:
    if feasibility == "High" and s >= 17:
        return "P1"
    return "P2" if s >= 14 else "P3"


def _fresh_articles(ctx: Ctx, site: Site) -> list[dict]:
    """Up to 2 Claude web searches for best-of articles from the last 30 days (needs ANTHROPIC_API_KEY)."""
    from ..llm import ask_with_search, has_search
    if not has_search() or not site.topics:   # web search is Anthropic only: another provider cannot stand in
        return []
    out = []
    for topic in site.topics[:2]:
        try:
            res = ask_with_search(f"Find best-of, top-list and alternatives articles about {topic} published in the last 30 days. List each article's title and URL.",
                                  ctx.cfg.drafting_model, "low")
        except Exception as exc:
            ctx.log(f"[{site.domain}] fresh-article search failed: {exc}")
            continue
        out += [{"url": c["url"], "title": c.get("title", ""), "fresh": True} for c in res["citations"] + res["sources"]]
    return out


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    tpath = store.data("targets", f"{site.domain}.json")
    state = store.read_json(tpath, {}) or {}
    rows: list[dict] = state.get("rows", [])
    covered = state.get("covered_through")
    start = date.fromisoformat(covered) + timedelta(days=1) if covered else day - timedelta(days=92)
    end = day - timedelta(days=1)
    if (end - start).days > 91:
        start = end - timedelta(days=91)
    if getattr(ctx.cfg, "ai_off", False):   # the owner's no-AI decision: nothing is asked, nothing raised
        store.log_run("citation_hunt", site.domain, "not used (owner decision: no AI provider)", day)
        return {"targets": 0, "not_used": "owner decision"}
    if not ctx.cfg.live_engines:      # nothing measures citations: log the run, post nothing
        store.log_run("citation_hunt", site.domain, "no answer engines configured; lists unchanged", day)
        return {"targets": 0, "skipped": "no engines"}
    answers = [a for a in load_answers(site.domain, start, end, fresh_only=True) if not a.get("error")]
    if not answers:
        lines = ["Do next: nothing; the tracker collected no fresh answers to read.",
                 f"Citation hunt — {store.fmt_short(day)} · tracker returned no fresh answers for {start}–{end}; lists unchanged"]
        return {"targets": 0, "post": publish(ctx, "citation-hunt", site, lines)}

    grouped: dict[str, dict] = {}
    for a in answers:
        for c in a.get("citations", []):
            k = clean_url(c["url"])
            g = grouped.setdefault(k, {"url": c["url"], "title": c.get("title", ""), "cites": 0, "engines": set(), "questions": set()})
            g["cites"] += 1
            g["engines"].add(a["engine"])
            g["questions"].add(a["question"])
    new_source_domains = {al.get("domain") for al in store.alerts(site.domain) if al.get("type") == "NEW SOURCE" and str(start) <= al["date"] <= str(end)}
    for g in grouped.values():
        g["from_alert"] = host_of(g["url"]) in new_source_domains
    for fa in _fresh_articles(ctx, site):
        grouped.setdefault(clean_url(fa["url"]), {"url": fa["url"], "title": fa["title"], "cites": 1, "engines": set(), "questions": set(), "fresh": True})

    known = {clean_url(r["url"]) for r in rows}
    excluded = set(state.get("excluded_domains", []))
    low_odds = set(state.get("low_odds_domains", []))
    competitors = list(dict.fromkeys(site.competitors + competitor_domains(answers, site)))
    owned, ruled_out, low, new_excluded, new_low, candidates = [], 0, [], set(), set(), []
    for k, g in grouped.items():
        host = host_of(g["url"])
        if site.owns(host):
            owned.append(g["url"])
            continue
        if k in known:
            continue
        if host in excluded:
            ruled_out += 1
            continue
        if host in low_odds:
            low.append(host)
            continue
        candidates.append(g)
    candidates.sort(key=lambda g: -g["cites"])
    candidates = candidates[:80]

    def review(g):
        f = fetch(g["url"], timeout=20, tries=2)
        ok = f.status == 200 and f.is_html
        html = f.text if ok else ""
        title = g["title"] if g["title"] and "." not in g["title"][-5:] else ""
        if ok:
            m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
            title = re.sub(r"\s+", " ", m.group(1)).strip()[:140] if m else title
        has_write = bool(re.search(r"write for us|guest post|contribute", html, re.I)) if ok else False
        paid = bool(PAID.search(html)) if ok else False
        kind, feas = classify(g["url"], title or g["url"], site, competitors, ok, has_write)
        fit = topic_fit(title + " " + (html[:5000] if ok else ""), site)
        s = score(g["cites"], len(g["engines"]), fit, feas) if feas in FEAS_POINTS else 0
        return {"url": g["url"], "domain": host_of(g["url"]), "title": title or g["url"], "cites": g["cites"], "engines": sorted(g["engines"]),
                "type": kind, "feasibility": feas, "fit": fit, "score": s, "priority": priority(feas, s) if feas in FEAS_POINTS else "",
                "contact": contact_route(f.final_url or g["url"], html) if ok and feas in FEAS_POINTS else ("Not verified" if not ok else ""),
                "brand_present": named(re.sub(r"<[^>]+>", " ", html), site) if ok else False, "fresh": g.get("fresh", False),
                "paid": paid, "offer": offer(site, paid), "status": "Not started", "added": str(day), "verified": ok}

    reviewed = pmap(review, candidates, workers=4)
    targets = [r for r in reviewed if r["feasibility"] in FEAS_POINTS]
    for r in reviewed:
        if r["feasibility"] == "Low odds":
            low.append(r["domain"])
            new_low.add(r["domain"])
        elif r["feasibility"] == "Not possible":
            ruled_out += 1
            if r["type"] in ("Institution/platform", "Competitor page", "Vendor repo", "Self-post platform"):
                new_excluded.add(r["domain"])
    targets.sort(key=lambda r: ({"P1": 0, "P2": 1, "P3": 2}[r["priority"]], -r["score"]))

    # recheck contacted/replied and listed rows
    listed_now, dropped = [], []
    recheck = [r for r in rows if r.get("status") in ("Contacted", "Replied")] + \
              sorted([r for r in rows if r.get("status") == "Listed"], key=lambda r: r.get("checked", ""))[:40]
    for r, f in zip(recheck, pmap(lambda r: fetch(r["url"], timeout=20, tries=2), recheck, workers=4)):
        present = f.status == 200 and named(re.sub(r"<[^>]+>", " ", f.text), site)
        if r["status"] in ("Contacted", "Replied") and present:
            r["status"] = "Listed"
            listed_now.append(r)
        elif r["status"] == "Listed" and (f.status in (404, 410) or (f.status == 200 and not present) or (f.final_url and host_of(f.final_url) != host_of(r["url"]))):
            r["status"] = "Dropped"
            dropped.append(r)
        r["checked"] = str(day)

    rows = targets + rows
    queue = state.get("queue", [])
    queued_urls = {clean_url(q["url"]) for q in queue}
    picks = [t for t in targets if t["priority"] == "P1"]
    picks += [t for t in targets if t["priority"] == "P2"][:max(0, 15 - len(picks))]
    picks += dropped
    added_q = []
    next_n = max([q["n"] for q in queue] or [0]) + 1
    for t in picks[:40]:
        if clean_url(t["url"]) in queued_urls:
            continue
        nxt = ("owner to review why the listing was removed" if t in dropped
               else f"{ctx.owner} review; agent can draft the pitch once you name the original data or first-hand material it offers")
        added_q.append({"n": next_n, "url": t["url"], "title": t["title"], "type": t["type"], "cites": t["cites"],
                        "contact": t.get("contact", ""), "offer": t.get("offer") or offer(site, bool(t.get("paid"))),
                        "status": f"Not started. Next: {nxt}", "added": str(day)})
        next_n += 1
    queue += added_q
    state.update({"covered_through": str(end), "rows": rows, "queue": queue,
                  "excluded_domains": sorted(excluded | new_excluded), "low_odds_domains": sorted(low_odds | new_low)})
    state.setdefault("weekly_log", []).insert(0, f"{day} · window {start}–{end} · {len(candidates)} new URLs · {len(targets)} targets "
                                                 f"({sum(t['priority'] == 'P1' for t in targets)} P1/{sum(t['priority'] == 'P2' for t in targets)} P2/"
                                                 f"{sum(t['priority'] == 'P3' for t in targets)} P3) · {len(set(low))} low odds · {ruled_out} ruled out · "
                                                 f"{len(listed_now)} Listed · {len(dropped)} Dropped · {len(owned)} owned URLs cited")
    store.write_json(tpath, state)
    block = [f"### {store.fmt_short(day)}, {day.year}: {len(targets)} new targets ({start}–{end})"]
    block += [f"- **{t['priority']} · {t['feasibility']} · {t['type']}** · [{t['domain']}: {t['title'][:70]}]({t['url']}) · "
              f"{'fresh' if t['fresh'] else str(t['cites']) + ' cites'} ({', '.join(t['engines'])}) · Contact: {t['contact']}"
              f"{' · paid placement: rel=sponsored' if t.get('paid') else ''} · Status: Not started" for t in targets[:60]]
    block.append(f"Every pitch: {offer(site, False)}. Paid placements are ads: rel=\"sponsored\" ({SPONSORED_DOC})")
    if not targets:
        block.append("No new targets this week")
    block += [f"Low odds this week: {', '.join(sorted(set(low))) or 'none'}", f"New low-odds domains: {', '.join(sorted(new_low)) or 'none'}",
              f"Ruled out: {ruled_out}", f"New excluded domains: {', '.join(sorted(new_excluded)) or 'none'}",
              f"Dropped: {', '.join(r['url'] for r in dropped) or 'none'}"]
    store.prepend_section(site.domain, "Citation targets", block, keep=2000)

    p1 = sum(1 for t in targets if t["priority"] == "P1")
    lines = ["Do next"]
    if added_q:
        top = targets[0] if targets else added_q[0]
        lines.append(f"1. {ctx.owner}: review outreach rows {added_q[0]['n']}–{added_q[-1]['n']} · {top['domain']} ({top['cites']} cites) · "
                     f"each pitch offers your own data or first-hand material; paid = rel=\"sponsored\" · {ctx.link(f'data/targets/{site.domain}.json')}")
    else:
        lines.append("1. nothing new to review")
    if dropped:
        lines.append(f"2. {ctx.owner}/agent: draft re-pitch for {dropped[0]['url']} (listing dropped)")
    lines.append(f"Citation hunt — {store.fmt_short(day)} · {len(targets)} new targets ({p1} P1) · {len(added_q)} queued for human review · "
                 f"{len(listed_now)} went Listed · {len(dropped)} Dropped")
    lines.append("Why")
    for t in targets[:5]:
        lines.append(f"• [{t['domain']}: {t['title'][:60]}]({t['url']}) · {t['cites']} cites ({', '.join(t['engines'])}) · {t['priority']} · {t['type']}")
    lines.append(f"Details → {ctx.master_link(site, 'Citation targets')}")
    return {"targets": len(targets), "p1": p1, "queued": len(added_q), "post": publish(ctx, "citation-hunt", site, lines)}
