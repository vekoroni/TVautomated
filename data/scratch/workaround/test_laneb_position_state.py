"""WP01 position protection (ACK approved 1 Dec 2026, revision 1): one owner of position state, built from the broker.

Business rules (Enhancements/fix_inbox_audit_20261201/WP01_POSITION_PROTECTION_ROOT_CAUSE_AND_DESIGN_20261201.md):
- Position state comes from the broker read the monitor makes, never from fills typed into a card. A held contract with
  no working sell on a resting-GTC card is NO_RESTING_EXIT and leads the list.
- A crossed stop is a DECISION, never an automatic sell (ACK 1 Dec): STOP_CROSSED shows hold / hedge with the counter
  contract / roll / reduce / careful exit, each priced, and stays on top every run until ACK records a decision. The date
  it was first crossed is never reset; the sessions it has gone without a decision are counted.
- A card may hold no resting sell by design (MANAGED): it is never flagged for having none.
- A working sell priced off the card's exit for today (dated steps honoured), a quantity off the card, or a fill on the
  card's alternative contract with no exit price are each named.
- A careful exit is a limit at the mid, never below the bid, never in the 09:30-09:45 ET blackout without the override.
- Every new cross is one learning row, with the price of each option at the cross; outcomes fill in later sessions.
- Thresholds come from config/position_exit_rules_v1.json, never from literals.

Fixtures are the real positions of 18 Nov - 1 Dec 2026 (GRAB, POET, AM, VFC, SABR, QBTS, SMCI), shortened.
Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_position_state.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_ps
Isolated: temporary folders only; no broker, no provider, no network.
"""
from __future__ import annotations

import csv
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import position_state as ps  # noqa: E402
import ticket_ready  # noqa: E402

RULES = ps.load_rules()


def pos(symbol, qty, avg, mark):
    return {"symbol": symbol, "instrument-type": "Equity Option", "quantity": qty, "quantity-direction": "Long",
            "average-open-price": str(avg), "mark-price": str(mark), "underlying-symbol": symbol.split()[0]}


def sell(symbol, qty, price, tif="GTC", oid=1):
    return {"id": oid, "status": "Live", "time-in-force": tif, "price": str(price), "price-effect": "Credit",
            "underlying-symbol": symbol.split()[0],
            "legs": [{"action": "Sell to Close", "symbol": symbol, "quantity": qty, "remaining-quantity": qty}]}


def card(ticker, contract, **over):
    base = {"ticker": ticker, "card_side": "CALL" if contract[len(ticker) + 6] == "C" else "PUT", "decision": "WATCH",
            "final_action": "TRADE_ON_TRIGGER", "contract": contract, "size": 1, "stop": None, "time_stop": "2026-12-31",
            "one_contract_exit": {"target_option_price": None}}
    base.update(over)
    return base


def run(cards, positions, orders=(), session="2026-12-01", previous=None, market=None, fires=(), decisions=(),
        now="2026-12-01T19:30:00Z", fills=()):
    broker = {"positions": list(positions), "orders": list(orders), "fills": list(fills), "read_at_utc": now}
    return ps.build_state(broker, cards, previous, market or {}, date.fromisoformat(session),
                          datetime.fromisoformat(now.replace("Z", "+00:00")), RULES, fires=list(fires), decisions=list(decisions))


def row(state, contract):
    return next(r for r in state["positions"] if r["contract"] == contract)


GRAB = "GRAB270115C00003000"
POET4, POET3 = "POET270115P00004000", "POET270115P00003000"
AM = "AM270115C00020000"
VFC = "VFC270115C00022500"
SMCI, SMCI_P = "SMCI261218C00025000", "SMCI261218P00024000"


# ---- T1: the broker is the source; no hand-typed fill is needed ------------------------------------------------------
def test_held_contract_with_no_working_sell_is_no_resting_exit_from_the_broker_alone():
    cards = [card("GRAB", GRAB, one_contract_exit={"target_option_price": 0.30}, fill=None)]
    state = run(cards, [pos("GRAB  270115C00003000", 1, 0.15, 0.135)])
    r = row(state, GRAB)
    assert r["state"] == "NO_RESTING_EXIT"
    assert "REST" in r["ticket"] and "0.30" in r["ticket"] and "GTC" in r["ticket"]
    assert state["positions"][0]["contract"] == GRAB              # leads the list


# ---- T2: a crossed stop is a decision, not a sell; the cross date and unactioned count persist ------------------------
def smci_card():
    return card("SMCI", SMCI, stop="15:50 ET close below 23.29", contract_counter="SMCI261218P00024000",
                one_contract_exit={"target_option_price": 2.95})


def test_stop_cross_raises_a_priced_decision_pack_and_never_says_sell_now():
    market = {"underlyings": {"SMCI": {"last": 21.65, "low": 21.5, "high": 23.9, "close": 21.65}},
              "quotes": {SMCI: {"bid": 1.12, "ask": 1.26}, SMCI_P: {"bid": 3.40, "ask": 3.95}}}
    state = run([smci_card()], [pos("SMCI  261218C00025000", 1, 2.26, 1.19)], session="2026-11-20", market=market,
                now="2026-11-20T20:20:00Z")
    r = row(state, SMCI)
    assert r["state"] == "STOP_CROSSED" and r["crossed_at"] == "2026-11-20"
    text = r["ticket"].upper()
    for option in ("HOLD", "HEDGE", "ROLL", "REDUCE", "CAREFUL EXIT"):
        assert option in text
    assert "SMCI261218P00024000" in r["ticket"] and "3.95" in r["ticket"]      # hedge priced at the counter's ask
    assert "SELL NOW" not in text
    nxt = run([smci_card()], [pos("SMCI  261218C00025000", 1, 2.26, 2.20)], session="2026-11-23", previous=state,
              market={"underlyings": {"SMCI": {"last": 24.4, "low": 24.0, "high": 24.6}}}, now="2026-11-23T15:00:00Z")
    r2 = row(nxt, SMCI)
    assert r2["state"] == "STOP_CROSSED" and r2["crossed_at"] == "2026-11-20" and r2["sessions_unactioned"] == 2


def test_monitor_fire_evidence_counts_sessions_without_a_decision():
    cards = [card("GRAB", GRAB, one_contract_exit={"target_option_price": 0.30})]
    fire = {"contract": GRAB, "rule": "EXPECTATION_EXIT", "at": "2026-11-25", "evidence": "no 15:50 print >= 2.95 in 3 sessions",
            "confidence": "High"}
    state = None
    for s in ("2026-11-25", "2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02"):
        state = run(cards, [pos("GRAB  270115C00003000", 1, 0.15, 0.14)], session=s, previous=state, fires=[fire],
                    now=f"{s}T20:20:00Z")
    r = row(state, GRAB)
    assert r["state"] == "STOP_CROSSED" and r["crossed_at"] == "2026-11-25" and r["sessions_unactioned"] == 5
    assert r["fired_rule"] == "EXPECTATION_EXIT"


# ---- T3: quantity off the card; a fill on the alternative contract ----------------------------------------------------
def test_alternative_contract_and_quantity_are_named():
    poet = card("POET", POET4, contract_alternative=POET3, size=1, one_contract_exit={"target_option_price": 0.70})
    state = run([poet], [pos("POET  270115P00003000", 2, 0.32, 0.06)])
    r = row(state, POET3)
    assert "QTY_DIFFERS" in r["flags"] and "ALT_CONTRACT_NO_EXIT" in r["flags"]
    poet["contract_exits"] = {POET3: {"target_option_price": 0.55}}
    r = row(run([poet], [pos("POET  270115P00003000", 2, 0.32, 0.06)]), POET3)
    assert "ALT_CONTRACT_NO_EXIT" not in r["flags"] and "0.55" in r["ticket"]


# ---- T4: a working sell off the card's dated exit price ---------------------------------------------------------------
def test_working_sell_off_the_card_price_for_today_is_named_with_the_replacement():
    am = card("AM", AM, one_contract_exit={"target_option_price": [["2026-11-25", 1.8], ["2026-12-07", 1.72], ["2026-12-14", 1.65]]})
    held = [pos("AM    270115C00020000", 1, 1.15, 1.60)]
    working = [sell("AM    270115C00020000", 1, 1.90, oid=530528860)]
    r = row(run([am], held, working, session="2026-12-01"), AM)
    assert r["state"] == "EXIT_PRICE_DIFFERS" and "1.90" in r["ticket"] and "1.80" in r["ticket"] and "530528860" in r["ticket"]
    r = row(run([am], held, working, session="2026-12-07", now="2026-12-07T15:00:00Z"), AM)
    assert "1.72" in r["ticket"]


# ---- T5: protected means quiet ----------------------------------------------------------------------------------------
def test_working_gtc_at_the_card_price_for_the_whole_position_is_protected():
    vfc = card("VFC", VFC, one_contract_exit={"target_option_price": 0.89})
    r = row(run([vfc], [pos("VFC   270115C00022500", 1, 0.50, 0.475)], [sell("VFC   270115C00022500", 1, 0.89)]), VFC)
    assert r["state"] == "PROTECTED" and r["flags"] == [] and r["push"] is False


# ---- T6: no card ------------------------------------------------------------------------------------------------------
def test_position_with_no_card_is_off_card_and_never_pushed():
    r = row(run([], [pos("SABR  270115C00005500", 1, 0.77, 0.10)]), "SABR270115C00005500")
    assert r["state"] == "OFF_CARD" and r["push"] is False


# ---- T7: closed since the last run ------------------------------------------------------------------------------------
def test_position_gone_since_the_last_run_is_closed_with_its_outcome():
    qbts = card("QBTS", "QBTS270115P00007000", one_contract_exit={"target_option_price": 1.35})
    before = run([qbts], [pos("QBTS  270115P00007000", 1, 0.56, 0.45)], session="2026-12-01", now="2026-12-01T14:50:00Z")
    fill = {"symbol": "QBTS  270115P00007000", "action": "Sell to Close", "quantity": 1, "fill-price": "0.38",
            "filled-at": "2026-12-01T17:15:02Z"}
    after = run([qbts], [], session="2026-12-01", previous=before, fills=[fill], now="2026-12-01T20:15:00Z")
    r = row(after, "QBTS270115P00007000")
    assert r["state"] == "CLOSED" and r["exit_fill"] == 0.38 and r["avg_cost"] == 0.56


# ---- T8: the ticket list reads the state, labels (never removes) entries on a ticker with an unresolved exit -----------
def test_ticket_list_reads_position_state_and_labels_entries_behind_an_unresolved_exit(tmp_path):
    root = tmp_path / "handoff"
    (root / "lab_2026-11-20" / "decisions").mkdir(parents=True)
    (root / "sheet_2026-12-01" / "decisions").mkdir(parents=True)
    grab = card("GRAB", GRAB, one_contract_exit={"target_option_price": 0.30}, fill=None)
    vfc = card("VFC", VFC, one_contract_exit={"target_option_price": 0.89}, fill=None,
               branches=[{"side": "CALL", "contract": VFC}, {"side": "PUT", "contract": "VFC270115P00020000", "max_pay": 1.0}])
    (root / "lab_2026-11-20" / "decisions" / "GRAB.json").write_text(json.dumps(grab), encoding="utf-8")
    (root / "sheet_2026-12-01" / "decisions" / "VFC.json").write_text(json.dumps(vfc), encoding="utf-8")
    state = run([grab, vfc], [pos("GRAB  270115C00003000", 1, 0.15, 0.135), pos("VFC   270115C00022500", 1, 0.50, 0.475)],
                [sell("VFC   270115C00022500", 1, 0.89)])
    tickets = ticket_ready.build_tickets(root, date(2026, 12, 1), None, position_state=state)
    assert tickets[0]["ticker"] == "GRAB" and "NO_RESTING_EXIT" in tickets[0]["flags"]
    vfc_t = [t for t in tickets if t["ticker"] == "VFC"]
    assert all("FILLED_NO_RESTING_EXIT" not in t["flags"] for t in vfc_t)
    held_leg = next(t for t in vfc_t if t["contract"] == VFC)
    assert held_leg["state"] == "FILLED" and held_leg["position_state"] == "PROTECTED"
    grab_t = [t for t in tickets if t["ticker"] == "GRAB"]
    assert len(grab_t) == 1                                         # labelled, never removed


def test_ticket_list_without_position_state_says_the_fill_came_from_the_card(tmp_path):
    root = tmp_path / "handoff"
    (root / "lab_2026-11-18" / "decisions").mkdir(parents=True)
    smci = card("SMCI", SMCI, one_contract_exit={"target_option_price": 2.95}, fill={"quantity": 1, "price": 2.26})
    (root / "lab_2026-11-18" / "decisions" / "SMCI.json").write_text(json.dumps(smci), encoding="utf-8")
    t = ticket_ready.build_tickets(root, date(2026, 11, 20), None)[0]
    assert "FILL_FROM_CARD_NOT_BROKER" in t["flags"]


# ---- T9: hold conditions can raise a cross; entry conditions cannot ---------------------------------------------------
def test_hold_condition_raises_a_cross_and_entry_condition_does_not():
    poet = card("POET", POET3, extra_conditions=[{"text": "SMH < 402.67", "applies": "HOLD"}],
                one_contract_exit={"target_option_price": 0.70})
    held = [pos("POET  270115P00003000", 2, 0.32, 0.20)]
    hold_fire = {"contract": POET3, "rule": "HOLD_CONDITION", "at": "2026-11-27", "evidence": "SMH 440.06", "applies": "HOLD"}
    entry_fire = dict(hold_fire, applies="ENTRY")
    assert row(run([poet], held, fires=[hold_fire], session="2026-11-27", now="2026-11-27T20:20:00Z"), POET3)["state"] == "STOP_CROSSED"
    assert row(run([poet], held, fires=[entry_fire], session="2026-11-27", now="2026-11-27T20:20:00Z"), POET3)["state"] != "STOP_CROSSED"


# ---- T10: managed cards hold no resting sell by design ----------------------------------------------------------------
def test_managed_card_without_a_working_sell_is_not_flagged():
    grab = card("GRAB", GRAB, exit_mode="MANAGED", one_contract_exit={"target_option_price": 0.30})
    r = row(run([grab], [pos("GRAB  270115C00003000", 1, 0.15, 0.135)]), GRAB)
    assert r["state"] == "MANAGED" and "NO_RESTING_EXIT" not in r["flags"] and r["push"] is False


# ---- T11: a recorded decision moves the row; crossing its review level raises it again --------------------------------
def test_recorded_hold_decision_then_review_level_crossed_raises_it_again():
    market = {"underlyings": {"SMCI": {"last": 21.65, "low": 21.5, "close": 21.65}}}
    first = run([smci_card()], [pos("SMCI  261218C00025000", 1, 2.26, 1.19)], session="2026-11-20", market=market,
                now="2026-11-20T20:20:00Z")
    decision = {"contract": SMCI, "decided_at": "2026-11-20T21:00:00Z", "decision": "HOLD", "reason": "thesis intact above 21.00",
                "review_level": 21.00}
    held = run([smci_card()], [pos("SMCI  261218C00025000", 1, 2.26, 1.30)], session="2026-11-23", previous=first,
               market={"underlyings": {"SMCI": {"last": 22.5, "low": 22.1}}}, decisions=[decision], now="2026-11-23T15:00:00Z")
    assert row(held, SMCI)["state"] == "HELD_AFTER_CROSS"
    again = run([smci_card()], [pos("SMCI  261218C00025000", 1, 2.26, 0.90)], session="2026-11-24", previous=held,
                market={"underlyings": {"SMCI": {"last": 20.8, "low": 20.6}}}, decisions=[decision], now="2026-11-24T15:00:00Z")
    r = row(again, SMCI)
    assert r["state"] == "STOP_CROSSED" and r["crossed_at"] == "2026-11-24"


# ---- T12: careful exit ------------------------------------------------------------------------------------------------
def test_careful_exit_is_at_the_mid_never_below_the_bid_and_waits_out_the_blackout():
    quotes = {SMCI: {"bid": 2.71, "ask": 2.93}}
    in_blackout = row(run([smci_card()], [pos("SMCI  261218C00025000", 1, 2.26, 2.80)], session="2026-11-23",
                          market={"underlyings": {"SMCI": {"last": 21.0, "low": 21.0}}, "quotes": quotes},
                          now="2026-11-23T14:35:00Z"), SMCI)
    assert "2.82" in in_blackout["careful_exit"] and "09:45" in in_blackout["careful_exit"]
    price = ps.careful_exit_price({"bid": 0.50, "ask": 0.60}, step=5, rules=RULES)
    assert price >= 0.50


# ---- T13: every new cross is one learning row; outcomes fill from later closes ----------------------------------------
def test_new_cross_appends_one_learning_row_and_outcomes_fill_later(tmp_path):
    market = {"underlyings": {"SMCI": {"last": 21.65, "low": 21.5, "close": 21.65}},
              "quotes": {SMCI: {"bid": 1.12, "ask": 1.26}, SMCI_P: {"bid": 3.40, "ask": 3.95}}}
    log = tmp_path / "stop_cross_log.csv"
    state = run([smci_card()], [pos("SMCI  261218C00025000", 1, 2.26, 1.19)], session="2026-11-20", market=market,
                now="2026-11-20T20:20:00Z")
    assert ps.append_cross_log(state, log) == 1
    assert ps.append_cross_log(state, log) == 0                       # the same cross is never logged twice
    closes = [{"session": "2026-11-23", "contract": SMCI, "option_bid": "2.12"}, {"session": "2026-11-23", "contract": SMCI_P, "option_bid": "2.70"}]
    ps.fill_outcomes(log, closes, sessions=["2026-11-20", "2026-11-23", "2026-11-24"])
    rows = list(csv.DictReader(log.open(encoding="utf-8")))
    assert rows[0]["bid_at_cross"] == "1.12" and rows[0]["ctr_ask_at_cross"] == "3.95" and rows[0]["bid_h1"] == "2.12"


# ---- configuration owns the thresholds --------------------------------------------------------------------------------
def test_tolerance_comes_from_config():
    am = card("AM", AM, one_contract_exit={"target_option_price": 1.80})
    held, working = [pos("AM    270115C00020000", 1, 1.15, 1.60)], [sell("AM    270115C00020000", 1, 1.84)]
    assert row(run([am], held, working), AM)["state"] == "EXIT_PRICE_DIFFERS"      # 0.04 off: over the 0.02 in config
    rules = json.loads(json.dumps(RULES))
    rules["exit_price_tolerance"] = 0.05
    broker = {"positions": held, "orders": working, "fills": [], "read_at_utc": "2026-12-01T19:30:00Z"}
    loose = ps.build_state(broker, [am], None, {}, date(2026, 12, 1), datetime(2026, 12, 1, 19, 30, tzinfo=timezone.utc), rules)
    assert row(loose, AM)["state"] == "PROTECTED"


# ---- found by the 18 Nov - 1 Dec replay (1 Dec 2026) ------------------------------------------------------------------
def test_the_primary_sides_stop_is_never_applied_to_the_other_side():
    # GRAB lab_2026-11-20: primary is the Jan 3P (stop 3.26 above); the held Jan 3C is the other branch with no stop of its own
    grab = card("GRAB", "GRAB270115P00003000", stop=3.26, one_contract_exit={"target_option_price": 0.33},
                branches=[{"side": "PUT", "contract": "GRAB270115P00003000"}, {"side": "CALL", "contract": GRAB, "gtc": 0.30}])
    r = row(run([grab], [pos("GRAB  270115C00003000", 1, 0.15, 0.15)], session="2026-11-24",
                market={"underlyings": {"GRAB": {"low": 2.73, "high": 2.87, "close": 2.77}}}), GRAB)
    assert r["state"] != "STOP_CROSSED" and "0.30" in r["ticket"]


def test_the_fill_session_is_judged_on_the_close_not_the_days_extremes():
    smci = card("SMCI", SMCI, stop=23.29, one_contract_exit={"target_option_price": 2.95})
    first = run([smci], [pos("SMCI  261218C00025000", 1, 2.26, 2.20)], session="2026-11-18", previous={"positions": []},
                market={"underlyings": {"SMCI": {"low": 23.10, "high": 24.6, "close": 24.37}}}, now="2026-11-18T21:20:00Z")
    assert row(first, SMCI)["state"] != "STOP_CROSSED"              # the 23.10 low came before the 20:51Z fill


def test_an_exit_written_as_text_is_carried_and_labelled_not_called_missing():
    text = "GTC 2.80 to 2026-11-20; 2.70 on 2026-11-23/24; if SMCI trades 25.81-25.87 unfilled, sell at the mid"
    smci = card("SMCI", SMCI, one_contract_exit={"target_option_price": text})
    r = row(run([smci], [pos("SMCI  261218C00025000", 1, 2.26, 2.20)], session="2026-11-19"), SMCI)
    assert r["state"] == "NO_RESTING_EXIT" and "2.80 to 2026-11-20" in r["ticket"]
    assert "EXIT_PRICE_IS_TEXT" in r["flags"] and "ALT_CONTRACT_NO_EXIT" not in r["flags"]


# ---- INB-153: an entry this close to its time stop over a weekend is labelled (a label, nothing removed) --------------
def test_entry_ticket_two_sessions_from_its_time_stop_over_a_weekend_is_labelled(tmp_path):
    root = tmp_path / "handoff"
    (root / "lab_2026-11-20" / "decisions").mkdir(parents=True)
    qqq = card("QQQ", "QQQ261218P00570000", time_stop="2026-11-24", one_contract_exit={"target_option_price": 6.0})
    (root / "lab_2026-11-20" / "decisions" / "QQQ.json").write_text(json.dumps(qqq), encoding="utf-8")
    friday = ticket_ready.build_tickets(root, date(2026, 11, 20), None)[0]          # Fri 20 Nov -> Mon 23, Tue 24
    assert "TIME_STOP_TOO_CLOSE" in friday["flags"] and friday["state"] == "WAITING"
    qqq["time_stop"] = "2026-12-04"
    (root / "lab_2026-11-20" / "decisions" / "QQQ.json").write_text(json.dumps(qqq), encoding="utf-8")
    assert "TIME_STOP_TOO_CLOSE" not in ticket_ready.build_tickets(root, date(2026, 11, 20), None)[0]["flags"]


# ---- found by the first live post-close run (1 Dec 2026, 21:20Z) ------------------------------------------------------
def test_an_exit_written_as_a_date_map_is_read_and_compared():
    # VFC sheet_2026-12-01: target_option_price {"2026-12-01": 0.86, ...}; ACK's GTC rests at 0.89
    vfc = card("VFC", VFC, one_contract_exit={"target_option_price": {"2026-12-01": 0.86, "2026-12-07": 0.80}})
    r = row(run([vfc], [pos("VFC   270115C00022500", 1, 0.50, 0.615)], [sell("VFC   270115C00022500", 1, 0.89, oid=532223585)]), VFC)
    assert r["state"] == "EXIT_PRICE_DIFFERS" and "0.89 -> 0.86" in r["ticket"]


def oco(symbol, limit, stop_trigger, stop_limit, ids=(532287879, 532287880)):
    tag = {"complex-order-id": 10536925, "complex-order-tag": "OCO::order"}
    leg = [{"action": "Sell to Close", "symbol": symbol, "quantity": 1, "remaining-quantity": 1}]
    return [dict(tag, id=ids[0], status="Live", **{"order-type": "Limit", "time-in-force": "GTC", "price": str(limit), "legs": leg}),
            dict(tag, id=ids[1], status="Live", **{"order-type": "Stop Limit", "time-in-force": "GTC", "price": str(stop_limit),
                                                  "stop-trigger": str(stop_trigger), "legs": leg})]


def test_an_oco_stop_leg_is_a_resting_stop_not_the_target_sell():
    am = card("AM", AM, one_contract_exit={"target_option_price": [["2026-11-25", 1.8], ["2026-12-07", 1.72]]})
    held = [pos("AM    270115C00020000", 1, 1.15, 1.60)]
    r = row(run([am], held, oco("AM    270115C00020000", 1.90, 1.50, 1.38)), AM)
    assert r["state"] == "EXIT_PRICE_DIFFERS" and "532287879 1.90 -> 1.80" in r["ticket"]
    assert "QTY_DIFFERS" not in r["flags"] and r["resting_stop"]["price"] == 1.38
    r = row(run([am], held, oco("AM    270115C00020000", 1.80, 1.50, 1.38)), AM)
    assert r["state"] == "PROTECTED"


def test_the_counter_named_on_the_card_is_the_hedge_even_when_it_is_also_a_branch():
    poet = card("POET", POET4, contract_alternative=POET3, contract_counter="POET270115C00004000", size=2, stop=4.14,
                branches=[{"side": "PUT", "contract": POET4}, {"side": "CALL", "contract": "POET270115C00004000"}],
                one_contract_exit={"target_option_price": 0.70})
    market = {"underlyings": {"POET": {"last": 4.53, "low": 4.2, "high": 4.6, "close": 4.53}},
              "quotes": {POET3: {"bid": 0.03, "ask": 0.16}, "POET270115C00004000": {"bid": 0.82, "ask": 0.88}}}
    r = row(run([poet], [pos("POET  270115P00003000", 2, 0.32, 0.06)], market=market), POET3)
    assert r["state"] == "STOP_CROSSED" and "POET270115C00004000 at the ask 0.88" in r["ticket"]


def test_sessions_without_a_decision_count_market_sessions_from_the_cross_even_on_a_first_run():
    cards = [card("GRAB", GRAB, one_contract_exit={"target_option_price": 0.30})]
    fire = {"contract": GRAB, "rule": "EXPECTATION_EXIT", "at": "2026-11-25", "evidence": "no 15:50 print >= 2.95", "confidence": "High"}
    r = row(run(cards, [pos("GRAB  270115C00003000", 1, 0.15, 0.135)], fires=[fire]), GRAB)       # 1 Dec, no earlier state
    assert r["sessions_unactioned"] == 4                       # 25, 27, 30 Nov and 1 Dec: 26 Nov was Thanksgiving


def test_ticket_list_reads_an_exit_written_as_a_date_map(tmp_path):
    root = tmp_path / "handoff"
    (root / "sheet_2026-12-01" / "decisions").mkdir(parents=True)
    vfc = card("VFC", VFC, one_contract_exit={"target_option_price": {"2026-12-01": 0.86, "2026-12-07": 0.80}})
    (root / "sheet_2026-12-01" / "decisions" / "VFC.json").write_text(json.dumps(vfc), encoding="utf-8")
    t = ticket_ready.build_tickets(root, date(2026, 12, 1), None)[0]
    assert t["exit_order"].endswith("LIMIT 0.86 GTC")
