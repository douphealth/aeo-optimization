"""v22 review fixes beyond the reviewer's repros (tests/test_v22_review_repros.py): the owner's journal settle, doctor's
dead-letter close and allow-list check, setup_remote's allow list, a save undone by the engine's own restore, and one
re-inspection per URL."""
from datetime import date

from aeo import control, journal, store
from aeo.modules import doctor

from test_setup_remote import _load


def _sent(op="abcdef0123456789", **kw):
    return journal.record("seo_meta", "ex.com", "sent", req=kw.pop("req", "a1b2c3d4e5f6"), op_id=op, kind="posts", post_id=5,
                          url="https://ex.com/p/", **kw)


def test_aeo_decide_journal_settle_settles_the_line_and_closes_its_row(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    assert control.parse_cli(["journal", "settle", "a1b2c3d4e5f6"]) == ("journal", "a1b2c3d4e5f6", "settle", "")
    assert control.validate("journal", "a1b2c3d4e5f6", "settle") is None
    assert control.validate("journal", "abcdef0123456789", "settle")      # an op id is not a request id (review 2)
    assert control.validate("journal", "../x", "settle")
    _sent()
    row = store.add_action("ex.com", "Check whether ...", "journal", owner="owner", key="journal dead-letter a1b2c3d4e5f6")[0]
    assert journal.owner_settle("a1b2c3d4e5f6") == 1
    assert not journal.pending("ex.com", 5, other_runs=False)
    assert next(r for r in store.actions() if r["id"] == row["id"])["status"] == "done"


def test_doctor_closes_a_dead_letter_row_once_its_line_is_settled(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    line = _sent()
    row = store.add_action("ex.com", "Check whether ...", "journal", owner="owner", key="journal dead-letter a1b2c3d4e5f6")[0]
    doctor.journal_dead_letters(date(2026, 12, 13))
    assert next(r for r in store.actions() if r["id"] == row["id"])["status"] != "done"      # still open: stays
    journal.settle(line, "done", "the live field holds the change")
    doctor.journal_dead_letters(date(2026, 12, 14))
    closed = next(r for r in store.actions() if r["id"] == row["id"])
    assert closed["status"] == "done" and "no longer unresolved" in closed["evidence"]


def test_a_field_line_settles_from_the_field_value():
    line = {"settle_by": "meta", "expect": journal.expect_hash({"k": "A  description"}), "expect_keys": ["k"]}
    assert journal.settle_field(line, {"k": "A description"})[0] == "done"
    assert journal.settle_field(line, {"k": "Another"})[0] == "superseded"
    assert journal.settle_field(line, None)[0] == ""


def test_a_save_undone_by_the_engines_own_restore_is_not_called_failed():
    from aeo.sharedlocks import revision
    line = {"run": "run-1", "at": "2026-12-12T06:00:00Z", "req": "a", "kind": "posts", "post_id": 5,
            "rev_after": revision("new"), "rev_before": revision("old")}
    undo = {"run": "run-1", "at": "2026-12-12T06:00:05Z", "req": "b", "kind": "posts", "post_id": 5, "phase": "done",
            "restore": True}
    assert journal.settle_from(line, "old")[0] == "failed"
    assert journal.settle_from(line, "old", [line, undo])[0] == "superseded"


def test_doctor_flags_a_missing_allow_list_only_when_setup_recorded_one(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    assert doctor.control_api_setup() == {}
    store.write_json(store.path("control", "remote-setup.json"), {"host": "h", "env": ["DASHBOARD_HOST"], "allowed_emails": 0})
    assert "ALLOWED_EMAILS" in doctor.control_api_setup()["problem"]
    store.write_json(store.path("control", "remote-setup.json"),
                     {"host": "h", "env": ["ALLOWED_EMAILS", "DASHBOARD_HOST"], "allowed_emails": 1})
    assert "problem" not in doctor.control_api_setup()


def test_setup_remote_takes_the_allow_list_from_the_login_policy_or_saves_nothing():
    m = _load()

    class CF:
        def __init__(self, policies):
            self.policies = policies

        def call(self, method, path, body=None):
            return 200, {"result": self.policies}
    pol = [{"decision": "allow", "include": [{"email": {"email": "Owner@Example.com"}}, {"everyone": {}}]},
           {"decision": "deny", "include": [{"email": {"email": "x@example.com"}}]}]
    assert m.policy_emails(CF(pol), "A1", {"id": "APP"}) == ["owner@example.com"]
    assert m.policy_emails(CF([]), "A1", {"id": "APP"}) == []


def test_one_reinspection_per_url(monkeypatch, tmp_path):
    from aeo import recovery
    monkeypatch.setattr(recovery, "load", lambda d: {"tracking": {
        "a": {"url": "https://ex.com/p/", "inspect_queued": True},
        "b": {"url": "https://www.ex.com/p", "inspect_queued": True},
        "c": {"url": "https://ex.com/q/", "inspect_queued": False}}})
    assert recovery.reinspect_urls("ex.com") == ["https://ex.com/p/"]


def test_setup_remote_saves_nothing_without_an_allow_list(monkeypatch, capsys):
    m = _load()
    dom = "aeo-optimization.pages.dev"
    app = {"id": "APP", "aud": "AUD9", "domain": dom, "self_hosted_domains": [dom, f"*.{dom}"]}
    calls = []

    def call(self, method, path, body=None):
        calls.append((method, path))
        if path.startswith("/accounts?"):
            return 200, {"result": [{"id": "A1", "name": "Mine"}]}
        if path == "/accounts/A1/pages/projects/aeo-optimization":
            return 200, {"result": {"subdomain": dom, "deployment_configs": {"production": {"env_vars": {}}}}}
        if path == "/accounts/A1/access/organizations":
            return 200, {"result": {"auth_domain": "acme.cloudflareaccess.com"}}
        if path.startswith("/accounts/A1/access/apps?"):
            return 200, {"result": [app]}
        if path == "/accounts/A1/access/apps/APP/policies":
            return 200, {"result": []}
        return 404, {"errors": [{"message": "unexpected " + path}]}
    monkeypatch.setattr(m.CF, "call", call)
    monkeypatch.setattr(m, "record_setup", lambda *a: (_ for _ in ()).throw(AssertionError("recorded")))
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "cf")
    monkeypatch.setenv("GITHUB_DASHBOARD_TOKEN", "gh")
    assert m.main([]) == 1
    assert "pass --emails" in capsys.readouterr().out
    assert not [c for c in calls if c[0] in ("POST", "PATCH", "PUT")]
