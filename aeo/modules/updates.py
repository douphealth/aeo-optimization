"""Google Search update awareness (contract: docs/engine-contracts.md, C1).

Reads the Google Search Status Dashboard (status.search.google.com/incidents.json) and the Search Central
changelog, so the rest of the engine knows when a core or spam update is pre-announced, rolling out or settling.
Google's guidance (developers.google.com/search/docs/ranking/stay-informed): wait until an update is complete,
plus at least a week of data, before judging a change.

Daily and portfolio-wide, read-only on Google:
  data/google/updates.json                      updates (kept past the feed's ~12 months) + the newest 60 docs items
  data/google/impact/<update-id>/<domain>.json  each site's before/after for a completed core or spam update,
  reports/<day>/google-update/<domain>.md       written once per update per site, from end + 7 days
A network failure keeps the previous file: the engine never forgets an update because Google was unreachable.
"""
from __future__ import annotations

import csv
import html
import json
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urldefrag

from .. import store
from ..http import fetch
from ..searchdata import folder

HOLD_DAYS_AFTER = 7   # Google: at least a week of post-rollout data

RANKING = "rGHU1u87FJnkP6W2GwMi"   # the dashboard's "Ranking" product
STATUS = "https://status.search.google.com/"
INCIDENTS = STATUS + "incidents.json"
FEEDS = {
    "docs": "https://developers.google.com/search/updates/search_docs_updates.rss",
    "blog": "https://developers.google.com/search/blog/feed.xml",
    "crawling": "https://developers.google.com/crawling/docs/changelog/crawling_docs_updates.rss",
}
SOURCE_LABEL = {"docs": "Search Central docs", "blog": "Search Central blog", "crawling": "Crawling docs"}
KEEP_DOCS = 60
NEW_DOC_DAYS = 14          # an unseen feed item older than this is old news that fell out of the kept 60, not new

GUIDE = {
    "core": "https://developers.google.com/search/docs/appearance/core-updates",
    "spam": "https://developers.google.com/search/docs/appearance/spam-updates",
    "spam_policies": "https://developers.google.com/search/docs/essentials/spam-policies",
    "stay": "https://developers.google.com/search/docs/ranking/stay-informed",
    "helpful": "https://developers.google.com/search/docs/fundamentals/creating-helpful-content",
    "feedback": "https://developers.google.com/search/docs/ranking/submit-feedback",
}
IMPACT_KINDS = ("core", "spam")   # web search updates: Discover traffic is not in the Search Console web data
PRE_DAYS = 28
POST_MAX_DAYS = 28
POST_MIN_DAYS = 7          # Google (core-updates): compare a full week after the rollout with a week before it
IMPACT_MAX_AGE = 60        # never evaluate an update that ended longer ago than this (first runs stay quiet)
DROP_PCT = -20.0
MIN_PRE_CLICKS = 20

# The dashboard's update texts are the only signal that tells a pre-announcement from a live rollout:
# "Preannounced the December 2026 core update ... scheduled to be released in December 2026."
# "Released the November 2026 core update ... The rollout may take up to 2 weeks to complete."
# "The rollout was complete as of November 24, 2026."
PREANNOUNCED = re.compile(r"\bpre-?announced\b|\bscheduled to (be released|roll out)\b", re.I)
RELEASED = re.compile(r"^\s*released\b|\b(began|started|is now|are now) rolling out\b|\bhas (now )?(been )?released\b", re.I)
COMPLETE = re.compile(r"\brollout (was|is|has been) (now )?complete|\bfinished rolling out\b|\bcompleted? (the |its )?rollout\b", re.I)


# ---------------- parsing ----------------

def _day(ts: str | None) -> str | None:
    """ISO timestamp -> UTC date string."""
    if not ts:
        return None
    try:
        t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return str((t.astimezone(timezone.utc) if t.tzinfo else t).date())


def kind_of(name: str) -> str:
    n = name.lower()
    if "discover" in n:   # "February 2026 Discover update" (its text calls it a Discover core update)
        return "discover"
    if "spam" in n:
        return "spam"
    if "core" in n:
        return "core"
    return "other"


def parse_incident(inc: dict) -> dict | None:
    """One Ranking incident as a C1 update record; None for other products (Serving, Crawling, Indexing)."""
    products = {p.get("id") for p in inc.get("affected_products") or []} | {inc.get("service_key")}
    if RANKING not in products:
        return None
    name = (inc.get("external_desc") or "").strip()
    texts = sorted(inc.get("updates") or [], key=lambda u: u.get("when") or "")
    say = lambda rx: next((u for u in texts if rx.search(u.get("text") or "")), None)
    pre, released = say(PREANNOUNCED), say(RELEASED)
    done = say(COMPLETE) or next((u for u in texts[1:] if u.get("status") == "AVAILABLE"), None)
    begin = _day(inc.get("begin"))
    end = _day(inc.get("end")) or (_day(done.get("when")) if done else None)
    if end:
        state = "complete"
    elif released or not pre:
        state = "rolling_out"
    else:
        state = "preannounced"
    # a pre-announced incident's begin is the announcement: its rollout starts with the "Released" text
    start = (_day(released.get("when")) if released else begin) if pre else begin
    if state == "preannounced":
        start = None
    return {"id": inc.get("id", ""), "name": name, "kind": kind_of(name), "state": state, "start": start, "end": end,
            "announced": _day(texts[0].get("when")) if texts else (begin or _day(inc.get("created"))),
            "url": STATUS + (inc.get("uri") or f"incidents/{inc.get('id', '')}")}


def parse_incidents(raw) -> list[dict]:
    if not isinstance(raw, list):
        raise ValueError("incidents.json is not a list")
    return [u for u in (parse_incident(i) for i in raw if isinstance(i, dict)) if u and u["id"]]


def _href(desc: str) -> str:
    m = re.search(r'href="(https://developers\.google\.com/[^"]+)"', desc or "")
    return html.unescape(m.group(1)) if m else ""


def parse_feed(text: str, source: str) -> list[dict]:
    """RSS 2.0 (or Atom) items as C1 docs records. Changelog items all link to the month's anchor on the
    changelog page, so their url is the first Google docs page the entry links to (the page that changed)."""
    root = ET.fromstring(text)
    out = []
    atom = "{http://www.w3.org/2005/Atom}"
    for it in root.iter("item"):
        title = " ".join((it.findtext("title") or "").split())
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate")
        try:
            d = parsedate_to_datetime(pub).date() if pub else None
        except (TypeError, ValueError):
            d = None
        if not (title and d):
            continue
        url = link
        if re.search(r"/(updates|changelog)\b[^#]*#", link):
            url = _href(it.findtext("description") or "") or link
        out.append({"date": str(d), "title": title[:200], "url": url, "source": source})
    for e in root.iter(atom + "entry"):
        title = " ".join((e.findtext(atom + "title") or "").split())
        link = e.find(atom + "link")
        d = _day(e.findtext(atom + "updated") or e.findtext(atom + "published"))
        if title and d:
            out.append({"date": d, "title": title[:200], "url": link.get("href", "") if link is not None else "", "source": source})
    return out


# ---------------- merging (history is kept) ----------------

def merge_updates(old: list[dict], new: list[dict]) -> list[dict]:
    """The feed covers ~12 months: what it no longer lists stays as stored; what it lists replaces the stored copy."""
    by_id = {u["id"]: u for u in old if u.get("id")}
    by_id.update({u["id"]: u for u in new})
    return sorted(by_id.values(), key=lambda u: u.get("start") or u.get("announced") or "", reverse=True)


def merge_docs(old: list[dict], new: list[dict], day: date, source: str) -> list[dict]:
    """Add one feed's items. first_seen is the day the engine first saw an item; on a source's first run it is the
    item's own date, so the first run does not report the whole feed as news."""
    key = lambda d: (d.get("source"), d.get("date"), d.get("title"))
    first_run = not any(d.get("source") == source for d in old)
    seen = {key(d): d for d in old}
    recent = str(day - timedelta(days=NEW_DOC_DAYS))
    for d in new:
        k = key(d)
        if k in seen:
            seen[k] = {**d, "first_seen": seen[k].get("first_seen") or d["date"]}
        else:
            fresh = not first_run and d["date"] >= recent
            seen[k] = {**d, "first_seen": str(day) if fresh else min(d["date"], str(day))}
    return sorted(seen.values(), key=lambda d: (d["date"], d.get("first_seen", "")), reverse=True)[:KEEP_DOCS]


# ---------------- readers ----------------

def _state() -> dict:
    return store.read_json(store.data("google", "updates.json"), {}) or {}


def _d(s: str | None) -> date | None:
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def _updates() -> list[dict]:
    return [u for u in _state().get("updates", []) if isinstance(u, dict)]


def _rolling(u: dict, day: date) -> bool:
    s, e = _d(u.get("start")), _d(u.get("end"))
    return bool(s) and s <= day and (e is None or day <= e)


def _settling(u: dict, day: date) -> bool:
    e = _d(u.get("end"))
    return u.get("kind") == "core" and e is not None and e < day < e + timedelta(days=HOLD_DAYS_AFTER)


def _eval_from(u: dict) -> str | None:
    e = _d(u.get("end"))
    return str(e + timedelta(days=HOLD_DAYS_AFTER)) if e else None


def _phase(day: date) -> tuple[str, dict | None]:
    """The update that matters most on `day`: a core or spam rollout, then a core update settling, then any other
    rollout, then a pre-announcement."""
    ups = _updates()
    rank = {"core": 0, "spam": 1}
    rolling = sorted((u for u in ups if _rolling(u, day)), key=lambda u: rank.get(u.get("kind"), 2))
    if rolling and rolling[0].get("kind") in rank:
        return "rolling_out", rolling[0]
    settling = [u for u in ups if _settling(u, day)]
    if settling:
        return "settling", settling[0]
    if rolling:
        return "rolling_out", rolling[0]
    pre = [u for u in ups if u.get("state") == "preannounced" and not u.get("start") and (_d(u.get("announced")) or day) <= day]
    if pre:
        return "preannounced", pre[0]
    return "quiet", None


def phase_on(day: date) -> dict:
    """{"state": "quiet"|"preannounced"|"rolling_out"|"settling", "update": name|None, "eval_from": "YYYY-MM-DD"|None,
    "url": str|None}. Missing data means quiet."""
    state, u = _phase(day)
    if u is None:
        return {"state": "quiet", "update": None, "eval_from": None, "url": None}
    return {"state": state, "update": u.get("name"), "eval_from": _eval_from(u) if state in ("rolling_out", "settling") else None,
            "url": u.get("url")}


def evaluation_hold(day: date) -> tuple[bool, str]:
    """True (with a reason) while a core update rolls out and until its end + HOLD_DAYS_AFTER days."""
    for u in _updates():
        if u.get("kind") != "core":
            continue
        if _rolling(u, day):
            return True, f"{u.get('name')} rolling out until {_eval_from(u) or f'{HOLD_DAYS_AFTER} days after it ends'}"
        if _settling(u, day):
            return True, f"{u.get('name')} settling until {_eval_from(u)}"
    return False, ""


def overlaps(start: date, end: date) -> list[dict]:
    """Core and spam update windows (rolling out or complete) that intersect [start, end]."""
    out = []
    for u in _updates():
        s, e = _d(u.get("start")), _d(u.get("end"))
        if u.get("kind") in ("core", "spam") and s and s <= end and (e or date.max) >= start:
            out.append(u)
    return out


def status_line(day: date) -> str:
    """The standup's one "Google:" line, or "" when nothing is happening."""
    state, u = _phase(day)
    if u is None:
        return ""
    short = lambda s: store.fmt_short(_d(s)) if _d(s) else "?"
    name = u.get("name")
    if state == "rolling_out":
        text = f"{name} rolling out since {short(u.get('start'))}"
        if u.get("kind") == "core":
            text += f": search declines are held until {HOLD_DAYS_AFTER} days after it ends"
    elif state == "settling":
        text = f"{name} ended {short(u.get('end'))}, settling until {short(_eval_from(u))}: search declines held until then"
    else:
        text = f"{name} pre-announced {short(u.get('announced'))}, no start date yet"
    text += f" · {u.get('url')}"
    if state != "preannounced":
        nxt = next((x for x in _updates() if x.get("state") == "preannounced" and not x.get("start")
                    and (_d(x.get("announced")) or day) <= day), None)
        if nxt:
            text += f" · next: {nxt.get('name')}, pre-announced"
    return f"Google: {text}"


def new_docs(day: date) -> list[dict]:
    """Search Central docs, blog and crawling changes first seen on `day` (the daily run before the standup), newest first."""
    docs = [d for d in _state().get("docs", []) if d.get("first_seen") == str(day)]
    return sorted(docs, key=lambda d: d.get("date", ""), reverse=True)


def doc_line(d: dict) -> str:
    return f"• {SOURCE_LABEL.get(d.get('source'), 'Google')} ({store.fmt_short(_d(d['date']))}): {d['title'][:110]} · {d['url']}"


def hashtag(name: str) -> str:
    """Google's feedback hashtag: "November 2026 core update" -> #NovemberCoreUpdate2026 (submit-feedback page)."""
    words = re.findall(r"[A-Za-z0-9]+", name)
    year = next((w for w in words if re.fullmatch(r"(19|20)\d\d", w)), "")
    return "#" + "".join(w[:1].upper() + w[1:] for w in words if w != year) + year


# ---------------- per-site impact of a completed update ----------------

def _read_daily(domain: str) -> dict[str, tuple[float, float, float]]:
    """date -> (clicks, impressions, position) from the property's daily totals."""
    p = folder(domain) / "gsc_daily.csv"
    if not p.exists():
        return {}
    with p.open(newline="", encoding="utf-8") as f:
        return {r["date"]: (float(r.get("clicks") or 0), float(r.get("impressions") or 0), float(r.get("position") or 0))
                for r in csv.DictReader(f) if r.get("date")}


def _window(daily: dict, a: date, b: date) -> dict | None:
    """Totals over [a, b]; None unless every day is present (never compare against a partial window)."""
    clicks = impr = wpos = 0.0
    d = a
    while d <= b:
        row = daily.get(str(d))
        if row is None:
            return None
        clicks, impr, wpos = clicks + row[0], impr + row[1], wpos + row[2] * row[1]
        d += timedelta(days=1)
    return {"start": str(a), "end": str(b), "clicks": int(round(clicks)), "impressions": int(round(impr)),
            "days": (b - a).days + 1, "position": round(wpos / impr, 1) if impr else None}


def _pct(post_rate: float, pre_rate: float) -> float | None:
    return None if pre_rate <= 0 else round((post_rate - pre_rate) / pre_rate * 100, 1)


def _pages(domain: str, pre: dict, post: dict) -> list[dict] | None:
    """Pages that lost the most clicks, from gsc_page_daily.csv; None when the file does not cover both windows."""
    p = folder(domain) / "gsc_page_daily.csv"
    if not p.exists():
        return None
    agg: dict[str, list[float]] = {}
    first = last = ""
    with p.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = r.get("date") or ""
            if not d:
                continue
            first, last = min(first or d, d), max(last, d)
            slot = 0 if pre["start"] <= d <= pre["end"] else 1 if post["start"] <= d <= post["end"] else None
            if slot is None:
                continue
            a = agg.setdefault(urldefrag(r.get("page", "")).url, [0.0, 0.0])
            a[slot] += float(r.get("clicks") or 0)
    if not first or first > pre["start"] or last < post["end"]:
        return None
    scale = post["days"] / pre["days"]
    rows = []
    for url, (b, a) in agg.items():
        loss = b * scale - a    # clicks the page would have had after the update at its old daily rate, minus what it got
        if url and loss >= 1:
            rows.append((loss, {"url": url, "pre_clicks": int(round(b)), "post_clicks": int(round(a)),
                                "change": _pct(a / post["days"], b / pre["days"])}))
    return [r for _, r in sorted(rows, key=lambda x: -x[0])[:25]]


def measure_update(domain: str, u: dict) -> tuple[dict | None, str, dict | None]:
    """(C1 impact record, "", window details) for one completed update, or (None, why not yet, None).

    Pre window [start-28, start-1], post window [end+1, min(end+28, last data day)], compared as clicks per day.
    The post window needs a full week of data (Google: compare a week after the update with a week before it):
    with Search Console's 2-4 day lag that is a few days after end + 7."""
    start, end = _d(u.get("start")), _d(u.get("end"))
    daily = _read_daily(domain)
    if not daily:
        return None, "no Search Console daily data", None
    last = _d(max(daily))
    post_end = min(end + timedelta(days=POST_MAX_DAYS), last)
    have = (post_end - end).days
    if have < POST_MIN_DAYS:
        return None, f"waiting: {max(have, 0)} of {POST_MIN_DAYS} post-update days in Search Console data (through {last})", None
    pre = _window(daily, start - timedelta(days=PRE_DAYS), start - timedelta(days=1))
    post = _window(daily, end + timedelta(days=1), post_end)
    if pre is None:
        return None, f"no full before window ({start - timedelta(days=PRE_DAYS)}..{start - timedelta(days=1)}) in Search Console data", None
    if post is None:
        return None, f"Search Console data has missing days in {end + timedelta(days=1)}..{post_end}", None
    change = _pct(post["clicks"] / post["days"], pre["clicks"] / pre["days"])
    week_b = _window(daily, start - timedelta(days=7), start - timedelta(days=1))
    week_a = _window(daily, end + timedelta(days=1), end + timedelta(days=7))
    pages = _pages(domain, pre, post)
    note = (f"Clicks per day, {pre['days']} days before the rollout vs {post['days']} days after it ended (Search Console web "
            "search, all countries). The change coincides with the update window; it is not proof the update caused it.")
    if pages is None:
        note += " No per-page daily data (gsc_page_daily.csv) for these dates."
    rec = {"site": domain, "update": u.get("name"), "pre": {k: pre[k] for k in ("start", "end", "clicks", "impressions")},
           "post": {k: post[k] for k in ("start", "end", "clicks", "impressions")}, "change_pct": change,
           "pages": pages or [], "note": note}
    return rec, "", {"pre": pre, "post": post, "week": (week_b, week_a)}


def _guidance(u: dict) -> list[str]:
    tag = hashtag(u.get("name", ""))
    out = [f"- Wait until the update is complete plus at least a week of data before judging: {GUIDE['stay']}"]
    if u.get("kind") == "spam":
        out.append(f"- Check the pages that dropped against Google's spam policies: {GUIDE['spam_policies']} (spam updates: {GUIDE['spam']})")
    else:
        out += [f"- Compare a week after the update with a week before it; find the pages and queries that dropped. A small "
                f"position drop (Google's example: 2 to 4) needs no drastic action; a large one needs a deeper assessment: {GUIDE['core']}",
                f"- Self-assess the most affected pages, and the site as a whole, with Google's helpful-content questions: {GUIDE['helpful']}"]
    out.append(f"- If the change seems unfair, including its impact on a UK market you serve: Search Console > Submit feedback with "
               f"{tag}. Google reviews feedback in aggregate; it does not adjust rankings for individual URLs: {GUIDE['feedback']}")
    return out


def _report(u: dict, rec: dict, extra: dict, action: str) -> str:
    pre, post = extra["pre"], extra["post"]
    wb, wa = extra["week"]
    rate = lambda w: w["clicks"] / w["days"]
    lines = [f"# {u.get('name')} — {rec['site']}", "", "*Do next*",
             f"1. owner: {action}" if action else
             f"1. nothing to act on: clicks per day {rec['change_pct'] if rec['change_pct'] is not None else 'n/a'}% "
             f"(an action needs {DROP_PCT:.0f}% or worse with {MIN_PRE_CLICKS}+ clicks before)", "",
             f"Rollout: {u.get('start')} to {u.get('end')} · {u.get('url')}",
             f"Before: {pre['start']}..{pre['end']} ({pre['days']} days): {pre['clicks']} clicks ({rate(pre):.1f}/day), "
             f"{pre['impressions']} impressions, position {pre['position']}",
             f"After: {post['start']}..{post['end']} ({post['days']} days): {post['clicks']} clicks ({rate(post):.1f}/day), "
             f"{post['impressions']} impressions, position {post['position']}",
             f"Change: {rec['change_pct']:+.1f}% clicks per day" if rec["change_pct"] is not None else "Change: n/a (0 clicks before)"]
    if wb and wa:
        lines.append(f"Week vs week (Google's suggested check): {wb['start']}..{wb['end']} {wb['clicks']} clicks vs "
                     f"{wa['start']}..{wa['end']} {wa['clicks']} clicks")
    lines += ["", "## Pages that lost the most clicks"]
    if rec["pages"]:
        lines += ["", "| page | clicks before | clicks after | change per day |", "|---|---|---|---|"]
        lines += [f"| {p['url']} | {p['pre_clicks']} | {p['post_clicks']} | "
                  f"{'n/a' if p['change'] is None else format(p['change'], '+.0f') + '%'} |" for p in rec["pages"]]
    else:
        lines.append("No per-page daily data for these dates: open Search Console > Performance > Pages and compare the two windows.")
    lines += ["", "## Google's guidance", *_guidance(u), "", rec["note"]]
    return "\n".join(lines) + "\n"


def site_impact(ctx, site, day: date) -> dict:
    """Once per completed core or spam update and site, from end + HOLD_DAYS_AFTER days."""
    out = {}
    for u in _updates():
        end = _d(u.get("end"))
        if u.get("kind") not in IMPACT_KINDS or u.get("state") != "complete" or not (_d(u.get("start")) and end):
            continue
        if not end + timedelta(days=HOLD_DAYS_AFTER) <= day <= end + timedelta(days=IMPACT_MAX_AGE):
            continue
        p = store.data("google", "impact", u["id"], f"{site.domain}.json")
        if p.exists():
            out[u["id"]] = "done"
            continue
        rec, why, extra = measure_update(site.domain, u)
        if rec is None:
            out[u["id"]] = why
            continue
        rel = f"reports/{day}/google-update/{site.domain}.md"
        action = ""
        pre_rate, post_rate = extra["pre"]["clicks"] / extra["pre"]["days"], extra["post"]["clicks"] / extra["post"]["days"]
        if rec["pre"]["clicks"] >= MIN_PRE_CLICKS and rec["change_pct"] is not None and rec["change_pct"] <= DROP_PCT:
            what = ("Check the pages that dropped against Google's spam policies" if u.get("kind") == "spam" else
                    "Compare the week after with the week before, list the pages and queries that dropped, "
                    "self-assess them with Google's helpful-content questions")
            action = f"{u.get('name')}: clicks per day fell {-rec['change_pct']:.0f}% ({pre_rate:.1f}→{post_rate:.1f}). {what}"
            top = ", ".join(f"{x['url']} {x['pre_clicks']}→{x['post_clicks']}" for x in rec["pages"][:3])
            store.add_action(site.domain, action, "updates", ctx.owner, link=ctx.link(rel),
                             evidence=(f"Search Console {rec['pre']['start']}..{rec['pre']['end']} {rec['pre']['clicks']} clicks vs "
                                       f"{rec['post']['start']}..{rec['post']['end']} {rec['post']['clicks']} clicks"
                                       + (f" · top losses: {top}" if top else "")
                                       + f" · small position drops need no drastic action ({GUIDE['core']}) · unfair? Search Console "
                                       f"Submit feedback with {hashtag(u.get('name', ''))} ({GUIDE['feedback']}) · coincides with "
                                       "the update, not proof of cause"),
                             impact=round((pre_rate - post_rate) * 28, 1), when=day, key=f"google-update-{u['id']}")
        store.write_json(p, rec)
        store.write_text(store.path(*rel.split("/")), _report(u, rec, extra, action))
        out[u["id"]] = f"{rec['change_pct']:+.1f}% clicks per day" + (" · owner action" if action else "") if rec["change_pct"] is not None else "written"
    return out


# ---------------- run ----------------

def _now() -> str:
    return store.now().strftime("%Y-%m-%dT%H:%M:%SZ")


def run(ctx, sites=None) -> dict:
    """Daily, portfolio-wide: refresh data/google/updates.json (read-only on Google)."""
    day = ctx.day
    sites = list(ctx.cfg.sites if sites is None else sites)
    old = _state()
    ups, docs, fetched = old.get("updates", []), old.get("docs", []), old.get("fetched")
    errors, changed = [], False
    r = fetch(INCIDENTS)
    try:
        if not r.ok:
            raise ValueError(r.error or f"HTTP {r.status}")
        ups, fetched, changed = merge_updates(ups, parse_incidents(json.loads(r.text))), _now(), True
    except (ValueError, TypeError, AttributeError) as exc:   # keep the stored updates: never forget one on a bad fetch
        errors.append(f"incidents.json: {exc}")
    for source, url in FEEDS.items():
        r = fetch(url)
        try:
            if not r.ok:
                raise ValueError(r.error or f"HTTP {r.status}")
            docs, changed = merge_docs(docs, parse_feed(r.text, source), day, source), True
        except (ValueError, ET.ParseError) as exc:
            errors.append(f"{source} feed: {exc}")
    if changed:
        store.write_json(store.data("google", "updates.json"), {"fetched": fetched, "updates": ups, "docs": docs})
    for e in errors:
        ctx.log(f"updates: kept the previous data/google/updates.json for this source: {e}")
    impact = {}
    for site in sites:
        try:
            res = site_impact(ctx, site, day)
        except Exception as exc:   # one site's data must never stop the others
            res = {"error": f"{type(exc).__name__}: {exc}"}
            ctx.log(f"[{site.domain}] updates impact FAILED: {res['error']}")
        if res:
            impact[site.domain] = res
    phase = phase_on(day)
    store.log_run("updates", "portfolio", f"{phase['state']}" + (f": {phase['update']}" if phase["update"] else "")
                  + (f" · {len(errors)} fetch errors" if errors else ""), day)
    return {"phase": phase["state"], "update": phase["update"], "updates": len(ups), "docs_new": len(new_docs(day)),
            "fetch_errors": errors, "impact": impact}
