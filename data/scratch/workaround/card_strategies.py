#!/usr/bin/env python3
"""Two trade plans per card: the selected contract (A) and an OTM or ATM alternative (B) (card_strategies_v1, 28 Nov 2026).

ACK 28 Nov 2026, decisions D1 and D2; design Enhancements\\IV_FIXES_AND_CARD_STRATEGIES_DESIGN_20261128.md section 4.
Lane B only, display and human review only: Strategy B never replaces the selected contract, the rank, the verdict or
any gate, and nothing here is written to a board, ledger, card or decision file. Called by trade_prep.py, which owns the
pricing (the shared valuation engine through multiple_matrix); settings in config\\card_strategies_v1.json.

    A   the triage's contract, else the Lab's: the plan for trading it.
    B   from the saved ladder for the card's side (available_contracts_both_sides): CALL near OTM 0.30-0.45 abs delta;
        PUT ATM 0.45-0.55, an OTM put shown as a line only while its wing cost is unmeasured. Among expiries whose exit
        session falls before expiry, the one with the lowest IV at the band.
    Each plan: cost, liquidity tier, the side's cost (skew read as a cost, term structure, IV trend), the payoff at the
    target with IV held, at 0.8x and under the crush scenario, the crush test against the governed +30%, the daily move
    that pays the theta, and the entry and exit by side. Every number says whether it was measured, modelled or a scenario.
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path

import multiple_matrix

ROOT = Path(__file__).resolve().parents[3]
VERSION = "card_strategies_v1"
TIER_RANK = {"A": 0, "B": 1, "C": 2}


def _config(name: str) -> dict:
    here = Path(__file__).resolve()
    path = next((p / "config" / name for p in here.parents if (p / "config" / name).exists()), None)
    if path is None:
        raise FileNotFoundError(f"config\\{name} not found above {here.parent}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_settings() -> dict:
    settings = _config("card_strategies_v1.json")
    settings["iv_stress_low"] = float(_config("governed_constants_v1.json")["contract_economics"]["iv_stress"][0])
    settings["profit_level"] = float(max(_config("monetisation_clock_v1.json")["profit_levels"]))
    return settings


def _n(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _quote_tier(bid, ask, oi) -> dict:
    try:
        import sys
        sys.path.insert(0, str(ROOT))
        from domain.option_contract_liquidity import quote_tier
        return quote_tier(bid, ask, oi)
    except Exception as error:                                    # the tier is a label; never invent one
        return {"tier": None, "reason": f"TIER_UNAVAILABLE: {type(error).__name__}"}


def ladder_contract(c: dict) -> dict:
    """A saved-ladder contract with its raw greeks lifted beside the quote fields."""
    raw = c.get("raw_observation") or {}
    out = {k: c.get(k) for k in ("symbol", "strike", "expiry", "dte", "delta", "bid", "ask", "iv", "open_interest", "volume", "right")}
    if out.get("iv") is None:
        out["iv"] = raw.get("implied_vol")
    for k in ("gamma", "theta", "vega"):
        out[k] = raw.get(k, c.get(k))
    return out


def _exit_session(contract: dict, sessions: float) -> date | None:
    expiry, dte = contract.get("expiry"), _n(contract.get("dte"))
    if not expiry or dte is None:
        return None
    expiry_d = date.fromisoformat(str(expiry)[:10])
    return multiple_matrix.exit_date(expiry_d - timedelta(days=int(round(dte))), sessions)


def pick_alternative(side: str, ladder: list[dict], *, selected_symbol: str, sessions: float, settings: dict,
                     atm_iv: float | None = None) -> dict:
    """Strategy B's contract, or a named reason there is none. Never changes the selected contract."""
    if not ladder:
        return {"state": "NO_SAVED_LADDER_FOR_THIS_SIDE"}
    bands = settings["alternative_abs_delta"][side]
    low, high = bands["pick"]
    # R-D5 (ACK 28 Nov 2026): one owner of the quote filters. Usable quote, liquidity tier and runway come from the
    # triage assessment's own grading (triage_assessment._quote), which also honours the quote inventory's verdicts.
    import triage_assessment
    usable = []
    for raw in ladder:
        c = ladder_contract(raw)
        delta, expiry, dte = _n(c.get("delta")), c.get("expiry"), _n(c.get("dte"))
        if delta is None or not expiry or dte is None:
            continue
        expiry_d = date.fromisoformat(str(expiry)[:10])
        as_of = expiry_d - timedelta(days=int(round(dte)))
        graded = triage_assessment._quote(raw, "C" if side == "CALL" else "P", as_of, None, multiple_matrix.exit_date(as_of, sessions))
        if not graded or not graded["usable"] or graded["runway"] == "SHORT" or graded["bid"] > graded["ask"]:
            continue                                                # not usable, or it expires inside the hold
        c["_tier"], c["_tier_rank"] = graded["tier"], TIER_RANK.get(graded["tier"], 3)
        usable.append(c)

    # Replay findings, 28 Nov 2026 (26 Nov run): the governed liquidity tier comes first, and an IV is used to rank only on
    # a tier A or B quote; a wide quote's IV is not trusted.
    # Among wide (tier C) quotes the IV is not trusted, so the contract whose IV agrees most with the ticker's own 30-day
    # ATM IV is taken (26 Nov replay: DJT's nearest-delta tier C put carried 2.9x the ATM IV).
    atm = _n(atm_iv)

    def agreement(c):
        iv = _n(c["iv"])
        return abs(math.log(iv / atm)) if atm and atm > 0 and iv and iv > 0 else math.inf

    def best(lo: float, hi: float, exclude: str = "") -> dict | None:
        centre, per_expiry = (lo + hi) / 2, {}
        def near(c):
            return abs(abs(_n(c["delta"])) - centre)
        def within(c):
            return (c["_tier_rank"], agreement(c) if c["_tier_rank"] >= 2 else 0.0, near(c))
        for c in usable:
            if c["symbol"] == exclude or not (lo <= abs(_n(c["delta"])) <= hi):
                continue
            seen = per_expiry.get(c["expiry"])
            if seen is None or within(c) < within(seen):
                per_expiry[c["expiry"]] = c
        return min(per_expiry.values(), key=lambda c: (c["_tier_rank"], _n(c["iv"]) if c["_tier_rank"] <= 1 else agreement(c),
                                                       near(c), c["expiry"])) if per_expiry else None

    selected = str(selected_symbol or "").upper()
    pick = best(low, high)
    state = "PICKED"
    if pick is not None and pick["symbol"] == selected:
        pick = best(low, high, exclude=selected)
        state = "SAME_AS_SELECTED_NEXT_SHOWN" if pick else "ONLY_THE_SELECTED_CONTRACT_IN_BAND"
    out = {"state": state if (pick or state == "ONLY_THE_SELECTED_CONTRACT_IN_BAND") else "NONE_IN_BAND", "contract": pick,
           "pick_basis": (f"{side} abs delta {low:g}-{high:g} ({bands['pick_basis']}); of the expiries whose exit session falls before "
                          f"expiry: the best governed liquidity tier first (A, then B, then C), then the lowest IV at the band (the cheapest "
                          f"point on the curve); an IV from a quote wider than tier B is not used to rank: among those the contract whose IV "
                          f"agrees most with the ticker's 30-day ATM IV is taken, then the one nearest the band centre; band values are starting values, tested by H6")}
    if side == "PUT":
        otm = best(*bands["otm_line_only_until_wing_measured_cheap"])
        out["otm_put_line"] = ({"state": "LINE_ONLY_WING_COST_UNMEASURED", "contract": otm} if otm else {"state": "NONE_IN_BAND"})
    return out


# ---------------------------------------------------------------- the plan blocks
def _skew_text(side: str, name: dict) -> str:
    rr, label = _n(name.get("risk_reversal")), str(name.get("skew_label") or "")
    if rr is None:
        return "Skew not measured by the run for this name: the cost of the wing is unknown."
    basis = f"25-delta put IV {name.get('put_25d_iv')} against call IV {name.get('call_25d_iv')}, label {label or 'none'}, measured on 10-35 DTE, not this expiry"
    if side == "PUT":
        return (f"The put side carries {rr:+.1f} vol points over calls: you pay the hedgers' premium ({basis})." if rr > 0 else
                f"Puts are {abs(rr):.1f} vol points cheaper than calls: the put side is the cheap one ({basis}).")
    return (f"Calls are discounted by {rr:.1f} vol points against puts: the call side is the cheap one ({basis})." if rr > 0 else
            f"Calls carry {abs(rr):.1f} vol points over puts: the call side is the expensive one, as in a squeeze or takeover name ({basis}).")


def _term_text(side: str, name: dict) -> str:
    term, ratio = str(name.get("term_structure") or ""), name.get("term_ratio")
    if not term:
        return "Term structure not measured by the run for this name."
    if term == "BACKWARDATION":
        return (f"Backwardation (front over back, ratio {ratio}): the front month is the dearest; " +
                ("prefer the longer expiry, the fear is already priced in the front." if side == "PUT" else
                 "watch for the curve flattening back to contango, the relief signal for calls."))
    return f"{term.title()} (ratio {ratio}): near-term IV is not above the back."


def _trend_text(side: str, name: dict) -> str:
    trend, pct = str(name.get("iv_direction") or ""), name.get("iv_direction_pct")
    if not trend or trend == "UNAVAILABLE":
        return "5-day IV trend not measured by the run for this name."
    if trend == "RISING":
        return f"IV rising ({pct}% over 5 days): " + ("with the price falling it confirms the fear the put sells into." if side == "PUT" else
                                                        "with the price rising it is squeeze demand; with the price falling it is a headwind for a call.")
    return f"IV {trend.lower()} ({pct}% over 5 days)."


def _side_cost(side: str, name: dict, settings: dict) -> dict:
    return {"skew": _skew_text(side, name), "term": _term_text(side, name), "iv_trend": _trend_text(side, name),
            "iv_rank": name.get("iv_rank"), "iv_vs_realised": name.get("iv_vs_hv"),
            "wing_cost_percentile": settings["wing_cost_state_until_built"],
            "basis": "measured by the run (options_candidates_ranked.csv); read as a cost to the buyer, never as a direction"}


def _crush(name: dict, iv: float, settings: dict) -> tuple[float, str]:
    rank, realised, stress = _n(name.get("iv_rank")), _n(name.get("hv_30d")), settings["iv_stress_low"]
    above = settings["crush"]["iv_rank_above"]
    if rank is None:
        return iv * stress, f"IV rank not published for this name: the governed {stress:g}x of entry IV is shown"
    if rank <= above:
        return iv * stress, f"IV rank {rank:g} is not above {above:g}: the governed {stress:g}x of entry IV"
    if realised is None:
        return iv * stress, (f"IV rank {rank:g} is above {above:g}, but realised volatility not on the files and the 1-year median IV is "
                             f"not published by the run: the governed {stress:g}x of entry IV is shown instead")
    target = min(iv, realised)
    return target, (f"IV rank {rank:g} is above {above:g}: IV falls to realised volatility (hv_30d {realised:.4f}), never above the entry IV "
                    f"{iv:.4f}; the 1-year median IV is not published by the run, so realised is used alone")


def _plan(role: str, priced: dict, greeks: dict, name: dict, sheet: dict, side: str, settings: dict) -> dict:
    p = priced.get("pricing")
    block = {"role": role, "symbol": priced.get("symbol"), "dte": priced.get("dte"), "delta": priced.get("delta"),
             "bid": priced.get("bid"), "ask": priced.get("ask"), "iv": priced.get("iv"), "iv_basis": priced.get("iv_basis"),
             "cost": priced.get("cost"), "flags": list(priced.get("flags") or []),
             "open_interest": greeks.get("open_interest"), "volume": greeks.get("volume")}
    tier = _quote_tier(block["bid"], block["ask"], block["open_interest"])
    block["liquidity_tier"] = tier.get("tier")
    block["liquidity_reason"] = tier.get("code")
    iv, atm = _n(priced.get("iv")), _n(name.get("atm_iv_30d"))
    block["iv_vs_ticker_atm"] = round(iv / atm, 3) if iv is not None and atm else None      # shown, never a threshold
    block["iv_trust"] = ("IV_FROM_A_TIER_A_OR_B_QUOTE" if block["liquidity_tier"] in ("A", "B") else
                         "IV_FROM_A_TIER_C_QUOTE" if block["liquidity_tier"] == "C" else "IV_QUOTE_TIER_UNKNOWN")
    block["side_cost"] = _side_cost(side, name, settings)
    if not p:
        block.update({"payoff": None, "crush_test": "NOT_PRICED", "crush_test_threshold": settings["profit_level"],
                      "breakeven_daily_move": None, "implied_daily_move": None,
                      "entry": _entry(side, sheet, name), "exit": _exit(side, name, sheet)})
        return block
    block["strike"], block["expiry"] = p["strike"], p["expiry"].isoformat()
    iv, paid = priced["iv"], p["paid"]
    crush_iv, crush_basis = _crush(name, iv, settings)
    left = multiple_matrix.years_left(p["expiry"], multiple_matrix.exit_date(p["as_of"], name["sessions_q50"]))
    value = multiple_matrix.model_value(name["target"], p["strike"], left, name.get("rate") or 0.0, name.get("dividend_yield") or 0.0,
                                        crush_iv, p["kind"], p["underlying"])
    crush_sale = multiple_matrix.exit_proceeds(value, p["bid"], p["ask"])
    block["payoff"] = {
        "iv_held": {"sale": priced.get("sale_at_target"), "multiple": priced.get("multiple_at_target")},
        "iv_0_8x": {"sale": priced.get("sale_at_target_iv_down"),
                    "multiple": round(priced["sale_at_target_iv_down"] / paid, 2) if priced.get("sale_at_target_iv_down") is not None else None},
        "crush": {"iv": round(crush_iv, 6), "basis": crush_basis, "sale": round(crush_sale, 2), "multiple": round(crush_sale / paid, 2)},
        "basis": f"model: the shared engine at the target {name['target']:g} after {name['sessions_q50']:g} sessions; bought at the ask plus the "
                 "opening fee, sold at the model value less half the spread and the closing fee; a scenario, not a forecast"}
    block["crush_test_threshold"] = settings["profit_level"]
    block["crush_test"] = "PASS" if crush_sale / paid - 1 >= settings["profit_level"] else "FAIL"
    theta, gamma, spot = _n(greeks.get("theta")), _n(greeks.get("gamma")), _n(name.get("spot"))
    block["breakeven_daily_move"] = round(math.sqrt(2 * abs(theta) / gamma), 6) if theta is not None and gamma and gamma > 0 else None
    block["implied_daily_move"] = round(spot * iv / math.sqrt(252), 6) if spot else None
    block["breakeven_basis"] = ("sqrt(2 x abs(theta) / gamma) from the saved greeks: the daily stock move that pays one day of theta, beside the "
                                "move the market implies per day (spot x IV / sqrt 252)" if block["breakeven_daily_move"] is not None
                                else "theta or gamma not saved for this contract: not computed")
    block["entry"], block["exit"] = _entry(side, sheet, name), _exit(side, name, sheet)
    return block


def _entry(side: str, sheet: dict, name: dict) -> dict:
    preference = ("Prefer an up day or an IV dip: a bearish view entered on a bounce buys cheaper vol." if side == "PUT" else
                  "Prefer the session after a fear event clears, or the curve turning back to contango.")
    return {"wording": sheet.get("entry_wording") or "no trigger on the files", "stop": sheet.get("stop_wording") or "no stop on the files",
            "timing_preference": preference + " A preference, never a rule.", "iv_trend_now": name.get("iv_direction") or "not measured"}


def _exit(side: str, name: dict, sheet: dict) -> dict:
    wall = _n(name.get("wall_level"))
    if side == "CALL":
        rule = (f"Sell into the {name.get('wall_label') or 'call wall'} {wall:g}, not through it; " if wall is not None else
                "Call wall not on the files: read it on the live chain; ") + f"or at the target {name['target']:g}."
    else:
        rule = (f"Sell into an IV spike, when IV reaches the top of its own range (IV rank now {name.get('iv_rank')}), even before the "
                f"target {name['target']:g}.")
    return {"rule": rule, "profit_level": "the governed monetisation profit level, or the target, whichever comes first",
            "stop_line": sheet.get("stop_line")}


def _money(value) -> str:
    return "-" if value is None else f"{value:.2f}"


def markdown(strategies: dict) -> list[str]:
    """The two plans as page lines under a name (trade_prep_<session>.md)."""
    if not strategies or strategies.get("state", "").startswith("NOT_BUILT"):
        return ["", f"**Trade plans:** not built ({(strategies or {}).get('state', 'no inputs')})."]
    out = ["", "**Trade plans** (display only; you choose A, B or neither. Saved quotes: re-price on the live chain before a ticket.)", ""]
    if strategies.get("reads"):
        shown = []
        for r in strategies["reads"]:
            if r.get("id") == "R4_TARGET_ODDS" and r.get("state") == "SHOWN":
                shown.append(f"R4 target odds {r.get('odds_of_reaching_pct')}% ({r.get('sd_moves')} SD)")
            elif r.get("state") in ("FIRES", "PARTIAL", "EXPLAINED_BY_SCHEDULED_EVENT"):
                shown.append(f"{r['id']} {r['state']}")
        out.append("- Reads (display only): " + ("; ".join(shown) or "none firing"))
    if strategies.get("warning"):
        out.append(f"- **Warning:** {strategies['warning']}")
    for key, title in (("selected", "A. The selected contract"), ("alternative", "B. The OTM or ATM alternative")):
        b = strategies.get(key) or {}
        if not b.get("symbol"):
            out.append(f"- {title}: {b.get('state', 'not available')}")
            continue
        pay = b.get("payoff") or {}
        head = f"- {title}: {b['symbol']}, delta {_money(b.get('delta'))}, {_money(b.get('dte'))} DTE, cost {_money(b.get('cost'))}, tier {b.get('liquidity_tier') or '-'}"
        head += (f", IV {_money(b.get('iv'))}" + (f" ({b['iv_vs_ticker_atm']}x the ticker's 30-day ATM IV)" if b.get("iv_vs_ticker_atm") is not None else "")
                 + f" [{b.get('iv_trust')}]")
        if key == "alternative":
            head += f" ({b.get('state')})"
        out.append(head)
        if pay:
            out.append(f"  - At the target: IV held {_money(pay['iv_held']['sale'])} ({_money(pay['iv_held']['multiple'])}x); IV x0.8 "
                       f"{_money(pay['iv_0_8x']['sale'])}; crush {_money(pay['crush']['sale'])} ({_money(pay['crush']['multiple'])}x). "
                       f"Crush test {b['crush_test']} against +{b['crush_test_threshold'] * 100:.0f}%. {pay['crush']['basis']}.")
        if b.get("breakeven_daily_move") is not None:
            out.append(f"  - Needs {_money(b['breakeven_daily_move'])} a day to pay its theta; the market implies {_money(b.get('implied_daily_move'))} a day.")
        cost = b.get("side_cost") or {}
        out.append(f"  - Cost of the side: {cost.get('skew')} {cost.get('term')} {cost.get('iv_trend')} Wing cost against its own history: {cost.get('wing_cost_percentile')}.")
        out.append(f"  - Entry: {b['entry']['wording']}; stop: {b['entry']['stop']}. {b['entry']['timing_preference']}")
        out.append(f"  - Exit: {b['exit']['rule']}")
        if key == "alternative":
            vs = b.get("versus_selected") or {}
            if vs:
                out.append(f"  - Against A: multiple at target {_money(vs.get('multiple_at_target'))}x against {_money(vs.get('selected_multiple_at_target'))}x; "
                           f"theta per premium dollar {vs.get('theta_per_premium_dollar')} against {vs.get('selected_theta_per_premium_dollar')}.")
            if b.get("moneyness_at_target"):
                out.append(f"  - At the target: {b['moneyness_at_target']}.")
            out.append(f"  - Why this contract: {b.get('pick_basis')}.")
    line = strategies.get("otm_put_line")
    if line:
        out.append(f"- OTM put line: {line.get('symbol', '-')} ({line['state']}): {line['note']}.")
    return out


def build_strategies(sheet: dict, name: dict, *, priced_fn, tp_settings: dict, matrix_settings: dict, settings: dict | None = None) -> dict:
    """Strategy A and B for one prepared sheet. `priced_fn` is trade_prep._priced (the one pricing owner)."""
    settings = settings or load_settings()
    side = sheet["side"]
    out = {"version": VERSION, "authority": settings["authority"]}
    if side not in ("CALL", "PUT") or name.get("target") is None or name.get("sessions_q50") is None or name.get("spot") is None:
        out["state"] = "NOT_BUILT_" + sheet.get("state", "MISSING_INPUT")
        return out
    ladder = list((name.get("inventory") or {}).get(side) or [])
    greeks_of = {ladder_contract(c)["symbol"]: ladder_contract(c) for c in ladder}
    selected = next((c for c in sheet["contracts"] if "TRIAGE" in c["roles"]), None) or next((c for c in sheet["contracts"] if "LAB" in c["roles"]), None)
    if selected is None:                    # the triage's (else the Lab's) contract is not in the tested list: price it from the saved ladder
        wanted = str(name.get("triage_contract") or name.get("lab_contract") or "").upper()
        if wanted in greeks_of:
            selected = priced_fn(greeks_of[wanted], name, tp_settings, matrix_settings)
    if selected is None:
        out["selected"] = {"role": "SELECTED", "state": "NO_SELECTED_CONTRACT_ON_THE_FILES"}
    else:
        out["selected"] = _plan("SELECTED", selected, greeks_of.get(selected["symbol"], {}), name, sheet, side, settings)
    alt = pick_alternative(side, ladder, selected_symbol=(selected or {}).get("symbol", ""), sessions=name["sessions_q50"], settings=settings,
                           atm_iv=name.get("atm_iv_30d"))
    if alt.get("contract"):
        c = alt["contract"]
        block = _plan("ALTERNATIVE", priced_fn(c, name, tp_settings, matrix_settings), c, name, sheet, side, settings)
        block.update({"state": alt["state"], "pick_basis": alt["pick_basis"]})
        a = out.get("selected") or {}
        if a.get("cost") and block.get("cost"):
            def theta_per_dollar(greeks: dict, cost: float):
                theta = _n(greeks.get("theta"))
                return round(abs(theta) / cost, 4) if theta is not None else None
            block["versus_selected"] = {
                "theta_per_premium_dollar": theta_per_dollar(c, block["cost"]),
                "selected_theta_per_premium_dollar": theta_per_dollar(greeks_of.get(a.get("symbol"), {}), a["cost"]),
                "delta": block.get("delta"), "selected_delta": a.get("delta"),
                "multiple_at_target": (block.get("payoff") or {}).get("iv_held", {}).get("multiple"),
                "selected_multiple_at_target": (a.get("payoff") or {}).get("iv_held", {}).get("multiple")}
        strike = _n(c.get("strike"))
        if strike:
            gap = (name["target"] - strike) / strike * (1 if side == "CALL" else -1)
            block["moneyness_at_target"] = (f"strike {strike:g} is {'in' if gap > 0 else 'out of'} the money at the target "
                                            f"{name['target']:g} by {abs(gap) * 100:.1f}%; the liquidity tier at the target is not predicted (H5 untested)")
        out["alternative"] = block
    else:
        out["alternative"] = {"role": "ALTERNATIVE", "state": alt["state"], "pick_basis": alt.get("pick_basis", "")}
    # Contradiction reads (ACK 28 Nov 2026, R-D1): shown with the plans; a pinned read warns them and changes no number.
    reads = list(name.get("reads") or [])
    if reads:
        out["reads"] = reads
        pinned = next((r for r in reads if r.get("id") == "R1_PINNED_PRICE" and r.get("state") in ("FIRES", "PARTIAL")), None)
        if pinned:
            pin = pinned.get("pin_level")
            out["warning"] = (f"R1 pinned price {pinned['state']}: the target {name['target']:g} is beyond a suspected pin at "
                              f"{pin:g}" if pin is not None else f"R1 pinned price {pinned['state']}: the target {name['target']:g} is beyond a suspected pin"
                              ) + "; the payoff at the target is not meaningful while the pin holds. Check for a deal before trading."
    if side == "PUT":
        line = alt.get("otm_put_line") or {"state": "NO_SAVED_LADDER_FOR_THIS_SIDE"}
        out["otm_put_line"] = {"state": line["state"], **({"symbol": line["contract"]["symbol"], "delta": line["contract"]["delta"],
                                                           "iv": line["contract"]["iv"], "ask": line["contract"]["ask"]} if line.get("contract") else {}),
                               "note": "an OTM put is offered only once its wing measures cheap against its own history; until then a line, never the pick"}
    return out
