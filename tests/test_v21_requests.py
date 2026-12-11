"""v21 (C30.G): every request sent through `requests` is counted per host, and each run step records its count."""
import requests
from requests.adapters import HTTPAdapter

from aeo import cli, http

from test_v13_retry_control import _fake_steps, _record, home  # noqa: F401  (fixture)


def test_requests_are_counted_per_host_without_changing_them(monkeypatch):
    def fake_send(self, request, *a, **k):
        r = requests.Response()
        r.status_code, r._content, r.url = 200, b"ok", request.url
        return r
    monkeypatch.setattr(HTTPAdapter, "send", fake_send)
    monkeypatch.setattr(http, "_counting", [False])
    monkeypatch.setattr(http, "REQUESTS", {})
    http.count_requests()
    http.count_requests()                                     # installed once
    before = dict(http.REQUESTS)
    s = requests.Session()
    assert s.get("https://www.gearuptofit.com/a/").text == "ok"
    s.get("https://gearuptofit.com/wp-json/wp/v2/posts")
    s.post("https://searchconsole.googleapis.com/v1/x", json={})
    got = http.requests_since(before)
    assert got == {"total": 3, "by_host": {"gearuptofit.com": 2, "searchconsole.googleapis.com": 1}}
    assert http.requests_since(dict(http.REQUESTS)) == {"total": 0, "by_host": {}}


def test_each_step_records_its_requests_beside_its_seconds(home, monkeypatch):  # noqa: F811
    _fake_steps(monkeypatch)
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0
    rec = _record()
    assert set(rec["step_requests"]) == set(rec["step_seconds"])
    assert all(v == {"total": 0, "by_host": {}} for v in rec["step_requests"].values()), "fake steps send nothing"


def test_a_resumed_run_keeps_the_first_attempts_request_counts(home, monkeypatch):  # noqa: F811
    """v21 review: like step_seconds, the earlier attempt's step_requests stay; the retry's go to retry_step_requests."""
    from test_v13_retry_control import DAY
    _fake_steps(monkeypatch, fail={"fix": "all"})
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 1
    first = _record()["step_requests"]
    monkeypatch.setenv("AEO_NOW", f"{DAY}T08:17")
    _fake_steps(monkeypatch)
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 0
    rec = _record()
    assert rec["step_requests"] == first and set(rec["retry_step_requests"]) == set(rec["retry_step_seconds"])
