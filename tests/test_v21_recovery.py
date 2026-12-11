"""v21 (C30.A): the per-URL indexation recovery cohort: ranked by recorded value, diagnosed with observation and
hypothesis apart, a 301 proposal for a valuable 404 chosen by content similarity, never applied."""
import json
from datetime import date

import pytest

from aeo import recovery, store
from aeo.config import Site

D = "fit.example"
S = Site(domain=D, name="Fit", brand_names=["Fit"])
TRIAGE = "url,http_status,status_source,indexable,indexed,robots_blocked,soft_404,noindex,canonical,google_crawl\n"


def _w(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def site_files(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    d = tmp_path / "data"
    _w(d / "triage" / f"{D}.csv", TRIAGE + "\n".join([
        f"https://{D}/running/best-trail-running-shoes/,200,crawl,yes,no,,,,,",
        f"https://{D}/running/trail-running-shoes-guide/,404,live,no,no,,,,,",
        f"https://{D}/keto/keto-diet-basics/,200,crawl,yes,no,,,,,",
        f"https://{D}/keto/old-keto-snacks/,404,live,no,no,,,,,",
        f"https://{D}/nothing/,200,crawl,yes,no,,,,,",
        f"https://{D}/hidden/,200,crawl,yes,no,,,yes,,",
        f"https://{D}/indexed/,200,crawl,yes,yes,,,,,",
        f"https://{D}/moved/,301,crawl,no,no,,,,,"]) + "\n")
    s = d / "search" / D
    _w(s / "gsc_page_weekly_16m.csv", "page,week_start,clicks,impressions,position\n"
       f"https://{D}/running/trail-running-shoes-guide/,2025-08-04,40,900,6\n"
       f"https://{D}/keto/keto-diet-basics/,2025-08-04,2,100,9\n"
       f"https://{D}/hidden/,2025-08-04,1,10,9\n"
       f"https://{D}/indexed/,2025-08-04,50,1000,3\n")
    _w(s / "bing_pages_all.csv", "page,clicks\n" f"https://{D}/keto/old-keto-snacks/,3\n")
    _w(s / "ga4_pages_90d.csv", "page,sessions,views\n/keto/keto-diet-basics/,30,40\n")
    _w(s / "gsc_queries.csv", "page,query,clicks,impressions,position\n"
       f"https://{D}/running/trail-running-shoes-guide/,trail running shoes,4,80,5\n")
    _w(s / "gsc_index.csv", "url,inspected,verdict,coverage,indexing_state,robots_txt,page_fetch,google_canonical,user_canonical,last_crawl,crawled_as\n"
       f"https://{D}/keto/keto-diet-basics/,2026-12-04,NEUTRAL,Crawled - currently not indexed,,,,,,2026-10-01,MOBILE\n")
    index_doc = {"indexed": 1, "total": 4, "suppression": {"suppressed": True}, "pages": [
        {"url": f"https://{D}/running/best-trail-running-shoes/", "title": "Best Trail Running Shoes", "inlinks": 3},
        {"url": f"https://{D}/keto/keto-diet-basics/", "title": "Keto Diet Basics", "inlinks": 1},
        {"url": f"https://{D}/hidden/", "title": "Hidden", "inlinks": 0},
        {"url": f"https://{D}/indexed/", "title": "Indexed", "inlinks": 9}]}
    return tmp_path, index_doc


def test_the_cohort_is_ranked_by_recorded_value_and_skips_indexed_redirects_and_valueless(site_files):
    tmp, idx = site_files
    doc = recovery.build(S, date(2026, 12, 12), idx, commercial=set(), commercial_why="ACE evidence: not published")
    urls = [r["url"].split(D)[1] for r in doc["rows"]]
    assert urls == ["/running/trail-running-shoes-guide/", "/keto/keto-diet-basics/", "/keto/old-keto-snacks/", "/hidden/"]
    assert doc["missing"] == ["affiliate_clicks_90d", "inbound_links"]
    first = doc["rows"][0]["value"]
    assert first["gsc_clicks_16m"] == 40 and first["inbound_links"] is None, "a missing source is null, never 0"
    assert json.loads((tmp / "data" / "recovery" / f"{D}.json").read_text())["counts"]["cohort"] == 4


def test_observation_and_hypothesis_stay_apart_and_nothing_says_penalty(site_files):
    doc = recovery.build(S, date(2026, 12, 12), site_files[1])
    keto = next(r for r in doc["rows"] if r["url"].endswith("/keto/keto-diet-basics/"))
    assert keto["diagnosis"]["in_sitemap"] is True and keto["diagnosis"]["last_crawl"] == "2026-10-01"
    assert any(o.startswith("Google: Crawled - currently not indexed") for o in keto["observed"])
    assert all("not proven" in h for h in keto["hypotheses"]) and len(keto["hypotheses"]) == 2
    assert "penal" not in json.dumps(doc).lower()
    hidden = next(r for r in doc["rows"] if r["url"].endswith("/hidden/"))
    assert hidden["proposal"]["kind"] == "owner_check" and "noindex on the page" in hidden["observed"]


def test_a_valuable_404_gets_one_301_proposal_by_content_similarity_never_applied(site_files):
    doc = recovery.build(S, date(2026, 12, 12), site_files[1])
    p = doc["rows"][0]["proposal"]
    assert p["kind"] == "redirect_301" and p["to"].endswith("/running/best-trail-running-shoes/")
    assert p["applied"] is False and p["decision"] == "owner, one per URL"
    assert {"trail", "running", "shoe"} <= set(p["shared_terms"]) and p["similarity"] > p["runner_up"]
    snacks = next(r for r in doc["rows"] if r["url"].endswith("/old-keto-snacks/"))
    assert snacks["proposal"]["kind"] in ("redirect_301", "none")
    assert doc["counts"]["http_404"] == 2


def test_no_target_when_nothing_live_is_close():
    live = {"x": {"url": "https://a/x/", "title": "Garden hoses", "terms": recovery.terms("garden hoses x")}}
    p = recovery.propose_redirect("https://a/keto-snacks/", [], live)
    assert p["kind"] == "none" and "best 0.00" in p["why"]


def test_indexation_builds_the_cohort_only_under_half_indexed():
    from aeo.modules import indexation
    assert indexation.RECOVERY_RATE == 0.5
    src = open(indexation.__file__, encoding="utf-8").read()
    assert "recovery.build(site, day, res, comm, why)" in src
