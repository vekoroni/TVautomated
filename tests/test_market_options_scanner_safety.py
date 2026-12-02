"""No future leakage, paid activation, guessed mappings or cache popularity veto."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import pytest
from canonical_data.option_identity import build_occ_symbol
from canonical_data.market_options_transport import (SavedTransport,Response,chain_request,quote_request,request_key)
from contracts.market_options_scanner import load_directory,run_scan,assess_contract
from contracts.scanner_credit_ledger import CreditLedger,BudgetBlocked,DuplicateRequest
from contracts.scanner_publication import json_bytes,sha256


def policy():
    return json.loads((Path(__file__).resolve().parents[1]/'config/market_options_scanner_v1.json').read_text())


def reference(tmp_path,names=('AAA','BBB')):
    f=tmp_path/'directory.csv'
    f.write_text('underlying,option_root,provider_symbol,product_type,mapping_status\n'+''.join(
        f'{s},{s},{s},STOCK,VERIFIED\n' for s in names))
    return load_directory(f,{'source':'TEST','as_of':'2026-12-02',
        'directory_kind':'OPTIONS_LISTING_REFERENCE','full_market':False},policy())


def row(ticker='AAA',strike=100,**changes):
    return {'option_symbol':build_occ_symbol(ticker,'2027-03-19','CALL',strike),
            'underlying':ticker,'bid':1,'ask':1.1,'iv':2,'open_interest':1000,'volume':200,
            'provider_quote_time':'2026-12-02T15:00:00Z',**changes}


def reply(rows,**changes):
    return Response(203,{'records':rows},{'X-Api-Ratelimit-Consumed':'1'},
                    '2026-12-02T15:00:30Z','SAVED_FIXTURE','AS_RECORDED',**changes)


def test_concurrent_reservations_cannot_overspend_and_caps_cannot_change(tmp_path):
    db=tmp_path/'credit.sqlite'
    CreditLedger(db,'R',1,mode='SIMULATION')
    def reserve(key):
        try:
            CreditLedger(db,'R',1,mode='SIMULATION').reserve(key,1)
            return 'RESERVED'
        except BudgetBlocked:
            return 'BLOCKED'
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(reserve,['A','B']))==['BLOCKED','RESERVED']
    with pytest.raises(ValueError,match='cap'):
        CreditLedger(db,'R',2,mode='SIMULATION')


def test_saved_hash_mismatch_is_not_silently_reused(tmp_path):
    request=chain_request('AAA')
    f=tmp_path/'response.json'
    f.write_bytes(json_bytes(reply([row()]).__dict__))
    manifest=tmp_path/'bundle.json'
    manifest.write_bytes(json_bytes({'schema':'market_options_saved_responses_v1',
        'responses':[{'request':request,'file':f.name,'sha256':sha256(f)}]}))
    transport=SavedTransport.from_manifest(manifest)
    f.write_text('changed')
    with pytest.raises(ValueError,match='hash'):
        transport.fetch(request)


def test_metadata_names_receive_exploration_slots_not_only_cached_winners(tmp_path):
    d=reference(tmp_path)
    meta=row('BBB')
    meta.pop('bid'); meta.pop('ask')
    responses={request_key(chain_request('AAA')):reply([row(strike=s) for s in range(100,120)]),
        request_key(chain_request('BBB')):Response(204,{}, {},'2026-12-02T15:00:00Z'),
        request_key(chain_request('BBB',metadata=True)):reply([meta]),
        request_key(quote_request(meta['option_symbol'])):reply([row('BBB')])}
    cfg=policy(); cfg.update(max_detailed_contracts=2,uncached_exploration_fraction=.5)
    report,receipt=run_scan(d,SavedTransport(responses),cfg,output=tmp_path/'out',run_id='R',
        decision_clock='2026-12-02T15:01:00Z',credit_cap=3)
    handoff=json.loads(Path(receipt['json']).read_text())
    assert {r['ticker'] for r in handoff['rows']}=={'AAA','BBB'}
    assert report['returned_contracts_assessed']==21
    assert report['assessment_remainder_not_deep_quoted']==19


def test_conflicting_quotes_are_collated_not_blended_or_selected(tmp_path):
    d=reference(tmp_path,('AAA',))
    response=reply([row(),row(ask=2)])
    report,receipt=run_scan(d,SavedTransport({request_key(chain_request('AAA')):response}),policy(),
        output=tmp_path/'out',run_id='R',decision_clock='2026-12-02T15:01:00Z',credit_cap=2)
    assert report['assessment_states']=={'IDENTITY_UNASSESSED':2}
    assert report['coverage'][0]['conflicted_contracts']==[row()['option_symbol']]
    assert json.loads(Path(receipt['json']).read_text())['rows']==[]


def test_same_contract_duplicates_do_not_consume_all_shortlist_slots(tmp_path):
    d=reference(tmp_path,('AAA',))
    report,receipt=run_scan(d,SavedTransport({request_key(chain_request('AAA')):reply([row(),row()])}),
        policy(),output=tmp_path/'out',run_id='R',decision_clock='2026-12-02T15:01:00Z',credit_cap=2)
    assert report['returned_contracts_assessed']==2
    assert report['retained_research_queue']==1


def test_future_quotes_do_not_become_replay_evidence_and_boolean_prices_are_invalid():
    future=assess_contract(row(provider_quote_time='2026-12-02T16:00:00Z'),
                           '2026-12-02T15:00:00Z',policy(),{})
    assert future['freshness']=='FUTURE_QUOTE_INVALID'
    assert future['opportunity_state']=='NEEDS_REFRESH'
    bad=assess_contract(row(bid=True),'2026-12-02T15:01:00Z',policy(),{})
    assert bad['quote_state']=='INVALID'


def test_partial_reference_cannot_be_claimed_current_whole_market(tmp_path):
    d=reference(tmp_path,('AAA',)); d['metadata']['as_of']='2026-11-30'
    report,_=run_scan(d,SavedTransport({request_key(chain_request('AAA')):reply([row()])}),policy(),
        output=tmp_path/'out',run_id='R',decision_clock='2026-12-02T15:01:00Z',credit_cap=2)
    assert report['reference_freshness']=='STALE_REFERENCE_NEW_LISTINGS_UNASSESSED'
    assert report['full_market_scan_claimed'] is False


def test_listing_reference_preserves_literal_nan_and_rejects_pipeline_roster(tmp_path):
    d=reference(tmp_path,('NAN','SYM'))
    assert set(d['eligible'])=={'NAN','SYM'}
    with pytest.raises(ValueError,match='options listing'):
        load_directory(d['path'],{'source':'PIPELINE','as_of':'2026-12-02'},policy())


def test_paid_cli_is_disabled_before_credentials_output_or_provider_access(tmp_path):
    from scripts.run_market_options_scanner import main
    out=tmp_path/'must_not_exist'
    with pytest.raises(PermissionError,match='pilot'):
        main(['--directory',str(tmp_path/'missing.csv'),'--directory-meta',str(tmp_path/'missing.json'),
              '--execute-live','--output-dir',str(out),'--run-id','PAID',
              '--decision-clock','2026-12-02T15:01:00Z'])
    assert not out.exists()


def test_no_data_is_request_scoped_and_does_not_remove_other_roots(tmp_path):
    d=reference(tmp_path)
    transport=SavedTransport({request_key(chain_request('AAA')):Response(404,{}, {},'2026-12-02T15:00:00Z'),
        request_key(chain_request('BBB')):reply([row('BBB')])})
    report,_=run_scan(d,transport,policy(),output=tmp_path/'out',run_id='R',
        decision_clock='2026-12-02T15:01:00Z',credit_cap=2)
    assert report['coverage_counts']=={'REQUEST_SCOPED_NO_DATA':1,'ASSESSED_RETURNED_CHAIN':1}
    assert report['returned_contracts_assessed']==1


def test_saved_directory_adapter_uses_explicit_columns_and_preserves_unknowns(tmp_path):
    from contracts.market_options_scanner import prepare_reference
    raw=tmp_path/'occ_export.csv'
    raw.write_text('Underlier,Root,Category\nNAN,NAN,E\nNEW,NEW1,Z\n')
    original=raw.read_bytes()
    profile={'source':'SAVED_DIRECTORY_FIXTURE','as_of':'2026-12-02',
        'column_map':{'underlying':'Underlier','option_root':'Root','product_type':'Category'},
        'product_type_map':{'E':'STOCK'},'allow_exact_reference_symbol_requests':True,'full_market':False}
    path,meta=prepare_reference(raw,profile,tmp_path/'normalised')
    d=load_directory(path,meta,policy())
    assert set(d['eligible'])=={'NAN'}
    assert d['eligible']['NAN']['mapping_status']=='EXACT_REFERENCE'
    assert d['exclusions'][0]['product_type']=='UNKNOWN'
    assert raw.read_bytes()==original


def test_live_collection_clock_is_separate_from_historical_replay_cutoff(tmp_path):
    d=reference(tmp_path,('AAA',))
    later=reply([row(provider_quote_time='2026-12-02T15:02:00Z')])
    later.observed_at='2026-12-02T15:02:10Z'
    transport=SavedTransport({request_key(chain_request('AAA')):later})
    # A fake paid-mode adapter tests clock semantics; socket guard denies real network.
    transport.mode='PAID'; transport.approval={'credit_cap':1}
    cfg=policy(); cfg['paid_execution_enabled']=True
    report,receipt=run_scan(d,transport,cfg,output=tmp_path/'out',run_id='R',
        decision_clock='2026-12-02T15:01:00Z',credit_cap=1)
    assert report['assessment_states']=={'RESEARCH_CANDIDATE':1}
    handoff=json.loads(Path(receipt['json']).read_text())
    assert handoff['decision_clock']=='2026-12-02T15:02:10+00:00'
    assert handoff['rows'][0]['context']['market_assessment_clock']==handoff['decision_clock']


def test_index_scope_cannot_be_enabled_by_merely_editing_the_product_list(tmp_path):
    d=reference(tmp_path)
    cfg=policy(); cfg['allowed_product_types'].append('INDEX')
    with pytest.raises(PermissionError,match='index'):
        load_directory(d['path'],d['metadata'],cfg)
