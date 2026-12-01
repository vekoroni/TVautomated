#!/usr/bin/env python3
"""macro_state.json built by tested code (WP02, v1, 1 Dec 2026). Advisory labels only (rule 6): nothing here gates.

ACK approved 1 Dec 2026 (WP02 decisions 1-7). Design: Enhancements/fix_inbox_audit_20261201/
WP02_MACRO_STATE_AND_CONTEXT_ROOT_CAUSE_AND_DESIGN_20261201.md. Rules: config/macro_state_rules_v1.json.

Why: the scheduled triage was the only writer and stopped completing after 25 Nov, so every monitor run treated the
macro read as provisional. Now the thesis routine builds it each morning and every monitor run refreshes the values.

Inputs (each with one owner, read only):
  - kill-switch definitions and scenarios: the thesis's dropbox\\macro\\thesis\\macro_switches_<date>.json
  - regime, size multiplier, sector lead / avoid: dropbox\\macro\\macro_intelligence_latest.json (measured core)
  - current values: the monitor's live quotes (--values), else tastytrade_futures_latest.json and the measured core
Output: data\\scratch\\workaround\\macro_state.json with the keys its readers use (ticket_ready, collect_decisions,
check_triage, the monitors), plus a clock on every value, stale_sessions and overnight_move.

Run (a routine's sandbox, or by hand from the repo root):
    python data/scratch/workaround/macro_state_build.py --session 2026-12-02 [--values values.json] [--by "thesis 08:00"]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path

import position_state                      # one owner of the market-session count (config/position_exit_rules_v1.json)

VERSION = "macro_state_build_v1"
WORK = Path("data") / "scratch" / "workaround"
CONFIG_NAME = "macro_state_rules_v1.json"


def load_rules(path: Path | None = None) -> dict:
    if path is None:
        for parent in Path(__file__).resolve().parents:
            candidate = parent / "config" / CONFIG_NAME
            if candidate.exists():
                path = candidate
                break
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _num(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def _get(obj: dict, dotted: str):
    for key in dotted.split("."):
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def _sessions_after(start: str, end: date) -> int | None:
    """Market sessions after `start` up to and including `end` (0 when start is end)."""
    try:
        date.fromisoformat(str(start)[:10])
    except ValueError:
        return None
    return position_state._sessions_between(str(start)[:10], end, position_state.load_rules()) - 1


def _sectors(sector_bias) -> tuple[list[str], list[str]]:
    """'XLC_LEAD_LONG_XLY_LONG_XLK_SELECTIVE_XLE_AVOID' -> (['XLC', 'XLY'], ['XLE'])."""
    lead, avoid = [], []
    for etf, word in re.findall(r"([A-Z]{2,5})_(LEAD_LONG|LONG|SELECTIVE|AVOID|SHORT|UNDERWEIGHT)", str(sector_bias or "")):
        if word in ("LEAD_LONG", "LONG"):
            lead.append(etf)
        elif word in ("AVOID", "SHORT", "UNDERWEIGHT"):
            avoid.append(etf)
    return lead, avoid


def _switch(defn: dict, value: dict, session: date, rules: dict) -> dict:
    basis = str(defn.get("basis") or rules["default_fired_basis"]).lower()
    above = str(defn.get("fires_when") or "above").lower() == "above"
    level = _num(defn.get("level"))
    last, close = _num(value.get("last")), _num(value.get("close"))
    current, as_of = (close, value.get("close_as_of")) if basis == "close" else (last, value.get("last_as_of"))
    if current is None and basis == "intraday" and close is not None:
        current, as_of = close, value.get("close_as_of")
    row = {k: defn.get(k) for k in ("id", "condition", "instrument", "symbol", "level", "fires_when", "scenario")}
    row.update(basis=basis, last=last, close=close, current=current, as_of=str(as_of or "")[:10] or None,
               acceptance=defn.get("acceptance") or rules["acceptance_label"])
    if current is None or level is None:
        row.update(value_state="MISSING", value_age_sessions=None, distance=None, beyond_now=None, fired=None)
        return row
    age = _sessions_after(row["as_of"], session) if row["as_of"] else None
    stale = age is not None and age > int(rules["max_close_age_sessions"])
    row["value_state"] = f"STALE_VALUE ({age} sessions old)" if stale else "CURRENT"
    row["value_age_sessions"] = age
    beyond = (lambda x: x is not None and (x > level if above else x < level))
    row["distance"] = round(level - current, 4)
    row["beyond_now"] = beyond(last if last is not None else current)
    row["fired"] = beyond(current)
    return row


def build_state(switches: dict, core: dict, values: dict, session: date, rules: dict, *, overnight: dict | None = None,
                built_by: str = VERSION, now_utc: str | None = None) -> dict:
    lead, avoid = _sectors(_get(core, "extras.sector_bias") or core.get("sector_bias"))
    routing = core.get("horizon_routing") or _get(core, "extras.horizon_routing") or {}
    size = _num((routing.get("1_5d") or {}).get("size_multiplier")) if isinstance(routing, dict) else None
    thesis_date = str(switches.get("thesis_date") or "")
    stale_sessions = _sessions_after(thesis_date, session) if thesis_date else None
    state = {
        "session": session.isoformat(), "written_utc": now_utc or datetime.now(timezone.utc).isoformat(), "written_by": built_by,
        "built_by": built_by, "version": VERSION, "rules": rules.get("version"),
        "thesis_file": switches.get("thesis_file"), "thesis_date": thesis_date or None,
        "thesis_fresh": stale_sessions == 0, "stale_sessions": stale_sessions, "thesis_confidence": switches.get("confidence"),
        "regime": (f"{core.get('regime_state')} (dir_bias {core.get('dir_bias')}, conviction {core.get('macro_conviction')}; "
                   f"measured core report_date {core.get('report_date')})"),
        "risk_off_score": None, "risk_off_score_note": "retired with the US Money Index on 30 Nov 2026",
        "agreement_overall": rules.get("agreement_overall"),
        "kill_switches": [_switch(d, values.get(str(d.get("symbol") or d.get("id"))) or {}, session, rules)
                          for d in switches.get("kill_switches") or []],
        "scenarios": switches.get("scenarios") or [],
        "sector_lead": lead, "sector_avoid": avoid, "size_multiplier": size,
        "size_multiplier_source": "measured core horizon_routing 1_5d.size_multiplier",
        "macro_authority": rules["macro_authority"],
        "overnight_move": None,
        "sources": {"thesis_switches": {"thesis_date": thesis_date or None, "file": switches.get("_path")},
                    "measured_core": {"report_date": core.get("report_date"), "built_at": _get(core, "_builder_metadata.built_at")},
                    "values": {k: {"last_as_of": v.get("last_as_of"), "close_as_of": v.get("close_as_of"), "source": v.get("source")}
                               for k, v in values.items()}},
    }
    if not switches.get("kill_switches"):
        state["kill_switches_note"] = "MISSING: no thesis switches file for this session; nothing is assessed (never neutral)"
    if overnight:
        o = {k: _num(overnight.get(k)) for k in ("spy_open", "spy_prev_close", "spy_atr14", "vix_last", "vix_prev_close")}
        gap = round((o["spy_open"] - o["spy_prev_close"]) / o["spy_atr14"], 2) if None not in (o["spy_open"], o["spy_prev_close"], o["spy_atr14"]) and o["spy_atr14"] else None
        vix = round((o["vix_last"] / o["vix_prev_close"] - 1) * 100, 1) if None not in (o["vix_last"], o["vix_prev_close"]) and o["vix_prev_close"] else None
        t = rules["overnight_move"]
        state["overnight_move"] = {"spy_gap_atr": gap, "vix_change_pct": vix,
                                   "flag": bool((gap is not None and abs(gap) >= t["spy_gap_atr"]) or (vix is not None and abs(vix) >= t["vix_change_pct"])),
                                   "thresholds": {"spy_gap_atr": t["spy_gap_atr"], "vix_change_pct": t["vix_change_pct"]}}
    return state


# ---------------------------------------------------------------- CLI
def _newest_switches(folder: Path, session: str) -> dict:
    files = sorted(p for p in Path(folder).glob("macro_switches_*.json") if p.stem.split("_")[-1] <= session)
    if not files:
        return {"kill_switches": [], "scenarios": []}
    data = json.loads(files[-1].read_text(encoding="utf-8-sig"))
    data["_path"] = str(files[-1])
    return data


def _values_from_files(core: dict, futures_path: Path, rules: dict) -> dict:
    values = {}
    report = str(core.get("report_date") or "")[:10]
    for symbol, path in rules["measured_core_values"].items():
        v = _num(_get(core, path))
        if v is not None:
            values[symbol] = {"close": v, "close_as_of": report, "source": f"measured core {path}"}
    if Path(futures_path).is_file():
        fut = json.loads(Path(futures_path).read_text(encoding="utf-8-sig"))
        rows = [r for r in (fut.get("rows") or []) if isinstance(r, dict)]     # groups only lists symbol names per group
        for r in rows:
            sym = str(r.get("symbol") or "")
            if sym and _num(r.get("mark")) is not None:
                values.setdefault(sym, {"last": _num(r.get("mark")), "last_as_of": fut.get("captured_at_utc"),
                                        "source": "tastytrade_futures_latest.json"})
    return values


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--session", required=True, help="the market session this state is for (YYYY-MM-DD)")
    parser.add_argument("--macro-dir", default=str(Path("dropbox") / "macro"), help="folder holding macro_intelligence_latest.json and thesis\\")
    parser.add_argument("--switches", help="the thesis switches file to use (default: the newest thesis\\macro_switches_<date>.json up to --session)")
    parser.add_argument("--futures", default=str(Path("dropbox") / "market_data" / "tastytrade_futures_latest.json"))
    parser.add_argument("--values", help="JSON {SYMBOL: {last, last_as_of, close, close_as_of}, 'overnight': {...}} from a monitor's live quotes")
    parser.add_argument("--by", default=VERSION, help="who ran it, e.g. 'thesis 2026-12-02 08:50Z' or 'monitor OPEN'")
    parser.add_argument("--out", default=str(WORK / "macro_state.json"))
    args = parser.parse_args(argv)
    rules = load_rules()
    session = date.fromisoformat(args.session)
    macro = Path(args.macro_dir)
    core = json.loads((macro / "macro_intelligence_latest.json").read_text(encoding="utf-8-sig"))
    if args.switches:
        switches = json.loads(Path(args.switches).read_text(encoding="utf-8-sig"))
        switches["_path"] = str(args.switches)
    else:
        switches = _newest_switches(macro / "thesis", args.session)
    values = _values_from_files(core, Path(args.futures), rules)
    overnight = None
    if args.values and Path(args.values).is_file():
        given = json.loads(Path(args.values).read_text(encoding="utf-8-sig"))
        overnight = given.pop("overnight", None)
        values.update({k: dict(v, source=v.get("source") or "monitor live quote") for k, v in given.items() if isinstance(v, dict)})
    state = build_state(switches, core, values, session, rules, overnight=overnight, built_by=args.by)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(state, indent=1, default=str), encoding="utf-8")
    fired = [k["id"] for k in state["kill_switches"] if k.get("fired")]
    missing = [k["id"] for k in state["kill_switches"] if k.get("value_state") == "MISSING"]
    print(f"{VERSION}: session {state['session']}, thesis {state['thesis_date']} (stale_sessions {state['stale_sessions']}), "
          f"{len(state['kill_switches'])} switch(es), fired {fired or 'none'}, missing values {missing or 'none'}, "
          f"overnight {state['overnight_move']} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
