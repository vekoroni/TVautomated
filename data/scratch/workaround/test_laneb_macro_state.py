"""WP02 session state and macro-read freshness (ACK approved 1 Dec 2026, decisions 1-7).

Business rules (Enhancements/fix_inbox_audit_20261201/WP02_MACRO_STATE_AND_CONTEXT_ROOT_CAUSE_AND_DESIGN_20261201.md):
- macro_state.json is built by tested code from the thesis's kill-switch file and the measured core, each morning and on
  every monitor run; the triage no longer writes it. The readers' keys stay the same.
- Kill switches are defined by the thesis; a refresh moves only current values and their as-of times.
- Until WP14, a switch counts as fired on its stated basis, by default the last completed close; acceptance is labelled
  NOT_DEFINED (WP14).
- Every value carries its clock; one stale-session count is used everywhere (the market calendar in config).
- An overnight regime move (SPY gap >= 1.5 ATR14 or VIX >= 15%) is named, from config.
- The board's Lane B step writes to the live Lane B folder named in config, or says why it did not; never 0 rows silently.
- today_context gains the market session, how far behind it is, the live hand-offs and their cards, and the board build
  time, without rewriting the pipeline's own fields. Labels only (rule 6): nothing here gates, scores or ranks.
Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_macro_state.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_ms
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lane_b_paths  # noqa: E402
import macro_state_build as msb  # noqa: E402
import position_state  # noqa: E402
import ticket_ready  # noqa: E402

RULES = msb.load_rules()

SWITCHES = {
    "thesis_date": "2026-12-01", "thesis_file": "dropbox\\macro\\thesis\\macro_thesis_2026-12-01.md", "confidence": 0.58,
    "kill_switches": [
        {"id": "KS0-VOL", "condition": "VIX close above 25", "instrument": "VIX", "symbol": "VIX", "level": 25.0,
         "fires_when": "above", "basis": "close", "scenario": "A"},
        {"id": "B-RATES", "condition": "US 10Y close above 5.15", "instrument": "US 10Y", "symbol": "US10Y", "level": 5.15,
         "fires_when": "above", "scenario": "B"},
        {"id": "P-POET", "condition": "POET above 4.14 (card stop)", "instrument": "POET", "symbol": "POET", "level": 4.14,
         "fires_when": "above", "basis": "intraday", "scenario": "C"},
    ],
    "scenarios": [{"id": "A", "bucket": "1-5D", "status": "BASE"}, {"id": "B", "bucket": "6-10D", "status": "WATCH"},
                  {"id": "C", "bucket": "1-5D", "status": "WATCH"}],
}
CORE = {"report_date": "2026-11-30", "regime_state": "TRANSITIONAL_BEARISH", "dir_bias": "MILDLY_BEARISH", "macro_conviction": 0.52,
        "horizon_routing": {"1_5d": {"size_multiplier": 0.5}},
        "extras": {"sector_bias": "XLC_LEAD_LONG_XLY_LONG_XLI_LONG_XLK_SELECTIVE_XLE_AVOID_GLD_AVOID"},
        "_builder_metadata": {"built_at": "2026-11-30T23:35:27Z"}}
VALUES = {"VIX": {"last": 21.0, "last_as_of": "2026-12-01T20:15:00Z", "close": 21.96, "close_as_of": "2026-11-30"},
          "US10Y": {"last": 5.00, "last_as_of": "2026-12-01T20:15:00Z", "close": 4.93, "close_as_of": "2026-11-30"},
          "POET": {"last": 4.18, "last_as_of": "2026-11-30T20:15:00Z", "close": 4.04, "close_as_of": "2026-11-30"}}


def build(session="2026-12-01", switches=SWITCHES, values=VALUES, overnight=None, core=CORE):
    return msb.build_state(switches, core, values, date.fromisoformat(session), RULES, overnight=overnight,
                           built_by="test", now_utc="2026-12-01T21:00:00Z")


def ks(state, sid):
    return next(k for k in state["kill_switches"] if k["id"] == sid)


# ---- 1 -------------------------------------------------------------------------------------------------------------
def test_a_new_thesis_makes_todays_macro_state_from_the_measured_core():
    s = build()
    assert s["session"] == "2026-12-01" and s["thesis_date"] == "2026-12-01" and s["thesis_fresh"] is True
    assert s["regime"].startswith("TRANSITIONAL_BEARISH") and "MILDLY_BEARISH" in s["regime"]
    assert s["size_multiplier"] == 0.5
    assert s["sector_lead"] == ["XLC", "XLY", "XLI"] and s["sector_avoid"] == ["XLE", "GLD"]
    assert s["macro_authority"] == "ADVISORY_ONLY" and s["risk_off_score"] is None
    assert {k["id"] for k in s["kill_switches"]} == {"KS0-VOL", "B-RATES", "P-POET"}
    assert s["built_by"] == "test" and s["sources"]["measured_core"]["built_at"] == "2026-11-30T23:35:27Z"


# ---- 2 -------------------------------------------------------------------------------------------------------------
def test_every_switch_value_carries_its_clock_and_an_old_value_is_named():
    values = dict(VALUES, US10Y={"close": 4.90, "close_as_of": "2026-11-27"})
    k = ks(build(values=values), "B-RATES")
    assert k["as_of"] == "2026-11-27" and "STALE_VALUE" in k["value_state"] and k["value_age_sessions"] == 2
    assert ks(build(values={}), "KS0-VOL")["value_state"] == "MISSING"            # missing is never neutral


# ---- 3 -------------------------------------------------------------------------------------------------------------
def test_fired_follows_the_switchs_stated_basis_and_acceptance_is_labelled():
    s = build()
    poet = ks(s, "P-POET")
    assert poet["fired"] is True and poet["basis"] == "intraday"                 # 4.18 traded above 4.14
    close_basis = dict(SWITCHES, kill_switches=[dict(SWITCHES["kill_switches"][2], basis="close")])
    k = ks(build(switches=close_basis), "P-POET")
    assert k["fired"] is False and k["beyond_now"] is True                       # the 4.04 close is not above 4.14
    assert ks(s, "B-RATES")["basis"] == "close" and ks(s, "B-RATES")["fired"] is False   # default basis: the last close
    assert all(k["acceptance"] == "NOT_DEFINED (WP14)" for k in s["kill_switches"])


# ---- 4 -------------------------------------------------------------------------------------------------------------
def test_a_monitor_refresh_moves_only_values_and_their_clocks():
    first = build()
    later = build(values=dict(VALUES, VIX={"last": 26.0, "last_as_of": "2026-12-02T14:50:00Z", "close": 21.96, "close_as_of": "2026-12-01"}))
    for a, b in zip(first["kill_switches"], later["kill_switches"]):
        assert {k: a[k] for k in ("id", "condition", "level", "fires_when", "scenario")} == \
               {k: b[k] for k in ("id", "condition", "level", "fires_when", "scenario")}
    assert ks(later, "KS0-VOL")["beyond_now"] is True and ks(later, "KS0-VOL")["fired"] is False


# ---- 5 -------------------------------------------------------------------------------------------------------------
def test_an_overnight_regime_move_is_named_from_config_thresholds():
    big = build(overnight={"spy_open": 690.0, "spy_prev_close": 700.0, "spy_atr14": 6.0, "vix_last": 21.0, "vix_prev_close": 21.5})
    assert big["overnight_move"]["spy_gap_atr"] == -1.67 and big["overnight_move"]["flag"] is True
    vix = build(overnight={"spy_open": 700.5, "spy_prev_close": 700.0, "spy_atr14": 6.0, "vix_last": 25.0, "vix_prev_close": 21.0})
    assert vix["overnight_move"]["flag"] is True and vix["overnight_move"]["vix_change_pct"] == 19.0
    calm = build(overnight={"spy_open": 701.0, "spy_prev_close": 700.0, "spy_atr14": 6.0, "vix_last": 21.2, "vix_prev_close": 21.0})
    assert calm["overnight_move"]["flag"] is False
    assert build()["overnight_move"] is None


# ---- 6 -------------------------------------------------------------------------------------------------------------
def test_one_stale_session_count_is_used_everywhere():
    old = dict(SWITCHES, thesis_date="2026-11-25")
    s = build(switches=old)
    assert s["stale_sessions"] == 3 and s["thesis_fresh"] is False            # 27 and 30 Nov, 1 Dec (26 Nov holiday)
    assert s["stale_sessions"] == position_state._sessions_between("2026-11-25", date(2026, 12, 1), position_state.load_rules()) - 1
    assert ticket_ready.macro_state_age(build(), date(2026, 12, 1))[0] == "CURRENT"


# ---- 7 -------------------------------------------------------------------------------------------------------------
def test_the_board_step_writes_to_the_live_lane_b_folder_or_says_why_not(tmp_path):
    live = tmp_path / "live" / "data" / "scratch" / "workaround"
    (live / "handoff" / "lab_2026-12-01").mkdir(parents=True)
    release = tmp_path / "release"
    cfg = tmp_path / "lane_b_paths_v1.json"
    cfg.write_text(json.dumps({"workaround_root": str(live)}), encoding="utf-8")
    root, why = lane_b_paths.workaround_root(release, cfg)
    assert root == live and why == ""
    cfg.write_text(json.dumps({"workaround_root": str(tmp_path / "missing")}), encoding="utf-8")
    root, why = lane_b_paths.workaround_root(release, cfg)
    assert root is None and "handoff" in why
    root, why = lane_b_paths.workaround_root(release, tmp_path / "absent.json")   # no config: the checkout's own folder
    assert root is None or root == release / "data" / "scratch" / "workaround"


# ---- 8 -------------------------------------------------------------------------------------------------------------
def test_today_context_gains_the_market_session_and_live_handoffs_without_losing_pipeline_fields(tmp_path):
    work = tmp_path / "data" / "scratch" / "workaround"
    root = work / "handoff"
    (root / "lab_2026-11-30" / "decisions").mkdir(parents=True)
    (root / "sheet_2026-12-01" / "decisions").mkdir(parents=True)
    for t in ("KSS", "VFC"):
        (root / "sheet_2026-12-01" / "decisions" / f"{t}.json").write_text(json.dumps({"ticker": t, "decision": "WATCH"}), encoding="utf-8")
    (root / "sheet_2026-12-01" / "decisions" / "OLD.json").write_text(json.dumps({"ticker": "OLD", "decision": "PASS"}), encoding="utf-8")
    (root / "lab_2026-11-30" / "decisions" / "ACHR.json").write_text(json.dumps({"ticker": "ACHR", "decision": "WATCH"}), encoding="utf-8")
    (work / "macro_live.json").write_text(json.dumps({"board": {"built_at_utc": "2026-12-01T16:47:30+00:00"}}), encoding="utf-8")
    ctx = work / "today_context.json"
    ctx.write_text(json.dumps({"session": "2026-11-30", "run_id": "20261130_005028", "handoff": str(root / "lab_2026-11-30"),
                               "macro_board_built": "2026-11-30T15:05:16+00:00"}), encoding="utf-8")
    ticket_ready.refresh_context(ctx, market_session="2026-12-01", handoff_root=root)
    c = json.loads(ctx.read_text(encoding="utf-8"))
    assert c["session"] == "2026-11-30" and c["run_id"] == "20261130_005028" and c["handoff"].endswith("lab_2026-11-30")
    assert c["market_session"] == "2026-12-01" and c["context_sessions_behind"] == 1
    assert c["live_handoffs"][0] == "sheet_2026-12-01" and "lab_2026-11-30" in c["live_handoffs"]
    assert {x["ticker"] for x in c["live_cards"]} == {"KSS", "VFC", "ACHR"}
    assert c["macro_board_built"] == "2026-12-01T16:47:30+00:00" and c["macro_live_built"] == "2026-12-01T16:47:30+00:00"


# ---- config owns the thresholds -----------------------------------------------------------------------------------
def test_thresholds_come_from_config():
    rules = json.loads(json.dumps(RULES))
    rules["overnight_move"]["vix_change_pct"] = 25.0
    s = msb.build_state(SWITCHES, CORE, VALUES, date(2026, 12, 1), rules, built_by="test", now_utc="x",
                        overnight={"spy_open": 700.5, "spy_prev_close": 700.0, "spy_atr14": 6.0, "vix_last": 25.0, "vix_prev_close": 21.0})
    assert s["overnight_move"]["flag"] is False


# ---- found by the 1 Dec replay: the futures snapshot keeps its rows at the top level ----------------------------------
def test_futures_values_are_read_from_the_snapshots_rows(tmp_path):
    fut = tmp_path / "f.json"
    fut.write_text(json.dumps({"captured_at_utc": "2026-12-01T16:42:45Z", "groups": {"rates_commodities": ["/CLF7"]},
                               "rows": [{"symbol": "/CLF7", "mark": 86.47, "status": "OK"}]}), encoding="utf-8")
    v = msb._values_from_files(CORE, fut, RULES)
    assert v["/CLF7"]["last"] == 86.47 and v["/CLF7"]["last_as_of"] == "2026-12-01T16:42:45Z"
