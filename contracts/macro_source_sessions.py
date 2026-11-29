"""Session-aware freshness for saved VIX, ETF and known European cash feeds.

No collection, redating or live-price inference. Hours describe these feeds,
not every possible overnight trading venue. Calendar uses the shared XNYS
holiday/early-close calendar for US feeds. European feed hours use an explicit
weekday schedule; unknown holidays and exceptional closures are not inferred.
References: https://www.cboe.com/tradable_products/vix/faqs
https://www.nyse.com/trade/hours-calendars
"""
from datetime import datetime, time, timedelta, timezone
import math
from canonical_data.session_clock import (
    NEW_YORK, is_xnys_session, previous_xnys_session, session_bounds,
)

VERSION = 'macro_source_sessions_v1'

# Same cash-feed hours as OvernightExtractor. This is a narrow weekday policy,
# not an inferred European exchange-holiday calendar.
EUROPE_CASH_FEEDS = {
    '^STOXX50E': ('Europe/Berlin', time(9), time(17, 30)),
    '^GDAXI': ('Europe/Berlin', time(9), time(17, 30)),
    '^FTSE': ('Europe/London', time(8), time(16, 30)),
    '^FCHI': ('Europe/Paris', time(9), time(17, 30)),
}


def classify_source_session(group, row, now, stale_after_minutes=60):
    """Return None for feeds outside this narrow policy; fail closed otherwise."""
    if group == 'europe' and row.get('symbol') in EUROPE_CASH_FEEDS and row.get('state') == 'CLOSED':
        return _europe_closed_reference(row, now, stale_after_minutes)
    vix = group == 'volatility' and row.get('symbol') in {'VIX', '^VIX'}
    etf = group == 'us_premarket' and row.get('symbol') in {'SPY', 'QQQ', 'IWM', 'DIA'}
    # S6.2 (28 Nov 2026): the futures symbol set comes from config/futures_symbols_v1.json.
    from contracts.tastytrade_futures import provider_futures_symbols
    futures = group in {'us_futures', 'rates_commodities'} and row.get('symbol') in provider_futures_symbols('yfinance')
    if futures:
        return _post_close_break_reference(row, now, stale_after_minutes)
    if not (vix or etf):
        return None
    result = dict(version=VERSION, state='INVALID_TIMESTAMP', stale=True,
                  not_live=False, mode='UNASSESSED', calendar='XNYS_SHARED_CALENDAR')
    try:
        stamp = datetime.fromisoformat(str(row.get('last_bar_utc')).replace('Z', '+00:00'))
        if now.tzinfo is None or stamp.tzinfo is None:
            return result
        now = now.astimezone(timezone.utc)
        stamp = stamp.astimezone(timezone.utc)
        if stamp > now:
            return {**result, 'state': 'FUTURE_QUOTE'}
    except (ValueError, TypeError, OverflowError):
        return result
    try:
        value = row.get('last')
        if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) <= 0:
            return {**result, 'state': 'INVALID_VALUE'}
    except (ValueError, TypeError, OverflowError):
        return {**result, 'state': 'INVALID_VALUE'}
    source_state = str(row.get('state') or 'MISSING')
    if source_state not in {'OK', 'STALE', 'CLOSED', 'NOT_YET_OPEN', 'MARKET_CLOSED_LAST_SESSION'}:
        return {**result, 'state': source_state}
    local = now.astimezone(NEW_YORK)

    def bounds(day):
        _, cash_close = session_bounds(day)
        opening = datetime.combine(day, time(3, 15) if vix else time(4), NEW_YORK)
        # VIX ends 15 minutes after cash close; ETF late session lasts four hours.
        closing = cash_close.astimezone(NEW_YORK) + timedelta(minutes=15) if vix else cash_close.astimezone(NEW_YORK) + timedelta(hours=4)
        return opening.astimezone(timezone.utc), closing.astimezone(timezone.utc)

    today = local.date()
    opened, closed = bounds(today) if is_xnys_session(today) else (None, None)
    live = opened is not None and opened <= now < closed
    if live:
        stale = bool(row.get('stale')) or (now-stamp).total_seconds() > stale_after_minutes*60
        state = 'STALE' if stale else 'OK'
        if stamp < opened:
            state, stale = 'AWAITING_CURRENT_SESSION_OBSERVATION', True
        return {**result, 'state': state, 'stale': stale, 'mode': 'LIVE_SESSION',
                'expected_session': today.isoformat(), 'session_open_utc': opened.isoformat(),
                'session_close_utc': closed.isoformat()}
    expected = today if closed is not None and now >= closed else previous_xnys_session(today)
    _, expected_close = bounds(expected)
    # One-minute end-label tolerance for the VIX final observation, not a grace
    # period that admits a prior-session quote after reopening.
    tolerance = timedelta(minutes=1 if vix else 0)
    valid = expected_close-timedelta(minutes=stale_after_minutes) <= stamp <= expected_close+tolerance
    return {**result, 'state': 'MARKET_CLOSED_LAST_SESSION' if valid else 'STALE_CLOSED_SESSION_REFERENCE',
            'stale': not valid, 'not_live': True, 'mode': 'CLOSED_SESSION_REFERENCE',
            'expected_session': expected.isoformat(), 'session_close_utc': expected_close.isoformat()}


def _europe_closed_reference(row, now, stale_after_minutes):
    """A midnight date rollover does not create a completed cash session.

    Only the configured feed, timezone, positive value and a timestamp near
    the expected weekday close qualify. After opening, yesterday's CLOSED row
    cannot substitute for a current-session quote. Unknown holidays stay
    unverified; no source dates, prices or stored provider states are changed.
    """
    from zoneinfo import ZoneInfo
    zone_name, opening_time, closing_time = EUROPE_CASH_FEEDS[row['symbol']]
    result = dict(version=VERSION, state='INVALID_CLOSED_SESSION_REFERENCE', stale=True,
                  not_live=True, mode='CLOSED_SESSION_REFERENCE',
                  calendar='REGIONAL_WEEKDAY_SCHEDULE_HOLIDAYS_UNVERIFIED')
    try:
        stamp = datetime.fromisoformat(str(row.get('last_bar_utc')).replace('Z', '+00:00'))
        if now.tzinfo is None or stamp.tzinfo is None or row.get('exchange_tz') != zone_name:
            return result
        if stamp > now:
            return {**result, 'state': 'FUTURE_QUOTE'}
        value = row.get('last')
        if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) <= 0:
            return {**result, 'state': 'INVALID_VALUE'}
        zone = ZoneInfo(zone_name)
        local = now.astimezone(zone)
        today = local.date()
        opened = datetime.combine(today, opening_time, zone)
        closed = datetime.combine(today, closing_time, zone)
        if today.weekday() < 5 and opened <= local < closed:
            return {**result, 'state': 'AWAITING_CURRENT_SESSION_OBSERVATION',
                    'not_live': False, 'mode': 'LIVE_SESSION', 'expected_session': today.isoformat()}
        expected = today if today.weekday() < 5 and local >= closed else today-timedelta(days=1)
        while expected.weekday() >= 5:
            expected -= timedelta(days=1)
        expected_close = datetime.combine(expected, closing_time, zone).astimezone(timezone.utc)
        valid = (row.get('session_date') == expected.isoformat() and
                 expected_close-timedelta(minutes=stale_after_minutes) <= stamp <= expected_close)
        return {**result, 'state': 'MARKET_CLOSED_LAST_SESSION' if valid else 'STALE_CLOSED_SESSION_REFERENCE',
                'stale': not valid, 'expected_session': expected.isoformat(),
                'session_close_utc': expected_close.isoformat()}
    except (ValueError, TypeError, OverflowError):
        return result


def _post_close_break_reference(row, now, stale_after_minutes):
    """Only a dated late-session reference during the actual CME daily break.

    Never a live quote, prior-day substitute, or reopening exception.
    The raw timestamp, value and provider state remain untouched.
    """
    from contracts.futures_freshness import CONFIG, classify_futures_quote
    try:
        stamp = datetime.fromisoformat(str(row.get('last_bar_utc')).replace('Z', '+00:00'))
        if now.tzinfo is None or stamp.tzinfo is None:
            return None
        assessment = classify_futures_quote(now, stamp, stale_after_minutes)
        local = now.astimezone(NEW_YORK)
        if assessment['state'] != 'SESSION_BREAK' or not is_xnys_session(local.date()):
            return None
        value = row.get('last')
        if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) <= 0:
            return None
        if row.get('state') not in {'SESSION_BREAK', 'OK', 'STALE'}:
            return None
        _, cash_close = session_bounds(local.date())
        maintenance = local.replace(hour=CONFIG['maintenance_start_hour_et'], minute=0, second=0, microsecond=0)
        reopening = local.replace(hour=CONFIG['reopen_hour_et'], minute=0, second=0, microsecond=0)
        earliest = max(cash_close, maintenance-timedelta(minutes=stale_after_minutes))
        if not earliest <= stamp <= maintenance or stamp > now:
            return None
        return dict(version=VERSION, state='POST_CLOSE_SESSION_BREAK_REFERENCE', stale=False,
                    not_live=True, mode='POST_CLOSE_REFERENCE', calendar='XNYS_SHARED_CALENDAR',
                    expected_session=local.date().isoformat(), session_close_utc=cash_close.isoformat(),
                    maintenance_start_utc=maintenance.astimezone(timezone.utc).isoformat(),
                    next_refresh_utc=reopening.astimezone(timezone.utc).isoformat())
    except (ValueError, TypeError, OverflowError):
        return None
