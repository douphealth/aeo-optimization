"""v24: once the site's WordPress write budget (aeo.limits, owner commit 92a3d58: 3 requests a rolling 24 h, 8 a
week) is spent, the fixer's remaining jobs wait without reading their posts or writing backups."""
from datetime import datetime, timezone

from aeo import journal, store
from test_fixer_v12_speed import AMZ, SITE, Clock, FakeWP, _ctx, _post, _setup_run
from aeo.modules import fixer


def test_jobs_past_the_sites_write_budget_wait_without_reads(tmp_path, monkeypatch):
    clock = Clock()
    posts = [_post(i, f"p{i}", f'<p>Pick <a href="{AMZ}&amp;n={i}">this</a>.</p>') for i in (1, 2, 3)]
    wp = FakeWP(posts, features={"keep_modified"}, clock=clock)
    _setup_run(tmp_path, monkeypatch, wp, clock, 3)
    for n in range(3):                    # three requests already sent to this site in the last 24 hours
        journal.record("save", "example.com", "sent", required=True, url=f"https://example.com/x{n}/", req=f"{n:012x}",
                       op_id=f"op{n}", kind="posts", post_id=100 + n)
    out = fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)
    assert wp.saved == [] and wp.gets == []          # origin/main: every post read (and backed up) first
    assert out["write_budget_held"] == 3
    assert all(r["result"] == "deferred" and "Site safety budget" in r["detail"] for r in out["log"])
    assert store.read_json(store.data("fixes", "example.com.json")) == []     # deferred: they come back next run
