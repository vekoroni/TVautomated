"""v3 intake, phase 1 (ACK 28 Nov 2026): a valid v3 file in dropbox/macro is accepted and archived by its exact bytes;
a bad file is quarantined with plain reasons and never stops the run; the old feeds and pipeline inputs are untouched."""
import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / 'Enhancements/macro_automations_v3'

from contracts import macro_v3_intake as intake  # noqa: E402


def example(kind):
    name = 'avshunter_news_narrative_v3_0' if kind == 'news' else 'avshunter_event_calendar_v3_0'
    return json.loads((D / f'{name}.example.json').read_text(encoding='utf-8'))


def drop(root, doc, prefix):
    stamp = doc['generated_at_utc'].replace('-', '').replace(':', '')
    path = root / 'dropbox/macro' / f'{prefix}_{stamp}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1), encoding='utf-8')
    return path


NOW = datetime(2026, 11, 27, 13, 0, tzinfo=timezone.utc)


def test_valid_files_are_accepted_archived_byte_for_byte_and_pointed_to(tmp_path):
    news = drop(tmp_path, example('news'), 'avshunter_news_narrative')
    cal = drop(tmp_path, example('calendar'), 'avshunter_event_calendar')
    report = intake.receive(tmp_path, now=NOW)
    assert report['status'] == 'OK' and {f['status'] for f in report['files']} == {'ACCEPTED'}
    for path, kind in ((news, 'news_narrative'), (cal, 'event_calendar')):
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        assert (tmp_path / 'data/macro/delivery_v3/archive' / f'{sha}.json').read_bytes() == path.read_bytes()
        latest = intake.read_latest(tmp_path, kind, now=NOW)
        # ACK 30 Nov two-hour rule: the 06:50 cutoff calendar is stale at 13:00,
        # even though intake just received it; the 11:20 News cutoff is current.
        assert latest['status'] == ('STALE' if kind == 'event_calendar' else 'CURRENT')
        assert latest['pointer']['sha256'] == sha
        assert latest['pointer']['lineage'] == 'FIRST_ACCEPTED_RUN'
        assert latest['pointer']['provenance']['status'] == 'MANUAL_DOWNLOAD_CHAT_NOT_RECORDED'
    assert intake.read_latest(tmp_path, 'news_narrative', now=NOW)['pointer']['changes']['developments'] == {'UPDATED': 1}


def test_a_bad_file_is_quarantined_with_reasons_and_left_in_place(tmp_path):
    bad = example('news')
    bad['narrative']['scenarios'][0]['invalidation'][0]['series'] = 'DGS30'
    path = drop(tmp_path, bad, 'avshunter_news_narrative')
    report = intake.receive(tmp_path, now=NOW)
    assert report['status'] == 'REJECTIONS' and path.exists()
    f = report['files'][0]
    assert f['status'] == 'REJECTED' and any('DGS30' in p for p in f['problems'])
    assert (tmp_path / 'data/macro/delivery_v3/quarantine' / f'{f["sha256"]}.json').exists()
    assert intake.read_latest(tmp_path, 'news_narrative', now=NOW)['status'] == 'MISSING'


def test_name_time_must_match_generated_at_and_unreadable_json_is_rejected(tmp_path):
    doc = example('calendar')
    path = drop(tmp_path, doc, 'avshunter_event_calendar')
    path.rename(path.with_name('avshunter_event_calendar_20261127T000000Z.json'))
    (tmp_path / 'dropbox/macro/avshunter_news_narrative_20261127T120000Z.json').write_text('{not json', encoding='utf-8')
    report = intake.receive(tmp_path, now=NOW)
    reasons = {f['file']: f['problems'] for f in report['files']}
    assert any('file name time' in p for p in reasons['avshunter_event_calendar_20261127T000000Z.json'])
    assert any('not valid JSON' in p for p in reasons['avshunter_news_narrative_20261127T120000Z.json'])


def test_repeat_runs_are_idempotent_and_lineage_gaps_are_named(tmp_path):
    first = example('news')
    drop(tmp_path, first, 'avshunter_news_narrative')
    intake.receive(tmp_path, now=NOW)
    assert [f['status'] for f in intake.receive(tmp_path, now=NOW)['files']] == ['ALREADY_RECEIVED']
    second = copy.deepcopy(first)
    second.update(run_id='NN_20261127T211500Z_US_CLOSE', previous_run_id='NN_20261126T211500Z_US_CLOSE',
                  generated_at_utc='2026-11-27T21:15:00Z', evidence_cutoff_utc='2026-11-27T21:10:00Z')
    second['producer']['slot'] = 'US_CLOSE'
    drop(tmp_path, second, 'avshunter_news_narrative')
    intake.receive(tmp_path, now=NOW)
    latest = intake.read_latest(tmp_path, 'news_narrative', now=NOW)['pointer']
    assert latest['run_id'] == 'NN_20261127T211500Z_US_CLOSE' and latest['lineage'] == 'GAP_PREVIOUS_RUN_NOT_RECEIVED'
    assert latest['accepted_runs'] == 2


def test_old_feeds_and_other_files_in_the_folder_are_never_touched(tmp_path):
    macro = tmp_path / 'dropbox/macro'; macro.mkdir(parents=True)
    old = {name: b'{"old": true}' for name in ('avshunter_us_money_index.json', 'avshunter_macro_enrichment_delta.json',
                                              'economic_events_latest.json', 'macro_intelligence_latest.json')}
    for name, raw in old.items():
        (macro / name).write_bytes(raw)
    drop(tmp_path, example('news'), 'avshunter_news_narrative')
    report = intake.receive(tmp_path, now=NOW)
    assert [f['file'] for f in report['files']] == ['avshunter_news_narrative_20261127T113000Z.json']
    for name, raw in old.items():
        assert (macro / name).read_bytes() == raw
    assert not (tmp_path / 'data/macro/delivery').exists()            # the old intake's state is untouched


def test_stale_and_tampered_archive_are_reported_never_raised(tmp_path):
    drop(tmp_path, example('calendar'), 'avshunter_event_calendar')
    intake.receive(tmp_path, now=NOW)
    later = datetime(2026, 11, 29, 13, 0, tzinfo=timezone.utc)
    assert intake.read_latest(tmp_path, 'event_calendar', now=later)['status'] == 'STALE'
    pointer = json.loads((tmp_path / 'data/macro/delivery_v3/latest_event_calendar.json').read_text(encoding='utf-8'))
    (tmp_path / pointer['stored_at']).write_bytes(b'{}')
    assert intake.read_latest(tmp_path, 'event_calendar', now=NOW)['status'] == 'INTEGRITY_FAILED'


def test_a_busy_intake_defers_and_the_script_never_stops_the_run_for_a_bad_file(tmp_path, monkeypatch):
    state = tmp_path / 'data/macro/delivery_v3'; state.mkdir(parents=True)
    (state / 'intake.lock').write_text('1', encoding='utf-8')
    assert intake.receive(tmp_path, now=NOW)['status'] == 'DEFERRED_INTAKE_BUSY'
    import importlib.util
    spec = importlib.util.spec_from_file_location('iv3', ROOT / 'scripts/intake_macro_v3.py')
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    monkeypatch.setattr(m, 'receive', lambda root: {'status': 'REJECTIONS', 'files': [{'file': 'x', 'status': 'REJECTED', 'problems': ['p']}], 'latest': {}})
    assert m.main() == 0


def test_board_side_by_side_summary_is_display_only_and_names_missing_feeds(tmp_path):
    from macro_board import v3_side_by_side as sbs
    class Read:
        def __init__(self, status, as_of): self.s, self.a = status, as_of
        def public(self): return {'status': self.s, 'as_of': self.a}
    external = {'us_money_index': Read('FRESH', '2026-11-27T08:04:01Z'), 'enrichment': Read('STALE', None)}
    empty = sbs.build(tmp_path, external, now=NOW)
    assert empty['status'] == 'OK' and empty['feeds']['news_narrative']['status'] == 'MISSING'
    drop(tmp_path, example('news'), 'avshunter_news_narrative')
    drop(tmp_path, example('calendar'), 'avshunter_event_calendar')
    intake.receive(tmp_path, now=NOW)
    out = sbs.build(tmp_path, external, now=NOW)
    news = out['feeds']['news_narrative']
    assert out['authority'] == 'DISPLAY_ONLY_NO_CONSUMER' and news['status'] == 'CURRENT'
    assert any(s['type'] == 'STAND_ASIDE' for s in news['summary']['scenarios'])
    assert [s['rank'] for s in news['summary']['scenarios']] == sorted(s['rank'] for s in news['summary']['scenarios'])
    assert out['feeds']['event_calendar']['summary']['releases'] >= 1
    rows = {r['old_feed']: r for r in out['comparison']}
    assert rows['US Money Index']['old_status'] == 'FRESH' and rows['Economic events']['old_status'] == 'MISSING'
    assert rows['US Money Index']['v3_status'] == 'CURRENT'
    assert sbs.build(None, external, now=NOW)['status'] == 'FAILED'          # never raises


def test_an_unexpected_intake_error_is_named_and_never_stops_the_run(monkeypatch, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location('iv3b', ROOT / 'scripts/intake_macro_v3.py')
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    def boom(root): raise OSError('disk')
    monkeypatch.setattr(m, 'receive', boom)
    assert m.main() == 0 and 'V3 INTAKE ERROR' in capsys.readouterr().out


# ── met when written (ACK 28 Nov 2026) ──────────────────────────────────────

CHATGPT = ROOT / 'tests/fixtures/v3_chatgpt_20261128'


def fixture_measure():
    import pandas as pd
    from macro_board.cycle_tripwires import measure_all
    from macro_board.operating_cycle import load_policy
    rel = ROOT / 'tests/fixtures/rel01b_saved_macro_20261126'
    fred = pd.read_csv(rel / 'avshunter_fred_master.csv', index_col=0, parse_dates=True)
    sessions = pd.bdate_range(end='2026-11-27', periods=30)
    closes = pd.DataFrame({t: [600.0 + i for i in range(30)] for t in ('SPY', 'QQQ', 'IWM', 'HYG', 'LQD', 'USO', 'UUP')}, index=sessions)
    raw = {'vix_term_snapshot': ('vix_term_dxy_snapshot.csv', (rel / 'vix_term_dxy_snapshot.csv').read_bytes())}
    cfg = json.loads((ROOT / 'macro_board/config/macro_board_config_v1.json').read_bytes())
    from datetime import date
    return lambda s: measure_all(fred, closes.loc[:s], raw, date.fromisoformat(s), load_policy(), cfg)


def test_conditions_already_met_when_written_are_labelled_on_the_chatgpt_file():
    from macro_board.v3_side_by_side import when_written
    doc = json.loads((CHATGPT / 'avshunter_news_narrative_20261128T122714Z.json').read_text(encoding='utf-8'))
    # As written (cutoff 28 Nov -> session 27 Nov): the saved Cboe snapshot holds 25 Nov, so nothing is asserted.
    as_written = when_written(doc, fixture_measure())
    assert as_written['session'] == '2026-11-27'
    assert {c['label'] for c in as_written['checks'].values()} == {'UNASSESSED_WHEN_WRITTEN'}
    # Judged against the 25 Nov close the snapshot does hold: two scenarios start invalidated, one does not.
    doc['evidence_cutoff_utc'] = '2026-11-25T23:00:00Z'
    out = when_written(doc, fixture_measure())
    labels = {k.split('#')[0]: v['label'] for k, v in out['checks'].items()}
    assert labels == {'SCN_20261128_WAIT_FOR_FULL_SESSION': 'MET_WHEN_WRITTEN', 'SCN_20261128_TECH_RECOVERY': 'MET_WHEN_WRITTEN',
                      'SCN_20261128_ENERGY_RISK_BROADENS': 'NOT_MET_WHEN_WRITTEN'}
    ratio = out['checks']['SCN_20261128_WAIT_FOR_FULL_SESSION#0']
    assert round(ratio['measured'], 4) == round(26.29 / 28.29, 4) and ratio['observation_date'] == '2026-11-25'


def test_without_measurements_every_check_is_unassessed_never_neutral():
    from macro_board.v3_side_by_side import when_written
    out = when_written(example('news'), None)
    assert out['checks'] and {c['reason'] for c in out['checks'].values()} == {'NO_MEASUREMENTS_SUPPLIED'}


def test_the_first_complete_assessment_is_kept_and_an_incomplete_one_is_retried(tmp_path):
    from macro_board import v3_side_by_side as sbs
    doc = json.loads((CHATGPT / 'avshunter_news_narrative_20261128T122714Z.json').read_text(encoding='utf-8'))
    doc['evidence_cutoff_utc'] = '2026-11-25T23:00:00Z'
    state = tmp_path / 'state'
    first = sbs._news(doc, fixture_measure(), state=state, sha='a' * 64)
    assert first['when_written_recorded'] is True and first['met_when_written'] == 2
    later = sbs._news(doc, lambda s: {}, state=state, sha='a' * 64)          # the snapshot has moved on
    assert later['met_when_written'] == 2
    doc2 = dict(doc, evidence_cutoff_utc='2026-11-28T12:25:22Z')
    pending = sbs._news(doc2, fixture_measure(), state=state, sha='b' * 64)
    assert pending['when_written_recorded'] is False and not (state / 'when_written' / ('b' * 64 + '.json')).exists()


def test_both_chatgpt_trial_files_pass_the_contract_and_the_intake(tmp_path):
    import shutil
    from contracts.macro_v3_contract import validate_file
    (tmp_path / 'dropbox/macro').mkdir(parents=True)
    for f in CHATGPT.glob('*.json'):
        assert validate_file(f) == [], f.name
        shutil.copy(f, tmp_path / 'dropbox/macro' / f.name)
    report = intake.receive(tmp_path, now=datetime(2026, 11, 28, 13, 0, tzinfo=timezone.utc))
    assert {f['status'] for f in report['files']} == {'ACCEPTED'}
