"""AVS-ENH-2026-11-21 Part C, E-02 / E-03 / E-08 (ACK approved 21 Nov 2026): what a contract needs to pay 2x, 5x, 10x.

Business rules:
- E-02 Standard-deviation units. One SD move = spot x IV x sqrt(sessions / 252). The strike, the target and the stop
  are each stated as a distance in SD over a named number of sessions.
- E-03 Breakeven daily move. sqrt(2 x theta / gamma) per session, and the IV / 16 rule of thumb, set beside the
  measured ATR14 when the pack has one.
- E-08 Multiple Matrix. The contract is repriced over stock move (in SD, in the option's favour) x IV change x sessions
  held. Each cell is a multiple of the premium paid: bought at the ask, sold at the model price less half the spread.
  The sheet names the least demanding cell that reaches 2x, 5x and 10x, or says the grid does not reach it.
- Advisory columns only. Nothing here ranks, gates or removes a name.
- Missing is never neutral: no IV, no quote or no spot gives a named state and blank numbers, never a default.
- The grid (SD moves, IV changes, sessions) lives in multiple_matrix_settings.json, not in the code.
- No probabilities: how often a cell happens needs the weekend evidence tables (E-05 to E-07), which are not built.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_multiple_matrix.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_mm
Isolated: numbers in memory and temporary files only.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import multiple_matrix as mm  # noqa: E402

SETTINGS = mm.load_settings()


def contract(**over):
    base = {"symbol": "ABC261218C00115000", "spot": 100.0, "bid": 0.68, "ask": 0.72, "iv": 0.40, "as_of": "2026-11-18",
            "rate": 0.04, "dividend_yield": 0.0, "target": 112.0, "stop": 96.0, "atr14": 2.0}
    base.update(over)
    return base


def grid(result):
    return json.loads(result["mm_grid_json"])


def cell(result, sd, iv_pts, sessions):
    return next(c for c in grid(result) if (c["sd"], c["iv_pts"], c["sessions"]) == (sd, iv_pts, sessions))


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
    assert float(out["breakeven_daily_move_usd"]) == pytest.approx(100 * 0.40 / math.sqrt(252), rel=0.08)
    assert float(out["iv_over_16_pct"]) == pytest.approx(2.5, abs=0.01)
    assert float(out["atr14_vs_breakeven"]) == pytest.approx(2.0 / float(out["breakeven_daily_move_usd"]), abs=0.02)
    assert mm.contract_metrics(contract(atr14=None), SETTINGS)["atr14_vs_breakeven"] == ""        # no ATR: blank, not 1


# ---------------------------------------------------------------- E-08
def test_the_grid_has_one_cell_for_every_move_iv_change_and_holding_time():
    cells = grid(mm.contract_metrics(contract(), SETTINGS))
    assert len(cells) == len(SETTINGS["sd_moves"]) * len(SETTINGS["iv_changes_pts"]) * len(SETTINGS["sessions_held"])
    assert all(set(c) >= {"sd", "iv_pts", "sessions", "spot", "value", "multiple"} for c in cells)


def test_a_bigger_move_or_higher_iv_pays_more():
    out = mm.contract_metrics(contract(), SETTINGS)
    assert cell(out, 1, 0, 3)["multiple"] < cell(out, 2, 0, 3)["multiple"] < cell(out, 3, 0, 3)["multiple"]
    assert cell(out, 2, -10, 3)["multiple"] < cell(out, 2, 0, 3)["multiple"] < cell(out, 2, 12, 3)["multiple"]


def test_the_move_is_in_the_options_favour_up_for_a_call_down_for_a_put():
    call = mm.contract_metrics(contract(), SETTINGS)
    put = mm.contract_metrics(contract(symbol="ABC261218P00085000"), SETTINGS)
    assert cell(call, 2, 0, 3)["spot"] > 100 > cell(put, 2, 0, 3)["spot"]
    assert cell(put, 3, 0, 3)["multiple"] > cell(put, 1, 0, 3)["multiple"]


def test_the_multiple_is_bought_at_the_ask_and_sold_less_half_the_spread():
    tight = mm.contract_metrics(contract(bid=0.70, ask=0.70), SETTINGS)
    wide = mm.contract_metrics(contract(bid=0.60, ask=0.80), SETTINGS)
    a, b = cell(tight, 2, 0, 3), cell(wide, 2, 0, 3)
    assert a["multiple"] == pytest.approx(a["value"] / 0.70, abs=0.02)
    assert b["multiple"] == pytest.approx((b["value"] - 0.10) / 0.80, abs=0.02)
    assert b["multiple"] < a["multiple"]


def test_the_sheet_names_the_least_demanding_cell_for_each_multiple_or_says_it_is_not_reached():
    out = mm.contract_metrics(contract(), SETTINGS)
    reached = [c for c in grid(out) if c["multiple"] >= 2]
    least = min(reached, key=lambda c: (c["sd"], c["iv_pts"], -c["sessions"]))
    assert out["mm_2x"] == f"+{least['sd']} SD, IV {least['iv_pts']:+d} pts, {least['sessions']} sessions = {least['multiple']:.1f}x"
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
    custom = dict(SETTINGS, sd_moves=[1, 4], iv_changes_pts=[0], sessions_held=[5])
    path = tmp_path / "s.json"
    path.write_text(json.dumps(custom), encoding="utf-8")
    cells = grid(mm.contract_metrics(contract(), mm.load_settings(path)))
    assert [(c["sd"], c["iv_pts"], c["sessions"]) for c in cells] == [(1, 0, 5), (4, 0, 5)]


def test_the_basis_says_what_was_assumed_and_that_no_probability_is_given():
    basis = mm.contract_metrics(contract(), SETTINGS)["mm_basis"]
    for phrase in ("Black-Scholes", "saved IV", "ask", "half the spread", "no probability"):
        assert phrase in basis


def test_the_model_reprices_the_briefs_example_contract_at_its_quoted_premium():
    # brief example: S 100, IV 40%, 30 days, 115 call quoted 0.70
    price = mm.bs_price(100, 115, 30 / 365, 0.04, 0.0, 0.40, "C")
    assert price == pytest.approx(0.70, abs=0.01)
