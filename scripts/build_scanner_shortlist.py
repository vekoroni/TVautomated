"""Saved-data-only standalone shortlist; never launches a scan or Evening."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd
from contracts.scanner_publication import load_capture, publish_capture, sha256
from contracts.scanner_shortlist import build_shortlist, write_shortlist, read_saved_intelligence


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--saved-intelligence', type=Path, required=True)
    parser.add_argument('--decision-clock', required=True, help='Explicit timezone-aware replay clock')
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--legacy-contracts', type=Path)
    parser.add_argument('--legacy-vms', type=Path)
    args = parser.parse_args(argv)
    raw = json.loads(args.manifest.read_text(encoding='utf8'))
    if raw.get('schema') == 'scanner_capture_v1':
        if args.legacy_contracts or args.legacy_vms:
            parser.error('legacy CSV arguments are not valid with a pinned capture')
        capture = load_capture(args.manifest)
    else:
        if not args.legacy_contracts or not args.legacy_vms:
            parser.error('legacy import requires explicit --legacy-contracts and --legacy-vms')
        if 'TEST' in raw.get('tiers_run', []) or str(raw.get('run_id', '')).endswith('_TEST'):
            parser.error('TEST data cannot be imported as a saved production scan')
        capture = publish_capture(args.output_dir / 'imported_captures',
            {**raw, 'run_id': str(raw['run_id']) + '_saved_import',
             'source_run_id': raw['run_id'], 'run_kind': 'SAVED_REPLAY',
             'source_artifacts': {str(p.resolve()): sha256(p)
                 for p in (args.manifest, args.legacy_contracts, args.legacy_vms)}},
            pd.read_csv(args.legacy_contracts, keep_default_na=False),
            pd.read_csv(args.legacy_vms, keep_default_na=False))
    intelligence = read_saved_intelligence(args.saved_intelligence)
    handoff = build_shortlist(capture, intelligence, decision_clock=args.decision_clock)
    handoff['saved_intelligence_file'] = str(args.saved_intelligence.resolve())
    handoff['input_hashes']['saved_intelligence_file'] = sha256(args.saved_intelligence)
    receipt = write_shortlist(args.output_dir / 'handoffs', handoff)
    print(json.dumps({'receipt': receipt, 'candidate_count': handoff['candidate_count'],
                      'readiness_counts': handoff['readiness_counts'],
                      'acquisition_census': handoff['acquisition_census']}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
