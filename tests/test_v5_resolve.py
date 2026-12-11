"""v5: the engine resolves or classifies its remaining to-dos itself. Owner-verified Search Console checks turn a
suppressed site's ask into a watch item; a missing IndexNow key is never a problem; Google's own fetch stands in for a
host that challenges the runner (never as a live check); duplicate permalinks are drafted (reversible) by the fixer.
No network: every fetch, WordPress call and API is a stand-in."""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from aeo import control, priority, scchecks, searchdata, site as dash, store
from aeo.config import Config, Site, norm_url
from aeo.http import Fetched
from aeo.modules import Ctx, crawler, doctor, fixer, indexation, publish_index
from aeo.wp import WordPress

import test_engine_v4_eng as eng
import test_fixer_v4 as fx
import test_index_v4 as ix
import test_ops_indexation as ops

ROOT = Path(__file__).resolve().parents[1]


def _checks(domain: str, checked: str, manual="none", security="none", notes="") -> None:
    store.write_json(store.data("google", "search-console-checks.json"), {"sites": {domain: {
        "property": f"sc-domain:{domain}", "checked": checked, "source": f"Search Console UI, read {checked}",
        "manual_actions": {"state": manual, "shown": "No issues detected" if manual == "none" else "1 issue"},
        "security_issues": {"state": security, "shown": "No issues detected" if security == "none" else "1 issue"},
        "removals": {"state": "none", "shown": "No requests submitted in the last 6 months"},
        "crawl_stats": {"window_days": 90, "requests_shown": "9.37k", "by_response": {"404": "47%", "200": "45%"},
                        **({"notes": notes} if notes else {})}}}})


# ---------------- 1. owner-verified Search Console checks ----------------

def test_manual_clear_holds_for_90_days_and_needs_both_checks(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    assert scchecks.manual_clear("a.com", date(2026, 12, 4)) is None                     # no file: nothing on record
    _checks("a.com", "2026-12-04")
    assert scchecks.manual_clear("a.com", date(2026, 12, 4)) == "2026-12-04"
    assert scchecks.manual_clear("a.com", date(2026, 12, 4) + timedelta(days=90)) == "2026-12-04"
    assert scchecks.manual_clear("a.com", date(2026, 12, 4) + timedelta(days=91)) is None
    assert scchecks.manual_clear("a.com", date(2026, 12, 3)) is None                      # read after "today": not yet
    assert scchecks.manual_clear("b.com", date(2026, 12, 4)) is None
    _checks("a.com", "2026-12-04", security="issues")
    assert scchecks.manual_clear("a.com", date(2026, 12, 4)) is None


def test_the_committed_checks_are_the_owners_reading_of_2026_12_04():
    doc = json.loads((ROOT / "data" / "google" / "search-console-checks.json").read_text(encoding="utf-8"))
    g, a = doc["sites"]["gearuptofit.com"], doc["sites"]["affiliatemarketingforsuccess.com"]
    assert g["property"] == "https://gearuptofit.com/" and a["property"] == "sc-domain:affiliatemarketingforsuccess.com"
    for e in (g, a):
        assert e["checked"] == "2026-12-04" and e["source"] == "Search Console UI, read 2026-12-04"
        assert e["manual_actions"]["state"] == e["security_issues"]["state"] == e["removals"]["state"] == "none"
    assert g["page_indexing"] == {"indexed": 1, "discovered_currently_not_indexed": 429, "crawled_currently_not_indexed": 210,
                                  "excluded_by_noindex": 33, "not_found_404": 4, "redirect_error": 2, "page_with_redirect": 1}
    assert g["crawl_stats"]["requests_shown"] == "9.37k" and g["crawl_stats"]["by_response"] == {"404": "47%", "200": "45%"}
    assert "phastpress" in g["crawl_stats"]["notes"].lower() and "no action" in g["crawl_stats"]["notes"]
    assert a["crawl_stats"]["requests_shown"] == "2.84k" and a["crawl_stats"]["by_response"] == {"200": "77%", "404": "11%", "301": "9%"}


def test_a_suppressed_site_with_checks_on_file_is_a_watch_item_not_an_ask(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    ix._files()
    _checks(ix.DOM, "2026-11-28", notes="404s for a removed plugin's files (PhastPress): normal, no action.")
    f = ix._analyze()["findings"][0]
    assert f["key"] == "site_suppression" and f["executor"] == "info" and f["checked"] == "2026-11-28"
    # v13: the observation, then the hypothesis, never the cause as a fact
    assert re.match(r"\d+ of \d+ sitemap URLs indexed; Google crawled \d+ of them within 30 days; no manual action or "
                    r"security issue as of 2026-11-28\. Cause: most likely an algorithmic quality assessment, not proven ", f["action"])
    assert "judgement is limiting" not in f["action"] and "rules out only a manual action and security issues" in f["action"]
    assert "content-triage queue" in f["action"]
    for ask in ("Manual actions", "Crawl stats", "Removals", "reconsideration"):
        assert ask not in f["action"]
    assert f["evidence"].count("PhastPress") == 1 and "Search Console UI, read 2026-11-28" in f["evidence"]
    # out of the 90-day window: the checks are asked for again, as before
    _checks(ix.DOM, "2026-08-01")
    f = ix._analyze()["findings"][0]
    assert "Security & Manual actions" in f["action"] and "executor" not in f


def test_the_open_suppression_ask_takes_the_watch_text_and_the_info_executor(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(indexation, "publish", lambda ctx, module, site, lines: {"lines": lines})
    ix._files()
    s = Site(domain=ix.DOM, wordpress=False)
    indexation.run(ix._ctx(), s)
    [row] = [a for a in store.open_actions(ix.DOM) if a["key"] == "index-site_suppression"]
    assert "Security & Manual actions" in row["action"]
    sx = SimpleNamespace(site=s, day=ix.DAY, auto=set(), fixer_ready=False)
    assert priority.executor_of(row, sx) == "owner"
    _checks(ix.DOM, "2026-11-28")
    out = indexation.run(ix._ctx(), s)
    [again] = [a for a in store.open_actions(ix.DOM) if a["key"] == "index-site_suppression"]
    assert again["id"] == row["id"] and "no manual action or security issue as of 2026-11-28. Cause: most likely" in again["action"]
    assert priority.executor_of(again, sx) == "info" and priority.priority_of({"value": None, "unit": None}, "info") == "P4"
    lines = out["post"]["lines"]
    assert lines[0] == "*Do next*" and not any("no manual action or security issue as of" in l for l in lines if l[:1].isdigit())   # never a Do next
    assert any(l.startswith("Watch: ") and "no manual action or security issue as of 2026-11-28" in l for l in lines)
    assert any("SUPPRESSED: no manual action as of 2026-11-28; algorithmic cause likely, not proven" in l for l in lines)


def test_a_crawl_drop_with_checks_on_file_asks_for_no_check():
    sig = {"direction": "dropped", "from": 0.3, "to": 0.05, "since": "2026-11-01", "on": "2026-11-28", "suppressed": False}
    f = indexation.signal_finding(sig, "2026-11-28")
    assert f["executor"] == "info" and "Crawl stats" not in f["action"] and "Manual actions" not in f["action"]
    assert "no manual action or security issue as of 2026-11-28. Cause: most likely an algorithmic quality assessment, not proven" in f["action"]
    assert "is limiting crawling" not in f["action"]
    assert "Crawl stats" in indexation.signal_finding(sig)["action"]               # nothing on record: as before
    up = indexation.signal_finding({**sig, "direction": "resumed"}, "2026-11-28")
    assert "Crawl stats" not in up["action"] and up["executor"] == "info"


def test_doctor_index_loss_text_watches_a_checked_site_and_still_asks_for_an_unchecked_one(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    ev = {"date": "2026-11-27", "oldest": "2026-11-27", "states": {"URL is unknown to Google": 378}, "indexed": 1, "inspected": 530}
    sup = {"suppression": {"suppressed": True, "crawled_30d": 9, "total": 530, "crawl_recency": 0.017}}
    store.write_json(store.data("indexation", "lost.com.json"), sup)
    store.write_json(store.data("indexation", "open.com.json"), sup)
    _checks("lost.com", "2026-12-04")
    text = doctor.index_loss_text([("lost.com", {"pages": 1, "inspection": ev}), ("open.com", {"pages": 1, "inspection": ev})],
                                  date(2026, 12, 4))
    assert ("lost.com: no manual action or security issue as of 2026-12-04; cause: most likely an algorithmic quality "
            "assessment, not proven") in text and "content-triage queue" in text and "is limiting crawling" not in text
    assert "lost.com 1 of 530 inspected sitemap URLs indexed" in text and "Google crawled 9 of 530 within 30 days" in text
    assert "Do next: Owner (open.com: Google has almost stopped crawling (observed); a site-level cause is likely" in text
    assert "site-level suppression" not in text and "lost.com:" not in text.split("Do next")[1].split(". lost.com")[0]
    only = doctor.index_loss_text([("lost.com", {"pages": 1, "inspection": ev})], date(2026, 12, 4))
    assert "Manual actions" not in only and "Crawl stats" not in only and "Do next: Owner" not in only
    # the standup line
    store.write_json(store.data("connections.json"), {"sites": {"lost.com": {"gsc": {
        "status": "ok", "end": "2026-12-02", "coverage_low": True, "coverage_cause": "index_loss", "pages": 1, "sitemap_urls": 530, "inspection": ev}}}})
    line = doctor.freshness_line("lost.com", date(2026, 12, 4))
    assert "Google crawled 9 of 530 in 30 days; no manual action or security issue as of 2026-12-04; most likely an "            "algorithmic quality assessment, not proven" in line and "Manual actions" not in line


# ---------------- 2. IndexNow without a key is "not used", never a problem ----------------

def test_indexnow_without_a_key_is_not_used_and_calls_nothing(monkeypatch):
    monkeypatch.delenv("INDEXNOW_KEY", raising=False)
    monkeypatch.setattr(publish_index.requests, "post", lambda *a, **k: pytest.fail("no IndexNow call without a key"))
    monkeypatch.setattr(publish_index, "fetch", lambda *a, **k: pytest.fail("no key file fetch without a key"))
    assert publish_index.indexnow_submit(Site(domain="example.com"), ["https://example.com/a/"]) == "not used"


def test_indexnow_still_submits_when_a_key_is_set(monkeypatch):
    monkeypatch.setenv("INDEXNOW_KEY", "abcd1234efgh")
    sent = []
    monkeypatch.setattr(publish_index, "fetch", lambda url, tries=2: Fetched(url=url, status=200, final_url=url, text="abcd1234efgh"))
    monkeypatch.setattr(publish_index.requests, "post", lambda url, json=None, **k: sent.append(json) or SimpleNamespace(status_code=202))
    assert publish_index.indexnow_submit(Site(domain="example.com"), ["https://example.com/a/", "https://other.net/x/"]) == "202"
    assert sent[0]["urlList"] == ["https://example.com/a/"] and sent[0]["key"] == "abcd1234efgh"


def test_no_dashboard_item_setup_step_or_run_line_asks_for_indexnow(tmp_path, monkeypatch):
    assert "INDEXNOW_KEY" not in {name for name, *_ in dash.SECRET_INFO}
    su = dash._setup({"secrets_in_this_run": {"INDEXNOW_KEY": False, "BING_API_KEY": True}}, [])
    assert "INDEXNOW_KEY" not in su["missing"] and all(i["secret"] != "INDEXNOW_KEY" for i in su["items"])
    assert "INDEXNOW_KEY" not in (ROOT / "aeo" / "dashboard" / "app.js").read_text(encoding="utf-8")
    secrets = (ROOT / "infra" / "setup_secrets.py").read_text(encoding="utf-8")
    assert 'SEARCH = ("GSC_SERVICE_ACCOUNT_JSON", "BING_API_KEY")' in secrets
    # a publish-index run with submit_to_index on and no key: the run record says "not used", no page line names IndexNow
    monkeypatch.delenv("INDEXNOW_KEY", raising=False)
    url = "https://example.com/new/"
    _publish(monkeypatch, tmp_path, url)
    ctx = Ctx(cfg=SimpleNamespace(owner="owner", repository="", submit_for=lambda s: True), day=ops.DAY, drafter=None,
              log=lambda *a: None, deliver=False)
    res = publish_index.run(ctx, ops.SITE)
    assert res["submit"] == "not used"
    text = "\n".join(res["post"]["lines"]) + store.get_section("example.com", "Changelog")
    assert "INDEXNOW" not in text and "IndexNow" not in text


def _publish(monkeypatch, tmp_path, url, *_):
    """publish-index with one page whose lastmod moved since the last run."""
    ops._publish_env(monkeypatch, tmp_path, {url: ops.SitemapEntry(url, ops.MOVED)})
    store.write_json(store.data("publish", "example.com.json"), {"last_run": "2026-12-01T13:00:00+00:00",
                                                                 "known": {norm_url(url): ops.OLD, "example.com/x": ops.OLD}})


# ---------------- 3. Google's own fetch for a host that challenges the runner ----------------

CHALLENGE = "<html><head><title>Just a moment...</title></head><body>challenge-platform</body></html>"


def _walled(monkeypatch, tmp_path, pages: dict, rows: list[dict]):
    """Every fetch from the runner gets a Cloudflare challenge; `rows` are the site's URL Inspection rows."""
    def fetch_as(url, ua, timeout=20, headers=None, follow=True, **kw):
        return Fetched(url=url, status=403, final_url=url, text=CHALLENGE, headers={"content-type": "text/html"}, bytes=len(CHALLENGE))

    sd = searchdata.SearchData("example.com")
    sd.index = {norm_url(r["url"]): r for r in rows}
    eng._wire(monkeypatch, tmp_path, pages, sd=sd)
    monkeypatch.setattr(crawler, "fetch_as", fetch_as)
    monkeypatch.setattr(crawler, "fetch", lambda url, head=False, **kw: fetch_as(url, "browser"))


def _row(u, fetch="SUCCESSFUL", state="INDEXING_ALLOWED", crawl="2026-11-20", verdict="PASS"):
    return {"url": u, "inspected": "2026-12-03", "verdict": verdict, "coverage": "Submitted and indexed", "indexing_state": state,
            "robots_txt": "ALLOWED", "page_fetch": fetch, "last_crawl": crawl}


def test_a_walled_host_is_classified_from_googles_fetch_never_as_a_live_check(tmp_path, monkeypatch):
    pages = eng._pages(10)                                  # the homepage and p0..p9
    urls = sorted(pages)
    rows = [_row(u, crawl="2026-11-%02d" % (10 + i)) for i, u in enumerate(urls[:-1])]   # the last page has no row
    _walled(monkeypatch, tmp_path, pages, rows)
    site = Site(domain="example.com", name="Ex", brand_names=["Ex"], max_pages=100)
    store.add_action("example.com", "Add a WAF rule ...", "crawler monitor", "Owner", key="crawler vantage example.com")
    logs: list = []
    res = crawler.run(eng._ctx(eng.DAY, logs), site)
    assert res["checked"] == 0 and res["google_verified"] == 10 and res["unverifiable"] == 1 and res["regressions"] == 0
    base = store.read_json(store.data("crawl", "example.com.json"))
    assert base["vantage"] == {"day": str(eng.DAY), "unverifiable_live": 11, "google_verified": 10, "unverifiable": 1,
                               "covered": True, "host_walled": True, "oldest_crawl": "2026-11-10"}
    assert base["google_fetch"][norm_url(urls[0])] == {"last_crawl": "2026-11-10", "verdict": "PASS", "coverage": "Submitted and indexed"}
    assert norm_url(urls[-1]) not in base["google_fetch"]
    assert store.read_json(store.data("crawl", "example.com-rows.json")) == {}      # nothing stored as if fetched live
    assert not [a for a in store.open_actions("example.com") if a["key"] == "crawler vantage example.com"]
    done = [a for a in store.actions() if a["key"] == "crawler vantage example.com"][0]
    assert "verified by Google's own fetch (URL Inspection), not live" in done["evidence"]
    assert any("verified by Google's fetch" in l and "not a live check" in l for l in logs)
    # the next run compares nothing for those pages: no regression is raised or closed from Google's fetch
    res2 = crawler.run(eng._ctx(eng.DAY + timedelta(days=1)), site)
    assert res2["regressions"] == 0 and res2["fixes"] == 0 and res2["checked"] == 0
    runlog = "\n".join(json.dumps(r) for r in store.read_jsonl(store.data("runlog.jsonl")))
    assert "verified by Google's fetch on 2026-11-10 to 2026-11-19 (URL Inspection, not a live check)" in runlog


def test_googles_fetch_counts_only_successful_allowed_rows(tmp_path, monkeypatch):
    pages = eng._pages(9)
    urls = sorted(pages)
    rows = [_row(urls[0]), _row(urls[1], fetch="SOFT_404"), _row(urls[2], state="INDEXING_STATE_UNSPECIFIED"),
            _row(urls[3], crawl="")]
    _walled(monkeypatch, tmp_path, pages, rows)
    res = crawler.run(eng._ctx(eng.DAY), Site(domain="example.com", name="Ex", brand_names=["Ex"], max_pages=100))
    assert res["google_verified"] == 1 and res["unverifiable"] == 9
    base = store.read_json(store.data("crawl", "example.com.json"))
    assert base["vantage"]["covered"] is False
    [row] = [a for a in store.open_actions("example.com") if a["key"] == "crawler vantage example.com"]
    assert "9 page(s)" in row["action"] and "1 verified by Google's fetch instead" in row["evidence"]


def test_unlock_bypass_is_satisfied_when_googles_fetch_covers_the_walled_sites(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    conn = {"secrets_in_this_run": {"ANTHROPIC_API_KEY": True, "AEO_BYPASS_TOKEN": False, "SLACK_OWNER_WEBHOOK_URL": True}}
    sites = [{"domain": "a.com", "wordpress": False}, {"domain": "b.com", "wordpress": False}]
    keys = lambda: [u["key"] for u in dash._unlock(conn, sites)]
    assert keys() == ["bypass"]                                                    # nothing on record: the token decides
    store.write_json(store.data("crawl", "a.com.json"), {"vantage": {"unverifiable_live": 0, "covered": False}})
    assert keys() == []                                                            # the runner sees the sites: nothing to unlock
    store.write_json(store.data("crawl", "a.com.json"), {"vantage": {"unverifiable_live": 161, "google_verified": 159, "covered": True}})
    store.write_json(store.data("crawl", "b.com.json"), {"vantage": {"unverifiable_live": 0, "covered": False}})
    assert keys() == []                                                            # a.com covered, b.com not walled
    store.write_json(store.data("crawl", "b.com.json"), {"vantage": {"unverifiable_live": 20, "google_verified": 2, "covered": False}})
    [u] = dash._unlock(conn, sites)
    assert u["key"] == "bypass" and u["state"] == "missing" and "b.com" in u["detail"]


def test_publish_index_asks_for_no_bypass_where_googles_fetch_covers_the_site(tmp_path, monkeypatch):
    url = "https://example.com/new/"
    _publish(monkeypatch, tmp_path, url)
    monkeypatch.setattr(publish_index, "check_url", lambda site, u, in_sitemap=True, in_llms=None: {
        "url": u, "googlebot": "fail", "gptbot": "fail", "schema": [], "sitemap": True, "fixes": [], "unverifiable": "bot challenge"})
    store.write_json(store.data("crawl", "example.com.json"), {"vantage": {"day": str(ops.DAY), "unverifiable_live": 161, "covered": True}})
    res = publish_index.run(ops._ctx(ops.DAY), ops.SITE)
    assert res["unverifiable"] == 1 and not [a for a in store.open_actions("example.com") if a["key"].startswith("crawler vantage")]
    assert not any("let the autopilot runner past bot protection" in l for l in res["post"]["lines"])
    store.write_json(store.data("crawl", "example.com.json"), {"vantage": {"unverifiable_live": 161, "covered": False}})
    _publish(monkeypatch, tmp_path, url, ops.SitemapEntry)
    monkeypatch.setattr(publish_index, "check_url", lambda site, u, in_sitemap=True, in_llms=None: {
        "url": u, "googlebot": "fail", "gptbot": "fail", "schema": [], "sitemap": True, "fixes": [], "unverifiable": "bot challenge"})
    publish_index.run(ops._ctx(ops.DAY), ops.SITE)
    assert [a for a in store.open_actions("example.com") if a["key"] == "crawler vantage example.com"]


# ---------------- 4. duplicate_draft ----------------

DUP = "https://example.com/same/"


class DraftWP(fx.FakeWP):
    """FakeWP with post status: post_state / set_status, every status call recorded."""

    def __init__(self, posts, **kw):
        super().__init__(posts, **kw)
        self.status = {p["id"]: "publish" for p in posts}
        self.slug = {p["id"]: p["link"].rstrip("/").rsplit("/", 1)[-1] for p in posts}
        self.calls = []

    def post_state(self, kind, post_id):
        p = next((p for p in self.posts if p["id"] == post_id and p["kind"] == kind), None)
        return None if p is None else {"kind": kind, "id": post_id, "status": self.status[post_id], "slug": self.slug[post_id],
                                       "link": p["link"], "modified": p["modified"]}

    def set_status(self, kind, post_id, status, slug=None, url=None):
        assert status in ("draft", "publish")                     # never trash, never delete
        self.calls.append((post_id, status, slug))
        self.status[post_id] = status
        return status


def _served(pid: int, status: int = 200) -> Fetched:
    body = f'<html><head><title>Same</title></head><body class="post-template-default single postid-{pid}"><p>x</p></body></html>'
    return Fetched(url=DUP, status=status, final_url=DUP, text=body if status == 200 else "<html>gone</html>")


def _dup_env(tmp_path, monkeypatch, live, features=("keep_modified", "seo_meta"), dupes=None):
    wp = DraftWP([fx._post(7, "same", "<p>kept</p>"), fx._post(5, "same", "<p>old copy</p>")], features=features)
    seen = fx._setup(tmp_path, monkeypatch, wp, live)
    store.write_json(store.data("fixes", "example.com-duplicates.json"), {"checked": str(fx.DAY), "duplicates": dupes or [
        {"url": DUP, "post_ids": [7, 5], "kinds": {"7": "posts", "5": "posts"}, "served_id": 7}]})
    return wp, seen


def test_the_unserved_copy_becomes_a_draft_with_a_backup_a_live_check_and_the_ask_closed(tmp_path, monkeypatch):
    wp, seen = _dup_env(tmp_path, monkeypatch, lambda u: _served(7))
    ctx = fx._ctx(auto_fix=("duplicate_draft",))
    fixer.duplicates_ask(ctx, fx.SITE, store.read_json(store.data("fixes", "example.com-duplicates.json"))["duplicates"], "")
    [ask] = [a for a in store.open_actions("example.com") if a["key"] == "duplicate-permalinks-example.com"]
    assert "the engine sets the unserved copy (post 5)" in ask["action"]
    assert priority.fix_kind(ask) == "duplicate_draft"
    out = fixer.run(ctx, fx.SITE, apply=True)
    assert wp.calls == [(5, "draft", None)] and wp.status == {7: "publish", 5: "draft"} and wp.saved == []
    assert len(seen) == 2 and all("aeo_nc=" in u for u in seen)                 # before and after, both past page caches
    [rec] = out["log"]
    assert rec["result"] == "live" and rec["post_id"] == 5 and rec["served_id"] == 7 and "still answers 200 serving post 7" in rec["detail"]
    backup = json.loads((tmp_path / "backups" / "example.com" / f"5-{fx.DAY}-duplicate_draft.json").read_text(encoding="utf-8"))
    assert backup == {"post_id": 5, "kind": "posts", "id": 5, "status": "publish", "slug": "same", "link": DUP,
                      "modified": "2026-07-01T10:00:00"}
    assert rec["backup"] == f"backups/example.com/5-{fx.DAY}-duplicate_draft.json"
    hist = store.read_json(store.data("fixes", "example.com.json"))
    assert hist[-1]["fix"] == "duplicate_draft" and hist[-1]["result"] == "live"
    assert store.read_json(store.data("fixes", "example.com-duplicates.json"))["duplicates"] == []
    done = next(a for a in store.actions() if a["id"] == ask["id"])
    assert done["status"] == "done" and "drafts now" in done["evidence"]
    assert fixer.run(ctx, fx.SITE, apply=True)["log"] == []                     # done: never asked again


def test_nothing_changes_unless_the_live_page_serves_the_kept_post(tmp_path, monkeypatch):
    for i, (live, result) in enumerate(((lambda u: _served(5), "skipped"),                # serves the other copy now
                                        (lambda u: Fetched(url=u, status=403, final_url=u, text=CHALLENGE), "deferred"),
                                        (lambda u: _served(7, 503), "deferred"))):
        home = tmp_path / str(i)
        wp, _ = _dup_env(home, monkeypatch, live)
        out = fixer.run(fx._ctx(auto_fix=("duplicate_draft",)), fx.SITE, apply=True)
        assert [r["result"] for r in out["log"]] == [result] and wp.calls == []
        assert not (home / "backups").exists()


def test_a_dry_run_plans_and_writes_nothing(tmp_path, monkeypatch):
    wp, _ = _dup_env(tmp_path, monkeypatch, lambda u: _served(7))
    out = fixer.run(fx._ctx(auto_fix=("duplicate_draft",)), fx.SITE, apply=False)
    assert [r["result"] for r in out["log"]] == ["planned"] and wp.calls == [] and not (tmp_path / "backups").exists()


def test_a_failed_live_check_restores_the_copy_at_once(tmp_path, monkeypatch):
    state = {"n": 0}

    def live(u):
        state["n"] += 1
        return _served(7) if state["n"] == 1 else _served(7, 404)
    wp, _ = _dup_env(tmp_path, monkeypatch, live)
    out = fixer.run(fx._ctx(auto_fix=("duplicate_draft",)), fx.SITE, apply=True)
    [rec] = out["log"]
    assert rec["result"] == "reverted" and wp.calls == [(5, "draft", None), (5, "publish", "same")] and wp.status[5] == "publish"
    assert store.read_json(store.data("fixes", "example.com-duplicates.json"))["duplicates"]       # still a duplicate
    assert fixer.run(fx._ctx(auto_fix=("duplicate_draft",)), fx.SITE, apply=True)["log"] == []   # waits, no flapping


def test_a_draft_never_stands_unconfirmed_and_a_failed_restore_goes_to_the_owner(tmp_path, monkeypatch):
    state = {"n": 0}

    def live(u):                      # 200 before; then a challenge on both looks after the change
        state["n"] += 1
        return _served(7) if state["n"] == 1 else Fetched(url=u, status=403, final_url=u, text=CHALLENGE)
    wp, seen = _dup_env(tmp_path / "a", monkeypatch, live)
    [rec] = fixer.run(fx._ctx(auto_fix=("duplicate_draft",)), fx.SITE, apply=True)["log"]
    assert len(seen) == 3 and rec["result"] == "reverted" and wp.status[5] == "publish"
    assert wp.calls == [(5, "draft", None), (5, "publish", "same")]

    class Stuck(DraftWP):
        def set_status(self, kind, post_id, status, slug=None, url=None):
            if status == "publish":
                raise RuntimeError("500")
            return super().set_status(kind, post_id, status, slug)
    state["n"] = 0
    wp = Stuck([fx._post(7, "same", "<p>kept</p>"), fx._post(5, "same", "<p>old copy</p>")])

    def flip(u):                      # 200 before; 404 after the change
        state["n"] += 1
        return _served(7) if state["n"] == 1 else _served(7, 404)
    fx._setup(tmp_path / "b", monkeypatch, wp, flip)
    store.write_json(store.data("fixes", "example.com-duplicates.json"), {"checked": str(fx.DAY), "duplicates": [
        {"url": DUP, "post_ids": [7, 5], "served_id": 7}]})
    [rec] = fixer.run(fx._ctx(auto_fix=("duplicate_draft",)), fx.SITE, apply=True)["log"]
    assert rec["result"] == "error" and "restoring post 5 to publish failed" in rec["detail"]
    [ask] = [a for a in store.open_actions("example.com") if a["key"] == "duplicate-restore-example.com-5"]
    assert ask["action"].startswith("Set post 5 back to publish (slug same)")


def test_one_draft_per_site_per_run_within_the_daily_cap_even_with_the_helper(tmp_path, monkeypatch):
    other = "https://example.com/other/"
    dupes = [{"url": DUP, "post_ids": [7, 5], "served_id": 7}, {"url": other, "post_ids": [8, 6], "served_id": 8},
             {"url": "https://example.com/", "post_ids": [1, 2], "served_id": 1},                # the homepage: never
             {"url": "https://example.com/u/", "post_ids": [3, 4], "served_id": None}]           # unknown: never
    wp, _ = _dup_env(tmp_path, monkeypatch, lambda u: _served(7), dupes=dupes)
    jobs = fixer.plan(fx._ctx(auto_fix=("duplicate_draft",)), fx.SITE, ["duplicate_draft"])
    assert [(j["url"], j["draft_id"]) for j in jobs] == [(DUP, 5)]
    # the cap counts a status change even where the helper keeps dates
    store.write_json(store.data("fixes", "example.com.json"), [
        {"date": str(fx.DAY), "url": "https://example.com/x/", "fix": "duplicate_draft", "result": "live", "post_id": 9}])
    out = fixer.run(fx._ctx(cap=1, auto_fix=("duplicate_draft",)), fx.SITE, apply=True)
    assert [r["result"] for r in out["log"]] == ["deferred"] and wp.calls == []


def test_the_switch_exists_and_the_plan_passes_the_skill_validator():
    assert "duplicate_draft" in control.FIXES and control.validate("fix", "example.com:duplicate_draft", "enable") is None
    api = (ROOT / "functions" / "api" / "[[path]].js").read_text(encoding="utf-8")
    assert '"duplicate_draft"' in api and "duplicate_draft:" in (ROOT / "aeo" / "dashboard" / "app.js").read_text(encoding="utf-8")
    ctx = SimpleNamespace(day=fx.DAY)
    plan = fixer.action_plan(ctx, fx.SITE, [{"url": DUP, "fix": "duplicate_draft"}])
    assert plan[0]["action_type"] == "publish" and "duplicate_draft.json" in plan[0]["backup"] and "status" in plan[0]["rollback"]
    assert fixer.validate_plan(plan)["status"] != "blocked"


def test_sites_with_auto_fix_lists_have_duplicate_draft_on(tmp_path):
    from aeo.config import load
    cfg = load(ROOT / "sites.yaml")
    listed = [s for s in cfg.sites if s.wordpress and s.auto_fix is not None]
    assert listed and all("duplicate_draft" in s.auto_fix for s in listed)


def test_wordpress_status_calls_refuse_trash():
    wp = WordPress.__new__(WordPress)
    with pytest.raises(ValueError):
        wp.set_status("posts", 5, "trash")


def _body(pid: int) -> str:
    return f'<html><body class="single postid-{pid}"><p>x</p></body></html>'


def test_a_copy_with_its_own_exact_address_is_never_drafted_nor_recorded(tmp_path, monkeypatch):
    fr = "https://example.com/same/?lang=fr"         # norm_url merges it with /same/; exact_key keeps it apart
    en, tr = fx._post(7, "same", "<p>en</p>"), {**fx._post(5, "same", "<p>fr</p>"), "link": fr}
    wp = DraftWP([en, tr])
    seen = fx._setup(tmp_path, monkeypatch, wp, lambda u: Fetched(url=u, status=200, final_url=u, text=_body(5 if "lang=fr" in u else 7)))
    store.write_json(store.data("fixes", "example.com-duplicates.json"), {"checked": str(fx.DAY), "duplicates": [
        {"url": DUP, "post_ids": [7, 5], "kinds": {"7": "posts", "5": "posts"}, "served_id": 7}]})
    [rec] = fixer.run(fx._ctx(auto_fix=("duplicate_draft",)), fx.SITE, apply=True)["log"]
    assert rec["result"] == "skipped" and "its own address" in rec["detail"]
    assert wp.status[5] == "publish" and wp.calls == []
    dupes: list = []
    fixer.site_posts(wp, duplicates=dupes)           # the listing never records a translation as a duplicate
    assert dupes == []


def test_an_unreadable_status_change_is_live_checked_and_asked_again(tmp_path, monkeypatch):
    class Flaky(DraftWP):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.reads = 0

        def set_status(self, kind, pid, status, slug=None, url=None):
            super().set_status(kind, pid, status, slug)
            if status == "draft":
                raise ConnectionError("reset after commit")
            return status

        def post_state(self, kind, pid):
            self.reads += 1
            if self.reads == 2:
                raise ConnectionError("down")
            return super().post_state(kind, pid)
    wp = Flaky([fx._post(7, "same", "<p>k</p>"), fx._post(5, "same", "<p>c</p>")])
    seen = fx._setup(tmp_path, monkeypatch, wp, lambda u: _served(7))
    store.write_json(store.data("fixes", "example.com-duplicates.json"), {"checked": str(fx.DAY), "duplicates": [
        {"url": DUP, "post_ids": [7, 5], "kinds": {"7": "posts", "5": "posts"}, "served_id": 7}]})
    ctx = fx._ctx(auto_fix=("duplicate_draft",))
    [rec] = fixer.run(ctx, fx.SITE, apply=True)["log"]
    assert rec["result"] == "unconfirmed" and len(seen) == 2 and "next run reads" in rec["detail"]   # live re-check ran
    fixes = store.read_json(store.data("fixes", "example.com.json"))
    assert [j["draft_id"] for j in fixer.duplicate_jobs(ctx, fx.SITE, fixes)] == [5]                 # asked again
    ctx2 = fx._ctx(auto_fix=("duplicate_draft",))
    ctx2.day = fx.DAY + timedelta(days=1)
    [rec2] = fixer.run(ctx2, fx.SITE, apply=True)["log"]
    assert rec2.get("resolved") and "already draft" in rec2["detail"]
    assert store.read_json(store.data("fixes", "example.com-duplicates.json"))["duplicates"] == []

    # unreadable and the address fails afterwards: restored at once, as for any draft
    state = {"n": 0}

    def flip(u):
        state["n"] += 1
        return _served(7) if state["n"] == 1 else _served(7, 404)
    wp = Flaky([fx._post(7, "same", "<p>k</p>"), fx._post(5, "same", "<p>c</p>")])
    fx._setup(tmp_path / "b", monkeypatch, wp, flip)
    store.write_json(store.data("fixes", "example.com-duplicates.json"), {"checked": str(fx.DAY), "duplicates": [
        {"url": DUP, "post_ids": [7, 5], "served_id": 7}]})
    [rec] = fixer.run(fx._ctx(auto_fix=("duplicate_draft",)), fx.SITE, apply=True)["log"]
    assert rec["result"] == "reverted" and wp.status[5] == "publish"


def test_ai_only_challenges_are_not_covered_by_googles_fetch(tmp_path, monkeypatch):
    pages = eng._pages(10)
    sd = searchdata.SearchData("example.com")
    sd.index = {norm_url(u): _row(u) for u in pages}
    eng._wire(monkeypatch, tmp_path, pages, sd=sd)
    real = crawler.fetch_as

    def fetch_as(url, ua, timeout=20, headers=None, follow=True, **kw):
        if ua in crawler.AI_CRAWLERS:       # Googlebot and a browser get through: the challenge is about AI crawlers
            return Fetched(url=url, status=403, final_url=url, text=CHALLENGE, headers={"content-type": "text/html"}, bytes=10)
        return real(url, ua, timeout=timeout, headers=headers, follow=follow, **kw)
    monkeypatch.setattr(crawler, "fetch_as", fetch_as)
    site = Site(domain="example.com", name="Ex", brand_names=["Ex"], max_pages=100)
    store.add_action("example.com", "Add a WAF rule", "crawler monitor", "Owner", key="crawler vantage example.com")
    res = crawler.run(eng._ctx(eng.DAY, []), site)
    base = store.read_json(store.data("crawl", "example.com.json"))
    assert res["google_verified"] == 0 and base["vantage"]["covered"] is False and base["google_fetch"] == {}
    assert [a for a in store.open_actions("example.com") if a["key"] == "crawler vantage example.com"]


# ---------------- v5 review nits ----------------

def test_googles_fetch_older_than_120_days_is_not_used_and_the_oldest_date_is_reported(tmp_path, monkeypatch):
    day = eng.DAY
    pages = eng._pages(3)
    urls = sorted(pages)
    rows = [_row(urls[0], crawl=str(day - timedelta(days=120))), _row(urls[1], crawl=str(day - timedelta(days=121))),
            _row(urls[2], crawl=str(day + timedelta(days=1))), _row(urls[3], crawl=str(day - timedelta(days=3)))]
    sd = SimpleNamespace(index={norm_url(r["url"]): r for r in rows})
    got = crawler.google_fetch(sd, urls, day)
    assert sorted(got) == sorted([urls[0], urls[3]])                       # 121 days old and a future date: left out
    assert len(crawler.google_fetch(sd, urls)) == 4                        # no day given: no age to judge
    _walled(monkeypatch, tmp_path, pages, rows)
    logs: list = []
    res = crawler.run(eng._ctx(day, logs), Site(domain="example.com", name="Ex", brand_names=["Ex"], max_pages=100))
    assert res["google_verified"] == 2 and res["unverifiable"] == 2 and res["oldest_crawl"] == str(day - timedelta(days=120))
    v = store.read_json(store.data("crawl", "example.com.json"))["vantage"]
    assert v["oldest_crawl"] == str(day - timedelta(days=120)) and v["covered"] is False
    assert any(f"oldest used {day - timedelta(days=120)}" in l and "none older than 120 days" in l for l in logs)


def test_publish_index_trusts_only_a_vantage_record_from_today_or_yesterday(tmp_path, monkeypatch):
    url = "https://example.com/new/"
    for i, (vday, asked) in enumerate(((ops.DAY, False), (ops.DAY - timedelta(days=1), False),
                                       (ops.DAY - timedelta(days=2), True), (None, True))):
        _publish(monkeypatch, tmp_path / str(i), url)
        monkeypatch.setattr(publish_index, "check_url", lambda site, u, in_sitemap=True, in_llms=None: {
            "url": u, "googlebot": "fail", "gptbot": "fail", "schema": [], "sitemap": True, "fixes": [], "unverifiable": "bot challenge"})
        store.write_json(store.data("crawl", "example.com.json"), {"vantage": {
            **({"day": str(vday)} if vday else {}), "unverifiable_live": 161, "covered": True}})
        res = publish_index.run(ops._ctx(ops.DAY), ops.SITE)
        open_ = [a for a in store.open_actions("example.com") if a["key"] == "crawler vantage example.com"]
        assert bool(open_) is asked, vday
        assert any("let the autopilot runner past bot protection" in l for l in res["post"]["lines"]) is asked


def test_unlock_bypass_needs_every_crawled_site_live_or_covered(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    conn = {"secrets_in_this_run": {"ANTHROPIC_API_KEY": True, "AEO_BYPASS_TOKEN": False, "SLACK_OWNER_WEBHOOK_URL": True}}
    sites = [{"domain": "a.com", "wordpress": False}, {"domain": "b.com", "wordpress": False}, {"domain": "c.com", "wordpress": False}]
    store.write_json(store.data("crawl", "a.com.json"), {"vantage": {"unverifiable_live": 161, "covered": True}})
    store.write_json(store.data("crawl", "b.com.json"), {"robots_status": 200})       # crawled before vantage was recorded
    [u] = dash._unlock(conn, sites)
    assert u["key"] == "bypass" and "b.com" in u["detail"] and "a.com" not in u["detail"]
    store.write_json(store.data("crawl", "b.com.json"), {"vantage": {"unverifiable_live": 0, "covered": False}})
    assert [x["key"] for x in dash._unlock(conn, sites)] == []                         # c.com never crawled: no record


def test_a_restore_that_reads_back_another_slug_goes_to_the_owner(tmp_path, monkeypatch):
    class Renamed(DraftWP):
        def set_status(self, kind, post_id, status, slug=None, url=None):
            got = super().set_status(kind, post_id, status, slug)
            if status == "publish":
                self.slug[post_id] = "same-2"          # WordPress gave the restored copy another slug
            return got
    state = {"n": 0}

    def live(u):
        state["n"] += 1
        return _served(7) if state["n"] == 1 else _served(7, 404)
    wp = Renamed([fx._post(7, "same", "<p>kept</p>"), fx._post(5, "same", "<p>old copy</p>")])
    fx._setup(tmp_path, monkeypatch, wp, live)
    store.write_json(store.data("fixes", "example.com-duplicates.json"), {"checked": str(fx.DAY), "duplicates": [
        {"url": DUP, "post_ids": [7, 5], "served_id": 7}]})
    [rec] = fixer.run(fx._ctx(auto_fix=("duplicate_draft",)), fx.SITE, apply=True)["log"]
    assert rec["result"] == "error" and "slug 'same-2' (backup 'same')" in rec["detail"]
    [ask] = [a for a in store.open_actions("example.com") if a["key"] == "duplicate-restore-example.com-5"]
    assert ask["action"].startswith("Set post 5 back to publish (slug same)")


def test_a_matching_read_back_is_a_clean_revert(tmp_path, monkeypatch):
    state = {"n": 0}

    def live(u):
        state["n"] += 1
        return _served(7) if state["n"] == 1 else _served(7, 404)
    wp, _ = _dup_env(tmp_path, monkeypatch, live)
    [rec] = fixer.run(fx._ctx(auto_fix=("duplicate_draft",)), fx.SITE, apply=True)["log"]
    assert rec["result"] == "reverted" and "read back matching the backup" in rec["detail"]
    assert not [a for a in store.open_actions("example.com") if a["key"].startswith("duplicate-restore")]


def test_a_failing_ask_update_after_a_live_draft_keeps_the_record_and_its_count(tmp_path, monkeypatch):
    wp, _ = _dup_env(tmp_path, monkeypatch, lambda u: _served(7))
    monkeypatch.setattr(fixer, "duplicate_drafted", lambda *a: (_ for _ in ()).throw(OSError("disk")))
    [rec] = fixer.run(fx._ctx(auto_fix=("duplicate_draft",)), fx.SITE, apply=True)["log"]
    assert rec["result"] == "live" and rec["draft_id"] == 5 and rec["after"] == {"status": "draft"} and rec["post_id"] == 5
    assert "updating the duplicates file and the owner ask failed (OSError)" in rec["detail"]
    hist = store.read_json(store.data("fixes", "example.com.json"))
    assert hist[-1]["result"] == "live" and hist[-1]["draft_id"] == 5
    # it counts against today's cap: with a cap of 1 another duplicate waits
    store.write_json(store.data("fixes", "example.com-duplicates.json"), {"checked": str(fx.DAY), "duplicates": [
        {"url": "https://example.com/other/", "post_ids": [8, 6], "served_id": 8}]})
    out = fixer.run(fx._ctx(cap=1, auto_fix=("duplicate_draft",)), fx.SITE, apply=True)
    assert [r["result"] for r in out["log"]] == ["deferred"]


def test_the_duplicate_draft_plan_is_medium_risk():
    job = {"url": DUP, "fix": "duplicate_draft", "row": {}, "served_id": 7, "draft_id": 5}
    [a] = fixer.action_plan(fx._ctx(auto_fix=("duplicate_draft",)), fx.SITE, [job])
    assert a["risk"] == "medium"
    [b] = fixer.action_plan(fx._ctx(), fx.SITE, [{"url": DUP, "fix": "meta_trim", "row": {}}])
    assert b["risk"] == "low"


def test_no_key_is_not_used_even_when_a_sibling_engine_sent_the_urls(tmp_path, monkeypatch):
    monkeypatch.delenv("INDEXNOW_KEY", raising=False)
    url = "https://example.com/new/"
    _publish(monkeypatch, tmp_path, url)
    # v19 (C28.H): URL Inspection calls are recorded in the ledger too; IndexNow sends nothing here
    sibling = SimpleNamespace(should_submit=lambda *a, **k: SimpleNamespace(go=False),
                              inspect_room=lambda *a, **k: SimpleNamespace(left=2000, used={}), lease=lambda *a, **k: 0,
                              record=lambda d, kind, *a, **k: pytest.fail("nothing to record") if kind == "indexnow" else 0)
    monkeypatch.setattr(publish_index.coord, "active", lambda: sibling)
    ctx = Ctx(cfg=SimpleNamespace(owner="owner", repository="", submit_for=lambda s: True), day=ops.DAY, drafter=None,
              log=lambda *a: None, deliver=False)
    res = publish_index.run(ctx, ops.SITE)
    assert res["submit"] == "not used"
    assert "IndexNow" not in "\n".join(res["post"]["lines"]) + store.get_section("example.com", "Changelog")


def test_the_outside_check_of_ai_crawlers_is_committed_dated_evidence():
    doc = json.loads((ROOT / "data" / "crawl" / "outside-checks.json").read_text(encoding="utf-8"))
    e = doc["sites"]["plantastichaven.com"]
    assert e["checked"] == "2026-12-04" and "residential IP" in e["vantage"] and "not a GitHub runner" in e["vantage"]
    assert sorted(e["agents"]) == ["ClaudeBot/1.0", "GPTBot/1.2", "PerplexityBot/1.0"]
    for r in e["agents"].values():
        assert r["real_page"] is True and r["challenge"] is False and r["title"].startswith("Snake Plant Watering Guide")
        assert r["size"] == "197 KB"
    assert "without disallowing content" in e["robots_txt"]


def test_a_runner_walled_site_cites_the_outside_check_for_ai_crawlers_as_info(tmp_path, monkeypatch):
    pages = eng._pages(3)
    _walled(monkeypatch, tmp_path, pages, [_row(u) for u in pages])
    site = Site(domain="example.com", name="Ex", brand_names=["Ex"], max_pages=100)
    store.write_json(store.data("crawl", "outside-checks.json"), {"sites": {"example.com": {
        "checked": "2026-12-04", "vantage": "residential IP, not a GitHub runner",
        "agents": {"GPTBot/1.2": {"real_page": True, "challenge": False}, "ClaudeBot/1.0": {"real_page": True, "challenge": False}}}}})
    crawler.run(eng._ctx(eng.DAY), site)               # baseline
    monday = eng.DAY + timedelta(days=(7 - eng.DAY.weekday()) % 7 or 7)
    res = crawler.run(eng._ctx(monday), site)
    line = ("AI crawlers: not verifiable from GitHub's runners; reachable from an outside address on 2026-12-04 "
            "(GPTBot/1.2, ClaudeBot/1.0)")
    assert res["ai_note"] == line and line in res["post"]["lines"]
    assert "Do next: nothing." in res["post"]["lines"]
    assert store.read_json(store.data("crawl", "example.com.json"))["vantage"]["ai_outside"] == "2026-12-04"
    assert not [a for a in store.open_actions("example.com") if "AI crawlers" in a["action"] or "outside address" in a["action"]]
    # too old (over 90 days) or absent: no such line
    assert crawler.outside_reach("example.com", date(2026, 12, 4) + timedelta(days=91)) is None
    assert crawler.outside_reach("other.com", date(2026, 12, 4)) is None
