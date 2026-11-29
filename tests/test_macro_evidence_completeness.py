"""S1.4 (merged macro design, ACK 27 Nov 2026).

Business rule: evidence completeness says which driver readings are missing or stale; it is not
permanently LIMITED. When every reading is observed it reports present (not independently verified).
"""
from macro_board.cycle_governance import governance
from macro_board.operating_cycle import load_policy


def _readings(**statuses):
    return {k: {"state": "X", "status": s} for k, s in statuses.items()}


def test_all_observed_readings_are_reported_present():
    g = governance({}, _readings(credit="OBSERVED", rates="OBSERVED"), load_policy())
    assert g["evidence_completeness"] == "PRESENT_NOT_INDEPENDENTLY_VERIFIED"
    assert g["evidence_gaps"] == {}


def test_limited_names_each_missing_or_stale_reading():
    g = governance({}, _readings(credit="OBSERVED", policy="MISSING", oil="STALE",
                                 liquidity="FRESHNESS_UNVERIFIED"), load_policy())
    assert g["evidence_completeness"] == "LIMITED"
    assert g["evidence_gaps"] == {"policy": "MISSING", "oil": "STALE", "liquidity": "FRESHNESS_UNVERIFIED"}
