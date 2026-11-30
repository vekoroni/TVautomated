import math
import pytest
from contracts.research_score_handoff import score_handoff
from eod_candidate_engine import classify_tier, _monetisation_fit


def test_research_77_is_not_suppressed_by_legacy_6():
    row = {"options_score": 6, "options_research_score": 77,
           "composite": 60, "sb_conv_score": 3}
    assert score_handoff(row)["ranking_score_eod_50"] == 38.5
    assert classify_tier(row) == "A"
    assert classify_tier({k: v for k, v in row.items() if k != "options_research_score"}) == "WATCH"
    assert _monetisation_fit(row, "C", {}, {})["monetisation_fit_score"] == 15.4
    assert row["options_score"] == 6  # lineage retained, not overwritten


@pytest.mark.parametrize("raw", [0, "0", 20])
def test_low_research_score_cannot_fall_back_to_high_legacy(raw):
    row = {"options_score": 99, "options_research_score": raw, "composite": 80}
    assert score_handoff(row)["ranking_score_source"] == "OPTIONS_RESEARCH"
    assert classify_tier(row) == "WATCH"


@pytest.mark.parametrize("raw", [-1, 101, math.inf, "bad"])
def test_invalid_research_is_not_promoted_by_legacy(raw):
    score = score_handoff({"options_score": 99, "options_research_score": raw})
    assert score["ranking_score_source"] == "INVALID_OPTIONS_RESEARCH"
    assert score["ranking_score_eod_50"] == 0


def test_hard_veto_survives_high_research_score():
    row = {"options_score": 6, "options_research_score": 99, "composite": 80,
           "sb_conv_score": 3, "final_route": "OPTIONS_BLOCKED",
           "hard_vetoes": "NO_OPTIONS_CHAIN"}
    assert classify_tier(row) == "WATCH"


def test_capr_handoff_keeps_contract_repair_and_original_scores(tmp_path):
    import pandas as pd
    from test_eod_options_research_handoff import _row
    from eod_candidate_engine import build_candidate_manifest
    row = _row("CAPR", route="OPTIONS_GO_REVIEW")
    row.update(options_score=6, options_research_score=77, contract_delta=0.72)
    source, output = tmp_path / "execution_v3_5_TEST.csv", tmp_path / "morning_candidates_TEST.csv"
    pd.DataFrame([row]).to_csv(source, index=False)
    out = build_candidate_manifest(eil_path=source, output_path=output, run_id="TEST", max_candidates=0)
    result = out.iloc[0]
    assert result["ranking_score_source"] == "OPTIONS_RESEARCH"
    assert result["ranking_score_eod_50"] == 38.5
    assert result["options_score"] == 6
    assert result["options_research_score"] == 77
    assert result["structural_tier"] != "WATCH"
    assert bool(result["contract_repair_required"])
    assert "DELTA_REPAIR_NEEDED" in result["contract_repair_reason"]
    assert result["eod_candidate_permission"] == "CONTRACT_REPAIR_REQUIRED"
