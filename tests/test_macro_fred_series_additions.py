"""S2.2 (merged macro design, ACK D-6 27 Nov 2026).

Business rule: the FRED monitor collects the series the design adds (target range, continuing claims,
credit, curve, bills, funding, repo, policy uncertainty, stress, volatility, energy, core PCE prices and
the Fed's projection), and the single owner records each one's official release and publication rule.
The monitor script runs on import, so its series list is read from source, not by importing it.
"""
import ast
from pathlib import Path

from contracts import fred_publication as owner

ROOT = Path(__file__).resolve().parents[1]
RELEASE_IDS = {  # FRED series/release lookup, 27 Nov 2026
    "DFEDTARU": 101, "DFEDTARL": 101, "CCSA": 180, "BAMLC0A0CM": 209, "BAMLH0A3HYC": 209, "BAMLHE00EHYIOAS": 209,
    "T10Y2Y": 304, "T10Y3M": 304, "DTB3": 18, "DTB4WK": 18, "SOFR30DAYAVG": 483, "OBFR": 375, "RPONTTLD": 379,
    "RPONTSYD": 379, "SRFTSYD": 379, "RRPONTSYAWARD": 379, "KCPRU": 739, "STLFSI4": 187, "ANFCI": 221,
    "VXVCLS": 200, "OVXCLS": 200, "GVZCLS": 200, "VXNCLS": 200, "DCOILWTICO": 212, "DCOILBRENTEU": 212,
    "DDFUELNYH": 212, "DGASNYH": 212, "DHHNGSP": 342, "GASDESW": 183, "PCEPILFE": 54, "FEDTARMD": 326,
    "RSXFS": 9, "PPIACO": 46,  # S4 pillars; October published 17 Nov and 13 Nov 2026
}


def _monitor_series() -> set[str]:
    tree = ast.parse((ROOT / "Enhancements/colab/avshunter_fred_monitor_v2_6.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "FRED_SERIES" for t in node.targets):
            return set(ast.literal_eval(node.value))
    raise AssertionError("FRED_SERIES not found")


def test_the_monitor_collects_every_added_series():
    missing = set(RELEASE_IDS) - _monitor_series()
    assert not missing, f"not collected: {sorted(missing)}"


def test_the_owner_records_each_added_series_release():
    for series, release in RELEASE_IDS.items():
        entry = owner.CONFIG["series"].get(series)
        assert entry, f"{series} missing from the publication owner"
        assert entry["release_id"] == release, series
        assert entry["source_url"] == f"https://fred.stlouisfed.org/series/{series}"


def test_each_added_time_series_has_a_point_in_time_rule():
    pit = owner.CONFIG["point_in_time"]
    for series in RELEASE_IDS:
        if series == "FEDTARMD":
            assert owner.CONFIG["series"][series].get("context_only") is True  # a projection, not an observation
            continue
        assert owner.has_point_in_time_rule(series) or series in pit["period_publication_lag_days"], series


def test_existing_series_are_still_collected():
    assert {"DGS2", "DGS10", "BAMLH0A0HYM2", "SOFR", "EFFR", "IORB", "VIXCLS", "CPIAUCSL", "PCE"} <= _monitor_series()
