"""Codec registry and contract checks.

A codec is a fixed-width encoder for one vector lane. The registry is the
reader's dispatch table: a manifest names a codec id, and the registry decides
which implementation and fit parameters to use. New codecs register here
instead of growing a chain of ``if name == ...`` branches.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Callable

import numpy as np

from ..portable4 import canonical_json
from .codec_hp import PackedResidualE8HPCodec, PackedResidualE8LatticeCodec
from .packed import PackedD4Codec, PackedE8Codec, PackedResidualE8Codec
from .scalar import ScalarInt8Codec

CodecFactory = Callable[[int, int, int], object]
DESCRIPTOR_VERSION = 1
_FIT_FIELDS = {"center", "scale", "base_center", "base_scale"}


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


def _residual_hp(dim: int, base_bits: int, residual_bits: int):
    return PackedResidualE8HPCodec(dim, base_bits, residual_bits)


def _residual_e8(dim: int, base_bits: int, residual_bits: int):
    return PackedResidualE8LatticeCodec(dim, base_bits, residual_bits)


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
    "packed-residual-e8-hp": CodecEntry(
        "packed-residual-e8-hp",
        _residual_hp,
        "pilot",
        aliases=("e8_residual_hp",),
        notes="E8 base plus 2-16 bit scalar residual; opt-in high-recall lane",
    ),
    "packed-residual-e8-e8": CodecEntry(
        "packed-residual-e8-e8",
        _residual_e8,
        "pilot",
        aliases=("e8_residual_e8",),
        notes="E8 base plus 2-16 bit E8 lattice residual; opt-in high-recall lane",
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


def codec_params(codec, *, dim: int | None = None) -> dict:
    """Return the decode parameters without the fit arrays."""
    described = codec.describe()
    if not isinstance(described, dict):
        raise ValueError("codec describe() must return an object")
    params = {
        key: value
        for key, value in described.items()
        if key != "codec" and key not in _FIT_FIELDS
    }
    params.setdefault(
        "dim", int(dim if dim is not None else getattr(codec, "dim", 0))
    )
    if int(params["dim"]) <= 0:
        raise ValueError("codec descriptor needs a positive dim")
    return params


def codec_descriptor(codec, *, dim: int | None = None) -> dict:
    """Build the generic MYCS4 codec descriptor for a fitted codec."""
    params = codec_params(codec, dim=dim)
    digest = hashlib.sha256(canonical_json(params).encode("utf-8")).hexdigest()
    return {
        "id": codec.codec_id,
        "version": DESCRIPTOR_VERSION,
        "params": params,
        "digest": digest,
    }


def validate_codec_descriptor(descriptor, meta: dict | None = None) -> dict:
    """Fail closed on an unknown, malformed, or mismatched descriptor."""
    if not isinstance(descriptor, dict):
        raise ValueError("codec descriptor must be an object")
    for key in ("id", "version", "params", "digest"):
        if key not in descriptor:
            raise ValueError(f"codec descriptor is missing {key}")
    if not isinstance(descriptor["id"], str) or not descriptor["id"]:
        raise ValueError("codec descriptor id must be a non-empty string")
    entry = resolve(descriptor["id"])
    version = descriptor["version"]
    if (
        isinstance(version, bool)
        or not isinstance(version, int)
        or version != DESCRIPTOR_VERSION
    ):
        raise ValueError(
            f"unsupported codec descriptor version: {descriptor['version']!r}"
        )
    params = descriptor["params"]
    if not isinstance(params, dict):
        raise ValueError("codec descriptor params must be an object")
    digest = descriptor["digest"]
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        raise ValueError("codec descriptor digest must be 64 lowercase hex characters")
    actual = hashlib.sha256(canonical_json(params).encode("utf-8")).hexdigest()
    if not hmac.compare_digest(actual, digest):
        raise ValueError("codec descriptor digest mismatch")
    if meta is not None:
        declared = meta.get("codec")
        if declared is not None:
            if not isinstance(declared, str):
                raise ValueError("manifest codec must be a string")
            if resolve(declared).codec_id != entry.codec_id:
                raise ValueError(
                    "codec descriptor id disagrees with manifest codec"
                )
        for field in (
            "dim",
            "code_nbytes",
            "n_blocks",
            "bits",
            "base_bits",
            "residual_bits",
        ):
            if field in params and meta.get(field) is not None:
                if int(params[field]) != int(meta[field]):
                    raise ValueError(
                        f"codec descriptor {field} disagrees with manifest"
                    )
    return descriptor


def codec_from_metadata(meta: dict):
    descriptor = meta.get("codec_descriptor")
    if descriptor is not None:
        validate_codec_descriptor(descriptor, meta)
        name = descriptor["id"]
    else:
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
