"""Replacement-feed handoff: no providers, no retired sidecar reads, no ticker decisions."""
import ast
import json
import logging
from pathlib import Path
from typing import Optional
import pytest
from contracts.macro_feed_lifecycle import legacy_feed_enabled

ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('feed',['usmi','news','events'])
def test_all_three_legacy_feeds_are_retired(feed):
    assert legacy_feed_enabled(feed) is False

def test_policy_names_only_agreed_replacement_families():
    p=json.loads((ROOT/'config/macro_feed_lifecycle_v1.json').read_text())
    assert p['active_feed_families']==['news_narrative','event_calendar']
    assert p['authority']=='ADVISORY_ONLY'
    assert p['evening_consumption']=='ACCEPTED_FULL_PACKET_ONLY_NO_SEPARATE_LEGACY_REMERGE'

def test_archival_mode_is_explicitly_backwards_compatible(tmp_path):
    assert legacy_feed_enabled('news',tmp_path)
    path=tmp_path/'config/macro_feed_lifecycle_v1.json';path.parent.mkdir()
    path.write_text(json.dumps({'contract_version':'macro_feed_lifecycle_v1','retired_legacy_feeds':[]}))
    assert legacy_feed_enabled('news',tmp_path)

@pytest.mark.parametrize('name',['merge_macro_enrichment_into_macro_latest','apply_macro_enrichment_to_discovery'])
def test_real_orchestrator_never_opens_retired_sidecars(name,tmp_path):
    tree=ast.parse((ROOT/'intelligent_orchestrator.py').read_text(encoding='utf-8-sig'))
    fn=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name==name)
    def forbidden(*args,**kwargs):raise AssertionError('RETIRED_SIDECAR_READ')
    scope=dict(Path=Path,Optional=Optional,logger=logging.getLogger('test'),
        pin_macro_enrichment_delta=forbidden,find_macro_enrichment_delta=forbidden,
        load_macro_enrichment_delta=forbidden,merge_macro_enrichment_delta=forbidden,
        write_json=forbidden)
    exec(compile(ast.Module(body=[fn],type_ignores=[]),'retirement_wrapper','exec'),scope)
    p=tmp_path/'accepted_full.json';p.write_text('{"accepted":"FULL"}')
    before=p.read_bytes()
    assert scope[name](p,p) if name.startswith('merge') else scope[name]('run',p)
    assert p.read_bytes()==before

def test_usmi_loader_is_inside_retirement_guard():
    tree=ast.parse((ROOT/'intelligent_orchestrator.py').read_text(encoding='utf-8-sig'))
    guarded=[n for n in ast.walk(tree) if isinstance(n,ast.If)
             and "legacy_feed_enabled('usmi')" in ast.unparse(n.test)]
    assert any(any(isinstance(n,ast.Call) and isinstance(n.func,ast.Name)
                   and n.func.id=='load_us_money_index_sidecar'
                   for n in ast.walk(g)) for g in guarded)

def test_morning_display_cannot_restore_legacy_delta():
    source=(ROOT/'intelligent_orchestrator.py').read_text(encoding='utf-8-sig')
    assert "_morning_csv_path.exists() and legacy_feed_enabled('news')" in source
