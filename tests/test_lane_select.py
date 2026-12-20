import json

import pytest

from mycelium.lane_select import LaneSelector


def test_select_bytes_and_recall_constraints():
    selector = LaneSelector.from_default()
    smallest = selector.select(64, prefer="bytes")
    assert smallest.metrics["bytes_per_code"] == 16
    constrained = selector.select(64, min_recall=0.95, max_bytes=80)
    assert constrained.metrics["recall_at_10"] >= 0.95
    assert constrained.metrics["bytes_per_code"] <= 80
    assert constrained.index in ("d4pq", "e8pq")


def test_select_recall_mse_and_kernel():
    selector = LaneSelector.from_default()
    recall = selector.select(64, prefer="recall")
    assert recall.metrics["recall_at_10"] == max(
        row["metrics"]["recall_at_10"] for row in selector.candidates(64)
    )
    mse = selector.select(64, prefer="mse")
    assert mse.metrics["mse"] == min(
        row["metrics"]["mse"] for row in selector.candidates(64)
    )
    e8 = selector.select(64, kernel="e8", prefer="bytes")
    assert e8.spec.kernel == "e8"
    assert e8.index == "e8pq"


def test_latency_preference_uses_ivf_and_index_override():
    selector = LaneSelector.from_default()
    latency = selector.select(64, prefer="latency", kernel="e8")
    assert latency.index == "e8ivf"
    assert selector.select(64, index="flat").index == "flat"


def test_high_recall_kernels_recommend_e8_indexes():
    rows = []
    for kernel, codec in (
        ("e8-hp", "packed-residual-e8-hp"),
        ("e8-e8", "packed-residual-e8-e8"),
    ):
        rows.append(
            {
                "lane_id": f"{kernel}.v1.d64.b8.q6.r10",
                "spec": {
                    "kernel": kernel,
                    "dim": 64,
                    "base_bits": 6,
                    "block": 8,
                    "residual_bits": 10,
                },
                "metrics": {
                    "bytes_per_code": 133,
                    "recall_at_10": 0.999,
                    "mse": 1e-8,
                },
                "codec": codec,
            }
        )
    selector = LaneSelector.from_report({"pareto": rows})
    for kernel in ("e8-hp", "e8-e8"):
        choice = selector.select(64, kernel=kernel)
        assert choice.spec.kernel == kernel
        assert choice.index == "e8pq"
        latency = selector.select(64, kernel=kernel, prefer="latency")
        assert latency.index == "e8ivf"


def test_selection_fails_closed():
    selector = LaneSelector.from_default()
    with pytest.raises(ValueError, match="no lane"):
        selector.select(64, min_recall=0.999999)
    with pytest.raises(ValueError, match="prefer"):
        selector.select(64, prefer="fastest")
    with pytest.raises(ValueError, match="index"):
        selector.select(64, index="nope")
    with pytest.raises(ValueError, match="dim"):
        selector.select(8)


def test_synthetic_report_and_public_choice():
    rows = [
        {
            "lane_id": "d4.v1.d8.b4.q4",
            "spec": {
                "kernel": "d4",
                "dim": 8,
                "base_bits": 4,
                "block": 4,
            },
            "metrics": {"bytes_per_code": 8, "recall_at_10": 0.9, "mse": 0.1},
        },
        {
            "lane_id": "e8.v1.d8.b8.q6.r5",
            "spec": {
                "kernel": "e8",
                "dim": 8,
                "base_bits": 6,
                "block": 8,
                "residual_bits": 5,
            },
            "metrics": {"bytes_per_code": 11, "recall_at_10": 0.95, "mse": 0.01},
        },
    ]
    selector = LaneSelector.from_report({"pareto": rows})
    choice = selector.select(8, min_recall=0.94)
    assert choice.lane_id == "e8.v1.d8.b8.q6.r5"
    assert choice.index == "flat"
    payload = choice.to_dict()
    assert payload["spec_hash"] == choice.spec_hash
    assert payload["lane_id"] == choice.lane_id


def test_cli_lane_recommend(tmp_path):
    from tests.test_cli import run_json

    result = run_json(
        "lane-recommend",
        "--dim",
        "64",
        "--min-recall",
        "0.95",
        "--max-bytes",
        "80",
        cwd=tmp_path,
    )
    assert result["lane"]["metrics"]["recall_at_10"] >= 0.95
    assert result["lane"]["metrics"]["bytes_per_code"] <= 80
    assert result["lane"]["index"] in ("d4pq", "e8pq")


def test_cli_lane_recommend_report(tmp_path):
    from tests.test_cli import run_json

    report = tmp_path / "report.json"
    report.write_text(
        json.dumps(
            {
                "pareto": [
                    {
                        "lane_id": "d4.v1.d8.b4.q4",
                        "spec": {
                            "kernel": "d4",
                            "dim": 8,
                            "base_bits": 4,
                            "block": 4,
                        },
                        "metrics": {
                            "bytes_per_code": 8,
                            "recall_at_10": 0.9,
                            "mse": 0.1,
                        },
                    }
                ]
            }
        )
    )
    result = run_json(
        "lane-recommend", "--dim", "8", "--report", report, cwd=tmp_path
    )
    assert result["lane"]["lane_id"] == "d4.v1.d8.b4.q4"
