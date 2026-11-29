"""Setup lane is a display filter, not a new ranking or entry permission."""
from copy import deepcopy
from pathlib import Path
import sys
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contracts.lab_review_projection import publish_review_projection, read_review_rows, register_review_routes


@pytest.fixture
def publication(tmp_path):
    rows=[dict(ticker=t, trade_lane=lane, lab_rank=i+1, lab_verdict=verdict,
               sector=sector, thesis__readiness='READY_FOR_HUMAN_REVIEW')
          for i,(t,lane,verdict,sector) in enumerate([
              ('A1','A','MANUAL_REVIEW','Technology'),('C1','C','GO','Technology'),
              ('B1','B','MANUAL_REVIEW','Energy'),('A2','A','GO_LIMIT','Energy'),
              ('A3','A','MANUAL_REVIEW','Technology'),('NAN',None,'BLOCKED','Energy'),
              ('SYM','','MANUAL_REVIEW','Technology')])]
    book=dict(run_id='TEST',candidate_count=len(rows),rows=rows)
    original=deepcopy(book)
    publish_review_projection(book,tmp_path)
    assert book==original
    return tmp_path,rows


def test_lane_filter_global_paging_preserves_rank_verdict_and_sector(publication):
    root,source=publication
    result=[read_review_rows(root,'TEST',lane=' a ',page=p,page_size=1) for p in range(1,4)]
    rows=[x['rows'][0] for x in result]
    assert [r['ticker'] for r in rows]==['A2','A1','A3']
    assert all(x['filtered_rows']==3 and x['total_rows']==7 and x['lane_filter']=='A' for x in result)
    for row in rows:
        old=next(x for x in source if x['ticker']==row['ticker'])
        assert (row['lab_rank'],row['lab_verdict'])==(old['lab_rank'],old['lab_verdict'])
    assert [x['ticker'] for x in read_review_rows(root,'TEST',lane='A',sector='Technology')['rows']]==['A1','A3']


def test_empty_lane_and_unassigned_are_explicit(publication):
    root,_=publication
    assert [r['ticker'] for r in read_review_rows(root,'TEST',lane='B')['rows']]==['B1']
    assert [r['ticker'] for r in read_review_rows(root,'TEST',lane='UNASSIGNED')['rows']]==['NAN','SYM']
    assert read_review_rows(root,'TEST',lane='C',sector='Energy')['filtered_rows']==0
    assert read_review_rows(root,'TEST')['filtered_rows']==7
    assert read_review_rows(root,'TEST',tickers=['NAN','SYM'])['filtered_rows']==2


@pytest.mark.parametrize('lane',['','D',"A' OR 1=1 --"])
def test_invalid_lane_rejected(publication,lane):
    with pytest.raises(ValueError,match='Lane must'):
        read_review_rows(publication[0],'TEST',lane=lane)


def test_route_forwards_and_validates_lane(publication):
    from flask import Flask
    app=Flask(__name__)
    register_review_routes(app,publication[0])
    c=app.test_client()
    assert c.get('/api/lab/TEST/rows?lane=A').get_json()['filtered_rows']==3
    assert c.get('/api/lab/TEST/rows?lane=bad').status_code==400
    assert c.get('/api/lab/TEST/rows?lane=A&readiness=READY_FOR_HUMAN_REVIEW').get_json()['filtered_rows']==3
    assert c.get('/api/lab/TEST/rows?readiness=bad').status_code==400


def test_readiness_filter_does_not_require_morning_or_hide_repairs(tmp_path):
    rows=[dict(ticker=t,trade_lane='A',lab_verdict=v,thesis__readiness=r)
          for t,v,r in [('PREP','MANUAL_REVIEW','READY_FOR_HUMAN_REVIEW'),
                       ('REPAIR','CONTRACT_REPAIR','READY_FOR_HUMAN_REVIEW'),
                       ('WAIT','MANUAL_REVIEW','WAIT_TRIGGER')]]
    publish_review_projection(dict(run_id='TEST',candidate_count=3,rows=rows),tmp_path)
    result=read_review_rows(tmp_path,'TEST',lane='A',readiness='READY_FOR_HUMAN_REVIEW')
    assert [r['ticker'] for r in result['rows']]==['PREP','REPAIR']
    assert result['filtered_rows']==2


def test_ui_filter_resets_page_and_preserves_cross_lane_search():
    root=Path(__file__).resolve().parents[1]/'intelligence-lab'/'static'
    js=(root/'review-app.js').read_text(encoding='utf-8')
    html=(root/'review.html').read_text(encoding='utf-8')
    assert html.count('id="review-lane"')==1
    assert html.count('id="review-ready-only"')==1
    assert '&lane=${encodeURIComponent(lane)}' in js
    assert "lane=$('review-lane').value||null;page=1;loadRows()" in js
    assert 'Ticker search and exports still include all lanes.' in html
