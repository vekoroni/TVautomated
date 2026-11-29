"""The real FULL publication body, using a saved-response stub, never a provider."""
from copy import deepcopy
from pathlib import Path
import json
import shutil
import sys

import pytest
import build_macro_json as builder
from test_full_narrative_handoff import draft, manifest, offline

FIXTURES=Path(__file__).parent/'fixtures/macro_delivery_20261022'


@pytest.mark.parametrize('include_draft', [False, True])
@pytest.mark.parametrize('mode', ['FULL', 'PARTIAL'])
def test_full_builder_writes_separate_handoff_without_changing_legacy_projection(tmp_path,monkeypatch,draft,manifest,include_draft,mode):
    drop=tmp_path/'dropbox';macro=drop/'macro';macro.mkdir(parents=True)
    for source,target in [('usmi.json','avshunter_us_money_index.json'),('news.json','avshunter_macro_enrichment_delta.json'),('events.json','economic_events_latest.json')]:
        shutil.copyfile(FIXTURES/source,macro/target)
    base=json.loads((FIXTURES/'macro.json').read_text())
    payload={'data':{'report_json':{'data_quality':{'fred_series_retrieved':0}}},'update_mode':mode,
             'files_found':[],'files_found_by_key':{},'files_missing':[],'input_manifest':manifest,
             'prompt_projection_audit':{'calc_version':'offline_fixture','status':'TEST_ONLY'}}
    calls=[]
    def saved_response(*a,**k):
        calls.append('OFFLINE_SAVED_RESPONSE_NOT_PROVIDER')
        response=deepcopy(base)
        if include_draft: response['macro_narrative_draft']=deepcopy(draft)
        return builder._parse_macro_response(json.dumps(response))
    monkeypatch.setattr(builder,'PIPELINE_MACRO_DIR',tmp_path/'canonical')
    monkeypatch.setattr(builder,'load_data_payload',lambda *a,**k:deepcopy(payload))
    monkeypatch.setattr(builder,'format_data_for_prompt',lambda *a:'OFFLINE RESPONSE FIXTURE')
    monkeypatch.setattr(builder,'call_macro_api',saved_response)
    monkeypatch.setattr(builder,'_anthropic_client',lambda:pytest.fail('No provider client'))
    monkeypatch.setattr(builder,'build_macro_input_manifest',lambda *a,**k:manifest)
    monkeypatch.setattr(builder,'publish_macro_input_manifest',lambda *a,**k:dict(manifest))
    monkeypatch.setattr(builder,'build_macro_prompt_context',lambda *a,**k:{'sources':{},'input_consumption_ledger':{}})
    monkeypatch.setattr(builder,'apply_market_data_overrides',lambda m,p:m)
    monkeypatch.setattr(builder,'apply_macro_input_governance',lambda m,p:m)
    monkeypatch.setattr(builder,'validate_macro_output_coherence',lambda *a:None)
    monkeypatch.setattr(builder,'archive_macro_packet',lambda *a:{'packet_id':'OFFLINE','sha256':'b'*64})
    projections=[]
    monkeypatch.setattr(builder,'publish_macro_projections',lambda p:projections.append(Path(p).read_bytes()) or {'sha256':'c'*64})
    monkeypatch.setattr(sys,'argv',['builder','--force','--health-exit-code','--dropbox',str(drop),'--us-money-index',str(macro/'avshunter_us_money_index.json')])
    assert builder.main()==2  # Genuine fixture evidence limitations must not disappear.
    assert calls==['OFFLINE_SAVED_RESPONSE_NOT_PROVIDER']
    result=json.loads((macro/'macro_intelligence_latest.json').read_bytes())
    if mode=='FULL':
        receipt=result['_builder_metadata']['narrative_handoff']
        assert receipt['status']==('DRAFT_READY_FOR_ACK' if include_draft else 'MISSING_DRAFT')
        assert receipt['capture_kind']=='PROVIDER_TEXT'  # Exact stub text, not a real API call.
    else:
        assert 'narrative_handoff' not in result['_builder_metadata']
        assert not (tmp_path/'canonical/narrative').exists()
    assert 'macro_narrative_draft' not in result
    for key in ('regime_state','dir_bias','macro_conviction','risk_on_off_switch'):
        assert result[key]==base[key]
    assert result['macro_health']['status']=='DEGRADED' and result['macro_authority']=='ADVISORY_ONLY'
    assert json.loads(projections[0])==result
    assert (macro/'macro_narrative_input.json').exists()==(include_draft and mode=='FULL')
    if include_draft and mode=='FULL':
        author=json.loads((macro/'macro_narrative_input.json').read_bytes())
        assert author['approval']['state']=='RESEARCH_DRAFT' and author['house_view']['probability'] is None
        assert receipt['input_manifest_sha256']==result['_builder_metadata']['input_manifest_sha256']
