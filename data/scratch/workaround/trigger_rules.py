#!/usr/bin/env python3
"""The any-time trigger rule: a level plus acceptance, at any time in the session (trigger_rules_v1, 22 Nov 2026).

ACK 22 Nov 2026. Replaces the 15:50 ET / daily-close trigger rule. The close-only entry rule was dropped on 18 Oct 2026
and the daily-close trigger was declared flawed on 20 Oct 2026: a trade can be entered or exited at any time in the
session once its criteria are met; the aim is to get in before the herd and sell to the herd.

    Entry   price crosses the level at any time AND is accepted: 2 consecutive 5-minute closes beyond the level, or a
            retest of the level from the other side that holds. A pre-trigger limit needs no acceptance.
    Stop    intraday on the level plus a buffer of 0.25 ATR(14, daily). A close-based stop is an opt-in with a reason.
    Exit    unchanged: target sells fill at any time (the GTC steps stay).

One owner for the rule: every Lane B script reads the values, the checks and the wording from here, and the values
from config\\trigger_rules_v1.json. This module reads no broker and no provider, places nothing and writes nothing. It
judges the bars it is given; it does not watch the market.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

VERSION = "trigger_rules_v1"
CONFIG_NAME = "trigger_rules_v1.json"
SIDES = ("CALL", "PUT")


def _config_path() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:                        # the repo root is the first parent that holds config\trigger_rules_v1.json
        candidate = parent / "config" / CONFIG_NAME
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"config\\{CONFIG_NAME} not found above {here.parent}")


def load_rules(path: Path | None = None) -> dict:
    return json.loads(Path(path or _config_path()).read_text(encoding="utf-8-sig"))


def _number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).strip())
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _price(value) -> str:
    return f"{float(value):.4f}".rstrip("0").rstrip(".")


def _side(side: str) -> str:
    side = str(side or "").upper().strip()
    if side not in SIDES:
        raise ValueError(f"side must be CALL or PUT, not {side!r}")
    return side


# ---------------------------------------------------------------- entry
def needs_acceptance(trigger_basis: str, rules: dict) -> bool:
    basis = str(trigger_basis or "").strip() or rules["entry"]["default_trigger_basis"]
    if basis == "pre_trigger_limit":
        return bool(rules["entry"]["pre_trigger_limit_needs_acceptance"])
    return basis == "intraday_acceptance"


def acceptance(bars: list[dict], level: float, side: str, rules: dict, *, consecutive_closes: int | None = None) -> dict:
    """Has the level been crossed and accepted on these intraday bars (oldest first; each has close, and low / high)?

    CALL: beyond = above the level. PUT: beyond = below. Returns accepted (True, False, or None when there are no bars),
    how (TWO_CLOSES or HELD_RETEST), state and the bar time at which it was accepted.
    """
    side = _side(side)
    sign = 1 if side == "CALL" else -1
    need = consecutive_closes or int(rules["entry"]["acceptance_consecutive_closes"])
    retest_on = bool(rules["entry"]["acceptance_held_retest"])
    result = {"accepted": False, "how": None, "state": "NOT_CROSSED", "at": None,
              "rule": f"{need}x{rules['entry']['acceptance_bar_minutes']}m closes beyond {_price(level)}, or a held retest"}
    usable = [bar for bar in bars or [] if _number(bar.get("close")) is not None]
    if not usable:
        return result | {"accepted": None, "state": "NO_BARS"}
    run, crossed = 0, False
    for bar in usable:
        close = _number(bar["close"])
        beyond = (close - level) * sign > 0
        # the side of the bar that comes back to the level: the low for a call, the high for a put
        back = _number(bar.get("low") if side == "CALL" else bar.get("high"))
        touched = back is not None and (back - level) * sign <= 0
        if beyond:
            run += 1
            if retest_on and crossed and touched:           # came back to the level from the far side and closed beyond it
                return result | {"accepted": True, "how": "HELD_RETEST", "state": "ACCEPTED", "at": bar.get("t")}
            if run >= need:
                return result | {"accepted": True, "how": "TWO_CLOSES" if need == 2 else f"{need}_CLOSES", "state": "ACCEPTED", "at": bar.get("t")}
            crossed = True
            result["state"] = "CROSSED_NOT_ACCEPTED"
        else:
            run = 0
            if crossed:                                     # crossed, then closed back through the level: the retest failed
                result["state"] = "FAILED_RETEST"
                crossed = False
    return result


# ---------------------------------------------------------------- stop
def stop_basis_problem(basis: str, reason: str, rules: dict) -> str:
    basis = str(basis or "").strip() or rules["stop"]["default_stop_basis"]
    if basis not in rules["stop"]["stop_bases"]:
        return "STOP_BASIS_UNKNOWN"
    if basis == "close" and rules["stop"]["close_basis_needs_reason"] and not str(reason or "").strip():
        return "STOP_BASIS_CLOSE_WITHOUT_A_REASON"
    return ""


def stop_line(side: str, level: float, atr14, rules: dict, basis: str = "") -> float | None:
    """The price at which the stop acts: the level less the buffer for a call, plus it for a put. None without an ATR."""
    side = _side(side)
    basis = str(basis or "").strip() or rules["stop"]["default_stop_basis"]
    if basis == "close":
        return float(level)
    atr = _number(atr14)
    if atr is None or atr <= 0:
        return None
    buffer = float(rules["stop"]["buffer_atr"]) * atr
    return round(level - buffer if side == "CALL" else level + buffer, 4)


def stop_check(side: str, level: float, atr14, rules: dict, *, basis: str = "", bars: list[dict] | None = None,
               day_high=None, day_low=None, close=None) -> dict:
    """Did the stop act? hit is True, False, or None when it cannot be judged (state says why).

    Intraday basis: the session's low (call) or high (put) against the level plus the buffer, from intraday bars when
    given, else from the day's high and low, labelled as such. Close basis: the close against the level, no buffer.
    """
    side = _side(side)
    basis = str(basis or "").strip() or rules["stop"]["default_stop_basis"]
    sign = 1 if side == "CALL" else -1
    out = {"hit": None, "basis": basis, "line": None, "evidence": None, "state": "", "at": None}
    if basis == "close":
        last = _number(close)
        out["line"] = float(level)
        if last is None:
            return out | {"state": "NO_CLOSE"}
        return out | {"hit": (last - level) * sign < 0, "evidence": "close", "state": "JUDGED"}
    line = stop_line(side, level, atr14, rules, basis)
    if line is None:
        return out | {"state": "NO_ATR"}
    out["line"] = line
    usable = [bar for bar in bars or [] if _number(bar.get("low") if side == "CALL" else bar.get("high")) is not None]
    if usable:
        out["evidence"] = rules["legacy"]["intraday_bars_label"]
        for bar in usable:
            extreme = _number(bar.get("low") if side == "CALL" else bar.get("high"))
            if (extreme - line) * sign <= 0:
                return out | {"hit": True, "state": "JUDGED", "at": bar.get("t")}
        return out | {"hit": False, "state": "JUDGED"}
    extreme = _number(day_low if side == "CALL" else day_high)
    if extreme is None:
        return out | {"state": "NO_PRICE_RANGE"}
    return out | {"hit": (extreme - line) * sign <= 0, "evidence": rules["legacy"]["day_range_label"], "state": "JUDGED"}


# ---------------------------------------------------------------- rows written before and after the change
def read_row_basis(row: dict) -> dict:
    """The trigger and stop basis of a board or card row. The row is never changed.

    A row from before 22 Nov 2026 that carries at1550: true and names no trigger_basis is the legacy close rule: it is
    read as close-basis and flagged for a re-check. A row that names neither gets today's defaults.
    """
    rules = load_rules()
    stop = row.get("stop") if isinstance(row.get("stop"), dict) else {}
    trigger = str(row.get("trigger_basis") or "").strip()
    stop_basis = str(row.get("stop_basis") or stop.get("basis") or "").strip()
    if row.get("at1550") is True and not trigger:
        return {"trigger_basis": "close", "stop_basis": stop_basis or "close", "legacy": True, "flag": rules["legacy"]["at1550_flag"]}
    return {"trigger_basis": trigger or rules["entry"]["default_trigger_basis"],
            "stop_basis": stop_basis or rules["stop"]["default_stop_basis"], "legacy": False, "flag": ""}


# ---------------------------------------------------------------- wording
def entry_wording(side: str, level, rules: dict, *, trigger_basis: str = "", zone: tuple | None = None, reason: str = "") -> str:
    side = _side(side)
    basis = str(trigger_basis or "").strip() or rules["entry"]["default_trigger_basis"]
    relation = "at or above" if side == "CALL" else "at or below"
    words = rules["wording"]
    if basis == "pre_trigger_limit":
        low, high = zone if zone else (None, None)
        return words["entry_pre_trigger_limit"].format(low=_price(low) if low is not None else "?", high=_price(high) if high is not None else "?",
                                                       level=_price(level))
    if basis == "close":
        return words["entry_close"].format(relation=relation, level=_price(level), reason=str(reason).strip() or "REASON NOT GIVEN")
    return words["entry_intraday_acceptance"].format(relation=relation, level=_price(level),
                                                     closes=rules["entry"]["acceptance_consecutive_closes"],
                                                     minutes=rules["entry"]["acceptance_bar_minutes"])


def stop_wording(side: str, level, rules: dict, *, basis: str = "", reason: str = "") -> str:
    side = _side(side)
    basis = str(basis or "").strip() or rules["stop"]["default_stop_basis"]
    relation = "below" if side == "CALL" else "above"
    words = rules["wording"]
    if basis == "close":
        return words["stop_close"].format(relation=relation, level=_price(level), reason=str(reason).strip() or "REASON NOT GIVEN")
    return words["stop_intraday"].format(relation=relation, level=_price(level), buffer=f"{float(rules['stop']['buffer_atr']):g}")
