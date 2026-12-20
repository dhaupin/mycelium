"""Focused tests for T272-PERF-CA4BF near-exact holdout helpers."""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

from experiments.near_exact_holdout import (
    clopper_pearson_upper,
    compare_predictions,
    main,
    required_zero_miss_queries,
    top_k,
)


def test_top_k_stable_tie_order():
    distances = np.array(
        [
            [1.0, 0.5, 0.5, 0.5, 2.0],
            [3.0, 3.0, 0.0, 0.0, 1.0],
        ]
    )
    assert top_k(distances, 3).tolist() == [[1, 2, 3], [2, 3, 4]]


def test_compare_predictions_counts_exact_and_misses():
    truth = np.array([[0, 1, 2, 3], [4, 5, 6, 7]])
    predicted = np.array([[0, 1, 2, 3], [4, 6, 5, 8]])
    counts = compare_predictions(truth, predicted)
    assert counts == {
        "n_queries": 2,
        "k": 4,
        "top1_hits": 2,
        "top10_hits": 7,
        "zero_miss_queries": 1,
        "missed_queries": 1,
        "missed_neighbors": 1,
        "exact_order_queries": 1,
        "exact_order_failures": 1,
    }


def test_clopper_pearson_zero_miss_formula_and_monotonicity():
    n = 1000
    expected = 1.0 - 0.025 ** (1.0 / n)
    assert clopper_pearson_upper(0, n) == pytest.approx(expected, rel=1e-12)
    assert clopper_pearson_upper(0, 100) > clopper_pearson_upper(0, 1000)
    bounds = [clopper_pearson_upper(k, n) for k in (0, 1, 5, 50, 500, 1000)]
    assert bounds == sorted(bounds)
    assert bounds[-1] == 1.0
    assert clopper_pearson_upper(1000, 1000) == 1.0


def test_clopper_pearson_matches_scipy_when_available():
    scipy_stats = pytest.importorskip("scipy.stats")
    for successes, total in ((0, 500), (3, 500), (17, 2000), (100, 1000)):
        expected = float(
            scipy_stats.beta.ppf(0.975, successes + 1, total - successes)
        )
        assert clopper_pearson_upper(successes, total) == pytest.approx(
            expected, abs=2e-7
        )


def test_required_zero_miss_queries():
    assert required_zero_miss_queries(1e-3) == math.ceil(
        math.log(0.025) / math.log1p(-1e-3)
    )
    assert required_zero_miss_queries(1e-4) > required_zero_miss_queries(1e-3)
    assert required_zero_miss_queries(1e-12) > 3_000_000_000_000
    with pytest.raises(ValueError):
        required_zero_miss_queries(0.0)


def test_fast_cli_receipt_and_report_digits_only(tmp_path):
    receipt_path = tmp_path / "holdout.json"
    report_path = tmp_path / "holdout.md"
    exit_code = main(
        [
            "--fast",
            "--corpora",
            "digits",
            "--out",
            str(receipt_path),
            "--report",
            str(report_path),
        ]
    )
    assert exit_code == 0
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["schema"] == "mycelium-near-exact-holdout@1"
    assert receipt["task_key"] == "T272-PERF-CA4BF"
    assert list(receipt["corpora"]) == ["digits"]
    assert receipt["overall"]["hp_scalar_b6_r16"]["bytes_per_vector"] == 181
    assert receipt["overall"]["existing_e8_b6_r5"]["bytes_per_vector"] == 93
    assert receipt["required_queries_for_upper_bound"]["1e-12"] > 3_000_000_000_000
    assert receipt["shelf"]["per_corpus"]["digits"]["minimal_bytes_zero_miss"]
    report = report_path.read_text(encoding="utf-8")
    assert "T272-PERF-CA4BF" in report
    assert "1e-12" in report
    assert "Clopper-Pearson" in report
    assert "Caveats" in report
