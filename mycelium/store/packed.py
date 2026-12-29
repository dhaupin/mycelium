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


def declared_center(center) -> np.ndarray:
    """Round block centers to the float32 a snapshot stores."""
    return np.asarray(center, dtype=np.float32).astype(np.float64)


def declared_scale(scale) -> np.ndarray:
    """Round scales to float32, stepping up when rounding would shrink them."""
    values = np.asarray(scale, dtype=np.float64)
    narrow = values.astype(np.float32)
    raised = np.nextafter(narrow, np.float32(np.inf))
    step = np.where(np.float64(narrow) < values, raised, narrow)
    return np.asarray(step, dtype=np.float64)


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
    normalized = []
    for code in codes:
        code = bytes(code)
        if len(code) != nbytes:
            raise ValueError(f"packed codes must be {nbytes} bytes")
        normalized.append(code)
    return normalized


def _unpack_bits(data: np.ndarray, nbits: int) -> np.ndarray:
    return np.unpackbits(data, axis=1, bitorder="little")[:, :nbits]


def _codes_matrix(codes, nbytes: int) -> np.ndarray:
    """Normalize and join already validated codes into one byte matrix."""
    if not codes:
        return np.empty((0, nbytes), dtype=np.uint8)
    raw = b"".join(codes)
    return np.frombuffer(raw, dtype=np.uint8).reshape(len(codes), nbytes)


def _require_finite(values: np.ndarray, message: str) -> np.ndarray:
    """Reject a non-finite decode result instead of returning NaN/Inf."""
    if not np.all(np.isfinite(values)):
        raise ValueError(message)
    return values


def _pack_groups(values: np.ndarray, width: int) -> np.ndarray:
    """Pack (N, groups, 8) non-negative integers into width bytes/group.

    Eight coordinates at ``width`` bits each occupy exactly ``width`` bytes,
    so groups stay byte aligned and can be packed with uint64 arithmetic.
    """
    n, groups, _ = values.shape
    shifted = values.astype(np.uint64, copy=False)
    code = shifted[..., 0].copy()
    for coordinate in range(1, 8):
        code |= shifted[..., coordinate] << np.uint64(coordinate * width)
    raw = code.astype("<u8", copy=False).view(np.uint8).reshape(n, groups, 8)
    if width == 8:
        return np.ascontiguousarray(raw).reshape(n, groups * width)
    return np.ascontiguousarray(raw[:, :, :width]).reshape(n, groups * width)


def _unpack_groups(data: np.ndarray, width: int) -> np.ndarray:
    """Inverse of :func:`_pack_groups`; returns signed-free int64 units."""
    n = len(data)
    groups = data.shape[1] // width
    raw = data.reshape(n, groups, width)
    if width == 8:
        padded = np.ascontiguousarray(raw)
    else:
        padded = np.zeros((n, groups, 8), dtype=np.uint8)
        padded[:, :, :width] = raw
    codes = padded.view("<u8").reshape(n, groups)
    shifts = (np.arange(8, dtype=np.uint64) * width)[None, None, :]
    mask = np.uint64((1 << width) - 1)
    return ((codes[:, :, None] >> shifts) & mask).astype(np.int64)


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
        center = declared_center(blocks.mean(axis=0))
        max_abs = np.abs(blocks - center[None]).max(axis=(0, 2))
        self.center = center
        self.scale = declared_scale(np.maximum(max_abs / self.limit, 1e-9))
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

    def _quantize_units(self, array: np.ndarray) -> np.ndarray:
        blocks = (
            array.reshape(len(array), self.n_blocks, 4) - self.center[None]
        ) / self.scale[None, :, None]
        points = d4.quantize_batch(blocks.reshape(-1, 4)).astype(np.int64)
        points = np.clip(points, -self.limit, self.limit)
        odd = points.sum(axis=1) % 2 != 0
        if odd.any():
            rows = np.nonzero(odd)[0]
            index = np.argmax(np.abs(points[rows]), axis=1)
            values = points[rows, index]
            points[rows, index] += np.where(values > -self.limit, -1, 1)
        return points.reshape(len(array), self.n_blocks, 4)

    def _encode_packed(self, array: np.ndarray) -> np.ndarray:
        if not len(array):
            return np.empty((0, self.nbytes), dtype=np.uint8)
        units = self._quantize_units(array)
        if self.bits % 2 == 0:
            shifted = (units + self.offset).astype(np.uint64)
            code = shifted[..., 0].copy()
            for coordinate in range(1, 4):
                code |= shifted[..., coordinate] << np.uint64(
                    coordinate * self.bits
                )
            raw = (
                code.astype("<u4", copy=False)
                .view(np.uint8)
                .reshape(len(array), self.n_blocks, 4)
            )
            block_bytes = self.bits // 2
            return np.ascontiguousarray(raw[:, :, :block_bytes]).reshape(
                len(array), self.nbytes
            )
        packed = _pack_bits(
            _bits_of((units + self.offset).reshape(len(array), self.dim), self.bits)
        )
        return np.asarray(packed, dtype=np.uint8).reshape(len(array), self.nbytes)

    def _decode_packed(self, data: np.ndarray) -> np.ndarray:
        count = len(data)
        if not count:
            return np.empty((0, self.dim), dtype=float)
        if self.bits % 2 == 0:
            block_bytes = self.bits // 2
            raw = data.reshape(count, self.n_blocks, block_bytes)
            if block_bytes == 4:
                padded = np.ascontiguousarray(raw)
            else:
                padded = np.zeros((count, self.n_blocks, 4), dtype=np.uint8)
                padded[:, :, :block_bytes] = raw
            codes = padded.view("<u4").reshape(count, self.n_blocks)
            shifts = (np.arange(4, dtype=np.uint32) * self.bits)[None, None, :]
            values = ((codes[:, :, None] >> shifts) & self.mask).astype(
                np.int64
            ) - self.offset
            result = values.astype(np.float64)
            result *= self.scale[None, :, None]
            result += self.center[None]
            return result.reshape(count, self.dim)
        bits = _unpack_bits(data, self.bits_per_vector)
        values = _values_from_bits(
            bits.reshape(count, self.n_blocks, 4, self.bits), self.bits
        )
        result = (values - self.offset) * self.scale[None, :, None] + self.center[None]
        return result.reshape(count, self.dim)

    def encode(self, vector) -> bytes:
        if self.center is None:
            raise RuntimeError("fit the codec before encoding")
        array = np.asarray(vector, dtype=float)
        native = self._native()
        if native is not None and not _native.is_shadow():
            return bytes(native.encode(np.ascontiguousarray(array.reshape(-1))))
        result = self._encode_packed(array.reshape(1, self.dim))[0].tobytes()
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
        data = np.frombuffer(code, dtype=np.uint8)
        if data.size != self.nbytes:
            raise ValueError(f"packed codes must be {self.nbytes} bytes")
        native = self._native()
        if native is not None and not _native.is_shadow():
            result = np.asarray(native.decode(code), dtype=float)
            return _require_finite(result, "decoded code must be finite")
        result = self._decode_packed(data.reshape(1, self.nbytes))[0]
        if native is not None:
            _native.check("decode", result, native.decode(code), self.codec_id)
        return result

    def _encode_chunk(self, array: np.ndarray) -> list[bytes]:
        return [row.tobytes() for row in self._encode_packed(array)]

    def _decode_chunk(self, codes) -> np.ndarray:
        return self._decode_packed(_codes_array(codes, self.nbytes))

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
            result = np.asarray(native.decode_batch(codes), dtype=float)
            return _require_finite(result, "decoded code must be finite")
        if native is not None:
            return np.asarray([self.decode(code) for code in codes])
        data = _codes_matrix(codes, self.nbytes)
        return np.concatenate(
            [self._decode_packed(chunk) for chunk in _iter_chunks(data)]
        )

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
        center = declared_center(blocks.mean(axis=0))
        max_abs = np.abs(blocks - center[None]).max(axis=(0, 2))
        self.center = center
        self.scale = declared_scale(np.maximum(max_abs / self.limit, 1e-9))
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

    def _quantize_units(self, array: np.ndarray):
        blocks = (
            array.reshape(len(array), self.n_blocks, 8) - self.center[None]
        ) / self.scale[None, :, None]
        points = e8.quantize_batch(blocks.reshape(-1, 8))
        parity = np.any(points != np.rint(points), axis=1).astype(np.uint8)
        units = np.clip(np.floor(points).astype(np.int64), -self.limit, self.limit)
        odd = units.sum(axis=1) % 2 != 0
        if odd.any():
            rows = np.nonzero(odd)[0]
            index = np.argmax(np.abs(units[rows]), axis=1)
            values = units[rows, index]
            units[rows, index] += np.where(values < self.limit, 1, -1)
        return (
            units.reshape(len(array), self.n_blocks, 8),
            parity.reshape(len(array), self.n_blocks),
        )

    def _pack_units(self, units: np.ndarray, parity: np.ndarray) -> np.ndarray:
        count = len(units)
        if not count:
            return np.empty((0, self.nbytes), dtype=np.uint8)
        shifted = (units + self.offset).astype(np.uint64)
        coord_code = shifted[..., 0].copy()
        for coordinate in range(1, 8):
            coord_code |= shifted[..., coordinate] << np.uint64(
                coordinate * self.bits
            )
        if self.bits <= 7:
            block_code = coord_code | (
                parity.astype(np.uint64) << np.uint64(8 * self.bits)
            )
            block_bytes = (
                block_code.astype("<u8", copy=False)
                .view(np.uint8)
                .reshape(count, self.n_blocks, 8)
            )
            bits = np.unpackbits(block_bytes, axis=2, bitorder="little")[
                :, :, : self.bits_per_block
            ]
        else:
            coord_bytes = (
                coord_code.astype("<u8", copy=False)
                .view(np.uint8)
                .reshape(count, self.n_blocks, 8)
            )
            coord_bits = np.unpackbits(coord_bytes, axis=2, bitorder="little")
            bits = np.concatenate([coord_bits, parity[:, :, None]], axis=2)
        packed = np.packbits(
            bits.reshape(count, -1), axis=1, bitorder="little"
        )
        return np.asarray(packed, dtype=np.uint8).reshape(count, self.nbytes)

    def _decoded_from_units(self, units: np.ndarray, parity: np.ndarray) -> np.ndarray:
        return (
            (units.astype(float) + parity[:, :, None] / 2.0)
            * self.scale[None, :, None]
            + self.center[None]
        ).reshape(len(units), self.dim)

    def _encode_packed(self, array: np.ndarray) -> np.ndarray:
        if not len(array):
            return np.empty((0, self.nbytes), dtype=np.uint8)
        units, parity = self._quantize_units(array)
        return self._pack_units(units, parity)

    def _encode_packed_with_decoded(self, array: np.ndarray):
        units, parity = self._quantize_units(array)
        return self._pack_units(units, parity), self._decoded_from_units(
            units, parity
        )

    def _decode_packed(self, data: np.ndarray) -> np.ndarray:
        count = len(data)
        if not count:
            return np.empty((0, self.dim), dtype=float)
        bits = _unpack_bits(data, self.bits_per_vector)
        blocks = bits.reshape(count, self.n_blocks, self.bits_per_block)
        coordinate_bits = blocks[:, :, : 8 * self.bits].reshape(
            count, self.n_blocks, 8, self.bits
        )
        values = np.zeros(coordinate_bits.shape[:-1], dtype=np.uint16)
        for shift in range(self.bits):
            values |= coordinate_bits[..., shift].astype(np.uint16) << shift
        result = values.astype(np.float64)
        result -= self.offset
        result += blocks[:, :, -1].astype(np.float64)[:, :, None] * 0.5
        result *= self.scale[None, :, None]
        result += self.center[None]
        return result.reshape(count, self.dim)

    def encode(self, vector) -> bytes:
        if self.center is None:
            raise RuntimeError("fit the codec before encoding")
        array = np.asarray(vector, dtype=float)
        native = self._native()
        if native is not None and not _native.is_shadow():
            return bytes(native.encode(np.ascontiguousarray(array.reshape(-1))))
        result = self._encode_packed(array.reshape(1, self.dim))[0].tobytes()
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
        data = np.frombuffer(code, dtype=np.uint8)
        if data.size != self.nbytes:
            raise ValueError(f"packed codes must be {self.nbytes} bytes")
        native = self._native()
        if native is not None and not _native.is_shadow():
            result = np.asarray(native.decode(code), dtype=float)
            return _require_finite(result, "decoded code must be finite")
        result = self._decode_packed(data.reshape(1, self.nbytes))[0]
        if native is not None:
            _native.check("decode", result, native.decode(code), self.codec_id)
        return result

    def _encode_chunk(self, array: np.ndarray) -> list[bytes]:
        return [row.tobytes() for row in self._encode_packed(array)]

    def _decode_chunk(self, codes) -> np.ndarray:
        return self._decode_packed(_codes_array(codes, self.nbytes))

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
        data = _codes_matrix(codes, self.nbytes)
        return np.concatenate(
            [self._decode_packed(chunk) for chunk in _iter_chunks(data)]
        )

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
            "base_center": np.asarray(self.base.center, dtype=float)
            .reshape(-1)
            .tolist(),
            "base_scale": np.asarray(self.base.scale, dtype=float)
            .reshape(-1)
            .tolist(),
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
        units = (quantized + self.residual_offset).reshape(
            1, self.dim // 8, 8
        )
        return _pack_groups(units, self.residual_bits)[0].tobytes()

    def _native(self):
        if not self._native_checked:
            self._native_codec = _native.for_codec(self)
            self._native_checked = True
        return self._native_codec

    def _encode_packed(self, array: np.ndarray) -> np.ndarray:
        if not len(array):
            return np.empty((0, self.nbytes), dtype=np.uint8)
        base_packed, base = self.base._encode_packed_with_decoded(array)
        residual = array - base
        scale = np.maximum(
            np.abs(residual).max(axis=1) / self.residual_limit, 1e-12
        )
        quantized = np.clip(
            np.rint(residual / scale[:, None]),
            -self.residual_limit - 1,
            self.residual_limit,
        ).astype(np.int64)
        groups = (quantized + self.residual_offset).reshape(
            len(array), self.dim // 8, 8
        )
        residual_packed = _pack_groups(groups, self.residual_bits)
        result = np.empty((len(array), self.nbytes), dtype=np.uint8)
        offset = self.base.nbytes
        result[:, :offset] = base_packed
        result[:, offset : offset + self.residual_nbytes] = residual_packed
        result[:, offset + self.residual_nbytes :] = (
            np.asarray(scale, dtype=np.float32)
            .view(np.uint8)
            .reshape(len(array), 4)
        )
        return result

    def _decode_packed(self, data: np.ndarray) -> np.ndarray:
        count = len(data)
        if not count:
            return np.empty((0, self.dim), dtype=float)
        offset = self.base.nbytes
        base = self.base._decode_packed(data[:, :offset])
        residual_bytes = data[:, offset : offset + self.residual_nbytes]
        groups = _unpack_groups(residual_bytes, self.residual_bits)
        residual = groups.reshape(count, self.dim).astype(np.float64)
        residual -= self.residual_offset
        scale_raw = np.ascontiguousarray(data[:, offset + self.residual_nbytes :])
        scale = scale_raw.view(np.float32).reshape(count).astype(float)
        _require_finite(scale, "residual scale must be finite")
        residual *= scale[:, None]
        residual += base
        return _require_finite(residual, "decoded residual code must be finite")

    def encode(self, vector) -> bytes:
        array = np.asarray(vector, dtype=float)
        native = self._native()
        if native is not None and not _native.is_shadow():
            return bytes(native.encode(np.ascontiguousarray(array.reshape(-1))))
        result = self._encode_packed(array.reshape(1, self.dim))[0].tobytes()
        if native is not None:
            _native.check(
                "encode",
                result,
                native.encode(np.ascontiguousarray(array.reshape(-1))),
                self.codec_id,
            )
        return result

    def decode(self, code: bytes) -> np.ndarray:
        data = np.frombuffer(code, dtype=np.uint8)
        if data.size != self.nbytes:
            raise ValueError(f"packed codes must be {self.nbytes} bytes")
        native = self._native()
        if native is not None and not _native.is_shadow():
            result = np.asarray(native.decode(code), dtype=float)
            return _require_finite(result, "decoded residual code must be finite")
        result = self._decode_packed(data.reshape(1, self.nbytes))[0]
        if native is not None:
            _native.check("decode", result, native.decode(code), self.codec_id)
        return result

    def _encode_chunk(self, array: np.ndarray) -> list[bytes]:
        return [row.tobytes() for row in self._encode_packed(array)]

    def _decode_chunk(self, codes) -> np.ndarray:
        return self._decode_packed(_codes_array(codes, self.nbytes))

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
            result = np.asarray(native.decode_batch(codes), dtype=float)
            return _require_finite(result, "decoded code must be finite")
        if native is not None:
            return np.asarray([self.decode(code) for code in codes])
        data = _codes_matrix(codes, self.nbytes)
        return np.concatenate(
            [self._decode_packed(chunk) for chunk in _iter_chunks(data)]
        )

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
