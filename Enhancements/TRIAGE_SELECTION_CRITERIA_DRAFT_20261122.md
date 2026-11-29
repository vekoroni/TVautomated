# Triage selection criteria: draft for ACK's approval

**Superseded on 22 November 2026 by `TRIAGE_ASSESSMENT_CRITERIA_DRAFT_20261122.md`.** Kept for the record; do not approve this version.

22 November 2026. Draft by Claude Code (Lane B). Nothing is built or changed. It becomes the rule only when ACK approves it.

## Why this is needed

Today the criteria are written by the triage chat each session, so they move:

- On 18 and 20 November the rule was "liquidity first, then money and trigger state, then Lab rank".
- On 23 November it became a points table (liquidity 3/2/0, pays at half target +2, money 1.5/0.5/0, and so on).
- The merged list follows neither. On 23 November its top eight are all side-change names, placed above names the batch rule ranked higher.

None of these is in the repo, the skill or the standard prompt. Nothing in any of them measures how much the option could pay.

## Principles the draft follows

These are ACK's standing decisions, not new ones:

- Intelligence, not scoring. Triage orders and explains; the human decides.
- Rank, never gate. No name is dropped by triage.
- Lead with the option: cost, what it could be sold for, IV.
- Missing is never neutral. A blank is said to be blank.
- Catalysts are bonuses. An earnings date is a disclosure, never a reason to rank down.
- No price gate. Price is a label.

So the draft uses **ordered questions, not points**. A name is placed by the first question that separates it from another. Every answer is a measured value with its source.

## 1. Who is triaged

Unchanged, and set by code:

- Lab verdict GO_LIMIT or MANUAL_REVIEW, in the Lab's order, in batches of 30. Batches 1 to 4.
- ACK's manual selection from the Lab basket, as its own list in ACK's saved order. Triage never re-orders or re-sides a selection.

## 2. Which side

Both sides are always priced. The side shown first is chosen on stated evidence, and the row lists each item with its value:

| Evidence | Source |
|---|---|
| The Lab's side | Hand-off |
| Board money for the side: with, mixed, against | Macro context file |
| Macro regime for the next 1 to 5 sessions | Macro file |
| Strength against SPY over 5 and 20 sessions | Pack |
| Price against its 20 and 50-session averages | Pack |
| The day's move against the market | Pack |

**Proposed rule for a side change.** Triage may show the side opposite the Lab first only when board money is against the Lab's side and at least two of the measured price items agree. Otherwise the Lab's side stays first and the disagreement is written in the row. A side change is a flag on the row. It is not a reason to rank the name higher.

## 3. The order within a triage

Five questions, asked in this order:

| # | Question | Answer used | Source |
|---|---|---|---|
| 1 | Is there a contract that can be traded? | Liquidity tier A, then B, then C | Live or saved quote, 11 November tier rule |
| 2 | What could the option be sold for if the thesis is right, on time? | Sale price at the target divided by cost, highest first | Trade preparation sheet, re-priced live |
| 3 | How close is the entry? | In the entry zone or a pre-trigger limit is open; then trigger accepted; then waiting | Hand-off levels, live price |
| 4 | Is money with the side? | With, then mixed, then against | Macro context file |
| 5 | Otherwise | Lab rank | Hand-off |

Notes on the questions:

- **Question 1 groups, it does not remove.** Tier C names stay on the list, below A and B, labelled. On 23 November 83 of 120 names were tier C, so this question does most of the sorting today.
- **Question 2 is the new one.** It puts payoff into the order for the first time. Where it cannot be priced, the row says why and sits after the priced rows of its tier.
- **Question 3 uses the any-time rule.** There is no 15:50 condition.

## 4. What is shown on every row and never moves the order

- The what-ifs, with the sale price in each case.
- IV rank with the history behind it, and 30-day IV against our forecast.
- What a 2x, 5x and 10x would need.
- Earnings inside the hold.
- Premium over the cap.
- Side change against the Lab.
- A stale quote, with its age.
- For a manual selection: current, stale or not on the hand-off.

## 5. The merged list

One rule for new and carried names alike: the five questions in section 3. Side change and priority card are flags. A carried name keeps its levels and is marked carried; it is not moved up or down for being carried.

## 6. What is not a criterion

- Any points total or composite score.
- Price of the stock.
- A catalyst or an earnings date.
- How long a name has been on the list.
- Whether a card already exists.

## 7. Where the rule would live

- The questions, their order and the tier limits in one versioned file, `config\triage_criteria_v1.json`.
- The triage prompt and the merge prompt point to that file and may not restate or change the rule.
- The triage check recomputes the order from the row's own columns and reports any row out of place, as a warning.
- The trade preparation sheet supplies question 2.

## Decisions for ACK

1. **Ordered questions or points?** The draft uses ordered questions, to stay with "intelligence, not scoring". The 23 November points table is the alternative.
2. **Should payoff come second, after liquidity?** The draft says yes. On 23 November's saved quotes every one of the top ten paid 1.4x to 1.65x at its own target, so this question separates names less than it will once strikes are compared.
3. **The side-change rule in section 2.** Is "board money against, plus two measured price items" the right bar, or should the chat be free to change side on judgement with its reasons stated?
4. **Tier C names.** Keep them on the list below A and B, as drafted, or list them separately?
5. **Does the merged list use the same rule**, with side change as a flag only?

## What approval would start

Small Lane B changes, test-first: the config file, the two prompt edits, the order check in the triage check, and question 2 wired from the trade preparation sheet. No pipeline code is involved.
