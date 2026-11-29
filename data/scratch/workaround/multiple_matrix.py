#!/usr/bin/env python3
"""What a contract needs to pay 2x, 5x and 10x: SD units, breakeven daily move and the Multiple Matrix (v2, 22 Nov 2026).

AVS-ENH-2026-11-21 Part C, E-02, E-03 and E-08 (ACK approved 21 Nov 2026). Lane B only. Advisory columns: nothing here
ranks, gates or removes a name, and nothing is written to a ledger, a card or the board.

v2 (ACK 22 Nov 2026: "switch trade prep and multiple matrix to the shared pricer"). v1 carried its own Black-Scholes
formula and so disagreed with the Evening card. There is one option valuation engine, domain\\option_valuation.py, and
this now uses it for every price and every cost:

    Model value   option_valuation.option_value: American CRR for stock and ETF options, the engine's own exercise-style
                  policy for index roots.
    Time left     actual calendar days from the exit date to expiry, over 365. The exit date is the real XNYS session
                  that many sessions after the quote date (holidays skipped), not 1.4 days a session.
    Entry         option_valuation.entry_cost_usd_per_share: the ask plus the opening fee.
    Exit          option_valuation.exit_proceeds_usd_per_share: model value less half the quoted spread, less the closing
                  fee, never below zero.
    IV stress     the governed relative stress in config\\governed_constants_v1.json (contract_economics.iv_stress):
                  0.8x lower, and its reciprocal 1.25x higher. Not a fixed number of IV points.

    E-02  one SD move = spot x IV x sqrt(sessions / 252); strike, target and stop as a distance in SD.
    E-03  breakeven daily move = sqrt(2 x theta / gamma) per session, the IV / 16 rule, and the measured ATR14 beside it.
    E-08  the contract repriced over stock move in SD in the option's favour x IV stress x sessions held. Each cell is a
          multiple of what was paid.

What it does not say: how often a cell happens. That needs the weekend evidence tables (E-05 to E-07), not built yet.
Missing is never neutral: without IV, a quote or a spot price the state says which, and every number is blank.
The grid lives in multiple_matrix_settings.json.

Run from the repo root (PowerShell), one contract:
    venv\\Scripts\\python.exe data\\scratch\\workaround\\multiple_matrix.py --symbol GRAB270115P00003000 --spot 2.95 --bid 0.17 --ask 0.19 --iv 0.52 --as-of 2026-11-20 --rate 0.04
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from avshunter.shared import xnys_calendar  # noqa: E402
from domain import option_valuation  # noqa: E402  the one option valuation engine

VERSION = "multiple_matrix_v2"
SETTINGS_FILE = Path(__file__).resolve().parent / "multiple_matrix_settings.json"
OCC = re.compile(r"^([A-Z]{1,6})\s*(\d{6})([CP])(\d{8})$")
MM_COLUMNS = ["mm_state", "mm_basis", "sd_1d_usd", "sd_10d_usd", "strike_dist_sd10d", "target_dist_sd10d", "stop_dist_sd10d",
              "breakeven_daily_move_usd", "iv_over_16_pct", "atr14_vs_breakeven", "mm_2x", "mm_5x", "mm_10x",
              "mm_max_multiple", "mm_grid_json"]
DAYS_PER_YEAR = 365.0


def load_settings(path: Path | None = None) -> dict:
    return json.loads(Path(path or SETTINGS_FILE).read_text(encoding="utf-8-sig"))


def iv_multiples() -> list[float]:
    """The governed IV stresses: lower, unchanged, and the reciprocal higher (0.8, 1.0, 1.25)."""
    constants = json.loads(option_valuation.CONSTANTS_PATH.read_text(encoding="utf-8-sig"))
    down = float(min(constants["contract_economics"]["iv_stress"]))
    return [down, 1.0, round(1.0 / down, 6)]


def _number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).strip())
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _day(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    found = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(value or ""))
    return date(int(found.group(1)), int(found.group(2)), int(found.group(3))) if found else None


def exit_date(as_of: date, sessions: float) -> date:
    """The XNYS session that is `sessions` sessions after `as_of` (holidays and weekends skipped)."""
    day, left = as_of, int(round(sessions))
    while left > 0:
        day += timedelta(days=1)
        if xnys_calendar.is_xnys_session(day):
            left -= 1
    return day


def years_left(expiry: date, on: date) -> float:
    """Actual calendar days from `on` to expiry, over 365. Never negative."""
    return max((expiry - on).days, 0) / DAYS_PER_YEAR


def model_value(spot: float, strike: float, years: float, rate: float, dividend: float, vol: float, kind: str, underlying: str = "") -> float:
    """Model value per share from the one shared engine. kind is "C" or "P"; intrinsic value at or past expiry."""
    side = "CALL" if kind == "C" else "PUT"
    if years <= 0 or vol <= 0 or spot <= 0:
        return max(spot - strike, 0.0) if side == "CALL" else max(strike - spot, 0.0)
    return float(option_valuation.option_value(side, spot, strike, years, vol, rate=rate, dividend_yield=dividend,
                                               style=option_valuation.exercise_style(underlying))["value"])


def entry_cost(ask: float) -> float:
    """What is paid per share: the ask plus the opening fee (shared engine)."""
    return option_valuation.entry_cost_usd_per_share(ask)


def exit_proceeds(value: float, bid: float | None, ask: float) -> float:
    """What a sale brings per share: model value less half the spread, less the closing fee (shared engine)."""
    return option_valuation.exit_proceeds_usd_per_share(value, bid=bid, ask=ask)


def _gamma_and_decay(spot, strike, years, one_session_years, rate, dividend, vol, kind) -> tuple[float, float]:
    """(gamma, value lost over one session with the stock unchanged), from the shared engine's Black-Scholes-Merton
    function. The closed form is used here because a second difference on a binomial lattice is too rough for a gamma."""
    side = "CALL" if kind == "C" else "PUT"

    def value(at_spot: float, at_years: float) -> float:
        return option_valuation.european_bsm_value(side, at_spot, strike, at_years, vol, rate=rate, dividend_yield=dividend)

    bump = spot * 0.001
    here = value(spot, years)
    gamma = (value(spot + bump, years) - 2 * here + value(spot - bump, years)) / (bump * bump)
    decay = here - value(spot, max(years - one_session_years, 0.0))
    return gamma, decay


def _blank(state: str, basis: str) -> dict:
    return {column: "" for column in MM_COLUMNS} | {"mm_state": state, "mm_basis": basis}


def contract_metrics(inputs: dict, settings: dict) -> dict:
    """The MM_COLUMNS for one contract. inputs: symbol, spot, bid, ask, iv (0.40 = 40%), as_of, rate, dividend_yield,
    and optionally target, stop, atr14. Every output is text, ready for a CSV row."""
    found = OCC.match(str(inputs.get("symbol") or "").upper().strip())
    if not found:
        return _blank("NO_CONTRACT", "no option symbol to price")
    underlying, kind, strike = found.group(1), found.group(3), int(found.group(4)) / 1000
    expiry = datetime.strptime(found.group(2), "%y%m%d").date()
    spot, bid, ask, iv = (_number(inputs.get(key)) for key in ("spot", "bid", "ask", "iv"))
    as_of = _day(inputs.get("as_of"))
    rate = _number(inputs.get("rate"))
    if rate is None:
        rate = _number(settings.get("rate_when_not_on_handoff"))
    dividend = _number(inputs.get("dividend_yield")) or 0.0
    if spot is None or spot <= 0:
        return _blank("NO_SPOT", "no stock price to start from")
    if ask is None or ask <= 0 or bid is None or bid < 0:
        return _blank("NO_QUOTE", "no saved bid and ask for the contract")
    if iv is None or iv <= 0:
        return _blank("NO_IV", "no saved IV for the contract")
    if as_of is None:
        return _blank("NO_AS_OF_DATE", "no date for the saved quote")
    if rate is None:
        return _blank("NO_RATE", "no interest rate on the hand-off and none in the settings")
    if (expiry - as_of).days <= 0:
        return _blank("EXPIRED", f"the contract expired {expiry}")

    per_year = settings["sessions_per_year"]
    years = years_left(expiry, as_of)
    sign = 1 if kind == "C" else -1
    paid = entry_cost(ask)

    def sd_usd(sessions: float) -> float:
        return spot * iv * math.sqrt(sessions / per_year)

    horizon = settings["sd_horizon_sessions"]
    sd_horizon = sd_usd(horizon)

    def distance(level) -> str:
        level = _number(level)
        return "" if level is None else f"{abs(level - spot) / sd_horizon:.2f}"

    one_session = years - years_left(expiry, exit_date(as_of, 1))
    gamma, decay = _gamma_and_decay(spot, strike, years, one_session, rate, dividend, iv, kind)
    breakeven = math.sqrt(2 * decay / gamma) if gamma > 0 and decay > 0 else None
    atr = _number(inputs.get("atr14"))

    cells = []
    for sessions in settings["sessions_held"]:
        on = exit_date(as_of, sessions)
        left = years_left(expiry, on)
        for sd in settings["sd_moves"]:
            moved = spot + sign * sd * sd_usd(sessions)
            for multiple in iv_multiples():
                value = model_value(max(moved, 0.01), strike, left, rate, dividend, iv * multiple, kind, underlying)
                cells.append({"sd": sd, "iv_multiple": multiple, "sessions": sessions, "exit_date": on.isoformat(), "spot": round(moved, 4),
                              "value": round(value, 4), "multiple": round(exit_proceeds(value, bid, ask) / paid, 2)})
    cells.sort(key=lambda c: (c["sessions"], c["sd"], c["iv_multiple"]))

    def needed(target_multiple: float) -> str:
        reached = [c for c in cells if c["multiple"] >= target_multiple]
        if not reached:
            return "not reached in the grid"
        least = min(reached, key=lambda c: (c["sd"], c["iv_multiple"], -c["sessions"]))
        return f"+{least['sd']} SD, IV x{least['iv_multiple']:g}, {least['sessions']} sessions = {least['multiple']:.1f}x"

    named = {int(m): needed(m) for m in settings["multiples_named"]}
    basis = (f"{VERSION}: the shared valuation engine ({option_valuation.exercise_style(underlying).title()} option) at the contract's saved IV "
             f"{iv * 100:.1f}%, {(expiry - as_of).days} days to {expiry}, rate {rate * 100:.2f}%, dividend yield {dividend * 100:.2f}%; move in the "
             f"option's favour; exit on the actual exchange session; bought at the ask {ask:g} plus the opening fee, sold at the model value less "
             f"half the spread and the closing fee; IV stressed x{iv_multiples()[0]:g} and x{iv_multiples()[2]:g}; a possibility grid with no "
             "probability attached")
    return {
        "mm_state": "OK", "mm_basis": basis,
        "sd_1d_usd": f"{sd_usd(1):.2f}", "sd_10d_usd": f"{sd_horizon:.2f}",
        "strike_dist_sd10d": distance(strike), "target_dist_sd10d": distance(inputs.get("target")),
        "stop_dist_sd10d": distance(inputs.get("stop")),
        "breakeven_daily_move_usd": "" if breakeven is None else f"{breakeven:.2f}",
        "iv_over_16_pct": f"{iv * 100 / 16:.2f}",
        "atr14_vs_breakeven": "" if atr is None or not breakeven else f"{atr / breakeven:.2f}",
        "mm_2x": named.get(2, ""), "mm_5x": named.get(5, ""), "mm_10x": named.get(10, ""),
        "mm_max_multiple": f"{max(c['multiple'] for c in cells):.1f}",
        "mm_grid_json": json.dumps(cells, separators=(",", ":")),
    }


def from_lab_row(lab: dict, settings: dict, *, as_of, atr14=None) -> dict:
    """The Lab's own contract on a hand-off row, priced from the Lab's saved quote (not a live quote)."""
    return contract_metrics({
        "symbol": lab.get("contract_symbol"), "spot": lab.get("signal_price"), "bid": lab.get("contract_bid"),
        "ask": lab.get("contract_ask"), "iv": lab.get("contract_iv"), "as_of": as_of, "rate": lab.get("valuation_rate_annual"),
        "dividend_yield": lab.get("valuation_dividend_yield_annual"), "target": lab.get("anticipated_level"),
        "stop": lab.get("invalidation_price"), "atr14": atr14}, settings)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ("symbol", "spot", "bid", "ask", "iv", "as-of", "rate"):
        parser.add_argument(f"--{name}", required=True)
    for name in ("dividend-yield", "target", "stop", "atr14"):
        parser.add_argument(f"--{name}")
    args = vars(parser.parse_args(argv))
    out = contract_metrics({key: value for key, value in args.items()}, load_settings())
    for column in MM_COLUMNS:
        if column == "mm_grid_json" and out[column]:
            for c in json.loads(out[column]):
                print(f"  {c['sessions']:>2} sessions to {c['exit_date']}  +{c['sd']} SD -> {c['spot']:<10g} IV x{c['iv_multiple']:<5g} value {c['value']:<8g} {c['multiple']:.1f}x")
        else:
            print(f"{column}: {out[column]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
