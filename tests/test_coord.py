"""Cross-engine coordination (aeo/coord.py): sibling claims, decisions, this engine's claims file. No network: every
sibling file comes from a fake fetcher."""
import csv
import json
from datetime import date
from types import SimpleNamespace

import pytest

from aeo import coord, store
from aeo.config import Site

D = "example.com"
TODAY = date(2026, 12, 3)
RAWP = "https://raw.githubusercontent.com/"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(coord, "_RUN", None)
    monkeypatch.setattr(coord, "http_get", lambda url: pytest.fail(f"network call to {url}"))
    return tmp_path


class Fake:
    """Sibling files by (repo, path); anything else answers 404. Counts calls per URL."""

    def __init__(self, files=None, fail=()):
        self.files, self.fail, self.calls = dict(files or {}), set(fail), []

    def __call__(self, url):
        self.calls.append(url)
        repo, _, path = url.removeprefix(RAWP).partition("/main/")
        if repo in self.fail:
            return 0, ""
        text = self.files.get((repo, path))
        return (200, text) if text is not None else (404, "")


def indexnow(last, urls):
    return json.dumps({"last_submission": last, "submitted": urls})


def index_csv(rows):
    head = "url,inspected,verdict,coverage,indexing_state,robots_txt,page_fetch,google_canonical,user_canonical,last_crawl,crawled_as\n"
    return head + "".join(f"{u},{d},{v},,,,,,,,\n" for u, d, v in rows)


def edits_csv(rows):
    return "date,site,url,post_id,change,asins,run,detail\n" + "".join(f"{d},{s},{u},{p},{c},,{d},\n" for d, s, u, p, c in rows)


def autopilot(bing_ok=None, inspect_ok=None, links=0):
    st = lambda ok: {"ok": ok} if ok is not None else {"ok": None, "skipped": "key not set"}   # noqa: E731
    return json.dumps({"generated_at": "2026-12-03T13:27:08Z", "stages": {"bing_submit": st(bing_ok), "index_monitor": st(inspect_ok)},
                       "internal_links": [{"site": D, "from": f"https://{D}/a/", "to": f"https://{D}/b/"}] * links})


def amazon(**kw):
    out = {}
    if "inx" in kw:
        out[(coord.AMAZON, f"data/indexnow/{D}.json")] = kw["inx"]
    if "idx" in kw:
        out[(coord.AMAZON, f"data/gsc/{D}/index.csv")] = kw["idx"]
    if "edits" in kw:
        out[(coord.AMAZON, "data/edits.csv")] = kw["edits"]
    return out


def make(home, files=None, fail=(), **kw):
    fake = Fake(files, fail)
    return coord.Coord(fetch=fake, today=TODAY, log=lambda m: None, **kw), fake


# ---------------- readers ----------------

def test_indexnow_claims_carry_the_earliest_and_latest_possible_day_never_one_batch_day(home):
    text = indexnow("2026-12-02", {f"https://{D}/a/": "f1", f"https://{D}/b/": "f2", "https://other.com/x/": "f9"})
    claims, seen = coord.parse_indexnow_state(text, coord.AMAZON, D, {})
    assert {(c.url, c.since, c.day, c.exact) for c in claims} == {(f"https://{D}/a/", "2026-11-26", "2026-12-02", False),
                                                                  (f"https://{D}/b/", "2026-11-26", "2026-12-02", False)}
    text2 = indexnow("2026-12-07", {f"https://{D}/a/": "f1", f"https://{D}/b/": "f2-new", f"https://{D}/c/": "f3"})
    claims2, _ = coord.parse_indexnow_state(text2, coord.AMAZON, D, seen)
    by = {c.url.rstrip("/").rsplit("/", 1)[-1]: (c.since, c.day, c.exact) for c in claims2}
    assert by == {"a": ("2026-11-26", "2026-12-02", False), "b": ("2026-12-02", "2026-12-07", False),
                  "c": ("2026-12-02", "2026-12-07", False)}
    # a file older than the first full batch cannot be bounded by it
    claims3, seen3 = coord.parse_indexnow_state(indexnow("2026-11-20", {f"https://{D}/a/": "f1"}), coord.AMAZON, D, {})
    assert [c.since for c in claims3] == [""] and "#full_batch" not in seen3


def test_readers_keep_only_this_site_and_dated_rows():
    assert [c.url for c in coord.parse_inspections(index_csv([(f"https://{D}/a/", "2026-12-01", "PASS"), ("https://other.com/a/", "2026-12-01", "PASS"),
                                                             (f"https://{D}/b/", "", "")]), coord.AMAZON, D)] == [f"https://{D}/a/"]
    e = coord.parse_edits(edits_csv([("2026-12-02", D, f"https://{D}/a/", "11", "box_added"), ("2026-12-02", "other.com", "https://other.com/a/", "12", "box_added"),
                                     ("bad", D, f"https://{D}/c/", "13", "box_added")]), coord.AMAZON, D)
    assert [(c.url, c.post_id, c.detail) for c in e] == [(f"https://{D}/a/", "11", "box_added")]
    assert coord.parse_coord(json.dumps({"schema": "other", "domain": D, "claims": []}), coord.INDEX_ENGINE, D) == ([], set(), {})
    active, note = coord.parse_autopilot(autopilot(links=2), D)
    assert active == set() and "Bing URL submission off" in note and "2 internal-link suggestions" in note
    assert coord.parse_autopilot(autopilot(bing_ok=False, inspect_ok=True), D)[0] == {"bing", "inspect"}   # a failed run may have spent quota


# ---------------- decisions ----------------

def test_undated_indexnow_claim_holds_only_when_the_page_changed_before_the_first_full_batch(home, monkeypatch):
    """Review finding 1: last_submission (12-02) is the newest batch, not when this URL was sent. A page that changed
    on 11-28 may have been skipped by the 12-02 batch (same fingerprint), so it is not held; only a change before
    amazon's first full batch (2026-11-26, when every URL was sent) proves the URL was sent after it."""
    c, _ = make(home, amazon(inx=indexnow("2026-12-02", {f"https://{D}/a/": "f1"})))
    assert c.should_submit(D, f"https://{D}/a/", "bing", changed="2026-11-28").go
    assert c.should_submit(D, f"https://{D}/a/", "indexnow", changed="2026-12-01").go
    assert c.should_submit(D, f"https://{D}/a/", "bing", changed="2026-11-26").go          # the batch day itself: order unknown
    held = c.should_submit(D, f"https://{D}/a/", "bing", changed="2026-11-25")
    assert not held.go and held.reason == ("amazon-optimization sent it to IndexNow (which reaches Bing) between 2026-11-26 and "
                                           "2026-12-02 (est.: its file dates batches, not URLs)")
    assert c.should_submit(D, f"https://{D}/a/", "bing", changed="2026-11-25", today=date(2027, 1, 5)).go   # 11-26 is past the window
    c.sync(D, TODAY)
    seen = store.read_json(coord.seen_path(D))
    assert seen[f"{coord.AMAZON} #full_batch"] == "2026-11-26" and seen[f"{coord.AMAZON} #last_submission"] == "2026-12-02"
    # with no first full batch known for the repo, an undated claim holds nothing
    monkeypatch.setattr(coord, "FULL_BATCH", {})
    store.write_text(coord.seen_path(D), "{}")
    c2, _ = make(home, amazon(inx=indexnow("2026-12-02", {f"https://{D}/a/": "f1"})))
    assert c2.should_submit(D, f"https://{D}/a/", "bing", changed="2020-01-01").go


def test_a_url_sent_between_two_reads_is_dated_by_both_batches_not_the_newest(home):
    """Several batches may run between two reads: a URL new since the previous read (last_submission 12-02) was sent
    on 12-02 at the earliest, whatever the newest batch day (12-07) says."""
    c, _ = make(home, amazon(inx=indexnow("2026-12-02", {f"https://{D}/a/": "f1"})))
    c.sync(D, TODAY)
    c2, _ = make(home, amazon(inx=indexnow("2026-12-07", {f"https://{D}/a/": "f1", f"https://{D}/b/": "f2"})))
    later = date(2026, 12, 8)
    assert c2.should_submit(D, f"https://{D}/b/", "bing", changed="2026-12-03", today=later).go     # maybe sent on 12-02, before it
    held = c2.should_submit(D, f"https://{D}/b/", "bing", changed="2026-12-01", today=later)
    assert not held.go and "between 2026-12-02 and 2026-12-07" in held.reason and held.day == "2026-12-07"
    assert c2.should_submit(D, f"https://{D}/a/", "bing", changed="2026-11-28", today=later).go     # unchanged: still 11-26..12-02
    c2.sync(D, later)
    seen = store.read_json(coord.seen_path(D))
    assert seen[f"{coord.AMAZON} https://{D}/b/"] == ["f2", "2026-12-02", "2026-12-07"]
    assert seen[f"{coord.AMAZON} https://{D}/a/"] == ["f1", "2026-11-26", "2026-12-02"]
    assert seen[f"{coord.AMAZON} #full_batch"] == "2026-11-26" and seen[f"{coord.AMAZON} #last_submission"] == "2026-12-07"


def test_an_older_seen_memory_is_bounded_by_the_first_full_batch(home):
    """A seen file written before the fix ([fingerprint, day, exact]) is read with the first full batch as the
    earliest day, never with its old day."""
    store.write_rows(coord.seen_path(D), {f"{coord.AMAZON} https://{D}/a/": ["f1", "2026-12-02", True]})
    c, _ = make(home, amazon(inx=indexnow("2026-12-05", {f"https://{D}/a/": "f1"})))
    assert c.should_submit(D, f"https://{D}/a/", "bing", changed="2026-11-30").go
    assert not c.should_submit(D, f"https://{D}/a/", "bing", changed="2026-11-20").go


def test_bing_send_held_by_a_sibling_indexnow_batch_after_the_last_change(home):
    c, _ = make(home, amazon(inx=indexnow("2026-12-02", {f"https://{D}/a/": "f1"})))
    held = c.should_submit(D, f"https://{D}/a/", "bing", changed="2026-11-20")
    assert not held.go and held.repo == coord.AMAZON and "IndexNow" in held.reason and "est." in held.reason
    assert c.should_submit(D, f"https://{D}/a/", "bing", changed="2026-12-02").go      # changed the batch day: may be newer
    assert c.should_submit(D, f"https://{D}/a/", "bing").go                            # an upper bound alone proves nothing
    assert c.should_submit(D, f"https://{D}/b/", "bing", changed="2026-11-20").go


def test_exact_claims_hold_within_the_window_and_after_the_change(home):
    doc = {"schema": coord.SCHEMA, "domain": D, "covers": ["bing", "indexnow", "inspect", "edit"],
           "claims": [{"kind": "indexnow", "url": f"https://{D}/a/", "day": "2026-12-01"},
                      {"kind": "bing", "url": f"https://{D}/b/", "day": "2026-12-01"}]}
    c, _ = make(home, {(coord.INDEX_ENGINE, f"data/coord/{D}.json"): json.dumps(doc), (coord.BACKLINKS, "public/data/autopilot.json"): autopilot()})
    assert not c.should_submit(D, f"https://{D}/a/", "bing").go                         # IndexNow reaches Bing
    assert not c.should_submit(D, f"https://{D}/a/", "indexnow", changed="2026-12-01").go
    assert c.should_submit(D, f"https://{D}/a/", "indexnow", changed="2026-12-02").go   # the page changed since
    assert c.should_submit(D, f"https://{D}/b/", "indexnow").go                         # Bing's API does not reach IndexNow's others
    assert not c.should_submit(D, f"https://{D}/b/", "bing").go
    assert c.should_submit(D, f"https://{D}/a/", "bing", days=1).go                     # outside the window
    assert c.should_submit(D, f"http://{D}/a/", "bing").go                              # another exact address
    assert c.unknown(D, {"bing"}) == []                                 # index-engine published its record, backlinks' stage is off
    with pytest.raises(ValueError):
        c.should_submit(D, f"https://{D}/a/", "google")


def test_should_inspect_uses_sibling_inspections(home):
    c, _ = make(home, amazon(idx=index_csv([(f"https://{D}/a/", "2026-11-30", "PASS"), (f"https://{D}/b/", "2026-11-20", "NEUTRAL")])))
    d = c.should_inspect(D, f"https://{D}/a/")
    assert not d.go and "amazon-optimization inspected it on 2026-11-30 (PASS)" == d.reason
    assert c.should_inspect(D, f"https://{D}/b/").go
    assert c.should_inspect(D, f"https://{D}/a/", changed="2026-12-01").go


def test_post_recently_edited_by_url_or_post_id_and_own_saves_only_on_request(home):
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-12-03", "url": f"https://{D}/own/", "post_id": 7, "fix": "internal_links", "result": "live"},
        {"date": "2026-12-03", "url": f"https://{D}/skip/", "fix": "internal_links", "result": "skipped"}])
    c, _ = make(home, amazon(edits=edits_csv([("2026-12-02", D, f"https://{D}/a/", "11", "box_updated"),
                                              ("2026-11-20", D, f"https://{D}/old/", "12", "box_added")])))
    d = c.post_recently_edited(D, f"http://www.{D}/a")
    assert not d.go and d.reason == "amazon-optimization saved this post on 2026-12-02 (box_updated)"
    assert not c.post_recently_edited(D, 11).go and c.post_recently_edited(D, "12").go
    assert c.post_recently_edited(D, f"https://{D}/old/").go
    assert c.post_recently_edited(D, f"https://{D}/own/").go
    own = c.post_recently_edited(D, f"https://{D}/own/", include_self=True)
    assert not own.go and own.reason.startswith("this engine saved this post on 2026-12-03")
    assert c.post_recently_edited(D, f"https://{D}/skip/", include_self=True).go          # a skipped fix changed nothing


# ---------------- failures degrade to unknown ----------------

def test_unreachable_sibling_is_unknown_and_never_blocks(home):
    c, fake = make(home, fail={coord.AMAZON})
    d = c.should_submit(D, f"https://{D}/a/", "bing", changed="2026-11-01")
    assert d.go and coord.AMAZON in d.unknown and "amazon-optimization" in d.reason
    assert c.status(D)[coord.AMAZON]["state"] == "unknown"
    assert sum(coord.AMAZON in u for u in fake.calls) == 1                               # circuit open after one failure
    c.siblings("other.com")
    assert sum(coord.AMAZON in u for u in fake.calls) == 1


def test_malformed_file_and_spent_budget_are_unknown(home):
    c, _ = make(home, amazon(inx="{not json", idx=index_csv([(f"https://{D}/a/", "2026-12-02", "PASS")])))
    st = c.status(D)[coord.AMAZON]
    assert st["state"] == "unknown" and st["covers"] == ["inspect"] and "JSONDecodeError" in st["note"]
    assert not c.should_inspect(D, f"https://{D}/a/").go                                 # what was readable still counts
    assert coord.AMAZON in c.unknown(D, {"indexnow"})
    c2, fake2 = make(home, amazon(idx=index_csv([])), budget_s=0)
    assert c2.siblings(D) == [] and fake2.calls == []
    assert all(s["state"] == "unknown" for s in c2.status(D).values())


def test_fetcher_that_raises_or_returns_5xx_or_huge_files(home, monkeypatch):
    def boom(url):
        raise RuntimeError("bad fetcher")
    c = coord.Coord(fetch=boom, today=TODAY, log=lambda m: None)
    assert c.should_inspect(D, f"https://{D}/a/").go
    c2, _ = make(home, amazon(idx="x" * 10))
    monkeypatch.setattr(coord, "MAX_BYTES", 5)
    assert c2.status(D)[coord.AMAZON]["note"] == "file too large"


@pytest.mark.parametrize("status", [503, 429])
def test_sibling_answering_5xx_or_429_is_unknown_and_not_asked_again(home, status):
    """Review finding 3: an HTTP 503 or 429 opens the circuit for that repository for the rest of the run."""
    calls = []

    def fetch(url):
        calls.append(url)
        return (status, "") if coord.AMAZON in url else (404, "")
    c = coord.Coord(fetch=fetch, today=TODAY, log=lambda m: None)
    st = c.status(D)[coord.AMAZON]
    assert st["state"] == "unknown" and st["note"] == f"HTTP {status}" and st["claims"] == 0
    d = c.should_submit(D, f"https://{D}/a/", "bing", changed="2026-11-01")
    assert d.go and coord.AMAZON in d.unknown
    assert sum(coord.AMAZON in u for u in calls) == 1                     # its other files were not asked for either
    c.siblings("other.com")
    assert sum(coord.AMAZON in u for u in calls) == 1                     # nor on the next site
    assert c.status("other.com")[coord.AMAZON] == {**st, "claims": 0}
    assert any(coord.INDEX_ENGINE in u for u in calls if "other.com" in u)  # other siblings still read


def test_http_get_turns_network_errors_into_status_zero(monkeypatch):
    import requests

    def down(*a, **kw):
        raise requests.ConnectionError("offline")
    monkeypatch.setattr(coord.requests, "get", down)
    assert coord.http_get("https://raw.githubusercontent.com/x/y/main/z") == (0, "")


def test_index_engine_is_unknown_until_it_publishes_and_backlinks_only_while_its_stages_run(home):
    c, _ = make(home, {**amazon(idx=index_csv([])), (coord.BACKLINKS, "public/data/autopilot.json"): autopilot(links=3)})
    assert c.unknown(D, {"inspect"}) == [coord.INDEX_ENGINE]
    assert "3 internal-link suggestions" in c.status(D)[coord.BACKLINKS]["note"]
    c2, _ = make(home, {**amazon(idx=index_csv([])), (coord.BACKLINKS, "public/data/autopilot.json"): autopilot(bing_ok=True)})
    assert c2.unknown(D, {"bing"}) == [coord.INDEX_ENGINE, coord.BACKLINKS] and c2.unknown(D, {"inspect"}) == [coord.INDEX_ENGINE]
    c3, _ = make(home)                                                                    # autopilot.json not readable: assume it may run
    assert coord.BACKLINKS in c3.unknown(D, {"bing"})


def test_shared_files_are_read_once_per_run(home):
    files = amazon(edits=edits_csv([("2026-12-02", D, f"https://{D}/a/", "1", "box_added"), ("2026-12-02", "b.com", "https://b.com/a/", "2", "box_added")]))
    c, fake = make(home, files)
    c.should_inspect(D, f"https://{D}/a/")
    c.post_recently_edited(D, 1)
    c.should_submit(D, f"https://{D}/a/")
    assert not c.post_recently_edited("b.com", 2).go
    assert sum(u.endswith("data/edits.csv") for u in fake.calls) == 1
    assert len([u for u in fake.calls if f"/{D}" in u]) == len(set(u for u in fake.calls if f"/{D}" in u))


# ---------------- this engine's claims file ----------------

def _write_bing(rows):
    p = store.data("bing", "submitted", f"{D}.csv")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["url", "submitted", "modified"])
        w.writeheader()
        w.writerows(rows)


def test_record_and_sync_write_a_pruned_schema_file(home):
    _write_bing([{"url": f"https://{D}/a/", "submitted": "2026-12-01", "modified": "2026-11-01"},
                 {"url": f"https://{D}/old/", "submitted": "2026-10-01", "modified": ""}])
    store.write_json(store.data("fixes", f"{D}.json"), [{"date": "2026-12-02", "url": f"https://{D}/p/", "post_id": 5, "fix": "affiliate_rel", "result": "saved"}])
    store.write_json(store.data("refresh", f"{D}.json"), {"items": [
        {"url": f"https://{D}/r/", "post_id": 9, "status": "published", "result": {"date": "2026-12-03", "saved": True}},
        {"url": f"https://{D}/n/", "post_id": 10, "status": "approved"}]})
    c, _ = make(home)
    assert c.record(D, "inspect", [f"https://{D}/a/", {"url": f"https://{D}/b/", "detail": "PASS"}, {"url": ""}], day=TODAY) == 2
    assert c.record(D, "inspect", [f"https://{D}/a/"], day=TODAY) == 1
    with pytest.raises(ValueError):
        c.record(D, "tweet", ["x"])
    with pytest.raises(ValueError):
        c.record(D, "inspect", ["x"], day="yesterday")
    doc = c.sync(D, TODAY)
    text = coord.own_path(D).read_text(encoding="utf-8")
    on_disk = json.loads(text)
    assert on_disk == doc and on_disk["schema"] == coord.SCHEMA and on_disk["repo"] == coord.THIS_REPO
    assert on_disk["covers"] == ["bing", "edit", "inspect"] and on_disk["acts"] == list(coord.KINDS)
    keys = {(x["kind"], x.get("url") or x.get("post_id")) for x in on_disk["claims"]}
    assert keys == {("bing", f"https://{D}/a/"), ("edit", f"https://{D}/p/"), ("edit", f"https://{D}/r/"),
                    ("inspect", f"https://{D}/a/"), ("inspect", f"https://{D}/b/")}                  # /old/ is past 30 days
    assert on_disk["usage"]["inspect"] == {"2026-12-03": 3} and on_disk["usage"]["bing"] == {"2026-12-01": 1}
    assert text.count('{"kind"') == len(on_disk["claims"]) == len([ln for ln in text.splitlines() if ln.startswith('  {"kind"')])
    # a sibling engine reading this file with the same reader sees the same claims
    claims, covers, usage = coord.parse_coord(text, coord.THIS_REPO, D)
    assert len(claims) == 5 and covers == {"bing", "edit", "inspect"} and usage["inspect"]["2026-12-03"] == 3


def test_own_claims_hold_this_engine_too(home):
    _write_bing([{"url": f"https://{D}/a/", "submitted": "2026-12-01", "modified": "2026-11-01"}])
    c, _ = make(home)
    d = c.should_submit(D, f"https://{D}/a/", "bing", changed="2026-11-01")
    assert not d.go and d.reason.startswith("this engine sent it to Bing's URL Submission API on 2026-12-01")
    assert c.should_submit(D, f"https://{D}/a/", "bing", changed="2026-12-02").go
    assert c.should_submit(D, f"https://{D}/a/", "bing", changed="2026-11-01", include_self=False).go
    c.record(D, "indexnow", [f"https://{D}/z/"], day=TODAY)
    assert not c.should_submit(D, f"https://{D}/z/", "bing").go                           # same run sees its own record


def test_sync_remembers_fingerprints_so_the_next_run_dates_new_submissions(home):
    c, _ = make(home, amazon(inx=indexnow("2026-12-02", {f"https://{D}/a/": "f1"})))
    c.sync(D, TODAY)
    seen = store.read_json(coord.seen_path(D))
    assert seen == {f"{coord.AMAZON} #full_batch": "2026-11-26", f"{coord.AMAZON} #last_submission": "2026-12-02",
                    f"{coord.AMAZON} https://{D}/a/": ["f1", "2026-11-26", "2026-12-02"]}
    c2, _ = make(home, amazon(inx=indexnow("2026-12-07", {f"https://{D}/a/": "f1", f"https://{D}/b/": "f2"})))
    new = c2.should_submit(D, f"https://{D}/b/", "bing", changed="2026-12-01", today=date(2026, 12, 8))
    assert not new.go and new.day == "2026-12-07" and "between 2026-12-02 and 2026-12-07" in new.reason
    assert c2.should_submit(D, f"https://{D}/b/", "bing", today=date(2026, 12, 8)).go  # undated: no change day, no proof
    assert c2.should_submit(D, f"https://{D}/a/", "bing", changed="2026-12-01", today=date(2026, 12, 8)).go
    c3, _ = make(home, fail={coord.AMAZON})                                              # an unreadable sibling keeps the old memory
    c3.sync(D, TODAY)
    assert store.read_json(coord.seen_path(D)) == seen


def test_inspect_room_subtracts_what_readable_engines_spent_today(home):
    sib = {"schema": coord.SCHEMA, "domain": D, "covers": ["inspect"], "claims": [], "usage": {"inspect": {"2026-12-03": 700}}}
    files = {**amazon(idx=index_csv([(f"https://{D}/{i}/", "2026-12-03", "PASS") for i in range(30)] + [(f"https://{D}/o/", "2026-12-01", "PASS")])),
             (coord.INDEX_ENGINE, f"data/coord/{D}.json"): json.dumps(sib), (coord.BACKLINKS, "public/data/autopilot.json"): autopilot()}
    c, _ = make(home, files)
    c.record(D, "inspect", [f"https://{D}/x{i}/" for i in range(20)], day=TODAY)
    room = c.inspect_room(D)
    assert room.used == {coord.AMAZON: 30, coord.INDEX_ENGINE: 700, coord.THIS_REPO: 20}
    assert room.left == 2000 - 50 - 750 and room.unknown == ()
    assert make(home)[0].inspect_room(D).unknown == (coord.AMAZON, coord.INDEX_ENGINE, coord.BACKLINKS)   # nothing readable


def test_report_counts_overlaps_per_sibling(home):
    _write_bing([{"url": f"https://{D}/a/", "submitted": "2026-12-01", "modified": ""},
                 {"url": f"https://{D}/b/", "submitted": "2026-12-01", "modified": ""}])
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-12-02", "url": f"https://{D}/p/", "fix": "internal_links", "result": "live"},
        {"date": "2026-11-10", "url": f"https://{D}/q/", "fix": "internal_links", "result": "live"}])
    files = amazon(inx=indexnow("2026-12-02", {f"https://{D}/a/": "f"}),
                   idx=index_csv([(f"https://{D}/a/", "2026-11-28", "PASS")]),
                   edits=edits_csv([("2026-12-03", D, f"https://{D}/p/", "1", "box_added"), ("2026-11-20", D, f"https://{D}/q/", "2", "box_added")]))
    c, _ = make(home, files)
    c.record(D, "inspect", [f"https://{D}/a/"], day=TODAY)
    o = c.report(D)["overlaps"]
    assert (o["submitted_by_both"], o["inspected_by_both_7d"], o["posts_edited_by_both"], o["posts_edited_by_both_3d"]) == (1, 1, 2, 1)
    assert o["by_repo"][coord.AMAZON]["submitted_by_both"] == 1


def test_report_counts_overlaps_from_every_dated_record_not_the_newest_claim(home):
    """Review finding 2: this engine saved /p/ on 11-10 and 12-02 and inspected /a/ on 11-20 and 12-03. The claims file
    keeps only the newest of each, but amazon's save on 11-11 and inspection on 11-21 overlap the older ones."""
    store.write_json(store.data("fixes", f"{D}.json"), [
        {"date": "2026-11-10", "url": f"https://{D}/p/", "post_id": 1, "fix": "internal_links", "result": "live"},
        {"date": "2026-12-02", "url": f"https://{D}/p/", "post_id": 1, "fix": "faq_schema", "result": "live"}])
    files = amazon(idx=index_csv([(f"https://{D}/a/", "2026-11-21", "PASS")]),
                   edits=edits_csv([("2026-11-11", D, f"https://{D}/p/", "1", "box_added")]))
    c, _ = make(home, files)
    c.record(D, "inspect", [f"https://{D}/a/"], day="2026-11-20")
    c.record(D, "inspect", [f"https://{D}/a/"], day=TODAY)
    assert [x.day for x in c.own(D) if x.kind == "inspect"] == ["2026-12-03"]          # the claims file: newest only
    o = c.report(D)["overlaps"]
    assert (o["posts_edited_by_both"], o["posts_edited_by_both_3d"], o["inspected_by_both_7d"]) == (1, 1, 1)
    # a later run still has every save (data/fixes); its own inspections before that run are only the newest per URL
    o2 = make(home, files)[0].report(D)["overlaps"]
    assert (o2["posts_edited_by_both_3d"], o2["inspected_by_both_7d"]) == (1, 0)


def test_report_totals_count_a_url_shared_with_two_siblings_once(home):
    _write_bing([{"url": f"https://{D}/a/", "submitted": "2026-12-01", "modified": ""}])
    doc = {"schema": coord.SCHEMA, "domain": D, "covers": ["indexnow"],
           "claims": [{"kind": "indexnow", "url": f"https://{D}/a/", "day": "2026-12-01"}]}
    c, _ = make(home, {(coord.AMAZON, f"data/coord/{D}.json"): json.dumps(doc), (coord.INDEX_ENGINE, f"data/coord/{D}.json"): json.dumps(doc)})
    o = c.report(D)["overlaps"]
    assert o["by_repo"][coord.AMAZON]["submitted_by_both"] == o["by_repo"][coord.INDEX_ENGINE]["submitted_by_both"] == 1
    assert o["submitted_by_both"] == 1


def test_run_step_writes_claims_and_report_and_logs(home, monkeypatch):
    fake = Fake(amazon(edits=edits_csv([("2026-12-02", D, f"https://{D}/a/", "1", "box_added")])))
    monkeypatch.setattr(coord, "_RUN", coord.Coord(fetch=fake, today=TODAY, log=lambda m: None))
    ctx = SimpleNamespace(day=TODAY, log=lambda m: None, cfg=SimpleNamespace(repository="douphealth/aeo-optimization"))
    res = coord.run(ctx, Site(domain=D))
    # amazon's IndexNow and inspection files and backlinks' autopilot.json were not published: unknown, never blocking
    # v20 (C29.B): each of the three inspects on the property and its spend is unknown: 100 calls each held back
    assert res["unknown"] == ["amazon-optimization", "backlink-command-center", "index-engine"] and res["inspect_left_today"] == 1650
    assert coord.own_path(D).exists()
    rep = store.read_json(store.data("coord", "report", f"{D}.json"))
    assert rep["siblings"][coord.AMAZON]["covers"] == ["edit"] and rep["unknown"]["edit"] == [coord.INDEX_ENGINE]
    assert store.read_jsonl(store.data("runlog.jsonl"))[-1]["module"] == "coord"


def test_module_helpers_share_one_run_instance(home, monkeypatch):
    fake = Fake(amazon(idx=index_csv([(f"https://{D}/a/", "2026-12-02", "PASS")])))
    coord.reset(fetch=fake, today=TODAY, log=lambda m: None)
    assert not coord.should_inspect(D, f"https://{D}/a/").go
    assert coord.should_submit(D, f"https://{D}/a/").go
    assert coord.post_recently_edited(D, f"https://{D}/a/").go
    assert coord.record(D, "inspect", [f"https://{D}/b/"], day=TODAY) == 1
    assert coord.inspect_room(D).used == {coord.THIS_REPO: 1}                            # amazon's row is from yesterday
    assert coord.current() is coord.current()
    assert len([u for u in fake.calls if "index.csv" in u]) == 1
