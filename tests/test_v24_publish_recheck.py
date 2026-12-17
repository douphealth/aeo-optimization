"""v24: publish-index checks a queued page once. An open row's page that is still waiting in the change queue was
re-checked now and fully checked again when its turn came (30 of 37 re-checks on 2026-12-16)."""
from datetime import timedelta

from aeo import store
from aeo.config import norm_url
from aeo.discover import SitemapEntry
from aeo.modules import publish_index
from tests.test_quality_2026 import DAY, SITE, _ctx
from tests.test_review7_C import _publish_env


def test_a_queued_page_due_for_its_rows_recheck_is_checked_once_as_its_full_check(tmp_path, monkeypatch):
    urls = [f"https://example.com/p{i}/" for i in range(1, 46)]
    sitemap = {u: SitemapEntry(u, "2026-12-01T09:00:00+00:00") for u in urls}
    _publish_env(monkeypatch, tmp_path, sitemap)
    store.write_json(store.data("publish", "example.com.json"), {"last_run": "2026-11-30T15:00:00+00:00",
                                                                 "known": {norm_url(u): "2026-11-20T10:00:00+00:00" for u in urls}})
    last = urls[-1]                                   # beyond the 40 a run checks: still queued after this run
    old = DAY - timedelta(days=10)
    store.prepend_section("example.com", "Changelog", [f"- {old} rechecked {last}; re-check of an open row; "
                                                       "fixes: add a meta description"], keep=1500)
    store.add_action("example.com", "meta description on 1 page", "publish-to-index", "Eng", link=last,
                     evidence="x", impact=10.0, when=old, key="publish meta description", urls=[last])
    checks = []
    real = publish_index.check_url
    monkeypatch.setattr(publish_index, "check_url", lambda site, u, *a, **kw: checks.append(u) or real(site, u, *a, **kw))
    publish_index.run(_ctx(DAY), SITE)
    assert checks.count(last) == 1                    # origin/main: re-checked now and still queued for a full check
    state = store.read_json(store.data("publish", "example.com.json"))
    assert last not in (state.get("pending") or [])
    assert len(checks) == publish_index.MAX_CHANGED_PER_RUN
