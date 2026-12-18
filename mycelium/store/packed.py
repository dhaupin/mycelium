"""Fixed-width packed D4 and E8 codes.

Each 4D or 8D block is centered and scaled, quantized to its lattice, and
packed at ``bits`` per coordinate (two's complement). Codes have a fixed byte
length, so random access is O(1) and memory is predictable.
"""

from __future__ import annotations

import numpy as np

from ..lattice import d4, e8
from . import l2
from . import native as _native

_BATCH_CHUNK = 8192


def _iter_chunks(array: np.ndarray, size: int | None = None):
    size = _BATCH_CHUNK if size is None else size
    for start in range(0, len(array), size):
        yield array[start : start + size]


def _bits_of(values: np.ndarray, width: int) -> np.ndarray:
    bits = np.empty(values.shape + (width,), dtype=np.uint8)
    for shift in range(width):
        bits[..., shift] = (values >> shift) & 1
    return bits


def _pack_bits(bits: np.ndarray) -> np.ndarray:
    flat = bits.reshape(bits.shape[0], -1)
    return np.packbits(flat, axis=1, bitorder="little")


def _values_from_bits(bits: np.ndarray, width: int) -> np.ndarray:
    dtype = np.uint16 if width <= 16 else np.int64
    values = np.zeros(bits.shape[:-1], dtype=dtype)
    for shift in range(width):
        values |= bits[..., shift].astype(dtype) << shift
    return values.astype(np.int64)


def _codes_array(codes, nbytes: int) -> np.ndarray:
    if any(len(code) != nbytes for code in codes):
        raise ValueError(f"packed codes must be {nbytes} bytes")
    if not codes:
        return np.empty((0, nbytes), dtype=np.uint8)
    return np.frombuffer(b"".join(bytes(code) for code in codes), dtype=np.uint8).reshape(
        len(codes), nbytes
    )


def _validated_codes(codes, nbytes: int) -> list[bytes]:
    normalized = [bytes(code) for code in codes]
    if any(len(code) != nbytes for code in normalized):
        raise ValueError(f"packed codes must be {nbytes} bytes")
    return normalized


def _unpack_bits(data: np.ndarray, nbits: int) -> np.ndarray:
    return np.unpackbits(data, axis=1, bitorder="little")[:, :nbits]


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
        self.codec_id = "packed-d4"
        self._native_codec = None
        self._native_checked = False

    def describe(self) -> dict:
        if self.center is None or self.scale is None:
            raise RuntimeError("fit the codec before describing it")
        return {
            "codec": self.codec_id,
            "bits": self.bits,
            "n_blocks": self.n_blocks,
            "offset": self.offset,
            "mask": self.mask,
            "code_nbytes": self.nbytes,
            "center": np.asarray(self.center, dtype=float).reshape(-1).tolist(),
            "scale": np.asarray(self.scale, dtype=float).reshape(-1).tolist(),
        }

    def fit_arrays(self) -> tuple[np.ndarray, np.ndarray]:
        if self.center is None or self.scale is None:
            raise RuntimeError("fit the codec before reading its fit data")
        return np.asarray(self.center, dtype=float).reshape(-1), np.asarray(
            self.scale, dtype=float
        ).reshape(-1)

    def load_fit(self, meta: dict) -> "PackedD4Codec":
        center = np.asarray(meta["center"], dtype=float)
        scale = np.asarray(meta["scale"], dtype=float)
        if center.size != self.n_blocks * 4 or scale.size != self.n_blocks:
            raise ValueError(
                f"packed-d4 fit arrays must hold {self.n_blocks * 4} centers "
                f"and {self.n_blocks} scales"
            )
        self.center = center.reshape(self.n_blocks, 4)
        self.scale = scale.reshape(self.n_blocks)
        self._native_codec = None
        self._native_checked = False
        return self

    def fit(self, vectors) -> "PackedD4Codec":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        blocks = array.reshape(len(array), self.n_blocks, 4)
        self.center = blocks.mean(axis=0)
        max_abs = np.abs(blocks - self.center[None]).max(axis=(0, 2))
        self.scale = np.maximum(max_abs / self.limit, 1e-9)
        self._native_codec = None
        self._native_checked = False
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

    def _native(self):
        if not self._native_checked:
            self._native_codec = _native.for_codec(self)
            self._native_checked = True
        return self._native_codec

    def encode(self, vector) -> bytes:
        if self.center is None:
            raise RuntimeError("fit the codec before encoding")
        array = np.asarray(vector, dtype=float)
        native = self._native()
        if native is not None and not _native.is_shadow():
            return bytes(native.encode(np.ascontiguousarray(array.reshape(-1))))
        blocks = array.reshape(self.n_blocks, 4)
        accumulator = 0
        shift = 0
        for index in range(self.n_blocks):
            point = self._quantize_block(blocks[index], index)
            for coordinate in point:
                accumulator |= (int(coordinate) + self.offset) << shift
                shift += self.bits
        result = accumulator.to_bytes(self.nbytes, "little")
        if native is not None:
            _native.check(
                "encode",
                result,
                native.encode(np.ascontiguousarray(array.reshape(-1))),
                self.codec_id,
            )
        return result

    def decode(self, code: bytes) -> np.ndarray:
        if self.center is None:
            raise RuntimeError("fit the codec before decoding")
        native = self._native()
        if native is not None and not _native.is_shadow():
            return np.asarray(native.decode(code), dtype=float)
        accumulator = int.from_bytes(code, "little")
        result = np.empty((self.n_blocks, 4), dtype=float)
        shift = 0
        for index in range(self.n_blocks):
            for coordinate in range(4):
                value = (accumulator >> shift) & self.mask
                result[index, coordinate] = value - self.offset
                shift += self.bits
            result[index] = result[index] * self.scale[index] + self.center[index]
        result = result.reshape(self.dim)
        if native is not None:
            _native.check("decode", result, native.decode(code), self.codec_id)
        return result

    def _encode_chunk(self, array: np.ndarray) -> list[bytes]:
        blocks = (array.reshape(len(array), self.n_blocks, 4) - self.center[None]) / (
            self.scale[None, :, None]
        )
        points = d4.quantize_batch(blocks.reshape(-1, 4)).astype(np.int64)
        points = np.clip(points, -self.limit, self.limit)
        odd = points.sum(axis=1) % 2 != 0
        if odd.any():
            rows = np.nonzero(odd)[0]
            index = np.argmax(np.abs(points[rows]), axis=1)
            values = points[rows, index]
            points[rows, index] += np.where(values > -self.limit, -1, 1)
        packed = _pack_bits(
            _bits_of((points + self.offset).reshape(len(array), self.dim), self.bits)
        )
        return [row.tobytes() for row in packed]

    def _decode_chunk(self, codes) -> np.ndarray:
        data = _codes_array(codes, self.nbytes)
        bits = _unpack_bits(data, self.bits_per_vector)
        values = _values_from_bits(
            bits.reshape(len(codes), self.n_blocks, 4, self.bits), self.bits
        )
        result = (values - self.offset) * self.scale[None, :, None] + self.center[None]
        return result.reshape(len(codes), self.dim)

    def encode_batch(self, vectors) -> list[bytes]:
        array = np.asarray(vectors, dtype=float)
        if array.size == 0:
            return []
        native = self._native()
        if native is not None and not _native.is_shadow():
            return [bytes(code) for code in native.encode_batch(np.ascontiguousarray(array))]
        if native is not None:
            return [self.encode(vector) for vector in array]
        return [
            code
            for chunk in _iter_chunks(array)
            for code in self._encode_chunk(chunk)
        ]

    def decode_batch(self, codes) -> np.ndarray:
        codes = _validated_codes(codes, self.nbytes)
        if len(codes) == 0:
            return np.empty((0, self.dim), dtype=float)
        native = self._native()
        if native is not None and not _native.is_shadow():
            return np.asarray(native.decode_batch(codes), dtype=float)
        if native is not None:
            return np.asarray([self.decode(code) for code in codes])
        return np.concatenate([self._decode_chunk(chunk) for chunk in _iter_chunks(codes)])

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
        codes = self.codec.encode_batch(array)
        decoded = self.codec.decode_batch(codes)
        self._codes.extend(codes)
        self._decoded.extend(decoded)
        self._vectors.extend(np.asarray(vector, dtype=float) for vector in array)
        self._payloads.extend(payloads)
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


class PackedE8Codec:
    """Fixed-width packed E8 codes at ``bits`` bits per unit coordinate.

    E8 points have integer or half-integer coordinates, all of the same parity.
    The codec stores the floor of each coordinate plus one shared parity bit,
    which is exactly the D8-plus-parity form of E8. At 6 bits this costs
    49 bytes per 64D vector, about 2% more than D4's 48 bytes.
    """

    def __init__(self, dim: int, bits: int = 6):
        if dim % 8:
            raise ValueError("dim must be a multiple of 8")
        if not 2 <= bits <= 8:
            raise ValueError("bits must be between 2 and 8")
        self.dim = dim
        self.bits = bits
        self.n_blocks = dim // 8
        self.limit = (1 << (bits - 1)) - 1
        self.mask = (1 << bits) - 1
        self.offset = 1 << (bits - 1)
        self.bits_per_block = 8 * bits + 1
        self.bits_per_vector = self.n_blocks * self.bits_per_block
        self.nbytes = (self.bits_per_vector + 7) // 8
        self.center: np.ndarray | None = None
        self.scale: np.ndarray | None = None
        self.codec_id = "packed-e8"
        self._native_codec = None
        self._native_checked = False

    def describe(self) -> dict:
        if self.center is None or self.scale is None:
            raise RuntimeError("fit the codec before describing it")
        return {
            "codec": self.codec_id,
            "bits": self.bits,
            "n_blocks": self.n_blocks,
            "offset": self.offset,
            "mask": self.mask,
            "code_nbytes": self.nbytes,
            "center": np.asarray(self.center, dtype=float).reshape(-1).tolist(),
            "scale": np.asarray(self.scale, dtype=float).reshape(-1).tolist(),
        }

    def fit_arrays(self) -> tuple[np.ndarray, np.ndarray]:
        if self.center is None or self.scale is None:
            raise RuntimeError("fit the codec before reading its fit data")
        return np.asarray(self.center, dtype=float).reshape(-1), np.asarray(
            self.scale, dtype=float
        ).reshape(-1)

    def load_fit(self, meta: dict) -> "PackedE8Codec":
        center = np.asarray(meta["center"], dtype=float)
        scale = np.asarray(meta["scale"], dtype=float)
        if center.size != self.n_blocks * 8 or scale.size != self.n_blocks:
            raise ValueError(
                f"packed-e8 fit arrays must hold {self.n_blocks * 8} centers "
                f"and {self.n_blocks} scales"
            )
        self.center = center.reshape(self.n_blocks, 8)
        self.scale = scale.reshape(self.n_blocks)
        self._native_codec = None
        self._native_checked = False
        return self

    def fit(self, vectors) -> "PackedE8Codec":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        blocks = array.reshape(len(array), self.n_blocks, 8)
        self.center = blocks.mean(axis=0)
        max_abs = np.abs(blocks - self.center[None]).max(axis=(0, 2))
        self.scale = np.maximum(max_abs / self.limit, 1e-9)
        self._native_codec = None
        self._native_checked = False
        return self

    def _native(self):
        if not self._native_checked:
            self._native_codec = _native.for_codec(self)
            self._native_checked = True
        return self._native_codec

    def _quantize_block(self, block: np.ndarray, index: int):
        scaled = (block - self.center[index]) / self.scale[index]
        point = e8.nearest_e8(scaled)
        parity = 1 if np.any(np.abs(point - np.round(point)) > 1e-9) else 0
        units = np.floor(point).astype(np.int64)
        units = np.clip(units, -self.limit, self.limit)
        if int(units.sum()) % 2:
            # Stable order makes the parity repair deterministic when two
            # coordinates share the largest magnitude; the native codec walks
            # coordinates in index order.
            for coordinate in np.argsort(-np.abs(units), kind="stable"):
                if units[coordinate] < self.limit:
                    units[coordinate] += 1
                    break
                if units[coordinate] > -self.limit:
                    units[coordinate] -= 1
                    break
        return units, parity

    def encode(self, vector) -> bytes:
        if self.center is None:
            raise RuntimeError("fit the codec before encoding")
        array = np.asarray(vector, dtype=float)
        native = self._native()
        if native is not None and not _native.is_shadow():
            return bytes(native.encode(np.ascontiguousarray(array.reshape(-1))))
        blocks = array.reshape(self.n_blocks, 8)
        accumulator = 0
        shift = 0
        for index in range(self.n_blocks):
            units, parity = self._quantize_block(blocks[index], index)
            for coordinate in units:
                accumulator |= (int(coordinate) + self.offset) << shift
                shift += self.bits
            accumulator |= parity << shift
            shift += 1
        result = accumulator.to_bytes(self.nbytes, "little")
        if native is not None:
            _native.check(
                "encode",
                result,
                native.encode(np.ascontiguousarray(array.reshape(-1))),
                self.codec_id,
            )
        return result

    def decode(self, code: bytes) -> np.ndarray:
        if self.center is None:
            raise RuntimeError("fit the codec before decoding")
        native = self._native()
        if native is not None and not _native.is_shadow():
            return np.asarray(native.decode(code), dtype=float)
        accumulator = int.from_bytes(code, "little")
        result = np.empty((self.n_blocks, 8), dtype=float)
        shift = 0
        for index in range(self.n_blocks):
            units = np.empty(8, dtype=float)
            for coordinate in range(8):
                value = (accumulator >> shift) & self.mask
                units[coordinate] = value - self.offset
                shift += self.bits
            parity = (accumulator >> shift) & 1
            shift += 1
            result[index] = (
                (units + parity / 2.0) * self.scale[index] + self.center[index]
            )
        result = result.reshape(self.dim)
        if native is not None:
            _native.check("decode", result, native.decode(code), self.codec_id)
        return result

    def _encode_chunk(self, array: np.ndarray) -> list[bytes]:
        blocks = (array.reshape(len(array), self.n_blocks, 8) - self.center[None]) / (
            self.scale[None, :, None]
        )
        points = e8.quantize_batch(blocks.reshape(-1, 8))
        parity = np.any(np.abs(points - np.rint(points)) > 1e-9, axis=1).astype(
            np.int64
        )
        units = np.clip(
            np.floor(points).astype(np.int64), -self.limit, self.limit
        )
        odd = units.sum(axis=1) % 2 != 0
        if odd.any():
            rows = np.nonzero(odd)[0]
            index = np.argmax(np.abs(units[rows]), axis=1)
            values = units[rows, index]
            units[rows, index] += np.where(values < self.limit, 1, -1)
        coordinate_bits = _bits_of(units + self.offset, self.bits).reshape(
            len(array), self.n_blocks, 8, self.bits
        )
        parity_bits = parity.reshape(len(array), self.n_blocks, 1, 1)
        block_bits = np.concatenate(
            [
                coordinate_bits.reshape(
                    len(array), self.n_blocks, 8 * self.bits
                ),
                parity_bits.reshape(len(array), self.n_blocks, 1),
            ],
            axis=2,
        )
        packed = _pack_bits(block_bits)
        return [row.tobytes() for row in packed]

    def _decode_chunk(self, codes) -> np.ndarray:
        data = _codes_array(codes, self.nbytes)
        bits = _unpack_bits(data, self.bits_per_vector)
        blocks = bits.reshape(len(codes), self.n_blocks, self.bits_per_block)
        coordinate_bits = blocks[:, :, : 8 * self.bits].reshape(
            len(codes), self.n_blocks, 8, self.bits
        )
        units = _values_from_bits(coordinate_bits, self.bits) - self.offset
        parity = blocks[:, :, -1].astype(float)
        result = (
            (units + parity[:, :, None] / 2.0) * self.scale[None, :, None]
            + self.center[None]
        )
        return result.reshape(len(codes), self.dim)

    def encode_batch(self, vectors) -> list[bytes]:
        array = np.asarray(vectors, dtype=float)
        if array.size == 0:
            return []
        native = self._native()
        if native is not None and not _native.is_shadow():
            return [
                bytes(code)
                for code in native.encode_batch(np.ascontiguousarray(array))
            ]
        if native is not None:
            return [self.encode(vector) for vector in array]
        return [
            code
            for chunk in _iter_chunks(array)
            for code in self._encode_chunk(chunk)
        ]

    def decode_batch(self, codes) -> np.ndarray:
        codes = _validated_codes(codes, self.nbytes)
        if len(codes) == 0:
            return np.empty((0, self.dim), dtype=float)
        native = self._native()
        if native is not None and not _native.is_shadow():
            return np.asarray(native.decode_batch(codes))
        if native is not None:
            return np.asarray([self.decode(code) for code in codes])
        return np.concatenate([self._decode_chunk(chunk) for chunk in _iter_chunks(codes)])

    def reconstruction_mse(self, vectors) -> float:
        array = np.asarray(vectors, dtype=float)
        decoded = self.decode_batch(self.encode_batch(array))
        return float(np.mean(np.sum((array - decoded) ** 2, axis=1)))

    @property
    def compression_ratio(self) -> float:
        return (self.dim * 32) / (self.nbytes * 8)


class PackedE8PQIndex:
    """E8-PQ index that stores fixed-width packed codes and searches with ADC."""

    def __init__(self, dim: int, bits: int = 6, candidates: int = 300):
        self.codec = PackedE8Codec(dim, bits)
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

    def fit(self, vectors) -> "PackedE8PQIndex":
        self.codec.fit(vectors)
        return self

    def add(self, vectors, payloads=None) -> "PackedE8PQIndex":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.codec.dim:
            raise ValueError(f"expected an (N, {self.codec.dim}) array")
        if self.codec.center is None:
            self.codec.fit(array)
        if payloads is None:
            payloads = [None] * len(array)
        if len(payloads) != len(array):
            raise ValueError("payloads must match the number of vectors")
        codes = self.codec.encode_batch(array)
        decoded = self.codec.decode_batch(codes)
        self._codes.extend(codes)
        self._decoded.extend(decoded)
        self._vectors.extend(np.asarray(vector, dtype=float) for vector in array)
        self._payloads.extend(payloads)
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


class PackedResidualE8Codec:
    """E8 base code plus a packed residual refinement.

    The base code is a ``PackedE8Codec``; the residual is quantized to
    ``residual_bits`` signed bits per coordinate with a per-vector scale. At
    6 + 5 bits a 64D vector takes 93 bytes (0.953 MB snapshot for 10k) and
    code-only rerank recall is 99.0% on clustered 64D.
    """

    def __init__(self, dim: int, base_bits: int = 6, residual_bits: int = 5):
        if dim % 8:
            raise ValueError("dim must be a multiple of 8")
        if not 2 <= base_bits <= 8:
            raise ValueError("base_bits must be between 2 and 8")
        if not 2 <= residual_bits <= 8:
            raise ValueError("residual_bits must be between 2 and 8")
        self.dim = dim
        self.base_bits = base_bits
        self.residual_bits = residual_bits
        self.base = PackedE8Codec(dim, base_bits)
        self.residual_limit = (1 << (residual_bits - 1)) - 1
        self.residual_offset = 1 << (residual_bits - 1)
        self.residual_mask = (1 << residual_bits) - 1
        self.residual_nbytes = (dim * residual_bits + 7) // 8
        self.nbytes = self.base.nbytes + self.residual_nbytes + 4
        self.scale: float | None = None
        self.codec_id = "packed-residual-e8"
        self._native_codec = None
        self._native_checked = False

    def describe(self) -> dict:
        if self.base.center is None or self.base.scale is None:
            raise RuntimeError("fit the codec before describing it")
        return {
            "codec": self.codec_id,
            "base_bits": self.base_bits,
            "residual_bits": self.residual_bits,
            "base_nbytes": self.base.nbytes,
            "residual_nbytes": self.residual_nbytes,
            "code_nbytes": self.nbytes,
            "base_offset": 1 << (self.base_bits - 1),
            "residual_offset": self.residual_offset,
            "base_mask": (1 << self.base_bits) - 1,
            "residual_mask": self.residual_mask,
            "base_center": np.asarray(self.base.center, dtype=float).reshape(-1).tolist(),
            "base_scale": np.asarray(self.base.scale, dtype=float).reshape(-1).tolist(),
        }

    def fit_arrays(self) -> tuple[np.ndarray, np.ndarray]:
        return self.base.fit_arrays()

    def load_fit(self, meta: dict) -> "PackedResidualE8Codec":
        center = np.asarray(
            meta["base_center"] if "base_center" in meta else meta["center"],
            dtype=float,
        )
        scale = np.asarray(
            meta["base_scale"] if "base_scale" in meta else meta["scale"],
            dtype=float,
        )
        self.base.load_fit({"center": center, "scale": scale})
        self.scale = None
        self._native_codec = None
        self._native_checked = False
        return self

    def fit(self, vectors) -> "PackedResidualE8Codec":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        self.base.fit(array)
        self.scale = None
        self._native_codec = None
        self._native_checked = False
        return self

    def _pack_residual(self, residual: np.ndarray, scale: float) -> bytes:
        quantized = np.clip(
            np.rint(residual / scale),
            -self.residual_limit - 1,
            self.residual_limit,
        ).astype(np.int64)
        accumulator = 0
        shift = 0
        for value in quantized:
            accumulator |= (int(value) + self.residual_offset) << shift
            shift += self.residual_bits
        return accumulator.to_bytes(self.residual_nbytes, "little")

    def _native(self):
        if not self._native_checked:
            self._native_codec = _native.for_codec(self)
            self._native_checked = True
        return self._native_codec

    def encode(self, vector) -> bytes:
        array = np.asarray(vector, dtype=float)
        native = self._native()
        if native is not None and not _native.is_shadow():
            return bytes(native.encode(np.ascontiguousarray(array.reshape(-1))))
        base_code = self.base.encode(vector)
        base = self.base.decode(base_code)
        residual = array - base
        scale = max(float(np.abs(residual).max()) / self.residual_limit, 1e-12)
        result = base_code + self._pack_residual(residual, scale) + np.float32(scale).tobytes()
        if native is not None:
            _native.check(
                "encode",
                result,
                native.encode(np.ascontiguousarray(array.reshape(-1))),
                self.codec_id,
            )
        return result

    def decode(self, code: bytes) -> np.ndarray:
        native = self._native()
        if native is not None and not _native.is_shadow():
            return np.asarray(native.decode(code), dtype=float)
        base = self.base.decode(code[: self.base.nbytes])
        residual_bytes = code[self.base.nbytes : self.base.nbytes + self.residual_nbytes]
        scale = float(
            np.frombuffer(code[self.base.nbytes + self.residual_nbytes :], dtype=np.float32)[0]
        )
        accumulator = int.from_bytes(residual_bytes, "little")
        residual = np.empty(self.dim, dtype=float)
        shift = 0
        for index in range(self.dim):
            value = (accumulator >> shift) & self.residual_mask
            residual[index] = value - self.residual_offset
            shift += self.residual_bits
        result = base + residual * scale
        if native is not None:
            _native.check("decode", result, native.decode(code), self.codec_id)
        return result

    def _encode_chunk(self, array: np.ndarray) -> list[bytes]:
        base_codes = self.base.encode_batch(array)
        base = self.base.decode_batch(base_codes)
        residual = array - base
        scale = np.maximum(
            np.abs(residual).max(axis=1) / self.residual_limit, 1e-12
        )
        quantized = np.clip(
            np.rint(residual / scale[:, None]),
            -self.residual_limit - 1,
            self.residual_limit,
        ).astype(np.int64)
        packed = _pack_bits(
            _bits_of(quantized + self.residual_offset, self.residual_bits)
        )
        scale_bytes = np.asarray(scale, dtype=np.float32).tobytes()
        return [
            base_codes[index]
            + packed[index].tobytes()
            + scale_bytes[index * 4 : (index + 1) * 4]
            for index in range(len(array))
        ]

    def _decode_chunk(self, codes) -> np.ndarray:
        data = _codes_array(codes, self.nbytes)
        base_codes = [
            data[index, : self.base.nbytes].tobytes() for index in range(len(codes))
        ]
        base = self.base.decode_batch(base_codes)
        residual_bytes = data[
            :, self.base.nbytes : self.base.nbytes + self.residual_nbytes
        ]
        bits = _unpack_bits(residual_bytes, self.dim * self.residual_bits)
        residual = _values_from_bits(
            bits.reshape(len(codes), self.dim, self.residual_bits),
            self.residual_bits,
        ) - self.residual_offset
        scale = np.frombuffer(
            data[:, self.base.nbytes + self.residual_nbytes :].tobytes(),
            dtype=np.float32,
        ).astype(float)
        return base + residual * scale[:, None]

    def encode_batch(self, vectors) -> list[bytes]:
        array = np.asarray(vectors, dtype=float)
        if array.size == 0:
            return []
        native = self._native()
        if native is not None and not _native.is_shadow():
            return [bytes(code) for code in native.encode_batch(np.ascontiguousarray(array))]
        if native is not None:
            return [self.encode(vector) for vector in array]
        return [
            code
            for chunk in _iter_chunks(array)
            for code in self._encode_chunk(chunk)
        ]

    def decode_batch(self, codes) -> np.ndarray:
        codes = _validated_codes(codes, self.nbytes)
        if len(codes) == 0:
            return np.empty((0, self.dim), dtype=float)
        native = self._native()
        if native is not None and not _native.is_shadow():
            return np.asarray(native.decode_batch(codes), dtype=float)
        if native is not None:
            return np.asarray([self.decode(code) for code in codes])
        return np.concatenate([self._decode_chunk(chunk) for chunk in _iter_chunks(codes)])

    def reconstruction_mse(self, vectors) -> float:
        array = np.asarray(vectors, dtype=float)
        decoded = self.decode_batch(self.encode_batch(array))
        return float(np.mean(np.sum((array - decoded) ** 2, axis=1)))

    def state_dict(self) -> dict:
        return {
            "base_center": self.base.center,
            "base_scale": self.base.scale,
            "scale": self.scale,
        }

    def load_state(self, state) -> "PackedResidualE8Codec":
        self.base.center = np.asarray(state["base_center"], dtype=float)
        self.base.scale = np.asarray(state["base_scale"], dtype=float)
        self.scale = None
        self._native_codec = None
        self._native_checked = False
        return self

    @property
    def compression_ratio(self) -> float:
        return (self.dim * 32) / (self.nbytes * 8)
