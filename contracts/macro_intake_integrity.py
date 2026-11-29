"""Read-only binding between accepted raw research and materialized inputs."""
import hashlib
import json
import os
from pathlib import Path


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def verify_feed(root, config, feed, accepted=None):
    from contracts.macro_feed_delivery import FILES, _decode, validate_feed
    root = Path(root)
    state = root / config['state_directory']
    registry = _decode((state / 'accepted.json').read_bytes())
    record = accepted or registry.get(feed)
    if not record:
        raise ValueError('ACCEPTED_FEED_MISSING:' + feed)
    archive = state / 'archive' / (record['sha256'] + '.json')
    raw = archive.read_bytes()
    if digest(raw) != record['sha256']:
        raise ValueError('ACCEPTED_ARCHIVE_HASH_MISMATCH:' + feed)
    packet = _decode(raw)
    validate_feed(feed, packet)
    path = root / config['macro_directory'] / FILES[feed]
    published = path.read_bytes()
    if record.get('published_sha256') and digest(published) != record['published_sha256']:
        raise ValueError('REGISTERED_PUBLISHED_HASH_MISMATCH:' + feed)
    if feed == 'events':
        # The Events view is a union, not an original producer export. Verify
        # every ledger version against its original raw archive, then the view.
        ledger = _decode((state / 'events.json').read_bytes())
        sources = {}
        events = []
        for event_id, item in ledger.items():
            sha = item['source_sha256']
            if sha not in sources:
                body = (state / 'archive' / (sha + '.json')).read_bytes()
                if digest(body) != sha:
                    raise ValueError('EVENT_ARCHIVE_HASH_MISMATCH')
                doc = _decode(body); validate_feed('events', doc)
                sources[sha] = {e['event_id']: e for e in doc['events']}
            if sources[sha].get(event_id) != item['event']:
                raise ValueError('EVENT_LEDGER_SOURCE_MISMATCH')
            events.append(item['event'])
        from contracts.macro_feed_delivery import materialize_event_union
        expected = materialize_event_union(packet, events)
        expected_raw = json.dumps(expected, indent=2, allow_nan=False).replace('\n', os.linesep).encode('utf-8')
        if digest(published) != digest(expected_raw):
            raise ValueError('MATERIALIZED_HASH_MISMATCH:events')
    elif digest(published) != record['sha256']:
        raise ValueError('MATERIALIZED_HASH_MISMATCH:' + feed)
    if feed == 'usmi' and packet.get('packet_revision') != record['revision']:
        raise ValueError('ACCEPTED_REVISION_MISMATCH:usmi')
    return {'feed': feed, 'accepted_raw_sha256': record['sha256'],
            'published_sha256': digest(published), 'revision': record['revision'],
            'source_observation_at_utc': record.get('source_observation_at_utc'),
            'source_path': str(path), 'raw': published, 'packet': _decode(published)}


def verify_all(root, config):
    return {feed: verify_feed(root, config, feed) for feed in config['expected_feeds']}
