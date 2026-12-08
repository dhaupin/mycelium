"""Tests for the portable snapshot export."""

import struct

import numpy as np

from mycelium.portable import MAGIC, export_snapshot, read_manifest
from mycelium.store import MyceliumKV


def test_export_portable_snapshot(tmp_path):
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

    output = tmp_path / "s.mycs"
    stats = export_snapshot(tmp_path / "s.npz", output)
    manifest = read_manifest(output)

    assert output.read_bytes().startswith(MAGIC)
    assert manifest["format"] == "mycelium-snapshot"
    assert manifest["version"] == 1
    assert manifest["count"] == 20
    assert manifest["dim"] == 16
    assert len(manifest["base_center"]) == 16
    assert len(manifest["base_scale"]) == 2
    assert len(manifest["keys"]) == 20
    assert stats["code_nbytes"] == manifest["code_nbytes"]

    raw = output.read_bytes()
    offset = len(MAGIC)
    manifest_len = struct.unpack("<I", raw[offset : offset + 4])[0]
    offset += 4 + manifest_len
    codes_len = struct.unpack("<I", raw[offset : offset + 4])[0]
    assert codes_len == 20 * manifest["code_nbytes"]
