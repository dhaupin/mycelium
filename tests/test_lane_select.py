import json

import pytest

from mycelium.lane_select import LaneSelector, NEAR_EXACT_RECALL


def _mixed_report():
    return {
        "pareto": [
            {
                "lane_id": "d4.v1.d64.b4.q4",
                "spec": {"kernel": "d4", "dim": 64, "base_bits": 4, "block": 4},
                "metrics": {"bytes_per_code": 32, "recall_at_10": 0.77, "mse": 0.04},
            },
            {
                "lane_id": "e8.v1.d64.b8.q6.r5",
                "spec": {
                    "kernel": "e8",
                    "dim": 64,
                    "base_bits": 6,
                    "block": 8,
                    "residual_bits": 5,
                },
                "metrics": {"bytes_per_code": 93, "recall_at_10": 0.96, "mse": 5e-6},
            },
            {
                "lane_id": "e8-hp.v1.d64.b8.q6.r10",
                "spec": {
                    "kernel": "e8-hp",
                    "dim": 64,
                    "base_bits": 6,
                    "block": 8,
                    "residual_bits": 10,
                },
                "metrics": {
                    "bytes_per_code": 133,
                    "recall_at_10": 0.9999,
                    "mse": 8e-7,
                },
                "opt_in": True,
            },
            {
                "lane_id": "e8-e8.v1.d64.b8.q6.r10",
                "spec": {
                    "kernel": "e8-e8",
                    "dim": 64,
                    "base_bits": 6,
                    "block": 8,
                    "residual_bits": 10,
                },
                "metrics": {
                    "bytes_per_code": 134,
                    "recall_at_10": 0.99995,
                    "mse": 7e-7,
                },
                "opt_in": True,
            },
        ]
    }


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
        selector.select(64, max_bytes=1)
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


def test_opt_in_rows_are_hidden_by_default():
    selector = LaneSelector.from_report(_mixed_report())
    choice = selector.select(64, prefer="recall")
    assert choice.lane_id == "e8.v1.d64.b8.q6.r5"
    assert all(
        item["row"].get("opt_in") is not True
        for item in selector.candidates(64)
    )


def test_include_high_recall_alone_returns_high_recall_lane():
    selector = LaneSelector.from_report(_mixed_report())
    choice = selector.select(64, include_high_recall=True)
    assert choice.spec.kernel == "e8-hp"
    assert choice.lane_id == "e8-hp.v1.d64.b8.q6.r10"
    assert choice.metrics["recall_at_10"] >= NEAR_EXACT_RECALL
    rows = selector.candidates(64, include_high_recall=True)
    assert rows and all(
        item["row"].get("opt_in") is True
        or item["spec"].kernel in ("e8-hp", "e8-e8")
        for item in rows
    )
    mse = selector.select(64, include_high_recall=True, prefer="mse")
    assert mse.spec.kernel == "e8-e8"
    recall = selector.select(64, include_high_recall=True, prefer="recall")
    assert recall.metrics["recall_at_10"] >= choice.metrics["recall_at_10"]


def test_include_high_recall_fails_closed_without_high_recall_rows():
    report = _mixed_report()
    report["pareto"] = [
        row for row in report["pareto"] if row.get("opt_in") is not True
    ]
    selector = LaneSelector.from_report(report)
    assert selector.select(64, prefer="recall").spec.kernel == "e8"
    with pytest.raises(ValueError, match="no lane"):
        selector.select(64, include_high_recall=True)


def test_near_exact_unlocks_and_enforces_near_exact_recall():
    selector = LaneSelector.from_report(_mixed_report())
    choice = selector.select(64, near_exact=True, prefer="recall")
    assert choice.spec.kernel in ("e8-hp", "e8-e8")
    assert choice.metrics["recall_at_10"] >= NEAR_EXACT_RECALL
    low = _mixed_report()
    for row in low["pareto"]:
        if row.get("opt_in"):
            row["metrics"]["recall_at_10"] = 0.998
    with pytest.raises(ValueError, match="no lane"):
        LaneSelector.from_report(low).select(64, near_exact=True)


def test_min_recall_near_exact_unlocks_opt_in_rows():
    selector = LaneSelector.from_report(_mixed_report())
    choice = selector.select(64, min_recall=0.999, prefer="recall")
    assert choice.spec.kernel == "e8-e8"
    assert choice.metrics["recall_at_10"] >= 0.999
    with pytest.raises(ValueError, match="no lane"):
        selector.select(64, min_recall=0.999999)


def test_explicit_high_recall_kernel_or_unmarked_rows():
    selector = LaneSelector.from_report(_mixed_report())
    for kernel in ("e8-hp", "e8-e8"):
        choice = selector.select(64, kernel=kernel)
        assert choice.spec.kernel == kernel
    unmarked = _mixed_report()
    for row in unmarked["pareto"]:
        row.pop("opt_in", None)
    choice = LaneSelector.from_report(unmarked).select(64, prefer="recall")
    assert choice.spec.kernel == "e8-e8"


def test_from_default_merges_optional_high_recall_report(monkeypatch, tmp_path):
    import mycelium.lane_select as lane_select_module

    high = tmp_path / "high_recall.json"
    high.write_text(
        json.dumps(
            {
                "rows": [
                    {
                        "lane_id": "e8-hp.v1.d64.b8.q6.r10",
                        "spec": {
                            "kernel": "e8-hp",
                            "dim": 64,
                            "base_bits": 6,
                            "block": 8,
                            "residual_bits": 10,
                        },
                        "metrics": {
                            "bytes_per_code": 133,
                            "recall_at_10": 1.0,
                            "mse": 1e-9,
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(lane_select_module, "HIGH_RECALL_REPORT", high)
    selector = lane_select_module.LaneSelector.from_default()
    assert all(
        item["spec"].kernel != "e8-hp" for item in selector.candidates(64)
    )
    choice = selector.select(64, near_exact=True)
    assert choice.lane_id == "e8-hp.v1.d64.b8.q6.r10"
    assert choice.index == "e8pq"
    monkeypatch.setattr(
        lane_select_module, "HIGH_RECALL_REPORT", tmp_path / "missing.json"
    )
    base = lane_select_module.LaneSelector.from_default()
    assert base.select(64, prefer="recall").metrics["recall_at_10"] < NEAR_EXACT_RECALL


def test_cli_lane_recommend_high_recall_and_near_exact(tmp_path):
    from tests.test_cli import run_json

    report = tmp_path / "mixed_report.json"
    report.write_text(json.dumps(_mixed_report()), encoding="utf-8")
    result = run_json(
        "lane-recommend",
        "--dim",
        "64",
        "--report",
        report,
        "--high-recall",
        cwd=tmp_path,
    )
    assert result["lane"]["lane_id"] == "e8-hp.v1.d64.b8.q6.r10"
    assert result["lane"]["spec"]["kernel"] == "e8-hp"
    result = run_json(
        "lane-recommend",
        "--dim",
        "64",
        "--report",
        report,
        "--prefer",
        "recall",
        "--near-exact",
        cwd=tmp_path,
    )
    assert result["lane"]["metrics"]["recall_at_10"] >= NEAR_EXACT_RECALL
    result = run_json(
        "lane-recommend",
        "--dim",
        "64",
        "--report",
        report,
        "--prefer",
        "recall",
        "--min-recall",
        "0.999",
        cwd=tmp_path,
    )
    assert result["lane"]["metrics"]["recall_at_10"] >= 0.999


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


def test_default_report_returns_measured_high_recall_rows():
    selector = LaneSelector.from_default()
    near = selector.select(64, near_exact=True)
    assert near.spec.kernel in ("e8-hp", "e8-e8")
    assert near.metrics["bytes_per_code"] == 133
    assert near.metrics["recall_at_10"] >= NEAR_EXACT_RECALL
    scalar = selector.select(
        64, kernel="e8-hp", min_recall=1.0, prefer="bytes"
    )
    assert scalar.lane_id == "e8-hp.v1.d64.b8.q6.r14"
    assert scalar.metrics["bytes_per_code"] == 165
    lattice = selector.select(
        64, kernel="e8-e8", min_recall=1.0, prefer="bytes"
    )
    assert lattice.lane_id == "e8-e8.v1.d64.b8.q6.r14"
    assert lattice.metrics["bytes_per_code"] == 166
    sift = selector.select(128, near_exact=True)
    assert sift.spec.dim == 128
    assert sift.spec.kernel in ("e8-hp", "e8-e8")
    assert sift.metrics["recall_at_10"] >= NEAR_EXACT_RECALL
    high = selector.select(64, include_high_recall=True)
    assert high.lane_id == "e8-hp.v1.d64.b8.q6.r10"
    assert high.metrics["bytes_per_code"] == 133
    sift_high = selector.select(128, include_high_recall=True)
    assert sift_high.spec.dim == 128
    assert sift_high.spec.kernel in ("e8-hp", "e8-e8")


def test_cli_lane_recommend_uses_default_high_recall_report(tmp_path):
    from tests.test_cli import run_json

    high = run_json(
        "lane-recommend", "--dim", "64", "--high-recall", cwd=tmp_path
    )
    assert high["lane"]["lane_id"] == "e8-hp.v1.d64.b8.q6.r10"
    assert high["lane"]["spec"]["kernel"] == "e8-hp"
    result = run_json(
        "lane-recommend", "--dim", "64", "--near-exact", cwd=tmp_path
    )
    assert result["lane"]["spec"]["kernel"] in ("e8-hp", "e8-e8")
    assert result["lane"]["metrics"]["recall_at_10"] >= NEAR_EXACT_RECALL
