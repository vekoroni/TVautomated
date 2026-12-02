"""Market coverage is independent of pipeline membership, expiry and IV fashion."""
import json
from pathlib import Path
import pytest

from contracts.market_options_scanner import load_directory, assess_contract, run_scan
from canonical_data.market_options_transport import SavedTransport, request_key
from contracts.scanner_credit_ledger import CreditLedger, BudgetBlocked, DuplicateRequest


def config():
    return json.loads((Path(__file__).resolve().parents[1] / 'config/market_options_scanner_v1.json').read_text())


def directory(tmp_path):
    path = tmp_path / 'directory.csv'
    path.write_text('underlying,option_root,provider_symbol,product_type,mapping_status\n'
                    'NEWCO,NEWCO,NEWCO,STOCK,VERIFIED\n'
                    'FUND,FUND,FUND,ETF,VERIFIED\n'
                    'MYSTERY,MYSTERY,,STOCK,UNMAPPED\n'
                    'SPX,SPX,SPX,INDEX,VERIFIED\n', encoding='utf8')
    return load_directory(path, {'source': 'TEST_OPTIONS_DIRECTORY', 'as_of': '2026-12-02',
        'directory_kind': 'OPTIONS_LISTING_REFERENCE', 'full_market': False}, config())


def quote(symbol='NEWCO270319C00100000', **changes):
    row = {'option_symbol': symbol, 'underlying': 'NEWCO', 'bid': 1, 'ask': 1.1,
           'iv': 1.5, 'open_interest': 100, 'volume': 50,
           'provider_quote_time': '2026-12-02T15:00:00Z', 'underlying_price': 100,
           'raw_evidence_hash': 'fixture', 'source_provenance': 'SAVED_PROVIDER_RESPONSE'}
    return {**row, **changes}


def test_discovery_has_no_stock_watchlist_or_short_dte_ceiling(tmp_path):
    d = directory(tmp_path)
    assert set(d['eligible']) == {'NEWCO', 'FUND'}
    assert len(d['exclusions']) == 2
    row = assess_contract(quote(), '2026-12-02T15:01:00Z', config(), {})
    assert row['calendar_dte'] > 60
    assert row['opportunity_state'] == 'RESEARCH_CANDIDATE'
    assert row['execution_allowed'] is False
    assert 'HIGH_IV_IS_NOT_AN_AUTOMATIC_REJECTION' in row['disclosures']
    assert row['monetisation_state'] == 'UNASSESSED'


def test_one_day_contract_is_discovered_and_expiry_is_not_the_hold():
    row = assess_contract(quote('NEWCO261203P00100000'), '2026-12-02T15:01:00Z', config(), {})
    assert row['calendar_dte'] == 1
    assert row['planned_hold_sessions'] is None
    assert row['opportunity_state'] == 'RESEARCH_CANDIDATE'


@pytest.mark.parametrize('bid,ask,state', [(0,1,'ZERO_BID'), (2,1,'CROSSED'), (None,1,'ONE_SIDED')])
def test_invalid_quotes_stay_visible_and_never_become_candidates(bid, ask, state):
    row = assess_contract(quote(bid=bid, ask=ask), '2026-12-02T15:01:00Z', config(), {})
    assert row['quote_state'] == state
    assert row['opportunity_state'] == 'QUOTE_UNUSABLE'
    assert row['spread_pct_mid'] is None


def test_credit_reservations_survive_restart_and_uncertain_requests_are_not_retried(tmp_path):
    ledger = CreditLedger(tmp_path / 'credits.sqlite', 'R1', 2, mode='SIMULATION')
    ledger.reserve('one', 1)
    ledger.uncertain('one', 'timeout')
    again = CreditLedger(tmp_path / 'credits.sqlite', 'R1', 2, mode='SIMULATION')
    with pytest.raises(DuplicateRequest):
        again.reserve('one', 1)
    again.reserve('two', 1)
    with pytest.raises(BudgetBlocked):
        again.reserve('three', 1)
    again.settle('two', 0, {'http_status': 204})
    again.reserve('three', 1)
    assert again.summary()['held_credits'] == 2


def test_measured_entry_costs_and_saved_direction_are_context_not_expected_profits():
    row = assess_contract(quote(multiplier=100), '2026-12-02T15:01:00Z', config(),
        {'NEWCO':[{'ticker':'NEWCO','direction':'BULL','contract_symbol':'OTHER','lab_verdict':'WATCH'}]})
    assert row['saved_thesis_alignment']=='ALIGNED_SAVED_THESIS'
    assert row['entry_premium_contract_units']==pytest.approx(110)
    assert row['round_trip_spread_drag_pct']==pytest.approx(100*.1/1.1)
    assert row['premium_pct_underlying']==pytest.approx(1.1)
    assert row['saved_contract_context'] is None
    assert row['monetisation_state']=='UNASSESSED'
    assert row['execution_allowed'] is False


def test_conflicting_saved_directions_do_not_manufacture_a_direction():
    row = assess_contract(quote(),'2026-12-02T15:01:00Z',config(),
        {'NEWCO':[{'direction':'BULL'},{'direction':'BEAR'}]})
    assert row['saved_thesis_alignment']=='CONFLICTING_SAVED_THESES'
    assert row['opportunity_state']=='RESEARCH_CANDIDATE'
