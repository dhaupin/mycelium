"""Tests for the portable snapshot export."""

import json
import struct
import zlib

import numpy as np

from mycelium.portable import MAGIC, MAGIC_V1, export_snapshot, read_manifest
from mycelium.store import MyceliumKV


def _store(tmp_path):
    rng = np.random.default_rng(21)
    data = rng.normal(size=(20, 16))
    store = MyceliumKV(
        16,
        compact=True,
        path=tmp_path / "s.npz",
        auto_flush=False,
        fsync=False,
    )
    store.put_many([f"k{i}" for i in range(20)], data)
    store.save()
    return tmp_path / "s.npz"


def _codes_offset(raw, magic):
    offset = len(magic)
    manifest_len = struct.unpack("<I", raw[offset : offset + 4])[0]
    offset += 4
    manifest_bytes = raw[offset : offset + manifest_len]
    offset += manifest_len
    codes_len = struct.unpack("<I", raw[offset : offset + 4])[0]
    return offset + 4, codes_len, manifest_bytes


def test_export_portable_snapshot(tmp_path):
    snapshot = _store(tmp_path)
    output = tmp_path / "s.mycs"
    stats = export_snapshot(snapshot, output)
    manifest = read_manifest(output)

    raw = output.read_bytes()
    assert raw.startswith(MAGIC)
    assert json.loads(zlib.decompress(_codes_offset(raw, MAGIC)[2]))["count"] == 20
    assert manifest["format"] == "mycelium-snapshot"
    assert manifest["count"] == 20
    assert manifest["dim"] == 16
    assert len(manifest["base_center"]) == 16
    assert len(manifest["base_scale"]) == 2
    assert len(manifest["keys"]) == 20
    assert stats["compressed"] is True
    assert stats["manifest_mb"] < stats["manifest_raw_mb"]
    codes_offset, codes_len, _ = _codes_offset(raw, MAGIC)
    assert codes_len == 20 * manifest["code_nbytes"]
    assert len(raw) == codes_offset + codes_len


def test_export_uncompressed_variant(tmp_path):
    snapshot = _store(tmp_path)
    output = tmp_path / "s-v1.mycs"
    stats = export_snapshot(snapshot, output, compress=False)

    raw = output.read_bytes()
    assert raw.startswith(MAGIC_V1)
    assert stats["format"] == "MYCS1"
    assert stats["compressed"] is False
    manifest = read_manifest(output)
    assert manifest["count"] == 20
    codes_offset, codes_len, _ = _codes_offset(raw, MAGIC_V1)
    assert codes_len == 20 * manifest["code_nbytes"]
    assert len(raw) == codes_offset + codes_len
