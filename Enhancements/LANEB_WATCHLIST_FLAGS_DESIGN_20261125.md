# Lane B: show the Lab watchlist in triage and the packs

25 Nov 2026. Status: **APPROVED by ACK on 25 Nov 2026 (D1–D5 accepted as recommended). W1 built; W2–W5 open.**
Open question from ACK, same day: the cost of including the 177 excluded comparisons in the triage list (section 10).

Source: Codex's watchlist repair, `Documents\Codex\2026-07-24\a\WATCHLIST_REPAIR_20261125\verification_and_claude_handoff.json`
(run `20261124_231958`, Lab revision `e0981d7e`).

## 1. The gap

The Lab now publishes a research watchlist: 48 names it screened for payoff shape (12 review only, 36 waiting for a
trigger, 0 entry ready). Five fields carry it on every Lab row:

| Field | Values on the 25 Nov hand-off |
|---|---|
| `convexity_research_candidate` | True 48, False 2,617 |
| `convexity_watchlist_group` | `review_only` 12, `waiting` 36, blank 2,617 |
| `convexity_comparison_state` | `COMPLETE` 14, `PARTIAL_DELAY_BEYOND_EXPIRY` 34 |
| `convexity_restrictions_json` | a list of restriction codes per member |
| `convexity_handoff_authority` | `RESEARCH_PREPARATION_ONLY_NO_ENTRY_PERMISSION` on all 2,665 rows |

`build_lab_handoff.py` already copies these into `handoff.csv` (it copies every Lab field). That part needs no change.

Two things are missing after that:

1. **No Lane B script reads the fields.** The triage prefill, the triage assessment, the triage check, the hand-off
   summary and the standard prompts never mention them.
2. **44 of the 48 members never reach triage.** Triage works batches 1 to 4 (the first 120 names in Lab order). The
   members sit in batches 1, 2, 13, 19–21, 24, 25, 38, 46–48, 53–55, 60, 63, 65–67, 71 and 72. Only ORCL, LOPE, AIZ and
   SE fall inside the first four batches.

So today the watchlist is carried but invisible, and most of it is never looked at unless ACK picks a name by hand.

## 2. What the fix achieves

- A triage row says whether the name is on the Lab watchlist, in which group, and with which restrictions.
- All 48 members can be reviewed together in one sheet, with packs, without moving any name in the Lab order.
- Every place that shows the watchlist also shows the authority: research preparation only, no entry permission.
- A hand-off built from an older Lab publication says the watchlist was not published. It never reads as "not a member".

## 3. Rules the design keeps

- **The Lab owns the watchlist.** Lane B copies the five fields as published. It never re-screens, never adds or
  removes a member and never recomputes a payoff comparison.
- **A label, never a rank.** No Lab rank, verdict, side, contract, batch or `ta_order` changes. The 21 Nov focus-list
  rule (G2: "a flag, never an order") is the precedent and is followed here.
- **No entry permission.** The watchlist changes nothing in trade preparation or ticket readiness.
- **Missing is never neutral.** Blank fields from an older publication give `NOT_PUBLISHED`.
- **Existing owners are reused.** The sheet is built by `triage_from_lab.py`'s own row builder, the way the manual
  selection sheet is. No new module, no new valuation.
- CLAUDE.md rule 5 is not triggered: nothing here gains decision authority.

## 4. The parts

### W1. Watchlist columns on every triage prefill row

Owner: `triage_from_lab.py`. Six new columns, added after the existing extra columns. The 84 triage columns, their
order and `templates\triage_columns_v1.csv` do not change.

| Column | Content |
|---|---|
| `watchlist_state` | `MEMBER`, `NOT_MEMBER` or `NOT_PUBLISHED` |
| `watchlist_group` | the Lab's group as published (`review_only`, `waiting`, `entry_ready`) |
| `watchlist_comparison` | the Lab's comparison state as published |
| `watchlist_restrictions` | the restriction codes, joined with "; " |
| `watchlist_authority` | the Lab's authority text as published |
| `watchlist_note` | one fixed sentence (below) |

Note text for a member: "On the Lab's research watchlist: a payoff-shape screen on saved quotes. Research preparation
only, not entry permission. Restrictions are the Lab's research warnings, not gates."

Note text for a non-member: "Not on the Lab's research watchlist. This is not a negative finding: the hand-off does not
say why."

Because the manual selection sheet uses the same row builder, it gets the same columns with no extra work.

### W2. A watchlist sheet for all members

Owner: `triage_from_lab.py` (new function beside `build_prefill`), started from `avs_day.ps1` as a new step
`watchlist`. Output in `handoff\lab_<session>\watchlist\`:

- `watchlist_prefill_<session>.csv`: one row per member, the same columns as a batch prefill.
- `watchlist_<session>.md`: counts by group and restriction, where each column came from, the authority sentence.
- `watchlist_tickers_<session>.txt`: the ticker list, and the packs line to run (`avs_day.ps1 packs -Tickers ...`).

Order: by group in the Lab's own order (`entry_ready`, `review_only`, `waiting`), then Lab order inside a group. The
members keep their place in the Lab batches as well; the sheet is a second view, not a move.

The triage chat writes `watchlist_triage_<session>.csv` from it, exactly as it writes a batch file from a batch prefill.

### W3. Counts in the hand-off summary

Owner: `build_lab_handoff.py`. Small additions, no change to any copied value:

- Add the five field names to the list of fields the build expects, so an older publication reports them under "Lab
  fields this build wanted and the manifest does not publish".
- Add `convexity_watchlist_group` to the flag counts in `receipt.json` and `handoff.md`.
- Add a "Lab research watchlist" section to `handoff.md`: member, group, batch, restrictions.

`avs_day.ps1` adds `watchlist_members` and `watchlist_prefill` to `today_context.json`.

Note: this changes the file hash of `build_lab_handoff.py` that Codex recorded as "receiver unchanged". That is
expected and is stated in the build note.

### W4. Triage check

Owner: `check_triage.py`. Advisory lines only, in the style of the money-tag check:

- WARN when a triaged member's watchlist columns differ from the hand-off (the chat changed or dropped them).
- NOTE with the count of members triaged and the count not yet triaged.
- The check reads `watchlist_triage_<session>.csv` when it exists, with the same rules as a batch file.

### W5. Prompts

Owner: `STANDARD_PROMPTS.md` and `deep_dive_launcher.md`.

- Batch triage prompt: one added sentence. The `watchlist_` columns are information on the row; keep them as
  prefilled; a member is not moved up on that ground alone; never write the watchlist as a reason to enter.
- New standard prompt "TRIAGE WATCHLIST": same standards as a batch triage, starting from the watchlist prefill.
- Deep-dive launcher: a member's card states the group, the restrictions and the authority line once.

## 5. What this does not do

- **It does not explain the 177 excluded comparisons.** Correction to my note of this morning: the hand-off fields do
  not say why a row is off the watchlist. A row excluded because its saved baseline did not reproduce looks the same as
  a row below the payoff threshold. The reasons exist only in the Lab's own watchlist file, keyed by ticker and row
  position, not by the row key Lane B joins on. So Lane B shows `NOT_MEMBER` with no reason, and never shows a payoff
  comparison for those rows. See decision D4.
- **It does not fill the generic clock.** `monetisation_n_q50`, `n_q80` and `threshold` stay blank and the window flag
  stays on the proxy clock. The +20% and +30% clock columns already reach the triage row (`ea_` columns). Choosing
  between them is a separate decision.
- **It does not copy the Lab's payoff comparison figures** (target, delay and lower-IV returns). Those are in the Lab
  watchlist view. Lane B's own net returns stay in the `ta_` columns.
- **It does not change the cards, the board row or trade preparation.**

## 6. Tests first (business rules, in domain language)

In `test_laneb_triage_from_lab.py`:

1. A name the Lab put on its research watchlist shows as a member, with the Lab's group and restrictions, word for word.
2. A name not on the watchlist shows as not a member, and the note says this is not a negative finding.
3. A hand-off from a Lab publication without the watchlist shows "not published" on every row, never "not a member".
4. A watchlist row always carries the authority text; a member is never described as entry-ready by Lane B.
5. Adding the watchlist columns changes none of the 84 triage columns, the row order or any existing extra column.
6. The watchlist sheet holds every member once, in the Lab's group order then the Lab's order, and no non-member.
7. An unreadable restrictions value is shown as unreadable, never as "no restrictions".

In `test_laneb_lab_handoff.py`:

8. The hand-off summary counts watchlist members by group and lists them with their batch.
9. An older publication reports the five watchlist fields as not published.

In `test_laneb_check_triage.py`:

10. A triage file that changes a member's watchlist columns gets a warning; the check still passes (advisory).

## 7. Acceptance against the source

This is a display change, so it is accepted when it shows the source data correctly:

- Replay on Codex's published hand-off for session 2026-11-25. Expected: 48 members (12 review only, 36 waiting,
  0 entry ready), 2,617 not members, restriction counts 39 / 24 / 24 / 23 / 14 as in Codex's publication report.
- The member list matches the Lab's own watchlist file for revision `e0981d7e`, name for name.
- The batch prefill files before and after differ only by the six new columns.
- Replay on the 23 Nov hand-off (older publication): every row `NOT_PUBLISHED`.
- All Lane B test files pass, one file per process, with failures counted explicitly.

## 8. Decisions for ACK

| # | Decision | Recommendation |
|---|---|---|
| D1 | How far to go: (A) columns, summary, check and prompts only; (B) A plus the watchlist sheet; (C) move members into the first batches | **B.** A leaves 44 of 48 unseen. C breaks the 21 Nov rule that a flag never changes the order. |
| D2 | Order inside the watchlist sheet | The Lab's group order, then Lab order. No Lane B ordering. |
| D3 | May the triage chat use watchlist membership when it orders `deep_mine_rank`? | No. It stays on `ta_order`; membership may be named in `rank_reason` as context only. |
| D4 | Ask Codex to publish the exclusion reason per row (or the row key in the Lab's exclusion list), so Lane B can label the 177 unverified comparisons | Yes. Until then Lane B shows no reason. |
| D5 | Packs for all 48 members each session, or only on request | On request (`avs_day.ps1 watchlist` prints the line). 48 packs every evening is a cost ACK should choose. |

All five accepted by ACK on 25 Nov 2026.

## 9. Build order

W1 → W3 → W2 → W4 → W5, each test-first, one part at a time. No pipeline code is touched; all changes are in
`data\scratch\workaround\`. Nothing is built while a pipeline run is in progress.

## 10. The 177 excluded comparisons (measured 25 Nov 2026, Lab revision `e0981d7e`)

What they are: 177 names whose saved target return is at or above the watchlist threshold (0.75; median 1.13, highest
5.74), but where the Lab's re-pricing did not match the saved figure to within 0.0002. "Baseline not reproduced" is the
only exclusion reason on all 177. They are near-members with an unconfirmed payoff figure, not names that failed the screen.

Where they are today: all 177 are on the hand-off. 30 are already inside batches 1 to 4, so they are triaged anyway.
40 are ready for human review and 137 wait for a trigger. Saved liquidity gate: A 33, B 58, C 86.

How Lane B would find them: only from the Lab's own watchlist file, matched by ticker (one row per ticker on this
hand-off). The hand-off fields do not carry the reason.

## 11. Build record

- **W1 built 25 Nov 2026.** `triage_from_lab.py`: `watchlist_fields` and six `watchlist_` columns after the existing
  extra columns. Seven new tests in `test_laneb_triage_from_lab.py` (39 pass). Selection, triage check and triage
  assessment test files pass unchanged (17, 13, 19). Nothing committed.
- **W1 replay, 25 Nov 2026.** On Codex's published 25 Nov hand-off: 2,665 rows, 48 members (12 review only, 36 waiting),
  2,617 not members, the authority text on every row. Members, groups, restrictions and comparison states match the
  Lab's own watchlist file for revision `e0981d7e`, 48 of 48. One member has no restriction recorded. On the 23 Nov
  hand-off (older publication): all 120 rows `NOT_PUBLISHED`. The file comparison against the saved 23 Nov batch 1
  prefill was not clean: the macro context and triage assessment files were rebuilt after that prefill was written, so
  macro and `ta_` columns differ for that reason. That the watchlist changes no other column rests on the unit test.

## 12. Codex D4 received, and the unconfirmed group (25 Nov 2026)

ACK, 25 Nov 2026: the 177 names go on the watchlist sheet as their own group ("Yes, own group").

Codex answered D4 the same day (`Documents\Codex\2026-07-24\a\WATCHLIST_D4_20261125\D4_CLAUDE_HANDOFF_AND_VERIFICATION.json`,
Lab revision `c6028c10`). Every Lab row now carries `convexity_screen_status` and `convexity_screening_reasons_json`, and
`convexity_comparison_state` is filled for non-members. Checked on Codex's published hand-off: 2,665 rows, status
MEMBER 48, EXCLUDED_UNVERIFIED_COMPARISON 177, EXCLUDED_SCREENING 92, BELOW_PAYOFF_THRESHOLD 713,
MISSING_PAYOFF_EVIDENCE 1,635; no unreadable reason; membership, groups and order unchanged against revision `e0981d7e`.

This replaces two parts of the design above:

- Section 5, first bullet: the hand-off now says why a row is off the watchlist. Lane B copies the status and reasons.
  A publication without them shows `REASON_NOT_PUBLISHED`; nothing is inferred.
- Section 10, "How Lane B would find them": no read of the Lab's own file and no ticker match is needed. The group is
  read from `convexity_screen_status` on the hand-off row.

## 13. Build record, W1 to W5 (25 Nov 2026, nothing committed)

- **W1** `triage_from_lab.py`: eight `watchlist_` columns after the existing extra columns (state, group, screen status,
  reasons, comparison, restrictions, authority, note). The first W1 build had six; status and reasons were added for D4.
- **W2** `triage_from_lab.py --watchlist` and `avs_day.ps1 watchlist`: `<hand-off>\watchlist\` holds
  `watchlist_prefill_<session>.csv`, `watchlist_<session>.md` and `watchlist_tickers_<session>.txt`. Sheet order:
  entry_ready, review_only, waiting, then payoff_unconfirmed; Lab order inside each. `today_context.json` gains
  `watchlist_prefill`.
- **W3** `build_lab_handoff.py`: `watchlist` block in `receipt.json` and a "Lab research watchlist" section in
  `handoff.md`. The list of wanted Lab fields was left alone, so the existing missing-field report does not change.
- **W4** `check_triage.py`: `check_watchlist`, advisory. Runs on each batch triage file. Not built: reading
  `watchlist_triage_<session>.csv` (the watchlist triage file is not checked yet).
- **W5** `STANDARD_PROMPTS.md`: one sentence in the batch triage prompt and a new section 3c, TRIAGE WATCHLIST. Not
  built: the deep-dive launcher line; the watchlist prompt asks for it in each deep-dive section instead.

Tests, one file per process, failures counted: triage_from_lab 48 passed, lab_handoff 33, check_triage 17,
check_triage_macro 6, selection_receive 17, triage_assessment 19, trade_prep 26, ticker_pack 6, macro_context 4;
0 failed. The W1 (first build), W3 and W4 tests were seen failing before the change. The D4 and W2 tests were written
before the code but were not run in their failing state.

Replay on Codex's D4 hand-off (session 2026-11-25): 48 members and 177 unconfirmed names on the sheet, 225 rows, in group
then Lab order. Members and groups match the Lab's own watchlist file for revision `c6028c10`, 48 of 48; the unconfirmed
group matches the Lab's exclusion list, 177 of 177.

Not yet done against the live folder: `avs_day.ps1 evening` has not been run for session 2026-11-25, so no live
`handoff\lab_2026-11-25` exists and the `avs_day.ps1 watchlist` step itself has not been run end to end.

## 14. First live run (ACK, 25 Nov 2026, 10:17–10:19)

- `avs_day.ps1 evening` built `handoff\lab_2026-11-25` from Lab revision `c6028c10`. The receipt's watchlist block shows
  48 members (12 review only, 36 waiting) and 177 payoff unconfirmed; `handoff.md` has the watchlist section.
- `avs_day.ps1 watchlist` wrote the sheet: 225 rows (12, 36, 177). Macro columns filled on all 225. Pack columns blank
  (no packs built yet). `ta_` columns `NOT_BUILT` on all 225 (see the second point below).
- **Defect in this build, fixed:** `watchlist_prefill` in `today_context.json` showed the path twice, and showed it
  before the file existed. Cause: the PowerShell line emitted the assignment and the result. Replaced by a plain test.
- **Fixed 25 Nov 2026 with ACK's approval ("Yes, fix it"):** the evening step now passes the session it has just worked
  out (`--session (Get-Context).session`). Checked: the script parses, and the assessment builds for 2026-11-25 when given
  the session (514 names, inventory NOT_PUBLISHED, written to a temp folder). Not yet seen in a live evening step.
- **Older defect found:** the evening step runs `triage_assessment.py` before it
  rewrites `today_context.json`, and the script takes its session from that file. So on 25 Nov it rebuilt the
  assessment for session 2026-11-23, in the 23 Nov folder, and the 25 Nov hand-off has none. See the chat note of 25 Nov.
