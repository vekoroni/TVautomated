"""Validate downloaded v3 ChatGPT files (news and narrative, event calendar). Read-only.

  venv\\Scripts\\python.exe tools/validate_macro_v3.py FILE [FILE ...]

Prints VALID or every problem with its JSON path. Exit 0 when all files are valid, 1 otherwise.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from contracts.macro_v3_contract import validate_file  # noqa: E402


def main(argv=None) -> int:
    files = [Path(a) for a in (argv if argv is not None else sys.argv[1:])]
    if not files:
        print(__doc__); return 1
    bad = 0
    for f in files:
        problems = validate_file(f)
        print(f'{f.name}: ' + ('VALID' if not problems else 'INVALID\n  - ' + '\n  - '.join(problems)))
        bad += bool(problems)
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
