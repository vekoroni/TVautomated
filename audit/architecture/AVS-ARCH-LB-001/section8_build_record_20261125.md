# AVS-ARCH-LB-001 section 8: build record, night of 25 Nov 2026

Approved by ACK on 25 Nov 2026 ("Build with L7 + L10") after the F9 and L1 to L18 review. L1 closed by ACK the same
evening ("close and do not progress"). Nothing is committed. Rules followed: a backup of every changed file
(`backups_20261125_tonight\`), an entry in `data\scratch\workaround\lessons\change_log.md`, new fields and new files
only, a run on a copy (`%TEMP%\avs_lb_copy`) before the live folder.

## What was built

| ID | Change | Files |
|---|---|---|
| L3 | Three new last columns on every triage prefill: `lb_trigger_age`, `lb_runway_note`, `trigger_age_flag`. Triage prompts carry the flag into the deep-dive prompt; the launcher re-checks the trigger and names the entry style | `triage_from_lab.py`, `STANDARD_PROMPTS.md`, `deep_dive_launcher.md` |
| L16 | `walls_<session>.csv` and `.json` in the hand-off folder: the Lab's call wall and put wall per name, gamma flip, max pain, put/call, and where target, first target, trigger and stop sit against them. The evening step builds it. The launcher adds a walls block read on the live chain | new `walls.py`, `avs_day.ps1`, `deep_dive_launcher.md` |
| L11 | `board_rows_sweep_<session>.json`: every board row saved in any `lab_*` folder, with its folder and file time. Built whenever the ticket list is built. The per-session file is unchanged | `collect_board_rows.py`, `ticket_ready.py` |
| L15 | `sector_numbers` in `macro_live.json` and in `macro_live.py --status`; a MACRO SECTOR NUMBERS line on `avs_day.ps1` status, board and packs; one line at the top of the ticket list; a launcher sentence | `macro_live.py`, `ticket_ready.py`, `avs_day.ps1`, `deep_dive_launcher.md` |
| L4 | Decision INVALID with `decision_reason` and `invalid_basis` in the launcher; `triage_exits_<session>.csv` lists names whose newest card is INVALID; the merge prompt drops them and names "target reached before entry" as an exit | new `triage_exits.py`, `ticket_ready.py`, `deep_dive_launcher.md`, `STANDARD_PROMPTS.md` |
| L7 | Prompt only: the decision file records `macro_at_build` from `macro_live.csv` | `deep_dive_launcher.md` |
| L10 | Prompt only: a risk block on tab 1 and `risk {...}` in the decision file and board row, with the gap case and the closed periods named | `deep_dive_launcher.md` |
| L17 | Prompt only, added later the same night on ACK's word: a herd block on tab 2 (the mood, who is in, who is still to come and what brings them, who is trapped, what it means for entry, exit and stop) and `herd {...}` in the decision file and board row | `deep_dive_launcher.md` |

L9 and L18 are low priority and may be dropped (ACK, 25 Nov); see section 9 of the fix list.

New `today_context.json` keys: `macro_sector_numbers`, `macro_sector_numbers_day_old`, `walls`, `triage_exits`,
`board_rows_sweep`.

## Tests

`test_laneb_arch_lb_section8.py`, 20 business-rule tests. Seen failing before the code: the L3, L11 and L15 tests (11).
The L16 and L4 tests were written before their modules but first ran after them, because the modules are new files.
Two layout assertions in `test_laneb_triage_from_lab.py` were extended to expect the three new columns last.

All Lane B test files, one per process, after the build: section 8 20, macro live 15, ticket ready 33, triage from Lab
53, macro context 4, check triage 21 and 6, collect decisions 10, card record 31, render card 13, trigger rules 18, trade
prep 26, triage assessment 35, Lab hand-off 33, selection receive 17, multiple matrix 16, guard replay 3, ticker pack 6.
0 failed.

## Checked against the source files (25 Nov hand-off)

- L3: queue prefills rebuilt on the copy. The first 226 columns keep their header and order; 40 of the 100 queued
  tradeable names are flagged, equal to the count read from `handoff.csv`. 32 cells differ from the live prefills, all
  in the five earlier-card columns; no other cell differs. The likely cause is the decision files (cards written after
  the live prefills were built, and older folders not in the copy); this was not traced cell by cell.
- L16: 2,665 rows, one per hand-off name. Call wall on 1,872, put wall on 1,670, the counts in the evidence file. Target
  beyond the wall ahead on 1,451; before it on 220; no wall ahead published on 519; no single side on 475. AM call:
  call wall 22, target 23.35 beyond it (ACK's card note: target under the Dec 22 call wall). POET put: the Lab's put
  wall is 3.50, where ACK read 3.00 on the chain: the Lab's qualified wall and the largest open interest differ.
- L11: 74 rows from 69 files in 6 folders, 0 rejected. The six rows written on 25 Nov in `lab_2026-11-20` (AM call and
  put, JD call and put, USB call and put) are in the sweep; the per-session file still has its 8 rows, identical.
- L15: today's file reads "Sector numbers describe the 2026-11-24 close (board built 2026-11-25 ET, INTRADAY)".
- L4: a test decision file on the copy appeared in the exits file. On the live folder the exits file is empty: no deep
  dive has written INVALID yet. TLT and NR still have no decision file.
- Live ticket list: 150 legs, CSV byte-identical to before; the page gains the one sector-numbers line.

## Added later the same night (ACK: "Yes, build them")

- **Holiday date check (read-only).** `build_lab_handoff.next_session`: bars to 24 Nov give session 25 Nov; bars to 25 Nov give
  session 27 Nov. The calendar has 26 Nov as no session and 27 Nov as 09:30 to 13:00 ET, and the board's decision points read
  the same. The price store ended 24 Nov when checked, so the hand-off is stamped 27 Nov only once the evening run has the
  25 Nov bars.
- **Card blocks check.** New `card_blocks.py` and `config\card_blocks_v1.json`. `ticket_ready.py` adds two last columns
  (`card_blocks_state`, `card_blocks_missing`) and one page line for an INCOMPLETE card. COMPLETE / INCOMPLETE /
  BEFORE_RULE. A label: no flag, no change of order. Live 25 Nov list: 150 legs, all BEFORE_RULE; the first 31 columns are
  identical to before.
- **Target reached before entry.** `triage_exits.py` v2 adds `TARGET_REACHED_BEFORE_ENTRY` (card, no recorded fill, first
  target traded on a later session; daily bars) and `TARGET_REACHED_ON_LAST_MERGE` (the last merge's own TARGET REACHED
  rows with no fill on any card), and a last column `evidence`. Live 25 Nov file: 27 names. Six by the card rule: ARKG
  put, BAC put, CPNG call, EL call, HSBC put, NFLX put. Twenty-one by the merge rule, TLT among them.
- **Tests.** `test_laneb_card_blocks_and_exits.py`, 18 tests. The two ticket-list tests were seen failing first; the 16 for
  the new module and the rewritten exits module first ran after the code. All 19 Lane B test files pass, 0 failed.
- **Limits.** The target rule trusts the decision file's fill. A trade taken but never written there reads "no fill
  recorded" and is listed; the merge prompt tells the chat to check for an open position first. Daily bars only: the day a
  card was written is not counted, and a target hit after the last stored close is not seen. Only the card's own side and
  first target are read, not its branch legs. The card blocks check says a part is present, not that its number is right.

## Limits

- The walls are the Lab's qualified walls. No open-interest figure is published with them and they are not per expiry.
  The open interest comes from the live chain in the deep dive. Whether the stored chains hold it by strike is unchecked.
- The sweep cannot see the board. A chat with the board compares and inserts. It has no start date by default
  (`--since` sets one), so it includes rows back to 16 Nov.
- The INVALID drop happens in the merge chat. Board rows are retired by the chat that owns the board.
- L7 and L10 are prompt lines. No code checks that a card carries them.
- The 25 Nov prefills were not rewritten. The new columns appear from the next packs step.
- No chat has used the new prompt lines. The evening step's walls call has not run inside a real evening step.
- Not built: F9, L2, L5, L6, L8, L9, L12, L13, L14, L17, L18.
