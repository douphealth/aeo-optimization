"""Engine v17 (docs/engine-contracts.md C26): the execution model and its handlers, the safety fixes to v16's bloat
analyzer and cache purge, the autonomy split, the helper status. No network: every fetch is stubbed."""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from aeo import execution, priority, site as site_mod, store
from aeo.config import Config, Site, load
from aeo.http import Fetched
from aeo.modules import Ctx, execute, updates

D = "a.com"
P = "https://a.com"
SITE = Site(domain=D, name="A Site", brand_names=["A Site"])
DAY = date(2026, 12, 10)
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, *a, **k: (False, ""))
    monkeypatch.delenv("WP_AUTH_A_COM", raising=False)
    return tmp_path


def cfg(auto=()) -> Config:
    return Config(sites=[SITE], owner="owner", auto_fix=list(auto))


def ctx() -> Ctx:
    return Ctx(cfg=cfg(), day=DAY, drafter=None, log=lambda *a: None)


def page(status=200, html="<html><head><title>T</title></head><body><h1>T</h1><p>x</p></body></html>", final="", headers=None):
    def make(url, *a, **k):
        return Fetched(url=url, status=status, final_url=final or url, text=html,
                       headers=headers or {"content-type": "text/html"}, bytes=len(html))
    return make


def _add(action, source, **kw):
    return store.add_action(D, action, source, "owner", when=kw.pop("when", date(2026, 12, 1)), **kw)[0]


# ---------------- C26.A: the execution model ----------------

def test_every_auto_row_on_the_committed_queue_has_a_registered_callable_handler(monkeypatch):
    """The real queue (data/actions.json): no row is AUTO_* without a handler, and every handler exists."""
    monkeypatch.setattr(store, "ROOT", ROOT)
    conf = load(ROOT / "sites.yaml")
    reg = execution.registry()
    assert all(callable(h.fn) for h in reg.values())
    seen = set()
    for r in store.actions():
        if r.get("status") == "done":
            continue
        s = next((x for x in conf.sites if x.domain == r.get("site")), None)
        if s is None:
            continue
        sx = SimpleNamespace(site=s, day=DAY)
        f = execution.classify(r, sx, str(r.get("executor") or "owner"), str(r.get("route") or ""), {}, {})
        assert f["execution"] in execution.EXECUTIONS
        assert f["executor"] == execution.EXECUTOR[f["execution"]]
        if f["execution"] in execution.AUTO:
            assert f["handler"] in reg and callable(reg[f["handler"]].fn), (r["id"], f)
        assert f.get("risk") in ("low", "medium", "high") and f.get("state") in execution.STATES
        seen.add(f["execution"])
    assert {execution.AUTO_EXECUTE, execution.MONITOR} <= seen


def test_apply_writes_the_execution_fields_and_keeps_executor(home):
    _add("restore HTTP 200 on 1 new/updated page(s), e.g. /a/", "publish-to-index", urls=[f"{P}/a/"], link=f"{P}/a/")
    _add("Monetization: pick an affiliate for /b/", "monetization")
    priority.apply(cfg(), DAY)
    rows = {r["action"][:7]: r for r in store.actions()}
    v = rows["restore"]
    assert v["execution"] == "AUTO_VALIDATE" and v["handler"] == "validate.refetch" and v["executor"] == "auto"
    assert v["rollback"].startswith("nothing to undo") and v["execution_since"] == str(DAY)
    m = rows["Monetiz"]
    assert m["execution"] == "HUMAN_APPROVAL_REQUIRED" and m["executor"] == "owner"


def test_a_handler_result_makes_the_row_an_owner_decision_with_its_findings(home):
    r = _add("restore HTTP 200 on 1 new/updated page(s), e.g. /a/", "publish-to-index", urls=[f"{P}/a/"], link=f"{P}/a/")
    execution.record(D, r["id"], "validate.refetch", DAY, "done", "re-fetched: still wrong on 1: /a/ HTTP 404",
                     "data/research/a.com/validate-1.json")
    priority.apply(cfg(), DAY)
    got = next(x for x in store.actions() if x["id"] == r["id"])
    assert got["execution"] == "HUMAN_APPROVAL_REQUIRED" and got["executor"] == "owner"
    assert "still wrong" in got["route"] and got["prepared"].endswith("validate-1.json")


def test_a_handler_that_never_answers_gives_the_row_back_to_the_owner(home):
    r = _add("set an og:image on 1 new/updated page(s), e.g. /a/", "publish-to-index", urls=[f"{P}/a/"], link=f"{P}/a/")
    priority.apply(cfg(), DAY - timedelta(days=5))
    priority.apply(cfg(), DAY)
    got = next(x for x in store.actions() if x["id"] == r["id"])
    assert got["executor"] == "owner" and "no result since" in got["route"]


def test_helper_blocked_rows_depend_on_the_group_and_the_group_states_the_root_cause(home):
    store.write_json(store.data("helper", f"{D}-status.json"),
                     {"helper_answers": False, "root_cause": "Code Snippets executes no snippets on a.com"})
    store.write_json(store.data("runs", "2026-12-09-morning.json"),
                     {"day": "2026-12-09", "steps": {"fix": {D: {"keep_modified": False}}}})
    a = _add("shorten the title on 2 new/updated page(s), e.g. /a/", "publish-to-index", urls=[f"{P}/a/"])
    b = _add("shorten the meta description on 2 new/updated page(s), e.g. /b/", "publish-to-index", urls=[f"{P}/b/"])
    priority.apply(cfg(), DAY)
    rows = store.actions()
    lead = next(x for x in rows if x["source"] == "group:helper")
    assert sorted(lead["members"]) == sorted([a["id"], b["id"]])
    assert lead["execution"] == "BLOCKED_DEPENDENCY" and lead["action"].startswith("Blocked on a.com: Code Snippets")
    for m in rows:
        if m.get("grouped_into") == lead["id"]:
            assert m["depends_on"] == [lead["id"]]


# ---------------- C26.B: research ----------------

def test_sitemap_drop_research_records_a_cause_per_url_ranked_by_demand(home, monkeypatch):
    s = SITE
    store.write_json(store.data("crawl", f"{D}.json"), {"sitemap_urls": ["a.com/kept"]})
    execute.record_drops(D, DAY, [f"{P}/gone", f"{P}/moved", f"{P}/hidden", f"{P}/fine", f"{P}/walled", f"{P}/about/"])
    f = store.data("search", D)
    f.mkdir(parents=True, exist_ok=True)
    (f / "gsc_page_weekly_16m.csv").write_text("page,week_start,clicks,impressions,position\n"
                                               f"{P}/fine,2026-01-05,5,100,3\n{P}/gone,2026-01-05,1,10,9\n", encoding="utf-8")
    pages = {f"{P}/gone": page(404), f"{P}/moved": page(200, final=f"{P}/new/"),
             f"{P}/hidden": page(200, '<html><head><meta name="robots" content="noindex"></head><body>x</body></html>'),
             f"{P}/fine": page(200), f"{P}/walled": page(403)}
    monkeypatch.setattr(execute, "fetch", lambda url, *a, **k: pages[url](url))
    row = _add("put the URLs back in the sitemap on 6 page(s)", "crawler monitor", key=f"crawler sitemap_drop {D}")
    res = execute.research_sitemap_drops(ctx(), s, [row])
    doc = store.read_json(store.data("research", D, "sitemap-drops.json"))
    by = {x["url"]: x["cause"] for x in doc["urls"]}
    assert by[f"{P}/gone"] == "HTTP 404" and by[f"{P}/moved"].startswith("redirects to /new")
    assert by[f"{P}/hidden"] == "noindex" and by[f"{P}/fine"].startswith("200 and indexable")
    assert "not judged" in by[f"{P}/walled"] and by[f"{P}/about/"].startswith("on purpose")
    assert doc["urls"][0]["url"] == f"{P}/fine"          # most demand first
    assert res[0][1] == "done" and "6 URL(s)" in res[0][2]


def test_noindex_research_proposes_one_decision_per_url_and_says_who_set_it(home, monkeypatch):
    store.write_json(store.data("triage", f"{D}.json"), {"noindex_review": {"groups": {"lift_noindex": {
        "count": 3, "urls": [{"url": f"{P}/p1/"}, {"url": f"{P}/p2/"}, {"url": f"{P}/p3/"}]}}}})
    store.write_json(store.data("prune", f"{D}.json"), [{"url": f"{P}/p1/", "result": "noindexed", "date": "2026-12-01"}])
    noidx = '<html><head><meta name="robots" content="noindex,follow"></head><body>x</body></html>'
    pages = {f"{P}/p1/": page(200, noidx), f"{P}/p2/": page(200), f"{P}/p3/": page(429)}
    monkeypatch.setattr(execute, "fetch", lambda url, *a, **k: pages[url](url) if url in pages else page(404)(url))
    row = _add("lift noindex (and list in the sitemap) on the 3 live posts", "triage:noindex")
    res = execute.research_noindex(ctx(), SITE, [row])
    doc = store.read_json(store.data("prepared", D, "noindex-lift.json"))
    by = {x["url"]: x for x in doc["proposals"]}
    assert len(by) == 3 and all("never bulk" in x["decision"] for x in by.values())
    assert by[f"{P}/p1/"]["noindex_served"] is True and by[f"{P}/p1/"]["set_by"].startswith("the engine (prune")
    assert by[f"{P}/p2/"]["noindex_served"] is False and "sitemap only" in by[f"{P}/p2/"]["proposal"]
    assert by[f"{P}/p3/"]["noindex_served"] is None
    assert "noindex served on 1" in res[0][2]


# ---------------- C26.C / E: prepare and validate ----------------

def test_validate_closes_only_on_evidence_and_never_judges_a_wall(home, monkeypatch):
    ok = _add("restore HTTP 200 on 1 new/updated page(s), e.g. /a/", "publish-to-index", urls=[f"{P}/a/"], link=f"{P}/a/")
    bad = _add("restore HTTP 200 on 1 new/updated page(s), e.g. /b/", "publish-to-index", urls=[f"{P}/b/"], link=f"{P}/b/", key="b")
    wall = _add("restore HTTP 200 on 1 new/updated page(s), e.g. /c/", "publish-to-index", urls=[f"{P}/c/"], link=f"{P}/c/", key="c")
    pages = {f"{P}/a/": page(200), f"{P}/b/": page(404), f"{P}/c/": page(403)}
    monkeypatch.setattr(execute, "fetch", lambda url, *a, **k: pages[url](url))
    res = {r[0]: r for r in execute.validate_refetch(ctx(), SITE, [ok, bad, wall])}
    rows = {r["id"]: r for r in store.actions()}
    assert rows[ok["id"]]["status"] == "done" and res[ok["id"]][4] is True
    assert rows[bad["id"]]["status"] == "open" and "HTTP 404" in res[bad["id"]][2]
    assert rows[wall["id"]]["status"] == "open" and res[wall["id"]][1] == "skipped"


def test_gptbot_full_page_check(home, monkeypatch):
    r = _add("serve GPTBot the full page on 1 new/updated page(s), e.g. /a/", "publish-to-index", urls=[f"{P}/a/"], link=f"{P}/a/")
    body = "<html><body>" + "<p>word </p>" * 200 + "</body></html>"
    monkeypatch.setattr(execute, "fetch_as", lambda url, ua, **k: page(200, body)(url))
    out = execute.validate_refetch(ctx(), SITE, [r])
    assert out[0][4] is True


def test_seo_title_proposal_is_grounded_and_offered_as_a_seo_meta_decision(home, monkeypatch):
    html = ("<html><head><title>Pothos Care Guide: Light, Water and Soil for Healthy Indoor Plants | A Site</title></head>"
            "<body><h1>Pothos Care Guide</h1><h2>Light, Water and Soil</h2><p>Pothos care guide for healthy indoor plants. "
            "Light, water and soil matter most.</p></body></html>")
    monkeypatch.setattr(execute, "fetch", lambda url, *a, **k: page(200, html)(url))
    r = _add("shorten the title on 1 new/updated page(s), e.g. /pothos/", "publish-to-index", urls=[f"{P}/pothos/"])
    out = execute.prepare_seo_title(ctx(), SITE, [r])
    doc = store.read_json(store.data("prepared", D, f"seo-title-{r['id']}.json"))
    p = doc["proposals"][0]
    if p["title"]:
        assert len(p["title"]) <= 60 and p["decision"]["kind"] == "seo_meta" and json.loads(p["decision"]["note"])["title"] == p["title"]
    assert out[0][1] in ("done", "partial")


def test_cannibalization_is_a_proposal_only(home, monkeypatch):
    a = "<html><head><title>Philodendron Propagation Methods Guide</title></head><body><h1>Philodendron Propagation</h1></body></html>"
    b = "<html><head><title>How to Start a Philodendron: Propagation Guide</title></head><body><h1>Philodendron Propagation</h1></body></html>"
    pages = {f"{P}/a/": page(200, a), f"{P}/b/": page(200, b)}
    monkeypatch.setattr(execute, "fetch", lambda url, *a_, **k: pages[url](url))
    r = _add('Consolidate "grow philodendron" onto /a/', "gsc:cannibalization", link=f"{P}/a/")
    store.update_action(r["id"], evidence="2 URLs share 566 impr.: /a/ 22%, /b/ 78% · est. 25 clicks/28d")
    r = next(x for x in store.actions() if x["id"] == r["id"])
    out = execute.prepare_cannibalization(ctx(), SITE, [r])
    doc = store.read_json(store.data("prepared", D, f"cannibalization-{r['id']}.json"))
    assert "proposal only" in doc["note"] and out[0][1] == "done"
    assert all(m["type"] == 301 for m in doc["redirect_map"])


def test_entity_facts_quote_only_what_the_site_publishes(home, monkeypatch):
    ld = json.dumps({"@context": "https://schema.org", "@type": "Organization", "name": "A Site", "description": "Plant care.",
                     "sameAs": ["https://x.example/a"]})
    pages = {f"{P}/": page(200, f'<html><head><script type="application/ld+json">{ld}</script></head><body><h1>A</h1></body></html>')}
    monkeypatch.setattr(execute, "fetch", lambda url, *a, **k: pages.get(url, page(404))(url))
    r = _add("canonical facts missing (add entity: description, founder, founding_year, sameAs to sites.yaml)", "entity audit")
    out = execute.prepare_entity_facts(ctx(), SITE, [r])
    doc = store.read_json(store.data("prepared", D, "entity-facts.json"))
    assert doc["proposed_entity"] == {"description": "Plant care.", "sameAs": ["https://x.example/a"]}
    assert set(doc["missing"]) == {"founder", "foundingDate"} and "owner confirms" in doc["note"]
    assert out[0][1] == "done"


# ---------------- C26.D: helper status ----------------

def test_seeded_gearuptofit_status_states_the_confirmed_root_cause():
    import sys
    sys.path.insert(0, str(ROOT / "infra"))
    import install_helper as ih

    doc = json.loads((ROOT / "data" / "helper" / "gearuptofit.com-status.json").read_text(encoding="utf-8"))
    rc = doc["root_cause"]
    if doc.get("helper_answers"):
        assert rc == "the AEO helper answers" and doc.get("ping") == 200 and doc.get("aeo_v1") == "loads"
    else:
        assert "CODE_SNIPPETS_SAFE_MODE" in rc and "53 active snippets" in rc and "Upgrading the helper cannot fix" in rc
        assert doc["probe"]["result"] == "no_snippets_run"
    assert '"code"' not in json.dumps(doc) and "register_rest_route" not in json.dumps(doc) and "<?php" not in json.dumps(doc)
    blocked_rc = ih.root_cause({"domain": "gearuptofit.com", "helper_answers": False,
                                "snippets": {"active": 53}, "probe": {"result": "no_snippets_run"}})
    assert "CODE_SNIPPETS_SAFE_MODE" in blocked_rc and "53 active snippets" in blocked_rc and "Upgrading the helper cannot fix" in blocked_rc


def test_inspect_records_names_and_counts_never_code(home, monkeypatch):
    import sys
    sys.path.insert(0, str(ROOT / "infra"))
    import install_helper as ih

    class R:
        def __init__(self, status, data):
            self.status_code, self._d, self.text, self.headers = status, data, json.dumps(data), {}

        def json(self):
            return self._d
    answers = {
        "/wp-json/aeo/v1/ping": R(404, {"code": "rest_no_route"}),
        "/wp-json/": R(200, {"namespaces": ["wp/v2", "code-snippets/v1"]}),
        "/wp-json/wp/v2/plugins": R(200, [{"name": "WPCode Lite", "author": "<a>WPCode</a>", "description": {"raw": "Insert code."}},
                                          {"name": "Akismet", "author": "A", "description": "spam"}]),
        "/wp-json/code-snippets/v1/snippets": R(200, [{"id": 565, "name": "AEO engine helper", "active": True, "scope": "global",
                                                       "code": "register_rest_route('aeo/v1', '/ping', SECRET)"}]),
        "/wp-json/wp/v2/posts": R(200, []),
    }

    class S:
        def get(self, url, params=None, timeout=None):
            path = "/" + url.split("://", 1)[1].split("/", 1)[1].split("?")[0]
            return answers.get(path, R(404, {}))
    ih.inspect_site(D, S(), say=lambda *a: None, record=True, day=str(DAY))
    doc = store.read_json(store.data("helper", f"{D}-status.json"))
    assert doc["aeo_v1"] == "missing" and doc["snippets"] == {"active": 1, "total": 1}
    assert doc["plugins_flagged"] == [{"name": "WPCode Lite", "author": "WPCode", "description": "Insert code."}]
    assert "SECRET" not in json.dumps(doc) and "register_rest_route" not in json.dumps(doc)
    assert doc["snippets_routes_missing"][0]["routes_missing"] == ["aeo/v1"]


# ---------------- the step ----------------

def test_execute_step_records_results_and_skips_fresh_ones(home, monkeypatch):
    r = _add("restore HTTP 200 on 1 new/updated page(s), e.g. /a/", "publish-to-index", urls=[f"{P}/a/"], link=f"{P}/a/")
    priority.apply(cfg(), DAY)
    calls = []
    monkeypatch.setattr(execute, "fetch", lambda url, *a, **k: (calls.append(url), page(404)(url))[1])
    out = execute.run(ctx(), SITE)
    assert out["handlers"] == {"validate.refetch": 1} and execution.results(D)[str(r["id"])]["status"] == "done"
    n = len(calls)
    assert execute.run(ctx(), SITE)["handlers"] == {} and len(calls) == n


# ---------------- C26.G: coordination with the sibling engines ----------------

from aeo import coord   # noqa: E402

SIB = "x/sibling"


def _coord(claims, today=DAY):
    doc = {"schema": coord.SCHEMA, "repo": SIB, "domain": D, "covers": ["edit", "inspect", "bing"], "claims": claims}
    files = {f"https://raw.githubusercontent.com/{SIB}/main/data/coord/{D}.json": json.dumps(doc)}
    return coord.Coord(fetch=lambda u: (200, files[u]) if u in files else (404, ""), today=today, log=lambda *a: None,
                       sources={SIB: [("data/coord/{d}.json", "coord")]})


def test_overlap_report_says_who_acted_first(home):
    c = _coord([{"kind": "inspect", "url": f"{P}/a/", "day": "2026-12-05"},
                {"kind": "inspect", "url": f"{P}/b/", "day": "2026-12-08"},
                {"kind": "edit", "url": f"{P}/c/", "day": "2026-12-09"}])
    c.record(D, "inspect", [f"{P}/a/"], "2026-12-07")          # after the sibling: we duplicated them
    c.record(D, "inspect", [f"{P}/b/"], "2026-12-06")          # before the sibling: they duplicated us
    c.record(D, "edit", [{"url": f"{P}/c/", "post_id": 3}], "2026-12-09")
    o = c.report(D, DAY)["overlaps"]
    assert o["direction"]["inspected_by_both_7d"] == {"we_duplicated_them": 1, "they_duplicated_us": 1, "same_day": 0}
    assert o["direction"]["posts_edited_by_both_3d"]["same_day"] == 1
    assert o["by_repo"][SIB]["direction"]["inspected_by_both_7d"]["we_duplicated_them"] == 1


def test_a_save_waits_when_the_post_moved_since_the_plan_or_a_sibling_saved_it_today(home):
    c = _coord([{"kind": "edit", "url": f"{P}/sib/", "day": str(DAY)}])
    assert c.edited_since_plan(D, f"{P}/a/", 1, "2026-12-10T08:00:00", "2026-12-10T08:00:00", DAY) == ""
    why = c.edited_since_plan(D, f"{P}/a/", 1, "2026-12-10T08:00:00", "2026-12-10T09:30:00", DAY)
    assert why.startswith("held for sibling: the post changed since this run planned it")
    assert "sibling" in c.edited_since_plan(D, f"{P}/sib/", 2, "t", "t", DAY)


def test_fixer_defers_a_batch_whose_post_moved_since_the_plan(home, monkeypatch):
    from aeo.modules import fixer
    c = _coord([])
    monkeypatch.setattr(coord, "_RUN", c)

    class WP:
        def get(self, kind, pid):
            return {"kind": kind, "id": pid, "link": f"{P}/a/", "raw": "<p>x</p>", "modified": "2026-12-10T09:30:00"}

        def save(self, *a, **k):
            raise AssertionError("must not save")
    b = fixer.Batch({"kind": "posts", "id": 1, "link": f"{P}/a/", "raw": "<p>x</p>", "modified": "2026-12-10T08:00:00"})
    b.changes.append({"fix": "internal_links", "rec": {"fix": "internal_links"}, "apply": lambda raw, base: (raw + "y", {}),
                      "check": lambda raw, base: True})
    recs = fixer.save_batch(ctx(), SITE, WP(), b, keep=True)
    assert recs[0]["result"] == "deferred" and recs[0]["detail"].startswith("held for sibling")


def test_impact_leaves_sibling_title_changes_out_and_flags_sibling_confounders(home, monkeypatch):
    from aeo.modules import impact
    c = _coord([{"kind": "edit", "url": f"{P}/a/", "day": "2026-12-08"}])
    monkeypatch.setattr(coord, "_RUN", c)
    sib = impact.sibling_edits(D)
    store.write_json(store.data("impact", "seen", f"{D}.json"),
                     {"a.com/a": {"title": "Old", "h1": "H", "meta": "M", "checked": "2026-12-07"},
                      "a.com/b": {"title": "Old", "h1": "H", "meta": "M", "checked": "2026-12-07"}})
    rows = {k: {"url": f"{P}/{k[-1]}/", "status": 200, "title": "New", "h1": "H", "meta_description": "M", "checked": "2026-12-09"}
            for k in ("a.com/a", "a.com/b")}
    got = impact.detect_edits(SITE, rows, DAY, sib)
    assert [g["url"] for g in got] == [f"{P}/b/"]          # the sibling's title change on /a/ is not ours to measure
    m = {"status": "measured", "url": f"{P}/a/", "before_window": "2026-11-01..2026-11-28", "after_window": "2026-12-05..2027-01-01"}
    out = impact.confound_sibling(m, sib)
    assert out["confounded"].startswith("sibling edit") and out["sibling_edit"]


# ---------------- outcomes (C26.H) ----------------

def test_verification_rate_counts_only_live_as_verified(home):
    from aeo import outcomes
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"fix": "internal_links", "result": "live", "date": "2026-12-09"},
        {"fix": "internal_links", "result": "saved", "date": "2026-12-09"},
        {"fix": "meta_trim", "result": "unverified", "date": "2026-12-01"},
        {"fix": "meta_trim", "result": "skipped", "date": "2026-12-09"},
        {"fix": "meta_trim", "result": "reverted", "date": "2026-12-09"},
        {"fix": "answer_box", "result": "failed", "date": "2026-12-09"}])
    v = outcomes.verification(D)
    assert v["total"] == {"live": 1, "saved": 1, "unverified": 1, "writes": 3, "rate": 0.333, "final": 0}   # final: v19 C28.I
    assert v["by_kind"]["internal_links"]["rate"] == 0.5 and v["by_kind"]["meta_trim"]["rate"] == 0.0
    assert outcomes.verification(D, date(2026, 12, 5))["total"]["writes"] == 2
    f = outcomes.failures(D)
    assert f["fixer"] == {"failed": 1, "rolled_back": 1, "writes": 5}
    assert f["prune"] == {"failed": 0, "rolled_back": 0, "writes": 0}      # no record file: nothing, never invented


def test_closures_split_engine_owner_unknown_and_intervention_rate():
    from aeo import outcomes
    rows = [{"status": "done", "done": "2026-12-09", "evidence": "x · done: re-tested on 2026-12-09: 200"},
            {"status": "done", "done": "2026-12-09", "evidence": "x · done: done by owner via dashboard"},
            {"status": "done", "done": "2026-12-09", "evidence": "no close note"},
            {"status": "done", "done": "2026-12-09", "closed_with": 7, "evidence": "x · done: closed with #7 on a.com (dismissed by owner via dashboard)"},
            {"status": "open", "executor": "owner"}, {"status": "open", "executor": "auto"},
            {"status": "open", "executor": "owner", "grouped_into": 9}, {"status": "open"}]
    c = outcomes.closures(rows)
    assert (c["engine"], c["owner"], c["unknown"], c["autonomous_rate"]) == (1, 2, 1, 0.333)
    assert outcomes.intervention(rows) == {"open": 4, "owner": 1, "unrouted": 1, "rate": 0.25}


def test_trend_windows_report_missing_and_update_overlap(home, monkeypatch):
    from aeo import outcomes, searchdata
    monkeypatch.setattr(searchdata, "folder", lambda d: store.ROOT / "search" / d)
    monkeypatch.setattr(updates, "overlaps", lambda a, b: [{"name": "Dec spam"}] if b >= date(2026, 12, 5) else [])
    f = store.ROOT / "search" / D
    f.mkdir(parents=True)
    days = [DAY - timedelta(days=i) for i in range(1, 40)]
    (f / "gsc_daily.csv").write_text("date,clicks,impressions,position\n" +
                                     "".join(f"{d},{2 if d >= DAY - timedelta(days=7) else 1},10,5\n" for d in days))
    t = outcomes.trends(D, DAY)
    assert t["google_clicks"]["7"]["last"] == 14 and t["google_clicks"]["7"]["prior"] == 7
    assert "held" in t["google_clicks"]["7"]
    assert "missing" in t["google_clicks"]["28"] and "missing" in t["google_clicks"]["90"]   # 39 days < 56 needed
    assert t["bing_clicks"]["7"] == {"missing": "no data file"} and t["indexed"]["7"] == {"missing": "no indexation history"}


def test_snapshot_upserts_one_entry_a_day(home):
    from aeo import outcomes
    rows = [{"status": "open", "executor": "owner", "execution": "HUMAN_APPROVAL_REQUIRED"}]
    outcomes.snapshot(DAY, rows)
    outcomes.snapshot(DAY, rows + [{"status": "open", "executor": "info", "execution": "MONITOR"}])
    h = outcomes.history()
    assert len(h) == 1 and h[0]["open"] == 2 and h[0]["by_execution"] == {"HUMAN_APPROVAL_REQUIRED": 1, "MONITOR": 1}
