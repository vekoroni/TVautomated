# Earnings IV run-up: pre-registration (28 Nov 2026)

study_status: RESEARCH_ONLY · decision_authority: NONE

**Asked by ACK, 28 Nov 2026:** "measure the earnings IV run-up first … for this to work we have to buy before the rise in IV or as the rise starts".

This document is written and frozen (SHA-256 in `PREREG_FREEZE.txt`) **before any outcome is computed**. Before freezing, only inputs were counted: number of events, report times and Phantom session dates. Any later change is logged as a numbered amendment with its reason, and the original definitions are still reported.

**Authority:** the results inform the card design (display, human review). They never become a gate, score, rank or contract selection without rule 5 (G1–G4, spec §24) and ACK's written approval (CLAUDE.md rule 6c and 6d).

## 1. Question

Do buyers bid up option IV before earnings? If so, when does the rise start, how big is it after the market-wide change, and does a buyer who enters before the rise and sells before the report earn it after spread and fees?

## 2. Data (read-only)

- **Earnings dates:** `data/cache/marketdata_earnings/*.json`, 19 MarketData schedule snapshots from 2 Oct to 25 Nov 2026.
  - For each ticker and report, the date used is the one shown in the **last snapshot taken before the date** (known in advance).
  - Its report time is `BEFORE_OPEN`, `AFTER_CLOSE` or `UNKNOWN`.
  - These are scheduled dates, not confirmed actuals. A wrong date dilutes any effect toward zero.
- **Options:** `data/phantom/phantom_history.db`, table `chain_snapshots`, opened with `mode=ro`, never while a pipeline or backfill runs.
  - Near-daily from 31 Aug 2026.
  - Rows used: two-sided (`bid > 0`, `ask >= bid`), IV between 0.01 and 5, strike and underlying above 0, and `greeks_quality` qualified. These are the conditions of index `idx_chain_scoring_qualified_v2`.
- **Calendar:** the pipeline's XNYS session calendar, `avshunter/shared/xnys_calendar.py` (`is_xnys_session`, `previous_xnys_session`).

**Inputs counted before freezing:**
- 2,901 reports dated 1 Oct to 26 Nov 2026: 1,321 `AFTER_CLOSE`, 1,104 `BEFORE_OPEN`, 476 `UNKNOWN`.
- 2,706 had the same date in the last two snapshots before it.
- SPY has 62 Phantom session dates since 15 Aug. Missing sessions include 16, 28 and 30 Sep.

## 3. Definitions

**Events (primary sample):**
- report date 1 Oct to 26 Nov 2026;
- report time `BEFORE_OPEN` or `AFTER_CLOSE`;
- the date unchanged across the last two snapshots before it.

`UNKNOWN` times and unstable dates are a sensitivity sample, reported apart.

**Sessions:**
- **T-1** is the last regular session close before the report:
  - `BEFORE_OPEN` on day D: the session before D.
  - `AFTER_CLOSE` on D: D itself.
- **T-k** is the session k−1 sessions before T-1.
- A value at T-k exists only if Phantom holds that exact session for that ticker. No substitution: a missing session is missing.

**Expiries (two, both reported):**
- **E1, event expiry:** the first listed expiry strictly after the T-1 date. This is where the event premium concentrates.
- **E2, runway expiry:** the first listed expiry at least 28 calendar days after T-1. This is the kind of contract the card holds.
- In both cases the same expiry is followed from T-20 to T-1.

**ATM IV** for a ticker, date and expiry:
- On each side, take the qualified row with abs(delta) between 0.35 and 0.65 that is closest to 0.50.
- ATM IV is the mean of the call and put IVs.
- With one side only, that side's IV is used and flagged.
- With neither, it is missing.

**Controls (separating the event from the market-wide IV change):**
- **Pool:** 400 tickers drawn at random (seed `20261128`) from tickers with at least one entry in the earnings snapshots.
- **Eligibility:** for an event, a pool ticker is a control if no earnings date of its own, in any snapshot, falls between the event's T-20 date and its control expiry, both included.
- **Control expiry:** the listed expiry whose DTE at T-1 is nearest the event expiry's DTE at T-1.
  - Within 7 days for E1.
  - Within 14 days for E2.
- **Control value:** the change in its ATM IV over the same two dates.
- **Event excess:** the event's change minus the **median control change**.
  - An event needs at least 20 controls; otherwise its excess is missing.
  - The event's own ticker is never its control.

**Buyer's trade (HE3):**
- At T-k, take the strike on the expiry nearest the underlying price where both the call and the put are qualified and two-sided.
- Buy that call and put at the ask plus the governed opening fee.
- Sell the same two contracts at T-1 at the bid less the governed closing fee. Fees come from `domain/option_valuation.py` `valuation_policy()`.
- Return = proceeds ÷ cost − 1.
- Mid-to-mid return is a secondary column.
- The control trade is the same trade on each control's matched expiry over the same dates.
- Excess return = event return − median control return.

The call-plus-put pair isolates the volatility part of the trade from the direction. It is a combination of two long options, a permitted expression. The single call and put returns are reported as descriptive columns.

## 4. Hypotheses (confirmatory family of six)

| ID | Statement | Measure | Pass |
|---|---|---|---|
| HE1-E1 | Event-expiry ATM IV rises more than the market from T-10 to T-1 | mean excess change in vol points | mean > 0 |
| HE1-E2 | The same on the runway expiry | as above | mean > 0 |
| HE2-E1 | The rise is back-loaded: most of the T-20 to T-1 excess rise happens in the last five sessions | S = mean excess rise (T-5 to T-1) ÷ mean excess rise (T-20 to T-1), computed on events complete at T-20, T-5 and T-1 | S > 0.5 |
| HE2-E2 | The same on the runway expiry | as above | S > 0.5 |
| HE3-E1 | Buying the event-expiry ATM call and put at T-10 and selling at T-1 beats the same trade on controls, after spread and fees | mean excess return | mean > 0 |
| HE3-E2 | The same on the runway expiry | as above | mean > 0 |

**Statistics:**
- Cluster bootstrap by report date: report dates resampled with replacement, 10,000 draws, seed `20261128`. One-sided p.
- Benjamini–Hochberg at q 0.10 across the six, with a q 0.05 column.
- Every result is reported: n, mean, median, share positive, 95% interval and p.
- HE2 is only meaningful if the matching HE1 passes. If HE1 fails, HE2 is reported as "no rise to time".

**How HE2 answers ACK's question:**
- **S above 0.5:** the rise is late, and there is time to buy as it starts.
- **S at or below 0.5:** the rise comes early, so the buy has to come well before.

The day-by-day mean excess path, T-20 to T-1, and the session where it reaches half its total rise are reported for both expiries.

## 5. Descriptive (not tested, BH column shown and labelled exploratory)

- k = 5, 15 and 20 for HE1 and HE3.
- Single call and single put returns.
- Mid-to-mid returns.
- Splits:
  - by report time;
  - by spread tercile at T-10;
  - by E1 DTE at T-1 (1–7, 8–21, 22+ days);
  - October against November.
- The sensitivity sample (`UNKNOWN` times, unstable dates).
- Coverage: events lost at each step and why.

## 6. Limits stated in advance

- **One earnings season** (Q3 2026) in one regime: VIX near 28 in late November.
- **No per-ticker run-up.** Each ticker has one event, so its typical run-up cannot be estimated. That needs earlier seasons' dates: MarketData's historical earnings would mean provider calls, which is ACK's decision.
- **Survivors only:** tickers present in Phantom.
- **Dates are scheduled,** not confirmed.
- **Closing quotes:** quotes are end-of-day, so intraday entry and exit are not tested.
- **Sold before the report:** the post-report crush is out of scope here, because the trade is sold before it.

## 7. Outputs

All files go in `Enhancements/earnings_iv_runup/`, and each carries `study_status: RESEARCH_ONLY`, `decision_authority: NONE` and the freeze hash:
- `EARNINGS_IV_RUNUP_RESULTS_20261128.md`
- the per-event table (CSV)
- the script `earnings_iv_runup.py`
