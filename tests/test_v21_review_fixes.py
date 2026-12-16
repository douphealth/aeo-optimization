"""v21 review fixes beyond the reviewer's repros (tests/test_v21_review.py): the demand draft on a gateway answer, the
restore that goes ahead without its journal line, backup names the retention plan must read, the diff parser."""
import gzip
import subprocess
from datetime import date

import pytest
import requests

from aeo import journal, privacy, sharedlocks, wp as wpmod

from test_v20_locks import FakeWP, Resp

D = "gearuptofit.com"


def _broken_journal(tmp_path, monkeypatch):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    monkeypatch.setattr(journal, "path", lambda day=None: blocker / "j.jsonl")


class Gateway(Resp):
    def raise_for_status(self):
        raise requests.HTTPError(f"{self.status_code} Server Error", response=self)


def test_a_demand_draft_answered_by_a_gateway_504_holds_the_week_and_carries_an_op_id():
    from aeo.modules import demand

    class W:
        domain, base = D, f"https://{D}/wp-json/wp/v2"

        def __init__(self):
            self.session = self

        def post(self, url, params=None, json=None, timeout=None):
            return Gateway(504, {})

        def _check(self, resp):
            resp.raise_for_status()
            return resp
    with pytest.raises(requests.HTTPError):
        demand.create_draft(W(), "Title", "<p>x</p>", key="k9")
    rows = [r for r in journal.entries(D) if r.get("brief") == "k9"]
    assert [r["phase"] for r in rows] == ["sent", "unanswered"], "a proxy's 504: the draft may exist"
    assert rows[0]["op_id"] and rows[0]["op_id"] == rows[1]["op_id"]
    assert journal.unfinished(D), "it holds the week (draft_one reads the open line)"


def test_a_restore_goes_ahead_without_its_journal_line_and_a_new_write_never_does(tmp_path, monkeypatch):
    fake = FakeWP(None)
    c = wpmod.WordPress(D, session=fake)
    c.get("posts", 5)
    c.save("posts", 5, "engine change")                  # the engine's own write in this run
    _broken_journal(tmp_path, monkeypatch)
    with pytest.raises(journal.JournalError):             # a second new edit of the post is no restore (C31.D)
        c.set_seo_meta("posts", 5, description="Another engine change")
    with sharedlocks.restoring():
        assert c.save("posts", 5, "old") == "old", "the restore of the engine's own change is sent"
    other = wpmod.WordPress(D, session=FakeWP(None))
    other.get("posts", 5)
    with pytest.raises(journal.JournalError):
        other.set_seo_meta("posts", 5, description="A new engine change")
    third = wpmod.WordPress(D, session=FakeWP(None))
    third.get("posts", 5)
    with sharedlocks.restoring():                         # an owner undo, or the engine's own merge undo
        assert third.set_status("posts", 5, "draft") == "draft"


def test_the_engines_own_merge_undo_is_a_restore():
    from aeo.modules import consolidate
    seen = []

    class W:
        def get(self, kind, pid):
            seen.append(sharedlocks.restoring_now())
            return None                                  # "the keeper could not be read": nothing else is touched
    out = consolidate._undo(W(), None, {"steps": ["keeper_saved"], "keeper": {"post_id": 5}}, date(2026, 12, 12))
    assert seen == [True] and out["keeper"] == "the keeper could not be read"
    assert not sharedlocks.restoring_now()


def test_retention_reads_gzipped_and_hyphenated_backup_names(tmp_path):
    b = tmp_path / "backups" / D
    b.mkdir(parents=True)
    for name in ("10-2026-08-01-internal_links.html.gz", "10-2026-09-01-internal_links.html.gz",
                 "11-2026-08-01-seo-auto+internal_404.html", "11-2026-09-01-seo-auto+internal_404.html",
                 "12-2026-08-01-internal_links.html.gz", "12-2026-09-01-internal_links.html.gz"):
        (b / name).write_bytes(gzip.compress(b"x") if name.endswith(".gz") else b"x")
    (tmp_path / "data" / "fixes").mkdir(parents=True)
    # a record names the older backup of post 12 without ".gz": it is still needed
    (tmp_path / "data" / "fixes" / f"{D}.json").write_text('[{"backup": "12-2026-08-01-internal_links.html"}]')
    plan = privacy.retention_plan(tmp_path, days=30, today=date(2026, 12, 12))
    assert plan["kept_unparsed"] == []
    gone = sorted(r["file"].rsplit("/", 1)[-1] for r in plan["would_prune"])
    assert gone == ["10-2026-08-01-internal_links.html.gz", "11-2026-08-01-seo-auto+internal_404.html"]
    assert plan["kept"]["named by a data/ record"] == 1


def _git(root, *a):
    subprocess.run(["git", *a], cwd=root, check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t", "PATH": __import__("os").environ.get("PATH", "")})


def test_the_range_scan_reads_an_added_line_starting_with_plus_plus_and_survives_a_force_push(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / "a.txt").write_text("start\n")
    _git(tmp_path, "add", "a.txt")
    _git(tmp_path, "commit", "-q", "-m", "one")
    first = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()
    value = "9f3c2a71be04d58e" + "6a1f7c3d20b9e4f1"
    (tmp_path / "a.txt").write_text("start\n" + "++ api_key = \"" + value + "\"\n")
    _git(tmp_path, "commit", "-q", "-am", "two")
    found = privacy.scan_range(f"{first}..HEAD", root=tmp_path)
    assert found and found[0]["file"] == "a.txt"
    assert privacy.scan_range("1234567890abcdef1234567890abcdef12345678..HEAD", root=tmp_path) == []
