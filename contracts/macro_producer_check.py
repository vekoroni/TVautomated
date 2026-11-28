"""Source-authored check receipts, separately bound to unchanged research bytes.

Receipt time and receipt transport time never replace source evidence clocks.
Only checks bound to a pre-registered producer checksum/message are accepted.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


def validate_check(packet, *, feed, sha256, evidence_cutoff, now, source_chat, source_message):
    from contracts.macro_feed_delivery import _stamp
    if not isinstance(source_chat, str) or not source_chat.strip() or not isinstance(source_message, str) or not source_message.strip():
        raise ValueError('PRODUCER_CHECK_SOURCE_PROVENANCE_REQUIRED')
    if packet.get('contract_version') != 'macro_producer_check_v1':
        raise ValueError('INVALID_PRODUCER_CHECK_CONTRACT')
    if packet.get('feed') != feed or packet.get('packet_sha256') != sha256:
        raise ValueError('PRODUCER_CHECK_PACKET_MISMATCH')
    if packet.get('outcome') not in {'NO_MATERIAL_CHANGE', 'MATERIAL_CHANGE'}:
        raise ValueError('INVALID_PRODUCER_CHECK_OUTCOME')
    if packet.get('source_chat') != source_chat or packet.get('source_message') != source_message:
        raise ValueError('PRODUCER_CHECK_SOURCE_MISMATCH')
    checked = _stamp(packet.get('checked_at_utc'))
    cutoff = _stamp(packet.get('evidence_cutoff_utc'))
    if cutoff != _stamp(evidence_cutoff):
        raise ValueError('PRODUCER_CHECK_EVIDENCE_MISMATCH')
    if checked > now or cutoff > checked:
        raise ValueError('INVALID_PRODUCER_CHECK_CHRONOLOGY')
    return packet


def _receive_check(path, *, root, config, now=None):
    from contracts.macro_feed_delivery import _decode, atomic_json, source_observation_time
    from contracts.macro_intake_integrity import verify_feed
    now = now or datetime.now(timezone.utc)
    root = Path(root); state = root / config['state_directory']
    raw = Path(path).read_bytes()
    if len(raw) > config['max_packet_bytes']:
        raise ValueError('PRODUCER_CHECK_TOO_LARGE')
    sha = hashlib.sha256(raw).hexdigest(); packet = _decode(raw)
    bindings = _decode((state / 'producer_check_registry.json').read_bytes())
    matches = [r for r in bindings if r.get('expected_sha256') == sha]
    if len(matches) != 1:
        raise ValueError('PRODUCER_CHECK_PROVENANCE_MISSING_OR_AMBIGUOUS')
    binding = matches[0]; feed = binding['source']
    length = binding.get('expected_byte_length') or binding.get('expected_bytes')
    if length is not None and len(raw) != length:
        raise ValueError('PRODUCER_CHECK_LENGTH_MISMATCH')
    allowed = set(config.get('producer_chat_aliases', {}).get(feed, []))
    if config.get('producer_chat_ids', {}).get(feed):
        allowed.add(config['producer_chat_ids'][feed])
    if not allowed or binding.get('source_chat') not in allowed:
        raise ValueError('PRODUCER_CHECK_CHAT_MISMATCH')
    materialized = verify_feed(root, config, feed)
    archive = state / 'archive' / (materialized['accepted_raw_sha256'] + '.json')
    evidence = source_observation_time(feed, _decode(archive.read_bytes()))
    validate_check(packet, feed=feed, sha256=materialized['accepted_raw_sha256'], evidence_cutoff=evidence,
                   now=now, source_chat=binding['source_chat'], source_message=binding['source_message'])
    destination = state / 'producer_checks' / (sha + '.json')
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and destination.read_bytes() != raw:
        raise ValueError('PRODUCER_CHECK_ARCHIVE_COLLISION')
    if not destination.exists():
        destination.write_bytes(raw)
    record = {'feed': feed, 'receipt_sha256': sha, 'packet_sha256': materialized['accepted_raw_sha256'],
              'source_chat': binding['source_chat'], 'source_message': binding['source_message'],
              'checked_at_utc': packet['checked_at_utc'], 'evidence_cutoff_utc': evidence,
              'received_at_utc': now.isoformat(), 'verification': 'SOURCE_CHECKSUM_AND_MESSAGE'}
    pointer = state / 'producer_checks' / (feed + '.latest.json')
    if pointer.exists():
        prior = _decode(pointer.read_bytes())
        from contracts.macro_feed_delivery import _stamp
        if _stamp(prior['checked_at_utc']) > _stamp(record['checked_at_utc']):
            raise ValueError('PRODUCER_CHECK_OUT_OF_ORDER')
    atomic_json(pointer, record)
    return record


def receive_check(path, *, root, config, now=None):
    from contracts.macro_feed_delivery import _lock
    with _lock(Path(root) / config['state_directory']):
        return _receive_check(path, root=root, config=config, now=now)


def load_checks(root, config, *, now=None):
    """Reverify archived receipt bytes and source bindings on every consumption."""
    from contracts.macro_feed_delivery import _decode
    now = now or datetime.now(timezone.utc)
    root = Path(root); state = root / config['state_directory']; result = {}
    for feed in config['expected_feeds']:
        pointer = state / 'producer_checks' / (feed + '.latest.json')
        if not pointer.exists():
            result[feed] = {'status': 'UNVERIFIED', 'reason': 'NO_PRODUCER_CHECK_RECEIPT'}
            continue
        try:
            record = _decode(pointer.read_bytes())
            raw = (state / 'producer_checks' / (record['receipt_sha256'] + '.json')).read_bytes()
            if hashlib.sha256(raw).hexdigest() != record['receipt_sha256']:
                raise ValueError('PRODUCER_CHECK_HASH_MISMATCH')
            bindings = _decode((state / 'producer_check_registry.json').read_bytes())
            matching = [r for r in bindings if r.get('expected_sha256') == record['receipt_sha256']]
            if len(matching) != 1 or matching[0].get('source') != feed or any(matching[0].get(k) != record.get(k) for k in ('source_chat', 'source_message')):
                raise ValueError('PRODUCER_CHECK_BINDING_MISMATCH')
            allowed = set(config.get('producer_chat_aliases', {}).get(feed, []))
            if config.get('producer_chat_ids', {}).get(feed):
                allowed.add(config['producer_chat_ids'][feed])
            if record.get('source_chat') not in allowed:
                raise ValueError('PRODUCER_CHECK_CHAT_MISMATCH')
            from contracts.macro_intake_integrity import verify_feed
            from contracts.macro_feed_delivery import source_observation_time
            materialized = verify_feed(root, config, feed)
            packet = _decode(raw)
            original = _decode((state / 'archive' / (materialized['accepted_raw_sha256'] + '.json')).read_bytes())
            validate_check(packet, feed=feed, sha256=materialized['accepted_raw_sha256'],
                           evidence_cutoff=source_observation_time(feed, original), now=now,
                           source_chat=record['source_chat'], source_message=record['source_message'])
            result[feed] = {**packet, 'status': 'VERIFIED', 'receipt_sha256': record['receipt_sha256']}
        except (ValueError, OSError, KeyError, TypeError) as error:
            result[feed] = {'status': 'SUPERSEDED' if str(error) == 'PRODUCER_CHECK_PACKET_MISMATCH' else 'INVALID', 'reason': str(error)}
    return result
