# Active Macro research intake — 30 November 2026

The first manual Macro Inputs attempt on release 79eb5b9 stopped before
GEX/providers or paid analysis: the legacy pickup still demanded provenance
for the retired USMI original. The retirement policy already names News
Narrative and Event Calendar as the active replacements. The FULL builder
also retained an unconditional three-legacy-receipt check.

Repair: the delivery boundary receives and validates the two active v3
archives before any dependent provider work; missing, rejected, changed,
path-mismatched, wrong-contract or future-dated archives fail closed. Existing
retired files and receipts are preserved and not re-consumed. Exact active
hashes are rechecked during FULL payload capture and published in its source
manifest. Original source clocks and provenance limitations remain explicit.
Stale retained research is labelled, never made fresh by pickup. Real market
freshness failures remain blocking. Archival roots without retirement policy
retain the legacy interface.

The health label now distinguishes RETIRED feeds from missing required feeds;
it retains active-source staleness warnings and all unrelated failures. Macro
remains advisory. FULL, budgets, timing, fail-closed market freshness, disabled
schedules, Phantom promotion block, Lane B and ticker scoring are unchanged.

Tests: 90 saved-data tests PASS in ACTIVE_FEEDS_FINAL.xml, including actual
builder publication for active-v3 and legacy modes, rejection/tampering/future
clock cases and health warnings. Network and production writes were denied in
the private test view. First live attempt: PREFLIGHT_ONLY, zero API charges;
the failed receipt/log is retained. Resumed run outcome is recorded externally,
not assumed from offline passes. No Evening pipeline or cleanup authorized.

Evidence: C:\Users\ACKVerissimo\Documents\Codex\2026-07-24\a\MACRO_LAB_UNIFIED_20261129
and logs\scheduled\macro_inputs_offsession_20261129_235948.
