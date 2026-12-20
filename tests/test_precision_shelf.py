"""Focused tests for the T266 precision-shelf harness helpers."""

from __future__ import annotations

import numpy as np

from experiments import precision_shelf as ps


def test_top_k_is_stable_by_column_index_on_ties():
    distances = np.array([[1.0, 0.5, 0.5, 0.5, 2.0]])
    assert ps.top_k(distances, 3).tolist() == [[1, 2, 3]]


def test_truth_and_metrics_handles_rank_and_zero_miss():
    train = np.array(
        [[0.0, 0.0], [1.0, 0.0], [2.0, 0.0], [3.0, 0.0]], dtype=float
    )
    queries = np.array([[0.1, 0.0], [2.8, 0.0]], dtype=float)
    truth = ps.truth_topk(queries, train, k=3)
    perfect = ps.truth_and_metrics(queries, train, truth)
    assert perfect["recall_at_1"] == 1.0
    assert perfect["recall_at_10"] == 1.0
    assert perfect["zero_miss_top10_rate"] == 1.0
    assert perfect["exact_order_rate"] == 1.0
    # Store order changes which neighbor is closest for the first query.
    swapped = train[[1, 0, 2, 3]]
    wrong = ps.truth_and_metrics(queries, swapped, truth)
    assert wrong["recall_at_10"] < 1.0
    assert wrong["mean_top10_rank_error"] > 0


def test_decimal_bytes_and_scalar_quantization_shrink_payload():
    rng = np.random.default_rng(0)
    train = rng.normal(size=(64, 8))
    assert ps._decimal_bytes(train, 8) >= ps._decimal_bytes(train, 1)
    decoded, payload_bytes = ps._uniform_scalar(train, 4)
    assert decoded.shape == train.shape
    assert payload_bytes == 4
    assert np.max(np.abs(decoded - train)) < 2.0


def test_shelf_summary_finds_plateau_and_zero_miss():
    rows = []
    for bits, recall in ((2, 0.5), (4, 0.99), (6, 0.9995), (8, 1.0)):
        rows.append(
            {
                "family": "scalar_uniform",
                "variant": f"bits_{bits}",
                "params": {"bits": bits},
                "recall_at_10": recall,
                "recall_at_1": 1.0 if recall == 1.0 else 0.5,
                "zero_miss_top10_rate": 1.0 if recall == 1.0 else 0.0,
                "bytes_per_vector": bits,
            }
        )
    summary = ps.shelf_summary(rows)
    family = summary["families"]["scalar_uniform"]
    assert family["plateau_recall_at_10"] == 1.0
    assert family["within_1e-3"]["x"] == 6
    assert family["first_zero_miss_and_top1"]["variant"] == "bits_8"
    assert summary["smallest_zero_miss"]["variant"] == "bits_8"
