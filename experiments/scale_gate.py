"""Regression gate for ``mycelium-scale-run@1`` receipts.

    python -m experiments.scale_gate --baseline labs/data/s6_baseline_20k.json \
      --candidate /tmp/s6-candidate.json

Exit 0 means every gated metric is within tolerance; exit 1 means a regression;
exit 2 means the input is invalid. The gate compares the same corpus, count,
dimension, and index. It is deliberately data-only and never runs a benchmark
itself.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import experiments.reference_hardware as reference_hardware
from experiments.scale_contract import ContractError, validate_result

SCHEMA = "mycelium-scale-gate@1"


def load_receipt(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    validate_result(data)
    return data


def _check(
    name: str,
    baseline: float | None,
    candidate: float | None,
    *,
    max_drop: float | None = None,
    max_growth: float | None = None,
    min_ratio: float | None = None,
) -> dict:
    if baseline is None or candidate is None:
        return {
            "name": name,
            "ok": True,
            "baseline": baseline,
            "candidate": candidate,
            "note": "skipped",
        }
    if baseline <= 0 and max_growth is not None:
        return {
            "name": name,
            "ok": True,
            "baseline": baseline,
            "candidate": candidate,
            "note": "skipped",
        }
    if max_drop is not None:
        allowed = baseline - max_drop
        ok = candidate >= allowed
        rule = f"candidate >= baseline - {max_drop}"
    elif max_growth is not None:
        allowed = baseline * (1.0 + max_growth)
        ok = candidate <= allowed
        rule = f"candidate <= baseline * {1.0 + max_growth}"
    elif min_ratio is not None:
        allowed = baseline * (1.0 - min_ratio)
        ok = candidate >= allowed
        rule = f"candidate >= baseline * {1.0 - min_ratio}"
    else:
        raise ValueError("one threshold is required")
    return {
        "name": name,
        "ok": ok,
        "baseline": baseline,
        "candidate": candidate,
        "allowed": allowed,
        "rule": rule,
    }


def compare(
    baseline: dict,
    candidate: dict,
    *,
    max_recall_drop: float = 0.005,
    max_latency_regression: float = 0.25,
    max_qps_regression: float = 0.20,
    max_rss_regression: float = 0.25,
    max_bytes_regression: float = 0.10,
    max_build_regression: float = 0.25,
    require_same_hardware: bool = False,
) -> dict:
    validate_result(baseline)
    validate_result(candidate)
    for field in ("name", "dim", "count"):
        if baseline["corpus"][field] != candidate["corpus"][field]:
            raise ContractError(f"corpus.{field} mismatch")
    if baseline["index"] != candidate["index"]:
        raise ContractError("index mismatch")

    hardware = reference_hardware.summary(
        baseline.get("hardware"), candidate.get("hardware")
    )
    if require_same_hardware and hardware["mismatch"]:
        raise ContractError(
            "baseline and candidate were measured on different hardware classes "
            f"({hardware['mismatch']}; baseline {hardware['baseline']}; "
            f"candidate {hardware['candidate']}); latency, QPS, and RSS are not "
            "comparable across classes - regenerate the baseline on the runner "
            "that produces the candidate"
        )

    base = baseline["metrics"]
    cand = candidate["metrics"]
    checks = [
        _check(
            "recall_at_10",
            base["recall_at_10"],
            cand["recall_at_10"],
            max_drop=max_recall_drop,
        ),
        _check(
            "p50_ms",
            base["p50_ms"],
            cand["p50_ms"],
            max_growth=max_latency_regression,
        ),
        _check(
            "p95_ms",
            base["p95_ms"],
            cand["p95_ms"],
            max_growth=max_latency_regression,
        ),
        _check(
            "p99_ms",
            base["p99_ms"],
            cand["p99_ms"],
            max_growth=max_latency_regression,
        ),
        _check("qps", base["qps"], cand["qps"], min_ratio=max_qps_regression),
        _check(
            "rss_mb",
            base["rss_mb"],
            cand["rss_mb"],
            max_growth=max_rss_regression,
        ),
        _check(
            "bytes_per_vector",
            base["index_bytes"] / baseline["corpus"]["count"],
            cand["index_bytes"] / candidate["corpus"]["count"],
            max_growth=max_bytes_regression,
        ),
        _check(
            "bytes_per_query",
            base.get("bytes_per_query"),
            cand.get("bytes_per_query"),
            max_growth=max_bytes_regression,
        ),
        _check(
            "build_s",
            base["build_s"],
            cand["build_s"],
            max_growth=max_build_regression,
        ),
    ]
    failures = [check for check in checks if not check["ok"]]
    return {
        "schema": SCHEMA,
        "ok": not failures,
        "thresholds": {
            "max_recall_drop": max_recall_drop,
            "max_latency_regression": max_latency_regression,
            "max_qps_regression": max_qps_regression,
            "max_rss_regression": max_rss_regression,
            "max_bytes_regression": max_bytes_regression,
            "max_build_regression": max_build_regression,
            "require_same_hardware": require_same_hardware,
        },
        "hardware": hardware,
        "checks": checks,
        "failures": failures,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--max-recall-drop", type=float, default=0.005)
    parser.add_argument("--max-latency-regression", type=float, default=0.25)
    parser.add_argument("--max-qps-regression", type=float, default=0.20)
    parser.add_argument("--max-rss-regression", type=float, default=0.25)
    parser.add_argument("--max-bytes-regression", type=float, default=0.10)
    parser.add_argument("--max-build-regression", type=float, default=0.25)
    parser.add_argument(
        "--require-same-hardware",
        action="store_true",
        help=(
            "fail closed when the baseline and candidate were measured on "
            "different machine classes (same cores, ram within 25%)"
        ),
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        baseline = load_receipt(args.baseline)
        candidate = load_receipt(args.candidate)
        result = compare(
            baseline,
            candidate,
            max_recall_drop=args.max_recall_drop,
            max_latency_regression=args.max_latency_regression,
            max_qps_regression=args.max_qps_regression,
            max_rss_regression=args.max_rss_regression,
            max_bytes_regression=args.max_bytes_regression,
            max_build_regression=args.max_build_regression,
            require_same_hardware=args.require_same_hardware,
        )
    except (OSError, json.JSONDecodeError, ContractError) as error:
        print(f"scale gate: {error}")
        return 2

    result["baseline"] = str(args.baseline)
    result["candidate"] = str(args.candidate)
    if result["hardware"]["mismatch"]:
        print(
            "scale gate: hardware class differs "
            f"({result['hardware']['mismatch']}); latency, QPS, and RSS were "
            "measured across classes and the thresholds are not trustworthy for "
            "this pair",
            file=sys.stderr,
        )
    text = json.dumps(result, indent=2) + "\n"
    print(text, end="")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
