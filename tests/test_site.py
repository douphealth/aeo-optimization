"""The dashboard build: reads only local files, tolerates every missing input."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from aeo import site, store

SITES_YAML = """
repository: example/aeo
timezone: UTC
owner: sam
engines:
  chatgpt: {provider: openai, model: gpt-6-luna}
sites:
  - domain: example.com
    name: Example
    topics: [plants]
  - domain: other.org
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def test_build_with_no_data_at_all(home, tmp_path):
    out = site.build(tmp_path / "dist", today=date(2026, 11, 30))
    for name in ("index.html", "app.css", "app.js", "data.json", "_headers", "robots.txt"):
        assert (out / name).exists(), name
    data = json.loads((out / "data.json").read_text(encoding="utf-8"))
    assert data["sites"] == [] and data["pages"] == [] and data["portfolio"]["score"] is None
    assert "noindex" in (out / "_headers").read_text()
    assert "Disallow: /" in (out / "robots.txt").read_text()


def test_build_with_synthetic_data(home, tmp_path):
    _write(home / "sites.yaml", SITES_YAML)
    audit = {
        "example.com/a": {"url": "https://example.com/a/", "kind": "article", "score": 62, "parts": {"crawl": 100},
                          "issues": [{"code": "no_direct_answer", "category": "answer", "points": 15, "message": "m", "fix": "f", "owner": "agent", "auto": "answer_box"}],
                          "demand": 40, "title": "A", "links": ["x"], "intro": "long intro", "faq_pairs": [{"q": 1}]},
        "example.com": {"url": "https://example.com/", "kind": "home", "score": 90, "issues": [], "demand": 0},
    }
    _write(home / "data/audit/example.com.json", json.dumps(audit))
    _write(home / "data/crawl/example.com.json", json.dumps({
        "updated": "2026-11-30", "blocked_ai": ["CCBot"], "robots_text": "User-agent: CCBot\nDisallow: /\n",
        "sitemap_urls": ["example.com/a", "example.com/b"], "llms_urls": ["example.com/a"], "llms_status": 200,
        "rows": {"https://example.com/a/|GPTBot": {"status": 200, "shell": True}, "https://example.com/a/|Googlebot": {"status": 200, "shell": False}}}))
    _write(home / "data/actions.json", json.dumps([
        {"id": 1, "site": "example.com", "action": "edit /a", "source": "alert", "owner": "agent", "status": "open", "added": "2026-11-29", "impact": 2},
        {"id": 2, "site": "example.com", "action": "old", "source": "alert", "owner": "agent", "status": "done", "added": "2026-10-01", "done": "2026-10-02"}]))
    _write(home / "data/alerts/example.com.jsonl", json.dumps({"date": "2026-11-29", "type": "LOST NAME", "engine": "chatgpt", "question": "q"}) + "\n")
    answers = [
        {"engine": "chatgpt", "qid": "q1", "question": "What is Example?", "monitor": "brand", "created": "2026-11-30T05:00:00",
         "text": "Example is " + "x" * 600, "citations": [{"url": "https://example.com/a/"}, {"url": "https://rival.net/b"}], "named": True, "cited": True, "error": ""},
        {"engine": "chatgpt", "qid": "q2", "question": "best plants", "monitor": "buyer", "created": "2026-11-30T05:01:00",
         "text": "", "citations": [], "named": False, "cited": False, "error": "HTTP 500"},
    ]
    _write(home / "data/answers/example.com/2026-11-30.jsonl", "\n".join(json.dumps(a) for a in answers) + "\n")
    _write(home / "data/search/example.com/gsc_daily.csv", "date,clicks,impressions,position\n2026-11-01,3,40,9\n2026-11-02,5,60,8\n")
    _write(home / "data/search/example.com/ga4_sources.csv", "source,medium,channel,sessions\nchatgpt.com,referral,AI,7\nbing,organic,Organic,90\n")
    _write(home / "data/panel/example.com.yaml", "questions:\n  - {id: q1, text: What is Example?, monitor: brand}\nproposals: []\n")
    _write(home / "data/targets/example.com.json", json.dumps({"rows": [{"url": "https://rival.net/b", "priority": "P1", "score": 20}]}))
    _write(home / "data/opportunities/example.com.json", "{not json")   # broken file must not break the build
    _write(home / "reports/2026-11-30/crawler.md", "# crawler\n")

    out = site.build(tmp_path / "dist", mirror=[str(tmp_path / "public")], today=date(2026, 11, 30))
    data = json.loads((out / "data.json").read_text(encoding="utf-8"))
    assert (tmp_path / "public" / "data.json").exists()

    assert [s["domain"] for s in data["sites"]] == ["example.com", "other.org"]
    ex = data["sites"][0]
    assert ex["pages"] == 2 and ex["score"] == 76.0
    assert ex["crawler"]["blocked_ai"] == ["CCBot"] and ex["crawler"]["shells"] == {"GPTBot": 1}
    assert ex["crawler"]["robots"]["CCBot"] is False and ex["crawler"]["robots"]["GPTBot"] is True
    assert ex["crawler"]["llms_coverage"] == 0.5
    assert ex["answers7"] == {"answers": 1, "named": 1, "cited": 1, "named_rate": 1.0, "cited_rate": 1.0}
    assert ex["search"]["ai_referrals"] == 7 and ex["search"]["clicks_28"] == 8
    assert ex["master"] == "https://github.com/example/aeo/blob/main/master/example.com.md"

    page = next(p for p in data["pages"] if p["url"].endswith("/a/"))
    assert "links" not in page and "intro" not in page and "faq_pairs" not in page
    assert data["queue"][0]["auto"] == "answer_box" and data["queue"][0]["impact"] > 15
    assert [a["id"] for a in data["actions"]] == [1]   # old done actions are left out

    matrix = data["answers"]["example.com"]["matrix"]
    brand = next(q for q in matrix if q["qid"] == "q1")
    assert len(brand["cells"]["chatgpt"]["snippet"]) == 300
    assert data["answers"]["example.com"]["engines"]["chatgpt"]["d7"]["errors"] == 1
    assert {"domain": "rival.net", "count": 1, "count7": 1} in data["answers"]["example.com"]["top_domains"]

    assert data["alerts"][0]["type"] == "LOST NAME" and data["portfolio"]["alerts7"] == 1
    assert data["targets"][0]["priority"] == "P1"
    assert data["opportunities"] == []
    assert data["reports"][0]["files"][0]["url"].endswith("reports/2026-11-30/crawler.md")
    assert data["engines"][0]["name"] == "chatgpt"
