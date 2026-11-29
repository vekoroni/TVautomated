"""Run the S0 macro trust check on saved files. Read-only: writes only the --out report.

Example (from the repo root):
    venv\\Scripts\\python.exe tools\\run_macro_trust_check.py --out %TEMP%\\macro_trust_report.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from contracts.macro_trust_check import load_config, run_trust_check  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-root", default=str(ROOT), help="root holding dropbox/ and data/ (default: this checkout)")
    parser.add_argument("--packet", default="dropbox/macro/macro_intelligence_latest.json")
    parser.add_argument("--bond-state", default="dropbox/macro/bond_macro_state.json")
    parser.add_argument("--fred-manifest", default="dropbox/market_data/avshunter_fred_series_manifest.csv")
    parser.add_argument("--evidence-root", default="data/macro/input_evidence")
    parser.add_argument("--cutoff-date", default=None, help="YYYY-MM-DD; default: the packet report_date")
    parser.add_argument("--config", default=None)
    parser.add_argument("--out", required=True, help="report path (JSON); never inside the data root's inputs")
    args = parser.parse_args(argv)

    base = Path(args.data_root)
    resolve = lambda p: Path(p) if Path(p).is_absolute() else base / p  # noqa: E731
    artifacts = {}
    for name, rel in (("macro_packet", args.packet), ("bond_state", args.bond_state)):
        path = resolve(rel)
        artifacts[name] = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else None
    packet = artifacts["macro_packet"] or {}
    cutoff = args.cutoff_date or packet.get("report_date")
    if not cutoff:
        parser.error("no --cutoff-date and the packet has no report_date")
    report = run_trust_check(load_config(args.config), artifacts=artifacts, fred_manifest=resolve(args.fred_manifest),
                             evidence_root=resolve(args.evidence_root), cutoff_date=cutoff)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    overall = report["summary"]["overall"]
    pct = "n/a" if overall["trust_pct"] is None else f"{overall['trust_pct']:.1f}%"
    print(f"trust {pct}: {overall['trusted']} trusted, {overall['untrusted']} untrusted, "
          f"{overall['unverified']} unverified, {overall['missing']} missing (cutoff {cutoff})")
    for name, c in report["summary"]["by_category"].items():
        cp = "n/a" if c["trust_pct"] is None else f"{c['trust_pct']:.0f}%"
        print(f"  {name:<11} {cp:>5}  trusted {c['trusted']}/{c['accepted']}  missing {c['missing']}")
    for r in report["results"]:
        if r["verdict"] != "TRUSTED":
            print(f"  {r['verdict']:<10} {r['check_id']}: {r.get('reason') or ''} "
                  f"published={r['published_value']} source={r['source_value']} gap={r['gap']}")
    print(f"report: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
