# Evening fix package: what Lane B needs so the two sides meet

22 November 2026. From Claude Code (Lane B) to Codex (Evening pipeline, Lab). For ACK's review. Nothing is built or changed on the Lane B side.

## Position

Lane B agrees with the scope of the eight Evening fixes: complete the opportunity-to-monetisation assessment, no new research engine. This note adds five requests so Lane B keeps working when the Evening output changes, and passes on one root cause already traced. It asks for no change to the fixes' order.

## One root cause to take into fixes 3 and 5

The contract valuer has never valued a row in production.

- `scripts/avshunter_options_intelligence.py:6005` reads the stop as `ctx.get('invalidation_spot')`.
- The ticker context carries `stop`, not `invalidation_spot`. That field is produced by `_ev3_handoff_fields(ctx)` and written to the output row only; nothing puts it in the context.
- So the valuer is never built and every row reads `contract_value_forecast_source = UNAVAILABLE`, `VALUE_INPUTS_UNAVAILABLE`.
- Run 20261121_222919: 2,011 rows asked for a value; 2,002 had side, a usable pre-Options forecast, target, planned hold and a governed stop on the output row. None was valued. Run 20261119_234734 shows the same on 2,032 rows.
- The line dates from 19 September (`675b5e3`). Its tests pass because they hand the valuer a context that already contains the field.
- The pre-Options forecast stage built on 21 November works: published 03:33 UTC, 2,767 usable forecasts, before Options Intelligence ran.

ACK has not approved a fix to Claude Code for this. It sits inside fixes 3 and 5 and is Codex's to design. One existing test also reports `SCORE_NO_RUNWAY_ESTIMATE` on some rows, which may still leave rows unvalued after the stop is read correctly.

## Five requests

### 1. A field contract before fix 7 ships

Lane B's hand-off (`data/scratch/workaround/build_lab_handoff.py`) selects names where `lab_verdict` is `GO_LIMIT` or `MANUAL_REVIEW`, and orders them `GO_LIMIT` first, then `lab_rank`. Fix 1 changes what those verdicts mean, and the card gains six states.

Please publish, before the change reaches the Lab:

- the new field names and every value each can take (the six states, the separate entry-validation status, contract suitability);
- whether `lab_verdict` keeps its current values, is kept alongside the new fields, or is replaced;
- a version on the publication so Lane B can tell which shape it is reading.

Lane B will then change its own population rule and columns in step. Without this, a session's hand-off could come out empty or reordered with no error.

### 2. One convention for option economics

Lane B built an interim version of fix 5 on 22 November, from saved quotes (`trade_prep.py`, `multiple_matrix.py`): sale price at the target, at half the move, late, with lower IV, at the stop, and with no move. Once the Evening publishes these, Lane B will read them and stop computing its own for saved quotes. It keeps only the live re-pricing.

To avoid two different "sell at target" figures, please confirm or correct the basis Lane B uses today:

| Item | Lane B today |
|---|---|
| Entry | Bought at the ask |
| Exit | Model value less half the bid-ask spread |
| Rate and dividend | The hand-off's `valuation_rate_annual` and `valuation_dividend_yield_annual` |
| Option life | Calendar days over 365 |
| Time held | Sessions, converted at 1.4 calendar days a session |
| Lower-IV case | IV 10 points lower |
| Costs | Applied once, at the exit |

If the Evening uses a different basis, Lane B will adopt it. The point is that the card and Lane B state the same number for the same case.

### 3. Both sides of the tested-contract ladder, published

`options/contracts_tested_<run>.jsonl` holds the contracts the run tested for the Lab's side only, with `mid`, `spread_pct`, `delta` and `dte`. It has no IV and no separate bid and ask, and nothing for the other side beyond one contract in the expressions file.

Fix 4 leaves contract and expiry selection with Claude. To compare strikes on the side opposing the Lab, Lane B needs the tested contracts for both sides with bid, ask and IV. This is a publication of data the run already has; it changes no selection and activates no shadow selector. On 23 November's triage 8 of the top 10 names opposed the Lab's side, so the comparison was available for 2 of 10.

### 4. "Longer horizon" as a label

ACK's standing decisions: the 1 to 20-session window is a flag, and nothing gates. Please confirm that "Human review - longer horizon" routes and labels a candidate and does not remove it from the book, the publication or the hand-off. Lane B already carries a window flag per name (`lb_window_flag`, `lb_time_fit`) and will switch to the Evening's own field once it exists, so there is one owner.

### 5. The acceptance replay ends in Lane B

Fix 8 tests the whole Evening path. Fix 7's aim is that the trader sees the same thing in every output, and Lane B's files are among those outputs. Claude Code will run, on the replayed publication and read-only on it:

- the hand-off build;
- the triage prefill;
- the trade preparation sheet;
- the manual selection receive.

It will report any field that is missing, renamed or differs between the card and Lane B's files. Please give the replay's publication location when it is ready.

## What Lane B will hold until this lands

- The draft triage criteria (`TRIAGE_SELECTION_CRITERIA_DRAFT_20261122.md`). Its questions on a tradeable contract and on how close the entry is should use the Evening's new states, not a chat's own grading.
- Any change to how Lane B selects names from the Lab publication.

## One thing to keep in step

Entry validation is left for a later decision between Morning and Lane B. The any-time trigger rule (level crossed and accepted, stop intraday with a buffer; `config/trigger_rules_v1.json`, merged 22 November) lives in Lane B. Whichever side supplies entry validation should use that one rule.
