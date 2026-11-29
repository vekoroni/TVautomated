"""S3.3 (merged macro design, ACK 27 Nov 2026).

Business rule: breadth has one owner, the board's price-store universe. Each session reports how many
tickers advanced, declined or were unchanged versus the prior close, and how many made new highs or lows
over the configured window; a ticker without both closes is not counted (never treated as unchanged).
The sheet reports these counts once; the RSP-SPY spread is labelled as equal-weight versus cap-weight.
"""
import numpy as np
import pandas as pd

from macro_board import conditions as cond
from macro_board import measured_sheet as ms


def _panel():
    # 4 sessions x 5 tickers; ticker 4 has no close on the last session.
    return np.array([[10.0, 20.0, 30.0, 40.0, 50.0],
                     [11.0, 19.0, 30.0, 41.0, 49.0],
                     [12.0, 18.0, 30.0, 39.0, 48.0],
                     [13.0, 17.0, 30.0, 42.0, np.nan]])


def test_counts_advancers_decliners_and_unchanged_on_the_last_session():
    sessions = pd.DatetimeIndex(["2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25"])
    c = cond.breadth_counts(_panel(), sessions, {"high_low_sessions": 3, "min_history_sessions": 3})
    assert (c["advancing"], c["declining"], c["unchanged"]) == (2, 1, 1)
    assert c["counted"] == 4 and c["universe"] == 5 and c["as_of"] == "2026-11-25"


def test_new_highs_and_lows_use_the_configured_window():
    sessions = pd.DatetimeIndex(["2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25"])
    c = cond.breadth_counts(_panel(), sessions, {"high_low_sessions": 3, "min_history_sessions": 3})
    assert c["new_highs"] == 2 and c["new_lows"] == 1  # tickers 0 and 3 at highs, ticker 1 at a low
    assert c["window_sessions"] == 3


def test_an_empty_panel_is_missing_not_zero():
    c = cond.breadth_counts(np.empty((0, 0)), pd.DatetimeIndex([]), {"high_low_sessions": 3, "min_history_sessions": 3})
    assert c["status"] == "MISSING" and c["advancing"] is None


def test_the_sheet_reports_breadth_once_and_labels_the_rsp_spread():
    payload = {"as_of_session": "2026-11-25", "review": {"instruments": {}},
               "opportunity": {"leadership": {"breadth": {"state": "UNKNOWN", "rsp_minus_spy_20d_pp": 6.4}}},
               "breadth_counts": {"status": "OK", "as_of": "2026-11-25", "universe": 3012, "counted": 2950,
                                  "advancing": 1800, "declining": 1100, "unchanged": 50, "new_highs": 40,
                                  "new_lows": 95, "window_sessions": 252}}
    lines = []
    ms._market(payload, {"focus": []}, lines)
    text = "\n".join(lines)
    assert "Breadth (AVSHUNTER price universe, 2950 of 3012 tickers, 2026-11-25): 1800 advancing, 1100 declining" in text
    assert "40 new 252-session highs, 95 new lows" in text
    assert "Equal-weight versus cap-weight (RSP minus SPY, 20 sessions): +6.4 pts" in text
    assert "Breadth: UNKNOWN" not in text
