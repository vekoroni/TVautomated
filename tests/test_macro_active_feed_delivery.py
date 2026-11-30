"""Retirement changes the required sources, never the integrity standard."""
import json
from pathlib import Path
from datetime import datetime,timezone,timedelta
import pytest
from contracts.macro_feed_lifecycle import replacement_research_bindings
from contracts import macro_v3_intake as v3
ROOT=Path(__file__).resolve().parents[1]
NOW=datetime(2026,11,29,23,tzinfo=timezone.utc)

def setup(root):
    for name in ('macro_feed_lifecycle_v1.json','macro_v3_intake_v1.json','macro_delivery_v1.json'):
        dest=root/'config'/name;dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes((ROOT/'config'/name).read_bytes())
    home=root/'dropbox/macro';home.mkdir(parents=True,exist_ok=True)
    for p in (ROOT/'tests/fixtures/v3_chatgpt_20261128').glob('*.json'):
        (home/p.name).write_bytes(p.read_bytes())
    # A retired ambiguous original must remain untouched, not poison v3 intake.
    (home/'avshunter_us_money_index.json').write_text('{"invalid":"retired"}')
    cfg=v3.load_config(root/'config/macro_v3_intake_v1.json')
    v3.receive(root,cfg=cfg,now=NOW)
    return cfg

def test_archive_mode_preserves_legacy_contract(tmp_path):
    assert replacement_research_bindings(tmp_path,now=NOW) is None

def test_both_replacements_required_and_original_clocks_preserved(tmp_path):
    setup(tmp_path);rows=replacement_research_bindings(tmp_path,now=NOW)
    assert set(rows)=={'news_narrative','event_calendar'}
    assert all(r['status']=='STALE' for r in rows.values())
    assert all(r['generated_at_utc'].startswith('2026-11-28') for r in rows.values())
    assert (tmp_path/'dropbox/macro/avshunter_us_money_index.json').read_text()=='{"invalid":"retired"}'

@pytest.mark.parametrize('damage',['missing','bytes','receipt','pointer_clock'])
def test_incomplete_or_tampered_active_source_fails_closed(tmp_path,damage):
    cfg=setup(tmp_path);state=tmp_path/cfg['state_directory']
    pointer=state/'latest_news_narrative.json';doc=json.loads(pointer.read_text())
    archive=tmp_path/doc['stored_at'];receipt=state/'receipts'/(doc['sha256']+'.json')
    if damage=='missing':pointer.unlink()
    elif damage=='bytes':archive.write_bytes(archive.read_bytes()+b' ')
    elif damage=='receipt':
        r=json.loads(receipt.read_text());r['status']='REJECTED';receipt.write_text(json.dumps(r))
    else:
        doc['generated_at_utc']=(NOW+timedelta(seconds=1)).isoformat();pointer.write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='ACTIVE_RESEARCH'):
        replacement_research_bindings(tmp_path,now=NOW)

def test_real_delivery_does_not_read_or_receive_retired_original(tmp_path,monkeypatch,capsys):
    setup(tmp_path)
    from scripts import sync_macro_feeds as sync
    from contracts import macro_manual_pickup as manual
    monkeypatch.setattr(manual,'pickup',lambda *a:pytest.fail('Retired legacy pickup called'))
    assert sync.main(['--root',str(tmp_path)])==0
    assert 'ACTIVE_V3_RESEARCH_READY' in capsys.readouterr().out

def test_health_keeps_stale_v3_limitation_without_fake_legacy_gaps(tmp_path):
    setup(tmp_path);rows=replacement_research_bindings(tmp_path,now=NOW)
    from contracts.macro_health import assess_macro_health
    m={'as_of_utc':NOW.isoformat(),'extras':{'research_feed_lifecycle':{'mode':'ACTIVE_V3','bindings':rows}}}
    health=assess_macro_health(m,now=NOW)
    assert not {'USMI_UNAVAILABLE','NEWS_UNAVAILABLE','EVENTS_UNAVAILABLE'}&set(health['issues'])
    assert 'V3_RESEARCH_STALE_RETAINED_EVIDENCE' in health['warnings']
    assert health['feeds']['usmi']=='RETIRED'
    assert health['blocking_issues'] # genuine missing market evidence still blocks
