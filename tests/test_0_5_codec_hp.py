"""Tests for the opt-in high-precision residual E8 codecs."""

from __future__ import annotations

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.portable_reader import load_portable
from mycelium.store.codec_hp import (
    PackedResidualE8HPCodec,
    PackedResidualE8LatticeCodec,
)
from mycelium.store.codec_registry import (
    codec_descriptor,
    codec_from_metadata,
    make_codec,
    registry_manifest,
    validate_codec,
    validate_codec_descriptor,
)

CODECS = (PackedResidualE8HPCodec, PackedResidualE8LatticeCodec)


def test_registry_marks_high_precision_codecs_as_pilot():
    entries = {entry["codec"]: entry for entry in registry_manifest()}
    assert entries["packed-residual-e8-hp"]["status"] == "pilot"
    assert entries["packed-residual-e8-e8"]["status"] == "pilot"
    assert make_codec("e8_residual_hp", 8, 6, 10).codec_id == "packed-residual-e8-hp"
    assert make_codec("e8_residual_e8", 8, 6, 10).codec_id == "packed-residual-e8-e8"


@pytest.mark.parametrize("codec_cls", CODECS)
@pytest.mark.parametrize("residual_bits", [5, 8, 10, 12, 16])
def test_codec_contract_and_width(codec_cls, residual_bits):
    codec = codec_cls(64, 6, residual_bits)
    report = validate_codec(codec)
    assert report["codec"] == codec.codec_id
    assert report["code_nbytes"] == codec.nbytes
    assert report["roundtrip_mse"] >= 0
    assert codec.residual_bits == residual_bits
    assert codec.nbytes == codec.base_nbytes + codec.residual_nbytes + 4


@pytest.mark.parametrize("codec_cls", CODECS)
def test_batch_matches_single_and_is_deterministic(codec_cls):
    rng = np.random.default_rng(17)
    vectors = rng.normal(size=(73, 32))
    codec = codec_cls(32, 6, 11).fit(vectors)
    batch = codec.encode_batch(vectors)
    assert len(batch) == len(vectors)
    for vector, code in zip(vectors, batch):
        assert len(code) == codec.nbytes
        assert codec.encode(vector) == code
        assert codec.encode(vector) == code
    decoded = codec.decode_batch(batch)
    assert decoded.shape == vectors.shape
    assert np.isfinite(decoded).all()
    for code, vector in zip(batch[:5], decoded[:5]):
        assert np.array_equal(codec.decode(code), vector)
    assert codec.encode_batch(np.empty((0, 32))) == []
    assert codec.decode_batch([]).shape == (0, 32)


@pytest.mark.parametrize("codec_cls", CODECS)
def test_descriptor_and_metadata_round_trip(codec_cls):
    rng = np.random.default_rng(23)
    vectors = rng.normal(size=(24, 24))
    codec = codec_cls(24, 6, 12).fit(vectors)
    descriptor = codec_descriptor(codec, dim=24)
    meta = dict(codec.describe())
    meta["dim"] = 24
    validate_codec_descriptor(descriptor, meta)
    meta["codec_descriptor"] = descriptor
    restored = codec_from_metadata(meta)
    assert restored.codec_id == codec.codec_id
    assert restored.nbytes == codec.nbytes
    assert restored.encode(vectors[0]) == codec.encode(vectors[0])
    # Snapshot reopen passes flat center/scale under the historical keys.
    center, scale = codec.fit_arrays()
    reloaded = codec_cls(24, 6, 12).load_fit({"center": center, "scale": scale})
    assert reloaded.encode(vectors[0]) == codec.encode(vectors[0])


@pytest.mark.parametrize("codec_cls", CODECS)
def test_rejects_bad_input_and_short_codes(codec_cls):
    codec = codec_cls(16, 6, 10).fit(np.random.default_rng(0).normal(size=(8, 16)))
    with pytest.raises(ValueError, match="16"):
        codec.encode([0.0] * 15)
    with pytest.raises(ValueError, match="finite"):
        codec.encode([np.nan] * 16)
    with pytest.raises(ValueError, match="code must be"):
        codec.decode(b"\x00")


def test_e8_lattice_residual_lowers_mse_at_same_precision():
    rng = np.random.default_rng(31)
    vectors = rng.normal(size=(256, 64))
    scalar = PackedResidualE8HPCodec(64, 6, 10).fit(vectors)
    lattice = PackedResidualE8LatticeCodec(64, 6, 10).fit(vectors)
    scalar_decoded = scalar.decode_batch(scalar.encode_batch(vectors))
    lattice_decoded = lattice.decode_batch(lattice.encode_batch(vectors))
    scalar_mse = float(np.mean(np.sum((vectors - scalar_decoded) ** 2, axis=1)))
    lattice_mse = float(np.mean(np.sum((vectors - lattice_decoded) ** 2, axis=1)))
    assert lattice_mse < scalar_mse
    assert lattice.nbytes == scalar.nbytes + 1
    assert scalar.nbytes == 49 + 80 + 4
    assert lattice.nbytes == 49 + 81 + 4
    assert scalar.compression_ratio > lattice.compression_ratio > 1.0


def test_more_residual_bits_reduce_mse_and_preserve_top_k():
    rng = np.random.default_rng(41)
    dim = 32
    train = rng.normal(size=(400, dim))
    queries = rng.normal(size=(24, dim))
    truth_distances = (
        np.sum(queries**2, axis=1)[:, None]
        + np.sum(train**2, axis=1)[None, :]
        - 2.0 * queries @ train.T
    )
    truth = np.argsort(truth_distances, axis=1, kind="stable")[:, :10]
    codecs = []
    for bits in (10, 12):
        codec = PackedResidualE8HPCodec(dim, 6, bits).fit(train)
        decoded = codec.decode_batch(codec.encode_batch(train))
        mse = float(np.mean(np.sum((train - decoded) ** 2, axis=1)))
        predicted_distances = (
            np.sum(queries**2, axis=1)[:, None]
            + np.sum(decoded**2, axis=1)[None, :]
            - 2.0 * queries @ decoded.T
        )
        predicted = np.argsort(predicted_distances, axis=1, kind="stable")[:, :10]
        recall = float(
            np.mean(
                [len(set(a) & set(b)) for a, b in zip(predicted, truth)]
            )
        ) / 10.0
        codecs.append((mse, recall, codec.nbytes))
    assert codecs[1][0] < codecs[0][0]
    assert codecs[0][1] >= 0.99
    assert codecs[1][1] >= codecs[0][1]
    assert codecs[1][2] > codecs[0][2]


@pytest.mark.parametrize(
    "name,bits,nbytes",
    [
        ("packed-residual-e8-hp", 12, 149),
        ("packed-residual-e8-e8", 12, 150),
    ],
)
def test_snapshot_and_portable_round_trip(tmp_path, name, bits, nbytes):
    rng = np.random.default_rng(53)
    vectors = rng.normal(size=(32, 64)).astype(np.float32)
    keys = [f"k{index:03d}" for index in range(len(vectors))]
    path = tmp_path / "hp.npz"
    with MyceliumDB.open(
        path,
        dim=64,
        compact=True,
        compact_codec=name,
        residual_bits=bits,
        auto_flush=False,
        fsync=False,
        log=False,
    ) as db:
        db.put_many(keys, vectors, [{"i": index} for index in range(len(vectors))])
        db.flush()
        portable = tmp_path / "hp.mycs"
        db.export_portable(portable, format="mycs3")
        portable4 = tmp_path / "hp.mycs4"
        db.export_portable(portable4, format="mycs4")
    snapshot = load_portable(portable)
    assert snapshot.codec.codec_id == name
    assert snapshot.codec.nbytes == nbytes
    assert snapshot.count == len(vectors)
    assert snapshot.get("k000")[0].shape == (64,)
    snapshot4 = load_portable(portable4)
    assert snapshot4.codec.codec_id == name
    with MyceliumDB.open(path, readonly=True) as reopened:
        assert len(reopened) == len(vectors)
        assert reopened.store.compact_codec == name
        assert reopened.store._codec.nbytes == nbytes
        assert reopened.search(vectors[0], k=3)[0].key == "k000"
