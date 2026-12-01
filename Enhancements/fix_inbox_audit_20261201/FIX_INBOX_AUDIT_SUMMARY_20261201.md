# Were the fixes raised by past runs implemented? Fix-inbox audit, 18 Oct – 1 Dec 2026

Prepared 1 Dec 2026 for ACK. Read only: nothing in the pipeline, the registers or the routines was changed.

## Answer

**No, most were not.** The scheduled runs (triage, the three monitors, deep dives and thesis) wrote their fix candidates to `data\scratch\workaround\lessons\fix_inbox`. That is 153 files and about 1,170 candidate lines. Collapsing repeats within each period gives **541 issue rows**. The same core issues recur across periods, so the number of distinct problems is lower.

| Status | Rows | Meaning |
|---|---|---|
| OPEN | 213 | No sign of a change |
| PARTIAL | 194 | Some of it is built, usually a flag or warning, but the behaviour the fix asked for is missing |
| IMPLEMENTED | 59 | Visible in current code or the live prompt, with file:line or commit evidence |
| SUPERSEDED | 61 | The thing it concerned was retired (USMI, enrichment, economic_events, strategy layer, 15:50 close rule, batch1, Brent → WTI /CL) |
| ONE-OFF | 14 | A single trade or session observation, not a system fix |

By period (OPEN / PARTIAL / IMPLEMENTED / SUPERSEDED / ONE-OFF):

| Period | Open | Partial | Implemented | Superseded | One-off |
|---|---|---|---|---|---|
| 18–31 Oct | 57 | 60 | 25 | 34 | 8 |
| 1–12 Nov | 45 | 51 | 15 | 17 | 1 |
| 13–20 Nov | 61 | 44 | 9 | 8 | 4 |
| 21 Nov–1 Dec | 50 | 39 | 10 | 2 | 1 |

## Why: the inbox was never merged

The inbox README says a monitoring chat merges the inbox into `fix_register.csv` and moves files to `processed\`. The last full merge was **17 Oct**. The change log's 18 Nov entry confirms that the 18 Oct – 17 Nov inbox was never merged.

- `fix_register.csv` has 127 rows raised in October and only 10 in November (V18-01..10). The last review was 18 Nov.
- **255 of the 541 rows** have no reference in either register (`fix_register.csv` or `Enhancements\FIX_STATUS_REGISTER_20261121.md`).
- V18-01..10 all still read "Proposed", although four are in the live code. The commits the register cites for V18-01..05, 07 and 10 are not in this repo's git history.
- Two rows marked "Built" on 14 Oct, F14-07 and F14-09, recurred on 19–22 Oct.

## The issues that recur in every period (highest cost)

1. **No resting exit after a fill, and fired exits sit unactioned.** PARTIAL/OPEN. Cases: OI 5P was re-advised 33–40 times; GRAB has had no resting exit for 12+ sessions; POET, QBTS and SMCI. `ticket_ready.py` flags FILLED_NO_RESTING_EXIT (commit 1323f35), but there is no exit at fill time, no escalation, no "EXIT FIRED – NOT ACTIONED" line in the monitors, and the flag depends on fills being typed in by hand.
2. **Orders not placed when criteria are met, with no reason recorded.** PARTIAL. Missed: AAL, ATEN, UHS, CPNG, PEP, LFST, TEVA, QQQ, HSBC, BAC, NVDA. The ticket-ready list exists. The 15:40 ET push and the "sent / not sent + reason" receipt were never built, and resting entry legs are written as plain DAY limits.
3. **`macro_state.json` stale.** PARTIAL, raised in every period, about 145 mentions. Its only writer is the scheduled triage, which has not completed since 25 Nov. Monitors label it provisional, but nothing refreshes it.
4. **`today_context.json` not rolled or refreshed.** PARTIAL. `refresh_context` exists (`ticket_ready.py:445`) but nothing triggers it after deep dives. On 1 Dec it still showed session 2026-11-30, and the `sheet_2026-12-01` hand-off was not registered.
5. **Scheduled triage out of step with the Lane B queue/sheet hand-off.** OPEN. It fires before the hand-off exists and stops silently when a triage file is present. The triage and monitor prompts still use the 25% spread gate, while `check_triage` uses the 11 Nov liquidity tiers.
6. **Monitor universe and timing.** PARTIAL/OPEN. The saved monitor prompts list only `split_*`, `morning_*` and `recard_*` folders, not `lab_*` or `sheet_*`. There is no late-run or missing-output alarm, and no thesis heartbeat. The prompts still describe the 15:45/15:50 close checks, which the 22 Nov any-time trigger rule replaced.
7. **Sector mapping and ticker packs.** OPEN. Names are mapped to a sector ETF by GICS label only, with no override list (NOK, LYFT, CNR, AMKR, ADRs). Packs carry only SPY/QQQ/IWM/SMH/XLK (`tools\ticker_pack.py:49`) and no 5-minute bars, so the "two 5-minute closes" triggers cannot be verified.
8. **Macro builder data.** OPEN/PARTIAL.
   - Normalised labels are not recomputed from their raw fields.
   - One build carries several values for the same quantity.
   - GEX is stamped without daylight saving.
   - The VIX override is incomplete (root-cause note, gap 1b).
   - The VIX vintage fix is still uncommitted in the release folder.
9. **Lab contract and direction.** OPEN.
   - Contract selection: on 30 Nov, 1,500 of 2,667 chosen contracts were Tier C and 1,430 expired before the hold.
   - MISSING_GOVERNED_HOLD_SESSIONS on 34 of 40 sampled packs.
   - No NO_DIRECTION class.
   - `lab_verdict` is MANUAL_REVIEW on every row.
10. **Valuation and data traps.** PARTIAL.
    - IV is not solved from the mid.
    - Discrete dividends and borrow are not handled.
    - Tastytrade `corr-spy-3month` still leaks into prompts (seen 16–18 Nov).
    - The `dividend-next-date` trap is not handled.

## Corrections made while merging

- **Draft prompt cited as evidence.** Several rows cited `THESIS_ROUTINE_PROMPT_v3_1_20261201.txt`, the thesis draft written on 1 Dec and **not yet pasted**. Where the same behaviour is already in the live v3 prompt, the evidence now points to v3. Three rows (A158, D38, D44) depend on draft-only text and are marked "not in place until ACK pastes it".
- **Spot checks.** I re-checked several IMPLEMENTED claims and they hold: commits 1bf0802, 1323f35, 9c7b2af, b53bc55, 7f604d1 and b109afc exist, and `refresh_context` and FILLED_NO_RESTING_EXIT are in the code. The other IMPLEMENTED rows rest on the agents' cited evidence and were not re-checked one by one.

## Limits

- Routine prompts were checked from their saved copies in `Enhancements\macro_automations_v3\`. The live copies are in the Claude app; they matched on 30 Nov and 1 Dec.
- Skill files (ticker mining, 52-week check) are not in the repo. Skill-level fixes were checked against the cached plugin copies, or marked as not verifiable.
- About 15 macro-builder and Lab rows are OPEN because no change was found, not because the defect was proven to persist.
- The theme column in the merged CSV is assigned by keyword and is only a rough grouping. The "Other" group is large, so use the per-issue rows for decisions.

## Before deleting anything

- The fix candidates live **on disk**, in `fix_inbox`, and the thesis and monitor outputs are on disk too. Deleting the claude.ai routine run sessions loses only their transcripts, not the fixes.
- **Do not delete or move** `data\scratch\workaround\lessons\fix_inbox`, the monitor folder or the thesis folder until these rows are merged into ACK's register. For 255 rows, the inbox and this audit are the only record.

## Files

- `fix_inbox_audit_merged_20261201.csv`: all 541 rows. Columns: slice, issue_id, theme, status, first/last seen, mentions, lane, what broke, proposed fix, register ref, evidence, note, source files.
- The per-period CSVs and builder scripts are in the session scratchpad, which can be cleared. The merged CSV here holds all their rows.
