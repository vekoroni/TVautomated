"""Run-MacroInputs.ps1 step after the board (AVS-MACRO-TRIAGE-001 T3, ACK 20 Nov 2026): refresh the board macro
context for the hand-off of the board's next session, or say it was skipped when that hand-off does not exist yet.

Exit 0 = written or skipped; exit 2 = not written (the reason is printed; the board and the macro run are unaffected).
Same as: python -m macro_board.triage_context --next-session

WP02 (ACK 1 Dec 2026, decision 5 (a)): the macro inputs run from the release checkout since 29 Nov, and this step used to
write the Lane B files into that checkout (0 rows, no hand-offs there) while the live repo's macro_live went stale. The
live Lane B folder now comes from config/lane_b_paths_v1.json; a folder that cannot be used is reported, never written
into. After macro_live, today_context.json is refreshed too, so its board build time follows every build.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from macro_board import triage_context  # noqa: E402


def _lane_b_root() -> tuple[Path | None, str]:
    """The live Lane B folder from config/lane_b_paths_v1.json, else this checkout's own; None with the reason when it has
    no handoff folder (the same rule as data/scratch/workaround/lane_b_paths.py)."""
    config = ROOT / "config" / "lane_b_paths_v1.json"
    configured = None
    if config.is_file():
        try:
            configured = json.loads(config.read_text(encoding="utf-8-sig")).get("workaround_root")
        except ValueError as error:
            return None, f"{config} unreadable: {error}"
    root = Path(configured) if configured else ROOT / "data" / "scratch" / "workaround"
    if not (root / "handoff").is_dir():
        return None, f"Lane B folder {root} has no handoff folder" + ("" if configured else f"; set workaround_root in {config}")
    return root, ""


def _live_macro(work: Path) -> None:
    """ACK 25 Nov 2026: every name in play points to the latest macro. After the context: the live macro file, the
    prefills' macro columns, the ticket-ready list and today_context. A failure here is printed and never fails the macro run."""
    sys.path.insert(0, str(work))
    try:
        import os
        os.chdir(work.parents[2])                               # the Lane B scripts read their files relative to the live repo root
        import macro_live
        if macro_live.main([]) != 0:
            return
        session = json.loads(triage_context.DEFAULT_INTEL.read_text(encoding="utf-8"))["meta"].get("next_session")
        if (work / "handoff" / f"lab_{session}" / "handoff.csv").is_file():
            import triage_from_lab
            triage_from_lab.main(["--restamp-macro", "--session", str(session), "--folder", str(work / "handoff" / f"lab_{session}")])
        import ticket_ready
        ticket_ready.main([])                                   # WP02: also refreshes today_context (board build time, live hand-offs)
    except Exception as error:  # noqa: BLE001
        print(f"[macro live] not refreshed: {type(error).__name__}: {error}")


if __name__ == "__main__":
    if sys.argv[1:]:                                           # a replay (--intelligence ...): never touches live files
        raise SystemExit(triage_context.main(["--next-session", *sys.argv[1:]]))
    work, why = _lane_b_root()
    if work is None:
        print(f"[macro context] NOT WRITTEN: {why}")
        raise SystemExit(2)
    print(f"[macro context] Lane B folder: {work}")
    code = triage_context.main(["--next-session", "--handoff-root", str(work / "handoff")])
    _live_macro(work)
    raise SystemExit(code)
