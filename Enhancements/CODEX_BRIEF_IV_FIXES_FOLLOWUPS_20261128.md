# Codex brief: follow-ups from the IV fixes and card strategies build (28 Nov 2026)

**From:** Claude Code, 28 Nov 2026, for ACK to pass to Codex. These four items sit in Codex-owned files (one writer per file), so Claude Code has not edited them.

**Context:** `Enhancements/IV_FIXES_AND_CARD_STRATEGIES_DESIGN_20261128.md` (approved by ACK as D1–D4; build status in section 10). The build is in worktree `.claude/worktrees/iv-fixes-20261128`, not deployed. Nothing below blocks that deploy; each item improves what the card can show or how accurate it is.

**Working rules that apply:**
- Test first: a failing test that states the business rule, then the change.
- One owner per fact.
- Missing is never neutral.
- Display only unless stated otherwise.
- Options data from MarketData only.
- No pipeline runs, no edits while a pipeline runs, and no commit unless ACK asks.

**Order (one writer per file):**
- **Items 1, 2 and 4 can start now.** Their files are not in Claude Code's undeployed build.
- **Item 3 waits** until the IV-fix build is deployed. It edits `scripts/avshunter_options_intelligence.py`, which that build also changes (F1–F4, F6, F7; live baseline sha256 `cacaac85…`). An edit to the live copy first would make the deploy refuse on drift. The alternative is to build item 3 on top of branch `claude/iv-fixes-card-strategies-20261128`.
- **Do not edit Lane B's `trade_prep.py`, `card_strategies.py` or `card_blocks.py`.** For item 1, keep the `available_contracts_both_sides` schema as it is: the card plans read it.
- **Item 4 is read-only first:** measure the affected rows. No Phantom repair without ACK.
- **Build in a worktree or branch,** with nothing in live while ACK's price-database update or any pipeline is running, and deploy only on ACK's go.

---

## 1. The 400-contract ladder cap drops the selected contract (accuracy; highest priority)

**Where:** `contracts/contract_rejection.py`.
- `classify_chain(..., max_recorded: int = 400)` at line 163.
- The cut is at lines 265–278: `inventory[:max_recorded]` for `available_contracts_both_sides`, and `recorded[:max_recorded]` for `contracts_tested`.

**Measured on the 26 Nov run** (`data/output/runs/20261126_115830/options/contracts_tested_20261126_115830.jsonl`):
- 176 of 2,208 tickers have their thesis-side ladder truncated.
- 45,951 contracts were dropped.
- In **127** of those tickers the cut removed the contract the run itself selected.

The list runs in chain order, so the longest expiries are the ones dropped. That breaks ACK's rule that a longer-dated contract is never dropped for being longer (18 Sep 2026). Examples: SE and COIN. Their selected 85-day puts (`SE270219P00067500`, `COIN270219P00110000`) are not in the saved ladder, so neither card plan could be built for them.

**Business rule for the test:** the saved ladder always contains the selected contract and every expiry the run tested. If a size limit is still needed, it drops strikes far from the money within each expiry, never whole expiries. The receipt states what was dropped and why.

**Readers to check:**
- `contracts/contract_comparison_inventory.py` (normalisation and publication);
- `contracts/evening_quote_inventory.py`;
- Lane B `data/scratch/workaround/trade_prep.py` and `card_strategies.py`, which read `available_contracts_both_sides`.

## 2. Put the vol-cost fields on the Lab card (F5; display only)

**Where:** `contracts/lab_review_projection.py`, the `CARD_FIELDS` assembly (lines 36–54; for example, line 48 adds `CROSSING_BOOK_FIELDS`).

**Add:**
- `risk_reversal`, `put_25d_iv`, `call_25d_iv`, `skew_label`;
- `term_structure`, `term_ratio`;
- `iv_direction`, `iv_direction_pct`;
- `hv_30d`, `iv_vs_hv`.

All ten are already in `options/options_candidates_ranked.csv`: computed in `scripts/avshunter_options_intelligence.py` (`compute_iv_skew` ~4261, term structure ~4652, IV trend ~4362).

**Why:** the Lab card and Lane B never see what the side costs. Until this is done, Lane B's trade prep reads them straight from the run's ranked CSV.

**Business rules for the test:**
- The card shows skew as a cost for the card's own side, never as a direction. Since F7, skew carries no OIS points.
- Each field states its measurement window: skew on 10–35 DTE and term on 10–25 against 40–60 DTE, not the card's own expiry.
- A missing field is published blank with its reason, never as zero.

## 3. Publish the 1-year median ATM IV beside IV rank (needed by the D2 crush scenario)

**Where:** `resolve_iv_ownership`, `scripts/avshunter_options_intelligence.py:4171`, which already owns IV rank and percentile from the ticker's own IV history.

**Field:** `iv_median_252` (decimal), with `iv_median_252_samples` and `iv_median_252_state`. Use the same history and window rules as `iv_rank`, and `SHORT_HISTORY` below 252 samples, as `iv_history_state` already does.

**Why:** ACK approved D2 on 28 Nov. When IV rank is above 50, the card's crush scenario takes IV down to the lower of the 1-year median IV and realised volatility (`hv_30d`), never above the entry IV. The median is not published today, so the card uses realised alone and says so.

**Business rule for the test:** the median comes from the same samples as `iv_rank` for that ticker and run. With fewer than 252 samples it is labelled SHORT_HISTORY, never filled in.

## 4. Phantom `expiration_ts` uses two conventions (data accuracy)

**Finding** (earnings IV study, 28 Nov 2026; `Enhancements/earnings_iv_runup/EARNINGS_IV_RUNUP_RESULTS_20261128.md` section 6):
- On most dates `chain_snapshots.expiration_ts` is 16:00 ET of the expiry.
- On some dates (for example 9 and 16 Oct 2026) it is 00:00 UTC, which reads one day early in New York.
- Example: on 9 Oct, AAPL's 30 Oct expiry reads as 29 Oct.
- The OCC symbol is always right.

**Readers of `expiration_ts` to check:**
- `scripts/options_db_writer.py`
- `scripts/phantom_database.py`
- `scripts/phantom_compute_historical_greeks.py` (DTE and time to expiry feed the greeks)
- `scripts/phantom_greek_rehydrate.py`
- `scripts/phantom_provenance_labels.py`
- `canonical_data/dynamic_options_bridge.py`
- `canonical_data/phantom_option_projection.py`

**Business rule for the test:** every reader derives the expiry date from the OCC symbol (YYMMDD), or from a timestamp normalised to the expiry's own date in New York. A row whose timestamp and symbol disagree is counted and named.

**Phantom is about 101 GB.** Any repair of stored rows needs ACK's approval and must not run during a pipeline or a backfill. First measure how many rows and dates are affected, read-only.

---

## Also noted (no action asked)

- **`backfill_mark_from_bsm`** in `scripts/avshunter_options_intelligence.py` (a BSM mark plus an assumed 15% spread) has no caller. `tests/test_g9_no_new_option_pricer.py` already lists it as RETIRE 24 Oct (M6, dead code).
- **INCOMPLETE quotes** still pass the provider's mid through as the mark (`_normalise_option_quote`). F1 changed only the zero-bid case.
- **`tests/test_ila_selected_contract_identity.py`** fails in live before any of this build (an `l3_*` IV field-list difference).
