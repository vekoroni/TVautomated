"""S8 business rules: a data-only refresh never calls a model or spends budget, and never overwrites a scored
evening record. Scope (ACK 28 Nov 2026): board and operating cycle only; the pipeline macro packet is untouched."""

import importlib.util
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/rel01b_saved_macro_20261126'


def runner():
    spec = importlib.util.spec_from_file_location('refresh_measured_data', ROOT / 'scripts/refresh_measured_data.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def isolated_root(tmp_path):
    """A minimal repo-shaped folder: the saved measured fixture as dropbox/market_data."""
    root = tmp_path / 'repo'
    shutil.copytree(FIXTURE, root / 'dropbox/market_data')
    (root / 'config').mkdir(parents=True)
    for name in ('macro_data_refresh_v1.json',):
        shutil.copy(ROOT / 'config' / name, root / 'config' / name)
    return root


class Recorder:
    def __init__(self, codes=None):
        self.calls, self.codes = [], codes or {}

    def __call__(self, cmd, *, cwd=None, env=None, timeout=None, **kw):
        self.calls.append((list(map(str, cmd)), dict(env or {})))
        key = next((k for k, c in self.codes.items() if k in ' '.join(map(str, cmd))), None)
        class R: returncode = self.codes[key] if key else 0
        return R()


# ── slots, from the session clock, in ET ─────────────────────────────────────

def test_slots_are_in_et_and_map_to_the_approved_uk_times_in_winter():
    m = runner()
    cfg = m.load_config()
    # 30 Nov 2026 (Monday, both clocks on standard time): 14:45 / 19:30 / 22:15 UK.
    assert m.slot_due(utc(2026, 11, 30, 14, 50), cfg)['slot_et'] == '09:45'
    assert m.slot_due(utc(2026, 11, 30, 19, 35), cfg)['slot_et'] == '14:30'
    assert m.slot_due(utc(2026, 11, 30, 22, 20), cfg)['slot_et'] == '17:15'
    assert m.slot_due(utc(2026, 11, 30, 16, 0), cfg) is None
    assert m.slot_due(utc(2026, 11, 28, 14, 50), cfg) is None          # Saturday


def test_plan_only_lists_the_triggers_and_writes_nothing(tmp_path):
    m = runner()
    root = isolated_root(tmp_path)
    before = sorted(p.relative_to(root).as_posix() for p in root.rglob('*'))
    rec = Recorder()
    plan = m.plan(utc(2026, 11, 30, 14, 50), root=root)
    assert sorted(p.relative_to(root).as_posix() for p in root.rglob('*')) == before
    assert rec.calls == []
    assert plan['due_slot']['slot_et'] == '09:45' and plan['reference_session'] == '2026-11-27'
    assert [s['slot_uk'] for s in plan['today_slots']] == ['14:45', '19:30', '22:15']
    assert [s['key'] for s in plan['steps']] == ['fred_fetch', 'macro_module', 'bonds', 'fred_merge', 'futures']
    assert plan['model_calls'] is False and plan['budget'] == 'NONE' and plan['board_build_kind'] == 'DATA_REFRESH'
    assert plan['pipeline_macro_packet'] == 'NOT_WRITTEN'
    assert 'SOFR' in plan['fred_publication_clock'] and len(plan['measured_identity']) == 64


# ── execute: no model, no budget, own build kind ─────────────────────────────

def test_execute_runs_data_steps_then_board_without_model_or_budget(tmp_path, monkeypatch):
    m = runner()
    root = isolated_root(tmp_path)
    import contracts.macro_build_budget as budget
    monkeypatch.setattr(budget, 'reserve', lambda *a, **k: pytest.fail('budget reserved'))
    monkeypatch.setenv('AVSH_FULL_BUILD_ID', 'leaked-token')
    rec = Recorder()
    identities = iter(['A', 'B'])
    monkeypatch.setattr(m, 'refresh_identity', lambda root, session: next(identities))
    code, receipt = m.execute(utc(2026, 11, 30, 22, 20), root=root, run=rec, writers_active=lambda cfg: False)
    assert code == 0 and receipt['status'] == 'BOARD_REFRESHED'
    scripts = [c[0] for c in rec.calls]
    joined = [' '.join(s) for s in scripts]
    assert not any(f in j for j in joined for f in ('build_macro_json.py', 'publish_macro_data_only.py', 'sync_macro_feeds.py'))
    assert joined[-1].endswith('-m macro_board --refresh')
    for _, env in rec.calls:
        assert env['AVSH_BOARD_AI'] == '0' and env['AVSH_RUN_SESSION'] == 'DataRefresh'
        assert 'AVSH_FULL_BUILD_ID' not in env and env['AVSH_SESSION_CUTOFF'] == '2026-11-30'
    saved = json.loads((root / 'data/macro/delivery/data_refresh_receipt.json').read_text(encoding='utf-8'))
    assert saved['runs']['2026-11-30']['17:15']['status'] == 'BOARD_REFRESHED'
    assert not (root / 'dropbox/macro/macro_intelligence_latest.json').exists()


def test_data_refresh_board_never_writes_the_scored_evening_record():
    from macro_board.build_board import build_kind, snapshot_name
    from macro_board.scorecard import SCORED_SNAPSHOT
    # 22:20 UK on a session is after the US close: the clock alone would say EVENING.
    assert build_kind(utc(2026, 11, 30, 22, 20), '')[0] == 'EVENING'
    kind, source = build_kind(utc(2026, 11, 30, 22, 20), 'DataRefresh')
    assert (kind, source) == ('DATA_REFRESH', 'runner')
    assert not SCORED_SNAPSHOT.match(snapshot_name('2026-11-30', kind))


def test_unchanged_measured_values_skip_the_board(tmp_path, monkeypatch):
    m = runner()
    root = isolated_root(tmp_path)
    monkeypatch.setattr(m, 'refresh_identity', lambda root, session: 'SAME')
    rec = Recorder()
    m.execute(utc(2026, 11, 30, 14, 50), root=root, run=rec, writers_active=lambda cfg: False)
    rec2 = Recorder()
    code, receipt = m.execute(utc(2026, 11, 30, 19, 35), root=root, run=rec2, writers_active=lambda cfg: False)
    assert code == 0 and receipt['status'] == 'UNCHANGED'
    assert not any('macro_board' in ' '.join(c[0]) for c in rec2.calls)


def test_a_slot_runs_once_and_outside_a_slot_nothing_runs(tmp_path, monkeypatch):
    m = runner()
    root = isolated_root(tmp_path)
    identities = iter(['A', 'B'])
    monkeypatch.setattr(m, 'refresh_identity', lambda root, session: next(identities))
    m.execute(utc(2026, 11, 30, 14, 50), root=root, run=Recorder(), writers_active=lambda cfg: False)
    rec = Recorder()
    assert m.execute(utc(2026, 11, 30, 15, 0), root=root, run=rec, writers_active=lambda cfg: False)[1]['status'] == 'ALREADY_RAN'
    assert m.execute(utc(2026, 11, 30, 16, 0), root=root, run=rec, writers_active=lambda cfg: False)[1]['status'] == 'NOT_DUE'
    assert rec.calls == []


# ── S8.4 busy is non-fatal; a failure keeps the previous views ───────────────

def test_an_active_writer_defers_without_running_anything(tmp_path):
    m = runner()
    root = isolated_root(tmp_path)
    rec = Recorder()
    code, receipt = m.execute(utc(2026, 11, 30, 14, 50), root=root, run=rec, writers_active=lambda cfg: True)
    assert (code, receipt['status']) == (3, 'DEFERRED_WRITER_ACTIVE') and rec.calls == []


def test_a_live_lock_defers_and_a_dead_writers_lock_is_set_aside(tmp_path, monkeypatch):
    import os
    m = runner()
    root = isolated_root(tmp_path)
    lock = root / 'data/macro/delivery/data_refresh.lock'
    lock.parent.mkdir(parents=True)
    lock.write_text(str(os.getpid()), encoding='utf-8')              # this process is alive
    code, receipt = m.execute(utc(2026, 11, 30, 14, 50), root=root, run=Recorder(), writers_active=lambda cfg: False)
    assert (code, receipt['status']) == (3, 'DEFERRED_LOCKED')
    lock.write_text('999999999', encoding='utf-8')                   # no such process
    old = 1_000_000_000
    os.utime(lock, (old, old))
    monkeypatch.setattr(m, 'refresh_identity', lambda root, session: 'X')
    code, receipt = m.execute(utc(2026, 11, 30, 14, 50), root=root, run=Recorder(), writers_active=lambda cfg: False)
    assert receipt['status'] == 'BOARD_REFRESHED' and receipt['stale_lock_set_aside']
    assert not lock.exists()


def test_a_failed_step_is_named_and_a_failed_board_keeps_the_previous_board(tmp_path, monkeypatch):
    m = runner()
    root = isolated_root(tmp_path)
    identities = iter(['A', 'B'])
    monkeypatch.setattr(m, 'refresh_identity', lambda root, session: next(identities))
    rec = Recorder(codes={'bond_macro_intelligence.py': 1, '-m macro_board': 1})
    code, receipt = m.execute(utc(2026, 11, 30, 14, 50), root=root, run=rec, writers_active=lambda cfg: False)
    assert code == 2 and receipt['status'] == 'BOARD_FAILED_PREVIOUS_VIEWS_KEPT'
    assert receipt['steps']['bonds'] == {'code': 1, 'status': 'FAILED'}
    saved = json.loads((root / 'data/macro/delivery/data_refresh_receipt.json').read_text(encoding='utf-8'))
    assert saved.get('board_identity') is None                       # the next slot will try the board again


# ── S8.5 the Windows task is created disabled; ACK enables it ────────────────

def test_install_script_registers_the_task_disabled_and_runner_calls_execute():
    install = (ROOT / 'scripts/install_macro_data_refresh_task.ps1').read_text(encoding='utf-8')
    assert 'Register-ScheduledTask' in install and 'Disable-ScheduledTask' in install
    assert 'AVSHUNTER_MacroDataRefresh' in install and 'Run-MacroDataRefresh.ps1' in install
    run = (ROOT / 'Run-MacroDataRefresh.ps1').read_text(encoding='utf-8')
    assert 'refresh_measured_data.py' in run and '--execute' in run


def test_the_full_scheduler_defers_while_a_data_refresh_runs():
    text = (ROOT / 'scripts/scheduled_macro_builds.py').read_text(encoding='utf-8')
    assert 'refresh_measured_data' in text
