#!/usr/bin/env python3
"""The trade preparation sheet: the best names on the triage list, each with its strikes compared (trade_prep_v1, 22 Nov 2026).

ACK 22 Nov 2026. Lane B only, advisory only. It reads files the Evening run and the triage already wrote and writes one
page and one table into the hand-off folder. It writes to no board, ledger, card or decision file and calls no broker.

    Names      the top N of merged_triage_rolling_<session>.csv, in the triage's own order. No score is added here.
    Contracts  the contracts the run tested for each name (options\\contracts_tested_<run>.jsonl): mid, spread, delta, DTE.
               The run does not save their IV, so IV is solved from the saved mid and labelled so; bid and ask are
               rebuilt from the mid and the spread.
    Payoff     what each contract pays if price reaches the target in the Lab's median time (anticipated_sessions_q50),
               IV held; and what it needs for 2x, 5x and 10x (multiple_matrix.py). Every price and cost comes from the
               one shared valuation engine, domain\\option_valuation.py (ACK 22 Nov 2026): American model value, time
               left from the actual XNYS exit date to expiry over 365, entry at the ask plus the opening fee, exit at the
               model value less half the spread and the closing fee, lower IV as the governed 0.8x.
    Labels     a wide spread, a tiny premium or an expiry before the median time is a flag, never a filter.
    Wording    entry and stop by the any-time rule (trigger_rules.py).

Limits, stated on the sheet: saved quotes, not live ones; the strike ladder is saved for the Lab's side only; the
multiples are possibilities with no probability attached. Re-price on the live chain before a ticket.

Run from the repo root (PowerShell):
    venv\\Scripts\\python.exe data\\scratch\\workaround\\trade_prep.py --count 10
    venv\\Scripts\\python.exe data\\scratch\\workaround\\trade_prep.py --session 2026-11-23 --count 5 --out-folder %TEMP%\\trade_prep
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
from datetime import datetime, timedelta
from pathlib import Path

import card_strategies
import multiple_matrix
import trigger_rules

VERSION = "trade_prep_v1"
WORK = Path(__file__).resolve().parent
REPO = WORK.parents[2]
CONFIG = REPO / "config" / "trade_prep_v1.json"
OCC = multiple_matrix.OCC
TABLE_COLUMNS = ["rank", "ticker", "side", "state", "ladder_state", "symbol", "roles", "flags", "dte", "delta", "bid", "ask", "iv", "iv_basis",
                 "sale_at_half_target", "sale_at_target", "sale_at_target_iv_down", "multiple_at_half_target", "multiple_at_target",
                 "mm_2x", "mm_5x", "mm_10x"]


def load_settings(path: Path | None = None) -> dict:
    return json.loads(Path(path or CONFIG).read_text(encoding="utf-8-sig"))


def _number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    found = re.match(r"\s*(-?\d+(?:\.\d+)?)", str(value))
    if not found:
        return None
    number = float(found.group(1))
    return number if math.isfinite(number) else None


def implied_vol(price, spot, strike, years, rate, dividend, kind, settings: dict) -> float | None:
    """The volatility at which the shared engine gives this price. None when no volatility does (price under intrinsic value)."""
    low, high = settings["implied_vol_low"], settings["implied_vol_high"]
    if price is None or price <= 0 or years <= 0:
        return None
    if price <= multiple_matrix.model_value(spot, strike, years, rate, dividend, low, kind) or \
            price >= multiple_matrix.model_value(spot, strike, years, rate, dividend, high, kind):
        return None
    for _ in range(60):
        middle = (low + high) / 2
        if multiple_matrix.model_value(spot, strike, years, rate, dividend, middle, kind) > price:
            high = middle
        else:
            low = middle
        if high - low < settings["implied_vol_tolerance"]:
            break
    return round((low + high) / 2, 4)


def pick(merged_rows: list[dict], count: int) -> list[dict]:
    """The top `count` rows of the merged triage list by its own rolling rank. A row with no rank is not picked."""
    ranked = [(int(_number(row.get("rolling_rank"))), row) for row in merged_rows if _number(row.get("rolling_rank")) is not None]
    return [row for _, row in sorted(ranked, key=lambda item: item[0])[:count]]


def _priced(contract: dict, name: dict, settings: dict, matrix_settings: dict) -> dict:
    """One contract with its bid, ask, IV, flags and payoffs. contract: symbol, dte, and either mid + spread_pct or bid + ask + iv."""
    symbol = str(contract.get("symbol") or "").upper()
    found = OCC.match(symbol)
    out = {"symbol": symbol, "dte": _number(contract.get("dte")), "delta": _number(contract.get("delta")), "bid": None, "ask": None,
           "iv": None, "iv_basis": "", "flags": [], "roles": [], "multiple_at_half_target": None, "multiple_at_target": None,
           "sale_at_half_target": None, "sale_at_target": None, "sale_at_target_iv_down": None, "pricing": None, "cost": None,
           "mm_2x": "", "mm_5x": "", "mm_10x": ""}
    if symbol and symbol == str(name.get("lab_contract") or "").upper():
        out["roles"].append("LAB")
    if symbol and symbol == str(name.get("triage_contract") or "").upper():
        out["roles"].append("TRIAGE")
    if not found or out["dte"] is None or out["dte"] <= 0:
        out["flags"].append("NOT_PRICEABLE")
        return out
    kind, strike = found.group(3), int(found.group(4)) / 1000
    years = out["dte"] / settings["calendar_days_per_year"]
    spot, rate, dividend = name["spot"], name.get("rate") or 0.0, name.get("dividend_yield") or 0.0
    bid, ask, iv = _number(contract.get("bid")), _number(contract.get("ask")), _number(contract.get("iv"))
    if bid is None or ask is None:
        mid, spread = _number(contract.get("mid")), _number(contract.get("spread_pct"))
        if mid is None or mid <= 0 or spread is None:
            out["flags"].append("NO_SAVED_QUOTE")
            return out
        bid, ask = mid * (1 - spread / 2), mid * (1 + spread / 2)        # spread_pct is the spread as a fraction of the mid
    mid = (bid + ask) / 2
    out["bid"], out["ask"] = round(bid, 4), round(ask, 4)
    # A saved IV of zero or less is the provider saying it has none (ACK 22 Nov 2026, Codex promotion review). It is never
    # priced and never replaced by one solved from the same quote. Only an IV the run did not save at all is solved.
    saved_iv_unavailable = iv is not None and iv <= 0
    if saved_iv_unavailable:
        iv = None
        out["iv_basis"] = "saved IV is zero or negative: unavailable"
    elif iv is None:
        iv = implied_vol(mid, spot, strike, years, rate, dividend, kind, settings)
        out["iv_basis"] = "solved from the saved mid"
    else:
        out["iv_basis"] = "as saved by the run"
    if mid > 0 and (ask - bid) / mid * 100 > settings["label_spread_pct_max"]:
        out["flags"].append(f"SPREAD_OVER_{settings['label_spread_pct_max']:g}_PCT")
    if mid < settings["label_min_mid"]:
        out["flags"].append("PREMIUM_UNDER_MINIMUM")
    expiry = datetime.strptime(found.group(2), "%y%m%d").date()
    as_of = expiry - timedelta(days=int(round(out["dte"])))                  # the saved quote's date, from its days to expiry
    exit_on = multiple_matrix.exit_date(as_of, name["sessions_q50"])          # the actual XNYS session the hold ends on
    if exit_on >= expiry:
        out["flags"].append("EXPIRES_BEFORE_MEDIAN_TIME")
    if iv is None or ask <= 0:
        out["flags"].append("IV_UNAVAILABLE_AS_SAVED" if saved_iv_unavailable else "IV_NOT_SOLVED")
        return out
    out["iv"] = iv
    underlying = found.group(1)
    paid = multiple_matrix.entry_cost(ask)                                   # the ask plus the opening fee
    out["cost"] = round(paid, 4)
    out["pricing"] = {"kind": kind, "strike": strike, "expiry": expiry, "as_of": as_of, "bid": bid, "ask": ask, "paid": paid,
                      "underlying": underlying}                                # for the what-ifs
    left = multiple_matrix.years_left(expiry, exit_on)
    # "If the stock does exactly what I expect, by the time I expect it, what could I realistically sell this option for?"
    # The shared engine's model value at that level on that exchange session, less half the spread and the closing fee,
    # with IV unchanged and with IV at the governed lower stress.
    iv_down = iv * multiple_matrix.iv_multiples()[0]

    def sale_at(level: float, vol: float) -> float:
        return multiple_matrix.exit_proceeds(multiple_matrix.model_value(level, strike, left, rate, dividend, vol, kind, underlying), bid, ask)

    for suffix, level in (("target", name["target"]), ("half_target", name.get("half_target"))):
        if level is not None:
            sale = sale_at(level, iv)
            out[f"sale_at_{suffix}"] = round(sale, 2)
            out[f"multiple_at_{suffix}"] = round(sale / paid, 2)
    out["sale_at_target_iv_down"] = round(sale_at(name["target"], iv_down), 2)
    needs = multiple_matrix.contract_metrics({"symbol": symbol, "spot": spot, "bid": bid, "ask": ask, "iv": iv, "rate": rate,
                                              "as_of": as_of, "dividend_yield": dividend}, matrix_settings)
    out.update({key: needs[key] for key in ("mm_2x", "mm_5x", "mm_10x")})
    return out


WHAT_IFS = [("late", "What if the move comes late, at twice the expected time?"),
            ("half_move", "What if the move is only half as big?"),
            ("iv_falls", "What if IV falls after entry?"),
            ("stops_at_wall", "What if price stops at the next wall or the 52-week level?"),
            ("other_side_right", "What if the other side is right?"),
            ("macro_flips", "What if the macro read flips?"),
            ("different_strike", "What if a different strike or expiry were used?"),
            ("bigger_move", "What if the move is far bigger than expected?"),
            ("nothing_happens", "What if nothing happens?"),
            ("do_nothing", "What if we do nothing?")]


def what_ifs(sheet: dict, name: dict, settings: dict) -> list[dict]:
    """The think-tank questions for one name (ACK 22 Nov 2026), each answered with a number from the data or left open.

    Prices are for one contract (the triage's, else the Lab's, else the first shown): the model value at the level on the
    day, less half the spread. A question the files cannot answer stays on the page as OPEN; none is dropped.
    """
    contract = next((c for c in sheet["contracts"] if "TRIAGE" in c["roles"] and c["pricing"]), None) \
        or next((c for c in sheet["contracts"] if "LAB" in c["roles"] and c["pricing"]), None) \
        or next((c for c in sheet["contracts"] if c["pricing"]), None)
    sheet["what_if_contract"] = contract["symbol"] if contract else ""
    answers: dict[str, tuple[str, float | None]] = {}

    def money(value: float) -> str:
        return f"{value:.2f}"

    if contract:
        p, cost, iv = contract["pricing"], contract["pricing"]["paid"], contract["iv"]
        rate, dividend = name.get("rate") or 0.0, name.get("dividend_yield") or 0.0
        sessions, spot, side = name["sessions_q50"], name["spot"], sheet["side"]
        sign = 1 if side == "CALL" else -1

        def sale(level: float, after_sessions: float, vol: float = iv) -> float:
            left = multiple_matrix.years_left(p["expiry"], multiple_matrix.exit_date(p["as_of"], after_sessions))
            value = multiple_matrix.model_value(level, p["strike"], left, rate, dividend, vol, p["kind"], p["underlying"])
            return round(multiple_matrix.exit_proceeds(value, p["bid"], p["ask"]), 2)

        def against_cost(value: float) -> str:
            return f"{money(value)} against a cost of {money(cost)} ({value / cost:.2f}x)"

        late = sale(name["target"], sessions * 2)
        answers["late"] = (f"At the target {name['target']:g} after {sessions * 2:g} sessions it sells for {against_cost(late)}.", late)
        if contract["sale_at_half_target"] is not None:
            answers["half_move"] = (f"At the half target {name['half_target']:g} on time it sells for {against_cost(contract['sale_at_half_target'])}.",
                                    contract["sale_at_half_target"])
        answers["iv_falls"] = (f"At the target on time with IV at 0.8 of today's it sells for {against_cost(contract['sale_at_target_iv_down'])}.",
                               contract["sale_at_target_iv_down"])
        if name.get("wall_level") is not None:
            wall = sale(name["wall_level"], sessions)
            answers["stops_at_wall"] = (f"If it stops at {name['wall_level']:g} ({name.get('wall_label') or 'the level on the files'}) on time it sells "
                                        f"for {against_cost(wall)}.", wall)
        stop_at = sheet.get("stop_line") if sheet.get("stop_line") is not None else name.get("stop")
        if stop_at is not None:
            stopped = sale(stop_at, sessions / 2)
            answers["other_side_right"] = (f"At the stop {stop_at:g} after {sessions / 2:g} sessions it sells for {money(stopped)}: a loss of "
                                           f"{(1 - stopped / cost) * 100:.0f}% of the {money(cost)} cost. The opposite contract is priced in the deep dive.", stopped)
        if len([c for c in sheet["contracts"] if c["pricing"]]) > 1:
            best = max((c for c in sheet["contracts"] if c["multiple_at_target"] is not None), key=lambda c: c["multiple_at_target"])
            answers["different_strike"] = (f"{len(sheet['contracts'])} contracts are compared in the table above; the highest payoff at the target is "
                                           f"{best['symbol']} at {best['multiple_at_target']:.2f}x.", best["multiple_at_target"])
        moves = []
        for sd in (2, 3):
            level = spot + sign * sd * spot * iv * (sessions / 252) ** 0.5
            moves.append(f"a {sd} SD move to {level:.2f} sells for {sale(level, sessions) / cost:.1f}x")
        answers["bigger_move"] = ("On time, " + " and ".join(moves) + f". 5x needs: {contract['mm_5x'] or 'not priced'}. 10x needs: "
                                  f"{contract['mm_10x'] or 'not priced'}.", None)
        flat = sale(spot, sessions)
        answers["nothing_happens"] = (f"With the stock still at {spot:g} after {sessions:g} sessions it sells for {against_cost(flat)}.", flat)
        gain = contract["sale_at_target"] - cost
        answers["do_nothing"] = (f"The {money(cost)} cost is kept. If the thesis is right and on time, the trade missed is {money(gain)} per share "
                                 f"({contract['multiple_at_target']:.2f}x); if the stop is hit, the loss avoided is the figure above.", None)
    open_reasons = {"stops_at_wall": "no wall or 52-week level on the files this sheet reads",
                    "other_side_right": "no stop level as a number on the files",
                    "macro_flips": "answered on the card: which macro kill switch fires and what the card does then",
                    "different_strike": "only one contract is saved for this side, so there is nothing to compare; compare on the live chain",
                    "half_move": "no half target as a number on the files"}
    out = []
    for key, question in WHAT_IFS:
        if key in answers:
            out.append({"id": key, "question": question, "answer": answers[key][0], "value": answers[key][1], "state": "ANSWERED"})
        else:
            reason = open_reasons.get(key, "no contract could be priced for this name") if contract else "no contract could be priced for this name"
            out.append({"id": key, "question": question, "answer": f"Open question: {reason}.", "value": None, "state": "OPEN"})
    return out


def prepare_name(name: dict, settings: dict) -> dict:
    sheet = _prepare_name(name, settings)
    sheet["what_ifs"] = what_ifs(sheet, name, settings)
    # Two trade plans per card (ACK 28 Nov 2026, D1 and D2): the selected contract and an OTM or ATM alternative.
    # Display only; this pricing function stays the one owner of the prices.
    sheet["strategies"] = card_strategies.build_strategies(sheet, name, priced_fn=_priced, tp_settings=settings,
                                                           matrix_settings=multiple_matrix.load_settings())
    return sheet


def _prepare_name(name: dict, settings: dict) -> dict:
    """The preparation block for one name. `name` holds the joined inputs; see build() for where each comes from."""
    rules = trigger_rules.load_rules()
    side = str(name.get("side") or "").upper()
    sheet = {"ticker": name.get("ticker"), "side": side, "rank": name.get("rank"), "state": "OK", "ladder_state": "OK", "contracts": [],
             "basis": "", "entry_wording": "", "stop_wording": "", "stop_line": None, "iv_vs_forecast": None, "notes": [],
             **{key: name.get(key) for key in ("spot", "target", "half_target", "stop", "trigger", "sessions_q50", "atr14", "forecast_vol",
                                               "atm_iv_30d", "lab_side", "lab_contract", "triage_contract", "sources", "triage_trigger_text", "sessions_basis",
                                               "iv_rank", "iv_percentile", "iv_label", "iv_history_state", "iv_history_samples")}}
    if side in ("CALL", "PUT"):
        if name.get("trigger") is not None:
            sheet["entry_wording"] = trigger_rules.entry_wording(side, name["trigger"], rules)
        if name.get("stop") is not None:
            sheet["stop_wording"] = trigger_rules.stop_wording(side, name["stop"], rules)
            sheet["stop_line"] = trigger_rules.stop_line(side, name["stop"], name.get("atr14"), rules)
    if name.get("atm_iv_30d") and name.get("forecast_vol"):
        sheet["iv_vs_forecast"] = round(name["atm_iv_30d"] / name["forecast_vol"], 3)   # under 1: the option market prices less movement than our forecast
    for field, state in (("spot", "NO_SPOT"), ("target", "NO_TARGET"), ("sessions_q50", "NO_MEDIAN_TIME")):
        if name.get(field) is None:
            sheet["state"] = state
            return sheet
    if side not in ("CALL", "PUT"):
        sheet["state"] = "NO_SIDE"
        return sheet
    if (name["target"] - name["spot"]) * (1 if side == "CALL" else -1) <= 0:
        sheet["notes"].append("TARGET_NOT_BEYOND_THE_SAVED_PRICE")
    matrix_settings = multiple_matrix.load_settings()
    if side != str(name.get("lab_side") or "").upper():
        sheet["ladder_state"] = "LADDER_SAVED_FOR_THE_LAB_SIDE_ONLY"
        candidates = [name["other_side_contract"]] if name.get("other_side_contract") else []
    else:
        candidates = list(name.get("tested") or [])
        if not candidates:
            sheet["ladder_state"] = "NO_TESTED_CONTRACTS_SAVED"
    priced = [_priced(c, name, settings, matrix_settings) for c in candidates]
    with_role = [c for c in priced if c["roles"]]
    ranked = sorted((c for c in priced if not c["roles"] and c["multiple_at_target"] is not None),
                    key=lambda c: (bool(c["flags"]), -c["multiple_at_target"]))[:settings["contracts_shown_per_name"]]
    if side != str(name.get("lab_side") or "").upper():
        ranked = [c for c in priced if not c["roles"]]
    sheet["contracts"] = with_role + ranked
    sheet["basis"] = (f"{VERSION}: saved quotes from the Evening run, not live. Payoff = Black-Scholes value at the level after "
                      f"{name['sessions_q50']:g} sessions ({name.get('sessions_basis') or 'the Lab median time'}), IV held, on the shared valuation engine: bought at the ask plus the opening fee, sold at the model value less half the spread and the closing fee. "
                      "A possibility with no probability attached. Re-price on the live chain before a ticket.")
    return sheet


# ---------------------------------------------------------------- reading the files
def _read_csv(path: Path) -> list[dict]:
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _tested_contracts(run_dir: Path, run_id: str, tickers: set[str], ladders: dict | None = None) -> dict[str, list[dict]]:
    """The tested list per ticker; when `ladders` is given it also receives the saved ladder for both sides
    (available_contracts_both_sides, with the raw greeks), which the two card strategies read."""
    path = run_dir / "options" / f"contracts_tested_{run_id}.jsonl"
    found: dict[str, list[dict]] = {}
    if not path.exists():
        return found
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not any(f'"{ticker}"' in line[:60] for ticker in tickers):
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if str(row.get("ticker", "")).upper() in tickers:
                found[row["ticker"].upper()] = row.get("contracts_tested") or []
                if ladders is not None:
                    both = row.get("available_contracts_both_sides") or {}
                    ladders[row["ticker"].upper()] = {side: list((both.get(side) or {}).get("contracts") or []) for side in ("CALL", "PUT")}
    return found


def build(folder: Path, session: str, count: int, runs_dir: Path, settings: dict) -> list[dict]:
    """Join the triage list, the hand-off and the run's saved files for the top `count` names."""
    folder = Path(folder)
    picked = pick(_read_csv(folder / f"merged_triage_rolling_{session}.csv"), count)
    tickers = {str(row["ticker"]).upper() for row in picked}
    lab = {str(row.get("ticker", "")).upper(): row for row in _read_csv(folder / "handoff.csv")}
    run_id = str(json.loads((folder / "receipt.json").read_text(encoding="utf-8-sig")).get("run_id") or "")
    run_dir = Path(runs_dir) / run_id
    ladders: dict[str, dict] = {}
    tested = _tested_contracts(run_dir, run_id, tickers, ladders)
    # contradiction reads written beside the hand-off by triage_assessment.py (ACK 28 Nov 2026); keyed by ticker and side
    reads_file = folder / f"contradiction_reads_{session}.json"
    reads_by = {}
    if reads_file.is_file():
        for entry in (json.loads(reads_file.read_text(encoding="utf-8")).get("names") or {}).values():
            reads_by[(str(entry.get("ticker") or "").upper(), str(entry.get("side") or "").upper())] = entry.get("reads") or []
    forecast, expressions = {}, {}
    # the forecast runs before Options Intelligence (no IV benchmark yet) and again after it (with the 30-day IV): the
    # later file wins field by field, the earlier one fills what it lacks
    for forecast_file in (run_dir / "qomega" / "pre_options" / f"garch_forecasts_{run_id}.csv", run_dir / "qomega" / f"garch_forecasts_{run_id}.csv"):
        if forecast_file.exists():
            for row in _read_csv(forecast_file):
                key = str(row.get("ticker") or row.get("Ticker") or "").upper()
                merged_row = forecast.setdefault(key, {})
                merged_row.update({k: v for k, v in row.items() if str(v or "").strip() not in ("", "nan", "None")})
    expression_file = run_dir / "options" / f"options_candidate_expressions_{run_id}.csv"
    if expression_file.exists():
        for row in _read_csv(expression_file):
            key = (str(row.get("Ticker", "")).upper(), str(row.get("Expression_Side", "")).upper())
            if key[0] in tickers and key not in expressions and _number(row.get("contract__bid")) is not None and row.get("contract__symbol"):
                expressions[key] = {"symbol": row["contract__symbol"], "bid": row["contract__bid"], "ask": row["contract__ask"],
                                    "iv": row.get("contract__iv") or row.get("contract__implied_vol"), "dte": row.get("contract__dte"),
                                    "delta": row.get("contract__delta")}
    # the triage's own row for each name: this session's batches, or the earlier folder a carried name was last triaged in
    batch_rows: dict[tuple[str, str], dict] = {}
    folders = {folder.name} | {str(row.get("handoff_folder") or "").strip() for row in picked}
    for folder_name in sorted(f for f in folders if f):
        triage_folder = folder.parent / folder_name  # batch = a Lab batch, queue = a triage-queue batch (ACK 25 Nov 2026)
        for path in sorted(triage_folder.glob("batch*_triage_*.csv")) + sorted(triage_folder.glob("queue*_triage_*.csv")):
            for row in _read_csv(path):
                batch_rows[(str(row.get("ticker", "")).upper(), str(row.get("side", "")).upper())] = row
    grid_sessions = max(multiple_matrix.load_settings()["sessions_held"])
    ranked_file = run_dir / "options" / "options_candidates_ranked.csv"
    iv_rows = {str(r.get("ticker", "")).upper(): r for r in _read_csv(ranked_file)} if ranked_file.exists() else {}
    sheets = []
    for row in picked:
        ticker, side = str(row["ticker"]).upper(), str(row.get("side") or "").upper()
        handoff, batch = lab.get(ticker, {}), batch_rows.get((ticker, side), {})
        vol = forecast.get(ticker, {})

        def first(*pairs):
            for value, source in pairs:
                if _number(value) is not None:
                    return _number(value), source
            return None, "not on the files"

        # The Lab's levels and its median time belong to the Lab's side. When the triage took the other side they are
        # not used: only the triage's own levels (level, half_target, invalidation) apply.
        same_side = str(handoff.get("direction") or "").upper() == side
        lab_or_none = (lambda key: handoff.get(key)) if same_side else (lambda key: None)
        target, target_source = first((batch.get("level"), "triage level"), (lab_or_none("anticipated_level"), "Lab"))
        half, half_source = first((batch.get("half_target"), "triage"), (lab_or_none("anticipated_level_q50"), "Lab"))
        stop, stop_source = first((batch.get("invalidation"), "triage"), (lab_or_none("invalidation_price"), "Lab"))
        trigger, trigger_source = first((lab_or_none("thesis_trigger_level"), "Lab"))
        atr, atr_source = first((batch.get("atr14"), "triage"))
        sessions, sessions_basis = first((lab_or_none("anticipated_sessions_q50"), "the Lab's median time"))
        if sessions is None and not same_side and handoff:
            sessions, sessions_basis = float(grid_sessions), "the grid's longer hold; the Lab's median time is for the other side"
        sheets.append(prepare_name({
            "ticker": ticker, "side": side, "rank": int(_number(row["rolling_rank"])), "spot": _number(handoff.get("signal_price")),
            "rate": _number(handoff.get("valuation_rate_annual")), "dividend_yield": _number(handoff.get("valuation_dividend_yield_annual")),
            "target": target, "half_target": half, "stop": stop, "trigger": trigger, "atr14": atr,
            "sessions_q50": sessions, "sessions_basis": sessions_basis,
            "lab_side": str(handoff.get("direction") or "").upper(), "lab_contract": handoff.get("contract_symbol") or "",
            "triage_contract": row.get("trade_contract") or batch.get("trade_contract") or "",
            "tested": tested.get(ticker, []), "other_side_contract": expressions.get((ticker, side)),
            "forecast_vol": _number(vol.get("l3_forward_realised_vol")), "atm_iv_30d": _number(vol.get("l3_atm_iv_30d")),
            # IV rank as the run measured it, with the history behind it (the run labels a window under 252 samples SHORT_HISTORY)
            "iv_rank": _number(iv_rows.get(ticker, {}).get("iv_rank")), "iv_percentile": _number(iv_rows.get(ticker, {}).get("iv_percentile")),
            "iv_label": str(iv_rows.get(ticker, {}).get("ivp_label") or ""), "iv_history_state": str(iv_rows.get(ticker, {}).get("iv_history_state") or ""),
            "iv_history_samples": _number(iv_rows.get(ticker, {}).get("iv_history_samples") or iv_rows.get(ticker, {}).get("iv_rank_window_sessions")),
            # the side's cost as the run measured it (IV fixes F5 and D1, ACK 28 Nov 2026): read as a cost, never a direction
            **{key: _number(iv_rows.get(ticker, {}).get(key)) for key in ("risk_reversal", "put_25d_iv", "call_25d_iv", "term_ratio",
                                                                          "iv_direction_pct", "hv_30d", "iv_vs_hv")},
            **{key: str(iv_rows.get(ticker, {}).get(key) or "") for key in ("skew_label", "term_structure", "iv_direction")},
            "inventory": ladders.get(ticker, {}), "reads": reads_by.get((ticker, side), []),
            "triage_trigger_text": str(batch.get("trigger") or row.get("execution_condition") or ""),
            **_wall(folder.parents[2] / "ticker_packs", [str(row.get("handoff_folder") or ""), folder.name], ticker, side),
            "sources": {"target": target_source, "half_target": half_source, "stop": stop_source, "trigger": trigger_source, "atr14": atr_source,
                        "spot": "Lab signal price", "run": run_id, "carried": str(row.get("carried_not_retriaged") or "")},
        }, settings))
    return sheets


def _wall(packs_root: Path, folder_names: list[str], ticker: str, side: str) -> dict:
    """The 52-week high (call) or low (put) measured from the ticker pack's daily bars, when a pack is on disk."""
    import triage_from_lab
    for folder_name in folder_names:
        found = re.search(r"(\d{4}-\d{2}-\d{2})", folder_name)
        pack = packs_root / found.group(1) / f"{ticker}_pack.zip" if found else None
        if pack and pack.exists():
            try:
                levels = triage_from_lab.pack_levels(pack, ticker)
            except Exception:                                  # an unreadable pack is the same as no pack: the question stays open
                continue
            value = _number(levels.get("hi52w" if side == "CALL" else "lo52w"))
            if value is not None:
                return {"wall_level": value, "wall_label": f"52-week {'high' if side == 'CALL' else 'low'}, pack to {levels.get('pack_as_of')}"}
    return {}


def _show(value, places: int = 2) -> str:
    return "-" if value is None or value == "" else (f"{value:.{places}f}" if isinstance(value, float) else str(value))


def market_state(folder: Path, runs_dir: Path) -> dict:
    """VIX level and term structure as the run saved them (one value for the whole run)."""
    run_id = str(json.loads((Path(folder) / "receipt.json").read_text(encoding="utf-8-sig")).get("run_id") or "")
    ranked_file = Path(runs_dir) / run_id / "options" / "options_candidates_ranked.csv"
    if not ranked_file.exists():
        return {}
    with ranked_file.open(newline="", encoding="utf-8-sig") as handle:
        first = next(csv.DictReader(handle), {})
    return {key: first.get(key) for key in ("vix_level", "vix_regime_label", "vix_structure_label", "vix_contango") if first.get(key) not in (None, "")}


def write_sheet(sheets: list[dict], out_folder: Path, session: str, market: dict | None = None) -> tuple[Path, Path]:
    out_folder = Path(out_folder)
    out_folder.mkdir(parents=True, exist_ok=True)
    lines = [f"# Trade preparation, session {session}", "",
             f"{VERSION}, written {datetime.now().strftime('%Y-%m-%d %H:%M')} local. The top {len(sheets)} names of the merged triage list, in the "
             "triage's own order. Built by code from saved files: no broker was read and nothing was written to the board, a ledger or a card.", "",
             "**Read this first.** Quotes are the Evening run's saved quotes, not live. Each multiple is what the contract would pay if price "
             "reached the level in the Lab's median time with IV unchanged; it is a possibility, with no probability attached. The run saves the "
             "strike ladder for the Lab's side only. Re-price on the live chain before any ticket.", "",
             "**Sell at target** answers: if the stock does exactly what is expected, by the time expected, what could this option be sold for? "
             "It is the shared valuation engine's value at the target on that exchange session, less half the spread and the closing fee, with IV "
             "unchanged; the next column is the same with IV at 0.8 of today's. Cost is the saved ask plus the opening fee. These are the "
             "Evening card's own pricing rules, so the same case gives the same number.", ""]
    vix = _number((market or {}).get("vix_level"))
    if vix is not None:
        lines += [f"Market at the run: VIX {vix:.2f}" + (f", {market.get('vix_regime_label')}" if market.get("vix_regime_label") else "")
                  + (f", term structure {market.get('vix_structure_label')}" if market.get("vix_structure_label") else "") + ".", ""]
    table = []
    for sheet in sheets:
        src = sheet.get("sources") or {}
        lines += [f"## {sheet['rank']}. {sheet['ticker']} {sheet['side']}" + ("" if sheet["state"] == "OK" else f" - {sheet['state']}"), "",
                  f"- Saved price {_show(sheet.get('spot'))}; target {_show(sheet.get('target'))} ({src.get('target', '-')}); half target "
                  f"{_show(sheet.get('half_target'))} ({src.get('half_target', '-')}); time used {_show(sheet.get('sessions_q50'), 0)} sessions "
                  f"({sheet.get('sessions_basis') or '-'})"
                  + (f"; Lab side {sheet.get('lab_side')}" if sheet.get("lab_side") != sheet["side"] else ""),
                  f"- Entry: {sheet['entry_wording'] or 'no trigger level as a number on the files for this side'}"
                  + (f" (trigger level from the {src.get('trigger')})" if sheet["entry_wording"] else ""),
                  f"- Stop: {sheet['stop_wording'] or 'no stop level on the files'}"
                  + (f"; acts at {_show(sheet['stop_line'])} with ATR14 {_show(sheet.get('atr14'))}" if sheet.get("stop_line") is not None
                     else ("; no measured ATR14, so no stop line" if sheet["stop_wording"] else "")),
                  f"- 30-day IV {_show(sheet.get('atm_iv_30d'), 3)} against our forecast {_show(sheet.get('forecast_vol'), 3)}: ratio "
                  f"{_show(sheet.get('iv_vs_forecast'), 2)}" + ("" if sheet.get("iv_vs_forecast") is None else
                                                              (" (IV below the forecast)" if sheet["iv_vs_forecast"] < 1 else " (IV at or above the forecast)"))]
        if sheet.get("iv_rank") is not None:
            samples = sheet.get("iv_history_samples")
            lines.append(f"- IV rank {sheet['iv_rank']:g}" + (f", percentile {sheet['iv_percentile'] * 100:.0f}" if sheet.get("iv_percentile") is not None else "")
                         + (f", {sheet['iv_label']}" if sheet.get("iv_label") else "")
                         + f" ({sheet.get('iv_history_state') or 'history state not given'}" + (f", {samples:.0f} samples" if samples is not None else "") + ")")
        else:
            lines.append("- IV rank: not on the run's files for this name")
        if sheet.get("triage_trigger_text") and not sheet["entry_wording"]:
            words = str(sheet["triage_trigger_text"])
            lines.append("- The triage's trigger, as written" + (" (LEGACY CLOSE RULE: re-check)" if "15:50" in words else "") + ": "
                         + words.replace("15:50 ET", "[15:50 ET, old rule]"))
        if sheet.get("notes"):
            lines.append("- Notes: " + ", ".join(sheet["notes"]))
        if sheet["ladder_state"] != "OK":
            lines.append(f"- Strike ladder: {sheet['ladder_state']}")
        if sheet["contracts"]:
            lines += ["", "| Contract | Role | DTE | Delta | Cost (ask + fee) | IV | Sell at half target | Sell at target | Sell at target, IV x0.8 | Multiple at target | Needs for 5x | Flags |",
                      "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for c in sheet["contracts"]:
            lines.append(f"| {c['symbol']} | {', '.join(c['roles']) or '-'} | {_show(c['dte'], 0)} | {_show(c['delta'])} | {_show(c.get('cost'))} | "
                         f"{_show(c['iv'], 3)} | {_show(c['sale_at_half_target'])} | {_show(c['sale_at_target'])} | {_show(c['sale_at_target_iv_down'])} | "
                         f"{_show(c['multiple_at_target'])}x | {c['mm_5x'] or '-'} | {', '.join(c['flags']) or '-'} |")
            table.append({"rank": sheet["rank"], "ticker": sheet["ticker"], "side": sheet["side"], "state": sheet["state"],
                          "ladder_state": sheet["ladder_state"], **{k: c.get(k) for k in TABLE_COLUMNS if k in c},
                          "roles": ",".join(c["roles"]), "flags": ",".join(c["flags"])})
        if not sheet["contracts"]:
            table.append({"rank": sheet["rank"], "ticker": sheet["ticker"], "side": sheet["side"], "state": sheet["state"],
                          "ladder_state": sheet["ladder_state"]})
        lines += ["", "**What if**" + (f" (priced on {sheet['what_if_contract']})" if sheet.get("what_if_contract") else ""), ""]
        lines += [f"- {item['question']} {item['answer']}" for item in sheet.get("what_ifs", [])]
        lines += card_strategies.markdown(sheet.get("strategies") or {})
        lines.append("")
    md_path = out_folder / f"trade_prep_{session}.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")
    # the two plans as data, for the deep-dive card's strategies block (ACK 28 Nov 2026, D1 and D2)
    (out_folder / f"trade_prep_{session}_strategies.json").write_text(
        json.dumps([{"rank": s["rank"], "ticker": s["ticker"], "side": s["side"], **(s.get("strategies") or {})} for s in sheets],
                   indent=1, default=str), encoding="utf-8")
    csv_path = out_folder / f"trade_prep_{session}.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=TABLE_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(table)
    return md_path, csv_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--session", help="session date YYYY-MM-DD (default: today_context.json)")
    parser.add_argument("--folder", help="hand-off folder (default: handoff\\lab_<session>)")
    parser.add_argument("--count", type=int, help="how many names (default: pick_count in config\\trade_prep_v1.json)")
    parser.add_argument("--runs-dir", default=str(REPO / "data" / "output" / "runs"))
    parser.add_argument("--out-folder", help="write here instead of the hand-off folder")
    args = parser.parse_args(argv)
    settings = load_settings()
    session = args.session
    if not session:
        session = str(json.loads((WORK / "today_context.json").read_text(encoding="utf-8-sig")).get("session") or "")
    folder = Path(args.folder) if args.folder else WORK / "handoff" / f"lab_{session}"
    sheets = build(folder, session, args.count or settings["pick_count"], Path(args.runs_dir), settings)
    md_path, csv_path = write_sheet(sheets, Path(args.out_folder) if args.out_folder else folder, session, market_state(folder, Path(args.runs_dir)))
    priced = sum(1 for sheet in sheets if sheet["contracts"])
    print(f"{VERSION}: {len(sheets)} names, {priced} with contracts priced -> {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
