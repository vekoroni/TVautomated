"""AVS-ARCH-LB-001 section 8, the items ACK approved for the night of 25 Nov 2026 (L3, L16, L11, L15, L4).

Business rules:
- L3  A name whose trigger is older than the Lab's median time to target says so on the triage prefill, in the Lab's own
      words and numbers. It is a label: the row, its order and every existing column stay as they were.
- L16 Every hand-off name gets the Lab's call wall and put wall on one sheet, with where the target, the trigger and the
      stop sit against them. A wall the Lab did not publish is named as missing, never shown as a level or as clear.
- L11 A board row saved in any hand-off folder is found, whichever folder the deep dive saved it in, and says where it
      came from. The collector never reads its own output back as a row.
- L15 When the macro board was built on a later day than the close its sector numbers describe, the reader is told which
      close they describe. A build before the open describes the last close by design and is not a warning.
- L4  A deep dive that ends "no longer valid" is an exit: the name is listed with its reason so the merge drops it. A later
      card for the same name and side takes its place; a WATCH or PASS card is not an exit.

Legacy behaviour replaced (verified 25 Nov): the trigger-age flag existed on 257 hand-off rows and nothing read it (40 of
the 100 tradeable queue names); the Lab's walls sat unread in handoff_evidence.jsonl; the board-row collector read only the
folder named for the session, so rows saved on 25 Nov in lab_2026-11-20 were missed; a 25 Nov 19:31 UTC build described
the 24 Nov close with no warning; TLT and NR ended "no longer valid" with no decision file.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_arch_lb_section8.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_s8
Isolated: temporary folders only; no broker, no provider, no network; no database.
"""
from __future__ import annotations

import csv
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_board_rows  # noqa: E402
import macro_live  # noqa: E402
import triage_exits  # noqa: E402
import triage_from_lab as tfl  # noqa: E402
import walls  # noqa: E402
from test_laneb_triage_from_lab import SESSION as TFL_SESSION, lab_row, world  # noqa: E402,F401  (world is a fixture)


def tfl_session():
    return TFL_SESSION


# ---------------------------------------------------------------- L3 trigger age
def test_a_trigger_older_than_the_median_time_to_target_is_named_on_the_prefill():
    row = tfl._prefill_row(lab_row("AAA", 1, lb_trigger_age="47", lb_runway_note="TRIGGER_AGE_47_EXCEEDS_Q50_15"), 1, {}, {}, {}, "rev-1")
    assert row["lb_trigger_age"] == "47" and row["lb_runway_note"] == "TRIGGER_AGE_47_EXCEEDS_Q50_15"
    assert row["trigger_age_flag"] == "TRIGGER_AGE_EXCEEDS_Q50"


def test_a_fresh_trigger_carries_its_age_and_no_flag_and_an_unknown_age_is_blank_not_zero():
    fresh = tfl._prefill_row(lab_row("AAA", 1, lb_trigger_age="3", lb_runway_note=""), 1, {}, {}, {}, "rev-1")
    assert fresh["lb_trigger_age"] == "3" and fresh["trigger_age_flag"] == ""
    unknown = tfl._prefill_row(lab_row("AAA", 1), 1, {}, {}, {}, "rev-1")
    assert unknown["lb_trigger_age"] == "" and unknown["trigger_age_flag"] == ""


def test_the_trigger_age_columns_are_the_last_columns_and_no_existing_column_moves(world):
    before = tfl.TRIAGE_COLUMNS + tfl.EXTRA_COLUMNS
    assert not set(tfl.TAIL_COLUMNS) & set(before)
    out = tfl.build_prefill(world["folder"], tfl_session(), batches=[1], packs_folder=world["packs"], handoff_root=world["root"])
    path = [p for p in tfl.write_prefill(out, world["folder"] / "out", tfl_session()) if str(p).endswith(".csv")][0]
    header = next(csv.reader(Path(path).open(encoding="utf-8-sig", newline="")))
    assert header[:len(before)] == before and header[-len(tfl.TAIL_COLUMNS):] == tfl.TAIL_COLUMNS


# ---------------------------------------------------------------- L16 walls
def name(**over):
    row = {"ticker": "AAA", "lb_order": "1", "lb_ledger_id": "2026-11-25_AAA_CALL", "direction": "CALL", "signal_price": "20.0",
           "anticipated_level": "24.0", "anticipated_level_q50": "21.5", "invalidation_price": "18.0", "thesis_trigger_level": "20.5"}
    row.update(over)
    return row


def context(**over):
    ctx = {"call_wall": "22.0", "call_wall_state": "QUALIFIED", "put_wall": "19.0", "put_wall_state": "QUALIFIED",
           "gamma_flip": "20.6", "gamma_flip_state": "GRID_REPRICED_CROSSING", "max_pain": "21.0", "pcr_vol": "0.5",
           "pcr_signal": "BALANCED", "wbs_wall_stall_rule": "If wall holds 3 sessions: close 60%."}
    ctx.update(over)
    return ctx


def test_a_call_says_where_its_targets_and_trigger_sit_against_the_call_wall_ahead():
    row = walls.wall_row(name(), context(), "rev-1")
    assert row["call_wall"] == "22" and row["put_wall"] == "19" and row["call_wall_dist_pct"] == "10" and row["put_wall_dist_pct"] == "-5"
    assert row["wall_ahead"] == "22" and row["wall_behind"] == "19"
    assert row["target_vs_wall_ahead"] == "BEYOND_WALL" and row["first_target_vs_wall_ahead"] == "BEFORE_WALL"
    assert row["trigger_vs_wall_ahead"] == "BEFORE_WALL"
    assert row["stop_vs_wall_behind"] == "WALL_BETWEEN_PRICE_AND_STOP"
    assert "target 24 is beyond the call wall 22" in row["walls_note"].lower()


def test_a_put_reads_the_put_wall_ahead_and_the_call_wall_behind():
    row = walls.wall_row(name(direction="PUT", anticipated_level="18.5", anticipated_level_q50="19.4", invalidation_price="23.0",
                              thesis_trigger_level="19.8"), context(), "rev-1")
    assert row["wall_ahead"] == "19" and row["wall_behind"] == "22"
    assert row["target_vs_wall_ahead"] == "BEYOND_WALL" and row["first_target_vs_wall_ahead"] == "BEFORE_WALL"
    assert row["stop_vs_wall_behind"] == "WALL_BETWEEN_PRICE_AND_STOP"


def test_a_wall_the_lab_did_not_publish_is_named_missing_and_nothing_is_compared_with_it():
    row = walls.wall_row(name(), context(call_wall="", call_wall_state="NO_QUALIFIED_WALL"), "rev-1")
    assert row["call_wall"] == "" and row["call_wall_state"] == "NO_QUALIFIED_WALL"
    assert row["target_vs_wall_ahead"] == "NO_WALL_PUBLISHED" and row["trigger_vs_wall_ahead"] == "NO_WALL_PUBLISHED"
    blank = walls.wall_row(name(), {}, "rev-1")
    assert blank["call_wall_state"] == "NOT_PUBLISHED" and blank["put_wall_state"] == "NOT_PUBLISHED"
    assert blank["stop_vs_wall_behind"] == "NO_WALL_PUBLISHED"


def test_a_wall_price_has_already_passed_is_said_so_and_a_name_with_no_side_is_not_compared():
    passed = walls.wall_row(name(signal_price="23.0"), context(), "rev-1")
    assert passed["target_vs_wall_ahead"] == "WALL_BEHIND_PRICE"
    no_side = walls.wall_row(name(direction="UNRESOLVED"), context(), "rev-1")
    assert no_side["call_wall"] == "22" and no_side["wall_ahead"] == "" and no_side["target_vs_wall_ahead"] == "NO_SIDE"


def test_the_sheet_says_what_the_wall_is_and_is_not():
    row = walls.wall_row(name(), context(), "rev-1")
    assert "Lab" in row["wall_basis"] and "no open-interest figure" in row["wall_basis"] and row["lab_revision"] == "rev-1"


def test_the_walls_sheet_has_one_row_per_hand_off_name_in_the_hand_off_order(tmp_path):
    folder = tmp_path / "lab_2026-11-25"
    folder.mkdir()
    rows = [name(), name(ticker="BBB", lb_order="2", lb_ledger_id="2026-11-25_BBB_PUT", direction="PUT")]
    with (folder / "handoff.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (folder / "handoff_evidence.jsonl").write_text(json.dumps({"ticker": "AAA", "lb_order": 1, "evidence": {"context": context()}}) + "\n", encoding="utf-8")
    (folder / "receipt.json").write_text(json.dumps({"lab_revision": "rev-9"}), encoding="utf-8")
    out, meta = walls.run(folder, "2026-11-25")
    written = list(csv.DictReader(out.open(encoding="utf-8", newline="")))
    assert [r["ticker"] for r in written] == ["AAA", "BBB"] and meta["rows"] == 2 and meta["with_call_wall"] == 1
    assert written[1]["call_wall_state"] == "NOT_PUBLISHED" and written[0]["lab_revision"] == "rev-9"


# ---------------------------------------------------------------- L11 sweep
def board_row(folder: Path, file_name: str, doc_id: str, when: float | None = None):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / file_name
    path.write_text(json.dumps({"doc_id": doc_id, "collection": "cards", "data": {"t": doc_id.split("_")[-2], "side": doc_id.split("_")[-1]}}), encoding="utf-8")
    if when is not None:
        os.utime(path, (when, when))
    return path


def test_a_row_saved_in_another_sessions_folder_is_found_and_says_where_it_came_from(tmp_path):
    now = time.time()
    board_row(tmp_path / "lab_2026-11-20", "board_row_2026-11-25_AM_PUT.json", "2026-11-25_AM_PUT", now - 60)
    board_row(tmp_path / "lab_2026-11-25", "board_row_2026-11-25_TEVA_CALL.json", "2026-11-25_TEVA_CALL", now)
    one_session = collect_board_rows.collect([tmp_path / "lab_2026-11-25"], "2026-11-25")
    assert [r["doc_id"] for r in one_session["rows"]] == ["2026-11-25_TEVA_CALL"]          # the legacy behaviour, pinned
    sweep = collect_board_rows.sweep(tmp_path, "2026-11-25")
    by_id = {r["doc_id"]: r for r in sweep["rows"]}
    assert set(by_id) == {"2026-11-25_AM_PUT", "2026-11-25_TEVA_CALL"}
    assert by_id["2026-11-25_AM_PUT"]["source_folder"] == "lab_2026-11-20" and by_id["2026-11-25_AM_PUT"]["source_written_local"]
    assert sweep["by_folder"] == {"lab_2026-11-20": 1, "lab_2026-11-25": 1}


def test_the_collector_never_reads_its_own_files_back_as_rows(tmp_path):
    folder = tmp_path / "lab_2026-11-25"
    board_row(folder, "board_row_2026-11-25_TEVA_CALL.json", "2026-11-25_TEVA_CALL")
    collect_board_rows.write(collect_board_rows.collect([folder], "2026-11-25"), folder, "2026-11-25")
    collect_board_rows.write_sweep(collect_board_rows.sweep(tmp_path, "2026-11-25"), folder, "2026-11-25")
    board_row(tmp_path / "lab_2026-11-20", "board_row_2026-11-20_JD_PUT.json", "2026-11-20_JD_PUT")
    collect_board_rows.write(collect_board_rows.collect([tmp_path / "lab_2026-11-20"], "2026-11-20"), tmp_path / "lab_2026-11-20", "2026-11-20")
    again = collect_board_rows.sweep(tmp_path, "2026-11-25")
    assert sorted(r["doc_id"] for r in again["rows"]) == ["2026-11-20_JD_PUT", "2026-11-25_TEVA_CALL"] and not again["rejected"]
    assert [r["doc_id"] for r in collect_board_rows.collect([folder], "2026-11-25")["rows"]] == ["2026-11-25_TEVA_CALL"]


def test_the_sweep_has_a_start_date_and_says_what_it_left_out(tmp_path):
    now = time.time()
    board_row(tmp_path / "lab_2026-11-16", "board_row_2026-11-16_OLD_CALL.json", "2026-11-16_OLD_CALL", now - 20 * 86400)
    board_row(tmp_path / "lab_2026-11-25", "board_row_2026-11-25_NEW_CALL.json", "2026-11-25_NEW_CALL", now)
    since = time.strftime("%Y-%m-%d", time.localtime(now - 5 * 86400))
    sweep = collect_board_rows.sweep(tmp_path, "2026-11-25", since=since)
    assert [r["doc_id"] for r in sweep["rows"]] == ["2026-11-25_NEW_CALL"] and sweep["since"] == since and sweep["files_before_since"] == 1
    everything = collect_board_rows.sweep(tmp_path, "2026-11-25", since=None)
    assert len(everything["rows"]) == 2


def test_the_same_row_in_two_folders_keeps_the_newest_file_and_lists_the_other(tmp_path):
    now = time.time()
    board_row(tmp_path / "lab_2026-11-20", "board_row_ADM_CALL.json", "ADM_CALL", now - 3600)
    board_row(tmp_path / "lab_2026-11-25", "board_row_ADM_CALL.json", "ADM_CALL", now)
    sweep = collect_board_rows.sweep(tmp_path, "2026-11-25")
    assert len(sweep["rows"]) == 1 and sweep["rows"][0]["source_folder"] == "lab_2026-11-25"
    assert sweep["duplicates"] == [{"doc_id": "ADM_CALL", "kept": "lab_2026-11-25/board_row_ADM_CALL.json", "replaced": "lab_2026-11-20/board_row_ADM_CALL.json"}]


# ---------------------------------------------------------------- L15 which close the sector numbers describe
def test_an_intraday_build_on_a_later_day_says_which_close_its_sector_numbers_describe():
    lag = macro_live.sector_numbers({"as_of_session": "2026-11-24", "build_kind": "INTRADAY", "built_at_utc": "2026-11-25T19:31:17+00:00"})
    assert lag["describes_session"] == "2026-11-24" and lag["built_day_et"] == "2026-11-25" and lag["day_old"] is True
    assert "2026-11-24 close" in lag["line"] and "built 2026-11-25" in lag["line"]


def test_a_build_before_the_open_or_on_the_same_day_is_not_a_warning_but_still_names_the_close():
    morning = macro_live.sector_numbers({"as_of_session": "2026-11-25", "build_kind": "MORNING", "built_at_utc": "2026-11-27T12:00:00+00:00"})
    assert morning["day_old"] is False and morning["describes_session"] == "2026-11-25"
    evening = macro_live.sector_numbers({"as_of_session": "2026-11-24", "build_kind": "EVENING", "built_at_utc": "2026-11-25T02:30:00+00:00"})
    assert evening["built_day_et"] == "2026-11-24" and evening["day_old"] is False        # 02:30 UTC is still 24 Nov in New York


def test_a_board_file_with_no_session_or_build_time_is_unknown_never_current():
    lag = macro_live.sector_numbers({"build_kind": "INTRADAY"})
    assert lag["day_old"] is None and "UNKNOWN" in lag["line"]


# ---------------------------------------------------------------- L4 deep dive INVALID
def decision(root: Path, folder: str, ticker: str, when: float, **fields):
    path = root / folder / "decisions" / f"{ticker}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"ticker": ticker, **fields}), encoding="utf-8")
    os.utime(path, (when, when))
    return path


def test_a_deep_dive_that_ends_no_longer_valid_is_listed_as_an_exit_with_its_reason(tmp_path):
    now = time.time()
    decision(tmp_path, "lab_2026-11-25", "TLT", now, card_side="CALL", decision="INVALID", decision_reason="target reached before entry")
    decision(tmp_path, "lab_2026-11-25", "ADM", now, card_side="PUT", decision="WATCH")
    decision(tmp_path, "lab_2026-11-25", "KO", now, card_side="PUT", decision="PASS", decision_reason="no edge")
    exits = triage_exits.build(tmp_path)
    assert [(e["ticker"], e["card_side"], e["exit_rule"]) for e in exits] == [("TLT", "CALL", "DEEP_DIVE_INVALID")]
    assert exits[0]["decision_reason"] == "target reached before entry" and exits[0]["source_folder"] == "lab_2026-11-25"


def test_a_later_card_for_the_same_name_and_side_takes_the_place_of_an_invalid_one(tmp_path):
    now = time.time()
    decision(tmp_path, "lab_2026-11-20", "NR", now - 86400, card_side="CALL", decision="INVALID", decision_reason="stop crossed")
    decision(tmp_path, "lab_2026-11-25", "NR", now, card_side="CALL", decision="WATCH")
    decision(tmp_path, "lab_2026-11-20", "TLT", now - 86400, card_side="CALL", decision="WATCH")
    decision(tmp_path, "lab_2026-11-25", "TLT", now, card_side="CALL", decision="invalid", decision_reason="thesis broken")
    exits = triage_exits.build(tmp_path)
    assert [(e["ticker"], e["source_folder"]) for e in exits] == [("TLT", "lab_2026-11-25")]


def test_an_invalid_verdict_with_no_reason_or_no_side_is_still_listed_and_says_what_is_missing(tmp_path):
    decision(tmp_path, "lab_2026-11-25", "XYZ", time.time(), decision="INVALID")
    exits = triage_exits.build(tmp_path)
    assert exits[0]["ticker"] == "XYZ" and exits[0]["card_side"] == "" and "NO_REASON" in exits[0]["gaps"] and "NO_SIDE" in exits[0]["gaps"]


def test_the_exits_file_is_written_even_when_there_are_none_so_the_merge_can_tell_none_from_not_run(tmp_path):
    (tmp_path / "lab_2026-11-25").mkdir()
    out = triage_exits.write(triage_exits.build(tmp_path), tmp_path / "lab_2026-11-25", "2026-11-25")
    assert out.name == "triage_exits_2026-11-25.csv" and list(csv.DictReader(out.open(encoding="utf-8", newline=""))) == []
    assert out.read_text(encoding="utf-8").startswith("ticker,card_side,decision,exit_rule")
