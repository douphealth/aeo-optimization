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
from pathlib import Path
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
    assert not cli.PARALLEL_STEPS & {"refresh", "prune", "entity", "answerability", "bing-submit", "weekly"}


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
    r = {"url": _u(slug), "status": 200, "kind": "article", "words": 300, "affiliate_links": 0, "published": "2025-01-10", "modified": "2025-06-01",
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
          ai=(), triage=(), bing=True, bing_rows=(), links=()):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("indexation", f"{DOM}.json"), {"rate": share, "total": 100, "indexed": int(share * 100), "pages": []})
    store.write_rows(store.data("audit", f"{DOM}.json"), {norm_url(r["url"]): r for r in rows})
    meta = {"ga4_properties": {"1": {"status": "ok", "history": {"start": "2025-11-10", "end": str(DAY - timedelta(days=1))}}},
            "page_daily": {"source": "api", "start": "2026-08-08", "end": str(DAY)}}   # runs move up to 8 days on
    if h16:
        meta["history_16m"] = {"source": "api", "start": "2025-08-04", "end": "2026-12-02", "page_weeks": True}
    if bing:
        meta["bing"] = {"source": "api", "pulled": str(DAY), "pages_all_start": "2026-06-01", "pages_all_end": "2026-12-03",
                        "pages_all_weeks": 27, "links_day": str(DAY - timedelta(days=2)), "links_complete": True,
                        "links_pages": 1}
        _csv_write("bing_pages_all.csv", ["page", "clicks", "impressions"], list(bing_rows))
        _csv_write("bing_links.csv", ["url", "count"], list(links))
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
    rows = [_row("dead"), _row("old-clicks"), _row("recent-clicks"), _row("imp19"), _row("imp20"), _row("imp-old"), _row("ga4"), _row("ai"),
            _row("long"), _row("long-thin", words=900), _row("young", published=str(DAY - timedelta(days=100))),
            _row("edited", modified=str(DAY - timedelta(days=30))), _row("linked", inlinks=6), _row("in-nav"),
            _row("refresh"), _row("about"), _row("cart"), _row("home", kind="home", url=f"https://{DOM}/"),
            _row("gone", status=404), _row("nodate", published=""), _row("bing")]
    rows[8]["words"] = 900
    weekly = [{"page": _u("old-clicks"), "week_start": "2025-09-01", "clicks": 3, "impressions": 40, "position": 9},   # before 2026
              {"page": _u("imp19"), "week_start": "2025-09-01", "clicks": 0, "impressions": 19, "position": 30},
              {"page": _u("imp20"), "week_start": "2025-09-01", "clicks": 0, "impressions": 12, "position": 30},
              {"page": _u("imp20"), "week_start": "2026-03-02", "clicks": 0, "impressions": 8, "position": 30},
              {"page": _u("imp-old"), "week_start": "2025-09-01", "clicks": 0, "impressions": 25, "position": 30}]   # old only
    daily = [{"date": "2026-11-20", "page": _u("recent-clicks"), "clicks": 1, "impressions": 2, "position": 4},
             {"date": "2026-11-25", "page": _u("imp20"), "clicks": 0, "impressions": 20, "position": 30}]   # 20 in 90 days
    _home(tmp_path, monkeypatch, rows, weekly=weekly, daily=daily,
          ga4_rows=[{"page": "/ga4", "sessions": 0, "views": 1}],
          ai=[{"date": "2026-02-01", "property": "1", "source": "chatgpt.com", "landing": "/AI/", "channel": "AI Assistant",
               "sessions": 1, "new_users": 1, "key_events": 0}],
          triage=[{"url": _u("long-thin"), "noindex": "", "triage_classification": "missing-no-known-value"}],
          bing_rows=[{"page": _u("bing"), "clicks": 1, "impressions": 3}])   # an old bucket: not in the 4-week bing_pages.csv
    store.write_json(store.data("refresh", f"{DOM}.json"), {"items": [{"url": _u("refresh"), "status": "drafted"}]})
    p = _plan(nav={_u("in-nav")})
    assert _picked(p) == {"dead", "imp19", "long-thin", "imp-old"}   # imp-old: 25 impressions, none in 90 days
    s = p["skipped"]
    assert s["Google clicks in the stored history"] == 2 and s["20+ Google impressions"] == 1
    assert s["GA4 visits in 90 days"] == 1 and s["AI referrals"] == 1 and s["Bing clicks"] == 1 and s["not thin"] == 1
    assert s["in the navigation"] == 1 and s["open refresh or decision"] == 1 and s["trust or utility page"] == 2
    ev = next(x["evidence"] for x in p["picks"] if "imp19" in x["url"])
    assert ev["google_impressions_16m"] == 19 and ev["google_clicks"] == 0 and ev["backlinks"] == "0 (Bing inbound links, 2026-12-06)" and ev["inbound_links"] == 0


def test_prune_counts_internal_links_from_the_crawl_graph(tmp_path, monkeypatch):
    rows = [_row("target", inlinks=0)] + [_row(f"src{i}", words=2000, links=[norm_url(_u("target"))]) for i in range(6)]
    _home(tmp_path, monkeypatch, rows)
    assert _picked(_plan()) == set()                       # 6 posts link to it, though its own row says 0


@pytest.mark.parametrize("kw,blocker", [({"share": 0.5}, "50% or more"), ({"ga4": False}, "no GA4"),
                                        ({"h16": False}, "16-month"), ({"bing": False}, "no Bing pull")])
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
        if url.endswith("/revisions"):     # a post's "revisions": UTC times; none given: not readable with this login
            revs = self.posts[int(url.rsplit("/", 2)[1])].get("revisions")
            return Resp(403, {"code": "rest_forbidden"}) if revs is None else Resp(200, [{"id": i, "date_gmt": t} for i, t in enumerate(revs)])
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
    assert rec["result"] == "noindexed" and rec["before"] == "" and rec["after"] == "1" and rec["backlinks"] == "0 (Bing inbound links, 2026-12-06)"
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
    assert "define('AEO_ENGINE_HELPER_VERSION', 4)" in php and "'robots'" in php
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


# ---------------- review fixes: stopped runs, Bing history, GA4 403/thresholds, reverts ----------------

def _later(days=8) -> Ctx:
    return Ctx(cfg=_ctx().cfg, day=DAY + timedelta(days=days), drafter=None, log=lambda *a: None, deliver=False)


def _killed(url):
    raise KeyboardInterrupt   # a cancelled job: not an Exception, never caught by the step


def test_a_run_stopped_between_save_and_check_is_settled_by_the_next_run(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch)
    site = Site(domain=DOM, auto_fix=[prune.KIND])
    monkeypatch.setattr(prune, "live_noindex", _killed)
    with pytest.raises(KeyboardInterrupt):
        prune.run(_ctx(), site, apply=True)
    rec = prune.records(DOM)[0]
    assert rec["result"] == "saving" and rec["before"] == "" and "stopped" in rec["detail"] and wp.posts[1]["robots"] == "1"
    assert prune.written_today(DOM, DAY) == 1
    monkeypatch.setattr(prune, "live_noindex", lambda url: (True, "HTTP 200"))
    out = prune.run(_later(1), site, apply=True)          # settled first: the live page serves noindex
    rec = prune.records(DOM)[0]
    assert out["settled"] == 1 and rec["result"] == "noindexed" and "settled" in rec["recheck"]
    assert len(prune.records(DOM)) == 1 and len(wp.writes) == 1      # never picked again, no 'already' with before='1'
    assert prune.revert_page(_later(2), site, _u("dead0"))["result"] == "unpruned" and wp.posts[1]["robots"] == ""


def test_a_stopped_save_without_a_live_noindex_is_put_back_and_blocks_while_unreadable(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch)
    site = Site(domain=DOM, auto_fix=[prune.KIND])
    monkeypatch.setattr(prune, "live_noindex", _killed)
    with pytest.raises(KeyboardInterrupt):
        prune.run(_ctx(), site, apply=True)
    orig = wp.session.get
    wp.session.get = lambda url, params=None, timeout=None: Resp(403, {})
    out = prune.run(_later(1), site, apply=True)            # field unreadable: nothing settled, nothing new
    assert out.get("unsettled") == 1 and "not settled" in out["reason"] and len(wp.writes) == 1
    wp.session.get = orig
    monkeypatch.setattr(prune, "live_noindex", lambda url: (False, "HTTP 200"))
    prune.run(_later(2), site, apply=True)
    rec = prune.records(DOM)[0]
    assert rec["result"] == "reverted" and wp.posts[1]["robots"] == ""


def test_a_stopped_save_that_never_landed_is_interrupted_and_unprune_of_saving_works(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch)
    site = Site(domain=DOM, auto_fix=[prune.KIND])
    monkeypatch.setattr(prune, "live_noindex", _killed)
    with pytest.raises(KeyboardInterrupt):
        prune.run(_ctx(), site, apply=True)
    # the owner unprunes before any run settles it: the prior value comes from the record (backup as fallback)
    res = prune.revert_page(_ctx(), site, _u("dead0"))
    assert res["result"] == "unpruned" and wp.posts[1]["robots"] == ""
    assert prune.written_today(DOM, DAY) == 1               # unprune never frees a slot of today's cap
    rec = dict(prune.records(DOM)[0], result="saving")
    rec.pop("before")
    prune._save_record(DOM, rec)                            # an older record without `before`: the backup has it
    assert prune._prior_value(DOM, rec) == ""
    out = prune.run(_later(1), site, apply=True)
    assert prune.records(DOM)[0]["result"] == "interrupted" and out["settled"] == 1


def test_already_noindex_from_the_engine_carries_the_owners_value_forward(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch)
    site = Site(domain=DOM, auto_fix=[prune.KIND])
    wp.posts[1]["robots"] = "1"     # the engine's earlier save is live; its record failed to revert
    prune._save_record(DOM, {"id": "old", "date": str(DAY - timedelta(days=30)), "url": _u("dead0"), "result": "revert_failed",
                             "seo_plugin": "yoast", "key": prune.YOAST_KEY, "post_id": 1, "kind": "posts",
                             "before": "2", "after": "1", "backup": "backups/x.com/1-old.json"})
    prune.noindex_one(_ctx(), site, wp, "yoast", {"url": _u("dead0"), "evidence": {}}, "prune")
    rec = prune.records(DOM)[-1]
    assert rec["result"] == "already" and rec["before"] == "2" and rec["engine_noindex"]
    assert prune.revert_page(_ctx(), site, _u("dead0"))["result"] == "unpruned" and wp.posts[1]["robots"] == "2"


def test_unprune_refuses_when_someone_else_changed_the_field(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch)
    site = Site(domain=DOM, auto_fix=[prune.KIND])
    prune.run(_ctx(), site, apply=True)
    wp.posts[1]["robots"] = "2"                              # the owner set "index" by hand since
    res = prune.revert_page(_ctx(), site, _u("dead0"))
    assert res["result"] == "refused" and wp.posts[1]["robots"] == "2" and len(wp.writes) == 1
    assert prune.records(DOM)[0]["result"] == "noindexed"


def test_unprune_never_frees_todays_cap(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch, n=12)
    site = Site(domain=DOM, auto_fix=[prune.KIND])
    prune.run(_ctx(), site, apply=True)
    assert prune.revert_page(_ctx(), site, _u("dead0"))["result"] == "unpruned"
    again = prune.run(_ctx(), site, apply=True)
    assert "daily cap" in again["reason"] and sum(1 for _, j in wp.writes if j["meta"][prune.YOAST_KEY] == "1") == 10


def test_yoast_default_zero_is_the_same_setting_as_unset_on_revert(tmp_path, monkeypatch):
    wp, _ = _writer(tmp_path, monkeypatch, live=False)
    wp.posts[1]["robots"] = "0"
    orig = wp.post

    def post(url, params=None, json=None, timeout=None):   # Yoast deletes a value equal to its default "0"
        r = orig(url, params, json, timeout)
        if json["meta"][wp.key] in ("0", None):
            wp.posts[1]["robots"] = ""
            r._data["meta"][wp.key] = ""
        return r
    wp.session.post = post
    out = prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert out["results"][0]["result"] == "reverted" and not any("revert failed" in a["action"] for a in store.open_actions(DOM))


def test_rank_math_directives_the_helper_would_drop_are_left_alone(tmp_path, monkeypatch):
    wp = FakeWP({1: {"link": _u("dead0"), "robots": ["index", "max-snippet"]}}, plugin="rankmath", key=prune.RANKMATH_KEY)
    _writer(tmp_path, monkeypatch, wp=wp)
    out = prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    assert wp.writes == [] and "max-snippet" in out["results"][0]["detail"]
    php = (Path(__file__).resolve().parents[1] / "infra" / "wordpress" / "aeo-engine-helper.php").read_text(encoding="utf-8")
    known = re.search(r"\$known = array\(([^)]*)\)", php).group(1)
    assert set(re.findall(r"'([a-z]+)'", known)) == set(prune.RANKMATH_KNOWN)


@pytest.mark.parametrize("meta,blocker", [
    ({"bing": {"source": "api", "pulled": "2026-11-20", "pages_all_end": "2026-11-15", "pages_all_start": "2026-05-01"}}, "older than"),
    ({"bing": {"source": "github:x/y", "pulled": "2026-12-08", "end": "2026-12-03"}}, "API"),
    ({"page_daily": {"start": "2026-08-08", "end": "2026-11-20"}}, "daily page rows end"),
    ({"page_daily": {"start": "2026-12-05", "end": "2026-12-08"}}, "gap"),
    ({"ga4_pages_90d": {"complete": False, "failed": ["9"], "forbidden": ["9"]}}, "HTTP 403"),
    ({"ga4_pages_90d": {"complete": False, "failed": ["9"], "thresholded": ["9"]}}, "thresholded"),
])
def test_prune_blocks_on_stale_or_incomplete_bing_google_or_ga4(tmp_path, monkeypatch, meta, blocker):
    _home(tmp_path, monkeypatch, [_row("dead")])
    m = store.read_json(searchdata.folder(DOM) / "meta.json")
    store.write_json(searchdata.folder(DOM) / "meta.json", {**m, **meta})
    p = _plan()
    assert p["picks"] == [] and any(blocker in b for b in p["blockers"]), p["blockers"]


def test_google_rows_after_the_16_month_file_add_up_and_the_evidence_names_its_windows(tmp_path, monkeypatch):
    weekly = [{"page": _u("late"), "week_start": "2025-09-01", "clicks": 0, "impressions": 12, "position": 30}]
    daily = [{"date": "2026-12-04", "page": _u("late"), "clicks": 0, "impressions": 8, "position": 30},
             {"date": "2026-11-10", "page": _u("late"), "clicks": 0, "impressions": 12, "position": 30},
             {"date": "2026-12-01", "page": _u("dead"), "clicks": 0, "impressions": 15, "position": 30}]   # inside the 16m file
    _home(tmp_path, monkeypatch, [_row("late"), _row("dead")], weekly=weekly, daily=daily)
    p = _plan()
    assert _picked(p) == {"dead"} and p["skipped"]["20+ Google impressions"] == 1          # 12 + 8 in the last 90 days
    ev = p["picks"][0]["evidence"]
    assert ev["google_search_types"] == "web only" and "Discover" in ev["windows"]["google"]
    assert ev["windows"]["google_impressions"].startswith(str(DAY - timedelta(days=90))) and ev["google_impressions_window"] == 15
    assert ev["windows"]["bing"].startswith("2026-06-01..2026-12-03") and "ga4" in ev["windows"] and "ai" in ev["windows"]


def test_bing_pull_keeps_every_weekly_bucket_for_prune(tmp_path, monkeypatch):
    from aeo import bingapi
    monkeypatch.setattr(store, "ROOT", tmp_path)

    def ms(d):
        return f"/Date({int(time.mktime(d.timetuple()) * 1000) + 12 * 3600 * 1000})/"
    weeks = [DAY - timedelta(days=7 * i + 2) for i in range(26)]
    pages = [{"Date": ms(w), "Query": _u("old" if i == 25 else "new"), "Clicks": 1 if i == 25 else 0, "Impressions": 2}
             for i, w in enumerate(weeks)]

    class C:
        def get(self, method, patient=True, **kw):
            return {"GetPageStats": pages}.get(method, [])
    f = searchdata.folder(DOM)
    meta = bingapi.pull_site(C(), Site(domain=DOM), "https://x.com/", f, DAY, log=lambda *a: None)
    four = {r["page"] for r in searchdata._read_csv(f / "bing_pages.csv")}
    every = {r["page"]: r for r in searchdata._read_csv(f / "bing_pages_all.csv")}
    assert _u("old") not in four and every[_u("old")]["clicks"] == "1" and meta["pages_all_weeks"] == 26
    assert meta["pages_all_start"] < meta["start"] and meta["pages_all_end"] == meta["end"]


class _HTTPErr(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.response = SimpleNamespace(status_code=status)


def test_ga4_403_is_reported_and_asked_weekly_and_thresholds_mark_incomplete(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site, asked, logs = Site(domain=DOM), [], []

    class G:
        def __init__(self, thresholded=False):
            self.thresholded = thresholded

        def post(self, url, json=None, timeout=None):
            prop = url.split("/properties/")[1].split(":")[0]
            asked.append(prop)

            def boom():
                raise _HTTPErr(403)
            if prop == "9":
                return SimpleNamespace(raise_for_status=boom)
            rows = [{"dimensionValues": [{"value": "/a/"}], "metricValues": [{"value": "1"}, {"value": "1"}]}]
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
                "rows": rows, "rowCount": 1, "metadata": {"subjectToThresholding": True} if self.thresholded else {}})
    assert searchdata.pull_ga4_pages_90d(site, G(), ["1", "9"], DAY, log=logs.append) == "partial"
    m = store.read_json(searchdata.folder(DOM) / "meta.json")["ga4_pages_90d"]
    assert m["forbidden"] == ["9"] and not m["complete"] and any("HTTP 403" in x for x in logs)
    n = len(asked)
    assert searchdata.pull_ga4_pages_90d(site, G(), ["1", "9"], DAY + timedelta(days=3)) == "fresh" and len(asked) == n
    assert searchdata.pull_ga4_pages_90d(site, G(), ["1", "9"], DAY + timedelta(days=7), log=logs.append) == "partial"
    assert len(asked) > n                                                       # weekly, not never
    assert searchdata.pull_ga4_pages_90d(site, G(thresholded=True), ["1"], DAY + timedelta(days=14), log=logs.append) == "partial"
    m = store.read_json(searchdata.folder(DOM) / "meta.json")["ga4_pages_90d"]
    assert m["thresholded"] == ["1"] and not m["complete"]


def test_prune_sites_list_no_ga4_property_known_to_answer_403():
    # a site with prune on must list only GA4 properties the engine can read, or its 90-day visits are never complete
    # (409497113 and 375653719 answered 403 on 2026-12-08 and were taken out of sites.yaml)
    from aeo.config import load
    cfg = load(Path(__file__).resolve().parents[1] / "sites.yaml")
    unreadable = {"409497113", "375653719"}
    for s in cfg.sites:
        assert not unreadable & {str(p) for p in s.ga4_properties}, s.domain
    fr = next(s for s in cfg.sites if s.domain == "frenchyfab.com")
    assert prune.KIND in cfg.fixes_for(fr) and "unverified" not in prune.WRITTEN


# ---------------- 5. prune: edits no engine explains are the owner's ----------------

EDIT_DAY = DAY - timedelta(days=20)        # inside the 90-day window
AMAZON_EDITS = "https://raw.githubusercontent.com/douphealth/amazon-optimization/main/data/edits.csv"


def _fixes(*rows):
    store.write_json(store.data("fixes", f"{DOM}.json"), [dict({"url": _u("dead0"), "post_id": 1, "result": "live"}, **r) for r in rows])


def _siblings(monkeypatch, edits: str | None):
    """This run's coordination: amazon-optimization's edits.csv (None: it does not answer), nothing else published."""
    from aeo import coord

    # v20 (C29.C): inside a run prune reads the Index Engine's claims and ACE's evidence; both readable, nothing in them
    ie = json.dumps({"schema": coord.SCHEMA, "repo": coord.INDEX_ENGINE, "domain": DOM, "updated": str(DAY),
                     "covers": ["bing", "edit", "indexnow", "inspect"], "claims": []})
    ace_ev = "url,site,has_box,amazon_clicks,est_amazon_clicks_28d,lease_engine\n"

    def fetch(url):
        if url == AMAZON_EDITS:
            return (200, edits) if edits is not None else (500, "")
        if url == coord.RAW.format(repo=coord.INDEX_ENGINE, path=f"data/coord/{DOM}.json"):
            return 200, ie
        if url == coord.RAW.format(repo=coord.AMAZON, path="data/evidence/urls.csv"):
            return 200, ace_ev
        return 404, ""
    monkeypatch.setattr(coord, "_RUN", coord.Coord(fetch=fetch, today=DAY, log=lambda *a: None))


def _edit_row(day, url=None, pid="1", change="box_added"):
    return f"{day},{DOM},{url or _u('dead0')},{pid},{change},,{day},fixed\n"


@pytest.mark.parametrize("fix,kw,picked", [
    ({"fix": "faq_schema", "date": str(EDIT_DAY)}, {}, True),                              # the engine's save moved the date
    ({"fix": "internal_links", "date": str(EDIT_DAY - timedelta(days=1))}, {}, True),      # a day either side: time zones
    ({"fix": "internal_links", "date": str(EDIT_DAY - timedelta(days=2))}, {}, False),     # two days: someone else's edit
    ({"fix": "faq_schema", "date": str(EDIT_DAY), "kept_modified": True}, {}, False),      # kept the date: explains nothing
    ({"fix": "refresh", "date": str(EDIT_DAY)}, {}, False),                                # the owner approved those words
    ({"fix": "seo_meta", "date": str(EDIT_DAY), "by": "owner"}, {}, False),                # the owner's title
    ({"fix": "duplicate_draft", "date": str(EDIT_DAY)}, {}, False),                        # another copy
    ({"fix": "faq_schema", "date": str(EDIT_DAY), "result": "skipped"}, {}, False),        # nothing saved
])
def test_prune_counts_an_edit_unless_an_engine_save_explains_it(tmp_path, monkeypatch, fix, kw, picked):
    _home(tmp_path, monkeypatch, [_row("dead0", modified=str(EDIT_DAY))])
    _fixes(fix)
    p = _plan()
    assert (_picked(p) == {"dead0"}) is picked
    if picked:
        assert p["picks"][0]["evidence"]["modified_by"].startswith(f"this engine {fix['fix']}")
        assert p["engine_edits"]["explained"] == {"this engine": 1}
    else:
        assert p["skipped"]["edited within 90 days"] == 1
    assert any("no run coordination" in n for n in p["engine_edits"]["not_read"])   # siblings unread: they explain nothing


def test_a_sibling_save_explains_an_edit_only_when_its_record_is_read(tmp_path, monkeypatch):
    head = "date,site,url,post_id,change,asins,run,detail\n"
    _home(tmp_path, monkeypatch, [_row("dead0", modified=str(EDIT_DAY)), _row("other", modified=str(EDIT_DAY))])
    _siblings(monkeypatch, head + _edit_row(EDIT_DAY) + _edit_row(EDIT_DAY, url=f"https://elsewhere.com/other/", pid="9"))
    p = _plan()
    assert _picked(p) == {"dead0"} and p["skipped"]["edited within 90 days"] == 1     # another site's row explains nothing
    assert p["picks"][0]["evidence"]["modified_by"] == f"amazon-optimization box_added {EDIT_DAY}"
    # v20: the Index Engine publishes its claims here (covers edit), so its saves are read, not counted as the owner's
    assert not any(n.startswith("index-engine") for n in p["engine_edits"]["not_read"])
    _siblings(monkeypatch, None)                                                       # amazon-optimization does not answer
    p = _plan()
    assert _picked(p) == set() and any(n.startswith("amazon-optimization") for n in p["engine_edits"]["not_read"])


def _edited_writer(tmp_path, monkeypatch, modified_gmt, revisions, fixes=(), edits=None):
    wp = FakeWP({1: {"link": _u("dead0"), "robots": "", "modified": modified_gmt, "revisions": revisions}})
    _writer(tmp_path, monkeypatch, wp=wp, rows=[_row("dead0", modified=modified_gmt[:10])])
    if fixes:
        _fixes(*fixes)
    if edits is not None:
        _siblings(monkeypatch, "date,site,url,post_id,change,asins,run,detail\n" + "".join(edits))
    out = prune.run(_ctx(), Site(domain=DOM, auto_fix=[prune.KIND]), apply=True)
    return out, wp


SAVE = {"fix": "faq_schema", "date": str(EDIT_DAY), "at": f"{EDIT_DAY}T09:03:10Z"}
OLD_REV = "2025-06-01T00:00:00"     # a revision from before the window: the history inside it is complete


def test_an_engine_explained_edit_with_every_recent_revision_explained_is_pruned(tmp_path, monkeypatch):
    # the save's revision, and one from before the window; a kept-date save repeats the latest time: one revision
    out, wp = _edited_writer(tmp_path, monkeypatch, f"{EDIT_DAY}T09:01:00", [f"{EDIT_DAY}T09:01:00", f"{EDIT_DAY}T09:01:00",
                                                                              "2025-06-01T00:00:00"], fixes=[SAVE])
    assert out["applied"] == 1 and len(wp.writes) == 1
    assert prune.records(DOM)[0]["edits_by_engines"] == f"this engine faq_schema {EDIT_DAY}T09:03Z"


@pytest.mark.parametrize("modified,revisions,detail", [
    # the owner edited 40 days ago; the engine's later save moved the date over it
    (f"{EDIT_DAY}T09:01:00", [f"{EDIT_DAY}T09:01:00", str(DAY - timedelta(days=40)) + "T12:00:00", OLD_REV], "no engine save explains"),
    (f"{EDIT_DAY}T09:01:00", None, "could not be read"),                   # revisions unreadable: not ruled out
    (f"{EDIT_DAY}T09:01:00", [], "keeps no revisions"),                    # revisions switched off: not ruled out
    (f"{EDIT_DAY}T12:40:00", [f"{EDIT_DAY}T12:40:00", OLD_REV], "no engine save explains"),   # the owner's save hours after the engine's
    (f"{EDIT_DAY}T09:01:00", [f"{EDIT_DAY}T09:01:00"], "not kept"),        # only revisions inside the window kept: trimmed
])
def test_an_owner_edit_behind_or_beside_an_engine_save_is_never_pruned(tmp_path, monkeypatch, modified, revisions, detail):
    out, wp = _edited_writer(tmp_path, monkeypatch, modified, revisions, fixes=[SAVE])
    assert out["applied"] == 0 and wp.writes == [] and detail in out["results"][0]["detail"]


def test_record_times_in_another_zone_are_compared_in_utc(tmp_path, monkeypatch):
    # 01:05 in Athens (UTC+2) is 23:05 UTC the day before: the save that set modified_gmt 23:01
    save = dict(SAVE, date=str(EDIT_DAY), at=f"{EDIT_DAY}T01:05:00+02:00")
    prev = str(EDIT_DAY - timedelta(days=1))
    out, _ = _edited_writer(tmp_path, monkeypatch, f"{prev}T23:01:00", [f"{prev}T23:01:00", OLD_REV], fixes=[save])
    assert out["applied"] == 1
    assert prune._utc("2026-11-28T01:05:00+02:00") == prune._utc("2026-11-27T23:05:00Z") == prune._utc("2026-11-27T23:05:00")


def test_a_sibling_day_explains_one_revision_not_an_owner_edit_the_same_day(tmp_path, monkeypatch):
    rows = [_edit_row(EDIT_DAY, change="box_added"), _edit_row(EDIT_DAY, change="disclosure_added")]   # one save, two rows
    ok, _ = _edited_writer(tmp_path, monkeypatch, f"{EDIT_DAY}T08:00:00", [f"{EDIT_DAY}T08:00:00", OLD_REV], edits=rows)
    assert ok["applied"] == 1
    assert prune.records(DOM)[0]["edits_by_engines"] == f"amazon-optimization box_added+disclosure_added {EDIT_DAY}"


def test_a_sibling_save_beside_an_owner_revision_the_same_day_is_left(tmp_path, monkeypatch):
    rows = [_edit_row(EDIT_DAY), _edit_row(EDIT_DAY, change="disclosure_added")]
    out, wp = _edited_writer(tmp_path, monkeypatch, f"{EDIT_DAY}T15:00:00", [f"{EDIT_DAY}T15:00:00", f"{EDIT_DAY}T08:00:00", OLD_REV],
                             edits=rows)
    assert out["applied"] == 0 and wp.writes == [] and "no engine save explains" in out["results"][0]["detail"]
