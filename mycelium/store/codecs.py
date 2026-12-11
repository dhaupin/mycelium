"""Backward-compatible codec facade.

The registry lives in :mod:`mycelium.store.codec_registry`; this module keeps
the historical import names used by the store and the golden fixtures.
"""

from __future__ import annotations

from .codec_registry import (
    ENTRIES,
    CodecEntry,
    codec_from_metadata,
    make_codec,
    register,
    registry_manifest,
    resolve,
    validate_codec,
)
from .packed import PackedD4Codec, PackedE8Codec, PackedResidualE8Codec
from .scalar import ScalarInt8Codec

CODECS = {
    "packed-residual-e8": PackedResidualE8Codec,
    "packed-e8": PackedE8Codec,
    "packed-d4": PackedD4Codec,
    "scalar-int8": ScalarInt8Codec,
}

__all__ = [
    "CODECS",
    "ENTRIES",
    "CodecEntry",
    "codec_from_metadata",
    "make_codec",
    "register",
    "registry_manifest",
    "resolve",
    "validate_codec",
]
