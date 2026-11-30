#!/usr/bin/env python3
"""
AVSHUNTER DISCOVERY ULTIMATE v1.0
==================================

COMBINES:
1. v15_fixed full discovery (643+ candidates with tiers/scoring)
2. Enhanced early position detection (50-150 early signals)
3. Crabel/Precor integration (Wyckoff state machine)

TIERS:
- TIER 0 (EARLY): 5-10 days before trigger, enter 33%
- TIER 1 (CONFIRMED): Triggered now, enter 100%
- TIER 2 (OBSERVE): Developing, monitor
- TIER 3 (WATCH): Early stage, low confidence

OUTPUT:
- discovery_candidates_ultimate_<TS>.csv (all signals)
- discovery_lifecycle_<TS>.csv (one governed outcome per input ticker)
- final_watchlist_ultimate_<TS>.csv (top ranked)
- early_positions_ultimate_<TS>.csv (Tier 0 only)
- discovery_summary_ultimate_<TS>.json

Usage:
    python avshunter_discovery_ULTIMATE.py --universe data/universe/polygon_liquid_universe.csv --force-update
"""

from __future__ import annotations

import argparse
import json
import math
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from WyckoffEngine_3101_v2 import WyckoffEngine_3101_v2 as WyckoffEngine
from polygon_data_fetcher import PolygonDataFetcher
from wyckoff_crabel_precor_logic_v2 import process_precore_signal
from wyckoff_phase_validator import prefixed_validation_fields, validate_wyckoff_phase
from contracts.direction_governance import (
    assess_thesis_geometry,
    candidate_geometry_shadow_fields,
    legacy_direction_adapter_v1,
    resolve_discovery_thesis_direction,
    side_assignment_runtime,
)
from domain.structure_behaviour.engine import analyse_ticker as analyse_behaviour
from domain.structure_behaviour.policy import load_policy as load_behaviour_policy
from domain.structure_mode_phase import resolve_mode_phase_identity
from domain.thesis_tier import (discovery_horizon, discovery_order, discovery_win_probability, thesis_tier,
                                tier_policy)
try:
    from scripts.macro_quant_packet import (
        build_macro_quant_packet,
        macro_quant_columns_for_row,
        missing_macro_quant_packet,
    )
except Exception:
    from macro_quant_packet import (  # type: ignore
        build_macro_quant_packet,
        macro_quant_columns_for_row,
        missing_macro_quant_packet,
    )

# DISC-01: swing_fusion is the single authority for direction + intent.
# asymmetry_gate_swing computes structural entry/stop/target from shelf geometry.
# Both files exist; previous versions did not import them.
try:
    from swing_fusion import fuse_wyckoff_crabel
    from asymmetry_gate_swing import compute_asymmetry_swing
    from enums_structural import Direction, Intent
    _SWING_FUSION_AVAILABLE = True
except ImportError as _sf_err:
    _SWING_FUSION_AVAILABLE = False
    import logging as _sflog
    _sflog.getLogger("AVSHUNTER_ULTIMATE").warning(
        f"swing_fusion/asymmetry_gate not importable ({_sf_err}) — "
        "direction/intent from WyckoffEngine only, asymmetry geometry skipped"
    )


ROOT = Path(__file__).resolve().parent

# ============================= LOGGING =====================================

def setup_logger(level: str) -> logging.Logger:
    logger = logging.getLogger("AVSHUNTER_ULTIMATE")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not logger.handlers:
        ch = logging.StreamHandler()
        ch.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
        logger.addHandler(ch)
    return logger


# ============================= CONFIG ======================================

@dataclass
class UltimateConfig:
    """Enhanced configuration for ULTIMATE discovery"""
    
    # Universe filters
    min_price: float = 5.0
    max_price: float = 500.0
    min_avg_vol20: float = 500_000
    
    # Compression thresholds
    compression_max: float = 0.85          # Max for any compression
    extreme_compression: float = 0.60      # Extreme compression threshold
    
    # EARLY POSITION thresholds (LOOSER than v3.0)
    early_compression_min: float = 0.45    # Lowered from 0.50
    early_compression_max: float = 0.85    # Raised from 0.80
    early_days_in_range_min: int = 3       # Lowered from 5
    early_days_in_range_max: int = 15      # Raised from 10
    early_phase_min: float = 35.0          # Lowered from 40
    early_min_conditions: int = 2          # Lowered from 3
    
    # Tier thresholds
    tier1_min: float = 50.0
    tier2_min: float = 35.0
    tier3_min: float = 25.0
    
    # Data requirements
    min_bars: int = 30

    # Enhancement 4: Options viability proxy filters
    # Options desks trade movement x liquidity, not geometry.
    # Reject structurally interesting but economically useless names.
    min_adv_dollars: float = 2_500_000    # Min avg daily dollar volume (price x vol)
    min_atr_dollars: float = 0.40         # Min ATR in $ terms (options need movement)
    min_atr_pct: float = 1.0              # Min ATR as % of price (1% minimum)

    # Enhancement 5: Regime-adaptive composite floor
    # Markets do not distribute edge evenly. Tighten floors in risk-off.
    # RISK_ON:      standard floor (tier1_min = 50)
    # TRANSITIONAL: 68 floor already in assign_tier
    # RISK_OFF:     raise Tier 1 floor to 72 - only high-conviction setups
    risk_off_composite_floor: float = 72.0


REQUIRED_COLS = {"open", "high", "low", "close", "volume"}


# ============================= INDICATORS ==================================

def ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat([
        (df["high"] - df["low"]),
        (df["high"] - prev_close).abs(),
        (df["low"] - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    return true_range(df).rolling(period).mean()


def adx_14(df: pd.DataFrame, period: int = 14) -> float:
    """Calculate ADX(14) from OHLCV. Returns raw ADX value (0-100)."""
    try:
        high = df['high']
        low = df['low']
        close = df['close']
        tr = pd.concat([
            high - low,
            (high - close.shift(1)).abs(),
            (low - close.shift(1)).abs(),
        ], axis=1).max(axis=1)
        dm_p = high.diff()
        dm_m = -low.diff()
        dm_p = dm_p.where((dm_p > dm_m) & (dm_p > 0), 0.0)
        dm_m = dm_m.where((dm_m > dm_p) & (dm_m > 0), 0.0)
        atr_s = tr.ewm(span=period, adjust=False).mean()
        di_p = 100 * dm_p.ewm(span=period, adjust=False).mean() / atr_s
        di_m = 100 * dm_m.ewm(span=period, adjust=False).mean() / atr_s
        dx = 100 * (di_p - di_m).abs() / (di_p + di_m + 1e-10)
        adx_v = dx.ewm(span=period, adjust=False).mean()
        return round(float(adx_v.iloc[-1]), 2)
    except Exception:
        return 0.0


def atr_percentile_rank(df: pd.DataFrame, period: int = 14, lookback: int = 60) -> float:
    """ATR(14) percentile rank vs the ticker's own last-N-bar ATR history (0-100).
    <25 = genuinely compressed for this stock. This is NOT price-relative %."""
    try:
        high = df['high']
        low = df['low']
        close = df['close']
        tr = pd.concat([
            high - low,
            (high - close.shift(1)).abs(),
            (low - close.shift(1)).abs(),
        ], axis=1).max(axis=1)
        atr_series = tr.rolling(period).mean().dropna()
        hist = atr_series.tail(lookback)
        if len(hist) < 10:
            return 50.0
        current_atr = float(hist.iloc[-1])
        rank = float((hist < current_atr).sum() / len(hist) * 100)
        return round(rank, 1)
    except Exception:
        return 50.0


def catalyst_proximity_bucket(days_to_trigger: float) -> str:
    """Bucket days_to_trigger into catalyst proximity label matching actuarial DB.
    WITHIN_3D  = imminent (strongest signal)
    WITHIN_10D = developing, high proximity
    FAR        = no near-term trigger (default)
    """
    try:
        d = float(days_to_trigger)
    except (TypeError, ValueError):
        return 'FAR'
    if d <= 3:
        return 'WITHIN_3D'
    if d <= 10:
        return 'WITHIN_10D'
    return 'FAR'


def rolling_vwap(df: pd.DataFrame, window: int = 20) -> pd.Series:
    typical_price = (df["high"] + df["low"] + df["close"]) / 3
    return (typical_price * df["volume"]).rolling(window).sum() / df["volume"].rolling(window).sum()


# ============================= TREND MATURITY HELPERS =======================
# Used for intent reconciliation and Intelligence Lab display.
# These resolve the SELL SETUP / BUYERS contradiction and Phase E misclassification.

def _get_dominant_trend(df: pd.DataFrame) -> str:
    """Returns BULLISH / BEARISH / MIXED based on daily EMA stack alignment."""
    try:
        e9  = df['EMA9'].iloc[-1]
        e21 = df['EMA21'].iloc[-1]
        e50 = df['EMA50'].iloc[-1]
        e200 = df['EMA200'].iloc[-1]
        if e9 > e21 > e50 > e200:
            return 'BULLISH'
        if e9 < e21 < e50 < e200:
            return 'BEARISH'
        return 'MIXED'
    except Exception:
        return 'MIXED'


def _get_ema_stack(df: pd.DataFrame) -> str:
    """Returns ALIGNED / MIXED for EMA 9/21/50/200 bullish perfect stack."""
    try:
        e9  = df['EMA9'].iloc[-1]
        e21 = df['EMA21'].iloc[-1]
        e50 = df['EMA50'].iloc[-1]
        e200 = df['EMA200'].iloc[-1]
        return 'ALIGNED' if e9 > e21 > e50 > e200 else 'MIXED'
    except Exception:
        return 'MIXED'


def _days_above_ema50(df: pd.DataFrame) -> int:
    """Counts consecutive bars where close > EMA50 from the most recent bar backwards."""
    try:
        above = (df['close'] > df['EMA50']).astype(int)
        # Walk backwards from most recent
        count = 0
        for v in reversed(above.values):
            if v == 1:
                count += 1
            else:
                break
        return int(count)
    except Exception:
        return 0


def _pct_from_52w_low(df: pd.DataFrame) -> float:
    """Returns % gain from 52-week low to current price."""
    try:
        window = min(252, len(df))
        low_52w = df['low'].tail(window).min()
        px = df['close'].iloc[-1]
        if low_52w <= 0:
            return 0.0
        return round((px - low_52w) / low_52w * 100, 1)
    except Exception:
        return 0.0


def _reconcile_intent(
    raw_intent: str,
    precor_control: str,
    wyckoff_control: str,
    df: pd.DataFrame,
) -> str:
    """
    Reconcile precor_intent against control state to eliminate contradictions.

    Rules (in priority order):
    1. If SELL_SETUP but either control is BUYERS → downgrade to TRANSITION
    2. If BUY_SETUP but either control is SELLERS and dominant trend is BEARISH → downgrade to TRANSITION
    3. If dominant trend is strongly BULLISH (EMA stack + 60+ days above EMA50) and
       intent is SELL_SETUP → override to BUY_SETUP (trend-continuation setup)
    4. Otherwise pass through unchanged.

    The raw intent is always preserved in precor_intent_raw for auditability.
    """
    if not raw_intent:
        return raw_intent

    intent = raw_intent.upper().replace(' ', '_')
    dominant_trend = _get_dominant_trend(df)
    days_above = _days_above_ema50(df)
    pct_from_low = _pct_from_52w_low(df)
    ema_stack = _get_ema_stack(df)

    # Rule 1 — SELL_SETUP with buyer control is a contradiction
    if intent == 'SELL_SETUP':
        if precor_control.upper() == 'BUYERS' or wyckoff_control.upper() == 'BUYERS':
            return 'TRANSITION'

    # Rule 2 — BUY_SETUP with seller control in a downtrend is suspicious
    if intent == 'BUY_SETUP':
        if precor_control.upper() == 'SELLERS' or wyckoff_control.upper() == 'SELLERS':
            if dominant_trend == 'BEARISH':
                return 'TRANSITION'

    # Rule 3 — Strong uptrend override: SELL_SETUP in a mature bull trend → BUY_SETUP
    # This catches AROC-type Phase E continuation stocks
    if intent == 'SELL_SETUP':
        if dominant_trend == 'BULLISH' and ema_stack == 'ALIGNED' and days_above >= 40 and pct_from_low >= 25:
            return 'BUY_SETUP'

    return raw_intent  # pass through unchanged if no rule fires


# ============================= CRABEL COMPRESSION ==========================

def crabel_compression(df: pd.DataFrame, cfg: UltimateConfig) -> Dict:
    """Enhanced Crabel compression detection with universe-relative percentile scoring.

    Enhancement 2: ATR compression is now assessed relative to the stock's own
    60-day ATR history (percentile rank), not just absolute thresholds.
    A compression_ratio of 0.70 means different things for NVDA vs a utility.
    Percentile < 25 = genuinely unusual compression for THIS stock.
    """
    def _typed_state(result: Dict, state: str) -> Dict:
        result["state"] = state
        return result

    if len(df) < cfg.min_bars:
        return _typed_state(
            {"passed": False, "reason": "INSUFFICIENT_BARS", "compression": np.nan, "score": 0},
            "DATA_INSUFFICIENT",
        )
    
    tmp = df[["high", "low", "volume"]].copy()
    tmp["range"] = tmp["high"] - tmp["low"]
    tmp["atr7"] = tmp["range"].rolling(7).mean()
    tmp["atr20"] = tmp["range"].rolling(20).mean()
    tmp["compression"] = tmp["atr7"] / tmp["atr20"]
    
    cur = tmp.iloc[-1]
    comp = float(cur["compression"]) if not pd.isna(cur["compression"]) else np.nan
    
    if pd.isna(comp):
        return _typed_state(
            {"passed": False, "reason": "NO_VALID_COMPRESSION",
             "compression": comp, "score": 0},
            "DATA_INSUFFICIENT",
        )
    if comp > cfg.compression_max:
        return _typed_state(
            {"passed": False, "reason": "NO_COMPRESSION", "compression": comp, "score": 0},
            "NONE",
        )
    
    # Enhancement 2: Universe-relative percentile rank of compression
    # How compressed is this stock vs its own 60-day history?
    comp_series = tmp["compression"].dropna().tail(60)
    if len(comp_series) >= 10:
        comp_pct_rank = float((comp_series < comp).sum() / len(comp_series) * 100)
    else:
        comp_pct_rank = 50.0  # insufficient history — neutral

    # Volume percentile rank (relative dryness vs own history)
    vol_series = df["volume"].tail(60)
    vol_20ma = df["volume"].rolling(20).mean()
    cur_vol_ratio = df["volume"].iloc[-1] / vol_20ma.iloc[-1] if vol_20ma.iloc[-1] > 0 else 1.0
    vol_series_ratios = (df["volume"] / vol_20ma).dropna().tail(60)
    if len(vol_series_ratios) >= 10:
        vol_pct_rank = float((vol_series_ratios < cur_vol_ratio).sum() / len(vol_series_ratios) * 100)
    else:
        vol_pct_rank = 50.0

    # NR7 detection
    tmp["is_nr7"] = tmp["range"] == tmp["range"].rolling(7).min()
    tmp["vol_20ma"] = df["volume"].rolling(20).mean()
    tmp["vol_ratio"] = df["volume"] / tmp["vol_20ma"]
    
    cur = tmp.iloc[-1]
    is_nr7 = bool(cur["is_nr7"]) if not pd.isna(cur.get("is_nr7")) else False
    vol_ratio = float(cur["vol_ratio"]) if not pd.isna(cur.get("vol_ratio")) else 1.0
    
    # Scoring — base score from absolute thresholds (preserved)
    score = 65
    pattern = "Moderate"
    
    if is_nr7 and vol_ratio < 0.8:
        score, pattern = 90, "NR7+LowVol"
    elif is_nr7:
        score, pattern = 75, "NR7"
    elif comp < cfg.extreme_compression:
        score, pattern = 85, "Extreme"

    # Enhancement 2: Percentile bonus — reward genuinely rare compression
    # comp_pct_rank < 25 means this is in the bottom quartile of its own history
    if comp_pct_rank < 15:
        score = min(100, score + 10)  # Extremely rare compression
        pattern = pattern + "+UltraRare"
    elif comp_pct_rank < 25:
        score = min(100, score + 5)   # Unusual compression
        pattern = pattern + "+Rare"

    # Vol dryness bonus — bottom quartile of own vol history
    if vol_pct_rank < 25:
        score = min(100, score + 5)
    
    result = {
        "passed": True,
        "reason": "OK",
        "compression": comp,
        "score": score,
        "pattern": pattern,
        "is_nr7": is_nr7,
        "vol_ratio": vol_ratio,
        "comp_pct_rank": round(comp_pct_rank, 1),
        "vol_pct_rank": round(vol_pct_rank, 1),
    }
    # A qualifying NR7 or extreme ratio is READY; other qualifying
    # compression is COILING. These are structural hypotheses, not EV claims.
    return _typed_state(
        result, "READY" if is_nr7 or comp < cfg.extreme_compression else "COILING"
    )


# ============================= EARLY POSITION DETECTION ====================

def detect_early_position(df: pd.DataFrame, wyckoff_data: dict, precor_data: dict, cfg: UltimateConfig) -> Optional[dict]:
    """
    PURE COMPRESSION EARLY DETECTION - NO WYCKOFF PHASE REQUIRED
    Goal: Catch 50-150 setups BEFORE confirmation (5-10 days early)
    
    KEY: Focuses ONLY on compression + range + volume
    Does NOT wait for Wyckoff phase confirmation (that's Tier 1)
    """
    
    if len(df) < cfg.min_bars:
        return None
    
    # === 1. COMPRESSION BUILDING ===
    atr_series = atr(df, 14)
    atr_current = atr_series.iloc[-1]
    atr_60_avg = atr_series.tail(60).mean()
    
    atr_slope = atr_series.diff(5).iloc[-1]
    compression_building = atr_slope < 0  # ANY decline (removed strict -0.005)
    
    compression_ratio = atr_current / atr_60_avg if atr_60_avg > 0 else 1.0
    compression_in_zone = cfg.early_compression_min < compression_ratio < cfg.early_compression_max
    
    # === 2. RANGE FORMATION ===
    recent = df.tail(30)
    high_level = recent['high'].max()
    low_level = recent['low'].min()
    range_size = high_level - low_level
    
    if range_size == 0:
        return None
    
    tolerance_amt = range_size * 0.20  # 20% tolerance (looser)
    
    days_in_range = 0
    for i in range(len(recent) - 1, -1, -1):
        row = recent.iloc[i]
        near_high = (high_level - row['high']) < tolerance_amt
        near_low = (row['low'] - low_level) < tolerance_amt
        
        if near_high or near_low:
            days_in_range += 1
        else:
            break
    
    range_forming = cfg.early_days_in_range_min <= days_in_range <= cfg.early_days_in_range_max
    
    # === 3. VOLUME DECLINING ===
    vol_ma_5 = df['volume'].rolling(5).mean()
    vol_ma_20 = df['volume'].rolling(20).mean()
    
    volume_declining = (
        vol_ma_5.iloc[-1] < vol_ma_20.iloc[-1] * 0.85  # 85% threshold (looser)
        if not pd.isna(vol_ma_5.iloc[-1]) and not pd.isna(vol_ma_20.iloc[-1])
        else False
    )
    
    # === 4. PRICE STABILITY (NEW) ===
    recent_5 = df.tail(5)
    price_range_5d = (recent_5['high'].max() - recent_5['low'].min())
    avg_price = recent_5['close'].mean()
    
    price_stable = (price_range_5d / avg_price) < 0.10 if avg_price > 0 else False  # <10% range
    
    # === 5. CRABEL/PRECOR BONUS (OPTIONAL) ===
    crabel_bonus = 0
    crabel_state = 'NONE'
    
    if precor_data:
        crabel_state = precor_data.get('crabel_compression_state', 'NONE')
        control_state = precor_data.get('control_state', 'EQUILIBRIUM')
        
        if crabel_state in ['COILING', 'CRABEL_READY']:
            crabel_bonus = 15
        
        if control_state in ['BUYERS', 'SELLERS']:
            crabel_bonus += 10
    
    # === 6. CALCULATE SCORE (NO WYCKOFF PHASE) ===
    score = 0
    conditions = []
    
    if compression_building and compression_in_zone:
        score += 35
        conditions.append("compression")
    
    if range_forming:
        score += 30
        conditions.append("range")
    
    if volume_declining:
        score += 25
        conditions.append("volume_dry")
    
    if price_stable:
        score += 10
        conditions.append("price_stable")
    
    score += crabel_bonus
    if crabel_bonus > 0:
        conditions.append("crabel_bonus")
    
    # === 7. DECISION - 2 of 4 base conditions + score >= 50 ===
    base_conditions = ["compression", "range", "volume_dry", "price_stable"]
    base_met = sum(1 for c in conditions if c in base_conditions)
    
    # Qualify if: 2+ base conditions AND score >= 50
    if base_met >= 2 and score >= 50:
        
        current_price = float(df['close'].iloc[-1])
        stop_loss = current_price * 0.97
        
        # F4 19 Sep 2026: distance to trigger is measured from the compression range edge, not a
        # compression-ratio bucket lookup unrelated to actual price distance.
        distance_to_trigger_price = min(abs(high_level - current_price), abs(current_price - low_level))
        distance_to_trigger_pct = round(distance_to_trigger_price / current_price, 4) if current_price > 0 else None
        if atr_current > 0:
            days_to_trigger = max(1, min(20, round(distance_to_trigger_price / atr_current)))
            days_to_trigger_source = 'ATR_DISTANCE_TO_RANGE_EDGE'
        else:
            days_to_trigger = 10
            days_to_trigger_source = 'ATR_UNAVAILABLE_DEFAULT_10'
        
        # Get phase for info only (NOT required)
        phase = str(wyckoff_data.get('current_phase', 'UNKNOWN')).upper()
        phase_strength = float(wyckoff_data.get('phase_evidence_strength', 0))
        
        if precor_data:
            precor_phase = precor_data.get('wyckoff_phase', '')
            precor_phase_conf = precor_data.get('wyckoff_phase_conf', 0.0)
            if precor_phase and precor_phase_conf > phase_strength:
                phase = precor_phase
                phase_strength = precor_phase_conf
        
        return {
            'tier': 0,  # Integer for tier_counts
            'tier_label': 'TIER_0_EARLY',
            'signal_type': 'EARLY_POSITION',
            'entry_size': 0.33,
            'entry_price': float(current_price),
            'stop_loss': round(stop_loss, 2),
            'stop_pct': 3.0,
            'days_in_range': days_in_range,
            'days_to_trigger': days_to_trigger,
            'days_to_trigger_source': days_to_trigger_source,
            'distance_to_trigger_pct': distance_to_trigger_pct,
            'compression_ratio': round(compression_ratio, 3),
            'early_formation_score': score,
            'conditions_met': conditions,
            'base_conditions_count': base_met,
            'phase': phase,
            'phase_strength': round(phase_strength, 1),
            'crabel_state': crabel_state,
            'control_state': precor_data.get('control_state', 'UNKNOWN') if precor_data else 'UNKNOWN',
        }
    
    return None


# ============================= TIER ASSIGNMENT =============================

def assign_tier(wyckoff_score: float, crabel_score: float, composite_score: float, cfg: UltimateConfig) -> int:
    """Assign a macro-agnostic tier from ticker evidence only."""
    if composite_score >= cfg.tier1_min:
        return 1
    elif composite_score >= cfg.tier2_min:
        return 2
    elif composite_score >= cfg.tier3_min:
        return 3
    else:
        return 4  # Rejected

# Tier 3 is the macro-agnostic watch bucket between the configured structural
# evidence floors. External regime state cannot move a ticker between tiers.


def calculate_composite_score(wyckoff_score: float, crabel_score: float) -> float:
    """Calculate composite score"""
    
    if crabel_score > 0:
        # Both Wyckoff + Crabel
        return (wyckoff_score * 0.6) + (crabel_score * 0.4)
    else:
        # Wyckoff only
        return wyckoff_score


def calculate_win_probability(wyckoff_score: float, crabel_score: float) -> float:
    """Estimate win probability"""
    
    composite = calculate_composite_score(wyckoff_score, crabel_score)
    
    # Base probability from composite score
    base_prob = 40.0 + (composite * 0.25)
    
    # Cap at realistic levels
    return min(75.0, max(35.0, base_prob))


# ============================= STATE PRIOR WEIGHTING =======================

# External-macro state priors were retired from production authority. The only
# remaining adjustment is derived from the ticker's own trend maturity.
_LATE_TREND_PENALTY = -8.0


def _wyckoff_phase_to_bucket(phase: str) -> str:
    """
    Map Wyckoff sub-phase to granular bucket preserving setup completeness.

    Wyckoff sub-phases represent distinct structural locations with different
    probability profiles. Collapsing A, B, C → 'ACCUMULATION' loses the most
    important information: Phase C (spring/test) is the highest-probability
    entry in the entire cycle. Phase A is still supply exhaustion with no
    confirmation — categorically different from Phase C.

    This is the granular bucket used for setup quality scoring.
    The broad bucket (ACCUMULATION/MARKUP/DISTRIBUTION) is preserved separately
    for actuarial DB state hash backward compatibility.

      ACCUMULATION_EARLY   — Phase A/B: cause building, no spring yet
      ACCUMULATION_SPRING  — Phase C: spring or test confirmed (highest edge)
      MARKUP_ENTRY         — Phase D: sign of strength / last point of support
      MARKUP_CONTINUATION  — Phase E: markup underway
      DISTRIBUTION_EARLY   — Distribution A/B: buying exhaustion forming
      DISTRIBUTION_UTAD    — Distribution C: UTAD (highest PUT edge, mirrors spring)
      MARKDOWN             — Distribution D/E or confirmed decline
      UNKNOWN              — Insufficient evidence
    """
    p = str(phase).upper().strip()
    if p == 'A':                          return 'ACCUMULATION_EARLY'
    if p == 'B':                          return 'ACCUMULATION_EARLY'
    if p == 'C':                          return 'ACCUMULATION_SPRING'
    if p == 'D':                          return 'MARKUP_ENTRY'
    if p == 'E':                          return 'MARKUP_CONTINUATION'
    if 'DIST' in p and 'C' in p:          return 'DISTRIBUTION_UTAD'
    if 'DIST' in p:                       return 'DISTRIBUTION_EARLY'
    if 'MARKDOWN' in p or 'MARK_DOWN' in p: return 'MARKDOWN'
    return 'UNKNOWN'


def _normalise_event(raw: str) -> str:
    """
    Normalise dominant_event string to canonical uppercase form.
    Handles case variation, aliases, and missing values.
    Defect 3 fix: raw values may arrive as 'spring', 'SPRING', 'Spring',
    'Test_of_Spring' etc. All normalised here before use in scoring sets.
    """
    e = str(raw or 'TR').strip().upper().replace(' ', '_').replace('-', '_')
    aliases = {
        'SPRING':          'SPRING',
        'TEST':            'TEST',
        'TEST_OF_SPRING':  'TEST_OF_SPRING',
        'ST':              'TEST',           # Secondary Test alias
        'SOS':             'SOS',
        'SOW':             'SOW',
        'LPS':             'LPS',
        'LPSY':            'LPSY',
        'UTAD':            'UTAD',
        'UPTHRUST':        'UPTHRUST',
        'UT':              'UPTHRUST',        # Upthrust alias
        'SC':              'SC',
        'BC':              'BC',
        'AR':              'AR',
        'TR':              'TR',
        'NONE':            'TR',
        '':                'TR',
        'ABSORPTION_UP':   'AR',
        'ABSORPTION_DOWN': 'AR',
        'TREND_CONTINUATION': 'TR',
    }
    return aliases.get(e, e)


def _event_family(event_norm: str) -> str:
    """Map normalised event to broad family for Vanguard state routing."""
    bullish_rev   = {'SPRING', 'TEST_OF_SPRING', 'TEST'}
    bullish_cont  = {'SOS', 'LPS'}
    accum_press   = {'SC', 'AR'}
    bearish_rev   = {'UTAD', 'UPTHRUST'}
    bearish_cont  = {'SOW', 'LPSY'}
    dist_press    = {'BC'}
    if event_norm in bullish_rev:   return 'BULLISH_REVERSAL'
    if event_norm in bullish_cont:  return 'BULLISH_CONTINUATION'
    if event_norm in accum_press:   return 'ACCUMULATION_PRESSURE'
    if event_norm in bearish_rev:   return 'BEARISH_REVERSAL'
    if event_norm in bearish_cont:  return 'BEARISH_CONTINUATION'
    if event_norm in dist_press:    return 'DISTRIBUTION_PRESSURE'
    return 'RANGE_NEUTRAL'


def _dominant_event_bucket(event_norm: str) -> str:
    """Coarse bucket for actuarial state key."""
    HIGH = {'SPRING', 'UTAD', 'SOS', 'SOW', 'TEST_OF_SPRING'}
    MED  = {'TEST', 'LPS', 'LPSY', 'SC', 'BC', 'UPTHRUST', 'AR'}
    if event_norm in HIGH: return 'CONFIRMED_EVENT'
    if event_norm in MED:  return 'SECONDARY_EVENT'
    return 'RANGE_ONLY'


def _bucket_event_evidence(val: float) -> str:
    if val >= 80: return 'EXTREME'
    if val >= 60: return 'HIGH'
    if val >= 40: return 'MEDIUM'
    return 'LOW'


def _bucket_truth_confidence(val: float) -> str:
    if val >= 80: return 'ELITE'
    if val >= 60: return 'STRONG'
    if val >= 45: return 'ACCEPTABLE'
    return 'WEAK'


def _bucket_move_age(val) -> str:
    if val is None: return 'UNKNOWN'
    try:
        v = int(val)
        if v <= 2:  return 'FRESH'
        if v <= 5:  return 'ACTIVE'
        if v <= 10: return 'DEVELOPING'
        if v <= 20: return 'MATURE'
        return 'STALE'
    except (TypeError, ValueError):
        return 'UNKNOWN'


def _bucket_crabel(score: float, pattern: str = '') -> str:
    """
    Map crabel_score (0–100) and pattern to named compression bucket.
    RARE_COMPRESSION and ULTRA_RARE_COMPRESSION reserved for extreme events.
    """
    pat = str(pattern or '').upper()
    if score >= 90 or 'ULTRA' in pat:    return 'ULTRA_RARE_COMPRESSION'
    if score >= 71 or 'NR7+LOWVOL' in pat: return 'RARE_COMPRESSION'
    if score >= 57:                       return 'READY'
    if score >= 28:                       return 'COILING'
    if score > 0:                         return 'NONE'
    return 'NONE'


def _bar_days_old_safe(df) -> int:
    """
    Safely compute bar_data_days_old from df.attrs.
    Defect 2 fix: extracted from inline dict expression to named function.
    Returns 999 on any failure so downstream stale-check is safe.
    """
    try:
        data_as_of = str(getattr(df, 'attrs', {}).get('data_as_of', '') or '')
        if data_as_of in ('', 'UNKNOWN', 'None', 'nan'):
            return 999
        from datetime import date as _date
        return max(0, (_date.today() - _date.fromisoformat(data_as_of[:10])).days)
    except Exception:
        return 999


def _governed_bar_evidence(data_source: str, bar_days_old: int) -> tuple[bool, str, str]:
    """Return the governed stale flag, evidence state and reason code."""
    source = str(data_source or "UNKNOWN").strip().upper()
    stale = source == "STALE_CACHE" or int(bar_days_old) > 5
    if stale:
        return True, "APPROVED_FALLBACK", "STALE_SOURCE_FALLBACK"
    return False, "COMPLETED_SESSION", "CURRENT_CANONICAL_HISTORY"


def _wyckoff_phase_to_broad_bucket(phase: str) -> str:
    """
    Broad bucket for actuarial DB state hash — backward compatible.
    Used for wyckoff_phase_bucket field only (do not use for scoring).
    """
    p = str(phase).upper().strip()
    if p in ('D', 'E'):    return 'MARKUP'
    if p in ('A', 'B', 'C'): return 'ACCUMULATION'
    if 'DIST' in p:        return 'DISTRIBUTION'
    if 'MARKDOWN' in p:    return 'MARKDOWN'
    return 'UNKNOWN'


def apply_state_prior_adjustment(
    composite_score: float,
    phase: str,
    active_regime: str,
    trend_maturity: str = '',
    data_as_of: str = '',   # E1: YYYY-MM-DD — decay penalises stale signals
) -> tuple:
    """
    Apply ticker-derived trend-maturity adjustment to composite score.

    Returns:
        (adjusted_composite: float, prior_adj: float, prior_label: str)

    The adjustment is bounded to prevent extreme distortion:
        max boost: +15 points
        max penalty: -20 points

    ``active_regime`` is accepted for schema compatibility and lineage only;
    it cannot change the result.
    """
    bucket  = _wyckoff_phase_to_bucket(phase)
    regime  = str(active_regime).upper().strip()

    # Map regime aliases
    if regime in ('RISK_ON', 'BULL', 'BULLISH'):
        regime = 'RISK_ON'
    elif regime in ('RISK_OFF', 'BEAR', 'BEARISH'):
        regime = 'RISK_OFF'
    else:
        regime = 'TRANSITIONAL'

    # The former phase x external-macro adjustment changed candidate membership
    # whenever a separately refreshed narrative snapshot changed.  Keep macro
    # in output lineage, but remove it from the production score.  Technical
    # trend maturity remains valid ticker evidence and is retained.
    adj = 0.0
    maturity = str(trend_maturity).upper()
    if maturity in ('LATE', 'EXHAUSTED'):
        adj += _LATE_TREND_PENALTY

    # Bound the adjustment
    adj = max(-20.0, min(+15.0, adj))

    adjusted = composite_score + adj

    # Human-readable label for output column — defined BEFORE decay block
    # so the decay suffix can safely append to it.
    if adj > 5:
        label = f"CORE_TECHNICAL_BOOST({bucket}:{adj:+.0f})"
    elif adj < -5:
        label = f"CORE_TECHNICAL_PENALTY({bucket}:{adj:+.0f})"
    else:
        label = f"CORE_MACRO_AGNOSTIC({bucket}:{adj:+.0f})"

    # ── ENHANCEMENT 1: Signal decay (2026-04-16) ─────────────────────────────
    # Wyckoff phases have a half-life. A Phase C spring identified on Monday
    # can be a Phase D breakout by Wednesday — the original signal becomes a
    # late entry at full premium. Penalise composite by 3% per day of staleness
    # so fresh signals always rank above identical stale ones.
    # At 1 day stale: -3%.  At 3 days: -9%.  At 5 days: -15% (floor at -20%).
    try:
        from datetime import date as _date_cls
        if data_as_of:
            _data_dt  = _date_cls.fromisoformat(str(data_as_of)[:10])
            _days_old = max(0, (_date_cls.today() - _data_dt).days)
            _decay    = min(_days_old * 0.03, 0.20)   # 3%/day, cap 20%
            adjusted  = adjusted * (1.0 - _decay)
            if _days_old > 0:
                label = label + f"|DECAY-{_days_old}d({_decay*100:.0f}%)"
    except Exception:
        pass  # never block on date parsing failure

    return round(adjusted, 1), round(adj, 1), label


# ============================= DATA LOADING ================================

def load_universe(csv_path: Path) -> List[str]:
    df = pd.read_csv(csv_path)
    if "ticker" not in df.columns:
        raise ValueError("Universe CSV must have 'ticker' column")
    return df["ticker"].astype(str).str.upper().str.strip().dropna().unique().tolist()


def load_bars(
    data_dir: Path,
    ticker: str,
    polygon_fetcher: Optional[PolygonDataFetcher],
    force_update: bool,
    lookback_days: int,
) -> Optional[pd.DataFrame]:
    """
    Load OHLCV bars for a ticker.

    Returns a DataFrame with an extra attrs key:
      df.attrs["data_source"]  — "POLYGON_FRESH" | "STALE_CACHE" | "CACHE_OK"
      df.attrs["data_as_of"]   — ISO date string of the last bar, or "UNKNOWN"

    This metadata flows into the signal dict so the orchestrator can report
    how many tickers used stale data on any given run.
    """
    # CDS-2 active mode may short-circuit only when the canonical tail is fresh.
    # Keep a stale frame solely to request/merge its missing boundary; never
    # return it to Discovery as if it were current.
    canonical = None
    canonical_last_date = None
    _read_canonical_history = None
    _write_canonical_history = None
    _observe_canonical_history = None
    _canonical_is_fresh = None
    _canonical_max_staleness_days = 5
    try:
        from canonical_data.history_bridge import (
            DEFAULT_HISTORY_MAX_STALENESS_DAYS,
            canonical_history_is_fresh,
            observe_shadow_history,
            read_canonical_history,
            write_through_fetched_history,
        )
        _read_canonical_history = read_canonical_history
        _write_canonical_history = write_through_fetched_history
        _observe_canonical_history = observe_shadow_history
        _canonical_is_fresh = canonical_history_is_fresh
        _canonical_max_staleness_days = DEFAULT_HISTORY_MAX_STALENESS_DAYS
        canonical = read_canonical_history(ticker, max_staleness_days=None)
        if (
            canonical is not None
            and not canonical.empty
            and not force_update
            and canonical_history_is_fresh(canonical)
        ):
            return canonical
        if canonical is not None and not canonical.empty and "date" in canonical.columns:
            canonical_last_date = pd.to_datetime(
                canonical["date"], errors="coerce"
            ).max()
    except Exception as error:
        logging.getLogger("AVSHUNTER_ULTIMATE").debug(
            f"[{ticker}] CDS-2 canonical read unavailable: {error}"
        )

    csv_path = data_dir / f"{ticker}.csv"

    if not force_update and csv_path.exists():
        try:
            df = pd.read_csv(csv_path)
            df.columns = [c.lower().strip() for c in df.columns]

            if not REQUIRED_COLS.issubset(df.columns):
                return None

            if "date" in df.columns:
                df["date"] = pd.to_datetime(df["date"], errors="coerce")
                latest_date = df["date"].max()
                if pd.notna(latest_date):
                    days_old = (datetime.now() - latest_date).days
                    if days_old <= _canonical_max_staleness_days:
                        df = df.sort_values("date")
                        df.attrs["data_source"] = "CACHE_OK"
                        df.attrs["data_as_of"] = str(latest_date.date())
                        try:
                            if _write_canonical_history is not None:
                                _write_canonical_history(
                                    ticker,
                                    df,
                                    provider="LOCAL_CACHE",
                                    source_kind="DISCOVERY_CACHE_RECOVERY",
                                    source_run_id=os.getenv("AVSHUNTER_RUN_ID") or None,
                                )
                            if _read_canonical_history is not None:
                                refreshed = _read_canonical_history(ticker)
                                if refreshed is not None and not refreshed.empty:
                                    return refreshed
                            if _observe_canonical_history is not None:
                                _observe_canonical_history(ticker, df, consumer="DISCOVERY")
                        except Exception:
                            pass
                        return df
        except Exception as e:
            logging.getLogger("AVSHUNTER_ULTIMATE").debug(f"[{ticker}] CSV staleness check failed: {e}")

    if polygon_fetcher:
        try:
            end_date = datetime.now().strftime('%Y-%m-%d')
            if not force_update and pd.notna(canonical_last_date):
                start_date = (
                    canonical_last_date.date() + timedelta(days=1)
                ).isoformat()
            else:
                start_date = (
                    datetime.now() - timedelta(days=lookback_days)
                ).strftime('%Y-%m-%d')

            # Only the unmodified production method supports delegated commit.
            # Alternative/subclass fetchers retain the defensive write below.
            delegated_commit = (
                _write_canonical_history is not None
                and PolygonDataFetcher is not None
                and getattr(polygon_fetcher.fetch_daily_bars, "__func__", None)
                is PolygonDataFetcher.fetch_daily_bars
            )
            if delegated_commit:
                df = polygon_fetcher.fetch_daily_bars(
                    ticker, start_date, end_date, persist_history=False,
                )
            else:
                df = polygon_fetcher.fetch_daily_bars(ticker, start_date, end_date)

            if df is not None and not df.empty:
                data_dir.mkdir(parents=True, exist_ok=True)
                # One governed commit, retaining the production fetcher's
                # original provenance. Force-refresh and revision handling are
                # unchanged; this removes only the second identical ingestion.
                try:
                    if _write_canonical_history is not None:
                        _write_canonical_history(
                            ticker,
                            df,
                            provider="POLYGON",
                            source_kind=("POLYGON_DATA_FETCHER" if delegated_commit
                                         else "DISCOVERY_INCREMENTAL_REFRESH"),
                            source_run_id=os.getenv("AVSHUNTER_RUN_ID") or None,
                        )
                except Exception:
                    if delegated_commit:
                        # Previously a failed fetcher-owned commit returned no
                        # fresh data. Do not turn that failure into a fresh hit.
                        raise
                    pass

                resolved = None
                try:
                    if _read_canonical_history is not None:
                        refreshed = _read_canonical_history(ticker)
                        if refreshed is not None and not refreshed.empty:
                            resolved = refreshed
                except Exception:
                    pass

                if resolved is None:
                    frames = [frame for frame in (canonical, df) if frame is not None and not frame.empty]
                    resolved = pd.concat(frames, ignore_index=True) if len(frames) > 1 else df.copy()
                    resolved["date"] = pd.to_datetime(resolved["date"], errors="coerce")
                    resolved = (
                        resolved.dropna(subset=["date"])
                        .sort_values("date")
                        .drop_duplicates(subset=["date"], keep="last")
                        .reset_index(drop=True)
                    )
                    resolved.attrs["data_source"] = "POLYGON_FRESH_INCREMENTAL"

                last_date = "UNKNOWN"
                if "date" in resolved.columns and not resolved.empty:
                    last_date = str(
                        pd.to_datetime(resolved["date"], errors="coerce").max().date()
                    )
                resolved.attrs.setdefault("data_source", "POLYGON_FRESH")
                resolved.attrs["data_as_of"] = last_date
                resolved.to_csv(csv_path, index=False)
                try:
                    if _observe_canonical_history is not None:
                        _observe_canonical_history(ticker, resolved, consumer="DISCOVERY")
                except Exception:
                    pass
                return resolved
        except Exception as e:
            logging.getLogger("AVSHUNTER_ULTIMATE").debug(f"[{ticker}] Polygon fetch failed: {e}")

    # ── STALE FALLBACK — Polygon failed, use whatever cache exists ──────────
    # Tag explicitly so downstream can count stale tickers.
    if csv_path.exists():
        try:
            df = pd.read_csv(csv_path)
            df.columns = [c.lower().strip() for c in df.columns]
            if REQUIRED_COLS.issubset(df.columns):
                last_date = "UNKNOWN"
                try:
                    if "date" in df.columns:
                        last_date = str(pd.to_datetime(df["date"], errors="coerce").max().date())
                except Exception:
                    pass
                df.attrs["data_source"] = "STALE_CACHE"
                df.attrs["data_as_of"] = last_date
                logging.getLogger("AVSHUNTER_ULTIMATE").debug(
                    f"[{ticker}] Using STALE_CACHE fallback — last bar: {last_date}"
                )
                try:
                    from canonical_data.history_bridge import observe_shadow_history
                    observe_shadow_history(ticker, df, consumer="DISCOVERY")
                except Exception:
                    pass
                return df
        except Exception as e:
            logging.getLogger("AVSHUNTER_ULTIMATE").debug(f"[{ticker}] Fallback CSV read failed: {e}")

    return None


# ============================= SECTOR LOOKUP ===============================
# Priority: ticker override dict → sector_map.csv (built once) → SIC fallback
# Zero API calls at runtime. sector_map.csv is built once via Polygon reference API.

_TICKER_OVERRIDES: Dict[str, Tuple[str, str]] = {
    # (sector, industry) — add your regulars here
    "ABT":  ("Healthcare",           "Medical Devices"),
    "MMM":  ("Industrials",          "Conglomerates"),
    "FXI":  ("ETF",                  "China Large-Cap ETF"),
    "SYY":  ("Consumer Staples",     "Food Distribution"),
    "PAGP": ("Energy",               "Oil & Gas Pipelines"),
    "AMZN": ("Consumer Discretionary","E-Commerce & Cloud"),
    "AAPL": ("Technology",           "Consumer Electronics"),
    "MSFT": ("Technology",           "Enterprise Software"),
    "NVDA": ("Technology",           "Semiconductors"),
    "TSLA": ("Consumer Discretionary","Electric Vehicles"),
    "META": ("Communication Services","Social Media"),
    "GOOGL":("Communication Services","Internet Services"),
    "JPM":  ("Financials",           "Diversified Banks"),
    "BAC":  ("Financials",           "Diversified Banks"),
    "XOM":  ("Energy",               "Integrated Oil & Gas"),
}

# SIC code → (sector, industry) covering ~95% of US equity universe
_SIC_MAP: Dict[str, Tuple[str, str]] = {
    "01": ("Consumer Staples",      "Agriculture"),
    "07": ("Consumer Staples",      "Agriculture Services"),
    "10": ("Materials",             "Mining"),
    "12": ("Energy",                "Coal Mining"),
    "13": ("Energy",                "Oil & Gas Exploration"),
    "14": ("Materials",             "Nonmetallic Minerals"),
    "15": ("Industrials",           "Building Construction"),
    "16": ("Industrials",           "Heavy Construction"),
    "17": ("Industrials",           "Construction Trades"),
    "20": ("Consumer Staples",      "Food & Beverages"),
    "21": ("Consumer Staples",      "Tobacco"),
    "22": ("Consumer Discretionary","Textiles"),
    "23": ("Consumer Discretionary","Apparel"),
    "24": ("Materials",             "Lumber & Wood"),
    "25": ("Consumer Discretionary","Furniture"),
    "26": ("Materials",             "Paper & Packaging"),
    "27": ("Communication Services","Printing & Publishing"),
    "28": ("Healthcare",            "Pharmaceuticals & Chemicals"),
    "29": ("Energy",                "Petroleum Refining"),
    "30": ("Materials",             "Rubber & Plastics"),
    "31": ("Consumer Discretionary","Leather Goods"),
    "32": ("Materials",             "Stone, Clay & Glass"),
    "33": ("Materials",             "Primary Metals"),
    "34": ("Industrials",           "Fabricated Metal Products"),
    "35": ("Technology",            "Industrial Machinery"),
    "36": ("Technology",            "Electronics & Electrical Equipment"),
    "37": ("Consumer Discretionary","Motor Vehicles & Parts"),
    "38": ("Healthcare",            "Medical Instruments"),
    "39": ("Consumer Discretionary","Miscellaneous Manufacturing"),
    "40": ("Industrials",           "Railroads"),
    "41": ("Industrials",           "Transit & Ground Transport"),
    "42": ("Industrials",           "Trucking & Warehousing"),
    "44": ("Industrials",           "Water Transportation"),
    "45": ("Industrials",           "Airlines"),
    "46": ("Energy",                "Pipelines"),
    "47": ("Industrials",           "Transportation Services"),
    "48": ("Communication Services","Telecommunications"),
    "49": ("Utilities",             "Electric, Gas & Sanitary Services"),
    "50": ("Industrials",           "Wholesale Durable Goods"),
    "51": ("Consumer Staples",      "Wholesale Non-Durable Goods"),
    "52": ("Consumer Discretionary","Building Materials Retail"),
    "53": ("Consumer Discretionary","General Merchandise Retail"),
    "54": ("Consumer Staples",      "Food & Drug Retail"),
    "55": ("Consumer Discretionary","Auto Dealers & Service"),
    "56": ("Consumer Discretionary","Apparel Retail"),
    "57": ("Consumer Discretionary","Home Furnishings Retail"),
    "58": ("Consumer Discretionary","Eating & Drinking"),
    "59": ("Consumer Staples",      "Miscellaneous Retail"),
    "60": ("Financials",            "Depository Institutions"),
    "61": ("Financials",            "Non-Depository Credit"),
    "62": ("Financials",            "Security & Commodity Brokers"),
    "63": ("Financials",            "Insurance"),
    "64": ("Financials",            "Insurance Agents"),
    "65": ("Real Estate",           "Real Estate"),
    "67": ("Financials",            "Holding & Investment Companies"),
    "70": ("Consumer Discretionary","Hotels & Lodging"),
    "72": ("Consumer Discretionary","Personal Services"),
    "73": ("Technology",            "Business & Computer Services"),
    "75": ("Consumer Discretionary","Auto Repair & Services"),
    "76": ("Industrials",           "Miscellaneous Repair Services"),
    "78": ("Communication Services","Motion Picture Production"),
    "79": ("Communication Services","Amusement & Recreation"),
    "80": ("Healthcare",            "Health Services"),
    "82": ("Consumer Discretionary","Educational Services"),
    "83": ("Consumer Discretionary","Social Services"),
    "86": ("Industrials",           "Membership Organisations"),
    "87": ("Industrials",           "Engineering & Management Services"),
    "99": ("Industrials",           "Nonclassifiable Establishments"),
}

# Cache for sector_map.csv if present
_sector_map_cache: Optional[Dict[str, Tuple[str, str]]] = None

def _load_sector_map(base_dir: Path) -> Dict[str, Tuple[str, str]]:
    """Load sector_map.csv once and cache. Returns empty dict if not present."""
    global _sector_map_cache
    if _sector_map_cache is not None:
        return _sector_map_cache
    csv_path = base_dir / "data" / "sector_map.csv"
    _sector_map_cache = {}
    if csv_path.exists():
        try:
            df_sm = pd.read_csv(csv_path, dtype=str)
            for _, row in df_sm.iterrows():
                t = str(row.get("ticker", "")).strip().upper()
                s = str(row.get("sector", "")).strip()
                ind = str(row.get("industry", "")).strip()
                if t:
                    _sector_map_cache[t] = (s, ind)
        except Exception:
            pass
    return _sector_map_cache


# Enriched universe sector lookup — populated once from polygon_liquid_universe.csv
_universe_sector_lookup: Dict[str, Dict[str, str]] = {}

def _build_universe_sector_lookup(universe_path: Path) -> None:
    """
    Populate _universe_sector_lookup from the enriched universe CSV.
    Keys: uppercase ticker. Values: dict with sector, sector_etf, industry, macro_abstain.
    No-op and silent if file is missing or lacks sector columns.
    """
    global _universe_sector_lookup
    _universe_sector_lookup = {}
    try:
        df_u = pd.read_csv(universe_path, dtype=str, low_memory=False)
        if "ticker" not in df_u.columns:
            return
        for _, row in df_u.iterrows():
            t = str(row.get("ticker", "") or "").strip().upper()
            if t:
                _universe_sector_lookup[t] = {
                    "sector":        str(row.get("sector",        "") or ""),
                    "sector_etf":    str(row.get("sector_etf",    "") or ""),
                    "industry":      str(row.get("industry",      "") or ""),
                    "macro_abstain": str(row.get("macro_abstain", "False") or "False"),
                }
    except Exception:
        pass


def get_sector(ticker: str, sic_code: str = "", base_dir: Optional[Path] = None) -> Tuple[str, str]:
    """
    Return (sector, industry) for a ticker.
    Priority: hardcoded override → sector_map.csv → SIC prefix → unknown.
    """
    t = ticker.strip().upper()

    # 1. Hardcoded overrides — instant, zero I/O
    if t in _TICKER_OVERRIDES:
        return _TICKER_OVERRIDES[t]

    # 2. sector_map.csv — built once via Polygon reference API
    if base_dir is not None:
        sm = _load_sector_map(base_dir)
        if t in sm:
            return sm[t]

    # 3. SIC code prefix fallback
    if sic_code:
        sic_str = str(sic_code).strip().zfill(4)
        for prefix_len in (2, 1):
            prefix = sic_str[:prefix_len]
            if prefix in _SIC_MAP:
                return _SIC_MAP[prefix]

    return ("Unknown", "Unknown")


# ============================= MAIN SCAN LOGIC =============================

_BEH001_RUNTIME: Optional[tuple] = None


def _beh001_runtime() -> tuple:
    """Load the BEH-001 policy and the production direction source once.

    A missing or invalid policy is a release defect and fails loudly; it is
    never replaced by a default side (decide before depend; R1).
    """
    global _BEH001_RUNTIME
    if _BEH001_RUNTIME is None:
        _BEH001_RUNTIME = (load_behaviour_policy(), side_assignment_runtime())
    return _BEH001_RUNTIME


def _beh001_reading(ticker: str, df: pd.DataFrame, cfg, policy) -> dict:
    """All timeframes for one ticker; intraday problems degrade, never raise."""
    index = getattr(cfg, 'beh001_intraday_index', None)
    intraday, status = None, 'NO_INTRADAY_DATA'
    dates = pd.to_datetime(df['date']) if 'date' in df.columns else None
    if index is not None and dates is not None:
        try:
            sessions = max(int(tf.get('sessions', 0)) for tf in policy['timeframes'].values())
            intraday, status = index.bars_for(
                ticker, through_session=str(dates.iloc[-1].date()), sessions=sessions,
                expected_sessions=[str(d.date()) for d in dates.tail(sessions + 5)],
            )
        except Exception:
            intraday, status = None, 'READ_ERROR'
    columns = [c for c in ('date', 'open', 'high', 'low', 'close', 'volume') if c in df.columns]
    # Step 1 (F5, ACK 12 Oct 2026): every five-minute session served to the reading reconciles to the daily bar;
    # a disagreement is a data-quality status, so the intraday timeframes are flagged, never silently trusted.
    if intraday is not None and len(intraday) and status == 'OK':
        try:
            from canonical_data.intraday_bars import reconcile_with_daily
            rec = _intraday_reconciliation()
            # Calibrated 12 Oct 2026: only the trigger-and-response window (last sessions) flags the reading.
            recent = sorted(pd.to_datetime(df['date']).dt.date.astype(str))[-int(rec['reconciliation_window_sessions']):]
            if any(d['session'] in recent for d in reconcile_with_daily(
                    intraday, df[columns], high_low_tolerance=float(rec['high_low_tolerance']),
                    close_tolerance=float(rec['close_tolerance']))):
                status = 'INTRADAY_DISAGREES_WITH_DAILY'
        except Exception:
            status = 'RECONCILIATION_NOT_EVALUATED'
    return analyse_behaviour(ticker, df[columns].reset_index(drop=True), intraday, policy,
                             intraday_status=status)


_INTRADAY_RECONCILIATION: list = []


def _intraday_reconciliation() -> dict:
    if not _INTRADAY_RECONCILIATION:
        cfg = json.loads((Path(__file__).resolve().parent / 'config' / 'governed_constants_v1.json')
                         .read_text(encoding='utf-8-sig'))
        _INTRADAY_RECONCILIATION.append(dict(cfg['intraday_completeness']))
    return _INTRADAY_RECONCILIATION[0]


def _beh001_summary_fields(beh: dict) -> dict:
    """Flat per-timeframe reading for the Discovery row (one row per ticker)."""
    out = {'beh__intraday_status': beh.get('intraday_status'),
           'beh__candidate_count': len(beh['candidates']),
           'beh__directed_candidate_count': sum(
               1 for c in beh['candidates'] if c['Direction'] in {'BULL', 'BEAR'})}
    for tf, reading in beh['readings'].items():
        out.update({
            f'beh__{tf}_status': reading['Status'],
            f'beh__{tf}_phase': reading.get('Wyckoff_Phase'),
            f'beh__{tf}_phase_confidence': reading.get('Phase_Confidence'),
            f'beh__{tf}_controller': reading.get('Controller'),
            f'beh__{tf}_local_phase': reading.get('Local_Phase'),
            f'beh__{tf}_local_controller': reading.get('Local_Controller'),
            f'beh__{tf}_maturity': reading.get('Movement_Maturity'),
            # P0-02 (Phase 1): canonical compression columns from the engine (single owner). The legacy
            # crabel_* columns stay until the tier that consumes them retires (Phase 2).
            f'beh__{tf}_compression_state': reading.get('Compression_State'),
            f'beh__{tf}_compression_box_high': reading.get('Compression_Box_High'),
            f'beh__{tf}_compression_box_low': reading.get('Compression_Box_Low'),
            f'beh__{tf}_compression_episode_start': reading.get('Compression_Episode_Start'),
            f'beh__{tf}_compression_location': reading.get('Compression_Location'),
            f'beh__{tf}_compression_contracting_side': reading.get('Compression_Contracting_Side'),
            # Step 2 (ACK 12 Oct 2026): how each claim is known; a cap names imperfect bars.
            f'beh__{tf}_controller_basis': reading.get('Controller_Basis'),
            f'beh__{tf}_phase_basis': reading.get('Phase_Basis'),
            f'beh__{tf}_transition_basis': reading.get('Transition_Basis'),
            f'beh__{tf}_compression_basis': reading.get('Compression_Basis'),
            f'beh__{tf}_basis_cap': reading.get('Basis_Cap'),
        })
    primary = beh['handoff'].get('primary') or {}
    for key in ('Signal_Type', 'Signal_State', 'Structure_Scope', 'Trigger', 'Invalidation',
                'Expected_Behaviour', 'Next_Anticipated_Logic', 'Warning'):
        out[f'beh__primary_{key.lower()}'] = primary.get(key)
    return out


def _daily_log_sigma(df: pd.DataFrame, window: int = 20) -> Optional[float]:
    closes = pd.to_numeric(df["close"], errors="coerce").tail(window + 1)
    if len(closes) < window + 1 or (closes <= 0).any() or closes.isna().any():
        return None
    sigma = float(np.diff(np.log(closes.to_numpy(dtype=float))).std(ddof=1))
    return sigma if math.isfinite(sigma) and sigma > 0 else None


def _sigma_distance(level: Any, reference: float, sigma: Optional[float]) -> Optional[float]:
    try:
        value = float(level)
    except (TypeError, ValueError):
        return None
    if sigma is None or not math.isfinite(value) or value <= 0 or reference <= 0:
        return None
    return round(abs(math.log(value / reference)) / sigma, 3)


def _intake_measures(df: pd.DataFrame) -> Tuple[float, float, float, float]:
    """Last close, 20-day average volume, 14-day ATR in dollars and in percent of price."""
    px = float(df.iloc[-1]["close"])
    vol20 = float(df["volume"].tail(20).mean())
    atr_last = atr(df, 14).iloc[-1]
    atr_dollars = 0.0 if pd.isna(atr_last) else float(atr_last)
    atr_pct = (atr_dollars / px * 100) if px > 0 else 0.0
    return px, vol20, atr_dollars, atr_pct


def price_band(px: float, cfg: "UltimateConfig") -> str:
    """Disclosed share-price band; never a reason to drop a ticker (ACK, 4 Oct 2026)."""
    if px < cfg.min_price:
        return f"BELOW_{cfg.min_price:g}"
    if px > cfg.max_price:
        return f"ABOVE_{cfg.max_price:g}"
    return f"{cfg.min_price:g}_TO_{cfg.max_price:g}"


def intake_flags(df: pd.DataFrame, cfg: "UltimateConfig") -> List[str]:
    """Share-trading filters a ticker falls outside of. Labels only: the ticker is still analysed.

    ACK, 4 Oct 2026: "we should have the ability to trade even penny stocks if we want to". The price band,
    volume, dollar-volume and ATR floors were share-trading proxies applied before analysis; tradability is
    decided from the setup, the anticipated move and the instrument, not from these.
    """
    px, vol20, atr_dollars, atr_pct = _intake_measures(df)
    flags = []
    if px < cfg.min_price:
        flags.append("PRICE_BELOW_MIN")
    if px > cfg.max_price:
        flags.append("PRICE_ABOVE_MAX")
    if vol20 < cfg.min_avg_vol20:
        flags.append("AVG_VOLUME_BELOW_MIN")
    if px * vol20 < cfg.min_adv_dollars:
        flags.append("ADV_DOLLARS_BELOW_MIN")
    if atr_dollars < cfg.min_atr_dollars:
        flags.append("ATR_DOLLARS_BELOW_MIN")
    if atr_pct < cfg.min_atr_pct:
        flags.append("ATR_PCT_BELOW_MIN")
    return flags


def scan_ticker_ultimate(
    ticker: str,
    df: pd.DataFrame,
    cfg: UltimateConfig,
    wyckoff_engine: WyckoffEngine,
    *,
    eligibility_diagnostic: Optional[dict] = None,
) -> Optional[dict]:
    """
    ULTIMATE scan combining v15 + early detection + Crabel/Precor
    """
    
    def _reject(reason_code: str) -> None:
        if eligibility_diagnostic is not None:
            eligibility_diagnostic["reason_code"] = reason_code
        return None

    if len(df) < cfg.min_bars:
        return _reject("ELIG_INSUFFICIENT_BARS")
    
    # Add EMAs
    for span in [9, 21, 50, 200]:
        df[f"EMA{span}"] = ema(df["close"], span)
    
    # Share price, volume and ATR are disclosed, never reasons to drop (ACK, 4 Oct 2026; supersedes the
    # DSC-15 ELIG_PRICE_RANGE / ELIG_AVG_VOLUME / ELIG_*_OPTION_PROXY exclusions).
    last = df.iloc[-1]
    px, vol20, atr_14_val, atr_pct_val = _intake_measures(df)
    adv_dollars = px * vol20  # avg daily dollar volume
    _intake_flags = intake_flags(df, cfg)

    # === WYCKOFF ANALYSIS ===
    wyckoff_data = wyckoff_engine.analyze(ticker, df, trend_context="UNKNOWN")
    wyckoff_score = float(wyckoff_data.get('wyckoff_score', 0))
    
    # === CRABEL/PRECOR ANALYSIS ===
    precor_data = None
    try:
        precor_data = process_precore_signal(ticker, df)
    except Exception as e:
        logging.getLogger("AVSHUNTER_ULTIMATE").debug(f"[{ticker}] precor signal failed: {e}")
    
    # === CRABEL COMPRESSION ===
    crabel_result = crabel_compression(df, cfg)
    crabel_score = crabel_result.get('score', 0)

    # DISC-01: Run swing_fusion — single authority for direction + intent.
    # Fuses Wyckoff phase/operator/control with Crabel compression state.
    # Outputs: direction, intent, alignment_score, contradictions, fusion_rule_fired.
    # These supplement (not replace) wyckoff_score and crabel_score in tier assignment.
    fusion_result = {}
    asymmetry_result = {}
    if _SWING_FUSION_AVAILABLE:
        try:
            fusion_result = fuse_wyckoff_crabel(
                wyckoff  = wyckoff_data,
                crabel   = crabel_result,
                precor   = precor_data,
            )
            # Asymmetry gate: structural entry/stop/target from shelf geometry.
            # Only runs when fusion has a LONG or SHORT direction.
            _fuse_dir = fusion_result.get('direction', 'NONE')
            if _fuse_dir in ('LONG', 'SHORT'):
                asymmetry_result = compute_asymmetry_swing(
                    direction     = _fuse_dir,
                    crabel_result = crabel_result,
                    df_daily      = df,
                    cfg           = cfg,
                )
        except Exception as _fe:
            logging.getLogger("AVSHUNTER_ULTIMATE").debug(
                f"[{ticker}] swing_fusion error: {_fe}"
            )
    early_signal = detect_early_position(df, wyckoff_data, precor_data, cfg)
    
    # === COMPOSITE SCORING ===
    composite_score = calculate_composite_score(wyckoff_score, crabel_score)
    win_probability = calculate_win_probability(wyckoff_score, crabel_score)

    # Enhancement 1: State Prior Weighting
    # Inject empirically-derived regime x phase priors into composite score
    # BEFORE tier assignment so tier floors remain meaningful.
    active_regime = str(getattr(cfg, 'active_regime', 'UNKNOWN'))
    phase_raw = str(wyckoff_data.get('current_phase', '')).upper()
    if precor_data:
        precor_ph = precor_data.get('wyckoff_phase', '')
        precor_conf = precor_data.get('wyckoff_phase_conf', 0.0)
        wyckoff_conf = float(wyckoff_data.get('phase_evidence_strength', 0))
        if precor_ph and float(precor_conf) > wyckoff_conf:
            phase_raw = str(precor_ph).upper()

    trend_mat = str(wyckoff_data.get('trend_maturity', '')).upper()
    composite_adjusted, prior_adj, prior_label = apply_state_prior_adjustment(
        composite_score, phase_raw, active_regime, trend_mat,
        data_as_of=str(getattr(df, 'attrs', {}).get('data_as_of', '') or ''),  # E1: signal decay
    )

    # DISC-02: VMS composite adjustment.
    # VMS GO score ≥ 75 → +5 pts (IV and compression confirmed by scanner).
    # VMS PROBE score 60-74 → +2 pts (moderate confirmation).
    # VMS WAIT / BLOCK → no adjustment (do not penalise — scanner may be stale).
    # Applied to composite_adjusted so it compounds with state prior.
    _vms_ctx = getattr(cfg, 'vms_context', {})
    _vms_ticker_data = _vms_ctx.get(ticker, {})
    _vms_score    = int(_vms_ticker_data.get('vms_score',    0) or 0)
    _vms_decision = str(_vms_ticker_data.get('vms_decision', '') or '').upper()
    _scanner_source = str(_vms_ticker_data.get('scanner_source', '') or '')
    _scanner_signal_type = str(
        _vms_ticker_data.get('scanner_signal_type')
        or _vms_ticker_data.get('scanner_decision')
        or _vms_decision
        or ''
    ).upper()
    if _vms_decision == 'GO' and _vms_score >= 75:
        composite_adjusted = min(100.0, composite_adjusted + 5.0)
        prior_label = prior_label + '+VMS_GO'
    elif _vms_decision == 'PROBE' and _vms_score >= 60:
        composite_adjusted = min(100.0, composite_adjusted + 2.0)
        prior_label = prior_label + '+VMS_PROBE'

    # Enhancement 3: Conditional Lift Proxy Score
    # Combines compression strength, phase alignment, regime alignment,
    # trend maturity, and volatility expansion potential.
    # Weights derived from empirical Hit10 differentials in actuarial DB.
    phase_bucket         = _wyckoff_phase_to_broad_bucket(phase_raw)   # actuarial DB state hash
    phase_bucket_granular = _wyckoff_phase_to_bucket(phase_raw)        # setup quality scoring
    regime_norm  = 'RISK_ON' if 'ON' in active_regime.upper() else (
                   'RISK_OFF' if 'OFF' in active_regime.upper() else 'TRANSITIONAL')

    # Component 1: Compression strength (0-1 scale, lower ratio = stronger compression)
    comp_ratio = crabel_result.get('compression', 0.85) or 0.85
    comp_strength = max(0.0, min(1.0, (0.85 - float(comp_ratio)) / 0.85))

    # ── EVIDENCE-DRIVEN SCORING ──────────────────────────────────────────────
    # All scoring components now driven by what the Wyckoff and Crabel engines
    # actually measured — not by phase label alone.
    #
    # The core insight: a Spring at Phase C with truth_confidence=85 and
    # confirmed event_evidence is measurably more actionable than Phase C with
    # truth_confidence=31 and dominant_event=TR. The label is the same.
    # The evidence is not.
    #
    # Direction plays no role in any scoring component below.
    # A strong DISTRIBUTION setup scores identically to a strong ACCUMULATION
    # setup of the same evidence quality. Contract selection decides CALL/PUT.

    # ── Pull all engine evidence fields ──────────────────────────────────────
    _truth_conf      = float(wyckoff_data.get('truth_confidence',        50.0) or 50.0)
    _dom_event_raw   = str(wyckoff_data.get('dominant_event',            'TR') or 'TR').strip()
    _dom_event_norm  = _normalise_event(_dom_event_raw)   # D3 fix: canonical uppercase
    _dom_event       = _dom_event_norm                    # alias used throughout
    _event_ev_str    = float(wyckoff_data.get('event_evidence_strength', 0.0) or 0.0)
    _phase_ev_str    = float(wyckoff_data.get('phase_evidence_strength', 0.0) or 0.0)
    _exec_bias       = str(wyckoff_data.get('execution_bias',      'OBSERVE_ONLY') or 'OBSERVE_ONLY')
    _wyk_trans_to    = str(wyckoff_data.get('transition_bias',           '') or '')
    _wyk_trans_conf  = float(wyckoff_data.get('transition_confidence',   0.0) or 0.0)
    _wyk_setup_qual  = str(wyckoff_data.get('setup_quality',       'Observe') or 'Observe')

    _crabel_score_raw = 0.0
    _move_age_bars    = None
    _precor_trans_to  = ''
    _precor_trans_conf= 0.0
    _wyckoff_mode     = 'UNKNOWN'
    if precor_data:
        _crabel_score_raw = float(precor_data.get('crabel_score',         0.0) or 0.0)
        _move_age_bars    = precor_data.get('move_age_bars')
        _precor_trans_to  = str(precor_data.get('transition_to',          '') or '')
        _precor_trans_conf= float(precor_data.get('transition_conf',      0.0) or
                                  precor_data.get('transition_confidence', 0.0) or 0.0)
        _wyckoff_mode     = str(precor_data.get('wyckoff_mode',           'UNKNOWN') or 'UNKNOWN')

    _mode_phase_key, _mode_phase_source = resolve_mode_phase_identity(
        _wyckoff_mode,
        precor_data.get('wyckoff_phase') if precor_data else None,
        wyckoff_data.get('current_phase'),
    )

    # ── Component 2: Phase quality score — evidence-convergence driven ────────
    #
    # Formula:
    #   truth_confidence      30%  — engine's honest self-assessment
    #   event_evidence        25%  — how strong is the specific event
    #   phase_evidence        20%  — how strong is the phase reading
    #   event_quality_bonus    +fixed  — Spring/UTAD/SOS/SOW >> TR
    #   recency_score         15%  — how fresh is the event (move_age_bars)
    #   transition_alignment  10%  — is structure progressing toward actionable phase
    #
    # External macro contributes zero points.

    # Event quality bonus — confirmed specific events vs generic trading range
    # D4 fix: use uppercase sets — _dom_event is now normalised uppercase
    _HIGH_QUALITY_EVENTS = {'SPRING', 'UTAD', 'SOS', 'SOW', 'TEST_OF_SPRING'}
    _MED_QUALITY_EVENTS  = {'TEST', 'LPS', 'LPSY', 'SC', 'BC', 'UPTHRUST', 'AR'}
    if _dom_event in _HIGH_QUALITY_EVENTS:
        _event_bonus = 15.0   # confirmed break-and-reclaim or breakout with follow-through
    elif _dom_event in _MED_QUALITY_EVENTS:
        _event_bonus = 8.0    # secondary test or absorption evidence
    else:
        _event_bonus = 0.0    # TR or NONE — observing the range only

    # Recency score — move_age_bars: 0-2 bars = maximum freshness, 20+ bars = stale
    if _move_age_bars is not None:
        try:
            _age = int(_move_age_bars)
            if _age <= 2:    _recency = 1.0
            elif _age <= 5:  _recency = 0.8
            elif _age <= 10: _recency = 0.6
            elif _age <= 20: _recency = 0.4
            else:            _recency = 0.2
        except (TypeError, ValueError):
            _recency = 0.5
    else:
        _recency = 0.5  # unknown age — neutral

    # Transition alignment — is the structure heading toward Phase C or D?
    # Both engines agree: much stronger signal
    _actionable_phases = {'C', 'D'}
    _wyk_trans_actionable  = _wyk_trans_to.upper() in _actionable_phases
    _pre_trans_actionable  = _precor_trans_to.upper() in _actionable_phases
    _avg_trans_conf = (_wyk_trans_conf + _precor_trans_conf) / 2.0
    if _wyk_trans_actionable and _pre_trans_actionable:
        _trans_score = min(1.0, _avg_trans_conf / 100.0)  # both agree → full transition score
    elif _wyk_trans_actionable or _pre_trans_actionable:
        _trans_score = min(1.0, _avg_trans_conf / 100.0) * 0.6  # one agrees → partial
    else:
        _trans_score = 0.3  # neither pointing to actionable phase

    # Phase convergence — do both engines agree on the phase?
    wyckoff_validation = validate_wyckoff_phase(
        ticker=ticker,
        bars=df,
        wyckoff_data=wyckoff_data,
        precor_data=precor_data,
    )
    _shadow_candidate_geometry = candidate_geometry_shadow_fields(px, wyckoff_validation)

    _wyk_phase_raw  = str(wyckoff_data.get('current_phase', '')).upper().strip()
    _pre_phase_raw  = str(precor_data.get('wyckoff_phase', '') if precor_data else '').upper().strip()
    _phase_adjacent = {
        'A': {'A', 'B'}, 'B': {'A', 'B', 'C'}, 'C': {'B', 'C', 'D'},
        'D': {'C', 'D', 'E'}, 'E': {'D', 'E'}
    }
    if _wyk_phase_raw and _pre_phase_raw:
        if _wyk_phase_raw == _pre_phase_raw:
            _convergence_score = 1.0   # both engines identical phase
        elif _pre_phase_raw in _phase_adjacent.get(_wyk_phase_raw, set()):
            _convergence_score = 0.7   # adjacent phases — broadly consistent
        else:
            _convergence_score = 0.4   # diverged — one sees accumulation, one sees distribution
    else:
        _convergence_score = 0.6       # only one engine ran

    # Assemble phase_align (0–1 scale, normalised to 100 then /100)
    _pa_raw = (
        (_truth_conf / 100.0)  * 30.0 +
        (_event_ev_str / 100.0) * 25.0 +
        (_phase_ev_str / 100.0) * 20.0 +
        _event_bonus            +           # flat points for confirmed events
        (_recency               * 15.0) +
        (_trans_score           * 10.0)
    )
    # _pa_raw is now on 0–100 scale (max = 30+25+20+15+15+10 = 115)
    # Normalise to 0-1
    _pa_normalised = min(1.0, _pa_raw / 100.0)

    # External macro cannot alter core conviction.
    _regime_boost = 0.0
    phase_align = round(_pa_normalised, 3)

    # Direction governance Stage 0: Discovery freezes the structural thesis
    # before any direction-dependent geometry or contract work is performed.
    # All structural evidence already available in Discovery participates.
    _fuse_dir_raw = str(fusion_result.get('direction', 'NONE')).upper()
    _wyck_dir_raw = str(wyckoff_data.get('trade_direction', 'NONE')).upper()
    dominant_trend = _get_dominant_trend(df)
    _precor_intent = _reconcile_intent(
        raw_intent=precor_data.get('intent', '') if precor_data else '',
        precor_control=precor_data.get('control_state', '') if precor_data else '',
        wyckoff_control=wyckoff_data.get('control_state', ''),
        df=df,
    )
    (
        _candidate_direction,
        _discovery_direction_status,
        _discovery_direction_basis,
    ) = resolve_discovery_thesis_direction(
        _fuse_dir_raw,
        _wyck_dir_raw,
        _precor_intent,
        dominant_trend,
    )

    # ── BEH-001 §7: behavioural signal candidates set the Thesis side ───────
    # Bars -> Sequences -> Behaviour -> Control -> Phase -> Event -> Transition
    # -> Signal, on daily plus any stored completed intraday bars (missing
    # intraday never fails the ticker). The daily campaign reading sets
    # thesis__side; the legacy adapter derives the old fields (ACK DEC-9).
    # The legacy resolver output is kept in legacy_* columns and governs only
    # under the explicit legacy_rollback control.
    _legacy_direction = _candidate_direction
    _legacy_direction_status = _discovery_direction_status
    _legacy_direction_basis = _discovery_direction_basis
    _beh_policy, _assign_runtime = _beh001_runtime()
    _beh = _beh001_reading(ticker, df, cfg, _beh_policy)
    _enrich_candidate_records(_beh, close=px, atr_daily=atr_14_val)
    # Phase 2 (ACK 8 Oct 2026): Discovery's thesis step is the ONE owner of direction. Every candidate gets a
    # thesis decision; the ticker's side (the spine, until Phase 5) is set top-down by the highest tested timeframe
    # with an adopted thesis. The engine's daily-primary handoff is kept as a legacy reading only.
    _handoff = _beh['handoff']
    _theses, _spine = _thesis_step(_beh)
    _thesis_side = _spine['side']
    _primary = _handoff.get('primary') if (_handoff.get('primary') or {}).get('Direction') == _thesis_side else None
    _sigma_d = _daily_log_sigma(df)
    # S2-1 (ACK 6 Oct 2026): ONE governing setup sets the lane and supplies the move, time and invalidation (it used
    # to be picked four times with four rules). I-c: its own invalidation decides "thesis wrong"; the daily primary's
    # level, when it is another setup, is published as an early warning only.
    from domain.structure_behaviour.trade_lane import governed_invalidation, select_governing
    from domain.trade_geometry import assess_trade_geometry
    # G2-06 (verification 20261008_220129): only an adopted thesis governs; a refused candidate never supplies the
    # trigger, target or invalidation (BRO, FA, ISRG reached the handoff without a governed invalidation).
    _lane_fields, _governing = select_governing(_beh['candidates'], price=px, atr_daily=atr_14_val,
                                                side=_thesis_side,
                                                adopted_ids={_t['Candidate_ID'] for _t in _theses
                                                             if _t['Adoption_State'] == 'ADOPTED'})
    _governed_inval = governed_invalidation(_governing, _primary)
    _attach_theses(_beh, _theses, _spine, _governing)
    _attach_trigger_events(_beh, df, _beh_policy)
    _gov_rec = next((c for c in _beh['candidates']
                     if _governing and c.get('Candidate_ID') == _governing.get('Candidate_ID')), {})
    _side_geometry = {
        _side: assess_thesis_geometry(
            thesis_side=_side,
            reference_price=px,
            invalidation_price=wyckoff_validation.get(f'candidate_{_side.lower()}_invalidation'),
            invalidation_source=wyckoff_validation.get('candidate_invalidation_source'),
            target_price=wyckoff_validation.get(f'candidate_{_side.lower()}_target'),
            target_source=wyckoff_validation.get('candidate_target_source'),
        )
        for _side in ('BULL', 'BEAR')
    }
    if _thesis_side in {'BULL', 'BEAR'}:
        # P0-04 (Phase 1, 7 Oct 2026): the target is the governing candidate's own Outcome_Level. The legacy
        # validator geometry (_side_geometry, PRIOR_RANGE_EXTREME) stays visible in wyckoff_validation_* only.
        _assigned_geometry = _governed_thesis_geometry(
            _thesis_side, px, _governed_inval['governed_invalidation_level'], _governing)
    else:
        _assigned_geometry = assess_thesis_geometry(
            thesis_side='UNASSIGNED', reference_price=px, invalidation_price=None,
            invalidation_source=None, target_price=None, target_source=None,
        )
    _spine_status, _spine_unassigned = _spine_direction_status(_thesis_side, _spine['info'], _governing)
    _thesis_basis = json.dumps({
        'policy_version': _beh_policy['version'],
        'spine_rule': _spine['info']['rule'],
        'top_timeframe': _spine['info']['top_timeframe'],
        'side_setter_id': _spine['info']['side_setter_id'],
        'conflicting_ids': _spine['info']['conflicting_ids'],
        'intraday_alignment': _spine['info']['intraday_alignment'],
        'legacy_daily_primary_side': _handoff.get('thesis__side'),
        'primary_candidate_id': _primary.get('Candidate_ID') if _primary else None,
        'governing_candidate_id': _governing.get('Candidate_ID') if _governing else None,
        'signal_type': _primary.get('Signal_Type') if _primary else None,
        'signal_state': _primary.get('Signal_State') if _primary else None,
        'scope': _primary.get('Structure_Scope') if _primary else None,
        'trigger': _primary.get('Trigger') if _primary else None,
        'invalidation': _primary.get('Invalidation') if _primary else None,
    }, sort_keys=True, separators=(',', ':'))
    _adapter = legacy_direction_adapter_v1(
        thesis_side=_thesis_side,
        direction_status=_spine_status,
        direction_basis=_thesis_basis,
        unassigned_reason=_spine_unassigned,
        geometry=_assigned_geometry,
    )
    _thesis_governs = _assign_runtime['production_direction_source'] == 'beh001_v1'
    if _thesis_governs:
        _candidate_direction = _adapter['direction']
        _discovery_direction_status = _adapter['discovery_direction_status']
        _discovery_direction_basis = _adapter['discovery_direction_basis']
    _thesis_fields = {
        'thesis__side': _thesis_side,
        'thesis__direction_status': _spine_status,
        'thesis__direction_basis': _thesis_basis,
        'thesis__unassigned_reason': _spine_unassigned,
        'thesis__spine_rule': _spine['info']['rule'],
        'thesis__top_timeframe': _spine['info']['top_timeframe'],
        'thesis__side_setter_id': _spine['info']['side_setter_id'],
        'thesis__conflicting_count': len(_spine['info']['conflicting_ids']),
        'thesis__intraday_alignment': _spine['info']['intraday_alignment'],
        'thesis__adopted_count': sum(1 for _t in _theses if _t['Adoption_State'] == 'ADOPTED'),
        # Phase 5.4: unresolved theses Options prices on both conditional sides.
        'thesis__conditional_count': sum(1 for _t in _theses if _t['Adoption_State'] == 'UNRESOLVED'
                                         and _t.get('Conditional_Bull_Trigger') is not None
                                         and _t.get('Conditional_Bear_Trigger') is not None),
        'thesis__events_status': _gov_rec.get('Events_Status'),
        'thesis__last_event': _gov_rec.get('Last_Event'),
        'thesis__last_event_date': _gov_rec.get('Last_Event_Date'),
        'thesis__last_event_level': _gov_rec.get('Last_Event_Level'),
        'thesis__last_event_interval': _gov_rec.get('Last_Event_Interval'),
        # Phase 5.3: the governing thesis's event readiness; no governing thesis -> not adopted (never neutral).
        'thesis__readiness': _gov_rec.get('Readiness') or 'NOT_ADOPTED',
        'thesis__readiness_reason': _gov_rec.get('Readiness_Reason') or 'NO_GOVERNING_THESIS',
        'thesis__readiness_event_date': _gov_rec.get('Readiness_Event_Date'),
        **_event_clock_fields(_gov_rec, last_bar_date=str(pd.to_datetime(df['date']).iloc[-1].date())
                              if 'date' in df.columns and len(df) else None,
                              read_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                              data_received_at=getattr(df, 'attrs', {}).get('last_bar_fetched_at'),
                              data_provider=getattr(df, 'attrs', {}).get('last_bar_provider')),
        'legacy_beh_daily_primary_side': _handoff.get('thesis__side'),
        'thesis__side_assignment_policy_version': _beh_policy['version'],
        'thesis__evidence_independence': 'SINGLE_FAMILY_OHLCV',
        'thesis__production_direction_source': _assign_runtime['production_direction_source'],
        'geometry_status': _adapter['geometry_status'],
        'target_state': _adapter['target_state'],
        **_governed_trigger_fields(_governing if _thesis_side in {'BULL', 'BEAR'} else None),
        # Output-trust item 3 (ACK decision 1, 9 Oct 2026): geometry from the planned entry against the setup's
        # measured hit rate; the governing setup's own levels, never moved.
        **assess_trade_geometry(
            side=_thesis_side if _thesis_side in {'BULL', 'BEAR'} else None,
            readiness=_gov_rec.get('Readiness'), session_price=px,
            trigger_level=_governed_trigger_fields(_governing)['thesis_trigger_level'] if _governing else None,
            target=_governing.get('Outcome_Level') if _governing else None,
            invalidation=_governed_inval['governed_invalidation_level'],
            early_warning=_governed_inval['early_warning_invalidation_level'],
            atr_daily=atr_14_val, lane=_lane_fields),
        **_beh001_summary_fields(_beh),
        'legacy_direction': _legacy_direction,
        'legacy_discovery_direction_status': _legacy_direction_status,
        'legacy_discovery_direction_basis': _legacy_direction_basis,
    }
    for _side, _geo in _side_geometry.items():
        _p = _side.lower()
        _thesis_fields.update({
            f'{_p}_geometry_status': _geo['geometry_status'],
            f'{_p}_invalidation': _geo['invalidation_price'],
            f'{_p}_invalidation_source': _geo['invalidation_source'],
            f'{_p}_invalidation_reason': _geo['invalidation_reason'],
            f'{_p}_invalidation_sigma': _sigma_distance(_geo['invalidation_price'], px, _sigma_d),
            f'{_p}_target_state': _geo['target_state'],
            f'{_p}_target': _geo['target_price'],
            f'{_p}_target_source': _geo['target_source'],
            f'{_p}_target_reason': _geo['target_reason'],
            f'{_p}_target_sigma': _sigma_distance(_geo['target_price'], px, _sigma_d),
        })
    _thesis_fields['sigma_daily_log_20'] = round(_sigma_d, 6) if _sigma_d is not None else None
    if not _thesis_governs:
        # R-8 rollback: the legacy resolver governs. The behavioural thesis is
        # still published, under shadow names, so no consumer reads it as the
        # governed side (Options rejects a thesis/legacy mismatch).
        _thesis_fields = {
            (f'shadow_{key}' if key.startswith(('thesis__', 'geometry_')) or key in {'target_state'}
             else key): value
            for key, value in _thesis_fields.items()
        }

    # ── Component 3: neutral compatibility baseline ──────────────────────────
    # Fixed across all macro payloads so external macro cannot alter the score.
    regime_align = 0.5

    # ── Component 4: Trend maturity ────────────────────────────────────────────
    if trend_mat in ('EARLY', 'EMERGING'):
        maturity_score = 1.0
    elif trend_mat in ('DEVELOPING', 'MID'):
        maturity_score = 0.7
    elif trend_mat in ('LATE', 'EXHAUSTED'):
        maturity_score = 0.2
    else:
        maturity_score = 0.5

    # ── Component 5: Crabel compression quality ───────────────────────────────
    # Replaced comp_pct_rank (ATR percentile) with crabel_score — the actual
    # NR7/NR4/ATR-compression/inside-bar quality score from the state machine.
    # 0 = no compression, 100 = maximum compression (NR7 + ATR contracted + inside bars)
    vol_expansion_potential = min(1.0, _crabel_score_raw / 100.0)

    # Macro sector tilt is retained for trader-facing advisory context only.
    # NOTE: _sector_etf_map is defined AFTER get_sector() below because
    # _sector must be assigned before it can be looked up here.
    # A placeholder is used so lift_proxy_score can be computed in one place.
    _sector_lift_placeholder = 0.0   # replaced after get_sector() below

    lift_proxy_score = round(
        (comp_strength           * 28.0) +
        (phase_align             * 19.0) +
        (regime_align            * 19.0) +
        (maturity_score          * 19.0) +
        (vol_expansion_potential *  9.0) +
        ((_sector_lift_placeholder + 1.0) / 2.0 * 6.0),
        1
    )

    # Use adjusted composite for tier assignment
    composite_for_tier = composite_adjusted
    
    # === TIER ASSIGNMENT ===
    # Output-trust item 11 (ACK D11-1, 10 Oct 2026): the tier is the thesis disposition (domain/thesis_tier.py) and
    # no ticker is dropped on the legacy composite. tier_source legacy_composite (config) restores the Wyckoff/Crabel
    # composite tier and its tier-4 drop (rollback; code kept).
    _legacy_tier = tier_policy()["tier_source"] == "legacy_composite"
    if _legacy_tier:
        if early_signal:
            tier = 0  # EARLY
            tier_label = "TIER_0_EARLY"
        else:
            tier = assign_tier(wyckoff_score, crabel_score, composite_for_tier, cfg)
            tier_label = f"TIER_{tier}"
        _tier_fields = {"tier_basis": "LEGACY_WYCKOFF_CRABEL_COMPOSITE", "tier_reason": tier_label}
    else:
        def _tf(key):
            return _thesis_fields.get(key, _thesis_fields.get(f"shadow_{key}"))
        _tier_fields = thesis_tier({"thesis__readiness": _tf("thesis__readiness"),
                                    "geometry_justification": _tf("geometry_justification")})
        tier, tier_label = _tier_fields.pop("tier"), _tier_fields.pop("tier_label")
    
    # Skip rejected tickers (tier 4) - legacy rollback only
    if _legacy_tier and tier == 4 and not early_signal:
        return _reject("ELIG_TIER4_LOW_COMPOSITE")
    
    # === CALCULATE INDICATORS ===
    # atr_14_val already computed above for options viability check
    atr_14 = atr_14_val
    # Compute adx_14 and atr_percentile_rank for state hash dims 6-7
    adx_14_val = adx_14(df)
    atr_pct_rank = atr_percentile_rank(df)
    vwap = rolling_vwap(df, 20).iloc[-1]
    vwap_bias = "ABOVE" if px > vwap else "BELOW"
    vol_ratio = df['volume'].iloc[-1] / vol20 if vol20 > 0 else 1.0

    # ── SPRINT A: Abnormal Repricing Fields ──────────────────────────────────
    # All computed from bars already in memory — no API calls, no new data.
    # These feed the expanded lift_proxy_score_v2 and repricing labels.

    # 1. gap_pct — overnight gap as % of previous close
    _prev_close = float(df['close'].iloc[-2]) if len(df) >= 2 else px
    _open_today = float(df['open'].iloc[-1]) if 'open' in df.columns else px
    gap_pct = round((_open_today - _prev_close) / _prev_close * 100, 3) if _prev_close > 0 else 0.0

    # 2. range_pct — today's intraday range as % of price
    _high_today = float(df['high'].iloc[-1]) if 'high' in df.columns else px
    _low_today  = float(df['low'].iloc[-1])  if 'low'  in df.columns else px
    range_pct = round((_high_today - _low_today) / px * 100, 3) if px > 0 else 0.0

    # 3. range_expansion_vs_20d — today's range vs 20-day average range (normalised)
    _range_series = (df['high'] - df['low']).tail(21)
    _avg_range_20d = float(_range_series.iloc[:-1].mean()) if len(_range_series) >= 2 else (_high_today - _low_today)
    range_expansion_vs_20d = round((_high_today - _low_today) / _avg_range_20d, 3) if _avg_range_20d > 0 else 1.0

    # 4. dollar_volume_zscore — today's dollar volume vs 20d mean, in standard deviations
    _dv_series = (df['close'] * df['volume']).tail(21)
    _dv_today  = float(_dv_series.iloc[-1])
    _dv_20d    = _dv_series.iloc[:-1]
    _dv_mean   = float(_dv_20d.mean()) if len(_dv_20d) >= 5 else _dv_today
    _dv_std    = float(_dv_20d.std())  if len(_dv_20d) >= 5 else 1.0
    dollar_volume_zscore = round((_dv_today - _dv_mean) / _dv_std, 3) if _dv_std > 0 else 0.0

    # 5. vwap_acceptance_score — 0.0 to 1.0, direction-aware.
    # For CALL: gap up + holding above VWAP = institutional buying acceptance.
    # For PUT:  gap down + holding below VWAP = institutional selling acceptance.
    # Score measures alignment between gap direction and VWAP positioning
    # relative to the candidate's trade direction.
    _gap_dir_up  = gap_pct > 0
    _vwap_above  = px > vwap

    if _candidate_direction == 'CALL':
        if _gap_dir_up and _vwap_above:
            vwap_acceptance_score = 1.0   # gap up + above VWAP = strong CALL acceptance
        elif not _gap_dir_up and not _vwap_above:
            vwap_acceptance_score = 0.2   # gap down + below VWAP = wrong direction for CALL
        elif _gap_dir_up and not _vwap_above:
            vwap_acceptance_score = 0.3   # gap up but below VWAP = fading — weak CALL
        else:
            vwap_acceptance_score = 0.6   # gap down but above VWAP = recovery — moderate CALL
    elif _candidate_direction == 'PUT':
        if not _gap_dir_up and not _vwap_above:
            vwap_acceptance_score = 1.0   # gap down + below VWAP = strong PUT acceptance
        elif _gap_dir_up and _vwap_above:
            vwap_acceptance_score = 0.2   # gap up + above VWAP = wrong direction for PUT
        elif not _gap_dir_up and _vwap_above:
            vwap_acceptance_score = 0.3   # gap down but above VWAP = recovering — weak PUT
        else:
            vwap_acceptance_score = 0.6   # gap up but below VWAP = exhaustion — moderate PUT
    else:
        # An unresolved preliminary hint has no directional VWAP interpretation.
        vwap_acceptance_score = 0.5

    # repricing_direction: is the abnormal repricing aligned with the candidate direction?
    _gap_aligned = (
        (_candidate_direction == 'CALL' and _gap_dir_up) or
        (_candidate_direction == 'PUT'  and not _gap_dir_up)
    )
    repricing_direction = (
        _candidate_direction if _candidate_direction in {'CALL', 'PUT'} and _gap_aligned
        else f"COUNTER_{_candidate_direction}" if _candidate_direction in {'CALL', 'PUT'}
        else 'UNRESOLVED'
    )

    # ── Sub-scores for repricing labels (0–1 each) ───────────────────────────
    _gap_score_raw    = min(abs(gap_pct) / 5.0, 1.0)          # 5% gap = full score
    _vol_score_raw    = min(max(vol_ratio - 1.0, 0.0) / 2.0, 1.0)  # 3× avg = full score
    _range_score_raw  = min(max(range_expansion_vs_20d - 1.0, 0.0) / 1.5, 1.0)  # 2.5× = full
    _dv_score_raw     = min(max(dollar_volume_zscore, 0.0) / 3.0, 1.0)  # 3σ = full score

    # Abnormal repricing composite (0–100) — used for labels only.
    # Trend shift proxy: use _get_dominant_trend (BULLISH/BEARISH/MIXED).
    # Defect 1 fix: _get_ema_stack returns ALIGNED/MIXED only — BEARISH never fired.
    _ema_aligned = (
        (_candidate_direction == 'CALL' and dominant_trend == 'BULLISH') or
        (_candidate_direction == 'PUT'  and dominant_trend == 'BEARISH')
    )
    abnormal_repricing_score = round(
        (_gap_score_raw   * 20.0) +
        (_vol_score_raw   * 20.0) +
        (_range_score_raw * 15.0) +
        (vwap_acceptance_score * 15.0) +
        (_dv_score_raw    * 10.0) +
        (vol_expansion_potential * 10.0) +
        ((1.0 if _ema_aligned else 0.3) * 10.0),
        1
    )

    # Repricing state
    if abnormal_repricing_score >= 75:
        repricing_state = "EXTREME"
    elif abnormal_repricing_score >= 60:
        repricing_state = "ACTIVE"
    elif abnormal_repricing_score >= 45:
        repricing_state = "WATCH"
    else:
        repricing_state = "NORMAL"

    # Repricing reason codes
    _repr_reasons = []
    if abs(gap_pct) >= 1.5:              _repr_reasons.append("GAP_SHOCK")
    if vol_ratio >= 2.5:                 _repr_reasons.append("RVOL_SPIKE")
    if range_expansion_vs_20d >= 1.8:    _repr_reasons.append("RANGE_EXPANSION")
    if vwap_acceptance_score >= 0.8:     _repr_reasons.append("VWAP_ACCEPTANCE")
    if vwap_acceptance_score <= 0.3 and abs(gap_pct) > 0.5: _repr_reasons.append("VWAP_REJECTION")
    if dollar_volume_zscore >= 2.0:      _repr_reasons.append("LIQUIDITY_SURGE")
    if vol_expansion_potential >= 0.7:   _repr_reasons.append("VOL_DISPLACEMENT")
    repricing_reason_codes = "|".join(_repr_reasons) if _repr_reasons else "NONE"

    # ── END SPRINT A Fields ──────────────────────────────────────────────────   # === BUILD OUTPUT ===

    # DISC-01 / FIX-01: Structural stop/target hierarchy:
    #   1. asymmetry_gate (shelf geometry, R≥2.0)   — most precise
    #   2. Wyckoff initial_target / stop_loss        — structural range levels
    #   3. ATR fallback                              — last resort
    # Prices are numeric evidence, not display text: a valid sub-cent close
    # must not become a fabricated zero before the integrity boundary.
    current_price = float(px)

    _use_asymmetry = (
        _SWING_FUSION_AVAILABLE
        and asymmetry_result.get('asymmetry_pass', False)
        and asymmetry_result.get('stop') is not None
    )

    if _use_asymmetry:
        structural_stop   = round(float(asymmetry_result['stop']),    2)
        structural_target = round(float(asymmetry_result['target1']), 2)
        stop_loss         = structural_stop
        _stop_source      = 'ASYMMETRY_GATE'
        _target_source    = 'ASYMMETRY_GATE'
    else:
        _wyckoff_stop   = wyckoff_data.get('stop_loss')
        _wyckoff_target = wyckoff_data.get('initial_target')
        if _wyckoff_stop is not None:
            _ws = float(_wyckoff_stop)
            _valid_stop = (current_price * 0.75) <= _ws <= (current_price * 1.25)
        else:
            _valid_stop = False
        if _valid_stop:
            structural_stop = round(float(_wyckoff_stop), 2)
            stop_loss       = structural_stop
            _stop_source    = 'WYCKOFF'
        else:
            _atr_stop_dist  = max(atr_14 * 1.5, current_price * 0.02)
            structural_stop = round(current_price - _atr_stop_dist, 2)
            stop_loss       = structural_stop
            _stop_source    = 'ATR_FALLBACK'
        _trade_dir = str(wyckoff_data.get('trade_direction', 'NONE')).upper()
        if _wyckoff_target is not None:
            _wt = float(_wyckoff_target)
            _valid_target = (
                (_trade_dir == 'LONG'  and _wt > current_price) or
                (_trade_dir == 'SHORT' and _wt < current_price) or
                (_trade_dir == 'NONE'  and abs(_wt - current_price) / max(current_price, 0.01) < 0.30)
            )
        else:
            _valid_target = False
        if _valid_target:
            structural_target = round(float(_wyckoff_target), 2)
            _target_source    = 'WYCKOFF'
        else:
            structural_target = None
            _target_source    = 'PENDING_OI'

    # The legacy structural stop is retained for compatibility, but the
    # governed invalidation is side-aware and must never use the ATR fallback.
    # A missing authoritative value stays missing; Options may not turn it into
    # a conventional percentage stop.
    _governed_invalidation_spot = None
    _governed_invalidation_source = 'MISSING_AUTHORITATIVE_INVALIDATION'
    _validation_invalidation = wyckoff_validation.get('structural_invalidation_level')
    try:
        _validation_invalidation = float(_validation_invalidation)
    except (TypeError, ValueError):
        _validation_invalidation = None
    if _validation_invalidation is not None and (
        (_candidate_direction == 'CALL' and _validation_invalidation < current_price)
        or (_candidate_direction == 'PUT' and _validation_invalidation > current_price)
    ):
        _governed_invalidation_spot = round(_validation_invalidation, 4)
        _governed_invalidation_source = 'WYCKOFF_VALIDATION'
    elif _stop_source != 'ATR_FALLBACK' and structural_stop is not None and (
        (_candidate_direction == 'CALL' and structural_stop < current_price)
        or (_candidate_direction == 'PUT' and structural_stop > current_price)
    ):
        _governed_invalidation_spot = round(float(structural_stop), 4)
        _governed_invalidation_source = str(_stop_source)

    # DIR-002 §4.5 / DSC-12/13: under the corrected policy every legacy level
    # field is derived from the assigned side's structural geometry. No ATR,
    # 0.97 or 20-bar ×1.05 formula becomes a stop or target; a missing level
    # stays missing (INCOMPLETE_GEOMETRY / target_state NONE).
    _thesis_fields.update({
        'legacy_stop_loss': structural_stop,
        'legacy_structural_stop_source': _stop_source,
        'legacy_structural_target': structural_target,
        'legacy_structural_target_source': _target_source,
        'legacy_governed_invalidation_spot': _governed_invalidation_spot,
        'legacy_governed_invalidation_source': _governed_invalidation_source,
    })
    if _thesis_governs:
        structural_stop = _adapter['structural_stop']
        stop_loss = _adapter['stop_loss']
        _stop_source = _adapter['structural_stop_source']
        structural_target = _adapter['structural_target']
        _target_source = _adapter['structural_target_source']
        _governed_invalidation_spot = _adapter['governed_invalidation_spot']
        _governed_invalidation_source = _adapter['governed_invalidation_source']

    # Sector / industry lookup — SIC code comes from universe CSV if present
    _sic = ""
    _base_dir = Path(__file__).resolve().parent
    try:
        _sic = str(df.attrs.get("sic_code", "")) if hasattr(df, "attrs") else ""
    except Exception:
        pass
    _sector, _industry = get_sector(ticker, _sic, _base_dir)

    # Universe sector lookup — wins over SIC fallback when available (Step 3)
    _univ_sec = _universe_sector_lookup.get(ticker, {})
    if _univ_sec:
        _sector   = _univ_sec.get("sector",   "") or _sector
        _industry = _univ_sec.get("industry", "") or _industry

    # ENHANCEMENT 3: Macro sector tilt — recompute lift_proxy_score now that
    # _sector is defined. Placed HERE because _sector must exist first.
    _sector_etf_map = {
        "Technology":             "XLK",
        "Industrials":            "XLI",
        "Financials":             "XLF",
        "Materials":              "XLB",
        "Consumer Discretionary": "XLY",
        "Healthcare":             "XLV",
        "Utilities":              "XLU",
        "Consumer Staples":       "XLP",
        "Real Estate":            "XLRE",
        "Energy":                 "XLE",
        "Communication Services": "XLC",
    }
    _etf_signal_score = {
        "LEAD_LONG":          1.0,
        "LONG":               0.5,
        "NEUTRAL":            0.0,
        "NEUTRAL_DEFENSIVE":  0.0,
        "REDUCE_TACTICAL":   -0.5,
        "AVOID":             -1.0,
    }
    _macro_sector_tilt = getattr(cfg, 'macro_sector_signals', {})
    _ticker_etf  = _sector_etf_map.get(_sector, '')
    _etf_signal  = _macro_sector_tilt.get(_ticker_etf, 'NEUTRAL')
    _macro_sector_advisory_score = _etf_signal_score.get(str(_etf_signal).upper(), 0.0)
    _sector_lift = 0.0

    # If universe has explicit sector_etf, use it and recompute lift
    if _univ_sec.get("sector_etf"):
        _ticker_etf  = _univ_sec["sector_etf"]
        _etf_signal  = _macro_sector_tilt.get(_ticker_etf, "NEUTRAL")
        _macro_sector_advisory_score = _etf_signal_score.get(str(_etf_signal).upper(), 0.0)
        _sector_lift = 0.0
    _macro_abstain = str(_univ_sec.get("macro_abstain", "False")).upper() == "TRUE"

    # Recompute lift_proxy_score with real sector lift (replaces placeholder above)
    # lift_proxy_score_v3 — evidence-convergence driven, direction-neutral.
    #
    # Component                    Weight   What it captures
    # comp_strength                  20     Crabel NR7/ATR compression → coiled energy
    # phase_align                    20     Evidence-driven setup quality (truth_conf + events)
    # regime_align                   10     Macro backdrop clarity (not direction)
    # maturity_score                 12     Trend maturity (early = higher options edge)
    # vol_expansion_potential        10     Crabel score — NR7/ATR/inside-bar quality
    # sector baseline                 6     fixed; macro tilt is advisory only
    # volume_abnormality             10     Institutional activity (vol vs 20d avg)
    # range_expansion                 6     Range vs 20d average (momentum displacement)
    # vwap_acceptance                 4     Gap × VWAP alignment
    # convergence                     2     Both engines agree on phase (bonus)
    # Total                         100
    _vol_abn = min(max(vol_ratio - 1.0, 0.0) / 2.0, 1.0)
    _rng_exp = min(max(range_expansion_vs_20d - 1.0, 0.0) / 1.5, 1.0)

    lift_proxy_score = round(
        (comp_strength             * 20.0) +
        (phase_align               * 20.0) +
        (regime_align              * 10.0) +
        (maturity_score            * 12.0) +
        (vol_expansion_potential   * 10.0) +
        ((_sector_lift + 1.0) / 2.0 *  6.0) +
        (_vol_abn                  * 10.0) +
        (_rng_exp                  *  6.0) +
        (vwap_acceptance_score     *  4.0) +
        (_convergence_score        *  2.0),
        1
    )
    
    # Get phase (use Precor if stronger, else Wyckoff)
    phase = str(wyckoff_data.get('current_phase', '')).upper()
    phase_strength = float(wyckoff_data.get('phase_evidence_strength', 0))

    if precor_data:
        precor_phase = precor_data.get('wyckoff_phase', '')
        precor_phase_conf = precor_data.get('wyckoff_phase_conf', 0.0)
        if precor_phase and precor_phase_conf > phase_strength:
            phase = precor_phase
            phase_strength = precor_phase_conf

    # ── Pre-dict computations (D2 fix — extracted from inline dict) ──────────
    # Stale data detection — used in candidate_lane and bar_data fields
    _bar_days_old_val  = _bar_days_old_safe(df)
    _data_source_attr  = str(getattr(df, 'attrs', {}).get('data_source', 'UNKNOWN') or 'UNKNOWN').upper()
    _data_asof_attr    = str(getattr(df, 'attrs', {}).get('data_as_of', 'UNKNOWN') or 'UNKNOWN')
    _is_stale, _bar_evidence_state, _bar_evidence_reason = _governed_bar_evidence(
        _data_source_attr, _bar_days_old_val
    )

    # Candidate lane — computed cleanly outside dict (D2 fix)
    if _is_stale:
        _candidate_lane = 'SUPPRESSED'
    elif abnormal_repricing_score >= 55 and lift_proxy_score >= 40:
        _candidate_lane = 'HYBRID'
    elif abnormal_repricing_score >= 60:
        _candidate_lane = 'REPRICING'
    else:
        _candidate_lane = 'STRUCTURE'

    # Bucket fields for Vanguard contract (D5 + Section 6)
    _dom_event_bucket     = _dominant_event_bucket(_dom_event_norm)
    _event_fam            = _event_family(_dom_event_norm)
    _event_evidence_bkt   = _bucket_event_evidence(_event_ev_str)
    _truth_conf_bkt       = _bucket_truth_confidence(_truth_conf)
    _move_age_bkt         = _bucket_move_age(_move_age_bars)
    _crabel_bkt           = _bucket_crabel(_crabel_score_raw, crabel_result.get('pattern', ''))

    _governed_rr_underlying = None
    if (
        structural_target is not None
        and _governed_invalidation_spot is not None
        and current_price > 0
    ):
        _governed_risk = abs(current_price - _governed_invalidation_spot)
        if _thesis_governs and _thesis_side in {'BULL', 'BEAR'}:
            # DSC-12: signed per side; a wrong-side level can never hide in abs().
            _sign = 1.0 if _thesis_side == 'BULL' else -1.0
            _reward = _sign * (structural_target - current_price)
            _risk = _sign * (current_price - _governed_invalidation_spot)
            if _risk > 0:
                _governed_rr_underlying = round(_reward / _risk, 2)
        elif _governed_risk > 0:
            _governed_rr_underlying = round(
                abs(structural_target - current_price) / _governed_risk,
                2,
            )

    signal = {
        'ticker': ticker,
        'tier': tier,
        'tier_label': tier_label,
        **_tier_fields,
        'stock_price': current_price,
        'entry_price': current_price,
        # DISC-01 / FIX-01: structural stop — from asymmetry gate, Wyckoff, or ATR fallback
        'stop_loss':               structural_stop,
        'structural_stop':         structural_stop,
        'structural_stop_source':  _stop_source,
        'structural_target':       structural_target,
        'structural_target_source':_target_source,
        'wyckoff_entry_trigger':   str(wyckoff_data.get('entry_trigger', '') or ''),
        # rr_underlying = structural price R:R (computed below); rr = alias
        'phase': phase,
        
        # Scores
        'wyckoff_score': round(wyckoff_score, 1),
        # P0-06 (7 Oct 2026): the score that sets tier/composite is published under its own name. It used to be
        # written as 'crabel_score' and then silently overwritten by the precor score below (the published value).
        'discovery_crabel_score': round(crabel_score, 1),
        'composite_score': round(composite_score, 1),          # raw (pre-prior)
        'composite_adjusted': round(composite_for_tier, 1),    # Enhancement 1: post-prior
        'prior_adjustment': prior_adj,                         # Enhancement 1: delta applied
        'prior_label': prior_label,                            # Enhancement 1: human label
        'lift_proxy_score': lift_proxy_score,                  # Enhancement 3 + Sprint A v2: 9-component ranking score
        'macro_core_effective_delta': 0.0,
        'macro_candidate_authority': 'NONE',
        'macro_direction_authority': 'NONE',
        'macro_capital_authority': 'ADVISORY_ONLY',
        'macro_sector_advisory_score': _macro_sector_advisory_score,
        # ── SPRINT A: Abnormal Repricing & Candidate Lane ─────────────────
        'gap_pct':                   gap_pct,
        'range_pct':                 range_pct,
        'range_expansion_vs_20d':    range_expansion_vs_20d,
        'dollar_volume_zscore':      dollar_volume_zscore,
        'vwap_acceptance_score':     round(vwap_acceptance_score, 3),
        'abnormal_repricing_score':  abnormal_repricing_score,
        'repricing_state':           repricing_state,
        'repricing_reason_codes':    repricing_reason_codes,
        'repricing_direction':       repricing_direction,  # CALL/PUT/COUNTER_CALL/COUNTER_PUT
        # candidate_lane — computed before dict (D2 fix, no inline date parsing)
        'candidate_lane':         _candidate_lane,
        # ── Vanguard bucket contract (D5 + Section 6) ─────────────────────────
        # These are the clean bucketed fields Vanguard state keys will use.
        # Do not add to actuarial hash yet — use as features and fallback dims.
        'dominant_event_norm':      _dom_event_norm,
        'dominant_event_bucket':    _dom_event_bucket,
        'event_family':             _event_fam,
        'event_evidence_bucket':    _event_evidence_bkt,
        'truth_confidence_bucket':  _truth_conf_bkt,
        'move_age_bucket':          _move_age_bkt,
        'crabel_bucket':            _crabel_bkt,

        # Canonical stale / data-quality fields: written once, in the data-provenance block below
        # (P0-06, 7 Oct 2026: this block repeated the same keys with the same values).
        # Output-trust item 11 (ACK D11-2): the governing setup's held-out within-hold rate, else null (NO_SETUP_RATE).
        # Rollback: B1 (ACK 3 Oct 2026) 40 + 0.25 x composite, clamped 35-75 - a rescaled score, not a probability.
        **(discovery_win_probability(_lane_fields) if not _legacy_tier else
           {'win_probability': round(win_probability, 1),
            'win_probability_basis': 'COMPOSITE_RESCALED_NOT_A_PROBABILITY', 'win_probability_n': None}),
        'composite_basis': 'LEGACY_WYCKOFF_CRABEL',
        'wyckoff_phase_bucket':   phase_bucket,           # broad bucket — actuarial DB state hash
        'wyckoff_phase_granular': phase_bucket_granular,  # sub-phase — setup quality scoring
        'wyckoff_mode_phase_key': _mode_phase_key,  # v2 structural identity; not legacy actuarial bucket
        'wyckoff_mode_phase_source': _mode_phase_source,
        'atr_pct': round(atr_pct_val, 2),                     # Enhancement 4: for viability audit
        'adv_dollars': round(adv_dollars, 0),                  # Enhancement 4: for viability audit
        'adx_14': adx_14_val,                                  # State hash dim 6 — ADX raw value
        'atr_percentile_rank': atr_pct_rank,                   # State hash dim 7 — ATR percentile rank (0-100)
        'catalyst_proximity': catalyst_proximity_bucket(        # State hash dim 5 — bucketed proximity
            early_signal.get('days_to_trigger', 999) if early_signal else 999
        ),
        
        # Wyckoff data — full evidence fields forwarded downstream
        'current_phase':          wyckoff_data.get('current_phase', ''),
        'phase_evidence_strength': round(phase_strength, 1),
        'dominant_event':         wyckoff_data.get('dominant_event', ''),
        'event_evidence_strength': round(float(wyckoff_data.get('event_evidence_strength', 0)), 1),
        'control_state':          wyckoff_data.get('control_state', ''),
        # DIR-002: mirrored range-break observations are shadow evidence only.
        'sym_range_break_authority': wyckoff_data.get('sym_range_break_authority'),
        'sym_range_break_status': wyckoff_data.get('sym_range_break_status'),
        'sym_range_break_policy_version': wyckoff_data.get('sym_range_break_policy_version'),
        'sym_bull_break_count': wyckoff_data.get('sym_bull_break_count'),
        'sym_bull_fail_back_count': wyckoff_data.get('sym_bull_fail_back_count'),
        'sym_bear_break_count': wyckoff_data.get('sym_bear_break_count'),
        'sym_bear_fail_back_count': wyckoff_data.get('sym_bear_fail_back_count'),
        'sym_phase_c_event_candidate': wyckoff_data.get('sym_phase_c_event_candidate'),
        'sym_control_status': wyckoff_data.get('sym_control_status'),
        'sym_bull_control_score': wyckoff_data.get('sym_bull_control_score'),
        'sym_bear_control_score': wyckoff_data.get('sym_bear_control_score'),
        'sym_upward_failed_thrust_count': wyckoff_data.get('sym_upward_failed_thrust_count'),
        'sym_downward_failed_thrust_count': wyckoff_data.get('sym_downward_failed_thrust_count'),
        # Evidence quality fields — drive phase_align and EIL/MVE confidence
        'truth_confidence':       round(_truth_conf, 1),
        'wyckoff_setup_quality':  _wyk_setup_qual,
        **_wyckoff_bias_fields(_exec_bias),
        'wyckoff_mode':           _wyckoff_mode,
        'phase_convergence':      round(_convergence_score, 3),
        'event_quality':          (
            'HIGH'    if _dom_event_norm in _HIGH_QUALITY_EVENTS else
            'MEDIUM'  if _dom_event_norm in _MED_QUALITY_EVENTS  else
            'OBSERVE'
        ),
        # Crabel data — full numeric score forwarded (precor's score; unchanged published value of crabel_score)
        'crabel_score':           round(_crabel_score_raw, 1),
        'crabel_compression':     round(crabel_result.get('compression', float('nan')), 3),
        'crabel_pattern':         crabel_result.get('pattern', ''),
        # Move age — how fresh is the detected event
        'move_age_bars':          _move_age_bars,
        # Transition signal — where structure is heading
        'wyckoff_transition_to':  _wyk_trans_to,
        'wyckoff_transition_conf': round(_wyk_trans_conf, 1),
        'precor_transition_to':   _precor_trans_to,
        **prefixed_validation_fields(wyckoff_validation),
        **_shadow_candidate_geometry,
        **_thesis_fields,

        # Direction governance Stage 0. The thesis direction is frozen here;
        # downstream stages may challenge/invalidate it but not silently flip it.
        'discovery_direction_preliminary': _candidate_direction,
        'discovery_direction_status': _discovery_direction_status,
        'discovery_direction_basis': _discovery_direction_basis,
        'direction':             _candidate_direction,
        # XLU-D10 (ACK 2 Oct 2026): Phase and Event categorise the trade on its own side.
        **_thesis_category_fields(_beh, _candidate_direction, _governing),
        'direction_authority':   'DISCOVERY_GOVERNED',
        'governed_invalidation_spot': _governed_invalidation_spot,
        'governed_invalidation_source': _governed_invalidation_source,
        'fusion_direction':      fusion_result.get('direction',       'NONE'),
        'fusion_intent':         fusion_result.get('intent',          'OBSERVE_ONLY'),
        'fusion_alignment_score':round(float(fusion_result.get('alignment_score', 0.0)), 1),
        'fusion_rule_fired':     fusion_result.get('fusion_rule_fired', ''),
        'fusion_contradictions': len(fusion_result.get('contradictions', [])),
        # DISC-01: asymmetry gate outputs — R:R from shelf geometry
        'asymmetry_pass':        asymmetry_result.get('asymmetry_pass', False),
        'asymmetry_R':           round(float(asymmetry_result.get('R_to_T1', 0.0)), 3),
        'shelf_high':            asymmetry_result.get('shelf_high'),
        'shelf_low':             asymmetry_result.get('shelf_low'),
        'asymmetry_entry':       asymmetry_result.get('entry'),
        'asymmetry_stop':        asymmetry_result.get('stop'),
        'asymmetry_target1':     asymmetry_result.get('target1'),
        # rr_underlying — structural price R:R (best available source)
        # Computed here once; all downstream modules read this field.
        'rr_underlying': _governed_rr_underlying,
        'rr_confidence': (
            'HIGH'   if _stop_source in ('ASYMMETRY_GATE',) and _target_source == 'ASYMMETRY_GATE'
            else 'MEDIUM' if _stop_source == 'WYCKOFF'
            else 'LOW'
        ),
        'rr_source':   f'DISCOVERY_{_governed_invalidation_source}_{_target_source}',
        'rr':          _governed_rr_underlying,  # backward-compat alias
        
        # Precor data — reconciled (see _reconcile_intent below)
        'precor_phase': precor_data.get('wyckoff_phase', '') if precor_data else '',
        'precor_intent': _precor_intent,
        'precor_intent_raw': precor_data.get('intent', '') if precor_data else '',  # audit field
        'precor_control': precor_data.get('control_state', '') if precor_data else '',
        # Trend maturity fields — surfaced for Intelligence Lab and tier gating
        'dominant_trend': dominant_trend,
        'ema_stack': _get_ema_stack(df),
        'days_above_ema50': _days_above_ema50(df),
        'pct_from_52w_low': _pct_from_52w_low(df),
        
        # Indicators
        'ATR_14': round(atr_14, 2),
        'VWAP': round(vwap, 2),
        'vwap_bias': vwap_bias,
        'volume_ratio': round(vol_ratio, 2),
        'EMA9': round(df['EMA9'].iloc[-1], 2),
        'EMA21': round(df['EMA21'].iloc[-1], 2),
        'EMA50': round(df['EMA50'].iloc[-1], 2),
        'EMA200': round(df['EMA200'].iloc[-1], 2),
        
        'timestamp': datetime.now().isoformat(),
        
        # External regime snapshot is retained for display and later analysis.
        # It has zero membership, direction, score or capital authority.
        'macro_regime': getattr(cfg, 'active_regime', 'UNKNOWN'),
        'active_regime': getattr(cfg, 'active_regime', 'UNKNOWN'),
        # DISC-02: VMS scanner context — injected from scanner_context_{run_id}.json
        'vms_score':    _vms_score,
        'vms_decision': _vms_decision or 'UNKNOWN',
        'scanner_source': _scanner_source or ('UNIVERSE_SCANNER' if _vms_ticker_data else ''),
        'scanner_run_id': str(_vms_ticker_data.get('scanner_run_id', '') or ''),
        'scanner_timestamp_utc': str(_vms_ticker_data.get('scanner_timestamp_utc', '') or ''),
        'scanner_signal_type': _scanner_signal_type or 'UNKNOWN',
        'scanner_score': _vms_ticker_data.get('scanner_score', _vms_score),
        'scanner_decision': str(_vms_ticker_data.get('scanner_decision', _vms_decision) or 'UNKNOWN'),
        'scanner_confidence': _vms_ticker_data.get('scanner_confidence', ''),
        'scanner_data_quality': str(_vms_ticker_data.get('scanner_data_quality', '') or ('CONFIRMED' if _vms_ticker_data else 'MISSING')),
        'scanner_reason_codes': _vms_ticker_data.get('scanner_reason_codes', ''),
        'scanner_pattern_tags': _vms_ticker_data.get('scanner_pattern_tags', ''),
        'scanner_sector': _vms_ticker_data.get('scanner_sector', ''),
        'scanner_price': _vms_ticker_data.get('scanner_price', ''),
        'scanner_volume': _vms_ticker_data.get('scanner_volume', ''),
        'scanner_rvol': _vms_ticker_data.get('scanner_rvol', ''),
        'scanner_watchlist_lane': _vms_ticker_data.get('scanner_watchlist_lane', ''),
        'scanner_age_hrs': _vms_ticker_data.get('scanner_age_hrs', ''),
        'scanner_stale': _vms_ticker_data.get('scanner_stale', ''),
        # L1-CHANGE-2: Scanner routing fields — scanner takes precedence over news terminal.
        'scanner_primary_route': _vms_ticker_data.get('scanner_primary_route', ''),
        'route_source':   _vms_ticker_data.get('route_source', 'DEFAULT'),
        'signal_source':  _vms_ticker_data.get('signal_source', ''),
        'news_terminal_role': _vms_ticker_data.get('news_terminal_role', ''),
        'vol_spread': _vms_ticker_data.get('vol_spread', ''),
        'iv_rank': _vms_ticker_data.get('iv_rank', ''),
        # L1-CHANGE-2: final_discovery_route — scanner VMS wins; news terminal demoted.
        # L4-STEP3: Grade route override takes precedence when signal_grade_route is set.
        'final_discovery_route': (
            'EXCLUDED'      if _vms_ticker_data.get('scanner_primary_route') == 'SCANNER_BLOCKED' else
            _vms_ticker_data.get('signal_grade_route') if _vms_ticker_data.get('signal_grade_route') else
            _vms_ticker_data.get('scanner_primary_route') if _vms_ticker_data.get('scanner_primary_route')
            else 'WATCHLIST_ONLY'   # no scanner signal → watchlist minimum
        ),
        # L4-STEP4: Signal timestamp + grade fields — pass-through to morning gate.
        'signal_detected_at': _vms_ticker_data.get('signal_detected_at', ''),
        'signal_grade':       _vms_ticker_data.get('signal_grade', ''),
        'signal_hours_lead':  _vms_ticker_data.get('signal_hours_lead', ''),
        'lss_score':          _vms_ticker_data.get('lss_score', ''),
        'lss_decision':       _vms_ticker_data.get('lss_decision', ''),

        # Sector context — from enriched universe file when available (Step 3)
        'sector':        _sector,
        'sector_etf':    _ticker_etf,
        'industry':      _industry,
        'macro_abstain': str(_macro_abstain).lower(),
        **macro_quant_columns_for_row(
            getattr(cfg, 'macro_quant_packet', None),
            {'ticker': ticker, 'sector': _sector, 'sector_etf': _ticker_etf},
        ),

        # ── Data provenance — set by load_bars() ──────────────────────────────
        # data_source: POLYGON_FRESH | CACHE_OK | STALE_CACHE
        # data_as_of:  ISO date of last bar in the series used for this signal.
        # is_stale:    True when stale-cache fallback is used or bar age > 5 days.
        # Used by orchestrator, Vanguard, MVE, EIL and Intelligence Lab.
        'data_source':       _data_source_attr,
        'data_as_of':        _data_asof_attr,
        'is_stale':          bool(_is_stale),

        # Canonical trust fields — names MVE and Intelligence Lab consume.
        # bar_data_source mirrors data_source with the canonical key name.
        # bar_data_days_old: integer days since last bar. 0 = today, >5 = stale.
        # bar_data_asof: same as data_as_of with the canonical key name.
        'bar_data_source':   _data_source_attr,
        'bar_data_asof':     _data_asof_attr,
        'bar_data_days_old': _bar_days_old_val,
        'bar_evidence_state': _bar_evidence_state,
        'bar_evidence_reason': _bar_evidence_reason,

        # ── OPTIONS CONTRACT SCAFFOLDING (FIX-DTE-01) ─────────────────────────
        # Discovery does not price options — that is avshunter_options_intelligence.py's job.
        # However discovery MUST write placeholder fields so that:
        #   1. build_packages_from_discovery.py can seed the options_contract block
        #   2. avshunter_monetisation_policy.py does not hard-block on dte=0
        #   3. The EIL CSV has non-null dte for the MP gate
        #
        # dte is derived from the DTE_MATRIX in options_intelligence using (tier, phase).
        # We replicate the same logic here so the field is populated before OI runs.
        # OI will overwrite with the actual selected contract DTE after chain fetch.
        'dte':           _derive_dte_from_phase(
                             int(tier) if isinstance(tier, (int, float)) else 2,
                             (phase[:1].upper() if phase else 'C')
                         ),
        'expiry':        None,   # OI populates after contract selection
        'strike':        None,   # OI populates after contract selection
        'contract_type': None,
        'bid':           None,
        'ask':           None,
        'premium':       None,
        'iv':            None,
        'ivp':           None,
        # rr is set above as rr_underlying — DO NOT overwrite with None here
    }

    # R/R cap: structural R/R can be anomalously high when stop is nearly at price
    # (max(price - stop, 0.01) clamps denominator to $0.01, producing values like 5125x).
    # Cap output at MAX_RR=50x and stamp rr_flag so the anomaly is visible in the manifest.
    _MAX_RR = 50.0
    _rr_raw = signal.get('rr_underlying')
    if _rr_raw is None and _thesis_governs:
        # Missing structural target/invalidation is not a zero-risk anomaly.
        signal['rr_flag'] = 'RR_NOT_ASSESSABLE'
    elif _rr_raw is None or _rr_raw == 0:
        signal['rr_flag'] = 'RR_ANOMALY_ZERO_RISK'
    elif abs(_rr_raw) > _MAX_RR:
        signal['rr_flag'] = f'RR_ANOMALY_CAPPED_FROM_{round(abs(_rr_raw), 1)}'
        _capped = _MAX_RR if _rr_raw > 0 else -_MAX_RR
        signal['rr_underlying'] = _capped
        signal['rr'] = _capped
    else:
        signal['rr_flag'] = 'RR_OK'

    signal['_beh001_candidates'] = _beh['candidates']
    signal['intake_flags'] = "|".join(_intake_flags) if _intake_flags else "NONE"
    signal['price_band'] = price_band(px, cfg)
    # Trade lane (ACK, 4 Oct 2026): A trade now / B early entry / C awaiting trigger; NO_LIVE_SETUP drops.
    # S2-1: the lane is the governing setup's (selected once, above).
    signal.update(_lane_fields)
    signal.update({k: v for k, v in _governed_inval.items() if k != 'governed_invalidation_level'})

    # Add early position fields if applicable. DSC-13: under the corrected
    # policy the Tier-0 heuristic never overwrites the structural stop (a
    # long-only price x 0.97), Wyckoff control or phase; it keeps its own
    # early_* fields.
    if early_signal:
        signal = _merge_early_fields(signal, early_signal, thesis_governs=_thesis_governs, legacy_tier=_legacy_tier)

    return signal


def _merge_early_fields(signal: dict, early_signal: dict, *, thesis_governs: bool, legacy_tier: bool) -> dict:
    """Merge the Tier-0 early-position heuristic's fields into the signal.

    DSC-13: under the thesis the heuristic never overwrites the structural stop, control or phase (early_* fields).
    Output-trust item 11 (live 10 Oct 2026 run): under the thesis tier it never overwrites tier / tier_label either -
    its tier 0 / TIER_0_EARLY had relabelled 1,488 rows as tier 0. Kept as early_tier / early_tier_label.
    """
    early = dict(early_signal)
    renamed = ('stop_loss', 'stop_pct', 'phase', 'phase_strength', 'control_state') if thesis_governs else ()
    if not legacy_tier:
        renamed += ('tier', 'tier_label')
    for key in renamed:
        if key in early:
            early[f'early_{key}'] = early.pop(key)
    signal.update(early)
    return signal


# ============================= MAIN ========================================

# DTE scaffold — mirrors DTE_MATRIX in avshunter_options_intelligence.py
# (tier, phase) → target DTE. OI overwrites with actual contract DTE after chain fetch.
_DTE_SCAFFOLD = {
    (0, 'A'): 45, (0, 'B'): 45, (0, 'C'): 38, (0, 'D'): 30, (0, 'E'): 21,
    (1, 'A'): 45, (1, 'B'): 45, (1, 'C'): 38, (1, 'D'): 30, (1, 'E'): 21,
    (2, 'A'): 60, (2, 'B'): 60, (2, 'C'): 45, (2, 'D'): 38, (2, 'E'): 30,
    (3, 'A'): 75, (3, 'B'): 75, (3, 'C'): 60, (3, 'D'): 45, (3, 'E'): 38,
}

def _derive_dte_from_phase(tier: int, phase: str) -> int:
    """Return target DTE scaffold for (tier, phase) pair. Never returns 0."""
    return _DTE_SCAFFOLD.get((min(tier, 3), phase), 45)


def assign_discovery_horizon(signal: dict) -> str:
    """FIX 3: Assign horizon bucket based on signal quality and phase alignment.

    Returns: '1_5d', '6_10d', '11_20d', or None (genuine no-signal discard).
    Replaces binary has_current_phase_alignment filter with three-horizon router.

    1_5d  : Tier 0/1 with immediate trigger confirmed
    6_10d : Tier 2 or structural setup building
    11_20d: Tier 3 or regime transition watch
    None  : NO_SIGNAL_AT_ANY_HORIZON — only legitimate discard
    """
    tier = signal.get("tier", 99)
    wyckoff_phase = str(signal.get("wyckoff_phase", "") or signal.get("phase_best", "") or "").upper()
    trigger_quality = str(signal.get("trigger_quality", "") or "").upper()
    composite = float(signal.get("composite") or signal.get("composite_score") or 0.0)

    # Immediate edge confirmed (current phase alignment)
    if tier in (0, 1) or trigger_quality in ("STRONG", "SINGLE"):
        return "1_5d"
    # Structural setup building (6-10d)
    if tier == 2 or composite >= 45.0 or wyckoff_phase in ("B", "C"):
        return "6_10d"
    # Regime transition signal (11-20d watch)
    if tier == 3 or composite >= 30.0:
        return "11_20d"
    # Genuine no-signal
    return None


# ============================= ACTIVIST SIGNALS ================================

def _load_activist_signals() -> Dict[str, Dict[str, Any]]:
    """
    Load SEC activist signals written by sec_activist_monitor.py.
    Returns {ticker_upper: signal_dict} or {} if file missing or malformed.
    ADVISORY ONLY — never gates any discovery verdict.
    """
    signal_path = ROOT / "dropbox" / "macro" / "sec_activist_signals.json"
    if not signal_path.exists():
        return {}
    try:
        data = json.loads(signal_path.read_text(encoding="utf-8-sig"))
        if not data.get("advisory_only"):
            return {}
        return {
            s["ticker"].upper(): s
            for s in data.get("signals", [])
            if s.get("ticker")
        }
    except Exception as exc:
        logging.getLogger("AVSHUNTER_ULTIMATE").info(
            "Activist signal load skipped: %s", exc
        )
        return {}


def _enrich_with_activist_signals(
    df: "pd.DataFrame",
    activist_signals: Dict[str, Dict[str, Any]],
    logger: logging.Logger,
) -> "pd.DataFrame":
    """
    Append activist signal columns to a discovery candidates DataFrame.
    All new columns are display-only — no existing column is modified.
    """
    def _get_field(ticker: str, field: str, default: str = "") -> str:
        sig = activist_signals.get(str(ticker).upper(), {})
        return sig.get(field, default)

    if "ticker" not in df.columns:
        return df

    df["activist_signal"]       = df["ticker"].apply(lambda t: _get_field(t, "signal_label"))
    df["activist_filing_date"]  = df["ticker"].apply(lambda t: _get_field(t, "filing_date"))
    df["activist_filing_type"]  = df["ticker"].apply(lambda t: _get_field(t, "filing_type"))
    df["activist_note"]         = df["ticker"].apply(lambda t: _get_field(t, "avshunter_note"))
    df["activist_priority_boost"] = df["ticker"].apply(
        lambda t: "TRUE" if _get_field(t, "signal_label") else ""
    )

    matched = df["activist_signal"].ne("").sum()
    if matched > 0:
        logger.info("Activist signals: %d universe matches enriched", matched)
        for ticker in df.loc[df["activist_signal"].ne(""), "ticker"]:
            sig = activist_signals.get(str(ticker).upper(), {})
            logger.info(
                "  ACTIVIST SIGNAL on %s: %s filed %s",
                ticker, sig.get("signal_label", ""), sig.get("filing_date", ""),
            )
    return df


# ==============================================================================


def _beh001_candidates_for_drop(ticker, df, cfg, outcome: dict, read: Optional[set] = None) -> list:
    """BEH-001 (ACK, 1 Oct): a ticker that Discovery does not pass on is still
    read on every timeframe; its candidates carry the Discovery outcome as an
    attribute for downstream owners. Never raises. A ticker read successfully
    is added to ``read`` (the candidate ledger's evidence of absence)."""
    try:
        policy, _ = _beh001_runtime()
        beh = _beh001_reading(ticker, df, cfg, policy)
    except Exception:
        return []
    if read is not None:
        read.add(str(ticker).strip().upper())
    for candidate in beh["candidates"]:
        candidate["Discovery_Outcome"] = outcome.get("outcome")
        candidate["Discovery_Reason"] = outcome.get("reason_code")
        candidate["Discovery_Tier"] = outcome.get("tier", "")
    return beh["candidates"]


def _thesis_category_fields(beh, direction, governing=None) -> dict:
    """Phase/Event categorisation from the governing setup (S2-1); never raises (XLU-D10)."""
    from domain.structure_behaviour.thesis_category import EVIDENCE_FIELDS, FIELDS, governed_thesis
    try:
        return governed_thesis((beh or {}).get('readings') or {}, direction, governing)
    except Exception as exc:
        out = {field: None for field in (*FIELDS, *EVIDENCE_FIELDS)}
        out['thesis_structure_alignment'] = f'NOT_EVALUATED_ERROR:{type(exc).__name__}'
        return out


def _wyckoff_bias_fields(legacy_bias) -> dict:
    """XLU-D10 (ACK 2 Oct 2026): OBSERVE_ONLY is not a decision. The legacy value is kept as
    lineage; the published bias is directional or NO_DIRECTIONAL_BIAS."""
    legacy = str(legacy_bias or 'OBSERVE_ONLY').strip().upper()
    return {'wyckoff_execution_bias': legacy if legacy in {'BULLISH', 'BEARISH'} else 'NO_DIRECTIONAL_BIAS',
            'legacy_wyckoff_execution_bias': legacy}


def _beh001_record_ledger(candidates: list, read_tickers, run_id: str, path, last_bar=None) -> str:
    """C-03 core / RQ-2: append this run's candidate life cycle. Never fails
    Discovery: on any error the candidates are marked LEDGER_UNAVAILABLE and the
    status is returned for the manifest."""
    try:
        from canonical_data.behavioural_candidate_ledger import BehaviouralCandidateLedger
        ledger = BehaviouralCandidateLedger(path)
        ledger.record_run(run_id, candidates, read_tickers, ticker_last_bar=last_bar)
        # B4.2 part 2 (R3, ACK 12 Oct 2026): each thesis event / entry opportunity, as it develops (append-only).
        ledger.record_opportunities(run_id, candidates)
        return "RECORDED"
    except Exception as exc:
        for candidate in candidates:
            candidate["Lifecycle_Event"] = "LEDGER_UNAVAILABLE"
            candidate.setdefault("First_Seen_Run", None)
            candidate.setdefault("First_Seen_As_Of", None)
        logging.getLogger("AVSHUNTER_ULTIMATE").warning(
            "BEH-001 candidate ledger not recorded: %s: %s", type(exc).__name__, exc)
        return f"LEDGER_ERROR:{type(exc).__name__}"


def _write_opportunity_cohort(ledger_path, out_path, *, bars_for=None) -> str:
    """R3 (B4.2 part 2): one row per thesis event / entry opportunity with its recognition lag and outcome views,
    from the append-only ledger and the daily store. Context for mining; never fails Discovery."""
    try:
        from canonical_data.behavioural_candidate_ledger import BehaviouralCandidateLedger
        from domain.opportunity_outcomes import opportunity_cohort
        if bars_for is None:
            from canonical_data import read_canonical_history
            bars_for = lambda t: read_canonical_history(t, max_staleness_days=None)  # noqa: E731
        rows = opportunity_cohort(BehaviouralCandidateLedger(ledger_path).opportunities(), bars_for)
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(rows).to_csv(out_path, index=False)
        return f"WRITTEN:{len(rows)}"
    except Exception as exc:
        logging.getLogger("AVSHUNTER_ULTIMATE").warning("Opportunity cohort not written: %s: %s",
                                                         type(exc).__name__, exc)
        return f"COHORT_ERROR:{type(exc).__name__}"


def _scan_with_lifecycle(ticker, df, cfg, wyckoff_engine):
    """DSC-20: scan one ticker; an exception is a visible ERROR row, not a crash.

    Returns (signal, None) for a survivor, or (None, lifecycle_row) for an
    eligibility DROP (typed reason) or a per-ticker ERROR.
    """
    diagnostic: dict = {}
    row = {"ticker": str(ticker).strip().upper(), "next_stage": "", "horizon_bucket": "", "tier": ""}
    try:
        signal = scan_ticker_ultimate(ticker, df, cfg, wyckoff_engine, eligibility_diagnostic=diagnostic)
    except Exception as exc:
        return None, {**row, "outcome": "ERROR", "lifecycle_state": "ERROR_STAGE",
                      "reason_code": f"SCAN_EXCEPTION_{type(exc).__name__}"}
    if signal is None:
        return None, {**row, "outcome": "DROP", "lifecycle_state": "DROPPED_STAGE",
                      "reason_code": diagnostic.get("reason_code", "NO_SIGNAL_AT_ANY_HORIZON")}
    reason = _lane_drop_reason(signal)
    if reason is not None:
        # Nothing to trade or watch this run (ACK, 4 Oct 2026), or only untested intraday setups (ACK, 5 Oct 2026);
        # the reading already made travels with the drop.
        return None, {**row, "outcome": "DROP", "lifecycle_state": "DROPPED_STAGE", "reason_code": reason,
                      "tier": signal.get("tier", ""), "_beh001_candidates": signal.get("_beh001_candidates", [])}
    return signal, None


def _enrich_candidate_records(beh: dict, *, close, atr_daily) -> None:
    """Phase 1: publish every engine candidate as a CandidateRecord (contracts/candidate_record.py), in place.

    The candidate's own levels, side and state are never changed; the contract fields are added once here, so the
    behavioural_candidates file, the lifecycle ledger and the forecast packet all carry the same record.
    """
    from contracts.candidate_record import enrich_candidate
    for candidate in beh.get('candidates') or []:
        enrich_candidate(candidate, close=close, atr_daily=atr_daily, readings=beh.get('readings') or {})


def _thesis_step(beh: dict):
    """Phase 2: thesis decision per candidate + the ticker spine (ACK 8 Oct 2026 top-down rule).

    Returns (theses, {'side': BULL|BEAR|UNASSIGNED, 'info': spine details}). Intraday counts as measured when any
    intraday timeframe was evaluated; it only labels the spine (intraday_alignment), never sets the side.
    """
    from contracts.thesis_record import INTRADAY_TIMEFRAMES, build_thesis, ticker_spine
    readings = beh.get('readings') or {}
    theses = [build_thesis(c, readings=readings) for c in beh.get('candidates') or []]
    intraday_measured = any((readings.get(tf) or {}).get('Status') == 'EVALUATED' for tf in INTRADAY_TIMEFRAMES)
    side, info = ticker_spine(theses, intraday_measured=intraday_measured)
    return theses, {'side': side, 'info': info}


def _attach_theses(beh: dict, theses: list, spine: dict, governing) -> None:
    """Carry each thesis decision and its spine role on its own candidate record (one row per candidate)."""
    from contracts.thesis_record import spine_roles
    roles = spine_roles(theses, spine['side'], spine['info'], (governing or {}).get('Candidate_ID'))
    by_id = {t['Candidate_ID']: t for t in theses}
    for candidate in beh.get('candidates') or []:
        t = by_id.get(candidate.get('Candidate_ID')) or {}
        candidate.update({k: v for k, v in t.items() if k.startswith('Thesis_') or k in (
            'Adoption_State', 'Deciding_Reason', 'Unresolved_Condition', 'Lifecycle_State', 'Readiness',
            'Conditional_Bull_Trigger', 'Conditional_Bear_Trigger')})
        candidate['Spine_Role'] = roles.get(candidate.get('Candidate_ID'), 'OTHER')


def _attach_trigger_events(beh: dict, df: pd.DataFrame, policy) -> None:
    """Phase 3: timestamped events for each thesis on ITS OWN timeframe, from ITS OWN origin, against ITS OWN levels.

    Directed thesis: break level = its trigger on its side, plus its invalidation and target. Undirected compression:
    both box edges. Weekly / monthly bars are built from the completed daily bars (the engine's resampling).
    The detector (domain/structure_behaviour/trigger_events.py) chooses no side and gates nothing.
    """
    from domain.structure_behaviour.engine import resample_daily
    from domain.structure_behaviour.sequences import build_sequences
    from domain.structure_behaviour.trigger_events import detect_events
    from contracts.thesis_record import event_readiness, event_timeline
    rules = {'1d': None, '1w': 'W-FRI', '1mo': 'ME'}
    sessions = [str(d)[:10] for d in pd.to_datetime(df['date']).dt.strftime('%Y-%m-%d')] if 'date' in df.columns else []
    lookback = int((policy.get('trigger_events') or {}).get('lookback_bars', 20))
    cols = [c for c in ('date', 'open', 'high', 'low', 'close', 'volume') if c in df.columns]
    seqs = {}
    for candidate in beh.get('candidates') or []:
        tf = str(candidate.get('Timeframe') or '')
        if tf not in rules:
            candidate.update({'Events_Status': 'NOT_MEASURED:INTRADAY_EVENTS_IN_MORNING', 'Events_JSON': '[]',
                              'Readiness': 'NOT_MEASURED', 'Readiness_Reason': 'EVENTS_INTRADAY_IN_MORNING',
                              'Readiness_Event_Date': None})
            candidate.update(event_timeline([], side=candidate.get('Thesis_Side'),
                                            candidate_id=candidate.get('Candidate_ID'),
                                            events_status='NOT_MEASURED', trigger_level=candidate.get('Trigger_Level'),
                                            session_dates=sessions))
            continue
        if tf not in seqs:
            bars = df[cols].reset_index(drop=True)
            seqs[tf] = build_sequences(bars if rules[tf] is None else resample_daily(bars, rules[tf]), tf, policy)
        seq = seqs[tf]
        side = candidate.get('Proposed_Side')
        levels = {}
        if side in {'BULL', 'BEAR'}:
            up = side == 'BULL'
            levels = {'up' if up else 'down': candidate.get('Trigger_Level'),
                      'invalidation': (candidate.get('Invalidation_Level'), 'BELOW' if up else 'ABOVE')
                      if candidate.get('Invalidation_Level') is not None else None,
                      'target': (candidate.get('Outcome_Level'), 'ABOVE' if up else 'BELOW')
                      if candidate.get('Outcome_Level') is not None else None}
        elif candidate.get('Conditional_Bull_Trigger') is not None:
            levels = {'up': candidate.get('Conditional_Bull_Trigger'), 'down': candidate.get('Conditional_Bear_Trigger')}
        origin = str(candidate.get('Candidate_ID') or '').rsplit('|', 1)[-1][:10]
        start = None
        if getattr(seq, 'frame', None) is not None and seq.status == 'EVALUATED':
            labels = [seq.label(i)[:10] for i in range(len(seq.frame))]
            start = next((i for i, d in enumerate(labels) if d >= origin), None) if origin else None
            if start is None:
                start = max(1, len(seq.frame) - lookback)
        res = detect_events(seq, levels=levels, from_index=start or 1, policy=policy)
        last = res['last_event'] or {}
        # Phase 5.3: readiness is decided here, from this thesis's own events (the single readiness owner).
        ready = event_readiness(res['events'], side=candidate.get('Thesis_Side'),
                                adoption_state=candidate.get('Adoption_State'), events_status=res['status'])
        candidate.update({'Readiness': ready['Readiness'], 'Readiness_Reason': ready['Readiness_Reason'],
                          'Readiness_Event_Date': ready['Readiness_Event_Date']})
        # B4.2 (ACK 12 Oct 2026): the event is published at the first close beyond the trigger, with its id and clocks.
        candidate.update(event_timeline(res['events'], side=candidate.get('Thesis_Side'),
                                        candidate_id=candidate.get('Candidate_ID'), events_status=res['status'],
                                        trigger_level=candidate.get('Trigger_Level'), session_dates=sessions))
        candidate.update({'Events_Status': res['status'], 'Event_Count': len(res['events']),
                          'Last_Event': last.get('event'), 'Last_Event_Date': last.get('date'),
                          'Last_Event_Level': last.get('level'), 'Last_Event_Interval': last.get('interval'),
                          'Events_JSON': json.dumps([{k: e[k] for k in ('event', 'date', 'level', 'interval')}
                                                     for e in res['events']], separators=(',', ':'))})


def _source_bar_end_at(last_bar_date):
    """The completed daily bar's close: 16:00 New York on its session date, as UTC ISO (None when unknown)."""
    try:
        from zoneinfo import ZoneInfo
        local = datetime.strptime(str(last_bar_date)[:10], '%Y-%m-%d').replace(
            hour=16, tzinfo=ZoneInfo('America/New_York'))
        return local.astimezone(timezone.utc).isoformat()
    except Exception:
        return None


def _event_clock_fields(governing_record, *, last_bar_date, read_at, data_received_at=None,
                        data_provider=None) -> dict:
    """B4.2 (R1 / N2, ACK 12 Oct 2026): the governing thesis event's id, status and clocks on the ticker row.

    policy_qualified_at is the legacy readiness (policy v0) event date and only once that policy is met. With no
    governing thesis the status says so (missing is never neutral). setup_first_detected_* are filled after the
    candidate ledger has recorded the run (_fill_first_detection).
    """
    rec = governing_record or {}
    ready = rec.get('Readiness') == 'READY_FOR_HUMAN_REVIEW'
    return {
        'thesis__event_id': rec.get('Event_ID'),
        'thesis__event_evidence': rec.get('Event_Evidence'),
        'thesis__event_status': rec.get('Event_Status') or ('NO_GOVERNING_THESIS' if not rec else 'NOT_MEASURED'),
        'thesis__entry_opportunity_id': rec.get('Entry_Opportunity_ID'),
        'thesis__trigger_close_date': rec.get('Trigger_Close_Date'),
        'thesis__trigger_age_sessions': rec.get('Trigger_Age_Sessions'),
        'thesis__event_occurred_at': rec.get('Event_Occurred_At'),
        'thesis__event_confirmed_at': rec.get('Event_Confirmed_At'),
        'thesis__event_failed_at': rec.get('Event_Failed_At'),
        'thesis__policy_qualified_at': rec.get('Readiness_Event_Date') if ready else None,
        'thesis__source_bar_end_at': _source_bar_end_at(last_bar_date),
        'thesis__discovery_read_at': read_at,
        # When the last bar landed from its provider (daily store); missing for a non-canonical cache read.
        'thesis__data_received_at': data_received_at,
        'thesis__data_provider': data_provider,
        'thesis__setup_first_detected_at': None,
        'thesis__setup_first_detected_run': None,
        'thesis__timeline_version': rec.get('Event_Timeline_Version'),
    }


def _fill_first_detection(rows, candidates) -> None:
    """After the ledger: the governing setup's first detection (bar date and run) on each ticker row, in place."""
    seen = {c.get('Candidate_ID'): c for c in candidates or [] if c.get('Candidate_ID')}
    for row in rows or []:
        c = seen.get(row.get('thesis_trigger_candidate_id')) or {}
        row['thesis__setup_first_detected_at'] = c.get('First_Seen_As_Of')
        row['thesis__setup_first_detected_run'] = c.get('First_Seen_Run')


def _spine_direction_status(side: str, info: dict, governing):
    """Direction status and unassigned reason for the ticker row, from the thesis step (not the daily primary)."""
    if side not in {'BULL', 'BEAR'}:
        return f"UNRESOLVED:{info.get('reason') or 'NO_ADOPTED_THESIS'}", info.get('reason') or 'NO_ADOPTED_THESIS'
    if governing:
        return f"{governing.get('Signal_State')}:{governing.get('Signal_Type')}", ''
    return f"ADOPTED_NO_GOVERNING_SETUP:{info.get('top_timeframe')}", ''


def _governed_thesis_geometry(thesis_side: str, reference_price, invalidation_level, governing) -> dict:
    """Thesis geometry from ONE candidate (P0-04): its invalidation and its own Outcome_Level as the target.

    With no governing setup the target stays missing (target_state NONE) - never a legacy fallback.
    """
    target = governing.get('Outcome_Level') if governing else None
    return assess_thesis_geometry(
        thesis_side=thesis_side, reference_price=reference_price,
        invalidation_price=invalidation_level, invalidation_source='BEHAVIOURAL_STRUCTURE',
        target_price=target, target_source='BEH001_OUTCOME_LEVEL' if target is not None else None,
    )


def _governed_trigger_fields(governing) -> dict:
    """The thesis trigger level is the governing candidate's own Trigger_Level (P0-04)."""
    level = governing.get('Trigger_Level') if governing else None
    try:
        level = float(level) if level is not None else None
    except (TypeError, ValueError):
        level = None
    return {'thesis_trigger_level': level,
            'thesis_trigger_source': 'BEH001_TRIGGER_LEVEL' if level is not None else None,
            'thesis_trigger_candidate_id': governing.get('Candidate_ID') if governing else None}


def _lane_drop_reason(signal: dict):
    """The lifecycle reason for a lane drop, or None when the ticker continues.

    P0-07 (Phase 1, 7 Oct 2026): when the daily chart was never read because the stored history is shorter than
    the engine's minimum, the reason says so (INSUFFICIENT_DAILY_HISTORY). NO_LIVE_SETUP / INTRADAY_ONLY_UNTESTED
    describe a chart that was read; Phase 0 found 1,221 tickers mislabelled on run 20261006_060401.
    """
    lane = signal.get("trade_lane")
    if lane not in ("NO_LIVE_SETUP", "INTRADAY_ONLY_UNTESTED"):
        return None
    if str(signal.get("beh__1d_status") or "").startswith("NOT_EVALUATED_INSUFFICIENT"):
        return "INSUFFICIENT_DAILY_HISTORY"
    return lane


def _macro_source_path(explicit: str = "") -> Path:
    """DSC-21: Discovery and the post-Discovery macro rewrite read one snapshot.

    The orchestrator passes its run-scoped macro copy; standalone runs fall
    back to the dropbox base file. Macro remains display-only (rule 6).
    """
    if explicit:
        return Path(explicit)
    return Path(__file__).resolve().parent / "dropbox" / "macro" / "macro_intelligence_latest.json"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="config/tickers.csv")
    ap.add_argument("--data_dir", default="data/daily")
    ap.add_argument("--output_dir", default="data/output")
    ap.add_argument("--log_level", default="INFO")
    ap.add_argument("--force-update", action="store_true")
    ap.add_argument("--lookback-days", type=int, default=90)
    ap.add_argument("--progress-every", type=int, default=100)
    # DISC-02: VMS scanner context — written by orchestrator Phase 0
    ap.add_argument("--scanner-context", default="",
                    help="Path to scanner_context_{run_id}.json — injects VMS scores into composite scoring")
    ap.add_argument(
        "--macro-path",
        default="",
        help="Run-scoped macro snapshot (display/advisory only); defaults to the dropbox base file",
    )
    ap.add_argument(
        "--run-id",
        default="",
        help="Governed pipeline run identity supplied by the orchestrator",
    )

    args = ap.parse_args()
    if args.run_id and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", args.run_id):
        ap.error("--run-id must contain only letters, numbers, underscore or hyphen")
    ts = args.run_id or datetime.now().strftime("%Y%m%d_%H%M%S")
    os.environ["AVSHUNTER_RUN_ID"] = ts
    logger = setup_logger(args.log_level)

    cfg = UltimateConfig()

    # === MACRO ADVISORY INGESTION ===
    # Reads macro context for display/lineage. Production tier, compression and
    # volume thresholds are invariant to the file's presence or contents.
    try:
        from regime_threshold_injector import apply_regime_to_config
        macro_path = _macro_source_path(args.macro_path)
        cfg = apply_regime_to_config(cfg, macro_path)

        # ENHANCEMENT 3: Load sector signals from macro JSON (2026-04-16)
        # Reads extras.sectors dict and builds {ETF_ticker: signal_string} map.
        # Stored on cfg so every process_ticker() call can reference it without
        # re-reading the file. Falls back to empty dict silently if missing.
        try:
            import json as _json
            with open(macro_path, encoding='utf-8') as _mf:
                _macro_raw = _json.load(_mf)
            cfg.macro_quant_packet = build_macro_quant_packet(_macro_raw, macro_path)
            _extras = (_macro_raw.get('extras') or {})
            # Handle nested extras structure (macro module v2.7 wraps twice)
            while 'extras' in _extras and isinstance(_extras.get('extras'), dict):
                _extras = _extras['extras']
            _sectors_raw = _extras.get('sectors', {})
            cfg.macro_sector_signals = {
                etf: info.get('signal', 'NEUTRAL')
                for etf, info in _sectors_raw.items()
                if isinstance(info, dict)
            }
            logger.info(f"📊 Macro sector signals loaded: {len(cfg.macro_sector_signals)} ETFs")
        except Exception as _se:
            cfg.macro_sector_signals = {}
            cfg.macro_quant_packet = missing_macro_quant_packet(macro_path)
            logger.debug(f"Macro sector signals not loaded: {_se}")

    except Exception as e:
        logger.warning(f"⚠️  Regime injection failed — running with default thresholds: {e}")
        cfg.active_regime = "TRANSITIONAL"
        cfg.active_regime_label = "DEFAULT (injection error)"
        cfg.macro_sector_signals = {}
        cfg.macro_quant_packet = missing_macro_quant_packet(_macro_source_path(args.macro_path))

    # DISC-02: Load VMS scanner context (written by orchestrator Phase 0).
    # Fields injected per ticker: vms_score, vms_decision, iv_rank, vol_spread.
    # cfg.vms_context is a dict keyed by ticker; scan_ticker_ultimate reads it.
    cfg.vms_context = {}
    if args.scanner_context:
        try:
            import json as _jvms
            _vms_path = Path(args.scanner_context)
            if _vms_path.exists():
                _vms_raw = _jvms.loads(_vms_path.read_text(encoding='utf-8'))
                cfg.vms_context = _vms_raw.get('tickers', {})
                for _ticker, _ctx in list(cfg.vms_context.items()):
                    if isinstance(_ctx, dict):
                        _ctx.setdefault('scanner_source', _vms_raw.get('scanner_source', 'UNIVERSE_SCANNER'))
                        _ctx.setdefault('scanner_run_id', _vms_raw.get('scanner_run_id', ''))
                        _ctx.setdefault('scanner_timestamp_utc', _vms_raw.get('scanner_timestamp_utc', ''))
                        _ctx.setdefault('scanner_age_hrs', _vms_raw.get('scanner_age_hrs', ''))
                        _ctx.setdefault('scanner_stale', _vms_raw.get('scanner_stale', ''))
                        _ctx.setdefault('scanner_score', _ctx.get('vms_score', 0))
                        _ctx.setdefault('scanner_signal_type', _ctx.get('vms_decision', 'UNKNOWN'))
                        _ctx.setdefault('scanner_decision', _ctx.get('vms_decision', 'UNKNOWN'))
                        _ctx.setdefault('scanner_data_quality', 'CONFIRMED')
                logger.info(f"📡 VMS context loaded: {len(cfg.vms_context)} tickers from {_vms_path.name}")
            else:
                logger.warning(f"⚠️  VMS context path not found: {_vms_path}")
        except Exception as _ve:
            logger.warning(f"⚠️  VMS context load failed: {_ve}")

    # Advisory macro diagnostic; it does not activate a different tier floor.
    active_regime = getattr(cfg, 'active_regime', 'UNKNOWN')
    active_regime_label = getattr(cfg, 'active_regime_label', active_regime)
    risk_off_floor = getattr(cfg, 'risk_off_composite_floor', 72.0)
    logger.info(f"📊 Active Regime       : {active_regime} ({active_regime_label})")
    logger.info(f"   Core macro authority: ADVISORY_ONLY; tier floors unchanged")
    logger.info("")

    universe_path = Path(args.universe)
    data_dir = Path(args.data_dir)
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    from contracts.required_research_monitor import required_tickers, disclosure as monitoring_disclosure, write_coverage
    tickers = list(dict.fromkeys([*load_universe(universe_path), *sorted(required_tickers())]))
    _build_universe_sector_lookup(universe_path)
    logger.info(f"Universe sector lookup: {len(_universe_sector_lookup)} tickers with sector data")

    POLYGON_API_KEY = (
        os.environ.get("POLYGON_API_KEY") or
        os.environ.get("MARKETDATA_API_KEY") or
        ""
    )
    if not POLYGON_API_KEY:
        logger.warning("⚠️  POLYGON_API_KEY not set in environment — Polygon fetch disabled")

    polygon_fetcher: Optional[PolygonDataFetcher] = None
    if POLYGON_API_KEY:
        try:
            polygon_fetcher = PolygonDataFetcher(api_key=POLYGON_API_KEY)
            logger.info("✅ Polygon API initialized (UNLIMITED)")
        except Exception as e:
            logger.warning(f"⚠️  Polygon API unavailable: {e}")

    wyckoff_engine = WyckoffEngine(min_bars=20)

    # BEH-001: stored completed intraday bars (read-only, no provider call).
    # Any failure here means "no intraday", never a failed run (ACK, 1 Oct).
    try:
        from canonical_data.intraday_bars import CompletedIntradayIndex
        cfg.beh001_intraday_index = CompletedIntradayIndex.from_registry(
            Path(__file__).resolve().parent / "data" / "canonical" / "control_plane.sqlite"
        )
        logger.info("BEH-001 intraday index loaded (completed regular-session 5-minute bars)")
    except Exception as _intraday_error:
        cfg.beh001_intraday_index = None
        logger.warning("BEH-001 intraday index unavailable; daily timeframe only: %s", _intraday_error)

    logger.info("=" * 80)
    logger.info("AVSHUNTER DISCOVERY ULTIMATE v1.0")
    logger.info("=" * 80)
    logger.info(f"Universe: {len(tickers)} tickers")
    logger.info("")
    logger.info("ENHANCED SYSTEM:")
    logger.info(f"  🎯 TIER 0 (EARLY): Looser thresholds for early detection")
    logger.info(f"  🚨 TIER 1: High-quality confirmed setups")
    logger.info(f"  📊 TIER 2: Strong candidates (observe)")
    logger.info(f"  👀 TIER 3: Watch list")
    logger.info(f"  🔧 Crabel/Precor: ENABLED")
    logger.info("-" * 80)

    all_signals = []
    behavioural_candidates = []
    beh001_read_tickers: set = set()
    beh001_last_bar: dict = {}
    discovery_outcomes = []
    tickers_with_data = 0
    
    tier_counts = {0: 0, 1: 0, 2: 0, 3: 0}

    for i, t in enumerate(tickers, 1):
        df = load_bars(data_dir, t, polygon_fetcher, args.force_update, args.lookback_days)
        if df is None or df.empty:
            discovery_outcomes.append({
                "ticker": str(t).strip().upper(),
                "outcome": "DROP",
                "lifecycle_state": "DROPPED_TERMINAL_DATA",
                "reason_code": "NO_PRICE_DATA",
                "next_stage": "",
                "horizon_bucket": "",
                "tier": "",
            })
            continue
        
        tickers_with_data += 1
        try:
            beh001_last_bar[str(t).strip().upper()] = str(pd.to_datetime(df["date"]).max().date())
        except Exception:
            pass  # unknown last bar: the ledger then never infers "not trading" for it

        signal, scan_outcome = _scan_with_lifecycle(t, df, cfg, wyckoff_engine)
        if scan_outcome is not None:
            # Eligibility drop, no live setup, or a per-ticker scan error (DSC-15 / DSC-20).
            _read_candidates = scan_outcome.pop("_beh001_candidates", None)
            discovery_outcomes.append(scan_outcome)
            logger.debug("%s: %s", scan_outcome["reason_code"], t)
            # Behaviour is still read and published (no upstream option filter).
            if _read_candidates is not None:
                for _c in _read_candidates:
                    _c["Discovery_Outcome"], _c["Discovery_Reason"] = "DROP", scan_outcome["reason_code"]
                    _c["Discovery_Tier"] = scan_outcome.get("tier", "")
                behavioural_candidates.extend(_read_candidates)
                beh001_read_tickers.add(str(t).strip().upper())
            else:
                behavioural_candidates.extend(
                    _beh001_candidates_for_drop(t, df, cfg, scan_outcome, read=beh001_read_tickers))
        _ticker_candidates = signal.pop('_beh001_candidates', []) if signal else []
        if signal:
            beh001_read_tickers.add(str(t).strip().upper())
            for _c in _ticker_candidates:
                _c["Discovery_Tier"] = signal.get("tier", "")

        if signal:
            # FIX 3: Stamp horizon_bucket and discovery_basis using three-horizon router
            # Output-trust item 11 (ACK D11-3): the label is the setup's evidence hold (never a drop); the legacy tier
            # router runs only on the rollback path.
            if tier_policy()["tier_source"] == "legacy_composite":
                _horizon = assign_discovery_horizon(signal)
            else:
                _hz = discovery_horizon(signal)
                _horizon = _hz["horizon_bucket"]
                signal["horizon_hold_sessions"] = _hz["horizon_hold_sessions"]
                signal["horizon_basis"] = _hz["horizon_basis"]
            if _horizon is None:
                # Genuine no-signal at any horizon — only legitimate discard
                logger.debug("NO_SIGNAL_AT_ANY_HORIZON: %s", t)
                for _c in _ticker_candidates:
                    _c["Discovery_Outcome"], _c["Discovery_Reason"] = "DROP", "NO_SIGNAL_AT_ANY_HORIZON"
                behavioural_candidates.extend(_ticker_candidates)
                discovery_outcomes.append({
                    "ticker": str(t).strip().upper(),
                    "outcome": "DROP",
                    "lifecycle_state": "DROPPED_STAGE",
                    "reason_code": "NO_SIGNAL_AT_ANY_HORIZON",
                    "next_stage": "",
                    "horizon_bucket": "",
                    "tier": signal.get("tier", ""),
                })
            else:
                signal["horizon_bucket"] = _horizon
                if tier_policy()["tier_source"] == "legacy_composite":
                    signal["discovery_basis"] = (
                        "CURRENT_PHASE_ALIGNMENT" if _horizon == "1_5d"
                        else "STRUCTURAL_SETUP_BUILDING" if _horizon == "6_10d"
                        else "REGIME_TRANSITION_SIGNAL"
                    )
                    if _horizon in ("6_10d", "11_20d"):
                        signal.setdefault("opportunity_label", "WATCH_FOR_REGIME_FLIP")
                else:
                    signal["discovery_basis"] = f"THESIS_{signal.get('tier_label')}"
                all_signals.append(signal)
                for _c in _ticker_candidates:
                    _c["Discovery_Outcome"], _c["Discovery_Reason"] = "SURVIVE", "DISCOVERY_SURVIVOR"
                behavioural_candidates.extend(_ticker_candidates)
                discovery_outcomes.append({
                    "ticker": str(t).strip().upper(),
                    "outcome": "SURVIVE",
                    "lifecycle_state": "ACTIVE_CORE",
                    "reason_code": "DISCOVERY_SURVIVOR",
                    "next_stage": "PACKAGES",
                    "horizon_bucket": _horizon,
                    "tier": signal.get("tier", ""),
                })
            # tier is an integer (0, 1, 2, 3)
            tier = signal['tier']
            if tier in tier_counts:
                tier_counts[tier] += 1

        if args.progress_every and i % int(args.progress_every) == 0:
            logger.info(
                f"Progress {i}/{len(tickers)} | data={tickers_with_data} | "
                f"T0={tier_counts[0]} | T1={tier_counts[1]} | T2={tier_counts[2]} | "
                f"total={len(all_signals)}"
            )

    out_candidates = out_dir / f"discovery_candidates_ultimate_{ts}.csv"
    out_early = out_dir / f"early_positions_ultimate_{ts}.csv"
    out_watchlist = out_dir / f"final_watchlist_ultimate_{ts}.csv"
    out_summary = out_dir / f"discovery_summary_ultimate_{ts}.json"
    out_lifecycle = out_dir / f"discovery_lifecycle_{ts}.csv"
    out_behaviour = out_dir / f"behavioural_candidates_{ts}.csv"

    # C-03 core / RQ-2: life cycle across runs (append-only; never fails the run).
    _ledger_path = Path(__file__).resolve().parent / _beh001_runtime()[0]["ledger"]["path"]
    beh001_ledger_status = _beh001_record_ledger(behavioural_candidates, beh001_read_tickers, ts, _ledger_path,
                                                  last_bar=beh001_last_bar)
    _fill_first_detection(all_signals, behavioural_candidates)
    opportunity_cohort_status = _write_opportunity_cohort(_ledger_path, out_dir / f"opportunity_cohort_{ts}.csv")
    logger.info("R3 opportunity cohort: %s", opportunity_cohort_status)

    # BEH-001 design §7: one row per candidate (all timeframes and scopes).
    pd.DataFrame(behavioural_candidates).to_csv(out_behaviour, index=False)

    # CDS-3: exact stage reconciliation.  This is additive output only; current
    # signal selection remains unchanged until governed gating is promoted.
    pd.DataFrame(discovery_outcomes).to_csv(out_lifecycle, index=False)
    _outcome_counts = {
        name: sum(1 for row in discovery_outcomes if row["outcome"] == name)
        for name in ("SURVIVE", "DROP", "ERROR")
    }
    if len(discovery_outcomes) != len(tickers):
        raise RuntimeError(
            "CDS-3 Discovery reconciliation failed: "
            f"input={len(tickers)} outcomes={len(discovery_outcomes)}"
        )

    # AG-06: Load activist signals and enrich candidates (advisory display only)
    activist_signals = _load_activist_signals()
    if activist_signals:
        logger.info("SEC activist signals loaded: %d universe matches", len(activist_signals))
    else:
        logger.info("SEC activist signals: no signal file or no matches (pipeline continues normally)")

    # Coverage also records required tickers when no valid research row exists.
    if not all_signals:
        write_coverage(out_dir, [], stage="DISCOVERY")
    # Save all candidates
    if all_signals:
        df_all = pd.DataFrame(all_signals)
        # Enrich with activist signal columns (display only — no verdict change)
        df_all = _enrich_with_activist_signals(df_all, activist_signals, logger)
        # Enhancement 3: Sort by tier then lift_proxy_score (not raw composite)
        # This ensures within each tier, the highest-lift setups surface first.
        # Output-trust item 11 (ACK D11-1): thesis tier, then the setup's within-hold rate, lane hit rate, ticker.
        if tier_policy()["tier_source"] == "legacy_composite":
            sort_col = 'lift_proxy_score' if 'lift_proxy_score' in df_all.columns else 'composite_score'
            df_all = df_all.sort_values(['tier', sort_col], ascending=[True, False])
        else:
            df_all = discovery_order(df_all)
        _monitor_rows = [dict(r, **monitoring_disclosure(r)) for r in df_all.to_dict("records")]
        df_all = pd.DataFrame(_monitor_rows)
        write_coverage(out_dir, _monitor_rows, stage="DISCOVERY")
        df_all.to_csv(out_candidates, index=False)
        
        # Early positions only
        df_early = df_all[df_all['tier'] == 0]
        if not df_early.empty:
            df_early.to_csv(out_early, index=False)
        
        # Final watchlist (Tier 0 + Tier 1)
        df_watchlist = df_all[df_all['tier'].isin([0, 1]) | df_all['required_monitoring'].eq(True)]
        if not df_watchlist.empty:
            df_watchlist.to_csv(out_watchlist, index=False)
    
    # Summary
    stale_ticker_count = sum(
        1 for s in all_signals if s.get("data_source") == "STALE_CACHE"
    )
    out_summary.write_text(
        json.dumps({
            "timestamp": ts,
            "version": "ULTIMATE v1.0 (v15 + Early Detection + Crabel/Precor)",
            "universe_size": len(tickers),
            "tickers_scanned": tickers_with_data,
            "total_candidates": len(all_signals),
            "tier_0_early": tier_counts[0],
            "tier_1_confirmed": tier_counts[1],
            "tier_2_observe": tier_counts[2],
            "tier_3_watch": tier_counts[3],  # RISK_OFF: boosted-sub-T2 accumulation setups
            # Output-trust item 11: under thesis_v1 tier 0 = thesis GO (the quality gate reads thesis_go).
            "tier_source": tier_policy()["tier_source"],
            "thesis_go": tier_counts[0] if tier_policy()["tier_source"] != "legacy_composite" else None,
            "candidate_ratio": round(len(all_signals) / len(tickers) * 100, 1) if tickers else 0,
            "early_ratio": round(tier_counts[0] / len(tickers) * 100, 1) if tickers else 0,
            "stale_ticker_count": stale_ticker_count,  # tickers that used STALE_CACHE fallback
            "lifecycle_reconciled": len(discovery_outcomes) == len(tickers),
            "lifecycle_survivors": _outcome_counts["SURVIVE"],
            "lifecycle_drops": _outcome_counts["DROP"],
            "lifecycle_errors": _outcome_counts["ERROR"],
        }, indent=2),
        encoding="utf-8",
    )

    
    # Run manifest (for Intelligence Lab / QA)
    out_manifest = out_dir / f"run_manifest_ultimate_{ts}.json"
    manifest = {
        "run_id": ts,
        "producer": "avshunter_discovery_ULTIMATE.py",
        "produced_at_local": ts,
        "active_regime": getattr(cfg, "active_regime", None),
        "active_regime_label": getattr(cfg, "active_regime_label", None),
        "outputs": {
            "candidates_csv": str(out_candidates.name) if out_candidates.exists() else None,
            "early_csv": str(out_early.name) if out_early.exists() else None,
            "watchlist_csv": str(out_watchlist.name) if out_watchlist.exists() else None,
            "summary_json": str(out_summary.name) if out_summary.exists() else None,
            "lifecycle_csv": str(out_lifecycle.name) if out_lifecycle.exists() else None,
            "behavioural_candidates_csv": str(out_behaviour.name) if out_behaviour.exists() else None,
        },
        "opportunity_cohort": {"status": opportunity_cohort_status,
                               "file": f"opportunity_cohort_{ts}.csv"},
        "behavioural_candidate_ledger": {"status": beh001_ledger_status,
                                         "tickers_read": len(beh001_read_tickers),
                                         "candidates": len(behavioural_candidates)},
        "counts": {
            "universe_size": len(tickers),
            "tickers_scanned": tickers_with_data,
            "total_candidates": len(all_signals),
            "tier_0": tier_counts[0],
            "tier_1": tier_counts[1],
            "tier_2": tier_counts[2],
            "tier_3": tier_counts[3],
            "lifecycle_survivors": _outcome_counts["SURVIVE"],
            "lifecycle_drops": _outcome_counts["DROP"],
            "lifecycle_errors": _outcome_counts["ERROR"],
        },
    }
    try:
        out_manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    except Exception as e:
        logger.warning(f"⚠️ Could not write run manifest: {e}")

    logger.info("=" * 80)
    logger.info("SCAN COMPLETE")
    logger.info("=" * 80)
    logger.info(f"🎯 TIER 0 (EARLY): {tier_counts[0]} ({tier_counts[0]/len(tickers)*100:.1f}%)")
    logger.info(f"🚨 TIER 1 (CONFIRMED): {tier_counts[1]} ({tier_counts[1]/len(tickers)*100:.1f}%)")
    logger.info(f"📊 TIER 2 (OBSERVE): {tier_counts[2]} ({tier_counts[2]/len(tickers)*100:.1f}%)")
    logger.info(f"👀 TIER 3 (WATCH): {tier_counts[3]} ({tier_counts[3]/len(tickers)*100:.1f}%) — boosted-sub-T2 accumulation setups")
    logger.info(f"📈 TOTAL CANDIDATES: {len(all_signals)} ({len(all_signals)/len(tickers)*100:.1f}%)")
    logger.info("")
    logger.info("Output Files:")
    logger.info(f"  {out_candidates.name}")
    logger.info(f"  {out_lifecycle.name}")
    logger.info(f"  {out_early.name}")
    logger.info(f"  {out_watchlist.name}")
    logger.info("")


if __name__ == "__main__":
    main()
