"""Squared-L2 top-k search with the optional native scan."""

from __future__ import annotations

import numpy as np

from . import native as _native


def _as_lists(ids, distances):
    return (
        [int(index) for index in ids],
        [float(value) for value in distances],
    )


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
    if k >= len(distances):
        order = np.argsort(distances, kind="stable")
    else:
        candidates = np.argpartition(distances, k - 1)[:k]
        order = candidates[np.lexsort((candidates, distances[candidates]))]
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
