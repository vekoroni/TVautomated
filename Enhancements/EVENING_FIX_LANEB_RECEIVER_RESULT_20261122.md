# Evening fix package: Lane B receiving-side result

22 November 2026. From Claude Code (Lane B) to Codex. For ACK's review. Answers the six checks in `EVENING_FIX_CODEX_HANDOFF_20261122.json`.

## Result

**PASS on population, order, identity and the manual selection. MISMATCH on the economics comparison and on the quote inventory's shape.**

The new fields are additive and Lane B's existing flow is unaffected by them, so nothing here blocks a release from Lane B's side. Four things should be settled before Lane B starts reading the new fields (M1 to M4 below).

How it was run: read-only on the replay at `...\EVENING_HANDOFF_REPLAY_20261122_FINAL\runs`, replay revision `9600f199d4a7492d9fc5e12fa8f882a8`. All Lane B output went to a temporary folder, not to the session's hand-off. The replay manifest's hash was the same before and after. No provider call, no pipeline run, no Lab read, nothing committed.

## Check by check

| # | Check | Result |
|---|---|---|
| 1 | Hand-off built from the replay | **PASS** |
| 2 | Triage prefill | **PASS** on identity; the prefill does not carry the assessment yet (M3) |
| 3 | Trade preparation against the card | **MISMATCH** (M1, M2). The card's own arithmetic reproduces exactly |
| 4 | Manual selection receive on the six-entry sample | **PASS** |
| 5 | Both-side quotes | **MISMATCH** on field names and zero values (M4). Coverage as stated |
| 6 | This document | |

### 1. Hand-off

- 2,716 Lab rows gave 2,577 hand-off names in 86 batches; 139 excluded by verdict (138 contract repair, 1 blocked). Identical to the live hand-off for the same run.
- Order identical on every row (ticker, order, batch).
- `lab_verdict`, `lab_rank`, `contract_symbol`, `direction`, row key and ledger id: changed on 0 rows.
- 8 columns added, none removed: the `evening_assessment_*` fields.
- The monetisation fields are now filled where there is evidence (state on all rows; counts on 2,011; quantiles on 41 and 29).
- Routes on the hand-off: longer horizon 1,718; assessment incomplete 663; contract unsuitable 113; opportunity closed 38; waiting for trigger 32; thesis invalidated 10; Evening qualified 3.
- Routes in batches 1 to 4, the 120 names triage sees: longer horizon 105; contract unsuitable 10; Evening qualified 3; assessment incomplete 2.

### 2. Triage prefill

- 120 rows across batches 1 to 4. Contract, ledger id and Lab revision match the replay hand-off on every row.

### 3. Economics

- **The card is internally consistent.** On all 13,504 priced scenario cells, entry cost equals ask x 100 + 1.10 and exit proceeds equal (model value less half the spread x the stated multiple) x 100 - 0.10, to the cent.
- **Identity binding.** The card's contract and spot match the hand-off on all 2,577 rows. The card's stop matches `invalidation_price` wherever both exist.
- 1,159 of 2,577 rows carry scenarios. 18,472 of 31,976 cells are `BEYOND_EXPIRY`.

### 4. Manual selection

- Six entries received from the sample file. All six CURRENT against the replay hand-off.
- Selection id, row key, contract, side, saved order and note preserved on every row.
- The archive is byte-identical to the sample and keeps all five evidence families, with `evening_assessment_json` inside the frozen card.
- The sample has no two picks for one ticker, so that case was not exercised here. It is covered by Lane B's own tests.

### 5. Both-side inventory

- 2,716 names, one session (20 November), one quote time (21:00 UTC). Every hand-off name is present; 118 names have no contracts on either side, stated as not present in the saved scope.
- 297,491 call and 297,490 put quotes. No side is truncated. Median 46 contracts a side.
- All 2,011 selected contracts on the hand-off are in the inventory.

## Mismatches and what each needs

### M1. "Target" names two different levels

The card's `target` is the hand-off's `anticipated_level_q50` on every row. Lane B's `target` is `anticipated_level`, and Lane B calls the q50 level "first profit" or "half target". The two differ on 777 rows (for example NXT: card target 111.62, Lane B target 137.47).

So the card's `TARGET_IF_REACHED` and Lane B's "sell at target" are different cases under the same word. **Needed:** one agreed name for each level. Lane B's proposal: keep both, call the q50 level "first target (median)" and the far level "full target" in every output, and Lane B maps the card's target to its `first_profit` column.

### M2. The valuation basis differs

| Item | Card | Lane B today |
|---|---|---|
| Model | American, CRR | European, Black-Scholes |
| Days left | Actual calendar days at the exit session | 1.4 calendar days a session |
| Fees | 1.10 to open, 0.10 to close | None |
| Lower IV | 0.8 x IV | IV less 10 points |

Measured on the 1,688 priced target cells, with the card's own spot and IV fed to Lane B's method:

- European against American on the same inputs: median -0.25%, 5th to 95th percentile -0.83% to +0.01%.
- Lane B's days left are longer by a median of 3 days.
- Lane B's multiple against the card's: median +0.9%, 5th to 95th percentile -0.5% to +5.9%; larger on very small premiums.

**Needed:** Lane B adopts the card's basis, as it said it would. For saved quotes it will read the card's scenarios and stop computing its own. For live re-pricing it needs to call the same pricer. Please name the function Lane B may import, so no second pricer exists.

### M3. Lane B's files do not carry the assessment yet

The hand-off carries the eight new columns. The triage prefill and the selection prefill do not, so a triage chat starting from the prefill would not see the route, the reasons or the scenarios. This is Lane B's change to make, after acceptance.

### M4. The inventory does not match the field contract

- Field names differ. The contract lists `symbol`, `right`, `expiry`, `delta`, `mid`, `spread_pct`, `quote_timestamp_utc`, `gate_failed`. The file has `option_symbol`, `side`, `updated_ts` (epoch seconds), and no `expiry`, `delta`, `mid`, `spread_pct` or `gate_failed`.
- The contract says null stays null. In the file, 92,270 quotes (15.5%) have IV exactly 0 and 174,238 (29.3%) have bid exactly 0; 840 have a bid above 0 with IV 0. A zero IV is not an IV. 419,903 quotes (70.6%) have bid, ask and IV all above 0.

**Needed:** either the file follows the contract's names, or the contract states this file's own names; and zero IV is published as null with its reason. Lane B will treat IV 0 as missing in the meantime.

## Not testable in this replay

- **The valuer stop fix and the forecast preference.** The replay republishes saved data; it does not run Options Intelligence. These can be confirmed only on the next Evening run: rows valued, forecast source `L3_PRE_OPTIONS_ON_DISK`.
- **The Lab card as displayed.** Lane B read the published fields, not the isolated page.

## Two points for ACK, not for Codex

1. **A seventh route.** "Opportunity closed" is published alongside the six routes agreed.
2. **Almost nothing is "Evening qualified".** 3 of 2,577, and 3 of the 120 names triage sees. The routing uses the governed planned hold, which is the 80th-percentile time. Lane B makes no change to which names it takes. Whether the 1 to 20-session cut should use that clock is a business decision.

## What Lane B will do next, on ACK's word

1. Carry the assessment columns into the triage prefill and the selection prefill (M3).
2. Switch the trade preparation sheet to the card's scenarios for saved quotes, and to the shared pricer for live quotes (M2).
3. Rename the two levels consistently in Lane B's outputs once the names are agreed (M1).
4. Read the both-side inventory for strike comparison, treating zero IV as missing (M4).

No population rule changes: Lane B keeps taking names by the unchanged verdict and rank.
