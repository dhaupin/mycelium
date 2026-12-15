"""Squared-L2 top-k search with the optional native scan."""

from __future__ import annotations

import numpy as np

from . import native as _native


def _as_lists(ids, distances):
    return (
        [int(index) for index in ids],
        [float(value) for value in distances],
    )


def _top_positions(distances, k: int):
    if k >= len(distances):
        return np.argsort(distances, kind="stable")
    candidates = np.argpartition(distances, k - 1)[:k]
    return candidates[np.lexsort((candidates, distances[candidates]))]


def nearest_arrays(matrix, query, k: int):
    """Return NumPy ``(ids, distances)`` for a squared-L2 scan."""
    result = _native.nearest_l2(matrix, query, k)
    if result is not None:
        return np.asarray(result[0], dtype=np.int64), np.asarray(result[1], dtype=float)
    matrix = np.asarray(matrix)
    if k <= 0 or not len(matrix):
        return np.empty(0, dtype=np.int64), np.empty(0, dtype=float)
    dtype = matrix.dtype if matrix.dtype.kind == "f" else np.float64
    distances = np.sum((matrix - np.asarray(query, dtype=dtype)) ** 2, axis=1)
    order = _top_positions(distances, k)
    return order.astype(np.int64, copy=False), distances[order]


def nearest_ranges_arrays(matrix, ranges, query, k: int, norms=None):
    """Scan contiguous row ranges without gathering them into one matrix.

    ``ranges`` are ``(start, end)`` slices of ``matrix``. The dot-product form
    avoids the per-query ``N x dim`` temporary that a broadcast subtraction
    creates; callers can pass cached row norms to skip recomputing them.
    """
    matrix = np.asarray(matrix)
    ranges = list(ranges)
    total = sum(end - start for start, end in ranges)
    if k <= 0 or total == 0:
        return np.empty(0, dtype=np.int64), np.empty(0, dtype=float)
    dtype = matrix.dtype if matrix.dtype.kind == "f" else np.float64
    query = np.asarray(query, dtype=dtype)
    if norms is None:
        norms = np.einsum("ij,ij->i", matrix, matrix)
    else:
        norms = np.asarray(norms, dtype=dtype)
    query_norm = np.dot(query, query)
    distances = np.concatenate(
        [
            norms[start:end] - 2.0 * (matrix[start:end] @ query) + query_norm
            for start, end in ranges
        ]
    )
    order = _top_positions(distances, k)
    return order.astype(np.int64, copy=False), distances[order]


def nearest(matrix, query, k: int):
    return _as_lists(*nearest_arrays(matrix, query, k))


def nearest_subset_i8_arrays(matrix, scales, ids, query, k: int):
    """Return NumPy positions into ``ids`` for quantized rows."""
    result = _native.nearest_l2_subset_i8(matrix, scales, ids, query, k)
    if result is not None:
        return np.asarray(result[0], dtype=np.int64), np.asarray(result[1], dtype=float)
    matrix = np.asarray(matrix)[np.asarray(ids, dtype=np.int64)].astype(np.float32)
    matrix *= np.asarray(scales, dtype=np.float32)[None, :]
    return nearest_arrays(matrix, query, k)


def nearest_subset_i8(matrix, scales, ids, query, k: int):
    """Return positions into ``ids`` for quantized rows without dequantizing all."""
    return _as_lists(*nearest_subset_i8_arrays(matrix, scales, ids, query, k))


def nearest_subset_arrays(matrix, ids, query, k: int):
    """Return NumPy positions into ``ids`` for the nearest rows."""
    result = _native.nearest_l2_subset(matrix, ids, query, k)
    if result is not None:
        return np.asarray(result[0], dtype=np.int64), np.asarray(result[1], dtype=float)
    matrix = np.asarray(matrix)
    ids = np.asarray(ids, dtype=np.int64)
    return nearest_arrays(matrix[ids], query, k)


def nearest_subset(matrix, ids, query, k: int):
    """Return positions into ``ids`` for the nearest rows without gathering."""
    return _as_lists(*nearest_subset_arrays(matrix, ids, query, k))
