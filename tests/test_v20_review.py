"""Adversarial review of v20: repro tests. Each one is expected to FAIL on v20 (sockets blocked by conftest, store
root and journal in tmp)."""
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from aeo import coord, ownership, searchdata, sharedlocks as sl, store, wp as wpmod
from aeo.config import Site, norm_url

D = "x.com"
TODAY = date(2026, 12, 8)
IE_URL = coord.RAW.format(repo=coord.INDEX_ENGINE, path=f"data/coord/{D}.json")


def ie_doc(claims=(), usage=None):
    # exactly what index-engine engine/portfolio_coord.py build() publishes (@15c6b85): `covers` is a constant list
    # for every site, `updated` is the day the document was built
    return json.dumps({"schema": coord.SCHEMA, "repo": coord.INDEX_ENGINE, "domain": D, "updated": str(TODAY),
                       "keep_days": 30, "acts": ["bing", "edit", "indexnow", "inspect"],
                       "covers": ["bing", "edit", "indexnow", "inspect"], "usage": usage or {}, "claims": list(claims)})


def make(files):
    return coord.Coord(fetch=lambda url: (200, files[url]) if url in files else (404, ""), today=TODAY,
                       log=lambda *a: None)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


# ---------------- 1. deferral leaves pages nobody inspects / submits ----------------

def test_defer_bing_requires_index_engine_to_actually_submit_on_the_site(home):
    """IE's file is fresh, but it holds no Bing/IndexNow claim and no usage for this site in 30 days (IE has no Bing
    channel here): `covers` is IE's constant list, so it is no evidence. AEO must keep Bing submission."""
    co = make({IE_URL: ie_doc()})
    off, why = ownership.defer(D, "bing", co, TODAY)
    assert not off, f"deferred although the Index Engine never submitted anything on {D}: {why}"


def test_deferred_inspection_still_covers_a_url_index_engine_never_inspected(home, monkeypatch):
    """A new URL in the sitemap, never inspected by anybody. IE's fresh file has no inspect claim for it. The per-URL
    sibling check (should_inspect) already skips what IE inspected; the blanket deferral drops this URL too."""
    new, old = f"https://{D}/new-post/", f"https://{D}/old/"
    store.write_json(store.data("audit", f"{D}.json"), {norm_url(u): {"url": u} for u in (new, old)})
    store.write_json(store.data("crawl", f"{D}.json"), {"sitemap_urls": [norm_url(new), norm_url(old)]})
    co = make({IE_URL: ie_doc(claims=[{"kind": "inspect", "url": old, "day": str(TODAY - timedelta(days=1)),
                                       "detail": "Submitted and indexed"}])})
    monkeypatch.setattr(coord, "_RUN", co)
    monkeypatch.setattr(searchdata, "gsc_property", lambda sess, site: "sc-domain:x.com")
    asked = []
    monkeypatch.setattr(searchdata, "inspect_urls", lambda sess, prop, todo, today, log=print, **k: asked.extend(todo) or [])
    import aeo.modules.indexation as ix
    monkeypatch.setattr(ix, "canary_urls", lambda domain, today: [])
    searchdata.refresh_index(Site(domain=D), object(), TODAY, log=lambda *a: None)
    assert new in asked, "a never-inspected URL is left to the Index Engine, which has no claim on it"


# ---------------- 2. shared lock: draft posts lock the home page; enforce blocks the engine's own rollback ----------------

class DraftWP:
    """One draft post (WordPress reports a draft's link as home/?p=ID) and a published one."""

    def __init__(self, root: Path):
        self.root, self.seen_keys = root, []
        self.headers, self.auth, self.cookies = {}, None, {}
        self.status, self.meta = "draft", {}

    def _keys(self):
        return sorted(str(p.relative_to(self.root)).replace("\\", "/") for p in self.root.rglob("*.json"))

    def get(self, url, params=None, timeout=None):
        from test_v20_locks import Resp
        pid = int(url.rsplit("/", 1)[-1]) if url.rsplit("/", 1)[-1].isdigit() else 5
        slug = "keto-guide" if pid == 5 else f"post-{pid}"
        return Resp(200, {"id": pid, "status": self.status, "slug": slug,
                          "link": f"https://{D}/?p={pid}" if self.status == "draft" else f"https://{D}/{slug}/",
                          "permalink_template": f"https://{D}/%postname%/",
                          "modified": "2026-12-01T00:00:00", "meta": self.meta})

    def post(self, url, params=None, json=None, timeout=None):
        from test_v20_locks import Resp
        self.seen_keys.append(self._keys())
        if "status" in (json or {}):
            self.status = json["status"]
        if "meta" in (json or {}):
            self.meta.update(json["meta"])
        return Resp(200, {"id": 5, "status": self.status, "meta": self.meta, "modified_gmt": "x"})


def test_restoring_a_drafted_post_locks_the_posts_address_not_the_home_page(tmp_path, monkeypatch):
    monkeypatch.setenv("AEO_LOCKS_URL", tmp_path.as_uri())
    monkeypatch.setenv("AEO_SHARED_LOCKS", "enforce")
    sl._locker[:] = [None, None]
    fake = DraftWP(tmp_path)
    c = wpmod.WordPress(D, session=fake)
    c.set_status("posts", 5, "publish", slug="keto-guide")     # what unmerge / duplicate_draft's restore call
    held = fake.seen_keys[-1]
    assert held, "a lock was taken"
    assert sl.key_for(f"https://{D}/") not in held, f"the lock record is the home page's ({held})"


def test_enforce_holds_rollback_when_the_store_drops(tmp_path, monkeypatch):
    """prune: noindex written under a lock, the live check fails, the lock store stops answering: the revert of the
    engine's own write is refused and the page stays noindexed (CLAUDE.md: revert on failure)."""
    from aeo.modules import prune
    monkeypatch.setenv("AEO_LOCKS_URL", tmp_path.as_uri())
    monkeypatch.setenv("AEO_SHARED_LOCKS", "enforce")
    sl._locker[:] = [None, None]
    fake = DraftWP(tmp_path)
    fake.status = "publish"
    c = wpmod.WordPress(D, session=fake)
    url = f"https://{D}/keto-guide/"
    prune._write_meta(c, "posts", 5, prune.YOAST_KEY, "1", url=url)
    assert fake.meta[prune.YOAST_KEY] == "1"

    def down(self, key):
        raise OSError("lock store unreachable")
    monkeypatch.setattr(sl.FileCAS, "read", down)
    got = prune._revert(c, "yoast", "posts", 5, prune.YOAST_KEY, "")
    assert got == "failed: LockRefused" and fake.meta[prune.YOAST_KEY] == "1"
    assert any(e["kind"] == "restore_blocked" for e in sl.EVENTS)


# ---------------- review fixes beyond the repro tests ----------------

def test_the_index_engine_is_active_only_with_its_own_recent_work(home):
    recent = [{"kind": "bing", "url": f"https://{D}/a/", "day": str(TODAY - timedelta(days=3))}]
    assert ownership.defer(D, "bing", make({IE_URL: ie_doc(claims=recent)}), TODAY)[0]
    assert ownership.defer(D, "inspect", make({IE_URL: ie_doc(usage={"inspect": {str(TODAY - timedelta(days=1)): 40}})}), TODAY)[0]
    assert not ownership.defer(D, "inspect", make({IE_URL: ie_doc(usage={"inspect": {str(TODAY - timedelta(days=9)): 40}})}), TODAY)[0]


def test_bing_and_indexnow_submit_what_the_index_engine_never_sent(home, monkeypatch):
    """No site-wide cut in bing.submit_run: with a fresh Index Engine file that claims nothing, the due URL is sent."""
    from aeo.modules import bing
    co = make({IE_URL: ie_doc(claims=[{"kind": "bing", "url": f"https://{D}/other/", "day": str(TODAY)}])})
    monkeypatch.setattr(coord, "_RUN", co)
    src = Path(bing.__file__).read_text(encoding="utf-8")
    assert "ownership.defer" not in src
    import aeo.modules.publish_index as pi
    assert "ownership.defer" not in Path(pi.__file__).read_text(encoding="utf-8")
    assert "ownership.defer" not in Path(searchdata.__file__).read_text(encoding="utf-8")


def _prune_home(tmp_path, monkeypatch):
    import test_v6_ops as T
    T._home(tmp_path, monkeypatch, [T._row("dead0"), T._row("dead1")])
    return T


def test_a_sibling_that_publishes_nothing_never_blocks_prune(tmp_path, monkeypatch):
    """v18's rule: Index Engine and ACE publishing no file is not a blocker; only a published file that cannot be read is."""
    T = _prune_home(tmp_path, monkeypatch)
    co = coord.Coord(fetch=lambda url: (404, ""), today=TODAY, log=lambda *a: None)
    monkeypatch.setattr(coord, "_RUN", co)
    p = T._plan()
    assert not [b for b in p["blockers"] if "Index Engine" in b or "affiliate value" in b], p["blockers"]
    assert T._picked(p) == {"dead0", "dead1"}
    assert ownership.recovering(D, co, TODAY) == (set(), "index-engine claims: not published")
    assert ownership.claims_line(D, co, TODAY) == "Index Engine claims: not published"
    down = coord.Coord(fetch=lambda url: (0, "") if url == IE_URL else (404, ""), today=TODAY, log=lambda *a: None)
    monkeypatch.setattr(coord, "_RUN", down)
    assert any(b.startswith("Index Engine recovery work not known") for b in T._plan()["blockers"])
    assert ownership.claims_line(D, down, TODAY).startswith("Index Engine claims: unreadable")


def test_doctor_shows_the_index_engine_claims_line(home, monkeypatch):
    from aeo.config import Config
    from aeo.modules import doctor
    monkeypatch.setattr(coord, "_RUN", make({}))
    lines = []
    doctor.run(Config(sites=[Site(domain=D)]), [Site(domain=D)], TODAY, log=lines.append)
    rep = store.read_json(store.data("connections.json"))
    assert rep["index_engine"][D] == "Index Engine claims: not published"
    assert "index_engine" not in rep["sites"][D], "sites[<domain>] holds source rows only"
    assert f"doctor: [{D}] Index Engine claims: not published" in lines


class OwnWP(DraftWP):
    def __init__(self, root):
        super().__init__(root)
        self.status = "publish"


def test_a_restore_never_overwrites_another_engines_lock_silently(tmp_path, monkeypatch):
    from aeo.modules import prune
    monkeypatch.setenv("AEO_LOCKS_URL", tmp_path.as_uri())
    monkeypatch.setenv("AEO_SHARED_LOCKS", "enforce")
    sl._locker[:] = [None, None]
    fake = OwnWP(tmp_path)
    c = wpmod.WordPress(D, session=fake)
    url = f"https://{D}/keto-guide/"
    prune._write_meta(c, "posts", 5, prune.YOAST_KEY, "1", url=url)
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    cas = sl.FileCAS(tmp_path)
    rec, ver = cas.read(sl.key_for(url))
    rec = rec or {"url": url, "fence": 0, "holders": []}
    rec["holders"] = [{"engine": "index-engine", "scopes": ["indexing"], "token": 9, "key": "k", "revision": "",
                       "acquired": sl._iso(now), "expires": sl._iso(now + timedelta(minutes=20))}]
    rec["fence"] = 9
    assert cas.write(sl.key_for(url), rec, ver)
    got = prune._revert(c, "yoast", "posts", 5, prune.YOAST_KEY, "")
    assert got.startswith("failed") and fake.meta[prune.YOAST_KEY] == "1", "another engine's lock is never overridden"
    assert any(e["kind"] == "restore_blocked" for e in sl.EVENTS)
    from aeo import journal
    assert any(r.get("phase") == "refused" and r.get("restore") for r in journal.entries(D))


def test_an_owner_undo_requires_a_live_lock_store(tmp_path, monkeypatch):
    monkeypatch.setenv("AEO_LOCKS_URL", tmp_path.as_uri())
    monkeypatch.setenv("AEO_SHARED_LOCKS", "enforce")
    sl._locker[:] = [None, None]

    def down(self, key):
        raise OSError("lock store unreachable")
    monkeypatch.setattr(sl.FileCAS, "read", down)
    fake = OwnWP(tmp_path)
    c = wpmod.WordPress(D, session=fake)
    with pytest.raises(wpmod.LockRefused):          # an ordinary write: fail closed
        c.set_status("posts", 5, "draft", url=f"https://{D}/keto-guide/")

    @sl.undo
    def owner_undo():
        return c.set_status("posts", 5, "draft", url=f"https://{D}/keto-guide/")
    with pytest.raises(wpmod.LockRefused, match="restore not made"):
        owner_undo()
    assert fake.status == "publish"
    from aeo.modules import consolidate, fixer, prune, seo_meta, tier_a
    for fn in (fixer.unlink, tier_a.revert, prune.revert_page, consolidate.unmerge, seo_meta.revert):
        assert getattr(fn, "__wrapped__", None) is not None, f"{fn.__module__}.{fn.__name__} is not an undo"


def test_unlink_records_a_refused_save(tmp_path, monkeypatch):
    from aeo.modules import fixer
    from aeo.modules import Ctx
    monkeypatch.setattr(store, "ROOT", tmp_path)
    src, tgt = f"https://{D}/a/", f"https://{D}/b/"
    post = {"kind": "posts", "id": 5, "link": src, "raw": f'<p>see <a href="{tgt}" data-aeo="1">b</a></p>'}

    class WP:
        def __init__(self, *a, **k):
            pass

        def get(self, kind, pid):
            return post

        def find(self, url):
            return post

        def helper_features(self):
            return frozenset()
    monkeypatch.setattr(fixer, "WordPress", WP)
    monkeypatch.setattr(fixer, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(fixer, "remove_engine_link", lambda raw, t, s: ("<p>see b</p>", 1))

    def refuse(*a, **k):
        raise wpmod.LockRefused("shared write lock: locked by ace")
    monkeypatch.setattr(fixer, "_save", refuse)
    monkeypatch.setattr(fixer, "write_backup", lambda *a, **k: "backups/x")
    ctx = Ctx(cfg=None, day=TODAY, drafter=None, log=lambda *a: None)
    rec = fixer.unlink(ctx, Site(domain=D), src, tgt, apply=True)
    assert rec["result"] == "failed" and "LockRefused" in rec["detail"]
    assert store.read_json(store.data("fixes", f"{D}.json"))[-1]["result"] == "failed"


def test_enforce_defers_past_the_runs_locked_write_cap_and_restores_are_never_capped(tmp_path, monkeypatch):
    monkeypatch.setenv("AEO_LOCKS_URL", tmp_path.as_uri())
    monkeypatch.setenv("AEO_SHARED_LOCKS", "enforce")
    monkeypatch.setenv("AEO_LOCKS_MAX_WRITES", "1")
    sl._locker[:] = [None, None]
    fake = OwnWP(tmp_path)
    c = wpmod.WordPress(D, session=fake)
    c.set_status("posts", 5, "draft", url=f"https://{D}/keto-guide/")
    with pytest.raises(wpmod.LockDeferred):
        c.set_status("posts", 6, "draft", url=f"https://{D}/other/")
    with sl.restoring():
        assert c.set_status("posts", 5, "publish", url=f"https://{D}/keto-guide/") == "publish"
    monkeypatch.setenv("AEO_SHARED_LOCKS", "observe")
    sl._count["writes"] = 1
    # v24: observe never blocks (the documented default); the journal's own ceilings still count
    assert c.set_status("posts", 7, "draft", url=f"https://{D}/third/") == "draft", "observe never blocks"
    monkeypatch.delenv("AEO_LOCKS_MAX_WRITES")
    monkeypatch.setenv("AEO_LOCKS_URL", "github://o/r@ace-locks")
    assert sl.max_writes() == sl.GITHUB_MAX_WRITES


def test_github_store_creates_a_missing_lock_branch_like_ace():
    from test_v20_locks import Resp
    calls = []

    class S:
        headers = {}

        def put(self, url, json=None, timeout=None):
            calls.append(("put", url))
            if len([c for c in calls if c[0] == "put"]) == 1:
                return Resp(404, {"message": "Branch ace-locks not found"})
            return Resp(201, {})

        def get(self, url, params=None, timeout=None):
            calls.append(("get", url))
            return Resp(200, {"default_branch": "main"} if url.endswith("/repos/o/r") else {"object": {"sha": "abc"}})

        def post(self, url, json=None, timeout=None):
            calls.append(("post", url, json))
            return Resp(201, {})
    cas = sl.GitHubCAS("o/r", "ace-locks", "", session=S())
    assert cas.write("x.com/k.json", {"url": "u", "fence": 1, "holders": []}, None)
    assert ("post", "https://api.github.com/repos/o/r/git/refs", {"ref": "refs/heads/ace-locks", "sha": "abc"}) in calls


def test_a_draft_request_wordpress_answered_with_an_error_made_nothing(home, monkeypatch):
    from aeo import journal
    from aeo.modules import demand
    from test_v20_locks import Resp

    class WP:
        domain, base = D, f"https://{D}/wp-json/wp/v2"

        def __init__(self, code):
            self.code = code
            self.session = self

        def post(self, url, params=None, json=None, timeout=None):
            if self.code is None:
                raise TimeoutError("read timed out")
            return Resp(self.code, {"code": "rest_error"})

        def _check(self, resp):
            resp.raise_for_status()
            return resp
    with pytest.raises(RuntimeError):
        demand.create_draft(WP(500), "T", "<p>x</p>", key="k1")
    rows = [r for r in journal.entries(D) if r.get("op") == "create_draft"]
    assert [r["phase"] for r in rows] == ["sent", "failed"] and rows[1]["http"] == 500
    with pytest.raises(TimeoutError):
        demand.create_draft(WP(None), "T", "<p>x</p>", key="k2")
    assert [r["phase"] for r in journal.entries(D) if r.get("brief") == "k2"] == ["sent", "unanswered"]
    assert {r["req"] for r in journal.unfinished(D)} == {r["req"] for r in journal.entries(D) if r.get("brief") == "k2"}
