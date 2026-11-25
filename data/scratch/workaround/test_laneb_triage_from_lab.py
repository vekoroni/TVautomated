"""AVS-ARCH-LB-001 G3 (ACK 21 Nov 2026: "we need to build this"): the triage file is prefilled by code from the Lab hand-off.

Business rules:
- The script fills every triage column that files on disk can fill: the Lab hand-off, the board macro context, the ticker
  pack and earlier decision files. The chat adds judgement; live quotes come from the chat or the board.
- It never invents. A judgement column, a decision column and every column that needs a live quote is left blank. The
  Lab's saved quote is written under its own name (lab_saved_*), never as the live contract_bid / contract_ask, so the
  checker cannot grade a saved quote as live.
- Lab values are copied as written: ledger id, target and first profit are not rounded or rewritten.
- Macro columns come from the board macro context for the same ledger id, word for word.
- The trigger, stop, half target and invalidation exist as numbers (trig_v, stop_v, half_v, inval_v) with their direction.
- The prefill is written under its own file name, so a prefill can never pass the triage check as a finished triage.

Legacy behaviour replaced: a chat built every column by hand. On 20 Nov the macro columns matched the board context on
52%, 8% and 0% of rows, ATR was estimated although the pack had the bars, and trigger and stop existed only as sentences.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_triage_from_lab.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_tfl
Isolated: temporary folders only; no broker, no provider, no network; no database.
"""
from __future__ import annotations

import csv
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import triage_from_lab as tfl  # noqa: E402

SESSION = "2026-11-20"
HANDOFF_COLS = ["ticker", "lb_batch", "lb_order", "lb_ledger_id", "thesis__readiness", "trade_lane_setup", "sector_etf",
                "contract_symbol", "lab_rank", "lab_verdict", "monetisation_state", "lb_saved_gate", "anticipated_level",
                "anticipated_level_q50", "lb_dollar_volume_20d_usd", "signal_price", "direction", "thesis_trigger_level",
                "thesis_event_state", "invalidation_price", "earnings_date", "lb_window_flag", "lb_time_fit", "lb_group",
                "lb_group_role", "lb_focus", "contract_bid", "contract_ask", "contract_oi", "quote_tier"]


def lab_row(ticker, order, direction="PUT", **over):
    row = {"ticker": ticker, "lb_batch": "1", "lb_order": str(order), "lb_ledger_id": f"{SESSION}_{ticker}_{direction}",
           "thesis__readiness": "WAIT_TRIGGER", "trade_lane_setup": "1w|BREAK_DOWN", "sector_etf": "XLF",
           "contract_symbol": f"{ticker}270115P00085000", "lab_rank": str(order + 3), "lab_verdict": "MANUAL_REVIEW",
           "monetisation_state": "NOT_PUBLISHED", "lb_saved_gate": "B", "anticipated_level": "70.9553",
           "anticipated_level_q50": "76.12345", "lb_dollar_volume_20d_usd": "168123456.7", "signal_price": "83.35",
           "direction": direction, "thesis_trigger_level": "84.38", "thesis_event_state": "DETECTED",
           "invalidation_price": "86.83", "earnings_date": "2027-02-23", "lb_window_flag": "OUTSIDE_WINDOW",
           "lb_time_fit": "CONTRACT_EXPIRES_BEFORE_MEDIAN_TIME", "lb_group": "XLF_PUT", "lb_group_role": "PRIMARY",
           "lb_focus": "", "contract_bid": "3.1", "contract_ask": "3.5", "contract_oi": "1019.0", "quote_tier": "B"}
    row.update(over)
    return row


def pack(folder: Path, ticker: str, days: int = 260):
    """A pack with `days` daily bars: close rises 1.00 a day from 100, range is close +/- 1; SPY is flat at 500."""
    import datetime as dt
    start = dt.date(2025, 11, 1)
    bars, bench = ["ticker,trading_date,adjustment_convention,open,high,low,close,volume"], ["ticker,trading_date,open,close,volume"]
    for i in range(days):
        day = (start + dt.timedelta(days=i)).isoformat()
        close = 100 + i
        bars.append(f"{ticker},{day},X,{close - 0.5},{close + 1},{close - 1},{close},1000")
        bench.append(f"SPY,{day},500,500,1000")
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(folder / f"{ticker}_pack.zip", "w") as archive:
        archive.writestr(f"{ticker}/prices_ohlcv_daily.csv", "\n".join(bars))
        archive.writestr(f"{ticker}/prices_benchmarks.csv", "\n".join(bench))


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "handoff"
    folder = root / f"lab_{SESSION}"
    folder.mkdir(parents=True)
    rows = [lab_row("AAA", 1), lab_row("BBB", 2, direction="CALL", contract_symbol="BBB270115C00020000", lb_focus="FOCUS"),
            lab_row("CCC", 3, direction="UNRESOLVED", contract_symbol="", anticipated_level="", anticipated_level_q50="",
                    thesis_trigger_level="", invalidation_price="", contract_bid="", contract_ask="", contract_oi=""),
            lab_row("DDD", 31, lb_batch="2", thesis_event_state="ACTIVATED")]
    with (folder / "handoff.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=HANDOFF_COLS)
        writer.writeheader()
        writer.writerows(rows)
    (folder / "receipt.json").write_text(json.dumps({"session": SESSION, "lab_revision": "rev-1", "run_id": "R1"}), encoding="utf-8")
    with (folder / f"triage_macro_context_{SESSION}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["ledger_id", "money_tag", "macro_sector_agreement", "macro_scenario_ids",
                                                    "macro_kill_switch", "sector_check"])
        writer.writeheader()
        writer.writerow({"ledger_id": f"{SESSION}_AAA_PUT", "money_tag": "WITH", "macro_sector_agreement": "AGREE: measured LEAN_IN",
                         "macro_scenario_ids": "A; C4", "macro_kill_switch": "measured LEAN IN on XLF void below 55.10",
                         "sector_check": "XLF -0.4% vs SPY 5d"})
    earlier = root / "lab_2026-11-18" / "decisions"
    earlier.mkdir(parents=True)
    (earlier / "AAA.json").write_text(json.dumps({"ticker": "AAA", "card_side": "PUT", "decision": "WATCH",
                                                  "artifact_url": "https://claude.ai/artifact/abc"}), encoding="utf-8")
    packs = tmp_path / "packs" / SESSION
    pack(packs, "AAA")
    return {"root": root, "folder": folder, "packs": packs}


def build(world, batches=(1,)):
    out = tfl.build_prefill(world["folder"], SESSION, batches=list(batches), packs_folder=world["packs"], handoff_root=world["root"])
    return {b: {r["ticker"]: r for r in rows} for b, rows in out.items()}


def test_lab_values_are_copied_as_written(world):
    aaa = build(world)[1]["AAA"]
    assert aaa["ledger_id"] == f"{SESSION}_AAA_PUT" and aaa["batch"] == "1" and aaa["lab_rank"] == "4"
    assert aaa["target"] == "70.9553" and aaa["first_profit"] == "76.12345"            # never rounded
    assert aaa["handoff_state"] == "WAIT_TRIGGER" and aaa["timeframe"] == "1w" and aaa["handoff_sector_etf"] == "XLF"
    assert aaa["lab_contract"] == aaa["handoff_best_contract"] == "AAA270115P00085000"
    assert aaa["lab_revision"] == "rev-1" and aaa["stock_dollar_volume_20d_musd"] == "168.1"
    assert aaa["handoff_side"] == "PUT" and aaa["side"] == "PUT" and aaa["side_change"] == "N" and aaa["counter_side"] == "CALL"
    assert aaa["prev_close_1117"] == "83.35"


def test_the_layout_is_the_triage_layout_with_the_new_columns_after_it(world):
    out = tfl.build_prefill(world["folder"], SESSION, batches=[1], packs_folder=world["packs"], handoff_root=world["root"])
    columns = list(out[1][0])
    assert columns[:len(tfl.TRIAGE_COLUMNS)] == tfl.TRIAGE_COLUMNS and len(tfl.TRIAGE_COLUMNS) == 84
    assert columns[len(tfl.TRIAGE_COLUMNS):] == tfl.EXTRA_COLUMNS + tfl.TAIL_COLUMNS   # 25 Nov 2026 (L3): the trigger-age columns come last


def test_trigger_stop_and_targets_exist_as_numbers(world):
    rows = build(world, batches=(1, 2))
    aaa, bbb, ddd = rows[1]["AAA"], rows[1]["BBB"], rows[2]["DDD"]
    assert (aaa["trig_kind"], aaa["trig_v"], aaa["stop_dir"], aaa["stop_v"]) == ("below", "84.38", "above", "86.83")
    assert (bbb["trig_kind"], bbb["stop_dir"]) == ("above", "below")
    assert aaa["half_v"] == "76.12345" and aaa["inval_v"] == "86.83"
    assert ddd["trig_kind"] == "fired"                                                  # the Lab says the event is activated


def test_judgement_decision_and_live_quote_columns_are_left_blank(world):
    aaa = build(world)[1]["AAA"]
    for column in tfl.JUDGEMENT_COLUMNS + tfl.DECISION_COLUMNS + tfl.LIVE_QUOTE_COLUMNS:
        assert aaa[column] == "", column
    assert aaa["contract_bid"] == "" and aaa["contract_ask"] == "" and aaa["contract_oi"] == ""
    assert (aaa["lab_saved_bid"], aaa["lab_saved_ask"], aaa["lab_saved_oi"], aaa["lab_saved_quote_tier"]) == ("3.1", "3.5", "1019.0", "B")
    assert aaa["earnings_tastytrade"] == "" and aaa["lab_earnings_date"] == "2027-02-23"


def test_macro_columns_come_from_the_board_context_word_for_word(world):
    rows = build(world)[1]
    aaa, bbb = rows["AAA"], rows["BBB"]
    assert aaa["money_tag"] == "WITH" and aaa["macro_sector_agreement"] == "AGREE: measured LEAN_IN"
    assert aaa["macro_kill_switch"] == "measured LEAN IN on XLF void below 55.10" and aaa["macro_scenario_ids"] == "A; C4"
    assert bbb["money_tag"] == "" and "MACRO_CONTEXT_ROW_MISSING" in bbb["prefill_gaps"]


def test_pack_levels_are_measured_not_estimated(world):
    rows = build(world)[1]
    aaa, bbb = rows["AAA"], rows["BBB"]
    # 260 bars, close 100..359, high = close + 1, low = close - 1, true range = 2 on every bar
    assert float(aaa["atr14"]) == pytest.approx(2.0)
    assert float(aaa["hi15"]) == 360.0 and float(aaa["lo15"]) == 344.0
    assert float(aaa["sma20"]) == pytest.approx(349.5) and float(aaa["sma50"]) == pytest.approx(334.5)
    assert float(aaa["hi52w"]) == 360.0 and float(aaa["lo52w"]) == 107.0               # the last 252 sessions
    assert float(aaa["rel5_vs_spy"]) == pytest.approx((359 / 354 - 1) * 100, abs=0.05)
    assert aaa["pack_as_of"] == "2026-07-18"
    assert bbb["atr14"] == "" and "PACK_MISSING" in bbb["prefill_gaps"]                 # no pack: blank, and said so


def test_a_name_with_no_single_side_is_listed_with_the_gap_named(world):
    ccc = build(world)[1]["CCC"]
    assert ccc["side"] == "" and ccc["handoff_side"] == "UNRESOLVED" and ccc["counter_side"] == ""
    assert ccc["trade_contract"] == "" and ccc["trig_v"] == "" and ccc["target"] == ""
    assert "NO_SINGLE_SIDE" in ccc["prefill_gaps"] and "NO_LAB_CONTRACT" in ccc["prefill_gaps"]


def test_an_earlier_card_is_found_and_a_focus_name_is_flagged(world):
    rows = build(world)[1]
    aaa, bbb = rows["AAA"], rows["BBB"]
    assert (aaa["priority_card"], aaa["prev_card_date"], aaa["prev_card_side"], aaa["prev_card_decision"]) == ("Y", "2026-11-18", "PUT", "WATCH")
    assert aaa["prev_card_url"] == "https://claude.ai/artifact/abc"
    assert bbb["priority_card"] == "N" and bbb["lb_focus"] == "FOCUS" and aaa["lb_focus"] == ""


def test_rows_keep_the_lab_order_and_are_ranked_from_one_in_each_batch(world):
    out = tfl.build_prefill(world["folder"], SESSION, batches=[1, 2], packs_folder=world["packs"], handoff_root=world["root"])
    assert [(r["ticker"], r["deep_mine_rank"]) for r in out[1]] == [("AAA", "1"), ("BBB", "2"), ("CCC", "3")]
    assert [(r["ticker"], r["deep_mine_rank"]) for r in out[2]] == [("DDD", "1")]


def test_the_prefill_cannot_be_mistaken_for_a_finished_triage(world):
    out = tfl.build_prefill(world["folder"], SESSION, batches=[1], packs_folder=world["packs"], handoff_root=world["root"])
    paths = tfl.write_prefill(out, world["folder"], SESSION)
    names = [p.name for p in paths]
    assert f"triage_prefill_b1_{SESSION}.csv" in names and f"triage_prefill_{SESSION}.md" in names
    assert not list(world["folder"].glob(f"batch*_triage_{SESSION}.csv"))               # the checker's own pattern finds nothing
    note = (world["folder"] / f"triage_prefill_{SESSION}.md").read_text(encoding="utf-8")
    assert "live quote" in note and "judgement" in note and "never" in note.lower()
    saved = list(csv.DictReader((world["folder"] / f"triage_prefill_b1_{SESSION}.csv").open(encoding="utf-8", newline="")))
    assert [r["ticker"] for r in saved] == ["AAA", "BBB", "CCC"] and saved[0]["target"] == "70.9553"


def test_a_missing_hand_off_stops_with_its_name(tmp_path):
    with pytest.raises(FileNotFoundError, match="handoff.csv"):
        tfl.build_prefill(tmp_path / "nowhere", SESSION, batches=[1], packs_folder=tmp_path, handoff_root=tmp_path)


# ---------------------------------------------------------------- AVS-ENH-2026-11-21 E-02 / E-03 / E-08 on the prefill
MM_LAB = {"contract_iv": "0.40", "valuation_rate_annual": "0.04", "valuation_dividend_yield_annual": "0.0",
          "contract_calendar_dte_reference_date": "2026-11-19"}


def test_the_prefill_shows_what_the_labs_contract_needs_for_2x_5x_and_10x():
    lab = lab_row("AAA", 1, **MM_LAB)
    row = tfl._prefill_row(lab, 1, {}, {"atr14": "1.96"}, {}, "rev-1")
    assert row["mm_state"] == "OK" and "saved IV 40.0%" in row["mm_basis"]
    assert float(row["sd_1d_usd"]) == pytest.approx(83.35 * 0.40 / 252 ** 0.5, abs=0.01)
    assert row["strike_dist_sd10d"] and row["target_dist_sd10d"] and row["stop_dist_sd10d"]
    assert float(row["atr14_vs_breakeven"]) > 0
    assert len(json.loads(row["mm_grid_json"])) == 18
    for column in ("mm_2x", "mm_5x", "mm_10x"):
        assert "SD" in row[column] or row[column] == "not reached in the grid"
    assert "MULTIPLE_MATRIX" not in row["prefill_gaps"]


def test_the_matrix_uses_the_labs_saved_quote_and_says_the_other_side_is_not_priced():
    row = tfl._prefill_row(lab_row("AAA", 1, **MM_LAB), 1, {}, {}, {}, "rev-1")
    assert "bought at the ask 3.5" in row["mm_basis"]
    assert row["mm_other_side"].startswith("CALL: no contract on the hand-off")
    assert row["contract_bid"] == "" and row["contract_ask"] == ""              # the live-quote columns stay blank


def test_a_row_the_matrix_cannot_price_says_why_and_shows_no_number():
    row = tfl._prefill_row(lab_row("AAA", 1), 1, {}, {}, {}, "rev-1")            # the hand-off row has no IV
    assert row["mm_state"] == "NO_IV" and row["mm_2x"] == "" and row["mm_grid_json"] == ""
    assert "MULTIPLE_MATRIX:NO_IV" in row["prefill_gaps"]


def test_the_matrix_columns_are_extra_columns_and_the_first_84_are_untouched():
    assert len(tfl.TRIAGE_COLUMNS) == 84 and not set(tfl.MATRIX_COLUMNS) & set(tfl.TRIAGE_COLUMNS)
    assert all(column in tfl.EXTRA_COLUMNS for column in tfl.MATRIX_COLUMNS)


# ---------------------------------------------------------------- the any-time trigger rule on the prefill (22 Nov 2026)
def test_the_prefill_words_the_entry_and_the_stop_by_the_any_time_rule():
    row = tfl._prefill_row(lab_row("AAA", 1), 1, {}, {"atr14": "1.96"}, {}, "rev-1")              # a PUT: trigger 84.38, invalidation 86.83
    assert row["trigger_basis"] == "intraday_acceptance" and row["stop_basis"] == "intraday"
    assert row["entry_wording"] == "price at or below 84.38 (any time, accepted: 2x5m closes or held retest)"
    assert row["stop_wording"] == "price trades above 86.83 (intraday, buffer 0.25 ATR)"
    assert row["stop_buffer_atr"] == "0.25" and float(row["stop_line"]) == pytest.approx(86.83 + 0.25 * 1.96, abs=0.005)
    assert "15:50" not in row["entry_wording"] + row["stop_wording"]


def test_a_stop_line_is_blank_without_a_measured_atr_and_wording_is_blank_without_a_level():
    no_atr = tfl._prefill_row(lab_row("AAA", 1), 1, {}, {}, {}, "rev-1")
    assert no_atr["stop_line"] == "" and no_atr["stop_wording"].startswith("price trades above 86.83")
    no_level = tfl._prefill_row(lab_row("CCC", 3, direction="UNRESOLVED", thesis_trigger_level="", invalidation_price=""), 3, {}, {}, {}, "rev-1")
    assert no_level["entry_wording"] == "" and no_level["stop_wording"] == "" and no_level["trigger_basis"] == ""


# ---------------------------------------------------------------- the Evening assessment on the prefill (ACK 22 Nov 2026)
# Contract: evening_opportunity_assessment_v1 (Codex). The assessment is information on the row. It never filters, drops
# or re-orders a name, and a publication without it is "not published", never read as a status from lab_verdict.
def assessment(**over):
    def case(name, sessions, ret, state="CONDITIONAL_NOT_FORECAST", exit_date="2026-12-04"):
        return {"scenario": name, "checkpoint_sessions": sessions, "state": state, "exit_date": exit_date, "net_return_fraction": ret,
                "net_pnl_per_contract": None if ret is None else round(256.1 * ret, 2), "entry_cost_per_contract": 256.1, "iv": 0.2994, "spot": 63.44}
    scenarios = []
    for sessions, priced in ((3, True), (9, True), (20, False)):
        for name, ret in (("TARGET_IF_REACHED", 0.65), ("HALF_MOVE_IF_REACHED", 0.113), ("STALL", -0.317), ("INVALIDATION_AT_CHECKPOINT", -0.985),
                          ("TARGET_IV_DOWN", 0.591), ("TARGET_WIDE_EXIT", 0.611)):
            scenarios.append(case(name, sessions, (ret if sessions == 9 else ret / 2) if priced else None, "CONDITIONAL_NOT_FORECAST" if priced else "BEYOND_EXPIRY"))
    body = {"version": "evening_opportunity_assessment_v1", "run_id": "20261121_222919", "route": "EVENING_QUALIFIED", "contract_symbol": "AAA270115P00085000",
            "contract_state": "SUITABLE_SAVED_REFERENCE", "contract_limitations": [], "planned_trading_hold_sessions": 9.0, "arrival_q50_sessions": 3.0,
            "expiry_sessions": 19, "reference_session": "2026-11-20", "quote_timestamp_utc": "2026-11-20T21:00:00+00:00", "target": 76.12345,
            "invalidation": 86.83, "execution_validation": "ENTRY_VALIDATION_PENDING", "authority": "RESEARCH_ONLY_NO_ENTRY_PERMISSION",
            "iv_intelligence": {"iv_rank": 36.9, "iv_percentile": "0.231", "iv_vs_hv": "1.017", "iv_history_state": "SHORT_HISTORY"},
            "scenarios": scenarios}
    body.update(over)
    return {"thesis_id": "AAA:PUT:2026-11-20:OLM2", "trade_lane_candidate_id": "AAA|1d|LOCAL|SOW|2026-11-16",
            "evening_assessment_version": "evening_opportunity_assessment_v1", "evening_assessment_route": body["route"],
            "evening_assessment_label": "Evening qualified - entry validation pending", "evening_assessment_reasons": "",
            "evening_assessment_warnings": "HISTORICAL_REPAIR_FLAG_RETAINED", "evening_assessment_id": "abc123",
            "evening_assessment_json": json.dumps(body), "monetisation_clock_state": "DESCRIPTIVE_CONTRACT_HISTORY",
            "monetisation_20_state": "UNASSESSED_NO_OBSERVED_HIT_QUANTILE", "monetisation_20_n_q50": "", "monetisation_20_evidence_n": "3",
            "monetisation_20_hit_n": "0", "monetisation_20_failure_n": "0", "monetisation_20_unassessed_n": "3"}


def test_the_prefill_carries_the_evening_assessment_and_the_identities_behind_it():
    row = tfl._prefill_row(lab_row("AAA", 1, **assessment()), 1, {}, {}, {}, "rev-1")
    assert row["ea_state"] == "PUBLISHED" and row["evening_assessment_route"] == "EVENING_QUALIFIED"
    assert row["thesis_id"] == "AAA:PUT:2026-11-20:OLM2" and row["trade_lane_candidate_id"].startswith("AAA|1d")
    assert row["evening_assessment_version"] == "evening_opportunity_assessment_v1" and row["evening_assessment_id"] == "abc123"
    assert (row["ea_run_id"], row["ea_reference_session"], row["ea_quote_timestamp_utc"]) == ("20261121_222919", "2026-11-20", "2026-11-20T21:00:00+00:00")
    assert row["ea_contract_state"] == "SUITABLE_SAVED_REFERENCE" and row["ea_execution_validation"] == "ENTRY_VALIDATION_PENDING"
    assert row["ea_planned_hold_sessions"] == "9" and row["ea_arrival_q50_sessions"] == "3" and row["ea_card_target_q50_level"] == "76.12345"
    assert row["ea_iv_rank"] == "36.9" and row["ea_iv_history_state"] == "SHORT_HISTORY"
    assert row["ea_authority"] == "RESEARCH_ONLY_NO_ENTRY_PERMISSION"


def test_the_cards_own_costed_cases_are_read_not_recomputed():
    row = tfl._prefill_row(lab_row("AAA", 1, **assessment()), 1, {}, {}, {}, "rev-1")
    assert row["ea_case_sessions"] == "9" and row["ea_case_exit_date"] == "2026-12-04" and row["ea_entry_cost_per_contract"] == "256.1"
    assert row["ea_target_return_pct"] == "65.0" and row["ea_half_move_return_pct"] == "11.3" and row["ea_stall_return_pct"] == "-31.7"
    assert row["ea_invalidation_return_pct"] == "-98.5" and row["ea_target_iv_down_return_pct"] == "59.1" and row["ea_target_wide_exit_return_pct"] == "61.1"
    assert row["ea_target_net_usd"] == "166.47"
    assert "planned hold" in row["ea_case_basis"] and "conditional" in row["ea_case_basis"] and "not a forecast" in row["ea_case_basis"]


def test_when_the_hold_is_not_priced_the_nearest_earlier_priced_checkpoint_is_used_and_said():
    row = tfl._prefill_row(lab_row("AAA", 1, **assessment(planned_trading_hold_sessions=54.0)), 1, {}, {}, {}, "rev-1")
    assert row["ea_case_sessions"] == "9" and "54" in row["ea_case_basis"] and "last priced checkpoint" in row["ea_case_basis"]


def test_a_publication_without_the_assessment_is_not_published_and_nothing_is_inferred():
    row = tfl._prefill_row(lab_row("AAA", 1), 1, {}, {}, {}, "rev-1")              # lab_verdict MANUAL_REVIEW, no assessment fields
    assert row["ea_state"] == "NOT_PUBLISHED"
    assert all(row[c] == "" for c in tfl.ASSESSMENT_COLUMNS if c != "ea_state")
    broken = tfl._prefill_row(lab_row("AAA", 1, **dict(assessment(), evening_assessment_json="{not json")), 1, {}, {}, {}, "rev-1")
    assert broken["ea_state"] == "UNREADABLE" and broken["evening_assessment_route"] == "EVENING_QUALIFIED" and broken["ea_case_sessions"] == ""


def test_missing_profit_clock_evidence_stays_blank_and_is_never_zero_or_a_reason_to_drop():
    row = tfl._prefill_row(lab_row("AAA", 1, **assessment()), 1, {}, {}, {}, "rev-1")
    assert row["monetisation_20_n_q50"] == "" and row["monetisation_20_evidence_n"] == "3" and row["monetisation_20_hit_n"] == "0"
    assert row["monetisation_20_state"] == "UNASSESSED_NO_OBSERVED_HIT_QUANTILE"
    assert "not a probability" in row["ea_clock_note"]


def test_a_route_is_a_label_it_never_moves_or_removes_a_row():
    plain = tfl._prefill_row(lab_row("AAA", 1), 1, {}, {}, {}, "rev-1")
    for route in ("HUMAN_REVIEW_LONGER_HORIZON", "CONTRACT_UNSUITABLE", "ASSESSMENT_INCOMPLETE", "THESIS_INVALIDATED", "OPPORTUNITY_CLOSED"):
        row = tfl._prefill_row(lab_row("AAA", 1, **assessment(route=route)), 1, {}, {}, {}, "rev-1")
        assert row["evening_assessment_route"] == route
        assert [row[c] for c in tfl.TRIAGE_COLUMNS] == [plain[c] for c in tfl.TRIAGE_COLUMNS]       # the 84 triage columns are untouched


def test_an_assessment_for_a_different_contract_is_flagged():
    row = tfl._prefill_row(lab_row("AAA", 1, **assessment(contract_symbol="AAA270115P00090000")), 1, {}, {}, {}, "rev-1")
    assert "EVENING_ASSESSMENT_CONTRACT_DIFFERS" in row["prefill_gaps"] and row["ea_contract_symbol"] == "AAA270115P00090000"


def test_the_assessment_columns_are_extra_columns():
    assert all(c in tfl.EXTRA_COLUMNS for c in tfl.ASSESSMENT_COLUMNS) and not set(tfl.ASSESSMENT_COLUMNS) & set(tfl.TRIAGE_COLUMNS)
    assert len(tfl.TRIAGE_COLUMNS) == 84


# ---------------------------------------------------------------- the Lane B triage assessment on the prefill (ACK 22 Nov 2026)
def test_the_prefill_carries_lane_bs_triage_assessment_when_it_has_been_built():
    ta_row = {"ledger_id": f"{SESSION}_AAA_PUT", "ta_state": "TRADEABLE_WITHIN_20", "ta_order": "7", "ta_contract": "AAA270115P00080000",
              "ta_runway": "FULL", "ta_first_target_return_pct": "89.6", "ta_stall_return_pct": "-22.6", "ta_notes": ""}
    row = tfl._prefill_row(lab_row("AAA", 1), 1, {}, {}, {}, "rev-1", assessment=ta_row)
    assert (row["ta_state"], row["ta_order"], row["ta_contract"], row["ta_runway"]) == ("TRADEABLE_WITHIN_20", "7", "AAA270115P00080000", "FULL")
    assert row["ta_first_target_return_pct"] == "89.6" and row["ta_stall_return_pct"] == "-22.6"
    assert row["deep_mine_rank"] == "1" and row["trade_contract"] == "AAA270115P00085000"      # Lab order and the Lab's contract are untouched


def test_without_the_assessment_the_prefill_says_it_was_not_built():
    row = tfl._prefill_row(lab_row("AAA", 1), 1, {}, {}, {}, "rev-1")
    assert row["ta_state"] == "NOT_BUILT" and all(row[c] == "" for c in tfl.TRIAGE_ASSESSMENT_COLUMNS if c != "ta_state")
    listed = tfl._prefill_row(lab_row("AAA", 1), 1, {}, {}, {}, "rev-1", assessment={})        # built, but this name is not on it
    assert listed["ta_state"] == "NOT_ASSESSED"


def test_build_prefill_reads_the_assessment_file_beside_the_hand_off(world):
    folder, root = world["folder"], world["root"]
    with (folder / f"triage_assessment_{SESSION}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["ledger_id", "ta_state", "ta_order", "ta_contract"])
        writer.writeheader()
        writer.writerow({"ledger_id": f"{SESSION}_AAA_PUT", "ta_state": "TRADEABLE_WITHIN_20", "ta_order": "3", "ta_contract": "AAA270115P00080000"})
    rows = tfl.build_prefill(folder, SESSION, batches=[1], packs_folder=None, handoff_root=root)[1]
    by = {r["ticker"]: r for r in rows}
    assert by["AAA"]["ta_state"] == "TRADEABLE_WITHIN_20" and by["AAA"]["ta_order"] == "3" and by["BBB"]["ta_state"] == "NOT_ASSESSED"
    assert [r["ticker"] for r in rows] == ["AAA", "BBB", "CCC"]                                  # still the Lab's order


# ---------------------------------------------------------------- Codex's target roles on the prefill (evening_target_roles_v1)
def with_targets(first_price=76.12345, first_state="AVAILABLE", **over):
    fields = assessment(**over)
    body = json.loads(fields["evening_assessment_json"])
    body["targets"] = {"first_target": {"price": first_price, "state": first_state, "label": "First target (median arrival)", "source_field": "anticipated_level_q50"},
                       "full_target": {"price": 70.9553, "state": "AVAILABLE", "label": "Full target (original Lab)", "source_field": "anticipated_level",
                                       "valuation_state": "REFERENCE_ONLY_NOT_REPRICED"}}
    for case in body["scenarios"]:
        case["target_role"] = "FIRST_TARGET_MEDIAN_ARRIVAL"
    fields["evening_assessment_json"] = json.dumps(body)
    return fields


def test_the_prefill_reads_the_canonical_first_and_full_targets_with_their_states():
    row = tfl._prefill_row(lab_row("AAA", 1, **with_targets()), 1, {}, {}, {}, "rev-1")
    assert (row["ea_first_target"], row["ea_first_target_state"]) == ("76.12345", "AVAILABLE")
    assert (row["ea_full_target"], row["ea_full_target_state"]) == ("70.9553", "AVAILABLE")
    assert row["ea_full_target_valuation"] == "REFERENCE_ONLY_NOT_REPRICED" and row["ea_case_target_role"] == "FIRST_TARGET_MEDIAN_ARRIVAL"
    assert "First target (median arrival)" in row["ea_target_naming"] and "Full target (original Lab)" in row["ea_target_naming"]


def test_a_target_the_card_marks_invalid_is_blank_and_flagged_never_shown_as_a_price():
    row = tfl._prefill_row(lab_row("AAA", 1, **with_targets(first_price=None, first_state="UNASSESSED_MISSING_OR_INVALID")), 1, {}, {}, {}, "rev-1")
    assert row["ea_first_target"] == "" and row["ea_first_target_state"] == "UNASSESSED_MISSING_OR_INVALID"
    assert "FIRST_TARGET_UNASSESSED" in row["prefill_gaps"]


def test_a_publication_before_the_target_roles_uses_the_old_alias_and_says_so():
    row = tfl._prefill_row(lab_row("AAA", 1, **assessment()), 1, {}, {}, {}, "rev-1")          # no targets block
    assert row["ea_first_target"] == "76.12345" and row["ea_first_target_state"] == "LEGACY_TARGET_ALIAS" and row["ea_full_target"] == ""


def test_the_script_finds_its_folders_from_its_own_location_not_from_where_it_is_started(tmp_path, monkeypatch):
    # 22 Nov 2026: started from C:\Users\ACKVerissimo it reported "no session in today_context.json", because its paths were relative
    monkeypatch.chdir(tmp_path)
    assert tfl.WORK.is_absolute() and tfl.WORK.name == "workaround" and tfl.PACKS_ROOT.is_absolute()
    assert tfl.in_repo(r"data\scratch\workaround\handoff\lab_2026-11-23") == tfl.REPO / "data" / "scratch" / "workaround" / "handoff" / "lab_2026-11-23"
    assert tfl.in_repo(tmp_path) == tmp_path


# ---------------------------------------------------------------- the Lab's research watchlist on the prefill (ACK 25 Nov 2026)
# Enhancements\LANEB_WATCHLIST_FLAGS_DESIGN_20261125.md, W1. The Lab owns the watchlist; Lane B shows it as a label.

AUTHORITY = "RESEARCH_PREPARATION_ONLY_NO_ENTRY_PERMISSION"


def watchlist(member=True, group="waiting", comparison="PARTIAL_DELAY_BEYOND_EXPIRY",
              restrictions='["QUOTE_NOT_EXECUTABLE", "RESEARCH_SPREAD_LIMIT"]'):
    if not member:
        return {"convexity_research_candidate": "False", "convexity_watchlist_group": "", "convexity_comparison_state": "",
                "convexity_restrictions_json": "", "convexity_handoff_authority": AUTHORITY}
    return {"convexity_research_candidate": "True", "convexity_watchlist_group": group, "convexity_comparison_state": comparison,
            "convexity_restrictions_json": restrictions, "convexity_handoff_authority": AUTHORITY}


def test_a_name_on_the_labs_research_watchlist_shows_as_a_member_with_the_labs_group_and_restrictions():
    row = tfl._prefill_row(lab_row("AAA", 1, **watchlist()), 1, {}, {}, {}, "rev-1")
    assert row["watchlist_state"] == "MEMBER" and row["watchlist_group"] == "waiting"
    assert row["watchlist_comparison"] == "PARTIAL_DELAY_BEYOND_EXPIRY"
    assert row["watchlist_restrictions"] == "QUOTE_NOT_EXECUTABLE; RESEARCH_SPREAD_LIMIT"          # the Lab's codes, word for word
    assert row["watchlist_authority"] == AUTHORITY
    assert "not entry permission" in row["watchlist_note"] and "not gates" in row["watchlist_note"]


def test_a_member_with_no_restriction_says_none_recorded_and_is_still_not_cleared_to_enter():
    row = tfl._prefill_row(lab_row("AAA", 1, **watchlist(group="review_only", comparison="COMPLETE", restrictions="[]")), 1, {}, {}, {}, "rev-1")
    assert row["watchlist_state"] == "MEMBER" and row["watchlist_restrictions"] == "NONE_RECORDED"
    assert "not entry permission" in row["watchlist_note"]


def test_a_name_not_on_the_watchlist_is_not_a_member_and_that_is_not_a_negative_finding():
    row = tfl._prefill_row(lab_row("AAA", 1, **watchlist(member=False)), 1, {}, {}, {}, "rev-1")
    assert row["watchlist_state"] == "NOT_MEMBER" and row["watchlist_group"] == "" and row["watchlist_restrictions"] == ""
    assert row["watchlist_authority"] == AUTHORITY
    assert "not a negative finding" in row["watchlist_note"]


def test_a_publication_without_the_watchlist_is_not_published_never_not_a_member():
    row = tfl._prefill_row(lab_row("AAA", 1), 1, {}, {}, {}, "rev-1")                  # an older hand-off: no watchlist fields at all
    assert row["watchlist_state"] == "NOT_PUBLISHED"
    assert all(row[c] == "" for c in tfl.WATCHLIST_COLUMNS if c != "watchlist_state")


def test_restrictions_that_cannot_be_read_are_shown_as_unreadable_never_as_none():
    row = tfl._prefill_row(lab_row("AAA", 1, **watchlist(restrictions="[not json")), 1, {}, {}, {}, "rev-1")
    assert row["watchlist_state"] == "MEMBER" and row["watchlist_restrictions"] == "UNREADABLE"
    blank = tfl._prefill_row(lab_row("AAA", 1, **watchlist(restrictions="")), 1, {}, {}, {}, "rev-1")
    assert blank["watchlist_restrictions"] == "UNREADABLE"                              # a member's list was not published: not "none"


def test_the_watchlist_is_a_label_it_changes_no_triage_column_and_no_other_extra_column():
    plain = tfl._prefill_row(lab_row("AAA", 1), 1, {}, {}, {}, "rev-1")
    member = tfl._prefill_row(lab_row("AAA", 1, **watchlist(group="review_only")), 1, {}, {}, {}, "rev-1")
    others = [c for c in tfl.TRIAGE_COLUMNS + tfl.EXTRA_COLUMNS if c not in tfl.WATCHLIST_COLUMNS]
    assert [member[c] for c in others] == [plain[c] for c in others]
    assert all(c in tfl.EXTRA_COLUMNS for c in tfl.WATCHLIST_COLUMNS) and not set(tfl.WATCHLIST_COLUMNS) & set(tfl.TRIAGE_COLUMNS)
    assert len(tfl.TRIAGE_COLUMNS) == 84


def test_the_prefill_note_says_what_the_watchlist_columns_are(world):
    out = tfl.build_prefill(world["folder"], SESSION, batches=[1], packs_folder=world["packs"], handoff_root=world["root"])
    paths = tfl.write_prefill(out, world["folder"], SESSION)
    note = paths[-1].read_text(encoding="utf-8")
    assert "watchlist_state" in note and "not entry permission" in note and "never moves" in note


# ---------------------------------------------------------------- the Lab's screening status and reasons (Codex D4, 25 Nov 2026)
# From Lab revision c6028c10 every row says why it is on or off the watchlist. Lane B copies the status and the reasons.

def screened(status, reasons, comparison, restrictions="[]"):
    return {"convexity_research_candidate": "False", "convexity_watchlist_group": "", "convexity_comparison_state": comparison,
            "convexity_restrictions_json": restrictions, "convexity_handoff_authority": AUTHORITY,
            "convexity_screen_status": status, "convexity_screening_reasons_json": json.dumps(reasons)}


UNCONFIRMED = screened("EXCLUDED_UNVERIFIED_COMPARISON", ["SAVED_BASELINE_NOT_REPRODUCED"], "UNVERIFIED_BASELINE",
                       '["QUOTE_NOT_EXECUTABLE"]')
BELOW = screened("BELOW_PAYOFF_THRESHOLD", ["BELOW_RESEARCH_PAYOFF_THRESHOLD"], "NOT_TESTED_BELOW_THRESHOLD")


def member_row(group):
    return dict(watchlist(group=group), convexity_screen_status="MEMBER", convexity_screening_reasons_json='["RESEARCH_SCREEN_PASSED"]')


def test_a_name_off_the_watchlist_carries_the_labs_own_status_and_reason():
    row = tfl._prefill_row(lab_row("AAA", 1, **BELOW), 1, {}, {}, {}, "rev-1")
    assert row["watchlist_state"] == "NOT_MEMBER" and row["watchlist_screen_status"] == "BELOW_PAYOFF_THRESHOLD"
    assert row["watchlist_reasons"] == "BELOW_RESEARCH_PAYOFF_THRESHOLD" and row["watchlist_comparison"] == "NOT_TESTED_BELOW_THRESHOLD"
    assert "BELOW_PAYOFF_THRESHOLD" in row["watchlist_note"] and "not entry permission" in row["watchlist_note"]


def test_a_name_whose_payoff_the_lab_could_not_reproduce_is_marked_unverified_and_never_as_a_verified_comparison():
    row = tfl._prefill_row(lab_row("AAA", 1, **UNCONFIRMED), 1, {}, {}, {}, "rev-1")
    assert row["watchlist_state"] == "NOT_MEMBER" and row["watchlist_screen_status"] == "EXCLUDED_UNVERIFIED_COMPARISON"
    assert row["watchlist_reasons"] == "SAVED_BASELINE_NOT_REPRODUCED" and row["watchlist_comparison"] == "UNVERIFIED_BASELINE"
    assert row["watchlist_restrictions"] == "QUOTE_NOT_EXECUTABLE"
    assert "could not reproduce" in row["watchlist_note"] and "never a verified payoff comparison" in row["watchlist_note"]


def test_a_member_on_a_publication_with_the_status_shows_the_labs_status_and_reason():
    row = tfl._prefill_row(lab_row("AAA", 1, **member_row("waiting")), 1, {}, {}, {}, "rev-1")
    assert row["watchlist_state"] == "MEMBER" and row["watchlist_screen_status"] == "MEMBER" and row["watchlist_reasons"] == "RESEARCH_SCREEN_PASSED"


def test_a_publication_before_the_reasons_says_reason_not_published_and_infers_nothing():
    for fields in (watchlist(), watchlist(member=False)):                              # the first watchlist publication: no status column
        row = tfl._prefill_row(lab_row("AAA", 1, **fields), 1, {}, {}, {}, "rev-1")
        assert row["watchlist_screen_status"] == "REASON_NOT_PUBLISHED" and row["watchlist_reasons"] == "REASON_NOT_PUBLISHED"
    assert "does not say why" in tfl._prefill_row(lab_row("AAA", 1, **watchlist(member=False)), 1, {}, {}, {}, "rev-1")["watchlist_note"]


def test_reasons_that_cannot_be_read_are_unreadable_never_a_guessed_reason():
    row = tfl._prefill_row(lab_row("AAA", 1, **dict(BELOW, convexity_screening_reasons_json="[oops")), 1, {}, {}, {}, "rev-1")
    assert row["watchlist_reasons"] == "UNREADABLE" and row["watchlist_screen_status"] == "BELOW_PAYOFF_THRESHOLD"


# ---------------------------------------------------------------- the watchlist sheet (design W2; ACK 25 Nov 2026: the unverified names as their own group)

def watchlist_world(tmp_path):
    root = tmp_path / "handoff"
    folder = root / f"lab_{SESSION}"
    folder.mkdir(parents=True)
    rows = [lab_row("UNV1", 1, **UNCONFIRMED), lab_row("WAIT1", 2, **member_row("waiting")), lab_row("LOW1", 3, **BELOW),
            lab_row("REV2", 40, lb_batch="2", **member_row("review_only")), lab_row("REV1", 35, lb_batch="2", **member_row("review_only")),
            lab_row("WAIT2", 700, lb_batch="24", **member_row("waiting")), lab_row("UNV2", 900, lb_batch="31", **UNCONFIRMED)]
    with (folder / "handoff.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=HANDOFF_COLS + tfl.WATCHLIST_SOURCE)
        writer.writeheader()
        writer.writerows(rows)
    (folder / "receipt.json").write_text(json.dumps({"session": SESSION, "lab_revision": "rev-1", "run_id": "R1"}), encoding="utf-8")
    return {"root": root, "folder": folder}


def test_the_watchlist_sheet_holds_every_member_then_the_unverified_names_in_the_labs_order(tmp_path):
    w = watchlist_world(tmp_path)
    rows = tfl.build_watchlist(w["folder"], SESSION, packs_folder=None, handoff_root=w["root"])
    assert [r["ticker"] for r in rows] == ["REV1", "REV2", "WAIT1", "WAIT2", "UNV1", "UNV2"]      # LOW1 is neither: not on the sheet
    assert [r["watchlist_sheet_group"] for r in rows] == ["review_only", "review_only", "waiting", "waiting",
                                                          "payoff_unconfirmed", "payoff_unconfirmed"]
    assert [r["deep_mine_rank"] for r in rows] == ["1", "2", "3", "4", "5", "6"]
    assert [r["batch"] for r in rows] == ["2", "2", "1", "24", "1", "31"]               # each name keeps its Lab batch: a second view, not a move


def test_the_unverified_group_is_never_counted_as_members_and_the_sheet_says_so(tmp_path):
    w = watchlist_world(tmp_path)
    rows = tfl.build_watchlist(w["folder"], SESSION, packs_folder=None, handoff_root=w["root"])
    assert sum(r["watchlist_state"] == "MEMBER" for r in rows) == 4
    assert all(r["watchlist_state"] == "NOT_MEMBER" for r in rows if r["watchlist_sheet_group"] == "payoff_unconfirmed")
    paths = tfl.write_watchlist(rows, w["folder"] / "watchlist", SESSION)
    note = next(p for p in paths if p.suffix == ".md").read_text(encoding="utf-8")
    assert "Members: 4" in note and "Payoff unconfirmed: 2" in note
    assert "not entry permission" in note and "never a verified payoff comparison" in note
    tickers = next(p for p in paths if p.suffix == ".txt").read_text(encoding="utf-8")
    assert "REV1 REV2 WAIT1 WAIT2" in tickers and "UNV1 UNV2" in tickers                # two lists: packs for the unverified names are a separate choice
    sheet = list(csv.DictReader((w["folder"] / "watchlist" / f"watchlist_prefill_{SESSION}.csv").open(encoding="utf-8")))
    assert [r["ticker"] for r in sheet] == [r["ticker"] for r in rows]
    assert list(sheet[0])[:84] == tfl.TRIAGE_COLUMNS


def test_a_hand_off_without_the_watchlist_gives_no_sheet_and_says_not_published(world):
    with pytest.raises(tfl.WatchlistNotPublished):
        tfl.build_watchlist(world["folder"], SESSION, packs_folder=world["packs"], handoff_root=world["root"])


def test_a_publication_with_members_but_no_reasons_lists_the_members_and_says_the_unverified_group_is_unknown(tmp_path):
    w = watchlist_world(tmp_path)
    path = w["folder"] / "handoff.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    for r in rows:
        r["convexity_screen_status"] = r["convexity_screening_reasons_json"] = ""
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    sheet = tfl.build_watchlist(w["folder"], SESSION, packs_folder=None, handoff_root=w["root"])
    assert [r["ticker"] for r in sheet] == ["REV1", "REV2", "WAIT1", "WAIT2"]
    note = next(p for p in tfl.write_watchlist(sheet, w["folder"] / "watchlist", SESSION) if p.suffix == ".md").read_text(encoding="utf-8")
    assert "Payoff unconfirmed: NOT_PUBLISHED" in note


# ---------------------------------------------------------------- prefills for the triage queue (ACK 25 Nov 2026)
# Enhancements\LANEB_TRIAGE_QUEUE_DESIGN_20261125.md Q4. A queue batch is prefilled by the same row builder as a Lab batch.

def queue_world(world):
    """The hand-off of `world` with a triage queue beside it: DDD (Lab batch 2) is tradeable, AAA waits, BBB is not queued."""
    rows = [{"queue_order": "1", "queue_section": "TRADEABLE", "queue_batch": "1", "queue_triage": "FULL", "queue_reason": "full triage",
             "ticker": "DDD", "ledger_id": f"{SESSION}_DDD_PUT", "ta_order": "1"},
            {"queue_order": "2", "queue_section": "WAITING", "queue_batch": "2", "queue_triage": "TRIGGER_WATCH",
             "queue_reason": "trigger watch: the trigger has not fired, so no live contract quote is asked for", "ticker": "AAA",
             "ledger_id": f"{SESSION}_AAA_PUT", "ta_order": "2"},
            {"queue_order": "", "queue_section": "NOT_QUEUED", "queue_batch": "", "queue_triage": "", "queue_reason": "no liquid contract",
             "ticker": "BBB", "ledger_id": f"{SESSION}_BBB_CALL", "ta_order": "3"}]
    with (world["folder"] / f"triage_queue_{SESSION}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return world


def test_a_queue_batch_is_prefilled_from_the_queue_whatever_lab_batch_the_name_is_in(world):
    w = queue_world(world)
    out = tfl.build_queue_prefill(w["folder"], SESSION, batches=[1, 2], packs_folder=w["packs"], handoff_root=w["root"])
    assert [r["ticker"] for r in out[1]] == ["DDD"] and [r["ticker"] for r in out[2]] == ["AAA"]
    ddd = out[1][0]
    assert ddd["batch"] == "2" and ddd["queue_batch"] == "1" and ddd["queue_section"] == "TRADEABLE" and ddd["queue_triage"] == "FULL"
    assert ddd["deep_mine_rank"] == "1" and ddd["ledger_id"] == f"{SESSION}_DDD_PUT" and ddd["lab_rank"] == "34"     # the Lab's values, untouched


def test_a_queue_prefill_has_the_batch_prefill_columns_then_the_queue_columns(world):
    w = queue_world(world)
    out = tfl.build_queue_prefill(w["folder"], SESSION, batches=[1], packs_folder=w["packs"], handoff_root=w["root"])
    paths = tfl.write_queue_prefill(out, w["folder"], SESSION)
    sheet = list(csv.DictReader(paths[0].open(encoding="utf-8")))
    assert paths[0].name == f"triage_prefill_q1_{SESSION}.csv"
    assert list(sheet[0]) == tfl.TRIAGE_COLUMNS + tfl.EXTRA_COLUMNS + tfl.QUEUE_COLUMNS + tfl.TAIL_COLUMNS   # 25 Nov 2026 (L3): trigger age last
    plain = tfl.build_prefill(w["folder"], SESSION, batches=[2], packs_folder=w["packs"], handoff_root=w["root"])[2][0]
    same = [c for c in tfl.TRIAGE_COLUMNS + tfl.EXTRA_COLUMNS if c != "deep_mine_rank"]
    assert [sheet[0][c] for c in same] == [plain[c] for c in same]                         # the same row a Lab batch prefill gives


def test_a_trigger_watch_row_says_no_live_quote_is_asked_for(world):
    w = queue_world(world)
    row = tfl.build_queue_prefill(w["folder"], SESSION, batches=[2], packs_folder=w["packs"], handoff_root=w["root"])[2][0]
    assert row["queue_triage"] == "TRIGGER_WATCH" and "no live contract quote" in row["queue_reason"]
    note = tfl.write_queue_prefill({2: [row]}, w["folder"], SESSION)[-1].read_text(encoding="utf-8")
    assert "TRIGGER_WATCH" in note and "live-quote columns stay blank" in note and "not permission to enter" in note


def test_a_name_that_is_not_queued_is_in_no_queue_prefill(world):
    w = queue_world(world)
    out = tfl.build_queue_prefill(w["folder"], SESSION, batches=[1, 2, 3], packs_folder=w["packs"], handoff_root=w["root"])
    assert "BBB" not in [r["ticker"] for rows in out.values() for r in rows] and out[3] == []


def test_without_a_queue_file_the_queue_prefill_stops_and_says_what_to_run(world):
    with pytest.raises(FileNotFoundError, match="triage_assessment"):
        tfl.build_queue_prefill(world["folder"], SESSION, batches=[1], packs_folder=world["packs"], handoff_root=world["root"])
