#!/usr/bin/env python3
"""What a contract needs to pay 2x, 5x and 10x: SD units, breakeven daily move and the Multiple Matrix (v1, 21 Nov 2026).

AVS-ENH-2026-11-21 Part C, E-02, E-03 and E-08 (ACK approved 21 Nov 2026). Lane B only. Advisory columns: nothing here
ranks, gates or removes a name, and nothing is written to a ledger, a card or the board.

    E-02  one SD move = spot x IV x sqrt(sessions / 252); strike, target and stop as a distance in SD.
    E-03  breakeven daily move = sqrt(2 x theta / gamma) per session, the IV / 16 rule, and the measured ATR14 beside it.
    E-08  the contract repriced (Black-Scholes, the contract's own saved IV) over stock move in SD in the option's
          favour x IV change x sessions held. Each cell is a multiple of the premium: bought at the ask, sold at the
          model price less half the spread.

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
from datetime import date, datetime
from pathlib import Path
from statistics import NormalDist

VERSION = "multiple_matrix_v1"
SETTINGS_FILE = Path(__file__).resolve().parent / "multiple_matrix_settings.json"
OCC = re.compile(r"^([A-Z]{1,6})\s*(\d{6})([CP])(\d{8})$")
MM_COLUMNS = ["mm_state", "mm_basis", "sd_1d_usd", "sd_10d_usd", "strike_dist_sd10d", "target_dist_sd10d", "stop_dist_sd10d",
              "breakeven_daily_move_usd", "iv_over_16_pct", "atr14_vs_breakeven", "mm_2x", "mm_5x", "mm_10x",
              "mm_max_multiple", "mm_grid_json"]
_NORMAL = NormalDist()


def load_settings(path: Path | None = None) -> dict:
    return json.loads(Path(path or SETTINGS_FILE).read_text(encoding="utf-8-sig"))


def _number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).strip())
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _day(value) -> date | None:
    if isinstance(value, date):
        return value
    found = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(value or ""))
    return date(int(found.group(1)), int(found.group(2)), int(found.group(3))) if found else None


def bs_price(spot: float, strike: float, years: float, rate: float, dividend: float, vol: float, kind: str) -> float:
    """Black-Scholes value of a European call ("C") or put ("P") with a continuous dividend yield."""
    if years <= 0 or vol <= 0:
        return max(0.0, spot - strike) if kind == "C" else max(0.0, strike - spot)
    d1 = (math.log(spot / strike) + (rate - dividend + vol * vol / 2) * years) / (vol * math.sqrt(years))
    d2 = d1 - vol * math.sqrt(years)
    if kind == "C":
        return spot * math.exp(-dividend * years) * _NORMAL.cdf(d1) - strike * math.exp(-rate * years) * _NORMAL.cdf(d2)
    return strike * math.exp(-rate * years) * _NORMAL.cdf(-d2) - spot * math.exp(-dividend * years) * _NORMAL.cdf(-d1)


def _gamma_and_decay(spot, strike, years, rate, dividend, vol, kind, sessions_per_year) -> tuple[float, float]:
    """(gamma, value lost over one session with the stock unchanged), by repricing: no closed-form Greek to mistype."""
    bump = spot * 0.001
    value = bs_price(spot, strike, years, rate, dividend, vol, kind)
    gamma = (bs_price(spot + bump, strike, years, rate, dividend, vol, kind) - 2 * value
             + bs_price(spot - bump, strike, years, rate, dividend, vol, kind)) / (bump * bump)
    decay = value - bs_price(spot, strike, max(years - 1 / sessions_per_year, 0.0), rate, dividend, vol, kind)
    return gamma, decay


def _blank(state: str, basis: str) -> dict:
    return {column: "" for column in MM_COLUMNS} | {"mm_state": state, "mm_basis": basis}


def contract_metrics(inputs: dict, settings: dict) -> dict:
    """The MM_COLUMNS for one contract. inputs: symbol, spot, bid, ask, iv (0.40 = 40%), as_of, rate, dividend_yield,
    and optionally target, stop, atr14. Every output is text, ready for a CSV row."""
    found = OCC.match(str(inputs.get("symbol") or "").upper().strip())
    if not found:
        return _blank("NO_CONTRACT", "no option symbol to price")
    kind, strike = found.group(3), int(found.group(4)) / 1000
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
    calendar_days = (expiry - as_of).days
    if calendar_days <= 0:
        return _blank("EXPIRED", f"the contract expired {expiry}")

    per_year, days_per_year = settings["sessions_per_year"], settings["calendar_days_per_year"]
    years = calendar_days / days_per_year
    sign = 1 if kind == "C" else -1
    half_spread = max(ask - bid, 0.0) / 2

    def sd_usd(sessions: float) -> float:
        return spot * iv * math.sqrt(sessions / per_year)

    horizon = settings["sd_horizon_sessions"]
    sd_horizon = sd_usd(horizon)

    def distance(level) -> str:
        level = _number(level)
        return "" if level is None else f"{abs(level - spot) / sd_horizon:.2f}"

    gamma, decay = _gamma_and_decay(spot, strike, years, rate, dividend, iv, kind, per_year)
    breakeven = math.sqrt(2 * decay / gamma) if gamma > 0 and decay > 0 else None
    atr = _number(inputs.get("atr14"))

    cells = []
    for sessions in settings["sessions_held"]:
        left = max(years - sessions * settings["calendar_days_per_session"] / days_per_year, 0.0)
        for sd in settings["sd_moves"]:
            moved = spot + sign * sd * sd_usd(sessions)
            for iv_pts in settings["iv_changes_pts"]:
                vol = max(iv + iv_pts / 100, 0.01)
                value = bs_price(max(moved, 0.01), strike, left, rate, dividend, vol, kind)
                cells.append({"sd": sd, "iv_pts": iv_pts, "sessions": sessions, "spot": round(moved, 4),
                              "value": round(value, 4), "multiple": round(max(value - half_spread, 0.0) / ask, 2)})
    cells.sort(key=lambda c: (c["sessions"], c["sd"], c["iv_pts"]))

    def needed(multiple: float) -> str:
        reached = [c for c in cells if c["multiple"] >= multiple]
        if not reached:
            return "not reached in the grid"
        least = min(reached, key=lambda c: (c["sd"], c["iv_pts"], -c["sessions"]))
        return f"+{least['sd']} SD, IV {least['iv_pts']:+d} pts, {least['sessions']} sessions = {least['multiple']:.1f}x"

    named = {int(m): needed(m) for m in settings["multiples_named"]}
    basis = (f"{VERSION}: Black-Scholes at the contract's saved IV {iv * 100:.1f}%, {calendar_days} days to {expiry}, rate {rate * 100:.2f}%, "
             f"dividend yield {dividend * 100:.2f}%; move in the option's favour; bought at the ask {ask:g}, sold at the model price "
             f"less half the spread ({half_spread:.3f}); a possibility grid with no probability attached")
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
                print(f"  {c['sessions']:>2} sessions  +{c['sd']} SD -> {c['spot']:<10g} IV {c['iv_pts']:+3d} pts  value {c['value']:<8g} {c['multiple']:.1f}x")
        else:
            print(f"{column}: {out[column]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
