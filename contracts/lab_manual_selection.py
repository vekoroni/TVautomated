"""User-owned selection overlay. Never changes Lab facts or trading authority.

Only exact published rows are accepted. Frozen snapshots and audit events are
retained on removal; exports never consult the latest run or providers.
"""
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlsplit
import csv,hashlib,io,json,re,sqlite3,zlib

SCHEMA='lab_manual_selection_v1'
MAX_ACTIVE=500
MAX_SNAPSHOT_BYTES=2*1024*1024
MAX_EXPORT_BYTES=64*1024*1024

class BasketConflict(ValueError):pass
class BasketIntegrityError(ValueError):pass

def encode(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def digest(value):return hashlib.sha256(encode(value).encode('utf-8')).hexdigest()
def utc():return datetime.now(timezone.utc).isoformat()

def freeze_row(runs_dir,run_id,revision,row_key):
    from contracts.lab_review_projection import _read_manifest,read_review_card,read_review_evidence,FAMILIES
    if not isinstance(revision,str) or not re.fullmatch('[0-9a-f]{32}',revision):raise ValueError('Published revision is required')
    if not isinstance(run_id,str) or not isinstance(row_key,str):raise ValueError('Exact run and row are required')
    manifest,_=_read_manifest(runs_dir,run_id,revision)
    card=read_review_card(runs_dir,run_id,row_key,revision)
    evidence={f:read_review_evidence(runs_dir,run_id,row_key,f,revision) for f in FAMILIES}
    after,_=_read_manifest(runs_dir,run_id,revision)
    if after!=manifest:raise BasketConflict('Publication changed during selection; retry')
    return {'run_id':run_id,'revision':revision,'row_key':row_key,'card':card,'evidence':evidence,
        'publication':manifest,'capture_scope':'ALL_PUBLISHED_CARD_AND_EVIDENCE_FIELDS',
        'raw_source_policy':'Raw source remains at published full_source_reference; not copied or silently loaded',
        'selection_role':'MANUALLY_SELECTED_RESEARCH_ONLY','execution_authority':'NONE'}

class BasketStore:
    def __init__(self,path):self.path=Path(path)

    def connect(self,write=False):
        if write:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            c=sqlite3.connect(self.path,timeout=5,isolation_level=None)
            c.executescript('''
              CREATE TABLE IF NOT EXISTS basket_meta(id INTEGER PRIMARY KEY CHECK(id=1),version INTEGER NOT NULL);
              INSERT OR IGNORE INTO basket_meta VALUES(1,0);
              CREATE TABLE IF NOT EXISTS selections(id TEXT PRIMARY KEY,run_id TEXT,revision TEXT,row_key TEXT,
                saved_at TEXT NOT NULL,active INTEGER NOT NULL,note TEXT NOT NULL,summary TEXT NOT NULL,
                snapshot BLOB NOT NULL,sha256 TEXT NOT NULL,UNIQUE(run_id,revision,row_key));
              CREATE TABLE IF NOT EXISTS basket_events(sequence INTEGER PRIMARY KEY,at_utc TEXT NOT NULL,
                version INTEGER NOT NULL,action TEXT NOT NULL,selection_id TEXT NOT NULL,detail TEXT NOT NULL);
            ''')
        else:
            c=sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)
            c.execute('PRAGMA query_only=ON')
        c.row_factory=sqlite3.Row
        return c

    def listing(self):
        if not self.path.exists():return {'schema':SCHEMA,'version':0,'entries':[],'authority':'RESEARCH_ONLY'}
        with closing(self.connect()) as c:
            c.execute('BEGIN')
            v=c.execute('SELECT version FROM basket_meta WHERE id=1').fetchone()[0]
            rows=c.execute('SELECT id,run_id,revision,row_key,saved_at,note,summary,sha256 FROM selections WHERE active=1 ORDER BY saved_at,id').fetchall()
            return {'schema':SCHEMA,'version':v,'authority':'RESEARCH_ONLY','entries':[
                {**json.loads(r['summary']),**{k:r[k] for k in ('id','run_id','revision','row_key','saved_at','note','sha256')}} for r in rows]}

    def mutate(self,action,expected,*,snapshot=None,selection_id=None,note=''):
        if type(expected) is not int or expected<0:raise ValueError('Expected basket version is required')
        if action not in ('add','remove','note'):raise ValueError('Unsupported selection action')
        if not isinstance(note,str) or len(note)>4000:raise ValueError('Notes must be at most 4000 characters')
        if action=='add':
            raw=encode(snapshot).encode('utf-8')
            if len(raw)>MAX_SNAPSHOT_BYTES:raise ValueError('Published row exceeds selection snapshot limit')
            selection_id=digest([snapshot['run_id'],snapshot['revision'],snapshot['row_key']])
        if not isinstance(selection_id,str) or not re.fullmatch('[0-9a-f]{64}',selection_id):raise ValueError('Invalid selection identity')
        with closing(self.connect(write=True)) as c:
            c.execute('BEGIN IMMEDIATE')
            try:
                version=c.execute('SELECT version FROM basket_meta WHERE id=1').fetchone()[0]
                if expected!=version:raise BasketConflict('Basket changed in another tab; reload before editing')
                prior=c.execute('SELECT * FROM selections WHERE id=?',(selection_id,)).fetchone()
                if action=='add':
                    if prior and prior['active']:c.rollback();return self.listing()
                    count=c.execute('SELECT COUNT(*) FROM selections WHERE active=1').fetchone()[0]
                    if count>=MAX_ACTIVE:raise ValueError('Basket limit reached; export or remove selections first')
                    if prior:
                        # Restore the ORIGINAL saved observation; never replace its evidence.
                        c.execute('UPDATE selections SET active=1 WHERE id=?',(selection_id,))
                    else:
                        f=snapshot['card']['fields']
                        summary={k:f.get(k) for k in ('ticker','thesis_id','direction','contract_symbol','lab_verdict','final_action')}
                        c.execute('INSERT INTO selections VALUES (?,?,?,?,?,?,?,?,?,?)',
                            (selection_id,snapshot['run_id'],snapshot['revision'],snapshot['row_key'],utc(),1,note,
                             encode(summary),zlib.compress(raw),digest(snapshot)))
                else:
                    if prior is None or not prior['active']:raise FileNotFoundError('Active selection not found')
                    if action=='remove':c.execute('UPDATE selections SET active=0 WHERE id=?',(selection_id,))
                    else:c.execute('UPDATE selections SET note=? WHERE id=?',(note,selection_id))
                version+=1
                c.execute('UPDATE basket_meta SET version=? WHERE id=1',(version,))
                c.execute('INSERT INTO basket_events(at_utc,version,action,selection_id,detail) VALUES (?,?,?,?,?)',
                    (utc(),version,action,selection_id,encode({'previous_note':prior['note'] if prior else None,
                        'note':note if action=='note' or not prior else prior['note']})))
                c.commit()
            except Exception:c.rollback();raise
        return self.listing()

    def export(self,expected):
        if type(expected) is not int:raise ValueError('Expected basket version is required')
        if not self.path.exists():
            if expected!=0:raise BasketConflict('Basket changed')
            return {'schema':SCHEMA,'version':0,'entries':[],'authority':'RESEARCH_ONLY'}
        with closing(self.connect()) as c:
            c.execute('BEGIN');version=c.execute('SELECT version FROM basket_meta WHERE id=1').fetchone()[0]
            if expected!=version:raise BasketConflict('Basket changed; retry export at current version')
            entries=[];size=0
            for r in c.execute('SELECT * FROM selections WHERE active=1 ORDER BY saved_at,id'):
                try:raw=zlib.decompress(r['snapshot']);snapshot=json.loads(raw)
                except (ValueError,zlib.error,TypeError) as e:raise BasketIntegrityError('Saved snapshot cannot be decoded') from e
                if digest(snapshot)!=r['sha256']:raise BasketIntegrityError('Saved snapshot checksum mismatch')
                size+=len(raw)
                if size>MAX_EXPORT_BYTES:raise ValueError('Export exceeds 64 MiB; export a smaller basket')
                entries.append({'id':r['id'],'saved_at':r['saved_at'],'note':r['note'],
                    'snapshot_sha256':r['sha256'],'snapshot':snapshot})
            return {'schema':SCHEMA,'version':version,'exported_at_utc':utc(),
                'authority':'RESEARCH_ONLY_NO_VERDICT_OVERRIDE','entries':entries}

def excel_value(v):
    if v is None:return ''
    if isinstance(v,(dict,list)):return encode(v)
    if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@','\t','\r')):return "'"+v
    return v

def csv_export(bundle,tickers_only=False):
    out=io.StringIO(newline='')
    if tickers_only:
        w=csv.writer(out);w.writerow(['ticker']);seen=set()
        for entry in bundle['entries']:
            t=entry['snapshot']['card']['fields'].get('ticker')
            if t is not None and t not in seen:w.writerow([excel_value(t)]);seen.add(t)
    else:
        rows=[]
        for entry in bundle['entries']:
            s=entry['snapshot'];r={k:s[k] for k in ('run_id','revision','row_key')}
            r.update(selection_id=entry['id'],saved_at=entry['saved_at'],note=entry['note'],snapshot_sha256=entry['snapshot_sha256'])
            r.update({'saved.'+k:v for k,v in s['card']['fields'].items()})
            for family,record in s['evidence'].items():r.update({'evidence.'+family+'.'+k:v for k,v in record['fields'].items()})
            r['publication_json']=s['publication'];rows.append(r)
        columns=['selection_id','run_id','revision','row_key','saved_at','note','snapshot_sha256']
        columns+=sorted(set().union(*(r.keys() for r in rows))-set(columns)) if rows else []
        w=csv.DictWriter(out,fieldnames=columns,extrasaction='raise');w.writeheader()
        for row in rows:w.writerow({k:excel_value(v) for k,v in row.items()})
    return '\ufeff'+out.getvalue()

def register_basket_routes(app,runs_dir,store_path=None):
    from flask import jsonify,request,Response
    def root():return Path(runs_dir() if callable(runs_dir) else runs_dir)
    # Release source roots can bind the same canonical runs through a junction.
    # Resolve that owner before choosing storage; a new release must not silently
    # create a second, apparently empty selection basket beside the real one.
    def store():return BasketStore(store_path or root().resolve().parent.parent/'intelligence_lab/manual_selections.sqlite')
    def errors(fn):
        try:return fn()
        except (BasketConflict,) as e:return jsonify(error=str(e),state='BASKET_CONFLICT'),409
        except BasketIntegrityError as e:return jsonify(error=str(e),state='BASKET_INTEGRITY_FAILED'),503
        except FileNotFoundError:return jsonify(error='Published row or selection not found'),404
        except (ValueError,TypeError) as e:
            from contracts.lab_review_projection import ReviewRevisionConflict,ReviewIntegrityError
            status=409 if isinstance(e,ReviewRevisionConflict) else 503 if isinstance(e,ReviewIntegrityError) else 400
            return jsonify(error=str(e)),status
        except (OSError,sqlite3.Error):return jsonify(error='Saved basket storage unavailable; no fallback or data replacement'),503
    @app.get('/api/manual-selections')
    def manual_selection_list():return errors(lambda:jsonify(store().listing()))
    @app.post('/api/manual-selections')
    def manual_selection_update():
        if request.content_length and request.content_length>16384:return jsonify(error='Selection request too large'),413
        if not request.is_json:return jsonify(error='JSON request required'),415
        origin=request.headers.get('Origin')
        if origin and urlsplit(origin).netloc!=request.host:return jsonify(error='Cross-origin edits are not allowed'),403
        def update():
            data=request.get_json()
            if not isinstance(data,dict):raise ValueError('Selection object required')
            action=data.get('action');snapshot=None
            if action=='add':snapshot=freeze_row(root(),data.get('run_id'),data.get('revision'),data.get('row_key'))
            return jsonify(store().mutate(action,data.get('expected_version'),snapshot=snapshot,
                selection_id=data.get('id'),note=data.get('note','')))
        return errors(update)
    @app.get('/api/manual-selections/export')
    def manual_selection_export():
        def output():
            expected=int(request.args.get('version','-1'));kind=request.args.get('format','json')
            if kind not in ('json','csv','tickers'):raise ValueError('Unsupported export format')
            bundle=store().export(expected)
            body=encode(bundle) if kind=='json' else csv_export(bundle,kind=='tickers')
            response=Response(body,mimetype='application/json' if kind=='json' else 'text/csv')
            suffix='json' if kind=='json' else 'csv'
            response.headers['Content-Disposition']=f'attachment; filename="lab_manual_selection_v{expected}_{kind}.{suffix}"'
            response.headers['Cache-Control']='no-store'
            response.headers['X-Content-Type-Options']='nosniff'
            return response
        return errors(output)
