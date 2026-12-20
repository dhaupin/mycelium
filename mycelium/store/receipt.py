"""Lane identity and fit saturation for a compact store.

A snapshot should say which lane made it, not only which codec. The lane block
below is the same object ``LaneSpec.to_manifest()`` produces for the lanes that
``LaneSpec`` can express, so the two cannot disagree; ``packed-e8`` (the base
codec with no residual) gets an ``r0`` suffix because ``LaneSpec`` refuses
``residual_bits=0`` for e8.

Saturation is the other half: a lane fitted on one corpus clips a later vector
at ``[-limit, limit]`` in silence. This module counts those coordinates before
they disappear, so a report can say "this fit no longer covers the data".
"""

from __future__ import annotations

import hashlib
import json

import numpy as np

LANE_FIT = "per-block-center-scale"
LANE_PACKING = "little-endian-contiguous"


class FitSaturationWarning(UserWarning):
    """A write was encoded against a fit that does not cover its vectors."""


class FitSaturationError(ValueError):
    """A fit policy refused a write that the current fit would clip."""


RESIDUAL_CODECS = frozenset(
    {
        "packed-residual-e8",
        "packed-residual-e8-hp",
        "packed-residual-e8-e8",
    }
)

_BLOCKS = {
    "packed-d4": ("d4", 4, 0, 0),
    "packed-e8": ("e8", 8, 0, 0),
    "packed-residual-e8": ("e8", 8, 2, 8),
    "packed-residual-e8-hp": ("e8-hp", 8, 2, 16),
    "packed-residual-e8-e8": ("e8-e8", 8, 2, 16),
}


def lane_block(codec: str, dim: int, bits: int, residual_bits: int = 0) -> dict:
    """Return the declared lane for a codec: id, spec, and canonical hash."""
    try:
        kernel, block, min_residual, max_residual = _BLOCKS[codec]
    except KeyError:
        raise ValueError(f"unknown mycelium codec: {codec}") from None
    dim = int(dim)
    bits = int(bits)
    residual = int(residual_bits) if max_residual else 0
    if dim <= 0 or dim % block:
        raise ValueError(f"{codec} needs a positive multiple of {block} dimensions")
    if not 2 <= bits <= 8:
        raise ValueError("base_bits must be between 2 and 8")
    if max_residual and not min_residual <= residual <= max_residual:
        if kernel == "e8":
            raise ValueError("e8 residual_bits must be between 2 and 8")
        raise ValueError(
            f"{codec} residual_bits must be between {min_residual} and {max_residual}"
        )
    spec = {
        "spec": 1,
        "kernel": kernel,
        "dim": dim,
        "block": block,
        "base_bits": bits,
        "residual_bits": residual,
        "fit": LANE_FIT,
        "packing": LANE_PACKING,
    }
    lane_id = f"{kernel}.v1.d{dim}.b{block}.q{bits}"
    if kernel != "d4":
        lane_id += f".r{residual}"
    canonical = json.dumps(spec, sort_keys=True, separators=(",", ":"))
    return {
        **spec,
        "codec": codec,
        "lane_id": lane_id,
        "spec_hash": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    }


def saturation(codec, vectors) -> dict:
    """Count coordinates a fit would clamp, without touching the encoder."""
    array = np.asarray(vectors, dtype=float)
    if array.size == 0:
        return {"coordinates": 0, "vectors": 0, "total_coordinates": 0,
                "limit": 0, "worst_scale_ratio": 0.0}
    base = codec.base if hasattr(codec, "base") else codec
    if base.center is None or base.scale is None:
        raise RuntimeError("fit the codec before measuring saturation")
    limit = int(base.limit)
    center = np.asarray(base.center, dtype=float)
    scale = np.asarray(base.scale, dtype=float)
    if center.ndim == 1:
        scaled = (array - center[None]) / scale[None]
    else:
        block = center.shape[-1]
        blocks = array.reshape(len(array), array.shape[1] // block, block)
        scaled = (blocks - center[None]) / scale[None, :, None]
    outside = np.abs(scaled) > limit + 1e-9
    return {
        "coordinates": int(outside.sum()),
        "vectors": int(outside.any(axis=tuple(range(1, outside.ndim))).sum()),
        "total_coordinates": int(scaled.size),
        "limit": limit,
        "worst_scale_ratio": round(float(np.abs(scaled).max()) / limit, 3),
    }


def fit_digest(codec) -> str:
    """Hash the float32 fit arrays that a snapshot stores."""
    center, scale = codec.fit_arrays()
    payload = (
        np.asarray(center, dtype="<f4").reshape(-1).tobytes()
        + np.asarray(scale, dtype="<f4").reshape(-1).tobytes()
    )
    return hashlib.sha256(payload).hexdigest()


def reconstruction(codec, vectors, codes=None) -> dict | None:
    """Measure how far decoded codes move the original vectors.

    ``vectors`` must be originals. Decoded vectors would report zero error by
    construction, so callers should pass ``None`` or skip this measurement for
    a corpus loaded from codes.
    """
    array = np.asarray(vectors, dtype=float)
    if array.size == 0:
        return {
            "vectors": 0,
            "rmse": 0.0,
            "mean_relative_l2": 0.0,
            "max_abs": 0.0,
        }
    if codes is None:
        codes = codec.encode_batch(array)
    pairs = [
        (vector, code)
        for vector, code in zip(array, codes)
        if code is not None
    ]
    if not pairs:
        return None
    original = np.asarray([vector for vector, _ in pairs], dtype=float)
    decoded = np.asarray(
        codec.decode_batch([code for _, code in pairs]), dtype=float
    )
    difference = original - decoded
    norms = np.linalg.norm(original, axis=1)
    relative = np.linalg.norm(difference, axis=1) / np.maximum(norms, 1e-12)
    return {
        "vectors": len(pairs),
        "rmse": round(float(np.sqrt(np.mean(difference**2))), 6),
        "mean_relative_l2": round(float(relative.mean()), 6),
        "max_abs": round(float(np.abs(difference).max()), 6),
    }
