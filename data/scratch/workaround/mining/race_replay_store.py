"""Hold-matched race replayed on the canonical price store (read-only).

Target and stop are converted to multiples of today's ATR14 and re-applied at each past day's own ATR, so calm and
volatile years compare fairly. Target = intraday touch. Stop (ACK 22 Nov 2026, config\trigger_rules_v1.json): intraday by
default, the day's high or low through the stop plus a buffer of 0.25 ATR14; the store holds daily bars, so every result is
labelled "day range, not intraday bars". A day that touches both the target and the stop counts as a stop (the order inside
the day is not known). --stop-basis close keeps the old check, a daily CLOSE beyond the stop, for a card that opts into it.
PUT: trend days are close < MA20 < MA50, target below, stop above. CALL: close > MA20 > MA50, target above, stop below.

Single ticker, straight from the store (always as fresh as the last evening run):
  race_replay_store.py --ticker BILI --side PUT --target 13.11 --stop 16.36 --horizons 4,10
  (--spot defaults to the store's last complete close; --prices <csv> uses a ticker pack file instead of the store)
Batch, every open row of ticker_forecast_log.csv, after the evening run:
  race_replay_store.py --batch
  -> writes guard_rerun_<last store date>.csv next to the log; sessions left = weekdays from the last store bar to target_date.
"""
import argparse, csv, datetime as dt, sqlite3, sys
from pathlib import Path
import numpy as np, pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # ...\workaround, for the one rule owner
import trigger_rules

RULES = trigger_rules.load_rules()

HERE = Path(__file__).resolve().parent                    # ...\data\scratch\workaround\mining
ROOT = HERE.parents[3] if len(HERE.parents) > 3 else HERE  # repo root
DB = ROOT / "data" / "canonical" / "historical_prices.sqlite"

def load_store(ticker, db):
    with sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True) as con:
        p = pd.read_sql_query("SELECT trading_date, open, high, low, close, volume FROM ohlcv_daily "
                              "WHERE bar_status='COMPLETE' AND ticker=? ORDER BY trading_date", con, params=[ticker.upper()])
    if p.empty: raise SystemExit(f"{ticker}: no COMPLETE bars in {db}")
    return p

def replay(p, side, spot, target, stop, horizons, since="2000-01-01", stop_basis=None, buffer_atr=None):
    stop_basis = stop_basis or RULES["stop"]["default_stop_basis"]; intraday = stop_basis != "close"
    buffer_atr = (RULES["stop"]["buffer_atr"] if buffer_atr is None else buffer_atr) if intraday else 0.0
    put = side == "PUT"
    if put and not (target < spot < stop): raise ValueError(f"PUT needs target < spot < stop ({target}, {spot}, {stop})")
    if not put and not (stop < spot < target): raise ValueError(f"CALL needs stop < spot < target ({stop}, {spot}, {target})")
    p = p.sort_values("trading_date").reset_index(drop=True)
    h, l, c, d = p.high.values.astype(float), p.low.values.astype(float), p.close.values.astype(float), p.trading_date.astype(str).values
    n = len(p); tr = np.maximum.reduce([h - l, np.abs(h - np.roll(c, 1)), np.abs(l - np.roll(c, 1))]); tr[0] = h[0] - l[0]
    atrp = pd.Series(tr).rolling(14).mean().values / c
    ma20, ma50 = pd.Series(c).rolling(20).mean().values, pd.Series(c).rolling(50).mean().values
    a_now = atrp[-1]; tA = abs(target - spot) / spot / a_now; sA = abs(stop - spot) / spot / a_now
    trend = (lambda i: c[i] < ma20[i] < ma50[i]) if put else (lambda i: c[i] > ma20[i] > ma50[i])
    sA = sA + buffer_atr                                    # the stop acts at the level plus the buffer, in ATR units
    res = {"bars": n, "first": d[0], "last": d[-1], "last_close": c[-1], "atr_pct": round(a_now * 100, 2),
           "target_atr": round(tA, 2), "stop_atr": round(sA, 2), "stop_basis": stop_basis, "stop_buffer_atr": buffer_atr,
           "stop_evidence": RULES["legacy"]["day_range_label"] if intraday else "close", "rows": []}
    for name, cond in (("trend", trend), ("any", lambda i: True)):
        for HH in horizons:
            idx = [i for i in range(51, n - HH) if cond(i) and d[i] >= since]; r = {"target": 0, "stop": 0, "neither": 0}
            for i in idx:
                T = c[i] * (1 - tA * atrp[i]) if put else c[i] * (1 + tA * atrp[i])
                S = c[i] * (1 + sA * atrp[i]) if put else c[i] * (1 - sA * atrp[i])
                out = "neither"
                for j in range(i + 1, i + HH + 1):
                    hit_t = (l[j] <= T) if put else (h[j] >= T)
                    if intraday: hit_s = (h[j] >= S) if put else (l[j] <= S)   # the day's range through the stop line
                    else: hit_s = (c[j] > S) if put else (c[j] < S)           # close basis: a daily close beyond the stop
                    if hit_s and (intraday or not hit_t): out = "stop"; break  # both in one day: order unknown, counted as a stop
                    if hit_t: out = "target"; break
                r[out] += 1
            N = len(idx)
            res["rows"].append({"days": name, "H": HH, "n": N, **{k: (round(v / N, 3) if N else None) for k, v in r.items()},
                                "flag": "n<20 intelligence only" if 0 < N < 20 else ("no cases" if N == 0 else "")})
    return res

def show(t, side, res, since):
    print(f"{t} {side} | bars {res['bars']} {res['first']}..{res['last']} (last close {res['last_close']}) | ATR14 {res['atr_pct']}% | "
          f"target {res['target_atr']} ATR, stop {res['stop_atr']} ATR | since {since}")
    for r in res["rows"]:
        lab = ("trend day (" + ("down" if side == "PUT" else "up") + ")") if r["days"] == "trend" else "any day"
        body = "" if not r["n"] else ": " + " / ".join(f"{k} {r[k]:.0%}" for k in ("target", "stop", "neither"))
        print(f"  {lab:16s} H={r['H']:2d} n={r['n']}{body}  {r['flag']}")

def sessions_left(last_bar, target_date):
    a = np.datetime64(last_bar) + np.timedelta64(1, "D"); b = np.datetime64(target_date) + np.timedelta64(1, "D")
    return int(np.busday_count(a, b))                     # weekdays; exchange holidays not removed

def batch(log, db, since, out):
    rows = list(csv.DictReader(open(log, newline="", encoding="utf-8")))
    today = dt.date.today().isoformat(); results = []; last_seen = None
    for row in rows:
        if row.get("touched_target") or not row.get("target_date") or row["target_date"] < today: continue   # scored or expired
        t, side = row["ticker"].strip().upper(), row["side"].strip().upper()
        try:
            p = load_store(t, db); spot = float(p.close.iloc[-1]); last = str(p.trading_date.iloc[-1]); last_seen = max(last_seen or last, last)
            tg, sp = float(row["target"]), float(row["stop"])
            if (spot <= tg) if side == "PUT" else (spot >= tg):
                print(f"{t}: last close {spot} is through the target {tg}: TARGET_REACHED_BY_CLOSE"); results.append({"forecast_id": row["forecast_id"], "ticker": t, "side": side, "store_last_bar": last, "spot": spot, "status": "TARGET_REACHED_BY_CLOSE"}); continue
            basis = (row.get("stop_basis") or "").strip() or RULES["stop"]["default_stop_basis"]
            if basis != "close":                          # intraday: every day's range since the forecast was locked, with the buffer
                since_lock = p[p.trading_date.astype(str) > str(row.get("locked_utc") or "")[:10]]
                tr_ = np.maximum.reduce([p.high - p.low, (p.high - p.close.shift()).abs(), (p.low - p.close.shift()).abs()]); atr14 = float(pd.Series(tr_).rolling(14).mean().iloc[-1])
                chk = trigger_rules.stop_check(side, sp, atr14, RULES, day_high=float(since_lock.high.max()) if len(since_lock) else None, day_low=float(since_lock.low.min()) if len(since_lock) else None)
                if chk["hit"]:
                    print(f"{t}: traded through the stop line {chk['line']} (stop {sp}, buffer {RULES['stop']['buffer_atr']} ATR) since {str(row.get('locked_utc'))[:10]}: STOP_TRADED ({chk['evidence']})"); results.append({"forecast_id": row["forecast_id"], "ticker": t, "side": side, "store_last_bar": last, "spot": spot, "stop_basis": basis, "stop_line": chk["line"], "stop_evidence": chk["evidence"], "status": "STOP_TRADED"}); continue
            elif (spot >= sp) if side == "PUT" else (spot <= sp):
                print(f"{t}: last close {spot} is beyond the stop {sp}: STOP_CLOSED"); results.append({"forecast_id": row["forecast_id"], "ticker": t, "side": side, "store_last_bar": last, "spot": spot, "status": "STOP_CLOSED"}); continue
            H = max(1, sessions_left(last, row["target_date"])); card = int(float(row["card_clock_sessions"])) if row.get("card_clock_sessions") else None
            hz = [H] + ([card] if card and card != H else [])
            res = replay(p, side, spot, float(row["target"]), float(row["stop"]), hz, since, stop_basis=basis); show(t, side, res, since)
            tr = next(r for r in res["rows"] if r["days"] == "trend" and r["H"] == H)
            tc = next((r for r in res["rows"] if r["days"] == "trend" and r["H"] == card), None)
            results.append({"forecast_id": row["forecast_id"], "ticker": t, "side": side, "store_last_bar": last, "spot": spot,
                            "target": row["target"], "stop": row["stop"], "target_date": row["target_date"], "sessions_left": H,
                            "tf": tr["target"], "sf": tr["stop"], "neither": tr["neither"], "n": tr["n"], "flag": tr["flag"],
                            "card_clock": card, "card_clock_tf": tc["target"] if tc else None, "card_tf": row.get("card_tf"),
                            "stop_basis": res["stop_basis"], "stop_evidence": res["stop_evidence"], "status": "OK"})
        except (ValueError, SystemExit) as e:
            print(f"{t}: {e}"); results.append({"forecast_id": row["forecast_id"], "ticker": t, "side": side, "status": f"SKIPPED: {e}"})
    if not results: print("no open forecast rows"); return
    out = Path(out) if out else Path(log).with_name(f"guard_rerun_{(last_seen or today)}.csv")
    keys = sorted({k for r in results for k in r}, key=lambda k: list(results[0]).index(k) if k in results[0] else 99)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(results)
    print(f"wrote {out}")

if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--batch", action="store_true"); a.add_argument("--log", default=str(HERE / "ticker_forecast_log.csv")); a.add_argument("--out")
    a.add_argument("--ticker"); a.add_argument("--prices"); a.add_argument("--db", default=str(DB))
    a.add_argument("--side", choices=["PUT", "CALL"]); a.add_argument("--spot", type=float)
    a.add_argument("--target", type=float); a.add_argument("--stop", type=float); a.add_argument("--horizons", default="4,10")
    a.add_argument("--since", default="2021-01-01")
    a.add_argument("--stop-basis", choices=RULES["stop"]["stop_bases"], default=RULES["stop"]["default_stop_basis"],
                   help="intraday (default: the day's range through the stop plus the buffer) or close (opt-in, needs the card's reason)")
    x = a.parse_args()
    if x.batch: batch(x.log, x.db, x.since, x.out); sys.exit()
    if not (x.side and x.target and x.stop and (x.ticker or x.prices)): a.error("single mode needs --ticker or --prices, --side, --target, --stop")
    p = pd.read_csv(x.prices) if x.prices else load_store(x.ticker, x.db)
    spot = x.spot if x.spot else float(p.sort_values("trading_date").close.iloc[-1])
    try: show((x.ticker or Path(x.prices).parent.name).upper(), x.side, replay(p, x.side, spot, x.target, x.stop, [int(v) for v in x.horizons.split(",")], x.since), x.since)
    except ValueError as e: a.error(str(e))
