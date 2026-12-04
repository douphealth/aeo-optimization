"""An owner-written SEO title/description is measured, not re-asked: gsc.recent_seo_meta lists those pages."""
import json
from datetime import date

import pytest

from aeo import store
from aeo.modules import gsc

DAY = date(2026, 12, 20)


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path, raising=False)
    monkeypatch.setattr(store, "data", lambda *p: tmp_path.joinpath("data", *p))
    return tmp_path


def test_only_applied_unreverted_recent_writes_count(home):
    rows = [
        {"date": "2026-12-10", "url": "https://a.com/x/", "fix": "seo_meta", "result": "live"},
        {"date": "2026-12-10", "url": "https://a.com/refused/", "fix": "seo_meta", "result": "refused"},
        {"date": "2026-12-10", "url": "https://a.com/rev/", "fix": "seo_meta", "result": "live", "reverted": "2026-12-11"},
        {"date": "2026-11-01", "url": "https://a.com/old/", "fix": "seo_meta", "result": "live"},
        {"date": "2026-12-10", "url": "https://a.com/link/", "fix": "internal_links", "result": "live"},
    ]
    p = home / "data" / "fixes" / "a.com.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(rows), encoding="utf-8")
    assert gsc.recent_seo_meta("a.com", DAY) == {gsc.norm_url("https://a.com/x/")}


def test_missing_file_is_empty(home):
    assert gsc.recent_seo_meta("none.com", DAY) == set()
