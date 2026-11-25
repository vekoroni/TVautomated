#!/usr/bin/env python3
"""Collect the day's board rows into one file in one shape (v1, 21 Nov 2026).

AVS-ENH-2026-11-21 Wave 0, F-29 (ACK go-ahead 21 Nov 2026). This reads board_row*.json files and writes one file. It
never writes to the Card Watch Board: that stays a chat step, now from a single file.

Why (verified 21 Nov): deep-dive chats cannot write to the board, so each saved a board_row file for hand pasting. On
20 Nov there were 23 files in 14 shapes (payload under data, row, rows[] or at the top level; extra call or put leg
rows; three file-name patterns), and five rows never reached the board.

Shapes accepted:
    {"doc_id": .., "collection": .., "data": {..}}        {"doc_id": .., "row": {..}}
    {"rows": [{"doc_id": .., "data": {..}}, ..]}          {"rows": {"<doc_id>": {..}, ..}}
    {..the row itself.., "id": ..}                        any of the above plus "<name>_row": {..} leg rows
A file that cannot be read, or holds no row, is listed under "rejected" with the reason. Nothing is dropped silently.

Run from the repo root (PowerShell); ticket_ready.py also runs it:
    venv\\Scripts\\python.exe data\\scratch\\workaround\\collect_board_rows.py --session 2026-11-20
Writes board_rows_<session>.json into the hand-off folder.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

import trigger_rules

VERSION = "collect_board_rows_v1"
WORK = Path("data") / "scratch" / "workaround"
META_KEYS = {"doc_id", "collection", "board", "note", "status", "rows", "data", "row"}
OWN_OUTPUT = re.compile(r"^board_rows_(?:sweep_)?\d{4}-\d{2}-\d{2}\.json$")   # this collector's files, in any folder: never read back as rows
NAME_ID = re.compile(r"^board_rows?_(?:\d{4}-\d{2}-\d{2}_)?(?P<id>.+?)(?:_\d{4}-\d{2}-\d{2})?$")


def _id_from_name(path: Path) -> str:
    found = NAME_ID.match(path.stem)
    return (found.group("id") if found else path.stem).upper()


KEYED = re.compile(r"^(?:(?P<collection>[A-Za-z_]+)/)(?P<id>\d{4}-\d{2}-\d{2}_.+)$")


def _unwrap(doc_id: str, value):
    """A row saved inside its own {doc_id, data} wrapper (sometimes twice) is the inner row, under the inner id."""
    for _ in range(3):
        if not isinstance(value, dict) or "t" in value or "ticker" in value:
            break
        inner = value.get("data") if isinstance(value.get("data"), dict) else value.get("row") if isinstance(value.get("row"), dict) else None
        if inner is None:
            break
        doc_id, value = str(value.get("doc_id") or doc_id), inner
    return doc_id, value


def _rows_in(payload, path: Path) -> list[tuple[str, dict]]:
    """Every (doc_id, row) in one file, whatever shape it was saved in."""
    return [_unwrap(doc_id, data) for doc_id, data in _rows_as_saved(payload, path)]


def _rows_as_saved(payload, path: Path) -> list[tuple[str, dict]]:
    if not isinstance(payload, dict):
        raise ValueError("the file is not a JSON object")
    fallback = str(payload.get("doc_id") or payload.get("id") or _id_from_name(path))
    found: list[tuple[str, dict]] = []
    rows = payload.get("rows")
    if isinstance(rows, list):
        for index, item in enumerate(rows):
            if not isinstance(item, dict):
                continue
            inner = item.get("data") if isinstance(item.get("data"), dict) else item.get("row") if isinstance(item.get("row"), dict) else None
            data = inner if inner is not None else {k: v for k, v in item.items() if k not in ("doc_id", "collection")}
            found.append((str(item.get("doc_id") or data.get("id") or f"{fallback}_{index + 1}"), data))
    elif isinstance(rows, dict):
        found += [(str(doc_id), data) for doc_id, data in rows.items() if isinstance(data, dict)]
    for key in ("data", "row"):
        if isinstance(payload.get(key), dict):
            found.append((fallback, payload[key]))
    for key, value in payload.items():                        # extra leg rows: call_leg_row, put_leg_row_when_triggered ...
        if key not in ("row",) and "_row" in key and isinstance(value, dict):
            found.append((str(value.get("id") or value.get("doc_id") or f"{fallback}_{key}"), value))
    keyed = [(KEYED.match(str(key)), value) for key, value in payload.items()]
    if not found and keyed and all(match and isinstance(value, dict) for match, value in keyed):
        return [(match.group("id"), value) for match, value in keyed]      # {"cards/<doc_id>": {row}, ...}
    if not found and not any(k in payload for k in ("rows", "data", "row")):
        found.append((fallback, {k: v for k, v in payload.items() if k not in ("collection", "board", "note", "status")}))
    return found


def collect(folders, session: str, *, since: str | None = None, own_outputs: bool = False) -> dict:
    """Read every board_row*.json in the folders (and their decisions sub-folder). Later files replace earlier ids.
    since (YYYY-MM-DD): files last written before that local day are counted and left out. own_outputs=True skips every
    collector output by name (the sweep); otherwise only this session's own files are skipped, as before."""
    rows: dict[str, dict] = {}
    rejected, duplicates, files_read, before_since = [], [], 0, 0
    for folder in folders:
        folder = Path(folder)
        files = sorted(set(folder.glob("board_row*.json")) | set((folder / "decisions").glob("*board_row*.json")),
                       key=lambda p: (p.stat().st_mtime, p.name))
        for path in files:
            if path.name in (f"board_rows_{session}.json", f"board_rows_sweep_{session}.json") or (own_outputs and OWN_OUTPUT.match(path.name)):
                continue                                       # this collector's own output
            mtime = path.stat().st_mtime
            written = datetime.fromtimestamp(mtime)
            if since and written.strftime("%Y-%m-%d") < since:
                before_since += 1
                continue
            files_read += 1
            try:
                payload = json.loads(path.read_text(encoding="utf-8-sig"))
                found = _rows_in(payload, path)
            except (OSError, ValueError) as error:
                rejected.append({"file": path.name, "folder": folder.name, "reason": f"{type(error).__name__}: {error}"[:200]})
                continue
            usable = [(doc_id, data) for doc_id, data in found if isinstance(data, dict) and data]
            if not usable:
                rejected.append({"file": path.name, "folder": folder.name, "reason": "no row with any field in the file"})
                continue
            collection = str(payload.get("collection") or "cards") if isinstance(payload, dict) else "cards"
            for doc_id, data in usable:
                if doc_id in rows:
                    duplicates.append({"doc_id": doc_id, "kept": path.name, "replaced": rows[doc_id]["source_file"]})
                rows[doc_id] = {"doc_id": doc_id, "collection": collection, "data": data, "source_file": path.name}
                if own_outputs:                                # the sweep only: the per-session file keeps its four fields
                    rows[doc_id].update({"source_folder": folder.name, "source_written_local": written.strftime("%Y-%m-%d %H:%M"),
                                         "source_mtime": mtime})   # the sweep orders across folders by the time, then drops it
                basis = trigger_rules.read_row_basis(data)
                if basis["legacy"]:                      # written under the 15:50 ET close rule: flagged, never rewritten
                    rows[doc_id]["legacy_flag"] = basis["flag"]
    ordered = [rows[k] for k in sorted(rows)]
    return {"version": VERSION, "session": session, "files_read": files_read, "row_count": len(ordered),
            "rows": ordered, "rejected": rejected, "duplicates": duplicates,
            "legacy_close_rule_rows": [row["doc_id"] for row in ordered if row.get("legacy_flag")],
            "since": since, "files_before_since": before_since}


def sweep(handoff_root, session: str, *, since: str | None = None) -> dict:
    """Every board row saved in ANY lab_* hand-off folder (AVS-ARCH-LB-001 L11, ACK 25 Nov 2026).

    On 25 Nov deep dives saved rows for live trades (AM, JD, USB) in lab_2026-11-20, and the per-session file read only
    the folder named for the session, so those trades showed "No card" on the board. The sweep reads every lab_* folder,
    in file-time order across folders (the newest file for an id wins), and says which folder and when each row was
    saved. It cannot see the board: a chat with the board compares and inserts the missing rows."""
    root = Path(handoff_root)
    folders = sorted(f for f in root.iterdir() if f.is_dir() and f.name.startswith("lab_")) if root.is_dir() else []
    per_folder = [collect([folder], session, since=since, own_outputs=True) for folder in folders]
    rows: dict[str, dict] = {}
    duplicates = [d for result in per_folder for d in result["duplicates"]]
    for row in sorted((r for result in per_folder for r in result["rows"]), key=lambda r: (r["source_mtime"], r["source_folder"])):
        if row["doc_id"] in rows:
            old = rows[row["doc_id"]]
            duplicates.append({"doc_id": row["doc_id"], "kept": f"{row['source_folder']}/{row['source_file']}",
                               "replaced": f"{old['source_folder']}/{old['source_file']}"})
        rows[row["doc_id"]] = row
    ordered = [{k: v for k, v in rows[key].items() if k != "source_mtime"} for key in sorted(rows)]
    by_folder: dict[str, int] = {}
    for row in ordered:
        by_folder[row["source_folder"]] = by_folder.get(row["source_folder"], 0) + 1
    return {"version": VERSION, "kind": "SWEEP_ALL_LAB_FOLDERS", "session": session, "since": since,
            "folders_read": [f.name for f in folders], "files_read": sum(r["files_read"] for r in per_folder),
            "files_before_since": sum(r["files_before_since"] for r in per_folder), "row_count": len(ordered), "by_folder": by_folder,
            "rows": ordered, "rejected": [x for r in per_folder for x in r["rejected"]], "duplicates": duplicates,
            "legacy_close_rule_rows": [row["doc_id"] for row in ordered if row.get("legacy_flag")]}


def write_sweep(result: dict, folder: Path, session: str) -> Path:
    out = Path(folder) / f"board_rows_sweep_{session}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({**result, "written_local": datetime.now().strftime("%Y-%m-%d %H:%M"), "written_to_board": "NOT_KNOWN",
                               "next_step": "a chat with access to the Card Watch Board compares these rows with the board and inserts "
                                            "the ones that are missing (never overwriting a row edited on the board); this file never "
                                            "writes to the board and cannot see what is on it"}, indent=1), encoding="utf-8")
    return out


def write(result: dict, folder: Path, session: str) -> Path:
    out = Path(folder) / f"board_rows_{session}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({**result, "written_local": datetime.now().strftime("%Y-%m-%d %H:%M"),
                               "written_to_board": False,
                               "next_step": "a chat with access to the Card Watch Board inserts these rows; this file never writes to the board"},
                              indent=1), encoding="utf-8")
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--session", required=True, help="session date YYYY-MM-DD")
    parser.add_argument("--handoff-root", default=str(WORK / "handoff"))
    parser.add_argument("--out-folder", help="default: the session's lab_<session> hand-off folder")
    parser.add_argument("--sweep", action="store_true", help="read every lab_* folder and write board_rows_sweep_<session>.json (the per-session file is untouched)")
    parser.add_argument("--since", help="with --sweep: leave out files last written before this day (YYYY-MM-DD); default: every file")
    args = parser.parse_args(argv)
    root = Path(args.handoff_root)
    if args.sweep:
        result = sweep(root, args.session, since=args.since)
        out = write_sweep(result, Path(args.out_folder) if args.out_folder else root / f"lab_{args.session}", args.session)
        print(f"{VERSION} sweep: {result['row_count']} row(s) from {result['files_read']} file(s) in {len(result['folders_read'])} folder(s) "
              f"({', '.join(f'{k} {v}' for k, v in sorted(result['by_folder'].items()))}), {len(result['rejected'])} rejected, "
              f"{result['files_before_since']} before {args.since or 'no start date'} -> {out}")
        for item in result["rejected"]:
            print(f"  REJECTED {item['folder']}/{item['file']}: {item['reason']}")
        return 0
    folders = [f for f in root.iterdir() if f.is_dir() and args.session in f.name] if root.is_dir() else []
    result = collect(folders, args.session)
    out = write(result, Path(args.out_folder) if args.out_folder else root / f"lab_{args.session}", args.session)
    print(f"{VERSION}: {result['row_count']} row(s) from {result['files_read']} file(s), {len(result['rejected'])} rejected -> {out}")
    for item in result["rejected"]:
        print(f"  REJECTED {item['file']}: {item['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
