"""S0 trust check (merged macro design, ACK 27 Nov 2026).

Business rules: a published macro value is trusted only when it matches its archived source within
the configured tolerance. A value whose source cannot be found or whose archive fails its hash is
UNVERIFIED, never trusted. A value that is missing is reported as MISSING and is not counted as an
accepted value. The check never writes to its inputs.
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest

from contracts import macro_trust_check as tc


def _canonical(observations):
    return json.dumps(observations, sort_keys=True, separators=(",", ":")).encode()


def _write_fred(root: Path, series: dict[str, list[tuple[str, str]]]) -> Path:
    raw_dir = root / "fred_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, points in series.items():
        obs = [{"date": d, "realtime_end": "2026-11-26", "realtime_start": "2026-11-26", "value": v} for d, v in points]
        data = _canonical(obs)
        digest = hashlib.sha256(data).hexdigest()
        path = raw_dir / f"{digest}.json"
        path.write_bytes(data)
        rows.append({"series": name, "publication_evidence_sha256": digest, "publication_evidence_archive": str(path)})
    manifest = root / "fred_manifest.csv"
    with manifest.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["series", "publication_evidence_sha256", "publication_evidence_archive"])
        w.writeheader()
        w.writerows(rows)
    return manifest


def _write_evidence(root: Path, key: str, filename: str, text: str) -> dict:
    data = text.encode("utf-8")
    digest = hashlib.sha256(data).hexdigest()
    folder = root / "evidence" / digest[:2]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (digest + Path(filename).suffix)).write_bytes(data)
    return {"key": key, "filename": filename, "path": str(root / "missing_live_copy" / filename), "sha256": digest}


VOL_CSV = "ticker,name,current_price,obs_date,source\nVIX,VIX,28.29,2026-11-25,CBOE\nVIX3M,VIX3M,26.29,2026-11-25,CBOE\n"


def _config(**tolerance_overrides) -> dict:
    tol = {"yield_pct": {"absolute": 0.01}, "vix_index": {"absolute": 0.05}}
    tol.update(tolerance_overrides)
    return {
        "contract_version": "macro_trust_check_v1",
        "authority": "ADVISORY_ONLY",
        "tolerances": tol,
        "checks": [
            {"check_id": "packet_t10y", "category": "rates", "tolerance": "yield_pct",
             "published": {"artifact": "macro_packet", "path": "extras.rates.t10y"},
             "source": {"kind": "FRED_RAW", "series": "DGS10"}},
            {"check_id": "packet_curve", "category": "rates", "tolerance": "yield_pct",
             "published": {"artifact": "macro_packet", "path": "extras.rates.curve_2y10y"},
             "source": {"kind": "FRED_RAW_DIFFERENCE", "series": "DGS10", "minus": "DGS2"}},
            {"check_id": "packet_vix", "category": "volatility", "tolerance": "vix_index",
             "published": {"artifact": "macro_packet", "path": "vix_spot"},
             "source": {"kind": "INPUT_CSV", "key": "vol_complex_csv", "match": {"ticker": "VIX"}, "column": "current_price",
                        "date_column": "obs_date"}},
        ],
    }


@pytest.fixture()
def world(tmp_path):
    fred = _write_fred(tmp_path, {"DGS10": [("2026-11-23", "4.92"), ("2026-11-24", "4.91"), ("2026-11-27", "4.70")],
                                  "DGS2": [("2026-11-24", "4.63")]})
    vol = _write_evidence(tmp_path, "vol_complex_csv", "vol_complex_20261126_112848.csv", VOL_CSV)
    packet = {"report_date": "2026-11-26", "vix_spot": 28.290000915527344,
              "extras": {"rates": {"t10y": 4.91, "curve_2y10y": 0.28000000000000025}},
              "_builder_metadata": {"input_manifest": {"entries": [vol]}}}
    return {"root": tmp_path, "fred_manifest": fred, "evidence_root": tmp_path / "evidence", "packet": packet}


def _run(world, config=None, packet=None, cutoff="2026-11-26"):
    return tc.run_trust_check(config or _config(), artifacts={"macro_packet": packet or world["packet"]},
                              fred_manifest=world["fred_manifest"], evidence_root=world["evidence_root"],
                              cutoff_date=cutoff)


def _result(report, check_id):
    return next(r for r in report["results"] if r["check_id"] == check_id)


def test_value_matching_its_archived_fred_source_is_trusted(world):
    r = _result(_run(world), "packet_t10y")
    assert r["verdict"] == "TRUSTED"
    assert r["source_value"] == pytest.approx(4.91)
    assert r["source_observation_date"] == "2026-11-24"
    assert r["source_level"] == "PROVIDER_RAW"


def test_source_observation_never_comes_from_after_the_cutoff(world):
    # The archive holds a 27 Nov value; a 26 Nov build may only be compared with what existed by then.
    r = _result(_run(world), "packet_t10y")
    assert r["source_observation_date"] <= "2026-11-26"


def test_value_outside_tolerance_is_untrusted_and_shows_the_gap(world):
    packet = json.loads(json.dumps(world["packet"]))
    packet["extras"]["rates"]["t10y"] = 4.85
    r = _result(_run(world, packet=packet), "packet_t10y")
    assert r["verdict"] == "UNTRUSTED"
    assert r["gap"] == pytest.approx(-0.06)


def test_tolerance_comes_from_configuration_not_code(world):
    packet = json.loads(json.dumps(world["packet"]))
    packet["extras"]["rates"]["t10y"] = 4.93
    assert _result(_run(world, packet=packet), "packet_t10y")["verdict"] == "UNTRUSTED"
    loose = _config(yield_pct={"absolute": 0.05})
    assert _result(_run(world, config=loose, packet=packet), "packet_t10y")["verdict"] == "TRUSTED"


def test_derived_curve_is_checked_against_both_archived_legs(world):
    r = _result(_run(world), "packet_curve")
    assert r["verdict"] == "TRUSTED"
    assert r["source_value"] == pytest.approx(0.28)


def test_captured_input_value_is_trusted_and_labelled_as_capture_level(world):
    r = _result(_run(world), "packet_vix")
    assert r["verdict"] == "TRUSTED"
    assert r["source_level"] == "CAPTURED_INPUT"
    assert r["source_observation_date"] == "2026-11-25"


def test_missing_source_archive_is_unverified_never_trusted(world):
    for path in world["root"].joinpath("fred_raw").glob("*.json"):
        path.unlink()
    report = _run(world)
    assert _result(report, "packet_t10y")["verdict"] == "UNVERIFIED"
    assert _result(report, "packet_curve")["verdict"] == "UNVERIFIED"
    assert _result(report, "packet_vix")["verdict"] == "TRUSTED"


def test_archive_that_fails_its_hash_is_unverified(world):
    for path in world["evidence_root"].rglob("*.csv"):
        path.write_text(VOL_CSV.replace("28.29", "28.29 "), encoding="utf-8")
    assert _result(_run(world), "packet_vix")["verdict"] == "UNVERIFIED"


def test_missing_published_value_is_missing_and_not_an_accepted_value(world):
    packet = json.loads(json.dumps(world["packet"]))
    packet["vix_spot"] = None
    report = _run(world, packet=packet)
    assert _result(report, "packet_vix")["verdict"] == "MISSING"
    vol = report["summary"]["by_category"]["volatility"]
    assert vol["missing"] == 1 and vol["accepted"] == 0


def test_trust_percentage_counts_unverified_as_not_trusted(world):
    for path in world["evidence_root"].rglob("*.csv"):
        path.unlink()
    overall = _run(world)["summary"]["overall"]
    assert overall["trusted"] == 2 and overall["unverified"] == 1
    assert overall["trust_pct"] == pytest.approx(200 / 3)


def test_check_never_writes_to_its_inputs(world):
    before = {p: p.read_bytes() for p in world["root"].rglob("*") if p.is_file()}
    _run(world)
    after = {p: p.read_bytes() for p in world["root"].rglob("*") if p.is_file()}
    assert before == after


def test_a_literal_tolerance_in_a_check_is_refused(world):
    config = _config()
    config["checks"][0]["tolerance"] = 0.01
    with pytest.raises(ValueError, match="tolerance"):
        _run(world, config=config)


def test_shipped_configuration_is_valid_and_advisory():
    config = tc.load_config()
    assert config["authority"] == "ADVISORY_ONLY"
    tc.validate_config(config)
    assert {c["category"] for c in config["checks"]} >= {"rates", "credit", "volatility", "fx"}


def test_treasury_yields_are_checked_against_the_archived_treasury_xml(world, tmp_path):
    # S3.5 (27 Nov 2026): the bond state's yields come from Treasury's daily par yield XML, archived by hash.
    xml = ("<feed><m:properties><d:NEW_DATE>2026-11-25T00:00:00</d:NEW_DATE><d:BC_10YEAR>4.85</d:BC_10YEAR>"
           "</m:properties></feed>").encode()
    digest = hashlib.sha256(xml).hexdigest()
    raw = tmp_path / "treasury" / "raw"
    raw.mkdir(parents=True)
    (raw / f"{digest}.xml").write_bytes(xml)
    bond_state = {"yield_curve": {"yield_10y": 4.85, "data_source": "US_TREASURY_PAR_YIELD",
                                  "treasury_receipt": {"raw_sha256": [digest], "archive_dir": str(raw)}}}
    config = {"contract_version": "macro_trust_check_v1", "authority": "ADVISORY_ONLY",
              "tolerances": {"yield_pct": {"absolute": 0.01}},
              "checks": [{"check_id": "bond_yield_10y", "category": "rates", "tolerance": "yield_pct",
                          "published": {"artifact": "bond_state", "path": "yield_curve.yield_10y"},
                          "source": {"kind": "TREASURY_PAR_RAW", "tenor_field": "BC_10YEAR"}}]}
    report = tc.run_trust_check(config, artifacts={"bond_state": bond_state, "macro_packet": world["packet"]},
                                fred_manifest=world["fred_manifest"], evidence_root=world["evidence_root"],
                                cutoff_date="2026-11-26")
    r = report["results"][0]
    assert r["verdict"] == "TRUSTED" and r["source_level"] == "PROVIDER_RAW"
    assert r["source_observation_date"] == "2026-11-25"


def test_treasury_spread_is_checked_from_two_archived_tenors(world, tmp_path):
    xml = ("<feed><m:properties><d:NEW_DATE>2026-11-25T00:00:00</d:NEW_DATE><d:BC_2YEAR>4.61</d:BC_2YEAR>"
           "<d:BC_10YEAR>4.85</d:BC_10YEAR></m:properties></feed>").encode()
    digest = hashlib.sha256(xml).hexdigest()
    raw = tmp_path / "t2" / "raw"
    raw.mkdir(parents=True)
    (raw / f"{digest}.xml").write_bytes(xml)
    bond_state = {"yield_curve": {"spread_bps": 24.0, "treasury_receipt": {"raw_sha256": [digest], "archive_dir": str(raw)}}}
    config = tc.load_config()
    config["checks"] = [c for c in config["checks"] if c["check_id"] == "bond_spread_2s10s_bps"]
    r = tc.run_trust_check(config, artifacts={"bond_state": bond_state, "macro_packet": world["packet"]},
                           fred_manifest=world["fred_manifest"], evidence_root=world["evidence_root"],
                           cutoff_date="2026-11-26")["results"][0]
    assert r["verdict"] == "TRUSTED" and r["source_value"] == pytest.approx(24.0)
