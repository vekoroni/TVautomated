from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import sqlite3

import pytest
from canonical_data.historical_prices import HistoricalPriceDatabase
from scripts import weekly_price_refresh as w

DAY='2026-11-27'


def test_weekly_missing_price_store_stops_before_local_writes_with_report(tmp_path,monkeypatch):
    from scripts import phantom_weekly_maintenance as weekly
    roster=tmp_path/'roster.csv';roster.write_text('ticker\nNAN\nSYM\n')
    report=tmp_path/'report.json'
    def forbidden(*a,**kw):raise AssertionError('LOCAL_WORK_BEFORE_PRICE_PREFLIGHT')
    monkeypatch.setattr(weekly,'repair_stored_pairs',forbidden)
    with pytest.raises(sqlite3.Error):
        weekly.main(['--db-path',str(tmp_path/'phantom.db'),'--price-data-root',str(tmp_path),
                     '--universe-path',str(roster),'--sessions',DAY,'--execute-local','--report',str(report)])
    saved=json.loads(report.read_text())
    assert saved['status']=='STOPPED_PREFLIGHT' and saved['failed_store']=='daily_prices'
    assert saved['source_writes']==saved['provider_calls']==0 and saved['local_reports']==[]
    assert not (tmp_path/'data/canonical/historical_prices.sqlite').exists()


@pytest.fixture(autouse=True)
def deny_network(monkeypatch):
    def denied(*a,**kw):
        raise AssertionError('NO_NETWORK_TEST')
    monkeypatch.setattr(socket.socket,'connect',denied)
    monkeypatch.setattr(socket,'create_connection',denied)


def setup(tmp_path):
    dbpath=tmp_path/'data/canonical/historical_prices.sqlite'
    dbpath.parent.mkdir(parents=True)
    db=HistoricalPriceDatabase(dbpath)
    db.initialise()
    row=dict(date='2026-11-25',open=90,high=92,low=89,close=91,volume=50)
    db.ingest('SPY',[row],provider='POLYGON',source_kind='TEST')
    daily=tmp_path/'data/daily'
    daily.mkdir()
    old=b'date,open,high,low,close,volume\r\n2026-11-25,90,92,89,91,50\r\n'
    (daily/'SPY.csv').write_bytes(old)
    return dbpath,old


def data(symbols):
    n=len(symbols)
    return dict(s='ok',symbol=symbols,t=[datetime(2026,11,27,5,tzinfo=timezone.utc).timestamp()]*n,
                o=[100.]*n,h=[102.]*n,l=[98.]*n,c=[101.]*n,v=[10.]*n)


class Response:
    status_code=200
    def __init__(self,symbols,modify=None):
        self.payload=data(symbols)
        if modify:
            modify(self.payload)
        self.headers={'x-api-ratelimit-consumed':str(len(symbols)),'x-api-ratelimit-remaining':'10000'}
    def json(self):
        return self.payload


def fake_transport(calls,modify=None):
    def fetch(url,**kw):
        assert url.endswith('/stocks/bulkcandles/D/')
        assert kw['allow_redirects'] is False and kw['params']['date']==DAY
        symbols=kw['params']['symbols'].split(',')
        calls.append(symbols)
        return Response(symbols,modify if symbols!=['SPY'] else None)
    return fetch


def test_roster_preserves_literal_identities(tmp_path):
    p=tmp_path/'roster.csv'
    p.write_text('ticker\nNAN\nSYM\nSPY\n')
    assert w.load_roster(p)==['NAN','SPY','SYM']


def test_plan_no_writes_or_tokens(tmp_path,monkeypatch):
    db,old=setup(tmp_path)
    before=db.read_bytes()
    monkeypatch.setattr(w,'token',lambda r:pytest.fail('no credentials in plan'))
    result=w.refresh(tmp_path,DAY,['SPY','NAN','SYM'],tmp_path/'evidence',0)
    assert result['provider_calls']==0 and result['daily_prices']['missing_count']==3
    assert db.read_bytes()==before and not (tmp_path/'evidence').exists()


def test_execute_reuse_preservation_and_csv(tmp_path,monkeypatch):
    dbpath,old=setup(tmp_path)
    monkeypatch.setattr(w,'token',lambda r:'TEST_NOT_REAL')
    calls=[]
    evidence=tmp_path/'evidence'
    tickers=['NAN','SPY','SYM']
    result=w.refresh(tmp_path,DAY,tickers,evidence,4,execute=True,
                     transport=fake_transport(calls),guard_fn=lambda r:None)
    assert result['status']=='COMPLETE' and result['inserted_rows']==3
    assert result['reserved_credits']==3 and result['provider_header_credits']==3
    assert result['after']['complete_count']==3 and result['existing_bars_unchanged']
    assert (tmp_path/'data/daily/SPY.csv').read_bytes().startswith(old)
    prior=w.snapshot(dbpath,DAY,tickers)
    again=w.refresh(tmp_path,DAY,tickers,evidence,4,execute=True,saved_only=True,
                    guard_fn=lambda r:None)
    assert again['provider_calls']==0 and len(calls)==2
    assert again['saved_responses_reused']==3 and again['inserted_rows_this_attempt']==0
    assert again['inserted_rows']==3 and len(again['csv_append_audit'])==3
    assert w.snapshot(dbpath,DAY,tickers)==prior
    with closing(sqlite3.connect(dbpath)) as conn:
        assert conn.execute('SELECT COUNT(*) FROM ohlcv_daily_revisions').fetchone()[0]==0


@pytest.mark.parametrize('mutate,reason',[
    (lambda d:d['h'].__setitem__(0,99),'INVALID_OHLCV_QUARANTINED'),
    (lambda d:d['t'].__setitem__(0,None),'MISSING_OR_INVALID_BAR_TIMESTAMP'),
    (lambda d:d['c'].__setitem__(0,float('inf')),'INVALID_OHLCV_QUARANTINED'),
    (lambda d:d['v'].__setitem__(0,-1),'INVALID_OHLCV_QUARANTINED'),
])
def test_isolated_bad_values_excluded_not_zero(mutate,reason):
    payload=data(['NAN','SYM']);mutate(payload)
    items=w.unpack(dict(symbols=['NAN','SYM'],date=DAY),dict(http=200,data=payload))
    assert items[0][1] is None and items[0][2]==reason
    assert items[1][1]['close']==101


@pytest.mark.parametrize('kind',['identity','arrays','date'])
def test_systemic_integrity_stops(kind):
    payload=data(['NAN'])
    if kind=='identity':payload['symbol']=['OTHER']
    if kind=='arrays':payload['h']=[]
    if kind=='date':payload['t']=[1]
    with pytest.raises(RuntimeError):
        w.unpack(dict(symbols=['NAN'],date=DAY),dict(http=200,data=payload))


def test_mapping_no_data_and_absent_are_distinct():
    req=dict(symbols=['NAN'],date=DAY)
    assert w.unpack(req,dict(http=404,data=dict(s='error',errmsg='symbol not found')))[0][2].startswith('EXPLICIT_MAPPING')
    assert w.unpack(req,dict(http=200,data=dict(s='no_data')))[0][2]=='REQUEST_SCOPED_NO_DATA'
    assert w.unpack(req,dict(http=200,data=data([])))[0][2]=='BULK_SYMBOL_ABSENT_UNASSESSED'


def test_single_symbol_bulk_candle_response_without_symbol_column():
    payload=data(['SPY']);payload.pop('symbol')
    req=dict(symbols=['SPY'],date=DAY)
    assert w.unpack(req,dict(http=203,data=payload))[0][0]=='SPY'
    assert w.unpack(req,dict(http=203,data=payload))[0][1]['date']==DAY
    assert 'symbol' not in payload  # raw capture remains unchanged
    with pytest.raises(RuntimeError,match='BULK_ARRAY_INTEGRITY'):
        w.unpack(dict(symbols=['SPY','SYM'],date=DAY),dict(http=203,data=payload))


def test_partial_guard_stop_resume_keeps_cumulative_insert_and_csv_proofs(tmp_path,monkeypatch):
    dbpath,old=setup(tmp_path);monkeypatch.setattr(w,'token',lambda r:'TEST_NOT_REAL')
    evidence=tmp_path/'evidence';calls=[]
    def stop_after_second_receipt(root):
        if len(calls)==2:raise RuntimeError('COMPETING_WRITER_PID_TEST')
    with pytest.raises(RuntimeError,match='COMPETING_WRITER'):
        w.refresh(tmp_path,DAY,['NAN','SPY','SYM'],evidence,4,execute=True,
                  transport=fake_transport(calls),guard_fn=stop_after_second_receipt)
    stopped=json.loads((evidence/'REPORT.json').read_text())
    assert stopped['inserted_rows']==1 and len(stopped['csv_append_audit'])==1
    result=w.refresh(tmp_path,DAY,['NAN','SPY','SYM'],evidence,4,execute=True,saved_only=True,guard_fn=lambda r:None)
    assert result['inserted_rows']==3 and result['inserted_rows_this_attempt']==2
    assert result['reserved_credits']==3 and result['provider_calls']==0 and len(calls)==2
    assert len(result['csv_append_audit'])==3 and result['status']=='COMPLETE'
    assert (tmp_path/'data/daily/SPY.csv').read_bytes().startswith(old)


def test_partial_completion_continues_good_rows(tmp_path,monkeypatch):
    setup(tmp_path);monkeypatch.setattr(w,'token',lambda r:'TEST_NOT_REAL')
    result=w.refresh(tmp_path,DAY,['NAN','SPY','SYM'],tmp_path/'evidence',4,execute=True,
        transport=fake_transport([],lambda d:d['t'].__setitem__(0,None)),guard_fn=lambda r:None)
    assert result['status']=='COMPLETE_WITH_EXCLUSIONS'
    assert result['after']['complete_count']==2 and result['after']['missing_tickers']==['NAN']
    assert result['unexpected_missing_tickers']==[]


def test_existing_canonical_and_csv_conflicts_preserved(tmp_path,monkeypatch):
    dbpath,old=setup(tmp_path)
    HistoricalPriceDatabase(dbpath).ingest('SPY',[dict(date=DAY,open=105,high=108,low=104,close=107,volume=9)],provider='POLYGON',source_kind='TEST')
    existing=w.snapshot(dbpath,DAY,['SPY'])
    monkeypatch.setattr(w,'token',lambda r:'TEST_NOT_REAL')
    result=w.refresh(tmp_path,DAY,['NAN','SPY','SYM'],tmp_path/'evidence',4,execute=True,
                     transport=fake_transport([]),guard_fn=lambda r:None)
    assert result['status']=='COMPLETE_WITH_EXCLUSIONS'
    assert w.snapshot(dbpath,DAY,['SPY'])==existing
    assert (tmp_path/'data/daily/SPY.csv').read_bytes().startswith(old)
    assert any(x['reason']=='EXISTING_CANONICAL_CONFLICT_PRESERVED' for x in result['exclusions'])


def test_cap_resume_scope_and_uncertain_stop(tmp_path,monkeypatch):
    setup(tmp_path);monkeypatch.setattr(w,'token',lambda r:'TEST_NOT_REAL')
    evidence=tmp_path/'evidence';calls=[]
    with pytest.raises(RuntimeError,match='CUMULATIVE_CREDIT_CAP'):
        w.refresh(tmp_path,DAY,['NAN','SPY','SYM'],evidence,1,execute=True,
                  transport=fake_transport(calls),guard_fn=lambda r:None)
    assert len(calls)==1
    with pytest.raises(RuntimeError,match='RESUME_SCOPE_OR_CAP_CHANGED'):
        w.refresh(tmp_path,DAY,['NAN','SPY','SYM'],evidence,4,execute=True,guard_fn=lambda r:None)


def test_transport_uncertain_never_retried(tmp_path,monkeypatch):
    setup(tmp_path);monkeypatch.setattr(w,'token',lambda r:'TEST_NOT_REAL')
    evidence=tmp_path/'evidence'
    def broken(*a,**kw):raise TimeoutError('TEST_TIMEOUT')
    with pytest.raises(TimeoutError):
        w.refresh(tmp_path,DAY,['SPY'],evidence,1,execute=True,transport=broken,guard_fn=lambda r:None)
    result=json.loads((evidence/'REPORT.json').read_text())
    assert result['reserved_credits']==1 and len(result['uncertain_requests'])==1
    with pytest.raises(RuntimeError,match='UNCERTAIN_REQUEST_NO_AUTOMATIC_RETRY'):
        w.refresh(tmp_path,DAY,['SPY'],evidence,1,execute=True,transport=broken,guard_fn=lambda r:None)


def test_csv_same_session_different_price_is_untouched(tmp_path):
    path=tmp_path/'NAN.csv'
    old=b'date,open,high,low,close,volume\n2026-11-27,90,92,89,91,50\n'
    path.write_bytes(old)
    reason,audit=w.append_csv(path,dict(date=DAY,open=100,high=102,low=98,close=101,volume=10))
    assert reason=='EXISTING_CSV_CONFLICT_PRESERVED' and audit is None
    assert path.read_bytes()==old


def test_holiday_and_future_session_rejected():
    with pytest.raises(RuntimeError,match='NOT_A_COMPLETED_XNYS_SESSION'):w.validate_session('2026-11-26')
    with pytest.raises(RuntimeError,match='NOT_A_COMPLETED_XNYS_SESSION'):w.validate_session('2099-11-27')
    w.validate_session(DAY)  # half-day remains a valid completed session


def test_weekly_source_has_explicit_separate_price_stage():
    source=(Path(w.__file__).with_name('phantom_weekly_maintenance.py')).read_text()
    assert "'--execute-prices'" in source and "'--price-credit-cap'" in source
    assert "result['daily_prices']" in source and "'NEEDS_PRICE_REFRESH'" in source
    assert "'NOT_AUTHORISED'" in source


def test_changed_receipt_is_not_reused(tmp_path,monkeypatch):
    setup(tmp_path);monkeypatch.setattr(w,'token',lambda r:'TEST_NOT_REAL')
    evidence=tmp_path/'evidence'
    w.refresh(tmp_path,DAY,['SPY'],evidence,1,execute=True,transport=fake_transport([]),guard_fn=lambda r:None)
    receipt=next((evidence/'raw').glob('*.json'))
    receipt.write_text('{}')
    with pytest.raises(RuntimeError,match='MISSING_OR_CHANGED_SAVED_RECEIPT'):
        w.refresh(tmp_path,DAY,['SPY'],evidence,1,execute=True,saved_only=True,guard_fn=lambda r:None)


def test_writer_guard_runs_before_creds_or_reservation(tmp_path,monkeypatch):
    setup(tmp_path)
    monkeypatch.setattr(w,'token',lambda r:pytest.fail('token not permitted'))
    def busy(root):raise RuntimeError('COMPETING_WRITER_PID_TEST')
    with pytest.raises(RuntimeError,match='COMPETING_WRITER'):
        w.refresh(tmp_path,DAY,['SPY'],tmp_path/'evidence',1,execute=True,guard_fn=busy)
    assert not (tmp_path/'evidence').exists()


@pytest.mark.parametrize('charge',[None,'invalid','nan','2'])
def test_uncertain_header_cannot_be_bypassed_on_resume(tmp_path,monkeypatch,charge):
    setup(tmp_path);monkeypatch.setattr(w,'token',lambda r:'TEST_NOT_REAL')
    evidence=tmp_path/'evidence'
    def bad(*args,**kwargs):
        response=Response(['SPY'])
        if charge is None:response.headers.pop('x-api-ratelimit-consumed')
        else:response.headers['x-api-ratelimit-consumed']=charge
        return response
    with pytest.raises(RuntimeError,match='UNCERTAIN_PROVIDER_CHARGE'):
        w.refresh(tmp_path,DAY,['SPY'],evidence,1,execute=True,transport=bad,guard_fn=lambda r:None)
    saved=json.loads((evidence/'REPORT.json').read_text())
    assert saved['status']=='STOPPED_PARTIAL' and len(saved['uncertain_charge_receipts'])==1
    with pytest.raises(RuntimeError,match='UNRESOLVED_PROVIDER_CHARGE_NO_RESUME'):
        w.refresh(tmp_path,DAY,['SPY'],evidence,1,execute=True,saved_only=True,guard_fn=lambda r:None)


def test_windows_redirector_not_competing_but_other_jobs_are():
    processes=[dict(ProcessId=1,ParentProcessId=10,CommandLine='"C:/venv/python.exe" -B weekly_price_refresh.py --session 2026-11-27'),
               dict(ProcessId=2,ParentProcessId=1,CommandLine='"C:/base/python.exe" -B weekly_price_refresh.py --session 2026-11-27'),
               dict(ProcessId=3,ParentProcessId=10,CommandLine='python.exe intelligent_orchestrator.py --evening'),
               dict(ProcessId=4,ParentProcessId=10,CommandLine='python.exe weekly_price_refresh.py --session 2026-11-20'),
               dict(ProcessId=5,ParentProcessId=10,CommandLine='python.exe -m pytest tests/test_morning_gate_authority.py')]
    assert w.competing_writers(processes,2)==[3,4]
