"""v26 (C37.B): research and prepare handlers reuse a live look of the last REUSE_DAYS while its inputs are unchanged.

On 2026-12-18 every result of the first v17 run (2026-12-10) expired together (RESULT_TTL_DAYS) and each handler
fetched every page again with the same inputs: execute 125.6 s / 474 requests against 9.8 s / 53 the day before."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from aeo import store
from aeo.config import Site
from aeo.http import Fetched
from aeo.modules import Ctx, execute, updates
from aeo.config import Config

D = "a.com"
P = "https://a.com"
SITE = Site(domain=D, name="A Site", brand_names=["A Site"])
DAY = date(2026, 12, 10)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (False, ""))
    monkeypatch.delenv("WP_AUTH_A_COM", raising=False)
    return tmp_path


def ctx(day=DAY) -> Ctx:
    return Ctx(cfg=Config(sites=[SITE], owner="owner"), day=day, drafter=None, log=lambda *a: None)


def page(status=200, html="<html><head><title>T</title></head><body><h1>T</h1><h1>Second</h1><p>x</p></body></html>"):
    def make(url, *a, **k):
        return Fetched(url=url, status=status, final_url=url, text=html, headers={"content-type": "text/html"},
                       bytes=len(html))
    return make


class Net:
    """Counts every GET the handlers send; answers from `pages` (default 200)."""

    def __init__(self, monkeypatch, pages=None):
        self.pages, self.asked = dict(pages or {}), []
        monkeypatch.setattr(execute, "fetch", self.get)
        monkeypatch.setattr(execute, "fetch_as", lambda url, ua, **k: self.get(url))

    def get(self, url, *a, **k):
        self.asked.append(url)
        return self.pages.get(url, page())(url)

    def take(self) -> list[str]:
        out, self.asked = self.asked, []
        return out


def _add(action, source, **kw):
    return store.add_action(D, action, source, "owner", when=date(2026, 12, 1), **kw)[0]


def test_sitemap_drop_research_reuses_recent_looks_and_fetches_only_what_is_new(home, monkeypatch):
    store.write_json(store.data("crawl", f"{D}.json"), {"sitemap_urls": ["a.com/kept"]})
    execute.record_drops(D, DAY, [f"{P}/gone", f"{P}/walled"])
    net = Net(monkeypatch, {f"{P}/gone": page(404), f"{P}/walled": page(403)})
    row = _add("put the URLs back in the sitemap on 2 page(s)", "crawler monitor", key=f"crawler sitemap_drop {D}")
    execute.research_sitemap_drops(ctx(), SITE, [row])
    assert sorted(net.take()) == [f"{P}/gone", f"{P}/walled"]
    # a week later (the result expired): the 404 is answered by its look; the wall is asked again; a new drop is looked at
    later = DAY + timedelta(days=8)
    execute.record_drops(D, later, [f"{P}/new"])
    res = execute.research_sitemap_drops(ctx(later), SITE, [row])
    assert sorted(net.take()) == [f"{P}/new", f"{P}/walled"]
    doc = store.read_json(store.data("research", D, "sitemap-drops.json"))
    by = {x["url"]: x for x in doc["urls"]}
    assert by[f"{P}/gone"]["cause"] == "HTTP 404" and by[f"{P}/gone"]["day"] == str(DAY)   # its own day stays
    assert "1 answered by a look of the last 28 days" in res[0][2]
    # past REUSE_DAYS every page is looked at again
    execute.research_sitemap_drops(ctx(DAY + timedelta(days=execute.REUSE_DAYS + 1)), SITE, [row])
    assert f"{P}/gone" in net.take()


def test_noindex_research_reuses_a_look_only_while_triage_and_prune_records_are_unchanged(home, monkeypatch):
    def triage(flag):
        store.write_json(store.data("triage", f"{D}.json"), {"noindex_review": {"groups": {"lift_noindex": {
            "count": 2, "urls": [{"url": f"{P}/p1/", "noindex": flag}, {"url": f"{P}/p2/", "noindex": "meta"}]}}}})
    triage("meta")
    noidx = '<html><head><meta name="robots" content="noindex,follow"></head><body>x</body></html>'
    net = Net(monkeypatch, {f"{P}/p1/": page(200, noidx), f"{P}/p2/": page(200, noidx)})
    row = _add("lift noindex (and list in the sitemap) on the 2 live posts", "triage:noindex")
    execute.research_noindex(ctx(), SITE, [row])
    assert {u for u in net.take() if "wp-json" not in u} == {f"{P}/p1/", f"{P}/p2/"}
    later = DAY + timedelta(days=8)
    res = execute.research_noindex(ctx(later), SITE, [row])
    assert net.take() == []                                  # nothing changed: no request at all
    assert "2 answered by a look of the last 28 days" in res[0][2]
    doc = store.read_json(store.data("prepared", D, "noindex-lift.json"))
    assert {x["checked"] for x in doc["proposals"]} == {str(DAY)}
    # triage's flag for p1 changed, and the engine pruned p2 since: both are looked at again
    triage("header")
    store.write_json(store.data("prune", f"{D}.json"), [{"url": f"{P}/p2/", "result": "noindexed", "date": str(later)}])
    execute.research_noindex(ctx(later), SITE, [row])
    assert {u for u in net.take() if "wp-json" not in u} == {f"{P}/p1/", f"{P}/p2/"}


def test_a_covered_prepare_row_rechecks_only_items_older_than_reuse_days_or_walled(home, monkeypatch):
    net = Net(monkeypatch, {f"{P}/b/": page(403)})
    r = _add("use exactly one H1 on 2 new/updated page(s), e.g. /a/", "publish-to-index", urls=[f"{P}/a/", f"{P}/b/"])
    execute.prepare_one_h1(ctx(), SITE, [r])
    assert sorted(u for u in net.take() if "wp-json" not in u) == [f"{P}/a/", f"{P}/b/"]
    later = DAY + timedelta(days=8)
    execute.prepare_one_h1(ctx(later), SITE, [r])
    assert [u for u in net.take() if "wp-json" not in u] == [f"{P}/b/"]    # only the walled page
    doc = store.read_json(store.data("prepared", D, f"one-h1-{r['id']}.json"))
    by = {p["url"]: p for p in doc["patches"]}
    assert by[f"{P}/a/"]["checked"] == str(DAY) and by[f"{P}/a/"]["demote"]
    execute.prepare_one_h1(ctx(DAY + timedelta(days=execute.REUSE_DAYS + 1)), SITE, [r])
    assert f"{P}/a/" in net.take()


def test_entity_facts_and_cannibalization_reuse_a_recent_read(home, monkeypatch):
    ld = json.dumps({"@context": "https://schema.org", "@type": "Organization", "name": "A Site", "description": "Plant care."})
    a = "<html><head><title>Philodendron Propagation Methods Guide</title></head><body><h1>Philodendron Propagation</h1></body></html>"
    b = "<html><head><title>How to Start a Philodendron: Propagation Guide</title></head><body><h1>Philodendron Propagation</h1></body></html>"
    net = Net(monkeypatch, {f"{P}/": page(200, f'<html><head><script type="application/ld+json">{ld}</script></head><body><h1>A</h1></body></html>'),
                            f"{P}/a/": page(200, a), f"{P}/b/": page(200, b)})
    e = _add("canonical facts missing (add entity: description, founder, founding_year, sameAs to sites.yaml)", "entity audit")
    c = _add('Consolidate "grow philodendron" onto /a/', "gsc:cannibalization", link=f"{P}/a/")
    store.update_action(c["id"], evidence="2 URLs share 566 impr.: /a/ 22%, /b/ 78% · est. 25 clicks/28d")
    c = next(x for x in store.actions() if x["id"] == c["id"])
    first_e = execute.prepare_entity_facts(ctx(), SITE, [e])
    first_c = execute.prepare_cannibalization(ctx(), SITE, [c])
    assert net.take()
    later = DAY + timedelta(days=8)
    again_e = execute.prepare_entity_facts(ctx(later), SITE, [e])
    again_c = execute.prepare_cannibalization(ctx(later), SITE, [c])
    assert net.take() == []
    assert again_e[0][1] == first_e[0][1] == "done" and f"read {DAY}" in again_e[0][2]
    assert again_c[0][1:3] == first_c[0][1:3]
