"""S1.6 (merged macro design, ACK Q5 27 Nov 2026).

Business rule: an authored house view older than the configured number of US sessions is labelled
stale and can never be reported as complete or current. The limit lives in versioned config.
"""
from copy import deepcopy

from macro_board.cycle_io import digest
from macro_board.cycle_narrative import assemble, validate
from macro_board.operating_cycle import load_policy


def _author(authored_at):
    a = {"input_contract_version": "macro_research_input_v2", "authority": "ADVISORY_ONLY", "author": "TEST_FIXTURE",
         "as_of_utc": authored_at, "authored_at_utc": authored_at, "evidence_cutoff_utc": authored_at,
         "approval": {"state": "RESEARCH_DRAFT"}, "event_forecasts": [], "market_scenarios": {"partition": "NOT_ASSERTED"},
         "etf_book": []}
    content = deepcopy(a); content.pop("approval")
    a["approval"] = {"state": "ACK_APPROVED_ADVISORY", "approved_by": "ACK", "approved_at_utc": authored_at,
                     "content_sha256": digest(content)}
    return a


def _payload(session, built_at):
    return {"as_of_session": session, "built_at_utc": built_at, "cycle_assembly_utc": built_at, "conditions": {}, "etfs": {}}


def test_shipped_limit_is_two_sessions_in_config():
    assert load_policy()["authored_input_max_age_sessions"] == 2


def test_recent_authored_input_is_current():
    n = assemble(_payload("2026-11-25", "2026-11-26T12:00:00Z"), {}, {}, {}, load_policy(),
                 {"fixture": {"sha256": "a" * 64}}, _author("2026-11-24T21:30:00Z"))
    fresh = n["governance"]["authored_input_freshness"]
    assert fresh["status"] == "CURRENT" and fresh["age_sessions"] == 1
    assert n["status"] != "STALE_AUTHORED_INPUT"


def test_authored_input_older_than_the_limit_is_stale_and_never_complete():
    # Authored after the 18 Nov close; the 25 Nov build is five sessions later.
    n = assemble(_payload("2026-11-25", "2026-11-26T12:00:00Z"), {}, {}, {}, load_policy(),
                 {"fixture": {"sha256": "a" * 64}}, _author("2026-11-18T22:00:00Z"))
    fresh = n["governance"]["authored_input_freshness"]
    assert fresh["status"] == "STALE" and fresh["age_sessions"] == 5 and fresh["limit_sessions"] == 2
    assert n["status"] == "STALE_AUTHORED_INPUT"
    validate(n)


def test_no_authored_input_is_reported_not_supplied():
    n = assemble(_payload("2026-11-25", "2026-11-26T12:00:00Z"), {}, {}, {}, load_policy(), {"fixture": {"sha256": "a" * 64}})
    assert n["governance"]["authored_input_freshness"]["status"] == "NOT_SUPPLIED"
