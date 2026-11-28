"""The card's two trade plans are a checked block from their own start date (ACK 28 Nov 2026, D1 and D2).

Business rules:
- From the session the deep-dive launcher asks for them, every card carries a "strategies" block: the plan for the
  selected contract and the plan for the OTM or ATM alternative. A card that leaves either out is named INCOMPLETE on
  the ticket list (a label; it never blocks, drops or re-orders a card).
- A block added later has its own start date, so a card written before the launcher asked for it is never marked
  incomplete for lacking it.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_card_strategy_block.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_sb
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import card_blocks  # noqa: E402

LIVE = card_blocks.load_rules()
PARTS = ("selected_contract", "selected_crush_test", "selected_entry", "selected_exit",
         "alternative_contract", "alternative_crush_test", "alternative_entry", "alternative_exit")
RULES = {"version": "test", "required_from_session": "2026-11-27", "block_required_from": {"strategies": "2026-12-01"},
         "blocks": {"risk": ["at"], "strategies": list(PARTS)}}
BASE = {"risk": {"at": 1}}
PLANS = {"strategies": {part: "written" for part in PARTS}}


def test_the_live_rules_carry_the_strategies_block_with_its_own_start_date():
    assert tuple(LIVE["blocks"]["strategies"]) == PARTS
    assert LIVE["block_required_from"]["strategies"] > LIVE["required_from_session"]


def test_a_card_written_before_the_strategies_date_is_not_incomplete_for_lacking_them():
    assert card_blocks.check(dict(BASE), "lab_2026-11-27", RULES) == {"card_blocks_state": "COMPLETE", "card_blocks_missing": ""}


def test_from_its_date_a_card_without_the_plans_is_incomplete_and_names_them():
    out = card_blocks.check(dict(BASE), "lab_2026-12-01", RULES)
    assert out["card_blocks_state"] == "INCOMPLETE" and out["card_blocks_missing"] == "strategies"


def test_a_card_with_both_plans_is_complete_and_a_missing_part_is_named():
    assert card_blocks.check({**BASE, **PLANS}, "lab_2026-12-01", RULES)["card_blocks_state"] == "COMPLETE"
    partial = {**BASE, "strategies": {**PLANS["strategies"], "alternative_exit": ""}}
    assert card_blocks.check(partial, "lab_2026-12-01", RULES)["card_blocks_missing"] == "strategies.alternative_exit"


def test_an_early_card_that_already_carries_the_plans_is_checked_in_full():
    partial = {**BASE, "strategies": {"selected_contract": "ABC"}}
    out = card_blocks.check(partial, "lab_2026-11-28", RULES)
    assert out["card_blocks_state"] == "INCOMPLETE" and "strategies.alternative_contract" in out["card_blocks_missing"]


def test_the_card_carries_a_reads_block_from_its_own_date_and_none_fired_is_a_value():
    assert tuple(LIVE["blocks"]["reads"]) == ("state", "answer")
    assert LIVE["block_required_from"]["reads"] > LIVE["required_from_session"]
    rules = {**RULES, "block_required_from": {**RULES["block_required_from"], "reads": "2026-12-01"},
             "blocks": {**RULES["blocks"], "reads": ["state", "answer"]}}
    none_fired = {**BASE, **PLANS, "reads": {"state": "NONE_FIRED", "answer": "n/a"}}
    assert card_blocks.check(none_fired, "lab_2026-12-01", rules)["card_blocks_state"] == "COMPLETE"
    unanswered = {**BASE, **PLANS, "reads": {"state": "R1_PINNED_PRICE PARTIAL", "answer": ""}}
    assert card_blocks.check(unanswered, "lab_2026-12-01", rules)["card_blocks_missing"] == "reads.answer"
