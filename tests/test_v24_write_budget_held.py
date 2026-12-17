"""v24: once the site's WordPress write budget (aeo.limits, owner commit 92a3d58: 3 requests a rolling 24 h, 8 a
week) is spent, a planned save waits without the pause, the fresh re-read or a backup file (v24 review B4: the budget
applies only to a save that is planned; a job with nothing to change still gets its verdict)."""
from datetime import datetime, timezone

from aeo import journal, limits, store
from test_fixer_v12_speed import AMZ, SITE, Clock, FakeWP, _ctx, _post, _setup_run
from aeo.modules import fixer


def test_planned_saves_past_the_sites_write_budget_wait_without_reread_or_backup(tmp_path, monkeypatch):
    clock = Clock()
    posts = [_post(i, f"p{i}", f'<p>Pick <a href="{AMZ}&amp;n={i}">this</a>.</p>') for i in (1, 2, 3)]
    wp = FakeWP(posts, features={"keep_modified"}, clock=clock)
    _setup_run(tmp_path, monkeypatch, wp, clock, 3)
    for n in range(3):                    # three requests already sent to this site in the last 24 hours
        journal.record("save", "example.com", "sent", required=True, url=f"https://example.com/x{n}/", req=f"{n:012x}",
                       op_id=f"op{n}", kind="posts", post_id=100 + n)
    out = fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)
    assert wp.saved == [] and wp.gets == []          # no fresh re-read for the save; origin/main re-reads and saves
    assert not (tmp_path / "backups").exists()                 # no backup file for a save that was not sent
    # v25 (C36.A): the budget is asked before planning: no job is even planned, the run says when a slot frees
    assert out["write_budget_full"]["code"] == "site_24h" and out["write_budget_full"]["planned"] == 3
    assert out["log"] == []
    assert not store.data("fixes", "example.com.json").exists()      # nothing recorded: the jobs come back next run


def test_a_spent_budget_is_remembered_only_inside_its_run(tmp_path, monkeypatch):
    """v24 review: the run's memo of a spent budget never answers a later call outside a run (apply_one, link_one)."""
    clock = Clock()
    wp = FakeWP([_post(1, "p1", f'<p>Pick <a href="{AMZ}">this</a>.</p>')], features={"keep_modified"}, clock=clock)
    _setup_run(tmp_path, monkeypatch, wp, clock, 1)
    for n in range(3):
        journal.record("save", "example.com", "sent", required=True, url=f"https://example.com/x{n}/", req=f"{n:012x}",
                       op_id=f"op{n}", kind="posts", post_id=100 + n)
    assert fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)["write_budget_full"]["code"] == "site_24h"
    assert "example.com" not in fixer._BUDGET_SPENT
    monkeypatch.setattr(limits, "_decision", lambda domain, urls: ("", ""))   # the window has rolled: the budget is free
    assert fixer._write_budget_refusal(SITE, "https://example.com/p1/") == ""
