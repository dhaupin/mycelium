"""Focused tests for the error-bound certification helper module."""

from __future__ import annotations

import numpy as np
import pytest

from experiments.error_bound_core import (
    certify_norms,
    certify_top_k,
    distance_error_bounds,
    interval_bounds,
    stable_top_k_indices,
    upward_float_bound,
)


@pytest.mark.parametrize("dtype", [np.float16, np.float32])
def test_upward_float_bound_rounds_up_and_preserves_dtype(dtype):
    min_subnormal = 2.0**-24 if dtype == np.float16 else 2.0**-149
    ulp_at_one = 2.0**-10 if dtype == np.float16 else 2.0**-23
    max_finite = float(np.finfo(dtype).max)
    values = np.array(
        [
            0.0,
            min_subnormal * 0.25,
            min_subnormal,
            1.0,
            1.0 + 2.0**-40,
            1.5,
            max_finite,
            max_finite * 1.5,
        ],
        dtype=np.float64,
    )
    result = upward_float_bound(values, dtype)
    assert result.dtype == np.dtype(dtype)
    assert result.shape == values.shape
    back = result.astype(np.float64)
    assert np.all(back >= values)
    assert back[0] == 0.0
    assert back[1] == min_subnormal
    assert back[2] == min_subnormal
    assert back[3] == 1.0
    assert back[4] == 1.0 + ulp_at_one
    assert back[5] == 1.5
    assert back[6] == max_finite
    assert np.isposinf(back[7])


@pytest.mark.parametrize("dtype", [np.float16, np.float32])
def test_upward_float_bound_random_is_idempotent_and_valid(dtype):
    rng = np.random.default_rng(20261220)
    values = 10.0 ** rng.uniform(-20.0, 3.0, size=512)
    result = upward_float_bound(values, dtype)
    back = result.astype(np.float64)
    assert np.all(back >= values)
    finite = np.isfinite(back)
    assert finite.any()
    again = upward_float_bound(back[finite], dtype)
    assert np.array_equal(again.astype(np.float64), back[finite])


def test_upward_float_bound_scalar_and_validation():
    scalar = upward_float_bound(1.0 + 2.0**-40, np.float32)
    assert np.shape(scalar) == ()
    assert float(scalar) == 1.0 + 2.0**-23
    with pytest.raises(ValueError):
        upward_float_bound([-1.0], np.float16)
    with pytest.raises(ValueError):
        upward_float_bound([np.nan], np.float32)
    with pytest.raises(ValueError):
        upward_float_bound([1.0], np.float64)


def test_distance_error_bounds_holds_for_random_vectors():
    rng = np.random.default_rng(7)
    for dim in (1, 8, 64):
        for magnitude in (1e-6, 1.0, 1e5):
            queries = rng.normal(size=(11, dim)) * magnitude
            decoded = rng.normal(size=(37, dim)) * magnitude
            scale = 10.0 ** rng.uniform(-9.0, -1.0, size=(37, 1)) * magnitude
            errors = rng.normal(size=(37, dim)) * scale
            originals = decoded + errors
            code_distances = np.sum(
                (queries[:, None, :] - decoded[None, :, :]) ** 2, axis=2
            )
            exact_distances = np.sum(
                (queries[:, None, :] - originals[None, :, :]) ** 2, axis=2
            )
            norms = np.linalg.norm(originals - decoded, axis=1)
            delta = distance_error_bounds(code_distances, norms)
            assert delta.shape == code_distances.shape
            assert np.all(np.isfinite(delta))
            assert np.all(delta >= 0.0)
            diff = np.abs(exact_distances - code_distances)
            assert np.all(diff <= delta)
            # A looser norm bound must remain valid too.
            loose = distance_error_bounds(code_distances, norms * 1.5 + 1e-12)
            assert np.all(diff <= loose)


def test_distance_error_bounds_near_zero_and_large_values():
    rng = np.random.default_rng(11)
    base = 1e8 + rng.normal(size=(3, 64))
    decoded = base + 1e-7 * rng.normal(size=(3, 64))
    errors = 1e-7 * rng.normal(size=(3, 64))
    originals = decoded + errors
    queries = base
    code_distances = np.sum(
        (queries[:, None, :] - decoded[None, :, :]) ** 2, axis=2
    )
    exact_distances = np.sum(
        (queries[:, None, :] - originals[None, :, :]) ** 2, axis=2
    )
    norms = np.linalg.norm(errors, axis=1)
    delta = distance_error_bounds(code_distances, norms)
    assert np.all(np.abs(exact_distances - code_distances) <= delta)
    # Zero error needs no interval spread beyond the tiny rounding allowance.
    zero = distance_error_bounds(np.array([[0.0, 4.0]]), np.zeros(2))
    assert zero.shape == (1, 2)
    assert zero[0, 0] <= 1e-300
    assert zero[0, 1] <= 1e-10


def test_distance_error_bounds_validation():
    with pytest.raises(ValueError):
        distance_error_bounds(np.zeros((2, 3)), np.zeros(2))
    with pytest.raises(ValueError):
        distance_error_bounds(np.zeros((2, 3)), -np.ones(3))
    with pytest.raises(ValueError):
        distance_error_bounds(np.zeros((2, 3)), np.array([0.0, np.nan, 0.0]))
    with pytest.raises(ValueError):
        distance_error_bounds(np.zeros(3), np.zeros(3))


def test_interval_bounds_containment():
    rng = np.random.default_rng(19)
    decoded = rng.normal(size=(25, 16))
    errors = rng.normal(size=(25, 16)) * 0.1
    originals = decoded + errors
    queries = rng.normal(size=(9, 16))
    code_distances = np.sum(
        (queries[:, None, :] - decoded[None, :, :]) ** 2, axis=2
    )
    exact_distances = np.sum(
        (queries[:, None, :] - originals[None, :, :]) ** 2, axis=2
    )
    norms = np.linalg.norm(errors, axis=1)
    lower, upper = interval_bounds(code_distances, norms)
    delta = distance_error_bounds(code_distances, norms)
    assert lower.shape == upper.shape == code_distances.shape
    assert np.all(lower >= 0.0)
    assert np.all(lower <= upper)
    assert np.allclose(lower, np.maximum(0.0, code_distances - delta))
    assert np.allclose(upper, code_distances + delta)
    assert np.all(lower <= exact_distances)
    assert np.all(exact_distances <= upper)


def test_certify_top_k_clear_gaps_and_output_types():
    distances = np.array(
        [
            [0.5, 1.0, 2.0, 3.0, 4.0, 10.0],
            [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
        ]
    )
    lower = np.maximum(0.0, distances - 0.1)
    upper = distances + 0.1
    result = certify_top_k(distances, lower, upper, 3)
    assert result["predicted"].dtype == np.int64
    assert np.array_equal(result["predicted"], [[0, 1, 2], [0, 1, 2]])
    assert np.array_equal(result["set_certified"], [True, True])
    assert np.array_equal(result["order_certified"], [True, True])
    assert np.array_equal(result["flagged"], [False, False])
    assert np.all(result["set_margin"] > 0.0)
    assert np.all(result["order_margin"] > 0.0)
    # The order margin is the tightest adjacent or boundary margin.
    assert result["order_margin"] == pytest.approx([0.3, 0.8])
    assert np.all(result["order_margin"] <= result["set_margin"])


def test_certify_top_k_set_without_order_and_boundary_ties():
    # Adjacent selected intervals overlap, but every selected upper bound is
    # far below the outside lower bound: the set is proven, the order is not.
    distances = np.array([[1.0, 1.5, 10.0, 11.0]])
    lower = np.array([[0.5, 1.2, 9.0, 10.0]])
    upper = np.array([[2.0, 2.1, 12.0, 13.0]])
    result = certify_top_k(distances, lower, upper, 2)
    assert np.array_equal(result["predicted"], [[0, 1]])
    assert result["set_certified"].tolist() == [True]
    assert result["order_certified"].tolist() == [False]
    assert result["flagged"].tolist() == [True]
    assert result["set_margin"][0] == pytest.approx(6.9)
    assert result["order_margin"][0] == pytest.approx(-0.8)

    # Touching boundary intervals (margin exactly zero) are not certified.
    boundary = certify_top_k(
        np.array([[1.0, 2.0, 3.0]]),
        np.array([[0.5, 1.0, 2.5]]),
        np.array([[1.5, 2.5, 3.5]]),
        2,
    )
    assert boundary["set_margin"][0] == 0.0
    assert boundary["set_certified"].tolist() == [False]
    assert boundary["order_certified"].tolist() == [False]
    assert boundary["flagged"].tolist() == [True]


def test_certify_top_k_stable_ties_and_single_item():
    distances = np.array([[1.0, 1.0, 10.0]])
    lower = np.maximum(0.0, distances - 0.1)
    upper = distances + 0.1
    result = certify_top_k(distances, lower, upper, 2)
    assert np.array_equal(result["predicted"], [[0, 1]])
    assert result["set_certified"].tolist() == [True]
    # Equal selected code distances cannot be strictly ordered by the bounds.
    assert result["order_certified"].tolist() == [False]
    assert result["order_margin"][0] == pytest.approx(-0.2)
    assert result["flagged"].tolist() == [True]

    top1 = certify_top_k(
        np.array([[1.0, 5.0]]),
        np.array([[0.5, 4.0]]),
        np.array([[1.5, 6.0]]),
        1,
    )
    assert np.array_equal(top1["predicted"], [[0]])
    assert top1["set_certified"].tolist() == [True]
    assert top1["order_certified"].tolist() == [True]
    assert top1["flagged"].tolist() == [False]

    top1_ambiguous = certify_top_k(
        np.array([[1.0, 1.2]]),
        np.array([[0.0, 0.0]]),
        np.array([[2.0, 2.0]]),
        1,
    )
    assert top1_ambiguous["set_certified"].tolist() == [False]
    assert top1_ambiguous["order_certified"].tolist() == [False]
    assert top1_ambiguous["flagged"].tolist() == [True]


def test_certify_top_k_handles_k_ge_n_and_empty_shapes():
    distances = np.array([[1.0, 2.0, 3.0], [1.0, 2.0, 3.0]])
    lower = np.maximum(0.0, distances - 0.1)
    upper = distances + 0.1
    all_rows = certify_top_k(distances, lower, upper, 5)
    assert np.array_equal(all_rows["predicted"], [[0, 1, 2], [0, 1, 2]])
    assert all_rows["set_certified"].tolist() == [True, True]
    assert all_rows["order_certified"].tolist() == [True, True]
    assert np.isposinf(all_rows["set_margin"]).all()
    assert np.all(np.isfinite(all_rows["order_margin"]))

    overlapping = certify_top_k(
        distances,
        np.array([[0.5, 0.5, 2.0], [0.5, 0.5, 2.0]]),
        np.array([[1.5, 2.5, 3.5], [1.5, 2.5, 3.5]]),
        5,
    )
    assert overlapping["set_certified"].tolist() == [True, True]
    assert overlapping["order_certified"].tolist() == [False, False]
    assert overlapping["order_margin"].tolist() == pytest.approx([-1.0, -1.0])

    empty_queries = certify_top_k(np.zeros((0, 4)), np.zeros((0, 4)), np.zeros((0, 4)), 2)
    assert empty_queries["predicted"].shape == (0, 2)
    assert empty_queries["set_certified"].shape == (0,)
    assert empty_queries["order_margin"].shape == (0,)

    empty_rows = certify_top_k(np.zeros((3, 0)), np.zeros((3, 0)), np.zeros((3, 0)), 2)
    assert empty_rows["predicted"].shape == (3, 0)
    assert empty_rows["set_certified"].tolist() == [True, True, True]
    assert empty_rows["order_certified"].tolist() == [True, True, True]
    assert np.isposinf(empty_rows["set_margin"]).all()
    assert empty_rows["flagged"].tolist() == [False, False, False]

    zero_k = certify_top_k(distances, lower, upper, 0)
    assert zero_k["predicted"].shape == (2, 0)
    assert zero_k["order_certified"].tolist() == [True, True]


def test_certify_top_k_random_soundness_and_near_tie_flags():
    rng = np.random.default_rng(23)
    dim = 8
    queries = rng.normal(size=(40, dim))
    decoded = rng.normal(size=(60, dim))
    errors = 0.03 * rng.normal(size=(60, dim))
    originals = decoded + errors
    code_distances = np.sum(
        (queries[:, None, :] - decoded[None, :, :]) ** 2, axis=2
    )
    exact_distances = np.sum(
        (queries[:, None, :] - originals[None, :, :]) ** 2, axis=2
    )
    norms = np.linalg.norm(errors, axis=1)
    lower, upper = interval_bounds(code_distances, norms)
    result = certify_top_k(code_distances, lower, upper, 5)
    truth = np.argsort(exact_distances, axis=1, kind="stable")[:, :5]
    predicted = result["predicted"]
    assert np.array_equal(result["flagged"], ~result["order_certified"])
    for row in range(len(queries)):
        if result["set_certified"][row]:
            assert set(predicted[row].tolist()) == set(truth[row].tolist())
        if result["order_certified"][row]:
            assert np.array_equal(predicted[row], truth[row])
    # Random small errors often leave close boundaries; make sure the harness
    # sees flags and never sees an unsound certificate.
    assert result["flagged"].any()
    # With exact (zero-width) intervals, every row is strictly separated unless
    # two exact distances tie.
    exact_only = certify_top_k(exact_distances, exact_distances, exact_distances, 5)
    exact_predicted = exact_only["predicted"]
    for row in range(len(queries)):
        if exact_only["set_certified"][row]:
            assert set(exact_predicted[row].tolist()) == set(truth[row].tolist())
        if exact_only["order_certified"][row]:
            assert np.array_equal(exact_predicted[row], truth[row])


def test_certify_top_k_predictions_match_stable_argsort_for_ties():
    rng = np.random.default_rng(29)
    distances = rng.integers(0, 4, size=(15, 12)).astype(np.float64)
    lower = distances - 1.0
    upper = distances + 1.0
    result = certify_top_k(distances, lower, upper, 4)
    expected = np.argsort(distances, axis=1, kind="stable")[:, :4]
    assert np.array_equal(result["predicted"], expected)
    assert result["flagged"].tolist() == [True] * 15


def test_stable_top_k_indices_matches_stable_argsort_with_ties():
    rng = np.random.default_rng(31)
    for distances in (
        rng.integers(0, 4, size=(25, 13)).astype(np.float64),
        rng.normal(size=(25, 13)),
        np.zeros((4, 5)),
    ):
        for k in (0, 1, 3, 5, 13, 20):
            result = stable_top_k_indices(distances, k)
            expected = np.argsort(distances, axis=1, kind="stable")[
                :, : min(k, distances.shape[1])
            ]
            assert result.dtype == np.int64
            assert np.array_equal(result, expected)
    with pytest.raises(ValueError):
        stable_top_k_indices(np.zeros((2, 3)), -1)


def test_certify_norms_matches_interval_bounds_plus_certify_top_k():
    rng = np.random.default_rng(37)
    queries = rng.normal(size=(41, 8))
    decoded = rng.normal(size=(63, 8))
    errors = 0.04 * rng.normal(size=(63, 8))
    originals = decoded + errors
    code_distances = np.sum(
        (queries[:, None, :] - decoded[None, :, :]) ** 2, axis=2
    )
    exact_distances = np.sum(
        (queries[:, None, :] - originals[None, :, :]) ** 2, axis=2
    )
    norms = np.linalg.norm(errors, axis=1)
    fast = certify_norms(code_distances, norms, 5)
    lower, upper = interval_bounds(code_distances, norms)
    reference = certify_top_k(code_distances, lower, upper, 5)
    assert np.array_equal(fast["predicted"], reference["predicted"])
    assert np.array_equal(fast["set_certified"], reference["set_certified"])
    assert np.array_equal(
        fast["order_certified"], reference["order_certified"]
    )
    assert np.array_equal(fast["flagged"], reference["flagged"])
    assert np.allclose(fast["set_margin"], reference["set_margin"])
    assert np.allclose(fast["order_margin"], reference["order_margin"])
    truth = np.argsort(exact_distances, axis=1, kind="stable")[:, :5]
    for row in range(len(queries)):
        if fast["set_certified"][row]:
            assert set(fast["predicted"][row]) == set(truth[row])
        if fast["order_certified"][row]:
            assert np.array_equal(fast["predicted"][row], truth[row])
    # Edge cases mirror certify_top_k.
    assert certify_norms(np.zeros((0, 4)), np.zeros(4), 2)[
        "predicted"
    ].shape == (0, 2)
    assert certify_norms(np.zeros((3, 0)), np.zeros(0), 2)[
        "order_certified"
    ].tolist() == [True, True, True]
    assert certify_norms(np.zeros((2, 3)), np.zeros(3), 0)[
        "order_certified"
    ].tolist() == [True, True]


def test_certify_top_k_validation():
    distances = np.zeros((2, 3))
    with pytest.raises(ValueError):
        certify_top_k(distances, np.zeros((2, 2)), np.zeros((2, 3)), 1)
    with pytest.raises(ValueError):
        certify_top_k(distances, np.ones((2, 3)), np.zeros((2, 3)), 1)
    with pytest.raises(ValueError):
        certify_top_k(distances, distances, distances, -1)
    with pytest.raises(ValueError):
        certify_top_k(distances, distances, distances, 1.5)
    with pytest.raises(ValueError):
        certify_top_k(distances, distances, distances, 1.0)
    with pytest.raises(ValueError):
        certify_top_k(distances, np.full((2, 3), np.nan), distances, 1)
