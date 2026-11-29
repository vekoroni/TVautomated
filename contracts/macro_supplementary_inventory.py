"""Inspect unfamiliar economic-result exports without silently converting feeds."""
import hashlib
import math
from pathlib import Path
from contracts.macro_feed_delivery import _decode, _stamp


def inspect_results(home, limit):
    result=[]
    for path in sorted(Path(home).glob('avshunter_economic_event*.json')):
        item={'file':path.name,'ingested':False,'authority':'NONE',
              'freshness':'UNASSESSED_RELEASE_TIME_IS_NOT_A_CHECK_TIME'}
        try:
            with path.open('rb') as f:raw=f.read(limit+1)
            if len(raw)>limit:raise ValueError('SUPPLEMENTARY_PACKET_TOO_LARGE')
            p=_decode(raw)
            if isinstance(p,list):
                from contracts.macro_event_export_adapter import event_records
                rows=event_records(p)
                item.update(schema='economic_event_packet_v1_0_ARRAY',validation='PASS',
                    status='SUPPLEMENTARY_REVIEW_REQUIRED',sha256=hashlib.sha256(raw).hexdigest(),
                    event_count=len(rows),event_ids=[r['event_id'] for r in rows],
                    reason='Requires exact-source binding and explicit producer clock before lossless adaptation.')
                result.append(item)
                continue
            if not isinstance(p,dict) or p.get('schema_version')!='economic_event_packet_v1_0':
                raise ValueError('UNSUPPORTED_SUPPLEMENTARY_SCHEMA')
            if p.get('manual_review_required') is not True or p.get('avshunter_route')!='MACRO_EVENT_WATCHLIST':
                raise ValueError('SUPPLEMENTARY_ADVISORY_ONLY_REQUIRED')
            for key in ('automatic_execution','automatic_execution_enabled','execution_approved'):
                if key in p and p[key] is not False:raise ValueError('SUPPLEMENTARY_EXECUTION_AUTHORITY_FORBIDDEN')
            for key in ('selected_contract','order','orders','execution_permission'):
                if p.get(key) not in (None,'',[],{}):raise ValueError('SUPPLEMENTARY_EXECUTION_AUTHORITY_FORBIDDEN')
            for key in ('event_id','event_name','region','currency','release_time_utc'):
                if not isinstance(p.get(key),str) or not p[key].strip():raise ValueError('MISSING_SUPPLEMENTARY_FIELD:'+key)
            _stamp(p['release_time_utc'])
            for key in ('actual','forecast','previous','surprise_score','confidence'):
                v=p.get(key)
                if v is not None and (isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v)):
                    raise ValueError('INVALID_SUPPLEMENTARY_NUMBER:'+key)
            item.update(schema='economic_event_packet_v1_0',validation='PASS',
                        status='SUPPLEMENTARY_REVIEW_REQUIRED',sha256=hashlib.sha256(raw).hexdigest(),
                        event_id=p['event_id'],release_time_utc=p['release_time_utc'],
                        reason='Separate producer schema; not an original consolidated Events export. No conversion or source clock invented.')
        except (ValueError,OSError,TypeError) as error:
            item.update(validation='FAIL',status='SUPPLEMENTARY_REJECTED',reason=str(error))
        result.append(item)
    return result
