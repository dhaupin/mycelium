"""Tests for vectorized FWHT and the T270 rotation sweep helpers."""

from __future__ import annotations

import math

import numpy as np
import pytest

from experiments.rotation_sweep import (
    DCTTransform,
    OrthogonalTransform,
    PermutationTransform,
    _even_odd_order,
    _evaluate_config,
    _topk,
    _transpose8_order,
)
from mycelium.store.transforms import (
    SUPPORTED_TRANSFORMS,
    HadamardTransform,
    block_fwht,
    fwht,
)


def _reference_fwht(values):
    array = np.asarray(values, dtype=float)
    n = array.shape[-1]
    result = np.array(array, dtype=float, copy=True)
    step = 1
    while step < n:
        for start in range(0, n, step * 2):
            left = result[..., start : start + step].copy()
            right = result[..., start + step : start + step * 2].copy()
            result[..., start : start + step] = left + right
            result[..., start + step : start + step * 2] = left - right
        step *= 2
    return result / math.sqrt(n)


@pytest.mark.parametrize("shape", [(2,), (16,), (3, 16), (4, 64), (2, 3, 4, 16)])
def test_vectorized_fwht_is_bitwise_identical_to_reference(shape):
    values = np.random.default_rng(17).normal(size=shape)
    assert np.array_equal(fwht(values), _reference_fwht(values))


def test_fwht_keeps_power_of_two_error_and_block_golden():
    with pytest.raises(ValueError, match="power-of-two"):
        fwht(np.zeros(24))
    with pytest.raises(ValueError, match="power-of-two"):
        fwht(np.zeros(0))
    transform = HadamardTransform(72, 42)
    values = np.random.default_rng(7).normal(size=(3, 72))
    assert np.allclose(transform.inverse(transform.forward(values)), values)
    assert block_fwht(np.ones((2, 72)))[0, 0] == pytest.approx(math.sqrt(8))
    assert SUPPORTED_TRANSFORMS == {"identity", "hadamard"}


def test_experiment_transforms_are_invertible_and_orthogonal():
    values = np.random.default_rng(11).normal(size=(12, 64))
    identity = HadamardTransform(64, 123)
    for transform in (
        identity,
        DCTTransform(64),
        OrthogonalTransform(64, 7),
        PermutationTransform(64, _transpose8_order(64)),
        PermutationTransform(64, _even_odd_order(64)),
    ):
        transformed = transform.forward(values)
        restored = transform.inverse(transformed)
        assert np.allclose(restored, values, atol=1e-10)
        assert np.allclose(
            np.sum(transformed**2, axis=1),
            np.sum(values**2, axis=1),
            atol=1e-10,
        )


def test_permutations_cover_every_dimension_once():
    for order in (_transpose8_order(64), _even_odd_order(64)):
        assert sorted(order.tolist()) == list(range(64))
        assert len(set(order.tolist())) == 64
    assert np.array_equal(_transpose8_order(60), np.arange(60))


def test_topk_ties_are_stable_and_evaluate_config_reports_shelf_metrics():
    distances = np.array([[1.0, 1.0, 0.5, 1.0], [2.0, 1.0, 2.0, 0.0]])
    assert _topk(distances, 3).tolist() == [[2, 0, 1], [3, 1, 0]]

    rng = np.random.default_rng(5)
    train = rng.normal(size=(80, 64))
    queries = rng.normal(size=(12, 64))
    truth = _topk(
        np.sum(queries**2, axis=1)[:, None]
        + np.sum(train**2, axis=1)[None, :]
        - 2.0 * queries @ train.T,
        5,
    )
    row = _evaluate_config(
        train, queries, truth, ("e8-q6r8", "residual", 6, 8), k=5
    )
    assert row["bytes_per_code"] == 117
    assert 0.0 <= row["recall_at_10"] <= 1.0
    assert row["exact_query_rate"] <= row["exact_set_rate"]
    assert row["mse"] >= 0.0
