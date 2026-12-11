"""Codec registry and contract checks.

A codec is a fixed-width encoder for one vector lane. The registry is the
reader's dispatch table: a manifest names a codec id, and the registry decides
which implementation and fit parameters to use. New codecs register here
instead of growing a chain of ``if name == ...`` branches.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from .packed import PackedD4Codec, PackedE8Codec, PackedResidualE8Codec
from .scalar import ScalarInt8Codec

CodecFactory = Callable[[int, int, int], object]


@dataclass(frozen=True)
class CodecEntry:
    codec_id: str
    factory: CodecFactory
    status: str
    aliases: tuple[str, ...] = ()
    notes: str = ""

    def make(self, dim: int, base_bits: int = 6, residual_bits: int = 5):
        return self.factory(dim, base_bits, residual_bits)


def _d4(dim: int, base_bits: int, _residual_bits: int):
    return PackedD4Codec(dim, base_bits)


def _e8(dim: int, base_bits: int, _residual_bits: int):
    return PackedE8Codec(dim, base_bits)


def _residual(dim: int, base_bits: int, residual_bits: int):
    return PackedResidualE8Codec(dim, base_bits, residual_bits)


def _int8(dim: int, _base_bits: int, _residual_bits: int):
    return ScalarInt8Codec(dim)


ENTRIES: dict[str, CodecEntry] = {
    "packed-residual-e8": CodecEntry(
        "packed-residual-e8",
        _residual,
        "stable",
        aliases=("e8_residual",),
        notes="E8 base plus packed residual; default compact lane",
    ),
    "packed-e8": CodecEntry(
        "packed-e8", _e8, "stable", notes="E8 base codec"
    ),
    "packed-d4": CodecEntry(
        "packed-d4", _d4, "stable", notes="D4 packed codec"
    ),
    "scalar-int8": CodecEntry(
        "scalar-int8",
        _int8,
        "pilot",
        notes="Per-dimension int8 pilot; not a default lane",
    ),
}


def register(entry: CodecEntry, *, replace: bool = False) -> None:
    if entry.codec_id in ENTRIES and not replace:
        raise ValueError(f"codec already registered: {entry.codec_id}")
    ENTRIES[entry.codec_id] = entry


def resolve(name: str) -> CodecEntry:
    if name in ENTRIES:
        return ENTRIES[name]
    for entry in ENTRIES.values():
        if name in entry.aliases:
            return entry
    raise ValueError(f"unknown mycelium codec: {name}")


def make_codec(
    name: str,
    dim: int,
    base_bits: int = 6,
    residual_bits: int = 5,
):
    return resolve(name).make(dim, base_bits, residual_bits)


def codec_from_metadata(meta: dict):
    name = meta.get("codec", "packed-residual-e8")
    codec = make_codec(
        name,
        int(meta["dim"]),
        int(meta.get("bits", meta.get("base_bits", 6))),
        int(meta.get("residual_bits", 5)),
    )
    codec.load_fit(meta)
    blocks = getattr(codec, "n_blocks", None)
    declared_blocks = meta.get("n_blocks")
    if declared_blocks is not None and blocks is not None:
        if int(declared_blocks) != int(blocks):
            raise ValueError(
                f"{name} manifest declares n_blocks={int(declared_blocks)} "
                f"but encodes {blocks}"
            )
    declared = meta.get("code_nbytes")
    if declared is not None and int(declared) != codec.nbytes:
        raise ValueError(
            f"{name} manifest declares code_nbytes={int(declared)} "
            f"but encodes {codec.nbytes}"
        )
    return codec


def registry_manifest() -> list[dict]:
    return [
        {
            "codec": entry.codec_id,
            "status": entry.status,
            "aliases": list(entry.aliases),
            "notes": entry.notes,
        }
        for entry in sorted(ENTRIES.values(), key=lambda item: item.codec_id)
    ]


def validate_codec(codec, vectors=None) -> dict:
    """Exercise the small contract every registered codec must satisfy."""
    for name in ("codec_id", "dim", "nbytes", "fit", "encode", "decode"):
        if not hasattr(codec, name):
            raise ValueError(f"codec is missing {name}")
    if not hasattr(codec, "describe") or not hasattr(codec, "fit_arrays"):
        raise ValueError("codec is missing describe() or fit_arrays()")
    if not hasattr(codec, "load_fit"):
        raise ValueError("codec is missing load_fit()")
    if codec.dim <= 0 or codec.nbytes <= 0:
        raise ValueError("codec dimensions and code width must be positive")
    if vectors is None:
        rng = np.random.default_rng(20261213)
        vectors = rng.normal(0, 1, (8, codec.dim))
    array = np.asarray(vectors, dtype=float)
    if array.ndim != 2 or array.shape[1] != codec.dim:
        raise ValueError(f"expected an (N, {codec.dim}) validation corpus")
    codec.fit(array)
    codes = [codec.encode(vector) for vector in array]
    if any(len(code) != codec.nbytes for code in codes):
        raise ValueError("codec emitted a code with the wrong width")
    if any(codec.encode(vector) != code for vector, code in zip(array, codes)):
        raise ValueError("codec encoding is not deterministic")
    decoded = np.asarray([codec.decode(code) for code in codes], dtype=float)
    if decoded.shape != array.shape or not np.isfinite(decoded).all():
        raise ValueError("codec decode produced the wrong shape or non-finite values")
    center, scale = codec.fit_arrays()
    if len(center) == 0 or len(scale) == 0:
        raise ValueError("codec fit arrays are empty")
    described = codec.describe()
    if described.get("codec") != codec.codec_id:
        raise ValueError("describe() names a different codec")
    if int(described.get("code_nbytes", -1)) != codec.nbytes:
        raise ValueError("describe() reports a different code width")
    return {
        "codec": codec.codec_id,
        "dim": codec.dim,
        "code_nbytes": codec.nbytes,
        "roundtrip_mse": float(np.mean(np.sum((array - decoded) ** 2, axis=1))),
    }
