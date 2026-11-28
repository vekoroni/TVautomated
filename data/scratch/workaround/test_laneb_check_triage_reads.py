"""check_triage turns the contradiction reads into WARN lines the deep dive must answer (ACK 28 Nov 2026, R-D1; R2 held back).

Business rules:
- Each triage row whose ledger_id has a pinned-price read (R1) firing or partial gets one WARN line with the hypothesis,
  the evidence and what would prove it wrong. The card must answer it.
- R2 (paid-for news) is held back from the WARN lines; R4 (target odds) is shown, never warned.
- A missing reads file is one WARN saying the reads were not built: never read as "nothing fired". Never a FAIL.

Run (PowerShell, repo root):
    venv\\Scripts\\python.exe -m pytest data\\scratch\\workaround\\test_laneb_check_triage_reads.py -q -p no:cacheprovider --basetemp=%TEMP%\\avs_ctr
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_triage  # noqa: E402


def reads_file(folder: Path, session: str, states: dict):
    reads = [{"id": i, "state": s, "hypothesis": f"h {i}.", "disproof": f"d {i}.", "evidence": [{"measure": "volume_shock", "value": 20.6,
              "reference": "own one-year maximum 9.9"}], "missing": []} for i, s in states.items()]
    names = {f"{session}_BILL_CALL": {"ticker": "BILL", "side": "CALL", "ledger_id": f"{session}_BILL_CALL", "reads": reads}}
    (folder / f"contradiction_reads_{session}.json").write_text(json.dumps({"session": session, "names": names}), encoding="utf-8")


def triage(session):
    T = pd.DataFrame([{"ticker": "BILL", "ledger_id": f"{session}_BILL_CALL"}, {"ticker": "AAA", "ledger_id": f"{session}_AAA_CALL"}])
    T["_rank"] = range(len(T))
    return T


def test_a_pinned_read_is_one_warn_line_the_card_must_answer(tmp_path):
    reads_file(tmp_path, "2026-11-27", {"R1_PINNED_PRICE": "PARTIAL", "R2_PAID_FOR_NEWS": "FIRES", "R4_TARGET_ODDS": "SHOWN"})
    warns, notes = [], []
    reads = check_triage.load_reads(tmp_path, "2026-11-27", warns, notes)
    check_triage.check_reads(triage("2026-11-27"), reads, "batch 1", warns, notes)
    assert len(warns) == 1 and warns[0].startswith("BILL CALL reads: R1_PINNED_PRICE PARTIAL") and "must answer" in warns[0]
    assert not any("R2_PAID_FOR_NEWS" in w for w in warns)
    assert any("reads:" in n and "1 of 2" in n for n in notes)


def test_a_missing_reads_file_is_one_warn_never_a_fail_and_never_nothing_fired(tmp_path):
    warns, notes = [], []
    assert check_triage.load_reads(tmp_path, "2026-11-27", warns, notes) is None
    assert len(warns) == 1 and "not built" in warns[0]
