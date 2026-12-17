"""v24: the corpus reconciles on a rolling basis instead of one weekly full read. On 2026-12-16 every site's fix step
read its whole corpus at once (gearuptofit 1,401 posts, 193 s) and 45 of 46 planned fixes waited for the time budget."""
import gzip
import json
from datetime import datetime, timedelta, timezone

from aeo import corpus as wpcorpus, store
from test_fixer_v6 import FakeWP, _post, _summary

NOW = datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc)
N = 140
WEEK = 7                       # corpus.RECONCILE_DAYS


def _posts():
    return [_post(i, f"p{i}", f"<p>Post {i}.</p>", "2026-11-01T10:00:00") for i in range(1, N + 1)]


def _read_ids(wp):
    return [i for c in wp.calls if isinstance(c, tuple) and c[0] == "by_ids" for i in c[2]]


def test_no_day_reads_the_whole_corpus_and_every_post_is_read_again_within_a_week(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    wp = FakeWP(_posts())
    assert wpcorpus.sync(wp, "example.com", _summary, now=NOW).stats["mode"] == "full"
    last_read = {i: 0 for i in range(1, N + 1)}
    for d in range(1, 22):
        wp.calls.clear()
        c = wpcorpus.sync(wp, "example.com", _summary, now=NOW + timedelta(days=d))
        assert c.stats["mode"] == "incremental", f"day {d}: a full read again"     # origin/main: day 7 is full
        assert "all_posts" not in wp.calls
        ids = _read_ids(wp)
        assert len(ids) <= N // 3, f"day {d}: {len(ids)} of {N} posts read"
        for i in ids:
            last_read[i] = d
        assert all(d - r < WEEK for r in last_read.values()), f"day {d}: a post unread for a week"
        # a second run the same day reads nothing again
        wp.calls.clear()
        assert wpcorpus.sync(wp, "example.com", _summary, now=NOW + timedelta(days=d, hours=6)).stats["read"] == 0


def test_a_content_change_without_a_date_move_is_caught_within_a_week(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    wp = FakeWP(_posts())
    wpcorpus.sync(wp, "example.com", _summary, now=NOW)
    wp.posts[41] = dict(wp.posts[41], raw="<p>A sibling's box, date kept.</p>")
    caught = None
    for d in range(1, 8):
        c = wpcorpus.sync(wp, "example.com", _summary, now=NOW + timedelta(days=d))
        if c.posts["posts:42"]["paras"] == ["A sibling's box, date kept."]:
            caught = d
            assert c.stats.get("drifted") == 1
            break
    assert caught is not None and caught <= WEEK


def test_a_cache_without_read_days_is_spread_and_old_formats_and_idle_caches_still_read_in_full(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    wp = FakeWP(_posts())
    wpcorpus.sync(wp, "example.com", _summary, now=NOW)
    path = wpcorpus.cache_path("example.com")
    with gzip.open(path, "rt", encoding="utf-8") as f:
        doc = json.load(f)
    for e in doc["posts"].values():           # a cache written before entries carried their read day
        e.pop("read", None)
    wpcorpus.save("example.com", doc)
    wp.calls.clear()
    c = wpcorpus.sync(wp, "example.com", _summary, now=NOW + timedelta(days=2))
    assert c.stats["mode"] == "incremental" and 0 < c.stats["read"] <= N // 3
    # a VERSION change still reads everything again
    doc = json.loads(gzip.decompress(path.read_bytes()))
    wpcorpus.save("example.com", {**doc, "version": wpcorpus.VERSION - 1})
    assert wpcorpus.sync(wp, "example.com", _summary, now=NOW + timedelta(days=3)).stats["mode"] == "full"
    # no sync at all for a week: every entry is due, one listing read takes them
    assert wpcorpus.sync(wp, "example.com", _summary, now=NOW + timedelta(days=11)).stats["mode"] == "full"
