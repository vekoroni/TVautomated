"""A current regional bar owns both its value and timestamp; no inferred holiday."""
import importlib.util
from pathlib import Path
from datetime import datetime,timezone
import pandas as pd

P=Path(__file__).resolve().parents[1]/'Enhancements/colab/avshunter_market_intelligence_v5_4_3.py'
spec=importlib.util.spec_from_file_location('regional_collector',P);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def read(bars,now='2026-11-30T00:20:00+00:00'):
    daily=pd.Series([99.,100.],index=pd.to_datetime(['2026-11-26','2026-11-27']))
    before=daily.copy(deep=True);b=bars.copy(deep=True)
    row=m.local_session_reading('^N225','Nikkei',daily,datetime.fromisoformat(now),'Asia/Tokyo','09:00','15:30',intraday=bars)
    pd.testing.assert_series_equal(daily,before);pd.testing.assert_series_equal(bars,b)
    return row

def test_opening_bar_replaces_lagged_daily_price_not_just_clock():
    row=read(pd.Series([101.,102.],index=pd.to_datetime(['2026-11-30T00:00Z','2026-11-30T00:15Z'])))
    assert row['last']==102. and row['prev_close']==100. and row['change_pct']==2.
    assert row['session_date']=='2026-11-30' and row['prev_session_date']=='2026-11-27'
    assert row['last_bar_utc']=='2026-11-30T00:15:00Z' and row['state']=='INTRADAY' and not row['stale']

def test_absent_opening_bar_is_not_a_holiday_or_a_fresh_quote():
    for bars in (pd.Series(dtype=float),pd.Series([100.],index=pd.to_datetime(['2026-11-27T06:25Z']))):
        row=read(bars)
        assert row['state']=='AWAITING_CURRENT_SESSION_OBSERVATION' and row['stale']
        assert row['last']==100. and row['session_date']=='2026-11-27'

def test_future_opening_bar_stays_invalid():
    row=read(pd.Series([102.],index=pd.to_datetime(['2026-11-30T00:25Z'])))
    assert row['state']=='FUTURE_QUOTE' and row['stale']

def test_delayed_opening_bar_stays_stale():
    row=read(pd.Series([102.],index=pd.to_datetime(['2026-11-30T00:00Z'])),'2026-11-30T02:00:00+00:00')
    assert row['state']=='INTRADAY' and row['stale']

def test_refresh_reclassifies_pinned_regional_bar_at_completion_without_refetch(monkeypatch):
    from types import SimpleNamespace
    from scripts import refresh_futures_snapshot as refresh
    calls=[]
    class Extractor:
        def __init__(self,**kw):self.errors=[];self.now=kw['now_utc']
        def _json(self,*a,**kw):raise AssertionError('No HTTP in saved regional replay')
        def _closes(self,sym,period,interval):
            calls.append((sym,period,interval))
            if interval=='1d':return pd.Series([99.,100.],index=pd.to_datetime(['2026-11-26','2026-11-27']))
            return pd.Series([102.],index=pd.to_datetime(['2026-11-30T00:15:05Z']))
        def _volatility(self,*a):return []
        def _premarket(self,*a):return []
    collector=SimpleNamespace(OvernightExtractor=Extractor,OVERNIGHT_SINCE_US_CLOSE={},
        OVERNIGHT_SESSIONS={'asia':[('^N225','Nikkei','Asia/Tokyo','09:00','15:30')]},
        local_session_reading=m.local_session_reading,summarise_group=lambda rows:{'of':len(rows)})
    monkeypatch.setattr(refresh,'collector',lambda:collector)
    start=datetime.fromisoformat('2026-11-30T00:15:00+00:00')
    end=datetime.fromisoformat('2026-11-30T00:15:10+00:00')
    doc=refresh.refresh_document({'groups':{}},now=start,completion_clock=lambda:end,all_market_data=True)
    row=doc['groups']['asia'][0]
    assert row['last']==102. and row['last_bar_utc']=='2026-11-30T00:15:05Z'
    assert row['state']=='INTRADAY' and not row['stale']
    assert calls==[('^N225','10d','1d'),('^N225','5d','5m')]
