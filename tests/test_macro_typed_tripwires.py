"""S5 typed tripwire registry (merged macro design, prompt 3 item 2, MME-G8, B5; ACK 27 Nov 2026).

Business rules:
- An alert fires only from its own registered series and unit; no proxy resolves a call it does not measure
  (HYG/LQD never resolves an HY OAS call; USO is an ETF price, never an oil price; FRED VIXCLS is not Cboe VIX).
- Percent and basis points convert only where the registry allows it, and the conversion is shown; any other
  unit difference is UNIT_MISMATCH, never a silent comparison.
- The exact measured value is kept (HY OAS 3.72, not a rounded copy) with its own observation date.
- VIX term structure is built from the Cboe legs, each with its own date; a missing or stale leg makes the derived
  slope/ratio unassessed, and legs on different dates are a CONFLICT.
- WTI is the /CL front month under the roll rule (ACK Q6): roll to the next contract five business days before the
  front contract's last trade date; the price is the provider's final prior-day settlement.
- v2 authored input may carry typed alerts; one owner holds the raw-input whitelist.
"""
import json
from pathlib import Path

import pandas as pd
import pytest

from macro_board.cycle_tripwires import (cl_front_contract, evaluate_condition, measure_cl, measure_vix_term,
                                         registry, validate_alerts)
from macro_board.operating_cycle import RAW_INPUT_KEYS, load_policy

FIXTURE = Path(__file__).parent / 'fixtures' / 'rel01b_saved_macro_20261126'
POLICY = load_policy()
REG = registry(POLICY)


def _ok(value, unit, day='2026-11-24'):
    return {'value': value, 'status': 'OK', 'unit': unit, 'observation_date': day, 'source_kind': 'MEASURED'}


# ── registry ────────────────────────────────────────────────────────────────

def test_every_registered_series_declares_source_unit_and_identity():
    for name, entry in REG.items():
        assert entry['source'] and entry['unit'] and entry['identity'], name


def test_hyg_lqd_and_uso_are_typed_as_etf_prices_not_credit_or_oil():
    assert REG['HYG_LQD_RATIO']['identity'] == 'ETF_PRICE_RATIO_NOT_OAS'
    assert REG['USO']['identity'] == 'ETF_PRICE_NOT_OIL'
    assert REG['/CL']['unit'] == 'USD_PER_BARREL' and REG['USO']['unit'] == 'USD'


# ── conditions ──────────────────────────────────────────────────────────────

def test_an_hy_oas_alert_fires_from_its_own_series():
    m = {'BAMLH0A0HYM2': _ok(3.72, 'PERCENT')}
    r = evaluate_condition({'series': 'BAMLH0A0HYM2', 'operator': 'GE', 'level': 3.5, 'unit': 'PERCENT'}, m, REG)
    assert r['status'] == 'TRIGGERED' and r['measurement']['value'] == 3.72


def test_basis_points_convert_explicitly_for_a_spread_series():
    m = {'BAMLH0A0HYM2': _ok(3.72, 'PERCENT')}
    r = evaluate_condition({'series': 'BAMLH0A0HYM2', 'operator': 'GE', 'level': 400, 'unit': 'BASIS_POINTS'}, m, REG)
    assert r['status'] == 'NOT_TRIGGERED'
    assert r['conversion'] == {'from_unit': 'PERCENT', 'to_unit': 'BASIS_POINTS', 'factor': 100,
                               'value_in_condition_unit': 372.0}
    assert r['measurement']['value'] == 3.72          # the measured value itself is never rewritten


def test_a_unit_the_series_does_not_measure_is_a_mismatch_not_a_comparison():
    m = {'VIX': _ok(28.29, 'INDEX_POINTS', '2026-11-25')}
    r = evaluate_condition({'series': 'VIX', 'operator': 'GE', 'level': 25, 'unit': 'PERCENT'}, m, REG)
    assert r['status'] == 'UNIT_MISMATCH' and r['fired'] is None


def test_no_proxy_resolves_a_missing_oas_call():
    m = {'HYG_LQD_RATIO': _ok(0.73, 'RATIO', '2026-11-25'), 'BAMLH0A0HYM2': {'value': None, 'status': 'MISSING'}}
    r = evaluate_condition({'series': 'BAMLH0A0HYM2', 'operator': 'GE', 'level': 4.0, 'unit': 'PERCENT'}, m, REG)
    assert r['status'] == 'UNASSESSED_SOURCE' and r['fired'] is None
    assert r['measurement'].get('series', 'BAMLH0A0HYM2') == 'BAMLH0A0HYM2'


def test_an_oil_price_call_is_never_resolved_by_uso():
    m = {'USO.close': _ok(80.1, 'USD', '2026-11-25')}
    r = evaluate_condition({'series': 'USO', 'operator': 'GE', 'level': 70, 'unit': 'USD_PER_BARREL'}, m, REG)
    assert r['status'] == 'UNIT_MISMATCH'
    r = evaluate_condition({'series': '/CL', 'operator': 'GE', 'level': 70, 'unit': 'USD_PER_BARREL'}, m, REG)
    assert r['status'] == 'UNASSESSED_SOURCE'


def test_an_unregistered_series_is_not_assessed():
    r = evaluate_condition({'series': 'MYSTERY', 'operator': 'GE', 'level': 1, 'unit': 'RATIO'}, {}, REG)
    assert r['status'] == 'UNREGISTERED_SERIES'


def test_closes_above_applies_only_to_closing_values():
    m = {'SPY.close': _ok(701.0, 'USD', '2026-11-25'), 'WALCL': _ok(6.6e6, 'MILLIONS_USD')}
    assert evaluate_condition({'series': 'SPY', 'operator': 'CLOSES_BELOW', 'level': 700, 'unit': 'USD'}, m, REG)['status'] == 'NOT_TRIGGERED'
    r = evaluate_condition({'series': 'WALCL', 'operator': 'CLOSES_ABOVE', 'level': 1, 'unit': 'MILLIONS_USD'}, m, REG)
    assert r['status'] == 'INVALID_OPERATOR_FOR_SERIES'


def test_a_legacy_v1_tripwire_without_a_unit_is_labelled_not_assumed_silently():
    m = {'DGS2': _ok(3.4, 'PERCENT')}
    r = evaluate_condition({'series': 'DGS2', 'operator': 'LT', 'level': 3.5}, m, REG)
    assert r['status'] == 'TRIGGERED' and r['unit_check'] == 'NOT_STATED_LEGACY_V1_REGISTRY_UNIT_USED'


# ── VIX term structure ──────────────────────────────────────────────────────

def _snapshot(rows):
    return pd.DataFrame(rows, columns=['series', 'value', 'shape', 'as_of', 'source'])


def test_vix_term_legs_carry_their_own_dates_and_the_formulas_are_declared():
    snap = pd.read_csv(FIXTURE / 'vix_term_dxy_snapshot.csv')
    m = measure_vix_term(snap, '2026-11-25', POLICY)
    assert (m['VIX9D']['value'], m['VIX']['value'], m['VIX3M']['value']) == (29.61, 28.29, 26.29)
    assert all(m[k]['observation_date'] == '2026-11-25' and m[k]['status'] == 'OK' for k in ('VIX9D', 'VIX', 'VIX3M'))
    assert m['VIX_TERM_SLOPE_3M_9D']['value'] == pytest.approx(26.29 - 29.61)
    assert m['VIX_TERM_SLOPE_3M_9D']['formula'] == 'VIX3M - VIX9D' and m['VIX_TERM_SLOPE_3M_9D']['unit'] == 'INDEX_POINTS'
    assert m['VIX_TERM_RATIO_3M_SPOT']['value'] == pytest.approx(26.29 / 28.29)
    assert m['VIX_TERM_RATIO_3M_SPOT']['unit'] == 'RATIO'


def test_a_stale_leg_makes_the_slope_unassessed():
    snap = _snapshot([('VIX9D', 29.6, '', '2026-11-24', 'CBOE'), ('VIX', 28.3, '', '2026-11-25', 'CBOE'),
                      ('VIX3M', 26.3, '', '2026-11-25', 'CBOE')])
    m = measure_vix_term(snap, '2026-11-25', POLICY)
    assert m['VIX9D']['status'] == 'STALE'
    assert m['VIX_TERM_SLOPE_3M_9D']['status'] == 'STALE' and m['VIX_TERM_SLOPE_3M_9D']['value'] is None


def test_a_missing_leg_and_a_non_cboe_leg_are_missing():
    snap = _snapshot([('VIX', 28.3, '', '2026-11-25', 'CBOE'), ('VIX3M', 26.3, '', '2026-11-25', 'YFINANCE')])
    m = measure_vix_term(snap, '2026-11-25', POLICY)
    assert m['VIX9D']['status'] == 'MISSING' and m['VIX3M']['status'] == 'MISSING'
    assert m['VIX_TERM_RATIO_3M_SPOT']['status'] == 'MISSING'


def test_two_different_values_for_one_leg_are_a_conflict():
    snap = _snapshot([('VIX', 28.3, '', '2026-11-25', 'CBOE'), ('VIX', 27.0, '', '2026-11-25', 'CBOE'),
                      ('VIX3M', 26.3, '', '2026-11-25', 'CBOE')])
    m = measure_vix_term(snap, '2026-11-25', POLICY)
    assert m['VIX']['status'] == 'CONFLICT' and m['VIX_TERM_RATIO_3M_SPOT']['status'] == 'CONFLICT'


def test_fred_vixcls_is_its_own_identity_not_the_cboe_close():
    assert REG['VIXCLS']['identity'] != REG['VIX']['identity']


# ── WTI /CL ─────────────────────────────────────────────────────────────────

CONTRACTS = [{'symbol': '/CLF7', 'last_trade_date': '2026-12-17'},
             {'symbol': '/CLG7', 'last_trade_date': '2027-01-20'},
             {'symbol': '/CLH7', 'last_trade_date': '2027-02-19'}]


def test_front_month_is_held_until_five_business_days_before_last_trade():
    assert cl_front_contract(CONTRACTS, '2026-12-09', POLICY)['symbol'] == '/CLF7'   # six sessions before 17 Dec
    assert cl_front_contract(CONTRACTS, '2026-12-10', POLICY)['symbol'] == '/CLG7'   # five sessions before: rolled


def test_wti_uses_the_prior_day_settlement_of_the_front_contract_with_a_fred_cross_check():
    rows = [{'symbol': '/CLF7', 'product_code': 'CL', 'last_trade_date': '2026-12-17', 'settlement_price': 58.41,
             'settlement_date': '2026-11-25', 'quote_updated_at': '2026-11-25T19:30:00Z'},
            {'symbol': '/CLG7', 'product_code': 'CL', 'last_trade_date': '2027-01-20', 'settlement_price': 58.70,
             'settlement_date': '2026-11-25', 'quote_updated_at': '2026-11-25T19:30:00Z'}]
    fred = pd.DataFrame({'DCOILWTICO': [58.30]}, index=pd.to_datetime(['2026-11-25']))
    m = measure_cl(rows, '2026-11-25', POLICY, fred=fred)
    assert m['status'] == 'OK' and m['value'] == 58.41 and m['contract'] == '/CLF7'
    assert m['observation_date'] == '2026-11-25' and m['unit'] == 'USD_PER_BARREL'
    assert m['roll_rule'].startswith('Roll 5 business days')
    assert m['cross_check']['series'] == 'DCOILWTICO'
    assert m['cross_check']['difference_usd_per_barrel'] == pytest.approx(0.11)


def test_without_a_saved_futures_snapshot_wti_is_missing():
    m = measure_cl([], '2026-11-25', POLICY)
    assert m['status'] == 'MISSING' and m['value'] is None


def test_an_old_settlement_is_stale():
    rows = [{'symbol': '/CLF7', 'product_code': 'CL', 'last_trade_date': '2026-12-17', 'settlement_price': 58.41,
             'settlement_date': '2026-11-20', 'quote_updated_at': '2026-11-20T19:30:00Z'}]
    assert measure_cl(rows, '2026-11-25', POLICY)['status'] == 'STALE'


# ── v2 alerts and the whitelist owner ───────────────────────────────────────

def test_v2_alerts_need_an_id_a_typed_condition_and_a_meaning():
    good = [{'alert_id': 'A1', 'condition': {'series': 'BAMLH0A0HYM2', 'operator': 'GE', 'level': 4.0, 'unit': 'PERCENT'},
             'meaning': 'Credit stress beyond the house view'}]
    validate_alerts(good)
    with pytest.raises(ValueError):
        validate_alerts([{**good[0], 'condition': {'series': 'BAMLH0A0HYM2', 'operator': 'GE', 'level': 4.0}}])
    with pytest.raises(ValueError):
        validate_alerts(good + good)


def test_one_owner_holds_the_raw_input_whitelist():
    assert 'vix_term_snapshot' in RAW_INPUT_KEYS and 'macro_packet' in RAW_INPUT_KEYS
    root = Path(__file__).resolve().parents[1]
    for path in (root / 'macro_board' / 'operating_cycle.py', root / 'tools' / 'verify_final_macro_saved_replay.py'):
        assert "'enrichment_delta', 'event_payload', 'forward_bias')" not in path.read_text(encoding='utf-8'), path


# ── acceptance on the saved 25 Nov fixture ──────────────────────────────────

def test_each_tripwire_measurement_on_the_25_nov_fixture_matches_its_archived_source(tmp_path):
    from macro_board.cycle_narrative import tripwires
    from macro_board.operating_cycle import run_cycle
    fred = pd.read_csv(FIXTURE / 'avshunter_fred_master.csv', index_col=0, parse_dates=True)
    sessions = pd.bdate_range(end='2026-11-25', periods=30)
    prices = pd.DataFrame({t: [100.0 + i for i in range(30)] for t in ('SPY', 'QQQ', 'IWM', 'HYG', 'LQD', 'USO', 'UUP')},
                          index=sessions)
    cfg = json.loads((Path(__file__).parents[1] / 'macro_board/config/macro_board_config_v1.json').read_bytes())
    snap_bytes = (FIXTURE / 'vix_term_dxy_snapshot.csv').read_bytes()
    payload = {'as_of_session': '2026-11-25', 'built_at_utc': '2026-11-26T12:00:00Z', 'conditions': {}, 'etfs': {}}
    report = run_cycle(payload, opens=prices, closes=prices, fred=fred, board_config=cfg, output_dir=tmp_path,
                       raw={'vix_term_snapshot': ('vix_term_dxy_snapshot.csv', snap_bytes)}, policy=POLICY)
    n = json.loads(Path(report['narrative']).read_text(encoding='utf-8'))
    m = n['measurements']
    assert n['input_manifest']['vix_term_snapshot']['sha256']             # the Cboe legs are captured and hashed
    # HY OAS: the exact archived FRED value for 24 Nov (published next business day), never a rounded copy.
    archived = fred['BAMLH0A0HYM2'].dropna()
    assert m['BAMLH0A0HYM2']['value'] == float(archived.loc['2026-11-24']) == 3.72
    assert m['BAMLH0A0HYM2']['observation_date'] == '2026-11-24' and m['BAMLH0A0HYM2']['unit'] == 'PERCENT'
    # Cboe legs: each equals the archived snapshot row and carries its own date.
    snap = pd.read_csv(FIXTURE / 'vix_term_dxy_snapshot.csv').set_index('series')
    for leg in ('VIX9D', 'VIX', 'VIX3M'):
        assert m[leg]['value'] == float(snap.loc[leg, 'value']) and m[leg]['observation_date'] == snap.loc[leg, 'as_of']
    assert m['VIX_TERM_SLOPE_3M_9D']['value'] == pytest.approx(float(snap.loc['VIX3M', 'value']) - float(snap.loc['VIX9D', 'value']))
    # FRED VIXCLS stays its own (24 Nov) identity beside the Cboe 25 Nov close.
    assert m['VIXCLS']['observation_date'] == '2026-11-24' and m['VIXCLS']['value'] == 26.36
    # No futures snapshot yet (S6) and no DCOILWTICO in the fixture: both MISSING, never a proxy.
    assert m['/CL']['status'] == 'MISSING' and m['DCOILWTICO']['status'] != 'OK'
    alerts = {'alerts': [
        {'alert_id': 'oas_400bp', 'condition': {'series': 'BAMLH0A0HYM2', 'operator': 'GE', 'level': 400, 'unit': 'BASIS_POINTS'}, 'meaning': 'x'},
        {'alert_id': 'inverted', 'condition': {'series': 'VIX_TERM_SLOPE_3M_9D', 'operator': 'LT', 'level': 0, 'unit': 'INDEX_POINTS'}, 'meaning': 'x'},
        {'alert_id': 'oil_70', 'condition': {'series': '/CL', 'operator': 'GE', 'level': 70, 'unit': 'USD_PER_BARREL'}, 'meaning': 'x'}]}
    got = {r['call_id']: r['status'] for r in tripwires(alerts, m, policy=POLICY)}
    assert got == {'oas_400bp': 'NOT_TRIGGERED', 'inverted': 'TRIGGERED', 'oil_70': 'UNASSESSED_SOURCE'}
