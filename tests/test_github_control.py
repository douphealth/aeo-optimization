"""Owner control through GitHub alone (no Cloudflare Access, no new secret): decisions from a new issue's body, the
owner inbox issue for DMs when no delivery channel is set, and the dashboard's GitHub links when the control API
session is unavailable. Tests never touch the network: GitHub's API is a fake, the dashboard runs in Node."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import yaml

from aeo import cli, comment_control, notify, site, store
from aeo.config import Config
from aeo.modules import doctor

from test_dashboard_v4 import ACTIONS, _render, _write

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 4)
SITES_YAML = "repository: example/aeo\ntimezone: Europe/Athens\nowner: sam\nsites:\n  - domain: a.com\n  - domain: b.com\n"


# ---------------- decisions from a new issue ----------------

def test_issue_body_reads_like_a_comment_crlf_included():
    # the GitHub web form sends CRLF; the dashboard's bodies are these exact shapes
    assert comment_control.parse("/done 12\r\n") == [("action", "12", "done", "")]
    assert comment_control.parse("/approve-panel a.com:1,3") == [("panel", "a.com:1,3", "approve", "")]
    assert comment_control.parse("/disable a.com:internal_links") == [("fix", "a.com:internal_links", "disable", "")]
    body = "/approve r-a-1-20261201\r\nfact-checked\r\ne1: I grew it on a north sill\r\n\r\nfor two winters.\r\nwaive: none"
    [(kind, target, decision, note)] = comment_control.parse(body)
    assert (kind, target, decision) == ("refresh", "r-a-1-20261201", "approve")
    assert json.loads(note) == {"fact_checked": True, "evidence": {"e1": "I grew it on a north sill\n\nfor two winters."}, "waived": "none"}


@pytest.mark.parametrize("sep", ["\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"])
def test_a_command_hidden_behind_a_line_break_only_python_sees_is_never_read(sep):
    """Review nit 1, parser side: these split lines for str.splitlines() but not in a comment box or the dashboard."""
    cmds, stray = comment_control.read(f"/approve r-1\nfact-checked\ne1: I grew it{sep}/reject r-other-1")
    assert [(c["kind"], c["decision"]) for c in cmds] == [("refresh", "approve")]
    assert cmds[0]["unread"] == [f"e1: I grew it{sep}/reject r-other-1"] and cmds[0]["evidence"] == {}   # refused, shown back
    assert comment_control.parse(f"{sep}/pause plantastichaven.com") == []
    assert comment_control.read(f"ok{sep}/pause a.com")[1] == [f"ok{sep}/pause a.com"]   # listed as not understood
    assert comment_control.parse("/done 4\r\n/dismiss 5\r/pause a.com") == [
        ("action", "4", "done", ""), ("action", "5", "dismiss", ""), ("site", "a.com", "pause", "")]


@pytest.mark.parametrize("assoc, ok",[("OWNER", True), ("COLLABORATOR", False), ("MEMBER", False), ("CONTRIBUTOR", False),
                                       ("FIRST_TIME_CONTRIBUTOR", False), ("NONE", False), ("owner", False), ("", False), (None, False)])
def test_only_the_owner_is_authorized(assoc, ok):
    assert comment_control.authorized(assoc) is ok


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "sites.yaml").write_text(SITES_YAML, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("assoc", ["NONE", "CONTRIBUTOR", "COLLABORATOR", ""])
def test_cli_records_nothing_for_anyone_else(home, monkeypatch, assoc):
    def never(*a, **k):
        raise AssertionError("recorded a decision for " + repr(assoc))
    monkeypatch.setattr(comment_control.control, "record", never)
    reply = home / "reply.md"
    monkeypatch.setenv("COMMENT_BODY", "/pause a.com\n/done 1")
    monkeypatch.setenv("COMMENT_AUTHOR", "someone")
    monkeypatch.setenv("REPLY_FILE", str(reply))
    if assoc:
        monkeypatch.setenv("COMMENT_ASSOCIATION", assoc)
    else:
        monkeypatch.delenv("COMMENT_ASSOCIATION", raising=False)
    assert cli.main(["comment"]) == 0
    assert reply.read_text(encoding="utf-8") == comment_control.REFUSED
    assert not (home / "control").exists()


def test_cli_records_the_owners_issue(home, monkeypatch):
    seen = []
    monkeypatch.setattr(comment_control.control, "record",
                        lambda kind, target, decision, by, note, cfg: seen.append((kind, target, decision, by)) or {"id": "d-1"})
    monkeypatch.setenv("COMMENT_BODY", "/dismiss 4")
    monkeypatch.setenv("COMMENT_AUTHOR", "the-owner")
    monkeypatch.setenv("COMMENT_ASSOCIATION", "OWNER")
    monkeypatch.setenv("REPLY_FILE", str(home / "reply.md"))
    assert cli.main(["comment"]) == 0
    assert seen == [("action", "4", "dismiss", "the-owner")]
    assert "recorded `d-1`" in (home / "reply.md").read_text(encoding="utf-8")


def test_workflow_reads_new_issues_for_the_owner_only_and_closes_them():
    text = (ROOT / ".github/workflows/aeo-comment-control.yml").read_text(encoding="utf-8")
    wf = yaml.safe_load(text)
    assert wf[True]["issues"] == {"types": ["opened"]} and wf[True]["issue_comment"] == {"types": ["created"]}
    job = wf["jobs"]["decide"]
    cond = job["if"]
    # each event gates on its own author's association and its own text
    assert "github.event.comment.author_association == 'OWNER' && startsWith(github.event.comment.body, '/')" in cond
    assert "github.event.issue.author_association == 'OWNER' && startsWith(github.event.issue.body, '/')" in cond
    assert cond.count("event_name ==") == 2 and "COLLABORATOR" not in cond and "MEMBER" not in cond
    rec = next(s for s in job["steps"] if s.get("name") == "Record decisions")
    assert "github.event.issue.body" in rec["env"]["COMMENT_BODY"] and "author_association" in rec["env"]["COMMENT_ASSOCIATION"]
    for step in job["steps"]:
        run = step.get("run", "")
        assert "github.event.issue.body" not in run and "github.event.comment.body" not in run   # only ever via env
    close = next(s for s in job["steps"] if s.get("name") == "Close the decision issue")
    assert "github.event_name == 'issues'" in close["if"] and "always()" in close["if"] and "gh issue close" in close["run"]
    # closed only when the decision was saved (review nit 5): refused or unpushed ones stay open with the reply
    assert "steps.save.outputs.saved == 'yes'" in close["if"]
    save = next(s for s in job["steps"] if s.get("name") == "Commit and start the control run")
    assert save["id"] == "save"
    run = save["run"]
    assert 'echo "saved=yes" >> "$GITHUB_OUTPUT"' in run
    assert run.index("if git diff --cached --quiet; then exit 0; fi") < run.index('if [ "$pushed" != yes ]') \
        < run.index('echo "saved=yes"') < run.index("gh workflow run")
    # one concurrency group per comment or issue: quick decisions from the dashboard never cancel each other
    group = wf["concurrency"]["group"]
    assert "github.event.issue.number" in group and "github.event.comment.id" in group and wf["concurrency"]["cancel-in-progress"] is False
    names = [s.get("name") for s in job["steps"]]
    assert names.index("Reply") < names.index("Close the decision issue")                 # one reply, then closed


# ---------------- owner inbox ----------------

class Resp:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body
        self.ok = 200 <= status < 300

    def json(self):
        return self._body


@pytest.fixture
def github(monkeypatch):
    """A fake GitHub REST API: records every call; `issues` is what the open-issue listing returns."""
    calls, state = [], {"issues": [], "next": 40}

    def request(method, url, **kw):
        calls.append((method, url, kw))
        assert url.startswith("https://api.github.com/repos/example/aeo/"), url
        assert kw["headers"]["authorization"] == "Bearer ghs_faketoken123"
        path = url.split("/repos/example/aeo", 1)[1]
        if method == "GET" and path == "/issues":
            return Resp(200, state["issues"])
        if method == "POST" and path == "/labels":
            return Resp(201, {})
        if method == "POST" and path == "/issues":
            state["next"] += 1
            return Resp(201, {"number": state["next"]})
        if method == "POST" and path.endswith("/comments"):
            return Resp(201, {"id": 1})
        return Resp(404, {})

    monkeypatch.setattr(notify.requests, "request", request)
    monkeypatch.setattr(notify.requests, "post", lambda *a, **k: pytest.fail("a DM channel was used"))
    for k in ("SLACK_OWNER_WEBHOOK_URL", "DISCORD_OWNER_WEBHOOK_URL", "TELEGRAM_OWNER_CHAT_ID", "TELEGRAM_BOT_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(notify, "DISABLED", {"value": False})
    return calls, state


def _in_actions(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_TOKEN", "ghs_faketoken123")
    monkeypatch.setenv("GITHUB_REPOSITORY", "example/aeo")


def test_outside_actions_the_inbox_does_nothing(github, monkeypatch):
    calls, _ = github
    monkeypatch.setenv("GITHUB_TOKEN", "ghs_faketoken123")
    monkeypatch.setenv("GITHUB_REPOSITORY", "example/aeo")      # a token on a laptop is not Actions
    assert notify.dm_owner(["[A] something waits"]) == []
    assert notify.INBOX == [] and notify.flush_inbox("morning", TODAY) is None and calls == []
    assert notify.inbox_available() is False


def test_a_dm_channel_wins_over_the_inbox(github, monkeypatch):
    calls, _ = github
    _in_actions(monkeypatch)
    sent = []
    monkeypatch.setattr(notify.requests, "post", lambda url, **k: sent.append(url) or Resp(200))
    monkeypatch.setenv("SLACK_OWNER_WEBHOOK_URL", "https://hooks.example/x")
    assert notify.dm_owner(["[A] hi"]) == ["slack:200"] and sent == ["https://hooks.example/x"]
    assert notify.flush_inbox("morning", TODAY) is None and calls == []
    assert notify.inbox_in_use() is False


def test_one_public_comment_per_slot_on_the_labelled_issue(github, monkeypatch):
    calls, state = github
    _in_actions(monkeypatch)
    monkeypatch.setenv("WP_AUTH_A_COM", "editor:abcd efgh ijkl")
    # someone else's issue with the same title but no label is never written to (the listing filters by label)
    state["issues"] = [{"number": 3, "title": "AEO inbox", "pull_request": {}}, {"number": 7, "title": "AEO inbox"}]
    notify.dm_owner(["[A] Weekly AEO report draft. Reply approved / post it", "Ask @someone or mail owner@example.com",
                     "https://a.com/p/?utm_source=x&key=1 lost its citation", "see https://user:pw9@a.com/x and @1password",
                     "action #12 waits; https://a.com/p/#2 too"],
                    source="reports/2026-12-04/weekly-dm.md")
    notify.dm_owner(['[B] profile · bio is "x"; needs your login or decision.', "token is editor:abcd efgh ijkl",
                     "Edit → https://b.com/about/", "password: hunter2hunter2", "key ghp_" + "a1B2" * 9 + " was seen"],
                    source="reports/2026-12-04/entity-dm.md")
    assert notify.flush_inbox("morning", TODAY) == {"issue": 7, "status": 201}
    posts = [c for c in calls if c[0] == "POST"]
    assert len(posts) == 1 and posts[0][1].endswith("/issues/7/comments")
    body = posts[0][2]["json"]["body"]
    assert body.startswith("**2026-12-04 · morning** · 2 messages for the owner")
    assert "Weekly AEO report draft" in body and "Edit → https://b.com/about/" in body
    assert "(from reports/2026-12-04/entity-dm.md)" in body
    assert "@" not in body and "example.com" not in body and "abcd efgh" not in body and "utm_source" not in body
    assert "user:pw9" not in body and "see https://a.com/x and 1password" in body
    assert "action \\#12 waits; https://a.com/p/#2 too" in body                    # no issue cross-link, URLs intact
    # entity.py's main DM line is prose about a login, not a credential: it stays (review nit 3)
    assert 'profile · bio is "x"; needs your login or decision.' in body and "token is [left out]" in body
    assert "hunter2" not in body and "a1B2a1B2" not in body and "key [left out] was seen" in body
    assert body.count("(a line carrying a credential is left out of this public issue (see reports/2026-12-04/entity-dm.md))") == 1
    # the same slot never gets a second comment; a slot with nothing for the owner gets none
    notify.dm_owner(["[A] later"])
    assert notify.flush_inbox("morning", TODAY) is None
    assert notify.flush_inbox("afternoon", TODAY) is None
    assert len([c for c in calls if c[0] == "POST"]) == 1


@pytest.mark.parametrize("line, shown", [
    ("see other/repo#12 and GH-5", "see `other/repo#12` and `GH-5`"),
    ("PR https://github.com/x/y/pull/9 and https://github.com/x/y/issues/3#issuecomment-1",
     "PR `https://github.com/x/y/pull/9` and `https://github.com/x/y/issues/3#issuecomment-1`"),
    ("page https://a.com/p#2 and a.com/guide#3", "page https://a.com/p#2 and a.com/guide#3"),   # page anchors stay links
    ("action #12", "action \\#12"),
])
def test_inbox_text_never_links_another_issue(line, shown):
    assert notify.public_text(line) == shown


@pytest.mark.parametrize("line", ["the site needs your login or decision", "Sign in to Search Console > Settings",
                                  "3 tokens disallowed in robots.txt", "secrets are never shown", "login page /wp-login.php is slow"])
def test_prose_about_access_stays(line):
    assert notify.public_text(line) == line


@pytest.mark.parametrize("line", ["password: x1", "API key = abc123", "token=abc123", "Authorization: Bearer abcdefgh1234",
                                  "https://hooks.slack.com/services/T/B/x", "client_secret: zz"])
def test_lines_carrying_a_credential_are_left_out(line):
    assert notify.public_text(line, "reports/d/x-dm.md") == "(a line carrying a credential is left out of this public issue (see reports/d/x-dm.md))"


def test_the_inbox_issue_is_created_with_its_label_when_missing(github, monkeypatch):
    calls, state = github
    _in_actions(monkeypatch)
    notify.dm_owner(["[A] 3 lost flags on chatgpt today"])
    assert notify.flush_inbox("afternoon", TODAY) == {"issue": 41, "status": 201}
    posts = [(c[1].split("/repos/example/aeo", 1)[1], c[2]["json"]) for c in calls if c[0] == "POST"]
    assert [p for p, _ in posts] == ["/labels", "/issues", "/issues/41/comments"]
    assert posts[0][1]["name"] == "aeo-inbox"
    assert posts[1][1]["title"] == "AEO inbox" and posts[1][1]["labels"] == ["aeo-inbox"] and "@" not in posts[1][1]["body"]


def test_no_post_holds_nothing(github, monkeypatch):
    calls, _ = github
    _in_actions(monkeypatch)
    notify.disable()
    notify.dm_owner(["[A] x"])
    assert notify.INBOX == [] and notify.flush_inbox("morning", TODAY) is None and calls == []


def test_autopilot_run_job_may_write_issues_with_its_own_token():
    wf = yaml.safe_load((ROOT / ".github/workflows/aeo-autopilot.yml").read_text(encoding="utf-8"))
    job = wf["jobs"]["run"]
    assert job["permissions"] == {"contents": "write", "issues": "write"}
    run = next(s for s in job["steps"] if s.get("name") == "Run")
    assert run["env"]["GITHUB_TOKEN"] == "${{ github.token }}"
    assert "issues" not in (wf.get("permissions") or {})                       # only the run job, not the gate or rearm


def test_execute_flushes_the_inbox_once_into_the_run_record(home, monkeypatch):
    seen = []
    monkeypatch.setattr(notify, "flush_inbox", lambda slot, day: seen.append((slot, str(day))) or {"issue": 7, "status": 201})
    monkeypatch.setattr(cli, "run_step", lambda step, ctx, sites, args, current: {})
    monkeypatch.setattr(cli.masterdoc, "render_all", lambda *a, **k: None)
    monkeypatch.setattr(cli.control, "pending", lambda: [])
    monkeypatch.setitem(notify.DISABLED, "value", notify.DISABLED["value"])    # --no-post must not leak into other tests
    assert cli.main(["standup", "--no-post"]) == 0
    assert len(seen) == 1 and seen[0][0] == "standup"
    rec = json.loads(next((home / "data" / "runs").glob("*-standup.json")).read_text(encoding="utf-8"))
    assert rec["inbox"] == {"issue": 7, "status": 201}


# ---------------- delivery counts as set when the inbox is in use ----------------

UNSET = {"SLACK_OWNER_WEBHOOK_URL": False, "DISCORD_OWNER_WEBHOOK_URL": False, "TELEGRAM_BOT_TOKEN": False, "TELEGRAM_OWNER_CHAT_ID": False}


def test_unlock_delivery_is_satisfied_by_the_inbox():
    keys = lambda conn: [u["key"] for u in site._unlock(conn, [])]
    assert "delivery" in keys({"secrets_in_this_run": UNSET})
    assert "delivery" in keys({"secrets_in_this_run": UNSET, "inbox": False})
    assert "delivery" not in keys({"secrets_in_this_run": UNSET, "inbox": True})
    assert keys({"secrets_in_this_run": {**UNSET, "ANTHROPIC_API_KEY": False}, "inbox": True})[0] == "anthropic"   # owner decision: stays


def test_doctor_records_the_inbox(home, monkeypatch):
    doctor.run(Config(sites=[]), [], TODAY, log=lambda *a: None)
    assert json.loads((home / "data" / "connections.json").read_text(encoding="utf-8"))["inbox"] is False
    _in_actions(monkeypatch)
    doctor.run(Config(sites=[]), [], TODAY, log=lambda *a: None)
    assert json.loads((home / "data" / "connections.json").read_text(encoding="utf-8"))["inbox"] is True


# ---------------- dashboard: GitHub links when the control API session is unavailable ----------------

REFRESH = {"id": "r-a.com-11-20261203", "site": "a.com", "url": "https://a.com/fern/", "status": "awaiting", "created": "2026-12-03",
           "why": "lost 4 positions", "ops": [{"op": "replace", "find": "x", "html": "<p>y</p>"}],
           "evidence_needed": [{"id": "e1", "ask": "What did you see?", "anchor": "Light", "kind": "own use"}],
           "requires": {"evidence": ["e1"]}}


@pytest.fixture
def dash(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "sites.yaml").write_text(SITES_YAML, encoding="utf-8")
    d = tmp_path / "data"
    _write(d / "actions.json", ACTIONS)
    _write(d / "refresh" / "a.com.json", {"items": [REFRESH]})
    _write(d / "connections.json", {"checked": "2026-12-04", "secrets_in_this_run": {**UNSET, "ANTHROPIC_API_KEY": False}, "inbox": True})
    return site.build(tmp_path / "dist", today=TODAY) / "data.json"


def _session(monkeypatch, value):
    if value:
        monkeypatch.setenv("HARNESS_SESSION", value)
    else:
        monkeypatch.delenv("HARNESS_SESSION", raising=False)


def _issue(url: str) -> tuple[str, str]:
    u = urlparse(url)
    assert (u.scheme, u.netloc, u.path) == ("https", "github.com", "/example/aeo/issues/new"), url
    q = parse_qs(u.query, keep_blank_values=True)
    return q["title"][0], q["body"][0]


@pytest.mark.parametrize("session", ["access-off", ""])   # Access not configured (today), or no control API at all
def test_decision_buttons_open_a_prefilled_issue(dash, monkeypatch, session):
    _session(monkeypatch, session)
    out = _render(dash, "2026-12-04T08:00:00Z", "actions", "click:Done", "settings")
    assert out["chip"] == "Acts through GitHub"
    [url] = out["opened"]
    title, body = _issue(url)
    assert title.startswith("AEO: Mark done: action #") and len(title) <= 120
    [(kind, target, decision, note)] = comment_control.parse(body)
    assert (kind, decision, note) == ("action", "done", "") and target in {str(a["id"]) for a in ACTIONS}
    assert body == f"/done {target}"
    assert "/api/decide" not in out["api"]                                          # nothing sent from the page
    settings = out["views"]["settings"]["main"]
    assert "Acts through GitHub" in settings and "Remote control (Cloudflare Access)" not in settings
    assert "A delivery channel" not in settings                                    # the inbox counts as delivery
    assert "Claude API key (ANTHROPIC_API_KEY)" in settings                         # owner decision: stays on the list
    assert "Read-only" not in settings


def test_run_now_opens_the_autopilot_workflow(dash, monkeypatch):
    _session(monkeypatch, "access-off")
    out = _render(dash, "2026-12-04T08:00:00Z", "today", "click:#run-btn")
    assert out["opened"] == ["https://github.com/example/aeo/actions/workflows/aeo-autopilot.yml"]


def test_refresh_approval_opens_an_issue_the_parser_accepts(dash, monkeypatch):
    _session(monkeypatch, "access-off")
    rid = REFRESH["id"]
    out = _render(dash, "2026-12-04T08:00:00Z", f"refresh/{rid}", "click:Approve", "check:fc-box",
                  "type:ev-0=I kept one on a north sill\n\nfor two winters.", "click:Approve refresh")
    [url] = out["opened"]
    title, body = _issue(url)
    assert title == "AEO: approve the refresh of /fern/"
    [(kind, target, decision, note)] = comment_control.parse(body)
    assert (kind, target, decision) == ("refresh", rid, "approve")
    assert json.loads(note) == {"fact_checked": True, "evidence": {"e1": "I kept one on a north sill\n\nfor two winters."}}
    assert "A GitHub issue with this approval opened in a new tab" in out["panel"]


@pytest.mark.parametrize("text", ["first line\n/done 4", "first line\ne2: not mine", "Fact checked!", "thanks @bob for the cutting"])
def test_refresh_text_the_parser_would_misread_takes_the_workflow_route(dash, monkeypatch, text):
    _session(monkeypatch, "access-off")
    out = _render(dash, "2026-12-04T08:00:00Z", f"refresh/{REFRESH['id']}", "click:Approve", "check:fc-box",
                  "type:ev-0=" + text, "click:Approve refresh")
    assert out["opened"] == []                                   # never a body read differently, or one that @-mentions
    assert "Run workflow" in out["panel"] and f"refresh {REFRESH['id']} approve" in out["panel"]


@pytest.mark.parametrize("text", ["I grew it\x0b/reject r-other-1", "I grew it\u2028/reject r-other-1", "ok\x1c/pause a.com"])
def test_line_breaks_only_python_sees_take_the_workflow_route(dash, monkeypatch, text):
    """Review nit 1: Python's splitlines() breaks at \\v, \\f, \\x1c-\\x1e, \\x85 and \\u2028/9; the page never sends
    such text in an issue."""
    _session(monkeypatch, "access-off")
    out = _render(dash, "2026-12-04T08:00:00Z", f"refresh/{REFRESH['id']}", "click:Approve", "check:fc-box",
                  "type:ev-0=" + text, "click:Approve refresh")
    assert out["opened"] == [] and "Run workflow" in out["panel"]


def test_before_the_session_check_answers_nothing_leaves_for_github(dash, monkeypatch):
    """Review nit 4: a signed-in owner who clicks before /api/session answers must not be sent to GitHub."""
    _session(monkeypatch, "pending")
    out = _render(dash, "2026-12-04T08:00:00Z", "actions", "click:Done", "click:#run-btn")
    assert out["chip"] == "Checking…" and out["opened"] == []
    assert "Checking whether this page can act for you" in out["panel"]


def test_signed_in_session_keeps_the_control_api_path(dash, monkeypatch):
    _session(monkeypatch, "write")
    out = _render(dash, "2026-12-04T08:00:00Z", "actions", "click:Done", "click:#run-btn")
    assert out["chip"] == "Remote control on"
    assert out["opened"] == []                                                     # no GitHub tab: the API acts
    assert "Signed in as owner." in out["panel"]
    assert out["api"] == ["/api/session", "/api/operations"]                                          # the decision waits for Confirm


def test_csp_stays_strict_and_the_app_has_no_inline_code():
    html = (site.ASSETS / "index.html").read_text(encoding="utf-8")
    assert "script-src 'self'; style-src 'self'" in html and "unsafe-inline" not in html and "<script>" not in html
    js = (site.ASSETS / "app.js").read_text(encoding="utf-8")
    assert not re.search(r"\.innerHTML\s*=|\beval\(|new Function|setAttribute\(\"style\"", js)
    assert 'window.open(url, "_blank", "noopener,noreferrer")' in js
