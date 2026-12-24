"""T34: validate a data-only lane submission without executing it."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from mycelium.lane_lab import (
    RECEIPT_SCHEMA,
    SCHEMA,
    submission_schema,
    validate_submission_data,
    verify_submission,
)

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/lane_sweep_report.json"
SCORES = ROOT / "labs/data/lane_scores.jsonl"
RECEIPTS = ROOT / "labs/data/lane_receipts.jsonl"


def load_scores(path=SCORES) -> dict:
    scores = {}
    if not Path(path).exists():
        return scores
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("status") == "ok":
            scores[row["cache_key"]] = row
    return scores


def validate_submission(submission: dict, report: dict | None = None, scores: dict | None = None) -> dict:
    """Validate against a benchmark report and cached score when supplied."""
    return validate_submission_data(submission, report=report, scores=scores)


def _load_json(path: Path) -> dict:
    def _reject_constant(value: str):
        raise ValueError(f"JSON input contains non-JSON constant {value}")

    data = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    if not isinstance(data, dict):
        raise ValueError("submission must be a JSON object")
    return data


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--result", required=False, help="submission JSON file")
    parser.add_argument(
        "--print-schema",
        action="store_true",
        help="print the data-only submission schema and exit",
    )
    parser.add_argument("--report", default=str(REPORT), help="fixed-corpus report JSON")
    parser.add_argument("--scores", default=str(SCORES), help="cached score JSONL")
    parser.add_argument(
        "--verify",
        action="store_true",
        help="re-run the data-only spec locally and compare deterministic metrics",
    )
    parser.add_argument(
        "--record",
        action="store_true",
        help="append a valid receipt to labs/data/lane_receipts.jsonl",
    )
    args = parser.parse_args(argv)

    if args.print_schema:
        print(json.dumps(submission_schema(), indent=2))
        return
    if not args.result:
        parser.error("--result is required unless --print-schema is given")

    submission = _load_json(Path(args.result))
    if args.verify:
        receipt = verify_submission(submission)
    else:
        report = json.loads(Path(args.report).read_text(encoding="utf-8"))
        receipt = validate_submission(submission, report, load_scores(args.scores))
    if args.record and receipt["valid"]:
        RECEIPTS.parent.mkdir(parents=True, exist_ok=True)
        with RECEIPTS.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(receipt, sort_keys=True) + "\n")
    print(json.dumps(receipt, indent=2))
    if not receipt["valid"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
