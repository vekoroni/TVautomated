"""Saved scanner packages must hand evidence to Claude without running Evening."""
import json
from pathlib import Path

import pandas as pd
import pytest

from contracts.scanner_publication import publish_capture, load_capture
from contracts.scanner_shortlist import build_shortlist, write_shortlist


def package(tmp_path, *, run_id='S1', kind='PRODUCTION', contracts=None):
    contracts = contracts if contracts is not None else [
        {'ticker': 'ABC', 'option_symbol': 'ABC261218C00100000',
         'type': 'call', 'strike': 100, 'expiry': '2026-12-18',
         'bid': 1, 'ask': 1.1, 'olis_score': 80}]
    return publish_capture(tmp_path, {'run_id': run_id, 'run_kind': kind,
        'scanner_manifest_at': '2026-11-26T11:47:35Z', 'tiers_run': ['TIER1']},
        pd.DataFrame(contracts), pd.DataFrame([{'ticker': 'ABC', 'decision': 'WAIT'}]),
        acquisition=[{'ticker': 'ABC', 'status': 'SUCCESS'},
                     {'ticker': 'BAD', 'status': 'NO_DATA'}], captures=[])


def test_empty_run_does_not_relabel_old_csv(tmp_path):
    first = package(tmp_path)
    old = Path(first['files']['contracts']).read_bytes()
    empty = package(tmp_path, run_id='S2', contracts=[])
    assert pd.read_csv(empty['files']['contracts']).empty
    assert Path(first['files']['contracts']).read_bytes() == old
    assert load_capture(tmp_path / 'scanner_manifest.json')['run_id'] == 'S2'


def test_tamper_and_test_output_cannot_enter_production(tmp_path):
    p = package(tmp_path)
    Path(p['files']['contracts']).write_text('corrupted', encoding='utf8')
    with pytest.raises(ValueError, match='hash'):
        load_capture(tmp_path / 'scanner_manifest.json')
    test = package(tmp_path, kind='TEST')
    with pytest.raises(ValueError, match='TEST'):
        load_capture(Path(test['package_manifest']))


def test_busy_and_duplicate_do_not_overwrite_evidence(tmp_path):
    p = package(tmp_path)
    old = (tmp_path / 'scanner_manifest.json').read_bytes()
    with pytest.raises(FileExistsError):
        package(tmp_path)
    assert (tmp_path / 'scanner_manifest.json').read_bytes() == old
    (tmp_path / '.scanner_writer.lock').write_text('other writer')
    with pytest.raises(FileExistsError):
        package(tmp_path, run_id='S2')
    assert Path(p['files']['contracts']).exists()


def test_shortlist_saved_context_is_contract_matched_and_never_execution_ready(tmp_path):
    p = package(tmp_path)
    intelligence = {'run_id': 'E1', 'revision': 'R1', 'rows': [
        {'ticker': 'ABC', 'contract_symbol': 'ABC261218C00100000',
         'lab_verdict': 'MANUAL_REVIEW', 'planned_hold_sessions': 10,
         'direction': 'BULL', 'scenario_target_return_on_premium': .3,
         'contract_iv': .4, 'rank': 12}]}
    result = build_shortlist(p, intelligence, decision_clock='2026-12-02T12:00:00Z')
    row = result['rows'][0]
    assert row['context']['saved_intelligence']['lab_verdict'] == 'MANUAL_REVIEW'
    assert row['option_risk']['bid'] == 1 and row['option_risk']['ask'] == 1.1
    assert row['context']['selection_disposition'] == 'UNASSESSED'
    assert row['readiness'] == 'NEEDS_REFRESH'
    assert row['execution_allowed'] is False
    assert result['acquisition_counts'] == {'SUCCESS': 1, 'NO_DATA': 1}
    out = write_shortlist(tmp_path / 'handoffs', result)
    assert json.loads(Path(out['json']).read_text()) == result
    assert pd.read_csv(out['csv']).iloc[0]['option_symbol'] == 'ABC261218C00100000'
    intelligence['rows'][0]['contract_symbol'] = 'OTHER'
    different = build_shortlist(p, intelligence, decision_clock='2026-12-02T12:00:00Z')['rows'][0]
    assert different['context']['identity_comparison'] == 'DIFFERENT'
    assert different['option_risk']['matched_saved_contract'] is None
