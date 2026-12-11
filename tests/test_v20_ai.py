"""v20 (C29.F): optional bring-your-own-key AI adapter. Off by default; the owner's no-AI decision stays: with
ai.provider none no model is called whatever keys are set. A custom OpenAI-compatible endpoint is validated against
SSRF (https only, public addresses only, resolved address checked; plain http only to localhost with local_runner),
budget-capped per month, charged before every attempt, and falls back to no AI. Tests never touch the network."""
from __future__ import annotations

import socket
from datetime import date

import pytest
import requests

from aeo import cli, llm, store
from aeo.config import load
from aeo.modules import Ctx

DAY = date(2026, 12, 11)
BASE = "repository: example/aeo\nowner: sam\n{ai}sites:\n  - domain: ex.com\n"
CUSTOM = ("ai:\n  provider: custom\n  custom:\n    endpoint: https://llm.example.net/v1\n    model: my-model\n"
          "    key_env: AEO_AI_KEY\n    monthly_call_budget: 3\n    monthly_token_budget: 1000\n")


def _cfg(tmp_path, ai: str):
    p = tmp_path / "sites.yaml"
    p.write_text(BASE.format(ai=ai), encoding="utf-8")
    return load(p)


def _public(host, port, *a, **kw):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


class _Resp:
    def __init__(self, status=200, data=None):
        self.status_code, self._data = status, data or {}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


@pytest.fixture
def calls(monkeypatch):
    """Every outgoing HTTP request the AI layer could make, recorded and refused (LLM hosts blocked)."""
    seen = []

    def blocked(*a, **kw):
        seen.append(a[0] if a else kw.get("url"))
        raise requests.ConnectionError("LLM hosts blocked in this test")
    for name in ("post", "get", "request"):
        monkeypatch.setattr(requests, name, blocked)
    monkeypatch.setattr(requests.Session, "request", lambda self, *a, **kw: blocked(*a[1:], **kw))
    monkeypatch.setattr(llm, "_create", lambda **kw: seen.append("anthropic") or pytest.fail("anthropic called"))
    return seen


# ---------------- provider none: zero model calls ----------------

def test_provider_none_makes_zero_model_calls_with_every_key_set(home, monkeypatch, calls):
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "AEO_AI_KEY"):
        monkeypatch.setenv(k, "set")
    cfg = _cfg(home, "ai:\n  provider: none\n  decision: owner, 2026-12-09\n")
    ctx = Ctx(cfg=cfg, day=DAY, drafter=llm.Drafter(), log=lambda *a: None, deliver=False)
    assert ctx.drafter.json("s", "p", {"type": "object"}) is None
    assert ctx.drafter.text("s", "p") is None
    assert llm.ai_test()["mode"] == "none"
    with pytest.raises(RuntimeError):
        llm.ask_with_search("q")
    assert calls == [] and ctx.drafter.used == 0


def test_repo_default_stays_no_ai():
    from pathlib import Path
    cfg = load(Path(__file__).resolve().parents[1] / "sites.yaml")
    assert cfg.ai_off and cfg.ai_custom == {}


# ---------------- configuration ----------------

def test_custom_config_holds_no_key_and_needs_endpoint_and_model(tmp_path):
    cfg = _cfg(tmp_path, CUSTOM)
    assert cfg.ai_provider == "custom" and cfg.ai_custom["model"] == "my-model" and cfg.ai_custom["key_env"] == "AEO_AI_KEY"
    with pytest.raises(ValueError, match="must not hold a key"):
        _cfg(tmp_path, CUSTOM + "    api_key: sk-123\n")
    with pytest.raises(ValueError, match="endpoint and model"):
        _cfg(tmp_path, "ai:\n  provider: custom\n  custom: {model: m}\n")
    with pytest.raises(ValueError, match="key_env"):
        _cfg(tmp_path, CUSTOM.replace("key_env: AEO_AI_KEY", "key_env: 'sk-abc def'"))


# ---------------- SSRF guard ----------------

@pytest.mark.parametrize("url,addr,why", [
    ("http://llm.example.net/v1", "93.184.216.34", "plain http"),
    ("ftp://llm.example.net/v1", "93.184.216.34", "https only"),
    ("https://user:pw@llm.example.net/v1", "93.184.216.34", "credentials"),
    ("https://169.254.169.254/latest", "169.254.169.254", "metadata"),
    ("https://metadata.google.internal/x", "169.254.169.254", "metadata"),
    ("https://llm.example.net/v1", "10.0.0.5", "non-public"),
    ("https://llm.example.net/v1", "192.168.1.2", "non-public"),
    ("https://llm.example.net/v1", "127.0.0.1", "non-public"),
    ("https://llm.example.net/v1", "169.254.10.1", "non-public"),
    ("https://llm.example.net/v1", "100.64.0.1", "non-public"),
    ("https://llm.example.net/v1", "::ffff:10.0.0.1", "non-public"),
    ("https://llm.example.net/v1", "fd00::1", "non-public"),
    ("http://localhost:11434/v1", "127.0.0.1", "plain http"),       # local runner flag not set
])
def test_endpoint_refused(url, addr, why):
    fam = socket.AF_INET6 if ":" in addr else socket.AF_INET
    resolve = lambda host, port, *a: [(fam, socket.SOCK_STREAM, 6, "", (addr, port))]   # noqa: E731
    assert why in llm.validate_endpoint(url, resolve=resolve)


def test_endpoint_allowed_public_https_and_local_runner_only_with_the_flag():
    assert llm.validate_endpoint("https://llm.example.net/v1", resolve=_public) == ""
    assert llm.validate_endpoint("http://localhost:11434/v1", local_runner=True) == ""
    assert llm.validate_endpoint("http://127.0.0.1:11434/v1", local_runner=True) == ""
    # one bad address among the resolved ones refuses the host (DNS rebinding to a private address)
    mixed = lambda h, p, *a: _public(h, p) + [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", p))]   # noqa: E731
    assert "non-public" in llm.validate_endpoint("https://llm.example.net/v1", resolve=mixed)


# ---------------- calls, budget, fallback ----------------

def _custom_ctx(home, monkeypatch):
    monkeypatch.setenv("AEO_AI_KEY", "k-test")
    monkeypatch.setattr(socket, "getaddrinfo", _public)
    cfg = _cfg(home, CUSTOM)
    return Ctx(cfg=cfg, day=DAY, drafter=llm.Drafter(log=lambda *a: None), log=lambda *a: None, deliver=False)


def test_custom_endpoint_drafts_and_charges_the_month_before_the_call(home, monkeypatch):
    ctx = _custom_ctx(home, monkeypatch)
    sent = []

    def post(url, json=None, headers=None, timeout=None, allow_redirects=True):
        assert allow_redirects is False and headers["Authorization"] == "Bearer k-test" and timeout[1] == 120
        sent.append((url, json["model"], llm.custom_budget_left()[0]["calls"]))
        return _Resp(200, {"choices": [{"message": {"content": '{"a": 1}'}}], "usage": {"total_tokens": 40}})
    monkeypatch.setattr(requests, "post", post)
    assert llm.providers() == ["custom"] and not llm.has_search()
    assert ctx.drafter.json("s", "p", {"type": "object"}) == {"a": 1}
    assert sent == [("https://llm.example.net/v1/chat/completions", "my-model", 1)]   # charged before it was sent
    left = llm.custom_budget_left()[0]
    assert left["calls"] == 1 and left["tokens"] == 40


def test_custom_endpoint_failures_are_charged_and_the_budget_stops_it(home, monkeypatch):
    ctx = _custom_ctx(home, monkeypatch)
    n = []
    monkeypatch.setattr(requests, "post", lambda *a, **kw: n.append(1) or _Resp(500))
    for _ in range(5):
        ctx.drafter = llm.Drafter(log=lambda *a: None)
        assert ctx.drafter.text("s", "p") is None
    assert len(n) == 3 and llm.custom_budget_left()[0]["calls"] == 3     # monthly_call_budget: 3, failures count
    assert llm.providers() == []                                         # spent: back to no AI
    assert llm.status()["available"] is False


def test_redirect_is_not_followed_and_falls_back_to_no_ai(home, monkeypatch):
    ctx = _custom_ctx(home, monkeypatch)
    monkeypatch.setattr(requests, "post", lambda *a, **kw: _Resp(302))
    assert ctx.drafter.text("s", "p") is None
    assert "custom" in ctx.drafter.limited


def test_endpoint_turning_private_is_refused_right_before_the_request(home, monkeypatch):
    ctx = _custom_ctx(home, monkeypatch)
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p, *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.9", p))])
    monkeypatch.setattr(requests, "post", lambda *a, **kw: pytest.fail("a private address must never be called"))
    assert ctx.drafter.text("s", "p") is None
    assert llm.custom_budget_left()[0]["calls"] == 0


def test_no_key_means_no_ai(home, monkeypatch, calls):
    _custom_ctx(home, monkeypatch)
    monkeypatch.delenv("AEO_AI_KEY")
    assert llm.providers() == [] and not llm.has_credentials()
    assert llm.ai_test()["ok"] is False and calls == []


def test_ai_test_command_runs_against_a_mock_and_never_prints_the_key(home, monkeypatch, capsys):
    (home / "sites.yaml").write_text(BASE.format(ai=CUSTOM), encoding="utf-8")
    monkeypatch.setenv("AEO_AI_KEY", "k-secret-value")
    monkeypatch.setattr(socket, "getaddrinfo", _public)
    monkeypatch.setattr(requests, "post", lambda *a, **kw: _Resp(200, {"choices": [{"message": {"content": "OK"}}]}))
    rc = cli.main(["ai-test", "--config", str(home / "sites.yaml"), "--no-post"])
    out = capsys.readouterr().out
    assert rc == 0 and '"mode": "custom"' in out and "llm.example.net" in out and "k-secret-value" not in out
    monkeypatch.setattr(requests, "post", lambda *a, **kw: _Resp(401))
    assert cli.main(["ai-test", "--config", str(home / "sites.yaml"), "--no-post"]) == 1
