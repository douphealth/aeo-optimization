"""Content compliance with Google's 2026 rules (package W3): refresh approval with fact check and owner evidence (C3),
pacing and holds, the live re-check, SEO fields, evidence follow-ups, and the evidence-led comparison,
opportunity, citation, Reddit, alert and panel rules. No network: every HTTP call is faked."""
from __future__ import annotations

import json
import sys
import time
import types
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from aeo import store
from aeo.config import Site
from aeo.http import Fetched
from aeo.modules import Ctx
from aeo.modules import refresh as R
from tests.test_refresh import GUTENBERG, SITE_URLS, op

DAY = date(2026, 12, 1)
URL = "https://plantastichaven.com/philodendron-light-requirements/"
SITE = Site(domain="plantastichaven.com", name="PlantasticHaven", topics=["houseplant care"])
CHECKED = '{"fact_checked": true}'


class Drafter:
    """A stand-in for llm.Drafter: returns canned answers and keeps the prompts it was given."""
    def __init__(self, json_out=None, text_out=None, available=True):
        self.json_out, self.text_out, self.available, self.calls = json_out, text_out, available, []

    def json(self, system, prompt, schema, max_tokens=8000, tier=None):
        self.calls.append((system, prompt, schema))
        return self.json_out

    def text(self, system, prompt, max_tokens=4000, tier=None):
        self.calls.append((system, prompt, None))
        return self.text_out


def ctx(drafter=None, day=DAY, engines=(), **cfg):
    c = SimpleNamespace(fixes_for=lambda site: [], owner="owner", repository="", live_engines=list(engines),
                        daily_answer_budget=160, sites=[SITE], questions_per_site=20, drafting_model="m", **cfg)
    return Ctx(cfg=c, day=day, drafter=drafter or Drafter(available=False), log=lambda *a: None, deliver=False)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


def _rec(home, **spec):
    base = {"url": URL, "post_id": 3426, "ops": [op("insert_after_paragraph", "Light drives photosynthesis",
                                                     "<p>Rotate the pot a quarter turn every week so every side gets light.</p>")]}
    return R.add("plantastichaven.com", {**base, **spec}, DAY, "engine draft")


EVIDENCE = [{"id": "e1", "ask": "Which window, how far?", "kind": "experience", "anchor": "Final takeaway"},
            {"id": "e2", "ask": "A light reading?", "kind": "measurement", "anchor": "Why light matters so much for philodendrons"}]


# ---------------- C3: approval needs the fact check and the evidence ----------------

def test_approval_is_blocked_without_fact_check_or_evidence(home):
    rec = _rec(home, evidence_needed=EVIDENCE)
    assert rec["requires"] == {"fact_check": True, "evidence": ["e1", "e2"]}
    out = R.decide(rec["id"], "approve", DAY)
    assert out.startswith(f"{rec['id']} awaiting: blocked: fact_checked is not true") and R.FACT_CHECK_DOC in out
    r = R.load("plantastichaven.com")[0]
    assert r["status"] == "drafted" and r["blocked"].startswith("fact_checked") and r["approved"] is None
    out = R.decide(rec["id"], "approve", DAY, note=json.dumps({"fact_checked": True, "evidence": {"e1": "East window, 3 ft."}}))
    assert "evidence missing for e2" in out and R.load("plantastichaven.com")[0]["status"] == "drafted"
    note = {"fact_checked": True, "evidence": {"e1": "East window, 3 ft.", "zz": "not asked"}, "waived": "no light meter"}
    assert R.decide(rec["id"], "approve", DAY, by="owner", via="cli", note=json.dumps(note)) == f"{rec['id']} approved"
    r = R.load("plantastichaven.com")[0]
    assert r["status"] == "approved" and "blocked" not in r
    assert r["approved"]["fact_checked"] is True and r["approved"]["evidence"] == {"e1": "East window, 3 ft."}
    assert r["approved"]["waived"] == "no light meter" and r["approved"]["note"] == ""
    assert [h["event"] for h in r["history"]] == ["drafted", "approval blocked", "approval blocked", "approved"]
    assert "East window" not in json.dumps(r["history"])          # the evidence lives in `approved`, not in the history


def test_cli_and_dashboard_notes_go_through_control(home):
    from aeo import control
    from aeo.config import Config
    rec = _rec(home, evidence_needed=EVIDENCE[:1])
    cfg = Config(sites=[SITE])
    long_words = "x" * 3500
    control.record("refresh", rec["id"], "approve", note=json.dumps({"fact_checked": True, "evidence": {"e1": long_words}}))
    with pytest.raises(ValueError, match="not valid JSON"):
        control.record("refresh", rec["id"], "approve", note='{"fact_checked": true,')
    with pytest.raises(ValueError, match="limit is 4000"):
        control.record("refresh", rec["id"], "approve", note=json.dumps({"fact_checked": True, "evidence": {"e1": "y" * 4100}}))
    out = control.apply(SimpleNamespace(day=DAY, cfg=cfg), cfg, log=lambda *_: None)
    assert [r["result"] for r in out] == [f"{rec['id']} approved"]
    assert R.load("plantastichaven.com")[0]["approved"]["evidence"]["e1"] == long_words   # kept whole, not cut at 500


def test_an_approval_made_another_way_is_checked_again_before_publishing(home, monkeypatch):
    R.add("plantastichaven.com", {"url": URL, "post_id": 3426, "ops": []}, DAY, "owner request",
          approved={"by": "owner", "on": str(DAY), "via": "chat"})
    monkeypatch.setattr(R, "auth_for", lambda d: None)
    out = R.run(ctx(), SITE, apply=True)
    r = R.load("plantastichaven.com")[0]
    assert out["blocked"] == 1 and r["status"] == "drafted" and r["blocked"].startswith("fact_checked")


# ---------------- evidence goes in verbatim, escaped, under its heading, all or nothing ----------------

def test_owner_evidence_is_inserted_escaped_under_its_anchor():
    rec = {"ops": [op("insert_after_paragraph", "Light drives photosynthesis", "<p>Rotate the pot every week.</p>")],
           "evidence_needed": EVIDENCE[:1],
           "approved": {"fact_checked": True, "evidence": {"e1": "My east window: 3 ft & <b>bright</b>.\n\nSecond   paragraph."}}}
    res = R.apply_refresh(GUTENBERG, R.with_evidence(rec), SITE_URLS)
    head = res.raw.index("Final takeaway</h2>")
    ins = res.raw.index("<p>My east window: 3 ft &amp; &lt;b&gt;bright&lt;/b&gt;.</p>")
    assert head < ins < res.raw.index("Most philodendrons do best") and "<b>bright</b>" not in res.raw
    assert "<!-- wp:paragraph -->\n<p>Second paragraph.</p>\n<!-- /wp:paragraph -->" in res.raw
    assert sorted(res.applied) == [0, 1]


@pytest.mark.parametrize("evidence, anchor, error", [
    ("See [gallery ids=1] for photos", "Final takeaway", R.RefreshError),      # a guard fails: nothing applies
    ("East window", "A heading that is not there", R.Stale),                   # stale anchor: never forced
])
def test_evidence_that_fails_a_guard_stops_the_whole_refresh(evidence, anchor, error):
    rec = {"ops": [op("insert_after_paragraph", "Light drives photosynthesis", "<p>Rotate the pot every week.</p>")],
           "evidence_needed": [{"id": "e1", "ask": "?", "kind": "photo", "anchor": anchor}],
           "approved": {"fact_checked": True, "evidence": {"e1": evidence}}}
    with pytest.raises(error):
        R.apply_refresh(GUTENBERG, R.with_evidence(rec), SITE_URLS)


def test_a_draft_that_grows_the_page_over_60_percent_carries_a_warning(home):
    rec = _rec(home, ops=[op("insert_after_paragraph", "Light drives photosynthesis", "<p>" + "word " * 120 + "</p>")])
    R.preview(rec, GUTENBERG, SITE_URLS, DAY, "test")
    assert rec["growth_warning"].startswith("the page grows ") and "over 60%" in rec["growth_warning"]
    rec["ops"] = [op("insert_after_paragraph", "Light drives photosynthesis", "<p>Rotate the pot every week.</p>")]
    R.preview(rec, GUTENBERG, SITE_URLS, DAY, "test")
    assert "growth_warning" not in rec


# ---------------- publishing: pacing, the live re-check, SEO fields ----------------

class WP:
    def __init__(self, posts: dict, features=frozenset(), seo=None):
        self.posts, self.features, self.saved, self.meta = posts, features, [], []
        self.seo = dict(seo or {"title": "Old", "description": ""})      # what the SEO plugin holds now

    def get(self, kind, pid):
        p = self.posts.get(pid)
        return {"id": pid, "kind": "posts", "link": p[0], "raw": p[1]} if p else None

    def find(self, url):
        return next((self.get("posts", k) for k, (u, _) in self.posts.items() if u == url), None)

    def save(self, kind, pid, content, keep_modified=False):
        self.saved.append(pid)
        self.posts[pid] = (self.posts[pid][0], content)

    def helper_features(self):
        return self.features

    def get_seo_meta(self, kind, pid):
        return dict(self.seo) if "seo_meta" in self.features else None

    def set_seo_meta(self, kind, pid, title=None, description=None):
        self.meta.append((kind, pid, title, description))
        self.seo.update({k: v for k, v in (("title", title), ("description", description)) if v is not None})
        return True


def _publishing(monkeypatch, wp, live_status=200, challenge=False):
    monkeypatch.setattr(R, "WordPress", lambda domain: wp)
    monkeypatch.setattr(R, "auth_for", lambda domain: ("u", "p"))
    monkeypatch.setattr(R, "rendered", lambda url, pid: ("", ""))
    monkeypatch.setattr(R.time, "sleep", lambda s: None)
    text = "<title>Just a moment...</title>" if challenge else ""

    def live(url, *a, **k):
        if live_status != 200:
            return Fetched(url=url, status=live_status, text=text)
        raw = next(r for u, r in wp.posts.values() if u == url.split("?aeo_nc=")[0])   # the re-check asks past page caches (v13)
        return Fetched(url=url, status=200, text=raw, headers={"content-type": "text/html"})
    monkeypatch.setattr(R, "fetch_as", live)
    monkeypatch.setattr(R, "fetch", live)


def _approved(url, pid, **extra):
    rec = R.add("plantastichaven.com", {"url": url, "post_id": pid, "seo_title": "New title", "seo_current": {"title": "Old"},
                                        "ops": [op("insert_after_paragraph", "Light drives photosynthesis",
                                                   f"<p>Rotate pot number {pid} a quarter turn every week.</p>")], **extra}, DAY, "engine draft")
    assert R.decide(rec["id"], "approve", DAY, note=CHECKED).endswith("approved")
    return rec


def test_publishing_is_paced_one_a_day_and_three_a_week(home, monkeypatch):
    urls = {i: f"https://plantastichaven.com/p{i}/" for i in range(1, 6)}
    wp = WP({i: (u, GUTENBERG) for i, u in urls.items()})
    _publishing(monkeypatch, wp)
    for i, u in urls.items():
        _approved(u, i)
    out = R.run(ctx(), SITE, apply=True)
    assert out["published"] == 1 and out["paced"] == 4 and wp.saved == [1]
    waiting = [r for r in R.load("plantastichaven.com") if r["status"] == "approved"]
    assert len(waiting) == 4 and waiting[0]["paced"]["reason"].startswith("1 refresh already published on this site today")
    R.run(ctx(day=DAY + timedelta(days=1)), SITE, apply=True)
    out = R.run(ctx(day=DAY + timedelta(days=2)), SITE, apply=True)
    assert wp.saved == [1, 2, 3] and out["paced"] == 2
    out = R.run(ctx(day=DAY + timedelta(days=3)), SITE, apply=True)       # 3 in the last 7 days: the week is full
    assert out["published"] == 0 and "limit 3" in R.load("plantastichaven.com")[3]["paced"]["reason"]
    assert R.run(ctx(day=DAY + timedelta(days=7)), SITE, apply=True)["published"] == 1    # day 1 left the window


@pytest.mark.parametrize("status, challenge", [(403, True), (403, False), (503, False)])
def test_a_refused_live_recheck_is_unverified_never_visible(home, monkeypatch, status, challenge):
    wp = WP({3426: (URL, GUTENBERG)})
    _publishing(monkeypatch, wp, live_status=status, challenge=challenge)
    rec = _approved(URL, 3426)
    out = R.run(ctx(), SITE, apply=True)
    r = R.load("plantastichaven.com")[0]
    assert out["published"] == 0 and out["saved"] == 1 and out["unverified"] == 1 and r["status"] == "published"   # v13: not live
    assert r["result"]["status"] == "unverified" and r["result"]["http_status"] == status
    assert f"HTTP {status}" in r["result"]["detail"] and "visible" not in r["result"]["detail"].replace("no edit is verified", "")
    assert ("bot challenge" in r["result"]["detail"]) == challenge
    fix = store.read_json(store.data("fixes", "plantastichaven.com.json"))[0]
    assert fix["result"] == "unverified" and fix["verified"] is False and fix["detail"].startswith(rec["id"])   # v13: as found


def test_a_200_recheck_confirms_the_edits(home, monkeypatch):
    wp = WP({3426: (URL, GUTENBERG)})
    _publishing(monkeypatch, wp)
    _approved(URL, 3426)
    R.run(ctx(), SITE, apply=True)
    r = R.load("plantastichaven.com")[0]
    assert r["result"]["status"] == "live" and r["result"]["detail"] == "every edit confirmed on the live page"


def test_seo_fields_are_written_through_the_helper_else_one_paste_action(home, monkeypatch):
    wp = WP({3426: (URL, GUTENBERG)}, features=frozenset({"keep_modified", "seo_meta"}))
    _publishing(monkeypatch, wp)
    rec = _approved(URL, 3426)
    store.add_action("plantastichaven.com", "old paste", "refresh", "owner", key=f"refresh-seo:{rec['id']}")
    out = R.run(ctx(), SITE, apply=True)
    r = R.load("plantastichaven.com")[0]
    assert out["seo_written"] == 1 and wp.meta == [("posts", 3426, "New title", None)]
    assert r["manual"] == [] and r["seo_meta"]["previous"] == {"title": "Old"}
    assert not store.open_actions("plantastichaven.com")                     # the paste action closed

    wp2 = WP({7: ("https://plantastichaven.com/b/", GUTENBERG)})            # no helper: the owner pastes
    _publishing(monkeypatch, wp2)
    rec2 = _approved("https://plantastichaven.com/b/", 7)
    R.run(ctx(day=DAY + timedelta(days=1)), SITE, apply=True)
    acts = store.open_actions("plantastichaven.com")
    assert [a["key"] for a in acts] == [f"refresh-seo:{rec2['id']}"] and "SEO title → New title" in acts[0]["action"]
    store.close_action(acts[0]["id"], DAY, "closed by hand")                 # the owner closes it (aeo done): never raised again
    R.run(ctx(day=DAY + timedelta(days=2)), SITE, apply=True)
    assert not store.open_actions("plantastichaven.com")


# ---------------- drafting: hold, budget, prompt, evidence asks, screening ----------------

def _search_files(home):
    f = home / "data" / "search" / "plantastichaven.com"
    f.mkdir(parents=True)
    (f / "gsc_pages_prior.csv").write_text(f"page,clicks,impressions,position\n{URL},5,700,9.0\n", encoding="utf-8")
    (f / "gsc_pages.csv").write_text(f"page,clicks,impressions,position\n{URL},0,170,21.0\n", encoding="utf-8")


def _updates(monkeypatch, held, reason=""):
    mod = types.ModuleType("aeo.modules.updates")
    mod.evaluation_hold = lambda day, *a: (held, reason)
    monkeypatch.setitem(sys.modules, "aeo.modules.updates", mod)


def test_no_drafting_while_a_core_update_is_evaluated(home, monkeypatch):
    _search_files(home)
    _updates(monkeypatch, True, "December 2026 core update rolling out; judge from 2026-12-29")
    assert R.candidates(SITE, DAY, []) == []
    d = Drafter(json_out={"ops": []})
    out = R.run(ctx(d), Site(domain="plantastichaven.com", wordpress=False), draft_new=True)
    assert out["held"].startswith("December 2026 core update") and out["drafted"] == 0 and d.calls == []
    _updates(monkeypatch, False)
    assert [c["url"] for c in R.candidates(SITE, DAY, [])] == [URL]


def test_at_most_two_engine_drafts_per_site_per_week(home):
    items = [{"source": "engine draft", "created": str(DAY - timedelta(days=d))} for d in (0, 6, 7)] + \
            [{"source": "owner request", "created": str(DAY)}]
    assert R.drafted_this_week(items, DAY) == 2


def test_the_draft_prompt_asks_for_owner_evidence_and_screens_invented_claims(home):
    content = ("<p>Philodendrons like bright, indirect light most of the day.</p><h2>How much light?</h2>"
               "<p>About 12 hours a day is plenty.</p><h3>Grow lights</h3><p>Any full-spectrum LED works.</p>")
    spec = {"why": "w", "target_queries": ["q"], "seo_title": "T", "meta_description": "D", "ops": [
        op("insert_after_heading", "How much light?", "<p>We tested 5 spots in our home and the east window won.</p>"),
        op("insert_after_heading", "Grow lights", "<p>A good lamp costs $35 at most stores.</p>"),
        op("insert_after_heading", "How much light?", "<h3>Can a philodendron live without windows?</h3><p>Yes, under 200 lux "
                                                      "for 12 hours a day.</p>")],
        "evidence_needed": [{"id": "x9", "ask": "Which window?", "kind": "experience", "anchor": "How much light?"},
                            {"id": "x8", "ask": "Photo?", "kind": "photo", "anchor": "Not a heading on the page"},
                            {"id": "x7", "ask": "Lamp?", "kind": "measurement", "anchor": "Can a philodendron live without windows?"}]}
    d = Drafter(json_out=spec)
    cand = {"url": URL, "impressions_prior": 700, "position_prior": 9.0, "impressions": 170, "position": 21.0}
    out = R.draft(ctx(d), SITE, cand, content, "2026-11-28T07:49:05")
    system = d.calls[0][0]
    for phrase in ("only this site can say", "Never write first-hand claims", "December 2026 core update", "scaled content abuse",
                   "evidence_needed", "inside the existing section"):
        assert phrase in system
    assert "evidence_needed" in d.calls[0][2]["required"]
    assert len(out["ops"]) == 1 and "200 lux" in out["ops"][0]["html"]
    assert len(out["screened"]) == 2 and "we tested" in out["screened"][0].lower() and "$35" in out["screened"][1]
    assert out["numbers_to_check"] == ["200"]
    assert [(e["id"], e["anchor"]) for e in out["evidence_needed"]] == [("e1", "How much light?"),
                                                                       ("e2", "Can a philodendron live without windows?")]
    rec = R.add("plantastichaven.com", out, DAY, "engine draft")
    assert rec["requires"]["evidence"] == ["e1", "e2"] and rec["screened"] and rec["numbers_to_check"] == ["200"]


def test_a_draft_without_usable_asks_gets_one_anchored_to_a_real_heading():
    asks = R.evidence_asks([{"id": "a", "ask": "x", "kind": "photo", "anchor": "nope"}], ["Light basics", "Watering"], "philodendron light")
    assert asks == [{"id": "e1", "kind": "experience", "anchor": "Light basics",
                     "ask": 'What have you seen yourself that answers "philodendron light"? A few sentences in your own words.'}]
    many = [{"id": str(i), "ask": f"ask {i}", "kind": "source", "anchor": "Watering"} for i in range(6)]
    assert len(R.evidence_asks(many, ["Watering"], "q")) == R.MAX_EVIDENCE


# ---------------- the two refreshes already published on plantastichaven ----------------

def test_published_refreshes_without_first_hand_material_get_one_evidence_action(home):
    legacy = []
    for rid, url, pid in (("r-3426-20261130", URL, 3426), ("r-3442-20261130", "https://plantastichaven.com/houseplants-for-air-conditioning/", 3442)):
        legacy.append({"id": rid, "site": "plantastichaven.com", "url": url, "post_id": pid, "status": "published", "created": "2026-11-30",
                       "source": "owner request (written and reviewed by Claude)", "ops": [{"op": "replace_paragraph"}],
                       "approved": {"by": "owner", "on": "2026-11-30", "via": "chat"}, "history": [],
                       "result": {"date": "2026-11-30", "status": "saved", "post_id": pid}})
    R.save("plantastichaven.com", legacy)
    c = ctx()
    assert R.evidence_followups(c, SITE) == 2 and R.evidence_followups(c, SITE) == 2       # idempotent
    items = R.load("plantastichaven.com")
    follow = [r for r in items if r.get("source") == "evidence follow-up"]
    assert len(items) == 4 and len(follow) == 2 and all(r["status"] == "drafted" and r["ops"] == [] for r in follow)
    assert follow[0]["requires"]["evidence"] == ["e1", "e2", "e3"]
    assert {r["id"]: r.get("evidence_followup") for r in items if r["id"] in R.LEGACY_EVIDENCE} == \
           {"r-3426-20261130": follow[0]["id"], "r-3442-20261130": follow[1]["id"]}
    acts = store.open_actions("plantastichaven.com")
    assert len(acts) == 1 and acts[0]["key"] == "refresh-evidence:plantastichaven.com" and acts[0]["owner"] == "owner"
    text = acts[0]["action"]
    assert text.startswith("Add your own first-hand evidence to the 2") and "no revert" in text
    assert '"How many hours of light does a philodendron need?"' in text and '"What humidity do plants need in an AC room?"' in text
    assert all(r["status"] == "published" for r in items if r["id"] in R.LEGACY_EVIDENCE)     # nothing reverted
    # waiving everything leaves nothing to publish; real evidence approves
    assert "nothing to publish" in R.decide(follow[0]["id"], "approve", DAY, note='{"fact_checked": true, "waived": "none"}')
    note = json.dumps({"fact_checked": True, "evidence": {"e1": "My Brasil sits 4 ft from an east window."}, "waived": "no meter, no lamp"})
    assert R.decide(follow[0]["id"], "approve", DAY, note=note).endswith("approved")
    assert [o["match"] for o in R.with_evidence(R.find(follow[0]["id"])[2])["ops"]] == [R.LEGACY_EVIDENCE["r-3426-20261130"][0]["anchor"]]
    for f in follow:                                                                       # settled: the action closes
        R.decide(f["id"], "reject", DAY)
    assert R.evidence_followups(c, SITE) == 0 and not store.open_actions("plantastichaven.com")


# ---------------- comparison pages: evidence-led and rare ----------------

def _answers(home, day, n=3):
    rows = [{"engine": "chatgpt", "qid": f"q{i}", "question": f"best self watering pots {i}", "monitor": "buyer",
             "created": f"{day}T07:00:00+00:00", "text": "Acme Pots is popular; Leafy Box too.",
             "citations": [{"url": "https://gardenmag.com/best-pots/", "title": ""}]} for i in range(n)]
    store.append_jsonl(store.data("answers", "plantastichaven.com", f"{day}.jsonl"), rows)
    store.write_json(store.data("audit", "plantastichaven.com.json"), {
        "plantastichaven.com/acme-pots-review": {"url": "https://plantastichaven.com/acme-pots-review/", "title": "Acme Pots review",
                                                 "modified": "2026-11-01"}})


def test_comparisons_never_say_build_alternatives_without_owner_use(home):
    from aeo.modules import comparison
    _answers(home, DAY)
    site = Site(domain="plantastichaven.com", name="PlantasticHaven", competitors=["Acme Pots", "Leafy Box"])
    out = comparison.run(ctx(engines=("chatgpt",)), site)
    lines = "\n".join(out["post"]["lines"])
    assert "build" not in lines and "alternatives" not in lines.lower()
    assert "on https://plantastichaven.com/acme-pots-review/, add what you tested, measured or photographed yourself" in lines
    saved = store.read_json(store.data("comparison", "plantastichaven.com.json"))
    assert saved["outlines"] == [] and saved["last_outline"] == ""
    assert "FAQ" not in store.get_section("plantastichaven.com", "Comparison gaps")


def test_an_outline_only_for_a_product_the_owner_used_and_once_a_month(home):
    from aeo.modules import comparison
    _answers(home, DAY)
    site = Site(domain="plantastichaven.com", name="PlantasticHaven", competitors=["Acme Pots", "Leafy Box"])
    site.comparisons_used = ["acme pots"]
    out = comparison.run(ctx(engines=("chatgpt",)), site)
    saved = store.read_json(store.data("comparison", "plantastichaven.com.json"))
    assert len(saved["outlines"]) == 1 and saved["last_outline"] == str(DAY)
    plan = saved["outlines"][0]["evidence_plan"]
    assert set(plan) == {"tested", "measured", "photographed", "competitor_better"} and plan["competitor_better"]
    assert "from your own use of Acme Pots" in out["post"]["lines"][1]
    _answers(home, DAY + timedelta(days=7))
    comparison.run(ctx(day=DAY + timedelta(days=7)), site)
    assert store.read_json(store.data("comparison", "plantastichaven.com.json"))["last_outline"] == str(DAY)   # 1 per 30 days
    assert comparison.used_by_owner("acmepots.com", ["Acme Pots"]) and not comparison.used_by_owner("Leafy Box", ["Acme Pots"])


# ---------------- SEO opportunities: map questions to pages, new pages rare, video ideas ----------------

def test_questions_map_to_the_page_that_gets_them_and_new_pages_are_rare(home):
    from aeo.modules import opportunities as O
    from aeo.searchdata import SearchData
    a = "https://x.com/philodendron-light/"
    sd = SearchData(domain="x.com", queries=[
        {"page": a, "query": "how much light does a philodendron need in winter", "clicks": 0, "impressions": 30, "position": 24.0},
        {"page": a, "query": "can a philodendron live in a room with no windows", "clicks": 0, "impressions": 25, "position": 31.0},
        {"page": a, "query": "philodendron light", "clicks": 3, "impressions": 200, "position": 2.0},
        {"page": a, "query": "how to repot a philodendron step by step", "clicks": 0, "impressions": 12, "position": 40.0},
        {"page": "https://x.com/monstera/", "query": "how often to water a snake plant in winter", "clicks": 0, "impressions": 90, "position": 34.0},
        {"page": "https://x.com/monstera/", "query": "why do snake plant leaves split", "clicks": 0, "impressions": 60, "position": 38.0}])
    audit = {"x.com/philodendron-light": {"url": a, "title": "Philodendron light requirements", "kind": "article"},
             "x.com/monstera": {"url": "https://x.com/monstera/", "title": "Monstera care", "kind": "article"}}
    items = O.find(SITE, sd, audit, {})
    q = next(i for i in items if i["type"] == "questions")
    assert q["page"] == a and len(q["queries"]) == 3 and q["action"].startswith("add a specific answer for these 3 questions to /philodendron-light/")
    assert "philodendron light" not in q["queries"]                       # already top 3: answered
    gaps = [i for i in items if i["type"] == "gap"]
    assert len(gaps) == 2 and all(g["action"].startswith("decide: a new page for") and "first-hand material" in g["action"] for g in gaps)
    kept, held, offered = O.gate_new_pages(items, {}, DAY)
    assert [i["query"] for i in kept if i["type"] == "gap"] == [gaps[0]["query"]] and held == 1 and offered
    prev = {"last_new_page": str(DAY - timedelta(days=10)), "items": [gaps[1]]}
    kept, held, offered = O.gate_new_pages(items, prev, DAY)               # inside 30 days: only the one already offered
    assert [i["query"] for i in kept if i["type"] == "gap"] == [gaps[1]["query"]] and not offered
    vids = [i for i in items if i["type"] == "video"]
    assert len(vids) == 1 and vids[0]["impact"] is None and vids[0]["action"].startswith('record a short video answering "how to repot')
    assert O.UTILITY_DOC in vids[0]["why"] and "Reported by" in vids[0]["why"] and "not confirmed by Google" in vids[0]["why"]


def test_at_most_three_video_ideas_one_per_page():
    from aeo.modules import opportunities as O
    from aeo.searchdata import SearchData
    sd = SearchData(domain="x.com", queries=[{"page": f"https://x.com/p{i % 5}/", "query": f"how to prune plant {i}", "clicks": 0,
                                              "impressions": 10 + i, "position": 12.0} for i in range(10)])
    vids = O.videos(sd, {}, set())
    assert len(vids) == 3 and len({v["page"] for v in vids}) == 3


# ---------------- llms.txt, answerability, citation hunt, Reddit ----------------

def test_llms_txt_is_labelled_for_other_engines_and_no_faq_drafts(home, monkeypatch):
    from aeo.modules import generate
    monkeypatch.setattr(generate, "read_llms", lambda site: [])
    store.write_json(store.data("audit", "plantastichaven.com.json"), {"a": {
        "url": "https://plantastichaven.com/a/", "kind": "article", "status": 200, "score": 50, "title": "A", "issues": [],
        "faq_pairs": [{"q": "q1", "a": "a1"}, {"q": "q2", "a": "a2"}]}})
    old = home / "generated" / "plantastichaven.com" / "schema" / "a.json"
    old.parent.mkdir(parents=True)
    old.write_text("{}", encoding="utf-8")
    out = generate.run(ctx(), SITE)
    assert "Google Search ignores llms.txt" in out["llms_txt_for"]
    txt = (home / "generated" / "plantastichaven.com" / "llms.txt").read_text(encoding="utf-8")
    assert "regularly updated" not in txt and "Topics: houseplant care." in txt
    assert sorted(p.name for p in old.parent.glob("*.json")) == ["organization.json"]


def test_answerability_drafts_intros_only():
    from aeo.modules import answerability
    assert set(answerability.DRAFT_SCHEMA["properties"]) == {"intro"}
    d = Drafter(json_out={"intro": "Philodendrons need bright, indirect light."})
    out = answerability.draft_for(ctx(d), SITE, URL, "how much light", "Philodendrons need bright, indirect light.")
    assert out == {"intro": "Philodendrons need bright, indirect light."} and "FAQ" not in d.calls[0][1]


def test_citation_hunt_has_no_self_post_routes_and_pitches_offer_evidence():
    from aeo.modules.citation_hunt import SPONSORED_DOC, classify, offer
    for url in ("https://www.linkedin.com/pulse/x", "https://x.substack.com/p/y", "https://www.quora.com/How-x",
                "https://medium.com/@a/b", "https://www.pinterest.com/pin/1/"):
        assert classify(url, "Best plants", SITE, [], True, False) == ("Self-post platform", "Not possible")
    assert classify("https://www.reddit.com/r/houseplants/comments/abc/x/", "x", SITE, [], True, False) == ("Reddit thread", "High")
    assert "original data or first-hand material" in offer(SITE, False) and "sponsored" not in offer(SITE, False)
    assert 'rel="sponsored"' in offer(SITE, True) and SPONSORED_DOC in offer(SITE, True)


def test_reddit_drafts_need_the_owners_own_experience(home, monkeypatch):
    from aeo.modules import reddit
    assert reddit.with_experience("Try a north window.", "plants").count("[your own experience:") == 1
    kept = "Try this.\n\n[your own experience: which plant you kept there]"
    assert reddit.with_experience(kept, "plants") == kept and reddit.needs_owner(kept)
    monkeypatch.setattr(reddit, "_token", lambda: "t")
    monkeypatch.setattr(reddit.time, "sleep", lambda s: None)
    monkeypatch.setattr(reddit, "search", lambda tok, sub, q: [{
        "permalink": "/r/houseplants/comments/abc/best_plant/", "created_utc": time.time() - 3600, "subreddit": "houseplants",
        "title": "Best plant for a dark office? Any recommend?", "score": 3, "num_comments": 1, "selftext": "North-facing."}])
    site = Site(domain="plantastichaven.com", name="PlantasticHaven", topics=["houseplant care"], subreddits=["houseplants"])
    d = Drafter(text_out="A ZZ plant copes with low light; water it every 3-4 weeks.")
    out = reddit.run(ctx(d), site)
    lines = out["post"]["lines"]
    assert "[your own experience:" in d.calls[0][0]
    assert "write your own experience where marked, then review and post by hand" in lines[1] and "paste" not in lines[1]
    assert "[your own experience:" in lines[2]


# ---------------- lost citations: stable losses only ----------------

def _hist(pattern: str, start: date, key="named"):
    """One sampled answer per character: '1' present, '0' absent, '.' not sampled that day."""
    rows = []
    for i, ch in enumerate(pattern):
        if ch != ".":
            rows.append({"qid": "q1", "engine": "chatgpt", "question": "question q1", "created": f"{start + timedelta(days=i)}T07:00:00+00:00",
                         "named": key == "named" and ch == "1", "cited": key == "cited" and ch == "1", "text": "", "citations": []})
    return rows


@pytest.mark.parametrize("pattern, lost", [
    ("10111.1.1000", True),    # present on 6 of the 7 sampled days before, then absent 3 sampled days in a row
    ("11011..00", False),      # only 2 absent days: citations vary from day to day
    ("1001010.000", False),    # present on 3 of 7 before: never a stable citation
    ("110.1.1.0000", False),   # absent 4 days in a row: alerted already on the third
])
def test_a_loss_is_alerted_only_when_it_holds(pattern, lost):
    from aeo.modules.lost_citation import detect, stable_loss, sampled_days
    rows = _hist(pattern, DAY - timedelta(days=len(pattern) - 1))
    days = sampled_days(rows, "q1", "chatgpt", "named")
    if pattern == "110.1.1.0000":
        assert stable_loss(days)["absent"] == 4             # still a stable loss; the run alerts it once (see below)
        return
    y = [r for r in rows if r["created"].startswith(str(DAY))]
    reg = {"questions": [{"id": "q1", "text": "question q1", "monitor": "buyer", "added": "2026-10-01"}]}
    flags = detect(SITE, y, [r for r in rows if r not in y], reg, [], DAY, history=rows)
    assert [f["type"] for f in flags] == (["LOST NAME"] if lost else [])
    if lost:
        assert flags[0]["since"] == str(DAY - timedelta(days=2)) and flags[0]["detail"].startswith("named on 6/7 sampled days")


def test_a_stable_loss_is_alerted_once():
    from aeo.modules.lost_citation import already_alerted
    flag = {"type": "LOST CITE", "qid": "q1", "engine": "chatgpt", "since": "2026-11-29"}
    assert not already_alerted(flag, [{"type": "LOST CITE", "qid": "q1", "engine": "chatgpt", "date": "2026-11-20"}])
    assert already_alerted(flag, [{"type": "LOST CITE", "qid": "q1", "engine": "chatgpt", "date": "2026-11-30"}])


# ---------------- question panel ----------------

def test_no_panel_proposals_without_an_answer_engine_key(home):
    from aeo.modules import panel
    out = panel.run(ctx(), SITE)
    assert out["proposals"] == 0 and out["skipped"].startswith("no answer engines configured")
    assert panel.load_registry(SITE)["run_notes"][0].endswith("the panel is left as it is")
    assert "key" not in out["skipped"]


def test_panel_drops_long_and_duplicate_proposals():
    from aeo.modules.panel import MAX_QUESTION_CHARS, usable
    cands = [{"query": "how much light does a philodendron need"}, {"query": "How much light does a philodendron need?"},
             {"query": "is a zz plant safe for cats " + "and dogs " * 15}, {"query": "what is plantastichaven"}]
    out = usable(cands, [{"text": "What is PlantasticHaven?"}])
    assert [c["query"] for c in out] == ["how much light does a philodendron need"] and MAX_QUESTION_CHARS == 120
