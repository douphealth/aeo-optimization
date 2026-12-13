"""v22 (C32.C): indexation recovery as a closed loop: a root-cause class per URL with evidence and a confirmed /
hypothesis flag, each class mapped to its repair and handler, recovery URLs first in the internal-link plan, and after
a repair goes live a fresh inspection and the index state at 7/14/28 days with the operation id. Stored data only."""
import json
from datetime import date

from aeo import recovery, store
from aeo.config import norm_url

from test_v21_recovery import D, S, _w, site_files  # noqa: F401 - the fixture

DIAG = {"http_status": 200, "status_source": "crawl", "status_current": True, "noindex": False, "robots_blocked": False,
        "canonical": None, "in_sitemap": True, "verdict": "NEUTRAL", "coverage": None, "google_canonical": None,
        "inspected": "2026-12-01", "last_crawl": None}
U = f"https://{D}/a/"


def _c(diag=None, r=None, crawl=None, insp=None, set_by=None, pruned=False):
    return recovery.cause(U, r or {}, {**DIAG, **(diag or {})}, crawl, insp or {}, set_by, pruned)


def test_each_root_cause_class_with_evidence_and_flag():
    assert _c({"http_status": 404})["class"] == "live_404_equity"
    assert _c({"http_status": 404, "status_current": False}) == {
        "class": "unverified_status", "confirmed": False, "evidence": ["HTTP 404 from crawl: not a fetch now"]}
    waf = _c(crawl={"status": 403})
    # v22 review: the runner's wall is a hypothesis; Google's own refused fetch is the confirmed one; Google's
    # coverage classes win over the runner's 403
    assert waf["class"] == "waf_challenge" and waf["confirmed"] is False
    assert _c(crawl={"status": 403}, insp={"page_fetch": "SUCCESSFUL"})["confirmed"] is False
    g403 = _c({"coverage": "Blocked due to access forbidden (403)"})
    assert g403["class"] == "waf_challenge" and g403["confirmed"] is True
    assert _c({"coverage": "Discovered - currently not indexed"}, crawl={"status": 403})["class"] == "not_discovered"
    assert _c({"robots_blocked": True})["class"] == "robots_blocked"
    n = _c({"noindex": True}, set_by="the SEO plugin's field (Yoast); not the engine (no prune record)")
    assert n["class"] == "noindex" and "Yoast" in n["set_by"]
    assert _c({"noindex": True}, pruned=True)["set_by"] == "the engine (prune record)"
    assert "not known" in _c({"noindex": True})["set_by"]
    assert _c(crawl={"status": 200, "redirects": 2, "final_url": "https://x/"})["class"] == "redirect_chain"
    assert _c({"canonical": f"https://{D}/b/"})["class"] == "canonical_elsewhere"
    assert _c({"canonical": U})["class"] != "canonical_elsewhere"
    assert _c({"coverage": "Duplicate, Google chose different canonical than user"})["class"] == "duplicate_twin"
    assert _c({"coverage": "Soft 404"})["class"] == "soft_404"
    thin = _c({"coverage": "Crawled - currently not indexed"}, crawl={"status": 200, "text": 300})
    assert (thin["class"], thin["confirmed"]) == ("soft_404", False)
    assert _c({"coverage": "Crawled - currently not indexed"}, crawl={"status": 200, "text": 9000})["class"] == "crawled_not_indexed"
    nd = _c({"coverage": "URL is unknown to Google", "in_sitemap": False}, r={"_inlinks": 0})
    assert nd["class"] == "not_discovered" and nd["confirmed"]
    assert "not in the sitemap" in nd["evidence"] and "no internal links on our crawl" in nd["evidence"]
    assert _c()["class"] == "not_inspected" and _c()["confirmed"] is False


def test_repairs_map_to_handlers_and_respect_holds():
    nd = _c({"coverage": "URL is unknown to Google", "in_sitemap": False})
    reps = recovery.repairs_for(nd, {"in_sitemap": False}, (False, ""), None)
    assert [(r["kind"], r["handler"], r["executor"]) for r in reps] == [
        ("internal_links", "fix:internal_links", "auto"), ("sitemap_fix_ask", "owner:sitemap", "owner")]
    assert [r["kind"] for r in recovery.repairs_for(nd, {"in_sitemap": True}, (False, ""), None)] == ["internal_links"]
    cni = recovery.repairs_for(_c({"coverage": "Crawled - currently not indexed"}), {}, (True, "core update"), None)
    assert cni[1]["kind"] == "refresh_candidate" and cni[1]["held"] is True
    assert not cni[0].get("held"), "internal links judge no traffic change: they run during a hold"
    four = recovery.repairs_for(_c({"http_status": 404}), {}, (False, ""), {"kind": "redirect_301", "to": "https://x/y/", "similarity": 0.5})
    assert four[0]["kind"] == "redirect_301_proposal" and four[0]["applied"] is False and four[0]["decision"] == "owner, one per URL"
    none = recovery.repairs_for(_c({"http_status": 404}), {}, (False, ""), {"kind": "none", "why": "no close page"})
    assert none[0]["kind"] == "restore_or_redirect_review"
    pr = recovery.repairs_for(_c({"noindex": True}, pruned=True), {}, (False, ""), None)
    assert pr[0]["handler"] == "undo:unprune"
    assert all(r["applied"] is False for c in recovery.REPAIRS for r in recovery.repairs_for({"class": c}, {"in_sitemap": False}, (False, ""), None))


def test_build_carries_the_cause_and_counts(site_files):
    root, idx = site_files
    doc = recovery.build(S, date(2026, 12, 13), idx)
    by = {r["url"]: r for r in doc["rows"]}
    keto = by[f"https://{D}/keto/keto-diet-basics/"]["cause"]
    assert keto["class"] == "crawled_not_indexed" and keto["confirmed"] and keto["repairs"][0]["handler"] == "fix:internal_links"
    assert by[f"https://{D}/running/trail-running-shoes-guide/"]["cause"]["class"] == "live_404_equity"
    assert sum(doc["counts"]["causes"].values()) == doc["counts"]["cohort"]


def test_recovery_urls_lead_the_link_plan(site_files):
    root, idx = site_files
    store.write_json(store.data("indexation", f"{D}.json"), {**idx, "rate": 0.25})
    recovery.build(S, date(2026, 12, 13), idx)
    t = recovery.link_targets(S, date(2026, 12, 13))
    assert norm_url(f"https://{D}/keto/keto-diet-basics/") in t
    assert all(v["value"] >= 1000 and v["reason"].startswith("recovery: ") for v in t.values())


def test_a_live_repair_is_tracked_with_its_operation_and_checkpoints(site_files):
    root, idx = site_files
    store.write_json(store.data("indexation", f"{D}.json"), {**idx, "rate": 0.25})
    recovery.build(S, date(2026, 12, 13), idx)
    keto = f"https://{D}/keto/keto-diet-basics/"
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"fix": "internal_links", "result": "live", "url": f"https://{D}/running/best-trail-running-shoes/", "target": keto,
         "post_id": "12", "at": "2026-11-20T03:00:00Z", "date": "2026-11-20"},
        {"fix": "internal_links", "result": "skipped", "url": f"https://{D}/x/", "target": keto, "date": "2026-11-21"}])
    from aeo import journal
    journal.record("save", D, "done", req="r1", op_id="op-77", kind="posts", post_id=12)
    # inspected before the repair (baseline) and once 8 days after it; nothing near day 14 or 28 yet
    _w(root / "data" / "search" / D / "gsc_index.csv",
       "url,inspected,verdict,coverage,indexing_state,robots_txt,page_fetch,google_canonical,user_canonical,last_crawl,crawled_as\n"
       f"{keto},2026-11-28,PASS,Submitted and indexed,,,,,,2026-11-27,MOBILE\n")
    _w(root / "data" / "search" / D / "gsc_index_history.csv",
       "url,inspected,verdict,coverage\n" f"{keto},2026-11-10,NEUTRAL,Crawled - currently not indexed\n")
    # the journal's op id for that save, matched by post and day
    import aeo.recovery as rec
    orig = rec._op_id
    rec._op_id = lambda domain, pid, day: "op-77" if str(pid) == "12" and day[:10] == "2026-11-20" else orig(domain, pid, day)
    try:
        out = recovery.track(S, date(2026, 12, 13))
    finally:
        rec._op_id = orig
    e = recovery.load(D)["tracking"][norm_url(keto)]
    assert [x["op_id"] for x in e["repairs"]] == ["op-77"], "one repair: the skipped record is not live"
    assert e["baseline"]["state"] == "Crawled - currently not indexed"
    assert e["checks"]["7"]["state"] == "indexed" and e["checks"]["7"]["changed"] is True
    assert e["checks"]["14"]["inspected"] == "2026-11-28", "a checkpoint names the inspection its state comes from"
    assert e["checks"]["28"] == {"due": "2026-12-18", "state": None}
    assert out["tracked"] == 1
    # a rebuild of the cohort never drops the measurement
    recovery.build(S, date(2026, 12, 14), idx)
    assert norm_url(keto) in recovery.load(D)["tracking"]


def test_a_repair_with_no_inspection_since_is_queued_for_one(site_files):
    root, idx = site_files
    store.write_json(store.data("indexation", f"{D}.json"), {**idx, "rate": 0.25})
    recovery.build(S, date(2026, 12, 13), idx)
    keto = f"https://{D}/keto/keto-diet-basics/"
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"fix": "internal_links", "result": "live", "url": f"https://{D}/z/", "target": keto, "date": "2026-12-11", "post_id": 3}])
    recovery.track(S, date(2026, 12, 13))
    assert recovery.reinspect_urls(D) == [keto]
    recovery.track(S, date(2026, 12, 19))
    seven = recovery.load(D)["tracking"][norm_url(keto)]["checks"]["7"]
    assert seven["state"] is None and seven["changed"] is None, "no inspection since: unknown, never 'not indexed'"
    assert recovery.load(D)["tracking"][norm_url(keto)]["repairs"][0]["op_id"].startswith("fix:")


def test_url_inspection_takes_a_live_repair_first_inside_the_quota(tmp_path, monkeypatch):
    """A URL inspected 2 days ago is not due, but its repair went live since: it is asked in the recovery slice."""
    from aeo import searchdata
    from aeo.config import Site
    monkeypatch.setattr(store, "ROOT", tmp_path)
    dom = "r.example"
    urls = [f"https://{dom}/p{i}/" for i in range(8)]
    store.write_json(store.data("crawl", f"{dom}.json"), {"sitemap_urls": [norm_url(u) for u in urls]})
    searchdata._write_csv(store.data("search", dom, "gsc_index.csv"), searchdata.INDEX_FIELDS,
                          [{"url": u, "inspected": "2026-12-11", "verdict": "NEUTRAL", "coverage": "URL is unknown to Google"} for u in urls])
    store.write_json(store.data("recovery", f"{dom}.json"), {"tracking": {norm_url(urls[5]): {"url": urls[5], "inspect_queued": True}}})
    monkeypatch.setattr(searchdata, "gsc_property", lambda sess, site: "sc-domain:r.example")
    asked: list[str] = []

    def inspect(sess, prop, todo, today, log=print):
        asked.extend(todo)
        return [{"url": u, "inspected": str(today), "verdict": "NEUTRAL", "coverage": "URL is unknown to Google"} for u in todo]
    monkeypatch.setattr(searchdata, "inspect_urls", inspect)
    searchdata.refresh_index(Site(domain=dom), object(), date(2026, 12, 13), limit=40, log=lambda *a: None)
    assert asked == [urls[5]], "only the repaired URL: every other URL is not due"
    asked.clear()
    searchdata.refresh_index(Site(domain=dom), object(), date(2026, 12, 13), limit=0, log=lambda *a: None)
    assert asked == [], "never past the quota"
