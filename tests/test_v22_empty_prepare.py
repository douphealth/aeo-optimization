"""v22 (C32.F): a prepare result that prepared nothing ("og:image proposed for 0 of 3") is no finding for the owner.
It counts as no result: the engine tries again the next day, and the stall fallback hands the row back only after
STALL_DAYS, saying that nothing was prepared."""
from datetime import date

from aeo import execution
from aeo.modules import execute
from tests.test_v17 import D, SITE, _add, home  # noqa: F401  (home is a fixture)
from tests.test_v17_review import SX

OG = {"id": 9, "site": "example.com", "source": "publish-to-index", "status": "open",
      "action": "add og:image to 3 page(s) missing it"}
LEGACY = {"handler": "prepare.og_image", "day": "2026-12-19", "status": "partial",
          "summary": "og:image proposed for 0 of 3 page(s) from the featured image; set it in the SEO plugin's field"}


def test_an_empty_partial_prepare_stays_the_engines_and_is_tried_again_the_next_day():
    for rec in (LEGACY, dict(LEGACY, summary="whatever", prepared_items=0)):
        f = execution.classify(dict(OG, execution_since="2026-12-19"), SX, "owner", "", {"9": rec}, {})
        assert f["execution"] == execution.AUTO_PREPARE, rec
        assert f["prepared"] == "" and f["next_attempt"] == "2026-12-20"


def test_an_empty_partial_prepare_goes_back_to_the_owner_after_the_stall_saying_nothing_was_prepared():
    f = execution.classify(dict(OG, execution_since="2026-12-01"), SX, "owner", "", {"9": LEGACY}, {})
    assert f["execution"] == execution.HUMAN and f["prepared"] == ""
    assert "prepared nothing" in f["why"] and "proposed for 0 of 3" in f["why"]


def test_a_partial_prepare_with_items_is_still_the_owners_decision():
    rec = dict(LEGACY, summary="og:image proposed for 2 of 3 page(s)", prepared_items=2)
    f = execution.classify(dict(OG, execution_since="2026-12-19"), SX, "owner", "", {"9": rec}, {})
    assert f["execution"] == execution.HUMAN and f["state"] == "proposed"
    assert not execution.empty_prepare(rec) and execution.empty_prepare(LEGACY)


def test_plan_rows_runs_an_empty_prepare_again_the_next_day(home):  # noqa: F811
    rid = _add("add og:image to 1 page(s) missing it", "publish-to-index", when=date(2026, 12, 9))["id"]
    execution.record(D, rid, "prepare.og_image", date(2026, 12, 9), "partial",
                     "og:image proposed for 0 of 1 page(s) from the featured image")
    want = execute.plan_rows(SITE, date(2026, 12, 10))
    assert [r["id"] for r in want.get("prepare.og_image", [])] == [rid]
    # the same day it does not run twice
    assert "prepare.og_image" not in execute.plan_rows(SITE, date(2026, 12, 9))
    # past the stall window it waits for expiry like any other result (one run a week, not one a day)
    assert "prepare.og_image" not in execute.plan_rows(SITE, date(2026, 12, 14))
