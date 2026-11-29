from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import csv,hashlib,io,json,sqlite3
import pytest
from flask import Flask
from contracts.lab_review_projection import publish_review_projection,read_review_rows
from contracts.lab_manual_selection import (BasketStore,BasketConflict,freeze_row,register_basket_routes,csv_export)

@pytest.fixture
def saved(tmp_path):
    runs=tmp_path/'runs';book={'run_id':'RUN_A','candidate_count':3,'rows':[
        dict(ticker='NAN',thesis_id='CALL_A',contract_symbol='NAN270115C00100000',direction='CALL',lab_verdict='MANUAL_REVIEW',
            contract_bid=1.,contract_ask=1.1,contract_oi=0,extra_only_first={'a':[1,None,False]},source_payload_json='RAW_NOT_A_PRESENTATION_FIELD'),
        dict(ticker='NAN',thesis_id='PUT_A',contract_symbol='NAN270115P00100000',direction='PUT',lab_verdict='BLOCKED',
            contract_bid=None,contract_ask=None,extra_only_later='KEEP_ME',nested_evidence={'f':False,'n':None}),
        dict(ticker='SYM',thesis_id='WATCH_A',contract_symbol=None,direction='CALL',lab_verdict='WATCH',extra_only_later='ALSO_KEEP')]}
    original=deepcopy(book);m=publish_review_projection(book,runs);assert book==original
    keys=[r['row_key'] for r in read_review_rows(runs,'RUN_A')['rows']]
    app=Flask(__name__);store=tmp_path/'basket.sqlite';register_basket_routes(app,runs,store)
    return runs,book,m,keys,app,store

def add(saved,index=0,version=0,**extra):
    runs,book,m,keys,app,path=saved
    return app.test_client().post('/api/manual-selections',json=dict(action='add',expected_version=version,
        run_id='RUN_A',revision=m['revision'],row_key=keys[index],**extra))

def bundle(saved,version):
    response=saved[4].test_client().get(f'/api/manual-selections/export?format=json&version={version}')
    assert response.status_code==200,response.json
    return response.json

def test_add_exact_row_freezes_all_families_without_mutating_publication(saved):
    runs,book,m,keys,app,path=saved
    db=runs/'RUN_A/intelligence_lab/review_projection'/m['database_file'];before=hashlib.sha256(db.read_bytes()).hexdigest()
    response=add(saved,note='Research only')
    assert response.status_code==200 and response.json['version']==1
    entry=bundle(saved,1)['entries'][0];s=entry['snapshot']
    assert s['run_id']=='RUN_A' and s['revision']==m['revision'] and s['row_key']==keys[0]
    assert s['card']['fields']['contract_symbol']=='NAN270115C00100000'
    assert s['card']['fields']['lab_verdict']=='MANUAL_REVIEW' and entry['note']=='Research only'
    assert len(s['evidence'])==5 and s['execution_authority']=='NONE'
    assert any(e['fields'].get('extra_only_first')=={'a':[1,None,False]} for e in s['evidence'].values())
    assert hashlib.sha256(db.read_bytes()).hexdigest()==before

def test_survives_new_store_and_new_publication_without_replacing_saved_facts(saved):
    add(saved);before=bundle(saved,1)['entries'][0]
    runs,book,m,keys,app,path=saved;book['rows'][0]['contract_symbol']='NAN270319C00105000';book['rows'][0]['lab_verdict']='GO'
    publish_review_projection(book,runs)
    assert BasketStore(path).listing()['entries'][0]['lab_verdict']=='MANUAL_REVIEW'
    assert bundle(saved,1)['entries'][0]==before
    assert add(saved,index=1,version=1).status_code==409

def test_same_ticker_different_contracts_remain_distinct_and_missing_contract_is_explicit(saved):
    add(saved);assert add(saved,1,1).status_code==200;assert add(saved,2,2).status_code==200
    rows=bundle(saved,3)['entries']
    assert len(rows)==3 and len({r['id'] for r in rows})==3
    assert [r['snapshot']['card']['fields']['lab_verdict'] for r in rows]==['MANUAL_REVIEW','BLOCKED','WATCH']
    assert rows[2]['snapshot']['card']['fields']['contract_symbol'] is None
    response=saved[4].test_client().get('/api/manual-selections/export?format=tickers&version=3')
    assert list(csv.reader(io.StringIO(response.data.decode('utf-8-sig'))))==[['ticker'],['NAN'],['SYM']]

def test_duplicate_selection_is_idempotent_and_does_not_erase_notes(saved):
    add(saved,note='Keep this');response=add(saved,version=1,note='')
    assert response.json['version']==1 and response.json['entries'][0]['note']=='Keep this'
    with sqlite3.connect(saved[-1]) as c:assert c.execute('SELECT COUNT(*) FROM basket_events').fetchone()[0]==1

def test_remove_and_note_edits_retain_snapshots_and_history(saved):
    client=saved[4].test_client();add(saved,note='first');original=bundle(saved,1)['entries'][0];id=original['id']
    assert client.post('/api/manual-selections',json=dict(action='note',id=id,note='second',expected_version=1)).status_code==200
    assert client.post('/api/manual-selections',json=dict(action='remove',id=id,expected_version=2)).json['entries']==[]
    assert bundle(saved,3)['entries']==[]
    with sqlite3.connect(saved[-1]) as c:
        assert c.execute('SELECT COUNT(*) FROM selections').fetchone()[0]==1
        events=c.execute('SELECT action,detail FROM basket_events ORDER BY sequence').fetchall()
        assert [r[0] for r in events]==['add','note','remove']
        assert json.loads(events[1][1])['previous_note']=='first'
    assert add(saved,version=3).json['entries'][0]['note']=='second'
    assert bundle(saved,4)['entries'][0]['snapshot']==original['snapshot']

def test_stale_tab_and_stale_export_fail_without_overwriting(saved):
    add(saved);response=add(saved,1,0)
    assert response.status_code==409 and len(BasketStore(saved[-1]).listing()['entries'])==1
    assert saved[4].test_client().get('/api/manual-selections/export?version=0').status_code==409

def test_concurrent_edits_cannot_lose_membership(saved):
    runs,_,m,keys,_,path=saved;store=BasketStore(path);store.connect(write=True).close()
    snapshots=[freeze_row(runs,'RUN_A',m['revision'],k) for k in keys[:2]]
    def edit(s):
        try:return store.mutate('add',0,snapshot=s)['version']
        except BasketConflict:return 'conflict'
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(edit,snapshots))
    assert sorted(map(str,results))==['1','conflict'] and len(store.listing()['entries'])==1

def test_csv_uses_union_of_all_selected_evidence_fields_and_keeps_missing_zero_false(saved):
    add(saved);add(saved,1,1);b=bundle(saved,2)
    rows=list(csv.DictReader(io.StringIO(csv_export(b).lstrip('\ufeff'))))
    later=[k for k in rows[1] if k.endswith('.extra_only_later')]
    assert len(later)==1 and rows[1][later[0]]=='KEEP_ME'
    assert rows[0]['saved.contract_oi']=='0' and rows[1]['saved.contract_bid']==''
    raw=next(r['fields']['nested_evidence'] for r in b['entries'][1]['snapshot']['evidence'].values() if 'nested_evidence' in r['fields'])
    assert raw=={'f':False,'n':None}

def test_csv_formula_safety_leaves_json_exact(saved):
    add(saved,note='=HYPERLINK("bad")');b=bundle(saved,1)
    row=next(csv.DictReader(io.StringIO(csv_export(b).lstrip('\ufeff'))))
    assert row['note'].startswith("'=") and b['entries'][0]['note'].startswith('=')

def test_client_cannot_override_contract_verdict_or_evidence(saved):
    response=add(saved,snapshot={'lab_verdict':'GO'},contract_symbol='OTHER',lab_verdict='GO')
    assert response.status_code==200
    assert bundle(saved,1)['entries'][0]['snapshot']['card']['fields']['lab_verdict']=='MANUAL_REVIEW'

@pytest.mark.parametrize('data',[
    dict(action='add',expected_version=0,run_id='../escape',revision='a'*32,row_key='b'*64),
    dict(action='add',expected_version=0,run_id='RUN_A',row_key='b'*64),
    dict(action='remove',expected_version=0,id='../escape'),
    dict(action='other',expected_version=0),
    dict(action='note',expected_version=True,id='a'*64),
])
def test_invalid_inputs_never_write_selection(saved,data):
    response=saved[4].test_client().post('/api/manual-selections',json=data)
    assert response.status_code in (400,404)
    assert BasketStore(saved[-1]).listing()['entries']==[]

def test_missing_row_and_unpublished_revision_are_not_guessed(saved):
    assert add(saved,row_key_override='x').status_code==200 # unknown fields cannot override the row
    client=saved[4].test_client()
    r=client.post('/api/manual-selections',json=dict(action='add',expected_version=1,run_id='RUN_A',revision=saved[2]['revision'],row_key='f'*64))
    assert r.status_code==404

def test_corrupt_saved_snapshot_stops_export(saved):
    add(saved)
    with sqlite3.connect(saved[-1]) as c:c.execute('UPDATE selections SET snapshot=?',(b'bad',));c.commit()
    r=saved[4].test_client().get('/api/manual-selections/export?version=1')
    assert r.status_code==503 and r.json['state']=='BASKET_INTEGRITY_FAILED'

def test_json_only_and_same_origin_writes(saved):
    client=saved[4].test_client()
    assert client.post('/api/manual-selections',data='{}',content_type='text/plain').status_code==415
    assert client.post('/api/manual-selections',json={},headers={'Origin':'https://other.example'}).status_code==403
    assert client.get('/api/manual-selections').json['version']==0 and not saved[-1].exists()

def test_routes_are_registered_with_review_app_and_ui_has_selection_hooks(tmp_path):
    from contracts.lab_review_projection import register_review_routes
    app=Flask(__name__);register_review_routes(app,tmp_path/'data/output/runs')
    assert app.test_client().get('/api/manual-selections').status_code==200
    root=Path(__file__).resolve().parents[1];js=(root/'intelligence-lab/static/review-app.js').read_text(encoding='utf-8')
    html=(root/'intelligence-lab/static/review.html').read_text(encoding='utf-8')
    assert 'data-basket-select' in js and 'data-basket-add' in js
    assert 'lab-card-loaded' in js and 'manual-basket.js' in html and 'manual-basket.css' in html
