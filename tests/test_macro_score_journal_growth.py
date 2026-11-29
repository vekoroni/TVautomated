"""S1.5 (merged macro design, ACK 27 Nov 2026).

Business rule: rebuilding with unchanged inputs adds no score-journal rows. A row is added only when
the assessment itself changes (for example PENDING becomes MATURED); the time of a repeated, unchanged
assessment is not a new fact.
"""
import pandas as pd

from macro_board.cycle_io import append_records, read_records
from macro_board.cycle_scoring import score_calls, score_forward


def _forward_call():
    return {"call_id": "c1", "source_horizon": "1d", "horizon_sessions": 1, "known_at_utc": "2026-11-24T22:00:00Z",
            "direction": "BULLISH", "probability_status": "SOURCE_SCORE_NOT_PROBABILITY",
            "source_bullish_score_fraction": 0.6, "calc_version": "test"}


def test_unchanged_pending_forward_assessment_is_not_reappended(tmp_path):
    journal = tmp_path / "forward_scores.jsonl"
    bars = pd.DataFrame()
    for at in ("2026-11-24T23:00:00Z", "2026-11-24T23:30:00Z", "2026-11-25T01:00:00Z"):
        append_records(journal, score_forward([_forward_call()], bars, at), ignore_on_conflict=("assessed_at_utc",))
    rows = read_records(journal)
    assert len(rows) == 1 and rows[0]["status"] == "PENDING"
    assert rows[0]["assessed_at_utc"] == "2026-11-24T23:00:00Z"  # first assessment time kept


def test_a_changed_assessment_is_appended(tmp_path):
    journal = tmp_path / "forward_scores.jsonl"
    idx = pd.DatetimeIndex(["2026-11-25"])
    bars = pd.DataFrame({"open": [100.0], "close": [101.0]}, index=idx)
    append_records(journal, score_forward([_forward_call()], pd.DataFrame(), "2026-11-24T23:00:00Z"),
                   ignore_on_conflict=("assessed_at_utc",))
    append_records(journal, score_forward([_forward_call()], bars, "2026-11-26T01:00:00Z"),
                   ignore_on_conflict=("assessed_at_utc",))
    assert [r["status"] for r in read_records(journal)] == ["PENDING", "MATURED"]


def test_unchanged_authored_assessment_is_not_reappended(tmp_path):
    journal = tmp_path / "daily_scores.jsonl"
    call = {"call_id": "a1", "due_at_utc": "2026-12-04T21:00:00Z", "known_at_utc": "2026-11-26T08:00:00Z"}
    for at in ("2026-11-26T12:00:00Z", "2026-11-27T12:00:00Z"):
        append_records(journal, score_calls([call], [], at), ignore_on_conflict=("assessed_at_utc",))
    assert len(read_records(journal)) == 1


def test_a_real_conflict_is_still_refused(tmp_path):
    journal = tmp_path / "j.jsonl"
    append_records(journal, [{"record_id": "r", "status": "A", "assessed_at_utc": "t1"}], ignore_on_conflict=("assessed_at_utc",))
    import pytest
    with pytest.raises(ValueError, match="Conflicting"):
        append_records(journal, [{"record_id": "r", "status": "B", "assessed_at_utc": "t2"}],
                       ignore_on_conflict=("assessed_at_utc",))
