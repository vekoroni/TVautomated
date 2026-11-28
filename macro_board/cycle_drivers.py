"""S4 governed driver readings: policy, inflation, growth/labour (merged macro design, ACK 27 Nov 2026).

Advisory only. Each reading names its inputs, their native period, observation date and freshness under the single
publication owner (config/fred_publication_v1.json); rules, bands and minimums come from the cycle policy
``driver_rules`` with their calibration evidence. A missing or stale input is never a neutral vote, and nothing here
claims a probability, a neutral rate or a priced path.

Each function returns {"state", "status", "inputs": [(series, value, observation_date)], "dimensions", "freshness"}.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from contracts.fred_publication import native_freshness

GOOD = {"LATEST_EXPECTED_RELEASE", "WITHIN_DAILY_AGE"}


def _series(fred: pd.DataFrame, name: str, as_of: str) -> pd.Series:
    if fred is None or name not in getattr(fred, "columns", []):
        return pd.Series(dtype=float)
    s = pd.to_numeric(fred[name], errors="coerce").dropna()
    return s[s.index <= pd.Timestamp(as_of)].sort_index()


def _latest(s: pd.Series):
    return (float(s.iloc[-1]), str(s.index[-1].date())) if len(s) else (None, None)


def _fresh(name: str, s: pd.Series, as_of: str) -> dict:
    if not len(s):
        return {"status": "MISSING", "age_days": None, "limit_days": None}
    return native_freshness(name, s.index[-1], as_of)


def _summary(statuses: list[str]) -> dict:
    if not statuses:
        return {"status": "MISSING", "owner": "config/fred_publication_v1.json native cadence"}
    worst = "STALE" if "STALE" in statuses else "FRESHNESS_UNVERIFIED" if any(s not in GOOD for s in statuses) else "WITHIN_NATIVE_CADENCE"
    return {"status": worst, "owner": "config/fred_publication_v1.json native cadence", "inputs": statuses}


# ── policy ───────────────────────────────────────────────────────────────────

def policy_reading(fred: pd.DataFrame, as_of: str, rules: dict, *, rates_state: str | None = None) -> dict:
    cfg = rules["policy"]
    upper, lower = _series(fred, cfg["upper"], as_of), _series(fred, cfg["lower"], as_of)
    inputs, statuses = [], []
    spreads = {}
    for label, (a, b) in cfg["funding_spreads"].items():
        sa, sb = _series(fred, a, as_of), _series(fred, b, as_of)
        shared = sa.index.intersection(sb.index)
        if len(shared):
            d = shared[-1]
            spreads[label] = round((float(sa.loc[d]) - float(sb.loc[d])) * 100, 2)
            inputs += [(a, float(sa.loc[d]), str(d.date())), (b, float(sb.loc[d]), str(d.date()))]
    dims = {"funding_spreads_bp": spreads, "market_rate_momentum": rates_state or "MISSING",
            "rule": cfg["basis"]}
    if not len(upper) or not len(lower):
        dims["administered_setting"] = {"status": "MISSING", "reason": "dated target range not available; no inference from FEDFUNDS or market yields"}
        return {"state": "MISSING", "status": "MISSING", "inputs": inputs, "dimensions": dims, "freshness": _summary([])}
    fresh_u = _fresh(cfg["upper"], upper, as_of)
    statuses.append(fresh_u["status"])
    changes = upper[upper.diff().fillna(0) != 0]
    last_change = changes.index[-1] if len(changes) else None
    window = (pd.Timestamp(as_of) - last_change).days if last_change is not None else None
    if last_change is not None and window <= int(cfg["target_change_lookback_days"]):
        prior = float(upper[upper.index < last_change].iloc[-1])
        state = "SETTING_RAISED" if float(upper.loc[last_change]) > prior else "SETTING_LOWERED"
    else:
        state = "SETTING_UNCHANGED"
    dims["administered_setting"] = {"upper_pct": float(upper.iloc[-1]), "lower_pct": float(lower.iloc[-1]),
                                    "changed_on": None if last_change is None else str(last_change.date()),
                                    "lookback_days": int(cfg["target_change_lookback_days"]),
                                    "observation_date": str(upper.index[-1].date()), "freshness": fresh_u["status"]}
    inputs = [(cfg["upper"], *_latest(upper)), (cfg["lower"], *_latest(lower))] + inputs
    status = "STALE" if fresh_u["status"] == "STALE" else "OBSERVED"
    return {"state": state, "status": status, "inputs": inputs, "dimensions": dims, "freshness": _summary(statuses)}


# ── inflation ────────────────────────────────────────────────────────────────

def _three_month_annualised(s: pd.Series, need: int):
    monthly = s.resample("MS").last().dropna()
    tail = monthly.iloc[-need:]
    consecutive = len(tail) == need and (tail.index.to_period("M").astype(int).to_series().diff().dropna() == 1).all()
    if not consecutive:
        return None, None
    current = ((tail.iloc[-1] / tail.iloc[-4]) ** 4 - 1) * 100
    prior = ((tail.iloc[-4] / tail.iloc[-7]) ** 4 - 1) * 100
    return float(current), float(prior)


def inflation_reading(fred: pd.DataFrame, as_of: str, rules: dict) -> dict:
    cfg = rules["inflation"]
    need = int(cfg["min_consecutive_monthly"])
    measures, directions, inputs, statuses = {}, [], [], []
    for name, m in cfg["measures"].items():
        s = _series(fred, name, as_of)
        if not len(s):
            measures[name] = {"direction": "MISSING"}
            continue
        fresh = _fresh(name, s, as_of)
        statuses.append(fresh["status"])
        value, day = _latest(s)
        inputs.append((name, value, day))
        if fresh["status"] == "STALE":
            measures[name] = {"direction": "EXCLUDED_STALE", "freshness": "STALE", "observation_date": day}
            continue
        current, prior = _three_month_annualised(s, need)
        if current is None:
            measures[name] = {"direction": "INSUFFICIENT_HISTORY", "freshness": fresh["status"], "observation_date": day,
                              "required_consecutive_months": need}
            continue
        change, band = current - prior, float(m["band_pp"])
        direction = "ACCELERATING" if change > band else "DECELERATING" if change < -band else "STABLE"
        measures[name] = {"direction": direction, "three_month_annualised_pct": round(current, 2),
                          "prior_three_month_annualised_pct": round(prior, 2), "change_pp": round(change, 2),
                          "band_pp": band, "freshness": fresh["status"], "observation_date": day}
        directions.append(direction)
    for name in list(cfg.get("context", [])) + list(cfg.get("expectations", [])):
        s = _series(fred, name, as_of)
        if len(s):
            inputs.append((name, *_latest(s)))
    if not directions:
        state, status = "MISSING", "MISSING"
    elif len(set(directions)) > 1:
        state, status = "MIXED", "OBSERVED"
    else:
        state, status = directions[0], "OBSERVED"
    evidence = "BOTH_CORE_MEASURES" if len(directions) == len(cfg["measures"]) else "PARTIAL_ONE_MEASURE" if directions else "MISSING"
    dims = {"measures": measures, "evidence": evidence, "rule": cfg["basis"],
            "expectations_dimension": {n: _latest(_series(fred, n, as_of))[0] for n in cfg.get("expectations", [])}}
    return {"state": state, "status": status, "inputs": inputs, "dimensions": dims, "freshness": _summary(statuses)}


# ── growth / labour ──────────────────────────────────────────────────────────

def _metric(s: pd.Series, kind: str):
    if kind == "THREE_RELEASE_AVG_CHANGE_VS_PRIOR":
        ch = s.diff().dropna()
        return float(ch.iloc[-3:].mean() - ch.iloc[-6:-3].mean()) if len(ch) >= 6 else None
    if kind == "CHANGE_3M":
        return float(s.iloc[-1] - s.iloc[-4]) if len(s) >= 4 else None
    if kind == "PCT_3M":
        return float((s.iloc[-1] / s.iloc[-4] - 1) * 100) if len(s) >= 4 else None
    if kind == "AVG4_VS_PRIOR_PCT":
        return float((s.iloc[-4:].mean() / s.iloc[-8:-4].mean() - 1) * 100) if len(s) >= 8 else None
    if kind == "SAAR_VS_PRIOR":
        if len(s) < 3:
            return None
        saar = ((s / s.shift(1)) ** 4 - 1) * 100
        return float(saar.iloc[-1] - saar.iloc[-2])
    raise ValueError(f"unknown growth metric {kind}")


def growth_reading(fred: pd.DataFrame, as_of: str, rules: dict) -> dict:
    cfg = rules["growth_labour"]
    votes, metrics, missing, stale, inputs, statuses = {}, {}, [], [], [], []
    for pillar, p in cfg["pillars"].items():
        s = _series(fred, p["series"], as_of)
        if not len(s):
            missing.append(pillar)
            continue
        fresh = _fresh(p["series"], s, as_of)
        statuses.append(fresh["status"])
        inputs.append((p["series"], *_latest(s)))
        if fresh["status"] == "STALE":
            stale.append(pillar)
            continue
        value = _metric(s, p["metric"])
        if value is None:
            missing.append(pillar)
            continue
        band = float(p["band"])
        sign = 1 if value > band else -1 if value < -band else 0
        vote = sign if p["higher_is"] == "IMPROVING" else -sign
        votes[pillar] = vote
        metrics[pillar] = {"metric": p["metric"], "value": round(value, 3), "band": band, "unit": p["unit"],
                           "vote": vote, "observation_date": _latest(s)[1], "freshness": fresh["status"]}
    score = sum(votes.values())
    if len(votes) < int(cfg["min_pillars"]):
        state, status = "INSUFFICIENT_EVIDENCE", "MISSING"
    elif score >= int(cfg["expanding_min_score"]):
        state, status = "EXPANDING", "OBSERVED"
    elif score <= int(cfg["slowing_max_score"]):
        state, status = "SLOWING", "OBSERVED"
    else:
        state, status = "MIXED", "OBSERVED"
    dims = {"votes": votes, "score": score, "pillars": metrics, "missing_pillars": missing, "stale_pillars": stale,
            "rule": "concordance: " + cfg["basis"], "min_pillars": int(cfg["min_pillars"])}
    return {"state": state, "status": status, "inputs": inputs, "dimensions": dims, "freshness": _summary(statuses)}


__all__ = ["policy_reading", "inflation_reading", "growth_reading"]
