# Earnings IV run-up: results (28 Nov 2026)

study_status: RESEARCH_ONLY · decision_authority: NONE · prereg_sha256 `a844a5accebf879722e2230c7dd7df4598a29328f0053fe04346db1999f2fcfe`

Pre-registration: `EARNINGS_IV_RUNUP_PREREG_20261128.md`, frozen before any outcome was computed. Data:
- **Option chains:** Phantom `chain_snapshots`, opened `mode=ro`.
- **Earnings dates:** the MarketData earnings schedule cache.
- **Sample:**
  - 2,722 tickers read;
  - 2,278 primary events, reports from 1 Oct to 26 Nov 2026;
  - 623 sensitivity events;
  - a control pool of 400 random tickers.

The full numbers are in `EARNINGS_IV_RUNUP_RESULTS_20261128.json` (all cells); one row per event is in `EARNINGS_IV_RUNUP_EVENTS_20261128.csv`.

## 1. Answers in one paragraph

**The herd reliably comes before earnings, but on this season's data a buyer could not profit from its arrival.** IV on the event expiry rose well above the market from 20 sessions before the report:
- mean +21.0 vol points, median +11.7;
- higher than on event-free names in 82% of events.

The rise builds steadily, **with no late window that holds most of it**: about half comes in the last five sessions. Buying the ATM call and put at T-10 and selling both at T-1, before the report:
- lost 8.7% against the same trade on event-free names, after spread and fees;
- lost in 63% of events.

The IV rise is real, but theta and the spread take more than it gives.

## 2. Confirmatory family (Benjamini–Hochberg q 0.10, with the q 0.05 column)

| Test | Statement | n (report dates) | Result | 95% interval | p | Verdict |
|---|---|---|---|---|---|---|
| HE1-E1 | Event-expiry ATM IV rises more than the market from T-10 to T-1 | 1,535 (34) | mean **+12.8 vol pts**, median +5.8, 76% positive | +10.1 to +17.5 | 0.0001 | **PASS** (both q) |
| HE1-E2 | The same on the runway expiry (28+ days) | 380 (22) | mean **+3.6**, median +1.5, 64% positive | +2.1 to +6.5 | 0.0001 | **PASS** (both q) |
| HE2-E1 | Most of the T-20 to T-1 rise comes in the last 5 sessions | 944 (32) | S = **0.54** (10.2 of 19.1 pts) | 0.45 to 0.62 | 0.18 | not passed: about half, not most |
| HE2-E2 | The same on the runway expiry | 42 (4) | S = 0.28 | -0.18 to 0.43 | 1.0 | not passed; only 4 report dates |
| HE3-E1 | Buying the event-expiry ATM call + put at T-10 and selling at T-1 beats controls after spread and fees | 1,531 (35) | mean **-8.7%** excess, median -8.3%, 37% positive | -11.4% to -5.8% | 0.9997 | **FAIL** |
| HE3-E2 | The same on the runway expiry | 321 (20) | mean **-8.4%**, median -4.6%, 41% positive | -12.4% to -3.3% | 1.0 | **FAIL** |

## 3. When the rise happens (mean excess rise from T-20, vol points, primary sample)

| Session | T-15 | T-10 | T-8 | T-5 | T-4 | T-3 | T-2 | T-1 |
|---|---|---|---|---|---|---|---|---|
| E1 event expiry | 2.2 | 5.6 | 8.5 | 9.5 | 11.3 | 13.0 | 16.8 | 21.0 |
| E2 runway expiry (n at T-1 = 71) | 2.4 | 2.9 | 2.6 | 3.6 | 5.1 | 4.7 | 7.0 | 6.7 |

- **Event expiry:** the rise starts around T-18 and steepens in the last four sessions. Half of it is in place by about T-5.
- **Runway expiry:** it rises a third as much, and less steadily.

## 4. Exploratory (labelled; not confirmatory)

| Cell | Measure | n | Mean | Median | Share positive | Note |
|---|---|---|---|---|---|---|
| HE1-E1 | k = 5 | 1,539 | +8.7 | | 73% | all pass BH |
| HE1-E1 | k = 15 | 1,388 | +15.8 | | 79% | all pass BH |
| HE1-E1 | k = 20 | 1,031 | +21.0 | | 82% | all pass BH |
| HE3-E1 (excess return) | k = 5 | | -8.0% | | 41% | |
| HE3-E1 (excess return) | k = 15 | | -11.0% | | 34% | |
| HE3-E1 (excess return) | k = 20 | | -11.6% | | 34% | |
| ATM call + put, mid to mid, E1 | k = 10 | 1,535 | +6.2% | 0.0% | 49% | at the mid the IV rise roughly pays the theta; spread and fees turn it negative |
| Single ATM call, E1 | T-10 to T-1, ask in, bid out | 1,535 | -28.7% | -40.4% | | |
| Single ATM put, E1 | T-10 to T-1, ask in, bid out | 1,535 | -41.8% | -58.7% | | |

The single-leg loss is wide because the event expiry is short-dated (theta accelerates) and its spreads are wide.

**Coverage:**
- **Primary:**
  - 170 events had no expiry after T-1 for E1;
  - 1,372 failed the 20-control minimum for E2, because Phantom stores expiries out to about 50–60 days only.
- **Sensitivity:** 623 events, reported in the JSON.

## 5. What this means for the card and the trade

- **"Is the herd coming?" For earnings, yes, measurably.** The event expiry's IV rises into the report in about four events out of five. That is intelligence the card can show.
- **The rise alone isn't a trade.** Buying calls and puts to sell into the run-up lost money on average, before the report and with no direction view. The rise doesn't pay the theta and the spread.
- **The herd's bid helps a trade that is already right on direction.** If a card's contract spans earnings, IV on that expiry tends to rise into the report, so selling before the report captures that IV and avoids the crush.
- **The rise concentrates in the expiry that holds the event.** The runway expiry (28+ days) gets about a third of the rise and less crush. That fits the runway rule.

## 6. Data findings and implementation notes (no definition changed)

1. **Phantom's `expiration_ts` is stored in two conventions:**
   - 16:00 ET on most dates;
   - 00:00 UTC on some (for example 9 and 16 Oct), which reads a day early in New York.

   The study takes the expiry from the OCC symbol. Any other reader of `expiration_ts` should do the same. This is a data-accuracy item for the register.
2. **The run's process guard stopped the read twice,** for processes that do not write Phantom:
   - a Codex pytest run whose file name contained "phantom_";
   - a test that starts the orchestrator in a test harness.

   The guard now ignores pytest processes. The cached extract made each resume exact.
3. **Market-wide control:** the median change on event-free names over the same dates and a similar DTE, as pre-registered.

## 7. Limits (as pre-registered)

- One season (Q3 2026), in a high-volatility regime.
- Scheduled earnings dates, not confirmed actuals.
- End-of-day quotes.
- Survivors only.
- No per-ticker run-up: each ticker has one event. A per-ticker "how this name behaves into earnings" needs earlier seasons' dates, which means MarketData historical earnings and provider calls: ACK's decision.
