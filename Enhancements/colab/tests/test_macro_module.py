"""Business rules for the macro module (Colab "AVSHUNTER_Polygon_Macro_Loader", v2.8).

An API key never reaches the console, the errors list, macro_module_contract.json or the
errors file — a requests error message carries the full URL and Polygon / FRED put the key
in the query string. Importing the module fetches, prints and writes nothing.
No network, no live data.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import requests

SCRIPT = Path(__file__).resolve().parents[1] / "avshunter_macro_module_v2_8.py"
SECRET = "SECRETKEY1234567890"


def _module():
    spec = importlib.util.spec_from_file_location("macro_module", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _refuse(url, params=None, **kwargs):
    query = "&".join(f"{k}={v}" for k, v in (params or {}).items())
    raise requests.exceptions.ConnectionError(f"Max retries exceeded with url: {url}?{query}")


def test_importing_the_module_fetches_and_prints_nothing(capsys):
    m = _module()
    assert m.POLYGON_API_KEY is None and m.FRED_API_KEY is None
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("call", ["polygon", "snapshot", "fred"])
def test_an_api_key_never_reaches_the_console_or_the_errors_list(call, monkeypatch, capsys, tmp_path):
    m = _module()
    monkeypatch.setattr(m.requests, "get", _refuse)
    m.errors.clear()
    if call == "polygon":
        m.fetch_polygon("SPY", "2026-01-01", "2026-10-07", SECRET)
    elif call == "snapshot":
        m.fetch_polygon_snapshot("SPY", SECRET)
    else:
        # S2.3: FRED comes from the monitor's archive; an empty store is a recorded failure, never a key leak.
        monkeypatch.setattr(m, "INPUT_DIR", tmp_path)
        m.fetch_fred_all({"DGS10": "10Y"}, "2026-01-01", SECRET)
    printed = capsys.readouterr().out
    assert m.errors, "the failure itself must still be recorded"
    assert SECRET not in printed
    assert all(SECRET not in entry for entry in m.errors)


GEX_HEADER = "Ticker,Date,As_Of,Data_Mode,Spot,Net_GEX_Bn,Regime,Gamma_Flip,Data_Status,Coverage_Pct\n"


def _gex_file(tmp_path, as_of):
    path = tmp_path / "avshunter_gex_proxy.csv"
    path.write_text(GEX_HEADER + f"SPY,2026-10-05,{as_of},HISTORICAL,774.74,-1.35,NEGATIVE,776.50,OK,100\n",
                    encoding="utf-8")
    return path


def test_gex_published_two_days_ago_with_a_utc_timestamp_is_fresh(tmp_path, monkeypatch):
    # The GEX proxy writes As_Of as an ISO UTC timestamp; its age is counted in calendar days.
    m = _module()
    monkeypatch.setattr(m, "END_DATE", "2026-10-07")
    out = m.load_gex(_gex_file(tmp_path, "2026-10-05T20:00:00Z"))
    assert out["age_days"] == 2
    assert out["state"] == "OK"


def test_gex_older_than_its_limit_is_stale_with_its_real_age(tmp_path, monkeypatch):
    m = _module()
    monkeypatch.setattr(m, "END_DATE", "2026-10-07")
    out = m.load_gex(_gex_file(tmp_path, "2026-09-30T20:00:00Z"))
    assert out["age_days"] == 7
    assert out["state"] == "STALE"


def test_the_bond_modules_auction_calendar_is_read_from_dropbox_macro(tmp_path, monkeypatch):
    # bond_macro_intelligence writes auction_calendar.csv to dropbox\macro, beside market_data.
    import datetime as dt
    m = _module()
    market_data, macro = tmp_path / "market_data", tmp_path / "macro"
    market_data.mkdir(); macro.mkdir()
    (macro / "auction_calendar.csv").write_text(
        "date,tenor,type,offering_usd_bn\n2026-10-08,10Y,Note,42\n", encoding="utf-8")
    monkeypatch.setattr(m, "TODAY", dt.date(2026, 10, 7))
    files = m.event_calendar_files(market_data)
    assert macro / "auction_calendar.csv" in files
    window = m.load_event_window(files=files)
    assert window["active"] is True
    assert any("10Y" in e for e in window["events"])


def test_an_empty_auction_calendar_is_found_with_no_events_not_reported_missing(tmp_path, monkeypatch):
    # With no auctions scheduled the bond module writes the header and one blank row.
    import datetime as dt
    m = _module()
    market_data, macro = tmp_path / "market_data", tmp_path / "macro"
    market_data.mkdir(); macro.mkdir()
    (macro / "auction_calendar.csv").write_text("date,tenor,type,offering_usd_bn\n,,,\n", encoding="utf-8")
    monkeypatch.setattr(m, "TODAY", dt.date(2026, 10, 7))
    m.errors.clear()
    window = m.load_event_window(files=m.event_calendar_files(market_data))
    assert window["source"] == "auction_calendar.csv"
    assert window["active"] is False and window["events"] == []
    assert not any("TypeError" in e for e in m.errors)


def test_redaction_covers_every_key_parameter_name():
    m = _module()
    text = f"u?apiKey={SECRET}&x=1 api_key={SECRET} token={SECRET}"
    assert SECRET not in m.redact(text)


class _Resp:
    def __init__(self, status, payload):
        self.status_code, self._payload = status, payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}", response=self)


def test_fred_series_come_from_the_monitor_archive_never_a_direct_call(monkeypatch, tmp_path):
    # S2.3 (27 Nov 2026): one FRED owner. Retries belong to the FRED monitor; this module only reads its archive.
    m = _module()
    monkeypatch.setattr(m.requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no FRED call")))
    import pandas as pd
    from contracts import fred_store
    calls = []
    def fake_load(series, store_dir=None, start=None):
        calls.append((series, store_dir, start))
        return pd.Series([4.13], index=pd.to_datetime(["2026-10-06"]))
    monkeypatch.setattr(fred_store, "load_series", fake_load)
    monkeypatch.setattr(m, "INPUT_DIR", tmp_path)
    m.errors.clear()
    out = m.fetch_fred_all({"DGS10": "10Y"}, "2026-10-01", "k")
    assert out["DGS10"].iloc[-1] == 4.13
    assert calls == [("DGS10", tmp_path, "2026-10-01")]
    assert not m.errors


def test_a_bar_dated_after_the_last_completed_us_session_is_not_used(monkeypatch):
    import pandas as pd
    m = _module()
    bars = pd.Series([1.0, 2.0, 3.0], index=pd.to_datetime(["2026-10-06", "2026-10-07", "2026-10-08"]))
    monkeypatch.setenv("AVSH_SESSION_CUTOFF", "2026-10-07")
    assert list(m.cut_to_session(bars, m.session_cutoff())) == [1.0, 2.0]


def test_pre_open_intraday_breadth_is_skipped_without_a_snapshot_call(monkeypatch):
    # Before the open there is no US session yet: the snapshot would only reflect pre-market prints.
    m = _module()
    monkeypatch.setenv("AVSH_RUN_SESSION", "PreOpen")
    def no_call(*a, **k):
        raise AssertionError("snapshot requested in a pre-open run")
    monkeypatch.setattr(m.requests, "get", no_call)
    out = m.compute_intraday_breadth("k")
    assert out["state"] == "SKIPPED"


def test_the_dxy_snapshot_row_carries_its_own_observation_date():
    # S3.1 (merged macro design, 27 Nov 2026): the row was written with as_of None although the date is known.
    import pandas as pd
    m = _module()
    series = pd.Series([103.4, 103.67], index=pd.to_datetime(["2026-11-24", "2026-11-25"]))
    row = m.dxy_snapshot_row(series, "YFINANCE_DX_Y_NYB")
    assert row == {"series": "DXY", "value": 103.67, "shape": "YFINANCE_DX_Y_NYB", "as_of": "2026-11-25",
                   "source": "YFINANCE_DX_Y_NYB"}


def test_cboe_vol_history_is_saved_with_its_raw_files_archived(tmp_path):
    # S3.2 (27 Nov 2026): Cboe is the primary VIX source, so its daily history and the exact raw file bytes are kept.
    import hashlib
    import pandas as pd
    m = _module()
    vix = pd.Series([26.36, 28.29], index=pd.to_datetime(["2026-11-24", "2026-11-25"]))
    v3m = pd.Series([25.47, 26.29], index=pd.to_datetime(["2026-11-24", "2026-11-25"]))
    raw = b"DATE,OPEN,HIGH,LOW,CLOSE\n11/25/2026,27,29,26,28.29\n"
    data = {"VIX": vix, "VIX3M": v3m, "VVIX": pd.Series([115.38], index=pd.to_datetime(["2026-11-25"]))}
    meta = {"VIX": {"source": "CBOE", "raw": raw}, "VIX3M": {"source": "CBOE", "raw": raw},
            "VVIX": {"source": "YFINANCE"}}
    path = m.write_cboe_history(data, meta, tmp_path)
    frame = pd.read_csv(path)
    assert list(frame.columns) == ["date", "VIX", "VIX3M"], "only Cboe-sourced series are written"
    assert frame["VIX"].iloc[-1] == 28.29 and frame["date"].iloc[-1] == "2026-11-25"
    digest = hashlib.sha256(raw).hexdigest()
    assert (tmp_path / "cboe_archive" / "raw" / f"{digest}.csv").read_bytes() == raw
    receipt = __import__("json").loads((tmp_path / "cboe_vol_history_manifest.json").read_text(encoding="utf-8"))
    assert receipt["series"]["VIX"]["raw_sha256"] == digest and receipt["series"]["VIX"]["latest_date"] == "2026-11-25"


def test_a_stale_intraday_breadth_snapshot_is_missing_not_zero(monkeypatch):
    # S3.3 (27 Nov 2026): on a closed market both snapshot changes are 0; the spread must be None, not 0.0.
    m = _module()
    monkeypatch.delenv("AVSH_RUN_SESSION", raising=False)
    monkeypatch.setattr(m, "fetch_polygon_snapshot", lambda t, k: {"chg_pct": 0.0})
    out = m.compute_intraday_breadth("k")
    assert out["state"] == "MISSING"
    assert out["spread_pct"] is None and out["rsp_pct"] is None and out["spy_pct"] is None
