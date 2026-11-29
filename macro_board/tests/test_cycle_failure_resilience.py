"""S1.1 (merged macro design, ACK Q2 27 Nov 2026).

Business rule: an advisory operating-cycle failure never stops the board or the triage feed. The
failure is visible on the board and to the runner (exit 2); the last committed board/Lab publication
pair is kept unchanged, and no unbound narrative is published.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from macro_board import build_board


def _payload():
    return {"as_of_session": "2026-11-25", "built_at_utc": "2026-11-26T11:35:33Z", "etfs": {}, "settings": {}}


def _failing_adapter(*_, **__):
    raise ValueError("Changed authored call content")


def test_cycle_failure_does_not_raise_and_writes_a_board_showing_the_failure(tmp_path):
    target = tmp_path / "etf_macro_board.html"
    payload = _payload()
    status = build_board.publish_operating_cycle(payload, output_dir=tmp_path, target=target,
                                                 adapter=_failing_adapter)
    assert status["status"] == "FAILED"
    html = target.read_text(encoding="utf-8")
    assert "MACRO_CYCLE_FAILURE" in html and "Changed authored call content" in html
    failure = json.loads((tmp_path / "operating_cycle" / "last_failure.json").read_text(encoding="utf-8"))
    assert failure["status"] == "FAILED" and failure["authority"] == "ADVISORY_ONLY"


def test_cycle_failure_keeps_the_last_committed_publication_pair(tmp_path):
    pointer = tmp_path / "macro_publication_latest.json"
    pointer.write_text(json.dumps({"publication_id": "a" * 64, "manifest_sha256": "b" * 64}), encoding="utf-8")
    before = pointer.read_bytes()
    payload = _payload()
    status = build_board.publish_operating_cycle(payload, output_dir=tmp_path, target=tmp_path / "board.html",
                                                 adapter=_failing_adapter)
    assert pointer.read_bytes() == before
    assert status["last_committed_publication_id"] == "a" * 64
    assert payload["macro_operating_cycle"]["last_committed_publication_id"] == "a" * 64


def test_failure_banner_is_advisory_and_never_a_narrative(tmp_path):
    payload = _payload()
    build_board.publish_operating_cycle(payload, output_dir=tmp_path, target=tmp_path / "b.html",
                                        adapter=_failing_adapter)
    block = payload["macro_operating_cycle"]
    assert block["kind"] == "MACRO_CYCLE_FAILURE" and block["authority"] == "ADVISORY_ONLY"
    assert "narrative" not in block


def test_runner_sees_a_degraded_exit_when_the_cycle_failed(monkeypatch, tmp_path):
    target = tmp_path / "board.html"
    target.write_text("x", encoding="utf-8")

    def fake_build(*_, **__):
        build_board.LAST_CYCLE_STATUS = "FAILED"
        return target

    monkeypatch.setattr(build_board, "build", fake_build)
    assert build_board.main([]) == 2


def test_runner_exit_is_zero_when_the_cycle_published(monkeypatch, tmp_path):
    target = tmp_path / "board.html"
    target.write_text("x", encoding="utf-8")

    def fake_build(*_, **__):
        build_board.LAST_CYCLE_STATUS = "PUBLISHED"
        return target

    monkeypatch.setattr(build_board, "build", fake_build)
    assert build_board.main([]) == 0
