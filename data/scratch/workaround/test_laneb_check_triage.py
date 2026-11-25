"""Lane B Fix B, B4 (check_triage.py): triage uses the Lab's target and contract, and the 11 Nov liquidity tiers.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_check_triage.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_ct
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_triage  # noqa: E402

SESSION = "2026-11-12"
HANDOFF = [
    # ticker, batch, direction, target, first profit, contract
    ("AAA", "1", "CALL", "107.9199", "103.674", "AAA270115C00090000"),
    ("CPNG", "1", "PUT", "10.9258", "10.9258", "CPNG270219P00017000"),
    ("CCC", "3", "CALL", "50", "48", "CCC270115C00045000"),
]
LEGACY_COLS = ["deep_mine_rank", "ticker", "ledger_id", "side", "trigger", "kill", "trade_contract", "contract_quote", "contract_spread_pct",
               "half_target", "level", "pays_at_half_target", "earnings_tastytrade", "cluster", "main_challenge", "rank_reason",
               "decision", "decision_reason", "contract_taken", "entry_type", "entry_premium"]


def write(path: Path, cols, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as h:
        w = csv.DictWriter(h, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})


def lab_handoff(tmp_path) -> Path:
    folder = tmp_path / "lab_2026-11-12"
    write(folder / "handoff.csv", ["lb_order", "lb_batch", "lb_ledger_id", "ticker", "direction", "anticipated_level", "anticipated_level_q50",
                                   "contract_symbol", "earnings_date"],
          [{"lb_order": str(i + 1), "lb_batch": b, "lb_ledger_id": f"{SESSION}_{t}_{d}", "ticker": t, "direction": d, "anticipated_level": tg,
            "anticipated_level_q50": fp, "contract_symbol": c} for i, (t, b, d, tg, fp, c) in enumerate(HANDOFF)])
    return folder


def legacy_row(rank, ticker, side, contract, quote, half, level):
    return {"deep_mine_rank": str(rank), "ticker": ticker, "ledger_id": f"{SESSION}_{ticker}_{side}", "side": side, "trigger": "1", "kill": "1",
            "trade_contract": contract, "contract_quote": quote, "half_target": half, "level": level, "pays_at_half_target": "yes",
            "cluster": "x", "main_challenge": "x", "rank_reason": "x"}


def run(tmp_path, capsys, triage_rows, batch=1, cols=LEGACY_COLS, extra=()):
    folder = lab_handoff(tmp_path)
    tri = tmp_path / "triage"
    write(tri / f"batch{batch}_triage_{SESSION}.csv", cols, triage_rows)
    code = check_triage.main(["--folder", str(folder), "--triage-folder", str(tri), "--session", SESSION, "--context", str(tmp_path / "none.json"), *extra])
    return code, capsys.readouterr().out


def test_row_that_uses_the_lab_contract_target_and_first_profit_passes(tmp_path, capsys):
    _, out = run(tmp_path, capsys, [legacy_row(1, "AAA", "CALL", "AAA270115C00090000", "3.80/4.00 OI 817", "103.674", "107.9199")])
    assert "AAA:" not in out.split("## Notes")[0], "a matching row raises no line"


def test_triage_contract_that_is_not_the_lab_contract_is_a_warning(tmp_path, capsys):
    _, out = run(tmp_path, capsys, [legacy_row(1, "CPNG", "PUT", "CPNG270319P00018000", "2.69/2.95 OI 161", "10.9258", "10.9258")])
    assert "CPNG: trade_contract CPNG270319P00018000 is not the Lab contract CPNG270219P00017000" in out
    fail_part = out.split("## WARN")[0]
    assert "is not the Lab contract" not in fail_part, "a contract that is not the Lab's is a WARN, never a FAIL"


def test_triage_half_target_that_is_not_the_lab_first_profit_is_a_warning(tmp_path, capsys):
    _, out = run(tmp_path, capsys, [legacy_row(1, "CPNG", "PUT", "CPNG270219P00017000", "1.86/2.23 OI 161", "13.4579", "10.9258")])
    assert "CPNG: triage first profit 13.4579 is not the Lab first profit (anticipated_level_q50) 10.9258" in out
    assert "CPNG: triage target" not in out, "the target itself matches"


def test_spread_rule_is_the_11_nov_tiers_and_the_25_percent_rule_is_gone(tmp_path, capsys):
    _, out = run(tmp_path, capsys, [legacy_row(1, "AAA", "CALL", "AAA270115C00090000", "3.50/4.00 OI 817", "103.674", "107.9199"),
                                    legacy_row(2, "CPNG", "PUT", "CPNG270219P00017000", "1.86/2.23 OI 6", "10.9258", "10.9258")])
    assert "AAA: live liquidity tier B" in out
    assert "CPNG: live liquidity tier C" in out and "OI_6_UNDER_100" in out
    assert "25%" not in out and "25 %" not in out


def test_any_batch_is_checked_not_only_batch_one(tmp_path, capsys):
    _, out = run(tmp_path, capsys, [legacy_row(1, "CCC", "CALL", "CCC270115C00040000", "3.80/4.00 OI 817", "48", "50")], batch=3)
    assert "batch 3" in out and "CCC: trade_contract CCC270115C00040000 is not the Lab contract CCC270115C00045000" in out


def test_triage_built_from_the_old_hand_off_gets_a_note_on_batch_membership_not_a_fail(tmp_path, capsys):
    code, out = run(tmp_path, capsys, [legacy_row(1, "AAA", "CALL", "AAA270115C00090000", "3.80/4.00 OI 817", "103.674", "107.9199")])
    head = out.split("## Notes")[0]
    assert "missing from the triage" not in head
    assert "built from the old hand-off" in out


def test_triage_built_from_the_lab_hand_off_must_carry_every_name_of_its_batch(tmp_path, capsys):
    cols = LEGACY_COLS + ["lab_revision"]
    row = legacy_row(1, "AAA", "CALL", "AAA270115C00090000", "3.80/4.00 OI 817", "103.674", "107.9199")
    row["lab_revision"] = "a" * 32
    code, out = run(tmp_path, capsys, [row], cols=cols)
    assert code == 1 and "hand-off batch-1 names missing from the triage: CPNG" in out


def test_a_name_the_lab_hand_off_does_not_carry_is_named(tmp_path, capsys):
    _, out = run(tmp_path, capsys, [legacy_row(1, "ZZZ", "CALL", "ZZZ270115C00090000", "3.80/4.00 OI 817", "1", "2")])
    assert "ZZZ" in out and "not in the Lab hand-off" in out


def test_a_later_batch_may_continue_the_rank_count_but_gaps_still_fail(tmp_path, capsys):
    _, out = run(tmp_path, capsys, [legacy_row(61, "CCC", "CALL", "CCC270115C00045000", "3.80/4.00 OI 817", "48", "50")], batch=3)
    assert "deep_mine_rank is not" not in out
    _, out = run(tmp_path, capsys, [legacy_row(1, "AAA", "CALL", "AAA270115C00090000", "3.80/4.00 OI 817", "103.674", "107.9199"),
                                    legacy_row(3, "CPNG", "PUT", "CPNG270219P00017000", "1.86/2.23 OI 161", "10.9258", "10.9258")])
    assert "deep_mine_rank is not 1..2 without gaps or duplicates" in out


def test_batch_one_prompts_saved_with_the_b1_suffix_are_found_not_a_missing_fail(tmp_path, capsys):
    # 19 Nov 2026: the batch-1 triage chat saved deep_dive_prompts_<session>_b1.md, and the check failed it as missing.
    (tmp_path / "triage").mkdir()
    (tmp_path / "triage" / f"deep_dive_prompts_{SESSION}_b1.md").write_text("# 1 AAA\n", encoding="utf-8")
    _, out = run(tmp_path, capsys, [legacy_row(1, "AAA", "CALL", "AAA270115C00090000", "3.80/4.00 OI 817", "103.674", "107.9199")])
    assert "is missing: the deep dives have no prompts" not in out


def test_batch_one_prefers_the_unsuffixed_prompts_file_when_both_exist(tmp_path):
    plain, b1 = tmp_path / f"deep_dive_prompts_{SESSION}.md", tmp_path / f"deep_dive_prompts_{SESSION}_b1.md"
    b1.write_text("x", encoding="utf-8")
    assert check_triage.prompts_file(tmp_path, SESSION, 1) == b1
    plain.write_text("x", encoding="utf-8")
    assert check_triage.prompts_file(tmp_path, SESSION, 1) == plain
    assert check_triage.prompts_file(tmp_path, SESSION, 2).name == f"deep_dive_prompts_{SESSION}_b2.md"


def test_a_ticker_with_a_dot_is_matched_to_its_option_symbol_without_the_dot(tmp_path, capsys):
    # 22 Nov 2026: BF.B with contract BFB261218C00030000 was a FAIL ("underlying BFB is not the ticker"). Option symbols never carry the dot.
    _, out = run(tmp_path, capsys, [legacy_row(1, "BF.B", "CALL", "BFB261218C00030000", "1.20/1.40 OI 1607", "31", "32")])
    assert "is not the ticker" not in out


def test_a_contract_on_another_underlying_is_still_a_fail(tmp_path, capsys):
    _, out = run(tmp_path, capsys, [legacy_row(1, "AAA", "CALL", "CCC270115C00045000", "3.80/4.00 OI 817", "103.674", "107.9199")])
    assert "AAA: contract underlying CCC is not the ticker" in out.split("## WARN")[0]


import pandas as pd  # noqa: E402

ct = check_triage


# ---------------------------------------------------------------- the Lab's research watchlist on a triage file (ACK 25 Nov 2026, design W4)
# Advisory only: the watchlist is the Lab's label. A triage that changes or drops it gets a WARN, never a FAIL.

def _watchlist_handoff():
    auth = "RESEARCH_PREPARATION_ONLY_NO_ENTRY_PERMISSION"
    return pd.DataFrame([
        {"ticker": "AAA", "convexity_research_candidate": "True", "convexity_watchlist_group": "waiting", "convexity_comparison_state": "COMPLETE",
         "convexity_restrictions_json": "[]", "convexity_handoff_authority": auth, "convexity_screen_status": "MEMBER",
         "convexity_screening_reasons_json": '["RESEARCH_SCREEN_PASSED"]'},
        {"ticker": "BBB", "convexity_research_candidate": "False", "convexity_watchlist_group": "", "convexity_comparison_state": "UNVERIFIED_BASELINE",
         "convexity_restrictions_json": "[]", "convexity_handoff_authority": auth, "convexity_screen_status": "EXCLUDED_UNVERIFIED_COMPARISON",
         "convexity_screening_reasons_json": '["SAVED_BASELINE_NOT_REPRODUCED"]'},
        {"ticker": "CCC", "convexity_research_candidate": "True", "convexity_watchlist_group": "review_only", "convexity_comparison_state": "COMPLETE",
         "convexity_restrictions_json": "[]", "convexity_handoff_authority": auth, "convexity_screen_status": "MEMBER",
         "convexity_screening_reasons_json": '["RESEARCH_SCREEN_PASSED"]'}])


def test_a_triage_that_keeps_the_labs_watchlist_label_gets_a_count_and_no_warning():
    T = pd.DataFrame([{"ticker": "AAA", "watchlist_state": "MEMBER", "watchlist_group": "waiting", "watchlist_screen_status": "MEMBER"},
                      {"ticker": "BBB", "watchlist_state": "NOT_MEMBER", "watchlist_group": "", "watchlist_screen_status": "EXCLUDED_UNVERIFIED_COMPARISON"}])
    warns, notes = [], []
    ct.check_watchlist(T, _watchlist_handoff(), "batch 1", warns, notes)
    assert warns == []
    assert any("1 of 2 rows are Lab watchlist members" in n and "1 payoff unconfirmed" in n for n in notes)


def test_a_triage_that_changes_a_members_watchlist_label_is_warned_with_the_labs_value():
    T = pd.DataFrame([{"ticker": "AAA", "watchlist_state": "MEMBER", "watchlist_group": "entry_ready", "watchlist_screen_status": "MEMBER"},
                      {"ticker": "BBB", "watchlist_state": "MEMBER", "watchlist_group": "waiting", "watchlist_screen_status": "MEMBER"}])
    warns, notes = [], []
    ct.check_watchlist(T, _watchlist_handoff(), "batch 1", warns, notes)
    assert any(w.startswith("AAA watchlist:") and "watchlist_group entry_ready vs Lab waiting" in w for w in warns)
    assert any(w.startswith("BBB watchlist:") and "watchlist_state MEMBER vs Lab NOT_MEMBER" in w for w in warns)


def test_a_triage_without_the_watchlist_columns_is_told_which_members_it_holds():
    T = pd.DataFrame([{"ticker": "AAA"}, {"ticker": "BBB"}])
    warns, notes = [], []
    ct.check_watchlist(T, _watchlist_handoff(), "batch 1", warns, notes)
    assert any("has no watchlist_ columns" in w and "AAA" in w for w in warns)


def test_a_hand_off_without_the_watchlist_is_noted_and_nothing_is_checked():
    T = pd.DataFrame([{"ticker": "AAA", "watchlist_state": "MEMBER"}])
    warns, notes = [], []
    ct.check_watchlist(T, pd.DataFrame([{"ticker": "AAA"}]), "batch 1", warns, notes)
    assert warns == [] and any("NOT_PUBLISHED" in n for n in notes)


# ---------------------------------------------------------------- triage files of the triage queue (ACK 25 Nov 2026)
# Enhancements\LANEB_TRIAGE_QUEUE_DESIGN_20261125.md Q4. A queue batch is checked against the queue, not against a Lab batch.

QS = "2026-11-25"


def _queue_folder(tmp_path):
    folder = tmp_path / f"lab_{QS}"
    folder.mkdir()
    write(folder / f"triage_queue_{QS}.csv", ["queue_order", "queue_section", "queue_batch", "queue_triage", "ticker", "ledger_id"],
          [{"queue_order": "1", "queue_section": "TRADEABLE", "queue_batch": "1", "queue_triage": "FULL", "ticker": "AAA", "ledger_id": f"{QS}_AAA_CALL"},
           {"queue_order": "2", "queue_section": "WAITING", "queue_batch": "2", "queue_triage": "TRIGGER_WATCH", "ticker": "WWW", "ledger_id": f"{QS}_WWW_PUT"},
           {"queue_order": "3", "queue_section": "WAITING", "queue_batch": "2", "queue_triage": "TRIGGER_WATCH", "ticker": "VVV", "ledger_id": f"{QS}_VVV_PUT"},
           {"queue_order": "", "queue_section": "NOT_QUEUED", "queue_batch": "", "queue_triage": "", "ticker": "ZZZ", "ledger_id": f"{QS}_ZZZ_CALL"}])
    H = pd.DataFrame([{"ticker": t, "lb_batch": b, "lb_ledger_id": f"{QS}_{t}_{side}"}
                      for t, b, side in (("AAA", "40", "CALL"), ("WWW", "7", "PUT"), ("VVV", "9", "PUT"), ("ZZZ", "1", "CALL"))])
    return folder, H


WATCH_COLS = ["deep_mine_rank", "ticker", "ledger_id", "side", "trigger", "level", "entry_criterion", "kill", "trade_contract",
              "decision", "decision_reason", "contract_taken", "entry_type", "entry_premium"]


def _watch_row(rank, ticker, **over):
    row = {c: "" for c in WATCH_COLS}
    row.update({"deep_mine_rank": str(rank), "ticker": ticker, "ledger_id": f"{QS}_{ticker}_PUT", "side": "PUT", "trigger": "below 84.38",
                "level": "84.38", "entry_criterion": "two 5-minute closes below 84.38", "kill": "back above 86.83", "trade_contract": f"{ticker}270115P00085000"})
    row.update(over)
    return row


def test_the_queue_says_which_names_a_queue_batch_holds_whatever_their_lab_batch(tmp_path):
    folder, H = _queue_folder(tmp_path)
    queue = ct.read_queue(folder, QS)
    assert queue[1]["triage"] == "FULL" and queue[1]["ledger_ids"] == [f"{QS}_AAA_CALL"]
    assert queue[2]["triage"] == "TRIGGER_WATCH" and queue[2]["ledger_ids"] == [f"{QS}_WWW_PUT", f"{QS}_VVV_PUT"]
    Hq = ct.handoff_for_queue(H, queue)
    assert dict(zip(Hq["ticker"], Hq["lb_batch"])) == {"AAA": "1", "WWW": "2", "VVV": "2", "ZZZ": ""}     # a name that is not queued is in no queue batch
    assert dict(zip(H["ticker"], H["lb_batch"]))["AAA"] == "40"                                              # the hand-off itself is not changed


def test_a_trigger_watch_file_is_not_asked_for_a_live_quote(tmp_path):
    folder, H = _queue_folder(tmp_path)
    tri = folder / f"queue2_triage_{QS}.csv"
    write(tri, WATCH_COLS, [_watch_row(1, "WWW"), _watch_row(2, "VVV")])
    fails, warns, notes = [], [], []
    ct.check_watch_batch(tri, ct.handoff_for_queue(H, ct.read_queue(folder, QS)), 2, fails, warns, notes)
    assert fails == [] and not any("live quote" in w for w in warns)
    assert any("queue 2" in n and "trigger watch" in n and "2 names" in n for n in notes)


def test_a_trigger_watch_row_without_its_entry_criterion_or_kill_is_named(tmp_path):
    folder, H = _queue_folder(tmp_path)
    tri = folder / f"queue2_triage_{QS}.csv"
    write(tri, WATCH_COLS, [_watch_row(1, "WWW", entry_criterion="", kill=""), _watch_row(2, "VVV")])
    fails, warns, notes = [], [], []
    ct.check_watch_batch(tri, ct.handoff_for_queue(H, ct.read_queue(folder, QS)), 2, fails, warns, notes)
    assert any(w.startswith("WWW:") and "entry_criterion" in w and "kill" in w for w in warns) and fails == []


def test_a_queue_name_missing_from_its_triage_file_is_a_fail_and_a_stranger_is_named(tmp_path):
    folder, H = _queue_folder(tmp_path)
    tri = folder / f"queue2_triage_{QS}.csv"
    write(tri, WATCH_COLS, [_watch_row(1, "WWW"), _watch_row(2, "QQQ")])
    fails, warns, notes = [], [], []
    ct.check_watch_batch(tri, ct.handoff_for_queue(H, ct.read_queue(folder, QS)), 2, fails, warns, notes)
    assert any("queue 2" in f and "missing from the triage" in f and "VVV" in f for f in fails)
    assert any("QQQ" in f and "hand-off does not carry" in f for f in fails)
