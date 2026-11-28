#!/usr/bin/env python3
"""Earnings IV run-up, as pre-registered in EARNINGS_IV_RUNUP_PREREG_20261128.md (frozen; hash in PREREG_FREEZE.txt).

study_status: RESEARCH_ONLY - decision_authority: NONE. Read-only: the Phantom DB is opened with mode=ro, no provider is
called, nothing outside this folder is written. It refuses to start, and stops between tickers (keeping what it has
read), while a pipeline or backfill process runs. The per-ticker extract is cached in .\\cache, so a stopped run resumes.

Run from the repo root (PowerShell):
    venv\\Scripts\\python.exe Enhancements\\earnings_iv_runup\\earnings_iv_runup.py
"""
from __future__ import annotations

import csv
import glob
import hashlib
import json
import math
import os
import pickle
import random
import re
import sqlite3
import statistics
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from avshunter.shared.xnys_calendar import is_xnys_session, previous_xnys_session  # noqa: E402
from domain.option_valuation import valuation_policy  # noqa: E402

PREREG = HERE / "EARNINGS_IV_RUNUP_PREREG_20261128.md"
FREEZE = HERE / "PREREG_FREEZE.txt"
DB = ROOT / "data" / "phantom" / "phantom_history.db"
SNAPS = sorted(glob.glob(str(ROOT / "data" / "cache" / "marketdata_earnings" / "*.json")))
CACHE = HERE / "cache"
NY = ZoneInfo("America/New_York")
SEED, POOL_N, B = 20261128, 400, 10_000
K_MAX, K_PRIMARY, KS = 20, 10, (5, 10, 15, 20)
WINDOW = ("2026-10-01", "2026-11-26")
E2_MIN_DAYS, TOL = 28, {"E1": 7, "E2": 14}
MIN_CONTROLS = 20
QUALIFIED = ("OK", "VENDOR_COMPLETE", "COMPLETE_COMPUTED_EXISTING")
LABEL = {"study_status": "RESEARCH_ONLY", "decision_authority": "NONE"}
BUSY = ("intelligent_orchestrator", "backfill", "phantom_", "run_evening", "run_morning", "finalize_phantom")


# ------------------------------------------------------------------ guards
def prereg_hash() -> str:
    actual = hashlib.sha256(PREREG.read_bytes()).hexdigest()
    frozen = next(l.split()[1] for l in FREEZE.read_text(encoding="utf-8").splitlines() if l.startswith("sha256"))
    if actual != frozen:
        raise SystemExit(f"REFUSED: the pre-registration changed after freezing ({actual[:12]} != {frozen[:12]})")
    return actual


def pipeline_running() -> str | None:
    cmd = ["powershell.exe", "-NoProfile", "-Command",
           "Get-CimInstance Win32_Process -Filter \"Name='python.exe' or Name='pythonw.exe'\" | ForEach-Object { $_.CommandLine }"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout.lower()
    except Exception as error:                     # cannot check = do not read
        return f"process check failed: {error}"
    mine = str(Path(__file__).name).lower()
    for line in out.splitlines():
        if mine in line or " -m pytest" in line:      # a test run reads fixtures, it does not write Phantom
            continue
        for word in BUSY:
            if word in line:
                return line.strip()[:200]
    return None


# ------------------------------------------------------------------ events and schedule
def load_schedule():
    """events: (ticker, date, report_time, stable) from the last snapshot before each date; all_dates: every date seen."""
    known, all_dates = defaultdict(list), defaultdict(set)
    for path in SNAPS:
        snap = os.path.basename(path)[:10]
        data = json.load(open(path, encoding="utf-8"))
        for ticker, v in data.items():
            if not isinstance(v, dict) or not v.get("date"):
                continue
            d = str(v["date"])[:10]
            all_dates[ticker.upper()].add(d)
            if d > snap:
                known[(ticker.upper(), d[:7])].append((snap, d, v.get("report_time") or "UNKNOWN"))
    events = []
    for (ticker, _), obs in known.items():
        last = obs[-1]
        if WINDOW[0] <= last[1] <= WINDOW[1]:
            stable = len(obs) >= 2 and obs[-2][1] == last[1]
            events.append({"ticker": ticker, "report_date": last[1], "report_time": last[2], "stable": stable,
                           "primary": stable and last[2] in ("BEFORE_OPEN", "AFTER_CLOSE")})
    return events, all_dates


def sessions_before(event) -> list[date]:
    """[T-1, T-2, ..., T-20]."""
    d = date.fromisoformat(event["report_date"])
    t1 = d if (event["report_time"] == "AFTER_CLOSE" and is_xnys_session(d)) else previous_xnys_session(d)
    out = [t1]
    while len(out) < K_MAX:
        out.append(previous_xnys_session(out[-1]))
    return out


# ------------------------------------------------------------------ extraction (one ticker at a time)
OCC_DATE = re.compile(r"(\d{6})[CP]\d{8}$")


def _expiry_date(ts, symbol: str = "") -> date:
    """The expiry from the OCC symbol (YYMMDD). Data finding, 28 Nov 2026: Phantom's expiration_ts is stored in two
    conventions (16:00 ET on most dates; 00:00 UTC on some, e.g. 9 and 16 Oct), which reads a day early in New York.
    The symbol is unambiguous; the timestamp is used only when the symbol does not parse."""
    found = OCC_DATE.search(str(symbol or ""))
    if found:
        return datetime.strptime(found.group(1), "%y%m%d").date()
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).astimezone(NY).date()


def _qualified(r) -> bool:
    _, _, _, _, strike, spot, bid, ask, mid, iv, _, gq = r
    if iv is None or not (0.01 <= iv <= 5.0) or not strike or strike <= 0 or not spot or spot <= 0:
        return False
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return False
    if mid is not None and mid > 0 and not (bid - 1e-8 <= mid <= ask + 1e-8):
        return False
    g = str(gq or "")
    return g in QUALIFIED or any(g.startswith(q + ";") for q in QUALIFIED)


def extract(con, ticker: str, dates: list[str]) -> dict:
    """Per (date, expiry): ATM IV (+ one-side flag), the ATM straddle legs, and quotes for every leg symbol on every date."""
    cache = CACHE / f"{ticker}.pkl"
    if cache.exists():
        got = pickle.loads(cache.read_bytes())
        if set(dates) <= set(got["dates"]):
            return got
    rows = []
    q = ("select quote_date, option_symbol, expiration_ts, side, strike, underlying_price, bid, ask, mid, iv, delta, greeks_quality "
         "from chain_snapshots where ticker=? and quote_date=?")
    for d in dates:
        rows.extend(con.execute(q, (ticker, d)).fetchall())
    by = defaultdict(list)
    expiries = defaultdict(set)
    quotes = {}
    for r in rows:
        exp = _expiry_date(r[2], r[1]).isoformat()
        by[(r[0], exp)].append(r)
        expiries[r[0]].add(exp)
    atm, legs = {}, {}
    for (d, exp), rs in by.items():
        qual = [r for r in rs if _qualified(r) and r[10] is not None]
        ivs = {}
        for side in ("call", "put"):
            cand = [r for r in qual if str(r[3]).lower() == side and 0.35 <= abs(r[10]) <= 0.65]
            if cand:
                ivs[side] = min(cand, key=lambda r: abs(abs(r[10]) - 0.5))[9]
        if ivs:
            atm[(d, exp)] = (sum(ivs.values()) / len(ivs), len(ivs) == 1)
        spot = next((r[5] for r in rs if r[5]), None)
        calls = {r[4]: r for r in qual if str(r[3]).lower() == "call"}
        puts = {r[4]: r for r in qual if str(r[3]).lower() == "put"}
        both = sorted(set(calls) & set(puts), key=lambda k: abs(k - spot)) if spot else []
        if both:
            k = both[0]
            c, p = calls[k], puts[k]
            legs[(d, exp)] = {"strike": k, "call": c[1], "put": p[1], "ask": c[7] + p[7], "mid": (c[8] or (c[6] + c[7]) / 2) + (p[8] or (p[6] + p[7]) / 2),
                              "spread": ((c[7] - c[6]) + (p[7] - p[6])) / max((c[6] + c[7] + p[6] + p[7]) / 2, 1e-9),
                              "call_ask": c[7], "put_ask": p[7], "call_mid": (c[6] + c[7]) / 2, "put_mid": (p[6] + p[7]) / 2}
    leg_syms = {s for v in legs.values() for s in (v["call"], v["put"])}
    for r in rows:
        if r[1] in leg_syms and r[6] is not None and r[7] is not None and r[7] >= r[6] >= 0:
            quotes[(r[0], r[1])] = (r[6], r[7], r[8] if r[8] else (r[6] + r[7]) / 2)
    got = {"dates": dates, "atm": atm, "legs": legs, "quotes": quotes, "expiries": {d: sorted(v) for d, v in expiries.items()}}
    CACHE.mkdir(exist_ok=True)
    cache.write_bytes(pickle.dumps(got))
    return got


# ------------------------------------------------------------------ measures
FEE_OPEN = float(valuation_policy()["fee_usd_per_contract_open"]) / 100.0
FEE_CLOSE = float(valuation_policy()["fee_usd_per_contract_close"]) / 100.0


def pick_expiry(x: dict, t1: str, kind: str) -> str | None:
    listed = x["expiries"].get(t1) or []
    d1 = date.fromisoformat(t1)
    if kind == "E1":
        later = [e for e in listed if e > t1]
    else:
        later = [e for e in listed if date.fromisoformat(e) >= d1 + timedelta(days=E2_MIN_DAYS)]
    return later[0] if later else None


def iv_change(x, exp, d_from, d_to):
    a, b = x["atm"].get((d_from, exp)), x["atm"].get((d_to, exp))
    return None if a is None or b is None else (b[0] - a[0]) * 100.0      # vol points


def trade(x, exp, d_in, d_out, legs_kind="straddle"):
    leg = x["legs"].get((d_in, exp))
    if not leg:
        return None
    qc, qp = x["quotes"].get((d_out, leg["call"])), x["quotes"].get((d_out, leg["put"]))
    out = {}
    if qc and qp:
        cost = leg["ask"] + 2 * FEE_OPEN
        out["straddle"] = max(qc[0] + qp[0] - 2 * FEE_CLOSE, 0.0) / cost - 1
        out["straddle_mid"] = (qc[2] + qp[2]) / leg["mid"] - 1 if leg["mid"] > 0 else None
    if qc:
        out["call"] = max(qc[0] - FEE_CLOSE, 0.0) / (leg["call_ask"] + FEE_OPEN) - 1
    if qp:
        out["put"] = max(qp[0] - FEE_CLOSE, 0.0) / (leg["put_ask"] + FEE_OPEN) - 1
    return out or None


def control_expiry(x, t1, dte_event, tol):
    listed = x["expiries"].get(t1) or []
    d1 = date.fromisoformat(t1)
    best = min(listed, key=lambda e: abs((date.fromisoformat(e) - d1).days - dte_event), default=None)
    if best is None or abs((date.fromisoformat(best) - d1).days - dte_event) > tol:
        return None
    return best


def eligible(ctrl_dates: set, t20: str, exp: str) -> bool:
    return not any(t20 <= d <= exp for d in ctrl_dates)


# ------------------------------------------------------------------ statistics
def boot_mean(values_by_cluster: dict, rng: random.Random, stat=None):
    clusters = [v for v in values_by_cluster.values() if v]
    flat = [x for v in clusters for x in v]
    if not flat:
        return None
    stat = stat or (lambda xs: sum(xs) / len(xs))
    point = stat(flat)
    draws = []
    for _ in range(B):
        sample = [x for _ in range(len(clusters)) for x in clusters[rng.randrange(len(clusters))]]
        draws.append(stat(sample))
    draws.sort()
    return point, draws


def summarise(name, pairs_by_cluster, rng, threshold=0.0):
    """pairs_by_cluster: cluster -> list of values. One-sided p for mean > threshold."""
    flat = [x for v in pairs_by_cluster.values() for x in v]
    if not flat:
        return {"test": name, "n": 0, "verdict": "NO_DATA"}
    point, draws = boot_mean(pairs_by_cluster, rng)
    p = (sum(1 for d in draws if d <= threshold) + 1) / (B + 1)
    return {"test": name, "n": len(flat), "clusters": len([v for v in pairs_by_cluster.values() if v]), "mean": point,
            "median": statistics.median(flat), "share_positive": sum(1 for x in flat if x > 0) / len(flat),
            "lo95": draws[int(0.025 * B)], "hi95": draws[int(0.975 * B) - 1], "p": p}


def summarise_ratio(name, a_by, b_by, rng):
    """S = mean(a) / mean(b) over the same events (paired), cluster bootstrap; p for S > 0.5."""
    keys = [k for k in a_by if a_by[k]]
    if not keys:
        return {"test": name, "n": 0, "verdict": "NO_DATA"}
    pairs = {k: list(zip(a_by[k], b_by[k])) for k in keys}
    flat = [p for v in pairs.values() for p in v]
    def s(ps):
        mb = sum(p[1] for p in ps) / len(ps)
        return (sum(p[0] for p in ps) / len(ps)) / mb if mb > 0 else float("nan")
    point = s(flat)
    clusters = list(pairs.values())
    draws = []
    for _ in range(B):
        sample = [p for _ in range(len(clusters)) for p in clusters[rng.randrange(len(clusters))]]
        draws.append(s(sample))
    undefined = sum(1 for d in draws if math.isnan(d))
    valid = sorted(d for d in draws if not math.isnan(d))
    p = (sum(1 for d in valid if d <= 0.5) + undefined + 1) / (B + 1)
    return {"test": name, "n": len(flat), "clusters": len(clusters), "S": point, "mean_late_rise_volpts": sum(p[0] for p in flat) / len(flat),
            "mean_total_rise_volpts": sum(p[1] for p in flat) / len(flat), "lo95": valid[int(0.025 * len(valid))] if valid else None,
            "hi95": valid[int(0.975 * len(valid)) - 1] if valid else None, "draws_undefined": undefined, "p": p}


def bh(results, q):
    tested = sorted((r for r in results if "p" in r), key=lambda r: r["p"])
    m, cutoff = len(tested), 0
    for i, r in enumerate(tested, 1):
        if r["p"] <= q * i / m:
            cutoff = i
    passed = {id(r) for r in tested[:cutoff]}
    return {id(r): id(r) in passed for r in tested}


# ------------------------------------------------------------------ main
def main() -> int:
    digest = prereg_hash()
    busy = pipeline_running()
    if busy:
        print("REFUSED: a pipeline or backfill is running:", busy)
        return 3
    events, all_dates = load_schedule()
    for e in events:
        e["sessions"] = [d.isoformat() for d in sessions_before(e)]
    rng_pool = random.Random(SEED)
    pool = sorted(rng_pool.sample(sorted(all_dates), POOL_N))
    needed = defaultdict(set)
    for e in events:
        needed[e["ticker"]].update(e["sessions"])
    union = sorted({d for e in events for d in e["sessions"]})
    for t in pool:
        needed[t].update(union)
    con = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True, timeout=10)
    data = {}
    tickers = sorted(needed)
    for i, t in enumerate(tickers, 1):
        if i % 100 == 0:
            busy = pipeline_running()
            if busy:
                print(f"STOPPED at {i}/{len(tickers)}: a pipeline or backfill started ({busy}); the cache keeps what was read")
                return 3
            print(f"  read {i}/{len(tickers)}", flush=True)
        data[t] = extract(con, t, sorted(needed[t]))
    con.close()

    rows_out = []
    tests = defaultdict(lambda: defaultdict(list))         # test key -> cluster -> values
    ratio = {kind: (defaultdict(list), defaultdict(list)) for kind in ("E1", "E2")}
    path = {kind: defaultdict(lambda: defaultdict(list)) for kind in ("E1", "E2")}
    coverage = defaultdict(int)
    for e in events:
        x = data[e["ticker"]]
        S = e["sessions"]                                   # S[0] = T-1, S[k-1] = T-k
        t1, t20 = S[0], S[K_MAX - 1]
        sample = "primary" if e["primary"] else "sensitivity"
        coverage[(sample, "events")] += 1
        rec = {"ticker": e["ticker"], "report_date": e["report_date"], "report_time": e["report_time"], "sample": sample, "t1": t1}
        for kind in ("E1", "E2"):
            exp = pick_expiry(x, t1, kind)
            if exp is None:
                coverage[(sample, kind, "no_expiry_at_T-1")] += 1
                continue
            dte = (date.fromisoformat(exp) - date.fromisoformat(t1)).days
            rec[f"{kind}_expiry"], rec[f"{kind}_dte_t1"] = exp, dte
            ctrls = []
            for c in pool:
                if c == e["ticker"]:
                    continue
                ce = control_expiry(data[c], t1, dte, TOL[kind])
                if ce and eligible(all_dates.get(c, set()), t20, ce):
                    ctrls.append((c, ce))
            rec[f"{kind}_controls"] = len(ctrls)
            if len(ctrls) < MIN_CONTROLS:
                coverage[(sample, kind, "under_20_controls")] += 1
                continue

            def excess_iv(d_from, d_to):
                ev = iv_change(x, exp, d_from, d_to)
                if ev is None:
                    return None
                cs = [v for v in (iv_change(data[c], ce, d_from, d_to) for c, ce in ctrls) if v is not None]
                return ev - statistics.median(cs) if len(cs) >= MIN_CONTROLS else None

            for k in KS:
                v = excess_iv(S[k - 1], t1)
                rec[f"{kind}_iv_excess_k{k}"] = v
                if v is not None:
                    tests[(sample, "HE1", kind, k)][e["report_date"]].append(v)
                tr = trade(x, exp, S[k - 1], t1)
                if tr and "straddle" in tr:
                    cts = [trade(data[c], ce, S[k - 1], t1) for c, ce in ctrls]
                    cvals = [ct["straddle"] for ct in cts if ct and "straddle" in ct]
                    if len(cvals) >= MIN_CONTROLS:
                        ex = tr["straddle"] - statistics.median(cvals)
                        rec[f"{kind}_straddle_excess_k{k}"] = ex
                        tests[(sample, "HE3", kind, k)][e["report_date"]].append(ex)
                    for leg in ("call", "put", "straddle_mid"):
                        if tr.get(leg) is not None:
                            rec[f"{kind}_{leg}_return_k{k}"] = tr[leg]
                            tests[(sample, "RAW_" + leg, kind, k)][e["report_date"]].append(tr[leg])
                    rec[f"{kind}_straddle_return_k{k}"] = tr["straddle"]
            late, total = excess_iv(S[4], t1), excess_iv(t20, t1)
            if late is not None and total is not None:
                ratio[kind][0][(sample, e["report_date"])].append(late)
                ratio[kind][1][(sample, e["report_date"])].append(total)
            for j in range(K_MAX - 1, 0, -1):                 # cumulative excess rise from T-20 to T-j
                v = excess_iv(t20, S[j - 1])
                if v is not None:
                    path[kind][sample][j].append(v)
            leg = x["legs"].get((S[K_PRIMARY - 1], exp))
            if leg:
                rec[f"{kind}_spread_t10"] = leg["spread"]
        rows_out.append(rec)

    rng = random.Random(SEED)
    confirm = []
    for kind in ("E1", "E2"):
        confirm.append({**summarise(f"HE1-{kind}", tests[("primary", "HE1", kind, K_PRIMARY)], rng), "hypothesis": "HE1", "expiry": kind})
        a = {k[1]: v for k, v in ratio[kind][0].items() if k[0] == "primary"}
        b = {k[1]: v for k, v in ratio[kind][1].items() if k[0] == "primary"}
        confirm.append({**summarise_ratio(f"HE2-{kind}", a, b, rng), "hypothesis": "HE2", "expiry": kind})
        confirm.append({**summarise(f"HE3-{kind}", tests[("primary", "HE3", kind, K_PRIMARY)], rng), "hypothesis": "HE3", "expiry": kind})
    for q, col in ((0.10, "bh_q010"), (0.05, "bh_q005")):
        flags = bh(confirm, q)
        for r in confirm:
            r[col] = flags.get(id(r))
    for r in confirm:
        if r["hypothesis"] == "HE2":
            he1 = next(c for c in confirm if c["test"] == f"HE1-{r['expiry']}")
            r["he1_passed"] = bool(he1.get("bh_q010"))
            if not r["he1_passed"]:
                r["note"] = "HE1 did not pass: no rise to time (prereg section 4)"
    explore = []
    for (sample, hyp, kind, k), by in sorted(tests.items()):
        if sample == "primary" and hyp in ("HE1", "HE3") and k == K_PRIMARY:
            continue
        explore.append({**summarise(f"{hyp}-{kind}-k{k}-{sample}", by, rng), "exploratory": True})
    for q, col in ((0.10, "bh_q010"), (0.05, "bh_q005")):
        flags = bh(explore, q)
        for r in explore:
            r[col] = flags.get(id(r))
    paths = {kind: {sample: {f"T-{j}": (sum(v) / len(v) if v else None, len(v)) for j, v in sorted(byj.items(), reverse=True)}
                    for sample, byj in path[kind].items()} for kind in ("E1", "E2")}
    out = {**LABEL, "prereg_sha256": digest, "written_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "confirmatory": confirm, "exploratory": explore, "mean_excess_path_volpts_from_T-20": paths,
           "coverage": {"|".join(map(str, k)): v for k, v in coverage.items()}, "pool": pool,
           "fees_usd_per_share": {"open": FEE_OPEN, "close": FEE_CLOSE}}
    (HERE / "EARNINGS_IV_RUNUP_RESULTS_20261128.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    cols = sorted({k for r in rows_out for k in r})
    with open(HERE / "EARNINGS_IV_RUNUP_EVENTS_20261128.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows_out)
    for r in confirm:
        print(json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
