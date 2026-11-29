"""Exercise the packaged refresher/collector API with injected saved bars only."""
import hashlib
import json
from datetime import datetime, timedelta, timezone
import pandas as pd
import pytest
from scripts import refresh_futures_snapshot as refresh
from contracts.macro_market_refresh_gate import verify_refresh


@pytest.mark.parametrize('future,offset',[(False,-1),(False,0),(False,5),(False,10),(True,11)])
def test_packaged_collector_refresh_and_gate_without_network(tmp_path,future,offset,monkeypatch):
    # S3.7: the overnight VIX reference is Cboe's saved official close (no delayed-quotes page).
    cboe=tmp_path/'cboe'; cboe.mkdir()
    (cboe/'cboe_vol_history.csv').write_text('\n'.join(['date,VIX','2026-11-13,100.0',''])
                                             ,encoding='utf-8')
    monkeypatch.setenv('AVSH_CBOE_HISTORY_DIR',str(cboe))
    # 09:25 ET, when both VIX and ETF extended feeds are open. The former
    # 09:25 UTC fixture injected live quotes before the VIX session opened.
    start=datetime(2026,11,16,14,25,tzinfo=timezone.utc)
    finish=start+timedelta(seconds=10)
    quote=start+timedelta(seconds=offset)
    close=datetime(2026,11,13,21,tzinfo=timezone.utc)
    reference=close-timedelta(minutes=5)
    history_calls=[];http_calls=[]
    def history(symbol,period,interval):
        history_calls.append((symbol,period,interval))
        return pd.DataFrame({'Close':[100.,101.]},index=pd.to_datetime([reference,quote],utc=True))
    class Response:
        status_code=200
        def json(self):
            return {'s':'ok','t':[int(reference.timestamp()),int(quote.timestamp())],
                    'c':[100.,101.],'v':[1,1],
                    'data':{'current_price':101.,'prev_day_close':100.}}
    def offline_get(url,*args,**kwargs):
        http_calls.append(url)
        return Response()
    parent=tmp_path/'overnight_20261116_080000.json'
    parent.write_text(json.dumps({'us_reference_close_utc':close.isoformat(),'groups':{}}))
    doc=refresh.refresh_document(json.loads(parent.read_text()),history=history,
        http_get=offline_get,marketdata_key='offline-fixture-only',now=start,
        all_market_data=True,completion_clock=lambda:finish)
    assert doc['as_of_utc']==finish.isoformat().replace('+00:00','Z')
    assert doc['market_refresh']['errors']==[]
    assert doc['groups']['fx'][0]['last_bar_utc']==quote.isoformat().replace('+00:00','Z')
    assert len(http_calls)==len(set(http_calls))==4  # four ETFs, once each (S3.7: no Cboe delayed-quotes call).
    assert history_calls.count(('^VIX','5d','5m'))==1
    for group in ('volatility','us_premarket'):
        for row in doc['groups'][group]:
            assert row['last_bar_utc']==quote.isoformat().replace('+00:00','Z')
            assert 'collection_start_assessment' in row
            if not future:
                assert row['last']==101. and row['state']=='OK' and row['stale'] is False
    doc['futures_refresh'].update(parent_file=parent.name,
        parent_sha256=hashlib.sha256(parent.read_bytes()).hexdigest())
    (tmp_path/'overnight_20261116_092510.json').write_text(json.dumps(doc))
    if future:
        with pytest.raises(ValueError,match='MARKET_SOURCE_TIMESTAMP_INVALID'):
            verify_refresh(tmp_path,not_before=start,now=finish)
    else:
        assert verify_refresh(tmp_path,not_before=start,now=finish)['status']=='READY_FOR_FULL'
