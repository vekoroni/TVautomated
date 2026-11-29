# Codex-only source publication — 29 November 2026

Publication branch: `fix/codex-tested-20261129`. Public parent: `ced4c84` (`origin/fix/phantom-greek-completion-e2e-20261128`). No merge, tag, activation, providers or pipeline run is authorised by this source publication.

## Why a clean export

The tested candidate is `integration/codex-independent-20261129`, based on private release `efccffa`. Its ancestry includes two unpublished Claude/Lane B commits (`bb3c53e`, `01b00d9`). They are NOT parents of this publication branch. Five private Lane B/data paths are excluded entirely. Existing public Lane B source stays byte-for-byte at the public parent.

The export includes the tested Codex changes plus the already-tested Codex handoff/disclosure and assessment/feed-lifecycle dependencies required to make the same source work on the public parent. It does not carry wholesale release histories, generated receipts, runtime data, backups or private Lane B code.

Runtime source matches the tested candidate after line-ending normalisation. One test points to public `ced4c84` instead of private `568953d`; both contain the identical pre-fix assessment blob SHA256 `f4c996b5acd9e4c7ee385380a3107565920ab37707bfdd0f4adfa74b120ced57`. No test assertion was weakened.

The parent valuer-inventory test also had a stale expectation that `max_recorded=1` truncates observations. It now asserts the approved `ALL_OBSERVED_CONTRACTS` policy retains three distinct contracts, and an additional case asserts repeated observations are not silently discarded. Runtime policy is unchanged from the tested candidate.

## Evidence

- Candidate full saved run: 2,783/2,783 exact score/history/coverage matches, zero mismatches; history+scoring 747.213924 seconds. No source DB writes, DB/WAL metadata/header hashes unchanged.
- Candidate scoped suite: 315 passes + 9 subtests; seven frontend harnesses pass. Private capture/shadow replay completed with no remainder. All 2,442 prior entry cases remain unassessed; no promotion validation is claimed.
- Clean-export tests: see `audit/fix_receipts/CODEX_TESTED_20261129.json` for the final result and exact scope list. The earlier injected-Git-environment failure and runner import-context failure are retained as diagnostic receipts, not counted as passes. Final test context denies network, pins imports to this worktree and disables app-injected Git overrides only in the test child. Credentials, repository config and runtime bindings remain unchanged.
- Final clean export: **438 tests + 9 subtests (447 JUnit cases), zero failures/errors/skips; eight frontend harnesses PASS**. The pre-correction stale inventory-test receipt is also retained separately. No production code changed during test-portability corrections.
- No runtime, provider or pipeline needs to be rerun to publish this source. Full saved replay evidence applies through runtime source hash equivalence; no new cold-cache or end-to-end production timing claim is made.

## Boundaries

Promotions remain blocked. All nine AVSHUNTER scheduled tasks were observed Disabled and macro publication mode FULL. No scheduler or budget file is changed. Macro successor foundations and Claude's IV/Lane B packages remain deferred as documented in `CODEX_RECONCILIATION_CANDIDATE_20261129.md`.

This branch is source publication only. The existing production release and Lab/data publications remain untouched. Production integration/activation and future run evidence are still pending; do not label the fixes production-closed.

## Commit audit line

`2026-11-29 | Codex | fix/codex-tested-20261129 | SELF | CODEX-TESTED-PUBLICATION | Publish tested Codex-only source and required Codex dependencies, excluding private Claude ancestry and all data paths | files: audit/fix_receipts/CODEX_TESTED_20261129.json | tests: final receipt | run_evidence: AWAITING_RUN; offline full saved replay PASS | receipt: audit/fix_receipts/CODEX_TESTED_20261129.json | merged: no`

SELF means the commit containing this record. The shared documentation log receives the resolved SHA after the commit is created; no runtime data or Lane B source is modified by that append.
