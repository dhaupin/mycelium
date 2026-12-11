"""Codec registry for compact vector lanes.

The portable manifest records the codec id and its parameters. Readers dispatch
through this registry instead of assuming E8.
"""

from __future__ import annotations

import numpy as np

from .packed import PackedD4Codec, PackedE8Codec, PackedResidualE8Codec

CODECS = {
    "packed-residual-e8": PackedResidualE8Codec,
    "packed-e8": PackedE8Codec,
    "packed-d4": PackedD4Codec,
}


def make_codec(
    name: str,
    dim: int,
    base_bits: int = 6,
    residual_bits: int = 5,
):
    if name == "packed-residual-e8":
        return PackedResidualE8Codec(dim, base_bits, residual_bits)
    if name == "packed-e8":
        return PackedE8Codec(dim, base_bits)
    if name == "packed-d4":
        return PackedD4Codec(dim, base_bits)
    raise ValueError(f"unknown mycelium codec: {name}")


def codec_from_metadata(meta: dict):
    name = meta.get("codec", "packed-residual-e8")
    dim = int(meta["dim"])
    if name == "packed-d4":
        codec = PackedD4Codec(dim, int(meta.get("bits", 6)))
        codec.center = np.asarray(meta["center"], dtype=float).reshape(
            codec.n_blocks, 4
        )
        # D4 fits one scale per block, matching ``MyceliumKV.load``.

        codec.scale = np.asarray(meta["scale"], dtype=float).reshape(codec.n_blocks)
    elif name == "packed-e8":
        codec = PackedE8Codec(dim, int(meta.get("bits", 6)))
        codec.center = np.asarray(meta["center"], dtype=float).reshape(
            codec.n_blocks, 8
        )
        codec.scale = np.asarray(meta["scale"], dtype=float).reshape(codec.n_blocks)
    elif name == "packed-residual-e8":
        codec = PackedResidualE8Codec(
            dim,
            int(meta.get("base_bits", 6)),
            int(meta.get("residual_bits", 5)),
        )
        # The manifest flattens per-block fit data; PackedE8Codec indexes rows.
        codec.base.center = np.asarray(meta["base_center"], dtype=float).reshape(
            codec.base.n_blocks, 8
        )
        codec.base.scale = np.asarray(meta["base_scale"], dtype=float).reshape(
            codec.base.n_blocks
        )
    else:
        raise ValueError(f"unknown mycelium codec: {name}")
    blocks = codec.base.n_blocks if name == "packed-residual-e8" else codec.n_blocks
    declared_blocks = meta.get("n_blocks")
    if declared_blocks is not None and int(declared_blocks) != blocks:
        raise ValueError(
            f"{name} manifest declares n_blocks={int(declared_blocks)} "
            f"but encodes {blocks}"
        )
    # A declared width that disagrees with the codec would silently mis-slice
    # every code, so treat it as a malformed manifest instead of trusting it.
    declared = meta.get("code_nbytes")
    if declared is not None and int(declared) != codec.nbytes:
        raise ValueError(
            f"{name} manifest declares code_nbytes={int(declared)} "
            f"but encodes {codec.nbytes}"
        )
    return codec
