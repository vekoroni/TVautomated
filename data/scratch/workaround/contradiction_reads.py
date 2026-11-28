#!/usr/bin/env python3
"""Contradiction reads: where two measures that should agree disagree (contradiction_reads_v1, 28 Nov 2026).

ACK approved 28 Nov 2026 (R-D1 to R-D5; design Enhancements\\CONTRADICTION_READS_DESIGN_20261128.md). Display and human
review only (CLAUDE.md rule 6): a read never changes a gate, score, rank, contract selection or direction. Each read is a
hypothesis with its evidence (measure, value, the ticker's own one-year reference, source), what would prove it wrong, and
a state: FIRES, PARTIAL (the measures that did not confirm are named), QUIET, NOT_MEASURABLE (with the reason), or for R2
EXPLAINED_BY_SCHEDULED_EVENT. R4 is SHOWN, never fires on its own.

    R1 pinned price     a volume shock beyond its own year, a daily range below its own year, IV at or below the lowest
                        realised vol of its year. Example: BILL, 26 Nov run (a likely cash deal near 61.5)
    R2 paid-for news    IV at or above the highest realised vol of its year, with no scheduled event inside the hold
    R4 target odds      the option market's odds of the Lab target by the end of the median time, at the contract's IV
    R3 and R5 come next (R-D3).

Thresholds are the ticker's own extremes over the history window; the windows live in config\\contradiction_reads_v1.json.
Read-only: the price store is opened mode=ro; the run's ranked file, the hand-off and the earnings cache are read.

Run from the repo root (PowerShell), on a hand-off folder:
    venv\\Scripts\\python.exe data\\scratch\\workaround\\contradiction_reads.py --folder data\\scratch\\workaround\\handoff\\lab_<session>
Writes contradiction_reads_<session>.csv and .json into the folder (or --out-folder).
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import math
import os
import sqlite3
import statistics
from datetime import date, timedelta
from pathlib import Path

VERSION = "contradiction_reads_v1"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
AUTHORITY = "DISPLAY_ONLY"
_N = statistics.NormalDist()


def load_settings() -> dict:
    path = next((p / "config" / "contradiction_reads_v1.json" for p in HERE.parents if (p / "config" / "contradiction_reads_v1.json").exists()), None)
    if path is None:
        raise FileNotFoundError("config\\contradiction_reads_v1.json not found")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _n(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _read(read_id: str, state: str, **fields) -> dict:
    return {"id": read_id, "state": state, "authority": AUTHORITY, "version": VERSION, **fields}


# ---------------------------------------------------------------- R1 pinned price
R1_HYPOTHESIS = ("The price is held at a level by an event: likely a cash deal, a peg or a tender. A target beyond the pin is not "
                 "reachable while it holds.")
R1_DISPROOF = ("News or an 8-K shows no deal (check through the mining Bigdata/Quartr link); or the daily range expands back inside "
               "its own one-year range.")


def read_pinned(bars: list[dict], run: dict, settings: dict) -> dict:
    w = settings["windows_sessions"]
    hist, base, look, mean_n = int(w["history"]), int(w["volume_baseline"]), int(w["volume_shock_lookback"]), int(w["range_mean"])
    need = hist + base + look
    evidence, missing = [], []
    if len(bars) < base + look + mean_n + 20:
        return _read("R1_PINNED_PRICE", "NOT_MEASURABLE", reason=f"price bars: {len(bars)} on the store, the read needs at least "
                     f"{base + look + mean_n + 20} (ideally {need})", hypothesis=R1_HYPOTHESIS, disproof=R1_DISPROOF, evidence=[], missing=[])
    bars = bars[-need:]
    vols = [_n(b.get("volume")) or 0.0 for b in bars]
    ranges = [((_n(b["high"]) - _n(b["low"])) / _n(b["close"])) if _n(b.get("close")) else 0.0 for b in bars]
    # (a) volume shock: day volume / median of the prior `base` sessions, the last `look` sessions against the year before them
    ratios = [vols[i] / statistics.median(vols[i - base:i]) if statistics.median(vols[i - base:i]) > 0 else 0.0 for i in range(base, len(vols))]
    recent_ratio, past = max(ratios[-look:]), ratios[:-look]
    shock = recent_ratio > max(past)
    shock_day = bars[base + len(ratios) - look + ratios[-look:].index(recent_ratio)]["date"]
    evidence.append({"measure": "volume_shock", "value": round(recent_ratio, 2), "beyond_own_range": shock,
                     "reference": f"own one-year maximum of daily volume / prior {base}-session median: {max(past):.2f}",
                     "detail": f"largest in the last {look} sessions on {shock_day}", "source": "price store (ohlcv_daily)"})
    # (b) range collapse: mean daily range of the last `mean_n` sessions against every earlier `mean_n`-session mean
    means = [sum(ranges[i - mean_n:i]) / mean_n for i in range(mean_n, len(ranges) + 1)]
    recent_mean, past_means = means[-1], means[:-mean_n]
    collapse = recent_mean < min(past_means)
    pin = sum(_n(b["close"]) for b in bars[-mean_n:]) / mean_n
    evidence.append({"measure": "range_collapse", "value": round(recent_mean * 100, 3), "beyond_own_range": collapse,
                     "reference": f"own one-year minimum of the {mean_n}-session mean daily range: {min(past_means) * 100:.3f}%",
                     "detail": f"closes average {pin:.2f} over the last {mean_n} sessions", "source": "price store (ohlcv_daily)"})
    # (c) IV against the ticker's own realised-vol range (the run's measure)
    position = _n(run.get("iv_vs_rv_range_252d"))
    if position is None:
        missing.append("iv_against_realised_range: not on the run's files for this name")
        below = None
    else:
        below = position <= 0.0
        evidence.append({"measure": "iv_against_realised_range", "value": position, "beyond_own_range": below,
                         "reference": "0 = ATM IV at or below the lowest 21-session realised vol of its own year",
                         "detail": f"ATM IV {run.get('atm_iv_30d')}, 30-day realised {run.get('hv_30d')}",
                         "source": "run options_candidates_ranked.csv (iv_vs_rv_range_252d)"})
    missing += [f"{e['measure']}: within its own one-year range" for e in evidence if e["beyond_own_range"] is False]
    confirmed = sum(1 for e in evidence if e["beyond_own_range"])
    state = "FIRES" if confirmed == 3 else "PARTIAL" if confirmed == 2 else "QUIET"
    return _read("R1_PINNED_PRICE", state, hypothesis=R1_HYPOTHESIS, disproof=R1_DISPROOF, evidence=evidence, missing=missing,
                 pin_level=round(pin, 4))


# ---------------------------------------------------------------- R2 paid-for news
R2_HYPOTHESIS = "Someone is paying for an event we cannot see: IV is at or above anything the stock has realised in a year."
R2_DISPROOF = "A dated event inside the hold is found (news, filing, conference); or IV falls back inside its realised range."


def read_paid_for_news(run: dict, *, event_inside_hold: bool | None, settings: dict) -> dict:
    position = _n(run.get("iv_vs_rv_range_252d"))
    if position is None:
        return _read("R2_PAID_FOR_NEWS", "NOT_MEASURABLE", reason="iv_vs_rv_range_252d not on the run's files for this name",
                     hypothesis=R2_HYPOTHESIS, disproof=R2_DISPROOF, evidence=[], missing=[])
    evidence = [{"measure": "iv_against_realised_range", "value": position, "beyond_own_range": position >= 1.0,
                 "reference": "1 = ATM IV at or above the highest 21-session realised vol of its own year",
                 "detail": f"ATM IV {run.get('atm_iv_30d')}, 30-day realised {run.get('hv_30d')}",
                 "source": "run options_candidates_ranked.csv (iv_vs_rv_range_252d)"}]
    if position < 1.0:
        state, missing = "QUIET", []
    elif event_inside_hold is True:
        state, missing = "EXPLAINED_BY_SCHEDULED_EVENT", []
    elif event_inside_hold is None:
        state, missing = "PARTIAL", ["event schedule not on the files for this name: an unknown schedule is not an empty one"]
    else:
        state, missing = "FIRES", []
    return _read("R2_PAID_FOR_NEWS", state, hypothesis=R2_HYPOTHESIS, disproof=R2_DISPROOF, evidence=evidence, missing=missing)


# ---------------------------------------------------------------- R4 the option market's odds of the target
def read_target_odds(*, spot, target, iv, sessions, side: str) -> dict:
    spot, target, iv, sessions = _n(spot), _n(target), _n(iv), _n(sessions)
    if None in (spot, target, iv, sessions) or spot <= 0 or target <= 0 or iv <= 0 or sessions <= 0:
        return _read("R4_TARGET_ODDS", "NOT_MEASURABLE", reason="spot, target, IV or median time not on the files")
    z = math.log(target / spot) / (iv * math.sqrt(sessions / 252.0))
    odds = _N.cdf(-abs(z)) * 100.0
    beyond = (z > 0) if str(side).upper() == "CALL" else (z < 0)
    return _read("R4_TARGET_ODDS", "SHOWN", sd_moves=round(z, 2), odds_of_reaching_pct=round(odds, 3),
                 basis=(f"lognormal, no drift: the target {target:g} against {spot:g} at IV {iv:.4f} over {sessions:g} sessions is "
                        f"{abs(z):.2f} standard moves {'in' if beyond else 'against'} the thesis direction; odds of finishing beyond it "
                        "at the end of the median time. A fact to set beside other reads, never a verdict on its own."))


def reads_for_name(name: dict, bars: list[dict], settings: dict) -> list[dict]:
    run = {k: name.get(k) for k in ("iv_vs_rv_range_252d", "atm_iv_30d", "hv_30d")}
    out = [read_pinned(bars, run, settings),
           read_paid_for_news(run, event_inside_hold=name.get("event_inside_hold"), settings=settings),
           read_target_odds(spot=name.get("spot"), target=name.get("target"), iv=name.get("atm_iv_30d"), sessions=name.get("sessions_q50"),
                            side=name.get("side") or "")]
    for r in out:
        r["ticker"] = name.get("ticker")
    return out


# ---------------------------------------------------------------- reading the files
def bars_from_store(con: sqlite3.Connection, ticker: str, end: str, count: int) -> list[dict]:
    rows = con.execute("select trading_date, high, low, close, volume from ohlcv_daily where ticker=? and trading_date<=? "
                       "order by trading_date desc limit ?", (ticker, end, count)).fetchall()
    return [{"date": d, "high": h, "low": l, "close": c, "volume": v} for d, h, l, c, v in reversed(rows)]


def earnings_dates(session: str, cache_dir: Path) -> dict[str, str]:
    """Each ticker's next report date as known on or before the session (the latest snapshot not after it)."""
    snaps = sorted(p for p in glob.glob(str(cache_dir / "*.json")) if os.path.basename(p)[:10] <= session)
    if not snaps:
        return {}
    data = json.loads(Path(snaps[-1]).read_text(encoding="utf-8"))
    return {t.upper(): str(v.get("date"))[:10] for t, v in data.items() if isinstance(v, dict) and v.get("date")}


def load_ranked(runs_dir: Path, run_id: str) -> dict[str, dict]:
    ranked_file = Path(runs_dir) / run_id / "options" / "options_candidates_ranked.csv"
    if not ranked_file.exists():
        return {}
    with ranked_file.open(encoding="utf-8") as h:
        return {str(r.get("ticker", "")).upper(): r for r in csv.DictReader(h)}


def event_inside_hold(row: dict, session: str, reports: dict[str, str], ticker: str, sessions: float | None) -> bool | None:
    """The Lab's own earnings_inside_hold first (it owns the fact); the earnings cache only when the Lab left it blank."""
    lab = str(row.get("earnings_inside_hold") or "").strip().lower()
    if lab in ("true", "yes", "1"):
        return True
    if lab in ("false", "no", "0"):
        return False
    report = reports.get(ticker) or str(row.get("earnings_date") or "")[:10] or None
    if not report:
        return None
    if not sessions:
        return None
    horizon = (date.fromisoformat(session) + timedelta(days=int(math.ceil(sessions * 365 / 252)))).isoformat()
    return session <= report <= horizon


def reads_for_handoff_rows(rows: list[dict], *, session: str, ranked: dict, price_db: Path, reports: dict, settings: dict) -> dict:
    """Every read for every hand-off row, keyed by ledger_id. The price store is opened read-only."""
    w = settings["windows_sessions"]
    need = int(w["history"]) + int(w["volume_baseline"]) + int(w["volume_shock_lookback"])
    out = {}
    con = sqlite3.connect(f"file:{Path(price_db).as_posix()}?mode=ro", uri=True)
    try:
        for row in rows:
            ticker, side = str(row.get("ticker") or "").upper(), str(row.get("direction") or "").upper()
            run = ranked.get(ticker, {})
            sessions = _n(row.get("anticipated_sessions_q50"))
            name = {"ticker": ticker, "side": side, "spot": _n(row.get("signal_price")) or _n(run.get("signal_price")),
                    "target": _n(row.get("anticipated_level")), "sessions_q50": sessions,
                    "event_inside_hold": event_inside_hold(row, session, reports, ticker, sessions),
                    **{k: _n(run.get(k)) for k in ("iv_vs_rv_range_252d", "atm_iv_30d", "hv_30d")}}
            key = row.get("lb_ledger_id") or f"{session}_{ticker}_{side}"
            out[key] = {"ticker": ticker, "side": side, "ledger_id": key, "reads": reads_for_name(name, bars_from_store(con, ticker, session, need), settings)}
    finally:
        con.close()
    return out


def warn_lines(entry: dict, settings: dict) -> list[str]:
    """WARN lines for the deep dive to answer: only the reads in warn_reads that fire or are partial (R2 is held back)."""
    lines = []
    for r in entry.get("reads") or []:
        if r["id"] not in settings["warn_reads"] or r["state"] not in ("FIRES", "PARTIAL"):
            continue
        evidence = "; ".join(f"{e['measure']} {e['value']} ({e['reference']})" for e in r.get("evidence") or [])
        missing = f"; not confirmed: {', '.join(r['missing'])}" if r.get("missing") else ""
        lines.append(f"{entry['ticker']} {entry['side']} reads: {r['id']} {r['state']}: {r['hypothesis']} Evidence: {evidence}{missing}. "
                     f"Would prove it wrong: {r['disproof']} The card must answer it.")
    return lines


def summary(entry: dict) -> str:
    parts = [f"{r['id']}={r['state']}" for r in entry.get("reads") or [] if r["state"] in ("FIRES", "PARTIAL")]
    odds = next((r for r in entry.get("reads") or [] if r["id"] == "R4_TARGET_ODDS" and r["state"] == "SHOWN"), None)
    if odds:
        parts.append(f"R4 target odds {odds['odds_of_reaching_pct']}% ({odds['sd_moves']} SD)")
    return "; ".join(parts)


def write_files(by_ledger: dict, out_folder: Path, session: str, run_id: str) -> tuple[Path, Path]:
    out = Path(out_folder)
    out.mkdir(parents=True, exist_ok=True)
    rows = [{"ledger_id": k, "ticker": v["ticker"], "side": v["side"], "reads_summary": summary(v),
             **{r["id"]: r["state"] for r in v["reads"]}} for k, v in by_ledger.items()]
    csv_path, json_path = out / f"contradiction_reads_{session}.csv", out / f"contradiction_reads_{session}.json"
    with csv_path.open("w", newline="", encoding="utf-8") as h:
        writer = csv.DictWriter(h, fieldnames=["ledger_id", "ticker", "side", "reads_summary", "R1_PINNED_PRICE", "R2_PAID_FOR_NEWS", "R4_TARGET_ODDS"],
                                extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    json_path.write_text(json.dumps({"version": VERSION, "authority": AUTHORITY, "session": session, "run_id": run_id, "names": by_ledger},
                                    indent=1, default=str), encoding="utf-8")
    return csv_path, json_path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--folder", required=True, help="hand-off folder (handoff.csv and receipt.json)")
    ap.add_argument("--session", help="decision session YYYY-MM-DD (default: from the folder name)")
    ap.add_argument("--runs-dir", default=str(ROOT / "data" / "output" / "runs"))
    ap.add_argument("--price-db", default=str(ROOT / "data" / "canonical" / "historical_prices.sqlite"))
    ap.add_argument("--earnings-cache", default=str(ROOT / "data" / "cache" / "marketdata_earnings"))
    ap.add_argument("--out-folder")
    a = ap.parse_args(argv)
    folder = Path(a.folder)
    session = a.session or folder.name.replace("lab_", "")
    settings = load_settings()
    run_id = str(json.loads((folder / "receipt.json").read_text(encoding="utf-8-sig")).get("run_id") or "")
    with (folder / "handoff.csv").open(encoding="utf-8-sig") as h:
        handoff = list(csv.DictReader(h))
    by = reads_for_handoff_rows(handoff, session=session, ranked=load_ranked(Path(a.runs_dir), run_id), price_db=Path(a.price_db),
                                reports=earnings_dates(session, Path(a.earnings_cache)), settings=settings)
    csv_path, _ = write_files(by, Path(a.out_folder) if a.out_folder else folder, session, run_id)
    fired = sum(1 for v in by.values() if summary(v) and "=" in summary(v))
    print(f"{VERSION}: {len(by)} names, {fired} with a read firing or partial -> {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
