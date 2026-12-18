"""v27 review (C38.B/A/D): attribution only from a page's own modified date, concentrate closes only when the writes
account for the index-ratio rise, every retained journal event, the action file held under store.LOCK; the
listing fallback's timeout; a GitHub 422 that is no sha mismatch stops the CAS at once. No network."""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import corpus, journal, limits, outcomes, sharedlocks as sl, store, wp as wpmod
from aeo.config import Site

TODAY = date.today()
ADDED, CLOSED = TODAY - timedelta(days=9), TODAY - timedelta(days=2)
SITE = Site(domain="example.com", name="E", wordpress=True)
PAGE, BLOG = "https://example.com/life-path-numbers/", "https://example.com/blog/"


def _row(i, url=PAGE, source="monetization", how="sweep", added=ADDED, **kw):
    return {"id": i, "site": "example.com", "source": source, "action": f"add products on {url}", "link": url,
            "status": "done", "added": str(added), "done": str(CLOSED),
            "evidence": f"x · done: not re-detected on {CLOSED}", "closed_by": {"module": source, "how": how}, **kw}


def _lastmod(when, url):
    store.write_json(store.data("crawl", "example.com.json"),
                     {"lastmod_checked": {url.split("//", 1)[1].rstrip("/"): f"{when}T10:00:00+00:00"}})


def _corpus(posts):
    corpus.save("example.com", {"version": corpus.VERSION, "domain": "example.com", "posts": {
        f"pages:{i}": {"link": link, "modified_gmt": gmt} for i, (link, gmt) in enumerate(posts, 1)}})


def _run(rows, day=TODAY):
    store.save_actions(rows)
    n = outcomes.attribute_sweeps(SimpleNamespace(sites=[SITE]), day)
    return n, {r["id"]: r["closed_by"] for r in store.actions()}


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


def test_a_listing_pages_lastmod_is_never_another_writers(root):
    """/blog's lastmod is the newest post's date (Yoast, Rank Math): no corpus entry of its own, no attribution."""
    when = ADDED + timedelta(days=3)
    _lastmod(when, BLOG)
    _corpus([(PAGE, f"{when}T10:00:00")])
    n, got = _run([_row(1, url=BLOG)])
    assert n == 0 and "attributed" not in got[1]


def test_only_a_post_whose_own_modified_date_is_the_lastmod_counts(root):
    when = ADDED + timedelta(days=3)
    _lastmod(when, PAGE)
    _corpus([(PAGE, f"{when}T09:00:00")])                    # the post's own date differs: not its lastmod
    n, _ = _run([_row(1)])
    assert n == 0
    _corpus([(PAGE, f"{when}T10:00:00")])
    n, got = _run([_row(1)])
    assert n == 1 and got[1]["attributed"] == "other_writer"


def test_the_front_page_stays_unknown_even_with_a_matching_entry(root):
    home = "https://example.com/"
    when = ADDED + timedelta(days=3)
    store.write_json(store.data("crawl", "example.com.json"), {"lastmod_checked": {"example.com": f"{when}T10:00:00+00:00"}})
    _corpus([(home, f"{when}T10:00:00")])
    n, _ = _run([_row(1, url=home)])
    assert n == 0


def test_an_engine_save_older_than_the_journal_telemetry_window_still_explains_the_date(root):
    when = TODAY - timedelta(days=40)
    _lastmod(when, PAGE)
    _corpus([(PAGE, f"{when}T10:00:00")])
    p = journal.path(str(when))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"at": f"{when}T09:58:00Z", "op": "save", "domain": "example.com", "phase": "sent",
                             "url": PAGE, "run": "r"}) + "\n", encoding="utf-8")
    n, got = _run([_row(1, added=TODAY - timedelta(days=60))])
    assert n == 0 and "attributed" not in got[1]


def _concentrate(root, hist, writes):
    store.write_json(store.data("indexation", "history", "example.com.json"), hist)
    store.write_json(store.data("prune", "example.com.json"), [
        {"date": str(ADDED + timedelta(days=1)), "url": f"https://example.com/thin-{i}/", "why": "thin", "result": "noindexed"}
        for i in range(writes)])
    return [dict(_row(1, url="", source="index:concentrate", how="closer"), link="", evidence=(
        f"38/109 indexed · done: no longer found by the indexation check on {CLOSED}"),
        action="concentrate: Google indexes 38 of 109 URLs (35%). Merge or noindex the weakest 4")]


def test_a_concentrate_close_is_the_engines_only_when_its_writes_account_for_the_rise(root):
    before = {"date": str(ADDED), "total": 109, "indexed": 38}
    # one prune write, the denominator fell by 30: something else did most of it
    n, got = _run(_concentrate(root, [before, {"date": str(CLOSED), "total": 79, "indexed": 39}], 1))
    assert n == 0 and "attributed" not in got[1]
    # four writes, the denominator fell by 4 and the rate is what removing them gives
    n, got = _run(_concentrate(root, [before, {"date": str(CLOSED), "total": 105, "indexed": 38}], 4))
    assert n == 1 and got[1]["attributed"] == "engine"
    # no history at the close: unknown
    n, got = _run(_concentrate(root, [before], 4))
    assert n == 0


def test_attribution_reads_and_saves_the_actions_under_the_store_lock(root, monkeypatch):
    seen = []
    real = store.actions
    monkeypatch.setattr(store, "actions", lambda: seen.append(store.LOCK._is_owned()) or real())
    outcomes.attribute_sweeps(SimpleNamespace(sites=[SITE]), TODAY)
    assert seen and all(seen)


def test_the_listing_fallback_without_a_page_count_keeps_the_short_timeout():
    timeouts = []

    class Resp:
        status_code, headers, url = 200, {}, "https://example.com/wp-json/wp/v2/posts"

        def __init__(self, items):
            self.items = items

        def json(self):
            return self.items

        def raise_for_status(self):
            pass

    class S:
        headers: dict = {}

        def get(self, url, params=None, timeout=None):
            timeouts.append(timeout)
            n = 2 if params["page"] < 3 else 1
            return Resp([{"id": params["page"] * 10 + j, "link": "l", "status": "publish"} for j in range(n)])
    w = wpmod.WordPress("example.com", session=S())
    w.read_workers = 4
    list(w.post_index(per_page=2))
    assert timeouts and set(timeouts) == {60}


class GH:
    def __init__(self, status, message):
        self.status, self.message, self.puts = status, message, 0

    def put(self, url, json=None, timeout=None):
        self.puts += 1
        return SimpleNamespace(status_code=self.status, json=lambda: {"message": self.message},
                               raise_for_status=lambda: None)


def test_a_github_422_that_is_no_sha_mismatch_stops_the_cas_at_once_and_holds():
    store_ = sl.GitHubCAS("o/r", "locks", "", session=SimpleNamespace(headers={}))
    gh = GH(422, "Invalid request. Branch protection: changes must be made through a pull request")
    store_.session = gh
    store_.read = lambda key: ({"schema": limits.QUOTA_SCHEMA, "reservations": []}, "abc")
    with pytest.raises(wpmod.SafetyHold) as held:
        limits.reserve_shared(store_, "example.com", "c" * 12, sleep=lambda s: None)
    assert held.value.code == "shared_budget_unknown" and gh.puts == 1


def test_a_github_sha_mismatch_is_still_a_lost_race_that_retries():
    store_ = sl.GitHubCAS("o/r", "locks", "", session=SimpleNamespace(headers={}))
    store_.session = GH(422, "Invalid request.\n\n\"sha\" wasn't supplied.")
    assert store_.write("k", {"url": "u", "fence": 1}, "abc") is False
    store_.session = GH(409, "is at 123 but expected 456")
    assert store_.write("k", {"url": "u", "fence": 1}, "abc") is False
