"""Offline response fixtures: no new LLM research, providers or production writes."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import pytest

from macro_board.full_narrative_handoff import (SECTIONS, prepare_author, publish_handoff,
                                               split_response, prompt_contract)
from macro_board.operating_cycle import _authored, load_policy
from macro_board.cycle_narrative import assemble
from macro_board.cycle_publication import bind_cycle, publish_bundle, read_bundle
from tools.macro_narrative import approve, check

CUTOFF = '2026-11-28T18:12:00Z'
AUTHORED = '2026-11-28T18:14:26Z'
BOARD_CLOCK = '2026-11-28T18:15:26Z'


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    import socket
    def deny(*a, **k): raise AssertionError('Providers/network forbidden')
    monkeypatch.setattr(socket.socket, 'connect', deny)
    monkeypatch.setattr(socket, 'create_connection', deny)


@pytest.fixture
def manifest():
    return {'manifest_id': 'OFFLINE_INPUT', 'manifest_sha256': 'f'*64,
            'entries': [{'key': 'v3_news_narrative', 'sha256': 'a'*64, 'filename': 'saved_news.json'}]}


@pytest.fixture
def draft():
    statuses = {k: {'status': 'DRAFT', 'reason': 'Offline authored-response fixture, not a live forecast.', 'evidence_refs': ['v3_news_narrative']} for k in SECTIONS}
    for k in ('wrong_worlds', 'central_bank_vs_price'):
        statuses[k] = {'status': 'UNASSESSED', 'reason': 'Saved evidence does not establish a priced path or quantified worlds.', 'evidence_refs': ['v3_news_narrative']}
    return {'transmission': {'statement': 'Saved research describes competing macro influences; causal interpretation remains provisional.'},
            'house_view': {'statement': 'Watch for confirmation in the next full session.', 'probability': None,
                           'probability_basis': 'AUTHORED_JUDGEMENT_UNCALIBRATED'},
            'market_scenarios': {'partition': 'NOT_ASSERTED'}, 'event_forecasts': [], 'probability_constraints': [],
            'central_bank_vs_price': {'our_call': None, 'priced_call': None, 'limitations': ['Priced path is unavailable.']},
            'confirmation_divergence': {'statement': 'Confirmation and contrary evidence require review.'},
            'etf_book': [{'expression_id': 'SPY_WATCH', 'etf': 'SPY', 'forecast_basis': 'ABSOLUTE',
                          'deadline_utc': '2026-11-30T21:00:00Z', 'rationale': 'Review saved broad-market evidence.',
                          'trigger': 'Reassess after the next full-session evidence snapshot.',
                          'invalidation': 'Contrary broad-market confirmation.', 'killer_event': 'A conflicting verified macro release.',
                          'covering_position': None, 'world_marks': {}, 'stance': 'WATCH'}],
            'what_changes_our_mind': {'conditions': ['A verified update that contradicts the saved interpretation.']},
            'section_status': statuses}


def publish(tmp_path, draft, manifest, **kwargs):
    return publish_handoff(draft, response={'legacy': 'unchanged', 'macro_narrative_draft': draft}, manifest=manifest,
                           evidence_cutoff=CUTOFF, authored_at=AUTHORED, macro_dir=tmp_path/'macro',
                           state_dir=tmp_path/'state', policy=load_policy(), **kwargs)


def test_split_preserves_every_legacy_value_and_raw_response(draft):
    from build_macro_json import _parse_macro_response
    response = {'regime_state': 'TRANSITIONAL', 'macro_conviction': .63, 'extras': {'nested': {'score': 0}}, 'macro_narrative_draft': draft}
    raw = '```json\n'+json.dumps(response)+'\n```'
    parsed = _parse_macro_response(raw); legacy, extracted = split_response(parsed)
    assert legacy == {k:v for k,v in response.items() if k!='macro_narrative_draft'}
    assert extracted == draft and parsed == response and parsed.raw_text == raw


def test_one_existing_request_keeps_budget_and_token_limit(manifest):
    import build_macro_json as builder
    request = builder.build_synthesis_request(prompt_contract(manifest))
    assert len(request['messages']) == 1 and request['max_tokens'] == builder.MSG3_TOKENS == 16000
    assert 'macro_narrative_draft' in request['messages'][0]['content']
    assert 'macro_contract_v1_0' in request['messages'][0]['content']


def test_board_projects_handoff_status_without_other_packet_changes():
    from macro_board.build_board import build_intel
    from macro_board.cycle_publication import render_board
    receipt={'status':'REJECTED_DRAFT','reason':'Unsafe <script> text remains a string','installed':False}
    packet={'regime_state':'NEUTRAL','_builder_metadata':{'narrative_handoff':receipt}}
    before=deepcopy(packet);intel=build_intel({},packet)
    assert intel['narrative_handoff']==receipt and packet==before
    html=render_board({'intel':intel})
    assert 'full-narrative-handoff' in html and 'h.textContent=' in html


def test_all_saved_legacy_packet_fields_are_preserved(draft):
    base=json.loads((Path(__file__).parent/'fixtures/macro_delivery_20261022/macro.json').read_text(encoding='utf-8'))
    legacy, _=split_response({**deepcopy(base),'macro_narrative_draft':draft})
    assert legacy==base


def test_wrongly_nested_draft_is_quarantined_not_leaked_to_legacy_extras(tmp_path,draft,manifest):
    response={'extras':{'score':0,'macro_narrative_draft':draft}}
    legacy, invalid=split_response(response)
    assert legacy=={'extras':{'score':0}} and 'macro_narrative_draft' in response['extras']
    assert publish(tmp_path,invalid,manifest)['status']=='REJECTED_DRAFT'


def test_installs_hash_bound_draft_without_ack_approval(tmp_path, draft, manifest):
    receipt = publish(tmp_path, draft, manifest)
    target = tmp_path/'macro/macro_narrative_input.json'
    author = json.loads(target.read_bytes())
    assert receipt['status']=='DRAFT_READY_FOR_ACK' and receipt['installed']
    assert receipt['author_sha256']==hashlib.sha256(target.read_bytes()).hexdigest()
    assert author['approval']=={'state':'RESEARCH_DRAFT'} and author['house_view']['probability'] is None
    assert author['draft_handoff']['input_manifest_sha256']==manifest['manifest_sha256']
    assert check(author)==[]
    assert _authored(target, BOARD_CLOCK, approvals=tmp_path/'no_approval.jsonl', expected_handoff=receipt)['approval']['state']=='RESEARCH_DRAFT'


@pytest.mark.parametrize('fault', ['self_approve','unknown_ref','wrong_etf','contract','past_deadline','bad_cover','bad_marks','bad_probability','bad_status','missing_section','oversized','wrong_shape'])
def test_invalid_drafts_are_archived_rejected_not_installed(tmp_path, draft, manifest, fault):
    if fault=='self_approve': draft['approval']={'state':'ACK_APPROVED_ADVISORY'}
    elif fault=='unknown_ref': draft['section_status']['transmission']['evidence_refs']=['invented']
    elif fault=='wrong_etf': draft['etf_book'][0]['etf']='BILI'
    elif fault=='contract': draft['etf_book'][0]['strike']=100
    elif fault=='past_deadline': draft['etf_book'][0]['deadline_utc']='2026-11-27T21:00:00Z'
    elif fault=='bad_cover': draft['etf_book'][0]['covering_position']='NONEXISTENT'
    elif fault=='bad_marks': draft['etf_book'][0]['world_marks']={'NONEXISTENT':'WIN'}
    elif fault=='bad_probability': draft['house_view']['probability']=True
    elif fault=='bad_status': draft['section_status']['house_view']['status']='APPROVED'
    elif fault=='missing_section': draft.pop('transmission')
    elif fault=='oversized': draft['transmission']['statement']='x'*17000
    elif fault=='wrong_shape': draft['transmission']='not an object'
    receipt = publish(tmp_path, draft, manifest)
    assert receipt['status']=='REJECTED_DRAFT' and not receipt['installed']
    assert not (tmp_path/'macro/macro_narrative_input.json').exists()
    assert list((tmp_path/'state/response_captures').iterdir())


@pytest.mark.parametrize('mode', ['DATA_ONLY','PARTIAL'])
def test_non_full_has_no_authoring_writes(tmp_path, draft, manifest, mode):
    assert publish(tmp_path,draft,manifest,update_mode=mode)['status']=='NOT_APPLICABLE_NON_FULL'
    assert list(tmp_path.iterdir())==[]


def test_missing_or_rejected_new_draft_never_substitutes_previous_generated_input(tmp_path,draft,manifest):
    first=publish(tmp_path,draft,manifest); target=tmp_path/'macro/macro_narrative_input.json'; old=target.read_bytes()
    receipt=publish(tmp_path,None,manifest)
    assert receipt['status']=='MISSING_DRAFT' and target.read_bytes()==old
    assert _authored(target,BOARD_CLOCK,approvals=tmp_path/'none.jsonl',expected_handoff=receipt) is None
    assert _authored(target,BOARD_CLOCK,approvals=tmp_path/'none.jsonl') is None


def test_manual_input_is_never_overwritten(tmp_path,draft,manifest):
    target=tmp_path/'macro/macro_narrative_input.json';target.parent.mkdir();target.write_text('{"manual":"preserve"}')
    before=target.read_bytes();receipt=publish(tmp_path,draft,manifest)
    assert receipt['status']=='DRAFT_QUEUED_MANUAL_INPUT_PRESERVED' and target.read_bytes()==before


def test_damaged_manual_edit_is_preserved_after_auto_install(tmp_path,draft,manifest):
    publish(tmp_path,draft,manifest);target=tmp_path/'macro/macro_narrative_input.json'
    target.write_bytes(b'{incomplete human edit')
    assert publish(tmp_path,draft,manifest)['status']=='DRAFT_QUEUED_MANUAL_INPUT_PRESERVED'
    assert target.read_bytes()==b'{incomplete human edit'


@pytest.mark.parametrize('bad_metric', [False, True])
def test_quantified_worlds_validate_without_becoming_approved(tmp_path,draft,manifest,bad_metric):
    from test_macro_cycle_governance import scenarios
    draft['market_scenarios']=scenarios()
    if bad_metric: draft['market_scenarios']['metric_definitions']['SPY_return']['etf']='BILI'
    draft['section_status']['wrong_worlds'].update(status='DRAFT')
    draft['house_view']['probability']=.25
    draft['etf_book'][0]['world_marks']={w['world_id']:'UNASSESSED' for w in draft['market_scenarios']['worlds']}
    receipt=publish(tmp_path,draft,manifest)
    assert receipt['status']==('REJECTED_DRAFT' if bad_metric else 'DRAFT_READY_FOR_ACK')
    assert receipt['approval_state']=='RESEARCH_DRAFT'


def test_malformed_event_row_is_rejected_not_a_full_build_crash(tmp_path,draft,manifest):
    draft['event_forecasts']=['not an event object']
    assert publish(tmp_path,draft,manifest)['status']=='REJECTED_DRAFT'


def test_manual_edits_to_generated_input_require_ack_review(tmp_path,draft,manifest):
    receipt=publish(tmp_path,draft,manifest);target=tmp_path/'macro/macro_narrative_input.json'
    author=json.loads(target.read_bytes());author['house_view']['statement']='Manual edit';target.write_text(json.dumps(author))
    with pytest.raises(ValueError,match='bytes changed'):
        _authored(target,BOARD_CLOCK,approvals=tmp_path/'none.jsonl',expected_handoff=receipt)
    assert publish(tmp_path,draft,manifest)['status']=='DRAFT_QUEUED_MANUAL_INPUT_PRESERVED'


def test_approval_is_exact_content_and_does_not_carry_to_next_draft(tmp_path,draft,manifest):
    receipt=publish(tmp_path,draft,manifest);target=tmp_path/'macro/macro_narrative_input.json';before=target.read_bytes()
    ledger=tmp_path/'acks.jsonl';policy={**load_policy(),'author_approvals':str(ledger)}
    approve(target,approved_by='ACK',now=datetime(2026,11,28,18,15,tzinfo=timezone.utc),policy=policy)
    assert target.read_bytes()==before
    assert _authored(target,'2026-11-28T18:16:00Z',approvals=ledger,expected_handoff=receipt)['approval']['state']=='ACK_APPROVED_ADVISORY'
    draft['house_view']['statement']='A revised unapproved fixture view.'
    next_receipt=publish(tmp_path,draft,manifest)
    assert _authored(target,'2026-11-28T18:16:00Z',approvals=ledger,expected_handoff=next_receipt)['approval']['state']=='RESEARCH_DRAFT'
    assert list((tmp_path/'state/input_preimages').iterdir())


def test_file_cannot_self_approve_even_with_an_invented_content_hash(tmp_path,draft,manifest):
    from macro_board.cycle_authoring import content_sha256
    receipt=publish(tmp_path,draft,manifest);target=tmp_path/'macro/macro_narrative_input.json';author=json.loads(target.read_bytes())
    author['approval']={'state':'ACK_APPROVED_ADVISORY','approved_by':'ACK','approved_at_utc':AUTHORED,'content_sha256':content_sha256(author)}
    target.write_text(json.dumps(author))
    with pytest.raises(ValueError,match='cannot carry its own approval'):
        _authored(target,BOARD_CLOCK,approvals=tmp_path/'none.jsonl',expected_handoff=receipt)


def test_mismatched_manifest_and_missing_installed_file_fail_closed(tmp_path,draft,manifest):
    receipt=publish(tmp_path,draft,manifest);target=tmp_path/'macro/macro_narrative_input.json'
    with pytest.raises(ValueError,match='manifest'):
        _authored(target,BOARD_CLOCK,expected_handoff={**receipt,'input_manifest_sha256':'0'*64})
    with pytest.raises(ValueError,match='missing'):
        _authored(tmp_path/'absent.json',BOARD_CLOCK,expected_handoff=receipt)


def test_no_expression_is_explicit_not_applicable_not_a_fake_trade(tmp_path,draft,manifest):
    draft['etf_book']=[];draft['section_status']['etf_book'].update(status='NOT_APPLICABLE',reason='No supported ETF expression from these saved observations.')
    receipt=publish(tmp_path,draft,manifest);author=_authored(tmp_path/'macro/macro_narrative_input.json',BOARD_CLOCK,expected_handoff=receipt)
    payload={'as_of_session':'2026-11-27','built_at_utc':BOARD_CLOCK,'conditions':{'current':{'credit':'WIDENING'}},'etfs':{}}
    narrative=assemble(payload,{}, {},{},load_policy(),{'fixture':{'sha256':'a'*64}},author)
    book=next(s['data'] for s in narrative['sections'] if s['key']=='etf_book')
    assert book['status']=='NOT_APPLICABLE' and narrative['status']=='RESEARCH_DRAFT'


def test_nine_sections_and_etf_thesis_reach_both_readers(tmp_path,draft,manifest):
    # The newer publication guard verifies bound v3 bytes. Supply actual saved
    # fixture bytes rather than the placeholder hash used in author-only tests.
    import hashlib
    raw=next((Path(__file__).parent/'fixtures/v3_chatgpt_20261128').glob('*news*.json')).read_bytes()
    sha=hashlib.sha256(raw).hexdigest()
    manifest={**manifest,'entries':[{'key':'v3_news_narrative','sha256':sha,'filename':'saved_news.json'}]}
    retained=tmp_path/'output/accepted_feed_evidence';retained.mkdir(parents=True)
    (retained/(sha+'.json')).write_bytes(raw)
    receipt=publish(tmp_path,draft,manifest);author=_authored(tmp_path/'macro/macro_narrative_input.json',BOARD_CLOCK,expected_handoff=receipt)
    payload={'board_version':'macro-board-v1.0.0','as_of_session':'2026-11-27','built_at_utc':BOARD_CLOCK,
             'build':{'kind':'OFF_SESSION'},'conditions':{'current':{'credit':'WIDENING'}},'external':{},
             'etfs':{'SPY':{'metrics':{'status':'FRESH','close':100}}},'cycle_authoring_handoff':receipt}
    narrative=assemble(payload,{}, {},{},load_policy(),{'fixture':{'sha256':'a'*64}},author)
    assert len(narrative['sections'])==9 and narrative['status']=='RESEARCH_DRAFT'
    assert narrative['governance']['approval_state']=='RESEARCH_DRAFT'
    expression=narrative['governance']['expressions'][0]
    assert expression['expression_id']=='SPY_WATCH' and expression['option_payoff']['status']!='CONDITIONAL_MODEL_NOT_REALISED'
    pub=publish_bundle(bind_cycle(payload,narrative),tmp_path/'output');bundle=read_bundle(tmp_path/'output')
    assert pub['status']=='COMMITTED' and bundle['lab_document']['macro_operating_cycle']['narrative']==narrative
    assert 'SPY_WATCH' in bundle['board'].read_text(encoding='utf-8') and bundle['manifest']['content_status']=='RESEARCH_DRAFT'
    from flask import Flask
    from contracts.lab_macro_desk import register_routes
    app=Flask(__name__);register_routes(app,tmp_path/'output');client=app.test_client()
    assert client.get('/api/lab/macro-board').status_code==200
    assert client.get('/api/lab/macro-context').json['macro_publication_id']==pub['publication_id']
