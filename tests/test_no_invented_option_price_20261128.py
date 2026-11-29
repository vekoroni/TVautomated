"""No invented option price (IV fixes F1-F3, ACK approved 28 Nov 2026; design
Enhancements/IV_FIXES_AND_CARD_STRATEGIES_DESIGN_20261128.md).

Business rules, in the trader's words:
- A contract with no bid has no price. Half the ask is not a price; the mark stays empty and says why (F1).
- When a newer quote loses its bid, the last real two-sided quote and its time are kept beside it, never lost (F2).
- A missing bid or ask is shown as unavailable with its cause. No score ever invents a spread (F3).
"""
from __future__ import annotations

import inspect

from canonical_data.marketdata_response import _quote
from scripts import avshunter_options_intelligence as oi


# ---------------------------------------------------------------- F1: no price without a bid
def test_a_zero_bid_never_produces_a_price_in_options_intelligence():
    quote = oi._normalise_option_quote(0.0, 2.0, 1.0)
    assert quote["quote_quality"] == "ONE_SIDED" and "ZERO_BID" in quote["quality_flags"]
    assert quote["mid"] is None
    assert quote["price_state"] == "NO_BID"


def test_a_zero_bid_never_produces_a_price_in_the_canonical_parser():
    bid, ask, mid, spread, quality, flags = _quote(0.0, 2.0, 1.0)
    assert (bid, ask) == (0.0, 2.0)
    assert mid is None and quality == "ONE_SIDED" and "ZERO_BID" in flags


def test_a_two_sided_quote_keeps_its_measured_mid_in_both_owners():
    quote = oi._normalise_option_quote(1.0, 2.0, None)
    assert quote["mid"] == 1.5 and quote["price_state"] == "MID_OF_TWO_SIDED_QUOTE"
    assert _quote(1.0, 2.0, None)[2] == 1.5


# ---------------------------------------------------------------- F1 + F2: the selected-contract refresh
class _ZeroBidResponse:
    status_code = 200
    ok = True

    @staticmethod
    def json() -> dict:
        return {"s": "ok", "bid": [0.0], "ask": [2.1], "mid": [1.05], "iv": [0.6], "delta": [0.3],
                "updated": [1795640400]}


class _Session:
    @staticmethod
    def get(*args, **kwargs):
        return _ZeroBidResponse()


def _refresh(monkeypatch, original: dict) -> dict:
    monkeypatch.setattr(oi, "_MD_AVAILABLE", True)
    monkeypatch.setattr(oi, "_canonical_offline_replay_enabled", lambda: False)
    monkeypatch.setattr(oi, "MD_SESSION", _Session())
    return oi.enrich_contract_with_real_quotes(original)


def test_a_newer_zero_bid_writes_no_mark_and_keeps_the_last_real_two_sided_quote_beside_it(monkeypatch):
    original = {"underlying": "DRVN", "symbol": "DRVN260918C00016000", "expiration_date": "2026-09-18", "right": "C",
                "strike": 16.0, "bid": 0.95, "ask": 1.05, "mark": 1.0, "mark_synthetic": True,
                "quote_timestamp_utc": "2026-11-25T21:00:00Z"}
    enriched = _refresh(monkeypatch, original)
    assert enriched["bid"] == 0.0 and enriched["ask"] == 2.1           # the newer observation, as observed
    assert enriched["mark"] is None and enriched["price_state"] == "NO_BID"
    assert enriched["last_two_sided_bid"] == 0.95 and enriched["last_two_sided_ask"] == 1.05
    assert enriched["last_two_sided_mid"] == 1.0
    assert enriched["last_two_sided_quote_timestamp_utc"] == "2026-11-25T21:00:00Z"
    assert original["bid"] == 0.95                                       # the input is never mutated


def test_a_zero_bid_refresh_without_an_earlier_real_quote_keeps_nothing_invented(monkeypatch):
    original = {"underlying": "DRVN", "symbol": "DRVN260918C00016000", "expiration_date": "2026-09-18", "right": "C",
                "strike": 16.0, "mark_synthetic": True}
    enriched = _refresh(monkeypatch, original)
    assert enriched["mark"] is None and enriched["price_state"] == "NO_BID"
    assert enriched.get("last_two_sided_bid") is None


# ---------------------------------------------------------------- F3: no spread from a score
def test_a_missing_quote_is_unavailable_with_its_cause_never_a_spread_from_a_score():
    contract = {"bid": None, "ask": 1.2, "mark": 1.0, "quote_quality": "INCOMPLETE"}
    bid, ask, source, cause = oi._resolve_contract_spread(contract)
    assert (bid, ask, source) == (None, 1.2, "UNAVAILABLE")
    assert cause == "BID_MISSING"
    zero = {"bid": 0.0, "ask": 1.2, "quote_quality": "ONE_SIDED", "quality_flags": ["ZERO_BID"]}
    assert oi._resolve_contract_spread(zero)[2:] == ("UNAVAILABLE", "NO_BID")
    real = {"bid": 1.0, "ask": 1.2}
    assert oi._resolve_contract_spread(real) == (1.0, 1.2, "MD_REAL", None)


def test_the_score_derived_spread_is_retired():
    assert not hasattr(oi, "_derive_eod_spread")
    source = inspect.getsource(oi)
    assert "OI_DERIVED" not in source and "ois_weight" not in source
