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
    headers = (out / "_headers").read_text()
    assert "noindex" in headers
    assert "Content-Security-Policy:" in headers and "connect-src 'self'" in headers and "script-src 'self';" in headers
    assert "unsafe-inline" not in headers and "unsafe-eval" not in headers
    assert "Disallow: /" in (out / "robots.txt").read_text()
    # the control-plane keys exist and are empty, never errors (docs/control-and-refresh.md)
    assert data["refreshes"] == []
    assert data["decisions"] == {"pending": [], "applied": []}
    assert data["control"] == {"paused": [], "fixes": {}}
    assert data["setup"]["missing"] == [] and data["setup"]["wordpress"] == [] and data["setup"]["checked"] is None
    assert all(i["set"] is None for i in data["setup"]["items"])     # unknown, not "missing"
    assert data["schedule"]["slots"] == [] and data["schedule"]["next"] == [] and data["schedule"]["week"] == []
    assert data["activity"]["fixes_saved"] is None and data["activity"]["bing_submitted"] is None
    assert data["activity"]["refreshes_published"] is None and data["activity"]["actions_closed"] == 0
    assert data["weekly"] == {} and data["run_history"] == []
    assert data["portfolio"]["google"] is None and data["portfolio"]["bing"] is None and data["portfolio"]["ai"] is None
    assert data["portfolio"]["index_prior"] is None


def test_dashboard_assets_stay_safe():
    """No inline code (the CSP forbids it) and no innerHTML: refresh HTML goes through the sanitizer only."""
    js = (site.ASSETS / "app.js").read_text(encoding="utf-8")
    html = (site.ASSETS / "index.html").read_text(encoding="utf-8")
    import re
    assert not re.search(r"\.(innerHTML|outerHTML)\b|insertAdjacentHTML\s*\(|document\.write\s*\(|\beval\s*\(|new Function\b", js)
    assert "<script>" not in html and " style=" not in html and "onclick=" not in html
    assert "https://" not in html.replace("https://github.com", "")   # no CDN, font or outside script
    for tag in ("P", "H2", "H3", "H4", "UL", "OL", "LI", "STRONG", "EM", "A", "TABLE", "THEAD", "TBODY", "TR", "TH", "TD", "BR"):
        assert f'"{tag}"' in js.split("const KEEP")[1].split("]);")[0]
    assert '"SCRIPT"' in js and '"IFRAME"' in js and '"IMG"' in js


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


WORKFLOW = """
on:
  schedule:
    - cron: "10 4 * * *"    # morning slot: 06:10 Athens (winter)
    - cron: "30 15 * * *"   # afternoon slot: publish-to-index
  workflow_dispatch:
jobs:
  run:
    steps:
      - name: Run
        env:
          SLOT: ${{ github.event_name == 'workflow_dispatch' && inputs.slot || (github.event.schedule == '30 15 * * *' && 'afternoon' || 'morning') }}
"""


def test_control_plane_payload(home, tmp_path):
    _write(home / "sites.yaml", SITES_YAML.replace("timezone: UTC", "timezone: Europe/Athens") + "auto_fix: [faq_schema]\n")
    _write(home / "data/refresh/example.com.json", json.dumps({"items": [
        {"id": "r-1-20261120", "status": "published", "created": "2026-11-20", "url": "https://example.com/a/",
         "result": {"date": "2026-11-26", "status": "live"}},
        {"id": "r-2-20261130", "status": "drafted", "created": "2026-11-30", "url": "https://example.com/b/",
         "ops": [{"op": "replace_paragraph", "match": "x", "html": "<p>y</p>"}]}]}))
    _write(home / "data/refresh/other.org.json", json.dumps({"items": [{"id": "r-3-20261125", "status": "approved", "created": "2026-11-25"}]}))
    _write(home / "data/refresh/broken.json", "{not json")
    _write(home / "control/decisions.json", json.dumps({"decisions": [
        {"id": "d-1", "at": "2026-11-28T10:00:00Z", "kind": "action", "target": "1", "decision": "done", "by": "owner"},
        {"id": "d-2", "at": "2026-11-29T10:00:00Z", "kind": "refresh", "target": "r-2-20261130", "decision": "approve"},
        {"id": "d-3", "at": "2026-11-30T09:00:00Z", "kind": "site", "target": "other.org", "decision": "pause"},
        {"kind": "site", "target": "x", "decision": "pause"}]}))     # no id: ignored
    _write(home / "data/control/applied.json", json.dumps({"applied": [
        {"id": "d-1", "at": "2026-11-28T10:00:00Z", "applied": "2026-11-29", "kind": "action", "target": "1", "decision": "done", "result": "action 1 closed"}]}))
    _write(home / "control/settings.json", json.dumps({"paused": ["other.org"], "fixes": {"example.com": ["faq_schema", "refresh"]}}))
    _write(home / "data/connections.json", json.dumps({
        "checked": "2026-11-30", "problems": [{"kind": "bing", "sites": ["other.org"], "text": "Bing: 1 site(s) on data up to 12 days old"}],
        "secrets_in_this_run": {"GSC_SERVICE_ACCOUNT_JSON": True, "BING_API_KEY": True, "OPENAI_API_KEY": False, "ANTHROPIC_API_KEY": False},
        "sites": {"example.com": {"gsc": {"status": "ok"}, "bing": {"status": "stale"},
                                  "wordpress": {"secret": "WP_AUTH_EXAMPLE_COM", "set_in_this_run": False}}}}))
    _write(home / ".github/workflows/aeo-autopilot.yml", WORKFLOW)
    _write(home / "data/bing/submitted/example.com.csv", "url,submitted,modified\nhttps://example.com/a/,2026-11-29,\nhttps://example.com/b/,2026-10-01,\n")
    _write(home / "reports/2026-11-30/weekly-draft-example.com.md", "Next 3 actions\n1. do x\n")

    data = site.collect(date(2026, 11, 30))

    assert [r["id"] for r in data["refreshes"]] == ["r-2-20261130", "r-3-20261125", "r-1-20261120"]   # newest first
    assert data["refreshes"][1]["site"] == "other.org"                     # filled in from the file name
    dec = data["decisions"]
    assert [d["id"] for d in dec["pending"]] == ["d-3", "d-2"]               # not applied yet, newest first
    assert [d["id"] for d in dec["applied"]] == ["d-1"]
    assert dec["applied"][0]["result"] == "action 1 closed" and dec["applied"][0]["by"] == "owner"
    assert data["control"] == {"paused": ["other.org"], "fixes": {"example.com": ["faq_schema", "refresh"]}}
    ex, other = data["sites"]
    assert ex["fixes"] == ["faq_schema", "refresh"] and other["fixes"] == ["faq_schema"]   # control overrides sites.yaml
    assert other["paused"] is True and ex["paused"] is False
    assert ex["data_status"] == {"gsc": "ok", "bing": "stale"}
    assert ex["refreshes"] == {"published": 1, "drafted": 1}

    setup = data["setup"]
    assert setup["checked"] == "2026-11-30" and setup["ai_connected"] is False
    assert "OPENAI_API_KEY" in setup["missing"] and "WP_AUTH_EXAMPLE_COM" in setup["missing"]
    assert "GSC_SERVICE_ACCOUNT_JSON" not in setup["missing"]
    assert next(i for i in setup["items"] if i["secret"] == "GEMINI_API_KEY")["set"] is None   # not checked: unknown, not missing
    assert setup["items"][0]["command"].endswith("setup_secrets.py --search")
    assert setup["problems"][0]["sites"] == ["other.org"]

    sched = data["schedule"]
    assert [(s["slot"], s["utc"], s["local"]) for s in sched["slots"]] == [("morning", "04:10", "06:10"), ("afternoon", "15:30", "17:30")]
    assert sched["next"][0]["at"].startswith("2026-11-30T04:10") and sched["next"][1]["slot"] == "afternoon"
    assert sched["next"][1]["steps"] == ["publish-index"]
    monday = next(w for w in sched["week"] if w["day"] == "Monday")
    assert "gsc" in monday["morning"] and "weekly" in monday["morning"] and monday["afternoon"] == ["publish-index"]
    assert "gsc" not in next(w for w in sched["week"] if w["day"] == "Tuesday")["morning"]
    assert sched["url"] == "https://github.com/example/aeo/actions/workflows/aeo-autopilot.yml"

    act = data["activity"]
    assert act["bing_submitted"] == 1 and act["refreshes_published"] == 1 and act["fixes_saved"] is None
    assert data["weekly"]["date"] == "2026-11-30" and data["weekly"]["drafts"][0]["published"] is False
    assert data["weekly"]["drafts"][0]["text"].startswith("Next 3 actions")


def test_applied_ids_as_a_plain_list(home):
    _write(home / "control/decisions.json", json.dumps({"decisions": [{"id": "d-1", "kind": "action", "target": "1", "decision": "done"},
                                                                      {"id": "d-2", "kind": "action", "target": "2", "decision": "dismiss"}]}))
    _write(home / "data/control/applied.json", json.dumps(["d-2"]))
    dec = site.collect(date(2026, 11, 30))["decisions"]
    assert [d["id"] for d in dec["pending"]] == ["d-1"] and [d["id"] for d in dec["applied"]] == ["d-2"]


def test_search_windows_never_invent_a_prior(home):
    _write(home / "sites.yaml", SITES_YAML)
    rows = "\n".join(f"{date(2026, 10, 1).fromordinal(date(2026, 10, 1).toordinal() + i)},{i % 3},10,5" for i in range(60))
    _write(home / "data/search/example.com/gsc_daily.csv", "date,clicks,impressions,position\n" + rows + "\n")
    _write(home / "data/search/example.com/bing_daily.csv", "date,clicks,impressions\n2026-11-20,4,40\n2026-11-28,6,50\n")
    data = site.collect(date(2026, 11, 30))
    s = data["sites"][0]["search"]
    g, b = s["google"], s["bing"]
    assert g["end"] == "2026-11-29" and g["days"] == 28
    assert g["clicks"] == sum(i % 3 for i in range(32, 60)) and g["prior"] == sum(i % 3 for i in range(4, 32))
    assert b["clicks"] == 10 and b["prior"] is None                        # the file does not reach back 56 days
    assert len(s["daily"]["google"]["clicks"]) == 90 and s["daily"]["google"]["clicks"][0] is None
    assert s["daily"]["bing"]["clicks"][-1] == 6 and s["daily"]["bing"]["clicks"][-2] == 0   # a gap inside the range is 0
    assert s["ai"] is None                                                  # GA4 not connected: missing, not 0
    assert data["portfolio"]["google"]["prior"] is not None and data["portfolio"]["bing"]["prior"] is None
    assert data["sites"][1]["search"]["google"] is None                     # other.org has no data at all
