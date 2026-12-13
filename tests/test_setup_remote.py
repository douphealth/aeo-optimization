"""infra/setup_remote.py against a fake Cloudflare and GitHub. No network."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load():
    sys.path.insert(0, str(ROOT / "infra"))
    spec = importlib.util.spec_from_file_location("setup_remote", ROOT / "infra" / "setup_remote.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["setup_remote"] = mod
    spec.loader.exec_module(mod)
    return mod


class Resp:
    def __init__(self, code, body=None, headers=None):
        self.status_code, self._b, self.headers = code, body or {}, headers or {}

    def json(self):
        return self._b


def test_remote_setup_creates_login_and_saves_pages_settings(monkeypatch, capsys):
    m = _load()
    calls = []
    state = {"apps": [], "policies": []}

    def call(self, method, path, body=None):
        calls.append((method, path, body))
        if path.startswith("/accounts?"):
            return 200, {"result": [{"id": "A1", "name": "Mine"}]}
        if path == "/accounts/A1/pages/projects/aeo-optimization" and method == "GET":
            return 200, {"result": {"subdomain": "aeo-optimization.pages.dev", "deployment_configs": {"production": {"env_vars": {}}}}}
        if path == "/accounts/A1/access/organizations":
            return 200, {"result": {"auth_domain": "acme.cloudflareaccess.com"}}
        if path.startswith("/accounts/A1/access/apps?"):
            return 200, {"result": state["apps"]}
        if path == "/accounts/A1/access/apps" and method == "POST":
            app = {"id": "APP", "aud": "AUD9", "domain": body["domain"], "self_hosted_domains": body["self_hosted_domains"]}
            state["apps"].append(app)
            return 201, {"result": app}
        if path == "/accounts/A1/access/apps/APP/policies":
            if method == "POST":
                state["policies"].append(body)
                return 201, {"result": body}
            return 200, {"result": state["policies"]}
        if path == "/accounts/A1/pages/projects/aeo-optimization" and method == "PATCH":
            return 200, {"result": {}}
        if path.startswith("/accounts/A1/pages/projects/aeo-optimization/deployments?"):
            return 200, {"result": [{"id": "D1"}]}
        if path.endswith("/deployments/D1/retry"):
            return 200, {"result": {}}
        if path == "/accounts/A1/workers/scripts/aeo-autopilot-wake/schedules" and method == "PUT":
            return 200, {"result": {"schedules": body}}
        return 404, {"errors": [{"message": "unexpected " + path}]}

    uploads = []

    def upload(self, method, url, **kw):
        uploads.append((method, url, kw))
        return Resp(200, {"result": {}}, headers={})

    Resp.content = b"{}"
    monkeypatch.setattr(m.requests.Session, "request", upload)
    monkeypatch.setattr(m.CF, "call", call)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "cf-secret-token")
    monkeypatch.setenv("GITHUB_DASHBOARD_TOKEN", "gh-secret-token")

    def get(url, headers=None, timeout=None, allow_redirects=True):
        if url.endswith("/api/session"):
            return Resp(302, headers={"location": "https://acme.cloudflareaccess.com/cdn-cgi/access/login"})
        if url.endswith("/actions/workflows"):
            return Resp(200, {"workflows": []})
        return Resp(200, {"permissions": {"push": True}})

    monkeypatch.setattr(m.requests, "get", get)
    recorded = []      # v22 review: control/remote-setup.json, never written into the repository by a test
    monkeypatch.setattr(m, "record_setup", lambda host, names, allowed: recorded.append((host, names, allowed)))
    assert m.main(["--emails", "Owner@Example.com"]) == 0
    assert recorded == [("aeo-optimization.pages.dev", sorted(recorded[0][1]), 1)] and "ALLOWED_EMAILS" in recorded[0][1]
    out = capsys.readouterr().out
    assert "cf-secret-token" not in out and "gh-secret-token" not in out
    assert "Access login created" in out and "now asks for a login" in out
    assert state["policies"][0]["include"] == [{"email": {"email": "owner@example.com"}}]
    patch = next(b for meth, p, b in calls if meth == "PATCH")["deployment_configs"]["production"]["env_vars"]
    assert patch["GITHUB_TOKEN"] == {"type": "secret_text", "value": "gh-secret-token"}
    assert patch["CF_ACCESS_AUD"]["value"] == "AUD9" and patch["CF_ACCESS_TEAM_DOMAIN"]["value"] == "acme.cloudflareaccess.com"
    assert patch["ALLOWED_EMAILS"]["value"] == "owner@example.com"
    assert patch["DASHBOARD_HOST"]["value"] == "aeo-optimization.pages.dev"
    created = next(b for meth, p, b in calls if meth == "POST" and p == "/accounts/A1/access/apps")
    assert created["self_hosted_domains"] == ["aeo-optimization.pages.dev", "*.aeo-optimization.pages.dev"]
    # the hourly wake-up Worker: uploaded once as a module with the token as a secret binding, then its cron
    import json
    (meth, url, kw), = uploads
    assert meth == "PUT" and url.endswith("/accounts/A1/workers/scripts/aeo-autopilot-wake")
    assert kw["headers"] == {"Content-Type": None}
    meta = json.loads(kw["files"]["metadata"][1])
    assert meta["main_module"] == "worker.js"
    assert {"type": "secret_text", "name": "GITHUB_TOKEN", "text": "gh-secret-token"} in meta["bindings"]
    assert {"type": "plain_text", "name": "GITHUB_REPO", "text": "douphealth/aeo-optimization"} in meta["bindings"]
    assert b"export default" in kw["files"]["worker.js"][1]
    sched = next(b for meth, p, b in calls if p.endswith("/aeo-autopilot-wake/schedules"))
    assert sched == [{"cron": "47 * * * *"}] and "hourly wake-up on" in out
    # a second run finds the login and the policy and changes neither
    calls.clear()
    assert m.main(["--emails", "owner@example.com", "--check"]) == 0
    assert not [c for c in calls if c[0] in ("POST", "PATCH")]


def test_remote_setup_refuses_a_read_only_github_token(monkeypatch, capsys):
    m = _load()
    monkeypatch.setattr(m.requests, "get", lambda url, **kw: Resp(200, {"permissions": {"push": False}}))
    assert "Contents: Read and write" in m.check_github("t", "o/r")


def test_wake_worker_failure_is_reported_and_never_stops_the_setup(monkeypatch):
    m = _load()
    monkeypatch.setattr(m.requests.Session, "request",
                        lambda self, method, url, **kw: type("R", (), {"status_code": 403, "content": b"{}",
                                                                       "json": lambda s: {"errors": [{"message": "Authentication error"}]}})())
    line = m.deploy_wake(m.CF("t"), "A1", "gh", "douphealth/aeo-optimization")
    assert "not set up" in line and "Workers Scripts > Edit" in line and "gh" not in line.split(":")[0]


def test_a_network_error_on_the_cron_call_is_reported_not_raised(monkeypatch):
    m = _load()
    monkeypatch.setattr(m.requests.Session, "request",
                        lambda self, method, url, **kw: type("R", (), {"status_code": 200, "content": b"{}", "json": lambda s: {}})())

    def boom(self, method, path, body=None):
        raise m.requests.ConnectionError("down")

    monkeypatch.setattr(m.CF, "call", boom)
    assert "cron was not set" in m.deploy_wake(m.CF("t"), "A1", "gh", "douphealth/aeo-optimization")
