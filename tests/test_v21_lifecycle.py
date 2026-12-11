"""v21 (C30.I): an engine-run row says when the engine looks at it again (`next_attempt`)."""
from datetime import date
from types import SimpleNamespace

from aeo import execution
from tests.test_v17_review import ROW, SX


def test_a_row_without_a_current_result_is_looked_at_in_todays_run():
    f = execution.classify(dict(ROW, execution_since="2026-12-19"), SX, "owner", "", {}, {})
    assert f["execution"] in execution.AUTO and f["next_attempt"] == "2026-12-20"
    row = dict(ROW)
    execution.apply_row(row, f)
    assert row["next_attempt"] == "2026-12-20"


def test_a_skipped_result_is_tried_again_when_it_expires():
    docs = {"7": {"handler": "validate.refetch", "day": "2026-12-18", "status": "skipped", "summary": "walled"}}
    f = execution.classify(dict(ROW, execution_since="2026-12-19"), SX, "owner", "", docs, {})
    assert f["next_attempt"] == "2026-12-25"


def test_an_owner_row_has_no_engine_attempt():
    docs = {"7": {"handler": "validate.refetch", "day": "2026-12-20", "status": "done", "summary": "still wrong"}}
    f = execution.classify(dict(ROW), SX, "owner", "", docs, {})
    assert f["execution"] == execution.HUMAN and "next_attempt" not in f
    row = dict(ROW, next_attempt="2026-12-01")
    execution.apply_row(row, f)
    assert "next_attempt" not in row
