"""Engine v13 review fixes: an earlier attempt's failed step stays failed when a later attempt leaves it out; an owner's
run after the day's attempts runs in full; only a site the control step paused is relabelled "site paused"; owner undo
commands still run while control/settings.json is unreadable (a helper install does not); a decision recorded then
waits pending; publish-index runs its checks without IndexNow after control failed; impact records no switch-off with
unreadable settings; the fixer journals a save before sending it; a refresh saved but not seen live is re-checked on a
later day; housekeeping sweeps leftover slot checkpoints. No network."""
from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from aeo import cli, control, housekeeping, notify, store, wake
from aeo.config import load as load_config
from aeo.modules import fixer, impact, refresh

YAML = """timezone: Europe/Athens
owner: owner
auto_fix: [affiliate_rel]
submit_to_index: false
sites:
  - {domain: a.com, name: A, wordpress: true}
  - {domain: b.com, name: B, wordpress: true}
"""
DAY = "2026-12-03"     # a Thursday


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setitem(notify.DISABLED, "value", notify.DISABLED.get("value", False))
    (tmp_path / "sites.yaml").write_text(YAML, encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "gh-output"))
    monkeypatch.setenv("AEO_NOW", f"{DAY}T07:03")
    return tmp_path


def _fake_steps(monkeypatch, fail=None):
    calls, real = [], cli.run_step

    def run_step(step, ctx, sites, args, current=None):
        if step == "control":
            calls.append((step, ()))
            return real(step, ctx, sites, args, current)
        calls.append((step, tuple(s.domain for s in sites)))
        bad = (fail or {}).get(step)
        if bad == "all":
            return {"error": "RuntimeError: boom", "failed": True}
        return {s.domain: ({"error": "RuntimeError: boom", "failed": True} if bad and s.domain in bad else {"ok": 1})
                for s in sites}
    monkeypatch.setattr(cli, "run_step", run_step)
    return calls


def _record():
    return store.read_json(store.data("runs", f"{DAY}-morning.json"))


def _unreadable(home):
    (home / "control").mkdir(exist_ok=True)
    (home / "control" / "settings.json").write_text("{not json", encoding="utf-8")


# ---------------- item 1 ----------------

def test_a_failed_step_a_later_attempt_leaves_out_keeps_its_failure(home, monkeypatch):
    _fake_steps(monkeypatch, fail={"fix": "all"})
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 1
    # the owner switches the fix off before the retry: the retry's chain has no fix step
    (home / "sites.yaml").write_text(YAML.replace("auto_fix: [affiliate_rel]", "auto_fix: []"), encoding="utf-8")
    monkeypatch.setenv("AEO_NOW", f"{DAY}T08:17")
    calls = _fake_steps(monkeypatch)
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 1
    assert ("fix", ("a.com", "b.com")) not in calls
    rec = _record()
    assert rec["carried"] == ["fix"] and rec["steps"]["fix"]["failed"] is True     # before: the slot looked done
    assert rec["stayed_failed"] == [{"step": "fix", "site": "", "error": "RuntimeError: boom"}]


def test_an_owner_run_after_the_days_attempts_runs_the_whole_slot(home, monkeypatch):
    _fake_steps(monkeypatch, fail={"crawl": ["a.com"]})
    for hhmm in ("07:03", "08:17"):
        monkeypatch.setenv("AEO_NOW", f"{DAY}T{hhmm}")
        assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 1
    assert wake.due_now(home, datetime(2026, 12, 3, 7, 30, tzinfo=timezone.utc))[0] is None   # the day's attempts are used
    monkeypatch.setenv("AEO_NOW", f"{DAY}T10:05")
    calls = _fake_steps(monkeypatch)
    assert cli.main(["autopilot", "--slot", "morning", "--no-post"]) == 0
    assert ("crawl", ("a.com", "b.com")) in calls and ("standup", ("a.com", "b.com")) in calls    # every step, every site
    assert _record()["errors"] == []


def test_only_a_site_the_control_step_paused_is_relabelled(home, monkeypatch):
    _fake_steps(monkeypatch, fail={"crawl": ["a.com", "b.com"]})
    assert cli.main(["autopilot", "--slot", "auto", "--no-post"]) == 1
    store.write_json(home / "control" / "decisions" / "d-p.json",
                     {"id": "d-p", "at": f"{DAY}T06:00:00Z", "by": "owner", "kind": "site", "target": "a.com",
                      "decision": "pause", "note": ""})
    # b.com left the portfolio since: its failure is kept, not called "site paused"
    (home / "sites.yaml").write_text(YAML.replace("  - {domain: b.com, name: B, wordpress: true}\n", ""), encoding="utf-8")
    monkeypatch.setenv("AEO_NOW", f"{DAY}T08:17")
    _fake_steps(monkeypatch)
    cli.main(["autopilot", "--slot", "auto", "--no-post"])
    crawl = _record()["steps"]["crawl"]
    assert crawl["a.com"] == {"skipped": "site paused"} and crawl["b.com"]["failed"] is True


# ---------------- item 2 ----------------

def test_owner_undo_commands_run_with_unreadable_settings_and_a_helper_install_does_not(home, monkeypatch, capsys):
    _unreadable(home)
    seen = []
    monkeypatch.setattr(cli.prune, "revert_page", lambda ctx, site, url, apply=True: seen.append(url) or {"result": "unpruned"})
    assert cli.main(["unprune", "https://a.com/x/", "--site", "a.com", "--no-post"]) == 0 and seen == ["https://a.com/x/"]
    assert "unprune" in cli.UNDO_COMMANDS
    assert cli.main(["helper", "--site", "a.com", "--no-post"]) == 1
    assert "helper install: refused" in capsys.readouterr().out


def test_a_decision_made_while_settings_are_unreadable_is_recorded_and_waits(home, capsys):
    _unreadable(home)
    assert cli.main(["decide", "site", "a.com", "pause", "--no-post"]) == 1
    assert control.RECORDED_WAITING in capsys.readouterr().out
    assert [d["target"] for d in control.pending()] == ["a.com"]
    with pytest.raises(control.SettingsUnreadable):          # nothing is applied or marked while the file is broken
        control.apply(SimpleNamespace(), load_config(home / "sites.yaml"), log=lambda *a: None)
    assert [d["target"] for d in control.pending()] == ["a.com"]


def test_publish_index_runs_its_checks_without_indexnow_after_control_failed(monkeypatch):
    seen = []
    monkeypatch.setattr(cli.publish_index, "run", lambda ctx, site, submit=True: seen.append(submit) or {})
    args = SimpleNamespace(control_failed="settings: boom")
    ctx = SimpleNamespace(cfg=SimpleNamespace(ai_off=False), log=lambda *a: None)
    cli.run_step("publish-index", ctx, [SimpleNamespace(domain="a.com")], args)
    assert seen == [False]


def test_impact_writes_no_switch_off_with_unreadable_settings(home, monkeypatch):
    _unreadable(home)
    ctx = SimpleNamespace(cfg=SimpleNamespace(fixes_for=lambda s: ["affiliate_rel"]), day=date(2026, 12, 3),
                          log=lambda *a: None)
    works = {"affiliate_rel": {"primary": "clicks", "clicks": {}, "verdict": "hurts"}}
    assert impact.switch_off(ctx, SimpleNamespace(domain="a.com"), works, write=True) == []
    assert control.decisions() == []


# ---------------- item 1 / 5: journal before the request ----------------

def test_a_save_interrupted_during_the_request_still_holds_the_post(home):
    site = SimpleNamespace(domain="example.com")
    fixer.journal_intent(site, date(2026, 12, 9), "run-1", "https://example.com/p1/", 1, ["affiliate_rel"])
    held = fixer.own_edits(site, date(2026, 12, 9))
    assert fixer._own_hold(held, "https://example.com/p1/", 1).startswith("held")
    # the result replaces the run's "saving" entry: one record per save
    fixer.journal(site, [{"date": "2026-12-09", "url": "https://example.com/p1/", "post_id": 1, "fix": "affiliate_rel",
                          "result": "saved"}], "run-1")
    rows = store.read_json(store.data("fixes", "example.com.json"))
    assert [r["result"] for r in rows] == ["saved"]


# ---------------- item 5: a saved refresh becomes live only on a later cache-bypassing fetch ----------------

def test_a_refresh_saved_but_not_seen_is_rechecked_and_becomes_live(home, monkeypatch):
    rec = {"id": "r-1", "url": "https://a.com/p/", "status": "published",
           "result": {"status": "saved", "date": "2026-12-07", "expect": {"show": ["new sentence here"], "cut": [], "gone": []}}}
    refresh.save("a.com", [rec])
    store.write_json(store.data("fixes", "a.com.json"), [{"fix": "refresh", "result": "saved", "detail": "r-1: refresh"}])
    page = SimpleNamespace(status=200, headers={}, text="<html><body><p>A new sentence here.</p></body></html>")
    monkeypatch.setattr(refresh, "recheck", lambda url: (page, "Googlebot"))
    out = refresh.recheck_saved(SimpleNamespace(domain="a.com"), date(2026, 12, 9))
    assert out == {"rechecked": 1, "live": 1}
    assert refresh.load("a.com")[0]["result"]["status"] == "live"
    assert store.read_json(store.data("fixes", "a.com.json"))[0]["result"] == "live"
    # a page that still lacks the edit stays saved, and is not fetched twice in one day
    rec2 = {**rec, "id": "r-2", "result": {**rec["result"], "status": "saved"}}
    refresh.save("a.com", [rec2])
    monkeypatch.setattr(refresh, "recheck", lambda url: (SimpleNamespace(status=200, headers={}, text="<p>old</p>"), "Googlebot"))
    assert refresh.recheck_saved(SimpleNamespace(domain="a.com"), date(2026, 12, 9)) == {"rechecked": 1, "live": 0}
    assert refresh.recheck_saved(SimpleNamespace(domain="a.com"), date(2026, 12, 9)) == {"rechecked": 0, "live": 0}
    assert refresh.load("a.com")[0]["result"]["status"] == "saved"


# ---------------- housekeeping ----------------

def test_housekeeping_sweeps_checkpoints_of_past_days_and_used_up_slots(home):
    cp = store.data("runs", "checkpoints")
    for name in ("2026-12-02-morning.json", "2026-12-03-morning.json", "2026-12-03-afternoon.json"):
        store.write_json(cp / name, {"steps": {}})
    store.write_json(store.data("runs", "attempts", "2026-12-03-morning.json"), {"n": wake.MAX_TRIES})
    store.write_json(store.data("runs", "attempts", "2026-12-03-afternoon.json"), {"n": 1})
    out = housekeeping.run(date(2026, 12, 3), log=lambda *a: None)
    assert out["checkpoints"] == 2 and sorted(p.name for p in cp.glob("*.json")) == ["2026-12-03-afternoon.json"]
