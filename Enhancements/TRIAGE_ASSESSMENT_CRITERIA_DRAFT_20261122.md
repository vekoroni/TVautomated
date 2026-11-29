# Lane B triage assessment criteria: draft for ACK's approval

22 November 2026. Drafted by Claude Code (Lane B). **Approved by ACK on 22 November 2026 as drafted, with all seven recommendations.** Built the same day: criteria in `config/triage_assessment_v1.json`, assessment in `data/scratch/workaround/triage_assessment.py`. The file keeps its draft name so earlier references still resolve. It replaces `TRIAGE_SELECTION_CRITERIA_DRAFT_20261122.md`, written before the Evening inputs were understood.

## What this is

Triage stays. This makes it consistent: Lane B works out the same facts for every name, by code, from the pipeline's own data, and the triage chat starts from that sheet and adds judgement.

The pipeline supplies facts. Lane B qualifies. Codex's Evening route is one input on the row, never a filter. ACK decides.

## Why it is needed

- The triage rule has been written by the chat each session and has changed (liquidity-first on 18 and 20 November, a points table on 23 November). The merged list follows neither.
- No version of it measures what the option could pay.
- Triage sees 120 of the 346 names the Lab publishes as ready. The other 226 are never looked at.
- Codex's labels judge each name on one saved contract and the long holding clock. On 21 November's run that gives 3 "Evening qualified". The same data, with Lane B choosing the contract, shows 62 of the 120 with a liquid contract for a move expected inside 20 sessions (illustrative rule; see decision 3).

## Principles

ACK's standing decisions, applied:

- Intelligence, not scoring. Ordered questions, no points.
- Rank, never gate. Every name stays on the sheet with its state and reasons.
- Lead with the option: contract, cost, what it could be sold for, IV.
- Think tank: every name carries the what-ifs, answered with a number or left open.
- Missing is never neutral.
- Buy more time than the move needs. Never drop longer-dated contracts.
- One pricer. Every price and cost comes from `domain\option_valuation.py`.
- Catalysts are bonuses; an earnings date is a disclosure. No price gate.

## 1. Which names are assessed

| Group | Count on 21 Nov | Treatment |
|---|---|---|
| Ready Lane-A names | 346 | All assessed by code |
| ACK's manual selection | as saved | Assessed in ACK's order; never re-ordered or re-sided |
| Lane-A names waiting for trigger | 140 | Decision 5 |

The Lab's verdict and rank still decide which names reach Lane B. Nothing here changes that.

## 2. What the assessment works out for every name

Seven questions, each answered from named data, each with its source and time.

| # | Question | Answer | Source |
|---|---|---|---|
| 1 | What is the opportunity, and is it still open? | Side, thesis, trigger, first target (median), full target, stop; thesis state | Hand-off |
| 2 | When? | Median arrival and the long hold, both in sessions | Hand-off, Evening assessment |
| 3 | Which contract? | Lane B's choice per side from the saved quotes, with the Lab's contract always shown beside it | Both-side quote inventory |
| 4 | What could it be sold for? | Net dollars per contract and return at the first target and the full target, on the expected dates | Shared pricer; the card's own cases where published |
| 5 | What if? | Late, half move, lower IV, stall, at the stop, a far bigger move; what 2x, 5x and 10x need | Shared pricer, Multiple Matrix |
| 6 | What is the context? | IV rank with its history, IV against our forecast, the profit clocks, board money, earnings in the hold, Codex's route and reasons | Run files, macro context, Evening assessment |
| 7 | What is missing? | Every gap named | All of the above |

### Question 3 in detail: choosing the contract

For each side, from the saved quotes:

1. **Usable quotes only:** bid, ask and IV all above zero. A zero IV is treated as missing.
2. **Liquidity tier** by ACK's 11 November rule: A, B or C.
3. **Runway**, in this order of preference:
   - `FULL`: expiry covers the long hold plus the governed buffer (the card's own `minimum_required_dte`).
   - `MEDIAN_ONLY`: expiry covers the median arrival plus the same buffer, but not the long hold.
   - `SHORT`: neither.
4. **The assessment contract** is the tier A or B contract with the best runway class, and within that the highest net return at the first target (decision 4).
5. The Lab's contract and the triage's earlier contract are always listed, whatever their tier or runway.

The premium cap is a label on the contract, not a filter.

## 3. The state Lane B gives each name

Labels on the row. None removes a name.

| State | Meaning |
|---|---|
| `TRADEABLE_WITHIN_20` | Median arrival within 20 sessions, and a tier A or B contract with `FULL` or `MEDIAN_ONLY` runway exists on the thesis side |
| `TRADEABLE_LONGER` | The same, with a median arrival beyond 20 sessions |
| `NO_LIQUID_CONTRACT` | No tier A or B contract with runway; the best tier C contract is shown |
| `WAITING_FOR_TRIGGER` | The thesis has not triggered; a pre-trigger limit may still apply |
| `THESIS_CLOSED` | The Lab marks the thesis invalidated or its outcome reached |
| `ASSESSMENT_INCOMPLETE` | An input is missing; the row says which |

Codex's route sits beside this state on the row. Where the two disagree, both are shown with their reasons.

## 4. The order

Ordered questions. A name is placed by the first one that separates it from another.

1. **State**, in the order of the table above.
2. **Net return at the first target** on the assessment contract, highest first.
3. **How close the entry is:** in the entry zone or a pre-trigger limit open; then trigger accepted; then waiting.
4. **Board money for the side:** with, mixed, against.
5. **Lab rank.**

Shown on every row and never moving the order: the what-ifs, IV rank, the profit clocks, earnings in the hold, premium over the cap, side change, quote age, Codex's route.

## 5. Side

Both sides are assessed and priced. The thesis side is the Lab's. The chat may put the other side first on stated evidence (decision 6). A side change is a flag, not a reason to rank higher.

## 6. What the triage chat adds

The sheet is the starting point, not the answer. The chat adds what code cannot:

- the narrative, its lifecycle stage and who is in control;
- the challenge to the thesis;
- the judgement what-ifs (the macro read flips; do nothing);
- the choice among the candidate contracts, with its reason;
- the side, where it disagrees with the Lab.

The chat may not restate or change the criteria. A row it moves out of the sheet's order carries its reason.

## 7. What it is not

- Not a score and not a probability. The profit clocks have evidence on 41 names; they are shown as counts.
- Not permission to enter. Entry validation is separate.
- Not live. It runs on the Evening's saved quotes. Everything is re-priced on the live chain before a ticket.
- Not a change to the Lab's verdict, rank or contract.

## 8. What it depends on

| Need | State |
|---|---|
| The Evening assessment on the live Lab | Codex's release; today the live hand-off reads "not published" |
| The both-side quote inventory, with field names settled and zero IV marked | Codex (receiver finding M4); exists in the replay only |
| Names for the two levels | Decision 1 |
| The shared pricer in Lane B | Done, 22 November |
| The assessment on the prefills | Done, 22 November |

Until the inventory is live, the assessment can run on the Lab's own contract and the tested contracts for the Lab's side, and says so.

## Decisions for ACK

| # | Decision | Recommendation |
|---|---|---|
| 1 | Names for the two levels now both called "target" | "First target (median)" and "full target", shown together in every output |
| 2 | The clock for the 1 to 20-session window | Median arrival sets the window. The long hold sets how much time to buy |
| 3 | The runway rule | Prefer a contract that outlasts the long hold plus the governed buffer. Where no liquid one exists, accept one that outlasts the median arrival plus the buffer, and label it `MEDIAN_ONLY` |
| 4 | How the assessment contract is chosen among liquid contracts with runway | Highest net return at the first target. The Lab's contract is always shown beside it |
| 5 | Coverage | All 346 ready names assessed by code. The 140 waiting for trigger assessed too, in their own group, since a pre-trigger limit is the before-the-herd entry |
| 6 | When the chat may put the other side first | Board money against the Lab's side, plus two measured price items agreeing. Otherwise the Lab's side stays first and the disagreement is written on the row |
| 7 | Which names the chat triages | For the first week, no change: the Lab's batches 1 to 4, with the assessment and its order shown as columns. Compare what the assessment order would have chosen against what was carded. Then decide whether the chat's batches follow the assessment order |

Decision 7 is deliberately cautious. It lets the assessment be watched against a week of real triage before it changes which names the chat sees.

## How it would be accepted

- Reproducible: the same files give the same sheet.
- The card's own cases on the sheet equal the card's, as already shown on the replay.
- Run on Codex's replay and on one live session, with every state count reported.
- After a week: how many carded names sat in the assessment's top 30, 60 and 120, against the Lab's batch order.

## What approval would start

Lane B only, test-first, no pipeline code:

1. A config file for the criteria (`config\triage_assessment_v1.json`): the window, the tiers, the runway classes, the order.
2. The assessment itself, as one script writing `triage_assessment_<session>.csv` and `.md` for all assessed names.
3. The assessment columns and order on the triage prefill and the selection prefill.
4. The triage and merge prompts pointing to the criteria file, with no rule of their own.
5. The order check in the triage check, as a warning.
6. The day script running it after the hand-off and packs.
