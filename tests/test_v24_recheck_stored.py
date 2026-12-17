"""v24: recheck_stored fetches each page once past page caches, however many of its fix records wait for a look
(2026-12-16: 32 records on 27 pages)."""
from aeo import store
from aeo.http import Fetched
from aeo.modules import fixer
from test_fixer_v12_speed import DAY, SITE


def test_two_records_on_one_page_share_one_cache_bypassing_fetch(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    target, url = "https://example.com/t/", "https://example.com/p/"
    recs = [{"date": "2026-12-08", "url": url, "fix": "internal_links", "target": target, "result": "saved", "detail": "d"},
            {"date": "2026-12-08", "url": url, "fix": "internal_links", "target": "https://example.com/u/",
             "result": "saved", "detail": "d"}]
    store.write_json(store.data("fixes", "example.com.json"), recs)
    calls = []

    def fetch(u, ua):
        calls.append(u)
        return Fetched(url=u, status=200, text=f'<a href="{target}">t</a> <a href="https://example.com/u/">u</a>')
    monkeypatch.setattr(fixer, "fetch_as", fetch)
    got = fixer.recheck_stored(SITE, DAY, workers=1)
    assert len(calls) == 1 and calls[0].startswith(url + "?")          # origin/main: 2 fetches
    assert got["rechecked"] == 2 and got["live"] == 2
    assert [h.get("rechecked") for h in store.read_json(store.data("fixes", "example.com.json"))] == [str(DAY)] * 2
