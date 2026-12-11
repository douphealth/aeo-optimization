"""Google update awareness (contract C1): the Search Status Dashboard and Search Central feeds parsed offline from
trimmed real copies (tests/fixtures/google, fetched 2026-12-01), the hold and overlap readers, per-site impact,
and how gsc, impact and the standup use them. No network."""
from __future__ import annotations

import copy
import csv
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from aeo import store
from aeo.config import Config, Site
from aeo.http import Fetched
from aeo.modules import Ctx, updates

FIX = Path(__file__).resolve().parent / "fixtures" / "google"
SITE = Site(domain="example.com", name="Example", brand_names=["Example"])
NOV, DEC = "WLxcJyC6jMWMfryxsKMc", "AXrqxXXdtSjj3672ux7X"
# the crawling changelog's newest item on 2026-12-01, in the feed's own shape
CRAWL_RSS = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Crawling docs</title><item>
<title>Added a page about the Google-Extended product token</title><link>https://developers.google.com/search/updates#november-2026</link>
<description>&lt;a href=&quot;https://developers.google.com/crawling/docs/google-extended&quot;&gt;Google-Extended&lt;/a&gt;</description>
<pubDate>Tue, 24 Nov 2026 00:00:00 +0000</pubDate></item></channel></rss>"""


def _incidents() -> list[dict]:
    return json.loads((FIX / "incidents.json").read_text(encoding="utf-8"))


def _feeds(incidents=None, fail=()) -> dict:
    """url -> Fetched, as the real endpoints answer."""
    ok = lambda url, text: Fetched(url=url, status=200, text=text)
    docs = (FIX / "search_docs_updates.rss").read_text(encoding="utf-8")
    blog = (FIX / "blog_feed.xml").read_text(encoding="utf-8")
    out = {updates.INCIDENTS: ok(updates.INCIDENTS, json.dumps(_incidents() if incidents is None else incidents)),
           updates.FEEDS["docs"]: ok(updates.FEEDS["docs"], docs), updates.FEEDS["blog"]: ok(updates.FEEDS["blog"], blog),
           updates.FEEDS["crawling"]: ok(updates.FEEDS["crawling"], CRAWL_RSS)}
    for url in fail:
        out[url] = Fetched(url=url, error="ConnectionError")
    return out


def _ctx(day: date, sites=(SITE,)) -> Ctx:
    return Ctx(cfg=Config(sites=list(sites)), day=day, drafter=None, log=lambda *a: None, deliver=False)


def _run(monkeypatch, day: date, responses: dict, sites=(SITE,)) -> dict:
    monkeypatch.setattr(updates, "fetch", lambda url, **kw: responses[url])
    return updates.run(_ctx(day, sites), list(sites))


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


# ---------------- parsing the real feeds ----------------

def test_parses_the_real_status_dashboard():
    ups = {u["id"]: u for u in updates.parse_incidents(_incidents())}
    assert len(ups) == 5                                       # the Serving incident is not a Ranking update
    dec, nov = ups[DEC], ups[NOV]
    # pre-announced 2026-11-24: begin is set, but only the "Preannounced" text exists, so it has not started
    assert (dec["state"], dec["start"], dec["end"], dec["announced"], dec["kind"]) == ("preannounced", None, None, "2026-11-24", "core")
    assert dec["url"] == "https://status.search.google.com/incidents/AXrqxXXdtSjj3672ux7X"
    assert (nov["state"], nov["start"], nov["end"], nov["kind"]) == ("complete", "2026-11-10", "2026-11-24", "core")
    kinds = {u["name"]: u["kind"] for u in ups.values()}
    assert kinds["September 2026 spam update"] == "spam" and kinds["February 2026 Discover update"] == "discover"


def test_release_and_completion_come_from_the_update_texts():
    inc = copy.deepcopy(next(i for i in _incidents() if i["id"] == DEC))
    inc["updates"].append({"when": "2026-12-08T16:00:00+00:00", "status": "SERVICE_INFORMATION",
                           "text": "Released the December 2026 core update. The rollout may take up to 2 weeks to complete."})
    live = updates.parse_incident(inc)
    assert (live["state"], live["start"], live["end"]) == ("rolling_out", "2026-12-08", None)   # not the announcement day
    inc["updates"].append({"when": "2026-12-20T10:00:00+00:00", "status": "AVAILABLE", "text": "The rollout was complete as of December 20, 2026."})
    done = updates.parse_incident(inc)
    assert (done["state"], done["start"], done["end"]) == ("complete", "2026-12-08", "2026-12-20")


def test_parses_the_real_docs_and_blog_feeds():
    docs = updates.parse_feed((FIX / "search_docs_updates.rss").read_text(encoding="utf-8"), "docs")
    assert len(docs) == 6 and docs[0]["date"] == "2026-11-27" and docs[0]["source"] == "docs"
    # changelog items all link to the month's anchor: the url is the page that changed
    assert docs[0]["url"] == "https://developers.google.com/search/docs/crawling-indexing/sitemaps/overview"
    assert any(d["title"] == "Added a ranking section to the Search Central documentation" for d in docs)
    blog = updates.parse_feed((FIX / "blog_feed.xml").read_text(encoding="utf-8"), "blog")
    assert blog[0]["url"] == "https://developers.google.com/search/blog/2026/11/search-analytics-api-update"
    assert updates.hashtag("November 2026 core update") == "#NovemberCoreUpdate2026"


# ---------------- run, phases, holds, overlaps ----------------

def test_phase_hold_and_overlaps_from_the_real_feed(home, monkeypatch):
    assert updates.phase_on(date(2026, 12, 1))["state"] == "quiet"            # no file: quiet, no hold
    assert updates.evaluation_hold(date(2026, 11, 20)) == (False, "") and updates.overlaps(date(2026, 1, 1), date(2026, 12, 31)) == []
    res = _run(monkeypatch, date(2026, 12, 1), _feeds())
    assert res["fetch_errors"] == [] and res["phase"] == "preannounced"
    saved = store.read_json(store.data("google", "updates.json"))
    assert saved["fetched"].endswith("Z") and len(saved["updates"]) == 5 and len(saved["docs"]) <= updates.KEEP_DOCS

    assert updates.phase_on(date(2026, 11, 15)) == {"state": "rolling_out", "update": "November 2026 core update", "eval_from": "2026-12-01",
                                                    "url": "https://status.search.google.com/incidents/WLxcJyC6jMWMfryxsKMc"}
    assert updates.phase_on(date(2026, 11, 27))["state"] == "settling"
    assert updates.phase_on(date(2026, 12, 1)) == {"state": "preannounced", "update": "December 2026 core update", "eval_from": None,
                                                   "url": "https://status.search.google.com/incidents/AXrqxXXdtSjj3672ux7X"}
    assert updates.phase_on(date(2026, 11, 1))["state"] == "quiet"            # December not announced yet then
    assert updates.phase_on(date(2026, 10, 1))["update"] == "September 2026 spam update"

    assert updates.evaluation_hold(date(2026, 11, 12)) == (
        True, "November 2026 core update rolling out until 2026-11-24: held until Search Console data reaches 2026-12-01")
    assert updates.evaluation_hold(date(2026, 11, 30)) == (
        True, "November 2026 core update settling until 2026-12-04, when Search Console data reaches 2026-12-01")
    # no site data: Search Console lags 3 days, so a week of post-rollout data is there on end + 10
    assert updates.evaluation_hold(date(2026, 12, 3))[0] and updates.evaluation_hold(date(2026, 12, 4)) == (False, "")
    assert updates.evaluation_hold(date(2026, 10, 1)) == (                 # spam updates hold too
        True, "September 2026 spam update rolling out until 2026-10-08: held until Search Console data reaches 2026-10-15")

    names = lambda a, b: [u["name"] for u in updates.overlaps(a, b)]
    assert names(date(2026, 11, 1), date(2026, 11, 12)) == ["November 2026 core update"]
    assert names(date(2026, 10, 9), date(2026, 11, 9)) == []
    assert names(date(2026, 9, 1), date(2026, 9, 30)) == ["September 2026 spam update"]
    assert names(date(2026, 2, 1), date(2026, 2, 28)) == []                 # Discover is not a web search update


def test_a_rollout_with_no_end_holds_until_it_is_reported(home, monkeypatch):
    inc = _incidents()
    dec = next(i for i in inc if i["id"] == DEC)
    dec["updates"].append({"when": "2026-12-08T16:00:00+00:00", "status": "SERVICE_INFORMATION", "text": "Released the December 2026 core update."})
    _run(monkeypatch, date(2026, 12, 9), _feeds(inc))
    assert updates.phase_on(date(2026, 12, 9))["state"] == "rolling_out"
    assert updates.evaluation_hold(date(2027, 1, 30)) == (
        True, "December 2026 core update rolling out: held until Search Console has 7 days of data after it ends")
    assert [u["name"] for u in updates.overlaps(date(2027, 1, 1), date(2027, 1, 28))] == ["December 2026 core update"]
    assert updates.status_line(date(2026, 12, 9)).startswith("Google: December 2026 core update rolling out since Dec 8")


def test_network_errors_keep_the_previous_file_and_history(home, monkeypatch):
    old = {"id": "old2024", "name": "March 2024 core update", "kind": "core", "state": "complete", "start": "2024-03-05",
           "end": "2024-04-19", "announced": "2024-03-05", "url": "https://status.search.google.com/incidents/old2024"}
    store.write_json(store.data("google", "updates.json"), {"fetched": "2026-11-30T05:00:00Z", "updates": [old], "docs": []})
    _run(monkeypatch, date(2026, 12, 1), _feeds())
    saved = store.read_json(store.data("google", "updates.json"))
    assert any(u["id"] == "old2024" for u in saved["updates"]) and len(saved["updates"]) == 6   # history past the feed's year kept

    before = store.data("google", "updates.json").read_text(encoding="utf-8")
    res = _run(monkeypatch, date(2026, 12, 2), _feeds(fail=[updates.INCIDENTS, *updates.FEEDS.values()]))
    assert len(res["fetch_errors"]) == 4 and store.data("google", "updates.json").read_text(encoding="utf-8") == before
    bad = _feeds()
    bad[updates.INCIDENTS] = Fetched(url=updates.INCIDENTS, status=200, text="<html>maintenance</html>")
    res = _run(monkeypatch, date(2026, 12, 2), bad)
    saved2 = store.read_json(store.data("google", "updates.json"))
    assert res["fetch_errors"][0].startswith("incidents.json") and saved2["updates"] == saved["updates"]
    assert saved2["fetched"] == saved["fetched"]                       # the update list was not refreshed


def test_docs_first_seen_only_counts_real_news(home, monkeypatch):
    _run(monkeypatch, date(2026, 12, 1), _feeds())
    assert updates.new_docs(date(2026, 12, 1)) == []                    # first run: the feed's backlog is not news
    feeds = _feeds()
    rss = (FIX / "search_docs_updates.rss").read_text(encoding="utf-8")
    item = ("<item><title>Updated the robots.txt guide</title><link>https://developers.google.com/search/updates#december-2026</link>"
            "<description>&lt;a href=&quot;https://developers.google.com/search/docs/crawling-indexing/robots/intro&quot;&gt;robots&lt;/a&gt;"
            "</description><pubDate>Wed, 02 Dec 2026 00:00:00 +0000</pubDate></item>"
            "<item><title>An old entry that fell out of the kept 60</title><link>https://developers.google.com/search/updates#may-2025</link>"
            "<description></description><pubDate>Thu, 01 May 2025 00:00:00 +0000</pubDate></item>")
    feeds[updates.FEEDS["docs"]] = Fetched(url="x", status=200, text=rss.replace("<item>", item + "<item>", 1))
    _run(monkeypatch, date(2026, 12, 2), feeds)
    new = updates.new_docs(date(2026, 12, 2))
    assert [d["title"] for d in new] == ["Updated the robots.txt guide"]
    assert new[0]["url"] == "https://developers.google.com/search/docs/crawling-indexing/robots/intro"
    assert updates.doc_line(new[0]).startswith("• Search Central docs (Dec 2): Updated the robots.txt guide · https://")


# ---------------- per-site impact ----------------

def _daily(domain: str, start: date, end: date, clicks) -> None:
    p = store.data("search", domain, "gsc_daily.csv")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "clicks", "impressions", "position"])
        d = start
        while d <= end:
            w.writerow([d, clicks(d), 500, 12.0])
            d += timedelta(days=1)


def test_site_impact_once_after_end_plus_7_with_a_week_of_data(home, monkeypatch):
    other = Site(domain="steady.com", name="Steady", brand_names=["Steady"])
    drop = lambda d: 10 if d < date(2026, 11, 10) else 3            # 10 clicks a day before the rollout, 3 after
    _daily("example.com", date(2026, 9, 1), date(2026, 11, 27), drop)
    _daily("steady.com", date(2026, 9, 1), date(2026, 11, 27), lambda d: 10)
    res = _run(monkeypatch, date(2026, 11, 30), _feeds(), sites=(SITE, other))
    assert NOV not in res["impact"].get("example.com", {})            # before end + 7: nothing
    assert res["impact"]["example.com"]["XhUDXP7A67iHCD2kmbVu"].startswith("no full before window")   # September spam: data starts too late
    res = _run(monkeypatch, date(2026, 12, 1), _feeds(), sites=(SITE, other))
    assert res["impact"]["example.com"][NOV].startswith("waiting: 3 of 7")   # data lags: only Nov 25-27 so far
    assert not store.data("google", "impact", NOV).exists()

    _daily("example.com", date(2026, 9, 1), date(2026, 12, 2), drop)
    _daily("steady.com", date(2026, 9, 1), date(2026, 12, 2), lambda d: 10)
    pages = store.data("search", "example.com", "gsc_page_daily.csv")
    with pages.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "page", "clicks", "impressions", "position"])
        for i in range(100):
            d = date(2026, 9, 1) + timedelta(days=i)
            w.writerow([d, "https://example.com/a/", 8 if d < date(2026, 11, 10) else 1, 300, 4.0])
            w.writerow([d, "https://example.com/b/", 2, 100, 9.0])
    res = _run(monkeypatch, date(2026, 12, 4), _feeds(), sites=(SITE, other))
    assert res["impact"]["example.com"][NOV] == "-70.0% clicks per day · owner action"
    rec = store.read_json(store.data("google", "impact", NOV, "example.com.json"))
    assert rec["pre"] == {"start": "2026-10-13", "end": "2026-11-09", "clicks": 280, "impressions": 14000}
    assert rec["post"] == {"start": "2026-11-25", "end": "2026-12-02", "clicks": 24, "impressions": 4000}
    assert rec["change_pct"] == -70.0 and rec["update"] == "November 2026 core update" and "not proof" in rec["note"]
    assert rec["pages"] == [{"url": "https://example.com/a/", "pre_clicks": 224, "post_clicks": 8, "change": -87.5}]
    report = store.path("reports", "2026-12-04", "google-update", NOV, "example.com.md").read_text(encoding="utf-8")
    assert report.splitlines()[2] == "*Do next*" and "#NovemberCoreUpdate2026" in report
    assert "developers.google.com/search/docs/appearance/core-updates" in report and "submit-feedback" in report
    acts = store.open_actions("example.com")
    assert len(acts) == 1 and acts[0]["owner"] == "owner" and acts[0]["key"] == f"google-update-{NOV}"
    assert acts[0]["action"].startswith("November 2026 core update: clicks per day fell 70% (10.0→3.0)")
    assert "#NovemberCoreUpdate2026" in acts[0]["evidence"] and "recover" not in (acts[0]["action"] + acts[0]["evidence"]).lower()
    # a steady site gets its record and report, no action
    assert store.read_json(store.data("google", "impact", NOV, "steady.com.json"))["change_pct"] == 0.0
    assert not store.open_actions("steady.com")
    # once per update per site
    res = _run(monkeypatch, date(2026, 12, 5), _feeds(), sites=(SITE, other))
    assert res["impact"]["example.com"][NOV] == "done" and len(store.actions()) == 1


# ---------------- holds in gsc, confounding in impact ----------------

def _state_from_fixture(monkeypatch, day: date) -> None:
    _run(monkeypatch, day, _feeds(), sites=())


def test_gsc_holds_declines_and_rising_queries_during_a_core_update(home, monkeypatch):
    from aeo.modules import gsc
    _state_from_fixture(monkeypatch, date(2026, 11, 30))
    items = [
        {"type": "declining_page", "page": "https://example.com/a/", "query": "q", "priority": "critical", "est_clicks": 80.0,
         "basis": "observed loss", "evidence": "clicks 100→20", "action": "review /a/"},
        {"type": "rising_query", "page": "https://example.com/b/", "query": "r", "priority": "high", "est_clicks": 30.0,
         "basis": "est.", "evidence": "up", "action": "build on r"},
        {"type": "ctr_opportunity", "page": "https://example.com/c/", "query": "s", "priority": "high", "est_clicks": 20.0,
         "basis": "est.", "evidence": "position 2", "action": "rewrite the title of /c/"},
    ]
    canned = lambda: {"mode": "period-over-period (archive)", "result": {"summary": {"clicks": 100, "clicks_prior": 150}}, "markdown": "",
                      "items": copy.deepcopy(items), "window": ["2026-10-31", "2026-11-27"], "prior": None, "property": "sc-domain:example.com",
                      "low_volume": False}
    monkeypatch.setattr(gsc, "analyze", lambda site, day, log=print: canned())
    monkeypatch.setattr(gsc, "publish", lambda ctx, module, site, lines: {"lines": lines})

    class Drafter:
        def json(self, *a, **kw):
            return None
    ctx = Ctx(cfg=Config(sites=[SITE]), day=date(2026, 11, 30), drafter=Drafter(), log=lambda *a: None, deliver=False)
    out = gsc.run(ctx, SITE)
    acts = store.open_actions("example.com")
    assert [a["source"] for a in acts] == ["gsc:ctr_opportunity"] and out["held"] == 2
    saved = store.read_json(store.data("gsc", "example.com.json"))
    reason = "held: November 2026 core update settling until 2026-12-04, when Search Console data reaches 2026-12-01"
    assert saved["held"] == reason and [i.get("held") for i in saved["items"]] == [reason, reason, None]
    lines = out["post"]["lines"]
    assert lines[1].startswith("1. rewrite the title of /c/") and any(reason in l for l in lines) and len(lines) <= 12

    ctx.day = date(2026, 12, 7)                                            # a week after the rollout ended: no hold
    out = gsc.run(ctx, SITE)
    assert out["held"] == 0 and {a["source"] for a in store.open_actions("example.com")} == {"gsc:ctr_opportunity", "gsc:declining_page", "gsc:rising_query"}


def test_impact_marks_measurements_spanning_an_update_as_confounded(home, monkeypatch):
    from aeo.modules import impact
    _state_from_fixture(monkeypatch, date(2026, 12, 1))
    monkeypatch.setattr(impact, "publish", lambda ctx, module, site, lines: {"lines": lines})
    base = {"type": "fix:internal_links", "status": "measured", "lift": 0.5, "before": {"clicks": 10}, "after": {"clicks": 30},
            "control_change": 0.0}
    spans = {"date": "2026-11-07", "url": "https://example.com/a/", "before_window": "2026-10-10..2026-11-06",
             "after_window": "2026-11-14..2026-12-11", "click_gain": 20.0, **base}
    clear = {"date": "2026-06-20", "url": "https://example.com/b/", "before_window": "2026-05-01..2026-05-28",
             "after_window": "2026-06-27..2026-07-24", "click_gain": 6.0, **base}
    old_spam = {"date": "2026-09-01", "url": "https://example.com/c/", "before_window": "2026-08-01..2026-08-28",
                "after_window": "2026-09-08..2026-10-05", "click_gain": -9.0, **base, "lift": -0.5}
    store.write_json(store.data("impact", "example.com.json"), {"changes": [spans, clear, old_spam]})
    out = impact.run(_ctx(date(2026, 12, 7)), SITE)
    saved = store.read_json(store.data("impact", "example.com.json"))
    by_url = {c["url"]: c for c in saved["changes"]}
    assert by_url["https://example.com/a/"]["confounded"] == "November 2026 core update"
    assert by_url["https://example.com/c/"]["confounded"] == "September 2026 spam update"
    assert "confounded" not in by_url["https://example.com/b/"] and by_url["https://example.com/a/"]["click_gain"] == 20.0   # still listed
    t = saved["by_type"]["fix:internal_links"]
    assert (t["measured"], t["confounded"], t["click_gain"], t["median_lift"]) == (3, 2, 6.0, 0.5)
    lines = out["post"]["lines"]
    assert "example.com/a/" not in " ".join(lines[:3]) and "example.com/c/" not in " ".join(lines[:3])   # no win or loss from them
    assert any("2 measurements overlap" in l for l in lines)


# ---------------- standup ----------------

def test_standup_google_lines_fit_the_cap(home, monkeypatch):
    from aeo import routing
    from aeo.modules import standup
    monkeypatch.setitem(routing.GROUP_MIN, "low-value", 99)    # four unvalued asks stay four rows here (v18 groups them)
    _run(monkeypatch, date(2026, 11, 30), _feeds(), sites=())
    state = store.read_json(store.data("google", "updates.json"))
    for d in state["docs"][:3]:
        d["first_seen"] = "2026-12-01"
    store.write_json(store.data("google", "updates.json"), state)
    for i in range(4):
        store.add_action("example.com", f"fix page {i} https://example.com/{i}/", "test", "owner", impact=10 - i, when=date(2026, 11, 20))
    monkeypatch.setattr(standup, "publish", lambda ctx, module, site, lines, limit=12: {"lines": store.cap(lines, limit), "raw": lines})
    monkeypatch.setattr(standup, "_yesterday_lines", lambda *a: [f"• line {i}" for i in range(5)])
    out = standup.run(_ctx(date(2026, 12, 1)), SITE)
    raw = out["post"]["raw"]
    assert len(raw) == 12 and raw[-1].startswith("Details → ")
    google = [l for l in raw if l.startswith("Google: ")]
    assert google == ["Google: December 2026 core update pre-announced Nov 24, no start date yet · "
                      "https://status.search.google.com/incidents/AXrqxXXdtSjj3672ux7X"]
    assert raw.index(google[0]) == 5                                       # right after the 3 actions to do today
    assert sum(l.startswith("• Search Central") for l in raw) == 2 and sum(l.startswith("• line") for l in raw) == 2

    # quiet and nothing new: the post is what it was before (5 lines of yesterday)
    store.write_json(store.data("google", "updates.json"), {"fetched": "x", "updates": [], "docs": []})
    raw = standup.run(_ctx(date(2026, 12, 1)), SITE)["post"]["raw"]
    assert not any(l.startswith("Google: ") for l in raw) and sum(l.startswith("• line") for l in raw) == 5 and len(raw) == 12

    # Monday: the 20-line reply keeps its details link
    store.write_json(store.data("google", "updates.json"), state)
    for d in state["docs"][:2]:
        d["first_seen"] = "2026-11-30"
    store.write_json(store.data("google", "updates.json"), state)
    store.write_json(store.data("audit", "example.com.json"), {f"k{i}": {"kind": "article", "score": 50, "demand": i,
                     "issues": [{"code": c} for c in ("no_faq", "title_length", "no_lists_tables", "noindex")]} for i in range(5)})
    for i in range(4, 8):
        store.add_action("example.com", f"fix page {i} https://example.com/{i}/", "test", "owner", impact=1, when=date(2026, 11, 20))
    reply = standup.run(_ctx(date(2026, 11, 30)), SITE)["post"][1]["raw"]
    assert len(reply) <= 20 and reply[-1].startswith("Details → ")
    assert any(l.startswith("Google: November 2026 core update ended Nov 24, settling until Dec 1") and
               l.endswith("· next: December 2026 core update, pre-announced") for l in reply)
