"""Experiment-only residual scale-policy prototypes for T279-CORE-GZXBD.

The product high-recall codecs (``packed-residual-e8-hp`` and
``packed-residual-e8-e8``) choose one residual scale per vector from the
largest residual magnitude:

    scale = max(|residual|) / limit

rounded to the stored float32 value.  That minimax choice never clips a
coordinate, but a single outlier residual can make the step coarser for every
other coordinate.  This module clones the product codecs with an alternative
scale policy that allows a fixed number of outlier coordinates to clip:

    scale = kth_largest(|residual|) / limit

where ``k = clip_count + 1``.  Byte width, bit layout, quantization, and
decoding stay identical to the product codecs; only the encoder's scale choice
changes.

This module is a research prototype.  It is not a product codec, lane, or
snapshot format, it never registers in the codec registry, and it never uses
the optional native path.
"""

from __future__ import annotations

import numpy as np

from mycelium.lattice import e8
from mycelium.store.codec_hp import (
    PackedResidualE8HPCodec,
    PackedResidualE8LatticeCodec,
    _ResidualE8Base,
)

SCALE_POLICIES: tuple[str, ...] = ("max", "clip1", "clip3", "clip7")
_POLICY_CLIP_COUNTS: dict[str, int] = {
    "max": 0,
    "clip1": 1,
    "clip3": 3,
    "clip7": 7,
}
KERNELS: tuple[str, ...] = ("e8-hp", "e8-e8")


def policy_clip_count(policy: str) -> int:
    """Return how many largest residual coordinates a policy may clip."""
    if not isinstance(policy, str) or policy not in _POLICY_CLIP_COUNTS:
        raise ValueError(
            f"scale_policy must be one of {SCALE_POLICIES}, got {policy!r}"
        )
    return _POLICY_CLIP_COUNTS[policy]


class _NoNativeMixin:
    """Keep prototype encoding and decoding on the pure Python path."""

    def _reset_native(self) -> None:
        self.base._native_codec = None
        self.base._native_checked = True
        self._native_codec = None
        self._native_checked = True

    def _native(self):
        return None


class ScaledResidualCodec(
    _NoNativeMixin,
    PackedResidualE8HPCodec,
    PackedResidualE8LatticeCodec,
):
    """Experiment-only clone of the high-recall codecs with a scale policy.

    ``scale_policy="max"`` is byte-identical and decode-identical to the
    matching product codec.  The clip policies keep the same fixed code width
    while letting the largest ``clip_count`` residual coordinates clip.
    """

    def __init__(
        self,
        kernel: str = "e8-hp",
        dim: int = 64,
        base_bits: int = 6,
        residual_bits: int = 14,
        *,
        scale_policy: str = "max",
    ):
        if not isinstance(kernel, str) or kernel not in KERNELS:
            raise ValueError(f"kernel must be one of {KERNELS}, got {kernel!r}")
        clip_count = policy_clip_count(scale_policy)
        if isinstance(dim, bool) or not isinstance(dim, (int, np.integer)):
            raise ValueError("dim must be a positive multiple of 8")
        dim_value = int(dim)
        if dim_value <= 0 or dim_value % 8:
            raise ValueError("dim must be a positive multiple of 8")
        if isinstance(base_bits, bool) or not isinstance(
            base_bits, (int, np.integer)
        ):
            raise ValueError("base_bits must be an integer between 2 and 8")
        base_bits_value = int(base_bits)
        if not 2 <= base_bits_value <= 8:
            raise ValueError("base_bits must be between 2 and 8")
        if isinstance(residual_bits, bool) or not isinstance(
            residual_bits, (int, np.integer)
        ):
            raise ValueError(
                "residual_bits must be an integer between 2 and 16"
            )
        residual_bits_value = int(residual_bits)
        if not 2 <= residual_bits_value <= 16:
            raise ValueError("residual_bits must be between 2 and 16")
        if clip_count + 1 > dim_value:
            raise ValueError("dim must be larger than the clip count")
        self.kernel = kernel
        self.scale_policy = scale_policy
        self.clip_count = clip_count
        # _ResidualE8Base.__init__ reads residual_mode to size the residual.
        self.residual_mode = "scalar" if kernel == "e8-hp" else "e8"
        self.codec_id = (
            "packed-residual-e8-hp"
            if kernel == "e8-hp"
            else "packed-residual-e8-e8"
        )
        _ResidualE8Base.__init__(
            self, dim_value, base_bits_value, residual_bits_value
        )
        self._reset_native()

    def _scales(self, residual: np.ndarray) -> np.ndarray:
        array = np.asarray(residual, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) residual array")
        if array.shape[0] == 0:
            return np.empty((0,), dtype=np.float64)
        k = self.clip_count + 1
        if k > self.dim:
            raise ValueError("clip count must be smaller than dim")
        kth = np.partition(np.abs(array), -k, axis=1)[:, -k]
        raw = kth / self.limit
        scale32 = np.maximum(raw, 1e-12).astype(np.float32)
        return scale32.astype(np.float64)

    def _require_fit(self) -> None:
        if self.base.center is None or self.base.scale is None:
            raise RuntimeError("fit the codec before encoding or decoding")

    def _encode_chunk(self, array: np.ndarray) -> list[bytes]:
        self._require_fit()
        if self.kernel == "e8-hp":
            return PackedResidualE8HPCodec._encode_chunk(self, array)
        return PackedResidualE8LatticeCodec._encode_chunk(self, array)

    def _decode_chunk(self, codes) -> np.ndarray:
        self._require_fit()
        if self.kernel == "e8-hp":
            return PackedResidualE8HPCodec._decode_chunk(self, codes)
        return PackedResidualE8LatticeCodec._decode_chunk(self, codes)

    def clip_stats(self, vectors) -> dict:
        """Count clipped residual coordinates for ``vectors`` without coding."""
        if self.base.center is None or self.base.scale is None:
            raise RuntimeError("fit the codec before reading clip stats")
        array = self._validate_array(vectors)
        if len(array) == 0:
            return {
                "clipped_coordinates": 0,
                "total_coordinates": 0,
                "clipped_fraction": 0.0,
                "max_abs_scaled": 0.0,
            }
        base_codes = self.base.encode_batch(array)
        base = self.base.decode_batch(base_codes)
        residual = array - base
        scale = self._scales(residual)
        scaled = residual / scale[:, None]
        if self.residual_mode == "e8":
            points = e8.quantize_batch(scaled.reshape(-1, 8)).reshape(
                len(array), self.n_blocks, 8
            )
            units = np.floor(points).astype(np.int64)
            clipped = (units < -self.limit) | (units > self.limit)
        else:
            quantized = np.rint(scaled)
            clipped = (quantized < -self.offset) | (quantized > self.limit)
        clipped_count = int(np.count_nonzero(clipped))
        total = int(clipped.size)
        return {
            "clipped_coordinates": clipped_count,
            "total_coordinates": total,
            "clipped_fraction": float(clipped_count / total),
            "max_abs_scaled": float(np.max(np.abs(scaled))),
        }


__all__ = [
    "KERNELS",
    "SCALE_POLICIES",
    "ScaledResidualCodec",
    "policy_clip_count",
]
