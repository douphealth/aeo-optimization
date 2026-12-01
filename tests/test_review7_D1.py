"""Review 7, group D1 (refresh control): owner evidence from an issue comment is never cut, dropped or sent to a
settled refresh (findings 11 and 33); short evidence is published, not mistaken for a past publish (9); and the
engine never writes SEO fields the owner pasted, edited or declined (34). No network: every HTTP call is faked."""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

from aeo import comment_control as CC
from aeo import control, store
from aeo.modules import refresh as R
from tests.test_content_2026 import CHECKED, DAY, SITE, URL, WP, _approved, _publishing, ctx
from tests.test_refresh import GUTENBERG, op

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "plantastichaven.com"
ASKS = [{"id": "e1", "kind": "experience", "anchor": "Final takeaway", "ask": "Which window, how far?"},
        {"id": "e2", "kind": "measurement", "anchor": "Why light matters so much for philodendrons", "ask": "A light reading?"}]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


def _followup(home, asks=ASKS) -> dict:
    """An evidence-only follow-up (no edits, only asks), as evidence_followups creates it."""
    return R.add(DOMAIN, {"url": URL, "post_id": 3426, "ops": [], "evidence_needed": asks}, DAY, "evidence follow-up")


def _decisions(home) -> list:
    return sorted((home / "control" / "decisions").glob("*.json")) if (home / "control" / "decisions").exists() else []


# ---------------- finding 11: comment evidence is read whole ----------------

def test_evidence_runs_over_lines_and_a_blank_line_starts_a_paragraph():
    body = ("/approve r-x\n"
            "e1: Pothos and a ZZ plant, 1.5 m from the vent,\nsince May.\n\n"
            "The calathea next to it crisped within two weeks.\n\n\n"
            "e2:\nRH 38% in July,\nAC on all day.\nFact checked ✅\n"
            "waive: no photo\nyet\n")
    note = json.loads(CC.parse(body)[0][3])
    assert note["evidence"] == {"e1": "Pothos and a ZZ plant, 1.5 m from the vent, since May.\n\n"
                                      "The calathea next to it crisped within two weeks.",
                                "e2": "RH 38% in July, AC on all day."}
    assert note["waived"] == "no photo yet" and note["fact_checked"] is True
    html = R.evidence_ops({"evidence_needed": ASKS, "approved": note})[0]["html"]
    assert html == ("<p>Pothos and a ZZ plant, 1.5 m from the vent, since May.</p>"
                    "<p>The calathea next to it crisped within two weeks.</p>")


def test_long_and_non_ascii_evidence_is_kept_whole():
    words = "“Fiddle-leaf” near the café window, 1½ m away. " * 40          # 1,960 characters, smart quotes and accents
    note = CC.parse(f"/approve r-x\nfact-checked\ne1: {words}")[0][3]
    assert json.loads(note)["evidence"]["e1"] == words.strip()             # never cut at 1500
    assert "“" in note and "\\u" not in note and len(note) < control.NOTE_MAX
    assert control.check_note(note) is None


def test_an_approval_over_the_note_limit_is_refused_not_cut(home, monkeypatch):
    rec = _followup(home)
    calls = []
    monkeypatch.setattr(CC.control, "record", lambda *a, **k: calls.append(a))
    long = "é" * 2500
    reply = CC.run(f"/approve {rec['id']}\nfact-checked\ne1: {long}\ne2: {long}", by="owner", cfg=None)
    assert reply.startswith(f"- not recorded: refresh {rec['id']} approve: the note is ") and "limit is 4,000" in reply
    assert "e1 2,500" in reply and "Nothing was cut" in reply and calls == []


def test_a_recorded_approval_echoes_exactly_what_goes_on_the_page(home):
    rec = _followup(home)
    body = (f"/approve {rec['id']}\nI fact-checked this\n"
            "e1: East window, 3 ft from the glass.\nNew leaves since October.\n\nThanks to @someone for the tip.\n"
            "waive: no light meter")
    reply = CC.run(body, by="owner", cfg=None)
    lines = reply.splitlines()
    assert lines[0].startswith("- recorded `d-") and lines[0].endswith(f"refresh {rec['id']} approve")
    assert lines[1] == 'e1 will go in word for word under "Final takeaway" (2 paragraphs):'
    assert lines[2:7] == ["```text", "East window, 3 ft from the glass. New leaves since October.", "",
                          "Thanks to @someone for the tip.", "```"]        # in a code block: no @-mention is made
    assert lines[7] == "e2: none given (waived)"
    d = json.loads(_decisions(home)[0].read_text(encoding="utf-8"))
    assert R.decide(rec["id"], "approve", DAY, note=d["note"]).endswith("approved")
    shown = "\n".join(lines[3:6])
    assert R.find(rec["id"])[2]["approved"]["evidence"]["e1"] == shown       # what was echoed is what is stored


def test_lines_that_are_not_understood_are_listed_or_refuse_the_approval(home):
    rec = _followup(home)
    reply = CC.run(f"/approve {rec['id']}\nfact-checked\nThe east window one\ne1: East window.\nwaive: none", by="owner", cfg=None)
    assert reply.startswith(f"- not recorded: refresh {rec['id']} approve: these lines in it are not understood")
    assert "```text\nThe east window one\n```" in reply and _decisions(home) == []
    reply = CC.run(f"/dismiss 3\njust chatting\n/foo bar\n/approve {rec['id']} please", by="owner", cfg=None)
    assert reply.splitlines()[0].startswith("- recorded `d-") and "action 3 dismiss" in reply
    assert reply.endswith("Not understood, so ignored:\n```text\njust chatting\n/foo bar\n/approve " + rec["id"] + " please\n```")


@pytest.mark.parametrize("extra, why", [("e1: East window.\ne1: South window.\nwaive: no meter", "e1 given twice"),
                                        ("e1: East window.\ne3: a photo\nwaive: no meter", "e3 not asked by"),
                                        ("e1: East window.", "evidence missing for e2")])
def test_evidence_that_would_be_lost_or_is_missing_is_refused(home, extra, why):
    rec = _followup(home)
    reply = CC.run(f"/approve {rec['id']}\nfact-checked\n{extra}", by="owner", cfg=None)
    assert reply.startswith(f"- not recorded: refresh {rec['id']} approve: ") and why in reply and _decisions(home) == []


def test_a_missing_fact_check_is_refused_with_the_comment_form(home):
    rec = _followup(home)
    reply = CC.run(f"/approve {rec['id']}\ne1: East window.\ne2: 200 fc", by="owner", cfg=None)
    assert "fact_checked is not true" in reply and "a `fact-checked` line" in reply and _decisions(home) == []


# ---------------- finding 33: evidence never goes to a settled refresh ----------------

def test_approving_a_published_refresh_points_to_its_follow_up(home):
    follow = _followup(home)
    R.save(DOMAIN, R.load(DOMAIN) + [{"id": "r-3426-20261130", "site": DOMAIN, "url": URL, "post_id": 3426, "status": "published",
                                      "evidence_followup": follow["id"], "history": []}])
    want = f"r-3426-20261130 is published; its evidence goes to the follow-up {follow['id']}: approve that one"
    reply = CC.run("/approve r-3426-20261130\nfact-checked\ne1: my words", by="owner", cfg=None)
    assert reply == f"- not recorded: refresh r-3426-20261130 approve: {want}"
    assert R.decide("r-3426-20261130", "approve", DAY, note=CHECKED) == want
    assert CC.run("/approve r-nope-1\nfact-checked", by="owner", cfg=None).startswith(
        "- not recorded: refresh r-nope-1 approve: no single refresh r-nope-1")
    assert _decisions(home) == []


def test_the_examples_approve_a_follow_up_not_a_published_refresh():
    for text in ((ROOT / "README.md").read_text(encoding="utf-8"), (ROOT / "docs/control-and-refresh.md").read_text(encoding="utf-8"),
                 CC.__doc__):
        for legacy in R.LEGACY_EVIDENCE:
            assert f"/approve {legacy}" not in text and f"refresh {legacy} approve" not in text


# ---------------- finding 9: short evidence is published, and recognised once it is ----------------

def test_short_evidence_in_a_follow_up_is_published_not_taken_as_already_in(home, monkeypatch):
    wp = WP({3426: (URL, GUTENBERG)})
    _publishing(monkeypatch, wp)
    rec = _followup(home, ASKS[:1])
    note = json.dumps({"fact_checked": True, "evidence": {"e1": "38% RH in July"}})
    assert R.decide(rec["id"], "approve", DAY, note=note).endswith("approved")
    out = R.run(ctx(), SITE, apply=True)
    r = R.find(rec["id"])[2]
    assert out["published"] == 1 and wp.saved == [3426] and r["status"] == "published" and r["result"]["status"] == "live"
    assert "<h2 class=\"wp-block-heading\">Final takeaway</h2>\n<!-- /wp:heading -->\n\n<!-- wp:paragraph -->\n<p>38% RH in July</p>" in wp.posts[3426][1]
    spec = R.with_evidence(r)
    assert R.already_in(wp.posts[3426][1], spec) and not R.already_in(GUTENBERG, spec)
    r.update(status="approved")                    # published, but the status was lost: never saved twice
    R.save(DOMAIN, [r])
    R.run(ctx(day=DAY + timedelta(days=1)), SITE, apply=True)
    assert wp.saved == [3426] and R.load(DOMAIN)[0]["result"]["saved"] is False


def test_evidence_counts_as_in_only_under_its_own_heading():
    rec = {"evidence_needed": ASKS[:1], "approved": {"evidence": {"e1": "Light drives photosynthesis"}}}
    spec = R.with_evidence(rec)            # the same words sit in the post, but under another heading
    assert "Light drives photosynthesis" in GUTENBERG and not R.already_in(GUTENBERG, spec)


def test_an_empty_check_never_counts_as_published():
    spec = {"ops": [op("insert_after_paragraph", "Light drives photosynthesis", "<p>Yes, weekly.</p>")]}
    assert not R.already_in(GUTENBERG, spec)                      # under 5 words: nothing can prove it
    assert not R.already_in(GUTENBERG, {"ops": []})


# ---------------- finding 34: SEO fields the owner pasted, edited or declined stay theirs ----------------

def _published_without_helper(home, monkeypatch):
    wp = WP({7: ("https://plantastichaven.com/b/", GUTENBERG)})
    _publishing(monkeypatch, wp)
    rec = _approved("https://plantastichaven.com/b/", 7)
    R.run(ctx(), SITE, apply=True)
    acts = store.open_actions(DOMAIN)
    assert [a["key"] for a in acts] == [f"refresh-seo:{rec['id']}"]
    return wp, rec, acts[0]


def test_a_closed_paste_action_means_the_engine_never_writes_the_fields(home, monkeypatch):
    wp, rec, act = _published_without_helper(home, monkeypatch)
    store.close_action(act["id"], DAY, "done by owner via dashboard")      # pasted, shortened by hand
    wp.features, wp.seo = frozenset({"seo_meta"}), {"title": "New ttl", "description": ""}
    out = R.run(ctx(day=DAY + timedelta(days=1)), SITE, apply=True)
    r = R.find(rec["id"])[2]
    assert wp.meta == [] and "seo_written" not in out and wp.seo["title"] == "New ttl"
    assert r["seo_meta"] == {"date": str(DAY + timedelta(days=1)), "by": "owner"} and r["manual"] == []
    assert not store.open_actions(DOMAIN)


@pytest.mark.parametrize("live, written, previous, action", [
    ({"title": "", "description": ""}, [("posts", 7, "New title", None)], {"title": ""}, False),       # plugin template
    ({"title": "Old", "description": ""}, [("posts", 7, "New title", None)], {"title": "Old"}, False),  # as drafted
    ({"title": "Hand-made title", "description": ""}, [], None, True),                                # set by hand
    ({"title": "New  title", "description": ""}, [], None, False),                                    # already pasted
    (None, [], None, True),                                                                           # cannot be read
])
def test_the_helper_writes_only_over_what_the_fields_held_before(home, monkeypatch, live, written, previous, action):
    wp, rec, act = _published_without_helper(home, monkeypatch)
    wp.features = frozenset({"seo_meta"})
    if live is None:
        wp.get_seo_meta = lambda kind, pid: None
    else:
        wp.seo = dict(live)
    R.run(ctx(day=DAY + timedelta(days=1)), SITE, apply=True)
    r = R.find(rec["id"])[2]
    assert wp.meta == written
    if previous is not None:
        assert r["seo_meta"]["previous"] == previous and r["seo_meta"]["title"] == "New title"
    assert bool(store.open_actions(DOMAIN)) == action
    assert ("seo_meta" in r) == (not action)


def test_a_swept_paste_action_is_not_the_owners_decision(home, monkeypatch):
    wp, rec, act = _published_without_helper(home, monkeypatch)
    assert store.sweep(["refresh"], DAY + timedelta(days=1)) == 1           # the engine's close, not the owner's
    wp.features = frozenset({"seo_meta"})
    R.run(ctx(day=DAY + timedelta(days=2)), SITE, apply=True)
    assert wp.meta == [("posts", 7, "New title", None)]
