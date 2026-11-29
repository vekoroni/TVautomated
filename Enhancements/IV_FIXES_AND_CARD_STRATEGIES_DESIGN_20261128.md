# IV fixes and two trade strategies per card: design for ACK's approval

Prepared by Claude Code on 28 Nov 2026. **Design only: nothing is built.** It is built after ACK approves and after the Evening run, test first, in a worktree, and deployed with a backup.

Sources:
- ACK's request of 28 Nov 2026: "in the trade card we need a strategy for trading the current contract selected; we also need a second strategy for trading an OTM or ATM contract", using the OTM strategy from ACK's desktop chat (pasted into this session).
- `Enhancements/VOL_PRICING_SIDE_AWARE_REVIEW_20261128.md` (sections 3–9; on branch `claude/macro-ops-20261127`, commit `b2c994b`).
- The 26 Nov run, `data/output/runs/20261126_115830/options/contracts_tested_20261126_115830.jsonl`.

## 1. Business outcome

A human buying a long call or long put sees two complete trade plans on every card:
- **Strategy A** for the contract the pipeline selected.
- **Strategy B** for an OTM or ATM alternative chosen by side.

Each plan says what the contract costs this side (skew, wing, term structure), how it pays at the target if IV falls, and how to enter and exit. No invented price reaches either plan.

The desktop chat's logic, reduced to rules we can measure:
- **We are a long call / long put boutique.** Expensive puts are still bought; the question is how to buy them without paying the herd's insurance premium.
- **Skew is a cost to the buyer, not a direction signal.** The OTM put wing carries the insurance premium. The OTM call wing is usually the cheap side, because holders sell calls against stock. Squeeze and takeover names are the exception.
- **Near OTM, not far OTM.** Far-OTM contracts fit a small premium cap, but their theta and odds are poor for a 1–20 session hold.
- **Cheapest point on the curve.** In backwardation the front month is the dearest.
- **Crush test.** If the move arrives and IV falls back, does the option still pay?
- **Exit into the herd.** Sell puts into the IV spike. Sell calls into the call wall, not through it.

## 2. What the run already holds (measured, 26 Nov run)

**The selected contract is near the money.**

| Side | Names | Median abs(delta) | p10 to p90 | Median DTE |
|---|---|---|---|---|
| CALL | 938 | 0.50 | 0.39 to 0.68 | 50 |
| PUT | 1,001 | 0.51 | 0.39 to 0.70 | 50 |

So Strategy A is already an ATM plan for most names. Strategy B is a different contract in practice.

**The saved ladder covers both sides.** `available_contracts_both_sides` holds 224,436 thesis-side contracts with bid, ask, OI, volume, IV, delta, gamma, theta and vega (`raw_observation`), all stamped at the 16:00 ET close.

| Side | Names | With a two-sided near-OTM contract (abs delta 0.30–0.45) | With a two-sided ATM contract (0.45–0.55) |
|---|---|---|---|
| CALL | 1,087 | 831 (76%) | not counted |
| PUT | 1,121 | 769 (69%) | 711 (63%) |

**Trade prep reads less than the run saved.** `trade_prep.py` reads `contracts_tested`, which has no gamma or theta and has IV on 86% of rows. The full ladder carries the greeks.

**Missing.** Nothing per ticker says whether a wing is rich or cheap against its own history: the review's vol-state record (section 6.1) is not built.

## 3. Root causes being fixed

| # | Defect | Evidence | Effect |
|---|---|---|---|
| R1 | A zero bid invents a price: `mid = ask / 2` | `scripts/avshunter_options_intelligence.py:1772`, written into `mark` at `:1907` and flagged `mark_synthetic` | An invented mark on display and monitoring rows. Selection is unaffected, because it requires two-sided quotes. |
| R2 | A refreshed $0 bid overwrites a real chain bid | `:1914-1917` | The last real two-sided quote and its time are lost. |
| R3 | A sentiment score sets a spread | `_derive_eod_spread`, `:2728`, called at `:9054`: `1 − OIS/200` | Unreachable today (0 of 2,066). It returns if selection is loosened, and it overwrites `bid`/`ask`. |
| R4 | Skew is read as direction | OIS `:7470-7477`: +5 for a PUT on steep put skew, −5 for a CALL | Backwards for a buyer. Reaches tiers and rank only on the legacy fallback (0 rows on 26 Nov) and the legacy verdict. |
| R5 | Thresholds are fixed literals in code | `:804-806`, stand-down `:7486` | Breaks the configuration rule. Fixed vol points ignore each ticker's own history. |
| R6 | Skew, term structure and IV trend never reach the card | Computed in options intelligence (`:4261`, `:4652`, `:4362`); not in the Lab hand-off schema, so Lane B cannot read them | The human cannot see what the side costs. |
| R7 | A single crush for both sides | `config/governed_constants_v1.json` `contract_economics.iv_stress` 0.8; `trade_prep.py:148/158` | When IV rank is high, 0.8× is too gentle as a what-if. |
| R8 | Missing-quote causes are not recorded per run | Only one run is retained; the cause breakdown in review section 9 was computed by hand | The trend between a timing problem and a liquidity problem is invisible. |

Why these happened: the pieces were built at different times for different jobs. OIS was a thesis-alignment score written before the book was framed as long-only buying. Nothing has joined the pieces around one question: what does this cost a call buyer, and what does it cost a put buyer?

## 4. The card's two strategies

### 4.1 Authority

- **Display and human review only** (CLAUDE.md rule 6c and rule 5).
- Strategy B **never** replaces the selected contract, the rank, the verdict or any gate. The human chooses A, B or neither.
- Every number says what it is: measured (quote), model (valuation engine) or scenario (what-if).
- Missing is shown as missing, never as neutral.

### 4.2 Strategy A: trade the selected contract

The contract is the Lab or triage pick. No selection change.

| Block | Content | Source |
|---|---|---|
| Contract | Symbol, strike, expiry, DTE, delta; cost at the ask plus the opening fee; spread %; liquidity tier now; OI and volume | Saved quote; `domain/option_contract_liquidity.py` `quote_tier` |
| Side cost | IV, IV rank and percentile, IV against realised; put−call 25-delta skew and its label; term structure (contango or backwardation); 5-day IV trend. Each read **for this side**: "the put you buy carries X vol points over calls" or "calls are discounted by X points". Wing percentile shows `UNMEASURED` until the vol-state record exists. | Options intelligence (after F5) |
| Payoff at target | Value and multiple at the target after the Lab's median time (q50 sessions) under three scenarios: **IV held**; **0.8×**; **IV back to its 1-year median or to realised, whichever is lower, when IV rank is above 50**. Crush test: PASS when the third scenario still reaches the governed monetisation threshold (+30%, A12). A label, never a gate. | `domain/option_valuation.py` (shared engine) |
| Daily breakeven | √(2·abs(θ)/Γ), the daily stock move needed to cover theta, against the move the market implies per day (spot × IV / √252) | Saved greeks |
| Entry | The any-time entry wording and stop (`trigger_rules.py`), plus the side's timing preference with today's measured state. **Put:** prefer an up day or an IV dip. **Call:** prefer the session after a fear event clears, or the curve turning back to contango. These are preferences, not rules. | Trigger rules; VIX and ticker term structure |
| Exit | Target and monetisation threshold. **Call:** sell into the call wall, not through it. **Put:** sell into an IV spike, when IV reaches the top of its own range. The stop line is the same underlying stop. | Prefill walls; IV rank |

### 4.3 Strategy B: an OTM or ATM alternative, chosen by side

**Selection.** Display only. It is chosen from the saved ladder for the card's side, with a two-sided quote and a VALID liquidity tier.

| Side | Rule | Why |
|---|---|---|
| **CALL** | **Near OTM, abs(delta) 0.30–0.45.** If the call wing measures rich against its own history (after the vol-state record), ATM 0.45–0.55 is shown instead, with the reason. | The call wing is usually the cheap side, so OTM buys more multiple per premium dollar. Squeeze names flip this. |
| **PUT** | **ATM, abs(delta) 0.45–0.55.** An OTM put (0.30–0.45) is offered only when the put wing measures fair or cheap against its own history. Until that is measured, it is a labelled line, never the pick. | The insurance premium sits in the OTM put wing. ATM carries less of it and suffers less in a crush. |

**Expiry.** Among expiries that meet the A12 runway rule (the expiry covers the monetisation clock *n*; it may be shorter than the planned hold; a longer contract is never dropped), take the one with the **lowest IV at that delta**. That is the cheapest point on the curve, which avoids the front month in backwardation automatically.

**If B is the same contract as A**, the card says so and shows the nearest different contract in the same band, labelled.

**Plan.** The same blocks as A, plus:
- **What you give up and what you gain.** Theta per premium dollar and delta against A; multiple per premium dollar at the target against A.
- **Exit liquidity.** The liquidity tier now, and the moneyness at the target, meaning where the strike sits if the target is reached. The tier at the target is not predicted: hypothesis H5 is untested, so it is shown as "moves toward / away from the money", never as a tier.

**Starting values.** The delta bands come from the desktop chat. They are textbook starting points, not calibrated values. They go into versioned configuration (`config/card_strategies_v1.json`) with that label. Checking them against Phantom is a pre-registered hypothesis (H6, section 7), not adoption by argument.

### 4.4 Where it is built (existing owners, nothing parallel)

- **`data/scratch/workaround/trade_prep.py`** owns the comparison.
  - It reads the full ladder (`available_contracts_both_sides`, with greeks) instead of `contracts_tested`.
  - It prices A and B on `domain/option_valuation.py`.
  - It adds the third crush scenario and the breakeven move.
  - It writes both plans to the sheet and table.
- **`data/scratch/workaround/card_record.py`** gets two STANDARD fields, `strategy_selected` and `strategy_alternative`, with their parts. Missing is a named gap, never a rejection, until ACK switches strict on.
- **`config/card_blocks_v1.json`** gets a `strategies` block, so a card that leaves out either plan shows on the ticket list as INCOMPLETE.
- **The chat deep-dive launcher** must ask for the two blocks. That prompt belongs to the chat side, so I give ACK the exact lines and do not edit the chat skill.

## 5. IV fixes in this build

| # | Fix | Fixes | Authority |
|---|---|---|---|
| F1 | No invented mid: with no bid, `mark` is null and labelled `NO_BID_AT_CLOSE` | R1 | Design note (this document). Selection is unchanged. |
| F2 | Keep the last two-sided quote and its time beside a newer one-sided quote (`last_two_sided_bid/ask/time_utc`) | R2 | Design note |
| F3 | Retire `_derive_eod_spread`: a missing quote reads `UNAVAILABLE` with its cause and never overwrites `bid`/`ask` | R3 | Small change; characterisation test first |
| F4 | Record the missing-quote cause per run (after hours, zero bid with or without OI and volume, provider field missing, filtered, history), beside the existing quote inventory (`contracts/evening_quote_inventory.py`) | R8 | Display |
| F5 | Publish to the Lab hand-off, display only: `put_25d_iv`, `call_25d_iv`, `risk_reversal`, `skew_label`, `term_structure` with its basis (DTE buckets), `iv_direction`, `iv_direction_pct` | R6 | Display. Lane B reads them for the side-cost block. |
| F6 | Move the skew and stand-down thresholds to versioned config, **values unchanged** | R5 | Small change |
| F7 | **Remove the skew-as-direction points from OIS** | R4 | **Needs ACK's design approval.** Reaches tiers and rank only on the legacy fallback (0 rows on 26 Nov) and the legacy verdict. |
| F8 | Card crush scenario: IV back to the 1-year median or to realised, whichever is lower, when IV rank is above 50; 0.8× otherwise. Shown on the card and the trade-prep sheet only. | R7 | Display (Lane B). **The Lab rank keeps `IV_HELD` until H1/H2 pass** (rule 5, G1–G4, spec §24). |

**Not in this build:**
- side-aware IV at the target in the valuation and the rank (H1/H2 first);
- the vol-state record and wing percentiles (review 6.1; its own build);
- the exit-liquidity test (H5);
- tastytrade quotes as a price (ACK, 28 Nov: cross-check only);
- the ITM-plus-OTM combination.

## 6. Tests first (business-rule names, each failing before its change)

**Pipeline** (`tests/`, one file per process):
- `test_a_zero_bid_never_produces_a_price` (F1)
- `test_a_newer_zero_bid_keeps_the_last_real_two_sided_quote_beside_it` (F2)
- `test_a_missing_quote_is_unavailable_with_its_cause_never_a_spread_from_a_score` (F3; characterisation of today's `_derive_eod_spread` pinned first)
- `test_every_run_records_why_each_quote_is_missing` (F4)
- `test_the_lab_handoff_carries_skew_term_and_iv_trend_as_display_only` (F5)
- `test_skew_thresholds_come_from_versioned_config_with_unchanged_values` (F6)
- `test_skew_never_adds_direction_points_to_a_call_or_a_put` (F7, only if approved)

**Lane B** (`data/scratch/workaround/test_laneb_*.py`):
- `test_every_card_carries_a_plan_for_the_selected_contract`
- `test_a_call_alternative_is_near_otm_from_the_saved_ladder`
- `test_a_put_alternative_is_atm_and_an_otm_put_is_never_picked_while_its_wing_cost_is_unmeasured`
- `test_the_alternative_takes_the_cheapest_iv_expiry_that_meets_the_runway_rule`
- `test_the_alternative_never_changes_the_selected_contract_rank_or_verdict`
- `test_the_crush_test_uses_the_median_or_realised_when_iv_rank_is_high`
- `test_the_daily_breakeven_move_comes_from_saved_theta_and_gamma`
- `test_a_missing_input_is_shown_as_missing_never_as_neutral`

**Acceptance against reality** (rule 6 and the working rules): replay the 26 Nov run and tonight's Evening run. Check every card's A and B against the source files: quotes, greeks and walls. For F1–F4, count invented marks before and after (expected: zero after) and how many real two-sided quotes are kept.

## 7. Hypothesis to write down before any result is looked at

- **H6 (contract choice):** for long calls, a near-OTM contract (0.30–0.45) has a higher realised value per premium dollar at the target than the selected near-ATM contract; for long puts, ATM beats OTM unless the put wing is cheap against its own history.
- **Method:** same data and rules as H1–H5 in the review: Phantom tracked contracts, date holdout, earnings windows apart, BH q 0.10 with a 0.05 column.
- **Use:** until H6 is tested, Strategy B is shown, never preferred.

## 8. Build and deployment order

1. ACK approves this design and decides D1–D4.
2. After tonight's Evening run, work in a new worktree.
   - Write the tests in section 6.
   - Confirm each fails.
   - Make the minimal changes F1–F6 and F8, then F7 if approved.
   - Build the Lane B strategies.
3. Acceptance against the 26 Nov run and tonight's run, as in section 6.
4. Deploy when no pipeline is running:
   - compare live against the base and refuse on drift;
   - back up, copy and verify by hash;
   - run the live tests.

   Live checkout files with uncommitted drift go through the same 3-way check as on 28 Nov.
5. Commit only when ACK asks.

## 9. Decisions for ACK

| # | Decision | Recommendation |
|---|---|---|
| D1 | Strategy B bands: CALL near OTM 0.30–0.45; PUT ATM 0.45–0.55, OTM put only once the wing is measured cheap | **Accept.** It keeps "OTM or ATM" and follows the chat's skew logic. |
| D2 | The card crush scenario: median or realised, whichever is lower, when IV rank is above 50 | **Accept, display only.** The rank is unchanged. |
| D3 | F7: remove skew-as-direction points from OIS | **Accept.** Today's effect is limited to the legacy verdict label. |
| D4 | Pre-register H6 with H1–H5 | **Accept.** No result is looked at first. |

## 10. Build status (28 Nov 2026, ACK approved D1–D4 "based on your recommendation")

The build is in worktree `.claude/worktrees/iv-fixes-20261128` (branch `claude/iv-fixes-card-strategies-20261128`). It is **not committed and not deployed**.
- **Base:** `82ef06e`, plus live's uncommitted `scripts/avshunter_options_intelligence.py`.
- **Baseline hash:** `cacaac85…`. A deploy refuses if live drifts from it.

| Item | State | Where | Tests (new, failing first) |
|---|---|---|---|
| F1 no invented price | BUILT | `_normalise_option_quote` and `canonical_data/marketdata_response._quote`: a zero bid has mid None and `price_state` NO_BID. `parse_exact_option_quote` returns None, not NaN. | `tests/test_no_invented_option_price_20261128.py` 7/7 |
| F2 keep the last real quote | BUILT | `enrich_contract_with_real_quotes`: `last_two_sided_bid/ask/mid/quote_timestamp_utc` beside a newer one-sided quote; mark None | same file |
| F3 retire the score-derived spread | BUILT | `_derive_eod_spread` removed. `_resolve_contract_spread` gives the observed quote or UNAVAILABLE with `quote_missing_cause`. | same file |
| F4 missing-quote causes per run | BUILT | `contracts/quote_missing_causes.py` writes `quote_missing_causes_<run>.json`, called after the rejection log. The replay on the 26 Nov run equals the hand count in review §9 exactly. | `tests/test_quote_missing_causes_20261128.py` 4/4 |
| F5 skew, term and IV trend to the card | BUILT in Lane B | `trade_prep.py` reads them from the run's `options_candidates_ranked.csv` for the plans' side-cost block. **Lab card publication is Codex's file** (`contracts/lab_review_projection.py`, uncommitted in live), so it is briefed in section 11, not edited. | in the strategy tests |
| F6 thresholds to config | BUILT | `config/governed_constants_v1.json`: `iv_skew_labels` and `vol_stand_down`, values unchanged (16 added lines only) | `tests/test_skew_is_a_cost_not_a_direction_20261128.py` 4/4 |
| F7 skew points out of OIS | BUILT (D3) | Characterised first: PUT 23/18/16, CALL 3/8/11 by skew. Now identical. | same file |
| F8 / D2 card crush scenario | BUILT | `card_strategies.py`: if IV rank is above 50, IV falls to realised (hv_30d), never above entry; otherwise 0.8×. The 1-year median IV is **not published** by the run, so realised is used alone and labelled. Pass = the governed +30% (`monetisation_clock_v1.json`). | `data/scratch/workaround/test_laneb_card_strategies.py` 12/12 |
| D1 Strategy A and B | BUILT | `data/scratch/workaround/card_strategies.py` (called by `trade_prep.py`), `config/card_strategies_v1.json`. A falls back to pricing the selected contract from the saved ladder when it is not in the tested list. Output: `trade_prep_<session>_strategies.json` plus the page section. | same file; existing `test_laneb_trade_prep.py` 26/26 |
| Card block | BUILT | `config/card_blocks_v1.json` `strategies` block, with its own start date `block_required_from.strategies = 2026-12-01`, so earlier cards are never marked incomplete; `card_blocks.py` honours per-block dates | `test_laneb_card_strategy_block.py` 5/5; existing `test_laneb_card_blocks_and_exits.py` 18/18 |
| D4 H6 | PRE-REGISTERED, not run | `Enhancements/contract_choice_h6/`, sha `00252853…` | — |

**Old tests changed to the approved rule:**
- `tests/msi/test_computation.py`, `tests/msi/test_functionality.py` and `tests/test_msi_agent1_data_foundation.py` pinned mid = ask / 2. They now assert no price, with the old value noted.

**Regression findings:**
- **Stale test files in the worktree.** Several fail in the worktree only because its copies are older than live's uncommitted versions. Live's own copies of `test_b1_shadow_valuer_forecast_source.py` (9/9) and `test_contract_value_selection.py` (10/10) pass on the changed code.
- **Failing before this change:**
  - `test_ila_selected_contract_identity.py`, which also fails in live;
  - msi `test_w13…`, a missing file in the worktree;
  - msi `test_DEFECT_budget_exhausted…`, an unrelated string check.
- **The deploy gate is live's own test suite** after the copy, not the worktree's.

**Not done:**
- `card_record.py` STANDARD fields were left unchanged. Adding them would flag every earlier card, and the dated `strategies` block does the job.
- The deep-dive launcher lines (chat side) are for ACK to add.
- `backfill_mark_from_bsm` (BSM mark plus a 15% assumed spread) has no caller. It was left as it is and noted.
- `INCOMPLETE` quotes still pass the provider's mid as the mark; this is unchanged and named.

## 11. Brief for Codex (Lab owner), F5 and data findings

1. Add to the Lab card fields (`contracts/lab_review_projection.py` CARD_FIELDS), display only:
   - `risk_reversal`, `put_25d_iv`, `call_25d_iv`, `skew_label`;
   - `term_structure`, `term_ratio`;
   - `iv_direction`, `iv_direction_pct`;
   - `hv_30d`, `iv_vs_hv`.

   All are already in `options_candidates_ranked.csv`.
2. Publish the 1-year median ATM IV beside IV rank. It is needed for the D2 crush rule: "the lower of the median and realised".
3. Data accuracy: Phantom `chain_snapshots.expiration_ts` is 16:00 ET on most dates but 00:00 UTC on some (for example 9 and 16 Oct). Every reader should take the expiry from the OCC symbol.

## Deployed to live (28 Nov 2026, 21:43 UK, on ACK's "deploy now")

- **What:** 24 files, with no drift against the base they were built on:
  - 12 replaced: `canonical_data/marketdata_response.py`; `config/card_blocks_v1.json`; `config/governed_constants_v1.json`; Lane B `card_blocks.py`, `check_triage.py`, `trade_prep.py`, `triage_assessment.py` and its test; `scripts/avshunter_options_intelligence.py`; three MSI quote tests.
  - 12 new: two configs, `contracts/quote_missing_causes.py`, Lane B `card_strategies.py` and `contradiction_reads.py`, and seven test files.
- **Checks:** every write verified by hash; live line endings kept.
- **Backup and manifest:** `data/deploy_backups/iv_fixes_reads_20261128_214326`.
- **Not committed.** The worktree branch is `claude/iv-fixes-card-strategies-20261128`; commit only when ACK asks.
- **Gate:** live tests against the recorded baseline (`Enhancements/IV_FIXES_LIVE_TEST_BASELINE_20261128.txt`); the result is recorded below once it completes.
- **Live gate (28 Nov 2026, 22:40 UK):** PASSED against the baseline.
  - **Run:** 88 files, 1,096 tests passed (`Enhancements/IV_FIXES_LIVE_TEST_GATE_20261128.txt`).
  - **New tests:** every new and changed test file passes in live.
  - **Failures already in the baseline:** fix_002 stored-run replays ×4 and ILA ×1. The two MSI files run to the 15-minute limit in live, as they did before the deploy.
  - **One new failure, not from this deploy:** `tests/test_evening_valuer_ladder.py::test_inventory_truncation_is_per_side_and_explicit`. Codex changed `contracts/contract_rejection.py` in live at 21:57, after this deploy at 21:43; the file is not in the manifest. That is brief item 1: keep every contract, no 400 cap. The old test still pins truncation and is Codex's to update.
