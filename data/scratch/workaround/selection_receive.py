#!/usr/bin/env python3
"""Receive ACK's manual selection basket from the Intelligence Lab (selection_receive_v1, 22 Nov 2026).

ACK 22 Nov 2026: names are selected by hand in the Lab, then passed to pack building and triage. Codex built the basket
(contracts\\lab_manual_selection.py, schema lab_manual_selection_v1). This is the Lane B receiving side, built to
Enhancements\\LAB_MANUAL_SELECTION_CODEX_REVIEW_20261122.md (Option A: the Lab's local API).

The Lab owns the basket. This script only reads it, through the Lab's own API on this machine, and writes its own files
into handoff\\lab_<session>\\selection\\. It writes nothing to the Lab, the basket, a ledger, a card or the board, calls no
provider and never opens the basket's database.

    1. Read one coherent basket version (listing, then export at that version; a 409 means read again).
    2. Archive the exact JSON with its checksum before anything is built from it (all five evidence families).
    3. Match each pick to the session's hand-off on run, revision and row key; contract and side must agree.
         CURRENT / STALE / NOT_ON_HANDOFF / INTEGRITY_MISMATCH. Never matched or substituted by ticker.
    4. Write the selection's own triage prefill, in the order ACK saved the picks, beside the Lab batches.
    5. Write the manifest (every pick, removals kept and marked) and the ticker list for pack building.

A selection is research intent. It grants no permission and changes no verdict, side, contract or rank.
A failed read is a failure, never an empty basket. No output is written over.

Run from the repo root (PowerShell), with the Lab app running:
    venv\\Scripts\\python.exe data\\scratch\\workaround\\selection_receive.py
    venv\\Scripts\\python.exe data\\scratch\\workaround\\selection_receive.py --check data\\scratch\\workaround\\handoff\\lab_2026-11-23\\selection\\selection_v3_triage_2026-11-23.csv
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import triage_from_lab

VERSION = "selection_receive_v1"
SCHEMA = "lab_manual_selection_v1"
WORK = Path(__file__).resolve().parent
DEFAULT_API = "http://127.0.0.1:5002"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}
FAMILIES = ("structure", "option_risk", "context", "morning")           # the families the hand-off row is built from
SELECTION_COLUMNS = ["selection_seq", "selection_id", "selection_state", "selection_reason", "selection_row_basis", "selection_note",
                     "selection_saved_at", "selection_source_run", "selection_source_revision", "selection_row_key",
                     "selection_counterpart", "selection_basket_version", "selection_authority"]
MANIFEST_COLUMNS = ["seq", "selection_id", "ticker", "side", "contract", "state", "reason", "change", "row_basis", "note", "saved_at",
                    "source_run", "source_revision", "row_key", "lab_rank", "lab_verdict", "counterpart", "snapshot_sha256",
                    "basket_version", "authority"]


class ReceivingError(RuntimeError):
    """The basket could not be read as one coherent, valid version. Never treated as an empty basket."""


def _http_get(url: str) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def _json(raw: bytes, what: str) -> dict:
    try:
        value = json.loads(raw)
    except (ValueError, TypeError) as error:
        raise ReceivingError(f"{what}: the Lab's answer is not JSON") from error
    if not isinstance(value, dict):
        raise ReceivingError(f"{what}: the Lab's answer is not a JSON object")
    return value


def _validate(bundle: dict, version: int) -> None:
    if bundle.get("schema") != SCHEMA:
        raise ReceivingError(f"export schema is {bundle.get('schema')!r}, expected {SCHEMA}")
    if bundle.get("version") != version or not isinstance(bundle.get("entries"), list):
        raise ReceivingError(f"export is version {bundle.get('version')!r}, the listing said {version}")
    for index, entry in enumerate(bundle["entries"]):
        snapshot = entry.get("snapshot") if isinstance(entry, dict) else None
        fields = ((snapshot or {}).get("card") or {}).get("fields") if isinstance(snapshot, dict) else None
        missing = [key for key in ("id", "saved_at", "snapshot_sha256") if not (isinstance(entry, dict) and entry.get(key))]
        missing += [key for key in ("run_id", "revision", "row_key") if not (isinstance(snapshot, dict) and snapshot.get(key))]
        if not isinstance(fields, dict) or not fields.get("ticker"):
            missing.append("card.fields.ticker")
        if missing:
            raise ReceivingError(f"export entry {index + 1} lacks {', '.join(missing)}")


def fetch(api: str = DEFAULT_API, *, get=_http_get, attempts: int = 4) -> tuple[dict, bytes, str]:
    """(bundle, the exact bytes, the export URL) for one coherent basket version. Raises ReceivingError on any failure."""
    api = api.rstrip("/")
    if urlsplit(api).hostname not in LOCAL_HOSTS:
        raise ReceivingError(f"{api} is not this machine: the basket is read from the local Lab only")
    last = "no attempt made"
    for _ in range(attempts):
        try:
            status, raw = get(f"{api}/api/manual-selections")
        except OSError as error:
            raise ReceivingError(f"the Lab is not answering at {api} ({error}): start the Lab app and try again") from error
        if status != 200:
            raise ReceivingError(f"the basket listing answered {status}")
        listing = _json(raw, "listing")
        version = listing.get("version")
        if listing.get("schema") != SCHEMA or not isinstance(version, int) or not isinstance(listing.get("entries"), list):
            raise ReceivingError(f"listing schema or version not as expected ({listing.get('schema')!r}, {version!r})")
        url = f"{api}/api/manual-selections/export?version={version}&format=json"
        try:
            status, raw = get(url)
        except OSError as error:
            raise ReceivingError(f"the export could not be read ({error})") from error
        if status == 409:                                   # the basket changed between the two reads: read both again
            last = f"basket changed while version {version} was being read"
            continue
        if status != 200:
            raise ReceivingError(f"the basket export answered {status}")
        bundle = _json(raw, "export")
        _validate(bundle, version)
        if [e.get("id") for e in listing["entries"]] != [e["id"] for e in bundle["entries"]]:
            last = f"listing and export of version {version} name different selections"
            continue
        return bundle, raw, url
    raise ReceivingError(f"no coherent basket version after {attempts} reads: {last}")


def _free_path(path: Path) -> Path:
    """`path`, or the next unused `_build<k>` name beside it. Nothing here is ever written over."""
    if not path.exists():
        return path
    for k in range(2, 1000):
        candidate = path.with_name(f"{path.stem}_build{k}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(path)


def archive(raw: bytes, bundle: dict, folder: Path, url: str) -> dict:
    """Save the exact JSON and a receipt. The same bytes reuse the same file; different bytes get their own."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    sha, version = hashlib.sha256(raw).hexdigest(), bundle["version"]
    path = folder / f"manual_selection_v{version}.json"
    if path.exists() and path.read_bytes() != raw:
        path = folder / f"manual_selection_v{version}_{sha[:8]}.json"
    if not path.exists():
        path.write_bytes(raw)
    receipt = {"version": VERSION, "schema": bundle.get("schema"), "basket_version": version, "entries": len(bundle["entries"]),
               "sha256": sha, "source_url": url, "received_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "archive_file": str(path), "basket_authority": bundle.get("authority"),
               "note": "Research intent only. No verdict, side, contract, rank or permission is changed by a selection."}
    receipt_path = path.with_name(path.name.replace("manual_selection_", "selection_receipt_"))
    receipt["receipt_file"] = str(receipt_path)
    if not receipt_path.exists():
        receipt_path.write_text(json.dumps(receipt, indent=1), encoding="utf-8")
    return receipt


def frozen_row(entry: dict) -> dict:
    """The pick as a hand-off-shaped row, from the frozen card and the four families the hand-off row is built from."""
    snapshot = entry["snapshot"]
    row = dict(snapshot["card"]["fields"])
    for family in FAMILIES:
        row.update(((snapshot.get("evidence") or {}).get(family) or {}).get("fields") or {})
    return row


def _same(a, b) -> bool:
    return re.sub(r"\s+", "", str(a or "")).upper() == re.sub(r"\s+", "", str(b or "")).upper()


def classify(bundle: dict, handoff_rows: list[dict], handoff_receipt: dict) -> list[dict]:
    """One record per pick, in the export's own order (the order ACK saved them in)."""
    by_key = {str(row.get("lb_row_key") or ""): row for row in handoff_rows if row.get("lb_row_key")}
    by_ticker: dict[str, list[dict]] = {}
    for row in handoff_rows:
        by_ticker.setdefault(str(row.get("ticker") or "").upper(), []).append(row)
    run, revision = str(handoff_receipt.get("run_id") or ""), str(handoff_receipt.get("lab_revision") or "")
    picks = []
    for seq, entry in enumerate(bundle["entries"], 1):
        snapshot, frozen = entry["snapshot"], frozen_row(entry)
        ticker = str(frozen.get("ticker") or "").upper().strip()
        pick = {"seq": seq, "selection_id": entry["id"], "ticker": ticker, "side": str(frozen.get("direction") or "").upper().strip(),
                "contract": str(frozen.get("contract_symbol") or "").strip(), "note": str(entry.get("note") or ""),
                "saved_at": entry["saved_at"], "source_run": snapshot["run_id"], "source_revision": snapshot["revision"],
                "row_key": snapshot["row_key"], "lab_rank": frozen.get("lab_rank"), "lab_verdict": frozen.get("lab_verdict"),
                "snapshot_sha256": entry["snapshot_sha256"], "basket_version": bundle["version"], "authority": "RESEARCH_ONLY",
                "counterpart": "", "row": frozen, "row_basis": "FROZEN_SNAPSHOT", "change": ""}
        same_publication = snapshot["run_id"] == run and snapshot["revision"] == revision
        match = by_key.get(snapshot["row_key"]) if same_publication else None
        if match is not None:
            differs = [name for name, key in (("contract", "contract_symbol"), ("side", "direction")) if not _same(match.get(key), frozen.get(key))]
            if differs:
                pick.update(state="INTEGRITY_MISMATCH", reason=f"the hand-off row with this key has a different {' and '.join(differs)}: "
                            "not treated as a match; the frozen pick is shown")
            else:
                pick.update(state="CURRENT", reason="the exact selected row is on this session's hand-off", row=match, row_basis="HANDOFF_ROW")
        elif same_publication:
            pick.update(state="NOT_ON_HANDOFF", reason=f"the Lab published this card (verdict {frozen.get('lab_verdict') or 'not stated'}) but the hand-off "
                        "does not carry the row: research only, from the frozen card; no blocked verdict or repair requirement is bypassed")
        else:
            pick.update(state="STALE", reason=f"selected from run {snapshot['run_id']} revision {str(snapshot['revision'])[:8]}; this session's hand-off is "
                        f"run {run} revision {revision[:8]}: the frozen pick is kept as selected")
        if pick["state"] != "CURRENT" and by_ticker.get(ticker):
            current = by_ticker[ticker][0]
            pick["counterpart"] = (f"current hand-off row for {ticker}: {current.get('direction')} {current.get('contract_symbol')}, Lab rank "
                                   f"{current.get('lab_rank')}; shown for comparison, not substituted (ACK must accept it explicitly)")
        picks.append(pick)
    return picks


def _previous_archive(folder: Path, version: int) -> dict | None:
    """The newest archived basket of a lower version: the only basis for saying a pick was removed."""
    found = []
    for path in Path(folder).glob("manual_selection_v*.json"):
        number = re.match(r"manual_selection_v(\d+)", path.name)
        if number and int(number.group(1)) < version:
            found.append((int(number.group(1)), path.stat().st_mtime, path))
    if not found:
        return None
    try:
        return json.loads(sorted(found)[-1][2].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_csv(path: Path, columns: list[str], rows: list[dict]) -> Path:
    path = _free_path(path)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def build(raw: bytes, bundle: dict, folder: Path, session: str, url: str, *, packs_folder: Path | None, handoff_root: Path) -> dict:
    """Archive the basket, then write the manifest, the selection's triage prefill and the pack ticker list."""
    folder = Path(folder)
    out_folder = folder / "selection"
    previous = _previous_archive(out_folder, bundle["version"]) if out_folder.is_dir() else None
    receipt = archive(raw, bundle, out_folder, url)                                  # the archive comes before any derived file
    result = {"state": "OK", "receipt": receipt, "prefill_file": None, "manifest_file": None, "pack_tickers_file": None, "pack_command": "",
              "counts": {}}
    if not bundle["entries"]:
        result["state"] = "EMPTY_BASKET"
        return result
    handoff_rows = triage_from_lab._read_csv(folder / "handoff.csv")
    handoff_receipt = json.loads((folder / "receipt.json").read_text(encoding="utf-8-sig"))
    picks = classify(bundle, handoff_rows, handoff_receipt)
    revision = str(handoff_receipt.get("lab_revision") or "")
    version = bundle["version"]

    removed = []
    if previous:
        before = {e["id"]: e for e in previous.get("entries", [])}
        for pick in picks:
            if pick["selection_id"] not in before:
                pick["change"] = "ADDED"
            elif str(before[pick["selection_id"]].get("note") or "") != pick["note"]:
                pick["change"] = "NOTE_CHANGED"
        now = {pick["selection_id"] for pick in picks}
        for old in previous.get("entries", []):
            if old["id"] not in now:
                frozen = frozen_row(old)
                removed.append({"seq": "", "selection_id": old["id"], "ticker": str(frozen.get("ticker") or "").upper(),
                                "side": str(frozen.get("direction") or "").upper(), "contract": frozen.get("contract_symbol") or "",
                                "state": "REMOVED_FROM_BASKET", "change": "REMOVED", "row_basis": "",
                                "reason": f"in basket v{previous.get('version')}, not in v{version}: kept here and marked; earlier files are unchanged",
                                "note": old.get("note") or "", "saved_at": old.get("saved_at"), "source_run": old["snapshot"]["run_id"],
                                "source_revision": old["snapshot"]["revision"], "row_key": old["snapshot"]["row_key"],
                                "lab_rank": frozen.get("lab_rank"), "lab_verdict": frozen.get("lab_verdict"), "counterpart": "",
                                "snapshot_sha256": old.get("snapshot_sha256"), "basket_version": version, "authority": "RESEARCH_ONLY"})
    result["manifest_file"] = str(_write_csv(out_folder / f"selection_manifest_v{version}_{revision[:8]}.csv", MANIFEST_COLUMNS, picks + removed))

    macro_path = folder / f"triage_macro_context_{session}.csv"
    macro_by_id = {r.get("ledger_id"): r for r in triage_from_lab._read_csv(macro_path)} if macro_path.is_file() else None
    assessment_path = folder / f"triage_assessment_{session}.csv"
    assessed = {r.get("ledger_id"): r for r in triage_from_lab._read_csv(assessment_path)} if assessment_path.is_file() else None
    rows = []
    for pick in picks:
        lab = dict(pick["row"])
        if not lab.get("lb_ledger_id") and pick["side"] in ("CALL", "PUT"):
            lab["lb_ledger_id"] = f"{session}_{pick['ticker']}_{pick['side']}"      # selection_id, not this, is the pick's identity
        levels = None
        pack_zip = Path(packs_folder) / f"{pick['ticker']}_pack.zip" if packs_folder else None
        if pack_zip is not None and pack_zip.is_file():
            try:
                levels = triage_from_lab.pack_levels(pack_zip, pick["ticker"])
            except Exception:                                   # an unreadable pack is reported as a missing pack
                levels = None
        macro = None if macro_by_id is None else (macro_by_id.get(lab.get("lb_ledger_id")) or {})
        row = triage_from_lab._prefill_row(lab, pick["seq"], macro, levels,
                                           triage_from_lab.earlier_card(handoff_root, pick["ticker"], session), revision,
                                           # Lane B's assessment is for today's hand-off row, so only a CURRENT pick takes it
                                           assessment=None if assessed is None else
                                           ((assessed.get(lab.get("lb_ledger_id")) or {}) if pick["state"] == "CURRENT" else {}))
        row.update({"selection_seq": pick["seq"], "selection_id": pick["selection_id"], "selection_state": pick["state"],
                    "selection_reason": pick["reason"], "selection_row_basis": pick["row_basis"], "selection_note": pick["note"],
                    "selection_saved_at": pick["saved_at"], "selection_source_run": pick["source_run"],
                    "selection_source_revision": pick["source_revision"], "selection_row_key": pick["row_key"],
                    "selection_counterpart": pick["counterpart"], "selection_basket_version": version, "selection_authority": pick["authority"]})
        rows.append(row)
    columns = triage_from_lab.TRIAGE_COLUMNS + triage_from_lab.EXTRA_COLUMNS + SELECTION_COLUMNS
    result["prefill_file"] = str(_write_csv(out_folder / f"selection_v{version}_{revision[:8]}_triage_prefill_{session}.csv", columns, rows))

    tickers = list(dict.fromkeys(pick["ticker"] for pick in picks))               # one pack per ticker, in the saved order
    tickers_path = _free_path(out_folder / f"selection_pack_tickers_v{version}.txt")
    tickers_path.write_text("\n".join(tickers) + "\n", encoding="utf-8")
    result["pack_tickers_file"] = str(tickers_path)
    result["pack_command"] = f'& "{WORK / "avs_day.ps1"}" packs -Tickers {",".join(tickers)}'
    counts: dict[str, int] = {}
    for pick in picks:
        counts[pick["state"]] = counts.get(pick["state"], 0) + 1
    result["counts"] = {**counts, **({"REMOVED_FROM_BASKET": len(removed)} if removed else {})}
    note = [f"# Manual selection, basket v{version}, session {session}", "",
            f"{VERSION}, received {receipt['received_at_utc']}. Read from the Lab's local API; archived as {Path(receipt['archive_file']).name} "
            f"(sha256 {receipt['sha256'][:16]}). Hand-off revision {revision[:8]}.", "",
            "**Research intent only.** A selection changes no verdict, side, contract or rank and grants no permission to trade.", "",
            "Picks are in the order ACK saved them. Several picks for one ticker are separate rows; selection_id is each pick's identity.", "",
            "| # | Ticker | Side | Contract | State | Note |", "|---|---|---|---|---|---|"]
    note += [f"| {p['seq']} | {p['ticker']} | {p['side']} | {p['contract']} | {p['state']} | {p['note']} |" for p in picks]
    note += ["", "## What each state means", "",
             "- CURRENT: the exact selected row is on this session's hand-off; the hand-off row is used.",
             "- STALE: selected from another run or revision. The frozen pick is kept as selected. A current row for the same ticker is in "
             "selection_counterpart for comparison and is not substituted.",
             "- NOT_ON_HANDOFF: the Lab published the card but the hand-off left it out. Research only, from the frozen card.",
             "- INTEGRITY_MISMATCH: the row key matched but the contract or side did not. Not treated as a match.", "",
             "## Packs", "", "```powershell", result["pack_command"], "```", "",
             "A pack is built from the newest run. For a STALE pick its data is newer than the frozen card: the pack states its own run.", "",
             "## To finish the selection triage", "",
             f"Complete the prefill and save it as selection_v{version}_triage_{session}.csv in this folder, keeping selection_id on every row. "
             "Then check it:", "", "```powershell",
             f'& "{WORK.parents[2] / "venv" / "Scripts" / "python.exe"}" "{WORK / "selection_receive.py"}" --check '
             f'"{out_folder / f"selection_v{version}_triage_{session}.csv"}"', "```", ""]
    note_path = _free_path(out_folder / f"selection_v{version}_{revision[:8]}_{session}.md")
    note_path.write_text("\n".join(note), encoding="utf-8")
    result["note_file"] = str(note_path)
    return result


def check_selection_triage(triage_csv: Path, manifest_csv: Path) -> dict:
    """The completed selection triage against its manifest: by selection id, never by Lab batch. {fails, warns}."""
    triage = triage_from_lab._read_csv(Path(triage_csv))
    manifest = [row for row in triage_from_lab._read_csv(Path(manifest_csv)) if row.get("state") != "REMOVED_FROM_BASKET"]
    fails, warns = [], []
    if triage and "selection_id" not in triage[0]:
        return {"fails": ["the triage has no selection_id column: it cannot be matched to the selection"], "warns": []}
    ids = [row.get("selection_id", "") for row in triage]
    expected = {row["selection_id"]: row for row in manifest}
    twice = sorted({i for i in ids if ids.count(i) > 1})
    if twice:
        fails.append("selection on the triage twice: " + ", ".join(twice))
    missing = [i for i in expected if i not in ids]
    if missing:
        fails.append("selections missing from the triage: " + ", ".join(f"{i} ({expected[i]['ticker']})" for i in missing))
    extra = sorted(set(ids) - set(expected))
    if extra:
        fails.append("rows on the triage that are not in the selection: " + ", ".join(extra))
    for row in triage:
        want = expected.get(row.get("selection_id", ""))
        if want and want["side"] and str(row.get("side") or "").upper() != want["side"]:
            fails.append(f"{row.get('ticker')} ({row['selection_id']}): side {row.get('side')!r} is not the selected side {want['side']}; "
                         "a change of side is a new selection, not an edit")
        for column in triage_from_lab.DECISION_COLUMNS:
            if str(row.get(column) or "").strip():
                warns.append(f"{row.get('ticker')} ({row.get('selection_id')}): decision column {column} is already filled; "
                             "the triage leaves decisions to the deep dive")
                break
    return {"fails": fails, "warns": warns}


def _newest(folder: Path, pattern: str) -> Path | None:
    found = sorted(Path(folder).glob(pattern), key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--session", help="session date YYYY-MM-DD (default: today_context.json)")
    parser.add_argument("--folder", help="hand-off folder (default: handoff\\lab_<session>)")
    parser.add_argument("--api", default=DEFAULT_API, help="the local Lab app (this machine only)")
    parser.add_argument("--packs-folder", help="default: data\\scratch\\ticker_packs\\<session>")
    parser.add_argument("--handoff-root", default=str(WORK / "handoff"))
    parser.add_argument("--check", help="check a completed selection triage file against the newest manifest beside it")
    args = parser.parse_args(argv)
    if args.check:
        triage = Path(args.check)
        manifest = _newest(triage.parent, "selection_manifest_v*.csv")
        if manifest is None:
            print(f"{VERSION}: no selection manifest beside {triage.name}")
            return 2
        result = check_selection_triage(triage, manifest)
        for line in result["fails"]:
            print("FAIL", line)
        for line in result["warns"]:
            print("WARN", line)
        print(f"{VERSION}: {triage.name} against {manifest.name}: {'FAIL' if result['fails'] else 'PASS'} "
              f"({len(result['fails'])} fails, {len(result['warns'])} warnings)")
        return 1 if result["fails"] else 0
    session = args.session or str(json.loads((WORK / "today_context.json").read_text(encoding="utf-8-sig")).get("session") or "")
    folder = Path(args.folder) if args.folder else WORK / "handoff" / f"lab_{session}"
    if not (folder / "handoff.csv").is_file():
        print(f"{VERSION}: no handoff.csv in {folder}: build the hand-off first (avs_day.ps1 evening)")
        return 2
    try:
        bundle, raw, url = fetch(args.api)
    except ReceivingError as error:
        print(f"{VERSION}: RECEIVING FAILED: {error}. Nothing was written; this is not an empty basket.")
        return 2
    packs = Path(args.packs_folder) if args.packs_folder else triage_from_lab.PACKS_ROOT / session
    result = build(raw, bundle, folder, session, url, packs_folder=packs if packs.is_dir() else None, handoff_root=Path(args.handoff_root))
    if result["state"] == "EMPTY_BASKET":
        print(f"{VERSION}: basket v{bundle['version']} is empty. Archived {Path(result['receipt']['archive_file']).name}; nothing else was built.")
        return 0
    print(f"{VERSION}: basket v{bundle['version']}, {len(bundle['entries'])} picks {result['counts']}")
    print(f"  prefill   {result['prefill_file']}")
    print(f"  manifest  {result['manifest_file']}")
    print(f"  note      {result['note_file']}")
    print(f"  packs     {result['pack_command']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
