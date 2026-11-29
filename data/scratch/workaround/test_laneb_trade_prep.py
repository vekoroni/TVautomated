"""The trade preparation sheet (ACK 22 Nov 2026): the best names on the triage list, each with its strikes compared.

Business rules:
- The names are the top N of the merged triage list, in the triage's own order. This sheet adds no score of its own.
- For each name the contracts the Evening run tested are compared: what each pays if price reaches the target in the
  Lab's median time (multiple at target), and what move it needs for 2x, 5x and 10x.
- The run saves each tested contract's mid, spread and delta, not its IV. IV is solved from the saved mid and labelled
  so. Bid and ask are rebuilt from the mid and the spread.
- The triage's contract and the Lab's contract are always shown, whatever their rank.
- Liquidity and runway are labels, never a filter: a wide spread or an expiry before the median time is said, not hidden.
- The run saves the strike ladder for the Lab's side only. When the triage side is the other side, the sheet says the
  ladder is not available and shows the one contract the run priced on that side, if any.
- Missing is never neutral: no target, no time, no tested contracts or an unsolvable IV is named, never defaulted.
- Entry and stop are worded by the any-time rule. Nothing is written to the board, a ledger or a card.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_trade_prep.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_tp
Isolated: rows in memory and temporary files only.
"""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import multiple_matrix as mm  # noqa: E402
import trade_prep as tp  # noqa: E402

SETTINGS = tp.load_settings()


def saved(strike, days=40, iv=0.40, spot=100.0, kind="C", spread_pct=0.05, rate=0.04):
    """A contract as the run saves it: symbol, dte, delta, mid and spread as a fraction of mid. The mid is BS at `iv`."""
    mid = mm.model_value(spot, strike, days / 365, rate, 0.0, iv, kind)
    return {"symbol": f"ABC270101{kind}{int(strike * 1000):08d}", "dte": float(days), "delta": 0.3, "mid": round(mid, 4), "spread_pct": spread_pct}


EXPIRY = date(2027, 1, 1)                      # the expiry in every symbol saved() writes


def left_after(days: int, sessions: float) -> float:
    """Years left at the real exchange session `sessions` after a quote taken `days` calendar days before expiry."""
    return mm.years_left(EXPIRY, mm.exit_date(EXPIRY - timedelta(days=days), sessions))


def sold(value: float, c: dict) -> float:
    """What a sale brings on the shared engine: model value less half the spread and the closing fee."""
    return mm.exit_proceeds(value, c["bid"], c["ask"])


def name(**over):
    base = {"ticker": "ABC", "side": "CALL", "rank": 1, "spot": 100.0, "rate": 0.04, "dividend_yield": 0.0,
            "target": 112.0, "half_target": 106.0, "stop": 96.0, "trigger": 101.0, "sessions_q50": 10.0, "atr14": 2.0,
            "lab_side": "CALL", "lab_contract": "ABC270101C00105000", "triage_contract": "ABC270101C00105000",
            "tested": [saved(105), saved(110), saved(115), saved(120), saved(100), saved(125), saved(95)],
            "other_side_contract": None, "forecast_vol": 0.5, "atm_iv_30d": 0.4}
    base.update(over)
    return base


def by_symbol(sheet):
    return {c["symbol"]: c for c in sheet["contracts"]}


def test_iv_is_solved_from_the_saved_mid_and_labelled():
    price = mm.model_value(100, 110, 40 / 365, 0.04, 0.0, 0.37, "C")
    assert tp.implied_vol(price, 100, 110, 40 / 365, 0.04, 0.0, "C", SETTINGS) == pytest.approx(0.37, abs=0.002)
    assert tp.implied_vol(0.01, 100, 80, 40 / 365, 0.04, 0.0, "C", SETTINGS) is None        # under intrinsic value: no IV exists
    contract = by_symbol(tp.prepare_name(name(), SETTINGS))["ABC270101C00110000"]
    assert contract["iv"] == pytest.approx(0.40, abs=0.003) and contract["iv_basis"] == "solved from the saved mid"


def test_bid_and_ask_are_rebuilt_from_the_mid_and_the_spread():
    contract = by_symbol(tp.prepare_name(name(), SETTINGS))["ABC270101C00110000"]
    mid = saved(110)["mid"]
    assert contract["ask"] == pytest.approx(mid * 1.025, abs=0.002) and contract["bid"] == pytest.approx(mid * 0.975, abs=0.002)


def test_each_contract_shows_what_it_pays_at_the_target_in_the_median_time():
    sheet = tp.prepare_name(name(), SETTINGS)
    c = by_symbol(sheet)["ABC270101C00110000"]
    value = mm.model_value(112.0, 110.0, left_after(40, 10), 0.04, 0.0, c["iv"], "C")
    assert c["multiple_at_target"] == pytest.approx(sold(value, c) / mm.entry_cost(c["ask"]), abs=0.01)   # the card's own basis
    assert c["cost"] == pytest.approx(mm.entry_cost(c["ask"]), abs=0.0001)                                # the ask plus the opening fee
    assert c["multiple_at_half_target"] < c["multiple_at_target"]
    assert "IV held" in sheet["basis"] and "10 sessions" in sheet["basis"] and "no probability" in sheet["basis"]


def test_contracts_are_ordered_by_multiple_at_target_and_the_triage_and_lab_contracts_are_always_shown():
    many = name(tested=[saved(k) for k in (90, 95, 100, 105, 110, 115, 120, 125, 130)], lab_contract="ABC270101C00090000",
                triage_contract="ABC270101C00095000")
    sheet = tp.prepare_name(many, SETTINGS)
    shown = sheet["contracts"]
    ranked = [c for c in shown if not c["roles"]]
    assert [c["multiple_at_target"] for c in ranked] == sorted((c["multiple_at_target"] for c in ranked), reverse=True)
    assert len(ranked) <= SETTINGS["contracts_shown_per_name"]
    roles = {c["symbol"]: c["roles"] for c in shown}
    assert "LAB" in roles["ABC270101C00090000"] and "TRIAGE" in roles["ABC270101C00095000"]


def test_liquidity_and_runway_are_labels_never_a_filter():
    wide = name(tested=[saved(110, spread_pct=0.45), saved(115, days=8)], lab_contract="", triage_contract="")
    shown = by_symbol(tp.prepare_name(wide, SETTINGS))
    assert "SPREAD_OVER_20_PCT" in shown["ABC270101C00110000"]["flags"]
    assert "EXPIRES_BEFORE_MEDIAN_TIME" in shown["ABC270101C00115000"]["flags"]
    assert shown["ABC270101C00115000"]["multiple_at_target"] is not None                    # still priced, at expiry value


def test_the_other_side_has_no_ladder_and_the_sheet_says_so():
    other = name(side="PUT", target=90.0, half_target=95.0, stop=104.0, trigger=99.0, triage_contract="ABC270101P00095000",
                 other_side_contract={"symbol": "ABC270101P00095000", "bid": 1.9, "ask": 2.1, "iv": 0.42, "dte": 40.0})
    sheet = tp.prepare_name(other, SETTINGS)
    assert sheet["ladder_state"] == "LADDER_SAVED_FOR_THE_LAB_SIDE_ONLY"
    assert [c["symbol"] for c in sheet["contracts"]] == ["ABC270101P00095000"] and sheet["contracts"][0]["iv_basis"] == "as saved by the run"
    none = tp.prepare_name(dict(other, other_side_contract=None), SETTINGS)
    assert none["contracts"] == [] and none["ladder_state"] == "LADDER_SAVED_FOR_THE_LAB_SIDE_ONLY"


def test_a_missing_input_is_named_and_nothing_is_priced_on_a_guess():
    assert tp.prepare_name(name(target=None), SETTINGS)["state"] == "NO_TARGET"
    assert tp.prepare_name(name(sessions_q50=None), SETTINGS)["state"] == "NO_MEDIAN_TIME"
    assert tp.prepare_name(name(tested=[]), SETTINGS)["ladder_state"] == "NO_TESTED_CONTRACTS_SAVED"
    assert tp.prepare_name(name(spot=None), SETTINGS)["state"] == "NO_SPOT"
    assert all(tp.prepare_name(name(**{k: None}), SETTINGS)["contracts"] == [] for k in ("target", "sessions_q50", "spot"))


def test_entry_and_stop_are_worded_by_the_any_time_rule_and_iv_is_set_beside_the_forecast():
    sheet = tp.prepare_name(name(), SETTINGS)
    assert sheet["entry_wording"] == "price at or above 101 (any time, accepted: 2x5m closes or held retest)"
    assert sheet["stop_wording"] == "price trades below 96 (intraday, buffer 0.25 ATR)" and sheet["stop_line"] == 95.5
    assert sheet["iv_vs_forecast"] == pytest.approx(0.8, abs=0.001)                         # IV 40% against a 50% forecast
    assert tp.prepare_name(name(forecast_vol=None), SETTINGS)["iv_vs_forecast"] is None


def test_the_names_are_the_top_of_the_triage_list_in_its_own_order():
    merged = [{"rolling_rank": "3", "ticker": "CCC", "side": "PUT"}, {"rolling_rank": "1", "ticker": "AAA", "side": "CALL"},
              {"rolling_rank": "2", "ticker": "BBB", "side": "PUT"}, {"rolling_rank": "", "ticker": "ZZZ", "side": "CALL"}]
    assert [r["ticker"] for r in tp.pick(merged, 2)] == ["AAA", "BBB"]
    assert [r["ticker"] for r in tp.pick(merged, 10)] == ["AAA", "BBB", "CCC"]             # a row with no rank is not picked


def test_the_sheet_is_written_as_one_page_and_one_table(tmp_path):
    sheets = [tp.prepare_name(name(), SETTINGS), tp.prepare_name(name(ticker="XYZ", rank=2, target=None), SETTINGS)]
    md, table = tp.write_sheet(sheets, tmp_path, "2026-11-23")
    text = md.read_text(encoding="utf-8")
    assert md.name == "trade_prep_2026-11-23.md" and table.name == "trade_prep_2026-11-23.csv"
    assert "## 1. ABC CALL" in text and "## 2. XYZ CALL" in text and "NO_TARGET" in text and "15:50" not in text
    assert "ABC270101C00110000" in table.read_text(encoding="utf-8")


# ---------------------------------------------------------------- ACK 22 Nov 2026: IV rank, and the realistic sale price
# "If the stock does exactly what I expect, by the time I expect it, what could I realistically sell this option for?"
def test_each_contract_shows_what_it_could_be_sold_for_if_the_stock_does_what_is_expected():
    c = by_symbol(tp.prepare_name(name(), SETTINGS))["ABC270101C00110000"]
    left = left_after(40, 10)
    held = sold(mm.model_value(112.0, 110.0, left, 0.04, 0.0, c["iv"], "C"), c)
    lower = sold(mm.model_value(112.0, 110.0, left, 0.04, 0.0, c["iv"] * 0.8, "C"), c)       # the governed lower-IV stress
    assert c["sale_at_target"] == pytest.approx(held, abs=0.01)                    # model value less half the spread and the closing fee
    assert c["sale_at_target_iv_down"] == pytest.approx(lower, abs=0.01) and c["sale_at_target_iv_down"] < c["sale_at_target"]
    assert c["sale_at_half_target"] < c["sale_at_target"]
    assert c["multiple_at_target"] == pytest.approx(c["sale_at_target"] / c["cost"], abs=0.02)  # the same sale over what was paid


def test_a_sale_price_is_never_below_zero_and_is_blank_when_it_cannot_be_priced():
    far = name(tested=[saved(115, days=12)], lab_contract="", triage_contract="")     # expires worthless before the median time
    c = tp.prepare_name(far, SETTINGS)["contracts"][0]
    assert c["sale_at_target"] == 0.0 and c["sale_at_target_iv_down"] == 0.0
    unsolved = name(tested=[{"symbol": "ABC270101C00080000", "dte": 40.0, "delta": 0.9, "mid": 0.01, "spread_pct": 0.05}], lab_contract="", triage_contract="")
    priced = tp._priced(unsolved["tested"][0], unsolved, SETTINGS, mm.load_settings())
    assert priced["sale_at_target"] is None and "IV_NOT_SOLVED" in priced["flags"]


@pytest.mark.parametrize("bad_iv", [0.0, -0.1, "0"])
def test_a_saved_iv_of_zero_or_less_is_unavailable_and_the_contract_is_not_priced(bad_iv):
    # Codex promotion review, 22 Nov 2026 (NXT): a saved IV of 0 was labelled "as saved by the run" and a sale price was shown.
    # ACK 22 Nov: a zero or negative saved IV is the provider saying it has none. It is never priced and never replaced by a solved one.
    quote = dict(saved(110), bid=2.0, ask=2.2, iv=bad_iv)
    one = name(tested=[quote], lab_contract="", triage_contract="")
    priced = tp._priced(quote, one, SETTINGS, mm.load_settings())
    assert "IV_UNAVAILABLE_AS_SAVED" in priced["flags"] and priced["iv"] is None and priced["iv_basis"] == "saved IV is zero or negative: unavailable"
    for field in ("sale_at_target", "sale_at_half_target", "sale_at_target_iv_down", "multiple_at_target", "multiple_at_half_target", "pricing", "cost"):
        assert priced[field] is None, field
    assert priced["mm_2x"] == priced["mm_5x"] == priced["mm_10x"] == ""
    assert priced["bid"] == 2.0 and priced["ask"] == 2.2                       # the saved quote is still shown
    lab = dict(one, lab_contract=quote["symbol"])                              # the Lab's own contract stays on the sheet, labelled
    shown = tp.prepare_name(lab, SETTINGS)["contracts"]
    assert [c["symbol"] for c in shown] == [quote["symbol"]] and "IV_UNAVAILABLE_AS_SAVED" in shown[0]["flags"] and shown[0]["sale_at_target"] is None


def test_a_missing_saved_iv_is_still_solved_from_the_mid_and_a_good_one_is_used_as_saved():
    quote = dict(saved(110), bid=2.0, ask=2.2)
    one = name(tested=[quote], lab_contract="", triage_contract="")
    missing = tp._priced(dict(quote, iv=None), one, SETTINGS, mm.load_settings())
    assert missing["iv_basis"] == "solved from the saved mid" and missing["sale_at_target"] is not None
    good = tp._priced(dict(quote, iv=0.45), one, SETTINGS, mm.load_settings())
    assert good["iv"] == 0.45 and good["iv_basis"] == "as saved by the run" and good["sale_at_target"] is not None


def test_the_sheet_states_the_iv_rank_with_how_much_history_stands_behind_it():
    sheet = tp.prepare_name(name(iv_rank=73.7, iv_percentile=0.847, iv_label="EXPENSIVE", iv_history_state="SHORT_HISTORY", iv_history_samples=118.0), SETTINGS)
    assert sheet["iv_rank"] == 73.7 and sheet["iv_history_state"] == "SHORT_HISTORY"
    none = tp.prepare_name(name(), SETTINGS)
    assert none["iv_rank"] is None                                                # not on the files: blank, never 50


def test_the_page_answers_the_question_in_dollars_and_shows_iv_rank(tmp_path):
    sheets = [tp.prepare_name(name(iv_rank=73.7, iv_percentile=0.847, iv_label="EXPENSIVE", iv_history_state="SHORT_HISTORY", iv_history_samples=118.0), SETTINGS)]
    md, table = tp.write_sheet(sheets, tmp_path, "2026-11-23", market={"vix_level": 35.89, "vix_structure_label": "BACKWARDATION"})
    text = md.read_text(encoding="utf-8")
    assert "IV rank 73.7" in text and "118 samples" in text and "SHORT_HISTORY" in text and "EXPENSIVE" in text
    assert "Sell at target" in text and "Sell at target, IV x0.8" in text and "Cost (ask + fee)" in text
    assert "VIX 35.89" in text and "BACKWARDATION" in text
    assert "sale_at_target_iv_down" in table.read_text(encoding="utf-8").splitlines()[0]


# ---------------------------------------------------------------- ACK 22 Nov 2026: the think-tank what-ifs
# "the think tank mentality is missing like what if": every name carries the same what-if questions, each answered
# with a number from the data, or left on the page as an open question. None is dropped.
WHAT_IF_IDS = ["late", "half_move", "iv_falls", "stops_at_wall", "other_side_right", "macro_flips", "different_strike", "bigger_move",
               "nothing_happens", "do_nothing"]


def what_ifs(sheet):
    return {item["id"]: item for item in sheet["what_ifs"]}


def test_every_name_carries_the_same_what_if_questions_in_the_same_order():
    sheet = tp.prepare_name(name(wall_level=108.0, wall_label="52-week high"), SETTINGS)
    assert [item["id"] for item in sheet["what_ifs"]] == WHAT_IF_IDS
    assert sheet["what_if_contract"] == "ABC270101C00105000"                       # the triage's contract carries the block
    assert all(item["question"].startswith("What if") and item["answer"] and item["state"] in ("ANSWERED", "OPEN") for item in sheet["what_ifs"])


def test_a_late_move_and_no_move_are_priced_and_cost_time():
    sheet = tp.prepare_name(name(), SETTINGS)
    c = by_symbol(sheet)["ABC270101C00105000"]
    w = what_ifs(sheet)
    assert w["late"]["value"] < c["sale_at_target"] and "20 sessions" in w["late"]["answer"]
    assert w["nothing_happens"]["value"] < c["ask"] and w["nothing_happens"]["state"] == "ANSWERED"
    assert w["half_move"]["value"] == c["sale_at_half_target"] and w["iv_falls"]["value"] == c["sale_at_target_iv_down"]


def test_the_wall_is_priced_when_the_files_hold_one_and_is_an_open_question_when_they_do_not():
    with_wall = what_ifs(tp.prepare_name(name(wall_level=108.0, wall_label="52-week high"), SETTINGS))["stops_at_wall"]
    assert with_wall["state"] == "ANSWERED" and "108" in with_wall["answer"] and "52-week high" in with_wall["answer"]
    without = what_ifs(tp.prepare_name(name(), SETTINGS))["stops_at_wall"]
    assert without["state"] == "OPEN" and without["value"] is None


def test_the_other_side_being_right_is_the_loss_at_the_stop():
    sheet = tp.prepare_name(name(), SETTINGS)
    w = what_ifs(sheet)["other_side_right"]
    cost = by_symbol(sheet)["ABC270101C00105000"]["ask"]
    assert w["state"] == "ANSWERED" and w["value"] < cost and "95.5" in w["answer"] and "loss" in w["answer"]
    assert what_ifs(tp.prepare_name(name(stop=None), SETTINGS))["other_side_right"]["state"] == "OPEN"


def test_a_bigger_move_shows_two_and_three_sd_and_what_five_and_ten_times_need():
    answer = what_ifs(tp.prepare_name(name(), SETTINGS))["bigger_move"]["answer"]
    assert "2 SD" in answer and "3 SD" in answer and "5x" in answer and "10x" in answer


def test_questions_the_sheet_cannot_answer_stay_on_the_page_as_open():
    one = name(side="PUT", target=90.0, half_target=95.0, stop=104.0, trigger=99.0, triage_contract="ABC270101P00095000",
               other_side_contract={"symbol": "ABC270101P00095000", "bid": 1.9, "ask": 2.1, "iv": 0.42, "dte": 40.0})
    w = what_ifs(tp.prepare_name(one, SETTINGS))
    assert w["different_strike"]["state"] == "OPEN" and w["macro_flips"]["state"] == "OPEN"
    unpriced = tp.prepare_name(name(target=None), SETTINGS)
    assert [item["id"] for item in unpriced["what_ifs"]] == WHAT_IF_IDS and all(item["state"] == "OPEN" for item in unpriced["what_ifs"])


def test_the_page_shows_the_what_if_block_for_every_name(tmp_path):
    md, _ = tp.write_sheet([tp.prepare_name(name(), SETTINGS), tp.prepare_name(name(ticker="XYZ", rank=2, target=None), SETTINGS)], tmp_path, "2026-11-23")
    text = md.read_text(encoding="utf-8")
    assert text.count("**What if**") == 2 and text.count("What if the move comes late") == 2
    assert "Open question" in text and "What if we do nothing" in text


# ---------------------------------------------------------------- ACK 22 Nov 2026: one pricer, the Evening card's own
def test_the_sheet_holds_no_pricing_formula_and_reproduces_a_published_card_case():
    source = Path(tp.__file__).read_text(encoding="utf-8")
    assert "bs_price" not in source and "calendar_days_per_session" not in source and "NormalDist" not in source
    # ADM261218P00067500, run 20261121_222919, card case TARGET_IF_REACHED at checkpoint 9 sessions:
    # spot 63.4428, IV 0.2994, rate 0.0391, dividend 0.030984657, quote 2.45 / 2.55 on 2026-11-20 (28 days to expiry).
    adm = {"ticker": "ADM", "side": "PUT", "rank": 1, "spot": 66.95, "rate": 0.0391, "dividend_yield": 0.030984657, "target": 63.4428,
           "half_target": None, "stop": 73.41, "trigger": None, "sessions_q50": 9.0, "atr14": None, "lab_side": "PUT",
           "lab_contract": "ADM261218P00067500", "triage_contract": "", "other_side_contract": None, "forecast_vol": None, "atm_iv_30d": None,
           "tested": [{"symbol": "ADM261218P00067500", "dte": 28.0, "delta": -0.5, "bid": 2.45, "ask": 2.55, "iv": 0.2994}]}
    c = tp.prepare_name(adm, SETTINGS)["contracts"][0]
    left = mm.years_left(date(2026, 12, 18), mm.exit_date(date(2026, 11, 20), 9))
    value = mm.model_value(63.4428, 67.5, left, 0.0391, 0.030984657, 0.2994, "P", "ADM")
    assert c["cost"] == pytest.approx(2.561, abs=0.0005)                                    # the card: entry 256.10 per contract
    assert c["sale_at_target"] == pytest.approx(mm.exit_proceeds(value, 2.45, 2.55), abs=0.006)
    assert c["iv_basis"] == "as saved by the run"
