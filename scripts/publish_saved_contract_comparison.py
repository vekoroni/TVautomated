"""Reuse-only inventory adapter. Output is new; source bytes are never changed."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from contracts.contract_comparison_inventory import SCHEMA,normalize_inventory

def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(4*1024*1024),b''):h.update(block)
    return h.hexdigest()

def publish_saved_inventory(source,output,*,run_id=None,session=None,expected_tickers=None,validate_context=None):
    source=Path(source).resolve();output=Path(output).resolve()
    receipt=Path(str(output)+'.receipt.json');partial=Path(str(output)+'.partial')
    if source==output or any(p.exists() for p in (output,receipt,partial)):raise ValueError('CREATE_ONLY_OUTPUT_REQUIRED')
    if output.suffixes[-2:]!=['.jsonl','.gz']:raise ValueError('OUTPUT_MUST_BE_JSONL_GZ')
    output.parent.mkdir(parents=True,exist_ok=True)
    before=sha(source);counts=Counter();raw_digest=hashlib.sha256();iv_reasons=Counter()
    expected=set(expected_tickers) if expected_tickers is not None else None
    seen=set();outside=[];missing_sides=[];truncated=[]
    opener=gzip.open if source.suffix=='.gz' else open
    with opener(source,'rt',encoding='utf-8') as incoming, gzip.open(partial,'xt',encoding='utf-8',newline='\n',compresslevel=6) as outgoing:
        for line in incoming:
            raw=json.loads(line)
            ticker=str(raw.get('ticker') or '').strip().upper()
            if not ticker:raise ValueError('BLANK_INVENTORY_TICKER')
            if ticker in seen:raise ValueError('DUPLICATE_INVENTORY_TICKER:'+ticker)
            seen.add(ticker)
            if run_id and raw.get('run_id') not in (None,'',run_id):raise ValueError('INVENTORY_RUN_MISMATCH')
            if session and raw.get('session') not in (None,'',session):raise ValueError('INVENTORY_SESSION_MISMATCH')
            if expected is not None and ticker not in expected:
                outside.append(ticker);continue
            view=normalize_inventory(raw);counts['ticker_records']+=1
            if run_id:
                view.update(run_id=run_id,session=session,
                    publication_identity_basis='EXACT_RUN_OPTIONS_SIDECAR_AND_GOVERNED_SESSION',
                    source_record_run_id=raw.get('run_id'),source_record_session=raw.get('session'))
                # The separate tested ladder remains unchanged in its source;
                # do not duplicate it in the quote-only comparison export.
                view.pop('contracts_tested',None)
            for side in ('CALL','PUT'):
                old=raw.get('available_contracts_both_sides',{}).get(side,{}).get('contracts',[])
                new=view['available_contracts_both_sides'][side]['contracts']
                if not old:missing_sides.append({'ticker':ticker,'side':side,'state':view['available_contracts_both_sides'][side]['state']})
                if view['available_contracts_both_sides'][side]['truncated']:truncated.append({'ticker':ticker,'side':side})
                assert len(old)==len(new)
                for q,n in zip(old,new):
                    # Saved JSON must remain exactly representable, never silently sanitized.
                    original=q['raw_observation'] if q.get('schema')==SCHEMA else q
                    assert n['raw_observation']==original,'RAW_SAVED_OBSERVATION_CHANGED'
                    raw_digest.update(json.dumps(original,sort_keys=True,separators=(',',':'),allow_nan=False).encode())
                    counts['quotes']+=1;counts[side+'_quotes']+=1
                    counts['already_normalized_quotes']+=q.get('schema')==SCHEMA
                    raw_iv=original.get('iv') if original.get('iv') is not None else original.get('implied_vol')
                    raw_zero_iv=raw_iv==0 and not isinstance(raw_iv,bool)
                    counts['raw_zero_iv']+=raw_zero_iv
                    counts['zero_bid_preserved']+=original.get('bid')==0 and n['bid']==0
                    counts['iv_unavailable']+=n['iv'] is None
                    counts['missing_gate_evidence']+=n['gate_evidence_state']=='NOT_RECORDED_IN_SAVED_SCOPE'
                    if n['iv'] is None:iv_reasons[n['field_reasons']['iv']]+=1
                    if raw_zero_iv:assert n['iv'] is None and n['field_reasons']['iv']=='NONPOSITIVE_RECORDED_IV'
            outgoing.write(json.dumps(view,separators=(',',':'),allow_nan=False)+'\n')
        missing=sorted(expected-seen) if expected is not None else []
        for ticker in missing:
            view=normalize_inventory({'ticker':ticker,'run_id':run_id,'session':session,
                'available_contracts_both_sides':{side:{'state':'NOT_RECORDED_IN_OPTIONS_SOURCE','contracts':[]} for side in ('CALL','PUT')}})
            view['inventory_state']='MISSING_SOURCE_RECORD_NOT_NO_DATA'
            outgoing.write(json.dumps(view,separators=(',',':'),allow_nan=False)+'\n')
            counts['missing_source_records']+=1
    if sha(source)!=before:raise ValueError('SOURCE_CHANGED_DURING_INVENTORY_ADAPTER')
    if validate_context is not None:validate_context()
    if output.exists():raise ValueError('CREATE_ONLY_OUTPUT_COLLISION')
    result={'schema':SCHEMA,'state':'COMPLETE_WITH_EXCLUSIONS' if missing or missing_sides or truncated else 'COMPLETE','source':str(source),'source_sha256':before,
        'source_unchanged':True,'output':str(output),'output_sha256':sha(partial),'counts':dict(counts),
        'iv_unavailable_reasons':dict(iv_reasons),'ordered_raw_observations_sha256':raw_digest.hexdigest(),
        'raw_observations_preserved':True,'provider_calls':0,'database_writes':0,
        'scope':'Recorded Options request scope only; not unrestricted provider chains or reconstructed tested ladder.',
        'run_id':run_id,'session':session,'expected_tickers':sorted(expected) if expected is not None else None,
        'output_ticker_records':counts['ticker_records']+len(missing),
        'missing_source_tickers':missing,'missing_or_empty_sides':missing_sides,'truncated_sides':truncated,
        'outside_accepted_population_tickers':sorted(outside)}
    with receipt.open('x',encoding='utf-8') as stream:json.dump(result,stream,indent=2)
    # Readers discover *.jsonl.gz, so expose that file LAST, after its receipt.
    os.rename(partial,output)
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(publish_saved_inventory(args.source,args.output),indent=2))
