"""S7 intake overlay (ACK D-1/D-2, 27 Nov 2026): our measured value wins; the GPT value sits beside it.

A derived, input-bound document. Measured values come from the one measurement owner
(``cycle_tripwires.measure_all``: saved FRED under its publication rules, the saved Cboe VIX-family
snapshot, the saved tastytrade futures snapshot). GPT values are read from the exact GPT file bytes
(hash checked); the GPT files are never rewritten. Each mapped field is tagged AGREE, DISAGREE (gap and
both times), GPT_ONLY, MEASURED_ONLY or MISSING. Disagreements form ACK's investigation list.

ADVISORY ONLY: the overlay informs the model prompt and the board display. It never sets a gate,
score, rank, contract or trade direction (CLAUDE.md rule 6).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / 'config' / 'macro_intake_overlay_v1.json'
_MISSING = object()


def load_config(path: Path | None = None) -> dict:
    return json.loads(Path(path or CONFIG_PATH).read_text(encoding='utf-8'))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _get(doc: Any, dotted: str):
    node = doc
    for part in dotted.split('.'):
        if not isinstance(node, Mapping) or part not in node:
            return _MISSING
        node = node[part]
    return node


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _gpt_context(doc: Mapping, path: str, cfg: Mapping) -> dict:
    """The GPT field's own note and time: sibling note keys and the nearest observed-time key."""
    parent_path, _, leaf = path.rpartition('.')
    parent = _get(doc, parent_path) if parent_path else doc
    parent = parent if isinstance(parent, Mapping) else {}
    notes = {leaf + s: parent[leaf + s] for s in cfg['note_suffixes'] if parent.get(leaf + s) not in (None, '')}
    observed = None
    parts = path.split('.')[:-1]
    while parts and observed is None:  # nearest enclosing block that states a time
        block = _get(doc, '.'.join(parts))
        if isinstance(block, Mapping):
            observed = next((block[k] for k in cfg['observed_keys'] if block.get(k) not in (None, '')), None)
        parts.pop()
    return {'note': notes or None, 'observed': observed}


def _convert(value: float, from_unit: str, to_unit: str, conversions: Mapping) -> tuple:
    if from_unit == to_unit:
        return value, None
    factor = conversions.get(f'{from_unit}->{to_unit}')
    if factor is None:
        return None, {'from_unit': from_unit, 'to_unit': to_unit, 'status': 'UNIT_MISMATCH_NO_CONVERSION'}
    return value * float(factor), {'from_unit': from_unit, 'to_unit': to_unit, 'factor': factor}


def build_overlay(gpt: Mapping[str, Mapping], measurements: Mapping[str, Mapping], *, as_of_session: str,
                  measured_inputs: Mapping[str, Mapping], cfg: Mapping | None = None) -> dict:
    """Pure. ``gpt`` maps feed -> {'document', 'file', 'sha256'}; ``measurements`` is measure_all output."""
    cfg = cfg or load_config()
    conversions = cfg['unit_conversions']
    fields, investigation = [], []
    for spec in cfg['fields']:
        feed = gpt.get(spec['feed']) or {}
        doc = feed.get('document')
        raw_value = _get(doc, spec['gpt_path']) if isinstance(doc, Mapping) else _MISSING
        gpt_value = None if raw_value is _MISSING else raw_value
        context = _gpt_context(doc, spec['gpt_path'], cfg) if isinstance(doc, Mapping) else {'note': None, 'observed': None}
        m = measurements.get(spec['series']) or {}
        measured_value = _number(m.get('value')) if m.get('status') == 'OK' else None
        row = {'feed': spec['feed'], 'gpt_path': spec['gpt_path'], 'label': spec['label'], 'series': spec['series'],
               'measured': {'value': measured_value, 'unit': m.get('unit'), 'status': m.get('status') or 'NOT_MEASURED',
                            'observation_date': m.get('observation_date'), 'source': m.get('source'),
                            'identity': m.get('identity'), 'reason': m.get('reason')},
               'gpt': {'value': gpt_value, 'unit': spec['gpt_unit'], 'present_in_file': raw_value is not _MISSING,
                       'note': context['note'], 'observed': context['observed'] or 'time UNKNOWN in GPT file',
                       'file_as_of_utc': feed.get('as_of_utc')},
               'tolerance': spec['tolerance'], 'tolerance_unit': m.get('unit')}
        gpt_number = _number(gpt_value)
        if gpt_number is None and measured_value is None:
            row['verdict'] = 'MISSING'
        elif gpt_number is None:
            row['verdict'] = 'MEASURED_ONLY'
        elif measured_value is None:
            row['verdict'] = 'GPT_ONLY'
            row['reason'] = m.get('status') or 'NOT_MEASURED'
        else:
            in_unit, conversion = _convert(gpt_number, spec['gpt_unit'], m.get('unit'), conversions)
            row['conversion'] = conversion
            if in_unit is None:
                row['verdict'], row['reason'] = 'GPT_ONLY', 'UNIT_MISMATCH_NO_CONVERSION'
            else:
                gap = round(in_unit - measured_value, 10)
                row['gap_in_measured_unit'] = gap
                row['verdict'] = 'AGREE' if abs(gap) <= float(spec['tolerance']) + 1e-9 else 'DISAGREE'
        row['value_used'] = measured_value if measured_value is not None else None
        row['value_used_source'] = 'MEASURED' if measured_value is not None else 'NONE_GPT_SHOWN_BESIDE'
        fields.append(row)
        if row['verdict'] == 'DISAGREE':
            investigation.append({'label': row['label'], 'series': row['series'], 'gpt_path': row['gpt_path'],
                                  'measured': measured_value, 'measured_observation_date': row['measured']['observation_date'],
                                  'gpt': gpt_value, 'gpt_unit': spec['gpt_unit'], 'gpt_observed': row['gpt']['observed'],
                                  'gpt_file_as_of_utc': row['gpt']['file_as_of_utc'], 'gap_in_measured_unit': row['gap_in_measured_unit']})
    counts = {v: sum(1 for f in fields if f['verdict'] == v) for v in cfg['verdicts']}
    body = {'contract_version': cfg['contract_version'], 'calc_version': cfg['calc_version'],
            'authority': 'ADVISORY_ONLY', 'source_kind': 'MEASURED_OVERLAY',
            'rule': 'Our measured value wins for the same series; the GPT value is shown beside it; the GPT files are unchanged.',
            'as_of_session': as_of_session,
            'measured_inputs': {k: dict(v) for k, v in sorted(measured_inputs.items())},
            'gpt_inputs': {k: {'file': v.get('file'), 'sha256': v.get('sha256'), 'as_of_utc': v.get('as_of_utc')}
                           for k, v in sorted(gpt.items())},
            'status': 'OK', 'counts': counts, 'fields': fields, 'investigation_list': investigation}
    body['overlay_sha256'] = _sha(json.dumps(body, sort_keys=True, separators=(',', ':')).encode('utf-8'))
    return body


def gpt_feed(path: str | Path, *, expected_sha256: str | None = None, as_of_path: str | None = None) -> dict:
    """Read a GPT capture as exact bytes (never written); refuse if the bytes differ from the bound hash."""
    data = Path(path).read_bytes()
    digest = _sha(data)
    if expected_sha256 and digest != expected_sha256:
        raise ValueError('GPT file changed since it was bound: ' + Path(path).name)
    document = json.loads(data.decode('utf-8-sig'))
    as_of = _get(document, as_of_path) if as_of_path else _MISSING
    return {'document': document, 'file': Path(path).name, 'sha256': digest,
            'as_of_utc': None if as_of is _MISSING else as_of}


def measured_identity(measurements: Mapping[str, Mapping], cfg: Mapping | None = None, *, series=None) -> str:
    """Hash of measured values (value, date, status), never of file capture times. Default: the overlay's
    series; S8 passes every registered series."""
    cfg = cfg or load_config()
    series = sorted(series) if series is not None else sorted({f['series'] for f in cfg['fields']})
    ident = {s: [(measurements.get(s) or {}).get(k) for k in ('value', 'observation_date', 'status')] for s in series}
    return _sha(json.dumps(ident, sort_keys=True, separators=(',', ':'), default=str).encode('utf-8'))


def measure_for_intake(market_dir: Path, as_of_session: str, *, fred=None, policy=None, board_config=None) -> tuple:
    """Measurements at intake from the saved measured files in ``market_dir`` (no provider calls).

    Returns (measurements, measured_inputs). ETF closes are not read at intake: PRICE series stay MISSING."""
    import pandas as pd
    from avshunter.shared.xnys_calendar import is_xnys_session
    from datetime import date, timedelta
    from .cycle_tripwires import measure_all
    from .operating_cycle import load_policy
    policy = policy or load_policy()
    if board_config is None:
        board_config = json.loads((ROOT / 'macro_board/config/macro_board_config_v1.json').read_text(encoding='utf-8'))
    market_dir = Path(market_dir)
    inputs, raw = {}, {}
    fred_path = market_dir / 'avshunter_fred_master.csv'
    if fred is None and fred_path.is_file():
        fred = pd.read_csv(fred_path, index_col=0, parse_dates=True)
    if fred_path.is_file():
        inputs['fred_master_csv'] = {'file': fred_path.name, 'sha256': _sha(fred_path.read_bytes())}
    from contracts.tastytrade_futures import load_config as futures_config
    for key, path in (('vix_term_snapshot', market_dir / 'vix_term_dxy_snapshot.csv'),
                      ('futures_snapshot', market_dir / Path(futures_config()['tastytrade']['snapshot_path']).name)):
        if path.is_file():
            data = path.read_bytes()
            raw[key] = (path.name, data)
            inputs[key] = {'file': path.name, 'sha256': _sha(data)}
    end, days, day = date.fromisoformat(as_of_session), [], date.fromisoformat(as_of_session)
    while len(days) < 40:
        if is_xnys_session(day):
            days.append(day)
        day -= timedelta(days=1)
    sessions = pd.DatetimeIndex(sorted(pd.Timestamp(d) for d in days))
    closes = pd.DataFrame(index=sessions)
    measurements = measure_all(fred if fred is not None else pd.DataFrame(), closes, raw, end, policy, board_config)
    return measurements, inputs


def overlay_for_build(market_dir, *, usmi=None, now=None) -> dict:
    """The macro builder's overlay (S7.1). Never raises: a failure is a named FAILED overlay, never neutral."""
    cfg = load_config()
    try:
        from canonical_data.session_clock import session_snapshot
        session = session_snapshot(now).last_completed_session.isoformat()
        measurements, inputs = measure_for_intake(Path(market_dir), session)
        gpt = {}
        if usmi and usmi.get('source_path'):
            gpt['usmi'] = gpt_feed(usmi['source_path'], expected_sha256=usmi.get('source_file_sha256'),
                                   as_of_path=cfg['usmi_as_of_path'])
        return build_overlay(gpt, measurements, as_of_session=session, measured_inputs=inputs, cfg=cfg)
    except Exception as exc:
        return {'contract_version': cfg['contract_version'], 'authority': 'ADVISORY_ONLY', 'source_kind': 'MEASURED_OVERLAY',
                'status': 'FAILED', 'reason': f'{type(exc).__name__}: {str(exc)[:160]}', 'fields': [], 'investigation_list': []}


__all__ = ['load_config', 'build_overlay', 'gpt_feed', 'measured_identity', 'measure_for_intake', 'overlay_for_build']
