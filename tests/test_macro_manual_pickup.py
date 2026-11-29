import hashlib
import json
import subprocess
import sys
from pathlib import Path

from contracts import macro_manual_pickup as manual

FIXTURES = Path(__file__).parent / 'fixtures' / 'macro_delivery_20261022'
CONFIG = {'macro_directory': 'macro', 'state_directory': 'state', 'max_packet_bytes': 10485760}


def put(root, name, raw):
    p = root / 'macro' / name
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(raw)
    return p


def registry(root, entries):
    (root / 'state').mkdir(exist_ok=True)
    (root / 'state/manual_source_registry.json').write_text(json.dumps(entries))


def binding(feed, raw):
    return {'source': feed, 'expected_sha256': hashlib.sha256(raw).hexdigest(),
            'expected_byte_length': len(raw), 'source_chat': 'producer', 'source_message': feed + '-message'}


def test_three_originals_validated_and_received_without_changing_bytes(tmp_path, monkeypatch):
    entries, original = [], {}
    names = {'usmi': 'avshunter_us_money_index_rev93.json',
             'news': 'avshunter_macro_enrichment_delta_new.json',
             'events': 'avshunter_us_economic_event_payload_new.json'}
    for feed, name in names.items():
        raw = (FIXTURES / (feed + '.json')).read_bytes()
        original[name] = raw
        put(tmp_path, name, raw)
        entries.append(binding(feed, raw))
    registry(tmp_path, entries)
    received = []
    def receive(path, **kwargs):
        assert kwargs['retain_other_feeds'] is False
        feed = manual.identify_feed(json.loads(path.read_bytes()))
        received.append((feed, kwargs['source_message'], path.read_bytes()))
        return {'feed': feed, 'delivery': {'feeds': {feed: {'status': 'ACCEPTED'}}}}
    monkeypatch.setattr(manual, 'receive_export', receive)
    result = manual.pickup(tmp_path, CONFIG)
    assert result['status'] == 'COMPLETE'
    assert {x[0] for x in received} == {'usmi', 'news', 'events'}
    for name, raw in original.items():
        assert (tmp_path / 'macro' / name).read_bytes() == raw


def test_unbound_original_blocks_whole_batch_not_inferred_from_filename(tmp_path, monkeypatch):
    usmi = (FIXTURES / 'usmi.json').read_bytes()
    put(tmp_path, 'avshunter_us_money_index_rev93.json', usmi)
    put(tmp_path, 'avshunter_macro_enrichment_delta_new.json', (FIXTURES / 'news.json').read_bytes())
    registry(tmp_path, [binding('usmi', usmi)])
    monkeypatch.setattr(manual, 'receive_export', lambda *a, **k: (_ for _ in ()).throw(AssertionError('partial intake')))
    report = manual.pickup(tmp_path, CONFIG)
    assert report['status'] == 'BLOCKED_MANUAL_DELIVERY'
    assert any(x.get('error') == 'SOURCE_PROVENANCE_AMBIGUOUS_OR_MISSING' for x in report['files'])


def test_invalid_canonical_downloads_block_and_generated_views_stay_excluded(tmp_path):
    for name in ['economic_events_latest.json', 'avshunter_us_money_index.json',
                 'avshunter_macro_enrichment_delta.json', 'macro_intelligence_latest.json']:
        put(tmp_path, name, b'{}')
    assert manual.pickup(tmp_path, CONFIG)['status'] == 'BLOCKED_MANUAL_DELIVERY'


def test_bare_events_list_rejected_before_intake(tmp_path):
    put(tmp_path, 'avshunter_us_economic_event_payload_new.json', b'[{"event_id":"x"}]')
    result = manual.pickup(tmp_path, CONFIG)
    assert result['status'] == 'BLOCKED_MANUAL_DELIVERY'
    assert result['files'][0]['error'] == 'ORIGINAL_EXPORT_ENVELOPE_REQUIRED'


def test_cli_invalid_manual_file_stops_without_overlay_or_model_output(tmp_path):
    root = Path(__file__).resolve().parents[1]
    config = json.loads((root / 'config/macro_delivery_v1.json').read_text())
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config/macro_delivery_v1.json').write_text(json.dumps(config))
    home = tmp_path / config['macro_directory']
    home.mkdir(parents=True)
    (home / 'avshunter_us_economic_event_payload_new.json').write_text('[]')
    result = subprocess.run([sys.executable, '-B', str(root / 'scripts/sync_macro_feeds.py'),
                             '--root', str(tmp_path)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 1
    assert 'BLOCKED_MANUAL_DELIVERY' in result.stdout
    assert not (home / 'macro_advisory_latest.json').exists()
    assert not (home / 'macro_intelligence_latest.json').exists()
