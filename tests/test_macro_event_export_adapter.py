import base64
import hashlib
import json
from pathlib import Path

import pytest

from contracts.macro_event_export_adapter import prepare
from contracts.macro_feed_delivery import validate_feed, source_observation_time
from contracts.macro_manual_pickup import pickup


def raw_rows():
    return json.dumps([dict(schema_version='economic_event_packet_v1_0',
        event_id='PCE', event_name='Core PCE', region='US', currency='USD',
        release_time_utc='2026-11-25T13:30:00Z', status='NEW_RELEASE',
        actual=3.3, forecast=3.2, previous=3.1, surprise_score=20, confidence=98,
        manual_review_required=True, avshunter_route='MACRO_EVENT_WATCHLIST')]).encode()


def adapt(raw=None, **kwargs):
    raw = raw or raw_rows()
    return prepare(raw, expected_sha256=hashlib.sha256(raw).hexdigest(),
                   published_at_utc=kwargs.get('published', '2026-11-25T13:51:00Z'),
                   source_reference='producer report', **{k:v for k,v in kwargs.items() if k != 'published'})


def test_lossless_records_original_bytes_and_publication_clock():
    raw = raw_rows()
    packet = adapt(raw)
    validate_feed('events', packet)
    assert packet['events'] == json.loads(raw)
    assert base64.b64decode(packet['source_export_lineage']['original_base64']) == raw
    assert source_observation_time('events', packet) == '2026-11-25T13:51:00Z'
    assert packet['run_context']['market_observation_verified'] is False
    assert 'information_cutoff_utc' not in packet['run_context']


@pytest.mark.parametrize('mutate', [
    lambda p:p['events'][0].update(actual=99),
    lambda p:p['run_context'].update(information_cutoff_utc='2026-11-25T13:51:00Z'),
    lambda p:p['run_context'].update(market_observation_verified=True),
    lambda p:p['source_export_lineage'].update(original_sha256='0'*64),
    lambda p:p['run_context'].update(automatic_execution_enabled=True),
])
def test_tampering_blocked(mutate):
    packet = adapt()
    mutate(packet)
    with pytest.raises(ValueError):validate_feed('events', packet)


def test_cannot_guess_clock_or_accept_checksum_mismatch():
    with pytest.raises(ValueError, match='TIMESTAMP_REQUIRED'):adapt(published=None)
    with pytest.raises(ValueError, match='CHECKSUM_MISMATCH'):
        prepare(raw_rows(), expected_sha256='0'*64, published_at_utc='2026-11-25T13:51:00Z', source_reference='report')


@pytest.mark.parametrize('field,value', [('actual',True), ('confidence','98'),
    ('manual_review_required',False), ('orders',[{'buy':1}])])
def test_invalid_results_blocked(field,value):
    rows=json.loads(raw_rows()); rows[0][field]=value
    with pytest.raises(ValueError):adapt(json.dumps(rows).encode())


def test_new_filename_is_visible_and_unbound_batch_cannot_write(tmp_path):
    (tmp_path/'macro').mkdir()
    (tmp_path/'macro/avshunter_economic_events_us_20261125.json').write_bytes(raw_rows())
    config={'macro_directory':'macro','state_directory':'state','max_packet_bytes':10485760}
    report=pickup(tmp_path,config)
    assert report['status']=='NO_MANUAL_ORIGINALS'
    assert report['supplementary_files'][0]['status']=='SUPPLEMENTARY_REVIEW_REQUIRED'
    assert report['supplementary_files'][0]['ingested'] is False
    assert not (tmp_path/'state/prepared').exists()


def test_bound_results_reach_verified_union_idempotently(tmp_path):
    raw=raw_rows(); sha=hashlib.sha256(raw).hexdigest()
    home=tmp_path/'macro';home.mkdir()
    path=home/'avshunter_economic_events_us_20261125.json';path.write_bytes(raw)
    state=tmp_path/'state';state.mkdir()
    (state/'manual_source_registry.json').write_text(json.dumps([dict(source='events',
        expected_sha256=sha,source_chat='producer',source_message='message',
        producer_generated_at_utc='2026-11-25T13:51:00Z',producer_publication_reference='report')]))
    config={'macro_directory':'macro','state_directory':'state','max_packet_bytes':10485760,
        'default_manifest':'macro/incoming/manifest.json','expected_feeds':['events'],
        'producer_chat_ids':{'events':'producer'}}
    report=pickup(tmp_path,config)
    assert report['status']=='COMPLETE',report
    from contracts.macro_intake_integrity import verify_all
    verified=verify_all(tmp_path,config)
    assert verified['events']['packet']['events']==json.loads(raw)
    assert path.read_bytes()==raw
    assert pickup(tmp_path,config)['files'][0]['status']=='ALREADY_RECEIVED'


def test_native_missing_clock_uses_only_bound_publication_metadata():
    native=dict(schema_version='avshunter_us_economic_event_impact_v1_0',
        run_context=dict(manual_review_required=True,automatic_execution_enabled=False),
        events=[dict(event_id='claims',event_name='Claims',unknown=None)])
    packet=adapt(json.dumps(native).encode())
    assert packet['events']==native['events']
    validate_feed('events',packet)


def test_explicit_producer_cutoff_preserved_without_quote_freshness_claim():
    raw=raw_rows()
    packet=prepare(raw,expected_sha256=hashlib.sha256(raw).hexdigest(),
        information_cutoff_utc='2026-11-25T13:32:03Z',source_reference='verified original source message')
    validate_feed('events',packet)
    assert source_observation_time('events',packet)=='2026-11-25T13:32:03Z'
    assert packet['run_context']['timestamp_basis']=='PRODUCER_INFORMATION_CUTOFF'
    assert packet['run_context']['market_observation_verified'] is False


def test_materialized_union_keeps_older_events_without_claiming_single_source():
    from contracts.macro_feed_delivery import materialize_event_union
    packet=adapt()
    older={'event_id':'old','event_name':'Previously accepted'}
    view=materialize_event_union(packet,[older]+packet['events'])
    validate_feed('events',view)
    assert len(view['events'])==2
    assert view['latest_source_export_lineage']==packet['source_export_lineage']
    assert 'source_export_lineage' not in view
