"""Scanner evidence classifications; no thesis or execution authority.

Aggregate call/put volume can describe concentration, but cannot identify an
exchange sweep or which side initiated a trade without transaction prints.
"""

from __future__ import annotations

import math


def quote_state(bid, ask, indicative_mid=None) -> str:
    """Only positive, ordered, observed sides are executable scanner evidence.

    Zero bid is observed absence of a buyer, not a missing quote. An indicative
    mid never supplies a missing side. No age-only filter is introduced here.
    """
    def number(value):
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return float('nan')
    b, a, m = map(number, (bid, ask, indicative_mid))
    if any(x is not None and not math.isfinite(x) for x in (b, a)):
        return 'NONFINITE'
    if any(x is not None and x < 0 for x in (b, a)):
        return 'INVALID'
    if b == 0:
        return 'ZERO_BID'
    if b is None and a is None:
        if m is not None and not math.isfinite(m):
            return 'NONFINITE'
        return 'INDICATIVE_ONLY' if m is not None else 'MISSING'
    if b is None or a is None or a == 0:
        return 'ONE_SIDED'
    return 'CROSSED' if b > a else 'OBSERVED_TWO_SIDED'


def volume_concentration_side(call_volume: int, put_volume: int) -> str:
    """Classify observed chain volume, preserving the no-volume state."""
    if call_volume <= 0 and put_volume <= 0:
        return "NO_VOLUME"
    if put_volume <= 0 or call_volume >= 2 * put_volume:
        return "CALL"
    if call_volume <= 0 or put_volume >= 2 * call_volume:
        return "PUT"
    return "BALANCED"


def lead_route(score: float, missing_evidence: tuple[str, ...]) -> tuple[str, str]:
    """Rank complete leads; an incomplete/weak score never excludes a ticker."""
    if missing_evidence:
        return "LEAD_INCOMPLETE", "WATCHLIST_ONLY"
    if score >= 75:
        return "LEAD_GO", "FULL_PIPELINE"
    if score >= 60:
        return "LEAD_PROBE", "DISCOVERY_ONLY"
    return "LEAD_WATCH", "WATCHLIST_ONLY"
