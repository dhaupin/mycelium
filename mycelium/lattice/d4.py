"""D4 lattice quantization and integer keys.

``D4 = {x in Z^4 : sum(x) is even}`` is the densest lattice packing in 4D:
kissing number 24 and Voronoi cell the 24-cell. This module gives exact
nearest-point quantization, the 24 minimal vectors, the Voronoi cell, and a
bijective integer encoding for lattice points.
"""

from __future__ import annotations

import math
from itertools import product

import numpy as np


def is_d4(x) -> bool:
    """True when ``x`` is an integer 4-vector with even coordinate sum."""
    arr = np.asarray(x, dtype=float)
    if arr.shape != (4,):
        return False
    if not np.allclose(arr, np.round(arr), atol=1e-9):
        return False
    return int(np.round(arr).sum()) % 2 == 0


def _nearest_single(v: np.ndarray) -> np.ndarray:
    x = np.round(v).astype(np.int64)
    if int(x.sum()) % 2 == 0:
        return x
    # Odd sum: flip the parity by moving the coordinate that is furthest from
    # its rounded value, away from the input (cheapest distance increase).
    deviation = np.abs(v - x)
    i = int(np.argmax(deviation))
    step = 1 if v[i] >= x[i] else -1
    x = x.copy()
    x[i] += step
    return x


def nearest_d4(v) -> np.ndarray:
    """Nearest D4 lattice point to ``v`` (exact). Accepts one vector."""
    arr = np.asarray(v, dtype=float)
    if arr.shape != (4,):
        raise ValueError("nearest_d4 expects a single 4-vector")
    return _nearest_single(arr)


def quantize_batch(vectors) -> np.ndarray:
    """Quantize an (N, 4) array of real vectors to D4."""
    arr = np.asarray(vectors, dtype=float)
    if arr.ndim != 2 or arr.shape[1] != 4:
        raise ValueError("quantize_batch expects an (N, 4) array")
    points = np.rint(arr).astype(np.int64)
    odd = (points.sum(axis=1) & 1) != 0
    if odd.any():
        rows = np.flatnonzero(odd)
        deviation = np.abs(arr[rows] - points[rows])
        columns = np.argmax(deviation, axis=1)
        steps = np.where(
            arr[rows, columns] >= points[rows, columns], 1, -1
        )
        points[rows, columns] += steps
    return points


def kissing_vectors() -> np.ndarray:
    """The 24 minimal nonzero vectors of D4 (norm sqrt(2))."""
    vectors = []
    for i in range(4):
        for j in range(i + 1, 4):
            for si in (1, -1):
                for sj in (1, -1):
                    e = np.zeros(4, dtype=np.int64)
                    e[i] = si
                    e[j] = sj
                    vectors.append(e)
    return np.array(vectors)


def neighbours(x) -> np.ndarray:
    """The 24 lattice neighbours of a D4 point (kissing configuration)."""
    point = np.asarray(x, dtype=np.int64)
    return point + kissing_vectors()


def voronoi_vertices() -> np.ndarray:
    """Vertices of the D4 Voronoi cell (a 24-cell).

    The 24 points are the permutations of (+-1, 0, 0, 0) and (+-1/2)^4.
    """
    vertices = []
    for i in range(4):
        for s in (1.0, -1.0):
            v = [0.0, 0.0, 0.0, 0.0]
            v[i] = s
            vertices.append(v)
    for signs in product((0.5, -0.5), repeat=4):
        vertices.append(list(signs))
    return np.unique(np.round(np.array(vertices), 9), axis=0)


def _zigzag(x: int) -> int:
    return 2 * x if x >= 0 else -2 * x - 1


def _unzigzag(z: int) -> int:
    return z // 2 if z % 2 == 0 else -(z + 1) // 2


def _pair(a: int, b: int) -> int:
    return (a + b) * (a + b + 1) // 2 + b


def _unpair(z: int) -> tuple[int, int]:
    w = (math.isqrt(8 * z + 1) - 1) // 2
    b = z - w * (w + 1) // 2
    return w - b, b


def encode(x) -> int:
    """Bijective integer key for an integer 4-vector (and thus any D4 point)."""
    c0, c1, c2, c3 = int(x[0]), int(x[1]), int(x[2]), int(x[3])
    z0 = 2 * c0 if c0 >= 0 else -2 * c0 - 1
    z1 = 2 * c1 if c1 >= 0 else -2 * c1 - 1
    z2 = 2 * c2 if c2 >= 0 else -2 * c2 - 1
    z3 = 2 * c3 if c3 >= 0 else -2 * c3 - 1
    total = z0 + z1
    key = total * (total + 1) // 2 + z1
    total = key + z2
    key = total * (total + 1) // 2 + z2
    total = key + z3
    return total * (total + 1) // 2 + z3


def encode_batch(points) -> np.ndarray:
    """Vectorized :func:`encode` for small integer coordinates.

    Points with an absolute coordinate above 100 use the scalar path.
    """
    array = np.asarray(points)
    if array.ndim != 2 or array.shape[1] != 4:
        raise ValueError("encode_batch expects an (N, 4) array")
    if not len(array):
        return np.empty(0, dtype=np.int64)
    if np.abs(array).max() > 100:
        return np.array([encode(row) for row in array], dtype=np.int64)
    values = array.astype(np.int64)
    zigzag = np.where(values >= 0, 2 * values, -2 * values - 1)
    key = zigzag[:, 0].copy()
    for column in range(1, 4):
        value = zigzag[:, column]
        total = key + value
        key = total * (total + 1) // 2 + value
    return key


def decode(key: int) -> np.ndarray:
    """Inverse of :func:`encode`."""
    rest = int(key)
    z = [0, 0, 0, 0]
    for index in (3, 2, 1):
        rest, z[index] = _unpair(rest)
    z[0] = rest
    return np.array([_unzigzag(value) for value in z], dtype=np.int64)


_OFFSET_CACHE: dict[float, np.ndarray] = {}


def cell_offsets(max_norm: float) -> np.ndarray:
    """D4 cell offsets with Euclidean norm <= ``max_norm``, sorted by norm.

    Used for multi-probe search: the query cell plus nearby cells. For example
    ``max_norm=1.5`` returns the origin and the 24 kissing vectors.
    """
    key = round(float(max_norm), 9)
    cached = _OFFSET_CACHE.get(key)
    if cached is not None:
        return cached
    radius = int(np.ceil(max_norm))
    offsets = []
    for index in np.ndindex(*(2 * radius + 1,) * 4):
        v = np.array(index, dtype=np.int64) - radius
        if int(v.sum()) % 2:
            continue
        if float(np.linalg.norm(v)) <= max_norm + 1e-9:
            offsets.append(v)
    offsets.sort(key=lambda v: (float(np.linalg.norm(v)), tuple(int(c) for c in v)))
    result = np.array(offsets, dtype=np.int64)
    _OFFSET_CACHE[key] = result
    return result


def quantization_mse(vectors, lattice: str = "d4") -> float:
    """Mean squared error of quantizing ``vectors`` to D4 or Z^4."""
    arr = np.asarray(vectors, dtype=float)
    if lattice == "d4":
        quantized = quantize_batch(arr)
    elif lattice == "z4":
        quantized = np.round(arr).astype(np.int64)
    else:
        raise ValueError("lattice must be 'd4' or 'z4'")
    return float(np.mean(np.sum((arr - quantized) ** 2, axis=1)))


def normalized_second_moment(vectors, lattice: str = "d4") -> float:
    """Scale-free quantization error ``G = MSE / (d * det^(2/d))``.

    D4 and Z4 have different point densities (covolume 2 versus 1), so raw MSE
    is not comparable. G normalises by the lattice determinant; lower is better.
    """
    determinant = 2.0 if lattice == "d4" else 1.0
    return quantization_mse(vectors, lattice) / (4.0 * determinant**0.5)
