"""PROV-01 (S10): the Evening assessment's source hash covers every input and policy the assessment reads.

Business rule: an assessment can never change while its recorded source hash stays the same. Changing any input
the assessment reads changes the hash; unchanged inputs give an identical hash; routes, verdicts, ranking fields and
the assessment identity are unchanged by this provenance fix. Lane B decision logic is not changed.
"""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('handoff', ROOT / 'tests/test_evening_assessment_handoff.py')
_handoff = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_handoff)
candidate = _handoff.candidate

from domain import evening_assessment as ea  # noqa: E402


def sha(**changes):
    return ea.assess_evening(candidate(**changes), run_id='TEST')['evening_assessment_source_sha256']


def test_unchanged_inputs_give_an_identical_hash():
    assert sha() == sha()


@pytest.mark.parametrize('field,value', [
    ('lab_verdict', 'BLOCKED'),                       # read at :134 to keep an upstream safety block (PROV-01)
    ('morning_data_state', 'PARTIAL'),                # read at :81; decides the Morning carry branch
    ('crossing_state', 'CROSSING_PUBLISHED'),          # copied into the payload
    ('monetisation_clock_state', 'PUBLISHED'),         # copied into the payload
    ('monetisation_n_q50', 7),                         # every monetisation_* field is copied into the payload
])
def test_every_input_the_assessment_reads_changes_the_hash(field, value):
    assert sha(**{field: value}) != sha()


def test_the_spread_policy_and_the_source_hash_version_are_hashed(monkeypatch):
    base = sha()
    monkeypatch.setattr(ea, 'SPREAD_POLICY', {**dict(ea.SPREAD_POLICY), 'executable_max': 0.5})
    assert sha() != base
    inputs = ea.source_inputs(candidate(), 'TEST')
    assert inputs['source_hash_version'] == ea.SOURCE_HASH_VERSION
    assert inputs['spread_policy']['executable_max'] == ea.SPREAD_POLICY['executable_max']


def test_payload_records_the_source_hash_version_and_keeps_the_consumer_contract():
    f = ea.assess_evening(candidate(), run_id='TEST')
    p = json.loads(f['evening_assessment_json'])
    assert p['version'] == f['evening_assessment_version'] == 'evening_opportunity_assessment_v1'   # Lab contract
    assert p['source_hash_version'] == ea.SOURCE_HASH_VERSION and p['source_sha256'] == f['evening_assessment_source_sha256']


@pytest.mark.parametrize('changes', [{}, {'lab_verdict': 'BLOCKED'}, {'contract_oi': 2}, {'planned_hold_sessions': 21}])
def test_routes_identity_and_ranking_fields_are_unchanged(changes, monkeypatch):
    row = candidate(**changes)
    after = ea.assess_evening(row, run_id='TEST')
    # The legacy source receipt (without the PROV-01 additions) yields the same decision.
    legacy = dict(ea.source_inputs(row, 'TEST'))
    for k in ('lab_verdict', 'morning_data_state', 'crossing_state', 'spread_policy', 'source_hash_version', 'monetisation_inputs'):
        legacy.pop(k, None)
    monkeypatch.setattr(ea, 'source_inputs', lambda r, run_id: legacy)
    before = ea.assess_evening(row, run_id='TEST')
    for k in ('evening_assessment_route', 'evening_assessment_label', 'evening_assessment_reasons',
              'evening_assessment_warnings', 'evening_assessment_id'):
        assert after[k] == before[k]
    pa, pb = json.loads(after['evening_assessment_json']), json.loads(before['evening_assessment_json'])
    for k in ('legacy_verdict', 'ranking_basis', 'selection_owner', 'authority', 'scenarios', 'contract_state'):
        assert pa[k] == pb[k]


def test_nonfinite_inputs_stay_missing_in_the_receipt_never_zero():
    inputs = ea.source_inputs(candidate(monetisation_n_q50=float('nan'), crossing_state=float('inf')), 'TEST')
    assert inputs['monetisation_inputs']['monetisation_n_q50'] is None and inputs['crossing_state'] is None


def test_audit_list_names_every_read_field_and_policy_with_its_line():
    audit = ea.SOURCE_AUDIT
    names = {a['input'] for a in audit}
    assert {'lab_verdict', 'morning_data_state', 'crossing_state', 'monetisation_*', 'SPREAD_POLICY',
            'valuation_policy', 'crossing_config', 'TARGET_NAMING_VERSION'} <= names
    assert all(a['hashed'] for a in audit) and all(a['read_at'].startswith('domain/') for a in audit)
