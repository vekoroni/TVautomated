"""S9 business rules: the lean template is a v2 research draft; the validator runs automatically with plain-English
errors; approval is recorded by AVSHUNTER, never inside the authored file; an edit needs a new approval."""

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def tool():
    spec = importlib.util.spec_from_file_location('macro_narrative', ROOT / 'tools/macro_narrative.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def filled(m):
    a = m.template('2026-11-27')
    a['author'] = 'ACK'
    a['authored_at_utc'] = '2026-11-30T13:00:00Z'
    a['house_view'] = {'statement': 'Breadth broadens while credit holds.', 'probability': 0.55}
    s = a['market_scenarios']
    s['horizon_utc'] = '2026-12-18T21:00:00Z'
    s['worlds'][0].update(label='SPY up', probability=0.55)
    s['worlds'][0]['conditions'][0]['level'] = 0.0
    s['worlds'][1]['probability'] = 0.45
    e = a['event_forecasts'][0]
    e.update(call_id='core_cpi_hot', label='Core CPI 0.3% or more', probability=0.3)
    e['resolution'].update(series='CPILFESL', source='saved_FRED', unit='PERCENT', operator='GE', level=0.3,
                           window_start_utc='2026-11-30T13:00:00Z', window_end_utc='2026-12-18T21:00:00Z')
    x = a['etf_book'][0]
    x.update(expression_id='E1', etf='SPY', deadline_utc='2026-12-18T21:00:00Z',
             invalidation='SPY closes below 680', killer_event='Core CPI 0.4% or more')
    x['world_marks'] = {'W1': 'WIN', 'RESIDUAL': 'LOSE'}
    return a


def test_template_is_a_lean_v2_research_draft_on_one_deadline():
    m = tool()
    t = m.template('2026-11-27')
    assert t['input_contract_version'] == 'macro_research_input_v2' and t['approval'] == {'state': 'RESEARCH_DRAFT'}
    assert t['as_of_utc'] == t['evidence_cutoff_utc'] == '2026-11-27T18:00:00Z'   # 27 Nov was an early close
    worlds = t['market_scenarios']['worlds']
    assert t['market_scenarios']['partition'] == 'ORDERED_EXHAUSTIVE' and worlds[-1]['residual'] is True
    assert t['house_view'] == {'statement': None, 'probability': None}
    assert set(t['etf_book'][0]['world_marks']) == {w['world_id'] for w in worlds}


def test_blank_template_fails_with_plain_english_paths_never_neutral():
    m = tool()
    problems = m.check(m.template('2026-11-27'))
    assert 'house_view.statement is blank. Fill it in, or remove the block if you are not making that call.' in problems
    assert any(p.startswith('market_scenarios.worlds[0].probability is blank') for p in problems)
    assert not any('covering_position' in p for p in problems)            # null cover is allowed


def test_filled_template_passes_the_v2_validator():
    m = tool()
    assert m.check(filled(m)) == []


def test_deep_errors_are_translated_to_plain_english():
    m = tool()
    a = filled(m)
    a['market_scenarios']['worlds'][1]['probability'] = 0.35
    assert m.check(a) == ['The scenario probabilities add up to 0.9, not 1.']
    a = filled(m)
    a['event_forecasts'].append({**json.loads(json.dumps(a['event_forecasts'][0])), 'call_id': 'core_cpi_cool', 'probability': 0.6})
    a['probability_constraints'] = [{'left': 'core_cpi_hot', 'right': 'core_cpi_cool', 'relationship': 'COMPLEMENT'}]
    assert m.check(a) == ['A COMPLEMENT pair does not add up to 1. Make the two probabilities sum to exactly 1.']
    a = filled(m)
    a['etf_book'][0]['etf'] = 'ARKK'
    assert m.check(a) == ['An ETF expression names an ETF outside the board registry.']


def test_approve_records_in_the_ledger_and_never_writes_the_authored_file(tmp_path):
    m = tool()
    path = tmp_path / 'draft.json'
    path.write_text(json.dumps(filled(m), indent=2), encoding='utf-8')
    before = path.read_bytes()
    policy = {**m._policy(), 'author_approvals': str(tmp_path / 'ledger.jsonl')}
    record = m.approve(path, approved_by='ACK', now=datetime(2026, 11, 30, 14, 0, tzinfo=timezone.utc), policy=policy)
    assert path.read_bytes() == before
    assert record['content_sha256'] == m.content_sha256(json.loads(before)) and record['approved_by'] == 'ACK'
    rows = [json.loads(x) for x in (tmp_path / 'ledger.jsonl').read_text(encoding='utf-8').splitlines()]
    assert rows == [record]


def test_approve_refuses_anyone_but_ack_an_invalid_file_and_an_in_file_approval(tmp_path):
    m = tool()
    policy = {**m._policy(), 'author_approvals': str(tmp_path / 'ledger.jsonl')}
    path = tmp_path / 'draft.json'
    path.write_text(json.dumps(filled(m)), encoding='utf-8')
    with pytest.raises(ValueError, match='Only ACK'):
        m.approve(path, approved_by='Claude', policy=policy)
    path.write_text(json.dumps(m.template('2026-11-27')), encoding='utf-8')
    with pytest.raises(ValueError, match='fix first'):
        m.approve(path, approved_by='ACK', policy=policy)
    a = filled(m); a['approval'] = {'state': 'ACK_APPROVED_ADVISORY'}
    path.write_text(json.dumps(a), encoding='utf-8')
    with pytest.raises(ValueError, match='RESEARCH_DRAFT'):
        m.approve(path, approved_by='ACK', policy=policy)
    assert not (tmp_path / 'ledger.jsonl').exists()


def test_cycle_applies_the_ledger_approval_in_memory_and_an_edit_needs_a_new_one(tmp_path):
    from macro_board.cycle_governance import governance
    from macro_board.operating_cycle import _authored, load_policy
    m = tool()
    path = tmp_path / 'macro_narrative_input.json'
    path.write_text(json.dumps(filled(m)), encoding='utf-8')
    ledger = tmp_path / 'ledger.jsonl'
    policy = {**load_policy(), 'author_approvals': str(ledger)}
    m.approve(path, approved_by='ACK', now=datetime(2026, 11, 30, 14, 0, tzinfo=timezone.utc), policy=policy)
    before = path.read_bytes()
    author = _authored(path, '2026-12-01T12:00:00Z', approvals=ledger)
    assert path.read_bytes() == before
    assert author['approval']['state'] == 'ACK_APPROVED_ADVISORY' and author['approval']['recorded_by'] == 'AVSHUNTER_APPROVAL_LEDGER'
    assert governance(author, {}, policy)['approval_state'] == 'ACK_APPROVED_ADVISORY'
    edited = filled(m); edited['house_view']['probability'] = 0.6
    edited['market_scenarios']['worlds'][0]['probability'] = 0.6; edited['market_scenarios']['worlds'][1]['probability'] = 0.4
    path.write_text(json.dumps(edited), encoding='utf-8')
    assert _authored(path, '2026-12-01T12:00:00Z', approvals=ledger)['approval'] == {'state': 'RESEARCH_DRAFT'}


def test_an_invalid_authored_file_fails_the_build_in_plain_english(tmp_path):
    from macro_board.operating_cycle import _authored
    m = tool()
    a = filled(m); a['market_scenarios']['worlds'][1]['probability'] = 0.35
    path = tmp_path / 'macro_narrative_input.json'
    path.write_text(json.dumps(a), encoding='utf-8')
    with pytest.raises(ValueError, match=r'Authored house view rejected: The scenario probabilities must add up to exactly 1 \(residual included\)'):
        _authored(path, '2026-12-01T12:00:00Z', approvals=tmp_path / 'none.jsonl')


def test_template_command_never_overwrites(tmp_path, capsys):
    m = tool()
    out = tmp_path / 'draft.json'
    assert m.main(['template', '--out', str(out), '--session', '2026-11-27']) == 0
    first = out.read_bytes()
    assert m.main(['template', '--out', str(out), '--session', '2026-11-27']) == 2
    assert out.read_bytes() == first
    assert m.main(['check', str(out)]) == 1 and 'house_view.statement is blank' in capsys.readouterr().out
