"""S8 data-only background refresh (merged macro design; ACK scope 28 Nov 2026: board and operating cycle only).

Rebuilds the measured inputs (FRED, Cboe VIX legs, Treasury par yields, tastytrade futures) and then the board,
whose build runs the operating cycle, with no model call and no budget. The board runs with its own build kind
DATA_REFRESH (AVSH_RUN_SESSION=DataRefresh, set here, never inherited), so it never writes the scored evening
record or the morning/evening scenario and session-plan records. The pipeline macro packet
(dropbox/macro/macro_intelligence_latest.json) is never written.

--plan-only (default): lists the slots, the steps and the measured state; no provider call, no file written.
--execute: runs inside an ET slot (config/macro_data_refresh_v1.json), once per slot. An active writer or a live
lock defers with exit 3 (non-fatal); a failed step is named; a failed board keeps the previous board.
Exit codes: 0 refreshed/unchanged/not due, 2 degraded (a step or the board failed), 3 deferred.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
CONFIG = ROOT / 'config' / 'macro_data_refresh_v1.json'
UK = ZoneInfo('Europe/London')


def load_config(root: Path | None = None) -> dict:
    path = Path(root) / 'config' / CONFIG.name if root else CONFIG
    return json.loads(path.read_text(encoding='utf-8'))


def _slot_times(day, cfg):
    et = ZoneInfo(cfg['timezone'])
    out = []
    for slot in cfg['slots_et']:
        hh, mm = map(int, slot.split(':'))
        start = datetime(day.year, day.month, day.day, hh, mm, tzinfo=et)
        out.append((slot, start))
    return out


def slot_due(now: datetime, cfg: dict) -> dict | None:
    """The ET slot whose window contains ``now``; None outside every window or on a weekend."""
    local = now.astimezone(ZoneInfo(cfg['timezone']))
    if cfg.get('weekdays_only', True) and local.weekday() >= 5:
        return None
    window = timedelta(minutes=int(cfg['slot_window_minutes']))
    for slot, start in _slot_times(local.date(), cfg):
        if start <= local < start + window:
            return {'slot_et': slot, 'et_date': local.date().isoformat(), 'slot_start_utc': start.astimezone(timezone.utc).isoformat()}
    return None


def reference_session(now: datetime) -> tuple:
    """(last completed XNYS session, its close UTC) from the session clock, as Run-MacroInputs.ps1 does."""
    from avshunter.shared.xnys_calendar import session_bounds, session_state
    day = session_state(now)[2]
    return day.isoformat(), session_bounds(day)[1].strftime('%Y-%m-%dT%H:%M:%SZ')


def refresh_identity(root: Path, session: str) -> str:
    """Hash of every registered measured value (value, date, status), read from the saved files only."""
    from macro_board.intake_overlay import measure_for_intake, measured_identity
    measurements, _ = measure_for_intake(Path(root) / 'dropbox/market_data', session)
    return measured_identity(measurements, series=sorted(measurements))


def _read_receipt(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'contract_version': 'macro_data_refresh_receipt_v1', 'runs': {}, 'board_identity': None}


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, indent=1, sort_keys=True), encoding='utf-8')
    tmp.replace(path)


def writers_active(cfg: dict) -> bool:
    """True if another macro/pipeline writer runs (or inspection fails): the same probe as the FULL scheduler."""
    command = ("Get-CimInstance Win32_Process -Filter \"Name='python.exe' OR Name='powershell.exe'\" | Where-Object { "
               "$_.ProcessId -ne $PID -and $_.CommandLine -match '" + cfg['writer_process_pattern'] + "' } | "
               "Select-Object -ExpandProperty ProcessId")
    try:
        probe = subprocess.run(['powershell.exe', '-NoProfile', '-Command', command], capture_output=True, text=True,
                               timeout=60, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.SubprocessError):
        return True
    return bool(probe.returncode or probe.stdout.strip())


def _python(root: Path) -> str:
    venv = Path(root) / 'venv/Scripts/python.exe'
    return str(venv) if venv.is_file() else sys.executable


def _environment(cfg: dict, session: str, close_utc: str) -> dict:
    env = dict(os.environ)
    for name in cfg['scrubbed_environment']:
        env.pop(name, None)
    env.update(PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1', AVSH_RUN_SESSION=cfg['run_session'],
               AVSH_BOARD_AI='0', AVSH_SESSION_CUTOFF=session, AVSH_US_CLOSE_UTC=close_utc)
    return env


def plan(now: datetime, *, root: Path = ROOT) -> dict:
    """Read-only: slots, steps, measured state and the FRED publication clock. No provider call, no write."""
    import csv
    from contracts.fred_publication import publication_clock
    cfg = load_config(root)
    session, close_utc = reference_session(now)
    local = now.astimezone(ZoneInfo(cfg['timezone']))
    receipt = _read_receipt(Path(root) / cfg['receipt_path'])
    today = receipt.get('runs', {}).get(local.date().isoformat(), {})
    manifest = Path(root) / cfg['fred_manifest']
    rows = list(csv.DictReader(manifest.read_text(encoding='utf-8-sig').splitlines())) if manifest.is_file() else []
    return {'contract_version': cfg['contract_version'], 'now_utc': now.isoformat(), 'now_et': local.isoformat(),
            'reference_session': session, 'reference_close_utc': close_utc,
            'slots_run_today': not (cfg.get('weekdays_only', True) and local.weekday() >= 5),
            'today_slots': [{'slot_et': s, 'slot_uk': start.astimezone(UK).strftime('%H:%M'),
                             'ran': (today.get(s) or {}).get('status')} for s, start in _slot_times(local.date(), cfg)],
            'due_slot': slot_due(now, cfg), 'steps': [{'key': s['key'], 'name': s['name'], 'script': s['script'],
                                                       'args': s['args']} for s in cfg['steps']],
            'board_build_kind': cfg['build_kind'], 'model_calls': False, 'budget': 'NONE',
            'pipeline_macro_packet': 'NOT_WRITTEN', 'measured_identity': refresh_identity(root, session),
            'last_board_identity': receipt.get('board_identity'),
            'fred_publication_clock': publication_clock(rows)}


def _lock(path: Path, stale_minutes: float) -> tuple:
    """(acquired, stale_set_aside). A live writer's lock defers; a dead writer's old lock is set aside."""
    from macro_board.cycle_io import process_alive
    path.parent.mkdir(parents=True, exist_ok=True)
    set_aside = None
    if path.exists():
        try:
            pid = int(path.read_text(encoding='utf-8').strip() or 0)
        except (OSError, ValueError):
            pid = 0
        age = (time.time() - path.stat().st_mtime) / 60
        if process_alive(pid) or age < stale_minutes:
            return False, None
        set_aside = path.with_name(path.name + f'.stale.{int(time.time())}')
        path.replace(set_aside)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False, None
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    return True, str(set_aside.name) if set_aside else None


def execute(now: datetime, *, root: Path = ROOT, run=subprocess.run, writers_active=writers_active,
            force: bool = False) -> tuple:
    cfg = load_config(root)
    root = Path(root)
    due = slot_due(now, cfg)
    local = now.astimezone(ZoneInfo(cfg['timezone']))
    if due is None and force:
        due = {'slot_et': 'manual-' + local.strftime('%H:%M'), 'et_date': local.date().isoformat()}
    if due is None:
        return 0, {'status': 'NOT_DUE'}
    receipt_path = root / cfg['receipt_path']
    receipt = _read_receipt(receipt_path)
    if due['slot_et'] in receipt.get('runs', {}).get(due['et_date'], {}):
        return 0, {'status': 'ALREADY_RAN', **due}
    if writers_active(cfg):
        return 3, {'status': 'DEFERRED_WRITER_ACTIVE', **due}
    lock = root / cfg['lock_path']
    acquired, stale = _lock(lock, float(cfg['lock_stale_after_minutes']))
    if not acquired:
        return 3, {'status': 'DEFERRED_LOCKED', **due}
    try:
        session, close_utc = reference_session(now)
        env = _environment(cfg, session, close_utc)
        python = _python(root)
        entry = {**due, 'started_at_utc': now.isoformat(), 'reference_session': session, 'model_calls': False,
                 'budget': 'NONE', 'board_build_kind': cfg['build_kind'], 'stale_lock_set_aside': stale, 'steps': {}}
        entry['identity_before'] = refresh_identity(root, session)
        forbidden = set(cfg['forbidden_scripts'])
        for step in cfg['steps']:
            if step['script'] in forbidden:
                raise ValueError('forbidden step in data refresh: ' + step['script'])
            try:
                code = run([python, '-B', str(root / step['script']), *step['args']], cwd=root, env=env,
                           timeout=int(cfg['step_timeout_seconds'])).returncode
            except (OSError, subprocess.SubprocessError) as exc:
                code = 'ERROR:' + type(exc).__name__
            entry['steps'][step['key']] = {'code': code, 'status': 'OK' if code in step['ok_codes'] else 'FAILED'}
        entry['identity_after'] = refresh_identity(root, session)
        failed_steps = [k for k, v in entry['steps'].items() if v['status'] != 'OK']
        if entry['identity_after'] == receipt.get('board_identity'):
            entry['status'] = 'UNCHANGED'
        else:
            try:
                code = run([python, '-B', '-m', cfg['board']['module'], *cfg['board']['args']], cwd=root, env=env,
                           timeout=int(cfg['step_timeout_seconds'])).returncode
            except (OSError, subprocess.SubprocessError) as exc:
                code = 'ERROR:' + type(exc).__name__
            entry['board'] = {'code': code}
            if code == 0:
                entry['status'] = 'BOARD_REFRESHED'
                receipt['board_identity'] = entry['identity_after']
            else:
                entry['status'] = 'BOARD_FAILED_PREVIOUS_VIEWS_KEPT'
        entry['failed_steps'] = failed_steps
        entry['finished_at_utc'] = datetime.now(timezone.utc).isoformat()
        receipt.setdefault('runs', {}).setdefault(due['et_date'], {})[due['slot_et']] = entry
        receipt['last_run'] = {'et_date': due['et_date'], 'slot_et': due['slot_et'], 'status': entry['status']}
        _write_json(receipt_path, receipt)
        degraded = bool(failed_steps) or entry['status'] == 'BOARD_FAILED_PREVIOUS_VIEWS_KEPT'
        return (2 if degraded else 0), entry
    finally:
        lock.unlink(missing_ok=True)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--execute', action='store_true', help='run the due slot (Windows task)')
    p.add_argument('--force', action='store_true', help='with --execute: run now outside a slot (manual)')
    p.add_argument('--plan-only', action='store_true', help='default: read-only plan')
    args = p.parse_args(argv)
    now = datetime.now(timezone.utc)
    if not args.execute or args.plan_only:
        print(json.dumps(plan(now), indent=1, default=str))
        return 0
    code, entry = execute(now, force=args.force)
    print(json.dumps(entry, indent=1, default=str))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
