# Regional opening capture — 30 November 2026

The controlled Macro Inputs run completed all six producers, GEX/IV, FRED,
bond state and market collection, then stopped before paid analysis on Asia.
At 00:13 UTC Tokyo/Seoul were open, but the 1-day intraday request had no bars.
The collector wrongly inferred NO_SESSION_TODAY from a lagged daily row. It
could also pair a daily closing price with a newer intraday timestamp.

Repair: use the current regional intraday bar's price and timestamp together;
compare it against the actual preceding daily close. A missing opening bar is
AWAITING_CURRENT_SESSION_OBSERVATION, never an inferred holiday or fresh price.
Future and stale observations remain invalid. Capture a five-day intraday
window, then classify the same captured daily/intraday series at completion
without another request. Original source values and timestamps are not redated.

Offline evidence: 43 collector/completion-clock tests PASS; 97 guard/session/
runner tests PASS, two uncaptured Tastytrade fixtures explicitly skipped. No
freshness threshold, calendar/time guard, FULL, budget, scheduler, Phantom
promotion policy, Lane B or ticker logic changed.

The approved continuation reuses the completed producer logs/outputs. It
refreshes the market snapshot, requires the unchanged fail-closed gate, then
executes the normal FULL packet, rotation, store writer, board and advisory
context steps once under existing budget journals. No cleanup or Evening run.
The one-off continuation script and its SHA are recorded with its artifact in
`C:\Users\ACKVerissimo\Documents\Codex\2026-07-24\a\MACRO_INPUTS_FULL_20261130`.
Its run result, costs and publication checks are not assumed from these tests.
