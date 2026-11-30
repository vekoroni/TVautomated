from copy import deepcopy
import hashlib,json
import pytest
from test_full_narrative_handoff import draft,manifest,publish,AUTHORED
from macro_board.full_narrative_handoff import project_draft,prepare_author
from macro_board.operating_cycle import load_policy

def test_safe_complete_headers_are_audited_not_authority(draft,manifest):
    draft.update(authority='ADVISORY_ONLY',source_kind='LLM_RESEARCH_DRAFT',manual_review_required=True,automatic_execution=False)
    before=deepcopy(draft);clean,audit=project_draft(draft,load_policy(),AUTHORED)
    author=prepare_author(clean,manifest,'2026-11-28T18:12:00Z',AUTHORED,load_policy())
    assert draft==before and author['approval']=={'state':'RESEARCH_DRAFT'}
    assert audit['redundant_advisory_headers']['automatic_execution'] is False

@pytest.mark.parametrize('key,value',[('authority','EXECUTE'),('automatic_execution',True),('manual_review_required',False),('source_kind','MEASURED')])
def test_unsafe_headers_cannot_be_projected(draft,key,value):
    draft.update(authority='ADVISORY_ONLY',source_kind='LLM_RESEARCH_DRAFT',manual_review_required=True,automatic_execution=False)
    draft[key]=value
    with pytest.raises(ValueError):project_draft(draft,load_policy(),AUTHORED)

def test_unsupported_forecast_and_qualitative_marks_remain_unassessed(draft,manifest,tmp_path):
    draft['event_forecasts']=[{'call_id':'UNKNOWN_EVENT','label':'Unsupported research event','probability':None,
        'resolution':{'series':'UNSUPPORTED_NO_ALIAS','source':'NOT_COLLECTED','unit':'BINARY','operator':'PUBLISHED','level':1,
            'window_start_utc':'2026-11-30T13:30:00Z','window_end_utc':'2026-11-30T21:00:00Z'}}]
    draft['etf_book'][0]['world_marks']={'qualitative_rank_1':'WIN'}
    before=deepcopy(draft)
    clean,audit=project_draft(draft,load_policy(),AUTHORED,allow_unassessed_marks=True)
    from macro_board.full_narrative_handoff import publish_handoff
    raw=json.dumps({'macro_narrative_draft':draft})
    receipt=publish_handoff(clean,response={'macro_narrative_draft':draft},manifest=manifest,
        evidence_cutoff='2026-11-28T18:12:00Z',authored_at=AUTHORED,macro_dir=tmp_path/'macro',state_dir=tmp_path/'state',
        policy=load_policy(),raw_response=raw,recovery_audit={'origin':'SAVED_RESPONSE_BOUNDED_RECOVERY',
            'source_response_sha256':hashlib.sha256(raw.encode()).hexdigest(),'projection_audit':audit})
    assert draft==before and receipt['status']=='DRAFT_READY_FOR_ACK'
    author=json.loads((tmp_path/'macro/macro_narrative_input.json').read_text())
    assert author['event_forecasts']==[] and author['etf_book'][0]['world_marks']=={}
    assert author['house_view']['probability'] is None
    audit=author['draft_handoff']['saved_response_recovery']['projection_audit']
    assert audit['unassessed_event_forecasts'][0]['call']==before['event_forecasts'][0]
    assert audit['unassessed_qualitative_world_marks'][0]['world_marks']=={'qualitative_rank_1':'WIN'}
    assert 'UNASSESSED' in author['transmission']['limitations'][0]

def test_projection_cannot_bypass_original_size_or_count_bounds(draft):
    draft['event_forecasts']=[{}]*5
    with pytest.raises(ValueError,match='bounded'):project_draft(draft,load_policy(),AUTHORED)

def test_active_feed_chain_requires_both_exact_analysis_hashes(tmp_path,monkeypatch):
    from macro_board import cycle_publication as pub
    repo=tmp_path/'repo';cfg=repo/'config';cfg.mkdir(parents=True)
    (cfg/'macro_v3_intake_v1.json').write_text(json.dumps({'state_directory':'data/v3'}))
    archive=repo/'data/v3/archive';archive.mkdir(parents=True)
    source={};entries=[]
    for kind in ('news_narrative','event_calendar'):
        raw=json.dumps({'kind':kind}).encode();sha=hashlib.sha256(raw).hexdigest()
        (archive/(sha+'.json')).write_bytes(raw)
        source[kind]={'sha256':sha,'accepted_raw_sha256':sha};entries.append({'key':'v3_'+kind,'sha256':sha})
    packet={'extras':{'research_feed_lifecycle':{'mode':'ACTIVE_V3'},'research_source_manifest':source},
        '_builder_metadata':{'input_manifest':{'entries':entries}}}
    captures=tmp_path/'out/operating_cycle/captures';captures.mkdir(parents=True)
    def narrative():
        raw=json.dumps(packet).encode();sha=hashlib.sha256(raw).hexdigest();(captures/sha).write_bytes(raw)
        return {'input_manifest':{'macro_packet':{'sha256':sha},'us_money_index':{'sha256':'0'*64}}}
    monkeypatch.setattr(pub,'ROOT',repo)
    chain,originals=pub.feed_chain(narrative(),tmp_path/'out')
    assert chain['status']=='VERIFIED_ACTIVE_REPLACEMENT_FEEDS' and len(originals)==2
    assert chain['retired_legacy_feeds']==['usmi','news','events']
    source['event_calendar']['sha256']='f'*64
    with pytest.raises(ValueError,match='Incomplete active'):pub.feed_chain(narrative(),tmp_path/'out')
