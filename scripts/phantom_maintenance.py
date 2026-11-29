"""Incremental local Greek completion and durable IV-work receipts.

No provider calls. Raw ingestion and these receipts share the caller transaction.
IV work is drained only after that transaction commits. Failed IV work remains
pending and visible rather than being mistaken for completed maintenance.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import shutil
import sqlite3

try:
    from .phantom_option_quality import quote_assessment
    from .options_db_writer import ensure_computed_greeks_schema, upsert_greek_records, hydrate_chain_snapshots
    from .phantom_compute_historical_greeks import compute_record
except ImportError:
    from phantom_option_quality import quote_assessment
    from options_db_writer import ensure_computed_greeks_schema, upsert_greek_records, hydrate_chain_snapshots
    from phantom_compute_historical_greeks import compute_record

GREEKS = ('iv','delta','gamma','theta','vega')
KEY = ('ticker','quote_date','option_symbol')
MODEL_RATE = 0.045
RATE_POLICY = 'FIXED_MODEL_ASSUMPTION_NOT_HISTORICAL_RATE_OBSERVATION'
COMPUTE_POLICY_VERSION = 'QUALIFIED_QUOTE_BS_V2'

def now():
    return datetime.now(timezone.utc).isoformat()

def finite(value):
    try:
        return value is not None and math.isfinite(float(value))
    except (ValueError,TypeError):
        return False

def ensure_schema(c):
    ensure_computed_greeks_schema(c)
    c.execute('''CREATE TABLE IF NOT EXISTS phantom_row_lineage(
       ticker TEXT NOT NULL,quote_date TEXT NOT NULL,option_symbol TEXT NOT NULL,
       input_hash TEXT NOT NULL,field_sources_json TEXT NOT NULL,
       underlying_quality TEXT NOT NULL,rate_policy TEXT,updated_at_utc TEXT NOT NULL,
       PRIMARY KEY(ticker,quote_date,option_symbol))''')
    c.execute('''CREATE TABLE IF NOT EXISTS phantom_maintenance_pairs(
       ticker TEXT NOT NULL,quote_date TEXT NOT NULL,status TEXT NOT NULL,
       updated_at_utc TEXT NOT NULL,last_error TEXT,attempts INTEGER NOT NULL DEFAULT 0,
       PRIMARY KEY(ticker,quote_date))''')
    c.execute('CREATE INDEX IF NOT EXISTS idx_phantom_maintenance_status ON phantom_maintenance_pairs(status,quote_date,ticker)')
    c.execute('''CREATE TABLE IF NOT EXISTS phantom_pair_health(ticker TEXT,quote_date TEXT,
       chain_rows INTEGER,needs_greeks INTEGER,incomplete_greeks INTEGER,missing_underlying INTEGER,
       updated_at_utc TEXT,PRIMARY KEY(ticker,quote_date))''')
    c.execute('''CREATE TABLE IF NOT EXISTS phantom_computed_invalidation_audit(
       id INTEGER PRIMARY KEY,ticker TEXT,quote_date TEXT,option_symbol TEXT,
       old_input_hash TEXT,new_input_hash TEXT,preimage_json TEXT NOT NULL,
       invalidated_fields_json TEXT NOT NULL,created_at_utc TEXT NOT NULL)''')

def _row(c, key):
    cur=c.execute('SELECT * FROM chain_snapshots WHERE ticker=? AND quote_date=? AND option_symbol=?',key)
    row=cur.fetchone()
    return dict(zip([d[0] for d in cur.description],row)) if row is not None else None

def input_field_sources(incoming):
    try:
        raw=json.loads(incoming.get('raw_json') or '{}')
    except (TypeError,ValueError):
        raw={}
    if not isinstance(raw,dict): raw={}
    provider=str(incoming.get('source') or '').upper()
    vendor=provider in {'MARKETDATA','MARKETDATA.APP','MARKETDATA_OPTIONS_QUOTES','MARKETDATA_CACHED'}
    result={}
    for name in GREEKS:
        hint=str(incoming.get(name+'_source') or raw.get(name+'_source') or
           (raw.get('implied_vol_source') if name=='iv' else '') or
           incoming.get('greeks_source') or raw.get('greeks_source') or '').upper()
        if any(token in hint for token in ('COMPUTED','BSM','SOLVED','BLACK_SCHOLES')):
            result[name]='COMPUTED_BS'
        elif hint and 'VENDOR' not in hint and not hint.startswith('MARKETDATA'):
            result[name]=hint
        else:
            result[name]='MARKETDATA_VENDOR' if vendor else 'PROVIDER_UNVERIFIED'
    return result

def complete_greeks_and_queue_iv(c, rows):
    """Complete only exact written contracts; preserve existing measured values."""
    if not rows:
        return {'changed':0,'computed':0}
    ensure_schema(c)
    changed=computed=0
    touched=set()
    for incoming in rows:
        key=tuple(incoming[k] for k in KEY)
        row=_row(c,key)
        if row is None:
            raise ValueError('Maintenance cannot invent a missing chain identity')
        signature={k:row.get(k) for k in (*KEY,'underlying_price','strike','dte','side','bid','ask','mid','last','source','updated_ts','underlying_updated_ts')}
        signature['policy_version']=COMPUTE_POLICY_VERSION
        signature['model_inputs']={'risk_free_rate':MODEL_RATE,'dividend_yield':0.0,
                                   'exercise_model':'EUROPEAN_BS','rate_policy':RATE_POLICY}
        signature['incoming_greeks']={k:incoming.get(k) for k in GREEKS}
        incoming_sources=input_field_sources(incoming)
        signature['field_sources']=incoming_sources
        digest=hashlib.sha256(json.dumps(signature,sort_keys=True,default=str,allow_nan=True).encode()).hexdigest()
        prior=c.execute('SELECT input_hash,field_sources_json FROM phantom_row_lineage WHERE ticker=? AND quote_date=? AND option_symbol=?',key).fetchone()
        if prior and prior[0]==digest:
            continue
        vendor=str(incoming.get('source') or '').upper() in {'MARKETDATA','MARKETDATA.APP','MARKETDATA_OPTIONS_QUOTES','MARKETDATA_CACHED'}
        sources=json.loads(prior[1]) if prior else {}
        # A raw quote upsert preserves old numerics via COALESCE. Only positively
        # identified computed fields may be invalidated; vendor/unknown stays.
        stale=[]
        for name in GREEKS:
            incoming_computed = finite(incoming.get(name)) and incoming_sources[name]=='COMPUTED_BS'
            origin=str(incoming_sources[name] if incoming_computed else sources.get(name) or row.get('greeks_source') or '').upper()
            is_computed=any(token in origin for token in ('COMPUTED','BSM','SOLVED','BLACK_SCHOLES'))
            if is_computed and (not finite(incoming.get(name)) or incoming_computed) and finite(row.get(name)):
                stale.append(name)
        if stale:
            history=c.execute('SELECT * FROM options_greeks_history WHERE ticker=? AND snapshot_date=? AND contract_symbol=?',key)
            old=history.fetchone()
            saved_history=dict(zip([d[0] for d in history.description],old)) if old else None
            preimage={'chain':row,'field_sources':sources,'computed_history':saved_history}
            c.execute('''INSERT INTO phantom_computed_invalidation_audit
              (ticker,quote_date,option_symbol,old_input_hash,new_input_hash,preimage_json,invalidated_fields_json,created_at_utc)
              VALUES(?,?,?,?,?,?,?,?)''',(*key,prior[0] if prior else None,digest,
              json.dumps(preimage,sort_keys=True,default=str),json.dumps(stale),now()))
            c.execute('UPDATE chain_snapshots SET '+','.join(name+'=NULL' for name in stale)+
                      ',greeks_quality=NULL WHERE ticker=? AND quote_date=? AND option_symbol=?',key)
            for name in stale:
                row[name]=None
                sources.pop(name,None)
        for name in GREEKS:
            if finite(incoming.get(name)) and name not in stale:
                sources[name]=incoming_sources[name]
            elif finite(row.get(name)):
                sources.setdefault(name,str(row.get('greeks_source') or 'EXISTING_UNVERIFIED'))
        missing=[name for name in GREEKS if not finite(row.get(name))]
        if missing:
            protected=[name for name in GREEKS if finite(row.get(name))]
            if protected:
                # Do not splice a newly solved IV/Greeks vector into protected
                # vendor or unverified measurements from another model/mark.
                mark,_,flags=quote_assessment(row)
                quality='UNASSESSED_MIXED_PROTECTED_GREEKS'
                if mark is None:
                    quality+=';'+ ';'.join(flags)
                c.execute('UPDATE chain_snapshots SET greeks_quality=? WHERE ticker=? AND quote_date=? AND option_symbol=?',(quality,*key))
                if stale:
                    c.execute("UPDATE options_greeks_history SET quality_status='STALE_INPUTS_PROTECTED_FIELDS' WHERE ticker=? AND snapshot_date=? AND contract_symbol=?",key)
            else:
                record=compute_record(row,MODEL_RATE)
                record['quality_flags']=';'.join(filter(None,[record.get('quality_flags'),RATE_POLICY]))
                upsert_greek_records(c,[record])
                hydrate_chain_snapshots(c,[record])
                computed+=1
                if str(record.get('quality_status','')).startswith('OK'):
                    for name in missing:
                        if finite(record.get(name)):
                            sources[name]='COMPUTED_BS'
        values=set(sources.values())
        label=next(iter(values)) if len(values)==1 else 'MIXED_FIELD_SOURCES' if values else None
        if label:
            c.execute('UPDATE chain_snapshots SET greeks_source=? WHERE ticker=? AND quote_date=? AND option_symbol=?',(label,*key))
        if all(finite(incoming.get(g)) and incoming_sources[g]=='MARKETDATA_VENDOR' for g in GREEKS):
            c.execute("UPDATE chain_snapshots SET greeks_quality='VENDOR_COMPLETE',greeks_updated_at_utc=? WHERE ticker=? AND quote_date=? AND option_symbol=?",(now(),*key))
        underlying='PRESENT' if finite(row.get('underlying_price')) and float(row['underlying_price'])>0 else 'MISSING_OR_INVALID_NOT_FILLED'
        c.execute('''INSERT INTO phantom_row_lineage VALUES(?,?,?,?,?,?,?,?)
          ON CONFLICT(ticker,quote_date,option_symbol) DO UPDATE SET input_hash=excluded.input_hash,
          field_sources_json=excluded.field_sources_json,underlying_quality=excluded.underlying_quality,
          rate_policy=excluded.rate_policy,updated_at_utc=excluded.updated_at_utc''',
          (*key,digest,json.dumps(sources,sort_keys=True),underlying,RATE_POLICY if missing else None,now()))
        c.execute('''INSERT INTO phantom_maintenance_pairs(ticker,quote_date,status,updated_at_utc)
          VALUES(?,?,'PENDING_IV',?) ON CONFLICT(ticker,quote_date) DO UPDATE SET
          status='PENDING_IV',updated_at_utc=excluded.updated_at_utc,last_error=NULL''',(*key[:2],now()))
        changed+=1
        touched.add(key[:2])
    for ticker,day in touched:
        refresh_pair_health(c,ticker,day)
    # Complete assessment is independent of protected raw fields. Never splice
    # computed IV into a vendor vector; persist a separate coherent result.
    from scripts.phantom_greek_assessment import assess_and_store,FIELDS
    exact=[]
    for incoming in rows:
        cur=c.execute('SELECT '+','.join(FIELDS)+' FROM chain_snapshots WHERE ticker=? AND quote_date=? AND option_symbol=?',tuple(incoming[k] for k in KEY))
        values=cur.fetchone()
        if values is not None:exact.append(dict(zip(FIELDS,values)))
    assessment=assess_and_store(c,exact)
    if assessment['changed']:
        for t,d in sorted({(r['ticker'],r['quote_date']) for r in exact}):
            c.execute('''INSERT INTO phantom_maintenance_pairs(ticker,quote_date,status,updated_at_utc)
               VALUES(?,?,'PENDING_IV',?) ON CONFLICT(ticker,quote_date) DO UPDATE SET
               status='PENDING_IV',updated_at_utc=excluded.updated_at_utc
               WHERE phantom_maintenance_pairs.status!='IV_CONFLICT' ''',(t,d,now()))
    return {'changed':changed,'computed':computed}

def refresh_pair_health(c,ticker,day):
    counts=c.execute('''SELECT COUNT(*),
      COALESCE(SUM((c.iv IS NULL OR c.delta IS NULL OR c.gamma IS NULL OR c.theta IS NULL OR c.vega IS NULL)
                    AND g.contract_symbol IS NULL),0),
      COALESCE(SUM(c.iv IS NULL OR c.delta IS NULL OR c.gamma IS NULL OR c.theta IS NULL OR c.vega IS NULL),0),
      COALESCE(SUM(c.underlying_price IS NULL OR c.underlying_price<=0),0)
      FROM chain_snapshots c LEFT JOIN options_greeks_history g
       ON g.ticker=c.ticker AND g.snapshot_date=c.quote_date AND g.contract_symbol=c.option_symbol
      WHERE c.ticker=? AND c.quote_date=?''',(ticker,day)).fetchone()
    c.execute('''INSERT INTO phantom_pair_health VALUES(?,?,?,?,?,?,?)
      ON CONFLICT(ticker,quote_date) DO UPDATE SET chain_rows=excluded.chain_rows,
      needs_greeks=excluded.needs_greeks,incomplete_greeks=excluded.incomplete_greeks,
      missing_underlying=excluded.missing_underlying,updated_at_utc=excluded.updated_at_utc''',
      (ticker,day,*counts,now()))

def session_health(db_path,day,tickers):
    """Indexed coverage plus persisted per-pair Greek counts; never scan history."""
    path=Path(db_path)
    if not path.is_file():
        return {'state':'MISSING','latest':None,'lag_sessions':None}
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=30) as c:
        has_health=c.execute("SELECT 1 FROM sqlite_master WHERE name='phantom_pair_health'").fetchone()
        has_queue=c.execute("SELECT 1 FROM sqlite_master WHERE name='phantom_maintenance_pairs'").fetchone()
        has_audit=c.execute("SELECT 1 FROM sqlite_master WHERE name='backfill_audit'").fetchone()
        no_data={r[0] for r in c.execute("SELECT ticker FROM backfill_audit WHERE quote_date=? AND status='NO_DATA'",(day,))} if has_audit else set()
        present=missing=unassessed=needs=incomplete=resolved_no_data=0
        for ticker in sorted(set(tickers)):
            exists=c.execute('SELECT 1 FROM chain_snapshots WHERE ticker=? AND quote_date=? LIMIT 1',(ticker,day)).fetchone()
            if not exists:
                if ticker in no_data: resolved_no_data+=1
                else: missing+=1
                continue
            present+=1
            h=c.execute('SELECT needs_greeks,incomplete_greeks FROM phantom_pair_health WHERE ticker=? AND quote_date=?',(ticker,day)).fetchone() if has_health else None
            if h is None:
                unassessed+=1
            else:
                needs+=h[0]; incomplete+=h[1]
        pending=c.execute("SELECT COUNT(*) FROM phantom_maintenance_pairs WHERE status='PENDING_IV'").fetchone()[0] if has_queue else 0
        conflicts=c.execute("SELECT COUNT(*) FROM phantom_maintenance_pairs WHERE status='IV_CONFLICT'").fetchone()[0] if has_queue else 0
        unavailable=c.execute("SELECT COUNT(*) FROM phantom_maintenance_pairs WHERE status='IV_UNAVAILABLE' AND quote_date=?",(day,)).fetchone()[0] if has_queue else 0
        from scripts.phantom_greek_assessment import session_assessment
        assessment=session_assessment(c,day,tickers)
        raw_needs=needs
        if assessment is not None:
            needs=assessment['unassessed_rows']
            unassessed=0 if not needs else unassessed
    state='NEEDS_GREEKS' if needs else 'NEEDS_AUDIT' if unassessed else 'PENDING_IV' if pending else 'IV_CONFLICT' if conflicts else 'INCOMPLETE_COVERAGE' if missing else 'FRESH'
    return {'state':state,'latest':day,'lag_sessions':0,'expected_tickers':len(set(tickers)),
      'tickers_with_chains':present,'tickers_without_chains':missing,'audited_no_data_tickers':resolved_no_data,
      'no_data_scope':'Request-scoped result, not proof that a ticker has no listed options',
      'unassessed_ticker_sessions':unassessed,
      'needs_greeks_rows':needs if not unassessed else None,'known_needs_greeks_rows':needs,
      'known_incomplete_greek_rows':incomplete,'pending_iv_pairs':pending,'iv_unavailable_pairs':unavailable,
      'unresolved_iv_conflict_pairs':conflicts,'raw_needs_greeks_rows':raw_needs,
      'greek_assessment':assessment}

def cache_path_for(db_path):
    path=Path(db_path)
    return path.parent.parent/'cache/iv_history_cache.db' if path.parent.name=='phantom' else path.parent/'iv_history_cache.db'

def drain_pending(db_path, iv_cache_path=None, *, max_pairs=500, min_free_gib=15, only_pairs=None):
    """Finish committed IV work in bounded batches. No whole-history scan."""
    try:
        from .finalize_phantom_weekly_snapshot import derive_iv_history
    except ImportError:
        from finalize_phantom_weekly_snapshot import derive_iv_history
    db_path=Path(db_path)
    cache=Path(iv_cache_path) if iv_cache_path else cache_path_for(db_path)
    cache.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(db_path,timeout=60) as c:
        exists=c.execute("SELECT 1 FROM sqlite_master WHERE name='phantom_maintenance_pairs'").fetchone()
        if not exists:
            return {'status':'NO_PENDING_WORK','pairs':0}
        if only_pairs is None:
            pairs=c.execute("SELECT ticker,quote_date FROM phantom_maintenance_pairs WHERE status='PENDING_IV' ORDER BY quote_date,ticker LIMIT ?",(max_pairs,)).fetchall()
        else:
            selected=sorted(set((str(t),str(d)) for t,d in only_pairs))
            if not selected:
                return {'status':'NO_PENDING_WORK','pairs':0}
            if len(selected)>500:
                raise ValueError('Targeted IV drain is bounded to 500 exact pairs')
            where=' OR '.join('(ticker=? AND quote_date=?)' for _ in selected)
            values=[v for pair in selected for v in pair]
            pairs=c.execute("SELECT ticker,quote_date FROM phantom_maintenance_pairs WHERE status='PENDING_IV' AND ("+where+") ORDER BY quote_date,ticker LIMIT ?",[*values,max_pairs]).fetchall()
        if not pairs:
            return {'status':'NO_PENDING_WORK','pairs':0}
        c.execute('''CREATE TABLE IF NOT EXISTS iv_surface_history(ticker TEXT NOT NULL,quote_date TEXT NOT NULL,
          dte_bucket TEXT NOT NULL,side TEXT NOT NULL,contract_count INTEGER,atm_iv REAL,median_iv REAL,iv_entropy REAL,
          skew_25d REAL,put_call_iv_spread REAL,median_spread_pct REAL,total_open_interest INTEGER,total_volume INTEGER,
          created_at_utc TEXT,PRIMARY KEY(ticker,quote_date,dte_bucket,side))''')
    with sqlite3.connect(cache,timeout=60) as c:
        c.execute('''CREATE TABLE IF NOT EXISTS iv_history(ticker TEXT,sample_date TEXT,atm_iv REAL,source TEXT,updated_at TEXT,
          PRIMARY KEY(ticker,sample_date))''')
        c.execute('CREATE TABLE IF NOT EXISTS iv_cache_meta(ticker TEXT PRIMARY KEY,last_full_build TEXT,last_refresh TEXT)')
    groups=defaultdict(list)
    for ticker,day in pairs:
        groups[day].append(ticker)
    reports=[]
    for day,tickers in sorted(groups.items()):
        for start in range(0,len(tickers),50):
            selected=tickers[start:start+50]
            if shutil.disk_usage(db_path.parent).free < min_free_gib*1024**3:
                error=RuntimeError('IV maintenance stopped at disk reserve; pending receipts retained')
                error.drain_report={'status':'STOPPED_PARTIAL','pairs':len(pairs),
                    'reports':reports,'failed_pairs':[(t,day) for t in selected],
                    'failed_batch':{'surface_committed':False,'cache_committed':False,
                                    'queue_acknowledged':False},'error':str(error)}
                raise error
            try:
                report=derive_iv_history(db_path,cache,day,selected,execute=True)
                # Missing chains remain pending, never terminal no-data.
                if report['tickers_derived'] != len(selected):
                    error=RuntimeError('IV maintenance missing stored chains; unmatched receipts remain pending')
                    error.partial_report=report
                    raise error
            except Exception as exc:
                exc.drain_report={'status':'STOPPED_PARTIAL','pairs':len(pairs),
                    'reports':reports,'failed_batch':getattr(exc,'partial_report',{}),
                    'failed_pairs':[(t,day) for t in selected], 'error':str(exc)}
                raise
            reports.append(report)
    conflicts=[r for batch in reports for r in batch.get('conflicts',[])]
    return {'status':'FINISHED_WITH_CONFLICTS' if conflicts else 'FINISHED_BOUNDED_BATCH',
            'pairs':len(pairs),'reports':reports,'conflicts':conflicts}
