# WP02 Session state and macro-read freshness: root cause and design (for ACK approval)

Prepared 1 Dec 2026, about 21:45Z. Read only: nothing was changed. Under CLAUDE.md, the root cause and design need ACK's approval before any code.

## Register rows

**This package closes (section 28):**

| Row | Mentions | Issue |
|---|---|---|
| INB-001 | 60 | `macro_state.json` stale |
| INB-003 | 32 | today_context fields stay null |
| INB-004 | 32 | today_context does not roll to the new session |
| INB-011 | 17 | board build time goes stale in today_context |
| INB-161 | — | `macro_live` not rebuilt |
| INB-158 | — | no refresh after a regime-moving tape |
| INB-215 | — | stale-session counts disagree |
| INB-247 | — | `force_triage.txt` left at an old date |
| INB-270 | — | inputs the triage and deep dives cannot read |

Older references: M16-01/03/04, F-09, F-10, N17-01, F14-07.

**Moved to WP04 (triage and hand-off content, not freshness):** INB-070, INB-071, INB-092, INB-155.

**Owner:** Claude Code (Lane B and the routine prompts). One change touches the release checkout, so Codex needs to agree it (decision 5).

## 1. What is true tonight (1 Dec)

| File | Last written | Should reflect | Effect |
|---|---|---|---|
| `data\scratch\workaround\macro_state.json` | **25 Nov 19:45Z**, by a chat | the 1 Dec thesis and today's build | Every monitor run since 26 Nov opens with "macro_state is NOT from today… every money tag is provisional". Kill switches show fired/un-fired as of 25 Nov. |
| `data\scratch\workaround\macro_live.json` / `.csv` | **30 Nov 15:11** | the 1 Dec 16:47Z board build | The board's per-name money tags are a day old in the tickets and prefills. |
| `AVSHUNTER-release-20261129\data\scratch\workaround\macro_live.json` | 1 Dec 16:50 | — | **0 rows.** The release checkout has no hand-off folders. |
| `data\scratch\workaround\today_context.json` | **30 Nov 15:11**, by `avs_day.ps1` | session 1 Dec, with today's `sheet_2026-12-01` cards | `cards`, `order_tickets` and `deep_dive_prompts` are null, and the session is 30 Nov. |

## 2. Root cause

**1. `macro_state.json` has a single writer, and that writer no longer runs.**
- Step 0.5(d) of the scheduled triage prompt is the only writer. A chat wrote the 25 Nov file by hand.
- The triage has not completed since 25 Nov. On 30 Nov and 1 Dec it fired at 09:58 London, before the hand-off existed, and stopped (WP04).
- The thesis, which is written every weekday morning, is never turned into `macro_state`.
- The readers are listed below. Each labels the file STALE, but nothing refreshes it.
  - `ticket_ready.py:190-198` (macro_kill and age);
  - `collect_decisions.py:176`;
  - `check_triage.py:594`;
  - the three monitors' MACRO CHECK.

**2. Since 29 Nov the macro inputs run from the release checkout, and the board's Lane B step writes there.**
- `Run-MacroInputs.ps1:295` (release) calls `scripts\refresh_triage_macro_context.py`.
- That script resolves the Lane B folder as `Path(__file__).parents[1] / "data" / "scratch" / "workaround"`, which is the release checkout's own folder. That folder has no hand-offs, so it wrote 0 rows.
- It also calls `ticket_ready.main(["--no-context"])`, so `today_context.macro_board_built` is never refreshed after a board build (INB-011).
- The live repo's `macro_live` was last refreshed by a run from the live checkout, on 30 Nov at 15:11.

**3. `today_context.json` is rolled only by `avs_day.ps1`.**
- The Lane B sheet flow (`sheet_2026-12-01`) and the deep dives write cards without running `avs_day.ps1`.
- `refresh_context` (`ticket_ready.py:445`) exists, but nothing calls it after the deep dives. It also doesn't know the market session or the newer hand-off folders.

## 3. Design

All three parts are advisory labels and data. Under rule 6, none of them gates, scores or ranks anything.

### D1. `macro_state.json` built by tested code, from the thesis and the measured core

**New: `data\scratch\workaround\macro_state_build.py`.** A pure function that is deterministic and makes no network calls. It writes the same file with the same keys the readers use today: `session`, `thesis_date`, `thesis_fresh`, `regime`, `kill_switches[id, condition, instrument, level, current, distance, fired]`, `scenarios`, `sector_lead`, `sector_avoid`, `size_multiplier` and `macro_authority`. It adds:
- **`built_by`**, and **`sources`**: each input with its as-of time.
- **`as_of` on every kill switch's `current` value**: the per-switch clock INB-001 asks for.
- **`overnight_move`**, for INB-158: the SPY gap in ATR and the VIX % change at the OPEN run, against config thresholds.
- **`stale_sessions`**: market sessions since the thesis, using the config holiday list. This is the one count every task uses (INB-215).

**Inputs, each with one owner:**

| Field | Owner (read only) |
|---|---|
| Kill-switch definitions (id, instrument, symbol, level, direction, basis, scenario link) | **The thesis.** It gains a machine-readable file `dropbox\macro\thesis\macro_switches_<date>.json`, written beside the note (thesis prompt change) |
| `regime`, dir_bias, conviction, `size_multiplier`, sector lead/avoid | `macro_intelligence_latest.json` (measured core: regime_state, dir_bias, macro_conviction, horizon_routing, sector_bias) |
| `current` value of each switch | The monitor's live Tastytrade quote when run by a monitor; otherwise `tastytrade_futures_latest.json`, the board's measured sheet, or the measured core, each with its as-of time |
| `scenarios` | The thesis's switches file (ids and status), which links each switch to its scenario |

**Fired rule.**
- A switch is fired when its current value is beyond its level on the basis the thesis gives it ("close" or "intraday").
- Where the thesis gives no basis, the default is the last completed close (config).
- The acceptance rule itself, such as two closes or un-firing, is WP14. Until then each switch carries `acceptance: "NOT_DEFINED (WP14)"`, so the gap is visible.

**Who runs it (the same pattern as WP01: the routine fetches the data, tested code decides):**
- **The thesis routine, right after writing its note** (about 08:45–09:00 London). This replaces the triage as the morning writer.
- **Each monitor run, before its MACRO CHECK** (09:50, 15:15, 16:20 ET). Current values are refreshed from live quotes and the as-of times move; the definitions stay the thesis's.
- **The triage stops writing `macro_state`** and only reads it. Step 0.5(d) is removed from the triage prompt.

### D2. The board's Lane B step writes to the live Lane B folder

- **Config:** `config\lane_b_paths_v1.json` gains `{"workaround_root": "C:\\Users\\ACKVerissimo\\AVSHUNTER-Intelligence\\data\\scratch\\workaround"}`, one owner of the path.
- **`refresh_triage_macro_context.py`:** in both checkouts, it reads that path. If the path is missing or has no `handoff\` folder, it prints the reason and exits 2, as today. It never writes 0 rows silently.
- **today_context:** it calls `ticket_ready.refresh_context` on the live `today_context.json` after `macro_live`, so `macro_board_built`, `macro_live_built` and `macro_context_*` move with every board build (INB-011).
- **Release checkout:** this file is in Codex's working area, with uncommitted edits. Codex makes the release-side change, or ACK approves Claude making it (decision 5).

### D3. today_context knows the market session and every live hand-off

- **`refresh_context`** gains:
  - `market_session`: the session the caller passes in (monitors: today's session from Tastytrade);
  - `context_sessions_behind`: market sessions between the context's `session` and `market_session`;
  - `live_handoffs`: every `lab_*` and `sheet_*` folder with a live card, newest first;
  - `cards`, `order_tickets` and `deep_dive_prompts` filled from all of those folders, not only the context's own.
- **Pipeline fields stay `avs_day.ps1`'s.** `session`, `previous_session`, `run_id` and `handoff` are never rewritten. The context is labelled, not re-dated.
- **Who runs it:** the OPEN monitor runs `refresh_context` in its sandbox (through a small `context_roll.py`) and commits `today_context.json`. The board step (D2) also runs it.
- **Forced runs (INB-247):** the triage prompt clears `force_triage.txt` after a forced run (prompt change).
- **INB-270** (the triage and deep dives could not read inputs): covered, because the v3 prompts name every file to stage. It will be checked on the next triage run.

## 4. Tests first (business rules in domain language)

1. **A new thesis makes today's macro state.** Given the 1 Dec thesis switches file and the 30 Nov post-close measured core:
   - `macro_state.session` is 2026-12-01 and `thesis_fresh` is true;
   - the regime, size multiplier and sector lead/avoid equal the measured core's;
   - nothing is copied from the 25 Nov file.
2. **Every switch value carries its clock.** A value from the 27 Nov close (`as_of` 2026-11-27) on 1 Dec is labelled STALE_VALUE, with its age in sessions.
3. **The fired rule follows the switch's stated basis.**
   - A close-basis switch is not fired by an intraday poke (POET-style 4.18 high against a 4.14 level).
   - An intraday-basis switch is fired by it.
   - A switch with no stated acceptance carries `NOT_DEFINED (WP14)`.
4. **A monitor refresh keeps the thesis's definitions and moves only the current values and their as-of times.** The level, id and condition are byte-identical before and after.
5. **An overnight regime move is named.** An OPEN read with the SPY gap and the VIX move beyond the config thresholds sets `overnight_move` with both numbers. Inside the thresholds, it is null.
6. **One stale-session count everywhere.** Thesis 25 Nov, market 1 Dec gives 4 sessions (26 Nov holiday), and `ticket_ready`'s label uses the same helper.
7. **The board step writes to the live Lane B folder.** With the release checkout as the script's own root and the configured live root:
   - `macro_live` is written under the live root with its rows;
   - with no `handoff\` folder at the live root, it exits 2 with the reason and writes nothing.
8. **today_context gains the market session and the live hand-offs without losing the pipeline's own fields.** On the 30 Nov context with `sheet_2026-12-01` cards on disk and market session 1 Dec:
   - `context_sessions_behind` is 1;
   - `live_handoffs` starts with `sheet_2026-12-01`, and `cards` lists KSS, LYFT, NOK, QUBT and VFC;
   - `session`, `run_id` and `handoff` are unchanged.

## 5. Acceptance against reality

Replay 25 Nov – 1 Dec. Each morning's `macro_state` is rebuilt from that day's thesis and measured core (switches taken from the thesis text by hand for the replay, since the new switches file starts tomorrow). The replay passes if:
- the 1 Dec state matches what the 1 Dec post-close monitor measured live: three of the four fired switches un-fired, the VIX at 21.96 and Brent at 94;
- `stale_sessions` is 0 on each day a thesis ran.

Forward, the first test is the 2 Dec runs:
- the thesis writes `macro_switches_2026-12-02.json` and `macro_state` for 2 Dec;
- the OPEN monitor no longer reports "every money tag is provisional";
- after the next board build, `macro_live.json` in the live repo carries that build's time and its rows.

## 6. Decisions for ACK

1. **Owner of `macro_state.json`.** The thesis routine (morning) and the monitors (each run) through the tested `macro_state_build.py`; the triage stops writing it.
2. **Where kill switches are defined.** The thesis writes them as a small JSON file beside the note each morning (prompt change). The thesis stays where switches are reasoned about. They label and never gate (rule 6).
3. **Default fired basis** until WP14 sets acceptance rules: the last completed close.
4. **Overnight-move thresholds** (config, proposed): SPY open gap ≥ 1.5 ATR14 or VIX change ≥ 15% against the prior close.
5. **The release checkout change in D2.** Codex makes it, or ACK approves Claude making it in both checkouts.
6. **today_context gets a third caller.** The OPEN monitor may write `today_context.json` through `refresh_context` only (the same function `avs_day.ps1` and `ticket_ready` use), never rewriting pipeline fields.

**Build order once approved:**
1. tests and `macro_state_build.py`;
2. `refresh_context` additions and `context_roll.py`;
3. the D2 hook and its config;
4. one paste covering the prompt changes: the thesis (switches file and build run), the triage (stop writing `macro_state`, clear `force_triage.txt`), and the three monitors (run the build before the MACRO CHECK; the OPEN monitor rolls the context).

The first live check is the 3 Dec morning, if this is built on 2 Dec.

## 7. ACK decisions, 1 Dec 2026 (~21:55Z): design approved

| # | Decision | ACK |
|---|---|---|
| 1 | Owner of `macro_state.json`: the thesis (morning) and the monitors (each run), through the tested `macro_state_build.py`; the triage stops writing it | Agreed |
| 2 | Kill switches are defined by the thesis, in `macro_switches_<date>.json` beside the note | Agreed |
| 3 | Fired basis until WP14: the last completed close | Agreed |
| 4 | Overnight-move flag: SPY gap ≥ 1.5 ATR14 or VIX change ≥ 15% (config) | Agreed |
| 5 | D2: option (a). Claude makes the fix in both checkouts, with the live Lane B folder held in one config file (`config\lane_b_paths_v1.json`). Readers do not change | "(a)" |
| 6 | today_context: option A. The OPEN monitor refreshes it each morning through `refresh_context`, adding the market session, sessions behind, live hand-offs and their cards, and never rewriting the pipeline's own fields. Retiring the file (option C) may follow later | "option A" |
| 7 | Scope: INB-070, 071, 092 and 155 move to WP04 | "ok" |
