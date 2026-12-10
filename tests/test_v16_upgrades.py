"""Unit tests for v16 upgrades:
- Anthropic prompt caching (_system_param)
- Internal PageRank hub scoring (aeo/modules/links.py, body links only)
- First-Hand Evidence Vault (aeo/evidence.py)
- Cloudflare Edge 410 Index-Bloat Analyzer (infra/cloudflare_bloat.py)
- Dashboard Optimization Lab payload & strict CSP safety (aeo/site.py)
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from aeo import evidence, llm, site, store
from aeo.modules import links
from aeo.wp import WordPress
import infra.cloudflare_bloat as cf_bloat


def test_anthropic_system_param_caches_large_prompts():
    short = "Short system prompt."
    assert llm._system_param(short) == short
    long_prompt = "A" * 1100
    cached = llm._system_param(long_prompt)
    assert isinstance(cached, list)
    assert cached[0]["type"] == "text"
    assert cached[0]["text"] == long_prompt
    assert cached[0]["cache_control"] == {"type": "ephemeral"}


def test_helper_php_keeps_v4_contract_without_a_purge_route():
    """v17 (C26.F): the purge route was never reachable (helper stays v4, the engine never passed a URL) and is removed."""
    php = Path("infra/wordpress/aeo-engine-helper.php").read_text(encoding="utf-8")
    assert "define('AEO_ENGINE_HELPER_VERSION', 4);" in php
    assert re.search(r"'features'\s*=>\s*array\('keep_modified',\s*'seo_meta',\s*'robots',\s*'redirects'\)", php)
    assert "'/purge-cache'" not in php and "purge_cache" not in php
    assert "x_aeo_keep_modified" in php
    assert not hasattr(WordPress, "purge_cache")


def test_internal_pagerank_ranks_linked_hub_and_ignores_related_chrome():
    pages = {
        "example.com/hub": {"url": "https://example.com/hub/", "links": []},
        "example.com/a": {
            "url": "https://example.com/a/",
            "links": ["https://example.com/hub/"],
            "related_links": ["https://example.com/chrome/"],
        },
        "example.com/b": {
            "url": "https://example.com/b/",
            "links": ["https://example.com/hub/"],
            "related_links": ["https://example.com/chrome/"],
        },
        "example.com/chrome": {"url": "https://example.com/chrome/", "links": []},
    }
    pr = links.internal_pagerank(pages)
    assert pr["example.com/hub"] == 1.0
    assert pr["example.com/hub"] > pr["example.com/a"]
    # related_links chrome must NOT boost PageRank (R5)
    assert pr["example.com/chrome"] == pr["example.com/a"]


def test_evidence_vault_add_dedupe_ingest_and_match(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    domain = "demo.example.com"
    e1, created1 = evidence.add(domain, "Measured 42 dB noise floor on the Pro nozzle after 30 days.",
                                topics=["misting", "nozzle"], kind="measurement", day=date(2026, 12, 10))
    e2, created2 = evidence.add(domain, "Measured 42 dB noise floor on the Pro nozzle after 30 days.",
                                topics=["misting", "nozzle"], kind="measurement", day=date(2026, 12, 10))
    assert created1 is True
    assert created2 is False
    assert e1["id"] == e2["id"]
    assert len(evidence.load(domain)) == 1

    rec = {
        "id": "r-123",
        "url": "https://demo.example.com/best-patio-misters/",
        "evidence_needed": [{"id": "e1", "kind": "experience", "anchor": "Brass Nozzles"}],
        "approved": {"evidence": {"e1": "Tested brass nozzles at 60 PSI in 98F Arizona heat for 6 weeks."}},
    }
    added = evidence.ingest_approval(domain, rec, day=date(2026, 12, 10))
    assert added == 1
    hits = evidence.match(domain, "brass nozzle patio mister pressure test", limit=3)
    assert len(hits) >= 1
    assert "60 PSI" in hits[0]["text"]


def test_cloudflare_bloat_analyzer_guards_sitemap_overlap(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    domain = "example.com"
    (tmp_path / "data" / "crawl").mkdir(parents=True)
    (tmp_path / "data" / "crawl" / f"{domain}.json").write_text(
        json.dumps({"sitemap_urls": ["example.com/author/jane", "example.com/best-gear"]}),
        encoding="utf-8",
    )
    (tmp_path / "data" / "search" / domain).mkdir(parents=True)
    (tmp_path / "data" / "search" / domain / "bing_crawl_issues.csv").write_text(
        "url,status\n"
        "https://example.com/tag/old-tag/,404\n"
        "https://example.com/tag/another-tag/,404\n"
        "https://example.com/author/bob/,404\n"
        "https://example.com/?replytocom=99,404\n"
        "https://example.com/b/?replytocom=98,410\n",
        encoding="utf-8",
    )
    summary = cf_bloat.summarize_bloat(domain)
    by_pat = {r["pattern"]: r for r in summary["patterns"]}
    assert by_pat["path:/tag/"]["candidate"] is True
    assert by_pat["path:/tag/"]["sitemap_overlap"] == 0
    assert by_pat["query:replytocom"]["candidate"] is True
    assert by_pat["query:replytocom"]["expression"] == 'any(http.request.uri.args.names[*] == "replytocom")'
    assert by_pat["path:/author/"]["candidate"] is False          # a sitemap URL matches the expression
    assert not hasattr(cf_bloat, "build_ruleset_expression")      # report only (C26.F)


def test_site_collect_includes_v16_optimization_lab_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "sites.yaml").write_text(
        "sites:\n  - name: Demo\n    domain: demo.example.com\n",
        encoding="utf-8",
    )
    (tmp_path / "data" / "links").mkdir(parents=True)
    (tmp_path / "data" / "links" / "demo.example.com.json").write_text(
        json.dumps({"top_hubs": [{"url": "https://demo.example.com/hub/", "pagerank": 1.0, "inlinks": 12}]}),
        encoding="utf-8",
    )
    (tmp_path / "data" / "search" / "demo.example.com").mkdir(parents=True)
    (tmp_path / "data" / "search" / "demo.example.com" / "bing_crawl_issues.csv").write_text(
        "url,status\nhttps://demo.example.com/tag/junk/,404\nhttps://demo.example.com/tag/old/,404\n",
        encoding="utf-8",
    )
    evidence.add("demo.example.com", "Real hands-on bench test result.", topics=["hub"], kind="experience", day=date(2026, 12, 10))
    payload = site.collect(date(2026, 12, 10))
    assert payload["links_hubs"]["demo.example.com"][0]["pagerank"] == 1.0
    assert payload["bloat"]["demo.example.com"]["candidates"] == 2
    assert payload["bloat"]["demo.example.com"]["patterns"][0]["pattern"] == "path:/tag/"
    assert len(payload["evidence_vault"]["demo.example.com"]) == 1
    assert "portfolio" in payload["autonomy_stats"]
