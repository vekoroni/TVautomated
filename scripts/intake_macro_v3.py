"""Receive the v3 ChatGPT files in dropbox/macro (phase 1, side by side; advisory, no consumer).

Exit 0 always for file problems (they are named in the report and quarantined), so this step never stops
Run-MacroInputs.ps1; exit 3 only when another intake holds the lock.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from contracts.macro_v3_intake import receive  # noqa: E402


def main() -> int:
    try:
        report = receive(ROOT)
    except Exception as exc:  # phase 1 is side by side: a v3 intake error is named in the log, never a stopped run
        print(f'V3 INTAKE ERROR (run continues; old feeds unaffected): {type(exc).__name__}: {str(exc)[:200]}')
        return 0
    print(json.dumps({'status': report['status'], 'files': [{k: f[k] for k in ('file', 'status')} for f in report['files']],
                      'latest': {k: (v or {}).get('file') for k, v in (report.get('latest') or {}).items()}}, indent=1))
    for f in report['files']:
        for problem in f.get('problems') or []:
            print('REJECTED ' + f['file'] + ': ' + problem)
    return 3 if report['status'] == 'DEFERRED_INTAKE_BUSY' else 0


if __name__ == '__main__':
    raise SystemExit(main())
