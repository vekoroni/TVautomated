"""S3.2 (merged macro design, ACK 27 Nov 2026).

Business rule: the board's risk-off VIX component uses Cboe's own daily close (published at the close) as
primary, dated by its own observation, with FRED VIXCLS only when the Cboe history is unavailable, and the
label says which source was used. One VIX value per output.
"""
import pandas as pd
import pytest

from macro_board import build_board


def _sessions():
    return pd.DatetimeIndex(["2026-11-23", "2026-11-24", "2026-11-25"])


def test_cboe_close_is_primary_and_dated_by_its_own_session(tmp_path):
    (tmp_path / "cboe_vol_history.csv").write_text("date,VIX,VIX3M\n2026-11-24,26.36,25.47\n2026-11-25,28.29,26.29\n",
                                                   encoding="utf-8")
    fred = pd.DataFrame({"VIXCLS": [24.0, 26.36, None]}, index=_sessions())
    series, source = build_board.vix_component_series(fred, _sessions(), {}, market_data=tmp_path)
    assert source == "CBOE_DAILY_CLOSE"
    assert series.iloc[-1] == pytest.approx(28.29)


def test_fred_vixcls_is_used_only_when_cboe_history_is_missing_and_says_so(tmp_path):
    fred = pd.DataFrame({"VIXCLS": [24.0, 26.36, 28.29]}, index=_sessions())
    series, source = build_board.vix_component_series(fred, _sessions(), {}, market_data=tmp_path)
    assert source == "FRED_VIXCLS_LAGGED"
    assert series.iloc[-1] == pytest.approx(26.36)  # next-day publication: the 25 Nov session sees 24 Nov
