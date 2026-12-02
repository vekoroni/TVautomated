"""Standalone scanner -> Claude handoff. Evidence only, never execution authority.

Uses a pinned scanner package and an explicit saved intelligence snapshot. It
does not import or launch the orchestrator, a provider, or Lane B. Contract
economics are reusable only on an exact identity match, never by ticker alone.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import csv
import hashlib
import io
import json
from pathlib import Path

import pandas as pd

from contracts.scanner_publication import clean, json_bytes, load_capture, sha256
from domain.scanner_evidence import quote_state

VERSION = 'scanner_standalone_handoff_v1'

# Bounded projection of saved CSV intelligence, not a second intelligence engine.
# The original file/hash remains the source for fields not projected here.
INTELLIGENCE_FIELDS = tuple('ticker run_id revision thesis_id contract_symbol option_symbol recommended_contract '
    'lab_verdict rank direction option_direction option_type planned_hold_sessions remaining_hold_sessions '
    'anticipated_sessions_q80 anticipated_reachable_level anticipated_level_q50 anticipated_level '
    'thesis_trigger_level trigger_level invalidation_price target_price '
    'contract_bid contract_ask contract_iv contract_delta contract_oi contract_volume '
    'expiry expiration strike selected_quote_timestamp_utc valuation_time_basis '
    'scenario_exit_sessions scenario_target_return_on_premium scenario_invalidation_return_on_premium '
    'scenario_stall_return_on_premium scenario_target_earnings_iv_return_on_premium '
    'valuation_cost_basis valuation_entry_cost_usd_per_share valuation_iv_basis '
    'monetisation_clock_state n20_q50 n20_q80 n30_q50 n30_q80 '
    'evening_assessment_state evening_assessment_reasons evidence_status'.split())


def read_saved_intelligence(path):
    path = Path(path)
    if path.suffix.lower() == '.csv':
        csv.field_size_limit(2 ** 30)
        with path.open(encoding='utf-8-sig', newline='') as stream:
            rows = [{k: v for k, v in row.items() if k in INTELLIGENCE_FIELDS}
                    for row in csv.DictReader(stream)]
        runs = {r['run_id'] for r in rows if r.get('run_id')}
        result = {'run_id': next(iter(runs)) if len(runs) == 1 else None,
                  'revision': None, 'rows': rows, 'projected_fields': INTELLIGENCE_FIELDS,
                  'snapshot_status': 'SAVED_CSV_PROJECTION_REVISION_UNKNOWN'}
    else:
        result = json.loads(path.read_text(encoding='utf8'))
    result = dict(result)
    result['input_file'] = str(path.resolve())
    result['input_file_sha256'] = sha256(path)
    return result


def _symbol(row):
    # recommended_contract may be prose or a JSON object, not an exact identity.
    for key in ('option_symbol', 'contract_symbol'):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip().removeprefix('O:')
    return None


def _clock(value):
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, timezone.utc)
        result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def build_shortlist(capture, intelligence, *, decision_clock):
    clock = _clock(decision_clock)
    if clock is None:
        raise ValueError('decision_clock must be timezone-aware')
    # Verify files anew, even when the caller already loaded the pointer.
    if capture.get('package_manifest_sha256') and sha256(capture['package_manifest']) != capture['package_manifest_sha256']:
        raise ValueError('scanner package changed before handoff')
    package = load_capture(capture['package_manifest'])
    if {k: v for k, v in capture.items() if k != 'package_manifest_sha256'} != package:
        raise ValueError('scanner manifest metadata changed before handoff')
    contracts = pd.read_csv(package['files']['contracts'], keep_default_na=False).to_dict('records')
    acquisition = json.loads(Path(package['files']['acquisition']).read_text(encoding='utf8'))
    captures = json.loads(Path(package['files']['capture_evidence']).read_text(encoding='utf8'))
    intelligence = clean(intelligence)
    if not isinstance(intelligence, dict):
        raise ValueError('saved intelligence must be an object')
    saved_rows = intelligence.get('rows', intelligence.get('signals', []))
    if not isinstance(saved_rows, list):
        raise ValueError('saved intelligence rows must be a list')
    by_ticker = {}
    for source in saved_rows:
        by_ticker.setdefault(str(source.get('ticker', '')).strip().upper(), []).append(source)
    # Existing scanner freshness rule; no new quote-age veto or economic filter.
    max_age_seconds = float(package.get('max_age_hours', 24)) * 3600
    rows = []
    for ordinal, candidate in enumerate(contracts):
        candidate = clean(candidate)
        for key in ('request_parameters', 'deliverable'):
            value = candidate.get(key)
            if isinstance(value, str) and value.startswith(('{', '[')):
                try:
                    candidate[key] = json.loads(value)
                except json.JSONDecodeError:
                    pass  # preserve legacy text, never evaluate a Python representation
        ticker = str(candidate.get('ticker', '')).upper()
        symbol = _symbol(candidate)
        quote = quote_state(candidate.get('bid'), candidate.get('ask'), candidate.get('indicative_mid') or None)
        saved = by_ticker.get(ticker, [])
        matches = [r for r in saved if symbol and _symbol(r) == symbol]
        matched = matches[0] if len(matches) == 1 else None
        comparison = ('EXACT_MATCH' if matched else 'AMBIGUOUS' if len(matches) > 1
                      else 'DIFFERENT' if symbol and any(_symbol(r) for r in saved) else 'UNKNOWN')
        at = _clock(candidate.get('provider_quote_time'))
        age = (clock - at).total_seconds() if at else None
        reasons = []
        if quote != 'OBSERVED_TWO_SIDED':
            reasons.append(quote)
        if not symbol:
            reasons.append('EXACT_CONTRACT_IDENTITY_MISSING')
        if age is None:
            reasons.append('PROVIDER_QUOTE_TIME_MISSING')
        elif age < 0:
            reasons.append('QUOTE_AFTER_DECISION_CLOCK')
        elif age > max_age_seconds:
            reasons.append('SAVED_QUOTE_STALE')
        if not candidate.get('raw_evidence_hash') or package.get('evidence_status') != 'CAPTURED':
            reasons.append('RAW_QUOTE_PROVENANCE_UNAVAILABLE')
        if not matched:
            reasons.append('MATCHED_CONTRACT_INTELLIGENCE_UNAVAILABLE')
        if any(candidate.get(k) in (None, '') for k in ('currency', 'multiplier', 'deliverable')):
            reasons.append('CONTRACT_TERMS_PARTIAL')
        if quote != 'OBSERVED_TWO_SIDED':
            state = 'EXCLUDED_INVALID_QUOTE'
        elif any(r in reasons for r in ('PROVIDER_QUOTE_TIME_MISSING', 'QUOTE_AFTER_DECISION_CLOCK', 'SAVED_QUOTE_STALE')):
            state = 'NEEDS_REFRESH'
        elif reasons:
            state = 'INCOMPLETE'
        else:
            state = 'REQUIRES_LANE_B_VALIDATION'
        spread = None
        if quote == 'OBSERVED_TWO_SIDED':
            bid, ask = float(candidate['bid']), float(candidate['ask'])
            spread = 100 * (ask - bid) / ((ask + bid) / 2)
        rows.append({
            'row_id': hashlib.sha256(json_bytes([package['run_id'], ordinal, candidate])).hexdigest(),
            'ticker': ticker, 'option_symbol': symbol,
            'readiness': state, 'reasons': reasons, 'execution_allowed': False,
            'authority': 'ADVISORY_ONLY', 'selection_authority': 'CLAUDE_LANE_B_AND_ACK',
            'structure': {'saved_thesis': saved[0] if len(saved) == 1 else None,
                          'saved_thesis_count': len(saved), 'scope': 'SAVED_CONTEXT_NOT_NEW_ANALYSIS'},
            'option_risk': {**candidate, 'quote_state': quote,
                            'quote_evidence_state': ('CAPTURED_PROVIDER_SIDES' if candidate.get('raw_evidence_hash')
                                and package.get('evidence_status') == 'CAPTURED' else 'UNVERIFIED_LEGACY_SIDES'),
                            'spread_pct_mid': spread, 'quote_age_seconds': age,
                            'matched_saved_contract': matched,
                            'monetisation_state': 'SAVED_EXACT_CONTRACT_CONTEXT' if matched else 'UNASSESSED',
                            'costs_and_iv_stress': 'AS_RECORDED_ONLY_NOT_RECOMPUTED'},
            'context': {
                'origin_sources': ['OPTIONS_SCANNER'], 'scanner_run_id': package['run_id'],
                'scanner_nominated': True, 'delivery_state': 'CONTEXT_ONLY',
                'selection_disposition': 'UNASSESSED', 'identity_comparison': comparison,
                'saved_intelligence': saved[0] if len(saved) == 1 else None,
                'saved_intelligence_run_id': intelligence.get('run_id'),
                'saved_intelligence_revision': intelligence.get('revision'),
                'source_manifest': package['package_manifest'],
                'source_capture_time': package.get('scanner_manifest_at', package.get('timestamp')),
                'candidate_clock_not_refreshed': True,
            },
            'morning': {'state': 'NOT_RUN', 'not_required_for_scanner_research': True},
        })
    intelligence_clock = _clock(intelligence.get('created_at_utc') or intelligence.get('as_of'))
    return clean({
        'schema': VERSION, 'calc_version': VERSION, 'scanner_run_id': package['run_id'],
        'decision_clock': clock.isoformat(), 'run_kind': 'SAVED_REPLAY',
        'authority': 'ADVISORY_ONLY', 'execution_allowed': False,
        'source_manifest': package['package_manifest'],
        'input_hashes': {**package['hashes'], 'scanner_manifest': sha256(package['package_manifest']),
                         'saved_intelligence': hashlib.sha256(json_bytes(intelligence)).hexdigest()},
        'saved_intelligence_run_id': intelligence.get('run_id'),
        'saved_intelligence_revision': intelligence.get('revision'),
        'saved_intelligence_time': intelligence.get('created_at_utc') or intelligence.get('as_of'),
        'saved_intelligence_clock_state': ('AFTER_REPLAY_CLOCK_CONTEXT_ONLY' if intelligence_clock and intelligence_clock > clock
                                           else 'RECORDED' if intelligence_clock else 'UNKNOWN'),
        'saved_intelligence_file': intelligence.get('input_file'),
        'saved_intelligence_file_sha256': intelligence.get('input_file_sha256'),
        'source_evidence_status': package['evidence_status'],
        'acquisition_census': package['acquisition_census'],
        'acquisition_counts': dict(Counter(r['status'] for r in acquisition)),
        'acquisition': acquisition, 'candidate_count': len(rows),
        'readiness_counts': dict(Counter(r['readiness'] for r in rows)),
        'captured_quote_states': dict(Counter(q.get('quote_state', 'UNASSESSED')
            for c in captures for q in c.get('quotes', []))),
        'quote_exclusions': [{'ticker': c.get('ticker'), 'option_symbol': q.get('option_symbol'),
            'quote_state': q.get('quote_state', 'UNASSESSED'), 'quote': q.get('last_quote'),
            'reason': 'INVALID_EXECUTABLE_QUOTE', 'raw_evidence_hash': q.get('raw_evidence_hash')}
            for c in captures for q in c.get('quotes', [])
            if q.get('quote_state') != 'OBSERVED_TWO_SIDED'],
        'rows': rows,
    })


def write_shortlist(root, handoff):
    """Immutable JSON/CSV handoff, with four consumed evidence families."""
    content = json_bytes(handoff)
    digest = hashlib.sha256(content).hexdigest()
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    folder = root / f"{handoff['scanner_run_id']}_{digest[:16]}"
    folder.mkdir()  # explicit new version; never overwrite prior handoff
    path = folder / 'shortlist.json'
    with path.open('xb') as stream:
        stream.write(content)
    text = io.StringIO(newline='')
    columns = ['ticker', 'option_symbol', 'readiness', 'reasons', 'execution_allowed',
               'structure', 'option_risk', 'context', 'morning']
    writer = csv.DictWriter(text, fieldnames=columns)
    writer.writeheader()
    for row in handoff['rows']:
        writer.writerow({k: json.dumps(row[k], allow_nan=False, sort_keys=True)
                         if isinstance(row[k], (dict, list)) else row[k] for k in columns})
    csv_path = folder / 'handoff.csv'
    with csv_path.open('xb') as stream:
        stream.write(text.getvalue().encode('utf8'))
    receipt = {'schema': VERSION, 'json': str(path), 'csv': str(csv_path),
               'hashes': {'json': sha256(path), 'csv': sha256(csv_path)},
               'delivery_state': 'RECORDED_FOR_CLAUDE', 'receiver_validation': 'AWAITING_CLAUDE'}
    with (folder / 'receipt.json').open('xb') as stream:
        stream.write(json_bytes(receipt))
    return receipt
