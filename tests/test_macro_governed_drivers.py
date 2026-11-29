"""S4 (merged macro design, prompt 3 item 1, MAC-03/07/12; ACK 27 Nov 2026).

Business rules:
- Policy has three separate dimensions: the administered setting (from the dated target range, never inferred
  from a monthly average or a falling 2Y), funding spreads in bp, and market-rate momentum (the rates reading).
- Inflation compares current and prior three-month annualised core inflation (CPI and PCE) only with enough
  consecutive monthly observations; the two measures disagreeing is MIXED; expectations are a separate dimension.
- Growth/labour is a disclosed concordance of pillars; a missing or stale pillar is listed, never a neutral vote;
  too few pillars is insufficient evidence.
- Freshness follows each series' native cadence and publication lag (the single owner), so a monthly value released
  on schedule is not stale under a daily rule.
- Bands and minimums are configuration.
"""
import numpy as np
import pandas as pd
import pytest

from macro_board.cycle_drivers import growth_reading, inflation_reading, policy_reading
from macro_board.cycle_evidence import driver_readings
from macro_board.operating_cycle import load_policy

AS_OF = "2026-11-25"


def _monthly(values, end="2026-10-01"):
    idx = pd.date_range(end=end, periods=len(values), freq="MS")
    return pd.Series(values, index=idx, dtype=float)


def _daily(values, end="2026-11-24"):
    idx = pd.bdate_range(end=end, periods=len(values))
    return pd.Series(values, index=idx, dtype=float)


def _fred(**series):
    return pd.concat(series, axis=1)


RULES = load_policy()["driver_rules"]


# ── policy ───────────────────────────────────────────────────────────────────

def test_a_dated_target_increase_reads_raised_with_its_date():
    up = _daily([3.75] * 20 + [4.00] * 10)
    lo = _daily([3.50] * 20 + [3.75] * 10)
    r = policy_reading(_fred(DFEDTARU=up, DFEDTARL=lo, EFFR=_daily([3.88] * 30), IORB=_daily([3.90] * 30),
                             SOFR=_daily([3.94] * 30)), AS_OF, RULES, rates_state="EASING")
    assert r["state"] == "SETTING_RAISED"
    assert r["dimensions"]["administered_setting"]["changed_on"] == str(up.index[20].date())
    assert r["dimensions"]["administered_setting"]["upper_pct"] == 4.0
    assert r["dimensions"]["funding_spreads_bp"] == {"EFFR_minus_IORB": -2.0, "SOFR_minus_IORB": 4.0}
    assert r["dimensions"]["market_rate_momentum"] == "EASING"


def test_no_recent_change_reads_unchanged_since_the_last_change():
    r = policy_reading(_fred(DFEDTARU=_daily([4.0] * 80), DFEDTARL=_daily([3.75] * 80)), AS_OF, RULES)
    assert r["state"] == "SETTING_UNCHANGED"


def test_without_the_target_range_the_setting_is_missing_not_inferred():
    r = policy_reading(_fred(FEDFUNDS=_monthly([3.9] * 6), DGS2=_daily([4.6, 4.5, 4.4])), AS_OF, RULES)
    assert r["state"] == "MISSING" and r["status"] == "MISSING"


# ── inflation ────────────────────────────────────────────────────────────────

def _index_path(monthly_pct):
    level, out = 300.0, []
    for g in monthly_pct:
        level *= 1 + g / 100
        out.append(level)
    return out


def test_core_cpi_and_pce_both_speeding_up_reads_accelerating():
    path = _index_path([0.2] * 4 + [0.25] * 3 + [0.45] * 3)       # 3m annualised rises well beyond both bands
    r = inflation_reading(_fred(CPILFESL=_monthly(path), PCEPILFE=_monthly(path)), AS_OF, RULES)
    assert r["state"] == "ACCELERATING"
    assert r["dimensions"]["measures"]["CPILFESL"]["direction"] == "ACCELERATING"


def test_the_two_core_measures_disagreeing_is_mixed():
    up = _index_path([0.2] * 4 + [0.25] * 3 + [0.45] * 3)
    down = _index_path([0.4] * 4 + [0.45] * 3 + [0.1] * 3)
    r = inflation_reading(_fred(CPILFESL=_monthly(up), PCEPILFE=_monthly(down)), AS_OF, RULES)
    assert r["state"] == "MIXED"


def test_too_short_a_history_is_not_a_trend():
    r = inflation_reading(_fred(CPILFESL=_monthly(_index_path([0.3] * 5))), AS_OF, RULES)
    assert r["state"] == "MISSING"
    assert r["dimensions"]["measures"]["CPILFESL"]["direction"] == "INSUFFICIENT_HISTORY"


def test_a_monthly_value_released_on_schedule_is_not_stale():
    path = _index_path([0.3] * 10)
    r = inflation_reading(_fred(CPILFESL=_monthly(path), PCEPILFE=_monthly(path)), AS_OF, RULES)
    assert r["dimensions"]["measures"]["CPILFESL"]["freshness"] == "LATEST_EXPECTED_RELEASE"
    assert r["status"] == "OBSERVED"


def test_an_overdue_monthly_value_is_stale_and_excluded():
    path = _index_path([0.3] * 10)
    r = inflation_reading(_fred(CPILFESL=_monthly(path, end="2026-07-01")), AS_OF, RULES)
    assert r["dimensions"]["measures"]["CPILFESL"]["freshness"] == "STALE"
    assert r["state"] == "MISSING"


# ── growth / labour ──────────────────────────────────────────────────────────

def _growth_inputs(improving=True):
    s = 1 if improving else -1
    pay = np.cumsum([150 + s * 30 * i for i in range(10)])
    return dict(PAYEMS=_monthly(list(pay)), UNRATE=_monthly([4.5 - s * 0.1 * i for i in range(10)]),
                INDPRO=_monthly(_index_path([s * 0.4] * 10)), RSXFS=_monthly(_index_path([s * 0.6] * 10)),
                NEWORDER=_monthly(_index_path([s * 0.8] * 10)), UMCSENT=_monthly([60 + s * 2.0 * i for i in range(10)]))


def test_broad_improvement_reads_expanding_and_discloses_the_rule():
    r = growth_reading(_fred(**_growth_inputs(True)), AS_OF, RULES)
    assert r["state"] == "EXPANDING"
    assert r["dimensions"]["score"] >= RULES["growth_labour"]["expanding_min_score"]
    assert "concordance" in r["dimensions"]["rule"]


def test_broad_deterioration_reads_slowing():
    assert growth_reading(_fred(**_growth_inputs(False)), AS_OF, RULES)["state"] == "SLOWING"


def test_missing_pillars_are_listed_not_counted_and_too_few_is_insufficient():
    inputs = _growth_inputs(True)
    few = {k: inputs[k] for k in ("PAYEMS", "UNRATE")}
    r = growth_reading(_fred(**few), AS_OF, RULES)
    assert r["state"] == "INSUFFICIENT_EVIDENCE" and r["status"] == "MISSING"
    assert "gdp" in r["dimensions"]["missing_pillars"]
    assert set(r["dimensions"]["votes"]) == {"payrolls", "unemployment"}


# ── wiring ──────────────────────────────────────────────────────────────────

def test_driver_readings_publish_governed_states_with_measured_facts():
    inputs = _growth_inputs(True)
    path = _index_path([0.3] * 10)
    fred = _fred(**inputs, CPILFESL=_monthly(path), PCEPILFE=_monthly(path),
                 DFEDTARU=_daily([4.0] * 80), DFEDTARL=_daily([3.75] * 80))
    payload = {"as_of_session": AS_OF, "built_at_utc": "2026-11-26T12:00:00Z", "conditions": {}, "etfs": {}}
    readings = driver_readings(payload, {"fred_frame": fred}, load_policy())
    assert readings["policy"]["state"] == "SETTING_UNCHANGED"
    assert readings["inflation"]["state"] in ("STABLE", "ACCELERATING", "DECELERATING", "MIXED")
    assert readings["growth_labour"]["state"] == "EXPANDING"
    for key in ("policy", "inflation", "growth_labour"):
        facts = readings[key]["source_values"]
        assert facts and all(f["source_kind"] == "MEASURED" and f["observation_date"] for f in facts)
        assert readings[key]["freshness"]["status"] != "STALE"
