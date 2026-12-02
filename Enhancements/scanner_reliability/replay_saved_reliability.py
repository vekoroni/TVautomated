"""Read-only-source scanner regression and standalone handoff replay.

Explicit files only. Does not acquire market data or run any pipeline stage.
Baseline is the preserved pre-edit scanner source; only its scoring function is
compiled, with the same helpers and frozen clock as the repaired scorer.
"""
from __future__ import annotations
import argparse
import ast
from datetime import datetime
import json
from pathlib import Path
import re
import socket
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

def denied(*args, **kwargs):
    raise AssertionError('saved replay forbids network/provider access')
socket.socket.connect = denied
socket.socket.connect_ex = denied
socket.create_connection = denied
socket.getaddrinfo = denied

import pandas as pd
from scripts import avshunter_universe_scanner as scanner
from contracts.scanner_publication import clean, json_bytes, publish_capture, sha256
from contracts.scanner_shortlist import build_shortlist, read_saved_intelligence, write_shortlist


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('baseline-source', 'contracts', 'vms', 'manifest', 'intelligence', 'scan-log', 'output'):
        p.add_argument('--' + name, type=Path, required=True)
    p.add_argument('--decision-clock', required=True)
    a = p.parse_args()
    inputs = [a.baseline_source, a.contracts, a.vms, a.manifest, a.intelligence, a.scan_log]
    before = {str(f.resolve()): sha256(f) for f in inputs}
    c = pd.read_csv(a.contracts)
    v = pd.read_csv(a.vms)
    raw = json.loads(a.manifest.read_text(encoding='utf8'))
    if raw.get('run_id') not in a.contracts.name or raw.get('run_id') not in a.vms.name:
        raise ValueError('saved run identity does not match explicit CSVs')
    original = ast.parse(a.baseline_source.read_text(encoding='utf8'))
    scoring = next(n for n in original.body if isinstance(n, ast.FunctionDef) and n.name == 'score_long_contracts')
    tree = ast.Module(body=[scoring], type_ignores=[])
    namespace = dict(scanner.__dict__)
    capture_at = raw.get('scanner_manifest_at') or raw['timestamp']
    replay_time = datetime.fromisoformat(capture_at.replace('Z', '+00:00')).replace(tzinfo=None)
    class FixedDatetime(datetime):
        @classmethod
        def today(cls):
            return replay_time
    namespace['datetime'] = FixedDatetime
    exec(compile(tree, str(a.baseline_source), 'exec'), namespace)
    baseline = namespace['score_long_contracts']
    scanner.datetime = FixedDatetime
    old_rows, new_rows = [], []
    for ticker, group in c.groupby('ticker', sort=False):
        board = v[v['ticker'] == ticker]
        if len(board) != 1:
            raise ValueError(f'nonunique scoreboard: {ticker}')
        options = group.rename(columns={'type': 'contract_type', 'strike': 'strike_price',
            'expiry': 'expiration_date', 'iv': 'implied_volatility', 'contract_volume': 'volume'}).copy()
        options['expiration_date'] = pd.to_datetime(options['expiration_date'])
        spot = float(group.iloc[0]['spot'])
        old_rows.extend(baseline(ticker, options, spot, board.iloc[0].to_dict()))
        new_rows.extend(scanner.score_long_contracts(ticker, options, spot, board.iloc[0].to_dict()))
    old_rows = clean(old_rows)
    new_rows = clean(new_rows)
    projected_new = [{k: row.get(k) for k in old} for old, row in zip(old_rows, new_rows)]
    compatible = len(old_rows) == len(new_rows) and old_rows == projected_new
    reproduced = {(r['ticker'], r['type'], float(r['strike']), r['expiry']) for r in old_rows}
    not_reproduced = [
        {'ticker': r['ticker'], 'type': r['type'], 'strike': r['strike'], 'expiry': r['expiry'],
         'reason': 'NOT_REPRODUCED_BY_EITHER_SCORER_FULL_RAW_CHAIN_UNAVAILABLE'}
        for r in c.to_dict('records')
        if (r['ticker'], r['type'], float(r['strike']), r['expiry']) not in reproduced]
    a.output.mkdir(parents=True, exist_ok=True)
    capture = publish_capture(a.output / 'captures',
        {**raw, 'run_id': raw['run_id'] + '_saved_replay', 'source_run_id': raw['run_id'],
         'run_kind': 'SAVED_REPLAY', 'source_artifacts': before}, c, v)
    saved = read_saved_intelligence(a.intelligence)
    handoff = build_shortlist(capture, saved, decision_clock=a.decision_clock)
    receipt = write_shortlist(a.output / 'handoffs', handoff)
    log = a.scan_log.read_text(encoding='utf8')
    census = re.findall(r'attempted=(\d+) successful=(\d+) no_data=(\d+) errors=(\d+)', log)
    after = {str(f.resolve()): sha256(f) for f in inputs}
    report = {
        'schema': 'scanner_saved_reliability_replay_v1',
        'runtime_source_hashes': {str(f.relative_to(ROOT)): sha256(f) for f in [
            ROOT / 'scripts/avshunter_universe_scanner.py', ROOT / 'domain/scanner_evidence.py',
            ROOT / 'contracts/scanner_publication.py', ROOT / 'contracts/scanner_shortlist.py']},
        'input_hashes_before': before, 'input_hashes_after': after,
        'input_bytes_unchanged': before == after, 'source_run_id': raw['run_id'],
        'archived_candidates': len(c), 'archived_tickers': int(c['ticker'].nunique()),
        'scored_tickers': len(v), 'saved_intelligence_rows': len(saved['rows']),
        'legacy_log_census': [dict(zip(('attempted', 'successful', 'no_data', 'errors'), map(int, t))) for t in census],
        'failed_attempt_identities': 'UNASSESSED_NOT_IN_SAVED_CSVS',
        'baseline_rescored_candidates': len(old_rows), 'repaired_rescored_candidates': len(new_rows),
        'baseline_vs_repaired_existing_fields_equal': compatible,
        'archived_nominations_not_reproduced': not_reproduced,
        'comparison_scope': 'ALL_SAVED_NOMINATIONS_ONLY_RAW_REJECTED_CHAIN_UNAVAILABLE',
        'readiness_counts': handoff['readiness_counts'],
        'identity_counts': dict(pd.Series([r['context']['identity_comparison'] for r in handoff['rows']]).value_counts()),
        'receipt': receipt, 'lane_b_receiver': 'AWAITING_CLAUDE',
        'providers_called': False, 'pipeline_run': False,
    }
    with (a.output / 'report.json').open('xb') as stream:
        stream.write(json_bytes(report))
    print(json.dumps(clean({k: val for k, val in report.items() if not k.startswith('input_hashes')}), indent=2))
    if not compatible or before != after:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
