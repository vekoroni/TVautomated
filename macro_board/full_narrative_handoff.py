"""One FULL response -> immutable research draft -> explicit ACK approval.

No provider, scheduler, trading or contract-selection capability lives here.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

from .cycle_io import atomic, digest, encoded, immutable, writer

VERSION = 'full_narrative_handoff_v1'
RESPONSE_KEY = 'macro_narrative_draft'
SECTIONS = ('transmission', 'house_view', 'wrong_worlds', 'central_bank_vs_price',
            'confirmation_divergence', 'etf_book', 'what_changes_our_mind')
FIELDS = {'transmission', 'house_view', 'market_scenarios', 'event_forecasts',
          'probability_constraints', 'central_bank_vs_price', 'confirmation_divergence',
          'etf_book', 'what_changes_our_mind', 'forced_flow_predictions', 'section_status'}
SYSTEM_FIELDS = {'approval', 'authority', 'author', 'as_of_utc', 'authored_at_utc',
                 'evidence_cutoff_utc', 'draft_handoff', 'input_contract_version'}


def clock(value):
    stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('Narrative clock requires timezone')
    return stamp.astimezone(timezone.utc)


def split_response(response):
    """No mutation, and no draft field may leak into the legacy decision packet."""
    legacy = deepcopy(dict(response))
    draft = legacy.pop(RESPONSE_KEY, None)
    if isinstance(legacy.get('extras'), dict) and RESPONSE_KEY in legacy['extras']:
        legacy['extras'].pop(RESPONSE_KEY)
        draft = {'invalid_response_location': 'Draft must be a separate top-level block, not legacy extras'}
    return legacy, draft


def evidence_registry(manifest):
    result = {}
    for entry in manifest.get('entries', []):
        key, sha = entry.get('key'), entry.get('sha256')
        if key and re.fullmatch('[0-9a-f]{64}', str(sha)):
            if key in result and result[key]['sha256'] != sha:
                raise ValueError('Conflicting narrative source identity: ' + key)
            result[key] = {'sha256': sha, 'filename': entry.get('filename'),
                           'observation_dates': entry.get('observation_dates', [])}
    return result


def prompt_contract(manifest):
    """Additive output instructions inside the existing, bounded FULL request."""
    refs = {k: v['sha256'] for k, v in evidence_registry(manifest).items()}
    return '''
ADDITIONAL MACRO/ETF RESEARCH DRAFT — same response, no extra request.
Keep every legacy macro field unchanged in meaning. Add ONE top-level macro_narrative_draft.
This is authored LLM research, ADVISORY_ONLY, RESEARCH_DRAFT, never ACK-approved,
never measured truth, a ticker judgement, an order, or a contract recommendation.
Write concise content (roughly 1200 tokens total); preserve space for the legacy packet.
Do not return approval, authority, author, timestamps, input_contract_version or draft_handoff
inside this block: trusted code stamps those. Do not derive a probability from conviction,
an index score or a hit rate. Unknown probability is null, not 0 or 0.5.
The draft has these keys:
- transmission: {statement: plain-English causal interpretation, limitations: [...]}
- house_view: {statement: one sentence or null, probability: authored 0..1 or null,
  probability_basis: AUTHORED_JUDGEMENT_UNCALIBRATED}
- market_scenarios: {partition: NOT_ASSERTED} when no supported quantified worlds;
  otherwise use macro_research_input_v2 ORDERED_EXHAUSTIVE worlds, a common future
  horizon_utc, explicit ABSOLUTE_RETURN/RELATIVE_RETURN metric_definitions with ETF,
  baseline_session and benchmark for relative returns, measurable conditions and
  a final residual world. Authored probabilities must sum to 1; do not invent them.
- event_forecasts: [] unless making an evidence-backed prospective call; each has
  call_id, label, probability (or null), resolution {series,source,unit,operator,
  level,sampling: AT_DEADLINE or ANY_CROSSING,vintage: AS_READ or FIRST_PUBLISHED,
  window_start_utc,window_end_utc}. No backdated windows or invented priced Fed path.
- probability_constraints: [] or declared IMPLIES/COMPLEMENT relationships.
- central_bank_vs_price: {our_call: text or null, priced_call: text or null,
  evidence: [source ids], limitations: [...]}; a futures MODEL is not a measured Fed call.
- confirmation_divergence: {statement: text, supporting: [...], contrary: [...]}
- etf_book: [] if no supported expression; otherwise 1-3 ETF-only expressions with
  expression_id, etf, forecast_basis: ABSOLUTE or RELATIVE, benchmark if relative,
  deadline_utc, rationale, trigger, invalidation, killer_event, covering_position
  (another exact expression_id or null), world_marks for EVERY declared world
  (WIN/FLAT/LOSE/UNASSESSED). Marks describe the ETF thesis, NEVER option returns.
  No option contracts, strikes, expiries, sizes, orders or ticker ranking.
- what_changes_our_mind: {conditions: [...], limitations: [...]}; measurable where
  evidence supports a level, otherwise explicitly UNASSESSED, never a fabricated level.
- section_status: one object for each transmission,house_view,wrong_worlds,
  central_bank_vs_price,confirmation_divergence,etf_book,what_changes_our_mind.
  Each is {status: DRAFT or UNASSESSED or NOT_APPLICABLE, reason: nonempty text,
  evidence_refs: [exact source ids below]}. DRAFT requires content and >=1 source.
  NOT_APPLICABLE is allowed ONLY for an empty ETF book with a genuine no-expression
  reason. UNASSESSED is valid where evidence cannot support a judgement.
Known calendar dates alone do not predict directional flows. Do not invent a forecast
to fill a section. No probability, interpretation or trade becomes ACK-approved here.
Evidence reference registry (reference these ids; do not invent source identities):
''' + json.dumps(refs, sort_keys=True, separators=(',', ':'))


def validate_generated_author(author, policy):
    """Strict extension to v2; explicit gaps are permitted, invented approvals are not."""
    handoff = author.get('draft_handoff') or {}
    if handoff.get('version') != VERSION:
        raise ValueError('Unknown narrative handoff version')
    if author.get('authority') != 'ADVISORY_ONLY' or author.get('source_kind') != 'LLM':
        raise ValueError('Generated research must remain labelled advisory LLM judgement')
    registry = handoff.get('evidence_registry') or {}
    if not registry or any(not re.fullmatch('[0-9a-f]{64}', str(v.get('sha256'))) for v in registry.values()):
        raise ValueError('Hash-bound narrative evidence registry required')
    statuses = author.get('section_status') or {}
    if set(statuses) != set(SECTIONS):
        raise ValueError('Every authored narrative section requires an explicit status')
    for key, row in statuses.items():
        if not isinstance(row, dict) or set(row) != {'status', 'reason', 'evidence_refs'} or row.get('status') not in {'DRAFT', 'UNASSESSED', 'NOT_APPLICABLE'} or not isinstance(row.get('reason'), str) or not row['reason'].strip():
            raise ValueError('Invalid narrative section status: ' + key)
        refs = row.get('evidence_refs')
        if not isinstance(refs, list) or any(ref not in registry for ref in refs):
            raise ValueError('Unknown narrative evidence reference: ' + key)
        if row['status'] == 'NOT_APPLICABLE' and (key != 'etf_book' or author.get('etf_book')):
            raise ValueError('NOT_APPLICABLE is only an explicitly empty ETF book')
        data = (author.get('market_scenarios', {}).get('worlds') or author.get('event_forecasts')) if key == 'wrong_worlds' else author.get(key)
        if row['status'] == 'DRAFT' and (not data or not refs):
            raise ValueError('Draft narrative section needs content and evidence: ' + key)
        if key == 'house_view' and row['status'] == 'DRAFT' and not str((data or {}).get('statement') or '').strip():
            raise ValueError('Draft house view needs a supported statement')
    p = (author.get('house_view') or {}).get('probability')
    if p is not None and (type(p) not in (int, float) or not 0 <= p <= 1):
        raise ValueError('House probability must be an authored finite 0..1 or explicit null')
    from .cycle_governance import validate_input
    validate_input(author)
    from .cycle_narrative import validate_author_input
    validate_author_input(author, check_generated=False)
    worlds = {w['world_id'] for w in author.get('market_scenarios', {}).get('worlds', [])}
    if worlds and author['market_scenarios'].get('partition') != 'ORDERED_EXHAUSTIVE':
        raise ValueError('Generated worlds require the declared validated scenario partition')
    for metric in author.get('market_scenarios', {}).get('metric_definitions', {}).values():
        if metric.get('etf') not in policy['etf_registry'] or (metric.get('benchmark') is not None and metric['benchmark'] not in policy['etf_registry']):
            raise ValueError('Generated scenario metric outside governed ETF registry')
    allowed_series = set(policy.get('series_units', {})) | set(policy.get('tripwire_registry', {}).get('series', {})) | set(policy.get('etf_registry', []))
    if any(c['resolution']['series'] not in allowed_series for c in author.get('event_forecasts', [])):
        raise ValueError('Generated event call outside governed macro/ETF series')
    for expression in author.get('etf_book', []):
        if expression.get('etf') not in policy['etf_registry']:
            raise ValueError('ETF outside governed registry')
        if any(k in expression for k in ('contract', 'strike', 'expiry', 'quantity', 'order', 'option_quote', 'option_scenario', 'option_scenarios_by_world', 'option_stress_scenarios')):
            raise ValueError('Contract selection/order fields are outside the narrative handoff')
        if set(expression) - {'expression_id', 'etf', 'forecast_basis', 'benchmark', 'deadline_utc', 'rationale', 'trigger', 'invalidation', 'killer_event', 'covering_position', 'world_marks', 'stance', 'evidence_refs'}:
            raise ValueError('Unknown ETF playbook field; no contract or execution extensions')
        if any(ref not in registry for ref in expression.get('evidence_refs', [])):
            raise ValueError('Unknown ETF expression evidence reference')
        if clock(expression['deadline_utc']) <= clock(author['authored_at_utc']):
            raise ValueError('ETF expression deadline must be prospective')
        if not all(expression.get(k) for k in ('rationale', 'trigger', 'invalidation', 'killer_event')):
            raise ValueError('ETF expression needs rationale, trigger, invalidation and killer event')
        marks = expression.get('world_marks') or {}
        if set(marks) != worlds or any(v not in {'WIN', 'FLAT', 'LOSE', 'UNASSESSED'} for v in marks.values()):
            raise ValueError('ETF thesis must explicitly mark every declared world')


def prepare_author(draft, manifest, evidence_cutoff, authored_at, policy):
    if not isinstance(draft, dict) or set(draft) - FIELDS:
        raise ValueError('Narrative draft has unknown/system-owned fields')
    if len(encoded(draft)) > 16384:
        raise ValueError('Narrative draft exceeds 16384-byte bound')
    if not re.fullmatch('[0-9a-f]{64}', str(manifest.get('manifest_sha256'))):
        raise ValueError('Narrative input manifest hash required')
    if clock(evidence_cutoff) > clock(authored_at):
        raise ValueError('Evidence cutoff cannot postdate authorship')
    required = {'transmission', 'house_view', 'market_scenarios', 'event_forecasts',
                'central_bank_vs_price', 'confirmation_divergence', 'etf_book', 'what_changes_our_mind', 'section_status'}
    if not required <= set(draft):
        raise ValueError('Narrative draft missing sections: ' + ','.join(sorted(required-set(draft))))
    for key in ('transmission', 'house_view', 'market_scenarios', 'central_bank_vs_price', 'confirmation_divergence', 'what_changes_our_mind', 'section_status'):
        if not isinstance(draft[key], dict):
            raise ValueError('Narrative section must be an object: ' + key)
    for key in ('event_forecasts', 'etf_book', 'probability_constraints', 'forced_flow_predictions'):
        if key in draft and not isinstance(draft[key], list):
            raise ValueError('Narrative calls/expressions must be arrays: ' + key)
    if not {'statement', 'probability'} <= set(draft['house_view']) or (draft['house_view']['statement'] is not None and not isinstance(draft['house_view']['statement'], str)):
        raise ValueError('House view requires an explicit statement/probability (null is unknown)')
    author = deepcopy(draft)
    if len(author.get('etf_book', [])) > 3 or len(author.get('event_forecasts', [])) > 4 or len(author.get('market_scenarios', {}).get('worlds', [])) > 4:
        raise ValueError('Narrative draft exceeds bounded expression/call/world counts')
    author.update(input_contract_version='macro_research_input_v2', authority='ADVISORY_ONLY',
                  author='Claude FULL synthesis research draft', source_kind='LLM',
                  as_of_utc=evidence_cutoff, evidence_cutoff_utc=evidence_cutoff,
                  authored_at_utc=authored_at, approval={'state': 'RESEARCH_DRAFT'},
                  draft_handoff={'version': VERSION, 'input_manifest_id': manifest.get('manifest_id'),
                                 'input_manifest_sha256': manifest['manifest_sha256'],
                                 'runtime_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                                 'evidence_registry': evidence_registry(manifest)})
    validate_generated_author(author, policy)
    return author


def publish_handoff(draft, *, response, manifest, evidence_cutoff, authored_at, macro_dir, state_dir,
                    policy, update_mode='FULL', schema_valid=True, raw_response=None, response_metadata=None):
    """Capture every attempt, install only valid auto-owned drafts, never self-approve."""
    if update_mode != 'FULL':
        return {'version': VERSION, 'status': 'NOT_APPLICABLE_NON_FULL', 'installed': False}
    macro_dir, state_dir = Path(macro_dir), Path(state_dir)
    captured = raw_response.encode('utf-8') if raw_response is not None else encoded(response)
    source_sha = hashlib.sha256(captured).hexdigest()
    receipt = {'version': VERSION, 'status': 'MISSING_DRAFT', 'installed': False,
               'runtime_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
               'authority': 'ADVISORY_ONLY', 'approval_state': 'RESEARCH_DRAFT',
               'input_manifest_sha256': manifest.get('manifest_sha256'),
               'response_sha256': source_sha, 'evidence_cutoff_utc': evidence_cutoff,
               'authored_at_utc': authored_at, 'capture_kind': 'PROVIDER_TEXT' if raw_response is not None else 'PARSED_RESPONSE_CANONICAL_JSON',
               'provider_receipt': {k: (response_metadata or {}).get(k) for k in ('response_id', 'request_id', 'model', 'stop_reason')}}
    with writer(state_dir / 'handoff_writer'):
        immutable(state_dir / 'response_captures' / (source_sha + '.txt'), captured)
        author = None
        if draft is not None:
            try:
                if not schema_valid:
                    raise ValueError('Legacy macro schema invalid; draft not installed')
                author = prepare_author(draft, manifest, evidence_cutoff, authored_at, policy)
                author['draft_handoff']['provider_receipt'] = receipt['provider_receipt']
            except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as exc:
                receipt.update(status='REJECTED_DRAFT', reason=str(exc))
        if author is not None:
            data = encoded(author); author_sha = hashlib.sha256(data).hexdigest()
            immutable(state_dir / 'drafts' / (author_sha + '.json'), data)
            target = macro_dir / 'macro_narrative_input.json'
            active = state_dir / 'active_draft.json'
            owned = not target.exists() or target.read_bytes() == data
            if target.exists() and active.exists():
                previous = json.loads(active.read_bytes())
                owned = owned or hashlib.sha256(target.read_bytes()).hexdigest() == previous.get('author_sha256')
                if owned:
                    prior = json.loads(target.read_bytes())
                    if clock(prior.get('evidence_cutoff_utc')) > clock(evidence_cutoff):
                        owned = False
            receipt.update(author_sha256=author_sha, draft=str(state_dir / 'drafts' / (author_sha + '.json')),
                           status='DRAFT_READY_FOR_ACK' if owned else 'DRAFT_QUEUED_MANUAL_INPUT_PRESERVED')
            if owned:
                if target.exists():
                    old = target.read_bytes()
                    immutable(state_dir / 'input_preimages' / (hashlib.sha256(old).hexdigest() + '.json'), old)
                atomic(target, data)
                receipt['installed'] = True
                atomic(active, encoded(receipt))
        rid = digest(receipt)
        immutable(state_dir / 'handoff_runs' / (rid + '.json'), encoded(receipt))
        atomic(state_dir / 'handoff_latest.json', encoded(receipt))
    return receipt
