"""Sweep with a control run and a stated budget, so a negative result is evidence.

A null result ("nothing beat the frontier") means little if the sweep cannot reproduce the
current default. This command re-runs the default `e8 6+5` inside the sweep, records what was
searched, and fails closed when the control drifts from a pinned baseline.

It writes its own report and never touches ``labs/data/lane_sweep_report.json``.

    python -m experiments.lane_control --profile fixed-128
    python -m experiments.lane_control --profile fixed-128 --baseline baseline.json --out report.json

``--baseline`` accepts either a metrics object with ``bytes_per_code``, ``mse``, and
``recall_at_10`` or a previous ``mycelium-lane-control@1`` report, whose control block is used.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

from mycelium.lane_lab import build_profile, evaluate_lane
from mycelium.store.lane_spec import LaneSpec

DEFAULT_GRID = (
    [("d4", bits, 0) for bits in range(2, 9)]
    + [("e8", base, residual) for base in range(5, 9) for residual in range(4, 8)]
)


def control_lane(dim: int) -> str:
    return "e8.v1.d%d.b8.q6.r5" % dim


def _baseline_metrics(baseline: dict | None) -> dict | None:
    if baseline is None:
        return None
    if not isinstance(baseline, dict):
        raise ValueError("baseline must be a JSON object")
    source = baseline
    if isinstance(baseline.get("control"), dict):
        control = baseline["control"]
        for key in ("measured", "expected"):
            if isinstance(control.get(key), dict):
                source = control[key]
                break
    metrics = {}
    for key in ("bytes_per_code", "mse", "recall_at_10"):
        if key not in source:
            raise ValueError(f"baseline needs {key}")
        metrics[key] = source[key]
    if isinstance(metrics["bytes_per_code"], bool) or not isinstance(
        metrics["bytes_per_code"], int
    ):
        raise ValueError("baseline bytes_per_code must be an integer")
    for key in ("mse", "recall_at_10"):
        value = metrics[key]
        if key == "recall_at_10" and value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"baseline {key} must be a number")
    return metrics


def _grid_extent(selected: list[tuple[str, int, int]], dim: int) -> dict:
    kernels = sorted({kernel for kernel, _, _ in selected})
    d4_bits = [base for kernel, base, _ in selected if kernel == "d4"]
    e8_bases = [base for kernel, base, _ in selected if kernel == "e8"]
    e8_residuals = [residual for kernel, _, residual in selected if kernel == "e8"]
    return {
        "kernel": kernels,
        "d4_bits": [min(d4_bits), max(d4_bits)] if d4_bits else [],
        "e8_base_bits": [min(e8_bases), max(e8_bases)] if e8_bases else [],
        "e8_residual_bits": [min(e8_residuals), max(e8_residuals)] if e8_residuals else [],
        "dim": dim,
    }


def build_report(
    profile: str = "fixed-128",
    grid=None,
    repeats: int = 3,
    baseline: dict | None = None,
) -> dict:
    corpus = build_profile(profile)
    dim = corpus["dim"]
    selected = list(grid or DEFAULT_GRID)
    wanted = control_lane(dim)
    if all(
        LaneSpec(kernel, dim, base, residual).lane_id() != wanted
        for kernel, base, residual in selected
    ):
        selected.append(("e8", 6, 5))
    repeat_count = max(1, int(repeats))

    rows = []
    for kernel, base, residual in selected:
        spec = LaneSpec(kernel, dim, base, residual)
        samples = [evaluate_lane(spec, corpus) for _ in range(repeat_count)]
        first = samples[0]
        encode_ms = statistics.median(sample["encode_ms"] for sample in samples)
        decode_ms = statistics.median(sample["decode_ms"] for sample in samples)
        rows.append(
            {
                "lane_id": spec.lane_id(),
                "bytes_per_code": int(first["bytes_per_code"]),
                "mse": float(first["mse"]),
                "recall_at_10": first.get("recall_at_10"),
                "encode_ms": round(encode_ms, 3),
                "decode_ms": round(decode_ms, 3),
                "encode_per_s": (
                    round(1000.0 * corpus["train_count"] / encode_ms, 1)
                    if encode_ms
                    else None
                ),
            }
        )

    measured = next(row for row in rows if row["lane_id"] == wanted)
    expected = _baseline_metrics(baseline) or {
        "bytes_per_code": measured["bytes_per_code"],
        "mse": measured["mse"],
        "recall_at_10": measured["recall_at_10"],
    }
    drift = abs(measured["mse"] - expected["mse"]) > 1e-6 * max(1.0, abs(expected["mse"]))
    passed = (
        measured["bytes_per_code"] == expected["bytes_per_code"]
        and not drift
        and measured["recall_at_10"] == expected["recall_at_10"]
    )

    return {
        "schema": "mycelium-lane-control@1",
        "harness_version": "1",
        "corpus": {
            "hash": corpus["hash"],
            "dim": dim,
            "profile": profile,
            "train": corpus["train_count"],
            "queries": corpus["query_count"],
            "seed": corpus["seed"],
            "source": corpus["source"],
        },
        "coverage": {
            "candidates": len(rows),
            "repeats_for_timing": repeat_count,
            "seeds": [corpus["seed"]],
            "grid": _grid_extent(selected, dim),
            "note": "fixed profile is deterministic; seeds lists the profile seed only",
        },
        "control": {
            "lane": wanted,
            "expected": expected,
            "measured": {
                "bytes_per_code": measured["bytes_per_code"],
                "mse": measured["mse"],
                "recall_at_10": measured["recall_at_10"],
            },
            "passed": passed,
        },
        "lanes": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="fixed-128")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        baseline = (
            json.loads(args.baseline.read_text(encoding="utf-8"))
            if args.baseline
            else None
        )
        report = build_report(args.profile, repeats=args.repeats, baseline=baseline)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"lane control: {error}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0 if report["control"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
