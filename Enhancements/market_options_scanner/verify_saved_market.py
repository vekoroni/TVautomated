"""Independent saved-run artifact/quote-fidelity verification; no providers."""
import argparse
import ast
from collections import Counter
import csv
import gzip
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from contracts.scanner_publication import sha256,json_bytes


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run-dir',type=Path,required=True)
    args=p.parse_args()
    folder=args.run_dir
    completion=json.loads((folder/'completion.json').read_text())
    report=json.loads(Path(completion['market_report']).read_text())
    assert sha256(completion['market_report'])==completion['market_report_sha256']
    assert report['execution_mode']=='SIMULATION' and report['actual_provider_calls']==0
    assert report['credit_ledger']['actual_provider_credits']==0
    assert report['stop_reason'] is None
    assert report['coverage_status']=='PARTIAL_OR_UNASSESSED'
    assert report['full_market_scan_claimed'] is False
    assert len(report['coverage'])==len(report['directory']['eligible'])
    assert sha256(report['assessment_file'])==report['assessment_sha256']
    receipts={r['sha256']:r for r in report['source_receipts']}
    archive_bytes=uncompressed_bytes=0
    for receipt in receipts.values():
        file=Path(receipt['path'])
        assert sha256(file)==receipt['sha256']
        archive_bytes+=file.stat().st_size
        with gzip.open(file,'rb') as f:
            uncompressed_bytes+=len(f.read())
    fields=('bid','ask','iv','open_interest','volume','provider_quote_time','underlying_price','multiplier','currency')
    source_digest=None
    source_rows={}
    counts=Counter()
    observations=0
    with gzip.open(report['assessment_file'],'rt',encoding='utf8') as stream:
        for line in stream:
            row=json.loads(line)
            assert row['execution_allowed'] is False and row['authority']=='ADVISORY_ONLY'
            digest=row['raw_evidence_hash']
            if digest!=source_digest:
                source_digest=digest
                with gzip.open(receipts[digest]['path'],'rt',encoding='utf8') as raw:
                    response=json.load(raw)
                assert 'payload' not in response
                payload=json.loads(response['raw_payload_json'])
                source_rows={}
                for original in payload['records']:
                    source_rows.setdefault(original['option_symbol'],set()).add(
                        json.dumps([original.get(k) for k in fields],sort_keys=True))
            vector=json.dumps([row.get(k) for k in fields],sort_keys=True)
            assert vector in source_rows[row['option_symbol']], 'vendor values changed or quote sides blended'
            if row['quote_state']!='OBSERVED_TWO_SIDED':
                assert row['spread_pct_mid'] is None and row['entry_ask_per_share'] is None
            observations+=1
            counts[row['opportunity_state']]+=1
    assert observations==report['returned_contracts_assessed']
    assert dict(counts)==report['assessment_states']
    handoff=json.loads(Path(completion['json']).read_text())
    assert sha256(completion['json'])==completion['hashes']['json']
    assert sha256(completion['csv'])==completion['hashes']['csv']
    assert all(r['execution_allowed'] is False and r['context']['selection_disposition']=='UNASSESSED' for r in handoff['rows'])
    assert handoff['market_acquisition_counts']==report['coverage_counts']
    csv.field_size_limit(2**30)
    with Path(completion['csv']).open(encoding='utf8',newline='') as stream:
        exported=list(csv.DictReader(stream))
    assert len(exported)==len(handoff['rows'])
    for record,original in zip(exported,handoff['rows']):
        assert record['option_symbol']==original['option_symbol']
        for family in ('structure','option_risk','context','morning'):
            assert json.loads(record[family])==original[family]
    protected={}
    for file,expected in report['directory']['metadata']['source_files'].items():
        if Path(file).is_relative_to(ROOT/'data'):
            protected[file]={'before':expected,'after':sha256(file)}
            assert protected[file]['before']==protected[file]['after'], 'protected source changed'
    tree=ast.parse((ROOT/'scripts/avshunter_universe_scanner.py').read_text(encoding='utf8'))
    node=next(n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='TIER2_UNIVERSE' for t in n.targets))
    old=set(ast.literal_eval(node.value.args[0].args[0]))
    runtime=['contracts/market_options_scanner.py','contracts/scanner_credit_ledger.py',
        'canonical_data/market_options_transport.py','scripts/run_market_options_scanner.py',
        'config/market_options_scanner_v1.json']
    proof={'schema':'market_options_saved_verification_v1','status':'PASS_OFFLINE_NOT_LIVE_MARKET_VALIDATION',
        'observations_verified':observations,'numeric_source_vectors_preserved':True,
        'underlyings_assessed':len(report['directory']['eligible']),
        'underlyings_outside_legacy_watchlist':sum(r['underlying'] not in old for r in report['directory']['eligible'].values()),
        'assessment_states':dict(counts),'retained_research_queue':len(handoff['rows']),
        'handoff_readiness_counts':handoff['readiness_counts'],
        'json_csv_families_equal':True,'protected_source_hashes':protected,
        'raw_archive_bytes':archive_bytes,'raw_uncompressed_equivalent_bytes':uncompressed_bytes,
        'assessment_archive_bytes':Path(report['assessment_file']).stat().st_size,
        'stage_timings_seconds':completion['stage_timings_seconds'],
        'source_code_hashes':{f:sha256(ROOT/f) for f in runtime},
        'actual_provider_calls':0,'actual_credits':0,'pipeline_run':False,'lane_b_changed':False,
        'reference_coverage':'PARTIAL_SAVED_OBSERVATIONS_NOT_FULL_MARKET',
        'next_gate':'SEPARATELY_APPROVED_500_CREDIT_PILOT_AND_REAL_REFERENCE_VALIDATION'}
    with (folder/'VERIFIED.json').open('xb') as stream:
        stream.write(json_bytes(proof))
    print(json.dumps({k:v for k,v in proof.items() if k not in ('protected_source_hashes','source_code_hashes')},indent=2))


if __name__=='__main__':
    main()
