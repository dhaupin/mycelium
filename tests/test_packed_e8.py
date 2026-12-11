"""Tests for the fixed-width packed E8 codec."""

import hashlib
import json
import struct
import zlib

import numpy as np
import pytest

from mycelium import MyceliumKV
from mycelium.portable import export_snapshot, read_snapshot
from mycelium.portable_reader import load_portable
from mycelium.store.codecs import codec_from_metadata
from mycelium.store.packed import (
    PackedD4Codec,
    PackedE8Codec,
    PackedE8PQIndex,
    PackedResidualE8Codec,
)


def _data(n=500, dim=64, seed=0):
    rng = np.random.default_rng(seed)
    return rng.normal(0, 1, (n, dim))


def test_layout():
    codec = PackedE8Codec(64, 6)
    assert codec.n_blocks == 8
    assert codec.bits_per_block == 49
    assert codec.bits_per_vector == 392
    assert codec.nbytes == 49
    assert codec.compression_ratio == pytest.approx(64 * 32 / 392)


def test_roundtrip():
    data = _data()
    codec = PackedE8Codec(64, 6).fit(data)
    codes = codec.encode_batch(data)
    assert all(len(code) == 49 for code in codes)
    decoded = codec.decode_batch(codes)
    assert decoded.shape == data.shape
    mse = codec.reconstruction_mse(data)
    assert 0 < mse < 1


def test_beats_d4_at_equal_bytes():
    data = _data(2000, 64, seed=3)
    d4 = PackedD4Codec(64, 6).fit(data)
    e8 = PackedE8Codec(64, 6).fit(data)
    assert e8.nbytes <= d4.nbytes + 1
    assert e8.reconstruction_mse(data) < 0.9 * d4.reconstruction_mse(data)


def test_search_full_candidates_is_exact():
    data = _data(300, 64, seed=5)
    index = PackedE8PQIndex(64, bits=6, candidates=len(data)).add(data)
    ids, distances = index.search(data[0], k=3)
    assert ids[0] == 0
    assert distances[0] < 1e-6


def test_validation():
    with pytest.raises(ValueError):
        PackedE8Codec(60)
    with pytest.raises(ValueError):
        PackedE8Codec(64, 1)


def test_codec_from_metadata_roundtrips_packed_d4():
    data = _data(64, 64, seed=8)
    codec = PackedD4Codec(64, 6).fit(data)
    rebuilt = codec_from_metadata(
        {"codec": "packed-d4", "dim": 64, **codec.describe()}
    )
    assert rebuilt.center.shape == (codec.n_blocks, 4)
    assert rebuilt.scale.shape == (codec.n_blocks,)
    code = codec.encode(data[0])
    assert np.allclose(rebuilt.decode(code), codec.decode(code))


def test_codec_from_metadata_roundtrips_e8_residual():
    data = _data(64, 64, seed=7)
    codec = PackedResidualE8Codec(64, 7, 5).fit(data)
    rebuilt = codec_from_metadata(
        {"codec": "packed-residual-e8", "dim": 64, **codec.describe()}
    )
    assert rebuilt.base.center.shape == (codec.base.n_blocks, 8)
    code = codec.encode(data[0])
    assert np.allclose(rebuilt.decode(code), codec.decode(code))
    assert float(np.sum((rebuilt.decode(code) - data[0]) ** 2)) < 0.01


def test_codec_from_metadata_roundtrips_packed_e8():
    data = _data(64, 64, seed=9)
    codec = PackedE8Codec(64, 6).fit(data)
    rebuilt = codec_from_metadata(
        {"codec": "packed-e8", "dim": 64, **codec.describe()}
    )
    assert rebuilt.center.shape == (codec.n_blocks, 8)
    assert rebuilt.scale.shape == (codec.n_blocks,)
    code = codec.encode(data[0])
    assert np.allclose(rebuilt.decode(code), codec.decode(code))


def test_packed_e8_snapshot_and_portable_roundtrip(tmp_path):
    data = _data(32, 64, seed=10)
    keys = [f"key-{index}" for index in range(len(data))]
    snapshot = tmp_path / "base.npz"
    portable = tmp_path / "base.mycs"
    store = MyceliumKV(
        64,
        compact=True,
        compact_codec="packed-e8",
        compact_bits=6,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put_many(keys, data)
    store.save(snapshot)

    loaded = MyceliumKV.load(snapshot)
    assert loaded._codec.codec_id == "packed-e8"
    assert loaded._codec.center.shape == (8, 8)
    assert loaded._codec.scale.shape == (8,)
    assert np.allclose(
        loaded.get(keys[0])[0], loaded._codec.decode(loaded._codes[0])
    )

    export_snapshot(snapshot, portable, fsync=False)
    exported = load_portable(portable)
    assert exported.manifest["codec"] == "packed-e8"
    assert np.allclose(exported.vectors[0], loaded.get(keys[0])[0])


def test_empty_packed_e8_snapshot_exports(tmp_path):
    snapshot = tmp_path / "empty.npz"
    portable = tmp_path / "empty.mycs"
    store = MyceliumKV(
        64,
        compact=True,
        compact_codec="packed-e8",
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.save(snapshot)
    export_snapshot(snapshot, portable, fsync=False)
    exported = load_portable(portable)
    assert exported.manifest["codec"] == "packed-e8"
    assert exported.manifest["count"] == 0


def _rewrite_mycs3(path, manifest, codes):
    raw_manifest = json.dumps(manifest, separators=(",", ":")).encode("utf-8")
    manifest_bytes = zlib.compress(raw_manifest, 9)
    body = (
        b"MYCS3\n"
        + struct.pack("<I", len(manifest_bytes))
        + manifest_bytes
        + struct.pack("<I", len(codes))
        + codes
    )
    path.write_bytes(body + hashlib.sha256(body[6:]).digest())


def test_portable_rejects_code_nbytes_mismatch(tmp_path):
    data = _data(8, 64, seed=11)
    keys = [f"key-{index}" for index in range(len(data))]
    snapshot = tmp_path / "base.npz"
    portable = tmp_path / "base.mycs"
    tampered = tmp_path / "tampered.mycs"
    store = MyceliumKV(
        64,
        compact=True,
        compact_codec="packed-e8",
        compact_bits=6,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put_many(keys, data)
    store.save(snapshot)
    export_snapshot(snapshot, portable, fsync=False)

    manifest, codes, _ = read_snapshot(portable)
    width = manifest["code_nbytes"]
    manifest = dict(manifest)
    manifest["code_nbytes"] = 1
    short = b"".join(
        codes[index * width : index * width + 1] for index in range(manifest["count"])
    )
    _rewrite_mycs3(tampered, manifest, short)

    with pytest.raises(ValueError, match="code_nbytes"):
        load_portable(tampered)


def test_portable_rejects_n_blocks_mismatch(tmp_path):
    data = _data(8, 64, seed=13)
    keys = [f"key-{index}" for index in range(len(data))]
    snapshot = tmp_path / "base.npz"
    portable = tmp_path / "base.mycs"
    tampered = tmp_path / "tampered.mycs"
    store = MyceliumKV(
        64,
        compact=True,
        compact_codec="packed-e8",
        compact_bits=6,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put_many(keys, data)
    store.save(snapshot)
    export_snapshot(snapshot, portable, fsync=False)

    manifest, codes, _ = read_snapshot(portable)
    manifest = dict(manifest)
    manifest["n_blocks"] = 4
    _rewrite_mycs3(tampered, manifest, codes)

    with pytest.raises(ValueError, match="n_blocks"):
        load_portable(tampered)


def test_snapshot_load_rejects_code_width_mismatch(tmp_path):
    data = _data(8, 64, seed=12)
    keys = [f"key-{index}" for index in range(len(data))]
    snapshot = tmp_path / "base.npz"
    crafted = tmp_path / "crafted.npz"
    store = MyceliumKV(
        64,
        compact=True,
        compact_codec="packed-e8",
        compact_bits=6,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put_many(keys, data)
    store.save(snapshot)

    with np.load(snapshot, allow_pickle=False) as arrays:
        meta = json.loads(str(arrays["meta"]))
        center = np.asarray(arrays["compact_center"])
        scale = np.asarray(arrays["compact_scale"])
        codes = np.asarray(arrays["codes"])
    np.savez_compressed(
        crafted,
        meta=np.array(json.dumps(meta)),
        compact_center=center,
        compact_scale=scale,
        codes=codes[:, :1],
    )

    with pytest.raises(ValueError, match="codes width"):
        MyceliumKV.load(crafted)
