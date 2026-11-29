"""Contradiction reads (ACK approved 28 Nov 2026, R-D1 to R-D5; design Enhancements\\CONTRADICTION_READS_DESIGN_20261128.md).

Business rules, in the trader's words:
- When two measures that should agree disagree, the market knows something the pipeline has not priced. Say so, as a
  hypothesis with its evidence and what would prove it wrong. Display only: never a gate, score, rank or contract.
- Every trigger is the ticker's own one-year range, never a fixed number.
- R1 pinned price: a volume shock beyond anything in its own year, then a daily range below anything in its own year,
  with IV at or below the lowest realised vol of its year. All three = FIRES; two = PARTIAL, naming the missing one.
- R2 paid-for news: IV at or above the highest realised vol of its year with no scheduled event inside the hold. A dated
  event inside the hold explains it; an unknown schedule is said, never assumed empty.
- R4 the option market's odds of the Lab target in the median time: always shown, never fires on its own.
- Missing is never neutral: no bars or no IV is NOT_MEASURABLE with the reason, never QUIET.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_contradiction_reads.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_cr
"""
from __future__ import annotations

import math
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import contradiction_reads as cr  # noqa: E402

S = cr.load_settings()


def bars(n=300, rng=0.03, vol=1_000_000, shock_at=None, shock_vol=20_000_000, quiet_last=0, quiet_rng=0.003, close=50.0, wobble=True):
    """Daily bars: a normal year (range and volume vary a little), an optional volume shock and an optional quiet tail."""
    out, day = [], date(2025, 9, 1)
    for i in range(n):
        v = vol * (1.0 + (0.6 if wobble and i % 37 == 0 else 0.0) + (0.15 if i % 5 == 0 else 0.0))
        r = rng * (1.0 + (0.4 if i % 11 == 0 else 0.0))
        if shock_at is not None and i == n - shock_at:
            v = shock_vol
        if quiet_last and i >= n - quiet_last:
            r = quiet_rng
        out.append({"date": (day + timedelta(days=i)).isoformat(), "high": close * (1 + r / 2), "low": close * (1 - r / 2),
                    "close": close, "volume": v})
    return out


PINNED = bars(shock_at=6, quiet_last=5)
NORMAL = bars()


def by_id(reads):
    return {r["id"]: r for r in reads}


def test_a_stock_held_at_a_level_after_a_volume_shock_with_iv_below_its_realised_range_reads_as_pinned():
    r = cr.read_pinned(PINNED, {"iv_vs_rv_range_252d": 0.0, "atm_iv_30d": 0.07, "hv_30d": 0.53}, S)
    assert r["state"] == "FIRES" and r["id"] == "R1_PINNED_PRICE"
    names = {e["measure"] for e in r["evidence"]}
    assert {"volume_shock", "range_collapse", "iv_against_realised_range"} <= names
    assert "deal" in r["hypothesis"] and "8-K" in r["disproof"]
    assert r["authority"] == "DISPLAY_ONLY"


def test_a_pinned_read_needs_all_three_measures_and_names_the_missing_one_as_partial():
    r = cr.read_pinned(PINNED, {"iv_vs_rv_range_252d": None}, S)
    assert r["state"] == "PARTIAL" and any(m.startswith("iv_against_realised_range") for m in r["missing"])
    quiet = cr.read_pinned(NORMAL, {"iv_vs_rv_range_252d": 0.4}, S)
    assert quiet["state"] == "QUIET"


def test_thresholds_are_the_tickers_own_one_year_extremes_never_fixed_numbers():
    # the same 20x day is not a shock for a name whose own year already held a bigger one
    loud_year = bars(shock_at=6, quiet_last=5)
    loud_year[100]["volume"] = 40_000_000
    r = cr.read_pinned(loud_year, {"iv_vs_rv_range_252d": 0.0}, S)
    vol = next(e for e in r["evidence"] if e["measure"] == "volume_shock")
    assert vol["beyond_own_range"] is False and r["state"] == "PARTIAL"
    assert "own one-year" in vol["reference"]


def test_iv_above_its_realised_range_with_no_scheduled_event_reads_as_paid_for_news():
    r = cr.read_paid_for_news({"iv_vs_rv_range_252d": 1.0, "atm_iv_30d": 0.9, "hv_30d": 0.4}, event_inside_hold=False, settings=S)
    assert r["state"] == "FIRES" and r["id"] == "R2_PAID_FOR_NEWS"


def test_a_dated_event_inside_the_hold_never_reads_as_paid_for_news_and_an_unknown_schedule_is_said():
    explained = cr.read_paid_for_news({"iv_vs_rv_range_252d": 1.0}, event_inside_hold=True, settings=S)
    assert explained["state"] == "EXPLAINED_BY_SCHEDULED_EVENT"
    unknown = cr.read_paid_for_news({"iv_vs_rv_range_252d": 1.0}, event_inside_hold=None, settings=S)
    assert unknown["state"] == "PARTIAL" and "event schedule" in unknown["missing"][0]


def test_the_target_odds_are_always_shown_and_never_fire_alone():
    r = cr.read_target_odds(spot=61.55, target=68.66, iv=0.072, sessions=10.0, side="CALL")
    z = math.log(68.66 / 61.55) / (0.072 * math.sqrt(10 / 252))
    assert r["state"] == "SHOWN" and math.isclose(r["sd_moves"], round(z, 2), abs_tol=0.01)
    assert r["odds_of_reaching_pct"] < 1.0                      # a pinned name's target is far outside the market's range


def test_a_missing_input_is_not_measurable_with_its_reason_never_quiet():
    r = cr.read_pinned([], {"iv_vs_rv_range_252d": 0.0}, S)
    assert r["state"] == "NOT_MEASURABLE" and "bars" in r["reason"]
    assert cr.read_paid_for_news({"iv_vs_rv_range_252d": None}, event_inside_hold=False, settings=S)["state"] == "NOT_MEASURABLE"
    assert cr.read_target_odds(spot=None, target=68.0, iv=0.3, sessions=10, side="CALL")["state"] == "NOT_MEASURABLE"


def test_a_name_gets_every_read_with_display_only_authority():
    reads = cr.reads_for_name({"ticker": "BILL", "side": "CALL", "spot": 61.55, "target": 68.66, "sessions_q50": 10.0,
                               "iv_vs_rv_range_252d": 0.0, "atm_iv_30d": 0.072, "hv_30d": 0.53, "event_inside_hold": False},
                              PINNED, S)
    ids = by_id(reads)
    assert set(ids) == {"R1_PINNED_PRICE", "R2_PAID_FOR_NEWS", "R3_VOLUME_WITHOUT_MOVEMENT", "R4_TARGET_ODDS", "R5_DECOUPLED_FROM_SECTOR"}
    assert all(r["authority"] == "DISPLAY_ONLY" for r in reads)
    assert ids["R1_PINNED_PRICE"]["state"] == "FIRES" and ids["R2_PAID_FOR_NEWS"]["state"] == "QUIET"


# ---------------------------------------------------------------- hooks (ACK 28 Nov 2026: hold R2 back from the WARN lines)
def entry(states):
    reads = [{"id": i, "state": s, "hypothesis": f"h {i}", "disproof": f"d {i}", "evidence": [{"measure": "m", "value": 1, "reference": "ref"}],
              "missing": []} for i, s in states.items()]
    return {"ticker": "BILL", "side": "CALL", "reads": reads}


def test_only_the_warned_reads_become_warn_lines_and_r2_is_held_back():
    assert S["warn_reads"] == ["R1_PINNED_PRICE", "R3_VOLUME_WITHOUT_MOVEMENT"] and "R2_PAID_FOR_NEWS" in S["held_back_from_warn"]
    lines = cr.warn_lines(entry({"R1_PINNED_PRICE": "PARTIAL", "R2_PAID_FOR_NEWS": "FIRES", "R4_TARGET_ODDS": "SHOWN"}), S)
    assert len(lines) == 1 and lines[0].startswith("BILL CALL reads: R1_PINNED_PRICE PARTIAL") and "answer" in lines[0]
    assert cr.warn_lines(entry({"R1_PINNED_PRICE": "QUIET", "R2_PAID_FOR_NEWS": "FIRES"}), S) == []


def test_the_labs_own_earnings_field_comes_before_the_cache():
    assert cr.event_inside_hold({"earnings_inside_hold": "True"}, "2026-11-27", {"X": "2027-03-01"}, "X", 10.0) is True
    assert cr.event_inside_hold({"earnings_inside_hold": "False"}, "2026-11-27", {"X": "2026-11-30"}, "X", 10.0) is False
    assert cr.event_inside_hold({"earnings_inside_hold": ""}, "2026-11-27", {"X": "2026-11-30"}, "X", 10.0) is True
    assert cr.event_inside_hold({"earnings_inside_hold": ""}, "2026-11-27", {}, "X", 10.0) is None


def test_the_reads_for_a_handoff_are_keyed_by_ledger_id_and_written_beside_it(tmp_path):
    import sqlite3
    db = tmp_path / "prices.sqlite"
    con = sqlite3.connect(db)
    con.execute("create table ohlcv_daily (ticker text, trading_date text, high real, low real, close real, volume real)")
    con.executemany("insert into ohlcv_daily values ('BILL',?,?,?,?,?)", [(b["date"], b["high"], b["low"], b["close"], b["volume"]) for b in PINNED])
    con.commit(); con.close()
    rows = [{"ticker": "BILL", "direction": "CALL", "lb_ledger_id": "2026-11-27_BILL_CALL", "signal_price": "50", "anticipated_level": "55",
             "anticipated_sessions_q50": "10", "earnings_inside_hold": "False"}]
    ranked = {"BILL": {"iv_vs_rv_range_252d": "0.0", "atm_iv_30d": "0.07", "hv_30d": "0.5"}}
    by = cr.reads_for_handoff_rows(rows, session=PINNED[-1]["date"], ranked=ranked, price_db=db, reports={}, settings=S)
    states = {r["id"]: r["state"] for r in by["2026-11-27_BILL_CALL"]["reads"]}
    assert states["R1_PINNED_PRICE"] == "FIRES"
    csv_path, json_path = cr.write_files(by, tmp_path, "2026-11-27", "R1")
    assert csv_path.name == "contradiction_reads_2026-11-27.csv" and json_path.exists()


# ---------------------------------------------------------------- R3 and R5 (ACK 28 Nov 2026, R-D3 "next"): shown, not warned
def walk(n=330, seed=7, drift=0.0, vol=0.02, start=50.0, volume=1_000_000):
    """A random-walk year of daily bars with ordinary volume (deterministic)."""
    import random
    rng, price, out, day = random.Random(seed), start, [], date(2025, 8, 1)
    for i in range(n):
        ret = rng.gauss(drift, vol)
        price *= math.exp(ret)
        out.append({"date": (day + timedelta(days=i)).isoformat(), "high": price * 1.01, "low": price * 0.99, "close": price,
                    "volume": volume * (1.0 + 0.3 * rng.random())})
    return out


def test_heavy_volume_on_a_flat_day_beyond_its_own_year_reads_as_absorption():
    b = walk()
    b[-3]["volume"] = 30_000_000                                     # far beyond anything in its year
    b[-3]["close"] = b[-4]["close"] * 1.0005                         # and a flat day: below its own median absolute return
    r = cr.read_absorption(b, S)
    assert r["id"] == "R3_VOLUME_WITHOUT_MOVEMENT" and r["state"] == "FIRES"
    assert r["days"][0]["date"] == b[-3]["date"] and "holder" in r["hypothesis"] and "breaks out" in r["disproof"]


def test_heavy_volume_with_a_big_move_is_news_not_absorption():
    b = walk()
    b[-3]["volume"] = 30_000_000
    b[-3]["close"] = b[-4]["close"] * 1.12
    assert cr.read_absorption(b, S)["state"] == "QUIET"
    assert cr.read_absorption(walk(), S)["state"] == "QUIET"
    assert cr.read_absorption(walk()[:40], S)["state"] == "NOT_MEASURABLE"


def test_a_name_decoupled_from_its_sector_etf_below_its_own_range_is_read():
    etf = walk(seed=11)
    coupled = [dict(e, close=e["close"] * 1.0) for e in etf]          # moves with the ETF all year
    decoupled = [dict(c) for c in coupled]
    other = walk(seed=99)
    for i in range(len(decoupled) - 60, len(decoupled)):              # the last 60 sessions follow their own path
        decoupled[i]["close"] = other[i]["close"]
    r = cr.read_sector_decoupling(decoupled, etf, "XLK", S)
    assert r["id"] == "R5_DECOUPLED_FROM_SECTOR" and r["state"] == "FIRES"
    assert r["evidence"][0]["value"] < r["evidence"][0]["own_year_min"]
    assert cr.read_sector_decoupling(coupled, etf, "XLK", S)["state"] == "QUIET"


def test_r5_without_a_sector_etf_or_its_bars_is_not_measurable_with_the_reason():
    assert "no sector ETF" in cr.read_sector_decoupling(walk(), [], "", S)["reason"]
    assert "XLK" in cr.read_sector_decoupling(walk(), [], "XLK", S)["reason"]


def test_r3_is_warned_and_r5_stays_shown_as_ack_decided():
    # ACK 28 Nov 2026, after the replay (R3 fired on 10 names, R5 on 85): "warn R3 only".
    assert "R3_VOLUME_WITHOUT_MOVEMENT" in S["warn_reads"] and "R3_VOLUME_WITHOUT_MOVEMENT" not in S["shown_not_warned"]
    assert "R5_DECOUPLED_FROM_SECTOR" in S["shown_not_warned"] and "R5_DECOUPLED_FROM_SECTOR" not in S["warn_reads"]
    b = walk()
    b[-3]["volume"] = 30_000_000
    b[-3]["close"] = b[-4]["close"] * 1.0005
    lines = cr.warn_lines({"ticker": "CVR", "side": "PUT", "reads": [cr.read_absorption(b, S)]}, S)
    assert len(lines) == 1 and lines[0].startswith("CVR PUT reads: R3_VOLUME_WITHOUT_MOVEMENT FIRES") and "must answer" in lines[0]
    assert f"on {b[-3]['date']}" in lines[0] and "x normal volume" in lines[0]
    reads = cr.reads_for_name({"ticker": "X", "side": "CALL", "spot": 50, "target": 55, "sessions_q50": 10, "iv_vs_rv_range_252d": 0.5,
                               "event_inside_hold": False, "sector_etf": "XLK"}, walk(), S, etf_bars=walk(seed=11))
    assert [r["id"] for r in reads] == ["R1_PINNED_PRICE", "R2_PAID_FOR_NEWS", "R3_VOLUME_WITHOUT_MOVEMENT", "R4_TARGET_ODDS",
                                        "R5_DECOUPLED_FROM_SECTOR"]
