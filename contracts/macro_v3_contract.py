"""Macro automations v3 contract checks (ACK D-8, 27-28 Nov 2026). Advisory, read-only, no dependencies.

Validates a v3 ChatGPT file (news and narrative, or event calendar) against its JSON Schema (the subset of draft
2020-12 the two contracts use) and the v3 rules: size cap, forbidden field names, unique ranks with a STAND_ASIDE
scenario, and invalidation / resolution conditions that AVSHUNTER can assess.

The invalidation list is derived from the one typed tripwire registry (S5, config/macro_operating_cycle_v1.json):
a condition may use only a series AVSHUNTER measures, in a contract unit that series takes, with a closing-value
operator only where the series is a closing value. FRED's next-day VIX copy (VIXCLS) and the WTI spot cross-check
(DCOILWTICO) are left out: the Cboe close (VIX) and the /CL settlement are the series to use.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
V3_DIR = ROOT / 'Enhancements' / 'macro_automations_v3'
KINDS = {
    'avshunter_news_narrative_v3_0': {'schema': 'avshunter_news_narrative_v3_0.schema.json', 'max_bytes': 120_000},
    'avshunter_event_calendar_v3_0': {'schema': 'avshunter_event_calendar_v3_0.schema.json', 'max_bytes': 60_000},
}
EXCLUDED_FROM_INVALIDATION = {'VIXCLS': 'FRED next-day copy of the Cboe close; use VIX',
                              'DCOILWTICO': 'EIA spot cross-check; use /CL'}
FORBIDDEN_KEY = re.compile(r'(probab|confidence|score|weight|approval|strike|expiry|premium|implied_vol|greek|delta|gamma|'
                           r'order|entry|stop_loss|target_price|position_size)', re.I)


def invalidation_table(policy: dict | None = None) -> dict:
    """{series: {'units': [...], 'closes': bool, 'identity': str}} from the S5 registry."""
    from macro_board.cycle_tripwires import CONTRACT_UNITS, registry
    if policy is None:
        from macro_board.operating_cycle import load_policy
        policy = load_policy()
    out = {}
    for series, entry in registry(policy).items():
        if series in EXCLUDED_FROM_INVALIDATION or entry['unit'] not in CONTRACT_UNITS:
            continue
        units = [entry['unit']] + (['BASIS_POINTS'] if entry.get('bp_convertible') and entry['unit'] == 'PERCENT' else [])
        out[series] = {'units': units, 'closes': bool(entry.get('closing_value')), 'identity': entry['identity']}
    return out


# ── schema subset (draft 2020-12 keywords used by the two contracts) ─────────

_TYPES = {'object': dict, 'array': list, 'string': str, 'boolean': bool, 'null': type(None)}


def _is_type(value, name):
    if name == 'integer':
        return isinstance(value, int) and not isinstance(value, bool)
    if name == 'number':
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[name])


def _resolve(root, ref):
    node = root
    for part in ref.lstrip('#/').split('/'):
        node = node[part]
    return node


def schema_errors(value: Any, schema: dict, root: dict | None = None, path: str = '$') -> list:
    root = root if root is not None else schema
    if '$ref' in schema:
        return schema_errors(value, _resolve(root, schema['$ref']), root, path)
    errs = []
    if 'type' in schema:
        types = schema['type'] if isinstance(schema['type'], list) else [schema['type']]
        if not any(_is_type(value, t) for t in types):
            return [f'{path}: expected {"/".join(types)}']
    if 'const' in schema and value != schema['const']:
        errs.append(f'{path}: must be {schema["const"]!r}')
    if 'enum' in schema and value not in schema['enum']:
        errs.append(f'{path}: {value!r} is not one of the allowed values')
    if isinstance(value, str):
        if 'minLength' in schema and len(value) < schema['minLength']:
            errs.append(f'{path}: shorter than {schema["minLength"]}')
        if 'maxLength' in schema and len(value) > schema['maxLength']:
            errs.append(f'{path}: longer than {schema["maxLength"]}')
        if 'pattern' in schema and not re.search(schema['pattern'], value):
            errs.append(f'{path}: does not match the required format')
    if _is_type(value, 'number'):
        if 'minimum' in schema and value < schema['minimum']:
            errs.append(f'{path}: below {schema["minimum"]}')
        if 'maximum' in schema and value > schema['maximum']:
            errs.append(f'{path}: above {schema["maximum"]}')
    if isinstance(value, dict):
        for key in schema.get('required', []):
            if key not in value:
                errs.append(f'{path}: missing {key}')
        props = schema.get('properties', {})
        for key, item in value.items():
            if key in props:
                errs += schema_errors(item, props[key], root, f'{path}.{key}')
            elif schema.get('additionalProperties') is False:
                errs.append(f'{path}: field {key} is not in the contract')
    if isinstance(value, list):
        if 'minItems' in schema and len(value) < schema['minItems']:
            errs.append(f'{path}: fewer than {schema["minItems"]} items')
        if 'maxItems' in schema and len(value) > schema['maxItems']:
            errs.append(f'{path}: more than {schema["maxItems"]} items')
        if 'items' in schema:
            for i, item in enumerate(value):
                errs += schema_errors(item, schema['items'], root, f'{path}[{i}]')
    for sub in schema.get('allOf', []):
        errs += schema_errors(value, sub, root, path)
    if 'oneOf' in schema:
        if sum(1 for sub in schema['oneOf'] if not schema_errors(value, sub, root, path)) != 1:
            errs.append(f'{path}: must match exactly one allowed shape')
    if 'if' in schema:
        branch = 'then' if not schema_errors(value, schema['if'], root, path) else 'else'
        if branch in schema:
            errs += schema_errors(value, schema[branch], root, path)
    return errs


# ── v3 rules ─────────────────────────────────────────────────────────────────

def condition_errors(condition: dict, path: str, table: dict) -> list:
    series, unit, op = condition.get('series'), condition.get('unit'), condition.get('operator')
    row = table.get(series)
    if row is None:
        return [f'{path}: {series!r} is not on the invalidation list; AVSHUNTER could not check it']
    errs = []
    if unit not in row['units']:
        errs.append(f'{path}: {series} takes {" or ".join(row["units"])}, not {unit}')
    if op in ('CLOSES_ABOVE', 'CLOSES_BELOW') and not row['closes']:
        errs.append(f'{path}: {series} is not a closing value; use GE or LE')
    return errs


def validate(doc: Any, *, size_bytes: int | None = None, policy: dict | None = None) -> list:
    """Every problem in a v3 file; an empty list means VALID."""
    if not isinstance(doc, dict) or doc.get('contract_version') not in KINDS:
        return ['$: contract_version must be avshunter_news_narrative_v3_0 or avshunter_event_calendar_v3_0']
    kind = KINDS[doc['contract_version']]
    schema = json.loads((V3_DIR / kind['schema']).read_text(encoding='utf-8'))
    errs = schema_errors(doc, schema)
    if size_bytes is not None and size_bytes >= kind['max_bytes']:
        errs.append(f'$: file is {size_bytes} bytes; the cap is {kind["max_bytes"]}')

    def walk(node, path='$'):
        if isinstance(node, dict):
            for k, v in node.items():
                if FORBIDDEN_KEY.search(k):
                    errs.append(f'{path}.{k}: forbidden field name')
                walk(v, f'{path}.{k}')
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f'{path}[{i}]')
    walk(doc)
    narrative = doc.get('narrative') if isinstance(doc.get('narrative'), dict) else None
    if doc['contract_version'] == 'avshunter_news_narrative_v3_0' and narrative is not None:
        scenarios = [s for s in narrative.get('scenarios') or [] if isinstance(s, dict)]
        ranks = [s.get('rank') for s in scenarios]
        if sorted(r for r in ranks if isinstance(r, int)) != list(range(1, len(ranks) + 1)):
            errs.append('$.narrative.scenarios: ranks must be 1..n, unique')
        if not any(s.get('type') == 'STAND_ASIDE' for s in scenarios):
            errs.append('$.narrative.scenarios: include a STAND_ASIDE scenario')
        table = invalidation_table(policy)
        for i, s in enumerate(scenarios):
            for j, c in enumerate(s.get('invalidation') or []):
                if isinstance(c, dict):
                    errs += condition_errors(c, f'$.narrative.scenarios[{i}].invalidation[{j}]', table)
        for i, e in enumerate(narrative.get('event_calls') or []):
            if isinstance(e, dict) and isinstance(e.get('resolution'), dict):
                errs += condition_errors(e['resolution'], f'$.narrative.event_calls[{i}].resolution', table)
    return list(dict.fromkeys(errs))


def validate_file(path: Path, *, policy: dict | None = None) -> list:
    raw = Path(path).read_bytes()
    try:
        doc = json.loads(raw.decode('utf-8-sig'))
    except (UnicodeError, ValueError) as exc:
        return [f'$: not valid JSON ({type(exc).__name__})']
    return validate(doc, size_bytes=len(raw), policy=policy)


__all__ = ['invalidation_table', 'schema_errors', 'condition_errors', 'validate', 'validate_file']
