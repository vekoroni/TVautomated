"""Independent options-market scanner. Saved replay is the default executable route.

Paid execution is disabled in the shipped policy. Enabling it and supplying a
dated, run/directory-bound ACK approval are separate future pilot actions.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from contracts.market_options_scanner import load_directory, run_scan
from contracts.scanner_publication import sha256
from contracts.scanner_shortlist import read_saved_intelligence
from canonical_data.market_options_transport import SavedTransport, MarketDataTransport


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--directory',type=Path,required=True)
    p.add_argument('--directory-meta',type=Path,required=True)
    p.add_argument('--config',type=Path,default=ROOT/'config/market_options_scanner_v1.json')
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--saved-bundle',type=Path)
    mode.add_argument('--execute-live',action='store_true')
    p.add_argument('--approval',type=Path)
    p.add_argument('--simulation-cap',type=int)
    p.add_argument('--saved-intelligence',type=Path)
    p.add_argument('--output-dir',type=Path,required=True)
    p.add_argument('--run-id',required=True)
    p.add_argument('--decision-clock',required=True)
    args=p.parse_args(argv)
    policy=json.loads(args.config.read_text(encoding='utf8'))
    if args.execute_live and not policy.get('paid_execution_enabled'):
        raise PermissionError('Paid execution disabled: 500-credit pilot awaits separate ACK approval')
    directory=load_directory(args.directory,json.loads(args.directory_meta.read_text(encoding='utf8')),policy)
    sources=[args.directory,args.directory_meta,args.config]
    if args.saved_bundle:
        if args.simulation_cap is None or args.approval:
            p.error('saved replay requires explicit --simulation-cap; paid approval is not used')
        sources.append(args.saved_bundle)
        transport=SavedTransport.from_manifest(args.saved_bundle)
        cap=args.simulation_cap
    else:
        if args.approval is None or args.simulation_cap is not None:
            p.error('paid mode requires --approval and cannot use a simulation cap')
        approval=json.loads(args.approval.read_text(encoding='utf8'))
        if approval.get('config_sha256') != sha256(args.config):
            raise PermissionError('approval does not match the scanner policy')
        from dotenv import load_dotenv
        load_dotenv(ROOT/'.env',override=False)
        transport=MarketDataTransport(os.environ.get('MARKETDATA_API_KEY'),policy,approval,
            run_id=args.run_id,directory_hash=directory['sha256'])
        cap=approval['credit_cap']
    intelligence={'rows':[]}
    if args.saved_intelligence:
        sources.append(args.saved_intelligence)
        intelligence=read_saved_intelligence(args.saved_intelligence)
    before={str(f.resolve()):sha256(f) for f in sources}
    report,receipt=run_scan(directory,transport,policy,output=args.output_dir,run_id=args.run_id,
        decision_clock=args.decision_clock,credit_cap=cap,intelligence=intelligence,
        progress=lambda event:print(json.dumps(event),file=sys.stderr,flush=True))
    after={str(f.resolve()):sha256(f) for f in sources}
    if before!=after:
        raise RuntimeError('saved source changed during replay; publication is not validated')
    print(json.dumps({'receipt':receipt,'coverage_status':report['coverage_status'],
        'returned_contracts_assessed':report['returned_contracts_assessed'],
        'assessment_states':report['assessment_states'],'credit_ledger':{
            k:v for k,v in report['credit_ledger'].items() if k!='requests'},
        'source_files_unchanged':True,'stop_reason':report['stop_reason'],
        'actual_provider_calls':report['actual_provider_calls']},indent=2))
    return 2 if report['stop_reason'] else 0


if __name__=='__main__':
    raise SystemExit(main())
