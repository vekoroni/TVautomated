"""Offline health checks: partial research is not permission to ignore stale data."""
from copy import deepcopy
from datetime import timedelta
import pytest
from contracts.macro_health import assess_macro_health, health_exit_code
from test_vix_fallback_collection import NOW, saved_document


def fixture():
    stamp = NOW.isoformat()
    macro = {'as_of_utc': stamp, '_builder_metadata': {'schema_validation': 'PASS'}, 'extras': {
        'overnight': {'document': saved_document()},
        'macro_module_source_health': {'dxy_source': 'YFINANCE', 'dxy_observation_date': '2026-11-19'},
        'gex_source_health': {'validation_status': 'VALIDATED', 'session_date': '2026-11-19'},
        'fred_series_health': [{'series': 'IORB', 'frequency': 'D', 'last_observation': '2026-11-19',
            'public_latest_observation': '2026-11-19', 'publication_query_end': '2026-11-19',
            'publication_verified_at_utc': stamp, 'publication_evidence_sha256': 'a'*64, 'fetched_utc': stamp}],
        'us_money_index': {'market_data_as_of_utc': stamp, 'quality_status': 'PARTIAL_UNVERIFIED',
                           'quality_issues': ['NEW_BASELINE_HISTORY_INCOMPLETE', 'RISK_SCORE_AND_CONFIDENCE_UNASSESSED']},
        'macro_enrichment_delta': {'as_of_utc': stamp},
        'economic_events': {'run_context': {'information_cutoff_utc': stamp}},
    }}
    report = {'data_quality': {'fred_series_retrieved': 1},
              'collection_errors': ['FRED IORB: dropped 2 future-dated obs (latest 2026-11-23)']}
    return macro, report


def test_valid_partial_and_validated_fallback_complete_with_visible_limitations():
    macro, report = fixture(); original = deepcopy(macro)
    h = assess_macro_health(macro, report=report, now=NOW)
    assert macro == original
    assert h['status'] == 'AVAILABLE_WITH_LIMITATIONS'
    assert h['blocking_issues'] == []
    asian=h['source_health']['asia']['instruments'][0]
    assert asian['operational_freshness']['status']=='STALE'
    assert asian['analysis_eligibility']=='PREOPEN_REFERENCE_NOT_CURRENT_SESSION_UNVERIFIED'
    assert set(h['warnings']) == {'USMI_PARTIAL_EVIDENCE', 'VIX_PRIMARY_SOURCE_FAILED_FALLBACK_VALIDATED',
                                 'FRED_FUTURE_OBSERVATIONS_DISCARDED',
                                 'ASIA_STALE','EUROPE_STALE','VOLATILITY_STALE'}
    assert 'NEW_BASELINE_HISTORY_INCOMPLETE' in h['research_limitations']['usmi']
    assert health_exit_code(h) == 0
    assert health_exit_code(h, schema_valid=False) == 1


@pytest.mark.parametrize('feed,key,field', [
    ('USMI', 'us_money_index', 'market_data_as_of_utc'),
    ('NEWS', 'macro_enrichment_delta', 'as_of_utc'),
    ('EVENTS', 'economic_events', 'information_cutoff_utc'),
])
def test_partial_does_not_hide_stale_source_observation(feed, key, field):
    macro, report = fixture()
    packet = macro['extras'][key]
    if feed == 'EVENTS': packet = packet['run_context']
    packet[field] = (NOW-timedelta(days=10)).isoformat()
    h = assess_macro_health(macro, report=report, now=NOW)
    assert feed+'_STALE' in h['blocking_issues']
    assert h['status'] == 'DEGRADED' and health_exit_code(h) == 2


@pytest.mark.parametrize('feed,key', [('USMI','us_money_index'),('NEWS','macro_enrichment_delta'),('EVENTS','economic_events')])
def test_missing_feed_still_blocks(feed, key):
    macro, report = fixture(); del macro['extras'][key]
    h = assess_macro_health(macro, report=report, now=NOW)
    assert feed+'_UNAVAILABLE' in h['blocking_issues']
    assert health_exit_code(h) == 2


def test_rejected_packet_and_unknown_fred_failure_are_not_downgraded():
    macro, report = fixture()
    macro['extras']['us_money_index_status'] = {'status': 'INVALID_UNAVAILABLE'}
    report['collection_errors'].append('FRED DGS10: HTTP 500')
    h = assess_macro_health(macro, report=report, now=NOW)
    assert {'USMI_REJECTED','FRED_PARTIAL_COVERAGE'} <= set(h['blocking_issues'])
    assert health_exit_code(h) == 2


def test_future_research_clock_and_real_market_gap_still_block():
    macro, report = fixture()
    macro['extras']['us_money_index']['market_data_as_of_utc'] = (NOW+timedelta(minutes=1)).isoformat()
    macro['extras']['overnight']['document']['groups']['us_futures'] = []
    h = assess_macro_health(macro, report=report, now=NOW)
    assert {'USMI_FUTURE_TIMESTAMP','FUTURES_MISSING'} <= set(h['blocking_issues'])
    assert health_exit_code(h) == 2


def test_legacy_degraded_packet_cannot_be_reclassified_by_exit_helper():
    assert health_exit_code({'status': 'DEGRADED', 'issues': ['UNKNOWN_FAILURE']}) == 2
