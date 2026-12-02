"""Full saved transport -> coverage -> bounded quote -> immutable Claude handoff."""
import copy
import csv
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path

import pytest
from canonical_data.market_options_transport import (Response,SavedTransport,MarketDataTransport,
    chain_request,quote_request,request_key,validate_request)
from contracts.market_options_scanner import load_directory,run_scan,assess_contract
from contracts.scanner_credit_ledger import CreditLedger,BillingMismatch,BudgetBlocked
from contracts.scanner_publication import sha256


def policy():
    return json.loads((Path(__file__).resolve().parents[1]/'config/market_options_scanner_v1.json').read_text())


def reference(tmp_path, symbols=('NEWCO','FUND')):
    path=tmp_path/'reference.csv'
    with path.open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow(['underlying','option_root','provider_symbol','product_type','mapping_status'])
        for s in symbols:
            w.writerow([s,s,s,'STOCK','VERIFIED'])
    return load_directory(path,{'source':'CONTROLLED_SAVED_REFERENCE','as_of':'2026-12-02',
        'directory_kind':'OPTIONS_LISTING_REFERENCE','full_market':False},policy())


def contract(root='NEWCO',expiry='270319',**kwargs):
    return {'option_symbol':f'{root}{expiry}C00100000','underlying':root,
            'bid':1,'ask':1.1,'iv':1.5,'open_interest':100,'volume':50,
            'provider_quote_time':'2026-12-02T15:00:00Z',**kwargs}


def response(records=(),status=203,consumed=1,**kwargs):
    headers={} if consumed is None else {'X-Api-Ratelimit-Consumed':str(consumed)}
    return Response(status,{'records':list(records),**kwargs},headers,'2026-12-02T15:00:30Z',
                    'SAVED_TEST_RESPONSE','SAVED_PARTIAL_SCOPE')


def execute(tmp_path, directory, responses, cap=20, overrides=None):
    config=policy()
    config.update(overrides or {})
    transport=SavedTransport(responses)
    report,receipt=run_scan(directory,transport,config,output=tmp_path/'runs',run_id='R1',
        decision_clock='2026-12-02T15:01:00Z',credit_cap=cap)
    return report,receipt,transport


def test_all_roots_and_expiry_groups_survive_without_pipeline_or_iv_veto(tmp_path):
    d=reference(tmp_path)
    rows=[contract(expiry=e) for e in ('261202','261203','261218','270319','280121')]
    responses={request_key(chain_request('NEWCO')):response(rows),
               request_key(chain_request('FUND')):response([contract('FUND')])}
    report,receipt,transport=execute(tmp_path,d,responses)
    assert report['returned_contracts_assessed']==6
    assert report['assessment_states']=={'RESEARCH_CANDIDATE':6}
    assert report['actual_provider_calls']==0
    assert report['credit_ledger']['actual_provider_credits']==0
    assert report['full_market_scan_claimed'] is False
    assert report['coverage_status']=='PARTIAL_OR_UNASSESSED'
    for request in transport.calls:
        assert request['params']=={'expiration':'all','mode':'cached'}
    handoff=json.loads(Path(receipt['json']).read_text())
    assert len(handoff['rows'])==6
    assert all(r['execution_allowed'] is False for r in handoff['rows'])
    assert all(r['context']['selection_disposition']=='UNASSESSED' for r in handoff['rows'])
    assert sha256(receipt['json'])==receipt['hashes']['json']


def test_cache_miss_uses_price_free_inventory_then_exact_quote_not_live_chain(tmp_path):
    d=reference(tmp_path,('NEWCO',))
    symbol=contract()['option_symbol']
    metadata={k:v for k,v in contract().items() if k not in ('bid','ask')}
    responses={request_key(chain_request('NEWCO')):response(status=204,consumed=0),
        request_key(chain_request('NEWCO',metadata=True)):response([metadata],status=200),
        request_key(quote_request(symbol)):response([contract()],status=200)}
    report,receipt,t=execute(tmp_path,d,responses,cap=2)
    assert [r['kind'] for r in t.calls]==['CACHED_CHAIN','INVENTORY','EXACT_QUOTE']
    assert report['credit_ledger']['observed_consumed_credits']==2
    assert not report['stop_reason']
    assert report['assessment_states']=={'INVENTORY_REQUIRES_QUOTE':1}
    assert json.loads(Path(receipt['json']).read_text())['rows'][0]['option_risk']['quote_origin']=='EXACT_QUOTE_REFINEMENT'


def test_budget_exhaustion_records_every_remaining_root_without_faking_success(tmp_path):
    d=reference(tmp_path,('AAA','BBB','CCC'))
    responses={request_key(chain_request(s)):response([contract(s)]) for s in d['eligible']}
    report,receipt,t=execute(tmp_path,d,responses,cap=1)
    assert len(t.calls)==1
    assert report['stop_reason']=='CREDIT_CAP_REMAINDER'
    assert report['coverage_counts']=={'ASSESSED_RETURNED_CHAIN':1,'BUDGET_OR_GUARD_DEFERRED':1,'UNASSESSED_AFTER_STOP':1}
    assert report['credit_ledger']['held_credits']==1


@pytest.mark.parametrize('status',[401,402,403,429])
def test_systemic_access_failure_stops_without_retries(tmp_path,status):
    d=reference(tmp_path,('AAA','BBB'))
    report,receipt,t=execute(tmp_path,d,{request_key(chain_request('AAA')):response(status=status,consumed=0)})
    assert len(t.calls)==1
    assert 'SYSTEMIC' in report['stop_reason']
    assert report['returned_contracts_assessed']==0


def test_isolated_bad_chain_continues_and_raw_evidence_is_preserved(tmp_path):
    d=reference(tmp_path,('AAA','BBB'))
    bad=Response(203,{'bad':'schema'},{'X-Api-Ratelimit-Consumed':'1'},'2026-12-02T15:00:00Z')
    report,receipt,t=execute(tmp_path,d,{request_key(chain_request('AAA')):bad,
        request_key(chain_request('BBB')):response([contract('BBB')])})
    assert report['coverage_counts']['ISOLATED_SOURCE_ERROR']==1
    assert report['returned_contracts_assessed']==1
    assert len(report['source_receipts'])==2
    with gzip.open(report['source_receipts'][0]['path'],'rt',encoding='utf8') as stream:
        raw=json.load(stream)
    assert json.loads(raw['raw_payload_json'])=={'bad':'schema'}
    assert 'payload' not in raw  # one lossless payload copy, not two


def test_paginated_chain_reads_every_explicit_offset(tmp_path):
    d=reference(tmp_path,('NEWCO',))
    page=chain_request('NEWCO')
    page['params']['offset']=1
    responses={request_key(chain_request('NEWCO')):response([contract(expiry='261218')],next_offset=1,total=2),
               request_key(page):response([contract()],total=2)}
    report,receipt,t=execute(tmp_path,d,responses)
    assert report['returned_contracts_assessed']==2
    assert len(t.calls)==2
    assert report['coverage_counts']=={'ASSESSED_RETURNED_CHAIN':1}


def test_unfollowable_pagination_is_unassessed_not_a_full_chain(tmp_path):
    d=reference(tmp_path,('NEWCO',))
    report,receipt,t=execute(tmp_path,d,{request_key(chain_request('NEWCO')):response([contract()],next_url='https://untrusted.invalid')})
    assert report['coverage_counts']=={'PARTIAL_PAGINATION_REMAINDER':1}
    assert len(t.calls)==1


@pytest.mark.parametrize('planned_request',[
    {'kind':'CACHED_CHAIN','symbol':'SPY','params':{'expiration':'all','mode':'live'}},
    {'kind':'INVENTORY','symbol':'SPY','params':{'expiration':'all','columns':'optionSymbol,bid'}},
    {'kind':'CACHED_CHAIN','symbol':'SPY','params':{'expiration':'all','mode':'cached','strikeLimit':20}},
])
def test_unbounded_quote_cost_and_hidden_coverage_filters_are_forbidden(planned_request):
    with pytest.raises(ValueError):
        validate_request(planned_request)


def test_provider_overbilling_and_missing_headers_do_not_release_uncertain_reservations(tmp_path):
    ledger=CreditLedger(tmp_path/'ledger.sqlite','R',2,mode='SIMULATION')
    ledger.reserve('A',1)
    with pytest.raises(BillingMismatch):
        ledger.settle('A',2,{})
    with pytest.raises(BudgetBlocked):
        ledger.reserve('B',1)
    other=CreditLedger(tmp_path/'other.sqlite','R',2,mode='SIMULATION')
    other.reserve('A',1)
    with pytest.raises(BillingMismatch):
        other.settle('A',None,{})
    assert other.summary()['held_credits']==1


def test_paid_pilot_is_disabled_even_with_a_filled_approval_form():
    with pytest.raises(PermissionError):
        MarketDataTransport('not-a-real-token',policy(),{'approved_by':'ACK','credit_cap':500,
            'run_id':'R','directory_sha256':'hash','expires_at':'2099-01-01T00:00:00Z'},
            run_id='R',directory_hash='hash')


def test_half_day_zero_dte_expires_at_early_close_not_midnight():
    row=assess_contract(contract('FUND','261127'), '2026-11-27T18:01:00Z',policy(),{})
    assert row['opportunity_state']=='EXPIRED'
    assert row['standard_expiry_session_close']=='2026-11-27T18:00:00+00:00'
