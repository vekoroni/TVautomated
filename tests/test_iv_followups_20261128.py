from datetime import date,datetime,timedelta,timezone
import sys
from pathlib import Path
import statistics
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

def test_saved_ladder_keeps_every_tested_expiry_and_selected_tail_contract():
    from contracts.contract_rejection import classify_chain
    chain=[dict(symbol=f'AAA{(date(2026,12,1)+timedelta(days=i//100)).strftime("%y%m%d")}C{i:08d}',right='CALL',dte=20+i//100,delta=.5,bid=1,ask=1.1,mid=1.05,spread_pct=5,strike=i,expiry=str(i//100)) for i in range(601)]
    r=classify_chain(chain,direction='CALL',dte_min=1,dte_max=100,delta_min=.3,delta_max=.7,spread_limit=10)
    assert len(r['contracts_tested'])==601
    assert r['contracts_tested'][-1]['symbol']==chain[-1]['symbol']
    assert len(r['available_contracts_both_sides']['CALL']['contracts'])==601
    assert not r['contracts_tested_truncated']
    assert r['recording_receipt']['dropped_contracts']==0

@pytest.mark.parametrize('n',[0,19,251,252,280])
def test_median_uses_exact_rank_samples_and_never_fills_short_history(monkeypatch,n):
    from scripts import avshunter_options_intelligence as oi
    values=[.1+i/1000 for i in range(n)]
    monkeypatch.setattr(oi,'_iv_history_samples',lambda *a:tuple(((date(2026,11,28)-timedelta(days=n-i)).isoformat(),v) for i,v in enumerate(values)))
    ctx={};oi._apply_true_iv_percentile(ctx,'AAA',.25,date(2026,11,28))
    assert ctx['iv_median_252_samples']==ctx['iv_history_samples']==n
    assert ctx['iv_median_252_state']==('FULL_WINDOW' if n>=252 else 'SHORT_HISTORY')
    assert ctx['iv_median_252']==(statistics.median(values) if n>=252 else None)
    oi.resolve_iv_ownership(ctx,{})
    assert ctx['iv_median_252']==(statistics.median(values) if n>=252 else None)

def test_card_publishes_side_cost_windows_missing_reason_without_changing_direction(tmp_path):
    from contracts import lab_review_projection as p
    row=dict(ticker='AAA',direction='PUT',risk_reversal=.1,put_25d_iv=.4,call_25d_iv=.3,skew_label='STEEP',term_ratio=1.2,term_structure='INVERTED',iv_direction='RISING',iv_direction_pct=2,hv_30d=None,iv_vs_hv=None)
    p.publish_review_projection(dict(run_id='TEST',rows=[row],candidate_count=1),tmp_path)
    key=p.read_review_rows(tmp_path,'TEST')['rows'][0]['row_key']
    card=p.read_review_card(tmp_path,'TEST',key)
    assert card['fields']['risk_reversal']==.1
    assert card['fields']['hv_30d'] is None
    d=card['vol_cost_disclosure']
    assert d['authority']=='DISPLAY_ONLY' and d['side']=='PUT'
    assert d['skew']['interpretation']=='PUT_WING_MORE_EXPENSIVE'
    assert d['windows']['skew']=='10–35 DTE'
    assert d['windows']['term']=='10–25 vs 40–60 DTE'
    assert d['missing_reasons']['hv_30d']=='NOT_RECORDED'
    assert card['fields']['direction']=='PUT'

def test_expiry_identity_overrides_timestamp_and_names_disagreement():
    from canonical_data.option_expiry import expiry_evidence
    ts=int(datetime(2026,10,30,tzinfo=timezone.utc).timestamp())
    r=expiry_evidence('AAPL261030C00100000',ts)
    assert r['expiry_date']=='2026-10-30'
    assert r['timestamp_ny_date']=='2026-10-29'
    assert r['state']=='TIMESTAMP_SYMBOL_DATE_MISMATCH'
    assert datetime.fromtimestamp(r['expiration_ts'],timezone.utc).hour==20
    assert expiry_evidence('AAPL261030C00100000',r['expiration_ts'])['state']=='CONSISTENT'

def test_bridge_uses_occ_even_when_timestamp_is_wrong():
    import pandas as pd
    from canonical_data.dynamic_options_bridge import _expiry
    f=pd.DataFrame([dict(option_symbol='AAPL261030C00100000',expiration_ts=int(datetime(2026,10,29,tzinfo=timezone.utc).timestamp()))])
    assert _expiry(f).iloc[0]==date(2026,10,30)

def test_expiry_readers_and_writers_use_occ_for_mixed_conventions(tmp_path, monkeypatch):
    import sqlite3
    from scripts.phantom_database import normalize_marketdata_chain
    from scripts.phantom_greek_rehydrate import load_existing_expiration_sides
    from scripts import phantom_compute_historical_greeks as g
    from scripts.options_db_writer import ensure_computed_greeks_schema,upsert_greek_records
    ts=int(datetime(2026,10,29,tzinfo=timezone.utc).timestamp())
    symbol='AAPL261030C00100000'
    row=normalize_marketdata_chain({'s':'ok','optionSymbol':[symbol],'side':['call'],'expiration':[ts]},'AAPL','2026-10-09')[0]
    assert datetime.fromtimestamp(row['expiration_ts'],timezone.utc).date()==date(2026,10,30)
    c=sqlite3.connect(':memory:')
    c.execute('CREATE TABLE chain_snapshots(ticker,quote_date,option_symbol,expiration_ts,side,dte)')
    c.execute('INSERT INTO chain_snapshots VALUES(?,?,?,?,?,?)',('AAPL','2026-10-09',symbol,ts,'call',20))
    assert load_existing_expiration_sides(c,'AAPL','2026-10-09',1,100)==[('2026-10-30','call')]
    class Result:
        def as_dict(self):return {}
    seen={}
    def solve(row,**kwargs):seen.update(row);return Result()
    monkeypatch.setattr(g,'compute_greeks_from_row',solve)
    rec=g.compute_record(dict(row,quote_date='2026-10-09',expiration_ts=ts,dte=20),.045)
    assert seen['dte']==rec['dte']==21
    assert rec['expiration_date']=='2026-10-30'
    assert rec['expiry_evidence']['state']=='TIMESTAMP_SYMBOL_DATE_MISMATCH'
    db=sqlite3.connect(':memory:');db.execute('CREATE TABLE chain_snapshots(ticker,quote_date,option_symbol)');ensure_computed_greeks_schema(db)
    upsert_greek_records(db,[dict(rec,expiration_ts=ts)])
    assert db.execute('SELECT expiration_date FROM options_greeks_history').fetchone()[0]=='2026-10-30'

def test_audit_counts_and_names_each_affected_row_read_only(tmp_path):
    import sqlite3,gzip,csv
    from scripts.audit_phantom_expiry import audit
    p=tmp_path/'p.db';c=sqlite3.connect(p)
    c.execute('CREATE TABLE chain_snapshots(ticker,quote_date,option_symbol,expiration_ts)')
    c.execute('INSERT INTO chain_snapshots VALUES(?,?,?,?)',('AAPL','2026-10-09','AAPL261030C00100000',int(datetime(2026,10,30,tzinfo=timezone.utc).timestamp())))
    c.commit();c.close();before=p.read_bytes()
    r=audit(p,tmp_path/'audit')
    assert r['complete'] and r['affected_dates']=={'2026-10-09':1}
    with gzip.open(tmp_path/'audit/expiry_disagreements.csv.gz','rt') as f:rows=list(csv.DictReader(f))
    assert rows[0]['option_symbol']=='AAPL261030C00100000'
    assert p.read_bytes()==before

def test_options_owner_fields_survive_the_final_book_before_card_projection():
    from contracts.lab_control import opportunity_book_row,_lab_extract_field_aliases,_lab_field_source_priority
    fields=dict(risk_reversal=.1,put_25d_iv=.4,call_25d_iv=.3,skew_label='STEEP',term_ratio=1.2,iv_direction='RISING',iv_direction_pct=2,iv_median_252=.25,iv_median_252_samples=252,iv_median_252_state='FULL_WINDOW')
    row=opportunity_book_row(dict(ticker='AAA',direction='PUT',**{'opt__'+k:v for k,v in fields.items()}),'TEST',1)
    for field,value in fields.items():
        assert row[field]==value
        assert _lab_extract_field_aliases()[field]==[field,'opt__'+field]
        assert _lab_field_source_priority(field)[0]=='options_intelligence'

def test_unavailable_iv_trend_is_blank_not_a_zero_change(tmp_path):
    from contracts import lab_review_projection as p
    row=dict(ticker='AAA',iv_direction='UNAVAILABLE',iv_direction_pct=0)
    p.publish_review_projection(dict(run_id='TEST',rows=[row],candidate_count=1),tmp_path)
    key=p.read_review_rows(tmp_path,'TEST')['rows'][0]['row_key']
    card=p.read_review_card(tmp_path,'TEST',key)
    assert card['fields']['iv_direction_pct'] is None
    assert card['vol_cost_disclosure']['missing_reasons']['iv_direction_pct']=='IV_DIRECTION_UNAVAILABLE'

def test_empty_phantom_audit_reports_zero_rows(tmp_path):
    import sqlite3
    from scripts.audit_phantom_expiry import audit
    p=tmp_path/'empty.db';c=sqlite3.connect(p)
    c.execute('CREATE TABLE chain_snapshots(ticker,quote_date,option_symbol,expiration_ts)');c.close()
    r=audit(p,tmp_path/'audit')
    assert r['complete'] and r['scanned_rows']==0 and r['affected_dates']=={}

def test_unmeasured_history_is_unavailable_not_a_measured_zero_sample_count():
    from scripts import avshunter_options_intelligence as oi
    ctx=oi.resolve_iv_ownership({})
    assert ctx['iv_median_252'] is None
    assert ctx['iv_median_252_samples'] is None
    assert ctx['iv_median_252_state']=='UNAVAILABLE'

def test_scanner_path_keeps_measured_iv_trend_and_history_for_median():
    import ast
    from scripts import avshunter_options_intelligence as oi
    tree=ast.parse(Path(oi.__file__).read_text(encoding='utf-8'))
    block=next(n for n in ast.walk(tree) if isinstance(n,ast.If) and isinstance(n.test,ast.Name) and n.test.id=='_has_scanner' and any(isinstance(k,ast.Call) and isinstance(k.func,ast.Name) and k.func.id=='compute_iv_context' for k in ast.walk(n)))
    values={'atm_iv':.4,'iv_direction':'RISING','iv_direction_pct':5,'iv_median_history':.3,'iv_history_samples':252}
    ns=dict(_has_scanner=True,_sc_term=None,_sc_atm_iv=.4,_sc_iv_rank=.5,_sc_iv_src='SCANNER',_sc_hv_30d=.2,_sc_skew=.1,chain=[],ticker='AAA',compute_iv_context=lambda *a:values)
    exec(compile(ast.Module(body=[block],type_ignores=[]),'<scanner IV context>','exec'),ns)
    ctx=ns['iv_ctx']
    assert ctx['iv_direction_pct']==5
    oi.resolve_iv_ownership(ctx)
    assert ctx['iv_median_252']==.3 and ctx['iv_median_252_samples']==252

def test_read_only_audit_resumes_without_duplicating_partially_written_names(tmp_path):
    import sqlite3,json,gzip,csv
    from scripts.audit_phantom_expiry import audit
    p=tmp_path/'resume.db';c=sqlite3.connect(p)
    c.execute('CREATE TABLE chain_snapshots(ticker,quote_date,option_symbol,expiration_ts)')
    ts=int(datetime(2026,10,30,tzinfo=timezone.utc).timestamp())
    c.executemany('INSERT INTO chain_snapshots VALUES(?,?,?,?)',[('AAPL','2026-10-09',f'AAPL261030C{i:08d}',ts) for i in range(3)]);c.commit();c.close()
    out=tmp_path/'audit';r=audit(p,out)
    r.update(last_rowid=1,scanned_rows=1,states={'TIMESTAMP_SYMBOL_DATE_MISMATCH':1},affected_dates={'2026-10-09':1},complete=False)
    (out/'expiry_audit.json').write_text(json.dumps(r))
    names=out/'expiry_disagreements.csv.gz'
    names.write_bytes(names.read_bytes()[:-8])  # Interrupted gzip footer.
    resumed=audit(p,out,resume=True)
    assert resumed['resume_from_rowid']==1 and resumed['scanned_rows']==3
    with gzip.open(out/'expiry_disagreements.csv.gz','rt') as f:rows=list(csv.DictReader(f))
    assert len(rows)==len({r['option_symbol'] for r in rows})==3

def test_card_interprets_saved_csv_numeric_strings_as_side_cost():
    from contracts.lab_review_projection import vol_cost_disclosure
    d=vol_cost_disclosure({'direction':'CALL','risk_reversal':'0.1','call_25d_iv':'0.3','put_25d_iv':'0.4'})
    assert d['skew']['interpretation']=='PUT_WING_MORE_EXPENSIVE'
    assert d['skew']['own_side_iv']=='0.3'
