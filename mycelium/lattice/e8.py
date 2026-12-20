"""E8 lattice quantization.

``E8 = D8 union (D8 + (1/2, ..., 1/2))`` is the densest lattice in 8D. Nearest
point decoding reduces to the D8 decoder on the point and on the half-coset;
the closer of the two is the E8 nearest point.
"""

from __future__ import annotations

import numpy as np

from .d4 import _pair, _unpair, _unzigzag, _zigzag


def _nearest_d8_batch(points: np.ndarray) -> np.ndarray:
    rounded = np.rint(points)
    deviation = points - rounded
    index = np.argmax(np.abs(deviation), axis=1)
    rows = np.arange(len(points))
    picked = deviation[rows, index]
    step = np.where(picked >= 0, 1.0, -1.0)
    # Rounded coordinates are integral; int64 parity is faster than float mod.
    odd = (rounded.sum(axis=1).astype(np.int64) & 1) != 0
    # Add 0.0 on even rows and +/-1.0 on odd rows in one fancy-index write.
    rounded[rows, index] += step * odd
    return rounded


def quantize_batch(vectors) -> np.ndarray:
    """Quantize an (N, 8) array to the nearest E8 points."""
    arr = np.asarray(vectors, dtype=float)
    if arr.ndim != 2 or arr.shape[1] != 8:
        raise ValueError("quantize_batch expects an (N, 8) array")
    integer = _nearest_d8_batch(arr)
    half = _nearest_d8_batch(arr - 0.5) + 0.5
    d_integer = np.sum((arr - integer) ** 2, axis=1)
    d_half = np.sum((arr - half) ** 2, axis=1)
    return np.where((d_integer <= d_half)[:, None], integer, half)


def nearest_e8(point) -> np.ndarray:
    """Nearest E8 point to a single 8-vector."""
    arr = np.asarray(point, dtype=float)
    if arr.shape != (8,):
        raise ValueError("nearest_e8 expects a single 8-vector")
    return quantize_batch(arr[None, :])[0]


def encode(point) -> int:
    """Bijective integer key for an E8 point (coordinates doubled)."""
    coordinates = [_zigzag(int(round(2.0 * value))) for value in point]
    key = coordinates[0]
    for value in coordinates[1:]:
        key = _pair(key, value)
    return key


def decode(key: int) -> np.ndarray:
    """Inverse of :func:`encode`."""
    rest = int(key)
    coordinates = [0] * 8
    for index in range(7, 0, -1):
        rest, coordinates[index] = _unpair(rest)
    coordinates[0] = rest
    return np.array([_unzigzag(value) / 2.0 for value in coordinates])


def quantization_mse(vectors) -> float:
    arr = np.asarray(vectors, dtype=float)
    quantized = quantize_batch(arr)
    return float(np.mean(np.sum((arr - quantized) ** 2, axis=1)))


def normalized_second_moment(vectors) -> float:
    """Scale-free error ``G = MSE / (d * det^(2/d))``; E8 has d=8, det=1."""
    return quantization_mse(vectors) / 8.0
