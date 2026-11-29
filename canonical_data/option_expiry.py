"""Expiry date authority: OCC identity first; explicit timestamp evidence beside it."""
from datetime import datetime,time,timezone
from zoneinfo import ZoneInfo
from .option_identity import parse_occ_symbol

NY = ZoneInfo('America/New_York')


def expiry_evidence(symbol, timestamp=None):
    utc = None
    try:
        utc = datetime.fromtimestamp(float(timestamp), timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    ny_date = utc.astimezone(NY).date() if utc else None
    try:
        expiry = parse_occ_symbol(symbol).expiry
        state = ('TIMESTAMP_SYMBOL_DATE_MISMATCH' if ny_date and ny_date != expiry else
                 'CONSISTENT' if ny_date else 'TIMESTAMP_UNAVAILABLE_OCC_DATE')
        source = 'OCC_SYMBOL'
    except ValueError:
        # Date-only provider convention: UTC midnight represents the UTC date.
        expiry = (utc.date() if utc.time() == time(0) else ny_date) if utc else None
        state = 'SYMBOL_UNAVAILABLE_TIMESTAMP_DATE' if expiry else 'EXPIRY_UNAVAILABLE'
        source = 'TIMESTAMP_DATE' if expiry else 'UNAVAILABLE'
    return {'expiry_date': expiry.isoformat() if expiry else None,
            'expiration_ts': int(datetime.combine(expiry,time(16),NY).timestamp()) if expiry else None,
            'timestamp_ny_date': ny_date.isoformat() if ny_date else None,
            'state': state, 'source': source}
