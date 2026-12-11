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

_BLOCKS = {"packed-d4": ("d4", 4, False), "packed-e8": ("e8", 8, False),
           "packed-residual-e8": ("e8", 8, True)}


def lane_block(codec: str, dim: int, bits: int, residual_bits: int = 0) -> dict:
    """Return the declared lane for a codec: id, spec, and canonical hash."""
    try:
        kernel, block, has_residual = _BLOCKS[codec]
    except KeyError:
        raise ValueError(f"unknown mycelium codec: {codec}") from None
    dim = int(dim)
    bits = int(bits)
    residual = int(residual_bits) if has_residual else 0
    if dim <= 0 or dim % block:
        raise ValueError(f"{codec} needs a positive multiple of {block} dimensions")
    if not 2 <= bits <= 8:
        raise ValueError("base_bits must be between 2 and 8")
    if has_residual and not 2 <= residual <= 8:
        raise ValueError("e8 residual_bits must be between 2 and 8")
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
    if kernel == "e8":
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
    outside = np.abs(scaled) > limit
    return {
        "coordinates": int(outside.sum()),
        "vectors": int(outside.any(axis=tuple(range(1, outside.ndim))).sum()),
        "total_coordinates": int(scaled.size),
        "limit": limit,
        "worst_scale_ratio": round(float(np.abs(scaled).max()) / limit, 3),
    }
