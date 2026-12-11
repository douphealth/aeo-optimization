"""v20 (C29.D): the write journal survives a failed push, and a record lost with it never causes a double write
("crash after the WordPress save, before the push")."""
import shutil
from pathlib import Path

import yaml

from aeo import journal, store, wp as wpmod

from test_v20_locks import URL, FakeWP

ROOT = Path(__file__).resolve().parents[1]


def test_each_run_writes_its_own_journal_file_before_and_after_each_request(monkeypatch):
    monkeypatch.setenv("GITHUB_RUN_ID", "777")
    fake = FakeWP(None)
    c = wpmod.WordPress("gearuptofit.com", session=fake)
    c.get("posts", 5)
    c.save("posts", 5, "new body")
    files = list(journal._dir().glob("*.jsonl"))
    assert [f.name[11:] for f in files] == ["777-1.jsonl"]
    rows = journal.recent("gearuptofit.com", 5)
    assert [(r["op"], r["phase"]) for r in rows] == [("save", "sent"), ("save", "done")]
    assert rows[0]["url"] == URL and rows[0]["rev_after"] and journal.unfinished("gearuptofit.com") == []


def test_a_request_that_never_answered_stays_unfinished(monkeypatch):
    fake = FakeWP(None)
    c = wpmod.WordPress("gearuptofit.com", session=fake)
    c.get("posts", 5)

    def boom(*a, **k):
        raise SystemExit("runner killed mid-request")
    monkeypatch.setattr(fake, "post", boom)
    try:
        c.save("posts", 5, "new body")
    except SystemExit:
        pass
    assert [r["phase"] for r in journal.unfinished("gearuptofit.com")] == ["sent"]


def test_crash_after_the_wordpress_save_before_the_push_never_writes_twice(tmp_path, monkeypatch):
    """Run 1 saves the post, then the push fails: its data/ records are lost, only the journal (kept in the Actions
    cache) comes back. Run 2 computes the same change from its own fresh copy and saves nothing."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    fake = FakeWP(None, raw="<p>Body.</p>")
    run1 = wpmod.WordPress("gearuptofit.com", session=fake)
    post = run1.get("posts", 5)
    change = lambda raw: raw if "aeo-summary" in raw else '<p class="aeo-summary">Answer.</p>' + raw  # noqa: E731
    run1.save("posts", 5, change(post["raw"]))
    store.write_json(store.data("fixes", "gearuptofit.com.json"), [{"url": URL, "result": "saved"}])
    kept = tmp_path / "cache"
    shutil.copytree(journal._dir(), kept)          # what the workflow keeps when the push fails
    shutil.rmtree(tmp_path / "data")              # the run's commit never reached the repository
    for f in kept.glob("*.jsonl"):
        journal._dir().mkdir(parents=True, exist_ok=True)
        shutil.copy(f, journal._dir() / f.name)
    posts_before = len(fake.posts)
    run2 = wpmod.WordPress("gearuptofit.com", session=fake)
    again = run2.get("posts", 5)
    run2.save("posts", 5, change(again["raw"]))                     # an idempotent change: the same text
    assert len(fake.posts) == posts_before, "nothing saved a second time"
    assert fake.raw.count("aeo-summary") == 1
    assert any(r["phase"] == "done" for r in journal.recent("gearuptofit.com", 5)), "the journal still shows run 1's save"


def test_a_lost_demand_record_never_creates_a_second_draft(tmp_path, monkeypatch):
    import test_v7_demand_works as T
    from aeo.modules import demand
    ctx, d, wpf = T._draft_ctx(tmp_path, monkeypatch, T.GOOD)
    demand.run(ctx, ctx.cfg.sites[0], apply=True, read_h2=T._h2, wp_factory=wpf)
    assert len(T.FakeWP.created) == 1
    store.data("demand", f"{T.DOM}.json").unlink()            # the push failed: the draft list is gone
    demand.run(ctx, ctx.cfg.sites[0], apply=True, read_h2=T._h2, wp_factory=wpf)
    assert len(T.FakeWP.created) == 1, "the journal holds the draft: no second one"
    assert [r["phase"] for r in journal.entries(T.DOM) if r["op"] == "create_draft"] == ["sent", "done"]


def test_a_lost_merge_record_still_protects_its_keeper(tmp_path, monkeypatch):
    from aeo.modules import consolidate as C
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("audit", "x.com.json"), {"x.com/keep": {"url": "https://x.com/keep/", "post_id": 11}})
    journal.record("redirect_add", "x.com", "done", kind="posts", post_id=11, url="https://x.com/weak/", path="/weak")
    assert C.active_keepers("x.com", recs=[]) == {"x.com/keep"}


def test_the_workflow_keeps_the_journal_when_the_push_fails_and_restores_it_first():
    wf = yaml.safe_load((ROOT / ".github/workflows/aeo-autopilot.yml").read_text(encoding="utf-8"))
    steps = wf["jobs"]["run"]["steps"]
    names = [s.get("name", "") for s in steps]
    restore = names.index("Restore the write journal of a run whose push failed")
    assert restore < names.index("Run") and names.index("Put the restored journal back") < names.index("Run")
    save = steps[names.index("Keep the write journal when the push failed")]
    assert "pushed == 'no'" in save["if"] and save["with"]["path"] == ".aeo-journal"
    commit = steps[names.index("Commit results")]
    assert "git pull --rebase" in commit["run"] and "unpushed.bundle" in commit["run"] and commit["id"] == "commit"
