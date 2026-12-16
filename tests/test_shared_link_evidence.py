"""Crawl-to-fixer request savings and safety barriers; all HTTP answers are fixtures."""
from datetime import date
from hashlib import sha256
from types import SimpleNamespace

import pytest

from aeo import http, store
from aeo.config import Site
from aeo.http import Fetched
from aeo.modules import crawler, fixer
from aeo.page_evidence import LinkEvidence

DOMAIN = "example.com"
URL = "https://example.com/target/"


def answer(url=URL, **kw):
    d = dict(url=url, status=200, final_url=url, text="<html>public body</html>",
             headers={"content-type": "text/html", "etag": '"version-1"'}, public_request=True)
    return Fetched(**(d | kw))


def positive(e, url=URL, **kw):
    defaults = dict(operation="repair_triage", public_request=True)
    return e.positive(DOMAIN, url, "Googlebot", **(defaults | kw))


def test_exact_vantage_operation_and_freshness():
    t = [20]
    e = LinkEvidence(seconds=10, clock=lambda: t[0])
    e.remember(DOMAIN, URL, "Googlebot", answer())
    assert positive(e, revision='"version-1"', fingerprint=sha256(answer().text.encode()).hexdigest())
    assert not positive(e, "https://www.example.com/target/")
    assert not positive(e, "https://example.org/target/")
    assert not positive(e, operation="pre_save")
    assert not positive(e, operation="post_save")
    assert not positive(e, public_request=False)
    assert not e.positive(DOMAIN, URL, "GPTBot", operation="repair_triage", public_request=True)
    assert not positive(e, revision='"version-2"')
    e.remember(DOMAIN, URL, "Googlebot", answer())
    assert not positive(e, fingerprint="changed-body")
    e.remember(DOMAIN, URL, "Googlebot", answer())
    t[0] = 30
    assert not positive(e)


@pytest.mark.parametrize("spec", [
    {"status": 404}, {"status": 301}, {"status": 0, "error": "failed"},
    {"headers": {"content-type": "text/html", "cf-mitigated": "challenge"}},
    {"headers": {"content-type": "text/html", "set-cookie": "private=value"}},
    {"headers": {"content-type": "text/html", "vary": "Cookie"}},
    {"headers": {"content-type": "text/html", "cache-control": "private"}},
    {"public_request": False}, {"redirects": 1}, {"final_url": "https://example.org/target/"},
])
def test_bad_or_private_observation_invalidates_prior_positive(spec):
    e = LinkEvidence()
    e.remember(DOMAIN, URL, "Googlebot", answer())
    assert positive(e)
    e.remember(DOMAIN, URL, "Googlebot", answer(**spec))
    assert not positive(e)


def test_server_age_cannot_extend_the_reuse_window():
    t = [20]
    e = LinkEvidence(seconds=30, clock=lambda: t[0])
    headers = {"content-type": "text/html", "cache-control": "max-age=5", "age": "4"}
    e.remember(DOMAIN, URL, "Googlebot", answer(headers=headers))
    assert positive(e)
    t[0] += 1
    assert not positive(e)
    e.remember(DOMAIN, URL, "Googlebot", answer(headers={**headers, "age": "300"}))
    assert not positive(e)


def test_controlled_crawl_to_fixer_request_reduction(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(crawler._Pace, "wait", lambda self: None)
    # Any accidental real fetch fails, as do tests' non-loopback network calls by conftest.
    monkeypatch.setattr(http, "_fetch", lambda *a, **k: pytest.fail("unexpected real HTTP"))
    urls = [f"https://{DOMAIN}/guide-{i}/" for i in range(80)]
    uncertain = f"https://{DOMAIN}/uncertain/"
    hrefs = [*urls, uncertain]
    site = Site(domain=DOMAIN)
    calls = []

    def fixture(url, vantage, **kwargs):
        calls.append((url, kwargs.get("head", False), kwargs.get("follow", True)))
        return answer(url) if url != uncertain else answer(url, status=0, error="timeout")

    monkeypatch.setattr(crawler, "fetch_as", fixture)
    monkeypatch.setattr(fixer, "fetch_as", fixture)
    post = {"id": 1, "link": f"https://{DOMAIN}/article/"}
    corpus = {"article": {"post": post, "links": [{"href": u, "prose": True} for u in hrefs]}}
    persisted = []
    def run(evidence):
        cache = SimpleNamespace(posts={1: post}, known=lambda _: None, last_checked=lambda _: "",
                                remember=lambda k, v: persisted.append(k))
        ctx = SimpleNamespace(day=date(2026, 12, 16), log=lambda *_: None, link_evidence=evidence)
        crawler.check_links(site, hrefs, workers=1, evidence=evidence)
        return fixer.link_pass(ctx, site, corpus, cache, (), [], sitemap=set())

    assert run(None)[:2] == ([], [])
    assert len(calls) == 163  # 81 crawl GETs, 81 fixer HEADs and one failed HEAD fallback GET
    assert len(persisted) == 80
    calls.clear()
    persisted.clear()
    jobs, info, stats = run(LinkEvidence())
    assert (jobs, info) == ([], []) and stats["crawl_reused"] == 80
    assert len(calls) == 83 and not persisted
    assert [c[1] for c in calls if c[0] == uncertain] == [False, True, False]
    before_verify = len(calls)
    fixer.check_final(site, urls[0], set())
    assert len(calls) == before_verify + 1 and calls[-1][0] != urls[0]
