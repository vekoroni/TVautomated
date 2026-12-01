# Triage order for register section 28 (proposal for ACK)

Prepared 1 Dec 2026. This document proposes an order only. Nothing is approved or built.

It covers the 306 OPEN and PARTIAL rows of register section 28 (INB-001 to INB-306). Each work package (WP) groups rows that one root cause and one design would close. Under the CLAUDE.md working rules, every package still needs ACK's approval of its root cause and design, a failing business-rule test first, and acceptance against real runs.

The row-to-package mapping is in `triage_work_packages_20261201.csv`. All 306 rows are assigned, each exactly once.

## How the order was set

The criteria, in order:
1. **Capital at risk now** (ACK: returns and capital preservation).
2. **What the human acts on is wrong or stale.** ACK, 7 Oct: accuracy is the top risk. ACK, 12 Oct: the pipeline is judged on data accuracy and timing.
3. **Trades missed because the process didn't run or didn't reach the broker.**
4. **How often the runs raised it**, using mentions and how recently it was last seen.

Owners follow ACK's 21 Nov rules:
- **Claude Code** owns Lane B code and the routine prompts (ACK pastes the prompts).
- **Codex** owns the Lab, the macro builder and boards, Phantom and the Evening run.
- **ACK** owns decisions.

## The order

| # | Package | Rows | Mentions | Owner | Why here | Decision ACK needs to make first |
|---|---|---|---|---|---|---|
| 1 | **WP01 Position protection after a fill** | 11 | 94 | Claude Code | Money at risk today. POET, GRAB and QBTS have fired or missing exits; OI was re-advised 33–40 times. | What the system does when an exit fires or a fill has no resting exit. Proposal: an exit ticket written at fill time; an "EXIT FIRED – NOT ACTIONED" line that escalates on every monitor run; no new entries on that ticker until it is resolved. The human still places every order. |
| 2 | **WP02 Session state and macro read freshness** (`macro_state.json`, `today_context.json`) | 13 | 161 | Claude Code | The most-raised problem. Every monitor money tag has been provisional since 25 Nov. | Who writes `macro_state.json` now that the scheduled triage no longer completes. Proposal: a local step that rebuilds it from the latest thesis plus `macro_live` after each board build and each thesis. today_context rolls its session and refreshes after every producer. |
| 3 | **WP05 Orders reach the broker, with a receipt** | 21 | 90 | Claude Code + prompts | Missed trades: AAL, ATEN, UHS, CPNG, PEP, LFST, TEVA, QQQ, HSBC, BAC, NVDA. | Whether to add the 15:40 ET push, and the "taken / passed / not seen + reason" record. Resting zone entries become conditional tickets rather than plain DAY limits. |
| 4 | **WP04 Scheduled triage aligned with Lane B** | 14 | 51 | Claude Code + prompts | The triage fires before the sheet/queue hand-off, stops silently, and still checks the retired batch1 files. | (a) Re-time the triage after the hand-off, or retire it in favour of the manual sheet triage. (b) Replace the 25% spread gate with the 11 Nov liquidity tiers in the prompts (INB-028). |
| 5 | **WP03 Run health, timing and half days** | 19 | 62 | Claude Code / prompts / Codex | Missing or late runs go unnoticed, and the monitors have no half-day schedule. **The next half day is 24 Dec.** | Where the heartbeat alarm goes (a push, or a file the next run must read). |
| 6 | **WP07 Monitor coverage** | 10 | 18 | Prompts | The monitors skip `lab_*` and `sheet_*` cards and don't re-check pre-market moves through a trigger. | None. A prompt fix to paste together with WP04. |
| 7 | **WP09 Tastytrade data traps and quote quality** | 16 | 101 | Claude Code | Wrong numbers reach cards: corr-spy, implausible IV, stale earnings, dividend and year-high/low fields, pre-market quotes. | None. Each trap gets a store or measured source, or a label. |
| 8 | **WP08 Sector, peers, packs and intraday bars** | 12 | 72 | Claude Code | Wrong sector ETF for NOK, LYFT, CNR, AMKR and others. Without 5-minute bars, "two 5-minute closes" triggers can't be checked. | Whether 5-minute bars come from MarketData or Polygon (credit cost). |
| 9 | **WP06 Card integrity validator** | 27 | 74 | Claude Code | Cards go out with no stop or max pay, two max prices, overlapping zones or overwritten versions. | None. One machine check runs before a card is published. |
| 10 | **WP10 Levels, ATR, stops and ladder consistency** | 28 | 61 | Claude Code | Stops sit off the 0.75 ATR standard, the HV30 proxy is used instead of ATR14, spent rungs stay live, and chase lines are wrong. | None. |
| 11 | **WP12 Events inside the hold** | 10 | 29 | Claude Code / Codex / prompts | Intraday releases, peer earnings, ETF holdings prints, report timing and political events are missed. | None. |
| 12 | **WP11 Lane B pricing basis** (IV basis, ex-dividend) | 5 | 18 | Claude Code | Price lines don't reprice the quote; ex-dividend dates aren't carried into levels. | None. |
| 13 | **WP13 Macro builder data integrity** | 36 | 103 | Codex | Labels contradict their raw fields, one build carries several values for the same quantity, DST is missing, the VIX override is incomplete, the auction calendar is wrong. | Approve the 1 Dec root-cause note (`Enhancements\macro_automations_v3\MACRO_BUILDER_GAPS_ROOT_CAUSE_20261201.md`). Decide who commits the uncommitted VIX vintage fix in the release folder. |
| 14 | **WP14 Thesis and kill-switch logic** | 9 | 37 | Prompts / Codex | Kill switches have no acceptance rule ("sustained" is undefined, there is no un-fire), and scenarios aren't re-scored after the tape moves. | Acceptance rule for a kill switch, e.g. two closes, plus an un-fire rule. |
| 15 | **WP15 Lab contract selection** | 25 | 63 | Codex | On 30 Nov, 1,500 of 2,667 chosen contracts were Tier C, 1,430 expired before the hold, and some were impossible strikes. | Overlaps with Codex's existing plan (A1, A4, B9, A8 consumer). Confirm the slice order. |
| 16 | **WP16 Lab direction and identity** | 10 | 26 | Codex | No NO_DIRECTION class, thesis IDs churn between runs, and the side goes stale after a reversal. | BF-02 (direction pick) was parked until the weekend of 28–29 Nov. **It is now due a decision.** |
| 17 | **WP17 Volatility and valuation models** | 14 | 19 | Codex | Overlaps the register's VOL slice (VOL-01..09) and the MME rows. | None. Follow the existing VOL slice order. |
| 18 | **WP18 Price store integrity** | 3 | 5 | Codex | A store hole on ARKG and the CTVA spin-off not adjusted. | None. |
| 19 | **WP19 ACK decisions, research and parked items** | 23 | 58 | ACK / skills | Decisions and research, not system fixes. See below. | See below. |

## Quick wins: prompt text only, one ACK paste

These change routine prompt text only, with no pipeline code. Each still needs ACK's approval. They can go out together with the thesis v3.1 draft that is waiting to be pasted:
- WP07: add the `lab_*` and `sheet_*` folders to the monitor universe (INB-099).
- WP05: replace the 15:45/15:50/15:55 close-order wording with the 22 Nov any-time trigger rule (INB-067, INB-020).
- WP04: replace the 25% spread gate with the 11 Nov tiers, once ACK decides INB-028.
- WP03: a half-day schedule note before 24 Dec (INB-102).

## WP19: what standing decisions already settle

| Row | Item | Proposed disposition |
|---|---|---|
| INB-145 | Separate challenger pass on cards | **Close.** ACK, 21 Nov: the agents (Interpreter, Challenger) stay frozen. |
| INB-269 | Ledger capture and calibration of the score | **Park.** ACK, 21 Nov: ledger scoring is retired for now. |
| INB-039 | Deep-dive chats cannot write Card Watch Board rows | **Close as by design.** ACK, 25 Nov: rows are added in chat, never from Claude Code. |
| INB-012, INB-095 | Bigdata.com out of credits; research-source gap | **ACK decision:** restore credits, or confirm public sources plus Quartr/MarketData, with a visible "source fell back" label. |
| INB-267, INB-284 | Six-pillar trade-quality score; runner strike | **ACK decision:** new scoring. Rule 5 and G1–G4 apply before it affects anything. |
| INB-229, INB-230, INB-252, INB-156 | Trading window for the hold; index filter on single-name catalysts; what an in-force kill switch does to a waiting card; breakdown-bounce stops | **ACK decisions.** |
| The rest of WP19 | Research, e.g. criteria-mining race statistics, missed beyond-chase scoring, 52-week skill rules | Keep as research or skill items. These are written down as hypotheses before any test (ACK, 16 Oct). |

## Suggested way of working

- **One package at a time**, in the order above. For each: root cause and design for ACK, then a failing test, then the build, then acceptance on the next real runs.
- **Clean tree before runs.** Packages are committed before an Evening run, and no code is edited while ACK runs a pipeline.
- **Codex in parallel.** Codex can run WP13–WP18 alongside, in its own files. The register stays the single record, and each package says which INB rows it closes.
- **When to start:** WP01 and WP02 can start tomorrow. WP01 protects open positions, and WP02 removes the "provisional" warning from every monitor run.
