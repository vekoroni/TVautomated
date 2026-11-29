"""One FRED owner for every macro producer (merged macro design S2.3, ACK 27 Nov 2026).

The FRED monitor (Enhancements/colab/avshunter_fred_monitor_v2_6.py) is the only module that calls FRED for
series histories. It archives each raw API response by content hash and lists it in
``avshunter_fred_series_manifest.csv``. Producers (liquidity monitor, macro module, VIX engine, bond state)
read the same archived observations through this module, so every macro output sees one vintage per series.

Missing is never neutral: a series that is not in the manifest, whose archive is missing, or whose archive
fails its hash raises ``FredStoreUnavailable``; callers report it as MISSING. There is no fallback API call.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_NAME = "avshunter_fred_series_manifest.csv"


class FredStoreUnavailable(RuntimeError):
    """The archived FRED series cannot be read with its integrity intact."""


def default_store_dir() -> Path:
    return Path(os.environ.get("AVSH_FRED_STORE_DIR") or ROOT / "dropbox" / "market_data")


def manifest_rows(store_dir: Path | str | None = None) -> dict[str, dict]:
    path = Path(store_dir or default_store_dir()) / MANIFEST_NAME
    if not path.is_file():
        raise FredStoreUnavailable(f"FRED series manifest missing: {path} (run the FRED monitor fetch first)")
    rows = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig")))
    return {(r.get("series") or "").strip(): r for r in rows if (r.get("series") or "").strip()}


def _observations(row: dict, series: str) -> list[dict]:
    archive = Path(str(row.get("publication_evidence_archive") or "").strip())
    digest = str(row.get("publication_evidence_sha256") or "").strip().lower()
    if not archive.name or not digest:
        raise FredStoreUnavailable(f"{series}: no archived publication evidence in the manifest")
    if not archive.is_file():
        raise FredStoreUnavailable(f"{series}: archived response missing: {archive}")
    data = archive.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise FredStoreUnavailable(f"{series}: archived response fails its hash")
    if archive.suffix.lower() != ".json":
        raise FredStoreUnavailable(f"{series}: archive is not a FRED observations response")
    observations = json.loads(data)
    if not isinstance(observations, list):
        raise FredStoreUnavailable(f"{series}: archive is not an observation list")
    return observations


def load_series(series: str, *, store_dir: Path | str | None = None, start: str | None = None) -> pd.Series:
    """Archived observations of ``series`` up to the monitor's own query end (its session cutoff), as floats.

    FRED's "." placeholders are dropped. ``start`` (YYYY-MM-DD) trims the history; it never extends it.
    """
    rows = manifest_rows(store_dir)
    if series not in rows:
        raise FredStoreUnavailable(f"{series}: not collected by the FRED monitor")
    row = rows[series]
    end = str(row.get("publication_query_end") or "").strip() or None
    points = []
    for obs in _observations(row, series):
        day, value = str(obs.get("date") or ""), obs.get("value")
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(number) or not day or (end and day > end) or (start and day < start):
            continue
        points.append((day, number))
    s = pd.Series([v for _, v in points], index=pd.to_datetime([d for d, _ in points]), dtype="float64", name=series)
    return s.sort_index()


__all__ = ["FredStoreUnavailable", "default_store_dir", "manifest_rows", "load_series", "MANIFEST_NAME"]
