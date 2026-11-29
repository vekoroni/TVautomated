"""Read-only expiry inventory; never repairs stored Phantom rows."""
import argparse,csv,gzip,json,sqlite3,time,zlib,io
from collections import Counter
from functools import lru_cache
from pathlib import Path
import sys
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from canonical_data.option_expiry import expiry_evidence


def audit(database, output, *, resume=False):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True,timeout=1)
    c.execute('PRAGMA query_only=ON')
    maximum=c.execute('SELECT max(rowid) FROM chain_snapshots').fetchone()[0] or 0
    last=0;states=Counter();dates=Counter();scanned=0;started=time.time()
    receipt=dict(scanned_rows=0,max_rowid_at_start=maximum,last_rowid=0,states={},affected_dates={},elapsed_seconds=0,read_only=True,complete=False)
    resume_from=0
    names=output/'expiry_disagreements.csv.gz'
    if resume:
        prior=json.loads((output/'expiry_audit.json').read_text(encoding='utf-8'))
        if prior['complete']:
            raise ValueError('Audit already complete')
        receipt=dict(prior)
        maximum=prior['max_rowid_at_start'];last=prior['last_rowid'];resume_from=last
        scanned=prior['scanned_rows'];states=Counter(prior['states']);dates=Counter(prior['affected_dates'])
        started-=prior['elapsed_seconds']
        # Trim any interrupted batch to the durable receipt before appending.
        # Columns contain OCC identifiers, dates, epochs and fixed states; no embedded newlines.
        trimmed=output/'expiry_disagreements.resume.csv.gz'
        remaining=states['TIMESTAMP_SYMBOL_DATE_MISMATCH']+1
        # A killed process may leave a gzip member without its footer. Decode
        # complete CSV lines only, stopping at the durable named-row count.
        decoder=zlib.decompressobj(31);pending=b''
        with names.open('rb') as source, gzip.open(trimmed,'wb',compresslevel=1) as target:
            while remaining:
                chunk=source.read(128*1024)
                if not chunk:
                    raise ValueError('Named-row artifact is shorter than the durable receipt')
                while chunk and remaining:
                    pending+=decoder.decompress(chunk)
                    lines=pending.split(b'\n');pending=lines.pop()
                    take=min(remaining,len(lines))
                    if take:
                        target.write(b'\n'.join(lines[:take])+b'\n');remaining-=take
                    if decoder.eof:
                        chunk=decoder.unused_data;decoder=zlib.decompressobj(31)
                    else:
                        chunk=b''
        trimmed.replace(names)
    evidence=lru_cache(maxsize=100000)(expiry_evidence)
    with gzip.open(names,'at' if resume else 'wt',newline='',encoding='utf-8',compresslevel=1) as f:
        writer=csv.writer(f)
        if not resume:
            writer.writerow(['ticker','quote_date','option_symbol','expiration_ts','occ_expiry','timestamp_ny_date','state'])
        while last<maximum:
            end=min(last+100000,maximum)
            rows=c.execute('SELECT quote_date,substr(option_symbol,-15,6),expiration_ts,count(*) FROM chain_snapshots WHERE rowid>? AND rowid<=? GROUP BY quote_date,substr(option_symbol,-15,6),expiration_ts',(last,end)).fetchall()
            if not rows:
                last=end
                continue
            # Date comparison is independent of OCC root, side and strike.
            names_buffer=io.StringIO();batch_writer=csv.writer(names_buffer)
            mismatches=set()
            for qd,suffix,ts,count in rows:
                e=evidence('X'+str(suffix)+'C00000000',ts)
                state=e['state'];states[state]+=count
                if state=='TIMESTAMP_SYMBOL_DATE_MISMATCH':
                    dates[qd]+=count;mismatches.add((qd,suffix,ts))
            if mismatches:
                for ticker,qd,symbol,ts in c.execute('SELECT ticker,quote_date,option_symbol,expiration_ts FROM chain_snapshots WHERE rowid>? AND rowid<=?',(last,end)):
                    if (qd,str(symbol)[-15:-9],ts) in mismatches:
                        e=evidence('X'+str(symbol)[-15:-9]+'C00000000',ts)
                        batch_writer.writerow([ticker,qd,symbol,ts,e['expiry_date'],e['timestamp_ny_date'],e['state']])
            last=end;scanned+=sum(row[3] for row in rows)
            f.write(names_buffer.getvalue())
            f.flush()  # Named rows are durable before advancing the receipt.
            receipt=dict(scanned_rows=scanned,max_rowid_at_start=maximum,last_rowid=last,states=dict(states),affected_dates=dict(sorted(dates.items())),elapsed_seconds=round(time.time()-started,1),read_only=True,complete=False)
            (output/'expiry_audit.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
            print(json.dumps(dict(scanned=scanned,last_rowid=last,mismatches=states['TIMESTAMP_SYMBOL_DATE_MISMATCH'])),flush=True)
    receipt['resume_from_rowid']=resume_from
    receipt['last_rowid']=last
    c.close();receipt['complete']=last>=maximum
    (output/'expiry_audit.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
    return receipt

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('database');p.add_argument('output');p.add_argument('--resume',action='store_true');a=p.parse_args();audit(a.database,a.output,resume=a.resume)
