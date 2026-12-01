"""Review 8, group F3: regressions for items 7, 8, 9, 10, 13, 14 and 20 (the failure banner, review-author markup,
Google update release texts and the impact measurement's age limit). Nothing here touches the network."""
from __future__ import annotations

import copy
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from aeo import site, store
from aeo.modules import updates
from aeo.page import ORG_TYPES, parse
from aeo.score import audit, review_author_problems
from tests.test_quality_2026 import FILLER, ctx_for, html
from tests.test_review7_B import NODE, _node, _summary, _write
from tests.test_review7_D2 import FIX, SITE, _ctx, _daily, _save, _u

needs_node = pytest.mark.skipif(not NODE, reason="node is not installed")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


# ---------------- 7: errors no run will clear are set aside ----------------

SITES = """repository: example/aeo
timezone: UTC
owner: sam
sites:
  - domain: a.com
    auto_fix: [schema]
    submit_to_index: true
  - domain: b.org
    auto_fix: [schema]
  - domain: c.net
    auto_fix: []
"""


def test_7_paused_removed_and_switched_off_errors_leave_the_banner(home):
    _write(home / "sites.yaml", SITES)
    _summary(home, "2026-11-02", "morning",
             {"fix": {"a.com": {}, "b.org": {"failed": True}, "c.net": {"failed": True}},
              "bing-submit": {"a.com": {}, "c.net": {"failed": True}}, "crawl": {"gone.io": {"failed": True}},
              "gsc": {"a.com": {"failed": True}}},
             [{"step": "fix", "site": "b.org", "error": "WordPress 401"}, {"step": "fix", "site": "c.net", "error": "x"},
              {"step": "bing-submit", "site": "c.net", "error": "quota"}, {"step": "crawl", "site": "gone.io", "error": "DNS"},
              {"step": "gsc", "site": "a.com", "error": "HTTP 500"}], "2026-11-02T05:00:00+00:00")
    _write(home / "control/settings.json", {"paused": ["b.org"]})
    # later runs skip the paused b.org; c.net's fix and submit switches are off; gone.io left sites.yaml
    _summary(home, "2026-12-01", "morning", {"fix": {"a.com": {}}, "bing-submit": {"a.com": {}}, "crawl": {"a.com": {}}}, [],
             "2026-12-01T05:00:00+00:00")
    ls = site.collect(date(2026, 12, 1))["last_summary"]
    assert [(e["step"], e["site"]) for e in ls["errors"]] == [("gsc", "a.com")]          # still open, still red
    assert ls["error_count"] == 1 and ls["runs"] == 1
    assert {(e["step"], e["site"], e["why"]) for e in ls["set_aside"]} == {
        ("fix", "b.org", "paused"), ("fix", "c.net", "off"), ("bing-submit", "c.net", "off"), ("crawl", "gone.io", "removed")}
    # unpaused: the 401 is open again until a fix run on b.org decides it
    _write(home / "control/settings.json", {"paused": []})
    ls = site.collect(date(2026, 12, 1))["last_summary"]
    assert ("fix", "b.org") in {(e["step"], e["site"]) for e in ls["errors"]}
    # a dashboard-switched fix list counts: fixes turned off for a.com set its fix error aside
    _summary(home, "2026-12-02", "fix", {"fix": {"a.com": {"failed": True}}}, [{"step": "fix", "site": "a.com", "error": "y"}],
             "2026-12-02T05:00:00+00:00")
    _write(home / "control/settings.json", {"paused": [], "fixes": {"a.com": []}})
    ls = site.collect(date(2026, 12, 2))["last_summary"]
    assert ("fix", "a.com", "off") in {(e["step"], e["site"], e["why"]) for e in ls["set_aside"]}


def test_7_without_sites_yaml_only_pauses_set_errors_aside(home):
    _summary(home, "2026-11-02", "morning", {"fix": {"b.org": {"failed": True}, "z.io": {"failed": True}}},
             [{"step": "fix", "site": "b.org", "error": "WordPress 401"}, {"step": "fix", "site": "z.io", "error": "x"}],
             "2026-11-02T05:00:00+00:00")
    _write(home / "control/settings.json", {"paused": ["b.org"]})
    ls = site.collect(date(2026, 11, 3))["last_summary"]
    assert [e["site"] for e in ls["errors"]] == ["z.io"] and [e["site"] for e in ls["set_aside"]] == ["b.org"]


# ---------------- 8: the banner names the hidden runs' files and each unfinished run's attempts ----------------

BANNER_STUBS = """
  let DATA = {};
  const STEP = { hunt: "Citation hunt", compare: "Comparison pages" };
  const icon = () => null, link = () => null, actionsUrl = () => "", runNowButton = () => null, siteName = (d) => d;"""


@needs_node
def test_8_banner_names_files_and_attempts_per_run(tmp_path):
    hunt = [{"step": "hunt", "site": "a.com", "error": f"hunt {i}", "run": "2026-11-30-morning", "day": "2026-11-30",
             "slot": "morning"} for i in range(2)]
    comp = [{"step": "compare", "site": "a.com", "error": f"compare {i}", "run": "2026-11-29-morning", "day": "2026-11-29",
             "slot": "morning"} for i in range(4)]
    stuck = [{"name": "2026-12-01-afternoon", "day": "2026-12-01", "slot": "afternoon", "attempts": 1},
             {"name": "2026-12-01-morning", "day": "2026-12-01", "slot": "morning", "attempts": 2}]
    ls = {"name": "2026-11-30-morning", "day": "2026-11-30", "slot": "morning", "error_count": 6, "errors": hunt + comp,
          "unfinished": stuck, "set_aside": [{"step": "fix", "site": "b.org", "error": "WordPress 401", "why": "paused"}]}
    one = {"name": "2026-11-30-morning", "day": "2026-11-30", "slot": "morning", "error_count": 5,
           "errors": [{"step": "hunt", "site": "a.com", "error": f"e{i}"} for i in range(5)], "unfinished": []}
    body = f"""
      const run = (ls) => {{ DATA = {{ last_summary: ls }}; const b = failureBanner(); return b ? b.textContent : null; }};
      console.log(JSON.stringify([run({json.dumps(ls)}), run({json.dumps(one)})]));"""
    many, single = _node(tmp_path, ["h", "MON", "fmtDay", "runTrouble", "failureBanner"], body, prelude=BANNER_STUBS)
    assert "2 more in data/runs/2026-11-29-morning.json." in many and "data/runs/." not in many
    assert ("open the run log of the afternoon run of Dec 1 and the morning run of Dec 1 (started 2 times): each started"
            in many)
    assert "1 older error is set aside" in many
    assert "1 more in data/runs/2026-11-30-morning.json." in single and "set aside" not in single


# ---------------- 9: every schema.org Organization subtype may author a review ----------------

def test_9_organization_subtypes_are_valid_review_authors():
    for t in ("CollegeOrUniversity", "Hotel", "SportsTeam", "ElectronicsStore", "MusicGroup", "Airline", "Consortium",
              "Dentist", "TravelAgency", "NewsMediaOrganization", "Corporation", "LocalBusiness", "Restaurant"):
        assert review_author_problems(t, "Name") == [], t
    for t in ("WebSite", "Thing", "Brand", "Product", "CreativeWork", "WebPage", "ProductGroup"):
        assert "not a Person or Organization" in review_author_problems(t, "Name")[0], t
    assert {"organization", "localbusiness", "store", "ngo", "educationalorganization"} <= ORG_TYPES
    url = "https://example.com/review/copy-ai-vs-katteb/"
    product = {"@context": "https://schema.org", "@type": "Product", "name": "Copy.ai",
               "review": {"@type": "Review", "author": {"@type": "CollegeOrUniversity", "name": "State University"},
                          "reviewRating": {"@type": "Rating", "ratingValue": 4}}}
    p = parse(url, html(FILLER, head=f'<script type="application/ld+json">{json.dumps(product)}</script>'))
    assert "review_markup_invalid" not in audit(p, ctx_for()).codes()


# ---------------- 10: a review author given as an @id reference is resolved in the graph ----------------

def _graph_page(author: dict, nodes: list[dict]) -> object:
    graph = {"@context": "https://schema.org", "@graph": [
        {"@type": "Product", "@id": "https://example.com/#product", "name": "Copy.ai",
         "review": {"@type": "Review", "author": author, "reviewRating": {"@type": "Rating", "ratingValue": 4}}}, *nodes]}
    return parse("https://example.com/review/copy-ai/", html(FILLER, head=f'<script type="application/ld+json">{json.dumps(graph)}</script>'))


def test_10_review_author_reference_takes_the_graph_nodes_name():
    pid = "https://example.com/#/schema/person/1"
    p = _graph_page({"@type": "Person", "@id": pid}, [{"@type": "Person", "@id": pid, "name": "Ana Lima"}])
    assert (p.reviews[0]["author_type"], p.reviews[0]["author_name"]) == ("Person", "Ana Lima")
    assert "review_markup_invalid" not in audit(p, ctx_for()).codes()
    # a bare reference takes the node's type too
    bare = _graph_page({"@id": pid}, [{"@type": "Person", "@id": pid, "name": "Ana Lima"}])
    assert (bare.reviews[0]["author_type"], bare.reviews[0]["author_name"]) == ("Person", "Ana Lima")
    # a reference the page does not resolve still has no name
    lost = _graph_page({"@type": "Person", "@id": pid}, [])
    assert any(i.code == "review_markup_invalid" and "no name" in i.message for i in audit(lost, ctx_for()).issues)


# ---------------- 13 and 20: a pre-announced update's release text ----------------

def _incident(uid: str) -> dict:
    return copy.deepcopy(next(i for i in json.loads((FIX / "incidents.json").read_text(encoding="utf-8")) if i["id"] == uid))


def _release(text: str) -> tuple[dict, dict]:
    inc = _incident("AXrqxXXdtSjj3672ux7X")    # one "Preannounced" text on 2026-11-24
    inc["updates"].append({"when": "2026-12-09T16:00:00+00:00", "status": "SERVICE_INFORMATION", "text": text})
    live = updates.parse_incident(inc)
    inc["updates"].append({"when": "2026-12-23T10:00:00+00:00", "status": "AVAILABLE", "text": "The rollout was complete as of December 23, 2026."})
    return live, updates.parse_incident(inc)


@pytest.mark.parametrize("text", [
    "Released the December 2026 core update, which we pre-announced on November 24.",       # 13
    "The rollout was delayed and is now rolling out.",                                         # 13
    "Released the December 2026 core update, which was scheduled to roll out on December 2.",  # 13
    "We released the December 2026 core update today.",                                        # 20
    "Today we're releasing the December 2026 core update.",                                    # 20
    "The December 2026 core update is now live.",                                              # 20
    "Rollout of the December 2026 core update began today.",                                   # 20
    "Update: the December 2026 core update is underway across all regions.",                   # 20: a wording nobody listed
])
def test_13_20_release_texts_start_the_rollout(text):
    live, done = _release(text)
    assert (live["state"], live["start"]) == ("rolling_out", "2026-12-09"), text
    assert (done["state"], done["start"], done["end"]) == ("complete", "2026-12-09", "2026-12-23"), text


@pytest.mark.parametrize("text", ["We have postponed the release of the December 2026 core update to January.",
                                  "The December 2026 core update will now roll out on December 15.",
                                  "Pre-announced: the December 2026 core update is now scheduled to roll out on December 15."])
def test_20_later_texts_that_are_not_a_release_keep_it_announced(text):
    live, done = _release(text)
    assert (live["state"], live["start"]) == ("preannounced", None), text
    assert (done["state"], done["start"]) == ("complete", None), text


def test_13_a_release_that_mentions_a_schedule_is_not_a_pre_announcement():
    inc = _incident("WLxcJyC6jMWMfryxsKMc")    # November 2026 core update: released 11-10, complete 11-24
    rel = next(u for u in inc["updates"] if u["text"].startswith("Released"))
    rel["text"] = "Released the November 2026 core update, which was scheduled to roll out this month."
    u = updates.parse_incident(inc)
    assert (u["state"], u["start"], u["end"]) == ("complete", "2026-11-10", "2026-11-24")


def test_20_a_completed_update_with_no_start_gets_a_record_until_it_has_one(home):
    inc = _incident("AXrqxXXdtSjj3672ux7X")
    inc["updates"] += [{"when": "2026-12-03T10:00:00+00:00", "status": "SERVICE_INFORMATION",
                        "text": "We have postponed the release of the December 2026 core update to January."},
                       {"when": "2026-12-20T10:00:00+00:00", "status": "AVAILABLE", "text": "The rollout was complete as of December 20, 2026."}]
    dec = updates.parse_incident(inc)
    assert (dec["state"], dec["start"]) == ("complete", None)
    _save(dec)
    _daily(date(2026, 10, 1), date(2027, 1, 5), lambda d: 100 if d < date(2026, 12, 10) else 50)
    day = date(2027, 1, 8)
    assert updates.site_impact(_ctx(day), SITE, day) == {dec["id"]: "not measured: start unknown"}
    rec = store.read_json(store.data("google", "impact", dec["id"], "example.com.json"))
    assert rec["unmeasured"] == "start unknown" and rec["change_pct"] is None and rec["pre"] == {} and not store.actions()
    assert updates.site_impact(_ctx(day), SITE, day) == {dec["id"]: "not measured: start unknown"}   # no duplicate work
    # Google moved begin to the rollout: now it has a start, and is measured
    inc["begin"] = "2026-12-10T15:00:00+00:00"
    _save(updates.parse_incident(inc))
    res = updates.site_impact(_ctx(day), SITE, day)
    assert res[dec["id"]].startswith("-50.0% clicks per day")
    assert "unmeasured" not in store.read_json(store.data("google", "impact", dec["id"], "example.com.json"))


# ---------------- 14: another update's hold never outlasts the age limit ----------------

def test_14_an_update_held_past_its_age_limit_is_still_measured_once(home):
    spam = _u("SPX", "June 2027 spam update", "spam", "2027-06-24", "2027-06-26")
    core = _u("CRY", "July 2027 core update", "core", "2027-07-04", "2027-08-18")
    clicks = lambda d: 100 if d < date(2027, 6, 24) else 60      # the spam update's 40% drop; nothing changes in July
    results: dict[str, list] = {}
    day = date(2027, 7, 1)
    while day <= date(2027, 9, 5):
        _save(spam, core if day > date(2027, 8, 18) else {**core, "state": "rolling_out", "end": None})
        _daily(date(2027, 4, 1), day - timedelta(days=3), clicks)                 # Search Console's usual lag
        for k, v in updates.site_impact(_ctx(day), SITE, day).items():
            results.setdefault(k, []).append((day, v))
        day += timedelta(days=1)
    spam_days = dict(results["SPX"])
    assert spam_days[date(2027, 7, 6)].startswith("held: July 2027 core update rolling out")
    assert spam_days[date(2027, 8, 27)].startswith("held: July 2027 core update settling")   # past end + 60 (08-25)
    assert spam_days[date(2027, 8, 28)] == "-40.0% clicks per day · owner action"
    assert date(2027, 8, 29) not in spam_days                                    # measured: back to the age limit
    rec = store.read_json(store.data("google", "impact", "SPX", "example.com.json"))
    assert rec["change_pct"] == -40.0 and (rec["post"]["start"], rec["post"]["end"]) == ("2027-06-27", "2027-07-03")
    assert [a["key"] for a in store.actions()] == ["google-update-SPX"]          # counted once: the core update shows +0.0%
    assert dict(results["CRY"])[date(2027, 8, 28)] == "+0.0% clicks per day"
    assert store.read_json(store.data(*updates.HELD), {}) == {}                    # the marker goes once it is measured


def test_14_first_runs_stay_quiet_for_old_updates(home):
    spam = _u("SPX", "June 2027 spam update", "spam", "2027-06-24", "2027-06-26")
    _save(spam)
    _daily(date(2027, 4, 1), date(2027, 9, 1), lambda d: 100 if d < date(2027, 6, 24) else 60)
    day = date(2027, 9, 4)                                                          # end + 70, never held: too old
    assert updates.site_impact(_ctx(day), SITE, day) == {}
