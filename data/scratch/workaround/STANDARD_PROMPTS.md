# AVSHUNTER standard daily prompts (copy and paste; no dates to edit)

Everything below reads today_context.json, so it picks up the session, run, Lab revision and hand-off folder by itself.

**How we work (ACK, 22 Nov 2026): an options data-mining intelligence think tank, built on the pipeline.** Every function asks "what if" and answers it with a number from our own data (run files, Lab hand-off, price store, live chain), with its source and time. Lead with the option: contract, cost, IV and IV rank, and what it could be sold for. A what-if that cannot be answered stays on the page as an open question; it is never dropped. Required on every triage row that is carded, every deep dive and every review: what if the move comes late (twice the expected time); what if it is only half as big; what if IV falls after entry; what if price stops at the next wall or the 52-week level; what if the other side is right; what if the macro read flips; what if a different strike or expiry were used; what if the move is far bigger than expected (2 and 3 SD, and what 5x and 10x need); what if nothing happens; what if we do nothing. The trade preparation sheet (trade_prep_<session>.md in the hand-off folder, built by trade_prep.py) answers the priced ones from saved quotes: re-answer them on the live chain.

## 1. Night before: macro, then the evening pipeline (PowerShell)
```powershell
& "C:\Users\ACKVerissimo\AVSHUNTER-Intelligence\data\scratch\workaround\Run-MacroThenEvening.ps1"
```

## 2. Morning: hand-off and packs for batches 1-4 (PowerShell)
```powershell
& "C:\Users\ACKVerissimo\AVSHUNTER-Intelligence\data\scratch\workaround\avs_day.ps1" evening
foreach ($b in 1..4) { & "C:\Users\ACKVerissimo\AVSHUNTER-Intelligence\data\scratch\workaround\avs_day.ps1" packs -Batch $b }
```

## 3. Triage, one chat per batch (change only the batch number, 1 to 4)
```
TRIAGE batch 1. Read C:\Users\ACKVerissimo\AVSHUNTER-Intelligence\data\scratch\workaround\today_context.json and use its session, run_id, handoff_lab_revision and split_handoff folder. Read the latest macro (data\macro\macro_intelligence_latest.json and the macro board), the batch packs for that session, and the newest merged_triage_*.csv in the previous session's hand-off folder (mark each name carried, changed or new). Full ranked list, puts and calls both sides, relaxed 52-week rule, no Bigdata.com. Use exactly the columns in data\scratch\workaround\templates\triage_columns_v1.csv, fill pays_at_half_target and ret_at_half_target_at_ask for every row (pays = return at the ask above zero), and start money_tag with one word (WITH, MIXED or AGAINST) for the side chosen. Every deep-dive prompt section must ask for the narrative lifecycle stage (1 emergence to 7 breakdown, the story against price) and the market players' behaviour, and let both drive the reason to buy or sell. Write batch<N>_triage_<session>.csv and deep_dive_prompts_<session>_b<N>.md to the session's hand-off folder. Decision column left empty.
```

## 3b. Triage my manual selection from the Lab basket (one chat; no batch number)
First, in PowerShell, with the Lab app running: receive the basket, then build the packs it lists.
```powershell
& "C:\Users\ACKVerissimo\AVSHUNTER-Intelligence\data\scratch\workaround\avs_day.ps1" selection
```
```
TRIAGE SELECTION. Read C:\Users\ACKVerissimo\AVSHUNTER-Intelligence\data\scratch\workaround\today_context.json and use its session, run_id, handoff_lab_revision, split_handoff folder and manual_selection_prefill. The prefill is my manual selection from the Intelligence Lab basket: one row per pick, in the order I saved them. Keep that order, keep every row (several picks for one ticker are separate rows) and keep selection_id on every row. Do not change a pick's side or contract: say in contract_why if you disagree, and leave the pick as selected. Read selection_state on each row: CURRENT uses the hand-off row; STALE and NOT_ON_HANDOFF come from the card frozen when I picked it, so say what is out of date and never swap in the current row for that ticker (it is in selection_counterpart for comparison only); INTEGRITY_MISMATCH is reported, not triaged. A selection is research intent only: it changes no verdict and grants no permission. Read the latest macro, the packs for these tickers and the selection note file beside the prefill. Apply the same standards as a batch triage: the columns in data\scratch\workaround\templates\triage_columns_v1.csv, pays_at_half_target and ret_at_half_target_at_ask on every row, money_tag starting with WITH, MIXED or AGAINST, the any-time entry and stop wording, the what-ifs, no Bigdata.com. Write selection_v<N>_triage_<session>.csv (N = the basket version in the prefill's name) and deep_dive_prompts_<session>_selection.md to the selection folder beside the prefill. Decision column left empty. Then run the check line in the selection note file.
```

## 4. Merge into the triage board (one chat, after all four batches land)
```
MERGE TRIAGE. Read C:\Users\ACKVerissimo\AVSHUNTER-Intelligence\data\scratch\workaround\today_context.json for the session and hand-off folder. Merge that session's batch1-4 triage files into the Merged Triage board (https://claude.ai/artifact/UwvrEHpcNr3HokvuSaUAsW) and the newest merged_triage_*.csv: one row per ticker, latest triage wins, a short history line of earlier sessions, keep every name live (no greying): carried names not re-triaged keep their levels, are marked CARRIED for screenshot re-validation and are ranked with the new ones; drop a name only when its thesis is invalid (price traded through its stop line intraday, or closed past it where the card sets stop_basis close); there is no age limit. Align sector stance, side fit and execution class of every row, carried ones included, to the newest data\macro\macro_intelligence_latest.json. After 10:00 ET, re-quote the option spreads of every fix-contract row live. Add the live tape check at the top (indices, VIX, every sector, open positions from Tastytrade, names firing or killed against their trigger and stop lines, at any time in the session: an entry needs acceptance (2 consecutive 5-minute closes beyond the level, or a held retest), a stop acts intraday at the level plus 0.25 ATR14). Put the copy-and-paste deep-dive prompt and a Copy button under each ticker name, ending with the narrative lifecycle and market-players line. Write merged_triage_rolling_<session>.csv to the hand-off folder and republish the board at the same link.
```

## 5. Deep dive
Use the Copy button under the ticker on the board.
