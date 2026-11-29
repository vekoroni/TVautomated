"""Merged-release regressions: cache is evidence, not a qualification bypass."""
from copy import deepcopy
from datetime import date,datetime,timedelta
import pandas as pd
import pytest
from scripts import avshunter_options_intelligence as oi
from contracts import phantom_profit_shadow as shadow
from avshunter.shared.xnys_calendar import session_bounds
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('bid,ask,quality,flags',[
    (2,1,'TWO_SIDED',[]),(1,2,'INVALID',[]),
    (1,2,'TWO_SIDED',['CROSSED_QUOTE']),(-1,2,'TWO_SIDED',[])])
def test_invalid_quote_is_never_a_real_spread(bid,ask,quality,flags):
    assert oi._resolve_contract_spread(dict(bid=bid,ask=ask,quote_quality=quality,quality_flags=flags))[2:]==('UNAVAILABLE','INVALID_QUOTE')

def test_old_cache_zero_bid_mid_is_requalified_without_mutating_capture():
    raw=[dict(symbol='ABC270319C00100000',bid=0,ask=2,mid=1,quote_quality='ONE_SIDED',
        quote_timestamp_utc='2026-11-27T18:00:00Z',implied_vol=.37,delta=.4)]
    before=deepcopy(raw);row=oi._chain_v2_to_options_frame(raw).iloc[0]
    assert pd.isna(row['mark']) and row['price_state']=='NO_BID'
    assert row['quote_timestamp_utc']==raw[0]['quote_timestamp_utc']
    assert row['implied_vol']==.37 and row['delta']==.4 and raw==before
    assert row['quote_calc_version']=='SAVED_TOP_OF_BOOK_REVALIDATION_V1'

@pytest.mark.parametrize('row',[
    dict(bid=2,ask=1,mid=1.5,quote_quality='TWO_SIDED'),
    dict(bid=1,ask=2,mid=1.5,quote_quality='INVALID'),
    dict(bid=1,ask=2,mid=1.5,quality_flags='NEGATIVE_QUOTE')])
def test_invalid_caches_have_no_usable_mark(row):
    result=oi._chain_v2_to_options_frame([row]).iloc[0]
    assert result['quote_quality']=='INVALID' and pd.isna(result['mark'])
    assert not result['quote_fields_complete']

def test_valid_cache_and_unknown_columns_do_not_change_numeric_evidence():
    row=oi._chain_v2_to_options_frame([dict(bid=1,ask=2,mid=1.5,implied_vol=.4)]).iloc[0]
    assert row['mark']==1.5 and row['implied_vol']==.4 and row['quote_quality']=='TWO_SIDED'

@pytest.mark.parametrize('ask',[None,0])
def test_zero_bid_without_ask_cannot_retain_provider_mid(ask):
    from canonical_data.marketdata_response import _quote
    assert _quote(0,ask,1)[2] is None
    row=oi._chain_v2_to_options_frame([dict(bid=0,ask=ask,mid=1)]).iloc[0]
    assert pd.isna(row['mark']) and row['price_state']=='NO_BID'

@pytest.mark.parametrize('hold,extra,state',[(52,[52],'PUBLISHED_PLANNED_HOLD'),(10,[],'PUBLISHED_PLANNED_HOLD'),
    (None,[],'MISSING_OR_INVALID_PLANNED_HOLD'),(2.5,[],'MISSING_OR_INVALID_PLANNED_HOLD'),
    (-1,[],'MISSING_OR_INVALID_PLANNED_HOLD')])
def test_all_short_horizons_and_exact_owned_long_hold(hold,extra,state):
    horizons,published,why=shadow.candidate_horizons({'entry_state':{'planned_hold_sessions':hold}},shadow.config(ROOT))
    assert horizons==list(range(1,21))+extra and why==state
    assert published==(hold if state=='PUBLISHED_PLANNED_HOLD' else None)

def test_planned_hold_capture_has_42_cells_with_clock_costs_and_no_authority(tmp_path,monkeypatch):
    day=date(2026,11,2);close=session_bounds(day)[1]
    monkeypatch.setattr(shadow,'now',lambda:close+timedelta(seconds=2))
    q=dict(bid=.9,ask=1,bid_size=10,ask_size=10,underlying_price=100,
        provider_at=close.isoformat(),available_at=(close+timedelta(seconds=1)).isoformat())
    session=shadow.ShadowSession(ROOT,'t',store=tmp_path,pool_paths=[])
    ref=session.publish({'ticker':'ABC','contract_symbol':'ABC270319C00100000',
        'entry_state':{'planned_hold_sessions':52}},q,phase='EVENING',snapshot_id='x')
    p=shadow.read_packet(ref['path'])
    assert len(p['rows'])==42 and p['promotions_enabled'] is False
    assert {r['horizon'] for r in p['rows']}==set(range(1,21))|{52}
    assert all(r['entry']=='SAVED_ASK' and r['exit']=='SAVED_BID' and r['clock']=='XNYS_SESSIONS'
        and not r['execution_validation_eligible'] for r in p['rows'])
    session.cfg['max_forecast_cells']=session.cells+41
    with pytest.raises(ValueError,match='SHADOW_BOUNDED_WORK_REMAINDER'):
        session.publish({'ticker':'ABC','contract_symbol':'ABC270319C00100000','planned_hold_sessions':52},q,phase='EVENING',snapshot_id='y')
