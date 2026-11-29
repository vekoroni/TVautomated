from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from macro_board.dollar_evidence import dollar_evidence


def payload():
    return {'as_of_session': '2026-11-27', 'built_at_utc': '2026-11-30T14:10:00Z',
            'conditions': {'current': {'dollar': 'STRENGTHENING'},
                           'current_values': {'dollar': 1.2},
                           'observations': {'dollar': {'oldest': '2026-11-20'}}},
            'overnight': {'as_of': '2026-11-30T14:10:00Z', 'groups': {'fx': [
                {'symbol': 'DX-Y.NYB', 'name': 'US Dollar Index (ICE)', 'last': 104.,
                 'last_bar_utc': '2026-11-30T14:05:00Z', 'source': 'YFINANCE', 'state': 'OK', 'stale': False,
                 'reference': 103., 'change_pct': .97},
                {'symbol': 'EURUSD=X', 'name': 'EUR/USD', 'last': 1.09,
                 'last_bar_utc': '2026-11-30T14:05:00Z', 'source': 'YFINANCE', 'state': 'OK', 'stale': False}]}}}


def test_fred_history_and_monday_market_quote_are_distinct_immutable_facts():
    p = payload(); before = deepcopy(p); v = dollar_evidence(p)
    assert v['historical']['observation_date'] == '2026-11-20'
    assert v['historical']['freshness']['status'] != 'STALE'
    assert v['historical']['not_live'] is True
    assert v['current']['dxy']['status'] == 'AVAILABLE'
    assert v['current']['rows'][0]['last_bar_utc'] == '2026-11-30T14:05:00Z'
    assert p == before


def test_new_capture_clock_cannot_make_friday_quotes_current_on_monday():
    p = payload()
    for r in p['overnight']['groups']['fx']: r['last_bar_utc'] = '2026-11-27T22:00:00Z'
    v = dollar_evidence(p)
    assert v['current']['dxy']['status'] == 'STALE'
    assert v['current']['status'] != 'AVAILABLE'


def test_fx_cannot_substitute_for_missing_dxy():
    p = payload(); p['overnight']['groups']['fx'].pop(0)
    v = dollar_evidence(p)
    assert v['current']['dxy']['status'] == 'MISSING'
    assert v['current']['fx_status'] == 'AVAILABLE'


def test_unknown_future_and_invalid_quote_values_remain_unavailable():
    for field, value in [('last_bar_utc', None), ('last_bar_utc', '2026-11-30T14:15:00Z'), ('last', 0)]:
        p = payload(); p['overnight']['groups']['fx'][0][field] = value
        assert dollar_evidence(p)['current']['dxy']['status'] != 'AVAILABLE'


def test_monday_launch_orders_all_market_refresh_before_board_without_execution():
    source = (Path(__file__).parents[1] / 'Run-MacroInputs.ps1').read_text(encoding='utf-8-sig')
    assert source.index('$publish += New-Step "futures_refresh"') < source.index('$publish += New-Step "board"')
    assert '@("--all-market-data")' in source


def test_current_evidence_uses_shared_source_health_owner():
    from contracts.macro_health import assess_macro_health
    p = payload(); v = dollar_evidence(p)
    expected = assess_macro_health({'extras': {'overnight': {'document': p['overnight']}}},
                                   now=datetime(2026,11,30,14,10,tzinfo=timezone.utc))
    assert v['current']['rows'][0]['session_assessment'] == expected['source_health']['fx']['instruments'][0]['session_assessment']


def test_future_cycle_keeps_historical_direction_but_uses_fred_native_cadence():
    from macro_board.cycle_evidence import driver_readings
    from macro_board.operating_cycle import load_policy
    p = payload(); row = driver_readings(p, {}, load_policy())['dollar']
    assert row['state'] == 'STRENGTHENING'
    assert row['status'] == 'OBSERVED'
    assert row['source_values'][0]['observation_date'] == '2026-11-20'
    assert row['dimensions']['current']['dxy']['status'] == 'AVAILABLE'


def test_monday_all_market_refresh_carries_current_dollar_receipt_without_providers(monkeypatch):
    from scripts import refresh_futures_snapshot as refresh
    p = payload(); now = datetime(2026,11,30,14,10,tzinfo=timezone.utc)
    class Extractor:
        def __init__(self, **kwargs): self.errors = []
        def _closes(self, *args): return []
        def _json(self, *args, **kwargs):
            raise AssertionError('This saved-dollar fixture must not request JSON')
        def _volatility(self, *args): return []
        def _premarket(self, *args): return []
    class Collector:
        OvernightExtractor = Extractor
        OVERNIGHT_SINCE_US_CLOSE = {'fx': [('DX-Y.NYB', 'DXY'), ('EURUSD=X', 'EUR/USD')]}
        OVERNIGHT_SESSIONS = {}
        @staticmethod
        def measure_since_us_close(symbol, *args):
            return deepcopy(next(r for r in p['overnight']['groups']['fx'] if r['symbol'] == symbol))
        @staticmethod
        def summarise_group(rows): return {'of': len(rows)}
    monkeypatch.setattr(refresh, 'collector', lambda: Collector)
    monkeypatch.delenv('AVSH_RUN_SESSION', raising=False)
    document = {'us_reference_session': '2026-11-27', 'us_reference_close_utc': '2026-11-27T18:00:00Z', 'groups': {}}
    refreshed = refresh.refresh_document(document, now=now, all_market_data=True)
    evidence = refreshed['market_refresh']['dollar_evidence']
    assert evidence['dxy']['status'] == 'AVAILABLE'
    assert evidence['dxy']['last_bar_utc'] == '2026-11-30T14:05:00Z'
    assert evidence['fx_status'] == 'AVAILABLE'
    assert document['groups'] == {}
