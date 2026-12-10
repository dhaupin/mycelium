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
    distances = np.sum(
        (np.asarray(matrix, dtype=float) - np.asarray(query, dtype=float)) ** 2,
        axis=1,
    )
    order = np.argsort(distances)[:k]
    return (
        [int(index) for index in order],
        [float(distances[int(index)]) for index in order],
    )
