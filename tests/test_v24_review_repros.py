"""Independent review of v24: the reviewer's repros (the "defect" ones failed on v24 before the review fixes; "clean"
ones pin what was checked). The observe-mode repros are in test_v24_review_observe.py."""
import gzip
import json
import random
import re
from datetime import datetime, timedelta, timezone

import pytest

from aeo import corpus as wpcorpus, journal, store
from aeo.config import norm_url
from aeo.discover import SitemapEntry


# ---------------------------------------------------------------- 2. rolling corpus (defect: migration spike)

def test_defect_corpus_migration_reads_most_posts_on_the_day_the_legacy_full_sync_turns_seven(tmp_path, monkeypatch):
    """A cache written before entries carried `read` counts the cache's full_sync for every entry. Deployed k days after
    that full read, the run on full_sync+7 finds every entry whose slot was not visited in between due at once: k/7 of
    the site in one run (k=6: about 6/7), the very cost v24 set out to spread."""
    from test_fixer_v6 import FakeWP, _post, _summary
    monkeypatch.setattr(store, "ROOT", tmp_path)
    n = 140
    wp = FakeWP([_post(i, f"p{i}", f"<p>Post {i}.</p>", "2026-11-01T10:00:00") for i in range(1, n + 1)])
    f0 = datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc)
    wpcorpus.sync(wp, "example.com", _summary, now=f0)                       # the last pre-v24 full read
    path = wpcorpus.cache_path("example.com")
    with gzip.open(path, "rt", encoding="utf-8") as f:
        doc = json.load(f)
    for e in doc["posts"].values():
        e.pop("read", None)                                                  # written by origin/main
    wpcorpus.save("example.com", doc)
    wpcorpus.sync(wp, "example.com", _summary, now=f0 + timedelta(days=6))  # v24 deployed 6 days later
    c = wpcorpus.sync(wp, "example.com", _summary, now=f0 + timedelta(days=7))
    assert c.stats["mode"] == "incremental"
    assert c.stats["read"] <= n // 3, f"{c.stats['read']} of {n} posts read on one day"


# ---------------------------------------------------------------- 4. Tier A sentences(): identical to origin/main

def _main_sentences(text):
    """origin/main's aeo/modules/tier_a.py sentences(), verbatim except the ABBREVIATION call."""
    from aeo.modules.fixer import ABBREVIATION, SENTENCE_END
    out, n = [], len(text)
    start = 0
    while start < n and text[start] == " ":
        start += 1
    for m in SENTENCE_END.finditer(text):
        if m.end() <= start or ABBREVIATION.search(text[:m.start()]):
            continue
        out.append((start, m.end()))
        start = m.end()
        while start < n and text[start] == " ":
            start += 1
    end = len(text.rstrip())
    if start < end:
        out.append((start, end))
    return out


def test_clean_tier_a_sentences_match_origin_main_on_random_text():
    from aeo.modules import tier_a
    import inspect
    src = inspect.getsource(tier_a.sentences)
    assert "ABBREVIATION.search(text, max(0, m.start() - 16), m.start())" in src      # the v24 form under test
    words = ["e.g.", "i.e.", "etc.", "vs.", "approx.", "incl.", "Dr.", "Mr.", "Mrs.", "No.", "St.", "fig.", "oz.",
             "lbs.", "in.", "Inc.", "Co.", "Jr.", "est.", "min.", "max.", "ca.", "cf.", "al.", "U.S.", "A.", "J.",
             "a.b", "approx", "The", "Water", "ſt.", "K.", "İ.", "Éclair.", "ñ.", "x", "big", " ", "\n",
             "!", "?", ".", "”", ")", "]", "\"", "'", "(", "“", "Zoe.", "Ab.", "1.5", "No", "\t", "…",
             "ApproX.", "INC.", "dr.", "Ms.", "mt.", "vol.", "nos.", "ft.", "lb.", "sr.", "ltd."]
    rng = random.Random(24)
    for _ in range(30000):
        parts = [rng.choice(words) for _ in range(rng.randint(1, 40))]
        sep = rng.choice([" ", "", "  "])
        text = sep.join(parts)
        if rng.random() < 0.3:
            text = " " * rng.randint(0, 3) + text
        assert tier_a.sentences(text) == _main_sentences(text), repr(text)


def test_clean_visible_first_is_an_exact_emptiness_test():
    from aeo.modules import refresh as R
    pieces = ["<p>", "</p>", "<br>", "<!-- x -->", "<script>a</script>", "<style>b</style>", "&nbsp;", "&#8203;",
              "&shy;", "&amp;", " ", "\n", " ", "​", "x", "<span class='a b'>", "</span>", "<div>", "&bogus;",
              "-", "--", "<img src=x>", " ", "<", ">", "&#x20;", "­"]
    rng = random.Random(7)
    for _ in range(20000):
        html = "".join(rng.choice(pieces) for _ in range(rng.randint(0, 12)))
        assert (R.visible(html, first=True)[0].strip() == "") == (R.visible(html)[0].strip() == ""), repr(html)


# ---------------------------------------------------------------- 5. llms.txt reuse (defect: ?lang= merged by norm_url)

def test_defect_llms_known_counts_a_lang_variant_as_200_from_its_base_pages_freshness():
    """crawler.fresh_urls is keyed by norm_url, which drops the query; llms_known then counts every sitemap address
    with that norm as a 200, so a ?lang= copy (a different page: CLAUDE.md) is answered from the base page's clean
    check and its own 404 is never asked."""
    from aeo.modules import crawler
    day = datetime(2026, 12, 16).date()
    base, lang = "https://example.com/a/", "https://example.com/a/?lang=fr"
    sitemap = {base: SitemapEntry(base, "2026-12-01"), lang: SitemapEntry(lang, "2026-12-01")}
    k = norm_url(base)
    rows = {f"{base}|Googlebot": {"status": 200}, f"{lang}|Googlebot": {"status": 404}}
    fresh = crawler.fresh_urls(sitemap, {k: str(day - timedelta(days=1))}, {k: "2026-12-01"}, rows, day, saved={})
    assert k in fresh
    known = crawler.llms_known([lang], {}, fresh, sitemap)
    assert lang not in known, f"{lang} answered {known.get(lang)} without its own fetch"


# ---------------------------------------------------------------- publish-index (defect: recovering pages lose re-checks)

def test_defect_a_recovering_page_due_for_its_rows_recheck_is_neither_checked_nor_rechecked(tmp_path, monkeypatch):
    from aeo.modules import publish_index
    from tests.test_quality_2026 import DAY, SITE, _ctx
    from tests.test_review7_C import _publish_env
    lastmod = "2026-12-01T09:00:00+00:00"
    urls = [f"https://example.com/r{i}/" for i in range(1, 101)]
    sitemap = {u: SitemapEntry(u, lastmod) for u in urls}
    _publish_env(monkeypatch, tmp_path, sitemap)
    store.write_json(store.data("publish", "example.com.json"), {
        "last_run": "2026-11-30T15:00:00+00:00", "known": {norm_url(u): lastmod for u in urls},
        "reconciled": {"date": "2026-11-01", "count": 100}, "recovering": urls, "pending": urls})
    target = urls[95]                                   # past RECOVER_PER_RUN (80): stays in the recovering queue
    old = DAY - timedelta(days=10)
    store.prepend_section("example.com", "Changelog", [f"- {old} rechecked {target}; re-check of an open row; "
                                                       "fixes: add a meta description"], keep=1500)
    store.add_action("example.com", "meta description on 1 page", "publish-to-index", "Eng", link=target,
                     evidence="x", impact=10.0, when=old, key="publish meta description", urls=[target])
    checks = []
    real = publish_index.check_url
    monkeypatch.setattr(publish_index, "check_url", lambda site, u, *a, **kw: checks.append(u) or real(site, u, *a, **kw))
    publish_index.run(_ctx(DAY), SITE)
    assert target in checks, "the open row's page was due and is checked by neither the queue nor the re-check"


# ---------------------------------------------------------------- fixer write-budget prefilter (defect: no-op jobs)

def test_defect_budget_prefilter_defers_jobs_that_need_no_request(tmp_path, monkeypatch):
    """A job whose post has nothing to change makes no WordPress request, so the write budget cannot apply to it; the
    v24 prefilter defers it before it is read, and with 3 requests a day the budget is spent most runs, so its
    "nothing to change" verdict (origin/main: recorded "skipped") never lands."""
    from aeo.modules import fixer
    from test_fixer_v12_speed import SITE, Clock, FakeWP, _ctx, _post, _setup_run
    clock = Clock()
    wp = FakeWP([_post(1, "p1", "<p>No affiliate link here.</p>")], features={"keep_modified"}, clock=clock)
    _setup_run(tmp_path, monkeypatch, wp, clock, 1)
    for n in range(3):
        journal.record("save", "example.com", "sent", required=True, url=f"https://example.com/x{n}/", req=f"{n:012x}",
                       op_id=f"op{n}", kind="posts", post_id=100 + n)
    out = fixer.run(_ctx(("affiliate_rel",)), SITE, apply=True)
    assert [r["result"] for r in out["log"]] != ["deferred"], out["log"]


def test_a_legacy_cache_deployed_the_day_after_its_full_read_is_spread_and_never_older_than_a_week(tmp_path, monkeypatch):
    """B1: entries without `read` take the latest day on or before the full read on their own slot."""
    from test_fixer_v6 import FakeWP, _post, _summary
    monkeypatch.setattr(store, "ROOT", tmp_path)
    n = 140
    wp = FakeWP([_post(i, f"p{i}", f"<p>Post {i}.</p>", "2026-11-01T10:00:00") for i in range(1, n + 1)])
    f0 = datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)
    wpcorpus.sync(wp, "example.com", _summary, now=f0)
    path = wpcorpus.cache_path("example.com")
    with gzip.open(path, "rt", encoding="utf-8") as f:
        doc = json.load(f)
    for e in doc["posts"].values():
        e.pop("read", None)
    wpcorpus.save("example.com", doc)
    last = {i: 0 for i in range(1, n + 1)}                      # day of the last real read (the full read: day 0)
    for d in range(1, 15):
        wp.calls.clear()
        c = wpcorpus.sync(wp, "example.com", _summary, now=f0 + timedelta(days=d))
        ids = [i for x in wp.calls if isinstance(x, tuple) and x[0] == "by_ids" for i in x[2]]
        assert c.stats["mode"] == "incremental" and len(ids) <= n // 3, (d, len(ids))
        for i in ids:
            last[i] = d
        assert all(d - r <= 7 for r in last.values()), d
    assert wpcorpus.legacy_read("posts:1", "") == ""
    pseudo = wpcorpus.legacy_read("posts:1", "2026-12-16T03:00:00+00:00")
    assert pseudo <= "2026-12-16" and datetime.fromisoformat(pseudo).toordinal() % 7 == wpcorpus.bucket("posts:1")
