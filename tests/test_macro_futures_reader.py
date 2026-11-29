"""S6 business rules: a futures row carries its own quote time and provider; a missing session is MISSING.

Unit fixtures below copy the provider's field shapes from tastytrade quotes read on 27-28 Nov 2026
(/CLF7, /CLG7, /SR3Z6, /SR3H7). Last-trade dates marked SYNTHETIC are test values, not provider facts.
"""

import json
from pathlib import Path

import pytest

from contracts import tastytrade_futures as tf

ROOT = Path(__file__).resolve().parents[1]
SESSION = '2026-11-27'
FETCHED = '2026-11-28T10:00:00Z'

CLF7_QUOTE = {"ask": "83.41", "bid": "83.29", "close": "83.08", "close-price-type": "Preliminary",
              "instrument-type": "Future", "last": "83.33", "mark": "83.33", "mid": "83.35",
              "prev-close": "83.68", "prev-close-date": "2026-11-25", "prev-close-price-type": "Final",
              "summary-date": "2026-11-27", "symbol": "/CLF7", "updated-at": "2026-11-27T19:56:01.870Z"}
SR3Z6_QUOTE = {"close": "95.73", "close-price-type": "Preliminary", "last": "95.7275", "mark": "95.7275",
               "prev-close": "95.735", "prev-close-date": "2026-11-25", "prev-close-price-type": "Final",
               "summary-date": "2026-11-27", "symbol": "/SR3Z6", "updated-at": "2026-11-27T18:15:00.864Z"}
SR3H7_QUOTE = {"close": "95.475", "close-price-type": "Preliminary", "last": "95.47", "mark": "95.47",
               "prev-close": "95.505", "prev-close-date": "2026-11-25", "prev-close-price-type": "Final",
               "summary-date": "2026-11-27", "symbol": "/SR3H7", "updated-at": "2026-11-27T18:15:00.826Z"}


def listing(code, *pairs):
    return [{"symbol": s, "product-code": code, "last-trade-date": d, "expiration-date": d} for s, d in pairs]


LISTINGS = {
    'CL': listing('CL', ('/CLG7', '2027-01-20'), ('/CLF7', '2026-12-17'), ('/CLZ6', '2026-11-19')),  # SYNTHETIC dates
    'SR3': listing('SR3', ('/SR3H7', '2027-06-15'), ('/SR3Z6', '2027-03-16')),  # provider: SR3H7 last trade 2027-06-15
}


class FakeBroker:
    def __init__(self, listings=None, quotes=None, fail=None, refuse=None):
        self.listings, self.quotes, self.fail, self.calls = listings or {}, quotes or [], fail, []
        self.refuse = set(refuse or ())

    def __enter__(self):
        if self.fail:
            raise self.fail
        return self

    def __exit__(self, *a):
        return False

    def futures(self, product_codes, per_page=500):
        self.calls.append(('futures', tuple(product_codes)))
        if self.refuse and product_codes[0] in self.refuse:
            self.refuse.discard(product_codes[0])
            from bridge.tastytrade_readonly_mcp import BrokerMcpError
            raise BrokerMcpError('broker read tool returned an error')
        return {'items': [x for c in product_codes for x in self.listings.get(c, [])]}

    def quote(self, symbols, instrument_type):
        self.calls.append(('quote', tuple(symbols), instrument_type))
        return {'items': [q for q in self.quotes if q['symbol'] in symbols]}


def cfg_only(*keys):
    cfg = tf.load_config()
    return {**cfg, 'products': [p for p in cfg['products'] if p['key'] in keys]}


# ── S6.2 symbol sets come from config ────────────────────────────────────────

def test_health_symbol_sets_come_from_config_and_equal_the_former_literals():
    assert tf.health_symbols(group='us_futures') == {'ES=F', 'NQ=F', 'YM=F', 'RTY=F'}
    assert tf.health_symbols(group='rates_commodities') == {'ZN=F', 'CL=F', 'GC=F'}
    assert tf.provider_futures_symbols('yfinance') == {'ES=F', 'NQ=F', 'YM=F', 'RTY=F', 'ZN=F', 'CL=F', 'GC=F'}


def test_macro_health_and_source_sessions_read_the_config_owner():
    for path in ('contracts/macro_health.py', 'contracts/macro_source_sessions.py',
                 'Enhancements/colab/avshunter_market_intelligence_v5_4_3.py'):
        text = (ROOT / path).read_text(encoding='utf-8')
        assert "{'ES=F', 'NQ=F', 'YM=F', 'RTY=F', 'ZN=F', 'CL=F', 'GC=F'}" not in text, path
        assert "{'ES=F','NQ=F','YM=F','RTY=F'}" not in text, path


# ── S6.1 each row keeps the provider quote time and provider ─────────────────

def test_row_keeps_provider_quote_time_never_the_fetch_time():
    doc = tf.build_snapshot(cfg_only('CL'), {'CL': LISTINGS['CL']}, [CLF7_QUOTE], SESSION, FETCHED)
    row = next(r for r in doc['rows'] if r['symbol'] == '/CLF7')
    assert row['quote_updated_at'] == '2026-11-27T19:56:01.870Z'
    assert row['quote_updated_at'] != FETCHED and doc['captured_at_utc'] == FETCHED
    assert row['provider'] == 'tastytrade' and row['status'] == 'OK'
    assert row['product_code'] == 'CL' and row['last_trade_date'] == '2026-12-17'


def test_settlement_is_the_final_price_on_or_before_the_session_not_the_preliminary_close():
    doc = tf.build_snapshot(cfg_only('CL'), {'CL': LISTINGS['CL']}, [CLF7_QUOTE], SESSION, FETCHED)
    row = next(r for r in doc['rows'] if r['symbol'] == '/CLF7')
    assert (row['settlement_price'], row['settlement_date'], row['settlement_type']) == (83.68, '2026-11-25', 'Final')
    assert (row['preliminary_close'], row['preliminary_close_date']) == (83.08, '2026-11-27')


def test_a_final_close_after_the_reference_session_is_not_used():
    q = {**CLF7_QUOTE, 'close-price-type': 'Final', 'summary-date': '2026-11-30', 'close': '84.00'}
    assert tf.settlement(q, SESSION) == (83.68, '2026-11-25', 'Final')
    q2 = {**CLF7_QUOTE, 'close-price-type': 'Final', 'close': '83.08'}
    assert tf.settlement(q2, SESSION) == (83.08, '2026-11-27', 'Final')


def test_expired_contracts_are_not_captured_and_nearest_n_are():
    picked = tf.nearest_contracts(LISTINGS['CL'], SESSION, 2)
    assert [c['symbol'] for c in picked] == ['/CLF7', '/CLG7']


# ── S6.5 a lapsed or partial session is MISSING per row ──────────────────────

def test_lapsed_broker_session_is_missing_per_row_never_neutral():
    from bridge.tastytrade_readonly_mcp import BrokerCredentialUnavailable
    doc = tf.capture(lambda: FakeBroker(fail=BrokerCredentialUnavailable('missing broker OAuth environment')),
                     SESSION, FETCHED, cfg=cfg_only('CL', 'SR3'))
    assert doc['status'] == 'MISSING'
    assert {r['product_key'] for r in doc['rows']} == {'CL', 'SR3'}
    for r in doc['rows']:
        assert r['status'] == 'MISSING' and r['reason'] == 'BROKER_SESSION_UNAVAILABLE'
        assert r['settlement_price'] is None and r['last'] is None and r['quote_updated_at'] is None


def test_symbol_the_provider_does_not_quote_is_missing_and_snapshot_degraded():
    broker = FakeBroker(listings=LISTINGS, quotes=[CLF7_QUOTE])
    doc = tf.capture(lambda: broker, SESSION, FETCHED, cfg=cfg_only('CL'), sleep=lambda s: None)
    by = {r['symbol']: r for r in doc['rows']}
    assert by['/CLF7']['status'] == 'OK'
    assert by['/CLG7']['status'] == 'MISSING' and by['/CLG7']['reason'] == 'NOT_QUOTED_BY_PROVIDER'
    assert doc['status'] == 'DEGRADED'


def test_capture_calls_the_provider_once_per_product_and_once_for_quotes():
    broker = FakeBroker(listings=LISTINGS, quotes=[CLF7_QUOTE, SR3Z6_QUOTE, SR3H7_QUOTE])
    waits = []
    tf.capture(lambda: broker, SESSION, FETCHED, cfg=cfg_only('CL', 'SR3'), sleep=waits.append)
    assert [c[0] for c in broker.calls] == ['futures', 'futures', 'quote']
    assert broker.calls[-1][2] == 'Future'
    assert waits == [1.2, 1.2]  # calls are spaced for the provider's futures rate-limit bucket


def test_a_rate_limited_listing_is_retried_once_then_missing():
    broker = FakeBroker(listings=LISTINGS, quotes=[CLF7_QUOTE, SR3Z6_QUOTE, SR3H7_QUOTE], refuse={'SR3'})
    waits = []
    doc = tf.capture(lambda: broker, SESSION, FETCHED, cfg=cfg_only('CL', 'SR3'), sleep=waits.append)
    assert [c[1] for c in broker.calls if c[0] == 'futures'] == [('CL',), ('SR3',), ('SR3',)]
    assert 2.0 in waits and doc['provider_errors'] == []
    assert {r['symbol'] for r in doc['rows'] if r['status'] == 'OK'} == {'/CLF7', '/SR3Z6', '/SR3H7'}


def test_raw_provider_quotes_are_archived_verbatim_with_hash():
    broker = FakeBroker(listings=LISTINGS, quotes=[CLF7_QUOTE])
    doc = tf.capture(lambda: broker, SESSION, FETCHED, cfg=cfg_only('CL'), sleep=lambda s: None)
    assert doc['raw_provider']['quotes'] == [CLF7_QUOTE]
    assert len(doc['raw_provider_sha256']) == 64


# ── S6.3 /VX is its own group and identity ───────────────────────────────────

def test_vix_futures_are_their_own_group_never_the_cash_vix_group():
    vx = next(p for p in tf.load_config()['products'] if p['key'] == 'VX')
    assert vx['group'] == 'vix_futures' and vx['identity'] == 'CFE_VIX_FUTURE_NOT_SPOT_VIX'
    doc = tf.build_snapshot(cfg_only('VX'), {'VX': listing('VX', ('/VXZ26', '2026-12-16'))}, [], SESSION, FETCHED)
    assert doc['groups'] == {'vix_futures': ['/VXZ26']}
    assert doc['rows'][0]['group'] != 'volatility'


# ── S6.4 Fed-path MODEL from /SR3 plus the target range ──────────────────────

def test_fed_path_model_is_labelled_model_context_only_with_reference_quarters():
    doc = tf.build_snapshot(cfg_only('SR3'), {'SR3': LISTINGS['SR3']}, [SR3Z6_QUOTE, SR3H7_QUOTE], SESSION, FETCHED)
    model = tf.fed_path_model(doc['rows'], {'lower_pct': 3.5, 'upper_pct': 3.75, 'observation_date': '2026-11-25'}, SESSION)
    assert model['source_kind'] == 'MODEL' and model['authority'] == 'CONTEXT_ONLY'
    assert model['check'] == 'PREREGISTERED_NOT_RUN'
    z6, h7 = model['periods']
    assert (z6['contract'], z6['reference_start'], z6['reference_end']) == ('/SR3Z6', '2026-12-16', '2027-03-17')
    assert (h7['reference_start'], h7['reference_end']) == ('2027-03-17', '2027-06-16')
    assert z6['implied_rate_pct'] == pytest.approx(4.265) and h7['implied_rate_pct'] == pytest.approx(4.495)
    assert z6['vs_target_mid_bp'] == pytest.approx(63.999, abs=0.01)
    assert h7['change_vs_previous_period_bp'] == pytest.approx(23.0)
    assert z6['settlement_date'] == '2026-11-25'
    assert model['per_meeting']['status'] == 'NOT_COMPUTED'


def test_fed_path_model_is_missing_without_target_range_or_settlements():
    assert tf.fed_path_model([], {'status': 'MISSING'}, SESSION)['status'] == 'MISSING'
    doc = tf.build_snapshot(cfg_only('SR3'), {'SR3': LISTINGS['SR3']}, [], SESSION, FETCHED)
    m = tf.fed_path_model(doc['rows'], {'lower_pct': 3.5, 'upper_pct': 3.75}, SESSION)
    assert m['status'] == 'MISSING' and m['periods'] == []


# ── wiring: board source, cycle raw input, refresh script ────────────────────

def test_futures_snapshot_is_a_recorded_raw_input_and_a_board_source():
    from macro_board.operating_cycle import RAW_INPUT_KEYS
    assert 'futures_snapshot' in RAW_INPUT_KEYS
    board = json.loads((ROOT / 'macro_board/config/macro_board_config_v1.json').read_text(encoding='utf-8'))
    assert board['sources']['futures_snapshot'] == tf.load_config()['tastytrade']['snapshot_path']


def test_saved_snapshot_resolves_cl_tripwire_measurement():
    from macro_board.operating_cycle import load_policy
    from macro_board.cycle_tripwires import measure_cl
    doc = tf.build_snapshot(cfg_only('CL'), {'CL': LISTINGS['CL']}, [CLF7_QUOTE], SESSION, FETCHED)
    m = measure_cl(doc['rows'], SESSION, load_policy())
    assert m['status'] == 'OK' and m['value'] == 83.68 and m['contract'] == '/CLF7'
    assert m['quote_updated_at'] == '2026-11-27T19:56:01.870Z'




# ── acceptance: a saved provider fixture reproduces the rows exactly ─────────

FIXTURE = ROOT / 'tests/fixtures/tastytrade_futures_20261128'
