"""Read-only loaders for the board. Every external file comes back with its as-of time,
age and a freshness status (FRESH / STALE / MISSING) so the page never shows stale or
absent data as if it were current."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import glob
import json
from pathlib import Path
import sqlite3
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def resolve(path: str) -> Path:
    candidate = Path(path)
    return candidate if candidate.is_absolute() else ROOT / candidate


def _connect_read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


# --- prices -------------------------------------------------------------------------------

def load_prices(db: Path, tickers: Sequence[str], start: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(opens, closes, volumes) wide frames for ``tickers``, complete bars only."""
    placeholders = ",".join("?" for _ in tickers)
    with _connect_read_only(db) as connection:
        frame = pd.read_sql_query(
            f"SELECT ticker, trading_date, open, close, volume FROM ohlcv_daily "
            f"WHERE bar_status='COMPLETE' AND trading_date >= ? AND ticker IN ({placeholders})",
            connection, params=[start, *tickers], parse_dates=["trading_date"])
    wide = frame.pivot_table(index="trading_date", columns="ticker", values=["open", "close", "volume"])
    return wide["open"], wide["close"], wide["volume"]


def load_ranges(db: Path, tickers: Sequence[str], start: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(highs, lows) wide frames for ``tickers``, complete bars only: where price actually traded."""
    placeholders = ",".join("?" for _ in tickers)
    with _connect_read_only(db) as connection:
        frame = pd.read_sql_query(
            f"SELECT ticker, trading_date, high, low FROM ohlcv_daily "
            f"WHERE bar_status='COMPLETE' AND trading_date >= ? AND ticker IN ({placeholders})",
            connection, params=[start, *tickers], parse_dates=["trading_date"])
    wide = frame.pivot_table(index="trading_date", columns="ticker", values=["high", "low"])
    return wide["high"], wide["low"]


def _store_fingerprint(db: Path) -> str:
    """Cheap change detector: any write to the store (or its WAL) changes size or mtime."""
    parts = []
    for path in (db, db.with_name(db.name + "-wal")):
        if path.exists():
            stat = path.stat()
            parts.append(f"{path.name}:{stat.st_size}:{stat.st_mtime_ns}")
    return "|".join(parts)


def load_breadth_panel(db: Path, start: str, sessions: pd.DatetimeIndex, cache_dir: Path | None = None,
                       grouped: Mapping | None = None) -> np.ndarray:
    """Session x ticker closes for every ticker in the store (outcome-scorer breadth universe).

    Cached under ``cache_dir`` keyed on the store's row count and latest fetch, so any ingest
    or revision invalidates it. ``grouped`` (board-filled completed sessions, market_prices) adds
    closes the store lacks for the panel's own tickers; the store's values are kept."""
    from .market_prices import merge_breadth
    key = f"{_store_fingerprint(db)}|{start}"
    with _connect_read_only(db) as connection:
        if cache_dir is not None:
            meta, data = cache_dir / "breadth_panel.json", cache_dir / "breadth_panel.npy"
            if meta.exists() and data.exists():
                stored = json.loads(meta.read_text(encoding="utf-8"))
                if stored.get("key") == key:
                    index = pd.DatetimeIndex(pd.to_datetime(stored["sessions"]))
                    frame = pd.DataFrame(np.load(data), index=index, columns=stored.get("tickers"))
                    if grouped:
                        frame = merge_breadth(frame, grouped)
                    return frame.reindex(sessions).to_numpy(dtype=float)
        frame = pd.read_sql_query(
            "SELECT ticker, trading_date, close FROM ohlcv_daily WHERE bar_status='COMPLETE' AND trading_date >= ?",
            connection, params=[start], parse_dates=["trading_date"])
    wide = frame.pivot(index="trading_date", columns="ticker", values="close").sort_index()
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        np.save(cache_dir / "breadth_panel.npy", wide.to_numpy(dtype=float))
        (cache_dir / "breadth_panel.json").write_text(json.dumps(
            {"key": key, "sessions": [str(d.date()) for d in wide.index], "tickers": list(wide.columns)}), encoding="utf-8")
    if grouped:
        wide = merge_breadth(wide, grouped)
    return wide.reindex(sessions).to_numpy(dtype=float)


def load_fred(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    frame = pd.read_csv(path, index_col=0, parse_dates=True)
    return frame.apply(pd.to_numeric, errors="coerce").sort_index()


def load_c12_settings(registry_dir: Path, session: pd.Timestamp):
    """Reuse the outcome scorer's condition settings (one owner of trend/vol/breadth)."""
    from avshunter.config.adapters import load_registry
    from avshunter.c12_outcome.service import condition_settings
    from avshunter.shared.xnys_calendar import is_xnys_session, previous_xnys_session
    day = session.date()
    if not is_xnys_session(day):
        day = previous_xnys_session(day)
    return condition_settings(load_registry(registry_dir).resolve(day))


# --- external macro files ----------------------------------------------------------------

@dataclass
class SourceRead:
    name: str
    path: str
    status: str                      # FRESH | STALE | MISSING | UNREADABLE
    as_of: str | None = None
    age_hours: float | None = None
    data: Any = None
    note: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def file(self) -> Path | None:
        candidate = Path(self.path) if self.path and self.path != "None" else None
        if candidate is not None and not candidate.is_absolute():
            candidate = ROOT / candidate
        return candidate if candidate is not None and candidate.exists() else None

    def public(self) -> dict:
        return {"name": self.name, "path": self.path, "status": self.status, "as_of": self.as_of,
                "age_hours": None if self.age_hours is None else round(self.age_hours, 3), "note": self.note,
                **self.extra}


def _age_hours(stamp: str | None, now: datetime, fallback_path: Path) -> tuple[str | None, float | None]:
    when = None
    if stamp:
        try:
            parsed = pd.Timestamp(stamp)
            when = parsed.tz_localize("UTC") if parsed.tzinfo is None else parsed.tz_convert("UTC")
        except (ValueError, TypeError):
            when = None
    if when is None:
        return None, None
    return when.isoformat(), (pd.Timestamp(now) - when).total_seconds() / 3600.0


def sessions_closed_between(start, end) -> int | None:
    """XNYS session closes in (start, end]; None when the calendar is unavailable."""
    try:
        from avshunter.shared.xnys_calendar import is_xnys_session, session_bounds
    except Exception:  # noqa: BLE001 - calendar unavailable: the hour limit alone decides
        return None
    a, b = pd.Timestamp(start), pd.Timestamp(end)
    a = a.tz_localize("UTC") if a.tzinfo is None else a.tz_convert("UTC")
    b = b.tz_localize("UTC") if b.tzinfo is None else b.tz_convert("UTC")
    count = 0
    for day in pd.date_range(a.date() - pd.Timedelta(days=1), b.date(), freq="D"):
        d = day.date()
        if not is_xnys_session(d):
            continue
        close = pd.Timestamp(session_bounds(d)[1])
        close = close.tz_localize("UTC") if close.tzinfo is None else close.tz_convert("UTC")
        if a < close <= b:
            count += 1
    return count


def freshness(made, now: datetime, max_age_hours: float) -> tuple[str, str]:
    """Two-hour source age in pre/regular/post-market; legacy closed-market policy outside those windows."""
    from contracts.macro_freshness import operational, trading_window
    checked = operational(made, now, legacy_hours=max_age_hours)
    if trading_window(now) or checked["status"] in {"UNKNOWN", "FUTURE_TIMESTAMP"}:
        return checked["status"], checked["reason"]
    when = pd.Timestamp(made)
    when = when.tz_localize("UTC") if when.tzinfo is None else when.tz_convert("UTC")
    age = (pd.Timestamp(now) - when).total_seconds() / 3600.0
    if age < 0:
        return "FUTURE_TIMESTAMP", "source timestamp is in the future"
    if age <= max_age_hours:
        return "FRESH", ""
    missed = sessions_closed_between(when, now)
    if missed == 0:
        return "FRESH", "no US session has closed since it was produced"
    if missed is None:
        return "STALE", f"older than {max_age_hours:g} h"
    return "STALE", f"{missed} US session{'s' if missed != 1 else ''} closed since it was produced; older than {max_age_hours:g} h"


def latest_glob(pattern: str) -> Path | None:
    matches = sorted(glob.glob(str(resolve(pattern))))
    return Path(matches[-1]) if matches else None


def read_json(name: str, path: Path | None, stamp_keys: Sequence[str], max_age_hours: float, now: datetime, *, source_feed: str | None = None) -> SourceRead:
    if path is None or not path.exists():
        return SourceRead(name, str(path), "MISSING", note="file not found")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return SourceRead(name, str(path), "UNREADABLE", note=type(exc).__name__)
    stamp = None
    for key in stamp_keys:
        node: Any = data
        for part in key.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        if node:
            stamp = str(node)
            break
    if source_feed is not None:
        from contracts.macro_feed_delivery import source_observation_time, _stamp
        try:
            if source_feed == "events" and path.resolve() == resolve("dropbox/macro/economic_events_latest.json").resolve():
                # A ledger union contains older event versions with heterogeneous clocks.
                # Use its verified accepted-packet clock, never the latest file write.
                from contracts.macro_intake_integrity import verify_feed
                policy = json.loads(resolve("config/macro_delivery_v1.json").read_text(encoding="utf-8-sig"))
                stamp = verify_feed(ROOT, policy, "events")["source_observation_at_utc"]
            else:
                stamp = source_observation_time(source_feed, data)
            if stamp:
                _stamp(stamp)
        except (ValueError, TypeError, AttributeError, KeyError, OSError) as exc:
            return SourceRead(name, str(path), "INVALID", data=data,
                              note="invalid source observation clock: " + str(exc))
        if not stamp:
            return SourceRead(name, str(path), "STALE", data=data,
                              note="SOURCE_OBSERVATION_TIMESTAMP_MISSING; report date and file time are not evidence cutoffs")
    from contracts.macro_freshness import timestamp, packet_clock
    if name.startswith("LLM macro packet"):
        stamp = packet_clock(data)
    if name == "Bond macro state":
        stamp = data.get("source_observation_at_utc") or data.get("as_of_date")
    if name.startswith("tastytrade futures snapshot"):
        clocks = [r.get("quote_updated_at") for r in data.get("rows", [])
                  if isinstance(r, dict) and timestamp(r.get("quote_updated_at"))]
        stamp = min(clocks, key=timestamp) if clocks else None
    if name.startswith("Overnight capture"):
        # The freshest capture cannot launder older quotes; expose the oldest dated quote.
        clocks = [r.get("last_bar_utc") for rows in (data.get("groups") or {}).values()
                  for r in rows if isinstance(r, dict) and timestamp(r.get("last_bar_utc"))]
        stamp = min(clocks, key=timestamp) if clocks else None
    as_of, age = _age_hours(stamp, now, path) if timestamp(stamp) else (stamp, None)
    status, why = freshness(as_of, now, max_age_hours)
    note = "; ".join(x for x in ("" if stamp else "SOURCE_OBSERVATION_TIMESTAMP_MISSING", why) if x)
    if name.startswith("US Money Index"):
        try:
            from contracts.us_money_index_contract import normalise_us_money_index_sidecar
            checked = normalise_us_money_index_sidecar(data)
            if checked.get("quality_issues"):
                note = "; ".join(filter(None, (note, "PARTIAL_UNVERIFIED: " + "; ".join(checked["quality_issues"])) ))
        except ValueError as error:
            status, note = "INVALID", str(error)
    if isinstance(data, dict) and data.get("macro_health", {}).get("status") in {"DEGRADED", "AVAILABLE_WITH_LIMITATIONS"}:
        note = "; ".join(filter(None, (note, data["macro_health"]["status"] + ": " + ",".join(data["macro_health"]["issues"]))))
    return SourceRead(name, str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path), status, as_of, age, data, note)


def read_csv(name: str, path: Path | None, date_column: str | None, max_age_hours: float, now: datetime) -> SourceRead:
    if path is None or not path.exists():
        return SourceRead(name, str(path), "MISSING", note="file not found")
    try:
        frame = pd.read_csv(path)
    except (OSError, ValueError) as exc:
        return SourceRead(name, str(path), "UNREADABLE", note=type(exc).__name__)
    stamp = None
    if date_column and date_column in frame.columns and not frame.empty:
        stamp = str(frame[date_column].dropna().astype(str).max())
    # A date-only measurement remains dated evidence, not an invented intraday clock.
    from contracts.macro_freshness import timestamp
    as_of, age = _age_hours(stamp, now, path) if timestamp(stamp) else (stamp, None)
    status, why = freshness(as_of, now, max_age_hours)
    rel = str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)
    note = why
    return SourceRead(name, rel, status, stamp or as_of, age, frame, note)


def records(frame: pd.DataFrame | None) -> list[dict]:
    if frame is None or frame.empty:
        return []
    clean = frame.replace({np.nan: None})
    return clean.to_dict(orient="records")


def load_external(config: Mapping, now: datetime) -> dict[str, SourceRead]:
    src, fresh = config["sources"], config["freshness"]
    file_age = float(fresh["external_file_max_age_hours"])
    reads = {
        "macro_packet": read_json("LLM macro packet (macro_intelligence_latest)", resolve(src["macro_packet"]),
                                  ["as_of_utc", "_builder_metadata.built_at"], float(fresh["macro_packet_max_age_hours"]), now),
        "us_money_index": read_json("US Money Index (transmission score)", resolve(src["us_money_index"]),
                                    ["analysis_window.as_of_utc", "analysis_window.generated_utc"],
                                    float(fresh["us_money_index_max_age_hours"]), now),
        "enrichment": read_json("News enrichment delta", resolve(src["enrichment_delta"]), ["as_of_utc"], file_age, now),
        "event_payload": read_json("US economic event payload", latest_glob(src["event_payload_glob"]),
                                   [], 48.0, now, source_feed="events"),
        "bond_state": read_json("Bond macro state", resolve(src["bond_state"]), ["generated_at"], file_age, now),
        "vix_engine": read_csv("VIX engine v3", resolve(src["vix_engine"]), "Date", file_age, now),
        # S5.3 (27 Nov 2026): Cboe VIX-family legs with their own dates, captured for the typed tripwires.
        "vix_term_snapshot": read_csv("Cboe VIX term legs (VIX9D/VIX/VIX3M)", resolve(src["vix_term_snapshot"]) if src.get("vix_term_snapshot") else None,
                                      "as_of", file_age, now),
        # S6 (28 Nov 2026): tastytrade futures rows, each with its own provider quote time and Final settlement.
        "futures_snapshot": read_json("tastytrade futures snapshot (/ES /NQ /RTY /ZN /CL /HG /VX /SR3)",
                                      resolve(src["futures_snapshot"]) if src.get("futures_snapshot") else None,
                                      ["captured_at_utc"], file_age, now),
        "gex": read_csv("Dealer gamma (GEX) SPY/QQQ", resolve(src["gex_proxy"]), "Date", file_age, now),
        "liquidity_monitor": read_csv("Liquidity monitor", resolve(src["liquidity_monitor"]), "Date", file_age, now),
        "macro_filter": read_csv("Fung-Hsieh macro filter", resolve(src["macro_filter_summary"]), "Week", 24 * 8, now),
        "regime_model": read_csv("Colab daily regime model", resolve(src["daily_regime_model"]), "Date", file_age, now),
        "breadth_rsp_spy": read_csv("RSP vs SPY breadth", resolve(src["breadth_rsp_spy"]), "as_of", file_age, now),
        "forward_bias": read_csv("Colab forward bias", latest_glob(src["forward_bias_glob"]), None, file_age, now),
        "economic_prints": read_csv("FRED economic prints", latest_glob(src["economic_prints_glob"]), "date", file_age, now),
        "threshold_flags": read_csv("Series threshold flags", resolve(src["threshold_flags"]), "as_of", file_age, now),
        "overnight": read_json("Overnight capture (since the US close)", latest_glob(src["overnight_glob"]),
                               ["as_of_utc"], float(fresh["overnight_max_age_hours"]), now),
    }
    event_view = resolve("dropbox/macro/economic_events_latest.json")
    if event_view.is_file():
        reads["event_payload"] = read_json("US economic event payload", event_view,
            [], 48.0, now, source_feed="events")
    overlay = resolve("dropbox/macro/macro_advisory_latest.json")
    if overlay.is_file():
        reads["research_delivery"] = read_json("Research feed delivery (observation clocks per feed)", overlay,
            ["as_of_utc"], file_age, now)
    from .research_sources import active_sources
    reads = active_sources(reads, ROOT, now)
    return reads


# --- pipeline proposals (read-only display; the board never re-ranks or gates) -------------

def load_pipeline_proposals(runs_dir: Path, relative_file: str, columns: Sequence[str],
                            tickers: Sequence[str]) -> dict:
    """Rows for ``tickers`` from the newest run that produced ``relative_file``."""
    if not runs_dir.exists():
        return {"status": "MISSING", "rows": {}}
    candidates = sorted((p for p in runs_dir.iterdir() if p.is_dir() and (p / relative_file).exists()),
                        key=lambda p: p.name, reverse=True)
    if not candidates:
        return {"status": "MISSING", "rows": {}}
    run = candidates[0]
    path = run / relative_file
    frame = pd.read_csv(path, low_memory=False)
    key = "ticker" if "ticker" in frame.columns else frame.columns[0]
    keep = [c for c in columns if c in frame.columns]
    subset = frame[frame[key].isin(tickers)].drop_duplicates(subset=[key], keep="first")
    rows = {row[key]: {c: row[c] for c in keep} for row in records(subset[[key, *keep]])}
    modified = pd.Timestamp(path.stat().st_mtime, unit="s", tz="UTC")
    return {"status": "OK", "run_id": run.name, "file": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
            "written_utc": modified.isoformat(timespec="seconds"), "rows": rows}


def load_pipeline_candidates(runs_dir: Path, relative_file: str, columns: Sequence[str], *, sides: Sequence[str],
                             limit: int) -> dict:
    """The newest run's candidates in the pipeline's own ranked order (read-only), CALL/PUT only."""
    if not runs_dir.exists():
        return {"status": "MISSING", "rows": []}
    runs = sorted((p for p in runs_dir.iterdir() if p.is_dir() and (p / relative_file).exists()), key=lambda p: p.name, reverse=True)
    if not runs:
        return {"status": "MISSING", "rows": []}
    path = runs[0] / relative_file
    head = pd.read_csv(path, nrows=0)
    keep = [c for c in ["ticker", *columns] if c in head.columns]
    frame = pd.read_csv(path, usecols=keep, low_memory=False)
    frame["rank"] = range(1, len(frame) + 1)
    frame = frame[frame["canonical_direction"].isin(list(sides))].drop_duplicates(subset=["ticker"], keep="first").head(int(limit))
    modified = pd.Timestamp(path.stat().st_mtime, unit="s", tz="UTC")
    return {"status": "OK", "run_id": runs[0].name, "file": str(path),
            "written_utc": modified.isoformat(timespec="seconds"), "rows": records(frame[["rank", *keep]])}


# --- input archive (reproducible board decisions, R7) -------------------------------------

def archive_inputs(paths: Mapping[str, Path | None], target_dir: Path) -> dict:
    """Content-addressed copy of every input file read this build; returns the manifest."""
    import hashlib
    import shutil
    target_dir.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for name, path in paths.items():
        if path is None or not Path(path).exists():
            manifest[name] = {"path": None if path is None else str(path), "sha256": None}
            continue
        data = Path(path).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        stored = target_dir / f"{digest[:16]}_{Path(path).name}"
        if not stored.exists():
            shutil.copyfile(path, stored)
        manifest[name] = {"path": str(Path(path).relative_to(ROOT)) if Path(path).is_relative_to(ROOT) else str(path),
                          "sha256": digest, "archived_as": stored.name}
    return manifest
