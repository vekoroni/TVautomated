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
    assert "TRADEABLE_WITHIN_20 1" in text and "THESIS_CLOSED 1" in text and "first target (median)" in text and "15:50" not in text
    assert "not a probability" in text and "never removes a name" in text
