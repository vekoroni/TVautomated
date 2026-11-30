#!/usr/bin/env python3
"""
AVSHUNTER — Automated Macro JSON Builder
=========================================
Single-request macro synthesis with local token and USD accounting.

Reads Colab output CSVs from dropbox/market_data/ and calls the
Anthropic API once with current evidence and the required output contract.
Writes macro_intelligence_latest.json directly to dropbox/macro/.

USAGE
-----
  # Run after moving Colab CSVs to dropbox/market_data/
  python build_macro_json.py

  # Force rebuild even if JSON is fresh
  python build_macro_json.py --force

  # Dry run — shows what would be sent, does not call API
  python build_macro_json.py --dry-run

WHAT IT DOES
------------
1. Scans dropbox/market_data/ for the latest Colab CSVs
2. Builds a structured data payload from those files
3. Calls Claude claude-sonnet-4-6 once: evidence, analysis rules and strict JSON contract
4. Validates the JSON against macro_contract_v1_0 required fields
5. Writes macro_intelligence_latest.json to dropbox/macro/
6. Publishes byte-identical compatibility views to data/macro/ and the
   Pipeline Interpreter input folder

DEPLOY
------
  Copy to: C:\\Users\\ACKVerissimo\\AVSHUNTER-Intelligence\\
  Run from: AVSHUNTER-Intelligence venv
"""

import os
import sys
import json
import glob
import csv
import argparse
import logging
import re
from pathlib import Path
from datetime import datetime, timezone

import anthropic
from anthropic_runtime_config import workspace_id as configured_workspace_id

from contracts.us_money_index_contract import (
    attach_us_money_index,
    load_us_money_index_sidecar,
)
from contracts.macro_prompt_projection import compact_context
from contracts.macro_file_contract import (
    GEX_BY_STRIKE_FILENAME,
    GEX_MANIFEST_FILENAME,
    GEX_PROXY_FILENAME,
    market_data_directory_from_dropbox,
)
from canonical_data.macro_input_manifest import publish_macro_input_manifest
from canonical_data.macro_packet_archive import archive_macro_packet
from canonical_data.macro_publication import publish_macro_projections
from domain.macro_input_governance import (
    MACRO_AUTHORITY,
    MacroInputContractError,
    build_macro_input_manifest,
    build_macro_prompt_context,
    validate_manifest_lineage,
)
from scripts.macro_quant_packet import build_macro_quant_packet

# ============================================================
# CONFIG
# ============================================================
BASE_DIR    = Path(__file__).resolve().parent
DROPBOX_DIR = BASE_DIR / "dropbox"
MARKET_DIR  = market_data_directory_from_dropbox(DROPBOX_DIR)
MACRO_DIR   = DROPBOX_DIR / "macro"
PIPELINE_MACRO_DIR = BASE_DIR / "data" / "macro"

OUTPUT_FILENAME = "macro_intelligence_latest.json"
MODEL           = "claude-sonnet-4-6"

# The complete packet is ~20.6k chars (~8k tokens). At 8,000 every run on 8 Oct 2026 stopped at
# max_tokens mid-object and depended on the syntax repair regenerating it; 16,000 keeps 2x room.
# Invalid JSON fails closed; no automatic paid rewrite.
MSG3_TOKENS = 16000

FRESH_HOURS = 6  # skip rebuild if JSON is less than N hours old
USSLIND_MAX_AGE_DAYS = 180  # monthly leading index; older observations are unusable

# ============================================================
# LOGGING
# ============================================================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
log = logging.getLogger("MACRO-BUILDER")

# ============================================================
# REQUIRED FIELDS — macro_contract_v1_0
# ============================================================
REQUIRED_FIELDS = [
    # Top-level required fields
    "contract_version",
    "regime_state",
    "dir_bias",
    "vol_mode",
    "risk_on_off_switch",
    "liquidity_pulse",
    "regime_drift_status",
    "macro_conviction",
    "as_of_utc",
    "report_date",
    "net_liquidity_score",
    "vix_regime_score",
    "macro_momentum_score",
    "regime_label",
    "vix_spot",
    "size_multiplier",
    "horizon_routing",
    # extras fields — pipeline _flatten_macro walks all nested dicts
    "conviction_score",    # extras.conviction_score — same as macro_conviction
    "vix_contango",        # extras.vix_contango — VIX3M minus VIX9D
    "volatility_mode",     # extras.volatility_mode — alias for vol_mode
    "liquidity_status",    # extras.liquidity_status — alias for liquidity_pulse
    "predictability_score",# extras.predictability_score
    # removed: "execution_bias"  — dead field, no pipeline consumer
    # removed: "risk_on_switch"  — duplicate of top-level risk_on_off_switch
    # removed: "sector_tilt" (top-level string) — redundant with sector_rotation.sector_bias_map
    # ── SECTOR ROTATION (v1.1 contract extension) ─────────────────────────
    # sector_rotation block — required for per-ticker sector alignment
    # pipeline reads sector_rotation.sector_bias_map keyed by GICS sector
]

# Required keys within the sector_rotation block
SECTOR_ROTATION_REQUIRED_KEYS = [
    "strongest_sectors",
    "weakest_sectors",
    "sector_bias_map",
    "rotation_signal",
]

PIPELINE_ALIASES = {
    "risk_on_off_switch": "risk_on_switch",
    "vol_mode":           "volatility_mode",
    "liquidity_pulse":    "liquidity_status",
}

# ============================================================
# DATA LOADER
# ============================================================

FILE_SPECS = [
    ("report_json",        "report_*.json",                      True),
    # The exact capture-shaped glob cannot collide with
    # macro_series_threshold_flags.csv.
    ("macro_csv",          "macro_????????_??????.csv",          True),
    ("forward_bias_csv",   "forward_bias_*.csv",                 True),
    ("liquidity_csv",      "avshunter_liquidity_monitor.csv",    False),
    ("fung_hsieh_csv",     "avshunter_macro_filter_summary.csv", False),
    ("regime_model_csv",   "avshunter_daily_macro_regime.csv",   False),
    ("vix_engine_csv",     "avshunter_vix_engine*.csv",          False),
    ("macro_master_csv",   "avsh_macro_master.csv",              False),
    ("fred_master_csv",    "avshunter_fred_master.csv",          False),
    # M-05 (P1): avshunter_gex_by_strike.csv is written ONLY on success, so it
    # VANISHES on failure — the builder saw absence and imputed, while
    # avshunter_gex_proxy.csv sat there stating Regime: MISSING explicitly.
    # The proxy summary is the canonical feed and is always written.
    ("gex_proxy_csv",      GEX_PROXY_FILENAME,                    False),
    ("gex_by_strike_csv",  GEX_BY_STRIKE_FILENAME,                False),
    ("gex_manifest_json",  GEX_MANIFEST_FILENAME,                 False),
    ("threshold_flags_csv","macro_series_threshold_flags.csv",   False),
    ("regime_json",        "avshunter_regime.json",              False),
    ("us_indices_csv",     "us_indices_cash_*.csv",              False),
    ("global_indices_csv", "global_indices_*.csv",               False),
    ("sectors_csv",        "sectors_*.csv",                      False),
    ("vol_dollar_csv",     "vol_dollar_*.csv",                   False),
    ("fx_csv",             "fx_spot_*.csv",                      False),
    ("bonds_csv",          "bonds_etf_*.csv",                    False),
    ("metals_csv",         "metals_etf_*.csv",                   False),
    ("energy_csv",         "energy_etf_*.csv",                   False),
    ("equity_csv",         "equity_etf_*.csv",                   False),
    ("agriculture_csv",    "agriculture_etf_*.csv",              False),
    ("breadth_csv",        "breadth_rsp_spy.csv",                False),
    ("collection_validation_csv", "collection_validation_*.csv", False),
    ("vix_term_dxy_csv",   "vix_term_dxy_snapshot.csv",          False),
    ("vol_complex_csv",    "vol_complex_*.csv",                  False),
    # Market intelligence L-06: what happened since the last US close (futures, pre-market,
    # overnight VIX, FX, Asia, Europe, 08:30 prints). Display only; copied into extras.overnight.
    ("overnight_json",     "overnight_????????_??????.json",     False),
    ("macro_module_contract_json", "macro_module_contract.json", False),
    ("fred_series_manifest_csv", "avshunter_fred_series_manifest.csv", False),
]

FILE_SPEC_KEYS = [key for key, _, _ in FILE_SPECS]


def find_latest_file(directory: Path, pattern: str):
    matches = sorted(
        directory.glob(pattern),
        key=lambda p: p.stat().st_mtime,
        reverse=True
    )
    return matches[0] if matches else None


def _load_existing_macro(output_path: Path) -> dict:
    if not output_path.exists():
        return {}
    try:
        with open(output_path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as e:
        log.warning("Existing macro JSON could not be read for update mode: %s", e)
        return {}


def _load_input_file(path: Path):
    if path.suffix == ".json":
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    with open(path, encoding="utf-8") as f:
        return f.read()


def check_date_consistency(payload: dict) -> None:
    dates = {}
    for key, text in payload.get("data", {}).items():
        if not isinstance(text, str):
            continue
        try:
            rows = list(csv.DictReader(text.splitlines()))
        except Exception:
            continue
        if rows and "Date" in rows[-1] and rows[-1].get("Date"):
            dates[key] = rows[-1]["Date"]

    if len(set(dates.values())) > 1:
        sorted_dates = sorted(set(dates.values()), reverse=True)
        newest = sorted_dates[0]
        oldest = sorted_dates[-1]
        log.warning("DATE MISMATCH across input files:")
        for key, date in sorted(dates.items(), key=lambda x: x[1], reverse=True):
            marker = "<- NEWEST" if date == newest else ("<- OLDEST" if date == oldest else "")
            log.warning("  %-30s %s %s", key, date, marker)
        log.warning("Proceeding with newest date. Verify stale files are intentional.")
    else:
        log.info(
            "Date consistency: all files agree on %s",
            next(iter(dates.values())) if dates else "unknown",
        )


def load_data_payload(market_dir: Path, update_keys=None, prior_macro: dict | None = None) -> dict:
    update_key_set = set(update_keys or [])
    gex_keys = {"gex_proxy_csv", "gex_by_strike_csv", "gex_manifest_json"}
    # GEX is one governed publication. A partial refresh of one component must
    # always reload and revalidate all three components.
    if update_key_set.intersection(gex_keys):
        update_key_set.update(gex_keys)
    partial_mode = bool(update_key_set)
    prior_macro = prior_macro or {}
    payload = {
        "loaded_at":    datetime.now(timezone.utc).isoformat(),
        "files_found":  [],
        "files_missing":[],
        "files_found_by_key": {},
        "update_mode":  "PARTIAL" if partial_mode else "FULL",
        "update_keys":  sorted(update_key_set),
        "data":         {}
    }

    if partial_mode:
        if not prior_macro:
            raise RuntimeError("--update requires an existing macro_intelligence_latest.json prior")
        payload["data"]["prior_macro_json"] = prior_macro
        log.info("Partial update mode: prior macro JSON loaded; disk refresh keys=%s", ",".join(sorted(update_key_set)))

    for key, pattern, required in FILE_SPECS:
        if partial_mode and key not in update_key_set:
            payload["files_missing"].append(f"{key}:using_prior_macro_json")
            continue
        path = find_latest_file(market_dir, pattern)
        if path:
            try:
                payload["data"][key] = _load_input_file(path)
                payload["files_found"].append(path.name)
                payload["files_found_by_key"][key] = str(path)
                log.info("  Loaded: %s", path.name)
            except Exception as e:
                log.warning("  Failed to load %s: %s", path.name, e)
                if required and not partial_mode:
                    raise RuntimeError(f"Required file {pattern} failed: {e}")
        else:
            if required and not partial_mode:
                raise RuntimeError(
                    f"Required file not found: {pattern}\n"
                    f"  Ensure Colab v5.3 has run and CSVs are in: {market_dir}"
                )
            payload["files_missing"].append(pattern)

    check_date_consistency(payload)
    manifest_paths = dict(payload["files_found_by_key"])
    if partial_mode:
        prior_manifest = (
            prior_macro.get("_builder_metadata", {}).get("input_manifest")
            if isinstance(prior_macro, dict) else None
        )
        if prior_manifest:
            lineage = validate_manifest_lineage(prior_manifest)
            if not lineage["valid"]:
                raise RuntimeError(
                    "partial macro update rejected because prior input lineage changed: "
                    + "|".join(lineage["errors"])
                )
            for entry in prior_manifest.get("entries", []):
                manifest_paths.setdefault(str(entry.get("key") or ""), str(entry.get("path") or ""))
    try:
        payload["input_manifest"] = build_macro_input_manifest(
            manifest_paths,
            [item for item in payload["files_missing"] if ":using_prior_macro_json" not in item],
            data=payload["data"],
        )
    except MacroInputContractError as error:
        raise RuntimeError(f"macro input governance failed closed: {error}") from error
    if payload["input_manifest"]["gex_validation"]["status"] != "VALIDATED":
        # The failed publication is retained by hash in the manifest/evidence
        # archive, but its rows must never reach the model or numeric override.
        payload["data"].pop("gex_proxy_csv", None)
        payload["data"].pop("gex_by_strike_csv", None)
        log.warning(
            "GEX unavailable: %s; publishing other macro domains without GEX numbers",
            payload["input_manifest"]["gex_validation"]["status"],
        )
    log.info("Payload: %d files loaded, %d optional missing",
             len(payload["files_found"]), len(payload["files_missing"]))
    return payload


def current_usmi_prompt_view(packet: dict, *, audit=None) -> dict:
    from contracts.macro_prompt_policy import usmi_view
    return usmi_view(packet,audit=audit)

def format_data_for_prompt(payload: dict) -> str:
    from contracts.macro_prompt_projection import compact_context, deduplicate, encode, columnar_records
    data = payload["data"]
    audit=[]
    document = {"authority": "ADVISORY_ONLY",
                "instructions": "must not replace canonical market-data values; missing remains missing. "
                "Exact duplicate subtrees use backward JSON-pointer $ref references within this document. An outer defs/document envelope stores shared evidence in defs; resolve references before interpreting record tables. Record tables use lossless columns_and_rows arrays, or indexed_records with string column indices as row keys; absent cells remain absent, null stays null.",
                "projection": "Full original evidence remains archived; omitted fields are explicitly named."}
    if "prior_macro_json" in data:
        document["PRIOR MACRO JSON"] = data["prior_macro_json"]
    if "measured_overlay" in data:
        # S7 (ACK D-1/D-2): our measured value wins for the same series; the GPT value is shown beside it.
        document["MEASURED OVERLAY (OUR MEASURED VALUE WINS FOR THE SAME SERIES)"] = data["measured_overlay"]
    v3 = {k: data[k] for k in ("v3_news_narrative", "v3_event_calendar") if k in data}
    if v3 or payload.get("v3_research_status"):
        # v3 phase 2a (ACK 28 Nov 2026): v3 research ranks above the older feeds it supersedes; the documents are in
        # the governed context below under their own keys.
        document["V3 RESEARCH PRECEDENCE"] = {
            "rule": "Where a v3 research input below is present, it supersedes the older research inputs it names "
                    "(US Money Index, news enrichment, economic events) where they overlap. Each input keeps its own "
                    "time and status; a STALE or MISSING input is said so, never treated as current or neutral. "
                    "v3 carries no market values: our measured data and the measured overlay give every number.",
            "status": payload.get("v3_research_status"),
            "inputs": {k: {f: v.get(f) for f in ("status", "age_hours", "generated_at_utc", "run_id", "lineage",
                                                 "supersedes", "file", "sha256")} for k, v in v3.items()}}
    if "us_money_index_advisory" in data:
        advisory = current_usmi_prompt_view(data["us_money_index_advisory"],audit=audit)
        document["US MONEY INDEX CONSOLIDATED ADVISORY"] = advisory
    if payload.get("input_manifest"):
        document["GOVERNED MACRO INPUT CONTEXT"] = compact_context(build_macro_prompt_context(payload),audit=audit)
    else:
        document["inputs"] = {k: v for k, v in data.items() if k not in ("us_money_index_advisory", "prior_macro_json", "measured_overlay")}
    if payload.get('update_mode', 'FULL') == 'FULL':
        from macro_board.full_narrative_handoff import prompt_contract
        document['MACRO NARRATIVE DRAFT CONTRACT'] = prompt_contract(payload.get('input_manifest') or {})
    from contracts.macro_prompt_policy import VERSION,digest,policy
    payload['prompt_projection_audit']={'policy_version':VERSION,'policy_sha256':digest(policy()),
        'analysis_as_of_utc':payload.get('loaded_at'),'input_manifest_sha256':(payload.get('input_manifest') or {}).get('manifest_sha256'),
        'measured_overlay_sha256':(data.get('measured_overlay') or {}).get('overlay_sha256'),
        'omissions':audit}
    return "AUTHORITY: ADVISORY_ONLY\n" + encode(deduplicate(columnar_records(document)))


# ============================================================
# PROMPT RULES — consolidated into one request
# ============================================================

PROMPT_1_SYSTEM = """AVSHUNTER MACRO MODULE — SESSION INITIALISATION
Version: macro_contract_v1_0 | Mode: Ultra-Conservative, Verified-Data

You are AVSHUNTER MACRO MODULE v2.7 operating as a structured data extraction engine. Your sole purpose in this session is to read the attached data and produce a macro analysis that terminates in a strict JSON object matching the schema provided.

OPERATING RULES — READ BEFORE ANYTHING ELSE:
1. Work ONLY from data provided in this session. Do NOT assume, hallucinate, or infer external values.
2. Every derived metric must be labelled: CONFIRMED (from data), ASSUMPTION (inferred from related data), or MISSING (not present — do not fabricate).
3. Each label carries a confidence score 0–100.
4. If regime or directional bias is genuinely unclear, output WAIT / REDUCED_SIZE rather than forcing a narrative.
5. When CSV data and JSON report conflict, CSV is primary. Call out every conflict explicitly.
6. Focus exclusively on US macro and US-listed equities/options.
7. Use precise British English throughout.

DATA SOURCES IN THIS SESSION:
- PRIMARY: Colab-exported report JSON (Market Intelligence v5.3) and CSV files — treat as ground truth for all numeric series.
- All FRED indicators, VIX term structure, sector ETFs, forward bias, and liquidity data are from these sources.

Acknowledge receipt of these rules and confirm you are ready for the data pass."""


def build_prompt_2(data_str: str) -> str:
    return f"""DATA PASS — Full macro analysis

The following data has been extracted from today's Colab run:

{data_str}

---

Perform the full macro analysis across these blocks:

BLOCK 0 — DATA INTEGRITY AUDIT
List every CONFIRMED, ASSUMPTION, and MISSING field. Flag any conflicts between sources.

BLOCK 1 — VOLATILITY REGIME
VIX spot, VIX9D, VIX3M, VVIX. Term structure shape (CONTANGO/BACKWARDATION/FLAT).
vol_mode: COMPRESSED_CONTANGO_LOW_VOL | SHALLOW_CONTANGO | ELEVATED_CAUTION | HIGH_STRESS | FEAR_MODE

BLOCK 2 — REGIME STATE
Overall: RISK_ON | RISK_OFF | TRANSITIONAL | NEUTRAL | CRISIS
Sub-classify TRANSITIONAL as: TRANSITIONAL_BULLISH | TRANSITIONAL_BEARISH | TRANSITIONAL_NEUTRAL
Growth, inflation, policy assessment.

BLOCK 3 — DIRECTIONAL BIAS
dir_bias for 1-5D and 6-10D horizons from forward_bias data.
BULLISH | MILDLY_BULLISH | NEUTRAL | MILDLY_BEARISH | BEARISH

BLOCK 4 — LIQUIDITY CONDITIONS
WALCL regime, RRP level, SOFR-FF spread, TGA direction.
liquidity_pulse: EXPANDING | STABLE | CONTRACTING | STRESS | FLAT

BLOCK 5 — RATES AND CREDIT
2Y/10Y spread, yield curve signal, credit spreads (HY OAS, IG OAS).
rates_impulse: EASY | NEUTRAL | RESTRICTIVE_HOLD | TIGHTENING

BLOCK 6 — SECTOR TILT AND ROTATION
Best and worst performing sectors by 30d change. Which sectors have macro permission.
sector_tilt field value.

Additionally, produce a structured sector_rotation block with EXACTLY these fields:
- strongest_sectors: array of GICS sector names receiving macro tailwind (e.g. ["Energy", "Materials"])
- weakest_sectors: array of GICS sector names facing macro headwind (e.g. ["Information Technology"])
- sector_bias_map: object keyed by GICS sector name (full name, not ETF ticker) with values:
  TAILWIND | NEUTRAL | HEADWIND | MIXED
  Cover ALL 11 GICS sectors: Information Technology, Health Care, Financials, Consumer Discretionary,
  Consumer Staples, Industrials, Energy, Materials, Real Estate, Communication Services, Utilities
- rotation_signal: enum string describing the rotation theme e.g.:
  RISK_OFF_GROWTH_TO_VALUE | RISK_ON_GROWTH_MOMENTUM | DEFENSIVE_ROTATION | COMMODITY_ROTATION |
  SECTOR_NEUTRAL | MIXED_SIGNALS

BLOCK 7 — RISK SIGNALS AND CONVICTION
Gold, credit, treasury, VIX, dollar, copper, crude signals.
Fung-Hsieh factor dashboard accuracy (sets macro_filter: GO or NO_GO).
IMPORTANT: macro_filter=NO_GO is a SIZE MODIFIER only (effective_size = size_multiplier * 0.7x).
It is NOT a hard execution gate. Direction ABSTAINS. Individual ticker verdicts are NOT blocked.
macro_conviction score 0.0-1.0.

BLOCK 8 — POSITION SIZING AND HORIZON ROUTING
position_size_multiplier for 1-5D and 6-10D based on regime and conviction.
horizon_routing block with action, size_multiplier, bias per bucket.
Put permissions based on VIX threshold.

BLOCK 9 - PIPELINE DATA QUALITY AND SOURCE AUTHORITY
State which fields are CONFIRMED from CSV/JSON source data, which are ASSUMPTION, and which remain MISSING.
CSV source data is primary when it conflicts with report JSON. Specifically validate VIX9D, VIX3M, VVIX,
HY/IG credit spreads, GEX, LEI/USSLIND quarantine state, XLC sector ETF coverage, and yield-curve dates.
Resolved conflicts must be labelled RESOLVED with the CSV source named. Active gaps must be labelled ACTIVE.

After completing all 9 blocks, confirm MACRO ANALYSIS COMPLETE and await finalisation instruction."""


PROMPT_3 = """MACRO COMPLETE

Produce the final macro_intelligence_latest.json. Output ONLY the raw JSON object — no markdown fences, no preamble, no explanation. The JSON must:

1. Match macro_contract_v1_0 schema exactly
2. Include ALL of these required top-level fields — this is the exact
   schema the pipeline expects. Missing fields will cause pre-flight to fail:
   - contract_version: "macro_contract_v1_0"
   - regime_state
   - dir_bias
   - trend_energy
   - usd_state
   - rates_impulse
   - liquidity_pulse
   - regime_drift_status
   - macro_conviction (float 0.0-1.0)
   - vol_mode
   - risk_on_off_switch
   - notes (rationale string)
   - as_of_utc (ISO format)
   - report_date (YYYY-MM-DD)
   - source: "avshunter_macro_module_v2_7"
   - net_liquidity_score (float 0.0-1.0 — WALCL+RRP+TGA combined score)
   - vix_regime_score (float 0.0-1.0 — derived from VIX term structure)
   - gex_regime_score (float 0.0-1.0 — gamma exposure regime, default 0.5 if unavailable)
   - macro_momentum_score (float 0.0-1.0)
   - regime_label (string — same as regime_state)
   - regime_probability (float 0.0-1.0)
   - vix_spot (float)
   - macro_filter (string — from Fung-Hsieh: GO or NO_GO. When NO_GO: SIZE MODIFIER only — effective_size = size_multiplier * 0.7x. Direction ABSTAINS. NOT a hard execution gate. Individual ticker verdicts are NOT blocked.)
   - sector_lead (JSON array of strings e.g. ["XLK","QQQ","XLY"])
   - sector_avoid (JSON array of strings e.g. ["XLE","XLV"])
   - size_multiplier (float — overall position size multiplier e.g. 0.75)
   - trigger_required (boolean — true when conviction < 0.70)
   - horizon_routing (object — REQUIRED buckets: 1_5d, 6_10d, 11_20d. Each bucket must include bias, bullish_prob_pct, engine_mode, action, size_multiplier, block_conditions)
   - sector_rotation (object — REQUIRED for per-ticker sector alignment. Must contain:
       strongest_sectors: array e.g. ["Energy", "Materials"]
       weakest_sectors:   array e.g. ["Information Technology"]
       rotation_signal:   string e.g. "RISK_OFF_GROWTH_TO_VALUE"
       sector_bias_map:   object — FULL GICS sector names as keys, TAILWIND|NEUTRAL|HEADWIND|MIXED as values.
                          Must cover ALL 11 GICS sectors: Information Technology, Health Care,
                          Financials, Consumer Discretionary, Consumer Staples, Industrials,
                          Energy, Materials, Real Estate, Communication Services, Utilities)

3. Include an extras block containing ALL of these fields — the pipeline validator
   walks extras and will REJECT the JSON if any are missing:
   - generated_by: "AVSHUNTER_MACRO_MODULE_V2_7"
   - report_date (YYYY-MM-DD)
   - as_of_utc (ISO format)
   - conviction_score (float — MUST equal macro_conviction exactly e.g. 0.63)
   - liquidity_status (string — e.g. NEUTRAL_FLAT, EXPANDING, CONTRACTING)
   - volatility_mode (string — same as top-level vol_mode)
   - vix_contango (float — VIX3M minus VIX9D spread e.g. 0.128. Negative = backwardation)
   - vix_term_regime (string — SHALLOW_CONTANGO, CONTANGO, BACKWARDATION)
   - vix_spot (float)
   - vix_5d_avg (float)
   - vvix (float — vol of vol)
   - sector_bias (string — e.g. "XLK_LEAD_LONG_QQQ_LEAD_LONG_XLY_LONG_XLE_AVOID")
   - macro_notes (string — concise regime summary)
   - predictability_score (integer 0-100 — same as macro_conviction × 100)
   - forward_bias_layers (object with layer scores: tech, vix_term, cross_asset, vol_regime, mean_rev, trend, macro — each with score, direction, note)
   - conflict_flags (array of strings — data conflicts and warnings)
   - execution_rules (object — per horizon execution guidance)
   - rates (object with fed_funds, sofr, t10y, t2y, curve_2y10y, spread_signal)
   - volatility (object with regime, signal, vix_spot, vix9d, vix3m, spread)
   - liquidity (object with regime, signal, level, trend, walcl_change, rrp_level)
   - inflation (object with regime, cpi_mom, ppi_mom, pce_trend)
   - growth (object with regime, industrial_production_change_pct, jobless_claims_change_pct)
   - yield_curve (object with 2y10y value, state, recession_probability)
   - macro_regime (object with regime_state, growth, inflation, policy, confidence)
   - risk_assessment (object with market_risk, macro_risk, curve_risk, signal_risk, combined_score, recommendation)
   - risk_signals (object with gold_signal, credit_signal, treasury_signal, vix_signal, dollar_signal, copper_signal, crude_signal)
   - futures_bias (object — per-instrument directional bias for ES/SPY, NQ/QQQ, RTY/IWM)
   - put_gate (object with current_permission, unblock_conditions, recommended_structure)
   - horizon_routing (object with REQUIRED buckets 1_5d, 6_10d, 11_20d — each with bias, bullish_prob_pct, engine_mode, action, size_multiplier, block_conditions)

4. Use pipeline-compatible vocabulary:
   regime_state:       RISK_ON | RISK_OFF | TRANSITIONAL | TRANSITIONAL_BULLISH | TRANSITIONAL_BEARISH | NEUTRAL | CRISIS
   dir_bias:           BULLISH | MILDLY_BULLISH | NEUTRAL | MILDLY_BEARISH | BEARISH | SELECTIVE_BULLISH_*
   vol_mode:           COMPRESSED_CONTANGO_LOW_VOL | SHALLOW_CONTANGO | ELEVATED_CAUTION | HIGH_STRESS | FEAR_MODE
   risk_on_off_switch: RISK_ON | SELECTIVE_RISK_ON | SELECTIVE_RISK_ON_REDUCED_SIZE | RISK_OFF | RISK_OFF_NEAR_TERM
   liquidity_pulse:    EXPANDING | STABLE | CONTRACTING | STRESS | FLAT

If the input includes MACRO NARRATIVE DRAFT CONTRACT, also return the separate
macro_narrative_draft block it specifies. That block is research-only and is
removed before legacy packet validation. It must not change the legacy fields,
grant approval, select contracts, or judge/rank/filter pipeline tickers.
Output the JSON now. Raw object only."""


# ============================================================
# API CALLER — single synthesis request
# ============================================================

def _anthropic_client() -> anthropic.Anthropic:
    """Create a workspace-scoped Anthropic client from explicit configuration.

    Anthropic requires ``anthropic-workspace-id`` for API keys that are not
    themselves workspace-scoped.  The workspace identity is configuration and
    must never be guessed, discovered through an extra request, or hard-coded
    into production source.
    """
    workspace_id = configured_workspace_id()

    log.info("Anthropic workspace scope: configured")
    return anthropic.Anthropic(
        default_headers={"anthropic-workspace-id": workspace_id}, max_retries=0
    )


def _response_text(response) -> str:
    """Join every Anthropic text block instead of assuming block zero."""
    return "".join(
        str(getattr(block, "text", ""))
        for block in getattr(response, "content", ())
        if getattr(block, "text", None) is not None
    )


def _clean_json_response(raw: str) -> str:
    """Remove transport decoration without changing JSON field content."""
    cleaned = str(raw or "").lstrip("\ufeff").strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    # Accept harmless provider prose outside one complete object.  Never try
    # to manufacture a missing brace or repair field values locally.
    if not cleaned.startswith("{") or not cleaned.endswith("}"):
        first, last = cleaned.find("{"), cleaned.rfind("}")
        if first >= 0 and last > first:
            cleaned = cleaned[first:last + 1]
    return cleaned


class MacroSynthesisResponse(dict):
    """Parsed legacy-compatible mapping with an out-of-band exact text capture."""
    def __init__(self, parsed, raw_text):
        super().__init__(parsed)
        self.raw_text = raw_text


def _parse_macro_response(raw: str) -> dict:
    parsed = json.loads(_clean_json_response(raw))
    if not isinstance(parsed, dict):
        raise ValueError("macro API response must be one JSON object")
    return MacroSynthesisResponse(parsed, raw)


def _json_error_context(raw: str, error: json.JSONDecodeError, radius: int = 180) -> str:
    cleaned = _clean_json_response(raw)
    start, end = max(0, error.pos - radius), min(len(cleaned), error.pos + radius)
    excerpt = cleaned[start:end].replace("\r", "\\r").replace("\n", "\\n")
    return f"chars[{start}:{end}]={excerpt}"

def build_synthesis_request(data_str: str) -> dict:
    system = PROMPT_1_SYSTEM.split("Acknowledge receipt")[0]
    analysis = build_prompt_2("").split("Perform the full macro analysis", 1)[1]
    analysis = analysis.split("After completing all 9 blocks", 1)[0]
    request = {"model": MODEL, "max_tokens": MSG3_TOKENS,
               "system": system + "\nPerform the analysis internally. Return only the final JSON.",
               "messages": [{"role": "user", "content": data_str +
                   "\nAnalyse all blocks internally:" + analysis + "\n" + PROMPT_3}]}
    from contracts.macro_prompt_policy import enforce_request_budget
    enforce_request_budget(request)
    return request


def call_macro_api(data_str: str, dry_run: bool = False) -> dict:
    from contracts.macro_api_cost import budgeted_message
    request = build_synthesis_request(data_str)
    if dry_run:
        log.info("[DRY RUN] One synthesis request, %d UTF-8 bytes; no API or budget reservation",
                 len(json.dumps(request, ensure_ascii=False).encode()))
        return {}
    response = budgeted_message(BASE_DIR, 'MACRO_SYNTHESIS', request, _anthropic_client)
    raw = _response_text(response)
    if getattr(response, "stop_reason", None) == "max_tokens":
        raise RuntimeError("macro packet truncated at the output limit; no automatic paid repair")
    try:
        parsed = _parse_macro_response(raw)
        parsed.provider_metadata = {'response_id': getattr(response, 'id', None),
                                    'request_id': getattr(response, '_request_id', None),
                                    'model': getattr(response, 'model', None),
                                    'stop_reason': getattr(response, 'stop_reason', None)}
        return parsed
    except (json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError("Invalid macro JSON; no automatic paid repair: " + str(exc)) from exc


# ============================================================
# DETERMINISTIC MARKET DATA OVERRIDES
# ============================================================

def _csv_rows(text: str) -> list[dict]:
    if not text:
        return []
    try:
        return [dict(r) for r in csv.DictReader(text.splitlines())]
    except Exception:
        return []


def _latest_row(text: str) -> dict:
    rows = [r for r in _csv_rows(text) if any(str(v or "").strip() for v in r.values())]
    return rows[-1] if rows else {}


def _fx_symbol(row: dict) -> str:
    raw = _first_present(row, "ticker", "Ticker", "symbol", "Symbol", "name", "Name")
    return re.sub(r"[^A-Z]", "", str(raw or "").upper())


def _source_timestamp(payload: dict, key: str) -> str:
    """Extract a capture timestamp from the governed source filename when needed."""
    source = str(payload.get("files_found_by_key", {}).get(key) or "")
    match = re.search(r"(20\d{6})[_-]?(\d{6})", Path(source).name)
    if not match:
        return ""
    try:
        parsed = datetime.strptime("".join(match.groups()), "%Y%m%d%H%M%S")
    except ValueError:
        return ""
    # The capture filename does not declare a timezone. Preserve its wall-clock
    # value without inventing a UTC offset; provider/collector metadata can
    # supply an authoritative offset when the capture contract is extended.
    return parsed.isoformat()


def _pct_change(newer: float | None, older: float | None) -> float | None:
    if newer is None or older in (None, 0):
        return None
    return round((newer / older - 1.0) * 100.0, 6)


def _extract_usd_jpy(payload: dict) -> dict:
    """Resolve USD/JPY deterministically from captured FX, then FRED.

    ``fx_spot_*.csv`` is the primary observation. The FRED ``DEXJPUS`` series
    is a dated fallback and is already denominated as Japanese yen per US
    dollar, i.e. the numeric USD/JPY quote used by the desk.
    """
    data = payload.get("data", {})
    for row in reversed(_csv_rows(data.get("fx_csv", ""))):
        if _fx_symbol(row) not in {"USDJPY", "CUSDJPY"}:
            continue
        data_status = str(_first_present(
            row, "data_status", "Data_Status", "status", "Status"
        ) or "").strip().upper()
        if data_status in {"NO_DATA", "ERROR", "UNAVAILABLE", "MISSING", "INVALID"}:
            continue
        value = _safe_float(_first_present(
            row, "current_price", "Current_Price", "price", "Price", "close", "Close", "value", "Value"
        ))
        if value is None or value <= 0:
            continue
        return {
            "usd_jpy": value,
            "change_1d_pct": _safe_float(_first_present(
                row, "daily_pct", "change_1d_pct", "Change_1D_Pct", "pct_change_1d"
            )),
            "change_5d_pct": _safe_float(_first_present(
                row, "weekly_pct", "change_5d_pct", "Change_5D_Pct", "pct_change_5d"
            )),
            "as_of": str(_first_present(
                row, "as_of", "As_Of", "obs_date", "observation_date",
                "timestamp", "Timestamp", "Date", "date"
            ) or _source_timestamp(payload, "fx_csv")),
            "source": Path(str(payload.get("files_found_by_key", {}).get("fx_csv") or "fx_spot_*.csv")).name,
            "source_field": "C:USDJPY.current_price",
            "evidence_status": "OBSERVED_CAPTURE",
        }

    observations: list[tuple[str, float]] = []
    for row in _csv_rows(data.get("fred_master_csv", "")):
        value = _safe_float(_first_present(row, "DEXJPUS", "USDJPY", "USD_JPY"))
        if value is None or value <= 0:
            continue
        source_date = str(_first_present(
            row, "Date", "DATE", "date", "observation_date", "Unnamed: 0", ""
        ) or "")
        observations.append((source_date, value))
    if observations:
        source_date, value = observations[-1]
        prior_1d = observations[-2][1] if len(observations) >= 2 else None
        prior_5d = observations[-6][1] if len(observations) >= 6 else None
        return {
            "usd_jpy": value,
            "change_1d_pct": _pct_change(value, prior_1d),
            "change_5d_pct": _pct_change(value, prior_5d),
            "as_of": source_date,
            "source": Path(str(payload.get("files_found_by_key", {}).get(
                "fred_master_csv"
            ) or "avshunter_fred_master.csv")).name,
            "source_field": "DEXJPUS",
            "evidence_status": "SOURCE_RELEASED",
        }

    return {
        "usd_jpy": None,
        "change_1d_pct": None,
        "change_5d_pct": None,
        "as_of": "",
        "source": "",
        "source_field": "",
        "evidence_status": "MISSING",
    }


def _safe_float(value, default=None):
    try:
        text = str(value).strip()
        if text == "" or text.lower() in {"none", "nan", "null"}:
            return default
        return float(text)
    except Exception:
        return default


def _first_present(row: dict, *keys: str):
    """Return the first non-empty value across current and legacy column names."""
    for key in keys:
        value = row.get(key)
        if value is not None and str(value).strip() != "":
            return value
    return None


def _select_gex_primary(rows: list[dict]) -> dict:
    """Select the canonical GEX row without depending on CSV row order.

    SPY is the macro GEX authority.  The v4 feed can publish both a live and a
    historical SPY row, so choose a usable live observation first, then a
    usable historical observation.  If neither is OK, retain the newest SPY
    diagnostic row so downstream coverage logic can correctly expose MISSING
    data.  The non-SPY fallback preserves compatibility with legacy files that
    did not contain SPY.
    """
    populated = [
        row for row in rows
        if isinstance(row, dict)
        and any(str(value or "").strip() for value in row.values())
    ]
    if not populated:
        return {}

    spy_rows = [
        row for row in populated
        if str(row.get("Ticker", "")).strip().upper() == "SPY"
    ]
    candidates = spy_rows or populated

    def _priority(row: dict) -> int:
        mode = str(_first_present(row, "Data_Mode", "Mode") or "").strip().upper()
        status = str(_first_present(row, "Data_Status", "Status") or "").strip().upper()
        if status == "OK" and mode.startswith("LIVE"):
            return 3
        if status == "OK" and mode.startswith("HISTORICAL"):
            return 2
        return 1

    def _recency(row: dict) -> tuple[str, str, str, str]:
        # All current feed timestamps use ISO/date-sortable representations.
        return tuple(
            str(row.get(key, "") or "").strip()
            for key in ("Snapshot_UTC", "As_Of", "Date", "Run_Id")
        )

    # The serialised row is only a final deterministic tie-breaker.  It makes
    # the result independent of input order even when two rows have identical
    # mode, status and timestamps.
    return max(
        candidates,
        key=lambda row: (_priority(row), _recency(row), json.dumps(row, sort_keys=True)),
    )


def _select_gex_by_ticker(rows: list[dict]) -> dict[str, dict]:
    selected: dict[str, dict] = {}
    for ticker in sorted({str(row.get("Ticker") or "").strip().upper() for row in rows} - {""}):
        ticker_rows = [row for row in rows if str(row.get("Ticker") or "").strip().upper() == ticker]
        # Reuse the governed mode/status/recency policy by temporarily mapping
        # the requested ticker to the primary SPY identity.
        as_spy = [{**row, "Ticker": "SPY"} for row in ticker_rows]
        chosen = _select_gex_primary(as_spy)
        if chosen:
            chosen = dict(chosen)
            chosen["Ticker"] = ticker
            selected[ticker] = chosen
    return selected


def _parse_date(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return datetime.strptime(text[:10], "%Y-%m-%d").date()
        except ValueError:
            return None


def _usslind_freshness(fred_csv: str, as_of_value) -> dict:
    """Locate the last real USSLIND observation and enforce a freshness quarantine."""
    latest = None
    for row in _csv_rows(fred_csv):
        if _safe_float(row.get("USSLIND")) is not None:
            latest = row
    if latest is None:
        return {"source_date": None, "age_days": None, "stale": False}

    source_date = _parse_date(_first_present(
        latest, "Date", "DATE", "observation_date", "date", ""
    ))
    as_of_date = _parse_date(as_of_value) or datetime.now(timezone.utc).date()
    age_days = (as_of_date - source_date).days if source_date else None
    return {
        "source_date": source_date.isoformat() if source_date else None,
        "age_days": age_days,
        "stale": age_days is not None and age_days > USSLIND_MAX_AGE_DAYS,
    }


def _set_nested(target: dict, path: tuple[str, ...], value):
    node = target
    for key in path[:-1]:
        existing = node.get(key)
        if not isinstance(existing, dict):
            existing = {}
            node[key] = existing
        node = existing
    node[path[-1]] = value


def _append_unique_flag(macro_json: dict, flag: str):
    extras = macro_json.setdefault("extras", {})
    flags = extras.setdefault("conflict_flags", [])
    if not isinstance(flags, list):
        flags = [str(flags)]
        extras["conflict_flags"] = flags
    if flag not in flags:
        flags.append(flag)


def _clean_resolved_market_flags(macro_json: dict, overrides: dict):
    extras = macro_json.setdefault("extras", {})
    flags = extras.get("conflict_flags", [])
    if not isinstance(flags, list):
        flags = [str(flags)] if flags else []
    cleaned = []
    removed = 0

    def resolved_by_override(flag: str) -> bool:
        text = str(flag or "").upper()
        if ("VIX9D" in text or "VIX3M" in text or "TERM STRUCTURE" in text) and overrides.get("vix9d") is not None and overrides.get("vix3m") is not None:
            return True
        if "VVIX" in text and overrides.get("vvix") is not None:
            return True
        if ("HY" in text or "IG" in text or "CREDIT SPREAD" in text or "CREDIT" in text) and (
            overrides.get("hy_oas") is not None or overrides.get("ig_oas") is not None
        ):
            return True
        if "GEX" in text and overrides.get("gex_net_bn") is not None:
            return True
        if ("XLC" in text or "COMMUNICATION SERVICES" in text) and overrides.get("xlc_present"):
            return True
        if ("USSLIND" in text or "LEI" in text) and not overrides.get("usslind_quarantined"):
            return True
        if ("YIELD CURVE" in text or "T10Y2Y" in text or "2Y10Y" in text) and overrides.get("curve_2y10y") is not None:
            return True
        if (
            ("USD/JPY" in text or "USDJPY" in text)
            and any(token in text for token in ("MISSING", "ABSENT", "UNAVAILABLE", "MANUAL"))
            and overrides.get("usd_jpy") is not None
        ):
            return True
        return False

    for flag in flags:
        if resolved_by_override(flag):
            removed += 1
            continue
        cleaned.append(flag)

    extras["conflict_flags"] = cleaned
    if removed:
        _append_unique_flag(
            macro_json,
            f"RESOLVED: {removed} stale macro data gap flag(s) cleared by confirmed market_data overrides; CSV primary applied",
        )


def resolve_conflict(a: dict, b: dict) -> dict:
    """
    M-07 (P1): v1 resolved source conflicts by fixed precedence ("CSV primary")
    with no date comparison. On 2026-08-08 that discarded T10Y2Y 0.46 dated
    08-07 in favour of a CSV-derived 0.44 dated 08-06 — and the deleted move
    (0.44 -> 0.46 on a day both yields fell) WAS the bull steepening, the most
    diagnostic curve signal of that week.

    Recency first, source precedence only as the tie-break. Basis is recorded.
    Each arg: {"value":..., "date": "YYYY-MM-DD", "src": "..."}
    """
    def _d(x):
        try:
            return pd.to_datetime(x.get("date")).date()
        except Exception:
            return None
    da, db = _d(a), _d(b)
    if da and db and da != db:
        win, basis = (a, "RECENCY") if da > db else (b, "RECENCY")
    else:
        win, basis = a, "SOURCE_PRECEDENCE"
    return {**win, "basis": basis,
            "alternatives": [{"value": x.get("value"), "date": x.get("date"),
                              "src": x.get("src")} for x in (a, b) if x is not win]}


def _coverage_penalty(macro_json: dict, missing_key: str) -> None:
    """
    Record a missing input and scale conviction by the coverage ratio.

    Scoring over available inputs alone silently re-weights the survivors, so a
    packet with half its inputs reads as confidently as a complete one.
    """
    missing = macro_json.setdefault("coverage_missing", [])
    if missing_key not in missing:
        missing.append(missing_key)
    expected = int(macro_json.get("coverage_expected_inputs", 8))
    coverage = max(0.0, (expected - len(missing)) / expected)
    macro_json["data_coverage_ratio"] = round(coverage, 3)
    for key in ("macro_conviction", "regime_probability"):
        val = macro_json.get(key)
        if isinstance(val, (int, float)):
            macro_json[f"{key}_uncapped"] = val
            macro_json[key] = round(float(val) * coverage, 4)


def _vix_term_regime(vix_spot, vix9d, vix3m) -> dict:
    """
    M-03 (P1): v1 computed `spread = vix3m - vix9d` and never took spot as a
    parameter. An elevated VIX9D — which IS the event-risk signal —
    mechanically SHRANK that spread and read as shallower contango, inverting
    the signal. Classify on VIX3M / VIX_spot; flag the front-end hump; return
    UNKNOWN when legs are unavailable. Unmeasurable is not benign.
    """
    out = {"regime": "UNKNOWN", "contango_ratio": None, "front_end_slope": None,
           "front_end_inverted": None}
    spot, v9, v3 = _safe_float(vix_spot), _safe_float(vix9d), _safe_float(vix3m)
    if not spot or not v9 or not v3:
        out["note"] = "VIX spot/9D/3M unavailable — term regime NOT inferred"
        return out
    out["contango_ratio"] = round(v3 / spot, 4)
    out["front_end_slope"] = round(v9 - spot, 3)
    out["front_end_inverted"] = v9 > spot
    ratio = out["contango_ratio"]
    regime = ("STEEP_CONTANGO" if ratio > 1.25 else "CONTANGO" if ratio > 1.10
              else "FLAT" if ratio > 0.95 else "BACKWARDATION")
    if out["front_end_inverted"]:
        regime += "_FRONT_END_HUMP"
    out["regime"] = regime
    return out


def _vol_mode_from_vix(vix, term_regime, vvix=None) -> str:
    if vix is None:
        return "UNKNOWN"
    if vix >= 30:
        return "FEAR_MODE"
    if vix >= 24:
        return "HIGH_STRESS"
    if vix >= 20 or (vvix is not None and vvix >= 135):
        return "ELEVATED_CAUTION"
    if str(term_regime).startswith("CONTANGO") or str(term_regime).startswith("STEEP_CONTANGO"):
        # A humped curve is event premium, not compressed calm carry.
        if str(term_regime).endswith("_FRONT_END_HUMP"):
            return "EVENT_PREMIUM_FRONT_END"
        return "COMPRESSED_CONTANGO_LOW_VOL"
    return "SHALLOW_CONTANGO"


def _credit_state_from_spreads(hy_oas, ig_oas) -> tuple[str, float]:
    if hy_oas is None and ig_oas is None:
        return "UNKNOWN", 50.0
    hy = hy_oas if hy_oas is not None else 3.5
    ig = ig_oas if ig_oas is not None else 1.25
    if hy >= 5.0 or ig >= 1.75:
        return "TIGHTENING", 75.0
    if hy <= 3.25 and ig <= 1.15:
        return "BENIGN", 25.0
    return "NEUTRAL", 50.0


def _gex_score(regime: str, net_gex_bn) -> float:
    reg = str(regime or "").upper()
    if "NEGATIVE" in reg:
        return 0.25
    if "POSITIVE" in reg:
        return 0.75
    if net_gex_bn is None:
        return 0.50
    if net_gex_bn > 0:
        return 0.70
    if net_gex_bn < 0:
        return 0.30
    return 0.50


def extract_market_data_overrides(payload: dict) -> dict:
    data = payload.get("data", {})
    vix_row = _latest_row(data.get("vix_engine_csv", ""))
    macro_master = _latest_row(data.get("macro_master_csv", ""))
    gex_rows = _csv_rows(data.get("gex_proxy_csv", ""))
    sectors_rows = _csv_rows(data.get("sectors_csv", ""))
    report = data.get("report_json", {}) if isinstance(data.get("report_json"), dict) else {}
    usd_jpy = _extract_usd_jpy(payload)

    gex_primary = _select_gex_primary(gex_rows)
    gex_by_ticker = _select_gex_by_ticker(gex_rows)
    sector_tickers = {str(r.get("ticker", "")).upper(): r for r in sectors_rows}

    # v4 publishes audited direct/proxy columns; retain legacy aliases for
    # historical files. Prefer direct observations whenever both are present.
    vix = _safe_float(_first_present(vix_row, "VIX", "VIX_Direct", "VIX_Proxy"))
    vix9d = _safe_float(_first_present(vix_row, "VIX9D", "VIX9D_Direct", "VIX9D_Proxy"))
    vix3m = _safe_float(_first_present(vix_row, "VIX3M", "VIX3M_Direct", "VIX3M_Proxy"))
    vvix = _safe_float(_first_present(vix_row, "VVIX", "VVIX_Direct", "VVIX_Proxy"))
    _term = _vix_term_regime(vix, vix9d, vix3m)
    term_regime = _term["regime"]
    vix_spread = None if vix9d is None or vix3m is None else round(vix3m - vix9d, 4)

    dgs10 = _safe_float(macro_master.get("DGS10"))
    dgs2 = _safe_float(macro_master.get("DGS2"))
    curve = _safe_float(macro_master.get("Spread_2Y10Y"))
    hy_oas = _safe_float(macro_master.get("HY_OAS"))
    ig_oas = _safe_float(macro_master.get("IG_BBB_OAS"))
    sofr = _safe_float(macro_master.get("SOFR"))
    credit_state, credit_risk_score = _credit_state_from_spreads(hy_oas, ig_oas)

    net_gex_bn = _safe_float(gex_primary.get("Net_GEX_Bn"))
    gex_regime = str(gex_primary.get("Regime", "") or "")
    gex_score = _gex_score(gex_regime, net_gex_bn)

    as_of_date = vix_row.get("Date") or macro_master.get("Date") or ""
    usslind_freshness = _usslind_freshness(data.get("fred_master_csv", ""), as_of_date)
    producer_quarantine = str(macro_master.get("USSLIND_Quarantined", "")).strip().upper() in {"TRUE", "1", "YES"}
    usslind_quarantined = producer_quarantine or usslind_freshness["stale"]
    xlc_30d = _safe_float(macro_master.get("XLC_30d"))
    xlc_present = "XLC" in sector_tickers or xlc_30d is not None

    return {
        "as_of_date": as_of_date,
        "vix": vix,
        "vix9d": vix9d,
        "vix3m": vix3m,
        "vvix": vvix,
        "vvix_stress": _first_present(vix_row, "VVIX_Stress") or "",
        "vix_data_quality": _first_present(vix_row, "VIX_Data_Quality", "VIX_Data_Flag") or "",
        "vix_term_regime": term_regime,
        "vix_spread": vix_spread,
        "vol_mode": _vol_mode_from_vix(vix, term_regime, vvix),
        "dgs10": dgs10,
        "dgs2": dgs2,
        "curve_2y10y": curve,
        "sofr": sofr,
        "hy_oas": hy_oas,
        "ig_oas": ig_oas,
        "credit_state": credit_state,
        "credit_risk_score": credit_risk_score,
        "usd_jpy": usd_jpy["usd_jpy"],
        "usd_jpy_change_1d_pct": usd_jpy["change_1d_pct"],
        "usd_jpy_change_5d_pct": usd_jpy["change_5d_pct"],
        "usd_jpy_as_of": usd_jpy["as_of"],
        "usd_jpy_source": usd_jpy["source"],
        "usd_jpy_source_field": usd_jpy["source_field"],
        "usd_jpy_evidence_status": usd_jpy["evidence_status"],
        "gex_regime": gex_regime,
        "gex_net_bn": net_gex_bn,
        "gex_score": gex_score,
        "gex_flip": _safe_float(gex_primary.get("Gamma_Flip")),
        "gex_stress": gex_primary.get("GEX_Stress", ""),
        "gex_contracts_used": _safe_float(gex_primary.get("Contracts_Used")),
        "gex_data_mode": _first_present(gex_primary, "Data_Mode", "Mode") or "",
        "gex_data_status": _first_present(gex_primary, "Data_Status", "Status") or "",
        "gex_run_id": gex_primary.get("Run_Id", ""),
        "gex_as_of": _first_present(gex_primary, "As_Of", "Snapshot_UTC", "Date") or "",
        "gex_by_ticker": gex_by_ticker,
        "usslind_status": macro_master.get("USSLIND_Status", ""),
        "usslind_quarantined": usslind_quarantined,
        "usslind_source_date": usslind_freshness["source_date"],
        "usslind_age_days": usslind_freshness["age_days"],
        "usslind_stale": usslind_freshness["stale"],
        "xlc_present": xlc_present,
        "xlc_30d": xlc_30d,
        "report_vix9d_missing": report.get("vix_term_structure", {}).get("vix9d") is None,
        "report_vix3m_missing": report.get("vix_term_structure", {}).get("vix3m") is None,
        "report_yield_curve_slope": _safe_float(report.get("yield_curve", {}).get("slope")),
    }


def apply_market_data_overrides(macro_json: dict, payload: dict) -> dict:
    """Apply confirmed Colab market_data fields after model synthesis."""
    overrides = extract_market_data_overrides(payload)
    extras = macro_json.setdefault("extras", {})
    _clean_resolved_market_flags(macro_json, overrides)

    if overrides["vix"] is not None:
        macro_json["vix_spot"] = overrides["vix"]
        extras["vix_spot"] = overrides["vix"]
        extras.setdefault("vix_5d_avg", overrides["vix"])

    if overrides["vix9d"] is not None and overrides["vix3m"] is not None:
        extras["vix_contango"] = overrides["vix_spread"]
        extras["vix_term_regime"] = overrides["vix_term_regime"]
        volatility = extras.setdefault("volatility", {})
        volatility.update({
            "regime": overrides["vix_term_regime"],
            "signal": overrides["vix_data_quality"] or "CONFIRMED",
            "vix_spot": overrides["vix"],
            "vix9d": overrides["vix9d"],
            "vix3m": overrides["vix3m"],
            "vvix": overrides["vvix"],
            "vvix_stress": overrides["vvix_stress"],
            "spread": overrides["vix_spread"],
        })
        if overrides["report_vix9d_missing"]:
            _append_unique_flag(macro_json, "RESOLVED: report_json VIX9D missing; vix_engine_csv primary applied")
        if overrides["report_vix3m_missing"]:
            _append_unique_flag(macro_json, "RESOLVED: report_json VIX3M missing; vix_engine_csv primary applied")
    else:
        _append_unique_flag(macro_json, "ACTIVE: VIX9D/VIX3M missing from vix_engine_csv; term structure inferred")

    if overrides["vvix"] is not None:
        extras["vvix"] = overrides["vvix"]
    else:
        _append_unique_flag(macro_json, "ACTIVE: VVIX missing; vol-of-vol stress cannot validate option premium stress")

    if overrides["vol_mode"] != "UNKNOWN":
        macro_json["vol_mode"] = overrides["vol_mode"]
        extras["volatility_mode"] = overrides["vol_mode"]

    if overrides["curve_2y10y"] is not None:
        rates = extras.setdefault("rates", {})
        rates.update({
            "sofr": overrides["sofr"],
            "t10y": overrides["dgs10"],
            "t2y": overrides["dgs2"],
            "curve_2y10y": overrides["curve_2y10y"],
            "spread_signal": "NORMAL" if overrides["curve_2y10y"] >= 0 else "INVERTED",
            "hy_oas": overrides["hy_oas"],
            "ig_bbb_oas": overrides["ig_oas"],
        })
        extras["yield_curve"] = {
            "2y10y_value": overrides["curve_2y10y"],
            "state": "NORMAL" if overrides["curve_2y10y"] >= 0 else "INVERTED",
            "recession_probability": 0.10 if overrides["curve_2y10y"] >= 0 else 0.35,
        }
        if (
            overrides["report_yield_curve_slope"] is not None
            and abs(overrides["report_yield_curve_slope"] - overrides["curve_2y10y"]) > 0.03
        ):
            _append_unique_flag(macro_json, "ACTIVE: yield curve date/value mismatch exceeds tolerance")
        elif overrides["report_yield_curve_slope"] is not None:
            _append_unique_flag(macro_json, "RESOLVED: minor yield curve rounding/date mismatch immaterial; macro_master CSV primary applied")

    if overrides["hy_oas"] is not None or overrides["ig_oas"] is not None:
        macro_json["credit_state"] = overrides["credit_state"]
        macro_json["credit_risk_score"] = overrides["credit_risk_score"]
        extras["credit"] = {
            "state": overrides["credit_state"],
            "risk_score": overrides["credit_risk_score"],
            "hy_oas": overrides["hy_oas"],
            "ig_bbb_oas": overrides["ig_oas"],
            "source": "avsh_macro_master.csv",
        }
    else:
        _append_unique_flag(macro_json, "ACTIVE: HY/IG credit spreads missing; credit risk carried neutral")

    if overrides["usd_jpy"] is not None:
        # This is market evidence, not model prose. Publish one canonical
        # numeric observation and keep its source/as-of lineage beside it.
        macro_json["usd_jpy"] = overrides["usd_jpy"]
        macro_json["usd_jpy_change_1d_pct"] = overrides["usd_jpy_change_1d_pct"]
        macro_json["usd_jpy_change_5d_pct"] = overrides["usd_jpy_change_5d_pct"]
        macro_json["usd_jpy_as_of"] = overrides["usd_jpy_as_of"]
        macro_json["usd_jpy_source"] = overrides["usd_jpy_source"]
        macro_json["usd_jpy_evidence_status"] = overrides["usd_jpy_evidence_status"]
        extras["fx"] = {
            "usd_jpy": overrides["usd_jpy"],
            "usd_jpy_change_1d_pct": overrides["usd_jpy_change_1d_pct"],
            "usd_jpy_change_5d_pct": overrides["usd_jpy_change_5d_pct"],
            "as_of": overrides["usd_jpy_as_of"],
            "source": overrides["usd_jpy_source"],
            "source_field": overrides["usd_jpy_source_field"],
            "evidence_status": overrides["usd_jpy_evidence_status"],
            "authority": "ADVISORY_ONLY",
        }
    else:
        extras["fx"] = {
            "usd_jpy": None,
            "evidence_status": "MISSING",
            "authority": "ADVISORY_ONLY",
        }
        _append_unique_flag(
            macro_json,
            "DATA_COVERAGE_INCOMPLETE: [usd_jpy] — USD/JPY absent from fx_spot and FRED inputs",
        )

    if overrides["gex_net_bn"] is not None:
        macro_json["gex_regime_score"] = overrides["gex_score"]
        macro_json["gex_available"] = True
        extras["gex"] = {
            "regime": overrides["gex_regime"],
            "net_gex_bn": overrides["gex_net_bn"],
            "gamma_flip": overrides["gex_flip"],
            "stress": overrides["gex_stress"],
            "contracts_used": overrides["gex_contracts_used"],
            "score": overrides["gex_score"],
            "data_mode": overrides["gex_data_mode"],
            "data_status": overrides["gex_data_status"],
            "run_id": overrides["gex_run_id"],
            "as_of": overrides["gex_as_of"],
            "source": "avshunter_gex_proxy.csv",
        }
    else:
        # M-06 (P0): v1 imputed 0.5. That does not merely fail to warn — it
        # MANUFACTURES a neutral reading, so a correct +4.67B and a total GEX
        # failure produced the same composite. Absent data must reduce
        # conviction, never contribute a median value.
        macro_json["gex_regime_score"] = None
        macro_json["gex_available"] = False
        extras["gex"] = {"regime": None, "state": "MISSING",
                         "source": "avshunter_gex_proxy.csv",
                         "note": "no usable row — score is null, NOT imputed"}
        _coverage_penalty(macro_json, "gex")
        _append_unique_flag(macro_json,
                            "DATA_COVERAGE_INCOMPLETE: [gex] — dealer gamma "
                            "unavailable, score null (v1 imputed 0.5)")

    extras["lei_usslind"] = {
        "status": overrides["usslind_status"],
        "quarantined": overrides["usslind_quarantined"],
        "source_date": overrides["usslind_source_date"],
        "age_days": overrides["usslind_age_days"],
        "stale": overrides["usslind_stale"],
        "source": "avshunter_fred_master.csv|avsh_macro_master.csv",
    }
    if overrides["usslind_quarantined"]:
        _append_unique_flag(macro_json, "ACTIVE: LEI/USSLIND anomaly quarantined; excluded from calculations")

    extras["sector_etf_coverage"] = {
        "xlc_present": overrides["xlc_present"],
        "xlc_30d": overrides["xlc_30d"],
        "source": "sectors_csv|avsh_macro_master.csv",
    }
    if not overrides["xlc_present"]:
        _append_unique_flag(macro_json, "ACTIVE: XLC sector ETF missing; Communication Services bias inferred neutral")

    extras["macro_market_data_quality"] = {
        "vix_term_structure": "CONFIRMED" if overrides["vix9d"] is not None and overrides["vix3m"] is not None else "INFERRED",
        "vvix": "CONFIRMED" if overrides["vvix"] is not None else "MISSING",
        "credit_spreads": "CONFIRMED" if overrides["hy_oas"] is not None or overrides["ig_oas"] is not None else "MISSING",
        "gex": "CONFIRMED" if overrides["gex_net_bn"] is not None else "MISSING",
        "lei_usslind": "QUARANTINED" if overrides["usslind_quarantined"] else "CONFIRMED",
        "xlc_sector": "CONFIRMED" if overrides["xlc_present"] else "MISSING",
        "yield_curve": "CONFIRMED" if overrides["curve_2y10y"] is not None else "MISSING",
        "usd_jpy": overrides["usd_jpy_evidence_status"],
    }

    # The overnight capture is carried as measured (never re-synthesised or scored); a missing
    # capture is stated, not left out.
    overnight = (payload.get("data") or {}).get("overnight_json")
    overnight_path = (payload.get("files_found_by_key") or {}).get("overnight_json")
    extras["overnight"] = {
        "state": "OBSERVED" if isinstance(overnight, dict) else "MISSING",
        "source": Path(overnight_path).name if overnight_path and isinstance(overnight, dict) else None,
        "authority": "DISPLAY_ONLY",
        "document": overnight if isinstance(overnight, dict) else None,
    }
    module_evidence = (payload.get('data') or {}).get('macro_module_contract_json') or {}
    extras['fred_series_health'] = _csv_rows((payload.get('data') or {}).get('fred_series_manifest_csv', ''))
    gex_source=(payload.get('data') or {}).get('gex_manifest_json') or {}
    extras['gex_source_health']={k:gex_source.get(k) for k in ('session_date','requested_session_date','fallback_used','fallback_direction','dataset_ids','source_option_dataset_ids')}
    extras['gex_source_health']['validation_status']=(payload.get('input_manifest') or {}).get('gex_validation',{}).get('status')
    extras['macro_module_source_health'] = {
        'dxy_source': module_evidence.get('dxy_source'),
        'dxy_observation_date': module_evidence.get('dxy_observation_date'),
        'as_of': module_evidence.get('as_of'),
        'errors': module_evidence.get('errors') or [],
        'authority': 'ADVISORY_ONLY',
    }
    return macro_json


def apply_macro_input_governance(macro_json: dict, payload: dict) -> dict:
    """Bind reconciled advisory output to the exact immutable source package."""

    manifest = payload.get("input_manifest") or {}
    if not manifest:
        raise RuntimeError("macro input manifest missing after governed load")
    lineage = validate_manifest_lineage(manifest)
    if not lineage["valid"]:
        raise RuntimeError("macro input lineage changed during build: " + "|".join(lineage["errors"]))

    from contracts.macro_prompt_projection import compact_context
    context = compact_context(build_macro_prompt_context(payload))
    overrides = extract_market_data_overrides(payload)
    extras = macro_json.setdefault("extras", {})
    macro_json["macro_authority"] = MACRO_AUTHORITY
    macro_json["macro_candidate_authority"] = "NONE"
    macro_json["macro_direction_authority"] = "NONE"
    macro_json["macro_contract_authority"] = "NONE"
    macro_json["macro_capital_authority"] = "NONE"
    macro_json["macro_input_manifest_id"] = manifest["manifest_id"]
    macro_json["macro_input_manifest_sha256"] = manifest["manifest_sha256"]
    extras["macro_input_coverage"] = context["domain_coverage"]
    extras["macro_input_lineage"] = {
        "manifest_id": manifest["manifest_id"],
        "manifest_sha256": manifest["manifest_sha256"],
        "gex_validation": manifest.get("gex_validation", {}),
        "authority": MACRO_AUTHORITY,
    }

    # Rebuild futures/GEX narrative from the same canonical rows used for the
    # deterministic numeric override. This prevents an old model narrative
    # coexisting with a newer extras.gex value.
    futures = extras.setdefault("futures_bias", {})
    if manifest.get("gex_validation", {}).get("status") != "VALIDATED":
        # A partial model update may carry an older GEX narrative. Preserve
        # unrelated futures context, but remove every unsupported GEX claim.
        for lane in ("ES_SPY", "NQ_QQQ"):
            current = futures.get(lane)
            if not isinstance(current, dict):
                continue
            for key in ("gex_regime", "net_gex_bn", "gamma_flip", "call_wall",
                        "put_wall", "spot_as_of", "gex_as_of", "gex_run_id",
                        "gex_dataset_id"):
                current.pop(key, None)
            if "GEX" in str(current.get("note") or "").upper():
                current.pop("note", None)
            current["gex_state"] = "SOURCE_UNAVAILABLE"
            current["authority"] = MACRO_AUTHORITY
    for ticker, lane in (("SPY", "ES_SPY"), ("QQQ", "NQ_QQQ")):
        row = overrides.get("gex_by_ticker", {}).get(ticker)
        if not row:
            continue
        net = _safe_float(row.get("Net_GEX_Bn"))
        regime = str(row.get("Regime") or "UNKNOWN").upper()
        current = futures.setdefault(lane, {})
        current.update({
            "gex_regime": regime,
            "net_gex_bn": net,
            "gamma_flip": _safe_float(row.get("Gamma_Flip")),
            "call_wall": _safe_float(row.get("Call_Wall")),
            "put_wall": _safe_float(row.get("Put_Wall")),
            "spot_as_of": _safe_float(row.get("Spot")),
            "gex_as_of": _first_present(row, "As_Of", "Snapshot_UTC", "Date") or "",
            "gex_run_id": row.get("Run_Id") or "",
            "gex_dataset_id": row.get("Dataset_Id") or "",
            "authority": MACRO_AUTHORITY,
            "note": (
                f"{ticker} governed GEX {regime} at "
                f"{net:.6f}bn; source={row.get('Run_Id') or 'UNKNOWN'}"
                if net is not None else f"{ticker} governed GEX unavailable"
            ),
        })

    # Consolidate conflict disclosure after deterministic reconciliation.
    raw_flags: list[str] = []
    for candidate in (macro_json.get("conflict_flags"), extras.get("conflict_flags")):
        if isinstance(candidate, list):
            raw_flags.extend(str(flag) for flag in candidate if str(flag).strip())
        elif candidate and str(candidate).strip():
            raw_flags.append(str(candidate))
    reconciled: list[str] = []
    for flag in raw_flags:
        text = flag.upper()
        if (
            "GEX" in text
            and overrides.get("gex_net_bn") is not None
            and any(token in text for token in ("MISSING", "UNAVAILABLE", "DEFAULT", "IMPUT", "REQUIRED SESSION"))
        ):
            continue
        if any(token in text for token in ("VIX9D", "VIX3M", "TERM STRUCTURE", "VVIX")) and (
            overrides.get("vix9d") is not None
            and overrides.get("vix3m") is not None
            and overrides.get("vvix") is not None
        ):
            continue
        if ("USSLIND" in text or "LEI" in text) and overrides.get("usslind_quarantined"):
            # Replace inconsistent prose with one canonical quarantine fact.
            continue
        if flag not in reconciled:
            reconciled.append(flag)
    if overrides.get("gex_net_bn") is not None:
        reconciled.append("RESOLVED: GEX proxy and by-strike files validated against the completed-session manifest")
    if overrides.get("usslind_quarantined"):
        reconciled.append("ACTIVE: USSLIND stale by source cadence and quarantined from calculations")
    macro_json["conflict_flags"] = list(dict.fromkeys(reconciled))
    extras["conflict_flags"] = list(macro_json["conflict_flags"])
    extras["data_reconciliation"] = {
        "contract_version": "macro_data_reconciliation_v1",
        "authority": MACRO_AUTHORITY,
        "vix_source": "vix_engine_csv" if overrides.get("vix") is not None else "UNAVAILABLE",
        "gex_source": "validated_gex_manifest" if overrides.get("gex_net_bn") is not None else "UNAVAILABLE",
        "usslind_state": "QUARANTINED" if overrides.get("usslind_quarantined") else "OBSERVED",
        "output_coherent": True,
    }
    return macro_json


def validate_macro_output_coherence(macro_json: dict, payload: dict) -> None:
    """Fail before publication if one output contains competing source truths."""

    manifest = payload.get("input_manifest") or {}
    if macro_json.get("macro_authority") != MACRO_AUTHORITY:
        raise RuntimeError("macro authority is not ADVISORY_ONLY")
    if macro_json.get("macro_input_manifest_sha256") != manifest.get("manifest_sha256"):
        raise RuntimeError("macro output is not bound to its input manifest")
    gex_valid = manifest.get("gex_validation", {}).get("status") == "VALIDATED"
    if gex_valid and not macro_json.get("gex_available"):
        raise RuntimeError("validated GEX was lost before macro publication")
    if not gex_valid and (
        macro_json.get("gex_available")
        or macro_json.get("gex_regime_score") is not None
        or macro_json.get("extras", {}).get("gex", {}).get("net_gex_bn") is not None
    ):
        raise RuntimeError("unvalidated GEX cannot supply macro numbers")
    if gex_valid:
        expected = manifest["gex_validation"].get("run_id")
        actual = macro_json.get("extras", {}).get("gex", {}).get("run_id")
        if expected and actual != expected:
            raise RuntimeError("macro GEX run id does not match the validated manifest")


# ============================================================
# VALIDATOR
# ============================================================


def normalise_horizon_routing(macro_json: dict) -> dict:
    """
    Ensures top-level and extras.horizon_routing contain the full production
    horizon contract required by macro_horizon_router.py.

    Required buckets: 1_5d, 6_10d, 11_20d
    """
    required_buckets = ("1_5d", "6_10d", "11_20d")

    def _safe_float(value, default):
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def _get_forward_bias_bucket(extras: dict, bucket: str) -> dict:
        """
        M-04 (P1): v1 looked for fb[<key>] but the report structure is
        forward_bias -> horizons -> short_1_5d, one level deeper. The lookup
        missed every time and callers fell through to macro_json["dir_bias"] —
        the LLM-written value. Latent while M-01 masked it; live the moment
        M-01 is fixed, which is why both land in the same commit.
        """
        fb = extras.get("forward_bias") or {}
        mapping = {"1_5d": "short_1_5d", "6_10d": "medium_6_10d",
                   "11_20d": "long_11_20d"}
        key = mapping.get(bucket, bucket)
        for container in (fb.get("horizons"), fb, extras.get("horizons")):
            if isinstance(container, dict):
                val = container.get(key) or container.get(bucket)
                if isinstance(val, dict) and val:
                    return val
        return {}

    def _default_bucket(bucket: str, extras: dict) -> dict:
        fb_bucket = _get_forward_bias_bucket(extras, bucket)
        bias = (
            fb_bucket.get("direction")
            or fb_bucket.get("bias")
            or macro_json.get("dir_bias")
            or "NEUTRAL"
        )
        bullish_prob_pct = _safe_float(
            fb_bucket.get("bullish_prob_pct"),
            {"1_5d": 50.0, "6_10d": 50.0, "11_20d": 50.0}[bucket],
        )
        base_size = _safe_float(macro_json.get("size_multiplier"), 0.5)
        fb_size   = _safe_float(fb_bucket.get("size_multiplier"), base_size)

        if bucket == "11_20d":
            size_multiplier  = min(fb_size, 0.60)
            action           = "MONITOR_ONLY_TRIGGER_REQUIRED"
            block_conditions = [
                "Extended horizon requires stronger sector confirmation",
                "LLR_TRUE required before execution",
                "Avoid if macro conviction remains below 0.50",
            ]
        elif bucket == "6_10d":
            size_multiplier  = min(fb_size, 0.55)
            action           = "REDUCED_SIZE_LONG_LEADERSHIP_ONLY"
            block_conditions = [
                "Fung-Hsieh NO-GO active",
                "Forward bias score below 0.10",
                "Inflation data worsens without policy response",
            ]
        else:
            size_multiplier  = min(fb_size, 0.50)
            action           = "REDUCED_SIZE_LONG_LEADERSHIP_ONLY"
            block_conditions = [
                "Fung-Hsieh NO-GO active",
                "Conviction below 0.50",
                "No trigger confirmation on entry",
            ]

        return {
            "bias":             str(bias).upper(),
            "bullish_prob_pct": bullish_prob_pct,
            "engine_mode":      "WAIT_FOR_TRIGGER",
            "action":           action,
            "size_multiplier":  size_multiplier,
            "block_conditions": block_conditions,
        }

    extras = macro_json.setdefault("extras", {})

    # Top-level horizon_routing
    top_hr = macro_json.get("horizon_routing")
    if not isinstance(top_hr, dict):
        top_hr = {}
        macro_json["horizon_routing"] = top_hr

    for bucket in required_buckets:
        if bucket not in top_hr or not isinstance(top_hr.get(bucket), dict):
            top_hr[bucket] = _default_bucket(bucket, extras)

    # ── M-01 (P0) + M-02 (P0): ENFORCEMENT PASS ────────────────────────────
    # v1 only called _default_bucket for MISSING buckets, so when the LLM
    # supplied horizon_routing the caps inside it never ran. The 2026-08-08
    # packet shipped size_multiplier 0.7 on all three buckets against caps of
    # 0.50 / 0.55 / 0.60 — proof the function never executed and the block was
    # accepted verbatim. The same path let direction NEUTRAL x3 (in both
    # forward_bias_*.csv and report_*.json) be published as MILDLY_BULLISH x3.
    #
    # Deterministic risk controls must survive regardless of who produced the
    # block, so they run here on every bucket rather than inside the fallback.
    CAPS = {"1_5d": 0.50, "6_10d": 0.55, "11_20d": 0.60}
    enforcement_log = []
    for bucket in required_buckets:
        blk = top_hr[bucket]
        cap = CAPS[bucket]

        before = _safe_float(blk.get("size_multiplier"), cap)
        after = min(before, cap)
        if after != before:
            enforcement_log.append(
                f"{bucket}: size_multiplier {before} -> {after} (cap {cap})")
        blk["size_multiplier"] = after
        blk["size_multiplier_cap"] = cap

        csv_dir = _get_forward_bias_bucket(extras, bucket).get("direction")
        if csv_dir:
            csv_dir = str(csv_dir).upper()
            prior = blk.get("bias")
            if prior and str(prior).upper() != csv_dir:
                enforcement_log.append(
                    f"{bucket}: bias {prior} -> {csv_dir} (computed value wins)")
            blk["bias"] = csv_dir
            blk["bias_source"] = "FORWARD_BIAS_COMPUTED"
        else:
            blk.setdefault("bias_source", "NARRATIVE_UNVERIFIED")

        csv_prob = _get_forward_bias_bucket(extras, bucket).get("bullish_prob_pct")
        if csv_prob is not None:
            blk["bullish_prob_pct"] = _safe_float(csv_prob, blk.get("bullish_prob_pct"))

    macro_json["horizon_routing_enforcement"] = enforcement_log
    if enforcement_log:
        for line in enforcement_log:
            print(f"  ENFORCED  {line}")

    # extras.horizon_routing
    extras_hr = extras.get("horizon_routing")
    if not isinstance(extras_hr, dict):
        extras_hr = {}
        extras["horizon_routing"] = extras_hr

    for bucket in required_buckets:
        if bucket not in extras_hr or not isinstance(extras_hr.get(bucket), dict):
            extras_hr[bucket] = dict(top_hr[bucket])

    macro_json["horizon_routing_complete"]          = True
    macro_json["horizon_routing_required_buckets"]  = list(required_buckets)
    return macro_json


def validate_macro_json(macro: dict) -> tuple:
    flat = {}

    def _walk(node):
        if not isinstance(node, dict):
            return
        for k, v in node.items():
            canonical = PIPELINE_ALIASES.get(k, k)
            if canonical not in flat:
                flat[canonical] = v
            if isinstance(v, dict):
                _walk(v)

    _walk(macro)

    missing = [
        f for f in REQUIRED_FIELDS
        if f not in macro and PIPELINE_ALIASES.get(f, f) not in flat
    ]

    required_horizon_buckets = ["1_5d", "6_10d", "11_20d"]

    top_hr = macro.get("horizon_routing")
    if not isinstance(top_hr, dict):
        missing.append("horizon_routing_not_dict")
    else:
        for bucket in required_horizon_buckets:
            if bucket not in top_hr:
                missing.append(f"horizon_routing.{bucket}")

    extras    = macro.get("extras", {})
    extras_hr = extras.get("horizon_routing") if isinstance(extras, dict) else None

    if not isinstance(extras_hr, dict):
        missing.append("extras.horizon_routing_not_dict")
    else:
        for bucket in required_horizon_buckets:
            if bucket not in extras_hr:
                missing.append(f"extras.horizon_routing.{bucket}")

    # ── Sector rotation validation (v1.1) ─────────────────────────────────────
    _sr = macro.get("sector_rotation")
    if not isinstance(_sr, dict):
        missing.append("sector_rotation_block_missing")
    else:
        for _key in SECTOR_ROTATION_REQUIRED_KEYS:
            if _key not in _sr:
                missing.append(f"sector_rotation.{_key}")
        _sbm = _sr.get("sector_bias_map", {})
        if not isinstance(_sbm, dict) or len(_sbm) == 0:
            missing.append("sector_rotation.sector_bias_map_empty")

    return len(missing) == 0, missing


# ============================================================
# FRESHNESS CHECK
# ============================================================

def is_fresh(output_path: Path, max_hours: int) -> bool:
    if not output_path.exists():
        return False
    age = (datetime.now().timestamp() - output_path.stat().st_mtime) / 3600
    return age < max_hours


def any_input_newer_than_output(market_dir: Path, output_path: Path) -> bool:
    if not output_path.exists():
        return True
    output_mtime = output_path.stat().st_mtime
    if not market_dir.exists():
        return False
    for path in market_dir.iterdir():
        if path.is_file() and path.stat().st_mtime > output_mtime:
            return True
    return False


def optional_input_newer_than_output(input_path: Path | None, output_path: Path) -> bool:
    """Return True only for a present optional input newer than the output."""

    if input_path is None or not input_path.is_file():
        return False
    return not output_path.is_file() or input_path.stat().st_mtime > output_path.stat().st_mtime


# ============================================================
# MAIN
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="AVSHUNTER Automated Macro JSON Builder")
    parser.add_argument("--dropbox",  default=str(DROPBOX_DIR))
    parser.add_argument("--force",   action="store_true")
    parser.add_argument("--health-exit-code", action="store_true",
                        help="Exit 2 for degraded evidence after publication; exit 1 for schema failure")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--us-money-index",
        default=str(MACRO_DIR / "avshunter_us_money_index.json"),
        help="Optional advisory US Money Index sidecar; invalid/absent input never aborts the macro build.",
    )
    parser.add_argument(
        "--update",
        default="",
        help="Partial update mode. Comma-separated file keys to refresh from disk, e.g. vix_engine_csv,sectors_csv.",
    )
    parser.add_argument(
        "--update-all",
        action="store_true",
        help="Explicit full refresh using all known file keys.",
    )
    args = parser.parse_args()

    dropbox_path = Path(args.dropbox)
    market_path  = market_data_directory_from_dropbox(dropbox_path)
    macro_path   = dropbox_path / "macro"
    output_path  = macro_path / OUTPUT_FILENAME
    _usmi_path = Path(args.us_money_index).resolve() if args.us_money_index else None
    _usmi = None
    _usmi_error = None
    manifest_receipt = None
    macro_path.mkdir(parents=True, exist_ok=True)
    update_keys = []
    if args.update_all:
        update_keys = list(FILE_SPEC_KEYS)
    elif args.update.strip():
        update_keys = [key.strip() for key in args.update.split(",") if key.strip()]
        unknown = sorted(set(update_keys) - set(FILE_SPEC_KEYS))
        if unknown:
            log.error("Unknown --update file key(s): %s", ", ".join(unknown))
            log.error("Known keys: %s", ", ".join(FILE_SPEC_KEYS))
            sys.exit(1)

    print(f"""
    ==========================================================
       AVSHUNTER - AUTOMATED MACRO JSON BUILDER
       One synthesis request; daily USD and four-FULL limits
    ==========================================================
    market_data : {market_path}
    output      : {output_path}
    dry_run     : {args.dry_run}
    update_keys : {','.join(update_keys) if update_keys else 'FULL'}
    """)

    # Production input home is reconciled before synthesis; custom standalone
    # fixture directories without delivery config retain their existing interface.
    _delivery_root = macro_path.parent.parent
    _delivery_config_path = _delivery_root / 'config/macro_delivery_v1.json'
    _producer_checks = {}
    _accepted_inputs = {}
    _replacement_bindings = None
    if _delivery_config_path.is_file():
        from contracts.macro_intake_integrity import verify_all
        from contracts.macro_producer_check import load_checks
        _delivery_config = json.loads(_delivery_config_path.read_text(encoding='utf-8-sig'))
        try:
            from contracts.macro_feed_lifecycle import replacement_research_bindings
            _replacement_bindings = replacement_research_bindings(_delivery_root)
            if _replacement_bindings is None:
                _accepted_inputs = verify_all(_delivery_root, _delivery_config)
                _producer_checks = load_checks(_delivery_root, _delivery_config)
            else:
                _usmi_path = None  # retired files remain archived, never reattached
        except (ValueError, OSError, KeyError) as error:
            log.error('Research intake/consumption mismatch; no synthesis started: %s', error)
            return 2

    # Validate the optional advisory before freshness decides whether a build
    # is needed.  An invalid/newer sidecar must not trigger a paid rebuild.
    if _usmi_path is not None and _usmi_path.is_file():
        try:
            _usmi = load_us_money_index_sidecar(_usmi_path)
        except Exception as error:
            _usmi_error = error
            log.warning("US Money Index rejected before macro synthesis: %s", error)

    # Freshness check
    if not args.force and not args.dry_run and not update_keys and is_fresh(output_path, FRESH_HOURS):
        age = (datetime.now().timestamp() - output_path.stat().st_mtime) / 3600
        _usmi_is_newer = bool(
            _usmi is not None
            and optional_input_newer_than_output(_usmi_path, output_path)
        )
        if any_input_newer_than_output(market_path, output_path) or _usmi_is_newer:
            log.info("Input files updated since last build - triggering rebuild.")
        else:
            log.info("JSON is %.1fh old (< %dh) and no newer inputs. Use --force to rebuild.", age, FRESH_HOURS)
            return

    # Load data
    log.info("Loading Colab outputs from: %s", market_path)
    try:
        prior_macro = _load_existing_macro(output_path) if update_keys and not args.update_all else {}
        payload  = load_data_payload(market_path, update_keys=update_keys if not args.update_all else None, prior_macro=prior_macro)
        from contracts.macro_health import capture_research_context
        _research_bound = {} if _replacement_bindings is not None else capture_research_context(macro_path)
        if _delivery_config_path.is_file() and _replacement_bindings is None:
            for _feed, _entry in _research_bound.items():
                if _entry.get('sha256') != _accepted_inputs[_feed]['published_sha256']:
                    raise ValueError('RESEARCH_CHANGED_DURING_CAPTURE:' + _feed)
            if _usmi is None or _usmi.get('source_file_sha256') != _accepted_inputs['usmi']['published_sha256']:
                raise ValueError('USMI_CHANGED_DURING_CAPTURE')
        for feed,entry in _research_bound.items():
            if entry['status']=='AVAILABLE':
                key=feed+'_research_advisory'
                payload['data'][key]=entry['packet']
                payload['files_found'].append(Path(entry['source_path']).name)
                payload.setdefault('files_found_by_key',{})[key]=entry['source_path']
        if _usmi is not None and _usmi_path is not None:
            payload["data"]["us_money_index_advisory"] = _usmi
            payload["files_found"].append(_usmi_path.name)
            payload.setdefault("files_found_by_key", {})["us_money_index_advisory"] = str(_usmi_path)
            log.info(
                "  Loaded US Money Index: packet=%s source=%s quality=%s authority=%s",
                _usmi.get("packet_id"),
                _usmi.get("source_contract_version"),
                _usmi.get("quality_status"),
                _usmi.get("authority"),
            )
            # Re-bind the package after the optional advisory sidecar is
            # attached so its exact bytes are covered by the same manifest.
            payload["input_manifest"] = build_macro_input_manifest(
                payload["files_found_by_key"],
                [item for item in payload["files_missing"] if ":using_prior_macro_json" not in item],
                data=payload["data"],
            )
        # v3 phase 2a (ACK 28 Nov 2026, "switch to v3"): the latest accepted v3 files are the leading research input,
        # bound by their archive bytes in the same manifest; a missing one is named, never filled.
        from contracts.macro_v3_intake import attach_v3_research
        _v3_status = attach_v3_research(payload, _delivery_root if _replacement_bindings is not None else BASE_DIR)
        if _replacement_bindings is not None:
            for _kind,_binding in _replacement_bindings.items():
                if payload['data'].get('v3_'+_kind,{}).get('sha256')!=_binding['sha256']:
                    raise ValueError('ACTIVE_RESEARCH_CHANGED_DURING_CAPTURE:'+_kind)
        log.info("v3 research input: %s", _v3_status)
        payload['input_manifest'] = build_macro_input_manifest(
            payload['files_found_by_key'],
            [item for item in payload['files_missing'] if ':using_prior_macro_json' not in item],
            data=payload['data'])
        # S7 (28 Nov 2026): derived measured overlay from our saved measured files, beside the GPT capture.
        from macro_board.intake_overlay import overlay_for_build
        payload["data"]["measured_overlay"] = overlay_for_build(market_path, usmi=_usmi)
        log.info("Measured overlay: %s", (payload["data"]["measured_overlay"].get("counts")
                                          or payload["data"]["measured_overlay"].get("status")))
        data_str = format_data_for_prompt(payload)
        log.info("Formatted data payload: %d chars", len(data_str))
    except (RuntimeError, MacroInputContractError, ValueError) as e:
        log.error("%s", e)
        return 2

    # Preserve the validated source bytes before any external synthesis call.
    # If the provider is unavailable the evidence package remains replayable,
    # while the old macro pointer is made detectably superseded by lineage.
    if not args.dry_run:
        manifest_receipt = publish_macro_input_manifest(
            payload["input_manifest"],
            PIPELINE_MACRO_DIR / "input_manifests",
            macro_path / "macro_input_manifest_latest.json",
            evidence_root=PIPELINE_MACRO_DIR / "input_evidence",
        )
        log.info(
            "Archived macro evidence: manifest=%s files=%s bytes=%s",
            manifest_receipt["manifest_id"],
            manifest_receipt.get("evidence_file_count", "0"),
            manifest_receipt.get("evidence_bytes", "0"),
        )

    # Persist the full omission audit outside the bounded analysis prompt.
    if not args.dry_run:
        from contracts.macro_prompt_policy import persist_audit
        payload['prompt_projection_receipt']=persist_audit(
            PIPELINE_MACRO_DIR/'prompt_projection_audits',payload['prompt_projection_audit'])
        log.info('Prompt projection audit: %s (%s archived sections/events; current evidence not truncated)',
            payload['prompt_projection_receipt']['path'],payload['prompt_projection_receipt']['omitted_count'])

    # The API wrapper reserves dollars before authorising the existing FULL slot.
    log.info("Calling Anthropic API (single consolidated synthesis request)...")
    narrative_evidence_cutoff = datetime.now(timezone.utc).isoformat()
    try:
        macro_json = call_macro_api(data_str, dry_run=args.dry_run)
    except (RuntimeError, ValueError) as e:
        log.error("%s", e)
        from contracts.macro_api_cost import ApiCostLimit
        sys.exit(7 if isinstance(e, (ApiCostLimit, ValueError)) else 1)

    if args.dry_run:
        log.info("[DRY RUN] Done. No files written.")
        return

    # The advisory draft has no route into legacy ticker or trading fields.
    narrative_response = macro_json
    narrative_authored_at = datetime.now(timezone.utc).isoformat()
    from macro_board.full_narrative_handoff import split_response, publish_handoff
    macro_json, narrative_draft = split_response(narrative_response)

    # POST-PROCESSING SAFETY NET v2
    # Ensure all required top-level and extras fields are present.
    # Claude sometimes omits fields — this guarantees pipeline compatibility
    # by deriving values from what IS present.
    _extras = macro_json.setdefault("extras", {})

    # ── Top-level fields that pipeline expects ────────────────────────────────
    if "net_liquidity_score" not in macro_json:
        macro_json["net_liquidity_score"] = 0.5  # neutral default
    if "vix_regime_score" not in macro_json:
        _vm = str(macro_json.get("vol_mode","")).upper()
        macro_json["vix_regime_score"] = (
            0.785 if "CONTANGO" in _vm and "LOW" in _vm else
            0.6   if "SHALLOW" in _vm else
            0.35  if "BACKWARDATION" in _vm else
            0.5
        )
    if "gex_regime_score" not in macro_json:
        macro_json["gex_regime_score"] = 0.5
    if "macro_momentum_score" not in macro_json:
        macro_json["macro_momentum_score"] = macro_json.get("macro_conviction", 0.5)
    if "regime_label" not in macro_json:
        macro_json["regime_label"] = macro_json.get("regime_state", "TRANSITIONAL")
    if "regime_probability" not in macro_json:
        macro_json["regime_probability"] = macro_json.get("macro_conviction", 0.55)
    if "vix_spot" not in macro_json:
        _report = payload["data"].get("report_json", {})
        _vts = _report.get("vix_term_structure", {})
        macro_json["vix_spot"] = _vts.get("vix_spot") or _vts.get("vix9d") or 18.0
    if "macro_filter" not in macro_json:
        _fh = payload["data"].get("fung_hsieh_csv", "")
        macro_json["macro_filter"] = "GO" if "GO" in str(_fh).upper() and "NO_GO" not in str(_fh).upper() else "NO_GO"
    if "sector_lead" not in macro_json:
        macro_json["sector_lead"] = []
    if "sector_avoid" not in macro_json:
        macro_json["sector_avoid"] = []
    if "size_multiplier" not in macro_json:
        macro_json["size_multiplier"] = 0.75
    if "trigger_required" not in macro_json:
        macro_json["trigger_required"] = macro_json.get("macro_conviction", 0.6) < 0.70

    # ── SECTOR ROTATION safety net (v1.1) ────────────────────────────────────
    # If GPT did not produce sector_rotation block, derive from sector_lead/avoid
    if "sector_rotation" not in macro_json or not isinstance(macro_json.get("sector_rotation"), dict):
        _sector_lead  = macro_json.get("sector_lead",  []) or []
        _sector_avoid = macro_json.get("sector_avoid", []) or []
        _ETF_TO_GICS  = {
            "XLK": "Information Technology", "XLV": "Health Care",
            "XLF": "Financials",             "XLY": "Consumer Discretionary",
            "XLP": "Consumer Staples",       "XLI": "Industrials",
            "XLE": "Energy",                 "XLB": "Materials",
            "XLRE": "Real Estate",           "XLC": "Communication Services",
            "XLU": "Utilities",
        }
        _ALL_GICS = list(_ETF_TO_GICS.values())
        _bias_map = {}
        for _etf in _sector_lead:
            _g = _ETF_TO_GICS.get(str(_etf).upper(), str(_etf))
            _bias_map[_g] = "TAILWIND"
        for _etf in _sector_avoid:
            _g = _ETF_TO_GICS.get(str(_etf).upper(), str(_etf))
            if _g not in _bias_map:
                _bias_map[_g] = "HEADWIND"
        for _g in _ALL_GICS:
            if _g not in _bias_map:
                _bias_map[_g] = "NEUTRAL"
        macro_json["sector_rotation"] = {
            "strongest_sectors": [_ETF_TO_GICS.get(str(e).upper(), str(e)) for e in _sector_lead],
            "weakest_sectors":   [_ETF_TO_GICS.get(str(e).upper(), str(e)) for e in _sector_avoid],
            "rotation_signal":   "MIXED_SIGNALS",
            "sector_bias_map":   _bias_map,
        }
        log.info("POST-PROCESS: sector_rotation derived from sector_lead/avoid fallback")
    else:
        # Ensure all 11 GICS sectors present in sector_bias_map — fill missing with NEUTRAL
        _sr = macro_json["sector_rotation"]
        _sbm = _sr.setdefault("sector_bias_map", {})
        _REQUIRED_GICS = [
            "Information Technology", "Health Care", "Financials",
            "Consumer Discretionary", "Consumer Staples", "Industrials",
            "Energy", "Materials", "Real Estate", "Communication Services", "Utilities",
        ]
        for _g in _REQUIRED_GICS:
            if _g not in _sbm:
                _sbm[_g] = "NEUTRAL"
        log.info("POST-PROCESS: sector_rotation block validated — %d sectors covered", len(_sbm))
    if "horizon_routing" not in macro_json:
        macro_json["horizon_routing"] = {
            "1_5d": {
                "bias":             macro_json.get("dir_bias", "NEUTRAL"),
                "bullish_prob_pct": 50.0,
                "engine_mode":      "WAIT_FOR_TRIGGER",
                "action":           "REDUCED_SIZE_LONG_LEADERSHIP_ONLY",
                "size_multiplier":  min(float(macro_json.get("size_multiplier", 0.75)), 0.50),
                "block_conditions": [
                    "No trigger confirmation on entry",
                    "Macro conviction below full-size threshold",
                ],
            },
            "6_10d": {
                "bias":             macro_json.get("dir_bias", "NEUTRAL"),
                "bullish_prob_pct": 50.0,
                "engine_mode":      "WAIT_FOR_TRIGGER",
                "action":           "REDUCED_SIZE_LONG_LEADERSHIP_ONLY",
                "size_multiplier":  min(float(macro_json.get("size_multiplier", 0.75)), 0.55),
                "block_conditions": [
                    "Forward bias insufficient for full-size entry",
                    "Trigger confirmation required",
                ],
            },
            "11_20d": {
                "bias":             macro_json.get("dir_bias", "NEUTRAL"),
                "bullish_prob_pct": 50.0,
                "engine_mode":      "WAIT_FOR_TRIGGER",
                "action":           "MONITOR_ONLY_TRIGGER_REQUIRED",
                "size_multiplier":  min(float(macro_json.get("size_multiplier", 0.75)), 0.60),
                "block_conditions": [
                    "Extended horizon requires stronger confirmation",
                    "LLR_TRUE required before execution",
                    "Avoid if sector leadership weakens",
                ],
            },
        }
    # ─────────────────────────────────────────────────────────────────────────

    _extras = macro_json.setdefault("extras", {})

    # conviction_score: must equal macro_conviction
    if "conviction_score" not in _extras:
        _cv = macro_json.get("macro_conviction", 0.60)
        try:
            _extras["conviction_score"] = float(_cv)
        except (TypeError, ValueError):
            _extras["conviction_score"] = 0.60
        log.info("POST-PROCESS: injected conviction_score = %s", _extras["conviction_score"])

    # vix_contango: VIX3M - VIX9D spread from report JSON if available
    if "vix_contango" not in _extras:
        _vix_contango = None
        _report = payload["data"].get("report_json", {})
        _vts = _report.get("vix_term_structure", {})
        _v3m = _vts.get("vix3m")
        _v9d = _vts.get("vix9d")
        if _v3m and _v9d:
            try:
                _vix_contango = round(float(_v3m) - float(_v9d), 4)
            except (TypeError, ValueError):
                pass
        # Fallback: check extras.vix_term sub-block Claude may have written
        if _vix_contango is None:
            _vt = _extras.get("vix_term", {})
            _sp = _vt.get("spread")
            if _sp is not None:
                try:
                    _vix_contango = round(float(_sp), 4)
                except (TypeError, ValueError):
                    pass
        # Final fallback: derive from vol_mode — CONTANGO = positive, BACKWARDATION = negative
        if _vix_contango is None:
            _vm = str(macro_json.get("vol_mode", "")).upper()
            _vix_contango = 0.128 if "CONTANGO" in _vm else -0.5 if "BACKWARDATION" in _vm else 0.05
        _extras["vix_contango"] = _vix_contango
        log.info("POST-PROCESS: injected vix_contango = %s", _vix_contango)

    # Also inject aliased fields that pipeline _flatten_macro walks for
    # Note: risk_on_switch removed — duplicate of top-level risk_on_off_switch
    if "volatility_mode" not in _extras:
        _extras["volatility_mode"] = macro_json.get("vol_mode", "")
    if "liquidity_status" not in _extras:
        _extras["liquidity_status"] = macro_json.get("liquidity_pulse", "")

    # Confirmed Colab market_data overrides.
    # This prevents fresh VIX9D/VIX3M/VVIX/credit/GEX/sector data from being
    # lost when the model omits a field or the report JSON used a proxy.
    macro_json = apply_market_data_overrides(macro_json, payload)
    macro_json = apply_macro_input_governance(macro_json, payload)

    # Governed advisory sidecar.  Its policy section remains explicitly
    # disabled and it cannot overwrite any core macro or execution field.
    if _usmi is not None:
        try:
            macro_json = attach_us_money_index(macro_json, _usmi)
            log.info(
                "US Money Index attached: packet=%s quality=%s authority=%s",
                _usmi.get("packet_id"),
                _usmi.get("quality_status"),
                _usmi.get("authority"),
            )
        except Exception as _attach_error:
            macro_json["us_money_index_available"] = False
            macro_json["us_money_index_authority"] = "ADVISORY_ONLY"
            macro_json.setdefault("extras", {})["us_money_index_status"] = {
                "status": "INVALID_UNAVAILABLE",
                "error": str(_attach_error),
            }
            log.warning("US Money Index rejected; continuing without it: %s", _attach_error)
    else:
        macro_json["us_money_index_available"] = False
        macro_json["us_money_index_authority"] = "ADVISORY_ONLY"
        if _usmi_error is not None:
            macro_json.setdefault("extras", {})["us_money_index_status"] = {
                "status": "INVALID_UNAVAILABLE",
                "error": str(_usmi_error),
            }

    from contracts.macro_health import attach_research_context, assess_macro_health, health_exit_code
    macro_json = attach_research_context(macro_json, macro_path, bound=_research_bound)
    if _replacement_bindings is not None:
        _extras=macro_json.setdefault('extras',{})
        for _old in ('us_money_index','us_money_index_status','macro_enrichment_delta','economic_events','news_status','events_status','event_status'):
            _extras.pop(_old,None)
        _extras['research_feed_lifecycle']={'mode':'ACTIVE_V3','retired':['usmi','news','events'],
            'bindings':_replacement_bindings,'authority':'ADVISORY_ONLY'}
        for _kind,_binding in _replacement_bindings.items():
            _extras.setdefault('research_source_manifest',{})[_kind]=dict(_binding,accepted_raw_sha256=_binding['sha256'])
    # Normalise horizon routing before validation (ensures 11_20d always present)
    macro_json = normalise_horizon_routing(macro_json)
    validate_macro_output_coherence(macro_json, payload)

    # Validate
    all_pass, missing = validate_macro_json(macro_json)
    if not all_pass:
        log.warning("VALIDATION: %d fields missing: %s", len(missing), missing)
    else:
        log.info("VALIDATION: All required fields present ✅")

    # Add builder metadata
    macro_json["_builder_metadata"] = {
        "built_at":      datetime.now(timezone.utc).isoformat(),
        "built_by":      "build_macro_json.py",
        "model":         MODEL,
        "files_used":    payload["files_found"],
        "files_used_by_key": payload.get("files_found_by_key", {}),
        "files_missing": payload["files_missing"],
        "update_mode":   payload.get("update_mode", "FULL"),
        "update_keys":   payload.get("update_keys", []),
        "input_manifest_id": payload["input_manifest"]["manifest_id"],
        "input_manifest_sha256": payload["input_manifest"]["manifest_sha256"],
        "input_manifest": payload["input_manifest"],
        "input_consumption_status": "COMPLETE",
        "input_consumption_ledger": compact_context(build_macro_prompt_context(payload))["input_consumption_ledger"],
        "validation":    "PASS" if all_pass else f"FAIL - missing: {missing}",
    }

    raw_report = payload.get("data", {}).get("report_json", {})
    if isinstance(raw_report, str):
        raw_report = json.loads(raw_report)
    macro_json["_builder_metadata"]["schema_validation"] = "PASS" if all_pass else "FAIL"
    macro_json["_builder_metadata"]["prompt_projection"]=payload.get('prompt_projection_receipt')
    if _delivery_config_path.is_file():
        for _feed, _binding in _accepted_inputs.items():
            macro_json.setdefault('extras', {}).setdefault('research_source_manifest', {}).setdefault(_feed, {}).update(
                accepted_raw_sha256=_binding['accepted_raw_sha256'],
                accepted_revision=_binding['revision'])

    macro_json["macro_health"] = assess_macro_health(macro_json, report=raw_report, producer_checks=_producer_checks)
    if all_pass and macro_json["macro_health"]["status"] == "DEGRADED":
        macro_json["_builder_metadata"]["validation"] = "DEGRADED"
    macro_json["_builder_metadata"]["input_consumption_status"] = (
        "COMPLETE_WITH_DEGRADED_EVIDENCE" if macro_json["macro_health"]["status"] == "DEGRADED"
        else "COMPLETE_WITH_LIMITATIONS" if macro_json["macro_health"].get("warnings") else "COMPLETE")
    from macro_board.operating_cycle import load_policy as load_cycle_policy
    narrative_receipt = publish_handoff(
        narrative_draft, response=narrative_response, manifest=payload['input_manifest'],
        evidence_cutoff=narrative_evidence_cutoff, authored_at=narrative_authored_at,
        macro_dir=macro_path, state_dir=PIPELINE_MACRO_DIR / 'narrative', policy=load_cycle_policy(),
        update_mode=payload.get('update_mode', 'FULL'), schema_valid=all_pass,
        raw_response=getattr(narrative_response, 'raw_text', None),
        response_metadata=getattr(narrative_response, 'provider_metadata', None))
    if payload.get('update_mode', 'FULL') == 'FULL':
        macro_json['_builder_metadata']['narrative_handoff'] = narrative_receipt
    macro_json['_builder_metadata']['analysis_built_at'] = narrative_authored_at
    log.info('Narrative handoff: %s (ACK approval remains separate)', narrative_receipt['status'])

    # Archive and publish the immutable input identity before advancing the
    # macro latest pointer.
    if manifest_receipt is None:
        manifest_receipt = publish_macro_input_manifest(
            payload["input_manifest"],
            PIPELINE_MACRO_DIR / "input_manifests",
            macro_path / "macro_input_manifest_latest.json",
            evidence_root=PIPELINE_MACRO_DIR / "input_evidence",
        )
    log.info(
        "Published macro input manifest: %s (%s)",
        manifest_receipt["manifest_id"], manifest_receipt["manifest_sha256"][:16],
    )

    # Write the dropbox output atomically. Readers observe either the complete
    # prior packet or the complete new packet, never a partially written JSON.
    output_temporary = output_path.with_name(output_path.name + ".tmp")
    with open(output_temporary, "w", encoding="utf-8") as f:
        json.dump(macro_json, f, indent=2, allow_nan=False)
    output_temporary.replace(output_path)
    log.info("Written: %s (%.1f KB)", output_path, output_path.stat().st_size / 1024)

    # WP0-06: archive the deterministic advisory packet before publishing a
    # mutable latest pointer. Replays bind to this packet id and hash.
    macro_packet = build_macro_quant_packet(macro_json, output_path)
    archive_receipt = archive_macro_packet(
        macro_packet, PIPELINE_MACRO_DIR / "archive"
    )
    log.info(
        "Archived macro packet: %s (%s)",
        archive_receipt["packet_id"], archive_receipt["sha256"][:16],
    )

    # Advance every legacy reader projection from the same authoritative bytes.
    try:
        projection_receipt = publish_macro_projections(output_path)
        log.info(
            "Published synchronized macro projections: %s",
            projection_receipt["sha256"][:16],
        )
    except Exception as e:
        raise RuntimeError(f"macro projection publication failed: {e}") from e

    # Summary
    print()
    print("=" * 60)
    print("BUILD " + macro_json["macro_health"]["status"])
    print("=" * 60)
    print(f"  Output     : {output_path}")
    # Keep terminal output compatible with the default Windows cp1252 codepage.
    print(f"  Schema     : {'PASS' if all_pass else 'FAIL'}")
    print(f"  Health     : {macro_json['macro_health']['status']}")
    print(f"  Issues     : {','.join(macro_json['macro_health']['issues']) or 'NONE'}")
    print(f"  Blocking   : {','.join(macro_json['macro_health'].get('blocking_issues', [])) or 'NONE'}")
    print(f"  Limitations: {','.join(macro_json['macro_health'].get('warnings', [])) or 'NONE'}")
    print()
    print("  Key fields:")
    for f in ["regime_state","dir_bias","vol_mode",
              "risk_on_off_switch","macro_conviction","macro_filter"]:
        print(f"    {f:<25s}: {macro_json.get(f,'MISSING')}")
    print()
    print("  Next steps:")
    print("  1. Verify key fields above look correct for today")
    print("  2. python rapid_rotation_flag.py")
    print("  3. python intelligent_orchestrator.py --evening")
    print("=" * 60)


    if args.health_exit_code:
        return health_exit_code(macro_json['macro_health'], schema_valid=all_pass)
    return 0


if __name__ == "__main__":
    sys.exit(main())
