# Lane B: fill the chat triage from the assessment, not from the first 120 by Lab rank

25 Nov 2026. Status: **APPROVED by ACK on 25 Nov 2026 (T1-T5 as recommended) and built the same day; see section 8. Not yet used in a live triage.**

ACK, 25 Nov 2026: the code assessment of about 514 names per run stays as it is; "we need to implement the best use of
triage more efficiently and effectively".

## 1. What is wrong today

The code assessment (`triage_assessment.py`, criteria in `config\triage_assessment_v1.json`) works out the same facts
for every ready and waiting Lane A name and puts them in one order (`ta_order`). The chat triage does not use that
order. It takes the Lab's batches 1 to 4, the first 120 names by Lab rank.

Measured on the two sessions held:

| | 23 Nov (with quote inventory) | 25 Nov (no quote inventory) |
|---|---|---|
| Names assessed by code | 510 | 514 |
| Tradeable by the assessment | 113 | 45 |
| Chat triage rows (Lab batches 1 to 4) | 120 | 120 |
| of which tradeable | 74 | 39 |
| of which no liquid contract | 46 | 81 |
| Tradeable names the chat never saw | 39 | 6 |
| Waiting-for-trigger names the chat saw | 0 of 140 | 0 of 123 |

So between a third and two thirds of the chat's work goes to names the assessment says have no liquid contract, while
tradeable names and every waiting name are left out.

Had 25 Nov been filled by `ta_order` instead, the first 120 would be 45 tradeable and 75 waiting for a trigger, and
none with no liquid contract.

## 2. What the 22 Nov ruling said, and why this comes early

Decision 7 of 22 Nov: for the first week the chat keeps the Lab's batches 1 to 4, the assessment order is shown as a
column, and the two are compared "against what was carded" before the batches change.

That comparison cannot be made on cards: the 23 Nov session has one decision file (PAGP, WATCH) and no filled decision
column in 120 triage rows. The table above is the evidence held. This design asks ACK to end the trial week early on
that evidence. It is not a finding that the assessment order picks better trades.

## 3. The change

One new file per session, the **triage queue**, built by code from the assessment already on disk. The chat triages
the queue. Nothing upstream changes.

### Q1. The queue

Owner: `triage_assessment.py` (it already owns the order). Output beside the assessment:
`triage_queue_<session>.csv` and a short note. One row per assessed name, in `ta_order`, with:

- `queue_section`: `TRADEABLE` (the two tradeable states), `WAITING` (waiting for a trigger), `NOT_QUEUED` (no liquid
  contract, incomplete, thesis closed) with the assessment's own reason beside it.
- `queue_batch`: batches of 30 inside `TRADEABLE`, then inside `WAITING`. `NOT_QUEUED` names get no batch.
- The Lab batch and Lab rank, so every name can still be found where the Lab put it.

No new scoring and no new order: the queue is `ta_order` cut into sections. The Lab batches on the hand-off
(`lb_batch`) are not touched.

### Q2. Two kinds of triage, because the two sections need different work

- **TRADEABLE:** the full triage as today (judgement, live quote, pays at first target, deep-dive prompt).
- **WAITING:** a trigger watch. The trigger has not fired, so a live contract quote today says little. The chat writes
  the entry criterion, the level, what would cancel it and the contract to price when it fires. Fewer columns to fill,
  so more names per chat. The live-quote and pays columns stay blank and say why.

### Q3. Size set by content, with a ceiling you choose

All `TRADEABLE` names are queued (45 today; 113 on 23 Nov). `WAITING` names are queued up to a ceiling. The ceiling is
one setting in `config\triage_assessment_v1.json` (`queue_max_names`), not a number in code. Proposed start: 180.

### Q4. Prefill, packs and check follow the queue

- `triage_from_lab.py` builds a prefill per queue batch (`triage_prefill_q<N>_<session>.csv`) with the existing row
  builder. Same columns, including the watchlist columns.
- `avs_day.ps1 packs -Queue N` builds packs for a queue batch. `packs -Batch N` keeps working on the Lab batches.
- `check_triage.py` reads `queue<N>_triage_<session>.csv` with the batch rules; the waiting section is checked on its
  own, shorter column list.
- `STANDARD_PROMPTS.md`: section 3 points at the queue; one new prompt for the waiting section.

### Q5. Honest about the quote inventory

Without the both-side quote inventory the assessment only judges the Lab's saved contract. The queue then states at
the top: "inventory NOT_PUBLISHED: NOT_QUEUED for no liquid contract means the Lab's saved contract is illiquid;
alternatives were not checked". On 25 Nov that is 314 names. The 23 Nov run, with the inventory, had 227.

Restoring the inventory each run is outside this design and belongs with Codex (the file is written by
`scripts\publish_saved_contract_comparison.py`; neither the 21 Nov nor the 24 Nov run folder holds one today). It is
the single largest lever on how many names are tradeable, so it is listed as decision T4.

## 4. What does not change

- The pipeline, the Lab, the hand-off, every Lab rank, verdict, side and contract.
- The assessment itself: the same 514 names, the same criteria, the same `ta_order`.
- No name is removed. `NOT_QUEUED` names stay on the hand-off and in the queue file with their reason, and can still
  be triaged through the manual selection basket or the any-ticker prompt.
- The watchlist sheet stays a separate view. Only 10 of the 48 members are in the 514 assessed names today (6 waiting,
  4 with no liquid contract); the rest are not Lane A ready or waiting names, so the queue does not replace the sheet.
- The 2,149 Lane C names stay unassessed.

## 5. Tests first (business rules)

1. Every tradeable name is queued, whatever its Lab rank or Lab batch.
2. A name with no liquid contract is not queued, stays in the queue file, and carries the assessment's reason.
3. The queue order is the assessment's order; the queue adds no order of its own.
4. A waiting name is queued in the waiting section and is never asked for a live contract quote.
5. The ceiling limits the waiting section only; it never drops a tradeable name.
6. Without the quote inventory the queue says alternatives were not checked.
7. The Lab batch, Lab rank and every Lab value on a queued row are unchanged.
8. A queue prefill has the same columns as a batch prefill.

## 6. Acceptance against the source

Replay on the 23 Nov and 25 Nov hand-offs: the queue holds 113 and 45 tradeable names, no name with no liquid
contract, and the counts in section 1. Every queued row's Lab values match `handoff.csv`.

After two sessions of use: count how many queued names were carded against the Lab-batch sessions before. This is a
record of use, not a test of edge.

## 7. Decisions for ACK

| # | Decision | Recommendation |
|---|---|---|
| T1 | End the 22 Nov trial week now and fill the chat triage from the assessment order | Yes, on the measured waste in section 1 |
| T2 | Triage the waiting names as a lighter trigger watch | Yes. They are the pre-trigger names and none is seen today |
| T3 | Ceiling on the queue | 180 names: all tradeable, the rest waiting, nearest the trigger first |
| T4 | Ask Codex to publish the both-side quote inventory with every evening run | Yes, first. Without it the tradeable count roughly halves |
| T5 | Keep the Lab batches 1 to 4 path available | Yes, as a fallback (`packs -Batch N` unchanged) |

All five accepted by ACK on 25 Nov 2026 ("Approve, build it").

## 8. Build record (25 Nov 2026, nothing committed)

- **Q1–Q3, Q5** `triage_assessment.py`: `build_queue` and `write_queue`. Every run of the assessment now also writes
  `triage_queue_<session>.csv` and `.md` beside it. Settings in `config\triage_assessment_v1.json` under `queue`
  (sections, kind of triage, `max_names` 180, `batch_size` 30); `chat_batches` rewritten to record this change.
- **Q4 prefill** `triage_from_lab.py --queue N`: `triage_prefill_q<N>_<session>.csv` and `triage_prefill_queue_<session>.md`.
  Same row builder as a Lab batch; five `queue_` columns after the existing ones.
- **Q4 day script** `avs_day.ps1 packs -Queue N`; `today_context.json` gains `triage_queue` and `triage_queue_prefills`.
- **Q4 check** `check_triage.py`: `queue<N>_triage_<session>.csv` is checked against the queue. A FULL batch gets the
  batch rules; a TRIGGER_WATCH batch gets a shorter list and is never asked for a live quote. A session triaged from
  the queue only is no longer reported as "batch 1 missing".
- **Q4 prompts** `STANDARD_PROMPTS.md`: section 2 builds packs per queue batch; section 3 is TRIAGE QUEUE (full triage
  or trigger watch, by the batch's `queue_triage`); the Lab-batch prompt is kept as section 3a, the fallback.

**Not in the design, found while building, and done:** six other scripts read `batch*_triage_*.csv` by name, so a queue
triage file would not have reached them. Each now reads `queue*_triage_*.csv` as well: `collect_decisions.py`,
`preclose_trigger_scan.py`, `trade_prep.py`, `ticket_ready.py`, `avs_day.ps1` and `macro_board\triage_context.py`.
No new test was written for these six one-line changes; their existing test files pass. On the board, a queue batch
and a Lab batch with the same number show the same batch number.

**One difference from decision T3 as worded.** T3 said the waiting names are taken "nearest the trigger first". The
build takes them in the assessment's order, which inside one state is net return at the first target, then entry
closeness. Section 3 of this design says the queue adds no order of its own, and the build follows that. It only
matters when the ceiling cuts the waiting section (23 Nov: 67 of 140 queued). Changing it means changing the approved
22 Nov order for waiting names, which is ACK's call.
**Decided by ACK on 25 Nov 2026: keep the assessment order.** T3 is read as "all tradeable, then waiting in the
assessment's order, up to the ceiling". No code change.

**Tests.** One file per process, failures counted: 16 Lane B test files and the two macro context test files, 353
passed, 0 failed. New: 9 in `test_laneb_triage_assessment.py`, 5 in `test_laneb_triage_from_lab.py`, 4 in
`test_laneb_check_triage.py`. The assessment and check tests were seen failing before the code; the five prefill tests
were written before the code but first run after it.

**Replay** (temp folder only):

| | 23 Nov (22 Nov backup, with inventory) | 25 Nov (live assessment, no inventory) |
|---|---|---|
| TRADEABLE queued | 113 | 45 |
| WAITING queued | 67 (73 over the ceiling) | 123 |
| NOT_QUEUED | 330 | 346 |
| Queue batches | 7 | 7 |
| Names with no liquid contract in the queue | 0 | 0 |

25 Nov: the queue file is in the assessment's order; 129 queued names come from outside Lab batches 1 to 4, six of them
tradeable. Queue prefills for batches 1 to 3 were built against the live hand-off: 30, 15 and 30 rows, and every row's
Lab contract, Lab rank and target match `handoff.csv`.

**Not yet done.** No queue file exists in the live `handoff\lab_2026-11-25` folder, `avs_day.ps1 packs -Queue N` has
not been run, and no chat has triaged a queue batch. The quote inventory (T4) is not restored.

## 9. Quote inventory received, and its scope carried onto the row (25 Nov 2026, nothing committed)

Codex delivered the both-side quote inventory for run `20261124_231958`
(`Documents\Codex\2026-07-24\a\EVENING_QUOTE_INVENTORY_20261125\CLAUDE_QUOTE_INVENTORY_DELIVERY_CONTRACT.json`). The file
is in the run's Lab folder and Lane B finds it with no code change. This closes T4 for this run; Codex's evening hook
that writes it every run is in the working checkout and its release approval is separate.

With the inventory, 25 Nov has 100 tradeable names (45 without it) and 259 with no liquid contract (314 without it).
The queue holds 100 tradeable and 80 waiting names; 43 waiting names are over the ceiling.

Codex's contract says a ticker with no source record, or a truncated side, means alternatives were not all observed,
and Lane B's reader was dropping those states. ACK approved carrying them on 25 Nov 2026 ("Yes, build it"). Built in
`triage_assessment.py` only:

- `read_inventory` keeps the record state and each side's state and truncation flag.
- New column `ta_inventory_scope` on the assessment and the queue: `AS_RECORDED`, `SIDE_TRUNCATED`,
  `SOURCE_RECORD_MISSING`, `SIDE_NOT_RECORDED`, `NOT_IN_INVENTORY` or `NOT_PUBLISHED`, with a sentence in `ta_notes`.
- The queue reason for a no-liquid name whose alternatives were not all observed says so and ends "(no liquid contract
  is not established)". The queue page lists those names.

It is a label. The state, the chosen contract, the order and the queue place do not change.

Tests: seven new business-rule tests, seen failing first; `test_laneb_triage_assessment.py` 35 passed. The prefill,
triage check, trade preparation, selection and multiple matrix test files pass unchanged (53, 21, 26, 17, 16).

Replay on the live inventory (temp folder only): scope `AS_RECORDED` 460, `SIDE_TRUNCATED` 31, `SOURCE_RECORD_MISSING`
23 of 514. States are the same as before the change. No liquid contract is not established for 33 of the 259 names
listed with none (18 with no source record, 15 with a truncated side).

Not done: `ta_inventory_scope` is not a column on the triage prefill; the sentence reaches the prefill through
`ta_notes`. The live `handoff\lab_2026-11-25` assessment and queue have not been rebuilt with the inventory.

## 10. Pack readiness reported for queue batches (25 Nov 2026, nothing committed)

After ACK built packs for queue batches 1 to 4, `avs_day.ps1` still printed "Packs ready for batches: none". The line
described Lab batches (by Lab rank), not queue batches. ACK approved the fix on 25 Nov 2026 ("Yes, fix it").

Built in `avs_day.ps1` only:

- New context keys `packs_ready_queue_batches` and `packs_missing_queue`, read from `triage_queue_<session>.csv`. Both
  are null when no queue is written.
- The `status` and `packs` steps print the queue answer on its own line, and the old lines now say "Lab batch".

`packs_ready`, `packs_ready_batches` and `packs_missing` keep their meaning (Lab batches); `packs_ready` is still the
Lab batch 1 answer that the scheduled triage reads.

Checked on the live 25 Nov folder with `avs_day.ps1 status`: queue batches 1, 2, 3, 4 ready; q5, q6 and q7 (waiting)
have 30, 30 and 20 names without a pack. No automated test: the script has none.
