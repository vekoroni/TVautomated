# Python dependencies (pinned)

Interpreter: **Python 3.14** (ACK decision, 16 Sep 2026). Production and tests use the same repository venv.

| File | Contents |
|---|---|
| `runtime-py314.lock.txt` | Original 16 Sep 2026 Python 3.14 snapshot, excluding the out-of-tree editable `vanguard`, plus explicitly reviewed dated additions below. A lock update is not a live installation or activation. |
| `test.lock.txt` | Test tools (pytest and its dependencies). |
| `garch-py314.hashes.txt` | Three hash-pinned Windows x64 / CPython 3.14 wheels for the 28 Nov GARCH dependency repair; use only with the unchanged base numerical dependencies. |

Rebuild the venv (PowerShell, repository root):

```powershell
C:\Python314\python.exe -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements\runtime-py314.lock.txt -r requirements\test.lock.txt
```

Changing a version is a reviewed change: update the lock file, rebuild, run `tests_rebuild`, commit.

The previous Python 3.13 venv was moved to `C:\Users\ACKVerissimo\AVSHUNTER_venv313_backup_20260916` (it contained packages production never had: `arch`, `statsmodels`, `fastparquet`, `polygon-api-client`, `reportlab`, `watchdog`, …). Delete it once the 3.14 venv has run the pipelines successfully.

## 28 Nov 2026 — required GARCH fallback runtime, not activated

The old lock omitted `arch` and `statsmodels`. HAR-RV could still run, but a
missing HAR-RV forecast bypassed the intended GARCH(1,1) fallback and reached
EWMA/ATR instead. The old real-package acceptance test skipped this absence.
This is a pre-existing runtime omission, not a defect introduced by the Phantom
Greek work. Missing dependency now emits a warning without changing fallback
arithmetic; real-GARCH acceptance is mandatory rather than `importorskip`.

The candidate lock adds `arch==8.0.0`, `statsmodels==0.14.6`, and `patsy==1.0.2`.
These match the archived research-runtime versions and have official Python
3.14-compatible wheels. No newer major ARCH release, NumPy/Pandas/SciPy upgrade,
Numba/JIT installation, or source compilation is part of the repair.

The prepared test runtime is separate:
`C:/Users/ACKVerissimo/Documents/Codex/2026-07-24/a/unified_garch_runtime_20261128`.
Only those three packages are installed there. A plain-path `.pth` reads the
existing shared venv's unchanged packages; it does not copy, replace or write
them. This is an isolated test/runtime candidate, not a claim that the active
production interpreter has been repaired. Its binding and portability must be
reviewed before activation, alongside the existing data/history/EOL guards.
Do not install into the active shared venv or change a launcher under this task.

Evidence and wheel hashes are retained under
`C:/Users/ACKVerissimo/Documents/Codex/2026-07-24/a/GARCH_RUNTIME_REPAIR_20261128`.
Model order stays HAR-RV, stationary GARCH(1,1), then EWMA/ATR as eligible;
EGARCH remains disabled. Forecast differences are expected only when the
previous runtime bypassed GARCH because the package was missing. This does not
validate profitability or recalibrate trading thresholds.
