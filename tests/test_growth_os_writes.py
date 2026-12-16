"""Engine writes under the owner's limits and the journal (docs/engine-contracts.md C31.D): only an explicit rollback
passes the daily limit, a refused write is "failed", a lost answer is settled or "unknown". No network."""
from datetime import date
from types import SimpleNamespace

import pytest
import requests

import test_consolidate as tc
from aeo import journal, sharedlocks, store, wp as wpmod
from aeo.config import Site
from aeo.http import Fetched
from aeo.modules import consolidate, demand, fixer, prune, seo_auto, seo_meta, tier_a
from test_v20_locks import URL, FakeWP, Resp

D, DAY = "gearuptofit.com", date(2026, 12, 12)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)


def cap(n, scope="*", exclude=()):
    store.write_json(store.path("control", "growth.json"), {scope: {"limit": n, "exclude": list(exclude)}})


def client(fake=None):
    c = wpmod.WordPress(D, session=fake or FakeWP(None))
    c.get("posts", 5)
    return c


def phases(op):
    return [r["phase"] for r in journal.entries(D) if r["op"] == op]


class Answer(Resp):
    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


# ---------------- a second new edit of a post is not a rollback ----------------

def test_the_owner_limit_counts_a_second_new_edit_of_a_post():
    fake = FakeWP(None)
    c = client(fake)
    cap(1)
    c.save("posts", 5, "new links")
    with pytest.raises(wpmod.WriteConflict, match="Daily WP request limit"):
        c.set_seo_meta("posts", 5, description="A new description")
    with pytest.raises(wpmod.WriteConflict):
        c.save("posts", 5, "a second new edit")
    assert len(fake.posts) == 1
    with sharedlocks.restoring():
        assert c.save("posts", 5, "old") == "old"
    assert [bool(r.get("restore")) for r in journal.entries(D) if r["phase"] == "sent"] == [False, True]


def test_a_redirect_after_the_keeper_save_counts_and_names_its_refusal():
    fake = FakeWP(None)
    c = client(fake)
    cap(1)
    c.save("posts", 5, "keeper")
    assert consolidate.Redirects(c).add("/weak/", 5).endswith("Daily WP request limit reached")
    assert len(fake.posts) == 1


def test_a_demand_draft_is_one_of_the_requests_the_owner_limits():
    cap(0)
    fake = FakeWP(None)
    with pytest.raises(wpmod.WriteConflict):
        demand.create_draft(client(fake), "T", "<p>x</p>", key="k")
    assert not fake.posts and not phases("create_draft")


# ---------------- every rollback the engine makes passes a limit that is used up ----------------

class Seen:
    """A WordPress client that notes whether each write was made as a rollback."""
    domain, base, last_modified = D, f"https://{D}/wp-json/wp/v2", "m"

    def __init__(self, **kw):
        self.writes, self.session = [], self
        self.__dict__.update(kw)

    def _note(self, *what):
        self.writes.append((*what, sharedlocks.restoring_now()))

    def save(self, kind, pid, content, keep_modified=False):
        self._note("save", content)
        self.raw = content
        return content

    def set_status(self, kind, pid, status, slug=None, url=None):
        self._note("status", status)
        self.status = status
        return status

    def set_seo_meta(self, kind, pid, keep_modified=False, **values):
        self._note("seo", values)
        return True

    def get(self, kind, pid):
        return {"kind": kind, "id": pid, "raw": self.raw, "modified": "m", "link": URL}


def test_tier_a_puts_content_back_as_a_rollback():
    w = Seen(raw="new")
    tier_a._restore(w, {"kind": "posts", "id": 5}, "old")
    assert w.writes == [("save", "old", True)]


def test_seo_auto_puts_fields_back_as_a_rollback(monkeypatch):
    monkeypatch.setattr(seo_auto.time, "sleep", lambda s: None)
    monkeypatch.setattr(seo_auto, "_look", lambda url: Fetched(url=url, status=500))
    w = Seen()
    rec = {"id": "x", "fix": "seo_description", "url": URL, "after": {"description": "new"}, "how": "h"}
    out = seo_auto.write(SimpleNamespace(day=DAY, owner="o", log=print), Site(domain=D), w,
                         {"kind": "posts", "id": 5, "link": URL, "modified": "m", "raw": "r"}, [rec], {"description": "old"})
    assert [(x[1], x[2]) for x in w.writes] == [({"description": "new"}, False), ({"description": "old"}, True)]
    assert out[0]["result"] == "reverted"


def test_prune_puts_the_robots_field_back_as_a_rollback(monkeypatch):
    seen = []
    monkeypatch.setattr(prune, "_write_meta", lambda *a, **k: seen.append(sharedlocks.restoring_now()) or {"meta": {}})
    prune._revert(Seen(), "yoast", "posts", 5, prune.ROBOTS_KEYS["yoast"], None)
    assert seen == [True]


def test_a_duplicate_that_was_the_served_copy_is_put_back_as_a_rollback(monkeypatch):
    monkeypatch.setattr(fixer.time, "sleep", lambda s: None)
    w = Seen(status="publish")
    w.post_state = lambda kind, pid: {"id": pid, "kind": kind, "status": w.status, "slug": "s", "link": URL, "modified": "m"}
    page = lambda n: Fetched(url=URL, final_url=URL, status=200, text=f'<body class="postid-{n}">x</body>')   # noqa: E731
    monkeypatch.setattr(fixer, "_live_ok", lambda f: "")
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua, **k: page(7 if w.status == "publish" else 99))
    job = {"url": URL, "served_id": 7, "draft_id": 5, "kind": "posts"}
    rec = fixer.draft_one(SimpleNamespace(day=DAY, owner="o", log=print), Site(domain=D), w, job, True)
    assert w.writes == [("status", "draft", False), ("status", "publish", True)], rec


def test_a_demand_draft_that_went_live_is_taken_back_as_a_rollback():
    w = Seen()
    w.post = lambda url, **k: Resp(200, {"id": 8, "status": "publish", "link": URL})
    w._check = lambda r: r
    w.post_state = lambda kind, pid: {"status": w.status}
    assert demand.create_draft(w, "T", "<p>x</p>", key="k")["status"] == "draft"
    assert w.writes == [("status", "draft", True)]


def test_every_owner_undo_command_is_a_rollback():
    for fn in (fixer.unlink, tier_a.revert, seo_meta.revert, prune.revert_page, consolidate.unmerge):
        assert getattr(fn, "__wrapped__", None), fn


# ---------------- a merge is done whole or not started ----------------

def test_a_merge_that_would_pass_the_limit_half_way_is_not_started(tmp_path, monkeypatch):
    site = tc._wsite(tmp_path, monkeypatch, permit_three_for_fixture=False)
    cap(2)
    tc._run()
    assert site.calls == [] and site.posts[2]["status"] == "publish"
    cap(3)
    tc._run()
    assert not site.calls and site.posts[2]["status"] == "publish", "owner limits cannot raise the hard batch cap"


def test_a_merge_of_an_excluded_page_is_not_started(tmp_path, monkeypatch):
    site = tc._wsite(tmp_path, monkeypatch)
    cap(None, tc.DOM, ["/monstera-care-tips"])
    tc._run()
    assert site.calls == []


# ---------------- the journal's outcome is WordPress's answer ----------------

@pytest.mark.parametrize("code,phase", [(403, "failed"), (500, "failed"), (502, "unknown"), (504, "unknown")])
def test_a_helper_write_that_was_refused_is_never_done(code, phase, monkeypatch):
    from aeo import limits
    # Four operation types in one synthetic case, without changing production ceilings.
    monkeypatch.setattr(limits, "SITE_REQUESTS_24H", 4)
    fake = FakeWP(None)
    c = client(fake)
    fake.post = fake.delete = lambda *a, **k: Answer(code, {"code": "nope"})
    try:
        assert c.set_seo_meta("posts", 5, description="New text") is False
    except requests.HTTPError:
        assert code >= 500
    assert phases("seo_meta") == ["sent", phase]
    if phase == "unknown":
        # A gateway timeout may still land; the same post cannot accept another mutation
        # during this run. Test each helper's failure independently below.
        with pytest.raises(wpmod.JournalPending):
            prune._write_meta(c, "posts", 5, prune.ROBOTS_KEYS["yoast"], "1", url=URL)
        assert phases("robots") == ["held"]
        journal.owner_settle(journal.pending(D, 5, other_runs=False)[0]["req"])
    try:
        assert prune._write_meta(c, "posts", 5, prune.ROBOTS_KEYS["yoast"], "1", url=URL) == {"error": f"HTTP {code}"}
    except requests.HTTPError:
        assert code >= 500
    assert phases("robots") == (["held"] if phase == "unknown" else []) + ["sent", phase]
    if phase == "unknown":
        journal.owner_settle(journal.pending(D, 5, other_runs=False)[0]["req"])
    red = consolidate.Redirects(c)
    assert red.add("/weak/", 5) == f"HTTP {code} nope"
    if phase == "unknown":
        journal.owner_settle(journal.pending(D, 5, other_runs=False)[0]["req"])
    assert red.remove("/weak/") == f"HTTP {code} nope"
    assert phases("redirect_add") == (["sent", phase, "superseded"] if phase == "unknown" else ["sent", phase])
    assert phases("redirect_remove") == ["sent", phase]


def test_a_gateway_answer_whose_write_landed_is_done():
    fake = FakeWP(None)
    c = client(fake)
    real = fake.post

    def lost(*a, **k):
        real(*a, **k)
        return Answer(502, {})
    fake.post = lost
    assert c.set_seo_meta("posts", 5, description="New text") is True
    assert phases("seo_meta") == ["sent", "done"]


@pytest.mark.parametrize("exc", [
    requests.exceptions.InvalidURL("x"), requests.exceptions.MissingSchema("x"),
    requests.ConnectionError("HTTPSConnectionPool(...): NameResolutionError(\"Failed to resolve 'x'\")")])
def test_a_request_that_never_left_is_no_lost_answer(exc):
    assert not wpmod.ambiguous(exc)
    assert wpmod.ambiguous(requests.ConnectionError("('Connection aborted.', RemoteDisconnected())"))


def test_tier_a_never_says_nothing_changed_when_the_answer_was_lost(monkeypatch):
    monkeypatch.setattr(tier_a, "_look", lambda url: (None, None))
    monkeypatch.setattr(tier_a, "_state", lambda live: "ok")
    w = Seen(raw="old")
    w.save = lambda *a, **k: (_ for _ in ()).throw(requests.ReadTimeout("no answer"))
    ctx = SimpleNamespace(day=DAY, owner="o", log=print)
    post = {"kind": "posts", "id": 5, "raw": "old", "link": URL, "modified": "m"}
    rec = tier_a.write(ctx, Site(domain=D), w, post, {"id": "ta-1", "fix": tier_a.KIND, "date": str(DAY),
                       "url": URL, "post_id": 5, "kind": "posts"}, "new", keep=False)
    assert rec["result"] == "saving" and "outcome unknown" in rec["detail"]
    w.raw = "new"                                                  # it landed a moment later: the next run sees it
    tier_a.reconcile(ctx, Site(domain=D), w)
    assert store.read_json(tier_a._fixes_path(D))[0]["result"] == "unconfirmed"
