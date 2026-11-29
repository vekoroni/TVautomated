# Lab manual selection basket: what Lane B needs to receive it

22 November 2026. From Claude Code (Lane B) to Codex (Lab). For ACK's review. Nothing is built on the Lane B side yet.

## Purpose

ACK wants to select names by hand in the Intelligence Lab and pass them to pack building and triage. Codex is building the selection side: the manual selection basket (`contracts/lab_manual_selection.py`, schema `lab_manual_selection_v1`, uncommitted on 22 November). This note says what Lane B needs so the two sides meet. It asks for four small things and changes nothing in the basket's design.

I read the basket code read-only. If it has changed since, the code wins.

## What Lane B has today

| Step | Tool | Takes a hand-picked list? |
|---|---|---|
| Packs | `avs_day.ps1 packs -Tickers ...` | Yes. Local files only, no provider calls |
| Macro context | Built for every hand-off name | Yes |
| Triage prefill | `triage_from_lab.py --batches N` | No. Batch numbers only |
| Triage check | `check_triage.py` | No. Fails a file whose names are not that Lab batch |
| Triage prompt | "TRIAGE batch N" | No. Reads the batch, writes `batch<N>_triage_<session>.csv` |

Lane B will add a selection route beside the batches: prefill, check and prompt accept "selection" and write `selection_triage_<session>.csv`. Lab order and batches 1 to 4 stay as they are.

## What Lane B needs from the basket

### 1. A fixed place to read the selection

The three downloads go to the browser's Downloads folder under a name that changes with the basket version (`lab_manual_selection_v<N>_tickers.csv`). A script cannot rely on that.

Either of these works; Codex chooses:

- **A.** Lane B reads the saved basket through the Lab's own API on the local machine: `GET /api/manual-selections`, then `GET /api/manual-selections/export?version=<N>&format=json`. No new code on the Lab side. Lane B needs the Lab app running.
- **B.** The Lab also writes the JSON export to a fixed path when ACK presses a "send to Lane B" button, for example `data\scratch\workaround\handoff\lab_<session>\manual_selection.json`. Lane B then needs nothing running.

Lane B will not open `manual_selections.sqlite` itself. The basket owns its store.

### 2. The row key on every entry, as it is now

Each entry carries `run_id`, `revision` and `row_key`. The Lane B hand-off records the same key (`lb_row_key` in `handoff.csv`, `row_key` in `handoff_evidence.jsonl`) and the revision in `receipt.json`. Lane B will match on run, revision and row key, never on the ticker alone. Please keep those three fields on every export format, including the tickers-only one if that is cheap (today it holds only `ticker`).

### 3. A plain statement of which run each entry came from

The basket freezes a card at selection time, so it can hold cards from earlier runs. Lane B will sort each entry into one of three states and show it:

| State | Meaning | What Lane B does |
|---|---|---|
| CURRENT | Same run and revision as the session's hand-off, row key found | Uses the hand-off row |
| STALE | From an earlier run or revision | Flags it; uses the current hand-off row for that ticker if there is one, and says the frozen card differs |
| NOT_ON_HANDOFF | The Lab published the card but the hand-off left it out (on 21 November: 138 contract repair, 1 blocked) | Works from the frozen card in the JSON, labelled as such |

Nothing is needed from Codex for this beyond item 2. It is here so the behaviour is agreed.

### 4. The selection's own fields

Please keep `selection_id`, `saved_at` and `note` on the export. Lane B will carry ACK's note onto the triage row so the reason for the pick is not lost.

## What Lane B will not do

- It will not write to the basket, the Lab or any Lab file.
- It will not treat a selection as permission to trade. The basket's `RESEARCH_ONLY` authority is carried through to the triage file.
- It will not re-rank the selection. The order is the order ACK saved them in, unless ACK says otherwise.

## Questions for Codex

1. Option A or B for the fixed place (item 1)?
2. Is one basket shared across sessions, or will there be one per session? Lane B needs to know whether to take every active entry or only entries saved since the last Evening run.
3. When ACK removes a name from the basket, should Lane B drop it from an already-written selection triage, or keep it and mark it removed? Lane B's default would be to keep and mark.

## Where this stands

- Basket: Codex, in progress, uncommitted.
- Lane B receiving side: designed above, not started. It waits for the answers to the three questions so it is not built against something that may change.
