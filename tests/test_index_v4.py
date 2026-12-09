"""Engine v4, index stream: site-level suppression, the recovery canary, stale inspection rows, the 16-month Search
Console history and loss dating, the WordPress noindex inventory, link targets on suppressed sites, Bing's redirect
patterns re-checked live. No network: every fetch and API call is a stand-in."""
from __future__ import annotations

import csv
from datetime import date, timedelta
from types import SimpleNamespace

from aeo import searchdata, store
from aeo.config import Config, Site, norm_url
from aeo.http import Fetched
from aeo.modules import bing, doctor, indexation, links, triage, updates
from aeo.searchdata import SearchData

DAY = date(2026, 11, 30)
DOM = "sup.com"


def _u(i) -> str:
    return f"https://{DOM}/p{i}/"


def _files(*, recent: bool = False, home_modified: str = "2026-11-20", p0_modified: str = "2026-05-01", n: int = 50) -> None:
    """A site shaped like gearuptofit: the homepage indexed, 10 URLs crawled not indexed, the rest unknown, and the
    homepage (crawled after its last change) linking 20 of the unknown ones, p0 another 6."""
    rows = [{"url": f"https://{DOM}/", "inspected": "2026-11-27", "verdict": "PASS", "coverage": "Submitted and indexed",
             "last_crawl": "2026-11-24"}]
    for i in range(n):
        crawled = i < 10
        rows.append({"url": _u(i), "inspected": "2026-11-27", "verdict": "NEUTRAL",
                     "coverage": "Crawled - currently not indexed" if crawled else "URL is unknown to Google",
                     "last_crawl": ("2026-11-20" if recent else "2026-06-01") if crawled else ""})
    searchdata._write_csv(store.data("search", DOM, "gsc_index.csv"), searchdata.INDEX_FIELDS, rows)
    store.write_json(store.data("crawl", f"{DOM}.json"),
                     {"sitemap_urls": [DOM] + [f"{DOM}/p{i}" for i in range(n)], "sitemap_complete": True})
    audit = {DOM: {"url": f"https://{DOM}/", "status": 200, "kind": "home", "title": "Home", "modified": home_modified,
                   "links": [f"{DOM}/p{i}" for i in range(10, 30)]}}
    for i in range(n):
        audit[f"{DOM}/p{i}"] = {"url": _u(i), "status": 200, "kind": "article", "words": 1200, "score": 80,
                                "title": f"Topic {i} explained", "h1": f"Topic {i} explained", "modified": p0_modified if i == 0 else "2026-05-01",
                                "inlinks": 2, "links": [f"{DOM}/p{j}" for j in range(30, 36)] if i == 0 else []}
    store.write_json(store.data("audit", f"{DOM}.json"), audit)


def _analyze(**kw):
    sd = searchdata.load(DOM)
    return indexation.analyze(Site(domain=DOM), sd, store.read_json(store.data("audit", f"{DOM}.json")),
                              store.read_json(store.data("crawl", f"{DOM}.json")), DAY, **kw)


def _ctx(day=DAY):
    return SimpleNamespace(day=day, cfg=Config(sites=[Site(domain=DOM, wordpress=False)]), link=lambda p: p, log=lambda *a: None)


# ---------------- site suppression ----------------

def test_a_site_google_stopped_crawling_is_suppressed_not_a_discovery_problem(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    _files()
    res = _analyze(fallback=(0.3, 100.0, 300))
    sup = res["suppression"]
    assert sup["suppressed"] and (sup["indexed"], sup["total"], sup["crawled_30d"], sup["linked_unknown"]) == (1, 51, 1, 26)
    assert sup["crawl_recency"] == round(1 / 51, 3)
    keys = [f["key"] for f in res["findings"]]
    assert keys[0] == "site_suppression" and "discovery" not in keys and "concentrate" not in keys
    f = res["findings"][0]
    for words in ("Security & Manual actions", "Removals", "Crawl stats", "reconsideration request"):
        assert words in f["action"]
    assert f["owner"] == "owner" and f["unvalued"] and "26 URLs it has never seen" in f["evidence"]
    # a portfolio average is no value for a page on a site Google has stopped crawling
    assert res["per_page_clicks"] == 0 and all(p["est_clicks"] == 0 for p in res["pages"])


def test_a_low_index_rate_with_recent_crawls_is_still_a_page_problem(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    _files(recent=True)                       # 11 of 51 crawled within 30 days: Google still comes
    res = _analyze()
    assert not res["suppression"]["suppressed"] and res["suppression"]["crawl_recency"] > 0.1
    keys = {f["key"] for f in res["findings"]}
    assert "site_suppression" not in keys and {"discovery", "concentrate"} <= keys


def test_linked_unknown_counts_only_links_google_crawled(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    _files(home_modified="2026-11-25")        # the homepage changed after Google's last crawl (11-24): its links may be new
    assert _analyze()["suppression"]["linked_unknown"] == 6
    _files(home_modified="2026-11-25", p0_modified="2026-07-01")
    sup = _analyze()["suppression"]
    assert sup["linked_unknown"] == 0 and not sup["suppressed"]


def test_suppression_closes_the_per_page_asks_once_with_the_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(indexation, "publish", lambda ctx, module, site, lines: {"lines": lines})
    _files()
    store.add_action(DOM, "40 URLs are unknown to Google", "index:discovery", "agent", key="index-discovery", when=DAY)
    store.add_action(DOM, "concentrate: Google indexes 1 of 51", "index:concentrate", "owner", key="index-concentrate", when=DAY)
    out = indexation.run(_ctx(), Site(domain=DOM, wordpress=False))
    acts = {a["key"]: a for a in store.actions()}
    for k in ("index-discovery", "index-concentrate"):
        assert acts[k]["status"] == "done" and "a site-level cause is likely" in acts[k]["evidence"] and "(observed;" in acts[k]["evidence"]
    assert acts["index-site_suppression"]["status"] == "open" and acts["index-site_suppression"]["owner"] == "owner"
    lines = out["post"]["lines"]
    assert lines[0] == "*Do next*" and "Security & Manual actions" in lines[1]
    assert any("SUPPRESSED" in line for line in lines) and len(lines) <= 12
    indexation.run(_ctx(DAY + timedelta(days=7)), Site(domain=DOM, wordpress=False))
    assert sum(1 for a in store.actions() if a["key"] in ("index-discovery", "index-concentrate")) == 2   # never raised again


def test_plantastichaven_shaped_site_is_not_suppressed(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    rows = [{"url": f"https://ok.com/p{i}/", "inspected": "2026-11-30", "verdict": "PASS" if i < 152 else "NEUTRAL",
             "coverage": "Submitted and indexed" if i < 152 else "Crawled - currently not indexed",
             "last_crawl": "2026-11-15" if i < 125 else "2026-09-01"} for i in range(161)]
    sd = SearchData(domain="ok.com", index={norm_url(r["url"]): r for r in rows})
    sup = indexation.suppression(sd.index, sd.index, {})
    assert not sup["suppressed"] and sup["crawl_recency"] == round(125 / 161, 3)


# ---------------- history, recovery signal, canaries ----------------

def test_every_inspection_refresh_adds_a_history_row_and_a_crawl_rise_is_the_recovery_signal(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    _files()
    row = indexation.record_history(DOM, date(2026, 11, 20))
    assert row["suppressed"] and row["source"] == "inspection"
    indexation.record_history(DOM, date(2026, 11, 20))                     # same day: replaced, not added
    assert len(store.read_json(store.data("indexation", "history", f"{DOM}.json"))) == 1
    assert not [a for a in store.actions() if a["key"].startswith("index-crawl")]
    # Google comes back: 20 sitemap URLs crawled in the days before their new inspection
    f = store.data("search", DOM, "gsc_index.csv")
    rows = searchdata._read_csv(f)
    for r in rows[11:31]:
        r.update(inspected="2026-12-02", last_crawl="2026-12-01")
    searchdata._write_csv(f, searchdata.INDEX_FIELDS, rows)
    indexation.record_history(DOM, date(2026, 12, 2))
    hist = store.read_json(store.data("indexation", "history", f"{DOM}.json"))
    assert [h["date"] for h in hist] == ["2026-11-20", "2026-12-02"] and hist[-1]["crawl_recency"] == round(21 / 51, 3)
    sig = indexation.crawl_signal(hist)
    assert sig["direction"] == "resumed" and sig["suppressed"]
    act = next(a for a in store.actions() if a["key"] == "index-crawl_resumed")
    assert act["owner"] == "owner" and "recovery signal" in act["action"]


def test_canaries_are_the_homepage_linked_unknowns_then_fixed_urls_only_while_suppressed(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    _files()
    assert indexation.canary_urls(DOM) == []                                # no history yet: not known to be suppressed
    indexation.record_history(DOM, DAY)
    c = indexation.canary_urls(DOM)
    assert c[:20] == sorted([_u(i) for i in range(10, 30)], key=lambda u: norm_url(u))
    assert len(c) == 40 and len(set(c)) == 40 and indexation.canary_urls(DOM) == c   # fixed from run to run


def _fake_inspect(asked: list):
    def inspect(sess, prop, todo, today, log=print):
        asked.extend(todo)
        return [{"url": u, "inspected": str(today), "verdict": "NEUTRAL", "coverage": "URL is unknown to Google"} for u in todo]
    return inspect


def test_refresh_puts_canaries_first_reinspects_leavers_once_and_labels_them_stale(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    _files()
    indexation.record_history(DOM, date(2026, 11, 27))
    f = store.data("search", DOM, "gsc_index.csv")
    rows = searchdata._read_csv(f) + [{"url": f"https://{DOM}/old/", "inspected": "2026-11-01", "verdict": "NEUTRAL",
                                       "coverage": "Crawled - currently not indexed"}]
    searchdata._write_csv(f, searchdata.INDEX_FIELDS, rows)
    monkeypatch.setattr(searchdata, "gsc_property", lambda sess, site: "sc-domain:sup.com")
    backfill = []
    monkeypatch.setattr(searchdata, "pull_history_16m", lambda sess, prop, domain, today, log=print: backfill.append(domain))
    asked: list[str] = []
    monkeypatch.setattr(searchdata, "inspect_urls", _fake_inspect(asked))
    site = Site(domain=DOM)
    searchdata.refresh_index(site, object(), DAY, log=lambda *a: None)
    canaries = indexation.canary_urls(DOM)
    # inspected 3 days ago, so not due: the canaries are asked anyway, first; the leaver last
    assert asked[:len(canaries)] == canaries and asked[-1] == f"https://{DOM}/old/" and backfill == []   # pull() backfills, after inspection
    assert searchdata.stale_index_keys(DOM) == {f"{DOM}/old"}
    hist = store.read_json(store.data("indexation", "history", f"{DOM}.json"))
    assert hist[-1]["date"] == str(DAY) and hist[-1]["source"] == "inspection"
    asked.clear()
    searchdata.refresh_index(site, object(), DAY, log=lambda *a: None)          # same day: canaries already asked
    assert asked == []
    searchdata.refresh_index(site, object(), DAY + timedelta(days=1), log=lambda *a: None)
    assert asked[:len(canaries)] == canaries and f"https://{DOM}/old/" not in asked   # one re-inspection only
    # triage and the link plan leave the stale row out
    sd = searchdata.load(DOM)
    inv = triage.inventory(site, sd, {}, stale_keys=searchdata.stale_index_keys(DOM))
    assert not any(r["url"].endswith("/old/") for r in inv.values())


def test_a_partial_sitemap_read_labels_nothing_stale(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    known = {"a.com/gone": {"url": "https://a.com/gone/", "inspected": "2026-11-01"}}
    todo, doc = searchdata.index_leavers("a.com", known, {"a.com/x"}, DAY, complete=False)
    assert todo == [] and doc["urls"] == {}
    todo, doc = searchdata.index_leavers("a.com", known, {"a.com/x"}, DAY, complete=True)
    assert todo == ["https://a.com/gone/"]
    searchdata.mark_stale("a.com", doc, known, DAY)
    assert searchdata.stale_index_keys("a.com") == set()                      # not re-inspected yet
    searchdata.mark_stale("a.com", doc, {"a.com/gone": {"inspected": str(DAY)}}, DAY)
    assert searchdata.stale_index_keys("a.com") == {"a.com/gone"}
    todo, doc = searchdata.index_leavers("a.com", known, {"a.com/x", "a.com/gone"}, DAY, complete=True)
    assert doc["urls"] == {}                                                   # back in the sitemap: label dropped


# ---------------- 16-month history and dating the loss ----------------

class _Resp:
    def __init__(self, rows):
        self.rows = rows

    def raise_for_status(self):
        pass

    def json(self):
        return {"rows": self.rows}


class FakeSC:
    def __init__(self):
        self.bodies = []

    def post(self, url, json, timeout):
        self.bodies.append(json)
        if json["dimensions"] == ["date"]:
            return _Resp([{"keys": ["2026-11-02"], "clicks": 2, "impressions": 40, "position": 9.0},
                          {"keys": ["2026-11-03"], "clicks": 1, "impressions": 20, "position": 11.0}])
        return _Resp([{"keys": ["2026-11-02", "https://a.com/x/"], "clicks": 1, "impressions": 10, "position": 4.0},
                      {"keys": ["2026-11-03", "https://a.com/x/"], "clicks": 1, "impressions": 30, "position": 8.0},
                      {"keys": ["2026-11-09", "https://a.com/x/"], "clicks": 0, "impressions": 5, "position": 20.0}])


def test_the_16_month_history_is_read_once_then_monthly(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    sess = FakeSC()
    assert searchdata.pull_history_16m(sess, "sc-domain:a.com", "a.com", DAY, log=lambda *a: None) == "daily+pages"
    body = sess.bodies[0]
    assert body["startDate"] == str(DAY - timedelta(days=searchdata.LAG + searchdata.HISTORY_16M_DAYS - 1))
    f = searchdata.folder("a.com")
    with (f / "gsc_daily_16m.csv").open(encoding="utf-8") as fh:
        assert [r["date"] for r in csv.DictReader(fh)] == ["2026-11-02", "2026-11-03"]
    with (f / "gsc_page_weekly_16m.csv").open(encoding="utf-8") as fh:
        weeks = list(csv.DictReader(fh))
    assert [(w["week_start"], w["impressions"], w["position"]) for w in weeks] == [("2026-11-02", "40", "7.0"), ("2026-11-09", "5", "20.0")]
    assert searchdata.pull_history_16m(sess, "sc-domain:a.com", "a.com", DAY + timedelta(days=10)) == "fresh"
    assert len(sess.bodies) == 2
    assert searchdata.pull_history_16m(sess, "sc-domain:a.com", "a.com", DAY + timedelta(days=31), log=lambda *a: None) == "daily+pages"
    rows, meta = searchdata.daily_16m("a.com")
    assert meta["pulled"] == str(DAY + timedelta(days=31)) and rows[0]["impressions"] == 40


def test_the_drop_week_is_dated_against_the_update_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    start = date(2026, 4, 6)                  # a Monday; 10 weeks at 100 impressions a day, then 10 a day
    days = [start + timedelta(days=i) for i in range(140)]
    searchdata._write_csv(searchdata.folder("a.com") / "gsc_daily_16m.csv", searchdata.DAILY_16M_FIELDS,
                          [{"date": str(d), "clicks": 3 if i < 70 else 0, "impressions": 100 if i < 70 else 10, "position": 9}
                           for i, d in enumerate(days) if i % 9])   # missing days had no impressions
    store.write_json(searchdata.folder("a.com") / "meta.json", {"history_16m": {"start": str(days[0]), "end": str(days[-1])}})
    store.write_json(store.data("google", "updates.json"), {"updates": [
        {"id": "c1", "name": "June 2026 core update", "kind": "core", "state": "complete", "start": "2026-06-17", "end": "2026-07-01"},
        {"id": "s1", "name": "March 2026 spam update", "kind": "spam", "state": "complete", "start": "2026-03-01", "end": "2026-03-10"}]})
    doc = updates.date_loss("a.com", date(2026, 12, 1))
    assert doc["source"] == "gsc_daily_16m.csv" and len(doc["drops"]) == 1
    d = doc["drops"][0]
    assert d["week_start"] == "2026-06-15" and d["updates"] == ["June 2026 core update"] and d["change_pct"] <= -80
    assert d["held"] == ""
    store.write_json(store.data("google", "loss", "a.com.json"), doc)
    assert "June 2026 core update" in indexation._loss_dating("a.com")


# ---------------- doctor ----------------

def test_doctor_sends_a_suppressed_site_to_the_owner_checks(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    ev = {"date": "2026-11-27", "oldest": "2026-11-27", "states": {"URL is unknown to Google": 378}, "indexed": 1, "inspected": 530}
    store.write_json(store.data("indexation", "lost.com.json"),
                     {"suppression": {"suppressed": True, "crawled_30d": 9, "total": 530, "crawl_recency": 0.017}})
    text = doctor.index_loss_text([("lost.com", {"pages": 1, "inspection": ev}), ("other.com", {"pages": 2, "inspection": ev})])
    assert "Google crawled 9 of 530 within 30 days (1.7%)" in text
    assert "Security & Manual actions" in text and "reconsideration request" in text and "Crawl stats" in text
    assert "other.com: agent: link the unindexed URLs" in text
    plain = doctor.index_loss_text([("other.com", {"pages": 2, "inspection": ev})])
    assert "internal-link plan" in plain and "Manual actions" not in plain


# ---------------- links ----------------

def test_a_query_about_another_plant_never_becomes_an_anchor():
    row = {"url": "https://p.com/watering-needs-of-philodendrons/", "title": "How Often to Water a Philodendron (Schedule and Signs)", "h1": ""}
    a = links.anchors_for(row, ["how often to water philodendron", "how often to water rhododendrons", "philodendron watering needs"],
                          [], distinctive=lambda t: t not in {"water", "often", "watering"}, unique=lambda ph: True)
    low = [x.lower() for x in a]
    assert "how often to water philodendron" in low and "philodendron watering needs" in low      # "needs" is in the slug
    assert not any("rhododendron" in x for x in low)
    cold = {"url": "https://p.com/how-cold-can-philodendron-tolerate/", "title": "How Cold Can Philodendron Tolerate?", "h1": ""}
    a = links.anchors_for(cold, ["philodendron cold tolerance", "string of beads cold tolerance"], [],
                          distinctive=lambda t: True, unique=lambda ph: True)
    assert "philodendron cold tolerance" in a and not any("beads" in x for x in a)   # another form of a title word is fine


def _link_site(bing_clicks: bool):
    pages = {"g.com/glycogen-runners": {"url": "https://g.com/glycogen-runners/", "status": 200, "kind": "article", "inlinks": 2,
                                        "title": "Glycogen Storage for Runners", "h1": "", "links": []},
             "g.com/basics": {"url": "https://g.com/basics/", "status": 200, "kind": "article", "inlinks": 2,
                              "title": "Glycogen Storage Basics for Beginners", "h1": "", "links": []},
             "g.com/signs": {"url": "https://g.com/signs/", "status": 200, "kind": "article", "inlinks": 2,
                             "title": "Glycogen Storage Signs in Athletes", "h1": "", "links": []}}
    for i in range(20):
        pages[f"g.com/f{i}"] = {"url": f"https://g.com/f{i}/", "status": 200, "kind": "article", "inlinks": 1,
                                "title": f"Trail shoe review number {i}", "h1": "", "links": []}
    idx = {k: {"url": p["url"], "coverage": "URL is unknown to Google", "verdict": "NEUTRAL"} for k, p in pages.items()}
    sd = SearchData(domain="g.com", index=idx,
                    bing_pages={"g.com/signs": {"url": "https://g.com/signs/", "clicks": 5.0, "impressions": 80.0}} if bing_clicks else {})
    state = {"pages": [{"url": "https://g.com/glycogen-runners/", "bucket": "unknown", "words": 900, "est_clicks": 0.0}]}
    return pages, sd, state


def test_on_a_suppressed_site_links_come_only_from_pages_with_value():
    site = Site(domain="g.com")
    pages, sd, state = _link_site(bing_clicks=True)
    normal = links.plan(site, pages, sd, state, {}, {})
    tgt = next(s for s in normal["suggestions"] if s["target"].endswith("/glycogen-runners/"))
    assert {c["url"] for c in tgt["sources"]} == {"https://g.com/basics/", "https://g.com/signs/"}
    res = links.plan(site, pages, sd, state | {"suppression": {"suppressed": True}}, {}, {})
    tgt = next(s for s in res["suggestions"] if s["target"].endswith("/glycogen-runners/"))
    assert [c["url"] for c in tgt["sources"]] == ["https://g.com/signs/"] and "for Bing and readers" in tgt["reason"]
    pages, sd, state = _link_site(bing_clicks=False)
    res = links.plan(site, pages, sd, state | {"suppression": {"suppressed": True}}, {}, {})
    assert not any(s["target"].endswith("/glycogen-runners/") for s in res["suggestions"]) and res["stopped"] >= 1


# ---------------- WordPress posts outside the sitemap ----------------

def _wp_fetch(calls: list):
    outside = [f"https://w.com/old-{i}/" for i in range(30)]
    inside = [f"https://w.com/p{i}/" for i in range(50)]

    def fetch(url, **kw):
        calls.append(url)
        if "/wp-json/wp/v2/posts" in url:
            page = int(url.rsplit("page=", 1)[1])
            links_ = (inside + outside)[(page - 1) * 100:page * 100]
            return Fetched(url=url, status=200, text=__import__("json").dumps([{"link": u} for u in links_]),
                           headers={"x-wp-totalpages": "1"})
        if url == "https://w.com/":
            body = '<main><a href="https://w.com/old-3/">a</a><a href="https://w.com/old-7/">b</a></main>'
            return Fetched(url=url, status=200, text=f"<html><body>{body}</body></html>", headers={"content-type": "text/html"})
        robots = '<meta name="robots" content="noindex, follow">' if "/old-" in url and url != "https://w.com/old-7/" else ""
        return Fetched(url=url, status=200, text=f"<html><head>{robots}</head><body><main>x</main></body></html>",
                       headers={"content-type": "text/html"})
    return fetch, inside, outside


def test_the_wordpress_inventory_finds_noindexed_posts_outside_the_sitemap(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    calls: list[str] = []
    fetch, inside, outside = _wp_fetch(calls)
    monkeypatch.setattr(indexation, "fetch", fetch)
    monkeypatch.setattr(indexation, "_sleep", lambda s: None)
    sitemap = ["w.com"] + [norm_url(u) for u in inside]
    audit = {"w.com": {"url": "https://w.com/", "status": 200}} | {norm_url(u): {"url": u, "status": 200} for u in inside}
    site = Site(domain="w.com")
    inv = indexation.wp_inventory(site, DAY, {"sitemap_urls": sitemap}, audit, log=lambda *a: None)
    assert (inv["posts"], inv["in_sitemap"], inv["outside"]) == (80, 50, 30) and inv["inlinks_total"] == 2
    assert {s["url"] for s in inv["sample"][:2]} == {"https://w.com/old-3/", "https://w.com/old-7/"}   # most linked first
    assert len(inv["sample"]) == indexation.INVENTORY_SAMPLE
    n = len(calls)
    assert indexation.wp_inventory(site, DAY + timedelta(days=3), {"sitemap_urls": sitemap}, audit) is not None and len(calls) == n  # cached
    f = indexation.noindex_finding(inv)
    assert f["key"] == "noindex_live" and f["owner"] == "owner" and "30 of 80 published posts" in f["action"]
    assert "19 of 20 sampled answer noindex" in f["action"] and "/old-3/ (1)" in f["action"]
    nl = links.noindex_links(inv)
    assert [x["target"] for x in nl] == ["https://w.com/old-3/"] and nl[0]["linked_from"] == ["https://w.com/"]
    # triage: owner-review groups, report only
    audit["w.com/old-twin"] = {"url": "https://w.com/old-3/", "status": 200}   # unused: twins come from sitemap pages
    sd = SearchData(domain="w.com", bing_pages={"w.com/old-12": {"url": "https://w.com/old-12/", "clicks": 3.0, "impressions": 9.0}})
    g = triage.noindex_groups(sd, audit, inv, set(sitemap))
    lift = {u["url"] for u in g["groups"]["lift_noindex"]["urls"]}
    assert "https://w.com/old-12/" in lift and g["groups"]["gone_410"]["count"] + g["groups"]["merge_301"]["count"] + len(lift) == 30
    keys = triage.current_keys([], 0, g)["triage"]
    assert "triage-noindex-lift_noindex" in keys and "triage-noindex-gone_410" in keys


def test_small_or_non_wordpress_sites_are_never_asked_for_their_post_list(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(indexation, "publish", lambda ctx, module, site, lines: {"lines": lines})
    monkeypatch.setattr(indexation, "fetch", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no fetch")))
    _files(n=20)                                   # 21 sitemap URLs: under SUPPRESS_MIN_TOTAL
    indexation.run(_ctx(), Site(domain=DOM, wordpress=True))
    _files()
    indexation.run(_ctx(), Site(domain=DOM, wordpress=False))


def test_near_duplicate_slugs_need_the_same_topic_words():
    audit = {"w.com/best-vitamin-e-supplements": {"url": "https://w.com/best-vitamin-e-supplements/", "status": 200},
             "w.com/review/apple-watch-series-12": {"url": "https://w.com/review/apple-watch-series-12/", "status": 200}}
    inv = {"status": "measured", "checked": str(DAY), "posts": 12, "outside": 10,
           "outside_urls": [{"url": "https://w.com/best-vitamin-k2-supplements-of-2024/", "inlinks": 0},
                            {"url": "https://w.com/review/apple-watch-series-10/", "inlinks": 0}]
           + [{"url": f"https://w.com/legacy-{i}/", "inlinks": 0} for i in range(8)], "sample": []}
    g = triage.noindex_groups(SearchData(domain="w.com"), audit, inv, set(audit))
    merged = {u["url"]: u["into"] for u in g["groups"]["merge_301"]["urls"]}
    assert merged == {"https://w.com/review/apple-watch-series-10/": "https://w.com/review/apple-watch-series-12/"}


# ---------------- Bing ----------------

def test_bing_names_redirect_patterns_with_what_they_answer_live_now():
    issues = [{"url": f"https://b.com/old-thing-{i}", "http_code": "301", "issues": "redirect_301"} for i in range(9)]
    issues += [{"url": "http://b.com/", "http_code": "301", "issues": "redirect_301"}]
    asked = []

    def checker(urls):
        asked.extend(urls)
        return {u: (404 if "old-thing" in u else 301) for u in urls}
    pats = bing.redirect_patterns(issues, "b.com", checker)
    top = pats[0]
    assert top["pattern"] == "top-level pages" and top["urls"] == 9 and top["checked"] == 5 and top["live"] == {"404": 5}
    assert len(asked) == 6                                           # at most 5 per pattern
    assert bing._pattern_text(top) == "top-level pages (9) no longer redirect: 5 re-checked live answer 404 ×5"
    assert "still redirect" in bing._pattern_text(pats[1])
    assert "not re-checked" in bing._pattern_text(bing.redirect_patterns(issues, "b.com", None)[0])


def test_bing_in_index_trend_reads_running_counts_as_points():
    crawl = [{"date": str(date(2026, 8, 1) + timedelta(days=i)), "in_index": str(1000 + 10 * i)} for i in range(120)]
    tr = bing.in_index_trend(crawl)
    assert len(tr) == bing.TREND_WEEKS and tr[-1] == {"date": crawl[-1]["date"], "in_index": 1000 + 10 * 119}
    assert all(a["date"] < b["date"] for a, b in zip(tr, tr[1:]))
    assert tr[-2]["in_index"] == 1000 + 10 * 112                     # a week earlier's level, never a sum
