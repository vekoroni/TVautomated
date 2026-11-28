# Contradiction reads: design for ACK's approval (28 Nov 2026)

Prepared by Claude Code. **Design only, nothing built.**

**Asked by ACK, 28 Nov 2026,** on the BILL read: "this is the kind of intelligence we need", then "Yes, design it".

**Authority (CLAUDE.md rule 6):** intelligence that identifies and explains. Display and human review only. A read never changes a gate, score, rank, contract selection or direction. Each read is a hypothesis with its evidence, its source and as-of time, and what would prove it wrong. Missing is never neutral.

## 1. The idea

Some pairs of measures should roughly agree. When they don't, the market knows something the pipeline hasn't priced, and a human should be told before trading.

**The worked example, BILL on the 26 Nov run** (verified against the price store):
- 30-day ATM IV was 7% while 30-day realised was 53%.
- 17 Nov: +12.6% on 10.1M shares (about 7× normal).
- 20 Nov: 29.8M shares (about 20× normal) in a 0.6% range.
- 20–27 Nov: parked at 61.4–61.7, with a daily range of 0.26–0.47% (2.5–5% before).
- The Lab target was 68.66, above the pin.

The read: the stock is likely pinned by a cash deal. The card's 13× at target is meaningless.

**Rule for every threshold: outside the ticker's own one-year range.** No fixed numbers are invented. "Outside its own historical range" is the trigger. This also answers the book's point (28 Nov screenshots) that a measure leaving its range is information, not noise.

## 2. What exists already (searched before designing)

| Owner | What it has | State |
|---|---|---|
| `data/scratch/workaround/quickkill.py` (11 Oct) | `PRICE_PINNED` when ATR/close < 0.3%: "a stock held at a deal price" | Not called by the daily flow. The idea is reused; its fixed 0.3% is replaced by own-history ranges. |
| `data/scratch/workaround/strategy_layer.py` (18 Oct) | S1 thesis move against the option-implied move; S2 IV against realised | **Retired and unhooked by ACK on 21 Nov.** It is not revived. R4 below is a display fact, not a strategy score. |
| `triage_assessment.py` (22 Nov, approved) | Works out the same facts for every name, by code | **Active. Proposed owner** of the reads. |
| `check_triage.py` (v5) | Turns findings into WARN lines that the deep dive must answer | **Active. Proposed channel.** |
| `trade_prep.py` and `card_strategies.py` (built today, undeployed) | The two trade plans | Show the reads beside the plans. |

## 3. The reads (each FIRES, PARTIAL, QUIET or NOT_MEASURABLE with its reason)

| ID | Read | Measures, each against the ticker's own one year | Hypothesis when it fires | What would prove it wrong |
|---|---|---|---|---|
| **R1** | **Pinned price** (deal, peg, tender) | (a) a volume shock in the last 10 sessions: day volume ÷ median of the prior 50 sessions, above its own one-year maximum; (b) range collapse: the mean daily range over 5 sessions, below its own one-year minimum; (c) IV below the bottom of its own one-year realised-vol range (`iv_vs_rv_range_252d` ≤ 0) | The price is held at a level by an event: likely a cash deal. A target beyond the pin is not reachable while it holds. | News or an 8-K shows no deal (check through the mining Bigdata/Quartr link); the range expands back inside its own range |
| **R2** | **Paid-for news** | IV above the top of its own one-year realised-vol range (`iv_vs_rv_range_252d` > 1), and no scheduled event inside the hold (earnings cache and hand-off) | Someone is paying for an event we cannot see | A dated event is found; IV falls back inside its range |
| **R3** | **Volume without movement** (absorption) | A volume shock as in R1(a), while the absolute return that day is below its own one-year median | A large holder is building or selling quietly | Price breaks out of the absorption range with volume |
| **R4** | **Target against the option market** (always shown, never fires alone) | The lognormal odds of the Lab target within the median time at the contract's IV: ln(target/spot) ÷ (IV × √(sessions/252)) | When another read fires, the gap between the Lab target and the market's odds is the point to answer | The move happens; or IV reprices to the thesis |
| **R5** | **Decoupled from its sector** | The 60-session correlation of returns with its sector ETF, below its own one-year minimum of that rolling correlation | Something specific to the name is driving it (news, a deal, an index change) | The correlation returns inside its own range |

**Partial:** a read fires only when all its measures agree. Two of three is PARTIAL and shown with the missing one named. For example: R1 with no IV on file.

**Deferred:** a skew flip (call skew in a name that is not a squeeze) needs the per-ticker vol-state record (review section 6.1), which is not built.

## 4. Data (all held; no provider calls)

| Input | Source | Coverage, 26 Nov run |
|---|---|---|
| Daily OHLCV, one year+ | `data/canonical/historical_prices.sqlite` (`ohlcv_daily`, read-only) | 2,940 tickers with 252+ bars |
| `atm_iv_30d`, `hv_30d`, `iv_vs_rv_range_252d` | `options/options_candidates_ranked.csv` | 2,137 / 2,065 / 2,063 of 2,785 |
| Sector ETF | hand-off `sector_etf` | 2,781 |
| ETF bars | price store (the board universe is written there by `store_writer.py`) | per ETF |
| Earnings dates | `data/cache/marketdata_earnings` and hand-off `earnings_date` | The run's ranked file carries none, so the cache is used |
| Lab target and median time | hand-off `anticipated_level`, `anticipated_sessions_q50` | per row |

IV history is SHORT_HISTORY for every name on this run. So IV is judged against the ticker's own one-year **realised**-vol range, not an IV rank.

## 5. Where it lives

1. **`contradiction_reads.py`** (new, Lane B). Pure functions, one per read, called by `triage_assessment.py`.
   - Windows (5, 10, 50, 60, 252 sessions) go in `config/contradiction_reads_v1.json`, labelled as starting values.
   - Thresholds are the ticker's own extremes, not numbers.
2. **`triage_assessment.py`** adds `reads_fired` and `reads_json` to each row. Its order and states are unchanged: no points.
3. **`check_triage.py`** writes one WARN line per fired or partial read. The deep dive must answer it, as with every WARN.
4. **`trade_prep.py`** shows the reads above the two plans. When R1 fires, the plans' payoff at target is labelled "target beyond a suspected pin".
5. **Card:** a dated `reads` block in `config/card_blocks_v1.json` (parts: read, evidence, disproof, answer), with its own start date like `strategies`.

## 6. Acceptance (rule 6: it shows the source data correctly and serves the review)

1. **Replay on the 26 Nov run's hand-off.** BILL fires R1, with the numbers in section 1 matching the price store and the run file.
2. **Every fired or partial read across the hand-off** is listed with its evidence. Each number is spot-checked against its source file, as in the 26 Nov strategy replay.
3. **The R1 names go to the mining link** for a news check. Confirmed and disproved counts are reported. Per rule 6d this is a description, not a score.
4. **No row's rank, state, contract or verdict changes:** a test compares the triage assessment before and after.

## 7. Tests first (business-rule names)

- `test_a_stock_held_at_a_level_after_a_volume_shock_with_iv_below_its_realised_range_reads_as_pinned`
- `test_a_pinned_read_needs_all_three_measures_and_names_the_missing_one_as_partial`
- `test_iv_above_its_realised_range_with_no_scheduled_event_reads_as_paid_for_news`
- `test_a_dated_event_inside_the_hold_never_reads_as_paid_for_news`
- `test_thresholds_are_the_tickers_own_one_year_extremes_never_fixed_numbers`
- `test_the_target_odds_are_always_shown_and_never_fire_alone`
- `test_a_name_decoupled_from_its_sector_etf_below_its_own_range_is_read`
- `test_a_missing_input_is_not_measurable_with_its_reason_never_quiet`
- `test_reads_never_change_a_rank_state_contract_or_verdict`

## 8. Decisions for ACK

| # | Decision | Recommendation |
|---|---|---|
| R-D1 | Owner and channel: `triage_assessment` computes, `check_triage` warns, trade prep and the card show | Accept: it reuses the active flow, with no new step |
| R-D2 | Thresholds are the ticker's own one-year extremes, not fixed numbers | Accept |
| R-D3 | Build order: R1, R2 and R4 first; R3 and R5 next | Accept: R1 and R2 are the strongest market tells; R4 makes the target conflict visible |
| R-D4 | Card `reads` block, with its own start date, set once the launcher asks for it | Accept |
| R-D5 | Housekeeping on today's build: `card_strategies.py` should take its usable-quote, tier and runway filters from `triage_assessment.py` (one owner) instead of repeating them | Accept: done before deploy, with the existing tests unchanged |

## 9. Build status (28 Nov 2026; ACK approved R-D1 to R-D5, then "hold R2 back")

The build is in worktree `.claude/worktrees/iv-fixes-20261128`, with the IV fixes. It is **not committed and not deployed**.

| Item | State | Where | Tests |
|---|---|---|---|
| R-D5: Strategy B uses the triage assessment's quote grading | BUILT | `card_strategies.pick_alternative` calls `triage_assessment._quote` and now honours the inventory's `quote_state` and `iv_state` | `test_laneb_card_strategies.py` (19) |
| R1 pinned, R2 paid-for news, R4 target odds | BUILT | `data/scratch/workaround/contradiction_reads.py`, `config/contradiction_reads_v1.json` | `test_laneb_contradiction_reads.py` (11) |
| R2 held back from WARN lines (ACK) | BUILT | config `warn_reads` = R1 only; `held_back_from_warn` R2 with the reason; R4 shown, never warned | same |
| The triage assessment computes the reads (R-D1) | BUILT | `triage_assessment.build` adds `ta_reads` and `ta_reads_warn` after the assessment, so order, state and contract cannot move; it writes `contradiction_reads_<session>.csv/.json`. A missing price store is said on every row. | `test_laneb_triage_assessment.py` (36) |
| `check_triage` WARN lines | BUILT | `load_reads` and `check_reads`, beside the macro check, for batch and queue files. A missing reads file is one WARN. | `test_laneb_check_triage_reads.py` (2); existing 21 + 6 unchanged |
| Trade prep and plans | BUILT | Reads are shown above the plans. R1 FIRES or PARTIAL adds a pin warning and changes no number. | in the strategy tests |
| Card `reads` block (R-D4) | BUILT | `config/card_blocks_v1.json`: parts `state` and `answer`, own start date 2026-12-01; NONE_FIRED is a value | `test_laneb_card_strategy_block.py` (6) |
| R3 and R5 | NEXT (R-D3) | — | — |

**Replay on the 26 Nov run** (read-only, scratch hand-off of 2,643 names):
- **R1:** two PARTIAL reads, BILL and AES.
  - BILL: volume 20.63× against its own year's maximum of 9.90×; 5-session range 0.418% against its own year's minimum of 1.237%; pinned at 61.56. The run did not publish `iv_vs_rv_range_252d` for BILL.
  - AES: 11× volume, a 0.093% range, IV at 0.001 of its realised range.
- **R2:** fired on 269 names, so it is held back.
- **R4:** shown for 1,678 names.
- **The triage assessment on the same hand-off** (499 names):
  - state counts are identical with and without the reads;
  - BILL is TRADEABLE_WITHIN_20 at queue position 29 and now carries the R1 WARN line;
  - R2 fires on 59 of the 499, shown but not warned.

**For the launcher (ACK, chat side):** a line asking each card to fill the `reads` block from `contradiction_reads_<session>.json`, with state and answer.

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

## R3 and R5 build (28 Nov 2026, ACK "start building R3 and R5"). In the worktree, **not deployed and not committed**.

| Item | State | Tests |
|---|---|---|
| R3 volume without movement: volume beyond its own year's maximum on a day whose move is below its own one-year median | BUILT | `test_laneb_contradiction_reads.py` (16, 5 of them new) |
| R5 decoupled from its sector: 60-session correlation with the hand-off `sector_etf` below its own one-year minimum | BUILT | same |
| Both are **shown, not warned** (config `shown_not_warned`) until ACK decides from the counts | BUILT | same |
| Wired into the hand-off reads (sector ETF bars cached per ETF), the CSV and JSON, the assessment summary and the trade-prep page | BUILT | assessment 36, checker 2, strategies 19: all pass |

**Replay on the 26 Nov hand-off** (2,643 names):

| Read | Result |
|---|---|
| R3 | Fires on 10. Checked against the price store: DOGZ traded 31.8M shares on 25 Nov (normally 15–40k) with a 0.8% move, then rose 54% on 91M shares on 27 Nov, which is the read's own disproof (a breakout with volume). CVR traded 73.6k shares on 25 Nov (normally 1–5k) on a flat day. |
| R5 | Fires on 85 (3%); several are only just below their own one-year minimum. 11 are not measurable. |
| R2 | 198 fire, down from 269, because the Lab's own `earnings_inside_hold` now comes first; 285 are explained by a scheduled event. |
| Two or more reads (R2 excluded) | HY and BOW |

**Data notes:**
- The 27 Nov bars (2,881) come from MarketData (`WEEKLY_PRICE_MISSING_ONLY`); earlier bars come from Polygon. The latest bar's volume may not be comparable.
- 27 Nov was a half session, which tilts the short-window range and volume.
- Each read names its evidence date, so the human sees which bar it rests on.
- **ACK, 28 Nov 2026: "warn R3 only".** Config `warn_reads` is now R1 and R3; R5 stays shown with R4, and R2 stays held back. On the 26 Nov hand-off that gives 12 WARN lines in all (2 for R1, 10 for R3). Each R3 line names its days, for example "on 2026-11-25 2400.56x normal volume, move 0.783%". Reads 16, checker 2, assessment 36 and strategies 19 tests pass. In the worktree, not deployed or committed.
- **Deployed to live 28 Nov 2026, 23:00 UK** (ACK "deploy"): `contradiction_reads.py`, its config and test, and this document. 4 files, no drift, every write verified by hash. Backup and manifest: `data/deploy_backups/reads_r3_r5_20261128_230038`.
  - **Live tests:** 132 passed across the 8 affected Lane B files (reads 16, checker 2 + 21 + 6, assessment 36, strategies 19, card block 6, trade prep 26).
  - **Not committed.**
