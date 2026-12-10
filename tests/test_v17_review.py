"""v17 review fixes (docs/engine-contracts.md C26): skipped handlers fall back to the owner, validate.refetch closes
only on full coverage with each example's user agent and every named flag, the autonomy split counts only engine
handlers, the bloat report never offers feed/pagination/author or a pattern matching live URLs and matches case
as Cloudflare does, and an old or superseded helper probe stops naming the root cause. No network."""
from __future__ import annotations

import sys
from datetime import date
from types import SimpleNamespace

from aeo import bloat, execution, outcomes, store
from aeo.modules import execute
from tests.test_v17 import D, P, SITE, ROOT, _add, ctx, home, page  # noqa: F401  (home is a fixture)

SX = SimpleNamespace(site=SimpleNamespace(domain="example.com", wordpress=True), day=date(2026, 12, 20))
ROW = {"id": 7, "site": "example.com", "source": "publish-to-index", "action": "restore HTTP 200 (Googlebot got 503)",
       "status": "open", "execution_since": "2026-12-01"}


# 1. the stall fallback

def test_skipped_result_goes_back_to_the_owner_after_the_stall():
    docs = {"7": {"handler": "validate.refetch", "day": "2026-12-20", "status": "skipped",
                  "summary": "1 page(s) not judged from this runner (bot wall or no answer)"}}
    f = execution.classify(dict(ROW), SX, "owner", "", docs, {})
    assert f["execution"] == execution.HUMAN and f["executor"] == "owner"
    assert "could not finish" in f["why"] and "bot wall" in f["why"]


def test_skipped_inside_the_stall_window_stays_the_engines():
    docs = {"7": {"handler": "validate.refetch", "day": "2026-12-20", "status": "skipped", "summary": "walled"}}
    f = execution.classify(dict(ROW, execution_since="2026-12-19"), SX, "owner", "", docs, {})
    assert f["execution"] in execution.AUTO


def test_expired_result_says_so_and_restarts_the_clock():
    old = {"7": {"handler": "validate.refetch", "day": "2026-12-05", "status": "done", "summary": "still wrong"}}
    f = execution.classify(dict(ROW), SX, "owner", "", old, {})          # expired 12-12, stalled by 12-20
    assert f["execution"] == execution.HUMAN and "expired" in f["why"] and "produced no result" not in f["why"]
    fresh = {"7": {"handler": "validate.refetch", "day": "2026-12-11", "status": "done", "summary": "x"}}
    sx = SimpleNamespace(site=SX.site, day=date(2026, 12, 19))          # expired 12-18: clock restarted, not stalled
    assert execution.classify(dict(ROW), sx, "owner", "", fresh, {})["execution"] in execution.AUTO


# 2. validate.refetch on crawler robots rows

def _with_examples(action, key, examples):
    r = _add(action, "crawler monitor", key=key)
    return store.update_action(r["id"], examples=examples)


def _robots_row():
    return _with_examples("remove the robots noindex/nofollow/noarchive on 5 page(s), e.g. https://a.com/a/",
                          "crawler robots_meta a.com",
                          [{"url": f"{P}/a/", "ua": "Googlebot"}, {"url": f"{P}/b/", "ua": "Googlebot"}])


def test_refetch_never_closes_a_row_on_fewer_pages_than_it_counts(home, monkeypatch):
    seen = []
    monkeypatch.setattr(execute, "fetch_as", lambda url, ua, **k: (seen.append(ua), page(200)(url))[1])
    monkeypatch.setattr(execute, "fetch", lambda url, *a, **k: (seen.append("browser"), page(200)(url))[1])
    r = _robots_row()
    out = execute.validate_refetch(ctx(), SITE, [r])
    assert out[0][4] is False and "checked 2 of 5" in out[0][2]
    assert {x["id"]: x for x in store.actions()}[r["id"]]["status"] == "open"
    assert seen and set(seen) == {"Googlebot"}                         # each example's own user agent


def test_refetch_checks_every_flag_the_row_names(home, monkeypatch):
    nofollow = '<html><head><meta name="robots" content="nofollow"></head><body>x</body></html>'
    monkeypatch.setattr(execute, "fetch_as", lambda url, ua, **k: page(200, nofollow)(url))
    r = _with_examples("remove the robots noindex/nofollow/noarchive on 1 page(s), e.g. https://a.com/a/", "k1",
                       [{"url": f"{P}/a/", "ua": "Googlebot"}])
    out = execute.validate_refetch(ctx(), SITE, [r])
    assert out[0][4] is False and "still nofollow" in out[0][2]


# 3. who closed a row

def test_expiry_dedupe_and_sweep_are_not_engine_closes():
    def c(note):
        return outcomes.closer({"status": "done", "evidence": f"x · done: {note}"})
    assert c("expired: crawler monitor has not raised it since 2026-11-01, over 3 clean runs") == "housekeeping"
    assert c("duplicate of #12 (same source, same words)") == "housekeeping"
    assert c("same finding as #4") == "housekeeping"
    assert c("not re-detected on 2026-12-09") == "unknown"
    assert c("re-tested on 2026-12-09: 200") == "engine"
    assert c("re-fetched 2026-12-10: all 2 page(s) show the claimed state (validate.refetch)") == "engine"
    assert c("prune noindexed 3 utility pages (/cart/)") == "engine"
    rows = [{"status": "done", "evidence": "x · done: expired: a"}, {"status": "done", "evidence": "x · done: re-tested on 2026-12-01: ok"},
            {"status": "done", "evidence": "x · done: done by owner via dashboard"}]
    s = outcomes.closures(rows)
    assert (s["engine"], s["owner"], s["housekeeping"], s["autonomous_rate"]) == (1, 1, 1, 0.5)


# 4. bloat

def _bloat(home, rows, sitemap=()):
    store.write_json(store.data("crawl", f"{D}.json"), {"sitemap_urls": list(sitemap)})
    p = store.data("search", D, "bing_crawl_issues.csv")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("url,http_code,issue,clicks\n" + "".join(f"{u},{c},x,0\n" for u, c in rows), encoding="utf-8")
    return {x["pattern"]: x for x in bloat.summarize(D)["patterns"]}


def test_feed_pagination_and_author_are_never_candidates(home):
    pats = _bloat(home, [(f"{P}/feed/x{i}", 404) for i in range(4)] + [(f"{P}/page/{i}9/", 404) for i in range(4)]
                  + [(f"{P}/author/gone{i}/", 404) for i in range(4)])
    for k in ("path:/feed/", "path:/page/", "path:/author/"):
        assert pats[k]["candidate"] is False, k


def test_a_pattern_matching_a_url_known_to_answer_200_is_not_a_candidate(home):
    pats = _bloat(home, [(f"{P}/tag/a/", 404), (f"{P}/tag/b/", 404), (f"{P}/tag/live/", 200)])
    assert pats["path:/tag/"]["candidate"] is False and "answer 200" in pats["path:/tag/"]["why"]


def test_matching_is_case_sensitive_like_cloudflare(home):
    pats = _bloat(home, [(f"{P}/shop/?Ref=1", 404), (f"{P}/shop/?Ref=2", 404)], sitemap=[f"{P}/x/?ref=1"])
    assert "query:Ref" in pats and pats["query:Ref"]["sitemap_overlap"] == 0
    assert pats["query:Ref"]["expression"] == 'any(http.request.uri.args.names[*] == "Ref")'


# 5. helper probe expiry

def _ih():
    infra = str(ROOT / "infra")
    if infra not in sys.path:
        sys.path.insert(0, infra)
    import install_helper
    return install_helper


def test_probe_is_dropped_when_the_helper_answers_or_after_14_days(home, monkeypatch):
    ih = _ih()
    monkeypatch.setattr(ih, "status_path", lambda d: home / f"{d}-status.json")
    ih.record_status(D, {"probe": {"day": "2026-12-10", "result": "no_snippets_run"}, "aeo_v1": "missing"}, "2026-12-10")
    assert "CODE_SNIPPETS_SAFE_MODE" in ih.record_status(D, {"aeo_v1": "missing"}, "2026-12-20")["root_cause"]
    doc = ih.record_status(D, {"aeo_v1": "missing"}, "2026-12-25")
    assert "probe" not in doc and "CODE_SNIPPETS_SAFE_MODE" not in doc["root_cause"]
    ih.record_status(D, {"probe": {"day": "2026-12-25", "result": "no_snippets_run"}}, "2026-12-25")
    doc = ih.record_status(D, {"helper_answers": True, "ping": 200}, "2026-12-26")
    assert "probe" not in doc and doc["root_cause"] == "the AEO helper answers"
