"""Saved-input display only: no providers, no permission upgrades, no request pricing."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import socket
import sys

import pytest
from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from domain.lab_convexity import build_watchlist
from domain.option_valuation import option_value, return_on_premium
from contracts.lab_review_projection import publish_review_projection, register_review_routes, ReviewIntegrityError
from contracts.lab_convexity_watchlist import read_convexity


def candidate(**changes):
    row = dict(ticker="AAA", direction="CALL", contract_symbol="AAA270115C00100000",
        anticipated_contract_symbol="AAA270115C00100000", expiry="2027-01-15",
        anticipated_valued_at_utc="2026-10-20T14:00:00Z", selected_quote_timestamp_utc="2026-10-20T14:00:00Z",
        contract_bid=4.8, contract_ask=5.0, contract_iv=0.4, contract_oi=1000, contract_volume=0,
        dte=87, contract_dte=61,
        scenario_exit_sessions=10, scenario_target_exit_spot=125, live_price=99,
        invalidation_price=94, thesis_trigger_level=101, scenario_invalidation_return_on_premium=-.5,
        scenario_stall_return_on_premium=-.2, valuation_entry_cost_usd_per_share=5.011,
        valuation_rate_annual=.04, valuation_dividend_yield_annual=0, valuation_model="AMERICAN_CRR",
        valuation_cost_basis="ENTRY_AT_ASK_PLUS_FEE|EXIT_AT_MODEL_LESS_HALF_QUOTED_SPREAD",
        lab_verdict="MANUAL_REVIEW", final_action="MANUAL_REVIEW", execution_authorized=False,
        execution_can_grant_capital=False, final_capital_permission="HUMAN_APPROVAL_REQUIRED",
        thesis__readiness="WAIT_TRIGGER", direction_governance_status="CONFIRMED",
        direction_conflict_status="NO_CONFLICT", execution_viability_state="EXECUTABLE_QUOTE",
        anticipated_time_fit="CONTRACT_OUTLASTS_Q80", geometry_justification="NOT_MEASURED")
    value = option_value("CALL", 125, 100, (87-10*1.4484)/365, .4, rate=.04, dividend_yield=0)["value"]
    row["scenario_target_return_on_premium"] = return_on_premium(value, bid=4.8, ask=5.0)
    row.update(changes)
    return row


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def forbid(*a, **kw):
        raise AssertionError("No network allowed")
    monkeypatch.setattr(socket.socket, "connect", forbid)


def test_waiting_preserves_source_authority_and_same_target_stress():
    row=candidate(); original=deepcopy(row)
    out=build_watchlist([row]); item=out["groups"]["waiting"][0]
    assert row == original
    assert not item["automatic_execution_authorized"] and not item["source_execution_authorized"]
    assert item["lab_verdict"] == "MANUAL_REVIEW"
    assert item["stress"]["delay_sessions"] == 20
    assert item["stress"]["iv_stressed"] == pytest.approx(.32)
    assert item["stress"]["combined_return"] <= item["target_return"]


def test_go_is_human_review_not_automatic_capital():
    row=candidate(lab_verdict="GO", thesis__readiness="READY_FOR_HUMAN_REVIEW",
                  geometry_justification="JUSTIFIED", morning_execution_lane="MORNING_VALIDATED",
                  morning_execution_permission="GO", morning_entry_action="REVIEW_AND_SIZE_LIMIT")
    item=build_watchlist([row])["groups"]["entry_ready"][0]
    assert item["execution_authorized"] is False
    assert item["final_capital_permission"] == "HUMAN_APPROVAL_REQUIRED"
    row["morning_execution_permission"]="NO_TRADE"
    assert not build_watchlist([row])["groups"]["entry_ready"]


@pytest.mark.parametrize("changes,reason",[
    ({"contract_bid":1},"SAVED_BASELINE_NOT_REPRODUCED"),
    ({"lab_verdict":"BLOCKED"},"BLOCKED_REPAIR_OR_CLOSED"),
    ({"thesis__event_failed_at":"2026-10-19"},"THESIS_EVENT_FAILED"),
    ({"valuation_rate_annual":None},"SAVED_VALUATION_INPUTS_INCOMPLETE"),
    ({"anticipated_contract_symbol":"OTHER"},"CONTRACT_LINEAGE_MISMATCH"),
    ({"scenario_target_return_on_premium":10},"SAVED_BASELINE_NOT_REPRODUCED"),
])
def test_unsafe_or_noncomparable_rows_are_named_not_promoted(changes,reason):
    out=build_watchlist([candidate(**changes)])
    assert not any(out["groups"].values())
    assert reason in out["exclusions"][0]["reasons"]


@pytest.mark.parametrize('changes,restriction',[
    ({'thesis_trigger_level':124},'TRIGGER_CONSUMES_MOST_MODELLED_MOVE_OR_UNKNOWN'),
    ({'contract_oi':10},'RESEARCH_OPEN_INTEREST_LIMIT'),
    ({'anticipated_time_fit':'CONTRACT_EXPIRES_BEFORE_Q80'},'EXPIRY_BEFORE_THESIS_Q80_OR_UNKNOWN_NOT_MONETISATION_CLOCK'),
    ({'execution_viability_state':'PENDING_MORNING_REQUOTE'},'QUOTE_NOT_EXECUTABLE'),
])
def test_research_restrictions_are_visible_not_hidden(changes,restriction):
    original=candidate(**changes);saved=deepcopy(original)
    out=build_watchlist([original]);item=out['groups']['waiting'][0]
    assert restriction in item['research_restrictions']
    assert not out['groups']['entry_ready'] and original==saved
    assert item['handoff_authority']=='RESEARCH_PREPARATION_ONLY_NO_ENTRY_PERMISSION'


def test_clock_is_disclosed_not_used_as_forecast_or_expiry_selector():
    row=candidate(anticipated_time_fit='CONTRACT_EXPIRES_BEFORE_Q80',
        monetisation_20_n_q50=2,monetisation_20_n_q80=4,monetisation_20_evidence_n=3,
        monetisation_30_n_q50=None,monetisation_30_state='UNASSESSED_NO_OBSERVED_HIT_QUANTILE')
    item=build_watchlist([row])['groups']['waiting'][0]
    assert item['monetisation_20_n_q80']==4 and item['monetisation_30_n_q50'] is None
    assert item['contract_symbol']==row['contract_symbol'] and not item['automatic_execution_authorized']


def test_screening_population_reconciles_and_missing_is_not_zero():
    out=build_watchlist([candidate(),candidate(scenario_target_return_on_premium=None),
        candidate(scenario_target_return_on_premium=.1),candidate(contract_bid=-1)])
    s=out['screening_summary']
    assert s['source_rows']==s['retained']+s['excluded']+s['not_screened_in']==4
    assert s['not_screened_in_reasons']=={'TARGET_RETURN_UNAVAILABLE':1,'BELOW_RESEARCH_PAYOFF_THRESHOLD':1}
    assert s['exclusion_reasons']['INVALID_OR_MISSING_SAVED_QUOTE']==1


def test_publication_exposes_membership_to_existing_receiver_without_decision_changes(tmp_path):
    row=candidate(ticker='NAN',run_id='TEST',thesis_id='TH1',lab_rank=7)
    before=deepcopy(row)
    receipt=publish_review_projection({'run_id':'TEST','candidate_count':1,'rows':[row]},tmp_path)
    from contracts.lab_review_projection import read_review_rows,read_review_card
    home=read_review_rows(tmp_path,'TEST')['rows'][0]
    fields=read_review_card(tmp_path,'TEST',home['row_key'])['fields']
    assert fields['convexity_research_candidate'] is True
    assert fields['convexity_watchlist_group']=='waiting'
    assert fields['lab_verdict']==row['lab_verdict'] and fields['lab_rank']==7
    assert fields['convexity_handoff_authority']=='RESEARCH_PREPARATION_ONLY_NO_ENTRY_PERMISSION'
    assert row==before


def test_d4_every_row_distinguishes_unverified_below_threshold_missing_and_member(tmp_path):
    rows=[candidate(ticker='MEMBER'),candidate(ticker='UNVERIFIED',scenario_target_return_on_premium=10),
        candidate(ticker='LOW',scenario_target_return_on_premium=.1),
        candidate(ticker='MISSING',scenario_target_return_on_premium=None),
        candidate(ticker='BLOCKED',lab_verdict='BLOCKED')]
    before=deepcopy(rows)
    from domain.lab_convexity import annotate_handoff
    watch=build_watchlist(rows);annotated=annotate_handoff(rows,watch)
    expected=[('MEMBER','RESEARCH_SCREEN_PASSED'),
        ('EXCLUDED_UNVERIFIED_COMPARISON','SAVED_BASELINE_NOT_REPRODUCED'),
        ('BELOW_PAYOFF_THRESHOLD','BELOW_RESEARCH_PAYOFF_THRESHOLD'),
        ('MISSING_PAYOFF_EVIDENCE','TARGET_RETURN_UNAVAILABLE'),
        ('EXCLUDED_SCREENING','BLOCKED_REPAIR_OR_CLOSED')]
    for row,(status,reason) in zip(annotated,expected):
        assert row['convexity_screen_status']==status
        assert reason in json.loads(row['convexity_screening_reasons_json'])
    assert annotated[1]['convexity_comparison_state']=='UNVERIFIED_BASELINE'
    assert annotated[2]['convexity_comparison_state']=='NOT_TESTED_BELOW_THRESHOLD'
    assert rows==before and len(watch['row_screening'])==len(rows)
    m=publish_review_projection({'run_id':'TEST','candidate_count':len(rows),'rows':rows},tmp_path)
    payload=read_convexity(tmp_path,'TEST',m['revision'])
    from contracts.lab_review_projection import read_review_card
    for screen in payload['row_screening']:
        card=read_review_card(tmp_path,'TEST',screen['row_key'],m['revision'])['fields']
        assert card['ticker']==screen['ticker']
        assert card['convexity_screen_status']==screen['status']
        assert json.loads(card['convexity_screening_reasons_json'])==screen['reasons']
    assert all(item['row_key'] for item in payload['exclusions'])


def test_d4_missing_or_misaligned_screening_never_inferred_as_not_member():
    from domain.lab_convexity import annotate_handoff
    rows=[candidate(ticker='NAN'),candidate(ticker='SYM',scenario_target_return_on_premium=.1)]
    watch=build_watchlist(rows)
    with pytest.raises(ValueError,match='NOT_PUBLISHED'):annotate_handoff(rows,{**watch,'row_screening':None})
    watch['row_screening'][0]['contract_symbol']='WRONG'
    with pytest.raises(ValueError,match='IDENTITY'):annotate_handoff(rows,watch)


def test_delay_beyond_expiry_is_missing_not_priced_at_expiry():
    row=candidate(scenario_exit_sessions=40)
    v=option_value("CALL",125,100,(87-40*1.4484)/365,.4,rate=.04,dividend_yield=0)["value"]
    row["scenario_target_return_on_premium"]=return_on_premium(v,bid=4.8,ask=5)
    item=build_watchlist([row])["groups"]["waiting"][0]
    assert item["stress"]["state"] == "PARTIAL_DELAY_BEYOND_EXPIRY"
    assert item["stress"]["combined_return"] is None


def test_boolean_not_numeric_and_literal_ticker_preserved():
    out=build_watchlist([candidate(ticker="NAN"),candidate(ticker="SYM"),candidate(contract_iv=True)])
    assert {r["ticker"] for r in out["groups"]["waiting"]} == {"NAN","SYM"}
    assert len(out["exclusions"]) == 1


def test_publication_api_reads_only_and_revision_pin(tmp_path, monkeypatch):
    rows=[candidate()]; source=deepcopy(rows)
    receipt=publish_review_projection({"run_id":"TEST","candidate_count":1,"rows":rows},tmp_path)
    assert rows == source
    def forbid(*a,**kw):raise AssertionError("GET cannot calculate")
    monkeypatch.setattr("domain.lab_convexity.build_watchlist",forbid)
    monkeypatch.setattr("domain.option_valuation.option_value",forbid)
    app=Flask(__name__);register_review_routes(app,tmp_path)
    client=app.test_client()
    result=client.get('/api/lab/TEST/convexity?revision='+receipt['revision'])
    assert result.status_code == 200
    assert result.json['groups']['waiting'][0]['row_key']
    details=result.json['groups']['waiting'][0]['contract_details']
    assert details['strike']==100 and details['calendar_dte']==87
    # Exact XNYS sessions from the saved reference date 20 Oct 2026 to the 15 Jan 2027 expiry (Thanksgiving,
    # Christmas and New Year excluded) = 60; the row's stored contract_dte of 61 was an approximation.
    assert details['trading_sessions_remaining']==60
    assert details['saved_reference_date']=='2026-10-20'
    assert client.get('/api/lab/TEST/convexity?revision=wrong').status_code == 409
    path=tmp_path/'TEST/intelligence_lab/review_projection'/receipt['convexity_watchlist']['file']
    path.write_text('{}')
    with pytest.raises(ReviewIntegrityError):read_convexity(tmp_path,'TEST')


def test_missing_artifact_never_rebuilds_on_get(tmp_path):
    receipt=publish_review_projection({"run_id":"TEST","candidate_count":1,"rows":[candidate()]},tmp_path)
    path=tmp_path/'TEST/intelligence_lab/review_projection'/receipt['convexity_watchlist']['file']
    path.unlink()
    app=Flask(__name__);register_review_routes(app,tmp_path)
    assert app.test_client().get('/api/lab/TEST/convexity').status_code == 404
    assert not path.exists()
