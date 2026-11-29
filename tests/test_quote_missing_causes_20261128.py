"""Every run records why each quote is missing (IV fix F4, ACK approved 28 Nov 2026).

Business rule: a contract without a two-sided quote is a signal in itself. Each run says, by cause, how many there
were, overall and inside the strategy's delta/DTE band, so a timing problem (read outside the session, stale) can be
told apart from a liquidity problem (no market maker). It is a record only: it selects nothing and changes no gate.
"""
from __future__ import annotations

import json

from contracts.quote_missing_causes import missing_quote_cause, summarise_run, write_run_summary

CLOSE = "2026-11-25T21:00:00Z"


def _c(**kw):
    base = {"bid": 1.0, "ask": 1.1, "open_interest": 10, "volume": 5, "quote_timestamp_utc": CLOSE, "gate_failed": "PASSED_OR_SELECTED"}
    base.update(kw)
    return base


def test_each_cause_is_named_most_specific_first():
    assert missing_quote_cause(_c()) is None                                              # two-sided: nothing missing
    assert missing_quote_cause(_c(quote_timestamp_utc=None, bid=None)) == "PROVIDER_GAP_NO_TIMESTAMP"
    assert missing_quote_cause(_c(bid=1.2, ask=1.0)) == "FILTERED_INVALID_CROSSED_OR_NEGATIVE"
    assert missing_quote_cause(_c(bid=0.0, open_interest=0, volume=0)) == "NO_MARKET_MAKER_ZERO_BID_NO_OI_NO_VOLUME"
    assert missing_quote_cause(_c(bid=0.0)) == "ZERO_BID_WITH_OI_OR_VOLUME"
    assert missing_quote_cause(_c(ask=None)) == "PROVIDER_FIELD_MISSING"


def test_a_quote_read_before_the_session_close_is_named_stale_not_illiquid():
    assert missing_quote_cause(_c(bid=0.0, quote_timestamp_utc="2026-11-24T21:00:00Z"), session_close_utc=CLOSE) == "STALE_QUOTE_BEFORE_CLOSE"


def test_the_run_summary_counts_causes_overall_and_in_the_band(tmp_path):
    path = tmp_path / "contracts_tested_R1.jsonl"
    rows = [
        {"ticker": "AAA", "direction": "CALL", "contracts_tested": [_c(), _c(bid=0.0, open_interest=0, volume=0),
                                                                   _c(bid=0.0, gate_failed="REJECT_DELTA_BAND")]},
        {"ticker": "BBB", "direction": "PUT", "contracts_tested": [_c(bid=0.0, open_interest=0, volume=0)]},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    s = summarise_run(path)
    assert s["contracts"] == 4 and s["two_sided"] == 1
    assert s["causes_all"] == {"NO_MARKET_MAKER_ZERO_BID_NO_OI_NO_VOLUME": 2, "ZERO_BID_WITH_OI_OR_VOLUME": 1}
    assert s["causes_in_band"] == {"NO_MARKET_MAKER_ZERO_BID_NO_OI_NO_VOLUME": 2}
    assert s["tickers_without_a_two_sided_contract_in_band"] == 1                       # BBB
    assert s["authority"] == "RECORD_ONLY_NO_SELECTION_OR_GATE"
    out = write_run_summary(path)
    assert out.name == "quote_missing_causes_R1.json" and json.loads(out.read_text())["contracts"] == 4


def test_a_missing_log_is_reported_missing_never_zero(tmp_path):
    s = summarise_run(tmp_path / "contracts_tested_NONE.jsonl")
    assert s["state"] == "LOG_MISSING" and "contracts" not in s
