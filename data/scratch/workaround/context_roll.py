#!/usr/bin/env python3
"""Roll today_context.json to the market session (WP02, ACK 1 Dec 2026, decision 6: option A).

Run by the OPEN monitor (in its sandbox, from the staged repo root) and by hand. It calls ticket_ready.refresh_context, the
same function avs_day.ps1's steps use, so there is one owner of the logic. It adds market_session,
context_sessions_behind, live_handoffs, live_cards and the board build time; it never rewrites the pipeline's own
fields (session, previous_session, run_id, handoff, ...). Labels only.

    python data/scratch/workaround/context_roll.py --session 2026-12-02
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ticket_ready  # noqa: E402

WORK = Path("data") / "scratch" / "workaround"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--session", required=True, help="today's market session (YYYY-MM-DD)")
    parser.add_argument("--context", default=str(WORK / "today_context.json"))
    parser.add_argument("--handoff-root", default=str(WORK / "handoff"))
    args = parser.parse_args(argv)
    changed = ticket_ready.refresh_context(Path(args.context), market_session=args.session, handoff_root=Path(args.handoff_root))
    if changed is None:
        print(f"today_context not found: {args.context}")
        return 2
    context = json.loads(Path(args.context).read_text(encoding="utf-8-sig"))
    print(f"today_context: pipeline session {context.get('session')}, market session {context.get('market_session')}, "
          f"{context.get('context_sessions_behind')} session(s) behind; live hand-offs {context.get('live_handoffs')}; "
          f"{len(context.get('live_cards') or [])} live card(s); board built {context.get('macro_board_built')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
