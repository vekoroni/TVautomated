"""Separate lagged FRED USD/EUR history from dated current DXY/FX observations.

Read-only, advisory presentation. Never replaces a historical condition, analog,
rank or trade direction. Freshness remains owned by the existing source policies.
"""
from datetime import datetime
import math

from contracts.fred_publication import native_freshness, published_by
from contracts.macro_health import assess_macro_health, timestamp_health


def numeric(value):
    try:
        v = float(value)
        return v if math.isfinite(v) and not isinstance(value, bool) else None
    except (ValueError, TypeError):
        return None


def dollar_evidence(payload):
    conditions = payload.get('conditions') or {}
    date = ((conditions.get('observations') or {}).get('dollar') or {}).get('oldest')
    reference = payload.get('as_of_session')
    freshness = native_freshness('DEXUSEU', date, reference) if date and reference else {'status': 'MISSING'}
    if date and reference and not published_by('DEXUSEU', date, reference):
        freshness = {'status': 'NOT_PUBLIC_BY_REFERENCE'}
    historical = {'label': 'Historical USD vs EUR trend (FRED)', 'series': 'DEXUSEU',
                  'identity': 'INVERSE_EURUSD_HISTORY_NOT_DXY', 'not_live': True,
                  'state': (conditions.get('current') or {}).get('dollar', 'MISSING'),
                  'value': numeric((conditions.get('current_values') or {}).get('dollar')),
                  'unit': 'INVERSE_EURUSD_LOG_CHANGE_PCT',
                  'window_sessions': ((payload.get('settings') or {}).get('conditions') or {}).get('change_sessions'),
                  'observation_date': date, 'reference_session': reference, 'freshness': freshness,
                  'basis': 'Fed H.10 publication cadence; published historical context, not current dollar strength.'}
    now = datetime.fromisoformat(payload['built_at_utc'].replace('Z', '+00:00'))
    if now.tzinfo is None:
        raise ValueError('Dollar evidence requires an aware observation cutoff')
    overnight = payload.get('overnight') or {}
    health = assess_macro_health({'extras': {'overnight': {'document': overnight}}}, now=now)
    assessed = health['source_health']['fx']['instruments']
    rows = []
    for source, assessment in zip((overnight.get('groups') or {}).get('fx') or [], assessed):
        value = numeric(source.get('last'))
        status = ('INVALID_VALUE' if value is None or value <= 0 else
                  'UNAVAILABLE' if timestamp_health(source.get('last_bar_utc'), now) != 'DATED' or assessment['missing'] else
                  'STALE' if assessment['stale'] else 'REFERENCE_ONLY' if assessment['not_live'] else 'AVAILABLE')
        rows.append({'symbol': source.get('symbol'), 'name': source.get('name'), 'value': value,
                     'source': source.get('source'), 'last_bar_utc': source.get('last_bar_utc'),
                     'reference': numeric(source.get('reference')), 'reference_bar_utc': source.get('reference_bar_utc'),
                     'reference_label': source.get('reference_label'), 'change_pct': numeric(source.get('change_pct')),
                     'status': status, 'source_state': source.get('state'),
                     'session_assessment': assessment.get('session_assessment'), 'not_live': assessment['not_live']})
    dxy = next((r for r in rows if r['symbol'] == 'DX-Y.NYB'), {'symbol': 'DX-Y.NYB', 'status': 'MISSING'})
    fx = [r for r in rows if r['symbol'] != 'DX-Y.NYB']
    fx_status = 'MISSING' if not fx else 'AVAILABLE' if all(r['status'] == 'AVAILABLE' for r in fx) else 'PARTIAL_OR_UNAVAILABLE'
    current = {'label': 'Current DXY / FX evidence', 'assessed_at_utc': payload['built_at_utc'],
               'snapshot_captured_at_utc': overnight.get('as_of_utc') or overnight.get('as_of'),
               'status': 'AVAILABLE' if dxy['status'] == 'AVAILABLE' and fx_status == 'AVAILABLE' else
                         'PARTIAL' if any(r['status'] == 'AVAILABLE' for r in rows) else 'UNAVAILABLE',
               'dxy': dxy, 'fx_status': fx_status, 'rows': rows,
               'basis': 'Source quote timestamps assessed by macro_health; capture time never refreshes an old quote. FX pairs are not substitutes for the DXY index.'}
    return {'version': 'dollar_evidence_v1', 'authority': 'ADVISORY_ONLY', 'historical': historical, 'current': current}
