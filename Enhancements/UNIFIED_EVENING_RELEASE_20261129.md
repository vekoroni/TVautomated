# Unified Evening release — 29 November 2026

## Identity and authority

This is a cumulative repair of the existing `claude/release-ivfixes-20261129`
release at `C:\Users\ACKVerissimo\AVSHUNTER-release-20261129`, based on merge
`7f980d5` (Codex `132643d` plus Claude `ece266f`). It is not another independently
activated patch checkout. SELF is the commit containing this document; the
external deployment receipt records its resolved SHA and tested raw file hashes.
No push, merge to main, providers, paid analysis or pipeline run was performed.

Phantom promotions and score bonuses remain blocked. Macro publication stays
FULL. All nine AVSHUNTER scheduled tasks remain Disabled. No Lane B source,
contract-selection policy, historical snapshot or live database is changed.

## Repairs included

- Revalidate legacy canonical chain caches at the Options Intelligence read
  boundary. Old half-ask marks on zero bids are unavailable, including when ask
  is missing or zero. Invalid/crossed quotes have no usable derived mark.
  Archived raw captures remain untouched. The derived frame carries
  `SAVED_TOP_OF_BOOK_REVALIDATION_V1` and retains source quote clocks.
- Reject invalid/crossed spreads before the positive-bid/ask success branch.
  A crossed previous quote is not retained as a last valid two-sided quote.
- Publish both +20% and +30% evidence for each XNYS horizon 1 through 20, plus
  the exact owned `planned_hold_sessions` when above 20. Never substitute target
  arrival, expiry or an arbitrary cap for planned hold. Missing/invalid hold is
  explicitly labelled; contract expiry truncation remains explicit. No expiry
  selection or Lane B decision change. Version: `DAILY_1_20_PLUS_PLANNED_HOLD_V1`.
- Reconnect shadow capture to the existing `data/phantom/shadow_profit` ledger;
  no migration, copying into live data, or rewriting historical packets.
- Account for the actual per-candidate cell count in the bounded-work guard.
  The local capture ceiling is 200,000 cells / 300 seconds, not a provider budget.
  The 1,200-second Phantom scoring timeout is unchanged. Remaining work stays
  explicit and cannot be reported as success.
- Bind this release's `venv` to the existing tested runtime at
  `C:\Users\ACKVerissimo\Documents\Codex\2026-07-24\a\unified_garch_runtime_20261128`.
  Verified arch 8.0.0, statsmodels 0.14.6, patsy 1.0.2. The original live venv and
  installed packages are unchanged; no download/install was performed.
- Repair assurance scans to inspect tracked production sources rather than
  recursively traversing junctioned live data. Update stale crossed-mark and
  six-checkpoint expectations; retain mandatory quote/clock/authority assertions.

## Offline evidence

Evidence root:
`C:\Users\ACKVerissimo\Documents\Codex\2026-07-24\a\RELEASE_UNIFIED_SAVED_20261129`.

- Final combined suite: **572 passed, 32 subtests passed, 2 skipped**, one
  explicitly approved deferred G9 failure. 37 Python test files. JUnit:
  `..\RELEASE_READY_final_combined\COMBINED.xml`.
- Eight saved frontend harnesses passed (`JS_FINAL.json`).
- Every available Friday 27 November canonical chain replayed: **2,667 chains,
  714,365 rows, zero errors**. There were 185,099 legacy positive mids on zero-bid
  rows; 192,444 marks changed in the private derived view in total. Twelve rows
  were classified INVALID; 521,921 were two-sided. Bid/ask, vendor IV/Greeks,
  quote clocks and source capture hashes were verified unchanged. This proves
  all available captures were assessed, not universal roster coverage.
- Full saved run `20261129_084159`: **2,783 candidates / 114,930 forecast cells**,
  zero remaining candidates/errors; 3,610 cells use longer published holds.
  Each daily 1-20 horizon has 5,566 cells. Private copied-ledger replay only;
  new replay records use actual replay time, not a fictitious historical forecast.
- All 2,442 old entry cases remain explicitly UNASSESSED_ENTRY; no training
  observations or probabilities were invented. Long holds, including extreme
  saved values, are not silently capped or interpreted as contract suitability.
- Previously fully replayed Phantom engine/database source is byte-equivalent
  to the tested Codex publication: prior 2,783-row exact score/history/coverage
  parity proof remains applicable. This is not an assertion that Claude's
  intended quote/skew corrections leave every downstream rank unchanged.
- Preservation proof: 64 release Lane B files, 84 live Lane B source/config
  files, and four live database/WAL files unchanged during final verification.
  No source data writes or provider calls. See PROTECTION_BEFORE/AFTER.json.

The failed initial cache replay is retained as INITIAL_FAILED_CACHE_REPLAY.json;
it exposed the additional zero-bid/missing-or-zero-ask defect. It is not counted
as a pass. The final replay passed after that defect was repaired.

## ACK-approved Lane B deferral

ACK explicitly approved deploying Evening with the existing Lane B governance
issue deferred. G9 remains failing and visible: it flags `trade_prep.implied_vol`,
the target-odds function and three test names. The IV inversion is in Lane B,
which Evening does not execute. No allowlist, guard weakening or Lane B edit is
made. Claude owns its resolution. This release is not a clean pass of G9.

The two MSI skips are pre-existing explicit unavailable/not-implemented audit
cases; they are not counted as passes or implemented features.

## Deployment boundary and manual use

This pins the merged **Evening runtime**. It does not replace the currently
deployed macro board, switch the Lab web service, alter scheduler actions, or
incorporate the unapproved live-only Discovery/EOD ranking edits. Existing
standalone macro/board successor work is preserved in place, not overwritten by
this release's older standalone macro sources. This is not approval to run a
macro build from this tree. A separate whole-application source reconciliation
must explicitly include those successors before switching the macro service.

The old direct command from the live root does not automatically redirect.
When ACK separately decides to start Evening, use this exact release and venv:

```powershell
Set-Location "C:\Users\ACKVerissimo\AVSHUNTER-release-20261129"; & "C:\Users\ACKVerissimo\AVSHUNTER-release-20261129\venv\Scripts\python.exe" "C:\Users\ACKVerissimo\AVSHUNTER-release-20261129\intelligent_orchestrator.py" --evening
```

That command **starts the pipeline**; it was not executed during deployment.
The completed earlier run remains an old-code historical snapshot. Deployment
does not relabel it or manufacture a successful original Phantom publication.
Controlled production run evidence remains AWAITING_RUN, separately from the
completed offline acceptance and deployment. No rerun is initiated here.

Rollback is code-selection only: retain this release and all data; select the
previous `production-phantom-assessed-20261128` source with its previous runtime
only after ACK approval. No data rollback, checkout/reset or deletion is needed.

## Change-log entry

2026-11-29 | SELF | cumulative Evening release based on 7f980d5 | repair cached
quote qualification, invalid spreads, daily/planned-hold shadow clocks and
durable-ledger/runtime bindings | 572 + 32 subtests PASS, eight frontend harnesses
PASS; two explicit skips; G9 deferred by ACK | saved all-chain and full-candidate
replays PASS | promotions blocked, schedules disabled | production run AWAITING_RUN.

## 29 November dated superseding note — approved Macro/Lab reconciliation

The standalone Macro/Lab deferral above describes the earlier f0620aa release.
It is superseded by `MACRO_LAB_RECONCILIATION_20261129.md`: approved Macro/Lab
sources are now reconciled into this same cumulative release. ACK retained the
existing timing/fail-closed freshness policy and approved the Lab-only service
switch after tests. No saved facts, Lane B decisions or ticker scoring changed.
No Macro build or pipeline was run. Controlled production evidence remains
AWAITING_RUN; promotions blocked and schedules disabled.
