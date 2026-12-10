"""Engine v15 (docs/engine-contracts.md C25): fixes from the audit of the first v12-v14 production run
(data/runs/2026-12-10-morning.json). No network."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from aeo import store
from aeo.config import Config, Site, norm_url
from aeo.modules import fixer
from aeo.page import parse

D = "a.com"
P = "https://a.com"
SITE = Site(domain=D, name="A Site", brand_names=["A Site"])
DAY = date(2026, 12, 10)
ROOT = Path(__file__).resolve().parents[1]
FILLER = "<p>" + " ".join(["Plain words about watering and light for indoor plants."] * 40) + "</p>"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


def page(body: str, outside: str = "") -> str:
    return (f"<html><head><title>T</title></head><body><header><nav><a href=\"{P}/\">Home</a></nav></header>{outside}"
            f"<main><article><div class=\"entry-content\">{body}</div></article></main></body></html>")


# ---------------- C25.1: the engine's own Related line is copy, never chrome ----------------

def test_engine_related_line_is_seen_by_the_live_check_and_the_link_graph():
    raw = FILLER + "<p>" + " ".join(["More plain words about soil and pots for houseplants today."] * 3) + "</p>"
    got = fixer.related_line(raw, f"{P}/target/", "Target Title", base=f"{P}/source/")
    assert got, "a Related line fits after the long paragraph"
    html_ = page(got[0])
    facts = parse(f"{P}/source/", html_)
    assert f"{P}/target/" in facts.content_links and f"{P}/target/" in facts.internal_links
    assert "Related: Target Title" in facts.main_text
    rec = {"fix": "internal_links", "url": f"{P}/source/", "target": f"{P}/target/"}
    assert fixer.visible(rec, html_)
    # WordPress's rendered content (the REST fallback for walled pages) has no article wrapper at all
    assert fixer.visible(rec, got[0])


def test_related_posts_boxes_stay_out_of_the_copy_but_their_links_count_in_the_graph():
    box = f'<div class="yarpp yarpp-related"><a href="{P}/other/">Other post with a long title</a></div>'
    facts = parse(f"{P}/source/", page(FILLER + box))
    assert "Other post" not in facts.main_text
    assert f"{P}/other/" in facts.internal_links          # a real link Google follows: not an orphan
    assert f"{P}/other/" not in facts.content_links
    # an engine link is "live" only when the copy holds it: a related-posts box or a menu never stands in for it
    rec = {"fix": "internal_links", "url": f"{P}/source/", "target": f"{P}/other/"}
    assert not fixer.visible(rec, page(FILLER + box))
    menu = f'<div class="menu"><a href="{P}/other/">Other</a></div>'
    assert not fixer.visible(rec, page(FILLER, outside=menu))


def test_engine_classes_are_never_chrome_but_real_chrome_still_is():
    from bs4 import BeautifulSoup
    from aeo.page import _chrome_kind
    soup = BeautifulSoup('<p class="aeo-related">x</p><div class="aeo-summary">y</div><div id="aeo-related">z</div>'
                         '<div class="share-bar">s</div><div class="crp_related">r</div><div class="aeo-related menu">m</div>',
                         "html.parser")
    kinds = [_chrome_kind(t) for t in soup.find_all(True)]
    assert kinds == ["", "", "", "chrome", "related", "chrome"]


# ---------------- C25.2: owner fix switches are deltas on top of sites.yaml ----------------

def _real_yaml_list(domain: str) -> list[str]:
    from aeo.config import load
    cfg = load(ROOT / "sites.yaml")
    site = next(s for s in cfg.sites if s.domain == domain)
    return cfg.fixes_for(site)


def test_plantastichaven_gets_every_kind_sites_yaml_added_after_the_owner_switch(home):
    """The real case: on 2026-12-04 the owner enabled internal_links; _switch copied sites.yaml's list of that moment
    ([internal_links, affiliate_rel, meta_trim, internal_redirect, duplicate_draft]) into settings.json, and every kind
    sites.yaml added later (internal_404, content_tier_a, demand_draft, seo_description, seo_title) stayed off there."""
    from aeo import control
    from aeo.config import Config, Site
    decision = json.loads((ROOT / "control" / "decisions" / "d-e0232587e1.json").read_text(encoding="utf-8"))
    assert decision["target"] == "plantastichaven.com:internal_links" and decision["decision"] == "enable"
    store.write_json(store.path("control", "decisions", "d-e0232587e1.json"), decision)
    store.write_json(store.data("control", "applied.json"), {"applied": [{"id": "d-e0232587e1"}]})
    legacy = ["affiliate_rel", "meta_trim", "internal_redirect", "duplicate_draft", "internal_links"]   # settings.json at 2260677
    store.write_json(store.path("control", "settings.json"), {"paused": [], "fixes": {"plantastichaven.com": legacy}})
    yaml_list = _real_yaml_list("plantastichaven.com")
    assert {"internal_404", "content_tier_a", "demand_draft", "seo_description", "seo_title"} <= set(yaml_list)
    cfg = Config(sites=[Site(domain="plantastichaven.com", name="P", auto_fix=list(yaml_list))])
    control.apply_settings(cfg)
    assert set(cfg.fixes_for(cfg.sites[0])) == set(yaml_list)          # nothing the owner switched is lost, nothing frozen
    assert control.legacy_deltas("plantastichaven.com", legacy, yaml_list) == {"enable": ["internal_links"], "disable": []}
    # a later yaml change reaches the site; the owner's enable still holds when yaml drops the kind
    cfg2 = Config(sites=[Site(domain="plantastichaven.com", name="P", auto_fix=[f for f in yaml_list if f != "internal_links"])])
    control.apply_settings(cfg2)
    assert "internal_links" in cfg2.fixes_for(cfg2.sites[0])


def test_the_committed_settings_hold_deltas_that_give_plantastichaven_its_yaml_kinds():
    from aeo import control
    raw = json.loads((ROOT / "control" / "settings.json").read_text(encoding="utf-8"))
    for domain, entry in raw["fixes"].items():
        assert isinstance(entry, dict) and set(entry) <= {"enable", "disable"}, domain
    yaml_list = _real_yaml_list("plantastichaven.com")
    eff = control.effective(yaml_list, control.deltas(raw["fixes"]["plantastichaven.com"], "plantastichaven.com", yaml_list))
    assert set(eff) == set(yaml_list)


def test_an_owner_disable_wins_over_sites_yaml_and_switches_write_deltas(home):
    from aeo import control
    from aeo.config import Config, Site
    cfg = Config(sites=[Site(domain="a.com", name="A", auto_fix=["internal_links", "meta_trim"])])
    control.apply_settings(cfg)
    control.record("fix", "a.com:meta_trim", "disable", cfg=cfg)
    control.record("fix", "a.com:seo_title", "enable", cfg=cfg)
    assert control.settings()["fixes"]["a.com"] == {"enable": ["seo_title"], "disable": ["meta_trim"]}
    control.apply_settings(cfg)
    assert cfg.fixes_for(cfg.sites[0]) == ["internal_links", "seo_title"]
    cfg.sites[0]._yaml_auto_fix = ["internal_links", "meta_trim", "internal_404"]     # sites.yaml gains a kind later
    control.apply_settings(cfg)
    assert cfg.fixes_for(cfg.sites[0]) == ["internal_links", "internal_404", "seo_title"]
    control.record("fix", "a.com:meta_trim", "enable", cfg=cfg)
    assert control.settings()["fixes"]["a.com"] == {"enable": ["meta_trim", "seo_title"], "disable": []}


def test_a_legacy_list_with_a_logged_disable_keeps_the_disable(home):
    from aeo import control
    store.write_json(store.path("control", "decisions", "d-1.json"),
                     {"id": "d-1", "at": "2026-12-01T00:00:00.000Z", "kind": "fix", "target": "a.com:faq_schema", "decision": "disable"})
    store.write_json(store.data("control", "applied.json"), {"applied": [{"id": "d-1"}]})
    # stored: yaml of that day minus faq_schema; yaml later gained meta_trim; the owner hand-added answer_box
    got = control.legacy_deltas("a.com", ["internal_links", "answer_box"], ["internal_links", "faq_schema", "meta_trim"])
    assert got == {"enable": ["answer_box"], "disable": ["faq_schema"]}
    assert control.effective(["internal_links", "faq_schema", "meta_trim"], got) == ["internal_links", "meta_trim", "answer_box"]


def test_the_dashboard_shows_the_effective_list(home):
    from aeo import site as dash
    store.write_json(store.path("control", "settings.json"), {"paused": [], "fixes": {"a.com": {"enable": ["seo_title"], "disable": ["meta_trim"]}}})
    got = dash._control([{"domain": "a.com", "auto_fix": ["internal_links", "meta_trim"]}])
    assert got["fixes"]["a.com"] == ["internal_links", "seo_title"]
