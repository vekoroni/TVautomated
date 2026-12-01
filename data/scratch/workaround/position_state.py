#!/usr/bin/env python3
"""Position state: one owner of what is held, what rests at the broker and what needs a decision (WP01, v1, 1 Dec 2026).

ACK approved 1 Dec 2026 (WP01 revision 1). Design: Enhancements/fix_inbox_audit_20261201/
WP01_POSITION_PROTECTION_ROOT_CAUSE_AND_DESIGN_20261201.md. Rules: config/position_exit_rules_v1.json.

Why: fills and working orders lived only at the broker. The ticket list read fills typed into the cards (6 of 114 cards,
0 resting exits), so unprotected positions were invisible and fired exits were re-advised from scratch every run.

What it does (advisory only: it places, changes and cancels nothing, and calls no broker or provider):
  - reads a broker snapshot the monitor saved (Tastytrade positions, working orders, recent fills), the cards, the
    monitor's market read (underlying last/low/high/close, option quotes, fire evidence) and the previous state
  - gives every held contract one state: STOP_CROSSED (a decision, never an automatic sell), EXITING, NO_RESTING_EXIT,
    EXIT_PRICE_DIFFERS, HELD_AFTER_CROSS, MANAGED, PROTECTED, OFF_CARD; a position gone since the last run is CLOSED
  - keeps the date a stop was first crossed and counts the sessions without a decision
  - writes the decision pack (hold / hedge with the counter contract / roll / reduce / careful exit), each priced
  - logs every new cross for learning; outcomes fill in from later option closes

Run by the monitors in their sandbox (or by hand, repo root):
    python data/scratch/workaround/position_state.py --broker <broker.json> --market <market.json> --session 2026-12-01
Writes data/scratch/workaround/monitor/position_state.json and appends monitor/stop_cross_log.csv.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

VERSION = "position_state_v1"
WORK = Path("data") / "scratch" / "workaround"
CONFIG_NAME = "position_exit_rules_v1.json"
OCC = re.compile(r"([A-Z]{1,6})\s*(\d{6}[CP]\d{8})")
CODE = re.compile(r"\d{6}[CP]\d{8}")
LOG_BASE = ["contract", "ticker", "crossed_at", "rule", "evidence", "quantity", "avg_cost", "bid_at_cross", "ask_at_cross",
            "counter", "ctr_bid_at_cross", "ctr_ask_at_cross", "decision", "decided_at"]


# ---------------------------------------------------------------- config and small helpers
def _config_path() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "config" / CONFIG_NAME
        if candidate.exists():
            return candidate
    raise FileNotFoundError(CONFIG_NAME)


def load_rules(path: Path | None = None) -> dict:
    return json.loads(Path(path or _config_path()).read_text(encoding="utf-8-sig"))


def _num(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def norm(symbol) -> str:
    found = OCC.search(str(symbol or "").replace(" ", ""))
    return found.group(1) + found.group(2) if found else ""


def _price_today(value, today: date):
    """The price in force today: a number, or dated steps [[date | "entry", price], ...] (the latest step on or before today)."""
    if _num(value) is not None:
        return _num(value)
    if isinstance(value, dict):                                       # {"2026-12-01": 0.86, ...} (VFC sheet card, 1 Dec)
        value = [[k, v] for k, v in value.items()]
    if not isinstance(value, list):
        return None
    in_force, first = None, None
    for step in value:
        if not isinstance(step, (list, tuple)) or len(step) < 2 or _num(step[1]) is None:
            continue
        first = _num(step[1]) if first is None else first
        try:
            day = date.fromisoformat(str(step[0])[:10])
        except ValueError:
            continue
        if day <= today:
            in_force = _num(step[1])
    return in_force if in_force is not None else first


def _et(moment: datetime) -> datetime:
    """US Eastern time for a UTC moment (DST from the second Sunday of March to the first Sunday of November)."""
    year = moment.year
    march = datetime(year, 3, 8, 7, tzinfo=timezone.utc)
    start = march + timedelta(days=(6 - march.weekday()) % 7)
    november = datetime(year, 11, 1, 6, tzinfo=timezone.utc)
    end = november + timedelta(days=(6 - november.weekday()) % 7)
    return moment + timedelta(hours=-4 if start <= moment < end else -5)


def in_blackout(now_utc: datetime, rules: dict) -> bool:
    start, stop = rules["careful_exit"]["blackout_et"]
    hhmm = _et(now_utc).strftime("%H:%M")
    return start <= hhmm < stop


def careful_exit_price(quote: dict, step: int, rules: dict) -> float | None:
    bid, ask = _num((quote or {}).get("bid")), _num((quote or {}).get("ask"))
    if bid is None or ask is None or ask < bid:
        return None
    steps = rules["careful_exit"]["steps"]
    name = steps[min(max(step, 0), len(steps) - 1)]
    mid = (bid + ask) / 2
    price = {"mid": mid, "mid_minus_half_spread": mid - (ask - bid) / 4, "bid": bid}[name]
    return round(max(price, bid), 2)                                   # the floor is the bid, never below it


# ---------------------------------------------------------------- cards
def _card_contracts(card: dict) -> dict[str, str]:
    """Every contract a card names, with its role: PRIMARY, BRANCH, ALTERNATIVE, COUNTER."""
    ticker = str(card.get("ticker") or "").upper()
    roles: dict[str, str] = {}
    for key in ("contract_taken", "contract", "planned_contract", "contract_planned"):
        c = norm(card.get(key))
        if c:
            roles.setdefault(c, "PRIMARY")
            break
    for branch in card.get("branches") or []:
        if isinstance(branch, dict):
            for code in CODE.findall(str(branch.get("contract") or "")):
                roles.setdefault(ticker + code, "BRANCH")
    for key in ("contract_alternative", "contract_counter"):
        for code in CODE.findall(str(card.get(key) or "").replace(" ", "")):
            roles.setdefault(ticker + code, "ALTERNATIVE" if key == "contract_alternative" else "COUNTER")
    return roles


def _exit_price(card: dict, contract: str, role: str, today: date):
    exits = card.get("contract_exits") if isinstance(card.get("contract_exits"), dict) else {}
    if isinstance(exits.get(contract), dict):
        return _price_today(exits[contract].get("target_option_price"), today)
    if role == "PRIMARY":
        plan = card.get("one_contract_exit") if isinstance(card.get("one_contract_exit"), dict) else {}
        price = _price_today(plan.get("target_option_price"), today)
        if price is not None:
            return price
    ticker = str(card.get("ticker") or "").upper()
    for branch in card.get("branches") or []:
        if isinstance(branch, dict) and contract[len(ticker):] in CODE.findall(str(branch.get("contract") or "")):
            price = _price_today(branch.get("gtc"), today)
            if price is not None:
                return price
    return None


def _exit_text(card: dict, contract: str, role: str) -> str:
    """The card's exit written as words (e.g. 'GTC 2.80 to 2026-11-20; 2.70 on 2026-11-23/24 ...'), carried as written."""
    exits = card.get("contract_exits") if isinstance(card.get("contract_exits"), dict) else {}
    value = exits.get(contract, {}).get("target_option_price") if isinstance(exits.get(contract), dict) else None
    if value is None and role == "PRIMARY" and isinstance(card.get("one_contract_exit"), dict):
        value = card["one_contract_exit"].get("target_option_price")
    if value is None:
        ticker = str(card.get("ticker") or "").upper()
        for branch in card.get("branches") or []:
            if isinstance(branch, dict) and contract[len(ticker):] in CODE.findall(str(branch.get("contract") or "")):
                value = branch.get("gtc")
    return value.strip() if isinstance(value, str) and value.strip() and _num(value) is None else ""


def _stop_for(card: dict, contract: str, role: str, side: str) -> tuple[float | None, str]:
    """The stop that belongs to this contract's side: the card's stop for the primary (and a same-side alternative), the
    branch's own stop for a branch. The primary side's stop is never applied to the other side (GRAB replay, 1 Dec)."""
    ticker = str(card.get("ticker") or "").upper()
    for branch in card.get("branches") or []:
        if isinstance(branch, dict) and contract[len(ticker):] in CODE.findall(str(branch.get("contract") or "")):
            if branch.get("stop") is not None:
                return _stop({"stop": branch.get("stop"), "stop_basis": branch.get("stop_basis")}, side)
            if role == "BRANCH":
                return None, ""
    primary = next((c for c, r in _card_contracts(card).items() if r == "PRIMARY"), "")
    primary_side = primary[len(ticker) + 6] if primary else side
    if role in ("PRIMARY", "ALTERNATIVE") and primary_side == side:
        return _stop(card, side)
    return None, ""


def _stop(card: dict, side: str) -> tuple[float | None, str]:
    """(level, basis) from the card's stop: a number, or text with below / < (call) or above / > (put).
    A stop written '15:50 ET ...' or 'close ...' is close-based (the legacy close rule); otherwise the config default."""
    raw = card.get("stop")
    basis = str(card.get("stop_basis") or "").lower()
    if _num(raw) is not None:
        return _num(raw), "close" if basis == "close" else "intraday"
    if not isinstance(raw, str):
        return None, ""
    word = r"(?:below|<)" if side == "C" else r"(?:above|>)"
    found = re.search(word + r"\s*\$?(\d+(?:\.\d+)?)", raw, re.I)
    if not found:
        return None, ""
    text_basis = "close" if re.search(r"\bclose\b|15:50", raw[:found.start()], re.I) else "intraday"
    return float(found.group(1)), ("close" if basis == "close" else text_basis if not basis else "intraday")


def _crossed(level: float | None, basis: str, side: str, und: dict) -> bool:
    if level is None or not und:
        return False
    if basis == "close":
        value = _num(und.get("close"))
    else:
        value = _num(und.get("low" if side == "C" else "high"))
        value = _num(und.get("last")) if value is None else value
    if value is None:
        return False
    return value < level if side == "C" else value > level


def _time_stop_passed(card: dict, today: date) -> bool:
    found = re.search(r"(\d{4}-\d{2}-\d{2})", str(card.get("time_stop") or ""))
    return bool(found) and date.fromisoformat(found.group(1)) < today


# ---------------------------------------------------------------- broker
def _positions(broker: dict) -> dict[str, dict]:
    held = {}
    for p in broker.get("positions") or []:
        c = norm(p.get("symbol"))
        qty = _num(p.get("quantity"))
        if not c or not qty or str(p.get("quantity-direction") or "Long") != "Long":
            continue
        held[c] = {"quantity": int(qty), "avg_cost": _num(p.get("average-open-price")), "mark": _num(p.get("mark-price"))}
    return held


def _working_sells(broker: dict, stop_types=("Stop", "Stop Limit")) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    """(target sells, resting stops) per contract. A stop or stop-limit leg (e.g. the stop side of an OCO) is a resting
    stop, never the target sell, and its quantity is not counted as covering the position (AM OCO, 1 Dec 2026)."""
    sells: dict[str, list[dict]] = {}
    stops: dict[str, list[dict]] = {}
    for order in broker.get("orders") or []:
        if str(order.get("status") or "") not in ("Live", "Received", "Routed", "Contingent", "In Flight"):
            continue
        is_stop = str(order.get("order-type") or "Limit") in stop_types
        for leg in order.get("legs") or []:
            if "Sell to Close" not in str(leg.get("action") or ""):
                continue
            c = norm(leg.get("symbol"))
            qty = _num(leg.get("remaining-quantity")) or _num(leg.get("quantity")) or 0
            item = {"id": order.get("id"), "price": _num(order.get("price")), "quantity": int(qty),
                    "tif": str(order.get("time-in-force") or ""), "type": str(order.get("order-type") or "Limit")}
            if is_stop:
                item["trigger"] = _num(order.get("stop-trigger"))
            (stops if is_stop else sells).setdefault(c, []).append(item)
    return sells, stops


def _counter_for(card: dict, contract: str) -> str:
    """The hedge for a held contract: the card's contract_counter when it is on the other side, else the card's own
    contract on the other side (primary first). A counter that is also a branch is still the counter (POET, 1 Dec 2026)."""
    ticker = str(card.get("ticker") or "").upper()
    side = contract[len(ticker) + 6] if len(contract) > len(ticker) + 6 else ""
    named = norm(card.get("contract_counter"))
    if named and named != contract and named[len(ticker) + 6:len(ticker) + 7] != side:
        return named
    roles = _card_contracts(card)
    opposite = [c for c, r in roles.items() if c != contract and c[len(ticker) + 6:len(ticker) + 7] not in ("", side)]
    opposite.sort(key=lambda c: {"PRIMARY": 0, "COUNTER": 1, "BRANCH": 2, "ALTERNATIVE": 3}.get(roles[c], 9))
    return opposite[0] if opposite else ""


def _sessions_between(start: str, end: date, rules: dict) -> int:
    """Market sessions from start to end, both included (weekdays less the configured NYSE holidays)."""
    try:
        first = date.fromisoformat(str(start)[:10])
    except ValueError:
        return 1
    holidays = set(rules.get("market_holidays") or [])
    days = [first + timedelta(days=i) for i in range((end - first).days + 1)]
    return max(1, sum(1 for d in days if d.weekday() < 5 and d.isoformat() not in holidays))


def _last_sell_fill(broker: dict, contract: str) -> float | None:
    best = None
    for fill in broker.get("fills") or []:
        if norm(fill.get("symbol")) == contract and "Sell" in str(fill.get("action") or ""):
            if best is None or str(fill.get("filled-at") or "") > best[0]:
                best = (str(fill.get("filled-at") or ""), _num(fill.get("fill-price")))
    return best[1] if best else None


# ---------------------------------------------------------------- the state machine
def build_state(broker: dict, cards: list[dict], previous: dict | None, market: dict, session: date, now_utc: datetime,
                rules: dict, *, fires: list[dict] | None = None, decisions: list[dict] | None = None) -> dict:
    s = session.isoformat()
    prev_rows = {r["contract"]: r for r in (previous or {}).get("positions", []) if r.get("state") != "CLOSED"}
    index: dict[str, tuple[dict, str]] = {}
    for card in cards:
        for contract, role in _card_contracts(card).items():
            index.setdefault(contract, (card, role))
    unds = (market or {}).get("underlyings") or {}
    quotes = (market or {}).get("quotes") or {}
    working, resting_stops = _working_sells(broker, tuple(rules.get("stop_order_types") or ("Stop", "Stop Limit")))
    tol = float(rules["exit_price_tolerance"])
    blackout = in_blackout(now_utc, rules)
    fired = {}
    for f in fires or []:
        if str(f.get("applies") or "HOLD").upper() == "ENTRY":
            continue                                                   # an entry-only condition never raises a cross
        c = norm(f.get("contract"))
        if c and (c not in fired or str(f.get("at")) < str(fired[c].get("at"))):
            fired[c] = f
    rows = []
    for contract, pos in _positions(broker).items():
        prev = prev_rows.get(contract, {})
        ticker = OCC.search(contract).group(1)
        side = contract[len(ticker) + 6]
        row = {"contract": contract, "ticker": ticker, "quantity": pos["quantity"], "avg_cost": pos["avg_cost"],
               "mark": pos["mark"], "flags": [], "push": False, "ticket": "", "careful_exit": "",
               "quote": quotes.get(contract) or {}, "session": s}
        if contract not in prev_rows and previous is not None:
            row["flags"].append("NEW_FILL")
        if contract not in index:
            row.update(state="OFF_CARD", ticket=f"{contract} x{pos['quantity']} is held with no live card: card it or leave it listed")
            rows.append(row)
            continue
        card, role = index[contract]
        row["role"] = role
        exit_mode = str(card.get("exit_mode") or rules["default_exit_mode"]).upper()
        target = _exit_price(card, contract, role, session)
        target_text = "" if target is not None else _exit_text(card, contract, role)
        size = int(_num(card.get("size")) or 0) or None
        if size and size != pos["quantity"] and not str(card.get("scaling_note") or "").strip():
            row["flags"].append("QTY_DIFFERS")
        if target_text:
            row["flags"].append("EXIT_PRICE_IS_TEXT")
        elif target is None and role in ("ALTERNATIVE", "COUNTER", "BRANCH"):
            row["flags"].append("ALT_CONTRACT_NO_EXIT")
        counter = _counter_for(card, contract)
        row.update(exit_mode=exit_mode, card_target=target, counter=counter, counter_quote=quotes.get(counter) or {})
        if resting_stops.get(contract):
            row["resting_stop"] = resting_stops[contract][0]

        # -- crossing: carried from the last run, re-raised past a decision's review level, or new this run
        crossed_at = prev.get("crossed_at") or ""
        rule, evidence = prev.get("fired_rule") or "", prev.get("fire_evidence") or ""
        sessions = list(prev.get("cross_sessions") or [])
        decision = None
        level, basis = _stop_for(card, contract, role, side)
        und = unds.get(ticker) or {}
        if previous is not None and contract not in prev_rows:       # the fill session: the day's extremes may predate the fill
            und = {"close": und.get("close")} if und.get("close") is not None else {}
            basis = "close"
        review = _num(prev.get("review_level"))
        if crossed_at and prev.get("state") in ("HELD_AFTER_CROSS",) and review is not None:
            if _crossed(review, "intraday", side, und):
                crossed_at, rule, evidence, sessions = s, "REVIEW_LEVEL", f"review level {review:.2f} crossed", []
        if not crossed_at:
            if contract in fired:
                f = fired[contract]
                crossed_at, rule = str(f.get("at") or s)[:10], str(f.get("rule") or "MONITOR_FIRE")
                evidence = f"{f.get('evidence', '')} ({f.get('confidence', 'confidence not given')})".strip()
            elif _crossed(level, basis, side, und):
                crossed_at, rule = s, "STOP"
                evidence = f"stop {level:.2f} ({basis}) crossed: " + ", ".join(f"{k} {und[k]}" for k in ("last", "low", "high", "close") if k in und)
            elif _time_stop_passed(card, session):
                crossed_at, rule, evidence = s, "TIME_STOP", f"time stop {card.get('time_stop')} passed"
        if crossed_at:
            for d in sorted(decisions or [], key=lambda d: str(d.get("decided_at"))):
                if norm(d.get("contract")) == contract and str(d.get("decided_at") or "")[:10] >= crossed_at:
                    decision = d
            if decision is None and s not in sessions:
                sessions.append(s)
            row.update(crossed_at=crossed_at, fired_rule=rule, fire_evidence=evidence, cross_sessions=sessions,
                       sessions_unactioned=_sessions_between(crossed_at, session, rules))

        quote = row["quote"]
        step = int(prev.get("exit_step", -1)) + 1 if prev.get("state") in ("STOP_CROSSED", "EXITING") else 0
        price = careful_exit_price(quote, step, rules)
        if price is not None:
            row["exit_step"] = step
            row["careful_exit"] = (f"SELL {pos['quantity']} {contract} LIMIT {price:.2f} {rules['careful_exit']['time_in_force']} "
                                   f"(never below the bid {float(quote['bid']):.2f})"
                                   + (f"; now in the {'-'.join(rules['careful_exit']['blackout_et'])} ET blackout: wait until "
                                      f"{rules['careful_exit']['blackout_et'][1]} ET unless ACK overrides" if blackout else ""))

        sells = working.get(contract, [])
        if crossed_at and decision is None:
            row["state"] = "STOP_CROSSED"
            row["ticket"] = _decision_pack(row, card, rules)
        elif crossed_at and str(decision.get("decision")).upper() == "EXIT":
            row.update(state="EXITING", decision=decision.get("decision"), decided_at=decision.get("decided_at"),
                       ticket="EXIT decided: " + (row["careful_exit"] or "careful exit (quote not read this run)"))
        elif crossed_at:
            row.update(state="HELD_AFTER_CROSS", decision=str(decision.get("decision")).upper(), decided_at=decision.get("decided_at"),
                       decision_reason=decision.get("reason"), review_level=_num(decision.get("review_level")),
                       ticket=f"{str(decision.get('decision')).upper()} decided {decision.get('decided_at')}: {decision.get('reason', '')}"
                              + (f"; raised again if {('below' if side == 'C' else 'above')} {float(decision['review_level']):.2f}"
                                 if _num(decision.get("review_level")) is not None else ""))
        elif exit_mode == "MANAGED":
            row.update(state="MANAGED", ticket="managed: no resting sell by design"
                       + (f"; card exit {target:.2f}" if target is not None else ""))
        elif not sells:
            row["state"] = "NO_RESTING_EXIT"
            row["ticket"] = (f"REST GTC SELL {pos['quantity']} {contract} LIMIT {target:.2f} GTC now" if target is not None else
                             f"REST GTC SELL {pos['quantity']} {contract} at the card's price: {target_text[:200]}" if target_text else
                             f"REST GTC SELL {pos['quantity']} {contract}: exit price not on the card for this contract; "
                             "map the card's stock target to it (label Medium)")
        else:
            off = [o for o in sells if target is not None and o["price"] is not None and abs(o["price"] - target) > tol]
            covered = sum(o["quantity"] for o in sells)
            if covered < pos["quantity"]:
                row["flags"].append("QTY_DIFFERS")
            if off:
                o = off[0]
                row.update(state="EXIT_PRICE_DIFFERS",
                           ticket=f"REPLACE order {o['id']} {o['price']:.2f} -> {target:.2f} (card exit in force {s})")
            else:
                row.update(state="PROTECTED", ticket=f"resting {sells[0]['tif']} sell at {sells[0]['price']}")
        row["push"] = row["state"] in rules["push_states"] or (row["state"] not in rules["quiet_states"] and bool(row["flags"]))
        if row["state"] == "PROTECTED":
            row["push"] = bool([f for f in row["flags"] if f != "NEW_FILL"])
        rows.append(row)

    for contract, prev in prev_rows.items():                          # held at the last run, gone now
        if contract in {r["contract"] for r in rows}:
            continue
        rows.append({"contract": contract, "ticker": prev.get("ticker"), "state": "CLOSED", "quantity": prev.get("quantity"),
                     "avg_cost": prev.get("avg_cost"), "last_mark": prev.get("mark"), "exit_fill": _last_sell_fill(broker, contract),
                     "crossed_at": prev.get("crossed_at", ""), "flags": [], "push": True, "session": s,
                     "ticket": f"closed since the last run" + (f" at {_last_sell_fill(broker, contract):.2f}" if _last_sell_fill(broker, contract) is not None else "")})

    order = {name: i for i, name in enumerate(rules["state_order"])}
    rows.sort(key=lambda r: (order.get(r["state"], 99), -len(r["flags"]), r["contract"]))
    return {"version": VERSION, "rules": rules.get("version"), "session": s, "built_at_utc": now_utc.isoformat(),
            "broker_read_at_utc": broker.get("read_at_utc"), "positions": rows}


def _decision_pack(row: dict, card: dict, rules: dict) -> str:
    q, cq = row.get("quote") or {}, row.get("counter_quote") or {}
    qty, contract = row["quantity"], row["contract"]
    bid, ask = _num(q.get("bid")), _num(q.get("ask"))
    lines = [f"STOP CROSSED - DECISION NEEDED: {contract} x{qty}, {row.get('fired_rule')} on {row.get('crossed_at')}, "
             f"{row.get('sessions_unactioned', 1)} session(s) without a decision. {row.get('fire_evidence', '')}".strip(),
             f"- HOLD: state a reason and a review level; the option is {bid if bid is not None else 'not quoted'} bid now",
             ("- HEDGE: buy the card's counter " + (f"{row['counter']} at the ask {float(cq['ask']):.2f}" if _num(cq.get("ask")) is not None
                                                    else (row["counter"] or "contract (none named on the card)") + " (not quoted this run)")
              + f" ({rules['hedge']['allowed']})"),
             "- ROLL: sell this and buy more runway (later expiry or another strike) if the thesis holds and the timing slipped",
             f"- REDUCE: sell {max(qty // 2, 1)} of {qty}" if qty > 1 else "- REDUCE: not possible on one contract",
             "- CAREFUL EXIT: " + (row.get("careful_exit") or "quote not read this run; limit at the mid, never below the bid")]
    return "\n".join(lines)


# ---------------------------------------------------------------- learning log
def append_cross_log(state: dict, path: Path, rules: dict | None = None) -> int:
    rules = rules or load_rules()
    path = Path(path)
    cols = LOG_BASE + [f"{k}_h{h}" for h in rules["learning"]["horizons"] for k in ("bid", "ctr_bid")]
    seen = set()
    if path.is_file():
        seen = {(r["contract"], r["crossed_at"]) for r in csv.DictReader(path.open(encoding="utf-8"))}
    new = []
    for r in state.get("positions", []):
        if r.get("state") != "STOP_CROSSED" or (r["contract"], r.get("crossed_at")) in seen:
            continue
        q, cq = r.get("quote") or {}, r.get("counter_quote") or {}
        f2 = lambda v: "" if _num(v) is None else f"{_num(v):.2f}"
        new.append({"contract": r["contract"], "ticker": r["ticker"], "crossed_at": r.get("crossed_at"), "rule": r.get("fired_rule"),
                    "evidence": r.get("fire_evidence"), "quantity": r["quantity"], "avg_cost": f2(r.get("avg_cost")),
                    "bid_at_cross": f2(q.get("bid")), "ask_at_cross": f2(q.get("ask")), "counter": r.get("counter", ""),
                    "ctr_bid_at_cross": f2(cq.get("bid")), "ctr_ask_at_cross": f2(cq.get("ask")), "decision": "", "decided_at": ""})
        seen.add((r["contract"], r.get("crossed_at")))
    if new:
        write_header = not path.is_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=cols, extrasaction="ignore")
            if write_header:
                writer.writeheader()
            writer.writerows(new)
    return len(new)


def fill_outcomes(path: Path, closes: list[dict], sessions: list[str], rules: dict | None = None) -> int:
    """Fill bid_h<h> / ctr_bid_h<h> from option closes (monitor option_closes.csv rows) h trading sessions after the cross."""
    rules = rules or load_rules()
    path = Path(path)
    if not path.is_file():
        return 0
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    cols = list(rows[0].keys()) if rows else []
    bid = {(norm(c.get("contract")), c.get("session")): _num(c.get("option_bid")) for c in closes}
    filled = 0
    for r in rows:
        if r["crossed_at"] not in sessions:
            continue
        i = sessions.index(r["crossed_at"])
        for h in rules["learning"]["horizons"]:
            if i + h >= len(sessions):
                continue
            day = sessions[i + h]
            for key, contract in ((f"bid_h{h}", r["contract"]), (f"ctr_bid_h{h}", r.get("counter"))):
                value = bid.get((norm(contract), day))
                if not r.get(key) and value is not None:
                    r[key] = f"{value:.2f}"
                    filled += 1
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=cols)
        writer.writeheader()
        writer.writerows(rows)
    return filled


# ---------------------------------------------------------------- report lines and CLI
def report_lines(state: dict) -> list[str]:
    out = [f"## Positions ({state['session']}, broker read {state.get('broker_read_at_utc')}, {VERSION})", ""]
    for r in state["positions"]:
        head = f"- **{r['state']}** {r['contract']} x{r.get('quantity')}" + (f" [{', '.join(r['flags'])}]" if r.get("flags") else "")
        out.append(head)
        out += [f"  {line}" for line in str(r.get("ticket") or "").splitlines()]
    return out


def load_cards(handoff_root: Path) -> list[dict]:
    """The newest card per ticker across every hand-off folder (unversioned files; _vN copies are history)."""
    newest: dict[str, tuple[str, dict]] = {}
    for path in sorted(Path(handoff_root).glob("*/decisions/*.json")):
        if re.search(r"_v\d+\.json$", path.name) or "board_row" in path.name:
            continue
        try:
            card = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(card, dict):
            found = re.search(r"(\d{4}-\d{2}-\d{2})", path.parent.parent.name)
            key = str(card.get("ticker") or path.stem).upper()
            stamp = found.group(1) if found else ""
            if key not in newest or stamp >= newest[key][0]:
                newest[key] = (stamp, card)
    return [card for _, card in newest.values()]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--broker", required=True, help="JSON: {positions, orders, fills, read_at_utc} as read from Tastytrade")
    parser.add_argument("--market", help="JSON: {underlyings: {T: {last, low, high, close}}, quotes: {contract: {bid, ask}}, fires: [...]}")
    parser.add_argument("--decisions", default=str(WORK / "monitor" / "position_decisions.csv"))
    parser.add_argument("--session", required=True)
    parser.add_argument("--handoff-root", default=str(WORK / "handoff"))
    parser.add_argument("--out", default=str(WORK / "monitor" / "position_state.json"))
    parser.add_argument("--closes", help="post-close: monitor\\option_closes.csv, to fill the learning log's 1/3/5/10-session outcomes")
    args = parser.parse_args(argv)
    rules = load_rules()
    if args.closes and Path(args.closes).is_file():
        closes = list(csv.DictReader(Path(args.closes).open(encoding="utf-8")))
        sessions = sorted({c.get("session") for c in closes if c.get("session")} | {args.session})
        print(f"learning log outcomes filled: {fill_outcomes(Path(rules['learning']['log']), closes, sessions, rules)}")
    broker = json.loads(Path(args.broker).read_text(encoding="utf-8-sig"))
    market = json.loads(Path(args.market).read_text(encoding="utf-8-sig")) if args.market else {}
    out = Path(args.out)
    previous = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else None
    decisions = list(csv.DictReader(Path(args.decisions).open(encoding="utf-8"))) if Path(args.decisions).is_file() else []
    now = datetime.now(timezone.utc)
    state = build_state(broker, load_cards(Path(args.handoff_root)), previous, market, date.fromisoformat(args.session), now, rules,
                        fires=market.get("fires") or [], decisions=decisions)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(state, indent=1, default=str), encoding="utf-8")
    logged = append_cross_log(state, Path(rules["learning"]["log"]), rules)
    print("\n".join(report_lines(state)))
    print(f"\n{VERSION}: {len(state['positions'])} row(s) -> {out}; new crosses logged: {logged}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
