"""Indexation recovery and operations (workstream A): the one-time reconciliation of URLs the old 40-URL publish-index
cap dropped, the scheduler's same-job catch-up of a skipped afternoon slot, the doctor's URL Inspection cross-check
and per-source freshness, and the crawler's least-recently-checked rotation and robots.txt owner actions. No network."""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import cli, notify, searchdata, store
from aeo.config import Config, Site, norm_url
from aeo.discover import Robots, SitemapEntry, parse_robots
from aeo.http import Fetched
from aeo.modules import Ctx, crawler, doctor, publish_index

SITE = Site(domain="example.com", name="Ex", brand_names=["Ex"])
DAY = date(2026, 12, 4)
OLD, MOVED = "2026-10-01T10:00:00+00:00", "2026-11-30T10:00:00+00:00"


def _ctx(day: date) -> Ctx:
    return Ctx(cfg=SimpleNamespace(owner="owner", repository="", submit_for=lambda s: False), day=day, drafter=None,
               log=lambda *a: None, deliver=False)


def _u(name: str) -> str:
    return f"https://example.com/{name}/"


# ---------------- publish-index: the one-time reconciliation ----------------

def _publish_env(monkeypatch, tmp_path, sitemap: dict) -> tuple[list[str], list[list[str]]]:
    monkeypatch.setattr(store, "ROOT", tmp_path)
    seen: list[str] = []
    inspected: list[list[str]] = []
    monkeypatch.setattr(publish_index, "read_robots", lambda site: Robots(status=200))
    monkeypatch.setattr(publish_index, "read_sitemaps", lambda site, robots: sitemap)
    monkeypatch.setattr(publish_index, "check_url", lambda site, url, in_sitemap=True, in_llms=None: seen.append(url) or {
        "url": url, "googlebot": "pass", "gptbot": "pass", "schema": [], "sitemap": True, "fixes": [], "unverifiable": ""})
    monkeypatch.setattr(publish_index, "pmap", lambda fn, items, workers=1: [fn(i) for i in items])
    monkeypatch.setattr(publish_index, "inspect", lambda site, urls, log=print: inspected.append(list(urls)) or {})
    monkeypatch.setattr(publish_index, "publish", lambda ctx, module, site, lines: {"lines": lines})
    return seen, inspected


def test_reconciliation_queues_only_what_the_old_cap_dropped_once(tmp_path, monkeypatch):
    capped = [_u(f"p{i:03d}") for i in range(40)]          # checked on the capped day
    dropped = [_u(f"p{i:03d}") for i in range(40, 50)]     # moved with them, never checked
    baseline = [_u(f"p{i:03d}") for i in range(50, 55)]    # never changed since before the capped run
    bare = _u("p055")                                        # no lastmod: nothing rules the drop out
    gone = _u("gone")                                        # dropped from the sitemap since
    lastmods = {**{u: MOVED for u in capped + dropped}, **{u: OLD for u in baseline}, bare: ""}
    sitemap = {u: SitemapEntry(u, m) for u, m in lastmods.items()} | {"https://other.example.net/x/": SitemapEntry("https://other.example.net/x/", MOVED)}
    seen, inspected = _publish_env(monkeypatch, tmp_path, sitemap)
    store.prepend_section("example.com", "Changelog", [f"- 2026-12-01 published {u}; indexing: IndexNow skipped, GSC not inspected"
                                                       for u in capped], keep=1500)
    path = store.data("publish", "example.com.json")
    queued = dropped[5]                                      # already waiting in the durable queue: not twice
    store.write_json(path, {"last_run": "2026-12-01T13:00:00+00:00", "pending": [queued],
                            "known": {norm_url(u): m for u, m in {**lastmods, gone: MOVED}.items()}})

    res = publish_index.run(_ctx(DAY), SITE)
    recovered = [u for u in dropped if u != queued] + [bare]
    assert res["recovered"] == 10 and res["urls"] == 11 and res["recovery_pending"] == 0 and res["pending_checks"] == 0
    assert seen == [queued] + recovered                      # the queue first, then the recovered URLs in sitemap order
    assert not set(seen) & set(capped + baseline + [gone])   # never re-checked, never a baseline page
    state = store.read_json(path)
    assert state["reconciled"] == {"date": str(DAY), "count": 10, "capped_since": "2026-12-01"}
    assert state["recovering"] == [] and state["pending"] == [] and state["inspect"] == {}   # never queued for inspection
    log = store.get_section("example.com", "Changelog")
    assert log.count(f"- {DAY} recovered ") == 10 and f"- {DAY} published {queued};" in log
    assert "10 URLs the old 40-URL cap skipped recovered" in res["post"]["lines"][0]
    assert any("reconciled: 10 sitemap URL(s)" in r["summary"] for r in store.read_jsonl(store.data("runlog.jsonl")))
    from aeo.modules import standup                          # recovered checks are not counted as shipped publications
    assert any("1 distinct publication/update checks" in l for l in standup._yesterday_lines(SITE, DAY, DAY, [], "owner"))

    before = list(seen)
    again = publish_index.run(_ctx(DAY + timedelta(days=1)), SITE)
    assert again["urls"] == 0 and seen == before and inspected == []
    assert store.read_json(path)["reconciled"]["date"] == str(DAY)     # it never repeats


def test_recovered_urls_and_fresh_changes_share_the_cap_without_starving(tmp_path, monkeypatch):
    held = [_u(f"r{i:02d}") for i in range(50)]
    fresh = [_u(f"f{i:02d}") for i in range(45)]
    edited = held[7]                                          # a recovered URL edited again counts as fresh
    sitemap = {u: SitemapEntry(u, OLD) for u in held} | {u: SitemapEntry(u, "2026-12-04T09:00:00+00:00") for u in fresh + [edited]}
    seen, _ = _publish_env(monkeypatch, tmp_path, sitemap)
    path = store.data("publish", "example.com.json")
    store.write_json(path, {"last_run": "2026-12-03T13:00:00+00:00", "pending": list(held), "recovering": list(held),
                            "reconciled": {"date": "2026-12-03", "count": 50, "capped_since": "2026-12-01"},
                            "known": {norm_url(u): OLD for u in held + fresh}})
    rest = [u for u in held if u != edited]
    first = publish_index.run(_ctx(DAY), SITE)
    assert first["urls"] == 40 and first["recovered"] == 0
    assert seen[:30] == ([edited] + fresh)[:30] and seen[30:] == rest[:10]     # fresh first, 10 recovered still go
    assert f"- {DAY} published {edited};" in store.get_section("example.com", "Changelog")
    second = publish_index.run(_ctx(DAY + timedelta(days=1)), SITE)
    assert second["urls"] == 40 and seen[40:56] == ([edited] + fresh)[30:] and seen[56:80] == rest[10:34]
    third = publish_index.run(_ctx(DAY + timedelta(days=2)), SITE)
    assert third["urls"] == 15 and third["recovery_pending"] == 0 and third["pending_checks"] == 0
    assert sorted(seen) == sorted(held + fresh) and len(seen) == len(set(seen))      # each exactly once


def test_a_site_that_never_hit_the_cap_reconciles_nothing(tmp_path, monkeypatch):
    urls = [_u(f"p{i}") for i in range(12)]
    sitemap = {u: SitemapEntry(u, MOVED) for u in urls}
    seen, _ = _publish_env(monkeypatch, tmp_path, sitemap)
    store.prepend_section("example.com", "Changelog", [f"- 2026-12-01 published {u}; indexing: x" for u in urls[:33]])
    path = store.data("publish", "example.com.json")
    store.write_json(path, {"last_run": "2026-12-01T13:00:00+00:00", "known": {norm_url(u): MOVED for u in urls}})
    assert publish_index.run(_ctx(DAY), SITE)["urls"] == 0 and seen == []
    assert store.read_json(path)["reconciled"] == {"date": str(DAY), "count": 0, "capped_since": None}


# ---------------- scheduler: a late wake-up catches up every slot due today ----------------

YAML = """timezone: Europe/Athens
owner: owner
auto_fix: []
submit_to_index: false
sites:
  - {domain: a.com, name: A}
  - {domain: b.com, name: B}
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setitem(notify.DISABLED, "value", notify.DISABLED.get("value", False))
    (tmp_path / "sites.yaml").write_text(YAML, encoding="utf-8")
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "gh-output"))
    monkeypatch.setenv("AEO_NOW", "2026-12-03T17:03")        # a Thursday: GitHub's first wake-up came at 17:03 Athens
    return tmp_path


def _record_steps(monkeypatch, fail: tuple[str, str] | None = None) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    def run_step(step, ctx, sites, args, current=None):
        calls.append((args.slot, step))
        if fail and (args.slot, step) == fail:
            return {"a.com": {"error": "RuntimeError: boom", "failed": True}}
        return {}
    monkeypatch.setattr(cli, "run_step", run_step)
    return calls


def _slot_steps(slot: str) -> list[str]:
    cfg = SimpleNamespace(sites=[], submit_for=lambda s: False, fixes_for=lambda s: [])
    return cli.due(date(2026, 12, 3), slot, cfg)


def test_a_late_wake_up_runs_the_morning_then_the_afternoon_in_one_job(home, monkeypatch):
    calls = _record_steps(monkeypatch)
    assert cli.main(["autopilot", "--slot", "auto", "--no-post", "--no-fix"]) == 0
    assert calls == [("morning", s) for s in _slot_steps("morning")] + [("afternoon", s) for s in ("control", "publish-index")]
    runs = store.data("runs")
    assert list(store.read_json(runs / "2026-12-03-afternoon.json")["steps"]) == ["control", "publish-index"]
    assert store.read_json(runs / "2026-12-03-morning.json")["slot"] == "morning"
    assert [store.read_json(runs / "attempts" / f"2026-12-03-{s}.json")["n"] for s in ("morning", "afternoon")] == [1, 1]
    assert (home / "gh-output").read_text() == "due=morning\n"        # one value: the workflow commits the result
    calls.clear()
    monkeypatch.setenv("AEO_NOW", "2026-12-03T18:17")                 # the next wake-up: nothing runs twice
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0 and calls == []


def test_a_morning_wake_up_leaves_the_afternoon_for_its_hour(home, monkeypatch):
    monkeypatch.setenv("AEO_NOW", "2026-12-03T06:17")
    calls = _record_steps(monkeypatch)
    assert cli.main(["autopilot", "--slot", "auto", "--no-post", "--no-fix"]) == 0
    assert {slot for slot, _ in calls} == {"morning"} and not store.data("runs", "2026-12-03-afternoon.json").exists()


def test_a_failed_morning_still_catches_up_and_the_job_fails(home, monkeypatch):
    calls = _record_steps(monkeypatch, fail=("morning", "crawl"))
    assert cli.main(["autopilot", "--slot", "auto", "--no-post", "--no-fix"]) == 1     # red run, owner emailed
    assert calls[-2:] == [("afternoon", "control"), ("afternoon", "publish-index")]
    errors = store.read_json(store.data("runs", "2026-12-03-morning.json"))["errors"]
    assert errors == [{"step": "crawl", "site": "a.com", "error": "RuntimeError: boom"}]
    assert store.read_json(store.data("runs", "2026-12-03-afternoon.json"))["errors"] == []


def test_explicit_slots_and_site_runs_never_chain(home, monkeypatch):
    calls = _record_steps(monkeypatch)
    assert cli.main(["autopilot", "--slot", "morning", "--no-post", "--no-fix"]) == 0          # a dispatch: as asked
    assert {slot for slot, _ in calls} == {"morning"}
    calls.clear()
    store.data("runs", "2026-12-03-morning.json").unlink()
    assert cli.main(["autopilot", "--slot", "auto", "--site", "a.com", "--no-post", "--no-fix"]) == 0
    assert calls == [("morning", s) for s in _slot_steps("morning")]                          # once, then it stops
    assert store.data("runs", "2026-12-03-morning-site-a.com.json").exists()


def test_the_catch_up_stops_at_its_time_budget(home, monkeypatch):
    monkeypatch.setattr(cli, "CATCHUP_BUDGET_S", -1)
    calls = _record_steps(monkeypatch)
    assert cli.main(["autopilot", "--slot", "auto", "--no-post", "--no-fix"]) == 0
    assert {slot for slot, _ in calls} == {"morning"}
    calls.clear()
    assert cli.main(["autopilot", "--slot", "auto", "--no-post", "--no-fix"]) == 0              # the next wake-up takes it
    assert calls == [("afternoon", "control"), ("afternoon", "publish-index")]


# ---------------- doctor: URL Inspection decides what low Search Console coverage means ----------------

def _doctor_site(domain: str, *, sitemap: int, pages: int, index: list[dict], gsc_end="2026-11-30",
                 meta_extra: dict | None = None) -> None:
    store.write_json(store.data("search", domain, "meta.json"),
                     {"gsc": {"source": "api", "end": gsc_end, "property": f"https://{domain}/"},
                      "bing": {"source": "api", "end": "2026-12-02"}, **(meta_extra or {})})
    searchdata._write_csv(store.data("search", domain, "gsc_pages.csv"), ["page", "clicks", "impressions", "position"],
                          [{"page": f"https://{domain}/p{i}/", "clicks": 1, "impressions": 5, "position": 3} for i in range(pages)])
    searchdata._write_csv(store.data("search", domain, "gsc_index.csv"), searchdata.INDEX_FIELDS, index)
    store.write_json(store.data("crawl", f"{domain}.json"), {"sitemap_urls": [f"{domain}/p{i}" for i in range(sitemap)]})


def _row(domain: str, i: int, coverage: str, day="2026-11-27") -> dict:
    return {"url": f"https://{domain}/p{i}/", "inspected": day, "verdict": "PASS" if "indexed" in coverage and "not" not in coverage
            else "NEUTRAL", "coverage": coverage}


def test_doctor_reports_a_confirmed_index_loss_instead_of_a_property_problem(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setenv("GSC_SERVICE_ACCOUNT_JSON", "{}")
    states = ["Submitted and indexed"] + ["URL is unknown to Google"] * 378 + ["Crawled - currently not indexed"] * 151
    _doctor_site("lost.com", sitemap=530, pages=1, index=[_row("lost.com", i, s) for i, s in enumerate(states)])
    site = Site(domain="lost.com")
    doctor.run(Config(sites=[site]), [site], DAY, log=lambda *a: None)
    rep = store.read_json(store.data("connections.json"))
    kinds = {p["kind"]: p for p in rep["problems"]}
    assert "gsc_coverage" not in kinds and kinds["index_coverage"]["sites"] == ["lost.com"]
    text = kinds["index_coverage"]["text"]
    assert text.startswith("Google index coverage loss, confirmed by URL Inspection, not a Search Console property")
    assert ("lost.com 1 of 530 inspected sitemap URLs indexed (URL is unknown to Google 378, Crawled - currently not "
            "indexed 151, Submitted and indexed 1; inspected 2026-11-27), Search Analytics sees 1 page(s)") in text
    assert "internal-link plan" in text and "sitemap" in text and "recrawl" in text
    gsc = rep["sites"]["lost.com"]["gsc"]
    assert gsc["coverage_low"] and gsc["coverage_cause"] == "index_loss" and gsc["status"] == "ok"
    assert gsc["inspection"]["states"] == {"URL is unknown to Google": 378, "Crawled - currently not indexed": 151,
                                           "Submitted and indexed": 1}
    line = doctor.freshness_line("lost.com")
    assert line.startswith("⚠ Data: Google indexes 1 of 530 inspected sitemap URLs (URL Inspection Nov 27) → index loss")
    assert "not the property: internal links, sitemap hygiene, recrawl" in line and "check the property type" not in line


def test_doctor_keeps_the_property_message_when_inspection_finds_indexed_urls(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    states = ["Submitted and indexed"] * 60 + ["Crawled - currently not indexed"] * 40
    _doctor_site("hidden.com", sitemap=100, pages=2, index=[_row("hidden.com", i, s) for i, s in enumerate(states)])
    _doctor_site("few.com", sitemap=100, pages=1, index=[_row("few.com", i, "URL is unknown to Google") for i in range(5)])
    sites = [Site(domain="hidden.com"), Site(domain="few.com")]
    doctor.run(Config(sites=sites), sites, DAY, log=lambda *a: None)
    probs = {p["kind"]: p for p in store.read_json(store.data("connections.json"))["problems"]}
    assert "index_coverage" not in probs and probs["gsc_coverage"]["sites"] == ["hidden.com", "few.com"]
    text = probs["gsc_coverage"]["text"]
    assert text.startswith("Search Console: check the property type and the service account's access")
    assert "URL Inspection finds 58 indexed sitemap URLs on hidden.com that Search Analytics does not see" in text
    assert "on few.com" not in text                         # 5 inspected URLs are too few to decide either way


def test_doctor_flags_each_source_against_its_cadence(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setenv("GSC_SERVICE_ACCOUNT_JSON", "{}")
    monkeypatch.setenv("BING_API_KEY", "x")
    rows = [_row("slow.com", i, "Submitted and indexed", day="2026-11-26") for i in range(30)]
    _doctor_site("slow.com", sitemap=30, pages=30, index=rows, gsc_end="2026-11-28",
                 meta_extra={"ga4": {"source": "api", "end": "2026-11-30"}})
    store.write_json(store.data("publish", "slow.com.json"), {"last_run": "2026-12-02T13:00:00+00:00", "known": {}})
    _doctor_site("new.com", sitemap=30, pages=30, index=[_row("new.com", i, "Submitted and indexed", day="2026-12-01")
                                                         for i in range(30)])
    sites = [Site(domain="slow.com"), Site(domain="new.com")]
    logs: list[str] = []
    out = doctor.run(Config(sites=sites), sites, DAY, log=logs.append)
    rep = store.read_json(store.data("connections.json"))
    assert rep["problems"] == [] and out["problems"] == 0                     # nothing past the 10-day line
    fresh = rep["sites"]["slow.com"]["freshness"]
    assert fresh["publish_index"] == {"end": "2026-12-02", "age_days": 2, "max_age_days": 1, "status": "stale"}
    assert fresh["url_inspection"]["status"] == "stale" and fresh["url_inspection"]["age_days"] == 8
    assert fresh["gsc"] == {"end": "2026-11-28", "age_days": 6, "max_age_days": 5, "status": "stale"}
    assert fresh["ga4"]["age_days"] == 4 and fresh["ga4"]["status"] == "stale" and fresh["bing"]["status"] == "ok"
    assert "ga4" not in rep["sites"]["new.com"]["freshness"]                 # no GA4 on that site: nothing to judge
    assert rep["sites"]["new.com"]["freshness"]["publish_index"]["status"] == "missing"
    stale = {(r["site"], r["source"]): r["status"] for r in rep["freshness"]["stale"]}
    assert stale == {("slow.com", "publish_index"): "stale", ("slow.com", "url_inspection"): "stale",
                     ("slow.com", "gsc"): "stale", ("slow.com", "ga4"): "stale", ("new.com", "publish_index"): "missing"}
    assert out["stale_sources"] == 5 and rep["freshness"]["cadence_days"] == doctor.CADENCE_DAYS
    assert "doctor: publish-index state older than 1 day(s) on 2 site(s), oldest 2 days, 1 with none" in logs
    assert doctor.freshness_line("slow.com") == ""                         # the standup line keeps its 10-day rule


# ---------------- crawler: least recently checked first, and robots.txt blocks ----------------

def test_rotation_reaches_every_url_within_seven_runs_however_far_apart(monkeypatch):
    site = Site(domain="x.com", max_pages=10)
    sitemap = {f"https://x.com/p{i:02d}/": SitemapEntry(f"https://x.com/p{i:02d}/") for i in range(70)}
    mondays = [date(2026, 11, 30) + timedelta(days=7 * w) for w in range(7)]      # the same weekday every run
    weekday_mode = set()
    for d in mondays:
        weekday_mode |= set(crawler.build_page_set(site, sitemap, {}, __import__("collections").Counter(), d)[0])
    assert len(weekday_mode & set(sitemap)) == 10                                    # before: one chunk, forever
    checked: dict[str, str] = {}
    sizes, covered = [], set()
    for d in mondays:
        urls, _ = crawler.build_page_set(site, sitemap, {}, __import__("collections").Counter(), d, None, checked)
        sizes.append(len(urls))
        covered |= set(urls)
        checked.update({norm_url(u): str(d) for u in urls})
    assert covered >= set(sitemap) and set(sizes) == {11}                            # every URL, same fetches per run
    cov = crawler.sitemap_coverage(site, sitemap, checked, mondays[-1])
    assert cov["never_checked"] == 0 and cov["checked_share"] == 1.0 and cov["oldest_days"] == 42
    new = dict(sitemap) | {"https://x.com/new/": SitemapEntry("https://x.com/new/")}
    urls, _ = crawler.build_page_set(site, new, {}, __import__("collections").Counter(), mondays[-1] + timedelta(days=1), None, checked)
    assert "https://x.com/new/" in urls                                              # never checked goes first


HTML = "<html><head><title>Ex page</title></head><body><h1>Ex</h1><p>" + "Real tested words. " * 120 + "</p></body></html>"


def _wire_crawler(monkeypatch, tmp_path, robots_box: dict, sitemap: dict) -> None:
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(crawler, "read_robots", lambda site: robots_box["robots"])
    monkeypatch.setattr(crawler, "read_sitemaps", lambda site, robots, failures=None: sitemap)
    monkeypatch.setattr(crawler, "read_llms", lambda site: [])
    monkeypatch.setattr(crawler, "load_search", lambda domain: searchdata.SearchData(domain))
    monkeypatch.setattr(crawler, "fetch_as", lambda url, ua, timeout=20, headers=None, **kw: Fetched(
        url=url, status=200, final_url=url, text=HTML, headers={"content-type": "text/html"}, bytes=len(HTML)))
    monkeypatch.setattr(crawler, "fetch", lambda url, **kw: pytest.fail("no browser fetch expected"))
    monkeypatch.setattr(crawler, "pmap", lambda fn, items, workers=1: [fn(i) for i in items])
    monkeypatch.setattr(crawler, "publish", lambda ctx, module, site, lines: {"lines": lines})
    monkeypatch.setattr(crawler, "owner_dm", lambda ctx, module, site, lines: {"lines": lines})


def test_robots_blocks_become_owner_actions_that_close_when_lifted(tmp_path, monkeypatch):
    sitemap = {u: SitemapEntry(u) for u in ("https://example.com/", _u("private/a"), _u("blog/b"), _u("blog/c"))}
    box = {"robots": parse_robots("User-agent: Googlebot\nDisallow: /private/\n\nUser-agent: Google-Extended\nDisallow: /\n\n"
                                  "User-agent: *\nAllow: /\n")}
    _wire_crawler(monkeypatch, tmp_path, box, sitemap)
    site = Site(domain="example.com", name="Ex", brand_names=["Ex"], max_pages=2)
    first = crawler.run(_ctx(DAY), site)
    assert first["robots_blocked"] == {"Googlebot": 1, "Google-Extended": 4}
    acts = {a["key"]: a for a in store.open_actions("example.com")}
    search, policy = acts["robots search example.com"], acts["robots policy example.com"]
    assert search["owner"] == policy["owner"] == "Owner" and search["source"] == crawler.ROBOTS_SOURCE
    assert search["action"].startswith("robots.txt on example.com disallows Googlebot (1 of 4 sitemap paths)")
    assert "/private/a/" in search["evidence"] and search["impact"] > policy["impact"]
    assert "not search inclusion or ranking" in policy["action"] and "never edits robots.txt" in policy["action"]
    assert set(first["current_keys"][crawler.ROBOTS_SOURCE]) >= {"robots search example.com", "robots policy example.com"}
    assert len(store.read_json(store.data("crawl", "example.com.json"))["last_checked"]) == 2      # home + 1 a run
    assert {k: first["sitemap_coverage"][k] for k in ("sitemap_urls", "checked", "never_checked")} ==         {"sitemap_urls": 4, "checked": 2, "never_checked": 2}

    box["robots"] = Robots(status=503)                                                 # unreadable: nothing decided
    second = crawler.run(_ctx(DAY + timedelta(days=1)), site)
    assert "current_keys" not in second and second["robots_blocked"] == first["robots_blocked"]
    assert store.sweep({}, DAY + timedelta(days=1)) == 0

    box["robots"] = parse_robots("User-agent: *\nAllow: /\n")                         # the owner lifted both
    third = crawler.run(_ctx(DAY + timedelta(days=2)), site)
    assert third["robots_blocked"] == {} and third["current_keys"] == {crawler.ROBOTS_SOURCE: []}
    assert third["sitemap_coverage"]["never_checked"] == 0                                # the rotation reached them all
    assert set(store.read_json(store.data("crawl", "example.com.json"))["last_checked"]) == {norm_url(u) for u in sitemap}
    other, _ = store.add_action("example.com", "fix the canonical", "crawler monitor", "Eng", when=DAY)
    current = {(crawler.ROBOTS_SOURCE, "example.com"): set(third["current_keys"][crawler.ROBOTS_SOURCE])}
    assert store.sweep(current, DAY + timedelta(days=2)) == 2
    assert [a["key"] for a in store.open_actions("example.com")] == [other["key"]]     # other crawler rows untouched
