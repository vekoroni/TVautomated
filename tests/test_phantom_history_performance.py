"""Exact assessment semantics and timeout-durable timings; offline fixtures only."""
import json
import sqlite3
from contextlib import contextmanager
import pytest
from scripts import phantom_greek_assessment as assessment
from scripts.phantom_database import scoring_assessed_history
from tests.test_phantom_greek_assessment import setup_db, row


def test_assessment_driven_read_matches_owner_and_avoids_raw_history_loop(tmp_path):
    db,path,raw=setup_db(tmp_path)
    with sqlite3.connect(path) as conn:
        assessment.ensure_schema(conn)
        assessment.assess_and_store(conn,[raw])
    db.upsert_chain_rows([row(option_symbol='UNASSESSED',quote_date='2026-10-20'),
                          row(option_symbol='FUTURE',quote_date='2026-11-30')])
    with sqlite3.connect(path) as conn:
        statements=[];conn.set_trace_callback(statements.append)
        expected=assessment.assessed_history_rows(conn,'NAN','2026-11-27')
        actual=scoring_assessed_history(conn,'NAN','2026-11-27')
        assert actual==expected
        sql=next(s for s in statements if 'CROSS JOIN' in s)
        plan=conn.execute('EXPLAIN QUERY PLAN '+sql).fetchall()
        assert 'SEARCH a ' in plan[0][3]
        assert 'SEARCH c ' in plan[1][3]
        conn.execute("UPDATE chain_snapshots SET ask=ask+1 WHERE option_symbol=?",(raw['option_symbol'],))
        assert scoring_assessed_history(conn,'NAN','2026-11-27')==assessment.assessed_history_rows(conn,'NAN','2026-11-27')


def test_preload_reads_qualified_history_once_and_reports_progress(tmp_path):
    db,path,raw=setup_db(tmp_path)
    with sqlite3.connect(path) as conn:
        assessment.ensure_schema(conn);assessment.assess_and_store(conn,[raw])
    db.ensure_scoring_index(min_free_gib=0)
    statements=[];original=db.read_connection
    @contextmanager
    def traced():
        with original() as conn:
            conn.set_trace_callback(statements.append)
            yield conn
    db.read_connection=traced
    progress=[];db.preload_tickers(['NAN'],as_of='2026-11-27',progress=progress.append)
    assert len(progress)==1 and progress[0]['completed']==progress[0]['total']==1
    histories=[s for s in statements if 'iv BETWEEN 0.01 AND 5.0' in s]
    assert len(histories)==1
    assert db.historical_iv_values('NAN')


def test_timings_survive_failed_stage_and_append_attempts(tmp_path):
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
    from phantom_engine import StageTimings
    path=tmp_path/'timings.jsonl';timing=StageTimings(path)
    with timing.stage('good'):pass
    with pytest.raises(ValueError):
        with timing.stage('bad'):raise ValueError('test')
    with StageTimings(path).stage('next_attempt'):pass
    events=[json.loads(line) for line in path.read_text().splitlines()]
    assert [(x['stage'],x['event']) for x in events]==[
        ('good','START'),('good','COMPLETE'),('bad','START'),('bad','FAILED'),
        ('next_attempt','START'),('next_attempt','COMPLETE')]
    assert events[3]['error']=='ValueError'
    assert len({x['attempt'] for x in events})==2


def test_run_emits_stage_receipt_without_granting_authority(tmp_path,monkeypatch):
    import sys
    from pathlib import Path
    import pandas as pd
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
    import phantom_engine as engine
    db,path,raw=setup_db(tmp_path)
    run='20261129_fixture';folder=tmp_path/'data/output/runs'/run
    folder.mkdir(parents=True)
    (folder/'run_meta.json').write_text(json.dumps({'session_date':'2026-11-27'}))
    source=tmp_path/'input.csv';pd.DataFrame([{'ticker':'NAN','options_score':62}]).to_csv(source,index=False)
    monkeypatch.setattr(engine,'capture_candidates',lambda *a,**kw:{'status':'FAILED_TEST_CAPTURE'})
    summary=engine.run_phantom(source,tmp_path/'out.csv',run,path,tmp_path)
    assert summary['promotions_enabled'] is False and summary['promoted_count']==0
    assert summary['rows_processed']==1
    assert {'initialise_and_input','scoring_index','candidate_capture','history_preload',
            'score_rows','write_scores','write_csv','write_audit'}<=set(summary['stage_seconds'])
    events=[json.loads(line) for line in Path(summary['stage_timings_path']).read_text().splitlines()]
    assert any(e['event']=='TICKER_COMPLETE' for e in events)
    assert all(e.get('elapsed_seconds',0)>=0 for e in events)
