"""S0 macro trust check (merged macro design, ACK 27 Nov 2026). Advisory, read-only.

Compares published macro values with their archived sources:
- PROVIDER_RAW: FRED API responses archived by the FRED monitor (``fred_archive/raw``), located through
  the series manifest and verified by their content hash.
- CAPTURED_INPUT: the input files the macro builder consumed, located through the packet's input
  manifest in the immutable input-evidence archive and verified by their content hash.

Verdicts: TRUSTED (within the configured tolerance), UNTRUSTED (outside it), UNVERIFIED (the source is
missing or fails its hash; never counted as trusted), MISSING (no published value; not an accepted value).
Trust % = trusted / (trusted + untrusted + unverified). Tolerances live in config/macro_trust_check_v1.json.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "macro_trust_check_v1.json"
CONTRACT_VERSION = "macro_trust_check_v1"
SOURCE_KINDS = {"FRED_RAW", "FRED_RAW_DIFFERENCE", "INPUT_CSV", "TREASURY_PAR_RAW"}
VERDICTS = ("TRUSTED", "UNTRUSTED", "UNVERIFIED", "MISSING")
_EPSILON = 1e-9


class SourceUnavailable(Exception):
    """The archived source for a check cannot be found or fails its integrity check."""


def load_config(path: Path | str | None = None) -> dict:
    config = json.loads(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))
    validate_config(config)
    return config


def validate_config(config: Mapping[str, Any]) -> None:
    if config.get("contract_version") != CONTRACT_VERSION:
        raise ValueError("trust check config contract_version mismatch")
    if config.get("authority") != "ADVISORY_ONLY":
        raise ValueError("trust check must stay ADVISORY_ONLY")
    tolerances = config.get("tolerances")
    if not isinstance(tolerances, Mapping) or not tolerances:
        raise ValueError("trust check tolerances missing")
    for name, rule in tolerances.items():
        kinds = [k for k in ("absolute", "relative_pct") if k in rule]
        if len(kinds) != 1 or not _is_number(rule[kinds[0]]) or rule[kinds[0]] < 0:
            raise ValueError(f"tolerance {name} needs exactly one non-negative absolute or relative_pct")
    seen = set()
    for check in config.get("checks") or []:
        cid = check.get("check_id")
        if not isinstance(cid, str) or not cid or cid in seen:
            raise ValueError(f"check_id missing or duplicated: {cid!r}")
        seen.add(cid)
        if not isinstance(check.get("tolerance"), str) or check["tolerance"] not in tolerances:
            raise ValueError(f"{cid}: tolerance must name a configured tolerance, not a literal")
        if not isinstance(check.get("category"), str) or not check["category"]:
            raise ValueError(f"{cid}: category missing")
        published = check.get("published") or {}
        if not isinstance(published.get("artifact"), str) or not isinstance(published.get("path"), str):
            raise ValueError(f"{cid}: published artifact and path required")
        source = check.get("source") or {}
        if source.get("kind") not in SOURCE_KINDS:
            raise ValueError(f"{cid}: unknown source kind {source.get('kind')!r}")
        if source["kind"] == "INPUT_CSV" and not (source.get("key") and source.get("column") and source.get("match")):
            raise ValueError(f"{cid}: INPUT_CSV needs key, match and column")
        if source["kind"] == "TREASURY_PAR_RAW" and not source.get("tenor_field"):
            raise ValueError(f"{cid}: TREASURY_PAR_RAW needs tenor_field")
        if source["kind"] == "FRED_RAW_DIFFERENCE" and not source.get("minus"):
            raise ValueError(f"{cid}: FRED_RAW_DIFFERENCE needs minus")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _get_path(document: Any, dotted: str) -> Any:
    node = document
    for part in dotted.split("."):
        if not isinstance(node, Mapping) or part not in node:
            return None
        node = node[part]
    return node


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _FredArchive:
    def __init__(self, manifest_path: Path | str | None):
        self.index: dict[str, tuple[str, str]] = {}
        self.manifest_sha256 = None
        self._cache: dict[str, list[dict]] = {}
        if manifest_path is None:
            return
        path = Path(manifest_path)
        if not path.is_file():
            return
        raw = path.read_bytes()
        self.manifest_sha256 = _sha256(raw)
        for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
            series = (row.get("series") or "").strip()
            digest = (row.get("publication_evidence_sha256") or "").strip().lower()
            archive = (row.get("publication_evidence_archive") or "").strip()
            if series and digest and archive:
                self.index[series] = (digest, archive)

    def observations(self, series: str) -> list[dict]:
        if series in self._cache:
            return self._cache[series]
        if series not in self.index:
            raise SourceUnavailable(f"{series}: not in FRED series manifest")
        digest, archive = self.index[series]
        path = Path(archive)
        if not path.is_file():
            raise SourceUnavailable(f"{series}: raw archive missing")
        data = path.read_bytes()
        if _sha256(data) != digest:
            raise SourceUnavailable(f"{series}: raw archive fails its hash")
        observations = json.loads(data)
        if not isinstance(observations, list):
            raise SourceUnavailable(f"{series}: raw archive is not an observation list")
        self._cache[series] = observations
        return observations

    def latest_on_or_before(self, series: str, cutoff_date: str) -> tuple[float, str]:
        best = None
        for obs in self.observations(series):
            day, value = str(obs.get("date") or ""), obs.get("value")
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue  # FRED writes "." for a day with no observation
            if not math.isfinite(number) or not day or day > cutoff_date:
                continue
            if best is None or day > best[1]:
                best = (number, day)
        if best is None:
            raise SourceUnavailable(f"{series}: no observation on or before {cutoff_date}")
        return best


def _evidence_rows(entry: Mapping[str, Any], evidence_root: Path | None) -> list[dict]:
    digest = str(entry.get("sha256") or "").lower()
    filename = str(entry.get("filename") or entry.get("path") or "")
    candidates = []
    if evidence_root is not None and digest:
        candidates.append(Path(evidence_root) / digest[:2] / (digest + Path(filename).suffix))
    if entry.get("path"):
        candidates.append(Path(str(entry["path"])))
    for path in candidates:
        if path.is_file():
            data = path.read_bytes()
            if _sha256(data) == digest:
                return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
    if any(p.is_file() for p in candidates):
        raise SourceUnavailable(f"{entry.get('key')}: captured input fails its hash")
    raise SourceUnavailable(f"{entry.get('key')}: captured input not archived")


def _input_entry(artifacts: Mapping[str, Any], source: Mapping[str, Any]) -> Mapping[str, Any]:
    owner = artifacts.get(source.get("manifest_artifact", "macro_packet")) or {}
    entries = (_get_path(owner, "_builder_metadata.input_manifest.entries") or [])
    for entry in entries:
        if entry.get("key") == source["key"]:
            return entry
    raise SourceUnavailable(f"{source['key']}: not in the packet input manifest")


def _treasury_value(source, artifacts, cutoff_date, published_artifact):
    """S3.5: Treasury daily par yield from the XML the bond state archived (hash-verified), latest date <= cutoff."""
    import re
    receipt = _get_path(artifacts.get(published_artifact), "yield_curve.treasury_receipt") or {}
    folder, hashes = receipt.get("archive_dir"), receipt.get("raw_sha256") or []
    if not folder or not hashes:
        raise SourceUnavailable("no Treasury par yield receipt in the bond state")
    best = None
    for digest in hashes:
        path = Path(folder) / f"{digest}.xml"
        if not path.is_file():
            raise SourceUnavailable(f"Treasury XML {digest[:12]} not archived")
        data = path.read_bytes()
        if _sha256(data) != digest:
            raise SourceUnavailable(f"Treasury XML {digest[:12]} fails its hash")
        for block in re.findall(r"<m:properties>(.*?)</m:properties>", data.decode("utf-8", "replace"), re.S):
            day = re.search(r"<d:NEW_DATE[^>]*>([0-9-]{10})", block)
            value = re.search(rf"<d:{source['tenor_field']}[^>]*>([^<]+)<", block)
            if not day or not value or day.group(1) > cutoff_date:
                continue
            try:
                number = float(value.group(1))
            except ValueError:
                continue
            if best is None or day.group(1) > best[1]:
                best = (number, day.group(1))
    if best is None:
        raise SourceUnavailable("no Treasury par yield on or before the cutoff")
    return best


def _source_value(source: Mapping[str, Any], *, fred: _FredArchive, artifacts, evidence_root, cutoff_date,
                  published_artifact=None):
    kind = source["kind"]
    if kind == "TREASURY_PAR_RAW":
        value, day = _treasury_value(source, artifacts, cutoff_date, published_artifact)
        ref = f"US Treasury par yield {source['tenor_field']}"
        if source.get("minus_field"):
            other, other_day = _treasury_value({**source, "tenor_field": source["minus_field"]}, artifacts, cutoff_date,
                                               published_artifact)
            if other_day != day:
                raise SourceUnavailable("Treasury tenors differ in date")
            value, ref = value - other, ref + f" minus {source['minus_field']}"
        return value * float(source.get("scale", 1)), day, "PROVIDER_RAW", ref
    scale = float(source.get("scale", 1))
    if kind == "FRED_RAW":
        value, day = fred.latest_on_or_before(source["series"], cutoff_date)
        return value * scale, day, "PROVIDER_RAW", f"FRED {source['series']}"
    if kind == "FRED_RAW_DIFFERENCE":
        a, day_a = fred.latest_on_or_before(source["series"], cutoff_date)
        b, day_b = fred.latest_on_or_before(source["minus"], cutoff_date)
        if day_a != day_b:
            raise SourceUnavailable(f"{source['series']} and {source['minus']} latest observations differ in date")
        return (a - b) * scale, day_a, "PROVIDER_RAW", f"FRED {source['series']} minus {source['minus']}"
    entry = _input_entry(artifacts, source)
    rows = _evidence_rows(entry, evidence_root)
    match = source["match"]
    hits = [r for r in rows if all((r.get(k) or "").strip() == v for k, v in match.items())]
    if len(hits) != 1:
        raise SourceUnavailable(f"{source['key']}: {len(hits)} rows match {match}")
    try:
        value = float(hits[0][source["column"]])
    except (KeyError, TypeError, ValueError):
        raise SourceUnavailable(f"{source['key']}: column {source['column']} not numeric") from None
    day = (hits[0].get(source["date_column"]) or None) if source.get("date_column") else None
    return value * scale, day, "CAPTURED_INPUT", f"{entry.get('filename')} sha256 {entry.get('sha256')}"


def _within(gap: float, source_value: float, rule: Mapping[str, Any]) -> bool:
    if "absolute" in rule:
        return abs(gap) <= float(rule["absolute"]) + _EPSILON
    return abs(gap) <= float(rule["relative_pct"]) / 100.0 * abs(source_value) + _EPSILON


def _artifact_sha256(document: Any) -> str | None:
    if document is None:
        return None
    return _sha256(json.dumps(document, sort_keys=True, separators=(",", ":"), default=str).encode())


def run_trust_check(config: Mapping[str, Any], *, artifacts: Mapping[str, Any], fred_manifest: Path | str | None,
                    evidence_root: Path | str | None, cutoff_date: str, now: datetime | None = None) -> dict:
    """Return the trust report. Reads only; writes nothing."""
    validate_config(config)
    fred = _FredArchive(fred_manifest)
    root = Path(evidence_root) if evidence_root is not None else None
    results = []
    for check in config["checks"]:
        rule = config["tolerances"][check["tolerance"]]
        published = _get_path(artifacts.get(check["published"]["artifact"]), check["published"]["path"])
        row = {"check_id": check["check_id"], "category": check["category"],
               "published_artifact": check["published"]["artifact"], "published_path": check["published"]["path"],
               "published_value": published if _is_number(published) else None,
               "source_value": None, "source_observation_date": None, "source_level": None, "source_ref": None,
               "gap": None, "tolerance": check["tolerance"], "reason": None}
        if not _is_number(published):
            row.update(verdict="MISSING", reason="no numeric published value")
            results.append(row)
            continue
        try:
            value, day, level, ref = _source_value(check["source"], fred=fred, artifacts=artifacts,
                                                   evidence_root=root, cutoff_date=cutoff_date,
                                                   published_artifact=check["published"]["artifact"])
        except SourceUnavailable as error:
            row.update(verdict="UNVERIFIED", reason=str(error))
            results.append(row)
            continue
        gap = float(published) - value
        row.update(source_value=value, source_observation_date=day, source_level=level, source_ref=ref,
                   gap=round(gap, 10), verdict="TRUSTED" if _within(gap, value, rule) else "UNTRUSTED")
        results.append(row)
    return {
        "contract_version": CONTRACT_VERSION,
        "authority": "ADVISORY_ONLY",
        "checked_at_utc": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cutoff_date": cutoff_date,
        "inputs": {"artifact_sha256": {k: _artifact_sha256(v) for k, v in artifacts.items()},
                   "fred_manifest_sha256": fred.manifest_sha256},
        "results": results,
        "summary": _summary(results),
    }


def _counts(rows: list[dict]) -> dict:
    counts = {v.lower(): sum(1 for r in rows if r["verdict"] == v) for v in VERDICTS}
    accepted = counts["trusted"] + counts["untrusted"] + counts["unverified"]
    counts.update(checked=len(rows), accepted=accepted,
                  trust_pct=(100.0 * counts["trusted"] / accepted) if accepted else None)
    return counts


def _summary(results: list[dict]) -> dict:
    categories = sorted({r["category"] for r in results})
    return {"by_category": {c: _counts([r for r in results if r["category"] == c]) for c in categories},
            "overall": _counts(results)}


__all__ = ["CONTRACT_VERSION", "load_config", "validate_config", "run_trust_check"]
