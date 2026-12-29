"""High-precision residual E8 codecs for near-lossless opt-in lanes.

The stable ``packed-residual-e8`` codec stores a per-vector scalar residual at
2-8 bits per coordinate.  Real corpora show a useful precision shelf above
that range: 9-16 residual bits drive reconstruction MSE below ``1e-8`` and
keep exact top-k ordering on almost every query while still compressing
float32 vectors.

This module adds two opt-in codecs, both keeping the existing formats and the
default lane untouched:

``packed-residual-e8-hp``
    E8 base code plus a packed scalar residual at 2-16 bits per coordinate.
    Byte layout matches the existing residual family: base code, packed
    residual, float32 per-vector scale.

``packed-residual-e8-e8``
    E8 base code plus a second packed E8 lattice residual at 2-16 bits per
    coordinate.  The residual E8 code uses one parity bit per 8D block and is
    about 10% lower MSE than the scalar residual at one extra byte per 64D
    vector.

Both codecs are deterministic, fixed-width, and serializable through the
regular codec descriptor/fit metadata path.  They are intentionally opt-in:
the default lane and every existing snapshot byte stay unchanged.
"""

from __future__ import annotations

import numpy as np

from ..lattice import e8
from . import native as _native
from .packed import (
    PackedE8Codec,
    _bits_of,
    _require_finite,
    _codes_array,
    _iter_chunks,
    _pack_bits,
    _unpack_bits as _unpack_packed_bits,
    _validated_codes,
    _values_from_bits,
)

_MAX_BITS = 16


def _unpack_bits(data: np.ndarray, nbits: int) -> np.ndarray:
    bits = _unpack_packed_bits(data, nbits)
    if bits.shape[1] < nbits:
        raise ValueError("packed code is shorter than its declared bit width")
    return bits


class _ResidualE8Base:
    """Shared fit, metadata, and validation for the high-precision codecs."""

    residual_mode = "scalar"
    codec_id = "packed-residual-e8-hp"

    def __init__(self, dim: int, base_bits: int = 6, residual_bits: int = 10):
        if dim % 8:
            raise ValueError("dim must be a multiple of 8")
        if not 2 <= base_bits <= 8:
            raise ValueError("base_bits must be between 2 and 8")
        if not 2 <= residual_bits <= _MAX_BITS:
            raise ValueError(f"residual_bits must be between 2 and {_MAX_BITS}")
        self.dim = int(dim)
        self.base_bits = int(base_bits)
        self.residual_bits = int(residual_bits)
        self.n_blocks = self.dim // 8
        self.base = PackedE8Codec(self.dim, self.base_bits)
        self.limit = (1 << (self.residual_bits - 1)) - 1
        self.offset = 1 << (self.residual_bits - 1)
        self.residual_limit = self.limit
        self.residual_offset = self.offset
        self.residual_mask = (1 << self.residual_bits) - 1
        if self.residual_mode == "e8":
            self.residual_bits_per_block = 8 * self.residual_bits + 1
            self.residual_bits_per_vector = (
                self.n_blocks * self.residual_bits_per_block
            )
        else:
            self.residual_bits_per_vector = self.dim * self.residual_bits
        self.residual_nbytes = (self.residual_bits_per_vector + 7) // 8
        self.base_nbytes = self.base.nbytes
        self.nbytes = self.base_nbytes + self.residual_nbytes + 4
        self.scale: float | None = None
        self._reset_native()

    def _reset_native(self) -> None:
        self.base._native_codec = None
        self.base._native_checked = False
        self._native_codec = None
        self._native_checked = False

    def describe(self) -> dict:
        if self.base.center is None or self.base.scale is None:
            raise RuntimeError("fit the codec before describing it")
        return {
            "codec": self.codec_id,
            "base_bits": self.base_bits,
            "residual_bits": self.residual_bits,
            "residual_mode": self.residual_mode,
            "n_blocks": self.n_blocks,
            "base_nbytes": self.base_nbytes,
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
        if self.base.center is None or self.base.scale is None:
            raise RuntimeError("fit the codec before reading its fit data")
        return np.asarray(self.base.center, dtype=float).reshape(-1), np.asarray(
            self.base.scale, dtype=float
        ).reshape(-1)

    def load_fit(self, meta: dict) -> "_ResidualE8Base":
        center = np.asarray(
            meta["base_center"] if "base_center" in meta else meta["center"],
            dtype=float,
        )
        scale = np.asarray(
            meta["base_scale"] if "base_scale" in meta else meta["scale"],
            dtype=float,
        )
        if center.size != self.n_blocks * 8 or scale.size != self.n_blocks:
            raise ValueError(
                f"{self.codec_id} fit arrays must hold {self.n_blocks * 8} "
                f"centers and {self.n_blocks} scales"
            )
        self.base.center = center.reshape(self.n_blocks, 8)
        self.base.scale = scale.reshape(self.n_blocks)
        self.scale = None
        self._reset_native()
        return self

    def fit(self, vectors) -> "_ResidualE8Base":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        if array.size and not np.all(np.isfinite(array)):
            raise ValueError("codec input must be finite")
        self.base.fit(array)
        self.scale = None
        self._reset_native()
        return self

    def state_dict(self) -> dict:
        return {
            "base_center": self.base.center,
            "base_scale": self.base.scale,
            "scale": self.scale,
        }

    def load_state(self, state) -> "_ResidualE8Base":
        self.base.center = np.asarray(state["base_center"], dtype=float)
        self.base.scale = np.asarray(state["base_scale"], dtype=float)
        self.scale = None
        self._reset_native()
        return self

    @property
    def compression_ratio(self) -> float:
        return (self.dim * 32) / (self.nbytes * 8)

    def _native(self):
        if not self._native_checked:
            self._native_codec = _native.for_codec(self)
            self._native_checked = True
        return self._native_codec

    def _validate_array(self, vectors) -> np.ndarray:
        array = np.asarray(vectors, dtype=float)
        if array.size == 0:
            return array.reshape(0, self.dim)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        if not np.all(np.isfinite(array)):
            raise ValueError("codec input must be finite")
        return array

    def _scales(self, residual: np.ndarray) -> np.ndarray:
        raw = np.abs(residual).max(axis=1) / self.limit
        # Round once to the stored float32 value, then quantize against that
        # exact value.  This avoids a systematic half-step bias on decode.
        scale32 = np.maximum(raw, 1e-12).astype(np.float32)
        return scale32.astype(np.float64)

    def _store_scale_bytes(self, scale: np.ndarray) -> bytes:
        return np.asarray(scale, dtype=np.float32).tobytes()

    def _decode_scale(self, data: np.ndarray) -> np.ndarray:
        scale = np.frombuffer(data.tobytes(), dtype=np.float32).astype(float)
        return _require_finite(scale, "residual scale must be finite")

    def encode(self, vector) -> bytes:
        array = np.asarray(vector, dtype=float)
        if array.shape != (self.dim,):
            raise ValueError(f"expected a ({self.dim},) vector")
        if not np.all(np.isfinite(array)):
            raise ValueError("codec input must be finite")
        native = self._native()
        if native is not None and not _native.is_shadow():
            return bytes(native.encode(np.ascontiguousarray(array)))
        result = self._encode_chunk(array.reshape(1, -1))[0]
        if native is not None:
            _native.check(
                "encode",
                result,
                native.encode(np.ascontiguousarray(array)),
                self.codec_id,
            )
        return result

    def decode(self, code: bytes) -> np.ndarray:
        code = bytes(code)
        if len(code) != self.nbytes:
            raise ValueError(
                f"{self.codec_id} code must be {self.nbytes} bytes, got {len(code)}"
            )
        native = self._native()
        if native is not None and not _native.is_shadow():
            result = np.asarray(native.decode(code), dtype=float)
            return _require_finite(result, "decoded code must be finite")
        result = self._decode_chunk([code])[0]
        if native is not None:
            _native.check("decode", result, native.decode(code), self.codec_id)
        return result

    def encode_batch(self, vectors) -> list[bytes]:
        array = self._validate_array(vectors)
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
        validated = _validated_codes(codes, self.nbytes)
        if not validated:
            return np.empty((0, self.dim), dtype=float)
        native = self._native()
        if native is not None and not _native.is_shadow():
            result = np.asarray(native.decode_batch(validated), dtype=float)
            return _require_finite(result, "decoded code must be finite")
        if native is not None:
            return np.asarray([self.decode(code) for code in validated])
        return np.concatenate(
            [self._decode_chunk(chunk) for chunk in _iter_chunks(validated)]
        )

    def reconstruction_mse(self, vectors) -> float:
        array = np.asarray(vectors, dtype=float)
        decoded = self.decode_batch(self.encode_batch(array))
        return float(np.mean(np.sum((array - decoded) ** 2, axis=1)))

    def _base_from_codes(self, data: np.ndarray) -> np.ndarray:
        base_codes = [
            data[index, : self.base_nbytes].tobytes()
            for index in range(len(data))
        ]
        return self.base.decode_batch(base_codes)

    def _split_codes(self, data: np.ndarray):
        scale_bytes = data[:, self.base_nbytes + self.residual_nbytes :]
        scale = self._decode_scale(scale_bytes)
        residual_data = data[
            :, self.base_nbytes : self.base_nbytes + self.residual_nbytes
        ]
        return residual_data, scale


class PackedResidualE8HPCodec(_ResidualE8Base):
    """E8 base plus a 2-16 bit packed scalar residual."""

    residual_mode = "scalar"
    codec_id = "packed-residual-e8-hp"

    def _encode_chunk(self, array: np.ndarray) -> list[bytes]:
        base_codes = self.base.encode_batch(array)
        base = self.base.decode_batch(base_codes)
        residual = array - base
        scale = self._scales(residual)
        quantized = np.clip(
            np.rint(residual / scale[:, None]),
            -self.offset,
            self.limit,
        ).astype(np.int64)
        packed = _pack_bits(_bits_of(quantized + self.offset, self.residual_bits))
        scale_bytes = self._store_scale_bytes(scale)
        return [
            base_codes[index]
            + packed[index].tobytes()
            + scale_bytes[index * 4 : (index + 1) * 4]
            for index in range(len(array))
        ]

    def _decode_chunk(self, codes) -> np.ndarray:
        data = _codes_array(codes, self.nbytes)
        base = self._base_from_codes(data)
        residual_data, scale = self._split_codes(data)
        bits = _unpack_bits(residual_data, self.residual_bits_per_vector)
        residual = (
            _values_from_bits(
                bits.reshape(len(data), self.dim, self.residual_bits),
                self.residual_bits,
            )
            - self.offset
        )
        return _require_finite(
            base + residual * scale[:, None], "decoded residual code must be finite"
        )


class PackedResidualE8LatticeCodec(_ResidualE8Base):
    """E8 base plus a 2-16 bit packed E8 lattice residual."""

    residual_mode = "e8"
    codec_id = "packed-residual-e8-e8"

    def _quantize_residual(self, residual: np.ndarray, scale: np.ndarray):
        scaled = (residual / scale[:, None]).reshape(-1, 8)
        points = e8.quantize_batch(scaled).reshape(
            len(residual), self.n_blocks, 8
        )
        half = np.any(np.abs(points - np.round(points)) > 1e-9, axis=2).astype(
            np.int64
        )
        units = np.floor(points).astype(np.int64)
        units = np.clip(units, -self.limit, self.limit)
        odd = (units.sum(axis=2) % 2) != 0
        for row, block in zip(*np.nonzero(odd)):
            block_units = units[row, block]
            for coordinate in np.argsort(-np.abs(block_units), kind="stable"):
                if block_units[coordinate] < self.limit:
                    block_units[coordinate] += 1
                    break
                if block_units[coordinate] > -self.limit:
                    block_units[coordinate] -= 1
                    break
            units[row, block] = block_units
        return units, half

    def _pack_blocks(self, units: np.ndarray, half: np.ndarray) -> np.ndarray:
        coordinate_bits = _bits_of(
            units + self.offset, self.residual_bits
        ).reshape(len(units), self.n_blocks, 8 * self.residual_bits)
        block_bits = np.concatenate(
            [coordinate_bits, half[:, :, None].astype(np.uint8)], axis=2
        )
        return _pack_bits(block_bits)

    def _encode_chunk(self, array: np.ndarray) -> list[bytes]:
        base_codes = self.base.encode_batch(array)
        base = self.base.decode_batch(base_codes)
        residual = array - base
        scale = self._scales(residual)
        units, half = self._quantize_residual(residual, scale)
        packed = self._pack_blocks(units, half)
        scale_bytes = self._store_scale_bytes(scale)
        return [
            base_codes[index]
            + packed[index].tobytes()
            + scale_bytes[index * 4 : (index + 1) * 4]
            for index in range(len(array))
        ]

    def _decode_chunk(self, codes) -> np.ndarray:
        data = _codes_array(codes, self.nbytes)
        base = self._base_from_codes(data)
        residual_data, scale = self._split_codes(data)
        bits = _unpack_bits(residual_data, self.residual_bits_per_vector)
        blocks = bits.reshape(
            len(data), self.n_blocks, self.residual_bits_per_block
        )
        coordinate_bits = blocks[:, :, : 8 * self.residual_bits].reshape(
            len(data), self.n_blocks, 8, self.residual_bits
        )
        units = _values_from_bits(coordinate_bits, self.residual_bits) - self.offset
        half = blocks[:, :, 8 * self.residual_bits :].astype(float)
        points = units.astype(float) + half * 0.5
        return _require_finite(
            base + points.reshape(len(data), self.dim) * scale[:, None],
            "decoded residual code must be finite",
        )
