"""Adversarial review of v21 (9b3e581..7b70c4a): each test states a defect and FAILS on 7b70c4a."""
import socket
from datetime import date

import pytest
import requests

from aeo import journal, privacy, recovery, sharedlocks, store, wp as wpmod
from aeo.config import Site

from test_v20_locks import FakeWP, Resp


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(*a, **k):
        raise OSError("network blocked in tests")
    monkeypatch.setattr(socket.socket, "connect", refuse)


def _client(fake):
    c = wpmod.WordPress("gearuptofit.com", session=fake)
    c.get("posts", 5)
    return c


def _broken_journal(tmp_path, monkeypatch):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    monkeypatch.setattr(journal, "path", lambda day=None: blocker / "j.jsonl")


# ---------------------------------------------------------------- (1) a live write sent without a durable "sent" line

def test_demand_draft_is_not_created_when_its_sent_line_cannot_be_stored(tmp_path, monkeypatch):
    """C30.B: 'the sent line is written with required=True ... the request is never sent'. demand.create_draft writes
    its own "sent" line without required=True, so the POST that creates a WordPress post still goes out; with the
    answer lost too, nothing records the draft and the next run creates a second one."""
    from aeo.modules import demand
    _broken_journal(tmp_path, monkeypatch)
    sent = []

    class W:
        domain, base = "gearuptofit.com", "https://gearuptofit.com/wp-json/wp/v2"

        class session:
            @staticmethod
            def post(*a, **k):
                sent.append(a)
                raise requests.ReadTimeout("answer lost")

        def _check(self, r):
            return r
    with pytest.raises(Exception):
        demand.create_draft(W(), "Title", "<p>x</p>", key="k")
    assert sent == [], "a post-creating request went out with no stored 'sent' line"


# ---------------------------------------------------------------- (2) a landed save judged as failed

def test_a_read_timeout_is_not_closed_as_failed_by_one_immediate_reread(monkeypatch):
    """A read timeout means WordPress got the request and may still be saving. One GET right after it that still shows
    the old copy is not proof the save did not land; journaling "failed" closes the line (journal.unfinished drops
    it) and the save lands a moment later with no open record."""
    fake = FakeWP(None)
    c = _client(fake)
    pending = []
    real_get = fake.get

    def slow_save(url, params=None, json=None, timeout=None):
        pending.append(json["content"])               # WordPress is still working on it
        raise requests.ReadTimeout("no answer in 60 s")

    def get(url, params=None, timeout=None):
        r = real_get(url, params, timeout)
        if pending:                                   # the save commits after this read
            fake.raw = pending.pop()
        return r
    monkeypatch.setattr(fake, "post", slow_save)
    monkeypatch.setattr(fake, "get", get)
    with pytest.raises(requests.ReadTimeout):
        c.save("posts", 5, "new body")
    assert fake.raw == "new body"                     # it landed
    phases = [r["phase"] for r in journal.recent("gearuptofit.com", 5)]
    assert "failed" not in phases, f"journal says {phases} while the save landed"
    assert journal.unfinished("gearuptofit.com"), "a write that may have landed must stay unfinished"


class GatewayTimeout(Resp):
    def raise_for_status(self):
        raise requests.HTTPError("504 Server Error: Gateway Timeout", response=self)


def test_a_proxy_gateway_timeout_after_the_save_is_not_failed(monkeypatch):
    """wp.ambiguous treats every HTTP error status as WordPress's own answer. A 502/504/524 comes from the proxy or
    CDN in front (Cloudflare, LiteSpeed) while PHP keeps running and commits the save; it is journaled "failed"
    (made nothing) and never re-read."""
    fake = FakeWP(None)
    c = _client(fake)
    real = fake.post

    def saved_then_504(*a, **k):
        real(*a, **k)
        return GatewayTimeout(504, {})
    monkeypatch.setattr(fake, "post", saved_then_504)
    # settled by the re-read like a read timeout (test_v21_journal): the save returns the live copy; the review's
    # draft expected HTTPError to propagate, which would make the caller treat a live change as failed
    assert c.save("posts", 5, "new body") == "new body"
    assert fake.raw == "new body"
    phases = [r["phase"] for r in journal.recent("gearuptofit.com", 5)]
    assert phases[-1] != "failed", f"journal says {phases} while the save landed"


# ---------------------------------------------------------------- op_id: different writes, one id

def test_prune_noindex_and_its_undo_have_different_op_ids():
    """C30.B: op_id covers 'what the write sets'. prune's robots write passes no extras, so noindex and the unprune
    that restores index share one op_id."""
    from aeo.modules import prune
    fake = FakeWP(None)
    c = _client(fake)
    prune._write_meta(c, "posts", 5, "_yoast_wpseo_meta-robots-noindex", "1", url="https://gearuptofit.com/p/")
    prune._write_meta(c, "posts", 5, "_yoast_wpseo_meta-robots-noindex", "0", url="https://gearuptofit.com/p/")
    ids = [r["op_id"] for r in journal.recent("gearuptofit.com", 5) if r["phase"] == "sent"]
    assert len(ids) == 2 and ids[0] != ids[1], "opposite writes share one op_id"


def test_two_different_seo_descriptions_have_different_op_ids():
    """set_seo_meta passes only the field NAMES (fields=...), so writing description A, its revert and a new text B
    all share one op_id."""
    fake = FakeWP(None)
    c = _client(fake)
    c.set_seo_meta("posts", 5, description="First text.", url="https://gearuptofit.com/p/")
    c.set_seo_meta("posts", 5, description="Second text.", url="https://gearuptofit.com/p/")
    ids = [r["op_id"] for r in journal.recent("gearuptofit.com", 5) if r["phase"] == "sent"]
    assert len(ids) == 2 and ids[0] != ids[1]


# ---------------------------------------------------------------- (C) readiness misreads

def test_readiness_counts_the_engines_own_stale_lock_as_blocking():
    """A lock this engine left (release failed: 'it expires by itself') reads 'locked by aeo ...'; enforce refuses the
    engine's own next write to the page, but readiness files it as another engine's conflict and can say ready."""
    note = {"kind": "observe", "why": f"locked by {sharedlocks.ENGINE} until 2026-12-12T09:00:00Z (content, token 7)"}
    rows = [{"phase": "sent", "token": i + 1} for i in range(25)] + [{"phase": "sent", "lock_notes": [note]}]
    r = sharedlocks.readiness(rows, "file:///x", "", current="observe")
    assert r["would_block"] == 1 and not r["ready"]


def test_readiness_in_enforce_counts_refused_writes():
    """Under enforce a refusal raises before the 'sent' line, and the 'refused' line carries no lock_notes, so doctor
    reports '0 refusals in 14 days' while writes were refused."""
    rows = [{"phase": "sent", "token": i + 1} for i in range(25)]
    rows += [{"phase": "refused", "why": "shared write lock: lock store unreachable: ConnectionError; nothing was saved"}] * 3
    r = sharedlocks.readiness(rows, "file:///x", "", current="enforce")
    assert r["would_block"] + r["conflicts"] >= 3, sharedlocks.readiness_line(r)


# ---------------------------------------------------------------- (5) recovery: a 301 for a URL that is not a 404 now

def test_recovery_never_proposes_a_301_from_bings_last_crawl_alone(tmp_path, monkeypatch):
    """CLAUDE.md: Bing crawl codes are Bing's last crawl, not the current state: re-check before reporting a URL as
    broken. Triage holds 50 + 50 such 404/500 rows per site today; recovery calls them '404' and proposes a 301."""
    monkeypatch.setattr(store, "ROOT", tmp_path)
    d, D = tmp_path / "data", "fit.example"
    (d / "triage").mkdir(parents=True)
    (d / "triage" / f"{D}.csv").write_text(
        "url,http_status,status_source,indexable,indexed,robots_blocked,soft_404,noindex,canonical,google_crawl\n"
        f"https://{D}/running/best-trail-running-shoes/,200,crawl,yes,no,,,,,\n"
        f"https://{D}/running/trail-running-shoes-guide/,404,bing-last-crawl,yes,no,,,,,\n", encoding="utf-8")
    s = d / "search" / D
    s.mkdir(parents=True)
    (s / "gsc_page_weekly_16m.csv").write_text("page,week_start,clicks,impressions,position\n"
                                               f"https://{D}/running/trail-running-shoes-guide/,2025-08-04,40,900,6\n")
    idx = {"indexed": 0, "total": 2, "pages": [{"url": f"https://{D}/running/best-trail-running-shoes/",
                                                "title": "Best Trail Running Shoes"}]}
    doc = recovery.build(Site(domain=D, name="Fit", brand_names=["Fit"]), date(2026, 12, 12), idx, commercial=set())
    row = next(r for r in doc["rows"] if "guide" in r["url"])
    assert (row.get("proposal") or {}).get("kind") != "redirect_301", row.get("proposal")


# ---------------------------------------------------------------- (3) secret scanner false negatives

HX = "9f3c2a71be04d58e" + "6a1f7c3d20b9e4f1"            # built at run time: the scanner reads the source
WPPW = " ".join(["Qm7r", "Tz2K", "pW9x", "Lc4N", "vB8s", "Hd3J"])


@pytest.mark.parametrize("line", [
    f'BING_API_KEY="{HX}"',                                         # the repo's own secret names: no \b before API
    f'AEO_LOCKS_TOKEN: "{HX}{HX}"',
    f'"client_secret": "{HX}{HX}"',
    f'GET https://ssl.bing.com/webmaster/api.svc/json/GetUrlInfo?apikey={HX}&siteUrl=x',   # unquoted value
    f'password: "{WPPW}"',                                          # app password with spaces, no "user:" before it
    f'WP_AUTH_GEARUPTOFIT_COM=admin:{WPPW.replace(" ", "")}',      # app password pasted without spaces (WP accepts)
    "x" * 20001 + f' "api_key": "{HX}"',                           # a long one-line JSON/HTML line: skipped whole
])
def test_secret_scanner_finds_real_shapes_used_here(line):
    assert privacy.scan_text(line, "t"), line[-90:]


class Polluted(Resp):
    def json(self):
        raise ValueError("Expecting value: line 1 column 1 (char 0)")   # a PHP notice printed before the JSON


def test_a_200_whose_body_cannot_be_parsed_is_not_failed(monkeypatch):
    """WordPress answered 200 (the save is in) but the body is not JSON (a plugin's PHP notice before it) or the
    chunked body broke (ChunkedEncodingError): neither is in wp.ambiguous, so the line reads "failed" (made nothing)
    with the change live."""
    fake = FakeWP(None)
    c = _client(fake)
    real = fake.post

    def saved_bad_body(*a, **k):
        real(*a, **k)
        return Polluted(200, None)
    monkeypatch.setattr(fake, "post", saved_bad_body)
    # settled by the re-read like a read timeout (test_v21_journal): the save returns the live copy; the review's
    # draft expected ValueError to propagate, which would make the caller treat a live change as failed
    assert c.save("posts", 5, "new body") == "new body"
    assert fake.raw == "new body"
    phases = [r["phase"] for r in journal.recent("gearuptofit.com", 5)]
    assert phases[-1] != "failed", f"journal says {phases} while the save landed"
