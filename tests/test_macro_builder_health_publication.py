"""Exercise the actual builder publication body with an offline synthesis boundary."""
import copy
import json
from pathlib import Path
import shutil
import sys
import pytest
import build_macro_json as builder

FIXTURES=Path(__file__).parent/'fixtures/macro_delivery_20261022'

@pytest.mark.parametrize("limited", [False, True], ids=["blocking_evidence", "valid_partial_evidence"])
@pytest.mark.parametrize('retired',[False,True],ids=['legacy_archive','active_v3'])
def test_builder_publishes_degraded_health_and_three_feed_receipts(tmp_path,monkeypatch,capsys,limited,retired):
    drop=tmp_path/'dropbox';macro=drop/'macro';macro.mkdir(parents=True)
    shutil.copyfile(FIXTURES/'usmi.json',macro/'avshunter_us_money_index.json')
    shutil.copyfile(FIXTURES/'news.json',macro/'avshunter_macro_enrichment_delta.json')
    shutil.copyfile(FIXTURES/'events.json',macro/'economic_events_latest.json')
    if retired:
        from test_macro_active_feed_delivery import setup
        setup(tmp_path)
    base=json.loads((FIXTURES/'macro.json').read_text(encoding='utf-8'))
    payload={'data':{'report_json':{'data_quality':{'fred_series_retrieved':0}}},
             'files_found':[], 'files_found_by_key':{},'files_missing':[],
             'input_manifest':{'manifest_id':'OFFLINE_TEST','manifest_sha256':'a'*64}}
    monkeypatch.setattr(builder,'PIPELINE_MACRO_DIR',tmp_path/'canonical')
    monkeypatch.setattr(builder,'load_data_payload',lambda *a,**kw:copy.deepcopy(payload))
    def offline_prompt(p):
        p['prompt_projection_audit']={'policy_version':'OFFLINE_FIXTURE','omissions':[]}
        return 'OFFLINE FIXTURE'
    monkeypatch.setattr(builder,'format_data_for_prompt',offline_prompt)
    monkeypatch.setattr(builder,'call_macro_api',lambda *a,**kw:copy.deepcopy(base))
    monkeypatch.setattr(builder,'build_macro_input_manifest',lambda *a,**kw:payload['input_manifest'])
    monkeypatch.setattr(builder,'publish_macro_input_manifest',lambda *a,**kw:dict(payload['input_manifest']))
    monkeypatch.setattr(builder,'build_macro_prompt_context',lambda *a,**kw:{'sources':{},'input_consumption_ledger':{}})
    monkeypatch.setattr(builder,'apply_market_data_overrides',lambda m,p:m)
    monkeypatch.setattr(builder,'apply_macro_input_governance',lambda m,p:m)
    monkeypatch.setattr(builder,'validate_macro_output_coherence',lambda *a:None)
    monkeypatch.setattr(builder,'archive_macro_packet',lambda *a:{'packet_id':'TEST','sha256':'b'*64})
    monkeypatch.setattr(builder,'publish_macro_projections',lambda *a:{'sha256':'c'*64})
    if limited:
        from contracts.macro_health import assess_macro_health
        from test_macro_health_limitations import fixture, NOW
        health_macro, health_report = fixture()
        limited_health = assess_macro_health(health_macro, report=health_report, now=NOW)
        monkeypatch.setattr('contracts.macro_health.assess_macro_health', lambda *a, **kw: copy.deepcopy(limited_health))
    monkeypatch.setattr(sys,'argv',['builder','--force','--health-exit-code','--dropbox',str(drop),'--us-money-index',str(macro/'avshunter_us_money_index.json')])
    assert builder.main() == (0 if limited else 2)
    published=json.loads((macro/'macro_intelligence_latest.json').read_text())
    assert published['_builder_metadata']['validation']==('PASS' if limited else 'DEGRADED')
    assert published['_builder_metadata']['schema_validation']=='PASS'
    assert published['_builder_metadata']['input_consumption_status']==('COMPLETE_WITH_LIMITATIONS' if limited else 'COMPLETE_WITH_DEGRADED_EVIDENCE')
    if retired:
        assert 'us_money_index' not in published['extras']
        assert set(published['extras']['research_source_manifest'])=={'news_narrative','event_calendar'}
        assert published['extras']['research_feed_lifecycle']['mode']=='ACTIVE_V3'
        assert (macro/'avshunter_us_money_index.json').read_text()=='{"invalid":"retired"}'
    else:
        assert published['extras']['us_money_index']['state']['risk_off_transition'] is None
        assert set(published['extras']['research_source_manifest'])=={'usmi','news','events'}
    if limited:
        assert 'USMI_PARTIAL_EVIDENCE' in published['macro_health']['warnings']
        assert not published['macro_health']['blocking_issues']
        assert 'BUILD AVAILABLE_WITH_LIMITATIONS' in capsys.readouterr().out
    else:
        assert 'FRED_NO_COVERAGE' in published['macro_health']['issues']
        assert 'BUILD DEGRADED' in capsys.readouterr().out
