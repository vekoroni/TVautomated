"""S1.8 (merged macro design, ACK 27 Nov 2026).

Business rule: a lock left by a writer that is no longer running, and is older than the configured
age, does not block later builds; it is set aside with an audit copy. A lock held by a live writer, or a
recent lock, still blocks (WriterBusy).
"""
import os
import subprocess
import sys
import time

import pytest

from macro_board import cycle_io
from macro_board.cycle_io import WriterBusy, writer
from macro_board.operating_cycle import load_policy


def _dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def _lock(folder, pid, age_minutes):
    folder.mkdir(parents=True, exist_ok=True)
    lock = folder / ".writer.lock"
    lock.write_text(str(pid), encoding="utf-8")
    old = time.time() - age_minutes * 60
    os.utime(lock, (old, old))
    return lock


def test_shipped_stale_age_is_configured():
    assert load_policy()["writer_lock_stale_after_minutes"] == 30


def test_a_dead_writers_old_lock_does_not_block(tmp_path):
    _lock(tmp_path, _dead_pid(), age_minutes=45)
    with writer(tmp_path, stale_after_minutes=30):
        pass
    assert not (tmp_path / ".writer.lock").exists()
    assert list(tmp_path.glob(".writer.lock.stale.*")), "an audit copy of the set-aside lock is kept"


def test_a_live_writers_lock_still_blocks(tmp_path):
    _lock(tmp_path, os.getpid(), age_minutes=45)
    with pytest.raises(WriterBusy):
        with writer(tmp_path, stale_after_minutes=30):
            pass


def test_a_recent_lock_still_blocks_even_if_its_writer_is_gone(tmp_path):
    _lock(tmp_path, _dead_pid(), age_minutes=5)
    with pytest.raises(WriterBusy):
        with writer(tmp_path, stale_after_minutes=30):
            pass


def test_liveness_check_never_signals_the_process(monkeypatch):
    monkeypatch.setattr(os, "kill", lambda *a, **k: (_ for _ in ()).throw(AssertionError("os.kill must not be used")))
    assert cycle_io.process_alive(os.getpid()) is True
