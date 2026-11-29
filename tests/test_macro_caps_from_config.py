"""S1.9 (merged macro design, ACK 27 Nov 2026).

Business rule: spending and prompt-size caps are configuration. The code checks only that a configured
cap is a positive whole number; it does not override an approved cap with its own literal. Invalid
configuration still fails closed.
"""
import json
import sqlite3
from pathlib import Path

import pytest

from contracts import macro_build_budget as budget
from contracts import macro_prompt_policy as prompt_policy

ROOT = Path(__file__).resolve().parents[1]


def _projection(tmp_path, monkeypatch, **overrides):
    base = json.loads((ROOT / "config/macro_prompt_projection_v2.json").read_text(encoding="utf-8"))
    base.update(overrides)
    (tmp_path / "config").mkdir(exist_ok=True)
    (tmp_path / "config/macro_prompt_projection_v2.json").write_text(json.dumps(base), encoding="utf-8")
    monkeypatch.setattr(prompt_policy, "ROOT", tmp_path)
    return prompt_policy.policy()


def test_the_request_size_limit_has_one_owner_the_api_cost_config():
    # ACK Q9 (27 Nov 2026): 750,000 bytes standing; a dated one-off grant (900,000 on 26 Nov) applies on its day only.
    assert "max_synthesis_request_bytes" not in json.loads((ROOT / "config/macro_prompt_projection_v2.json").read_text(encoding="utf-8"))
    request = {"current": "x"}
    assert prompt_policy.enforce_request_budget(request, "2026-11-27")["max_request_bytes"] == 750000
    assert prompt_policy.enforce_request_budget(request, "2026-11-26")["max_request_bytes"] == 900000


def test_lookback_and_receipt_limits_come_from_config(tmp_path, monkeypatch):
    p = _projection(tmp_path, monkeypatch, completed_session_lookback=7, max_inline_omission_paths=12)
    assert p["completed_session_lookback"] == 7 and p["max_inline_omission_paths"] == 12


@pytest.mark.parametrize("field,value", [("completed_session_lookback", 0), ("completed_session_lookback", 2.5),
                                         ("max_inline_omission_paths", True), ("max_inline_omission_paths", -1)])
def test_invalid_prompt_caps_still_fail_closed(tmp_path, monkeypatch, field, value):
    with pytest.raises(ValueError):
        _projection(tmp_path, monkeypatch, **{field: value})


def _schedule(tmp_path, cap):
    src = json.loads((ROOT / "config/macro_build_schedule_v1.json").read_text(encoding="utf-8"))
    src["max_full_builds_per_et_day"] = cap
    (tmp_path / "config").mkdir(exist_ok=True)
    (tmp_path / "config/macro_build_schedule_v1.json").write_text(json.dumps(src), encoding="utf-8")
    return budget._policy(tmp_path)


def test_daily_full_build_cap_comes_from_config(tmp_path):
    assert _schedule(tmp_path, 5)["max_full_builds_per_et_day"] == 5


@pytest.mark.parametrize("cap", [0, -1, 2.5, True])
def test_invalid_daily_cap_fails_closed(tmp_path, cap):
    with pytest.raises(ValueError):
        _schedule(tmp_path, cap)


def _db_with(reasons):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE attempts (id TEXT, day TEXT, reason TEXT)")
    db.execute("CREATE TABLE stages (id TEXT, stage TEXT)")
    for i, r in enumerate(reasons):
        db.execute("INSERT INTO attempts VALUES (?,?,?)", (str(i), "2026-11-27", r))
        db.execute("INSERT INTO stages VALUES (?,?)", (str(i), "FULL"))
    return db


def test_one_slot_stays_reserved_for_the_post_close_record_at_the_configured_cap(monkeypatch):
    monkeypatch.setattr(budget, "CHARGED", "a.id IN (SELECT id FROM stages)")
    policy = {"max_full_builds_per_et_day": 5, "max_intraday_builds": 9}
    budget._check(_db_with(["PRE_OPEN", "MATERIAL_CHANGE", "OPEN_CHECK"]), "2026-11-27", "MATERIAL_CHANGE", policy)
    with pytest.raises(ValueError, match="DAILY_FULL_BUILD_LIMIT_REACHED"):
        budget._check(_db_with(["PRE_OPEN", "MATERIAL_CHANGE", "OPEN_CHECK", "MATERIAL_CHANGE"]), "2026-11-27",
                      "MATERIAL_CHANGE", policy)
    budget._check(_db_with(["PRE_OPEN", "MATERIAL_CHANGE", "OPEN_CHECK", "MATERIAL_CHANGE"]), "2026-11-27",
                  "POST_CLOSE", policy)
    with pytest.raises(ValueError, match="DAILY_FULL_BUILD_LIMIT_REACHED"):
        budget._check(_db_with(["PRE_OPEN"] * 4 + ["POST_CLOSE"]), "2026-11-27", "POST_CLOSE", policy)


def test_the_shipped_cap_and_reserve_behaviour_are_unchanged(monkeypatch):
    monkeypatch.setattr(budget, "CHARGED", "a.id IN (SELECT id FROM stages)")
    policy = {"max_full_builds_per_et_day": 4, "max_intraday_builds": 9}
    with pytest.raises(ValueError, match="DAILY_FULL_BUILD_LIMIT_REACHED"):
        budget._check(_db_with(["PRE_OPEN", "MATERIAL_CHANGE", "OPEN_CHECK"]), "2026-11-27", "MATERIAL_CHANGE", policy)
    budget._check(_db_with(["PRE_OPEN", "MATERIAL_CHANGE", "OPEN_CHECK"]), "2026-11-27", "POST_CLOSE", policy)
