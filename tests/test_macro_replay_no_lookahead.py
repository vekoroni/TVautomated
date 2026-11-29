"""S2.5 (merged macro design, ACK 27 Nov 2026).

Business rule: an as-of (replay) build shows only values that were published by its cutoff. When the
saved FRED history was fetched after the cutoff, each series is limited by its publication rule from the
single owner; a series with no rule is excluded and labelled, never leaked. A live build, whose history
was fetched by the cutoff, keeps the latest values.
"""
import json
from pathlib import Path

import pandas as pd
import pytest

from macro_board.operating_cycle import load_policy, run_cycle


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    import socket

    def forbidden(*args, **kwargs):
        raise AssertionError("No network/provider calls")

    monkeypatch.setattr(socket.socket, "connect", forbidden)


def _run(tmp_path, fetched_at):
    prices = pd.DataFrame({"SPY": [100.0, 101.0]}, index=pd.to_datetime(["2026-10-19", "2026-10-20"]))
    fred = pd.DataFrame({"CPIAUCSL": [320.0, 321.5], "UNKNOWN_SERIES": [1.0, 2.0]},
                        index=pd.to_datetime(["2026-09-01", "2026-10-01"]))
    cfg = json.loads((Path(__file__).parents[1] / "macro_board/config/macro_board_config_v1.json").read_bytes())
    payload = {"as_of_session": "2026-10-20", "built_at_utc": "2026-10-20T21:00:00Z", "conditions": {}, "etfs": {}}
    report = run_cycle(payload, opens=prices, closes=prices, fred=fred, raw={}, board_config=cfg,
                       output_dir=tmp_path, policy=load_policy(), fred_fetched_at_utc=fetched_at)
    narrative = json.loads(Path(report["narrative"]).read_text(encoding="utf-8"))
    return narrative


def _cpi(narrative):
    values = {f["source"]: f for f in narrative["driver_readings"]["inflation"]["source_values"]}
    return values.get("fred.CPIAUCSL")


def test_replay_never_shows_a_value_published_after_its_cutoff(tmp_path):
    # October CPI (dated 1 Oct) was published in November; a 20 Oct replay must show September's.
    cpi = _cpi(_run(tmp_path, "2026-11-26T11:31:00Z"))
    assert cpi["value"] == pytest.approx(320.0)
    assert cpi["observation_date"] == "2026-09-01"


def test_replay_excludes_and_labels_a_series_without_a_publication_rule(tmp_path):
    narrative = _run(tmp_path, "2026-11-26T11:31:00Z")
    excluded = narrative["fred_replay_exclusions"]
    assert excluded["UNKNOWN_SERIES"] == "EXCLUDED_NO_PUBLICATION_RULE_IN_REPLAY"


def test_live_build_fetched_by_its_cutoff_keeps_the_latest_value(tmp_path):
    cpi = _cpi(_run(tmp_path, "2026-10-20T20:00:00Z"))
    assert cpi["observation_date"] == "2026-10-01"


def test_cli_replay_reads_the_fetch_time_from_the_fred_manifest(tmp_path):
    from macro_board.operating_cycle import _fred_fetched_at
    (tmp_path / "avshunter_fred_series_manifest.csv").write_text(
        "series,fetched_utc\nDGS10,2026-11-26T11:31:05Z\nOECD,2026-11-26T11:32:56.274937+00:00\nBAD,\n", encoding="utf-8")
    assert _fred_fetched_at(tmp_path / "avshunter_fred_master.csv") == "2026-11-26T11:32:56Z"


def test_unknown_fetch_time_is_treated_as_now_so_rules_apply(tmp_path):
    from macro_board.operating_cycle import _fred_fetched_at
    assert _fred_fetched_at(tmp_path / "missing_master.csv") > "2026-11-27T00:00:00Z"
