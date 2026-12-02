"""SCN-01: observed quotes, never manufactured executable liquidity."""
import math
import pandas as pd
import pytest
from scripts import avshunter_universe_scanner as scanner
from domain.scanner_evidence import quote_state


@pytest.mark.parametrize('bid,ask,mid,state', [
    (1, 1.1, 1.05, 'OBSERVED_TWO_SIDED'),
    (0, 1, .5, 'ZERO_BID'), (0, None, 1, 'ZERO_BID'),
    (None, 1, .5, 'ONE_SIDED'), (None, None, 1, 'INDICATIVE_ONLY'),
    (2, 1, 1.5, 'CROSSED'), (math.inf, 1, None, 'NONFINITE'),
    (-1, 1, None, 'INVALID'), (None, None, None, 'MISSING'),
    (1, 1.1, math.nan, 'OBSERVED_TWO_SIDED'),
    (None, None, math.nan, 'NONFINITE'),
])
def test_quote_states(bid, ask, mid, state):
    assert quote_state(bid, ask, mid) == state


def test_marketdata_keeps_zero_missing_and_observed_ask(monkeypatch):
    raw = {'s': 'ok', 'optionSymbol': ['EXACT1', 'EXACT2'],
           'side': ['call'] * 2, 'strike': [100] * 2,
           'expiration': [1798761600] * 2,
           'bid': [0, None], 'ask': [2, None], 'mid': [1, 1],
           'updated': [1796200000] * 2, 'iv': [.3] * 2}
    monkeypatch.setattr(scanner, 'marketdata_get', lambda *a, **k: raw)
    result = scanner.fetch_options_chain_marketdata('ABC')
    assert result[0]['last_quote']['bid'] == 0
    assert result[0]['last_quote']['ask'] == 2
    assert result[1]['last_quote']['bid'] is None
    assert result[1]['quote_state'] == 'INDICATIVE_ONLY'
    assert result[0]['option_symbol'] == 'EXACT1'
    assert result[0]['raw_evidence_hash'] == result[1]['raw_evidence_hash']
    assert result[0]['provider_quote_time'] == 1796200000
    assert result[0]['multiplier'] is None


@pytest.mark.parametrize('bid,ask', [(0, 1), (2, 1), (float('inf'), 1), (None, 1)])
def test_invalid_quotes_cannot_be_shortlisted(bid, ask):
    row = {'contract_type': 'call', 'strike_price': 100,
           'expiration_date': pd.Timestamp.now().normalize() + pd.Timedelta(days=20),
           'bid': bid, 'ask': ask, 'implied_volatility': .3}
    assert scanner.score_long_contracts('ABC', pd.DataFrame([row]), 100,
                                      {'decision': 'GO', 'direction': 'CALL', 'score': 80, 'rv': .4}) == []


def test_provider_partial_arrays_do_not_drop_exact_contracts(monkeypatch):
    raw = {'optionSymbol': ['EXACT1', 'EXACT2'], 'bid': [1, 2], 'ask': [1.1, 2.1],
           'updated': [1796200000], 'expiration': [1798761600] * 2}
    monkeypatch.setattr(scanner, 'marketdata_get', lambda *a, **k: raw)
    result = scanner.fetch_options_chain_marketdata('NAN')
    assert len(result) == 2
    assert result[1]['provider_quote_time'] is None
    assert result[0]['underlying'] == 'NAN'
    assert 'updated' in result[0]['request_parameters']['columns']


def test_cached_live_fallback_records_actual_request_without_changing_quotes(monkeypatch):
    responses = iter([{'s': 'cache_miss'}, {'s': 'ok', 'optionSymbol': ['EXACT'],
        'bid': [1.001], 'ask': [1.009], 'mid': [1.005], 'expiration': [1798761600]}])
    monkeypatch.setattr(scanner, 'marketdata_get', lambda *a, **k: next(responses))
    row = scanner.fetch_options_chain_marketdata('ABC')[0]
    assert 'mode' not in row['request_parameters']
    assert row['last_quote']['bid'] == 1.001 and row['last_quote']['ask'] == 1.009
    assert row['quote_state'] == 'OBSERVED_TWO_SIDED'
