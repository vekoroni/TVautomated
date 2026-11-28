"""S9 lean daily narrative template (merged macro design; prompt 3 item 3). Advisory only.

  template --out PATH [--session YYYY-MM-DD]   write a lean v2 draft (RESEARCH_DRAFT; every judgement null)
  check PATH                                   list every problem in plain English, then run the v2 validator
  approve PATH --approved-by ACK               ACK's command: record approval of the exact content in the
                                               AVSHUNTER ledger; the authored file is never changed

The template follows config/macro_research_input_v2.schema.json: house view, ordered market scenarios on one
deadline with a final residual, event calls with declared probability relationships, and ETF expressions that
mark every world. Missing is never neutral: a blank value fails the check until it is filled or the block removed.
"""
from __future__ import annotations

import argparse
import json
import sys
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from macro_board.cycle_authoring import PLAIN, apply_ledger_approval, content_sha256, plain  # noqa: E402,F401


def _policy():
    from macro_board.operating_cycle import load_policy
    return load_policy()


def _utc(day: date) -> str:
    from avshunter.shared.xnys_calendar import session_bounds
    return session_bounds(day)[1].strftime('%Y-%m-%dT%H:%M:%SZ')


def template(session: str | None = None) -> dict:
    """A lean v2 draft. Clocks are filled from the reference close; every judgement is null."""
    from avshunter.shared.xnys_calendar import session_state
    day = date.fromisoformat(session) if session else session_state(datetime.now(timezone.utc))[2]
    close = _utc(day)
    return {
        'input_contract_version': 'macro_research_input_v2', 'authority': 'ADVISORY_ONLY', 'author': None,
        'as_of_utc': close, 'authored_at_utc': None, 'evidence_cutoff_utc': close,
        'approval': {'state': 'RESEARCH_DRAFT'},
        'house_view': {'statement': None, 'probability': None},
        'market_scenarios': {
            'partition': 'ORDERED_EXHAUSTIVE', 'horizon_utc': None,
            'metric_definitions': {'SPY_RETURN': {'kind': 'ABSOLUTE_RETURN', 'etf': 'SPY', 'baseline_session': day.isoformat()}},
            'worlds': [
                {'world_id': 'W1', 'label': None, 'probability': None,
                 'conditions': [{'metric': 'SPY_RETURN', 'operator': 'GE', 'level': None}]},
                {'world_id': 'RESIDUAL', 'label': 'Everything else', 'residual': True, 'probability': None}]},
        'event_forecasts': [
            {'call_id': None, 'label': None, 'probability': None,
             'resolution': {'series': None, 'source': None, 'unit': None, 'operator': None, 'level': None,
                            'sampling': 'AT_DEADLINE', 'vintage': 'AS_READ', 'window_start_utc': None, 'window_end_utc': None}}],
        'probability_constraints': [],
        'etf_book': [
            {'expression_id': None, 'etf': None, 'forecast_basis': 'ABSOLUTE', 'deadline_utc': None,
             'invalidation': None, 'killer_event': None, 'covering_position': None,
             'world_marks': {'W1': 'UNASSESSED', 'RESIDUAL': 'UNASSESSED'}}],
    }


def _blanks(node, path=''):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _blanks(v, f'{path}.{k}' if path else k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _blanks(v, f'{path}[{i}]')
    elif node is None or (isinstance(node, str) and not node.strip()):
        yield path


# Fields that may legitimately stay null: no cover, and the two probabilities the v2 contract lets be an explicit
# unknown (the narrative then reads INCOMPLETE; no probability is invented).
_NULL_ALLOWED = ('covering_position', 'house_view.probability')


def check(author: dict, *, policy: dict | None = None) -> list:
    """Every problem in plain English; an empty list means the file passes the v2 validator."""
    problems = []
    generated = (author.get('draft_handoff') or {}).get('version')
    if generated:
        try:
            from macro_board.full_narrative_handoff import validate_generated_author
            validate_generated_author(author, policy or _policy())
        except (ValueError, KeyError, TypeError) as exc:
            return [plain(str(exc))]
    for path in ([] if generated else _blanks(author)):
        if path.endswith(_NULL_ALLOWED) or (path.startswith('event_forecasts[') and path.endswith('].probability')):
            continue
        problems.append(f'{path} is blank. Fill it in, or remove the block if you are not making that call.')
    scenarios = author.get('market_scenarios') or {}
    worlds = scenarios.get('worlds') or []
    ps = [w.get('probability') for w in worlds]
    if worlds and all(isinstance(p, (int, float)) for p in ps) and abs(sum(ps) - 1) > 1e-8:
        problems.append(f'The scenario probabilities add up to {sum(ps):g}, not 1.')
    horizon = scenarios.get('horizon_utc')
    for i, e in enumerate(author.get('etf_book') or []):
        if horizon and e.get('deadline_utc') and e['deadline_utc'] != horizon:
            problems.append(f'etf_book[{i}].deadline_utc differs from the scenario deadline {horizon}; the lean template uses one deadline.')
        marks = set((e.get('world_marks') or {}))
        missing = {w.get('world_id') for w in worlds} - marks
        if missing:
            problems.append(f'etf_book[{i}].world_marks does not mark {sorted(missing)}.')
    if problems:
        return problems
    try:
        from macro_board.cycle_narrative import validate_author_input
        from macro_board.cycle_governance import governance
        validate_author_input(author)
        governed = governance(author, {}, policy or _policy())
        world_ids = {w['world_id'] for w in governed['market_scenarios'].get('worlds', [])}
        for e in governed['expressions']:
            if set(e.get('world_marks') or {}) != world_ids:
                raise ValueError('ETF expression must mark every declared world')
    except (ValueError, KeyError, TypeError) as exc:
        problems.append(plain(str(exc)) if not isinstance(exc, KeyError) else f'Missing field {exc} in the file.')
    return problems


def approvals_path(policy: dict | None = None) -> Path:
    return ROOT / (policy or _policy())['author_approvals']


def approve(path: Path, *, approved_by: str, now: datetime | None = None, policy: dict | None = None) -> dict:
    """Append ACK's approval of the exact content to the AVSHUNTER ledger. The authored file is not written."""
    if approved_by != 'ACK':
        raise ValueError('Only ACK approves a house view (--approved-by ACK).')
    author = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if (author.get('approval') or {}).get('state') != 'RESEARCH_DRAFT':
        raise ValueError('Keep "approval": {"state": "RESEARCH_DRAFT"} in the file; approval is recorded in the ledger.')
    problems = check(author, policy=policy)
    if problems:
        raise ValueError('Not approved; fix first:\n- ' + '\n- '.join(problems))
    now = now or datetime.now(timezone.utc)
    if now < datetime.fromisoformat(author['authored_at_utc'].replace('Z', '+00:00')):
        raise ValueError('Approval cannot predate authorship.')
    record = {'content_sha256': content_sha256(author), 'approved_by': 'ACK',
              'approved_at_utc': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'file': Path(path).name,
              'recorded_by': 'tools/macro_narrative.py approve', 'authority': 'ADVISORY_ONLY'}
    ledger = approvals_path(policy)
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(record, sort_keys=True) + '\n')
    return record


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='command', required=True)
    t = sub.add_parser('template'); t.add_argument('--out', type=Path, required=True); t.add_argument('--session')
    c = sub.add_parser('check'); c.add_argument('path', type=Path)
    a = sub.add_parser('approve'); a.add_argument('path', type=Path); a.add_argument('--approved-by', required=True)
    args = p.parse_args(argv)
    if args.command == 'template':
        if args.out.exists():
            print(f'REFUSED: {args.out} exists; choose a new file (the template never overwrites).'); return 2
        args.out.write_text(json.dumps(template(args.session), indent=2), encoding='utf-8')
        print(f'WROTE {args.out}. Fill every blank, then: python tools/macro_narrative.py check {args.out}'); return 0
    if args.command == 'check':
        problems = check(json.loads(args.path.read_text(encoding='utf-8-sig')))
        print('PASS: the file meets the v2 contract.' if not problems else 'FIX:\n- ' + '\n- '.join(problems))
        return 0 if not problems else 1
    try:
        record = approve(args.path, approved_by=args.approved_by)
    except ValueError as exc:
        print('REFUSED: ' + str(exc)); return 1
    print('APPROVED (recorded by AVSHUNTER; file unchanged): ' + json.dumps(record)); return 0


if __name__ == '__main__':
    raise SystemExit(main())
