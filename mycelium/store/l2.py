"""Squared-L2 top-k search with the optional native scan."""

from __future__ import annotations

import numpy as np

from . import native as _native


def nearest(matrix, query, k: int):
    result = _native.nearest_l2(matrix, query, k)
    if result is not None:
        return (
            [int(index) for index in result[0]],
            [float(value) for value in result[1]],
        )
    matrix = np.asarray(matrix)
    if k <= 0 or not len(matrix):
        return [], []
    dtype = matrix.dtype if matrix.dtype.kind == "f" else np.float64
    distances = np.sum((matrix - np.asarray(query, dtype=dtype)) ** 2, axis=1)
    if k >= len(distances):
        order = np.argsort(distances, kind="stable")
    else:
        candidates = np.argpartition(distances, k - 1)[:k]
        order = candidates[np.lexsort((candidates, distances[candidates]))]
    return (
        [int(index) for index in order],
        [float(distances[int(index)]) for index in order],
    )


def nearest_subset_i8(matrix, scales, ids, query, k: int):
    """Return positions into ``ids`` for quantized rows without dequantizing all."""
    result = _native.nearest_l2_subset_i8(matrix, scales, ids, query, k)
    if result is not None:
        return (
            [int(index) for index in result[0]],
            [float(value) for value in result[1]],
        )
    matrix = np.asarray(matrix)[np.asarray(ids, dtype=np.int64)].astype(np.float32)
    matrix *= np.asarray(scales, dtype=np.float32)[None, :]
    return nearest(matrix, query, k)


def nearest_subset(matrix, ids, query, k: int):
    """Return positions into ``ids`` for the nearest rows without gathering."""
    result = _native.nearest_l2_subset(matrix, ids, query, k)
    if result is not None:
        return (
            [int(index) for index in result[0]],
            [float(value) for value in result[1]],
        )
    matrix = np.asarray(matrix)
    ids = np.asarray(ids, dtype=np.int64)
    return nearest(matrix[ids], query, k)
