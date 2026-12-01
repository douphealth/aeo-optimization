"""Review 7, group D2: regression tests for findings 17, 18, 19, 21, 22, 38, 40 and 52 (Google update holds and
impact, Search Console date x page settling, Bing per-page query failures, GA4 same-host affiliate links).
Every source is a fake: nothing here touches the network."""
from __future__ import annotations

import copy
import csv
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from aeo import bingapi, searchdata, store
from aeo.config import Config, Site
from aeo.modules import Ctx, updates

SITE = Site(domain="example.com", name="Example", brand_names=["Example"])
FIX = Path(__file__).resolve().parent / "fixtures" / "google"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


def _u(uid, name, kind, start, end, state=None):
    return {"id": uid, "name": name, "kind": kind, "state": state or ("complete" if end else "rolling_out"),
            "start": start, "end": end, "announced": start, "url": f"https://status.search.google.com/incidents/{uid}"}


def _save(*ups):
    store.write_json(store.data("google", "updates.json"), {"fetched": "x", "updates": list(ups), "docs": []})


def _daily(start: date, end: date, clicks, domain="example.com"):
    p = store.data("search", domain, "gsc_daily.csv")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "clicks", "impressions", "position"])
        d = start
        while d <= end:
            w.writerow([d, clicks(d), 1000, 10.0])
            d += timedelta(days=1)


def _ctx(day: date) -> Ctx:
    return Ctx(cfg=Config(sites=[SITE]), day=day, drafter=None, log=lambda *a: None, deliver=False)


NOV = _u("NOV", "November 2026 core update", "core", "2026-11-10", "2026-11-24")


# ---------------- 18: the hold lasts until Search Console has a week of post-rollout data ----------------

def test_18_hold_counts_search_console_data_days_not_calendar_days(home):
    _save(NOV)
    # no domain (gsc.py and refresh.py today): data through day - 3, so the hold lifts on end + 10, not end + 7
    assert updates.evaluation_hold(date(2026, 12, 1)) == (
        True, "November 2026 core update settling until 2026-12-04, when Search Console data reaches 2026-12-01")
    assert updates.evaluation_hold(date(2026, 12, 3))[0] and not updates.evaluation_hold(date(2026, 12, 4))[0]
    # a domain without data falls back to the same lag
    assert updates.evaluation_hold(date(2026, 12, 3), "example.com")[0]
    assert not updates.evaluation_hold(date(2026, 12, 4), "example.com")[0]
    # the domain's own data: gsc_daily.csv through 11-28 on 12-01 (the finding's case: 3 of 7 days) is held
    _daily(date(2026, 9, 1), date(2026, 11, 28), lambda d: 10)
    assert updates.data_through("example.com", date(2026, 12, 1)) == (date(2026, 11, 28), True)
    assert updates.evaluation_hold(date(2026, 12, 1), "example.com") == (
        True, "November 2026 core update settling: held until Search Console data reaches 2026-12-01 (through 2026-11-28 now)")
    # meta gsc.end (the window gsc analyses) wins over gsc_daily.csv; a stale pull keeps holding past end + 10
    store.write_json(searchdata.folder("example.com") / "meta.json", {"gsc": {"start": "2026-11-01", "end": "2026-11-29"}})
    assert updates.evaluation_hold(date(2026, 12, 10), "example.com")[0]
    store.write_json(searchdata.folder("example.com") / "meta.json", {"gsc": {"start": "2026-11-04", "end": "2026-12-01"}})
    assert updates.evaluation_hold(date(2026, 12, 2), "example.com") == (False, "")
    # Google's calendar for people is unchanged: settling for the week after the rollout, eval_from end + 7
    assert updates.phase_on(date(2026, 11, 30))["eval_from"] == "2026-12-01"
    assert updates.status_line(date(2026, 11, 30)).startswith(
        "Google: November 2026 core update ended Nov 24, settling until Dec 1: search declines held until Search Console data reaches it")


def test_18_december_2025_core_update_first_monday(home):
    _save(_u("DEC25", "December 2025 core update", "core", "2025-12-11", "2025-12-29"))
    # the first Monday after end + 7 compares a window ending 01-02: 4 post-rollout days, still held
    assert updates.evaluation_hold(date(2026, 1, 5))[0]
    assert not updates.evaluation_hold(date(2026, 1, 8))[0]


# ---------------- 19: spam updates hold too ----------------

def test_19_spam_updates_hold_while_rolling_out_and_settling(home):
    spam = _u("SEP", "September 2026 spam update", "spam", "2026-09-24", "2026-10-08")
    _save(spam)
    assert updates.evaluation_hold(date(2026, 10, 1)) == (
        True, "September 2026 spam update rolling out until 2026-10-08: held until Search Console data reaches 2026-10-15")
    assert updates.evaluation_hold(date(2026, 10, 17))[0] and not updates.evaluation_hold(date(2026, 10, 18))[0]
    assert updates.phase_on(date(2026, 10, 12))["state"] == "settling"
    assert "search declines are held" in updates.status_line(date(2026, 10, 1))
    # a spam update still rolling out with no end holds until it is reported complete
    _save(_u("SP2", "December 2026 spam update", "spam", "2026-12-02", None))
    assert updates.evaluation_hold(date(2026, 12, 20))[0]
    # Discover and other updates do not hold web search evaluation
    _save(_u("DIS", "February 2026 Discover update", "discover", "2026-02-05", "2026-02-27"))
    assert updates.evaluation_hold(date(2026, 2, 10)) == (False, "")


# ---------------- 17: overlapping updates are counted once ----------------

MAR_SPAM = _u("SPAM0326", "March 2026 spam update", "spam", "2026-03-24", "2026-03-25")
MAR_CORE = _u("CORE0326", "March 2026 core update", "core", "2026-03-27", "2026-04-08")


def test_17_march_2026_spam_then_core_raises_one_action(home):
    _save(MAR_SPAM, MAR_CORE)
    _daily(date(2026, 1, 1), date(2026, 5, 10), lambda d: 100 if d < date(2026, 3, 24) else 57)
    d, results = date(2026, 4, 1), {}
    while d <= date(2026, 5, 10):                    # a daily replay, the data 3 days behind the run
        _daily(date(2026, 1, 1), d - timedelta(days=3), lambda x: 100 if x < date(2026, 3, 24) else 57)
        for k, v in updates.site_impact(_ctx(d), SITE, d).items():
            results.setdefault(k, []).append((d, v))
        d += timedelta(days=1)
    acts = store.actions()
    assert len(acts) == 1 and acts[0]["key"] == "google-update-CORE0326"
    assert "includes the March 2026 spam update" in acts[0]["evidence"]
    spam = store.read_json(store.data("google", "impact", "SPAM0326", "example.com.json"))
    assert spam["confounded"] == "March 2026 core update" and spam["change_pct"] is None and spam["pages"] == []
    assert results["SPAM0326"][0] == (date(2026, 4, 1), "confounded: March 2026 core update")
    core = store.read_json(store.data("google", "impact", "CORE0326", "example.com.json"))
    # the before window ends before the spam update: the 43% drop is counted once, here
    assert core["pre"]["start"] == "2026-02-24" and core["pre"]["end"] == "2026-03-23" and core["change_pct"] == -43.0
    assert core["includes"] == ["March 2026 spam update"] and "March 2026 spam update" in core["note"]
    # no action while the core update rolled out or settled (the spam update ended 03-25)
    assert all(not v.endswith("owner action") for day, v in results["CORE0326"] if day < date(2026, 4, 18))


def test_17_overlapping_rollouts_are_measured_by_the_one_that_ends_last(home):
    core = _u("C24", "March 2024 core update", "core", "2024-03-05", "2024-04-19")
    spam = _u("S24", "March 2024 spam update", "spam", "2024-03-05", "2024-03-20")
    _save(core, spam)
    _daily(date(2024, 1, 1), date(2024, 5, 20), lambda d: 100 if d < date(2024, 3, 5) else 60)
    rec, why, extra = updates.measure_update("example.com", spam)
    assert rec["confounded"] == "March 2024 core update" and extra is None
    rec, why, extra = updates.measure_update("example.com", core)
    assert rec["includes"] == ["March 2024 spam update"] and rec["pre"]["end"] == "2024-03-04" and rec["change_pct"] == -40.0


def test_17_a_clean_week_between_updates_keeps_both_measurements(home):
    spam = _u("S", "August 2026 spam update", "spam", "2026-08-01", "2026-08-03")
    core = _u("C", "August 2026 core update", "core", "2026-08-15", "2026-08-25")
    _save(spam, core)
    _daily(date(2026, 6, 1), date(2026, 9, 30), lambda d: 100 if d < date(2026, 8, 1) else 60 if d < date(2026, 8, 15) else 30)
    s, _, _ = updates.measure_update("example.com", spam)
    c, _, _ = updates.measure_update("example.com", core)
    # the spam update's after window stops the day before the core update; the core update's before window starts
    # the day after the spam update: the two drops do not overlap
    assert (s["post"]["start"], s["post"]["end"], s["change_pct"]) == ("2026-08-04", "2026-08-14", -40.0)
    assert (c["pre"]["start"], c["pre"]["end"], c["change_pct"]) == ("2026-08-04", "2026-08-14", -50.0)
    assert "includes" not in s and "includes" not in c and "2026-08-14" in s["note"]


def test_17_no_action_while_another_update_rolls_out_then_measured_once(home):
    dec = _u("DEC", "December 2026 core update", "core", "2026-12-02", None)
    _save(NOV, dec)
    drop = lambda d: 10 if d < date(2026, 11, 10) else 3
    _daily(date(2026, 9, 1), date(2026, 12, 4), drop)
    res = updates.site_impact(_ctx(date(2026, 12, 7)), SITE, date(2026, 12, 7))
    assert res["NOV"].startswith("held: December 2026 core update rolling out")
    assert not store.actions() and not store.data("google", "impact", "NOV").exists()
    # December completes on 12-16; once its data has a week after it, November is measured, its after window
    # stopping the day before December started
    _save(NOV, {**dec, "state": "complete", "end": "2026-12-16"})
    _daily(date(2026, 9, 1), date(2026, 12, 23), drop)
    res = updates.site_impact(_ctx(date(2026, 12, 26)), SITE, date(2026, 12, 26))
    assert res["NOV"] == "-70.0% clicks per day · owner action"
    rec = store.read_json(store.data("google", "impact", "NOV", "example.com.json"))
    assert (rec["post"]["start"], rec["post"]["end"]) == ("2026-11-25", "2026-12-01")
    assert [a["key"] for a in store.actions()] == ["google-update-NOV"]          # December: no change, no action


# ---------------- 38: one report per update ----------------

def test_38_two_updates_measured_the_same_day_keep_their_own_reports(home):
    spam = _u("S", "August 2026 spam update", "spam", "2026-08-01", "2026-08-03")
    core = _u("C", "August 2026 core update", "core", "2026-08-15", "2026-08-25")
    _save(spam, core)
    _daily(date(2026, 6, 1), date(2026, 9, 4), lambda d: 100 if d < date(2026, 8, 1) else 60 if d < date(2026, 8, 15) else 30)
    res = updates.site_impact(_ctx(date(2026, 9, 5)), SITE, date(2026, 9, 5))   # a first run after an outage
    assert res == {"S": "-40.0% clicks per day · owner action", "C": "-50.0% clicks per day · owner action"}
    links = {a["key"]: a["link"] for a in store.actions()}
    assert links["google-update-S"].endswith("reports/2026-09-05/google-update/S/example.com.md")
    assert links["google-update-C"].endswith("reports/2026-09-05/google-update/C/example.com.md")
    for uid, name in (("S", "August 2026 spam update"), ("C", "August 2026 core update")):
        text = store.path("reports", "2026-09-05", "google-update", uid, "example.com.md").read_text(encoding="utf-8")
        assert text.startswith(f"# {name} — example.com")


# ---------------- 52: a pre-announced update's release ----------------

def _dec_incident():
    return copy.deepcopy(next(i for i in json.loads((FIX / "incidents.json").read_text(encoding="utf-8"))
                              if i["id"] == "AXrqxXXdtSjj3672ux7X"))


@pytest.mark.parametrize("text", ["The December 2026 core update has begun rolling out.",
                                  "Releasing the December 2026 core update today.",
                                  "The December 2026 core update is rolling out now.",
                                  "The rollout of the December 2026 core update has started."])
def test_52_release_wordings_start_the_rollout(text):
    inc = _dec_incident()
    inc["updates"].append({"when": "2026-12-08T16:00:00+00:00", "status": "SERVICE_INFORMATION", "text": text})
    live = updates.parse_incident(inc)
    assert (live["state"], live["start"]) == ("rolling_out", "2026-12-08")
    inc["updates"].append({"when": "2026-12-20T10:00:00+00:00", "status": "AVAILABLE", "text": "The rollout was complete as of December 20, 2026."})
    assert (updates.parse_incident(inc)["start"], updates.parse_incident(inc)["end"]) == ("2026-12-08", "2026-12-20")


def test_52_the_announcement_day_is_never_the_start():
    inc = _dec_incident()
    inc["updates"].append({"when": "2026-12-03T10:00:00+00:00", "status": "SERVICE_INFORMATION",
                           "text": "We have postponed the release of the December 2026 core update to January."})
    assert updates.parse_incident(inc)["state"] == "preannounced"
    inc["updates"].append({"when": "2026-12-20T10:00:00+00:00", "status": "AVAILABLE", "text": "The rollout was complete as of December 20, 2026."})
    done = updates.parse_incident(inc)
    assert (done["state"], done["start"], done["end"]) == ("complete", None, "2026-12-20")   # not 2026-11-24
    # Google moved begin to the rollout: that is the start
    inc["begin"] = "2026-12-09T15:00:00+00:00"
    assert updates.parse_incident(inc)["start"] == "2026-12-09"


# ---------------- 21: date x page days that were not final when first fetched ----------------

class _Resp:
    def __init__(self, payload):
        self.payload, self.status_code = payload, 200

    def json(self):
        return self.payload

    def raise_for_status(self):
        pass


class _Google:
    """Search Analytics with final data only from `final_lag` days back."""

    def __init__(self, today: date, final_lag: int):
        self.today, self.final_lag, self.asked = today, final_lag, []

    def post(self, url, json=None, timeout=None):
        a, b = date.fromisoformat(json["startDate"]), date.fromisoformat(json["endDate"])
        self.asked += [str(a + timedelta(days=i)) for i in range((b - a).days + 1)]
        rows = [{"keys": [str(a + timedelta(days=i)), "https://example.com/a/"], "clicks": 1, "impressions": 10, "position": 3}
                for i in range((b - a).days + 1) if (self.today - (a + timedelta(days=i))).days >= self.final_lag]
        return _Resp({"rows": rows[json["startRow"]:json["startRow"] + json["rowLimit"]]})


def _pull(today: date, final_lag: int) -> _Google:
    g = _Google(today, final_lag)
    searchdata.pull_page_daily(g, "sc-domain:example.com", "example.com", today - timedelta(days=searchdata.LAG), today, log=lambda *a: None)
    return g


def _stored_days() -> set[str]:
    with (searchdata.folder("example.com") / "gsc_page_daily.csv").open(encoding="utf-8", newline="") as f:
        return {r["date"] for r in csv.DictReader(f)}


def test_21_a_day_empty_at_its_first_fetch_is_asked_again_after_missed_pulls(home):
    _pull(date(2026, 12, 1), final_lag=4)                     # 11-28 has no final data yet: no rows
    assert "2026-11-28" not in _stored_days()
    meta = store.read_json(searchdata.folder("example.com") / "meta.json")["page_daily"]
    assert meta["settled_through"] == "2026-11-26"
    g = _pull(date(2026, 12, 4), final_lag=4)                 # the 12-02 and 12-03 pulls never ran
    assert "2026-11-28" in g.asked and "2026-11-27" in g.asked and "2026-11-26" not in g.asked
    assert "2026-11-28" in _stored_days()
    # daily pulls stay as cheap as before: the new day and the two still settling
    g = _pull(date(2026, 12, 5), final_lag=4)
    assert g.asked == ["2026-11-30", "2026-12-01", "2026-12-02"]


def test_21_a_day_frozen_empty_is_repaired_when_daily_totals_show_impressions(home):
    for d in range(1, 4):              # Google's final data lags 6 days: each new day's three fetches are all too early
        _pull(date(2026, 12, d), final_lag=6)
    assert {"2026-11-25"} <= _stored_days() and not {"2026-11-26", "2026-11-27", "2026-11-28"} & _stored_days()
    g = _pull(date(2026, 12, 4), final_lag=4)
    assert "2026-11-26" not in g.asked                          # settled, and no sign it had impressions
    _daily(date(2026, 9, 1), date(2026, 11, 30), lambda d: 5)   # Search Console's daily totals show impressions
    g = _pull(date(2026, 12, 5), final_lag=4)
    assert {"2026-11-26", "2026-11-27", "2026-11-28"} <= set(g.asked) and "2026-11-25" not in g.asked
    assert {"2026-11-26", "2026-11-27", "2026-11-28"} <= _stored_days()


# ---------------- 22: a failed Bing per-page query is not a complete pass ----------------

def _ms(d: str) -> str:
    return f"/Date({int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp() * 1000)})/"


class _Bing:
    key = "k"

    def __init__(self, fail_page=None):
        self.fail_page, self.calls = fail_page, []

    def get(self, method, patient=True, **params):
        self.calls.append(method)
        if method == "GetPageQueryStats":
            if params.get("page") == self.fail_page:
                raise RuntimeError("Bing GetPageQueryStats failed: HTTP 500: Internal error")
            return [{"Date": _ms("2026-11-20"), "Query": "blue plants", "Clicks": 1, "Impressions": 10, "AvgImpressionPosition": 3}]
        return {"GetRankAndTrafficStats": [{"Date": _ms("2026-11-18"), "Clicks": 5, "Impressions": 50}],
                "GetPageStats": [{"Date": _ms("2026-11-20"), "Query": f"https://example.com/{p}/", "Clicks": 1, "Impressions": 10,
                                  "AvgImpressionPosition": 3} for p in ("a", "b")],
                "GetQueryStats": [], "GetCrawlStats": [], "GetCrawlIssues": []}.get(method)


def test_22_a_page_query_that_failed_is_asked_again_next_run(tmp_path):
    def pull(fake, day):
        meta = bingapi.pull_site(fake, SITE, "https://example.com/", tmp_path, day, log=lambda *a: None)
        store.write_json(tmp_path / "meta.json", {"bing": meta})
        return meta
    assert not pull(_Bing(fail_page="https://example.com/b/"), date(2026, 11, 30))["page_queries_complete"]
    fake = _Bing()
    assert pull(fake, date(2026, 12, 1))["page_queries_complete"]   # same weekly bucket, asked again anyway
    assert fake.calls.count("GetPageQueryStats") == 2
    fake.calls.clear()
    pull(fake, date(2026, 12, 2))                                   # complete now: kept until a newer bucket
    assert "GetPageQueryStats" not in fake.calls


# ---------------- 40: GA4 never reports same-host /go/ links as outbound clicks ----------------

def test_40_same_host_go_links_are_not_counted_as_affiliate_clicks(home):
    row = lambda dims, mets: {"dimensionValues": [{"value": v} for v in dims], "metricValues": [{"value": str(m)} for m in mets]}

    class G:
        def post(self, url, json=None, timeout=None):
            if any(d["name"] == "linkDomain" for d in json["dimensions"]):
                return _Resp({"rows": [row(["/b/", "example.com", "https://example.com/go/widget"], [2]),
                                       row(["/a/", "amazon.com", "https://amazon.com/dp/1"], [3])], "rowCount": 2})
            return _Resp({"rows": [row(["/a/"], [50]), row(["/b/"], [40])], "rowCount": 2})
    assert searchdata.pull_ga4_affiliate(SITE, G(), "1", date(2026, 12, 1), log=lambda *a: None) == 3
    with (searchdata.folder("example.com") / "ga4_affiliate.csv").open(encoding="utf-8", newline="") as f:
        rows = [(r["page"], r["link_domain"], r["clicks"]) for r in csv.DictReader(f)]
    assert rows == [("/a/", "amazon.com", "3"), ("/b/", "", "0")]
