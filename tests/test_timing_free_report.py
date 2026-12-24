"""A sweep report must be byte-comparable across runs; timing is the only noise."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _sweep():
    spec = importlib.util.spec_from_file_location(
        "lane_sweep", ROOT / "experiments/lane_sweep.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _report() -> dict:
    return {
        "generated_at": "2026-12-24T00:00:00+00:00",
        "harness_version": "1",
        "code_version": "0.4.0",
        "corpus": {"hash": "abc", "dim": 64},
        "candidates": 1,
        "passed": 1,
        "failed": 0,
        "cached": 0,
        "pareto_count": 1,
        "pareto": [
            {
                "lane_id": "e8.v1.d64.b8.q6.r5",
                "cached": False,
                "floor_bits": 70.0,
                "rate_floor_ratio": 8.0,
                "within_budget": True,
                "metrics": {
                    "bytes_per_code": 70,
                    "mse": 0.1,
                    "self_hit": 1.0,
                    "fit_ms": 1.2,
                    "encode_ms": 2.3,
                    "decode_ms": 3.4,
                    "search_ms": 4.5,
                },
            }
        ],
        "search_budget_ms": 5.0,
        "frontier": [
            {
                "lane_id": "e8.v1.d64.b8.q6.r5",
                "bytes_per_code": 70,
                "mse": 0.1,
                "recall_at_10": None,
                "search_ms": 4.5,
                "floor_bits": 70.0,
                "rate_floor_ratio": 8.0,
                "within_budget": True,
            }
        ],
    }


def test_timing_free_is_identical_across_runs():
    sweep = _sweep()
    first = _report()
    second = copy.deepcopy(first)
    second["generated_at"] = "2026-12-25T09:00:00+00:00"
    second["cached"] = 1
    second["pareto"][0]["cached"] = True
    second["pareto"][0]["within_budget"] = False
    second["pareto"][0]["metrics"].update(
        fit_ms=9.9, encode_ms=8.8, decode_ms=7.7, search_ms=6.6
    )
    second["frontier"][0]["within_budget"] = False
    second["frontier"][0]["search_ms"] = 8.8

    left = json.dumps(sweep.timing_free_report(first), sort_keys=True)
    right = json.dumps(sweep.timing_free_report(second), sort_keys=True)
    assert left == right

    out = sweep.timing_free_report(first)
    assert out["timing_free"] is True
    assert "generated_at" not in out
    assert "cached" not in out
    assert "fit_ms" not in out["pareto"][0]["metrics"]
    assert "within_budget" not in out["pareto"][0]
    assert out["pareto"][0]["metrics"]["bytes_per_code"] == 70
    assert out["pareto"][0]["floor_bits"] == 70.0
    assert out["pareto"][0]["rate_floor_ratio"] == 8.0
    assert "search_ms" not in out["frontier"][0]
    assert "within_budget" not in out["frontier"][0]
    assert out["frontier"][0]["floor_bits"] == 70.0
    assert out["search_budget_ms"] == 5.0


def test_timing_free_keeps_deterministic_aggregates():
    sweep = _sweep()
    report = {
        "pareto": [
            {
                "metrics": {
                    "mse": 0.1,
                    "mse_std": 0.01,
                    "mse_ci95_low": 0.09,
                    "fit_ms": 1.0,
                }
            }
        ]
    }
    metrics = sweep.timing_free_report(report)["pareto"][0]["metrics"]
    assert "fit_ms" not in metrics
    assert metrics["mse_std"] == 0.01
    assert metrics["mse_ci95_low"] == 0.09


def test_timing_free_does_not_mutate_the_input():
    sweep = _sweep()
    report = _report()
    before = json.dumps(report, sort_keys=True)
    sweep.timing_free_report(report)
    assert json.dumps(report, sort_keys=True) == before
