#!/usr/bin/env python3
"""Prefill the batch triage files from the Lab hand-off (v1, 21 Nov 2026).

AVS-ARCH-LB-001 G3 (ACK 21 Nov 2026). The script fills every triage column that files on disk can fill; the chat adds
judgement; live quotes come from the chat or the board. It reads no broker, calls no provider and opens no database.

Why (column map of 21 Nov on the 20 Nov files): a chat built all 84 columns by hand. The macro columns matched the board
context on 52%, 8% and 0% of rows; ATR was estimated on a quarter of rows although the pack held the bars; trigger and
stop existed only inside sentences, so the board had to parse them.

Sources, one per column:
    HANDOFF         copied from handoff.csv as written (ledger id, target and first profit are never rounded)
    MACRO_CONTEXT   copied word for word from triage_macro_context_<session>.csv for the same ledger id
    PACK            measured from the ticker pack's daily bars (ATR14, 15-day and 52-week range, averages, strength vs SPY)
    CALC            a stated rule on hand-off values (lane note, counter side, trigger and stop direction)
    EARLIER CARD    the newest decision file for the name in an earlier hand-off folder
Left blank, always:
    JUDGEMENT       trigger and kill sentences, the chat's own levels, contract reasoning, cluster, narrative, ranking reason
    LIVE QUOTE      contract_bid / contract_ask / contract_oi and everything priced from them. The Lab's saved quote is
                    written as lab_saved_bid / lab_saved_ask / lab_saved_oi, never as the live quote.
    DECISION        filled later by the deep dive or by ACK

Output, in the hand-off folder (never the checker's own file name, so a prefill cannot pass as a finished triage):
    triage_prefill_b<N>_<session>.csv     one per batch, the 84 triage columns plus the numeric and source columns
    triage_prefill_<session>.md           what was filled from where, and what the chat still has to add

Run from the repo root (PowerShell):
    venv\\Scripts\\python.exe data\\scratch\\workaround\\triage_from_lab.py
    venv\\Scripts\\python.exe data\\scratch\\workaround\\triage_from_lab.py --session 2026-11-20 --batches 1 2 3 4 --out-folder %TEMP%\\triage_replay
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path

import multiple_matrix
import trigger_rules

VERSION = "triage_from_lab_v1"
# Found from this file, so the script works from any folder (22 Nov 2026: it failed when started outside the repo root).
WORK = Path(__file__).resolve().parent
REPO = WORK.parents[2]
PACKS_ROOT = REPO / "data" / "scratch" / "ticker_packs"


def in_repo(path) -> Path:
    """A path as written in today_context.json (relative to the repo root) or given absolute."""
    path = Path(path)
    return path if path.is_absolute() else REPO / path

# The triage layout in use on 19 and 20 Nov 2026 (84 columns, same order in every batch). The two dated names
# (live_price_1536Z, prev_close_1117) are kept because the deep-dive prompts read them by these names.
TRIAGE_COLUMNS = [
    "deep_mine_rank", "ticker", "batch", "ledger_id", "side", "handoff_state", "timeframe", "money_map_place", "money_tag",
    "macro_sector_agreement", "macro_scenario_ids", "macro_kill_switch", "handoff_sector_etf", "sector_check", "trigger",
    "half_target", "level", "invalidation", "chase_state", "key_level", "entry_criterion", "kill", "earnings_tastytrade",
    "earnings_in_q80", "events_read", "trade_contract", "contract_quote", "contract_spread_pct", "contract_why",
    "ret_at_half_target_at_ask", "pays_at_half_target", "price_line_max_pay_plus20", "handoff_best_contract", "lab_rank",
    "lab_verdict", "lab_contract", "lab_monetisability_state", "lab_opportunity_tier", "split_lane_change",
    "narrative_catalyst", "prev_session_status", "priority_card", "prev_card_date", "prev_card_side", "prev_card_url",
    "prev_card_decision", "cluster", "cluster_role", "main_challenge", "rank_reason", "lab_revision", "target", "first_profit",
    "trigger_state", "contract_bid", "contract_ask", "contract_oi", "contract_tier", "stock_dollar_volume_20d_musd",
    "decision", "decision_reason", "contract_taken", "entry_type", "entry_time", "entry_premium", "exit_time", "exit_premium",
    "counter_side", "counter_ticket", "w52_check", "live_price_1536Z", "prev_close_1117", "atr14", "hi15", "lo15", "sma20",
    "sma50", "hi52w", "lo52w", "rel5_vs_spy", "rel20_vs_spy", "handoff_side", "side_change", "quote_clock"]
EXTRA_COLUMNS = ["trig_kind", "trig_v", "trig_lo", "trig_hi", "stop_dir", "stop_v", "half_v", "inval_v",
                 "lab_saved_bid", "lab_saved_ask", "lab_saved_oi", "lab_saved_quote_tier", "lab_earnings_date", "lb_focus",
                 "pack_as_of", "prefill_gaps", "prefill_state"]
# AVS-ENH-2026-11-21 E-02, E-03, E-08: what the Lab's contract needs for 2x, 5x and 10x. Advisory columns only.
MATRIX_COLUMNS = multiple_matrix.MM_COLUMNS + ["mm_other_side"]
EXTRA_COLUMNS = EXTRA_COLUMNS + MATRIX_COLUMNS
# The any-time trigger rule (ACK 22 Nov 2026, config\trigger_rules_v1.json): the entry and the stop worded from the Lab's
# levels, so a triage row no longer starts from "15:50 ET price ...".
TRIGGER_RULE_COLUMNS = ["trigger_basis", "stop_basis", "stop_buffer_atr", "stop_line", "entry_wording", "stop_wording"]
EXTRA_COLUMNS = EXTRA_COLUMNS + TRIGGER_RULE_COLUMNS
_TRIGGER_RULES: dict = {}
# AVS-ARCH-LB-001 L3 (ACK 25 Nov 2026): the hand-off's trigger-age flag, carried so the triage and the deep dive can see
# that the trigger is older than the Lab's median time to target. A label: it never moves, drops or re-orders a row.
# These are the LAST columns of every prefill file, after the queue and watchlist columns, so no existing column moves.
TAIL_COLUMNS = ["lb_trigger_age", "lb_runway_note", "trigger_age_flag"]
# The Evening assessment (Codex, evening_opportunity_assessment_v1), carried as information on the row (ACK 22 Nov 2026).
# It never filters, drops or re-orders a name. A publication without it is NOT_PUBLISHED; nothing is inferred from lab_verdict.
# The costed cases are the card's own published figures, read here and not recomputed.
ASSESSMENT_COPIED = ["thesis_id", "trade_lane_candidate_id", "evening_assessment_version", "evening_assessment_route", "evening_assessment_label",
                     "evening_assessment_reasons", "evening_assessment_warnings", "evening_assessment_id"]
CLOCK_COLUMNS = ["monetisation_clock_state", "monetisation_as_of_session"] + [
    f"monetisation_{pct}_{field}" for pct in (20, 30) for field in ("state", "n_q50", "n_q80", "evidence_n", "hit_n", "failure_n", "censored_n", "unassessed_n")]
ASSESSMENT_CASES = {"TARGET_IF_REACHED": "ea_target_return_pct", "HALF_MOVE_IF_REACHED": "ea_half_move_return_pct", "STALL": "ea_stall_return_pct",
                    "INVALIDATION_AT_CHECKPOINT": "ea_invalidation_return_pct", "TARGET_IV_DOWN": "ea_target_iv_down_return_pct",
                    "TARGET_WIDE_EXIT": "ea_target_wide_exit_return_pct"}
ASSESSMENT_COLUMNS = (["ea_state"] + ASSESSMENT_COPIED
                      + ["ea_run_id", "ea_reference_session", "ea_quote_timestamp_utc", "ea_contract_symbol", "ea_contract_state", "ea_contract_limitations",
                         "ea_planned_hold_sessions", "ea_arrival_q50_sessions", "ea_expiry_sessions", "ea_card_target_q50_level", "ea_first_target",
                         "ea_first_target_state", "ea_full_target", "ea_full_target_state", "ea_full_target_valuation", "ea_target_naming",
                         "ea_case_target_role", "ea_invalidation",
                         "ea_execution_validation", "ea_authority", "ea_iv_rank", "ea_iv_percentile", "ea_iv_vs_hv", "ea_iv_history_state",
                         "ea_case_sessions", "ea_case_exit_date", "ea_entry_cost_per_contract", "ea_target_net_usd"]
                      + list(ASSESSMENT_CASES.values()) + ["ea_case_basis"] + CLOCK_COLUMNS + ["ea_clock_note"])
EXTRA_COLUMNS = EXTRA_COLUMNS + ASSESSMENT_COLUMNS
# Lane B's own triage assessment (triage_assessment.py, criteria in config\triage_assessment_v1.json, ACK 22 Nov 2026).
# Read from triage_assessment_<session>.csv beside the hand-off. It is information and an order column: for the first
# week the batches stay in the Lab's order (decision 7), and it never removes or re-orders a row here.
TRIAGE_ASSESSMENT_COLUMNS = ["ta_state", "ta_order", "ta_notes", "ta_window", "ta_entry", "ta_liquid_contracts", "ta_other_side_liquid_contracts",
                             "ta_contract", "ta_contract_is_labs", "ta_contract_tier", "ta_runway", "ta_cost_per_contract", "ta_over_cap",
                             "ta_first_target_return_pct", "ta_first_target_net_usd", "ta_first_target_exit_date", "ta_full_target_return_pct",
                             "ta_half_move_return_pct", "ta_late_return_pct", "ta_iv_down_return_pct", "ta_stall_return_pct", "ta_stop_return_pct",
                             "ta_needs_2x", "ta_needs_5x", "ta_needs_10x", "ta_best_illiquid_contract", "ta_basis"]
EXTRA_COLUMNS = EXTRA_COLUMNS + TRIAGE_ASSESSMENT_COLUMNS
# The Lab's research watchlist (Codex lab_convexity_v1), shown as a label on the row (ACK 25 Nov 2026,
# Enhancements\LANEB_WATCHLIST_FLAGS_DESIGN_20261125.md W1). The Lab owns membership: the five convexity_ fields are copied as
# published and nothing is re-screened here. It never moves or removes a row and is not entry permission.
WATCHLIST_COLUMNS = ["watchlist_state", "watchlist_group", "watchlist_screen_status", "watchlist_reasons", "watchlist_comparison",
                     "watchlist_restrictions", "watchlist_authority", "watchlist_note"]
# The last two (Codex D4, Lab revision c6028c10, 25 Nov 2026) say why a row is on or off the watchlist. A publication without
# them is REASON_NOT_PUBLISHED: no threshold or verification result is ever inferred from non-membership.
WATCHLIST_SOURCE = ["convexity_research_candidate", "convexity_watchlist_group", "convexity_comparison_state",
                    "convexity_restrictions_json", "convexity_handoff_authority", "convexity_screen_status",
                    "convexity_screening_reasons_json"]
WATCHLIST_UNVERIFIED = "EXCLUDED_UNVERIFIED_COMPARISON"
# The watchlist sheet (W2): the Lab's groups in the Lab's order, then the unverified names as their own group (ACK 25 Nov 2026).
WATCHLIST_SHEET_GROUPS = ["entry_ready", "review_only", "waiting", "payoff_unconfirmed"]
WATCHLIST_UNVERIFIED_NOTE = ("Not on the Lab's research watchlist: the Lab could not reproduce its saved payoff figure ({reasons}), so its "
                             "comparison is unverified and is never a verified payoff comparison. A research status only: not a verdict on "
                             "the trade, not entry permission.")
WATCHLIST_STATUS_NOTE = ("Not on the Lab's research watchlist. The Lab's screening status: {status} ({reasons}). A research status only: "
                         "not a verdict on the trade, not entry permission.")
WATCHLIST_MEMBER_NOTE = ("On the Lab's research watchlist: a payoff-shape screen on saved quotes. Research preparation only, "
                         "not entry permission. Restrictions are the Lab's research warnings, not gates.")
WATCHLIST_OTHER_NOTE = ("Not on the Lab's research watchlist. This is not a negative finding: the hand-off does not say why.")
EXTRA_COLUMNS = EXTRA_COLUMNS + WATCHLIST_COLUMNS


def watchlist_fields(lab: dict) -> dict:
    """The watchlist columns for one hand-off row. NOT_PUBLISHED when the publication predates the watchlist: a blank is
    never read as "not a member"."""
    out = {column: "" for column in WATCHLIST_COLUMNS}
    candidate = str(lab.get("convexity_research_candidate") or "").strip().lower()
    if candidate not in ("true", "false"):
        out["watchlist_state"] = "NOT_PUBLISHED"
        return out
    member = candidate == "true"

    def codes(field: str, empty: str) -> str:
        """A published JSON list of the Lab's codes, joined; `empty` for an empty list; UNREADABLE when it cannot be read."""
        try:
            values = json.loads(lab.get(field) or "")
            if not isinstance(values, list):
                raise ValueError("not a list")
            return "; ".join(str(value) for value in values) or empty
        except (TypeError, ValueError):
            return "UNREADABLE"

    status = str(lab.get("convexity_screen_status") or "").strip()
    out.update({"watchlist_state": "MEMBER" if member else "NOT_MEMBER",
                "watchlist_authority": str(lab.get("convexity_handoff_authority") or "").strip(),
                "watchlist_comparison": str(lab.get("convexity_comparison_state") or "").strip(),
                "watchlist_screen_status": status or "REASON_NOT_PUBLISHED",
                "watchlist_reasons": codes("convexity_screening_reasons_json", "UNREADABLE") if status else "REASON_NOT_PUBLISHED"})
    # A member's restrictions must be readable (never shown as none). A non-member's are shown when the Lab publishes them.
    if member or str(lab.get("convexity_restrictions_json") or "").strip():
        out["watchlist_restrictions"] = codes("convexity_restrictions_json", "NONE_RECORDED")
    if member:
        out["watchlist_group"], out["watchlist_note"] = str(lab.get("convexity_watchlist_group") or "").strip(), WATCHLIST_MEMBER_NOTE
    elif not status:
        out["watchlist_note"] = WATCHLIST_OTHER_NOTE
    else:
        template = WATCHLIST_UNVERIFIED_NOTE if status == WATCHLIST_UNVERIFIED else WATCHLIST_STATUS_NOTE
        out["watchlist_note"] = template.format(status=status, reasons=out["watchlist_reasons"])
    return out


class WatchlistNotPublished(Exception):
    """The hand-off's Lab publication predates the research watchlist: there is nothing to list."""


def _plain(value) -> str:
    """A number without a trailing .0, a list joined, None as blank."""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "; ".join(str(v) for v in value)
    if isinstance(value, float) and value == int(value):
        return str(int(value))
    return str(value)


def assessment_fields(lab: dict) -> dict:
    """The Evening assessment columns for one hand-off (or frozen) row. Blank, with ea_state NOT_PUBLISHED, when the
    publication predates the assessment."""
    out = {column: "" for column in ASSESSMENT_COLUMNS}
    for column in ASSESSMENT_COPIED + CLOCK_COLUMNS:
        out[column] = _plain(lab.get(column))
    if not str(lab.get("evening_assessment_version") or "").strip():
        blank = {column: "" for column in ASSESSMENT_COLUMNS}
        blank["ea_state"] = "NOT_PUBLISHED"
        return blank
    out["ea_state"] = "PUBLISHED"
    if any(out[column] for column in CLOCK_COLUMNS):
        out["ea_clock_note"] = ("history of first observed +20% / +30% net profit on this exact contract family; counts are descriptive, not a probability "
                                "or a forecast; blank means no evidence, never zero")
    try:
        body = json.loads(lab.get("evening_assessment_json") or "")
        if not isinstance(body, dict):
            raise ValueError("not an object")
    except (TypeError, ValueError):
        out["ea_state"] = "UNREADABLE"
        return out
    iv = body.get("iv_intelligence") if isinstance(body.get("iv_intelligence"), dict) else {}
    out.update({"ea_run_id": _plain(body.get("run_id")), "ea_reference_session": _plain(body.get("reference_session")),
                "ea_quote_timestamp_utc": _plain(body.get("quote_timestamp_utc")), "ea_contract_symbol": _plain(body.get("contract_symbol")),
                "ea_contract_state": _plain(body.get("contract_state")), "ea_contract_limitations": _plain(body.get("contract_limitations")),
                "ea_planned_hold_sessions": _plain(body.get("planned_trading_hold_sessions")),
                "ea_arrival_q50_sessions": _plain(body.get("arrival_q50_sessions")), "ea_expiry_sessions": _plain(body.get("expiry_sessions")),
                "ea_card_target_q50_level": _plain(body.get("target")), "ea_invalidation": _plain(body.get("invalidation")),
                "ea_execution_validation": _plain(body.get("execution_validation")), "ea_authority": _plain(body.get("authority")),
                "ea_iv_rank": _plain(iv.get("iv_rank")), "ea_iv_percentile": _plain(iv.get("iv_percentile")), "ea_iv_vs_hv": _plain(iv.get("iv_vs_hv")),
                "ea_iv_history_state": _plain(iv.get("iv_history_state"))})
    # Target roles (Codex evening_target_roles_v1): the canonical price and state; the legacy alias only for an older revision
    targets = body.get("targets") if isinstance(body.get("targets"), dict) else None
    if targets:
        first, full = targets.get("first_target") or {}, targets.get("full_target") or {}
        out.update({"ea_first_target": _plain(first.get("price")) if first.get("state") == "AVAILABLE" else "",
                    "ea_first_target_state": _plain(first.get("state")),
                    "ea_full_target": _plain(full.get("price")) if full.get("state") == "AVAILABLE" else "",
                    "ea_full_target_state": _plain(full.get("state")), "ea_full_target_valuation": _plain(full.get("valuation_state")),
                    "ea_target_naming": f"{first.get('label') or 'First target'} = {first.get('source_field') or 'anticipated_level_q50'}; "
                                        f"{full.get('label') or 'Full target'} = {full.get('source_field') or 'anticipated_level'}"})
    else:
        legacy = _number(body.get("target"))
        out.update({"ea_first_target": _plain(body.get("target")) if legacy is not None and legacy > 0 else "",
                    "ea_first_target_state": "LEGACY_TARGET_ALIAS" if legacy is not None and legacy > 0 else "UNASSESSED_MISSING_OR_INVALID"})
    roles = {s.get("target_role") for s in body.get("scenarios") or [] if isinstance(s, dict) and s.get("target_role")}
    out["ea_case_target_role"] = "; ".join(sorted(roles))
    priced = [s for s in body.get("scenarios") or [] if isinstance(s, dict) and s.get("state") == "CONDITIONAL_NOT_FORECAST"
              and s.get("net_return_fraction") is not None]
    if not priced:
        return out
    hold = _number(body.get("planned_trading_hold_sessions"))
    checkpoints = sorted({s["checkpoint_sessions"] for s in priced})
    at_or_before = [c for c in checkpoints if hold is not None and c <= hold]
    chosen = at_or_before[-1] if at_or_before else checkpoints[-1]
    cases = {s["scenario"]: s for s in priced if s["checkpoint_sessions"] == chosen}
    for name, column in ASSESSMENT_CASES.items():
        if name in cases:
            out[column] = f"{cases[name]['net_return_fraction'] * 100:.1f}"
    first = cases.get("TARGET_IF_REACHED") or next(iter(cases.values()))
    out["ea_case_sessions"], out["ea_case_exit_date"] = _plain(chosen), _plain(first.get("exit_date"))
    out["ea_entry_cost_per_contract"] = _plain(first.get("entry_cost_per_contract"))
    if cases.get("TARGET_IF_REACHED", {}).get("net_pnl_per_contract") is not None:
        out["ea_target_net_usd"] = f"{cases['TARGET_IF_REACHED']['net_pnl_per_contract']:.2f}"
    where = ("the planned hold" if hold is not None and chosen == hold else
             f"the last priced checkpoint at or before the planned hold of {_plain(hold)} sessions" if at_or_before else
             f"the last priced checkpoint (the planned hold of {_plain(hold)} sessions is not priced)")
    out["ea_case_basis"] = (f"the card's own published cases at {_plain(chosen)} sessions, {where}; net return on what was paid, per contract, after the "
                            "spread and fees; each is conditional on the stated level and date and is not a forecast or a probability")
    return out
_MATRIX_SETTINGS: dict = {}

JUDGEMENT_COLUMNS = ["money_map_place", "trigger", "half_target", "level", "invalidation", "key_level", "entry_criterion", "kill",
                     "events_read", "contract_why", "narrative_catalyst", "prev_session_status", "cluster", "cluster_role",
                     "main_challenge", "rank_reason", "earnings_in_q80", "w52_check"]
DECISION_COLUMNS = ["decision", "decision_reason", "contract_taken", "entry_type", "entry_time", "entry_premium", "exit_time",
                    "exit_premium"]
LIVE_QUOTE_COLUMNS = ["chase_state", "earnings_tastytrade", "contract_quote", "contract_spread_pct", "ret_at_half_target_at_ask",
                      "pays_at_half_target", "price_line_max_pay_plus20", "trigger_state", "contract_bid", "contract_ask",
                      "contract_oi", "contract_tier", "counter_ticket", "live_price_1536Z", "quote_clock"]
MACRO_COLUMNS = ["money_tag", "macro_sector_agreement", "macro_scenario_ids", "macro_kill_switch", "sector_check"]
PACK_COLUMNS = ["atr14", "hi15", "lo15", "sma20", "sma50", "hi52w", "lo52w", "rel5_vs_spy", "rel20_vs_spy"]
FOLDER_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
OPPOSITE = {"CALL": "PUT", "PUT": "CALL"}


def _read_csv(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _number(value) -> float | None:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _fmt(value: float, places: int = 2) -> str:
    return f"{value:.{places}f}"


def pack_levels(pack_zip: Path, ticker: str) -> dict:
    """Measured levels from the pack's daily bars. Every value is from the bars; a short history leaves that value blank."""
    with zipfile.ZipFile(pack_zip) as archive:
        names = archive.namelist()
        bars_name = next((n for n in names if n.endswith("prices_ohlcv_daily.csv")), None)
        bench_name = next((n for n in names if n.endswith("prices_benchmarks.csv")), None)
        if not bars_name:
            return {}
        bars = [r for r in csv.DictReader(io.StringIO(archive.read(bars_name).decode("utf-8-sig")))
                if str(r.get("ticker", ticker)).upper() == ticker.upper()]
        bench = list(csv.DictReader(io.StringIO(archive.read(bench_name).decode("utf-8-sig")))) if bench_name else []
    bars = sorted((r for r in bars if _number(r.get("close")) is not None), key=lambda r: r["trading_date"])
    if not bars:
        return {}
    high = [_number(r.get("high")) for r in bars]
    low = [_number(r.get("low")) for r in bars]
    close = [_number(r.get("close")) for r in bars]
    out = {"pack_as_of": bars[-1]["trading_date"]}
    ranges = [max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
              for i in range(1, len(bars)) if None not in (high[i], low[i], close[i - 1])]
    if len(ranges) >= 14:
        out["atr14"] = _fmt(sum(ranges[-14:]) / 14)                      # mean true range of the last 14 sessions
    if len(bars) >= 15 and None not in high[-15:] + low[-15:]:
        out["hi15"], out["lo15"] = _fmt(max(high[-15:])), _fmt(min(low[-15:]))
    for name, window in (("sma20", 20), ("sma50", 50)):
        if len(close) >= window:
            out[name] = _fmt(sum(close[-window:]) / window)
    if len(bars) >= 252 and None not in high[-252:] + low[-252:]:
        out["hi52w"], out["lo52w"] = _fmt(max(high[-252:])), _fmt(min(low[-252:]))
    spy = {r["trading_date"]: _number(r.get("close")) for r in bench if str(r.get("ticker", "")).upper() == "SPY"}
    dates = [r["trading_date"] for r in bars]
    for name, window in (("rel5_vs_spy", 5), ("rel20_vs_spy", 20)):
        if len(close) > window and spy.get(dates[-1]) and spy.get(dates[-1 - window]):
            own = close[-1] / close[-1 - window] - 1
            market = spy[dates[-1]] / spy[dates[-1 - window]] - 1
            out[name] = _fmt((own - market) * 100, 1)                    # percentage points against SPY
    return out


def earlier_card(handoff_root: Path, ticker: str, session: str) -> dict:
    """The newest decision file for the name in a hand-off folder dated before the session."""
    best: tuple[str, dict] | None = None
    root = Path(handoff_root)
    for folder in (root.iterdir() if root.is_dir() else []):
        found = FOLDER_DATE.search(folder.name)
        path = folder / "decisions" / f"{ticker}.json"
        if not found or found.group(1) >= session or not path.is_file():
            continue
        try:
            card = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(card, dict) and (best is None or found.group(1) > best[0]):
            best = (found.group(1), card)
    if best is None:
        return {}
    return {"prev_card_date": best[0], "prev_card_side": str(best[1].get("card_side") or ""),
            "prev_card_url": str(best[1].get("artifact_url") or ""), "prev_card_decision": str(best[1].get("decision") or "")}


def _prefill_row(lab: dict, rank: int, macro: dict | None, levels: dict | None, card: dict, lab_revision: str, *,
                 assessment: dict | None = None) -> dict:
    row = {column: "" for column in TRIAGE_COLUMNS + EXTRA_COLUMNS + TAIL_COLUMNS}
    gaps: list[str] = []
    ticker = str(lab.get("ticker") or "").upper().strip()
    direction = str(lab.get("direction") or "").upper().strip()
    side = direction if direction in OPPOSITE else ""
    contract = str(lab.get("contract_symbol") or "").strip()
    volume = _number(lab.get("lb_dollar_volume_20d_usd"))
    row.update({
        "deep_mine_rank": str(rank), "ticker": ticker, "batch": str(lab.get("lb_batch") or ""),
        "ledger_id": str(lab.get("lb_ledger_id") or ""), "side": side,
        "handoff_state": str(lab.get("thesis__readiness") or ""),
        "timeframe": str(lab.get("trade_lane_setup") or "").split("|")[0],
        "handoff_sector_etf": str(lab.get("sector_etf") or "").strip() or "NO_ETF",
        "trade_contract": contract, "handoff_best_contract": contract, "lab_contract": contract,
        "lab_rank": str(lab.get("lab_rank") or ""), "lab_verdict": str(lab.get("lab_verdict") or ""),
        "lab_monetisability_state": str(lab.get("monetisation_state") or ""),
        "lab_opportunity_tier": str(lab.get("lb_saved_gate") or ""),
        "split_lane_change": (f"window {lab.get('lb_window_flag') or '-'}; time fit {lab.get('lb_time_fit') or '-'}; "
                              f"gate {lab.get('lb_saved_gate') or '-'}; group {lab.get('lb_group') or '-'} {lab.get('lb_group_role') or ''}").strip(),
        "lab_revision": lab_revision,
        "target": str(lab.get("anticipated_level") or ""), "first_profit": str(lab.get("anticipated_level_q50") or ""),
        "stock_dollar_volume_20d_musd": _fmt(volume / 1e6, 1) if volume is not None else "",
        "counter_side": OPPOSITE.get(side, ""), "prev_close_1117": str(lab.get("signal_price") or ""),
        "handoff_side": direction, "side_change": "N" if side else "",
        "trig_v": str(lab.get("thesis_trigger_level") or ""), "stop_v": str(lab.get("invalidation_price") or ""),
        "half_v": str(lab.get("anticipated_level_q50") or ""), "inval_v": str(lab.get("invalidation_price") or ""),
        "lab_saved_bid": str(lab.get("contract_bid") or ""), "lab_saved_ask": str(lab.get("contract_ask") or ""),
        "lab_saved_oi": str(lab.get("contract_oi") or ""), "lab_saved_quote_tier": str(lab.get("quote_tier") or ""),
        "lab_earnings_date": str(lab.get("earnings_date") or ""), "lb_focus": str(lab.get("lb_focus") or ""),
        "priority_card": "Y" if card else "N",
        "lb_trigger_age": str(lab.get("lb_trigger_age") or "").strip(), "lb_runway_note": str(lab.get("lb_runway_note") or "").strip(),
        "trigger_age_flag": "TRIGGER_AGE_EXCEEDS_Q50" if str(lab.get("lb_runway_note") or "").startswith("TRIGGER_AGE") else "",
    })
    row.update(card)
    if side:
        fired = str(lab.get("thesis_event_state") or "").upper() == "ACTIVATED"
        row["trig_kind"] = "fired" if fired else ("above" if side == "CALL" else "below")
        row["stop_dir"] = "below" if side == "CALL" else "above"
    else:
        gaps.append("NO_SINGLE_SIDE")
    if not contract:
        gaps.append("NO_LAB_CONTRACT")
    if not row["trig_v"]:
        gaps.append("NO_LAB_TRIGGER_LEVEL")
    if macro is None:
        gaps.append("MACRO_CONTEXT_MISSING")
    elif not macro:
        gaps.append("MACRO_CONTEXT_ROW_MISSING")
    else:
        row.update({column: str(macro.get(column) or "") for column in MACRO_COLUMNS})
    if levels is None:
        gaps.append("PACK_MISSING")
    else:
        row.update({column: levels.get(column, "") for column in PACK_COLUMNS + ["pack_as_of"]})
        short = [column for column in PACK_COLUMNS if not levels.get(column)]
        if short:
            gaps.append("PACK_SHORT_HISTORY:" + "+".join(short))
    if not _TRIGGER_RULES:
        _TRIGGER_RULES.update(trigger_rules.load_rules())
    trigger_level, stop_level = _number(row["trig_v"]), _number(row["stop_v"])
    if side and trigger_level is not None:
        row["trigger_basis"] = _TRIGGER_RULES["entry"]["default_trigger_basis"]
        row["entry_wording"] = trigger_rules.entry_wording(side, trigger_level, _TRIGGER_RULES)
    if side and stop_level is not None:
        row["stop_basis"] = _TRIGGER_RULES["stop"]["default_stop_basis"]
        row["stop_buffer_atr"] = f"{_TRIGGER_RULES['stop']['buffer_atr']:g}"
        row["stop_wording"] = trigger_rules.stop_wording(side, stop_level, _TRIGGER_RULES)
        line = trigger_rules.stop_line(side, stop_level, (levels or {}).get("atr14"), _TRIGGER_RULES)
        row["stop_line"] = "" if line is None else _fmt(line)        # blank without a measured ATR14: never a guessed buffer
    # Lane B's triage assessment: None = the sheet was not built; {} = built, but this name is not on it
    if assessment is None:
        row["ta_state"] = "NOT_BUILT"
    elif not assessment:
        row["ta_state"] = "NOT_ASSESSED"
    else:
        row.update({column: str(assessment.get(column) or "") for column in TRIAGE_ASSESSMENT_COLUMNS})
    evening = assessment_fields(lab)
    row.update(evening)
    row.update(watchlist_fields(lab))
    if evening["ea_state"] == "PUBLISHED" and evening["ea_first_target_state"] not in ("AVAILABLE", "LEGACY_TARGET_ALIAS"):
        gaps.append("FIRST_TARGET_UNASSESSED")
    if evening["ea_contract_symbol"] and contract and evening["ea_contract_symbol"].replace(" ", "") != contract.replace(" ", ""):
        gaps.append("EVENING_ASSESSMENT_CONTRACT_DIFFERS")
    if not _MATRIX_SETTINGS:
        _MATRIX_SETTINGS.update(multiple_matrix.load_settings())
    quote_day = lab.get("contract_calendar_dte_reference_date") or lab.get("contract_trading_dte_reference_date")
    matrix = multiple_matrix.from_lab_row(lab, _MATRIX_SETTINGS, as_of=quote_day, atr14=(levels or {}).get("atr14"))
    row.update(matrix)
    if matrix["mm_state"] != "OK" and contract:
        gaps.append("MULTIPLE_MATRIX:" + matrix["mm_state"])
    if side and contract:
        row["mm_other_side"] = (f"{OPPOSITE[side]}: no contract on the hand-off, so not priced here; price it from the live chain "
                                "in the deep dive (multiple_matrix.py)")
    row["prefill_gaps"] = ";".join(gaps)
    row["prefill_state"] = "PREFILLED_BY_CODE: judgement, decision and live-quote columns are blank"
    return row


def build_prefill(folder: Path, session: str, *, batches: list[int], packs_folder: Path | None, handoff_root: Path,
                  _watchlist: bool = False, _queue: dict | None = None) -> dict[int, list[dict]]:
    """{batch number: prefilled rows in the Lab order} for one hand-off folder. Reads files only; writes nothing."""
    folder = Path(folder)
    handoff = folder / "handoff.csv"
    if not handoff.is_file():
        raise FileNotFoundError(f"no handoff.csv in {folder}: build the hand-off first")
    lab_rows = _read_csv(handoff)
    receipt_path = folder / "receipt.json"
    lab_revision = ""
    if receipt_path.is_file():
        lab_revision = str(json.loads(receipt_path.read_text(encoding="utf-8-sig")).get("lab_revision") or "")
    macro_path = folder / f"triage_macro_context_{session}.csv"
    macro_by_id = {r.get("ledger_id"): r for r in _read_csv(macro_path)} if macro_path.is_file() else None
    assessment_path = folder / f"triage_assessment_{session}.csv"
    assessed = {r.get("ledger_id"): r for r in _read_csv(assessment_path)} if assessment_path.is_file() else None
    def prefilled(members: list[dict]) -> list[dict]:
        rows = []
        for rank, lab in enumerate(members, 1):
            ticker = str(lab.get("ticker") or "").upper().strip()
            pack_zip = Path(packs_folder) / f"{ticker}_pack.zip" if packs_folder else None
            levels = None
            if pack_zip is not None and pack_zip.is_file():
                try:
                    levels = pack_levels(pack_zip, ticker)
                except (OSError, zipfile.BadZipFile, KeyError, ValueError):
                    levels = None
            macro = None if macro_by_id is None else (macro_by_id.get(lab.get("lb_ledger_id")) or {})
            rows.append(_prefill_row(lab, rank, macro, levels, earlier_card(handoff_root, ticker, session), lab_revision,
                                     assessment=None if assessed is None else (assessed.get(lab.get("lb_ledger_id")) or {})))
        return rows

    order = lambda r: _number(r.get("lb_order")) or 0   # noqa: E731
    if _queue is not None:
        # Queue batches (ACK 25 Nov 2026): the names of a triage-queue batch, in the queue's order, by the same row builder.
        by_id = {r.get("lb_ledger_id"): r for r in lab_rows}
        queued: dict[int, list[dict]] = {}
        for batch, items in _queue.items():
            members = [(by_id[item["ledger_id"]], item) for item in items if item.get("ledger_id") in by_id]
            rows = prefilled([lab for lab, _ in members])
            for row, (_, item) in zip(rows, members):
                row.update({column: str(item.get(column) or "") for column in QUEUE_COLUMNS})
            queued[batch] = rows
        return queued
    if _watchlist:
        # The watchlist sheet: the Lab's members by the Lab's group, then the names whose payoff the Lab could not reproduce.
        # Membership and status are read as published; the order inside a group is the Lab's. Nothing is re-screened.
        facts = [(lab, watchlist_fields(lab)) for lab in lab_rows]
        if all(f["watchlist_state"] == "NOT_PUBLISHED" for _, f in facts):
            raise WatchlistNotPublished(f"the Lab publication behind {folder} has no research watchlist fields")
        chosen = []
        for lab, f in facts:
            group = (f["watchlist_group"] if f["watchlist_state"] == "MEMBER" else
                     "payoff_unconfirmed" if f["watchlist_screen_status"] == WATCHLIST_UNVERIFIED else None)
            if group is not None:
                place = WATCHLIST_SHEET_GROUPS.index(group) if group in WATCHLIST_SHEET_GROUPS else len(WATCHLIST_SHEET_GROUPS) - 0.5
                chosen.append((place, order(lab), group, lab))
        chosen.sort(key=lambda item: item[:2])
        rows = prefilled([lab for *_, lab in chosen])
        for row, (_, _, group, _) in zip(rows, chosen):
            row["watchlist_sheet_group"] = group
        reasons_published = any(f["watchlist_screen_status"] not in ("", "REASON_NOT_PUBLISHED") for _, f in facts)
        return {0: rows, "reasons_published": reasons_published}   # type: ignore[dict-item]
    out: dict[int, list[dict]] = {}
    for batch in batches:
        out[batch] = prefilled(sorted((r for r in lab_rows if str(r.get("lb_batch") or "").strip() == str(batch)), key=order))
    return out


# The triage queue's columns on a queue prefill (Enhancements/LANEB_TRIAGE_QUEUE_DESIGN_20261125.md Q4). The queue is owned by
# triage_assessment.py (triage_queue_<session>.csv); this file only reads it.
QUEUE_COLUMNS = ["queue_order", "queue_section", "queue_batch", "queue_triage", "queue_reason"]


def read_queue(folder: Path, session: str) -> dict[int, list[dict]]:
    """{queue batch: its rows in queue order} from triage_queue_<session>.csv. NOT_QUEUED names are in no batch."""
    path = Path(folder) / f"triage_queue_{session}.csv"
    if not path.is_file():
        raise FileNotFoundError(f"no {path.name} in {folder}: run triage_assessment.py (or avs_day.ps1 evening) first")
    batches: dict[int, list[dict]] = {}
    for row in _read_csv(path):
        if str(row.get("queue_batch") or "").strip().isdigit():
            batches.setdefault(int(row["queue_batch"]), []).append(row)
    for rows in batches.values():
        rows.sort(key=lambda r: _number(r.get("queue_order")) or 0)
    return batches


def build_queue_prefill(folder: Path, session: str, *, batches: list[int], packs_folder: Path | None, handoff_root: Path) -> dict[int, list[dict]]:
    """{queue batch: prefilled rows in queue order}. A batch the queue does not hold is an empty list. Reads files only."""
    queue = read_queue(folder, session)
    return build_prefill(folder, session, batches=[], packs_folder=packs_folder, handoff_root=handoff_root,
                         _queue={batch: queue.get(batch, []) for batch in batches})


def write_queue_prefill(prefill: dict[int, list[dict]], out_folder: Path, session: str) -> list[Path]:
    """triage_prefill_q<N>_<session>.csv per queue batch and triage_prefill_queue_<session>.md."""
    out_folder = Path(out_folder)
    out_folder.mkdir(parents=True, exist_ok=True)
    paths, lines = [], []
    for batch, rows in sorted(prefill.items()):
        if not rows:
            lines.append(f"- Queue batch {batch}: not in the queue; nothing written.")
            continue
        path = out_folder / f"triage_prefill_q{batch}_{session}.csv"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=TRIAGE_COLUMNS + EXTRA_COLUMNS + QUEUE_COLUMNS + TAIL_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        paths.append(path)
        missing = sum(1 for r in rows if "PACK_MISSING" in r["prefill_gaps"])
        lines.append(f"- Queue batch {batch}: {len(rows)} names, section {rows[0]['queue_section']}, triage {rows[0]['queue_triage']}"
                     + (f"; {missing} without a pack" if missing else "") + ".")
    note = [
        f"# Triage prefill for the triage queue, session {session}", "",
        f"{VERSION}, written {datetime.now().strftime('%Y-%m-%d %H:%M')} local. The queue is the triage assessment's own order cut into "
        f"sections (triage_queue_{session}.md): it adds no order and no score, removes no name, changes no Lab verdict, rank, side or contract "
        "and is not permission to enter. Each row is built by the same code as a Lab batch prefill "
        f"(see triage_prefill_{session}.md for where every column comes from). The batch column is still the name's Lab batch; "
        "queue_batch is its place in the queue.", "",
        "## What is in each queue batch", "", *lines, "",
        "## The two kinds of triage", "",
        "- **FULL** (section TRADEABLE): the full triage: judgement, the live quote, pays at the first target, the deep-dive prompt.",
        "- **TRIGGER_WATCH** (section WAITING): the trigger has not fired. Write the entry criterion, the level, what cancels it (kill) and "
        "the contract to price when it fires. The live-quote columns stay blank and say so: a live contract quote today says little about "
        "the quote on the day the trigger fires. Saved quotes and the ta_ columns are still on the row.", "",
        "## To finish a queue batch", "",
        f"Save the completed batch as queue<N>_triage_{session}.csv with the first 84 columns in the same order (the extra columns may stay). "
        "The triage check reads that file name, never this prefill.", ""]
    note_path = out_folder / f"triage_prefill_queue_{session}.md"
    note_path.write_text("\n".join(note), encoding="utf-8")
    return paths + [note_path]


class WatchlistSheet(list):
    """The watchlist sheet's rows; reasons_published is False when the Lab publication predates the screening status."""
    reasons_published = True


def build_watchlist(folder: Path, session: str, *, packs_folder: Path | None, handoff_root: Path) -> WatchlistSheet:
    """The watchlist sheet for one hand-off folder: every member, then the unverified names. Reads files only."""
    built = build_prefill(folder, session, batches=[], packs_folder=packs_folder, handoff_root=handoff_root, _watchlist=True)
    sheet = WatchlistSheet(built[0])
    sheet.reasons_published = bool(built["reasons_published"])
    return sheet


def write_watchlist(rows: list[dict], out_folder: Path, session: str) -> list[Path]:
    """watchlist_prefill_<session>.csv, watchlist_<session>.md and watchlist_tickers_<session>.txt in the watchlist folder."""
    out_folder = Path(out_folder)
    out_folder.mkdir(parents=True, exist_ok=True)
    columns = TRIAGE_COLUMNS + EXTRA_COLUMNS + ["watchlist_sheet_group"] + TAIL_COLUMNS
    sheet = out_folder / f"watchlist_prefill_{session}.csv"
    with sheet.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    members = [r for r in rows if r["watchlist_state"] == "MEMBER"]
    unverified = [r for r in rows if r["watchlist_sheet_group"] == "payoff_unconfirmed"]
    reasons_published = getattr(rows, "reasons_published", True)
    by_group = {g: sum(1 for r in members if r["watchlist_sheet_group"] == g) for g in WATCHLIST_SHEET_GROUPS[:-1]}
    restrictions: dict[str, int] = {}
    for r in members:
        for code in filter(None, r["watchlist_restrictions"].split("; ")):
            restrictions[code] = restrictions.get(code, 0) + 1
    names = lambda group: " ".join(r["ticker"] for r in group)   # noqa: E731
    tickers = out_folder / f"watchlist_tickers_{session}.txt"
    tickers.write_text(
        f"# Lab research watchlist, session {session}. Packs are built on request (ACK 25 Nov 2026).\n"
        f"# Members ({len(members)}):\n"
        + (f".\\data\\scratch\\workaround\\avs_day.ps1 packs -Tickers {names(members)}\n" if members else "# none\n")
        + f"# Payoff unconfirmed ({len(unverified) if reasons_published else 'NOT_PUBLISHED'}): a separate choice\n"
        + (f".\\data\\scratch\\workaround\\avs_day.ps1 packs -Tickers {names(unverified)}\n" if unverified else "# none\n"), encoding="utf-8")
    note = [
        f"# Lab research watchlist, session {session}", "",
        f"{VERSION}, written {datetime.now().strftime('%Y-%m-%d %H:%M')} local. Built by code from the Lab hand-off. The Lab owns the "
        "watchlist: membership, groups, status, reasons and restrictions are copied as published and nothing is re-screened here.", "",
        "**Research preparation only, not entry permission.** The sheet is a second view: every name keeps its place in the Lab "
        "batches (the batch column), and no Lab rank, verdict, side or contract changes.", "",
        "## Counts", "",
        f"- Members: {len(members)} (" + ", ".join(f"{g} {n}" for g, n in by_group.items()) + ")",
        f"- Payoff unconfirmed: {len(unverified) if reasons_published else 'NOT_PUBLISHED'}"
        + ("" if reasons_published else " (this Lab publication does not say why a name is off the watchlist; none is inferred)"),
        "- Members' restrictions (the Lab's research warnings, not gates): "
        + (", ".join(f"{k} {v}" for k, v in sorted(restrictions.items())) or "none"), "",
        "## The groups, in the order of the sheet", "",
        "- **entry_ready, review_only, waiting:** the Lab's own groups, in the Lab's order inside each group.",
        "- **payoff_unconfirmed:** not members. The Lab could not reproduce its saved payoff figure for these names, so the "
        "Lab's comparison is unverified: it is never a verified payoff comparison and is not shown here. They are listed so they "
        "can be reviewed, and they are never counted as members. Lane B's own net returns (the ta_ columns) are worked out "
        "separately from the saved quotes.", "",
        "## Columns", "",
        "The same columns as a batch prefill (see triage_prefill_<session>.md for where each came from), plus "
        "watchlist_sheet_group. deep_mine_rank is the position on this sheet.", "",
        "## To triage the sheet", "",
        f"Use the TRIAGE WATCHLIST prompt in STANDARD_PROMPTS.md. Save the result as watchlist_triage_{session}.csv in this folder. "
        f"Packs are built on request: the lines are in {tickers.name}.", ""]
    note_path = out_folder / f"watchlist_{session}.md"
    note_path.write_text("\n".join(note), encoding="utf-8")
    return [sheet, note_path, tickers]


def write_prefill(prefill: dict[int, list[dict]], out_folder: Path, session: str) -> list[Path]:
    out_folder = Path(out_folder)
    out_folder.mkdir(parents=True, exist_ok=True)
    paths, counts = [], []
    for batch, rows in sorted(prefill.items()):
        path = out_folder / f"triage_prefill_b{batch}_{session}.csv"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=TRIAGE_COLUMNS + EXTRA_COLUMNS + TAIL_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        paths.append(path)
        gaps: dict[str, int] = {}
        for row in rows:
            for gap in filter(None, row["prefill_gaps"].split(";")):
                gaps[gap.split(":")[0]] = gaps.get(gap.split(":")[0], 0) + 1
        counts.append(f"- Batch {batch}: {len(rows)} names. Gaps: " + (", ".join(f"{k} {v}" for k, v in sorted(gaps.items())) or "none"))
    note = [
        f"# Triage prefill, session {session}", "",
        f"{VERSION}, written {datetime.now().strftime('%Y-%m-%d %H:%M')} local. Built by code from files on disk. It reads no broker "
        "and never invents a value: a blank means the files did not hold it.", "",
        "## What is in each batch", "", *counts, "",
        "## Filled by code, and from where", "",
        "- **Lab hand-off (as written, never rounded):** ticker, batch, ledger_id, side and handoff_side (the Lab's side), handoff_state, "
        "timeframe, handoff_sector_etf, trade_contract and lab_contract (the Lab's contract), lab_rank, lab_verdict, "
        "lab_monetisability_state, lab_opportunity_tier, split_lane_change, lab_revision, target, first_profit, "
        "stock_dollar_volume_20d_musd, prev_close_1117, lb_focus.",
        "- **Board macro context, word for word:** " + ", ".join(MACRO_COLUMNS) + ".",
        "- **Ticker pack, measured from daily bars:** " + ", ".join(PACK_COLUMNS) + " (pack_as_of gives the last bar).",
        "- **Numbers for the board:** trig_kind, trig_v, stop_dir, stop_v, half_v, inval_v (the Lab's levels). trig_lo and trig_hi are "
        "for a zone and are left for the chat.",
        "- **What the Lab's contract needs for 2x, 5x and 10x (AVS-ENH E-02, E-03, E-08):** " + ", ".join(MATRIX_COLUMNS) + ". "
        "Priced by the shared valuation engine from the Lab's saved quote and saved IV: bought at the ask plus the opening fee, sold at the "
        "model value less half the spread and the closing fee, IV stressed 0.8x and 1.25x. It is a "
        "possibility grid: it says what move, IV change and time a multiple needs, not how likely that is. Re-run it on the live "
        "quote before a ticket. mm_state says why a row has no numbers.",
        "- **Entry and stop by the any-time rule (ACK 22 Nov 2026):** " + ", ".join(TRIGGER_RULE_COLUMNS) + ". An entry is the level "
        "crossed at any time in the session and accepted (2 consecutive 5-minute closes beyond it, or a retest from the other side "
        "that holds); a limit placed before the trigger needs no acceptance. A stop acts intraday at the level plus 0.25 ATR14 "
        "(stop_line; blank when the pack has no ATR14). Do not write a 15:50 ET or close condition; a close-based stop needs "
        "stop_basis close and a written reason.",
        "- **The Evening assessment (information only):** " + ", ".join(ASSESSMENT_COLUMNS[:9]) + " and the ea_ and monetisation_ columns. "
        "The route is a label on the row: it never removes or re-orders a name, and it is not permission to enter. ea_state NOT_PUBLISHED means "
        "this Lab publication predates the assessment; nothing is inferred from the verdict. The ea_*_return_pct columns are the card's own "
        "costed cases, read as published: conditional on the stated level and date, not forecasts. ea_card_target_q50_level is the card's "
        "target, which is the median level (this file's first_profit), not the far level in target. Blank profit-clock counts mean no "
        "evidence, never zero.",
        "- **Lane B's triage assessment (criteria: config\\triage_assessment_v1.json):** the ta_ columns. ta_state is Lane B's label for the "
        "name, ta_contract is the contract Lane B would choose from the saved quotes (trade_contract is still the Lab's), and the "
        "ta_*_return_pct columns are net returns on that contract from the shared valuation engine. ta_order is the assessment's order "
        "across all assessed names; the rows here stay in the Lab's order. These are saved-quote possibilities, not probabilities, and a "
        "label never removes a name. ta_state NOT_BUILT means the assessment has not been run for this session.",
        "- **The Lab's research watchlist (label only):** " + ", ".join(WATCHLIST_COLUMNS) + ". Copied from the Lab's convexity_ fields "
        "as published: the Lab owns the watchlist and nothing is re-screened here. watchlist_state is MEMBER, NOT_MEMBER or "
        "NOT_PUBLISHED (the Lab publication predates the watchlist; this is never read as not a member). It is research "
        "preparation only, not entry permission. It never moves or removes a row and is not a reason to re-order one; the "
        "restrictions are the Lab's research warnings, not gates. NOT_MEMBER is not a negative finding: the hand-off does not say why.",
        "- **Earlier card:** priority_card, prev_card_date, prev_card_side, prev_card_url, prev_card_decision.", "",
        "## Left blank for the chat: judgement", "",
        ", ".join(JUDGEMENT_COLUMNS) + ". Also deep_mine_rank (given here in the Lab order; re-order it and say why in rank_reason), "
        "side and trade_contract where the chat disagrees with the Lab (say why in contract_why and set side_change).", "",
        "## Left blank for the chat: needs a live quote", "",
        ", ".join(LIVE_QUOTE_COLUMNS) + ". The Lab's saved quote is in lab_saved_bid, lab_saved_ask, lab_saved_oi and "
        "lab_saved_quote_tier. It is a saved quote: never copy it into contract_bid or contract_ask. The Lab's earnings date is in "
        "lab_earnings_date; earnings_tastytrade is for the date checked on Tastytrade.", "",
        "## Left blank until the deep dive or ACK: decisions", "", ", ".join(DECISION_COLUMNS) + ".", "",
        "## To finish a batch", "",
        f"Save the completed batch as batch<N>_triage_{session}.csv with the first 84 columns in the same order (the extra columns may "
        "stay). The triage check reads that file name, never this prefill.", ""]
    note_path = out_folder / f"triage_prefill_{session}.md"
    note_path.write_text("\n".join(note), encoding="utf-8")
    return paths + [note_path]


def restamp_macro(folder: Path, session: str) -> dict:
    """Re-stamp the macro columns of every prefill already on disk from the newest macro context (ACK 25 Nov 2026).

    Only MACRO_COLUMNS change, joined by ledger_id. Every other value, every row, the row order and the header are kept;
    a row with no context row is left as it was and counted. No pack is rebuilt. The build the prefills now carry is
    written to prefill_macro_stamp_<session>.json. Files a chat wrote (triage files, cards) are never touched.
    """
    folder = Path(folder)
    context_csv = folder / f"triage_macro_context_{session}.csv"
    context_json = folder / f"triage_macro_context_{session}.json"
    if not context_csv.is_file():
        return {"skipped": f"no macro context for {session} in {folder}: nothing re-stamped", "files": {}}
    macro_by_id = {r.get("ledger_id"): r for r in _read_csv(context_csv)}
    built = None
    if context_json.is_file():
        try:
            built = json.loads(context_json.read_text(encoding="utf-8")).get("board", {}).get("built_at_utc")
        except ValueError:
            built = None
    files = sorted(folder.glob(f"triage_prefill_*_{session}.csv")) + sorted((folder / "watchlist").glob(f"watchlist_prefill_{session}.csv")) \
        + sorted((folder / "selection").glob(f"selection_v*_triage_prefill_{session}*.csv"))
    done: dict[str, dict] = {}
    for path in files:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            header = list(reader.fieldnames or [])
            rows = list(reader)
        if "ledger_id" not in header:
            done[path.name] = {"skipped": "no ledger_id column"}
            continue
        columns = [c for c in MACRO_COLUMNS if c in header]
        changed = tags = missing = 0
        for row in rows:
            macro = macro_by_id.get(row.get("ledger_id"))
            if not macro:
                missing += 1
                continue
            new = {c: str(macro.get(c) or "") for c in columns}
            if any(row.get(c, "") != new[c] for c in columns):
                changed += 1
                tags += "money_tag" in new and row.get("money_tag", "") != new["money_tag"]
                row.update(new)
        if changed:
            tmp = path.with_name(path.name + ".tmp")
            with tmp.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=header)
                writer.writeheader()
                writer.writerows(rows)
            os.replace(tmp, path)
        done[path.name] = {"rows": len(rows), "rows_changed": changed, "money_tag_changed": tags, "rows_without_context": missing}
    result = {"version": "prefill_macro_stamp_v1", "session": session, "board_built_at_utc": built,
              "stamped_local": datetime.now().strftime("%Y-%m-%d %H:%M"), "columns": MACRO_COLUMNS, "files": done}
    (folder / f"prefill_macro_stamp_{session}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--restamp-macro", action="store_true", help="re-stamp the macro columns of the prefills on disk from the newest macro context; nothing else changes")
    parser.add_argument("--session", help="session date YYYY-MM-DD (default: the session in today_context.json)")
    parser.add_argument("--folder", help="hand-off folder (default: the handoff in today_context.json, else handoff\\lab_<session>)")
    parser.add_argument("--batches", type=int, nargs="+", default=[1, 2, 3, 4])
    parser.add_argument("--packs-folder", help="default: data\\scratch\\ticker_packs\\<session>")
    parser.add_argument("--handoff-root", default=str(WORK / "handoff"))
    parser.add_argument("--out-folder", help="write here instead of the hand-off folder (replays)")
    parser.add_argument("--queue", type=int, nargs="+", help="queue batch numbers: prefill these batches of the triage queue (triage_queue_<session>.csv)")
    parser.add_argument("--watchlist", action="store_true", help="write the Lab research watchlist sheet into <hand-off>\\watchlist instead of the batch prefills")
    args = parser.parse_args(argv)
    context_path = WORK / "today_context.json"
    context = json.loads(context_path.read_text(encoding="utf-8-sig")) if context_path.is_file() else {}
    session = args.session or context.get("session")
    if not session:
        parser.error("no --session and no session in today_context.json")
    folder = Path(args.folder) if args.folder else (
        in_repo(context["handoff"]) if context.get("handoff") and context.get("session") == session
        else Path(args.handoff_root) / f"lab_{session}")
    packs = Path(args.packs_folder) if args.packs_folder else PACKS_ROOT / session
    if args.restamp_macro:
        result = restamp_macro(folder, session)
        if result.get("skipped"):
            print(f"{VERSION}: {result['skipped']}")
            return 0
        for name, info in result["files"].items():
            print(f"{VERSION}: re-stamped {name}: " + (info["skipped"] if "skipped" in info else
                  f"{info['rows_changed']} of {info['rows']} rows changed ({info['money_tag_changed']} money tags), {info['rows_without_context']} without a context row"))
        print(f"{VERSION}: prefills now carry board build {result['board_built_at_utc']} ({len(result['files'])} file(s))")
        return 0
    if args.queue:
        try:
            queued = build_queue_prefill(folder, session, batches=args.queue, packs_folder=packs if packs.is_dir() else None,
                                         handoff_root=Path(args.handoff_root))
        except FileNotFoundError as error:
            print(f"{VERSION}: {error}")
            return 2
        paths = write_queue_prefill(queued, Path(args.out_folder) if args.out_folder else folder, session)
        for batch, rows in sorted(queued.items()):
            print(f"{VERSION}: queue batch {batch}: " + (f"{len(rows)} names ({rows[0]['queue_section']}, {rows[0]['queue_triage']})" if rows else "not in the queue"))
        print(f"{VERSION}: wrote {len(paths)} file(s) to {paths[-1].parent}")
        if not packs.is_dir():
            print(f"WARNING: no packs folder {packs}: the pack columns are blank (run avs_day.ps1 packs -Queue N first)")
        return 0
    if args.watchlist:
        try:
            sheet = build_watchlist(folder, session, packs_folder=packs if packs.is_dir() else None, handoff_root=Path(args.handoff_root))
        except WatchlistNotPublished as error:
            print(f"{VERSION}: NOT_PUBLISHED: {error}. No watchlist sheet written.")
            return 0
        paths = write_watchlist(sheet, (Path(args.out_folder) if args.out_folder else folder) / "watchlist", session)
        members = sum(1 for r in sheet if r["watchlist_state"] == "MEMBER")
        print(f"{VERSION}: watchlist sheet: {members} members, {len(sheet) - members} payoff unconfirmed"
              + ("" if sheet.reasons_published else " (reasons NOT_PUBLISHED)") + f" -> {paths[0]}")
        return 0
    prefill = build_prefill(folder, session, batches=args.batches, packs_folder=packs if packs.is_dir() else None,
                            handoff_root=Path(args.handoff_root))
    paths = write_prefill(prefill, Path(args.out_folder) if args.out_folder else folder, session)
    for batch, rows in sorted(prefill.items()):
        filled = sum(1 for r in rows if not r["prefill_gaps"])
        print(f"{VERSION}: batch {batch}: {len(rows)} names, {filled} with no gap")
    print(f"{VERSION}: wrote {len(paths)} file(s) to {paths[-1].parent}")
    if not packs.is_dir():
        print(f"WARNING: no packs folder {packs}: the pack columns are blank (run avs_day.ps1 packs first)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
