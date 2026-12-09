"""Morning-run speed (2026-12-09): the fix step runs sites in parallel, and the content listing is not re-read every
day while Tier A is held. Offline: nothing here reads the network."""
from __future__ import annotations

import csv
import threading
import time
from datetime import date
from types import SimpleNamespace

import pytest

from aeo import cli, llm, store
from aeo.config import Site
from aeo.modules import Ctx
from aeo.modules import fixer
from aeo.modules import refresh as R
from aeo.modules import tier_a as TA

DAY = date(2026, 12, 9)
SITE = Site(domain="micegoneguide.com", name="MiceGoneGuide", wordpress=True)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    return tmp_path


def _ctx():
    return Ctx(cfg=SimpleNamespace(fixes_for=lambda s: [], owner="owner"), day=DAY,
               drafter=llm.Drafter(log=lambda *a: None), log=lambda *a: None, deliver=False)


def test_fix_runs_sites_in_parallel_and_keeps_config_order(monkeypatch):
    assert "fix" in cli.PARALLEL_STEPS and "refresh" not in cli.PARALLEL_STEPS
    live, peak, lock = [0], [0], threading.Lock()

    def fake(ctx, site, apply=False):
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(0.05)
        with lock:
            live[0] -= 1
        return {"planned": 1, "site": site.domain}

    monkeypatch.setattr(fixer, "run", fake)
    sites = [Site(domain=f"s{i}.com", name=f"S{i}", wordpress=True) for i in range(6)]
    out = cli.run_step("fix", SimpleNamespace(log=lambda *a: None), sites, SimpleNamespace(apply=False, autopilot=False))
    assert peak[0] > 1 and list(out) == [s.domain for s in sites]
    assert all(out[s.domain]["site"] == s.domain for s in sites)


def test_parallel_sites_write_one_fix_log_with_one_header_and_every_row(home):
    rows = [{"date": str(DAY), "url": f"https://x/{i}/", "fix": "internal_links", "result": "live"} for i in range(40)]
    threads = [threading.Thread(target=fixer.write_fix_log, args=(DAY, f"s{n}.com", rows)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with store.path("reports", str(DAY), "fix-log.csv").open(encoding="utf-8", newline="") as f:
        lines = list(csv.reader(f))
    assert lines[0][:2] == ["date", "site"] and sum(1 for r in lines if r[:2] == ["date", "site"]) == 1
    assert len(lines) == 1 + 8 * 40 and all(len(r) == 7 for r in lines)


@pytest.mark.parametrize("held, last_scan, scans", [
    (True, "2026-12-01", False),    # paused: Tier A writes nothing, no listing
    (True, None, False),            # paused, never read: still none
    (False, "2026-12-08", False),   # Tier A acts, listing read yesterday: it works from the stored findings
    (False, "2026-12-01", True),    # listing 8 days old: read once a week
    (False, None, True),            # never read: read
])
def test_the_content_listing_is_read_once_a_week_for_tier_a(home, monkeypatch, held, last_scan, scans):
    store.write_json(store.data("quality", f"{SITE.domain}.json"), {"content": {"wordpress_day": last_scan}})
    called = []
    monkeypatch.setattr(TA, "enabled", lambda ctx, site: True)
    monkeypatch.setattr(TA, "held", lambda ctx, site: held)
    monkeypatch.setattr(TA, "run", lambda *a, **k: {})
    monkeypatch.setattr(R, "hold", lambda day, *a: (held, "update" if held else ""))
    from aeo import quality
    monkeypatch.setattr(quality, "scan_content", lambda site, day, sink=None: called.append(day) or {"pages": []})
    R.run(_ctx(), SITE, apply=True, draft_new=False, tier_a=True)
    assert bool(called) is scans
