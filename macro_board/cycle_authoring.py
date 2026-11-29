"""S9 authoring owner (28 Nov 2026): plain-English validator messages and the AVSHUNTER approval ledger.

Approval is recorded by AVSHUNTER (tools/macro_narrative.py approve, run by ACK), never inside the authored file.
At build time a ledger record whose content hash matches the file applies the approval in memory only; any edit
to the content needs a new approval. The binding itself is the existing v2 check in cycle_governance.validate_input.
"""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

from .cycle_io import digest

# Validator messages (cycle_governance / cycle_narrative / operating_cycle) in plain English, with the fix.
PLAIN = {
    'Research contract requires': 'A required top-level field is missing ({detail}). Add it; the template has every field.',
    'Research must remain identified and advisory': 'Set "author" to your name and keep "authority" as ADVISORY_ONLY.',
    'Evidence cannot postdate authorship': '"evidence_cutoff_utc" is later than "authored_at_utc": the evidence must be dated before you wrote.',
    'Explicit approval state required': 'Keep "approval": {"state": "RESEARCH_DRAFT"}. Approval is recorded separately with the approve command.',
    'ACK approval must bind exact input contents': 'The file was changed after approval, or carries a hand-written approval. Set the approval back to RESEARCH_DRAFT and approve again with the approve command.',
    'Approval predates authorship': 'The approval time is before "authored_at_utc". Approve again after authoring.',
    'Duplicate event ID': 'Two event calls share a call_id. Give each call its own call_id.',
    'Prospective outcome window predates authorship': 'An event call window starts before "authored_at_utc". A call must look forward from when it was written.',
    'Probability constraints require a common horizon': 'Two calls joined by a relationship end on different dates. Related calls must share the same window end (one deadline).',
    'Implied event cannot have smaller probability': 'An IMPLIES relationship is broken: if A implies B, then P(A) must not exceed P(B).',
    'Complement probabilities must sum to one': 'A COMPLEMENT pair does not add up to 1. Make the two probabilities sum to exactly 1.',
    'Unknown probability relationship': 'A relationship must be IMPLIES or COMPLEMENT.',
    'Unknown scenario partition': 'market_scenarios.partition must be ORDERED_EXHAUSTIVE (or NOT_ASSERTED if you assert no scenarios).',
    'Final residual world required': 'The last scenario must be the residual world ("residual": true), covering everything else.',
    'Duplicate market world': 'Two scenarios share a world_id. Give each its own world_id.',
    'Observable scenario conditions required': 'Each non-residual scenario needs at least one measurable condition (metric, operator, level).',
    'Invalid market boundary': 'A scenario condition needs a metric, an operator (GT, GE, LT, LE) and a number for the level.',
    'Residual must be last only': 'Only the last scenario may be residual.',
    'Market metric requires ETF, kind and baseline session': 'Each scenario metric needs a definition: kind ABSOLUTE_RETURN or RELATIVE_RETURN, an ETF and a baseline session.',
    'Relative metric needs benchmark': 'A RELATIVE_RETURN metric needs a benchmark ETF.',
    'Exhaustive probabilities must sum to one': 'The scenario probabilities must add up to exactly 1 (residual included).',
    'ETF expression requires': 'An ETF expression is missing a field ({detail}).',
    'Explicit forecast basis required': 'Each ETF expression needs forecast_basis ABSOLUTE or RELATIVE.',
    'Relative forecast needs benchmark': 'A RELATIVE ETF expression needs a benchmark.',
    'Duplicate ETF expression ID': 'Two ETF expressions share an expression_id.',
    'Cover must reference an exact expression': 'covering_position must be the expression_id of another expression, or null for no cover.',
    'ETF outside governed registry': 'An ETF expression names an ETF outside the board registry.',
    'ETF expression must mark every declared world': 'Each ETF expression must mark every scenario in world_marks (WIN, LOSE or UNASSESSED).',
    'Probability must be explicit unknown or finite 0..1': 'A probability must be a number from 0 to 1 (or null while unknown).',
    'Authored evidence is newer than the cycle cutoff': 'The evidence cutoff is after the build\'s information cutoff; the file cannot be used for this build.',
    'Resolution rule requires': 'An event call resolution is missing {detail}. Each call names the series, source, unit, operator, level, sampling, vintage and its window.',
    'Invalid outcome window': 'An event call window ends before it starts.',
    'Unknown sampling policy': 'resolution.sampling must be AT_DEADLINE or ANY_CROSSING.',
    'Unknown vintage policy': 'resolution.vintage must be FIRST_PUBLISHED or AS_READ.',
    'Invalid threshold': 'An event call needs an operator (GT, GE, LT, LE, EQ) and a number for the level.',
    'Change rule needs pinned baseline': 'A change-from-baseline call needs the baseline value, its observation time and its source hash.',
    'Future baseline': 'The baseline is observed after the call window starts.',
    'Oil requires exact benchmark/contract/settlement/roll rule': 'An oil call must name the benchmark, contract, settlement and roll rule (WTI /CL, ACK Q6).',
    'Every authored call requires a unique stable call_id': 'Every call needs its own call_id.',
    'Call requires': 'A legacy call is missing {detail}.',
    'Authored input must be advisory': 'Keep "authority" as ADVISORY_ONLY.',
}


def plain(message: str) -> str:
    for key, text in PLAIN.items():
        if message.startswith(key):
            detail = message[len(key):].strip(' :') or 'see the template'
            return text.format(detail=detail)
    return message


def content_sha256(author: dict) -> str:
    """The digest validate_input binds an approval to: the whole authored input except the approval block."""
    content = deepcopy(author)
    content.pop('approval', None)
    return digest(content)


def apply_ledger_approval(author: dict, ledger: Path) -> dict:
    """In memory only: a RESEARCH_DRAFT file whose exact content ACK approved in the ledger reads as approved."""
    if not author or author.get('input_contract_version') != 'macro_research_input_v2':
        return author
    if (author.get('approval') or {}).get('state') != 'RESEARCH_DRAFT' or not Path(ledger).is_file():
        return author
    sha = content_sha256(author)
    rows = [json.loads(x) for x in Path(ledger).read_text(encoding='utf-8').splitlines() if x.strip()]
    match = [r for r in rows if r.get('content_sha256') == sha and r.get('approved_by') == 'ACK']
    if not match:
        return author
    latest = max(match, key=lambda r: r['approved_at_utc'])
    out = deepcopy(author)
    out['approval'] = {'state': 'ACK_APPROVED_ADVISORY', 'approved_by': 'ACK', 'approved_at_utc': latest['approved_at_utc'],
                       'content_sha256': sha, 'recorded_by': 'AVSHUNTER_APPROVAL_LEDGER'}
    return out


__all__ = ['PLAIN', 'plain', 'content_sha256', 'apply_ledger_approval']
