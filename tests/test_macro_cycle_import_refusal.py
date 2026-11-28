"""S1.3 (merged macro design, ACK 27 Nov 2026).

Business rule: importing an older saved cycle is refused, and a refused import leaves the live chain
unchanged: neither the operating-cycle pointer nor the committed publication moves.
"""
import hashlib
import json
from pathlib import Path

import pytest

from macro_board.cycle_io import encoded, publish
from macro_board.cycle_narrative import assemble
from macro_board.cycle_publication import POINTER, bind_cycle, publish_bundle, publish_saved_cycle
from macro_board.operating_cycle import load_policy


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    import socket

    def forbidden(*args, **kwargs):
        raise AssertionError("No network/provider calls")

    monkeypatch.setattr(socket.socket, "connect", forbidden)


def _payload(built_at):
    return {"board_version": "macro-board-v1.0.0", "as_of_session": "2026-11-25", "built_at_utc": built_at,
            "build": {"kind": "OFF_SESSION"}, "conditions": {"current": {"credit": "WIDENING"}}, "external": {},
            "etfs": {"SPY": {"metrics": {"status": "FRESH", "close": 100}}}}


def _saved_cycle(folder: Path, payload):
    data = encoded(payload)
    sha = hashlib.sha256(data).hexdigest()
    manifest = {"board_payload": {"sha256": sha, "bytes": len(data), "capture": "captures/" + sha}}
    narrative = assemble(payload, {}, {}, {}, load_policy(), manifest)
    (folder / "captures").mkdir(parents=True)
    (folder / "captures" / sha).write_bytes(data)
    publish(folder, narrative)
    return narrative


def test_refused_older_import_leaves_the_live_chain_unchanged(tmp_path):
    live = tmp_path / "live"
    newer = _payload("2026-11-27T11:35:33Z")
    newer_narrative = _saved_cycle(tmp_path / "newer", newer)
    publish(live / "operating_cycle", newer_narrative)
    publish_bundle(bind_cycle(newer, newer_narrative), live)
    cycle_pointer = (live / "operating_cycle" / "latest.json").read_bytes()
    publication_pointer = (live / POINTER).read_bytes()

    _saved_cycle(tmp_path / "older", _payload("2026-11-26T11:35:33Z"))
    with pytest.raises(ValueError, match="Older cycle"):
        publish_saved_cycle(tmp_path / "older", live)

    assert (live / "operating_cycle" / "latest.json").read_bytes() == cycle_pointer
    assert (live / POINTER).read_bytes() == publication_pointer


def test_a_newer_import_still_moves_both_pointers(tmp_path):
    live = tmp_path / "live"
    older = _payload("2026-11-26T11:35:33Z")
    older_narrative = _saved_cycle(tmp_path / "older", older)
    publish(live / "operating_cycle", older_narrative)
    publish_bundle(bind_cycle(older, older_narrative), live)

    newer_narrative = _saved_cycle(tmp_path / "newer", _payload("2026-11-27T11:35:33Z"))
    result = publish_saved_cycle(tmp_path / "newer", live)
    assert result["status"].startswith("COMMITTED")
    pointer = json.loads((live / "operating_cycle" / "latest.json").read_bytes())
    assert pointer["narrative_id"] == newer_narrative["narrative_id"]
