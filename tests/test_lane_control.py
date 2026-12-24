"""A sweep must reproduce the default and record its budget, or it is not evidence."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _module():
    spec = importlib.util.spec_from_file_location(
        "lane_control", ROOT / "experiments/lane_control.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_control_passes_and_coverage_is_recorded():
    report = _module().build_report(
        "fixed-128", grid=(("e8", 6, 5), ("d4", 8, 0)), repeats=2
    )
    assert report["control"]["passed"] is True
    assert report["coverage"]["candidates"] == 2
    assert report["coverage"]["repeats_for_timing"] == 2
    assert len(report["lanes"]) == 2
    ids = {row["lane_id"] for row in report["lanes"]}
    assert "e8.v1.d128.b8.q6.r5" in ids
    assert report["corpus"]["hash"]


def test_control_fails_on_a_wrong_baseline():
    report = _module().build_report(
        "fixed-128",
        grid=(("e8", 6, 5),),
        repeats=1,
        baseline={"bytes_per_code": 1, "mse": 1.0, "recall_at_10": 0.0},
    )
    assert report["control"]["passed"] is False


def test_control_is_added_when_the_grid_omits_it():
    report = _module().build_report("fixed-128", grid=(("d4", 8, 0),), repeats=1)
    assert report["control"]["lane"] == "e8.v1.d128.b8.q6.r5"
    assert report["coverage"]["candidates"] == 2
