"""Local SQLite WAL fixtures only; no providers or pipeline."""
import json
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
import pytest
from scripts import publish_monetisation_clock as clock

def fixture(tmp_path, selected=True):
    run=tmp_path/'TEST';source=run/'intelligence_lab/evening_clock_source_TEST.json'
    source.parent.mkdir(parents=True)
    source.write_text(json.dumps({'run_id':'TEST','rows':[{'ticker':'XYZ',
        'contract_symbol':'XYZ261218C00100000','bar_data_asof':'2026-11-24'}]}))
    db=tmp_path/'quotes.sqlite'
    with sqlite3.connect(db) as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('CREATE TABLE chain_snapshots(ticker TEXT,option_symbol TEXT,quote_date TEXT,bid REAL,ask REAL,bid_size REAL,ask_size REAL,updated_ts INTEGER,created_at_utc TEXT,PRIMARY KEY(ticker,quote_date,option_symbol))')
        quote=('XYZ','XYZ261218C00100000','2026-11-20',3.8,4.,10,10,
            int(datetime(2026,11,20,21,tzinfo=timezone.utc).timestamp()),'2026-11-20T22:00:00Z')
        if selected:c.execute('INSERT INTO chain_snapshots VALUES(?,?,?,?,?,?,?,?,?)',quote)
        c.execute('INSERT INTO chain_snapshots VALUES(?,?,?,?,?,?,?,?,?)',('OTHER',*quote[1:]))
    return run,db,source,quote

def run_clock(run,db):
    return clock.publish_saved_clock(run,db,as_of=date(2026,11,24),
        decision_cutoff=datetime(2026,11,25,7,tzinfo=timezone.utc),source_kind='evening')

def mutate_during_measurement(monkeypatch,action):
    original=clock.measure_contract_history;done=False
    def measure(*args,**kwargs):
        nonlocal done
        if not done:action();done=True
        return original(*args,**kwargs)
    monkeypatch.setattr(clock,'measure_contract_history',measure)

def test_unrelated_wal_write_does_not_invalidate_selected_snapshot(tmp_path,monkeypatch):
    run,db,source,_=fixture(tmp_path);saved=source.read_bytes()
    def action():
        with sqlite3.connect(db) as c:c.execute("UPDATE chain_snapshots SET bid=2 WHERE ticker='OTHER'")
    mutate_during_measurement(monkeypatch,action)
    packet=run_clock(run,db)
    assert packet['sources_unchanged'] and packet['selected_quote_checks']==1
    assert packet['source_integrity_basis'].startswith('STABLE_READ_TRANSACTION')
    assert source.read_bytes()==saved

@pytest.mark.parametrize('operation',['update','delete','insert'])
def test_relevant_quote_changes_still_fail_closed(tmp_path,monkeypatch,operation):
    run,db,_,quote=fixture(tmp_path,selected=operation!='insert')
    def action():
        with sqlite3.connect(db) as c:
            if operation=='update':c.execute("UPDATE chain_snapshots SET bid=2 WHERE ticker='XYZ'")
            elif operation=='delete':c.execute("DELETE FROM chain_snapshots WHERE ticker='XYZ'")
            else:c.execute('INSERT INTO chain_snapshots VALUES(?,?,?,?,?,?,?,?,?)',quote)
    mutate_during_measurement(monkeypatch,action)
    with pytest.raises(ValueError,match='SELECTED_QUOTE_ROWS_CHANGED'):
        run_clock(run,db)

def test_source_file_change_still_fails_closed(tmp_path,monkeypatch):
    run,db,source,_=fixture(tmp_path)
    mutate_during_measurement(monkeypatch,lambda:source.write_text(source.read_text()+'\n'))
    with pytest.raises(ValueError,match='SOURCE_CHANGED_DURING_MEASUREMENT'):
        run_clock(run,db)

def test_physical_metadata_churn_without_row_changes_is_disclosed(tmp_path,monkeypatch):
    run,db,source,_=fixture(tmp_path)
    original=clock._metadata;counts={}
    def metadata(p):
        result=original(p)
        counts[str(p)]=counts.get(str(p),0)+1
        if result and Path(p)!=source and counts[str(p)]>1:
            result={**result,'mtime_ns':result['mtime_ns']+1}
        return result
    monkeypatch.setattr(clock,'_metadata',metadata)
    packet=run_clock(run,db)
    assert packet['sources_unchanged'] and not packet['database_physical_files_unchanged']
