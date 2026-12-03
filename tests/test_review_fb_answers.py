"""Review group FB (AI answers): a probe failure on an open breaker restarts its cooldown and no trial call goes to an
engine whose probe today found a bad key or a missing model (1); the budget report says when the run stopped with pairs
unasked (2); copies reused from an earlier call (cached=true) are never counted as fresh answers, citations or spent
calls by any reader (3); Perplexity's key is checked by a free probe before a budgeted question (4).
No network: every provider call is faked."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from aeo import engines, masterdoc, store
from aeo.config import Engine
from aeo.engines import Health
from aeo.modules import Ctx, answerability, answers, citation_hunt, comparison, crawler, panel, weekly
from aeo.site import _answers as site_answers
from tests.test_providers import (A, B, CHATGPT, DAY, T0, Resp, _cfg, _ctx, _fake_ask, _http, _keys, _registry,
                                  home)  # noqa: F401  (pytest fixture)

PPLX = Engine("perplexity", "perplexity", "fast")


# ---------------- 1: probe failures restart the cooldown; no trial on a probe-proven bad key ----------------

def _open_since(h: Health, name: str, at: datetime, kind: str = "provider_error") -> None:
    for _ in range(h.threshold):
        h.failure(name, kind, "HTTP 503", 503, now=at)
    assert h.state(name) == "open"


def test_a_failed_probe_on_an_open_breaker_restarts_the_cooldown():
    h = Health(threshold=3, cooldown=timedelta(days=1))
    _open_since(h, "chatgpt", T0 - timedelta(hours=25))
    h.record_probe("chatgpt", {"result": "invalid_key", "status": 401, "message": "bad", "at": "x"}, DAY, now=T0)
    assert h.engines["chatgpt"]["opened_at"] == engines._iso(T0)
    assert not h.allow("chatgpt", T0) and h.state("chatgpt") == "open"     # no half-open trial on the old clock
    # a transient probe failure is the day's trial too: the cooldown restarts
    h2 = Health(threshold=3, cooldown=timedelta(days=1))
    _open_since(h2, "gemini", T0 - timedelta(hours=25))
    h2.record_probe("gemini", {"result": "provider_error", "status": 503, "message": "busy", "at": "x"}, DAY, now=T0)
    assert not h2.allow("gemini", T0)


def test_a_bad_key_failure_on_an_open_breaker_restarts_the_cooldown_but_an_outage_does_not():
    h = Health(threshold=3, cooldown=timedelta(days=1))
    _open_since(h, "chatgpt", T0 - timedelta(hours=25))
    h.failure("chatgpt", "invalid_key", "HTTP 401", 401, now=T0)
    assert not h.allow("chatgpt", T0)
    h2 = Health(threshold=3, cooldown=timedelta(days=1))
    _open_since(h2, "gemini", T0 - timedelta(hours=25))
    h2.failure("gemini", "provider_error", "HTTP 503", 503, now=T0)       # a straggler call: the first opening counts
    assert h2.engines["gemini"]["opened_at"] == engines._iso(T0 - timedelta(hours=25))


def _probe_fails_for_chatgpt(monkeypatch, kind="invalid_key"):
    seen = []
    monkeypatch.setattr(answers, "probe", lambda e: seen.append(e.name) or {
        "result": kind if e.name == "chatgpt" else "ok", "status": 401 if e.name == "chatgpt" else 200,
        "message": "bad key" if e.name == "chatgpt" else "", "method": "models.get", "at": "t", "ms": 1})
    return seen


def test_an_engine_whose_breaker_cooled_down_gets_no_trial_when_todays_probe_fails(home, monkeypatch):
    _keys(monkeypatch)
    opened = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(timespec="seconds")
    store.write_json(store.data("answers", "health.json"), {"engines": {"chatgpt": {
        "provider": "openai", "model": "gpt-test", "state": "open", "consecutive_failures": 1, "opened_at": opened,
        "last_error": {"kind": "invalid_key"}, "probe": {"day": str(DAY - timedelta(days=1)), "result": "invalid_key"}}}})
    fake = _fake_ask(monkeypatch)
    _probe_fails_for_chatgpt(monkeypatch)
    _registry(A, ["q one?", "q two?"])
    logs = []
    answers.run(_ctx(_cfg(), logs=logs), [A])
    assert {c[0] for c in fake.calls} == {"gemini"}                 # no budgeted trial on a key the probe rejected
    h = store.read_json(store.data("answers", "health.json"))["engines"]["chatgpt"]
    assert h["state"] == "open" and h["opened_at"] != opened
    assert any("chatgpt skipped: breaker open: invalid key" in m for m in logs)


@pytest.mark.parametrize("kind", ["invalid_key", "model_unavailable"])
def test_a_zero_cooldown_never_half_opens_an_engine_the_probe_failed_today(home, monkeypatch, kind):
    _keys(monkeypatch)
    fake = _fake_ask(monkeypatch)
    seen = _probe_fails_for_chatgpt(monkeypatch, kind)
    _registry(A, ["q one?", "q two?"])
    cfg = _cfg(breaker_cooldown_hours=0)
    answers.run(_ctx(cfg), [A])
    answers.run(_ctx(cfg), [A])                                     # a later run the same day: no new probe either
    assert {c[0] for c in fake.calls} == {"gemini"}
    assert seen.count("chatgpt") == 1
    assert store.read_json(store.data("answers", "health.json"))["engines"]["chatgpt"]["state"] == "open"


# ---------------- 2: the budget report says when pairs wait ----------------

def test_a_run_capped_by_the_daily_budget_reports_stopped_and_the_pairs_left(home, monkeypatch):
    _keys(monkeypatch)
    fake = _fake_ask(monkeypatch)
    _registry(A, ["q one?", "q two?", "q three?", "q four?"])
    logs = []
    out = answers.run(_ctx(_cfg(budget=5), logs=logs), [A])
    assert len(fake.calls) == 5
    assert out["budget"]["stopped"] is True and out["budget"]["waiting"] == 3 and out["budget"]["remaining"] == 0
    assert any("daily budget spent (5/5); 3 pairs wait for tomorrow" in m for m in logs)
    logs = []
    out = answers.run(_ctx(_cfg(budget=5), logs=logs), [A])          # nothing left: the same 3 still wait
    assert len(fake.calls) == 5 and out["budget"]["stopped"] is True and out["budget"]["waiting"] == 3


def test_a_run_capped_by_the_per_run_cap_says_so(home, monkeypatch):
    _keys(monkeypatch)
    _fake_ask(monkeypatch)
    _registry(A, ["q one?", "q two?", "q three?", "q four?"])
    logs = []
    out = answers.run(_ctx(_cfg(budget=100, max_per_run=3), logs=logs), [A])
    assert out["budget"]["stopped"] is True and out["budget"]["waiting"] == 5 and out["budget"]["remaining"] == 97
    assert any("per-run cap reached (3); 5 pairs wait for the next run" in m for m in logs)
    assert not any("daily budget spent" in m for m in logs)


def test_a_run_that_asks_every_pair_is_not_stopped(home, monkeypatch):
    _keys(monkeypatch)
    fake = _fake_ask(monkeypatch)
    _registry(A, ["q one?", "q two?"])
    logs = []
    out = answers.run(_ctx(_cfg(budget=120), logs=logs), [A])
    assert len(fake.calls) == 4 and out["budget"]["stopped"] is False and out["budget"]["waiting"] == 0
    assert not any("wait for" in m for m in logs)


def test_budget_a_small_panel_cannot_use_goes_to_the_other_sites(home, monkeypatch):
    _keys(monkeypatch)
    fake = _fake_ask(monkeypatch)
    _registry(A, ["only question?"])
    _registry(B, ["b one?", "b two?", "b three?", "b four?"])
    out = answers.run(_ctx(_cfg(sites=(A, B), engines_=(CHATGPT,), budget=4)), [A, B])
    assert len(fake.calls) == 4 and Counter(c[2] for c in fake.calls) == {A.domain: 1, B.domain: 3}
    assert out["budget"]["remaining"] == 0 and out["budget"]["waiting"] == 1


def test_a_free_copy_does_not_take_a_budgeted_slot(home, monkeypatch):
    _keys(monkeypatch)
    fake = _fake_ask(monkeypatch)
    _registry(A, ["Best misting fan?"])
    _registry(B, ["best misting fan", "b other?"])
    out = answers.run(_ctx(_cfg(sites=(A, B), engines_=(CHATGPT,), budget=1)), [A, B])
    assert len(fake.calls) == 1
    b_rows = store.read_jsonl(store.data("answers", B.domain, f"{DAY}.jsonl"))
    assert [r["cached"] for r in b_rows] == [True]                   # the copy is filed although the budget is spent
    assert out["budget"]["waiting"] == 1 and out["budget"]["stopped"] is True


# ---------------- 3: reused copies are never fresh answers, citations or spent calls ----------------

CITE = [{"url": "https://a-site.com/fans/", "title": ""}, {"url": "https://rival.com/x/", "title": ""}]


def _row(day, qid="q1", engine="chatgpt", cached=False, **kw) -> dict:
    r = {"site": A.domain, "qid": qid, "engine": engine, "model": "m", "question": "best misting fan?", "monitor": "buyer",
         "created": f"{day}T07:00:00+00:00", "text": "A Site sells the best misting fans.", "citations": CITE,
         "sources": [], "error": "", "named": True, "cited": True}
    if cached:
        r.update(cached=True, fetched=f"{day}T05:00:00+00:00", cache_of={"site": B.domain, "qid": "q9"})
    r.update(kw)
    return r


def _write(day, rows, domain=A.domain):
    store.append_jsonl(store.data("answers", domain, f"{day}.jsonl"), rows)


def test_load_answers_can_leave_out_reused_copies(home):
    _write(DAY, [_row(DAY), _row(DAY, qid="q2", cached=True)])
    assert len(answers.load_answers(A.domain, DAY, DAY)) == 2
    assert [a["qid"] for a in answers.load_answers(A.domain, DAY, DAY, fresh_only=True)] == ["q1"]


def test_dashboard_counts_only_fresh_answers_and_shows_copies_apart(home):
    _write(DAY, [_row(DAY), _row(DAY, qid="q2", cached=True)])
    out = site_answers(A.domain, DAY)
    d7 = out["engines"]["chatgpt"]["d7"]
    assert (d7["answers"], d7["named"], d7["cited"], d7["reused"]) == (1, 1, 1, 1)
    assert d7["named_rate"] == 1.0 and d7["cited_rate"] == 1.0
    assert {t["domain"]: t["count"] for t in out["top_domains"]} == {"a-site.com": 1, "rival.com": 1}
    cells = {q["qid"]: q["cells"]["chatgpt"] for q in out["matrix"]}
    assert cells["q2"]["cached"] is True and cells["q2"]["fetched"].startswith(str(DAY))
    assert not cells["q1"].get("cached")


def test_dashboard_with_only_reused_copies_counts_no_answers(home):
    _write(DAY, [_row(DAY, cached=True)])
    d7 = site_answers(A.domain, DAY)["engines"]["chatgpt"]["d7"]
    assert (d7["answers"], d7["named"], d7["cited"], d7["reused"]) == (0, 0, 0, 1)


def test_master_doc_status_counts_only_fresh_answers(home):
    _write(DAY, [_row(DAY), _row(DAY, qid="q2", cached=True), _row(DAY, qid="q3", cached=True)])
    line = next(l for l in masterdoc._status(A, DAY) if "AI answers (7 days)" in l)
    assert line == "- AI answers (7 days): 1 · named 1 · cited 1 · 2 reused copies not counted"


def test_weekly_engine_table_and_baseline_count_only_fresh_answers(home):
    start, end = store.last_full_week(DAY)
    pstart = start - timedelta(days=7)
    _registry(A, ["best misting fan?", "second question?"])
    _write(pstart, [_row(pstart), _row(pstart, qid="q2")])
    _write(start, [_row(start), _row(start, qid="q2", cached=True)])
    ctx = _ctx(_cfg())
    lines, data = weekly.build(ctx, A)
    assert data["engines"] == [{"engine": "chatgpt", "answers": 1, "named": 1, "cited": 1, "wow": "+0% name"}]
    assert data["reused"] == 1
    assert any("1 reused copy not counted" in l for l in lines)
    assert panel.load_registry(A)["historical_baseline"] == {"date": str(end), "named": 1, "answers": 1}


def test_weekly_with_only_reused_copies_does_not_ask_for_a_key(home):
    start, _ = store.last_full_week(DAY)
    _registry(A, ["best misting fan?"])
    _write(start, [_row(start, cached=True)])
    lines, data = weekly.build(_ctx(_cfg()), A)
    assert data["engines"] == [] and "historical_baseline" not in panel.load_registry(A)
    assert not any("set an answer-engine key" in l or "add an answer-engine key" in l for l in lines)
    assert any("no fresh answers" in l for l in lines)


def test_panel_quota_counts_engine_calls_not_free_copies(home):
    _registry(A, ["best misting fan?"])
    store.write_text(store.data("panel", f"{A.domain}-buyer-language.txt"), "which patio mister works in dry heat\n")
    first = DAY.replace(day=1)
    _write(first, [_row(first), _row(first, qid="q2", error="HTTP 500", error_kind="provider_error", text="", citations=[])])
    _write(DAY, [_row(DAY, cached=True), _row(DAY, qid="q2", cached=True)])
    cfg = SimpleNamespace(live_engines=[CHATGPT], sites=[A], daily_answer_budget=120, questions_per_site=4, repository="")
    ctx = SimpleNamespace(cfg=cfg, day=DAY, owner="owner", deliver=False, link=lambda rel: rel)
    out = panel.run(ctx, A)
    assert out["proposals"] >= 1
    assert panel.load_registry(A)["proposals"][0]["quota"]["used"] == 2   # the error was a call; the copies were free


def test_panel_weak_question_evidence_ignores_reused_copies(home):
    _registry(A, ["best misting fan?"])
    store.write_text(store.data("panel", f"{A.domain}-buyer-language.txt"), "which patio mister works in dry heat\n")
    _write(DAY, [_row(DAY, citations=[], cached=True), _row(DAY, citations=[], cached=True)])
    cfg = SimpleNamespace(live_engines=[CHATGPT], sites=[A], daily_answer_budget=120, questions_per_site=4, repository="")
    ctx = SimpleNamespace(cfg=cfg, day=DAY, owner="owner", deliver=False, link=lambda rel: rel)
    panel.run(ctx, A)
    kinds = [i["kind"] for i in panel.load_registry(A)["proposals"][0]["items"]]
    assert "SWAP" not in kinds                                           # two copies are not two observations


def test_crawler_cited_counts_ignore_reused_copies(home):
    _write(DAY, [_row(DAY), _row(DAY, qid="q2", cached=True)])
    _write(DAY - timedelta(days=29), [_row(DAY - timedelta(days=29))])
    _write(DAY - timedelta(days=30), [_row(DAY - timedelta(days=30))])          # outside the 30-day window
    c = crawler._cited_counts(A.domain, DAY)
    assert c["a-site.com/fans"] == 2 and c["rival.com/x"] == 2


def _quiet_ctx(cfg=None):
    return Ctx(cfg=cfg or _cfg(), day=DAY, drafter=SimpleNamespace(available=False, json=lambda *a, **k: None),
               log=lambda *a: None, deliver=False)


def test_citation_hunt_with_only_reused_copies_has_no_fresh_answers(home):
    _write(DAY - timedelta(days=1), [_row(DAY - timedelta(days=1), cached=True)])
    out = citation_hunt.run(_quiet_ctx(), A)
    assert out["targets"] == 0 and "no fresh answers" in out["post"]["lines"][1]


def test_comparison_with_only_reused_copies_finds_no_competitors(home):
    _write(DAY, [_row(DAY, cached=True)])
    assert comparison.run(_quiet_ctx(), A) == {"competitors": 0}


def test_answerability_cited_counts_ignore_reused_copies(home, monkeypatch):
    url = "https://a-site.com/fans/"
    store.write_json(store.data("audit", f"{A.domain}.json"), {"a-site.com/fans": {
        "url": url, "kind": "article", "status": 200, "title": "Misting fans", "h1": "Misting fans", "intro": "", "demand": 1}})
    _registry(A, ["best misting fan?"])
    monkeypatch.setattr(answerability, "fetch_as", lambda u, ua, **kw: SimpleNamespace(status=0, is_html=False, text="", headers={}))
    _write(DAY, [_row(DAY), _row(DAY, qid="q2", cached=True), _row(DAY, qid="q3", cached=True)])
    answerability.run(_quiet_ctx(), A)
    state = store.read_json(store.data("answerability", f"{A.domain}.json"))
    assert state["reviewed"] == ["a-site.com/fans"]
    section = store.get_section(A.domain, f"Answerability {DAY:%Y-%m}")
    assert f"| {url} | Misting fans | no | 1 |" in section                   # one fresh citation, not three


# ---------------- 4: Perplexity's key is probed for free ----------------

def test_perplexity_probe_checks_the_key_with_one_free_authenticated_get(home, monkeypatch):
    monkeypatch.setenv("PERPLEXITY_API_KEY", "pplx-test-key")
    calls = _http(monkeypatch, Resp(200, {"requests": []}))
    res = engines.probe(PPLX)
    assert res["result"] == "ok" and res["status"] == 200 and res["model_checked"] is False
    assert len(calls) == 1 and calls[0]["method"] == "GET" and calls[0]["json"] is None
    assert calls[0]["url"] == "https://api.perplexity.ai/async/chat/completions"
    assert calls[0]["headers"]["Authorization"] == "Bearer pplx-test-key"


@pytest.mark.parametrize("resp,kind", [
    (Resp(401, {"error": {"message": "Invalid API key pplx-test-key"}}), "invalid_key"),
    (Resp(403, {"error": {"message": "API key revoked"}}), "invalid_key"),
    (Resp(429, {"error": {"message": "slow down"}}, {"Retry-After": "120"}), "rate_limited"),
    (Resp(500, {}), "provider_error"),
])
def test_perplexity_probe_classifies_failures(home, monkeypatch, resp, kind):
    monkeypatch.setenv("PERPLEXITY_API_KEY", "pplx-test-key")
    _http(monkeypatch, resp, resp, resp)
    res = engines.probe(PPLX)
    assert res["result"] == kind and "pplx-test-key" not in res["message"]


@pytest.mark.parametrize("status,message", [(400, "model not found"), (404, "model not found"), (405, "method not allowed"),
                                            (410, "gone"), (403, "Forbidden: request blocked")])
def test_a_perplexity_probe_answer_that_says_nothing_about_the_key_is_unverified(home, monkeypatch, status, message):
    """The probe sends no model: a 404 (or 400) says nothing about the configured model, and a 403 that does not name
    the key (a firewall, an endpoint the plan lacks) says nothing about the key: neither may open the breaker."""
    monkeypatch.setenv("PERPLEXITY_API_KEY", "pplx-test-key")
    _http(monkeypatch, Resp(status, {"error": {"message": message}}))
    res = engines.probe(PPLX)
    assert res["result"] == "unverified"
    h = Health(threshold=1)
    h.record_probe("perplexity", res, DAY, now=T0)
    assert h.state("perplexity") == "closed"


def test_a_key_only_probe_does_not_close_a_missing_model_breaker():
    h = Health(threshold=3)
    h.failure("perplexity", "model_unavailable", "HTTP 404", 404, now=T0)
    h.record_probe("perplexity", {"result": "ok", "status": 200, "model_checked": False, "at": "y"}, DAY, now=T0)
    assert h.state("perplexity") == "open"
    h.failure("chatgpt", "invalid_key", "HTTP 401", 401, now=T0)
    h.record_probe("chatgpt", {"result": "ok", "status": 200, "model_checked": False, "at": "y"}, DAY, now=T0)
    assert h.state("chatgpt") == "closed"                                      # the key is what the probe checks


def test_a_bad_perplexity_key_costs_no_budgeted_question(home, monkeypatch):
    monkeypatch.setenv("PERPLEXITY_API_KEY", "pplx-bad")
    _http(monkeypatch, Resp(401, {"error": {"message": "invalid api key"}}))
    asked = []
    monkeypatch.setattr(answers, "ask", lambda e, *a, **k: asked.append(e.name))
    _registry(A, ["q one?", "q two?"])
    logs = []
    out = answers.run(_ctx(_cfg(engines_=(PPLX,)), logs=logs), [A])
    assert asked == [] and out["budget"]["this_run"] == 0
    assert any("perplexity probe failed: invalid_key (401)" in m for m in logs)
    h = store.read_json(store.data("answers", "health.json"))["engines"]["perplexity"]
    assert h["state"] == "open" and h["probe"]["method"] == "async.list"
