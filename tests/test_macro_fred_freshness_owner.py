"""S2.1 (merged macro design, ACK D-7 27 Nov 2026).

Business rule: config/fred_publication_v1.json is the only owner of FRED publication lag, release
calendars and freshness age. The board's point-in-time alignment and the operating cycle read it through
one adapter; neither keeps its own copy. A series with a publication rule (including the weekly H.10 FX
batch and HY OAS) is assessed; a series without one is reported as unassessed, never guessed.
"""
import json
from pathlib import Path

import pandas as pd
import pytest

from contracts import fred_publication as owner
from macro_board import conditions

ROOT = Path(__file__).resolve().parents[1]


def test_only_the_publication_owner_holds_fred_lag_and_age_rules():
    board = json.loads((ROOT / "macro_board/config/macro_board_config_v1.json").read_text(encoding="utf-8"))
    cycle = json.loads((ROOT / "config/macro_operating_cycle_v1.json").read_text(encoding="utf-8"))
    for key in ("fred_publication_lag_days", "fred_release_calendar", "fred_max_age_days"):
        assert key not in board, f"board config still owns {key}"
    assert "max_age_days" not in cycle, "cycle policy still owns max_age_days"
    assert owner.CONFIG["point_in_time"]["max_age_days"]["daily"] == 6
    assert owner.CONFIG["point_in_time"]["max_age_days"]["weekly"] == 12


def test_daily_series_rule_comes_from_the_owner():
    lag, rule, max_age = owner.point_in_time_rule("DGS10", "daily")
    assert (lag, rule, max_age) == (1, None, 6)


def test_weekly_h10_fx_uses_its_release_calendar_not_a_daily_lag():
    lag, rule, max_age = owner.point_in_time_rule("DEXUSEU", "daily")
    assert lag is None and rule["release"] == "WEEKLY_AFTER_OBSERVATION_WEEK" and max_age == 12


def test_hy_oas_has_a_publication_policy():
    assert owner.has_point_in_time_rule("BAMLH0A0HYM2")
    lag, rule, max_age = owner.point_in_time_rule("BAMLH0A0HYM2", "daily")
    assert lag == 1 and rule is None


def test_a_series_without_a_rule_is_unassessed_not_guessed():
    assert not owner.has_point_in_time_rule("NOT_A_SERIES")
    with pytest.raises(KeyError):
        owner.point_in_time_rule("NOT_A_SERIES", "daily")


def test_board_alignment_reads_the_owner_even_with_an_empty_board_config():
    sessions = pd.DatetimeIndex(["2026-11-23", "2026-11-24", "2026-11-25"])
    fred = pd.DataFrame({"DGS10": [4.92, 4.91, 4.85]}, index=sessions)
    aligned = conditions.fred_point_in_time(fred, "DGS10", "daily", sessions, {})
    # Next-day publication: the 25 Nov session sees the 24 Nov value, never its own print.
    assert aligned.iloc[-1] == pytest.approx(4.91)
