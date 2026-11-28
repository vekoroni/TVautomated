# H6 contract choice (OTM or ATM by side): pre-registration (28 Nov 2026)

study_status: RESEARCH_ONLY · decision_authority: NONE

**Approved:** by ACK on 28 Nov 2026 as decision D4 of `Enhancements/IV_FIXES_AND_CARD_STRATEGIES_DESIGN_20261128.md`: "Pre-register H6 with H1–H5".

**Before freezing:** this document is written and frozen (SHA-256 in `PREREG_FREEZE.txt`) **before any outcome is computed**. Nothing has been run. Running it needs ACK's go. Any later change is a numbered amendment with its reason.

**Authority:** the result informs the card's Strategy B display (which contract is shown, and its label). It never changes the selected contract, a rank, a gate or a verdict without rule 5 (G1–G4, spec §24) and ACK's written approval.

## 1. Question

For a long-option buyer, does the contract's moneyness change the value earned per premium dollar, and does the answer differ by side?

- **Calls:** does a near-OTM call (abs delta 0.30–0.45) return more per premium dollar than a near-ATM call (0.45–0.55)?
- **Puts:** does an ATM put (0.45–0.55) return at least as much per premium dollar as an OTM put (0.30–0.45)?

These are Strategy B's starting bands (`config/card_strategies_v1.json`, D1). They come from ACK's desktop chat, not from our data.

## 2. Data (read-only)

- **Source:** `data/phantom/phantom_history.db`, `chain_snapshots`.
  - Opened `mode=ro`, never while a pipeline or backfill runs.
  - Rows used: qualified, two-sided rows (the conditions of `idx_chain_scoring_qualified_v2`).
  - Expiry dates are taken from the OCC symbol. The stored `expiration_ts` has two conventions: finding of 28 Nov 2026, earnings IV run-up study.
- **Entry grid:**
  - every Friday from 17 May 2024 to 31 May 2026, when the store is weekly;
  - every session from 1 Jun 2026 to the last stored session.
- **Holdout:** results are reported separately for entries before and after 1 Mar 2026. Nothing is fitted, so the split checks stability; it does not tune anything.

## 3. Definitions

**Universe:** tickers with at least 100 entry dates carrying a qualified contract in both bands on the same expiry. The list is fixed by that rule, before any outcome is read.

**Pair:** for a ticker, entry date and side:
- Expiry: the listed expiry closest to 45 calendar days, allowed 30–60.
- In each band, the qualified contract closest to the band's centre on that expiry.
- Both contracts must be two-sided at entry.

**Trade:**
- Buy at the ask plus the governed opening fee (`domain/option_valuation.py`).
- Sell after h sessions at the bid less the governed closing fee, floored at zero.
- h = 5, 10 and 20 sessions.
- Weekly-grid entries use 1, 2 and 4 weeks.

**Measures:**
- **Value per premium dollar:** proceeds ÷ cost.
- **Paired difference:**
  - CALL: OTM minus ATM;
  - PUT: ATM minus OTM.

**Missing exit:**
- A contract absent on the exit date is excluded from the primary measure. It is counted, and reported by side and band.
- Sensitivity column: the missing exit valued at intrinsic value.

**Earnings:** pairs whose hold contains the ticker's earnings date, where known (`data/cache/marketdata_earnings`), are reported apart. They are not in the primary sample.

## 4. Hypotheses (confirmatory family of six)

| ID | Statement | Pass |
|---|---|---|
| H6-CALL-5 / 10 / 20 | Near-OTM calls return more per premium dollar than near-ATM calls | mean paired difference > 0 |
| H6-PUT-5 / 10 / 20 | ATM puts return at least as much per premium dollar as OTM puts | mean paired difference > 0 |

**Statistics:**
- Cluster bootstrap by entry date: 10,000 draws, seed `20261128`, one-sided p.
- Benjamini–Hochberg at q 0.10 across the six, with a q 0.05 column.
- Every result is reported: n, mean, median, share positive, 95% interval and p, for the whole sample and for each holdout half. A null result is reported as found.

## 5. Not tested here (stated, not dropped)

- **The put-wing interaction:** "an OTM put is better when its wing is cheap against its own history". It needs the per-ticker vol-state record (review section 6.1), which is not built. It is registered as H6-PUT-WING, to be frozen when that record exists, before it is read.
- **Conditioning on the pipeline's own thesis side.** History of signalled names is short. Reported as descriptive only.
- **Intraday entry and exit.** The store is end-of-day.

## 6. Limits stated in advance

- **The exit is a fixed horizon,** not the card's exit rules (wall, IV spike, target). Those are path-dependent and are not in this test.
- **The store is weekly before June 2026,** so short horizons rest mostly on the second half of 2026.
- **Survivors only:** tickers present in Phantom.
- **A high-volatility regime late in the sample** (VIX near 28 in November 2026).

## 7. Outputs

All files go in `Enhancements/contract_choice_h6/`, each carrying `study_status: RESEARCH_ONLY`, `decision_authority: NONE` and the freeze hash:
- `H6_CONTRACT_CHOICE_RESULTS_<date>.md`
- the pair table (CSV)
- the script
