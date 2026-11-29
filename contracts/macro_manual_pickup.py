"""Local original-file pickup only; never generates research or invokes providers."""
import hashlib
import json
import os
import re
from pathlib import Path

from contracts.macro_feed_delivery import _decode, _stamp, atomic_json, source_observation_time, validate_feed, FILES
from contracts.macro_export_receipt import identify_feed, receive_export


def bind_original(path, raw, packet, feed, sources):
    digest = hashlib.sha256(raw).hexdigest()
    try:
        zone = Path(str(path) + ':Zone.Identifier').read_text(encoding='utf-8-sig')
    except OSError:
        zone = ''
    urls = {url.strip() for url in re.findall(r'^(?:HostUrl|ReferrerUrl)=(.+)$', zone, re.M)}
    matches = []
    for source in sources:
        if source.get('source') != feed or source.get('status') == 'SCHEMA_REJECTED_QUARANTINED':
            continue
        expected = source.get('expected_sha256') or source.get('accepted_sha256')
        reference = source.get('reference')
        # Filenames alone never establish original message provenance.
        matched = expected == digest or (reference and reference in urls)
        if not matched:
            continue
        if expected and expected != digest:
            raise ValueError('SOURCE_CHECKSUM_MISMATCH')
        length = source.get('expected_byte_length') or source.get('expected_bytes')
        if length is not None and len(raw) != length:
            raise ValueError('SOURCE_BYTE_LENGTH_MISMATCH')
        revision = source.get('expected_revision') or source.get('native_revision')
        if feed == 'usmi' and revision is not None and packet.get('packet_revision') != revision:
            raise ValueError('SOURCE_REVISION_MISMATCH')
        matches.append(source)
    identities = {(s.get('source_chat'), s.get('source_message')) for s in matches}
    if len(identities) != 1:
        raise ValueError('SOURCE_PROVENANCE_AMBIGUOUS_OR_MISSING')
    return matches[0]


def pickup(root, config):
    root = Path(root)
    home = root / config['macro_directory']
    from contracts.macro_supplementary_inventory import inspect_results
    supplementary = inspect_results(home, config['max_packet_bytes'])
    registry = root / config['state_directory'] / 'manual_source_registry.json'
    sources = _decode(registry.read_bytes()) if registry.exists() else []
    # Supplementary schemas require explicit source registration. Unregistered
    # historical research stays visibly unassessed, as before, not silently fed
    # into synthesis and not a reason to poison an unrelated accepted batch.
    bound_hashes = {s.get('expected_sha256') or s.get('accepted_sha256') for s in sources
                    if s.get('source') == 'events' and s.get('status') != 'SCHEMA_REJECTED_QUARANTINED'}
    bound_results = {item['file'] for item in supplementary if item.get('sha256') in bound_hashes}
    candidates = [p for p in home.glob('*.json') if p.name.lower() in {FILES['usmi'], FILES['news']} or re.match(
        r'^(?:avshunter_us_money_index_.+|avshunter_macro_enrichment_delta_.+|avshunter_us_economic_event_payload_.+|AVSHUNTER_Economic_Events_Consolidated_.+)\.json$', p.name, re.I) or p.name in bound_results]
    if not candidates:
        report = {'status': 'NO_MANUAL_ORIGINALS', 'files': [], 'supplementary_files': supplementary}
        previous_report = root / config['state_directory'] / 'manual_pickup_latest.json'
        if previous_report.exists():
            atomic_json(previous_report, report)
        return report
    accepted_path = root / config['state_directory'] / 'accepted.json'
    accepted = _decode(accepted_path.read_bytes()) if accepted_path.exists() else {}
    results, pending = [], []
    for path in candidates:
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(home.resolve()):
                raise ValueError('MANUAL_SOURCE_PATH_ESCAPE')
            with path.open('rb') as stream:
                raw = stream.read(config['max_packet_bytes'] + 1)
            if len(raw) > config['max_packet_bytes']:
                raise ValueError('EXPORT_EXCEEDS_SIZE_LIMIT')
            packet = _decode(raw)
            is_results = isinstance(packet, list) or (isinstance(packet, dict) and packet.get('schema_version') == 'economic_event_packet_v1_0')
            if is_results:
                from contracts.macro_event_export_adapter import event_records
                try:
                    event_records(packet)
                except ValueError as error:
                    raise ValueError('ORIGINAL_EXPORT_ENVELOPE_REQUIRED') from error
                feed = 'events'
            else:
                feed = identify_feed(packet)
            adapted = None
            if feed == 'events' and (is_results or not source_observation_time(feed, packet)):
                source = bind_original(path, raw, packet, feed, sources)
                from contracts.macro_event_export_adapter import prepare
                adapted = prepare(raw, expected_sha256=hashlib.sha256(raw).hexdigest(),
                    published_at_utc=source.get('producer_generated_at_utc'),
                    information_cutoff_utc=source.get('producer_information_cutoff_utc'),
                    source_reference=source.get('producer_publication_reference'))
                packet = adapted
            validate_feed(feed, packet)
            observed = source_observation_time(feed, packet)
            if not observed:
                raise ValueError('SOURCE_OBSERVATION_TIMESTAMP_MISSING')
            intake_raw = json.dumps(adapted, indent=2, allow_nan=False).replace('\n', os.linesep).encode('utf-8') if adapted else raw
            if len(intake_raw) > config['max_packet_bytes']:
                raise ValueError('ADAPTED_EXPORT_EXCEEDS_SIZE_LIMIT')
            digest = hashlib.sha256(intake_raw).hexdigest()
            if path.name.lower() in {FILES['usmi'], FILES['news']} and accepted.get(feed, {}).get('sha256') == digest:
                from contracts.macro_intake_integrity import verify_feed
                verify_feed(root, config, feed)
                results.append({'file': path.name, 'sha256': digest, 'status': 'ALREADY_RECEIVED'})
                continue
            receipt = root / config['state_directory'] / 'transport_receipts' / (digest + '.json')
            if receipt.exists() and path.name.lower() not in {FILES['usmi'], FILES['news']}:
                prior = _decode(receipt.read_bytes())
                status = prior.get('delivery', {}).get('feeds', {}).get(feed, {}).get('status')
                if status not in {'ACCEPTED', 'DUPLICATE'}:
                    raise ValueError('PRIOR_RECEIPT_NOT_ACCEPTED_NO_UNCHANGED_RETRY')
                results.append({'file': path.name, 'sha256': digest, 'status': 'ALREADY_RECEIVED'})
                continue
            source = bind_original(path, raw, packet, feed, sources)
            pending.append((_stamp(observed), path, digest, source, adapted))
        except (ValueError, OSError, KeyError, TypeError) as error:
            results.append({'file': path.name, 'status': 'BLOCKED', 'error': str(error)})
    # Do not partially apply a batch with unknown provenance or invalid packets.
    if any(r['status'] == 'BLOCKED' for r in results):
        results.extend({'file': p.name, 'sha256': h, 'status': 'DEFERRED_BATCH_VALIDATION'}
                       for _, p, h, _, _ in pending)
    else:
        for _, path, digest, source, adapted in sorted(pending, key=lambda row: (row[0], row[1].name)):
            receive_path = path
            if adapted:
                receive_path = root / config['state_directory'] / 'prepared' / (digest + '.json')
                # Match the adapter identity exactly; atomic_json uses platform newline translation.
                atomic_json(receive_path, adapted)
                digest = hashlib.sha256(receive_path.read_bytes()).hexdigest()
            record = receive_export(receive_path, root=root, config=config,
                source_chat=source['source_chat'], source_message=source['source_message'],
                expected_sha256=digest, transport='USER_DOWNLOADED_ORIGINAL_MANUAL_FOLDER',
                retain_other_feeds=False)
            feed = record['feed']
            status = record['delivery']['feeds'].get(feed, {}).get('status')
            results.append({'file': path.name, 'sha256': digest, 'status': status})
            if status not in {'ACCEPTED', 'DUPLICATE'}:
                break
    report = {'status': 'BLOCKED_MANUAL_DELIVERY' if any(r['status'] not in
        {'ACCEPTED', 'DUPLICATE', 'ALREADY_RECEIVED'} for r in results) else 'COMPLETE',
        'files': results, 'supplementary_files': supplementary}
    delivered = {r['file']:r['status'] for r in results}
    for item in supplementary:
        if delivered.get(item['file']) in {'ACCEPTED','DUPLICATE','ALREADY_RECEIVED'}:
            item.update(ingested=True,status='INGESTED_LOSSLESS_ADVISORY_ADAPTER')
    # Individual receives in a validated batch must not retain other overwritten
    # download views mid-batch. Once all are accepted, publish one complete,
    # checksum-bound retained manifest for the runner's next integrity check.
    if report['status']=='COMPLETE' and accepted_path.exists() and config.get('default_manifest'):
        current=_decode(accepted_path.read_bytes())
        if all(feed in current for feed in config.get('expected_feeds',[])):
            from contracts.macro_intake_integrity import verify_all
            from contracts.macro_feed_delivery import _lock
            with _lock(root/config['state_directory']):
                current=_decode(accepted_path.read_bytes())
                verify_all(root,config)
                atomic_json(root/config['default_manifest'],{
                    'contract_version':'macro_delivery_manifest_v1',
                    'packets':[{'feed':feed,'revision':current[feed]['revision'],
                        'generated_at_utc':current[feed]['generated_at_utc'],
                        'sha256':current[feed]['sha256'],'no_material_change':True}
                        for feed in config['expected_feeds']]})
    atomic_json(root / config['state_directory'] / 'manual_pickup_latest.json', report)
    return report
