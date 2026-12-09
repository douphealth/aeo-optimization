"""Google Search update awareness (contract: docs/engine-contracts.md, C1).

Reads the Google Search Status Dashboard (status.search.google.com/incidents.json) and the Search Central
changelog, so the rest of the engine knows when a core or spam update is pre-announced, rolling out or settling.
Google's guidance (developers.google.com/search/docs/ranking/stay-informed): wait until an update is complete,
plus at least a week of data, before judging a change. evaluation_hold applies it to core and spam updates and
counts the week in Search Console data days, not calendar days (the data lags about 3 days).

Daily and portfolio-wide, read-only on Google:
  data/google/updates.json                                  updates (kept past the feed's ~12 months) + the newest 60 docs items
  data/google/impact/<update-id>/<domain>.json              each site's before/after for a completed core or spam update,
  reports/<day>/google-update/<update-id>/<domain>.md       written once per update per site, from end + 7 days
  data/google/impact-held.json                              updates another update's hold keeps waiting, per site
  data/google/loss/<domain>.json                            weeks where impressions fell by half or more (16-month
                                                            history, searchdata.pull_history_16m), each marked with the
                                                            update windows that touched it (date_loss)
Overlapping updates are measured once: before and after windows stop short of other core and spam updates, and an
update with no clean window of its own is recorded as confounded, with no action.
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
from ..searchdata import LAG, folder

HOLD_DAYS_AFTER = 7   # Google: at least a week of post-rollout data
HOLD_KINDS = ("core", "spam")   # the wait rule covers every update on the Status Dashboard, spam updates included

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
# The release of a pre-announced update has no wording history yet, so RELEASED also takes the usual variants
# ("has begun rolling out", "Releasing ... today", "is rolling out now", "the rollout has started").
PREANNOUNCED = re.compile(r"\bpre-?announced\b|\bscheduled to (be released|roll out)\b", re.I)
RELEASED = re.compile(r"^\s*releas(ed|ing)\b|\b(began|begun|started|starting|is now|are now|is|are|now) rolling out\b"
                      r"|\brolling out (now|today)\b|\bhas (now )?(been )?released\b|\b(rollout|release) (has )?(started|begun|began)\b"
                      r"|\b(started|began|begun|beginning) (the |its )?(rollout|release)\b"
                      r"|\b(we|google) (have |has |just |today )?released\b|\b(we're|we are|google is) (now )?releasing\b"
                      r"|\b(is|are) (now )?live\b"
                      r"|\b(rollout|release) of\b[^.]{0,80}?\b((has|have) (now )?(started|begun)|began|started)\b", re.I)
POSTPONED = re.compile(r"\b(postpone|delay|reschedul)", re.I)
COMPLETE = re.compile(r"\brollout (was|is|has been) (now )?complete|\bfinished rolling out\b|\bcompleted? (the |its )?rollout\b", re.I)
# a text about a release still to come (a new date, a plan): never the release itself
NOT_YET = re.compile(r"\b(will|to) (now )?(be (released|rolling out|live)|roll out|begin|start|launch|release)\b"
                     r"|\bscheduled\b|\bnext (week|month)\b|\bupcoming\b|\bnot yet\b", re.I)
PRE_TEXT = re.compile(r"^\s*pre-?announc", re.I)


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
    text = lambda u: u.get("text") or ""
    say = lambda rx: next((u for u in texts if rx.search(text(u))), None)
    # the pre-announcement: a text that announces and does not say it released ("Released …, which we
    # pre-announced on November 24" is the release)
    is_pre = lambda t: bool(PREANNOUNCED.search(t)) and (not RELEASED.search(t) or bool(PRE_TEXT.match(t)))
    pre_at = next((i for i, u in enumerate(texts) if is_pre(text(u))), None)
    pre = texts[pre_at] if pre_at is not None else None
    later = texts[pre_at + 1:] if pre is not None else texts
    done = say(COMPLETE) or next((u for u in texts[1:] if u.get("status") == "AVAILABLE"), None)
    # the release is the first later text that says so. A release verb wins over a mention of the announcement,
    # the schedule or a delay ("The rollout was delayed and is now rolling out"); a postponement has none
    released = next((u for u in later if RELEASED.search(text(u)) and not is_pre(text(u))), None)
    if pre is not None and released is None:
        # a wording RELEASED does not know: the first later text that is not another announcement, a postponement,
        # a release still to come or the completion is taken as the release, so the rollout is held from that day
        released = next((u for u in later if u is not done and u.get("status") != "AVAILABLE"
                         and not any(rx.search(text(u)) for rx in (PREANNOUNCED, POSTPONED, NOT_YET, COMPLETE))), None)
    begin = _day(inc.get("begin"))
    end = _day(inc.get("end")) or (_day(done.get("when")) if done else None)
    if pre:
        # a pre-announced incident's begin is the announcement: its rollout starts with the release text. Without
        # one, begin counts only once Google has moved it past the announcement; the announcement day never does
        # (a pre window ending there would hold the rollout)
        announced_on = _day(pre.get("when"))
        start = _day(released.get("when")) if released else (begin if begin and announced_on and begin > announced_on else None)
    else:
        start = begin
    if end:
        state = "complete"
    elif start or not pre:
        state = "rolling_out"
    else:
        state = "preannounced"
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
    """Google's calendar week after a core or spam rollout (what the dashboard and standup show people). The
    engine's own hold, evaluation_hold, lasts until Search Console data covers that week, normally 3 days longer."""
    e = _d(u.get("end"))
    return u.get("kind") in HOLD_KINDS and e is not None and e < day < e + timedelta(days=HOLD_DAYS_AFTER)


def _eval_from(u: dict) -> str | None:
    """end + 7: the day that completes a week of post-rollout data."""
    e = _d(u.get("end"))
    return str(e + timedelta(days=HOLD_DAYS_AFTER)) if e else None


def _phase(day: date) -> tuple[str, dict | None]:
    """The update that matters most on `day`: a core or spam rollout, then a core or spam update settling, then any
    other rollout, then a pre-announcement."""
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


def data_through(domain: str | None, day: date) -> tuple[date, bool]:
    """(the newest Search Console data day, whether it was read): the domain's meta gsc.end (the window gsc
    analyses), else the newest date in its gsc_daily.csv. With no domain or no data: day - LAG, Search Console's
    usual lag (False)."""
    if domain:
        meta = store.read_json(folder(domain) / "meta.json", {}) or {}
        gsc = meta.get("gsc") if isinstance(meta, dict) else None
        d = _d(str(gsc.get("end") or "")) if isinstance(gsc, dict) else None
        if d is None:
            daily = _read_daily(domain)
            d = _d(max(daily)) if daily else None
        if d is not None:
            return d, True
    return day - timedelta(days=LAG), False


def _hold_reason(u: dict, day: date, through: date, known: bool) -> tuple[int, str]:
    """(0 rolling out | 1 settling, why) while `u` holds evaluation on `day`; (2, "") when it does not."""
    if u.get("kind") not in HOLD_KINDS:
        return 2, ""
    s, e = _d(u.get("start")), _d(u.get("end"))
    began = s
    if began is None and e is not None:   # a complete update whose release text was not recognised: start unknown
        began = _d(u.get("announced")) or e
    if began is None or began > day:
        return 2, ""
    name = u.get("name")
    if e is None:
        return 0, f"{name} rolling out: held until Search Console has {HOLD_DAYS_AFTER} days of data after it ends"
    ready = e + timedelta(days=HOLD_DAYS_AFTER)
    if day <= e:
        return 0, f"{name} rolling out until {e}: held until Search Console data reaches {ready}"
    if through >= ready:
        return 2, ""
    if known:
        return 1, f"{name} settling: held until Search Console data reaches {ready} (through {through} now)"
    return 1, f"{name} settling until {ready + timedelta(days=LAG)}, when Search Console data reaches {ready}"


def evaluation_hold(day: date, domain: str | None = None, skip: str | None = None) -> tuple[bool, str]:
    """True (with a reason) while a core or spam update rolls out, and after it ends until Search Console data
    reaches end + HOLD_DAYS_AFTER (Google: wait until the update is complete plus at least a week of data).

    The data day is the domain's newest Search Console day (data_through); with no domain, or no data, it is
    day - LAG, so the hold lasts until end + 10. `skip` leaves one update out (its own impact measurement)."""
    through, known = data_through(domain, day)
    found = sorted((_hold_reason(u, day, through, known) for u in _updates() if not skip or u.get("id") != skip),
                   key=lambda r: r[0])
    return (True, found[0][1]) if found and found[0][1] else (False, "")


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
        if u.get("kind") in HOLD_KINDS:
            text += f": search declines are held until Search Console has {HOLD_DAYS_AFTER} days of data after it ends"
    elif state == "settling":
        text = (f"{name} ended {short(u.get('end'))}, settling until {short(_eval_from(u))}: search declines held until "
                "Search Console data reaches it")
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


def _span(u: dict) -> tuple[date, date]:
    """An update's rollout as dates; one still rolling out runs on (date.max)."""
    return _d(u.get("start")), _d(u.get("end")) or date.max


def _carries(a: dict, b: dict) -> bool:
    """Of two updates whose rollouts overlap, True when `a` is the one whose measurement covers both: the one that
    ends last, then the one that started first, then the core update, then by id (so exactly one of them does)."""
    key = lambda u: (_span(u)[1], -_span(u)[0].toordinal(), u.get("kind") == "core", str(u.get("id")))
    return key(a) > key(b)


def _confounded(domain: str, u: dict, other: dict, why: str) -> dict:
    """The C1 impact record of an update that has no clean window of its own: no change, no pages, no action."""
    return {"site": domain, "update": u.get("name"), "confounded": other.get("name"), "pre": {}, "post": {},
            "change_pct": None, "pages": [], "note": f"Not measured on its own: {why}. Counted once, in that update's measurement."}


def _others(u: dict) -> list[dict]:
    """The other core and spam updates that have started (rolling out or complete)."""
    return [o for o in _updates() if o.get("id") != u.get("id") and o.get("kind") in IMPACT_KINDS and _d(o.get("start"))]


def measure_update(domain: str, u: dict) -> tuple[dict | None, str, dict | None]:
    """(C1 impact record, "", window details) for one completed update, or (None, why not yet, None).

    Pre window [start-28, start-1], post window [end+1, min(end+28, last data day)], compared as clicks per day.
    The post window needs a full week of data (Google: compare a week after the update with a week before it):
    with Search Console's 2-4 day lag that is a few days after end + 7.

    Other core and spam updates are counted once (docs/engine-contracts.md C1):
    - rollouts that overlap are measured once, by the update that ends last; the other one is confounded;
    - the post window stops the day before the next update starts; under 7 days left, this one is confounded;
    - the pre window stops after an earlier update when 7+ clean days remain, else it moves back to before that
      update, whose effect the change then includes (it is named in `includes` and the note).
    A confounded update gets a record with "confounded" (no change, no action), window details None."""
    start, end = _d(u.get("start")), _d(u.get("end"))
    daily = _read_daily(domain)
    if not daily:
        return None, "no Search Console daily data", None
    others = _others(u)
    inside = []   # rollouts overlapping this one: measured here, or this one is measured there
    for o in others:
        a, b = _span(o)
        if a <= end and b >= start:
            if _carries(o, u):
                return _confounded(domain, u, o, f"its rollout overlaps the {o.get('name')} ({a}..{'' if b == date.max else b}), "
                                                 "which ends later"), "", None
            inside.append(o)
    later = sorted((o for o in others if _span(o)[0] > end), key=lambda o: _span(o)[0])
    cut = _span(later[0])[0] - timedelta(days=1) if later else None
    if cut is not None and (cut - end).days < POST_MIN_DAYS:
        gap = (cut - end).days
        return _confounded(domain, u, later[0], f"the {later[0].get('name')} started {gap + 1} days after it ended, "
                                                f"leaving {gap} of {POST_MIN_DAYS} clean days after it"), "", None
    last = _d(max(daily))
    post_end = min(end + timedelta(days=POST_MAX_DAYS), last, cut or date.max)
    have = (post_end - end).days
    if have < POST_MIN_DAYS:
        return None, f"waiting: {max(have, 0)} of {POST_MIN_DAYS} post-update days in Search Console data (through {last})", None
    pe, ps = start - timedelta(days=1), start - timedelta(days=PRE_DAYS)
    included = list(inside)
    for _ in range(len(others) + 1):
        hits = [o for o in others if _span(o)[0] <= pe and _span(o)[1] >= ps]
        if not hits:
            break
        o = max(hits, key=lambda x: _span(x)[1])
        a, b = _span(o)
        if b < pe and (pe - b).days >= POST_MIN_DAYS:
            ps = b + timedelta(days=1)     # a clean week or more after it: the window starts the day after it ended
        else:
            pe = a - timedelta(days=1)     # too close: the window ends before it, and the change includes it
            ps = pe - timedelta(days=PRE_DAYS - 1)
            included.append(o)
    pre = _window(daily, ps, pe)
    post = _window(daily, end + timedelta(days=1), post_end)
    if pre is None:
        return None, f"no full before window ({ps}..{pe}) in Search Console data", None
    if post is None:
        return None, f"Search Console data has missing days in {end + timedelta(days=1)}..{post_end}", None
    change = _pct(post["clicks"] / post["days"], pre["clicks"] / pre["days"])
    week_b = _window(daily, pe - timedelta(days=6), pe)
    week_a = _window(daily, end + timedelta(days=1), end + timedelta(days=7))
    pages = _pages(domain, pre, post)
    note = (f"Clicks per day, {pre['days']} days before the rollout vs {post['days']} days after it ended (Search Console web "
            "search, all countries). The change coincides with the update window; it is not proof the update caused it.")
    names = sorted({o.get("name") for o in included})
    if names:
        note += (f" It includes the {', '.join(names)}: those rollouts fall between the two windows, so they are measured "
                 "here once, not separately.")
    if cut is not None and post_end == cut:
        note += f" The after window stops on {cut}, the day before the {later[0].get('name')} started."
    if pages is None:
        note += " No per-page daily data (gsc_page_daily.csv) for these dates."
    rec = {"site": domain, "update": u.get("name"), "pre": {k: pre[k] for k in ("start", "end", "clicks", "impressions")},
           "post": {k: post[k] for k in ("start", "end", "clicks", "impressions")}, "change_pct": change,
           "pages": pages or [], "note": note}
    if names:
        rec["includes"] = names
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


def _unmeasured(domain: str, u: dict) -> dict:
    """The C1 impact record of a completed update whose start Google's texts never gave: no windows, no action.
    Replaced by a measurement once the update has a start."""
    return {"site": domain, "update": u.get("name"), "unmeasured": "start unknown", "pre": {}, "post": {},
            "change_pct": None, "pages": [],
            "note": (f"Not measured: Google's status texts never said when the rollout started (announced {u.get('announced')}, "
                     f"complete {u.get('end')}), so there is no before window. Compare Search Console by hand around {u.get('url')}.")}


HELD = ("google", "impact-held.json")   # {update id: {domain: the last day another update's hold kept it unmeasured}}


def _held_on(uid: str, domain: str) -> date | None:
    doc = store.read_json(store.data(*HELD), {}) or {}
    row = doc.get(uid) if isinstance(doc, dict) else None
    return _d(str(row.get(domain) or "")) if isinstance(row, dict) else None


def _mark_held(uid: str, domain: str, day: date | None) -> None:
    """Record (day) or clear (None) that another update's hold kept `uid` from being measured on `domain`."""
    p = store.data(*HELD)
    doc = store.read_json(p, {}) or {}
    doc = doc if isinstance(doc, dict) else {}
    row = doc.get(uid) if isinstance(doc.get(uid), dict) else {}
    if day is None:
        if domain not in row:
            return
        row.pop(domain)
    else:
        row[domain] = str(day)
    if row:
        doc[uid] = row
    else:
        doc.pop(uid, None)
    store.write_json(p, doc)


def site_impact(ctx, site, day: date) -> dict:
    """Once per completed core or spam update and site, from end + HOLD_DAYS_AFTER days, and never while another
    update holds evaluation for the site (evaluation_hold). A confounded update gets its record and nothing else.

    IMPACT_MAX_AGE counts from the update's end, or from the last day another update's hold kept a measurable update
    waiting (data/google/impact-held.json): a hold never outlasts the age limit and drops the update unmeasured.
    A completed update with no known start gets a "start unknown" record instead of nothing."""
    out = {}
    for u in _updates():
        end = _d(u.get("end"))
        if u.get("kind") not in IMPACT_KINDS or u.get("state") != "complete" or not end:
            continue
        held_on = _held_on(u["id"], site.domain)
        if not end + timedelta(days=HOLD_DAYS_AFTER) <= day <= max(end, held_on or end) + timedelta(days=IMPACT_MAX_AGE):
            continue
        p = store.data("google", "impact", u["id"], f"{site.domain}.json")
        old = store.read_json(p, None) if p.exists() else None
        unmeasured = isinstance(old, dict) and bool(old.get("unmeasured"))
        if old is not None and not (unmeasured and _d(u.get("start"))):
            out[u["id"]] = f"not measured: {old['unmeasured']}" if unmeasured else "done"
            continue
        if not _d(u.get("start")):
            store.write_json(p, _unmeasured(site.domain, u))
            out[u["id"]] = "not measured: start unknown"
            continue
        rec, why, extra = measure_update(site.domain, u)
        if rec is None:
            out[u["id"]] = why
            continue
        if rec.get("confounded"):   # its change is counted in the other update's record: no report, no action
            store.write_json(p, rec)
            out[u["id"]] = f"confounded: {rec['confounded']}"
            continue
        # another update rolling out or settling now: judge nothing until it is done (the windows are already
        # clear of it, so waiting changes nothing but when the owner is asked to act)
        held, why = evaluation_hold(day, site.domain, skip=u["id"])
        if held:
            _mark_held(u["id"], site.domain, day)
            out[u["id"]] = f"held: {why}"
            continue
        _mark_held(u["id"], site.domain, None)
        rel = f"reports/{day}/google-update/{u['id']}/{site.domain}.md"
        action = ""
        pre_rate, post_rate = extra["pre"]["clicks"] / extra["pre"]["days"], extra["post"]["clicks"] / extra["post"]["days"]
        if rec["pre"]["clicks"] >= MIN_PRE_CLICKS and rec["change_pct"] is not None and rec["change_pct"] <= DROP_PCT:
            what = ("Check the pages that dropped against Google's spam policies" if u.get("kind") == "spam" else
                    "Self-assess the pages that dropped with Google's helpful-content questions (the engine already "
                    "compared the week after with the week before and lists the pages that lost clicks in the report)")
            from ..routing import update_pages_note    # the same page list reword_update_rows gives older rows
            action = f"{u.get('name')}: clicks per day fell {-rec['change_pct']:.0f}% ({pre_rate:.1f}→{post_rate:.1f}). {what}"
            top = ", ".join(f"{x['url']} {x['pre_clicks']}→{x['post_clicks']}" for x in rec["pages"][:3])
            store.add_action(site.domain, action, "updates", ctx.owner, link=ctx.link(rel),
                             evidence=(f"Search Console {rec['pre']['start']}..{rec['pre']['end']} {rec['pre']['clicks']} clicks vs "
                                       f"{rec['post']['start']}..{rec['post']['end']} {rec['post']['clicks']} clicks"
                                       + (f" · includes the {', '.join(rec['includes'])}" if rec.get("includes") else "")
                                       + (f" · top losses: {top}" if top else "")
                                       + (f" · {update_pages_note(rec['pages'])}" if rec.get("pages") else "")
                                       + f" · small position drops need no drastic action ({GUIDE['core']}) · unfair? Search Console "
                                       f"Submit feedback with {hashtag(u.get('name', ''))} ({GUIDE['feedback']}) · coincides with "
                                       "the update, not proof of cause"),
                             impact=round((pre_rate - post_rate) * 28, 1), when=day, key=f"google-update-{u['id']}")
        store.write_json(p, rec)
        store.write_text(store.path(*rel.split("/")), _report(u, rec, extra, action))
        out[u["id"]] = f"{rec['change_pct']:+.1f}% clicks per day" + (" · owner action" if action else "") if rec["change_pct"] is not None else "written"
    return out


# ---------------- dating a site's loss against the update windows ----------------

LOSS_BEFORE_WEEKS = 4
LOSS_AFTER_WEEKS = 4
LOSS_MIN_AFTER_WEEKS = 2
LOSS_MIN_WEEKLY_IMPR = 70      # 10 impressions a day before the drop, at least
LOSS_DROP_PCT = -50.0
LOSS_KEEP = 3


def _weekly(domain: str) -> tuple[list[dict], str]:
    """Full Monday-to-Sunday weeks of site totals, from the 16-month history when it exists, else gsc_daily.csv.
    Days inside the covered range without a row had no impressions and count as 0."""
    from ..searchdata import daily_16m
    rows, meta = daily_16m(domain)
    source = "gsc_daily_16m.csv"
    a, b = _d(meta.get("start")), _d(meta.get("end"))
    days = {r["date"]: (r["clicks"], r["impressions"]) for r in rows}
    if not days:
        source = "gsc_daily.csv (90 days)"
        days = {d: (v[0], v[1]) for d, v in _read_daily(domain).items()}
        a = b = None
    if not days:
        return [], ""
    a = a or _d(min(days))
    b = b or _d(max(days))
    first = a + timedelta(days=(7 - a.weekday()) % 7)       # the first Monday inside the range
    out = []
    w = first
    while w + timedelta(days=6) <= b:
        c = i = 0.0
        for n in range(7):
            v = days.get(str(w + timedelta(days=n)), (0.0, 0.0))
            c, i = c + v[0], i + v[1]
        out.append({"week_start": str(w), "clicks": int(round(c)), "impressions": int(round(i))})
        w += timedelta(days=7)
    return out, source


def date_loss(domain: str, day: date) -> dict | None:
    """The weeks where Search Console impressions stepped down by half or more (mean of the LOSS_AFTER_WEEKS weeks
    from it against the LOSS_BEFORE_WEEKS before it), each marked with the Google updates whose rollout touched that
    week or the one before. A coincidence in time, not proof of cause. None without daily data."""
    weeks, source = _weekly(domain)
    if not weeks:
        return None
    cands = []
    for i in range(LOSS_BEFORE_WEEKS, len(weeks) - LOSS_MIN_AFTER_WEEKS + 1):
        pre = weeks[i - LOSS_BEFORE_WEEKS:i]
        post = weeks[i:i + LOSS_AFTER_WEEKS]
        before = sum(w["impressions"] for w in pre) / len(pre)
        after = sum(w["impressions"] for w in post) / len(post)
        if before < LOSS_MIN_WEEKLY_IMPR:
            continue
        change = _pct(after, before)
        if change is not None and change <= LOSS_DROP_PCT:
            cands.append((change, i, before, after, pre, post))
    drops: list[dict] = []
    for change, i, before, after, pre, post in sorted(cands, key=lambda c: (c[0], c[1])):
        if any(abs(i - d["_i"]) < LOSS_BEFORE_WEEKS for d in drops):
            continue                    # the same step seen from a neighbouring week
        ws = _d(weeks[i]["week_start"])
        lo, hi = ws - timedelta(days=7), ws + timedelta(days=6)
        near = [u for u in _updates() if _d(u.get("start")) and _d(u["start"]) <= hi and (_d(u.get("end")) or day) >= lo]
        drops.append({"_i": i, "week_start": str(ws), "week_end": str(ws + timedelta(days=6)), "change_pct": change,
                      "impressions_per_week_before": round(before), "impressions_per_week_after": round(after),
                      "clicks_before": sum(w["clicks"] for w in pre), "clicks_after": sum(w["clicks"] for w in post),
                      "weeks_after": len(post), "updates": [u.get("name") for u in near],
                      "update_ids": [u.get("id") for u in near]})
        if len(drops) >= LOSS_KEEP:
            break
    held, why = evaluation_hold(day, domain)
    for d in drops:
        d.pop("_i")
        # a drop inside the newest weeks may be an update still settling: dated, not judged
        d["held"] = why if held and _d(d["week_start"]) >= day - timedelta(days=7 * (LOSS_AFTER_WEEKS + 1)) else ""
    return {"updated": str(day), "source": source, "start": weeks[0]["week_start"], "end": weeks[-1]["week_start"],
            "weeks": weeks, "drops": drops,
            "note": ("Weeks where impressions per week fell by half or more (4 weeks after vs 4 before), with the Google "
                     "updates rolling out that week or the week before. Coincidence in time, not proof of cause.")}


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
    loss = {}
    for site in sites:
        try:
            doc = date_loss(site.domain, day)
        except Exception as exc:   # one site's data must never stop the others
            ctx.log(f"[{site.domain}] updates loss dating FAILED: {type(exc).__name__}: {exc}")
            continue
        if doc is not None:
            store.write_json(store.data("google", "loss", f"{site.domain}.json"), doc)
            loss[site.domain] = [f"{d['week_start']} {d['change_pct']:+.0f}%" + (f" ({', '.join(d['updates'])})" if d["updates"] else "")
                                 for d in doc["drops"]]
    phase = phase_on(day)
    store.log_run("updates", "portfolio", f"{phase['state']}" + (f": {phase['update']}" if phase["update"] else "")
                  + (f" · {len(errors)} fetch errors" if errors else ""), day)
    return {"phase": phase["state"], "update": phase["update"], "updates": len(ups), "docs_new": len(new_docs(day)),
            "fetch_errors": errors, "impact": impact, "loss": loss}
