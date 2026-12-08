"""v6 ops: parallel per-site steps (shared state never lost), the 90-day GA4 page pull, and the pruning executor
(prune_noindex: selection from the stored history, helper version gate, backup, live re-check, revert, caps).
No network: WordPress, GA4 and the live re-check are fakes."""
from __future__ import annotations

import csv
import json
import re
import threading
import time
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import cli, control, searchdata, store
from aeo.config import Config, Site, norm_url
from aeo.modules import Ctx, prune

DAY = date(2026, 12, 8)
DOM = "x.com"


def _ctx(cfg=None, logs=None) -> Ctx:
    cfg = cfg or Config(sites=[Site(domain=DOM, auto_fix=[prune.KIND])])
    return Ctx(cfg=cfg, day=DAY, drafter=None, log=(logs.append if logs is not None else (lambda *a: None)), deliver=False)


# ---------------- 1. parallel per-site steps ----------------

def test_parallel_steps_are_the_measured_slow_per_site_ones_and_never_the_writers():
    assert {"indexation", "triage", "bing", "crawl", "publish-index"} <= cli.PARALLEL_STEPS and cli.SITE_WORKERS == 4
    # live writes and modules with read-modify-write of shared files outside store.LOCK stay serial
    assert not cli.PARALLEL_STEPS & {"fix", "refresh", "prune", "entity", "answerability", "bing-submit", "weekly"}


@pytest.mark.parametrize("step", ["indexation", "triage", "bing"])
def test_parallel_sites_lose_no_shared_write(tmp_path, monkeypatch, step):
    """Nine sites at once, each adding, updating and closing actions, appending to the run log, posting and keeping a
    section: every write lands, ids stay unique, results come back in config order, and the sites really overlapped."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    live, peak, lock, N = [0], [0], threading.Lock(), 12

    def busy(ctx, site):
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        try:
            ids = []
            for i in range(N):
                row, _ = store.add_action(site.domain, f"{step} finding {i}", f"{step}:x", "Eng", when=DAY)
                ids.append(row["id"])
                store.log_run(step, site.domain, f"row {i}", DAY)
                time.sleep(0.0005)
            for i in ids[:4]:
                store.update_action(i, evidence=f"seen by {site.domain}")
            for i in ids[4:6]:
                store.close_action(i, DAY, "gone")
            store.write_post(DAY, step, site.domain, [f"*Do next* for {site.domain}"])
            store.prepend_section(site.domain, "log", [f"{step} {site.domain}"])
            return {"site": site.domain, "current_keys": {f"{step}:x": [site.domain]}}
        finally:
            with lock:
                live[0] -= 1

    monkeypatch.setitem(cli.PER_SITE, step, busy)
    sites = [Site(domain=f"s{n}.com") for n in range(9)]
    current: dict = {}
    out = cli.run_step(step, _ctx(), sites, SimpleNamespace(), current)
    assert list(out) == [s.domain for s in sites] and all(out[d]["site"] == d for d in out)
    assert peak[0] > 1                                            # the sites did run at the same time
    rows = store.actions()
    assert len(rows) == 9 * N and len({r["id"] for r in rows}) == 9 * N
    for s in sites:
        mine = [r for r in rows if r["site"] == s.domain]
        assert sum(1 for r in mine if r["evidence"] == f"seen by {s.domain}") == 4
        assert sum(1 for r in mine if r["status"] == "done") == 2
    assert len(store.read_jsonl(store.data("runlog.jsonl"))) == 9 * N
    post = store.path("reports", str(DAY), f"{step}.md").read_text(encoding="utf-8")
    assert all(f"## {s.domain}" in post for s in sites)
    assert current == {(f"{step}:x", s.domain): {s.domain} for s in sites}


def test_a_failing_site_in_a_parallel_step_is_reported_and_the_rest_finish(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)

    def flaky(ctx, site):
        if site.domain == "s1.com":
            raise RuntimeError("boom")
        return {"ok": True}
    monkeypatch.setitem(cli.PER_SITE, "triage", flaky)
    out = cli.run_step("triage", _ctx(), [Site(domain=f"s{n}.com") for n in range(4)], SimpleNamespace(), {})
    assert out["s1.com"]["failed"] and all(out[f"s{n}.com"].get("ok") for n in (0, 2, 3))


def _fake_pull(monkeypatch, calls, bing_live, bing_peak):
    monkeypatch.setattr(searchdata, "google_info", lambda: {"type": "service_account"})
    monkeypatch.setattr(searchdata, "google_session", lambda *scopes: object())
    monkeypatch.setenv("BING_API_KEY", "k")
    from aeo import bingapi
    monkeypatch.setattr(bingapi, "shared_client", lambda: object())
    monkeypatch.setattr(bingapi, "verified_sites", lambda c: [])
    lock = threading.Lock()

    def bing(site, client, user_sites, today, log=print, full=False):
        with lock:
            bing_live[0] += 1
            bing_peak[0] = max(bing_peak[0], bing_live[0])
        time.sleep(0.01)
        with lock:
            bing_live[0] -= 1
        return True
    monkeypatch.setattr(searchdata, "pull_gsc", lambda site, *a, **k: (time.sleep(0.01), True)[1])
    monkeypatch.setattr(searchdata, "pull_ga4", lambda site, *a, **k: True)
    monkeypatch.setattr(searchdata, "pull_bing", bing)
    monkeypatch.setattr(searchdata, "pull_sibling", lambda *a, **k: 0)
    monkeypatch.setattr(searchdata, "backfill_history", lambda *a, **k: "")
    monkeypatch.setattr(searchdata, "archive_window", lambda d: "")

    def refresh_index(site, sess, today, limit=300, log=print, deadline=None):
        calls.append((site.domain, deadline - time.monotonic()))
        return 1
    monkeypatch.setattr(searchdata, "refresh_index", refresh_index)


def test_pull_runs_sites_in_parallel_in_site_order_with_one_bing_call_at_a_time(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    calls, live, peak = [], [0], [0]
    _fake_pull(monkeypatch, calls, live, peak)
    sites = [Site(domain=f"s{n}.com") for n in range(6)]
    out = searchdata.pull(Config(sites=sites), sites, DAY, log=lambda *a: None, inspect_budget_s=600, workers=4)
    assert list(out) == [s.domain for s in sites]
    assert all(v == "gsc-api, ga4-api, bing-api, url-inspection" for v in out.values())
    assert peak[0] == 1                                          # the Bing key never sees two sites at once
    assert sorted(d for d, _ in calls) == sorted(s.domain for s in sites)
    assert all(share <= 600 + 1 for _, share in calls)          # no site is promised more than the whole budget


def test_pull_reraises_a_site_failure_after_the_other_sites_finished(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    calls, live, peak = [], [0], [0]
    _fake_pull(monkeypatch, calls, live, peak)
    done = []
    monkeypatch.setattr(searchdata, "archive_window", lambda d: done.append(d) or "")
    monkeypatch.setattr(searchdata, "pull_sibling", lambda site, *a, **k: (_ for _ in ()).throw(OSError("disk")) if site.domain == "s0.com" else 0)
    sites = [Site(domain=f"s{n}.com") for n in range(4)]
    with pytest.raises(OSError):
        searchdata.pull(Config(sites=sites, search_data_repo="o/r"), sites, DAY, log=lambda *a: None, workers=4)
    assert sorted(done) == ["s1.com", "s2.com", "s3.com"]


def test_inspect_budget_shares_what_is_left_and_takes_back_overruns():
    b = searchdata._InspectBudget(400, 2)
    first = b.take()
    b.settle(first, 0.0)          # the first site used nothing: the second gets everything
    assert (first, b.take()) == (200.0, 400.0)
    b = searchdata._InspectBudget(600, 6)       # four sites inspecting at once never hold more than the budget
    assert sum(b.take() for _ in range(4)) <= 600
    b = searchdata._InspectBudget(300, 3)
    s = b.take()
    b.settle(s, 150.0)            # 50 s over its share: the others get less
    assert b.take() == pytest.approx(75.0)


# ---------------- 2. GA4 page visits over 90 days ----------------

class _GA4:
    def __init__(self, rows: dict, fail=()):
        self.rows, self.fail, self.bodies = rows, set(fail), []

    def post(self, url, json=None, timeout=None):
        prop = url.split("/properties/")[1].split(":")[0]
        self.bodies.append((prop, json))
        if prop in self.fail:
            return SimpleNamespace(raise_for_status=lambda: (_ for _ in ()).throw(RuntimeError("403")))
        rows = [{"dimensionValues": [{"value": p}], "metricValues": [{"value": str(s)}, {"value": str(v)}]}
                for p, (s, v) in self.rows.get(prop, {}).items()]
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"rows": rows, "rowCount": len(rows)})


def test_ga4_pages_90d_sums_every_property_and_marks_a_failed_one_incomplete(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = Site(domain=DOM)
    g = _GA4({"1": {"/a/": (2, 3), "(not set)": (9, 9)}, "2": {"/a/": (1, 1), "/b/": (0, 4)}})
    assert searchdata.pull_ga4_pages_90d(site, g, ["1", "2"], DAY, log=lambda *a: None) == "ok"
    rows = {r["page"]: r for r in searchdata._read_csv(searchdata.folder(DOM) / searchdata.PAGES_90D)}
    assert rows == {"/a/": {"page": "/a/", "sessions": "3", "views": "4"}, "/b/": {"page": "/b/", "sessions": "0", "views": "4"}}
    meta = store.read_json(searchdata.folder(DOM) / "meta.json")["ga4_pages_90d"]
    assert meta["complete"] and meta["start"] == str(DAY - timedelta(days=90)) and meta["end"] == str(DAY - timedelta(days=1))
    assert searchdata.pull_ga4_pages_90d(site, g, ["1", "2"], DAY + timedelta(days=3)) == "fresh"
    assert searchdata.pull_ga4_pages_90d(site, _GA4({"1": {}}, fail={"2"}), ["1", "2"], DAY + timedelta(days=8),
                                         log=lambda *a: None) == "partial"
    assert not store.read_json(searchdata.folder(DOM) / "meta.json")["ga4_pages_90d"]["complete"]


# ---------------- 3. prune: which pages qualify ----------------

def _u(slug: str) -> str:
    return f"https://{DOM}/{slug}/"


def _row(slug: str, **kw) -> dict:
    r = {"url": _u(slug), "status": 200, "kind": "article", "words": 300, "published": "2025-01-10", "modified": "2025-06-01",
         "inlinks": 1, "links": []}
    r.update(kw)
    return r


def _csv_write(name: str, fields: list[str], rows: list[dict]) -> None:
    p = searchdata.folder(DOM) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def _home(tmp_path, monkeypatch, rows: list[dict], share=0.2, ga4=True, h16=True, weekly=(), daily=(), ga4_rows=(),
          ai=(), triage=()):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("indexation", f"{DOM}.json"), {"rate": share, "total": 100, "indexed": int(share * 100), "pages": []})
    store.write_rows(store.data("audit", f"{DOM}.json"), {norm_url(r["url"]): r for r in rows})
    meta = {"ga4_properties": {"1": {"status": "ok", "history": {"start": "2025-11-10", "end": str(DAY - timedelta(days=1))}}}}
    if h16:
        meta["history_16m"] = {"source": "api", "start": "2025-08-04", "end": "2026-12-02", "page_weeks": True}
    if ga4:
        meta["ga4_pages_90d"] = {"complete": True, "start": str(DAY - timedelta(days=90)), "end": str(DAY - timedelta(days=1)),
                                 "properties": ["1"], "failed": []}
    store.write_json(searchdata.folder(DOM) / "meta.json", meta)
    _csv_write("gsc_page_weekly_16m.csv", ["page", "week_start", "clicks", "impressions", "position"], list(weekly))
    _csv_write("gsc_page_daily.csv", ["date", "page", "clicks", "impressions", "position"], list(daily))
    _csv_write("ga4_pages_90d.csv", ["page", "sessions", "views"], list(ga4_rows))
    _csv_write("ai_referrals_history.csv", ["date", "property", "source", "landing", "channel", "sessions", "new_users", "key_events"], list(ai))
    p = store.data("triage", f"{DOM}.csv")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["url", "noindex", "triage_classification"])
        w.writeheader()
        w.writerows(triage)


def _plan(nav=frozenset()):
    return prune.plan(Site(domain=DOM), DAY, nav_html="<html><body><nav>" + "".join(f'<a href="{u}">x</a>' for u in nav)
                      + "</nav><main><a href=\"/not-nav/\">y</a></main></body></html>")


def _picked(p) -> set[str]:
    return {x["url"].split("/")[3] for x in p["picks"]}


def test_prune_picks_only_pages_without_any_traffic_in_the_whole_history(tmp_path, monkeypatch):
    rows = [_row("dead"), _row("old-clicks"), _row("recent-clicks"), _row("imp19"), _row("imp20"), _row("ga4"), _row("ai"),
            _row("long"), _row("long-thin", words=900), _row("young", published=str(DAY - timedelta(days=100))),
            _row("edited", modified=str(DAY - timedelta(days=30))), _row("linked", inlinks=6), _row("in-nav"),
            _row("refresh"), _row("about"), _row("cart"), _row("home", kind="home", url=f"https://{DOM}/"),
            _row("gone", status=404), _row("nodate", published=""), _row("bing")]
    rows[7]["words"] = 900
    weekly = [{"page": _u("old-clicks"), "week_start": "2025-09-01", "clicks": 3, "impressions": 40, "position": 9},   # before 2026
              {"page": _u("imp19"), "week_start": "2025-09-01", "clicks": 0, "impressions": 19, "position": 30},
              {"page": _u("imp20"), "week_start": "2025-09-01", "clicks": 0, "impressions": 12, "position": 30},
              {"page": _u("imp20"), "week_start": "2026-03-02", "clicks": 0, "impressions": 8, "position": 30}]
    daily = [{"date": "2026-11-20", "page": _u("recent-clicks"), "clicks": 1, "impressions": 2, "position": 4}]
    _home(tmp_path, monkeypatch, rows, weekly=weekly, daily=daily,
          ga4_rows=[{"page": "/ga4", "sessions": 0, "views": 1}],
          ai=[{"date": "2026-02-01", "property": "1", "source": "chatgpt.com", "landing": "/AI/", "channel": "AI Assistant",
               "sessions": 1, "new_users": 1, "key_events": 0}],
          triage=[{"url": _u("long-thin"), "noindex": "", "triage_classification": "missing-no-known-value"}])
    _csv_write("bing_pages.csv", ["page", "clicks", "impressions", "position"], [{"page": _u("bing"), "clicks": 1, "impressions": 3, "position": 5}])
    store.write_json(store.data("refresh", f"{DOM}.json"), {"items": [{"url": _u("refresh"), "status": "drafted"}]})
    p = _plan(nav={_u("in-nav")})
    assert _picked(p) == {"dead", "imp19", "long-thin"}
    s = p["skipped"]
    assert s["Google clicks in the stored history"] == 2 and s["20+ Google impressions"] == 1
    assert s["GA4 visits in 90 days"] == 1 and s["AI referrals"] == 1 and s["Bing clicks"] == 1 and s["not thin"] == 1
    assert s["in the navigation"] == 1 and s["open refresh or decision"] == 1 and s["trust or utility page"] == 2
    ev = next(x["evidence"] for x in p["picks"] if "imp19" in x["url"])
    assert ev["google_impressions_16m"] == 19 and ev["google_clicks"] == 0 and ev["backlinks"].startswith("not checked")


def test_prune_counts_internal_links_from_the_crawl_graph(tmp_path, monkeypatch):
    rows = [_row("target", inlinks=0)] + [_row(f"src{i}", words=2000, links=[norm_url(_u("target"))]) for i in range(6)]
    _home(tmp_path, monkeypatch, rows)
    assert _picked(_plan()) == set()                       # 6 posts link to it, though its own row says 0


@pytest.mark.parametrize("kw,blocker", [({"share": 0.5}, "50% or more"), ({"ga4": False}, "no GA4"),
                                        ({"h16": False}, "16-month")])
def test_prune_never_picks_when_the_site_or_a_source_does_not_allow_it(tmp_path, monkeypatch, kw, blocker):
    _home(tmp_path, monkeypatch, [_row("dead")], **kw)
    p = _plan()
    assert p["picks"] == [] and any(blocker in b for b in p["blockers"])
    if kw.get("ga4") is False:                             # reported as waiting for GA4, never picked
        assert [x["url"] for x in p["waiting_for_ga4"]] == [_u("dead")]
        assert p["waiting_for_ga4"][0]["evidence"]["ga4_visits_90d"] == "not available"


def test_prune_reads_no_navigation_means_no_pick(tmp_path, monkeypatch):
    _home(tmp_path, monkeypatch, [_row("dead")])
    monkeypatch.setattr(prune, "nav_urls", lambda site, html=None: None)
    p = prune.plan(Site(domain=DOM), DAY)
    assert p["picks"] == [] and any("navigation" in b for b in p["blockers"])


# ---------------- 4. prune: the writes ----------------

class Resp:
    def __init__(self, status, data=None):
        self.status_code, self._data = status, data

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeWP:
    """A WordPress with the helper: posts by id, their robots field, and every write."""

    def __init__(self, posts: dict, version=3, plugin="yoast", key=prune.YOAST_KEY, expose=True, modified="2025-06-01T00:00:00"):
        self.posts, self.version, self.plugin, self.key, self.expose = posts, version, plugin, key, expose
        self.base, self.writes, self.modified = "https://x.com/wp-json/wp/v2", [], modified
        self.session = SimpleNamespace(get=self.get, post=self.post)

    def helper(self):
        return {"version": self.version, "features": frozenset({"keep_modified", "seo_meta"}), "seo_plugin": self.plugin} if self.version else {}

    def find(self, url):
        for pid, p in self.posts.items():
            if norm_url(p["link"]) == norm_url(url):
                return {"kind": p.get("kind", "posts"), "id": pid, "link": p["link"], "modified": self.modified, "raw": ""}
        return None

    def get(self, url, params=None, timeout=None):
        p = self.posts[int(url.rsplit("/", 1)[1])]
        meta = {self.key: p["robots"]} if self.expose else {}
        return Resp(200, {"id": 1, "status": "publish", "link": p["link"], "date_gmt": p.get("date", "2025-01-10T00:00:00"),
                          "modified_gmt": p.get("modified", self.modified), "meta": meta})

    def post(self, url, params=None, json=None, timeout=None):
        pid = int(url.rsplit("/", 1)[1])
        self.writes.append((pid, json))
        assert json["aeo_keep_modified"] is True
        val = json["meta"][self.key]
        self.posts[pid]["robots"] = ("" if self.plugin == "yoast" else []) if val is None else val
        return Resp(200, {"id": pid, "meta": {self.key: self.posts[pid]["robots"]}, "modified_gmt": self.posts[pid].get("modified", self.modified)})


def _writer(tmp_path, monkeypatch, n=1, wp=None, live=True, paused=False, rows=None):
    _home(tmp_path, monkeypatch, rows or [_row(f"dead{i}") for i in range(n)])
    wp = wp or FakeWP({i + 1: {"link": _u(f"dead{i}"), "robots": ""} for i in range(n)})
    from aeo import wp as wpmod
    from aeo.modules import updates
    monkeypatch.setattr(wpmod, "WordPress", lambda domain: wp)
    monkeypatch.setattr(wpmod, "auth_for", lambda domain: ("u", "p"))
    monkeypatch.setattr(prune, "nav_urls", lambda site, html=None: set())
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, domain=None, skip=None: (False, ""))
    monkeypatch.setattr(prune, "_sleep", lambda s: None)
    checks = []
    monkeypatch.setattr(prune, "live_noindex", lambda url: (checks.append(url), (live(url) if callable(live) else live, "HTTP 200"))[1])
    if paused:
        store.write_json(store.path("control", "settings.json"), {"paused": [DOM]})
    return wp, checks


def test_prune_sets_noindex_with_a_backup_a_live_check_and_the_evidence(tmp_path, monkeypatch):
    wp, checks = _writer(tmp_path, monkeypatch)
    out = prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert out["applied"] == 1 and wp.writes == [(1, {"meta": {prune.YOAST_KEY: "1"}, "aeo_keep_modified": True})]
    assert checks == [_u("dead0")]
    rec = prune.records(DOM)[0]
    assert rec["result"] == "noindexed" and rec["before"] == "" and rec["after"] == "1" and rec["backlinks"].startswith("not checked")
    assert rec["evidence"]["google_clicks"] == 0 and rec["evidence"]["ga4_visits_90d"] == 0 and rec["evidence"]["words"] == 300
    backup = json.loads(store.path(rec["backup"]).read_text(encoding="utf-8"))
    assert backup == {"post_id": 1, "kind": "posts", "url": _u("dead0"), "key": prune.YOAST_KEY, "value": "", "seo_plugin": "yoast"}
    # the next run does not write the same page again
    assert prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)["applied"] == 0 and len(wp.writes) == 1


def test_prune_reverts_when_the_live_page_does_not_serve_noindex(tmp_path, monkeypatch):
    wp, checks = _writer(tmp_path, monkeypatch, live=False)
    out = prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert out["applied"] == 0 and out["reverted"] == 1 and len(checks) == 2             # one more look after a wait
    assert [w[1]["meta"][prune.YOAST_KEY] for w in wp.writes] == ["1", None]             # back to unset
    assert wp.posts[1]["robots"] == "" and prune.records(DOM)[0]["result"] == "reverted"


def test_prune_reverts_when_the_page_cannot_be_read_after_the_save(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch, live=None)
    prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert wp.posts[1]["robots"] == "" and prune.records(DOM)[0]["result"] == "reverted"


def test_a_failed_revert_is_an_owner_action_with_the_backup(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch, live=False)
    orig = wp.post

    def post(url, params=None, json=None, timeout=None):
        if json["meta"][prune.YOAST_KEY] is None:
            return Resp(403, {"code": "rest_forbidden"})
        return orig(url, params=params, json=json, timeout=timeout)
    wp.session.post = post
    prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert prune.records(DOM)[0]["result"] == "revert_failed"
    assert any("revert failed" in a["action"] and "backups/" in a["evidence"] for a in store.open_actions(DOM))


def test_prune_caps_writes_per_site_per_day(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch, n=13)
    assert prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)["applied"] == prune.CAP_PER_DAY == 10
    again = prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert again["applied"] == 0 and "daily cap" in again["reason"] and len(wp.writes) == 10


def test_reverted_writes_count_against_the_cap(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch, n=13, live=False)
    prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert sum(1 for _, j in wp.writes if j["meta"][prune.YOAST_KEY] == "1") == 10


@pytest.mark.parametrize("case,reason", [("old_helper", "needs helper version 3"), ("no_helper", "needs helper"),
                                         ("paused", "paused"), ("off", "not switched on"), ("dry", "dry run")])
def test_prune_never_writes_without_switch_helper_or_while_paused(tmp_path, monkeypatch, case, reason):
    wp = FakeWP({1: {"link": _u("dead0"), "robots": ""}}, version={"old_helper": 2, "no_helper": 0}.get(case, 3))
    _writer(tmp_path, monkeypatch, wp=wp, paused=case == "paused")
    site = Site(domain=DOM, auto_fix=[] if case == "off" else [prune.KIND])
    out = prune.run(_ctx(Config(sites=[site])), site, apply=case != "dry")
    assert out["planned"] == 1 and out["applied"] == 0 and reason in out["reason"] and wp.writes == []


def test_prune_rereads_wordpress_dates_and_skips_a_page_the_owner_edited(tmp_path, monkeypatch):
    wp = FakeWP({1: {"link": _u("dead0"), "robots": "", "modified": str(DAY - timedelta(days=20)) + "T10:00:00"}})
    _writer(tmp_path, monkeypatch, wp=wp)
    out = prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert out["applied"] == 0 and wp.writes == [] and "edited" in out["results"][0]["detail"]


def test_prune_skips_when_the_helper_does_not_expose_the_robots_field(tmp_path, monkeypatch):
    wp = FakeWP({1: {"link": _u("dead0"), "robots": ""}}, expose=False)
    _writer(tmp_path, monkeypatch, wp=wp)
    out = prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert wp.writes == [] and "needs helper" in out["results"][0]["detail"]


def test_rank_math_keeps_the_other_directives_and_unprune_restores_them(tmp_path, monkeypatch):
    wp = FakeWP({1: {"link": _u("dead0"), "robots": ["index", "nofollow"]}}, plugin="rankmath", key=prune.RANKMATH_KEY)
    _writer(tmp_path, monkeypatch, wp=wp)
    prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert wp.posts[1]["robots"] == ["nofollow", "noindex"]
    res = prune.revert_page(_ctx(), Site(domain=DOM), _u("dead0"))
    assert res["result"] == "unpruned" and wp.posts[1]["robots"] == ["index", "nofollow"]
    assert prune.records(DOM)[-1]["result"] == "unpruned"


def test_the_action_plan_passes_the_skill_validator_and_a_blocked_plan_writes_nothing(tmp_path, monkeypatch):
    items = [{"url": _u("dead0"), "evidence": {"google_clicks": 0}}]
    assert prune.validate(prune.action_plan(Site(domain=DOM), DAY, items)).get("status") != "blocked"
    wp, _ = _writer(tmp_path, monkeypatch)
    monkeypatch.setattr(prune, "validate", lambda actions: {"status": "blocked", "errors": ["no"]})
    out = prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert wp.writes == [] and "safety check" in out["reason"]


def test_utility_pages_of_the_open_ask_are_noindexed_and_legal_pages_never(tmp_path, monkeypatch):
    rows = [_row("dead0", words=3000)]                       # no content pick: only the utility ask
    wp = FakeWP({7: {"link": _u("cart"), "robots": "", "kind": "pages"}, 8: {"link": _u("privacy-policy"), "robots": "", "kind": "pages"},
                 9: {"link": _u("checkout"), "robots": "", "kind": "posts"}})
    _writer(tmp_path, monkeypatch, wp=wp, rows=rows)
    store.write_json(store.data("indexation", f"{DOM}.json"), {"rate": 0.2, "total": 100, "pages": [
        {"url": _u("cart"), "bucket": "utility"}, {"url": _u("privacy-policy"), "bucket": "utility"},
        {"url": _u("checkout"), "bucket": "utility"}]})
    a, _ = store.add_action(DOM, "drop 3 utility URLs", "index:utility_in_sitemap", "owner", key="index-utility_in_sitemap", when=DAY)
    prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert [w[0] for w in wp.writes] == [7]                   # the cart page; checkout is a post, privacy is legal
    row = next(r for r in store.actions() if r["id"] == a["id"])
    assert row["status"] == "open" and "noindexed 1 utility pages (/cart/)" in row["evidence"] and "/privacy-policy/" in row["evidence"]


def test_unprune_without_a_record_changes_nothing(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch)
    assert prune.revert_page(_ctx(), Site(domain=DOM), _u("dead0"))["result"] == "absent" and wp.writes == []


# ---------------- 5. wiring ----------------

def test_prune_noindex_is_a_switch_everywhere():
    assert prune.KIND in control.FIXES and control.validate("fix", f"{DOM}:{prune.KIND}", "enable") is None
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    assert f'"{prune.KIND}"' in (root / "functions" / "api" / "[[path]].js").read_text(encoding="utf-8")
    app = (root / "aeo" / "dashboard" / "app.js").read_text(encoding="utf-8")
    assert f'"{prune.KIND}"]' in app and f"{prune.KIND}: " in app
    php = (root / "infra" / "wordpress" / "aeo-engine-helper.php").read_text(encoding="utf-8")
    assert "define('AEO_ENGINE_HELPER_VERSION', 3)" in php and "'robots'" in php
    assert "register_post_meta($type, '_yoast_wpseo_meta-robots-noindex', $args)" in php
    assert "register_post_meta($type, 'rank_math_robots', $args)" in php
    assert php.count("current_user_can('edit_post', $post_id)") >= 3       # the robots fields keep the per-post check


def test_prune_runs_after_triage_only_where_switched_on(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monday = date(2026, 12, 7)
    on = Config(sites=[Site(domain=DOM, auto_fix=[prune.KIND])])
    steps = cli.due(monday, "morning", on)
    assert steps.index("prune") > steps.index("triage") and steps.index("prune") < steps.index("refresh")
    assert "prune" in cli.due(DAY, "morning", on)
    assert "prune" not in cli.due(monday, "morning", Config(sites=[Site(domain=DOM, auto_fix=["internal_links"])]))


# ---------------- 6. repository growth: per-run artefacts nobody reads ----------------

def test_housekeeping_deletes_only_unread_artefacts_past_their_window(tmp_path, monkeypatch):
    from aeo import housekeeping
    monkeypatch.setattr(store, "ROOT", tmp_path)
    plans = store.data("fixes", "plans")
    for d in (DAY - timedelta(days=45), DAY - timedelta(days=31), DAY - timedelta(days=30), DAY):
        store.write_json(plans / f"{DOM}-{d}.json", {"actions": []})
    store.write_json(store.data("fixes", f"{DOM}.json"), [{"date": "2026-01-01"}])        # the fix log itself: never
    snaps = store.data("search", DOM, "snapshots")
    days = [DAY - timedelta(days=n) for n in (120, 100, 70, 64, 63, 30, 7)]
    for d in days:
        store.write_json(snaps / f"{d}.json", {"u": 1})
    out = housekeeping.run(DAY, log=lambda *a: None)
    assert out == {"fix_plans": 2, "snapshots": 4}
    assert sorted(p.name for p in plans.iterdir()) == [f"{DOM}-{DAY - timedelta(days=30)}.json", f"{DOM}-{DAY}.json"]
    assert store.data("fixes", f"{DOM}.json").exists()
    left = sorted(p.stem for p in snaps.iterdir())
    assert left == [str(DAY - timedelta(days=n)) for n in (63, 30, 7)]
    # with nothing recent, the snapshot opportunities reads (newest at least 21 days old) survives any age
    for p in snaps.iterdir():
        p.unlink()
    store.write_json(snaps / f"{DAY - timedelta(days=200)}.json", {"u": 1})
    store.write_json(snaps / f"{DAY - timedelta(days=150)}.json", {"u": 1})
    housekeeping.run(DAY, log=lambda *a: None)
    assert [p.stem for p in snaps.iterdir()] == [str(DAY - timedelta(days=150))]
    from aeo.modules import opportunities
    assert opportunities._snapshot(Site(domain=DOM), SimpleNamespace(pages={}), DAY) == {"u": 1}


def test_nothing_but_their_writer_reads_the_files_housekeeping_deletes():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    sources = [p for p in list((root / "aeo").rglob("*.py")) + list((root / "functions").rglob("*.js")) + [root / "aeo" / "dashboard" / "app.js"]
               if "vendor" not in p.parts]
    plans = {p.relative_to(root).as_posix() for p in sources if re.search(r'"fixes",\s*"plans"|fixes/plans', p.read_text(encoding="utf-8"))}
    assert plans == {"aeo/modules/fixer.py", "aeo/housekeeping.py"}
    snaps = {p.relative_to(root).as_posix() for p in sources if '"snapshots"' in p.read_text(encoding="utf-8")}
    assert snaps == {"aeo/modules/opportunities.py", "aeo/housekeeping.py"}


# ---------------- 7. review fixes: renamed pages, a re-check that raises, retries ----------------

def test_a_renamed_page_keeps_the_clicks_of_its_old_address(tmp_path, monkeypatch):
    weekly = [{"page": f"https://{DOM}/old-name/", "week_start": "2025-09-01", "clicks": 4, "impressions": 30, "position": 8}]
    _home(tmp_path, monkeypatch, [_row("dead"), _row("moved", final_url=_u("dead"))], weekly=weekly)
    store.write_json(store.data("crawl", f"{DOM}-redirects.json"), {"links": [
        {"source": _u("x"), "href": f"https://{DOM}/old-name/", "status": 301, "location": _u("dead")}]})
    p = _plan()
    assert p["picks"] == [] and p["skipped"]["Google clicks in the stored history"] == 1 and p["skipped"]["redirects elsewhere"] == 1


def test_a_recheck_that_raises_still_reverts(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch)
    monkeypatch.setattr(prune, "live_noindex", lambda url: (_ for _ in ()).throw(ValueError("bad html")))
    prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert wp.posts[1]["robots"] == "" and prune.records(DOM)[0]["result"] == "reverted"


def test_a_reverted_page_waits_a_week_and_an_unpruned_page_is_never_tried_again(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch, n=2, live=lambda url: "dead1" in url)
    site = Site(domain=DOM, auto_fix=[prune.KIND])
    prune.run(_ctx(), site, apply=True)
    assert {r["url"]: r["result"] for r in prune.records(DOM)} == {_u("dead0"): "reverted", _u("dead1"): "noindexed"}
    n = len(wp.writes)
    prune.run(_ctx(), site, apply=True)                                    # same day: nothing again
    assert len(wp.writes) == n
    assert prune.revert_page(_ctx(), site, _u("dead1"))["result"] == "unpruned"
    later = Ctx(cfg=_ctx().cfg, day=DAY + timedelta(days=8), drafter=None, log=lambda *a: None, deliver=False)
    monkeypatch.setattr(prune, "live_noindex", lambda url: (True, "HTTP 200"))
    prune.run(later, site, apply=True)
    assert [r["result"] for r in prune.records(DOM) if r["url"] == _u("dead1")] == ["unpruned"]   # the owner's word holds
    assert any(r["result"] == "noindexed" and r["url"] == _u("dead0") for r in prune.records(DOM))  # retried after a week


def test_two_sites_on_one_search_console_property_never_inspect_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    calls, live, peak = [], [0], [0]
    _fake_pull(monkeypatch, calls, live, peak)
    busy, top, lock = [0], [0], threading.Lock()

    def refresh_index(site, sess, today, limit=300, log=print, deadline=None):
        with lock:
            busy[0] += 1
            top[0] = max(top[0], busy[0])
        time.sleep(0.02)
        with lock:
            busy[0] -= 1
        return 1
    monkeypatch.setattr(searchdata, "refresh_index", refresh_index)
    sites = [Site(domain=f"s{n}.com", gsc_property="sc-domain:shared.com") for n in range(4)]
    searchdata.pull(Config(sites=sites), sites, DAY, log=lambda *a: None, workers=4)
    assert top[0] == 1
