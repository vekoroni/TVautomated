"""The Lane B triage assessment (ACK approved 22 Nov 2026, Enhancements\\TRIAGE_ASSESSMENT_CRITERIA_DRAFT_20261122.md).

The pipeline supplies facts; Lane B qualifies; Codex's Evening route is one input on the row; ACK decides. Triage stays:
the chat starts from this sheet and adds judgement.

Business rules:
- Every ready Lane-A name is assessed, and the names waiting for a trigger in their own group. No name is ever dropped.
- The window is set by the median arrival (20 sessions). The long hold sets how much time to buy.
- Lane B chooses the contract from the saved quotes: usable quotes only (a zero IV is missing), liquid tiers A and B,
  and runway in this order: FULL (outlasts the long hold plus the governed buffer), then MEDIAN_ONLY (outlasts the median
  arrival plus the buffer), labelled. Among those, the highest net return at the first target. The Lab's contract is
  always shown beside it.
- States are labels: TRADEABLE_WITHIN_20, TRADEABLE_LONGER, WAITING_FOR_TRIGGER, NO_LIQUID_CONTRACT,
  ASSESSMENT_INCOMPLETE, THESIS_CLOSED.
- The order is ordered questions, no points: state, net return at the first target, entry closeness, board money, Lab
  rank. Codex's route never moves a name.
- Every price and cost is the shared valuation engine's. The premium cap is a label.
- Missing is never neutral: a missing input is named.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_triage_assessment.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_ta
Isolated: names and quotes in memory and temporary files only.
"""
from __future__ import annotations

import csv
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import multiple_matrix as mm  # noqa: E402
import triage_assessment as ta  # noqa: E402

CRITERIA = ta.load_criteria()
AS_OF = date(2026, 11, 20)


def quote(strike, expiry="270115", kind="C", bid=2.0, ask=2.1, iv=0.40, oi=500):
    return {"symbol": f"ABC{expiry}{kind}{int(strike * 1000):08d}", "bid": bid, "ask": ask, "iv": iv, "open_interest": oi}


def name(**over):
    base = {"ticker": "ABC", "side": "CALL", "group": "READY", "readiness": "READY_FOR_HUMAN_REVIEW", "event_state": "ACTIVATED",
            "thesis_id": "ABC:CALL:2026-11-20:OLM2", "ledger_id": "2026-11-23_ABC_CALL", "lab_rank": 10, "spot": 100.0, "trigger": 99.0,
            "first_target": 106.0, "full_target": 112.0, "stop": 96.0, "median_sessions": 10.0, "hold_sessions": 30.0, "as_of": AS_OF,
            "rate": 0.04, "dividend_yield": 0.0, "money_tag": "WITH", "earnings_in_hold": "", "codex_route": "HUMAN_REVIEW_LONGER_HORIZON",
            "codex_reasons": "", "premium_cap": 5.0, "inventory_state": "PUBLISHED",
            "contracts": {"CALL": [quote(100, "270219"), quote(105, "270219"), quote(105, "261218")], "PUT": [quote(95, "270219", "P")]},
            "lab_contract": {"symbol": "ABC261218C00105000", "bid": 2.0, "ask": 2.1, "iv": 0.40, "open_interest": 500}}
    base.update(over)
    return base


def test_the_runway_buffer_is_the_governed_one():
    assert ta.governed_buffer_sessions() == 8                                   # 3 monitoring + 5 exit sessions


def test_a_contract_that_outlasts_the_long_hold_is_preferred_over_a_better_paying_shorter_one():
    row = ta.assess_name(name(), CRITERIA)
    # the Dec 105 call pays more at the first target but only covers the median arrival; the Feb contracts cover the long hold
    assert row["ta_runway"] == "FULL" and row["ta_contract"].startswith("ABC270219C")
    assert row["ta_state"] == "TRADEABLE_WITHIN_20" and row["ta_contract_tier"] in ("A", "B")


def test_when_nothing_liquid_covers_the_long_hold_a_median_only_contract_is_used_and_labelled():
    row = ta.assess_name(name(contracts={"CALL": [quote(105, "261218")], "PUT": []}), CRITERIA)
    assert row["ta_runway"] == "MEDIAN_ONLY" and row["ta_contract"] == "ABC261218C00105000" and row["ta_state"] == "TRADEABLE_WITHIN_20"
    assert "MEDIAN_ONLY" in row["ta_notes"]


def test_among_contracts_of_the_same_runway_the_highest_return_at_the_first_target_is_chosen():
    row = ta.assess_name(name(), CRITERIA)
    returns = {}
    for q in (quote(100, "270219"), quote(105, "270219")):
        left = mm.years_left(date(2027, 2, 19), mm.exit_date(AS_OF, 10))
        value = mm.model_value(106.0, int(q["symbol"][-8:]) / 1000, left, 0.04, 0.0, 0.40, "C", "ABC")
        returns[q["symbol"]] = mm.exit_proceeds(value, 2.0, 2.1) / mm.entry_cost(2.1) - 1
    best = max(returns, key=returns.get)
    assert row["ta_contract"] == best
    assert float(row["ta_first_target_return_pct"]) == pytest.approx(returns[best] * 100, abs=0.06)      # the shared engine's figure
    assert float(row["ta_cost_per_contract"]) == pytest.approx(mm.entry_cost(2.1) * 100, abs=0.01)


def test_a_name_with_no_liquid_contract_stays_on_the_sheet_and_says_so():
    wide = [quote(105, "270219", bid=1.0, ask=2.0), quote(100, "270219", oi=10)]
    row = ta.assess_name(name(contracts={"CALL": wide, "PUT": []}, lab_contract=None), CRITERIA)
    assert row["ta_state"] == "NO_LIQUID_CONTRACT" and row["ticker"] == "ABC" and row["ta_contract"] == ""
    assert row["ta_best_illiquid_contract"] in {q["symbol"] for q in wide} and row["ta_liquid_contracts"] == "0"


def test_a_zero_iv_is_missing_not_a_volatility():
    row = ta.assess_name(name(contracts={"CALL": [quote(105, "270219", iv=0.0)], "PUT": []}, lab_contract=None), CRITERIA)
    assert row["ta_state"] == "NO_LIQUID_CONTRACT" and row["ta_usable_quotes"] == "0" and "IV" in row["ta_notes"]


def test_the_window_uses_the_median_arrival_and_states_are_labels():
    assert ta.assess_name(name(median_sessions=35.0, hold_sessions=60.0), CRITERIA)["ta_state"] == "TRADEABLE_LONGER"
    waiting = ta.assess_name(name(group="WAITING", readiness="WAIT_TRIGGER", event_state="DETECTED"), CRITERIA)
    assert waiting["ta_state"] == "WAITING_FOR_TRIGGER" and waiting["ta_contract"]                 # still assessed and priced
    closed = ta.assess_name(name(readiness="CLOSED_INVALIDATED"), CRITERIA)
    assert closed["ta_state"] == "THESIS_CLOSED" and closed["ticker"] == "ABC"
    for field, reason in (("first_target", "NO_FIRST_TARGET"), ("median_sessions", "NO_MEDIAN_ARRIVAL"), ("spot", "NO_SPOT")):
        row = ta.assess_name(name(**{field: None}), CRITERIA)
        assert row["ta_state"] == "ASSESSMENT_INCOMPLETE" and reason in row["ta_notes"], field
    assert ta.assess_name(name(side="UNRESOLVED"), CRITERIA)["ta_state"] == "ASSESSMENT_INCOMPLETE"


def test_the_labs_contract_is_always_shown_beside_lane_bs_choice():
    row = ta.assess_name(name(), CRITERIA)
    assert row["ta_lab_contract"] == "ABC261218C00105000" and row["ta_lab_contract_runway"] == "MEDIAN_ONLY"
    assert row["ta_lab_contract_tier"] in ("A", "B") and row["ta_lab_contract_return_pct"] != ""
    assert row["ta_contract_is_labs"] == "N"


def test_the_what_ifs_are_priced_on_the_assessment_contract():
    row = ta.assess_name(name(), CRITERIA)
    ret = lambda key: float(row[key])                                              # noqa: E731
    assert ret("ta_first_target_return_pct") > ret("ta_half_move_return_pct") > ret("ta_stall_return_pct") > ret("ta_stop_return_pct")
    assert ret("ta_first_target_return_pct") > ret("ta_late_return_pct") and ret("ta_first_target_return_pct") > ret("ta_iv_down_return_pct")
    assert ret("ta_full_target_return_pct") > ret("ta_first_target_return_pct")
    assert "SD" in row["ta_needs_2x"] or row["ta_needs_2x"] == "not reached in the grid"


def test_the_premium_cap_and_the_codex_route_are_labels_and_never_change_the_state():
    costly = ta.assess_name(name(premium_cap=1.0), CRITERIA)
    assert costly["ta_state"] == "TRADEABLE_WITHIN_20" and costly["ta_over_cap"] == "Y"
    for route in ("EVENING_QUALIFIED", "CONTRACT_UNSUITABLE", "ASSESSMENT_INCOMPLETE", ""):
        row = ta.assess_name(name(codex_route=route), CRITERIA)
        assert row["ta_state"] == "TRADEABLE_WITHIN_20" and row["codex_route"] == route


def test_without_the_quote_inventory_only_the_labs_contract_is_assessed_and_the_row_says_so():
    row = ta.assess_name(name(contracts={"CALL": [], "PUT": []}, inventory_state="NOT_PUBLISHED"), CRITERIA)
    assert row["ta_contract"] == "ABC261218C00105000" and row["ta_contract_is_labs"] == "Y"
    assert "inventory" in row["ta_notes"].lower()


def test_the_order_is_state_then_return_then_entry_then_money_then_lab_rank_and_nothing_is_dropped():
    rows = [ta.assess_name(name(ticker="LONG", median_sessions=40.0, hold_sessions=60.0, lab_rank=1), CRITERIA),
            ta.assess_name(name(ticker="LOWR", first_target=102.0, full_target=104.0, lab_rank=2), CRITERIA),
            ta.assess_name(name(ticker="HIGH", lab_rank=3, codex_route="CONTRACT_UNSUITABLE"), CRITERIA),
            ta.assess_name(name(ticker="SHUT", readiness="CLOSED_INVALIDATED", lab_rank=4), CRITERIA),
            ta.assess_name(name(ticker="NONE", contracts={"CALL": [], "PUT": []}, lab_contract=None, lab_rank=5), CRITERIA),
            ta.assess_name(name(ticker="WAIT", group="WAITING", readiness="WAIT_TRIGGER", lab_rank=6), CRITERIA)]
    ordered = ta.put_in_order(rows, CRITERIA)
    assert [r["ticker"] for r in ordered] == ["HIGH", "LOWR", "LONG", "WAIT", "NONE", "SHUT"]
    assert [r["ta_order"] for r in ordered] == ["1", "2", "3", "4", "5", "6"] and len(ordered) == len(rows)


def test_ties_fall_to_entry_closeness_then_money_then_lab_rank():
    same = dict(first_target=106.0)
    rows = [ta.assess_name(name(ticker="RANK9", lab_rank=9, **same), CRITERIA), ta.assess_name(name(ticker="RANK2", lab_rank=2, **same), CRITERIA),
            ta.assess_name(name(ticker="AGNST", lab_rank=1, money_tag="AGAINST", **same), CRITERIA),
            ta.assess_name(name(ticker="FAR", lab_rank=1, event_state="DETECTED", trigger=104.0, **same), CRITERIA)]
    assert [r["ticker"] for r in ta.put_in_order(rows, CRITERIA)] == ["RANK2", "RANK9", "AGNST", "FAR"]


def test_the_sheet_is_written_as_one_table_and_one_page(tmp_path):
    rows = ta.put_in_order([ta.assess_name(name(), CRITERIA), ta.assess_name(name(ticker="XYZ", readiness="CLOSED_INVALIDATED"), CRITERIA)], CRITERIA)
    table, page = ta.write(rows, tmp_path, "2026-11-23", {"run_id": "R1", "lab_revision": "rev", "inventory_state": "PUBLISHED"})
    saved = list(csv.DictReader(table.open(encoding="utf-8")))
    assert table.name == "triage_assessment_2026-11-23.csv" and [r["ticker"] for r in saved] == ["ABC", "XYZ"] and list(saved[0]) == ta.TA_COLUMNS
    text = page.read_text(encoding="utf-8")
    assert "TRADEABLE_WITHIN_20 1" in text and "THESIS_CLOSED 1" in text and "First target (median arrival)" in text and "Full target (original Lab)" in text and "15:50" not in text
    assert "not a probability" in text and "never removes a name" in text


# ---------------------------------------------------------------- closing the receiver gaps against Codex's contracts (22 Nov 2026)
# Enhancements\EVENING_TARGET_INVENTORY_CONTRACT_20261122.json: evening_target_roles_v1 and contract_comparison_inventory_v1.
import gzip
import json


def normalised(strike, expiry="270219", kind="C", bid=2.0, ask=2.1, iv=0.40, oi=500.0, quote_state="SAVED_TWO_SIDED_REFERENCE", iv_state="AVAILABLE_SAVED_VALUE"):
    """A quote as contract_comparison_inventory_v1 publishes it."""
    return {"symbol": f"ABC{expiry}{kind}{int(strike * 1000):08d}", "right": "CALL" if kind == "C" else "PUT", "strike": float(strike),
            "expiry": f"20{expiry[:2]}-{expiry[2:4]}-{expiry[4:]}", "dte": 91.0, "bid": bid, "ask": ask, "iv": iv, "delta": None, "mid": None,
            "spread_pct": None, "open_interest": oi, "volume": 10.0, "quote_timestamp_utc": "2026-11-20T21:00:00+00:00", "gate_failed": None,
            "schema": "contract_comparison_inventory_v1", "iv_state": iv_state, "quote_state": quote_state,
            "gate_evidence_state": "NOT_RECORDED_IN_SAVED_SCOPE", "raw_observation": {"option_symbol": "x", "iv": 0.0}}


def test_a_normalised_quote_is_usable_only_when_its_own_states_say_so():
    good, no_iv = normalised(105), normalised(100, iv=None, iv_state="UNAVAILABLE")
    no_bid = normalised(110, bid=0.0, quote_state="NO_OBSERVED_EXECUTABLE_BID")
    conflict = normalised(95, quote_state="INVALID_OR_IDENTITY_CONFLICT")
    row = ta.assess_name(name(contracts={"CALL": [good, no_iv, no_bid, conflict], "PUT": []}, lab_contract=None), CRITERIA)
    assert row["ta_usable_quotes"] == "1" and row["ta_contract"] == good["symbol"]
    assert "IV unavailable" in row["ta_notes"] and "identity conflict" in row["ta_notes"]
    only_bad = ta.assess_name(name(contracts={"CALL": [no_iv, no_bid], "PUT": []}, lab_contract=None), CRITERIA)
    assert only_bad["ta_state"] == "NO_LIQUID_CONTRACT" and only_bad["ta_usable_quotes"] == "0"       # a missing gate result is not an acceptance


def test_the_gzip_inventory_is_read_and_the_earlier_raw_file_still_is(tmp_path):
    record = {"ticker": "ABC", "session": "2026-11-20", "schema": "contract_comparison_inventory_v1",
              "available_contracts_both_sides": {"CALL": {"state": "AVAILABLE", "truncated": False, "contracts": [normalised(105)]},
                                                 "PUT": {"state": "NOT_PRESENT_IN_SAVED_SESSION_SCOPE", "truncated": False, "contracts": []}}}
    packed = tmp_path / "contract_comparison_inventory_20261120.jsonl.gz"
    with gzip.open(packed, "wt", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")
    found, schema = ta.read_inventory(packed, {"ABC"})
    assert schema == "contract_comparison_inventory_v1" and [c["symbol"] for c in found["ABC"]["CALL"]] == ["ABC270219C00105000"] and found["ABC"]["PUT"] == []
    raw = tmp_path / "available_contracts_both_sides_x.jsonl"
    raw.write_text(json.dumps({"ticker": "ABC", "available_contracts_both_sides": {"CALL": {"contracts": [{"option_symbol": "ABC270219C00105000", "bid": 2.0,
                   "ask": 2.1, "iv": 0.4, "open_interest": 500}]}, "PUT": {"contracts": []}}}) + "\n", encoding="utf-8")
    found, schema = ta.read_inventory(raw, {"ABC"})
    assert schema == "RAW_SAVED_OBSERVATIONS" and found["ABC"]["CALL"][0]["option_symbol"] == "ABC270219C00105000"


def test_the_full_target_figure_is_labelled_as_lane_bs_assumption_not_the_cards():
    row = ta.assess_name(name(), CRITERIA)
    assert row["ta_full_target_return_pct"] != ""
    assert "Lane B assumption" in row["ta_full_target_basis"] and "no arrival clock" in row["ta_full_target_basis"] and "30 sessions" in row["ta_full_target_basis"]
    assert ta.assess_name(name(full_target=None), CRITERIA)["ta_full_target_basis"] == ""


def test_a_target_the_card_marks_missing_or_invalid_is_not_priced():
    row = ta.assess_name(name(first_target=None, first_target_state="UNASSESSED_MISSING_OR_INVALID"), CRITERIA)
    assert row["ta_state"] == "ASSESSMENT_INCOMPLETE" and "UNASSESSED_MISSING_OR_INVALID" in row["ta_notes"] and row["first_target"] == ""


def test_the_canonical_target_roles_are_used_before_the_old_fields(tmp_path):
    folder = tmp_path / "lab_2026-11-23"
    folder.mkdir()
    def lab(ticker, first, first_state, column_value):
        body = {"targets": {"first_target": {"price": first, "state": first_state, "label": "First target (median arrival)"},
                            "full_target": {"price": 112.0, "state": "AVAILABLE", "label": "Full target (original Lab)"}}}
        return {"ticker": ticker, "trade_lane": "A", "thesis__readiness": "READY_FOR_HUMAN_REVIEW", "direction": "CALL", "lb_ledger_id": f"2026-11-23_{ticker}_CALL",
                "lab_rank": "1", "signal_price": "100", "thesis_trigger_level": "99", "anticipated_level_q50": column_value, "anticipated_level": "112",
                "invalidation_price": "96", "anticipated_sessions_q50": "10", "planned_hold_sessions": "30", "contract_calendar_dte_reference_date": "2026-11-20",
                "valuation_rate_annual": "0.04", "valuation_dividend_yield_annual": "0", "contract_symbol": f"{ticker}270219C00105000", "contract_bid": "2.0",
                "contract_ask": "2.1", "contract_iv": "0.4", "contract_oi": "500", "evening_assessment_route": "EVENING_QUALIFIED",
                "evening_assessment_json": json.dumps(body)}
    rows = [lab("AAA", 106.0, "AVAILABLE", "-1"), lab("BBB", None, "UNASSESSED_MISSING_OR_INVALID", "-1")]
    with (folder / "handoff.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (folder / "receipt.json").write_text(json.dumps({"run_id": "R1", "lab_revision": "rev"}), encoding="utf-8")
    out, facts = ta.build(folder, "2026-11-23", CRITERIA, runs_dir=tmp_path, price_db=None)      # isolated: no price store
    by = {r["ticker"]: r for r in out}
    assert by["AAA"]["first_target"] == "106" and by["AAA"]["ta_state"] == "TRADEABLE_WITHIN_20" and by["AAA"]["target_basis"] == "evening_target_roles_v1"
    assert by["BBB"]["ta_state"] == "ASSESSMENT_INCOMPLETE" and by["BBB"]["first_target"] == ""          # the -1 sentinel is never priced
    assert facts["inventory_state"] == "NOT_PUBLISHED"


# ---------------------------------------------------------------- the triage queue (ACK 25 Nov 2026)
# Enhancements\LANEB_TRIAGE_QUEUE_DESIGN_20261125.md Q1-Q3, Q5. The chat triage is filled from the assessment's order, not from
# the first 120 names by Lab rank. The queue is ta_order cut into sections: it adds no order and removes no name.

QUEUE = {"sections": {"TRADEABLE": ["TRADEABLE_WITHIN_20", "TRADEABLE_LONGER"], "WAITING": ["WAITING_FOR_TRIGGER"]},
         "triage": {"TRADEABLE": "FULL", "WAITING": "TRIGGER_WATCH"}, "max_names": 180, "batch_size": 30}


def assessed(ticker, state, order, **over):
    row = {"ticker": ticker, "side": "CALL", "ledger_id": f"2026-11-25_{ticker}_CALL", "ta_state": state, "ta_order": str(order),
           "ta_notes": "", "ta_contract": "", "ta_first_target_return_pct": "", "ta_entry": "", "lab_rank": "500", "lab_batch": "17",
           "ta_inventory": "PUBLISHED", "ta_liquid_contracts": "0"}
    row.update(over)
    return row


def queue_of(rows, **settings):
    return ta.build_queue(rows, dict(CRITERIA, queue=dict(QUEUE, **settings)))


def test_every_tradeable_name_is_queued_whatever_its_lab_rank_or_lab_batch():
    q = queue_of([assessed("FAR", "TRADEABLE_WITHIN_20", 1, lab_rank="2400", lab_batch="80"), assessed("LONG", "TRADEABLE_LONGER", 2)])
    assert [(r["ticker"], r["queue_section"], r["queue_batch"]) for r in q] == [("FAR", "TRADEABLE", "1"), ("LONG", "TRADEABLE", "1")]
    assert q[0]["lab_rank"] == "2400" and q[0]["lab_batch"] == "80"                       # where the Lab put it stays on the row


def test_a_name_with_no_liquid_contract_is_not_queued_stays_in_the_file_and_says_why():
    q = queue_of([assessed("GOOD", "TRADEABLE_WITHIN_20", 1), assessed("THIN", "NO_LIQUID_CONTRACT", 2),
                  assessed("HALF", "ASSESSMENT_INCOMPLETE", 3), assessed("SHUT", "THESIS_CLOSED", 4)])
    by = {r["ticker"]: r for r in q}
    assert len(q) == 4                                                                   # nothing is removed
    for ticker in ("THIN", "HALF", "SHUT"):
        assert by[ticker]["queue_section"] == "NOT_QUEUED" and by[ticker]["queue_batch"] == "" and by[ticker]["queue_order"] == ""
    assert "no liquid contract" in by["THIN"]["queue_reason"] and "closed" in by["SHUT"]["queue_reason"]
    assert "incomplete" in by["HALF"]["queue_reason"]


def test_the_queue_order_is_the_assessments_order_and_adds_none_of_its_own():
    rows = [assessed("W2", "WAITING_FOR_TRIGGER", 5), assessed("T2", "TRADEABLE_LONGER", 3), assessed("T1", "TRADEABLE_WITHIN_20", 1),
            assessed("W1", "WAITING_FOR_TRIGGER", 4), assessed("X", "NO_LIQUID_CONTRACT", 6)]
    q = queue_of(rows)
    queued = [r for r in q if r["queue_section"] != "NOT_QUEUED"]
    assert [r["ticker"] for r in queued] == ["T1", "T2", "W1", "W2"] and [r["queue_order"] for r in queued] == ["1", "2", "3", "4"]
    assert [r["ta_order"] for r in q] == ["1", "3", "4", "5", "6"]                         # the file is in the assessment's order throughout


def test_a_waiting_name_is_queued_as_a_trigger_watch_and_is_not_asked_for_a_live_quote():
    q = queue_of([assessed("T1", "TRADEABLE_WITHIN_20", 1), assessed("W1", "WAITING_FOR_TRIGGER", 2)])
    by = {r["ticker"]: r for r in q}
    assert by["T1"]["queue_triage"] == "FULL" and by["W1"]["queue_section"] == "WAITING" and by["W1"]["queue_triage"] == "TRIGGER_WATCH"
    assert "no live contract quote" in by["W1"]["queue_reason"]


def test_batches_are_cut_inside_a_section_so_a_chat_never_mixes_the_two_kinds_of_triage():
    rows = [assessed(f"T{i}", "TRADEABLE_WITHIN_20", i) for i in range(1, 4)] + [assessed(f"W{i}", "WAITING_FOR_TRIGGER", 10 + i) for i in range(1, 4)]
    q = queue_of(rows, batch_size=2)
    assert [(r["ticker"], r["queue_batch"]) for r in q] == [("T1", "1"), ("T2", "1"), ("T3", "2"), ("W1", "3"), ("W2", "3"), ("W3", "4")]


def test_the_ceiling_limits_the_waiting_section_only_and_never_drops_a_tradeable_name():
    rows = [assessed(f"T{i}", "TRADEABLE_WITHIN_20", i) for i in range(1, 6)] + [assessed(f"W{i}", "WAITING_FOR_TRIGGER", 10 + i) for i in range(1, 6)]
    q = queue_of(rows, max_names=3)
    by = {r["ticker"]: r for r in q}
    assert all(by[f"T{i}"]["queue_section"] == "TRADEABLE" for i in range(1, 6))             # five tradeable names, ceiling three: all five stay
    assert all(by[f"W{i}"]["queue_section"] == "NOT_QUEUED" and "ceiling" in by[f"W{i}"]["queue_reason"] for i in range(1, 6))
    q = queue_of(rows, max_names=7)
    assert [r["ticker"] for r in q if r["queue_section"] == "WAITING"] == ["W1", "W2"]      # the first waiting names in the assessment's order


def test_without_the_quote_inventory_the_queue_says_alternatives_were_not_checked(tmp_path):
    rows = [assessed("GOOD", "TRADEABLE_WITHIN_20", 1, ta_inventory="NOT_PUBLISHED"), assessed("THIN", "NO_LIQUID_CONTRACT", 2, ta_inventory="NOT_PUBLISHED")]
    q = queue_of(rows)
    assert "alternatives were not checked" in {r["ticker"]: r for r in q}["THIN"]["queue_reason"]
    table, page = ta.write_queue(q, tmp_path, "2026-11-25", {"inventory_state": "NOT_PUBLISHED", "run_id": "R1", "lab_revision": "rev"},
                                 dict(CRITERIA, queue=QUEUE))
    text = page.read_text(encoding="utf-8")
    assert "inventory NOT_PUBLISHED" in text and "alternatives were not checked" in text
    assert table.name == "triage_queue_2026-11-25.csv" and list(csv.DictReader(table.open(encoding="utf-8")))[0]["ticker"] == "GOOD"


def test_the_queue_page_counts_each_section_and_says_no_name_is_removed(tmp_path):
    q = queue_of([assessed("T1", "TRADEABLE_WITHIN_20", 1), assessed("W1", "WAITING_FOR_TRIGGER", 2), assessed("X", "NO_LIQUID_CONTRACT", 3)])
    _, page = ta.write_queue(q, tmp_path, "2026-11-25", {"inventory_state": "PUBLISHED", "run_id": "R1", "lab_revision": "rev"}, dict(CRITERIA, queue=QUEUE))
    text = page.read_text(encoding="utf-8")
    assert "TRADEABLE 1" in text and "WAITING 1" in text and "NOT_QUEUED 1" in text
    assert "No name is removed" in text and "not permission to enter" in text


def test_the_queue_settings_live_in_the_criteria_file():
    assert CRITERIA["queue"]["max_names"] == 180 and CRITERIA["queue"]["batch_size"] == 30
    assert CRITERIA["queue"]["sections"]["TRADEABLE"] == ["TRADEABLE_WITHIN_20", "TRADEABLE_LONGER"]


# ---------------------------------------------------------------- what the quote inventory does and does not cover (ACK 25 Nov 2026)
# Codex evening_quote_inventory_delivery_contract_v1: a ticker with no source record, or a truncated side, means alternatives
# were not (all) observed. That is never read as "no liquid contract exists". The state and the order do not change; the row
# and the queue say what was and was not observed.

def scoped(record="RECORDED", state="AVAILABLE", truncated=False, calls=None):
    return {"CALL": calls if calls is not None else [], "PUT": [],
            "scope": {"record": record, "CALL": {"state": state, "truncated": truncated}, "PUT": {"state": "AVAILABLE", "truncated": False}}}


ILLIQUID_LAB = {"symbol": "ABC261218C00105000", "bid": 0.0, "ask": 2.1, "iv": 0.40, "open_interest": 0}


def test_the_reader_keeps_what_the_inventory_says_about_each_record_and_side(tmp_path):
    records = [{"ticker": "ABC", "schema": "contract_comparison_inventory_v1",
                "available_contracts_both_sides": {"CALL": {"state": "AVAILABLE", "truncated": True, "contracts": [normalised(105)]},
                                                   "PUT": {"state": "AVAILABLE", "truncated": False, "contracts": []}}},
               {"ticker": "GONE", "schema": "contract_comparison_inventory_v1", "inventory_state": "MISSING_SOURCE_RECORD_NOT_NO_DATA",
                "available_contracts_both_sides": {"CALL": {"state": "NOT_RECORDED_IN_OPTIONS_SOURCE", "contracts": []},
                                                   "PUT": {"state": "NOT_RECORDED_IN_OPTIONS_SOURCE", "contracts": []}}}]
    packed = tmp_path / "contract_comparison_inventory_R1.jsonl.gz"
    with gzip.open(packed, "wt", encoding="utf-8") as handle:
        handle.write("\n".join(json.dumps(r) for r in records) + "\n")
    found, _ = ta.read_inventory(packed, {"ABC", "GONE"})
    assert found["ABC"]["scope"] == {"record": "RECORDED", "CALL": {"state": "AVAILABLE", "truncated": True}, "PUT": {"state": "AVAILABLE", "truncated": False}}
    assert found["GONE"]["scope"]["record"] == "MISSING_SOURCE_RECORD_NOT_NO_DATA" and found["GONE"]["CALL"] == []
    assert [c["symbol"] for c in found["ABC"]["CALL"]] == ["ABC270219C00105000"]          # the quotes are still passed through as published


def test_a_name_with_no_source_record_says_alternatives_were_not_observed_not_that_none_exist():
    row = ta.assess_name(name(contracts=scoped(record="MISSING_SOURCE_RECORD_NOT_NO_DATA", state="NOT_RECORDED_IN_OPTIONS_SOURCE"),
                              lab_contract=ILLIQUID_LAB), CRITERIA)
    assert row["ta_state"] == "NO_LIQUID_CONTRACT" and row["ta_inventory_scope"] == "SOURCE_RECORD_MISSING"
    assert "alternatives were not observed" in row["ta_notes"] and "not the same as none existing" in row["ta_notes"]


def test_a_truncated_side_says_not_every_contract_was_recorded():
    row = ta.assess_name(name(contracts=scoped(truncated=True), lab_contract=ILLIQUID_LAB), CRITERIA)
    assert row["ta_state"] == "NO_LIQUID_CONTRACT" and row["ta_inventory_scope"] == "SIDE_TRUNCATED"
    assert "truncated" in row["ta_notes"] and "not every contract was recorded" in row["ta_notes"]
    good = ta.assess_name(name(contracts=scoped(truncated=True, calls=[quote(100, "270219"), quote(105, "270219")])), CRITERIA)
    assert good["ta_state"].startswith("TRADEABLE") and good["ta_inventory_scope"] == "SIDE_TRUNCATED"     # still said when a contract was found


def test_a_fully_recorded_side_is_labelled_as_recorded_and_no_inventory_as_not_published():
    full = ta.assess_name(name(contracts=scoped(calls=[quote(100, "270219")])), CRITERIA)
    assert full["ta_inventory_scope"] == "AS_RECORDED" and "truncated" not in full["ta_notes"]
    none = ta.assess_name(name(contracts={"CALL": [], "PUT": []}, inventory_state="NOT_PUBLISHED"), CRITERIA)
    assert none["ta_inventory_scope"] == "NOT_PUBLISHED"
    absent = ta.assess_name(name(contracts={"CALL": [], "PUT": []}, lab_contract=ILLIQUID_LAB), CRITERIA)      # published, but this ticker is not in the file
    assert absent["ta_inventory_scope"] == "NOT_IN_INVENTORY" and "alternatives were not observed" in absent["ta_notes"]


def test_the_scope_is_a_label_it_never_changes_the_state_the_contract_or_the_order():
    plain = ta.assess_name(name(contracts={"CALL": [quote(100, "270219"), quote(105, "270219")], "PUT": [],
                                           "scope": {"record": "RECORDED", "CALL": {"state": "AVAILABLE", "truncated": False}, "PUT": {"state": "AVAILABLE", "truncated": False}}}), CRITERIA)
    cut = ta.assess_name(name(contracts=scoped(truncated=True, calls=[quote(100, "270219"), quote(105, "270219")])), CRITERIA)
    for column in ("ta_state", "ta_contract", "ta_first_target_return_pct", "ta_liquid_contracts", "ta_runway"):
        assert plain[column] == cut[column]


def test_the_queue_says_not_observed_or_truncated_instead_of_no_liquid_contract():
    q = queue_of([assessed("GOOD", "TRADEABLE_WITHIN_20", 1), assessed("GONE", "NO_LIQUID_CONTRACT", 2, ta_inventory_scope="SOURCE_RECORD_MISSING"),
                  assessed("CUT", "NO_LIQUID_CONTRACT", 3, ta_inventory_scope="SIDE_TRUNCATED"),
                  assessed("THIN", "NO_LIQUID_CONTRACT", 4, ta_inventory_scope="AS_RECORDED")])
    by = {r["ticker"]: r for r in q}
    assert all(by[t]["queue_section"] == "NOT_QUEUED" for t in ("GONE", "CUT", "THIN"))                       # the label changes, the place does not
    assert "alternatives were not observed" in by["GONE"]["queue_reason"] and "not established" in by["GONE"]["queue_reason"]
    assert "truncated" in by["CUT"]["queue_reason"] and "not established" in by["CUT"]["queue_reason"]
    assert by["THIN"]["queue_reason"] == "no liquid contract on the thesis side in the saved quotes"
    assert by["GONE"]["ta_inventory_scope"] == "SOURCE_RECORD_MISSING"


def test_the_queue_page_counts_the_names_whose_no_liquid_contract_is_not_established(tmp_path):
    q = queue_of([assessed("GONE", "NO_LIQUID_CONTRACT", 1, ta_inventory_scope="SOURCE_RECORD_MISSING"),
                  assessed("CUT", "NO_LIQUID_CONTRACT", 2, ta_inventory_scope="SIDE_TRUNCATED"),
                  assessed("THIN", "NO_LIQUID_CONTRACT", 3, ta_inventory_scope="AS_RECORDED")])
    _, page = ta.write_queue(q, tmp_path, "2026-11-25", {"inventory_state": "PUBLISHED", "run_id": "R1", "lab_revision": "rev"}, dict(CRITERIA, queue=QUEUE))
    text = page.read_text(encoding="utf-8")
    assert "not established for 2 of the 3" in text and "GONE" in text and "CUT" in text


# ---------------------------------------------------------------- contradiction reads (ACK 28 Nov 2026, R-D1)
# The assessment computes the reads for every name; they are labels only and never change the order, state or contract.

def _pinned_store(path, ticker):
    import sqlite3
    from datetime import timedelta
    con = sqlite3.connect(path)
    con.execute("create table ohlcv_daily (ticker text, trading_date text, high real, low real, close real, volume real)")
    day, rows = date(2025, 9, 1), []
    for i in range(320):
        rng, vol = (0.003 if i >= 315 else 0.03 * (1.4 if i % 11 == 0 else 1.0)), (20e6 if i == 314 else 1e6 * (1.6 if i % 37 == 0 else 1.0))
        rows.append((ticker, (day + timedelta(days=i)).isoformat(), 100 * (1 + rng / 2), 100 * (1 - rng / 2), 100.0, vol))
    con.executemany("insert into ohlcv_daily values (?,?,?,?,?,?)", rows)
    con.commit(); con.close()
    return (day + timedelta(days=319)).isoformat()


def test_the_reads_are_on_every_row_and_never_change_the_order_state_or_contract(tmp_path):
    folder = tmp_path / "lab_2026-11-23"
    folder.mkdir()
    row = {"ticker": "AAA", "trade_lane": "A", "thesis__readiness": "READY_FOR_HUMAN_REVIEW", "direction": "CALL", "lb_ledger_id": "2026-11-23_AAA_CALL",
           "lab_rank": "1", "signal_price": "100", "thesis_trigger_level": "99", "anticipated_level_q50": "106", "anticipated_level": "112",
           "invalidation_price": "96", "anticipated_sessions_q50": "10", "planned_hold_sessions": "30", "contract_calendar_dte_reference_date": "2026-11-20",
           "valuation_rate_annual": "0.04", "valuation_dividend_yield_annual": "0", "contract_symbol": "AAA270219C00105000", "contract_bid": "2.0",
           "contract_ask": "2.1", "contract_iv": "0.4", "contract_oi": "500", "earnings_inside_hold": "False"}
    with (folder / "handoff.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)
    (folder / "receipt.json").write_text(json.dumps({"run_id": "R1", "lab_revision": "rev"}), encoding="utf-8")
    store = tmp_path / "prices.sqlite"
    session = _pinned_store(store, "AAA")
    with_reads, facts = ta.build(folder, session, CRITERIA, runs_dir=tmp_path, price_db=store)
    without, facts_off = ta.build(folder, session, CRITERIA, runs_dir=tmp_path, price_db=None)
    a, b = with_reads[0], without[0]
    assert "R1_PINNED_PRICE=PARTIAL" in a["ta_reads"]                          # the run file has no IV here: two of three
    assert b["ta_reads"].startswith("NOT_BUILT")
    for key in ("ta_order", "ta_state", "ta_contract", "ta_first_target_return_pct", "lab_rank"):
        assert a[key] == b[key], key
    assert facts["reads"]["R1_PINNED_PRICE=PARTIAL"] == 1 and facts_off["reads"] == "NOT_BUILT: no price store given"
