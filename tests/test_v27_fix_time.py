"""v27 C38.D: the fixer's corpus sync reads the by-id content pages and the cheap listing pages read_workers at a
time (read-only GETs), in the same order; a slow server (2 at a time or fewer) is still read one after another.
2026-12-18: gearuptofit's sync read 692 posts one request after another, 112 s of the fix step's 117 s."""
from __future__ import annotations

import threading

import pytest

from aeo.wp import WordPress


class Resp:
    def __init__(self, items, total=None):
        self.items, self.status_code = items, 200
        self.headers = {"X-WP-TotalPages": str(total)} if total else {}
        self.url = "https://example.com/wp-json/wp/v2/posts"

    def json(self):
        return self.items

    def raise_for_status(self):
        pass


def _item(i):
    return {"id": i, "link": f"https://example.com/p{i}/", "modified": "m", "modified_gmt": "g", "status": "publish",
            "title": {"raw": "T"}, "content": {"raw": "<p>x</p>"}}


class Session:
    """Pages after the first wait for a second request to be in flight (barrier): read one after another, they fail."""
    headers: dict = {}

    def __init__(self, parties):
        self.barrier = threading.Barrier(parties, timeout=5) if parties > 1 else None
        self.inflight = self.peak = 0
        self.lock = threading.Lock()

    def get(self, url, params=None, timeout=None):
        with self.lock:
            self.inflight += 1
            self.peak = max(self.peak, self.inflight)
        try:
            if "include" in params:
                ids = [int(x) for x in params["include"].split(",")]
                if self.barrier is not None:
                    self.barrier.wait()
                return Resp([_item(i) for i in ids])
            page = params["page"]
            if page > 1 and self.barrier is not None:
                self.barrier.wait()
            return Resp([_item(page * 1000 + j) for j in range(params["per_page"] if page < 3 else 1)], total=3)
        finally:
            with self.lock:
                self.inflight -= 1


def test_by_id_reads_run_read_workers_at_a_time_in_order():
    s = Session(parties=3)
    wp = WordPress("example.com", session=s)
    wp.read_workers = 4
    ids = list(range(1, 251))                       # 3 requests of 100
    got = [p["id"] for p in wp.posts_by_ids("posts", reversed(ids))]
    assert got == ids and s.peak == 3


def test_listing_pages_after_the_first_run_at_once_in_order():
    s = Session(parties=2)
    wp = WordPress("example.com", session=s)
    wp.read_workers = 3
    got = [p["id"] for p in wp.post_index(per_page=10)]
    page = [1000 + j for j in range(10)] + [2000 + j for j in range(10)] + [3000]
    assert got == page + page                       # posts, then pages, each in page order
    assert s.peak == 2


@pytest.mark.parametrize("workers", [1, 2])
def test_a_slow_server_is_still_read_one_request_after_another(workers):
    s = Session(parties=1)
    wp = WordPress("example.com", session=s)
    wp.read_workers = workers
    assert [p["id"] for p in wp.posts_by_ids("posts", range(1, 251))] == list(range(1, 251))
    assert len(list(wp.post_index(per_page=10))) == 42
    assert s.peak == 1
