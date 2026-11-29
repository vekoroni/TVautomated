"""Lossless, explicit-clock compatibility for advisory economic-result exports.

Original bytes are embedded in the derived archive. Publication time is supplied
from a verified producer binding, never inferred from filename/mtime/release time.
"""
import base64
import copy
import hashlib
import math

from contracts.macro_feed_delivery import _decode, _stamp


def event_records(packet):
    if isinstance(packet, dict) and packet.get('schema_version') == 'avshunter_us_economic_event_impact_v1_0':
        from contracts.macro_feed_delivery import validate_event_packet
        validate_event_packet(packet)
        return packet['events']
    rows = packet if isinstance(packet, list) else [packet]
    if not rows:
        raise ValueError('EMPTY_RESULTS_EXPORT')
    ids = set()
    for row in rows:
        if not isinstance(row, dict) or row.get('schema_version') != 'economic_event_packet_v1_0':
            raise ValueError('UNSUPPORTED_RESULTS_SCHEMA')
        if row.get('manual_review_required') is not True or row.get('avshunter_route') != 'MACRO_EVENT_WATCHLIST':
            raise ValueError('RESULTS_ADVISORY_ONLY_REQUIRED')
        for key in ('automatic_execution', 'automatic_execution_enabled', 'execution_approved'):
            if key in row and row[key] is not False:
                raise ValueError('RESULTS_EXECUTION_AUTHORITY_FORBIDDEN')
        for key in ('selected_contract', 'order', 'orders', 'execution_permission'):
            if row.get(key) not in (None, '', [], {}):
                raise ValueError('RESULTS_EXECUTION_AUTHORITY_FORBIDDEN')
        for key in ('event_id', 'event_name', 'region', 'currency', 'release_time_utc'):
            if not isinstance(row.get(key), str) or not row[key].strip():
                raise ValueError('MISSING_RESULTS_FIELD:' + key)
        _stamp(row['release_time_utc'])
        for key in ('actual', 'forecast', 'previous', 'surprise_score', 'confidence'):
            value = row.get(key)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
                raise ValueError('INVALID_RESULTS_NUMBER:' + key)
        if row['event_id'] in ids:
            raise ValueError('DUPLICATE_RESULTS_IDENTITY')
        ids.add(row['event_id'])
    return rows


def prepare(raw, *, expected_sha256, published_at_utc=None, information_cutoff_utc=None, source_reference):
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError('SOURCE_CHECKSUM_MISMATCH')
    if published_at_utc and information_cutoff_utc:
        raise ValueError('AMBIGUOUS_PRODUCER_CLOCK')
    clock = information_cutoff_utc or published_at_utc
    if not clock:
        raise ValueError('PRODUCER_PUBLICATION_TIMESTAMP_REQUIRED')
    _stamp(clock)
    if not isinstance(source_reference, str) or not source_reference.strip():
        raise ValueError('PRODUCER_PUBLICATION_REFERENCE_REQUIRED')
    original = _decode(raw)
    rows = event_records(original)
    packet = copy.deepcopy(original) if isinstance(original, dict) and 'events' in original else {
        'schema_version': 'avshunter_us_economic_event_impact_v1_0', 'events': copy.deepcopy(rows)}
    context = packet.setdefault('run_context', {})
    # A native observation clock must never be overwritten by an adapter.
    from contracts.macro_feed_delivery import source_observation_time
    if source_observation_time('events', packet):
        raise ValueError('NATIVE_SOURCE_CLOCK_ALREADY_PRESENT')
    context.update(manual_review_required=True,
                   automatic_execution_enabled=False,
                   timestamp_basis='PRODUCER_INFORMATION_CUTOFF' if information_cutoff_utc else 'PRODUCER_PUBLICATION_NOT_MARKET_OBSERVATION',
                   market_observation_verified=False)
    context['information_cutoff_utc' if information_cutoff_utc else 'generated_utc'] = clock
    packet['source_export_lineage'] = {
        'adapter_version': 'economic_results_lossless_v1',
        'original_sha256': expected_sha256, 'original_byte_length': len(raw),
        'original_base64': base64.b64encode(raw).decode('ascii'),
        'producer_publication_reference': source_reference,
        'producer_published_at_utc': published_at_utc,
        'producer_information_cutoff_utc': information_cutoff_utc,
        'limitations': ['ADVISORY_ONLY', 'NOT_INDEPENDENTLY_FACT_CHECKED',
                        'MEASUREMENTS_AND_REVISIONS_ARE_NOT_INDEPENDENT_CATALYSTS',
                        'SOURCE_CONFIDENCE_AND_SURPRISE_ARE_NOT_TRADING_PROBABILITIES']}
    validate_lineage(packet)
    return packet


def validate_lineage(packet):
    lineage = packet.get('source_export_lineage')
    if lineage is None:
        return
    if not isinstance(lineage, dict) or lineage.get('adapter_version') != 'economic_results_lossless_v1':
        raise ValueError('UNSUPPORTED_EVENT_ADAPTER_LINEAGE')
    try:
        raw = base64.b64decode(lineage['original_base64'], validate=True)
        if len(raw) != lineage['original_byte_length'] or hashlib.sha256(raw).hexdigest() != lineage['original_sha256']:
            raise ValueError('EVENT_ADAPTER_ORIGINAL_HASH_MISMATCH')
        original = _decode(raw)
        rows = event_records(original)
        if packet.get('events') != rows:
            raise ValueError('EVENT_ADAPTER_RECORDS_CHANGED')
        context = packet.get('run_context') or {}
        published = lineage.get('producer_published_at_utc')
        cutoff = lineage.get('producer_information_cutoff_utc')
        if bool(published) == bool(cutoff):
            raise ValueError('AMBIGUOUS_PRODUCER_CLOCK')
        _stamp(cutoff or published)
        key = 'information_cutoff_utc' if cutoff else 'generated_utc'
        basis = 'PRODUCER_INFORMATION_CUTOFF' if cutoff else 'PRODUCER_PUBLICATION_NOT_MARKET_OBSERVATION'
        if context.get(key) != (cutoff or published) or context.get('timestamp_basis') != basis or context.get('market_observation_verified') is not False:
            raise ValueError('EVENT_ADAPTER_CLOCK_MISMATCH')
        if not cutoff and (context.get('information_cutoff_utc') or context.get('information_cutoff')):
            raise ValueError('EVENT_ADAPTER_CANNOT_INVENT_OBSERVATION_CUTOFF')
        if not lineage.get('producer_publication_reference'):
            raise ValueError('PRODUCER_PUBLICATION_REFERENCE_REQUIRED')
    except (KeyError, TypeError) as error:
        raise ValueError('INVALID_EVENT_ADAPTER_LINEAGE') from error
