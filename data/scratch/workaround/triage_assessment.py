#!/usr/bin/env python3
"""The Lane B triage assessment: the same facts worked out for every name, by code (triage_assessment_v1, 22 Nov 2026).

ACK approved 22 Nov 2026 (Enhancements\\TRIAGE_ASSESSMENT_CRITERIA_DRAFT_20261122.md, all seven recommendations). The
criteria live in config\\triage_assessment_v1.json. Triage stays: the triage chat starts from this sheet and adds judgement.

The pipeline supplies facts; Lane B qualifies; Codex's Evening route is one input on the row; ACK decides. This script
reads saved files only. It never removes a name, never changes a Lab verdict, rank or contract, grants no entry, calls no
provider or broker, and writes two files into the hand-off folder.

For every ready Lane-A name, and the names waiting for a trigger in their own group:
    when        the median arrival sets the 20-session window; the long hold sets how much time to buy
    contract    Lane B's choice on the thesis side from the saved quotes: usable quotes (a zero IV is missing), liquid
                tiers A and B (the 11 Nov rule, owned by the pipeline), runway FULL then MEDIAN_ONLY, then the highest net
                return at the first target. The Lab's contract is always shown beside it.
    payoff      net return at the first target (median) and the full target, and the what-ifs, on the shared valuation
                engine (domain\\option_valuation.py through multiple_matrix.py)
    state       TRADEABLE_WITHIN_20, TRADEABLE_LONGER, WAITING_FOR_TRIGGER, NO_LIQUID_CONTRACT, ASSESSMENT_INCOMPLETE,
                THESIS_CLOSED: labels, never gates
    order       state, net return at the first target, entry closeness, board money, Lab rank. No points.

Saved quotes, not live. Possibilities, not probabilities. Re-price on the live chain before a ticket.

Run from the repo root (PowerShell):
    venv\\Scripts\\python.exe data\\scratch\\workaround\\triage_assessment.py
    venv\\Scripts\\python.exe data\\scratch\\workaround\\triage_assessment.py --session 2026-11-23 --out-folder %TEMP%\\ta
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
from datetime import date, datetime
from pathlib import Path

import build_lab_handoff
import multiple_matrix
from domain import option_valuation

VERSION = "triage_assessment_v1"
WORK = Path(__file__).resolve().parent
REPO = WORK.parents[2]
CONFIG = REPO / "config" / "triage_assessment_v1.json"
OCC = multiple_matrix.OCC
TA_COLUMNS = ["ta_order", "ticker", "side", "group", "ta_state", "ta_notes", "thesis_id", "ledger_id", "lab_rank", "readiness", "spot", "trigger",
              "first_target", "full_target", "target_basis", "stop", "median_sessions", "hold_sessions", "ta_window", "ta_entry", "money_tag", "earnings_in_hold",
              "codex_route", "codex_reasons", "ta_inventory", "ta_usable_quotes", "ta_liquid_contracts", "ta_other_side_liquid_contracts",
              "ta_contract", "ta_contract_is_labs", "ta_contract_tier", "ta_runway", "ta_expiry", "ta_bid", "ta_ask", "ta_iv",
              "ta_cost_per_contract", "ta_over_cap", "ta_first_target_net_usd", "ta_first_target_return_pct", "ta_first_target_exit_date",
              "ta_full_target_return_pct", "ta_full_target_exit_date", "ta_full_target_basis", "ta_half_move_return_pct", "ta_late_return_pct", "ta_iv_down_return_pct",
              "ta_stall_return_pct", "ta_stop_return_pct", "ta_needs_2x", "ta_needs_5x", "ta_needs_10x", "ta_best_illiquid_contract",
              "ta_lab_contract", "ta_lab_contract_tier", "ta_lab_contract_runway", "ta_lab_contract_return_pct", "ta_basis"]


def load_criteria(path: Path | None = None) -> dict:
    return json.loads(Path(path or CONFIG).read_text(encoding="utf-8-sig"))


def governed_buffer_sessions() -> int:
    """The governed runway buffer: monitoring plus exit sessions (config\\governed_constants_v1.json)."""
    block = json.loads(option_valuation.CONSTANTS_PATH.read_text(encoding="utf-8-sig"))["contract_crossing_scenario"]
    return int(block["monitor_buffer_sessions"]) + int(block["exit_buffer_sessions"])


def _number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).strip())
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _show(value, places: int = 2) -> str:
    return "" if value is None else (f"{value:.{places}f}" if isinstance(value, float) else str(value))


def _quote(raw: dict | None, side_letter: str, as_of: date, exit_full: date | None, exit_median: date | None) -> dict | None:
    """A saved quote graded for use: usable, liquidity tier and runway class. None when it is not an option on this side."""
    if not raw:
        return None
    found = OCC.match(str(raw.get("symbol") or raw.get("option_symbol") or "").upper().replace(" ", ""))
    if not found or found.group(3) != side_letter:
        return None
    bid, ask, iv = _number(raw.get("bid")), _number(raw.get("ask")), _number(raw.get("iv"))
    oi = _number(raw.get("open_interest") if raw.get("open_interest") is not None else raw.get("oi"))
    expiry = datetime.strptime(found.group(2), "%y%m%d").date()
    usable = bool(bid and bid > 0 and ask and ask > 0 and iv and iv > 0 and expiry > as_of)
    # contract_comparison_inventory_v1 states its own verdict on the quote and its IV: both must allow it
    quote_state, iv_state = raw.get("quote_state"), raw.get("iv_state")
    if quote_state is not None and quote_state != "SAVED_TWO_SIDED_REFERENCE":
        usable = False
    if iv_state is not None and iv_state != "AVAILABLE_SAVED_VALUE":
        usable = False
    tier, why, _ = build_lab_handoff.liquidity_tier(bid, ask, oi)
    runway = "FULL" if exit_full and expiry >= exit_full else "MEDIAN_ONLY" if exit_median and expiry >= exit_median else "SHORT"
    return {"symbol": found.group(0), "underlying": found.group(1), "kind": found.group(3), "strike": int(found.group(4)) / 1000, "expiry": expiry,
            "bid": bid, "ask": ask, "iv": iv, "oi": oi, "usable": usable, "tier": tier, "tier_reason": why, "runway": runway,
            "zero_iv": (iv is not None and iv <= 0) or iv_state == "UNAVAILABLE", "conflict": quote_state == "INVALID_OR_IDENTITY_CONFLICT"}


def assess_name(name: dict, criteria: dict) -> dict:
    """The assessment row for one name. `name` holds the joined inputs (see build()). Every value is text for a CSV row."""
    row = {column: "" for column in TA_COLUMNS}
    side = str(name.get("side") or "").upper()
    for key in ("ticker", "side", "group", "thesis_id", "ledger_id", "readiness", "money_tag", "earnings_in_hold", "codex_route", "codex_reasons", "target_basis"):
        row[key] = str(name.get(key) if name.get(key) is not None else "")
    for key in ("lab_rank", "spot", "trigger", "first_target", "full_target", "stop", "median_sessions", "hold_sessions"):
        row[key] = "" if name.get(key) is None else f"{name[key]:g}"
    row["ta_inventory"] = str(name.get("inventory_state") or "")
    notes: list[str] = []
    spot, first, full, stop = (name.get(key) for key in ("spot", "first_target", "full_target", "stop"))
    median, hold, as_of = name.get("median_sessions"), name.get("hold_sessions"), name.get("as_of")
    window = int(criteria["window_sessions"])
    if median is not None:
        row["ta_window"] = f"median arrival {median:g} sessions: {'within' if median <= window else 'beyond'} {window}"
    trigger = name.get("trigger")
    crossed = str(name.get("event_state") or "").upper() == "ACTIVATED" or (
        trigger is not None and spot is not None and side in ("CALL", "PUT") and (spot - trigger) * (1 if side == "CALL" else -1) >= 0)
    entry_class = 1 if crossed else 2 if trigger is not None else 3
    row["ta_entry"] = {1: "trigger crossed on the saved close (acceptance is checked live)", 2: "trigger not yet crossed (a pre-trigger limit may apply)",
                       3: "no trigger level on the files"}[entry_class]
    row["_entry_class"] = entry_class

    closed = str(name.get("readiness") or "").upper().startswith("CLOSED")
    missing = [reason for value, reason in ((side in ("CALL", "PUT") or None, "NO_SINGLE_SIDE"), (spot, "NO_SPOT"), (first, "NO_FIRST_TARGET"),
                                            (median, "NO_MEDIAN_ARRIVAL"), (as_of, "NO_QUOTE_DATE")) if value is None]
    if closed:
        row["ta_state"] = "THESIS_CLOSED"
        row["ta_notes"] = f"the Lab marks the thesis {name.get('readiness')}"
        return row
    if missing:
        row["ta_state"] = "ASSESSMENT_INCOMPLETE"
        if "NO_FIRST_TARGET" in missing and name.get("first_target_state"):
            missing[missing.index("NO_FIRST_TARGET")] = f"NO_FIRST_TARGET ({name['first_target_state']})"
        row["ta_notes"] = "; ".join(missing)
        return row

    buffer = governed_buffer_sessions()
    exit_median_runway = multiple_matrix.exit_date(as_of, median + buffer)
    exit_full_runway = multiple_matrix.exit_date(as_of, hold + buffer) if hold is not None else None
    if hold is None:
        notes.append("NO_LONG_HOLD: runway judged on the median arrival only")
    letter = "C" if side == "CALL" else "P"
    grade = lambda raw, which: _quote(raw, which, as_of, exit_full_runway, exit_median_runway)          # noqa: E731
    pool = [q for q in (grade(raw, letter) for raw in (name.get("contracts") or {}).get(side, [])) if q]
    lab = grade(name.get("lab_contract"), letter)
    if lab and lab["symbol"] not in {q["symbol"] for q in pool}:
        pool.append(lab)
    other = [q for q in (grade(raw, "P" if letter == "C" else "C") for raw in (name.get("contracts") or {}).get("PUT" if side == "CALL" else "CALL", [])) if q]
    usable = [q for q in pool if q["usable"]]
    liquid = [q for q in usable if q["tier"] in criteria["liquid_tiers"] and q["runway"] in ("FULL", "MEDIAN_ONLY")]
    row["ta_usable_quotes"], row["ta_liquid_contracts"] = str(len(usable)), str(len(liquid))
    row["ta_other_side_liquid_contracts"] = str(sum(1 for q in other if q["usable"] and q["tier"] in criteria["liquid_tiers"]))
    if any(q["zero_iv"] for q in pool):
        notes.append(f"{sum(q['zero_iv'] for q in pool)} saved quote(s) with IV unavailable (recorded as zero) treated as missing")
    if any(q["conflict"] for q in pool):
        notes.append(f"{sum(q['conflict'] for q in pool)} saved quote(s) with an identity conflict not used")
    if str(name.get("inventory_state") or "") != "PUBLISHED":
        notes.append("quote inventory not published for this run: only the Lab's saved contract was assessed")

    rate, dividend = name.get("rate") or 0.0, name.get("dividend_yield") or 0.0
    on_median = multiple_matrix.exit_date(as_of, median)

    def net_return(q: dict, level: float, on: date, vol_multiple: float = 1.0) -> float:
        value = multiple_matrix.model_value(level, q["strike"], multiple_matrix.years_left(q["expiry"], on), rate, dividend,
                                            q["iv"] * vol_multiple, q["kind"], q["underlying"])
        return multiple_matrix.exit_proceeds(value, q["bid"], q["ask"]) / multiple_matrix.entry_cost(q["ask"]) - 1

    if lab:
        row.update({"ta_lab_contract": lab["symbol"], "ta_lab_contract_tier": lab["tier"], "ta_lab_contract_runway": lab["runway"],
                    "ta_lab_contract_return_pct": f"{net_return(lab, first, on_median) * 100:.1f}" if lab["usable"] else ""})
    chosen = None
    for runway in ("FULL", "MEDIAN_ONLY"):
        group = [q for q in liquid if q["runway"] == runway]
        if group:
            chosen = max(group, key=lambda q: (net_return(q, first, on_median), -q["strike"] if letter == "C" else q["strike"]))
            break
    waiting = str(name.get("group") or "") == "WAITING"
    if chosen is None:
        row["ta_state"] = "WAITING_FOR_TRIGGER" if waiting else "NO_LIQUID_CONTRACT"
        if usable:
            best = min(usable, key=lambda q: ((q["ask"] - q["bid"]) / ((q["ask"] + q["bid"]) / 2), -(q["oi"] or 0)))
            row["ta_best_illiquid_contract"] = best["symbol"]
            notes.append(f"best saved quote {best['symbol']} is tier {best['tier']} ({best['tier_reason']}), runway {best['runway']}")
        elif pool:
            row["ta_best_illiquid_contract"] = pool[0]["symbol"]
            notes.append("no saved quote on this side has a bid, an ask and an IV")
        else:
            notes.append("no saved quote on this side")
        row["ta_notes"] = "; ".join(notes)
        return row

    row["ta_state"] = "WAITING_FOR_TRIGGER" if waiting else ("TRADEABLE_WITHIN_20" if median <= window else "TRADEABLE_LONGER")
    if chosen["runway"] == "MEDIAN_ONLY":
        notes.append("MEDIAN_ONLY: no liquid contract outlasts the long hold plus the buffer; this one outlasts the median arrival plus the buffer")
    paid = multiple_matrix.entry_cost(chosen["ask"])
    first_return = net_return(chosen, first, on_median)
    cap = name.get("premium_cap")
    row.update({"ta_contract": chosen["symbol"], "ta_contract_is_labs": "Y" if lab and chosen["symbol"] == lab["symbol"] else "N",
                "ta_contract_tier": chosen["tier"], "ta_runway": chosen["runway"], "ta_expiry": chosen["expiry"].isoformat(),
                "ta_bid": f"{chosen['bid']:g}", "ta_ask": f"{chosen['ask']:g}", "ta_iv": f"{chosen['iv']:.4f}",
                "ta_cost_per_contract": f"{paid * 100:.2f}", "ta_over_cap": "" if cap is None else ("Y" if chosen["ask"] > cap else "N"),
                "ta_first_target_net_usd": f"{first_return * paid * 100:.2f}", "ta_first_target_return_pct": f"{first_return * 100:.1f}",
                "ta_first_target_exit_date": on_median.isoformat(), "_first_return": first_return})
    if full is not None:
        on_full = multiple_matrix.exit_date(as_of, hold if hold is not None else median)
        if on_full < chosen["expiry"]:
            row["ta_full_target_return_pct"], row["ta_full_target_exit_date"] = f"{net_return(chosen, full, on_full) * 100:.1f}", on_full.isoformat()
            row["ta_full_target_basis"] = (f"Lane B assumption: the full target reached by the end of the long hold ({(hold if hold is not None else median):g} sessions, "
                                           f"{on_full}). The Lab publishes the full target as a reference with no arrival clock and the Evening card does "
                                           "not price it, so this is not a card figure")
        else:
            notes.append("full target not priced: the long hold ends at or after this contract's expiry")
    row["ta_half_move_return_pct"] = f"{net_return(chosen, (spot + first) / 2, on_median) * 100:.1f}"
    row["ta_late_return_pct"] = f"{net_return(chosen, first, multiple_matrix.exit_date(as_of, median * 2)) * 100:.1f}"
    row["ta_iv_down_return_pct"] = f"{net_return(chosen, first, on_median, multiple_matrix.iv_multiples()[0]) * 100:.1f}"
    row["ta_stall_return_pct"] = f"{net_return(chosen, spot, on_median) * 100:.1f}"
    if stop is not None:
        row["ta_stop_return_pct"] = f"{net_return(chosen, stop, on_median) * 100:.1f}"
    needs = multiple_matrix.contract_metrics({"symbol": chosen["symbol"], "spot": spot, "bid": chosen["bid"], "ask": chosen["ask"], "iv": chosen["iv"],
                                              "as_of": as_of, "rate": rate, "dividend_yield": dividend}, multiple_matrix.load_settings())
    row.update({"ta_needs_2x": needs["mm_2x"], "ta_needs_5x": needs["mm_5x"], "ta_needs_10x": needs["mm_10x"]})
    row["ta_notes"] = "; ".join(notes)
    row["ta_basis"] = (f"{VERSION}: saved quotes of {as_of}, not live; shared valuation engine; returns are net of the spread and fees on what was paid; "
                       f"first target on {on_median} (median arrival), IV held; conditional cases, not a probability")
    return row


def put_in_order(rows: list[dict], criteria: dict) -> list[dict]:
    """Ordered questions, no points: state, net return at the first target, entry closeness, board money, Lab rank."""
    states, money = criteria["state_order"], criteria["money_order"]

    def key(row: dict):
        tag = str(row.get("money_tag") or "").split()[0].upper() if str(row.get("money_tag") or "").strip() else ""
        rank = _number(row.get("lab_rank"))
        return (states.index(row["ta_state"]) if row["ta_state"] in states else len(states),
                -row["_first_return"] if row.get("_first_return") is not None else math.inf,
                row.get("_entry_class", 3), money.index(tag) if tag in money else len(money), rank if rank is not None else math.inf)

    ordered = sorted(rows, key=key)
    for position, row in enumerate(ordered, 1):
        row["ta_order"] = str(position)
    return ordered


def _read_csv(path: Path) -> list[dict]:
    csv.field_size_limit(10 ** 9)
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def read_inventory(path: Path, tickers: set[str]) -> tuple[dict[str, dict], str]:
    """({ticker: {"CALL": [...], "PUT": [...]}}, schema). Reads contract_comparison_inventory_v1 (gzip JSONL) and the earlier
    raw saved file. Quotes are passed through as published; nothing is filled in."""
    found: dict[str, dict] = {}
    schema = "RAW_SAVED_OBSERVATIONS"
    opener = (lambda: gzip.open(path, "rt", encoding="utf-8")) if str(path).lower().endswith(".gz") else (lambda: Path(path).open(encoding="utf-8"))
    with opener() as handle:
        for line in handle:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if record.get("schema"):
                schema = str(record["schema"])
            ticker = str(record.get("ticker") or "").upper()
            if ticker in tickers:
                both = record.get("available_contracts_both_sides") or {}
                found[ticker] = {side: (both.get(side) or {}).get("contracts") or [] for side in ("CALL", "PUT")}
    return found, schema


def _targets(lab: dict) -> dict:
    """First and full target for one hand-off row: Codex's canonical target roles when the assessment publishes them, else
    the hand-off's own fields. A missing, invalid or nonpositive level is None, never a price."""
    def positive(value):
        number = _number(value)
        return number if number is not None and number > 0 else None
    try:
        targets = json.loads(lab.get("evening_assessment_json") or "{}").get("targets")
    except (TypeError, ValueError):
        targets = None
    if isinstance(targets, dict):
        first, full = targets.get("first_target") or {}, targets.get("full_target") or {}
        return {"first_target": positive(first.get("price")) if first.get("state") == "AVAILABLE" else None, "first_target_state": first.get("state") or "",
                "full_target": positive(full.get("price")) if full.get("state") == "AVAILABLE" else None, "target_basis": "evening_target_roles_v1"}
    first = positive(lab.get("anticipated_level_q50"))
    return {"first_target": first, "first_target_state": "" if first is not None else "UNASSESSED_MISSING_OR_INVALID",
            "full_target": positive(lab.get("anticipated_level")), "target_basis": "hand-off fields (target roles not published)"}


def build(folder: Path, session: str, criteria: dict, *, runs_dir: Path, inventory_file: Path | None = None) -> tuple[list[dict], dict]:
    """Assess every Lane-A name in the criteria's groups on one hand-off. Returns (ordered rows, facts about the build)."""
    folder = Path(folder)
    receipt = json.loads((folder / "receipt.json").read_text(encoding="utf-8-sig"))
    run_id = str(receipt.get("run_id") or "")
    lab_rows = [r for r in _read_csv(folder / "handoff.csv")
                if r.get("trade_lane") == criteria["lane"] and (r.get("thesis__readiness") in criteria["groups"] or str(r.get("thesis__readiness") or "").startswith("CLOSED"))]
    tickers = {str(r.get("ticker") or "").upper() for r in lab_rows}
    lab_folder = Path(runs_dir) / run_id / "intelligence_lab"
    normalised = sorted(lab_folder.glob("contract_comparison_inventory_*.jsonl.gz")) if lab_folder.is_dir() else []
    inventory_path = Path(inventory_file) if inventory_file else (normalised[-1] if normalised else lab_folder / f"available_contracts_both_sides_{run_id}.jsonl")
    inventory, inventory_schema = read_inventory(inventory_path, tickers) if inventory_path.is_file() else (None, "")
    macro_path = folder / f"triage_macro_context_{session}.csv"
    macro = {r.get("ledger_id"): r for r in _read_csv(macro_path)} if macro_path.is_file() else {}
    cap = None
    settings_path = WORK / "day_settings.json"
    if settings_path.is_file():
        cap = _number(json.loads(settings_path.read_text(encoding="utf-8-sig")).get("cap"))
    rows = []
    for lab in lab_rows:
        ticker = str(lab.get("ticker") or "").upper()
        readiness = str(lab.get("thesis__readiness") or "")
        as_of = multiple_matrix._day(lab.get("contract_calendar_dte_reference_date") or lab.get("contract_trading_dte_reference_date"))
        rows.append(assess_name({
            "ticker": ticker, "side": str(lab.get("direction") or "").upper(), "group": criteria["groups"].get(readiness, "CLOSED"),
            "readiness": readiness, "event_state": lab.get("thesis_event_state"), "thesis_id": lab.get("thesis_id") or "",
            "ledger_id": lab.get("lb_ledger_id") or "", "lab_rank": _number(lab.get("lab_rank")), "spot": _number(lab.get("signal_price")),
            "trigger": _number(lab.get("thesis_trigger_level")), **_targets(lab), "stop": _number(lab.get("invalidation_price")),
            "median_sessions": _number(lab.get("anticipated_sessions_q50")), "hold_sessions": _number(lab.get("planned_hold_sessions")),
            "as_of": as_of, "rate": _number(lab.get("valuation_rate_annual")), "dividend_yield": _number(lab.get("valuation_dividend_yield_annual")),
            "money_tag": (macro.get(lab.get("lb_ledger_id")) or {}).get("money_tag", ""), "earnings_in_hold": lab.get("earnings_inside_hold") or "",
            "codex_route": lab.get("evening_assessment_route") or "", "codex_reasons": lab.get("evening_assessment_reasons") or "",
            "premium_cap": cap, "inventory_state": "PUBLISHED" if inventory is not None else "NOT_PUBLISHED",
            "contracts": (inventory or {}).get(ticker, {"CALL": [], "PUT": []}),
            "lab_contract": {"symbol": lab.get("contract_symbol"), "bid": lab.get("contract_bid"), "ask": lab.get("contract_ask"),
                             "iv": lab.get("contract_iv"), "open_interest": lab.get("contract_oi")} if lab.get("contract_symbol") else None,
        }, criteria))
    facts = {"run_id": run_id, "lab_revision": receipt.get("lab_revision"), "inventory_state": "PUBLISHED" if inventory is not None else "NOT_PUBLISHED",
             "inventory_file": str(inventory_path) if inventory is not None else "", "inventory_schema": inventory_schema, "assessment_published": any(r.get("evening_assessment_route") for r in lab_rows)}
    return put_in_order(rows, criteria), facts


def write(rows: list[dict], out_folder: Path, session: str, facts: dict) -> tuple[Path, Path]:
    out_folder = Path(out_folder)
    out_folder.mkdir(parents=True, exist_ok=True)
    table = out_folder / f"triage_assessment_{session}.csv"
    with table.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=TA_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["ta_state"]] = counts.get(row["ta_state"], 0) + 1
    criteria = load_criteria()
    lines = [f"# Triage assessment, session {session}", "",
             f"{VERSION}, written {datetime.now().strftime('%Y-%m-%d %H:%M')} local. Run {facts.get('run_id')}, Lab revision {str(facts.get('lab_revision'))[:8]}. "
             f"{len(rows)} names assessed by code from saved files.", "",
             "**What this is.** The same facts for every name, as the starting point for triage. It never removes a name, changes no Lab verdict, rank or "
             "contract, and is not permission to enter. Quotes are the Evening run's saved quotes, not live. Returns are conditional cases on the shared "
             "valuation engine, net of the spread and fees; each is a possibility and not a probability. Re-price on the live chain before a ticket.", "",
             f"**Levels.** {criteria['level_names']['anticipated_level_q50']} and {criteria['level_names']['anticipated_level']} are shown together. The "
             f"{criteria['window_sessions']}-session window uses the median arrival; the long hold sets how much time to buy.", "",
             f"Quote inventory for both sides: {facts.get('inventory_state')}" + (f" ({facts.get('inventory_schema')})" if facts.get("inventory_schema") else "")
             + ". The full target return is Lane B's assumption (reached by the end of the long hold); the card does not price it. "
             "Evening assessment on this publication: "
             f"{'published' if facts.get('assessment_published') else 'not published'}.", "",
             "## States", "", ", ".join(f"{state} {counts[state]}" for state in criteria["state_order"] if state in counts), "",
             "## Order", "", "State, then net return at the first target, then entry closeness, then board money, then Lab rank. No points.", "",
             "| # | Ticker | Side | State | Contract | Runway | Cost | First target | If it stalls | At the stop | Full target | Money | Codex route |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    pct = lambda value: f"{value}%" if value else "-"                                         # noqa: E731
    for row in rows[:60]:
        lines.append(f"| {row['ta_order']} | {row['ticker']} | {row['side']} | {row['ta_state']} | {row['ta_contract'] or '-'} | {row['ta_runway'] or '-'} | "
                     f"{row['ta_cost_per_contract'] or '-'} | {pct(row['ta_first_target_return_pct'])} | {pct(row['ta_stall_return_pct'])} | "
                     f"{pct(row['ta_stop_return_pct'])} | {pct(row['ta_full_target_return_pct'])} | {str(row['money_tag']).split()[0] if row['money_tag'] else '-'} | "
                     f"{row['codex_route'] or '-'} |")
    if len(rows) > 60:
        lines += ["", f"The first 60 of {len(rows)} are shown; the table file holds all of them with every column."]
    page = out_folder / f"triage_assessment_{session}.md"
    page.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return table, page


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--session", help="session date YYYY-MM-DD (default: today_context.json)")
    parser.add_argument("--folder", help="hand-off folder (default: handoff\\lab_<session>)")
    parser.add_argument("--runs-dir", default=str(REPO / "data" / "output" / "runs"))
    parser.add_argument("--inventory", help="both-side quote inventory file (default: the run's own, when it is published)")
    parser.add_argument("--out-folder", help="write here instead of the hand-off folder")
    args = parser.parse_args(argv)
    session = args.session or str(json.loads((WORK / "today_context.json").read_text(encoding="utf-8-sig")).get("session") or "")
    folder = Path(args.folder) if args.folder else WORK / "handoff" / f"lab_{session}"
    if not (folder / "handoff.csv").is_file():
        print(f"{VERSION}: no handoff.csv in {folder}: build the hand-off first")
        return 2
    rows, facts = build(folder, session, load_criteria(), runs_dir=Path(args.runs_dir), inventory_file=Path(args.inventory) if args.inventory else None)
    table, page = write(rows, Path(args.out_folder) if args.out_folder else folder, session, facts)
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["ta_state"]] = counts.get(row["ta_state"], 0) + 1
    print(f"{VERSION}: {len(rows)} names {counts}; inventory {facts['inventory_state']} -> {page}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
