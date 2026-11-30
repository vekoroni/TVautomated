"""Saved-only manual Macro reliability; no providers, pipeline or live writes."""
from copy import deepcopy
from datetime import datetime,timezone
from pathlib import Path
from types import SimpleNamespace
import json
import pytest
from macro_board.full_narrative_handoff import project_draft,prepare_author
from macro_board.operating_cycle import load_policy
from macro_board.readiness import active_research_inputs,report
from tests.test_full_narrative_handoff import draft,manifest,AUTHORED,CUTOFF


def test_missing_world_partition_is_unassessed_not_rejected(draft,manifest):
    draft['section_status']['wrong_worlds']['status']='NOT_APPLICABLE'
    before=deepcopy(draft)
    projected,audit=project_draft(draft,load_policy(),AUTHORED)
    assert projected['section_status']['wrong_worlds']['status']=='UNASSESSED'
    check=deepcopy(projected);check['section_status']['wrong_worlds']['status']='NOT_APPLICABLE'
    assert check==draft==before
    assert audit['unassessed_wrong_worlds_status']['before']=='NOT_APPLICABLE'
    author=prepare_author(projected,manifest,CUTOFF,AUTHORED,load_policy())
    assert author['house_view']['probability'] is None
    assert author['approval']['state']=='RESEARCH_DRAFT'


@pytest.mark.parametrize('mutation',['nonempty_worlds','asserted_partition','other_section','empty_reason'])
def test_narrow_status_projection_does_not_weaken_validation(draft,manifest,mutation):
    draft['section_status']['wrong_worlds']['status']='NOT_APPLICABLE'
    if mutation=='nonempty_worlds':draft['market_scenarios']['worlds']=[{'world_id':'undeclared'}]
    if mutation=='asserted_partition':draft['market_scenarios']['partition']='EXHAUSTIVE'
    if mutation=='other_section':draft['section_status']['transmission']['status']='NOT_APPLICABLE'
    if mutation=='empty_reason':draft['section_status']['wrong_worlds']['reason']=''
    with pytest.raises((ValueError,TypeError,KeyError)):
        projected,_=project_draft(draft,load_policy(),AUTHORED)
        prepare_author(projected,manifest,CUTOFF,AUTHORED,load_policy())


def test_readiness_uses_only_active_replacement_feeds(monkeypatch,tmp_path):
    import contracts.macro_feed_lifecycle as life
    monkeypatch.setattr(life,'legacy_feed_enabled',lambda *a:False)
    monkeypatch.setattr(life,'replacement_research_bindings',lambda *a,**k:{name:
        {'status':'CURRENT','generated_at_utc':CUTOFF,'age_hours':1} for name in ('news_narrative','event_calendar')})
    old={k:SimpleNamespace(name=k,status='MISSING',note='old',as_of=None)
         for k in ('us_money_index','enrichment','event_payload')}
    now=datetime(2026,11,30,15,tzinfo=timezone.utc)
    active=active_research_inputs(old,tmp_path,now=now)
    assert set(active)=={'v3_news_narrative','v3_event_calendar'}
    out=report(now=now,session='PostClose',segment='REGULAR',last_session='2026-11-27',releases=[],inputs=active)
    assert not any('MISSING' in line or 'US Money Index' in line for line in out['lines'])


def test_invalid_replacement_archive_still_shows_unavailable(monkeypatch,tmp_path):
    import contracts.macro_feed_lifecycle as life
    monkeypatch.setattr(life,'legacy_feed_enabled',lambda *a:False)
    def invalid(*a,**k):raise ValueError('ACTIVE_RESEARCH_RECEIPT_MISMATCH:news_narrative')
    monkeypatch.setattr(life,'replacement_research_bindings',invalid)
    result=active_research_inputs({},tmp_path,now=datetime.now(timezone.utc))
    assert result['replacement_research'].status=='UNAVAILABLE'
    assert 'RECEIPT_MISMATCH' in result['replacement_research'].note


def test_runtime_preserves_existing_freshness_budget_and_postclose_guards():
    root=Path(__file__).resolve().parents[1]
    runner=(root/'Run-MacroInputs.ps1').read_text(encoding='utf-8-sig')
    assert '$waitsPastGuard = ' in runner
    plan_label=next(line for line in runner.splitlines() if 'board build    :' in line)
    assert 'if ($runLabel -eq "Intraday")' in plan_label
    assert 'intraday (not the scored evening record)' in plan_label
    guard=next(line for line in runner.splitlines() if 'New-Step "market_guard"' in line)
    assert '@(0)' in guard and '@(0, 2)' not in guard
    assert json.loads((root/'config/macro_delivery_v1.json').read_bytes())['publication_mode']=='FULL'
    assert json.loads((root/'config/macro_api_cost_v1.json').read_bytes())['daily_cap_usd']==4
    assert json.loads((root/'config/macro_build_schedule_v1.json').read_bytes())['max_full_builds_per_et_day']==4
