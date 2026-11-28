"""Synthetic offline checks for only the FULL handoff's prerequisite readers."""
import json
from datetime import datetime,timezone
from pathlib import Path

from contracts import macro_v3_intake
from contracts.macro_v3_contract import validate
from contracts.fred_publication import native_freshness,point_in_time_rule
from macro_board import intake_overlay


def test_native_publication_rule_is_not_a_generic_daily_clock():
    assert native_freshness('CPIAUCSL','2026-10-01','2026-11-15')['status']=='LATEST_EXPECTED_RELEASE'
    assert native_freshness('UNKNOWN','2026-11-01','2026-11-15')['status']=='UNASSESSED_NO_PUBLICATION_RULE'
    lag,rule,age=point_in_time_rule('DEXUSEU','daily')
    assert lag is None and rule['max_age']=='weekly' and age>0


def test_v3_absence_is_explicit_and_never_filled(tmp_path):
    payload={'data':{},'files_found':[],'files_missing':[],'files_found_by_key':{}}
    result=macro_v3_intake.attach_v3_research(payload,tmp_path,now=datetime(2026,11,28,15,tzinfo=timezone.utc))
    assert set(result)=={'v3_news_narrative','v3_event_calendar'}
    assert all(status=='MISSING' for status in result.values())


def test_intake_overlay_is_read_only_and_explicit_when_sources_absent(tmp_path):
    before=list(tmp_path.iterdir())
    overlay=intake_overlay.overlay_for_build(tmp_path)
    assert overlay['authority']=='ADVISORY_ONLY'
    assert list(tmp_path.iterdir())==before


def test_v3_invalid_bytes_do_not_replace_accepted_inputs(tmp_path):
    macro=tmp_path/'dropbox/macro';macro.mkdir(parents=True)
    path=macro/'avshunter_news_narrative_20261128T120000Z.json';path.write_text('{}',encoding='utf-8')
    before=path.read_bytes()
    report=macro_v3_intake.receive(tmp_path,now=datetime(2026,11,28,15,tzinfo=timezone.utc))
    assert path.read_bytes()==before
    assert report['files'][0]['status']=='REJECTED'


def test_schema_examples_are_accepted_and_hash_bound_without_legacy_rewrites(tmp_path):
    import shutil
    root=Path(__file__).resolve().parents[1]
    macro=tmp_path/'dropbox/macro';macro.mkdir(parents=True)
    for kind,prefix in [('news_narrative','avshunter_news_narrative'),('event_calendar','avshunter_event_calendar')]:
        source=root/'Enhancements/macro_automations_v3'/('avshunter_'+kind+'_v3_0.example.json')
        document=json.loads(source.read_text(encoding='utf-8'))
        assert validate(document)==[]
        name=prefix+'_'+document['generated_at_utc'].replace('-','').replace(':','')+'.json'
        shutil.copyfile(source,macro/name)
    report=macro_v3_intake.receive(tmp_path,now=datetime(2026,11,28,15,tzinfo=timezone.utc))
    assert all(r['status']=='ACCEPTED' for r in report['files'])
    payload={'data':{},'files_found':[],'files_missing':[],'files_found_by_key':{}}
    result=macro_v3_intake.attach_v3_research(payload,tmp_path,now=datetime(2026,11,28,15,tzinfo=timezone.utc))
    assert set(result)=={'v3_news_narrative','v3_event_calendar'}
    assert all(len(v['sha256'])==64 for v in payload['data'].values())
    assert not (macro/'avshunter_us_money_index.json').exists()
