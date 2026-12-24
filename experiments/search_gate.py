"""Regression gate for ``mycelium-search-perf@1`` receipts.

    python -m experiments.search_gate \
      --baseline labs/data/search_perf_baseline_20k.json \
      --candidate /tmp/search-perf.json

The gate compares the chosen plan's recall, latency, QPS, and byte counters.
It is data-only; it never runs a benchmark. Exit 0 is pass, 1 is a regression,
2 is an invalid input.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

SCHEMA = "mycelium-search-perf@1"
GATE_SCHEMA = "mycelium-search-gate@1"


class GateError(ValueError):
    pass


def load_receipt(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise GateError(str(error)) from error
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise GateError(f"schema must be {SCHEMA}")
    chosen = data.get("chosen")
    if not isinstance(chosen, dict) or not isinstance(chosen.get("plan"), dict):
        raise GateError("receipt needs chosen.plan")
    for field in ("recall_at_10", "p50_ms", "p95_ms", "p99_ms", "qps", "bytes_per_query"):
        value = chosen.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise GateError(f"chosen.{field} must be a number")
    corpus = data.get("corpus")
    if not isinstance(corpus, dict):
        raise GateError("receipt needs corpus")
    for field in ("name", "dim", "count"):
        if field not in corpus:
            raise GateError(f"corpus missing {field}")
    return data


def _check(
    name: str,
    baseline: float,
    candidate: float,
    *,
    max_growth: float | None = None,
    max_drop: float | None = None,
    min_ratio: float | None = None,
) -> dict:
    if max_growth is not None:
        allowed = baseline * (1.0 + max_growth)
        ok = candidate <= allowed
        rule = f"candidate <= baseline * {1.0 + max_growth}"
    elif max_drop is not None:
        allowed = baseline - max_drop
        ok = candidate >= allowed
        rule = f"candidate >= baseline - {max_drop}"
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
    max_recall_drop: float = 0.02,
    max_p99_regression: float = 1.0,
    max_qps_regression: float = 0.50,
    max_bytes_regression: float = 0.10,
    require_same_plan: bool = False,
) -> dict:
    for field in ("name", "dim", "count"):
        if baseline["corpus"][field] != candidate["corpus"][field]:
            raise GateError(f"corpus.{field} mismatch")
    base = baseline["chosen"]
    cand = candidate["chosen"]
    checks = [
        _check(
            "recall_at_10",
            float(base["recall_at_10"]),
            float(cand["recall_at_10"]),
            max_drop=max_recall_drop,
        ),
        _check(
            "p99_ms",
            float(base["p99_ms"]),
            float(cand["p99_ms"]),
            max_growth=max_p99_regression,
        ),
        _check(
            "qps",
            float(base["qps"]),
            float(cand["qps"]),
            min_ratio=max_qps_regression,
        ),
        _check(
            "bytes_per_query",
            float(base["bytes_per_query"]),
            float(cand["bytes_per_query"]),
            max_growth=max_bytes_regression,
        ),
    ]
    plan_changed = base["plan"] != cand["plan"]
    if require_same_plan:
        checks.append(
            {
                "name": "same_plan",
                "ok": not plan_changed,
                "baseline": base["plan"],
                "candidate": cand["plan"],
                "allowed": base["plan"],
                "rule": "candidate.plan == baseline.plan",
            }
        )
    failures = [check for check in checks if not check["ok"]]
    return {
        "schema": GATE_SCHEMA,
        "ok": not failures,
        "thresholds": {
            "max_recall_drop": max_recall_drop,
            "max_p99_regression": max_p99_regression,
            "max_qps_regression": max_qps_regression,
            "max_bytes_regression": max_bytes_regression,
            "require_same_plan": require_same_plan,
        },
        "baseline_plan": base["plan"],
        "candidate_plan": cand["plan"],
        "plan_changed": plan_changed,
        "checks": checks,
        "failures": failures,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--max-recall-drop", type=float, default=0.02)
    parser.add_argument("--max-p99-regression", type=float, default=1.0)
    parser.add_argument("--max-qps-regression", type=float, default=0.50)
    parser.add_argument("--max-bytes-regression", type=float, default=0.10)
    parser.add_argument(
        "--require-same-plan",
        action="store_true",
        help="fail when the baseline and candidate chose different plans",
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
            max_p99_regression=args.max_p99_regression,
            max_qps_regression=args.max_qps_regression,
            max_bytes_regression=args.max_bytes_regression,
            require_same_plan=args.require_same_plan,
        )
    except GateError as error:
        print(f"search gate: {error}")
        return 2
    result["baseline"] = str(args.baseline)
    result["candidate"] = str(args.candidate)
    text = json.dumps(result, indent=2) + "\n"
    print(text, end="")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
