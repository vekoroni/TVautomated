"""Skew is a cost to the buyer, never a direction point (IV fixes F6 and F7, ACK approved 28 Nov 2026, D3).

Business rules:
- We are a long call / long put book. A steep put skew means the put we buy is expensive; it does not confirm a put,
  and it does not mark a call down. Skew stays on the card as a cost reading and adds no points to OIS (F7).
- The skew labels and the volatility stand-down use thresholds from versioned configuration, values unchanged (F6).

Characterisation before F7 (28 Nov 2026, the same case with only the skew changed): PUT 23 / 18 / 16 and
CALL 3 / 8 / 11 for STEEP_PUT_SKEW / FLAT_SKEW / CALL_SKEWED.
"""
from __future__ import annotations

import inspect
import json
from pathlib import Path

from scripts import avshunter_options_intelligence as oi

ROOT = Path(__file__).resolve().parents[1]


class _D(dict):
    def __missing__(self, key):
        return None


def _ois(direction: str, label: str, rr: float) -> tuple[float, list[str]]:
    ctx = _D({"ticker": "X", "direction": direction, "spot": 100.0, "entry": 100.0, "structural_target": 90.0, "stop": 105.0,
              "atr": 2.0, "hold_days": 10, "phase": "C", "win_prob": 55.0, "intent": "SELL_SETUP", "trend": "DOWN", "regime": "NEUTRAL"})
    score, pos, neg = oi.compute_ois(ctx, _D({"skew_label": label, "risk_reversal": rr}), _D(), None, _D(), "NEUTRAL", _D())
    return score, [line for line in pos + neg if "kew" in line]


def test_skew_never_adds_direction_points_to_a_call_or_a_put():
    for direction in ("CALL", "PUT"):
        scores = {label: _ois(direction, label, rr)[0] for label, rr in (("STEEP_PUT_SKEW", 20.0), ("FLAT_SKEW", 0.0), ("CALL_SKEWED", -3.0))}
        assert len(set(scores.values())) == 1, (direction, scores)


def test_skew_reasons_no_longer_read_skew_as_confirmation_or_contradiction():
    for direction in ("CALL", "PUT"):
        for label, rr in (("STEEP_PUT_SKEW", 20.0), ("CALL_SKEWED", -3.0)):
            lines = _ois(direction, label, rr)[1]
            assert not any("confirms" in l or "contradicts" in l or "crash fear" in l or "bullish demand" in l for l in lines)


def test_skew_thresholds_come_from_versioned_config_with_unchanged_values():
    config = json.loads((ROOT / "config" / "governed_constants_v1.json").read_text(encoding="utf-8-sig"))
    labels = config["iv_skew_labels"]
    assert (labels["steep_put_vol_pts"], labels["normal_put_vol_pts"], labels["call_skewed_vol_pts"]) == (5.0, 2.0, -2.0)
    assert (oi.SKEW_STEEP_PUT_THRESHOLD, oi.SKEW_NORMAL_PUT_THRESHOLD, oi.SKEW_CALL_SKEWED_THRESHOLD) == (5.0, 2.0, -2.0)
    stand = config["vol_stand_down"]
    assert (stand["ivp_252_above"], stand["iv_vs_hv_above"]) == (0.85, 1.20)
    assert (oi.VOL_STAND_DOWN_IVP_252, oi.VOL_STAND_DOWN_IV_VS_HV) == (0.85, 1.20)
    source = inspect.getsource(oi.compute_iv_skew) + inspect.getsource(oi.compute_ois)
    assert "rr > 2.0" not in source and "ivp_252 > 0.85" not in source and "iv_vs_hv > 1.20" not in source


def test_the_skew_labels_are_unchanged_for_the_card():
    # Same thresholds, same labels: the card's cost reading does not move.
    assert oi.SKEW_STEEP_PUT_THRESHOLD == 5.0 and oi.SKEW_CALL_SKEWED_THRESHOLD == -2.0
