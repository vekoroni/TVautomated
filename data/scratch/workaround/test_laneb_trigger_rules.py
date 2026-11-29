"""The any-time trigger rule (ACK 22 Nov 2026): a level plus acceptance, at any time in the session.

Replaces the 15:50 ET / daily-close trigger rule. The close-only entry rule was dropped on 18 Oct 2026 and the
daily-close trigger was declared flawed on 20 Oct 2026: a trade can be entered or exited at any time in the session once
its criteria are met; the aim is to get in before the herd and sell to the herd.

Business rules:
- Entry: price crosses the level at any time AND is accepted. Accepted = 2 consecutive 5-minute bars closing beyond
  the level, or a retest of the level from the other side that holds. A retest that fails is not acceptance.
- A pre-trigger limit (the before-the-herd entry) needs no acceptance.
- Stop: intraday on the level plus a buffer of 0.25 ATR(14, daily), any time in the session. With intraday bars the
  result says so; with only the day's high and low it is labelled "day range, not intraday bars".
- A close-based stop is an opt-in that needs a written reason. Only then is the close checked.
- An old row that carries at1550: true is read as the legacy close basis and flagged "LEGACY CLOSE RULE: re-check".
- Missing is never neutral: no bars, no ATR or no range gives a named state, never "not hit".
- Every value comes from config\\trigger_rules_v1.json.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_trigger_rules.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_tr
Isolated: bars in memory only. No broker, no provider, no file written.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import trigger_rules as tr  # noqa: E402

RULES = tr.load_rules()


def bars(*closes, lows=None, highs=None):
    """5-minute bars from closes; low and high default to the close."""
    out = []
    for i, close in enumerate(closes):
        out.append({"t": f"10:{i * 5:02d}", "close": close, "low": (lows or {}).get(i, close), "high": (highs or {}).get(i, close)})
    return out


# ---------------------------------------------------------------- entry: acceptance
def test_two_consecutive_five_minute_closes_beyond_the_level_are_acceptance():
    result = tr.acceptance(bars(99.5, 100.2, 100.4), 100.0, "CALL", RULES)
    assert result["accepted"] is True and result["how"] == "TWO_CLOSES" and result["at"] == "10:10"
    put = tr.acceptance(bars(50.4, 49.9, 49.7), 50.0, "PUT", RULES)
    assert put["accepted"] is True and put["how"] == "TWO_CLOSES"


def test_one_close_beyond_the_level_is_a_cross_not_acceptance():
    result = tr.acceptance(bars(99.5, 100.2), 100.0, "CALL", RULES)
    assert result["accepted"] is False and result["state"] == "CROSSED_NOT_ACCEPTED"
    assert tr.acceptance(bars(99.5, 99.8), 100.0, "CALL", RULES)["state"] == "NOT_CROSSED"


def test_a_poke_that_closes_back_is_not_acceptance():
    result = tr.acceptance(bars(99.5, 99.8, 99.7, highs={1: 100.6}), 100.0, "CALL", RULES)    # traded above, never closed above
    assert result["accepted"] is False and result["state"] == "NOT_CROSSED"


def test_a_retest_from_the_other_side_that_holds_is_acceptance():
    # closes above, comes back to the level from above (low touches 100.0) and closes above again
    result = tr.acceptance(bars(99.5, 100.3, 100.2, lows={2: 100.0}), 100.0, "CALL", RULES, consecutive_closes=3)
    assert result["accepted"] is True and result["how"] == "HELD_RETEST" and result["at"] == "10:10"
    put = tr.acceptance(bars(50.4, 49.8, 49.9, highs={2: 50.0}), 50.0, "PUT", RULES, consecutive_closes=3)
    assert put["accepted"] is True and put["how"] == "HELD_RETEST"


def test_a_retest_that_fails_is_not_acceptance():
    # closes above, comes back and closes below the level
    result = tr.acceptance(bars(99.5, 100.3, 99.8, lows={2: 99.7}), 100.0, "CALL", RULES)
    assert result["accepted"] is False and result["state"] == "FAILED_RETEST"
    again = tr.acceptance(bars(99.5, 100.3, 99.8, 100.4, 100.5), 100.0, "CALL", RULES)          # and can be accepted later
    assert again["accepted"] is True and again["how"] == "TWO_CLOSES" and again["at"] == "10:20"


def test_no_bars_is_a_named_state_not_a_no():
    result = tr.acceptance([], 100.0, "CALL", RULES)
    assert result["accepted"] is None and result["state"] == "NO_BARS"


def test_a_pre_trigger_limit_needs_no_acceptance():
    assert tr.needs_acceptance("pre_trigger_limit", RULES) is False
    assert tr.needs_acceptance("intraday_acceptance", RULES) is True
    assert tr.needs_acceptance("", RULES) is True                                                # the default basis


# ---------------------------------------------------------------- stop: intraday with the buffer
def test_an_intraday_stop_is_the_level_plus_a_quarter_atr_buffer():
    # CALL stop below 96.00, ATR 2.00: the line is 95.50
    inside = tr.stop_check("CALL", 96.0, 2.0, RULES, bars=bars(97.0, 96.2, lows={1: 95.6}))
    assert inside["hit"] is False and inside["line"] == 95.5 and inside["evidence"] == "intraday bars"
    through = tr.stop_check("CALL", 96.0, 2.0, RULES, bars=bars(97.0, 96.2, lows={1: 95.4}))
    assert through["hit"] is True and through["basis"] == "intraday" and through["at"] == "10:05"
    put = tr.stop_check("PUT", 50.0, 1.0, RULES, bars=bars(49.0, 49.5, highs={1: 50.3}))
    assert put["hit"] is True and put["line"] == 50.25


def test_without_intraday_bars_the_days_range_is_used_and_labelled():
    result = tr.stop_check("CALL", 96.0, 2.0, RULES, day_high=98.0, day_low=95.4)
    assert result["hit"] is True and result["evidence"] == "day range, not intraday bars"
    assert tr.stop_check("CALL", 96.0, 2.0, RULES, day_high=98.0, day_low=95.6)["hit"] is False


def test_an_intraday_stop_ignores_where_the_day_closed():
    result = tr.stop_check("CALL", 96.0, 2.0, RULES, day_high=98.0, day_low=95.0, close=97.5)    # wicked through, closed back above
    assert result["hit"] is True


def test_a_stop_that_cannot_be_judged_says_why():
    assert tr.stop_check("CALL", 96.0, None, RULES, day_high=98.0, day_low=95.0)["state"] == "NO_ATR"
    assert tr.stop_check("CALL", 96.0, 2.0, RULES)["state"] == "NO_PRICE_RANGE"
    assert tr.stop_check("CALL", 96.0, None, RULES, day_high=98.0, day_low=95.0)["hit"] is None


# ---------------------------------------------------------------- stop: the close-basis opt-in
def test_a_close_basis_stop_needs_a_written_reason():
    assert tr.stop_basis_problem("close", "", RULES) == "STOP_BASIS_CLOSE_WITHOUT_A_REASON"
    assert tr.stop_basis_problem("close", "wick-prone name: three stop runs in ten sessions", RULES) == ""
    assert tr.stop_basis_problem("intraday", "", RULES) == "" and tr.stop_basis_problem("", "", RULES) == ""
    assert tr.stop_basis_problem("weekly", "", RULES) == "STOP_BASIS_UNKNOWN"


def test_a_close_basis_stop_is_judged_on_the_close_only():
    wick = tr.stop_check("CALL", 96.0, 2.0, RULES, basis="close", day_high=98.0, day_low=95.0, close=96.4)
    assert wick["hit"] is False and wick["basis"] == "close" and wick["line"] == 96.0            # no buffer on a close
    assert tr.stop_check("CALL", 96.0, 2.0, RULES, basis="close", close=95.9)["hit"] is True
    assert tr.stop_check("CALL", 96.0, 2.0, RULES, basis="close", day_low=95.0)["state"] == "NO_CLOSE"


# ---------------------------------------------------------------- legacy rows
def test_an_old_row_with_at1550_is_read_as_the_legacy_close_basis_and_flagged():
    old = {"t": "GRAB", "side": "CALL", "at1550": True, "stop": {"dir": "below", "v": 2.7}}
    before = copy.deepcopy(old)
    read = tr.read_row_basis(old)
    assert read == {"trigger_basis": "close", "stop_basis": "close", "legacy": True, "flag": "LEGACY CLOSE RULE: re-check"}
    assert old == before                                                                         # the row is not rewritten


def test_a_new_row_is_read_by_its_own_fields_and_an_unmarked_row_gets_the_defaults():
    new = {"trigger_basis": "pre_trigger_limit", "stop_basis": "close", "stop": {"dir": "below", "v": 2.7, "basis": "close"}}
    assert tr.read_row_basis(new) == {"trigger_basis": "pre_trigger_limit", "stop_basis": "close", "legacy": False, "flag": ""}
    nested = {"stop": {"dir": "below", "v": 2.7, "basis": "close"}}                              # the board-row skill's own place for it
    assert tr.read_row_basis(nested)["stop_basis"] == "close"
    assert tr.read_row_basis({"t": "X"}) == {"trigger_basis": "intraday_acceptance", "stop_basis": "intraday", "legacy": False, "flag": ""}
    assert tr.read_row_basis({"at1550": False})["legacy"] is False


# ---------------------------------------------------------------- wording
def test_entry_and_stop_wording_say_any_time_and_never_fifteen_fifty():
    entry = tr.entry_wording("CALL", 84.38, RULES)
    assert entry == "price at or above 84.38 (any time, accepted: 2x5m closes or held retest)"
    assert tr.entry_wording("PUT", 84.38, RULES) == "price at or below 84.38 (any time, accepted: 2x5m closes or held retest)"
    stop = tr.stop_wording("CALL", 81.0, RULES)
    assert stop == "price trades below 81 (intraday, buffer 0.25 ATR)"
    assert tr.stop_wording("PUT", 86.83, RULES) == "price trades above 86.83 (intraday, buffer 0.25 ATR)"
    assert "15:50" not in entry + stop


def test_wording_for_a_pre_trigger_limit_and_for_a_close_basis_with_its_reason():
    limit = tr.entry_wording("CALL", 84.38, RULES, trigger_basis="pre_trigger_limit", zone=(83.1, 83.9))
    assert limit == "limit in the zone 83.1 to 83.9, before the trigger 84.38 (any time, no acceptance needed)"
    close = tr.stop_wording("CALL", 81.0, RULES, basis="close", reason="wick-prone name")
    assert close == "close below 81 (close basis: wick-prone name)"


def test_the_buffer_and_the_bar_count_come_from_the_config():
    custom = copy.deepcopy(RULES)
    custom["stop"]["buffer_atr"] = 0.5
    custom["entry"]["acceptance_consecutive_closes"] = 3
    assert tr.stop_check("CALL", 96.0, 2.0, custom, day_high=98.0, day_low=95.4)["hit"] is False   # the line is now 95.00
    assert tr.acceptance(bars(99.5, 100.2, 100.4), 100.0, "CALL", custom)["accepted"] is False
    assert "3x5m closes" in tr.entry_wording("CALL", 100.0, custom) and "buffer 0.5 ATR" in tr.stop_wording("CALL", 96.0, custom)
