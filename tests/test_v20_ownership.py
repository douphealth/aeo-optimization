"""v20 (C29.B, C29.C): the ownership matrix with the Index Engine and ACE, whether the Index Engine is doing routine
index work on a site (its own recent claims, never its constant `covers` list; reported, URLs skipped one by one),
unknown sibling spend held back, quota counted before every attempt, and the
pages prune and consolidate never pick (the Index Engine's recovery work, affiliate value)."""
import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import coord, ownership, searchdata, store
from aeo.config import Site, norm_url

D = "x.com"
TODAY = date(2026, 12, 8)
IE_URL = coord.RAW.format(repo=coord.INDEX_ENGINE, path=f"data/coord/{D}.json")
ACE_EV = coord.RAW.format(repo=coord.AMAZON, path="data/evidence/urls.csv")


def ie_doc(updated=TODAY, covers=("bing", "edit", "indexnow", "inspect"), claims=(), leases=()):
    return json.dumps({"schema": coord.SCHEMA, "repo": coord.INDEX_ENGINE, "domain": D, "updated": str(updated),
                       "covers": list(covers), "claims": list(claims), "leases": list(leases)})


def make(files: dict, fail=()):
    def fetch(url):
        if url in fail:
            return 0, ""
        return (200, files[url]) if url in files else (404, "")
    return coord.Coord(fetch=fetch, today=TODAY, log=lambda *a: None)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


# ---------------- the matrix ----------------

def test_the_matrix_is_versioned_and_names_each_engines_work():
    m = ownership.matrix()
    assert m["version"] == 3      # v22 (C32.B) added writes, conflicts and siblings
    assert {"url_inspection", "bing_url_submission", "indexnow_submission", "canonical_redirect_index_recovery"} <= set(m["engines"]["index-engine"]["owns"])
    assert {"content", "answerability", "entity", "drafts", "internal_links"} <= set(m["engines"]["aeo"]["owns"])
    assert "affiliate_links" in m["engines"]["ace"]["owns"]
    assert {ownership.owner_of(k) for k in ("inspect", "bing", "indexnow")} == {"index-engine"}
    assert ownership.owner_of("edit") == ""


# ---------------- deferral ----------------

def test_index_engine_is_active_only_with_its_own_recent_work_on_the_site(home):
    recent = [{"kind": k, "url": f"https://{D}/a/", "day": str(TODAY - timedelta(days=2))} for k in ("inspect", "bing", "indexnow")]
    co = make({IE_URL: ie_doc(claims=recent)})
    for kind in ("inspect", "bing", "indexnow"):
        off, why = ownership.defer(D, kind, co, TODAY)
        assert off and "index-engine active" in why and f"did {kind} work on {D}" in why
    old = [{"kind": "bing", "url": f"https://{D}/a/", "day": str(TODAY - timedelta(days=12))}]
    off, why = ownership.defer(D, "bing", make({IE_URL: ie_doc(claims=old)}), TODAY)
    assert not off and "no bing work" in why, "a fresh file with only old claims is not work being done"


@pytest.mark.parametrize("files,fail,word", [
    ({IE_URL: ie_doc(updated=TODAY - timedelta(days=5))}, (), "stale"),
    ({}, (IE_URL,), "unreadable"),
    ({}, (), "publishes no claims file"),
    ({IE_URL: ie_doc(covers=("edit",))}, (), "do not cover"),
])
def test_stale_or_unreadable_claims_leave_the_work_with_aeo(home, files, fail, word):
    off, why = ownership.defer(D, "inspect", make(files, fail), TODAY)
    assert not off and "AEO keeps inspect" in why and word in why


def test_without_run_coordination_nothing_is_deferred(monkeypatch):
    monkeypatch.setattr(coord, "_RUN", None)
    assert ownership.defer(D, "bing")[0] is False


# ---------------- quota: unknown spend held back, every attempt counted first ----------------

def test_an_unknown_siblings_inspection_spend_is_held_back_never_zero(home):
    room = make({}).inspect_room(D, TODAY)
    assert set(room.unknown) == {coord.AMAZON, coord.INDEX_ENGINE, coord.BACKLINKS}
    assert room.held == 300 and room.left == coord.INSPECT_QUOTA - coord.INSPECT_MARGIN - 300
    readable = make({IE_URL: ie_doc()}).inspect_room(D, TODAY)
    assert coord.INDEX_ENGINE not in readable.unknown and readable.held == 200


def test_quota_is_reserved_before_the_calls_and_failed_attempts_stay_counted(home):
    co = make({})
    res = co.reserve(D, "inspect", 5, TODAY)
    usage = store.read_json(coord.own_path(D))["usage"]["inspect"][str(TODAY)]
    assert usage == 5, "on file before any call is made"
    co.settle(D, res, 3)          # 3 attempted (2 failed), 2 never sent
    co.record(D, "inspect", [f"https://{D}/a/"], TODAY, usage=False)
    assert store.read_json(coord.own_path(D))["usage"]["inspect"][str(TODAY)] == 3


def test_inspect_urls_counts_failed_and_refused_attempts():
    class Sess:
        def __init__(self):
            self.n = 0

        def post(self, url, json=None, timeout=None):
            self.n += 1
            code = 500 if self.n == 1 else 429
            return SimpleNamespace(status_code=code, raise_for_status=lambda: (_ for _ in ()).throw(
                searchdata.requests.HTTPError(str(code))), json=lambda: {})
    stats = {}
    rows = searchdata.inspect_urls(Sess(), "sc-domain:x.com", [f"https://{D}/{i}/" for i in range(5)], TODAY,
                                   log=lambda *a: None, workers=1, stats=stats)
    assert rows == [] and stats["attempts"] == 2, "the 500 and the 429 both count; the rest were never sent"


def _index_home(tmp_path):
    urls = [f"https://{D}/p{i}/" for i in range(3)]
    store.write_json(store.data("audit", f"{D}.json"), {norm_url(u): {"url": u} for u in urls})
    store.write_json(store.data("crawl", f"{D}.json"), {"sitemap_urls": [norm_url(u) for u in urls]})
    return urls


@pytest.mark.parametrize("fresh", [True, False])
def test_url_inspection_skips_only_the_urls_the_index_engine_inspected(home, monkeypatch, fresh):
    urls = _index_home(home)
    claims = [{"kind": "inspect", "url": urls[0], "day": str(TODAY - timedelta(days=1)), "detail": "Submitted and indexed"}]
    co = make({IE_URL: ie_doc(updated=TODAY if fresh else TODAY - timedelta(days=9), claims=claims)})
    monkeypatch.setattr(coord, "_RUN", co)
    monkeypatch.setattr(searchdata, "gsc_property", lambda sess, site: "sc-domain:x.com")
    asked = []
    monkeypatch.setattr(searchdata, "inspect_urls", lambda sess, prop, todo, today, log=print, **k: asked.extend(todo) or [])
    import aeo.modules.indexation as ix
    monkeypatch.setattr(ix, "canary_urls", lambda domain, today: [])
    searchdata.refresh_index(Site(domain=D), object(), TODAY, log=lambda *a: None)
    # no site-wide hand-off: whatever the file's age, only the URL the Index Engine inspected is left to it
    assert sorted(asked) == sorted(urls[1:])
    assert store.read_json(coord.own_path(D))["usage"]["inspect"][str(TODAY)] == 2, "reserved before the calls"


# ---------------- prune and consolidate never pick protected pages ----------------

def _prune_home(tmp_path, monkeypatch, **kw):
    import test_v6_ops as T
    T._home(tmp_path, monkeypatch, [T._row("dead0"), T._row("dead1"), T._row("dead2", affiliate_links=2)], **kw)
    return T


def _run_coord(monkeypatch, files, fail=()):
    co = make(files, fail)
    co.today = date(2026, 12, 8)
    monkeypatch.setattr(coord, "_RUN", co)
    return co


ACE_HEAD = "url,site,has_box,amazon_clicks,est_amazon_clicks_28d,lease_engine\n"


def test_prune_never_picks_index_engine_recovery_work_or_affiliate_pages(tmp_path, monkeypatch):
    T = _prune_home(tmp_path, monkeypatch)
    ie = ie_doc(claims=[{"kind": "bing", "url": T._u("dead0"), "day": "2026-12-01"}])
    _run_coord(monkeypatch, {IE_URL: ie, ACE_EV: ACE_HEAD + f"{T._u('dead1')},{D},1,,,\n"})
    p = T._plan()
    assert T._picked(p) == set()
    assert p["skipped"]["Index Engine recovery work (its claims)"] == 1
    assert p["skipped"]["affiliate value (ACE evidence)"] == 1
    assert p["skipped"]["affiliate links (commercial value)"] == 1          # the engine's own crawl


def test_prune_is_blocked_when_the_index_engines_claims_cannot_be_read(tmp_path, monkeypatch):
    T = _prune_home(tmp_path, monkeypatch)
    _run_coord(monkeypatch, {ACE_EV: ACE_HEAD}, fail=(IE_URL,))
    p = T._plan()
    assert p["picks"] == [] and any(b.startswith("Index Engine recovery work not known") for b in p["blockers"])
    _run_coord(monkeypatch, {IE_URL: ie_doc()}, fail=(ACE_EV,))
    p = T._plan()
    assert p["picks"] == [] and any(b.startswith("affiliate value not known") for b in p["blockers"])
    _run_coord(monkeypatch, {IE_URL: ie_doc(), ACE_EV: ACE_HEAD})
    assert T._picked(T._plan()) == {"dead0", "dead1"}, "readable and nothing to protect: the gates decide as before"


def test_an_old_index_engine_claim_is_not_recovery_work(tmp_path, monkeypatch):
    T = _prune_home(tmp_path, monkeypatch)
    ie = ie_doc(claims=[{"kind": "indexnow", "url": T._u("dead0"), "day": "2026-10-01"},
                        {"kind": "inspect", "url": T._u("dead1"), "day": "2026-12-07"}])   # an inspection alone is routine
    _run_coord(monkeypatch, {IE_URL: ie, ACE_EV: ACE_HEAD})
    assert T._picked(T._plan()) == {"dead0", "dead1"}


def test_consolidate_never_merges_away_a_protected_page():
    from aeo.modules import consolidate as C
    p = {"url": f"https://{D}/weak/", "affiliate_links": 0, "audit": {}, "title": "w", "evidence": {}}
    kp = {"url": f"https://{D}/keep/", "affiliate_links": 0, "title": "k", "evidence": {}}
    why = C.weak_problem(p, kp, TODAY, {}, set(), set(), set(), set(), None,
                         protect={norm_url(p["url"]): "Index Engine recovery work (its claims)"})
    assert why == "Index Engine recovery work (its claims)"
    why = C.weak_problem({**p, "affiliate_links": 1}, {**kp, "affiliate_links": 4}, TODAY, {}, set(), set(), set(), set(), None)
    assert why.startswith("affiliate links (commercial value)")
    assert C.weak_problem({**p, "affiliate_links": None}, kp, TODAY, {}, set(), set(), set(), set(), None).startswith("affiliate links not known")
    assert C.keeper_problem(kp, TODAY, {}, set(), set(), protect={norm_url(kp["url"]): "Index Engine recovery work (its claims)"})
