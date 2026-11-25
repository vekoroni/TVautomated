# Lane B: every ticker points to the latest macro (design for approval, 25 Nov 2026)

Status: DESIGN, not built. Nothing is committed. Requirement from ACK, 25 Nov 2026: "this need to be dynamic, the
in-flight and new tickers should always point to the latest macro, just to cater for scenarios like this" (the macro
was updated twice during the session on 25 Nov).

## 1. Business objective

When the macro changes during a session, every name ACK is looking at (a new name in triage, or a card already in
flight) shows the newest macro reading, says which build it came from, and says so plainly when it changed. No one has
to remember which files to rebuild.

## 2. What happens today (traced in code, 25 Nov)

One owner already holds the latest macro per ETF: `macro_board\output\etf_intelligence\etf_intelligence_latest.json`,
rewritten by every board build. One owner already joins it to a name: `macro_board.triage_context.build_rows`.
Everything downstream is a copy taken at one moment:

| Reader | Where its macro comes from | Follows a new macro? |
|---|---|---|
| Hand-off macro context (`triage_macro_context_<session>.csv`) | the join, per ledger id | Yes: `avs_day.ps1 board`, and `Run-MacroInputs.ps1` after a board build |
| Triage prefills (batch, queue, watchlist, selection) | copied from the context when `packs` runs | No, until `packs` is run again |
| Ticker packs | board snapshot copied when the pack is built | No, until the pack is rebuilt |
| Triage files written by a chat | the prefill, plus what the chat read | No. `check_triage` flags a money tag that differs |
| Cards in flight (`ticket_ready.py`, `collect_decisions.py`) | `macro_state.json`, written by a triage chat | No. Last written 22 Nov for the 23 Nov session; today every card reads NOT_ASSESSED |
| Merged Triage board | the merge chat re-aligns to the newest macro file | Only when the merge prompt is run |

## 3. Root cause

1. The macro reading is copied into each file once, and nothing re-copies it when the board is rebuilt.
2. Cards in flight do not read the board at all. They depend on a chat rewriting `macro_state.json`.
3. Cards from earlier sessions are not on today's hand-off by ledger id, so the existing join cannot reach them.
4. Nothing compares the time of the newest macro with the time of each copy, so a stale copy looks current.

## 4. Design

Reuse the two existing owners. No new macro logic, no new scoring.

**M1. One live macro file for every name in play.** After every board build, `macro_board.triage_context` also writes
`data\scratch\workaround\macro_live.csv` and `.json`: one row per ticker and side, for every name on the current
hand-off and every live card in any hand-off folder. The columns are the context's own (money tag, measured and packet
fit, sector agreement, scenarios, kill switch line, events, board build time and kind). Each row also carries the
previous build's money tag and kill line and a `changed_since_previous_build` flag. A card whose ticker is not on
today's hand-off is joined through its sector ETF; where none is known the row says NO_READ, never neutral.

**M2. Cards in flight read it.** `ticket_ready.py` puts the board's line on each ticket beside the existing
`macro_state.json` line: money tag, kill switch line, board build time, and `MACRO_CHANGED_SINCE_CARD` when the tag
differs from the one the card recorded. `macro_state.json` stays (repair, do not delete) and stays labelled with its
own date. This is a label: it does not reorder tickets and changes no card (rule 6c).

**M3. Prefills are re-stamped, not rebuilt.** `triage_from_lab.py` gains a refresh that rewrites only the macro
context columns of the prefills already on disk, from the same file, and records the build they now carry. No packs
are rebuilt for this. Chat-written triage files and cards are never rewritten by code.

**M4. One trigger, two doors.** `avs_day.ps1 board` runs M1, M3 and the ticket-ready list after the board build.
`Run-MacroInputs.ps1` already refreshes the context after a board build through
`scripts\refresh_triage_macro_context.py`; the same script gains M1 and M3, so a scheduled or manual macro run does it
with no extra command.

**M5. Stale is visible.** `today_context.json` gains `macro_latest_as_of` (newest macro input), `macro_live_built`
and `macro_behind` (the readers whose copy is older than the newest macro: board, context, prefills, ticket list).
`avs_day.ps1 status` and every step print one line when anything is behind, with the command that fixes it.

**M6. Prompts point at the live file.** The triage, merge and deep-dive prompts say: take the macro columns from
`macro_live` at the time of writing and state its build time; the pack's board copy is older by design and the live
file outranks it.

## 5. What does not change

- No gate, score, Lab rank, queue order, side, contract or size (rule 6c). Macro stays intelligence for the human.
- The board, the join rules and the money tag rule (measured and packet disagree means MIXED) are unchanged.
- Packs are not rebuilt on a macro change.
- Triage rows and cards a chat has already written are not edited by code; they are flagged.

## 6. Decisions for ACK

- **L1. Join for cards in flight:** by ticker and side, since earlier sessions' ledger ids are not on today's
  hand-off. Recommended.
- **L2. Re-stamp prefills in place (M3)** rather than leave them and rely on the prompt. Recommended: one less thing
  for a chat to get wrong.
- **L3. Run on every macro run (M4, second door)**, not only on `avs_day.ps1 board`. Recommended.
- **L4. Kill switch "fired" from the board.** The board's kill line is a level ("void above 171.47"). Saying it has
  fired needs the ETF's price at build time. Proposed for a second step, after M1 to M6 are accepted; until then the
  ticket shows the level and the build time and does not say CLEAR.

## 7. Tests and acceptance

Business-rule tests first, seen failing: a card in flight shows the newest build's money tag and time; a card written
before a tag change is flagged; a ticker with no sector link reads NO_READ; a prefill re-stamp changes only the macro
columns and keeps every other value and the row order; a copy older than the newest macro is named in `macro_behind`.
Acceptance (rule 6 working rule): shown correctly against the source files, by replaying 25 Nov's three board builds
(24 Nov 23:17, 25 Nov 14:59 and 15:07 UTC) into a temp folder and checking each reader against
`etf_intelligence_latest.json`.

## 8. Not covered

The Merged Triage board and the deep-dive card artifacts are published by chats; code cannot update them. M6 covers
the prompts only. Intelligence Lab cards are the pipeline's and are outside Lane B.

## 9. Build record (25 Nov 2026, nothing committed)

ACK approved the design and decisions L1 to L4 on 25 Nov 2026 ("Approve, build it"). L4 (saying a kill switch has
fired from the board) is not built; it is the second step.

Built:

- **M1** `data\scratch\workaround\macro_live.py` (new): writes `macro_live.csv` and `.json`, one row per ticker and
  side for every hand-off name and every live card leg. The reading is `macro_board.triage_context.build_rows`; the
  live cards are `ticket_ready.build_tickets`. Nothing new is computed.
- **M2** `ticket_ready.py`: each ticket carries the board's money tag, kill line and build time, the tag at the card's
  own session, and the flag `MACRO_CHANGED_SINCE_CARD`. The ticket order is unchanged. `macro_state.json` is kept.
- **M3** `triage_from_lab.py --restamp-macro`: rewrites only the macro columns of the prefills on disk and writes
  `prefill_macro_stamp_<session>.json`.
- **M4** `avs_day.ps1 board` runs M1, M3 and the ticket list after the board build; the `packs` step records the
  build its prefills carry. `scripts\refresh_triage_macro_context.py` (the macro runner's step) does the same on a
  plain run.
- **M5** `today_context.json` keys `macro_live`, `macro_live_built`, `macro_inputs_written_utc`, `macro_behind`; the
  `status`, `board` and `packs` steps print a MACRO BEHIND line.
- **M6** `STANDARD_PROMPTS.md` (five triage prompts and the merge) and `deep_dive_launcher.md` point at the live file.

Tests: `test_laneb_macro_live.py`, 15 business-rule tests, passing. The module tests were written before the code;
they were first run after the first version of the code existed, so only the re-stamp and the same-side-legs tests
were seen failing first. Existing files unchanged and passing: ticket ready 33, triage from Lab 53, macro context 4,
check triage 21 and 6, board triage context 28 and 7.

Acceptance against the source files, 25 Nov live data:

- Replay of the 24 Nov 23:17 evening build, then the 25 Nov 19:31 UTC build, into a temp folder: 2,724 names (2,665
  hand-off names, 59 card-only legs). All 2,665 hand-off rows equal `triage_macro_context_2026-11-25.csv` in the six
  macro columns checked. No money tag changed between the two builds.
- Prefill re-stamp on copies: every row and the row order kept, no non-macro cell changed, no money tag changed.
- Ticket list: 150 legs, same order with and without the live file. 9 legs flagged `MACRO_CHANGED_SINCE_CARD`
  (AM, AWK, CPNG, ES, GILD, LFST, MUR, PAGP, UHS). 5 legs have no row (no contract or side on the card) and say
  `NOT_IN_LIVE_FILE`; 4 read `NO_READ`.
- Then run on the live folder (not the board build itself): `macro_live.py --status` shows nothing behind.

Limits: a card's "tag at its own session" exists only where that session has a macro context file (26 of 118 card
rows); the rest say "not recorded". The live build takes about 20 seconds (price store read). The macro runner door
(M4) was not exercised end to end. No chat has yet used the new prompt lines.
