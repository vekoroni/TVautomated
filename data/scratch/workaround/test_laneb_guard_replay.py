"""The trade guard judges a stop on the any-time rule (ACK 22 Nov 2026).

Business rules:
- The guard judges a stop on the session's range with the buffer of 0.25 ATR14, not on the 15:50 ET or closing print.
- The price store holds daily bars, so the result is labelled "day range, not intraday bars".
- A day that touches both the target and the stop counts as a stop: the order inside the day is not known.
- The close check is kept only for a card that opts into stop_basis close.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_guard_replay.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_gr
Isolated: bars in memory only; the price store is not opened.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "mining"))
race = pytest.importorskip("race_replay_store")


def store(wick_low: float, n: int = 120):
    """A calm rising stock: close 100 + 0.1 a day, range +/- 1. Every day wicks to `wick_low` below the close and closes back."""
    rows = []
    for i in range(n):
        close = 100 + 0.1 * i
        rows.append({"trading_date": (pd.Timestamp("2025-01-01") + pd.Timedelta(days=i)).strftime("%Y-%m-%d"),
                     "open": close, "high": close + 1, "low": close - wick_low, "close": close, "volume": 1000})
    return pd.DataFrame(rows)


def rate(res, key, days="any"):
    return next(r for r in res["rows"] if r["days"] == days)[key]


def test_a_wick_through_the_stop_counts_on_the_intraday_basis_and_not_on_the_close_basis():
    p = store(wick_low=3.0)                                  # each day trades 3.00 under its close, then closes back
    spot = float(p.close.iloc[-1])
    args = dict(side="CALL", spot=spot, target=spot + 30.0, stop=spot - 1.0, horizons=[5])
    intraday = race.replay(p, **args, stop_basis="intraday")
    close = race.replay(p, **args, stop_basis="close")
    assert rate(intraday, "stop") == 1.0 and rate(close, "stop") == 0.0
    assert intraday["stop_basis"] == "intraday" and intraday["stop_evidence"] == "day range, not intraday bars"
    assert close["stop_basis"] == "close" and close["stop_evidence"] == "close"


def test_the_default_is_intraday_with_the_quarter_atr_buffer():
    p = store(wick_low=1.0)
    spot = float(p.close.iloc[-1])
    res = race.replay(p, side="CALL", spot=spot, target=spot + 30.0, stop=spot - 2.0, horizons=[5])
    assert res["stop_basis"] == "intraday" and res["stop_buffer_atr"] == 0.25
    no_buffer = race.replay(p, side="CALL", spot=spot, target=spot + 30.0, stop=spot - 2.0, horizons=[5], buffer_atr=0.0)
    assert res["stop_atr"] == pytest.approx(no_buffer["stop_atr"] + 0.25, abs=0.011)


def test_a_day_that_touches_both_the_target_and_the_stop_is_counted_as_a_stop():
    p = store(wick_low=3.0)
    spot = float(p.close.iloc[-1])
    res = race.replay(p, side="CALL", spot=spot, target=spot + 0.5, stop=spot - 1.0, horizons=[5], stop_basis="intraday")
    assert rate(res, "stop") == 1.0 and rate(res, "target") == 0.0
