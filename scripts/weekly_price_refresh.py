"""Exact-session weekly daily prices: read-only plan by default, paid work opt-in.

Preserve existing canonical bars and CSV bytes. Immutable raw receipts precede
ingestion; cumulative reservations include uncertain/failed requests. No retries.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import csv
from datetime import date, datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
CALC_VERSION = 'weekly_daily_prices_v1'
ADJUSTMENT = 'POLYGON_SPLIT_ADJUSTED'  # shared store's split-only convention, not provider identity
FIELDS = ('open', 'high', 'low', 'close', 'volume')


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, value, *, immutable=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if immutable:
        with path.open('x', encoding='utf-8') as stream:
            json.dump(value, stream, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
    else:
        temporary = path.with_suffix(path.suffix + '.tmp')
        with temporary.open('w', encoding='utf-8') as stream:
            json.dump(value, stream, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)


def append(path, value):
    with Path(path).open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(value, allow_nan=False) + '\n')
        stream.flush()
        os.fsync(stream.fileno())


def load_roster(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        values = [str(r.get('ticker') or r.get('symbol') or '').strip().upper() for r in csv.DictReader(stream)]
    if not values or any(not re.fullmatch(r'[A-Z][A-Z0-9.\-]{0,11}', t) for t in values):
        raise RuntimeError('INVALID_ROSTER_IDENTITIES')
    return sorted(set(values))  # NAN and SYM remain literal identities


def snapshot(db, day, tickers):
    rows = []
    with closing(sqlite3.connect(Path(db).resolve().as_uri() + '?mode=ro', uri=True, timeout=10)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA query_only=ON')
        for start in range(0, len(tickers), 300):
            batch = tickers[start:start+300]
            rows.extend(dict(r) for r in conn.execute(
                'SELECT * FROM ohlcv_daily WHERE trading_date=? AND ticker IN (' + ','.join('?' for _ in batch) + ')', [day, *batch]))
    return sorted(rows, key=lambda r: (r['ticker'], r['adjustment_convention']))


def coverage(db, day, tickers):
    rows = snapshot(db, day, tickers)
    complete = sorted({r['ticker'] for r in rows if r['bar_status']=='COMPLETE' and r['adjustment_convention']==ADJUSTMENT})
    return dict(session=day, roster_count=len(tickers), complete_count=len(complete), complete_tickers=complete,
                missing_count=len(set(tickers)-set(complete)), missing_tickers=sorted(set(tickers)-set(complete)),
                adjustment_convention=ADJUSTMENT)


def validate_session(day):
    from avshunter.shared.xnys_calendar import is_xnys_session, session_state
    parsed = date.fromisoformat(day)
    if not is_xnys_session(parsed) or parsed > session_state(datetime.now(timezone.utc))[2]:
        raise RuntimeError('NOT_A_COMPLETED_XNYS_SESSION')


def competing_writers(processes, own_pid):
    by_pid={p['ProcessId']:p for p in processes}
    ignored={own_pid}
    current=by_pid.get(own_pid)
    def arguments(command):
        return re.sub(r'^\s*(?:"[^"]+"|\S+)\s*','',command or '')
    # Windows venv redirectors retain the exact same invocation in a parent
    # python.exe. Ignore only that identical ancestor, never another job.
    while current and current.get('ParentProcessId') in by_pid:
        parent=by_pid[current['ParentProcessId']]
        if not arguments(current.get('CommandLine')) or arguments(current.get('CommandLine'))!=arguments(parent.get('CommandLine')):
            break
        ignored.add(parent['ProcessId'])
        current=parent
    pattern=r'intelligent_orchestrator|morning_gate|run_macro_inputs|build_macro_json|phantom.*(?:job|run|maintenance|backfill)|weekly_price_refresh|refresh_friday_marketdata_prices'
    return [p['ProcessId'] for p in processes if p['ProcessId'] not in ignored
            and not re.search(r'\s-m\s+pytest(?:\s|$)',p.get('CommandLine') or '',re.I)
            and re.search(pattern,p.get('CommandLine') or '',re.I)]


def guard(root):
    if shutil.disk_usage(root).free < 15 * 1024**3:
        raise RuntimeError('DISK_BELOW_15_GIB')
    if os.name == 'nt':
        # Process command lines are inspected in memory, never logged (credentials may appear).
        command = 'Get-CimInstance Win32_Process | Where-Object {$_.Name -match "^python(w)?(.exe)?$"} | Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json -Compress'
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', command],
                                capture_output=True, text=True, timeout=30, check=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        processes = json.loads(result.stdout or '[]')
        if isinstance(processes, dict):
            processes = [processes]
        competing=competing_writers(processes,os.getpid())
        if competing:
            raise RuntimeError('COMPETING_WRITER_PID_' + str(competing[0]))


@contextmanager
def writer_lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as stream:
        if path.stat().st_size == 0:
            stream.write(b'0')
            stream.flush()
        stream.seek(0)
        if os.name == 'nt':
            import msvcrt
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError('PRICE_WRITER_BUSY') from exc
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def token(root):
    values = dict(os.environ)
    for name in ('.env', '.env.local'):
        path = Path(root) / name
        if path.is_file():
            for line in path.read_text(encoding='utf-8-sig').splitlines():
                if '=' in line and not line.lstrip().startswith('#'):
                    key, value = line.split('=', 1)
                    values.setdefault(key.strip(), value.strip().strip('\"').strip("'"))
    for name in ('MARKETDATA_API_KEY', 'MARKETDATA_TOKEN', 'MARKETDATA_API_TOKEN'):
        if values.get(name):
            return values[name]
    raise RuntimeError('MARKETDATA_TOKEN_MISSING')


def unpack(request, envelope):
    symbols = request['symbols']
    status, data = envelope['http'], envelope['data']
    message = str(data.get('errmsg') or data.get('message') or '')
    if data.get('s') == 'no_data' and status in (200,203,204,404):
        return [(t, None, 'REQUEST_SCOPED_NO_DATA') for t in symbols]
    if len(symbols)==1 and status in (400,404) and re.search('unknown|invalid|not found', message, re.I):
        return [(symbols[0], None, 'EXPLICIT_MAPPING_FAILURE: ' + message[:180])]
    if status not in (200,203) or data.get('s') != 'ok':
        raise RuntimeError('SYSTEMIC_PROVIDER_FAILURE_HTTP_' + str(status) + ': ' + message[:180])
    # MarketData returns ordinary candle arrays (without a symbol column) for
    # a one-symbol bulk request. The exact request supplies identity only in
    # this unambiguous one-symbol/one-bar case; multi-symbol identity is mandatory.
    if 'symbol' not in data and len(symbols)==1 and all(isinstance(data.get(k),list) and len(data[k])==1 for k in ('t','o','h','l','c','v')):
        data={**data,'symbol':list(symbols)}
    keys = ('symbol','t','o','h','l','c','v')
    if any(not isinstance(data.get(k), list) for k in keys) or len({len(data[k]) for k in keys}) != 1:
        raise RuntimeError('BULK_ARRAY_INTEGRITY')
    got = data['symbol']
    if len(set(got)) != len(got) or not set(got) <= set(symbols):
        raise RuntimeError('BULK_IDENTITY_INTEGRITY')
    output = []
    for index, ticker in enumerate(got):
        stamp = data['t'][index]
        try:
            if isinstance(stamp, bool) or not math.isfinite(float(stamp)):
                raise ValueError()
            observed = datetime.fromtimestamp(float(stamp), ZoneInfo('America/New_York')).date().isoformat()
        except (TypeError,ValueError,OverflowError,OSError):
            output.append((ticker,None,'MISSING_OR_INVALID_BAR_TIMESTAMP'))
            continue
        if observed != request['date']:
            raise RuntimeError('DATE_INTEGRITY_' + ticker + '_' + observed)
        row = dict(date=observed, **{k:data[v][index] for k,v in zip(FIELDS,('o','h','l','c','v'))})
        try:
            valid = all(not isinstance(row[k],bool) and math.isfinite(float(row[k])) for k in FIELDS)
            valid &= min(float(row[k]) for k in FIELDS[:4]) > 0 and float(row['volume']) >= 0
            valid &= float(row['high']) + 1e-8 >= max(float(row[k]) for k in ('open','close','low'))
            valid &= float(row['low']) - 1e-8 <= min(float(row[k]) for k in ('open','close','high'))
        except (TypeError,ValueError,OverflowError):
            valid = False
        output.append((ticker,row if valid else None,None if valid else 'INVALID_OHLCV_QUARANTINED'))
    output.extend((t,None,'BULK_SYMBOL_ABSENT_UNASSESSED') for t in symbols if t not in got)
    return output


def same_bar(a, b):
    return all(abs(float(a[k])-float(b[k])) <= max(1e-8,abs(float(a[k]))*1e-9) for k in FIELDS)


def append_csv(path, row):
    path = Path(path)
    old = path.read_bytes() if path.exists() else b''
    if old:
        reader = csv.DictReader(old.decode('utf-8-sig').splitlines())
        if reader.fieldnames != ['date', *FIELDS]:
            return 'EXISTING_CSV_SCHEMA_PRESERVED', None
        rows = list(reader)
        existing = [r for r in rows if r['date'][:10] == row['date']]
        if existing:
            try:
                matches = len(existing)==1 and same_bar(existing[0],row)
            except (TypeError,ValueError):
                matches = False
            return (None if matches else 'EXISTING_CSV_CONFLICT_PRESERVED'), None
        if any(r['date'][:10] > row['date'] for r in rows):
            return 'CSV_LATER_SESSION_PRESERVED', None
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('ab') as stream:
        if not old:
            stream.write(b'date,open,high,low,close,volume\n')
        elif not old.endswith((b'\r',b'\n')):
            stream.write(b'\n')
        stream.write((','.join(str(row[k]) for k in ('date',*FIELDS))+'\n').encode())
        stream.flush()
        os.fsync(stream.fileno())
    after = path.read_bytes()
    if not after.startswith(old):
        raise RuntimeError('CSV_PREIMAGE_CHANGED')
    return None, dict(path=str(path), preimage_bytes=len(old), preimage_sha256=hashlib.sha256(old).hexdigest(), appended_row=row)


def refresh(root, day, tickers, evidence, cap, *, execute=False, saved_only=False, transport=None, guard_fn=guard):
    root, evidence = Path(root), Path(evidence)
    dbpath = root/'data/canonical/historical_prices.sqlite'
    before = snapshot(dbpath,day,tickers)
    plan = coverage(dbpath,day,tickers)
    if not execute:
        return dict(status='READ_ONLY_PLAN',calc_version=CALC_VERSION,daily_prices=plan,
                    credit_upper_bound=plan['missing_count']+(1 if plan['missing_count'] else 0),provider_calls=0)
    if not saved_only and (not isinstance(cap,int) or cap<=0):
        raise RuntimeError('EXPLICIT_POSITIVE_CREDIT_CAP_REQUIRED')
    validate_session(day)
    guard_fn(root)
    evidence.mkdir(parents=True,exist_ok=True)
    with writer_lock(root/'data/canonical/weekly_daily_prices.lock'):
        guard_fn(root)
        return _execute(root,day,tickers,evidence,cap,before,plan,saved_only,transport,guard_fn)


def _execute(root,day,tickers,evidence,cap,before,plan,saved_only,transport,guard_fn):
    from canonical_data.historical_prices import HistoricalPriceDatabase
    dbpath = root/'data/canonical/historical_prices.sqlite'
    journal, raw = evidence/'BUDGET.jsonl', evidence/'raw'
    raw.mkdir(exist_ok=True)
    approval = dict(session=day,roster_sha256=sha(tickers),cap=cap,provider='MARKETDATA',calc_version=CALC_VERSION)
    if (evidence/'SCOPE.json').exists():
        if read(evidence/'SCOPE.json') != approval:
            raise RuntimeError('RESUME_SCOPE_OR_CAP_CHANGED')
    else:
        write(evidence/'SCOPE.json',approval,immutable=True)
    states, reserved = {}, 0
    if journal.exists():
        for line in journal.read_text(encoding='utf-8').splitlines():
            item = json.loads(line)
            key = item['key']
            if item['status']=='RESERVED':
                if key in states:
                    raise RuntimeError('DUPLICATE_RESERVATION')
                if not isinstance(item['units'],int) or not 1 <= item['units'] <= 100:
                    raise RuntimeError('INVALID_RESERVATION_UNITS')
                reserved += item['units']
            elif key not in states:
                raise RuntimeError('RECEIPT_WITHOUT_RESERVATION')
            states[key] = item
    if reserved > cap:
        raise RuntimeError('CUMULATIVE_CAP_EXCEEDED')
    if any(v['status']=='RESERVED' for v in states.values()):
        raise RuntimeError('UNCERTAIN_REQUEST_NO_AUTOMATIC_RETRY')
    for receipt in states.values():
        try:
            consumed=float(receipt['consumed'])
            if not math.isfinite(consumed) or not 0 <= consumed <= len(receipt['request']['symbols']):
                raise ValueError()
        except (TypeError,ValueError,KeyError) as exc:
            raise RuntimeError('UNRESOLVED_PROVIDER_CHARGE_NO_RESUME') from exc
    prior_report=read(evidence/'REPORT.json') if (evidence/'REPORT.json').exists() else {}
    prior_audit=prior_report.get('csv_append_audit',[])
    already_inserted=sum(r.get('source_run_id')==evidence.name for r in before)
    result = dict(status='RUNNING',session=day,calc_version=CALC_VERSION,started_at_utc=now(),
                  before=plan,provider_calls=0,reserved_credits=reserved,provider_header_credits=0,
                  inserted_rows=already_inserted,inserted_rows_this_attempt=0,saved_responses_reused=0,
                  exclusions=[],csv_append_audit=list(prior_audit),cap=cap)
    result['code_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if not (evidence/'EXISTING_PREIMAGE.json').exists():
        write(evidence/'EXISTING_PREIMAGE.json',before,immutable=True)
    initial = read(evidence/'EXISTING_PREIMAGE.json')
    result['baseline_existing_rows']=len(initial)
    secret = None
    def checkpoint():
        result['reserved_credits'] = reserved
        charges=[]
        unknown=[]
        for key,value in states.items():
            if value['status']!='RECEIVED':
                continue
            try:
                charge=float(value['consumed'])
                if not math.isfinite(charge) or not 0 <= charge <= len(value['request']['symbols']):
                    raise ValueError()
                charges.append(charge)
            except (KeyError,TypeError,ValueError):
                unknown.append(key)
        result['provider_header_credits'] = sum(charges)
        result['uncertain_charge_receipts'] = unknown
        result['total_received_requests']=sum(v['status']=='RECEIVED' for v in states.values())
        result['updated_at_utc'] = now()
        result['free_gib'] = round(shutil.disk_usage(root).free/1024**3,3)
        write(evidence/'REPORT.json',result)
    def fetch(symbols):
        nonlocal reserved, secret
        request = dict(symbols=symbols,date=day,resolution='D',adjustsplits=True,provider='MARKETDATA',endpoint='stocks/bulkcandles')
        key = sha(request)
        path = raw/(key+'.json')
        if key in states:
            receipt = states[key]
            if receipt['status']!='RECEIVED' or not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest()!=receipt['raw_sha256']:
                raise RuntimeError('MISSING_OR_CHANGED_SAVED_RECEIPT')
            envelope = read(path)
            if envelope['request']!=request:
                raise RuntimeError('SAVED_REQUEST_SCOPE_MISMATCH')
            result['saved_responses_reused'] += len(symbols)
            return request,envelope
        if saved_only:
            raise RuntimeError('SAVED_ONLY_NO_MATCHING_RECEIPT')
        if reserved + len(symbols) > cap:
            raise RuntimeError('CUMULATIVE_CREDIT_CAP')
        guard_fn(root)
        if secret is None:
            secret = token(root)
        reservation = dict(key=key,status='RESERVED',request=request,units=len(symbols),at_utc=now())
        append(journal,reservation)
        states[key] = reservation
        reserved += len(symbols)
        checkpoint()
        if transport is None:
            import requests
            get = requests.get
        else:
            get = transport
        response = get('https://api.marketdata.app/v1/stocks/bulkcandles/D/',
            params={'symbols':','.join(symbols),'date':day,'adjustsplits':'true'},
            headers={'Authorization':'Bearer '+secret},timeout=(15,60),allow_redirects=False)
        result['provider_calls'] += 1
        try:
            data = response.json()
        except ValueError:
            data = dict(s='error',errmsg='NON_JSON_RESPONSE')
        headers = {k.lower():v for k,v in response.headers.items() if k.lower().startswith('x-api-ratelimit')}
        envelope = dict(request=request,http=response.status_code,data=data,headers=headers,received_at_utc=now(),calc_version=CALC_VERSION)
        write(path,envelope,immutable=True)
        consumed = headers.get('x-api-ratelimit-consumed')
        receipt = dict(key=key,status='RECEIVED',request=request,consumed=consumed,
                       raw_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),at_utc=now())
        append(journal,receipt)
        states[key] = receipt
        try:
            if consumed is None or not math.isfinite(float(consumed)) or not 0 <= float(consumed) <= len(symbols):
                raise ValueError()
        except (TypeError,ValueError) as exc:
            raise RuntimeError('UNCERTAIN_PROVIDER_CHARGE') from exc
        return request,envelope
    def consume(request,envelope):
        guard_fn(root)
        items = unpack(request,envelope)
        for ticker,row,reason in items:
            if reason:
                result['exclusions'].append(dict(ticker=ticker,session=day,reason=reason))
                continue
            current = snapshot(dbpath,day,[ticker])
            existing = next((r for r in current if r['adjustment_convention']==ADJUSTMENT),None)
            if existing:
                if existing['bar_status']!='COMPLETE' or not same_bar(existing,row):
                    result['exclusions'].append(dict(ticker=ticker,session=day,reason='EXISTING_CANONICAL_CONFLICT_PRESERVED'))
                    continue
            else:
                written = HistoricalPriceDatabase(dbpath).ingest(ticker,[row],provider='MARKETDATA',
                    source_kind='WEEKLY_PRICE_MISSING_ONLY',source_run_id=evidence.name,
                    preserve_existing=True,adjustment_convention=ADJUSTMENT,
                    fetched_at=datetime.fromisoformat(envelope['received_at_utc']))
                if written.revised_rows or written.rejected_rows:
                    raise RuntimeError('PRESERVE_EXISTING_INGEST_INVARIANT')
                result['inserted_rows'] += written.inserted_rows
                result['inserted_rows_this_attempt'] += written.inserted_rows
            reason,audit = append_csv(root/'data/daily'/(ticker+'.csv'),row)
            if reason:
                result['exclusions'].append(dict(ticker=ticker,session=day,reason=reason))
            if audit:
                result['csv_append_audit'].append(audit)
    try:
        checkpoint()
        # Replay every prior exact-scope receipt before requesting any new data.
        attempted = set()
        for value in list(states.values()):
            request = value['request']
            if request['date']!=day or not set(request['symbols'])<=set(tickers):
                raise RuntimeError('JOURNAL_SCOPE_MISMATCH')
            consume(*fetch(request['symbols']))
            attempted.update(request['symbols'])
        missing = coverage(dbpath,day,tickers)['missing_tickers']
        remaining = [t for t in missing if t not in attempted]
        if remaining and not saved_only:
            # A required exact-session SPY bar is the access sentinel. Already stored
            # SPY is validated only, never overwritten. Its credit counts in the cap.
            if 'SPY' not in attempted:
                request,envelope = fetch(['SPY'])
                sentinel = unpack(request,envelope)
                if not sentinel or sentinel[0][1] is None:
                    raise RuntimeError('SPY_ACCESS_SENTINEL_UNAVAILABLE')
                allowance = envelope['headers'].get('x-api-ratelimit-remaining')
                if allowance is None or float(allowance) < len(remaining) - ('SPY' in remaining):
                    raise RuntimeError('AVAILABLE_ALLOWANCE_INSUFFICIENT')
                consume(request,envelope)
                attempted.add('SPY')
                remaining = [t for t in remaining if t!='SPY']
            for start in range(0,len(remaining),100):
                consume(*fetch(remaining[start:start+100]))
                checkpoint()
                print(json.dumps({k:result[k] for k in ('inserted_rows','reserved_credits','provider_calls')}),flush=True)
        # Keep legacy daily readers aligned with canonical prices, including the
        # board-universe bars collected before this stage, without repricing them.
        for stored in snapshot(dbpath,day,tickers):
            if stored['bar_status']=='COMPLETE' and stored['adjustment_convention']==ADJUSTMENT:
                guard_fn(root) if len(result['csv_append_audit'])%100==0 else None
                row = dict(date=day,**{k:stored[k] for k in FIELDS})
                reason,audit = append_csv(root/'data/daily'/(stored['ticker']+'.csv'),row)
                if reason:
                    result['exclusions'].append(dict(ticker=stored['ticker'],session=day,reason=reason))
                if audit:
                    result['csv_append_audit'].append(audit)
        after = snapshot(dbpath,day,tickers)
        indexed = {(r['ticker'],r['adjustment_convention']):r for r in after}
        if any(indexed.get((r['ticker'],r['adjustment_convention']))!=r for r in initial):
            raise RuntimeError('EXISTING_CANONICAL_PREIMAGE_CHANGED')
        result['existing_bars_unchanged'] = True
        result['after'] = coverage(dbpath,day,tickers)
        explained = {x['ticker'] for x in result['exclusions']}
        unresolved = sorted(set(result['after']['missing_tickers'])-explained)
        result['unexpected_missing_tickers'] = unresolved
        result['status'] = ('NEEDS_PRICE_FOLLOW_UP' if unresolved else
                            'COMPLETE_WITH_EXCLUSIONS' if result['exclusions'] else 'COMPLETE')
        result['population_reconciled'] = result['after']['complete_count'] + result['after']['missing_count'] == len(tickers)
    except Exception as exc:
        result['status'] = 'STOPPED_PARTIAL'
        result['error'] = str(exc)
        result['after'] = coverage(dbpath,day,tickers)
        raise
    finally:
        result['uncertain_requests'] = [v['request'] for v in states.values() if v['status']=='RESERVED']
        checkpoint()
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root',type=Path,default=ROOT)
    parser.add_argument('--session')
    parser.add_argument('--evidence-dir',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--saved-only',action='store_true')
    parser.add_argument('--credit-cap',type=int,default=0)
    args = parser.parse_args(argv)
    from scripts.phantom_weekly_maintenance import latest_friday
    day = args.session or latest_friday()
    validate_session(day)
    tickers = load_roster(args.data_root/'data/universe/polygon_liquid_universe.csv')
    result = refresh(args.data_root,day,tickers,args.evidence_dir,args.credit_cap,
                     execute=args.execute,saved_only=args.saved_only)
    write(args.report,result)
    print(json.dumps({k:v for k,v in result.items() if k not in ('exclusions','csv_append_audit','before','after','daily_prices')},indent=2))
    return 0 if result['status'] in ('READ_ONLY_PLAN','COMPLETE','COMPLETE_WITH_EXCLUSIONS') else 2


if __name__ == '__main__':
    raise SystemExit(main())
