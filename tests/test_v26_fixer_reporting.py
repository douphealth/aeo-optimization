"""v26 (C37.F): what a full-budget day reports. On 2026-12-18 efficientgptprompts (planned 45) and plantastichaven
(planned 25) were said to wait for the budget until 12-22 / 12-19, though every job was internal_links held by other
writers' re-dating (churn over: 92% and 23%), and links_to_noindexed was absent on the 6 sites with no free slot."""
from __future__ import annotations

from types import SimpleNamespace

from aeo import churn, journal, pagestate
from aeo.modules import fixer
from test_fixer_v12_speed import AMZ, SITE, Clock, FakeWP, _ctx, _post, _setup_run


def test_a_full_budget_day_counts_only_jobs_a_slot_would_free_and_reports_links_to_noindexed(tmp_path, monkeypatch):
    clock = Clock()
    posts = [_post(i, f"p{i}", f'<p>Pick <a href="{AMZ}&amp;n={i}">this</a>.</p>') for i in (1, 2, 3)]
    wp = FakeWP(posts, features={"keep_modified"}, clock=clock)
    cached = {p["id"]: {**p, "links": [{"href": "https://example.com/hidden/"}]} for p in posts}
    monkeypatch.setattr(fixer.wpcorpus, "sync", lambda *a, **k: SimpleNamespace(
        posts=cached, stats={"mode": "incremental", "read": 0}))
    _setup_run(tmp_path, monkeypatch, wp, clock, 3)
    jobs = [{"fix": "internal_links", "url": f"https://example.com/p{i}/", "target": "https://example.com/t/"} for i in (1, 2, 3)]
    jobs.append({"fix": "affiliate_rel", "url": "https://example.com/p1/"})
    monkeypatch.setattr(fixer, "plan", lambda ctx, site, allowed, notes=None: list(jobs))
    monkeypatch.setattr(churn, "defer", lambda domain, day, kind, *a, **k:
                        "other writers re-dated 45 of 49 posts in 7 days" if kind == "internal_links" else "")
    pagestate.record("example.com", "https://example.com/hidden/", {"day": "2026-12-09", "state": "noindex", "by": "meta"})
    for n in range(3):
        journal.record("save", "example.com", "sent", required=True, url=f"https://example.com/x{n}/", req=f"{n:012x}",
                       op_id=f"op{n}", kind="posts", post_id=100 + n)
    out = fixer.run(_ctx(("affiliate_rel", "internal_links")), SITE, apply=True)
    assert out["planned"] == 1 and out["write_budget_full"]["planned"] == 1     # origin/main: 4
    assert out["held"] == {"churn": 3}
    assert out["links_to_noindexed"]["links"] == 3 and out["links_to_noindexed"]["pages"] == 1
    assert pagestate._read("example.com")["links_to_noindexed"]["sources"] == 3
