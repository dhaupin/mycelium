"""Scalar int8 codec pilot.

Each dimension gets its own center and scale. A code is exactly ``dim`` bytes:
the signed int8 value plus 128, so byte order is irrelevant. This is the second
codec family behind the D4/E8 lattice codecs, not a replacement for them.
"""

from __future__ import annotations

import numpy as np

from .packed import declared_center, declared_scale


class ScalarInt8Codec:
    codec_id = "scalar-int8"
    bits = 8
    fit_kind = "per-dim-center-scale"
    packing = "byte-per-dimension"

    def __init__(self, dim: int):
        if dim <= 0:
            raise ValueError("dim must be positive")
        self.dim = dim
        self.n_blocks = dim
        self.nbytes = dim
        self.bits_per_vector = dim * 8
        self.limit = 127
        self.offset = 128
        self.center: np.ndarray | None = None
        self.scale: np.ndarray | None = None

    def fit(self, vectors) -> "ScalarInt8Codec":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        if len(array) == 0:
            raise ValueError("cannot fit a codec on an empty corpus")
        if not np.isfinite(array).all():
            raise ValueError("codec input must be finite")
        center = declared_center(array.mean(axis=0))
        self.center = center
        self.scale = declared_scale(
            np.maximum(
                np.abs(array - center[None]).max(axis=0) / self.limit,
                1e-12,
            )
        )
        return self

    def fit_arrays(self) -> tuple[np.ndarray, np.ndarray]:
        if self.center is None or self.scale is None:
            raise RuntimeError("fit the codec before reading its fit data")
        return declared_center(self.center), declared_scale(self.scale)

    def load_fit(self, meta: dict) -> "ScalarInt8Codec":
        center = np.asarray(meta["center"], dtype=float)
        scale = np.asarray(meta["scale"], dtype=float)
        if center.shape != (self.dim,) or scale.shape != (self.dim,):
            raise ValueError(
                f"scalar-int8 fit arrays must have shape ({self.dim},), "
                f"got {center.shape} and {scale.shape}"
            )
        if not np.isfinite(center).all() or not np.isfinite(scale).all():
            raise ValueError("scalar-int8 fit arrays must be finite")
        if (scale <= 0).any():
            raise ValueError("scalar-int8 scales must be positive")
        self.center = center
        self.scale = scale
        return self

    def describe(self) -> dict:
        if self.center is None or self.scale is None:
            raise RuntimeError("fit the codec before describing it")
        center, scale = self.fit_arrays()
        return {
            "codec": self.codec_id,
            "bits": self.bits,
            "dim": self.dim,
            "n_blocks": self.dim,
            "code_nbytes": self.nbytes,
            "fit": self.fit_kind,
            "packing": self.packing,
            "center": center.tolist(),
            "scale": scale.tolist(),
        }

    def encode(self, vector) -> bytes:
        if self.center is None or self.scale is None:
            raise RuntimeError("fit the codec before encoding")
        array = np.asarray(vector, dtype=float)
        if array.shape != (self.dim,):
            raise ValueError(f"expected a ({self.dim},) vector")
        if not np.isfinite(array).all():
            raise ValueError("codec input must be finite")
        quantized = np.clip(
            np.rint((array - self.center) / self.scale), -self.limit, self.limit
        ).astype(np.int16)
        return (quantized + self.offset).astype(np.uint8).tobytes()

    def decode(self, code: bytes) -> np.ndarray:
        if self.center is None or self.scale is None:
            raise RuntimeError("fit the codec before decoding")
        if len(code) != self.nbytes:
            raise ValueError(
                f"scalar-int8 code must be {self.nbytes} bytes, got {len(code)}"
            )
        quantized = np.frombuffer(code, dtype=np.uint8).astype(np.int16) - self.offset
        return quantized.astype(float) * self.scale + self.center

    def encode_batch(self, vectors) -> list[bytes]:
        array = np.asarray(vectors, dtype=float)
        if array.size == 0:
            return []
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        return [self.encode(vector) for vector in array]

    def decode_batch(self, codes) -> np.ndarray:
        if len(codes) == 0:
            return np.empty((0, self.dim), dtype=float)
        return np.asarray([self.decode(code) for code in codes], dtype=float)

    def reconstruction_mse(self, vectors) -> float:
        array = np.asarray(vectors, dtype=float)
        decoded = self.decode_batch(self.encode_batch(array))
        return float(np.mean(np.sum((array - decoded) ** 2, axis=1)))

    @property
    def compression_ratio(self) -> float:
        return (self.dim * 32) / (self.nbytes * 8)
