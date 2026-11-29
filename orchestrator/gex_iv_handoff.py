"""Bounded local IV finalization after the completed-session GEX producer.

GEX and IV have separate completion receipts. No provider, global queue drain,
raw-Greek rewrite or vendor overwrite is authorised by this handoff.
"""
from contextlib import closing
from pathlib import Path
import sqlite3
import shutil

from scripts.phantom_maintenance import drain_pending
from scripts.phantom_greek_assessment import assess_session


def finalize_reference_iv(root: Path, session: str) -> dict:
    phantom=root/'data/phantom/phantom_history.db'
    cache=root/'data/cache/iv_history_cache.db'
    targets=[('SPY',session),('QQQ',session)]
    result={'contract_version':'gex-iv-handoff-v1','scope':targets,'provider_calls':0,
            'authority':'ADVISORY_ONLY','status':'RUNNING','pending_pairs':[]}
    try:
        if shutil.disk_usage(root).free < 15*1024**3:
            raise RuntimeError('IV_HANDOFF_DISK_BELOW_15_GIB')
        # New projection rows need the same current qualification used by the
        # cache owner. Assessment is additive/audited, never a vendor rewrite.
        result['assessment']=assess_session(phantom,session,['SPY','QQQ'],max_rows=20000)
        if result['assessment']['coverage']['unassessed_rows']:
            raise RuntimeError('IV_HANDOFF_ASSESSMENT_REMAINDER')
        # Repair a lost derived receipt locally, without treating a queue label
        # as coverage proof. Never reset a preserved vendor conflict.
        with closing(sqlite3.connect(phantom.resolve().as_uri()+'?mode=ro',uri=True,timeout=15)) as conn:
            has_surface=conn.execute("SELECT 1 FROM sqlite_master WHERE name='iv_surface_history'").fetchone()
            lost=[]
            for ticker,day in targets:
                q=conn.execute('SELECT status FROM phantom_maintenance_pairs WHERE ticker=? AND quote_date=?',(ticker,day)).fetchone()
                if q is None or q[0]!='COMPLETE':
                    continue
                surface=has_surface and conn.execute('SELECT 1 FROM iv_surface_history WHERE ticker=? AND quote_date=? LIMIT 1',(ticker,day)).fetchone()
                cached=False
                if cache.is_file():
                    with closing(sqlite3.connect(cache.resolve().as_uri()+'?mode=ro',uri=True,timeout=15)) as cache_conn:
                        if cache_conn.execute("SELECT 1 FROM sqlite_master WHERE name='iv_history'").fetchone():
                            cached=cache_conn.execute('SELECT 1 FROM iv_history WHERE ticker=? AND sample_date=? AND atm_iv IS NOT NULL',(ticker,day)).fetchone()
                if not surface or not cached:
                    lost.append((ticker,day))
        if lost:
            with closing(sqlite3.connect(phantom,timeout=15)) as conn:
                with conn:
                    conn.executemany("UPDATE phantom_maintenance_pairs SET status='PENDING_IV',last_error='DERIVED_RECEIPT_MISSING_REBUILD_FROM_SAVED' WHERE ticker=? AND quote_date=? AND status='COMPLETE'",lost)
            result['missing_receipts_requeued']=lost
        # drain_pending owns the existing two-store commit/receipt protocol and
        # vendor protection. The explicit scope never consumes an older pair.
        result['drain']=drain_pending(phantom,cache,max_pairs=2,only_pairs=targets)
        with closing(sqlite3.connect(phantom.resolve().as_uri()+'?mode=ro',uri=True,timeout=15)) as conn:
            conn.row_factory=sqlite3.Row
            rows=[]
            for ticker,day in targets:
                row=conn.execute('SELECT * FROM phantom_maintenance_pairs WHERE ticker=? AND quote_date=?',(ticker,day)).fetchone()
                if row is None:
                    raise RuntimeError('MISSING_IV_QUEUE_RECEIPT: '+ticker+'/'+day)
                rows.append(dict(row))
            result['queue_receipts']=rows
            result['pending_pairs']=[(r['ticker'],r['quote_date']) for r in rows if r['status']=='PENDING_IV']
            for r in rows:
                if r['status'] not in ('COMPLETE','IV_UNAVAILABLE','IV_CONFLICT'):
                    raise RuntimeError('IV_WORK_NOT_TERMINAL: '+r['ticker']+'/'+r['status'])
        # COMPLETE must be backed by actual cache + surface receipts, not just
        # an old queue label. Known unavailable/conflicting evidence stays so.
        with closing(sqlite3.connect(cache.resolve().as_uri()+'?mode=ro',uri=True,timeout=15)) as conn:
            for r in rows:
                if r['status']=='COMPLETE' and conn.execute('SELECT 1 FROM iv_history WHERE ticker=? AND sample_date=? AND atm_iv IS NOT NULL',(r['ticker'],session)).fetchone() is None:
                    raise RuntimeError('MISSING_IV_CACHE_RECEIPT: '+r['ticker'])
        with closing(sqlite3.connect(phantom.resolve().as_uri()+'?mode=ro',uri=True,timeout=15)) as conn:
            for r in rows:
                if r['status']=='COMPLETE' and conn.execute('SELECT 1 FROM iv_surface_history WHERE ticker=? AND quote_date=? LIMIT 1',(r['ticker'],session)).fetchone() is None:
                    raise RuntimeError('MISSING_IV_SURFACE_RECEIPT: '+r['ticker'])
        result['status']='COMPLETE_WITH_EXCLUSIONS' if any(r['status']!='COMPLETE' for r in rows) else 'COMPLETE'
        result['warnings']=[dict(ticker=r['ticker'],status=r['status'],reason=r.get('last_error')) for r in rows if r['status']!='COMPLETE']
    except Exception as error:
        result.update(status='STOPPED_PARTIAL',error=str(error),retry='LOCAL_SAVED_DATA_ONLY')
        result['partial']=getattr(error,'drain_report',{})
    return result
