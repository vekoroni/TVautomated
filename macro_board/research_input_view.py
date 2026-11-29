"""Presentation of the exact research bound to a saved analysis; no intake or model calls.

Ranked qualitative v3 scenarios are not quantified exhaustive market worlds.
Neither an unknown probability nor an explicit stand-aside is a failed calculation.
"""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re

from contracts.macro_v3_intake import SUPERSEDES, load_config


def research_view(narrative, output_dir, repository):
    registry = (narrative.get('governance', {}).get('draft_handoff') or {}).get('evidence_registry', {})
    cfg = load_config()
    feeds, originals = {}, {}
    for key, kind in [('v3_news_narrative', 'news_narrative'), ('v3_event_calendar', 'event_calendar')]:
        entry = registry.get(key)
        if not entry:
            feeds[key] = {'status': 'NOT_BOUND_TO_THIS_ANALYSIS'}
            continue
        sha = entry.get('sha256', '')
        if not re.fullmatch('[a-f0-9]{64}', sha):
            raise ValueError('Invalid bound v3 research hash: ' + key)
        retained = Path(output_dir) / 'accepted_feed_evidence' / (sha + '.json')
        archive = Path(repository) / cfg['state_directory'] / 'archive' / (sha + '.json')
        raw = (retained if retained.exists() else archive).read_bytes()
        if hashlib.sha256(raw).hexdigest() != sha:
            raise ValueError('Bound v3 research hash mismatch: ' + key)
        doc = json.loads(raw)
        if doc.get('contract_version') != cfg['feeds'][kind]['contract_version']:
            raise ValueError('Bound v3 research contract mismatch: ' + key)
        clock = lambda s: datetime.fromisoformat(s.replace('Z', '+00:00'))
        age = (clock(narrative['information_cutoff_utc']) - clock(doc['generated_at_utc'])).total_seconds() / 3600
        if age < 0:
            raise ValueError('Bound v3 research postdates the analysis: ' + key)
        feeds[key] = {'status': 'VERIFIED_BOUND_INPUT', 'sha256': sha,
                      'contract_version': doc['contract_version'], 'generated_at_utc': doc['generated_at_utc'],
                      'evidence_cutoff_utc': doc.get('evidence_cutoff_utc'), 'run_id': doc.get('run_id'),
                      'age_hours_at_analysis': round(age, 1),
                      'freshness_at_analysis': 'STALE' if age > cfg['stale_after_hours'] else 'CURRENT',
                      'supersedes': SUPERSEDES[kind]}
        if kind == 'news_narrative':
            feeds[key]['narrative'] = doc.get('narrative') or {}
            feeds[key]['unknowns'] = doc.get('unknowns') or []
        else:
            feeds[key]['release_count'] = len(doc.get('releases') or [])
            feeds[key]['central_bank_decision_count'] = len(doc.get('central_bank_decisions') or [])
        originals[sha] = raw
    count = sum(f['status'] == 'VERIFIED_BOUND_INPUT' for f in feeds.values())
    sections = {s['key']: s['data'] for s in narrative.get('sections', [])}
    house, book = sections.get('house_view', {}), sections.get('etf_book', {})
    source = feeds['v3_news_narrative'].get('narrative') or {}
    return {'version': 'macro_research_input_view_v1',
            'status': 'VERIFIED_V3_RESEARCH' if count == 2 else 'PARTIAL_V3_RESEARCH' if count else 'LEGACY_RESEARCH_ONLY',
            'feeds': feeds,
            'precedence': 'Bound v3 research takes precedence over overlapping legacy research; measured values retain authority.',
            'assessment': {
                'house_view': ('DRAFT_PRESENT_PROBABILITY_NOT_SUPPLIED' if house.get('probability') is None else 'DRAFT_PRESENT')
                              if house.get('statement') else 'MISSING_HOUSE_VIEW',
                'scenarios': 'RANKED_QUALITATIVE_NO_PROBABILITIES' if source.get('scenarios') else 'NOT_SUPPLIED',
                'central_bank_call': 'PRESENT' if sections.get('central_bank_vs_price', {}).get('our_call') else 'NOT_SUPPLIED',
                'option_valuation': 'NOT_APPLICABLE_NO_ETF_EXPRESSION'
                                    if book.get('status') == 'NOT_APPLICABLE' and not book.get('expressions')
                                    else narrative.get('governance', {}).get('valuation_readiness', 'OPTION_PAYOFF_UNASSESSED')},
            'limitations': ['Verified input identity is not independent verification of GPT claims.',
                           'Freshness is measured at the original analysis cutoff, not at this display refresh.',
                           'Qualitative v3 scenarios do not supply probabilities, calibrated forecasts or option payoffs.']}, originals
