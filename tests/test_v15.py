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
