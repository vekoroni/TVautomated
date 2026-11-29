"""Business rules for the liquidity monitor (Colab "Global Macro + Repo Money Flow", v3.7).

The thresholds were written in basis points and dollars; FRED publishes HY/IG OAS in percent
(BAMLH0A0HYM2 3.10 = 310 bp) and the overnight reverse repo in $ billions (RRPONTSYD).
1. Credit stress reads HY OAS in percent against the same 350 / 500 / 800 bp levels.
2. Repo stress, the liquidity regime and the RRP label read RRP in $ billions against the same
   $1.2T / $1.5T / $2.0T levels.
3. The VIX legs come from Cboe's published daily history (Polygon index data is outside the
   plan); the parser reads both Cboe file shapes.
No network, no live data.
"""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path

import pandas as pd
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "avshunter_liquidity_monitor_v3_7.py"


def _module():
    spec = importlib.util.spec_from_file_location("liquidity_monitor", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)          # must not fetch, exit or write on import
    return module


@pytest.mark.parametrize("hy_oas_pct, expected", [
    (3.10, "NORMAL"),      # 310 bp — the 6 Oct 2026 print
    (3.60, "WIDE"),        # 360 bp > 350
    (5.50, "ELEVATED"),    # 550 bp > 500
    (8.50, "EXTREME"),     # 850 bp > 800
    (None, "MISSING"),
])
def test_credit_stress_reads_hy_oas_in_percent_against_the_bp_levels(hy_oas_pct, expected):
    assert _module().credit_stress_label(hy_oas_pct) == expected


@pytest.mark.parametrize("rrp_bn, rrp_z, expected", [
    (2500.0, math.nan, 90),    # $2.5T > $2.0T
    (1300.0, math.nan, 60),    # $1.3T > $1.2T
    (5.2, math.nan, 20),       # $5.2bn — near-exhausted facility
    (5.2, 2.5, 90),            # the z-score leg still applies
    (None, 2.5, 20),           # no RRP print -> no score lift (v3.5 behaviour)
])
def test_repo_stress_reads_rrp_in_billions(rrp_bn, rrp_z, expected):
    assert _module().repo_stress_score(rrp_bn, rrp_z) == expected


def test_liquidity_regime_reads_rrp_in_billions():
    m = _module()
    assert m.liquidity_regime(change_walcl=0.0002, latest_rrp_bn=2500.0, days_since=0) == "Draining"
    assert m.liquidity_regime(change_walcl=0.002, latest_rrp_bn=5.2, days_since=3) == "Flooded (3d old)"
    assert m.liquidity_regime(change_walcl=0.002, latest_rrp_bn=1600.0, days_since=0) == "Neutral"
    assert m.liquidity_regime(change_walcl=-0.001, latest_rrp_bn=5.2, days_since=9) == "Draining (STALE - 9d old)"


def test_rrp_label_converts_billions_to_trillions():
    m = _module()
    assert m.rrp_trillions_label(2500.0) == "2.50T"
    assert m.rrp_trillions_label(5.2) == "0.01T"
    assert m.rrp_trillions_label(None) == "N/A"


def test_cboe_history_parses_both_published_file_shapes():
    m = _module()
    ohlc = "DATE,OPEN,HIGH,LOW,CLOSE\n10/02/2026,15.1,15.9,14.8,15.31\n10/05/2026,15.3,15.8,15.0,15.52\n"
    single = "DATE,VVIX\n10/02/2026,84.10\n10/05/2026,85.46\n"
    vix = m.parse_cboe_history(ohlc, "VIX")
    vvix = m.parse_cboe_history(single, "VVIX")
    assert vix.index[-1] == pd.Timestamp("2026-10-05") and vix.iloc[-1] == 15.52
    assert vvix.index[-1] == pd.Timestamp("2026-10-05") and vvix.iloc[-1] == 85.46


class _Resp:
    def __init__(self, status, payload):
        self.status_code, self._payload = status, payload
        self.ok = status < 400

    def json(self):
        return self._payload

    def raise_for_status(self):
        import requests
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}", response=self)


OBS = {"observations": [{"date": "2026-10-05", "value": "3.10"}, {"date": "2026-10-06", "value": "3.12"}]}


def test_fred_series_come_from_the_monitor_archive_never_a_direct_call(monkeypatch):
    # S2.3 (27 Nov 2026): one FRED owner. The FRED monitor fetches (with its 60 s, three-attempt retry);
    # this module reads the monitor's archive and never calls FRED itself.
    m = _module()
    monkeypatch.setattr(m.requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no FRED call")))
    from contracts import fred_store
    seen = []
    def fake_load(series, store_dir=None, start=None):
        seen.append((series, start))
        return pd.Series([3.12], index=pd.to_datetime(["2026-10-06"]))
    monkeypatch.setattr(fred_store, "load_series", fake_load)
    s = m._fred_series("BAMLH0A0HYM2", "2026-10-01")
    assert s.iloc[-1] == 3.12 and seen == [("BAMLH0A0HYM2", "2026-10-01")]


def test_a_series_the_archive_cannot_provide_is_missing_not_zero(monkeypatch):
    m = _module()
    from contracts import fred_store
    def unavailable(series, store_dir=None, start=None):
        raise fred_store.FredStoreUnavailable(f"{series}: not collected by the FRED monitor")
    monkeypatch.setattr(fred_store, "load_series", unavailable)
    with pytest.raises(fred_store.FredStoreUnavailable):
        m._fred_series("NOT_A_SERIES", "2026-10-01")
    assert m.safe_fred_get("NOT_A_SERIES", "2026-10-01").empty


def test_a_bar_dated_after_the_last_completed_us_session_is_not_used(monkeypatch):
    # Polygon daily aggregates arrive tz-aware (UTC); the cut is by session date.
    m = _module()
    idx = pd.DatetimeIndex(pd.to_datetime(["2026-10-06 04:00", "2026-10-07 04:00", "2026-10-08 04:00"]), tz="UTC")
    frame = pd.DataFrame({"close": [1.0, 2.0, 3.0]}, index=idx)
    monkeypatch.setenv("AVSH_SESSION_CUTOFF", "2026-10-07")
    cut = m.cut_to_session(frame, m.session_cutoff())
    assert list(cut["close"]) == [1.0, 2.0]
