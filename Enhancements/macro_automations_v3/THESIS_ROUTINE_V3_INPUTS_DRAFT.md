# Daily macro thesis routine: switch to the v3 inputs (DRAFT for ACK)

Routine `trig_0118y1BTFNpNyBcimGxy2VJM` ("AVSHUNTER daily quant macro thesis"). Drafted 30 Nov 2026. **APPLIED 30 Nov 2026 21:24Z**: ACK approved and pasted the prompt in the Claude app. The stored prompt matches `THESIS_ROUTINE_PROMPT_v3_20261130.txt` exactly; the previous prompt is kept in `THESIS_ROUTINE_PROMPT_pre_v3_backup_20261130.txt`. Schedule is now 08:00 Europe/London on weekdays.

## Why

On 30 Nov 07:47Z the thesis skipped at its Step 1 freshness gate. The gate still requires `avshunter_macro_enrichment_delta.json` and `avshunter_us_money_index.json` to be newer than the last thesis. Both feeds are retired: the builder records `extras.research_feed_lifecycle = {mode: ACTIVE_V3, retired: [usmi, news, events]}`, and `macro_intelligence_latest.json` reports `us_money_index_available: false`. As written, the gate will skip every morning. The last thesis written is `thesis/macro_thesis_2026-11-27.md`.

## File review: what is in `dropbox\macro` now (30 Nov)

| File | Kind | As of | Use in thesis |
|---|---|---|---|
| `macro_intelligence_latest.json` | Measured contract (builder `avshunter_macro_module_v2_7`, FULL build, 33 inputs, `files_missing: []`) | 30 Nov 14:48Z | **Core.** Freshness gate anchor |
| `macro_input_manifest_latest.json` | Provenance ledger (sha256, batches, `capture_coherence`) | 30 Nov 14:49Z | **Core.** Gate corroboration |
| `bond_macro_state.json` | Measured (curve, ZN, credit, auction) | 30 Nov 14:48Z | **Core** |
| `auction_calendar.csv` | Measured schedule (empty on non-auction days) | 30 Nov | Keep (mtime only) |
| `avshunter_news_narrative_<ts>.json` (newest) | LLM, v3 contract: developments with source counts, event guards, candidate tickers, ranked scenarios incl. stand-aside, ETF expressions | 30 Nov 13:49Z | **New, replaces USMI + enrichment delta** |
| `avshunter_event_calendar_<ts>.json` (newest) | LLM, v3 contract: releases, consensus, central banks, Fed speak. US actuals are null by design | 30 Nov 14:03Z | **New, replaces `economic_events_latest.json`** |
| `macro_narrative_input.json` | LLM synthesis draft by the builder from our measured sheet (`RESEARCH_DRAFT`) | 30 Nov 14:52Z | **New.** Read as a peer view and label it as such; do not re-author it |
| `Archive\*` (old USMI, enrichment, events) | Retired | ≤ 28 Nov | Do not read |

## Retired content: does anything earn a way back? (no duplication)

| Retired section | Now covered by | Bring back? |
|---|---|---|
| USMI `cross_asset`, `risk_off_confirmation_matrix`, `leadership` | Measured: `macro_intelligence_latest` extras (rates, credit, volatility, fx, gex, sector_rotation, conflict_flags, risk_signals) + `bond_macro_state`. The USMI versions were GPT copies of the same series (27 Nov: measured wins) | No, duplicate |
| USMI `options_monetisation` | Last packet had empty priority lists; v3 forbids LLM scores | No, no value |
| USMI `timeline_since_monday` | The thesis series itself (Step 3 continuity) | No, duplicate |
| USMI `forward_triggers`, `geopolitical_escalation`, `hormuz_flow` | v3 news `narrative.scenarios` (evidence for/against, disproof), `event_guards`, `unmeasured_context.geopolitical_assessment` | No, duplicate |
| Enrichment `theme_deltas`, `event_guard_deltas` | v3 `developments` (stable IDs, status, independent source count) + `event_guards`. The last packet's themes were tagged `HISTORICAL_LINEAGE_ONLY` | No, duplicate and weaker |
| Enrichment `macro_exposure_index_build` (ticker role map) | v3 `candidate_tickers` (direction hypothesis, linked items) + `developments[].affected` + `etf_expressions` | No, duplicate |
| Old events file: **US actual values** | v3 calendar sends US actuals as null (AVSHUNTER measures them). FRED covers BLS/BEA/Census releases; **ISM, Chicago PMI, Conference Board and other private surveys have no measured source** | **Gap, but do not revive the old file.** Thesis Step 2.5 checks released HIGH-importance US actuals on the web, labelled EXTERNAL. File a measured-source request |

## Replacement text for the routine prompt

### CONTEXT, replaces the "five live source files" and "sixth, supplementary source" bullets

- Read these files in `dropbox\macro` (ignore `Archive` and anything with "old" in its name; if a new file appears that is not on this list, read it and mention it):
  - **Measured core:**
    - `macro_intelligence_latest.json`: the canonical contract. Its extras include rates, credit, volatility, fx, gex, horizon_routing, execution_rules, put_gate, futures_bias, conflict_flags, research_feed_lifecycle, research_source_manifest and `_builder_metadata`.
    - `bond_macro_state.json`.
    - `auction_calendar.csv`.
    - `macro_input_manifest_latest.json`.
  - **Research feeds (LLM, advisory):**
    - The newest `avshunter_news_narrative_<YYYYMMDDTHHMMSSZ>.json` and the newest `avshunter_event_calendar_<YYYYMMDDTHHMMSSZ>.json`, chosen by `generated_at_utc`.
    - `macro_narrative_input.json`: the builder's own LLM synthesis from our measured sheet. Label it exactly that way, and never count it as independent confirmation of the measured files it was built from.
- The US Money Index, the enrichment delta and `economic_events_latest.json` are retired (`research_feed_lifecycle.retired`). Their absence is expected, not a defect.
- Measured wins. The v3 contracts forbid GPT from sending values AVSHUNTER measures. If a research file states such a number anyway, quote the measured value and flag the research file.

### STEP 1, replaces (a) to (d)

(a) Read the last thesis's SOURCE BUILD line: `macro_intelligence_latest.json` report_date + `_builder_metadata.built_at`, the manifest id, and the run_id of each research feed.

(b) **Gate, measured core only.** The run proceeds only if `_builder_metadata.built_at` is later than the reference and `macro_input_manifest_latest.json` `capture_coherence.status` is `COHERENT_SINGLE_CAPTURE` with `missing: []`. Otherwise skip, as in the old (d).

(c) **Research feeds never block** (fresh or flagged).
- For each v3 feed, compare the newest file in the folder with `extras.research_source_manifest.<feed>.sha256` and `generated_at_utc`.
  - If they match, say "consumed by this build".
  - If the folder holds a newer file than the build consumed, read it, report it as NOT YET IN THE BUILD with the time gap, and treat its items as unincorporated in Step 2.6.
- If a feed's `generated_at_utc` is before the last completed US cash session, flag it STALE at the top of the note with its age.

(d) Keep the existing intraday-build and weekend notes (the old c2 and e), keyed to the measured core.

### STEP 2, edits

Replace the USMI and enrichment cross-checks with these:
- Check that the v3 developments do not contradict measured series.
- Check that the event calendar's consensus figures and release times are internally consistent.
- Check that `macro_narrative_input.json` agrees with the measured `regime_state` and `dir_bias`. Report any disagreement, and do not resolve it in favour of the draft.

### STEP 2.5, addition

Always include as validation rows the actual values of released HIGH-importance US releases that have no FRED series (ISM, Chicago PMI, Conference Board and similar). Label them EXTERNAL.

### STEP 2.6, replaces the orphan-feed check

The v3 files are declared builder inputs (`files_used_by_key.v3_news_narrative`, `v3_event_calendar`), so the old orphan check is retired. The new check:
- Take every `developments[]` and `releases[]` item first reported or released after the build's `built_at`, plus any item from a newer file the build did not consume.
- Report each one as NOT YET IN THE BUILD, with the time gap. The near-miss rule (b2) still applies.

### GOVERNANCE, kept

Unchanged:
- The research feeds are advisory.
- `etf_expressions` and `candidate_tickers` are hypotheses to review, never a recommendation.
- Rule 6 applies.
