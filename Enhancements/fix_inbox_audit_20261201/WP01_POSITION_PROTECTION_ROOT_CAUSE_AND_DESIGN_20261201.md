# WP01 Position protection after a fill: root cause and design (for ACK approval)

> **Revision 1, 1 Dec 2026, after ACK's feedback. Section 8 at the end supersedes these parts:**
> - the EXIT_FIRED row in 3.2;
> - the exit ladder in 3.4;
> - the stop and OTO points in 3.6;
> - tests T2 and T9;
> - decisions 2–5.
>
> ACK: some cards will not hold a resting sell. A card is not always closed once the price runs past the stop. We have to learn to reduce the risk with other intelligent trades (SMCI).

Prepared 1 Dec 2026, about 19:40Z. Nothing is built: CLAUDE.md requires ACK to approve the root cause and the design first. The broker was read only (Tastytrade positions and orders). No order was placed, changed or cancelled.

Register rows this package closes (section 28):
- INB-002 no resting exit after a fill (53 mentions)
- INB-009 fired exits not actioned (24)
- INB-075 card repricing never reaches the working order
- INB-098 order quantity differs from the card
- INB-125 resting sell placed off the card's target
- INB-293 a fill on the card's alternative contract has no exit price
- INB-216 target passed with no resting sell
- INB-160 extra condition: entry-only or a hold condition?
- INB-153 time stop too close for a weekend hold

Two rows are moved out (see section 6): INB-198 (trailing after +20%) and INB-265 (put cap ladder).

Older register refs: W16-05, TR-07, F-02, F-03, F-04, INT-08.

## 1. What the account shows right now (Tastytrade, read 1 Dec ~19:30Z)

| Held | Qty | Avg cost | Mark | Working sell | Card exit | State the design would give |
|---|---|---|---|---|---|---|
| GRAB Jan15 3C | 1 | 0.15 | 0.135 | **none** | Expectation exit **fired 25 Nov** (execution_review) | **EXIT_FIRED, 5 sessions unactioned** |
| POET Jan15 3P | **2** | 0.32 | 0.06 | **none** | Hard stop 4.14 **traded 30 Nov**; expectation exit fired 27 Nov. The card's contract is the Jan 4P; this is its **alternative**, which has no exit price | **EXIT_FIRED + QTY_DIFFERS (2 vs card 1) + ALT_CONTRACT_NO_EXIT** |
| AM Jan15 20C | 1 | 1.15 | 1.60 | GTC sell **1.90** (placed 25 Nov) | Card target_option_price **1.80** from 25 Nov (1.72 from 7 Dec, 1.65 from 14 Dec) | **EXIT_PRICE_DIFFERS: replace 1.90 → 1.80** |
| VFC Jan15 22.5C | 1 | 0.50 (filled 19:11Z today) | 0.475 | GTC sell 0.89, placed 19:17Z, 6 minutes after the fill | sheet_2026-12-01 card | **PROTECTED**, the target behaviour |
| SABR Jan15 5.5C | 1 | 0.77 (Jan 2025) | 0.10 | none | No card | **OFF_CARD** (legacy), listed once |
| QBTS Jan15 7P | 0 | 0.56 → sold 0.38 at 17:15Z today | | | Exit actioned | **CLOSED** today |

These are your trades to decide. The design only makes sure the state shows up and keeps showing up until it is resolved.

## 2. Root cause

**1. No single owner of position state (design rule R2, "one owner per fact").**
- Fills and working orders exist only at the broker.
- `ticket_ready.py`, which writes the ticket list with its `FILLED_NO_RESTING_EXIT` flag (commit 1323f35), reads only the hand-typed `fill` and `resting_exit` fields in each `decisions\<TICKER>.json`.
- Of 114 cards on disk, **6 record a fill and 0 record a resting exit**. GRAB, POET, AM and QBTS fills were never typed in.
- So the flag cannot see the unprotected positions, and it would wrongly flag VFC, which is protected.
- The script also runs only from `avs_day.ps1 preclose/eod` (lines 552 and 563).

**2. Fired exits are recorded as prose, not as a state.**
- Each monitor run reads the broker and does see the fire. The 27 and 30 Nov rows of `monitor\execution_review.csv` say "EXPECTATION EXIT FIRED 25 Nov, NOT ACTIONED (2nd session)" in free text.
- But each run starts fresh and re-advises a new price. Nothing carries `fired_at`, nothing counts sessions unactioned, nothing escalates, and nothing keeps it at the top of the push.
- `ticket_ready` has no EXIT_FIRED state. Its states are FILLED, PAST_TIME_STOP, OLD_CARD and WAITING.

**3. An exit price exists only for the card's primary or branch contract.**
- A fill on `contract_alternative` (POET Jan 3P) has no exit price (`ticket_ready.py:156-160, 173`).
- Nothing compares a working order's price or quantity with the card (AM 1.90 vs 1.80; POET ×2 vs size 1). The ticket script reads no broker (`ticket_ready.py:4-5`).
- The card's dated `target_option_price` list (AM) is printed as raw text instead of the price in force today (`ticket_ready.py:249-253`).

**What does work:** the monitors already read Tastytrade positions and orders every run, and the VFC fill today got its GTC sell within 6 minutes. The data is there; what's missing is a tested owner that turns it into a state that persists.

## 3. Design

Lane B, owned by Claude Code, under ACK's 21 Nov ownership rules. Advisory only: the human places every order, the broker is read only, and nothing is placed, changed or cancelled.

### 3.1 One owner: `position_state.py` plus `monitor\position_state.json`

- **New tested script, `data\scratch\workaround\position_state.py`.** Pure functions with no network and no broker access. Inputs:
  1. the broker snapshot the monitor saved this run: positions and working orders as returned by Tastytrade, written to a JSON file;
  2. every live card (`decisions\*.json`, the same reader as `ticket_ready`);
  3. the previous `position_state.json`;
  4. the stock last and close the monitor read for each held underlying, with the fire evidence the card's rule needs.
- **Output:** `monitor\position_state.json`, one row per held contract. Fields: contract, quantity, avg cost, ledger_id, card target and stop, time stop, working exit (order id, price, quantity, time in force), `state`, `fired_rule`, `fired_at`, `sessions_unactioned`, `exit_ticket` (the exact order text) and `flags`.
- **How the monitors run it.** The cloud routines can already stage repo files and run Python in their sandbox, as the 1 Dec runs did. Each monitor run will:
  1. save the raw Tastytrade positions and orders it already fetches;
  2. stage and run `position_state.py`;
  3. commit `position_state.json` back.

  The LLM fetches the data; tested code decides the state.
- **`ticket_ready.py` reads `position_state.json` as its fill and resting-exit source.** The hand-typed `fill` field is used only when no state file exists, and is then flagged `FILL_FROM_CARD_NOT_BROKER`.

### 3.2 States, in the order they lead every report and push

| State | When | Ticket and push |
|---|---|---|
| **EXIT_FIRED** | The card's stop, time stop, expectation exit or a HOLD extra condition has fired. `fired_at` is set the first time and never reset. `sessions_unactioned` counts up each session. | Line 1 of every push, every run, until the position is gone: "EXIT FIRED – NOT ACTIONED: GRAB Jan15 3C ×1, fired 25 Nov, 5 sessions. SELL 1 at ...". The price follows the exit ladder (3.4). |
| **NO_RESTING_EXIT** | Held, no exit fired, no working sell. Covers the target passing with no sell (INB-216). | "REST GTC SELL n at x now". Escalates each run. A new fill gets "NEW FILL: rest GTC at x" on the first run that sees it. |
| **EXIT_PRICE_DIFFERS** | A working sell priced more than the tolerance away from the card's price in force today (dated steps honoured). | "REPLACE order <id> 1.90 → 1.80". |
| **QTY_DIFFERS** | Held quantity differs from the card size with no `scaling_note`, or the working sell doesn't cover the whole position. | Label plus the corrected quantity on the ticket. |
| **ALT_CONTRACT_NO_EXIT** | Held contract is the card's alternative and the card has no exit price for it. | The monitor maps the card's stock target to this contract's option price (it already does this for the primary) and labels it Medium. The card template gains a per-contract exit (3.5). |
| **PROTECTED** | A working GTC sell at the card's price, for the whole held quantity. | One quiet line, no push. |
| **OFF_CARD** | Held contract with no live card (SABR). | Listed once per day, never pushed. ACK decides whether to card or ignore it. |
| **CLOSED** | Was held at the last run, gone now. | One outcome line (entry, exit, P&L, sessions from fire to action) appended to `execution_review.csv`. The state row is retired. |

- **Unresolved exits never hide a ticker.** While a ticker has an EXIT_FIRED or NO_RESTING_EXIT row, its new entry tickets carry the label `HELD_EXIT_UNRESOLVED` and are listed after the exit. Nothing is removed. Rule: rank, don't gate; understood blocks are labelled.

### 3.3 Cards (deep-dive launcher text; INB-293, INB-160, INB-153)

- Every contract a card names (primary, branch, alternative) carries its own `target_option_price` and `max_pay`.
- Each `extra_condition` states `applies: ENTRY` or `applies: HOLD`. HOLD conditions are re-tested after the fill and can raise EXIT_FIRED (POET's SMH < 402.67 case).
- Entry tickets get a label `TIME_STOP_TOO_CLOSE` when two or fewer sessions remain to the time stop and theta exceeds the configured share of the premium per day. It is a label only.

### 3.4 Exit ladder for a fired exit (needs ACK's numbers; held in config)

Proposed, built on your existing rules ("sell at the mid unless a stop has fired"; "never below the bid"; the opening blackout 09:30–09:45 ET):
- **Step 1:** at the first run after the fire, outside the blackout, sell at the mid.
- **Step 2:** if not filled by the next monitor run, mid minus half the spread.
- **Step 3:** at the pre-close run, the bid. The floor is the bid, never below it.
- **Another session:** if the position is still held the next session, restart at step 2 and report the decay since the fire (mark at fire vs now) in dollars.

### 3.5 Configuration

All thresholds go in one versioned file, `config\position_exit_rules_v1.json`, beside `config\trigger_rules_v1.json`. It holds:
- the price tolerance (proposed 0.02);
- the ladder steps;
- the escalation wording;
- the theta threshold for TIME_STOP_TOO_CLOSE (proposed 5% a day);
- the quiet/push rules per state.

No literals in code.

### 3.6 What is NOT in this design (decisions for ACK)

- **No resting option stop orders (recommended).** Stops stay on stock levels as the card writes them. A resting stop-limit on a thin option fires on quote noise. EXIT_FIRED replaces it.
- **No order placement or OTO/OCO bracket orders by the system.** Optionally, entry tickets could be written as one OTO order (buy plus GTC target) for you to place, so the exit rests at the moment of the fill. ACK's choice.

## 4. Tests first: business rules in domain language

Fixtures are the real 25 Nov – 1 Dec broker reads and cards.

1. **T1.** A held contract with no working sell is NO_RESTING_EXIT and leads the list, found from broker data with no hand-typed fill. Fixture: GRAB, 1 Dec.
2. **T2.** A held contract whose card exit fired on 25 Nov is EXIT_FIRED with `fired_at` 25 Nov. Five sessions later, still held, `sessions_unactioned` is 5 and the ticket price follows the ladder, never below the bid. Fixture: GRAB.
3. **T3.** A held quantity above the card size with no scaling note is QTY_DIFFERS. A fill on the alternative contract gets an exit price, labelled Medium (ALT_CONTRACT_NO_EXIT until the card carries it). Fixture: POET Jan 3P ×2.
4. **T4.** A working GTC at 1.90 against a card price of 1.80 in force today is EXIT_PRICE_DIFFERS with "REPLACE 1.90 → 1.80". On 7 Dec the same order is compared with 1.72. Fixture: AM.
5. **T5.** A working GTC at the card price for the full quantity is PROTECTED and never flagged. Fixture: VFC, 1 Dec; today's ticket script would flag it wrongly.
6. **T6.** A held contract with no card is OFF_CARD and never pushed. Fixture: SABR.
7. **T7.** A position held at the last run and gone now is CLOSED, with one outcome row. Fixture: QBTS sold 1 Dec at 0.38 after a 0.56 buy.
8. **T8.** Given `position_state.json`, `ticket_ready` lists EXIT_FIRED and NO_RESTING_EXIT first and labels new entries on the same ticker `HELD_EXIT_UNRESOLVED`, without removing them.
9. **T9.** A HOLD extra condition that flips after the fill raises EXIT_FIRED. An ENTRY condition does not. Fixture: POET SMH, 27 Nov.

## 5. Acceptance against reality

Replay the saved broker reads, monitor reports and cards from 20 Nov to 1 Dec through `position_state.py`. The replay must show:
- GRAB as EXIT_FIRED from 25 Nov;
- POET from 27 Nov (expectation exit) and its stop on 30 Nov;
- AM as EXIT_PRICE_DIFFERS from 25 Nov;
- VFC as PROTECTED.

Forward measures (the outcome scorer, per CLAUDE.md):
- held positions with no working exit and no flag, per session (target 0);
- sessions from fire to action (baseline: GRAB 5+, POET 2+);
- dollars of decay between fire and sale.

## 6. Moved out of WP01

- **INB-198, trailing or partial exit after +20%.** This is a research hypothesis, not a fix. It would be pre-registered before any test (ACK, 16 Oct) and scored on capture data.
- **INB-265, put cap ladder not covering a lower trigger.** This concerns entry pricing on the card, so it moves to WP06 (card integrity).

## 7. Decisions for ACK

1. Approve the single owner: broker reads by the monitors, turned into state by a tested script. Hand-typed fills are no longer the source.
2. The exit ladder: steps and floor in 3.4.
3. An unresolved exit *labels* (does not block) new entries on that ticker.
4. No resting option stop orders; stock-level stops with EXIT_FIRED escalation instead.
5. OTO entry tickets (entry + GTC target in one order): yes or no.
6. SABR legacy position: card it, or list it as OFF_CARD only.
7. Build order once approved:
   1. tests and `position_state.py`;
   2. `ticket_ready` reads it;
   3. the monitor prompt changes (one paste for all three monitors);
   4. the card template additions in `deep_dive_launcher.md`.

   Steps 1–2 are code with tests. Step 3 is the prompt text for you to paste. Step 4 is launcher text. No pipeline run is needed. The monitor prompt changes would go out in the same paste as the waiting thesis v3.1 draft and the quick wins.

## 8. Revision 1: a crossed stop is a decision, not a sell (ACK, 1 Dec 2026)

**ACK's point.** Some cards will not hold a resting sell. A card is not always closed once the price runs past the stop. The goal is to learn how to reduce the risk with other intelligent trades.

**SMCI**, from `monitor\execution_review.csv`:
- **18 Nov:** the SMCI Dec18 25C was bought at 2.26.
- **19 Nov:** the guards fired. The bid was 1.85 and the advice was "exit at the mid (~1.89)".
- **20 Nov:** the override exit line fired at the close. The bid was 1.14.
- **23 Nov:** the stock came back to 24.53 and the call's bid recovered to 2.12.
- **The missed hedge:** the card's counter-branch, the Dec18 24P, was live on 19–20 Nov but went unbought (cap 2.00, "only after the call is sold"). The monitor recorded **+55.8% available** on it on 20 Nov.
- **Two different readings of the outcome:**
  - **What the review row shows:** the 23 Nov row reads "2.26 entry / 2.54 exit".
  - **What ACK says:** the trade still lost a little through careless selling.
  - **To settle:** check the exit price against the Tastytrade fills before the record is used as evidence.

Selling at the stop would have taken the loss and lost the recovery. The counter-side put was the mitigation already on the card.

### 8.1 Changes to the design

**(a) Each card states its exit mode.**
- `RESTING_GTC`: the target rests at the broker.
- `MANAGED`: no resting sell, by design. Examples: thin options, event trades, or ACK's choice.

NO_RESTING_EXIT is raised only for `RESTING_GTC` cards. A `MANAGED` card shows "managed: no resting sell by design" and the price to watch, and is never escalated for having no sell.

**(b) EXIT_FIRED is replaced by STOP_CROSSED – DECISION NEEDED.**

When the stop, time stop or a HOLD condition is crossed, the push leads with the name, how far past the stop it is (price and ATR), and a decision pack. **Nothing says "sell now".** The pack holds:
- **Thesis:** the card's invalidation level, which is separate from the stop. Is it intact or broken?
- **Macro:** the macro read the trade depends on.
- **Decay:** the cost of waiting, as theta per day in dollars.
- **Recovery evidence** (8.3): how often this kind of cross has come back.

It also gives the options, each priced live, within the permitted expressions (long shares, long calls, long puts, or combinations):

| Option | What it does | Shown with |
|---|---|---|
| Hold | Keep the position with a stated reason and a re-check level or time | The reason is recorded; the decay per day |
| Hedge with the counter-side | Buy the card's counter contract (for example SMCI 24P against the 25C), sized by delta, so a further move against the trade is offset and a recovery is kept | The cost, the net position after the hedge, and the loss if the stock keeps going vs if it comes back |
| Roll | Sell this contract and buy more runway (later expiry or another strike) when the thesis holds but the timing has slipped | Net debit or credit; the new breakeven |
| Reduce | Sell part of the position (for example 1 of POET's 2) | What is kept and what is banked |
| Exit, carefully | Sell the whole position | The careful-exit rules below |

**Careful exit** (this replaces the 3.4 ladder; numbers held in config):
- Limit orders only.
- Start at the mid.
- Step down only between monitor runs.
- Never sell below the bid.
- Never sell in the 09:30–09:45 ET blackout unless ACK chooses to.
- Re-check the spread before each step.
- Each step is recorded, so "careless selling" can be measured: fill against the mid at the time.

**Decision tracking.** A STOP_CROSSED row stays at the top every run until ACK records a decision: hold with a reason, hedge, roll, reduce or exit. It then becomes that state, with its review level. It is never closed automatically.

**(c) Every stop-cross decision is a learning record.**

`position_state.py` writes one row per cross to `monitor\stop_cross_log.csv`. Each row holds the card, the stop, how far past it the price is, the decision taken, and the prices of every option at that moment.

The post-close monitor then fills in the outcome at 1, 3, 5 and 10 sessions:
- what each option would have returned (hold, hedge, roll, reduce, exit), counterfactually, from `option_marks.csv` and the price store;
- what the decision actually returned.

**(d) Short option legs are not assumed.** A credit spread or covered call to reduce risk would need ACK's approval. They are not on the permitted list (shares long only, long calls, long puts, combinations).

### 8.2 Tests replaced and added

- **T2 (replaces).** A held call whose card stop was crossed on 19 Nov is STOP_CROSSED with `crossed_at` 19 Nov. The push lists hold, hedge (SMCI 24P at its live price), roll, reduce and careful exit, each priced, with no "sell now" line. Fixture: SMCI, 19–20 Nov.
- **T9 (replaces).** A HOLD condition that flips after the fill raises STOP_CROSSED – DECISION NEEDED. An ENTRY condition does not. Fixture: POET SMH, 27 Nov.
- **T10.** A `MANAGED` card with no working sell is never NO_RESTING_EXIT and is never pushed for it.
- **T11.** A recorded decision ("hold, reason X, review below 21.50") moves the row from STOP_CROSSED to HELD_AFTER_CROSS. It is raised again only when the review level is crossed.
- **T12.** A careful-exit ticket never prices below the bid and never falls in the opening blackout without the override.
- **T13.** Each stop cross writes one `stop_cross_log.csv` row. Its 1/3/5/10-session outcomes fill in on later runs: SMCI shows the recovery by 23 Nov, and the counter-put's value on 20 Nov.

### 8.3 Learning from what we already hold (pre-registered research, never a gate)

`execution_review.csv` already records every stop, guard and expectation fire since October (428 rows). The study, with its hypotheses written down before the results are seen (ACK, 16 Oct):
- **H1.** After a card's stop is crossed, the option's value 5 sessions later is higher than the sell-at-the-cross price in fewer than half the cases. Measure: share with a Wilson interval; split by thesis intact vs broken.
- **H2.** Buying the counter-side contract at the cross loses less over 5 sessions than either holding or selling. Measure: mean and median return per option, after spreads.
- **H3.** Crosses with the thesis intact recover more often than crosses with it broken. Measure: difference in recovery share.
- **H4.** Exits sold in the first 15 minutes, or below the mid, give up more than exits sold at the mid later. Measure: fill vs mid at that moment ("careless selling", measured).

The sample is small at first (crosses since October). Results are context for ACK's decision on each cross and never rules, until ACK says otherwise. They are reported with Benjamini–Hochberg at q = 0.10, with a 0.05 column alongside.

**Study result (1 Dec, exploratory; `STOP_CROSS_STUDY_RESULTS_20261201.md`).**
- **H1 was not supported.** Holding 5 sessions after a closing stop cross beat selling in 15 of 25 cases (median +12.5%).
- **H2 was not supported.** A counter-side bought at the cross close was best in only 2 of 9; it is too late and too expensive. H5, the counter-branch on its own trigger, is added for forward testing.
- **H3 is in the expected direction but tiny:** intact recovered 6 of 9, broken 1 of 3.
- **H4 could not be tested.** 3 of 6 exits were sold in the opening blackout, and the measurable ones 10–13% below the mid.
- **SMCI was in fact sold at 2.54 against a 2.26 cost, a gain of $28.** The mid 16 minutes later was 2.82.

The decision pack shows these figures as context. Fix to the SMCI record: section 8's "the trade still lost a little" is corrected by the fills.

### 8.4 Decisions replaced

ACK, in place of decisions 2–5 in section 7:
- **2′.** Approve STOP_CROSSED – DECISION NEEDED, with the five options, in place of an automatic exit.
- **3′.** Approve the exit mode per card (`RESTING_GTC` or `MANAGED`). Which should be the default for new cards?
- **4′.** Hedges use long options only (counter-side calls or puts). Should credit spreads or covered calls ever be considered? They are not currently permitted.
- **5′.** Approve the learning log and the pre-registered study H1–H4. I would run the study on the data held before building, so the decision pack starts with evidence.

Decisions 1 (single owner of position state), 6 (SABR) and 7 (build order) stand.
