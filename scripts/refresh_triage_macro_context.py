"""Run-MacroInputs.ps1 step after the board (AVS-MACRO-TRIAGE-001 T3, ACK 20 Nov 2026): refresh the board macro
context for the hand-off of the board's next session, or say it was skipped when that hand-off does not exist yet.

Exit 0 = written or skipped; exit 2 = not written (the reason is printed; the board and the macro run are unaffected).
Same as: python -m macro_board.triage_context --next-session
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from macro_board import triage_context  # noqa: E402



def _live_macro() -> None:
    """ACK 25 Nov 2026: every name in play points to the latest macro. After the context: the live macro file, the
    prefills' macro columns and the ticket-ready list. A failure here is printed and never fails the macro run."""
    import json
    work = Path(__file__).resolve().parents[1] / "data" / "scratch" / "workaround"
    sys.path.insert(0, str(work))
    try:
        import os
        os.chdir(Path(__file__).resolve().parents[1])          # the Lane B scripts read their files relative to the repo root
        import macro_live
        if macro_live.main([]) != 0:
            return
        session = json.loads(triage_context.DEFAULT_INTEL.read_text(encoding="utf-8"))["meta"].get("next_session")
        if (work / "handoff" / f"lab_{session}" / "handoff.csv").is_file():
            import triage_from_lab
            triage_from_lab.main(["--restamp-macro", "--session", str(session), "--folder", str(work / "handoff" / f"lab_{session}")])
        import ticket_ready
        ticket_ready.main(["--no-context"])
    except Exception as error:  # noqa: BLE001
        print(f"[macro live] not refreshed: {type(error).__name__}: {error}")


if __name__ == "__main__":
    code = triage_context.main(["--next-session", *sys.argv[1:]])
    if not sys.argv[1:]:                                       # a plain run only: an --intelligence replay must not touch live files
        _live_macro()
    raise SystemExit(code)
