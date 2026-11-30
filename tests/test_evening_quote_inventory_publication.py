"""Run-local quote delivery only; no providers, databases, selection or pipeline."""
from copy import deepcopy
from pathlib import Path
import ast,csv,gzip,json,socket
import pytest
from contracts.evening_quote_inventory import publish_evening_quote_inventory
from contracts.contract_comparison_inventory import normalize_quote,normalize_inventory


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(socket.socket,'connect',lambda *a,**k:pytest.fail('No provider/network calls'))


def record(ticker='NAN'):
    return {'ticker':ticker,'run_id':'','available_contracts_both_sides':{
        'CALL':{'state':'AVAILABLE','total_contracts':2,'truncated':True,'contracts':[
            normalize_quote({'symbol':ticker+'261218C00100000','right':'CALL','strike':100,
                'bid':0,'ask':2,'iv':0,'updated_ts':1795554000},gate_failed='REJECT_BID')]},
        'PUT':{'state':'AVAILABLE','contracts':[{'symbol':ticker+'261218P00100000','side':'put','bid':1,'ask':1.1,'iv':.3}]}}}


def fixture(tmp_path,tickers=('NAN','SYM'),records=None):
    root=tmp_path/'RUN';options=root/'options';options.mkdir(parents=True)
    pop=options/'options_intelligence_RUN.csv'
    with pop.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['ticker']);w.writeheader();w.writerows({'ticker':t} for t in tickers)
    source=options/'contracts_tested_RUN.jsonl'
    source.write_text(''.join(json.dumps(r)+'\n' for r in (records if records is not None else [record(t) for t in tickers])))
    return root,pop,source


def test_publish_scope_raw_values_truncation_and_literal_tickers(tmp_path):
    root,pop,source=fixture(tmp_path,('NAN','SYM','MISSING'),[record('NAN'),record('SYM'),record('QUARANTINED')])
    before=(pop.read_bytes(),source.read_bytes())
    result=publish_evening_quote_inventory(root,session='2026-11-24')
    assert result['state']=='COMPLETE_WITH_EXCLUSIONS' and not result['reused']
    assert result['missing_source_tickers']==['MISSING']
    assert result['outside_accepted_population_tickers']==['QUARANTINED']
    assert result['counts']['quotes']==4 and result['counts']['zero_bid_preserved']==2
    assert result['counts']['raw_zero_iv']==2 and result['output_ticker_records']==3
    with gzip.open(result['output'],'rt') as f:rows=[json.loads(line) for line in f]
    assert {r['ticker'] for r in rows}=={'NAN','SYM','MISSING'}
    q=rows[0]['available_contracts_both_sides']['CALL']['contracts'][0]
    assert q['iv'] is None and q['iv_state']=='UNAVAILABLE' and q['bid']==0
    assert q['raw_observation']['iv']==0 and 'raw_observation' not in q['raw_observation']
    assert q['gate_evidence_state']=='CLASSIFIED_REJECTION'
    assert rows[-1]['inventory_state']=='MISSING_SOURCE_RECORD_NOT_NO_DATA'
    assert all(r['run_id']=='RUN' and r['session']=='2026-11-24' for r in rows)
    assert before==(pop.read_bytes(),source.read_bytes())
    assert result['provider_calls']==result['database_writes']==0


def test_valid_resume_reuses_exact_file_and_receipt(tmp_path):
    root,_,_=fixture(tmp_path)
    first=publish_evening_quote_inventory(root,session='2026-11-24')
    path=Path(first['output']);receipt=Path(str(path)+'.receipt.json')
    before=(path.read_bytes(),receipt.read_bytes(),path.stat().st_mtime_ns)
    second=publish_evening_quote_inventory(root,session='2026-11-24')
    assert second['reused'] and second['output_sha256']==first['output_sha256']
    assert before==(path.read_bytes(),receipt.read_bytes(),path.stat().st_mtime_ns)


def test_boolean_iv_is_unavailable_not_miscounted_as_numeric_zero(tmp_path):
    raw=record();raw['available_contracts_both_sides']['PUT']['contracts'][0]['iv']=False
    root,_,_=fixture(tmp_path,('NAN',),[raw])
    result=publish_evening_quote_inventory(root,session='2026-11-24')
    assert result['state']=='COMPLETE_WITH_EXCLUSIONS'
    assert result['counts']['raw_zero_iv']==1 and result['counts']['iv_unavailable']==2


@pytest.mark.parametrize('change',['source','output','population','missing_receipt'])
def test_uncertain_receipt_or_changed_source_never_republished(tmp_path,change):
    root,pop,source=fixture(tmp_path);first=publish_evening_quote_inventory(root,session='2026-11-24')
    output=Path(first['output'])
    if change=='source':source.write_text(source.read_text()+'\n')
    elif change=='output':output.write_bytes(output.read_bytes()+b'changed')
    elif change=='population':pop.write_text(pop.read_text()+'NEW\n')
    else:Path(str(output)+'.receipt.json').unlink()
    before=output.read_bytes();failed=publish_evening_quote_inventory(root,session='2026-11-24')
    assert failed['state']=='FAILED' and output.read_bytes()==before


@pytest.mark.parametrize('change',['missing_source','duplicate','run_mismatch','session_mismatch','bad_canonical'])
def test_bad_source_has_explicit_failure_not_a_discoverable_export(tmp_path,change):
    root,_,source=fixture(tmp_path)
    if change=='missing_source':source.unlink()
    elif change=='duplicate':source.write_text(source.read_text()+json.dumps(record())+'\n')
    else:
        raw=record()
        if change=='run_mismatch':raw['run_id']='OTHER'
        elif change=='session_mismatch':raw['session']='2026-11-20'
        else:raw['available_contracts_both_sides']['CALL']['contracts'][0]['iv']=.5
        source.write_text(json.dumps(raw)+'\n')
    result=publish_evening_quote_inventory(root,session='2026-11-24')
    assert result['state']=='FAILED' and not list((root/'intelligence_lab').glob('*.jsonl.gz'))
    assert Path(result['publication_status_receipt']).is_file()


def test_context_change_before_commit_never_exposes_a_quote_export(tmp_path,monkeypatch):
    root,pop,_=fixture(tmp_path)
    import scripts.publish_saved_contract_comparison as publisher
    original=publisher.normalize_inventory
    def mutate(record):
        pop.write_text(pop.read_text()+'\n')
        return original(record)
    monkeypatch.setattr(publisher,'normalize_inventory',mutate)
    result=publish_evening_quote_inventory(root,session='2026-11-24')
    assert result['state']=='FAILED' and 'POPULATION_CHANGED' in result['reason']
    assert not list((root/'intelligence_lab').glob('*.jsonl.gz'))


def test_evening_always_publishes_after_options_before_phantom_and_lab():
    path=Path(__file__).resolve().parents[1]/'intelligent_orchestrator.py'
    tree=ast.parse(path.read_text(encoding='utf-8-sig'))
    evening=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='evening_workflow')
    calls={}
    for n in ast.walk(evening):
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Name):calls.setdefault(n.func.id,[]).append(n.lineno)
    assert len(calls['publish_evening_quote_inventory'])==1
    assert max(calls['run_options_intelligence'])<calls['publish_evening_quote_inventory'][0]<min(calls['write_final_opportunity_book'])
    assert 'publish_evening_quote_inventory' not in {n.func.id for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.lineno<evening.lineno}
