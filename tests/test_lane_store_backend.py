"""Tests for the store-backed lane bench (real compact store/index paths)."""

from __future__ import annotations

import importlib.util
import math

import numpy as np
import pytest

from mycelium.lane_lab import build_profile, evaluate_lane
from mycelium.lane_store import (
    GRAPH_EXTRA_MESSAGE,
    evaluate_store_lane,
)
from mycelium.store.lane_spec import LaneSpec, SearchSpec

TIMING_KEYS = {"fit_ms", "encode_ms", "decode_ms", "search_ms"}


def _strip_timing(metrics: dict) -> dict:
    return {key: value for key, value in metrics.items() if key not in TIMING_KEYS}


def _ivf_spec(kernel: str = "e8", nprobe: int = 4, candidates: int = 64):
    base_bits = 6 if kernel == "e8" else 3
    residual = 5 if kernel == "e8" else 0
    return LaneSpec(
        kernel,
        64,
        base_bits,
        residual,
        search=SearchSpec(
            policy="ivf",
            candidate_budget=candidates,
            nprobe=nprobe,
            rerank="exact",
        ),
    )


def _exact_spec(kernel: str = "d4", dim: int = 64):
    base_bits = 3 if kernel == "d4" else 6
    residual = 0 if kernel == "d4" else 5
    return LaneSpec(
        kernel,
        dim,
        base_bits,
        residual,
        search=SearchSpec(policy="exact", rerank="exact"),
    )


def test_store_flat_and_exact_paths_differ_as_expected():
    train_count = 128
    query_count = 32

    flat_lane = LaneSpec.from_lane_id("d4.v1.d64.b4.q3")
    flat = evaluate_store_lane(flat_lane, "fixed-64")
    assert flat["query_count"] == query_count
    assert 0.0 <= flat["recall_at_10"] < 1.0
    assert flat["self_hit"] == 1.0
    assert flat["candidates_scanned"] == query_count * train_count
    assert flat["bytes_read"] == flat["candidates_scanned"] * flat["bytes_per_code"]

    exact_lane = _exact_spec("d4", 64)
    exact = evaluate_store_lane(exact_lane, "fixed-64")
    assert exact["query_count"] == query_count
    assert exact["recall_at_10"] == 1.0
    assert exact["self_hit"] == 1.0
    assert exact["candidates_scanned"] == query_count * train_count
    assert exact["bytes_read"] == exact["candidates_scanned"] * 64 * 4
    assert exact["bytes_read"] != flat["bytes_read"]
    assert exact["bytes_per_code"] == flat["bytes_per_code"]
    assert exact["mse"] == flat["mse"]

    # Store code decoding has the same reconstruction error as the compute
    # lane evaluator for a flat lane.
    compute = evaluate_lane(flat_lane, "fixed-64")
    assert flat["mse"] == compute["mse"]
    assert flat["recall_at_10"] == compute["recall_at_10"]
    assert flat["self_hit"] == compute["self_hit"]


def test_store_flat_matches_e8_codec_fit_and_work_counters():
    lane = LaneSpec.from_lane_id("e8.v1.d64.b8.q6.r5")
    store = evaluate_store_lane(lane, "fixed-64")
    compute = evaluate_lane(lane, "fixed-64")
    assert store["bytes_per_code"] == 93
    assert store["mse"] == compute["mse"]
    assert store["recall_at_10"] == compute["recall_at_10"]
    assert store["self_hit"] == compute["self_hit"]
    assert store["candidates_scanned"] == 32 * 128
    assert store["bytes_read"] == 32 * 128 * 93
    assert math.isclose(
        store["compression_ratio"], 64 * 4 / 93, rel_tol=1e-12
    )


def test_store_profile_dict_and_other_dimensions():
    profile = build_profile("fixed-128")
    lane = LaneSpec("d4", 128, 4)
    metrics = evaluate_store_lane(lane, profile)
    assert metrics["query_count"] == 24
    assert metrics["candidates_scanned"] == 24 * 96
    assert metrics["bytes_read"] == metrics["candidates_scanned"] * metrics["bytes_per_code"]
    assert 0.0 <= metrics["recall_at_10"] <= 1.0

    transformed = LaneSpec("d4", 64, 3, transform="hadamard", transform_seed=7)
    hadamard = evaluate_store_lane(transformed, "fixed-64")
    assert hadamard["query_count"] == 32
    assert 0.0 <= hadamard["recall_at_10"] <= 1.0
    assert hadamard["mse"] > 0.0
    assert hadamard["bytes_per_code"] == 24


def test_store_self_queries_profile_keeps_legacy_metric_shape():
    lane = LaneSpec.from_lane_id("d4.v1.d64.b4.q3")
    metrics = evaluate_store_lane(lane, "synthetic-64")
    assert "recall_at_10" not in metrics
    assert "query_count" not in metrics
    assert metrics["self_hit"] == 1.0
    assert metrics["candidates_scanned"] == 32 * 128
    assert metrics["bytes_read"] == metrics["candidates_scanned"] * metrics["bytes_per_code"]


@pytest.mark.parametrize("kernel", ["e8", "d4"])
def test_store_ivf_uses_real_index_with_exact_rerank(kernel):
    lane = _ivf_spec(kernel=kernel)
    metrics = evaluate_store_lane(lane, "fixed-64")
    assert metrics["query_count"] == 32
    assert 0.0 <= metrics["recall_at_10"] <= 1.0
    # With 4 of 8 cells probed and exact rerank, recall should be high but is
    # not forced to 1.0.
    assert metrics["recall_at_10"] > 0.5
    assert metrics["self_hit"] > 0.5
    assert metrics["candidates_scanned"] > 0
    assert metrics["candidates_scanned"] >= 32
    assert metrics["candidates_scanned"] <= 32 * 128
    assert metrics["bytes_read"] == metrics["candidates_scanned"] * 64 * 4

    flat_lane = LaneSpec(kernel, 64, 6 if kernel == "e8" else 3, 5 if kernel == "e8" else 0)
    flat = evaluate_store_lane(flat_lane, "fixed-64")
    assert metrics["bytes_per_code"] == flat["bytes_per_code"]
    assert metrics["mse"] == flat["mse"]


def test_store_ivf_and_adc_validation_fails_closed():
    bad_policies = [
        SearchSpec(policy="adc"),
        SearchSpec(policy="ivf", candidate_budget=0, nprobe=4, rerank="exact"),
        SearchSpec(policy="ivf", candidate_budget=64, nprobe=0, rerank="exact"),
        SearchSpec(policy="ivf", candidate_budget=64, nprobe=4, rerank="none"),
        SearchSpec(policy="graph", candidate_budget=64, nprobe=4, rerank="exact"),
        SearchSpec(policy="graph", candidate_budget=0, nprobe=0, rerank="exact"),
        SearchSpec(policy="graph", candidate_budget=64, nprobe=0, rerank="none"),
        SearchSpec(policy="flat", candidate_budget=8),
        SearchSpec(policy="exact", nprobe=1),
    ]
    for search in bad_policies:
        lane = LaneSpec("d4", 64, 4, search=search)
        with pytest.raises(ValueError):
            evaluate_store_lane(lane, "fixed-64")


def test_store_graph_runs_or_fails_closed():
    lane = LaneSpec(
        "d4",
        64,
        4,
        search=SearchSpec(
            policy="graph", candidate_budget=64, rerank="exact"
        ),
    )
    if importlib.util.find_spec("faiss") is None:
        with pytest.raises(RuntimeError) as excinfo:
            evaluate_store_lane(lane, "fixed-64")
        assert "faiss-cpu" in str(excinfo.value)
        assert "mycelium-db[graph]" in str(excinfo.value)
        assert str(excinfo.value) == GRAPH_EXTRA_MESSAGE
    else:
        metrics = evaluate_store_lane(lane, "fixed-64")
        assert metrics["query_count"] == 32
        assert 0.0 <= metrics["recall_at_10"] <= 1.0
        assert metrics["candidates_scanned"] == 32 * min(128, 64)
        assert metrics["bytes_read"] == metrics["candidates_scanned"] * 64 * 4


def test_store_backend_is_deterministic_and_ignores_timing():
    lane = LaneSpec.from_lane_id("d4.v1.d64.b4.q3")
    first = evaluate_store_lane(lane, "fixed-64")
    second = evaluate_store_lane(lane, "fixed-64")
    assert _strip_timing(first) == _strip_timing(second)

    ivf = _ivf_spec("e8")
    first_ivf = evaluate_store_lane(ivf, "fixed-64")
    second_ivf = evaluate_store_lane(ivf, "fixed-64")
    assert _strip_timing(first_ivf) == _strip_timing(second_ivf)


def test_store_backend_input_validation():
    lane = LaneSpec("d4", 64, 4)
    with pytest.raises(ValueError, match="dim"):
        evaluate_store_lane(LaneSpec("d4", 128, 4), "fixed-64")
    with pytest.raises(ValueError, match="k must be a positive integer"):
        evaluate_store_lane(lane, "fixed-64", k=0)
    with pytest.raises(ValueError, match="k must be a positive integer"):
        evaluate_store_lane(lane, "fixed-64", k=True)
    with pytest.raises(TypeError, match="LaneSpec"):
        evaluate_store_lane({"kernel": "d4"}, "fixed-64")

    good = build_profile("fixed-64")
    bad_train = np.array(good["train"], dtype=float, copy=True)
    bad_train[0, 0] = np.nan
    with pytest.raises(ValueError, match="finite"):
        evaluate_store_lane(lane, {"train": bad_train, "queries": good["queries"]})
    bad_query = np.array(good["queries"], dtype=float, copy=True)
    bad_query[0, 0] = np.inf
    with pytest.raises(ValueError, match="finite"):
        evaluate_store_lane(lane, {"train": good["train"], "queries": bad_query})
