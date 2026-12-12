"""Unit tests for the S2 external baseline harness."""

from __future__ import annotations

import numpy as np

from experiments import baselines


def test_recall_counts_intersections_per_query():
    actual = np.array([[1, 2, 3], [4, 5, 6]])
    truth = np.array([[1, 9, 8], [4, 5, 7]])
    assert baselines._recall(actual, truth, 3) == 0.5


def test_metrics_reports_tail_latency_and_qps():
    latencies = np.array([1.0, 2.0, 3.0, 4.0])
    actual = np.array([[1], [2], [3], [4]])
    truth = np.array([[1], [2], [3], [4]])
    metrics = baselines._metrics(latencies, actual, truth, 1)
    assert metrics["recall_at_10"] == 1.0
    assert metrics["qps"] == 400.0
    assert metrics["p50_ms"] == 2.5
    assert metrics["max_ms"] == 4.0


def test_flat_tuning_returns_a_pair():
    tuning, best = baselines._tune(None, "flat", None, None, 10, 0.95)
    assert tuning["selected"] is None
    assert best is None
