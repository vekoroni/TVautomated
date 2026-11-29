"""S6 (ACK, 27 Nov 2026): tastytrade futures snapshot and the futures symbol-set owner.

One owner of the futures symbol sets per provider (``config/futures_symbols_v1.json``). The capture
reads /ES /NQ /RTY /ZN /CL /HG /VX /SR3 once per run through the read-only broker bridge. Every row
keeps the provider's own ``updated-at`` as its quote time and the provider's Final settlement with its
date; the fetch time is recorded once for the snapshot, never as a quote time. A lapsed broker session
or an unquoted symbol is MISSING per row, never a neutral value or a silent fallback.

The Fed-path reading built from /SR3 is a MODEL for context only (rule 6): it never changes a driver
state, gate, score or rank, and its check against past FOMC decisions is pre-registered, not run.
"""

from __future__ import annotations

from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / 'config' / 'futures_symbols_v1.json'
CONTRACT_VERSION = 'tastytrade_futures_snapshot_v1'


def load_config(path: Path | None = None) -> dict:
    return json.loads(Path(path or CONFIG_PATH).read_text(encoding='utf-8'))


def health_symbols(cfg: Mapping | None = None, *, group: str) -> set:
    """yfinance symbols the overnight health check requires in ``group`` (formerly literals)."""
    cfg = cfg or load_config()
    return {p['providers']['yfinance'] for p in cfg['products']
            if p['group'] == group and p.get('health_required') and p['providers'].get('yfinance')}


def provider_futures_symbols(provider: str, cfg: Mapping | None = None) -> set:
    cfg = cfg or load_config()
    return {p['providers'][provider] for p in cfg['products'] if p['providers'].get(provider)}


def _num(value: Any) -> float | None:
    try:
        return None if value is None or value == '' else float(value)
    except (TypeError, ValueError):
        return None


def nearest_contracts(listing: Sequence[Mapping], session: str, n: int) -> list:
    """The ``n`` listed contracts with the nearest last-trade dates after ``session``."""
    live = [c for c in listing if str(c.get('last-trade-date') or '')[:10] > session]
    return sorted(live, key=lambda c: c['last-trade-date'])[:max(0, int(n))]


def settlement(item: Mapping, session: str) -> tuple:
    """(price, date, type) of the latest Final settlement on or before ``session``; Nones otherwise."""
    for price, day, kind in (('close', 'summary-date', 'close-price-type'),
                             ('prev-close', 'prev-close-date', 'prev-close-price-type')):
        value, when = _num(item.get(price)), str(item.get(day) or '')[:10]
        if item.get(kind) == 'Final' and value is not None and when and when <= session:
            return value, when, 'Final'
    return None, None, None


def _row(product: Mapping, contract: Mapping | None, *, status: str, reason: str | None = None) -> dict:
    return {'symbol': (contract or {}).get('symbol'), 'product_code': product['providers']['tastytrade'],
            'product_key': product['key'], 'name': product['name'], 'group': product['group'],
            'identity': product['identity'], 'provider': 'tastytrade',
            'last_trade_date': str((contract or {}).get('last-trade-date') or '')[:10] or None,
            'expiration_date': str((contract or {}).get('expiration-date') or '')[:10] or None,
            'settlement_price': None, 'settlement_date': None, 'settlement_type': None,
            'preliminary_close': None, 'preliminary_close_date': None,
            'last': None, 'bid': None, 'ask': None, 'mark': None, 'quote_updated_at': None,
            'status': status, 'reason': reason}


def build_snapshot(cfg: Mapping, listings: Mapping[str, Sequence[Mapping]], quotes: Sequence[Mapping],
                   session: str, fetched_at: str, *, error: str | None = None) -> dict:
    """Pure: provider listings and quotes in, typed rows out (reproducible from the saved raw inputs)."""
    by_symbol = {q.get('symbol'): q for q in quotes if q.get('symbol')}
    rows = []
    for product in cfg['products']:
        code = product['providers'].get('tastytrade')
        if not code or not product.get('contracts_to_capture'):
            continue
        if error:
            rows.append(_row(product, None, status='MISSING', reason=error))
            continue
        if code not in listings:
            rows.append(_row(product, None, status='MISSING', reason='LISTING_UNAVAILABLE'))
            continue
        picked = nearest_contracts(listings[code], session, product['contracts_to_capture'])
        if not picked:
            rows.append(_row(product, None, status='MISSING', reason='NO_LISTED_CONTRACT'))
        for contract in picked:
            q = by_symbol.get(contract['symbol'])
            if q is None:
                rows.append(_row(product, contract, status='MISSING', reason='NOT_QUOTED_BY_PROVIDER'))
                continue
            if not q.get('updated-at'):
                rows.append(_row(product, contract, status='MISSING', reason='QUOTE_TIME_MISSING'))
                continue
            row = _row(product, contract, status='OK')
            price, day, kind = settlement(q, session)
            prelim = q.get('close-price-type') == 'Preliminary'
            row.update(settlement_price=price, settlement_date=day, settlement_type=kind,
                       preliminary_close=_num(q.get('close')) if prelim else None,
                       preliminary_close_date=(str(q.get('summary-date') or '')[:10] or None) if prelim else None,
                       last=_num(q.get('last')), bid=_num(q.get('bid')), ask=_num(q.get('ask')),
                       mark=_num(q.get('mark')), quote_updated_at=q['updated-at'],
                       reason=None if price is not None else 'NO_FINAL_SETTLEMENT_ON_OR_BEFORE_SESSION')
            rows.append(row)
    groups: dict[str, list] = {}
    for r in rows:
        if r['symbol']:
            groups.setdefault(r['group'], []).append(r['symbol'])
    ok = [r['status'] == 'OK' for r in rows]
    status = 'MISSING' if not any(ok) else 'AVAILABLE' if all(ok) else 'DEGRADED'
    return {'contract_version': CONTRACT_VERSION, 'calc_version': cfg.get('calc_version'),
            'provider': 'tastytrade', 'source': 'bridge.tastytrade_readonly_mcp', 'authority': 'DISPLAY_ONLY',
            'captured_at_utc': fetched_at, 'us_reference_session': session,
            'quote_time_policy': 'PROVIDER_UPDATED_AT_PER_ROW; captured_at_utc is the fetch time only',
            'settlement_rule': cfg.get('tastytrade', {}).get('settlement_rule'),
            'status': status, 'error': error, 'groups': groups, 'rows': rows}


def _items(payload: Any) -> list:
    return list(payload.get('items', [])) if isinstance(payload, Mapping) else list(payload or [])


def capture(broker_factory: Callable, session: str, fetched_at: str, *, cfg: Mapping | None = None,
            sleep: Callable[[float], None] | None = None) -> dict:
    """One read-only pass: one listing call per product, one quote call for all chosen contracts."""
    from bridge.tastytrade_readonly_mcp import BrokerCredentialUnavailable, BrokerMcpError

    import time
    cfg = cfg or load_config()
    sleep = sleep or time.sleep
    tt = cfg.get('tastytrade', {})
    pause, retry_after = float(tt.get('listing_pause_seconds', 0)), float(tt.get('listing_retry_after_seconds', 0))
    keep = tt.get('listing_fields_kept') or ['symbol', 'product-code', 'last-trade-date', 'expiration-date']
    products = [p for p in cfg['products'] if p['providers'].get('tastytrade') and p.get('contracts_to_capture')]
    listings: dict[str, list] = {}
    quotes: list = []
    errors: list = []
    try:
        with broker_factory() as broker:
            for i, p in enumerate(products):
                code = p['providers']['tastytrade']
                if i and pause:
                    sleep(pause)
                for attempt in (1, 2):
                    try:
                        listings[code] = [{k: c.get(k) for k in keep}
                                          for c in _items(broker.futures([code], per_page=int(tt.get('listing_per_page', 500))))]
                        break
                    except BrokerCredentialUnavailable:
                        raise
                    except BrokerMcpError as exc:
                        if attempt == 1:
                            sleep(retry_after)
                            continue
                        errors.append(f'{code}: {type(exc).__name__}')
            symbols = [c['symbol'] for p in products if p['providers']['tastytrade'] in listings
                       for c in nearest_contracts(listings[p['providers']['tastytrade']], session, p['contracts_to_capture'])]
            if symbols:
                if pause:
                    sleep(pause)
                try:
                    quotes = _items(broker.quote(symbols, 'Future'))
                except BrokerCredentialUnavailable:
                    raise
                except BrokerMcpError as exc:
                    errors.append(f'quote: {type(exc).__name__}')
    except (BrokerMcpError, ValueError, OSError) as exc:
        doc = build_snapshot(cfg, {}, [], session, fetched_at, error='BROKER_SESSION_UNAVAILABLE')
        doc['provider_error'] = f'{type(exc).__name__}: {str(exc)[:160]}'
        doc['raw_provider'], doc['raw_provider_sha256'] = None, None
        return doc
    doc = build_snapshot(cfg, listings, quotes, session, fetched_at)
    raw = {'listings': listings, 'quotes': quotes}
    doc['raw_provider'] = raw
    doc['raw_provider_sha256'] = hashlib.sha256(json.dumps(raw, sort_keys=True).encode('utf-8')).hexdigest()
    doc['provider_errors'] = errors
    return doc


# ── S6.4 Fed-path MODEL (context only) ────────────────────────────────────────

def third_wednesday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(2 - first.weekday()) % 7 + 14)


def _months_back(day: date, months: int) -> tuple:
    m = day.month - months
    return (day.year + (m - 1) // 12, (m - 1) % 12 + 1)


def fed_path_model(rows: Sequence[Mapping], administered: Mapping, session: str, *, cfg: Mapping | None = None) -> dict:
    spec = (cfg or load_config())['fed_path_model']
    base = {'source_kind': spec['source_kind'], 'authority': spec['authority'], 'basis': spec['basis'],
            'check': spec['check'], 'preregistration': spec['preregistration'], 'as_of_session': session,
            'per_meeting': {'status': 'NOT_COMPUTED', 'reason': spec['per_meeting']}}
    lower, upper = _num((administered or {}).get('lower_pct')), _num((administered or {}).get('upper_pct'))
    if lower is None or upper is None:
        return {**base, 'status': 'MISSING', 'reason': 'TARGET_RANGE_MISSING', 'periods': []}
    mid = (lower + upper) / 2
    sr3 = sorted((r for r in rows if r.get('product_key') == 'SR3' and r.get('settlement_price') is not None
                  and r.get('last_trade_date')), key=lambda r: r['last_trade_date'])
    periods, prev = [], None
    for r in sr3:
        last = date.fromisoformat(r['last_trade_date'])
        end = third_wednesday(last.year, last.month)
        start = third_wednesday(*_months_back(end, 3))
        rate = round(100.0 - float(r['settlement_price']), 6)
        periods.append({'contract': r['symbol'], 'reference_start': start.isoformat(), 'reference_end': end.isoformat(),
                        'period_status': 'IN_PROGRESS' if start.isoformat() <= session else 'FORWARD',
                        'settlement_price': r['settlement_price'], 'settlement_date': r['settlement_date'],
                        'implied_rate_pct': rate, 'vs_target_mid_bp': round((rate - mid) * 100, 4),
                        'change_vs_previous_period_bp': None if prev is None else round((rate - prev) * 100, 4)})
        prev = rate
    return {**base, 'status': 'MODEL' if periods else 'MISSING',
            'reason': None if periods else 'NO_SR3_FINAL_SETTLEMENT',
            'target_range': {'lower_pct': lower, 'upper_pct': upper, 'mid_pct': mid,
                             'observation_date': (administered or {}).get('observation_date')},
            'periods': periods}


__all__ = ['load_config', 'health_symbols', 'provider_futures_symbols', 'nearest_contracts', 'settlement',
           'build_snapshot', 'capture', 'third_wednesday', 'fed_path_model']
