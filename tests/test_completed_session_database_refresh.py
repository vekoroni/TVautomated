from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import socket
import pytest

from canonical_data.benchmark_option_chain import CanonicalBenchmarkOptionChainStore
from canonical_data.marketdata_option_chain import MarketDataOptionChainAdapter
from orchestrator.completed_session_gex import (
    refresh_completed_session_gex,
    synchronise_completed_session_gex,
)


SESSION = date(2026, 9, 11)

@pytest.fixture(autouse=True)
def _deny_network(monkeypatch):
    def denied(*args,**kwargs):raise AssertionError('OFFLINE_GEX_TEST_NO_NETWORK')
    monkeypatch.setattr(socket.socket,'connect',denied)
    monkeypatch.setattr(socket,'create_connection',denied)
UPDATED = int(datetime(2026, 9, 11, 20, 0, tzinfo=timezone.utc).timestamp())
EXPIRY = int(datetime(2026, 10, 16, 0, 0, tzinfo=timezone.utc).timestamp())


def _payload(ticker: str) -> dict:
    spot = 700.0 if ticker == "SPY" else 600.0
    symbols: list[str] = []
    sides: list[str] = []
    strikes: list[float] = []
    for offset in range(15):
        strike = int(spot - 7 + offset)
        encoded = f"{strike * 1000:08d}"
        symbols.extend([
            f"{ticker}261016C{encoded}",
            f"{ticker}261016P{encoded}",
        ])
        sides.extend(["call", "put"])
        strikes.extend([float(strike), float(strike)])
    count = len(symbols)
    return {
        "s": "ok",
        "optionSymbol": symbols,
        "side": sides,
        "strike": strikes,
        "expiration": [EXPIRY] * count,
        "dte": [35] * count,
        "updated": [UPDATED] * count,
        "bid": [4.0] * count,
        "ask": [4.2] * count,
        "mid": [4.1] * count,
        "bidSize": [10] * count,
        "askSize": [12] * count,
        "last": [4.05] * count,
        "openInterest": [100 + index for index in range(count)],
        "volume": [20] * count,
        "inTheMoney": [False] * count,
        "intrinsicValue": [0.0] * count,
        "extrinsicValue": [4.1] * count,
        "underlyingPrice": [spot] * count,
        "iv": [0.25] * count,
        "delta": [0.50 if side == "call" else -0.50 for side in sides],
        "gamma": [0.02] * count,
        "theta": [-0.05] * count,
        "vega": [0.10] * count,
        "contractMultiplier": [100] * count,
    }


class _Response:
    status_code = 200
    ok = True
    text = ""

    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def json(self) -> dict:
        return self.payload


class _ErrorResponse:
    status_code = 400
    ok = False
    text = '{"s":"error","errmsg":"historical request rejected"}'

    def json(self) -> dict:
        return {"s": "error", "errmsg": "historical request rejected"}


class _Transport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def get(self, url: str, **kwargs):
        self.calls.append((url, kwargs))
        columns = kwargs["params"]["columns"].split(",")
        return _Response({k: v for k, v in _payload("SPY").items() if k in columns})


def test_marketdata_adapter_requests_exact_completed_session() -> None:
    transport = _Transport()
    adapter = MarketDataOptionChainAdapter(
        api_token="test-token", transport=transport
    )
    result = adapter.fetch("spy", session_date=SESSION, dte_max=60)
    assert result["s"] == "ok"
    url, request = transport.calls[0]
    assert url.endswith("/SPY/")
    assert request["params"]["date"] == "2026-09-11"
    assert request["params"]["from"] == "2026-09-12"
    assert request["params"]["to"] == "2026-11-10"
    assert request["params"]["minOpenInterest"] == 0
    assert "mode" not in request["params"]
    assert "s" in request["params"]["columns"].split(",")
    assert request["headers"]["Authorization"] == "Token test-token"


def test_marketdata_adapter_preserves_bounded_provider_error_detail() -> None:
    class ErrorTransport:
        def get(self, url: str, **kwargs):
            return _ErrorResponse()

    adapter = MarketDataOptionChainAdapter(
        api_token="test-token", transport=ErrorTransport()
    )
    try:
        adapter.fetch("spy", session_date=SESSION, dte_max=60)
    except Exception as error:
        message = str(error)
    else:
        raise AssertionError("expected MarketDataOptionChainError")
    assert "HTTP 400" in message
    assert "historical request rejected" in message
    assert "test-token" not in message


def test_provider_echoed_token_is_redacted_before_truncation() -> None:
    class EchoResponse(_ErrorResponse):
        def json(self):
            return {"errmsg": "Token test-token rejected " + "x" * 500}
    class EchoTransport:
        def get(self, *args, **kwargs):
            return EchoResponse()
    adapter = MarketDataOptionChainAdapter(api_token="test-token", transport=EchoTransport())
    with pytest.raises(RuntimeError) as caught:
        adapter.fetch("SPY", session_date=SESSION, dte_max=60)
    assert "test-token" not in str(caught.value)
    assert "[REDACTED]" in str(caught.value)
    assert len(str(caught.value)) < 400


def test_benchmark_chain_store_reuses_exact_canonical_dataset(tmp_path: Path) -> None:
    store = CanonicalBenchmarkOptionChainStore(
        registry_path=tmp_path / "control.sqlite",
        payload_root=tmp_path / "payloads",
        run_id="RUN-1",
    )
    calls = 0

    def fetch(_: str) -> dict:
        nonlocal calls
        calls += 1
        return _payload("SPY")

    first = store.get(ticker="SPY", session_date=SESSION, dte_max=60, fetch=fetch)
    second = store.get(ticker="SPY", session_date=SESSION, dte_max=60, fetch=fetch)
    assert first.dataset_id == second.dataset_id
    assert first.resolution == "PROVIDER_FETCH"
    assert second.resolution in {"EXACT_HIT", "SUPERSET_HIT"}
    assert calls == 1


@pytest.mark.parametrize("historical_null_greeks", [False, True])
def test_end_to_end_completed_session_refresh_updates_phantom_gex_and_macro(
    tmp_path: Path, historical_null_greeks: bool,
) -> None:
    macro_dir = tmp_path / "dropbox" / "macro"
    macro_dir.mkdir(parents=True)
    macro_path = macro_dir / "macro_intelligence_latest.json"
    macro_path.write_text(
        json.dumps({
            "contract_version": "macro_contract_v1_0",
            "gex_regime_score": 0.1,
            "gex_available": True,
            "extras": {"gex": {"session_date": "2026-09-04"}},
            "conflict_flags": [],
        }),
        encoding="utf-8",
    )

    calls = []
    def fetch(ticker):
        from scripts.compute_greeks_bs import black_scholes_price
        calls.append(ticker)
        payload = _payload(ticker)
        if historical_null_greeks:
            for i, side in enumerate(payload["side"]):
                mid = black_scholes_price(side, payload["underlyingPrice"][i], payload["strike"][i], 35 / 365, 0.04, 0.25)
                payload["mid"][i] = mid
                payload["bid"][i], payload["ask"][i] = mid - 0.01, mid + 0.01
            for field in ("iv", "delta", "gamma", "theta", "vega"):
                payload[field] = [None] * len(payload["optionSymbol"])
        return payload
    result = refresh_completed_session_gex(
        repository_root=tmp_path,
        run_id="RUN-1",
        session_date=SESSION,
        fetch_chain=fetch,
    )
    assert result["status"] == "COMPLETE", result.get("error")
    assert result['iv_finalization']['status']=='COMPLETE'
    assert result['iv_finalization']['pending_pairs']==[]
    assert result["session_date"] == SESSION.isoformat()
    assert len(result["dataset_ids"]) == 2
    with sqlite3.connect(tmp_path / "data" / "phantom" / "phantom_history.db") as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM canonical_option_chain_revisions"
        ).fetchone()[0] == 60
        receipts = connection.execute(
            "SELECT dataset_id,ticker,session_date,rows_projected "
            "FROM canonical_projection_receipts ORDER BY ticker"
        ).fetchall()
        assert {row[0] for row in receipts} == set(result["dataset_ids"])
        assert {row[1] for row in receipts} == {"SPY", "QQQ"}
        assert {row[2] for row in receipts} == {SESSION.isoformat()}
        assert {row[3] for row in receipts} == {30}
        assert connection.execute(
            "SELECT COUNT(DISTINCT ticker) FROM chain_snapshots WHERE quote_date=?",
            (SESSION.isoformat(),),
        ).fetchone()[0] == 2
    macro = json.loads(macro_path.read_text(encoding="utf-8"))
    assert macro["gex_available"] is True
    assert macro["extras"]["gex"]["session_date"] == SESSION.isoformat()
    assert macro["extras"]["gex"]["authority"] == "ADVISORY_ONLY"
    manifest = json.loads(
        (tmp_path / "dropbox" / "market_data" / "avshunter_gex_run_manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["session_date"] == SESSION.isoformat()
    assert manifest["source_option_dataset_ids"] == {
        "SPY": result["dataset_ids"][0],
        "QQQ": result["dataset_ids"][1],
    }
    registry_path = tmp_path / "data" / "canonical" / "control_plane.sqlite"
    with sqlite3.connect(registry_path) as connection:
        parent_rows = connection.execute(
            "SELECT instrument_id,parent_dataset_ids_json "
            "FROM dataset_registry WHERE dataset_type='GAMMA_EXPOSURE'"
        ).fetchall()
    assert {
        ticker: json.loads(parent_json)
        for ticker, parent_json in parent_rows
    } == {
        "SPY": [result["dataset_ids"][0]],
        "QQQ": [result["dataset_ids"][1]],
    }
    if historical_null_greeks:
        with sqlite3.connect(tmp_path / "data" / "phantom" / "phantom_history.db") as connection:
            # Phantom maintenance derives missing Greeks in its mutable projection.
            # The immutable provider revision, which GEX explicitly reads, must
            # still retain all 60 missing provider gamma observations.
            raw_rows=connection.execute("SELECT row_json FROM canonical_option_chain_revisions").fetchall()
            assert len(raw_rows)==60 and all(json.loads(row[0])["gamma"] is None for row in raw_rows)
            assert connection.execute("SELECT COUNT(*) FROM chain_snapshots WHERE gamma IS NOT NULL").fetchone()[0] == 60
        import pandas as pd
        proxy = pd.read_csv(tmp_path / "dropbox" / "market_data" / "avshunter_gex_proxy.csv")
        assert set(proxy["Greek_Computed_Contracts"]) == {30}
        assert set(proxy["Gamma_Coverage"]) == {1.0}
    # A later mutable projection must not change the explicitly bound revision.
    with sqlite3.connect(tmp_path / "data" / "phantom" / "phantom_history.db") as connection:
        connection.execute("UPDATE chain_snapshots SET gamma=999.0")
    replay = refresh_completed_session_gex(repository_root=tmp_path, run_id="RUN-2", session_date=SESSION, fetch_chain=fetch)
    assert replay["status"] == "COMPLETE", replay.get("error")
    assert replay["dataset_ids"] == result["dataset_ids"]
    assert calls == ["SPY", "QQQ"]
    assert replay["macro_overlay"]["net_gex_bn"] == result["macro_overlay"]["net_gex_bn"]


def _iv_paths(root):
    return root/'data/phantom/phantom_history.db',root/'data/cache/iv_history_cache.db'


def test_reference_iv_handoff_is_scoped_and_preserves_older_conflicts(tmp_path):
    first=refresh_completed_session_gex(repository_root=tmp_path,run_id='FIRST',session_date=SESSION,fetch_chain=_payload,publish_macro_overlay=False)
    assert first['status']=='COMPLETE'
    phantom,cache=_iv_paths(tmp_path)
    older=('ARKF','ARKG','SQQQ','TQQQ')
    with sqlite3.connect(phantom) as c:
        c.executemany("INSERT INTO phantom_maintenance_pairs(ticker,quote_date,status,updated_at_utc,last_error,attempts) VALUES(?,'2026-09-10','IV_CONFLICT','original','preserve me',9)",[(t,) for t in older])
        c.execute("INSERT INTO phantom_maintenance_pairs(ticker,quote_date,status,updated_at_utc) VALUES('OTHER','2026-09-09','PENDING_IV','original')")
        c.execute("UPDATE phantom_maintenance_pairs SET status='PENDING_IV' WHERE ticker IN ('SPY','QQQ')")
        before=c.execute("SELECT * FROM phantom_maintenance_pairs WHERE ticker IN ('ARKF','ARKG','SQQQ','TQQQ','OTHER') ORDER BY ticker").fetchall()
        raw=c.execute('SELECT * FROM chain_snapshots ORDER BY ticker,option_symbol').fetchall()
    with sqlite3.connect(cache) as c:
        c.executemany("INSERT INTO iv_history VALUES(?,'2026-09-10',.4673,'marketdata','original')",[(t,) for t in older])
        vendor=c.execute("SELECT * FROM iv_history WHERE source='marketdata' ORDER BY ticker").fetchall()
    def no_fetch(ticker):raise AssertionError('saved cache must be reused')
    result=refresh_completed_session_gex(repository_root=tmp_path,run_id='REPLAY',session_date=SESSION,fetch_chain=no_fetch,publish_macro_overlay=False)
    assert result['status']=='COMPLETE' and result['iv_finalization']['drain']['pairs']==2
    with sqlite3.connect(phantom) as c:
        assert c.execute("SELECT * FROM phantom_maintenance_pairs WHERE ticker IN ('ARKF','ARKG','SQQQ','TQQQ','OTHER') ORDER BY ticker").fetchall()==before
        assert c.execute('SELECT * FROM chain_snapshots ORDER BY ticker,option_symbol').fetchall()==raw
        assert c.execute("SELECT count(*) FROM phantom_maintenance_pairs WHERE ticker IN ('SPY','QQQ') AND status='PENDING_IV'").fetchone()[0]==0
    with sqlite3.connect(cache) as c:assert c.execute("SELECT * FROM iv_history WHERE source='marketdata' ORDER BY ticker").fetchall()==vendor


def test_reference_iv_vendor_disagreement_visible_without_losing_gex(tmp_path):
    first=refresh_completed_session_gex(repository_root=tmp_path,run_id='FIRST',session_date=SESSION,fetch_chain=_payload,publish_macro_overlay=False)
    assert first['status']=='COMPLETE'
    phantom,cache=_iv_paths(tmp_path)
    with sqlite3.connect(cache) as c:
        c.execute("UPDATE iv_history SET atm_iv=.37,source='marketdata',updated_at='original' WHERE ticker='SPY'")
        before=c.execute("SELECT * FROM iv_history WHERE ticker='SPY'").fetchone()
    with sqlite3.connect(phantom) as c:c.execute("UPDATE phantom_maintenance_pairs SET status='PENDING_IV' WHERE ticker='SPY'")
    result=refresh_completed_session_gex(repository_root=tmp_path,run_id='REPLAY',session_date=SESSION,fetch_chain=_payload,publish_macro_overlay=False)
    assert result['status']=='COMPLETE' and result['gex_status']=='COMPLETE'
    assert result['iv_finalization']['status']=='COMPLETE_WITH_EXCLUSIONS'
    assert result['iv_finalization']['warnings'][0]['status']=='IV_CONFLICT'
    with sqlite3.connect(cache) as c:assert c.execute("SELECT * FROM iv_history WHERE ticker='SPY'").fetchone()==before


def test_reference_iv_cache_failure_partial_then_saved_retry(tmp_path,monkeypatch):
    from scripts import finalize_phantom_weekly_snapshot as finalizer
    original=finalizer._write_iv_cache
    def fail(*a,**kw):raise RuntimeError('SAVED_FIXTURE_CACHE_FAILURE')
    monkeypatch.setattr(finalizer,'_write_iv_cache',fail)
    result=refresh_completed_session_gex(repository_root=tmp_path,run_id='FAIL',session_date=SESSION,fetch_chain=_payload,publish_macro_overlay=False)
    assert result['status']=='PARTIAL' and result['gex_status']=='COMPLETE'
    assert result['iv_finalization']['status']=='STOPPED_PARTIAL'
    phantom,cache=_iv_paths(tmp_path)
    with sqlite3.connect(phantom) as c:assert c.execute("SELECT count(*) FROM phantom_maintenance_pairs WHERE status='PENDING_IV'").fetchone()[0]==2
    monkeypatch.setattr(finalizer,'_write_iv_cache',original)
    def no_fetch(ticker):raise AssertionError('no repeated provider calls')
    replay=refresh_completed_session_gex(repository_root=tmp_path,run_id='RETRY',session_date=SESSION,fetch_chain=no_fetch,publish_macro_overlay=False)
    assert replay['status']=='COMPLETE' and replay['iv_finalization']['status']=='COMPLETE'


def test_reference_iv_reused_daily_and_lost_cache_receipt(tmp_path):
    first=refresh_completed_session_gex(repository_root=tmp_path,run_id='FIRST',session_date=SESSION,fetch_chain=_payload,publish_macro_overlay=False)
    assert first['status']=='COMPLETE'
    phantom,cache=_iv_paths(tmp_path)
    with sqlite3.connect(cache) as c:c.execute("DELETE FROM iv_history WHERE ticker='QQQ'")
    base=tmp_path/'base.json';base.write_text(json.dumps({'extras':{},'macro_authority':'ADVISORY_ONLY'}))
    def no_fetch(ticker):raise AssertionError('no provider in daily reuse')
    result=synchronise_completed_session_gex(repository_root=tmp_path,run_id='REUSED',session_date=SESSION,base_macro_path=base,fetch_chain=no_fetch)
    assert result['publication_action']=='REUSED_DAILY_CURRENT'
    assert result['status']=='COMPLETE'
    assert result['iv_finalization']['missing_receipts_requeued']==[('QQQ',SESSION.isoformat())]
    with sqlite3.connect(cache) as c:assert c.execute("SELECT atm_iv FROM iv_history WHERE ticker='QQQ'").fetchone()[0]==.25


def test_gex_greek_preparation_does_not_invent_prices_or_mutate_raw_data():
    import pandas as pd
    from canonical_data.gamma_exposure_store import prepare_gex_greeks
    from macro_domain.gamma_exposure import GammaExposureConfig
    rows = pd.DataFrame([
        dict(side="call", underlying_price=100, strike=100, dte=30, bid=None, ask=None, mid=5, last=5, gamma=None, iv=None),
        dict(side="put", underlying_price=100, strike=200, dte=30, bid=0.9, ask=1.1, gamma=None, iv=None),
        dict(side="call", underlying_price=100, strike=100, dte=30, bid=4.9, ask=5.1, gamma=None, iv=None),
    ])
    original = rows.copy(deep=True)
    calculated, diagnostics = prepare_gex_greeks(rows, GammaExposureConfig())
    pd.testing.assert_frame_equal(rows, original)
    assert calculated.loc[:1, "gamma"].isna().all()
    assert calculated.loc[2, "gamma"] > 0
    assert diagnostics["Greek_Computed_Contracts"] == 1
    assert diagnostics["Greek_Unresolved_Contracts"] == 2


def test_failed_required_session_refresh_clears_prior_gex_without_blocking_core(
    tmp_path: Path,
) -> None:
    macro_dir = tmp_path / "dropbox" / "macro"
    macro_dir.mkdir(parents=True)
    macro_path = macro_dir / "macro_intelligence_latest.json"
    macro_path.write_text(
        json.dumps({
            "contract_version": "macro_contract_v1_0",
            "gex_regime_score": 0.70,
            "gex_available": True,
            "extras": {
                "gex": {
                    "session_date": "2026-09-04",
                    "net_gex_bn": 12.5,
                }
            },
            "conflict_flags": [],
        }),
        encoding="utf-8",
    )

    def unavailable(_: str) -> dict:
        raise RuntimeError("provider unavailable")

    result = refresh_completed_session_gex(
        repository_root=tmp_path,
        run_id="RUN-FAIL",
        session_date=SESSION,
        fetch_chain=unavailable,
    )
    assert result["status"] == "UNAVAILABLE"
    assert result["authority"] == "ADVISORY_ONLY"
    macro = json.loads(macro_path.read_text(encoding="utf-8"))
    assert macro["gex_available"] is False
    assert macro["gex_regime_score"] is None
    assert macro["extras"]["gex"]["session_date"] == SESSION.isoformat()
    assert macro["extras"]["gex"]["state"] == "UNAVAILABLE_REQUIRED_SESSION"


def test_gex_sync_reuses_current_daily_publication_without_mutation(tmp_path: Path) -> None:
    macro_dir = tmp_path / "dropbox" / "macro"
    macro_dir.mkdir(parents=True)
    macro_path = macro_dir / "macro_intelligence_latest.json"
    macro_path.write_text(json.dumps({"extras": {}, "macro_authority": "ADVISORY_ONLY"}), encoding="utf-8")
    first = refresh_completed_session_gex(
        repository_root=tmp_path,
        run_id="DAILY",
        session_date=SESSION,
        fetch_chain=_payload,
    )
    assert first["status"] == "COMPLETE"
    market = tmp_path / "dropbox" / "market_data"
    governed = [
        macro_path,
        market / "avshunter_gex_proxy.csv",
        market / "avshunter_gex_by_strike.csv",
        market / "avshunter_gex_run_manifest.json",
    ]
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in governed}

    def must_not_fetch(_: str) -> dict:
        raise AssertionError("current daily GEX must be reused")

    result = synchronise_completed_session_gex(
        repository_root=tmp_path,
        run_id="EVENING",
        session_date=SESSION,
        base_macro_path=macro_path,
        fetch_chain=must_not_fetch,
    )
    after = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in governed}
    assert result["status"] == "COMPLETE"
    assert result["publication_action"] == "REUSED_DAILY_CURRENT"
    assert result["base_macro_mutated"] is False
    assert before == after
    runtime = json.loads(Path(result["runtime_macro_path"]).read_text(encoding="utf-8"))
    assert runtime["gex_available"] is True
    assert runtime["runtime_gex_sync"]["source_state"] == "REUSED_DAILY_CURRENT"


def test_gex_sync_refreshes_invalid_daily_source_only_in_run_scope(tmp_path: Path) -> None:
    macro_dir = tmp_path / "dropbox" / "macro"
    macro_dir.mkdir(parents=True)
    macro_path = macro_dir / "macro_intelligence_latest.json"
    macro_path.write_text(json.dumps({"extras": {}, "macro_authority": "ADVISORY_ONLY"}), encoding="utf-8")
    first = refresh_completed_session_gex(
        repository_root=tmp_path,
        run_id="DAILY",
        session_date=SESSION,
        fetch_chain=_payload,
    )
    assert first["status"] == "COMPLETE"
    market = tmp_path / "dropbox" / "market_data"
    manifest_path = market / "avshunter_gex_run_manifest.json"
    stale = json.loads(manifest_path.read_text(encoding="utf-8"))
    stale["session_date"] = "2026-09-10"
    manifest_path.write_text(json.dumps(stale), encoding="utf-8")
    governed = [
        macro_path,
        market / "avshunter_gex_proxy.csv",
        market / "avshunter_gex_by_strike.csv",
        manifest_path,
    ]
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in governed}
    result = synchronise_completed_session_gex(
        repository_root=tmp_path,
        run_id="EVENING",
        session_date=SESSION,
        base_macro_path=macro_path,
        fetch_chain=_payload,
    )
    after = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in governed}
    assert result["status"] == "COMPLETE", result.get("error")
    assert result["publication_action"] == "REFRESHED_RUN_SCOPED"
    assert result["daily_publication_error"]
    assert before == after
    runtime = json.loads(Path(result["runtime_macro_path"]).read_text(encoding="utf-8"))
    assert runtime["gex_available"] is True
    assert runtime["extras"]["gex"]["session_date"] == SESSION.isoformat()
    assert runtime["runtime_gex_sync"]["source_state"] == "REFRESHED_RUN_SCOPED"
