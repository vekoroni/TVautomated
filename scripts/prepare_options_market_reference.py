"""Saved options-directory export -> immutable scanner reference. No network."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from contracts.market_options_scanner import prepare_reference


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--saved-export',type=Path,required=True)
    p.add_argument('--source-profile',type=Path,required=True)
    p.add_argument('--output-dir',type=Path,required=True)
    args=p.parse_args(argv)
    path,meta=prepare_reference(args.saved_export,json.loads(args.source_profile.read_text()),args.output_dir)
    print(json.dumps({'directory':str(path.resolve()),'metadata':str(path.parent/'reference_metadata.json'),
                      'rows':meta['row_count'],'provider_calls':0},indent=2))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
