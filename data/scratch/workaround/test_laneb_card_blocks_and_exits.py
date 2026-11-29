"""AVS-ARCH-LB-001 section 8 follow-up (ACK 25 Nov 2026, "Yes, build them"): the card completeness check and the
"target reached before entry" exit.

Business rules:
- Card blocks. From 25 Nov a deep dive writes five blocks to the decision file: the macro it was built on, the risk
  block, the walls, the trigger age and the herd block. The ticket list says, per card, which block or part is missing.
  A part written "unfilled: <why>" is there but is named as unfilled. A card written before the rule is BEFORE_RULE,
  never INCOMPLETE. It is a label: no ticket is added, removed, re-ordered or flagged for action by it.
- Target reached before entry. A live card with no recorded fill whose first target has already traded on a session
  after the card was written is listed as an exit with the day and the price. So is a name the last merge itself marked
  TARGET REACHED and kept, when no card for it records a fill. A card with a fill is never an exit by this rule. Without
  price bars nothing is assumed: the rule says nothing rather than "not reached".

Legacy behaviour replaced (verified 25 Nov): the new blocks were prompt lines no code checked; TLT sat in the rolling
merged triage marked TARGET REACHED and was carried forward.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_card_blocks_and_exits.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_cb
Isolated: temporary folders only; no broker, no provider, no network; no database (the price bars are passed in).
"""
from __future__ import annotations

import csv
import json
import os
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import card_blocks  # noqa: E402
import ticket_ready  # noqa: E402
import triage_exits  # noqa: E402
from test_laneb_ticket_ready import by_ticker, card, handoff  # noqa: E402

RULES = {"version": "test", "required_from_session": "2026-11-27",
         "blocks": {"macro_at_build": ["money_tag", "board_built_at_utc"], "risk": ["at", "worst", "turn"], "walls": ["call", "put"],
                    "trigger_age": ["entry_style"], "herd": ["mood", "position"]}}
FULL = {"macro_at_build": {"money_tag": "WITH", "board_built_at_utc": "2026-11-27T12:00:00+00:00"},
        "risk": {"at": 224, "worst": "gap through the stop over the weekend", "turn": "put row takes over below 23.29"},
        "walls": {"call": 26, "put": 23}, "trigger_age": {"entry_style": "fresh trigger"}, "herd": {"mood": "risk on", "position": "EARLY"}}
TODAY = date(2026, 11, 27)
# every block and part the live rules (config\card_blocks_v1.json) ask for, as a deep dive would write them
LIVE_FULL = {name: {part: "written" for part in parts} for name, parts in card_blocks.load_rules()["blocks"].items()}


# ---------------------------------------------------------------- card blocks
def test_a_card_with_every_block_is_complete():
    assert card_blocks.check({**card("AAA"), **FULL}, "lab_2026-11-27", RULES) == {"card_blocks_state": "COMPLETE", "card_blocks_missing": ""}


def test_a_missing_block_and_a_missing_part_are_each_named():
    partial = {**card("AAA"), **FULL, "risk": {"at": 224, "worst": "", "turn": None}}
    del partial["herd"]
    out = card_blocks.check(partial, "lab_2026-11-27", RULES)
    assert out["card_blocks_state"] == "INCOMPLETE" and out["card_blocks_missing"] == "risk.worst; risk.turn; herd"


def test_a_part_written_unfilled_is_named_as_unfilled_not_as_missing_and_not_as_complete():
    out = card_blocks.check({**card("AAA"), **FULL, "walls": {"call": "unfilled: no chain after hours", "put": 23}}, "lab_2026-11-27", RULES)
    assert out["card_blocks_state"] == "INCOMPLETE" and out["card_blocks_missing"] == "walls.call (unfilled)"


def test_a_card_written_before_the_rule_is_before_rule_never_incomplete():
    assert card_blocks.check(card("AAA"), "lab_2026-11-20", RULES) == {"card_blocks_state": "BEFORE_RULE", "card_blocks_missing": ""}


def test_an_old_folder_card_that_carries_any_new_block_is_checked_in_full():
    out = card_blocks.check({**card("AAA"), "risk": FULL["risk"]}, "lab_2026-11-25", RULES)
    assert out["card_blocks_state"] == "INCOMPLETE" and out["card_blocks_missing"] == "macro_at_build; walls; trigger_age; herd"


def test_a_card_from_the_rule_on_with_no_block_at_all_is_incomplete_in_every_block():
    out = card_blocks.check(card("AAA"), "lab_2026-11-27", RULES)
    assert out["card_blocks_state"] == "INCOMPLETE" and out["card_blocks_missing"] == "macro_at_build; risk; walls; trigger_age; herd"


def test_a_zero_is_a_value_and_a_folder_with_no_date_is_judged_by_what_the_card_carries():
    zero = card_blocks.check({**card("AAA"), **FULL, "risk": {"at": 0, "worst": "x", "turn": "y"}}, "lab_2026-11-27", RULES)
    assert zero["card_blocks_state"] == "COMPLETE"
    assert card_blocks.check(card("AAA"), "recard", RULES)["card_blocks_state"] == "BEFORE_RULE"


def test_the_ticket_carries_the_card_blocks_and_the_list_order_and_flags_do_not_change(tmp_path):
    root = handoff(tmp_path, {"lab_2026-11-27": [card("AAA", time_stop="2026-12-02"), card("BBB", time_stop="2026-12-02", **LIVE_FULL)],
                              "lab_2026-11-20": [card("OLD", time_stop="2026-12-02")]})
    tickets = ticket_ready.build_tickets(root, TODAY, None)
    got = by_ticker(tickets)
    assert got["AAA"]["card_blocks_state"] == "INCOMPLETE" and "herd" in got["AAA"]["card_blocks_missing"]
    assert got["BBB"]["card_blocks_state"] == "COMPLETE" and got["OLD"]["card_blocks_state"] == "BEFORE_RULE"
    assert [t["ticker"] for t in tickets] == ["AAA", "BBB", "OLD"]
    assert not any("BLOCK" in flag for t in tickets for flag in t["flags"])           # a label, never a "needs action" flag


def test_the_page_names_an_incomplete_card_and_stays_quiet_about_the_others(tmp_path):
    root = handoff(tmp_path, {"lab_2026-11-27": [card("AAA", time_stop="2026-12-02"), card("BBB", time_stop="2026-12-02", **LIVE_FULL)],
                              "lab_2026-11-20": [card("OLD", time_stop="2026-12-02")]})
    md_path, csv_path = ticket_ready.write_list(ticket_ready.build_tickets(root, TODAY, None), tmp_path / "out", "2026-11-27", None, TODAY)
    page = md_path.read_text(encoding="utf-8")
    assert page.count("Card blocks: INCOMPLETE") == 1 and "missing macro_at_build; risk; walls; trigger_age; herd" in page
    header = next(csv.reader(csv_path.open(encoding="utf-8", newline="")))
    assert header[-2:] == ["card_blocks_state", "card_blocks_missing"]


# ---------------------------------------------------------------- target reached before entry
def decision(root: Path, folder: str, ticker: str, when: float, **fields):
    path = root / folder / "decisions" / f"{ticker}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"ticker": ticker, **fields}), encoding="utf-8")
    os.utime(path, (when, when))
    return path


def at(day: str) -> float:
    return time.mktime(time.strptime(day + " 20:00", "%Y-%m-%d %H:%M"))


def store(bars_by_ticker):
    """A stand-in for the price store: bars(ticker, from_day) -> [(day, high, low)], days on or after from_day."""
    return lambda ticker, from_day: [b for b in bars_by_ticker.get(ticker, []) if b[0] >= from_day]


WATCH = {"card_side": "CALL", "decision": "WATCH", "one_contract_exit": {"target_stock": 25.85}, "fill": None}


def test_a_card_with_no_fill_whose_first_target_has_traded_since_is_an_exit_with_the_day_and_price(tmp_path):
    decision(tmp_path, "lab_2026-11-20", "AAA", at("2026-11-19"), **WATCH)
    exits = triage_exits.build(tmp_path, bars=store({"AAA": [("2026-11-20", 25.10, 24.0), ("2026-11-23", 26.02, 25.2), ("2026-11-24", 27.0, 26.0)]}))
    assert [(e["ticker"], e["exit_rule"]) for e in exits] == [("AAA", "TARGET_REACHED_BEFORE_ENTRY")]
    assert "25.85" in exits[0]["evidence"] and "2026-11-23" in exits[0]["evidence"] and "26.02" in exits[0]["evidence"]
    assert exits[0]["decision"] == "WATCH" and exits[0]["source_folder"] == "lab_2026-11-20"


def test_a_put_reads_the_low_and_a_target_not_yet_traded_is_not_an_exit(tmp_path):
    decision(tmp_path, "lab_2026-11-20", "PPP", at("2026-11-19"), **{**WATCH, "card_side": "PUT", "one_contract_exit": {"target_stock": 20.0}})
    decision(tmp_path, "lab_2026-11-20", "QQQ", at("2026-11-19"), **WATCH)
    bars = store({"PPP": [("2026-11-20", 22.0, 19.95)], "QQQ": [("2026-11-20", 25.84, 24.0)]})
    assert [e["ticker"] for e in triage_exits.build(tmp_path, bars=bars)] == ["PPP"]


def test_a_card_with_a_recorded_fill_is_never_an_exit_by_this_rule(tmp_path):
    decision(tmp_path, "lab_2026-11-20", "AAA", at("2026-11-19"), **{**WATCH, "fill": {"price": 2.2, "quantity": 1}})
    assert triage_exits.build(tmp_path, bars=store({"AAA": [("2026-11-20", 30.0, 24.0)]})) == []


def test_only_sessions_after_the_card_was_written_count(tmp_path):
    decision(tmp_path, "lab_2026-11-20", "AAA", at("2026-11-23"), **WATCH)          # re-written on the evening of 23 Nov
    bars = store({"AAA": [("2026-11-20", 26.5, 24.0), ("2026-11-23", 26.5, 25.0), ("2026-11-24", 25.5, 25.0)]})
    assert triage_exits.build(tmp_path, bars=bars) == []                              # the highs on or before 23 Nov do not count


def test_a_card_with_no_target_or_no_side_is_not_judged_and_no_bars_means_nothing_is_assumed(tmp_path):
    decision(tmp_path, "lab_2026-11-20", "NOT", at("2026-11-19"), card_side="CALL", decision="WATCH", fill=None)
    decision(tmp_path, "lab_2026-11-20", "NOS", at("2026-11-19"), decision="WATCH", one_contract_exit={"target_stock": 5}, fill=None)
    decision(tmp_path, "lab_2026-11-20", "AAA", at("2026-11-19"), **WATCH)
    assert triage_exits.build(tmp_path, bars=store({"NOT": [("2026-11-20", 99, 1)], "NOS": [("2026-11-20", 99, 1)]})) == []
    assert triage_exits.build(tmp_path) == []                                         # no price reader given: the rule is silent


def test_the_first_target_falls_back_to_the_first_number_in_targets(tmp_path):
    decision(tmp_path, "lab_2026-11-20", "AAA", at("2026-11-19"), card_side="CALL", decision="WATCH", targets=[25.85, 27.0], fill=None)
    exits = triage_exits.build(tmp_path, bars=store({"AAA": [("2026-11-20", 26.0, 24.0)]}))
    assert [e["exit_rule"] for e in exits] == ["TARGET_REACHED_BEFORE_ENTRY"]


def merged(folder: Path, session: str, rows):
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f"merged_triage_rolling_{session}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["ticker", "side", "tape_status_live", "pays_at_half_target"])
        writer.writeheader()
        writer.writerows(rows)


def test_a_name_the_last_merge_marked_target_reached_and_kept_is_an_exit_unless_a_card_records_a_fill(tmp_path):
    folder = tmp_path / "lab_2026-11-25"
    merged(folder, "2026-11-25", [{"ticker": "TLT", "side": "CALL", "tape_status_live": "TARGET REACHED", "pays_at_half_target": "N (-33.9%)"},
                                  {"ticker": "HELD", "side": "CALL", "tape_status_live": "TARGET REACHED", "pays_at_half_target": ""},
                                  {"ticker": "ADM", "side": "PUT", "tape_status_live": "THROUGH (confirm 2x5m)", "pays_at_half_target": ""}])
    decision(tmp_path, "lab_2026-11-25", "HELD", at("2026-11-24"), card_side="CALL", decision="TRADE", fill={"price": 1.0, "quantity": 1})
    exits = triage_exits.build(tmp_path, merged_folder=folder, session="2026-11-25")
    assert [(e["ticker"], e["card_side"], e["exit_rule"]) for e in exits] == [("TLT", "CALL", "TARGET_REACHED_ON_LAST_MERGE")]
    assert exits[0]["source_file"] == "merged_triage_rolling_2026-11-25.csv" and "TARGET REACHED" in exits[0]["evidence"]


def test_an_invalid_verdict_outranks_the_target_rule_and_each_name_and_side_is_listed_once(tmp_path):
    folder = tmp_path / "lab_2026-11-25"
    merged(folder, "2026-11-25", [{"ticker": "TLT", "side": "CALL", "tape_status_live": "TARGET REACHED", "pays_at_half_target": ""}])
    decision(tmp_path, "lab_2026-11-25", "TLT", at("2026-11-24"), card_side="CALL", decision="INVALID", decision_reason="target reached before entry")
    exits = triage_exits.build(tmp_path, merged_folder=folder, session="2026-11-25", bars=store({}))
    assert [(e["ticker"], e["exit_rule"]) for e in exits] == [("TLT", "DEEP_DIVE_INVALID")]


def test_the_file_keeps_its_first_columns_and_adds_the_evidence_last(tmp_path):
    out = triage_exits.write([], tmp_path, "2026-11-25")
    header = out.read_text(encoding="utf-8").strip().split(",")
    assert header[:10] == ["ticker", "card_side", "decision", "exit_rule", "decision_reason", "gaps", "source_folder", "source_file",
                           "written_local", "artifact_url"] and header[10:] == ["evidence"]
