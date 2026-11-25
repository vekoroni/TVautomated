"""Lane B: every ticker points to the latest macro (ACK 25 Nov 2026, design LANEB_LATEST_MACRO_DESIGN_20261125.md).

Business rules:
- M1: after a board build, one live macro row exists for every name in play: every name on the current hand-off and
  every live card, whichever session's folder the card was written in. The row carries the newest board build's
  reading and its build time, and says when the reading changed from the previous build.
- M1: a card whose ticker has no sector link reads NO_READ. Missing is never neutral.
- M2: a card in flight shows the board's reading and build time on its ticket, and is flagged when the reading differs
  from the one at the card's own session. The flag is a label: the order of the tickets does not change.
- M3: a prefill already on disk is re-stamped from the newest macro context: only the macro columns change; every
  other value, every row and the row order are kept; the build it now carries is recorded.
- M5: a reader whose copy is older than the newest board build is named as behind.

Legacy behaviour replaced: prefills kept the macro of the moment the packs were built; cards in flight read only a
chat-written macro_state.json (last written 22 Nov for the 23 Nov session, so every card read NOT_ASSESSED on 25 Nov).

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_macro_live.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_ml
Isolated: temporary folders only; no price store, no provider, no network.
"""
from __future__ import annotations

import csv
import json
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2]))
import macro_live  # noqa: E402
import ticket_ready  # noqa: E402
import triage_from_lab  # noqa: E402

TODAY = date(2026, 11, 25)
SESSION = "2026-11-25"
CFG = {"min_link_corr": 0.4, "corr_window_sessions": 60}


def etf(stance, packet, level):
    label = {"LEAN_IN": "INFLOW", "AVOID": "OUTFLOW", "NEUTRAL": "NONE"}[stance]
    return {"stance_measured": stance, "stance_measured_source": "MEASURED", "stance_packet": packet,
            "stance_packet_source": "LLM_PACKET", "stance_agreement": "AGREE",
            "relative_performance": {"label": label, "text": f"rel {label}", "relative_pp": {"5": 1.0}},
            "volume_ratio": 1.0, "record": "NO_CLEAR_RECORD", "reasons_for": [], "reasons_against": [], "echo_note": "",
            "live_scenarios": [], "decision_scenarios": [], "kill_level": {"name": "sma50", "level": level}, "missing_reason": None}


def intel(built, xlk="AVOID"):
    return {"meta": {"version": "etf_intelligence_v1", "as_of_session": "2026-11-24", "build_kind": "INTRADAY",
                     "built_at_utc": built, "next_session": SESSION},
            "events_next_close": [],
            "etfs": {"XLK": etf(xlk, xlk, 171.47), "XLE": etf("LEAN_IN", "LEAN_IN", 90.0)}}


def links(pairs, end):
    return {t: {"corr": 0.8, "beta": 1.0, "n": 60} if e else {"corr": None, "beta": None, "n": 0} for t, e in pairs.items()}


def card(ticker, side="CALL", session="2026-11-20", **over):
    letter = side[0]
    base = {"ledger_id": f"{session}_{ticker}_{side}", "ticker": ticker, "card_side": side, "decision": "WATCH",
            "final_action": "TRADE_ON_TRIGGER", "contract": f"{ticker}261218{letter}00025000", "entry_type": "price in the zone",
            "limit": 2.24, "max_pay": 2.3, "size": 1, "stop": 23.29, "time_stop": "2026-12-10",
            "one_contract_exit": {"target_option_price": 2.8}, "order_placed": "", "fill": None, "artifact_url": ""}
    base.update(over)
    return base


def tree(tmp_path, *, today_rows, old_cards=(), old_context=()):
    """A hand-off root: today's hand-off (ticker, side, sector ETF) and an earlier session's folder with live cards."""
    root = tmp_path / "handoff"
    today = root / f"lab_{SESSION}"
    today.mkdir(parents=True)
    with (today / "handoff.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["lb_order", "lb_batch", "lb_ledger_id", "ticker", "sector_etf", "direction", "contract_symbol", "lab_rank"])
        for i, (ticker, side, sector) in enumerate(today_rows, 1):
            writer.writerow([i, 1, f"{SESSION}_{ticker}_{side}", ticker, sector or "", side, f"{ticker}261218{side[0]}00025000", i])
    old = root / "lab_2026-11-20"
    (old / "decisions").mkdir(parents=True)
    for c in old_cards:
        (old / "decisions" / f"{c['ticker']}.json").write_text(json.dumps(c), encoding="utf-8")
    with (old / "handoff.csv").open("w", newline="", encoding="utf-8") as handle:      # the card's own session knew its sector
        writer = csv.writer(handle)
        writer.writerow(["lb_ledger_id", "ticker", "sector_etf", "direction"])
        for c in old_cards:
            writer.writerow([c["ledger_id"], c["ticker"], "" if c["ticker"] in ("ORPHAN", "SAME") else "XLK", c["card_side"]])
    if old_context:
        with (old / "triage_macro_context_2026-11-20.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["ledger_id", "ticker", "side", "money_tag"])
            writer.writerows(old_context)
    return root


def by_name(rows):
    return {(r["ticker"], r["side"]): r for r in rows}


# ---------------------------------------------------------------- M1: one live row for every name in play
def test_a_card_in_flight_from_an_earlier_session_carries_the_newest_builds_reading(tmp_path):
    root = tree(tmp_path, today_rows=[("NEW", "CALL", "XLE"), ("OLD", "PUT", "XLK")], old_cards=[card("OLD", "CALL")])

    rows, meta = macro_live.build(root, intel("2026-11-25T15:07:37+00:00"), links=links, cfg=CFG, today=TODAY)

    live = by_name(rows)
    assert ("NEW", "CALL") in live and ("OLD", "PUT") in live              # every hand-off name
    in_flight = live[("OLD", "CALL")]                                      # the card's own side, though the hand-off has the put
    assert in_flight["name_source"] == "CARD" and in_flight["card_folder"] == "lab_2026-11-20"
    assert in_flight["sector_etf"] == "XLK"
    assert in_flight["money_tag"] == "AGAINST"                             # a call against a sector the board says to avoid
    assert in_flight["board_built_at_utc"] == "2026-11-25T15:07:37+00:00"
    assert meta["board"]["built_at_utc"] == "2026-11-25T15:07:37+00:00" and meta["cards_in_flight"] == 1


def test_a_name_on_the_hand_off_that_is_also_a_live_card_is_one_row_marked_both(tmp_path):
    root = tree(tmp_path, today_rows=[("OLD", "CALL", "XLK")], old_cards=[card("OLD", "CALL")])

    rows, _ = macro_live.build(root, intel("2026-11-25T15:07:37+00:00"), links=links, cfg=CFG, today=TODAY)

    assert [(r["ticker"], r["side"], r["name_source"]) for r in rows] == [("OLD", "CALL", "HANDOFF+CARD")]


def test_two_legs_of_one_card_on_the_same_side_are_one_card_row_not_a_hand_off_row(tmp_path):
    two = card("TWO", "CALL", branches=[{"side": "CALL", "contract": "TWO 261218C00025000", "max_pay": 1.0},
                                        {"side": "CALL", "contract": "TWO 270115C00030000", "max_pay": 1.2}])
    root = tree(tmp_path, today_rows=[("NEW", "CALL", "XLE")], old_cards=[two])

    rows, _ = macro_live.build(root, intel("2026-11-25T15:07:37+00:00"), links=links, cfg=CFG, today=TODAY)

    assert [(r["ticker"], r["name_source"]) for r in rows if r["ticker"] == "TWO"] == [("TWO", "CARD")]


def test_a_card_with_no_sector_link_reads_no_read_never_neutral(tmp_path):
    root = tree(tmp_path, today_rows=[("NEW", "CALL", "XLE")], old_cards=[card("ORPHAN", "CALL")])

    rows, _ = macro_live.build(root, intel("2026-11-25T15:07:37+00:00"), links=links, cfg=CFG, today=TODAY)

    orphan = by_name(rows)[("ORPHAN", "CALL")]
    assert orphan["sector_etf"] == "MISSING" and orphan["money_tag"] == "NO_READ"


def test_a_reading_that_changed_from_the_previous_build_says_so_and_keeps_the_old_one(tmp_path):
    root = tree(tmp_path, today_rows=[("NEW", "CALL", "XLE")], old_cards=[card("OLD", "CALL")])
    first, _ = macro_live.build(root, intel("2026-11-24T23:17:13+00:00", xlk="AVOID"), links=links, cfg=CFG, today=TODAY)

    second, meta = macro_live.build(root, intel("2026-11-25T15:07:37+00:00", xlk="LEAN_IN"), links=links, cfg=CFG, today=TODAY,
                                    previous=first)

    old, new = by_name(second)[("OLD", "CALL")], by_name(second)[("NEW", "CALL")]
    assert by_name(first)[("OLD", "CALL")]["changed_since_previous_build"] == "FIRST_BUILD"
    assert old["money_tag"] == "WITH" and old["previous_money_tag"] == "AGAINST"
    assert old["changed_since_previous_build"] == "YES" and old["previous_board_built_at_utc"] == "2026-11-24T23:17:13+00:00"
    assert new["changed_since_previous_build"] == "NO"
    assert meta["changed_money_tag"] == 1


def test_running_the_same_build_twice_does_not_lose_what_changed(tmp_path):
    root = tree(tmp_path, today_rows=[("NEW", "CALL", "XLE")], old_cards=[card("OLD", "CALL")])
    first, _ = macro_live.build(root, intel("2026-11-24T23:17:13+00:00", xlk="AVOID"), links=links, cfg=CFG, today=TODAY)
    second, _ = macro_live.build(root, intel("2026-11-25T15:07:37+00:00", xlk="LEAN_IN"), links=links, cfg=CFG, today=TODAY, previous=first)

    again, _ = macro_live.build(root, intel("2026-11-25T15:07:37+00:00", xlk="LEAN_IN"), links=links, cfg=CFG, today=TODAY, previous=second)

    old = by_name(again)[("OLD", "CALL")]
    assert old["changed_since_previous_build"] == "YES" and old["previous_money_tag"] == "AGAINST"


def test_the_live_file_is_written_and_read_back_by_ticker_and_side(tmp_path):
    root = tree(tmp_path, today_rows=[("NEW", "CALL", "XLE")], old_cards=[card("OLD", "CALL")])
    rows, meta = macro_live.build(root, intel("2026-11-25T15:07:37+00:00"), links=links, cfg=CFG, today=TODAY)

    macro_live.write(rows, meta, tmp_path)
    live, read_meta = macro_live.load(tmp_path)

    assert live[("OLD", "CALL")]["money_tag"] == "AGAINST" and read_meta["board"]["built_at_utc"] == "2026-11-25T15:07:37+00:00"
    assert "never changes" in read_meta["authority"]


# ---------------------------------------------------------------- M2: the ticket of a card in flight
def test_a_ticket_shows_the_boards_reading_and_is_flagged_when_it_differs_from_the_cards_session(tmp_path):
    root = tree(tmp_path, today_rows=[("NEW", "CALL", "XLE")], old_cards=[card("OLD", "CALL"), card("SAME", "CALL")],
                old_context=[("2026-11-20_OLD_CALL", "OLD", "CALL", "WITH"), ("2026-11-20_SAME_CALL", "SAME", "CALL", "NO_READ")])
    rows, _ = macro_live.build(root, intel("2026-11-25T15:07:37+00:00"), links=links, cfg=CFG, today=TODAY)

    tickets = {t["ticker"]: t for t in ticket_ready.build_tickets(root, TODAY, macro_state=None, macro_live=by_name(rows))}

    assert tickets["OLD"]["board_money_tag"] == "AGAINST" and tickets["OLD"]["board_built_at_utc"] == "2026-11-25T15:07:37+00:00"
    assert tickets["OLD"]["card_session_money_tag"] == "WITH" and "MACRO_CHANGED_SINCE_CARD" in tickets["OLD"]["flags"]
    assert "171.47" in tickets["OLD"]["board_kill_line"]
    assert "MACRO_CHANGED_SINCE_CARD" not in tickets["SAME"]["flags"]      # SAME has no sector today: NO_READ then and now


def test_the_macro_label_never_reorders_the_tickets(tmp_path):
    root = tree(tmp_path, today_rows=[("NEW", "CALL", "XLE")], old_cards=[card("AAA", "CALL"), card("ZZZ", "CALL")],
                old_context=[("2026-11-20_ZZZ_CALL", "ZZZ", "CALL", "WITH")])
    rows, _ = macro_live.build(root, intel("2026-11-25T15:07:37+00:00"), links=links, cfg=CFG, today=TODAY)

    without = [t["ticker"] for t in ticket_ready.build_tickets(root, TODAY, macro_state=None)]
    with_live = [t["ticker"] for t in ticket_ready.build_tickets(root, TODAY, macro_state=None, macro_live=by_name(rows))]

    assert with_live == without


def test_a_ticket_says_so_when_the_live_file_is_not_built_or_has_no_row_for_it(tmp_path):
    root = tree(tmp_path, today_rows=[("NEW", "CALL", "XLE")], old_cards=[card("OLD", "CALL")])

    not_built = ticket_ready.build_tickets(root, TODAY, macro_state=None)[0]
    no_row = ticket_ready.build_tickets(root, TODAY, macro_state=None, macro_live={})[0]

    assert not_built["board_money_tag"] == "NOT_BUILT" and no_row["board_money_tag"] == "NOT_IN_LIVE_FILE"


def test_the_ticket_page_prints_the_board_line_with_its_build_time(tmp_path):
    root = tree(tmp_path, today_rows=[("NEW", "CALL", "XLE")], old_cards=[card("OLD", "CALL")])
    rows, _ = macro_live.build(root, intel("2026-11-25T15:07:37+00:00"), links=links, cfg=CFG, today=TODAY)
    tickets = ticket_ready.build_tickets(root, TODAY, macro_state=None, macro_live=by_name(rows))

    page, _ = ticket_ready.write_list(tickets, tmp_path / "out", SESSION, None, TODAY)

    text = page.read_text(encoding="utf-8")
    assert "Board macro (build 2026-11-25T15:07:37+00:00): AGAINST" in text


# ---------------------------------------------------------------- M3: prefills are re-stamped, not rebuilt
def test_a_prefill_restamp_changes_only_the_macro_columns_and_records_the_build(tmp_path):
    folder = tmp_path / f"lab_{SESSION}"
    folder.mkdir()
    header = ["ticker", "ledger_id", "money_tag", "macro_kill_switch", "trigger", "ta_state"]
    before = [["BBB", "L2", "WITH", "old kill B", "above 10", "TRADEABLE_WITHIN_20"],
              ["AAA", "L1", "MIXED", "old kill A", "below 5", "WAITING_FOR_TRIGGER"],
              ["CCC", "L3", "WITH", "old kill C", "above 7", "TRADEABLE_LONGER"]]
    prefill = folder / f"triage_prefill_q1_{SESSION}.csv"
    with prefill.open("w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows([header] + before)
    with (folder / f"triage_macro_context_{SESSION}.csv").open("w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows([["ledger_id", "money_tag", "macro_sector_agreement", "macro_scenario_ids", "macro_kill_switch", "sector_check"],
                                      ["L1", "AGAINST", "agree", "none", "new kill A", "check A"],
                                      ["L2", "WITH", "agree", "none", "new kill B", "check B"]])
    (folder / f"triage_macro_context_{SESSION}.json").write_text(json.dumps({"board": {"built_at_utc": "2026-11-25T15:07:37+00:00"}}), encoding="utf-8")

    result = triage_from_lab.restamp_macro(folder, SESSION)

    with prefill.open(newline="", encoding="utf-8") as handle:
        after = list(csv.reader(handle))
    assert after[0] == header                                                        # no column added or moved
    assert [r[0] for r in after[1:]] == ["BBB", "AAA", "CCC"]                        # every row, same order
    assert after[2] == ["AAA", "L1", "AGAINST", "new kill A", "below 5", "WAITING_FOR_TRIGGER"]
    assert after[3] == before[2]                                                     # no context row: left as it was, and counted
    stamp = json.loads((folder / f"prefill_macro_stamp_{SESSION}.json").read_text(encoding="utf-8"))
    assert stamp["board_built_at_utc"] == "2026-11-25T15:07:37+00:00"
    assert result["files"][prefill.name] == {"rows": 3, "rows_changed": 2, "money_tag_changed": 1, "rows_without_context": 1}


def test_a_restamp_with_no_macro_context_changes_nothing_and_says_why(tmp_path):
    folder = tmp_path / f"lab_{SESSION}"
    folder.mkdir()
    prefill = folder / f"triage_prefill_b1_{SESSION}.csv"
    prefill.write_text("ticker,ledger_id,money_tag\nAAA,L1,WITH\n", encoding="utf-8")

    result = triage_from_lab.restamp_macro(folder, SESSION)

    assert prefill.read_text(encoding="utf-8") == "ticker,ledger_id,money_tag\nAAA,L1,WITH\n"
    assert result["skipped"].startswith("no macro context")


# ---------------------------------------------------------------- M5: a stale copy is named
def test_a_reader_older_than_the_newest_board_build_is_named_as_behind():
    behind = macro_live.behind("2026-11-25T15:07:37+00:00", {
        "macro context": "2026-11-25T15:07:37+00:00", "live macro file": "2026-11-25T14:59:17+00:00",
        "prefills": "2026-11-24T23:17:13+00:00", "ticket list": None})

    assert behind == ["live macro file (build 2026-11-25T14:59:17+00:00)", "prefills (build 2026-11-24T23:17:13+00:00)"]


def test_a_macro_packet_newer_than_the_board_puts_the_board_itself_behind():
    behind = macro_live.behind("2026-11-25T15:07:37+00:00", {}, macro_inputs_written_utc="2026-11-25T15:30:00+00:00")

    assert behind == ["board (macro inputs written 2026-11-25T15:30:00+00:00)"]
