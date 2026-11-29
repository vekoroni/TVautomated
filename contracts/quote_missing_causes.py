"""Why each quote is missing, recorded every run (IV fix F4, ACK approved 28 Nov 2026).

Reads the run's own contracts_tested_<run>.jsonl after Options Intelligence has written it and writes
quote_missing_causes_<run>.json beside it. A record only: it selects nothing, changes no gate and never edits a quote.
Missing is never neutral: an absent log is reported as LOG_MISSING, never as zero.

Causes, most specific first:
    PROVIDER_GAP_NO_TIMESTAMP                 no quote time at all
    FILTERED_INVALID_CROSSED_OR_NEGATIVE      bid above ask, or a negative side
    STALE_QUOTE_BEFORE_CLOSE                  stamped before the completed session's close (when the close is known)
    NO_MARKET_MAKER_ZERO_BID_NO_OI_NO_VOLUME  zero bid, no open interest, no volume
    ZERO_BID_WITH_OI_OR_VOLUME                zero bid on a contract that trades
    PROVIDER_FIELD_MISSING                    bid or ask absent from the provider
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

VERSION = "quote_missing_causes_v1"
OUT_OF_BAND = ("REJECT_DELTA_BAND", "REJECT_DTE_BAND", "REJECT_SIDE")


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def missing_quote_cause(contract: Mapping[str, Any], *, session_close_utc: str | None = None) -> str | None:
    """None when the quote is two-sided; otherwise the cause, most specific first."""
    raw = contract.get("raw_observation") or {}
    bid = _number(contract.get("bid", raw.get("bid")))
    ask = _number(contract.get("ask", raw.get("ask")))
    stamp = str(contract.get("quote_timestamp_utc") or raw.get("quote_timestamp_utc") or "")
    if bid is not None and ask is not None and bid > 0 and ask > 0 and bid <= ask:
        return None
    if not stamp:
        return "PROVIDER_GAP_NO_TIMESTAMP"
    labelled_invalid = "INVALID" in (str(raw.get("quote_quality") or "").upper(), str(contract.get("quote_quality") or "").upper())
    if labelled_invalid or (bid is not None and bid < 0) or (ask is not None and ask < 0) or (bid is not None and ask is not None and bid > ask):
        return "FILTERED_INVALID_CROSSED_OR_NEGATIVE"
    if session_close_utc and stamp < str(session_close_utc):
        return "STALE_QUOTE_BEFORE_CLOSE"
    if bid == 0 and ask is not None and ask > 0:
        oi = _number(contract.get("open_interest", raw.get("open_interest"))) or 0
        volume = _number(contract.get("volume", raw.get("volume"))) or 0
        return "NO_MARKET_MAKER_ZERO_BID_NO_OI_NO_VOLUME" if oi == 0 and volume == 0 else "ZERO_BID_WITH_OI_OR_VOLUME"
    return "PROVIDER_FIELD_MISSING"


def _contracts(record: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The thesis side's full saved inventory when the run wrote one, else the tested list."""
    side = str(record.get("direction") or "").upper()
    inventory = ((record.get("available_contracts_both_sides") or {}).get(side) or {}).get("contracts")
    return list(inventory) if inventory else list(record.get("contracts_tested") or [])


def summarise_run(path: Path, *, session_close_utc: str | None = None) -> dict:
    path = Path(path)
    summary: dict[str, Any] = {"version": VERSION, "source": path.name, "authority": "RECORD_ONLY_NO_SELECTION_OR_GATE",
                               "session_close_utc": session_close_utc,
                               "written_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if not path.exists():
        summary["state"] = "LOG_MISSING"
        return summary
    total = two_sided = tickers = no_two_sided_in_band = 0
    causes_all, causes_band, unreadable = Counter(), Counter(), 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                record = json.loads(line)
            except ValueError:
                unreadable += 1
                continue
            tickers += 1
            contracts = _contracts(record)
            band_two_sided = 0
            for contract in contracts:
                total += 1
                in_band = str(contract.get("gate_failed") or "") not in OUT_OF_BAND
                cause = missing_quote_cause(contract, session_close_utc=session_close_utc)
                if cause is None:
                    two_sided += 1
                    band_two_sided += in_band
                    continue
                causes_all[cause] += 1
                if in_band:
                    causes_band[cause] += 1
            if contracts and band_two_sided == 0:
                no_two_sided_in_band += 1
    summary.update({"state": "RECORDED", "tickers": tickers, "contracts": total, "two_sided": two_sided,
                    "causes_all": dict(causes_all.most_common()), "causes_in_band": dict(causes_band.most_common()),
                    "tickers_without_a_two_sided_contract_in_band": no_two_sided_in_band, "unreadable_lines": unreadable})
    return summary


def write_run_summary(path: Path, *, session_close_utc: str | None = None) -> Path:
    path = Path(path)
    run_id = path.stem.replace("contracts_tested_", "", 1)
    out = path.with_name(f"quote_missing_causes_{run_id}.json")
    out.write_text(json.dumps(summarise_run(path, session_close_utc=session_close_utc), indent=1), encoding="utf-8")
    return out
