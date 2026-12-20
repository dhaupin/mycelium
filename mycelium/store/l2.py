"""Squared-L2 top-k search with the optional native scan."""

from __future__ import annotations

import numpy as np

from . import native as _native

# Above this row count the Python scan ranks rows with a BLAS dot product and
# reranks a bounded window with exact subtraction. Small matrices keep the
# direct exact path so golden distance assertions stay bit-for-bit identical.
_FAST_SCAN_MIN_ROWS = 512
_FAST_SCAN_RERANK_MARGIN = 64


def _as_lists(ids, distances):
    return (
        [int(index) for index in ids],
        [float(value) for value in distances],
    )


def _top_positions(distances, k: int):
    if k >= len(distances):
        return np.argsort(distances, kind="stable")
    threshold = np.partition(distances, k - 1)[k - 1]
    below = np.flatnonzero(distances < threshold)
    equal = np.flatnonzero(distances == threshold)
    candidates = np.concatenate([below, equal[: k - len(below)]])
    return candidates[np.lexsort((candidates, distances[candidates]))]


def _rank_fast_scores(values, query, scores, row_norms, k: int, dtype):
    """Rerank an exact window chosen by coarse dot-product scores."""
    window = min(len(values), k + _FAST_SCAN_RERANK_MARGIN)
    if window < len(values):
        positions = np.argpartition(scores, window - 1)[:window]
    else:
        positions = np.arange(len(values))
    positions = np.sort(positions)
    # Exact subtraction for the returned rows keeps distances and ordering
    # faithful to the direct scan; only the coarse window uses dot scores.
    exact = np.sum((values[positions] - query) ** 2, axis=1)
    order = _top_positions(exact, k)
    if window < len(values):
        # Bound the fp error of the dot-product score. Large magnitudes
        # and near-duplicate rows can make the coarse ranking lose the
        # true top-k; rerun the exact scan in that case.
        eps = float(np.finfo(dtype).eps)
        query64 = np.asarray(query, dtype=np.float64)
        query_norm = float(np.dot(query64, query64))
        norms64 = np.asarray(row_norms, dtype=np.float64)
        radius = np.sqrt(np.maximum(norms64, 0.0)) + np.sqrt(
            max(query_norm, 0.0)
        )
        bound = (8.0 * (values.shape[1] + 2) * eps * radius * radius).astype(
            dtype, copy=False
        )
        adjusted = scores - bound
        excluded = np.ones(len(values), dtype=bool)
        excluded[positions] = False
        threshold = exact[order[-1]]
        if np.any(~np.isfinite(adjusted[excluded])) or np.any(
            adjusted[excluded] <= threshold
        ):
            distances = np.sum((values - query) ** 2, axis=1)
            order = _top_positions(distances, k)
            return order.astype(np.int64, copy=False), distances[order]
    return positions[order].astype(np.int64, copy=False), exact[order]


def nearest_arrays(matrix, query, k: int, norms=None):
    """Return NumPy ``(ids, distances)`` for a squared-L2 scan.

    ``norms`` optionally supplies cached squared row norms (``||row||^2``) so
    the dot-product path does not recompute them for every query.
    """
    result = _native.nearest_l2(matrix, query, k)
    if result is not None:
        return np.asarray(result[0], dtype=np.int64), np.asarray(result[1], dtype=float)
    matrix = np.asarray(matrix)
    if k <= 0 or not len(matrix):
        return np.empty(0, dtype=np.int64), np.empty(0, dtype=float)
    dtype = matrix.dtype if matrix.dtype.kind == "f" else np.float64
    query = np.asarray(query, dtype=dtype)
    if (
        len(matrix) >= _FAST_SCAN_MIN_ROWS
        and k < len(matrix)
        and dtype in (np.float32, np.float64)
    ):
        values = matrix.astype(dtype, copy=False)
        if norms is None or len(np.asarray(norms)) != len(values):
            row_norms = np.einsum("ij,ij->i", values, values)
        else:
            row_norms = np.asarray(norms, dtype=dtype)
        scores = row_norms - 2.0 * (values @ query) + np.dot(query, query)
        return _rank_fast_scores(values, query, scores, row_norms, k, dtype)
    distances = np.sum((matrix - query) ** 2, axis=1)
    order = _top_positions(distances, k)
    return order.astype(np.int64, copy=False), distances[order]


def nearest_batch_arrays(matrix, queries, k: int, norms=None):
    """Return a list of NumPy ``(ids, distances)`` pairs for many queries.

    The batch path computes one matrix product for all queries in a chunk and
    then reranks each query with the same exact window and error-bound fallback
    as ``nearest_arrays``. Native and small-matrix paths keep the single-query
    loop so their behavior stays unchanged.
    """
    matrix = np.asarray(matrix)
    queries = list(queries)
    if not queries:
        return []
    if k <= 0 or not len(matrix):
        empty = (np.empty(0, dtype=np.int64), np.empty(0, dtype=float))
        return [empty] * len(queries)
    dtype = matrix.dtype if matrix.dtype.kind == "f" else np.float64
    if (
        _native.available()
        and _native.mode() != "off"
        or len(matrix) < _FAST_SCAN_MIN_ROWS
        or k >= len(matrix)
        or dtype not in (np.float32, np.float64)
    ):
        return [nearest_arrays(matrix, query, k, norms=norms) for query in queries]
    query_array = np.asarray(queries, dtype=dtype)
    if query_array.ndim == 1:
        query_array = query_array.reshape(1, -1)
    if query_array.ndim != 2:
        return [nearest_arrays(matrix, query, k, norms=norms) for query in queries]
    values = matrix.astype(dtype, copy=False)
    if norms is None or len(np.asarray(norms)) != len(values):
        row_norms = np.einsum("ij,ij->i", values, values)
    else:
        row_norms = np.asarray(norms, dtype=dtype)
    query_norms = np.einsum("ij,ij->i", query_array, query_array)
    results = []
    # Bound each score block to about 8 MiB so large batches do not spike RSS.
    step = max(1, (8 * 1024 * 1024) // max(1, len(values) * values.dtype.itemsize))
    for start in range(0, len(query_array), step):
        block = query_array[start : start + step]
        # Keep one contiguous score row per query for argpartition/rerank.
        scores = (
            row_norms[None, :]
            - 2.0 * (block @ values.T)
            + query_norms[start : start + step, None]
        )
        for offset in range(len(block)):
            results.append(
                _rank_fast_scores(
                    values, block[offset], scores[offset], row_norms, k, dtype
                )
            )
    return results


def nearest_batch_subset_arrays(matrix, ids, queries, k: int, norms=None):
    """Return NumPy positions into ``ids`` for many queries without gathering.

    The native float32 batch subset scan reads candidate rows in place from the
    full contiguous matrix. Other paths keep the previous one-copy batch scan.
    """
    matrix = np.asarray(matrix)
    ids = np.asarray(ids, dtype=np.int64)
    queries = list(queries)
    if not queries:
        return []
    if k <= 0 or not len(matrix) or not len(ids):
        empty = (np.empty(0, dtype=np.int64), np.empty(0, dtype=float))
        return [empty] * len(queries)
    result = _native.nearest_l2_subset_batch(matrix, ids, queries, k)
    if result is not None:
        return [
            (
                np.asarray(positions, dtype=np.int64),
                np.asarray(distances, dtype=float),
            )
            for positions, distances in result
        ]
    row_norms = None if norms is None else np.asarray(norms)[ids]
    return nearest_batch_arrays(matrix[ids], queries, k, norms=row_norms)


def nearest_batch(matrix, queries, k: int, norms=None):
    return [
        _as_lists(*pair)
        for pair in nearest_batch_arrays(matrix, queries, k, norms=norms)
    ]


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


def nearest(matrix, query, k: int, norms=None):
    return _as_lists(*nearest_arrays(matrix, query, k, norms=norms))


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


def nearest_subset_arrays(matrix, ids, query, k: int, norms=None):
    """Return NumPy positions into ``ids`` for the nearest rows.

    ``norms`` optionally supplies squared norms for the whole contiguous
    matrix; only the selected row norms are handed to the fast scan. Pass the
    same ``norms`` on repeated queries to avoid recomputing them in ``kv.py``.
    """
    result = _native.nearest_l2_subset(matrix, ids, query, k)
    if result is not None:
        return np.asarray(result[0], dtype=np.int64), np.asarray(result[1], dtype=float)
    matrix = np.asarray(matrix)
    ids = np.asarray(ids, dtype=np.int64)
    row_norms = None if norms is None else np.asarray(norms)[ids]
    return nearest_arrays(matrix[ids], query, k, norms=row_norms)


def nearest_subset(matrix, ids, query, k: int, norms=None):
    """Return positions into ``ids`` for the nearest rows without gathering."""
    return _as_lists(*nearest_subset_arrays(matrix, ids, query, k, norms=norms))
