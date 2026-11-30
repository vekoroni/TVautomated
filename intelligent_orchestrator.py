# ============================================================
# AVSHUNTER — intelligent_orchestrator.py
# Version   : v3.2.1
# Built     : 2026-05-03
# Session   : May 2026 pipeline build
# SHA256    : e3ecf6e1e0dee6da
# Changes   : v3.2.1 FIX-WEEKEND-01 — market hours guard now skips block on Saturday/Sunday
# ============================================================
#!/usr/bin/env python3
"""
AVSHUNTER INTELLIGENT ORCHESTRATOR v3.1
======================================

Change (2026-04-29 v2.9 — Trigger Layer Wiring Gap Fix):
- Phase 8.6b added: Trigger Layer CSV enrichment.
  Runs AFTER EIL (Phase 9) so eil_enriched_{run_id}.csv exists.
  Calls trigger_layer.enrich_csv() to write trigger_codes, trigger_count,
  trigger_primary, trigger_quality, trigger_score, trigger_go_eligible,
  trigger_stale, trigger_ev_10d, trigger_ev_sign as flat columns into the
  EIL CSV. EDE now reads these columns directly — fixes the wiring gap
  where EDE saw ede_trigger_count=0 for all signals and sovereign gate
  fired WAIT universally (1470 WAIT, 0 GO, 0 ARMED).
- EDE_ENGINE path corrected: was VANGUARD_DIR/execution_decision_engine.py,
  now BASE_DIR/execution_decision_engine.py. The fixed v4.1.1 is deployed
  to AVSHUNTER-Intelligence root, not the vanguard subdirectory.
- Phase 8.6 (package JSON patching) retained alongside 8.6b — both run.
  Package JSONs still needed by morning validation and EOD candidate engine.
- Phase 1B crash fixed: 'NoneType object has no attribute __dict__'
  Root cause: run_horizon_router() tried to access _sig._raw on a RoutedSignal
  dataclass — _raw was in the input signal dict but never a field on RoutedSignal.
  Fix: build _ticker_to_raw lookup from _signals list before the write loop.
  RoutedSignal fields (ticker, action, size_multiplier, block_reason) accessed
  directly as dataclass attributes — no _raw access anywhere in the write loop.
  Phase 1B now executes correctly and writes horizon CSVs + summary JSON.

Change (2026-04 v2.8 — Downstream Horizon Awareness + MONITOR_ONLY Enforcement):
- All 7 downstream files updated to consume horizon_bucket from Phase 1B router:
    SuperBrain v1.2:        horizon gate before V7 veto — 11-20D → MONITOR_ONLY immediately
                            V4 TRANSITIONAL veto exempt for 1-5D/6-10D chart-confirmed signals
    EIL Runner v4.1:        horizon gate in _process_row — short-circuits 11-20D/blocked
                            horizon_size_multiplier applied to pse_final_size (6-10D=0.70x)
    Enhancement v4.1:       MONITOR_ONLY filtered before Kelly/PSE — not sized
                            horizon_size_multiplier applied to kelly_dollar_risk_adj
    Trade Book Builder:     _is_eligible() horizon safety gate — MONITOR_ONLY never in trades
    EOD Candidate Engine:   build_candidate_manifest() accepts horizon kwargs
                            stamps horizon_bucket/action/size_multiplier onto every candidate
    Morning Validation:     horizon gate skips 11-20D live scoring (MONITOR_ONLY output)
                            horizon_size_multiplier applied to position_size at execution time
    EDE v1.1:               main loop short-circuits 11-20D/blocked before 4-question scoring
                            size_fraction scaled by horizon_size_multiplier for 6-10D
- Orchestrator logging updated: SuperBrain MONITOR_ONLY count, EDE horizon counts,
  Enhancement monitor_only_count, Phase 9B horizon breakdown in run summary
- Phase 9C warning now distinguishes horizon exclusions from genuine no-trade conditions
- generate_report() reads horizon_summary for session-level horizon routing stats

Change (2026-04 v2.7 — Macro Horizon Router + Three-Bucket Signal Routing):
- Phase 1B added: Macro Horizon Router
  Runs after discovery, before Vanguard pipeline.
  Routes each candidate signal to 1-5D / 6-10D / 11-20D bucket based on
  the forward bias stack in the macro contract.
  Business outcome:
    1-5D  (DTE<=5):  GO_SELECTIVE when bullish_prob>=63% — long calls, chart confirmed
    6-10D (DTE6-10): GO_REDUCED when prob>=58% — continuation only, 0.70x size
    11-20D (DTE11+): MONITOR_ONLY when prob<56% — no proactive entries
    PUTS:  blocked unless VIX>22 AND phase D breakdown confirmed
  Writes horizon_1_5d / horizon_6_10d / horizon_11_20d CSVs per run.
  Patches horizon_bucket into superbrain_enriched so EIL + EDE consume it.
  EOD Candidate Engine receives horizon summary for tiered morning validation.
  Requires: macro_horizon_router.py deployed to BASE_DIR.
  NON-CRITICAL: falls back to legacy single-bucket mode if not deployed.
- Config additions: HORIZON_ROUTER, DTE_BUCKET_*, HORIZON_SIZE, PUT_PERMISSION_VIX_THRESHOLD
- orchestrator.py line 1873 fix: BASE_DIR → cfg.BASE_DIR (regime screener)

Change (2026-04 v2.6 — Path Corrections + Phase 4.6):
- VANGUARD_DIR added to OrchestratorConfig as absolute path:
    C:/Users/ACKVerissimo/vanguard/
  This is a separate directory from AVSHUNTER-Intelligence/ — it is the
  standalone actuarial/database layer and must NOT use BASE_DIR.
- ACTUARIAL_CACHE_BUILDER = VANGUARD_DIR / "actuarial_cache_builder.py"
- ACTUARIAL_CACHE_PATH    = VANGUARD_DIR / "data" / "actuarial_cache_v7.parquet"
- EDE_ENGINE corrected from BASE_DIR to VANGUARD_DIR / "execution_decision_engine.py"
- Phase 4.6 wired into evening_workflow: runs after macro normalisation,
  before discovery. Rebuilds the derived cache from the governed v7 snapshot. NON-CRITICAL.
- Actuarial Cache Builder added to optional scripts preflight check.

Change (2026-04 v2.5 — Execution Decision Engine):
- Phase 9.5 added: Execution Decision Engine (EDE)
  Sits between EIL (Phase 9) and Enhancement Layer (Phase 9B).
  Answers four mandatory questions per signal:
    Q1 Is there edge?               → Actuarial composite score
    Q2 Is timing acceptable?        → EIL score gate
    Q3 Is the instrument tradeable? → Options hard gates (spread, delta, breakeven)
    Q4 Is risk acceptable?          → Actuarial confidence + penalty_multiplier
  Outputs per signal: GO / ARMED / ARMED_HALF / BLOCKED + size_fraction for PSE.
  Emits ede_decisions_{run_id}.csv, ede_top_trades_{run_id}.csv, ede_summary.json.
  NON-CRITICAL: enhancement layer runs regardless.
  Config: cfg.EDE_ENGINE  |  Deploy: execution_decision_engine.py to BASE_DIR
  Entry point: run_ede_from_orchestrator()

Change (2026-04-23 v2.4):
- run_superbrain_layer() redesigned for reliable EOD operation:
    • eod_mode=True parameter (default) — evening runs always use EOD mode
    • --eod flag passed to SuperBrain v2.2.0 activating paralysis-fix bypass gates
    • Vanguard fallback: if options_intelligence CSV absent, uses vanguard_signals.csv
    • SuperBrain NEVER skipped due to missing options layer in EOD mode
    • Output validation: logs enriched signal count, warns on 0-signal output
- run_options_intelligence() failure messaging updated to document fallback path
- Evening workflow: run_superbrain_layer(eod_mode=True) explicit call

Change (2026-04-23):
- Phase 11 added: Execution Gate (execution_gate.py)
  Runs inside premarket_workflow() after morning_gate.
  Non-critical — morning workflow continues unaffected if gate errors.
  Applies live-market discipline: spread, delta range, IV ceiling,
  runway feasibility, gamma flip state, breakeven vs runway check.
  Maps campaign/execution verdicts to final_action (BUY_NOW/BUY_SMALL/WAIT/SKIP).
  Output: execution_gated_{run_id}.csv + execution_actionable_{run_id}.csv
          in data/output/runs/{run_id}/trades/

Change (2026-03-08):
- Phase 9 added: Execution Intelligence Layer (EIL)
  Runs after Wall Break Scorer (Phase 8e) in both evening and premarket workflows.
  Non-critical — pipeline continues unaffected if EIL errors.
  Output: eil_enriched_{run_id}.csv in data/output/runs/{run_id}/superbrain/
  EIL is permanently advisory under DOI-1; no environment variable can restore gating.
  Deploy execution_intelligence_runner.py + vanguard/execution/ alongside this file.

Change (2026-03-02):
- Universe preflight gate is now DYNAMIC (min/target/mode), so the pipeline
  does not fail simply because the validated universe shrank (e.g. 1940 tickers).
- Behaviour:
    AUTO (default): FAIL if n < min_universe; WARN (but proceed) if n < target_universe
    SOFT          : FAIL if n < min_universe (ignore target)
    HARD          : FAIL if n < target_universe

Usage examples:
    python intelligent_orchestrator_v2_1.py --evening
    python intelligent_orchestrator_v2_1.py --evening --min_universe 800 --target_universe 2500 --universe_gate_mode AUTO
    python intelligent_orchestrator_v2_1.py --evening --universe_gate_mode HARD --target_universe 3000
    python intelligent_orchestrator_v2_1.py --premarket
"""

import argparse
import csv
import hashlib
import io
import json
import logging
import os
import stat
import zipfile
import re
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone, time as dtime
from pathlib import Path
from typing import TYPE_CHECKING, Any, List, Optional, Tuple

if TYPE_CHECKING:
    from domain.run_planning import RunPlan
from zoneinfo import ZoneInfo

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

try:
    from scripts.macro_quant_packet import (
        build_macro_quant_packet,
        missing_macro_quant_packet,
        write_json,
    )
except Exception:
    from macro_quant_packet import (  # type: ignore
        build_macro_quant_packet,
        missing_macro_quant_packet,
        write_json,
    )

from domain.macro_input_governance import MACRO_AUTHORITY, validate_manifest_lineage
from canonical_data.macro_publication import (
    authoritative_macro_root,
    validate_macro_projection_alignment,
)
from canonical_data.session_clock import session_snapshot

try:
    from contracts.handoff_contract import (
        PRIORITY_MACRO_QUANT,
        build_truth_packet_from_row,
    )
except Exception:
    from handoff_contract import (  # type: ignore
        PRIORITY_MACRO_QUANT,
        build_truth_packet_from_row,
    )

try:
    from msi_runtime import MSI_CONFIG_VERSION, active_flags as _active_msi_flags
except Exception:  # MSI flags are rollout controls and must fail safely off.
    MSI_CONFIG_VERSION = "msi-runtime-unavailable"

    def _active_msi_flags():
        class _DisabledMSI:
            fingerprint = ""

            @staticmethod
            def to_dict():
                return {}

        return _DisabledMSI()

try:
    from contracts.macro_enrichment_delta import (
        SNAPSHOT_NAME,
        pin_macro_enrichment_delta,
        find_macro_enrichment_delta,
        load_macro_enrichment_delta,
        merge_macro_enrichment_delta,
    )
except Exception:
    from macro_enrichment_delta import (  # type: ignore
        SNAPSHOT_NAME,
        pin_macro_enrichment_delta,
        find_macro_enrichment_delta,
        load_macro_enrichment_delta,
        merge_macro_enrichment_delta,
    )

try:
    from contracts.bond_macro_contract import normalise_bond_macro_sidecar
except Exception:
    from bond_macro_contract import normalise_bond_macro_sidecar  # type: ignore

try:
    from contracts.us_money_index_contract import (
        attach_us_money_index,
        load_us_money_index_sidecar,
    )
except Exception:
    from us_money_index_contract import (  # type: ignore
        attach_us_money_index,
        load_us_money_index_sidecar,
    )


def _strict_actuarial_v6_enabled() -> bool:
    return os.environ.get("AVSHUNTER_STRICT_ACTUARIAL_V6", "1").strip().lower() in {
        "1", "true", "yes", "on",
    }


def _macro_core_required() -> bool:
    """Return whether an external macro file is a hard core dependency."""
    return os.environ.get("AVSHUNTER_MACRO_CORE_REQUIRED", "0").strip().lower() in {
        "1", "true", "yes", "on",
    }


def _neutral_macro_payload() -> dict:
    """Build a governed neutral sidecar when standalone macro is unavailable."""
    generated = datetime.now(timezone.utc).isoformat()
    horizon = {
        "direction": "NEUTRAL",
        "bias": "NEUTRAL",
        "bullish_prob_pct": 50.0,
        "go_no_go": "GO_SELECTIVE",
        "size_multiplier": 1.0,
        "confidence": 0,
        "confirm_required": [],
    }
    return {
        "contract_version": "macro_contract_v1_0",
        "schema_version": "macro_advisory_fallback_v1",
        "macro_authority": MACRO_AUTHORITY,
        "generated_at": generated,
        "as_of_utc": generated,
        "report_date": datetime.now(timezone.utc).date().isoformat(),
        "macro_availability": "UNAVAILABLE_NEUTRAL_FALLBACK",
        "macro_capital_authority": "NONE",
        "macro_filter": "ADVISORY_UNAVAILABLE",
        "risk_on_switch": "NEUTRAL",
        "risk_on_off_switch": "NEUTRAL",
        "regime_state": "TRANSITIONAL_NEUTRAL",
        "regime_drift_status": "UNKNOWN",
        "dir_bias": "NEUTRAL",
        "conviction_score": 0.0,
        "macro_conviction": 0.0,
        "liquidity_status": "UNKNOWN",
        "volatility_mode": "UNKNOWN",
        "vix_contango": None,
        "size_multiplier": 1.0,
        "trigger_required": False,
        "horizon_routing": {
            "1_5d": dict(horizon),
            "6_10d": dict(horizon),
            "11_20d": dict(horizon),
        },
        "sector_rotation": {
            "rotation_signal": "UNAVAILABLE",
            "macro_capital_authority": "NONE",
            "sectors": {},
        },
    }


def _ensure_runtime_macro_path(session_id: str, macro_path: Optional[Path]) -> Path:
    """Return the external macro path or create a run-scoped neutral sidecar."""
    if macro_path is not None:
        return macro_path
    fallback = cfg.RUNS_DIR / session_id / "macro_advisory_fallback.json"
    fallback.parent.mkdir(parents=True, exist_ok=True)
    write_json(fallback, _neutral_macro_payload())
    logger.warning(
        "Macro standalone input unavailable — core run continuing with neutral "
        "advisory sidecar: %s",
        fallback,
    )
    return fallback


def _run_scoped_macro_copy(session_id: str, source: Path) -> Path:
    """Keep Evening annotations off the authoritative macro and its projections."""
    target = cfg.RUNS_DIR / session_id / "macro" / "macro_runtime_base.json"
    source = Path(source)
    if source.resolve() == target.resolve():
        return target
    content = source.read_bytes()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if target.read_bytes() != content:
            raise RuntimeError("run-scoped macro already exists with different evidence")
        return target
    temporary = target.with_name(target.name + f".tmp-{os.getpid()}")
    try:
        temporary.write_bytes(content)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


PHASE2_LAYER2_FIELDS = [
    "layer2__state_match_method",
    "layer2__state_match_stage",
    "layer2__state_match_dimensions",
    "layer2__state_match_quality",
    "layer2__state_match_similarity",
    "layer2__state_match_is_exact",
    "layer2__sample_size",
    "layer2__sample_confidence_bucket",
    "layer2__confidence_penalty",
    "layer2__confidence_weight",
    "layer2__preferred_horizon",
    "layer2__matched_state_key",
    "layer2__original_state_key",
    "layer2__fallback_reason",
    "layer2__raw_prob_up_5d",
    "layer2__raw_prob_up_10d",
    "layer2__raw_prob_up_20d",
    "layer2__raw_prob_down_5d",
    "layer2__raw_prob_down_10d",
    "layer2__raw_prob_down_20d",
    "layer2__raw_prob_target_hit",
    "layer2__raw_prob_stop_hit",
    "layer2__raw_expected_return",
    "layer2__raw_expected_drawdown",
    "layer2__raw_expected_time_to_target",
    "layer2__baseline_probability",
    "layer2__adjusted_prob_target_hit",
    "layer2__adjusted_expected_return",
    "layer2__probability_edge",
    "layer2__probability_verdict",
]

# ── Load .env FIRST — before any module reads os.environ ─────────────────────
# All child subprocesses inherit os.environ, so loading here propagates
# POLYGON_API_KEY and MARKETDATA_API_KEY to Discovery, OI, EIL, and Vanguard.
def _load_dotenv_safe() -> None:
    """Load .env from BASE_DIR (repo root). Silent if file absent or dotenv not installed."""
    try:
        from dotenv import load_dotenv
        _env = Path(__file__).resolve().parent / ".env"
        if _env.exists():
            load_dotenv(_env, override=False)  # override=False: real env vars win
            print(f"[ENV] Loaded .env from {_env}")
            # Validate critical keys
            for key in ("POLYGON_API_KEY", "MARKETDATA_API_KEY"):
                if os.environ.get(key):
                    print(f"[ENV] ✅ {key}: set ({len(os.environ[key])} chars)")
                else:
                    print(f"[ENV] ⚠️  {key}: NOT SET — options intelligence and data fetch will fail")
        else:
            print(f"[ENV] .env not found at {_env} — relying on shell environment")
    except ImportError:
        print("[ENV] python-dotenv not installed — relying on shell environment")
        print("[ENV] Install with: pip install python-dotenv")

_load_dotenv_safe()


# ============================================================ LOGGING ========

def setup_logger() -> logging.Logger:
    logger = logging.getLogger("ORCHESTRATOR")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        fmt = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")

        # Console handler — always present
        ch = logging.StreamHandler()
        ch.setFormatter(fmt)
        logger.addHandler(ch)

        # File handler — creates logs\ directory if needed
        try:
            _log_dir = Path(__file__).resolve().parent / "logs"
            _log_dir.mkdir(parents=True, exist_ok=True)
            fh = logging.FileHandler(
                _log_dir / "orchestrator.log",
                mode="a",
                encoding="utf-8",
            )
            fh.setFormatter(fmt)
            logger.addHandler(fh)
        except OSError:
            pass   # log dir not writable — console only, do not abort

    return logger


logger = setup_logger()

# ── v1.1: Module-level sector state — populated after macro JSON load ─────────
# _run() reads these to propagate via env vars to all subprocesses.
# Declared here so _run() can reference them before the main flow sets them.
_sector_bias_map: dict  = {}
_macro_conviction: float = 0.60
_macro_quant_packet: dict = {}
_macro_regime_state: str = ""


# ============================================================ CONFIG =========

class OrchestratorConfig:
    """All paths and thresholds in one place."""

    # Script-relative — correct regardless of which directory the user launches from
    BASE_DIR    = Path(__file__).resolve().parent
    DATA_DIR    = BASE_DIR / "data"
    OUTPUT_DIR  = DATA_DIR / "output"
    RUNS_DIR    = OUTPUT_DIR / "runs"          # per-run subdirectories live here
    ARCHIVE_DIR = DATA_DIR / "archive"
    SCRIPTS_DIR = BASE_DIR / "scripts"
    MACRO_DIR   = BASE_DIR / "dropbox" / "macro"
    MACRO_FILE  = MACRO_DIR / "macro_intelligence_latest.json"  # fixed drop location

    UNIVERSE_FILE = DATA_DIR / "universe" / "polygon_liquid_universe.csv"

    # ── Universe Scanner (Phase 0) ───────────────────────────────────────────
    UNIVERSE_SCANNER_DIR      = OUTPUT_DIR / "universe_scanner"
    UNIVERSE_SCANNER_MANIFEST = OUTPUT_DIR / "universe_scanner" / "scanner_manifest.json"
    UNIVERSE_SCANNER_SCRIPT   = SCRIPTS_DIR / "avshunter_universe_scanner.py"
    SCANNER_MAX_AGE_HOURS     = 24
    # Retired 2026-05-10: raw manual ticker upload is no longer part of
    # normal UAT intake. Catalyst/context rows must enter through
    # dropbox/inputs/catalyst_calendar_latest.csv so the pipeline receives
    # source, date/window, direction, route, and risk context together.
    MANUAL_TICKER_UPLOAD_FILE = BASE_DIR / "dropbox" / "inputs" / "manual_ticker_upload_latest.csv"
    MANUAL_TICKER_MAX_AGE_HOURS = 24

    # Root-level scripts
    DISCOVERY_ULTIMATE = BASE_DIR / "avshunter_discovery_ULTIMATE.py"
    POSITION_TRACKER   = BASE_DIR / "position_lifecycle_tracker.py"
    PREMARKET_INTEL    = BASE_DIR / "premarket_intelligence_ULTIMATE.py"

    # scripts\ subfolder — VANGUARD pipeline
    BUILD_PACKAGES      = SCRIPTS_DIR / "build_packages_from_discovery.py"
    INJECT_MACRO        = SCRIPTS_DIR / "inject_macro_into_packages.py"
    APPLY_MACRO_ENRICHMENT_DISCOVERY = SCRIPTS_DIR / "apply_macro_enrichment_to_discovery.py"
    APPLY_EXTERNAL_INTEL_REVIEW_LANE = SCRIPTS_DIR / "apply_external_intel_review_lane.py"
    BACKFILL_TIMESERIES = SCRIPTS_DIR / "backfill_timeseries_into_packages.py"
    # AVS-PKG-002 P1: the run input manifest (canonical data design v1 s4.1 item 5), written
    # beside the packages after the bars are settled; consumers still read packages.
    BUILD_CANONICAL_MANIFEST = SCRIPTS_DIR / "build_canonical_manifest.py"
    BUILD_COMPLETED_PROFILES = SCRIPTS_DIR / "build_completed_market_profiles.py"
    RUN_VANGUARD        = SCRIPTS_DIR / "run_vanguard_from_packages.py"
    # scripts\ subfolder — Options Intelligence Layer (Phase 8b)
    OPTIONS_INTEL       = SCRIPTS_DIR / "avshunter_options_intelligence.py"
    PHANTOM_DB_PATH     = BASE_DIR / "data" / "phantom" / "phantom_history.db"

    # EV-1.5 — governed advisory computation lane. EV is retained for ranking
    # and outcome analysis but can never grant or deny trade authority.
    EV3_SHADOW_RUNNER   = SCRIPTS_DIR / "run_ev3_shadow_phase.py"
    EV3_AUTHORITY_APPLIER = SCRIPTS_DIR / "apply_ev3_authority.py"
    EV3_BARRIER_CACHE   = Path(os.environ.get(
        "AVSHUNTER_EV3_BARRIER_CACHE",
        r"C:\Users\ACKVerissimo\vanguard\data\ev3_barrier_outcome_cache.parquet",
    ))
    EV3_SHADOW_ENABLED  = os.environ.get("AVSHUNTER_EV3_SHADOW_ENABLED", "1").strip().lower() not in {
        "0", "false", "no", "off",
    }
    EV3_AUTHORITY_REQUESTED = os.environ.get("AVSHUNTER_EV3_AUTHORITY_ENABLED", "0").strip().lower() in {
        "1", "true", "yes", "on",
    }
    EV3_AUTHORITY_ENABLED = False
    # Optional deterministic clock for explicitly labelled functional replays.
    # Empty in production: EV3 then enforces strict real-time freshness.
    EV3_FUNCTIONAL_TEST_NOW_UTC = os.environ.get(
        "AVSHUNTER_EV3_FUNCTIONAL_TEST_NOW_UTC", ""
    ).strip()

    # scripts\ subfolder — CORE INTEL Exporter (Phase 8c)
    CORE_INTEL_EXPORTER = SCRIPTS_DIR / "core_intel_exporter.py"

    # scripts\ subfolder — Super Brain Layer (Phase 8d)
    SUPERBRAIN_LAYER = SCRIPTS_DIR / "avshunter_superbrain_layer.py"  # Logic migrated to OI 2026-04-28. File retained: run_superbrain_passthrough() copies OI→superbrain_enriched. Do NOT remove — EIL/GARCH/WBS/CT Gate require superbrain_enriched to exist.

    # scripts\ subfolder — Monetisation Policy Engine (driver for all post-SB decisions)
    MONETISATION_POLICY = SCRIPTS_DIR / "avshunter_monetisation_policy.py"

    # Root-level — Execution Intelligence Layer (Phase 9)
    EIL_RUNNER = BASE_DIR / "execution_intelligence_runner.py"

    # Root-level — Execution Gate (Phase 11 — live execution discipline)
    EXECUTION_GATE = BASE_DIR / "execution_gate.py"

    # ── Separate vanguard directory — actuarial database layer ───────────────
    # C:/Users/ACKVerissimo/vanguard/ is NOT part of AVSHUNTER-Intelligence/.
    # It is a standalone actuarial/database layer. Absolute paths required.
    VANGUARD_DIR            = Path(r"C:\Users\ACKVerissimo\vanguard")

    # Phase 4.6 — Actuarial Cache Builder
    # Runs in evening_workflow after macro normalisation, before packages are built.
    # Reads:  VANGUARD_DIR/data/actuarial_database_v7.parquet (governed registry target)
    # Writes: VANGUARD_DIR/data/actuarial_cache_v7.parquet (consumed by build_packages)
    # IMPORTANT: the cache builder resolves both paths through the actuarial registry.
    ACTUARIAL_CACHE_BUILDER = VANGUARD_DIR / "actuarial_cache_builder.py"
    ACTUARIAL_CACHE_PATH    = VANGUARD_DIR / "data" / "actuarial_cache_v7.parquet"
    ACTUARIAL_DB_PATH       = VANGUARD_DIR / "data" / "actuarial_database_v7.parquet"
    ACTUARIAL_TRANSITION_MATRIX_BUILDER = SCRIPTS_DIR / "build_phase_transition_matrix.py"
    ACTUARIAL_TRANSITION_MATRIX_DIR     = VANGUARD_DIR / "data" / "transition_matrix"
    ACTUARIAL_TRANSITION_MATRIX_LATEST  = ACTUARIAL_TRANSITION_MATRIX_DIR / "actuarial_phase_transition_matrix_latest.csv"

    # Phase 8.5 — Actuarial Enrichment Pass (in scripts\ — part of AVSHUNTER-Intelligence)
    # Runs AFTER run_vanguard_from_packages.py, BEFORE options_intelligence.
    # Patches pkg["actuarial"] using layer2__ state columns written by Vanguard.
    ACTUARIAL_ENRICHMENT_PASS = SCRIPTS_DIR / "actuarial_enrichment_pass.py"

    # Phase 9.5 — Execution Decision Engine
    # FIX-EDE-PATH (2026-04-29 v2.9): EDE_ENGINE was pointing to VANGUARD_DIR
    # (C:/Users/ACKVerissimo/vanguard/execution_decision_engine.py) but the
    # fixed v4.1.1 is deployed to BASE_DIR (AVSHUNTER-Intelligence/).
    # Corrected to BASE_DIR so the orchestrator imports the right version.
    EDE_ENGINE = BASE_DIR / "execution_decision_engine.py"

    # scripts/ — Sector Alignment Utility (v1.1 — sector_rotation handshake)
    SECTOR_ALIGNMENT_UTIL = SCRIPTS_DIR / "sector_alignment.py"

    # Root-level — Two-Phase Intelligence System (Phase 10 + Morning Validation)
    EOD_CANDIDATE_ENGINE           = BASE_DIR / "eod_candidate_engine.py"
    MORNING_VALIDATION_ENGINE      = BASE_DIR / "morning_gate.py"
    MORNING_VALIDATION_MAX_CANDIDATES = 0    # 0 = no cap on EOD manifest size
    MORNING_VALIDATION_TIERS       = "A,B,C,WATCH" # tiers processed at market open
    MORNING_VALIDATION_MAX_SIGNALS = 0       # 0 = live-score the full EOD slate

    # Quality thresholds (ratios relative to summary["universe_size"])
    EXPECTED_CANDIDATE_RATIO_MIN = 0.15   # 15% of universe
    EXPECTED_CANDIDATE_RATIO_MAX = 0.25   # 25% of universe
    EXPECTED_EARLY_RATIO_MIN     = 0.015  # 1.5% of universe
    EXPECTED_EARLY_RATIO_MAX     = 0.05   # 5% of universe

    # Macro staleness warning threshold (hours)
    # Set to 20h: tight enough to catch a genuinely stale file before the next
    # evening run, while still covering a valid overnight hold from the prior close.
    MACRO_STALE_HOURS = 20

    # ── HORIZON ROUTING ───────────────────────────────────────────────────────
    # Horizon router module — reads macro contract and routes signals to the
    # correct trading horizon bucket before any execution gate runs.
    # DTE thresholds: 1-5D (<=5 DTE), 6-10D (6-10 DTE), 11-20D (11-20 DTE).
    HORIZON_ROUTER = BASE_DIR / "macro_horizon_router.py"

    # DTE bucket definitions — used by router and EOD candidate engine
    DTE_BUCKET_1_5D   = (1,  5)    # short-term — GO_SELECTIVE when bullish_prob>=63%
    DTE_BUCKET_6_10D  = (6,  10)   # medium-term — GO_REDUCED, requires 1-5D confirmation
    DTE_BUCKET_11_20D = (11, 20)   # long-term — MONITOR_ONLY when prob<56%

    # Horizon size multipliers (applied on top of PSE sizing)
    HORIZON_SIZE = {"1_5d": 1.0, "6_10d": 1.0, "11_20d": 1.0}  # Informational only — sizing owned by PSE/router

    # SPRINT 1 — DIRECTION-AGNOSTIC DOCTRINE:
    # Macro regime is a SIZING MULTIPLIER ONLY. It must never block a direction.
    # A CALL candidate in a TRANSITIONAL_BEARISH regime gets smaller size.
    # A PUT candidate in a RISK_ON regime gets smaller size.
    # Neither is ever blocked purely by regime.
    # This table is consumed by run_horizon_router() and PSE.
    #
    # Format: {regime: {direction: size_multiplier}}
    # multiplier 1.0 = full PSE size. 0.5 = half. 0.25 = probe size.
    MACRO_DIRECTION_SIZING = {
        "BULL":                {"CALL": 1.00, "PUT": 0.25},
        "RISK_ON":             {"CALL": 1.00, "PUT": 0.25},
        "TRANSITIONAL":        {"CALL": 0.75, "PUT": 0.75},
        "TRANSITIONAL_BEARISH":{"CALL": 0.50, "PUT": 1.00},
        "RISK_OFF":            {"CALL": 0.25, "PUT": 1.00},
        "BEAR":                {"CALL": 0.25, "PUT": 1.00},
    }
    MACRO_DIRECTION_SIZING_DEFAULT = {"CALL": 0.75, "PUT": 0.75}  # unknown regime

    # SPRINT 2 — FIXED FRACTIONAL SIZING TABLE
    # Replaces Kelly sizing for current pipeline maturity.
    # EV values are too small (0.0002-0.0098) for Kelly fractions to produce
    # meaningful sizes. Kelly remains the long-term target once EV is calibrated.
    # These values are consumed by MVE execution_decision_with_trigger().
    FIXED_FRACTIONAL_SIZE = {
        "EXECUTE": 1.0,    # full R — confirmed structure + live tape
        "PROBE":   0.5,    # half R — partial confirmation or no_match neutral prior
        "WATCH":   0.0,    # no position — awaiting trigger
        "BLOCK":   0.0,    # no position — hard reject
    }

    # Put permission VIX threshold — DEPRECATED Sprint 1.
    # Retained as 0.0 so legacy code reading it does not block PUTs.
    PUT_PERMISSION_VIX_THRESHOLD = 0.0

    # Phase 9C — Trade Book Builder
    # Must match account_size passed to run_enhancement_layer() in Phase 9B.
    ACCOUNT_SIZE   = 50_000   # Live Tastytrade account (matches Phase 9B: account_size=50000)
    MAX_POSITIONS  = 5        # Maximum trades selected per cycle
    MAX_PROBE_POS  = 3        # Maximum PROBE / pse_miss_flag trades within MAX_POSITIONS

    # Legacy compatibility settings only. Artifact-level retention below now
    # preserves evidence; neither value authorises deleting whole run folders.
    RUNS_RETENTION_DAYS = 90

    # Former archive-day window (ACK 4 Oct); superseded by artifact-level
    # preservation on 14 Nov. Kept only for callers reading legacy metadata.
    ARCHIVE_RETENTION_DAYS = 14


cfg = OrchestratorConfig()


def vanguard_input_mode() -> str:
    """AVS-PKG-002 P4: how Vanguard receives its inputs.

    ``manifest`` (default): the run input manifest plus the canonical stores, by reference;
    no package files are written. ``packages``: the pre-P4 package files (rollback path).
    Anything else is a configuration error, never a silent default.
    """
    mode = os.environ.get("AVSHUNTER_VANGUARD_INPUT_MODE", "manifest").strip().lower() or "manifest"
    if mode not in {"manifest", "packages"}:
        raise ValueError(f"AVSHUNTER_VANGUARD_INPUT_MODE must be 'manifest' or 'packages', got {mode!r}")
    return mode


def completed_profile_stage_enabled() -> bool:
    """Resolve the independent acquisition capability at invocation time."""
    from contracts.dynamic_session_contract import DynamicSessionFeatureFlags

    return DynamicSessionFeatureFlags.from_environment().completed_profile_stage


# ============================================================ PHASE 0: UNIVERSE SCANNER CONSUMER

def load_scanner_manifest() -> dict:
    """Phase 0 — Read universe scanner manifest if present and fresh."""
    empty = {
        "available": False, "go_new": [], "go_known": [],
        "probe_new": [], "probe_known": [], "all_new": [],
        "vms_df": None, "run_id": None, "timestamp_utc": None,
        "age_hrs": None, "tiers_run": [], "all_scanned": [], "scanner_stale": None,
    }
    if not cfg.UNIVERSE_SCANNER_MANIFEST.exists():
        logger.info("Phase 0: No scanner manifest — pipeline runs without scanner input")
        return empty
    try:
        with open(cfg.UNIVERSE_SCANNER_MANIFEST, "r", encoding="utf-8") as f:
            manifest = json.load(f)
        # Age in UTC (4 Oct 2026): "timestamp" is the scanner's local time; comparing it with UTC added an hour
        # in UK summer time. Prefer the UTC stamp; otherwise read the local stamp as local time.
        if manifest.get("scanner_manifest_at"):
            ts = datetime.fromisoformat(str(manifest["scanner_manifest_at"]).replace("Z", "+00:00"))
        else:
            ts = datetime.fromisoformat(manifest["timestamp"])
        if ts.tzinfo is None:
            ts = ts.astimezone()
        age_hrs = (datetime.now(timezone.utc) - ts).total_seconds() / 3600
        max_age = manifest.get("max_age_hours", cfg.SCANNER_MAX_AGE_HOURS)
        # ACK, 4 Oct 2026: an old scan is used and flagged, never discarded (fresh or flagged).
        scanner_stale = age_hrs > max_age
        if scanner_stale:
            logger.warning("Phase 0: Scanner manifest %.1fh old (max=%dh) — used, flagged stale", age_hrs, max_age)
        go_new      = manifest.get("go_new", [])
        go_known    = manifest.get("go_known", [])
        probe_new   = manifest.get("probe_new", [])
        probe_known = manifest.get("probe_known", [])
        all_new     = list(dict.fromkeys(go_new + probe_new))
        # ACK, 4 Oct 2026: every scanned ticker runs the line, whatever its VMS decision or universe membership.
        all_scanned = _ordered_unique_strings(list(manifest.get("tickers", {}) or {})
                                              + go_new + go_known + probe_new + probe_known)
        import pandas as _pd
        vms_path = Path(manifest.get("files", {}).get("vms_scoreboard", ""))
        vms_df   = _pd.read_csv(vms_path) if vms_path.exists() else None
        logger.info("=" * 70)
        logger.info("PHASE 0: UNIVERSE SCANNER CONSUMER")
        logger.info("=" * 70)
        logger.info("   Manifest age: %.1fh | tiers=%s | run_id=%s",
                    age_hrs, manifest.get("tiers_run", []), manifest.get("run_id", "?"))
        logger.info("   GO new=%d known=%d | PROBE new=%d known=%d",
                    len(go_new), len(go_known), len(probe_new), len(probe_known))
        logger.info("   %d scanned tickers enter the run (%d NEW GO/PROBE)", len(all_scanned), len(all_new))
        logger.info("\u2705 Phase 0: Scanner output loaded\n")
        return {
            "available": True, "go_new": go_new, "go_known": go_known,
            "probe_new": probe_new, "probe_known": probe_known, "all_new": all_new,
            "vms_df": vms_df, "run_id": manifest.get("run_id"),
            "timestamp_utc": ts.astimezone(timezone.utc).isoformat(),   # was the scanner's local time
            "age_hrs": round(age_hrs, 1), "tiers_run": manifest.get("tiers_run", []),
            "all_scanned": all_scanned, "scanner_stale": scanner_stale,
            # L4-STEP1: Per-ticker signal timestamp data from scanner manifest
            "manifest_tickers": manifest.get("tickers", {}),
        }
    except Exception as e:
        logger.warning("Phase 0: Failed to load scanner manifest — %s", e)
        return empty


def _scanner_empty() -> dict:
    return {
        "available": False, "go_new": [], "go_known": [],
        "probe_new": [], "probe_known": [], "all_new": [],
        "vms_df": None, "run_id": None, "timestamp_utc": None,
        "age_hrs": None, "tiers_run": [], "all_scanned": [], "scanner_stale": None,
    }


def _ordered_unique_strings(values) -> list:
    seen = set()
    out = []
    for value in values or []:
        ticker = str(value or "").strip().upper()
        if not ticker or ticker in seen:
            continue
        seen.add(ticker)
        out.append(ticker)
    return out


def _pipeline_universe_set() -> set:
    try:
        import pandas as _pd
        if not cfg.UNIVERSE_FILE.exists():
            logger.warning("Phase 0: Pipeline universe missing for manual upload duplicate check: %s", cfg.UNIVERSE_FILE)
            return set()
        df = _pd.read_csv(cfg.UNIVERSE_FILE)
        if df.empty:
            return set()
        return {
            str(t).strip().upper()
            for t in df.iloc[:, 0].dropna().tolist()
            if str(t).strip()
        }
    except Exception as e:
        logger.warning("Phase 0: Manual upload duplicate check failed - %s", e)
        return set()


def load_manual_ticker_upload() -> dict:
    """
    Retired raw ticker-only upload.

    Catalyst calendar is now the governed manual/GPT intake contract. Keep this
    function as a no-op for compatibility with older orchestration flow/tests.
    """
    path = cfg.MANUAL_TICKER_UPLOAD_FILE
    if path.exists():
        logger.info(
            "Phase 0: Manual ticker upload retired and ignored: %s. "
            "Use dropbox/inputs/catalyst_calendar_latest.csv for manual/GPT intake.",
            path,
        )
    return _scanner_empty()


def merge_scanner_inputs(scanner: dict, manual: dict) -> dict:
    """Merge scanner output with manual raw-ticker upload without changing scanner scores."""
    if not manual.get("available"):
        return scanner
    if not scanner.get("available"):
        return manual

    merged = dict(scanner)
    for key in ("go_new", "go_known", "probe_new", "probe_known"):
        merged[key] = _ordered_unique_strings((scanner.get(key) or []) + (manual.get(key) or []))
    merged["all_new"] = _ordered_unique_strings((scanner.get("all_new") or []) + (manual.get("all_new") or []))
    merged["all_scanned"] = _ordered_unique_strings((scanner.get("all_scanned") or []) + (manual.get("all_new") or []))
    merged["tiers_run"] = _ordered_unique_strings((scanner.get("tiers_run") or []) + (manual.get("tiers_run") or []))
    merged["run_id"] = f"{scanner.get('run_id') or 'scanner'}+manual_upload"
    ages = [x for x in [scanner.get("age_hrs"), manual.get("age_hrs")] if x is not None]
    merged["age_hrs"] = min(ages) if ages else None

    try:
        import pandas as _pd
        frames = [df for df in [scanner.get("vms_df"), manual.get("vms_df")] if df is not None]
        if frames:
            merged["vms_df"] = (
                _pd.concat(frames, ignore_index=True)
                .drop_duplicates(subset=["ticker"], keep="first")
                .reset_index(drop=True)
            )
    except Exception as e:
        logger.warning("Phase 0: Scanner/manual context merge degraded - %s", e)

    logger.info(
        "Phase 0: Scanner + manual upload merged | scanner_new=%d manual_new=%d total_new=%d",
        len(scanner.get("all_new") or []),
        len(manual.get("all_new") or []),
        len(merged.get("all_new") or []),
    )
    return merged


def build_augmented_universe(scanner: dict, pipeline_run_id: str) -> Optional[Path]:
    """Phase 0 — Prepend every scanned ticker missing from the pipeline universe, for this run only."""
    scanned = scanner.get("all_scanned") or scanner.get("all_new") or []
    if not scanner["available"] or not scanned:
        return None
    try:
        import pandas as _pd
        if not cfg.UNIVERSE_FILE.exists():
            return None
        existing     = _pd.read_csv(cfg.UNIVERSE_FILE)
        existing_set = set(existing.iloc[:, 0].dropna().astype(str).str.strip().str.upper().tolist())
        truly_new    = [t for t in scanned if t not in existing_set]
        if not truly_new:
            return None
        new_rows  = _pd.DataFrame({existing.columns[0]: truly_new})
        augmented = _pd.concat([new_rows, existing], ignore_index=True)
        aug_dir   = cfg.RUNS_DIR / pipeline_run_id / "universe"
        aug_dir.mkdir(parents=True, exist_ok=True)
        aug_path  = aug_dir / f"scanner_augmented_universe_{pipeline_run_id}.csv"
        augmented.to_csv(aug_path, index=False)
        logger.info("Phase 0: Augmented universe — %d NEW tickers | total=%d", len(truly_new), len(augmented))
        return aug_path
    except Exception as e:
        logger.warning("Phase 0: Universe augmentation failed — %s", e)
        return None


def _scanner_route(vms_score: float, vms_decision: str) -> str:
    """
    L1-CHANGE-2: Primary routing gate from scanner VMS.
    News terminal enrichment delta cannot override this.
    Called from write_scanner_context() to stamp scanner_primary_route per ticker.
    """
    d = str(vms_decision).upper()
    s = float(vms_score) if vms_score else 0.0
    if d == "GO"    or s >= 75: return "FULL_PIPELINE"
    if d == "PROBE" or s >= 60: return "DISCOVERY_ONLY"
    if d == "WAIT"  or s >= 45: return "WATCHLIST_ONLY"
    return "SCANNER_BLOCKED"


def write_scanner_context(scanner: dict, pipeline_run_id: str) -> None:
    """Phase 0 — Write scanner_context_{run_id}.json for downstream VMS field access."""
    if not scanner["available"] or scanner["vms_df"] is None:
        return
    try:
        import pandas as _pd
        ctx_dir  = cfg.RUNS_DIR / pipeline_run_id
        ctx_dir.mkdir(parents=True, exist_ok=True)
        vms_df   = scanner["vms_df"]
        qualified = vms_df[vms_df["decision"].isin(["GO", "PROBE"])]

        # L4-STEP3: Load signal grades if grader has already run for this scanner run.
        # File: data/output/runs/{scanner_run_id}/signal_grades_{scanner_run_id}.json
        # Only exists after `python signal_grader.py --run-id <scanner_run_id>` is called.
        _scanner_run_id = scanner.get("run_id") or ""
        _grade_file = cfg.RUNS_DIR / _scanner_run_id / f"signal_grades_{_scanner_run_id}.json"
        _grade_data: dict = {}
        if _grade_file.exists():
            try:
                _grade_data = json.load(open(_grade_file, encoding="utf-8")).get("grades", {})
                logger.info("Phase 0: Signal grades loaded — %d graded tickers", len(_grade_data))
            except Exception as _ge:
                logger.debug("Phase 0: Grade file load failed (non-critical): %s", _ge)

        # Grade route override table — applied when grades exist
        _GRADE_ROUTE_OVERRIDE = {
            "C":      "WATCHLIST_ONLY",   # same-session: cap at watchlist
            "D":      "CONTEXT_ONLY",     # news beat us: demote
            "REJECT": "EXCLUDED",         # confirmed crowd: hard exclude
        }

        # Per-ticker signal timestamp data from scanner manifest
        _manifest_tickers: dict = scanner.get("manifest_tickers", {})

        context  = {
            "scanner_run_id": _scanner_run_id,
            "scanner_source": "UNIVERSE_SCANNER",
            "scanner_timestamp_utc": scanner.get("timestamp_utc"),
            "scanner_age_hrs": scanner.get("age_hrs"),
            "scanner_stale": scanner.get("scanner_stale"),
            "tiers_run": scanner.get("tiers_run", []),
            "tickers": {}
        }
        for _, row in qualified.iterrows():
            ticker = str(row.get("ticker", "")).strip()
            if not ticker:
                continue
            # FIX-04A (2026-05-02): Capture ALL VMS fields.
            # Design principle: capture once in scanner, flow through pipeline.
            # options_intelligence reads these from signal_row — no re-fetch.
            def _fv(k, d=0.0):
                v = row.get(k, d)
                try: return float(v) if v is not None else d
                except: return d

            # L4-STEP1: Signal timestamp fields from manifest tickers dict
            _mdata  = _manifest_tickers.get(ticker.upper(), {})
            _sig_at = _mdata.get("signal_detected_at", "")
            _lss_sc = _mdata.get("lss_score")
            _lss_dc = _mdata.get("lss_decision", "")

            # L4-STEP3: Apply grade route override if grades exist
            _base_route = _scanner_route(
                int(row.get("score", 0)), str(row.get("decision", "BLOCK"))
            )
            # Prefer LSS route from vms_df if available
            _lss_route = str(row.get("lss_route") or _base_route)
            _grade_entry = _grade_data.get(ticker.upper(), {})
            _grade        = _grade_entry.get("grade", "")
            _final_route  = (
                _GRADE_ROUTE_OVERRIDE.get(_grade, _grade_entry.get("final_route"))
                or _lss_route
            )

            context["tickers"][ticker] = {
                "scanner_source":      "UNIVERSE_SCANNER",
                "scanner_run_id":      _scanner_run_id,
                "scanner_timestamp_utc": scanner.get("timestamp_utc"),
                "scanner_age_hrs":     scanner.get("age_hrs"),
                "scanner_stale":       scanner.get("scanner_stale"),
                "scanner_signal_type": str(row.get("decision", "UNKNOWN")),
                "scanner_decision":    str(row.get("decision", "UNKNOWN")),
                "scanner_direction":   str(row.get("direction", "")),
                "scanner_direction_reason": str(row.get("direction_reason", "")),
                "scanner_score":       int(row.get("score", 0)),
                "scanner_confidence":  round(max(0.0, min(1.0, _fv("score") / 100.0)), 4),
                "scanner_data_quality": "CONFIRMED",
                "scanner_reason_codes": str(row.get("reason_codes", "")),
                "scanner_pattern_tags": str(row.get("pattern_tags", "")),
                "scanner_sector":      str(row.get("sector", "")),
                "scanner_price":       _fv("price"),
                "scanner_volume":      _fv("volume"),
                "scanner_rvol":        _fv("rvol"),
                "scanner_watchlist_lane": str(row.get("pipeline_tag", "UNKNOWN")),
                "vms_score":          int(row.get("score", 0)),
                "vms_decision":       str(row.get("decision", "")),
                "vol_spread":         _fv("vol_spread"),
                "iv_rank":            _fv("iv_rank"),
                "iv_rank_source":     str(row.get("iv_rank_source", "UNKNOWN")),
                "iv_rank_confidence": _fv("iv_rank_confidence", 0.65),
                "iv_current":         _fv("iv"),        # ATM IV from scanner
                "rv":                 _fv("rv"),         # realised vol
                "hv_30d":             _fv("rv"),         # alias: rv = hv_30d
                "term_slope":         _fv("term_slope"), # front vs back IV slope
                "skew":               _fv("skew"),       # put - call IV
                "pipeline_tag":       str(row.get("pipeline_tag", "UNKNOWN")),
                # L1-CHANGE-2: Scanner routing — news terminal cannot override.
                "scanner_primary_route": _lss_route,
                "route_source":       "SCANNER_LSS",
                "signal_source":      "MICROSTRUCTURE",
                "news_terminal_role": "CONFIRMATION_ONLY",
                # L4-STEP1/3: Signal timestamp + grade fields
                "signal_detected_at": _sig_at,
                "lss_score":          _lss_sc,
                "lss_decision":       _lss_dc,
                # Advisory evidence, never a substitute for the governed thesis.
                "lss_missing_evidence": str(row.get("lss_missing_evidence") or "")
                    if _pd.notna(row.get("lss_missing_evidence")) else "",
                "volume_concentration_side": str(row.get("volume_concentration_side") or "")
                    if _pd.notna(row.get("volume_concentration_side")) else "",
                "call_put_vol_ratio": float(row.get("call_put_vol_ratio"))
                    if _pd.notna(row.get("call_put_vol_ratio")) else None,
                "sweep_flag": str(row.get("sweep_flag") or "")
                    if _pd.notna(row.get("sweep_flag")) else "",
                "signal_grade":       _grade,
                "signal_grade_route": _final_route,
                "signal_hours_lead":  _grade_entry.get("hours_lead"),
            }
        with open(ctx_dir / f"scanner_context_{pipeline_run_id}.json", "w", encoding="utf-8") as f:
            json.dump(context, f, indent=2)
        logger.info(
            "Phase 0: Scanner context written — %d GO/PROBE tickers%s",
            len(context["tickers"]),
            f" | {len(_grade_data)} with grades" if _grade_data else "",
        )
    except Exception as e:
        logger.warning("Phase 0: Could not write scanner context (non-critical): %s", e)


# ============================================================ PRE-FLIGHT =====

def check_universe(min_universe: int, target_universe: int, mode: str) -> Tuple[bool, int, str]:
    """
    Verify universe file exists and has viable size.

    Modes:
      HARD:  fail if n < target_universe
      SOFT:  fail if n < min_universe (ignore target)
      AUTO:  fail if n < min_universe; warn if n < target_universe (recommended)

    Returns (ok, n, message). In AUTO mode, WARN returns ok=True.
    """
    if not cfg.UNIVERSE_FILE.exists():
        return False, 0, f"Universe file not found: {cfg.UNIVERSE_FILE}"

    try:
        with open(cfg.UNIVERSE_FILE, "r", encoding="utf-8-sig", newline="") as f:
            n = sum(1 for _ in csv.DictReader(f))

        if n <= 0:
            return False, 0, "Universe empty: 0 tickers"

        mode = (mode or "AUTO").strip().upper()

        if mode == "HARD":
            if n < target_universe:
                return False, n, f"Universe too small: {n} tickers (expected ≥ {target_universe})"
            return True, n, f"Universe OK: {n} tickers (≥ {target_universe})"

        if mode == "SOFT":
            if n < min_universe:
                return False, n, f"Universe too small: {n} tickers (minimum ≥ {min_universe})"
            return True, n, f"Universe OK: {n} tickers (minimum ≥ {min_universe})"

        # AUTO (default): min is fail gate; target is warning gate
        if n < min_universe:
            return False, n, f"Universe too small: {n} tickers (minimum ≥ {min_universe})"

        if n < target_universe:
            return True, n, f"Universe smaller than target: {n} tickers (target ≥ {target_universe}) — proceeding"

        return True, n, f"Universe OK: {n} tickers (≥ {target_universe})"

    except Exception as e:
        return False, 0, f"Error reading universe: {e}"


def check_scripts() -> Tuple[bool, List[str]]:
    """Verify every required script exists.

    VANGUARD pipeline scripts are hard-required — preflight aborts if any are missing.
    POSITION_TRACKER and PREMARKET_INTEL are optional — their run functions handle
    absence gracefully, so they must NOT block preflight.
    """
    required = {
        "Discovery ULTIMATE":  cfg.DISCOVERY_ULTIMATE,
        "Build Packages":      cfg.BUILD_PACKAGES,
        "Inject Macro":        cfg.INJECT_MACRO,
        "Backfill Timeseries": cfg.BACKFILL_TIMESERIES,
        "Run VANGUARD":        cfg.RUN_VANGUARD,
    }
    if completed_profile_stage_enabled():
        required["Completed Market Profile"] = cfg.BUILD_COMPLETED_PROFILES
    optional = {
        "Position Tracker":          cfg.POSITION_TRACKER,
        "Premarket Intel":           cfg.PREMARKET_INTEL,
        "Options Intel":             cfg.OPTIONS_INTEL,
        "External Intel Review Lane": cfg.APPLY_EXTERNAL_INTEL_REVIEW_LANE,
        "Macro Enrichment Discovery": cfg.APPLY_MACRO_ENRICHMENT_DISCOVERY,
        "Core Intel Exporter":       cfg.CORE_INTEL_EXPORTER,
        # "Super Brain Layer": removed 2026-04-28 (migrated to OI)
        "Monetisation Policy":       cfg.MONETISATION_POLICY,
        "EIL Runner":                cfg.EIL_RUNNER,
        "Execution Gate":            cfg.EXECUTION_GATE,
        "EOD Candidate Engine":      cfg.EOD_CANDIDATE_ENGINE,
        "Morning Validation":        cfg.MORNING_VALIDATION_ENGINE,
        "Execution Decision Engine": cfg.EDE_ENGINE,
        "Actuarial Cache Builder":   cfg.ACTUARIAL_CACHE_BUILDER,
        "Actuarial Enrichment Pass": cfg.ACTUARIAL_ENRICHMENT_PASS,
        "Universe Scanner":          cfg.UNIVERSE_SCANNER_SCRIPT,
    }

    missing = [f"{name}: {path}" for name, path in required.items() if not path.exists()]

    # Log found/missing for every optional script so preflight shows the full picture.
    logger.info("  Optional scripts:")
    for name, path in optional.items():
        if path.exists():
            logger.info(f"   ✅ {name}: found")
        else:
            logger.warning(f"   ⚠️  {name}: NOT FOUND (will skip at runtime) — deploy {path.name}")

    # Log required script status too
    logger.info("  Required scripts:")
    for name, path in required.items():
        if path.exists():
            logger.info(f"   ✅ {name}: found")
        else:
            logger.error(f"   ❌ {name}: MISSING — {path}")

    return len(missing) == 0, missing


def _flatten_macro(data: dict) -> dict:
    """
    Resolve required fields from the macro JSON regardless of nesting depth.
    Canonical keys win over alias keys; deepest occurrence wins.
    """
    ALIASES = {
        "risk_on_off_switch": "risk_on_switch",
        "vol_mode":           "volatility_mode",
        "liquidity_pulse":    "liquidity_status",
    }
    canonical_vals: dict = {}
    alias_vals: dict = {}

    def _walk(node: dict) -> None:
        if not isinstance(node, dict):
            return
        for k, v in node.items():
            if k in ALIASES:
                alias_vals[ALIASES[k]] = v
            else:
                canonical_vals[k] = v
            if isinstance(v, dict):
                _walk(v)

    _walk(data)
    merged = {**alias_vals, **canonical_vals}
    return merged


def _derive_regime_distribution(regime_state: str, regime_drift_status: str = "") -> dict:
    """Derive a bull/neutral/bear distribution when regime_distribution is absent."""
    try:
        from contracts.macro_regime_safety import derive_regime_distribution

        return derive_regime_distribution(regime_state, regime_drift_status)
    except Exception:
        rs = str(regime_state).strip().upper()
        drift = str(regime_drift_status).strip().upper()
        if rs in {"TRANSITIONAL", "UNKNOWN", "MIXED", "CHOPPY_NEUTRAL", "NEUTRAL"} and drift:
            if drift == "DRIFTING_NEUTRAL" or ("NEUTRAL" in drift and "BEAR" not in drift and "BULL" not in drift):
                return {"bull": 0.30, "neutral": 0.40, "bear": 0.30}
            if any(d in drift for d in ("BULL", "IMPROVING", "RISK_ON", "ACCELERATING_UP")):
                return {"bull": 0.45, "neutral": 0.35, "bear": 0.20}
            if any(d in drift for d in ("BEAR", "DETERIORATING", "RISK_OFF")):
                return {"bull": 0.20, "neutral": 0.35, "bear": 0.45}
            if any(d in drift for d in ("STABLE", "SIDEWAYS", "BALANCED")):
                return {"bull": 0.30, "neutral": 0.40, "bear": 0.30}
        return {
            "TRENDING_BULL": {"bull": 0.75, "neutral": 0.20, "bear": 0.05},
            "RISK_ON": {"bull": 0.65, "neutral": 0.25, "bear": 0.10},
            "TRENDING_BEAR": {"bull": 0.05, "neutral": 0.20, "bear": 0.75},
            "RISK_OFF": {"bull": 0.10, "neutral": 0.25, "bear": 0.65},
            "TRANSITIONAL_NEUTRAL": {"bull": 0.30, "neutral": 0.40, "bear": 0.30},
            "TRANSITIONAL_BULLISH": {"bull": 0.45, "neutral": 0.35, "bear": 0.20},
            "TRANSITIONAL_BEARISH": {"bull": 0.20, "neutral": 0.35, "bear": 0.45},
        }.get(rs, {"bull": 0.33, "neutral": 0.34, "bear": 0.33})


def _parse_utc_timestamp(value: Any) -> datetime:
    """Parse an ISO timestamp, treating a timezone-less ``*_utc`` value as UTC."""
    text = str(value or "").strip()
    if not text:
        raise ValueError("timestamp is empty")
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _macro_evidence_session(data: dict, flat: dict) -> Optional[date]:
    """Resolve the market session represented by an advisory macro packet."""
    lineage = (
        data.get("extras", {}).get("macro_input_lineage", {})
        if isinstance(data.get("extras"), dict)
        else {}
    )
    gex_validation = (
        lineage.get("gex_validation", {})
        if isinstance(lineage, dict)
        else {}
    )
    candidates = (
        # A macro may be built on a weekend.  The validated completed-session
        # lineage is the market clock; report_date is only the build/report day.
        gex_validation.get("session_date"),
        flat.get("report_date"),
        flat.get("as_of_utc"),
    )
    for value in candidates:
        text = str(value or "").strip()
        if len(text) < 10:
            continue
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            continue
    return None


def _macro_freshness_warning(
    data: dict,
    flat: dict,
    *,
    now_utc: Optional[datetime] = None,
) -> Optional[str]:
    """Return a warning only when macro evidence trails a completed XNYS session.

    Calendar-hour age is misleading across weekends and exchange holidays.  A
    Friday completed-session packet remains current on Saturday, Sunday and a
    Monday holiday even though its timestamp is more than 24 hours old.
    """
    checked_at = now_utc or datetime.now(timezone.utc)
    observed_session = _macro_evidence_session(data, flat)
    if observed_session is not None:
        expected_session = session_snapshot(checked_at).last_completed_session
        if observed_session == expected_session:
            return None
        relation = "behind" if observed_session < expected_session else "ahead of"
        return (
            f"macro evidence session {observed_session.isoformat()} is {relation} "
            f"the latest completed XNYS session {expected_session.isoformat()}"
        )

    # Legacy packets without a resolvable market session retain the old
    # internal-timestamp fallback.  File mtime is never treated as evidence.
    timestamp = flat.get("generated_at") or flat.get("as_of_utc")
    as_of = _parse_utc_timestamp(timestamp)
    age_h = (checked_at - as_of).total_seconds() / 3600
    if age_h > cfg.MACRO_STALE_HOURS:
        return f"macro timestamp is {age_h:.0f}h old"
    return None


def check_macro_json(
    *,
    allowed_superseded_input_keys: tuple[str, ...] = (),
) -> Tuple[bool, str, Optional[Path]]:
    """Verify macro_intelligence_latest.json exists, is valid, and contains required fields."""
    if not cfg.MACRO_DIR.exists():
        return (
            False,
            f"Macro drop folder not found: {cfg.MACRO_DIR}\n"
            f"   Create the folder and drop macro_intelligence_latest.json into it.",
            None,
        )

    macro_file = cfg.MACRO_FILE
    if not macro_file.exists():
        return (
            False,
            f"Macro file not found: {macro_file}\n"
            f"   Drop your latest macro JSON as:\n"
            f"   {macro_file}",
            None,
        )

    try:
        with open(macro_file, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as e:
        return False, f"JSON parse error in {macro_file.name}: {e}", None

    declared_authority = str(data.get("macro_authority") or MACRO_AUTHORITY).upper()
    if declared_authority != MACRO_AUTHORITY:
        return False, (
            f"Macro JSON attempted non-advisory authority: {declared_authority}. "
            "The core pipeline will continue without macro input."
        ), None

    if authoritative_macro_root(macro_file) is not None:
        try:
            projection_alignment = validate_macro_projection_alignment(macro_file)
        except (OSError, ValueError) as error:
            return False, f"Macro projection validation failed: {error}", None
        if not projection_alignment["aligned"]:
            return False, (
                "Macro latest projections are not synchronized: "
                + ", ".join(projection_alignment["stale_or_missing"])
            ), None

    metadata = data.get("_builder_metadata") if isinstance(data.get("_builder_metadata"), dict) else {}
    input_manifest = metadata.get("input_manifest")
    lineage_note = "legacy lineage unavailable"
    if isinstance(input_manifest, dict):
        lineage = validate_manifest_lineage(
            input_manifest,
            allow_changed_keys=allowed_superseded_input_keys,
        )
        if not lineage["valid"]:
            return False, (
                "Macro advisory input was superseded or changed after build: "
                + "|".join(lineage["errors"])
            ), None
        if (
            data.get("macro_input_manifest_sha256")
            != input_manifest.get("manifest_sha256")
        ):
            return False, "Macro output/input-manifest identity mismatch", None
        superseded = lineage.get("superseded_keys") or []
        lineage_note = f"lineage={input_manifest.get('manifest_id', 'UNKNOWN')} verified"
        if superseded:
            lineage_note += "; runtime GEX supersedes " + ",".join(superseded)

    flat = _flatten_macro(data)

    required_fields = [
        "risk_on_switch", "regime_state", "dir_bias", "regime_drift_status",
        "conviction_score", "macro_conviction", "liquidity_status",
        "volatility_mode", "vix_contango", "report_date", "as_of_utc",
    ]
    missing_fields = [f for f in required_fields if f not in flat]
    if missing_fields:
        return False, (
            f"Macro JSON missing required fields: {missing_fields}\n"
            f"   Checked top-level and all nested dicts (including extras.extras.extras).\n"
            f"   File: {macro_file}"
        ), None

    # Freshness warning (non-blocking).  Compare represented evidence sessions,
    # not calendar-hour age, so weekends and exchange holidays remain correct.
    try:
        freshness_warning = _macro_freshness_warning(data, flat)
        if freshness_warning:
            return (
                True,
                f"WARNING -- {freshness_warning} ({macro_file.name}). "
                "Consider updating before running.",
                macro_file,
            )
    except Exception as exc:
        return (
            True,
            f"WARNING -- macro timestamp is invalid ({type(exc).__name__}); "
            "macro remains advisory and freshness is UNKNOWN.",
            macro_file,
        )

    # Derive regime distribution if absent (logging only)
    try:
        regime_val = flat.get("regime_state", "TRANSITIONAL")
        drift_val = flat.get("regime_drift_status", "")
        regime_distribution = flat.get("regime_distribution", None)

        if regime_distribution is None:
            regime_distribution = _derive_regime_distribution(regime_val, drift_val)
            logger.info(
                "   Regime dist   : derived from regime_state+drift  bull=%.0f%%  neutral=%.0f%%  bear=%.0f%%",
                regime_distribution["bull"] * 100,
                regime_distribution["neutral"] * 100,
                regime_distribution["bear"] * 100,
            )
        else:
            logger.info(
                "   Regime dist   : from JSON  bull=%.0f%%  neutral=%.0f%%  bear=%.0f%%",
                regime_distribution.get("bull", 0) * 100,
                regime_distribution.get("neutral", 0) * 100,
                regime_distribution.get("bear", 0) * 100,
            )
    except Exception:
        pass

    return True, f"Macro JSON OK: {macro_file.name}; ADVISORY_ONLY; {lineage_note}", macro_file


def check_data_readiness(*, expected_session, phantom_path, iv_cache_path, price_path,
                         phantom_sample_tickers=("SPY", "QQQ", "IWM", "AAPL", "MSFT")) -> dict:
    """Latest session held by each data source and its lag behind ``expected_session`` (ACK, 19 Sep 2026).

    FRESH (caught up) | BEHIND_ONE_SESSION (normal before the run that fills it) | STALE (more than one session
    behind) | MISSING. Report only - never blocks a run (R12). Queries use indexed paths.
    """
    import sqlite3 as _sqlite3
    from avshunter.shared.xnys_calendar import xnys_sessions_between

    def _latest(path, sql, params=()):
        try:
            if not Path(path).is_file():
                return None
            con = _sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True, timeout=30)
            try:
                value = con.execute(sql, params).fetchone()[0]
            finally:
                con.close()
            return str(value)[:10] if value else None
        except Exception:  # noqa: BLE001 - an unreadable source is MISSING, never an exception
            return None

    def _state(latest):
        if latest is None:
            return {"state": "MISSING", "latest": None, "lag_sessions": None}
        lag = xnys_sessions_between(date.fromisoformat(latest), expected_session)
        state = "FRESH" if lag == 0 else "BEHIND_ONE_SESSION" if lag == 1 else "STALE"
        return {"state": state, "latest": latest, "lag_sessions": lag}

    marks = ",".join("?" * len(phantom_sample_tickers))
    # Metadata/identity reads only: no IV draining, schema changes, or repair
    # writes on the production run's readiness path.
    from scripts.phantom_maintenance import session_health
    from scripts.phantom_weekly_maintenance import load_roster
    _roster_path = Path(phantom_path).parent.parent.parent / "data/universe/polygon_liquid_universe.csv"
    _health_tickers = load_roster(_roster_path) if _roster_path.is_file() else phantom_sample_tickers
    return {
        "price_store": _state(_latest(price_path, "SELECT MAX(trading_date) FROM ohlcv_daily WHERE ticker = 'SPY'")),
        "phantom_chains": _state(_latest(
            phantom_path, f"SELECT MAX(quote_date) FROM chain_snapshots WHERE ticker IN ({marks})",
            tuple(phantom_sample_tickers))),
        "iv_surface_history": _state(_latest(phantom_path, "SELECT MAX(quote_date) FROM iv_surface_history")),
        "iv_cache": _state(_latest(iv_cache_path, "SELECT MAX(sample_date) FROM iv_history")),
        "phantom_maintenance": session_health(phantom_path, expected_session.isoformat(), _health_tickers),
    }


def refresh_iv_history_after_delivery(run_id: str, evidence_session_date: str) -> dict:
    """Derive IV history for the session just delivered to Phantom (ACK, 19 Sep 2026). Never raises."""
    try:
        from scripts.finalize_phantom_weekly_snapshot import derive_iv_history
        options_csv = cfg.RUNS_DIR / run_id / "options" / f"options_intelligence_{run_id}.csv"
        import csv as _csv
        with open(options_csv, newline="", encoding="utf-8-sig") as handle:
            tickers = sorted({str(r.get("ticker") or "").upper() for r in _csv.DictReader(handle) if r.get("ticker")})
        report = derive_iv_history(cfg.PHANTOM_DB_PATH, cfg.BASE_DIR / "data" / "cache" / "iv_history_cache.db",
                                   evidence_session_date, tickers, execute=True)
        logger.info("IV history refresh %s: %s tickers, %s surface rows, %s cache rows (%s)",
                    evidence_session_date, report.get("tickers_derived"), report.get("surface_rows"),
                    report.get("iv_cache_rows"), report.get("status"))
        return report
    except Exception as exc:  # noqa: BLE001 - reported; the run continues
        logger.warning("IV history refresh skipped for %s: %s: %s", evidence_session_date, type(exc).__name__, exc)
        return {"status": "ERROR", "error": f"{type(exc).__name__}: {exc}"}


def run_preflight_checks(
    min_universe: int,
    target_universe: int,
    universe_gate_mode: str,
    *,
    allowed_superseded_macro_keys: tuple[str, ...] = (),
) -> Tuple[bool, Optional[Path]]:
    """Run all pre-flight checks. Returns (all_ok, macro_path)."""
    logger.info("🔍 Running pre-flight checks...")
    all_ok = True
    macro_path: Optional[Path] = None

    # Universe (dynamic gate)
    universe_ok, _, msg = check_universe(
        min_universe=min_universe,
        target_universe=target_universe,
        mode=universe_gate_mode,
    )
    if "proceeding" in msg.lower() or "smaller than target" in msg.lower():
        logger.warning(f"   Universe      : {msg}")
    else:
        logger.info(f"   Universe      : {msg}")
    if not universe_ok:
        all_ok = False

    # Scripts
    scripts_ok, missing_scripts = check_scripts()
    if not scripts_ok:
        for m in missing_scripts:
            logger.error(f"   ❌ Missing     : {m}")
        all_ok = False
    else:
        logger.info("   Scripts       : All present")

    # Macro JSON
    macro_ok, macro_msg, macro_path = check_macro_json(
        allowed_superseded_input_keys=allowed_superseded_macro_keys,
    )
    if not macro_ok and _macro_core_required():
        logger.error(f"   ❌ Macro JSON  : {macro_msg}")
        all_ok = False
    elif not macro_ok:
        logger.warning(
            "   Macro JSON    : advisory input unavailable; core will use a "
            "governed neutral sidecar (%s)",
            macro_msg.replace("\n", " "),
        )
        macro_path = None
    elif macro_msg.startswith("WARNING"):
        logger.warning(f"   Macro JSON    : {macro_msg}")
    else:
        logger.info(f"   Macro JSON    : {macro_msg}")

    if not all_ok:
        logger.error("❌ Pre-flight FAILED — fix issues above then re-run\n")
        return False, None

    # Data readiness (ACK 19 Sep 2026): report only, never blocks (R12).
    try:
        from avshunter.shared.xnys_calendar import session_state
        _expected = session_state(datetime.now(timezone.utc))[2]
        _readiness = check_data_readiness(
            expected_session=_expected, phantom_path=cfg.PHANTOM_DB_PATH,
            iv_cache_path=cfg.BASE_DIR / "data" / "cache" / "iv_history_cache.db",
            price_path=cfg.BASE_DIR / "data" / "canonical" / "historical_prices.sqlite")
        for _source, _info in _readiness.items():
            _line = f"   Data {_source:<19}: {_info['state']} (latest {_info['latest']}, expected {_expected})"
            (logger.warning if _info["state"] in {"STALE", "MISSING", "NEEDS_GREEKS", "NEEDS_AUDIT", "PENDING_IV", "INCOMPLETE_COVERAGE"} else logger.info)(_line)
            if _source == "phantom_maintenance":
                logger.info("   Phantom coverage/Greek health: %s", _info)
    except Exception as _readiness_error:  # noqa: BLE001
        logger.warning("   Data readiness : not evaluated (%s)", _readiness_error)

    # Ensure output directories exist
    cfg.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    cfg.RUNS_DIR.mkdir(parents=True, exist_ok=True)
    cfg.ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    logger.info("   Directories   : OK")
    logger.info("✅ Pre-flight checks PASSED\n")
    return True, macro_path


# ============================================================ HELPERS ========

def _run(label: str, cmd: List[str], critical: bool = True) -> bool:
    """Run a subprocess and stream output line-by-line (deadlock-proof on Windows)."""
    logger.info(f"▶  {label}")
    logger.info(f"   CMD: {' '.join(str(c) for c in cmd)}")
    try:
        import os as _os
        import re as _re
        _child_env = _os.environ.copy()
        _child_env["PYTHONUTF8"] = "1"
        _child_env["PYTHONIOENCODING"] = "utf-8"
        _child_env["PYTHONUNBUFFERED"] = "1"
        # Ensure API keys propagate even if shell didn't export them
        for _key in ("POLYGON_API_KEY", "MARKETDATA_API_KEY"):
            if _key in _os.environ and _key not in _child_env:
                _child_env[_key] = _os.environ[_key]
        # v1.1: propagate sector_bias_map as JSON env var so all subprocesses
        # can read it without re-parsing the macro JSON
        if _sector_bias_map:
            _child_env["AVSHUNTER_SECTOR_BIAS_MAP"]    = json.dumps(_sector_bias_map)
            _child_env["AVSHUNTER_MACRO_CONVICTION"]   = str(_macro_conviction)
            _child_env["AVSHUNTER_MACRO_REGIME_STATE"] = _macro_regime_state
        if _macro_quant_packet:
            _child_env["AVSHUNTER_MACRO_QUANT_PACKET"] = json.dumps(_macro_quant_packet, default=str)
            _child_env["AVSHUNTER_MACRO_FRESHNESS_STATUS"] = str(
                _macro_quant_packet.get("macro_freshness_status", "UNKNOWN")
            )

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(cfg.BASE_DIR),
            env=_child_env,
        )

        def _dedupe_key(text: str) -> str:
            cleaned = "".join(ch for ch in text if ch.isprintable()).strip()
            cleaned = _re.sub(
                r"^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}(?:,\d{3})?\s+-\s+\w+\s+-\s+",
                "",
                cleaned,
            )
            cleaned = _re.sub(r"^\d{2}:\d{2}:\d{2}\s+\[[^\]]+\]\s+", "", cleaned)
            return _re.sub(r"\s+", " ", cleaned)

        last_child_key = None
        for line in proc.stdout:
            child_line = line.rstrip()
            child_key = _dedupe_key(child_line)
            if child_key == last_child_key:
                continue
            last_child_key = child_key
            logger.info(f"   | {child_line}")

        proc.wait()

        if proc.returncode != 0:
            raise subprocess.CalledProcessError(proc.returncode, cmd)

        logger.info(f"✅ {label} — DONE\n")
        return True

    except subprocess.CalledProcessError as e:
        if critical:
            logger.error(f"❌ {label} — FAILED (exit {e.returncode})\n")
        else:
            logger.warning(f"⚠️  {label} — FAILED (non-critical, exit {e.returncode})\n")
        return False


# ============================================================ PHASE 1B: HORIZON ROUTER

def run_horizon_router(macro_path: Path, run_id: str) -> dict:
    """
    Phase 1B — Macro Horizon Router.

    Reads the macro contract and stamps every candidate signal with a horizon
    bucket: 1_5d / 6_10d / 11_20d. Writes three filtered CSVs so downstream
    phases (EIL, EDE, EOD Candidate Engine) can apply the correct macro bias,
    size multiplier, and confirmation gates per horizon.

    Inputs:
        macro_path  — cfg.MACRO_FILE (already normalised by Phase FIX-04)
        run_id      — canonical run ID from discovery

    Outputs (written to data/output/runs/{run_id}/horizon/):
        horizon_1_5d_{run_id}.csv    — 1-5D signals: GO_SELECTIVE, size=1.0×PSE
        horizon_6_10d_{run_id}.csv   — 6-10D signals: GO_REDUCED,  size=0.70×PSE
        horizon_11_20d_{run_id}.csv  — 11-20D signals: MONITOR_ONLY, size=0
        horizon_blocked_{run_id}.csv — signals blocked by macro router
        horizon_summary_{run_id}.json — counts + macro bias snapshot

    The function is NON-CRITICAL — if the router module is not deployed or
    fails, the pipeline continues using the legacy single-bucket behaviour.
    The horizon_bucket column is patched into superbrain_enriched.csv so the
    EIL and EDE can read it without any schema changes.
    """
    logger.info("=" * 80)
    logger.info("PHASE 1B: MACRO HORIZON ROUTER")
    logger.info("=" * 80)

    if not cfg.HORIZON_ROUTER.exists():
        logger.warning(
            "⏭️  Horizon Router skipped — macro_horizon_router.py not deployed at: %s\n"
            "   Deploy macro_horizon_router.py to BASE_DIR to enable horizon-bucketed routing.\n"
            "   Pipeline continues in legacy single-bucket mode.",
            cfg.HORIZON_ROUTER,
        )
        return {"success": False, "reason": "router_not_deployed", "legacy_mode": True}

    try:
        import importlib.util as _ilu
        _hr_spec = _ilu.spec_from_file_location("macro_horizon_router", str(cfg.HORIZON_ROUTER))
        _hr_mod  = _ilu.module_from_spec(_hr_spec)
        # FIX-IMPORT-01: register module in sys.modules BEFORE exec_module.
        # Python 3.12 dataclasses._process_class() calls:
        #   sys.modules.get(cls.__module__).__dict__
        # to resolve forward-referenced type hints on Enum-typed fields.
        # If the module is not yet in sys.modules when exec_module runs,
        # that lookup returns None → AttributeError: 'NoneType' object has
        # no attribute '__dict__'. This is the actual root cause of the
        # Phase 1B crash — not the _raw field access fixed earlier.
        import sys as _sys
        _sys.modules["macro_horizon_router"] = _hr_mod
        _hr_spec.loader.exec_module(_hr_mod)

        # ── Load macro to extract horizon biases for logging ──────────────────
        with open(macro_path, "r", encoding="utf-8") as _f:
            _macro = json.load(_f)

        _biases = _hr_mod.extract_horizon_biases(_macro)
        for _hkey, _bias in _biases.items():
            logger.info(
                "   Horizon %-8s: %-15s  prob=%.1f%%  size=%.2f  action=%s",
                _hkey, _bias.direction, _bias.bullish_prob_pct,
                _bias.size_multiplier, _bias.action.value,
            )

        # ── Load discovery candidates ─────────────────────────────────────────
        import csv as _csv
        # FIX-HORIZON-INPUT: Router must read OI-enriched CSV (has real contract_dte).
        # Discovery CSV has no DTE — every signal blocks as INVALID_DTE.
        # OI runs before Phase 1B so vanguard_signals_enriched already exists.
        # Fallback chain: OI-enriched → options_intelligence → discovery (last resort).
        _oi_enriched_csv   = cfg.RUNS_DIR / run_id / "options" / f"vanguard_signals_enriched_{run_id}.csv"
        _oi_csv            = cfg.RUNS_DIR / run_id / "options" / f"options_intelligence_{run_id}.csv"
        _disc_csv_fallback = cfg.OUTPUT_DIR / f"discovery_candidates_ultimate_{run_id}.csv"

        if _oi_enriched_csv.exists() and _oi_enriched_csv.stat().st_size > 200:
            _disc_csv = _oi_enriched_csv
            logger.info("   Horizon Router input: OI-enriched CSV (real DTE available)")
        elif _oi_csv.exists() and _oi_csv.stat().st_size > 200:
            _disc_csv = _oi_csv
            logger.info("   Horizon Router input: options_intelligence CSV (fallback)")
        else:
            _disc_csv = _disc_csv_fallback
            logger.warning("   Horizon Router input: discovery CSV — no DTE, signals will block")
            if not _disc_csv.exists():
                _matches = list(cfg.OUTPUT_DIR.glob(f"discovery_candidates*{run_id}*.csv"))
                _disc_csv = _matches[0] if _matches else None

        if _disc_csv is None or not _disc_csv.exists():
            logger.warning(
                "⚠️  Horizon Router: discovery CSV not found for run %s — "
                "router will log biases only, no horizon CSVs written.",
                run_id,
            )
            return {
                "success": True,
                "reason": "no_discovery_csv",
                "biases": {k: v.action.value for k, v in _biases.items()},
                "legacy_mode": True,
            }

        with open(_disc_csv, "r", encoding="utf-8-sig", newline="") as _f:
            _reader = _csv.DictReader(_f)
            _candidates = list(_reader)
            _fieldnames = _reader.fieldnames or []

        if not _candidates:
            logger.warning("⚠️  Horizon Router: discovery CSV is empty — no signals to route")
            return {"success": True, "reason": "empty_discovery", "legacy_mode": True}

        # Phase 1B should only route option-scoped candidates. The OI-enriched
        # Vanguard file intentionally carries NOT_SCOPED names for audit
        # continuity, but those rows have no selected contract, no option
        # direction, and therefore no real DTE to validate. Sending them through
        # the router creates false INVALID_DTE blocks for names that were never
        # eligible for options routing.
        _excluded_not_scoped = 0
        if "options_verdict" in _fieldnames:
            _routeable_candidates = []
            for _row in _candidates:
                _ov = str(_row.get("options_verdict", "") or "").strip().upper()
                if _ov == "NOT_SCOPED":
                    _excluded_not_scoped += 1
                    continue
                _routeable_candidates.append(_row)

            if _excluded_not_scoped:
                logger.info(
                    "   Horizon Router excluded %d NOT_SCOPED rows (no option contract/DTE)",
                    _excluded_not_scoped,
                )
            _candidates = _routeable_candidates

        if not _candidates:
            logger.warning(
                "âš ï¸  Horizon Router: no option-scoped candidates after NOT_SCOPED filter"
            )
            return {"success": True, "reason": "no_option_scoped_candidates", "legacy_mode": True}

        # ── Route each candidate ──────────────────────────────────────────────
        # PATCH 3: Do NOT invent DTE defaults here. The router owns DTE validation.
        # Old code: int(float(_row.get("dte", 0) or _row.get("days_to_expiry", 7)))
        # laundered missing DTE into 7 before the router saw it, defeating the
        # BLOCK_INVALID_DTE gate added to the router. Pass raw values and let the
        # router decide.
        # PATCH 4: _first_present() helper avoids silent string coercion.
        _signals = []

        def _first_present(_row: dict, _keys: list, _default=None):
            for _k in _keys:
                _v = _row.get(_k)
                if _v not in (None, "", "nan", "NaN", "N/A", "NONE", "None"):
                    return _v
            return _default

        for _row in _candidates:
            _ticker = str(_row.get("ticker", "")).strip().upper()

            _instrument = _first_present(
                _row,
                ["instrument", "options_direction", "strategy_type", "direction"],
                "CALL",
            )

            # PATCH 3: pass raw DTE — None means missing → router blocks cleanly
            _dte_raw = _first_present(
                _row,
                ["contract_dte", "dte", "days_to_expiry", "DTE"],
                None,
            )

            _hold_raw = _first_present(
                _row,
                ["expected_holding_days", "hold_days", "horizon_days"],
                None,
            )

            _ltr_raw = _first_present(
                _row,
                ["ltr_result", "ltr_verdict", "trigger_go_eligible", "llr_result", "llr_true", "ltr_true"],
                False,
            )

            _phase_raw = _first_present(
                _row,
                ["phase_best", "wyckoff_phase", "wyckoff_phase_bucket", "phase_d_confirmed", "trigger_quality"],
                "",
            )
            _phase_str = str(_phase_raw).strip().upper()
            _phase_d_confirmed = _phase_str in (
                "D", "E", "PHASE_D", "PHASE_E", "STRONG", "SINGLE", "MARKDOWN", "DISTRIBUTION"
            )

            _vix_raw = _first_present(
                _row,
                ["vix_current", "vix_spot", "vix"],
                _macro.get("extras", {}).get("vix_spot", 18.0),
            )

            _signals.append({
                "ticker":                _ticker,
                "instrument":            _instrument,
                "dte":                   _dte_raw,          # PATCH 3: raw, not defaulted
                "expected_holding_days": _hold_raw,
                "ltr_true":              _ltr_raw,
                "phase_d_confirmed":     _phase_d_confirmed,
                "iv_regime":             _row.get("iv_regime", "UNKNOWN"),
                "vix_current":           _vix_raw,
                "_raw":                  _row,
            })

        _routed = _hr_mod.route_signals_by_horizon(macro_path, _signals)

        # ── Write horizon CSVs ────────────────────────────────────────────────
        _out_dir = cfg.RUNS_DIR / run_id / "horizon"
        _out_dir.mkdir(parents=True, exist_ok=True)
        _horizon_regime_state = str(_macro.get("regime_state", "") or "")
        _horizon_macro_conviction = float(_macro.get("macro_conviction", 0) or 0)
        _horizon_macro_momentum = float(_macro.get("macro_momentum_score", 0) or 0)

        _counts = {}
        _extra_horizon_fields = [
            "signal_id", "horizon_bucket", "contract_expiry_bucket", "horizon_action",
            "horizon_size_multiplier", "horizon_block_reason",
            "horizon_source", "router_version", "horizon_regime_state",
            "horizon_macro_conviction", "horizon_macro_momentum_score",
        ]
        _all_fieldnames = list(dict.fromkeys(list(_fieldnames) + _extra_horizon_fields))

        # PATCH 4: ticker→raw dict is collision-unsafe when same ticker has CALL + PUT.
        # This lookup is best-effort — downstream merge uses signal_id for exact matching.
        _ticker_to_raw = {s["ticker"]: s["_raw"] for s in _signals if s.get("ticker")}

        for _bucket, _bucket_signals in _routed.items():
            _out_path = _out_dir / f"horizon_{_bucket}_{run_id}.csv"
            with open(_out_path, "w", newline="", encoding="utf-8") as _f:
                _writer = _csv.DictWriter(_f, fieldnames=_all_fieldnames, extrasaction="ignore")
                _writer.writeheader()
                for _sig in _bucket_signals:
                    # Get original discovery row via ticker lookup (safe — no _raw on RoutedSignal)
                    _orig = _ticker_to_raw.get(_sig.ticker, {})
                    _out_row = dict(_orig)
                    _out_row["signal_id"]                = getattr(_sig, "signal_id", "")
                    # Router bucket = contract expiry; the thesis horizon stays Discovery's (ACK, 18 Sep 2026).
                    _out_row["contract_expiry_bucket"]   = _bucket
                    _out_row["horizon_action"]           = _sig.action.value
                    _out_row["horizon_size_multiplier"]  = _sig.size_multiplier
                    _out_row["horizon_block_reason"]     = _sig.block_reason
                    _out_row["horizon_source"]           = getattr(_sig, "horizon_source", "")
                    _out_row["router_version"]           = getattr(_sig, "router_version", "")
                    _out_row["horizon_regime_state"]     = _horizon_regime_state
                    _out_row["horizon_macro_conviction"] = _horizon_macro_conviction
                    _out_row["horizon_macro_momentum_score"] = _horizon_macro_momentum
                    _writer.writerow(_out_row)
            _counts[_bucket] = len(_bucket_signals)

        # ── Patch horizon_bucket into superbrain_enriched (if it already exists) ─
        _sb_path = cfg.RUNS_DIR / run_id / "superbrain" / f"superbrain_enriched_{run_id}.csv"
        if _sb_path.exists():
            try:
                import pandas as _pd
                _sb = _pd.read_csv(_sb_path)
                # Build lookup: ticker -> (bucket, size_multiplier)
                _lookup = {}
                for _bucket, _bucket_signals in _routed.items():
                    if _bucket == "blocked":
                        continue
                    for _sig in _bucket_signals:
                        # _sig is a RoutedSignal dataclass — access fields directly
                        _lookup[_sig.ticker] = {
                            "contract_expiry_bucket":  _bucket,
                            "horizon_action":          _sig.action.value,
                            "horizon_size_multiplier": float(_sig.size_multiplier),
                            "horizon_regime_state":    _horizon_regime_state,
                            "horizon_macro_conviction": _horizon_macro_conviction,
                            "horizon_macro_momentum_score": _horizon_macro_momentum,
                        }
                if _lookup:
                    _sb["contract_expiry_bucket"]  = _sb["ticker"].map(lambda t: _lookup.get(t, {}).get("contract_expiry_bucket", "unrouted"))
                    _sb["horizon_action"]          = _sb["ticker"].map(lambda t: _lookup.get(t, {}).get("horizon_action", "UNKNOWN"))
                    _sb["horizon_size_multiplier"] = _sb["ticker"].map(lambda t: _lookup.get(t, {}).get("horizon_size_multiplier", 0.0))
                    _sb["horizon_regime_state"]    = _sb["ticker"].map(lambda t: _lookup.get(t, {}).get("horizon_regime_state", _horizon_regime_state))
                    _sb["horizon_macro_conviction"] = _sb["ticker"].map(lambda t: _lookup.get(t, {}).get("horizon_macro_conviction", _horizon_macro_conviction))
                    _sb["horizon_macro_momentum_score"] = _sb["ticker"].map(lambda t: _lookup.get(t, {}).get("horizon_macro_momentum_score", _horizon_macro_momentum))
                    # SPRINT 1: Stamp macro trust fields into every row so MVE can compute signal_trust_score
                    _sb["macro_age_hours"]    = _macro_age_h
                    _sb["macro_generated_at"] = _macro_ts
                    _sb.to_csv(_sb_path, index=False)
                    logger.info("   Patched horizon_bucket into superbrain_enriched (%d rows)", len(_sb))
            except Exception as _patch_err:
                logger.warning("⚠️  Could not patch horizon into superbrain: %s", _patch_err)

        # ── Write summary JSON ────────────────────────────────────────────────
        # SPRINT 1: Compute macro_age_hours and macro_generated_at for trust scoring.
        _macro_ts = str(_macro.get("generated_at") or _macro.get("as_of_utc") or "")
        _macro_age_h = -1.0
        try:
            _macro_dt = _parse_utc_timestamp(_macro_ts)
            _macro_age_h = round((datetime.now(timezone.utc) - _macro_dt).total_seconds() / 3600, 1)
        except Exception:
            pass

        _summary = {
            "run_id":      run_id,
            "as_of_utc":   str(_macro.get("as_of_utc", "")),
            "macro_generated_at":  _macro_ts,
            "macro_age_hours":     _macro_age_h,
            "regime_state": str(_macro.get("regime_state", "")),
            "macro_conviction": float(_macro.get("macro_conviction", 0)),
            "macro_momentum_score": float(_macro.get("macro_momentum_score", 0)),
            "horizon_counts": _counts,
            # The production router is direction-agnostic and applies a 1.0
            # core multiplier. Macro probabilities remain useful context but
            # are not the values actually applied to candidate authority.
            "horizon_biases": {
                bucket: {
                    "direction": "DIRECTION_AGNOSTIC",
                    "action": "GO_SELECTIVE",
                    "size_multiplier": 1.0,
                    "authority": "CORE_HORIZON_ROUTING",
                }
                for bucket in _biases
            },
            "macro_advisory_horizon_biases": {
                k: {
                    "direction":        v.direction,
                    "bullish_prob_pct": v.bullish_prob_pct,
                    "action":           v.action.value,
                    "size_multiplier":  v.size_multiplier,
                    "authority":        "ADVISORY_ONLY_NOT_APPLIED",
                }
                for k, v in _biases.items()
            },
            "put_vix_threshold": cfg.PUT_PERMISSION_VIX_THRESHOLD,
            # SPRINT 2 — Direction-agnostic sizing table.
            # The external macro_horizon_router.py reads this to apply
            # sizing multipliers per direction rather than blocking.
            # CALL and PUT are both surfaced in all regimes.
            "macro_direction_sizing": cfg.MACRO_DIRECTION_SIZING,
            "macro_direction_sizing_default": cfg.MACRO_DIRECTION_SIZING_DEFAULT,
            "macro_direction_sizing_authority": "ADVISORY_ONLY_NOT_APPLIED",
        }
        _summary_path = _out_dir / f"horizon_summary_{run_id}.json"
        with open(_summary_path, "w", encoding="utf-8") as _f:
            json.dump(_summary, _f, indent=2)

        logger.info(
            "✅ Phase 1B (Horizon Router) — 1_5d=%d | 6_10d=%d | 11_20d=%d | blocked=%d",
            _counts.get("1_5d", 0),
            _counts.get("6_10d", 0),
            _counts.get("11_20d", 0),
            _counts.get("blocked", 0),
        )
        _hr_mod.log_routing_summary(_routed)
        return {"success": True, "counts": _counts, "biases": {k: v.action.value for k, v in _biases.items()}}

    except Exception as _hr_err:
        logger.warning(
            "⚠️  Phase 1B (Horizon Router) failed — pipeline continues in legacy mode. Error: %s",
            _hr_err,
        )
        return {"success": False, "reason": str(_hr_err), "legacy_mode": True}


# ============================================================ PHASE 1: DISCOVERY

def run_discovery(
    augmented_universe_path: Optional[Path] = None,
    scanner_context_path: Optional[Path] = None,
    run_id: Optional[str] = None,
    macro_source_path: Optional[Path] = None,
) -> Tuple[bool, Optional[dict], Optional[str]]:
    """Run ULTIMATE discovery script. Returns (ok, summary, discovery_run_id)."""
    logger.info("=" * 80)
    logger.info("PHASE 1: DISCOVERY")
    logger.info("=" * 80)

    universe_to_use = (augmented_universe_path
                       if augmented_universe_path and augmented_universe_path.exists()
                       else cfg.UNIVERSE_FILE)
    if augmented_universe_path and augmented_universe_path.exists():
        logger.info("   Universe: AUGMENTED (scanner tickers injected) → %s", universe_to_use.name)
    cmd = [
        sys.executable,
        str(cfg.DISCOVERY_ULTIMATE),
        "--universe", str(universe_to_use),
        "--progress-every", "100",
        "--force-update",
    ]
    if run_id:
        cmd += ["--run-id", run_id]
    # DIR-002 DSC-21: Discovery reads the same run-scoped macro snapshot as
    # the post-Discovery advisory rewrite (display only, rule 6).
    if macro_source_path and Path(macro_source_path).exists():
        cmd += ["--macro-path", str(macro_source_path)]

    # DISC-02: Pass scanner context so discovery can inject VMS scores into composite scoring.
    if scanner_context_path and scanner_context_path.exists():
        cmd += ["--scanner-context", str(scanner_context_path)]
        logger.info("   Scanner context: %s", scanner_context_path.name)

    ok = _run("Discovery ULTIMATE", cmd, critical=True)
    if not ok:
        return False, None, None

    summaries = (
        [cfg.OUTPUT_DIR / f"discovery_summary_ultimate_{run_id}.json"]
        if run_id
        else sorted(cfg.OUTPUT_DIR.glob("discovery_summary_ultimate_*.json"))
    )
    summaries = [path for path in summaries if path.exists()]
    if not summaries:
        logger.error("❌ No discovery summary file found after run\n")
        return False, None, None

    latest_summary = summaries[-1]
    with open(latest_summary, "r", encoding="utf-8") as f:
        summary = json.load(f)

    stem = latest_summary.stem
    parts = stem.split("_")
    discovery_run_id = "_".join(parts[-2:])
    if run_id and discovery_run_id != run_id:
        logger.error(
            "Discovery violated governed run identity: planned=%s emitted=%s",
            run_id,
            discovery_run_id,
        )
        return False, None, None
    logger.info(f"📁 Discovery output timestamp: {discovery_run_id}")

    return True, summary, discovery_run_id


def apply_macro_enrichment_to_discovery(run_id: str, macro_path: Path) -> bool:
    from contracts.macro_feed_lifecycle import legacy_feed_enabled
    if not legacy_feed_enabled('news'):
        logger.info('Retired enrichment delta: no separate Discovery overlay; accepted FULL macro packet retained')
        return True
    """Stamp additive macro-enrichment context onto discovery for Options scoring."""
    discovery_csv = cfg.OUTPUT_DIR / f"discovery_candidates_ultimate_{run_id}.csv"
    if not discovery_csv.exists():
        logger.warning("Macro enrichment discovery stamp skipped: missing discovery CSV: %s", discovery_csv)
        return False
    if not cfg.APPLY_MACRO_ENRICHMENT_DISCOVERY.exists():
        logger.warning(
            "Macro enrichment discovery stamp skipped: script not deployed: %s",
            cfg.APPLY_MACRO_ENRICHMENT_DISCOVERY,
        )
        return True

    report_path = cfg.OUTPUT_DIR / "qa" / f"macro_enrichment_discovery_{run_id}.json"
    ok = _run(
        "Macro Enrichment -> Discovery",
        [
            sys.executable,
            str(cfg.APPLY_MACRO_ENRICHMENT_DISCOVERY),
            "--discovery-csv",
            str(discovery_csv),
            "--macro-path",
            str(macro_path),
            "--report-path",
            str(report_path),
        ],
        critical=False,
    )
    if ok:
        logger.info("Macro enrichment discovery stamp complete -> %s", report_path)
    else:
        logger.warning("Macro enrichment discovery stamp failed; Options will run without narrative bonus")
    return ok


def merge_macro_enrichment_into_macro_latest(macro_path: Path, source_macro_path: Optional[Path] = None) -> bool:
    """
    Attach the GPT macro enrichment delta to macro_intelligence_latest.json before
    discovery. The merge is augment-only and cannot replace protected macro gates.
    """
    from contracts.macro_feed_lifecycle import legacy_feed_enabled
    if not legacy_feed_enabled('news'):
        logger.info('Retired enrichment delta: no legacy remerge; accepted FULL macro packet retained')
        return True
    try:
        selected = (pin_macro_enrichment_delta(macro_path, source_macro_path)
                    if source_macro_path is not None else find_macro_enrichment_delta(macro_path))
        if selected is None:
            logger.info("Macro enrichment ABSENT at capture: searched %s; no enrichment applied",
                        source_macro_path.parent if source_macro_path is not None else macro_path.parent)
            return True
        with open(macro_path, "r", encoding="utf-8") as fh:
            macro = json.load(fh)
        enrichment = load_macro_enrichment_delta(selected)
        merged = merge_macro_enrichment_delta(macro, enrichment)
        merged["macro_quant_packet"] = build_macro_quant_packet(merged, macro_path)
        write_json(macro_path, merged)
        exposure_count = len(
            ((merged.get("extras") or {}).get("macro_exposure_index") or {})
            if isinstance(merged.get("extras"), dict)
            else {}
        )
        logger.info(
            "✅ Macro enrichment merged before discovery: %s | exposure_tickers=%d",
            selected,
            exposure_count,
        )
        return True
    except Exception as exc:
        logger.error(
            "🔴 Macro enrichment pre-discovery merge failed. "
            "Discovery would run without GPT macro context: %s",
            exc,
        )
        return False


def apply_external_intel_review_lane(run_id: str, macro_path: Path) -> bool:
    """Annotate survivors and isolate macro/catalyst-only tickers for review."""
    discovery_csv = cfg.OUTPUT_DIR / f"discovery_candidates_ultimate_{run_id}.csv"
    if not discovery_csv.exists():
        logger.warning("External intel review lane skipped: missing discovery CSV: %s", discovery_csv)
        return False
    if not cfg.APPLY_EXTERNAL_INTEL_REVIEW_LANE.exists():
        logger.warning(
            "External intel review lane skipped: script not deployed: %s",
            cfg.APPLY_EXTERNAL_INTEL_REVIEW_LANE,
        )
        return False

    report_path = cfg.OUTPUT_DIR / "qa" / f"external_intel_review_lane_{run_id}.json"
    review_path = cfg.OUTPUT_DIR / f"external_intel_review_candidates_{run_id}.csv"
    ok = _run(
        "External Intel -> Discovery Review Lane",
        [
            sys.executable,
            str(cfg.APPLY_EXTERNAL_INTEL_REVIEW_LANE),
            "--discovery-csv",
            str(discovery_csv),
            "--macro-path",
            str(macro_path),
            "--review-output",
            str(review_path),
            "--report-path",
            str(report_path),
        ],
        critical=False,
    )
    if ok:
        logger.info(
            "External intel advisory lane complete -> %s (review=%s)",
            report_path,
            review_path,
        )
    else:
        logger.warning(
            "External intel advisory lane failed; core Discovery membership is unchanged"
        )
    return ok


# ============================================================ PHASE 2: QUALITY

def validate_quality(summary: dict) -> Tuple[bool, List[str]]:
    """Validate discovery output ratios and tier distribution."""
    logger.info("=" * 80)
    logger.info("PHASE 2: QUALITY VALIDATION")
    logger.info("=" * 80)

    issues: List[str] = []
    warnings: List[str] = []

    universe_size = summary.get("universe_size", 0)
    total_candidates = summary.get("total_candidates", 0)
    tier_0_early = summary.get("tier_0_early", 0)

    if universe_size == 0:
        issues.append("Universe size is 0 — summary file may be corrupt")
        return False, issues

    # Output-trust item 11 (ACK D11-4, 10 Oct 2026): under the thesis tier the gate is survivors >= the governed
    # share of the universe and at least one thesis GO (domain/thesis_tier.quality_issues); the legacy tier-ratio
    # rules run only when Discovery reports tier_source legacy_composite (rollback).
    if summary.get("tier_source") == "thesis_v1":
        from domain.thesis_tier import quality_issues
        issues.extend(quality_issues(summary))
        logger.info(f"   Universe        : {universe_size} tickers")
        logger.info(f"   Total Candidates: {total_candidates}")
        logger.info(f"   Thesis GO       : {summary.get('thesis_go')}")
    else:
        candidate_ratio = total_candidates / universe_size
        early_ratio = tier_0_early / universe_size

        logger.info(f"   Universe        : {universe_size} tickers")
        logger.info(f"   Total Candidates: {total_candidates} ({candidate_ratio*100:.1f}%)")
        logger.info(f"   Early Positions : {tier_0_early} ({early_ratio*100:.1f}%)")

        if candidate_ratio < cfg.EXPECTED_CANDIDATE_RATIO_MIN:
            issues.append(
                f"Too few candidates: {total_candidates} ({candidate_ratio*100:.1f}%) "
                f"— expected {cfg.EXPECTED_CANDIDATE_RATIO_MIN*100:.0f}–"
                f"{cfg.EXPECTED_CANDIDATE_RATIO_MAX*100:.0f}%. "
                f"Loosen compression threshold or lower tier minimums."
            )
        elif candidate_ratio > cfg.EXPECTED_CANDIDATE_RATIO_MAX:
            warnings.append(
                f"High candidate count: {total_candidates} ({candidate_ratio*100:.1f}%) "
                f"— consider tightening filters."
            )

        if early_ratio < cfg.EXPECTED_EARLY_RATIO_MIN:
            issues.append(
                f"Too few early positions: {tier_0_early} ({early_ratio*100:.1f}%) "
                f"— expected {cfg.EXPECTED_EARLY_RATIO_MIN*100:.1f}–"
                f"{cfg.EXPECTED_EARLY_RATIO_MAX*100:.1f}%. "
                f"Review early position thresholds in ULTIMATE script."
            )
        elif early_ratio > cfg.EXPECTED_EARLY_RATIO_MAX:
            warnings.append(f"High early position count: {tier_0_early} ({early_ratio*100:.1f}%)")

        tier_1 = summary.get("tier_1_confirmed", 0)
        tier_2 = summary.get("tier_2_observe", 0)
        if tier_1 == 0 and tier_2 == 0:
            issues.append("No Tier 1 or Tier 2 signals — logic may be broken")

    # Data freshness check — confirm discovery ran today, not on stale outputs.
    # summary["timestamp"] is the run execution time (format: YYYYMMDD_HHMMSS).
    # This catches cases where discovery CSV was read from a prior run.
    try:
        ts_str = summary.get("timestamp", "")
        if ts_str:
            run_date = ts_str[:8]  # YYYYMMDD
            today = datetime.now().strftime("%Y%m%d")
            if run_date != today:
                warnings.append(
                    f"Discovery timestamp {ts_str} is not today ({today}) — "
                    f"pipeline may be using stale discovery outputs."
                )
    except Exception:
        pass

    # Stale ticker count — populated by Discovery when Polygon fallback to cache fires.
    stale_count = summary.get("stale_ticker_count", 0)
    if stale_count > 0:
        stale_pct = stale_count / universe_size * 100 if universe_size > 0 else 0
        msg = (
            f"{stale_count} tickers ({stale_pct:.1f}%) used stale cached bar data "
            f"(Polygon fetch failed — prices may not be EOD)."
        )
        if stale_count > 50:
            warnings.append(msg)
        else:
            logger.info(f"   ℹ️  {msg}")

    for w in warnings:
        logger.warning(f"   ⚠️  {w}")

    if issues:
        logger.error("❌ QUALITY VALIDATION FAILED:")
        for iss in issues:
            logger.error(f"   - {iss}")
        return False, issues

    logger.info("✅ Quality validation PASSED\n")
    return True, []


# ============================================================ PHASE 3: REGRESSION

def detect_regression(summary: dict) -> None:
    """Compare to previous run. Logs warning on large swing — never blocks."""
    summaries = sorted(cfg.OUTPUT_DIR.glob("discovery_summary_ultimate_*.json"))
    if len(summaries) < 2:
        logger.info("⏭️  Regression check skipped (no previous run)\n")
        return
    try:
        with open(summaries[-2], "r", encoding="utf-8") as f:
            prev = json.load(f)
        prev_n = prev.get("total_candidates", 0)
        curr_n = summary.get("total_candidates", 0)
        if prev_n == 0:
            return
        change_pct = ((curr_n - prev_n) / prev_n) * 100
        logger.info(f"📊 Regression check: {prev_n} → {curr_n} candidates ({change_pct:+.1f}%)")
        if abs(change_pct) > 50:
            logger.warning(f"⚠️  Large change detected ({change_pct:+.1f}%) — review logic/market shift\n")
        else:
            logger.info("✅ Regression check OK\n")
    except Exception as e:
        logger.warning(f"⚠️  Regression check failed: {e}\n")


# ============================================================ PHASE 4: POSITION TRACKING

def run_position_tracking() -> bool:
    """Run position lifecycle tracker (non-critical)."""
    logger.info("=" * 80)
    logger.info("PHASE 4: POSITION TRACKING")
    logger.info("=" * 80)

    if not cfg.POSITION_TRACKER.exists():
        logger.warning("⏭️  Position tracker not found — skipping\n")
        return True

    return _run("Position Tracker", [sys.executable, str(cfg.POSITION_TRACKER)], critical=False)


# ============================================================ PHASE 4.5: PIN RUN DIRECTORY


def _update_run_meta_status(
    run_id: str,
    status: str,
    *,
    pipeline_mode: str | None = None,
) -> None:
    """Atomically advance operational run metadata without granting acceptance."""

    status_value = str(status or "").strip().upper()
    if status_value not in {"IN_PROGRESS", "COMPLETED", "ABORTED", "ACCEPTED"}:
        raise ValueError(f"invalid run status: {status}")
    path = cfg.RUNS_DIR / str(run_id) / "run_meta.json"
    payload: dict = {}
    if path.exists():
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    payload["run_status"] = status_value
    if pipeline_mode:
        payload["pipeline_mode"] = str(pipeline_mode).strip().upper()
    payload["status_updated_at_utc"] = datetime.now(timezone.utc).isoformat()
    from dataclasses import asdict as _asdict
    from contracts.dynamic_session_contract import (
        DynamicSessionFeatureFlags as _DynamicSessionFeatureFlags,
        FEATURE_FLAG_ENV_VARS as _FEATURE_FLAG_ENV_VARS,
        governed_runtime_profile_summary as _governed_runtime_profile_summary,
    )
    _resolved_flags = _asdict(_DynamicSessionFeatureFlags.from_environment())
    payload["feature_flag_contract_version"] = "AVS-DYNAMIC-SESSION-AUTHORITY/1.0.0"
    payload["ddd_runtime_profile"] = _governed_runtime_profile_summary()
    payload["resolved_feature_flags"] = dict(
        zip(_FEATURE_FLAG_ENV_VARS, _resolved_flags.values(), strict=True)
    )
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.parent.mkdir(parents=True, exist_ok=True)
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(path)


def _integrate_provider_completeness_into_run_meta(
    run_id: str,
    *,
    options_summary_path: Path,
    operator_mode: str,
) -> dict:
    """Merge the governed Stage-1 provider-finality result into run_meta_v2.

    Ticker exceptions are already retained by Options Intelligence. This
    boundary only decides whether the complete run may represent a normal
    completed-session baseline.
    """

    summary = json.loads(options_summary_path.read_text(encoding="utf-8-sig"))
    evidence = summary.get("provider_completeness_evidence")
    if not isinstance(evidence, dict):
        raise ValueError("Options summary has no provider_completeness_evidence")
    if evidence.get("threshold_version") != "provider_completeness_v1":
        raise ValueError("Options summary has an unsupported provider completeness contract")
    if str(evidence.get("status") or "").upper() != "ASSESSED":
        raise ValueError(
            "provider completeness was not assessed: "
            + str(evidence.get("reason") or evidence.get("status") or "UNKNOWN")
        )

    path = cfg.RUNS_DIR / str(run_id) / "run_meta.json"
    if not path.is_file():
        raise FileNotFoundError(path)
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if payload.get("run_meta_schema_version") != "run_meta_v2":
        raise ValueError("provider completeness requires run_meta_v2")

    git_describe = str(payload.get("git_describe") or "UNAVAILABLE")
    baseline_commit = str(payload.get("baseline_commit_hash") or "UNAVAILABLE")
    code_receipt = payload.get("code_receipt") or {}
    from orchestrator.production_eligibility import code_identity_reasons
    code_reasons = code_identity_reasons(payload)
    dirty = bool(code_reasons)
    mode = str(operator_mode or "STANDARD").strip().upper()
    provider_eligible = bool(evidence.get("normal_completed_session_eligible"))
    from domain.run_planning import resolve_run_condition
    from domain.session_authority import SessionPhase

    planned_condition = str((payload.get("dynamic_plan") or {}).get("run_condition") or "")
    try:
        run_condition = resolve_run_condition(
            requested_action=(payload.get("dynamic_plan") or {}).get("resolved_action") or "BUILD_THESIS",
            session_phase=(payload.get("dynamic_plan") or {}).get("session_state") or SessionPhase.AFTER_HOURS.value,
            operator_mode="TEST" if dirty and mode != "LIVE_PROVING" else mode,
            code_dirty=dirty,
        ).value
    except (TypeError, ValueError):
        run_condition = planned_condition or "TEST"
    if run_condition == "NORMAL_COMPLETED_SESSION" and not provider_eligible:
        run_condition = "TEST"

    dynamic_plan = payload.get("dynamic_plan") or {}
    runtime_profile = payload.get("ddd_runtime_profile") or {}
    payload.update(
        {
            "run_condition": run_condition,
            "baseline_eligible": run_condition == "NORMAL_COMPLETED_SESSION",
            "classification_status": "FINAL",
            "planned_run_condition": planned_condition or None,
            "baseline_ineligibility_reason": (
                None if run_condition == "NORMAL_COMPLETED_SESSION" else
                "LIVE_PROVING" if run_condition == "LIVE_PROVING" else
                ",".join(code_reasons + (("PROVIDER_NOT_COMPLETED_SESSION",) if not provider_eligible else ())) or run_condition
            ),
            # ACK 8 Oct 2026: a live-proving run states how it differs from a clean completed-session baseline.
            **({"baseline_ineligibility_reason": "LIVE_PROVING",
                "live_proving_deviations": list(code_reasons) + (
                    ["PROVIDER_NOT_COMPLETED_SESSION"] if not provider_eligible else [])}
               if run_condition == "LIVE_PROVING" else {}),
            "code_identity": {
                "commit_hash": baseline_commit,
                "dirty": dirty,
                "git_describe": git_describe,
                **({"receipt": code_receipt} if code_receipt else {}),
            },
            "config_identity": {
                "profile_hash": runtime_profile.get("sha256"),
                "release_id": runtime_profile.get("release_id"),
                "governed_constants_sha256": evidence.get(
                    "governed_constants_sha256"
                ),
            },
            "session_date": dynamic_plan.get("last_completed_session"),
            "evidence_cutoff_utc": dynamic_plan.get("evidence_cutoff_utc"),
            "operator_mode": mode,
            "provider_completeness_evidence": evidence,
        }
    )
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(path)
    return payload

def assert_finalise_preconditions(
    planned,
    *,
    accepted_thesis,
    provider_session_finalised: bool,
) -> None:
    """Guard the two conditions a FINALISE dispatch must satisfy.

    AVS-FIX-001 W0.6 (QT-D13). FINALISE and BUILD_THESIS shared one callback
    object, so nothing at the dispatch boundary distinguished them. The
    conditions below are also enforced upstream; this is defence in depth at
    the point of execution, not a second authority — it can only refuse, never
    permit, and it grants no capital authority of any kind.

    1. Provider-finalised evidence. Rev 1.1 §8.3 allows a current session to be
       finalised only once the provider reports it closed.
    2. A new run identity. `resolve_dispatch_plan` mints a fresh run id for
       FINALISE — but only when the operator did not pass one. `--finalise
       --run-id <the accepted thesis's run>` resolves `selected_run_id` to that
       very run, and the evening workflow would then write into the accepted
       thesis's own run directory. That is the overwrite this refuses.
    """

    if not provider_session_finalised:
        raise RuntimeError("FINALISE requires provider-finalised session evidence")
    accepted_run_id = getattr(accepted_thesis, "pipeline_run_id", None)
    if accepted_run_id and planned.pipeline_run_id == accepted_run_id:
        raise RuntimeError(
            "FINALISE must mint a new run identity; refusing to overwrite "
            f"accepted thesis run {accepted_run_id}"
        )


EMPIRICAL_PATH_CALIBRATION_PATH = cfg.BASE_DIR / "config" / "calibration" / "volatility_range_calibration_v1.json"
EMPIRICAL_SHARE_PRICE_DB = cfg.BASE_DIR / "data" / "canonical" / "historical_prices.sqlite"


def _share_spread_for(price_db, ticker: str, cutoff_date: str):
    """Abdi-Ranaldo share spread from the price store (read-only), bars up to and including cutoff_date."""
    import sqlite3 as _sqlite3
    from empirical_option_ev import PATH_SETTINGS, abdi_ranaldo_spread
    try:
        with _sqlite3.connect(f"file:{Path(price_db).as_posix()}?mode=ro", uri=True) as con:
            rows = con.execute(
                "SELECT high, low, close FROM ohlcv_daily WHERE ticker = ? AND bar_status = 'COMPLETE' "
                "AND trading_date <= ? ORDER BY trading_date DESC LIMIT ?",
                (str(ticker).upper(), cutoff_date, PATH_SETTINGS["share_spread_window_sessions"]),
            ).fetchall()
    except _sqlite3.Error:
        return None
    rows.reverse()
    return abdi_ranaldo_spread([r[0] for r in rows], [r[1] for r in rows], [r[2] for r in rows])


def run_empirical_option_ev_shadow_stage(run_id: str) -> dict[str, object]:
    """Value each selected contract with empirical_option_ev in SHADOW (item 2, ACK 17 Sep 2026).

    Writes emp_* columns into the evening options output after the Layer 3 merge (the module needs the
    ticker volatility forecast). NO AUTHORITY: nothing may branch on emp_*; the columns exist so the
    outcome scorer can test the valuation on forward sessions. NON-CRITICAL: every failure is a named
    status in diagnostics/empirical_option_ev_<run_id>.json.
    """
    summary: dict[str, object] = {
        "run_id": run_id, "stage": "EMPIRICAL_OPTION_EV_SHADOW", "authority": "NO_AUTHORITY",
        "can_grant_capital": False, "status": "NOT_RUN", "reason": "",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
    }

    def _publish() -> dict[str, object]:
        try:
            destination = cfg.RUNS_DIR / str(run_id) / "diagnostics" / f"empirical_option_ev_{run_id}.json"
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
            summary["artefact"] = str(destination)
        except Exception as write_error:
            logger.warning("Empirical option EV summary not written (non-critical): %s", write_error)
        return summary

    options_path = cfg.RUNS_DIR / run_id / "options" / f"options_intelligence_{run_id}.csv"
    if not options_path.exists():
        summary["status"] = "SKIPPED"
        summary["reason"] = "OPTIONS_OUTPUT_NOT_FOUND"
        return _publish()
    try:
        import pandas as pd
        from empirical_option_ev import (
            EMPTY_COLUMNS, PATH_CALIBRATION_UNAVAILABLE, PATH_COLUMNS, PATH_SETTINGS, PREFERENCE_UNAVAILABLE,
            QUALITY_NO_SELECTED_CONTRACT, SHARE_COLUMNS, candidate_from_options_row, compute_empirical_option_ev,
            compute_path_expression_ev, path_inputs_from_options_row,
        )
        cutoff_date = f"{run_id[:4]}-{run_id[4:6]}-{run_id[6:8]}"
        path_columns = list(PATH_COLUMNS) + [c for c in SHARE_COLUMNS if c not in PATH_COLUMNS]
        calibration = None
        try:
            if Path(EMPIRICAL_PATH_CALIBRATION_PATH).is_file():
                calibration = json.loads(Path(EMPIRICAL_PATH_CALIBRATION_PATH).read_text(encoding="utf-8"))
                if calibration.get("version") != "volatility_range_calibration_v1":
                    calibration = None
        except (OSError, ValueError):
            calibration = None
        summary["path_settings"] = {k: PATH_SETTINGS[k] for k in ("paths", "seed", "version")}
        # ACK D2(a): value over the governed thesis window; unresolvable means every row is flagged, never defaulted.
        try:
            from datetime import date as _date
            from avshunter.config.adapters import load_registry
            thesis_window = int(load_registry().resolve(_date.fromisoformat(cutoff_date))
                                .get("outcome.window_sessions").value)
        except Exception as exc:  # noqa: BLE001 - recorded in the stage summary
            thesis_window = None
            summary["thesis_window_error"] = f"{type(exc).__name__}: {exc}"
        summary["thesis_window_sessions"] = thesis_window
        summary["path_calibration"] = str(EMPIRICAL_PATH_CALIBRATION_PATH) if calibration else None
        options = pd.read_csv(options_path, low_memory=False)
        options = options.drop(columns=[c for c in options.columns if c in EMPTY_COLUMNS or c in path_columns],
                               errors="ignore")
        symbol_column = "contract_occ_symbol" if "contract_occ_symbol" in options.columns else "contract_symbol"
        results, path_results = [], []
        for row in options.to_dict("records"):
            symbol = row.get(symbol_column)
            if not isinstance(symbol, str) or not symbol.strip():
                result = {column: None for column in EMPTY_COLUMNS}
                result["emp_quality_flag"] = QUALITY_NO_SELECTED_CONTRACT
                path_result = {column: None for column in path_columns}
                path_result["emp_path_quality_flag"] = QUALITY_NO_SELECTED_CONTRACT
                path_result["emp_expression_preference"] = PREFERENCE_UNAVAILABLE
            else:
                result = compute_empirical_option_ev(candidate_from_options_row(row))
                inputs = path_inputs_from_options_row(row, thesis_window_sessions=thesis_window)
                source = inputs.pop("forecast_source")
                if calibration is None:
                    path_result = {column: None for column in path_columns}
                    path_result["emp_path_quality_flag"] = PATH_CALIBRATION_UNAVAILABLE
                    path_result["emp_expression_preference"] = PREFERENCE_UNAVAILABLE
                else:
                    share_spread = _share_spread_for(EMPIRICAL_SHARE_PRICE_DB, row.get("ticker"), cutoff_date)
                    path_result = compute_path_expression_ev(**inputs, share_spread=share_spread,
                                                             calibration=calibration, paths=PATH_SETTINGS["paths"],
                                                             seed=PATH_SETTINGS["seed"])
                path_result["emp_path_forecast_source"] = source
            results.append(result)
            path_results.append(path_result)
        emp = pd.DataFrame(results, columns=list(EMPTY_COLUMNS), index=options.index)
        emp_path = pd.DataFrame(path_results, columns=path_columns, index=options.index)
        pd.concat([options, emp, emp_path], axis=1).to_csv(options_path, index=False)
        summary["path_quality_flags"] = emp_path["emp_path_quality_flag"].value_counts().to_dict()
        summary["share_quality_flags"] = emp_path["emp_share_quality_flag"].value_counts().to_dict()
        summary["preference_counts"] = emp_path.loc[
            emp_path["emp_path_quality_flag"] != QUALITY_NO_SELECTED_CONTRACT, "emp_expression_preference"
        ].value_counts().to_dict()
        summary["status"] = "COMPLETED"
        summary["rows"] = len(options)
        summary["quality_flags"] = emp["emp_quality_flag"].value_counts().to_dict()
        logger.info("✅ Empirical option EV (shadow): %s", summary["quality_flags"])
    except Exception as ev_error:
        summary["status"] = "FAILED"
        summary["reason"] = f"{type(ev_error).__name__}: {ev_error}"
        logger.warning("⚠️  Empirical option EV shadow stage failed (non-critical): %s", ev_error)
    return _publish()


C12_OUTCOME_SCORING_TIMEOUT_SECONDS = 1800   # full scorer run measured at ~2 minutes on 17 Sep 2026


def _open_records_for(session_date):
    from avshunter.c12_outcome.signal_ledger import open_ledger, open_records
    return open_records(open_ledger(read_only=True), session_date)


def _open_record_request_budget(session_date) -> int:
    from avshunter.config.adapters import load_registry
    return int(load_registry().resolve(session_date).get("market_data.daily_credit_budget").value)


def run_open_record_capture_stage(run_id: str, session_date, *, load_records=None, capture=None,
                                  max_requests: int | None = None) -> dict[str, object]:
    """P0-4 (ACK 18 Sep 2026): keep a daily exact-session mark for every open ticket until it exits.

    Fetches the completed session's chain only for open tickets whose contract is not already stored (a ticker that
    left the candidate list keeps its marks). DATA_CAPTURE_ONLY and NON-CRITICAL: it never raises, never changes a
    candidate or decision, and writes ``capture/open_record_coverage_<run_id>.json``.
    """
    summary: dict[str, object] = {"run_id": run_id, "stage": "OPEN_RECORD_CAPTURE",
                                  "authority": "DATA_CAPTURE_ONLY", "session_date": str(session_date)}
    try:
        from orchestrator.completed_session_gex import capture_open_record_chains
        records = (load_records or _open_records_for)(session_date)
        budget = max_requests if max_requests is not None else _open_record_request_budget(session_date)
        summary.update((capture or capture_open_record_chains)(
            repository_root=cfg.BASE_DIR, run_id=run_id, session_date=session_date, records=records,
            max_requests=budget))
    except Exception as error:      # noqa: BLE001 - recorded, never raised
        summary.update(status="FAILED", reason=f"{type(error).__name__}: {error}")
    try:
        destination = cfg.RUNS_DIR / run_id / "capture" / f"open_record_coverage_{run_id}.json"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    except Exception as write_error:      # noqa: BLE001
        logger.warning("Open-record capture coverage not written (non-critical): %s", write_error)
    logger.info("Open-record capture: status=%s captured=%s", summary.get("status"), summary.get("captured"))
    return summary


def run_c12_outcome_scoring_stage(run_id: str, runner=subprocess.run) -> dict[str, object]:
    """Score recorded predictions against realised outcomes after a completed evening run.

    ACK 17 Sep 2026 (item 1). Runs ``python -m avshunter.c12_outcome all`` (ingest books,
    underlying and expression outcomes, conditions, matched base rate, report) as a subprocess
    so the rebuild package stays isolated from pipeline imports.

    NON-CRITICAL and OBSERVATION_ONLY, like outcome maturation: every failure is a named
    status in ``diagnostics/outcome_scoring_<run_id>.json``; nothing here can abort the run
    or change any decision.
    """
    summary: dict[str, object] = {
        "run_id": run_id,
        "stage": "C12_OUTCOME_SCORING",
        "authority": "OBSERVATION_ONLY",
        "can_grant_capital": False,
        "status": "NOT_RUN",
        "reason": "",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    cmd = [sys.executable, "-m", "avshunter.c12_outcome", "all"]
    summary["command"] = " ".join(cmd[1:])
    try:
        result = runner(
            cmd,
            cwd=str(cfg.BASE_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=C12_OUTCOME_SCORING_TIMEOUT_SECONDS,
        )
        summary["exit_code"] = result.returncode
        if result.returncode == 0:
            summary["status"] = "COMPLETED"
            try:
                text = result.stdout or ""
                summary["scorer_result"] = json.loads(text[text.index("{"):]) if "{" in text else {}
            except (ValueError, json.JSONDecodeError):
                summary["scorer_result"] = {}
                summary["reason"] = "SCORER_OUTPUT_NOT_JSON"
            logger.info("✅ C12 outcome scoring complete: %s", (summary.get("scorer_result") or {}).get("report", ""))
        else:
            summary["status"] = "FAILED"
            summary["reason"] = ((result.stderr or "") + (result.stdout or ""))[-2000:]
            logger.warning("⚠️  C12 outcome scoring FAILED (non-critical, exit %s)", result.returncode)
    except subprocess.TimeoutExpired:
        summary["status"] = "FAILED"
        summary["reason"] = f"TIMEOUT after {C12_OUTCOME_SCORING_TIMEOUT_SECONDS}s"
        logger.warning("⚠️  C12 outcome scoring TIMEOUT (non-critical)")
    except Exception as scoring_error:
        summary["status"] = "FAILED"
        summary["reason"] = f"{type(scoring_error).__name__}: {scoring_error}"
        logger.warning("⚠️  C12 outcome scoring could not run (non-critical): %s", scoring_error)
    summary["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
    try:
        destination = cfg.RUNS_DIR / str(run_id) / "diagnostics" / f"outcome_scoring_{run_id}.json"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
        summary["artefact"] = str(destination)
    except Exception as write_error:
        logger.warning("C12 outcome scoring summary not written (non-critical): %s", write_error)
    return summary


def run_outcome_maturation_stage(run_id: str) -> dict[str, object]:
    """Mature 1/2/3/5/10/20-session outcomes for every ledger candidate.

    AVS-FIX-001 W3.9 extended by AVS-FIX-002 Stage 6. This is the item
    that makes calibration possible: without matured outcomes every tier
    boundary and every threshold in the system is an assertion. Nothing reads
    the outcomes yet, which is exactly why they have to start accumulating now.

    It matures EVERY CANDIDATE_DECISION in the ledger, including rejected and
    deferred ones, so the counterfactual arm exists. It makes no provider call:
    outcomes come from the canonical completed-session price history.

    NON-CRITICAL and OBSERVATION_ONLY. Every failure degrades to a named status
    and a warning; none can abort a run or change any authority. The summary is
    written into the run directory so the stage can be evidenced from an
    artefact rather than a log line, and so a skipped stage is visible: the
    previous nesting made an absent price database indistinguishable from a
    stage that ran and found nothing.
    """

    summary: dict[str, object] = {
        "run_id": run_id,
        "stage": "OUTCOME_MATURATION",
        "authority": "OBSERVATION_ONLY",
        "can_grant_capital": False,
        "status": "NOT_RUN",
        "reason": "",
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
    }

    def _publish() -> dict[str, object]:
        try:
            destination = (
                cfg.RUNS_DIR / str(run_id) / "diagnostics"
                / f"outcome_maturation_{run_id}.json"
            )
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(
                json.dumps(summary, indent=2, default=str), encoding="utf-8"
            )
            summary["artefact"] = str(destination)
        except Exception as write_error:
            logger.warning(
                "Outcome maturation summary not written (non-critical): %s",
                write_error,
            )
        return summary

    try:
        from contracts.dynamic_session_contract import DynamicSessionFeatureFlags

        if not DynamicSessionFeatureFlags.from_environment().decision_outcome_ledger:
            summary["status"] = "SKIPPED"
            summary["reason"] = "DECISION_LEDGER_FLAG_DISABLED"
            logger.info("Outcome maturation: SKIPPED (decision ledger flag disabled)")
            return _publish()

        ledger_path = (
            cfg.RUNS_DIR.parent.parent / "canonical" / "decision_outcome_ledger.sqlite"
        )
        price_path = (
            cfg.RUNS_DIR.parent.parent / "canonical" / "historical_prices.sqlite"
        )
        summary["ledger_path"] = str(ledger_path)
        summary["price_database_path"] = str(price_path)

        if not price_path.is_file():
            # A named absence, not silence. Outcomes cannot be computed without
            # completed-session prices, and the operator needs to know the
            # calibration record did not advance tonight.
            summary["status"] = "DEFERRED"
            summary["reason"] = "CANONICAL_PRICE_HISTORY_UNAVAILABLE"
            logger.warning(
                "Outcome maturation DEFERRED: canonical price history not found "
                "at %s; no outcomes matured this run",
                price_path,
            )
            return _publish()

        from canonical_data.decision_outcome_ledger import DecisionOutcomeLedger
        from canonical_data.historical_prices import HistoricalPriceDatabase
        from canonical_data.outcome_maturation import mature_candidate_outcomes
        from canonical_data.outcome_learning import (
            STAGE6_OUTCOME_HORIZONS,
            build_outcome_learning_snapshot,
            learning_policy_from_config,
            write_outcome_learning_snapshot,
        )

        price_database = HistoricalPriceDatabase(price_path)
        price_health = price_database.health()
        summary["price_database_health"] = price_health
        if not bool((price_health.get("schema") or {}).get("valid")) or (
            price_health.get("integrity_check") != "ok"
        ):
            summary["status"] = "DEFERRED"
            summary["reason"] = "CANONICAL_PRICE_HISTORY_HEALTH_FAILED"
            logger.warning(
                "Outcome maturation DEFERRED: canonical price history failed health check"
            )
            return _publish()

        def _read_completed_history(ticker: str, start_date: str):
            return price_database.read(
                ticker, start_date=start_date, completed_only=True
            )

        result = mature_candidate_outcomes(
            DecisionOutcomeLedger(ledger_path),
            read_completed_history=_read_completed_history,
            as_of_utc=datetime.now(timezone.utc).isoformat(),
            horizons=STAGE6_OUTCOME_HORIZONS,
        )
        summary["status"] = "COMPLETE"
        summary.update(result.to_dict())
        # MON-004: technical bridge only.  The control plane contains a large
        # historical backlog, so activation is explicit and each run is capped.
        # No option label has decision or capital authority.
        summary["option_outcome_capture"] = {
            "status": "SKIPPED",
            "reason": "AVSHUNTER_OPTION_OUTCOME_CAPTURE_ENABLED_NOT_SET",
            "authority": "OBSERVATION_ONLY",
            "can_grant_capital": False,
        }
        if os.environ.get("AVSHUNTER_OPTION_OUTCOME_CAPTURE_ENABLED", "0").strip().lower() in {
            "1", "true", "yes",
        }:
            try:
                from canonical_data.registry import CanonicalRegistry
                from canonical_data.option_liquidity_lifecycle import OptionLiquidityLifecycleStore
                from canonical_data.option_outcome_maturation import capture_matured_option_batch
                from canonical_data.phantom_outcome_source import PhantomOutcomeSourceReader

                control_path = cfg.BASE_DIR / "data" / "canonical" / "control_plane.sqlite"
                phantom_path = cfg.BASE_DIR / "data" / "phantom" / "phantom_history.db"
                if not control_path.is_file():
                    summary["option_outcome_capture"] = {
                        "status": "DEFERRED", "reason": "CONTROL_PLANE_UNAVAILABLE",
                        "authority": "OBSERVATION_ONLY", "can_grant_capital": False,
                    }
                elif not phantom_path.is_file():
                    summary["option_outcome_capture"] = {
                        "status": "DEFERRED", "reason": "PHANTOM_SOURCE_UNAVAILABLE",
                        "authority": "OBSERVATION_ONLY", "can_grant_capital": False,
                    }
                else:
                    import shutil
                    free_bytes = shutil.disk_usage(control_path.parent).free
                    if free_bytes < 1_073_741_824:
                        summary["option_outcome_capture"] = {
                            "status": "DEFERRED", "reason": "DISK_HEADROOM_BELOW_1_GIB",
                            "disk_free_bytes": free_bytes,
                            "authority": "OBSERVATION_ONLY", "can_grant_capital": False,
                        }
                    else:
                        control_store = OptionLiquidityLifecycleStore(CanonicalRegistry(control_path))
                        batch = capture_matured_option_batch(
                            control_store, price_database,
                            evaluation_cutoff_utc=datetime.now(timezone.utc),
                            current_run_id=run_id,
                            candidate_scan_limit=100, capture_limit=10,
                            phantom_source_reader=PhantomOutcomeSourceReader(
                                control_path, phantom_path,
                            ),
                        )
                        summary["option_outcome_capture"] = {
                            "status": (
                                "BOUNDED_RESEARCH_BATCH" if not batch.errors
                                and batch.population_reconciled else "PARTIAL"
                            ),
                            "disk_free_bytes": free_bytes,
                            **batch.to_dict(),
                        }
            except Exception as option_capture_error:
                summary["option_outcome_capture"] = {
                    "status": "FAILED",
                    "reason": f"{type(option_capture_error).__name__}: {option_capture_error}",
                    "authority": "OBSERVATION_ONLY", "can_grant_capital": False,
                }
                logger.warning(
                    "Option outcome capture failed (non-critical): %s",
                    option_capture_error,
                )
        governed_constants = cfg.BASE_DIR / "config" / "governed_constants_v1.json"
        learning_snapshot = build_outcome_learning_snapshot(
            DecisionOutcomeLedger(ledger_path),
            policy=learning_policy_from_config(governed_constants),
            control_plane_path=(
                cfg.BASE_DIR / "data" / "canonical" / "control_plane.sqlite"
            ),
        )
        learning_path = (
            cfg.RUNS_DIR / str(run_id) / "diagnostics"
            / f"outcome_learning_{run_id}.json"
        )
        write_outcome_learning_snapshot(learning_path, learning_snapshot)
        summary["learning_snapshot_path"] = str(learning_path)
        summary["learning_summary"] = learning_snapshot["summary"]
        summary["model_activation"] = learning_snapshot["model_activation"]
        logger.info(
            "Outcome maturation: candidates=%d eligible=%d evaluated=%d "
            "appended=%d already=%d deferred=%d ineligible=%d exceptions=%d "
            "API_requests=0 authority=OBSERVATION_ONLY",
            result.candidate_events,
            result.eligible_candidates,
            result.outcomes_evaluated,
            result.outcomes_appended,
            result.outcomes_already_present,
            result.deferred_horizons,
            result.ineligible_candidates,
            result.data_exceptions,
        )
        logger.info(
            "Stage 6 learning: records=%d eligible=%d state=%s can_activate=%s "
            "authority=OBSERVATION_ONLY",
            learning_snapshot["summary"]["complete_outcomes"],
            learning_snapshot["summary"]["fit_eligible_records"],
            learning_snapshot["model_activation"]["state"],
            learning_snapshot["model_activation"]["can_activate"],
        )
    except Exception as error:
        # Governed degradation: an observation stage never aborts a run.
        summary["status"] = "FAILED"
        summary["reason"] = f"{type(error).__name__}: {error}"
        logger.warning(
            "Outcome maturation failed (non-critical, no authority changed): %s",
            error,
        )
    return _publish()


def _git_baseline_identity() -> dict[str, str]:
    """Return the code identity a run is reproducible from.

    AVS-FIX-001 W0.1. `baseline_commit_hash` alone says which SHA a run used
    but not which *released baseline* it belongs to, and nothing about whether
    the working tree was dirty when the run started. `git describe --tags
    --always --dirty` answers both, so every run traces back to a tag
    (avs-baseline-20260906 and its successors), not just to a SHA.

    Never raises: an unavailable git is recorded as "UNAVAILABLE" rather than
    aborting a run, consistent with the pre-existing behaviour of the hash.
    """

    def _git(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", *args],
                cwd=cfg.BASE_DIR,
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout.strip() or "UNAVAILABLE"
        except Exception:
            return "UNAVAILABLE"

    return {
        "baseline_commit_hash": _git("rev-parse", "HEAD"),
        "git_describe": _git("describe", "--tags", "--always", "--dirty"),
    }


def _capture_code_receipt(
    run_dir: Path, commit: str, *, approved_untracked: tuple[str, ...] = (),
) -> dict:
    """Capture the tracked diff and explicitly approved untracked proving source."""
    base = Path(cfg.BASE_DIR).resolve()

    def source_bytes(paths: tuple[str, ...]) -> dict[str, bytes]:
        snapshot = {}
        total = 0
        for name in paths:
            relative = Path(name)
            if relative.is_absolute() or relative.drive or ".." in relative.parts:
                raise ValueError("Untracked source escapes the checkout")
            path = base
            for part in relative.parts:
                path /= part
                info = path.lstat()
                if (stat.S_ISLNK(info.st_mode)
                        or getattr(info, "st_file_attributes", 0)
                        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
                    raise ValueError("Untracked source path contains a link")
            if not relative.parts or not stat.S_ISREG(info.st_mode):
                raise ValueError("Untracked source is not a regular file")
            with path.open("rb") as stream:
                data = stream.read(16 * 1024 * 1024 - total + 1)
            total += len(data)
            if total > 16 * 1024 * 1024:
                raise ValueError("Untracked source snapshot exceeds 16 MiB")
            snapshot[name] = data
        return snapshot
    def git(*args: str) -> bytes:
        return subprocess.run(
            ["git", "-C", str(cfg.BASE_DIR), *args],
            check=True, capture_output=True, timeout=20,
        ).stdout

    try:
        if commit == "UNAVAILABLE" or git("rev-parse", "HEAD").decode().strip() != commit:
            return {"state": "UNVERIFIED_HEAD"}
        tracked = git("status", "--porcelain=v1", "-z", "--untracked-files=no")
        untracked = git("ls-files", "--others", "--exclude-standard", "-z")
        diff = git("diff", "--binary", "--no-ext-diff", "--no-textconv", commit, "--")
        names = tuple(os.fsdecode(name) for name in untracked.split(b"\0") if name)
        approved = bool(names and set(names) == set(approved_untracked))
        snapshot = source_bytes(names) if approved else {}
        if (tracked != git("status", "--porcelain=v1", "-z", "--untracked-files=no")
                or untracked != git("ls-files", "--others", "--exclude-standard", "-z")
                or diff != git("diff", "--binary", "--no-ext-diff", "--no-textconv", commit, "--")
                or git("rev-parse", "HEAD").decode().strip() != commit
                or (approved and snapshot != source_bytes(names))):
            return {"state": "UNSTABLE_CHECKOUT"}
        if not tracked and not untracked:
            return {"state": "CLEAN_COMMIT"}
        state = "DIRTY_SNAPSHOT" if approved else "PARTIAL_UNTRACKED" if untracked else "TRACKED_PATCH"
        receipt = {"state": state,
                   "untracked_count": untracked.count(b"\0")}
        if diff:
            patch = run_dir / "run_code.patch"
            temporary = patch.with_suffix(".tmp")
            temporary.write_bytes(diff)
            temporary.replace(patch)
            receipt.update(patch_path=patch.name, patch_sha256=hashlib.sha256(diff).hexdigest())
        if snapshot:
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for name, data in snapshot.items():
                    archive.writestr(name, data)
            payload = buffer.getvalue()
            archive_path = run_dir / "run_untracked_source.zip"
            temporary = archive_path.with_suffix(".tmp")
            temporary.write_bytes(payload)
            temporary.replace(archive_path)
            receipt.update(
                untracked_archive=archive_path.name,
                untracked_archive_sha256=hashlib.sha256(payload).hexdigest(),
                untracked_source_sha256={
                    name: hashlib.sha256(data).hexdigest() for name, data in snapshot.items()
                },
            )
        return receipt
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"state": "CODE_CAPTURE_UNAVAILABLE"}


def pin_run_directory(
    discovery_run_id: str,
    macro_path: Path,
    run_plan: Optional["RunPlan"] = None,
    code_identity: dict[str, str] | None = None,
) -> bool:
    """Create per-run structure and stage macro_snapshot + discovery CSV."""
    logger.info("=" * 80)
    logger.info("PHASE 4.5: PIN RUN DIRECTORY")
    logger.info("=" * 80)

    run_dir = cfg.RUNS_DIR / discovery_run_id
    discovery_dir = run_dir / "discovery"
    snapshot_path = run_dir / "macro_snapshot.json"
    macro_quant_path = run_dir / "macro_quant_packet.json"
    truth_packet_path = run_dir / "truth_packet_run.json"
    meta_path = run_dir / "run_meta.json"

    try:
        run_dir.mkdir(parents=True, exist_ok=True)
        discovery_dir.mkdir(parents=True, exist_ok=True)
        logger.info(f"   Run dir       : {run_dir}")
    except Exception as e:
        logger.error(f"❌ Cannot create run directory {run_dir}: {e}\n")
        return False

    # Copy macro snapshot (fail-closed)
    try:
        shutil.copy2(macro_path, snapshot_path)
        logger.info(f"   Macro snapshot: {snapshot_path.name}  ✔")
    except Exception as e:
        logger.error(f"❌ Cannot write macro_snapshot.json: {e}\n")
        return False

    try:
        with open(snapshot_path, "r", encoding="utf-8") as f:
            macro_data = json.load(f)
    except Exception as e:
        logger.error(f"❌ macro_snapshot.json failed JSON validation: {e}\n")
        snapshot_path.unlink(missing_ok=True)
        return False

    contract = macro_data.get("contract_version", "")
    if contract != "macro_contract_v1_0":
        logger.error(
            "❌ macro_snapshot.json contract_version mismatch.\n"
            f"   Found   : '{contract}'\n"
            "   Expected: 'macro_contract_v1_0'\n"
            f"   File: {macro_path}\n"
        )
        snapshot_path.unlink(missing_ok=True)
        return False

    try:
        macro_quant_packet = build_macro_quant_packet(macro_data, macro_path)
        macro_data["macro_quant_packet"] = macro_quant_packet
        truth_seed = {
            **macro_quant_packet,
            "run_id": discovery_run_id,
            "run_mode": "EVENING",
        }
        truth_packet = build_truth_packet_from_row(
            truth_seed,
            source="ORCHESTRATOR_MACRO",
            priority=PRIORITY_MACRO_QUANT,
            run_id=discovery_run_id,
            run_mode="EVENING",
        )
        macro_data["truth_packet"] = truth_packet.to_json_dict()
        write_json(snapshot_path, macro_data)
        write_json(macro_quant_path, macro_quant_packet)
        write_json(truth_packet_path, truth_packet.to_json_dict())
        logger.info(
            "   Macro quant   : %s  freshness=%s quality=%s",
            macro_quant_path.name,
            macro_quant_packet.get("macro_freshness_status", "UNKNOWN"),
            macro_quant_packet.get("macro_data_quality", "UNKNOWN"),
        )
    except Exception as e:
        logger.error(f"❌ Cannot write macro_quant_packet.json: {e}\n")
        return False

    flat_csv = cfg.OUTPUT_DIR / f"discovery_candidates_ultimate_{discovery_run_id}.csv"
    dest_csv = discovery_dir / flat_csv.name
    if flat_csv.exists():
        try:
            shutil.copy2(flat_csv, dest_csv)
            logger.info(f"   Discovery CSV : {dest_csv.name}  ✔")
        except Exception as e:
            logger.warning(f"⚠️  Could not stage discovery CSV (non-fatal, fallback active): {e}")
    else:
        logger.warning(f"⚠️  Flat discovery CSV not found — fallback may be used. Expected: {flat_csv}")

    flat_lifecycle = cfg.OUTPUT_DIR / f"discovery_lifecycle_{discovery_run_id}.csv"
    if flat_lifecycle.exists():
        lifecycle_dest = discovery_dir / flat_lifecycle.name
        try:
            shutil.copy2(flat_lifecycle, lifecycle_dest)
            logger.info(f"   CDS-3 lifecycle: {lifecycle_dest.name}  ✔")
        except Exception as e:
            logger.warning(f"⚠️  Could not stage CDS-3 lifecycle CSV: {e}")
    else:
        logger.warning(
            "⚠️  CDS-3 lifecycle CSV not found — shadow publication unavailable. "
            "Expected: %s",
            flat_lifecycle,
        )

    # BEH-001: behavioural signal candidates (one row per candidate).
    flat_behaviour = cfg.OUTPUT_DIR / f"behavioural_candidates_{discovery_run_id}.csv"
    if flat_behaviour.exists():
        try:
            shutil.copy2(flat_behaviour, discovery_dir / flat_behaviour.name)
            logger.info(f"   Behavioural candidates: {flat_behaviour.name}  ✔")
        except Exception as e:
            logger.warning(f"⚠️  Could not stage behavioural candidates CSV: {e}")
    else:
        logger.warning("⚠️  Behavioural candidates CSV not found. Expected: %s", flat_behaviour)

    flat_external_review = (
        cfg.OUTPUT_DIR / f"external_intel_review_candidates_{discovery_run_id}.csv"
    )
    if flat_external_review.exists():
        external_review_dest = discovery_dir / flat_external_review.name
        try:
            shutil.copy2(flat_external_review, external_review_dest)
            logger.info(f"   External review: {external_review_dest.name}  ✔ advisory only")
        except Exception as e:
            logger.warning(f"⚠️  Could not stage external review CSV: {e}")

    run_kind = str(os.getenv("AVSHUNTER_RUN_KIND", "PRODUCTION")).strip().upper()
    allowed_run_kinds = {"PRODUCTION", "TEST", "REPLAY", "REPAIR", "RESEARCH"}
    if run_kind not in allowed_run_kinds:
        logger.warning("Unknown AVSHUNTER_RUN_KIND=%s; recording RESEARCH", run_kind)
        run_kind = "RESEARCH"
    git_identity = code_identity if code_identity is not None else _git_baseline_identity()
    baseline_commit_hash = git_identity["baseline_commit_hash"]
    git_describe = git_identity["git_describe"]
    approved_untracked = ()
    if run_plan and run_plan.operator_mode == "LIVE_PROVING":
        approved_untracked = tuple(filter(None, os.environ.get(
            "AVSHUNTER_PROVING_SOURCE_PATHS", ""
        ).split(os.pathsep)))
    code_receipt = _capture_code_receipt(
        run_dir, baseline_commit_hash, approved_untracked=approved_untracked,
    )
    msi_flags = _active_msi_flags()
    meta = {
        "run_meta_schema_version": "run_meta_v2",
        "canonical_run_id": discovery_run_id,
        "discovery_run_id": discovery_run_id,
        "run_kind": run_kind,
        "run_status": "IN_PROGRESS",
        "pipeline_mode": "EOD",
        "operator_accepted_by": None,
        "operator_accepted_at_utc": None,
        "baseline_commit_hash": baseline_commit_hash,
        "git_describe": git_describe,
        "code_receipt": code_receipt,
        "pinned_input_sha256": {
            str(path.relative_to(run_dir)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (snapshot_path, macro_quant_path, truth_packet_path, dest_csv)
            if path.is_file()
        },
        "msi_config_version": MSI_CONFIG_VERSION,
        "msi_config_hash": msi_flags.fingerprint,
        "msi_feature_flags": msi_flags.to_dict(),
        "macro_source_path": str(macro_path),
        "macro_snapshot_path": str(snapshot_path),
        "macro_quant_packet_path": str(macro_quant_path),
        "truth_packet_path": str(truth_packet_path),
        "macro_freshness_status": macro_quant_packet.get("macro_freshness_status", "UNKNOWN"),
        "macro_data_quality": macro_quant_packet.get("macro_data_quality", "UNKNOWN"),
        "macro_regime_label": macro_quant_packet.get("macro_regime_label", "UNKNOWN"),
        "contract_version": contract,
        "pinned_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    if run_plan is not None:
        if str(getattr(run_plan, "pipeline_run_id", "")) != discovery_run_id:
            logger.error("Run plan identity does not match pinned run directory")
            return False
        meta["dynamic_plan"] = {
            "pipeline_run_id": run_plan.pipeline_run_id,
            "invocation_id": run_plan.invocation_id,
            "plan_hash": run_plan.plan_hash,
            "evidence_cutoff_utc": run_plan.evidence_cutoff_utc,
            "last_completed_session": run_plan.last_completed_session,
            "resolved_action": run_plan.resolved_action,
            "session_state": run_plan.session_state,
            "run_condition": run_plan.run_condition,
            "operator_mode": run_plan.operator_mode,
            "baseline_eligible": run_plan.baseline_eligible,
            "execution_authority_ceiling": run_plan.execution_authority_ceiling,
            "classification_scope": "IMMUTABLE_PLANNED_INTENT_NOT_FINAL_ELIGIBILITY",
        }
        meta.update(run_condition=run_plan.run_condition,
                    planned_run_condition=run_plan.run_condition,
                    baseline_eligible=run_plan.baseline_eligible,
                    operator_mode=run_plan.operator_mode,
                    classification_status="PROVISIONAL")
    meta["macro_packet_id"] = macro_quant_packet.get("macro_packet_id")
    meta["macro_packet_sha256"] = macro_quant_packet.get("macro_packet_sha256")
    if macro_data.get("macro_availability") == "UNAVAILABLE_NEUTRAL_FALLBACK":
        # Absence is explicit evidence, not an invented archived macro packet.
        meta["macro_packet_archive"] = {
            "state": "UNAVAILABLE_NEUTRAL_FALLBACK",
            "source_sha256": hashlib.sha256(Path(macro_path).read_bytes()).hexdigest(),
        }
    else:
        try:
            from canonical_data.macro_packet_archive import archive_macro_packet
            meta["macro_packet_archive"] = archive_macro_packet(
                macro_quant_packet, cfg.BASE_DIR / "data" / "macro" / "archive"
            )
        except Exception as error:
            logger.error("Cannot bind immutable macro packet archive: %s", error)
            return False
    try:
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)
        logger.info(f"   Run meta      : {meta_path.name}  ✔")
    except Exception as e:
        logger.warning(f"⚠️  Could not write run_meta.json (non-fatal): {e}")

    logger.info("✅ Run directory pinned\n")
    try:
        run_dropoff_audit_checkpoint(discovery_run_id, "post_discovery_pin")
    except NameError:
        # Helper is defined later in this module; protects direct partial imports only.
        pass
    return True


def materialize_lab_macro_evidence(run_id: str) -> dict:
    """Freeze shared run evidence without Worker 3 preparation or ticker jobs."""
    from contracts.interpreter_macro_context import materialize_interpreter_macro_context
    run_dir = cfg.RUNS_DIR / str(run_id)
    meta = json.loads((run_dir / 'run_meta.json').read_text(encoding='utf-8-sig'))
    session = str((meta.get('dynamic_plan') or {}).get('last_completed_session') or '').strip()
    if not session:
        raise RuntimeError('Lab macro evidence requires governed run session')
    return materialize_interpreter_macro_context(
        run_dir=run_dir, session_date=session, macro_dir=cfg.MACRO_DIR,
        prefer_run_snapshot=True,
    )


def materialize_worker3_market_environment(
    run_id: str,
    *,
    lab_rows: Optional[list[dict]] = None,
) -> dict:
    """Create and validate Worker 3's run-frozen advisory macro packet.

    This is an evidence handoff only. Failure is reported to the final manifest
    and cannot change ticker direction, contract selection or capital authority.
    """
    run_dir = cfg.RUNS_DIR / str(run_id)
    meta_path = run_dir / "run_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
    dynamic_plan = meta.get("dynamic_plan") or {}
    session_date = str(dynamic_plan.get("last_completed_session") or "").strip()
    if not session_date:
        raise RuntimeError("Worker 3 macro handoff requires governed run session")
    from contracts.interpreter_macro_context import materialize_interpreter_macro_context
    from worker3.macro_ticker_context import (
        macro_ticker_context_diagnostics,
        project_macro_ticker_context,
    )
    from worker3.market_environment import project_market_environment

    result = materialize_interpreter_macro_context(
        run_dir=run_dir,
        session_date=session_date,
        macro_dir=cfg.MACRO_DIR,
        prefer_run_snapshot=True,
    )
    reference = result["reference"]
    # Use the frozen packet time so replaying the same run is idempotent.
    # A missing or malformed packet time is a contract failure; wall-clock
    # time must not silently create a different evidence identity on restart.
    from worker3.domain import utc as worker3_utc
    evidence_cutoff = worker3_utc(str(result["packet"].get("created_at_utc") or ""))
    snapshot = project_market_environment(
        packet=result["packet"],
        packet_sha256=reference["sha256"],
        run_id=str(run_id),
        evidence_cutoff_utc=evidence_cutoff,
    )
    lab_dir = run_dir / "intelligence_lab"
    lab_path = lab_dir / f"final_opportunity_book_{run_id}.json"
    if not lab_path.is_file():
        raise RuntimeError("Worker 3 macro ticker context requires the exact Lab book")
    lab_bytes = lab_path.read_bytes()
    lab_hash = hashlib.sha256(lab_bytes).hexdigest()
    lab_document = json.loads(lab_bytes.decode("utf-8-sig"))
    from worker3.lab_contract import SUPPORTED_LAB_SCHEMAS
    if (
        not isinstance(lab_document, dict)
        or lab_document.get("lab_schema_version") not in SUPPORTED_LAB_SCHEMAS
        or lab_document.get("run_id") != str(run_id)
        or not isinstance(lab_document.get("rows"), list)
        or lab_document.get("candidate_count") != len(lab_document["rows"])
    ):
        raise RuntimeError("Worker 3 macro ticker context Lab contract is invalid")
    persisted_lab_rows = lab_document["rows"]
    if lab_rows is None:
        lab_rows = persisted_lab_rows
    if not isinstance(lab_rows, list) or any(not isinstance(row, dict) for row in lab_rows):
        raise RuntimeError("Worker 3 macro ticker context rows are invalid")
    try:
        supplied_rows_canonical = json.dumps(
            lab_rows, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )
        persisted_rows_canonical = json.dumps(
            persisted_lab_rows, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )
    except (TypeError, ValueError) as error:
        raise RuntimeError(
            "Worker 3 macro ticker context Lab rows are not canonical JSON"
        ) from error
    if supplied_rows_canonical != persisted_rows_canonical:
        raise RuntimeError(
            "Worker 3 macro ticker context rows differ from the hashed Lab book"
        )
    # Projection authority belongs to the exact persisted, hash-bound Lab
    # artifact.  The supplied rows are checked only to prove that the writer's
    # in-memory result did not diverge from what was published.
    lab_rows = persisted_lab_rows
    context_payloads: list[dict] = []
    invalid_contexts: list[dict] = []
    cutoff = evidence_cutoff
    for row in lab_rows:
        try:
            context = project_macro_ticker_context(
                packet=result["packet"],
                packet_sha256=reference["sha256"],
                market_environment=snapshot,
                lab_row=row,
                run_id=str(run_id),
                session_date=session_date,
                evidence_cutoff_utc=cutoff,
            )
            context_payloads.append(context.to_payload())
        except Exception as error:
            invalid_contexts.append({
                "ticker": str(row.get("ticker") or "").strip().upper() or "UNAVAILABLE",
                "reason": f"{type(error).__name__}:{error}",
            })
    diagnostics = macro_ticker_context_diagnostics(
        tuple(context_payloads),
        requested=len(lab_rows),
        invalid=len(invalid_contexts),
    )
    context_manifest = {
        "schema_version": "worker3_macro_ticker_context_manifest_v1",
        "context_contract": "macro_ticker_context_v1",
        "run_id": str(run_id),
        "session_date": session_date,
        "created_at_utc": cutoff,
        "source_packet_id": reference["packet_id"],
        "source_packet_sha256": reference["sha256"],
        "source_lab_schema_version": lab_document["lab_schema_version"],
        "lab_book_sha256": lab_hash,
        "authority": "ADVISORY_ONLY",
        "trading_authority": False,
        "diagnostics": diagnostics,
        "invalid_context_examples": invalid_contexts[:50],
        "invalid_context_examples_omitted": max(0, len(invalid_contexts) - 50),
    }
    context_path = run_dir / "interpreter" / "macro_ticker_context_manifest.json"
    context_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = context_path.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps(context_manifest, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    temporary_path.replace(context_path)
    context_manifest_hash = hashlib.sha256(context_path.read_bytes()).hexdigest()
    return {
        "status": "AVAILABLE",
        "packet_id": reference["packet_id"],
        "packet_path": reference["path"],
        "packet_sha256": reference["sha256"],
        "market_environment_hash": snapshot.snapshot_hash,
        "session_date": session_date,
        "payload_bytes": len(json.dumps(snapshot.to_payload()).encode("utf-8")),
        "macro_ticker_context_manifest_path": str(context_path),
        "macro_ticker_context_manifest_sha256": context_manifest_hash,
        "macro_ticker_context_diagnostics": diagnostics,
        "authority": "ADVISORY_ONLY",
        "trading_authority": False,
    }



# ============================================================ PHASES 5–8: VANGUARD PIPELINE

def publish_cds3_discovery_worklist(
    run_id: str,
    session_date: Optional[date] = None,
) -> bool:
    """Publish the reconciled Discovery ledger and Packages worklist."""
    outcome_path = (
        cfg.RUNS_DIR / run_id / "discovery" / f"discovery_lifecycle_{run_id}.csv"
    )
    if not outcome_path.exists():
        outcome_path = cfg.OUTPUT_DIR / f"discovery_lifecycle_{run_id}.csv"
    if not outcome_path.exists():
        logger.warning(
            "CDS-3 shadow publication skipped: missing %s", outcome_path
        )
        return False
    try:
        from canonical_data import publish_discovery_csv
        from domain.station_inspection import station_quarantines, quarantine_lifecycle_rows

        _quarantines = station_quarantines(cfg.RUNS_DIR / run_id)
        if any(r['station'] == 'discovery' for r in _quarantines):
            import io as _lifecycle_io
            with outcome_path.open('r', encoding='utf-8-sig', newline='') as _stream:
                _reader = csv.DictReader(_stream)
                _fields = list(_reader.fieldnames or [])
                _lifecycle_rows = quarantine_lifecycle_rows(list(_reader), _quarantines)
            _accepted_buffer = _lifecycle_io.StringIO(newline='')
            _writer = csv.DictWriter(_accepted_buffer, fieldnames=_fields)
            _writer.writeheader(); _writer.writerows(_lifecycle_rows)
            _accepted_bytes = _accepted_buffer.getvalue().encode('utf-8')
            _accepted_digest = hashlib.sha256(_accepted_bytes).hexdigest()
            _accepted_path = cfg.RUNS_DIR / run_id / 'diagnostics' / f'accepted_lifecycle_{_accepted_digest}.csv'
            if _accepted_path.exists():
                if _accepted_path.read_bytes() != _accepted_bytes:
                    raise ValueError('Accepted lifecycle content conflict')
            else:
                with _accepted_path.open('xb') as _stream:
                    _stream.write(_accepted_bytes)
            outcome_path = _accepted_path

        registry_path = cfg.BASE_DIR / "data" / "canonical" / "control_plane.sqlite"
        result = publish_discovery_csv(
            registry_path,
            outcome_path,
            run_id=run_id,
            session_date=session_date or datetime.now().date(),
        )
        report_dir = cfg.RUNS_DIR / run_id / "canonical"
        report_dir.mkdir(parents=True, exist_ok=True)
        report_path = report_dir / f"cds3_discovery_publication_{run_id}.json"
        _enforced = os.environ.get(
            "AVSHUNTER_STAGE_GATING_ENFORCED", "0"
        ).strip().lower() in {"1", "true", "yes", "on"}
        report_path.write_text(
            json.dumps(
                {
                    **result.as_dict(),
                    "mode": "ENFORCED" if _enforced else "SHADOW",
                    "enforcement_enabled": _enforced,
                    "source": str(outcome_path),
                    "registry": str(registry_path),
                    "published_at_utc": datetime.now(timezone.utc).isoformat(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        logger.info(
            "CDS-3 Discovery %s reconciled: input=%d survivors=%d drops=%d "
            "errors=%d packages=%d",
            "enforced" if _enforced else "shadow",
            result.input_count,
            result.survivor_count,
            result.drop_count,
            result.error_count,
            result.package_worklist_count,
        )
        return True
    except Exception as error:
        logger.error("CDS-3 Discovery shadow publication failed: %s", error)
        return False


def prepare_cds3_governed_package_input(run_id: str) -> Optional[Path]:
    """Materialise a Packages input constrained to its persisted worklist.

    Returns ``None`` in shadow mode. When enforcement is explicitly enabled,
    any missing, duplicate or unexpected ticker fails closed.
    """
    from canonical_data import (
        CanonicalFeatureFlags,
        CanonicalRegistry,
        DatasetType,
        LifecycleManager,
        filter_rows_to_worklist,
    )
    from canonical_data.errors import WorklistViolation

    if not CanonicalFeatureFlags.from_environment().stage_gating_enforced:
        return None

    discovery_dir = cfg.RUNS_DIR / run_id / "discovery"
    source = discovery_dir / f"discovery_candidates_ultimate_{run_id}.csv"
    if not source.exists():
        raise FileNotFoundError(source)
    registry = CanonicalRegistry(
        cfg.BASE_DIR / "data" / "canonical" / "control_plane.sqlite"
    )
    lifecycle = LifecycleManager(registry)
    authorised = lifecycle.stage_worklist_tickers(
        run_id, "PACKAGES", DatasetType.DAILY_OHLCV
    )
    if not authorised:
        raise WorklistViolation("Packages worklist is empty or was not published")

    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    if "ticker" not in fieldnames:
        raise WorklistViolation("Discovery candidate input has no ticker column")
    source_tickers = [str(row.get("ticker", "")).strip().upper() for row in rows]
    if len(source_tickers) != len(set(source_tickers)):
        raise WorklistViolation("Discovery candidate input contains duplicate tickers")

    governed = filter_rows_to_worklist(rows, authorised)
    governed_tickers = {
        str(row.get("ticker", "")).strip().upper() for row in governed
    }
    missing = set(authorised) - governed_tickers
    if missing:
        raise WorklistViolation(
            "Packages worklist tickers missing from Discovery artifact: "
            + ",".join(sorted(missing))
        )

    target = discovery_dir / f"discovery_candidates_cds3_{run_id}.csv"
    temporary = target.with_suffix(target.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(governed)
    os.replace(temporary, target)
    logger.info(
        "CDS-3 Packages governed input ready: %d tickers -> %s",
        len(governed),
        target,
    )
    return target

def _read_stage_frame(path: Path):
    """A station's output read as text, keeping "NAN" (a real ticker) and other NA-like strings as values."""
    import pandas as _pd_st
    if str(path).endswith(".json"):
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return _pd_st.DataFrame(payload if isinstance(payload, list) else (payload.get("rows") or []))
    return _pd_st.read_csv(path, low_memory=False, dtype=str, keep_default_na=False, na_values=[""])


def run_intraday_catchup() -> None:
    """Step 1 (F3, ACK 12 Oct 2026): store every five-minute session of the behavioural reading window that a ticker
    traded but that is not stored whole, before Discovery reads it (scripts/intraday_catchup.py, Polygon as the second
    source). Report only: a failure is logged and Discovery still runs, with its stale / incomplete flags."""
    try:
        policy = json.loads((cfg.BASE_DIR / "config" / "governed_constants_v1.json").read_text(encoding="utf-8-sig"))
        timeout = 60 * int(policy["intraday_completeness"]["catchup_timeout_minutes"])
        result = subprocess.run([sys.executable, str(cfg.BASE_DIR / "scripts" / "intraday_catchup.py")],
                                cwd=str(cfg.BASE_DIR), capture_output=True, text=True, timeout=timeout)
        tail = [line for line in (result.stdout or "").splitlines() if line.strip()][-12:]
        logger.info("Intraday catch-up: exit %s | %s", result.returncode, " ".join(tail)[-600:])
    except Exception as err:                                      # noqa: BLE001 - never stops the Evening
        logger.warning("Intraday catch-up did not complete: %s", err)


def _discovery_output_csv(run_id: str) -> Path:
    """Discovery's candidates file: the run copy once pin_run_directory has staged it, else Discovery's own output
    (live 10 Oct 2026: the Discovery station ran before the copy existed and stopped the line)."""
    pinned = cfg.RUNS_DIR / run_id / "discovery" / f"discovery_candidates_ultimate_{run_id}.csv"
    return pinned if pinned.exists() else cfg.OUTPUT_DIR / f"discovery_candidates_ultimate_{run_id}.csv"


def _run_station_inspection(run_id: str, station: str, output_path: Path, previous_path: Optional[Path] = None) -> bool:
    """Output-trust item 10.3 (ACK 9-10 Oct 2026): inspect a station's part right after it; an integrity defect
    stops the line with the station, check and rows (domain.station_inspection). Returns False to stop."""
    from domain.station_inspection import (StationDefect, enforce, prepare_station, station_policy,
        write_station_report, station_quarantines, commit_station_quarantine)
    try:
        policy = station_policy()
        frame = _read_stage_frame(output_path)
        prior_quarantined = {r['ticker'] for r in station_quarantines(cfg.RUNS_DIR / run_id)}
        previous = accounted = None
        if previous_path is not None and Path(previous_path).exists():
            previous = set(_read_stage_frame(previous_path)["ticker"].astype(str).str.strip().str.upper())
            stages = set((policy.get("accounted_drop_stages") or {}).get(station) or [])
            audit_path = cfg.RUNS_DIR / run_id / "diagnostics" / f"dropoff_audit_{run_id}.csv"
            accounted = set()
            if stages and audit_path.exists():
                audit = _read_stage_frame(audit_path)
                accounted = set(audit.loc[audit["dropoff_stage"].isin(stages), "ticker"].astype(str).str.upper())
        _accepted, report = prepare_station(station, frame, run_id=run_id, previous_tickers=previous,
            accounted_tickers=set(accounted or ()) | prior_quarantined, policy=policy,
            prior_quarantined=prior_quarantined)
        path = write_station_report(report, cfg.RUNS_DIR / run_id)
    except Exception as err:                                      # noqa: BLE001 - an inspection that cannot run is stated
        logger.critical("STATION INSPECTION %s could not run (%s: %s) - stopping the line", station,
                        type(err).__name__, err)
        return False
    try:
        enforce(report, policy)
    except StationDefect as defect:
        logger.critical("%s | report %s", defect, path)
        return False
    try:
        commit_station_quarantine(output_path, frame, report, cfg.RUNS_DIR / run_id)
        write_station_report(report, cfg.RUNS_DIR / run_id)
        if report['quarantine']['records']:
            logger.warning('Station %s: quarantined %d ticker(s): %s; raw preimage and reasons retained',
                station, len(report['quarantine']['tickers']), ', '.join(report['quarantine']['tickers']))
    except Exception as error:
        logger.critical('Station %s quarantine delivery failed; stopping: %s', station, error)
        return False
    logger.info("Station %s inspected: rows=%d stop_defects=%d other=%d | %s", station, report["rows"],
                len(report["stop_defects"]), len(report["other_defects"]), path.name)
    return True


def _run_end_of_line_scorecard(run_id: str, phase: str) -> None:
    """Output-trust item 10.4 (ACK 9-10 Oct 2026): run the end-of-line verifier (tools/avs_verify, read-only) and write
    the five-section scorecard. Report only - it never stops the run (the station inspections do)."""
    try:
        verify = subprocess.run(
            [sys.executable, str(cfg.BASE_DIR / "tools" / "avs_verify" / "avs_verify.py"), "--run-id", run_id,
             "--phase", phase, "--runs-root", str(cfg.RUNS_DIR), "--out-root", str(cfg.BASE_DIR / "audit" / "verify")],
            cwd=str(cfg.BASE_DIR), capture_output=True, text=True, timeout=600)
        logger.info("End-of-line verifier (%s): exit %s | %s", phase, verify.returncode,
                    (verify.stdout or "").strip().splitlines()[0] if (verify.stdout or "").strip() else "no output")
    except Exception as err:                                      # noqa: BLE001 - the scorecard states the gap
        logger.warning("End-of-line verifier (%s) did not run: %s", phase, err)
    try:
        from avshunter.c12_outcome.adapters.storage import DEFAULT_STORE
        from domain.run_scorecard import build_scorecard, write_scorecard
        card = build_scorecard(cfg.RUNS_DIR / run_id, run_id=run_id, phase=phase,
                               verify_root=cfg.BASE_DIR / "audit" / "verify", outcome_store=DEFAULT_STORE)
        path = write_scorecard(card, cfg.RUNS_DIR / run_id)
        # Item 10.2: the latest forward report, read by the trade lane for the card's per-setup forward state.
        if card.get("forward_calibration") is not None:
            from domain.structure_behaviour.trade_lane import FORWARD_REPORT_PATH
            FORWARD_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
            FORWARD_REPORT_PATH.write_text(json.dumps({**card["forward_calibration"], "run_id": run_id,
                                                       "phase": phase}, indent=2, default=str), encoding="utf-8")
        logger.info("Scorecard (%s): overall %s | %s | %s", phase, card["overall"],
                    ", ".join(f"{k} {v['status']}" for k, v in card["sections"].items()), path.name)
    except Exception as err:                                      # noqa: BLE001 - report only
        logger.warning("Scorecard (%s) failed: %s", phase, err)


def run_dropoff_audit_checkpoint(run_id: str, label: str) -> None:
    """Write the drop-off audit at intermediate checkpoints without stopping the run."""
    try:
        from dropoff_audit import build_dropoff_audit

        df = build_dropoff_audit(run_id, runs_dir=cfg.RUNS_DIR)
        counts = df["dropoff_stage"].value_counts().to_dict() if "dropoff_stage" in df.columns else {}
        logger.info(
            "✅ DROP-OFF AUDIT CHECKPOINT (%s): dropoff_audit_%s.csv | rows=%d | stages=%s",
            label,
            run_id,
            len(df),
            counts,
        )
    except Exception as err:
        logger.warning("⚠️  Drop-off audit checkpoint failed (%s): %s", label, err)


def _parse_backfill_counts(output: str) -> Tuple[Optional[int], Optional[int]]:
    """Extract governed success/failure counts from the backfill receipt."""
    ok_match = re.search(r"Backfilled\s+OK\s*:\s*(\d+)", output or "", re.IGNORECASE)
    fail_match = re.search(r"Failed\s*:\s*(\d+)", output or "", re.IGNORECASE)
    return (
        int(ok_match.group(1)) if ok_match else None,
        int(fail_match.group(1)) if fail_match else None,
    )


def _backfill_failure_is_systemic(
    output: str,
    *,
    max_failure_ratio: float = 0.05,
) -> Tuple[bool, Optional[int], Optional[int], Optional[float]]:
    """Fail closed when a partial backfill is uncounted or exceeds tolerance."""
    ok_count, fail_count = _parse_backfill_counts(output)
    if ok_count is None or fail_count is None or ok_count + fail_count <= 0:
        return True, ok_count, fail_count, None
    failure_ratio = fail_count / (ok_count + fail_count)
    return failure_ratio > max_failure_ratio, ok_count, fail_count, failure_ratio


def _run_package_input_phases(
    run_id: str,
    macro_path: Path,
    data_mode: str,
    evidence_session_date: str | None,
    governed_package_input: Optional[Path],
) -> bool:
    """Pre-P4 package input: build, inject macro, backfill bars (rollback path only)."""
    package_args = ["--run-id", run_id]
    if governed_package_input is not None:
        package_args += ["--discovery-csv", str(governed_package_input)]

    for label, script, extra_args in [
        ("Build Packages from Discovery", cfg.BUILD_PACKAGES, package_args),
        ("Inject Macro into Packages", cfg.INJECT_MACRO, ["--run-id", run_id, "--macro-path", str(macro_path)]),
    ]:
        ok = _run(label, [sys.executable, str(script)] + extra_args, critical=True)
        if not ok:
            logger.error(
                f"❌ VANGUARD pipeline aborted at: {label}\n"
                f"   Re-run manually:\n"
                f"   python scripts\\{script.name} {' '.join(extra_args)}\n"
            )
            return False
        if label == "Build Packages from Discovery":
            run_dropoff_audit_checkpoint(run_id, "post_package_build")

    # Backfill (allows partial)
    backfill_label = "Backfill Timeseries into Packages"
    backfill_args = ["--run-id", run_id, "--allow-polygon",
                     "--allow-marketdata", "--intraday-provider", "auto",
                     "--data-mode", data_mode]  # pass through LATEST/EOD
    if evidence_session_date:
        backfill_args += ["--completed-session", evidence_session_date]
    logger.info(f"▶  {backfill_label} (data-mode={data_mode})")
    logger.info(f"   CMD: {sys.executable} {cfg.BACKFILL_TIMESERIES} {' '.join(backfill_args)}")
    _backfill_proc = subprocess.run(
        [sys.executable, str(cfg.BACKFILL_TIMESERIES)] + backfill_args,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        cwd=str(cfg.BASE_DIR),
    )
    if _backfill_proc.stdout:
        for line in _backfill_proc.stdout.splitlines():
            logger.info(f"   | {line}")

    if _backfill_proc.returncode == 0:
        logger.info(f"✅ {backfill_label} — DONE\n")
    elif _backfill_proc.returncode == 2:
        try:
            max_failure_ratio = float(
                os.environ.get("AVSHUNTER_MAX_BACKFILL_FAILURE_RATIO", "0.05")
            )
        except ValueError:
            max_failure_ratio = 0.05
        systemic, ok_count, fail_count, failure_ratio = _backfill_failure_is_systemic(
            _backfill_proc.stdout or "",
            max_failure_ratio=max_failure_ratio,
        )
        if systemic:
            ratio_label = (
                f"{failure_ratio:.1%}" if failure_ratio is not None else "UNAVAILABLE"
            )
            logger.error(
                "❌ VANGUARD pipeline aborted: systemic timeseries backfill failure\n"
                f"   Backfilled OK: {ok_count} | Failed: {fail_count} | "
                f"Failure ratio: {ratio_label} | Limit: {max_failure_ratio:.1%}\n"
                "   Stale or unavailable prices cannot proceed to Vanguard.\n"
            )
            return False
        logger.warning(
            "⚠️  Backfill had isolated failures — excluding affected tickers and continuing. "
            f"OK={ok_count} failed={fail_count} ratio={failure_ratio:.1%}\n"
        )
    else:
        logger.error(
            f"❌ VANGUARD pipeline aborted at: {backfill_label}\n"
            f"   Exit code: {_backfill_proc.returncode}\n"
            f"   Re-run manually:\n"
            f"   python scripts\\{cfg.BACKFILL_TIMESERIES.name} {' '.join(backfill_args)}\n"
        )
        return False

    return True


def run_vanguard_pipeline(
    run_id: str,
    macro_path: Path,
    data_mode: str = "EOD",
    evidence_session_date: str | None = None,
    run_plan: Optional["RunPlan"] = None,
    code_identity: dict[str, str] | None = None,
) -> bool:
    """Build packages, inject macro, backfill bars, run Vanguard."""
    logger.info("=" * 80)
    logger.info("PHASES 5–8: VANGUARD PIPELINE")
    logger.info("=" * 80)
    logger.info(f"   Using discovery run ID: {run_id}")
    logger.info(f"   Using macro path      : {macro_path}")

    if not pin_run_directory(run_id, macro_path, run_plan=run_plan, code_identity=code_identity):
        logger.error("❌ VANGUARD pipeline aborted — could not pin run directory\n")
        return False

    # CDS-3 shadow: persist the authority set, but do not alter production flow.
    publication_session = (
        date.fromisoformat(evidence_session_date) if evidence_session_date else None
    )
    publication_ok = publish_cds3_discovery_worklist(
        run_id, session_date=publication_session
    )
    stage_gating = os.environ.get("AVSHUNTER_STAGE_GATING_ENFORCED", "0").strip().lower()
    stage_gating_enabled = stage_gating in {"1", "true", "yes", "on"}
    if stage_gating_enabled and not publication_ok:
        logger.error("CDS-3 enforced Packages build aborted: worklist publication failed")
        return False
    try:
        governed_package_input = prepare_cds3_governed_package_input(run_id)
    except Exception as error:
        logger.error("CDS-3 enforced Packages build aborted: %s", error)
        return False

    _input_mode = vanguard_input_mode()
    if _input_mode == "packages":
        if not _run_package_input_phases(run_id, macro_path, data_mode, evidence_session_date, governed_package_input):
            return False
    else:
        logger.info("Package input phases skipped: Vanguard input mode is MANIFEST (canonical stores by reference)")

    # AVS-PKG-002 P1: cite what this run consumed (discovery, macro, canonical history,
    # actuarial) by hash with a typed per-ticker history verdict. Non-critical in P1: a
    # failure is logged and the run continues on packages; nothing downstream reads it yet.
    _manifest_ok = _run(
        "Build Canonical Manifest",
        [sys.executable, str(cfg.BUILD_CANONICAL_MANIFEST), "--run-id", run_id, "--macro-path", str(macro_path)],
        critical=(_input_mode == "manifest"),   # P4: it is the input; a failure aborts before Vanguard
    )
    if _input_mode == "manifest" and not _manifest_ok:
        logger.error(
            "VANGUARD pipeline aborted at: Build Canonical Manifest (manifest input mode). "
            f"Re-run manually: python scripts/{cfg.BUILD_CANONICAL_MANIFEST.name} --run-id {run_id}"
        )
        return False

    # AVS-SD-002 Phase 4: build a completed-session profile from canonical
    # intraday bars before Vanguard. Disabled until controlled promotion; when
    # enabled, every package is explicitly marked governed so Vanguard cannot
    # fall back to daily-as-intraday profile fabrication.
    if completed_profile_stage_enabled():
        from canonical_data import session_snapshot as _profile_session_snapshot
        _profile_session = (
            datetime.fromisoformat(evidence_session_date).date()
            if evidence_session_date
            else _profile_session_snapshot(datetime.now(timezone.utc)).last_completed_session
        )
        _profile_cmd = [
            sys.executable, str(cfg.BUILD_COMPLETED_PROFILES),
            "--run-id", run_id,
            "--session-date", _profile_session.isoformat(),
            "--interval-minutes", "5",
        ]
        if not _run("Build Completed Market Profiles", _profile_cmd, critical=False):
            logger.error("PROFILE_STAGE_FAILED: governed completed-profile acquisition degraded")
            _profile_status = {
                "run_id": run_id,
                "status": "PROFILE_STAGE_FAILED",
                "authority_result": "VANGUARD_FAILS_CLOSED",
                "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            }
            _profile_status_path = cfg.RUNS_DIR / run_id / "market_profile" / "profile_stage_status.json"
            _profile_status_path.parent.mkdir(parents=True, exist_ok=True)
            _profile_status_tmp = _profile_status_path.with_suffix(".json.tmp")
            _profile_status_tmp.write_text(json.dumps(_profile_status, indent=2), encoding="utf-8")
            _profile_status_tmp.replace(_profile_status_path)
            logger.warning("Continuing: Vanguard will receive no usable profile and return NOT_EVALUATED")
    else:
        logger.info("Phase 4 completed Market Profile integration is built but not yet promoted")

    # ── Phase 5.5 — Trap-to-Launch Engine enrichment ─────────────────────────
    # Standalone enrichment: reads packages, writes tle_ fields, never blocks pipeline.
    try:
        import importlib.util as _tle_ilu
        _tle_path = cfg.BASE_DIR / "avshunter_trap_engine.py"
        if _tle_path.exists():
            _tle_spec = _tle_ilu.spec_from_file_location("avshunter_trap_engine", str(_tle_path))
            _tle_mod = _tle_ilu.module_from_spec(_tle_spec)
            _tle_spec.loader.exec_module(_tle_mod)
            _tle_ok = _tle_mod.run_trap_layer(run_id=run_id, runs_dir=cfg.RUNS_DIR, input_mode=_input_mode)
            if _tle_ok:
                logger.info("✅ Phase 5.5 — Trap-to-Launch Engine complete")
            else:
                logger.warning("⚠️  Phase 5.5 — Trap-to-Launch Engine returned non-OK (pipeline continues)")
        else:
            logger.warning("⚠️  Phase 5.5 — avshunter_trap_engine.py not found, skipping")
    except Exception as _tle_err:
        logger.warning("⚠️  Phase 5.5 — Trap-to-Launch Engine skipped (non-critical): %s", _tle_err)
    # ─────────────────────────────────────────────────────────────────────────

    # Defence-in-depth: the run must hold the input record Vanguard will read.
    if _input_mode == "manifest":
        input_record = cfg.RUNS_DIR / run_id / "canonical_manifest.json"
        input_label = "canonical_manifest.json"
    else:
        input_record = cfg.RUNS_DIR / run_id / "packages" / "index.json"
        input_label = "packages/index.json"
    if not input_record.exists():
        logger.error(
            f"❌ VANGUARD ABORTED — RUN_INVALID: {input_label} missing.\n"
            f"   Expected: {input_record}\n"
        )
        return False

    ok = _run("Run VANGUARD", [sys.executable, str(cfg.RUN_VANGUARD), "--run-id", run_id, "--input-mode", _input_mode], critical=True)
    if not ok:
        logger.error(
            "❌ VANGUARD pipeline aborted at: Run VANGUARD\n"
            f"   Re-run manually:\n   python scripts\\{cfg.RUN_VANGUARD.name} --run-id {run_id}\n"
        )
        return False

    logger.info("✅ VANGUARD pipeline complete\n")
    run_dropoff_audit_checkpoint(run_id, "post_vanguard")
    return True


# ============================================================ PHASE 8b: OPTIONS INTELLIGENCE

def run_dynamic_options_intelligence(run_id: str) -> bool:
    """Persist advisory DOI evidence from canonical completed-session chains."""
    runtime_path = cfg.BASE_DIR / "config" / "doi_runtime.json"
    try:
        runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        logger.error("DOI-11 runtime configuration is unavailable: %s", error)
        return False
    if runtime.get("enabled") is not True:
        logger.info("DOI-11 production integration disabled by governed configuration")
        return True
    if runtime.get("provider_fetch_allowed") is not False or runtime.get("canonical_reuse_only") is not True:
        logger.error("DOI-11 refuses runtime configuration with provider acquisition authority")
        return False
    options_csv = cfg.RUNS_DIR / run_id / "options" / f"options_intelligence_{run_id}.csv"
    report_path = cfg.RUNS_DIR / run_id / "options" / f"dynamic_options_intelligence_{run_id}.json"
    try:
        from canonical_data.dynamic_options_production import run_completed_session_doi
        result = run_completed_session_doi(
            run_id=run_id, options_csv=options_csv,
            registry_path=cfg.BASE_DIR / "data" / "canonical" / "control_plane.sqlite",
            report_path=report_path,
            macro_path=cfg.RUNS_DIR / run_id / "macro_snapshot.json",
            governed_constants_path=cfg.BASE_DIR / "config" / "governed_constants_v1.json",
        )
        logger.info(
            "✅ DOI-11 advisory integration — opportunities=%d families=%d "
            "assessed=%d ranked=%d exceptions=%d canonical_reuse=%d provider_fetches=%d",
            result.unique_tickers, result.family_rows, result.assessed_families,
            result.ranked_families, result.exception_count,
            result.canonical_reuse, result.physical_fetch_count,
        )
        return True
    except Exception as error:
        # DOI owns no trade authority. Infrastructure failure remains visible
        # but cannot remove an otherwise governed pipeline opportunity.
        logger.error("DOI-11 advisory integration failed: %s", error)
        return False

def run_options_intelligence(
    run_id: str,
    premarket_mode: bool = False,
    *,
    operator_mode: str = "STANDARD",
) -> bool:
    """Options Intelligence Layer (non-critical)."""
    logger.info("=" * 80)
    logger.info("PHASE 8b: OPTIONS INTELLIGENCE LAYER")
    if premarket_mode:
        logger.info("   Mode: PREMARKET (scoped to EXECUTE + ARMED tickers only)")
    logger.info("=" * 80)

    run_dir = cfg.RUNS_DIR / run_id
    disc_dir = run_dir / "discovery"
    vanguard_csv = run_dir / "vanguard" / "vanguard_signals.csv"
    output_dir = run_dir / "options"

    disc_candidates = list(disc_dir.glob(f"discovery_candidates_ultimate_{run_id}.csv"))
    if not disc_candidates:
        disc_candidates = list(cfg.OUTPUT_DIR.glob(f"discovery_candidates_ultimate_{run_id}.csv"))
    if not disc_candidates:
        logger.warning(
            "Options Intelligence skipped — discovery CSV not found for run %s. "
            "SuperBrain will use vanguard_signals.csv (EOD mode fallback).",
            run_id,
        )
        return False
    discovery_csv = disc_candidates[0]

    if not vanguard_csv.exists():
        logger.warning(
            "Options Intelligence skipped — vanguard_signals.csv not found: %s. "
            "SuperBrain will use vanguard_signals.csv (EOD mode fallback).",
            vanguard_csv,
        )
        return False

    if not cfg.OPTIONS_INTEL.exists():
        logger.warning("⏭️  Options Intelligence skipped — script not deployed: %s", cfg.OPTIONS_INTEL)
        return True

    # Premarket scope
    if premarket_mode:
        import csv as _csv
        options_csv_path = output_dir / f"options_intelligence_{run_id}.csv"
        if options_csv_path.exists():
            try:
                actionable = set()
                with open(options_csv_path, "r", encoding="utf-8-sig", newline="") as f:
                    reader = _csv.DictReader(f)
                    for row in reader:
                        verdict = str(row.get("options_verdict", "")).strip().upper()
                        ticker = str(row.get("ticker", "")).strip().upper()
                        if verdict in {"EXECUTE", "ARMED"} and ticker:
                            actionable.add(ticker)
                if actionable:
                    output_dir.mkdir(parents=True, exist_ok=True)
                    scoped_csv = output_dir / "premarket_scope.csv"
                    rows_written = 0
                    with open(discovery_csv, "r", encoding="utf-8-sig", newline="") as fin, \
                         open(scoped_csv, "w", encoding="utf-8", newline="") as fout:
                        reader = _csv.DictReader(fin)
                        writer = _csv.DictWriter(fout, fieldnames=reader.fieldnames)
                        writer.writeheader()
                        for row in reader:
                            if str(row.get("ticker", "")).strip().upper() in actionable:
                                writer.writerow(row)
                                rows_written += 1
                    logger.info(f"   Premarket scope : {rows_written} tickers → {scoped_csv.name}")
                    discovery_csv = scoped_csv
            except Exception as e:
                logger.warning("⚠️  Premarket scope failed (%s) — using full discovery CSV", e)

    logger.info(f"   Discovery CSV : {discovery_csv.name}")
    logger.info(f"   Vanguard CSV  : {vanguard_csv.name}")
    logger.info(f"   Output dir    : {output_dir}")

    _cds_stage_enforced = os.environ.get(
        "AVSHUNTER_STAGE_GATING_ENFORCED", "0"
    ).strip().lower() in {"1", "true", "yes", "on"}
    ok = _run(
        "Options Intelligence Layer",
        [sys.executable, str(cfg.OPTIONS_INTEL), str(discovery_csv), str(vanguard_csv), run_id, str(output_dir)],
        critical=_cds_stage_enforced,
    )

    if not ok:
        if _cds_stage_enforced:
            logger.error(
                "❌ Options Intelligence failed under CDS enforcement — Evening run is not promotable."
            )
        else:
            logger.warning("⚠️  Options Intelligence failed — pipeline continues without options layer.")
    else:
        # Warn (not abort) if the output CSV is empty — SuperBrain needs it
        _oi_csv = output_dir / f"options_intelligence_{run_id}.csv"
        if not _oi_csv.exists() or _oi_csv.stat().st_size < 100:
            _empty_message = (
                "⚠️  Options Intelligence produced no output (empty or missing CSV).\n"
                "   SuperBrain and policy engine will have no signals to process.\n"
                "   Check options_intelligence log above for worklist, chain or contract errors."
            )
            if _cds_stage_enforced:
                logger.error(_empty_message + "\n   CDS enforcement blocks promotion.")
                ok = False
            else:
                logger.warning(
                    _empty_message
                    + "\n   Pipeline continues — morning validation will show 0 actionable signals."
                )
        if ok and not premarket_mode:
            try:
                _provider_meta = _integrate_provider_completeness_into_run_meta(
                    run_id,
                    options_summary_path=(
                        output_dir / f"options_intelligence_summary_{run_id}.json"
                    ),
                    operator_mode=operator_mode,
                )
                _provider_evidence = _provider_meta["provider_completeness_evidence"]
                logger.info(
                    "Provider finality integrated: condition=%s baseline_eligible=%s "
                    "complete=%s/%s closes=%s/%s",
                    _provider_meta.get("run_condition"),
                    _provider_meta.get("baseline_eligible"),
                    _provider_evidence.get("complete_chains"),
                    _provider_evidence.get("chains_expected"),
                    _provider_evidence.get("closes_present"),
                    _provider_evidence.get("underlying_tickers_expected"),
                )
            except Exception as _provider_meta_error:
                logger.error(
                    "Provider finality integration failed closed at run level: %s",
                    _provider_meta_error,
                )
                if _cds_stage_enforced:
                    ok = False
    run_dropoff_audit_checkpoint(run_id, "post_options")
    return ok


# ============================================================ PHASE EV-1.5: GOVERNED SHADOW

def run_ev3_governed_shadow(run_id: str, data_mode: str = "EOD") -> bool:
    """Run EV3 in a run-scoped, non-authoritative and non-critical shadow lane."""
    if not cfg.EV3_SHADOW_ENABLED:
        logger.info("EV-1.5 shadow disabled by AVSHUNTER_EV3_SHADOW_ENABLED")
        return True
    if not cfg.EV3_SHADOW_RUNNER.exists():
        logger.warning("EV-1.5 shadow skipped — runner not found: %s", cfg.EV3_SHADOW_RUNNER)
        return False
    command = [
        sys.executable,
        str(cfg.EV3_SHADOW_RUNNER),
        "--run-id", run_id,
        "--runs-dir", str(cfg.RUNS_DIR),
        "--barrier-cache", str(cfg.EV3_BARRIER_CACHE),
        "--phase", "MORNING" if str(data_mode).upper() == "MORNING" else "EOD",
    ]
    if cfg.EV3_FUNCTIONAL_TEST_NOW_UTC:
        command.extend(["--now-utc", cfg.EV3_FUNCTIONAL_TEST_NOW_UTC])
        logger.warning(
            "EV-1.5 uses FIXED_FUNCTIONAL_TEST clock=%s; evidence has no capital authority",
            cfg.EV3_FUNCTIONAL_TEST_NOW_UTC,
        )
    ok = _run("Phase EV-1.5 Production Evidence", command, critical=False)
    if not ok:
        logger.warning("EV-1.5 evidence failed in isolation — production pipeline continues unchanged")
    return ok


def run_ev3_authority_overlay(run_id: str) -> bool:
    """Publish EV3 audit fields in permanently advisory mode."""
    if not cfg.EV3_AUTHORITY_APPLIER.exists():
        logger.warning("EV3 advisory overlay skipped — applier not found: %s", cfg.EV3_AUTHORITY_APPLIER)
        return True
    command = [
        sys.executable,
        str(cfg.EV3_AUTHORITY_APPLIER),
        "--run-id", run_id,
        "--runs-dir", str(cfg.RUNS_DIR),
    ]
    if cfg.EV3_AUTHORITY_REQUESTED:
        logger.warning(
            "AVSHUNTER_EV3_AUTHORITY_ENABLED was requested but is retired; "
            "EV remains advisory only"
        )
    ok = _run("Phase EV-3 Advisory Overlay", command, critical=False)
    if ok:
        logger.info("EV3 overlay published in PRODUCTION_EVIDENCE_ADVISORY mode")
    return ok


# ============================================================ PHASE 8c: CORE INTEL EXPORTER


def run_core_intel_exporter(run_id: str, strict: bool = False) -> bool:
    """CORE INTEL Exporter (non-critical)."""
    logger.info("=" * 80)
    logger.info("PHASE 8c: CORE INTEL EXPORTER")
    logger.info("=" * 80)

    if not cfg.CORE_INTEL_EXPORTER.exists():
        logger.warning("⏭️  Core Intel Exporter skipped — script not deployed: %s", cfg.CORE_INTEL_EXPORTER)
        return True

    vanguard_csv = cfg.RUNS_DIR / run_id / "vanguard" / "vanguard_signals.csv"
    if not vanguard_csv.exists():
        logger.warning("⚠️  Core Intel Exporter skipped — vanguard_signals.csv not found: %s", vanguard_csv)
        return False

    options_dir = cfg.RUNS_DIR / run_id / "options"
    options_csv: Optional[Path] = None
    if options_dir.exists():
        candidates = sorted(
            list(options_dir.glob(f"options_intelligence_phantom_{run_id}.csv")) +
            list(options_dir.glob(f"options_intelligence_{run_id}.csv")),
            # PHANTOM-CORE-EXPORTER-HOTFIX 2026-05-22:
            # Path.stat().st_mtime is already a float timestamp on Windows/Python.
            key=lambda p: (0 if "phantom" in p.name else 1, -float(p.stat().st_mtime)),
        )
        if candidates:
            options_csv = candidates[0]
        # Retain the validated evidence copy when Phantom itself is bypassed.
        from contracts.actuarial_evidence import preferred_options_input
        _preferred_options = preferred_options_input(cfg.RUNS_DIR / run_id)
        if _preferred_options.is_file():
            options_csv = _preferred_options

    cmd = [sys.executable, str(cfg.CORE_INTEL_EXPORTER), "--run-id", run_id]
    if options_csv:
        cmd += ["--options-csv", str(options_csv)]
    if strict:
        cmd.append("--strict")

    logger.info(f"   Run ID       : {run_id}")
    logger.info(f"   Vanguard CSV : {vanguard_csv.name}")
    logger.info(f"   Options CSV  : {options_csv.name if options_csv else 'not available'}")
    logger.info(f"   Strict mode  : {strict}")

    ok = _run("Core Intel Exporter", cmd, critical=False)
    if not ok:
        logger.warning("⚠️  Core Intel Exporter failed — pipeline continues.")
    return ok


# ============================================================ PHASE 8d: SUPER BRAIN LAYER

def run_superbrain_layer(run_id: str, premarket_mode: bool = False, eod_mode: bool = True) -> bool:
    """
    Phase 8d — delegates to run_superbrain_passthrough().
    SuperBrain scoring deprecated 2026-04-28. Passthrough retained because
    EIL, GARCH, WBS require superbrain_enriched CSV to exist.
    Sprint 2: wrapper collapsed — no intermediate logic here.
    """
    return run_superbrain_passthrough(run_id)


# ============================================================ PATCH 1: HORIZON PROPAGATION HELPER

def _governed_thesis_window_sessions(run_id: str) -> int | None:
    """The governed thesis window (``outcome.window_sessions``, ACK D2) effective on the run's date."""
    try:
        from datetime import date as _date
        from avshunter.config.adapters import load_registry
        from avshunter.shared.xnys_calendar import xnys_session_on_or_before
        run_date = _date(int(run_id[:4]), int(run_id[4:6]), int(run_id[6:8]))
        session = xnys_session_on_or_before(run_date)       # the registry resolves only on XNYS sessions
        return int(load_registry().resolve(session).get("outcome.window_sessions").value)
    except Exception as exc:  # noqa: BLE001 - reported as THESIS_WINDOW_UNAVAILABLE on every row
        logger.warning("Thesis window unresolvable for %s: %s: %s", run_id, type(exc).__name__, exc)
        return None


def patch_horizon_fields_into_csv(run_id: str, target_csv: Path, label: str) -> bool:
    """
    PATCH 1 (MUST): Stamp Phase 1B horizon routing fields into a downstream CSV.

    Why this exists:
    Phase 1B writes horizon_*.csv files before superbrain_enriched exists.
    run_superbrain_passthrough() copies OI → superbrain. Unless OI already has
    horizon fields, superbrain will be missing them and EIL horizon gates
    (11_20d → MONITOR_ONLY, 6_10d → 0.70x) will never fire.

    This function is called twice:
      1. After Phase 1B, targeting the OI CSV  (PATCH 2a)
      2. After Phase 8d, targeting superbrain   (PATCH 2b, defence-in-depth)

    Merge strategy:
      - Prefer signal_id if both files carry it (avoids ticker collision for
        tickers with both CALL and PUT candidates)
      - Fall back to ticker if signal_id absent
    """
    try:
        import pandas as _pd_hp

        if not target_csv.exists():
            logger.warning(
                "Horizon patch skipped for %s — target CSV not found: %s", label, target_csv
            )
            return False

        horizon_dir = cfg.RUNS_DIR / run_id / "horizon"
        if not horizon_dir.exists():
            logger.warning(
                "Horizon patch skipped for %s — horizon dir not found: %s", label, horizon_dir
            )
            return False

        horizon_frames = []
        for _bucket in ("1_5d", "6_10d", "11_20d", "blocked"):
            _hp = horizon_dir / f"horizon_{_bucket}_{run_id}.csv"
            if not _hp.exists():
                continue
            _hdf = _pd_hp.read_csv(_hp, low_memory=False, keep_default_na=False, na_values=[''])
            if _hdf.empty or "ticker" not in _hdf.columns:
                continue
            _hdf["ticker"] = _hdf["ticker"].astype(str).str.strip().str.upper()
            # Router bucket = contract expiry; the thesis horizon stays Discovery's (ACK, 18 Sep 2026).
            _hdf["contract_expiry_bucket"] = _bucket
            _keep = [
                c for c in [
                    "ticker", "signal_id", "instrument",
                    "contract_expiry_bucket", "horizon_action",
                    "horizon_size_multiplier", "horizon_block_reason",
                    "horizon_source", "router_version",
                ]
                if c in _hdf.columns
            ]
            horizon_frames.append(_hdf[_keep].copy())

        if not horizon_frames:
            logger.warning("Horizon patch skipped for %s — no horizon CSVs found", label)
            return False

        route_df = _pd_hp.concat(horizon_frames, ignore_index=True)
        target_df = _pd_hp.read_csv(target_csv, low_memory=False, keep_default_na=False, na_values=[''])

        if target_df.empty or "ticker" not in target_df.columns:
            logger.warning("Horizon patch skipped for %s — target has no ticker rows", label)
            return False

        target_df["ticker"] = target_df["ticker"].astype(str).str.strip().str.upper()

        _horizon_cols = [
            "contract_expiry_bucket", "horizon_action",
            "horizon_size_multiplier", "horizon_block_reason",
            "horizon_source", "router_version",
        ]
        # Drop stale horizon columns before merge
        target_df = target_df.drop(
            columns=[c for c in _horizon_cols if c in target_df.columns], errors="ignore"
        )

        if "signal_id" in target_df.columns and "signal_id" in route_df.columns:
            route_df = route_df.drop_duplicates(subset=["signal_id"], keep="first")
            _merge_cols = [c for c in ["signal_id"] + _horizon_cols if c in route_df.columns]
            patched = target_df.merge(route_df[_merge_cols], on="signal_id", how="left")
            _merge_key = "signal_id"
        else:
            route_df = route_df.drop_duplicates(subset=["ticker"], keep="first")
            _merge_cols = [c for c in ["ticker"] + _horizon_cols if c in route_df.columns]
            patched = target_df.merge(route_df[_merge_cols], on="ticker", how="left")
            _merge_key = "ticker"

        patched["contract_expiry_bucket"] = patched["contract_expiry_bucket"].fillna("unrouted")
        patched["horizon_action"] = patched["horizon_action"].fillna("UNKNOWN")
        patched["horizon_size_multiplier"] = patched["horizon_size_multiplier"].fillna(0.0)
        patched["horizon_block_reason"] = patched["horizon_block_reason"].fillna("")

        # EV3 consumes planned_hold_sessions as part of the same governed
        # horizon contract. Patching only horizon_bucket leaves the provisional
        # pre-router hold in place (for example hold=5 with bucket=6_10d), which
        # is a deterministic REJECT_HORIZON defect. Re-derive both fields from
        # the final router bucket atomically.
        # ACK 18 Sep 2026: two facts, each with one owner.
        #   anticipated_move_sessions - when the move is expected: Discovery's thesis horizon (never the
        #     router's contract-expiry bucket).  Informs display, timing and measurement.
        #   planned_hold_sessions - how long the contract may be held: the governed thesis window (D2).  It
        #     sets the required contract runway and the valuation window, so it is never shortened to the
        #     anticipated move.  Unresolvable values are flagged, never defaulted.
        _hold_by_bucket = {"1_5d": 5, "6_10d": 10, "11_20d": 20}
        if "horizon_bucket" not in patched.columns:
            patched["horizon_bucket"] = _pd_hp.NA
        _thesis_bucket = patched["horizon_bucket"].astype("string").str.strip().str.lower()
        patched["anticipated_move_sessions"] = _thesis_bucket.map(_hold_by_bucket).astype("Int64")
        patched["anticipated_move_source"] = _thesis_bucket.map(
            {bucket: "DISCOVERY_THESIS_HORIZON" for bucket in _hold_by_bucket}
        ).fillna("HORIZON_UNAVAILABLE")
        # Step 3 (ACK 4 Oct 2026, decision 2): the planned hold is the evidence runway or nothing - never the
        # governed 20. Rows without evidence carry no hold, and the source says why.
        # Contract selection owns the measured hold. The router must not erase
        # a calibrated/pooled hold merely because narrower duration evidence
        # was unavailable. Never recover from legacy buckets or hold labels.
        _hold_bases = ("DURATION_EVIDENCE", "POOLED_EVIDENCE", "VOLATILITY_TIME_TO_LEVEL")
        _owned_holds = []
        for _row in patched.to_dict("records"):
            _owned = None
            for _value_field, _basis_field in (
                ("planned_hold_sessions", "planned_hold_source"),
                ("contract_runway_hold_sessions", "contract_runway_basis"),
            ):
                _basis = str(_row.get(_basis_field) or "")
                _value = _pd_hp.to_numeric(_row.get(_value_field), errors="coerce")
                if _basis.startswith(_hold_bases) and _pd_hp.notna(_value) and 0 <= _value < float('inf'):
                    _owned = (round(float(_value)), _basis)
                    break
            _owned_holds.append(_owned)
        patched["planned_hold_sessions"] = _pd_hp.array([_pd_hp.NA] * len(patched), dtype="Int64")
        patched["planned_hold_source"] = "NO_EVIDENCE_HOLD"
        # Step 4b (ACK 3 Oct 2026, option B): a daily trade-side event's q80 time to its level is the runway
        # (planned hold); its median is the anticipated move time. Other rows keep the governed window, and
        # the source says why. Options intelligence stamped the evidence on the row before this patch.
        if "evidence_runway_sessions" in patched.columns:
            _ev_hold = _pd_hp.to_numeric(patched["evidence_runway_sessions"], errors="coerce")
            _ev_move = _pd_hp.to_numeric(patched.get("evidence_move_sessions"), errors="coerce")
            _ev_basis = patched.get("evidence_runway_basis", _pd_hp.Series("", index=patched.index)).fillna("").astype(str)
            _has_hold = _ev_hold.notna()
            patched.loc[_has_hold, "planned_hold_sessions"] = _ev_hold[_has_hold].round().astype("Int64")
            patched.loc[_has_hold, "planned_hold_source"] = _ev_basis[_has_hold]
            _labelled = ~_has_hold & _ev_basis.ne("")
            patched.loc[_labelled, "planned_hold_source"] = "NO_EVIDENCE_HOLD|" + _ev_basis[_labelled]
            _has_move = _ev_move.notna()
            patched.loc[_has_move, "anticipated_move_sessions"] = _ev_move[_has_move].round().astype("Int64")
            patched.loc[_has_move, "anticipated_move_source"] = "DURATION_EVIDENCE_Q50"
        for _index, _owned in zip(patched.index, _owned_holds):
            if _owned is not None:
                patched.at[_index, "planned_hold_sessions"] = _owned[0]
                patched.at[_index, "planned_hold_source"] = _owned[1]
        # Step 3 (ACK 4 Oct 2026, decision 1a): EV3 values at the nearest grid point at or below the evidence hold.
        from vanguard.ev3_stage0 import grid_hold_for
        _ev3 = [grid_hold_for(None if _pd_hp.isna(h) else h) for h in patched["planned_hold_sessions"]]
        patched["ev3_planned_hold_sessions"] = _pd_hp.array([h for h, _ in _ev3], dtype="Int64")
        patched["ev3_hold_basis"] = [b for _, b in _ev3]

        patched.to_csv(target_csv, index=False)

        _matched = int((patched["contract_expiry_bucket"] != "unrouted").sum())
        logger.info(
            "✅ Horizon patch → %s | matched=%d/%d via %s | file=%s",
            label, _matched, len(patched), _merge_key, target_csv.name,
        )
        return True

    except Exception as _hp_err:
        logger.warning("⚠️  Horizon patch failed for %s — %s", label, _hp_err)
        return False


def patch_earnings_fields_into_csv(run_id: str, target_csv: Path, label: str, *, fetcher=None) -> bool:
    """Earnings disclosure (ACK 3 Oct 2026; design AVS_ANTICIPATED_MOVE_DESIGN_20261003 §9 step 1).

    Stamps EARNINGS_DISCLOSURE_FIELDS onto the options CSV after the horizon patch, so the planned hold and
    the contract expiry are known. One MarketData fetch per ticker per run (session cache). Catalysts are
    bonuses: these fields are disclosure only and never feed a gate or score. A failure leaves the rows
    UNKNOWN (stated), never empty and never "no catalyst".
    """
    try:
        import pandas as _pd_ed
        from avshunter.shared.xnys_calendar import xnys_session_on_or_before
        from canonical_data.marketdata_earnings import fetch_marketdata_earnings
        from earnings_calendar_enricher import EARNINGS_DISCLOSURE_FIELDS, earnings_disclosure

        if not target_csv.exists():
            logger.warning("Earnings patch skipped for %s - target CSV not found: %s", label, target_csv)
            return False
        frame = _pd_ed.read_csv(target_csv, low_memory=False)
        if frame.empty or "ticker" not in frame.columns:
            logger.warning("Earnings patch skipped for %s - no ticker rows", label)
            return False
        as_of = xnys_session_on_or_before(date(int(run_id[:4]), int(run_id[4:6]), int(run_id[6:8])))
        tickers = frame["ticker"].astype(str).str.strip().str.upper()
        if fetcher is None:
            cache_dir = Path(cfg.RUNS_DIR).parents[1] / "cache" / "marketdata_earnings"
            calendar = fetch_marketdata_earnings(tickers.unique(), as_of=as_of, cache_dir=cache_dir)
            # Output-trust item 9 (ACK 9 Oct 2026): tastytrade is the second source; each date carries its tier.
            from canonical_data.tastytrade_earnings import fetch_tastytrade_earnings
            from domain.earnings_confirmation import reconcile_earnings
            # one cached tastytrade market-metrics call serves the earnings tiers and the dividend yield (ACK 10 Oct)
            tasty = fetch_tastytrade_earnings(tickers.unique(), as_of=as_of,
                                              cache_dir=Path(cfg.RUNS_DIR).parents[1] / "cache" / "tastytrade_metrics")
            calendar = {t: reconcile_earnings(calendar.get(t), tasty.get(t)) for t in tickers.unique()}
        else:
            calendar = fetcher(list(tickers.unique()), as_of)

        def _first(row, *names):
            for name in names:
                value = row.get(name)
                if value is not None and str(value).strip() not in ("", "nan", "NaN", "None"):
                    return value
            return None

        rows = [earnings_disclosure(calendar.get(t) or {"state": "UNKNOWN", "reason": "NOT_FETCHED"},
                                    as_of=as_of,
                                    hold_sessions=_first(r, "planned_hold_sessions"),
                                    expiry=_first(r, "contract_expiry", "expiry", "selected_contract_expiry"))
                for t, r in zip(tickers, frame.to_dict("records"))]
        disclosed = _pd_ed.DataFrame(rows, columns=list(EARNINGS_DISCLOSURE_FIELDS), index=frame.index)
        frame = frame.drop(columns=[c for c in EARNINGS_DISCLOSURE_FIELDS if c in frame.columns])
        _pd_ed.concat([frame, disclosed], axis=1).to_csv(target_csv, index=False)
        counts = disclosed["earnings_state"].value_counts().to_dict()
        tiers = disclosed["earnings_date_confirmation"].value_counts().to_dict()
        logger.info("Earnings disclosure -> %s | %s | tiers %s | file=%s", label, counts, tiers, target_csv.name)
        return True
    except Exception as _ed_err:  # noqa: BLE001 - disclosure never stops the pipeline
        logger.warning("Earnings patch failed for %s - %s: %s", label, type(_ed_err).__name__, _ed_err)
        return False


def run_superbrain_passthrough(run_id: str) -> bool:
    """
    Phase 8d passthrough (FIX-2026-04-30): copies OI-enriched CSV →
    superbrain_enriched_{run_id}.csv and maps options_verdict → sb_final_verdict.

    EIL, GARCH, WBS, and CT Gate all require superbrain_enriched to exist.
    SuperBrain script was deprecated 2026-04-28; this passthrough ensures the
    downstream consumers still receive a correctly shaped CSV.
    """
    import pandas as _pd
    logger.info("=" * 80)
    logger.info("PHASE 8d: SUPERBRAIN PASSTHROUGH")
    logger.info("=" * 80)

    oi_csv_original = cfg.RUNS_DIR / run_id / "options" / f"options_intelligence_{run_id}.csv"
    oi_csv_phantom  = cfg.RUNS_DIR / run_id / "options" / f"options_intelligence_phantom_{run_id}.csv"
    from contracts.actuarial_evidence import preferred_options_input
    oi_csv = preferred_options_input(cfg.RUNS_DIR / run_id)
    if oi_csv == oi_csv_phantom:
        logger.info("PHANTOM handoff active: using %s", oi_csv.name)
    sb_dir = cfg.RUNS_DIR / run_id / "superbrain"
    sb_csv = sb_dir / f"superbrain_enriched_{run_id}.csv"

    if not oi_csv.exists():
        logger.warning("⚠️  Phase 8d passthrough skipped — OI CSV not found: %s", oi_csv)
        return False

    try:
        sb_dir.mkdir(parents=True, exist_ok=True)
        df = _pd.read_csv(oi_csv, low_memory=False)

        # Horizon governance audit — if horizon_bucket is absent here, the
        # EIL horizon gate (11-20D MONITOR_ONLY, 6-10D 0.70x) will not fire.
        # patch_horizon_fields_into_csv() is called after this passthrough
        # to ensure EIL receives the correct fields.
        if "horizon_bucket" not in df.columns:
            logger.warning(
                "⚠️  SuperBrain passthrough: horizon_bucket missing from OI CSV. "
                "EIL horizon gates may not activate unless patched after passthrough. "
                "patch_horizon_fields_into_csv() will attempt remediation."
            )

        # Map options_verdict → sb_final_verdict (required by EIL guard)
        if "options_verdict" in df.columns:
            if "sb_final_verdict" not in df.columns:
                df["sb_final_verdict"] = df["options_verdict"]
                logger.info("   Mapped options_verdict → sb_final_verdict")
        else:
            if "sb_final_verdict" not in df.columns:
                df["sb_final_verdict"] = "STAND_DOWN"
                logger.warning("   options_verdict column absent — sb_final_verdict defaulted to STAND_DOWN")

        # ITEM 2 — EIL spread column guarantee.
        # EIL S1 liquidity gate reads contract_spread_pct, contract_premium,
        # options_bid, options_ask from the superbrain row. If any are absent
        # EIL falls back to hardcoded 0.04 for every ticker → all rows get
        # identical spread → SANITY_WARN_SPREAD → block rate distorted.
        #
        # These columns originate in avshunter_options_intelligence.py.
        # If OI wrote them they survive the passthrough unchanged.
        # If OI did not write them (API failure, EOD synthetic path) we
        # insert NaN placeholders so EIL knows data is absent rather than
        # silently using a wrong default.
        _SPREAD_COLS = {
            "contract_spread_pct": float("nan"),  # decimal fraction e.g. 0.157
            "contract_premium":    float("nan"),  # mid price of selected contract
            "options_bid":         float("nan"),  # bid of selected contract
            "options_ask":         float("nan"),  # ask of selected contract
            "contract_iv":         float("nan"),  # implied volatility decimal
            "contract_delta":      float("nan"),  # delta of selected contract
        }
        _missing_spread = []
        for col, default in _SPREAD_COLS.items():
            if col not in df.columns:
                df[col] = default
                _missing_spread.append(col)

        if _missing_spread:
            logger.warning(
                "⚠️  Phase 8d: %d spread/contract columns absent from OI CSV — "
                "inserted as NaN so EIL uses synthesis path not hardcoded default. "
                "Missing: %s. "
                "Check avshunter_options_intelligence.py output for these fields.",
                len(_missing_spread), ", ".join(_missing_spread),
            )
        else:
            logger.info(
                "✅ Phase 8d: all spread/contract columns present "
                "(contract_spread_pct, premium, bid, ask, iv, delta)"
            )

        df.to_csv(sb_csv, index=False)
        logger.info(
            "✅ Phase 8d passthrough: superbrain_enriched written (%d rows) → %s",
            len(df), sb_csv,
        )
        return True

    except Exception as e:
        logger.error("❌ Phase 8d passthrough failed: %s", e)
        return False


def run_position_lock_check(run_id: str) -> bool:
    """
    Read open positions from trade journal. Write locked_tickers_{run_id}.txt
    so SuperBrain can suppress re-signalling of live trades.
    Non-critical — if journal not present, pipeline runs normally.
    """
    try:
        journal_script = cfg.BASE_DIR / "avshunter_trade_journal.py"
        if not journal_script.exists():
            return True

        # Import journal directly to read open tickers
        import importlib.util, sys as _sys
        spec = importlib.util.spec_from_file_location("trade_journal", str(journal_script))
        jmod = importlib.util.module_from_spec(spec)
        _sys.modules["trade_journal"] = jmod  # FIX-IMPORT-01
        spec.loader.exec_module(jmod)

        db_path = jmod.DEFAULT_DB_PATH
        open_tickers = jmod.get_open_tickers(db_path)

        if not open_tickers:
            logger.info("Position lock: no open positions — all tickers eligible")
            return True

        # Write lock file to run dir so downstream modules can read it
        run_dir  = cfg.RUNS_DIR / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        lock_file = run_dir / f"locked_tickers_{run_id}.txt"
        lock_file.write_text("\n".join(sorted(open_tickers)), encoding="utf-8")

        logger.info(f"Position lock: {len(open_tickers)} ticker(s) locked — "
                    f"{', '.join(sorted(open_tickers))}")
        logger.info(f"   Lock file: {lock_file}")
        logger.info(f"   These tickers will NOT be re-signalled until journal exit is logged.")
        return True

    except Exception as e:
        logger.warning(f"Position lock check failed (non-critical): {e}")
        return True


def run_catastrophe_gate(run_id: str) -> bool:
    """
    Sprint 2: Catastrophe Gate removed from live decision chain.
    Was running in shadow mode with no measured outcome contribution.
    Function retained as a no-op stub so call sites require no changes.
    Returns True so pipeline continues normally.
    """
    logger.info("=" * 80)
    logger.info("PHASE 8b: CATASTROPHE GATE — removed Sprint 2 (was shadow mode, no contribution)")
    logger.info("=" * 80)
    return True


def run_wall_break_scorer(run_id: str) -> bool:
    """Layer 4b: Wall Break Scorer -- runs after SuperBrain."""
    logger.info("=" * 80)
    logger.info("PHASE 8e: WALL BREAK SCORER")
    logger.info("=" * 80)

    wbs_script = cfg.BASE_DIR / "wall_break_scorer.py"
    if not wbs_script.exists():
        logger.warning("WBS skipped -- wall_break_scorer.py not deployed: %s", wbs_script)
        return True

    run_dir    = cfg.RUNS_DIR / run_id
    sb_csv     = run_dir / "superbrain" / f"superbrain_enriched_{run_id}.csv"
    oi_csv     = run_dir / "options"    / f"options_intelligence_{run_id}.csv"
    output_dir = run_dir / "superbrain"

    if not sb_csv.exists():
        logger.warning("WBS skipped -- superbrain_enriched CSV not found: %s", sb_csv)
        return True
    if not oi_csv.exists():
        logger.warning("WBS skipped -- options_intelligence CSV not found: %s", oi_csv)
        return True

    output_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable, str(wbs_script),
        str(sb_csv), str(oi_csv),
        run_id, str(output_dir),
    ]
    ok = _run("Wall Break Scorer", cmd, critical=False)
    if not ok:
        logger.warning("WBS failed -- pipeline continues unaffected")
    return True


# ============================================================ WS2: GOVERNED TRIGGER SPINE

_WS2_TRIGGER_INPUT_COLS = (
    "crabel_state", "crabel_compression", "atr_percentile_rank",
    "vwap_bias", "control_state", "wyckoff_phase_bucket",
    "catalyst_proximity", "days_in_range", "adx_14", "ema_stack",
    "dominant_trend", "volume_ratio", "layer1__control__controller",
    "layer1__auction_state", "precor_intent",
    "layer2__sample_confidence_bucket", "layer2__preferred_horizon",
    "layer2__state_match_method", "layer2__state_match_stage",
    "layer2__state_match_dimensions", "layer2__state_match_quality",
    "layer2__state_match_is_exact",
    # Phase 5.3: GO eligibility mirrors the thesis's own event readiness, owned by Discovery.
    "thesis__readiness", "thesis__readiness_reason", "thesis__readiness_event_date",
    # Output-trust item 3: an unjustified or invalid geometry cannot be GO.
    "geometry_justification",
)


def commute_trigger_spine_before_eil(run_id: str) -> dict:
    """Calculate one governed trigger block on the EIL input spine.

    Trigger Layer package processing remains the calculation owner.  This
    bridge supplies its categorical result to SuperBrain before EIL writes the
    immutable execution artifact, eliminating the late post-EIL authority join.
    """
    import pandas as _pd_ws2
    from execution_schema import (
        TRIGGER_HANDOFF_SCHEMA_VERSION,
        validate_trigger_handoff_row,
    )
    from trigger_layer import enrich_csv as _ws2_enrich_csv

    _run_dir = cfg.RUNS_DIR / run_id
    _spine_path = _run_dir / "superbrain" / f"superbrain_enriched_{run_id}.csv"
    _vanguard_path = _run_dir / "options" / f"vanguard_signals_enriched_{run_id}.csv"
    if not _spine_path.exists():
        raise FileNotFoundError(f"WS2 EIL input spine not found: {_spine_path}")
    if not _vanguard_path.exists():
        raise FileNotFoundError(f"WS2 Vanguard trigger source not found: {_vanguard_path}")

    _spine = _pd_ws2.read_csv(_spine_path, low_memory=False)
    _vanguard = _pd_ws2.read_csv(_vanguard_path, low_memory=False)
    for _name, _frame in (("EIL_INPUT", _spine), ("VANGUARD", _vanguard)):
        if "ticker" not in _frame.columns:
            raise ValueError(f"WS2 {_name} frame has no ticker column")
        _frame["ticker"] = _frame["ticker"].fillna("").astype(str).str.strip().str.upper()
        if _frame["ticker"].eq("").any():
            raise ValueError(f"WS2 {_name} frame contains blank ticker identity")
        if _frame["ticker"].duplicated().any():
            _duplicates = sorted(
                _frame.loc[_frame["ticker"].duplicated(keep=False), "ticker"].unique().tolist()
            )
            raise ValueError(f"WS2 {_name} frame contains duplicate tickers: {_duplicates[:10]}")

    _source_cols = [column for column in _WS2_TRIGGER_INPUT_COLS if column in _vanguard.columns]
    if not _source_cols:
        raise ValueError("WS2 Vanguard frame has no trigger input columns")
    _spine = _spine.drop(columns=[c for c in _source_cols if c in _spine.columns], errors="ignore")
    _spine = _spine.merge(
        _vanguard[["ticker", *_source_cols]], on="ticker", how="left", validate="one_to_one"
    )
    _staged_path = _spine_path.with_name(f".{_spine_path.name}.ws2.tmp")
    _spine.to_csv(_staged_path, index=False)

    _stats = _ws2_enrich_csv(_staged_path, inplace=True)
    if int(_stats.get("patched", 0)) != len(_spine):
        raise RuntimeError(
            "WS2 Trigger Layer did not classify the complete EIL input spine: "
            f"patched={_stats.get('patched', 0)} expected={len(_spine)}"
        )

    _governed = _pd_ws2.read_csv(_staged_path, low_memory=False)
    _governed["trigger_handoff_schema_version"] = TRIGGER_HANDOFF_SCHEMA_VERSION
    for _index, _row in enumerate(_governed.to_dict(orient="records")):
        try:
            validate_trigger_handoff_row(_row)
        except ValueError as _error:
            raise RuntimeError(
                "WS2 pre-EIL trigger validation failed: "
                f"row={_index} ticker={_row.get('ticker', '')} error={_error}"
            ) from _error
    _governed.to_csv(_staged_path, index=False)
    _staged_path.replace(_spine_path)
    return {**_stats, "source_columns": len(_source_cols), "rows": len(_governed)}


def verify_trigger_spine_after_eil(run_id: str) -> dict:
    """Prove trigger values survived EIL without a second calculation/join."""
    import pandas as _pd_ws2
    from execution_schema import TRIGGER_HANDOFF_FIELDS, validate_trigger_handoff_row

    _run_dir = cfg.RUNS_DIR / run_id
    _paths = {
        "execution": _run_dir / "execution" / f"execution_v3_5_{run_id}.csv",
        "eil_enriched": _run_dir / "superbrain" / f"eil_enriched_{run_id}.csv",
    }
    _frames = {}
    for _name, _path in _paths.items():
        if not _path.exists():
            raise FileNotFoundError(f"WS2 {_name} artifact missing: {_path}")
        _frame = _pd_ws2.read_csv(_path, low_memory=False)
        if "ticker" not in _frame.columns or _frame["ticker"].duplicated().any():
            raise ValueError(f"WS2 {_name} ticker identity is missing or non-unique")
        _frame["ticker"] = _frame["ticker"].fillna("").astype(str).str.strip().str.upper()
        for _index, _row in enumerate(_frame.to_dict(orient="records")):
            try:
                validate_trigger_handoff_row(_row)
            except ValueError as _error:
                raise RuntimeError(
                    f"WS2 {_name} trigger validation failed at row {_index}: {_error}"
                ) from _error
        _frames[_name] = _frame.set_index("ticker")

    _execution = _frames["execution"]
    _enriched = _frames["eil_enriched"]
    if set(_execution.index) != set(_enriched.index):
        raise RuntimeError("WS2 execution and EIL-enriched ticker sets differ")
    _mismatches = []
    for _ticker in _execution.index:
        for _field in TRIGGER_HANDOFF_FIELDS:
            _left = str(_execution.at[_ticker, _field]).strip().upper()
            _right = str(_enriched.at[_ticker, _field]).strip().upper()
            if _left != _right:
                _mismatches.append((_ticker, _field, _left, _right))
                if len(_mismatches) >= 10:
                    break
        if len(_mismatches) >= 10:
            break
    if _mismatches:
        raise RuntimeError(f"WS2 trigger spine changed after EIL: {_mismatches}")
    return {"rows": len(_execution), "mismatches": 0}


# ============================================================ PHASE 9: EXECUTION INTELLIGENCE LAYER

def run_execution_intelligence_layer(run_id: str) -> bool:
    """
    Phase 9: Execution Intelligence Layer (EIL).
    Runs after Wall Break Scorer. Enriches actionable signals with
    microstructure analysis: liquidity gating, IV distortion, GEX flip,
    OBI, and POC timing. Non-critical — pipeline continues if EIL fails.

    DOI-1 fixes EIL as advisory telemetry. It cannot be promoted to a gate by
    environment configuration.
    Output: eil_enriched_{run_id}.csv alongside superbrain_enriched CSV.
    """
    logger.info("=" * 80)
    logger.info("PHASE 9: EXECUTION INTELLIGENCE LAYER (EIL)")
    logger.info("=" * 80)

    if not cfg.EIL_RUNNER.exists():
        logger.warning("⏭️  EIL skipped — execution_intelligence_runner.py not deployed: %s", cfg.EIL_RUNNER)
        return False

    sb_csv = cfg.RUNS_DIR / run_id / "superbrain" / f"superbrain_enriched_{run_id}.csv"
    if not sb_csv.exists():
        logger.warning("⚠️  EIL skipped — superbrain_enriched CSV not found: %s", sb_csv)
        return False

    # Guard: verify sb_final_verdict column exists before EIL fires.
    # EIL reads this column to filter actionable signals. If SuperBrain failed
    # to write it (schema mismatch or early crash), EIL would silently process
    # zero signals. Warn and skip rather than produce a misleading empty output.
    try:
        import csv as _csv_mod
        with open(sb_csv, "r", encoding="utf-8-sig", newline="") as _f:
            _headers = next(_csv_mod.reader(_f), [])
        if "sb_final_verdict" not in _headers:
            logger.warning(
                "⚠️  EIL skipped — 'sb_final_verdict' column missing from superbrain_enriched CSV.\n"
                "   SuperBrain may have failed silently or written an older schema.\n"
                "   Re-run SuperBrain manually: python scripts\\avshunter_superbrain_layer.py\n"
                "   Then re-run EIL: python execution_intelligence_runner.py --run_id %s", run_id
            )
            return False
    except Exception as _guard_err:
        logger.warning("⚠️  EIL column guard check failed (%s) — proceeding anyway.", _guard_err)

    advisory_only = True
    logger.info("   Advisory mode : %s (DOI-1 governed invariant)", advisory_only)
    logger.info("   Input CSV     : %s", sb_csv.name)

    cmd = [sys.executable, str(cfg.EIL_RUNNER), "--run_id", run_id]
    # Deliberately never append ``--live``. EIL output remains explanatory
    # evidence regardless of environment variables or operator shell state.

    ok = _run("Execution Intelligence Layer", cmd, critical=False)
    if not ok:
        logger.error("EIL failed - downstream EIL handoff stages cannot run for this cycle.")
        return False

    # EIL is a required handoff artifact for GARCH->EIL merge, trigger 8.6b,
    # handoff guard, and execution export. Treat a missing or malformed file as
    # failed, rather than letting later stages skip silently.
    try:
        import pandas as _pd_eil_contract
        _eil_contract_path = cfg.RUNS_DIR / run_id / "superbrain" / f"eil_enriched_{run_id}.csv"
        if not _eil_contract_path.exists():
            logger.error("EIL output missing after runner completed: %s", _eil_contract_path)
            return False
        _eil_contract_df = _pd_eil_contract.read_csv(_eil_contract_path, nrows=5, low_memory=False)
        _eil_required = {"ticker", "eil_v3_verdict"}
        _eil_missing = sorted(_eil_required - set(_eil_contract_df.columns))
        if _eil_missing:
            logger.error("EIL output malformed; missing required columns: %s", _eil_missing)
            return False
    except Exception as _eil_contract_err:
        logger.error("EIL output validation failed: %s", _eil_contract_err)
        return False

    # ── Patch 3: EIL sector field preservation guard ─────────────────────────
    # PRODUCTION CONTRACT (D-MACRO-SEC-002):
    #   execution_intelligence_runner.py MUST build output rows as:
    #       out_row = dict(input_row)   # preserve ALL input fields
    #       out_row.update(eil_fields)  # then overlay EIL fields
    #   NOT as: out_row = eil_fields   (loses sector alignment columns)
    #
    # This guard detects if the runner lost sector alignment columns and patches
    # them back from superbrain_enriched before downstream modules read eil_enriched.
    # ─────────────────────────────────────────────────────────────────────────
    _SECTOR_COLS = [
        "macro_sector_bias", "sector_alignment_label", "sector_alignment_score",
        "sector_alignment_flag", "sector_etf_mapped", "gics_sector_norm",
        "sector_bias_source", "sector_conviction_context", "sector_alignment_note",
    ]
    try:
        import pandas as _pd_eil
        _eil_csv = cfg.RUNS_DIR / run_id / "superbrain" / f"eil_enriched_{run_id}.csv"
        _sb_csv2 = cfg.RUNS_DIR / run_id / "superbrain" / f"superbrain_enriched_{run_id}.csv"
        if _eil_csv.exists() and _sb_csv2.exists():
            _eil_df = _pd_eil.read_csv(_eil_csv, low_memory=False)
            _missing_sector = [c for c in _SECTOR_COLS if c not in _eil_df.columns]
            if _missing_sector:
                logger.warning(
                    "⚠️  EIL runner dropped sector alignment columns: %s — patching from superbrain_enriched",
                    _missing_sector
                )
                _sb_df = _pd_eil.read_csv(_sb_csv2, low_memory=False)
                _avail = [c for c in _missing_sector if c in _sb_df.columns]
                if _avail and "ticker" in _sb_df.columns and "ticker" in _eil_df.columns:
                    _patch = _sb_df[["ticker"] + _avail].drop_duplicates("ticker")
                    _eil_df = _eil_df.merge(_patch, on="ticker", how="left")
                    _eil_df.to_csv(_eil_csv, index=False)
                    logger.info("✅ Sector columns patched into eil_enriched: %s", _avail)
            else:
                logger.info("✅ EIL sector column check: all %d sector fields present", len(_SECTOR_COLS))
    except Exception as _eil_sc_err:
        logger.warning("⚠️  EIL sector column guard failed (non-critical): %s", _eil_sc_err)

    return True


def _eil_post_actuarial_inject(run_id: str) -> None:
    """Called by evening_workflow and validate_workflow after EIL completes."""
    inject_actuarial_into_eil_csv(run_id)


def run_garch_layer(run_id: str) -> bool:
    """
    Phase 10a: Q-OMEGA Layer 3 — GARCH Forward Variance Batch.
    Runs garch_runner.py for all tickers in superbrain_enriched CSV.
    Non-critical — pipeline continues unaffected if GARCH errors.
    Output: data/output/runs/{run_id}/qomega/garch_forecasts_{run_id}.csv
    """
    logger.info("=" * 80)
    logger.info("PHASE 10a: Q-OMEGA LAYER 3 — GARCH FORWARD VARIANCE")
    logger.info("=" * 80)

    garch_script = cfg.BASE_DIR / "garch_runner.py"
    if not garch_script.exists():
        logger.warning("⏭️  GARCH runner skipped — garch_runner.py not deployed: %s", garch_script)
        return True

    sb_csv = cfg.RUNS_DIR / run_id / "superbrain" / f"superbrain_enriched_{run_id}.csv"
    if not sb_csv.exists():
        logger.warning("⚠️  GARCH skipped — superbrain_enriched CSV not found: %s", sb_csv)
        return True

    out_dir = cfg.RUNS_DIR / run_id / "qomega"
    out_dir.mkdir(parents=True, exist_ok=True)

    cmd = [sys.executable, str(garch_script), run_id,
           "--superbrain_csv", str(sb_csv),
           "--output_dir",     str(out_dir)]
    ok = _run("Q-OMEGA GARCH Runner", cmd, critical=False)
    if not ok:
        logger.warning("⚠️  GARCH Layer 3 failed — pipeline continues. Q-OMEGA mispricing will be skipped.")
    return True


def run_pre_options_forecast(run_id: str) -> str:
    """VOL-02 (ACK 21 Nov 2026): the price forecast, before Options Intelligence values a contract.

    The worklist is the run's Discovery candidates, the same file Options Intelligence reads, so no Options, SuperBrain
    or execution-layer file is needed. Evidence only: a failure is recorded and the Evening continues. The later
    Phase 10a still runs after the execution layer to add the 30-day IV comparison and deliver the columns; the result
    of this stage is copied to qomega/pre_options/ so what the valuer could see is not overwritten.

    Returns PUBLISHED or UNAVAILABLE. Never raises.
    """
    out_dir = cfg.RUNS_DIR / run_id / "qomega"
    kept = out_dir / "pre_options"
    forecasts = out_dir / f"garch_forecasts_{run_id}.csv"
    receipt = out_dir / f"garch_forecast_receipt_{run_id}.json"

    def record(state: str, reason: str = "", rows: int | None = None) -> str:
        try:
            kept.mkdir(parents=True, exist_ok=True)
            (kept / "status.json").write_text(json.dumps({
                "stage": "PRE_OPTIONS_FORECAST", "run_id": run_id, "state": state, "reason": str(reason)[:500],
                "forecast_rows": rows, "authority": "EVIDENCE_ONLY",
                "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            }, sort_keys=True, indent=2), encoding="utf-8")
        except Exception as _status_error:
            logger.error("Pre-Options forecast status could not be recorded: %s", _status_error)
        return state

    try:
        logger.info("=" * 80)
        logger.info("PHASE 8a-pre: PRICE FORECAST BEFORE OPTIONS INTELLIGENCE (VOL-02)")
        logger.info("=" * 80)
        garch_script = cfg.BASE_DIR / "garch_runner.py"
        worklist = _discovery_output_csv(run_id)
        if not garch_script.exists():
            raise FileNotFoundError(f"forecast runner not deployed: {garch_script}")
        if not worklist.exists():
            raise FileNotFoundError(f"Discovery worklist not found: {worklist}")
        out_dir.mkdir(parents=True, exist_ok=True)
        if forecasts.exists():
            forecasts.unlink()                 # a rerun must not pass off an earlier attempt as this one
        cmd = [sys.executable, str(garch_script), run_id,
               "--worklist_csv", str(worklist),
               "--output_dir", str(out_dir)]
        if not _run("Pre-Options price forecast", cmd, critical=False):
            raise RuntimeError("forecast runner returned a failure")
        if not forecasts.exists():
            raise RuntimeError("forecast runner finished without writing its forecast file")
        kept.mkdir(parents=True, exist_ok=True)
        shutil.copy2(forecasts, kept / forecasts.name)
        if receipt.exists():
            shutil.copy2(receipt, kept / receipt.name)
        with forecasts.open(encoding="utf-8-sig") as handle:
            rows = max(0, sum(1 for _ in handle) - 1)
        logger.info("Pre-Options price forecast: %d ticker rows available to the contract valuer", rows)
        return record("PUBLISHED", rows=rows)
    except Exception as _forecast_error:
        logger.error(
            "Pre-Options price forecast UNAVAILABLE for run %s (evidence only; Evening continues): %s",
            run_id, _forecast_error,
        )
        return record("UNAVAILABLE", reason=f"{type(_forecast_error).__name__}: {_forecast_error}")


def merge_garch_into_enriched(run_id: str) -> bool:
    """
    Phase 10b — FIX-05: Merge GARCH l3_ forecast fields into superbrain_enriched CSV.

    run_garch_layer() writes garch_forecasts_{run_id}.csv to the qomega/ directory
    and stops. Nothing downstream consumed those fields — EVEngineV2 therefore ran
    without GARCH forward vol or iv_tailwind_score for every signal in the run.

    This function joins on ticker (left join — signals without GARCH coverage keep
    their existing values) and overwrites superbrain_enriched in place.

    Fields merged (all l3_ prefixed):
        l3_forward_realised_vol     — GARCH forward vol estimate
        l3_vol_forecast_conf        — model confidence 0-1
        l3_expected_move_1_5d       — expected move pct, 1-5 day horizon
        l3_expected_move_6_10d      — expected move pct, 6-10 day horizon
        l3_expected_move_11_20d     — expected move pct, 11-20 day horizon
        l3_iv_tailwind_score        — IV tailwind/headwind score (-100 to +100)
        l3_jump_risk_flag           — True if jump risk detected
        l3_method                   — computation method (GARCH / FALLBACK)
        l3_error                    — error message if GARCH failed for this ticker

    After this runs, enrich_vanguard_inputs() in edge_detector.py will read
    l3_expected_move_6_10d as the expected_move_10d input to EVEngineV2, and
    l3_iv_tailwind_score feeds the vega adjustment layer.
    """
    import pandas as pd

    logger.info("=" * 80)
    logger.info("PHASE 10b: GARCH → SUPERBRAIN MERGE")
    logger.info("=" * 80)

    garch_path = cfg.RUNS_DIR / run_id / "qomega" / f"garch_forecasts_{run_id}.csv"
    sb_path    = cfg.RUNS_DIR / run_id / "superbrain" / f"superbrain_enriched_{run_id}.csv"

    if not garch_path.exists():
        logger.warning("⏭️  GARCH merge skipped — garch_forecasts CSV not found: %s", garch_path)
        return True
    if not sb_path.exists():
        logger.warning("⏭️  GARCH merge skipped — superbrain_enriched CSV not found: %s", sb_path)
        return True

    try:
        garch = pd.read_csv(garch_path)
        sb    = pd.read_csv(sb_path)

        from domain.volatility_budget import CANONICAL_VOL_BUDGET_FIELDS
        # Keep the canonical cumulative budget alongside the legacy l3_
        # increments; dropping it silently forced every consumer to fallback.
        l3_cols = [c for c in garch.columns if c.startswith("l3_")]
        if not l3_cols:
            logger.warning("⚠️  GARCH CSV has no l3_ columns — merge skipped")
            return True

        canonical_cols = [c for c in CANONICAL_VOL_BUDGET_FIELDS if c in garch.columns]
        forecast_cols = l3_cols + canonical_cols
        garch_slim = garch[["ticker"] + forecast_cols].copy()

        # Drop any l3_ columns already in superbrain (avoid _x/_y suffix collision)
        existing_l3 = [c for c in sb.columns if c.startswith("l3_") or c in CANONICAL_VOL_BUDGET_FIELDS]
        if existing_l3:
            sb = sb.drop(columns=existing_l3)

        merged = sb.merge(garch_slim, on="ticker", how="left")
        merged.to_csv(sb_path, index=False)

        n_matched = merged["l3_method"].notna().sum() if "l3_method" in merged.columns else "?"
        # Rows now exist for tickers without a forecast (explicit l3_forecast_state), so a
        # match is not a forecast: log both (tests/test_layer3_volatility_leftovers.py V6).
        n_forecast = (
            merged["l3_forward_realised_vol"].notna().sum()
            if "l3_forward_realised_vol" in merged.columns else "?"
        )
        logger.info(
            "✅  GARCH merge complete (superbrain): %d l3_ fields added | %s/%d tickers matched | %s with forecast",
            len(l3_cols), n_matched, len(merged), n_forecast
        )

        # ── EIL ENRICHED MERGE (Phase 10b-EIL) ───────────────────────────────
        # ev_engine_v2_fixed.py reads l3_iv_tailwind_score from eil_enriched to
        # compute iv_adjustment. Without this merge the field is missing and
        # iv_adjustment = 0.0 for all tickers — the fix is inert.
        # This is the downstream consequence of l3_ fields living only in
        # superbrain_enriched but EIL being the authoritative signal source.
        eil_path = cfg.RUNS_DIR / run_id / "superbrain" / f"eil_enriched_{run_id}.csv"
        if eil_path.exists():
            try:
                eil = pd.read_csv(eil_path)
                existing_l3_eil = [c for c in eil.columns if c.startswith("l3_") or c in CANONICAL_VOL_BUDGET_FIELDS]
                if existing_l3_eil:
                    eil = eil.drop(columns=existing_l3_eil)
                eil_merged = eil.merge(garch_slim, on="ticker", how="left")
                eil_merged.to_csv(eil_path, index=False)
                n_eil = eil_merged["l3_method"].notna().sum() if "l3_method" in eil_merged.columns else "?"
                logger.info(
                    "✅  GARCH merge complete (eil_enriched): %d l3_ fields added | %s/%d tickers",
                    len(l3_cols), n_eil, len(eil_merged)
                )
            except Exception as _eil_garch_err:
                logger.warning(
                    "⚠️  GARCH → eil_enriched merge failed (non-critical): %s", _eil_garch_err
                )
        else:
            logger.info(
                "⏭️  GARCH → eil_enriched skipped — eil_enriched CSV not yet written "
                "(EIL runs after this). l3_ fields will be absent from EIL for this run. "
                "Ensure Phase 10b runs AFTER Phase 9 (EIL) for full GARCH enrichment."
            )
        # DOI reads the Options boundary. Commute the same forecast evidence
        # there before DOI runs; this is a deterministic join, not a refetch.
        options_path = cfg.RUNS_DIR / run_id / "options" / f"options_intelligence_{run_id}.csv"
        if options_path.exists():
            options = pd.read_csv(options_path, low_memory=False)
            options = options.drop(
                columns=[c for c in options.columns if c.startswith("l3_") or c in CANONICAL_VOL_BUDGET_FIELDS],
                errors="ignore",
            )
            options_merged = options.merge(garch_slim, on="ticker", how="left")
            options_merged.to_csv(options_path, index=False)
            logger.info(
                "✅  GARCH merge complete (options DOI boundary): %d l3_ fields added",
                len(l3_cols),
            )

        execution_path = cfg.RUNS_DIR / run_id / "execution" / f"execution_v3_5_{run_id}.csv"
        if execution_path.exists():
            try:
                execution = pd.read_csv(execution_path)
                existing_l3_execution = [c for c in execution.columns if c.startswith("l3_") or c in CANONICAL_VOL_BUDGET_FIELDS]
                if existing_l3_execution:
                    execution = execution.drop(columns=existing_l3_execution)
                execution_merged = execution.merge(garch_slim, on="ticker", how="left")
                execution_merged.to_csv(execution_path, index=False)
                n_execution = (
                    execution_merged["l3_method"].notna().sum()
                    if "l3_method" in execution_merged.columns
                    else "?"
                )
                logger.info(
                    "✅  GARCH merge complete (execution): %d l3_ fields added | %s/%d tickers",
                    len(l3_cols), n_execution, len(execution_merged)
                )
            except Exception as _execution_garch_err:
                logger.warning(
                    "⚠️  GARCH → execution merge failed (non-critical): %s",
                    _execution_garch_err,
                )
        else:
            logger.info("⏭️  GARCH → execution skipped — execution CSV not yet written.")

        # ─────────────────────────────────────────────────────────────────────

        return True

    except Exception as e:
        logger.error("❌  GARCH merge failed: %s — superbrain_enriched unchanged", e)
        return True  # non-critical — pipeline continues


def run_catalyst_truth_layer(run_id: str, stage: str = "") -> bool:
    """
    Shadow catalyst lens for already-identified tickers.

    This does not authorize capital. It stamps catalyst truth, event convexity,
    cheap-convexity, and liquidity context into the artifacts that later UAT
    stages read.
    """
    logger.info("=" * 80)
    logger.info("CATALYST TRUTH ENGINE%s", f" ({stage})" if stage else "")
    logger.info("=" * 80)
    try:
        from catalyst_truth_engine import enrich_run

        summary = enrich_run(run_id=run_id, base_dir=cfg.BASE_DIR, patch_existing=True)
        patched = [
            item for item in summary.get("patch_results", [])
            if item.get("status") == "patched"
        ]
        logger.info(
            "Catalyst Truth complete%s: rows=%d detected=%d dated=%d inside_dte=%d "
            "event_convexity=%d manual=%d/%d patched=%d",
            f" ({stage})" if stage else "",
            summary.get("rows", 0),
            summary.get("catalyst_detected", 0),
            summary.get("dated_catalysts", 0),
            summary.get("inside_dte", 0),
            summary.get("event_convexity_watch", 0),
            summary.get("manual_with_dated_catalyst", 0),
            summary.get("manual_tickers", 0),
            len(patched),
        )
        if summary.get("manual_tickers", 0) and not summary.get("manual_with_dated_catalyst", 0):
            logger.warning(
                "Catalyst Truth: manual/new tickers were processed, but none have "
                "a dated catalyst packet. They remain advisory until confirmed."
            )
        return True
    except ImportError as exc:
        logger.warning("Catalyst Truth skipped: catalyst_truth_engine.py not available (%s)", exc)
        return True
    except Exception as exc:
        logger.warning("Catalyst Truth failed non-critically: %s", exc)
        return True


def run_market_context_read_only_diagnostics(run_id: str, data_mode: str = "EOD") -> bool:
    """
    P10/P11 read-only diagnostics.

    P10 emits market breadth context for the candidate slate.
    P11 emits an intraday regime watchdog message for LATEST mode.

    This layer is deliberately advisory only: it does not mutate candidates,
    rankings, EIL verdicts, sizing, or capital permission.
    """
    logger.info("=" * 80)
    logger.info("P10/P11 READ-ONLY MARKET CONTEXT DIAGNOSTICS")
    logger.info("=" * 80)
    try:
        from market_context_diagnostics import run_read_only_market_context_diagnostics

        result = run_read_only_market_context_diagnostics(
            run_id=run_id,
            base_dir=cfg.BASE_DIR,
            data_mode=data_mode,
        )
        summary = result.get("summary", {})
        logger.info("P10 Market Breadth: %s", summary.get("market_breadth_message", "No message"))
        logger.info("P11 Intraday Watch: %s", summary.get("intraday_watchdog_message", "No message"))
        logger.info(
            "P10/P11 diagnostics written under run diagnostics folder | advisory_only=%s | mutates_outputs=%s",
            summary.get("advisory_only", True),
            summary.get("mutates_pipeline_outputs", False),
        )
        return True
    except ImportError as exc:
        logger.warning("P10/P11 diagnostics skipped: market_context_diagnostics.py not available (%s)", exc)
        return True
    except Exception as exc:
        logger.warning("P10/P11 diagnostics failed non-critically: %s", exc)
        return True


# ============================================================ PHASE 10: PREMARKET INTEL

def run_premarket_intelligence() -> bool:
    """Run premarket intelligence — reads discovery outputs."""
    logger.info("=" * 80)
    logger.info("PHASE 10: PREMARKET INTELLIGENCE")
    logger.info("=" * 80)

    ultimate_files = list(cfg.OUTPUT_DIR.glob("early_positions_ultimate_*.csv"))
    v3_files = list(cfg.OUTPUT_DIR.glob("early_position_candidates_*.csv"))

    if not ultimate_files and not v3_files:
        logger.warning("⚠️  No signal files found — run evening workflow first\n")
        return False

    if ultimate_files:
        latest = sorted(ultimate_files)[-1]
        logger.info(f"📊 Using ULTIMATE files — latest: {latest.name}")
    else:
        latest = sorted(v3_files)[-1]
        logger.info(f"📊 Using v3 HYBRID files — latest: {latest.name}")

    if not cfg.PREMARKET_INTEL.exists():
        logger.warning("⏭️  Premarket intel script not found — skipping\n")
        return True

    return _run("Premarket Intelligence", [sys.executable, str(cfg.PREMARKET_INTEL), "--top", "20"], critical=False)


# ============================================================ PHASE 10: ARCHIVE + PRUNE + REPORT

# AVS-SD-MON-003 item G (20 Sep 2026): a run's archive copy must not be attempted with insufficient
# headroom. A 20% margin over the measured source size absorbs filesystem overhead and loose
# OUTPUT_DIR files without needing a second, separate size probe for them.
ARCHIVE_HEADROOM_MARGIN = 1.2


# ACK, 27 Sep 2026: the archive is a retention record of a run's decisions and evidence. The
# per-ticker package files (~85% of a run's bytes) are reproducible from the canonical stores and
# remain in the source run until individually proven dispensable, so they are
# neither measured nor copied. Known bulky diagnostics are archived losslessly.
ARCHIVE_EXCLUDED_DIRS = ("packages",)


def _dir_size_bytes(path: Path, *, exclude_dirs: tuple[str, ...] = ()) -> int:
    total = 0
    for f in path.rglob("*"):
        if f.is_file() and not any(part in exclude_dirs for part in f.relative_to(path).parts[:-1]):
            total += f.stat().st_size
    return total


def archive_outputs(run_id: str) -> bool:
    """Archive current run outputs (never deletes originals)."""
    logger.info("=" * 80)
    logger.info("PHASE 10: ARCHIVE")
    logger.info("=" * 80)

    current_run_dir = cfg.RUNS_DIR / run_id
    if not current_run_dir.exists():
        logger.error(f"❌ ARCHIVE ABORTED — run directory does not exist: {current_run_dir}\n")
        return False

    # Root cause (run 20260919_205844): Phase 10 failed mid-copytree with [WinError 112], leaving a
    # partially-populated archive directory. Check headroom before creating anything.
    required_bytes = int(_dir_size_bytes(current_run_dir, exclude_dirs=ARCHIVE_EXCLUDED_DIRS) * ARCHIVE_HEADROOM_MARGIN)
    # cfg.ARCHIVE_DIR itself may not exist yet on a first run; its parent always does (repo root).
    _, _, free_bytes = shutil.disk_usage(cfg.ARCHIVE_DIR.parent)
    if free_bytes < required_bytes:
        shortfall_gb = (required_bytes - free_bytes) / 1e9
        logger.error(
            f"❌ ARCHIVE ABORTED — insufficient disk headroom: need ~{required_bytes / 1e9:.2f}GB "
            f"(source {required_bytes / ARCHIVE_HEADROOM_MARGIN / 1e9:.2f}GB + "
            f"{int((ARCHIVE_HEADROOM_MARGIN - 1) * 100)}% margin), "
            f"have {free_bytes / 1e9:.2f}GB free — short by {shortfall_gb:.2f}GB. "
            f"No files written; run directory untouched.\n"
        )
        return False

    archive_session = cfg.ARCHIVE_DIR / run_id
    if archive_session.exists():
        # A rerun must not overwrite historical evidence already archived.
        import uuid as _archive_uuid
        archive_session = archive_session / "revisions" / ("snapshot_" + _archive_uuid.uuid4().hex)
    archive_session.mkdir(parents=True, exist_ok=True)

    copied = 0
    for f in cfg.OUTPUT_DIR.glob("*.*"):
        if f.is_file():
            shutil.copy2(f, archive_session / f.name)
            copied += 1

    dest_run = archive_session / "runs" / run_id
    def _archive_ignore(directory, names):
        ignored = set(shutil.ignore_patterns(*ARCHIVE_EXCLUDED_DIRS)(directory, names))
        if Path(directory) == current_run_dir / "diagnostics":
            ignored.add(f"outcome_learning_{run_id}.json")
        return ignored
    shutil.copytree(current_run_dir, dest_run, ignore=_archive_ignore)
    from scripts.artifact_retention import archive_diagnostic
    _diagnostic_relative = Path("diagnostics") / f"outcome_learning_{run_id}.json"
    _diagnostic_source = current_run_dir / _diagnostic_relative
    if _diagnostic_source.exists():
        try:
            archive_diagnostic(_diagnostic_source, dest_run / _diagnostic_relative, archive_session)
        except Exception as retention_error:
            logger.error("Archive diagnostic preservation failed; source retained: %s", retention_error)
            return False
    copied += sum(1 for _ in dest_run.rglob("*") if _.is_file())

    logger.info(f"✅ Archived {copied} files → {archive_session}\n")
    return True


def prune_old_runs() -> None:
    """Preserve source runs until individual artifact dependencies are proven.

    Age or a newer database is never proof that old decisions/evidence are
    dispensable. Archived bulk diagnostics are compacted by the shared policy.
    """
    from scripts.artifact_retention import compact_archives
    try:
        report = compact_archives(cfg.ARCHIVE_DIR)
        logger.info("Artifact retention: %d diagnostics compacted; source runs/evidence retained",
                    len(report["records"]))
    except Exception as retention_error:
        logger.error("Artifact retention stopped; uncertain files preserved: %s", retention_error)


def _run_id_date(name: str) -> Optional[date]:
    try:
        return datetime.strptime(name[:8], "%Y%m%d").date()
    except ValueError:
        return None


def prune_old_archives(run_id: str) -> None:
    """Compact recognised artifacts; never age-delete historical evidence."""
    current = _run_id_date(run_id)
    if current is None or not cfg.ARCHIVE_DIR.exists():
        logger.info(f"⏭️  Archive retention skipped (run date unreadable or no archive): {run_id}\n")
        return
    from scripts.artifact_retention import compact_archives
    try:
        report = compact_archives(cfg.ARCHIVE_DIR)
        logger.info("Artifact archive retention: %d compacted, no whole folders deleted", len(report["records"]))
    except Exception as retention_error:
        logger.error("Archive retention stopped; evidence retained: %s", retention_error)


def write_latest_json(discovery_run_id: str, workflow_run_id: str) -> None:
    """Write data/output/latest.json (points to canonical run_id)."""
    # AVS-PKG-002 P4: the run input manifest is the run's input record; the package index
    # is only the pre-P4 fallback.
    manifest_path = cfg.RUNS_DIR / discovery_run_id / "canonical_manifest.json"
    index_path = cfg.RUNS_DIR / discovery_run_id / "packages" / "index.json"
    if not manifest_path.exists() and not index_path.exists():
        logger.warning(
            f"latest.json NOT written: neither canonical_manifest.json nor packages/index.json "
            f"exists for run {discovery_run_id}. Expected: {manifest_path}"
        )
        return

    latest = {
        "run_id": discovery_run_id,
        "workflow_run_id": workflow_run_id,
        "written_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    target = cfg.OUTPUT_DIR / "latest.json"
    try:
        with open(target, "w", encoding="utf-8") as f:
            json.dump(latest, f, indent=2)
        logger.info(f"📌 latest.json updated → run_id: {discovery_run_id}")
    except Exception as e:
        logger.warning(f"⚠️  Could not write latest.json (non-fatal): {e}")


def generate_report(summary: dict, canonical_run_id: str, session_id: str) -> None:
    """Print final orchestration summary."""
    logger.info("=" * 80)
    logger.info("📊 ORCHESTRATION SUMMARY")
    logger.info("=" * 80)

    universe_size = summary.get("universe_size", 0)
    total_candidates = summary.get("total_candidates", 0)
    tier_0_early = summary.get("tier_0_early", 0)

    candidate_ratio_pct = (total_candidates / universe_size * 100) if universe_size > 0 else 0.0
    early_ratio_pct = (tier_0_early / universe_size * 100) if universe_size > 0 else 0.0

    logger.info(f"  Canonical Run ID: {canonical_run_id}  ← artefact folder + packages")
    logger.info(f"  Session ID      : {session_id}  ← orchestrator start (audit only)")
    logger.info(f"  Timestamp       : {summary.get('timestamp', 'N/A')}")
    logger.info(f"  Universe        : {universe_size} tickers")
    logger.info(f"  Scanned         : {summary.get('tickers_scanned', 0)} tickers\n")

    logger.info("  SIGNALS:")
    logger.info(f"    🎯 Tier 0 Early    : {tier_0_early}")
    logger.info(f"    🚨 Tier 1 Confirmed: {summary.get('tier_1_confirmed', 0)}")
    logger.info(f"    📊 Tier 2 Observe  : {summary.get('tier_2_observe', 0)}")
    logger.info(f"    👀 Tier 3 Watch    : {summary.get('tier_3_watch', 0)}")
    logger.info(f"    📈 TOTAL           : {total_candidates}\n")

    logger.info(f"  Candidate ratio : {candidate_ratio_pct:.1f}%")
    logger.info(f"  Early ratio     : {early_ratio_pct:.1f}%\n")

    vanguard_summary_path = cfg.RUNS_DIR / canonical_run_id / "vanguard" / "vanguard_run_summary.json"
    if vanguard_summary_path.exists():
        try:
            with open(vanguard_summary_path, "r", encoding="utf-8") as f:
                vs = json.load(f)
            pkgs_total = vs.get("packages_total", "?")
            passed = vs.get("passed", "?")
            rejected = vs.get("rejected", "?")
            pass_rate = f"{passed / pkgs_total * 100:.1f}%" if isinstance(pkgs_total, int) and pkgs_total > 0 else "?"
            logger.info("  VANGUARD:")
            logger.info(f"    📦 Packages processed: {pkgs_total}")
            logger.info(f"    ✅ Passed             : {passed}  ({pass_rate})")
            logger.info(f"    ❌ Rejected           : {rejected}")
            top_reasons = vs.get("reject_top_reasons", [])
            if top_reasons:
                logger.info("    Top reject reasons:")
                for code, n in top_reasons[:5]:
                    logger.info(f"      - {code}: {n}")
            logger.info("")
        except Exception as e:
            logger.warning(f"⚠️  Could not read vanguard_run_summary.json (non-fatal): {e}")
    else:
        logger.info("  VANGUARD: summary not found (check run folder)\n")

    # ── Horizon Routing Summary (v2.8) ──────────────────────────────────────────
    # Read horizon_summary_{run_id}.json written by Phase 1B router to give
    # the operator a clear picture of how signals were distributed across the
    # three trading horizons for this session.
    _hr_summary_path = cfg.RUNS_DIR / canonical_run_id / "horizon" / f"horizon_summary_{canonical_run_id}.json"
    if _hr_summary_path.exists():
        try:
            with open(_hr_summary_path, "r", encoding="utf-8") as _hrf:
                _hrs = json.load(_hrf)
            _hcounts = _hrs.get("horizon_counts", {})
            _hbiases = _hrs.get("horizon_biases", {})
            logger.info("  HORIZON ROUTING (Phase 1B — Macro Router):")
            logger.info(f"    Regime          : {_hrs.get('regime_state','?')}")
            logger.info(f"    Conviction      : {_hrs.get('macro_conviction',0):.2f}  |  Momentum: {_hrs.get('macro_momentum_score',0):.2f}")
            for _hk in ("1_5d", "6_10d", "11_20d", "blocked"):
                _hb_info = _hbiases.get(_hk, {})
                _hb_dir  = _hb_info.get("direction", "?")
                _hb_prob = _hb_info.get("bullish_prob_pct", 0)
                _hb_act  = _hb_info.get("action", "?")
                _hb_size = _hb_info.get("size_multiplier", 0)
                _hb_cnt  = _hcounts.get(_hk, 0)
                if _hk != "blocked":
                    logger.info(
                        f"    {_hk:8s}        : {_hb_cnt:4d} signals | {_hb_prob:.1f}% {_hb_dir} | "
                        f"{_hb_act} | size={_hb_size:.2f}x"
                    )
                else:
                    logger.info(f"    blocked         : {_hb_cnt:4d} signals (sector AVOID / LLR / VIX gate)")
            logger.info("")
        except Exception as _hr_err:
            logger.debug(f"Could not read horizon summary (non-fatal): {_hr_err}")
    else:
        logger.info("  HORIZON ROUTING: summary not found (Phase 1B may not have run)\n")

    # ── Monetisation Policy summary (from SuperBrain JSON) ────────────────────
    sb_summary_dir = cfg.RUNS_DIR / canonical_run_id / "superbrain"
    sb_json_candidates = sorted(sb_summary_dir.glob("superbrain_summary_*.json"),
                                 key=lambda p: p.stat().st_mtime, reverse=True) if sb_summary_dir.exists() else []
    if sb_json_candidates:
        try:
            with open(sb_json_candidates[0], "r", encoding="utf-8") as f:
                sb_sum = json.load(f)
            mp = sb_sum.get("monetisation_policy", {})
            if mp:
                logger.info("  MONETISATION POLICY (advisory Phase 1):")
                logger.info(f"    Engine available : {mp.get('engine_available', False)}")
                logger.info(f"    GO               : {mp.get('go_count', 0)}")
                logger.info(f"    GO_SMALL         : {mp.get('go_small_count', 0)}")
                logger.info(f"    GO_LATE          : {mp.get('go_late_count', 0)}")
                logger.info(f"    WAIT             : {mp.get('wait_count', 0)}")
                logger.info(f"    BLOCK_*          : {mp.get('block_count', 0)}")
                logger.info(f"    Avg final size   : {mp.get('avg_final_size', 0):.1%}")
                logger.info(f"    ⚠️  15-min delay: All quote data delayed — verify on Tastytrade before entry")
                logger.info("")
            fv = sb_sum.get("final_verdicts", {})
            if fv:
                logger.info("  SUPERBRAIN VERDICTS:")
                logger.info(f"    EXECUTE          : {fv.get('EXECUTE', 0)}")
                logger.info(f"    EXECUTE_WITH_RISK: {fv.get('EXECUTE_WITH_RISK', 0)}")
                logger.info(f"    ARMED            : {fv.get('ARMED', 0)}")
                logger.info(f"    STAND_DOWN       : {fv.get('STAND_DOWN', 0)}")
                logger.info(f"    DATA_FAILURE     : {fv.get('DATA_FAILURE', 0)}")
                logger.info("")
        except Exception as e:
            logger.warning(f"⚠️  Could not read superbrain summary (non-fatal): {e}")


# ============================================================ PHASE 9C =======

def run_phase_9c(cfg: OrchestratorConfig, run_id: str) -> dict:
    """
    Phase 9C: Trade Book Builder — converts enhanced_{run_id}.csv into
    final_trades_{run_id}.csv and trade_book_summary_{run_id}.json.

    This is THE MISSING PIECE: enhancement_integration.py (Phase 9B) writes
    a fully scored and sized enhanced CSV — pse_final_size, kelly_dollar_risk_adj,
    conv_score, eil_v3_verdict etc. all populated — but nothing reads that file
    and commits to a ranked trade list. Phase 9C closes that gap.

    Input:  data/output/runs/{run_id}/superbrain/enhanced_{run_id}.csv
    Output: data/output/runs/{run_id}/trades/final_trades_{run_id}.csv
            data/output/runs/{run_id}/trades/trade_book_summary_{run_id}.json

    Non-critical: pipeline continues unaffected if this fails.
    """
    try:
        from trade_book_builder import build_and_write
    except ImportError as e:
        logger.warning("⚠️  Phase 9C: trade_book_builder not found — phase skipped. Error: %s", e)
        return {"trade_count": 0, "status": "SKIPPED_NO_MODULE"}

    sb_dir       = cfg.RUNS_DIR / run_id / "superbrain"
    enhanced_csv = sb_dir / f"enhanced_{run_id}.csv"

    if not enhanced_csv.exists():
        logger.warning("⚠️  Phase 9C: enhanced CSV not found at %s — phase skipped", enhanced_csv)
        return {"trade_count": 0, "status": "SKIPPED_NO_INPUT"}

    trades_dir = cfg.RUNS_DIR / run_id / "trades"

    logger.info("=" * 70)
    logger.info("PHASE 9C: TRADE BOOK BUILDER")
    logger.info("=" * 70)

    result = build_and_write(
        enhanced_csv  = enhanced_csv,
        output_dir    = trades_dir,
        run_id        = run_id,
        account_size  = cfg.ACCOUNT_SIZE,
        max_positions = cfg.MAX_POSITIONS,
        max_probe_pos = cfg.MAX_PROBE_POS,
    )

    trade_count      = result.get("trade_count", 0)
    deployment_pct   = result.get("total_deployment_pct", 0.0)
    output_csv       = result.get("output_csv", "unknown")

    if trade_count > 0:
        logger.info(
            "🎯 Phase 9C complete — %d trades | %.2f%% capital deployed | %s",
            trade_count, deployment_pct, output_csv,
        )
    else:
        logger.warning(
            "⚠️  Phase 9C — 0 trades selected. "
            "Check enhanced CSV for pse_final_size > 0, kelly_verdict != NO_TRADE, "
            "conv_trade_gate == PASS. Status: %s",
            result.get("status", "?"),
        )

    return result


# ============================================================ WORKFLOWS ======

def _record_dynamic_thesis_receipt(run_plan: "RunPlan") -> Path:
    """Validate legacy-stage artefacts and publish one immutable DDD receipt."""
    from orchestrator.dynamic_thesis import (
        ThesisStageResult,
        record_completed_thesis,
    )

    run_id = str(run_plan.pipeline_run_id)
    run_dir = cfg.RUNS_DIR / run_id
    paths = {
        "discovery": cfg.OUTPUT_DIR / f"discovery_summary_ultimate_{run_id}.json",
        "profile": run_dir / "market_profile" / f"completed_profile_summary_{run_id}.json",
        "vanguard": run_dir / "vanguard" / "vanguard_run_summary.json",
        "options": run_dir / "options" / f"options_intelligence_summary_{run_id}.json",
        "publish": run_dir / "intelligence_lab" / f"final_opportunity_book_{run_id}.json",
    }
    missing = [str(path) for path in paths.values() if not path.exists()]
    if missing:
        raise RuntimeError("dynamic thesis receipt missing artefacts: " + ",".join(missing))

    payloads = {
        name: json.loads(path.read_text(encoding="utf-8-sig"))
        for name, path in paths.items()
    }
    identities = {
        str(payloads["discovery"].get("timestamp") or ""),
        str(payloads["profile"].get("run_id") or ""),
        str(payloads["vanguard"].get("run_id") or ""),
        str(payloads["options"].get("run_id") or ""),
        str(payloads["publish"].get("run_id") or ""),
    }
    if identities != {run_id}:
        raise RuntimeError(f"dynamic thesis artefact run identities disagree: {sorted(identities)}")
    if str(payloads["profile"].get("session_date") or "") != str(run_plan.last_completed_session):
        raise RuntimeError("completed profile session does not match the run plan")
    if not payloads["profile"].get("reconciled") or payloads["profile"].get("systemic_failure"):
        raise RuntimeError("completed market profile stage is not healthy")

    discovery_input = int(payloads["discovery"].get("universe_size") or 0)
    discovery_output = int(payloads["discovery"].get("total_candidates") or 0)
    discovery_errors = int(payloads["discovery"].get("lifecycle_errors") or 0)
    discovery_excluded = discovery_input - discovery_output - discovery_errors

    profile_input = int(payloads["profile"].get("input_count") or 0)
    profile_output = int(payloads["profile"].get("completed") or 0)
    profile_excluded = int(payloads["profile"].get("excluded") or 0)
    profile_deferred = int(payloads["profile"].get("deferred") or 0)
    profile_exceptions = int(payloads["profile"].get("hard_exception_count") or 0)

    vanguard_input = int(payloads["vanguard"].get("packages_total") or 0)
    vanguard_output = int(payloads["vanguard"].get("passed") or 0)
    vanguard_excluded = int(payloads["vanguard"].get("rejected") or 0)

    options_input = int(payloads["options"].get("signals_scoped") or 0)
    options_output = int(payloads["options"].get("signals_processed") or 0)
    final_output = int(payloads["publish"].get("candidate_count") or 0)
    if final_output > options_output:
        raise RuntimeError("published thesis population exceeds Options population")

    stage_results = {
        "DISCOVERY": ThesisStageResult(
            stage="DISCOVERY", status="COMPLETED", input_count=discovery_input,
            output_count=discovery_output, excluded_count=discovery_excluded,
            exception_count=discovery_errors, artifact_paths=(str(paths["discovery"]),),
        ),
        "COMPLETED_MARKET_PROFILE": ThesisStageResult(
            stage="COMPLETED_MARKET_PROFILE", status="COMPLETED", input_count=profile_input,
            output_count=profile_output, excluded_count=profile_excluded,
            deferred_count=profile_deferred,
            exception_count=profile_exceptions, artifact_paths=(str(paths["profile"]),),
        ),
        "VANGUARD": ThesisStageResult(
            stage="VANGUARD", status="COMPLETED", input_count=vanguard_input,
            output_count=vanguard_output, excluded_count=vanguard_excluded,
            artifact_paths=(str(paths["vanguard"]),),
        ),
        "OPTIONS": ThesisStageResult(
            stage="OPTIONS", status="COMPLETED", input_count=options_input,
            output_count=options_output, excluded_count=options_input - options_output,
            artifact_paths=(str(paths["options"]),),
        ),
        "PUBLISH_THESIS": ThesisStageResult(
            stage="PUBLISH_THESIS", status="COMPLETED", input_count=options_output,
            output_count=final_output, excluded_count=options_output - final_output,
            artifact_paths=(str(paths["publish"]),),
        ),
    }
    receipt = record_completed_thesis(
        run_plan,
        stage_results=stage_results,
        receipt_root=cfg.RUNS_DIR,
    )
    receipt_path = run_dir / f"completed_thesis_receipt_{run_plan.invocation_id}.json"
    logger.info("DDD completed-thesis receipt: %s hash=%s", receipt_path, receipt.receipt_hash)
    return receipt_path


ACTUARIAL_PRE_EIL_MIN_FILL_RATE = 0.80   # soft gate: below this the run is labelled ACTUARIAL_DEGRADED, never aborted

# Columns EIL ev_engine_v2 ev_inputs_from_row() reads directly. MUST use these exact names —
# ev_inputs_from_row() tries win_rate_10d first (no scaling), then layer2__win_rate_10d (/100).
_SUPERBRAIN_ACTUARIAL_COLUMNS: list[tuple[str, str]] = [
    ("win_rate_5d",        "win_rate_5d"),
    ("win_rate_10d",       "win_rate_10d"),
    ("win_rate_20d",       "win_rate_20d"),
    ("expected_move_5d",   "expected_move_5d"),
    ("expected_move_10d",  "expected_move_10d"),
    ("expected_move_20d",  "expected_move_20d"),
    ("efficiency_10d",     "efficiency_10d"),
    ("penalty_multiplier", "penalty_multiplier"),
    # Prefixed aliases for audit trail
    ("actuarial_win_rate_10d",      "win_rate_10d"),
    ("actuarial_expected_move_10d", "expected_move_10d"),
    ("actuarial_efficiency_10d",    "efficiency_10d"),
    ("actuarial_penalty",           "penalty_multiplier"),
    ("actuarial_enriched_by",       "enriched_by"),
    # V2 Signal Intelligence (Sprint 3)
    ("actuarial_signal_type",           "signal_type"),
    ("actuarial_momentum_tier",         "momentum_tier"),
    ("actuarial_forward_momentum_conf", "forward_momentum_confidence"),
    ("actuarial_phase_v2",              "phase_v2"),
    ("actuarial_momentum_bucket",       "momentum_bucket"),
    # 9-dim match dimensions (2026-05-20)
    ("actuarial_wyckoff_phase_bucket",  "wyckoff_phase_bucket"),
    ("actuarial_trend_maturity",        "trend_maturity"),
    ("actuarial_iv_regime",             "iv_regime"),
    ("actuarial_crabel_state",          "crabel_state"),
    ("actuarial_horizon_bucket",        "horizon_bucket"),
    ("actuarial_volume_bucket",         "volume_bucket"),
]
_SUPERBRAIN_ACTUARIAL_TEXT_COLUMNS = {
    "actuarial_enriched_by", "actuarial_signal_type", "actuarial_momentum_tier", "actuarial_phase_v2",
    "actuarial_momentum_bucket", "layer2__sample_confidence_bucket", "layer2__preferred_horizon",
    "layer2__state_match_method", "layer2__state_match_stage", "layer2__state_match_dimensions",
    "layer2__state_match_quality",
}


def inject_actuarial_into_superbrain_pre_eil(run_id: str) -> dict:
    """Stamp the run's actuarial facts into superbrain_enriched BEFORE the EIL subprocess scores it.

    ROOT CAUSE (v3.3): EIL reads superbrain_enriched; the post-hoc patch into eil_enriched arrives after
    EIL has already scored with hit_rate=0.0. P4b (AVS-PKG-002, 28 Sep 2026): the facts come from the
    actuarial enrichment ledger first and from package files only as a fallback, so a package-free
    Evening is stamped exactly as a packaged one was.

    Never raises. Returns a typed summary: source LEDGER | PACKAGES | NONE, patched, total_rows,
    fill_rate, loaded_before_eil (fill_rate at or above ACTUARIAL_PRE_EIL_MIN_FILL_RATE) and reason.
    """
    result: dict = {"run_id": run_id, "source": "NONE", "patched": 0, "total_rows": 0,
                    "fill_rate": 0.0, "loaded_before_eil": False, "reason": ""}
    try:
        import pandas as pd
        from contracts.enrichment_ledger import load_actuarial_map, read_enrichment_ledger

        run_dir = cfg.RUNS_DIR / str(run_id)
        sb_path = run_dir / "superbrain" / f"superbrain_enriched_{run_id}.csv"
        if not sb_path.exists():
            result["reason"] = "SUPERBRAIN_MISSING"
            logger.warning("⚠️  FIX-ACTUARIAL-SEQ: superbrain_enriched missing — skipping pre-EIL injection. "
                           "EIL proceeds without actuarial edge.")
            return result

        act_map = load_actuarial_map(run_dir)
        ledger_present = read_enrichment_ledger(run_dir, "actuarial")["status"] == "PRESENT"
        if not act_map:
            result["reason"] = "NO_ACTUARIAL_FACTS"
            logger.warning("⚠️  FIX-ACTUARIAL-SEQ: no enriched actuarial facts (ledger=%s, packages fallback empty) — "
                           "Phase 8.5 may not have run or produced 0 matches. EIL will score with zero actuarial edge.",
                           "PRESENT" if ledger_present else "ABSENT")
            return result
        result["source"] = "LEDGER" if ledger_present else "PACKAGES"

        columns = _SUPERBRAIN_ACTUARIAL_COLUMNS + [(field, field) for field in PHASE2_LAYER2_FIELDS]
        df = pd.read_csv(sb_path)
        df["ticker_upper"] = df["ticker"].astype(str).str.strip().str.upper()
        for col, _ in columns:
            if col not in df.columns:
                df[col] = None
        for text_col in _SUPERBRAIN_ACTUARIAL_TEXT_COLUMNS:
            if text_col in df.columns:
                df[text_col] = df[text_col].astype(object)

        patched = 0
        for idx, row in df.iterrows():
            ticker = row.get("ticker_upper", "")
            if ticker not in act_map:
                continue
            act = act_map[ticker]
            baton = act.get("phase2_baton")
            if isinstance(baton, dict):
                act = {**baton, **act}
            for col, key in columns:
                value = act.get(key)
                if value is None:
                    continue
                try:
                    dtype = df[col].dtype
                    if dtype == "float64":
                        df.at[idx, col] = float(value)
                    elif dtype == "int64":
                        df.at[idx, col] = int(value)
                    elif dtype == "bool":
                        df.at[idx, col] = str(value).strip().lower() in {"1", "true", "yes", "y"}
                    else:
                        df.at[idx, col] = str(value)
                except (ValueError, TypeError):
                    df[col] = df[col].astype(object)
                    df.at[idx, col] = str(value)
            patched += 1

        df["actuarial_injected_ts"] = datetime.now(timezone.utc).isoformat()
        df["actuarial_loaded_pre_eil"] = True
        df = df.drop(columns=["ticker_upper"], errors="ignore")
        df.to_csv(sb_path, index=False)

        total = int(len(df))
        filled = int(df["actuarial_win_rate_10d"].notna().sum()) if "actuarial_win_rate_10d" in df.columns else 0
        fill_rate = round(filled / total, 4) if total > 0 else 0.0
        result.update(patched=patched, total_rows=total, fill_rate=fill_rate)
        logger.info("✅ FIX-ACTUARIAL-SEQ: %d rows patched into superbrain_enriched BEFORE EIL from %s | "
                    "fill_rate=%.1f%% (%d/%d)", patched, result["source"], fill_rate * 100, filled, total)

        # SOFT GATE: never raise (that would kill the Evening); the manifest inherits DEGRADED instead.
        if fill_rate < ACTUARIAL_PRE_EIL_MIN_FILL_RATE:
            result["reason"] = "FILL_RATE_BELOW_GATE"
            logger.critical(
                "⛔ ACTUARIAL GATE: fill_rate=%.1f%% below %.0f%% threshold. EIL will score with partial actuarial "
                "edge. Candidate manifest will be marked ACTUARIAL_DEGRADED. Check: (1) actuarial_cache_builder.py "
                "run after backfill, (2) 9-dim cache has correct STATE_COLS, (3) SIDEWAYS_RANGING added to "
                "actuarial_database.parquet.", fill_rate * 100, ACTUARIAL_PRE_EIL_MIN_FILL_RATE * 100)
        else:
            result["loaded_before_eil"] = True
    except Exception as seq_err:      # noqa: BLE001 - recorded, never raised
        result["reason"] = f"FAILED: {type(seq_err).__name__}: {seq_err}"
        logger.warning("⚠️  FIX-ACTUARIAL-SEQ: pre-EIL injection failed — pipeline continues. Error: %s", seq_err)
    return result


def _record_advisory_failure(run_id: str, stage: str, state: str, error: object) -> None:
    """Write why an advisory packet is missing. Recording must never end the Evening either."""
    try:
        from contracts import descriptive_forecast_packet as _c5
        _c5.record_advisory_publication(
            cfg.RUNS_DIR / run_id, stage, state, reason=str(error),
            recorded_at_utc=datetime.now(timezone.utc).isoformat(),
        )
    except Exception as _record_error:
        logger.error("Advisory status for %s could not be recorded: %s", stage, _record_error)


def _clear_advisory_failure(run_id: str, stage: str) -> None:
    try:
        from contracts import descriptive_forecast_packet as _c5
        _c5.clear_advisory_publication(cfg.RUNS_DIR / run_id, stage)
    except Exception as _clear_error:
        logger.warning("Advisory status for %s could not be cleared: %s", stage, _clear_error)


def _publish_pre_option_forecast_packet(run_id: str) -> str:
    """Freeze the option-neutral ticker description (C5) before any chain is read.

    Descriptive evidence only: no C4 probability, no C8 value, no authority. When it
    cannot be published the reason is recorded and the Evening continues without it
    (ACK 21 Nov 2026; TEV-001 P0(a)). Returns PUBLISHED or UNAVAILABLE.
    """
    stage = "C5_DESCRIPTIVE_FORECAST"
    # This is the governed pre-option point, so an earlier failure record for the
    # same run does not block a fresh attempt here.
    _clear_advisory_failure(run_id, stage)
    try:
        from contracts import descriptive_forecast_packet as _c5
        _forecast_root = cfg.RUNS_DIR / run_id
        if not (_forecast_root / "vanguard" / "vanguard_run_summary.json").is_file():
            raise RuntimeError("Vanguard terminal summary missing before forecast publication")
        _forecast_packet = _c5.load_or_publish_descriptive_packet(_forecast_root)
        logger.info(
            "Frozen pre-option ticker description: rows=%d Vanguard present=%d rejected=%d",
            _forecast_packet["row_count"],
            _forecast_packet["vanguard_present_count"],
            _forecast_packet["vanguard_rejected_count"],
        )
        return "PUBLISHED"
    except Exception as _forecast_error:
        logger.error(
            "Pre-option ticker description UNAVAILABLE for run %s (advisory; Evening continues): %s",
            run_id, _forecast_error,
        )
        _record_advisory_failure(run_id, stage, "UNAVAILABLE", _forecast_error)
        return "UNAVAILABLE"


def _publish_option_expression_packets(run_id: str) -> dict[str, str]:
    """Publish the option candidate set (C6) and its valuation disposition (C8).

    Both are advisory with no capital authority. A failure is recorded and the Evening
    continues; C8 is not attempted without its C6 input (ACK 21 Nov 2026; TEV-001 P0(a)).
    """
    c6_stage, c8_stage = "C6_EXPRESSION_CANDIDATES", "C8_EXPRESSION_VALUATION"
    states = {c6_stage: "UNAVAILABLE", c8_stage: "NOT_ATTEMPTED"}
    _clear_advisory_failure(run_id, c6_stage)
    _clear_advisory_failure(run_id, c8_stage)
    try:
        from contracts import expression_candidate_packet as _c6
        _c6_packet = _c6.publish_expression_candidates(
            cfg.RUNS_DIR / run_id,
            registry_path=cfg.BASE_DIR / "data" / "canonical" / "control_plane.sqlite",
        )
        logger.info("C6 advisory candidate set: %d ticker rows; no C8 valuation authority", _c6_packet["row_count"])
        states[c6_stage] = "PUBLISHED"
    except Exception as _c6_error:
        logger.error(
            "C6 candidate set UNAVAILABLE for run %s (advisory; Evening continues): %s", run_id, _c6_error,
        )
        _record_advisory_failure(run_id, c6_stage, "UNAVAILABLE", _c6_error)
        _record_advisory_failure(run_id, c8_stage, "NOT_ATTEMPTED", "C6 candidate set unavailable")
        return states
    try:
        from contracts import expression_valuation_packet as _c8
        _c8_packet = _c8.publish_expression_valuations(
            cfg.RUNS_DIR / run_id,
            price_database_path=cfg.BASE_DIR / "data" / "canonical" / "historical_prices.sqlite",
        )
        logger.info(
            "C8 disposition: rows=%d qualified_EV=%d research_EV=%d (no capital authority)",
            _c8_packet["row_count"], _c8_packet["numeric_valuation_count"],
            _c8_packet["research_ev_count"],
        )
        states[c8_stage] = "PUBLISHED"
    except Exception as _c8_error:
        logger.error(
            "C8 valuation disposition UNAVAILABLE for run %s (advisory; Evening continues): %s", run_id, _c8_error,
        )
        _record_advisory_failure(run_id, c8_stage, "UNAVAILABLE", _c8_error)
        states[c8_stage] = "UNAVAILABLE"
    return states


def evening_workflow(
    run_id: Optional[str] = None,
    min_universe: int = 1000,
    target_universe: int = 6500,
    universe_gate_mode: str = "AUTO",
    force: bool = False,
    universe_override: Optional[Path] = None,
    data_mode: str = "AUTO",
    as_of_utc: datetime | None = None,
    evidence_session_date: str | None = None,
    run_plan: Optional["RunPlan"] = None,
    live_proving: bool = False,
    code_identity: dict[str, str] | None = None,
) -> bool:
    """
    Evening workflow: preflight → discovery → validate → vanguard → post-process → archive.

    Session Authority controls how bar data is sourced:
      AUTO/EOD — use the last completed XNYS session, at any invocation time.
      LATEST   — append explicitly-labelled current-session evidence for review.
                 It never acquires completed-session thesis authority.
    """
    from orchestrator.production_eligibility import warn_production_eligibility
    _launch_code_identity = code_identity if code_identity is not None else _git_baseline_identity()
    warn_production_eligibility(
        _launch_code_identity,
        operator_mode=(getattr(run_plan, "operator_mode", None) or
                       ("LIVE_PROVING" if live_proving else "FORCE" if force else "STANDARD")),
        run_kind=os.getenv("AVSHUNTER_RUN_KIND", "PRODUCTION"),
        action=getattr(run_plan, "resolved_action", "BUILD_THESIS"),
    )
    session_id = run_id or datetime.now().strftime("%Y%m%d_%H%M%S")
    from orchestrator.session_authority_adapter import (
        resolve_pipeline_session_authority,
    )

    try:
        _session_authority = resolve_pipeline_session_authority(
            requested_mode=data_mode,
            as_of_utc=as_of_utc,
        )
    except (TypeError, ValueError) as authority_error:
        logger.error("SESSION_AUTHORITY_REJECTED: %s", authority_error)
        return False
    if (
        evidence_session_date
        and evidence_session_date != _session_authority.provider_query_end.isoformat()
    ):
        logger.error(
            "SESSION_AUTHORITY_CONFLICT: planned=%s resolved=%s",
            evidence_session_date,
            _session_authority.provider_query_end.isoformat(),
        )
        return False
    _evidence_session_date = _session_authority.provider_query_end.isoformat()
    _data_mode = _session_authority.legacy_data_mode
    logger.info(
        "SESSION AUTHORITY: requested=%s resolved=%s state=%s "
        "evidence_session=%s provider_end=%s authority=%s reason=%s",
        _session_authority.requested_mode.value,
        _session_authority.resolved_mode.value,
        _session_authority.evidence_state.value,
        _session_authority.evidence_session.isoformat(),
        _evidence_session_date,
        _session_authority.authority_ceiling.value,
        _session_authority.reason_code,
    )
    if force:
        logger.warning("--force is deprecated; Session Authority still enforces evidence boundaries")

    logger.info("\n" + "=" * 80)
    logger.info("🌆  EVENING WORKFLOW — DISCOVERY & VANGUARD")
    logger.info(f"    Session ID : {session_id}  (orchestrator start — logging only)")
    logger.info("=" * 80 + "\n")

    # A present but incoherent macro publication is not the same as an absent
    # optional advisory. Catch it before GEX acquisition or Discovery spend.
    if cfg.MACRO_FILE.is_file():
        _macro_ready, _macro_reason, _ = check_macro_json(
            allowed_superseded_input_keys=(
                "gex_proxy_csv", "gex_by_strike_csv", "gex_manifest_json"
            ),
        )
        if not _macro_ready:
            logger.error("MACRO_PUBLICATION_PREFLIGHT_FAILED: %s", _macro_reason)
            return False

    # DATA-PROJECTION-001: refresh the two market-reference option chains and
    # derive exact-session GEX before the advisory macro packet is loaded.  A
    # GEX failure cannot remove a ticker or change direction; the deterministic
    # overlay clears any prior-session numeric value and records UNAVAILABLE.
    _gex_refresh = None
    _gex_runtime_path = None
    if _session_authority.evidence_state.value == "COMPLETED_SESSION":
        try:
            from orchestrator.completed_session_gex import (
                synchronise_completed_session_gex,
            )

            _gex_refresh = synchronise_completed_session_gex(
                repository_root=cfg.BASE_DIR,
                run_id=session_id,
                session_date=date.fromisoformat(_evidence_session_date),
                base_macro_path=cfg.MACRO_FILE,
            )
            _gex_runtime_path = Path(_gex_refresh["runtime_macro_path"])
            _gex_artifact = (
                cfg.RUNS_DIR / session_id / "macro" /
                f"completed_session_gex_refresh_{session_id}.json"
            )
            _gex_artifact.parent.mkdir(parents=True, exist_ok=True)
            write_json(_gex_artifact, _gex_refresh)
            if _gex_refresh.get("status") == "COMPLETE":
                logger.info(
                    "✅ Completed-session GEX synchronised: session=%s action=%s datasets=%d",
                    _gex_refresh.get("session_date"),
                    _gex_refresh.get("publication_action"),
                    len(_gex_refresh.get("gex_dataset_ids") or ()),
                )
            else:
                logger.warning(
                    "⚠️ Completed-session GEX unavailable (advisory only): %s",
                    _gex_refresh.get("error"),
                )
        except Exception as _gex_refresh_error:
            logger.warning(
                "⚠️ Completed-session GEX refresh failed before advisory macro load: %s",
                _gex_refresh_error,
            )

    # ── PHASE 0: Universe Scanner Consumer ───────────────────────────────────
    _scanner = merge_scanner_inputs(load_scanner_manifest(), load_manual_ticker_upload())
    _augmented_universe_path = build_augmented_universe(_scanner, session_id)
    try:
        # UAT-AUDIT: capture the raw Phase 0 scanner/catalyst/manual intake state
        # before discovery or downstream scoring can hide a root cause.
        (cfg.RUNS_DIR / session_id).mkdir(parents=True, exist_ok=True)
        write_scanner_context(_scanner, session_id)
    except Exception as _phase0_ctx_err:
        logger.warning("Phase 0 audit context write failed: %s", _phase0_ctx_err)
    run_dropoff_audit_checkpoint(session_id, "phase0_intake")
    # ─────────────────────────────────────────────────────────────────────────

    _allowed_gex_supersession = tuple(
        _gex_refresh.get("lineage_superseded_keys") or ()
    ) if _gex_refresh and _gex_refresh.get("status") == "COMPLETE" else ()
    preflight_ok, macro_path = run_preflight_checks(
        min_universe=min_universe,
        target_universe=target_universe,
        universe_gate_mode=universe_gate_mode,
        allowed_superseded_macro_keys=_allowed_gex_supersession,
    )
    if not preflight_ok:
        return False
    if cfg.MACRO_FILE.is_file() and macro_path is None:
        logger.error(
            "MACRO_PUBLICATION_CHANGED_DURING_PREFLIGHT: present macro was "
            "rejected; refusing a silent fallback after GEX acquisition"
        )
        return False
    if macro_path is not None and _gex_runtime_path is not None and _gex_runtime_path.is_file():
        macro_path = _gex_runtime_path
    elif macro_path is not None:
        try:
            macro_path = _run_scoped_macro_copy(session_id, macro_path)
        except (OSError, RuntimeError) as copy_error:
            logger.error("RUN_SCOPED_MACRO_FAILED: %s", copy_error)
            return False
    macro_path = _ensure_runtime_macro_path(session_id, macro_path)

    # ── SECTOR BIAS MAP — built once, passed to all downstream modules ────────
    # v1.1: load sector_rotation block from macro JSON into memory so all
    # modules (superbrain, options intelligence, EIL, FDE, monetisation policy)
    # can call classify_sector_alignment() without re-reading the macro file.
    global _sector_bias_map, _macro_conviction, _macro_quant_packet, _macro_regime_state
    _sector_bias_map   = {}
    _macro_conviction  = 0.60
    _macro_quant_packet = {}
    _macro_regime_state = ""
    try:
        with open(macro_path, "r", encoding="utf-8") as _mf:
            _macro_raw = json.load(_mf)
        _macro_quant_packet = build_macro_quant_packet(_macro_raw, macro_path)
        logger.info(
            "✅ Macro quant packet loaded: regime=%s freshness=%s quality=%s",
            _macro_quant_packet.get("macro_regime_label", "UNKNOWN"),
            _macro_quant_packet.get("macro_freshness_status", "UNKNOWN"),
            _macro_quant_packet.get("macro_data_quality", "UNKNOWN"),
        )
        # Inline import — sector_alignment.py may live in scripts/
        import importlib.util as _ilu
        _sa_path = cfg.SECTOR_ALIGNMENT_UTIL
        if _sa_path.exists():
            _sa_spec = _ilu.spec_from_file_location("sector_alignment", str(_sa_path))
            _sa_mod  = _ilu.module_from_spec(_sa_spec)
            _sa_spec.loader.exec_module(_sa_mod)
            _sector_bias_map   = _sa_mod.load_sector_bias_map(_macro_raw)
            _macro_conviction  = _sa_mod.load_macro_conviction(_macro_raw)
            _macro_regime_state = str(_macro_raw.get("regime_state", "") or "")
            logger.info(
                "✅ Sector bias map loaded: %d sectors | macro_conviction=%.2f | "
                "rotation_signal=%s",
                len(_sector_bias_map),
                _macro_conviction,
                _macro_raw.get("sector_rotation", {}).get("rotation_signal", "N/A"),
            )
            # Log top tailwinds and headwinds for operator visibility
            _tw = [s for s, b in _sector_bias_map.items() if b == "TAILWIND"]
            _hw = [s for s, b in _sector_bias_map.items() if b == "HEADWIND"]
            if _tw: logger.info("   TAILWIND sectors : %s", ", ".join(_tw))
            if _hw: logger.info("   HEADWIND sectors : %s", ", ".join(_hw))
        else:
            # Macro/sector alignment is advisory to the core signal pipeline.
            _require_sa = os.environ.get("AVSHUNTER_REQUIRE_SECTOR_ALIGNMENT", "false").lower() == "true"
            _sa_msg = (
                f"sector_alignment.py not found at {_sa_path}. "
                "Macro sector alignment cannot be applied — HEADWIND tickers will be sized identically to TAILWIND. "
                "Deploy scripts/sector_alignment.py to restore advisory sector context. "
                "Set AVSHUNTER_REQUIRE_SECTOR_ALIGNMENT=true only for a controlled legacy replay."
            )
            if _require_sa:
                logger.error("🔴 %s", _sa_msg)
                return False
            else:
                logger.warning("⚠️  %s", _sa_msg)
    except Exception as _sa_err:
        _macro_quant_packet = missing_macro_quant_packet(macro_path)
        logger.warning("Sector bias map load failed: %s — continuing with neutral advisory context", _sa_err)
    # ─────────────────────────────────────────────────────────────────────────

    # ── FIX-04/07: Normalise macro contract before pipeline runs ──────────────
    # Adds 4 structured score fields (net_liquidity_score, vix_regime_score,
    # gex_regime_score, macro_momentum_score) that RegimeConsensus needs to
    # run in "structured" mode. Also checks macro freshness.
    _macro_normalised_ok = True   # default: assume OK until proven otherwise
    _normalise_script = cfg.SCRIPTS_DIR / "normalise_macro_contract.py"
    # DEFECT 4 FIX: Macro is not decoration. Macro determines regime, horizon
    # routing, risk drawer, and put/call permission. Track normalisation outcome
    # and degrade the manifest permission if it fails — do not silently continue.
    _macro_normalised_ok = False
    if _normalise_script.exists():
        logger.info("── FIX-04: Normalising macro contract (adding structured scores)...")
        _nm_ok = _run(
            "Macro Normaliser",
            [sys.executable, str(_normalise_script), "--macro-path", str(macro_path)],
            critical=False,
        )
        if _nm_ok:
            _macro_normalised_ok = True
            logger.info("✅ Macro normaliser completed successfully")
        else:
            _macro_normalised_ok = False
            logger.error(
                "🔴 MACRO NORMALISER FAILED — regime, horizon routing, and risk "
                "drawer will operate on unnormalised macro data. "
                "Manifest will be set to REVIEW_ONLY_MACRO_DEGRADED. "
                "Check scripts/normalise_macro_contract.py"
            )
    else:
        _macro_normalised_ok = False
        logger.error(
            "🔴 normalise_macro_contract.py NOT FOUND at %s — "
            "macro regime scores will be absent. "
            "Manifest will be set to REVIEW_ONLY_MACRO_DEGRADED. "
            "Deploy scripts/normalise_macro_contract.py before running live capital.",
            _normalise_script,
        )
    # ─────────────────────────────────────────────────────────────────────────

    try:
        with open(macro_path, "r", encoding="utf-8") as _mf:
            _macro_refreshed = json.load(_mf)
        _macro_quant_packet = build_macro_quant_packet(_macro_refreshed, macro_path)
        _macro_refreshed["macro_quant_packet"] = _macro_quant_packet
        write_json(macro_path, _macro_refreshed)
        logger.info(
            "✅ Macro quant packet refreshed after normalisation: freshness=%s quality=%s",
            _macro_quant_packet.get("macro_freshness_status", "UNKNOWN"),
            _macro_quant_packet.get("macro_data_quality", "UNKNOWN"),
        )
    except Exception as _mq_err:
        if not _macro_quant_packet:
            _macro_quant_packet = missing_macro_quant_packet(macro_path)
        logger.warning("⚠️  Macro quant packet refresh failed: %s", _mq_err)

    # ── BOND MACRO SIDECAR: Merge bond_macro_state.json ─────────────────────
    # Written by bond_macro_intelligence.py to dropbox/macro/ before the
    # evening run. Non-critical — pipeline continues if file is absent.
    _bond_macro_path = cfg.MACRO_DIR / "bond_macro_state.json"
    if _bond_macro_path.exists():
        try:
            with open(_bond_macro_path, "r", encoding="utf-8") as _bf:
                _bond_state = json.load(_bf)
            with open(macro_path, "r", encoding="utf-8") as _mf:
                _macro_live = json.load(_mf)
            # Preserve every sidecar field and add stable pipeline aliases.
            # Future additive JSON fields flow through automatically.
            _extras = _macro_live.setdefault("extras", {})
            _extras["bond_macro"] = normalise_bond_macro_sidecar(_bond_state)
            write_json(macro_path, _macro_live)
            logger.info(
                "✅ Bond macro sidecar merged: flag=%s score=%s curve=%s breakeven_adj=+%s%%",
                _extras["bond_macro"]["bond_macro_flag"],
                _extras["bond_macro"]["bond_macro_score"],
                _extras["bond_macro"]["curve_state"],
                _extras["bond_macro"]["breakeven_adjustment_pct"],
            )
        except Exception as _bm_err:
            logger.warning("⚠️  Bond macro sidecar merge failed: %s — continuing without bond context", _bm_err)
    else:
        logger.info("ℹ️  bond_macro_state.json not found — run bond_macro_intelligence.py before evening run for bond context")
    # ─────────────────────────────────────────────────────────────────────────

    # ── US MONEY INDEX SIDECAR: advisory context only ───────────────────────
    from contracts.macro_feed_lifecycle import legacy_feed_enabled
    _usmi_path = cfg.MACRO_DIR / "avshunter_us_money_index.json"
    if legacy_feed_enabled('usmi') and _usmi_path.exists():
        try:
            _usmi = load_us_money_index_sidecar(_usmi_path)
            with open(macro_path, "r", encoding="utf-8") as _mf:
                _macro_live = json.load(_mf)
            _macro_live = attach_us_money_index(_macro_live, _usmi)
            _macro_quant_packet = build_macro_quant_packet(_macro_live, macro_path)
            _macro_live["macro_quant_packet"] = _macro_quant_packet
            write_json(macro_path, _macro_live)
            logger.info(
                "✅ US Money Index advisory attached: packet=%s quality=%s",
                _usmi.get("packet_id", "UNAVAILABLE"),
                _usmi.get("quality_status", "UNAVAILABLE"),
            )
        except Exception as _usmi_error:
            logger.warning(
                "⚠️  US Money Index rejected: %s — core pipeline continues without it",
                _usmi_error,
            )
    else:
        logger.info("USMI sidecar retired — accepted FULL macro packet retained" if not legacy_feed_enabled('usmi')
                    else "ℹ️  US Money Index sidecar not found — advisory context unavailable")
    # ─────────────────────────────────────────────────────────────────────────

    # ── PHASE 4.6: Actuarial Cache Build ─────────────────────────────────────
    # MACRO REDESIGN: enrichment delta is context-only narrative overlay.
    # Its failure must never abort the pipeline — degrade gracefully with base macro.
    _enrichment_merge_degraded = False
    try:
        _enrichment_ok = merge_macro_enrichment_into_macro_latest(macro_path, cfg.MACRO_FILE)
        if not _enrichment_ok:
            logger.warning(
                "[MACRO] Enrichment merge returned False. "
                "Continuing with base macro. Pipeline will not abort."
            )
            _enrichment_merge_degraded = True
    except Exception as _e_enrich:
        logger.warning(
            "[MACRO] Enrichment delta merge failed: %s. "
            "Continuing with base macro only. _enrichment_merge_degraded=True.",
            _e_enrich,
        )
        _enrichment_merge_degraded = True

    # Must run AFTER macro normalisation (macro_regime labels are now clean)
    # and BEFORE build_packages_from_discovery.py (which injects pkg["actuarial"]
    # into every package using the cache).
    # Location: C:/Users/ACKVerissimo/vanguard/actuarial_cache_builder.py
    # NON-CRITICAL: if the builder fails or is not deployed, packages build
    # normally without actuarial enrichment. A warning is logged for review.
    if cfg.ACTUARIAL_CACHE_BUILDER.exists():
        try:
            import importlib.util as _ilu
            _act_spec = _ilu.spec_from_file_location(
                "actuarial_cache_builder", str(cfg.ACTUARIAL_CACHE_BUILDER)
            )
            _act_mod = _ilu.module_from_spec(_act_spec)
            _act_spec.loader.exec_module(_act_mod)
            _act_result = _act_mod.run_from_orchestrator(incremental=False)
            if _act_result.get("success"):
                logger.info(
                    "✅ Phase 4.6 (Actuarial Cache) — %s states | %s valid | %s rows processed",
                    _act_result.get("states_built", "?"),
                    _act_result.get("valid_states", "?"),
                    _act_result.get("rows_processed", "?"),
                )
                if cfg.ACTUARIAL_CACHE_PATH.exists():
                    logger.info(
                        "   Cache ready: %s (%.1f KB)",
                        cfg.ACTUARIAL_CACHE_PATH.name,
                        cfg.ACTUARIAL_CACHE_PATH.stat().st_size / 1024,
                    )
                else:
                    logger.warning(
                        "⚠️  Actuarial cache reported success but file not found: %s",
                        cfg.ACTUARIAL_CACHE_PATH,
                    )
            else:
                logger.warning(
                    "⚠️  Phase 4.6 (Actuarial Cache) failed — pipeline continues without "
                    "actuarial enrichment. Error: %s",
                    _act_result.get("error", "unknown"),
                )
        except Exception as _act_err:
            logger.warning(
                "⚠️  Phase 4.6 (Actuarial Cache) exception — pipeline continues. Error: %s",
                _act_err,
            )
    else:
        logger.warning(
            "⏭️  Phase 4.6 (Actuarial Cache) skipped — not deployed at: %s\n"
            "   Packages will build without actuarial enrichment.",
            cfg.ACTUARIAL_CACHE_BUILDER,
        )
    # ─────────────────────────────────────────────────────────────────────────


    # PHASE 4.7: Actuarial Transition Matrix
    # Derived artifact only. Non-critical: if this fails, the EOD pipeline continues.
    # Reads the latest actuarial DB and writes phase-to-phase transition probabilities
    # for research/Lab/interpreter consumption.
    if cfg.ACTUARIAL_TRANSITION_MATRIX_BUILDER.exists():
        _tm_cmd = [
            sys.executable,
            str(cfg.ACTUARIAL_TRANSITION_MATRIX_BUILDER),
            "--actuarial-db",
            str(cfg.ACTUARIAL_DB_PATH),
            "--output-dir",
            str(cfg.ACTUARIAL_TRANSITION_MATRIX_DIR),
            "--phase-column",
            "phase_v2",
        ]
        _tm_ok = _run("Phase 4.7 Actuarial Transition Matrix", _tm_cmd, critical=False)
        if _tm_ok and cfg.ACTUARIAL_TRANSITION_MATRIX_LATEST.exists():
            logger.info(
                "   Transition matrix ready: %s (%.1f KB)",
                cfg.ACTUARIAL_TRANSITION_MATRIX_LATEST,
                cfg.ACTUARIAL_TRANSITION_MATRIX_LATEST.stat().st_size / 1024,
            )
        elif _tm_ok:
            logger.warning(
                "Phase 4.7 transition matrix reported success but latest file not found: %s",
                cfg.ACTUARIAL_TRANSITION_MATRIX_LATEST,
            )
    else:
        logger.warning(
            "Phase 4.7 transition matrix skipped â€” builder not found at: %s",
            cfg.ACTUARIAL_TRANSITION_MATRIX_BUILDER,
        )

    # DISC-02: Write stable scanner_context_latest.json BEFORE discovery runs
    # so discovery can inject VMS scores into composite scoring.
    # write_scanner_context() uses run_id (unknown until after discovery) —
    # so we write a separate "latest" copy here using session_id as a stable key.
    _scanner_ctx_latest: Optional[Path] = None
    if _scanner.get("available") and _scanner.get("vms_df") is not None:
        try:
            _ctx_latest_dir  = cfg.OUTPUT_DIR / "universe_scanner"
            _ctx_latest_dir.mkdir(parents=True, exist_ok=True)
            _scanner_ctx_latest = _ctx_latest_dir / "scanner_context_latest.json"
            write_scanner_context(_scanner, "latest")
            # write_scanner_context writes to RUNS_DIR/{run_id}/scanner_context_{run_id}.json
            # but we need the latest path — so write a second copy here
            import json as _jsc
            _vms_df = _scanner["vms_df"]
            _ctx_data = {
                "scanner_run_id":  _scanner.get("run_id"),
                "scanner_source": "UNIVERSE_SCANNER",
                "scanner_timestamp_utc": _scanner.get("timestamp_utc"),
                "scanner_age_hrs": _scanner.get("age_hrs"),
                "scanner_stale": _scanner.get("scanner_stale"),
                "tickers": {
                    str(row.get("ticker", "")).strip(): {
                        "scanner_source":      "UNIVERSE_SCANNER",
                        "scanner_run_id":      _scanner.get("run_id"),
                        "scanner_timestamp_utc": _scanner.get("timestamp_utc"),
                        "scanner_age_hrs":     _scanner.get("age_hrs"),
                        "scanner_stale":       _scanner.get("scanner_stale"),
                        "scanner_signal_type": str(row.get("decision", "") or ""),
                        "scanner_decision":    str(row.get("decision", "") or ""),
                        "scanner_direction":   str(row.get("direction", "") or ""),
                        "scanner_direction_reason": str(row.get("direction_reason", "") or ""),
                        "scanner_score":       int(row.get("score", 0) or 0),
                        "scanner_data_quality": "CONFIRMED",
                        "scanner_confidence":  round(max(0.0, min(1.0, float(row.get("score", 0) or 0) / 100.0)), 4),
                        "vms_score":          int(row.get("score", 0) or 0),
                        "vms_decision":       str(row.get("decision", "") or ""),
                        "iv_rank":            float(row.get("iv_rank", 0) or 0),
                        "vol_spread":         float(row.get("vol_spread", 0) or 0),
                    }
                    for _, row in _vms_df[_vms_df["decision"].isin(["GO", "PROBE"])].iterrows()
                    if str(row.get("ticker", "")).strip()
                }
            }
            with open(_scanner_ctx_latest, "w", encoding="utf-8") as _f:
                _jsc.dump(_ctx_data, _f, indent=2)
            logger.info("📡 Scanner context latest → %s (%d tickers)",
                        _scanner_ctx_latest.name, len(_ctx_data["tickers"]))
        except Exception as _sc_err:
            logger.warning("⚠️  Scanner context latest write failed (non-critical): %s", _sc_err)
            _scanner_ctx_latest = None

    # --universe override: bypass augmented universe and use the supplied test file.
    # This prevents the 3,000-ticker Polygon scan when running a 50-ticker test.
    _effective_universe = universe_override if universe_override and universe_override.exists() else _augmented_universe_path
    if universe_override:
        logger.info("🧪  TEST MODE: universe override active → %s", universe_override.name)
    # Step 1 (F3): whole five-minute sessions for the reading window are stored before Discovery reads them.
    if not universe_override:
        run_intraday_catchup()
    success, summary, discovery_run_id = run_discovery(
        augmented_universe_path = _effective_universe,
        scanner_context_path    = _scanner_ctx_latest,
        run_id                  = session_id,
        macro_source_path       = Path(macro_path) if macro_path else None,
    )
    if not success or not summary or not discovery_run_id:
        return False

    canonical_run_id = discovery_run_id
    logger.info(f"✅ Canonical Run ID (artefacts): {canonical_run_id}\n")
    write_scanner_context(_scanner, canonical_run_id)
    apply_external_intel_review_lane(canonical_run_id, macro_path)
    apply_macro_enrichment_to_discovery(canonical_run_id, macro_path)

    valid, _ = validate_quality(summary)
    if not valid:
        logger.error("❌ EVENING WORKFLOW ABORTED — fix quality issues above\n")
        return False
    # Output-trust item 10.3: inspect Discovery's part before Vanguard uses it.
    if not _run_station_inspection(canonical_run_id, "discovery", _discovery_output_csv(canonical_run_id)):
        return False

    detect_regression(summary)     # non-blocking
    run_position_tracking()        # non-blocking

    # ── PHASE 1B: Macro Horizon Router ───────────────────────────────────────
    # Routes each discovery candidate to the correct trading horizon bucket
    # (1-5D / 6-10D / 11-20D) based on the forward bias stack in the macro
    # contract. This runs BEFORE Vanguard so the horizon_bucket column is
    # available to EIL, EDE, and EOD Candidate Engine.
    #
    # SPRINT 1 — DIRECTION-AGNOSTIC DOCTRINE:
    # Macro is a SIZING MULTIPLIER only. Both CALL and PUT candidates are
    # surfaced in ALL regimes. The multiplier from cfg.MACRO_DIRECTION_SIZING
    # is applied at sizing time — not at discovery time.
    #   TRANSITIONAL_BEARISH: CALL size = 0.50×PSE, PUT size = 1.00×PSE
    #   RISK_ON:              CALL size = 1.00×PSE, PUT size = 0.25×PSE
    #   Neither direction is ever blocked by regime alone.
    #
    # NON-CRITICAL: legacy single-bucket mode if router not deployed.
    # Phase 1B: Macro Horizon Router — moved to after Phase 8a (DEF-002 FIX)

    # ── PHASE 4.7: Regime-Adaptive Screener ──────────────────────────────────
    # Supplements main discovery with three additional signal types that
    # work in ALL regimes — not just directional momentum:
    #   TYPE 1: Mean Reversion   — overextended names at gamma walls
    #   TYPE 2: Vol Expansion    — compressed IV before catalyst (TRANSITIONAL)
    #   TYPE 3: Structural Breakout — Phase D/E with volume confirmation
    # Output: data/output/runs/{run_id}/regime_screener/regime_signals_{run_id}.csv
    # NON-CRITICAL: pipeline continues if screener fails.
    _regime_script = cfg.BASE_DIR / "avshunter_regime_screener.py"
    if _regime_script.exists():
        try:
            import importlib.util as _ilu
            import sys as _sys  # FIX-IMPORT-01: _sys must be local — not inherited from run_horizon_router()
            _rs_spec = _ilu.spec_from_file_location("avshunter_regime_screener", str(_regime_script))
            _rs_mod  = _ilu.module_from_spec(_rs_spec)
            _sys.modules["avshunter_regime_screener"] = _rs_mod  # FIX-IMPORT-01
            _rs_spec.loader.exec_module(_rs_mod)
            _rs_result = _rs_mod.run_regime_screener(run_id=canonical_run_id, base_dir=cfg.BASE_DIR)
            if _rs_result.get("success"):
                logger.info(
                    "✅ Phase 4.7 (Regime Screener) — MR=%d VE=%d SB=%d total=%d",
                    _rs_result.get("mean_reversion", 0),
                    _rs_result.get("vol_expansion", 0),
                    _rs_result.get("structural_breakout", 0),
                    _rs_result.get("total_signals", 0),
                )
        except Exception as _rs_err:
            logger.warning("⚠️  Phase 4.7 (Regime Screener) failed — pipeline continues. Error: %s", _rs_err)
    # ─────────────────────────────────────────────────────────────────────────

    if not run_vanguard_pipeline(
        canonical_run_id,
        macro_path,
        data_mode=_data_mode,
        evidence_session_date=_evidence_session_date,
        run_plan=run_plan,
        code_identity=_launch_code_identity,
    ):
        logger.error("❌ EVENING WORKFLOW ABORTED — VANGUARD pipeline failed\n")
        return False

    # Ticker-level catalyst truth may enrich Discovery/Vanguard evidence. It
    # must finish before freezing C5, while still preceding option acquisition.
    run_catalyst_truth_layer(canonical_run_id, stage="pre_options")

    # Freeze the option-neutral ticker assessment before any chain, selected
    # contract or option-derived target can influence its source population.
    # This is descriptive evidence only; it publishes no C4 probability or C8 EV.
    # ACK 21 Nov 2026 (TEV-001 P0(a)): advisory only, so a failure is recorded
    # and the Evening continues. It is never published late from option-stage files.
    _publish_pre_option_forecast_packet(canonical_run_id)

    # BEH-001 phase 2A: behavioural candidate packet beside the C5 ticker packet.
    # Display and measurement only; a failure is recorded, never an abort.
    try:
        from contracts.behavioural_candidate_packet import publish_candidate_packet_safely
        _candidate_status = publish_candidate_packet_safely(cfg.RUNS_DIR / canonical_run_id)
    except Exception as _candidate_error:
        _candidate_status = f"CANDIDATE_PACKET_UNAVAILABLE:{type(_candidate_error).__name__}"
    (logger.info if _candidate_status.startswith("PUBLISHED") else logger.warning)(
        "Behavioural candidate packet: %s", _candidate_status)

    # ── PHASE 8a: Options Intelligence ──────────────────────────────────────
    # DEF-001 FIX (v3.0): MUST run BEFORE Phase 8.5.
    # Catalyst Truth must run before Options Intelligence as well as after it.
    # The post-options pass enriches later artifacts, but it is too late to
    # widen the Options scope for high-truth catalyst names that Vanguard marks
    # WEAK/NEGATIVE. This pre-options pass patches discovery/vanguard artifacts
    # so the options layer can give those names a monetisation review lane.
    # VOL-02 (ACK 21 Nov 2026): the price forecast is produced before Options Intelligence, so the contract valuer
    # finds this run's forecast. Evidence only: it never stops the Evening.
    run_pre_options_forecast(canonical_run_id)
    run_position_lock_check(canonical_run_id)
    if not run_options_intelligence(
        canonical_run_id,
        operator_mode="LIVE_PROVING" if live_proving else ("FORCE" if force else "STANDARD"),
    ):     # MUST precede Phase 8.5
        logger.error(
            "Evening workflow aborted: governed Options acquisition did not complete"
        )
        return False
    # Output-trust item 10.3: every Discovery ticker reaches Options or has a recorded pre-Options drop-off.
    if not _run_station_inspection(canonical_run_id, "options",
                                   cfg.RUNS_DIR / canonical_run_id / "options"
                                   / ("options_intelligence_" + canonical_run_id + ".csv"),
                                   _discovery_output_csv(canonical_run_id)):
        return False

    # ACK 21 Nov 2026 (TEV-001 P0(a)): C6 and C8 are advisory with no capital
    # authority. A failure is recorded and the Evening continues.
    _publish_option_expression_packets(canonical_run_id)

    # Publish the same run's observed call/put quote pool for downstream
    # comparison. Reuse only: no provider, selection, direction or capital role.
    # Delivery failures are explicit, not a whole-Evening trading-logic veto.
    from contracts.evening_quote_inventory import publish_evening_quote_inventory
    _quote_inventory = publish_evening_quote_inventory(
        cfg.RUNS_DIR / canonical_run_id, session=_evidence_session_date)
    (logger.info if _quote_inventory['state'] in {'COMPLETE','COMPLETE_WITH_EXCLUSIONS'} else logger.error)(
        'Evening both-side quote inventory: state=%s reused=%s quotes=%s receipt=%s',
        _quote_inventory['state'], _quote_inventory.get('reused',False),
        (_quote_inventory.get('counts') or {}).get('quotes'),
        _quote_inventory['publication_status_receipt'])

    # Every canonical chain acquired for the candidate population becomes
    # durable Phantom history. Projection is retryable and owns no thesis,
    # execution, direction, or capital authority, so a delivery problem is
    # reported without invalidating genuine Options output.
    try:
        from canonical_data.phantom_option_projection import (
            deliver_phantom_option_events,
        )

        _phantom_projection_results = deliver_phantom_option_events(
            registry_path=cfg.BASE_DIR / "data" / "canonical" / "control_plane.sqlite",
            phantom_database_path=cfg.PHANTOM_DB_PATH,
            limit=100_000,
        )
        logger.info(
            "✅ Canonical→Phantom option projection: delivered=%d",
            len(_phantom_projection_results),
        )
        # ACK 19 Sep 2026: derive IV history for the session just stored, so it never falls behind again.
        refresh_iv_history_after_delivery(canonical_run_id, _evidence_session_date)
        from canonical_data.projection_outbox import ProjectionOutbox
        _projection_health = ProjectionOutbox(
            cfg.BASE_DIR / "data" / "canonical" / "control_plane.sqlite"
        ).health_summary()
        _projection_counts = _projection_health.get("counts") or {}
        logger.info(
            "Canonical projection health: pending=%s processing=%s retryable=%s completed=%s",
            _projection_counts.get("PENDING", 0),
            _projection_counts.get("PROCESSING", 0),
            _projection_counts.get("FAILED_RETRYABLE", 0),
            _projection_counts.get("COMPLETED", 0),
        )
    except Exception as _phantom_projection_error:
        logger.warning(
            "⚠️ Canonical→Phantom projection deferred for retry: %s",
            _phantom_projection_error,
        )

    # ── PHASE 1B: Macro Horizon Router ───────────────────────────────────────
    # NoneType.__dict__ crash (26-Apr) was caused by run_horizon_router()
    # accessing _sig._raw directly on a RoutedSignal dataclass. Fixed by
    # _ticker_to_raw lookup pattern already present in run_horizon_router().
    # Phase 1B is fully operational — do NOT disable again.
    _hr_result = run_horizon_router(macro_path, canonical_run_id)

    # ── PATCH-HORIZON Phase 1B-B: Stamp horizon fields into OI CSV ────────────
    # SuperBrain passthrough copies OI → superbrain_enriched. If OI carries
    # horizon_bucket/action/size_multiplier, superbrain gets them for free.
    # This is the primary injection point — before Phase 8d passthrough runs.
    _oi_horizon_target = (
        cfg.RUNS_DIR / canonical_run_id / "options" /
        f"options_intelligence_{canonical_run_id}.csv"
    )
    _oi_horizon_patched = patch_horizon_fields_into_csv(
        run_id     = canonical_run_id,
        target_csv = _oi_horizon_target,
        label      = "options_intelligence_OI",
    )
    if not _oi_horizon_patched:
        logger.warning(
            "EV-1.5 will fail closed for rows without a governed horizon; "
            "the production pipeline remains non-authoritative for EV3."
        )
    # Earnings disclosure after the hold is stamped (ACK 3 Oct 2026): display only, travels to the book.
    patch_earnings_fields_into_csv(canonical_run_id, _oi_horizon_target, "options_intelligence_OI")

    # EV3 must evaluate the final governed horizon, never the provisional
    # Options Intelligence horizon. Running this before the router created a
    # split-brain contract where downstream sizing and EV used different hold
    # periods.
    _ev3_shadow_ok = run_ev3_governed_shadow(canonical_run_id, data_mode=_data_mode)
    _ev3_overlay_ok = _ev3_shadow_ok and run_ev3_authority_overlay(canonical_run_id)
    if not _ev3_overlay_ok:
        logger.warning(
            "EV3 advisory overlay failed; production continues because EV has no trade authority"
        )

    # Preserve the former enrichment target as a compatibility patch for
    # consumers that read this pre-SuperBrain artifact directly.
    _vanguard_enriched_horizon_target = (
        cfg.RUNS_DIR / canonical_run_id / "options" /
        f"vanguard_signals_enriched_{canonical_run_id}.csv"
    )
    patch_horizon_fields_into_csv(
        run_id=canonical_run_id,
        target_csv=_vanguard_enriched_horizon_target,
        label="vanguard_signals_enriched",
    )
    run_catalyst_truth_layer(canonical_run_id, stage="post_options")

    # ── PATCH 2a: Duplicate removed ───────────────────────────────────────────
    # The patch above (label="options_intelligence_OI") already handles this.
    # Removing the redundant second call to the same target file.

    # ── PHASE 8.5: Actuarial Enrichment Pass ─────────────────────────────────
    # Runs AFTER Phase 8a so vanguard_signals_enriched is available.
    # ACB-01 (May 2026): enrichment pass now sends 9-field state keys:
    #   vol_regime | trend_direction | structure_quality | adx_bucket |
    #   wyckoff_phase_bucket | macro_regime |
    #   trend_maturity | catalyst_proximity | atr_pct_bucket
    # Requires: backfill_actuarial_db_acb01.py run ONCE, then cache rebuilt.
    # NON-CRITICAL: pipeline continues if pass fails.
    if cfg.ACTUARIAL_ENRICHMENT_PASS.exists():
        try:
            import importlib.util as _ilu
            _aep_spec = _ilu.spec_from_file_location(
                "actuarial_enrichment_pass", str(cfg.ACTUARIAL_ENRICHMENT_PASS)
            )
            _aep_mod = _ilu.module_from_spec(_aep_spec)
            _aep_spec.loader.exec_module(_aep_mod)
            _aep_result = _aep_mod.run_actuarial_enrichment_pass(
                run_id   = canonical_run_id,
                base_dir = cfg.BASE_DIR,
            )
            if _aep_result.get("success"):
                o = _aep_result.get("outcomes", {})
                logger.info(
                    "✅ Phase 8.5 (Actuarial Enrichment) — %d packages patched | "
                    "exact=%d fallback=%d no_match=%d no_vanguard=%d",
                    _aep_result.get("packages_patched", 0),
                    o.get("EXACT_MATCH", 0),
                    o.get("FALLBACK_MATCH", 0),
                    o.get("NO_MATCH", 0),
                    o.get("NO_VANGUARD_ROW", 0),
                )
                if o.get("EXACT_MATCH", 0) + o.get("FALLBACK_MATCH", 0) == 0:
                    logger.warning(
                        "⚠️  Phase 8.5: 0 actuarial matches — check:\n"
                        "   1. actuarial_database_v7.parquet passed the governed schema contract\n"
                        "      (historically unavailable dimensions remain absent, not fabricated)\n"
                        "   2. actuarial_cache_builder.py resolves actuarial_database_v7.parquet\n"
                        "      and actuarial_cache_v7.parquet through the registry\n"
                        "   3. actuarial_enrichment_pass.py is v1.5.0+ (9-field _VANGUARD_STATE_MAP)\n"
                        "   4. Sprint 3 V2 fields present in cache: phase_v2, momentum_bucket,\n"
                        "      location_bucket, future_momentum_bucket, signal_type, momentum_tier\n"
                        "   Required vanguard CSV columns: layer2__vol_regime, layer2__trend_direction,\n"
                        "   layer2__structure_quality, wyckoff_phase_bucket, macro_regime,\n"
                        "   trend_maturity, catalyst_proximity, atr_pct"
                    )
            else:
                logger.warning(
                    "⚠️  Phase 8.5 (Actuarial Enrichment) failed — EDE will score "
                    "with zero edge. Reason: %s",
                    _aep_result.get("reason", "unknown"),
                )
        except Exception as _aep_err:
            logger.warning(
                "⚠️  Phase 8.5 (Actuarial Enrichment) exception — pipeline continues. "
                "Error: %s", _aep_err,
            )
    else:
        logger.warning(
            "⏭️  Phase 8.5 (Actuarial Enrichment) skipped — not found at: %s",
            cfg.ACTUARIAL_ENRICHMENT_PASS,
        )
    # ─────────────────────────────────────────────────────────────────────────

    # ═══════════════════════════════════════════════
    # PHASE 7.5: PHANTOM SCORING ENGINE
    # ═══════════════════════════════════════════════
    logger.info("=" * 72)
    logger.info("PHASE 7.5: PHANTOM SCORING ENGINE")
    logger.info("=" * 72)

    _phantom_input  = cfg.RUNS_DIR / canonical_run_id / "options" / f"options_intelligence_{canonical_run_id}.csv"
    _phantom_output = cfg.RUNS_DIR / canonical_run_id / "options" / f"options_intelligence_phantom_{canonical_run_id}.csv"
    _phantom_db     = cfg.PHANTOM_DB_PATH

    # Produce a new artifact; never patch historical OI inputs or snapshots.
    try:
        if _phantom_input.exists():
            from contracts.actuarial_evidence import prepare_phantom_handoff
            _actuarial_input, _actuarial_receipt = prepare_phantom_handoff(
                cfg.RUNS_DIR / canonical_run_id, _phantom_input)
            _phantom_input = _actuarial_input
            logger.info('Actuarial→Phantom hand-off: %s', _actuarial_receipt)
    except Exception as _actuarial_handoff_error:
        logger.warning('Actuarial hand-off unavailable: %s; comparison remains fail-closed', _actuarial_handoff_error)

    try:
        if _phantom_input.exists():
            import subprocess as _subprocess
            _phantom_cmd = [
                sys.executable,
                str(cfg.SCRIPTS_DIR / "phantom_engine.py"),
                "--run-id", canonical_run_id,
                "--input-csv", str(_phantom_input),
                "--output-csv", str(_phantom_output),
                "--db-path", str(_phantom_db),
                "--repo-root", str(cfg.BASE_DIR),
            ]
            logger.info(f"  Phantom CMD: {' '.join(_phantom_cmd)}")
            _phantom_result = _subprocess.run(
                _phantom_cmd,
                capture_output=True, text=True, timeout=1200
            )
            if _phantom_result.returncode == 0:
                logger.info("✅ Phantom scoring engine — DONE")
                if _phantom_output.exists():
                    logger.info(
                        "  Downstream phases will use phantom-enriched OI CSV: %s",
                        _phantom_output.name,
                    )
            else:
                logger.warning(
                    "[PHANTOM] Scoring returned non-zero exit. "
                    "Stderr: %s. Continuing with original OI CSV.",
                    _phantom_result.stderr[:500],
                )
        else:
            logger.warning(
                "[PHANTOM] Input CSV not found: %s. "
                "Phantom skipped — pipeline continues.",
                _phantom_input,
            )
    except Exception as _e_phantom:
        if type(_e_phantom).__name__ == "TimeoutExpired":
            _timing_path = (_phantom_output.parent / f"phantom_stage_timings_{canonical_run_id}.jsonl")
            _last_timing = None
            try:
                # Checkpoints are flushed by the child even when captured
                # stdout/stderr are unavailable after the parent deadline.
                from collections import deque as _timing_deque
                with _timing_path.open(encoding="utf-8") as _timing_stream:
                    _timing_tail = _timing_deque(_timing_stream, maxlen=1)
                if _timing_tail:
                    _last_timing = json.loads(_timing_tail[0])
            except (OSError, ValueError):
                pass
            logger.warning(
                "[PHANTOM_BYPASSED] Phase 7.5 timed out after 1200s — "
                "original OI CSV used downstream. "
                "Last checkpoint=%s; stage timings=%s",
                _last_timing, _timing_path,
            )
            try:
                _bypass_path = (
                    cfg.RUNS_DIR / canonical_run_id / "options"
                    / f"phantom_bypass_{canonical_run_id}.json"
                )
                _bypass_path.parent.mkdir(parents=True, exist_ok=True)
                _bypass_path.write_text(
                    json.dumps(
                        {"status": "PHANTOM_BYPASSED", "reason": "timeout_1200s",
                         "run_id": canonical_run_id,
                         "stage_timings_path": str(_timing_path),
                         "last_checkpoint": _last_timing},
                        indent=2,
                    ),
                    encoding="utf-8",
                )
            except Exception:
                pass
        else:
            logger.warning(
                "[PHANTOM] Phase 7.5 failed: %s. "
                "Continuing with original OI CSV.",
                _e_phantom,
            )

    try:
        run_core_intel_exporter(canonical_run_id)      # non-critical | Phase 8c
    except Exception as _core_export_err:
        logger.warning("Core Intel Exporter exception -- pipeline continues. Error: %s", _core_export_err)
    # ── Phase 8.6: Trigger Layer ─────────────────────────────────────────────
    # Injects trigger analysis into every package JSON before EDE runs.
    # Answers: "Is the move starting NOW?" for each signal.
    # 4 triggers: VOL_COMPRESSION, VWAP_RECLAIM, RANGE_BREAK, TRAP
    # Also computes ev_10d = win_rate * expected_move at runtime (never stored in DB).
    #
    # WS2 (2026-09-02): package classification remains the trigger authority.
    # After SuperBrain is built, commute_trigger_spine_before_eil() writes the
    # same typed trigger block onto the EIL input. EIL and EOD therefore consume
    # one spine; the old post-EIL rewrite/overlay is no longer authoritative.
    try:
        from trigger_layer import patch_run_packages as _tl_patch, enrich_csv as _tl_enrich_csv
        _oi_enriched = (
            cfg.RUNS_DIR / canonical_run_id / "options" /
            f"vanguard_signals_enriched_{canonical_run_id}.csv"
        )
        _tl_stats = _tl_patch(
            run_id            = canonical_run_id,
            base_dir          = cfg.BASE_DIR,
            vanguard_csv_path = str(_oi_enriched) if _oi_enriched.exists() else None,
        )
        _triggered    = _tl_stats.get("trigger_strong", 0) + _tl_stats.get("trigger_single", 0)
        _total_pkg    = _tl_stats.get("patched", 0)

        # Mirror the governed Trigger Layer eligibility into each package.
        # Trigger count alone is insufficient: supportive-only triggers and
        # explicitly stale source data must remain visible but ineligible.
        _not_eligible_flagged = 0
        try:
            import json as _json
            # AVS-PKG-002 P3: eligibility comes from the trigger layer's own ledger (package
            # blocks are the fallback); the package flag is still mirrored while packages exist.
            from contracts.enrichment_ledger import load_trigger_blocks
            _trigger_blocks = load_trigger_blocks(cfg.RUNS_DIR / canonical_run_id)
            _not_eligible_flagged = sum(
                1 for _blk in _trigger_blocks.values() if not bool(_blk.get("go_eligible", False))
            )
            _pkg_dir2 = cfg.RUNS_DIR / canonical_run_id / "packages"
            if _pkg_dir2.exists():
                for _pp in _pkg_dir2.glob("*.package.json"):
                    try:
                        with open(_pp, encoding="utf-8") as _pf2:
                            _p2 = _json.load(_pf2)
                        _ticker2 = str(_p2.get("ticker") or _pp.name.split(".")[0]).strip().upper()
                        _trigger_block = _trigger_blocks.get(_ticker2) or _p2.get("triggers") or {}
                        _p2["eligible_for_trade"] = bool(_trigger_block.get("go_eligible", False))
                        with open(_pp, "w", encoding="utf-8") as _pf2:
                            _json.dump(_p2, _pf2, indent=2)
                    except Exception:
                        pass
        except Exception as _ef:
            logger.warning("⚠️  Phase 8.6 eligible_for_trade flagging: %s", _ef)

        _go_eligible = _tl_stats.get("go_eligible", 0)
        _stale       = _tl_stats.get("stale_filtered", 0)
        _context     = _tl_stats.get("context_flagged", 0)
        logger.info(
            "✅ Phase 8.6 (Trigger Layer — package JSON) — %d packages patched | "
            "STRONG=%d SINGLE=%d NONE=%d | GO_ELIGIBLE=%d | data_stale=%d | context=%d | EV+=%d EV-=%d",
            _total_pkg,
            _tl_stats.get("trigger_strong", 0),
            _tl_stats.get("trigger_single", 0),
            _tl_stats.get("trigger_none",   0),
            _go_eligible,
            _stale,
            _context,
            _tl_stats.get("ev_positive",    0),
            _tl_stats.get("ev_negative",    0),
        )
        if _total_pkg > 0:
            _pct     = _triggered / _total_pkg * 100
            _ev_pct  = _tl_stats.get("ev_positive", 0) / _total_pkg * 100
            _no_trig_pct = _tl_stats.get("trigger_none", 0) / _total_pkg * 100
            logger.info(
                "   Triggered: %.1f%% | EV+: %.1f%% | "
                "No-trigger (WAIT in EDE): %.1f%% | Data stale: %d | Context flagged: %d",
                _pct, _ev_pct, _no_trig_pct, _stale, _context,
            )
            if _not_eligible_flagged > 0:
                logger.info(
                    "   %d packages flagged eligible_for_trade=False "
                    "(no governed GO trigger or stale source data)",
                    _not_eligible_flagged,
                )
    except ImportError:
        logger.warning(
            "⚠️  Phase 8.6 (Trigger Layer) skipped — trigger_layer.py not found. "
            "Deploy trigger_layer.py to AVSHUNTER-Intelligence root."
        )
    except Exception as _tl_err:
        logger.warning("⚠️  Phase 8.6 (Trigger Layer — packages) exception: %s", _tl_err)
    # ─────────────────────────────────────────────────────────────────────────

    # ── Phase 8d: SuperBrain passthrough (FIX-2026-04-30) ───────────────────
    # Copies OI-enriched CSV → superbrain_enriched and maps
    # options_verdict → sb_final_verdict so EIL, GARCH, WBS, CT Gate run.
    # ─────────────────────────────────────────────────────────────────────────
    run_superbrain_passthrough(canonical_run_id)           # Phase 8d  — creates superbrain_enriched

    # ── PATCH-HORIZON Phase 8d-B: Defence-in-depth horizon patch ─────────────
    # Even if the OI patch missed rows (e.g. OI ran before horizon router),
    # EIL reads superbrain_enriched directly — so patch it here too.
    # Without this, 11-20D signals reach EIL/PSE with horizon_bucket="" and
    # the MONITOR_ONLY gate never fires.
    _sb_horizon_target = (
        cfg.RUNS_DIR / canonical_run_id / "superbrain" /
        f"superbrain_enriched_{canonical_run_id}.csv"
    )
    _sb_horizon_patched = patch_horizon_fields_into_csv(
        run_id     = canonical_run_id,
        target_csv = _sb_horizon_target,
        label      = "superbrain_enriched",
    )
    if not _sb_horizon_patched:
        logger.warning(
            "⚠️  HORIZON GOVERNANCE: superbrain_enriched not patched — "
            "EIL horizon gates (11-20D MONITOR_ONLY, 6-10D 0.70x) may not activate. "
            "Check horizon CSVs in runs/%s/horizon/", canonical_run_id,
        )
    run_catastrophe_gate(canonical_run_id)                 # Phase 8b  — DEF-003 FIX: after 8d
    run_wall_break_scorer(canonical_run_id)        # non-critical | Layer 4b
    # GARCH moved to AFTER EIL (see below) — l3_ fields must reach eil_enriched

    # ── FIX-ACTUARIAL-SEQ (v3.3, P4b 28 Sep 2026): actuarial facts into superbrain BEFORE EIL ──
    # EIL scores from superbrain_enriched; the actuarial pass records its facts in the run's
    # enrichment ledger (P3). The stamp is a function so it reads the ledger like every other
    # consumer (package files only as fallback) and never depends on a packages/ folder.
    _seq_result = inject_actuarial_into_superbrain_pre_eil(canonical_run_id)
    _actuarial_loaded_before_eil = bool(_seq_result.get("loaded_before_eil", False))
    _actuarial_fill_rate         = float(_seq_result.get("fill_rate", 0.0) or 0.0)

    # WS2: Trigger Layer must publish onto the single EIL input spine before
    # execution_v3_5 is written.  A missing or malformed trigger block is a
    # handoff defect, not an optional advisory omission.
    try:
        _ws2_trigger_stats = commute_trigger_spine_before_eil(canonical_run_id)
        logger.info(
            "✅ WS2 trigger spine commuted before EIL — rows=%d | STRONG=%d | "
            "SINGLE=%d | NONE=%d | inputs=%d",
            _ws2_trigger_stats.get("rows", 0),
            _ws2_trigger_stats.get("trigger_strong", 0),
            _ws2_trigger_stats.get("trigger_single", 0),
            _ws2_trigger_stats.get("trigger_none", 0),
            _ws2_trigger_stats.get("source_columns", 0),
        )
    except Exception as _ws2_trigger_error:
        logger.error("❌ WS2 trigger spine failed before EIL: %s", _ws2_trigger_error)
        raise RuntimeError("WS2 governed trigger handoff failed closed") from _ws2_trigger_error

    _eil_ok = run_execution_intelligence_layer(canonical_run_id)  # Phase 9 EIL
    if not _eil_ok:
        logger.error("EIL failed - skipping EIL-dependent post-processing for this run.")
    else:
        inject_actuarial_into_eil_csv(canonical_run_id)     # Safety net: stamp actuarial into eil_enriched too

        # ── PHASE 10a/10b: GARCH (moved here so l3_ fields reach eil_enriched) ──
        # Must run AFTER EIL so eil_enriched_{run_id}.csv exists for the merge.
        # merge_garch_into_enriched() patches both superbrain_enriched AND
        # eil_enriched — EVEngineV2 then reads l3_iv_tailwind_score correctly.
        run_garch_layer(canonical_run_id)              # Phase 10a
        merge_garch_into_enriched(canonical_run_id)   # Phase 10b — now patches eil_enriched too
        run_empirical_option_ev_shadow_stage(canonical_run_id)   # item 2: shadow valuation, no authority

        # DOI consumes the v2 cumulative-vol evidence produced above. It is
        # advisory and cannot change EIL population or capital authority.
        if not run_dynamic_options_intelligence(canonical_run_id):
            logger.warning(
                "DOI advisory integration unavailable; pipeline membership is "
                "preserved and the Lab will disclose DATA_UNAVAILABLE"
            )

        # WS2 post-EIL boundary: verify only. Trigger evidence was already
        # calculated on the EIL input spine and must not be recomputed here.
        try:
            _ws2_verify = verify_trigger_spine_after_eil(canonical_run_id)
            logger.info(
                "✅ WS2 trigger spine survived EIL unchanged — rows=%d | mismatches=%d",
                _ws2_verify.get("rows", 0), _ws2_verify.get("mismatches", 0),
            )
        except Exception as _ws2_verify_error:
            logger.error("❌ WS2 trigger spine verification failed: %s", _ws2_verify_error)
            raise RuntimeError("WS2 trigger spine changed after EIL") from _ws2_verify_error

        # ╔══ Phase 9.5 EDE: SUPERSEDED — PSE inside EIL runner is the replacement ══╗
        # ── V5 Colab decommissioned (May 2026). EDE functionality now delivered by
        if not enforce_handoff_conflict_guard(canonical_run_id):
            logger.error("EVENING WORKFLOW ABORTED -- handoff conflict guard blocked downstream export")
            return False

    #    Position Sizing Engine (PSE) inside execution_intelligence_runner.py v4.1.
    #    PSE answers the same 4 questions EDE did:
    #      Q1 Edge?      → actuarial composite via ev_engine_v2
    #      Q2 Timing?    → EIL composite score gate
    #      Q3 Tradeable? → options hard gates (spread, delta, breakeven)
    #      Q4 Risk?      → penalty multiplier chain → pse_final_size
    #    Output: pse_execution_mode, pse_final_size, fd_verdict per row in eil_enriched.
    #    DO NOT re-enable this block — it would double-gate signals already
    #    decided by PSE. If execution_decision_engine.py is needed as a separate
    #    audit layer, wire it to READ eil_enriched rather than re-score it.
    # ╚══ end Phase 9.5 note ══╝
    # # ── PHASE 9.5: Execution Decision Engine ──────────────────────────────────
    # # Converts Actuarial + EIL + Options into GO / ARMED / ARMED_HALF / BLOCKED.
    # # Sits between EIL output and the Enhancement / PSE sizing layer so that
    # # only signals with confirmed edge enter the sizing pipeline.
    # # NON-CRITICAL: enhancement layer runs regardless of EDE outcome.
    # # Output: decisions/ede_decisions_{run_id}.csv
    # #         decisions/ede_top_trades_{run_id}.csv
    # #         decisions/ede_summary_{run_id}.json
    # try:
    # from execution_decision_engine import run_ede_from_orchestrator
    # _ede = run_ede_from_orchestrator(
    # run_id   = canonical_run_id,
    # base_dir = cfg.BASE_DIR,
    # mode     = "EOD",
    # )
    # if _ede.get("success"):
    # _wait_n = _ede.get("verdict_breakdown", {}).get("WAIT", 0)
    # logger.info(
    # "✅ Phase 9.5 (EDE v4) — GO=%d | ARMED=%d | ARMED_HALF=%d | "
    # "WAIT=%d | BLOCKED=%d | top=%s",
    # _ede.get("go_count", 0),
    # _ede.get("armed_count", 0),
    # _ede.get("armed_half_count", 0),
    # _wait_n,
    # _ede.get("blocked_count", 0),
    # _ede.get("top_trades", []),
    # )
    # if _wait_n > 0:
    # logger.info(
    # "   WAIT=%d: EV positive, no trigger yet — "
    # "these are morning watchlist candidates (trigger → GO at open)",
    # _wait_n,
    # )
    # # v2.8: Log horizon short-circuit counts from EDE v1.1
    # _ede_mon = _ede.get("monitor_only_count", 0)
    # _ede_hbl = _ede.get("horizon_blocked_count", 0)
    # if _ede_mon > 0 or _ede_hbl > 0:
    # logger.info(
    # "   EDE horizon gates: MONITOR_ONLY=%d | BLOCKED=%d "
    # "(correctly excluded from GO/ARMED — expected behaviour)",
    # _ede_mon, _ede_hbl,
    # )
    # if _ede.get("go_count", 0) + _ede.get("armed_count", 0) == 0:
    # # v2.8: Check if zero GO/ARMED is because all signals are MONITOR_ONLY
    # # (expected) vs genuine no-edge condition (problem)
    # _total = _ede.get("total_signals", 0)
    # _horizon_excl = _ede_mon + _ede_hbl
    # if _horizon_excl >= _total and _total > 0:
    # logger.info(
    # "   EDE: 0 GO/ARMED — all %d signals are 11-20D MONITOR_ONLY "
    # "or horizon-blocked. This is correct macro-driven behaviour. "
    # "Horizon routing is working as designed.",
    # _total,
    # )
    # else:
    # logger.warning(
    # "⚠️  EDE: 0 GO/ARMED signals — check actuarial cache (Phase 4.6), "
    # "EIL output (Phase 9), and options contract data. "
    # "Breakdown: %s",
    # _ede.get("reason_breakdown", {}),
    # )
    # else:
    # logger.warning(
    # "⚠️  Phase 9.5 (EDE) failed — pipeline continues. Error: %s",
    # _ede.get("error") or _ede.get("reason", "unknown"),
    # )
    # except Exception as _ede_err:
    # logger.warning(
    # "⚠️  Phase 9.5 (EDE) exception — pipeline continues. Error: %s", _ede_err
    # )
    # # ─────────────────────────────────────────────────────────────────────────
    # ╚══ end Phase 9.5 EDE ══╝

    # ╔══ Phase 9B Enhancement: PENDING CONFIRMATION ══╗
    # ── V5 Colab decommissioned (May 2026). Enhancement Layer functionality
    #    (Kelly sizing, Signal Funnel, Regime Consensus Score) was replaced
    #    by PSE inside the EIL runner. Phase 9B can be re-enabled IF
    #    enhancement_integration.py exists on disk AND Phase 9C is also re-enabled.
    #    DO NOT re-enable this block alone — Phase 9C depends on its output.
    #    ACTION: confirm enhancement_integration.py on disk, then uncomment both.
    # ╚══ end Phase 9B note ══╝
    # # ── PHASE 9B: Enhancement Layer ───────────────────────────────────────────
    # # Kelly sizing, Signal Funnel, Regime Consensus Score, Atheoretic Scanner,
    # # IV Surface Frequency, Theory-Stats Convergence, EIL Convergence Score.
    # # Non-critical — pipeline continues unaffected if this fails.
    # # Output: enhanced_{run_id}.csv in superbrain folder.
    # try:
    # from enhancement_integration import run_enhancement_layer
    # _enh = run_enhancement_layer(
    # run_id       = canonical_run_id,
    # base_dir     = cfg.BASE_DIR,
    # account_size = 50000,
    # )
    # logger.info(
    # "Phase 9B complete — %d tradeable signals | discard rate %.1f%% | regime %s (RCS=%.1f)",
    # _enh.get("signals_out", 0),
    # _enh.get("discard_rate", 0) * 100,
    # _enh.get("rcs_label", "UNKNOWN"),
    # _enh.get("rcs_score", 0.0),
    # )
    # # v2.8: Log monitor-only exclusions from Enhancement v4.1
    # _enh_mon = _enh.get("monitor_only_count", 0)
    # if _enh_mon > 0:
    # logger.info(
    # "   Enhancement MONITOR_ONLY excluded: %d signals "
    # "(11-20D horizon — not entering Kelly/PSE sizing — correct)",
    # _enh_mon,
    # )
    # except Exception as _enh_err:
    # logger.warning("⚠️  Phase 9B (Enhancement Layer) failed — pipeline continues. Error: %s", _enh_err)
    # # ─────────────────────────────────────────────────────────────────────────
    # ╚══ end Phase 9B Enhancement ══╝

    # ╔══ Phase 9C Trade Book Builder: PENDING CONFIRMATION ══╗
    # ── V5 Colab decommissioned (May 2026). Trade Book Builder reads
    #    enhanced_{run_id}.csv which is written by Phase 9B.
    #    Cannot re-enable standalone — Phase 9B must run first.
    #    ACTION: re-enable Phase 9B and Phase 9C together once
    #    enhancement_integration.py is confirmed on disk.
    # ╚══ end Phase 9C note ══╝
    # # ── PHASE 9C: Trade Book Builder ──────────────────────────────────────────
    # # Reads enhanced_{run_id}.csv, ranks signals by pse_final_size × EV ×
    # # conv_score × wbs_score, selects top MAX_POSITIONS, writes final_trades.csv.
    # # Non-critical — write_latest_json runs regardless of outcome.
    # try:
    # _p9c = run_phase_9c(cfg, run_id=canonical_run_id)
    # if _p9c.get("trade_count", 0) > 0:
    # logger.info(
    # "Phase 9C complete — %d trades | %.2f%% capital deployed",
    # _p9c["trade_count"], _p9c.get("total_deployment_pct", 0.0),
    # )
    # else:
    # # v2.8: 0 trades may be correct if all signals are MONITOR_ONLY (11-20D horizon)
    # # Read horizon summary to determine whether this is expected behaviour
    # _h_summary_path = cfg.RUNS_DIR / canonical_run_id / "horizon" / f"horizon_summary_{canonical_run_id}.json"
    # _all_monitor = False
    # if _h_summary_path.exists():
    # try:
    # with open(_h_summary_path) as _hsp:
    # _hs = json.load(_hsp)
    # _hc = _hs.get("horizon_counts", {})
    # _total_routed = sum(_hc.values())
    # _monitor_routed = _hc.get("11_20d", 0) + _hc.get("blocked", 0)
    # if _total_routed > 0 and _monitor_routed >= _total_routed * 0.90:
    # _all_monitor = True
    # logger.info(
    # "   Phase 9C: 0 trades — %.0f%% of signals are 11-20D MONITOR_ONLY "
    # "or horizon-blocked. Macro forward bias is neutral/weak — "
    # "no proactive entries is the correct outcome today.",
    # _monitor_routed / _total_routed * 100,
    # )
    # except Exception:
    # pass
    # if not _all_monitor:
    # logger.warning(
    # "⚠️  Phase 9C — 0 trades. Check PSE, Kelly, convergence gate in enhanced CSV. "
    # "Also verify horizon_bucket is correctly stamped (Phase 1B router)."
    # )
    # except Exception as _p9c_err:
    # logger.warning("⚠️  Phase 9C (Trade Book Builder) failed — pipeline continues. Error: %s", _p9c_err)
    # # ─────────────────────────────────────────────────────────────────────────
    # ╚══ end Phase 9C Trade Book Builder ══╝

    run_catalyst_truth_layer(canonical_run_id, stage="post_eil")

    # Phase 9D: McMillan advisory context. This enriches the EIL handoff with
    # IV/GEX, move-vs-theta, and crowd-arrival context only; no gating or sizing.
    try:
        from mcmillan_advisory_layer import enrich_csv as _mcmillan_enrich_csv

        _mcm_eil_csv = (
            cfg.RUNS_DIR
            / canonical_run_id
            / "superbrain"
            / f"eil_enriched_{canonical_run_id}.csv"
        )
        if _mcm_eil_csv.exists():
            _mcm_stats = _mcmillan_enrich_csv(
                _mcm_eil_csv,
                run_id=canonical_run_id,
                base_dir=cfg.BASE_DIR,
                inplace=True,
                write_state=True,
            )
            logger.info(
                "McMillan advisory layer: %d rows enriched | IV/GEX=%s | move/theta=%s | crowd=%s",
                _mcm_stats.get("rows", 0),
                _mcm_stats.get("iv_gex_labels", {}),
                _mcm_stats.get("move_theta_labels", {}),
                _mcm_stats.get("crowd_arrival_states", {}),
            )
            _mcm_execution_csv = (
                cfg.RUNS_DIR
                / canonical_run_id
                / "execution"
                / f"execution_v3_5_{canonical_run_id}.csv"
            )
            if _mcm_execution_csv.exists():
                _mcm_exec_stats = _mcmillan_enrich_csv(
                    _mcm_execution_csv,
                    run_id=canonical_run_id,
                    base_dir=cfg.BASE_DIR,
                    inplace=True,
                    write_state=False,
                )
                logger.info(
                    "McMillan advisory layer: execution CSV enriched | rows=%d",
                    _mcm_exec_stats.get("rows", 0),
                )
        else:
            logger.warning(
                "McMillan advisory layer skipped -- eil_enriched not found: %s",
                _mcm_eil_csv,
            )
    except Exception as _mcm_err:
        logger.warning(
            "McMillan advisory layer failed non-critically -- EOD candidate build continues: %s",
            _mcm_err,
        )

    # ── PHASE 10: EOD Candidate Engine ────────────────────────────────────────
    # Converts the final reconciled execution-authority output into a clean,
    # structured morning_candidates_{run_id}.csv. This is the ONLY file that
    # morning validation reads. EIL remains available for advisory enrichment,
    # but it is not an authority source: using it here bypasses the final
    # capital-permission reconciliation performed by Phase 9.
    # Non-critical — archive runs regardless.
    try:
        from eod_candidate_engine import build_candidate_manifest
        _mv_dir = cfg.RUNS_DIR / canonical_run_id / "morning_validation"
        _mv_dir.mkdir(parents=True, exist_ok=True)
        _eil_csv = cfg.RUNS_DIR / canonical_run_id / "superbrain" / f"eil_enriched_{canonical_run_id}.csv"
        _execution_authority_csv = (
            cfg.RUNS_DIR
            / canonical_run_id
            / "execution"
            / f"execution_v3_5_{canonical_run_id}.csv"
        )
        _wbs_csv = cfg.RUNS_DIR / canonical_run_id / "superbrain" / f"wall_break_scores_{canonical_run_id}.csv"
        _disc_csv = cfg.OUTPUT_DIR / f"discovery_candidates_ultimate_{canonical_run_id}.csv"
        if not _eil_csv.exists():
            # Fallback: superbrain_enriched if EIL output absent
            _eil_csv = cfg.RUNS_DIR / canonical_run_id / "superbrain" / f"superbrain_enriched_{canonical_run_id}.csv"
        if _execution_authority_csv.exists():
            # ── Horizon context: pass horizon summary so morning manifest knows
            # which signals are 1-5D entries vs 6-10D continuations vs monitors.
            _horizon_summary = cfg.RUNS_DIR / canonical_run_id / "horizon" / f"horizon_summary_{canonical_run_id}.json"
            _horizon_kwargs = {}
            if _horizon_summary.exists():
                try:
                    with open(_horizon_summary) as _hf:
                        _horizon_kwargs["horizon_summary"] = json.load(_hf)
                except Exception:
                    pass
            # ── Horizon CSVs: pass 1-5D and 6-10D separately for tiered morning validation
            _h1_csv = cfg.RUNS_DIR / canonical_run_id / "horizon" / f"horizon_1_5d_{canonical_run_id}.csv"
            _h2_csv = cfg.RUNS_DIR / canonical_run_id / "horizon" / f"horizon_6_10d_{canonical_run_id}.csv"
            if _h1_csv.exists():
                _horizon_kwargs["horizon_1_5d_path"] = _h1_csv
            if _h2_csv.exists():
                _horizon_kwargs["horizon_6_10d_path"] = _h2_csv

            # PIPELINE-01 (2026-05-03): Pass vanguard_signals_enriched so EOD engine
            # can backfill rr_underlying and actuarial state fields that are written
            # by discovery/vanguard but not propagated through eil_enriched.
            _van_enriched = cfg.RUNS_DIR / canonical_run_id / "options" / f"vanguard_signals_enriched_{canonical_run_id}.csv"
            if not _van_enriched.exists():
                _van_enriched = cfg.RUNS_DIR / canonical_run_id / "vanguard" / "vanguard_signals.csv"

            _morning_csv_path = _mv_dir / f"morning_candidates_{canonical_run_id}.csv"
            build_candidate_manifest(
                # The builder's legacy parameter name is retained for API
                # compatibility; this path is deliberately the final execution
                # artifact, never the earlier EIL frame.
                eil_path       = _execution_authority_csv,
                # WS2: trigger evidence is already part of the governed
                # execution spine. No late EIL overlay or second calculation.
                trigger_overlay_path = None,
                wbs_path       = _wbs_csv if _wbs_csv.exists() else None,
                discovery_path = _disc_csv if _disc_csv.exists() else None,
                vanguard_path  = _van_enriched if _van_enriched.exists() else None,
                output_path    = _morning_csv_path,
                run_id         = canonical_run_id,
                max_candidates = cfg.MORNING_VALIDATION_MAX_CANDIDATES,
                **_horizon_kwargs,
            )
            # B1 FIX: Join missing live contract fields from OI CSV into morning manifest.
            # The builder is the source of truth, but this safety net must coalesce
            # into the canonical columns. A plain merge with suffixes creates
            # contract_gamma_oi / contract_iv_oi and leaves the real fields blank.
            try:
                import pandas as _pd_b1
                _oi_b1_path = cfg.RUNS_DIR / canonical_run_id / "options" / f"options_intelligence_{canonical_run_id}.csv"
                if _oi_b1_path.exists() and _morning_csv_path.exists():
                    _contract_cols = [
                        "contract_delta", "contract_gamma", "contract_theta", "contract_iv",
                        "contract_bid", "contract_ask", "contract_mid", "contract_spread_pct",
                        "contract_oi", "contract_volume",
                        "contract_repair_action", "alternative_contract_attempts",
                        "alternative_contract_1", "alternative_contract_2", "alternative_contract_3",
                        "alternative_contract_1_score", "alternative_contract_2_score", "alternative_contract_3_score",
                        "alternative_contract_1_reason", "alternative_contract_2_reason", "alternative_contract_3_reason",
                    ]
                    _oi_b1 = _pd_b1.read_csv(_oi_b1_path, low_memory=False)
                    _contract_present = [c for c in _contract_cols if c in _oi_b1.columns]
                    if _contract_present and "ticker" in _oi_b1.columns:
                        _morning_b1 = _pd_b1.read_csv(_morning_csv_path, low_memory=False)
                        for _col in _contract_cols:
                            if _col not in _morning_b1.columns:
                                _morning_b1[_col] = _pd_b1.NA
                        _morning_b1 = _morning_b1.merge(
                            _oi_b1[["ticker"] + _contract_present].drop_duplicates("ticker"),
                            on="ticker", how="left", suffixes=("", "__oi"),
                        )
                        _filled_counts = {}
                        for _col in _contract_present:
                            _oi_col = f"{_col}__oi"
                            if _oi_col not in _morning_b1.columns:
                                continue
                            _target = _morning_b1[_col]
                            _source = _morning_b1[_oi_col]
                            _target_missing = (
                                _target.isna()
                                | _target.astype(str).str.strip().isin(
                                    {"", "nan", "NaN", "None", "NONE", "<NA>", "0", "0.0"}
                                )
                            )
                            _source_present = ~(
                                _source.isna()
                                | _source.astype(str).str.strip().isin({"", "nan", "NaN", "None", "NONE", "<NA>"})
                            )
                            _fill_mask = _target_missing & _source_present
                            if _fill_mask.any():
                                _morning_b1.loc[_fill_mask, _col] = _morning_b1.loc[_fill_mask, _oi_col]
                            _filled_counts[_col] = int(_fill_mask.sum())
                            _morning_b1.drop(columns=[_oi_col], inplace=True)
                        _morning_b1.to_csv(_morning_csv_path, index=False)
                        _visible_counts = {
                            _col: int(
                                (
                                    ~(
                                        _morning_b1[_col].isna()
                                        | _morning_b1[_col].astype(str).str.strip().isin(
                                            {"", "nan", "NaN", "None", "NONE", "<NA>"}
                                        )
                                    )
                                ).sum()
                            )
                            for _col in _contract_cols if _col in _morning_b1.columns
                        }
                        logger.info(
                            "B1 FIX: Coalesced contract handoff fields into morning manifest | filled=%s | visible=%s",
                            _filled_counts,
                            _visible_counts,
                        )
            except Exception as _b1_err:
                logger.warning("B1 FIX: Contract Greek join failed — manifest unchanged: %s", _b1_err)
            # B4 FIX: Include the incremental Layer 3 fields and their
            # canonical cumulative budget in the Morning manifest export.
            # l3_jump_risk_flag is critical — 22 EOD_CANDIDATE_ONLY tickers carry jump risk
            try:
                import pandas as _pd_b4
                from domain.volatility_budget import CANONICAL_VOL_BUDGET_FIELDS as _B4_BUDGET_FIELDS
                if _eil_csv.exists() and _morning_csv_path.exists():
                    _eil_b4 = _pd_b4.read_csv(_eil_csv, low_memory=False)
                    _l3_cols = [c for c in _eil_b4.columns if c.startswith("l3_") or c in _B4_BUDGET_FIELDS]
                    if _l3_cols and "ticker" in _eil_b4.columns:
                        _morning_b4 = _pd_b4.read_csv(_morning_csv_path, low_memory=False)
                        _l3_missing = [c for c in _l3_cols if c not in _morning_b4.columns]
                        if _l3_missing:
                            _morning_b4 = _morning_b4.merge(
                                _eil_b4[["ticker"] + _l3_missing].drop_duplicates("ticker"),
                                on="ticker", how="left",
                            )
                            _morning_b4.to_csv(_morning_csv_path, index=False)
                            logger.info(
                                "B4 FIX: Including %d l3_ GARCH fields in morning manifest: %s",
                                len(_l3_missing), _l3_missing,
                            )
                        else:
                            logger.info(
                                "B4 FIX: All %d l3_ GARCH fields already present in morning manifest",
                                len(_l3_cols),
                            )
            except Exception as _b4_err:
                logger.warning("B4 FIX: l3_ field join failed — manifest unchanged: %s", _b4_err)
            # McMillan safety net: builder should export these directly, but keep
            # EIL as the source of truth if an older candidate path drops columns.
            try:
                import pandas as _pd_mcm
                from mcmillan_advisory_layer import MCMILLAN_FIELDS as _MCMILLAN_FIELDS
                # MCMILLAN_FIELDS covers 11 core fields. The gamma_island detail fields
                # (label, level, distance_pct, source, note) are written by the enricher
                # but absent from MCMILLAN_FIELDS. Include them here so the rescue join
                # covers all 16 McMillan handoff fields without touching the layer module.
                _ALL_MCM_FIELDS = list(_MCMILLAN_FIELDS) + [
                    f for f in [
                        "gamma_island_label", "gamma_island_level",
                        "gamma_island_distance_pct", "gamma_island_source",
                        "gamma_island_note",
                    ] if f not in _MCMILLAN_FIELDS
                ]

                if _eil_csv.exists() and _morning_csv_path.exists():
                    _eil_mcm = _pd_mcm.read_csv(_eil_csv, low_memory=False)
                    _mcm_present = [c for c in _ALL_MCM_FIELDS if c in _eil_mcm.columns]
                    if _mcm_present and "ticker" in _eil_mcm.columns:
                        _morning_mcm = _pd_mcm.read_csv(_morning_csv_path, low_memory=False)
                        for _col in _mcm_present:
                            if _col not in _morning_mcm.columns:
                                _morning_mcm[_col] = _pd_mcm.NA
                        _morning_mcm = _morning_mcm.merge(
                            _eil_mcm[["ticker"] + _mcm_present].drop_duplicates("ticker"),
                            on="ticker",
                            how="left",
                            suffixes=("", "__mcm"),
                        )
                        _mcm_filled = {}
                        for _col in _mcm_present:
                            _src_col = f"{_col}__mcm"
                            if _src_col not in _morning_mcm.columns:
                                continue
                            _target = _morning_mcm[_col]
                            _source = _morning_mcm[_src_col]
                            _target_missing = (
                                _target.isna()
                                | _target.astype(str).str.strip().isin({"", "nan", "NaN", "None", "NONE", "<NA>"})
                            )
                            _source_present = ~(
                                _source.isna()
                                | _source.astype(str).str.strip().isin({"", "nan", "NaN", "None", "NONE", "<NA>"})
                            )
                            _fill_mask = _target_missing & _source_present
                            if _fill_mask.any():
                                _morning_mcm.loc[_fill_mask, _col] = _morning_mcm.loc[_fill_mask, _src_col]
                            _mcm_filled[_col] = int(_fill_mask.sum())
                            _morning_mcm.drop(columns=[_src_col], inplace=True)
                        _morning_mcm.to_csv(_morning_csv_path, index=False)
                        logger.info(
                            "McMillan handoff fields visible in morning manifest | filled=%s",
                            _mcm_filled,
                        )
            except Exception as _mcm_join_err:
                logger.warning(
                    "McMillan handoff join failed -- manifest unchanged: %s",
                    _mcm_join_err,
                )
            # MACRO REDESIGN: Stamp macro_exposure_role and macro_exposure_reason
            # DISPLAY ONLY — these columns must NEVER be read by scoring or execution code
            try:
                import pandas as _pd_exp
                import importlib.util as _exp_ilu
                _exp_script = cfg.SCRIPTS_DIR / "macro_exposure_resolver.py"
                from contracts.macro_feed_lifecycle import legacy_feed_enabled
                if _exp_script.exists() and _morning_csv_path.exists() and legacy_feed_enabled('news'):
                    _exp_spec = _exp_ilu.spec_from_file_location("macro_exposure_resolver", str(_exp_script))
                    _exp_mod  = _exp_ilu.module_from_spec(_exp_spec)
                    _exp_spec.loader.exec_module(_exp_mod)
                    _exp_df = _pd_exp.read_csv(_morning_csv_path, low_memory=False)
                    _exp_df = _exp_mod.enrich_dataframe(
                        _exp_df,
                        macro_path=macro_path,
                        enrichment_path=(find_macro_enrichment_delta(macro_path)
                                         or macro_path.parent / SNAPSHOT_NAME),
                    )
                    _exp_df.to_csv(_morning_csv_path, index=False)
                    _ben = (_exp_df.get("macro_exposure_role") == "BENEFICIARY").sum() if "macro_exposure_role" in _exp_df.columns else 0
                    _vul = (_exp_df.get("macro_exposure_role") == "VULNERABLE").sum() if "macro_exposure_role" in _exp_df.columns else 0
                    logger.info(
                        "MACRO EXPOSURE: stamped role/reason into morning manifest | BENEFICIARY=%d VULNERABLE=%d",
                        _ben, _vul,
                    )
            except Exception as _exp_err:
                logger.warning("MACRO EXPOSURE: resolver failed (non-critical): %s", _exp_err)

            # B3 — Exit Rules Engine
            try:
                import pandas as _pd_exit
                import importlib.util as _exit_ilu
                _exit_script = cfg.SCRIPTS_DIR / "exit_rules_engine.py"
                if _exit_script.exists() and _morning_csv_path.exists():
                    _exit_spec = _exit_ilu.spec_from_file_location("exit_rules_engine", str(_exit_script))
                    _exit_mod  = _exit_ilu.module_from_spec(_exit_spec)
                    _exit_spec.loader.exec_module(_exit_mod)
                    _exit_df = _pd_exit.read_csv(_morning_csv_path, low_memory=False)
                    _exit_df = _exit_mod.enrich_dataframe(_exit_df)
                    _exit_df.to_csv(_morning_csv_path, index=False)
                    _exit_count = int(_exit_df["exit_rule_summary"].notna().sum())
                    logger.info("[EXIT_RULES] %d tickers enriched with exit rules", _exit_count)
            except Exception as _e_exit:
                logger.warning("[EXIT_RULES] enrichment skipped: %s", _e_exit)

            logger.info(
                "✅ Phase 10: EOD candidate manifest written -> morning_candidates_%s.csv",
                canonical_run_id,
            )
        else:
            logger.error(
                "⛔ Phase 10: final execution authority CSV not found — "
                "morning manifest skipped fail-closed: %s",
                _execution_authority_csv,
            )
    except Exception as _eod_err:
        logger.warning("⚠️  Phase 10 (EOD Candidate Engine) failed — pipeline continues. Error: %s", _eod_err)
    # ─────────────────────────────────────────────────────────────────────────

    # ── Write latest.json ─────────────────────────────────────────────────────
    run_market_context_read_only_diagnostics(canonical_run_id, data_mode=_data_mode)

    # Must run after Phase 10 so morning_gate.py auto-resolves to today's
    # run without needing --run_id passed manually. Uses no-BOM UTF-8 write so
    # both Python utf-8-sig and standard utf-8 readers can parse it cleanly.
    try:
        _latest_out = cfg.OUTPUT_DIR / "latest.json"
        _latest_out.parent.mkdir(parents=True, exist_ok=True)
        with open(_latest_out, "w", encoding="utf-8") as _lf:
            json.dump({"run_id": canonical_run_id}, _lf)
        logger.info("✅ latest.json updated → run_id: %s", canonical_run_id)

        # Keep the legacy runs/latest directory truthful.  It is not the
        # authority pointer (latest.json is), but older diagnostics still read
        # scanner_context_latest.json from this location.  Never leave a prior
        # run's scanner payload masquerading as the current run.
        _legacy_latest_dir = cfg.RUNS_DIR / "latest"
        _legacy_latest_dir.mkdir(parents=True, exist_ok=True)
        _canonical_scanner_context = (
            cfg.RUNS_DIR
            / canonical_run_id
            / f"scanner_context_{canonical_run_id}.json"
        )
        _scanner_latest_payload = {
            "run_id": canonical_run_id,
            "available": False,
            "status": "NOT_AVAILABLE_FOR_RUN",
            "tickers": {},
        }
        if _canonical_scanner_context.exists():
            with open(_canonical_scanner_context, "r", encoding="utf-8-sig") as _scf:
                _scanner_latest_payload = json.load(_scf)
            _scanner_latest_payload["run_id"] = canonical_run_id
            _scanner_latest_payload["available"] = True
            _scanner_latest_payload["status"] = "AVAILABLE_FOR_RUN"
        _scanner_latest_payload["pointer_updated_utc"] = datetime.now(timezone.utc).isoformat()
        with open(
            _legacy_latest_dir / "scanner_context_latest.json",
            "w",
            encoding="utf-8",
        ) as _sc_latest:
            json.dump(_scanner_latest_payload, _sc_latest, indent=2)
        with open(
            _legacy_latest_dir / "run_pointer.json",
            "w",
            encoding="utf-8",
        ) as _run_pointer:
            json.dump(
                {
                    "run_id": canonical_run_id,
                    "authoritative_pointer": str(_latest_out),
                    "updated_utc": datetime.now(timezone.utc).isoformat(),
                },
                _run_pointer,
                indent=2,
            )
        logger.info("✅ Legacy runs/latest metadata governed → run_id: %s", canonical_run_id)
    except Exception as _lj_err:
        logger.warning("⚠️  Could not write latest.json: %s", _lj_err)
    # ─────────────────────────────────────────────────────────────────────────

    # ── FIX-INTEGRITY (v3.3): Pipeline Integrity Report ───────────────────────
    # One-file run truth. Read this before trusting any candidate output.
    # Written AFTER Phase 10 (manifest) so all counts are final.
    # EIL block rate read from eil_enriched CSV: ratio of BLOCKED verdicts.
    # Manifest permission: REVIEW_ONLY unless actuarial loaded + horizon present.
    # ──────────────────────────────────────────────────────────────────────────
    try:
        import pandas as _pd_int

        # Collect EIL stats from eil_enriched CSV
        _eil_int_path = cfg.RUNS_DIR / canonical_run_id / "superbrain" / f"eil_enriched_{canonical_run_id}.csv"
        _eil_block_rate = None
        _eil_total      = 0
        _eil_mode       = "UNKNOWN"
        if _eil_int_path.exists():
            try:
                _eil_int_df  = _pd_int.read_csv(_eil_int_path)
                _eil_total   = len(_eil_int_df)
                # PATCH 5: EIL runner writes eil_v3_verdict — old list never matched it
                _verdict_col = next(
                    (c for c in [
                        "eil_v3_verdict", "eil_raw_verdict",
                        "eil_verdict", "verdict", "eil_decision",
                    ] if c in _eil_int_df.columns),
                    None,
                )
                if _verdict_col and _eil_total > 0:
                    _blocked_n = (
                        _eil_int_df[_verdict_col]
                        .fillna("").astype(str).str.upper()
                        .eq("BLOCKED").sum()
                    )
                    _eil_block_rate = round(_blocked_n / _eil_total, 4)
                # PATCH 6: derive eil_eod_mode from the actual EIL output column,
                # not from weekday(). weekday() returns LIVE on a Tuesday EOD run.
                if "eil_data_mode" in _eil_int_df.columns:
                    _mode_counts = (
                        _eil_int_df["eil_data_mode"]
                        .fillna("UNKNOWN").astype(str)
                        .value_counts().to_dict()
                    )
                    _eil_mode = max(_mode_counts, key=_mode_counts.get) if _mode_counts else "UNKNOWN"
            except Exception:
                pass

        # Collect manifest counts from morning_candidates CSV
        _mv_int_path = cfg.RUNS_DIR / canonical_run_id / "morning_validation" / f"morning_candidates_{canonical_run_id}.csv"
        _tier_a = _tier_b = _tier_c = _exec_ready = 0
        if _mv_int_path.exists():
            try:
                _mv_int_df  = _pd_int.read_csv(_mv_int_path)
                _tier_a     = int((_mv_int_df.get("structural_tier", _pd_int.Series()) == "A").sum())
                _tier_b     = int((_mv_int_df.get("structural_tier", _pd_int.Series()) == "B").sum())
                _tier_c     = int((_mv_int_df.get("structural_tier", _pd_int.Series()) == "C").sum())
                _exec_col   = next((c for c in ["eod_candidate_status", "execution_permission", "morning_status"] if c in _mv_int_df.columns), None)
                if _exec_col:
                    _exec_ready = int((_mv_int_df[_exec_col].astype(str).str.contains("EXECUTE|GO|TRIGGER_READY", na=False)).sum())
                if _exec_ready == 0 and "eil_v3_verdict" in _mv_int_df.columns:
                    _exec_ready = int(
                        _mv_int_df["eil_v3_verdict"].astype(str).str.contains("EXECUTE", na=False).sum()
                    )
            except Exception:
                pass

        # Horizon routing present
        _hz_summary_int = cfg.RUNS_DIR / canonical_run_id / "horizon" / f"horizon_summary_{canonical_run_id}.json"
        _horizon_present = _hz_summary_int.exists()

        # Determine manifest permission and final pipeline state
        if not _actuarial_loaded_before_eil and not _horizon_present:
            _manifest_permission = "BLOCKED_ACTUARIAL_AND_HORIZON_MISSING"
            _final_state         = "DEGRADED_DO_NOT_TRADE"
        elif not _macro_normalised_ok:
            _manifest_permission = "REVIEW_ONLY_MACRO_DEGRADED"
            _final_state         = "PREP_DEGRADED_MACRO_MISSING"
        elif not _actuarial_loaded_before_eil:
            _manifest_permission = "REVIEW_ONLY_ACTUARIAL_DEGRADED"
            _final_state         = "PREP_DEGRADED_ACTUARIAL_MISSING"
        elif not _horizon_present:
            _manifest_permission = "REVIEW_ONLY_HORIZON_MISSING"
            _final_state         = "PREP_VALID_HORIZON_MISSING"
        elif _tier_a + _tier_b == 0 and _exec_ready == 0:
            _manifest_permission = "REVIEW_ONLY"
            _final_state         = "PREP_VALID_EXECUTION_PENDING_MORNING"
        elif _exec_ready > 0 and _tier_a + _tier_b == 0:
            _manifest_permission = "MORNING_VALIDATION_REQUIRED"
            _final_state         = "PREP_VALID_EOD_SLATE_PRESENT"
        else:
            _manifest_permission = "MORNING_VALIDATION_REQUIRED"
            _final_state         = "PREP_VALID_TIER_AB_PRESENT"

        # EV-1.5 is visible in run truth but remains non-authoritative. Its
        # health never changes manifest permission during shadow validation.
        _ev3_status_path = (
            cfg.RUNS_DIR / canonical_run_id / "ev3_shadow" /
            f"ev3_shadow_phase_status_{canonical_run_id}.json"
        )
        _ev3_health = "NOT_RUN"
        _ev3_evaluated = 0
        _ev3_evaluation_coverage = 0.0
        _ev3_technical_health = "NOT_RUN"
        _ev3_expected_rejections = {}
        _ev3_expected_contract_rejections = {}
        _ev3_system_defects = {}
        # PHASE_ABSENT: no EV3 status artefact exists for this run at all
        # (the 20260818_040143 case). Distinct from the wrapper's own
        # ZERO_COVERAGE/NO_INPUT states, which require the artefact to
        # exist. This default is overwritten below only if the file exists
        # and reads successfully -- same pattern as _ev3_health/"NOT_RUN".
        _ev3_coverage_health = "PHASE_ABSENT"
        _ev3_dominant_reason_code = None
        _ev3_dominant_reason_count = None
        _ev3_dominant_reason_share = None
        _ev3_production_authority = False
        _ev3_authority_mode = "PHASE_ABSENT"
        if _ev3_status_path.exists():
            try:
                with open(_ev3_status_path, "r", encoding="utf-8") as _ev3_handle:
                    _ev3_status = json.load(_ev3_handle)
                _ev3_health = str(_ev3_status.get("health", "UNKNOWN"))
                _ev3_evaluated = int(_ev3_status.get("rows_evaluated", 0) or 0)
                _ev3_evaluation_coverage = float(_ev3_status.get("evaluation_coverage", 0.0) or 0.0)
                _ev3_technical_health = str(_ev3_status.get("technical_health", "UNKNOWN"))
                _ev3_expected_rejections = dict(_ev3_status.get("expected_market_rejections", {}) or {})
                _ev3_expected_contract_rejections = dict(
                    _ev3_status.get("expected_contract_rejections", {}) or {}
                )
                _ev3_system_defects = dict(_ev3_status.get("system_defects", {}) or {})
                _ev3_coverage_health = str(_ev3_status.get("ev3_coverage_health", "UNKNOWN"))
                _ev3_dominant_reason_code = _ev3_status.get("dominant_reason_code")
                _ev3_dominant_reason_count = _ev3_status.get("dominant_reason_count")
                _ev3_dominant_reason_share = _ev3_status.get("dominant_reason_share")
                _ev3_production_authority = bool(_ev3_status.get("production_authority", False))
                _ev3_authority_mode = str(_ev3_status.get("authority_mode", "PRODUCTION_EVIDENCE_ADVISORY"))
            except Exception as _ev3_status_error:
                _ev3_health = f"STATUS_READ_FAILED:{type(_ev3_status_error).__name__}"

        _integrity = {
            "run_id":                       canonical_run_id,
            "generated_utc":                datetime.now(timezone.utc).isoformat(),
            "actuarial_loaded_before_eil":  _actuarial_loaded_before_eil,
            "actuarial_fill_rate":          _actuarial_fill_rate,
            "horizon_routing_present":      _horizon_present,
            "eil_total_rows":               _eil_total,
            "eil_block_rate":               _eil_block_rate,
            "tier_a_count":                 _tier_a,
            "tier_b_count":                 _tier_b,
            "tier_c_count":                 _tier_c,
            "execution_ready_count":        _exec_ready,
            "manifest_permission":          _manifest_permission,
            "pipeline_technical_health":    (
                "FAILED" if _manifest_permission.startswith("BLOCKED")
                else "DEGRADED" if _manifest_permission.startswith("REVIEW_ONLY")
                else "PASS"
            ),
            "morning_capital_permission":   _manifest_permission,
            "macro_normalised_ok":          _macro_normalised_ok,
            "enrichment_merge_degraded":    _enrichment_merge_degraded,
            "final_pipeline_state":         _final_state,
            "ev3_shadow_health":            _ev3_health,
            "ev3_shadow_rows_evaluated":    _ev3_evaluated,
            "ev3_shadow_evaluation_coverage": _ev3_evaluation_coverage,
            "ev3_technical_health":         _ev3_technical_health,
            "ev3_functional_health":        _ev3_health,
            "ev3_expected_market_rejections": _ev3_expected_rejections,
            "ev3_expected_contract_rejections": _ev3_expected_contract_rejections,
            "ev3_system_defects":           _ev3_system_defects,
            "ev3_coverage_health":          _ev3_coverage_health,
            "ev3_dominant_reason_code":     _ev3_dominant_reason_code,
            "ev3_dominant_reason_count":    _ev3_dominant_reason_count,
            "ev3_dominant_reason_share":    _ev3_dominant_reason_share,
            "ev3_production_authority":     _ev3_production_authority,
            "ev3_authority_mode":           _ev3_authority_mode,
            # PSE and Final Decision are retained as legacy telemetry only.
            # V5 Colab decommissioned — all decision logic is now internal.
            # Phase 9.5 (separate EDE script) was superseded by PSE in EIL runner.
            # Phase 9B (Enhancement Layer) — confirm enhancement_integration.py on disk before re-enabling.
            # Phase 9C (Trade Book Builder) — depends on Phase 9B output; re-enable together.
            "pse_active":                   False,
            "pse_status":                   "RETIRED_IGNORED_MANUAL_SIZING",
            "pse_capital_authority":        "NONE",
            "v5_colab_decommissioned":      True,    # All scoring now internal — no external Colab dependency
            "eil_eod_mode":                 _eil_mode,       # PATCH 6: from actual eil_data_mode column
            "morning_validation_command":   (
                "python intelligent_orchestrator.py --morning "
                f"--run-id {canonical_run_id}"
            ),
            "action_items": {
                "sideways_ranging_gap":         "ACTION — run backfill_actuarial_db to add SIDEWAYS_RANGING as valid actuarial state.",
                "enhancement_layer_9b":         "CONFIRM — check if enhancement_integration.py exists on disk before re-enabling Phase 9B.",
                "trade_book_9c":                "CONFIRM — Phase 9C depends on Phase 9B output. Re-enable both together or neither.",
                "eil_pattern_align":            "RETIRED TELEMETRY — Final Decision fields have no candidate or capital authority.",
            },
        }

        _int_path = cfg.RUNS_DIR / canonical_run_id / f"pipeline_integrity_{canonical_run_id}.json"
        with open(_int_path, "w", encoding="utf-8") as _int_f:
            json.dump(_integrity, _int_f, indent=2)

        logger.info(
            "✅ INTEGRITY REPORT: %s | actuarial_before_eil=%s | fill=%.1f%% | "
            "horizon=%s | block_rate=%s | tiers=A:%d B:%d C:%d | state=%s",
            _int_path.name,
            _actuarial_loaded_before_eil,
            _actuarial_fill_rate * 100,
            _horizon_present,
            f"{_eil_block_rate:.1%}" if _eil_block_rate is not None else "N/A",
            _tier_a, _tier_b, _tier_c,
            _final_state,
        )
        if _manifest_permission.startswith("BLOCKED") or "DEGRADED" in _manifest_permission:
            logger.critical(
                "⛔ MANIFEST PERMISSION: %s — do not treat candidate output as execution-grade.",
                _manifest_permission,
            )
    except Exception as _int_err:
        logger.warning("⚠️  Integrity report failed (non-critical): %s", _int_err)
    # ─────────────────────────────────────────────────────────────────────────

    try:
        from dropoff_audit import build_dropoff_audit

        _dropoff_df = build_dropoff_audit(canonical_run_id, runs_dir=cfg.RUNS_DIR)
        _dropoff_counts = _dropoff_df["dropoff_stage"].value_counts().to_dict() if "dropoff_stage" in _dropoff_df.columns else {}
        logger.info(
            "✅ DROP-OFF AUDIT: dropoff_audit_%s.csv | rows=%d | stages=%s",
            canonical_run_id,
            len(_dropoff_df),
            _dropoff_counts,
        )
    except Exception as _dropoff_err:
        logger.warning("⚠️  Drop-off audit failed (non-critical): %s", _dropoff_err)

    try:
        from contracts.lab_control import write_final_run_manifest, write_final_opportunity_book
        # Build a provisional manifest for Lab rendering.  The authoritative
        # manifest is regenerated after the Lab, handoff audit and UAT report
        # exist so it cannot certify an incomplete artefact set.
        _manifest = write_final_run_manifest(canonical_run_id, cfg.RUNS_DIR, pipeline_mode="EOD")
        logger.info(
            "Provisional run manifest: health=%s next_action=%s tradeable=%s",
            _manifest.get("run_health_score"),
            _manifest.get("next_action"),
            _manifest.get("run_tradeable"),
        )
        try:
            import pandas as _pd_lab_sync
            _mv_dir = cfg.RUNS_DIR / canonical_run_id / "morning_validation"
            _lab_source = _mv_dir / f"morning_candidates_{canonical_run_id}.csv"
            if not _lab_source.exists():
                _lab_source = cfg.RUNS_DIR / canonical_run_id / "superbrain" / f"eil_enriched_{canonical_run_id}.csv"
            if _lab_source.exists():
                _lab_rows = _pd_lab_sync.read_csv(_lab_source, low_memory=False).to_dict("records")
                _lab_book = write_final_opportunity_book(
                    canonical_run_id,
                    _lab_rows,
                    _manifest,
                    cfg.RUNS_DIR,
                    sync_interpreter=False,
                    publish_review=False,  # publish after shared run macro evidence is frozen
                )
                try:
                    from contracts.dynamic_session_contract import DynamicSessionFeatureFlags
                    if DynamicSessionFeatureFlags.from_environment().decision_outcome_ledger:
                        from canonical_data.decision_outcome_ledger import (
                            DecisionOutcomeLedger,
                            candidate_events_from_rows,
                        )

                        _decision_rows = [
                            dict(_row)
                            for _row in (_lab_book.get("rows") or [])
                            if str(_row.get("ticker") or "").strip()
                            and str(_row.get("thesis_id") or "").strip()
                        ]
                        _run_meta_payload = {}
                        _run_meta_path = cfg.RUNS_DIR / canonical_run_id / "run_meta.json"
                        if _run_meta_path.is_file():
                            _run_meta_payload = json.loads(
                                _run_meta_path.read_text(encoding="utf-8-sig")
                            )
                        _dynamic_plan_meta = dict(
                            _run_meta_payload.get("dynamic_plan") or {}
                        )
                        _decision_run_metadata = {
                            "run_condition": (
                                _run_meta_payload.get("run_condition")
                                or _dynamic_plan_meta.get("run_condition")
                            ),
                            "baseline_eligible": _run_meta_payload.get(
                                "baseline_eligible", False
                            ),
                            "baseline_ineligibility_reason": _run_meta_payload.get(
                                "baseline_ineligibility_reason"
                            ),
                            "completed_session": _dynamic_plan_meta.get(
                                "last_completed_session"
                            ),
                            "evidence_cutoff_utc": _dynamic_plan_meta.get(
                                "evidence_cutoff_utc"
                            ),
                        }
                        _decision_ledger_path = (
                            cfg.RUNS_DIR.parent.parent
                            / "canonical"
                            / "decision_outcome_ledger.sqlite"
                        )
                        _decision_events = candidate_events_from_rows(
                            _decision_rows,
                            run_id=canonical_run_id,
                            occurred_at_utc=datetime.now(timezone.utc).isoformat(),
                            decision_stage="EOD_THESIS",
                            run_metadata=_decision_run_metadata,
                        )
                        _decision_ledger = DecisionOutcomeLedger(
                            _decision_ledger_path
                        )
                        _decision_appended = _decision_ledger.append_many(
                            _decision_events
                        )
                        # Output-trust item 8 (ACK 9-10 Oct 2026): a disposition for EVERY surfaced row, with or
                        # without a thesis or contract identity (G2-05: 508 rows were never journalled).
                        from domain.ticker_disposition import disposition_record
                        _recorded_at = datetime.now(timezone.utc).isoformat()
                        _dispositions = [
                            disposition_record(_row, run_id=canonical_run_id, stage="EOD", recorded_at_utc=_recorded_at)
                            for _row in (_lab_book.get("rows") or [])
                            if str(_row.get("ticker") if _row.get("ticker") is not None else "").strip()
                        ]
                        _dispositions_appended = _decision_ledger.append_dispositions(_dispositions)
                        logger.info(
                            "Ticker disposition journal: EOD rows=%d appended=%d (no thesis=%d, no contract=%d)",
                            len(_dispositions), _dispositions_appended,
                            sum(1 for _d in _dispositions if _d["thesis_identity_state"] != "PRESENT"),
                            sum(1 for _d in _dispositions if _d["contract_identity_state"] != "PRESENT"),
                        )
                        logger.info(
                            "DDD Phase 8 decision ledger: EOD=%d appended=%d missing_identity=%d authority=OBSERVATION_ONLY",
                            len(_decision_events),
                            _decision_appended,
                            len(_lab_book.get("rows") or []) - len(_decision_rows),
                        )
                except Exception as _ledger_err:
                    logger.warning(
                        "Decision ledger observation failed without changing EOD authority: %s",
                        _ledger_err,
                    )
                logger.info(
                    "EOD Lab compatibility view written -> %s (Interpreter publication waits for Morning Gate)",
                    _lab_book.get("triage_csv_path"),
                )
        except Exception as _lab_sync_err:
            logger.warning("Lab/Interpreter shared triage view failed (non-critical): %s", _lab_sync_err)
    except Exception as _manifest_err:
        logger.warning("Final run manifest failed (non-critical): %s", _manifest_err)

    # Output-trust item 10.3: the EOD candidates and the Lab book keep every Options row with sound values.
    _options_out = cfg.RUNS_DIR / canonical_run_id / "options" / f"options_intelligence_{canonical_run_id}.csv"
    _eod_out = cfg.RUNS_DIR / canonical_run_id / "morning_validation" / f"morning_candidates_{canonical_run_id}.csv"
    _book_out = cfg.RUNS_DIR / canonical_run_id / "intelligence_lab" / f"final_opportunity_book_{canonical_run_id}.json"
    if not _run_station_inspection(canonical_run_id, "eod", _eod_out, _options_out):
        return False
    if not _run_station_inspection(canonical_run_id, "book", _book_out, _eod_out):
        return False
    # Publication below must use the accepted book, never an earlier in-memory
    # population containing a row just quarantined by the integrity boundary.
    from domain.station_inspection import station_quarantines as _read_run_quarantines
    _run_quarantines = _read_run_quarantines(cfg.RUNS_DIR / canonical_run_id)
    if _run_quarantines:
        run_dropoff_audit_checkpoint(canonical_run_id, 'post_station_quarantine')
    if (isinstance(locals().get('_lab_book'), dict) and _book_out.is_file()
            and any(r['station'] == 'book' for r in _run_quarantines)):
        _accepted_book = json.loads(_book_out.read_text(encoding='utf-8'))
        _lab_book.update(rows=_accepted_book['rows'], candidate_count=_accepted_book['candidate_count'])
        for _accepted_field in ('verdict_counts', 'reconciliation', 'station_quarantine',
                                 'pre_quarantine_source_reconciliation'):
            if _accepted_field in _accepted_book:
                _lab_book[_accepted_field] = _accepted_book[_accepted_field]

    # Retain shared frozen evidence for review/Deep Dive, but Worker 3 itself
    # is decommissioned. No per-ticker contexts, prepared jobs or dispatch.
    try:
        _lab_macro_evidence = materialize_lab_macro_evidence(canonical_run_id)
        logger.info('Lab shared macro evidence frozen; Worker 3 decommissioned (no jobs)')
    except Exception as _lab_macro_error:
        logger.warning(
            "Lab macro evidence unavailable without changing pipeline authority: %s",
            _lab_macro_error,
        )

    # Publish the review only after the shared watched macro packet exists (or
    # its failure is recorded). Publishing before it made every EOD view stale
    # as soon as interpreter_macro_context.json appeared. No decisions rerun.
    try:
        if isinstance(locals().get('_lab_book'), dict):
            from contracts.lab_review_sources import republish_saved_review
            _review_publication = republish_saved_review(
                canonical_run_id, cfg.RUNS_DIR, book=_lab_book,
            )
            _lab_book['review_projection'] = _review_publication
            logger.info('EOD review published after macro handoff: revision=%s rows=%s',
                        _review_publication['revision'], _review_publication['row_count'])
    except Exception as _review_publication_error:
        logger.warning('EOD review publication failed without changing decisions: %s',
                       _review_publication_error)

    # AVS-FIX-001 W3.9: outcome maturation, as its own non-critical stage. It
    # was nested inside the decision-ledger APPEND block, so a failure appending
    # THIS run's candidates also skipped maturation of every candidate from
    # every previous run, which it does not depend on. It also skipped silently
    # whenever the canonical price database was absent.
    run_outcome_maturation_stage(canonical_run_id)

    # The contract audit must run after the Lab book is materialised.  Its Lab
    # checks and the UAT summary otherwise observe a transient missing artefact.
    try:
        from handoff_contract_audit import audit_run as _audit_handoff_contract

        _handoff_audit = _audit_handoff_contract(canonical_run_id, runs_dir=cfg.RUNS_DIR)
        logger.info(
            "HANDOFF CONTRACT AUDIT: handoff_contract_audit_%s.csv | status=%s | fail=%d | warn=%d",
            canonical_run_id,
            _handoff_audit.get("overall_status"),
            _handoff_audit.get("fail_count", 0),
            _handoff_audit.get("warn_count", 0),
        )
    except Exception as _handoff_audit_err:
        logger.warning("Handoff contract audit failed (non-critical): %s", _handoff_audit_err)

    try:
        from uat_audit_report import write_uat_audit_report

        _uat_report = write_uat_audit_report(canonical_run_id, runs_dir=cfg.RUNS_DIR)
        logger.info(
            "UAT AUDIT REPORT: %s",
            _uat_report.get("output_markdown") or _uat_report.get("output_json"),
        )
    except Exception as _uat_report_err:
        logger.warning("UAT audit report failed (non-critical): %s", _uat_report_err)

    try:
        from contracts.lab_control import write_final_run_manifest as _refresh_final_run_manifest

        _manifest = _refresh_final_run_manifest(
            canonical_run_id, cfg.RUNS_DIR, pipeline_mode="EOD"
        )
        logger.info(
            "Final run manifest refreshed after governance audit: health=%s next_action=%s tradeable=%s",
            _manifest.get("run_health_score"),
            _manifest.get("next_action"),
            _manifest.get("run_tradeable"),
        )
    except Exception as _manifest_refresh_err:
        logger.warning("Final run manifest refresh failed (non-critical): %s", _manifest_refresh_err)

    archive_outputs(canonical_run_id)
    prune_old_archives(canonical_run_id)
    prune_old_runs()
    generate_report(summary, canonical_run_id, session_id)

    # ── STAGE 9: Outcome Capture ──────────────────────────────────────────────
    # Scans open positions for auto-detectable exits (expiry, time stop, 80% loss).
    # Fetches current marks from Tastytrade → Polygon → manual CSV fallback.
    # Non-critical — pipeline completes regardless.
    try:
        from outcome_capture import run_outcome_capture
        _oc = run_outcome_capture(dry_run=False)
        logger.info(
            "✅ Stage 9 (Outcome Capture): exits=%d still_open=%d manual_needed=%d",
            _oc.get("exits_detected", 0),
            _oc.get("still_open",     0),
            _oc.get("manual_needed",  0),
        )
    except ImportError:
        logger.debug("outcome_capture not deployed — Stage 9 skipped")
    except Exception as _oc_err:
        logger.warning("⚠️  Stage 9 (Outcome Capture) failed (non-critical): %s", _oc_err)

    # ── STAGE 10: Weekly Intelligence Report (Sundays only) ──────────────────
    # Aggregates closed trades, compares realised vs predicted win rates,
    # and produces prior_adjustment_review.json for STATE_PRIOR_ADJUSTMENTS review.
    # Runs on Sunday evening only — non-critical on other days.
    import datetime as _dt
    if _dt.date.today().weekday() == 6:  # 6 = Sunday
        try:
            from weekly_intelligence_report import run_weekly_report
            _wr = run_weekly_report()
            logger.info(
                "✅ Stage 10 (Weekly Report): week=%s trades=%d win_rate=%.1f%% "
                "buckets_to_review=%d",
                _wr.get("week",            "?"),
                _wr.get("n_trades",        0),
                _wr.get("win_rate",        0) * 100,
                _wr.get("buckets_to_review", 0),
            )
            if _wr.get("buckets_to_review", 0) > 0:
                logger.info(
                    "   ⚠️  %d actuarial bucket(s) diverge >10%% from realised win rate. "
                    "Review prior_adjustment_review.json in data/output/weekly_reports/",
                    _wr["buckets_to_review"],
                )
        except ImportError:
            logger.debug("weekly_intelligence_report not deployed — Stage 10 skipped")
        except Exception as _wr_err:
            logger.warning("⚠️  Stage 10 (Weekly Report) failed (non-critical): %s", _wr_err)

    try:
        _update_run_meta_status(canonical_run_id, "COMPLETED", pipeline_mode="EOD")
    except Exception as _run_meta_error:
        logger.warning("Could not close run_meta.json: %s", _run_meta_error)

    # The compact review watches run_meta.json for its saved timing anchor.
    # Closing metadata after the earlier publication invalidates that revision;
    # explicitly publish again after the last EOD metadata write, never on GET.
    try:
        from contracts.lab_review_sources import republish_saved_review

        _final_review = republish_saved_review(canonical_run_id, cfg.RUNS_DIR)
        logger.info(
            "EOD review finalized after run metadata closed: revision=%s rows=%s",
            _final_review["revision"], _final_review["row_count"],
        )
    except Exception as _final_review_error:
        logger.warning("EOD review final publication failed: %s", _final_review_error)

    # P0-4 (ACK 18 Sep 2026): open tickets keep an exact daily mark before outcomes are scored.
    run_open_record_capture_stage(canonical_run_id, date.fromisoformat(_evidence_session_date))

    # Item 1 (ACK 17 Sep 2026): measure recorded predictions against reality after every
    # completed evening run. Non-critical, observation only.
    run_c12_outcome_scoring_stage(canonical_run_id)
    # Output-trust item 10.4: end-of-line verifier and the five-section scorecard (report only).
    _run_end_of_line_scorecard(canonical_run_id, "evening")

    # Freeze the Interpreter's completed-session parent only after all Evening
    # stages above have returned, immediately before the terminal success
    # marker. Morning may later update the same-run manifest and Lab book.
    # This optional advisory package never changes Evening trading authority.
    try:
        from pipeline_interpreter.interactive_snapshot import publish_eod_snapshot

        _eod_review_receipt = publish_eod_snapshot(cfg.RUNS_DIR / canonical_run_id)
        logger.info(
            "Interpreter EOD review snapshot: run=%s book_sha256=%s",
            canonical_run_id,
            _eod_review_receipt["source_book_sha256"],
        )
    except Exception as _eod_review_error:
        logger.warning(
            "Interpreter EOD review snapshot unavailable; core Evening flow unchanged: %s",
            _eod_review_error,
        )

    logger.info("=" * 80)
    logger.info("✅ EVENING WORKFLOW COMPLETE")
    logger.info("=" * 80)
    logger.info("Next: Run morning validation at 09:45 ET after market open")
    logger.info(
        "Next: python intelligent_orchestrator.py --morning --run-id %s\n",
        canonical_run_id,
    )
    return True


def premarket_workflow(
    run_id: Optional[str] = None,
    run_condition: str = "POSTOPEN_CONTRACT_REFRESH",
) -> bool:
    """
    Morning validation workflow — runs at any time during XNYS market hours
    (preferred pricing start 09:35-09:45 ET; a start outside it is labelled).

    Reads morning_candidates_{run_id}.csv written by the previous evening's
    Phase 10 (EOD Candidate Engine) and scores each candidate against live
    market data (price, VWAP, options quote, IV, volume).

    DESIGN PRINCIPLE: Morning does NOT re-run the full pipeline.
    EOD = structural truth  |  Morning = live execution decision
    """
    # Reject a start outside market hours before catalyst enrichment or other Morning stages.
    from domain.morning_pricing_window import require_morning_pricing_start
    _execution_mode = (
        "PREOPEN_THESIS_CHECK"
        if str(run_condition).upper() == "PREOPEN_THESIS_CHECK"
        else "POSTOPEN_CONTRACT_REFRESH"
    )
    try:
        require_morning_pricing_start(_execution_mode, datetime.now(timezone.utc))
    except (RuntimeError, ValueError, OSError, KeyError) as timing_error:
        logger.error("Morning start refused: %s", timing_error)
        return False

    logger.info("\n" + "=" * 80)
    logger.info("🌅  MORNING VALIDATION — EXECUTION DECISION ENGINE")
    logger.info("    Any time in market hours; preferred start 09:35-09:45 ET; preopen remains thesis-only")
    logger.info("=" * 80 + "\n")

    # PATCH 7: Resolve run_id — CLI run_id wins; latest.json is the fallback.
    # Old code always read latest.json and ignored the supplied run_id parameter.
    if run_id:
        _run_id = str(run_id).strip()
        logger.info("   Using run_id from CLI argument: %s", _run_id)
    else:
        _latest_path = cfg.OUTPUT_DIR / "latest.json"
        try:
            with open(_latest_path, "r", encoding="utf-8-sig") as _f:
                _latest = json.load(_f)
            _run_id = str(_latest.get("run_id", "")).strip()
            if not _run_id:
                logger.error("❌ latest.json has no run_id — run evening workflow first")
                return False
            logger.info("   Using run_id from latest.json: %s", _run_id)
        except Exception as _e:
            logger.error("❌ Cannot read latest.json: %s — run evening workflow first", _e)
            return False

    _mv_dir           = cfg.RUNS_DIR / _run_id / "morning_validation"
    _candidates_path  = _mv_dir / f"morning_candidates_{_run_id}.csv"
    _output_path      = _mv_dir / f"morning_validated_trades_{_run_id}.csv"
    _final_book_path  = cfg.RUNS_DIR / _run_id / "intelligence_lab" / f"final_opportunity_book_{_run_id}.csv"

    if not _candidates_path.exists() and not _final_book_path.exists():
        logger.error(
            "❌ Morning validation input not found.\n"
            "   Expected final opportunity book: %s\n"
            "   Fallback morning candidates: %s\n"
            "   Run the evening workflow to generate it:\n"
            "   python intelligent_orchestrator.py --evening",
            _final_book_path,
            _candidates_path,
        )
        return False

    if not cfg.MORNING_VALIDATION_ENGINE.exists():
        logger.warning("morning_gate.py not found at %s — deploy it before running morning validation", cfg.MORNING_VALIDATION_ENGINE)
        return False

    _mv_dir.mkdir(parents=True, exist_ok=True)

    # FIX 7: Run catalyst truth patch on morning_candidates BEFORE validation.
    # Root cause: catalyst_truth ran before morning_candidates was written (evening),
    # so morning_candidates never received catalyst enrichment. Correct order:
    # write_morning_candidates → run_catalyst_truth → run_morning_validator.
    run_catalyst_truth_layer(_run_id, stage="pre_morning_validation")

    try:
        from morning_gate import run_morning_gate
        results = run_morning_gate(
            run_id=_run_id,
            spread_threshold=25.0,
            execution_mode=_execution_mode,
        )
        go_count    = sum(1 for r in results if r.get("verdict") == "GO")
        flag_count  = sum(1 for r in results if r.get("verdict") == "FLAG")
        block_count = sum(1 for r in results if r.get("verdict") == "BLOCK")
        logger.info(
            "✅ Morning gate complete — %d GO | %d FLAG | %d BLOCK | output: %s",
            go_count, flag_count, block_count, _output_path.name,
        )
        # Mandatory shared finaliser: Phase 11, Intelligence Lab rebuild,
        # canonical byte verification and row reconciliation (legacy sync retired).  The
        # direct morning_gate.py CLI calls this same function, preventing the
        # two supported Morning entry paths from diverging again.
        try:
            from morning_handoff_finalizer import finalize_morning_handoff

            _handoff = finalize_morning_handoff(
                _run_id,
                results,
                runs_dir=cfg.RUNS_DIR,
                sync_interpreter=False,
            )
            logger.info(
                "✅ Morning final handoff — %d rows | %d Lab actionable | %s",
                _handoff.get("lab_rows", 0),
                _handoff.get("lab_actionable", 0),
                _handoff.get("summary_path", "?"),
            )
        except Exception as _handoff_err:
            logger.error(
                "❌ Morning final handoff failed — workflow is incomplete: %s",
                _handoff_err,
                exc_info=True,
            )
            return False

        # Output-trust item 10.4: end-of-line verifier and the five-section scorecard (report only).
        _run_end_of_line_scorecard(_run_id, "morning")
        return True

    except Exception as _mv_err:
        logger.error("❌ Morning validation failed: %s", _mv_err, exc_info=True)
        return False



def enforce_handoff_conflict_guard(run_id: str) -> bool:
    """Downgrade rows where downstream labels contradict committed baton fields."""
    try:
        import pandas as _pd_guard

        _eil_path = cfg.RUNS_DIR / run_id / "superbrain" / f"eil_enriched_{run_id}.csv"
        if not _eil_path.exists():
            logger.warning("handoff_guard: eil_enriched not found -- skipping")
            return not _strict_actuarial_v6_enabled()

        df = _pd_guard.read_csv(_eil_path, low_memory=False)
        if df.empty:
            logger.warning("handoff_guard: eil_enriched is empty -- skipping")
            return not _strict_actuarial_v6_enabled()

        execution_like = {"PROBE", "REDUCED", "EXECUTE", "FULL_EXECUTE", "BUY_NOW", "BUY_SMALL", "GO"}

        def _series(name: str, default=""):
            return df[name] if name in df.columns else _pd_guard.Series(default, index=df.index)

        mode = _series("pse_execution_mode").fillna("").astype(str).str.upper()
        fd = _series("fd_verdict").fillna("").astype(str).str.upper()
        final = _series("thesis_decision").fillna("").astype(str).str.upper()
        exec_mask = mode.isin(execution_like) | fd.isin({"EXECUTE", "EXECUTE_WITH_CAUTION", "GO"}) | final.eq("GO")

        trigger_primary = _series("trigger_primary").fillna("").astype(str).str.upper()
        trigger_quality = _series("trigger_quality").fillna("").astype(str).str.upper()
        # Trigger freshness is actual source-data age.  Structural context such
        # as catalyst_proximity=FAR or days_in_range must never be treated as
        # stale market data.  New runs publish trigger_freshness_state; retain
        # trigger_stale only as a backward-compatible fallback for old runs.
        if "trigger_freshness_state" in df.columns:
            trigger_stale = _series("trigger_freshness_state").fillna("UNKNOWN").astype(str).str.upper().eq("STALE")
        else:
            trigger_stale = _series("trigger_stale", False).fillna(False).astype(str).str.upper().isin({"TRUE", "1", "YES"})
        trigger_missing = trigger_primary.isin({"", "NONE", "NAN"}) | trigger_quality.isin({"", "NONE", "NAN"})

        missing_phase2_fields = [field for field in PHASE2_LAYER2_FIELDS if field not in df.columns]
        phase2_missing = _pd_guard.Series(False, index=df.index)
        if missing_phase2_fields:
            phase2_missing = _pd_guard.Series(True, index=df.index)
            for field in missing_phase2_fields:
                df[field] = None
        else:
            critical_phase2 = [
                "layer2__state_match_method",
                "layer2__sample_size",
                "layer2__sample_confidence_bucket",
                "layer2__confidence_penalty",
                "layer2__probability_verdict",
            ]
            for field in critical_phase2:
                phase2_missing = phase2_missing | df[field].isna() | df[field].astype(str).str.strip().isin({"", "nan", "None"})

        conflict_reasons = []
        for idx in df.index:
            reasons = []
            if bool(exec_mask.loc[idx] and trigger_stale.loc[idx]):
                reasons.append("TRIGGER_DATA_STALE_WITH_EXECUTION_MODE")
            if bool(exec_mask.loc[idx] and trigger_missing.loc[idx]):
                reasons.append("TRIGGER_MISSING_WITH_EXECUTION_MODE")
            if bool(exec_mask.loc[idx] and phase2_missing.loc[idx]):
                reasons.append("PHASE2_BATON_MISSING_WITH_EXECUTION_MODE")
            conflict_reasons.append("|".join(reasons))

        df["handoff_conflict_flags"] = conflict_reasons
        conflict_mask = df["handoff_conflict_flags"].astype(str).str.len() > 0

        if conflict_mask.any():
            df.loc[conflict_mask, "handoff_status"] = "CONFLICT_DETECTED"
            df.loc[conflict_mask, "capital_permission"] = "NO"
            df.loc[conflict_mask, "pse_execution_mode"] = "WATCHLIST"
            df.loc[conflict_mask, "pse_final_size"] = 0.0
            df.loc[conflict_mask, "fd_verdict"] = "WATCHLIST"
            df.loc[conflict_mask, "fd_size"] = 0.0
            if "thesis_decision" in df.columns:
                df.loc[conflict_mask, "thesis_decision"] = "WATCHLIST"
            logger.warning(
                "handoff_guard: downgraded %d conflicting execution-like rows before downstream export",
                int(conflict_mask.sum()),
            )
        else:
            if "handoff_status" not in df.columns:
                df["handoff_status"] = "PASS"
            logger.info("handoff_guard: no execution/baton contradictions detected")

        if missing_phase2_fields:
            logger.warning("handoff_guard: missing Phase 2 fields: %s", missing_phase2_fields)

        # A detected row-level contradiction is not itself a fatal run defect once
        # every execution authority has been quarantined.  Re-evaluate the written
        # authority fields after downgrade and reserve the strict global stop for
        # unresolved capital exposure or a missing governed Phase 2 schema.
        post_mode = _series("pse_execution_mode").fillna("").astype(str).str.upper()
        post_fd = _series("fd_verdict").fillna("").astype(str).str.upper()
        post_final = _series("thesis_decision").fillna("").astype(str).str.upper()
        post_capital = _series("capital_permission").fillna("").astype(str).str.upper()
        post_pse_size = _pd_guard.to_numeric(_series("pse_final_size", 0.0), errors="coerce").fillna(0.0)
        post_fd_size = _pd_guard.to_numeric(_series("fd_size", 0.0), errors="coerce").fillna(0.0)
        unresolved_mask = conflict_mask & (
            post_mode.isin(execution_like)
            | post_fd.isin({"EXECUTE", "EXECUTE_WITH_CAUTION", "GO"})
            | post_final.eq("GO")
            | post_capital.isin({"YES", "GO", "EXECUTE", "TRUE", "1"})
            | post_pse_size.gt(0.0)
            | post_fd_size.gt(0.0)
        )

        df.to_csv(_eil_path, index=False)
        if _strict_actuarial_v6_enabled() and (unresolved_mask.any() or missing_phase2_fields):
            logger.error("STRICT ACTUARIAL V6: handoff guard blocked downstream execution.")
            return False
        if conflict_mask.any():
            logger.info(
                "handoff_guard: %d conflicts safely quarantined; downstream export may continue",
                int(conflict_mask.sum()),
            )
        return True
    except Exception as _guard_err:
        logger.warning("handoff_guard failed -- %s", _guard_err)
        return not _strict_actuarial_v6_enabled()


def inject_actuarial_into_eil_csv(run_id: str) -> None:
    """
    Post-EIL actuarial injection (v3.1 FIX).

    EIL subprocess builds actuarial_map from package JSONs at runtime.
    Guard condition: pkg["actuarial"].get("enriched_by") must be truthy.
    Phase 8.5 writes enriched_by on exact/fallback match — this should work.

    However, the subprocess log shows "Actuarial map empty" despite Phase 8.5
    confirming 1296 exact + 168 fallback matches. Root cause: the subprocess
    reads packages but actuarial_map stays empty — possible timing, path, or
    encoding issue in the subprocess context.

    This function runs AFTER EIL completes in the orchestrator process (not subprocess),
    reads packages directly, and stamps actuarial_* columns into eil_enriched.
    This is authoritative — it runs in the same process as Phase 8.5 and uses
    the same base_dir, so package paths are guaranteed correct.

    Idempotent: if actuarial cols already present and non-null, skips.
    """
    try:
        import glob as _glob
        import pandas as _pd_act

        _pkg_dir     = cfg.RUNS_DIR / run_id / "packages"
        _eil_path    = cfg.RUNS_DIR / run_id / "superbrain" / f"eil_enriched_{run_id}.csv"

        if not _eil_path.exists():
            logger.warning("inject_actuarial: eil_enriched not found — skipping")
            return
        # AVS-PKG-002 P3: the actuarial pass's own ledger is the source; packages are the fallback.
        from contracts.enrichment_ledger import ledger_path, load_actuarial_map
        if not _pkg_dir.exists() and not ledger_path(cfg.RUNS_DIR / run_id, "actuarial").exists():
            logger.warning("inject_actuarial: neither actuarial ledger nor packages dir found — skipping")
            return
        actuarial_map = load_actuarial_map(cfg.RUNS_DIR / run_id)

        if not actuarial_map:
            logger.warning(
                "inject_actuarial: no packages with enriched_by found — "
                "Phase 8.5 may not have run or packages are unreadable"
            )
            return

        logger.info("inject_actuarial: loaded %d packages with actuarial data", len(actuarial_map))

        # Load eil_enriched
        _eil_df = _pd_act.read_csv(_eil_path, low_memory=False)

        # Check if already injected and non-null
        _act_col = "actuarial_win_rate_10d"
        if _act_col in _eil_df.columns and _eil_df[_act_col].notna().sum() > len(_eil_df) * 0.5:
            logger.info("inject_actuarial: actuarial cols already populated — skipping")
            return

        # Map of output_col → actuarial dict key
        _ACT_MAP = [
            ("actuarial_win_rate_10d",      "win_rate_10d"),
            ("actuarial_efficiency_10d",    "efficiency_10d"),
            ("actuarial_expected_move_10d", "expected_move_10d"),
            ("actuarial_risk_10d",          "risk_10d"),
            ("actuarial_penalty",           "penalty_multiplier"),
            ("actuarial_valid",             "valid"),
            ("actuarial_depth",             "fallback_depth"),
            ("actuarial_sample",            "sample_size"),
            ("actuarial_no_match",          "no_match"),
            # Flat aliases for EDE secondary lookup
            ("win_rate_10d",                "win_rate_10d"),
            ("efficiency_10d",              "efficiency_10d"),
            ("expected_move_10d",           "expected_move_10d"),
            # ── V2 Signal Intelligence fields (Sprint 3) ──────────────────────
            # These flow from actuarial_query Stage 0 → ActuarialOutcomes
            # → Vanguard packages → actuarial_map → eil_enriched CSV
            # → _enrich_row_for_ev() → ev_inputs_from_row() → EVEngineV2
            # → PSE _regime_multiplier() → pse_signal_type in output row
            ("actuarial_signal_type",           "signal_type"),
            ("actuarial_momentum_tier",         "momentum_tier"),
            ("actuarial_forward_momentum_conf", "forward_momentum_confidence"),
            ("actuarial_phase_v2",              "phase_v2"),
            ("actuarial_momentum_bucket",       "momentum_bucket"),
            ("actuarial_location_bucket",       "location_bucket"),
            # ── 9-dim match dimension pass-through (2026-05-20) ──────────────
            # These fields are used by actuarial_query MATCH_EXACT_DIMS for
            # higher-precision historical matching. Promoting them into
            # eil_enriched lets downstream audit tools verify which dim
            # values drove the match.
            ("actuarial_wyckoff_phase_bucket",  "wyckoff_phase_bucket"),
            ("actuarial_trend_maturity",        "trend_maturity"),
            ("actuarial_iv_regime",             "iv_regime"),
            ("actuarial_crabel_state",          "crabel_state"),
            ("actuarial_horizon_bucket",        "horizon_bucket"),
            ("actuarial_volume_bucket",         "volume_bucket"),
        ] + [(field, field) for field in PHASE2_LAYER2_FIELDS]

        _eil_df["ticker_upper"] = _eil_df["ticker"].str.strip().str.upper()
        _patched = 0

        for _out_col, _act_key in _ACT_MAP:
            if _out_col not in _eil_df.columns:
                _eil_df[_out_col] = None

        for _idx, _row in _eil_df.iterrows():
            _t = _row.get("ticker_upper", "")
            if _t in actuarial_map:
                _act = actuarial_map[_t]
                _phase2_baton = _act.get("phase2_baton")
                if isinstance(_phase2_baton, dict):
                    _act = {**_phase2_baton, **_act}
                for _out_col, _act_key in _ACT_MAP:
                    _val = _act.get(_act_key)
                    if _val is not None:
                        _eil_df.at[_idx, _out_col] = _val
                _patched += 1

        _eil_df = _eil_df.drop(columns=["ticker_upper"], errors="ignore")
        _eil_df.to_csv(_eil_path, index=False)

        _filled = _eil_df["actuarial_win_rate_10d"].notna().sum()
        logger.info(
            "✅ inject_actuarial: %d rows patched | actuarial_win_rate_10d filled=%d/%d → %s",
            _patched, _filled, len(_eil_df), _eil_path.name
        )

    except Exception as e:
        logger.warning("inject_actuarial: failed (non-critical) — %s", e)

# ============================================================ CLI =============

def configure_cds_runtime_for_orchestrator(environment=None, base_dir=None):
    """Activate the governed CDS-2 contract for production CLI workflows.

    ``python intelligent_orchestrator.py --evening`` and ``--morning`` are the
    production entrypoints.  Defaults are applied here so every subprocess
    inherits write-through/canonical-read settings even when no batch wrapper is
    used.  Explicit environment values are preserved for controlled rollback.
    """
    env = os.environ if environment is None else environment
    root = Path(base_dir) if base_dir is not None else cfg.BASE_DIR
    env.setdefault("AVSHUNTER_CANONICAL_DATA_ENABLED", "1")
    env.setdefault("AVSHUNTER_CANONICAL_WRITE_THROUGH", "1")
    env.setdefault("AVSHUNTER_CDS2_OHLCV_MODE", "ACTIVE")
    env.setdefault("AVSHUNTER_STRICT_ACTUARIAL_V6", "1")
    env.setdefault("AVSHUNTER_MACRO_CORE_REQUIRED", "0")
    env.setdefault("AVSHUNTER_REQUIRE_SECTOR_ALIGNMENT", "false")
    # CDS-3 Packages and Options acquisition are production-governed. Explicit
    # environment values remain the rollback switch for controlled diagnosis.
    env.setdefault("AVSHUNTER_STAGE_GATING_ENFORCED", "1")
    env.setdefault(
        "AVSHUNTER_HISTORICAL_PRICE_DB",
        str(root / "data" / "canonical" / "historical_prices.sqlite"),
    )

    from canonical_data.feature_flags import CanonicalFeatureFlags

    flags = CanonicalFeatureFlags.from_environment(env)
    return {
        "enabled": flags.enabled,
        "write_through": flags.write_through,
        "ohlcv_mode": flags.ohlcv_mode,
        "stage_gating_enforced": flags.stage_gating_enforced,
        "database_path": env["AVSHUNTER_HISTORICAL_PRICE_DB"],
    }

def main() -> None:
    parser = argparse.ArgumentParser(description="AVSHUNTER Intelligent Orchestrator v3.1")

    parser.add_argument(
        "--run-id",
        dest="run_id",
        default=None,
        help="Optional run identifier e.g. 20260215_120000. Auto-generated if omitted.",
    )
    parser.add_argument("--evening",   action="store_true", help="Build a thesis from the last completed XNYS session (safe to invoke at any time)")
    parser.add_argument("--morning",   action="store_true", help="Run morning validation at 09:45 ET (live data scoring against EOD candidates)")
    parser.add_argument("--premarket", action="store_true", help="[DEPRECATED] Use --morning instead")
    parser.add_argument("--auto", action="store_true", help="Resolve and execute the governed run-anytime action (feature-flagged)")
    parser.add_argument("--finalise", action="store_true", help="Explicitly finalise provider-confirmed completed-session data (feature-flagged)")
    parser.add_argument("--live-proving", action="store_true",
                        help="ACK 8 Oct 2026: label the run LIVE_PROVING - used and measured, kept out of model fitting; "
                             "deviations (uncommitted code, non-completed-session quotes) are recorded")
    parser.add_argument("--replay", action="store_true", help="Resolve an offline research replay plan; live execution is not permitted")
    parser.add_argument("--plan-only", action="store_true", help="Print the dynamic RunPlan without provider calls or filesystem changes")
    parser.add_argument("--as-of-utc", default=None, help="Timezone-aware ISO-8601 dispatcher clock; intended for deterministic replay/testing")
    parser.add_argument("--provider-session-finalised", action="store_true", help="Confirm the provider has published the completed current session")
    parser.add_argument("--force",     action="store_true", help="[DEPRECATED] Retained for CLI compatibility; cannot override Session Authority")
    parser.add_argument(
        "--data-mode",
        choices=["AUTO", "EOD", "LATEST"],
        default="AUTO",
        help=(
            "Evidence policy for thesis preparation. AUTO (default) and EOD use the "
            "last completed XNYS session at any invocation time. LATEST appends a "
            "labelled current-session snapshot for review and cannot acquire completed "
            "thesis authority."
        ),
    )

    # NEW: Dynamic universe gates
    parser.add_argument("--min_universe", type=int, default=1000,
                        help="Hard minimum tickers required (FAIL below this). Default: 1000")
    parser.add_argument("--target_universe", type=int, default=6500,
                        help="Soft target ticker count (WARN below this in AUTO). Default: 6500")
    parser.add_argument("--universe_gate_mode", choices=["HARD", "SOFT", "AUTO"], default="AUTO",
                        help="HARD=enforce target; SOFT=enforce min only; AUTO=min fails, target warns (recommended)")
    parser.add_argument(
        "--universe",
        default=None,
        help=(
            "Override universe file for test/research runs. "
            "Provide a CSV with a 'ticker' header column. "
            "Example: data\\\\universe\\\\test_universe_50.csv"
        ),
    )
    parser.add_argument(
        "--cds-startup-self-test",
        action="store_true",
        help=argparse.SUPPRESS,
    )

    args = parser.parse_args()

    from contracts.dynamic_session_contract import (
        DynamicSessionFeatureFlags,
        governed_runtime_profile_summary,
    )

    runtime_profile = governed_runtime_profile_summary()
    runtime_flags = DynamicSessionFeatureFlags.from_environment()
    logger.info(
        "DDD runtime profile: release=%s status=%s sha256=%s auto=%s",
        runtime_profile.get("release_id"),
        runtime_profile.get("status"),
        str(runtime_profile.get("sha256") or "")[:16],
        runtime_flags.auto_dispatcher,
    )

    dynamic_requested = args.auto or args.finalise or args.replay or args.plan_only
    if args.evening or args.morning or args.premarket or args.auto or args.finalise:
        if args.plan_only:
            cds_runtime = None
        else:
            cds_runtime = configure_cds_runtime_for_orchestrator()
    else:
        cds_runtime = None
    if cds_runtime is not None:
        logger.info(
            "CDS-2 orchestrator runtime: enabled=%s write_through=%s mode=%s",
            cds_runtime["enabled"],
            cds_runtime["write_through"],
            cds_runtime["ohlcv_mode"],
        )
        logger.info("CDS-2 canonical database: %s", cds_runtime["database_path"])
        logger.info(
            "CDS-3 stage gating: %s",
            "ENFORCED" if cds_runtime["stage_gating_enforced"] else "SHADOW",
        )
        if not cds_runtime["enabled"] or not cds_runtime["write_through"]:
            logger.warning(
                "CDS-2 write-through is explicitly disabled by the environment."
            )
        if args.cds_startup_self_test:
            child_check = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    (
                        "from canonical_data.feature_flags import CanonicalFeatureFlags; "
                        "f=CanonicalFeatureFlags.from_environment(); "
                        "raise SystemExit(0 if f.enabled and f.write_through "
                        "and f.ohlcv_mode == 'ACTIVE' else 3)"
                    ),
                ],
                cwd=str(cfg.BASE_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                check=False,
            )
            if child_check.returncode != 0:
                logger.error(
                    "CDS-2 child-process inheritance self-test: FAIL %s",
                    child_check.stdout.strip(),
                )
                sys.exit(3)
            logger.info("CDS-2 child-process inheritance self-test: PASS")
            logger.info("CDS-2 orchestrator startup self-test: PASS")
            sys.exit(0)

    if dynamic_requested or runtime_flags.plan_engine:
        from orchestrator.dynamic_dispatcher import (
            execute_dispatch_plan,
            operator_summary,
            persist_dispatch_plan,
            requested_action_from_cli,
            resolve_dispatch_plan,
        )

        try:
            requested_action = requested_action_from_cli(
                evening=args.evening,
                morning=args.morning,
                premarket=args.premarket,
                auto=args.auto,
                finalise=args.finalise,
                replay=args.replay,
            )
            if args.as_of_utc:
                raw_as_of = args.as_of_utc.strip().replace("Z", "+00:00")
                as_of_utc = datetime.fromisoformat(raw_as_of)
                if as_of_utc.tzinfo is None:
                    raise ValueError("--as-of-utc must include a timezone")
                as_of_utc = as_of_utc.astimezone(timezone.utc)
            else:
                as_of_utc = datetime.now(timezone.utc)
            if requested_action.value == "AUTO" and args.data_mode == "LATEST":
                raise ValueError("AUTO production dispatch cannot use research-only LATEST data mode")
            # AVS-FIX-001 W0.6 (QT-D12). On the dynamic path the data mode is
            # not the operator's to choose: the resolved plan pins the evidence
            # cutoff and the completed session, and the evening callback below
            # always passes data_mode="AUTO". A --data-mode the operator typed
            # was silently discarded, which reads as "honoured" in a log. Say
            # plainly that it is ignored, and why.
            if args.data_mode and str(args.data_mode).upper() != "AUTO":
                logger.warning(
                    "--data-mode=%s is ignored on the dynamic dispatch path: the "
                    "resolved run plan pins the evidence cutoff and completed "
                    "session, so the data mode is derived (AUTO), never chosen. "
                    "It still applies to the legacy --evening path.",
                    args.data_mode,
                )
            from orchestrator.production_eligibility import code_identity_reasons, warn_production_eligibility
            _dispatch_code_identity = _git_baseline_identity()
            plan, selected_thesis = resolve_dispatch_plan(
                output_dir=cfg.OUTPUT_DIR,
                requested_action=requested_action,
                as_of_utc=as_of_utc,
                run_id=args.run_id,
                provider_session_finalised=args.provider_session_finalised,
                # G2-01 (verification 20261008_220129): the dispatcher carries ACK's --live-proving to the plan.
                operator_mode=("LIVE_PROVING" if args.live_proving else
                               "FORCE" if args.force else ("REPLAY" if args.replay else "STANDARD")),
                code_dirty=bool(code_identity_reasons(_dispatch_code_identity)),
            )
            logger.info(operator_summary(plan, selected_thesis))
            if args.plan_only:
                print(json.dumps(plan.to_dict(), indent=2, sort_keys=True))
                success = True
            else:
                warn_production_eligibility(
                    _dispatch_code_identity, operator_mode=plan.operator_mode,
                    run_kind=os.getenv("AVSHUNTER_RUN_KIND", "PRODUCTION"), action=plan.resolved_action,
                )
                flags = runtime_flags
                if not flags.plan_engine:
                    raise RuntimeError("dynamic plan execution requires AVSHUNTER_DYNAMIC_PLAN_ENABLED=1")
                if requested_action.value == "AUTO" and not flags.auto_dispatcher:
                    raise RuntimeError("AUTO dispatch requires AVSHUNTER_DYNAMIC_AUTO_ENABLED=1")
                if plan.resolved_action == "BUILD_THESIS" and not flags.completed_thesis_builder:
                    raise RuntimeError("thesis build requires AVSHUNTER_DYNAMIC_THESIS_ENABLED=1")
                if plan.resolved_action == "VALIDATE" and not flags.validation_gate:
                    raise RuntimeError("validation requires AVSHUNTER_DYNAMIC_VALIDATION_ENABLED=1")
                if plan.resolved_action == "FINALISE":
                    if not args.provider_session_finalised:
                        raise RuntimeError("FINALISE requires --provider-session-finalised")
                    if not flags.completed_thesis_builder or not flags.profile_lifecycle:
                        raise RuntimeError("FINALISE requires dynamic thesis and profile lifecycle flags")
                if plan.resolved_action == "REPLAY":
                    raise RuntimeError("REPLAY is research-only and must use the offline replay runner")
                plan_path, inserted = persist_dispatch_plan(
                    plan,
                    output_dir=cfg.OUTPUT_DIR,
                    plan_store_path=cfg.BASE_DIR / "data" / "canonical" / "run_plans.sqlite",
                )
                logger.info(
                    "Dynamic plan persisted before execution: %s (%s)",
                    plan_path,
                    "new" if inserted else "idempotent reuse",
                )

                def _run_evening(planned):
                    built = evening_workflow(
                        run_id=planned.pipeline_run_id,
                        min_universe=args.min_universe,
                        target_universe=args.target_universe,
                        universe_gate_mode=args.universe_gate_mode,
                        force=args.force,
                        universe_override=Path(args.universe).resolve() if args.universe else None,
                        data_mode="AUTO",
                        as_of_utc=datetime.fromisoformat(
                            planned.as_of_utc.replace("Z", "+00:00")
                        ),
                        evidence_session_date=planned.last_completed_session,
                        run_plan=planned,
                        live_proving=args.live_proving,
                        code_identity=_dispatch_code_identity,
                    )
                    if not built:
                        return False
                    if planned.resolved_action == "BUILD_THESIS":
                        _record_dynamic_thesis_receipt(planned)
                    return True

                def _build_thesis(planned):
                    return _run_evening(planned)

                def _finalise(planned):
                    assert_finalise_preconditions(
                        planned,
                        accepted_thesis=selected_thesis,
                        provider_session_finalised=args.provider_session_finalised,
                    )
                    return _run_evening(planned)

                callbacks = {
                    "BUILD_THESIS": _build_thesis,
                    "FINALISE": _finalise,
                    "VALIDATE": lambda planned: premarket_workflow(
                        run_id=planned.pipeline_run_id,
                        run_condition=planned.run_condition,
                    ),
                }
                dispatch = execute_dispatch_plan(plan, callbacks=callbacks)
                logger.info("Dynamic dispatcher: %s", dispatch.message)
                success = dispatch.success
        except Exception as dynamic_error:
            logger.error("Dynamic dispatcher failed closed: %s", dynamic_error)
            success = False
    elif args.evening:
        success = evening_workflow(
            run_id=args.run_id,
            min_universe=args.min_universe,
            target_universe=args.target_universe,
            universe_gate_mode=args.universe_gate_mode,
            force=args.force,
            universe_override=Path(args.universe).resolve() if args.universe else None,
            data_mode=args.data_mode,
            live_proving=args.live_proving,
        )
    elif args.morning or args.premarket:
        if args.premarket:
            logger.warning("⚠️  --premarket is deprecated. Use --morning instead.")
        success = premarket_workflow(run_id=args.run_id)
    else:
        logger.error("Must specify --evening, --morning or --auto")
        logger.error("  python intelligent_orchestrator.py --evening")
        logger.error("  python intelligent_orchestrator.py --morning")
        success = False

    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()

# CONTRACT-REPAIR-ALT-001: Morning manifest coalesces repair alternatives from options intelligence.
