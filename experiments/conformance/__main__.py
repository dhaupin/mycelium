"""CLI entry point for the Phase 0 conformance harness.

    python -m experiments.conformance              # run and write the report
    python -m experiments.conformance --json       # print the full report
    python -m experiments.conformance --no-write   # run without touching labs/

Exit code is 0 on parity, 1 on drift.
"""

from __future__ import annotations

import argparse
import json

from . import harness


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print the full report")
    parser.add_argument("--no-write", action="store_true", help="do not write labs/reports")
    parser.add_argument("--work-dir", default=None, help="keep intermediate files here")
    args = parser.parse_args()

    report = harness.run(work_dir=args.work_dir)
    if not args.no_write:
        harness.write_report(report)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        passed = sum(1 for ok in report["checks"].values() if ok)
        print(f"verdict: {report['verdict']}  checks: {passed}/{len(report['checks'])}")
        for failure in report["failures"]:
            print(f"  - {failure}")
    raise SystemExit(0 if report["verdict"] == "parity" else 1)


if __name__ == "__main__":
    main()
