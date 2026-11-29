#!/usr/bin/env python3
"""Does a deep-dive card carry the blocks the launcher asks for? (card_blocks_v1, 25 Nov 2026)

AVS-ARCH-LB-001 section 8 (ACK 25 Nov 2026). From 25 Nov the deep-dive launcher asks every card's decision file for five
blocks: the macro it was built on (L7), the risk block (L10), the walls (L16), the trigger age (L3) and the herd block
(L17). They were prompt lines only. This says, per card, which block or part is missing, so a card that left one out is
visible on the ticket list instead of silent.

    COMPLETE      every part of every block has a value
    INCOMPLETE    a block or a part is missing, empty, or written "unfilled: <why>" (named as "(unfilled)")
    BEFORE_RULE   the card is in a hand-off folder earlier than required_from_session and carries none of the blocks

The blocks, their parts and the start session live in config\\card_blocks_v1.json. A label only: it never blocks, drops,
re-orders or flags a ticket for action, and it does not judge whether a number on the card is right.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

VERSION = "card_blocks_v1"
CONFIG_NAME = "card_blocks_v1.json"
FOLDER_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_RULES: dict = {}


def load_rules(path: Path | None = None) -> dict:
    if path is None:
        if _RULES:
            return _RULES
        here = Path(__file__).resolve()
        path = next((p / "config" / CONFIG_NAME for p in here.parents if (p / "config" / CONFIG_NAME).exists()), None)
        if path is None:
            raise FileNotFoundError(f"config\\{CONFIG_NAME} not found above {here.parent}")
        _RULES.update(json.loads(path.read_text(encoding="utf-8-sig")))
        return _RULES
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _empty(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or (isinstance(value, (list, dict)) and not value)


def _unfilled(value) -> bool:
    return isinstance(value, str) and value.strip().lower().startswith("unfilled")


def check(card: dict, folder_name: str, rules: dict | None = None) -> dict:
    """{"card_blocks_state": COMPLETE | INCOMPLETE | BEFORE_RULE, "card_blocks_missing": "risk.worst; herd"}."""
    rules = rules or load_rules()
    blocks: dict = rules["blocks"]
    carried = [name for name in blocks if not _empty(card.get(name))]
    found = FOLDER_DATE.search(str(folder_name or ""))
    under_rule = bool(found) and found.group(1) >= str(rules["required_from_session"])
    if not carried and not under_rule:
        return {"card_blocks_state": "BEFORE_RULE", "card_blocks_missing": ""}
    missing: list[str] = []
    folder_day = found.group(1) if found else ""
    for name, parts in blocks.items():
        block = card.get(name)
        # A block added later has its own start date (ACK 28 Nov 2026): before it, the block is checked only if carried.
        block_from = str((rules.get("block_required_from") or {}).get(name) or "")
        if block_from and _empty(block) and not (folder_day and folder_day >= block_from):
            continue
        if _empty(block):
            missing.append(name)
        elif _unfilled(block):
            missing.append(f"{name} (unfilled)")
        elif isinstance(block, dict):
            for part in parts:
                if part not in block or _empty(block.get(part)):
                    missing.append(f"{name}.{part}")
                elif _unfilled(block.get(part)):
                    missing.append(f"{name}.{part} (unfilled)")
    return {"card_blocks_state": "INCOMPLETE" if missing else "COMPLETE", "card_blocks_missing": "; ".join(missing)}
