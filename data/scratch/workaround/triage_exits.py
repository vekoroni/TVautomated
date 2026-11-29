#!/usr/bin/env python3
"""Names that have left the triage, listed for the merge (triage_exits_v2, 25 Nov 2026).

AVS-ARCH-LB-001 L4 and L13 (ACK 25 Nov 2026). A deep dive that concluded "no longer valid" wrote nothing back: TLT and
NR had such verdicts and no decision file, and TLT stayed in the rolling merged triage marked TARGET REACHED. This reads
the decision files in every lab_* hand-off folder, the price store's daily bars and the last merged triage, and lists:

    DEEP_DIVE_INVALID             the newest card for the ticker and side says INVALID (or NO_LONGER_VALID / INVALIDATED)
    TARGET_REACHED_BEFORE_ENTRY   a live card (TRADE / ENTER / WATCH) with no recorded fill whose first target has traded
                                  on a session after the card was written (and on or after its folder's session): daily
                                  high at or above it for a call, daily low at or below it for a put
    TARGET_REACHED_ON_LAST_MERGE  the last merged triage itself marks the name TARGET REACHED and kept it, and no card for
                                  the ticker records a fill

A later card for the same ticker and side takes the place of an earlier one. PASS and WATCH are not exits by themselves.
A card with a recorded fill is never an exit by the target rules: it is a position. Daily bars cannot see inside the day
the card was written, so that day is not counted; a target reached today after the last stored close is not seen until
the store has the bar. Without price bars the target rule says nothing; it never says "not reached". Only the card's
own side and first target are read; branch legs are not judged.

The file is written even when it is empty, so "none" can be told from "not run". This script changes no triage row, no
card and no board row: the merge chat reads the file and drops the names, and the board row is retired by the chat that
owns the board. Intelligence for the human review (CLAUDE.md rule 6). It reads no broker and no provider.

Run from the repo root (PowerShell); ticket_ready.py also runs it:
    venv\\Scripts\\python.exe data\\scratch\\workaround\\triage_exits.py --session 2026-11-25
Writes triage_exits_<session>.csv into the hand-off folder.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sqlite3
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
VERSION = "triage_exits_v2"
INVALID_WORDS = ("INVALID", "NO_LONGER_VALID", "INVALIDATED")
LIVE_DECISIONS = ("TRADE", "ENTER", "WATCH")           # as ticket_ready.py: a decision that starts with one of these is live
CLOSED_ACTIONS = ("PASS", "CLOSED", "EXITED", "SOLD", "CANCELLED", "CANCELED", "EXPIRED", "NO_TRADE", "STAND_ASIDE")
COLUMNS = ["ticker", "card_side", "decision", "exit_rule", "decision_reason", "gaps", "source_folder", "source_file", "written_local",
           "artifact_url", "evidence"]
FOLDER_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
PRICE_DB = ROOT / "data" / "canonical" / "historical_prices.sqlite"


def _number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).strip())
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _show(value: float) -> str:
    return f"{value:.4f}".rstrip("0").rstrip(".")


def _has_fill(card: dict) -> bool:
    fill = card.get("fill") if isinstance(card.get("fill"), dict) else {}
    return _number(fill.get("price")) is not None or _number(fill.get("quantity")) is not None


def _first_target(card: dict) -> float | None:
    plan = card.get("one_contract_exit") if isinstance(card.get("one_contract_exit"), dict) else {}
    target = _number(plan.get("target_stock"))
    if target is None and isinstance(card.get("targets"), list):
        target = next((n for n in (_number(v) for v in card["targets"]) if n is not None), None)
    return target


def _decisions(handoff_root: Path) -> list[dict]:
    found = []
    root = Path(handoff_root)
    for folder in sorted(f for f in root.iterdir() if f.is_dir() and f.name.startswith("lab_")) if root.is_dir() else []:
        for path in sorted((folder / "decisions").glob("*.json")):
            if "board_row" in path.name:
                continue
            try:
                card = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue                                        # an unreadable card is ticket_ready.py's to report
            if not isinstance(card, dict):
                continue
            ticker = str(card.get("ticker") or path.stem.split("_")[0]).upper().strip()
            found.append({"ticker": ticker, "card_side": str(card.get("card_side") or card.get("side") or "").upper().strip(),
                          "decision": str(card.get("decision") or "").upper().strip().replace(" ", "_"),
                          "decision_reason": str(card.get("decision_reason") or "").strip(),
                          "final_action": str(card.get("final_action") or "").upper().strip(),
                          "artifact_url": str(card.get("artifact_url") or ""), "source_folder": folder.name, "source_file": path.name,
                          "mtime": path.stat().st_mtime, "has_fill": _has_fill(card), "first_target": _first_target(card)})
    return found


def store_bars(path: Path = PRICE_DB):
    """bars(ticker, from_day) -> [(day, high, low)] from the price store's complete daily bars, read-only. None when there is no store."""
    if not Path(path).is_file():
        return None
    connection = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)

    def bars(ticker: str, from_day: str):
        return connection.execute("SELECT trading_date, high, low FROM ohlcv_daily WHERE ticker = ? AND trading_date >= ? AND bar_status = 'COMPLETE' "
                                  "ORDER BY trading_date", (ticker, from_day)).fetchall()
    return bars


def _row(card: dict, rule: str, evidence: str, gaps: list[str]) -> dict:
    return {**{k: card.get(k, "") for k in ("ticker", "card_side", "decision", "decision_reason", "source_folder", "source_file", "artifact_url")},
            "exit_rule": rule, "gaps": ";".join(gaps), "evidence": evidence,
            "written_local": datetime.fromtimestamp(card["mtime"]).strftime("%Y-%m-%d %H:%M") if card.get("mtime") else ""}


def _target_reached(card: dict, bars) -> str | None:
    """The evidence sentence when the card's first target has traded on a session after it was written; else None."""
    side, target = card["card_side"], card["first_target"]
    if side not in ("CALL", "PUT") or target is None:
        return None
    written = datetime.fromtimestamp(card["mtime"]).strftime("%Y-%m-%d")
    folder_day = (FOLDER_DATE.search(card["source_folder"]) or [None, ""])[1] if FOLDER_DATE.search(card["source_folder"]) else ""
    for day, high, low in bars(card["ticker"], max(written, folder_day)):
        if str(day) <= written:                                 # the day the card was written is not counted: daily bars cannot order it
            continue
        if side == "CALL" and high is not None and high >= target:
            return f"first target {_show(target)} traded on {day} (day high {_show(high)}); no fill recorded; daily bars, card written {written}"
        if side == "PUT" and low is not None and low <= target:
            return f"first target {_show(target)} traded on {day} (day low {_show(low)}); no fill recorded; daily bars, card written {written}"
    return None


def _merged_rows(folder: Path | None, session: str | None) -> tuple[str, list[dict]]:
    if not folder or not session:
        return "", []
    path = Path(folder) / f"merged_triage_rolling_{session}.csv"
    if not path.is_file():
        return path.name, []
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            return path.name, list(csv.DictReader(handle))
    except (OSError, csv.Error):
        return path.name, []


def build(handoff_root: Path, *, bars=None, merged_folder: Path | None = None, session: str | None = None) -> list[dict]:
    """The exits, one row per ticker and side. An INVALID verdict outranks the target rules. Newest card = file time, then folder."""
    cards = _decisions(handoff_root)
    newest: dict[tuple[str, str], dict] = {}
    for card in sorted(cards, key=lambda c: (c["mtime"], c["source_folder"])):
        newest[(card["ticker"], card["card_side"])] = card
    exits: dict[tuple[str, str], dict] = {}
    for key, card in sorted(newest.items()):
        if card["decision"] in INVALID_WORDS:
            gaps = [word for word, missing in (("NO_REASON", not card["decision_reason"]), ("NO_SIDE", not card["card_side"])) if missing]
            exits[key] = _row(card, "DEEP_DIVE_INVALID", "", gaps)
        elif (bars is not None and card["decision"].startswith(LIVE_DECISIONS) and not card["final_action"].startswith(CLOSED_ACTIONS)
              and not card["has_fill"]):
            evidence = _target_reached(card, bars)
            if evidence:
                exits[key] = _row(card, "TARGET_REACHED_BEFORE_ENTRY", evidence, [])
    name, rows = _merged_rows(merged_folder, session)
    filled = {card["ticker"] for card in cards if card["has_fill"]}
    for row in rows:
        ticker, side = str(row.get("ticker") or "").upper().strip(), str(row.get("side") or "").upper().strip()
        status = str(row.get("tape_status_live") or "").strip()
        if not ticker or not status.upper().startswith("TARGET REACHED") or ticker in filled or (ticker, side) in exits:
            continue
        pays = str(row.get("pays_at_half_target") or "").strip()
        exits[(ticker, side)] = {"ticker": ticker, "card_side": side, "decision": "", "decision_reason": "", "artifact_url": "", "gaps": "",
                                 "exit_rule": "TARGET_REACHED_ON_LAST_MERGE", "source_folder": Path(merged_folder).name, "source_file": name,
                                 "written_local": "", "evidence": f"the last merge marked it {status} and kept it; no card for {ticker} records a fill"
                                 + (f"; pays at the first target: {pays[:120]}" if pays else "")}
    return [exits[key] for key in sorted(exits)]


def write(exits: list[dict], folder: Path, session: str) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"triage_exits_{session}.csv"
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(exits)
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--session", required=True, help="session date YYYY-MM-DD")
    parser.add_argument("--handoff-root", default=str(HERE / "handoff"))
    parser.add_argument("--out-folder", help="default: the session's lab_<session> hand-off folder")
    parser.add_argument("--price-db", default=str(PRICE_DB), help="the price store (read-only)")
    args = parser.parse_args(argv)
    root = Path(args.handoff_root)
    folder = root / f"lab_{args.session}"
    bars = store_bars(Path(args.price_db))
    if bars is None:
        print(f"{VERSION}: price store not found ({args.price_db}): the target-reached rule is not applied")
    exits = build(root, bars=bars, merged_folder=folder, session=args.session)
    out = write(exits, Path(args.out_folder) if args.out_folder else folder, args.session)
    print(f"{VERSION}: {len(exits)} exit(s) -> {out}")
    for item in exits:
        print(f"  {item['ticker']} {item['card_side'] or '(no side)'} {item['exit_rule']}: {(item['decision_reason'] if item['exit_rule'] == 'DEEP_DIVE_INVALID' else item['evidence']) or 'NO REASON GIVEN'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
