"""Owner-requested removal of one engine link: only class="aeo-link" links to the target are unwrapped, text kept,
backup first, logged as fix "unlink". No network: WordPress and the live fetch are faked."""
from datetime import date
from types import SimpleNamespace

from aeo import store
from aeo.config import Site
from aeo.modules import Ctx, fixer

SRC = "https://ex.com/review/watches/"
TGT = "https://ex.com/running/half-marathon/"
RAW = ('<p>Plain <a href="https://ex.com/running/half-marathon/">owner link</a> stays.</p>'
       '<div style="background:#fef3c7;border-left:5px solid #eab308"><p>Budget pick (<a class="aeo-link" '
       'href="https://ex.com/running/half-marathon/" target="_blank">Half Marathon Training</a> Plan)</p></div>'
       '<p><a class="aeo-link" href="https://ex.com/other/">other engine link</a></p>')


class FakeWP:
    def __init__(self, domain):
        self.saved = []

    def get(self, kind, pid):
        return {"id": pid, "kind": kind, "raw": RAW, "link": SRC, "modified": "2026-12-03T10:00:00"} if kind == "posts" else None

    def find(self, url):
        return None

    def helper_features(self):
        return frozenset()

    def save(self, kind, pid, content, keep_modified=False):
        self.saved.append(content)
        FakeWP.last = content


def _setup(tmp_path, monkeypatch, auth=True):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("fixes", "ex.com.json"), [{"fix": "internal_links", "url": SRC, "target": TGT, "post_id": 87992,
                                                           "result": "saved", "date": "2026-12-03"}])
    monkeypatch.setattr(fixer, "WordPress", FakeWP)
    monkeypatch.setattr(fixer, "auth_for", lambda d: ("u", "p") if auth else None)
    monkeypatch.setattr(fixer.time, "sleep", lambda s: None)
    live = SimpleNamespace(status=200, headers={}, text="<html><body><p>Budget pick (Half Marathon Training Plan)</p></body></html>", error="")
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua: live)
    return Ctx(cfg=None, day=date(2026, 12, 3), drafter=None, deliver=False)


def test_only_the_engine_link_to_the_target_is_unwrapped():
    new, n = fixer.remove_engine_link(RAW, TGT, SRC)
    assert n == 1
    assert "(Half Marathon Training Plan)" in new                       # text kept, link gone
    assert '<a href="https://ex.com/running/half-marathon/">owner link</a>' in new   # not the engine's: untouched
    assert '<a class="aeo-link" href="https://ex.com/other/">' in new   # engine link to another target: untouched


def test_unlink_backs_up_saves_and_logs(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    rec = fixer.unlink(ctx, Site(domain="ex.com"), SRC, TGT, apply=True)
    # v19 (C28.C): gone from the served page is the unlink confirmed live
    assert rec["result"] == "live" and rec["post_id"] == 87992 and "gone from the live page" in rec["detail"]
    assert "aeo-link\" href=\"https://ex.com/running/half-marathon/" not in FakeWP.last
    assert rec["backup"].endswith(".html.gz") and fixer.read_backup(tmp_path / rec["backup"]) == RAW
    log = store.read_json(store.data("fixes", "ex.com.json"))
    assert log[-1]["fix"] == "unlink" and log[-1]["result"] == "live"


def test_dry_run_and_missing_login_change_nothing(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    assert fixer.unlink(ctx, Site(domain="ex.com"), SRC, TGT, apply=False)["result"] == "planned"
    assert len(store.read_json(store.data("fixes", "ex.com.json"))) == 1
    ctx = _setup(tmp_path, monkeypatch, auth=False)
    assert fixer.unlink(ctx, Site(domain="ex.com"), SRC, TGT, apply=True)["result"] == "skipped"


def test_an_owner_link_to_the_same_target_is_not_reported_as_the_engine_link(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    live = SimpleNamespace(status=200, headers={}, error="", text='<p>See <a href="https://ex.com/running/half-marathon/">plan</a>'
                           ' and <a class="aeo-link" href="https://ex.com/other/">x</a></p>')
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua: live)
    rec = fixer.unlink(ctx, Site(domain="ex.com"), SRC, TGT, apply=True)
    assert rec["result"] == "live" and "gone from the live page" in rec["detail"]
