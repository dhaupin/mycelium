"""Product quantization with 8D E8 blocks.

E8 is denser than D4, so at equal bit rate it should quantize with lower error.
Codes store ``2 * point`` so every coordinate is an integer.
"""

from __future__ import annotations

import numpy as np

from ..lattice import e8
from . import l2
from .ivf import D4IVFPQIndex


def code_bits(code) -> int:
    return sum(int(abs(value)).bit_length() for block in code for value in block)


class E8ProductQuantizer:
    def __init__(self, dim: int, affine: bool = True, cell_scale: float = 1.0):
        if dim % 8:
            raise ValueError("dim must be a multiple of 8")
        self.dim = dim
        self.n_blocks = dim // 8
        self.affine = affine
        self.cell_scale = cell_scale
        self.center: np.ndarray | None = None
        self.scale: np.ndarray | None = None

    def fit(self, vectors) -> "E8ProductQuantizer":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        if not self.affine:
            return self
        blocks = array.reshape(len(array), self.n_blocks, 8)
        self.center = blocks.mean(axis=0)
        self.scale = np.maximum(blocks.std(axis=(0, 2)), 1e-9)
        return self

    def _prepare(self, blocks: np.ndarray) -> np.ndarray:
        if not self.affine:
            return blocks
        if self.center is None:
            raise RuntimeError("fit the quantizer before encoding")
        return (blocks - self.center) / (self.scale[:, None] * self.cell_scale)

    def encode(self, vector) -> tuple[tuple[int, ...], ...]:
        blocks = np.asarray(vector, dtype=float).reshape(self.n_blocks, 8)
        points = e8.quantize_batch(self._prepare(blocks))
        return tuple(
            tuple(int(round(2.0 * coordinate)) for coordinate in point)
            for point in points
        )

    def encode_batch(self, vectors) -> np.ndarray:
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        blocks = array.reshape(len(array), self.n_blocks, 8)
        prepared = self._prepare(blocks)
        points = e8.quantize_batch(prepared.reshape(-1, 8))
        points = points.reshape(len(array), self.n_blocks, 8)
        values = np.rint(2.0 * points)
        if values.size and float(np.max(np.abs(values))) > np.iinfo(np.int32).max:
            return values.astype(np.int64)
        return values.astype(np.int32)

    def decode(self, code) -> np.ndarray:
        if len(code) != self.n_blocks:
            raise ValueError("code length must equal the number of blocks")
        points = np.asarray(code, dtype=float) / 2.0
        if self.affine:
            if self.center is None:
                raise RuntimeError("fit the quantizer before decoding")
            points = points * (self.scale[:, None] * self.cell_scale)
            points = points + self.center
        return points.reshape(self.dim)

    def decode_batch(self, codes, dtype=np.float32) -> np.ndarray:
        """Decode a batch of codes to vectors."""
        dtype = np.dtype(dtype)
        array = np.asarray(codes, dtype=dtype)
        if array.ndim == 2:
            array = array.reshape(len(array), self.n_blocks, 8)
        if array.ndim != 3 or array.shape[1:] != (self.n_blocks, 8):
            raise ValueError("codes must be (n, blocks, 8) or (n, blocks * 8)")
        points = array / 2.0
        if self.affine:
            if self.center is None:
                raise RuntimeError("fit the quantizer before decoding")
            scale = (self.scale * self.cell_scale).astype(dtype)
            points = (
                points * scale[None, :, None]
                + self.center.astype(dtype)[None, :, :]
            )
        return points.reshape(len(array), self.dim)

    def reconstruction_mse(self, vectors) -> float:
        array = np.asarray(vectors, dtype=float)
        errors = [
            float(np.sum((vector - self.decode(self.encode(vector))) ** 2))
            for vector in array
        ]
        return float(np.mean(errors))


class E8PQIndex:
    """Flat ADC index over E8 product codes."""

    def __init__(
        self,
        dim: int,
        candidates: int = 300,
        affine: bool = True,
        cell_scale: float = 1.0,
    ):
        self.pq = E8ProductQuantizer(dim, affine=affine, cell_scale=cell_scale)
        self.candidates = candidates
        self._kind = "e8pq"
        self._vectors: list[np.ndarray] = []
        self._payloads: list = []
        self._codes: list = []
        self._decoded: list[np.ndarray] = []
        self._decoded_matrix: np.ndarray | None = None
        self.last_candidate_count = 0
        self.last_scanned = 0

    def __len__(self) -> int:
        return len(self._vectors)

    def add(self, vectors, payloads=None) -> "E8PQIndex":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.pq.dim:
            raise ValueError(f"E8PQIndex expects an (N, {self.pq.dim}) array")
        if payloads is None:
            payloads = [None] * len(array)
        if len(payloads) != len(array):
            raise ValueError("payloads must match the number of vectors")
        if self.pq.affine and self.pq.center is None:
            self.pq.fit(array)
        codes = self.pq.encode_batch(array)
        decoded = self.pq.decode_batch(codes, dtype=float)
        self._codes.extend(
            tuple(tuple(int(value) for value in block) for block in row)
            for row in codes.tolist()
        )
        self._vectors.extend(np.asarray(vector, dtype=float) for vector in array)
        self._payloads.extend(payloads)
        self._decoded.extend(decoded)
        self._decoded_matrix = None
        return self

    def _decoded_array(self) -> np.ndarray:
        if self._decoded_matrix is None:
            self._decoded_matrix = np.asarray(self._decoded)
        return self._decoded_matrix

    def search(self, query, k: int = 1, candidates: int | None = None):
        limit = self.candidates if candidates is None else candidates
        query_array = np.asarray(query, dtype=float)
        decoded = self._decoded_array()
        top, _ = l2.nearest(decoded, query_array, limit)
        self.last_candidate_count = len(top)
        self.last_scanned = len(decoded)
        if len(top) == 0:
            return [], []
        vectors = np.asarray([self._vectors[i] for i in top])
        positions, distances = l2.nearest(vectors, query_array, k)
        return [int(top[i]) for i in positions], distances

    def payload(self, index: int):
        return self._payloads[index]

    def state_dict(self) -> dict | None:
        if not self._vectors:
            return None
        state = {
            "type": self._kind,
            "candidates": self.candidates,
            "affine": self.pq.affine,
            "cell_scale": self.pq.cell_scale,
            "codes": np.asarray(self._codes, dtype=np.int64),
        }
        if self.pq.center is not None:
            state["center"] = self.pq.center
            state["scale"] = self.pq.scale
        return state

    def load_state(self, meta, arrays, vectors, payloads) -> "E8PQIndex":
        self.candidates = meta["candidates"]
        self.pq.affine = meta["affine"]
        self.pq.cell_scale = meta["cell_scale"]
        if self.pq.affine:
            self.pq.center = np.asarray(arrays["center"], dtype=float)
            self.pq.scale = np.asarray(arrays["scale"], dtype=float)
        codes = np.asarray(arrays["codes"])
        self._codes = [
            tuple(tuple(int(value) for value in block) for block in row)
            for row in codes
        ]
        self._vectors = [np.asarray(vector, dtype=float) for vector in vectors]
        self._payloads = list(payloads)
        self._decoded = list(self.pq.decode_batch(codes, dtype=float))
        self._decoded_matrix = None
        return self


class E8IVFPQIndex(D4IVFPQIndex):
    """E8-PQ with a k-means inverted-file coarse quantizer."""

    code_dtype = np.int32

    def __init__(self, dim: int, cell_scale: float = 1.0, affine: bool = True, **kwargs):
        quantizer = E8ProductQuantizer(dim, affine=affine, cell_scale=cell_scale)
        super().__init__(dim, quantizer=quantizer, affine=affine, **kwargs)
        self._kind = "e8ivf"

    def fit(self, vectors) -> "E8IVFPQIndex":
        super().fit(vectors)
        array = np.asarray(vectors, dtype=float)
        sample = self._sample(array)
        if len(sample):
            labels = self._assign(sample)
            codes = self.pq.encode_batch(sample - self.centroids[labels])
            max_abs = (
                int(np.max(np.abs(codes.astype(np.int64)))) if codes.size else 0
            )
            self.code_dtype = self._smallest_int_dtype(max_abs)
        return self
