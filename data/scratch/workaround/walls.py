#!/usr/bin/env python3
"""The Lab's call wall and put wall for every hand-off name, on one sheet (walls_v1, 25 Nov 2026).

AVS-ARCH-LB-001 L16 (ACK 25 Nov 2026: "I cannot see the call/put wall" on the trade card). The Lab already publishes a
call wall and a put wall per row in handoff_evidence.jsonl (evidence.context); nothing read them. This copies them out,
one row per hand-off name in the hand-off order, and says where the target, the first target, the trigger and the stop
sit against them. Nothing is computed about the option chain here.

What the wall is, and is not: it is the Lab's qualified wall for the row (its own basket of expiries and strike range),
as saved with the publication. It carries no open-interest figure and it is not "the largest open interest on the card's
expiry and the next monthly". The deep dive re-reads the walls on the live chain and states the open interest there.

    wall ahead   the wall in the trade's direction: the call wall for a call, the put wall for a put
    wall behind  the wall on the other side of the price: the put wall for a call, the call wall for a put
    BEFORE_WALL / AT_WALL / BEYOND_WALL    where a level sits against the wall ahead
    WALL_BEHIND_PRICE                      the saved price is already through the wall ahead
    WALL_BETWEEN_PRICE_AND_STOP / STOP_BEFORE_WALL / STOP_AT_WALL    where the stop sits against the wall behind
    NO_WALL_PUBLISHED / NO_SIDE / NO_LEVEL                           what could not be compared, and why

Intelligence for the human review (CLAUDE.md rule 6): a label. It changes no gate, score, rank, order, contract, side or
size, and it reads no broker and no provider.

Run from the repo root (PowerShell); the evening step of avs_day.ps1 also runs it:
    venv\\Scripts\\python.exe data\\scratch\\workaround\\walls.py --session 2026-11-25
Writes walls_<session>.csv and walls_<session>.json into the hand-off folder.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSION = "walls_v1"
WALL_BASIS = ("Lab qualified wall for the row, saved with the publication (handoff_evidence.jsonl, evidence.context); "
              "no open-interest figure is published and it is not per expiry: re-read on the live chain")
COLUMNS = ["ticker", "side", "ledger_id", "price", "price_basis", "call_wall", "call_wall_state", "call_wall_dist_pct",
           "put_wall", "put_wall_state", "put_wall_dist_pct", "gamma_flip", "gamma_flip_state", "max_pain", "pcr_vol", "pcr_signal",
           "wall_ahead", "wall_behind", "target", "target_vs_wall_ahead", "first_target", "first_target_vs_wall_ahead",
           "trigger", "trigger_vs_wall_ahead", "stop", "stop_vs_wall_behind", "lab_wall_stall_rule", "walls_note", "wall_basis",
           "lab_revision"]
SIDES = ("CALL", "PUT")


def _number(value) -> float | None:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _show(value) -> str:
    return "" if value is None else f"{value:.4f}".rstrip("0").rstrip(".")


def _state(level: float | None, state) -> str:
    """The Lab's own state word; a level with no state is QUALIFIED_STATE_NOT_SAID, nothing at all is NOT_PUBLISHED."""
    word = str(state or "").strip()
    if word:
        return word
    return "STATE_NOT_PUBLISHED" if level is not None else "NOT_PUBLISHED"


def _ahead(level: float | None, wall: float | None, price: float | None, side: str) -> str:
    if side not in SIDES:
        return "NO_SIDE"
    if wall is None:
        return "NO_WALL_PUBLISHED"
    sign = 1 if side == "CALL" else -1
    if price is not None and (wall - price) * sign < 0:
        return "WALL_BEHIND_PRICE"
    if level is None:
        return "NO_LEVEL"
    gap = (level - wall) * sign
    return "AT_WALL" if gap == 0 else ("BEYOND_WALL" if gap > 0 else "BEFORE_WALL")


def _behind(stop: float | None, wall: float | None, price: float | None, side: str) -> str:
    if side not in SIDES:
        return "NO_SIDE"
    if wall is None:
        return "NO_WALL_PUBLISHED"
    sign = 1 if side == "CALL" else -1
    if price is not None and (price - wall) * sign < 0:
        return "WALL_NOT_BEHIND_PRICE"
    if stop is None:
        return "NO_LEVEL"
    gap = (wall - stop) * sign                                  # for a call: wall above the stop = the wall is met first
    return "STOP_AT_WALL" if gap == 0 else ("WALL_BETWEEN_PRICE_AND_STOP" if gap > 0 else "STOP_BEFORE_WALL")


def _dist(wall: float | None, price: float | None) -> str:
    return "" if wall is None or not price else _show(round((wall / price - 1) * 100, 2))


def wall_row(name: dict, context: dict | None, lab_revision: str) -> dict:
    """One sheet row from a hand-off row and the Lab's evidence context for it ({} or None = nothing published)."""
    ctx = context or {}
    direction = str(name.get("direction") or "").upper().strip()
    side = direction if direction in SIDES else ""
    price = _number(name.get("signal_price"))
    call, put = _number(ctx.get("call_wall")), _number(ctx.get("put_wall"))
    target, first = _number(name.get("anticipated_level")), _number(name.get("anticipated_level_q50"))
    trigger, stop = _number(name.get("thesis_trigger_level")), _number(name.get("invalidation_price"))
    ahead, behind = (call, put) if side == "CALL" else (put, call) if side == "PUT" else (None, None)
    row = {
        "ticker": str(name.get("ticker") or "").upper().strip(), "side": side or direction, "ledger_id": str(name.get("lb_ledger_id") or ""),
        "price": _show(price), "price_basis": "Lab signal price (saved with the publication)" if price is not None else "NO_PRICE",
        "call_wall": _show(call), "call_wall_state": _state(call, ctx.get("call_wall_state")), "call_wall_dist_pct": _dist(call, price),
        "put_wall": _show(put), "put_wall_state": _state(put, ctx.get("put_wall_state")), "put_wall_dist_pct": _dist(put, price),
        "gamma_flip": _show(_number(ctx.get("gamma_flip"))), "gamma_flip_state": str(ctx.get("gamma_flip_state") or ""),
        "max_pain": _show(_number(ctx.get("max_pain"))), "pcr_vol": _show(_number(ctx.get("pcr_vol"))), "pcr_signal": str(ctx.get("pcr_signal") or ""),
        "wall_ahead": _show(ahead), "wall_behind": _show(behind),
        "target": _show(target), "target_vs_wall_ahead": _ahead(target, ahead, price, side),
        "first_target": _show(first), "first_target_vs_wall_ahead": _ahead(first, ahead, price, side),
        "trigger": _show(trigger), "trigger_vs_wall_ahead": _ahead(trigger, ahead, price, side),
        "stop": _show(stop), "stop_vs_wall_behind": _behind(stop, behind, price, side),
        "lab_wall_stall_rule": str(ctx.get("wbs_wall_stall_rule") or ""), "wall_basis": WALL_BASIS, "lab_revision": lab_revision,
    }
    row["walls_note"] = _note(row, side)
    return row


def _note(row: dict, side: str) -> str:
    if side not in SIDES:
        return "No single side on the hand-off: walls listed, nothing compared."
    word, other = ("call", "put") if side == "CALL" else ("put", "call")
    if not row["wall_ahead"]:
        return f"No {word} wall published by the Lab ({row[word + '_wall_state']}): check the live chain; this is not a clear path."
    if row["target_vs_wall_ahead"] == "WALL_BEHIND_PRICE":
        return f"The saved price {row['price']} is already through the {word} wall {row['wall_ahead']}: the wall is behind the trade; re-read the walls live."
    parts = []
    for label, column in (("target", "target"), ("first target", "first_target"), ("trigger", "trigger")):
        relation = row[f"{column}_vs_wall_ahead"]
        if relation in ("BEYOND_WALL", "AT_WALL", "BEFORE_WALL"):
            words = {"BEYOND_WALL": "is beyond", "AT_WALL": "is at", "BEFORE_WALL": "is before"}[relation]
            parts.append(f"{label} {row[column]} {words} the {word} wall {row['wall_ahead']}")
    stop = {"WALL_BETWEEN_PRICE_AND_STOP": f"the {other} wall {row['wall_behind']} sits between the price and the stop {row['stop']}",
            "STOP_BEFORE_WALL": f"the stop {row['stop']} is met before the {other} wall {row['wall_behind']}",
            "STOP_AT_WALL": f"the stop {row['stop']} is at the {other} wall",
            "NO_WALL_PUBLISHED": f"no {other} wall published behind the trade",
            "WALL_NOT_BEHIND_PRICE": f"the {other} wall {row['wall_behind']} is not behind the saved price"}.get(row["stop_vs_wall_behind"])
    if stop:
        parts.append(stop)
    text = "; ".join(parts)
    return (text[:1].upper() + text[1:] + ".") if text else ""


def _contexts(path: Path) -> dict[str, dict]:
    """{lb_order: evidence.context} from handoff_evidence.jsonl. A line that cannot be read is skipped and counted by the caller."""
    found: dict[str, dict] = {}
    if not path.is_file():
        return found
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            context = ((item.get("evidence") or {}).get("context")) if isinstance(item, dict) else None
            if isinstance(context, dict):
                found[str(item.get("lb_order"))] = context
    return found


def run(folder: Path, session: str, out_folder: Path | None = None) -> tuple[Path, dict]:
    folder = Path(folder)
    handoff = folder / "handoff.csv"
    if not handoff.is_file():
        raise FileNotFoundError(f"hand-off not found: {handoff}")
    try:
        revision = str(json.loads((folder / "receipt.json").read_text(encoding="utf-8")).get("lab_revision") or "")
    except (OSError, ValueError):
        revision = ""
    contexts = _contexts(folder / "handoff_evidence.jsonl")
    csv.field_size_limit(min(sys.maxsize, 2 ** 31 - 1))
    rows = []
    with handoff.open(encoding="utf-8-sig", newline="") as handle:
        for name in csv.DictReader(handle):
            rows.append(wall_row(name, contexts.get(str(name.get("lb_order") or "").strip()), revision))
    out_folder = Path(out_folder or folder)
    out_folder.mkdir(parents=True, exist_ok=True)
    out = out_folder / f"walls_{session}.csv"
    tmp = out.with_name(out.name + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, out)
    count = lambda column, value: sum(1 for r in rows if r[column] == value)   # noqa: E731
    meta = {"version": VERSION, "session": session, "lab_revision": revision, "rows": len(rows),
            "evidence_file_found": (folder / "handoff_evidence.jsonl").is_file(), "evidence_rows_with_context": len(contexts),
            "with_call_wall": sum(1 for r in rows if r["call_wall"]), "with_put_wall": sum(1 for r in rows if r["put_wall"]),
            "target_beyond_wall_ahead": count("target_vs_wall_ahead", "BEYOND_WALL"),
            "first_target_beyond_wall_ahead": count("first_target_vs_wall_ahead", "BEYOND_WALL"),
            "wall_behind_price": count("target_vs_wall_ahead", "WALL_BEHIND_PRICE"),
            "no_wall_ahead_published": count("target_vs_wall_ahead", "NO_WALL_PUBLISHED"), "wall_basis": WALL_BASIS,
            "authority": "Intelligence for the human review (CLAUDE.md rule 6): a label; no gate, score, rank, order, contract, side or size changes."}
    (out_folder / f"walls_{session}.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return out, meta


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--session", required=True, help="session date YYYY-MM-DD")
    parser.add_argument("--folder", help="hand-off folder (default: handoff\\lab_<session>)")
    parser.add_argument("--out-folder", help="write here instead of the hand-off folder (replays)")
    args = parser.parse_args(argv)
    folder = Path(args.folder) if args.folder else HERE / "handoff" / f"lab_{args.session}"
    try:
        out, meta = run(folder, args.session, Path(args.out_folder) if args.out_folder else None)
    except (OSError, ValueError) as error:
        print(f"{VERSION}: NOT WRITTEN: {type(error).__name__}: {error}")
        return 2
    print(f"{VERSION}: {meta['rows']} names, call wall on {meta['with_call_wall']}, put wall on {meta['with_put_wall']}; target beyond the wall "
          f"ahead on {meta['target_beyond_wall_ahead']}, price already through it on {meta['wall_behind_price']}, no wall ahead published on "
          f"{meta['no_wall_ahead_published']} -> {out}")
    if not meta["evidence_file_found"]:
        print(f"{VERSION}: WARNING handoff_evidence.jsonl not found: every wall reads NOT_PUBLISHED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
