"""Orthogonal preprocessing transforms for lane experiments.

Transforms are applied before a lattice codec fits or encodes. They are a lane
property, not a new codec: the codec still sees the same dimensions and emits
the same fixed-width code. The current experiment transform is a seeded
Hadamard rotation, which spreads outlier dimensions across blocks without
storing a matrix. Dimensions that are not a power of two use block-diagonal
FWHT with the largest power-of-two divisor as the block width. The seed is
manifest metadata; the matrix is generated.

The xorshift32 sign generator is deliberately tiny and specified here so the
Python and JavaScript implementations can produce identical signs.
"""

from __future__ import annotations

import math

import numpy as np

IDENTITY = "identity"
HADAMARD = "hadamard"
SUPPORTED_TRANSFORMS = {IDENTITY, HADAMARD}
SUPPORTED_TRANSFORM_SPECS = {1}


def _xorshift32(seed: int):
    state = int(seed) & 0xFFFFFFFF
    if state == 0:
        state = 0x9E3779B9
    while True:
        state ^= (state << 13) & 0xFFFFFFFF
        state ^= state >> 17
        state ^= (state << 5) & 0xFFFFFFFF
        state &= 0xFFFFFFFF
        yield state


def hadamard_block_size(dim: int) -> int:
    """Largest power-of-two divisor of dim; the FWHT block width."""
    if dim <= 0:
        raise ValueError("hadamard transform requires a positive dimension")
    return dim & -dim


def hadamard_signs(dim: int, seed: int) -> np.ndarray:
    """Return the deterministic +/-1 sign vector for a seeded Hadamard lane."""
    if dim <= 0:
        raise ValueError("hadamard transform requires a positive dimension")
    generator = _xorshift32(seed)
    return np.array(
        [-1.0 if next(generator) & 1 else 1.0 for _ in range(dim)],
        dtype=float,
    )


def fwht(values) -> np.ndarray:
    """Normalized fast Walsh-Hadamard transform over the last axis."""
    array = np.asarray(values, dtype=float)
    n = array.shape[-1]
    if n <= 0 or n & (n - 1):
        raise ValueError("hadamard transform requires a power-of-two dimension")
    result = np.array(array, dtype=float, copy=True)
    step = 1
    while step < n:
        # Do every independent butterfly in one vectorized NumPy operation.
        view = result.reshape(result.shape[:-1] + (n // (2 * step), 2, step))
        left = view[..., 0, :].copy()
        np.add(left, view[..., 1, :], out=view[..., 0, :])
        np.subtract(left, view[..., 1, :], out=view[..., 1, :])
        step *= 2
    return result / math.sqrt(n)


def block_fwht(values) -> np.ndarray:
    """Normalized FWHT independently over contiguous power-of-two blocks."""
    array = np.asarray(values, dtype=float)
    dim = array.shape[-1]
    block = hadamard_block_size(dim)
    if block < 2:
        raise ValueError("hadamard transform requires an even dimension")
    blocks = array.reshape(array.shape[:-1] + (dim // block, block))
    transformed = fwht(blocks)
    return transformed.reshape(array.shape)


class IdentityTransform:
    """No-op transform with the same call surface as HadamardTransform."""

    id = IDENTITY
    spec = 1

    def __init__(self, dim: int, seed: int = 0):
        self.dim = int(dim)
        self.seed = int(seed)

    def forward(self, values):
        return np.asarray(values, dtype=float)

    def inverse(self, values):
        return np.asarray(values, dtype=float)


class HadamardTransform:
    """Seeded Hadamard rotation: forward = H @ D, inverse = D @ H."""

    id = HADAMARD
    spec = 1

    def __init__(self, dim: int, seed: int = 0):
        self.dim = int(dim)
        self.seed = int(seed)
        if self.seed < 0 or self.seed > 0xFFFFFFFF:
            raise ValueError("transform_seed must be an unsigned 32-bit integer")
        self.block = hadamard_block_size(self.dim)
        if self.block < 2:
            raise ValueError("hadamard transform requires an even dimension")
        self.signs = hadamard_signs(self.dim, self.seed)

    def forward(self, values):
        array = np.asarray(values, dtype=float)
        if array.shape[-1] != self.dim:
            raise ValueError(f"transform expects last dimension {self.dim}")
        return block_fwht(array * self.signs)

    def inverse(self, values):
        array = np.asarray(values, dtype=float)
        if array.shape[-1] != self.dim:
            raise ValueError(f"transform expects last dimension {self.dim}")
        return block_fwht(array) * self.signs


def make_transform(name: str = IDENTITY, dim: int = 0, seed: int = 0, spec: int = 1):
    name = str(name or IDENTITY).lower()
    if spec not in SUPPORTED_TRANSFORM_SPECS:
        raise ValueError(f"unsupported transform spec version: {spec}")
    if name == IDENTITY:
        if seed:
            raise ValueError("identity transform does not take a seed")
        return IdentityTransform(dim, 0)
    if name == HADAMARD:
        return HadamardTransform(dim, seed)
    raise ValueError(f"unsupported transform: {name}")
