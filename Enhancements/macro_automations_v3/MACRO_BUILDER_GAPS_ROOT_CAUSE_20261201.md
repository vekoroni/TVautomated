# Macro gaps found by the 1 Dec thesis: root cause and fix design (for ACK)

Written 1 Dec 2026. Read only: no code, config or prompt was changed. Each fix below needs ACK's approval first (CLAUDE.md working rules).

The 1 Dec thesis (`dropbox\macro\thesis\macro_thesis_2026-12-01.md`, Key findings 1–5 and rows V6, V8) reported four gaps.

## Summary

| # | Gap the thesis reported | What is really happening | Measured owner today | Fix type |
|---|---|---|---|---|
| 1 | Four VIX fields ran on the 27 Nov close (23.81) while the build had checked 30 Nov (21.96) | Two faults. (a) The collector built a term structure from legs of different dates: on 30 Nov at 22:34Z Cboe's VIX and VIX9D were still from 27 Nov, while VIX3M and VVIX were from 30 Nov. (b) The builder overwrites only part of the LLM-written volatility fields with measured values. | (a) **Already fixed this morning, but not committed.** (b) Still open. | (a) commit and verify; (b) builder code |
| 2 | No Brent price in the measured core | ACK set the oil benchmark as **WTI /CL from tastytrade** (27 Nov). /CL is measured, but it never reaches the files the thesis reads. Brent is fetched only as EIA spot, which runs 7 days behind. | `dropbox\market_data\tastytrade_futures_latest.json`; the board's measured sheet | Thesis prompt (route it in). Adding Brent is a config choice for ACK. |
| 3 | The breadth counts of new highs and lows were lost with the US Money Index | **Not lost.** The board measures them (S3.3): on 30 Nov, of 3,064 tickers, 46 made new 252-session highs and 25 new lows. The thesis does not read the board. | `macro_board\output\measured_sheet_latest.md` | Thesis prompt (route it in) |
| 4 | No Fed-path field | **It exists.** `fed_path_model` (S6) is built from /SR3 settlements. It is CONTEXT_ONLY, and its pre-registered check has not been run because it is waiting on ACK. The thesis does not read it. | `lab_macro_latest.json` → `macro_operating_cycle.narrative.driver_readings.policy.dimensions.fed_path_model` | Thesis prompt (route it in), plus the ACK decisions already pending |

**Common root cause for gaps 2–4 (my omission on 30 Nov).** The v3 thesis prompt defined the measured core as the four builder files only. It left out the measured outputs that the board and the operating cycle already produce. ACK's S8 scope (28 Nov) keeps those outputs out of the pipeline's macro packet. So their only route into the thesis is to read them directly. Gaps 2–4 were never missing data. They were a reading list that was too short.

---

## Gap 1: stale VIX in the decision fields

### Evidence
- `dropbox\market_data\archive\vol_complex_20261130_223405.csv`:
  - VIX 23.81 `obs_date 2026-11-27` (age 3 days, still marked `data_status OK`).
  - VIX9D 24.10, also dated 27 Nov.
  - VIX3M 22.63 and VVIX 100.91, both dated 30 Nov.
- `report_20261130_223405.json` `vix_term_structure`:
  - `vix_spot 23.81`, `contango_ratio 0.9504` (that is 22.63 / 23.81, mixing dates three days apart).
  - `term_vintage_skew_days 3`, so the skew was recorded, yet the ratio was still computed.
- `avshunter_vix_engine_v3.csv` (yfinance, checked against FRED VIXCLS) had 21.96 for 30 Nov. The builder applied it to `vix_spot` and the `volatility` block.
- `build_macro_json.py` `apply_market_data_overrides` (around line 1199): the measured override updates `vix_spot`, `volatility.{regime, signal, vix_spot, vix9d, vix3m, vvix, spread}`, `vix_contango` and `vix_term_regime`. It does **not** touch:
  - `volatility.contango_ratio`, `front_end_slope` or `front_end_inverted`. `_vix_term_regime` computes these at line 1034, but they are never written.
  - `put_gate.vix_level` / `vix_level_current`. The model writes this (prompt line 563).
  - `forward_bias_layers.vix_term`. The model writes this too (prompt line 550).
  
  Those fields keep whatever the model copied from `report_json`. On 30 Nov that was 23.81. The model's own conflict flag shows the choice: "official CBOE VIX close status STALE …; FRED VIXCLS 23.81 used as primary". So it picked the 27 Nov FRED value over the checked 30 Nov yfinance close.

### Root cause
- (a) **Collector:** `TERM_MAX_VINTAGE_SKEW_DAYS = 3` let legs from 27 Nov and 30 Nov form one curve.
- (b) **Builder:** measured values overwrite only some of the fields the model writes, and nothing checks that the model's VIX numbers match the measured VIX.

### What has already changed (found during this review)
Uncommitted edits in `C:\Users\ACKVerissimo\AVSHUNTER-release-20261129`, saved 1 Dec 08:28Z. The author is not recorded; it was not this session.
- `Enhancements/colab/avshunter_market_intelligence_v5_4_3.py`:
  - `TERM_MAX_VINTAGE_SKEW_DAYS` goes from 3 to **0**.
  - A new guard, `contracts.macro_volatility_sources.aligned`, requires all legs to share one session, and that session must be the last completed one (`AVSH_SESSION_CUTOFF`). Otherwise the result is `TERM_STRUCTURE_STALE`.
- `avshunter_vix_engine_v4_1.py`: records `VIX9D_Obs_Date`, `VIX3M_Obs_Date` and `VIX_Term_Alignment`, and computes the structure only when the legs are ALIGNED.
- **Result:** today's captures (09:43Z and 16:39Z) show every leg dated 30 Nov and `term_vintage_skew_days 0`. In the 16:47Z build all four fields agree at 21.96 (`put_gate.vix_level 21.96`, `contango_ratio 1.0305`).

### Fix design for what is still open (b)
In `apply_market_data_overrides`, after the existing VIX block:
1. Write `volatility.contango_ratio`, `front_end_slope` and `front_end_inverted` from `overrides`, which come from `_vix_term_regime`, the measured source. Do this only when `VIX_Term_Alignment == ALIGNED`. Otherwise set them to null and add the flag `ACTIVE: VIX term legs not aligned`. Never fall back to the model's figure.
2. Set `put_gate.vix_level` (and `vix_level_current`, if the model wrote it) to the measured VIX.
3. **Consistency check:** any VIX figure the model wrote in `put_gate` or `forward_bias_layers.vix_term` that differs from the measured VIX by more than the tolerance gets the flag `ACTIVE: model VIX <x> differs from measured <y>`. The layer is labelled `MODEL_SCORE_ON_STALE_INPUT`. Its score is left alone: it is a model score, and rule 6 says we label it, never rescore it.
4. **Tolerance:** use the 0.05 VIX points ACK already approved (merged design Q1, 27 Nov), read from its config owner. Do not write it as a literal.

### Failing test (domain language)
"When the measured VIX for the last completed session is 21.96 with aligned term legs, and the model's draft says 23.81, the published put gate, contango ratio and VIX layer all show 21.96, or are flagged as differing from it. No decision field carries a VIX from an earlier session." Fixture: the 30 Nov 22:34 capture together with the 30 Nov 23:35 build.

### Also needed for (a)
Someone has to own and commit this morning's edits. Pin them with the test "legs from different sessions never form a curve", using the 30 Nov capture as the fixture. Their tests (`tests/test_source_recovery.py` and others) are uncommitted too.

---

## Gap 2: oil (Brent)

### Evidence
- **ACK decision (27 Nov, merged design):** the oil benchmark is the WTI front month via tastytrade /CL, with FRED DCOILWTICO as the cross-check and a roll 5 business days before last trade.
- `tastytrade_futures_latest.json` (16:43Z today): /CLF7 86.47, /CLG7 85.32, /CLH7 84.08, all with status OK. The board's measured sheet shows "WTI crude future +5.19%".
- Brent: `avshunter_fred_master.csv` carries DCOILBRENTEU, which is EIA spot, last observation 24 Nov, about 7 days behind. `build_macro_json.py` does not surface it. `config/futures_symbols_v1.json` has no /BZ.

### Root cause
Nothing is broken. The thesis looked for Brent, but WTI is the measured benchmark, and the thesis does not read the futures file or the board sheet.

### Fix design
- **Thesis prompt:** read /CL from `tastytrade_futures_latest.json` as the measured oil benchmark. Label any Brent figure from the research feeds or the web as EXTERNAL.
- **ACK's choice, config only:** add a `BZ` product (tastytrade `BZ`, yfinance `BZ=F`, `contracts_to_capture 2`, `health_required false`) to `config/futures_symbols_v1.json`. The case for it: the news narrative and the monitors quote Brent, so a measured Brent would let the thesis check those quotes. The case against: one more symbol and one more rate-limited listing call.

---

## Gap 3: breadth new highs and lows

### Evidence
- `macro_board/output/measured_sheet_latest.md` (16:50Z today), line 62: "Breadth (AVSHUNTER price universe, 3064 of 3618 tickers, 2026-11-30): 1340 advancing, 1692 declining, 32 unchanged; 46 new 252-session highs, 25 new lows."
- Owner: `macro_board/conditions.breadth_counts`, configured at `macro_board_config_v1.json` `breadth_counts` (252-session window, 200 closes minimum). Tests: `macro_board/tests/test_breadth_counts.py`.
- The US Money Index's NYSE/Nasdaq counts were GPT copies of exchange counts. They covered a different universe, so the two series are not directly comparable.

### Root cause
The thesis's reading list leaves out the board sheet.

### Fix design
- **Thesis prompt:** read the breadth line from the measured sheet and label it "AVSHUNTER price universe, not exchange breadth". Do not rebuild exchange counts.

---

## Gap 4: Fed path

### Evidence
`lab_macro_latest.json` `macro_operating_cycle.narrative.driver_readings.policy.dimensions.fed_path_model`:
- `authority CONTEXT_ONLY`, `check PREREGISTERED_NOT_RUN`.
- Implied average SOFR per /SR3 quarter. Per-meeting values are NOT_COMPUTED because they need /SR1.
- On the 30 Nov Final settlement, /SR3Z6 95.7125 implies 4.29% for the December–March quarter, against a target midpoint of 3.875%. That is 41 bp above (`vs_target_mid_bp 41.25`), which agrees with the thesis's external figure of "~95% priced for a hike". The model has no convexity adjustment and includes the SOFR-to-target basis, so this is context, not a forecast.
- Pre-registration: `Enhancements/macro_operating_cycle/S6_FED_PATH_PREREGISTRATION_20261128.md`, with three items still open for ACK: the thresholds (FP1/FP2 ≥80% over ≥16 decisions), a source for /SR3 history, and whether to build /SR1 for per-meeting values.

### Root cause
The thesis does not read the operating-cycle output. The builder's LLM draft (`macro_narrative_input.json`) said "on hold" without this field in front of it.

### Fix design
- **Thesis prompt:** read `fed_path_model` (by key, not the whole 5 MB file). Show each quarter's implied rate against the target midpoint, labelled MODEL, CONTEXT_ONLY, with the as-of session. When `macro_narrative_input.json` disagrees with it, report the disagreement and do not resolve it in favour of the draft.
- **ACK's decision, already pending:** approve or amend the pre-registration's three open items so the check can run.

---

## Proposed change to the thesis prompt (one edit covers gaps 2–4)

Add a third group to CONTEXT, labelled **"Board and cycle measured outputs (read, flag if stale, never gate)"**:
- `macro_board\output\measured_sheet_latest.md`: breadth counts, volatility, the overnight futures line.
- `macro_board\output\lab_macro_latest.json`: read only `macro_operating_cycle.narrative.driver_readings.policy.dimensions.fed_path_model` and the oil and VIX tripwire readings.
- `dropbox\market_data\tastytrade_futures_latest.json`: /CL (the oil benchmark), /VX and /ZN, with each row's `updated-at` and its settlement status.

Each of these is fresh when its as-of session equals the build's `report_date`, or the session before it. Otherwise it is flagged STALE with its age. None of them is added to the Step 1 gate.

**APPLIED 1 Dec 2026 ~21:00Z** (ACK pasted it; the live prompt matches `THESIS_ROUTINE_PROMPT_v3_1_20261201.txt` exactly, at 36,186 characters). **Drafted 1 Dec:** `THESIS_ROUTINE_PROMPT_v3_1_20261201.txt`. It makes four insertions into the live v3 prompt; the live prompt was checked on 1 Dec and matches `THESIS_ROUTINE_PROMPT_v3_20261130.txt` exactly.
1. **CONTEXT:** a "BOARD AND CYCLE MEASURED OUTPUTS" group covering the three files above. It says to use the sheet's data only and ignore its ChatGPT instructions section, to label fed_path_model MODEL / CONTEXT_ONLY with its two biases, and that /CL is the oil benchmark with Brent labelled EXTERNAL. A file that can't be read is reported as MISSING.
2. **STEP 1(c):** the same fresh-or-flagged rule for the three files. They are never added to the gate.
3. **STEP 2:** four cross-checks:
   - VIX in every decision field against the sheet's Cboe close. A mismatch becomes a required validation row.
   - The policy read against fed_path_model, flagging any feed that says "hold" while the model sits more than 12.5 bp from the target midpoint.
   - Oil figures against /CL.
   - Breadth claims against the measured Breadth line.
4. **SOURCE BUILD line:** adds `board_sheet close/measured`, `fed_path as_of` and `futures captured_at`.

Not changed: the Step 1 gate, the dashboard `sourceBuildKeys` set, the governance text and the schedule.

**Unverified:** whether the routine's device access reaches `macro_board\output` and `dropbox\market_data`. It has read only `dropbox\macro` so far, and the routine shows no folder restriction. Point 1 covers the risk: an unreadable file is reported as MISSING and the run continues.

## Decisions for ACK
1. Approve the gap 1(b) builder design and its test. Also: who owns committing this morning's uncommitted collector and VIX-engine edits?
2. Approve the prompt edit that adds the board and cycle outputs to the thesis.
3. Add Brent /BZ to the futures config, yes or no.
4. The three open items in the Fed-path pre-registration (unchanged since 28 Nov).
