# Macro and Lab reconciliation — 29 November 2026

## Identity and boundary

This extends the same cumulative release at
`C:\Users\ACKVerissimo\AVSHUNTER-release-20261129`, branch
`claude/release-ivfixes-20261129`, parent `f0620aa01f1fe35c46b2e86a146ffcfd867144df`.
Final identity is recorded in the external acceptance receipt. No push, tag,
merge to main, providers, paid analysis or pipeline run. ACK approved switching
only the Lab service after tests, using the same URL and canonical data.
Offline deployment acceptance does not replace controlled-run evidence:
production closure remains **AWAITING_RUN**.

## Included

- FULL narrative / ETF playbook handoff, operating cycle, governed authoring,
  evidence, driver reconciliation, scoring journals and readers from
  `40b98b3` / `188a52f` / `00ea11a`.
- Tested Macro runtime, FRED ownership, intake, bounded prompt projection,
  closed-market/session policies and safe delivery from `72d1d4d`.
- Latest readable board, dollar evidence, v3 News/Event intake, clocks,
  health/limitations and Lab lane/contract displays from `3082ae4` and parents.
  Retired USMI/legacy feeds are not reinstated as mandatory v3 inputs.
- Saved manual basket and exports: exact run/revision/row/contract identity;
  canonical data-owner resolution prevents an empty release-local basket.
- Additive Lab projection merge: all ten restored monitoring, reassessment and
  score-provenance fields survive alongside newer saved-ladder/strategy fields.
- Completion-clock repair: capture VIX/ETF inputs once, reclassify the same
  observations at completion, pin the CBOE reference, preserve source timestamps
  and reject genuinely future quotes. No second provider request.
- Required measured-data and read-only Tastytrade futures transport sources;
  no live provider invocation or scheduler installer execution.

Exact named files and final raw/LF SHA256 hashes are in the external
`MACRO_LAB_UNIFIED_20261129\FINAL_SOURCE_SCOPE.json`. Test fixtures are immutable
saved test inputs. Private current-market replay captures are not committed.

## Policies retained; exclusions

ACK selected **existing safeguards**, not the permissive anytime/degraded
runner. `$waitsPastGuard`, calendar/time guards and freshness success code
**0 only** remain. Delivery contention is DEFERRED. FULL, budgets, schedule
configuration and raw-byte governance fingerprints remain. Old one-off budget
and payload exceptions do not renew. Event provenance keeps accepted-source
SHA256. The compatibility adapter keeps strict guards and delegates to the
shared valuer; it is not a second pricer. Macro stays advisory, unknown authored
values stay unknown, Phantom promotions stay blocked and schedules disabled.

Lane B source/decisions, expiry selection, ticker scoring/ranking/universe,
Discovery/EOD live-only edits, production data, raw/vendor captures and
historical snapshots are unchanged. Uncommitted provenance/fingerprint
deletions and Claude's permissive Macro runner are excluded. The prior
ACK-approved G9 Lane B governance deferral remains visible, **not a pass**.

## Offline acceptance and preserved publication

Evidence root:
`C:\Users\ACKVerissimo\Documents\Codex\2026-07-24\a\MACRO_LAB_UNIFIED_20261129`.

- Final Python result: `PYTHON_ACCEPTED.xml`; tests run network-denied in a
  source-only private view with live writes denied. Two uncaptured Tastytrade
  fixtures are explicit unverified skips, not passes.
- Final counts: **1,780 passed, two explicit skips** (424.36 seconds), plus
  **52 producer regression tests passed** (13.33 seconds). No remaining
  failure in these reconciliation suites; prior G9 deferral is separate.
- Fifteen JavaScript harnesses PASS (`JS_TESTS.json`).
- Twelve board tabs, three horizons, **36 cases**, identical values/warnings,
  **20 identical CSV exports**, no script errors/external requests (`BROWSER.json`).
  Historical 22-export counts belong to a different publication.
- All **2,783** saved card vectors and verdict/rank/clock/contract fields
  preserved (`SAVED_READERS.json`); board/context/basket GET routes HTTP 200.
  Existing board bytes and publication identity unchanged.
- Before/after proof: 174 protected source/publication hashes and eight DB/WAL
  metadata records. Shared-log documentation append is recorded separately.

Earlier failed attempts remain retained. Missing dependencies and stale test
contracts were repaired without weakening source binding, current retirement
policy or unknown-evidence handling. A negative provenance-rebinding test stays
mandatory. No fabricated historical data or relabelled historical run.

## Lab-only switch and rollback

After tests and local commit: restart only the identified Lab process tree,
hidden, on `http://localhost:5002`, from this release's bound runtime. Verify
actual HTTP routes, run/revision, board SHA/publication and tabs/exports;
record actual processes and commit in `LAB_SERVICE_SWITCH.json`.
No Macro Inputs or Evening execution. Existing task actions remain disabled;
source-path reconciliation is required before any future enablement.

Rollback is code-selection only: stop the new Lab process tree and restart
the previous live-root Lab with its previous command. Never reset a checkout,
restore/delete data or enable a scheduler.

2026-11-29 | Codex | claude/release-ivfixes-20261129 | SELF | MACRO-LAB-UNIFIED |
reconcile approved Macro/Lab into cumulative release with safe timing/freshness |
offline tests plus saved-reader/browser evidence | production AWAITING_RUN.
