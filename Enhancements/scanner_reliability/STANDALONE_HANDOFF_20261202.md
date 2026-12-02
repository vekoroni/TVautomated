# Standalone evening options scanner — Codex producer handoff

Date: 2 December 2026. ACK approved the standalone route, quote/publication repairs,
saved-data handoff tests and a scanner-only commit/push on a separate branch.
No provider calls, pipeline run, deployment, scheduler change or Lane B code
change is part of this delivery.

## Operating route

The scanner runs **outside** `intelligent_orchestrator.py --evening`. It may reuse
an explicitly pinned saved Lab intelligence snapshot. It does not need to rerun
Discovery, Vanguard, Options Intelligence or Morning to produce research candidates.

`standalone scanner capture -> saved intelligence context -> shortlist.json + handoff.csv -> Claude Lane B -> ACK`

The integration is file-based, not a second pipeline. Existing Evening intake can
still read the scanner's compatibility manifest keys; its immutable `files` now
point at this capture rather than mutable latest CSVs. No orchestrator, Discovery,
Lab-control or Lab-projection source was changed for this standalone delivery.

The paid acquisition entry point remains `scripts/avshunter_universe_scanner.py`.
Its optional `--saved-intelligence` accepts a saved JSON book or CSV projection and
automatically produces the standalone handoff after capture. Acquisition bounds,
score weights and thresholds are unchanged. No recurring provider budget or
scheduled scanner execution has been authorised by this work. Do not run a paid
scan from this note without a separately approved access/budget step.

`scripts/build_scanner_shortlist.py` is a separate **saved-data-only** entry point:
it cannot acquire quotes or launch Evening. It accepts a verified new capture or
an explicitly identified legacy manifest/CSV import. Legacy imports remain
SAVED_REPLAY with RAW_CAPTURE_UNAVAILABLE and unassessed failed-attempt identities.
It never upgrades old quotes to observed provider truth or a new capture clock.

## Quote truth and publication

- Raw bid, ask and indicative mid remain separate; no midpoint +/-3% sides.
- Only positive, finite, ordered two-sided quotes enter executable arithmetic.
  Zero bid, missing sides, crossed, nonfinite and indicative-only quotes retain
  their evidence/reason but cannot become tradable nominations.
- Exact provider option symbol, quote provider/time, local observed time,
  request parameters and a decoded-response hash are carried where supplied.
  Missing currency, multiplier, deliverable and timestamps remain unknown.
- `updated` is requested in the existing bounded chain response; no extra request
  or wider chain is introduced. The hash basis is decoded provider JSON, **not**
  original HTTP bytes. The decoded raw response serialization is retained.
- Different provider identities are never deduplicated by ticker/strike/expiry.
- Successful, no-data and error attempts are collated. Failed chain interpretation
  retains its captured raw evidence. Failed observations are not forced into intake.
- Immutable `runs/<run_id>/` files include contracts, scoreboard, acquisition and
  capture evidence, even when empty. A writer lock prevents concurrent publication;
  duplicate run IDs fail instead of overwriting. Manifest/pointer publishes last.
  Interrupted packages remain evidence; stale locks are not silently broken.
- Synthetic output lives under `test/`, cannot advance production pointers/history,
  and does not initialize the production IV cache. Production capture loading
  rejects TEST manifests and verifies package/file hashes.

## Claude receiving contract

Schema: `scanner_standalone_handoff_v1`; JSON is the complete record. CSV has one
row per archived or new nomination and JSON-encoded `structure`, `option_risk`,
`context`, `morning` families. A receipt carries JSON/CSV hashes. Receivers must
require the completed receipt and validate both hashes; a partial directory is
not a completed handoff.

Identity and quotes are the **scanner nomination**, not a replacement for the Lab's
selected contract. `context.identity_comparison` is EXACT_MATCH, DIFFERENT,
AMBIGUOUS or UNKNOWN. Only an unambiguous exact identity receives
`option_risk.matched_saved_contract`; no valuation is copied across contracts.
Ticker-level saved thesis context stays explicitly labelled historical context.
Saved verdicts, scenario costs/IV stress and clocks are retained as recorded,
not recomputed or represented as a fresh forecast. CSV intelligence is a bounded
field projection linked to the original file/hash; missing revision stays unknown.

All rows have `execution_allowed=false`, `authority=ADVISORY_ONLY`,
`delivery_state=CONTEXT_ONLY`, `selection_disposition=UNASSESSED`. No row claims that
a selector considered, selected or rejected the nomination without its receipt.
Existing valid-quote score/rank logic was not retuned.

Readiness is EXCLUDED_INVALID_QUOTE, NEEDS_REFRESH, INCOMPLETE, or
REQUIRES_LANE_B_VALIDATION. These do not hide candidates or confer execution
permission. Quote age uses the existing scanner manifest rule, not a new scanner
threshold; Lane B still needs its own entry-time quote validation. Missing model
outcomes or exact-contract economics are not silently fabricated.

Claude must independently validate automatic receipt discovery, four-family
parsing, identity preservation, verdict preservation and card/export delivery.
That receiving-side wiring is **AWAITING_CLAUDE** and was not edited by Codex.

## Saved replay evidence and limitations

Evidence root:
`C:\Users\ACKVerissimo\Documents\Codex\2026-07-24\a\SCANNER_RELIABILITY_20261202`.

Offline checks (network denied, one test file per process): 49 passed, zero
failures/errors/skips: quote reliability 18; publication edges/CLI 12; existing
scanner evidence truth 8; standalone handoff 4; existing every-ticker intake 4;
existing whole-list daily scan 3. JUnit receipts are in the evidence root.
`saved_replay_release/report.json` records the final replay, input/source hashes,
limitations and exact JSON/CSV receipt paths for Claude. These are offline run
artifacts, not an authorised live scan or pipeline validation.

Source scanner run: 20261126_1137; 173 archived nominations across 91 tickers,
224 scored names. The preserved scanner log independently reports 235 attempts,
224 successes, 11 no-data, zero errors. The old CSVs do not identify the 11 failed
attempts; the replay labels that gap explicitly instead of guessing names.

The replay reads 2,785 rows from the saved 20261130_235559 Lab book CSV. It does
not run that pipeline. All explicit source files are hashed before and after and
must remain byte-identical. The 24 November completed-run archive is no longer in
the live runs folder; no claim is made that its missing fixture was tested.

Using one frozen scanner clock and the preserved pre-edit scorer, both scorers
produce 166 identical existing-field nominations from the archived shortlist.
All 173 archived nominations remain in the exported handoff. Seven are not
reproduced by either scorer: REGN call 1000, LUV call 42.5, ABNB call 160, MA call
660, XLU call 40 and XLP call 100 (all 15 January 2027), plus XLP call 95
(31 December 2026). Their original raw chain is absent, so historical full-chain
reproduction remains unverified; this is not represented as a repaired-scorer loss.

All 173 old nominations are NEEDS_REFRESH with UNKNOWN exact identity: the old
CSV has no provider option symbol, provider quote time or raw provider capture.
No live-ready shortlist or profitability validation is claimed from this archive.

## Release status

Published on branch `fix/standalone-scanner-reliability-20261202`, with only the
scanner source, tests, replay tool and scoped documentation. This commit is the
scanner change-log entry; the untracked shared log under Lane B/data is deliberately
not imported into the release. No merge, activation, scheduling or forward
validation is implied. SCN-05..08 IV methodology, short-data policy,
universe expansion and contract/outcome selection remain separate work. Lane B
decision/contract-selection logic remains Claude's responsibility. A fresh funded
scan and Claude's receiving-side acceptance are still needed for operational
end-to-end closure; neither is authorised or executed here.
