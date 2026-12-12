"""Contract and parity checks for the codec registry.

The pilot codec must be registered, pass the same round-trip contract as the
lattice codecs, and match the Node implementation byte for byte.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from mycelium import MyceliumKV
from mycelium.store.codec_registry import (
    codec_descriptor,
    codec_from_metadata,
    make_codec,
    registry_manifest,
    validate_codec,
    validate_codec_descriptor,
)
from mycelium.store.scalar import ScalarInt8Codec

ROOT = Path(__file__).resolve().parent.parent
SCALAR_FIXTURE = ROOT / "labs/data/codec_golden/scalar_int8.json"


def test_registry_names_the_pilot_and_the_stable_codecs():
    entries = {entry["codec"]: entry for entry in registry_manifest()}
    assert entries["scalar-int8"]["status"] == "pilot"
    for name in ("packed-d4", "packed-e8", "packed-residual-e8"):
        assert entries[name]["status"] == "stable"


@pytest.mark.parametrize(
    "name,dim,bits,residual_bits",
    [
        ("packed-d4", 8, 6, 5),
        ("packed-e8", 8, 6, 5),
        ("packed-residual-e8", 8, 6, 5),
        ("scalar-int8", 8, 6, 5),
    ],
)
def test_every_registered_codec_passes_the_contract(name, dim, bits, residual_bits):
    codec = make_codec(name, dim, bits, residual_bits)
    report = validate_codec(codec)
    assert report["codec"] == name
    assert report["code_nbytes"] == codec.nbytes
    assert report["roundtrip_mse"] >= 0


@pytest.mark.parametrize(
    "name,dim,bits,residual_bits",
    [
        ("packed-d4", 8, 6, 5),
        ("packed-e8", 8, 6, 5),
        ("packed-residual-e8", 8, 6, 5),
        ("scalar-int8", 8, 6, 5),
    ],
)
def test_codec_descriptor_round_trip(name, dim, bits, residual_bits):
    codec = make_codec(name, dim, bits, residual_bits)
    codec.fit(np.random.default_rng(23).normal(size=(16, dim)))
    descriptor = codec_descriptor(codec, dim=dim)
    meta = dict(codec.describe())
    meta["codec"] = name
    meta["dim"] = dim
    meta["code_nbytes"] = codec.nbytes
    if hasattr(codec, "base"):
        meta["base_bits"] = codec.base_bits
        meta["residual_bits"] = codec.residual_bits
    elif hasattr(codec, "bits"):
        meta["bits"] = codec.bits
    validate_codec_descriptor(descriptor, meta)
    assert descriptor["id"] == name
    assert descriptor["version"] == 1
    assert descriptor["params"]["dim"] == dim
    assert descriptor["params"]["code_nbytes"] == codec.nbytes
    assert len(descriptor["digest"]) == 64


def test_codec_alias_still_resolves():
    codec = make_codec("e8_residual", 8, 6, 5)
    assert codec.codec_id == "packed-residual-e8"


def test_unknown_codec_fails_closed():
    with pytest.raises(ValueError, match="unknown mycelium codec"):
        make_codec("scalar-int4", 8)


def test_scalar_manifest_round_trip():
    rng = np.random.default_rng(7)
    data = rng.normal(0, 1, (16, 8))
    codec = ScalarInt8Codec(8).fit(data)
    manifest = codec.describe()
    restored = codec_from_metadata(manifest)
    assert restored.codec_id == "scalar-int8"
    assert restored.nbytes == 8
    for vector in data[:3]:
        assert restored.encode(vector) == codec.encode(vector)
        assert np.array_equal(restored.decode(codec.encode(vector)), codec.decode(codec.encode(vector)))


def test_scalar_codec_rejects_non_finite_input():
    codec = ScalarInt8Codec(4).fit(np.zeros((2, 4)))
    with pytest.raises(ValueError, match="finite"):
        codec.encode([0.0, np.nan, 0.0, 0.0])


def test_scalar_codec_rejects_a_wrong_width_code():
    codec = ScalarInt8Codec(4).fit(np.zeros((2, 4)))
    with pytest.raises(ValueError, match="4 bytes"):
        codec.decode(b"\x80\x80")


def test_scalar_int8_golden_fixture_matches_python():
    fixture = json.loads(SCALAR_FIXTURE.read_text(encoding="utf-8"))
    assert fixture["schema"] == "mycelium-codec-golden@1"
    for case in fixture["cases"]:
        codec = codec_from_metadata(case["manifest"])
        assert codec.nbytes == case["manifest"]["code_nbytes"]
        for vector, expected in zip(case["vectors"], case["codes_hex"]):
            assert codec.encode(vector).hex() == expected
        for code_hex, decoded_hex in zip(case["codes_hex"], case["decoded_hex"]):
            decoded = codec.decode(bytes.fromhex(code_hex)).astype("<f4")
            assert decoded.tobytes().hex() == decoded_hex


def test_scalar_int8_snapshot_round_trip(tmp_path):
    rng = np.random.default_rng(11)
    vectors = rng.normal(0, 1, (20, 8))
    store = MyceliumKV(
        8,
        compact=True,
        compact_codec="scalar-int8",
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put_many([f"k{index}" for index in range(len(vectors))], vectors)
    path = tmp_path / "scalar.npz"
    store.save(path)

    loaded = MyceliumKV.load(path)
    assert loaded.compact_codec == "scalar-int8"
    assert loaded._codec.nbytes == 8
    assert len(loaded) == len(vectors)
    for index, vector in enumerate(vectors):
        decoded, _ = loaded.get(f"k{index}")
        assert np.allclose(decoded, vector, atol=0.1)


def test_scalar_int8_snapshot_accepts_any_dimension(tmp_path):
    rng = np.random.default_rng(13)
    vectors = rng.normal(0, 1, (7, 5))
    store = MyceliumKV(
        5,
        compact=True,
        compact_codec="scalar-int8",
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put_many([f"k{index}" for index in range(len(vectors))], vectors)
    path = tmp_path / "scalar5.npz"
    store.save(path)

    loaded = MyceliumKV.load(path)
    assert loaded.compact_codec == "scalar-int8"
    assert loaded._codec.nbytes == 5
    assert len(loaded) == len(vectors)
    assert np.allclose(loaded.get("k0")[0], vectors[0], atol=0.2)
