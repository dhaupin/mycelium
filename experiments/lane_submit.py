"""T34: validate a data-only lane submission without executing it."""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/lane_sweep_report.json"
SCORES = ROOT / "labs/data/lane_scores.jsonl"
RECEIPTS = ROOT / "labs/data/lane_receipts.jsonl"
SCHEMA = "mycelium-lane-submission@1"
RECEIPT_SCHEMA = "mycelium-lane-receipt@1"

METRIC_RULES = {
    "bytes_per_code": (1, None),
    "compression_ratio": (0.0, None),
    "mse": (0.0, None),
    "self_hit": (0.0, 1.0),
    "fit_ms": (0.0, None),
    "encode_ms": (0.0, None),
    "decode_ms": (0.0, None),
    "search_ms": (0.0, None),
}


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


def _metric_errors(metrics: dict) -> list[str]:
    errors = []
    if not isinstance(metrics, dict):
        return ["metrics must be an object"]
    for name, (minimum, maximum) in METRIC_RULES.items():
        if name not in metrics:
            errors.append(f"missing metric: {name}")
            continue
        value = metrics[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            errors.append(f"metric {name} must be numeric")
            continue
        if not math.isfinite(value):
            errors.append(f"metric {name} must be finite")
            continue
        if value < minimum:
            errors.append(f"metric {name} is below {minimum}")
        if maximum is not None and value > maximum:
            errors.append(f"metric {name} is above {maximum}")
    return errors


def validate_submission(submission: dict, report: dict, scores: dict) -> dict:
    errors: list[str] = []
    checks: dict = {}
    if not isinstance(submission, dict):
        return {
            "schema": RECEIPT_SCHEMA,
            "valid": False,
            "status": "invalid",
            "errors": ["submission must be an object"],
        }
    if submission.get("schema") != SCHEMA:
        errors.append(f"schema must be {SCHEMA}")

    lane = None
    try:
        lane = LaneSpec.from_dict(submission.get("spec", {}))
        checks["lane_id"] = lane.lane_id()
        checks["spec_hash"] = lane.spec_hash()
    except Exception as error:
        errors.append(f"invalid spec: {error}")

    if lane is not None:
        if submission.get("spec_hash") != lane.spec_hash():
            errors.append("spec_hash does not match the canonical spec")
        if submission.get("corpus_hash") != report["corpus"]["hash"]:
            errors.append("corpus_hash does not match the fixed corpus")
        if submission.get("code_version") != report["code_version"]:
            errors.append("code_version does not match the benchmark")
        if submission.get("harness_version") != report["harness_version"]:
            errors.append("harness_version does not match the benchmark")

    errors.extend(_metric_errors(submission.get("metrics")))
    command = submission.get("command")
    if not isinstance(command, str) or not any(
        tool in command for tool in ("lane_sweep", "lane_worker")
    ):
        errors.append("command must name a lane_sweep or lane_worker reproduction command")
    if not isinstance(submission.get("submitter", ""), str):
        errors.append("submitter must be a string")

    status = "invalid" if errors else "measured"
    metrics = submission.get("metrics") or {}
    if lane is not None and not errors:
        key = "|".join(
            [
                lane.spec_hash(),
                report["corpus"]["hash"],
                report["code_version"],
                report["harness_version"],
            ]
        )
        score = scores.get(key)
        checks["known_score"] = score is not None
        if score is not None:
            expected = score["metrics"]
            reproduced = (
                int(metrics["bytes_per_code"]) == int(expected["bytes_per_code"])
                and math.isclose(metrics["mse"], expected["mse"], rel_tol=1e-6, abs_tol=1e-10)
                and math.isclose(metrics["self_hit"], expected["self_hit"], abs_tol=1e-9)
            )
            checks["reproduced_metrics"] = reproduced
            if reproduced:
                status = "reproduced"
    return {
        "schema": RECEIPT_SCHEMA,
        "valid": not errors,
        "status": status,
        "lane_id": checks.get("lane_id"),
        "spec_hash": checks.get("spec_hash"),
        "checks": checks,
        "errors": errors,
        "received_at": datetime.now(timezone.utc).isoformat(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--result", required=True, help="submission JSON file")
    parser.add_argument("--report", default=str(REPORT), help="fixed-corpus report JSON")
    parser.add_argument("--scores", default=str(SCORES), help="cached score JSONL")
    parser.add_argument(
        "--record",
        action="store_true",
        help="append a valid receipt to labs/data/lane_receipts.jsonl",
    )
    args = parser.parse_args()

    submission = json.loads(Path(args.result).read_text(encoding="utf-8"))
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
