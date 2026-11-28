"""Two trade plans on every card (ACK 28 Nov 2026, D1 and D2; design IV_FIXES_AND_CARD_STRATEGIES_DESIGN_20261128.md s4).

Business rules, in the trader's words:
- Every card carries a plan for the selected contract (Strategy A) and for an OTM or ATM alternative (Strategy B).
- Calls: the alternative is near OTM (abs delta 0.30-0.45), because the call wing is usually the cheap side.
- Puts: the alternative is ATM (0.45-0.55), because the insurance premium sits in the OTM put wing. An OTM put is shown
  as a labelled line only while its wing cost is unmeasured; it is never the pick.
- The alternative takes the cheapest IV among expiries that hold the move (exit session before expiry); a longer
  contract is never dropped for being longer.
- Each plan shows three payoffs at the target: IV held, 0.8x, and the crush scenario (IV rank above 50: IV falls to
  realised, never above entry). The crush test passes only if that sale still makes the governed +30% on the cost.
- The daily move that pays the theta comes from the saved theta and gamma, beside the move the market implies.
- Skew is read as a cost for the card's own side, never as a direction.
- Strategy B never changes the selected contract, the rank or the verdict. Missing is shown as missing.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_card_strategies.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_cs
"""
from __future__ import annotations

import math
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import card_strategies as cs  # noqa: E402
import multiple_matrix as mm  # noqa: E402
import trade_prep as tp  # noqa: E402

AS_OF = date(2026, 11, 25)
TP = tp.load_settings()
CS = cs.load_settings()


def inv(strike, delta, days=40, iv=0.40, kind="C", spot=100.0, spread=0.05, oi=500, gamma=0.03, theta=-0.05, bid=None, saved_iv=None):
    """A contract as the run saves it in available_contracts_both_sides: quote fields plus the raw greeks.
    Priced at `iv`; `saved_iv` stores a different IV, as a bad provider value would."""
    expiry = AS_OF + timedelta(days=days)
    mid = mm.model_value(spot, strike, days / 365, 0.04, 0.0, iv, kind)
    b = round(mid * (1 - spread / 2), 2) if bid is None else bid
    a = round(mid * (1 + spread / 2), 2)
    symbol = f"ABC{expiry:%y%m%d}{kind}{int(strike * 1000):08d}"
    return {"symbol": symbol, "strike": strike, "expiry": expiry.isoformat(), "dte": float(days), "delta": delta if kind == "C" else -delta,
            "bid": b, "ask": a, "iv": iv if saved_iv is None else saved_iv, "open_interest": oi, "volume": 50, "right": kind,
            "raw_observation": {"gamma": gamma, "theta": theta, "vega": 0.12, "implied_vol": iv if saved_iv is None else saved_iv, "quote_quality": "TWO_SIDED" if b > 0 else "ONE_SIDED"}}


CALLS = [inv(100, 0.52), inv(104, 0.40), inv(108, 0.33), inv(115, 0.20), inv(104, 0.41, days=70, iv=0.36), inv(104, 0.40, days=12)]
PUTS = [inv(100, 0.50, kind="P"), inv(96, 0.38, kind="P", iv=0.46), inv(104, 0.62, kind="P"), inv(100, 0.51, kind="P", days=70, iv=0.38)]


def name(**over):
    base = {"ticker": "ABC", "side": "CALL", "rank": 1, "spot": 100.0, "rate": 0.04, "dividend_yield": 0.0, "target": 112.0,
            "half_target": 106.0, "stop": 96.0, "trigger": 101.0, "sessions_q50": 10.0, "atr14": 2.0, "lab_side": "CALL",
            "lab_contract": CALLS[0]["symbol"], "triage_contract": CALLS[0]["symbol"], "tested": [dict(c) for c in CALLS],
            "other_side_contract": None, "forecast_vol": 0.5, "atm_iv_30d": 0.4, "iv_rank": 40.0, "hv_30d": 0.30,
            "risk_reversal": 6.4, "put_25d_iv": 33.3, "call_25d_iv": 26.9, "skew_label": "STEEP_PUT_SKEW",
            "term_structure": "BACKWARDATION", "term_ratio": 1.3, "iv_direction": "FALLING", "iv_direction_pct": -6.0,
            "wall_level": 110.0, "wall_label": "call wall", "inventory": {"CALL": [dict(c) for c in CALLS], "PUT": [dict(c) for c in PUTS]}}
    base.update(over)
    return base


def plans(**over):
    sheet = tp.prepare_name(name(**over), TP)
    return sheet, sheet["strategies"]


def test_every_card_carries_a_plan_for_the_selected_contract():
    sheet, s = plans()
    a = s["selected"]
    assert a["symbol"] == CALLS[0]["symbol"] and a["role"] == "SELECTED"
    for part in ("cost", "liquidity_tier", "side_cost", "payoff", "crush_test", "breakeven_daily_move", "entry", "exit"):
        assert part in a, part
    assert s["authority"].startswith("DISPLAY_ONLY")


def test_a_call_alternative_is_near_otm_from_the_saved_ladder():
    _, s = plans()
    b = s["alternative"]
    assert b["state"] == "PICKED" and 0.30 <= abs(b["delta"]) <= 0.45
    assert b["symbol"] != s["selected"]["symbol"]


def test_the_alternative_takes_the_cheapest_iv_expiry_that_meets_the_runway_rule():
    _, s = plans()
    b = s["alternative"]
    assert b["symbol"] == CALLS[4]["symbol"]                 # the 70-day expiry at 36% IV, not the 40-day at 40%
    assert all(c["symbol"] != CALLS[5]["symbol"] for c in [b])  # the 12-day contract expires inside the hold
    assert "lowest IV" in b["pick_basis"]


def test_a_put_alternative_is_atm_and_an_otm_put_is_never_picked_while_its_wing_cost_is_unmeasured():
    _, s = plans(side="PUT", lab_side="PUT", target=88.0, stop=104.0, lab_contract=PUTS[2]["symbol"], triage_contract=PUTS[2]["symbol"],
                 tested=[dict(c) for c in PUTS])
    b = s["alternative"]
    assert 0.45 <= abs(b["delta"]) <= 0.55
    assert s["otm_put_line"]["symbol"] == PUTS[1]["symbol"] and s["otm_put_line"]["state"] == "LINE_ONLY_WING_COST_UNMEASURED"
    assert b["side_cost"]["wing_cost_percentile"] == "UNMEASURED"


def test_if_the_alternative_is_the_selected_contract_the_next_one_in_the_band_is_shown():
    _, s = plans(lab_contract=CALLS[4]["symbol"], triage_contract=CALLS[4]["symbol"])
    b = s["alternative"]
    assert b["state"] == "SAME_AS_SELECTED_NEXT_SHOWN" and b["symbol"] != CALLS[4]["symbol"] and 0.30 <= abs(b["delta"]) <= 0.45


def test_the_alternative_never_changes_the_selected_contract_rank_or_verdict():
    before = name()
    sheet, s = plans()
    assert sheet["rank"] == before["rank"] and sheet["lab_contract"] == before["lab_contract"]
    assert s["selected"]["symbol"] == before["triage_contract"]
    assert "verdict" not in s["alternative"] and "rank" not in s["alternative"]


def test_the_crush_test_uses_realised_volatility_when_iv_rank_is_high():
    _, s = plans(iv_rank=70.0, hv_30d=0.30)
    crush = s["selected"]["payoff"]["crush"]
    assert crush["iv"] == 0.30 and "realised" in crush["basis"] and "1-year median IV is not published" in crush["basis"]
    _, low = plans(iv_rank=40.0)
    assert math.isclose(low["selected"]["payoff"]["crush"]["iv"], 0.40 * 0.8, rel_tol=1e-9)
    _, above_entry = plans(iv_rank=70.0, hv_30d=0.55)            # realised above entry IV: the crush never raises IV
    assert above_entry["selected"]["payoff"]["crush"]["iv"] == 0.40


def test_the_crush_test_passes_only_at_the_governed_profit_level():
    _, s = plans()
    a = s["selected"]
    assert a["crush_test_threshold"] == 0.30
    assert a["crush_test"] == ("PASS" if a["payoff"]["crush"]["multiple"] - 1 >= 0.30 else "FAIL")


def test_the_daily_breakeven_move_comes_from_saved_theta_and_gamma():
    _, s = plans()
    a = s["selected"]
    assert math.isclose(a["breakeven_daily_move"], math.sqrt(2 * 0.05 / 0.03), rel_tol=1e-6)
    assert math.isclose(a["implied_daily_move"], 100.0 * 0.40 / math.sqrt(252), rel_tol=1e-6)


def test_skew_is_read_as_a_cost_for_the_cards_own_side():
    _, call = plans()
    assert "discounted" in call["selected"]["side_cost"]["skew"]
    _, put = plans(side="PUT", lab_side="PUT", target=88.0, stop=104.0, lab_contract=PUTS[2]["symbol"], triage_contract=PUTS[2]["symbol"])
    assert "over calls" in put["selected"]["side_cost"]["skew"]
    for text in (call["selected"]["side_cost"]["skew"], put["selected"]["side_cost"]["skew"]):
        assert "confirm" not in text and "thesis" not in text


def test_the_exit_is_into_the_wall_for_calls_and_into_the_iv_spike_for_puts():
    _, call = plans()
    assert "call wall 110" in call["selected"]["exit"]["rule"]
    _, put = plans(side="PUT", lab_side="PUT", target=88.0, stop=104.0, lab_contract=PUTS[2]["symbol"], triage_contract=PUTS[2]["symbol"])
    assert "IV spike" in put["selected"]["exit"]["rule"]


def test_a_missing_input_is_shown_as_missing_never_as_neutral():
    _, s = plans(risk_reversal=None, skew_label="", hv_30d=None, iv_rank=70.0, inventory={})
    assert s["selected"]["side_cost"]["skew"].startswith("Skew not measured")
    assert s["alternative"]["state"] == "NO_SAVED_LADDER_FOR_THIS_SIDE"
    crush = s["selected"]["payoff"]["crush"]
    assert "realised volatility not on the files" in crush["basis"]


# ---------------------------------------------------------------- replay findings, 28 Nov 2026 (26 Nov run)
# BILL: the "lowest IV" pick was a 0.05 / 0.45 quote with a saved IV of 5%; most picks were tier C; tier reasons blank.

def test_the_alternative_prefers_a_better_liquidity_tier_before_a_lower_iv():
    thin = inv(106, 0.37, days=55, iv=0.30, oi=40)            # the lowest IV, but open interest under 100: tier C
    _, s = plans(inventory={"CALL": [dict(c) for c in CALLS] + [thin], "PUT": []})
    b = s["alternative"]
    assert b["symbol"] == CALLS[4]["symbol"] and b["liquidity_tier"] == "A" and b["liquidity_reason"] == "WITHIN_TIER_A"


def test_within_an_expiry_a_tradeable_quote_beats_one_closer_to_the_band_centre():
    wide = inv(105, 0.375, days=70, iv=0.36, spread=0.60)    # at the band centre, but a 60% spread: tier C
    _, s = plans(inventory={"CALL": [dict(c) for c in CALLS] + [wide], "PUT": []})
    assert s["alternative"]["symbol"] == CALLS[4]["symbol"]


def test_an_iv_from_a_wide_quote_is_not_used_to_rank_and_its_distance_from_the_atm_iv_is_shown():
    ladder = [inv(100, 0.52), inv(104, 0.40, spread=0.60, saved_iv=0.05), inv(104, 0.41, days=70, iv=0.36, spread=0.60)]
    _, s = plans(inventory={"CALL": ladder, "PUT": []}, lab_contract=ladder[0]["symbol"], triage_contract=ladder[0]["symbol"],
                 tested=[dict(ladder[0])])
    b = s["alternative"]
    assert b["liquidity_tier"] == "C" and b["iv_trust"] == "IV_FROM_A_TIER_C_QUOTE"
    assert b["symbol"] == ladder[2]["symbol"]                   # the IV that agrees with the ticker's ATM IV, never the 5% one
    assert "not used to rank" in b["pick_basis"] and "ATM IV" in b["pick_basis"]
    assert b["iv_vs_ticker_atm"] == round(0.36 / 0.40, 3)


def test_among_wide_quotes_an_iv_far_above_the_atm_iv_is_not_picked_either():
    # 26 Nov replay: DJT's tier C pick carried an IV 2.9x the ticker's ATM IV and failed the crush test.
    ladder = [inv(100, 0.52), inv(104, 0.38, spread=0.60, saved_iv=1.15), inv(104, 0.41, days=70, iv=0.42, spread=0.60)]
    _, s = plans(inventory={"CALL": ladder, "PUT": []}, lab_contract=ladder[0]["symbol"], triage_contract=ladder[0]["symbol"],
                 tested=[dict(ladder[0])])
    assert s["alternative"]["symbol"] == ladder[2]["symbol"]


def test_when_the_only_contract_in_the_band_is_the_selected_one_the_card_says_so():
    ladder = [inv(100, 0.52), inv(104, 0.40)]
    _, s = plans(inventory={"CALL": ladder, "PUT": []}, lab_contract=ladder[1]["symbol"], triage_contract=ladder[1]["symbol"],
                 tested=[dict(c) for c in ladder])
    assert s["alternative"]["state"] == "ONLY_THE_SELECTED_CONTRACT_IN_BAND"


# ---------------------------------------------------------------- R-D5 (ACK 28 Nov 2026): one owner of the quote filters
def test_the_alternative_uses_the_triage_assessments_own_quote_grading():
    """A quote the inventory itself marks unusable (quote_state / iv_state) is never offered, as in the triage assessment."""
    conflicted = dict(CALLS[4], quote_state="INVALID_OR_IDENTITY_CONFLICT")
    no_iv = dict(CALLS[1], iv_state="UNAVAILABLE")
    _, s = plans(inventory={"CALL": [dict(CALLS[0]), conflicted, no_iv, dict(CALLS[2])], "PUT": []})
    assert s["alternative"]["symbol"] == CALLS[2]["symbol"]
    import card_strategies, inspect
    assert "triage_assessment._quote" in inspect.getsource(card_strategies.pick_alternative)


# ---------------------------------------------------------------- contradiction reads on the plans (ACK 28 Nov 2026, R-D1)
PIN_READ = {"id": "R1_PINNED_PRICE", "state": "PARTIAL", "pin_level": 101.2, "hypothesis": "held by an event", "missing": [], "evidence": []}


def test_a_pinned_read_warns_the_plans_without_changing_a_number():
    _, plain = plans()
    _, warned = plans(reads=[PIN_READ, {"id": "R2_PAID_FOR_NEWS", "state": "FIRES"}, {"id": "R4_TARGET_ODDS", "state": "SHOWN",
                                                                                         "odds_of_reaching_pct": 3.1, "sd_moves": 1.9}])
    assert "suspected pin at 101.2" in warned["warning"] and "112" in warned["warning"]
    assert warned["selected"]["payoff"] == plain["selected"]["payoff"] and warned["alternative"]["symbol"] == plain["alternative"]["symbol"]
    assert [r["id"] for r in warned["reads"]] == ["R1_PINNED_PRICE", "R2_PAID_FOR_NEWS", "R4_TARGET_ODDS"]
    page = "\n".join(cs.markdown(warned))
    assert "suspected pin" in page and "R2_PAID_FOR_NEWS FIRES" in page and "3.1%" in page
    assert "warning" not in plain
