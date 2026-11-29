"""S7 business rules: a measured value always wins over a GPT value for the same series; the GPT file is
unchanged byte for byte. Acceptance: on the 25 Nov fixture, USMI vix_close null is shown as 28.29 measured
with GPT's note beside it."""

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from macro_board import intake_overlay as ov

ROOT = Path(__file__).resolve().parents[1]
MARKET = ROOT / 'tests/fixtures/rel01b_saved_macro_20261126'
USMI = ROOT / 'tests/fixtures/s7_usmi_20261126/avshunter_us_money_index.json'
SESSION = '2026-11-25'


def overlay_25_nov():
    measurements, inputs = ov.measure_for_intake(MARKET, SESSION)
    feed = ov.gpt_feed(USMI, as_of_path='analysis_window.as_of_utc')
    return ov.build_overlay({'usmi': feed}, measurements, as_of_session=SESSION, measured_inputs=inputs), measurements


def by_path(overlay):
    return {f['gpt_path']: f for f in overlay['fields']}


# ── unit rules ───────────────────────────────────────────────────────────────

def m(value, unit='PERCENT', date='2026-11-24', status='OK'):
    return {'value': value, 'unit': unit, 'observation_date': date, 'status': status, 'source': 'test', 'identity': 'X'}


def spec(**kw):
    base = {'feed': 'usmi', 'gpt_path': 'a.b', 'label': 'L', 'series': 'S', 'gpt_unit': 'PERCENT', 'tolerance': 0.01}
    return {**ov.load_config(), 'fields': [{**base, **kw}]}


def one(doc, measurements, cfg):
    return ov.build_overlay({'usmi': {'document': doc, 'file': 'u.json', 'sha256': 'h', 'as_of_utc': 't'}},
                            measurements, as_of_session=SESSION, measured_inputs={}, cfg=cfg)['fields'][0]


def test_measured_value_wins_and_gpt_value_is_shown_beside_it():
    row = one({'a': {'b': 4.5, 'b_provenance': 'vendor page', 'observed_at_utc': '2026-11-25T15:00Z'}}, {'S': m(4.63)}, spec())
    assert row['verdict'] == 'DISAGREE' and row['value_used'] == 4.63 and row['value_used_source'] == 'MEASURED'
    assert row['gpt']['value'] == 4.5 and row['gpt']['note'] == {'b_provenance': 'vendor page'}
    assert row['gpt']['observed'] == '2026-11-25T15:00Z' and row['measured']['observation_date'] == '2026-11-24'
    assert row['gap_in_measured_unit'] == pytest.approx(-0.13)


def test_agree_within_tolerance_in_the_measured_unit_after_explicit_conversion():
    row = one({'a': {'b': 28}}, {'S': m(0.28)}, spec(gpt_unit='BASIS_POINTS'))
    assert row['verdict'] == 'AGREE' and row['conversion']['factor'] == 0.01
    row = one({'a': {'b': 916.613}}, {'S': m(916613.0, unit='MILLIONS_USD')}, spec(gpt_unit='BILLIONS_USD', tolerance=1.0))
    assert row['verdict'] == 'AGREE'


def test_gpt_null_is_measured_only_never_neutral_and_absent_measure_is_gpt_only():
    assert one({'a': {'b': None}}, {'S': m(28.29, unit='INDEX_POINTS')}, spec(gpt_unit='INDEX_POINTS'))['verdict'] == 'MEASURED_ONLY'
    row = one({'a': {'b': 3.75}}, {'S': m(None, status='MISSING_OR_STALE')}, spec())
    assert row['verdict'] == 'GPT_ONLY' and row['reason'] == 'MISSING_OR_STALE' and row['value_used'] is None
    assert one({'a': {}}, {}, spec())['verdict'] == 'MISSING'


def test_unit_without_a_conversion_is_never_compared():
    row = one({'a': {'b': 1.1}}, {'S': m(1.1, unit='USD_PER_EUR')}, spec(gpt_unit='PERCENT'))
    assert row['verdict'] == 'GPT_ONLY' and row['reason'] == 'UNIT_MISMATCH_NO_CONVERSION'


def test_gpt_file_is_read_as_exact_bytes_and_a_changed_file_is_refused(tmp_path):
    path = tmp_path / 'u.json'
    path.write_bytes(USMI.read_bytes())
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    feed = ov.gpt_feed(path, expected_sha256=before)
    assert feed['sha256'] == before
    path.write_bytes(path.read_bytes() + b' ')
    with pytest.raises(ValueError):
        ov.gpt_feed(path, expected_sha256=before)


# ── acceptance on the 25 Nov fixture ────────────────────────────────────────

def test_usmi_vix_close_null_is_shown_as_the_measured_cboe_close_with_gpt_note_beside():
    before = USMI.read_bytes()
    overlay, measurements = overlay_25_nov()
    assert USMI.read_bytes() == before                                  # GPT file unchanged byte for byte
    row = by_path(overlay)['cross_asset.equities.last_us_cash_session.vix_close']
    assert row['verdict'] == 'MEASURED_ONLY'
    assert row['value_used'] == 28.29 and row['measured']['observation_date'] == SESSION
    assert row['measured']['identity'] == 'CBOE_VIX_CLOSE'
    assert 'vix_close_provenance' in (row['gpt']['note'] or {})
    assert overlay['gpt_inputs']['usmi']['sha256'] == hashlib.sha256(before).hexdigest()


def test_each_mapped_measurement_equals_its_archived_source_on_the_fixture():
    overlay, measurements = overlay_25_nov()
    rows = by_path(overlay)
    snap = pd.read_csv(MARKET / 'vix_term_dxy_snapshot.csv').set_index('series')
    fred = pd.read_csv(MARKET / 'avshunter_fred_master.csv', index_col=0, parse_dates=True)
    assert rows['cross_asset.volatility.official_cboe_page_spot_display.vix_spot_display']['verdict'] == 'AGREE'
    assert rows['cross_asset.volatility.vix_spot']['measured']['value'] == float(snap.loc['VIX', 'value'])
    # GPT's "vix_spot" 26.36 is FRED VIXCLS for 24 Nov, not the 25 Nov Cboe close: a listed disagreement.
    assert rows['cross_asset.volatility.vix_spot']['verdict'] == 'DISAGREE'
    hy = rows['cross_asset.credit.hy_oas_pct']
    assert hy['verdict'] == 'AGREE' and hy['measured']['value'] == float(fred['BAMLH0A0HYM2'].dropna().loc[hy['measured']['observation_date']])
    for path, series in (('cross_asset.rates.official_previous_day.us_2y_pct', 'DGS2'),
                         ('cross_asset.rates.official_previous_day.us_10y_pct', 'DGS10'),
                         ('cross_asset.liquidity.sofr_pct', 'SOFR')):
        r = rows[path]
        if r['measured']['value'] is not None:
            assert r['measured']['value'] == float(fred[series].dropna().loc[r['measured']['observation_date']])
    # No saved futures snapshot in this fixture: WTI is GPT_ONLY, never resolved by USO.
    assert rows['cross_asset.oil_inflation.wti_usd_bbl']['verdict'] == 'GPT_ONLY'
    assert {i['gpt_path'] for i in overlay['investigation_list']} == {p for p, r in rows.items() if r['verdict'] == 'DISAGREE'}
    assert overlay['measured_inputs']['vix_term_snapshot']['sha256'] == hashlib.sha256((MARKET / 'vix_term_dxy_snapshot.csv').read_bytes()).hexdigest()


def test_overlay_is_reproducible_and_hash_bound():
    a, _ = overlay_25_nov()
    b, _ = overlay_25_nov()
    assert a['overlay_sha256'] == b['overlay_sha256'] and len(a['overlay_sha256']) == 64


# ── S7.1 the model sees measured values; S7.4 fingerprint ───────────────────

def test_prompt_carries_the_overlay_section_before_the_gpt_advisory_and_leaves_usmi_unchanged():
    import build_macro_json as builder
    overlay, _ = overlay_25_nov()
    usmi = {'packet_id': 'p', 'authority': 'ADVISORY_ONLY'}
    payload = {'data': {'measured_overlay': overlay, 'macro_csv': 'Date,X\n2026-11-25,1\n'}, 'loaded_at': '2026-11-26T12:00:00Z'}
    text = builder.format_data_for_prompt(payload)
    assert 'MEASURED OVERLAY' in text and '28.29' in text
    assert 'measured value wins' in text.lower()
    assert payload['data']['measured_overlay'] is overlay and usmi == {'packet_id': 'p', 'authority': 'ADVISORY_ONLY'}


def test_measured_identity_changes_with_values_not_with_capture_time():
    _, measurements = overlay_25_nov()
    base = ov.measured_identity(measurements)
    moved = {**measurements, 'VIX': {**measurements['VIX'], 'value': 30.0}}
    assert ov.measured_identity(moved) != base
    recaptured = {k: {**v, 'captured_at_utc': 'later'} for k, v in measurements.items()}
    assert ov.measured_identity(recaptured) == base


def test_build_fingerprint_includes_the_measured_identity(tmp_path, monkeypatch):
    from contracts import macro_build_budget as budget
    calls = []
    monkeypatch.setattr(budget, '_measured_identity', lambda root, day: calls.append(day) or 'A')
    one_ = budget.build_fingerprint(tmp_path, 'pre_open', '2026-11-26')
    monkeypatch.setattr(budget, '_measured_identity', lambda root, day: 'B')
    two = budget.build_fingerprint(tmp_path, 'pre_open', '2026-11-26')
    assert calls == ['2026-11-26'] and one_ != two


# ── S7.3 board shows measured first ─────────────────────────────────────────

def test_board_usmi_block_shows_measured_value_first_with_gpt_beside():
    from macro_board.build_board import usmi_measured_rows
    overlay, _ = overlay_25_nov()
    rows = usmi_measured_rows(overlay)
    vix = next(r for r in rows if r['gpt_path'].endswith('last_us_cash_session.vix_close'))
    assert list(vix)[:3] == ['metric', 'measured', 'gpt']
    assert vix['measured'].startswith('28.29') and vix['verdict'] == 'MEASURED_ONLY'
    template = (ROOT / 'macro_board/board_template.html').read_text(encoding='utf-8')
    assert 'u.measured_overlay' in template and 'Measured (wins)' in template


def test_builder_overlay_binds_the_usmi_bytes_and_names_a_failure(tmp_path):
    from datetime import datetime, timezone
    now = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)          # pre-open build: reference close 25 Nov
    usmi = {'source_path': str(USMI), 'source_file_sha256': hashlib.sha256(USMI.read_bytes()).hexdigest()}
    out = ov.overlay_for_build(MARKET, usmi=usmi, now=now)
    assert out['status'] == 'OK' and out['as_of_session'] == SESSION
    assert by_path(out)['cross_asset.equities.last_us_cash_session.vix_close']['value_used'] == 28.29
    bad = ov.overlay_for_build(MARKET, usmi={**usmi, 'source_file_sha256': '0' * 64}, now=now)
    assert bad['status'] == 'FAILED' and 'changed since it was bound' in bad['reason'] and bad['fields'] == []


def test_board_overlay_never_raises_and_names_a_missing_gpt_file():
    from macro_board.build_board import build_usmi_overlay
    out = build_usmi_overlay(fred=pd.DataFrame(), closes=pd.DataFrame(), external={}, as_of=SESSION, config={})
    assert out == {'status': 'MISSING', 'reason': 'no US Money Index file', 'rows': []}
