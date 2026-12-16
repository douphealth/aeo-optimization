"""Bulk exact-URL coordination avoids rewalking the ledger; no network or production state."""
from datetime import date, datetime, timedelta, timezone

from aeo import coord, store

DAY = date(2026, 12, 16)
DOMAIN = "example.test"
SIBLING = coord.INDEX_ENGINE
AT = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)


def url(i):
    return f"https://{DOMAIN}/article/{i}/"


def claim(kind, i, age=0):
    return coord.Claim(SIBLING, kind, url(i), str(DAY - timedelta(days=age)))


def lease(kind, i, minutes=30):
    return {"repo": SIBLING, "kind": kind, "url": url(i), "post_id": "",
            "expires": (AT + timedelta(minutes=minutes)).isoformat()}


def instance(claims, leases, own=None):
    c = coord.Coord(today=DAY, sources={})
    c.clock = lambda: AT
    c._siblings[DOMAIN], c._leases[DOMAIN], c._status[DOMAIN] = claims, leases, {}
    if own is not None:
        c._own[DOMAIN] = {"claims": own}
    return c


def test_bulk_decisions_index_the_ledgers_once(monkeypatch):
    s, o, l, n = 1200, 400, 200, 300
    c = instance([claim("inspect", i) for i in range(s)],
                 [lease("inspect", i) for i in range(s + o, s + o + l)],
                 [{"kind": "inspect", "url": url(i), "day": str(DAY)} for i in range(s, s + o)])
    original, calls = coord.exact_key, 0

    def track(value):
        nonlocal calls
        calls += 1
        return original(value)

    monkeypatch.setattr(coord, "exact_key", track)
    result = [c.should_inspect(DOMAIN, url(i)) for i in range(s + o - 100, s + o - 100 + n)]
    assert not any(d.go for d in result)  # all 100 own completions and all 200 sibling leases
    assert calls <= s + o + l + n


def test_indexed_decisions_match_direct_scan_and_consider_expiry():
    c = instance([claim("inspect", 0), claim("indexnow", 1, 2), claim("bing", 2),
                  coord.Claim(SIBLING, "indexnow", url(4), str(DAY), False,
                              since=str(DAY - timedelta(days=5)))],
                 [lease("inspect", 3, 10), lease("inspect", 3, 20)],
                 [{"kind": "inspect", "url": url(1), "day": str(DAY)}])
    targets = [url(i) for i in range(6)] + [url(0) + "#part", url(0).rstrip("/"),
                                             url(0).replace("https:", "http:")]
    for t in (AT, AT + timedelta(minutes=21)):
        c.clock = lambda: t
        for address in targets:
            for kinds, request_kind in [(("inspect",), "inspect"), (coord.BING_FAMILY, "bing"),
                                        (("indexnow",), "indexnow")]:
                for changed in (None, DAY, DAY - timedelta(days=6)):
                    for include_self in (False, True):
                        expected = c._decide(DOMAIN, kinds, lambda row: row.url and
                                             coord.exact_key(row.url) == coord.exact_key(address),
                                             7, DAY, changed, include_self)
                        if request_kind == "inspect":
                            actual = c.should_inspect(DOMAIN, address, days=7, changed=changed,
                                                      include_self=include_self)
                        else:
                            actual = c.should_submit(DOMAIN, address, request_kind, days=7, changed=changed,
                                                     include_self=include_self)
                        assert actual == expected


def test_record_and_refreshed_feed_invalidate_lookup(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    c = instance([], [])
    assert c.should_inspect(DOMAIN, url(1)).go
    c.record(DOMAIN, "inspect", [url(1)], DAY)
    assert not c.should_inspect(DOMAIN, url(1)).go
    assert c.should_inspect(DOMAIN, url(1), include_self=False).go

    def refresh(domain):
        assert domain == DOMAIN
        c._leases[domain] = [lease("inspect", 3)]
        return [claim("inspect", 2)]

    monkeypatch.setattr(c, "_read", refresh)
    c._started -= coord.REFRESH_S + 1
    assert c.refresh(DOMAIN)
    assert not c.should_inspect(DOMAIN, url(2)).go
    assert not c.should_inspect(DOMAIN, url(3)).go
