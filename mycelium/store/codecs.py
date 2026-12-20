"""Backward-compatible codec facade.

The registry lives in :mod:`mycelium.store.codec_registry`; this module keeps
the historical import names used by the store and the golden fixtures.
"""

from __future__ import annotations

from .codec_registry import (
    DESCRIPTOR_VERSION,
    ENTRIES,
    CodecEntry,
    codec_descriptor,
    codec_from_metadata,
    codec_params,
    make_codec,
    register,
    registry_manifest,
    resolve,
    validate_codec,
    validate_codec_descriptor,
)
from .codec_hp import PackedResidualE8HPCodec, PackedResidualE8LatticeCodec
from .packed import PackedD4Codec, PackedE8Codec, PackedResidualE8Codec
from .scalar import ScalarInt8Codec

CODECS = {
    "packed-residual-e8": PackedResidualE8Codec,
    "packed-e8": PackedE8Codec,
    "packed-d4": PackedD4Codec,
    "scalar-int8": ScalarInt8Codec,
    "packed-residual-e8-hp": PackedResidualE8HPCodec,
    "packed-residual-e8-e8": PackedResidualE8LatticeCodec,
}

__all__ = [
    "CODECS",
    "DESCRIPTOR_VERSION",
    "ENTRIES",
    "CodecEntry",
    "codec_descriptor",
    "codec_from_metadata",
    "codec_params",
    "make_codec",
    "register",
    "registry_manifest",
    "resolve",
    "validate_codec",
    "validate_codec_descriptor",
]
