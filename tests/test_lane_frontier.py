"""The lane-frontier board carries floor distance, search cost, and a budget flag."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "lane_frontier.py"
OUT = ROOT / "labs" / "data" / "lane_frontier.json"
WEB_OUT = ROOT / "web" / "public" / "data" / "lane_frontier.json"
SWEEP = ROOT / "labs" / "data" / "lane_sweep_report.json"


def _module():
    spec = importlib.util.spec_from_file_location("lane_frontier", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_frontier_copies_match_and_are_derived_from_the_sweep():
    module = _module()
    assert OUT.is_file() and WEB_OUT.is_file()
    assert OUT.read_bytes() == WEB_OUT.read_bytes()
    board = json.loads(OUT.read_text(encoding="utf-8"))
    sweep = json.loads(SWEEP.read_text(encoding="utf-8"))
    assert board["schema"] == "mycelium-lane-frontier@1"
    assert board["budget_ms"] > 0
    assert board["source"] == "labs/data/lane_sweep_report.json"
    assert len(board["rows"]) == len(sweep["pareto"])
    assert {row["lane_id"] for row in board["rows"]} == {
        row["lane_id"] for row in sweep["pareto"]
    }
    previous = None
    for row in board["rows"]:
        for field in (
            "lane_id",
            "bytes_per_code",
            "mse",
            "recall_at_10",
            "search_ms",
            "floor_bits",
            "rate_floor_ratio",
            "within_budget",
        ):
            assert field in row, field
        assert row["bytes_per_code"] > 0
        assert row["floor_bits"] > 0
        assert row["rate_floor_ratio"] == pytest.approx(
            row["bytes_per_code"] * 8.0 / row["floor_bits"], rel=1e-3
        )
        assert row["rate_floor_ratio"] >= 1.0
        assert row["within_budget"] is (row["search_ms"] <= board["budget_ms"])
        ordering = (row["bytes_per_code"], row["mse"], row["lane_id"])
        if previous is not None:
            assert ordering >= previous
        previous = ordering
    assert module.main(["--check"]) == 0


def test_build_writes_byte_identical_copies_and_honors_budget(tmp_path):
    module = _module()
    report = {
        "code_version": "test",
        "corpus": {
            "hash": "abc",
            "dim": 64,
            "samples": 128,
            "clusters": 8,
            "seed": 33,
        },
        "search_budget_ms": 5.0,
        "frontier": [
            {
                "lane_id": "e8.v1.d64.b8.q6.r5",
                "spec_hash": "a" * 64,
                "bytes_per_code": 64,
                "mse": 0.2,
                "recall_at_10": None,
                "self_hit": 1.0,
                "search_ms": 1.5,
                "floor_bits": 1.0,
                "rate_floor_ratio": 1.0,
                "within_budget": True,
            },
            {
                "lane_id": "e8.v1.d64.b8.q7.r5",
                "spec_hash": "b" * 64,
                "bytes_per_code": 72,
                "mse": 0.05,
                "recall_at_10": 0.99,
                "self_hit": 1.0,
                "search_ms": 8.0,
            },
        ],
    }
    sweep = tmp_path / "sweep.json"
    sweep.write_text(json.dumps(report), encoding="utf-8")
    out = tmp_path / "labs" / "frontier.json"
    web = tmp_path / "web" / "frontier.json"
    frontier = module.write_copies(sweep, out=out, web_out=web, budget_ms=2.0)
    assert out.read_bytes() == web.read_bytes()
    assert frontier["budget_ms"] == 2.0
    rows = {row["lane_id"]: row for row in frontier["rows"]}
    assert rows["e8.v1.d64.b8.q6.r5"]["within_budget"] is True
    assert rows["e8.v1.d64.b8.q7.r5"]["within_budget"] is False
    assert rows["e8.v1.d64.b8.q7.r5"]["rate_floor_ratio"] > 1.0


def test_frontier_accepts_a_timing_free_report_without_timing_fields(tmp_path):
    module = _module()
    report = {
        "corpus": {"hash": "abc", "dim": 16, "samples": 16},
        "pareto": [
            {
                "lane_id": "e8.v1.d16.b8.q6.r5",
                "metrics": {"bytes_per_code": 20, "mse": 0.5, "self_hit": 1.0},
            }
        ],
    }
    frontier = module.build_frontier(report)
    row = frontier["rows"][0]
    assert row["search_ms"] is None
    assert row["within_budget"] is False
    assert row["floor_bits"] > 0
    assert row["rate_floor_ratio"] >= 1.0
