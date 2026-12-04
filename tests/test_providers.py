"""AI answer providers: credential/model probes, selective retries, the circuit breaker, the daily budget,
bounded concurrency, same-day deduplication and cache honesty in the lost-citation alert.
No network: every HTTP call goes through a fake (a real one fails the test)."""
from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import requests

from aeo import engines, llm, store
from aeo.config import Config, Engine, Site
from aeo.engines import Answer, Health, ProviderError
from aeo.modules import Ctx, answers, lost_citation
from aeo.modules.panel import save_registry

DAY = date(2026, 12, 3)
KEYS = ("OPENAI_API_KEY", "PERPLEXITY_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")
A = Site(domain="a-site.com", name="A Site", topics=["patio misting"])
B = Site(domain="b-site.com", name="B Site", topics=["patio misting"])
CHATGPT = Engine("chatgpt", "openai", "gpt-test")
GEMINI = Engine("gemini", "gemini", "gemini-test")


def _no_network(*a, **kw):
    raise AssertionError("network call in a test")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    for name in ("request", "get", "post"):
        monkeypatch.setattr(requests, name, _no_network)
    sleeps = []
    monkeypatch.setattr(engines, "_sleep", sleeps.append)
    return SimpleNamespace(path=tmp_path, sleeps=sleeps)


class Resp:
    def __init__(self, status, body=None, headers=None, text=None):
        self.status_code, self._body, self.headers = status, ({} if body is None else body), headers or {}
        self.text = text if text is not None else json.dumps(self._body)

    def json(self):
        return self._body


def _http(monkeypatch, *outcomes):
    """requests.request answers with `outcomes` in order (a Resp or an exception to raise); returns the calls."""
    calls, queue = [], list(outcomes)

    def fake(method, url, **kw):
        calls.append({"method": method, "url": url, **kw})
        o = queue.pop(0)
        if isinstance(o, BaseException):
            raise o
        return o
    monkeypatch.setattr(requests, "request", fake)
    return calls


# ---------------- classification and selective retries ----------------

@pytest.mark.parametrize("status,body,kind", [
    (401, "", "invalid_key"), (403, "", "invalid_key"), (404, "", "model_unavailable"), (429, "", "rate_limited"),
    (500, "", "provider_error"), (503, "", "provider_error"), (408, "", "provider_error"), (None, "", "provider_error"),
    (400, "The model `gpt-x` does not exist", "model_unavailable"), (400, "API key not valid. API_KEY_INVALID", "invalid_key"),
    (400, '{"code": "model_not_found"}', "model_unavailable"), (400, "max_tokens too large", "bad_request"),
    (400, "max_tokens exceeds the model's output limit", "bad_request"), (422, "", "bad_request"),
])
def test_status_classification(status, body, kind):
    assert engines.classify(status, body) == kind


def test_transient_failures_are_retried_twice_with_backoff_then_succeed(home, monkeypatch):
    calls = _http(monkeypatch, Resp(503, {"error": "busy"}), Resp(429, {}, {"Retry-After": "2"}), Resp(200, {"ok": 1}))
    assert engines._request("POST", "https://api.example/x", {}, {"q": 1}) == {"ok": 1}
    assert len(calls) == 3
    assert 1.0 <= home.sleeps[0] <= 2.0          # BACKOFF_BASE * 2^0 + jitter (< BACKOFF_BASE)
    assert home.sleeps[1] == 2.0                 # the provider's Retry-After


def test_retries_stop_after_two_and_keep_the_kind(home, monkeypatch):
    calls = _http(monkeypatch, Resp(500), Resp(502), Resp(503), Resp(200))
    with pytest.raises(ProviderError) as err:
        engines._request("GET", "https://api.example/x", {})
    assert len(calls) == 3 and err.value.kind == "provider_error" and err.value.status == 503
    assert len(home.sleeps) == 2


def test_timeouts_and_connection_errors_are_retried(home, monkeypatch):
    calls = _http(monkeypatch, requests.Timeout("read timed out"), requests.ConnectionError("reset"), Resp(200, {"ok": 1}))
    assert engines._request("GET", "https://api.example/x", {}) == {"ok": 1} and len(calls) == 3


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_client_errors_are_never_retried(home, monkeypatch, status):
    calls = _http(monkeypatch, Resp(status, {"error": "no"}), Resp(200))
    with pytest.raises(ProviderError):
        engines._request("GET", "https://api.example/x", {})
    assert len(calls) == 1 and home.sleeps == []


def test_a_retry_after_beyond_the_cap_is_not_waited_for(home, monkeypatch):
    calls = _http(monkeypatch, Resp(429, {}, {"Retry-After": str(int(engines.BACKOFF_CAP) + 60)}), Resp(200))
    with pytest.raises(ProviderError) as err:
        engines._request("GET", "https://api.example/x", {})
    assert err.value.kind == "rate_limited" and len(calls) == 1 and home.sleeps == []


def test_backoff_is_bounded_and_honours_retry_after():
    for attempt in range(12):
        assert 0 < engines.backoff(attempt) <= engines.BACKOFF_CAP
    assert engines.backoff(0, retry_after=7) == 7
    assert engines.backoff(0, retry_after=10_000) == engines.BACKOFF_CAP


def test_error_text_never_keeps_an_api_key(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-live-abcdefghijklmnop")
    out = engines.redact("Incorrect API key provided: sk-proj-********abcd. key sk-live-abcdefghijklmnop AIzaSyA1234567890xyz")
    assert "sk-proj" not in out and "abcdefghijklmnop" not in out and "AIza" not in out


def test_ask_records_the_failure_kind_and_never_raises(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-live-abcdefghijklmnop")
    monkeypatch.setattr(engines, "_post", lambda *a: (_ for _ in ()).throw(ProviderError("rate_limited", "HTTP 429: slow down", 429)))
    a = engines.ask(CHATGPT, "q?")
    assert a.error_kind == "rate_limited" and "429" in a.error and not a.cached and a.fetched == a.created
    monkeypatch.setattr(engines, "_post", lambda *a: (_ for _ in ()).throw(RuntimeError("HTTP 401: key sk-live-abcdefghijklmnop")))
    a = engines.ask(CHATGPT, "q?")
    assert a.error_kind == "invalid_key" and "abcdefghijklmnop" not in a.error


def test_perplexity_falls_back_to_sonar_only_for_requests_the_agent_endpoint_rejects(home, monkeypatch):
    monkeypatch.setenv("PERPLEXITY_API_KEY", "pplx-test")
    urls = []

    def fake(status):
        def post(url, headers, body):
            urls.append(url)
            if url.endswith("/v1/agent"):
                raise ProviderError(engines.classify(status), f"HTTP {status}: no", status)
            return {"choices": [{"message": {"content": "Sonar answer"}}], "search_results": [{"url": "https://s.com/"}]}
        return post
    monkeypatch.setattr(engines, "_post", fake(401))
    with pytest.raises(ProviderError):
        engines.ask_perplexity("q?", "fast")
    assert len(urls) == 1                         # a bad key is not sent to Sonar too
    urls.clear()
    monkeypatch.setattr(engines, "_post", fake(429))
    with pytest.raises(ProviderError):
        engines.ask_perplexity("q?", "fast")
    assert len(urls) == 1
    urls.clear()
    monkeypatch.setattr(engines, "_post", fake(400))
    assert engines.ask_perplexity("q?", "fast")["text"] == "Sonar answer" and len(urls) == 2


def test_claude_calls_use_the_same_selective_retries(home, monkeypatch):
    class StatusError(Exception):
        def __init__(self, status):
            super().__init__(f"Error code: {status}")
            self.status_code, self.response = status, SimpleNamespace(headers={})

    def client_with(*outcomes):
        queue, calls = list(outcomes), []

        def create(**kw):
            calls.append(kw)
            o = queue.pop(0)
            if isinstance(o, BaseException):
                raise o
            return o
        monkeypatch.setattr(llm, "client", lambda: SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create))))
        return calls
    waits = []
    monkeypatch.setattr(engines, "_sleep", waits.append)       # the backoff is asserted, not slept
    calls = client_with(StatusError(529), StatusError(429), "done")
    assert llm._create(model="m", max_tokens=1, messages=[]) == "done" and len(calls) == 3
    assert len(waits) == 2 and all(w > 0 for w in waits)
    calls = client_with(StatusError(401), "done")
    with pytest.raises(StatusError):
        llm._create(model="m", max_tokens=1, messages=[])
    assert len(calls) == 1


def test_the_sdk_client_does_not_retry_on_its_own(monkeypatch):
    import anthropic
    seen = {}
    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: seen.update(kw) or object())
    llm.client()
    assert seen["max_retries"] == 0


# ---------------- probes ----------------

def test_probe_checks_key_and_model_with_one_free_request(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    calls = _http(monkeypatch, Resp(200, {"id": "gpt-test"}))
    res = engines.probe(CHATGPT)
    assert res["result"] == "ok" and res["status"] == 200 and res["method"] == "models.get"
    assert calls[0]["method"] == "GET" and calls[0]["url"] == "https://api.openai.com/v1/models/gpt-test"
    assert calls[0]["headers"]["Authorization"] == "Bearer sk-test-openai" and calls[0]["json"] is None


def test_probe_classifies_bad_keys_and_missing_models(home, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test-key")
    calls = _http(monkeypatch, Resp(400, {"error": {"message": "API key not valid.", "status": "INVALID_ARGUMENT",
                                                    "details": [{"reason": "API_KEY_INVALID"}]}}))
    assert engines.probe(GEMINI)["result"] == "invalid_key" and len(calls) == 1
    assert calls[0]["url"].endswith("/v1beta/models/gemini-test") and calls[0]["headers"]["x-goog-api-key"] == "gem-test-key"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-test-key")
    calls = _http(monkeypatch, Resp(404, {"type": "error", "error": {"type": "not_found_error"}}))
    res = engines.probe(Engine("claude", "anthropic", "claude-test"))
    assert res["result"] == "model_unavailable" and calls[0]["headers"]["anthropic-version"] == "2023-06-01"
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    _http(monkeypatch, Resp(401, {"error": {"message": "Incorrect API key provided: sk-proj-****abcd."}}))
    res = engines.probe(CHATGPT)
    assert res["result"] == "invalid_key" and "sk-proj" not in res["message"]


def test_a_key_without_the_model_read_scope_is_unverified_not_broken(home, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    _http(monkeypatch, Resp(403, {"error": {"message": "You have insufficient permissions for this operation. "
                                                       "Missing scopes: api.model.read."}}))
    res = engines.probe(CHATGPT)
    assert res["result"] == "unverified" and res["status"] == 403
    h = Health(threshold=1)
    h.record_probe("chatgpt", res, DAY, now=T0)
    assert h.state("chatgpt") == "closed" and h.to_dict()["engines"]["chatgpt"]["consecutive_failures"] == 0
    _http(monkeypatch, Resp(403, {"error": {"message": "Project does not have access"}}))
    assert engines.probe(CHATGPT)["result"] == "invalid_key"


def test_no_probe_without_a_key(home, monkeypatch):
    assert engines.probe(CHATGPT) is None                  # no key: no request (requests would fail the test)
    assert engines.probe(Engine("perplexity", "perplexity", "fast")) is None
    assert engines._probe_request(Engine("other", "unknown-provider", "m")) is None    # nothing to probe


# ---------------- the circuit breaker ----------------

T0 = datetime(2026, 12, 3, 5, 0, tzinfo=timezone.utc)


def test_breaker_opens_after_three_failures_half_opens_after_cooldown_and_closes_on_success():
    h = Health(threshold=3, cooldown=timedelta(days=1))
    h.track(CHATGPT)
    for i in range(2):
        h.failure("chatgpt", "provider_error", "HTTP 503", 503, now=T0)
        assert h.allow("chatgpt", T0)
    h.failure("chatgpt", "rate_limited", "HTTP 429", 429, now=T0)
    assert h.state("chatgpt") == "open" and not h.allow("chatgpt", T0 + timedelta(hours=23))
    assert h.allow("chatgpt", T0 + timedelta(days=1)) and h.state("chatgpt") == "half_open"
    h.failure("chatgpt", "provider_error", now=T0 + timedelta(days=1))       # the trial failed: open again
    assert h.state("chatgpt") == "open" and not h.allow("chatgpt", T0 + timedelta(days=1, hours=1))
    assert h.allow("chatgpt", T0 + timedelta(days=2))
    h.success("chatgpt", now=T0 + timedelta(days=2))
    e = h.to_dict()["engines"]["chatgpt"]
    assert e["state"] == "closed" and e["consecutive_failures"] == 0 and e["last_ok"].startswith("2026-12-05")


@pytest.mark.parametrize("kind", ["invalid_key", "model_unavailable"])
def test_bad_key_or_missing_model_opens_the_breaker_at_once(kind):
    h = Health(threshold=3)
    h.failure("chatgpt", kind, "HTTP 401", 401, now=T0)
    assert h.state("chatgpt") == "open" and not h.allow("chatgpt", T0)


def test_a_passing_probe_closes_a_bad_key_breaker_but_not_an_outage_breaker():
    h = Health(threshold=1)
    h.record_probe("chatgpt", {"result": "invalid_key", "status": 401, "message": "bad", "at": "x"}, DAY, now=T0)
    assert h.state("chatgpt") == "open" and not h.probe_due("chatgpt", DAY) and h.probe_due("chatgpt", DAY + timedelta(days=1))
    h.record_probe("chatgpt", {"result": "ok", "status": 200, "at": "y"}, DAY + timedelta(days=1), now=T0)
    assert h.state("chatgpt") == "closed"
    h.failure("gemini", "provider_error", now=T0)
    h.record_probe("gemini", {"result": "ok", "status": 200, "at": "y"}, DAY, now=T0)
    assert h.state("gemini") == "open"                       # generation may still be down: the cooldown decides


def test_a_new_model_starts_a_fresh_breaker():
    h = Health()
    h.track(CHATGPT)
    h.failure("chatgpt", "model_unavailable", now=T0)
    h.track(Engine("chatgpt", "openai", "gpt-other"))
    assert h.state("chatgpt") == "closed" and h.to_dict()["engines"]["chatgpt"]["model"] == "gpt-other"


# ---------------- the tracker run ----------------

def _cfg(sites=(A,), engines_=(CHATGPT, GEMINI), budget=120, **answers_opts):
    return Config(sites=list(sites), engines=list(engines_), daily_answer_budget=budget, questions_per_site=4,
                  raw={"answers": answers_opts})


def _ctx(cfg, day=DAY, logs=None):
    return Ctx(cfg=cfg, day=day, drafter=SimpleNamespace(available=False),
               log=(logs.append if logs is not None else (lambda *a: None)), deliver=False)


def _registry(site, texts):
    save_registry(site, {"site": site.domain, "created": "2026-10-01", "proposals": [], "run_notes": [], "changes": [],
                         "questions": [{"id": f"q{i}", "text": t, "monitor": "buyer", "added": "2026-10-01", "source": "test"}
                                       for i, t in enumerate(texts, 1)]})


def _keys(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test-key")


def _fake_ask(monkeypatch, fail=None, delay=0.0, day=DAY):
    """answers.ask without the network: every call is recorded; engines in `fail` answer with that error kind."""
    calls, lock = [], threading.Lock()
    flight = {"now": 0, "max": 0, "engine": {}, "engine_max": {}}

    def fake(engine, question, site="", qid="", monitor=""):
        with lock:
            calls.append((engine.name, question, site))
            flight["now"] += 1
            flight["max"] = max(flight["max"], flight["now"])
            n = flight["engine"][engine.name] = flight["engine"].get(engine.name, 0) + 1
            flight["engine_max"][engine.name] = max(flight["engine_max"].get(engine.name, 0), n)
        if delay:
            time.sleep(delay)
        created = f"{day}T05:00:{len(calls) % 60:02d}+00:00"
        a = Answer(site=site, engine=engine.name, model=engine.model, qid=qid, question=question, monitor=monitor,
                   created=created, fetched=created, text="A Site sells the best misting fans.",
                   citations=[{"url": "https://a-site.com/fans/", "title": ""}])
        if fail and engine.name in fail:
            a.text, a.citations, a.error, a.error_kind = "", [], f"HTTP 5xx: {fail[engine.name]}", fail[engine.name]
        with lock:
            flight["now"] -= 1
            flight["engine"][engine.name] -= 1
        return a
    monkeypatch.setattr(answers, "ask", fake)
    probes = []
    monkeypatch.setattr(answers, "probe", lambda e: probes.append(e.name) or {"result": "ok", "status": 200, "message": "",
                                                                               "method": "models.get", "at": "t", "ms": 1})
    return SimpleNamespace(calls=calls, flight=flight, probes=probes)


def test_without_keys_the_run_is_a_silent_no_op(home):
    logs = []
    _registry(A, ["best misting fan?"])
    out = answers.run(_ctx(_cfg(), logs=logs), [A])
    assert out == {"collected": 0, "engines": []} and len(logs) == 1
    assert not (home.path / "data" / "answers").exists()


def test_lost_citation_without_engines_makes_no_request(home):
    _registry(A, ["best misting fan?"])
    out = lost_citation.run(_ctx(_cfg()), A)
    assert out["flags"] == 0 and out["skipped"] == "no engines" and "post" not in out
    assert out["ai_referrals"] == "AI referrals n/a" and out["ai_raised"] == 0


def test_budget_is_shared_and_persisted_so_a_rerun_never_exceeds_it(home, monkeypatch):
    _keys(monkeypatch)
    fake = _fake_ask(monkeypatch)
    _registry(A, ["q one?", "q two?", "q three?", "q four?"])
    out = answers.run(_ctx(_cfg(budget=5)), [A])
    assert len(fake.calls) == 5 and out["budget"]["spent"] == 5 and out["budget"]["remaining"] == 0
    usage = store.read_json(store.data("answers", "usage.json"))
    assert usage["days"][str(DAY)]["calls"] == 5 and sum(usage["days"][str(DAY)]["by_engine"].values()) == 5
    logs = []
    out = answers.run(_ctx(_cfg(budget=5), logs=logs), [A])
    assert len(fake.calls) == 5 and out["budget"]["this_run"] == 0 and any("budget spent" in m for m in logs)
    # the ledger alone holds the count: losing the day's rows does not reopen the budget
    store.data("answers", A.domain, f"{DAY}.jsonl").unlink()
    answers.run(_ctx(_cfg(budget=5)), [A])
    assert len(fake.calls) == 5
    assert set(fake.probes) == {"chatgpt", "gemini"} and len(fake.probes) == 2     # probed once per engine and day


def test_per_run_cap_and_budget_class_stop_cleanly():
    b = answers.Budget(daily=5, spent=3, per_run=None)
    assert [b.take() for _ in range(3)] == [True, True, False]
    assert b.report() == {"daily": 5, "spent": 5, "remaining": 0, "this_run": 2, "per_run_cap": None, "stopped": True,
                          "waiting": 0}
    b = answers.Budget(daily=100, spent=0, per_run=2)
    assert [b.take() for _ in range(3)] == [True, True, False] and b.report()["remaining"] == 98


def test_per_run_cap_limits_one_run(home, monkeypatch):
    _keys(monkeypatch)
    fake = _fake_ask(monkeypatch)
    _registry(A, ["q one?", "q two?", "q three?", "q four?"])
    out = answers.run(_ctx(_cfg(budget=100, max_per_run=3)), [A])
    assert len(fake.calls) == 3 and out["budget"]["this_run"] == 3 and out["budget"]["remaining"] == 97


def test_concurrency_is_bounded_globally_and_per_engine(home, monkeypatch):
    _keys(monkeypatch)
    fake = _fake_ask(monkeypatch, delay=0.03)
    third = Engine("claude", "anthropic", "claude-test")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-test-key")
    _registry(A, [f"question {i}?" for i in range(8)])
    answers.run(_ctx(_cfg(engines_=(CHATGPT, GEMINI, third), max_concurrency=3, per_engine_concurrency=2)), [A])
    assert len(fake.calls) == 24
    assert 2 <= fake.flight["max"] <= 3
    assert max(fake.flight["engine_max"].values()) <= 2


def test_same_question_same_day_is_asked_once_and_copies_are_marked_cached(home, monkeypatch):
    _keys(monkeypatch)
    fake = _fake_ask(monkeypatch)
    _registry(A, ["Best misting fan for patios?"])
    _registry(B, ["best  misting fan for patios"])
    cfg = _cfg(sites=(A, B), engines_=(CHATGPT,))
    out = answers.run(_ctx(cfg), [A, B])
    assert len(fake.calls) == 1 and out["reused"] == 1 and out["fresh"] == 1
    a_row = store.read_jsonl(store.data("answers", A.domain, f"{DAY}.jsonl"))[0]
    b_row = store.read_jsonl(store.data("answers", B.domain, f"{DAY}.jsonl"))[0]
    assert not a_row["cached"] and a_row["fetched"] == a_row["created"]
    assert b_row["cached"] and b_row["fetched"] == a_row["created"] and b_row["cache_of"] == {"site": A.domain, "qid": "q1"}
    assert b_row["question"] == "best  misting fan for patios" and b_row["named"] is False   # judged for B
    usage = store.read_json(store.data("answers", "usage.json"))["days"][str(DAY)]
    assert usage["calls"] == 1 and usage["reused"] == 1                                       # a copy costs nothing


def test_a_later_run_the_same_day_reuses_the_stored_answer_but_not_the_next_day(home, monkeypatch):
    _keys(monkeypatch)
    fake = _fake_ask(monkeypatch)
    _registry(A, ["Best misting fan for patios?"])
    _registry(B, ["Best misting fan for patios?"])
    cfg = _cfg(sites=(A, B), engines_=(CHATGPT,))
    answers.run(_ctx(cfg), [A])
    answers.run(_ctx(cfg), [B])
    assert len(fake.calls) == 1
    assert store.read_jsonl(store.data("answers", B.domain, f"{DAY}.jsonl"))[0]["cached"] is True
    nxt = DAY + timedelta(days=1)
    fake2 = _fake_ask(monkeypatch, day=nxt)
    answers.run(_ctx(cfg, day=nxt), [B])
    assert len(fake2.calls) == 1                     # a new day is a new observation


def test_a_failed_probe_opens_the_breaker_and_skips_the_engine(home, monkeypatch):
    _keys(monkeypatch)
    fake = _fake_ask(monkeypatch)
    monkeypatch.setattr(answers, "probe", lambda e: {"result": "invalid_key" if e.name == "chatgpt" else "ok", "status": 401,
                                                     "message": "bad key", "method": "models.get", "at": "t", "ms": 1})
    _registry(A, ["q one?", "q two?"])
    logs = []
    out = answers.run(_ctx(_cfg(), logs=logs), [A])
    assert {c[0] for c in fake.calls} == {"gemini"}
    h = store.read_json(store.data("answers", "health.json"))["engines"]["chatgpt"]
    assert h["state"] == "open" and h["last_error"]["kind"] == "invalid_key" and h["probe"]["day"] == str(DAY)
    assert out["health"]["chatgpt"]["state"] == "open"
    assert any("chatgpt probe failed: invalid_key" in m for m in logs) and any("chatgpt skipped: breaker open" in m for m in logs)
    assert answers.engine_note("chatgpt") == "breaker open: invalid key"


def test_failures_during_a_run_open_the_breaker_and_stop_spending_on_that_engine(home, monkeypatch):
    _keys(monkeypatch)
    fake = _fake_ask(monkeypatch, fail={"chatgpt": "provider_error"})
    _registry(A, [f"question {i}?" for i in range(6)])
    out = answers.run(_ctx(_cfg(per_engine_concurrency=1, breaker_failures=3)), [A])
    assert sum(1 for c in fake.calls if c[0] == "chatgpt") == 3
    assert out["skipped"] == {"chatgpt:breaker": 3} and out["budget"]["this_run"] == 3 + 6
    rows = store.read_jsonl(store.data("answers", A.domain, f"{DAY}.jsonl"))
    assert sum(1 for r in rows if r["engine"] == "chatgpt") == 3      # skipped pairs stay unasked for another day


def test_budget_freed_by_a_breaker_goes_to_healthy_engines_in_the_same_run(home, monkeypatch):
    _keys(monkeypatch)
    fake = _fake_ask(monkeypatch, fail={"chatgpt": "provider_error"})
    _registry(A, [f"question {i}?" for i in range(8)])
    out = answers.run(_ctx(_cfg(budget=8, per_engine_concurrency=1, breaker_failures=1)), [A])
    assert [c[0] for c in fake.calls].count("chatgpt") == 1          # opened on its first failure
    assert [c[0] for c in fake.calls].count("gemini") == 7           # 4 planned + 3 re-planned from chatgpt's share
    assert out["budget"]["spent"] == 8 and out["budget"]["remaining"] == 0


def test_the_alert_says_why_an_engine_has_no_data(home, monkeypatch):
    _keys(monkeypatch)
    _registry(A, ["best misting fan?"])
    store.write_json(store.data("answers", "health.json"), {"engines": {"chatgpt": {
        "state": "open", "opened_at": "2026-12-03T05:00:00+00:00", "last_error": {"kind": "invalid_key"}}}})
    store.append_jsonl(store.data("answers", A.domain, f"{DAY}.jsonl"), [{**_obs(DAY, True), "engine": "gemini"}])
    out = lost_citation.run(_ctx(_cfg()), A)
    assert "(no chatgpt data: breaker open: invalid key)" in out["post"]["lines"][0]


def test_a_half_open_engine_gets_one_trial_call(home, monkeypatch):
    _keys(monkeypatch)
    opened = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(timespec="seconds")
    state = {"engines": {"chatgpt": {"provider": "openai", "model": "gpt-test", "state": "open", "consecutive_failures": 3,
                                     "opened_at": opened, "last_error": {"kind": "provider_error"},
                                     "probe": {"day": str(DAY), "result": "ok"}}}}
    store.write_json(store.data("answers", "health.json"), state)
    fake = _fake_ask(monkeypatch, fail={"chatgpt": "provider_error"})
    _registry(A, [f"question {i}?" for i in range(4)])
    answers.run(_ctx(_cfg(engines_=(CHATGPT,))), [A])
    assert len(fake.calls) == 1                                      # the trial failed: open again, the rest wait
    assert store.read_json(store.data("answers", "health.json"))["engines"]["chatgpt"]["state"] == "open"
    store.write_json(store.data("answers", "health.json"), state)
    fake = _fake_ask(monkeypatch)
    answers.run(_ctx(_cfg(engines_=(CHATGPT,)), day=DAY + timedelta(days=1)), [A])
    assert len(fake.calls) == 4                                      # the trial passed: closed, the rest go ahead
    assert store.read_json(store.data("answers", "health.json"))["engines"]["chatgpt"]["state"] == "closed"


def test_answer_settings_are_validated():
    assert answers.settings(SimpleNamespace(raw={}))["max_concurrency"] == 6
    assert answers.settings(SimpleNamespace(raw={"answers": {"breaker_cooldown_hours": 0.5}}))["breaker_cooldown_hours"] == 0.5
    for bad in ({"max_concurrency": 0}, {"per_engine_concurrency": 1.5}, {"max_per_run": True}, {"breaker_failures": "3"},
                {"breaker_cooldown_hours": float("inf")}, {"max_per_run": -1}):
        with pytest.raises(ValueError):
            answers.settings(SimpleNamespace(raw={"answers": bad}))


# ---------------- cache honesty in the lost-citation alert ----------------

def _obs(day, named, cached=False, qid="q1"):
    return {"qid": qid, "engine": "chatgpt", "question": "best misting fan?", "created": f"{day}T07:00:00+00:00",
            "text": "A Site wins." if named else "Others win.", "citations": [], "named": named, "cited": False,
            **({"cached": True, "fetched": "2026-11-01T07:00:00+00:00"} if cached else {})}


def _days(n, end=date(2026, 11, 30)):
    return [end - timedelta(days=n - 1 - i) for i in range(n)]


REG = {"questions": [{"id": "q1", "text": "best misting fan?", "monitor": "buyer", "added": "2026-10-01"}]}


def test_cached_answers_cannot_hide_a_loss():
    d = _days(10)
    history = [_obs(x, True) for x in d[:7]] + [_obs(x, False) for x in d[7:]] + [_obs(x, True, cached=True) for x in d[7:]]
    y = [r for r in history if r["created"].startswith(str(d[-1]))]
    flags = lost_citation.detect(A, y, [], REG, [], d[-1], history=history)
    assert [f["type"] for f in flags] == ["LOST NAME"] and flags[0]["since"] == str(d[7])


def test_cached_answers_cannot_fake_a_loss():
    d = _days(10)
    history = [_obs(x, True) for x in d[:7]] + [_obs(x, False, cached=True) for x in d[7:]]
    y = [r for r in history if r["created"].startswith(str(d[-1]))]
    assert lost_citation.detect(A, y, [], REG, [], d[-1], history=history) == []


def test_a_day_with_only_reused_answers_is_reported_as_no_fresh_data(home, monkeypatch):
    _keys(monkeypatch)
    _registry(A, ["best misting fan?"])
    store.append_jsonl(store.data("answers", A.domain, f"{DAY}.jsonl"), [_obs(DAY, True, cached=True)])
    out = lost_citation.run(_ctx(_cfg(engines_=(CHATGPT,))), A)
    assert out["flags"] == 0 and out["cached_excluded"] == 1
    assert "no fresh tracker answers" in out["post"]["lines"][0] and "1 reused" in out["post"]["lines"][0]
