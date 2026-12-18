"""Adversarial review of v26 (C37): each test fails on v26 and states the rule it holds the code to."""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import pagestate, searchdata, store
from aeo.config import Config, Site, norm_url
from aeo.http import Fetched
from aeo.modules import Ctx, crawler, execute, fixer, updates

DAY = date(2026, 12, 18)
D = "example.com"
P = f"https://{D}"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (False, ""))
    monkeypatch.delenv("WP_AUTH_EXAMPLE_COM", raising=False)
    pagestate.reset_run()
    return tmp_path


def _html(head: str = "") -> str:
    return f"<html><head><title>T</title>{head}</head><body><h1>T</h1><p>x</p></body></html>"


def _resp(url, status=200, head="", headers=None):
    return Fetched(url=url, status=status, final_url=url, text=_html(head),
                   headers={"content-type": "text/html", **(headers or {})}, bytes=100)


# ---------------- C37.E trust pages ----------------

def test_trust_check_lists_a_noindexed_lang_copy_of_a_trust_page(home, monkeypatch):
    """C36.C: a ?lang= copy never stands for its base page, nor the reverse. v26 trust_candidates dedups by norm_url
    (pagestate.py:351), which drops the query, so /about/?lang=fr is never probed or listed; a row that listed it is
    then told it is "no longer noindexed" and can close."""
    pages = [f"{P}/about/", f"{P}/about/?lang=fr"]
    store.write_json(store.data("audit", f"{D}.json"), {u: {"url": u, "issues": []} for u in pages})
    noidx = '<meta name="robots" content="noindex,follow">'
    monkeypatch.setattr(fixer, "fetch_as", lambda u, ua, **kw: _resp(u, head=noidx))
    got = pagestate.trust_check(SimpleNamespace(day=DAY, owner="owner"), Site(domain=D, name="E", wordpress=True))
    row = next(r for r in store.open_actions(D) if r.get("key") == f"trust-noindex-{D}")
    assert got["noindexed"] == 2 and sorted(row["urls"]) == sorted(pages)


@pytest.mark.parametrize("where", ["header", "meta"])
def test_a_clean_crawl_row_does_not_hide_a_robots_none_on_a_trust_page(home, monkeypatch, where):
    """C37.E lets a clean Googlebot crawl row stand for a trust probe "since it reads header and meta robots"; but
    crawler.quick_facts only knows noindex/nofollow/noarchive, while the probe (pagestate.noindex_from) also reads
    `none`. v26 (pagestate.py:379) skips the probe, so a trust page another writer set to robots `none` is never listed
    while the crawler keeps fetching it."""
    url = f"{P}/editorial-policy/"
    kw = {"headers": {"x-robots-tag": "none"}} if where == "header" else {"head": '<meta name="robots" content="none">'}
    live = _resp(url, **kw)
    row = crawler.quick_facts(live)
    assert "noindex" not in row["robots"]                      # what the crawler stores for this page
    store.write_json(store.data("audit", f"{D}.json"), {url: {"url": url, "issues": []}})
    store.write_json(store.data("crawl", f"{D}.json"), {"updated": str(DAY), "last_checked": {norm_url(url): str(DAY)},
                                                        "sitemap_urls": [norm_url(url)]})
    store.write_json(store.data("crawl", f"{D}-rows.json"), {f"{url}|Googlebot": row})
    monkeypatch.setattr(fixer, "fetch_as", lambda u, ua, **k: _resp(u, **kw))
    got = pagestate.trust_check(SimpleNamespace(day=DAY, owner="owner"), Site(domain=D, name="E", wordpress=True))
    assert got["noindexed"] >= 1        # origin/main: probed and listed (once per spelling)


# ---------------- C37.B execute reuse ----------------

def _ctx(day=DAY) -> Ctx:
    return Ctx(cfg=Config(sites=[SITE], owner="owner"), day=day, drafter=None, log=lambda *a: None)


SITE = Site(domain=D, name="E Site", brand_names=["E Site"])


class Net:
    def __init__(self, monkeypatch, pages):
        self.pages, self.asked = dict(pages), []
        monkeypatch.setattr(execute, "fetch", self.get)
        monkeypatch.setattr(execute, "fetch_as", lambda url, ua, **k: self.get(url))

    def get(self, url, *a, **k):
        self.asked.append(url)
        return self.pages.get(url, lambda u: _resp(u))(url)

    def take(self):
        out, self.asked = [u for u in self.asked if "wp-json" not in u], []
        return out


def test_a_walled_og_image_look_is_not_reused(home, monkeypatch):
    """C37.B: "A walled look (C25.7) is never reused". prepare.og_image stores a walled page as
    current_og_image None with no `why: WALL` / `walled` mark, so execute.reusable (execute.py:143) reuses it for
    REUSE_DAYS; origin/main looked at the oldest item again on the next run."""
    net = Net(monkeypatch, {f"{P}/b/": lambda u: _resp(u, status=403)})
    r = store.add_action(D, "set og:image on 2 page(s), e.g. /a/", "publish-to-index", "owner",
                         when=date(2026, 12, 1), urls=[f"{P}/a/", f"{P}/b/"])[0]
    execute.prepare_og_image(_ctx(), SITE, [r])
    assert sorted(net.take()) == [f"{P}/a/", f"{P}/b/"]
    execute.prepare_og_image(_ctx(DAY + timedelta(days=8)), SITE, [r])
    assert f"{P}/b/" in net.take()


def test_noindex_research_never_answers_a_lang_copy_with_its_base_pages_look(home, monkeypatch):
    """C36.C / CLAUDE.md: a ?lang= copy is its own address. v26 keys the reused proposals by norm_url
    (execute.py:333-347), so on the next run the base page's look answers for /p/?lang=fr (and the proposal carries
    the base's url): one URL is proposed twice, the other not at all."""
    base, lang = f"{P}/p/", f"{P}/p/?lang=fr"
    store.write_json(store.data("triage", f"{D}.json"), {"noindex_review": {"groups": {"lift_noindex": {
        "count": 2, "urls": [{"url": base, "noindex": "meta"}, {"url": lang, "noindex": "meta"}]}}}})
    noidx = '<meta name="robots" content="noindex,follow">'
    Net(monkeypatch, {base: lambda u: _resp(u, head=noidx), lang: lambda u: _resp(u)})
    row = store.add_action(D, "lift noindex (and list in the sitemap) on the 2 live posts", "triage:noindex", "owner",
                           when=date(2026, 12, 1))[0]
    execute.research_noindex(_ctx(), SITE, [row])
    execute.research_noindex(_ctx(DAY + timedelta(days=8)), SITE, [row])
    doc = store.read_json(store.data("prepared", D, "noindex-lift.json"))
    by = {x["url"]: x["noindex_served"] for x in doc["proposals"]}
    assert by == {base: True, lang: False}


# ---------------- C37.A URL Inspection back-off ----------------

def test_a_post_the_engine_saved_a_link_into_keeps_the_6_12_day_schedule(home, monkeypatch):
    """C37.A: "pages this engine wrote within 28 days" keep the 6-12 day schedule. _written_lately
    (searchdata.py:452) reads only data/baselines, and a link save stores its baseline on the TARGET
    (fixer.baselines / allocation.spend(url=target)), so the source post the engine actually saved backs off to 28 days.
    The same holds for seo_meta (no spend) and a merge's weak post (spend(url=keeper))."""
    src, tgt = f"{P}/source/", f"{P}/target/"
    last = DAY - timedelta(days=13)
    rows = [{"url": u, "inspected": str(last), "verdict": "NEUTRAL", "coverage": "Crawled - currently not indexed",
             "last_crawl": "2026-11-20"} for u in (src, tgt)]
    log = {norm_url(u): [[str(DAY - timedelta(days=60)), str(last), "crawled", "2026-11-20"]] for u in (src, tgt)}
    store.write_json(store.data("impact", "inspections", f"{D}.json"), log)
    rec = {"date": str(DAY - timedelta(days=5)), "url": src, "target": tgt, "fix": "internal_links", "result": "live"}
    store.write_json(store.data("fixes", f"{D}.json"), [rec])
    fixer.baselines(D, DAY - timedelta(days=5), [rec])           # what the fixer stores for this save
    days, _ = searchdata.interval_for(D, DAY, {norm_url(r["url"]): r for r in rows}, log=lambda *a: None)
    assert days(tgt) == searchdata.inspect_due_days(tgt)
    assert days(src) == searchdata.inspect_due_days(src)


def test_a_verified_recovery_page_keeps_its_slice_on_the_normal_schedule(home, monkeypatch):
    """Undocumented in C37.A: the recovery slice of refresh_index (searchdata.py:596, cohort pages whose recovery check
    answered 200, data/recovery/<d>-checks.json) is built from `pending`, which now uses the stretched interval, so a
    verified recovery page whose Google state held for weeks waits up to 28 days for its re-inspection (origin/main:
    6-12). C37.A only names engine repairs (reinspect_urls) as keeping their schedule."""
    u = f"{P}/recovering/"
    last = DAY - timedelta(days=13)
    row = {"url": u, "inspected": str(last), "verdict": "NEUTRAL", "coverage": "Discovered - currently not indexed",
           "last_crawl": ""}
    store.write_json(store.data("crawl", f"{D}.json"), {"sitemap_urls": [norm_url(u)]})
    searchdata._write_csv(store.data("search", D, "gsc_index.csv"), searchdata.INDEX_FIELDS, [row])
    store.write_json(store.data("impact", "inspections", f"{D}.json"),
                     {norm_url(u): [[str(DAY - timedelta(days=60)), str(last), "discovered", ""]]})
    store.write_json(store.data("recovery", f"{D}-checks.json"), {u: {"http": 200}})
    monkeypatch.setattr(searchdata, "gsc_property", lambda sess, site: f"sc-domain:{D}")
    asked: list = []
    monkeypatch.setattr(searchdata, "inspect_urls", lambda sess, prop, todo, today, log=print: asked.extend(todo) or [])
    searchdata.refresh_index(Site(domain=D), object(), DAY, log=lambda *a: None)
    assert asked == [u]
