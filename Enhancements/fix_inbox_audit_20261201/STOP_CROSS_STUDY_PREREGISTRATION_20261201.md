# Stop-cross study: pre-registration (written before any result is computed)

Written 1 Dec 2026, about 19:55Z, by Claude Code. ACK asked for the study on 1 Dec ("Yes, run the study"). It follows WP01 revision 1, section 8.3.

The study is research only (CLAUDE.md rule 6d; ACK, 16 Oct). It is never a gate, a score or a rule: results are context for ACK's decision on each cross. Nothing in this file may be changed after the results are seen. Any later change is added as a dated amendment, and the original text stays.

## Data, as held on disk; no provider calls

| Use | Source |
|---|---|
| Cards: side, contract, stock stop, counter contract, invalidation | `data\scratch\workaround\handoff\*\decisions\<TICKER>.json`. Only the unversioned file per folder; `_vN` copies are skipped |
| Stock daily closes | `data\canonical\historical_prices.sqlite`, table `ohlcv_daily`, opened **read-only** |
| Option bid/ask at a session's close | `data\scratch\workaround\monitor\option_closes.csv`, falling back to the last `option_marks.csv` run of that session |
| Held positions and fills | `monitor\execution_review.csv` (MANAGE rows) and the cards' `fill` field |
| Exit fills for H4 | Tastytrade filled sell-to-close orders from 15 Oct 2026 (read-only) |

## Definitions

- **Stop level.** The card's `stop`. If it is a number, use it. If it is text, use the first price after "below" (for a call) or "above" (for a put). A card with no stop that can be parsed is excluded, and the exclusions are counted.
- **Side.** Taken from the card's contract code: C is a call, P is a put.
- **Cross event.** The first session D, after the card's hand-off date, on which the stock's daily close is beyond the stop: below it for a call, above it for a put. For a held position, D must be on or after the fill date. A card contributes at most one event.
- **Groups.** HELD (the position was held at D) and CARDED (it was not). The primary analysis pools both, because the question is what the contract did after the cross, whoever held it. HELD is also reported on its own.
- **Horizons.** h = 1, 3, 5 and 10 sessions after D. **h = 5 is primary.**
- **Sell value at the cross.** The option's bid at D.
- **Hold value at h.** The option's bid at D+h.
- **Hold beats sell.** bid(D+h) > bid(D).
- **Stock recovery at h.** The close at D+h is back on the trade's side of the stop.
- **Thesis intact at D.** The card has a separate thesis or campaign invalidation level (`invalidation.campaign`, `invalidation.trade`, or the text "thesis ends above/below X"), and the close at D has not passed it. Cards without one are UNKNOWN and are left out of H3.
- **Hedge.** At D, buy the card's `contract_counter` at its ask(D) and keep the original contract. At D+h, both are sold at their bids.
  - Hedge result: [bid_orig(D+h) + bid_ctr(D+h) − ask_ctr(D)] − bid_orig(D), per contract, in option dollars.
  - Hold result: bid_orig(D+h) − bid_orig(D).
  - Sell result: 0.
  - All three are compared in the same units.
- **Measured only.** If a price is missing at D or D+h, the outcome is MISSING. Nothing is modelled into the primary results. A secondary, modelled estimate may be added later, labelled MODEL, and kept apart.

## Hypotheses (as in WP01 section 8.3, made exact)

- **H1.** At h = 5, hold beats sell in fewer than half of the crosses with measured prices.
  - Test: one-sided binomial against 0.5, with a Wilson 95% interval.
  - Reported overall and split by thesis intact vs broken.
- **H2.** At h = 5, the hedge result is better than both the hold result and the sell result.
  - Test: the median paired difference (hedge − hold), and the share of events where hedge > max(hold, sell), with a sign-test p-value.
- **H3.** Thesis-intact crosses show stock recovery at h = 5 more often than thesis-broken crosses.
  - Test: two-proportion difference, Fisher exact, one-sided.
- **H4.** Exits filled 09:30–09:45 ET, or below the mid at that moment, give up more than exits filled at or above the mid later in the session.
  - Measure: fill minus the mid at the nearest monitor mark in the same session, as a % of the mid. A mark more than 60 minutes from the fill is labelled LOW and reported apart.
  - Test: Mann–Whitney, one-sided.

The four primary p-values are adjusted with Benjamini–Hochberg at q = 0.10, with a 0.05 column alongside.

## What is reported whatever the result

- The number of cards, the number of events, exclusions with their reasons, and missing-price counts at each horizon.
- Every event as one row, with its numbers, so ACK can read the cases (SMCI, POET, GRAB, OI and others) directly.
- A null or underpowered result is reported as found. With a small sample, the result is labelled exploratory and is never used as a rule.


## Amendment 1, 1 Dec 2026, about 20:10Z

Made after the event list was built and before any H1–H4 statistic was computed.

The event list showed two problems:
- Option prices from the monitor files are missing at D+5 for most events, because the monitors stop marking a contract once its card lapses.
- Stops written with "<" or ">" (GRAB, POET) were not parsed.

The changes:
1. **Primary option price source.** The Phantom store `data\phantom\phantom_history.db`, table `chain_snapshots`, opened read-only. It holds MarketData chains captured at the close. ACK, 28 Nov: options data comes from MarketData; Tastytrade quotes are a cross-check only. The monitor files (`option_closes.csv`, `option_marks.csv`) become the fallback, and every price is labelled with its source.
2. **Shifted dates.** If no MarketData chain exists on D or D+h (the store has no chains on some sessions, e.g. 12, 16 and 23 Nov), the first chain on a later session within 3 calendar days is used, labelled SHIFTED. If there is none, the price is MISSING.
3. **Stop parsing.** A text stop also accepts "<" in place of "below" (call) and ">" in place of "above" (put).

The hypotheses, horizons, tests and thresholds are unchanged.
