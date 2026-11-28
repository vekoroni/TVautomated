"""S5 typed tripwire registry (merged macro design, prompt 3 item 2, MME-G8, B5; ACK 27 Nov 2026).

Advisory only. A tripwire or alert condition is assessed only against its own registered series and unit. No proxy
resolves a call it does not measure: HYG/LQD is an ETF price ratio, never HY OAS; USO is an ETF price, never an
oil price; FRED VIXCLS is FRED's next-day copy, never the Cboe close. Measured values are never rewritten; a
percent/basis-point conversion is shown beside the original. Missing, stale or conflicting inputs leave the
condition unassessed, never a neutral or false reading.
"""

from __future__ import annotations

from datetime import date, timedelta

from .cycle_evidence import number

OPERATORS = {'GT': lambda a, b: a > b, 'GE': lambda a, b: a >= b, 'LT': lambda a, b: a < b,
             'LE': lambda a, b: a <= b, 'EQ': lambda a, b: a == b,
             'CLOSES_ABOVE': lambda a, b: a > b, 'CLOSES_BELOW': lambda a, b: a < b}
CLOSE_OPERATORS = ('CLOSES_ABOVE', 'CLOSES_BELOW')
CONTRACT_UNITS = ('PERCENT', 'BASIS_POINTS', 'INDEX_POINTS', 'USD', 'USD_PER_BARREL', 'RATIO')


def registry(policy: dict) -> dict:
    """The one typed registry: configured series plus the saved ETF closes (identity from the overrides)."""
    cfg = policy['tripwire_registry']
    out = {k: dict(v) for k, v in cfg['series'].items()}
    for entry in out.values():
        if entry.get('bp_convertible'):
            entry['conversions'] = {pair.split('->')[1]: rate for pair, rate in cfg['unit_conversions'].items()
                                    if pair.split('->')[0] == entry['unit']}
    for ticker in cfg['price_series']:
        out[ticker] = {'source': 'PRICE', 'unit': 'USD', 'closing_value': True, 'measurement_key': ticker + '.close',
                       'identity': cfg['price_identity_overrides'].get(ticker, 'ETF_CLOSE')}
    return out


def _key(series: str, entry: dict) -> str:
    return entry.get('measurement_key', series)


def evaluate_condition(condition: dict, measurements: dict, reg: dict) -> dict:
    series = str(condition.get('series') or '')
    if series.endswith('.close') and series[:-6] in reg:
        series = series[:-6]
    op, level, unit = condition.get('operator'), number(condition.get('level')), condition.get('unit')
    base = {'condition': dict(condition), 'fired': None, 'authority': 'ADVISORY_ONLY'}
    entry = reg.get(series)
    if entry is None:
        return {**base, 'status': 'UNREGISTERED_SERIES', 'measurement': {}}
    m = dict(measurements.get(_key(series, entry)) or {'value': None, 'status': 'MISSING'})
    m.setdefault('series', series)
    out = {**base, 'identity': entry['identity'], 'registry_unit': entry['unit'], 'measurement': m}
    if op not in OPERATORS or level is None:
        return {**out, 'status': 'INVALID_CONDITION'}
    if op in CLOSE_OPERATORS and not entry.get('closing_value'):
        return {**out, 'status': 'INVALID_OPERATOR_FOR_SERIES'}
    factor, unit_check = 1, 'MATCH'
    if unit is None:
        unit_check = 'NOT_STATED_LEGACY_V1_REGISTRY_UNIT_USED'
    elif unit != entry['unit']:
        rate = (entry.get('conversions') or {}).get(unit)
        if rate is None:
            return {**out, 'status': 'UNIT_MISMATCH', 'unit_check': 'MISMATCH'}
        factor, unit_check = rate, 'CONVERTED'
    out['unit_check'] = unit_check
    value = number(m.get('value'))
    if value is None or m.get('status') != 'OK':
        return {**out, 'status': 'UNASSESSED_SOURCE', 'reason': m.get('status', 'MISSING')}
    compared = round(value * factor, 10)
    if factor != 1:
        out['conversion'] = {'from_unit': entry['unit'], 'to_unit': unit, 'factor': factor,
                             'value_in_condition_unit': compared}
    fired = bool(OPERATORS[op](compared, level))
    return {**out, 'fired': fired, 'status': 'TRIGGERED' if fired else 'NOT_TRIGGERED'}


# ── Cboe VIX term structure ──────────────────────────────────────────────────

def _sessions_between(earlier: date, later: date) -> int:
    from avshunter.shared.xnys_calendar import is_xnys_session
    n, day = 0, earlier + timedelta(days=1)
    while day <= later:
        n += is_xnys_session(day)
        day += timedelta(days=1)
    return n


def measure_vix_term(snapshot, session: str, policy: dict) -> dict:
    """Cboe legs from the saved VIX/DXY snapshot (rows series,value,as_of,source); only CBOE rows count."""
    cfg, reg = policy['tripwire_registry'], registry(policy)
    ref = date.fromisoformat(session)
    rows = [] if snapshot is None else snapshot.to_dict('records')
    out = {}
    for leg in ('VIX9D', 'VIX', 'VIX3M'):
        found = [r for r in rows if r.get('series') == leg and str(r.get('source')).upper() == 'CBOE'
                 and number(r.get('value')) is not None and str(r.get('as_of') or '') not in ('', 'nan')]
        base = {'series': leg, 'source': 'CBOE_SNAPSHOT', 'source_kind': 'MEASURED', 'unit': 'INDEX_POINTS',
                'identity': reg[leg]['identity'], 'as_of_session': session}
        if not found:
            out[leg] = {**base, 'value': None, 'status': 'MISSING', 'observation_date': None}
            continue
        values = {(float(r['value']), str(r['as_of'])[:10]) for r in found}
        if len(values) > 1:
            out[leg] = {**base, 'value': None, 'status': 'CONFLICT', 'observation_date': None,
                        'conflicting_values': sorted(values)}
            continue
        value, day = values.pop()
        observed = date.fromisoformat(day)
        if observed > ref:
            status = 'EXCLUDED_AFTER_REFERENCE_SESSION'
        else:
            status = 'STALE' if _sessions_between(observed, ref) > int(cfg['vix_leg_max_sessions_behind']) else 'OK'
        out[leg] = {**base, 'value': value if status == 'OK' else None, 'observed_value': value,
                    'status': status, 'observation_date': day}
    for name in ('VIX_TERM_SLOPE_3M_9D', 'VIX_TERM_RATIO_3M_SPOT'):
        entry = reg[name]
        legs = [out[k] for k in entry['legs']]
        base = {'series': name, 'source': entry['source'], 'source_kind': 'MEASURED', 'unit': entry['unit'],
                'formula': entry['formula'], 'identity': entry['identity'], 'as_of_session': session,
                'legs': {l['series']: {'status': l['status'], 'observation_date': l['observation_date']} for l in legs}}
        bad = [l['status'] for l in legs if l['status'] != 'OK']
        if bad:
            worst = 'CONFLICT' if 'CONFLICT' in bad else 'MISSING' if 'MISSING' in bad else bad[0]
            out[name] = {**base, 'value': None, 'status': worst, 'observation_date': None}
            continue
        if len({l['observation_date'] for l in legs}) > 1:
            out[name] = {**base, 'value': None, 'status': 'CONFLICT', 'observation_date': None}
            continue
        a, b = legs[0]['value'], legs[1]['value']
        value = a - b if entry['formula'].count('-') else a / b
        out[name] = {**base, 'value': value, 'status': 'OK', 'observation_date': legs[0]['observation_date']}
    return out


# ── WTI /CL front month ──────────────────────────────────────────────────────

def cl_front_contract(contracts: list, session: str, policy: dict) -> dict | None:
    """ACK Q6: the nearest contract whose last trade date is more than N XNYS sessions after ``session``."""
    n = int(policy['tripwire_registry']['cl_roll_business_days_before_last_trade'])
    ref = date.fromisoformat(session)
    live = sorted((c for c in contracts if c.get('last_trade_date')), key=lambda c: c['last_trade_date'])
    for c in live:
        last = date.fromisoformat(str(c['last_trade_date'])[:10])
        if last > ref and _sessions_between(ref, last) > n:
            return c
    return None


def measure_cl(rows: list, session: str, policy: dict, *, fred=None) -> dict:
    cfg, reg = policy['tripwire_registry'], registry(policy)
    base = {'series': '/CL', 'source': reg['/CL']['source'], 'source_kind': 'MEASURED', 'unit': 'USD_PER_BARREL',
            'identity': reg['/CL']['identity'], 'as_of_session': session,
            'roll_rule': (f"Roll {int(cfg['cl_roll_business_days_before_last_trade'])} business days before the "
                          'front contract last trade date (ACK Q6)'),
            'settlement': 'PROVIDER_FINAL_PRIOR_DAY'}
    cl = [r for r in rows or [] if str(r.get('product_code', '')).upper() in ('CL', '/CL')]
    front = cl_front_contract(cl, session, policy)
    if front is None:
        return {**base, 'value': None, 'status': 'MISSING', 'observation_date': None, 'contract': None,
                'reason': 'NO_SAVED_FUTURES_SNAPSHOT' if not cl else 'NO_CONTRACT_UNDER_ROLL_RULE'}
    price, day = number(front.get('settlement_price')), str(front.get('settlement_date') or '')[:10]
    out = {**base, 'contract': front['symbol'], 'last_trade_date': front['last_trade_date'],
           'quote_updated_at': front.get('quote_updated_at'), 'observation_date': day or None}
    if price is None or not day:
        return {**out, 'value': None, 'status': 'MISSING'}
    observed, ref = date.fromisoformat(day), date.fromisoformat(session)
    if observed > ref:
        return {**out, 'value': None, 'status': 'EXCLUDED_AFTER_REFERENCE_SESSION'}
    if _sessions_between(observed, ref) > int(cfg['cl_settlement_max_sessions_behind']):
        return {**out, 'value': None, 'observed_value': price, 'status': 'STALE'}
    out.update(value=price, status='OK')
    check = reg['/CL']['cross_check']
    if fred is not None and check in getattr(fred, 'columns', []):
        import pandas as pd
        s = pd.to_numeric(fred[check], errors='coerce').dropna()
        s = s[s.index <= pd.Timestamp(day)]
        if len(s):
            spot = float(s.iloc[-1])
            out['cross_check'] = {'series': check, 'value': spot, 'observation_date': str(s.index[-1].date()),
                                  'difference_usd_per_barrel': round(price - spot, 4),
                                  'status': 'REPORTED_NO_TOLERANCE_CALIBRATED'}
    out.setdefault('cross_check', {'series': check, 'status': 'MISSING'})
    return out


# ── v2 alerts and evaluation ─────────────────────────────────────────────────

def validate_alerts(alerts) -> None:
    if not isinstance(alerts, list):
        raise ValueError('alerts must be an array')
    ids = [a.get('alert_id') for a in alerts]
    if any(not i for i in ids) or len(set(ids)) != len(ids):
        raise ValueError('Every alert requires a unique alert_id')
    for a in alerts:
        c = a.get('condition') or {}
        if not c.get('series') or c.get('operator') not in OPERATORS or number(c.get('level')) is None:
            raise ValueError('Alert requires a series, operator and numeric level')
        if c.get('unit') not in CONTRACT_UNITS:
            raise ValueError('Alert requires a unit from ' + ', '.join(CONTRACT_UNITS))
        if not a.get('meaning'):
            raise ValueError('Alert requires its meaning')


def tripwires(author, measurements, policy, previous=None) -> list:
    """v1 wrong-world tripwires and v2 alerts, each assessed only against its own registered series and unit."""
    reg = registry(policy)
    old = {r['call_id']: r for r in (previous or [])}
    items = [(c['call_id'], 'WRONG_WORLD_V1', c['tripwire'], None) for c in (author or {}).get('wrong_worlds', [])]
    items += [(a['alert_id'], 'ALERT_V2', a['condition'], a.get('meaning')) for a in (author or {}).get('alerts', [])]
    out = []
    for call_id, origin, condition, meaning in items:
        r = evaluate_condition(condition, measurements, reg)
        r.update(call_id=call_id, origin=origin, tripwire=condition,
                 newly_fired=r['fired'] is True and old.get(call_id, {}).get('fired') is not True)
        if meaning:
            r['meaning'] = meaning
        out.append(r)
    return out


__all__ = ['registry', 'evaluate_condition', 'measure_vix_term', 'cl_front_contract', 'measure_cl',
           'validate_alerts', 'tripwires']


def measure_all(fred, closes, raw: dict, as_of, policy: dict, board_config: dict) -> dict:
    """S7 (28 Nov 2026): the one owner of the measured values behind tripwires, alerts and the intake overlay.

    FRED series under their point-in-time publication rules (S2), saved ETF closes, the saved Cboe VIX-family
    snapshot and the saved tastytrade futures snapshot. Each value carries its own unit, identity and date."""
    import io
    import json
    import pandas as pd
    from . import conditions
    from contracts.fred_publication import has_point_in_time_rule
    reg = registry(policy)
    measurements = {}
    # S5.1 (27 Nov 2026): the measured identities come from the one typed registry, each with its own unit and date.
    for series in [k for k, v in reg.items() if v['source'] == 'FRED']:
        entry = reg[series]
        if not has_point_in_time_rule(series):
            measurements[series] = {'value': None, 'status': 'UNASSESSED_PUBLICATION_POLICY', 'source': 'saved_FRED',
                                    'unit': entry['unit'], 'identity': entry['identity']}
            continue
        frequency = entry.get('frequency', 'daily')
        aligned = conditions.fred_point_in_time(fred, series, frequency, closes.index, board_config)
        value = aligned.iloc[-1] if len(aligned) else None
        # S2.6 (27 Nov 2026): each measurement carries its own observation date and unit, not only the session.
        used = None
        if series in fred.columns and len(closes.index):
            lag, rule, max_age = conditions.fred_publication(series, frequency, board_config)
            used = conditions.observation_date_at(fred[series], closes.index[-1], lag, max_age, release_rule=rule)
        measurements[series] = {'value': number(value), 'status': 'OK' if number(value) is not None else 'MISSING_OR_STALE',
                                'source': 'release_lag_aligned_saved_FRED', 'source_kind': 'MEASURED',
                                'unit': entry['unit'], 'identity': entry['identity'],
                                'observation_date': None if used is None or number(value) is None else str(used.date()),
                                'as_of_session': str(as_of)}
    for t in [k for k, v in reg.items() if v['source'] == 'PRICE']:
        column = closes[t].dropna() if t in closes else pd.Series(dtype=float)
        value = column.iloc[-1] if len(column) else None
        measurements[t + '.close'] = {'value': number(value), 'status': 'OK' if number(value) is not None else 'MISSING',
                                     'source': 'saved_price_rows', 'source_kind': 'MEASURED', 'unit': 'USD',
                                     'identity': reg[t]['identity'],
                                     'observation_date': str(column.index[-1].date()) if len(column) else None,
                                     'as_of_session': str(as_of)}
    hyg, lqd = measurements.get('HYG.close') or {}, measurements.get('LQD.close') or {}
    ratio_ok = hyg.get('status') == 'OK' and lqd.get('status') == 'OK' and hyg.get('observation_date') == lqd.get('observation_date')
    measurements['HYG_LQD_RATIO'] = {'value': hyg['value'] / lqd['value'] if ratio_ok else None,
                                     'status': 'OK' if ratio_ok else 'MISSING', 'source': 'saved_price_rows',
                                     'source_kind': 'MEASURED', 'unit': 'RATIO', 'formula': reg['HYG_LQD_RATIO']['formula'],
                                     'identity': reg['HYG_LQD_RATIO']['identity'],
                                     'observation_date': hyg.get('observation_date') if ratio_ok else None,
                                     'as_of_session': str(as_of)}
    snapshot = pd.read_csv(io.BytesIO(raw['vix_term_snapshot'][1])) if 'vix_term_snapshot' in raw else None
    measurements.update(measure_vix_term(snapshot, str(as_of), policy))
    futures_rows = []
    if 'futures_snapshot' in raw:  # S6: saved tastytrade futures rows; absent -> /CL MISSING
        futures_rows = json.loads(raw['futures_snapshot'][1].decode('utf-8-sig')).get('rows', [])
    measurements['/CL'] = measure_cl(futures_rows, str(as_of), policy, fred=fred)
    return measurements
