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
ORTHOGONAL = "orthogonal"
PERMUTATION = "permutation"
DCT = "dct"
# Portable lane allowlist.  LaneSpec snapshots and the JavaScript codec core
# only implement identity and hadamard; the wider reviewed arena allowlist
# below stays Python-side until a transform is ported and reviewed.
SUPPORTED_TRANSFORMS = {IDENTITY, HADAMARD}
ARENA_TRANSFORMS = (IDENTITY, HADAMARD, ORTHOGONAL, PERMUTATION, DCT)
SEEDLESS_TRANSFORMS = {IDENTITY, DCT}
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


def _validate_dim(dim: int) -> int:
    if isinstance(dim, bool) or not isinstance(dim, (int, np.integer)):
        raise ValueError("transform dimension must be a positive integer")
    value = int(dim)
    if value <= 0:
        raise ValueError("transform dimension must be a positive integer")
    return value


def _validate_seed(seed: int) -> int:
    if (
        isinstance(seed, bool)
        or not isinstance(seed, (int, np.integer))
        or not 0 <= int(seed) <= 0xFFFFFFFF
    ):
        raise ValueError("transform_seed must be an unsigned 32-bit integer")
    return int(seed)


def _check_last_dim(array: np.ndarray, dim: int) -> np.ndarray:
    if array.ndim == 0 or array.shape[-1] != dim:
        raise ValueError(f"transform expects last dimension {dim}")
    return array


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


class OrthogonalTransform:
    """Deterministic dense orthonormal matrix from a seeded QR factorization.

    Arena-only: the matrix is generated from the seed at run time and stored
    nowhere in a snapshot.  The sign normalization makes it deterministic
    across platforms for the same NumPy LAPACK result.
    """

    id = ORTHOGONAL
    spec = 1

    def __init__(self, dim: int, seed: int = 0):
        self.dim = _validate_dim(dim)
        self.seed = _validate_seed(seed)
        generator = np.random.default_rng(self.seed)
        matrix, triangular = np.linalg.qr(
            generator.standard_normal((self.dim, self.dim))
        )
        signs = np.sign(np.diag(triangular))
        signs[signs == 0] = 1.0
        self.matrix = np.asarray(matrix * signs[None, :], dtype=np.float64)

    def forward(self, values):
        array = _check_last_dim(np.asarray(values, dtype=float), self.dim)
        return array @ self.matrix

    def inverse(self, values):
        array = _check_last_dim(np.asarray(values, dtype=float), self.dim)
        return array @ self.matrix.T


def permutation_order(dim: int, seed: int) -> np.ndarray:
    """Deterministic Fisher-Yates coordinate order from a 32-bit seed."""
    dim = _validate_dim(dim)
    seed = _validate_seed(seed)
    generator = _xorshift32(seed)
    order = list(range(dim))

    def randbelow(bound: int) -> int:
        limit = (1 << 32) - ((1 << 32) % bound)
        while True:
            value = next(generator)
            if value < limit:
                return value % bound

    for index in range(dim - 1, 0, -1):
        swap = randbelow(index + 1)
        order[index], order[swap] = order[swap], order[index]
    return np.asarray(order, dtype=np.int64)


class PermutationTransform:
    """Seeded coordinate permutation: orthogonal re-blocking without mixing."""

    id = PERMUTATION
    spec = 1

    def __init__(self, dim: int, seed: int = 0):
        self.dim = _validate_dim(dim)
        self.seed = _validate_seed(seed)
        self.order = permutation_order(self.dim, self.seed)
        self.inverse_order = np.argsort(self.order)

    def forward(self, values):
        array = _check_last_dim(np.asarray(values, dtype=float), self.dim)
        return array[..., self.order]

    def inverse(self, values):
        array = _check_last_dim(np.asarray(values, dtype=float), self.dim)
        return array[..., self.inverse_order]


class DCTTransform:
    """Orthonormal DCT-II over the last axis (arena-only, lazy scipy)."""

    id = DCT
    spec = 1

    def __init__(self, dim: int, seed: int = 0):
        self.dim = _validate_dim(dim)
        if _validate_seed(seed) != 0:
            raise ValueError("dct transform cannot take a nonzero transform_seed")
        self.seed = 0
        try:
            from scipy.fft import dct, idct
        except ImportError as error:  # pragma: no cover - depends on optional extra
            raise RuntimeError(
                "dct transform requires scipy; install .[experiments]"
            ) from error
        self._dct = dct
        self._idct = idct

    def forward(self, values):
        array = _check_last_dim(np.asarray(values, dtype=float), self.dim)
        return np.asarray(self._dct(array, type=2, axis=-1, norm="ortho"), dtype=float)

    def inverse(self, values):
        array = _check_last_dim(np.asarray(values, dtype=float), self.dim)
        return np.asarray(self._idct(array, type=2, axis=-1, norm="ortho"), dtype=float)


def make_transform(name: str = IDENTITY, dim: int = 0, seed: int = 0, spec: int = 1):
    """Return a portable lane transform (identity and hadamard only)."""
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


def make_arena_transform(
    name: str = IDENTITY, dim: int = 0, seed: int = 0, spec: int = 1
):
    """Return a reviewed arena transform without widening LaneSpec.

    The reviewed allowlist adds seeded orthogonal rotations, seeded coordinate
    permutations, and the orthonormal DCT-II.  All are deterministic and
    invertible; only identity and hadamard remain portable lane transforms.
    """
    name = str(name or IDENTITY).lower()
    if spec not in SUPPORTED_TRANSFORM_SPECS:
        raise ValueError(f"unsupported transform spec version: {spec}")
    if name == IDENTITY:
        if seed:
            raise ValueError("identity transform does not take a seed")
        return IdentityTransform(_validate_dim(dim), 0)
    if name == HADAMARD:
        return HadamardTransform(_validate_dim(dim), _validate_seed(seed))
    if name == ORTHOGONAL:
        return OrthogonalTransform(dim, seed)
    if name == PERMUTATION:
        return PermutationTransform(dim, seed)
    if name == DCT:
        return DCTTransform(dim, seed)
    raise ValueError(f"unsupported transform: {name}")
