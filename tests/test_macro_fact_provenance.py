"""S2.6 (merged macro design, CLAUDE.md rule 6b, ACK 27 Nov 2026).

Business rule: every displayed macro fact says what kind of evidence it is (MEASURED, MODEL or LLM), its
unit, and when it was observed. A tripwire measurement carries its own observation date and unit, not
only the board's reference session. An unmapped source is UNCLASSIFIED, never assumed to be measured.
"""
import json
from pathlib import Path

import pandas as pd
import pytest

from macro_board.cycle_evidence import driver_readings, source_kind
from macro_board.operating_cycle import load_policy, run_cycle


@pytest.mark.parametrize("source,kind", [
    ("fred.CPIAUCSL", "MEASURED"), ("liquidity.HY_OAS", "MEASURED"), ("liquidity.HY_Z", "MODEL"),
    ("liquidity.Liquidity_Regime", "MODEL"), ("bond.yield_curve.d2y_5d", "MEASURED"), ("bond.credit_stress", "MODEL"),
    ("bond.zn_futures.rate_regime_signal", "MODEL"), ("packet.extras.credit", "LLM"), ("board.rs_vs_spy_20d", "MEASURED"),
    ("board.conditions.credit", "MODEL"), ("somewhere.new", "UNCLASSIFIED")])
def test_each_fact_source_has_a_declared_kind(source, kind):
    assert source_kind(source, load_policy()) == kind


def test_every_fact_on_a_reading_carries_kind_unit_and_clock():
    payload = {"as_of_session": "2026-11-25", "built_at_utc": "2026-11-26T12:00:00Z",
               "conditions": {"current": {"credit": "WIDENING", "oil": "FALLING"}}, "etfs": {}}
    sources = {"liquidity": {"HY_OAS": 3.72, "HY_Z": 1.9, "Credit_Stress": "WIDE"},
               "fred_latest": {"CPIAUCSL": {"value": 320.0, "observation_date": "2026-10-01"}}}
    readings = driver_readings(payload, sources, load_policy())
    facts = [f for r in readings.values() for f in (r.get("source_values") or [])]
    assert facts
    for f in facts:
        assert f["source_kind"] in ("MEASURED", "MODEL", "LLM"), f
        assert f["unit"]
        assert "observation_date" in f


def test_tripwire_measurements_carry_their_own_date_and_unit(tmp_path):
    idx = pd.to_datetime(["2026-11-23", "2026-11-24", "2026-11-25"])
    prices = pd.DataFrame({"SPY": [100.0, 101.0, 102.0], "QQQ": [1.0, 1.0, 1.0], "IWM": [1.0, 1.0, 1.0]}, index=idx)
    fred = pd.DataFrame({"DGS10": [4.92, 4.91, 4.85]}, index=idx)
    cfg = json.loads((Path(__file__).parents[1] / "macro_board/config/macro_board_config_v1.json").read_bytes())
    payload = {"as_of_session": "2026-11-25", "built_at_utc": "2026-11-26T12:00:00Z", "conditions": {}, "etfs": {}}
    report = run_cycle(payload, opens=prices, closes=prices, fred=fred, raw={}, board_config=cfg,
                       output_dir=tmp_path, policy=load_policy())
    narrative = json.loads(Path(report["narrative"]).read_text(encoding="utf-8"))
    m = narrative["measurements"]
    # S5.1 (27 Nov 2026): tripwire units come from the typed registry, in the v3 contract enum (PERCENT).
    assert m["DGS10"]["observation_date"] == "2026-11-24" and m["DGS10"]["unit"] == "PERCENT"
    assert m["SPY.close"]["observation_date"] == "2026-11-25" and m["SPY.close"]["unit"] == "USD"
    assert narrative["narrative_id"]
