"""v8: internal-link throughput (links.py plans against the fixer's corpus cache, more room on low-share sites), the
index and crawl reads and Bing weeks in impact.py, and Bing's weekly page buckets. No network."""
from __future__ import annotations

import csv
import random
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from aeo import bingapi, corpus as wpcorpus, store
from aeo.config import Config, Site, norm_url
from aeo.modules import Ctx, fixer, impact, links
from aeo.searchdata import SearchData


@pytest.fixture(autouse=True)
def _siblings_read(monkeypatch):
    """v21 review: what-works judges only when the sibling engines' saves were read; here they were, and hold none."""
    monkeypatch.setattr(impact, "sibling_edits", lambda domain: {})


DAY = date(2026, 12, 10)
D = "g.com"


def _u(p: str) -> str:
    return f"https://{D}/{p}/"


def _entry(pid: int, path: str, paras: list[str], title: str, links_: list[dict] | None = None, related: bool | None = None):
    post = {"kind": "posts", "id": pid, "link": _u(path), "modified": "2026-12-01", "title": title}
    e = fixer.corpus_entry(post, {"paras": paras, "links": links_ or []})
    if related is not None:
        e["related"] = related
    return e


def _site_rows(targets: dict[str, str]):
    pages = {norm_url(_u(p)): {"url": _u(p), "status": 200, "kind": "article", "inlinks": 2, "title": t, "h1": "",
                               "links": [], "words": 900} for p, t in targets.items()}
    for i in range(12):
        pages[norm_url(_u(f"f{i}"))] = {"url": _u(f"f{i}"), "status": 200, "kind": "article", "inlinks": 1,
                                        "title": f"Trail shoe review number {i}", "h1": "", "links": [], "words": 900}
    idx = {k: {"url": p["url"], "coverage": "URL is unknown to Google", "verdict": "NEUTRAL"} for k, p in pages.items()}
    state = {"pages": [{"url": _u(p), "bucket": "unknown", "words": 900, "est_clicks": 1.0} for p in targets]}
    return pages, SearchData(domain=D, index=idx), state


ZOO = "Herds of zebras graze while a quokka colony shelters in thick scrub; field notes map the habitat for visitors."
FILLER = "Trail running shoes need grip, cushioning and a secure fit over rocky ground in the wet season."


def test_only_targets_a_post_can_carry_are_planned_anchor_first_then_related():
    pages, sd, state = _site_rows({"glycogen-runners": "Glycogen Storage for Runners",
                                   "zebra-quokka": "Zebra Quokka Habitat Guide",
                                   "nowhere": "Platypus Venom Spurs Explained"})
    corpus = {
        norm_url(_u("src1")): _entry(1, "src1", [f"Most athletes ignore glycogen storage for runners until race day. {FILLER}"], "Race Fuel"),
        norm_url(_u("src2")): _entry(2, "src2", [ZOO], "Animal Notes"),
        norm_url(_u("src3")): _entry(3, "src3", [ZOO], "More Animal Notes", related=False),
        norm_url(_u("zebra-quokka")): _entry(4, "zebra-quokka", [ZOO], "Zebra Quokka Habitat Guide"),
    }
    for i in range(12):
        corpus[norm_url(_u(f"f{i}"))] = _entry(10 + i, f"f{i}", [FILLER], f"Trail shoe review number {i}")
    res = links.plan(Site(domain=D), pages, sd, state, {}, {}, corpus=corpus)
    by = {s["target"]: s for s in res["suggestions"]}
    assert by[_u("glycogen-runners")]["how"] == "anchor" and by[_u("glycogen-runners")]["sources"][0]["url"] == _u("src1")
    z = by[_u("zebra-quokka")]       # no post holds its name, src2 is on its topic (src3 has no spot for the line)
    assert z["how"] == "related" and [c["url"] for c in z["sources"]] == [_u("src2")]
    assert _u("nowhere") not in by and res["no_anchor"] >= 1 and res["checked"] >= 3
    assert [s["how"] for s in res["suggestions"]] == sorted((s["how"] for s in res["suggestions"]), key=lambda h: h != "anchor")


def test_related_fallback_skips_posts_without_a_spot_or_with_a_related_line(monkeypatch):
    monkeypatch.setattr(fixer, "RELATED_MIN", 0.0)
    corpus = {norm_url(_u("a")): _entry(1, "a", ["Pasta rice oats carbohydrate race week fuel plan for marathon runners."], "A", related=False),
              norm_url(_u("b")): _entry(2, "b", ["Pasta rice oats carbohydrate race week fuel plan for marathon runners."], "B"),
              norm_url(_u("t")): _entry(3, "t", ["Pasta rice oats carbohydrate race week."], "Carb Loading Timeline")}
    check = links.CorpusCheck(corpus, {norm_url(_u("b"))})
    assert check.check(_u("t"), "Carb Loading Timeline", ["Zebra Unicorn"]) == ("", [])        # a has no spot, b had one
    check = links.CorpusCheck(corpus, set())
    how, found = check.check(_u("t"), "Carb Loading Timeline", ["Zebra Unicorn"])
    assert how == "related" and found[0][0] == norm_url(_u("b"))
    assert check.check(_u("t"), "Carb Loading Timeline", ["Zebra Unicorn"]) == ("", [])        # one per post, ever


def test_a_post_with_three_engine_links_or_a_link_to_the_target_carries_nothing():
    eng = [{"href": _u(f"x{i}"), "cls": fixer.LINK_MARK} for i in range(3)]
    corpus = {norm_url(_u("full")): _entry(1, "full", ["Read about glycogen storage for runners here and there."], "Full", eng),
              norm_url(_u("has")): _entry(2, "has", ["Read about glycogen storage for runners here and there."], "Has",
                                          [{"href": _u("t")}]),
              norm_url(_u("ok")): _entry(3, "ok", ["Read about glycogen storage for runners here and there."], "Ok")}
    check = links.CorpusCheck(corpus, set())
    how, found = check.check(_u("t"), "Glycogen Storage for Runners", ["glycogen storage for runners"])
    assert how == "anchor" and [k for k, _ in found] == [norm_url(_u("ok"))]
    for _ in range(2):          # room: three engine links per post, the plan counts the ones it gives
        assert check.check(_u("t"), "", ["glycogen storage for runners"])[0] == "anchor"
    assert check.check(_u("t"), "", ["glycogen storage for runners"])[0] == ""


def test_low_share_sites_plan_more_targets_and_every_indexable_sitemap_article(monkeypatch):
    pages, sd, state = _site_rows({"glycogen-runners": "Glycogen Storage for Runners"})
    pages[norm_url(_u("thin"))] = {**pages[norm_url(_u("f0"))], "url": _u("thin"), "title": "Thin Page About Socks",
                                   "issues": [{"code": "thin"}]}
    pages[norm_url(_u("noidx"))] = {**pages[norm_url(_u("f0"))], "url": _u("noidx"), "title": "Hidden Page About Laces",
                                    "issues": [{"code": "noindex"}]}
    res = links.plan(Site(domain=D), pages, sd, state, {}, {}, share=0.3)
    assert res["low_share"] and res["expanded"] == 12 and res["targets"] == 13           # f0..f11, not thin or noindex
    corpus = {k: _entry(i, urlpath(r["url"]), [f"See {r['title'].lower()} for details. {FILLER}"], r["title"])
              for i, (k, r) in enumerate(pages.items())}
    corpus[norm_url(_u("hub"))] = _entry(999, "hub", [f"See {r['title'].lower()} today." for r in pages.values()], "Hub")
    monkeypatch.setattr(links, "MAX_TARGETS_LOW_SHARE", 5)
    res = links.plan(Site(domain=D), pages, sd, state, {}, {}, corpus=corpus, share=0.3)
    assert res["cap"] == 5 and len(res["suggestions"]) <= 5
    assert links.plan(Site(domain=D), pages, sd, state, {}, {}, corpus=corpus, share=0.7)["cap"] == links.MAX_TARGETS


def urlpath(u: str) -> str:
    return u.split(f"{D}/", 1)[1].strip("/")


def test_site_corpus_reads_the_cache_leaves_shared_addresses_out_and_ignores_an_old_one(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    assert links.site_corpus(D) is None
    entry = lambda pid, path, rel=True: {"kind": "posts", "id": pid, "link": _u(path), "title": "T", "paras": ["x y z"],  # noqa: E731
                                         "links": [], "related": rel}
    now = datetime(2026, 12, 9, tzinfo=timezone.utc).isoformat()
    wpcorpus.save(D, {"version": wpcorpus.VERSION, "domain": D, "synced": now,
                      "posts": {"posts:1": entry(1, "a", False), "posts:2": entry(2, "dup"), "posts:3": entry(3, "dup"),
                                "posts:4": entry(4, "about-us"), "posts:5": entry(5, "rej")}})
    got = links.site_corpus(D, exclude={norm_url(_u("rej"))}, today=DAY)
    assert set(got) == {norm_url(_u("a"))} and got[norm_url(_u("a"))]["related"] is False
    assert links.site_corpus(D, today=DAY + timedelta(days=links.CORPUS_MAX_AGE_DAYS + 2)) is None


def test_post_summary_says_whether_a_related_line_fits():
    long_p = "<p>This paragraph has more than eight words about snake plant watering.</p>"
    assert fixer.post_summary(long_p, _u("p"))["related"] is True
    assert fixer.post_summary(f'<div class="wrap">{long_p}</div>', _u("p"))["related"] is False


def test_link_budget_and_the_fixer_plan_follow_the_index_share(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = Site(domain=D)
    store.write_json(store.data("indexation", f"{D}.json"), {"rate": 0.2, "total": 100})
    assert fixer.link_budget(site) == (fixer.MAX_LINKS_PER_RUN_LOW_SHARE, fixer.RELATED_PER_DAY_LOW_SHARE)
    store.write_json(store.data("links", f"{D}.json"),
                     {"suggestions": [{"target": _u(f"t{i}"), "anchors": [f"a {i}"], "sources": []} for i in range(30)]})
    ctx = SimpleNamespace(day=DAY)
    assert len(fixer.plan(ctx, site, ["internal_links"])) == fixer.MAX_LINKS_PER_RUN_LOW_SHARE
    store.write_json(store.data("indexation", f"{D}.json"), {"rate": 0.8, "total": 100})
    assert fixer.link_budget(site) == (fixer.MAX_LINKS_PER_RUN, fixer.RELATED_PER_DAY)
    assert len(fixer.plan(ctx, site, ["internal_links"])) == fixer.MAX_LINKS_PER_RUN


def test_pages_prune_noindexes_or_a_merge_folds_away_are_never_link_targets(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("prune", f"{D}.json"), [
        {"id": 1, "url": _u("f1"), "result": "noindexed"}, {"id": 2, "url": _u("f2"), "result": "noindexed"},
        {"id": 3, "url": _u("f2"), "result": "reverted"}])
    store.write_json(store.data("consolidate", f"{D}.json"), [{"id": 1, "url": _u("f3"), "result": "merged"},
                                                               {"id": 2, "url": _u("f4"), "result": "unmerged"}])
    store.write_json(store.data("consolidate", "plans", f"{D}.json"), {"merges": [{"weak": _u("f5"), "strong": _u("f6")}]})
    held = links.prune_held(D) | links.merge_held(D)
    assert held == {norm_url(_u(p)) for p in ("f1", "f3", "f5")}
    pages, sd, state = _site_rows({"glycogen-runners": "Glycogen Storage for Runners"})
    res = links.plan(Site(domain=D), pages, sd, state, {}, {}, share=0.3, held=held)
    got = {norm_url(t["target"]) for t in res["suggestions"]} if res.get("suggestions") else set()
    assert not got & held and res["held_back"] == 3
    store.write_json(store.data("links", f"{D}.json"),
                     {"suggestions": [{"target": _u(p), "anchors": [f"a {p}"], "sources": []} for p in ("f1", "f2", "f3")]})
    jobs = fixer.plan(SimpleNamespace(day=DAY), Site(domain=D), ["internal_links"])
    assert [j["target"] for j in jobs] == [_u("f2")]


# ---------------- impact: inspection log, index and crawl reads, Bing weeks ----------------

def _csv(p, fields, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


INDEX_FIELDS = ["url", "inspected", "verdict", "coverage", "last_crawl"]


def test_inspection_log_adds_an_entry_only_when_the_state_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    f = tmp_path / "data" / "search" / D / "gsc_index.csv"
    row = lambda ins, cov, lc, v="NEUTRAL": {"url": _u("a"), "inspected": ins, "verdict": v, "coverage": cov, "last_crawl": lc}  # noqa: E731
    _csv(f, INDEX_FIELDS, [row("2026-11-01", "URL is unknown to Google", "")])
    impact.inspection_log(D)
    _csv(f, INDEX_FIELDS, [row("2026-11-08", "URL is unknown to Google", "")])
    impact.inspection_log(D)
    _csv(f, INDEX_FIELDS, [row("2026-11-20", "Submitted and indexed", "2026-11-15", "PASS"),
                           {**row("2026-11-02", "URL is unknown to Google", ""), "url": f"http://{D}/a/"}])   # older variant row
    log = impact.inspection_log(D)
    rows = log[norm_url(_u("a"))]
    assert rows == [["2026-11-01", "2026-11-08", "unknown", ""], ["2026-11-20", "2026-11-20", "indexed", "2026-11-15"]]
    assert impact.state_at(rows, date(2026, 11, 5)) == ("unknown", "")
    assert impact.state_at(rows, date(2026, 11, 10)) is None                  # crawled 11-15, between the inspections
    assert impact.state_at(rows, date(2026, 11, 16)) == ("indexed", "2026-11-15")   # no crawl between 11-16 and 11-20
    assert impact.state_at(rows, date(2026, 11, 21)) is None                  # after the newest inspection
    assert impact.seen_before(rows, date(2026, 11, 18)) == ("unknown", "")    # pre-change information only
    assert impact.seen_before(rows, date(2026, 10, 1)) is None


CHANGE = date(2026, 9, 2)


def _works(tmp_path, monkeypatch, crawled_treated=True):
    """25 treated pages (changed in 5 weeks) whose clicks fall 40% and 60 unchanged ones; the inspection log says the
    treated pages were crawled within 14 days of their change (or not) and the unchanged ones were not."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    rnd = random.Random(3)
    weeks = [date(2026, 5, 4) + timedelta(days=7 * k) for k in range(30)]
    rows, changes, log = [], [], {}
    for i in range(85):
        url = _u(f"p{i}")
        base = rnd.uniform(20, 200)
        changed = CHANGE + timedelta(days=7 * (i % 5))
        for w in weeks:
            mult = 0.6 if i < 25 and w >= changed + timedelta(days=7) else 1.0
            c = max(0, round(base * mult * rnd.uniform(0.85, 1.15)))
            rows.append({"page": url, "week_start": str(w), "clicks": c, "impressions": c * 20, "position": 8})
        before = [str(CHANGE - timedelta(days=20)), str(CHANGE - timedelta(days=20)), "unknown", ""]
        if i < 25:
            changes.append({"date": str(changed), "url": url, "type": "fix:internal_links", "source": "fixer"})
            after = [str(changed + timedelta(days=10)), str(changed + timedelta(days=30)), "crawled",
                     str(changed + timedelta(days=5)) if crawled_treated else ""]
            log[norm_url(url)] = [before, after] if crawled_treated else [[before[0], after[1], "unknown", ""]]
        else:
            log[norm_url(url)] = [[before[0], "2026-11-29", "unknown", ""]]
    f = tmp_path / "data" / "search" / D
    _csv(f / "gsc_page_weekly_16m.csv", ["page", "week_start", "clicks", "impressions", "position"], rows)
    store.write_json(f / "meta.json", {"history_16m": {"start": "2026-05-04", "end": "2026-11-29", "page_weeks": True}})
    site = Site(domain=D, name="G", auto_fix=["internal_links"])
    ctx = Ctx(cfg=Config(sites=[site], owner="owner"), day=DAY, drafter=None, log=lambda *a: None, deliver=False)
    return ctx, site, changes, log


def test_index_read_compares_crawl_with_matched_unchanged_pages_and_a_crawl_gain_never_holds_a_switch_off(tmp_path, monkeypatch):
    ctx, site, changes, log = _works(tmp_path, monkeypatch)
    works = impact.what_works(ctx, site, changes, log)
    row = works["internal_links"]
    assert row["verdict"] == "hurts" and row["primary"] == "clicks" and row["why"].startswith("Google clicks est. ")
    crawl = row["index"]["crawl"]
    assert crawl["n"] == 25 and crawl["clusters"] == 5 and crawl["effect_pp"] == 100.0 and crawl["verdict"] == "helps"
    assert row["index"]["index"]["verdict"] == "not enough data" or row["index"]["index"]["effect_pp"] == 0.0
    earlier = {k: [impact.history_entry(v, DAY - timedelta(days=7))] for k, v in works.items()}
    # more crawling is what any edit does (lastmod moves): it is no evidence for the kind against a confirmed loss
    assert len(impact.switch_off(ctx, site, works, history=earlier)) == 1


def test_without_crawl_evidence_the_clicks_rule_alone_still_switches_off(tmp_path, monkeypatch):
    ctx, site, changes, log = _works(tmp_path, monkeypatch, crawled_treated=False)
    works = impact.what_works(ctx, site, changes, log)
    assert works["internal_links"]["index"]["crawl"]["verdict"] == "no effect" or \
        works["internal_links"]["index"]["crawl"]["effect_pp"] == 0.0
    earlier = {k: [impact.history_entry(v, DAY - timedelta(days=7))] for k, v in works.items()}
    assert len(impact.switch_off(ctx, site, works, history=earlier)) == 1


def test_an_index_read_waits_for_the_log_and_needs_controls():
    d = date(2026, 11, 1)
    u = {"kind": "internal_links", "key": "g.com/a", "date": d}
    log = {"g.com/a": [["2026-10-20", "2026-11-10", "unknown", ""]]}
    assert impact.index_read(u, log, {}, ["g.com/a"]) == "window"            # the log ends before d + 14
    log["g.com/a"] = [["2026-10-20", "2026-11-20", "unknown", ""]]
    assert impact.index_read(u, log, {}, ["g.com/a"]) == "control"
    for i in range(5):
        log[f"g.com/c{i}"] = [["2026-10-20", "2026-11-20", "unknown", ""]]
    touched = {"g.com/c0": [(date(2026, 11, 3), "meta_trim")]}               # changed in the span: not a control
    assert impact.index_read(u, log, touched, sorted(log)) == "control"
    log["g.com/c5"] = [["2026-10-20", "2026-11-20", "unknown", ""]]
    r = impact.index_read(u, log, touched, sorted(log))
    assert r["controls"] == 5 and r["crawl"] == 0 and r["index"] == 0 and r["before"] == "not indexed"


def test_bing_weeks_key_a_bucket_by_the_monday_of_its_last_day_and_can_be_primary(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    f = tmp_path / "data" / "search" / D
    # a bucket dated Sun 2026-11-22 covers Sun 11-15 .. Sat 11-21: week_start 11-15, keyed by Monday 11-16
    _csv(f / "bing_page_weekly.csv", ["page", "week_start", "clicks", "impressions"],
         [{"page": _u("a"), "week_start": "2026-11-15", "clicks": 3, "impressions": 40}])
    series, covered = impact.bing_weeks(D)
    assert covered == {date(2026, 11, 16)} and series[norm_url(_u("a"))] == {date(2026, 11, 16): [3.0, 40.0]}
    assert impact.PRIMARY_ORDER == ("clicks", "bing_clicks") and "bing_clicks" in impact.METRICS


def test_pull_site_writes_bing_weekly_page_buckets(tmp_path):
    ms = lambda d: f"/Date({int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)})/"  # noqa: E731

    class Fake:
        def get(self, method, **kw):
            if method == "GetPageStats":
                return [{"Date": ms(date(2026, 11, 22)), "Query": _u("a"), "Clicks": 2, "Impressions": 30, "AvgImpressionPosition": 4},
                        {"Date": ms(date(2026, 11, 29)), "Query": _u("a"), "Clicks": 0, "Impressions": 0, "AvgImpressionPosition": -1},
                        {"Date": ms(date(2026, 11, 29)), "Query": _u("b"), "Clicks": 1, "Impressions": 9, "AvgImpressionPosition": 6}]
            return []
    bingapi.pull_site(Fake(), Site(domain=D), _u("").rstrip("/") + "/", tmp_path, DAY, log=lambda *a: None)
    with (tmp_path / "bing_page_weekly.csv").open(encoding="utf-8") as fh:
        got = list(csv.DictReader(fh))
    assert got == [{"page": _u("a"), "week_start": "2026-11-15", "clicks": "2", "impressions": "30"},
                   {"page": _u("b"), "week_start": "2026-11-22", "clicks": "1", "impressions": "9"}]


# ---------------- review fixes: switch-off rules, unreadable index reads, Related waits, the corpus check's speed ----------------

def _ctx(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = Site(domain=D, name="G", auto_fix=["internal_links"])
    return Ctx(cfg=Config(sites=[site], owner="owner"), day=DAY, drafter=None, log=lambda *a: None, deliver=False), site


def _hurt_row(primary: str, n: int, imp_ci95=(-0.1, 0.2), bimp_ci95=None) -> dict:
    p = {"n": n, "clusters": 5, "effect": -0.5, "ci95": [-0.7, -0.3], "ci99": [-0.8, -0.2], "effect_pct": -0.39,
         "ci95_pct": [-0.5, -0.26]}
    row = {"units": n, "verdict": "hurts", "primary": primary, primary: p, "why": f"{primary} est. -39%",
           "impressions": {"n": 40, "clusters": 5, "ci95": list(imp_ci95)}, "halves": [-0.6, -0.4]}
    if bimp_ci95:
        row["bing_impressions"] = {"n": n, "clusters": 5, "ci95": list(bimp_ci95)}
    return row


def test_a_switch_off_is_confirmed_only_by_an_earlier_hurts_on_the_same_metric(tmp_path, monkeypatch):
    ctx, site = _ctx(tmp_path, monkeypatch)
    earlier = impact.history_entry(_hurt_row("impressions", 30), DAY - timedelta(days=7))
    assert earlier["primary"] == "impressions"
    works = {"internal_links": _hurt_row("bing_clicks", 31)}
    assert impact.switch_off(ctx, site, works, history={"internal_links": [earlier]}) == []
    assert works["internal_links"]["switch"].startswith("kept on: switched off only when a measurement on Bing clicks")
    old = {k: v for k, v in impact.history_entry(_hurt_row("bing_clicks", 30), DAY - timedelta(days=7)).items()
           if k != "primary"}                                            # an entry from before v8: never counts
    assert impact.switch_off(ctx, site, {"internal_links": _hurt_row("bing_clicks", 31)}, history={"internal_links": [old]}) == []
    same = impact.history_entry(_hurt_row("bing_clicks", 30), DAY - timedelta(days=7))
    assert len(impact.switch_off(ctx, site, {"internal_links": _hurt_row("bing_clicks", 31)},
                                 history={"internal_links": [same]})) == 1


def test_a_bing_clicks_loss_is_checked_against_bing_impressions(tmp_path, monkeypatch):
    ctx, site = _ctx(tmp_path, monkeypatch)
    earlier = impact.history_entry(_hurt_row("bing_clicks", 25), DAY - timedelta(days=7))
    works = {"internal_links": _hurt_row("bing_clicks", 31, imp_ci95=(-0.1, 0.2), bimp_ci95=(0.2, 0.6))}
    assert impact.switch_off(ctx, site, works, history={"internal_links": [earlier]}) == []
    assert works["internal_links"]["switch"].startswith("kept on: the loss is not certain enough")


def test_only_an_index_gain_holds_a_confirmed_loss_a_crawl_gain_does_not(tmp_path, monkeypatch):
    ctx, site = _ctx(tmp_path, monkeypatch)
    earlier = impact.history_entry(_hurt_row("clicks", 25), DAY - timedelta(days=7))
    row = _hurt_row("clicks", 31)
    row["index"] = {"crawl": {"verdict": "helps", "n": 25}, "index": {"verdict": "not enough data", "n": 3}}
    assert len(impact.switch_off(ctx, site, {"internal_links": row}, history={"internal_links": [earlier]})) == 1
    ctx, site = _ctx(tmp_path / "b", monkeypatch)
    row = _hurt_row("clicks", 31)
    row["index"] = {"crawl": {"verdict": "no effect", "n": 25}, "index": {"verdict": "helps", "n": 22, "effect_pp": 18.0}}
    assert impact.switch_off(ctx, site, {"internal_links": row}, history={"internal_links": [earlier]}) == []
    assert row["switch"].startswith("kept on: Google indexes the changed pages") and "est. +18.0 pts" in row["switch"]


def test_the_verdict_metric_passes_over_one_with_too_few_change_weeks():
    row = {"clicks": {"n": 25, "clusters": 2}, "bing_clicks": {"n": 22, "clusters": 4}}
    assert impact.pick_primary(row) == "bing_clicks"
    assert impact.pick_primary({"clicks": {"n": 25, "clusters": 2}}) == "impressions"
    assert impact.pick_primary({"clicks": {"n": 25, "clusters": 3}}) == "clicks"


def test_an_index_read_the_log_has_passed_but_cannot_tell_is_unreadable_not_waiting(monkeypatch):
    monkeypatch.setattr(impact.updates, "overlaps", lambda a, b: False)
    d = date(2026, 11, 2)
    u = {"kind": "internal_links", "key": "g.com/a", "url": "https://g.com/a/", "date": d}
    # crawled 11-05 (inside the window) and again 11-20, before the inspection of 11-23: the state on 11-16 is unknown
    log = {"g.com/a": [["2026-10-26", "2026-10-26", "unknown", ""], ["2026-11-23", "2026-11-23", "crawled", "2026-11-20"]]}
    for i in range(5):
        log[f"g.com/c{i}"] = [["2026-10-26", "2026-11-23", "unknown", ""]]
    assert impact.index_read(u, log, {}, sorted(log)) == "unreadable"
    out = impact.index_verdicts([u], log, {}, False, DAY)
    assert out["unreadable"] == 1 and out["waiting"] == 0
    log["g.com/a"] = [["2026-10-26", "2026-11-10", "unknown", ""]]            # the log has not reached 11-16 yet
    assert impact.index_read(u, log, {}, sorted(log)) == "window"


def test_the_daily_pull_feeds_the_inspection_log(tmp_path, monkeypatch):
    from aeo import searchdata
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(searchdata, "google_info", lambda: None)
    monkeypatch.delenv("BING_API_KEY", raising=False)
    site = Site(domain=D)
    cfg = Config(sites=[site], owner="owner")
    f = tmp_path / "data" / "search" / D / "gsc_index.csv"
    row = lambda ins, lc: {"url": _u("a"), "inspected": ins, "verdict": "NEUTRAL",  # noqa: E731
                           "coverage": "Crawled - currently not indexed", "last_crawl": lc}
    _csv(f, INDEX_FIELDS, [row("2026-11-05", "2026-11-04")])     # a Thursday inspection, replaced before Monday
    searchdata.pull(cfg, [site], date(2026, 11, 5), log=lambda *a: None)
    _csv(f, INDEX_FIELDS, [row("2026-11-14", "2026-11-12")])
    searchdata.pull(cfg, [site], date(2026, 11, 14), log=lambda *a: None)
    log = store.read_json(store.data("impact", "inspections", f"{D}.json"), {})
    assert [r[0] for r in log[norm_url(_u("a"))]] == ["2026-11-05", "2026-11-14"]


def test_an_index_read_leaves_out_a_page_with_another_kind_of_change_in_its_span(monkeypatch):
    monkeypatch.setattr(impact.updates, "overlaps", lambda a, b: False)
    d = date(2026, 11, 2)
    u = {"kind": "internal_links", "key": "g.com/a", "url": "https://g.com/a/", "date": d}
    log = {"g.com/a": [["2026-10-20", "2026-10-20", "unknown", ""], ["2026-11-25", "2026-11-25", "crawled", "2026-11-04"]]}
    for i in range(5):
        log[f"g.com/c{i}"] = [["2026-10-20", "2026-11-25", "unknown", ""]]
    touched = {"g.com/a": [(d, "internal_links"), (d + timedelta(days=1), "meta_trim")]}
    out = impact.index_verdicts([u], log, touched, False, DAY)
    assert out["crawl"]["n"] == 0 and out["mixed"] == 1
    out = impact.index_verdicts([u], log, {"g.com/a": [(d, "internal_links")]}, False, DAY)
    assert out["crawl"]["n"] == 1 and out["crawl"]["effect_pp"] == 100.0 and out["mixed"] == 0


def test_a_related_only_job_past_the_day_budget_is_deferred_not_parked():
    corpus = {norm_url(_u("src")): _entry(1, "src", [ZOO], "Animal Notes"),
              norm_url(_u("t")): _entry(2, "t", [ZOO], "Zebra Quokka Habitat Guide")}
    for i in range(8):
        corpus[norm_url(_u(f"f{i}"))] = _entry(10 + i, f"f{i}", [FILLER], f"Shoe {i}")
    job = {"target": _u("t"), "anchors": ["zebra quokka habitat"], "sources": [_u("src")], "context": {}}
    b = SimpleNamespace(closed=set(), has=lambda *a: False, hold=lambda *a: "", can_open=lambda *a: True)
    rec = fixer.link_job(SimpleNamespace(day=DAY), Site(domain=D), job, corpus, None, b, fixer.Relevance(corpus),
                         {"left": 0, "used": set()})
    assert rec["result"] == "deferred" and rec["detail"].startswith("waiting: today's Related lines are used up (/src/")
    b.can_open = lambda *a: False
    rec = fixer.link_job(SimpleNamespace(day=DAY), Site(domain=D), job, corpus, None, b, fixer.Relevance(corpus),
                         {"left": 2, "used": set()})
    assert rec["result"] == "deferred" and "non_substantive_daily_cap" in rec["detail"]


def test_the_corpus_check_scores_only_posts_that_can_reach_the_floor_and_scores_them_exactly():
    rnd = random.Random(5)
    words = [f"w{i}x" for i in range(400)]
    corpus = {norm_url(_u(f"p{i}")): _entry(i, f"p{i}", [" ".join(rnd.choices(words, k=60)) for _ in range(4)], f"P {i}")
              for i in range(80)}
    check = links.CorpusCheck(corpus, set())
    tk = norm_url(_u("p0"))
    tvec = check.rel.target(tk, corpus[tk], "P 0", ["w1x w2x"])
    brute = {k: check.rel.source(k, tvec) for k in corpus if k != tk}
    ranked = sorted(brute.values(), reverse=True)
    for i in (0, 3, 20, 60):          # floors between neighbouring scores: a few posts, some, most
        floor = (ranked[i] + ranked[i + 1]) / 2
        got = check._above(tvec, set(brute), floor)
        assert set(got) == {k for k, v in brute.items() if v >= floor} and len(got) == i + 1
        assert all(abs(got[k] - brute[k]) < 1e-9 for k in got)
    assert check._above(tvec, set(brute), ranked[0] + 0.01) == {}
