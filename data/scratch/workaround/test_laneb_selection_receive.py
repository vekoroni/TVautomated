"""Receiving ACK's manual selection basket from the Intelligence Lab (ACK 22 Nov 2026).

Contract: Enhancements\\LAB_MANUAL_SELECTION_CODEX_REVIEW_20261122.md (Codex, Option A: the Lab's local API). The Lab owns the
basket; Lane B reads it and owns its receiving files. Neither side writes into the other's store.

Business rules:
- One coherent basket version is read: the listing gives version N, the export is read at N. A 409 means the basket changed:
  read again. A listing from one version is never combined with an export from another.
- A failed, malformed or unavailable read is a receiving failure. It is never an empty basket.
- The exact JSON is archived, with its checksum, before anything is built from it. All five evidence families are kept.
- A pick is matched to the session's hand-off on run, revision and row key, and its contract and side must agree. Never by ticker.
    CURRENT          the exact row is on the hand-off: the hand-off row is used.
    STALE            from another run or revision: the frozen pick is kept and labelled. A current row for the same ticker
                     is shown beside it for comparison and is never substituted.
    NOT_ON_HANDOFF   the same publication, but the hand-off left the row out: research only, from the frozen card.
- Several picks for one ticker are all kept, each under its own selection id.
- The order is the order ACK saved them in. Nothing is re-ranked.
- A selection is research intent. It grants no permission and changes no verdict.
- Removals are found only by comparing two complete archived versions, and are kept and marked.
- No output is overwritten. The normal batches and their check are untouched.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_selection_receive.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_sr
Isolated: a fake Lab in memory and temporary files only. No network, no Lab, no provider.
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import selection_receive as sr  # noqa: E402

SESSION, RUN, REV = "2026-11-23", "20261121_222919", "925c8bc5ae9a41e99eeacb3b4c79d8b8"
API = "http://127.0.0.1:5002"


def entry(sel_id, ticker, side="CALL", contract=None, *, run=RUN, rev=REV, row_key=None, note="", saved_at="2026-11-22T12:00:00+00:00", rank=10):
    contract = contract or f"{ticker}270115{'C' if side == 'CALL' else 'P'}00100000"
    fields = {"ticker": ticker, "direction": side, "contract_symbol": contract, "lab_rank": rank, "lab_verdict": "MANUAL_REVIEW",
              "signal_price": 100.0, "thesis_trigger_level": 101.0, "invalidation_price": 96.0, "anticipated_level": 112.0,
              "anticipated_level_q50": 106.0, "contract_bid": 2.0, "contract_ask": 2.2, "contract_iv": 0.4, "sector_etf": "XLK"}
    families = {name: {"fields": {f"{name}_marker": 1}} for name in ("structure", "option_risk", "context", "morning", "audit")}
    snapshot = {"run_id": run, "revision": rev, "row_key": row_key or f"key-{ticker}-{side}", "card": {"fields": fields},
                "evidence": families, "publication": {"revision": rev}, "selection_role": "MANUALLY_SELECTED_RESEARCH_ONLY",
                "execution_authority": "NONE"}
    return {"id": sel_id, "saved_at": saved_at, "note": note, "snapshot_sha256": "sha-" + sel_id, "snapshot": snapshot}


def bundle(version, *entries):
    return {"schema": "lab_manual_selection_v1", "version": version, "exported_at_utc": "2026-11-22T13:00:00+00:00",
            "authority": "RESEARCH_ONLY_NO_VERDICT_OVERRIDE", "entries": list(entries)}


class FakeLab:
    """Answers the two Lab routes from a list of basket states; each read of the listing moves to the next state."""
    def __init__(self, *states, export_status=None):
        self.states, self.calls, self.export_status = list(states), [], list(export_status or [])

    def get(self, url):
        self.calls.append(url)
        state = self.states[0]
        if url.endswith("/api/manual-selections"):
            listing = {"schema": state["schema"], "version": state["version"], "authority": "RESEARCH_ONLY",
                       "entries": [{"id": e["id"], "run_id": e["snapshot"]["run_id"], "revision": e["snapshot"]["revision"],
                                    "row_key": e["snapshot"].get("row_key")} for e in state["entries"]]}
            return 200, json.dumps(listing).encode()
        if self.export_status:
            status = self.export_status.pop(0)
            if status != 200:
                if len(self.states) > 1:
                    self.states.pop(0)                       # the basket moved on while we were reading
                return status, b'{"error":"Basket changed"}'
        return 200, json.dumps(state).encode()


def handoff_rows(*rows):
    out = []
    for ticker, side, contract, row_key in rows:
        out.append({"ticker": ticker, "direction": side, "contract_symbol": contract, "lb_row_key": row_key, "lb_ledger_id": f"{SESSION}_{ticker}_{side}",
                    "lb_batch": "1", "lb_order": "1", "lab_rank": "10", "lab_verdict": "MANUAL_REVIEW", "signal_price": "100.0",
                    "thesis_trigger_level": "101.0", "invalidation_price": "96.0", "anticipated_level": "112.0", "sector_etf": "XLK"})
    return out


RECEIPT = {"run_id": RUN, "lab_revision": REV, "session": SESSION}


# ---------------------------------------------------------------- reading one coherent version
def test_the_listing_and_the_export_are_read_at_the_same_version():
    lab = FakeLab(bundle(3, entry("s1", "AAA")))
    got, raw, url = sr.fetch(API, get=lab.get)
    assert got["version"] == 3 and [e["id"] for e in got["entries"]] == ["s1"]
    assert url.endswith("/api/manual-selections/export?version=3&format=json") and json.loads(raw) == got


def test_a_basket_that_changed_mid_read_is_read_again_never_mixed():
    lab = FakeLab(bundle(3, entry("s1", "AAA")), bundle(4, entry("s1", "AAA"), entry("s2", "BBB")), export_status=[409, 200])
    got, _, url = sr.fetch(API, get=lab.get)
    assert got["version"] == 4 and "version=4" in url and len(got["entries"]) == 2


def test_a_failed_or_malformed_read_is_a_failure_never_an_empty_basket():
    def down(url):
        raise OSError("connection refused")
    for getter in (down, lambda url: (503, b'{"error":"storage"}'), lambda url: (200, b"not json"),
                   lambda url: (200, json.dumps({"schema": "something_else", "version": 1, "entries": []}).encode())):
        with pytest.raises(sr.ReceivingError):
            sr.fetch(API, get=getter)
    broken = bundle(2, entry("s1", "AAA"))
    del broken["entries"][0]["snapshot"]["row_key"]
    with pytest.raises(sr.ReceivingError):
        sr.fetch(API, get=FakeLab(broken).get)


def test_an_empty_basket_is_a_valid_read_and_says_it_is_empty():
    got, _, _ = sr.fetch(API, get=FakeLab({"schema": "lab_manual_selection_v1", "version": 0, "authority": "RESEARCH_ONLY", "entries": []}).get)
    assert got["version"] == 0 and got["entries"] == []


# ---------------------------------------------------------------- the archive comes first
def test_the_exact_json_is_archived_with_its_checksum_before_anything_is_built(tmp_path):
    raw = json.dumps(bundle(3, entry("s1", "AAA", note="post-earnings base"))).encode()
    receipt = sr.archive(raw, json.loads(raw), tmp_path, "http://x/export?version=3&format=json")
    saved = Path(receipt["archive_file"])
    assert saved.name == "manual_selection_v3.json" and saved.read_bytes() == raw
    assert receipt["sha256"] == hashlib.sha256(raw).hexdigest() and receipt["basket_version"] == 3 and receipt["entries"] == 1
    assert receipt["source_url"].startswith("http://x/") and receipt["received_at_utc"]
    assert "audit" in json.loads(saved.read_text(encoding="utf-8"))["entries"][0]["snapshot"]["evidence"]      # all five families kept
    assert json.loads(Path(receipt["receipt_file"]).read_text(encoding="utf-8"))["sha256"] == receipt["sha256"]


def test_an_archive_is_never_written_over(tmp_path):
    first = json.dumps(bundle(3, entry("s1", "AAA"))).encode()
    other = json.dumps(bundle(3, entry("s1", "AAA", note="changed"))).encode()
    a = sr.archive(first, json.loads(first), tmp_path, "u")
    again = sr.archive(first, json.loads(first), tmp_path, "u")
    b = sr.archive(other, json.loads(other), tmp_path, "u")
    assert again["archive_file"] == a["archive_file"] and Path(a["archive_file"]).read_bytes() == first
    assert b["archive_file"] != a["archive_file"] and Path(b["archive_file"]).read_bytes() == other


# ---------------------------------------------------------------- matching: exact, never by ticker
def test_a_pick_on_the_hand_off_is_current_and_uses_the_hand_off_row():
    picks = sr.classify(bundle(3, entry("s1", "AAA", row_key="k1", note="base breakout")), handoff_rows(("AAA", "CALL", "AAA270115C00100000", "k1")), RECEIPT)
    assert picks[0]["state"] == "CURRENT" and picks[0]["row_basis"] == "HANDOFF_ROW" and picks[0]["row"]["lb_ledger_id"] == f"{SESSION}_AAA_CALL"
    assert picks[0]["note"] == "base breakout" and picks[0]["authority"] == "RESEARCH_ONLY"


def test_a_pick_from_another_run_is_stale_and_is_never_replaced_by_the_current_row_for_that_ticker():
    old = entry("s1", "AAA", "PUT", run="20261119_234734", rev="0" * 32, row_key="old-key")
    picks = sr.classify(bundle(3, old), handoff_rows(("AAA", "CALL", "AAA270115C00100000", "k1")), RECEIPT)
    pick = picks[0]
    assert pick["state"] == "STALE" and pick["row_basis"] == "FROZEN_SNAPSHOT"
    assert pick["side"] == "PUT" and pick["row"]["direction"] == "PUT" and pick["row"]["contract_symbol"].endswith("P00100000")   # the selected thesis stays
    assert "CALL" in pick["counterpart"] and "not substituted" in pick["counterpart"]


def test_a_pick_the_hand_off_left_out_is_research_only_from_the_frozen_card():
    picks = sr.classify(bundle(3, entry("s1", "ZZZ", row_key="not-there")), handoff_rows(("AAA", "CALL", "AAA270115C00100000", "k1")), RECEIPT)
    assert picks[0]["state"] == "NOT_ON_HANDOFF" and picks[0]["row_basis"] == "FROZEN_SNAPSHOT"
    assert "MANUAL_REVIEW" in picks[0]["reason"] and "research only" in picks[0]["reason"]


def test_a_matching_row_whose_contract_or_side_disagrees_is_an_integrity_issue_not_a_match():
    picks = sr.classify(bundle(3, entry("s1", "AAA", row_key="k1", contract="AAA270115C00105000")),
                        handoff_rows(("AAA", "CALL", "AAA270115C00100000", "k1")), RECEIPT)
    assert picks[0]["state"] == "INTEGRITY_MISMATCH" and picks[0]["row_basis"] == "FROZEN_SNAPSHOT" and "contract" in picks[0]["reason"]


def test_several_picks_for_one_ticker_are_all_kept_in_the_saved_order():
    b = bundle(5, entry("s9", "AAA", "CALL", row_key="k1"), entry("s2", "BBB", "PUT", row_key="kb"),
               entry("s5", "AAA", "CALL", contract="AAA270219C00110000", row_key="k1-other"), entry("s7", "AAA", "PUT", row_key="k1-put"))
    picks = sr.classify(b, handoff_rows(("AAA", "CALL", "AAA270115C00100000", "k1"), ("BBB", "PUT", "BBB270115P00100000", "kb")), RECEIPT)
    assert [p["selection_id"] for p in picks] == ["s9", "s2", "s5", "s7"] and [p["seq"] for p in picks] == [1, 2, 3, 4]
    assert len({p["selection_id"] for p in picks}) == 4 and [p["ticker"] for p in picks].count("AAA") == 3


# ---------------------------------------------------------------- the selection's own files
def write_handoff(folder: Path, *rows):
    folder.mkdir(parents=True, exist_ok=True)
    data = handoff_rows(*rows)
    with (folder / "handoff.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(data[0]))
        writer.writeheader()
        writer.writerows(data)
    (folder / "receipt.json").write_text(json.dumps(RECEIPT), encoding="utf-8")


def read(path):
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def test_the_selection_becomes_its_own_triage_prefill_beside_the_batches(tmp_path):
    folder = tmp_path / "handoff" / f"lab_{SESSION}"
    write_handoff(folder, ("AAA", "CALL", "AAA270115C00100000", "k1"))
    b = bundle(3, entry("s1", "AAA", row_key="k1", note="base breakout"), entry("s2", "AAA", "PUT", row_key="old", run="20261119_234734", rev="0" * 32))
    out = sr.build(json.dumps(b).encode(), b, folder, SESSION, "u", packs_folder=None, handoff_root=tmp_path / "handoff")

    rows = read(out["prefill_file"])
    assert Path(out["prefill_file"]).name == f"selection_v3_{REV[:8]}_triage_prefill_{SESSION}.csv"
    assert [r["ticker"] for r in rows] == ["AAA", "AAA"] and [r["selection_id"] for r in rows] == ["s1", "s2"]
    assert [r["selection_state"] for r in rows] == ["CURRENT", "STALE"] and rows[0]["selection_note"] == "base breakout"
    assert rows[1]["side"] == "PUT" and rows[1]["selection_row_basis"] == "FROZEN_SNAPSHOT" and rows[0]["selection_authority"] == "RESEARCH_ONLY"
    assert rows[0]["deep_mine_rank"] == "1" and rows[1]["deep_mine_rank"] == "2" and rows[0]["lab_rank"] == "10"       # saved order; Lab rank kept apart
    assert rows[0]["decision"] == "" and list(rows[0])[:84] == sr.triage_from_lab.TRIAGE_COLUMNS
    assert not list(folder.glob("batch*")) and (folder / "handoff.csv").exists()                                    # the batches are untouched

    manifest = read(out["manifest_file"])
    assert [(r["selection_id"], r["state"]) for r in manifest] == [("s1", "CURRENT"), ("s2", "STALE")]
    assert Path(out["pack_tickers_file"]).read_text(encoding="utf-8").split() == ["AAA"]                             # one pack per ticker
    assert "packs -Tickers AAA" in out["pack_command"]


def test_removals_are_found_against_the_previous_complete_version_and_are_kept_and_marked(tmp_path):
    folder = tmp_path / "handoff" / f"lab_{SESSION}"
    write_handoff(folder, ("AAA", "CALL", "AAA270115C00100000", "k1"))
    v3 = bundle(3, entry("s1", "AAA", row_key="k1"), entry("s2", "BBB", row_key="kb", note="first note"))
    v4 = bundle(4, entry("s2", "BBB", row_key="kb", note="second note"), entry("s3", "CCC", row_key="kc"))
    sr.build(json.dumps(v3).encode(), v3, folder, SESSION, "u", packs_folder=None, handoff_root=tmp_path / "handoff")
    out = sr.build(json.dumps(v4).encode(), v4, folder, SESSION, "u", packs_folder=None, handoff_root=tmp_path / "handoff")

    manifest = {r["selection_id"]: r for r in read(out["manifest_file"])}
    assert manifest["s1"]["state"] == "REMOVED_FROM_BASKET" and manifest["s1"]["ticker"] == "AAA" and "v3" in manifest["s1"]["reason"]
    assert manifest["s3"]["change"] == "ADDED" and manifest["s2"]["change"] == "NOTE_CHANGED"
    assert [r["selection_id"] for r in read(out["prefill_file"])] == ["s2", "s3"]                # removed picks leave the new active build
    assert (folder / "selection" / f"selection_v3_{REV[:8]}_triage_prefill_{SESSION}.csv").exists()   # the earlier build is still there


def test_no_selection_output_is_written_over(tmp_path):
    folder = tmp_path / "handoff" / f"lab_{SESSION}"
    write_handoff(folder, ("AAA", "CALL", "AAA270115C00100000", "k1"))
    b = bundle(3, entry("s1", "AAA", row_key="k1"))
    first = sr.build(json.dumps(b).encode(), b, folder, SESSION, "u", packs_folder=None, handoff_root=tmp_path / "handoff")
    Path(first["prefill_file"]).write_text("completed by the triage chat", encoding="utf-8")
    second = sr.build(json.dumps(b).encode(), b, folder, SESSION, "u", packs_folder=None, handoff_root=tmp_path / "handoff")
    assert Path(first["prefill_file"]).read_text(encoding="utf-8") == "completed by the triage chat"
    assert second["prefill_file"] != first["prefill_file"] and Path(second["prefill_file"]).exists()


def test_an_empty_basket_builds_nothing_and_says_so(tmp_path):
    folder = tmp_path / "handoff" / f"lab_{SESSION}"
    write_handoff(folder, ("AAA", "CALL", "AAA270115C00100000", "k1"))
    b = {"schema": "lab_manual_selection_v1", "version": 0, "authority": "RESEARCH_ONLY", "entries": []}
    out = sr.build(json.dumps(b).encode(), b, folder, SESSION, "u", packs_folder=None, handoff_root=tmp_path / "handoff")
    assert out["state"] == "EMPTY_BASKET" and out["prefill_file"] is None and Path(out["receipt"]["archive_file"]).exists()


# ---------------------------------------------------------------- the selection triage is checked on its own terms
def test_the_selection_triage_is_checked_by_selection_id_not_by_lab_batch(tmp_path):
    folder = tmp_path / "handoff" / f"lab_{SESSION}"
    write_handoff(folder, ("AAA", "CALL", "AAA270115C00100000", "k1"))
    b = bundle(3, entry("s1", "AAA", row_key="k1"), entry("s2", "AAA", "PUT", row_key="k2"))
    out = sr.build(json.dumps(b).encode(), b, folder, SESSION, "u", packs_folder=None, handoff_root=tmp_path / "handoff")
    rows = read(out["prefill_file"])

    def triage(change):
        done = [dict(r) for r in rows]
        change(done)
        path = tmp_path / f"t{len(list(tmp_path.glob('t*.csv')))}.csv"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(done)
        return sr.check_selection_triage(path, out["manifest_file"])

    assert triage(lambda d: None)["fails"] == []                                             # two rows for AAA are fine
    assert any("missing" in f for f in triage(lambda d: d.pop())["fails"])
    assert any("twice" in f for f in triage(lambda d: d.__setitem__(1, dict(d[0])))["fails"])
    assert any("decision" in w for w in triage(lambda d: d[0].__setitem__("decision", "TRADE"))["warns"])
    assert any("side" in f for f in triage(lambda d: d[0].__setitem__("side", "PUT"))["fails"])   # the selected side is not changed silently


def test_the_selection_prefill_carries_the_evening_assessment_frozen_with_the_pick(tmp_path):
    folder = tmp_path / "handoff" / f"lab_{SESSION}"
    write_handoff(folder, ("AAA", "CALL", "AAA270115C00100000", "k1"))
    stale = entry("s1", "AAA", "PUT", run="20261119_234734", rev="0" * 32, row_key="old")
    body = {"version": "evening_opportunity_assessment_v1", "run_id": "20261119_234734", "route": "HUMAN_REVIEW_LONGER_HORIZON",
            "contract_symbol": stale["snapshot"]["card"]["fields"]["contract_symbol"], "contract_state": "UNSUITABLE", "reference_session": "2026-11-19",
            "planned_trading_hold_sessions": 54.0, "scenarios": []}
    stale["snapshot"]["card"]["fields"].update({"thesis_id": "AAA:PUT:2026-11-19:OLM2", "evening_assessment_version": "evening_opportunity_assessment_v1",
                                                "evening_assessment_route": "HUMAN_REVIEW_LONGER_HORIZON", "evening_assessment_json": json.dumps(body)})
    b = bundle(3, stale)
    out = sr.build(json.dumps(b).encode(), b, folder, SESSION, "u", packs_folder=None, handoff_root=tmp_path / "handoff")
    row = read(out["prefill_file"])[0]
    assert row["selection_state"] == "STALE" and row["ea_state"] == "PUBLISHED"
    assert row["evening_assessment_route"] == "HUMAN_REVIEW_LONGER_HORIZON" and row["ea_run_id"] == "20261119_234734"      # the frozen assessment, not today's
    assert row["thesis_id"] == "AAA:PUT:2026-11-19:OLM2" and row["ea_reference_session"] == "2026-11-19"
