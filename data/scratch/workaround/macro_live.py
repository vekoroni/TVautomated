#!/usr/bin/env python3
"""Live macro for every name in play (v1, ACK 25 Nov 2026; design Enhancements\\LANEB_LATEST_MACRO_DESIGN_20261125.md).

"The in-flight and new tickers should always point to the latest macro." After every board build this writes one row
per ticker and side for every name on the current hand-off and every live card in any hand-off folder, from the board's
newest per-ETF intelligence. Nothing new is computed here: the reading is macro_board.triage_context.build_rows (the
owner of the join) and the live cards are ticket_ready.build_tickets (the owner of "which cards are live").

Each row says which board build it came from and whether the reading changed from the previous build. A card whose
ticker has no sector link reads NO_READ: missing is never neutral.

Authority (CLAUDE.md rule 6): intelligence for the human review. It never changes a gate, score, rank, queue order,
contract, side or size, and it rewrites no card and no triage row.

Run from the repo root (PowerShell):
    venv\\Scripts\\python.exe data\\scratch\\workaround\\macro_live.py
    venv\\Scripts\\python.exe data\\scratch\\workaround\\macro_live.py --out-folder %TEMP%\\macro_live_replay --intelligence <file>
    venv\\Scripts\\python.exe data\\scratch\\workaround\\macro_live.py --status      (which readers are behind the newest board build)
Writes data\\scratch\\workaround\\macro_live.csv and macro_live.json.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for _p in (str(HERE), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ticket_ready  # noqa: E402

VERSION = "macro_live_v1"
AUTHORITY = ("Board intelligence for the human review (CLAUDE.md rule 6). It never changes a gate, score, rank, queue order, "
             "contract, side or size, and it rewrites no card and no triage row.")
EXTRA = ["name_source", "card_folder", "card_session_money_tag", "previous_money_tag", "previous_macro_kill_switch",
         "previous_board_built_at_utc", "changed_since_previous_build"]
FOLDER_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
csv.field_size_limit(10 ** 9)


def _read(path: Path) -> list[dict]:
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def leg_side(ticket: dict) -> str:
    """CALL or PUT for a ticket: the contract's own letter first, else the first side word written on the card."""
    found = ticket_ready.CODE.search(str(ticket.get("contract") or ""))
    if found:
        return "CALL" if found.group(0)[6] == "C" else "PUT"
    word = re.search(r"\b(CALL|PUT)\b", str(ticket.get("side") or "").upper())
    return word.group(1) if word else ""


def _sector_by_ticker(folder: Path) -> dict[str, str]:
    path = Path(folder) / "handoff.csv"
    if not path.is_file():
        return {}
    return {str(r.get("ticker") or "").upper().strip(): str(r.get("sector_etf") or "").strip() for r in _read(path)}


def card_session_tag(folder: Path, ticker: str, side: str) -> str:
    """The money tag at the card's own session, from that folder's macro context ("" when it has none)."""
    found = FOLDER_DATE.search(Path(folder).name)
    path = Path(folder) / f"triage_macro_context_{found.group(1)}.csv" if found else None
    if not path or not path.is_file():
        return ""
    for row in _read(path):
        if str(row.get("ticker") or "").upper().strip() == ticker and str(row.get("side") or "").upper().strip() == side:
            return str(row.get("money_tag") or "")
    return ""


def build(handoff_root: Path, intel: dict, *, links, cfg: dict, today: date, previous: list[dict] | None = None) -> tuple[list[dict], dict]:
    """One row per (ticker, side) in play, read against the board intelligence given. links(pairs, end) -> {ticker: {corr, beta}}."""
    import pandas as pd
    from macro_board import triage_context as tc

    handoff_root = Path(handoff_root)
    meta_board = intel["meta"]
    session = str(meta_board.get("next_session"))
    folder = handoff_root / f"lab_{session}"
    names: dict[tuple[str, str], dict] = {}
    today_sector = _sector_by_ticker(folder)
    if (folder / "handoff.csv").is_file():
        for row in _read(folder / "handoff.csv"):
            ticker, side = str(row.get("ticker") or "").upper().strip(), str(row.get("direction") or "").upper().strip()
            if ticker and (ticker, side) not in names:
                names[(ticker, side)] = {"lb_ledger_id": row.get("lb_ledger_id") or f"{session}_{ticker}_{side}", "ticker": ticker,
                                         "direction": side, "sector_etf": str(row.get("sector_etf") or "").strip() or None,
                                         "lab_rank": row.get("lab_rank"), "lb_batch": row.get("lb_batch"), "lb_order": row.get("lb_order"),
                                         "contract_symbol": row.get("contract_symbol"), "name_source": "HANDOFF", "card_folder": ""}
    cards = 0
    sector_cache: dict[str, dict[str, str]] = {}
    for ticket in ticket_ready.build_tickets(handoff_root, today, None):
        ticker, side = str(ticket.get("ticker") or "").upper(), leg_side(ticket)
        if ticket.get("state") == "UNREADABLE" or not ticker or not side:
            continue
        cards += 1
        source = str(ticket.get("source_folder") or "")
        if (ticker, side) in names:                             # on the hand-off too, or a second leg of the same card and side
            if names[(ticker, side)]["name_source"] == "HANDOFF":
                names[(ticker, side)].update(name_source="HANDOFF+CARD", card_folder=source)
            continue
        sector = today_sector.get(ticker) or sector_cache.setdefault(source, _sector_by_ticker(handoff_root / source)).get(ticker)
        names[(ticker, side)] = {"lb_ledger_id": f"CARD_{ticker}_{side}", "ticker": ticker, "direction": side, "sector_etf": sector or None,
                                 "lab_rank": None, "lb_batch": None, "lb_order": None, "contract_symbol": ticket.get("contract"),
                                 "name_source": "CARD", "card_folder": source}
    frame = pd.DataFrame(list(names.values()), columns=["lb_ledger_id", "ticker", "direction", "sector_etf", "lab_rank", "lb_batch",
                                                         "lb_order", "contract_symbol", "name_source", "card_folder"])
    pairs = {str(t): (None if tc._blank(e) else str(e)) for t, e in zip(frame["ticker"], frame["sector_etf"])}
    rows = tc.build_rows(frame, intel, links(pairs, str(meta_board.get("as_of_session"))), cfg, session=session) if len(frame) else []
    built = str(meta_board.get("built_at_utc"))
    before = {(str(r.get("ticker")), str(r.get("side"))): r for r in previous or []}
    same_build = bool(before) and all(str(r.get("board_built_at_utc")) == built for r in before.values())
    changed = 0
    for row, name in zip(rows, names.values()):
        key = (str(row["ticker"]), str(row["side"]))
        row["name_source"], row["card_folder"] = name["name_source"], name["card_folder"]
        row["card_session_money_tag"] = card_session_tag(handoff_root / name["card_folder"], key[0], key[1]) if name["card_folder"] else ""
        old = before.get(key)
        if old is not None and same_build:                      # the same build run again: keep what it already said changed
            for column in ("previous_money_tag", "previous_macro_kill_switch", "previous_board_built_at_utc", "changed_since_previous_build"):
                row[column] = old.get(column, "")
        elif old is not None:
            row["previous_money_tag"], row["previous_macro_kill_switch"] = old.get("money_tag", ""), old.get("macro_kill_switch", "")
            row["previous_board_built_at_utc"] = old.get("board_built_at_utc", "")
            row["changed_since_previous_build"] = "YES" if old.get("money_tag") != row["money_tag"] else "NO"
        else:
            row["previous_money_tag"] = row["previous_macro_kill_switch"] = row["previous_board_built_at_utc"] = ""
            row["changed_since_previous_build"] = "NEW_NAME" if before else "FIRST_BUILD"
        changed += row["changed_since_previous_build"] == "YES"
    meta = {"version": VERSION, "written_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "session": session,
            "board": {k: meta_board.get(k) for k in ("version", "as_of_session", "build_kind", "built_at_utc", "next_session")},
            "rows": len(rows), "cards_in_flight": cards, "changed_money_tag": changed if before else None,
            "counts": {"name_source": dict(Counter(r["name_source"] for r in rows)), "money_tag": dict(Counter(r["money_tag"] for r in rows))},
            "event_intelligence_as_of": (intel.get("event_intelligence") or {}).get("as_of"),
            "usmi_intelligence_as_of": (intel.get("usmi_intelligence") or {}).get("as_of"),
            "sector_numbers": sector_numbers(meta_board),
            "authority": AUTHORITY}
    return rows, meta


def write(rows: list[dict], meta: dict, out_folder: Path) -> tuple[Path, Path]:
    from macro_board import triage_context as tc
    out_folder = Path(out_folder)
    out_folder.mkdir(parents=True, exist_ok=True)
    columns = tc.COLUMNS + EXTRA
    csv_path, json_path = out_folder / "macro_live.csv", out_folder / "macro_live.json"
    tmp = csv_path.with_name(csv_path.name + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({c: "" if row.get(c) is None else row.get(c) for c in columns})
    os.replace(tmp, csv_path)
    tmp = json_path.with_name(json_path.name + ".tmp")
    tmp.write_text(json.dumps(meta, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, json_path)
    return csv_path, json_path


def load(folder: Path) -> tuple[dict | None, dict | None]:
    """({(ticker, side): row}, meta) from macro_live.csv and .json in the folder; (None, None) when it is not built."""
    csv_path, json_path = Path(folder) / "macro_live.csv", Path(folder) / "macro_live.json"
    if not csv_path.is_file() or not json_path.is_file():
        return None, None
    try:
        rows = _read(csv_path)
        meta = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    return {(str(r.get("ticker")), str(r.get("side"))): r for r in rows}, meta


def _when(text) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def sector_numbers(board: dict | None) -> dict:
    """Which close the board's sector numbers describe, against the day the board was built (AVS-ARCH-LB-001 L15).

    The board's as_of_session is the last session in the price store. A build during or after a later session still
    describes that earlier close: day_old is True and the line says so. A build before the open (MORNING) or on a day with
    no session describes the last close by design: not a warning, the close is still named. Unknown is never current."""
    board = board or {}
    session, kind, built = str(board.get("as_of_session") or ""), str(board.get("build_kind") or ""), _when(board.get("built_at_utc"))
    if not session or built is None:
        return {"describes_session": session or None, "built_day_et": None, "build_kind": kind or None, "day_old": None,
                "line": "Sector numbers: UNKNOWN which close they describe (the board file has no session or no build time)."}
    from zoneinfo import ZoneInfo
    day = built.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    old = day > session and kind in ("INTRADAY", "EVENING")
    line = (f"Sector numbers describe the {session} close (board built {day} ET, {kind or 'kind not said'})"
            + (": NOT today's session. Relative returns and rotation are a day old; say so on every card that quotes them." if old else "."))
    return {"describes_session": session, "built_day_et": day, "build_kind": kind or None, "day_old": old, "line": line}


def behind(board_built_at_utc: str, readers: dict[str, str | None], macro_inputs_written_utc: str | None = None) -> list[str]:
    """The readers whose copy is older than the newest board build. A reader that does not exist (None) is not behind.
    The board itself is behind when the macro inputs were written after it was built."""
    board = _when(board_built_at_utc)
    out = []
    inputs = _when(macro_inputs_written_utc)
    if board and inputs and inputs > board:
        out.append(f"board (macro inputs written {macro_inputs_written_utc})")
    for name, built in readers.items():
        stamp = _when(built)
        if board and stamp and stamp < board:
            out.append(f"{name} (build {built})")
    return out


def status(work: Path = HERE, root: Path = ROOT) -> dict:
    """Where every macro copy stands against the newest board build, from the files on disk."""
    intel_path = root / "macro_board" / "output" / "etf_intelligence" / "etf_intelligence_latest.json"
    board = json.loads(intel_path.read_text(encoding="utf-8"))["meta"] if intel_path.is_file() else {}
    session = str(board.get("next_session") or "")
    folder = work / "handoff" / f"lab_{session}"

    def built(path: Path, *keys) -> str | None:
        try:
            value = json.loads(Path(path).read_text(encoding="utf-8"))
            for key in keys:
                value = value[key]
            return str(value)
        except (OSError, ValueError, KeyError, TypeError):
            return None

    packet = root / "data" / "macro" / "macro_intelligence_latest.json"
    inputs = datetime.fromtimestamp(packet.stat().st_mtime, timezone.utc).isoformat(timespec="seconds") if packet.is_file() else None
    prefills = list(folder.glob(f"triage_prefill_*_{session}.csv")) if folder.is_dir() else []
    stamp = built(folder / f"prefill_macro_stamp_{session}.json", "board_built_at_utc")
    if prefills and stamp is None:                              # written by the packs step, never re-stamped: the file time is the best evidence
        stamp = datetime.fromtimestamp(min(p.stat().st_mtime for p in prefills), timezone.utc).isoformat(timespec="seconds")
    readers = {"macro context": built(folder / f"triage_macro_context_{session}.json", "board", "built_at_utc"),
               "live macro file": built(work / "macro_live.json", "board", "built_at_utc"),
               "prefills": stamp if prefills else None,
               "ticket list": built(folder / f"ticket_ready_{session}.json", "board_built_at_utc")}
    late = behind(str(board.get("built_at_utc")), readers, inputs) if board else ["board (no board intelligence file)"]
    if board and readers["live macro file"] is None:           # not built is not the same as current
        late.append("live macro file (not built)")
    return {"board_built_at_utc": board.get("built_at_utc"), "session": session, "macro_inputs_written_utc": inputs, "readers": readers,
            "behind": late, "sector_numbers": sector_numbers(board) if board else None}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--handoff-root", default=str(HERE / "handoff"))
    parser.add_argument("--intelligence", help="default: the board's etf_intelligence_latest.json")
    parser.add_argument("--config", help="default: the board's config")
    parser.add_argument("--out-folder", default=str(HERE), help="where macro_live.csv and .json are written (replays: a temp folder)")
    parser.add_argument("--today", help="session date YYYY-MM-DD for the live-card list (default: the board's next session)")
    parser.add_argument("--status", action="store_true", help="print which readers are behind the newest board build; writes nothing")
    args = parser.parse_args(argv)
    if args.status:
        print(json.dumps(status(), indent=1))
        return 0
    from macro_board import sources as src
    from macro_board import triage_context as tc
    args.intelligence = args.intelligence or str(tc.DEFAULT_INTEL)
    args.config = args.config or str(tc.DEFAULT_CONFIG)
    intel_path = Path(args.intelligence)
    if not intel_path.is_file():
        print(f"[macro live] NOT WRITTEN: board intelligence file not found: {intel_path}; run a board build first")
        return 2
    intel = json.loads(intel_path.read_text(encoding="utf-8"))
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    cfg = {"min_link_corr": float(config["session_plan"]["min_link_corr"]), "corr_window_sessions": int(config["money_index"]["corr_window_sessions"])}
    reader = tc.links_from_store(src.resolve(config["sources"]["price_db"]), cfg["corr_window_sessions"])
    today = date.fromisoformat(args.today or str(intel["meta"].get("next_session")))
    previous_rows, _ = load(Path(args.out_folder))
    try:
        rows, meta = build(Path(args.handoff_root), intel, links=reader, cfg=cfg, today=today,
                           previous=list(previous_rows.values()) if previous_rows else None)
    except Exception as error:  # noqa: BLE001 - say why; the board and the triage stand without this file
        print(f"[macro live] NOT WRITTEN: {type(error).__name__}: {error}")
        return 2
    csv_path, _ = write(rows, meta, Path(args.out_folder))
    print(f"[macro live] {meta['rows']} names ({meta['cards_in_flight']} card legs in flight), board {meta['board']['build_kind']} "
          f"{meta['board']['built_at_utc']}; money_tag {meta['counts']['money_tag']} -> {csv_path}")
    if meta["sector_numbers"]["day_old"] is not False:
        print(f"[macro live] {meta['sector_numbers']['line']}")
    if meta["changed_money_tag"] is not None:
        print(f"[macro live] {meta['changed_money_tag']} names changed money_tag since the previous build")
        for row in rows:
            if row["changed_since_previous_build"] == "YES" and "CARD" in row["name_source"]:
                print(f"  IN FLIGHT {row['ticker']} {row['side']}: {row['previous_money_tag']} -> {row['money_tag']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
