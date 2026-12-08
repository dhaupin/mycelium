"""Fixed-width packed D4 codes.

Each 4D block is centered and scaled, quantized to D4, and packed at ``bits``
bits per coordinate (two's complement). Codes have a fixed byte length, so
random access is O(1) and memory is predictable.
"""

from __future__ import annotations

import numpy as np

from ..lattice import d4


class PackedD4Codec:
    """Fit per-block center/scale, then encode/decode fixed-width D4 codes."""

    def __init__(self, dim: int, bits: int = 6):
        if dim % 4:
            raise ValueError("dim must be a multiple of 4")
        if not 2 <= bits <= 8:
            raise ValueError("bits must be between 2 and 8")
        self.dim = dim
        self.bits = bits
        self.n_blocks = dim // 4
        self.limit = (1 << (bits - 1)) - 1
        self.mask = (1 << bits) - 1
        self.offset = 1 << (bits - 1)
        self.bits_per_vector = self.n_blocks * 4 * bits
        self.nbytes = (self.bits_per_vector + 7) // 8
        self.center: np.ndarray | None = None
        self.scale: np.ndarray | None = None

    def fit(self, vectors) -> "PackedD4Codec":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        blocks = array.reshape(len(array), self.n_blocks, 4)
        self.center = blocks.mean(axis=0)
        max_abs = np.abs(blocks - self.center[None]).max(axis=(0, 2))
        self.scale = np.maximum(max_abs / self.limit, 1e-9)
        return self

    def _quantize_block(self, block: np.ndarray, index: int) -> np.ndarray:
        scaled = (block - self.center[index]) / self.scale[index]
        point = d4.nearest_d4(scaled).astype(np.int64)
        point = np.clip(point, -self.limit, self.limit)
        if int(point.sum()) % 2:
            # Clipping can break the even-sum constraint; move one coordinate
            # back inside the range to restore it.
            i = int(np.argmax(np.abs(point)))
            if point[i] > -self.limit:
                point[i] -= 1
            else:
                point[i] += 1
        return point

    def encode(self, vector) -> bytes:
        if self.center is None:
            raise RuntimeError("fit the codec before encoding")
        blocks = np.asarray(vector, dtype=float).reshape(self.n_blocks, 4)
        accumulator = 0
        shift = 0
        for index in range(self.n_blocks):
            point = self._quantize_block(blocks[index], index)
            for coordinate in point:
                accumulator |= (int(coordinate) + self.offset) << shift
                shift += self.bits
        return accumulator.to_bytes(self.nbytes, "little")

    def decode(self, code: bytes) -> np.ndarray:
        if self.center is None:
            raise RuntimeError("fit the codec before decoding")
        accumulator = int.from_bytes(code, "little")
        result = np.empty((self.n_blocks, 4), dtype=float)
        shift = 0
        for index in range(self.n_blocks):
            for coordinate in range(4):
                value = (accumulator >> shift) & self.mask
                result[index, coordinate] = value - self.offset
                shift += self.bits
            result[index] = result[index] * self.scale[index] + self.center[index]
        return result.reshape(self.dim)

    def encode_batch(self, vectors) -> list[bytes]:
        return [self.encode(vector) for vector in np.asarray(vectors, dtype=float)]

    def decode_batch(self, codes) -> np.ndarray:
        return np.asarray([self.decode(code) for code in codes])

    def reconstruction_mse(self, vectors) -> float:
        array = np.asarray(vectors, dtype=float)
        decoded = self.decode_batch(self.encode_batch(array))
        return float(np.mean(np.sum((array - decoded) ** 2, axis=1)))

    @property
    def compression_ratio(self) -> float:
        """Versus float32 at the same dimension."""
        return (self.dim * 32) / (self.nbytes * 8)


class PackedD4PQIndex:
    """D4-PQ index that stores fixed-width packed codes and searches with ADC."""

    def __init__(self, dim: int, bits: int = 6, candidates: int = 300):
        self.codec = PackedD4Codec(dim, bits)
        self.candidates = candidates
        self._vectors: list[np.ndarray] = []
        self._payloads: list = []
        self._codes: list[bytes] = []
        self._decoded: list[np.ndarray] = []
        self._decoded_matrix: np.ndarray | None = None
        self.last_candidate_count = 0
        self.last_scanned = 0

    def __len__(self) -> int:
        return len(self._vectors)

    def fit(self, vectors) -> "PackedD4PQIndex":
        self.codec.fit(vectors)
        return self

    def add(self, vectors, payloads=None) -> "PackedD4PQIndex":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.codec.dim:
            raise ValueError(f"expected an (N, {self.codec.dim}) array")
        if self.codec.center is None:
            self.codec.fit(array)
        if payloads is None:
            payloads = [None] * len(array)
        if len(payloads) != len(array):
            raise ValueError("payloads must match the number of vectors")
        for vector, payload in zip(array, payloads):
            code = self.codec.encode(vector)
            self._codes.append(code)
            self._decoded.append(self.codec.decode(code))
            self._vectors.append(np.asarray(vector, dtype=float))
            self._payloads.append(payload)
        self._decoded_matrix = None
        return self

    def _decoded_array(self) -> np.ndarray:
        if self._decoded_matrix is None:
            self._decoded_matrix = np.asarray(self._decoded)
        return self._decoded_matrix

    @property
    def packed_bytes(self) -> int:
        return len(self._codes) * self.codec.nbytes

    def search(self, query, k: int = 1, candidates: int | None = None):
        limit = self.candidates if candidates is None else candidates
        query_array = np.asarray(query, dtype=float)
        decoded = self._decoded_array()
        adc = np.sum((decoded - query_array) ** 2, axis=1)
        top = np.argsort(adc)[:limit]
        self.last_candidate_count = len(top)
        self.last_scanned = len(decoded)
        if len(top) == 0:
            return [], []
        vectors = np.asarray([self._vectors[i] for i in top])
        distances = np.sum((vectors - query_array) ** 2, axis=1)
        order = np.argsort(distances)[:k]
        return [int(top[i]) for i in order], [float(distances[i]) for i in order]

    def payload(self, index: int):
        return self._payloads[index]
