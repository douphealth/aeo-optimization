"""v26 review fixes beyond the reviewer's repro tests (test_v26_review_repro.py): failed REST reads are not reused,
every reuse map keys the exact address, the helper's robots field is an input of a noindex look, every engine write
keeps the 6-12 day inspection schedule, a canary the engine wrote never rests, and an llms.txt link the run's own
GET saw fail loses its remembered 200."""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

from aeo import searchdata, store
from aeo.config import Site, norm_url
from aeo.http import Fetched
from aeo.modules import crawler, execute, indexation

from test_v26_review_repro import DAY, D, P, SITE, Net, _ctx, _resp, home  # noqa: F401 - `home` is a fixture

LATER = DAY + timedelta(days=8)


def _json(url, status=200, body="[]"):
    return Fetched(url=url, status=status, final_url=url, text=body, headers={"content-type": "application/json"}, bytes=2)


class Rest(Net):
    """Pages by exact URL; every wp-json listing answers `rest` (a status)."""
    def __init__(self, monkeypatch, pages, rest=200):
        super().__init__(monkeypatch, pages)
        self.rest = rest

    def get(self, url, *a, **k):
        if "wp-json" in url:
            self.asked.append(url)
            return _json(url, self.rest)
        return super().get(url, *a, **k)


def test_an_og_image_look_whose_rest_read_failed_is_looked_at_again(home, monkeypatch):
    net = Rest(monkeypatch, {}, rest=500)
    r = store.add_action(D, "set og:image on 1 page(s), e.g. /a/", "publish-to-index", "owner",
                         when=date(2026, 12, 1), urls=[f"{P}/a/"])[0]
    execute.prepare_og_image(_ctx(), SITE, [r])
    item = store.read_json(store.data("prepared", D, f"og-image-{r['id']}.json"))["patches"][0]
    assert item.get("failed") and not execute.reusable(item, LATER)
    net.take()
    execute.prepare_og_image(_ctx(LATER), SITE, [r])
    assert net.take() == [f"{P}/a/"]                       # v26: a failed read stood for REUSE_DAYS
    # a REST API that answered (the post is just not there) is a look: reused
    net.rest = 200
    execute.prepare_og_image(_ctx(LATER + timedelta(days=1)), SITE, [r])
    net.take()
    execute.prepare_og_image(_ctx(LATER + timedelta(days=2)), SITE, [r])
    assert net.take() == []


def test_sitemap_drop_research_never_answers_a_lang_copy_with_its_base_pages_look(home, monkeypatch):
    base, lang = f"{P}/p/", f"{P}/p/?lang=fr"
    Net(monkeypatch, {base: lambda u: _resp(u, status=404), lang: lambda u: _resp(u)})
    execute.record_drops(D, DAY, [base, lang])
    row = store.add_action(D, "2 URLs dropped from the sitemap", "crawler monitor:sitemap_drop", "owner",
                           when=date(2026, 12, 1))[0]
    execute.research_sitemap_drops(_ctx(), SITE, [row])
    execute.research_sitemap_drops(_ctx(LATER), SITE, [row])
    doc = store.read_json(store.data("research", D, "sitemap-drops.json"))
    by = {x["url"]: x.get("http") for x in doc["urls"]}
    assert by == {base: 404, lang: 200}


def test_a_noindex_look_that_could_not_read_the_plugin_field_is_taken_again_once_the_helper_exposes_it(home, monkeypatch):
    u = f"{P}/p/"
    store.write_json(store.data("triage", f"{D}.json"), {"noindex_review": {"groups": {"lift_noindex": {
        "count": 1, "urls": [{"url": u, "noindex": "meta"}]}}}})
    net = Net(monkeypatch, {u: lambda x: _resp(x, head='<meta name="robots" content="noindex">')})
    feats = {"now": []}
    asked = []
    wp = SimpleNamespace(helper_features=lambda: asked.append(1) or feats["now"])
    monkeypatch.setattr(execute, "_wp", lambda site: wp)
    row = store.add_action(D, "lift noindex (and list in the sitemap) on the 1 live post", "triage:noindex", "owner",
                           when=date(2026, 12, 1))[0]
    execute.research_noindex(_ctx(), SITE, [row])
    assert net.take() == [u]
    execute.research_noindex(_ctx(LATER), SITE, [row])      # no robots field yet: the look stands
    assert net.take() == []
    feats["now"] = ["robots"]
    execute.research_noindex(_ctx(LATER + timedelta(days=1)), SITE, [row])
    assert net.take() == [u]                                 # v26: reused until REUSE_DAYS
    asked.clear()
    execute.research_noindex(_ctx(LATER + timedelta(days=2)), SITE, [row])
    assert net.take() == [] and asked == []                  # read with the field: reused, no features read


def test_every_engine_write_keeps_the_normal_inspection_schedule():
    """seo_meta and duplicate_draft records (data/fixes), a merge's keeper and weak post (data/consolidate) and a
    prune record count as engine writes, not only the baselines."""
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        old = store.ROOT
        store.ROOT = Path(tmp)
        try:
            recent, stale = str(DAY - timedelta(days=3)), str(DAY - timedelta(days=40))
            store.write_json(store.data("fixes", f"{D}.json"), [
                {"date": recent, "url": f"{P}/meta/", "fix": "seo_meta", "result": "live"},
                {"date": recent, "url": f"{P}/copy/", "fix": "duplicate_draft", "result": "drafted"},
                {"date": stale, "url": f"{P}/old/", "fix": "seo_meta", "result": "live"}])
            store.write_json(store.data("consolidate", f"{D}.json"), [
                {"date": recent, "keeper": {"url": f"{P}/keep/"}, "weak": {"url": f"{P}/weak/"}, "result": "merged"}])
            store.write_json(store.data("prune", f"{D}.json"), [{"date": recent, "url": f"{P}/thin/", "result": "noindexed"}])
            got = searchdata._written_lately(D, DAY)
        finally:
            store.ROOT = old
    assert got == {norm_url(f"{P}/{p}/") for p in ("meta", "copy", "keep", "weak", "thin")}


def test_a_canary_the_engine_wrote_lately_never_rests(home, monkeypatch):
    u = f"{P}/c1/"
    yday = DAY - timedelta(days=1)
    row = {"url": u, "inspected": str(yday), "verdict": "NEUTRAL", "coverage": "URL is unknown to Google", "last_crawl": ""}
    store.write_json(store.data("crawl", f"{D}.json"), {"sitemap_urls": [norm_url(u)]})
    searchdata._write_csv(store.data("search", D, "gsc_index.csv"), searchdata.INDEX_FIELDS, [row])
    store.write_json(store.data("impact", "inspections", f"{D}.json"),
                     {norm_url(u): [[str(DAY - timedelta(days=20)), str(yday), "unknown", ""]]})
    store.write_json(store.data("fixes", f"{D}.json"), [{"date": str(yday), "url": u, "fix": "seo_meta", "result": "live"}])
    monkeypatch.setattr(searchdata, "gsc_property", lambda sess, site: f"sc-domain:{D}")
    monkeypatch.setattr(indexation, "canary_urls", lambda domain, day=None: [u])
    asked: list = []
    monkeypatch.setattr(searchdata, "inspect_urls", lambda sess, prop, todo, today, log=print: asked.extend(todo) or [])
    searchdata.refresh_index(Site(domain=D), object(), DAY, log=lambda *a: None)
    assert asked == [u]


def test_an_llms_link_this_runs_own_get_saw_fail_loses_its_remembered_200():
    ok, gone = f"{P}/a/", f"{P}/b/"
    remembered = {ok: str(DAY - timedelta(days=2)), gone: str(DAY - timedelta(days=2)), f"{P}/old/": "2026-11-01"}
    facts = {f"{gone}|Googlebot": {"status": 404}, f"{ok}|Googlebot": {"status": 200}}
    assert crawler.llms_ok_kept(remembered, [ok, gone, f"{P}/old/"], facts, DAY) == {ok: str(DAY - timedelta(days=2))}
