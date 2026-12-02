"""Publication interruption/isolation and preserved standalone handoff semantics."""
import json
from pathlib import Path

import pandas as pd
import pytest

from contracts import scanner_publication as publication
from contracts.scanner_shortlist import build_shortlist, write_shortlist, read_saved_intelligence
from scripts import avshunter_universe_scanner as scanner


def _publish(root, name='S1', **kwargs):
    return publication.publish_capture(root, {'run_id': name, 'run_kind': 'PRODUCTION',
        'max_age_hours': 24, 'scanner_manifest_at': '2026-12-02T10:00:00Z'},
        pd.DataFrame([{'ticker': 'ABC', 'option_symbol': 'ABC261218C00100000',
                       'bid': 1, 'ask': 1.1, 'raw_evidence_hash': 'raw',
                       'currency': 'USD', 'multiplier': 100, 'deliverable': '100 ABC',
                       'request_parameters': {'mode': 'cached', 'strikeLimit': 20},
                       'provider_quote_time': '2026-12-02T10:00:00Z'}]),
        pd.DataFrame([{'ticker': 'ABC', 'decision': 'BLOCK'}]),
        acquisition=[{'ticker': 'ABC', 'status': 'SUCCESS'}],
        captures=[{'ticker': 'ABC', 'quotes': [
            {'option_symbol': 'BAD', 'quote_state': 'ZERO_BID', 'last_quote': {'bid': 0, 'ask': 1}}]}], **kwargs)


def test_interruption_preserves_last_pointer_and_new_evidence(tmp_path, monkeypatch):
    _publish(tmp_path)
    old = (tmp_path / 'scanner_manifest.json').read_bytes()
    original = publication.atomic_view
    def interrupt(path, content):
        if Path(path).name == 'scanner_manifest.json':
            raise OSError('simulated interruption')
        original(path, content)
    monkeypatch.setattr(publication, 'atomic_view', interrupt)
    with pytest.raises(OSError):
        _publish(tmp_path, 'S2')
    assert (tmp_path / 'scanner_manifest.json').read_bytes() == old
    assert publication.load_capture(tmp_path / 'scanner_manifest.json')['run_id'] == 'S1'
    assert (tmp_path / 'runs/S2/manifest.json').exists()
    assert not (tmp_path / '.scanner_writer.lock').exists()


def test_test_publication_does_not_advance_production_or_history(tmp_path, monkeypatch):
    _publish(tmp_path)
    old = (tmp_path / 'scanner_manifest.json').read_bytes()
    history = tmp_path / 'history.json'
    history.write_text('preserved')
    monkeypatch.setattr(scanner, 'OUTPUT_DIR', tmp_path)
    monkeypatch.setattr(scanner, 'SIGNAL_HISTORY_PATH', history)
    p = scanner.write_outputs(pd.DataFrame(), pd.DataFrame(), 'T_TEST', ['TEST'], False)
    assert p['run_kind'] == 'TEST'
    assert (tmp_path / 'scanner_manifest.json').read_bytes() == old
    assert history.read_text() == 'preserved'
    assert pd.read_csv(p['files']['contracts']).empty


def test_pointer_metadata_and_path_tampering_are_rejected(tmp_path):
    _publish(tmp_path)
    path = tmp_path / 'scanner_manifest.json'
    data = json.loads(path.read_text())
    data['scanner_manifest_at'] = '2099-01-01T00:00:00Z'
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='metadata'):
        publication.load_capture(path)


def test_no_data_cannot_be_reported_as_success(tmp_path):
    with pytest.raises(ValueError, match='census mismatch'):
        publication.publish_capture(tmp_path, {'run_id': 'BAD'}, pd.DataFrame(),
            pd.DataFrame([{'ticker': 'ABC'}]),
            acquisition=[{'ticker': 'ABC', 'status': 'NO_DATA'}])


def test_unknown_terms_ambiguous_contracts_and_invalid_quotes_never_become_ready(tmp_path):
    p = _publish(tmp_path)
    saved = {'run_id': 'E', 'revision': 'R', 'rows': [
        {'ticker': 'ABC', 'contract_symbol': 'ABC261218C00100000', 'lab_verdict': 'WATCH'},
        {'ticker': 'ABC', 'contract_symbol': 'ABC261218C00100000', 'lab_verdict': 'BLOCK'}]}
    result = build_shortlist(p, saved, decision_clock='2026-12-02T10:30:00Z')
    assert result['rows'][0]['context']['identity_comparison'] == 'AMBIGUOUS'
    assert result['rows'][0]['readiness'] == 'INCOMPLETE'
    assert result['quote_exclusions'][0]['quote_state'] == 'ZERO_BID'
    saved['rows'].pop()
    result = build_shortlist(p, saved, decision_clock='2026-12-02T10:30:00Z')
    assert result['rows'][0]['readiness'] == 'REQUIRES_LANE_B_VALIDATION'
    assert result['rows'][0]['option_risk']['request_parameters'] == {'mode': 'cached', 'strikeLimit': 20}
    assert result['rows'][0]['execution_allowed'] is False
    receipt = write_shortlist(tmp_path / 'out', result)
    csv_row = pd.read_csv(receipt['csv']).iloc[0]
    for family in ('structure', 'option_risk', 'context', 'morning'):
        assert json.loads(csv_row[family]) == result['rows'][0][family]
    assert json.loads(csv_row['context'])['saved_intelligence']['lab_verdict'] == 'WATCH'


def test_csv_intelligence_keeps_literal_nan_ticker_and_no_inferred_revision(tmp_path):
    source = tmp_path / 'book.csv'
    pd.DataFrame([{'ticker': 'NAN', 'run_id': 'E1', 'lab_verdict': 'WATCH',
                   'contract_symbol': 'EXACT', 'unrelated': 'not projected'}]).to_csv(source, index=False)
    saved = read_saved_intelligence(source)
    assert saved['rows'][0]['ticker'] == 'NAN'
    assert saved['run_id'] == 'E1' and saved['revision'] is None
    assert 'unrelated' not in saved['rows'][0]
    assert saved['input_file_sha256'] == publication.sha256(source)


def test_different_economic_contracts_are_never_collapsed_by_ticker_strike_expiry():
    frame = pd.DataFrame([{'option_symbol': s, 'ticker': 'ABC', 'strike': 100,
                           'expiry': '2026-12-18'} for s in ('EXACT1', 'EXACT2', 'EXACT1', None, None)])
    result = publication.deduplicate_nominations(frame)
    assert result['option_symbol'].tolist() == ['EXACT1', 'EXACT2', None, None]


def test_synthetic_main_never_initializes_production_iv_cache(tmp_path, monkeypatch):
    import sys
    monkeypatch.setattr(sys, 'argv', ['scanner', '--test'])
    monkeypatch.setattr(scanner, 'OUTPUT_DIR', tmp_path)
    monkeypatch.setattr(scanner, 'SIGNAL_HISTORY_PATH', tmp_path / 'production_history.json')
    monkeypatch.setattr(scanner, 'load_pipeline_universe', lambda: set())
    monkeypatch.setattr(scanner, 'run_test_scan', lambda *a, **k: (pd.DataFrame(), pd.DataFrame()))
    def forbidden():
        raise AssertionError('TEST must not initialize live IV cache')
    monkeypatch.setattr(scanner, 'init_iv_cache', forbidden)
    with pytest.raises(SystemExit) as result:
        scanner.main()
    assert result.value.code == 0
    assert not (tmp_path / 'scanner_manifest.json').exists()
    assert not (tmp_path / 'production_history.json').exists()


def test_new_chain_capture_retains_invalid_quote_evidence_without_nominating_it(tmp_path, monkeypatch):
    raw = {'s': 'ok', 'optionSymbol': ['BAD'], 'side': ['call'], 'strike': [100],
           'expiration': [1798761600], 'bid': [0], 'ask': [1], 'mid': [.5], 'iv': [.3]}
    monkeypatch.setattr(scanner, 'marketdata_get', lambda *a, **k: raw)
    chain = scanner.fetch_options_chain_marketdata('ABC')
    monkeypatch.setattr(scanner, 'CALL_DELAY', 0)
    monkeypatch.setattr(scanner, 'fetch_price_data', lambda t: {'spot': 100})
    monkeypatch.setattr(scanner, 'fetch_options_chain', lambda *a, **k: chain)
    monkeypatch.setattr(scanner, 'get_iv_series', lambda *a: [])
    monkeypatch.setattr(scanner, 'compute_vms', lambda *a: {'decision': 'GO', 'score': 80, 'rv': .4})
    monkeypatch.setattr(scanner, '_compute_options_volume_anomaly', lambda *a: {})
    monkeypatch.setattr(scanner, 'fetch_short_borrow_data', lambda *a: {})
    monkeypatch.setattr(scanner, 'compute_sector_relative_strength', lambda *a: {})
    monkeypatch.setattr(scanner, 'compute_dark_pool_proxy', lambda *a: {})
    monkeypatch.setattr(scanner, 'compute_lead_signal_score', lambda *a, **k: {})
    monkeypatch.setattr(scanner, 'compute_etf_relative_flow', lambda *a, **k: {})
    result = scanner.process_ticker('ABC', None)
    assert result['contracts'] == []
    capture = result['capture']
    assert capture['quotes'][0]['quote_state'] == 'ZERO_BID'
    assert json.loads(capture['raw_response_json']) == raw
    import hashlib
    assert hashlib.sha256(capture['raw_response_json'].encode()).hexdigest() == capture['raw_evidence_hash']


def test_failed_attempts_are_collated_and_unaffected_names_continue(tmp_path, monkeypatch):
    monkeypatch.setattr(scanner, '_load_form4_signals', lambda: {})
    def process(ticker, *a):
        if ticker == 'ERR':
            raise RuntimeError('isolated saved-data failure')
        if ticker == 'NONE':
            return {'acquisition_status': 'NO_DATA', 'reason': 'CHAIN_REQUIRED_FIELDS_UNAVAILABLE',
                    'capture': {'ticker': ticker, 'quotes': [{'quote_state': 'ONE_SIDED'}]}}
        return {'spot': 100, 'vms': {'score': 10, 'decision': 'WAIT', 'iv_rank_source': 'REAL',
                'iv': .3, 'rv': .4, 'vol_spread': .1, 'iv_rank': .5,
                'iv_rank_confidence': .9, 'iv_history_points': 52, 'compression': False,
                'term_slope': 0, 'skew': 0},
                'contracts': []}
    monkeypatch.setattr(scanner, 'process_ticker', process)
    contracts, vms = scanner.run_scan(['ABC', 'NONE', 'ERR'], set(), 'CUSTOM', 20, None)
    assert vms['ticker'].tolist() == ['ABC']
    census = {r['ticker']: r['status'] for r in contracts.attrs['scanner_acquisition']}
    assert census == {'ABC': 'SUCCESS', 'NONE': 'NO_DATA', 'ERR': 'ERROR'}
    assert contracts.attrs['scanner_captures'][0]['ticker'] == 'NONE'
    p = publication.publish_capture(tmp_path, {'run_id': 'PARTIAL'}, contracts, vms,
        acquisition=contracts.attrs['scanner_acquisition'], captures=contracts.attrs['scanner_captures'])
    assert p['status'] == 'PARTIAL'
    assert p['acquisition_counts'] == {'SUCCESS': 1, 'NO_DATA': 1, 'ERROR': 1}


def test_manifest_mutation_between_capture_and_handoff_is_rejected(tmp_path):
    p = _publish(tmp_path)
    path = Path(p['package_manifest'])
    data = json.loads(path.read_text())
    data['scanner_manifest_at'] = '2099-01-01T00:00:00Z'
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='changed'):
        build_shortlist(p, {'rows': []}, decision_clock='2026-12-02T11:00:00Z')


def test_saved_only_cli_exports_shortlist_without_importing_or_launching_evening(tmp_path, capsys):
    from scripts.build_scanner_shortlist import main
    p = _publish(tmp_path / 'capture')
    saved = tmp_path / 'intelligence.json'
    saved.write_text(json.dumps({'run_id': 'E1', 'revision': 'R1', 'rows': []}))
    assert main(['--manifest', p['package_manifest'], '--saved-intelligence', str(saved),
        '--decision-clock', '2026-12-02T11:00:00Z', '--output-dir', str(tmp_path / 'exports')]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output['candidate_count'] == 1
    receipt = output['receipt']
    assert receipt['receiver_validation'] == 'AWAITING_CLAUDE'
    handoff = json.loads(Path(receipt['json']).read_text())
    assert handoff['execution_allowed'] is False
    assert handoff['input_hashes']['saved_intelligence_file'] == publication.sha256(saved)
