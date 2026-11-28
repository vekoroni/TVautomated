"""S1.7 (merged macro design, ACK 27 Nov 2026).

Business rule: a GPT research feed that did not arrive is shown as MISSING for that feed; it never
blocks the measured board. A feed that is bound but fails its hashes still stops publication, because
that is an integrity failure, not an absence.
"""
import hashlib
import json

import pytest

from macro_board.cycle_publication import feed_chain


def _capture(root, data: bytes) -> dict:
    sha = hashlib.sha256(data).hexdigest()
    folder = root / "operating_cycle" / "captures"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / sha).write_bytes(data)
    return {"sha256": sha, "bytes": len(data), "capture": "captures/" + sha}


def _world(tmp_path, feeds=("usmi", "news")):
    keys = {"usmi": "us_money_index", "news": "enrichment", "events": "event_payload"}
    inputs, manifest = {}, {}
    (tmp_path / "accepted_feed_evidence").mkdir()
    for feed in feeds:
        raw = json.dumps({"feed": feed}).encode()
        raw_sha = hashlib.sha256(raw).hexdigest()
        (tmp_path / "accepted_feed_evidence" / (raw_sha + ".json")).write_bytes(raw)
        entry = _capture(tmp_path, raw)
        inputs[keys[feed]] = entry
        manifest[feed] = {"sha256": entry["sha256"], "accepted_raw_sha256": raw_sha, "accepted_revision": 1}
    packet = json.dumps({"extras": {"research_source_manifest": manifest}}).encode()
    inputs["macro_packet"] = _capture(tmp_path, packet)
    return {"input_manifest": inputs}


def test_a_feed_that_did_not_arrive_is_missing_and_does_not_block(tmp_path):
    chain, originals = feed_chain(_world(tmp_path), tmp_path)
    assert chain["feeds"]["events"]["status"] == "MISSING"
    assert chain["feeds"]["usmi"]["status"] == "VERIFIED" and chain["feeds"]["news"]["status"] == "VERIFIED"
    assert chain["status"] == "VERIFIED_AVAILABLE_FEEDS_SOME_MISSING"
    assert len(originals) == 2


def test_all_three_feeds_present_keeps_the_existing_status(tmp_path):
    chain, _ = feed_chain(_world(tmp_path, feeds=("usmi", "news", "events")), tmp_path)
    assert chain["status"] == "VERIFIED_ALL_THREE_FEEDS"


def test_a_bound_feed_with_a_hash_mismatch_still_stops_publication(tmp_path):
    narrative = _world(tmp_path)
    captured = tmp_path / "operating_cycle" / "captures" / narrative["input_manifest"]["us_money_index"]["sha256"]
    captured.write_bytes(b"tampered")
    with pytest.raises(ValueError):
        feed_chain(narrative, tmp_path)


def test_a_half_bound_feed_is_an_integrity_failure_not_an_absence(tmp_path):
    narrative = _world(tmp_path)
    narrative["input_manifest"].pop("enrichment")  # manifest says news was consumed, capture is gone
    with pytest.raises(ValueError, match="Incomplete"):
        feed_chain(narrative, tmp_path)
