# Codex-only candidate — 29 November 2026

Status: isolated candidate on `integration/codex-independent-20261129`, NOT activated or committed. Parent: `efccffac2be28b5777864bce31b37aef308f73b2`.

ACK scope: assess overlaps first; implement independent Codex fixes; Claude commits his own fixes. No providers, pipeline rerun, live-store writes, scheduler enablement or Lane B changes.

## Included

1. Preserve parent fixes: Phantom assessment identity/equivalence (`5566e53`), accepted FULL packet without retired sidecar remerges (`efccffa`), assessed Greek readers and blocked promotion authority.
2. New Phantom performance repair: assessment-driven CROSS JOIN prevents the raw-history-first plan; reuse qualified history rather than reading it twice. Compact date/symbol/IV tuples and an ordered merge avoid retaining/sorting full dictionaries. The original assessment/valuation source and calculation identity are unchanged. No sampling or narrower historical coverage.
3. New append-only scorer timings: input, index, candidate capture, history preload with per-ticker timings/progress, row scoring, prediction capture, shadow work and output writes. Parent timeout receipt points to the last durable checkpoint instead of guessing that coverage is missing. Deadline remains 1,200 seconds.
4. Codex-only task hunks from `0634aca`, extracted from its recorded `task_only.patch`, NOT wholesale file snapshots: uncapped observed inventory, OCC expiry evidence, measured median-IV/publication fields and display-only volatility disclosures. Preserve the parent Lab card/Evening wiring; add the display block rather than replacing the card renderer. No saved refresh or audit is executed against live data.
5. Logic/test hunks from `8d8a768`: exact SPY/QQQ GEX-to-IV finalisation and targeted queue draining; existing conflicts/vendor protection retained. No finalisation called on live stores during this task.
6. Runtime-source/lock/test hunks from `2bde2cb`: explicit pinned GARCH requirements and required real-fit tests. No installation or runtime binding change; tests use the already reviewed staged runtime.
7. Recover the previously untracked Codex weekly daily-price helper/tests from `unified_release_20261128`, with its narrow weekly integration and five-line opt-in canonical `preserve_existing` guard. Default ingest behaviour stays unchanged. Read-only plans reconcile daily prices independently; paid requests still require an explicit session/cap/evidence directory. No weekly refresh or provider access executed here.
8. Codex watchlist/spread-display foundation from `b04d440`: per-row research screening reasons/restrictions and exact saved bid/ask/spread disclosures, automatic saved counts, stale-response protection and handoff fields. Preserves published trading verdicts and has no entry authority. Required to avoid dropping those already approved Lab fixes from this older release base. Offline DOM/fixture tests only; no live Lab publication.

## Deferred / not imported

- Claude IV F1–F8, quote handling and skew-score changes (`6d91a4a`), newer reads (`ece266f`), all Lane B trade/card/triage changes and any live-only Discovery/EOD ranking changes. Do not import these through the mixed `0634aca` snapshots. This candidate intentionally retains the parent's quote/scoring behaviour until Claude's package is reconciled separately.
- Macro FULL/v3/board successor reconciliation: `188a52f`, `40b98b3`, `dc8a244`, `3082ae4`, and the macro presentation hunks from `8d8a768`/`72d1d4d` are not overlaid here. They depend on a broader macro foundation and overlap the current live board. Those already-built/live board fixes must be retained in the eventual cumulative release, not replaced by older candidate templates. No macro build/publication pointer is changed here.
- Whole `64b949d`/REL-01 merge: contains committed Claude/Lane B successors; not blindly imported under the Codex-only instruction.
- Saved-data refresh adapters for Lane B and historical generated receipts are not copied into this candidate.

## Verification and limitations

Final evidence root: `C:\Users\ACKVerissimo\Documents\Codex\2026-07-24\a\PHANTOM_HISTORY_FULL_SAVED_20261129_V2`. Initial long-path fixture failure and interrupted pre-compaction benchmark remain separately preserved under the original evidence root; neither is claimed as a pass.

- Full saved input: run `20261129_084159`, session 27 November, every candidate retained. Live SQLite connections are `mode=ro` and `query_only=ON`; network denied. Outputs go only to the evidence root.
- Compare IV-history observations/order, latest eligible chains, coverage and every score field with frozen-parent logic. Reference parity pins only its assessment JOIN order to avoid deliberately repeating the pathological scan; its timing is NOT an old-runtime benchmark.
- Final focused Python suite, JS checks and full replay receipts must be read before acceptance. Do not count Windows long-path fixture failures as product failures or passes; corrected short-path reruns retain original diagnostics.
- A saved replay is not a production run. Stage wiring, prospective shadow capture and write behaviour also have offline fixture tests. End-to-end production closure remains AWAITING_RUN.
- No activation, push, tag or production readiness claim until the exact included/deferred scope and final evidence are reviewed.

## Final saved-data verification — 29 November

- Full input: 2,783 rows / 2,783 tickers; all 2,783 score dictionaries, historical IV sequences, latest eligible chains and coverage records exactly equal the frozen reference. Zero mismatches. Source input SHA256: `1b335bd04d3fae7d91444883b1ed8c3039e235e0df0a75446a19c95adde7bf77`.
- Candidate history load 733.501402s; scoring 13.712522s; combined 747.213924s (12m27s), below the unchanged 1,200-second limit. Reference parity pass took 1,410.756030s; its plan was pinned for semantic comparison, so it is not a cold/old-runtime speed benchmark.
- Separately, private prediction capture covered all 2,783 rows in 3.264189s; copied-ledger shadow work took 16.049322s, captured all 2,783 candidates / 16,698 forecast cells with no remainder/errors. All 2,442 prior outcome cells stayed `UNASSESSED_ENTRY`; training pool remained absent. Test forecasts are NOT production evidence or promotion validation. The original candidate clock was preserved; test prediction publication uses the actual replay clock, not a recovered production clock.
- Final scoped suite: 315 regular passes plus 9 subtests (324 JUnit cases), zero failures/errors/skips. Seven frontend harnesses pass. Initial interrupted/failed test receipts remain preserved and are not counted as successful runs.
- Live SQLite read connections were query-only, total source changes zero, DB/WAL metadata/header hashes unchanged; original shared shadow-ledger hashes unchanged. Assessment/valuation owner, compatibility receipt, promotion policy and governed constants match the active parent. Active release remains `efccffa`, tracked-clean.
- Acceptance/source hashes: `PHANTOM_HISTORY_FULL_SAVED_20261129_V2/ACCEPTANCE_FINAL.json` in the evidence root's parent. No source deployment, live Lab republish, providers, pipeline rerun, commit, push, tag or scheduler change performed.

This is a tested **Codex-only independent candidate**, not an all-branches production release. Deferred packages above still require reconciliation. Production closure remains **AWAITING_RUN**.
