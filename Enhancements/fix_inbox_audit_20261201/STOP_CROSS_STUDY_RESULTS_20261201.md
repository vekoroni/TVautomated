# Stop-cross study: results (exploratory; research only, never a gate)

Run on 1 Dec 2026, about 20:30Z, against the pre-registration in `STOP_CROSS_STUDY_PREREGISTRATION_20261201.md`, which includes amendment 1, made before any statistic was computed.

| File | What it is |
|---|---|
| `stop_cross_events_20261201.csv` | Every event as one row |
| `stop_cross_results_20261201.json` | The numbers |
| `stop_cross_study.py` | Rebuilds the events |
| `stop_cross_stats.py` | Computes the statistics |

Data used:
- **Stock closes:** the canonical price store, read-only.
- **Option closes:** MarketData chains from the Phantom store, read-only; the monitor files were a fallback in 1 case.
- **Exit fills:** Tastytrade, read-only.

No pipeline was running. Nothing was written to any store.

## Sample

- 113 cards on disk. 86 have a stop that can be parsed; 17 have no stop, 3 are unparseable, 7 have no contract or date.
- **34 cross events**, defined as the first daily close beyond the card's stop after the card was written. 2 were held at the cross (OI, SMCI); 32 were carded but not held.
- 25 have measured option prices at the cross and 5 sessions later; 9 also have the counter contract priced.
- This is small. Every result below is **exploratory**. After Benjamini–Hochberg, **none of H1–H4 is significant** at q = 0.10 or 0.05.

POET and GRAB are not in the sample:
- **POET:** its 4.14 stop traded intraday (high 4.18) but never closed beyond it.
- **GRAB:** its card exit was the expectation rule, not the stop.

The study uses daily closes, as pre-registered.

## Results

### H1: after a closing stop cross, does holding beat selling? **Not supported. Holding did better more often.**

| Horizon | Events measured | Hold beat selling at the cross | Median hold return vs selling at the cross |
|---|---|---|---|
| 1 session | 30 | 11 (37%) | 0% |
| 3 sessions | 26 | 16 (62%) | +23.6% |
| **5 sessions (primary)** | **25** | **15 (60%, Wilson 41–77%)** | **+12.5%** |
| 10 sessions | 14 | 10 (71%) | +33.3% |

- **The hypothesis was the opposite.** H1 expected holding to win less than half the time; at 5 sessions it won in 60% of cases. The one-sided test p is 0.89, so H1 is rejected in the direction it expected.
- **The next day is usually worse.** Selling the session after the cross would rarely have beaten selling at the cross (37% at 1 session).
- **By thesis at 5 sessions:**

  | Thesis at the cross | Hold beat selling |
  |---|---|
  | Intact | 5 of 8 |
  | Broken | 1 of 3 |
  | Unknown | 9 of 14 |

### H2: does buying the counter-side after the cross beat holding and selling? **Not supported.**

Across 9 measured events, the counter contract was bought at its ask at the cross close and both legs were sold at their bids 5 sessions later:
- **Only 2 of 9 were best:** the hedge beat both holding and selling only for AAL (+0.02) and HSBC (+1.60 per contract).
- **The hedge usually cost more:** the median hedge minus hold was −1.45 per contract. The sign test p is 0.98.

**SMCI shows why.** The 24P cost 3.95 at the 20 Nov close, after the drop, and was 1.85 five sessions later. The +55.8% the monitor recorded on the put was available *during* the 20 Nov session, from a 2.375 entry. Bought after the cross was confirmed at the close, the hedge came too late and too expensive.

**This points to a different hypothesis.** The counter-side works as a planned trigger: entered when its own trigger fires, before or at the cross. It doesn't work as a repair after the cross. That is **H5**, added below for forward testing. It has not been tested here.

### H3: do crosses with the thesis intact recover more often? **Direction as expected; not significant.**

Stock recovery is the close back on the trade's side of the stop after 5 sessions:

| Thesis at the cross | Recovered | Share |
|---|---|---|
| Intact | 6 of 9 | 67% |
| Broken | 1 of 3 | 33% |
| All events with an outcome | 14 of 27 | 52% |

Fisher's one-sided p is 0.36. The direction matches the hypothesis, but there are too few cases to judge.

### H4: do rushed exits give up more? **Too few fills to test; the cases are clear.**

Six sell-to-close fills since 15 Oct:

| Exit | Time (ET) | Fill | Mid at the nearest monitor mark | Fill vs mid |
|---|---|---|---|---|
| SMCI Dec18 25C, 23 Nov | **09:35 (blackout)** | 2.54 | 2.82 (bid 2.71), 16 min later | **−9.9%**, and below that mark's bid |
| OI Dec18 5P, 18 Nov | 15:53 | 0.50 | 0.575, 27 min later | −13.0% (sold at the bid) |
| QBTS Jan15 7P, 1 Dec | 12:15 | 0.38 | 0.445, 143 min away (LOW) | −14.6% (LOW) |
| BILI Jan15 15P, 26 Oct | 11:58 | 2.19 | 2.225, 124 min away (LOW) | −1.6% (LOW) |
| VALE Nov13 13P, 22 Oct | **09:30 (blackout)**, GTC | 0.74 | no mark | — |
| VXX Nov20 17P, 16 Oct | **09:32 (blackout)** | 0.90 | no mark | — |

Exit timing and price:
- **Blackout exits:** 3 of the 6 were filled in the 09:30–09:45 ET opening blackout.
- **Below the mid:** both exits with a close mark were sold 10–13% below the mid.
- **No comparison group:** no exit was sold at or above the mid with a close mark, so the H4 test cannot be computed.

**SMCI, from the fills:**
- **The trade:** bought at 2.26 on 18 Nov, sold at **2.54** on 23 Nov at 09:35 ET. That is a **gain of 0.28 per contract** ($28), not a loss.
- **The "careless selling" cost:** 16 minutes later the mid was 2.82 and the bid 2.71. Selling at the mid would have added about $28, roughly doubling the gain.

## What this means for WP01 (context for ACK, not rules)

1. **A closing stop cross is not a reliable sell signal on these options.** Holding 5 more sessions beat selling at the cross in 60% of measured cases (median +12.5%). This supports your point and the revised design: a cross raises a decision with evidence, never an automatic sell.
2. **Hedging after the cross is too late.** The counter-side bought at the cross close mostly cost more than it saved (2 of 9). The counter-branch should be planned and triggered on its own level, so it is bought before or as the cross happens. That is H5, to be tested forward through the WP01 learning log.
3. **The largest loss we can measure is execution.**
   - Half the exits were sold in the opening blackout.
   - The measurable ones sold 10–13% below the mid.
   - The careful-exit rules (limit at the mid first, never in the blackout, never below the bid) address this directly, and the WP01 log will measure it on every exit.
4. **Thesis intact vs broken may matter** (67% vs 33% recovery), but there are only 12 cases. The WP01 log adds a case at every cross.

## Hypothesis added for forward testing (pre-registered now, not tested)

- **H5.** A counter-branch bought when its own card trigger fires, before or during the session of the primary's stop cross, returns more over 5 sessions than the same contract bought at the close of the cross session.
  - Measured on the WP01 `stop_cross_log.csv` and MarketData closes.
  - Reported once 15 or more events exist.

## Limits

- Small sample: 25 measured events for H1, 9 for H2, 12 for H3, 2 for H4.
- Mostly cards that were not held: 32 of 34. A held position's decision can differ from a carded one, for example on size or other positions.
- Crosses are on daily closes only. Intraday crosses (POET's 4.14) are not in the sample.
- Option values are closing bids and asks. A trader working the mid can do better than the bid.
- SHIFTED prices (the next chain within 3 days) are used in 3 cases and labelled in the CSV.
- "Thesis intact" exists only where a card has a separate invalidation level (12 of 34).
