"""S3.9 (merged macro design, ACK Q5 27 Nov 2026).

Business rule: the advisory rates reading is STABLE when the five-session 2Y move is inside the configured
band (2 bp, evidence: about the 25th percentile of 5-session 2Y moves since 2020); only a move beyond the band
reads EASING or TIGHTENING. The band is configuration, not a literal.
"""
import pytest

from macro_board.cycle_evidence import driver_readings
from macro_board.operating_cycle import load_policy


def _rates(d2y_bp):
    payload = {"as_of_session": "2026-11-25", "built_at_utc": "2026-11-26T12:00:00Z", "conditions": {}, "etfs": {}}
    sources = {"bond": {"yield_curve": {"curve_move_5d_detail": {"d2y_bp": d2y_bp}, "as_of_date": "2026-11-25"}}}
    return driver_readings(payload, sources, load_policy())["rates"]["state"]


def test_band_is_configured_at_two_basis_points():
    assert load_policy()["rates_stable_band_bp"] == 2.0


@pytest.mark.parametrize("move,state", [(0.5, "STABLE"), (-1.9, "STABLE"), (2.0, "STABLE"), (-2.5, "EASING"),
                                        (3.0, "TIGHTENING"), (-17.0, "EASING")])
def test_moves_inside_the_band_are_stable(move, state):
    assert _rates(move) == state


def test_missing_move_is_missing():
    assert _rates(None) == "MISSING"
