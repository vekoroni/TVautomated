"""Replay every available exact contract in a saved Lab quote inventory.

This is NOT an OCC whole-market directory. Reference coverage is explicitly
partial, derived from saved observations for offline testing only. Original
inventory, security master and optional intelligence remain byte-identical.
"""
from __future__ import annotations
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import socket
import sqlite3
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
def denied(*args,**kwargs):
    raise AssertionError('saved market replay forbids providers/network')
socket.socket.connect=denied
socket.socket.connect_ex=denied
socket.create_connection=denied
socket.getaddrinfo=denied

from canonical_data.option_identity import parse_occ_symbol
from canonical_data.market_options_transport import chain_request,SavedTransport,request_key,Response
from contracts.market_options_scanner import load_directory,run_scan
from contracts.scanner_publication import json_bytes,sha256
from contracts.scanner_shortlist import read_saved_intelligence


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--inventory',type=Path,required=True)
    p.add_argument('--security-master',type=Path,required=True)
    p.add_argument('--saved-intelligence',type=Path)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--run-id',required=True)
    p.add_argument('--decision-clock',required=True)
    args=p.parse_args()
    policy_path=ROOT/'config/market_options_scanner_v1.json'
    inputs=[args.inventory,args.security_master,policy_path]
    if args.saved_intelligence:
        inputs.append(args.saved_intelligence)
    before={str(f.resolve()):sha256(f) for f in inputs}
    args.output.mkdir(parents=True,exist_ok=False)
    fixture=args.output/'fixtures'
    fixture.mkdir()
    with args.security_master.open(encoding='utf-8-sig',newline='') as f:
        types={r['ticker']:r['instrument_type'] for r in csv.DictReader(f)}
    db=sqlite3.connect(args.output/'saved_projection.sqlite')
    db.executescript('''CREATE TABLE observations(ticker TEXT, symbol TEXT, root TEXT, hash TEXT,
        payload TEXT, PRIMARY KEY(ticker,symbol,hash)); CREATE INDEX by_ticker ON observations(ticker);''')
    source_rows=0
    unknown_identities=0
    with gzip.open(args.inventory,'rt',encoding='utf8') as stream, (fixture/'identity_exclusions.jsonl').open('x',encoding='utf8') as exclusions, db:
        for line in stream:
            source=json.loads(line)
            source_rows+=1
            for side in (source.get('available_contracts_both_sides') or {}).values():
                for contract in side.get('contracts',[]):
                    raw=contract.get('raw_observation') or {}
                    symbol=contract.get('symbol') or raw.get('symbol')
                    try:
                        identity=parse_occ_symbol(symbol)
                    except (ValueError,TypeError):
                        unknown_identities+=1
                        exclusions.write(json.dumps({'source_inventory_row':source_rows,'ticker':source.get('ticker'),
                            'recorded_symbol':symbol,'reason':'EXACT_IDENTITY_UNRECOVERABLE',
                            'source_contract_sha256':hashlib.sha256(json_bytes(contract)).hexdigest()})+'\n')
                        continue
                    ticker=source['ticker']
                    row={'option_symbol':identity.symbol,'underlying':raw.get('underlying') or ticker,
                        'bid':raw.get('bid',contract.get('bid')),'ask':raw.get('ask',contract.get('ask')),
                        'iv':raw.get('implied_vol',contract.get('iv')),
                        'open_interest':raw.get('open_interest',contract.get('open_interest')),
                        'volume':raw.get('volume',contract.get('volume')),
                        'provider_quote_time':raw.get('quote_timestamp_utc',contract.get('quote_timestamp_utc')),
                        'underlying_price':raw.get('underlying_price'),
                        'multiplier':raw.get('contract_multiplier'), 'currency':raw.get('currency'),
                        'source_saved_gate':contract.get('gate_failed'),
                        'source_run_id':source.get('run_id'),'source_session':source.get('source_record_session') or source.get('session'),
                        'source_original_observation':raw}
                    data=json_bytes(row)
                    db.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?)',
                        (ticker,identity.symbol,identity.root,hashlib.sha256(data).hexdigest(),data.decode()))
    tickers=[r[0] for r in db.execute('SELECT DISTINCT ticker FROM observations ORDER BY ticker')]
    path=fixture/'observed_options_reference.csv'
    with path.open('x',newline='',encoding='utf8') as stream:
        writer=csv.writer(stream)
        writer.writerow(['underlying','option_root','provider_symbol','product_type','mapping_status'])
        for ticker,root in db.execute('SELECT DISTINCT ticker,root FROM observations ORDER BY ticker,root'):
            typ=types.get(ticker,'UNKNOWN')
            product='ETF' if 'ETF' in typ else 'STOCK' if typ=='EQUITY' else typ
            writer.writerow([ticker,root,ticker,product,'VERIFIED'])
    metadata={'source':'SAVED_OBSERVED_OPTIONS_NOT_FULL_MARKET_REFERENCE',
        'as_of':'2026-11-30','directory_kind':'OPTIONS_LISTING_REFERENCE','full_market':False,
        'mapping_basis':'EXACT_SAVED_UNDERLYING_AND_OCC_ROOT_NOT_TICKER_STRIKE_GUESS',
        'classification_basis':'SAVED_SECURITY_MASTER_ANNOTATION_FOR_REPLAY_NOT_PRODUCTION_UNIVERSE',
        'source_files':before}
    with (fixture/'reference_metadata.json').open('xb') as stream:
        stream.write(json_bytes(metadata))
    entries=[]
    for ticker in tickers:
        records=[json.loads(r[0]) for r in db.execute('SELECT payload FROM observations WHERE ticker=? ORDER BY symbol,hash',(ticker,))]
        request=chain_request(ticker)
        response=Response(203,{'records':records}, {'X-Api-Ratelimit-Consumed':'1'},
            '2026-11-30T21:00:00+00:00','SAVED_LAB_QUOTE_PROJECTION_NOT_NEW_PROVIDER_CAPTURE','AS_RECORDED_WINDOW_NOT_FULL_CHAIN')
        file=fixture/(request_key(request)+'.json')
        with file.open('xb') as stream:
            stream.write(json_bytes(response.__dict__))
        entries.append({'request':request,'file':file.name,'sha256':sha256(file)})
    manifest=fixture/'saved_responses.json'
    with manifest.open('xb') as stream:
        stream.write(json_bytes({'schema':'market_options_saved_responses_v1','responses':entries,
            'billing_basis':'SIMULATED_ONE_CREDIT_CACHED_RESPONSES_NOT_OBSERVED_ACCOUNT_BILLING'}))
    policy=json.loads(policy_path.read_text())
    directory=load_directory(path,metadata,policy)
    intelligence=read_saved_intelligence(args.saved_intelligence) if args.saved_intelligence else {'rows':[]}
    report,receipt=run_scan(directory,SavedTransport.from_manifest(manifest),policy,
        output=args.output/'runs',run_id=args.run_id,decision_clock=args.decision_clock,
        credit_cap=len(tickers)+policy['max_detailed_contracts'],intelligence=intelligence)
    archive_observations=db.execute('SELECT COUNT(*) FROM observations').fetchone()[0]
    archive_symbols=db.execute('SELECT COUNT(DISTINCT symbol) FROM observations').fetchone()[0]
    db.close()
    after={str(f.resolve()):sha256(f) for f in inputs}
    proof={'schema':'market_options_saved_replay_proof_v1','input_hashes_before':before,'input_hashes_after':after,
        'sources_unchanged':before==after,'source_inventory_rows':source_rows,
        'archived_distinct_observations':archive_observations,'archived_exact_symbols':archive_symbols,
        'unrecoverable_identity_count':unknown_identities,'observed_underlyings':len(tickers),
        'classified_eligible_underlyings':len(directory['eligible']),
        'returned_contracts_assessed':report['returned_contracts_assessed'],
        'assessment_states':report['assessment_states'],'coverage_status':report['coverage_status'],
        'retained_research_queue':report['retained_research_queue'],
        'actual_provider_calls':report['actual_provider_calls'],'actual_credits':0,
        'simulated_credits':report['credit_ledger']['observed_consumed_credits'],
        'receipt':receipt,'pipeline_run':False,'lane_b_code_executed':False,
        'live_market_coverage_claimed':False}
    with (args.output/'replay_proof.json').open('xb') as stream:
        stream.write(json_bytes(proof))
    print(json.dumps({k:v for k,v in proof.items() if not k.startswith('input_hashes')},indent=2))
    if before!=after or report['stop_reason']:
        raise SystemExit(1)


if __name__=='__main__':
    main()
