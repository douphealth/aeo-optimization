"""Engine v4, ENG stream: parallel sites, store locking, no conditional GETs, GPTBot sampling, crawler action noise,
seeded page selection, internal-link checks and parallel URL Inspection. No network."""
from __future__ import annotations

import json
import threading
import time
from collections import Counter
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import cli, http, searchdata, store
from aeo.config import Site, exact_key, norm_url
from aeo.discover import LlmsTxt, SitemapEntry, parse_robots
from aeo.http import Fetched
from aeo.modules import Ctx, crawler, publish_index

DAY = date(2026, 12, 4)
PAGE = ("<html><head><title>Ex page</title><link rel=\"canonical\" href=\"{url}\"></head><body><h1>Ex</h1>"
        "<p>" + "Real tested words. " * 120 + "</p>{links}</body></html>")


def _ctx(day: date, logs: list | None = None) -> Ctx:
    return Ctx(cfg=SimpleNamespace(owner="owner", repository="", submit_for=lambda s: False), day=day, drafter=None,
               log=(logs.append if logs is not None else (lambda *a: None)), deliver=False)


def _u(name: str) -> str:
    return f"https://example.com/{name}/"


# ---------------- 1. parallel sites and the store lock ----------------

def test_parallel_sites_lose_no_action_rows_and_keep_config_order(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    started = []

    def fake_crawl(ctx, site):
        started.append(site.domain)
        for i in range(40):
            store.add_action(site.domain, f"fix thing {i} on {site.domain}", "crawler monitor", "Eng", when=DAY)
            store.log_run("crawler", site.domain, f"step {i}", DAY)
            time.sleep(0.001)
        return {"done": site.domain, "current_keys": {"x": [site.domain]}}

    monkeypatch.setitem(cli.PER_SITE, "crawl", fake_crawl)
    sites = [Site(domain=d) for d in ("a.com", "b.com", "c.com", "d.com")]
    current: dict = {}
    out = cli.run_step("crawl", _ctx(DAY), sites, SimpleNamespace(), current)
    assert list(out) == ["a.com", "b.com", "c.com", "d.com"] and all(out[d]["done"] == d for d in out)
    rows = store.actions()
    assert len(rows) == 160 and len({r["id"] for r in rows}) == 160
    assert len(store.read_jsonl(store.data("runlog.jsonl"))) == 160
    assert current == {("x", d): {d} for d in out}


def test_a_broken_tracker_raises_instead_of_being_overwritten(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    p = store.data("actions.json")
    p.parent.mkdir(parents=True)
    p.write_text('[{"id": 1, "site": "a.com"', encoding="utf-8")
    with pytest.raises(ValueError, match="does not parse"):
        store.add_action("a.com", "fix", "x", when=DAY)
    assert p.read_text(encoding="utf-8") == '[{"id": 1, "site": "a.com"'
    p.unlink()
    assert store.actions() == []


def test_update_action_changes_only_open_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    row, _ = store.add_action("a.com", "fix", "x", when=DAY)
    assert store.update_action(row["id"], evidence="new")["evidence"] == "new"
    store.close_action(row["id"], DAY)
    assert store.update_action(row["id"], evidence="later") is None


# ---------------- 2/3. no conditional GETs, steady rows, GPTBot sample ----------------

def test_steady_keeps_counts_that_barely_moved():
    old = {"status": 200, "bytes": 55000, "text": 9000}
    assert crawler.steady(old, {"status": 200, "bytes": 54000, "text": 9100}) == {"status": 200, "bytes": 55000, "text": 9000}
    assert crawler.steady(old, {"status": 200, "bytes": 30000, "text": 9000})["bytes"] == 30000
    assert crawler.steady({"status": 404}, {"status": 200, "bytes": 54000})["bytes"] == 54000


def test_gpt_sample_takes_the_full_set_then_the_oldest():
    urls = [_u(f"p{i}") for i in range(10)]
    checked = {norm_url(u): "2026-12-0" + str(i % 3 + 1) for i, u in enumerate(urls)}
    del checked[norm_url(urls[9])]
    got = crawler.gpt_sample(urls, {urls[0]}, checked, n=3)
    assert got[0] == urls[0] and urls[9] in got and len(got) == 4
    assert all(checked.get(norm_url(u), "") <= "2026-12-01" for u in got[1:])


def test_pair_differs():
    g = {"status": 200, "bytes": 50000, "shell": False}
    assert not crawler.pair_differs(g, {"status": 200, "bytes": 40000, "shell": False})
    assert crawler.pair_differs(g, {"status": 200, "bytes": 20000, "shell": False})
    assert crawler.pair_differs(g, {"status": 403, "challenge": True})
    assert crawler.pair_differs(g, {"status": 200, "bytes": 50000, "shell": True})


def _wire(monkeypatch, tmp_path, pages: dict, *, robots=None, llms=None, gpt=None, calls=None, sd=None):
    """A fake site. `pages`: url -> html (others answer 404); `gpt`: url -> html GPTBot gets instead."""
    def fetch_as(url, ua, timeout=20, headers=None, follow=True, **kw):
        if calls is not None:
            calls.append((url, ua, follow))
        body = (gpt or {}).get(url) if ua == "GPTBot" and url in (gpt or {}) else pages.get(url)
        if body is None:
            return Fetched(url=url, status=404, final_url=url, text="<html>gone</html>", headers={"content-type": "text/html"}, bytes=17)
        return Fetched(url=url, status=200, final_url=url, text=body, headers={"content-type": "text/html"}, bytes=len(body))

    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(crawler, "read_robots", lambda site: robots or parse_robots("User-agent: *\nAllow: /\n"))
    monkeypatch.setattr(crawler, "read_sitemaps", lambda site, robots, failures=None: {u: SitemapEntry(u) for u in pages})
    monkeypatch.setattr(crawler, "read_llms", lambda site: (llms or {}).get("now", []))
    monkeypatch.setattr(crawler, "load_search", lambda domain: sd or searchdata.SearchData(domain))
    monkeypatch.setattr(crawler, "fetch_as", fetch_as)
    monkeypatch.setattr(crawler, "fetch", lambda url, head=False, **kw: fetch_as(url, "browser"))
    monkeypatch.setattr(crawler, "pmap", lambda fn, items, workers=1: [fn(i) for i in items])
    monkeypatch.setattr(crawler, "publish", lambda ctx, module, site, lines: {"lines": lines})
    monkeypatch.setattr(crawler, "owner_dm", lambda ctx, module, site, lines: {"lines": lines})
    monkeypatch.setattr(crawler, "LINK_INTERVAL", 0)
    return fetch_as


def _pages(n: int) -> dict:
    return {u: PAGE.format(url=u, links="") for u in ["https://example.com/"] + [_u(f"p{i}") for i in range(n)]}


def test_gptbot_fetches_a_sample_and_every_page_when_one_pair_differs(tmp_path, monkeypatch):
    pages = _pages(45)
    calls: list = []
    _wire(monkeypatch, tmp_path, pages, calls=calls)
    site = Site(domain="example.com", name="Ex", brand_names=["Ex"], max_pages=100)
    res = crawler.run(_ctx(DAY), site)
    gpt = [u for u, ua, _ in calls if ua == "GPTBot"]
    assert len(gpt) == 1 + crawler.GPT_SAMPLE and not res["gptbot_all"]
    base = store.read_json(store.data("crawl", "example.com.json"))
    assert len(base["gpt_checked"]) == 1 + crawler.GPT_SAMPLE
    # the next run samples the pages GPTBot has not seen yet first; one of them gets an app shell: every page is fetched
    shell = '<html><head><title>Ex</title></head><body><div id="root"></div><script src="/app.js"></script></body></html>'
    never = [u for u in pages if norm_url(u) not in base["gpt_checked"]]
    calls.clear()
    _wire(monkeypatch, tmp_path, pages, calls=calls, gpt={never[0]: shell})
    res = crawler.run(_ctx(DAY + timedelta(days=1)), site)
    assert res["gptbot_all"] and {u for u, ua, _ in calls if ua == "GPTBot"} == set(pages)


# ---------------- 4. crawler action noise ----------------

def test_llms_drop_counts_only_own_sitemap_pages_that_answer_200(tmp_path, monkeypatch):
    pages = _pages(2)
    links = [("a", _u("p0")), ("b", _u("p1")), ("img", "https://m.media-amazon.com/images/I/41J.jpg"),
             ("q", "https://example.com/tool”"), ("nl", "https://example.com/sitemap_index.xml\\n"),
             ("off", _u("not-in-sitemap"))]
    before = LlmsTxt(url="https://example.com/llms.txt", status=200, links=links)
    after = LlmsTxt(url="https://example.com/llms.txt", status=200, links=[("b", _u("p1"))])
    box = {"now": [before]}
    _wire(monkeypatch, tmp_path, pages, llms=box)
    site = Site(domain="example.com", name="Ex", brand_names=["Ex"])
    crawler.run(_ctx(DAY), site)
    box["now"] = [after]
    res = crawler.run(_ctx(DAY + timedelta(days=1)), site)
    rows = [a for a in store.open_actions("example.com") if a["source"] == "crawler monitor"]
    assert res["regressions"] == 1 and len(rows) == 1
    row = rows[0]
    assert row["key"] == "crawler llms_drop example.com" and row["impact"] <= 10 and row["examples"] == [{"url": "https://example.com/p0", "ua": ""}]
    # it comes back: the re-test closes the row with evidence
    box["now"] = [before]
    crawler.run(_ctx(DAY + timedelta(days=2)), site)
    done = next(a for a in store.actions() if a["id"] == row["id"])
    assert done["status"] == "done" and "re-tested on 2026-12-06: back in llms.txt" in done["evidence"]


def test_a_recurring_regression_updates_its_one_row(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = Site(domain="example.com")
    sd = searchdata.SearchData("example.com")
    sd.pages = {norm_url(_u("a")): {"url": _u("a"), "clicks": 120, "impressions": 900, "position": 4},
                norm_url(_u("b")): {"url": _u("b"), "clicks": 30, "impressions": 100, "position": 8}}
    items = [{"code": "robots_meta", "url": _u("a"), "ua": "Googlebot", "text": "now serves noindex"},
             {"code": "robots_meta", "url": _u("b"), "ua": "GPTBot", "text": "now serves noindex"}]
    first = crawler.raise_regression(site, DAY, "robots_meta", items, "now serves noindex", sd)
    assert first["key"] == "crawler robots_meta example.com" and first["impact"] == 150
    assert "150 Google clicks" in first["evidence"] and len(first["examples"]) == 2
    again = crawler.raise_regression(site, DAY + timedelta(days=3), "robots_meta", items[1:], "now serves noindex", sd)
    assert again["id"] == first["id"] and again["impact"] == 30 and again["last_seen"] == "2026-12-07"
    assert again["evidence"].startswith("2026-12-07: ") and len(store.actions()) == 1
    assert crawler.code_impact("llms_404", [_u(str(i)) for i in range(40)], sd)[0] == 10
    assert crawler.code_impact("status", [_u("x")], searchdata.SearchData("example.com"))[0] == crawler.DEFAULT_IMPACT


def test_migration_closes_day_keyed_duplicates_and_the_retest_closes_artefacts(tmp_path, monkeypatch):
    pages = _pages(1)
    _wire(monkeypatch, tmp_path, pages, llms={"now": [LlmsTxt(url="https://example.com/llms.txt", status=200, links=[("a", _u("p0"))])]})
    store.save_actions([
        {"id": 1, "site": "example.com", "action": "put the URLs back in llms.txt on 1 page(s), e.g. https://amazon.com/dp/B07",
         "source": "crawler monitor", "owner": "Eng", "status": "open", "added": "2026-11-30", "done": "", "link": "https://amazon.com/dp/B07",
         "evidence": "dropped from llms.txt", "impact": 300.0, "key": "crawler llms_drop 2026-11-30", "last_seen": "2026-11-30"},
        {"id": 2, "site": "example.com", "action": "put the URLs back in llms.txt on 1 page(s), e.g. https://example.com/x”",
         "source": "crawler monitor", "owner": "Eng", "status": "open", "added": "2026-12-02", "done": "", "link": "https://example.com/x”",
         "evidence": "dropped from llms.txt", "impact": 300.0, "key": "crawler llms_drop 2026-12-02", "last_seen": "2026-12-02"},
        {"id": 3, "site": "example.com", "action": "restore HTTP 200 on 1 page(s), e.g. " + _u("p0"), "source": "crawler monitor",
         "owner": "Eng", "status": "open", "added": "2026-12-01", "done": "", "link": _u("p0"), "evidence": "status 200 → 404",
         "impact": 300.0, "key": "crawler status 2026-12-01", "last_seen": "2026-12-01"},
        {"id": 4, "site": "other.com", "action": "x", "source": "crawler monitor", "owner": "Eng", "status": "open", "added": "2026-12-01",
         "done": "", "link": "", "evidence": "", "impact": 300.0, "key": "crawler status 2026-12-01", "last_seen": "2026-12-01"},
    ])
    res = crawler.run(_ctx(DAY), Site(domain="example.com", name="Ex", brand_names=["Ex"]))
    by = {a["id"]: a for a in store.actions()}
    assert by[1]["status"] == "done" and "superseded by #2" in by[1]["evidence"]
    assert by[2]["key"] == "crawler llms_drop example.com" and by[2]["status"] == "done"
    assert "not an address on example.com" in by[2]["evidence"]
    assert by[3]["key"] == "crawler status example.com" and by[3]["status"] == "done" and "HTTP 200" in by[3]["evidence"]
    assert by[4]["status"] == "open" and by[4]["key"] == "crawler status 2026-12-01"     # another site: untouched
    assert res["regressions_closed"] == 2
    assert crawler.migrate_day_keys("example.com", DAY) == 0                               # idempotent


def test_retest_needs_a_parsed_200_before_it_closes(tmp_path, monkeypatch):
    _wire(monkeypatch, tmp_path, {})
    row, _ = store.add_action("example.com", "restore HTTP 200 on 1 page(s)", "crawler monitor", "Eng", link=_u("gone"),
                              when=DAY - timedelta(days=2), key="crawler status example.com")
    state = {"sitemap_norms": set(), "sitemap_complete": True, "llms_ok": False, "llms_urls": set(), "llms_links": set(),
             "robots_known": True, "blocked_ai": []}
    assert crawler.retest_open(Site(domain="example.com"), DAY, {}, state) == 0      # still 404: stays open
    assert store.open_actions("example.com")[0]["id"] == row["id"]


def test_regression_gone_rules():
    ex = {"url": _u("a"), "ref": 50000}
    assert crawler.regression_gone("bytes_drop", ex, {"status": 200, "bytes": 30000})
    assert not crawler.regression_gone("bytes_drop", ex, {"status": 200, "bytes": 10000})
    assert crawler.regression_gone("robots_meta", ex, {"status": 503}) is None
    assert crawler.regression_gone("robots_meta", ex, {"status": 200, "robots": ""})
    assert crawler.regression_gone("ua_mismatch", ex, {"status": 200, "bytes": 30000}, {"status": 200, "bytes": 50000})
    assert crawler.regression_gone("canonical", {"url": _u("a")}, {"status": 200, "canonical": _u("a"), "final_url": _u("a")})


def test_unchanged_robots_txt_raises_no_regression_for_new_tokens(tmp_path, monkeypatch):
    pages = _pages(1)
    robots = parse_robots("User-agent: *\nDisallow: /\n")
    _wire(monkeypatch, tmp_path, pages, robots=robots)
    site = Site(domain="example.com", name="Ex", brand_names=["Ex"])
    crawler.run(_ctx(DAY), site)
    base_path = store.data("crawl", "example.com.json")
    base = store.read_json(base_path)
    base["blocked_ai"] = [t for t in base["blocked_ai"] if t not in ("Claude-User", "Perplexity-User")]   # yesterday's list
    store.write_json(base_path, base)
    res = crawler.run(_ctx(DAY + timedelta(days=1)), site)
    assert not any(a["key"].startswith("crawler robots_") for a in store.open_actions("example.com")) and res["regressions"] == 0


# ---------------- 5. page selection without answers ----------------

def test_seed_cited_puts_ai_landing_pages_first_then_search_demand():
    site = Site(domain="example.com")
    sd = searchdata.SearchData("example.com")
    sd.ai_referrals = [{"date": "2026-12-01", "source": "chatgpt.com", "landing": "/p1", "sessions": "3"},
                       {"date": "2026-10-01", "source": "chatgpt.com", "landing": "/old", "sessions": "9"},
                       {"date": "2026-12-02", "source": "perplexity.ai", "landing": "(not set)", "sessions": "5"}]
    sd.pages = {norm_url(_u(f"g{i}")): {"url": _u(f"g{i}"), "clicks": 30 - i, "impressions": 100} for i in range(25)}
    c = crawler.seed_cited(site, sd, DAY)
    assert c.most_common(1)[0][0] == "example.com/p1" and "example.com/old" not in c and len(c) == 21
    urls, full = crawler.build_page_set(Site(domain="example.com", max_pages=5), {_u("p1"): None, **{_u(f"g{i}"): None for i in range(25)}},
                                        {}, c, DAY)
    assert _u("p1") in full and len(full) == 21     # home + 20
    assert {"Claude-SearchBot"} <= set(crawler.SEARCH_BOTS)
    assert {"Claude-User", "Perplexity-User"} <= set(http.RETRIEVAL_TOKENS) & set(http.ROBOTS_TOKENS) & set(http.AI_TOKENS)


# ---------------- 6. internal links outside the sitemap ----------------

def test_off_sitemap_internal_links_are_checked_and_written_per_contract(tmp_path, monkeypatch):
    home = "https://example.com/"
    links = ('<a href="/p0">no slash</a> <a href="http://example.com/p1/">http</a> <a href="/old-post/">old</a> '
             '<a href="/p1/">ok</a> <a href="/wp-content/x.pdf">pdf</a> <a href="/?s=x">search</a> <a href="https://other.com/a/">ext</a>')
    pages = {home: PAGE.format(url=home, links=links), _u("p0"): PAGE.format(url=_u("p0"), links=""),
             _u("p1"): PAGE.format(url=_u("p1"), links="")}
    calls: list = []
    base_fetch = _wire(monkeypatch, tmp_path, pages, calls=calls)

    def fetch_as(url, ua, timeout=20, headers=None, follow=True, **kw):
        if not follow and url in ("https://example.com/p0", "http://example.com/p1/"):
            calls.append((url, ua, follow))
            loc = "/p0/" if url.endswith("p0") else "https://example.com/p1/"
            return Fetched(url=url, status=301, final_url=url, headers={"location": loc})
        return base_fetch(url, ua, timeout=timeout, follow=follow)

    monkeypatch.setattr(crawler, "fetch_as", fetch_as)
    res = crawler.run(_ctx(DAY), Site(domain="example.com", name="Ex", brand_names=["Ex"]))
    doc = store.read_json(store.data("crawl", "example.com-redirects.json"))
    assert doc["checked"] == "2026-12-04" and set(doc) == {"checked", "links"}
    by = {l["href"]: l for l in doc["links"]}
    assert set(by) == {"/p0", "http://example.com/p1/", "/old-post/"}
    assert by["/p0"] == {"source": home, "href": "/p0", "status": 301, "location": _u("p0"), "final_status": 200, "final_canonical_self": True,
                         "checked": "2026-12-04"}     # v25 (C11.C/C36.H): the day the href was asked
    assert by["/old-post/"]["status"] == 404 and by["/old-post/"]["location"] is None and by["/old-post/"]["final_status"] is None
    assert res["internal_links"] == {"offsite_hrefs": 3, "checked": 3, "redirects": 2, "dead": 1}
    no_follow = [u for u, _, follow in calls if follow is False]
    assert sorted(no_follow) == sorted(["https://example.com/p0", "http://example.com/p1/", "https://example.com/old-post/"])
    audit = store.read_json(store.data("audit", "example.com.json"))
    codes = {i["code"]: i for i in audit["example.com"]["issues"]}
    assert codes["internal_404"]["owner"] == "owner" and "/old-post/" in codes["internal_404"]["message"]
    assert codes["internal_redirect"]["message"].startswith("2 internal link(s)")
    base = store.read_json(store.data("crawl", "example.com.json"))
    assert set(base["links_checked"]) == {exact_key(u) for u in no_follow}


def test_link_checks_are_capped_and_rotate(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = Site(domain="example.com")
    known = {"example.com": {"url": "https://example.com/", "offsite_links": [f"/old-{i}/" for i in range(60)], "issues": []}}
    asked: list = []
    monkeypatch.setattr(crawler, "check_links", lambda site, hrefs, workers=3: asked.append(hrefs) or
                        {exact_key(h): {"status": 404, "location": None, "final_status": None, "final_canonical_self": None} for h in hrefs})
    checked, stats = crawler.internal_links(site, DAY, known, {}, {})
    assert len(asked[0]) == crawler.LINK_CHECKS and stats["dead"] == 50
    checked, stats = crawler.internal_links(site, DAY + timedelta(days=1), known, {}, checked)
    assert len(set(asked[1]) - set(asked[0])) == 10 and stats["dead"] == 60      # the 10 never checked go first, earlier finds kept
    assert len(store.read_json(store.data("crawl", "example.com-redirects.json"))["links"]) == 60


def test_fetch_without_following_redirects(monkeypatch):
    seen = {}

    class Resp:
        status_code, headers, content, url, history, encoding, text = 301, {"location": "/a/"}, b"", "https://x.com/a", [], "utf-8", ""

    class Sess:
        def get(self, url, timeout, headers, allow_redirects=True):
            seen["allow_redirects"] = allow_redirects
            return Resp()

    monkeypatch.setattr(http, "_session", lambda ua: Sess())
    f = http.fetch("https://x.com/a", follow=False)
    assert f.status == 301 and f.headers["location"] == "/a/" and seen["allow_redirects"] is False and f.text == ""


# ---------------- 7. publish-index ----------------

def test_fix_kind_keeps_digits_in_words():
    assert publish_index.fix_kind("use exactly one H1 (found 2)") == "use exactly one H1"
    assert publish_index.fix_kind("restore HTTP 200 (Googlebot got 404)") == "restore HTTP 200"
    assert publish_index.fix_kind("fix 3 broken internal link(s), e.g. https://x.com/a/") == "fix broken internal link"
    assert publish_index.fix_kind("shorten the title (72 chars)") == "shorten the title"


def test_mangled_publish_keys_are_rekeyed(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.add_action("a.com", "use exactly one H on 1 new/updated page(s), e.g. /x/", "publish-to-index", "Eng", when=DAY,
                     key="publish use exactly one H")
    assert publish_index.migrate_kind_keys("a.com") == 1 and publish_index.migrate_kind_keys("a.com") == 0
    row = store.actions()[0]
    assert row["key"] == "publish use exactly one H1" and row["action"].startswith("use exactly one H1 on 1")


def test_inspection_runs_three_at_a_time_and_stops_at_the_first_429(monkeypatch):
    lock, live, peak, posted = threading.Lock(), [0], [0], []

    class Sess:
        def post(self, url, json, timeout):
            with lock:
                live[0] += 1
                peak[0] = max(peak[0], live[0])
                posted.append(json["inspectionUrl"])
            time.sleep(0.02)
            with lock:
                live[0] -= 1
            u = json["inspectionUrl"]
            if u.endswith("/q5/"):
                return SimpleNamespace(status_code=429, json=lambda: {})
            return SimpleNamespace(status_code=200, json=lambda: {"inspectionResult": {"indexStatusResult": {"verdict": "PASS"}}})

    monkeypatch.setattr(publish_index, "google_info", lambda: {"x": 1})
    monkeypatch.setattr(publish_index, "google_session", lambda *s: Sess())
    monkeypatch.setattr(publish_index, "gsc_property", lambda sess, site: "sc-domain:example.com")
    urls = [_u(f"q{i}") for i in range(30)]
    out = publish_index.inspect(Site(domain="example.com"), urls)
    assert peak[0] == 3 and out[_u("q5")] == "quota" and len(posted) < 30
    assert all(v == "indexed" for u, v in out.items() if u != _u("q5")) and list(out) == [u for u in urls if u in out]


def test_shared_tls_context_still_verifies_certificates():
    import ssl
    adapter = http.SharedTLSAdapter()
    ctx = adapter.poolmanager.connection_pool_kw["ssl_context"]
    assert ctx is http._tls_context() and ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    assert ctx.cert_store_stats()["x509_ca"] > 0
    conn = SimpleNamespace(cert_reqs=None, ca_certs="x", ca_cert_dir=None, cert_file=None, key_file=None)
    adapter.cert_verify(conn, "https://example.com/", True, None)
    assert conn.cert_reqs == "CERT_REQUIRED" and conn.ca_certs is None
    assert isinstance(http._session("Test/1.0").get_adapter("https://example.com/"), http.SharedTLSAdapter)
