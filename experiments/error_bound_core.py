"""Pure NumPy helpers for error-bound top-k certification.

These helpers convert per-row reconstruction error norm bounds into
squared-L2 distance intervals and certify strict top-k set/order separation.
They are prototype measurement helpers; no product lane or snapshot format
depends on them.
"""

from __future__ import annotations

import operator

import numpy as np

# Squared-L2 distance computation sums ``dim`` nonnegative terms. 4096 eps is
# a conservative float64 rounding allowance for dimensions up to a few
# thousand while staying negligible relative to the distance scale.
_FLOAT_ROUNDING_TERMS = 4096.0
_MIN_ROUNDING_SCALE = 1e-300


def _as_finite_float64(values, name: str, *, ndim: int | None = None) -> np.ndarray:
    array = np.asarray(values, dtype=np.float64)
    if ndim is not None and array.ndim != ndim:
        raise ValueError(f"{name} must be {ndim}-D, got shape {array.shape}")
    if not np.all(np.isfinite(array)):
        raise ValueError(f"{name} must contain only finite values")
    return array


def upward_float_bound(values, dtype) -> np.ndarray:
    """Return the smallest stored float >= each input value.

    ``values`` must contain finite nonnegative float64 norms.  The result has
    the same shape and ``dtype`` (float16 or float32), and casting it back to
    float64 yields a value >= the corresponding input. Zeros, subnormals, and
    finite values that overflow the target format are handled.
    """
    target = np.dtype(dtype)
    if target not in (np.dtype(np.float16), np.dtype(np.float32)):
        raise ValueError("dtype must be float16 or float32")
    array = _as_finite_float64(values, "values")
    if np.any(array < 0.0):
        raise ValueError("values must be nonnegative")
    with np.errstate(over="ignore", invalid="ignore", under="ignore"):
        cast = array.astype(target)
        back = cast.astype(np.float64)
    need_up = back < array
    if np.any(need_up):
        # Nonnegative IEEE floats order monotonically as unsigned bit patterns,
        # so the next representable value is bits + 1.
        if target == np.dtype(np.float16):
            bits = cast.view(np.uint16)
            bumped = np.where(need_up, bits + np.uint16(1), bits).astype(
                np.uint16
            )
            cast = bumped.view(np.float16)
        else:
            bits = cast.view(np.uint32)
            bumped = np.where(need_up, bits + np.uint32(1), bits).astype(
                np.uint32
            )
            cast = bumped.view(np.float32)
    return np.asarray(cast, dtype=target)


def _distance_error_bounds_validated(
    distances: np.ndarray, norms: np.ndarray
) -> np.ndarray:
    clipped = np.maximum(distances, 0.0)
    root = np.sqrt(clipped)
    robust = norms[None, :]
    spread = 2.0 * root * robust + robust * robust
    eps = float(np.finfo(np.float64).eps)
    # Bound both rounded squared-L2 evaluations around the interval scale.
    scale = (
        np.abs(distances)
        + clipped
        + spread
        + _MIN_ROUNDING_SCALE
    )
    margin = _FLOAT_ROUNDING_TERMS * eps * scale
    return np.asarray(spread + margin, dtype=np.float64)


def distance_error_bounds(code_distances, error_norms) -> np.ndarray:
    """Return per-row squared-distance error bounds.

    Given squared code distances ``d`` with shape ``(m, n)`` and per-row
    reconstruction error norm upper bounds ``r`` with shape ``(n,)``, return
    ``delta`` with shape ``(m, n)`` such that, in exact arithmetic,

    ``|exact_sq_l2(q, x) - code_sq_l2(q, x_hat)| <= delta``

    when ``||x - x_hat||_2 <= r``.  The bound is
    ``2 * sqrt(max(d, 0)) * r + r**2`` plus a conservative float64 rounding
    allowance.
    """
    distances = _as_finite_float64(code_distances, "code_distances", ndim=2)
    norms = _as_finite_float64(error_norms, "error_norms", ndim=1)
    if distances.shape[1] != norms.shape[0]:
        raise ValueError(
            "error_norms length must match code_distances columns "
            f"({distances.shape[1]}), got {norms.shape[0]}"
        )
    if np.any(norms < 0.0):
        raise ValueError("error_norms must be nonnegative")
    return _distance_error_bounds_validated(distances, norms)


def interval_bounds(code_distances, error_norms) -> tuple[np.ndarray, np.ndarray]:
    """Return ``(lower, upper)`` squared-L2 intervals for exact distances."""
    distances = _as_finite_float64(code_distances, "code_distances", ndim=2)
    norms = _as_finite_float64(error_norms, "error_norms", ndim=1)
    if distances.shape[1] != norms.shape[0]:
        raise ValueError(
            "error_norms length must match code_distances columns "
            f"({distances.shape[1]}), got {norms.shape[0]}"
        )
    if np.any(norms < 0.0):
        raise ValueError("error_norms must be nonnegative")
    delta = _distance_error_bounds_validated(distances, norms)
    lower = np.maximum(0.0, distances - delta)
    upper = np.maximum(distances + delta, lower)
    return (
        np.asarray(lower, dtype=np.float64),
        np.asarray(upper, dtype=np.float64),
    )


def _stable_top_k_impl(distances: np.ndarray, k_eff: int) -> np.ndarray:
    m, n = distances.shape
    if k_eff == 0:
        return np.empty((m, 0), dtype=np.int64)
    if k_eff >= n:
        return np.asarray(
            np.argsort(distances, axis=1, kind="stable"), dtype=np.int64
        )
    if m == 0:
        return np.empty((0, k_eff), dtype=np.int64)
    threshold = np.partition(distances, k_eff - 1, axis=1)[:, k_eff - 1]
    less = distances < threshold[:, None]
    equal = distances == threshold[:, None]
    less_rows, less_cols = np.nonzero(less)
    if less_rows.size:
        counts_less = np.bincount(less_rows, minlength=m)
    else:
        counts_less = np.zeros(m, dtype=np.int64)
    need_equal = (k_eff - counts_less).astype(np.int64, copy=False)
    eq_rows, eq_cols = np.nonzero(equal)
    if eq_rows.size:
        starts = np.searchsorted(eq_rows, np.arange(m), side="left")
        ranks = np.arange(eq_rows.size) - starts[eq_rows]
        keep = ranks < need_equal[eq_rows]
        chosen_rows = eq_rows[keep]
        chosen_cols = eq_cols[keep]
    else:  # pragma: no cover - threshold always has an equal element
        chosen_rows = np.empty(0, dtype=np.int64)
        chosen_cols = np.empty(0, dtype=np.int64)
    all_rows = np.concatenate([less_rows, chosen_rows])
    all_cols = np.concatenate([less_cols, chosen_cols])
    if all_rows.size != m * k_eff:  # pragma: no cover - invariant
        raise RuntimeError("stable top-k selection produced the wrong count")
    order = np.lexsort((all_cols, all_rows))
    all_rows = all_rows[order]
    all_cols = all_cols[order]
    selected_idx = all_cols.reshape(m, k_eff).astype(np.int64, copy=False)
    selected_vals = distances[
        np.arange(m)[:, None], selected_idx
    ]
    inner = np.argsort(selected_vals, axis=1, kind="stable")
    return np.take_along_axis(selected_idx, inner, axis=1).astype(
        np.int64, copy=False
    )


def stable_top_k_indices(distances, k) -> np.ndarray:
    """Return stable top-k column indices per row without a full row sort."""
    distances = _as_finite_float64(distances, "distances", ndim=2)
    try:
        k_int = operator.index(k)
    except TypeError as error:
        raise ValueError("k must be an integer") from error
    if k_int < 0:
        raise ValueError("k must be a nonnegative integer")
    return _stable_top_k_impl(distances, min(k_int, distances.shape[1]))


def certify_norms(code_distances, error_norms, k) -> dict[str, np.ndarray]:
    """Certify top-k directly from code distances and error norm bounds.

    This fuses interval construction with certification and avoids building a
    full upper-bound matrix or sorting every row.  Results match
    ``certify_top_k(distances, *interval_bounds(distances, error_norms), k)``.
    """
    distances = _as_finite_float64(code_distances, "code_distances", ndim=2)
    norms = _as_finite_float64(error_norms, "error_norms", ndim=1)
    if distances.shape[1] != norms.shape[0]:
        raise ValueError(
            "error_norms length must match code_distances columns "
            f"({distances.shape[1]}), got {norms.shape[0]}"
        )
    if np.any(norms < 0.0):
        raise ValueError("error_norms must be nonnegative")
    try:
        k_int = operator.index(k)
    except TypeError as error:
        raise ValueError("k must be an integer") from error
    if k_int < 0:
        raise ValueError("k must be a nonnegative integer")
    m, n = distances.shape
    k_eff = min(k_int, n)
    if m == 0:
        return {
            "predicted": np.empty((0, k_eff), dtype=np.int64),
            "set_certified": np.zeros(0, dtype=bool),
            "order_certified": np.zeros(0, dtype=bool),
            "set_margin": np.zeros(0, dtype=np.float64),
            "order_margin": np.zeros(0, dtype=np.float64),
            "flagged": np.zeros(0, dtype=bool),
        }
    if k_eff == 0:
        return {
            "predicted": np.empty((m, 0), dtype=np.int64),
            "set_certified": np.ones(m, dtype=bool),
            "order_certified": np.ones(m, dtype=bool),
            "set_margin": np.full(m, np.inf, dtype=np.float64),
            "order_margin": np.full(m, np.inf, dtype=np.float64),
            "flagged": np.zeros(m, dtype=bool),
        }
    predicted = _stable_top_k_impl(distances, k_eff)
    delta = _distance_error_bounds_validated(distances, norms)
    rows = np.arange(m)[:, None]
    selected_index = np.take_along_axis(distances, predicted, axis=1)
    selected_delta = delta[rows, predicted]
    selected_lower = np.maximum(0.0, selected_index - selected_delta)
    selected_upper = np.maximum(
        selected_index + selected_delta, selected_lower
    )
    max_selected_upper = selected_upper.max(axis=1)
    if n > k_eff:
        np.subtract(distances, delta, out=delta)
        np.maximum(delta, 0.0, out=delta)
        part_idx = np.argpartition(delta, kth=k_eff, axis=1)[:, : k_eff + 1]
        part_vals = np.take_along_axis(delta, part_idx, axis=1)
        in_predicted = (
            part_idx[:, :, None] == predicted[:, None, :]
        ).any(axis=2)
        outside_vals = np.where(in_predicted, np.inf, part_vals)
        min_outside_lower = outside_vals.min(axis=1)
        set_margin = min_outside_lower - max_selected_upper
        set_certified = set_margin > 0.0
    else:
        set_margin = np.full(m, np.inf, dtype=np.float64)
        set_certified = np.ones(m, dtype=bool)
    if k_eff >= 2:
        adjacent = (selected_lower[:, 1:] - selected_upper[:, :-1]).min(
            axis=1
        )
    else:
        adjacent = np.full(m, np.inf, dtype=np.float64)
    order_margin = np.minimum(adjacent, set_margin)
    order_certified = order_margin > 0.0
    return {
        "predicted": predicted,
        "set_certified": set_certified,
        "order_certified": order_certified,
        "set_margin": np.asarray(set_margin, dtype=np.float64),
        "order_margin": np.asarray(order_margin, dtype=np.float64),
        "flagged": ~order_certified,
    }


def certify_top_k(distances, lower, upper, k) -> dict[str, np.ndarray]:
    """Certify strict top-k set and order separation from distance intervals.

    ``distances`` is the code-distance matrix ``(m, n)``. ``lower`` and
    ``upper`` bracket the exact squared-L2 distances with the same shape.
    Predictions use a stable sort of ``distances`` (ties by column index).

    ``set_certified`` means ``max(selected upper) < min(outside lower)`` and
    is always true when ``n <= k`` (the top-k set is every row). ``order_certified``
    additionally requires each adjacent predicted pair to satisfy
    ``upper[p_t] < lower[p_{t+1}]``. ``set_margin`` is
    ``min(outside lower) - max(selected upper)`` (``+inf`` when there is no
    outside row). ``order_margin`` is the minimum of the adjacent and boundary
    margins (``+inf`` when there are no adjacent pairs and no outside row).
    Certified means margin > 0 strictly, so exact ties are flagged.
    ``k`` is clamped to ``n`` like the holdout ``top_k`` helper.
    """
    distances = _as_finite_float64(distances, "distances", ndim=2)
    lower = _as_finite_float64(lower, "lower", ndim=2)
    upper = _as_finite_float64(upper, "upper", ndim=2)
    if lower.shape != distances.shape or upper.shape != distances.shape:
        raise ValueError(
            "distances, lower, and upper must have the same shape "
            f"({distances.shape}), got {lower.shape} and {upper.shape}"
        )
    if np.any(lower > upper):
        raise ValueError("lower bounds must not exceed upper bounds")
    try:
        k_int = operator.index(k)
    except TypeError as error:
        raise ValueError("k must be an integer") from error
    if k_int < 0:
        raise ValueError("k must be a nonnegative integer")
    m, n = distances.shape
    k_eff = min(k_int, n)
    if m == 0:
        return {
            "predicted": np.empty((0, k_eff), dtype=np.int64),
            "set_certified": np.zeros(0, dtype=bool),
            "order_certified": np.zeros(0, dtype=bool),
            "set_margin": np.zeros(0, dtype=np.float64),
            "order_margin": np.zeros(0, dtype=np.float64),
            "flagged": np.zeros(0, dtype=bool),
        }
    if k_eff == 0:
        return {
            "predicted": np.empty((m, 0), dtype=np.int64),
            "set_certified": np.ones(m, dtype=bool),
            "order_certified": np.ones(m, dtype=bool),
            "set_margin": np.full(m, np.inf, dtype=np.float64),
            "order_margin": np.full(m, np.inf, dtype=np.float64),
            "flagged": np.zeros(m, dtype=bool),
        }

    predicted = _stable_top_k_impl(distances, k_eff)
    rows = np.arange(m)[:, None]
    selected_lower = lower[rows, predicted]
    selected_upper = upper[rows, predicted]
    max_selected_upper = selected_upper.max(axis=1)

    if n > k_eff:
        # The minimum outside lower bound is among the k_eff + 1 smallest
        # lower values, because at most k_eff indices are selected.
        part_idx = np.argpartition(lower, kth=k_eff, axis=1)[:, : k_eff + 1]
        part_vals = np.take_along_axis(lower, part_idx, axis=1)
        in_predicted = (
            part_idx[:, :, None] == predicted[:, None, :]
        ).any(axis=2)
        outside_vals = np.where(in_predicted, np.inf, part_vals)
        min_outside_lower = outside_vals.min(axis=1)
        set_margin = min_outside_lower - max_selected_upper
        set_certified = set_margin > 0.0
    else:
        set_margin = np.full(m, np.inf, dtype=np.float64)
        set_certified = np.ones(m, dtype=bool)

    if k_eff >= 2:
        adjacent = (selected_lower[:, 1:] - selected_upper[:, :-1]).min(axis=1)
    else:
        adjacent = np.full(m, np.inf, dtype=np.float64)
    order_margin = np.minimum(adjacent, set_margin)
    order_certified = order_margin > 0.0
    return {
        "predicted": predicted,
        "set_certified": set_certified,
        "order_certified": order_certified,
        "set_margin": np.asarray(set_margin, dtype=np.float64),
        "order_margin": np.asarray(order_margin, dtype=np.float64),
        "flagged": ~order_certified,
    }
