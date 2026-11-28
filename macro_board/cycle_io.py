"""One bounded writer, immutable records and content-addressed evidence (no retention deletion)."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import uuid


class WriterBusy(RuntimeError):
    pass


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def process_alive(pid):
    """True when ``pid`` is a running process. Never signals it: on Windows ``os.kill(pid, 0)`` terminates."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # access denied: the process exists
        try:
            code = wintypes.DWORD()
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _stale_after_minutes():
    """Configured age after which a dead writer's lock may be set aside (S1.8, ACK 27 Nov 2026). None = never."""
    try:
        policy = json.loads((Path(__file__).resolve().parents[1] / 'config/macro_operating_cycle_v1.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    value = policy.get('writer_lock_stale_after_minutes')
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def _set_aside_if_stale(lock, stale_after_minutes):
    if stale_after_minutes is None or not lock.exists():
        return False
    import time
    try:
        content = lock.read_bytes()
        age_minutes = (time.time() - lock.stat().st_mtime) / 60
        pid = int(content.decode('ascii', 'replace').strip() or 0)
    except (OSError, ValueError):
        return False
    if age_minutes < stale_after_minutes or process_alive(pid):
        return False
    audit = lock.with_name(f'.writer.lock.stale.{int(time.time())}.{uuid.uuid4().hex[:8]}')
    audit.write_bytes(content)
    try:
        lock.unlink()
    except FileNotFoundError:
        pass
    return True


@contextmanager
def writer(folder, stale_after_minutes=...):
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    lock = folder / '.writer.lock'
    if stale_after_minutes is ...:
        stale_after_minutes = _stale_after_minutes()
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        if not _set_aside_if_stale(lock, stale_after_minutes):
            raise WriterBusy(f'MACRO_CYCLE_WRITER_BUSY: {lock}') from None
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise WriterBusy(f'MACRO_CYCLE_WRITER_BUSY: {lock}') from None
    try:
        os.write(fd, str(os.getpid()).encode()); os.close(fd)
        yield
    finally:
        lock.unlink()


def atomic(path, data):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with tmp.open('xb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists(): tmp.unlink()


def immutable(path, data):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data: raise ValueError(f'Immutable artifact collision: {path}')
        return
    # Caller owns the enclosing writer lock; no dated file is replaced.
    with path.open('xb') as stream:
        stream.write(data); stream.flush(); os.fsync(stream.fileno())


def capture(folder, name, data):
    sha = hashlib.sha256(data).hexdigest()
    path = Path(folder) / 'captures' / sha
    immutable(path, data)
    return {'name': name, 'sha256': sha, 'bytes': len(data), 'capture': str(Path('captures') / sha)}


def publish(folder, narrative):
    from .cycle_narrative import validate, render
    validate(narrative)
    folder = Path(folder)
    nid = narrative['narrative_id']
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', nid): raise ValueError('Unsafe narrative ID')
    path = folder / 'narratives' / (nid + '.json')
    md = path.with_suffix('.md')
    data, view = encoded(narrative), render(narrative).encode('utf-8')
    with writer(folder):
        immutable(path, data); immutable(md, view)
        atomic(folder / 'latest.json', encoded({'narrative_id': nid, 'json': str(path), 'markdown': str(md),
            'sha256': hashlib.sha256(data).hexdigest(), 'markdown_sha256': hashlib.sha256(view).hexdigest(),
            'authority': 'ADVISORY_ONLY', 'status': narrative['status']}))
    return path


def read_records(path):
    path = Path(path)
    if not path.exists(): return []
    data = path.read_bytes()
    if data and not data.endswith(b'\n'): raise ValueError(f'Incomplete append-only journal: {path}')
    rows = [json.loads(line) for line in data.splitlines()]
    if len({r['record_id'] for r in rows}) != len(rows): raise ValueError('Duplicate journal identities')
    return rows


def append_records(path, records, ignore_on_conflict=()):
    """Append new identities only. ``ignore_on_conflict`` names fields (such as the assessment clock) that may
    differ for the same identity without being a conflict; the first stored row is kept (S1.5, ACK 27 Nov 2026)."""
    path = Path(path)
    strip = lambda r: {k: v for k, v in r.items() if k not in ignore_on_conflict}  # noqa: E731
    with writer(path.parent):
        seen = {r['record_id']: r for r in read_records(path)}
        new = []
        for row in records:
            rid = row['record_id']
            if rid in seen:
                if strip(seen[rid]) != strip(row): raise ValueError(f'Conflicting append-only identity: {rid}')
            else:
                new.append(row); seen[rid] = row
        if new:
            with path.open('ab') as stream:
                stream.write(b''.join(encoded(r) + b'\n' for r in new)); stream.flush(); os.fsync(stream.fileno())
        return len(new)
