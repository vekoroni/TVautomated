"""S1.2 (merged macro design, ACK Q3 27 Nov 2026).

Business rule: approving an authored narrative does not invalidate its calls, and editing one call
does not invalidate the others. Changing a call's content under the same call_id is still refused (it
needs a new call_id). Approval is recorded separately, keyed by the authored input's content hash.
"""
from copy import deepcopy
import json
from pathlib import Path

import pandas as pd
import pytest

from macro_board.cycle_io import digest, read_records
from macro_board.operating_cycle import load_policy, run_cycle


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    import socket

    def forbidden(*args, **kwargs):
        raise AssertionError("No network/provider calls")

    monkeypatch.setattr(socket.socket, "connect", forbidden)


def _rule(level=4.47):
    return {"series": "HY_OAS", "unit": "percent", "source": "saved_FRED",
            "window_start_utc": "2026-11-26T12:00:00Z", "window_end_utc": "2026-12-18T21:00:00Z",
            "sampling": "AT_DEADLINE", "vintage": "AS_READ", "operator": "GE", "level": level}


def _author(calls):
    return {"input_contract_version": "macro_research_input_v2", "authority": "ADVISORY_ONLY",
            "author": "TEST_FIXTURE", "as_of_utc": "2026-11-26T12:00:00Z", "authored_at_utc": "2026-11-26T12:00:00Z",
            "evidence_cutoff_utc": "2026-11-25T21:00:00Z", "approval": {"state": "RESEARCH_DRAFT"},
            "event_forecasts": calls, "market_scenarios": {"partition": "NOT_ASSERTED"}, "etf_book": []}


def _approved(a):
    a = deepcopy(a)
    content = deepcopy(a); content.pop("approval")
    a["approval"] = {"state": "ACK_APPROVED_ADVISORY", "approved_by": "ACK",
                     "approved_at_utc": "2026-11-26T12:30:00Z", "content_sha256": digest(content)}
    return a


def _run(tmp_path, author, built_at):
    prices = pd.DataFrame({"SPY": [100.0, 101.0]}, index=pd.to_datetime(["2026-11-24", "2026-11-25"]))
    cfg = json.loads((Path(__file__).parents[1] / "macro_board/config/macro_board_config_v1.json").read_bytes())
    payload = {"as_of_session": "2026-11-25", "built_at_utc": built_at, "conditions": {}, "etfs": {}}
    return run_cycle(payload, opens=prices, closes=prices, fred=pd.DataFrame(index=prices.index), raw={},
                     board_config=cfg, output_dir=tmp_path, policy=load_policy(), author=author)


def test_approving_the_authored_input_does_not_invalidate_its_calls(tmp_path):
    draft = _author([{"call_id": "f1", "probability": 0.5, "resolution": _rule()}])
    _run(tmp_path, draft, "2026-11-26T13:00:00Z")
    _run(tmp_path, _approved(draft), "2026-11-26T14:00:00Z")
    calls = read_records(tmp_path / "authored_calls.jsonl")
    assert [c["call_id"] for c in calls] == ["f1"]
    approvals = read_records(tmp_path / "authored_approvals.jsonl")
    assert [a["approval_state"] for a in approvals] == ["RESEARCH_DRAFT", "ACK_APPROVED_ADVISORY"]
    latest_scores = read_records(tmp_path / "daily_scores.jsonl")
    assert latest_scores[-1]["approval_state"] == "ACK_APPROVED_ADVISORY"


def test_adding_a_call_does_not_invalidate_the_unchanged_ones(tmp_path):
    first = {"call_id": "f1", "probability": 0.5, "resolution": _rule()}
    _run(tmp_path, _author([first]), "2026-11-26T13:00:00Z")
    _run(tmp_path, _author([first, {"call_id": "f2", "probability": 0.4, "resolution": _rule(4.6)}]),
         "2026-11-26T14:00:00Z")
    assert [c["call_id"] for c in read_records(tmp_path / "authored_calls.jsonl")] == ["f1", "f2"]


def test_changing_a_calls_content_under_the_same_id_is_refused(tmp_path):
    _run(tmp_path, _author([{"call_id": "f1", "probability": 0.5, "resolution": _rule()}]), "2026-11-26T13:00:00Z")
    with pytest.raises(ValueError, match="new call_id"):
        _run(tmp_path, _author([{"call_id": "f1", "probability": 0.5, "resolution": _rule(4.6)}]),
             "2026-11-26T14:00:00Z")
