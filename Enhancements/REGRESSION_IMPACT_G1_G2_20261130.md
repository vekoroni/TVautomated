# Regression impact assessment: adding G1 and G2 to the release (30 Nov 2026)

Written by Claude Code at ACK's instruction of 30 Nov: "Do a regression impact assessment; once we have validated it won't affect anything, add G1 and G2".
All checks ran offline on clean copies of the release, with no data links, network blocked and the release interpreter (Python 3.14 with arch and statsmodels). No provider call, no pipeline run, and no write to live data.

## 0. Correction to the 30 Nov baseline report

The release branch moved after my baseline. Codex added seven commits on top of `7f980d5`; the release is now at **`aec8ae2`**:

- `f0620aa`: saved-chain quote revalidation, invalid spreads, 1–20 horizons, GARCH runtime.
- `79eb5b9` to `aec8ae2`: Macro and Lab reconciliation.

This assessment uses `aec8ae2`. The gap status in `RELEASE_BASELINE_AND_GAPS_20261130.md` changes as follows.

| Gap | Status at `aec8ae2` |
|---|---|
| G1 quote inventory | Open. Added by this change |
| G2 Discovery and EOD research ranking | Open. Codex left it out as "unapproved". ACK approved it on 30 Nov, subject to this assessment. Added by this change |
| G3 interpreter PARTIAL label | Already in the release since `7f980d5`. My report was wrong |
| G4 F1 on saved-chain reuse | Closed by Codex `f0620aa` (`SAVED_TOP_OF_BOOK_REVALIDATION_V1`) |
| G5 launcher lines for strategies/reads | Open. Lane B, not the release |
| G6 Lab from live | Closed. The Lab service now runs from the release, and `intelligence_lab.py` is the same as live |
| G7 macro from live | Reconciled into the release by Codex (`79eb5b9` onwards). `Run-MacroInputs.ps1` still differs from live |
| G8 GARCH | Closed. The release venv is bound to Codex's tested runtime (arch 8.0.0, statsmodels 0.14.6) |
| G9 | ACK-approved deferral, still failing and visible |

## 1. What is added

| Part | Files |
|---|---|
| G1 publish the both-side quote inventory after Options | `contracts/evening_quote_inventory.py` (new)<br>`scripts/publish_saved_contract_comparison.py` (live version)<br>`contracts/contract_comparison_inventory.py` (live version)<br>one orchestrator step after `_publish_option_expression_packets`<br>`tests/test_evening_quote_inventory_publication.py` |
| G2 required-research monitoring and EOD research-score ranking | `avshunter_discovery_ULTIMATE.py` (+9/−2)<br>`eod_candidate_engine.py` (+20/−11)<br>`tests/test_research_score_handoff.py` |

After the change, these release files are byte-identical to the live files that produced the 26 and 30 Nov runs (line endings aside). The orchestrator step is identical to live's.

G1 needed two files more than the baseline report listed. The release's inventory publisher and normaliser are an older version that has no run, session or population arguments. With the older version, the new step would always fail and write a FAILED receipt.

## 2. Tests (full suite: 703 files at `aec8ae2`, 705 with the change)

| | Passed | Failed | Errors | Skipped |
|---|---|---|---|---|
| Release `aec8ae2` | 7,147 | 37 | 1 | 58 |
| Release + G1 + G2 | 7,171 | 37 | 1 | 58 |

**Same failures, file for file, on both copies.** The 24 extra passes are the two new test files (14 + 10). Two differences were investigated:

- **`test_avs_fix_002_stage0`** (production import graph has no untracked dependency) failed on the patched copy because `evening_quote_inventory.py` was not yet tracked. Once staged, 4 of 4 tests pass. The commit makes it pass.
- **`test_x17_check_triage_spread_gate`** failed once on the base copy under load. Rerun three times on each copy: 7 of 7 tests pass every time. It is flaky and unrelated.

Related tests on the patched copy:

- `test_evening_target_inventory_contract`: 25 passed. The release's two-argument publisher call still works.
- `test_required_research_monitor`: 4 passed.
- `test_lab_publication_disclosures`: 9 passed.

## 3. G1 replay against stored runs

| Run | Result |
|---|---|
| `20261130_005028` (live code) | `COMPLETE_WITH_EXCLUSIONS`. 2,207 ticker records and 576,089 quotes. **Byte-identical** to live's published inventory: same decompressed content hash, same counts, same raw-observation digest. 576 tickers have no source record and are labelled, not treated as no data |
| `20261129_084159` (Codex `efccffa` code) | `COMPLETE_WITH_EXCLUSIONS`. 478,088 quotes. 354 sides were truncated by the old ladder cap, and they are labelled |

**Time.** About 1¾ minutes on 30 Nov (07:12:00 → 07:13:43). The step runs before Phantom and outside its 1,200 s limit.

**Failure handling.** All work is inside a try block. A failure writes a `FAILED` receipt and an error log line, and the Evening continues. It never alters Options output, never calls a provider and never writes a database.

## 4. G2 replay: EOD manifest rebuilt from stored inputs

| Comparison | Statuses, lanes, directions, contracts, permissions | Structural tier | Slate order |
|---|---|---|---|
| 30 Nov inputs: release vs release + G2 | **0 changes** | 1,212 changed | Spearman 0.89. Top-20 overlap 14, top-100 83 |
| 30 Nov: release + G2 vs live production manifest | 0 changes | **0 changes** | **identical** (Spearman 1.0) |
| 29 Nov inputs: release vs release + G2 | **0 changes** | 1,185 changed | Spearman 0.88. Top-100 overlap 90 |
| 29 Nov: release (no G2) vs that run's production manifest | 0 changes | 0 changes | identical |

**The replay reproduces production both ways.** Release + G2 rebuilds exactly the 30 Nov manifest that today's triage and Monday's morning gate use. The release without G2 rebuilds exactly the 29 Nov manifest. The difference between the two is G2 and nothing else.

**What G2 changes:**

- **EOD ranking input.** EOD ranks on `options_research_score` / 2. It falls back to `options_score` when the research score is absent; on these runs it is present on all 2,783 rows.
- **Insensitive to F1–F8.** With G2, the tier split is identical on both runs (A 1,144 / B 886 / WATCH 578 / C 175). Without G2, it moves with the `options_score` changes F1–F8 introduced (A 931 vs 977, WATCH 889 vs 890).
- **Morning validation population.** Morning validation only processes tiers A/B/C with status `READY_FOR_VALIDATION`.
  - 30 Nov: 60 of 60 execution-ready names with G2, against 57 without.
  - 29 Nov: 110 of 110 with G2, against 106 without.
  - G2 drops no name from morning validation. Without it, 3–4 execution-ready names sit in WATCH and are skipped.
- **Discovery.**
  - It adds no ticker from now on, because the only monitor (CAPR) ran 23–27 Nov.
  - It adds the seven monitoring columns, writes `required_research_monitoring.json` and keeps required names on the watchlist.
- **CAPR.** It gets the post-FDA-CRL reassessment label and a `REASSESS_POST_FDA_CRL_THESIS` morning task. This is a label only; no authority is attached (`monitoring_execution_authority = NONE`).

**What G2 does not change.** Direction, contract, the EOD status and lane, capital permission and execution authority are unchanged. `ranking_score_authority` stays `RESEARCH_RANKING_ONLY`.

## 5. Conclusion

- **No regression.** The test suite has the same failures with and without the change.
- **G1 reproduces the live inventory byte for byte.**
- **G2 changes only tier labels and order, and only as intended.** It makes the next release Evening rank the same way as the 26 and 30 Nov runs that triage has been working from. Without G2, the next Evening would silently revert to the older `options_score` ranking, and that score itself moved with F1–F8.

## 6. Residual risks

- **Format of release-produced inventory not yet seen live.** Release-produced `contracts_tested` has not been through G1 on a live run. Codex's saved-chain revalidation changes derived marks, not the recorded raw observation that G1 checks. If the integrity check ever disagrees, the result is a `FAILED` receipt, not a broken Evening. Check this after the next Evening.
- **Wall-clock dates in G2.** The required-research monitor uses the wall-clock UTC date, not the session date. This is harmless now that CAPR's window has ended. A future monitor window should be set with that in mind.
- **Two release-only Codex changes are not covered by this replay.** The replay used the stored execution files. The release's horizon and Phantom shadow changes from `f0620aa` act on other files and are Codex-tested.

Evidence (session scratchpad, `g12/`):

- `tests_base_aec.json`, `tests_new_aec.json`
- `replay_g1_20261130.json`, `replay_g1_20261129.json`
- `compare_g2_20261130.json`, `compare_g2_20261129.json`
- `g12_on_aec8ae2.diff`
