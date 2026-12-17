"""v25 (C36.A/E): doctor, standup and dashboard say what the engine may write. No network."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from aeo import outcomes, pagestate, searchdata, store
from aeo.config import Config, Site, exact_key, norm_url
from aeo.http import Fetched
from aeo.modules import fixer
from test_fixer_v6 import DAY, NEW, OLD, FakeWP, _ctx, _post, _setup, _site_fetch
from test_links_corpus import FakeWP as LinkWP, POSTS, SITE as LSITE


def test_doctor_standup_and_dashboard_say_what_the_engine_may_write(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from aeo import churn, limits, site as sitepkg
    from aeo.modules import doctor, standup
    monkeypatch.setattr(store, "ROOT", tmp_path)
    now = datetime(2026, 12, 17, 6, tzinfo=timezone.utc)
    listing = [{"kind": "posts", "id": i, "link": f"https://example.com/p{i}/",
                "modified_gmt": "2026-12-15T10:00:00" if i < 3 else "2026-10-01T10:00:00"} for i in range(10)]
    churn.observe("example.com", listing, now=now)
    monkeypatch.setattr(limits, "free_slots", lambda d: {"free": 0, "code": "site_7d", "frees_on": "2026-12-20",
                                                         "frees_at": "2026-12-20T03:00:00+00:00"})
    s = Site(domain="example.com", name="E", wordpress=True)
    line = standup.writes_line(s)
    assert line == ("• writes: 0 write slots until 2026-12-20 (site_7d); other writers re-dated 3 of 10 posts in 7 days "
                    "(30%, 2026-12-17): over 20%, this engine's non-urgent edits wait")
    w = doctor.writes_status("example.com")
    assert w["budget"]["frees_on"] == "2026-12-20" and w["churn"]["by_others"] == 3 and w["churn"]["over"] is True
    data = sitepkg._writes([{"domain": "example.com"}], date(2026, 12, 17))
    assert data["example.com"]["churn_line"] == churn.text(churn.read("example.com"))
    assert standup.writes_line(Site(domain="other.com", name="O", wordpress=False)) == ""
