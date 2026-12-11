"""v20 (C29.G): measurement wording. Crawl access, index eligibility, sampled answers, referrals and revenue are separate
labelled categories; llms.txt, special AI markup and chunking are never presented as Google levers."""
from __future__ import annotations

import re
from pathlib import Path

from aeo import aimeasure, store
from aeo.modules import weekly

ROOT = Path(__file__).resolve().parents[1]


def test_every_ai_figure_has_one_category_and_the_five_stay_apart():
    sec = aimeasure.section(type("C", (), {"ai_off": True, "ai_provider": "none", "ai_sampling": {}})())
    cats = sec["categories"]
    assert set(aimeasure.METRICS) <= set(cats)                       # no figure without a category
    for c in (aimeasure.CRAWL, aimeasure.INDEX, aimeasure.ANSWERS, aimeasure.REFERRALS, aimeasure.REVENUE):
        assert c in cats.values()
    assert cats["crawler.ai_bots"] != cats["aivis.eligibility"]       # crawl access is not index eligibility
    assert cats["geo.answer_extraction"] == aimeasure.ON_PAGE
    assert "llms.txt" in sec["google"] and "not Google ranking levers" in sec["google"]


def test_weekly_reports_index_crawl_and_the_on_page_heuristic_as_separate_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("geo", "ex.com.json"), {"ai_visibility": {
        "status": "too_few", "sessions": 2, "prior_sessions": 1, "period": {"end": "2026-12-10"},
        "eligible": {"checked": 10, "eligible": 3, "index_and_crawl": 7, "answer_first": 4}}})
    lines, _ = weekly.ai_visibility_lines("ex.com")
    text = "\n".join(lines)
    assert "Index eligibility + crawl access: 7 of 10" in text
    assert "Answer-first lead: 4 of 10 (on-page heuristic, not a Google requirement)" in text
    assert "Eligible for AI answers" not in text


LEVER = re.compile(r"(llms\.txt|chunk(ing)?|ai[- ]markup|schema for ai)[^\n\"]{0,80}\b(boost|improv|help)s?\b[^\n\"]{0,40}"
                   r"\b(google|ranking|rank)", re.I)


def test_no_engine_text_presents_llms_txt_markup_or_chunking_as_a_google_lever():
    hits = []
    for p in list((ROOT / "aeo").rglob("*.py")) + list((ROOT / "aeo" / "dashboard").rglob("*.js")) + [ROOT / "README.md"]:
        if "vendor" in p.parts:
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if LEVER.search(line) and not re.search(r"\b(not|never|no|ignores|neither)\b", line, re.I):
                hits.append(f"{p.relative_to(ROOT)}:{n}")
    assert hits == []
