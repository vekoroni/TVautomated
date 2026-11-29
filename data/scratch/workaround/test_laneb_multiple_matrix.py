"""AVS-ENH-2026-11-21 Part C, E-02 / E-03 / E-08 (ACK approved 21 Nov 2026): what a contract needs to pay 2x, 5x, 10x.

v2, ACK 22 Nov 2026: "switch trade prep and multiple matrix to the shared pricer". v1 had its own Black-Scholes formula
and disagreed with the Evening card. Every price and cost now comes from the one valuation engine,
domain\\option_valuation.py.

Business rules:
- One pricer. The model value is the shared engine's (American for stock and ETF options). The same case gives the
  same number as the Evening card.
- Time left is actual calendar days from the exit date to expiry, over 365. The exit date is the real XNYS session that
  many sessions after the quote date; holidays are skipped. Not 1.4 days a session.
- Bought at the ask plus the opening fee. Sold at the model value less half the spread, less the closing fee.
- IV is stressed by the governed ratio (0.8x lower, 1.25x higher), not by a fixed number of points.
- E-02 one SD move = spot x IV x sqrt(sessions / 252); strike, target and stop as a distance in SD.
- E-03 breakeven daily move, the IV / 16 rule, and the measured ATR14 beside it.
- E-08 the grid: stock move in SD in the option's favour x IV stress x sessions held; each cell a multiple of what was
  paid. The sheet names the least demanding cell that reaches 2x, 5x and 10x, or says the grid does not reach it.
- Advisory columns only. Missing is never neutral. No probabilities.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_multiple_matrix.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_mm
Isolated: numbers in memory and temporary files only.
"""
from __future__ import annotations

import json
import math
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import multiple_matrix as mm  # noqa: E402
from domain import option_valuation as ov  # noqa: E402

SETTINGS = mm.load_settings()


def contract(**over):
    base = {"symbol": "ABC261218C00115000", "spot": 100.0, "bid": 0.68, "ask": 0.72, "iv": 0.40, "as_of": "2026-11-18",
            "rate": 0.04, "dividend_yield": 0.0, "target": 112.0, "stop": 96.0, "atr14": 2.0}
    base.update(over)
    return base


def grid(result):
    return json.loads(result["mm_grid_json"])


def cell(result, sd, iv_multiple, sessions):
    return next(c for c in grid(result) if (c["sd"], c["iv_multiple"], c["sessions"]) == (sd, iv_multiple, sessions))


# ---------------------------------------------------------------- one pricer, the card's own
def test_the_model_value_is_the_shared_engines_and_matches_a_published_card_cell():
    # ADM261218P00067500, run 20261121_222919, TARGET_IF_REACHED at checkpoint 1 (exit 2026-11-23): the card says 4.6516995227633595
    years = (date(2026, 12, 18) - date(2026, 11, 23)).days / 365
    value = mm.model_value(63.4428, 67.5, years, 0.0391, 0.030984657, 0.2994, "P", "ADM")
    assert value == pytest.approx(4.6516995227633595, abs=1e-9)
    assert value == ov.option_value("PUT", 63.4428, 67.5, years, 0.2994, rate=0.0391, dividend_yield=0.030984657, style="AMERICAN")["value"]


def test_entry_and_exit_costs_are_the_shared_engines():
    assert mm.entry_cost(2.55) == ov.entry_cost_usd_per_share(2.55) and mm.entry_cost(2.55) > 2.55          # the ask plus the opening fee
    assert mm.exit_proceeds(4.65, 2.45, 2.55) == ov.exit_proceeds_usd_per_share(4.65, bid=2.45, ask=2.55)
    assert mm.exit_proceeds(4.65, 2.45, 2.55) < 4.65 - 0.05                                                 # half the spread and the closing fee
    assert mm.exit_proceeds(0.0, 2.45, 2.55) == 0.0                                                         # a worthless option is not sold below zero


def test_the_exit_date_is_a_real_exchange_session_and_time_left_is_calendar_days_over_365():
    assert mm.exit_date(date(2026, 11, 20), 1) == date(2026, 11, 23)        # Friday to Monday
    assert mm.exit_date(date(2026, 11, 25), 1) == date(2026, 11, 27)        # Thanksgiving is skipped
    assert mm.exit_date(date(2026, 11, 20), 3) == date(2026, 11, 25)
    assert mm.years_left(date(2026, 12, 18), date(2026, 11, 23)) == pytest.approx(25 / 365)
    assert mm.years_left(date(2026, 12, 18), date(2026, 12, 21)) == 0.0     # past expiry: no time left, never negative


def test_iv_is_stressed_by_the_governed_ratio_not_by_points():
    assert mm.iv_multiples() == [0.8, 1.0, 1.25]


# ---------------------------------------------------------------- E-02
def test_one_sd_is_spot_times_iv_times_root_time():
    out = mm.contract_metrics(contract(), SETTINGS)
    assert out["mm_state"] == "OK"
    assert float(out["sd_1d_usd"]) == pytest.approx(100 * 0.40 / math.sqrt(252), abs=0.01)
    assert float(out["sd_10d_usd"]) == pytest.approx(100 * 0.40 * math.sqrt(10 / 252), abs=0.01)


def test_strike_target_and_stop_are_stated_in_sd():
    out = mm.contract_metrics(contract(), SETTINGS)
    sd10 = 100 * 0.40 * math.sqrt(10 / 252)
    assert float(out["strike_dist_sd10d"]) == pytest.approx(15 / sd10, abs=0.01)
    assert float(out["target_dist_sd10d"]) == pytest.approx(12 / sd10, abs=0.01)
    assert float(out["stop_dist_sd10d"]) == pytest.approx(4 / sd10, abs=0.01)
    no_levels = mm.contract_metrics(contract(target=None, stop=""), SETTINGS)
    assert no_levels["target_dist_sd10d"] == "" and no_levels["stop_dist_sd10d"] == "" and no_levels["mm_state"] == "OK"


# ---------------------------------------------------------------- E-03
def test_breakeven_daily_move_is_set_beside_the_measured_range():
    out = mm.contract_metrics(contract(), SETTINGS)
    # the decay is over the real gap to the next session (one calendar day from a Wednesday), on the engine's 365-day clock
    assert float(out["breakeven_daily_move_usd"]) == pytest.approx(100 * 0.40 * math.sqrt(1 / 365), rel=0.05)
    friday = mm.contract_metrics(contract(as_of="2026-11-20"), SETTINGS)                          # three days of decay to Monday
    assert float(friday["breakeven_daily_move_usd"]) > float(out["breakeven_daily_move_usd"]) * 1.5
    assert float(out["iv_over_16_pct"]) == pytest.approx(2.5, abs=0.01)
    assert float(out["atr14_vs_breakeven"]) == pytest.approx(2.0 / float(out["breakeven_daily_move_usd"]), abs=0.02)
    assert mm.contract_metrics(contract(atr14=None), SETTINGS)["atr14_vs_breakeven"] == ""        # no ATR: blank, not 1


# ---------------------------------------------------------------- E-08
def test_the_grid_has_one_cell_for_every_move_iv_stress_and_holding_time():
    cells = grid(mm.contract_metrics(contract(), SETTINGS))
    assert len(cells) == len(SETTINGS["sd_moves"]) * 3 * len(SETTINGS["sessions_held"])
    assert all(set(c) >= {"sd", "iv_multiple", "sessions", "exit_date", "spot", "value", "multiple"} for c in cells)
    assert {c["exit_date"] for c in cells if c["sessions"] == 3} == {"2026-11-23"}               # 18 Nov + 3 sessions


def test_a_bigger_move_or_higher_iv_pays_more():
    out = mm.contract_metrics(contract(), SETTINGS)
    assert cell(out, 1, 1.0, 3)["multiple"] < cell(out, 2, 1.0, 3)["multiple"] < cell(out, 3, 1.0, 3)["multiple"]
    assert cell(out, 2, 0.8, 3)["multiple"] < cell(out, 2, 1.0, 3)["multiple"] < cell(out, 2, 1.25, 3)["multiple"]


def test_the_move_is_in_the_options_favour_up_for_a_call_down_for_a_put():
    call = mm.contract_metrics(contract(), SETTINGS)
    put = mm.contract_metrics(contract(symbol="ABC261218P00085000"), SETTINGS)
    assert cell(call, 2, 1.0, 3)["spot"] > 100 > cell(put, 2, 1.0, 3)["spot"]
    assert cell(put, 3, 1.0, 3)["multiple"] > cell(put, 1, 1.0, 3)["multiple"]


def test_each_multiple_is_what_the_sale_brings_over_what_was_paid():
    tight = mm.contract_metrics(contract(bid=0.70, ask=0.70), SETTINGS)
    wide = mm.contract_metrics(contract(bid=0.60, ask=0.80), SETTINGS)
    a, b = cell(tight, 2, 1.0, 3), cell(wide, 2, 1.0, 3)
    assert a["multiple"] == pytest.approx(ov.exit_proceeds_usd_per_share(a["value"], bid=0.70, ask=0.70) / ov.entry_cost_usd_per_share(0.70), abs=0.01)
    assert b["multiple"] == pytest.approx(ov.exit_proceeds_usd_per_share(b["value"], bid=0.60, ask=0.80) / ov.entry_cost_usd_per_share(0.80), abs=0.01)
    assert b["multiple"] < a["multiple"]


def test_the_sheet_names_the_least_demanding_cell_for_each_multiple_or_says_it_is_not_reached():
    out = mm.contract_metrics(contract(), SETTINGS)
    reached = [c for c in grid(out) if c["multiple"] >= 2]
    least = min(reached, key=lambda c: (c["sd"], c["iv_multiple"], -c["sessions"]))
    assert out["mm_2x"] == f"+{least['sd']} SD, IV x{least['iv_multiple']:g}, {least['sessions']} sessions = {least['multiple']:.1f}x"
    deep = mm.contract_metrics(contract(symbol="ABC261218C00080000", bid=20.4, ask=20.6), SETTINGS)   # deep in the money
    assert deep["mm_10x"] == "not reached in the grid"
    assert float(out["mm_max_multiple"]) == pytest.approx(max(c["multiple"] for c in grid(out)), abs=0.05)


def test_a_missing_input_is_named_and_leaves_every_number_blank():
    for change, state in (({"iv": None}, "NO_IV"), ({"ask": ""}, "NO_QUOTE"), ({"spot": None}, "NO_SPOT"),
                          ({"symbol": ""}, "NO_CONTRACT"), ({"as_of": "2027-01-04"}, "EXPIRED"), ({"ask": 0, "bid": 0}, "NO_QUOTE")):
        out = mm.contract_metrics(contract(**change), SETTINGS)
        assert out["mm_state"] == state, change
        assert all(out[column] == "" for column in mm.MM_COLUMNS if column not in ("mm_state", "mm_basis")), change


def test_the_grid_comes_from_the_settings_file(tmp_path):
    custom = dict(SETTINGS, sd_moves=[1, 4], sessions_held=[5])
    path = tmp_path / "s.json"
    path.write_text(json.dumps(custom), encoding="utf-8")
    cells = grid(mm.contract_metrics(contract(), mm.load_settings(path)))
    assert [(c["sd"], c["iv_multiple"], c["sessions"]) for c in cells] == [(1, 0.8, 5), (1, 1.0, 5), (1, 1.25, 5), (4, 0.8, 5), (4, 1.0, 5), (4, 1.25, 5)]


def test_the_basis_says_what_was_assumed_and_that_no_probability_is_given():
    basis = mm.contract_metrics(contract(), SETTINGS)["mm_basis"]
    for phrase in ("shared valuation engine", "saved IV", "ask", "opening fee", "half the spread", "closing fee", "x0.8", "x1.25",
                   "actual exchange session", "no probability"):
        assert phrase in basis, phrase


def test_this_module_holds_no_pricing_formula_of_its_own():
    source = Path(mm.__file__).read_text(encoding="utf-8")
    assert "NormalDist" not in source and "math.log" not in source and "def bs_price" not in source
    assert "option_valuation.option_value" in source
