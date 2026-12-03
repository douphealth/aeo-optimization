"""Tests for the growth modules: search-console-seo, indexation, internal links, the 90-day plan, impact and the
pitch builder. No network."""
from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from aeo import store
from aeo.config import Site, load, norm_url
from aeo.searchdata import SearchData

ROOT = Path(__file__).resolve().parents[1]
SITE = Site(domain="example.com", name="Example", brand_names=["Example"])


def _csv(p: Path, fields: list[str], rows: list[dict]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def _norm(text: str) -> str:
    return text.replace("\r\n", "\n")


# ---------------- vendored skill scripts ----------------

def test_vendored_scripts_are_byte_identical():
    manifest = json.loads((ROOT / "aeo/vendor/MANIFEST.json").read_text(encoding="utf-8"))
    for rel, want in manifest["files"].items():
        data = (ROOT / "aeo/vendor" / rel).read_bytes()
        assert len(data) == want["bytes"] and hashlib.sha256(data).hexdigest() == want["sha256"], rel
    # and the same bytes as the skill folders they were copied from
    skill = ROOT / ".claude/skills/search-console-seo"
    for name in ("gsc_analyze.py", "gsc_api_to_csv.py", "settings.json", "ctr_curve.json"):
        assert (ROOT / "aeo/vendor/search_console_seo" / name).read_bytes() == (skill / name).read_bytes()
    assert (ROOT / "aeo/vendor/pitch_builder/build_pitch.py").read_bytes() == \
        (ROOT / ".claude/skills/new-business-pitch-builder/scripts/build_pitch.py").read_bytes()


def test_search_console_sample_matches_expected_output():
    skill = ROOT / ".claude/skills/search-console-seo"
    out = subprocess.run([sys.executable, "-I", "-X", "utf8", str(ROOT / "aeo/vendor/search_console_seo/gsc_analyze.py"),
                          "--current", "sample_current.csv", "--prior", "sample_prior.csv", "--devices", "sample_devices.csv",
                          "--countries", "sample_countries.csv", "--totals", "sample_totals.csv", "--config", "settings.json",
                          "--property", "sc-domain:harborandvine.example", "--as-of", "2026-09-28"],
                         cwd=skill, capture_output=True, text=True, encoding="utf-8", check=True).stdout
    assert _norm(out) == _norm((skill / "expected_output.txt").read_text(encoding="utf-8"))


def test_pitch_sample_matches_expected_output():
    skill = ROOT / ".claude/skills/new-business-pitch-builder"
    d = "examples/data/"
    out = subprocess.run([sys.executable, "-I", "-X", "utf8", str(ROOT / "aeo/vendor/pitch_builder/build_pitch.py"),
                          "--paid", d + "paid_snapshot.csv", "--seo", d + "seo_pages.csv", "--funnel", d + "funnel_steps.csv",
                          "--benchmarks", d + "benchmarks.csv", "--prospect", "Tidewater Outfitters", "--aov", "85",
                          "--gross-margin", "55", "--as-of", "2026-09-22", "--proposed-retainer", "9500"],
                         cwd=skill, capture_output=True, text=True, encoding="utf-8", check=True).stdout
    assert _norm(out) == _norm((skill / "examples/expected_output.txt").read_text(encoding="utf-8"))


# ---------------- search-console-seo adapter ----------------

def _gsc_site(tmp_path, monkeypatch, prior: bool):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    f = store.data("search", "example.com")
    start, end = date(2026, 10, 28), date(2026, 11, 24)
    rows = [
        {"query": "best trail shoes", "page": "https://example.com/trail/", "clicks": 40, "impressions": 9000, "position": 2.4},
        {"query": "trail shoes for flat feet", "page": "https://example.com/flat/", "clicks": 30, "impressions": 3000, "position": 9.5},
        {"query": "trail shoes for flat feet", "page": "https://example.com/trail/", "clicks": 10, "impressions": 1500, "position": 11.0},
        {"query": "example shoes", "page": "https://example.com/", "clicks": 900, "impressions": 2000, "position": 1.0},
    ]
    _csv(f / "gsc_queries.csv", ["page", "query", "clicks", "impressions", "position"], rows)
    days = [{"date": str(start - timedelta(days=28) + timedelta(days=i)), "clicks": 50 if i < 28 else 35, "impressions": 600, "position": 6.0}
            for i in range(56)]
    _csv(f / "gsc_daily.csv", ["date", "clicks", "impressions", "position"], days)
    store.write_json(f / "meta.json", {"gsc": {"source": "github:x", "property": "sc-domain:example.com", "start": str(start), "end": str(end)}})
    if prior:
        old = [dict(r, clicks=r["clicks"] * 3) if r["page"].endswith("/flat/") else r for r in rows]
        _csv(f / "windows" / f"{start - timedelta(days=28)}_{start - timedelta(days=1)}.csv", ["page", "query", "clicks", "impressions", "position"], old)
    return start, end


def test_gsc_current_only_keeps_current_findings_and_daily_totals(tmp_path, monkeypatch):
    from aeo.modules import gsc
    _gsc_site(tmp_path, monkeypatch, prior=False)
    out = gsc.analyze(SITE, date(2026, 11, 30))
    assert out["mode"] == "current-only" and not out["result"]["declining_pages"]
    types = {i["type"] for i in out["items"]}
    assert "ctr_opportunity" in types                                   # position 2.4 at 0.4% CTR
    assert not any(i["query"] == "example shoes" for i in out["items"])  # brand query kept out
    s = out["result"]["summary"]
    assert s["clicks"] == 980 and s["clicks_prior"] == 1400 and s["prior_source"] == "daily totals"
    assert all(i["basis"] in ("est.", "observed loss") for i in out["items"])


def test_gsc_uses_an_adjacent_archived_window(tmp_path, monkeypatch):
    from aeo.modules import gsc
    _gsc_site(tmp_path, monkeypatch, prior=True)
    out = gsc.analyze(SITE, date(2026, 11, 30))
    assert out["mode"] == "period-over-period (archive)"
    assert any(i["type"] == "declining_page" and i["page"].endswith("/flat/") for i in out["items"])
    assert out["markdown"].startswith("#") or "Search Console" in out["markdown"]


def test_gsc_declines_come_from_page_totals_when_the_api_has_them(tmp_path, monkeypatch):
    """Query x page rows leave out anonymized queries. A page that lost 120 clicks, nearly all of them on
    anonymized queries, shows a loss of 3 in those rows; page totals show the real loss."""
    from aeo.modules import gsc
    start, end = _gsc_site(tmp_path, monkeypatch, prior=False)
    f = store.data("search", "example.com")
    p_start, p_end = start - timedelta(days=28), start - timedelta(days=1)
    store.write_json(f / "meta.json", {"gsc": {"source": "api", "property": "sc-domain:example.com", "start": str(start), "end": str(end),
                                                "prior_start": str(p_start), "prior_end": str(p_end), "pages_prior": True}})
    pq_fields = ["page", "query", "clicks", "impressions", "position"]
    cur = list(csv.DictReader((f / "gsc_queries.csv").open(encoding="utf-8")))
    cur.append({"query": "spider plant lookalikes", "page": "https://example.com/spider/", "clicks": 2, "impressions": 300, "position": 6.2})
    _csv(f / "gsc_queries.csv", pq_fields, cur)
    prior = [dict(r) for r in cur if not r["page"].endswith("/spider/")]
    prior.append({"query": "spider plant lookalikes", "page": "https://example.com/spider/", "clicks": 5, "impressions": 320, "position": 4.8})
    _csv(f / "gsc_queries_prior.csv", pq_fields, prior)
    pages = lambda spider: [{"page": "https://example.com/trail/", "clicks": 50, "impressions": 10500, "position": 3.6},
                            {"page": "https://example.com/flat/", "clicks": 30, "impressions": 3000, "position": 9.5},
                            {"page": "https://example.com/", "clicks": 900, "impressions": 2000, "position": 1.0},
                            {"page": "https://example.com/spider/", "clicks": spider, "impressions": 4800, "position": 6.2}]
    _csv(f / "gsc_pages.csv", ["page", "clicks", "impressions", "position"],
         pages(30) + [{"page": "https://example.com/spider/#faq", "clicks": 1, "impressions": 900, "position": 6.0}])   # jump link: same page
    _csv(f / "gsc_pages_prior.csv", ["page", "clicks", "impressions", "position"], pages(151))
    out = gsc.analyze(SITE, date(2026, 11, 30))
    assert out["mode"] == "period-over-period (api)"
    assert out["result"]["declining_source"] == "page totals"
    d = [i for i in out["items"] if i["type"] == "declining_page"]
    assert [i["page"] for i in d] == ["https://example.com/spider/"]
    assert d[0]["est_clicks"] == 120 and d[0]["query"] == "spider plant lookalikes"   # 151 → 31, not 5 → 2
    assert '"spider plant lookalikes"' in out["markdown"] and "n/a (no query x page data)" not in out["markdown"]
    assert "CTR opportunities" in out["markdown"]                     # the rest of the report is untouched
    # without the page totals (e.g. the portfolio copy) it falls back to the query x page rows
    store.write_json(f / "meta.json", {"gsc": {"source": "api", "property": "sc-domain:example.com", "start": str(start), "end": str(end),
                                                "prior_start": str(p_start), "prior_end": str(p_end)}})
    assert gsc.analyze(SITE, date(2026, 11, 30))["result"]["declining_source"] == "query x page rows"


def test_gsc_never_compares_against_a_misaligned_window(tmp_path, monkeypatch):
    from aeo.modules import gsc
    start, end = _gsc_site(tmp_path, monkeypatch, prior=False)
    f = store.data("search", "example.com", "windows")
    _csv(f / f"{start - timedelta(days=40)}_{start - timedelta(days=13)}.csv", ["page", "query", "clicks", "impressions", "position"],
         [{"query": "x y", "page": "https://example.com/a/", "clicks": 1, "impressions": 100, "position": 3}])
    assert gsc.find_prior("example.com", start, end, {})[0] is None


def test_gsc_totals_need_every_day():
    from aeo.modules.gsc import totals
    daily = [{"date": "2026-11-01", "clicks": 2, "impressions": 100, "position": 5}, {"date": "2026-11-02", "clicks": 1, "impressions": 300, "position": 9}]
    assert totals(daily, date(2026, 11, 1), date(2026, 11, 2)) == {"clicks": 3, "impressions": 400, "position": 8.0}
    assert totals(daily, date(2026, 11, 1), date(2026, 11, 3)) is None


# ---------------- indexation ----------------

def _idx(url, coverage, verdict="NEUTRAL", **kw):
    return {"url": url, "coverage": coverage, "verdict": verdict, "inspected": "2026-11-27", **kw}


def test_indexation_diagnoses_and_values_honestly():
    from aeo.modules.indexation import analyze, bucket
    assert bucket(_idx("u", "Submitted and indexed", "PASS")) == "indexed"
    assert bucket(_idx("u", "Crawled - currently not indexed")) == "crawled"
    assert bucket(_idx("u", "Excluded by ‘noindex’ tag")) == "technical"
    urls = [f"https://example.com/p{i}/" for i in range(50)]
    index = {norm_url(u): _idx(u, "Submitted and indexed", "PASS") for u in urls[:12]}
    index |= {norm_url(u): _idx(u, "Crawled - currently not indexed") for u in urls[12:30]}
    index |= {norm_url(u): _idx(u, "URL is unknown to Google") for u in urls[30:45]}
    index |= {norm_url(u): _idx(u, "Excluded by ‘noindex’ tag") for u in urls[45:48]}
    index |= {norm_url("https://example.com/search/"): _idx("https://example.com/search/", "Discovered - currently not indexed"),
              norm_url("https://example.com/privacy-policy/"): _idx("https://example.com/privacy-policy/", "Crawled - currently not indexed")}
    audit = {norm_url(u): {"url": u, "words": 200 if i == 12 else 1200, "score": 80, "kind": "article", "inlinks": 0 if i == 31 else 3,
                           "title": f"Page {i}"} for i, u in enumerate(urls)}
    sd = SearchData(domain="example.com", index=index, pages={norm_url(u): {"clicks": 6.0, "impressions": 300} for u in urls[:12]})
    res = analyze(SITE, sd, audit, {"sitemap_urls": list(index)}, date(2026, 11, 30))
    assert res["indexed"] == 12 and res["total"] == len(index)
    assert res["per_page_clicks"] == 6.0 and res["value_basis"].startswith("measured")
    keys = {f["key"] for f in res["findings"]}
    assert {"concentrate", "discovery", "noindex_in_sitemap", "utility_in_sitemap"} <= keys and "technical" not in keys
    assert next(f for f in res["findings"] if f["key"] == "noindex_in_sitemap")["est_clicks"] == 0
    by = {p["url"]: p for p in res["pages"]}
    assert by["https://example.com/search/"]["bucket"] == "utility" and by["https://example.com/search/"]["est_clicks"] == 0
    assert "thin" in by[urls[12]]["reason"] and "merge" in by[urls[12]]["action"]
    assert "no internal links" in by[urls[31]]["reason"] or "orphan" in by[urls[31]]["reason"]


def test_indexation_values_small_sites_from_measured_data_only():
    from aeo.modules.indexation import analyze
    index = {norm_url(f"https://example.com/p{i}/"): _idx(f"https://example.com/p{i}/", "URL is unknown to Google") for i in range(5)}
    index[norm_url("https://example.com/")] = _idx("https://example.com/", "Submitted and indexed", "PASS")
    sd = SearchData(domain="example.com", index=index)
    res = analyze(SITE, sd, {}, {}, date(2026, 11, 30))
    assert res["value_basis"].startswith("not valued") and all(p["est_clicks"] == 0 for p in res["pages"])
    sd.pages = {norm_url("https://example.com/"): {"clicks": 2.0, "impressions": 40}}
    res = analyze(SITE, sd, {}, {}, date(2026, 11, 30), fallback=(0.5, 60.0, 120))
    assert res["value_basis"].startswith("portfolio average") and res["per_page_clicks"] == 0.5
    sd.pages = {}                                   # a site whose own indexed pages earn nothing is not valued higher
    res = analyze(SITE, sd, {}, {}, date(2026, 11, 30), fallback=(0.5, 60.0, 120))
    assert res["per_page_clicks"] == 0.0


# ---------------- internal links ----------------

def test_link_plan_needs_a_shared_subject():
    from aeo.modules.links import plan
    pages = {
        "example.com/string-of-pearls": {"url": "https://example.com/string-of-pearls/", "status": 200, "kind": "article", "inlinks": 2,
                                         "title": "String of Pearls Care: Light, Soil & Watering", "h1": "String of Pearls Care", "links": []},
        "example.com/philodendron-start": {"url": "https://example.com/philodendron-start/", "status": 200, "kind": "article", "inlinks": 3,
                                           "title": "How to Start a Philodendron: Light, Soil & Watering", "h1": "Start a Philodendron", "links": []},
        "example.com/string-of-pearls-propagation": {"url": "https://example.com/string-of-pearls-propagation/", "status": 200, "kind": "article",
                                                     "inlinks": 4, "title": "String of Pearls Propagation in Water", "h1": "Propagate String of Pearls", "links": []},
    }
    for i in range(12):   # filler pages make "light", "soil", "watering" common words on this site
        pages[f"example.com/f{i}"] = {"url": f"https://example.com/f{i}/", "status": 200, "kind": "article", "inlinks": 1,
                                      "title": f"Fern {i} light soil watering", "h1": "", "links": []}
    sd = SearchData(domain="example.com")
    res = plan(SITE, pages, sd, {"pages": [{"url": "https://example.com/string-of-pearls/", "bucket": "crawled", "words": 1500, "est_clicks": 2}]}, {}, {})
    sug = res["suggestions"][0]
    srcs = [s["url"] for s in sug["sources"]]
    assert "https://example.com/string-of-pearls-propagation/" in srcs
    assert "https://example.com/philodendron-start/" not in srcs
    assert sug["anchors"][0] == "String of Pearls Care"


def test_insert_link_only_links_existing_text():
    from aeo.modules.fixer import LINK_MARK, insert_link
    raw = ('<!-- wp:paragraph --><p class="aeo-quick-answer">String of pearls care is easy.</p><!-- /wp:paragraph -->'
           '<!-- wp:heading --><h2>String of pearls care</h2><!-- /wp:heading -->'
           '<!-- wp:paragraph --><p>See <a href="/x/">string of pearls care tips</a>. Good string of Pearls care starts with light.</p><!-- /wp:paragraph -->')
    new, anchor = insert_link(raw, "https://example.com/string-of-pearls/", ["string of pearls care"])
    assert anchor == "string of Pearls care"
    assert new.count(f'class="{LINK_MARK}"') == 1
    assert '<h2>String of pearls care</h2>' in new and 'class="aeo-quick-answer">String of pearls care is easy.' in new
    assert '<a href="/x/">string of pearls care tips</a>' in new
    assert insert_link(new, "https://example.com/string-of-pearls/", ["string of pearls care"]) is None   # already links
    assert insert_link(raw, "https://example.com/other/", ["no such phrase"]) is None
    capped = raw + "".join(f'<!-- wp:paragraph --><p><a class="{LINK_MARK}" href="/l{i}/">x</a> string of pearls care</p><!-- /wp:paragraph -->' for i in range(3))
    assert insert_link(capped, "https://example.com/string-of-pearls/", ["string of pearls care"]) is None


# ---------------- 90-day plan ----------------

def test_plan_math_overlap_and_phases():
    from aeo.modules.plan import build_plan, gap, headline
    a = gap("ctr_opportunity", "rewrite title", "https://example.com/a/", 28.0, "", "agent", None)
    b = gap("page1_opportunity", "expand", "https://example.com/a/", 56.0, "", "agent", 0.02)
    c = gap("index_discovery", "link not-indexed pages", "", 100.0, "", "agent", None)
    assert a["raw_monthly_clicks"] == 30.0 and a["adjusted_monthly_clicks"] == 15.0 and a["score"] == 180.0
    assert b["adjusted_monthly_clicks"] == 18.0 and b["adjusted_monthly_value"] == 0.36
    h = headline([a, b, c])
    assert h["adjusted_monthly_clicks"] == 18.0 and h["pages"] == 1 and h["site_wide_items"] == 1   # max per page; site-wide not added
    phases = build_plan(sorted([a, b, c], key=lambda x: -x["score"]))
    assert a in phases[0]["items"] and c in phases[1]["items"] and b in phases[2]["items"]
    assert any("Scope and baseline" in w["workstream"] for w in phases[0]["workstreams"])


# ---------------- impact ----------------

def test_impact_measures_against_the_rest_of_the_site(tmp_path, monkeypatch):
    from aeo.modules.impact import measure
    monkeypatch.setattr(store, "ROOT", tmp_path)
    w1, w2 = tmp_path / "w1.csv", tmp_path / "w2.csv"
    fields = ["page", "query", "clicks", "impressions", "position"]
    _csv(w1, fields, [{"page": "https://example.com/a/", "query": "q", "clicks": 10, "impressions": 500, "position": 6},
                      {"page": "https://example.com/b/", "query": "r", "clicks": 100, "impressions": 4000, "position": 4}])
    _csv(w2, fields, [{"page": "https://example.com/a/", "query": "q", "clicks": 20, "impressions": 600, "position": 4},
                      {"page": "https://example.com/b/", "query": "r", "clicks": 110, "impressions": 4000, "position": 4}])
    windows = [(date(2026, 9, 1), date(2026, 9, 28), w1), (date(2026, 10, 10), date(2026, 11, 6), w2)]
    m = measure({"date": "2026-10-01", "url": "https://example.com/a/", "type": "fix:faq_schema"}, windows, {})
    assert m["status"] == "measured" and m["page_change"] == 1.0 and m["control_change"] == 0.1 and m["lift"] == 0.9
    waiting = measure({"date": "2026-11-01", "url": "https://example.com/a/", "type": "edit:title"}, windows, {})
    assert waiting["status"].startswith("measuring")


def test_impact_detects_title_edits(tmp_path, monkeypatch):
    from aeo.modules.impact import detect_edits
    monkeypatch.setattr(store, "ROOT", tmp_path)
    rows = {"example.com/a": {"url": "https://example.com/a/", "status": 200, "title": "Old title", "h1": "H", "meta_description": "m"}}
    assert detect_edits(SITE, rows, date(2026, 11, 23)) == []
    rows["example.com/a"]["title"] = "New title"
    ch = detect_edits(SITE, rows, date(2026, 11, 30))
    assert ch and ch[0]["type"] == "edit:title" and ch[0]["from"] == "Old title" and ch[0]["to"] == "New title"


# ---------------- pitch builder ----------------

def test_pitch_seo_export_labels_volume_as_a_floor(tmp_path, monkeypatch):
    from aeo.modules.pitch import seo_export
    monkeypatch.setattr(store, "ROOT", tmp_path)
    _csv(store.data("search", "example.com", "gsc_queries.csv"), ["page", "query", "clicks", "impressions", "position"],
         [{"page": "https://example.com/a/", "query": "trail shoes", "clicks": 14, "impressions": 2800, "position": 8.6},
          {"page": "https://example.com/a/", "query": "site:example.com", "clicks": 0, "impressions": 9000, "position": 1}])
    out = tmp_path / "seo.csv"
    seo_export(SITE, out)
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert rows == [{"url": "https://example.com/a/", "keyword": "trail shoes", "monthly_search_volume": "3000", "current_position": "9",
                     "monthly_clicks": "15", "volume_source": "search console impressions scaled to a month (a floor)"}]


# ---------------- cadence ----------------

def test_monday_runs_the_growth_chain_in_order():
    from aeo.cli import due
    steps = due(date(2026, 11, 30), "morning", load(ROOT / "sites.yaml"))
    order = ["gsc", "opportunities", "indexation", "links", "monetize", "plan", "impact", "weekly"]
    assert [s for s in steps if s in order] == order
    assert "fix" in steps and steps.index("fix") < steps.index("standup")


# ---------------- review fixes (adversarial review of the growth loop) ----------------

HOSTILE = {
    "jsonld": '<!-- wp:html --><script type="application/ld+json">{"text":"<p>Blue house plants are rare.</p>"}</script><!-- /wp:html -->',
    "escaped": '<script type="application/ld+json">{"text":"<p>Blue house plants<\\/p>"}</script>',
    "attribute": '<span data-tip="<p>Blue house plants</p>">x</span>',
    "comment": '<!-- <p>old blue house plants</p> -->',
    "shortcode": '<p>[aawp box="B0" title="blue house plants"] and blue house plants</p>',
    "wrapper": '<a href="/x/"><p>blue house plants card</p></a>',
    "heading": '<h2><p>blue house plants</p></h2>',
    "code": '<p><code>blue house plants</code></p>',
}


@pytest.mark.parametrize("case", sorted(HOSTILE))
@pytest.mark.parametrize("editor", ["classic", "gutenberg"])
def test_insert_link_never_writes_outside_visible_paragraph_text(case, editor):
    from aeo.modules.fixer import LINK_MARK, insert_link
    para = '<p>We grow blue house plants indoors.</p>'
    raw = HOSTILE[case] + (f"<!-- wp:paragraph -->{para}<!-- /wp:paragraph -->" if editor == "gutenberg" else para)
    new, anchor = insert_link(raw, "https://example.com/blue-house-plants/", ["blue house plants"], base="https://example.com/post/")
    assert new.startswith(HOSTILE[case]), case                     # the hostile part is untouched
    linked = f'<p>We grow <a class="{LINK_MARK}" href="https://example.com/blue-house-plants/">blue house plants</a> indoors.</p>'
    assert linked in new and new.count(LINK_MARK) == 1


def test_insert_link_leaves_plugin_blocks_alone():
    from aeo.modules.fixer import insert_link
    yoast = ('<!-- wp:yoast/faq-block {"questions":[{"jsonAnswer":"Blue house plants are rare."}]} -->'
             '<div class="schema-faq"><p class="schema-faq-answer">Blue house plants are rare.</p></div><!-- /wp:yoast/faq-block -->')
    assert insert_link(yoast, "https://example.com/blue-house-plants/", ["blue house plants"]) is None
    group = '<!-- wp:group --><div><!-- wp:paragraph --><p>Our blue house plants.</p><!-- /wp:paragraph --></div><!-- /wp:group -->'
    assert insert_link(yoast + group, "https://example.com/blue-house-plants/", ["blue house plants"])[0].endswith(
        '<p>Our <a class="aeo-link" href="https://example.com/blue-house-plants/">blue house plants</a>.</p><!-- /wp:paragraph --></div><!-- /wp:group -->')


@pytest.mark.parametrize("href", ['/blue-house-plants/', 'https://www.example.com/blue-house-plants', '//example.com/blue-house-plants/'])
def test_insert_link_sees_existing_links_in_any_form(href):
    from aeo.modules.fixer import insert_link
    for quoted in (f'href="{href}"', f"href='{href}'", f"href={href}"):
        raw = f'<p>See <a {quoted}>this</a>. More blue house plants.</p>'
        assert insert_link(raw, "https://example.com/blue-house-plants/", ["blue house plants"], base="https://example.com/post/") is None


def test_anchor_fallbacks_are_whole_phrases():
    from aeo.modules.links import anchors_for
    assert anchors_for({"title": "Snap Traps for Mice", "h1": ""}, "", []) == ["Snap Traps for Mice", "Snap Traps"]
    assert anchors_for({"title": "Love in the Digital Age: Prompts", "h1": ""}, "", []) == ["Love in the Digital Age"]
    assert anchors_for({"title": "Example Shoes for Runners", "h1": ""}, "", ["Example Shoes"]) == []


def test_window_archive_keeps_weekly_windows_by_age(tmp_path, monkeypatch):
    from aeo.searchdata import archive_window, windows_archived
    monkeypatch.setattr(store, "ROOT", tmp_path)
    f = store.data("search", "example.com")
    _csv(f / "gsc_queries.csv", ["page", "query", "clicks", "impressions", "position"],
         [{"page": "https://example.com/a/", "query": "q", "clicks": 1, "impressions": 100, "position": 3}])
    end = date(2026, 6, 1)
    for day in range(0, 200):                                  # a daily-moving API window for 200 days
        e = end + timedelta(days=day)
        store.write_json(f / "meta.json", {"gsc": {"start": str(e - timedelta(days=27)), "end": str(e)}})
        archive_window("example.com")
    ends = [b for _, b, _ in windows_archived("example.com")]
    assert all((b2 - b1).days >= 3 for b1, b2 in zip(ends, ends[1:]))          # one in three, not 200
    assert timedelta(days=140) <= ends[-1] - ends[0] <= timedelta(days=150)


def test_daily_windows_always_leave_a_prior_for_search_console(tmp_path, monkeypatch):
    from aeo.modules.gsc import find_prior
    from aeo.searchdata import archive_window
    monkeypatch.setattr(store, "ROOT", tmp_path)
    f = store.data("search", "example.com")
    _csv(f / "gsc_queries.csv", ["page", "query", "clicks", "impressions", "position"],
         [{"page": "https://example.com/a/", "query": "q", "clicks": 1, "impressions": 100, "position": 3}])
    first = date(2026, 6, 1)
    misses = []
    for day in range(0, 120):
        e = first + timedelta(days=day)
        s = e - timedelta(days=27)
        store.write_json(f / "meta.json", {"gsc": {"start": str(s), "end": str(e)}})
        archive_window("example.com")
        if day >= 40 and find_prior("example.com", s, e, {})[0] is None:
            misses.append(str(e))
    assert misses == []


def test_sibling_index_rows_never_replace_newer_own_inspections():
    from aeo.searchdata import merge_index
    own = [{"url": "https://example.com/a/", "inspected": "2026-11-29", "coverage": "Submitted and indexed"}]
    sib = [{"url": "https://example.com/a/", "inspected": "2026-11-27", "coverage": "Crawled - currently not indexed"},
           {"url": "https://example.com/b/", "inspected": "2026-11-27", "coverage": "URL is unknown to Google"}]
    rows = {r["url"]: r for r in merge_index(own, sib)}
    assert rows["https://example.com/a/"]["coverage"] == "Submitted and indexed" and "https://example.com/b/" in rows


def test_refresh_index_reinspects_once_recent_urls_are_skipped(tmp_path, monkeypatch):
    from aeo import searchdata
    monkeypatch.setattr(store, "ROOT", tmp_path)
    f = store.data("search", "example.com")
    urls = [f"https://example.com/p{i}/" for i in range(6)]
    _csv(f / "gsc_index.csv", searchdata.INDEX_FIELDS,
         [{"url": u, "inspected": "2026-11-29" if i < 4 else "2026-11-01", "verdict": "NEUTRAL", "coverage": "Crawled - currently not indexed"}
          for i, u in enumerate(urls)])
    store.write_json(store.data("audit", "example.com.json"), {norm_url(u): {"url": u} for u in urls})
    asked = []
    monkeypatch.setattr(searchdata, "gsc_property", lambda sess, site: "sc-domain:example.com")
    monkeypatch.setattr(searchdata, "inspect_urls", lambda sess, prop, todo, today, log=print: asked.extend(todo) or [])
    searchdata.refresh_index(SITE, object(), date(2026, 11, 30), limit=2, log=lambda *a: None)
    assert sorted(asked) == urls[4:]                           # the two stale URLs, not the four checked yesterday


def test_gsc_merges_jump_link_urls(tmp_path):
    from aeo.modules.gsc import _clean_rows
    p = tmp_path / "q.csv"
    _csv(p, ["page", "query", "clicks", "impressions", "position"], [
        {"page": "https://example.com/a/", "query": "q", "clicks": 3, "impressions": 100, "position": 4},
        {"page": "https://example.com/a/#faq", "query": "q", "clicks": 2, "impressions": 90, "position": 5},
        {"page": "https://example.com/b/", "query": "r", "clicks": 4, "impressions": 5, "position": 1},
        {"page": "https://example.com/b/#top", "query": "r", "clicks": 4, "impressions": 4, "position": 1}])
    rows = _clean_rows(p)
    assert rows[0] == {"query": "q", "page": "https://example.com/a/", "clicks": 5, "impressions": "100", "position": "4"}
    assert rows[1]["clicks"] == 5                  # never more clicks than impressions (the analyzer would reject the file)


def test_impact_gain_with_zero_baseline_and_changed_pages_out_of_control(tmp_path):
    from aeo.modules.impact import measure
    fields = ["page", "query", "clicks", "impressions", "position"]
    w1, w2 = tmp_path / "w1.csv", tmp_path / "w2.csv"
    _csv(w1, fields, [{"page": "https://example.com/a/", "query": "q", "clicks": 0, "impressions": 50, "position": 12},
                      {"page": "https://example.com/b/", "query": "r", "clicks": 100, "impressions": 4000, "position": 4},
                      {"page": "https://example.com/c/", "query": "s", "clicks": 100, "impressions": 4000, "position": 4}])
    _csv(w2, fields, [{"page": "https://example.com/a/", "query": "q", "clicks": 6, "impressions": 300, "position": 7},
                      {"page": "https://example.com/b/", "query": "r", "clicks": 100, "impressions": 4000, "position": 4},
                      {"page": "https://example.com/c/", "query": "s", "clicks": 300, "impressions": 4000, "position": 2}])
    windows = [(date(2026, 9, 1), date(2026, 9, 28), w1), (date(2026, 10, 10), date(2026, 11, 6), w2)]
    others = [("2026-10-01", "example.com/a"), ("2026-10-02", "example.com/c")]
    m = measure({"date": "2026-10-01", "url": "https://example.com/a/", "type": "fix:internal_links"}, windows, {}, others)
    assert m["lift"] is None and m["click_gain"] == 6.0 and m["control_change"] == 0.0   # c changed too: not in the control


def test_impact_keeps_measured_results(tmp_path, monkeypatch):
    from aeo.modules import impact
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(impact, "publish", lambda ctx, module, site, lines: {"lines": lines})
    frozen = {"date": "2026-01-05", "url": "https://example.com/a/", "type": "fix:faq_schema", "status": "measured", "click_gain": 4.0}
    store.write_json(store.data("impact", "example.com.json"), {"changes": [frozen]})

    class Ctx:
        day = date(2026, 11, 30)
    impact.run(Ctx(), SITE)
    saved = store.read_json(store.data("impact", "example.com.json"))
    assert saved["changes"][0] == frozen and saved["by_type"]["fix:faq_schema"]["click_gain"] == 4.0


def test_split_queries_are_not_also_striking_items():
    from aeo.modules.opportunities import find
    sd = SearchData(domain="x.com", queries=[
        {"page": "https://x.com/a/", "query": "how to grow philodendron", "clicks": 1, "impressions": 400, "position": 7.0},
        {"page": "https://x.com/b/", "query": "how to grow philodendron", "clicks": 0, "impressions": 120, "position": 11.0}])
    assert not find(SITE, sd, {}, {}, covered=set(), covered_queries={"how to grow philodendron"})


def test_revenue_priority_is_separate_from_click_priority():
    from aeo.modules.plan import gap
    unknown = gap("ctr_opportunity", "a", "https://example.com/a/", 28, "", "agent", None)
    zero = gap("ctr_opportunity", "a", "https://example.com/a/", 28, "", "agent", 0)
    valued = gap("ctr_opportunity", "a", "https://example.com/a/", 28, "", "agent", 0.2)
    assert unknown["score"] == zero["score"] == valued["score"] == 180
    assert "revenue_score" not in unknown and zero["revenue_score"] == 0
    assert valued["adjusted_monthly_value"] == 3.0 and valued["revenue_score"] == 36.0


def test_invalid_visit_values_are_rejected():
    import pytest
    from aeo.config import Site
    for value in (True, -1, float("nan"), float("inf"), "0.02"):
        with pytest.raises(ValueError, match="value_per_visit"):
            Site(domain="example.com", value_per_visit=value)
